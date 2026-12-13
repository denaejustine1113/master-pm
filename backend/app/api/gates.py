"""Milestone gates: live checklists, typed-YES approval, reopen with reason."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlmodel import Session

from ..domain import gates as svc, projects as psvc
from . import schemas as S
from .deps import session

router = APIRouter(prefix="/api/projects/{project_id}/gates", tags=["gates"])


class Tick(BaseModel):
    checked: bool


class Approve(BaseModel):
    confirmation: str
    note: str = ""


class Reopen(BaseModel):
    reason: str


@router.get("", response_model=list[S.Gate])
def list_gates(project_id: str, s: Session = Depends(session)) -> list[dict[str, Any]]:
    p = psvc.get(s, project_id)
    return svc.evaluate(s, p, psvc.spec_for(s, p))


@router.put("/{key}/checklist/{item_id}", response_model=S.Gate)
def tick(project_id: str, key: str, item_id: str, body: Tick, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    svc.tick(s, p, key, item_id, body.checked)
    return next(g for g in svc.evaluate(s, p, psvc.spec_for(s, p)) if g["key"] == key)


@router.post("/{key}/approve", response_model=S.Gate)
def approve(project_id: str, key: str, body: Approve, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    return svc.approve(s, p, psvc.spec_for(s, p), key, body.confirmation, body.note)


@router.post("/{key}/reopen")
def reopen(project_id: str, key: str, body: Reopen, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    return {"reset": svc.reopen(s, p, key, body.reason)}
