"""The one next move, worked out from live state. Home, the chat and the Plan page all show this answer.

Order: drift first, then late steps, then what is waiting on the director, then the next step in the plan.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlmodel import Session, func, select

from ..db.tables import Action, Assignment, CheckIn, Document, Finding, Job, PlanStep, Project
from . import assignments, build, context, gates as gates_svc, questions, running
from .jobs import PLAN_BUILD
from .packs import PackSpec

def cash(currency: str, amount: float) -> str:
    return f"${amount:,.2f}" if currency == "USD" else f"{currency} {amount:,.2f}"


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
        return Move("drift", f"Check the new report on {_q(st)}", f"The report before it was off track: {summary}", _page(st), st.key)
    return Move("drift", f"Get {_q(st)} back on track", summary, _page(st), st.key)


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
        return Move("step", f"Finish the checkpoint “{st.title}”", f"Still open: {'; '.join(left)}." if left else "", _page(st), st.key)
    who = a.platform if a and a.platform else "your AI"
    if a is None or p.plan.status != "locked":
        title = f"Write the instructions for {_q(st)}" if st.owner == "tool" else f"Start {_q(st)}"
        return Move("step", title, "It's the next step in your plan.", _page(st), st.key)
    if a.status == "draft":
        return Move("step", f"Lock the instructions for {_q(st)}", "They're written. The AI can start once you lock them.", _page(st), st.key)
    if (move := _report(st, a, checks)):
        return move
    if checks and checks[0].verdict == "on_track" and checks[0].assignment_version == a.version:
        return Move("step", f"Let {who} finish {_q(st)}, then check in again", checks[0].result.get("summary", ""), _page(st), st.key)
    return Move("step", f"Give {_q(st)} to {who}, then bring back its report", "The instructions are locked and ready to copy.", _page(st), st.key)


def _kickoff_again() -> Move:
    return Move("decision", "Have Co-PM read your files again", "Files changed since it last read them, so some questions are out of date.",
                "/kickoff", decision={"question": "Read your files again?", "kind": "choice",
                                      "options": ["Read them again", "Not yet"]})


def _before_a_plan(s: Session, project: Project, settle: list[Finding]) -> Move:
    """The real sequence: upload -> kickoff -> settle findings -> draft the plan."""
    docs = s.exec(select(func.count()).select_from(Document).where(Document.project_id == project.id)).one()
    ko = project.settings.get("kickoff") or {}
    many = "s" if docs != 1 else ""
    if not docs:
        return Move("decision", "Add your files",
                    "Anything you have: a brief, research, notes. Co-PM reads them and asks about whatever doesn't match, before any plan.", "/kickoff",
                    decision={"question": "Add your files to get started?", "kind": "choice",
                              "options": ["Add files", "Not yet"]})
    if ko.get("files_changed"):
        return _kickoff_again()
    if not ko or int(ko.get("documents", 0)) < docs:
        return Move("decision", "Have Co-PM read your files",
                    f"You added {docs} file{many}{' since it last read them' if ko else ''}. It goes through them for goals, rules, "
                    "tools and anything that clashes, then you write the plan together.", "/kickoff",
                    decision={"question": f"Read the {docs} file{many} you added?", "kind": "choice",
                              "options": ["Read my files", "Add more first"]})
    if settle:
        n = len(settle)
        return Move("decision", f"Answer {n} question{'s' if n != 1 else ''} from your files",
                    "Your files clash or leave something out. The plan needs your answers first.", "/kickoff/findings",
                    decision={"question": f"How should we settle: {settle[0].text}?", "kind": "input", "ref": settle[0].id})
    return Move("decision", "Make your plan",
                "Your files are read and nothing is left to settle. Next is a plan you can change, then lock with YES.", "/plan",
                decision={"question": "Make your plan now?", "kind": "choice", "options": ["Make the plan", "Add more files first"]})


def _waiting(s: Session, project: Project, gates: list[dict[str, Any]]) -> list[Move]:
    """Typed-YES decisions that don't come from the plan's steps."""
    out, currency = [], project.settings.get("currency", "USD")
    for a in s.exec(select(Action).where(Action.project_id == project.id, Action.status == "pending_approval")
                    .order_by(Action.created_at)):
        out.append(Move("decision", f"Say yes or no to “{a.tool.replace('_', ' ')}”",
                        f"It costs about {cash(currency, a.estimated_cost)} and waits for your YES.", f"/approvals?card={a.id}",
                        decision={"question": f"Run “{a.tool.replace('_', ' ')}” on {a.connector_name} for about "
                                              f"{cash(currency, a.estimated_cost)}? Type YES to approve.",
                                  "kind": "approve_action", "options": ["YES", "Reject"], "ref": a.id}))
    for j in s.exec(select(Job).where(Job.project_id == project.id, Job.kind != PLAN_BUILD,
                                      Job.status.in_(("slice_review", "proposed", "interrupted"))).order_by(Job.created_at)):
        title, q = {
            "slice_review": (f"Look at the test batch of “{j.title}”",
                             f"The test batch of “{j.title}” is done. Read its results, then type YES to run the remaining items."),
            "proposed": (f"Start or cancel the job “{j.title}”",
                         f"“{j.title}” is ready to start. Type YES to run its small test batch only."),
            "interrupted": (f"Resume or cancel the job “{j.title}”", f"“{j.title}” was interrupted. Type YES to resume it."),
        }[j.status]
        out.append(Move("decision", title, "The job is waiting for you.", f"/jobs?job={j.id}",
                        decision={"question": q, "kind": "approve_job", "options": ["YES", "Cancel job"], "ref": j.id}))
    g = next((g for g in gates if g["status"] != "PASSED"), None)
    if g and g["status"] == "READY" and not g["open_steps"]:      # with steps still open, finishing those comes first
        out.append(Move("decision", f"Pass the checkpoint “{g['title']}”", "Everything it needs is done.", f"/gates#{g['key']}",
                        decision={"question": f"The checkpoint “{g['title']}” is ready. Type YES to pass it.",
                                  "kind": "approval_gate", "options": ["YES", "Not yet"], "ref": g["key"]}))
    return out


def _building(s: Session, project: Project, gates: list[dict[str, Any]]) -> Move | None:
    """What the build needs next, once every checkpoint is passed."""
    parts = build.parts_of(s, project.id)
    if not parts or any(g["status"] != "PASSED" for g in gates):
        return None
    move = build.next_part_move(parts, build._build(s, project))
    return Move("step", move[0], move[1], f"/build/{move[2]}" if move[2] else "/build") if move else None


def _routine(s: Session, project: Project, kind: str) -> list[Move]:
    """What the routine asks for today: a piece that breaks a rule, something late, something due."""
    out, today, soon = [], assignments._today(), running._soon()
    for x in running.items_of(s, project.id):
        if running.held(x):
            state, title, why = "drift", f"Fix “{x.title}”", x.piece["result"]["problems"][0]["note"]
        elif x.due_on < today:
            state, title, why = "late", x.title, f"It was due on {x.due_on:%B} {x.due_on.day}."
        elif x.due_on <= soon:
            state, title, why = "decision", x.title, "It's due."
        else:
            continue
        if state == kind:
            out.append(Move(kind, title, why, f"/running?item={x.id}"))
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
    elif not p.locked and (n := questions.waiting(s, project, p)):
        decisions.append(Move("decision", f"Answer {n} question{'s' if n != 1 else ''} about your plan",
                              "Pick an answer or write your own. Your answers shape the work, so they come before you lock the plan.", "/plan"))
    elif not p.locked:
        decisions.append(Move("decision", "Finish and lock the plan", "Nothing is held to it until you lock it with YES.", "/plan",
                              decision={"question": "Is there anything to change in the draft plan before you lock it?", "kind": "choice",
                                        "options": ["Lock with YES", "Edit the plan"], "ref": p.plan.id}))
    elif any(f.detail.get("outdated") for f in settle):
        decisions.append(_kickoff_again())
    elif settle:
        decisions.append(Move("decision", f"Settle: {settle[0].text}", "The plan can't rest on an open question.", "/kickoff/findings",
                              decision={"question": f"How should we settle: {settle[0].text}?", "kind": "input", "ref": settle[0].id}))
    routine = running.get(s, project.id)
    if routine and routine.status == "closed":
        return [*_waiting(s, project, gates), Move("done", "This project is closed", "Everything in it is kept, and you can open it again.", "/running")]
    if routine:
        off += _routine(s, project, "drift")
        late += _routine(s, project, "late")
        decisions += _routine(s, project, "decision")
    last = []
    building = _building(s, project, gates) if p.locked else None
    if building:
        last = [building]
    elif p.locked and nxt:
        last = [_step(p, nxt, *mine.get(nxt.key, (None, [])), gates)]
    elif p.locked and routine:
        soonest = next(iter(running.items_of(s, project.id)), None)
        last = [Move("done", "Nothing is due right now",
                     f"Next is “{soonest.title}” on {soonest.due_on:%B} {soonest.due_on.day}." if soonest else "Nothing is in your routine.", "/running")]
    elif p.locked:
        last = [Move("done", "Your plan is finished. What happens now?",
                     "Set up what has to keep happening, or close the project.", "/running")]
    out: list[Move] = []
    for m in [*off, *late, *decisions, *reports, *last]:
        if not any(x.page == m.page for x in out):                # one line per thing, under its most pressing reason
            out.append(m)
    return out


def view(s: Session, project: Project, spec: PackSpec, gates: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    first, *rest = moves(s, project, spec, gates)
    waiting = [m.public() for m in rest if m.kind in ("drift", "late", "decision")]
    return {"next_move": first.public(), "also": waiting[:5], "also_more": max(0, len(waiting) - 5)}
