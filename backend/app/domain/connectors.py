"""Connector registry: distinct-purpose connectors, manual approval for anything with side effects."""
from __future__ import annotations

from typing import Any

from sqlmodel import Session, select

from ..connectors.base import Manifest
from ..db.tables import Connector, Project
from . import audit
from .errors import Conflict, Invalid, NotFound

PURPOSES = {"generation", "assembly", "tracking", "storage", "knowledge", "other"}
KINDS = {"dryrun", "mcp", "http"}


def get(s: Session, project: Project, connector_id: str) -> Connector:
    c = s.get(Connector, connector_id)
    if c is None or c.project_id != project.id:
        raise NotFound(f"No connector {connector_id}.")
    return c


def register(s: Session, project: Project, name: str, kind: str, purpose: str, manifest: dict[str, Any],
             config: dict[str, Any] | None = None, approval_policy: str = "manual", actor: str = "director") -> Connector:
    if kind not in KINDS or purpose not in PURPOSES:
        raise Invalid(f"kind must be one of {sorted(KINDS)}; purpose one of {sorted(PURPOSES)}.")
    m = Manifest.model_validate(manifest)
    if not m.tools:
        raise Invalid("A connector manifest must declare its tools.")
    if approval_policy == "auto" and any(t.side_effect != "read_only" for t in m.tools):
        raise Invalid("Auto approval is only allowed for connectors whose tools are all read-only.")
    if s.exec(select(Connector).where(Connector.project_id == project.id, Connector.name == name)).first():
        raise Conflict(f"Connector {name} already exists.")
    if any(k in (config or {}) for k in ("api_key", "token", "secret", "password")):
        raise Invalid("Never store secrets in connector config; credentials are injected at the transport layer.")
    c = Connector(project_id=project.id, name=name, kind=kind, purpose=purpose,
                  manifest=m.model_dump(mode="json"), config=config or {}, approval_policy=approval_policy)
    s.add(c)
    audit.record(s, project.id, actor, "connector.registered",
                 {"name": name, "kind": kind, "purpose": purpose, "tools": [t.name for t in m.tools]})
    s.commit()
    return c


def set_status(s: Session, project: Project, connector_id: str, status: str, actor: str = "director") -> Connector:
    if status not in ("connected", "disconnected", "disabled"):
        raise Invalid("status must be connected, disconnected or disabled.")
    c = get(s, project, connector_id)
    c.status = status
    s.add(c)
    audit.record(s, project.id, actor, "connector.status", {"name": c.name, "status": status})
    s.commit()
    return c


def overlap_warnings(conns: list[Connector]) -> list[str]:
    """Non-overlap rule: two active connectors should not serve the same purpose with the same tool."""
    seen: dict[tuple[str, str], str] = {}
    out = []
    for c in conns:
        if c.status != "connected" or c.kind == "dryrun":
            continue
        for t in c.manifest.get("tools", []):
            k = (c.purpose, t["name"])
            if k in seen:
                out.append(f"{c.name} and {seen[k]} both provide '{t['name']}' for {c.purpose}.")
            seen.setdefault(k, c.name)
    return out
