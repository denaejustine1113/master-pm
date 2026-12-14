"""Asset tracking with pack-defined lifecycles (statuses, allowed transitions, requirements)."""
from __future__ import annotations

from typing import Any

from sqlmodel import Session, select

from ..db.tables import Asset, AssetEvent, Project, utcnow
from . import audit, context
from .errors import Conflict, Invalid, NotFound
from .packs import PackSpec
from .rules import blocking, evaluate, run_rules


def _lifecycle(spec: PackSpec, name: str):
    lc = spec.lifecycles.get(name)
    if lc is None:
        raise Invalid(f"Unknown lifecycle {name!r}; active packs define {sorted(spec.lifecycles)}.")
    return lc


def get(s: Session, project: Project, key: str) -> Asset:
    a = s.exec(select(Asset).where(Asset.project_id == project.id, Asset.key == key)).first()
    if a is None:
        raise NotFound(f"No asset {key}.")
    return a


def create(s: Session, project: Project, spec: PackSpec, key: str, kind: str = "item", title: str = "",
           uri: str = "", lifecycle: str = "default", tags: list[str] | None = None,
           attributes: dict[str, Any] | None = None, actor: str = "director") -> Asset:
    if not key.strip():
        raise Invalid("Assets need a key.")
    from .asset_files import KEY_RX
    if not KEY_RX.match(key) or ".." in key:
        raise Invalid(f"Asset key {key!r}: use letters, digits, dot, dash or underscore (up to 64), starting with "
                      "a letter or digit. It names the asset's folder.")
    if s.exec(select(Asset).where(Asset.project_id == project.id, Asset.key == key)).first():
        raise Conflict(f"Asset {key} already exists.")
    lc = _lifecycle(spec, lifecycle)
    a = Asset(project_id=project.id, key=key, kind=kind, title=title, uri=uri, lifecycle=lifecycle,
              status=lc.initial, tags=tags or [], attributes=attributes or {})
    s.add(a)
    s.flush()
    s.add(AssetEvent(asset_id=a.id, to_status=lc.initial, actor=actor, note="created"))
    audit.record(s, project.id, actor, "asset.created", {"key": key, "status": lc.initial})
    s.commit()
    return a


def update(s: Session, project: Project, key: str, changes: dict[str, Any], actor: str = "director") -> Asset:
    a = get(s, project, key)
    allowed = {"title", "uri", "tags", "attributes", "kind"}
    if set(changes) - allowed:
        raise Invalid(f"Not editable here: {sorted(set(changes) - allowed)} (use a transition to change status).")
    for k, v in changes.items():
        setattr(a, k, v)
    a.version += 1
    a.updated_at = utcnow()
    s.add(a)
    audit.record(s, project.id, actor, "asset.updated", {"key": key, "fields": sorted(changes)})
    s.commit()
    return a


def transition(s: Session, project: Project, spec: PackSpec, key: str, to: str, note: str = "",
               actor: str = "director") -> Asset:
    a = get(s, project, key)
    lc = _lifecycle(spec, a.lifecycle)
    if to not in lc.statuses:
        raise Invalid(f"{to!r} is not a status of lifecycle {a.lifecycle!r}.")
    t = next((x for x in lc.transitions if x.from_ == a.status and x.to == to), None)
    if t is None:
        allowed = [x.to for x in lc.transitions if x.from_ == a.status]
        raise Conflict(f"{a.status} -> {to} is not allowed.", allowed=allowed)
    ctx = context.build(s, project, spec, {"asset": a.model_dump(mode="json"),
                                           "transition": {"from": a.status, "to": to}})
    problems = []
    if t.requires and not evaluate(t.requires, ctx):
        problems.append(t.message or "transition requirements not met")
    problems += [r["message"] for r in blocking(run_rules(spec.rules, "asset_transition", ctx))]
    if problems:
        raise Conflict(f"Cannot move {key} to {to}.", problems=problems)
    s.add(AssetEvent(asset_id=a.id, from_status=a.status, to_status=to, actor=actor, note=note))
    old, a.status, a.updated_at = a.status, to, utcnow()
    s.add(a)
    audit.record(s, project.id, actor, "asset.transitioned", {"key": key, "from": old, "to": to, "note": note})
    s.commit()
    return a


def events(s: Session, a: Asset) -> list[dict[str, Any]]:
    return [e.model_dump(mode="json") for e in
            s.exec(select(AssetEvent).where(AssetEvent.asset_id == a.id).order_by(AssetEvent.id))]
