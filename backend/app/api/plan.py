"""Master Execution Plan: draft, co-author, lock (YES), amend."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlmodel import Session

from ..domain import plan as svc, projects as psvc
from . import schemas as S
from .deps import session

router = APIRouter(prefix="/api/projects/{project_id}/plan", tags=["plan"])


class StepPatch(BaseModel):
    changes: dict[str, Any]
    reason: str | None = Field(None, description="Required once the plan is locked (amendment).")


class StepNew(BaseModel):
    parent_key: str
    title: str
    after_key: str | None = None
    fields: dict[str, Any] = Field(default_factory=dict)
    reason: str | None = None


class Reorder(BaseModel):
    keys: list[str]
    reason: str | None = None


class Reason(BaseModel):
    reason: str | None = None


class Confirm(BaseModel):
    confirmation: str


@router.get("", response_model=S.PlanView)
def get_plan(project_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    return svc.view(s, psvc.get(s, project_id))


@router.post("/draft", status_code=201, response_model=S.PlanView)
def draft_plan(project_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    """Kickoff step 3: tailored draft from the pack template + open findings."""
    p = psvc.get(s, project_id)
    svc.draft(s, p, psvc.spec_for(s, p))
    return svc.view(s, p)


@router.patch("/steps/{key}")
def patch_step(project_id: str, key: str, body: StepPatch, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    return svc.update_step(s, p, key, body.changes, body.reason).model_dump(mode="json")


@router.post("/steps", status_code=201)
def add_step(project_id: str, body: StepNew, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    return svc.add_step(s, p, body.parent_key, body.title, body.after_key, body.fields, body.reason).model_dump(mode="json")


@router.post("/steps/{key}/cut")
def cut_step(project_id: str, key: str, body: Reason, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    return svc.cut_step(s, p, key, body.reason).model_dump(mode="json")


@router.post("/reorder", response_model=S.PlanView)
def reorder(project_id: str, body: Reorder, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    svc.reorder(s, p, body.keys, body.reason)
    return svc.view(s, p)


@router.post("/lock", response_model=S.PlanView)
def lock(project_id: str, body: Confirm, s: Session = Depends(session)) -> dict[str, Any]:
    """Milestone 1 lock. Needs the exact confirmation YES."""
    p = psvc.get(s, project_id)
    svc.lock(s, p, body.confirmation)
    return svc.view(s, p)
