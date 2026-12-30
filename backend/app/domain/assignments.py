"""Assignments and check-ins: keep AI agents that work somewhere else on one step of the locked plan.

    assignment: draft -> locked (typed YES) -> changes need a reason and bump its version
    check-in:   the agent's report is saved -> checked against the assignment (one metered Brain call) -> kept

* Co-PM never contacts the agent. The director copies the assignment out and pastes the report back in.
* A step that makes the final work, spends money or can't be undone is held back: its text can't be copied until
  everything before it in the plan is done.
* Drift stays open until a newer report checks out, the director accepts it with a reason, or the step is cut.
* A check advises. Only the director marks a step done, and doing that is progress, not a change to the plan.
"""
from __future__ import annotations

import re
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlmodel import Session, select

from ..agents import checkin as ai
from ..agents.llm import estimate_cost
from ..db.tables import Assignment, CheckIn, Job, Plan, PlanStep, Project, utcnow
from . import audit, brain as brain_svc
from .auth import who
from .context import latest_plan
from .errors import ConfirmationRequired, Conflict, DomainError, Invalid, NotFound
from .ingestion import extract_text
from .plan import SETTLED, decisions, derived_statuses, steps_of

CONFIRM = "YES"
MAX_REPORT, MAX_FIELD, MAX_GOAL, MAX_LINES, CHECK_MAX = 60_000, 4_000, 12_000, 20, 5_000       # characters x3, lines, output tokens
FIELDS = ("platform", "goal", "deliverables", "off_limits", "done_when", "generates")
ALWAYS_OFF = ["Don't start any other step, even if it seems like the obvious next one.",
              "Don't change a decision that's already made. If you disagree with one, tell me."]
# Said of a step that isn't held back, and of one that is (there, part of this may be the job itself).
NOT_YET = ["Don't publish, send, buy, sign up for or delete anything.",
           "Don't start on the final work. It belongs to a later step."]
ONLY_THIS = ["Don't publish, send, buy, sign up for or delete anything this assignment doesn't ask for."]


# ------------------------------------------------------------------ the plan around a step
class _Plan:
    """The plan, its steps and where each one stands, read once per request."""

    def __init__(self, s: Session, project: Project):
        self.plan: Plan | None = latest_plan(s, project.id)
        self.rows: list[PlanStep] = steps_of(s, self.plan) if self.plan else []
        self.status = derived_statuses(s, project, self.plan, self.rows) if self.plan else {}
        self.locked = bool(self.plan and self.plan.status == "locked")
        self.about: dict[str, Any] = (self.plan.source.get("steps") or {}) if self.plan else {}
        self.steps = [x for x in self.rows if x.kind == "step" and self.status[x.key] != "cut"]

    def step(self, key: str) -> PlanStep:
        st = next((x for x in self.steps if x.key == key), None)
        if st is None:
            raise NotFound(f"No step {key} in the plan.")
        return st

    def before(self, st: PlanStep) -> list[PlanStep]:
        """Every step and checkpoint ahead of this one that isn't done yet."""
        return [x for x in self.rows if x.kind != "milestone" and x.order_index < st.order_index
                and self.status[x.key] not in SETTLED]

    def must_generate(self, st: PlanStep) -> bool:
        return bool((self.about.get(st.key) or {}).get("generates") or st.approval)

    def next_step(self) -> PlanStep | None:
        """The first thing in the plan, step or checkpoint, that isn't settled."""
        return next((x for x in self.rows if x.kind != "milestone" and self.status[x.key] not in SETTLED), None)

    def late(self, st: PlanStep) -> bool:
        return bool(st.due_on and st.due_on < _today() and self.status[st.key] not in SETTLED)


def _today() -> date:
    """The date where it is still earliest on Earth, so nothing is called late before its day has ended for everyone."""
    return (datetime.now(timezone.utc) - timedelta(hours=12)).date()


def _need_lock(p: _Plan) -> None:
    if not p.locked:
        raise Conflict("Lock the plan first. An assignment holds an agent to a plan that can't shift under it.")


def _step_text(st: PlanStep) -> str:
    return "\n".join([st.title, st.description, *st.deliverables])


def _of_step(s: Session, p: _Plan, key: str) -> Assignment | None:
    return s.exec(select(Assignment).where(Assignment.plan_id == p.plan.id, Assignment.step_key == key)).first() if p.plan else None


def _check_ins(s: Session, a: Assignment | None) -> list[CheckIn]:
    """Newest first."""
    return s.exec(select(CheckIn).where(CheckIn.assignment_id == a.id).order_by(CheckIn.created_at.desc())).all() if a else []


# ------------------------------------------------------------------ writing an assignment
def _limits(s: Session, p: _Plan) -> list[str]:
    """What the director said must never happen, when the plan was built from their documents."""
    job = s.get(Job, ((p.plan.source.get("built_from") or {}).get("job_id")) or "")
    text = (job.effort.get("answers") or {}).get("limits", "") if job else ""
    return [x.strip(" -*\t") for x in text.splitlines() if x.strip(" -*\t")]


def suggest(s: Session, project: Project, p: _Plan, st: PlanStep) -> dict[str, Any]:
    """A first version taken straight from the plan step. Costs nothing."""
    about, _, done = st.description.partition("Done when:")
    makes, goal = p.must_generate(st), "\n".join(x for x in (st.title, about.strip()) if x)
    decided = decisions(s, project, p.plan)
    if decided:                                          # whoever does the step has to know what is settled
        goal += "\n\nAlready decided:\n" + "\n".join(f"- {x}" for x in decided)
    return {"platform": "", "goal": goal[:MAX_GOAL], "done_when": done.strip(),
            "deliverables": list(st.deliverables), "generates": makes,
            "off_limits": _limits(s, p) + ALWAYS_OFF + (ONLY_THIS if makes else NOT_YET)}


def _clean_fields(data: dict[str, Any]) -> dict[str, Any]:
    out = {k: data[k] for k in FIELDS}
    for k in ("platform", "goal", "done_when"):
        out[k] = str(out[k]).strip()
        limit = MAX_GOAL if k == "goal" else MAX_FIELD
        if len(out[k]) > limit:
            raise Invalid(f"Keep each part under {limit:,} characters.")
    for k in ("deliverables", "off_limits"):
        out[k] = [str(x).strip() for x in out[k] if str(x).strip()]
        if len(out[k]) > MAX_LINES or any(len(x) > MAX_FIELD for x in out[k]):
            raise Invalid(f"Keep each list to {MAX_LINES} lines.")
    if not out["goal"] or not out["done_when"]:
        raise Invalid("An assignment needs a goal and a finish line, or there is nothing to check a report against.")
    return out


def save(s: Session, project: Project, key: str, data: dict[str, Any], reason: str = "", actor: str = "director") -> Assignment:
    """Create or edit a step's assignment. Once locked, a change needs a reason and makes a new version."""
    p = _Plan(s, project)
    _need_lock(p)
    st, a = p.step(key), _of_step(s, p, key)
    new = _clean_fields(data)
    new["generates"] = bool(new["generates"]) or p.must_generate(st)
    if a is None:
        a = Assignment(project_id=project.id, plan_id=p.plan.id, step_key=key)
    elif a.status == "locked":
        before = {k: getattr(a, k) for k in FIELDS}
        if before == new and a.step_text == _step_text(st):
            raise Invalid("Nothing changed.")
        if not reason.strip():
            raise Conflict("This assignment is locked. Say why it's changing.")
        a.changes = a.changes + [{"at": utcnow().isoformat(), "by": who(actor), "reason": reason.strip()[:1000],
                                  "version": a.version, "before": before}]
        a.version, a.step_text = a.version + 1, _step_text(st)
        audit.record(s, project.id, actor, "assignment.changed", {"step": key, "version": a.version, "reason": reason.strip()[:300]})
    for k, v in new.items():
        setattr(a, k, v)
    a.updated_at = utcnow()
    s.add(a)
    s.commit()
    return a


def lock(s: Session, project: Project, key: str, confirmation: str, actor: str = "director") -> Assignment:
    p = _Plan(s, project)
    _need_lock(p)
    st, a = p.step(key), _of_step(s, p, key)
    if a is None:
        raise NotFound("Save the assignment first.")
    if a.status == "locked":
        raise Conflict("This assignment is already locked.")
    if confirmation.strip() != CONFIRM:
        raise ConfirmationRequired('Locking the assignment needs the exact confirmation "YES".')
    a.status, a.locked_at, a.updated_at, a.step_text = "locked", utcnow(), utcnow(), _step_text(st)
    s.add(a)
    audit.record(s, project.id, actor, "assignment.locked", {"step": key, "version": a.version, "platform": a.platform})
    s.commit()
    return a


def as_text(project: Project, st: PlanStep, a: Assignment) -> str:
    """What the director pastes into the outside tool."""
    def bullets(xs: list[str]) -> str:
        return "\n".join(f"- {x}" for x in xs)

    parts = ["You are doing one step of a larger project. Do only this step, then stop.",
             f"PROJECT: {project.name}\nASSIGNMENT: {st.key}, version {a.version}", f"GOAL\n{a.goal}"]
    if a.deliverables:
        parts.append(f"WHAT TO HAND BACK\n{bullets(a.deliverables)}")
    parts.append(f"DONE WHEN\n{a.done_when}")
    if a.off_limits:
        parts.append(f"OFF LIMITS\n{bullets(a.off_limits)}")
    parts.append("If something is unclear or you think the step should change, stop and ask me. Don't decide it yourself.")
    parts.append("WHEN YOU STOP, REPORT BACK EXACTLY LIKE THIS\n"
                 f"Assignment: {st.key}, version {a.version}\nDone:\nNot done:\nMade (file names or links):\n"
                 "Decided or changed along the way:\nAnything outside the assignment:\nQuestions for me:")
    return "\n\n".join(parts)


# ------------------------------------------------------------------ check-ins
def read_file(filename: str, data: bytes) -> dict[str, str]:
    """The text of a report file, for the director to look over before saving it. The file itself isn't kept."""
    name = Path(filename or "file").name
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"report{Path(name).suffix.lower()}"
        path.write_bytes(data)
        text, status = extract_text(path)
    if status == "unsupported" or (status == "indexed" and not text.strip()):
        raise Invalid(f"Co-PM found no text it can read in {name}. Paste what the agent said instead.")
    if status != "indexed":
        raise Invalid(f"{name} couldn't be opened. Paste what the agent said instead.")
    return {"filename": name, "text": text.strip()}


def add_check_in(s: Session, project: Project, key: str, text: str, filename: str = "", actor: str = "director") -> CheckIn:
    p = _Plan(s, project)
    p.step(key)
    a = _of_step(s, p, key)
    if a is None or a.status != "locked":
        raise Conflict("Lock this step's assignment first, so there is something to check the report against.")
    text = text.strip()
    if not text:
        raise Invalid("Paste what the agent reported.")
    if len(text) > MAX_REPORT:
        raise Invalid(f"That is {len(text):,} characters and one check-in takes {MAX_REPORT:,}. Ask the agent for the "
                      "report format in the assignment, or paste it in parts.")
    c = CheckIn(project_id=project.id, assignment_id=a.id, assignment_version=a.version, text=text, filename=filename[:200])
    s.add(c)
    audit.record(s, project.id, actor, "checkin.saved", {"check_in_id": c.id, "step": key, "characters": len(text)})
    s.commit()
    return c


def _plain(text: str) -> str:
    text = text.translate(str.maketrans({"“": '"', "”": '"', "’": "'", "‘": "'", "–": "-", "—": "-"}))
    return re.sub(r"[\s*_`#>]+", " ", text).strip().casefold()


def settle(out: ai.CheckResult, report: str) -> dict[str, Any]:
    """Keep the reply honest: a quote counts only if it is in the report, and the verdict has to follow from the points."""
    body, points = _plain(report), []
    for x in out.points[:8]:
        quote = x.report_quote.strip()
        found = len(_plain(quote)) > 2 and _plain(quote) in body
        points.append({"kind": x.kind, "note": x.note, "assignment_part": x.assignment_part, "quote": quote if found else ""})
    outside = [x for x in points if x["kind"] == "outside" and x["quote"]]
    verdict, adjusted = out.verdict, ""
    if verdict == "on_track" and outside:
        verdict, adjusted = "drifting", "Claude's overall answer was “on track”, but it also quoted work outside the assignment."
    elif verdict == "drifting" and not outside:
        verdict, adjusted = "cant_tell", ("Claude's overall answer was “drifting”, but none of its quotes from the report "
                                          "show that. Read the report yourself.")
    elif verdict == "on_track" and not any(x["quote"] for x in points):
        verdict, adjusted = "cant_tell", "Claude's overall answer was “on track”, but it quoted nothing from the report to back that."
    return {"verdict": verdict, "adjusted": adjusted, "summary": out.summary, "points": points,
            "done_when_met": out.done_when_met, "questions": out.questions[:5], "next_move": out.next_move,
            "message": out.message.strip()}


def _prompt(s: Session, project: Project, p: _Plan, st: PlanStep, a: Assignment, c: CheckIn) -> str:
    earlier = [x for x in reversed(_check_ins(s, a)) if x.verdict and x.created_at < c.created_at][-3:]
    held = [f"{x.key} {x.title}" for x in p.before(st)] if a.generates else []
    return ai.check_prompt(project.name, as_text(project, st, a), held,
                           [{"key": x.key, "title": x.title, "status": p.status[x.key]} for x in p.rows if x.kind != "milestone"],
                           [{"verdict": x.verdict, "summary": x.result.get("summary", "")} for x in earlier], c.text,
                           [{"reason": x["reason"], "notes": x["notes"]} for x in a.accepted])


def check(s: Session, project: Project, check_in_id: str, factory: Any) -> CheckIn:
    """One metered Brain call. The report is already saved, so a failed check loses nothing and can be tried again."""
    c = s.get(CheckIn, check_in_id)
    if c is None or c.project_id != project.id:
        raise NotFound(f"No check-in {check_in_id}.")
    a, p = s.get(Assignment, c.assignment_id), _Plan(s, project)
    if c.assignment_version != a.version:
        raise Conflict("The assignment changed after this report. Ask the agent for a new one against the new version.")
    st = p.step(a.step_key)
    user = _prompt(s, project, p, st, a, c)
    s.commit()                                           # never hold the project's lock during the call
    try:
        out, usage = brain_svc._call(s, project, factory, "check_in", "json", ai.CHECK_SYSTEM, user,
                                     schema=ai.CheckResult, effort="high", max_tokens=CHECK_MAX)
    except DomainError as exc:
        c.error = exc.message
        s.add(c)
        s.commit()
        return c
    c.result, c.error, c.cost, c.checked_at = settle(out, c.text), "", round(c.cost + usage.cost_usd, 6), utcnow()
    c.verdict = c.result["verdict"]
    s.add(c)
    audit.record(s, project.id, "pm_agent", "checkin.checked", {"check_in_id": c.id, "step": a.step_key, "verdict": c.verdict})
    s.commit()
    return c


# ------------------------------------------------------------------ drift
def drift(a: Assignment | None, checks: list[CheckIn]) -> CheckIn | None:
    """The check that put this step on hold, if it still is. `checks` is newest first. A report that can't be judged,
    or hasn't been checked, settles nothing."""
    for c in checks if a else []:
        if c.verdict == "on_track" or (c.verdict == "drifting" and any(x["check_in_id"] == c.id for x in a.accepted)):
            return None
        if c.verdict == "drifting":
            return c
    return None


def accept_drift(s: Session, project: Project, key: str, reason: str, actor: str = "director") -> None:
    """The director is fine with what the agent did. Later checks are told, so the same thing isn't raised again."""
    p = _Plan(s, project)
    _need_lock(p)
    p.step(key)
    a = _of_step(s, p, key)
    c = drift(a, _check_ins(s, a))
    if c is None:
        raise Conflict("This step isn't drifting, so there is nothing to accept.")
    if not reason.strip():
        raise Invalid("Say why you're accepting the change.")
    notes = [x["note"] for x in c.result.get("points", []) if x["kind"] == "outside"]
    a.accepted = a.accepted + [{"at": utcnow().isoformat(), "by": who(actor), "reason": reason.strip()[:1000],
                                "check_in_id": c.id, "notes": notes}]
    a.updated_at = utcnow()
    s.add(a)
    audit.record(s, project.id, actor, "checkin.accepted", {"check_in_id": c.id, "step": key, "reason": reason.strip()[:300]})
    s.commit()


# ------------------------------------------------------------------ progress
def set_due(s: Session, project: Project, key: str, due_on: date | None, actor: str = "director") -> None:
    p = _Plan(s, project)
    _need_lock(p)
    st = p.step(key)
    before, st.due_on = st.due_on, due_on
    s.add(st)
    audit.record(s, project.id, actor, "step.due", {"step": key, "due_on": str(due_on or ""), "before": str(before or "")})
    s.commit()


def set_progress(s: Session, project: Project, key: str, status: str, note: str = "", actor: str = "director") -> None:
    """The director says where a step stands. The locked plan itself doesn't change, so this is not an amendment."""
    if status not in ("todo", "in_progress", "done"):
        raise Invalid("A step is to do, in progress or done.")
    p = _Plan(s, project)
    _need_lock(p)
    st = p.step(key)
    if status != "done" and p.status[key] == "skipped":
        raise Conflict("You passed the checkpoint after this step without it. Reopen the checkpoint, or mark the step done.")
    if status != "done" and st.status != "done" and p.status[key] == "done":
        raise Conflict("Co-PM counts this step as done because of something that already happened, such as a passed "
                       "checkpoint. It can't be reopened here.")
    a = _of_step(s, p, key)
    off = status == "done" and drift(a, _check_ins(s, a)) is not None
    if off and not note.strip():
        raise Conflict("The last check says the agent is drifting. Say why you're marking this step done anyway.")
    st.status = status
    s.add(st)
    audit.record(s, project.id, actor, "step.progress", {"step": key, "status": status, "note": note.strip()[:500],
                                                          **({"while_drifting": True} if off else {})})
    s.commit()


# ------------------------------------------------------------------ what the director sees
def _short(p: _Plan, st: PlanStep) -> dict[str, str]:
    return {"key": st.key, "title": st.title, "kind": st.kind}


def assigned(s: Session, project: Project, p: _Plan) -> dict[str, tuple[Assignment, list[CheckIn]]]:
    """step key -> its assignment and check-ins, newest first."""
    if not p.plan:
        return {}
    checks: dict[str, list[CheckIn]] = {}
    for c in s.exec(select(CheckIn).where(CheckIn.project_id == project.id).order_by(CheckIn.created_at.desc())):
        checks.setdefault(c.assignment_id, []).append(c)
    return {a.step_key: (a, checks.get(a.id, []))
            for a in s.exec(select(Assignment).where(Assignment.plan_id == p.plan.id))}


def _row(p: _Plan, st: PlanStep, a: Assignment | None, checks: list[CheckIn]) -> dict[str, Any]:
    waiting = p.before(st)
    makes = a.generates if a else p.must_generate(st)
    last = checks[0] if checks else None
    return {"key": st.key, "title": st.title, "description": st.description, "milestone": st.parent_key or "",
            "owner": st.owner, "status": p.status[st.key], "generates": makes,
            "waiting_on": [_short(p, x) for x in waiting], "held": makes and bool(waiting),
            "assignment": a.status if a else "none", "version": a.version if a else 0, "platform": a.platform if a else "",
            "mandatory": st.mandatory, "due_on": st.due_on.isoformat() if st.due_on else None, "late": p.late(st),
            "drifting": p.status[st.key] not in SETTLED and drift(a, checks) is not None,
            "check_ins": len(checks), "last_verdict": last.verdict if last else "",
            "last_check_in_at": last.created_at.isoformat() if last else None}


def overview(s: Session, project: Project) -> dict[str, Any]:
    p = _Plan(s, project)
    mine = assigned(s, project, p)
    return {"plan": p.plan.status if p.plan else "none",
            "milestones": [{"key": m.key, "title": m.title} for m in p.rows if m.kind == "milestone"],
            "steps": [_row(p, st, *mine.get(st.key, (None, []))) for st in p.steps]}


def detail(s: Session, project: Project, key: str) -> dict[str, Any]:
    p = _Plan(s, project)
    st = p.step(key)
    a = _of_step(s, p, key)
    checks, st_brain = _check_ins(s, a), brain_svc.status(s, project)
    row = _row(p, st, a, checks)
    ready = a is not None and a.status == "locked" and not row["held"]
    base = len(ai.CHECK_SYSTEM) + len(as_text(project, st, a) if a else "") + sum(len(x.title) + 20 for x in p.rows) + 1_500

    def est(chars: int) -> float:
        return estimate_cost(st_brain["model"], base + chars, CHECK_MAX)

    return {**row, "plan": p.plan.status, "fixed_generates": p.must_generate(st),
            "fields": {k: getattr(a, k) for k in FIELDS} if a else suggest(s, project, p, st),
            "locked_at": a.locked_at.isoformat() if a and a.locked_at else None, "changes": a.changes if a else [],
            "accepted": a.accepted if a else [],
            "step_changed": bool(a and a.status == "locked" and a.step_text != _step_text(st)),
            "text": as_text(project, st, a) if ready else "",
            "history": [{**c.model_dump(mode="json", exclude={"project_id", "assignment_id"}),
                         "result": c.result or None} for c in checks],
            "brain_enabled": st_brain["enabled"], "llm_remaining": st_brain["llm_remaining"],
            "check_cost": {"base": est(0), "per_1000_chars": round((est(10_000) - est(0)) / 10, 6)},
            "max_report": MAX_REPORT}


def late_steps(s: Session, project: Project) -> list[PlanStep]:
    p = _Plan(s, project)
    return [x for x in p.steps if p.late(x)]


def drifting(s: Session, project: Project, plan: Plan | None, status: dict[str, str]) -> list[str]:
    """Steps on hold: still open, and the agent's drift isn't settled."""
    if plan is None:
        return []
    locked_ones = s.exec(select(Assignment).where(Assignment.plan_id == plan.id, Assignment.status == "locked")).all()
    return sorted(a.step_key for a in locked_ones
                  if status.get(a.step_key) not in (*SETTLED, None) and drift(a, _check_ins(s, a)))
