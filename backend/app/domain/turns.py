"""The four-part interactive turn, composed from live state (offline; the LLM brain adds prose later).

1. Current milestone & state summary   2. Action / deliverable for this step
3. Cost, risk, rule & effort check      4. The one decision needed from the director
"""
from __future__ import annotations

from typing import Any

from sqlmodel import Session, func, select

from ..db.tables import Action, Connector, Document, Finding, Job, PlanStep, Project, Turn
from . import assignments, context, effort as effort_policy, gates as gates_svc
from .connectors import overlap_warnings
from .context import latest_plan
from .jobs import PLAN_BUILD
from .packs import PackSpec
from .plan import derived_statuses, steps_of


def _next_step(steps: list[PlanStep], status: dict[str, str]) -> PlanStep | None:
    settled = {k for k, v in status.items() if v in ("done", "cut")}
    for x in steps:
        if x.kind == "milestone" or status.get(x.key) in ("done", "cut"):
            continue
        if all(d in settled for d in x.depends_on):
            return x
    return None


def compose(s: Session, project: Project, spec: PackSpec, message: str = "", llm_factory=None) -> dict[str, Any]:
    plan = latest_plan(s, project.id)
    steps = steps_of(s, plan) if plan else []
    gates = gates_svc.evaluate(s, project, spec)
    passed = {g["key"] for g in gates if g["status"] == "PASSED"}
    findings = s.exec(select(Finding).where(Finding.project_id == project.id, Finding.status == "open")).all()
    awaiting = s.exec(select(Action).where(Action.project_id == project.id,
                                           Action.status == "pending_approval")).all()
    blocked = s.exec(select(Action).where(Action.project_id == project.id, Action.status == "blocked")).all()
    budget = context.budget(s, project)
    jobs_waiting = s.exec(select(Job).where(Job.project_id == project.id, Job.kind != PLAN_BUILD,
                                            Job.status.in_(("slice_review", "proposed", "interrupted")))
                          .order_by(Job.created_at)).all()
    status = derived_statuses(s, project, plan, steps) if plan else {}
    nxt = _next_step(steps, status)
    milestone = next((x for x in steps if x.kind == "milestone" and nxt and x.key == nxt.parent_key), None)
    current_gate = next((g for g in gates if g["status"] != "PASSED"), None)

    locked = []
    if plan and plan.status == "locked":
        locked.append(f"Master Execution Plan v{plan.version} (locked)")
    locked += [f"{g['key']} {g['title']}" for g in gates if g["status"] == "PASSED"]
    locked += [f"state '{n}' (frozen by {k})" for n, k in gates_svc.locked_state_docs(s, project.id).items()]
    pending = []
    if not plan:
        pending.append("No Master Execution Plan yet")
    elif plan.status == "draft":
        pending.append("Plan is a draft (co-authoring)")
    kinds = {k: sum(1 for f in findings if f.kind == k) for k in ("contradiction", "missing_input", "deprecated")}
    pending += [f"{n} open {k.replace('_', ' ')}{'s' if n > 1 else ''}" for k, n in kinds.items() if n]
    if awaiting:
        pending.append(f"{len(awaiting)} action{'s' if len(awaiting) > 1 else ''} awaiting your YES")
    if jobs_waiting:
        pending.append(f"{len(jobs_waiting)} job{'s' if len(jobs_waiting) > 1 else ''} waiting on you")
    if off := assignments.drifting(s, project, plan, status):
        pending.append(f"Agent drifting on {', '.join(off)}")
    if current_gate:
        pending.append(f"{current_gate['key']} is {current_gate['status']}")

    # Before a plan exists, follow the real sequence: upload -> kickoff -> settle findings -> draft the plan.
    doc_count = s.exec(select(func.count()).select_from(Document).where(Document.project_id == project.id)).one()
    ko = project.settings.get("kickoff") or {}
    pre = None
    if not plan:
        if not doc_count:
            pre = ("upload", "Upload the project documents",
                   "Upload the brief, specs and tool notes; the kickoff inventories and reconciles them before any plan.")
        elif not ko or int(ko.get("documents", 0)) < doc_count:
            pre = ("kickoff", "Run the kickoff",
                   f"{doc_count} document{'s' if doc_count != 1 else ''} uploaded"
                   f"{' since the last kickoff' if ko else ''}. Run the kickoff (inventory, map, reconcile), "
                   "then draft the plan.")
        elif kinds["contradiction"] or kinds["missing_input"]:
            pre = ("settle", "Settle the kickoff findings",
                   f"The kickoff left {kinds['contradiction']} contradiction(s) and {kinds['missing_input']} missing "
                   "input(s) open. G1 needs each one resolved or dismissed; then draft the plan.")
        else:
            pre = ("draft", "Draft the Master Execution Plan",
                   "The kickoff is reconciled with nothing open. Draft the plan, then co-author and lock it with YES.")

    title = nxt.title if nxt else (pre[1] if pre else "All plan steps complete")
    owner = {"me": "you", "pm_agent": "the PM agent", "tool": "an automated tool"}.get(nxt.owner, "") if nxt else ""
    body = (f"{title} - owner: {owner}." if nxt else "") + (f" {nxt.description}" if nxt and nxt.description else "")
    if nxt and nxt.owner == "tool" and plan.status == "locked":
        body += " If an outside AI does it, give it the assignment from the Assignments page."
    if pre:
        body = pre[2]

    gate_fails = [r for r in (current_gate or {}).get("rule_results", []) if r["status"] == "fail"]
    risks = [f"Contradiction: {f.text}" for f in findings if f.kind == "contradiction"][:5]
    risks += [f"Deprecated API mentioned: {f.text[:120]}" for f in findings if f.kind == "deprecated"][:3]
    risks += [f"Blocked action {a.tool}: {'; '.join(a.blocked_reasons)[:160]}" for a in blocked][:3]
    risks += overlap_warnings(s.exec(select(Connector).where(Connector.project_id == project.id)).all())
    effort = {"mode": nxt.effort if nxt else "standard_high",
              "requires_confirmation": bool(nxt and nxt.effort == "ultracode_single_task"),
              "note": ("Parallel text-only run: confirm explicitly and slice-test first."
                       if nxt and nxt.effort == "ultracode_single_task" else
                       "Single deep decision: ultrathink, no subagents." if nxt and nxt.effort == "ultrathink"
                       else "Standard interactive mode at high effort.")}
    if effort["requires_confirmation"]:
        effort.update(keyword=f"ultracode: {nxt.title} - first slice only (slice test)", slice_test_first=True,
                      recommendations=list(effort_policy.SAFETY))
    pending_cost = round(sum(a.estimated_cost for a in awaiting if a.side_effect == "paid"), 2)
    cost = (f"Budget {budget['currency']} {budget['ceiling']:.2f}; spent {budget['spent']:.2f}, committed "
            f"{budget['committed']:.2f}, remaining {budget['remaining']:.2f}."
            + (f" Awaiting approval: {pending_cost:.2f}." if pending_cost else " No spend in this step.")
            if budget["ceiling"] else "No budget ceiling set: every paid action stays blocked.")

    if awaiting:
        a = awaiting[0]
        decision = {"question": f"Approve '{a.tool}' on {a.connector_name} for an estimated {budget['currency']} "
                                f"{a.estimated_cost:.2f}? Type YES to approve.", "kind": "approve_action",
                    "options": ["YES", "Reject"], "ref": a.id}
    elif jobs_waiting:
        j = jobs_waiting[0]
        q = {"slice_review": f"The slice test of job '{j.title}' is done. Review its outputs, then type YES to run "
                             "the remaining items (text-only, no tools).",
             "proposed": f"Job '{j.title}' is proposed ({j.effort.get('keyword') or j.kind}). Type YES to run its "
                         "slice test only.",
             "interrupted": f"Job '{j.title}' was interrupted. Type YES to resume it."}[j.status]
        decision = {"question": q, "kind": "approve_job", "options": ["YES", "Cancel job"], "ref": j.id}
    elif current_gate and current_gate["status"] == "READY":
        decision = {"question": f"{current_gate['key']} ({current_gate['title']}) is ready. Type YES to pass it.",
                    "kind": "approval_gate", "options": ["YES", "Not yet"], "ref": current_gate["key"]}
    elif pre and pre[0] == "upload":
        decision = {"question": "Upload the project documents to start the kickoff?", "kind": "choice",
                    "options": ["Upload documents", "Not yet"], "ref": ""}
    elif pre and pre[0] == "kickoff":
        decision = {"question": f"Run the kickoff on the {doc_count} uploaded document{'s' if doc_count != 1 else ''}?",
                    "kind": "choice", "options": ["Run kickoff", "Upload more first"], "ref": ""}
    elif pre and pre[0] == "settle":
        f = next(f for f in findings if f.kind in ("contradiction", "missing_input"))
        decision = {"question": f"How should we settle: {f.text}?", "kind": "input", "options": [], "ref": f.id}
    elif pre:
        decision = {"question": "Draft the Master Execution Plan now?", "kind": "choice",
                    "options": ["Draft plan", "Upload more first"], "ref": ""}
    elif plan.status == "draft":
        decision = {"question": "What should I adjust, cut or prioritize in the draft plan before we lock "
                                "Milestone 1 (type YES to lock as-is)?", "kind": "choice",
                    "options": ["Lock with YES", "Edit the plan"], "ref": plan.id}
    elif kinds["contradiction"] or kinds["missing_input"]:
        f = next(f for f in findings if f.kind in ("contradiction", "missing_input"))
        decision = {"question": f"How should we settle: {f.text}?", "kind": "input", "options": [], "ref": f.id}
    elif nxt:
        decision = {"question": f"Start '{nxt.title}'?", "kind": "choice", "options": ["Start", "Change the plan"],
                    "ref": nxt.key}
    else:
        decision = {"question": "Everything in the plan is complete. Close the project?", "kind": "choice",
                    "options": ["Close", "Add steps"], "ref": ""}

    response = {
        "state": {"milestone": milestone.title if milestone else (current_gate or {}).get("title", "Kickoff"),
                  "summary": (f"Plan {'v' + str(plan.version) + ' ' + plan.status if plan else 'not drafted'}; "
                              f"{len(passed)}/{len(gates)} gates passed; "
                              f"{sum(kinds.values())} findings need a decision."),
                  "locked": locked, "pending": pending},
        "action": {"title": title, "deliverable": ", ".join(nxt.deliverables) if nxt else "", "body": body,
                   "step_key": nxt.key if nxt else ""},
        "checks": {"cost": cost, "risks": risks, "rules": gate_fails, "effort": effort},
        "next_decision": decision,
    }
    if message.strip() and llm_factory is not None and project.settings.get("brain_enabled"):
        s.commit()                       # end the read transaction (and any project lock) before the LLM call
        from . import brain
        from .errors import DomainError
        try:
            prose = brain.turn_prose(s, project, llm_factory, response, message)
            response["reply"], response["action"]["reasoning"] = prose["reply"], prose["reasoning"]
            response["brain_context"] = prose["context"]          # exactly what the brain was shown
            response["checks"]["cost"] += f" This reply cost ${prose['cost_usd']:.4f} of the LLM budget."
        except DomainError as exc:
            response["brain_error"] = exc.message
    t = Turn(project_id=project.id, user_message=message, response=response)
    s.add(t)
    s.commit()
    return {"turn_id": t.id, "at": t.at.isoformat(), "user_message": message, **response}
