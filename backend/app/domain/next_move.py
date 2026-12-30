"""The one next move, worked out from live state. The Cockpit, the chat and the Assignments page all show this answer.

Order: drift first, then late steps, then what is waiting on the director, then the next step in the plan.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlmodel import Session, func, select

from ..db.tables import Action, Assignment, CheckIn, Document, Finding, Job, PlanStep, Project
from . import assignments, context, gates as gates_svc
from .jobs import PLAN_BUILD
from .packs import PackSpec

OPEN = {"kind": "open", "options": []}


@dataclass
class Move:
    kind: str                        # drift | late | decision | step | done
    title: str
    why: str
    page: str                        # where to do it, below /p/{project}
    step_key: str = ""
    decision: dict[str, Any] = field(default_factory=dict)       # how the chat asks for it, when it isn't "open the page"

    def public(self) -> dict[str, str]:
        return {k: getattr(self, k) for k in ("kind", "title", "why", "page", "step_key")}

    def as_decision(self) -> dict[str, Any]:
        return {"question": self.title, "ref": self.step_key, **OPEN, **self.decision}


def _q(st: PlanStep) -> str:
    return f"“{st.title}”"


def _page(st: PlanStep) -> str:
    return f"/gates#{st.key}" if st.kind == "gate" else f"/assignments/{st.key}"


def _drift(st: PlanStep, a: Assignment, checks: list[CheckIn], c: CheckIn) -> Move:
    summary = c.result.get("summary", "")
    if checks[0].id != c.id and not checks[0].verdict and checks[0].assignment_version == a.version:
        return Move("drift", f"Check the new report on {_q(st)}", f"The report before it was drifting: {summary}", _page(st), st.key)
    return Move("drift", f"Fix the drift on {_q(st)}", summary, _page(st), st.key)


def _report(st: PlanStep, a: Assignment, checks: list[CheckIn]) -> Move | None:
    """What the newest report asks of the director, if anything."""
    c = checks[0] if checks else None
    if a.status != "locked" or c is None or c.assignment_version != a.version:
        return None
    if not c.verdict:
        return Move("decision", f"Check the report on {_q(st)}", "You saved it, but it hasn't been checked yet.", _page(st), st.key)
    if c.verdict == "cant_tell":
        return Move("decision", f"Get a clearer report on {_q(st)}", c.result.get("summary", ""), _page(st), st.key)
    if c.verdict == "on_track" and c.result.get("done_when_met") != "no":
        return Move("decision", f"Look at the work on {_q(st)}, then mark it done", c.result.get("summary", ""), _page(st), st.key)
    return None


def _step(p: assignments._Plan, st: PlanStep, a: Assignment | None, checks: list[CheckIn], gates: list[dict[str, Any]]) -> Move:
    if st.kind == "gate":
        g = next((g for g in gates if g["key"] == st.key), None)
        left = [r["name"] for r in g["rule_results"] if r["status"] == "fail" and r["severity"] == "block"] if g else []
        left += [c["item"] for c in g["checklist"] if not c["checked"]] if g else []
        return Move("step", f"Finish checkpoint {st.key}, {st.title}", f"Still open: {'; '.join(left)}." if left else "", _page(st), st.key)
    who = a.platform if a and a.platform else "your agent"
    if a is None or p.plan.status != "locked":
        title = f"Write the assignment for {_q(st)}" if st.owner == "tool" else f"Start {_q(st)}"
        return Move("step", title, "It's the next step in your plan.", _page(st), st.key)
    if a.status == "draft":
        return Move("step", f"Lock the assignment for {_q(st)}", "It's written. The agent can start once you lock it.", _page(st), st.key)
    if (move := _report(st, a, checks)):
        return move
    if checks and checks[0].verdict == "on_track" and checks[0].assignment_version == a.version:
        return Move("step", f"Let {who} finish {_q(st)}, then check in again", checks[0].result.get("summary", ""), _page(st), st.key)
    return Move("step", f"Give {_q(st)} to {who}, then bring back its report", "The assignment is locked and ready to copy.", _page(st), st.key)


def _kickoff_again() -> Move:
    return Move("decision", "Run the kickoff again", "Files changed since the last kickoff, so some findings are out of date.",
                "/kickoff", decision={"question": "Run the kickoff again on the current files?", "kind": "choice",
                                      "options": ["Run kickoff", "Not yet"]})


def _before_a_plan(s: Session, project: Project, settle: list[Finding]) -> Move:
    """The real sequence: upload -> kickoff -> settle findings -> draft the plan."""
    docs = s.exec(select(func.count()).select_from(Document).where(Document.project_id == project.id)).one()
    ko = project.settings.get("kickoff") or {}
    many = "s" if docs != 1 else ""
    if not docs:
        return Move("decision", "Upload the project documents",
                    "Upload the brief, specs and tool notes; the kickoff inventories and reconciles them before any plan.", "/kickoff",
                    decision={"question": "Upload the project documents to start the kickoff?", "kind": "choice",
                              "options": ["Upload documents", "Not yet"]})
    if ko.get("files_changed"):
        return _kickoff_again()
    if not ko or int(ko.get("documents", 0)) < docs:
        return Move("decision", "Run the kickoff",
                    f"{docs} document{many} uploaded{' since the last kickoff' if ko else ''}. Run the kickoff (inventory, map, "
                    "reconcile), then draft the plan.", "/kickoff",
                    decision={"question": f"Run the kickoff on the {docs} uploaded document{many}?", "kind": "choice",
                              "options": ["Run kickoff", "Upload more first"]})
    if settle:
        n = sum(f.kind == "contradiction" for f in settle)
        return Move("decision", "Settle the kickoff findings",
                    f"The kickoff left {n} contradiction(s) and {len(settle) - n} missing input(s) open. G1 needs each one resolved "
                    "or dismissed; then draft the plan.", "/kickoff/findings",
                    decision={"question": f"How should we settle: {settle[0].text}?", "kind": "input", "ref": settle[0].id})
    return Move("decision", "Draft the Master Execution Plan",
                "The kickoff is reconciled with nothing open. Draft the plan, then co-author and lock it with YES.", "/plan",
                decision={"question": "Draft the Master Execution Plan now?", "kind": "choice",
                          "options": ["Draft plan", "Upload more first"]})


def _waiting(s: Session, project: Project, gates: list[dict[str, Any]]) -> list[Move]:
    """Typed-YES decisions that don't come from the plan's steps."""
    out, currency = [], project.settings.get("currency", "USD")
    for a in s.exec(select(Action).where(Action.project_id == project.id, Action.status == "pending_approval")
                    .order_by(Action.created_at)):
        out.append(Move("decision", f"Approve or reject {a.tool} on {a.connector_name}",
                        f"It is waiting on your YES. Estimated cost: {currency} {a.estimated_cost:.2f}.", f"/approvals?card={a.id}",
                        decision={"question": f"Approve '{a.tool}' on {a.connector_name} for an estimated {currency} "
                                              f"{a.estimated_cost:.2f}? Type YES to approve.",
                                  "kind": "approve_action", "options": ["YES", "Reject"], "ref": a.id}))
    for j in s.exec(select(Job).where(Job.project_id == project.id, Job.kind != PLAN_BUILD,
                                      Job.status.in_(("slice_review", "proposed", "interrupted"))).order_by(Job.created_at)):
        title, q = {
            "slice_review": (f"Review the test batch of “{j.title}”",
                             f"The slice test of job '{j.title}' is done. Review its outputs, then type YES to run the remaining "
                             "items (text-only, no tools)."),
            "proposed": (f"Start or cancel the job “{j.title}”",
                         f"Job '{j.title}' is proposed ({j.effort.get('keyword') or j.kind}). Type YES to run its slice test only."),
            "interrupted": (f"Resume or cancel the job “{j.title}”", f"Job '{j.title}' was interrupted. Type YES to resume it."),
        }[j.status]
        out.append(Move("decision", title, "The job is waiting on you.", f"/jobs?job={j.id}",
                        decision={"question": q, "kind": "approve_job", "options": ["YES", "Cancel job"], "ref": j.id}))
    g = next((g for g in gates if g["status"] != "PASSED"), None)
    if g and g["status"] == "READY" and not g["open_steps"]:      # with steps still open, finishing those comes first
        out.append(Move("decision", f"Pass checkpoint {g['key']}, {g['title']}", "Everything it needs is done.", f"/gates#{g['key']}",
                        decision={"question": f"{g['key']} ({g['title']}) is ready. Type YES to pass it.",
                                  "kind": "approval_gate", "options": ["YES", "Not yet"], "ref": g["key"]}))
    return out


def moves(s: Session, project: Project, spec: PackSpec, gates: list[dict[str, Any]] | None = None) -> list[Move]:
    """Everything that wants the director's attention, the next move first. Never empty."""
    gates = gates_svc.evaluate(s, project, spec) if gates is None else gates
    settle = s.exec(select(Finding).where(Finding.project_id == project.id, Finding.status == "open",
                                          Finding.kind.in_(("contradiction", "missing_input"))).order_by(Finding.kind)).all()
    p = assignments._Plan(s, project)
    mine, nxt = assignments.assigned(s, project, p), p.next_step()
    off: list[Move] = []
    late: list[Move] = []
    reports: list[Move] = []
    for st in p.steps if p.locked else []:
        if p.status[st.key] in assignments.SETTLED:
            continue
        a, checks = mine.get(st.key, (None, []))
        if a and (c := assignments.drift(a, checks)):
            off.append(_drift(st, a, checks, c))
        elif a and (move := _report(st, a, checks)):
            reports.append(move)
    for st in sorted((x for x in p.steps if p.late(x)), key=lambda x: (x.due_on, x.order_index)):
        a, checks = mine.get(st.key, (None, []))
        ahead = p.before(st)
        todo = ahead[0] if ahead and (a.generates if a else p.must_generate(st)) else st       # held back: do what holds it first
        move = _step(p, todo, *mine.get(todo.key, (None, [])), gates)
        was = f"{_q(st)} was due on {st.due_on:%B} {st.due_on.day}, {st.due_on.year}"
        late.append(Move("late", move.title, f"{was}{'' if todo is st else ', and this comes before it'}.", move.page, todo.key))
    decisions = _waiting(s, project, gates)
    if p.plan is None:
        decisions.append(_before_a_plan(s, project, settle))
    elif not p.locked:
        decisions.append(Move("decision", "Finish and lock the plan", "Nothing is held to it until you lock it with YES.", "/plan",
                              decision={"question": "What should I adjust, cut or prioritize in the draft plan before we lock "
                                                    "Milestone 1 (type YES to lock as-is)?", "kind": "choice",
                                        "options": ["Lock with YES", "Edit the plan"], "ref": p.plan.id}))
    elif any(f.detail.get("outdated") for f in settle):
        decisions.append(_kickoff_again())
    elif settle:
        decisions.append(Move("decision", f"Settle: {settle[0].text}", "The plan can't rest on an open question.", "/kickoff/findings",
                              decision={"question": f"How should we settle: {settle[0].text}?", "kind": "input", "ref": settle[0].id}))
    last = []
    if p.locked and nxt:
        last = [_step(p, nxt, *mine.get(nxt.key, (None, [])), gates)]
    elif p.locked:
        last = [Move("done", "Everything in the plan is complete", "No step is open.", "/plan",
                     decision={"question": "Everything in the plan is complete. Close the project?", "kind": "choice",
                               "options": ["Close", "Add steps"]})]
    out: list[Move] = []
    for m in [*off, *late, *decisions, *reports, *last]:
        if not any(x.page == m.page for x in out):                # one line per thing, under its most pressing reason
            out.append(m)
    return out


def view(s: Session, project: Project, spec: PackSpec, gates: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    first, *rest = moves(s, project, spec, gates)
    waiting = [m.public() for m in rest if m.kind in ("drift", "late", "decision")]
    return {"next_move": first.public(), "also": waiting[:5], "also_more": max(0, len(waiting) - 5)}
