"""Living state documents and tracked assets."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from ..config import Settings
from ..db.tables import Asset
from ..domain import assets as asvc, projects as psvc, state as svc
from .deps import session, settings

router = APIRouter(prefix="/api/projects/{project_id}", tags=["state & assets"])


class StatePut(BaseModel):
    data: dict[str, Any]
    base_version: int = Field(description="Version you edited; stale writes are rejected.")
    reason: str = ""


class AssetIn(BaseModel):
    key: str
    kind: str = "item"
    title: str = ""
    uri: str = ""
    lifecycle: str = "default"
    tags: list[str] = Field(default_factory=list)
    attributes: dict[str, Any] = Field(default_factory=dict)


class AssetPatch(BaseModel):
    changes: dict[str, Any]


class TransitionIn(BaseModel):
    to: str
    note: str = ""


@router.get("/state")
def list_state(project_id: str, s: Session = Depends(session)) -> list[dict[str, Any]]:
    p = psvc.get(s, project_id)
    return svc.describe(s, p, psvc.spec_for(s, p))


@router.put("/state/{name}")
def put_state(project_id: str, name: str, body: StatePut, s: Session = Depends(session),
              cfg: Settings = Depends(settings)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    spec = psvc.spec_for(s, p)
    svc.put(s, cfg.home, p, spec, name, body.data, body.base_version, body.reason)
    return next(d for d in svc.describe(s, p, spec) if d["name"] == name)


@router.get("/state/{name}/history")
def state_history(project_id: str, name: str, s: Session = Depends(session)) -> list[dict[str, Any]]:
    return svc.history(s, psvc.get(s, project_id), name)


@router.get("/assets")
def list_assets(project_id: str, status: str | None = None, tag: str | None = None,
                s: Session = Depends(session)) -> list[dict[str, Any]]:
    psvc.get(s, project_id)
    q = select(Asset).where(Asset.project_id == project_id)
    if status:
        q = q.where(Asset.status == status)
    rows = [a for a in s.exec(q.order_by(Asset.key)) if not tag or tag in a.tags]
    return [a.model_dump(mode="json") for a in rows]


@router.get("/lifecycles")
def lifecycles(project_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    return {k: v.model_dump(by_alias=True) for k, v in psvc.spec_for(s, p).lifecycles.items()}


@router.post("/assets", status_code=201)
def create_asset(project_id: str, body: AssetIn, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    return asvc.create(s, p, psvc.spec_for(s, p), **body.model_dump()).model_dump(mode="json")


@router.get("/assets/{key}")
def get_asset(project_id: str, key: str, s: Session = Depends(session)) -> dict[str, Any]:
    a = asvc.get(s, psvc.get(s, project_id), key)
    return {**a.model_dump(mode="json"), "events": asvc.events(s, a)}


@router.patch("/assets/{key}")
def patch_asset(project_id: str, key: str, body: AssetPatch, s: Session = Depends(session)) -> dict[str, Any]:
    return asvc.update(s, psvc.get(s, project_id), key, body.changes).model_dump(mode="json")


@router.post("/assets/{key}/transition")
def transition(project_id: str, key: str, body: TransitionIn, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    return asvc.transition(s, p, psvc.spec_for(s, p), key, body.to, body.note).model_dump(mode="json")
