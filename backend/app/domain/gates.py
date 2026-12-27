"""Milestone gates: ordered, rule- and checklist-backed, passed only by the director's typed YES.

Status is computed live: BLOCKED (an earlier gate has not passed), NOT_READY
(open items), READY (all rules pass and every checklist item is ticked), PASSED.
Steps still open before a gate don't block it, but passing it then needs a reason, and they are kept as skipped, not done.
Reopening a gate resets it and every later gate, and unfreezes their locks.
"""
from __future__ import annotations

from typing import Any

from sqlmodel import Session, select

from ..db.tables import Approval, Gate, Project, utcnow
from . import assignments, audit, context
from .auth import approval_fields, who
from .errors import ConfirmationRequired, Conflict, Invalid, NotFound
from .packs import PackSpec
from .plan import derived_statuses, open_before_gates, steps_of
from .rules import run_rules

CONFIRM = "YES"


def _gates(s: Session, project_id: str) -> list[Gate]:
    return s.exec(select(Gate).where(Gate.project_id == project_id).order_by(Gate.order_index)).all()


def _open_steps(s: Session, project: Project) -> dict[str, list[dict[str, Any]]]:
    plan = context.latest_plan(s, project.id)
    if plan is None:
        return {}
    steps = steps_of(s, plan)
    status = derived_statuses(s, project, plan, steps)
    off = assignments.drifting(s, project, plan, status)
    return {k: [{"key": x.key, "title": x.title, "drifting": x.key in off} for x in xs]
            for k, xs in open_before_gates(steps, status).items()}


def evaluate(s: Session, project: Project, spec: PackSpec) -> list[dict[str, Any]]:
    ctx = context.build(s, project, spec)
    out, prev_passed, open_steps = [], True, _open_steps(s, project)
    for g in _gates(s, project.id):
        results = run_rules(spec.rules, "gate", ctx, only=g.criteria.get("rules", []))
        missing = set(g.criteria.get("rules", [])) - {r["rule"] for r in results}
        results += [{"rule": k, "name": k, "severity": "block", "status": "fail",
                     "message": "Rule not defined by the active packs."} for k in sorted(missing)]
        checklist = [{**c, "checked": bool(g.checklist_state.get(c["id"]))} for c in g.criteria.get("checklist", [])]
        complete = all(r["status"] != "fail" or r["severity"] != "block" for r in results) and all(
            c["checked"] for c in checklist)
        if g.passed_at:
            status = "PASSED"
        elif not prev_passed:
            status = "BLOCKED"
        else:
            status = "READY" if complete else "NOT_READY"
        prev_passed = status == "PASSED"
        out.append({"key": g.key, "title": g.title, "description": g.description, "status": status,
                    "rule_results": results, "checklist": checklist, "locks": g.criteria.get("locks", []),
                    "passed_at": g.passed_at.isoformat() if g.passed_at else None, "approved_by": g.approved_by,
                    "approval_note": g.approval_note, "history": g.history,
                    "open_steps": [] if g.passed_at else open_steps.get(g.key, [])})
    return out


def _one(s: Session, project: Project, key: str) -> Gate:
    g = s.exec(select(Gate).where(Gate.project_id == project.id, Gate.key == key)).first()
    if g is None:
        raise NotFound(f"No gate {key}.")
    return g


def tick(s: Session, project: Project, key: str, item_id: str, checked: bool, actor: str = "director") -> Gate:
    g = _one(s, project, key)
    if g.passed_at:
        raise Conflict(f"{key} has passed; reopen it to change its checklist.")
    if item_id not in {c["id"] for c in g.criteria.get("checklist", [])}:
        raise NotFound(f"{key} has no checklist item {item_id}.")
    g.checklist_state = {**g.checklist_state, item_id: bool(checked)}
    s.add(g)
    audit.record(s, project.id, actor, "gate.checklist", {"gate": key, "item": item_id, "checked": checked})
    s.commit()
    return g


def approve(s: Session, project: Project, spec: PackSpec, key: str, confirmation: str, note: str = "",
            actor: str = "director") -> dict[str, Any]:
    if actor != "director":
        raise Conflict("Gates are approved by the director in standard interactive mode only.")
    if confirmation.strip() != CONFIRM:
        raise ConfirmationRequired('Gate approval needs the exact confirmation "YES".')
    state = {x["key"]: x for x in evaluate(s, project, spec)}
    if key not in state:
        raise NotFound(f"No gate {key}.")
    if state[key]["status"] != "READY":
        open_items = [r["name"] for r in state[key]["rule_results"] if r["status"] == "fail" and r["severity"] == "block"]
        open_items += [c["item"] for c in state[key]["checklist"] if not c["checked"]]
        raise Conflict(f"{key} is {state[key]['status']}.", open_items=open_items)
    left, note = state[key]["open_steps"], note.strip()
    if left and not note:
        raise Conflict(f"{len(left)} earlier step{'s are' if len(left) > 1 else ' is'} still open. Finish "
                       f"{'them' if len(left) > 1 else 'it'} first, or say why you're passing {key} anyway.", open_steps=left)
    skipped = [{"key": x["key"], "title": x["title"]} for x in left]
    g = _one(s, project, key)
    g.passed_at, g.approved_by, g.approval_note = utcnow(), who(actor), note
    g.history = g.history + [{"at": g.passed_at.isoformat(), "event": "passed", "by": who(actor), "note": note,
                              **({"skipped": skipped} if skipped else {})}]
    s.add(g)
    s.add(Approval(project_id=project.id, target_type="gate", target_id=g.id, decision="approve",
                   confirmation=CONFIRM, note=note, **approval_fields(actor)))
    audit.record(s, project.id, actor, "gate.passed", {"gate": key, "note": note, **({"skipped": [x["key"] for x in skipped]} if skipped else {})})
    s.commit()
    return {x["key"]: x for x in evaluate(s, project, spec)}[key]


def reopen(s: Session, project: Project, key: str, reason: str, actor: str = "director") -> list[str]:
    if not reason.strip():
        raise Invalid("Reopening a gate needs a reason.")
    gates = _gates(s, project.id)
    if key not in {g.key for g in gates}:
        raise NotFound(f"No gate {key}.")
    reset, hit = [], False
    for g in gates:
        hit = hit or g.key == key
        if hit and g.passed_at:
            g.passed_at, g.approved_by = None, ""
            g.history = g.history + [{"at": utcnow().isoformat(), "event": "reopened", "by": who(actor),
                                      "reason": reason, "trigger": key}]
            s.add(g)
            reset.append(g.key)
    audit.record(s, project.id, actor, "gate.reopened", {"gate": key, "reset": reset, "reason": reason})
    s.commit()
    return reset


def locked_state_docs(s: Session, project_id: str) -> dict[str, str]:
    """state doc name -> gate key that froze it."""
    out = {}
    for g in _gates(s, project_id):
        if g.passed_at:
            for name in g.criteria.get("locks", []):
                out.setdefault(name, g.key)
    return out
