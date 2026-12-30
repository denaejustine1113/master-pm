"""The four-part interactive turn, composed from live state (offline; the LLM brain adds prose later).

1. Current milestone & state summary   2. Action / deliverable for this step
3. Cost, risk, rule & effort check      4. The one decision needed from the director
"""
from __future__ import annotations

from typing import Any

from sqlmodel import Session, select

from ..db.tables import Action, Connector, Finding, Job, Project, Turn
from . import assignments, context, effort as effort_policy, gates as gates_svc, next_move
from .connectors import overlap_warnings
from .context import latest_plan
from .jobs import PLAN_BUILD
from .packs import PackSpec
from .plan import SETTLED, decisions, derived_statuses, steps_of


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
    ahead = next_move.moves(s, project, spec, gates)
    move = ahead[0]
    nxt = next((x for x in steps if x.key == move.step_key), None)
    milestone = next((x for x in steps if x.kind == "milestone" and x.key == (nxt.parent_key if nxt else next(
        (y.parent_key for y in steps if y.kind != "milestone" and status[y.key] not in SETTLED), ""))), None)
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
    if late := [x.key for x in assignments.late_steps(s, project)]:
        pending.append(f"Late: {', '.join(late)}")
    if off := assignments.drifting(s, project, plan, status):
        pending.append(f"Agent drifting on {', '.join(off)}")
    if current_gate:
        pending.append(f"{current_gate['key']} is {current_gate['status']}")

    body = " ".join(x for x in (move.why, nxt.description if nxt and move.kind == "step" else "") if x)

    gate_fails = [r for r in (current_gate or {}).get("rule_results", []) if r["status"] == "fail"]
    current = [f for f in findings if not f.detail.get("outdated")]         # not from a file that changed since
    risks = [f"Contradiction: {f.text}" for f in current if f.kind == "contradiction"][:5]
    risks += [f"Deprecated API mentioned: {f.text[:120]}" for f in current if f.kind == "deprecated"][:3]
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
    money = {k: next_move.cash(budget["currency"], budget[k] or 0) for k in ("ceiling", "spent", "committed", "remaining")}
    cost = (f"Your limit is {money['ceiling']}. {money['spent']} is spent, {money['committed']} is set aside and "
            f"{money['remaining']} is left."
            + (f" {next_move.cash(budget['currency'], pending_cost)} is waiting for your OK." if pending_cost else "")
            if budget["ceiling"] else "No spending limit is set, so nothing that costs money can run.")

    response = {
        "state": {"milestone": milestone.title if milestone else (current_gate or {}).get("title", "Kickoff"),
                  "summary": ((f"The plan is {'locked' if plan.status == 'locked' else 'still a draft'}. " if plan else "There is no plan yet. ") +
                              f"{len(passed)} of {len(gates)} checkpoints passed. "
                              f"{sum(kinds.values())} questions from your files need your answer."),
                  "locked": locked, "pending": pending},
        "action": {"title": move.title, "deliverable": ", ".join(nxt.deliverables) if nxt else "", "body": body,
                   "step_key": nxt.key if nxt else ""},
        "checks": {"cost": cost, "risks": risks, "rules": gate_fails, "effort": effort},
        "next_decision": move.as_decision(),
        "next_move": move.public(),
    }
    if message.strip() and llm_factory is not None and project.settings.get("brain_enabled"):
        s.commit()                       # end the read transaction (and any project lock) before the LLM call
        from . import brain, changes
        from .errors import DomainError
        try:
            can = changes.changeable(s, project, spec)
            prose = brain.turn_prose(s, project, llm_factory, {**response, "decided": decisions(s, project, plan)}, message, can)
            response["reply"], response["action"]["reasoning"] = prose["reply"], prose["reasoning"]
            response["brain_context"] = prose["context"]          # exactly what the brain was shown
            if prose["changes"] and (prop := changes.propose(s, project, spec, prose["changes"])):
                response["proposal"] = prop
            response["checks"]["cost"] += f" This reply cost ${prose['cost_usd']:.4f} of Claude's limit."
        except DomainError as exc:
            response["brain_error"] = exc.message
    t = Turn(project_id=project.id, user_message=message, response=response)
    s.add(t)
    s.commit()
    return {"turn_id": t.id, "at": t.at.isoformat(), "user_message": message, **response}
