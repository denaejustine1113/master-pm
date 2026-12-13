"""Builds the rule-evaluation context from the live project state."""
from __future__ import annotations

from collections import Counter
from typing import Any

import jsonschema
from sqlmodel import Session, func, select

from ..db.tables import Action, Asset, BudgetEntry, Document, Finding, Gate, Plan, Project, StateDoc
from .packs import PackSpec


def budget(s: Session, project: Project) -> dict[str, Any]:
    st = project.settings
    spent = s.exec(select(func.coalesce(func.sum(BudgetEntry.amount), 0.0)).where(
        BudgetEntry.project_id == project.id, BudgetEntry.kind == "actual")).one()
    committed = s.exec(select(func.coalesce(func.sum(Action.estimated_cost), 0.0)).where(
        Action.project_id == project.id, Action.status == "approved", Action.side_effect == "paid")).one()
    simulated = s.exec(select(func.coalesce(func.sum(BudgetEntry.amount), 0.0)).where(
        BudgetEntry.project_id == project.id, BudgetEntry.kind == "simulated")).one()
    llm = s.exec(select(func.coalesce(func.sum(BudgetEntry.amount), 0.0)).where(
        BudgetEntry.project_id == project.id, BudgetEntry.kind == "llm")).one()
    llm_budget = float(st.get("llm_budget", 0) or 0)
    ceiling = float(st.get("budget_ceiling", 0) or 0)
    return {"currency": st.get("currency", "USD"), "ceiling": ceiling, "spent": round(float(spent), 4),
            "committed": round(float(committed), 4), "simulated": round(float(simulated), 4), "remaining": round(ceiling - float(spent) - float(committed), 4),
            "llm_budget": llm_budget, "llm_spent": round(float(llm), 6), "llm_remaining": round(llm_budget - float(llm), 6)}


def state_validity(spec: PackSpec, docs: dict[str, dict]) -> dict[str, bool]:
    out = {}
    for sd in spec.state_docs:
        try:
            jsonschema.validate(docs.get(sd.name, {}), sd.json_schema)
            out[sd.name] = True
        except jsonschema.ValidationError:
            out[sd.name] = False
    return out


def latest_plan(s: Session, project_id: str) -> Plan | None:
    return s.exec(select(Plan).where(Plan.project_id == project_id).order_by(Plan.created_at.desc())).first()


def build(s: Session, project: Project, spec: PackSpec, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    docs = s.exec(select(Document).where(Document.project_id == project.id)).all()
    finds = s.exec(select(Finding).where(Finding.project_id == project.id, Finding.status == "open")).all()
    plan = latest_plan(s, project.id)
    gates = s.exec(select(Gate).where(Gate.project_id == project.id).order_by(Gate.order_index)).all()
    states = {d.name: d.data for d in s.exec(select(StateDoc).where(StateDoc.project_id == project.id))}
    assets = s.exec(select(Asset).where(Asset.project_id == project.id)).all()
    approved = {name: set(lc.approved_statuses) for name, lc in spec.lifecycles.items()}
    tags: dict[str, dict[str, int]] = {}
    for a in assets:
        for t in a.tags:
            row = tags.setdefault(t, {"total": 0, "approved": 0})
            row["total"] += 1
            row["approved"] += int(a.status in approved.get(a.lifecycle, set()))
    ctx = {
        "project": {"id": project.id, "name": project.name, "settings": project.settings, "packs": project.packs},
        "budget": budget(s, project),
        "documents": {"count": len(docs), "roles": dict(Counter(d.role for d in docs)),
                      "exts": dict(Counter(d.ext.lstrip(".") for d in docs)),
                      "long_count": sum(1 for d in docs if d.word_count >= 1500)},
        "findings": {"open": len(finds),
                     "open_contradictions": sum(1 for f in finds if f.kind == "contradiction"),
                     "open_missing_inputs": sum(1 for f in finds if f.kind == "missing_input"),
                     "open_deprecated": sum(1 for f in finds if f.kind == "deprecated")},
        "plan": {"exists": plan is not None, "status": plan.status if plan else "none",
                 "version": plan.version if plan else 0},
        "gates": {g.key: ("PASSED" if g.passed_at else "NOT_PASSED") for g in gates},
        "state": states,
        "state_valid": state_validity(spec, states),
        "assets": {"total": len(assets), "by_status": dict(Counter(a.status for a in assets)), "tags": tags},
    }
    if extra:
        ctx.update(extra)
    return ctx
