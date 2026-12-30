"""Master Execution Plan: draft from the pack template, tailor from findings, co-author, lock.

Hierarchy: milestone -> steps -> (optional) gate at the end of the milestone.
Mandatory steps and gates cannot be cut. After the YES lock (Milestone 1),
every change is an amendment with a reason and bumps the plan version.
"""
from __future__ import annotations

from typing import Any

from sqlmodel import Session, select

from ..db.tables import Approval, Finding, Gate, Plan, PlanStep, Project, utcnow
from . import audit
from .auth import approval_fields, who
from .context import latest_plan, state_validity
from .effort import step_effort_allowed
from .errors import ConfirmationRequired, Conflict, Invalid, NotFound
from .packs import PackSpec

CONFIRM = "YES"
EDITABLE = {"title", "description", "deliverables", "owner", "effort", "priority", "notes", "status", "depends_on"}
OWNERS, EFFORTS = {"me", "pm_agent", "tool"}, {"standard_high", "ultrathink", "ultracode_single_task"}
SETTLED = ("done", "cut", "skipped")                # nothing left to do; skipped = the checkpoint after it was passed anyway
STATUSES, PRIORITIES = {"todo", "in_progress", "blocked", "done"}, {"high", "normal", "low"}


def steps_of(s: Session, plan: Plan) -> list[PlanStep]:
    return s.exec(select(PlanStep).where(PlanStep.plan_id == plan.id).order_by(PlanStep.order_index)).all()


def require_plan(s: Session, project: Project) -> Plan:
    p = latest_plan(s, project.id)
    if p is None:
        raise NotFound("No plan yet: run the kickoff and draft the plan first.")
    return p


def replace_draft(s: Session, project: Project) -> int:
    """Remove the current draft, if any, and return the next version number. A locked plan is never replaced."""
    old = latest_plan(s, project.id)
    if old and old.status == "locked":
        raise Conflict("The plan is locked. Amend it instead of re-drafting.")
    if not old:
        return 1
    for st in steps_of(s, old):
        s.delete(st)
    s.flush()                          # steps first: they reference the plan
    s.delete(old)
    s.flush()
    return old.version + 1


def finding_steps(findings: list[Finding], parent: str) -> list[dict[str, Any]]:
    """Open gaps and contradictions become the director's own steps in the first milestone."""
    out = []
    for letter, kind, verb in (("P", "missing_input", "Provide"), ("R", "contradiction", "Resolve")):
        for j, f in enumerate([f for f in findings if f.kind == kind], 1):
            out.append({"key": f"{parent}.{letter}{j}", "parent_key": parent, "kind": "step", "title": f"{verb}: {f.text}",
                        "owner": "me", "priority": "high", "notes": f"finding {f.id}",
                        "deliverables": [f.text] if letter == "P" else ["Chosen value recorded on the finding"]})
    return out


def decisions(s: Session, project: Project, plan: Plan | None) -> list[str]:
    """What the director has decided, as "question: answer": their answers in the plan and on what their files left open."""
    found = s.exec(select(Finding).where(Finding.project_id == project.id, Finding.status == "resolved",
                                         Finding.kind.in_(("missing_input", "contradiction", "question"))).order_by(Finding.created_at)).all()
    out = [(f.text, f.resolution) for f in found]
    asked = (plan.source.get("questions") or {}) if plan else {}
    out += [(asked[x.key]["question"], asked[x.key]["answer"]) for x in (steps_of(s, plan) if asked else [])
            if x.status != "cut" and (asked.get(x.key) or {}).get("answer")]
    return [f"{q} {' '.join(a.split())}" if q.endswith("?") else f"{q}: {' '.join(a.split())}" for q, a in out if a.strip()]


def draft(s: Session, project: Project, spec: PackSpec, actor: str = "pm_agent") -> Plan:
    if not spec.plan_template:
        raise Invalid("The active packs define no plan template.")
    version = replace_draft(s, project)
    findings = s.exec(select(Finding).where(Finding.project_id == project.id, Finding.status == "open")).all()
    kickoff = project.settings.get("kickoff") or {}
    gate_titles = {g.key: g.title for g in spec.gates}
    plan = Plan(project_id=project.id, version=version,
                source={"packs": project.packs, "tailored_from": {"open_findings": len(findings),
                                                                  "kickoff_mode": kickoff.get("mode")}})
    s.add(plan)
    s.flush()
    order, prev_gate = 0, None

    def add(**kw) -> PlanStep:
        nonlocal order
        order += 1
        st = PlanStep(plan_id=plan.id, order_index=order, **kw)
        s.add(st)
        return st

    for mi, m in enumerate(spec.plan_template):
        add(key=m.key, kind="milestone", title=m.title, description=m.description, gate_key=m.gate,
            depends_on=[prev_gate] if prev_gate else [], owner="pm_agent")
        keys = []
        for i, t in enumerate(m.steps, 1):
            k = f"{m.key}.{i}"
            keys.append(k)
            add(key=k, parent_key=m.key, kind="step", title=t.title, description=t.description,
                deliverables=t.deliverables, owner=t.owner, effort=t.effort, approval=t.approval,
                mandatory=t.mandatory, priority=t.priority, gate_key=m.gate, completes_on=t.completes_on,
                depends_on=[prev_gate] if (prev_gate and i == 1) else ([keys[-2]] if i > 1 else []))
        if mi == 0:                                    # tailoring lands in the first milestone
            for row in finding_steps(findings, m.key):
                keys.append(row["key"])
                add(**row)
            if kickoff.get("ultracode_recommended"):
                add(key=f"{m.key}.U", parent_key=m.key, kind="step",
                    title="Optional: single-task parallel read-and-reconcile pass", owner="me",
                    effort="ultracode_single_task", priority="low",
                    description=(kickoff.get("effort") or {}).get("keyword", ""),
                    notes="Runs only after explicit confirmation; text processing only.")
        if m.gate:
            add(key=m.gate, parent_key=m.key, kind="gate", title=gate_titles.get(m.gate, m.gate), owner="me",
                approval="gate", mandatory=True, gate_key=m.gate, depends_on=keys)
            prev_gate = m.gate
    audit.record(s, project.id, actor, "plan.drafted", {"plan_id": plan.id, "version": version, "steps": order})
    s.commit()
    return plan


def _amend(s: Session, project: Project, plan: Plan, reason: str | None, what: str, actor: str) -> None:
    if plan.status == "locked":
        if not (reason and reason.strip()):
            raise Conflict("The plan is locked (Milestone 1). Changes need an amendment reason.")
        plan.amendments = plan.amendments + [{"at": utcnow().isoformat(), "by": who(actor), "change": what,
                                              "reason": reason}]
        plan.version += 1
    plan.updated_at = utcnow()
    s.add(plan)
    audit.record(s, project.id, actor, "plan.amended" if plan.status == "locked" else "plan.edited",
                 {"change": what, "reason": reason or ""})


def _get_step(s: Session, plan: Plan, key: str) -> PlanStep:
    st = s.exec(select(PlanStep).where(PlanStep.plan_id == plan.id, PlanStep.key == key)).first()
    if st is None:
        raise NotFound(f"No step {key}.")
    return st


def update_step(s: Session, project: Project, key: str, changes: dict[str, Any], reason: str | None = None,
                actor: str = "director") -> PlanStep:
    plan = require_plan(s, project)
    st = _get_step(s, plan, key)
    bad = set(changes) - EDITABLE
    if bad:
        raise Invalid(f"Not editable: {sorted(bad)}")
    checks = {"owner": OWNERS, "effort": EFFORTS, "status": STATUSES, "priority": PRIORITIES}
    for f, allowed in checks.items():
        if f in changes and changes[f] not in allowed:
            raise Invalid(f"{f} must be one of {sorted(allowed)}" + (" (use cut to cut a step)" if f == "status" else ""))
    if st.kind == "gate" and "status" in changes:
        raise Conflict("Gate step status follows the gate itself; approve the gate instead.")
    if "effort" in changes and (why := step_effort_allowed(changes["effort"], st.kind, st.approval)):
        raise Invalid(why)
    if "depends_on" in changes:
        _check_deps(s, plan, key, changes["depends_on"])
    _amend(s, project, plan, reason, f"update {key}: {sorted(changes)}", actor)
    for k, v in changes.items():
        setattr(st, k, v)
    s.add(st)
    s.commit()
    return st


def _check_deps(s: Session, plan: Plan, key: str, deps: list[str]) -> None:
    pos = {x.key: x.order_index for x in steps_of(s, plan)}
    for d in deps:
        if d not in pos:
            raise Invalid(f"Unknown dependency {d}.")
        if pos[d] >= pos[key]:
            raise Invalid(f"{key} cannot depend on {d}, which comes after it.")


def cut_step(s: Session, project: Project, key: str, reason: str | None = None, actor: str = "director") -> PlanStep:
    plan = require_plan(s, project)
    st = _get_step(s, plan, key)
    if st.mandatory or st.kind in ("gate", "milestone"):
        raise Conflict(f"{key} is mandatory (gate, milestone or invariant-required) and cannot be cut.")
    _amend(s, project, plan, reason, f"cut {key}", actor)
    st.status = "cut"
    s.add(st)
    s.commit()
    return st


def add_step(s: Session, project: Project, parent_key: str, title: str, after_key: str | None = None,
             fields: dict[str, Any] | None = None, reason: str | None = None, actor: str = "director") -> PlanStep:
    plan = require_plan(s, project)
    parent = _get_step(s, plan, parent_key)
    if parent.kind != "milestone":
        raise Invalid("Steps are added under a milestone.")
    fields = fields or {}
    if set(fields) - (EDITABLE | {"approval"}):
        raise Invalid(f"Unknown fields: {sorted(set(fields) - EDITABLE)}")
    if why := step_effort_allowed(fields.get("effort", "standard_high"), "step", fields.get("approval", "")):
        raise Invalid(why)
    steps = steps_of(s, plan)
    n = 1 + sum(1 for x in steps if x.parent_key == parent_key and x.key.startswith(f"{parent_key}.X"))
    key = f"{parent_key}.X{n}"
    children = [x for x in steps if x.parent_key == parent_key and x.kind != "gate"]
    anchor = _get_step(s, plan, after_key) if after_key else (children[-1] if children else parent)
    _amend(s, project, plan, reason, f"add {key}", actor)
    for x in steps:
        if x.order_index > anchor.order_index:
            x.order_index += 1
            s.add(x)
    st = PlanStep(plan_id=plan.id, key=key, parent_key=parent_key, kind="step", title=title,
                  order_index=anchor.order_index + 1, gate_key=parent.gate_key, **fields)
    s.add(st)
    gate = next((x for x in steps if x.parent_key == parent_key and x.kind == "gate"), None)
    if gate:
        gate.depends_on = gate.depends_on + [key]
        s.add(gate)
    s.commit()
    return st


def reorder(s: Session, project: Project, keys: list[str], reason: str | None = None,
            actor: str = "director") -> list[PlanStep]:
    plan = require_plan(s, project)
    steps = steps_of(s, plan)
    if sorted(keys) != sorted(x.key for x in steps):
        raise Invalid("Reorder must list every step key exactly once.")
    pos = {k: i for i, k in enumerate(keys)}
    by = {x.key: x for x in steps}
    for x in steps:
        for d in x.depends_on:
            if d in pos and pos[d] > pos[x.key]:
                raise Invalid(f"{x.key} depends on {d}, which would come after it.")
        if x.parent_key and pos[x.parent_key] > pos[x.key]:
            raise Invalid(f"{x.key} cannot move above its milestone {x.parent_key}.")
    gate_seq = [k for k in keys if by[k].kind == "gate"]
    if gate_seq != [x.key for x in steps if x.kind == "gate"]:
        raise Invalid("Gates keep their order.")
    _amend(s, project, plan, reason, "reorder", actor)
    for k, i in pos.items():
        by[k].order_index = i + 1
        s.add(by[k])
    s.commit()
    return steps_of(s, plan)


def lock(s: Session, project: Project, confirmation: str, actor: str = "director") -> Plan:
    plan = require_plan(s, project)
    if plan.status == "locked":
        raise Conflict("The plan is already locked.")
    if confirmation.strip() != CONFIRM:
        raise ConfirmationRequired('Locking the plan (Milestone 1) needs the exact confirmation "YES".')
    steps = steps_of(s, plan)
    gates = [g.key for g in s.exec(select(Gate).where(Gate.project_id == project.id).order_by(Gate.order_index))]
    in_plan = [x.key for x in steps if x.kind == "gate" and x.status != "cut"]
    if in_plan != [g for g in gates if g in in_plan] or set(gates) - set(in_plan):
        raise Conflict("Every project gate must appear in the plan, in order.")
    for x in steps:
        if why := step_effort_allowed(x.effort, x.kind, x.approval):
            raise Conflict(f"{x.key}: {why}")
    plan.status, plan.locked_at, plan.updated_at = "locked", utcnow(), utcnow()
    s.add(plan)
    s.add(Approval(project_id=project.id, target_type="plan", target_id=plan.id, decision="approve",
                   confirmation=CONFIRM, **approval_fields(actor)))
    audit.record(s, project.id, actor, "plan.locked", {"plan_id": plan.id, "version": plan.version})
    s.commit()
    return plan


def derived_statuses(s: Session, project: Project, plan: Plan, steps: list[PlanStep]) -> dict[str, str]:
    """One source of truth for step status (plan view, overview, turns).

    done when: the row is marked done; it is a gate row whose gate passed; it sits before the latest passed
    gate (that milestone is settled); its `completes_on` condition holds (documents present, kickoff run, findings
    settled, plan drafted, plan locked); the finding it was made for is settled; or all it delivers is state that is valid.
    skipped when: it was still open when the director passed the gate after it. Milestones are done when nothing is left.
    """
    from ..db.tables import Document, StateDoc
    gates = [g for g in s.exec(select(Gate).where(Gate.project_id == project.id)) if g.passed_at]
    passed = {g.key for g in gates}
    skipped = {x["key"] for g in gates for x in next((h.get("skipped", []) for h in reversed(g.history)
                                                      if h.get("event") == "passed"), [])}
    unsettled = {f.id for f in s.exec(select(Finding).where(Finding.project_id == project.id, Finding.status == "open"))
                 if f.kind in ("contradiction", "missing_input")}
    kickoff = bool(project.settings.get("kickoff"))
    state_of = {x.key: [d[6:].strip() for d in x.deliverables] for x in steps
                if x.deliverables and all(d.startswith("state:") for d in x.deliverables)}
    valid: dict[str, bool] = {}
    if state_of:
        from .projects import spec_for
        valid = state_validity(spec_for(s, project), {d.name: d.data for d in s.exec(
            select(StateDoc).where(StateDoc.project_id == project.id))})
    horizon = max((x.order_index for x in steps if x.kind == "gate" and x.key in passed), default=0)
    conds = {"documents_present": s.exec(select(Document.id).where(Document.project_id == project.id)).first() is not None,
             "kickoff_run": bool(kickoff or plan.source.get("built_from")),   # the builder read them all
             "findings_settled": kickoff and not unsettled,
             "plan_drafted": True,
             "plan_locked": plan.status == "locked"}
    out: dict[str, str] = {}

    def proven(x: PlanStep) -> bool:
        finding = x.notes.removeprefix("finding ") if x.notes.startswith("finding ") else ""
        return bool((x.completes_on and conds.get(x.completes_on)) or (finding and finding not in unsettled)
                    or (x.key in state_of and all(valid.get(n) for n in state_of[x.key])))

    for x in steps:
        if x.kind == "milestone":
            continue
        if x.status == "cut":
            out[x.key] = "cut"
        elif x.kind == "gate":
            out[x.key] = "done" if x.key in passed else "todo"
        elif x.status == "done" or proven(x):
            out[x.key] = "done"
        elif x.order_index < horizon:
            out[x.key] = "skipped" if x.key in skipped else "done"
        else:
            out[x.key] = x.status
    for m in (x for x in steps if x.kind == "milestone"):
        kids = [out[c.key] for c in steps if c.parent_key == m.key and out.get(c.key) != "cut"]
        out[m.key] = "done" if kids and all(k in SETTLED for k in kids) else (
            "in_progress" if any(k in ("done", "in_progress") for k in kids) else "todo")
    return out


def open_before_gates(steps: list[PlanStep], status: dict[str, str]) -> dict[str, list[PlanStep]]:
    """gate key -> the steps ahead of it that aren't settled yet."""
    return {g.key: [x for x in steps if x.kind == "step" and x.order_index < g.order_index and status[x.key] not in SETTLED]
            for g in steps if g.kind == "gate"}


def milestone_summary(steps: list[PlanStep], status: dict[str, str]) -> list[dict[str, Any]]:
    out, current_set = [], False
    for m in (x for x in steps if x.kind == "milestone"):
        kids = [c for c in steps if c.parent_key == m.key]
        counts: dict[str, int] = {}
        for c in kids:
            counts[status[c.key]] = counts.get(status[c.key], 0) + 1
        if status[m.key] == "done":
            state = "done"
        elif not current_set:
            state, current_set = "current", True
        else:
            state = "upcoming"
        out.append({"key": m.key, "title": m.title, "state": state, "counts": counts, "gate_key": m.gate_key})
    return out


def view(s: Session, project: Project) -> dict[str, Any]:
    plan = require_plan(s, project)
    steps = steps_of(s, plan)
    status = derived_statuses(s, project, plan, steps)
    out = []
    for x in steps:
        row = x.model_dump(mode="json")
        row["raw_status"], row["status"] = x.status, status[x.key]
        out.append(row)
    return {"plan": plan.model_dump(mode="json"), "steps": out, "milestones": milestone_summary(steps, status)}
