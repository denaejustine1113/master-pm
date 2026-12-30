"""Change things by telling Co-PM in the chat.

Claude reads the director's message and proposes changes. Nothing is changed until the director says yes to the exact
before and after shown. Each change then goes through the same function the screens use, so locks, required reasons,
versions and the history all still apply. A yes can be undone while nothing else has changed the same thing.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from sqlmodel import Session

from ..db.tables import Project, Turn
from . import assignments, audit, build, plan as plan_svc, state as state_svc
from .errors import Conflict, DomainError, Invalid, NotFound
from .packs import PackSpec

MAX_CHANGES = 8
STEP_FIELDS = {"title": "Name of the step", "description": "What to do", "deliverables": "What it delivers", "priority": "How urgent"}
GUIDE_FIELDS = {"goal": "Goal", "done_when": "Done when", "off_limits": "Off limits", "deliverables": "What it hands back", "platform": "Which AI"}
PART_FIELDS = {"name": "Name of the part", "purpose": "What it has to do", "maker": "Who makes it"}
LISTS = {"deliverables", "off_limits"}


def _lines(text: str) -> list[str]:
    return [x.strip(" -*\t") for x in text.splitlines() if x.strip(" -*\t")]


def _show(v: Any) -> str:
    return "\n".join(str(x) for x in v) if isinstance(v, list) else "" if v is None else str(v)


def _words(name: str) -> str:
    return name.replace("_", " ").strip().capitalize()


# ------------------------------------------------------------------ what can be changed
def changeable(s: Session, project: Project, spec: PackSpec) -> dict[str, Any]:
    """What Claude may propose to change, with the values as they are now."""
    p = assignments._Plan(s, project)
    mine = assignments.assigned(s, project, p)
    open_steps = [x for x in p.steps if p.status[x.key] not in plan_svc.SETTLED]
    return {
        "fact": [{"target": d["name"], "title": d["title"], "fields": {k: d["data"].get(k) for k in (d["schema"].get("properties") or {})}}
                 for d in state_svc.describe(s, project, spec)],
        "step": [{"target": x.key, "title": x.title, "description": x.description, "deliverables": x.deliverables, "priority": x.priority,
                  "due_date": str(x.due_on or "")} for x in open_steps[:60]],
        "stages_for_new_steps": [{"target": m.key, "title": m.title} for m in p.rows if m.kind == "milestone" and p.status[m.key] != "done"],
        "instructions": [{"target": k, **{f: getattr(a, f) for f in GUIDE_FIELDS}} for k, (a, _) in mine.items() if k in {x.key for x in open_steps}][:30],
        "part": [{"target": x.key, **{f: getattr(x, f) for f in PART_FIELDS}} for x in build.parts_of(s, project.id)],
    }


def _fact(s: Session, project: Project, spec: PackSpec, target: str, name: str) -> tuple[dict[str, Any], dict[str, Any]]:
    d = next((x for x in state_svc.describe(s, project, spec) if x["name"] == target), None)
    prop = ((d["schema"].get("properties") or {}).get(name) if d else None)
    if d is None or prop is None:
        raise Invalid("Co-PM doesn't know that fact.")
    return d, prop


def _typed(prop: dict[str, Any], text: str) -> Any:
    kind = prop.get("type")
    if kind == "string":
        return text.strip()
    if kind == "array" and (prop.get("items") or {}).get("type", "string") == "string":
        return _lines(text)
    if kind in ("number", "integer"):
        try:
            return int(text) if kind == "integer" else float(text)
        except ValueError as exc:
            raise Invalid("That needs to be a number.") from exc
    raise Invalid("Change this one on its own page.")


def read(s: Session, project: Project, spec: PackSpec, kind: str, target: str, name: str) -> tuple[str, Any]:
    """(what it is called on screen, its value now)"""
    if kind == "fact":
        d, prop = _fact(s, project, spec, target, name)
        return f"{d['title']}: {prop.get('title') or _words(name)}", d["data"].get(name)
    if kind == "part":
        if name not in PART_FIELDS:
            raise Invalid("Change that on the part's own page.")
        x = build.find(s, project, target)
        return f"{x.name}: {PART_FIELDS[name]}", getattr(x, name)
    p = assignments._Plan(s, project)
    if kind == "new_step":
        m = next((x for x in p.rows if x.key == target and x.kind == "milestone"), None)
        if m is None:
            raise Invalid("There is no such stage in your plan.")
        return f"New step in “{m.title}”", None
    st = p.step(target)
    if kind == "due_date":
        return f"Due date of “{st.title}”", st.due_on.isoformat() if st.due_on else ""
    if kind == "step" and name in STEP_FIELDS:
        return f"“{st.title}”: {STEP_FIELDS[name]}", getattr(st, name)
    if kind == "instructions" and name in GUIDE_FIELDS:
        a = assignments._of_step(s, p, target)
        if a is None:
            raise Invalid("That step has no written instructions yet.")
        return f"Instructions for “{st.title}”: {GUIDE_FIELDS[name]}", getattr(a, name)
    raise Invalid("That can't be changed from the chat.")


def _value(s: Session, project: Project, spec: PackSpec, kind: str, target: str, name: str, text: str) -> Any:
    if kind == "fact":
        return _typed(_fact(s, project, spec, target, name)[1], text)
    if kind == "due_date":
        try:
            return date.fromisoformat(text.strip()).isoformat() if text.strip() else ""
        except ValueError as exc:
            raise Invalid("That isn't a day Co-PM can read.") from exc
    if name in LISTS:
        return _lines(text)
    value = text.strip()
    if name == "priority" and value not in plan_svc.PRIORITIES:
        raise Invalid("A step is high, normal or low priority.")
    if not value and name not in ("description", "platform", "maker"):
        raise Invalid("That can't be empty.")
    return value


def _blocked(s: Session, project: Project, spec: PackSpec, kind: str, target: str) -> tuple[str, str]:
    """(why it can't be changed right now, the page that opens it)"""
    if kind == "fact" and (gate := state_svc.locked_state_docs(s, project.id).get(target)):
        return "It's locked by a checkpoint you passed. Reopen that checkpoint to change it.", f"/gates#{gate}"
    if kind == "due_date" and not assignments._Plan(s, project).locked:
        return "Due dates start once the plan is locked.", "/plan"
    return "", ""


# ------------------------------------------------------------------ proposing
def propose(s: Session, project: Project, spec: PackSpec, wanted: list[Any]) -> dict[str, Any] | None:
    """Turn Claude's ideas into exact changes to show. Anything that doesn't fit the project is left out and counted."""
    rows, left_out, seen = [], 0, set()
    for w in wanted[:MAX_CHANGES]:
        name = "title" if w.kind == "new_step" else "due_date" if w.kind == "due_date" else w.field
        try:
            label, before = read(s, project, spec, w.kind, w.target, name)
            after = _value(s, project, spec, w.kind, w.target, name, w.value)
        except DomainError:
            left_out += 1
            continue
        if after == before or (w.kind != "new_step" and (w.kind, w.target, name) in seen):
            continue
        seen.add((w.kind, w.target, name))
        why, page = _blocked(s, project, spec, w.kind, w.target)
        rows.append({"kind": w.kind, "target": w.target, "field": name, "label": label, "before": before, "after": after,
                     "before_text": _show(before), "after_text": _show(after), "blocked": why, "page": page, "made": "", "error": ""})
    if not rows and not left_out:
        return None
    return {"status": "waiting" if any(not r["blocked"] for r in rows) else "blocked", "changes": rows, "left_out": left_out + max(0, len(wanted) - MAX_CHANGES)}


# ------------------------------------------------------------------ saying yes, no or undo
def _write(s: Session, home: Path, project: Project, spec: PackSpec, c: dict[str, Any], value: Any, reason: str) -> str:
    """Make one change through the function its screen uses. Returns the key of a step it added."""
    kind, target, name = c["kind"], c["target"], c["field"]
    if kind == "fact":
        d = state_svc.get(s, project, target)
        data = {k: v for k, v in d.data.items() if k != name} if value is None else {**d.data, name: value}
        state_svc.put(s, home, project, spec, target, data, d.version, reason)
    elif kind == "step":
        plan_svc.update_step(s, project, target, {name: value}, reason)
    elif kind == "new_step":
        return plan_svc.add_step(s, project, target, value, reason=reason).key
    elif kind == "due_date":
        assignments.set_due(s, project, target, date.fromisoformat(value) if value else None)
    elif kind == "instructions":
        a = assignments._of_step(s, assignments._Plan(s, project), target)
        if a is None:
            raise NotFound("Those instructions are gone.")
        assignments.save(s, project, target, {**{k: getattr(a, k) for k in assignments.FIELDS}, name: value}, reason)
    elif kind == "part":
        build.update_part(s, project, target, {name: value})
    return ""


def answer(s: Session, home: Path, project: Project, spec: PackSpec, turn_id: str, what: str, actor: str = "director") -> Turn:
    """yes: make the changes shown. no: drop them. undo: put back what a yes changed."""
    t = s.get(Turn, turn_id)
    if t is None or t.project_id != project.id:
        raise NotFound("That message is gone.")
    prop = t.response.get("proposal")
    need = {"yes": "waiting", "no": "waiting", "undo": "changed"}.get(what)
    if need is None:
        raise Invalid("Answer yes, no or undo.")
    if not prop or prop["status"] != need:
        raise Conflict("This was already answered." if prop else "There is nothing to change here.")
    rows = [dict(c) for c in prop["changes"]]
    said = t.user_message.strip()[:200]
    if what == "no":
        return _save(s, t, {**prop, "status": "declined"})
    todo = [c for c in rows if not c["blocked"]] if what == "yes" else [c for c in reversed(rows) if c["made"]]
    # First make sure all of it still stands, so a yes never lands on something that moved since it was shown.
    for c in todo:
        if c["kind"] == "new_step":
            continue
        _, now = read(s, project, spec, c["kind"], c["target"], c["field"])
        if now != (c["before"] if what == "yes" else c["after"]):
            raise Conflict(f"{c['label']} has changed since then. " + ("Ask again to see it as it is now." if what == "yes" else "Change it on its own page."))
    for c in todo:
        try:
            if what == "yes":
                c["made"] = _write(s, home, project, spec, c, c["after"], f"You said in the chat: {said}") or "yes"
            elif c["kind"] == "new_step":
                plan_svc.cut_step(s, project, c["made"], "Undone in the chat")
                c["made"] = ""
            else:
                _write(s, home, project, spec, c, c["before"], "Undone in the chat")
                c["made"] = ""
            c["error"] = ""
        except DomainError as exc:
            s.rollback()
            c["error"] = exc.message
    made = any(c["made"] for c in rows)
    audit.record(s, project.id, actor, "chat.changed" if what == "yes" else "chat.undone",
                 {"changes": [c["label"][:200] for c in todo if not c["error"]], "failed": sum(bool(c["error"]) for c in todo)})
    return _save(s, t, {**prop, "changes": rows, "status": ("changed" if made else "waiting") if what == "yes" else ("changed" if made else "undone")})


def _save(s: Session, t: Turn, prop: dict[str, Any]) -> Turn:
    t.response = {**t.response, "proposal": prop}
    s.add(t)
    s.commit()
    return t

