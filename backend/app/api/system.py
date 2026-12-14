"""Platform-level endpoints: health, packs, effort advisor."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlmodel import Session, select

from .. import outbound
from ..db.tables import Pack
from ..domain import audit as audit_svc
from ..domain.effort import EffortAdvice, EffortRequest, advise
from ..domain.packs import register_pack
from . import schemas as S
from .deps import session

router = APIRouter(prefix="/api", tags=["platform"])


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/packs")
def list_packs(s: Session = Depends(session)) -> list[dict[str, Any]]:
    return [{"id": p.id, "name": p.name, "version": p.version, "description": p.description, "builtin": p.builtin}
            for p in s.exec(select(Pack).order_by(Pack.id))]


@router.get("/packs/{pack_id}")
def get_pack(pack_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    from ..domain.errors import NotFound
    p = s.get(Pack, pack_id)
    if p is None:
        raise NotFound(f"No pack {pack_id}.")
    return {"id": p.id, "name": p.name, "version": p.version, "builtin": p.builtin, "spec": p.spec}


@router.post("/packs", status_code=201)
def upload_pack(body: dict[str, Any], s: Session = Depends(session)) -> dict[str, Any]:
    """Register a domain pack (pure data: roles, rules, gates, state schemas, plan template)."""
    p = register_pack(s, body)
    audit_svc.record(s, None, "director", "pack.registered", {"pack_id": p.id, "version": p.version})
    s.commit()
    return {"id": p.id, "name": p.name, "version": p.version}


@router.post("/effort/advise", response_model=EffortAdvice)
def effort_advise(req: EffortRequest) -> EffortAdvice:
    """Standard / ultrathink / single-task ultracode advice (never session-wide, never for paid work)."""
    return advise(req)


@router.get("/audit/verify")
def audit_verify(s: Session = Depends(session)) -> dict[str, Any]:
    return audit_svc.verify(s)


# ------------------------------------------------------------------ outbound kill switch (server-wide)
class OutboundIn(BaseModel):
    blocked: bool


@router.get("/system/outbound", response_model=S.OutboundStatus)
def outbound_status() -> dict[str, Any]:
    """Whether outbound calls (LLM and connector) are currently blocked for the whole server."""
    return outbound.status()


@router.put("/system/outbound", response_model=S.OutboundStatus)
def outbound_set(body: OutboundIn, s: Session = Depends(session)) -> dict[str, Any]:
    """Block: immediate, no confirmation. Allow again: recorded in the audit chain (who and when)."""
    return outbound.set_blocked(s, body.blocked)
