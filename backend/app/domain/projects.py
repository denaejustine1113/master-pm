"""Projects: workspace folders, settings, pack activation, initial state."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from sqlmodel import Session, select

from ..agents import catalog
from ..db.tables import Connector, Gate, Project, StateDoc, StateDocVersion, utcnow
from . import audit
from .errors import Conflict, Invalid, NotFound
from .packs import PackSpec, merged_spec

DEFAULT_SETTINGS = {"currency": "USD", "budget_ceiling": 0.0, "retry_cap": 3, "approval_ttl_minutes": 30,
                    "brain_enabled": False, "brain_model": catalog.DEFAULT_MODEL, "llm_budget": 0.0}
SETTINGS_TYPES = {"currency": str, "budget_ceiling": float, "retry_cap": int, "approval_ttl_minutes": int}
DRY_RUN_MANIFEST = {"tools": [
    {"name": "echo", "side_effect": "read_only", "description": "Returns its parameters (connectivity check).",
     "cost": {"type": "fixed", "amount": 0}},
    {"name": "simulate_paid_job", "side_effect": "paid",
     "description": "Simulates a paid generation job. Nothing leaves the machine.",
     "cost": {"type": "per_unit", "amount": 0.10, "unit_param": "units"}},
    {"name": "simulate_dispatch", "side_effect": "dispatch", "description": "Simulates an external write.",
     "cost": {"type": "fixed", "amount": 0}},
    {"name": "simulate_delete", "side_effect": "destructive", "description": "Simulates a destructive write.",
     "cost": {"type": "fixed", "amount": 0}},
]}


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48] or "project"


def project_dir(home: Path, project_id: str) -> Path:
    """<data>/projects/<project_id>/ with docs/, assets/, state/, actions/ and staging/ inside.
    In Docker, home is the mounted PM_DATA_DIR (/data). scripts/migrate_layout.py moves older workspaces."""
    return home / "projects" / project_id


def get(s: Session, project_id: str) -> Project:
    p = s.get(Project, project_id)
    if p is None:
        raise NotFound(f"No project {project_id}.")
    return p


def spec_for(s: Session, project: Project) -> PackSpec:
    return merged_spec(s, project.packs)


def _init_pack_state(s: Session, project: Project, spec: PackSpec, home: Path) -> None:
    have = {d.name for d in s.exec(select(StateDoc).where(StateDoc.project_id == project.id))}
    for sd in spec.state_docs:
        if sd.name in have:
            continue
        doc = StateDoc(project_id=project.id, name=sd.name, data=sd.initial)
        s.add(doc)
        s.flush()
        s.add(StateDocVersion(state_doc_id=doc.id, version=1, data=sd.initial, changed_by="system", reason="initial"))
        write_snapshot(home, project.id, sd.name, sd.initial)
    gates = s.exec(select(Gate).where(Gate.project_id == project.id)).all()
    if not gates:
        for i, g in enumerate(spec.gates):
            s.add(Gate(project_id=project.id, key=g.key, title=g.title, description=g.description, order_index=i,
                       criteria={"rules": g.rules, "checklist": [c.model_dump() for c in g.checklist],
                                 "locks": g.locks}))


def write_snapshot(home: Path, project_id: str, name: str, data: Any) -> None:
    import json
    d = project_dir(home, project_id) / "state"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.json").write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")


def create(s: Session, home: Path, name: str, description: str = "", packs: list[str] | None = None,
           project_id: str | None = None) -> Project:
    if not name.strip():
        raise Invalid("A project needs a name.")
    pid = slugify(project_id or name)
    if s.get(Project, pid):
        raise Conflict(f"Project {pid} already exists.")
    p = Project(id=pid, name=name.strip(), description=description, packs=packs or ["generic"],
                settings={**DEFAULT_SETTINGS, "brain_model": catalog.default_model()})
    spec = merged_spec(s, p.packs)                  # validates pack ids
    s.add(p)
    s.flush()
    root = project_dir(home, pid)
    for sub in ("docs", "state", "assets"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    _init_pack_state(s, p, spec, home)
    s.add(Connector(project_id=pid, name="dry-run", kind="dryrun", purpose="other", manifest=DRY_RUN_MANIFEST,
                    approval_policy="manual"))
    audit.record(s, pid, "director", "project.created", {"name": p.name, "packs": p.packs})
    s.commit()
    return p


def update_settings(s: Session, project: Project, changes: dict[str, Any], actor: str = "director") -> Project:
    bad = set(changes) - set(SETTINGS_TYPES)
    if bad:
        raise Invalid(f"Unknown settings: {sorted(bad)}")
    new = dict(project.settings)
    for k, v in changes.items():
        try:
            new[k] = SETTINGS_TYPES[k](v)
        except (TypeError, ValueError) as exc:
            raise Invalid(f"{k} must be {SETTINGS_TYPES[k].__name__}") from exc
    if new["retry_cap"] < 1 or new["approval_ttl_minutes"] < 1 or new["budget_ceiling"] < 0:
        raise Invalid("retry_cap and approval_ttl_minutes must be >= 1; budget_ceiling >= 0.")
    project.settings, project.updated_at = new, utcnow()
    s.add(project)
    audit.record(s, project.id, actor, "project.settings_changed", {"changes": changes})
    s.commit()
    return project


def set_packs(s: Session, home: Path, project: Project, packs: list[str], actor: str = "director") -> Project:
    if any(g.passed_at for g in s.exec(select(Gate).where(Gate.project_id == project.id))):
        raise Conflict("Packs cannot change after a gate has passed; reopen Gate 1 first.")
    spec = merged_spec(s, packs)
    project.packs, project.updated_at = packs, utcnow()
    for g in s.exec(select(Gate).where(Gate.project_id == project.id)):
        s.delete(g)
    s.flush()
    _init_pack_state(s, project, spec, home)
    s.add(project)
    audit.record(s, project.id, actor, "project.packs_changed", {"packs": packs})
    s.commit()
    return project
