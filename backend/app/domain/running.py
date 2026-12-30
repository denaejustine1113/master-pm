"""Keep it running: the last stage of every project, once the finished work is delivered.

    set up once -> a routine of things that come due -> money in and out, month by month -> close it when it's over

* Co-PM keeps the list and says what is due. The director, or a tool the director runs, does it.
* A piece can be checked against the project's rules before it goes out (one metered Claude call). A problem holds that
  item until a newer check is clean or the director says it's fine.
* Closing keeps everything. A closed project can be opened again.
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlmodel import Session, select

from ..agents import stages as ai
from ..agents.llm import estimate_cost
from ..db.tables import BudgetEntry, MoneyEntry, Project, Routine, RoutineItem, utcnow
from . import assignments, audit, brain as brain_svc, build
from .build import text_of
from .errors import Conflict, Invalid, NotFound
from .plan import SETTLED

EVERY = ("once", "day", "week", "month")
MAX_ITEMS, MAX_PIECE, KEEP_LOG, OUT_MAX = 40, 40_000, 60, 3_000


def _soon() -> date:
    """The date where it is latest on Earth, so something due today shows up as due for everyone."""
    return (datetime.now(timezone.utc) + timedelta(hours=14)).date()


def next_due(day: date, every: str, anchor: int = 0) -> date | None:
    if every == "day":
        return day + timedelta(days=1)
    if every == "week":
        return day + timedelta(days=7)
    if every == "month":
        y, m = (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
        return date(y, m, min(anchor or day.day, calendar.monthrange(y, m)[1]))
    return None


# ------------------------------------------------------------------ reading
def get(s: Session, project_id: str) -> Routine | None:
    return s.get(Routine, project_id)


def items_of(s: Session, project_id: str) -> list[RoutineItem]:
    rows = s.exec(select(RoutineItem).where(RoutineItem.project_id == project_id, RoutineItem.active == True)  # noqa: E712
                  .order_by(RoutineItem.created_at)).all()
    return sorted((x for x in rows if x.due_on), key=lambda x: x.due_on)


def held(x: RoutineItem) -> bool:
    r = x.piece.get("result") if x.piece else None
    return bool(r and r["problems"] and not x.piece.get("accepted"))


def can_start(s: Session, project: Project) -> list[str]:
    """What is still in the way of calling the project finished. Empty: nothing."""
    p = assignments._Plan(s, project)
    if not p.locked:
        return ["Your plan isn't locked yet."]
    left = [x for x in p.rows if x.kind != "milestone" and p.status[x.key] not in SETTLED]
    parts = build.parts_of(s, project.id)
    now = build.phase(build._build(s, project), parts)
    return ([f"{len(left)} step{'s' if len(left) != 1 else ''} in your plan {'are' if len(left) != 1 else 'is'} still open."] if left else []) \
        + (["What you're building isn't turned on yet."] if now not in ("none", "on") else [])


def money(s: Session, project: Project) -> dict[str, Any]:
    """Income and spending by month. Spending counts what the director recorded and what Co-PM spent itself."""
    currency = project.settings.get("currency", "USD")
    months: dict[str, dict[str, float]] = {}

    def add(day: date, k: str, amount: float) -> None:
        row = months.setdefault(f"{day:%Y-%m}", {"income": 0.0, "spent": 0.0})
        row[k] += amount

    entries = s.exec(select(MoneyEntry).where(MoneyEntry.project_id == project.id).order_by(MoneyEntry.on_date.desc(), MoneyEntry.created_at.desc())).all()
    for e in entries:
        add(e.on_date, "income" if e.kind == "in" else "spent", e.amount)
    # Claude is always billed in dollars, so it only adds up with a dollar project.
    kinds = ("actual", "llm") if currency == "USD" else ("actual",)
    for b in s.exec(select(BudgetEntry).where(BudgetEntry.project_id == project.id, BudgetEntry.kind.in_(kinds))):
        if b.amount:
            add(b.at.date(), "spent", b.amount)
    rows = [{"month": k, "income": round(v["income"], 2), "spent": round(v["spent"], 2), "kept": round(v["income"] - v["spent"], 2)}
            for k, v in sorted(months.items())]
    return {"currency": currency, "months": rows, "trend": trend(rows, f"{assignments._today():%Y-%m}"),
            "entries": [e.model_dump(mode="json", exclude={"project_id"}) for e in entries[:200]]}


def trend(rows: list[dict[str, Any]], this_month: str) -> dict[str, str]:
    """Is income going up? Only whole months are compared, and only once there are two of them."""
    first = next((r["month"] for r in rows if r["income"] > 0), None)
    done = {r["month"]: r["income"] for r in rows if first and first <= r["month"] < this_month}
    last = _month_before(this_month)
    prev = _month_before(last)
    if first is None:
        return {"kind": "none", "text": "No income recorded yet."}
    if first > prev:
        return {"kind": "early", "text": "It's too early to tell. Co-PM compares whole months once there are two."}
    a, b = done.get(prev, 0.0), done.get(last, 0.0)
    kind = "up" if b > a else "down" if b < a else "flat"
    return {"kind": kind, "text": {"up": "Income is going up.", "down": "Income is going down.", "flat": "Income is staying the same."}[kind]}


def _month_before(m: str) -> str:
    y, n = int(m[:4]), int(m[5:])
    return f"{y - 1}-12" if n == 1 else f"{y}-{n - 1:02d}"


def rules_for(s: Session, project: Project) -> list[str]:
    return build.rule_lines(build._build(s, project).rules)


def _item_out(x: RoutineItem) -> dict[str, Any]:
    late = x.due_on < assignments._today()
    return {"id": x.id, "title": x.title, "who": x.who, "every": x.every, "due_on": x.due_on.isoformat(), "log": list(reversed(x.log)),
            "state": "fix" if held(x) else "late" if late else "due" if x.due_on <= _soon() else "later", "piece": x.piece or None}


def starting_point(s: Session, project: Project) -> dict[str, Any]:
    """The four answers, filled in from the plan for free. The director changes them before anything starts."""
    p = assignments._Plan(s, project)
    parts = build.parts_of(s, project.id)
    about = project.description.strip()
    names = ", ".join(x.name for x in parts)
    earns = ((p.plan.source.get("built_from") or {}).get("earns") or "").strip() if p.plan else ""
    today = assignments._today()
    return {"finished": f"{about + ': ' if about and names else about}{names}" or project.name,
            "items": [{"title": "Look at how the week went, and write down what came in and went out", "who": "You", "every": "week",
                       "due_on": (today + timedelta(days=7)).isoformat()}],
            "measure": ("Income first. " + earns).strip()}


def view(s: Session, project: Project) -> dict[str, Any]:
    r, st = get(s, project.id), brain_svc.status(s, project)
    done = s.exec(select(RoutineItem).where(RoutineItem.project_id == project.id)).all()
    log = sorted(({**e, "title": x.title} for x in done for e in x.log), key=lambda e: e["at"], reverse=True)[:30]
    return {"status": r.status if r else "none", "not_ready": can_start(s, project) if r is None else [],
            "finished": r.finished if r else "", "measure": r.measure if r else "",
            "started_at": r.started_at.isoformat() if r and r.started_at else None,
            "closed_at": r.closed_at.isoformat() if r and r.closed_at else None,
            "suggested": starting_point(s, project) if r is None or not r.started_at else None,
            "items": [_item_out(x) for x in items_of(s, project.id)], "log": log, "money": money(s, project),
            "advice": r.advice if r and r.advice and r.advice["status"] == "waiting" else None,
            "brain_enabled": st["enabled"], "ask_cost": estimate_cost(st["model"], 12_000, OUT_MAX)}


# ------------------------------------------------------------------ setting up
def _day(value: Any) -> date:
    try:
        return value if isinstance(value, date) else date.fromisoformat(str(value))
    except ValueError as exc:
        raise Invalid("Pick a day for it.") from exc


def _fill(x: RoutineItem, data: dict[str, Any]) -> None:
    if data.get("every") not in EVERY:
        raise Invalid("Choose how often: once, every day, every week or every month.")
    x.title, x.who = text_of(data.get("title"), "What has to happen", 200), text_of(data.get("who"), "Who does it", 120, False)
    day = _day(data.get("due_on"))
    if x.due_on != day or x.every != data["every"]:
        x.anchor_day = day.day
    x.every, x.due_on = data["every"], day


def start(s: Session, project: Project, finished: str, measure: str, items: list[dict[str, Any]], actor: str = "director") -> None:
    """Begin the routine. Works again after the project was closed."""
    r = get(s, project.id)
    if r and r.status == "running":
        raise Conflict("The routine is already running.")
    if (r is None) and (left := can_start(s, project)):
        raise Conflict("The project isn't finished yet.", open_items=left)
    have = items_of(s, project.id)
    if not items and not have:
        raise Invalid("Add at least one thing that has to keep happening.")
    if len(items) + len(have) > MAX_ITEMS:
        raise Invalid(f"Keep it to {MAX_ITEMS} things.")
    r = r or Routine(project_id=project.id)
    r.status, r.finished, r.measure = "running", text_of(finished, "What you finished"), text_of(measure, "How you'll know it's working")
    r.started_at, r.closed_at, r.updated_at = r.started_at or utcnow(), None, utcnow()
    s.add(r)
    for d in items:
        x = RoutineItem(project_id=project.id, title="")
        _fill(x, d)
        s.add(x)
    _status(s, project, "active")
    audit.record(s, project.id, actor, "routine.started", {"items": len(items) + len(have)})
    s.commit()


def _status(s: Session, project: Project, status: str) -> None:
    project.status, project.updated_at = status, utcnow()
    s.add(project)


def _running(s: Session, project: Project) -> Routine:
    r = get(s, project.id)
    if r is None or r.status != "running":
        raise Conflict("Start the routine first.")
    return r


def update(s: Session, project: Project, finished: str, measure: str, actor: str = "director") -> None:
    r = _running(s, project)
    r.finished, r.measure, r.updated_at = text_of(finished, "What you finished"), text_of(measure, "How you'll know it's working"), utcnow()
    s.add(r)
    audit.record(s, project.id, actor, "routine.changed", {})
    s.commit()


def close(s: Session, project: Project, actor: str = "director") -> None:
    """Nothing more comes due. Everything is kept, and it can be opened again."""
    r = get(s, project.id)
    if r is None:
        if left := can_start(s, project):
            raise Conflict("The project isn't finished yet.", open_items=left)
        r = Routine(project_id=project.id)
    if r.status == "closed":
        raise Conflict("This project is already closed.")
    r.status, r.closed_at, r.updated_at = "closed", utcnow(), utcnow()
    s.add(r)
    _status(s, project, "closed")
    audit.record(s, project.id, actor, "project.closed", {})
    s.commit()


def reopen(s: Session, project: Project, actor: str = "director") -> None:
    r = get(s, project.id)
    if r is None or r.status != "closed":
        raise Conflict("This project isn't closed.")
    if r.started_at:
        r.status, r.closed_at = "running", None
        today = assignments._today()
        for x in items_of(s, project.id):                # don't bury the director in everything missed while it was closed
            while x.every != "once" and x.due_on < today:
                x.due_on = next_due(x.due_on, x.every, x.anchor_day)
            s.add(x)
        s.add(r)
    else:
        s.delete(r)
    _status(s, project, "active")
    audit.record(s, project.id, actor, "project.opened_again", {})
    s.commit()


# ------------------------------------------------------------------ what comes due
def _item(s: Session, project: Project, item_id: str) -> RoutineItem:
    x = s.get(RoutineItem, item_id)
    if x is None or x.project_id != project.id or not x.active or not x.due_on:
        raise NotFound("That isn't in the routine any more.")
    return x


def save_item(s: Session, project: Project, data: dict[str, Any], item_id: str | None = None, actor: str = "director") -> RoutineItem:
    _running(s, project)
    if item_id is None and len(items_of(s, project.id)) >= MAX_ITEMS:
        raise Invalid(f"Keep it to {MAX_ITEMS} things.")
    x = _item(s, project, item_id) if item_id else RoutineItem(project_id=project.id, title="")
    _fill(x, data)
    s.add(x)
    audit.record(s, project.id, actor, "routine.item_saved", {"title": x.title, "every": x.every, "new": item_id is None})
    s.commit()
    return x


def remove_item(s: Session, project: Project, item_id: str, actor: str = "director") -> None:
    _running(s, project)
    x = _item(s, project, item_id)
    x.active = False
    s.add(x)
    audit.record(s, project.id, actor, "routine.item_removed", {"title": x.title})
    s.commit()


def finish_item(s: Session, project: Project, item_id: str, how: str, due_on: date, note: str = "", actor: str = "director") -> None:
    """Done, or skipped this time. `due_on` is the day the director saw, so a double click can't finish two turns."""
    _running(s, project)
    x = _item(s, project, item_id)
    if how not in ("done", "skipped"):
        raise Invalid("It's done or skipped.")
    if x.due_on != due_on:
        raise Conflict("This was already finished for that day.")
    if how == "done" and held(x):
        raise Conflict("It breaks one of your rules. Check a fixed version, or say it's fine as it is.")
    x.log = [*x.log, {"due_on": due_on.isoformat(), "at": build._now(), "how": how, "note": text_of(note, "The note", 1_000, False)}][-KEEP_LOG:]
    nxt, today = next_due(x.due_on, x.every, x.anchor_day), assignments._today()
    while nxt and nxt < today:                           # turns that were missed don't pile up
        nxt = next_due(nxt, x.every, x.anchor_day)
    x.due_on, x.piece = nxt, {}
    s.add(x)
    audit.record(s, project.id, actor, "routine.item_finished", {"title": x.title, "how": how, "next": str(nxt or "")})
    s.commit()


def check_piece(s: Session, project: Project, item_id: str, text: str, factory: Any) -> None:
    """One metered Claude call: does this piece break one of the project's rules? The text is kept either way."""
    _running(s, project)
    x = _item(s, project, item_id)
    text = text_of(text, "The piece", MAX_PIECE)
    x.piece = {"text": text, "at": build._now(), "result": None, "accepted": False}
    s.add(x)
    due = x.due_on
    user = ai.piece_prompt(project.name, x.title, rules_for(s, project), build.facts(s, project), text)
    s.commit()                                           # saved, and no lock held during the call
    out, _ = brain_svc._call(s, project, factory, "piece_check", "json", ai.PIECE_SYSTEM, user, schema=ai.PieceCheck,
                             effort="high", max_tokens=OUT_MAX)
    s.refresh(x)
    if x.due_on != due or x.piece.get("text") != text:
        raise Conflict("This changed while it was being checked. Check it again.")
    x.piece = {**x.piece, "result": settle_piece(out, text)}
    s.add(x)
    audit.record(s, project.id, "pm_agent", "routine.piece_checked", {"title": x.title, "problems": len(x.piece["result"]["problems"])})
    s.commit()


def settle_piece(out: ai.PieceCheck, piece: str) -> dict[str, Any]:
    """A problem counts only with words that are really in the piece. The others are shown as something to look at."""
    body, sure, unsure = assignments._plain(piece), [], []
    for p in out.problems[:5]:
        q = assignments._plain(p.piece_quote)
        ok = len(q) > 2 and q in body
        (sure if ok else unsure).append({"rule": p.rule, "note": p.note, "quote": p.piece_quote.strip() if ok else ""})
    return {"problems": sure, "unsure": unsure, "fix": out.fix.strip()[:4_000] if sure else ""}


def accept_piece(s: Session, project: Project, item_id: str, actor: str = "director") -> None:
    x = _item(s, project, item_id)
    if not held(x):
        raise Conflict("Nothing is holding this back.")
    x.piece = {**x.piece, "accepted": True}
    s.add(x)
    audit.record(s, project.id, actor, "routine.piece_accepted", {"title": x.title, "problems": [p["note"][:200] for p in x.piece["result"]["problems"]]})
    s.commit()


# ------------------------------------------------------------------ money
def add_money(s: Session, project: Project, kind: str, amount: float, on_date: date, note: str = "", actor: str = "director") -> None:
    if kind not in ("in", "out"):
        raise Invalid("It came in or went out.")
    if not 0 < amount < 1e12:
        raise Invalid("Enter an amount above 0.")
    if on_date > _soon():
        raise Invalid("That day hasn't come yet.")
    e = MoneyEntry(project_id=project.id, kind=kind, amount=round(amount, 2), on_date=on_date, note=text_of(note, "The note", 300, False))
    s.add(e)
    audit.record(s, project.id, actor, "money.recorded", {"kind": kind, "amount": e.amount, "on_date": str(on_date)})
    s.commit()


def remove_money(s: Session, project: Project, entry_id: str, actor: str = "director") -> None:
    e = s.get(MoneyEntry, entry_id)
    if e is None or e.project_id != project.id:
        raise NotFound("That entry is gone.")
    audit.record(s, project.id, actor, "money.removed", {"kind": e.kind, "amount": e.amount, "on_date": str(e.on_date), "note": e.note})
    s.delete(e)
    s.commit()


# ------------------------------------------------------------------ Claude's ideas (metered)
def suggest_routine(s: Session, project: Project, factory: Any) -> dict[str, Any]:
    """A first version of the four answers. Nothing is saved."""
    p, start_from = assignments._Plan(s, project), starting_point(s, project)
    data = {"about": project.description, "steps_done": [x.title for x in p.steps], "how_it_earns": start_from["measure"],
            "parts": [{"name": x.name, "purpose": x.purpose} for x in build.parts_of(s, project.id)],
            "rules": rules_for(s, project), "facts": build.facts(s, project)}
    s.commit()
    out, _ = brain_svc._call(s, project, factory, "routine", "json", ai.ROUTINE_SYSTEM, ai.stage_prompt(project.name, data),
                             schema=ai.SuggestedRoutine, effort="high", max_tokens=OUT_MAX)
    today = assignments._today()
    return {"finished": out.finished.strip()[:4_000], "measure": out.measure.strip()[:4_000],
            "items": [{"title": x.title.strip()[:200], "who": x.who.strip()[:120], "every": x.every,
                       "due_on": (next_due(today, x.every) or today + timedelta(days=7)).isoformat()} for x in out.items[:6] if x.title.strip()]}


def advise(s: Session, project: Project, factory: Any) -> None:
    r, m = _running(s, project), money(s, project)
    data = {"finished": r.finished, "measure": r.measure, "months": m["months"], "trend": m["trend"]["text"],
            "notes_on_money": [f"{e['on_date']} {e['kind']} {e['amount']} {e['note']}" for e in m["entries"][:60]],
            "routine": [{"title": x.title, "who": x.who, "every": x.every, "recent": x.log[-5:]} for x in items_of(s, project.id)],
            "rules": rules_for(s, project)}
    s.commit()
    out, _ = brain_svc._call(s, project, factory, "advice", "json", ai.ADVICE_SYSTEM, ai.stage_prompt(project.name, data),
                             schema=ai.Advice, effort="high", max_tokens=OUT_MAX)
    s.refresh(r)
    r.advice, r.updated_at = {"text": out.text.strip()[:2_000], "title": out.title.strip()[:200], "at": build._now(), "status": "waiting"}, utcnow()
    s.add(r)
    s.commit()


def answer_advice(s: Session, project: Project, take: bool, actor: str = "director") -> None:
    r = _running(s, project)
    if not r.advice or r.advice["status"] != "waiting":
        raise Conflict("There is no idea waiting for an answer.")
    if take:
        save_item(s, project, {"title": r.advice["title"], "who": "You", "every": "once", "due_on": assignments._today() + timedelta(days=7)}, actor=actor)
    r.advice = {**r.advice, "status": "added" if take else "dismissed"}
    s.add(r)
    s.commit()
