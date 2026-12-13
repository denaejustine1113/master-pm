"""Living state documents (pack-defined JSON), versioned, schema-validated, gate-locked.

Every change writes a new version row and refreshes the JSON snapshot in the
project workspace (state/<name>.json). A document frozen by a passed gate
cannot change until that gate is reopened.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import jsonschema
from sqlmodel import Session, select

from ..db.tables import Project, StateDoc, StateDocVersion, utcnow
from . import audit
from .errors import Conflict, Invalid, NotFound
from .gates import locked_state_docs
from .packs import PackSpec
from .projects import write_snapshot


def get(s: Session, project: Project, name: str) -> StateDoc:
    d = s.exec(select(StateDoc).where(StateDoc.project_id == project.id, StateDoc.name == name)).first()
    if d is None:
        raise NotFound(f"No state document {name}.")
    return d


def validate(spec: PackSpec, name: str, data: dict[str, Any]) -> list[str]:
    sd = next((x for x in spec.state_docs if x.name == name), None)
    if sd is None:
        return []
    v = jsonschema.Draft202012Validator(sd.json_schema)
    return [f"{'/'.join(str(p) for p in e.absolute_path) or '(root)'}: {e.message}" for e in v.iter_errors(data)]


def describe(s: Session, project: Project, spec: PackSpec) -> list[dict[str, Any]]:
    locks = locked_state_docs(s, project.id)
    out = []
    for d in s.exec(select(StateDoc).where(StateDoc.project_id == project.id).order_by(StateDoc.name)):
        sd = next((x for x in spec.state_docs if x.name == d.name), None)
        errors = validate(spec, d.name, d.data)
        out.append({"name": d.name, "title": sd.title if sd else d.name, "version": d.version, "data": d.data,
                    "valid": not errors, "errors": errors, "locked_by": locks.get(d.name),
                    "schema": sd.json_schema if sd else {}, "updated_at": d.updated_at.isoformat()})
    return out


def put(s: Session, home: Path, project: Project, spec: PackSpec, name: str, data: dict[str, Any],
        base_version: int, reason: str = "", actor: str = "director", allow_incomplete: bool = True) -> StateDoc:
    d = get(s, project, name)
    locks = locked_state_docs(s, project.id)
    if name in locks:
        raise Conflict(f"'{name}' is frozen by passed gate {locks[name]}; reopen the gate to change it.")
    if base_version != d.version:
        raise Conflict(f"'{name}' changed since version {base_version} (now {d.version}); reload and retry.",
                       current_version=d.version)
    if not isinstance(data, dict):
        raise Invalid("State documents are JSON objects.")
    errors = validate(spec, name, data)
    type_errors = [e for e in errors if "is a required property" not in e and "should be non-empty" not in e
                   and "is too short" not in e]
    if type_errors or (errors and not allow_incomplete):
        raise Invalid("State document does not match its schema.", errors=errors)
    d.version += 1
    d.data, d.updated_at = data, utcnow()
    s.add(d)
    s.add(StateDocVersion(state_doc_id=d.id, version=d.version, data=data, changed_by=actor, reason=reason))
    write_snapshot(home, project.id, name, data)
    audit.record(s, project.id, actor, "state.updated", {"name": name, "version": d.version, "reason": reason,
                                                         "complete": not errors})
    s.commit()
    return d


def history(s: Session, project: Project, name: str) -> list[dict[str, Any]]:
    d = get(s, project, name)
    rows = s.exec(select(StateDocVersion).where(StateDocVersion.state_doc_id == d.id)
                  .order_by(StateDocVersion.version.desc())).all()
    return [r.model_dump(mode="json") for r in rows]
