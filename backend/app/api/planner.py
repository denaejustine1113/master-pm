"""Plan builder: a proposed plan from documents, research or an existing plan."""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlmodel import Session

from ..domain import plan as plan_svc, planner as svc, projects as psvc
from . import schemas as S
from .deps import session

router = APIRouter(prefix="/api/projects/{project_id}/plan-builds", tags=["plan builder"])


class BuildIn(BaseModel):
    mode: Literal["documents", "research", "existing_plan"]
    doc_ids: list[str] | None = Field(None, description="Documents to read; leave out for every readable one.")
    answers: dict[str, str] = Field(default_factory=dict, description="Optional: goal, budget, time, limits.")
    plan_doc_id: str = ""
    plan_text: str = ""


class StartIn(BaseModel):
    confirmation: str
    llm_cap: float = Field(description="Most this build may spend in total, in USD.")


class UnreadIn(BaseModel):
    retry: bool = Field(description="true: read the failed sections again; false: go on without them.")


class ChooseIn(BaseModel):
    index: int | None = None
    comment: str = ""


class ApplyIn(BaseModel):
    replace: bool = Field(False, description="Needed when a draft plan exists: it is replaced, edits included.")


def _launcher(request: Request, project_id: str):
    return lambda job_id: request.app.state.plan_launcher(project_id, job_id)


@router.get("/latest", response_model=S.PlanBuild | None)
def latest(project_id: str, s: Session = Depends(session)) -> dict[str, Any] | None:
    p = psvc.get(s, project_id)
    j = svc.latest(s, p)
    return svc.card(s, p, j) if j else None


@router.post("", status_code=201, response_model=S.PlanBuild)
def propose(project_id: str, body: BuildIn, s: Session = Depends(session)) -> dict[str, Any]:
    """Set up a build and get its cost estimate. Nothing is sent or charged yet."""
    p = psvc.get(s, project_id)
    return svc.card(s, p, svc.propose(s, p, body.mode, body.doc_ids, body.answers, body.plan_doc_id, body.plan_text))


@router.post("/{build_id}/start", response_model=S.PlanBuild)
def start(project_id: str, build_id: str, body: StartIn, request: Request, s: Session = Depends(session)) -> dict[str, Any]:
    """Typed YES: start the build, or continue one that stopped, up to a spending cap."""
    p = psvc.get(s, project_id)
    return svc.card(s, p, svc.start(s, p, build_id, body.confirmation, body.llm_cap, _launcher(request, project_id)))


@router.post("/{build_id}/unread", response_model=S.PlanBuild)
def unread(project_id: str, build_id: str, body: UnreadIn, request: Request, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    return svc.card(s, p, svc.after_unread(s, p, build_id, body.retry, _launcher(request, project_id)))


@router.post("/{build_id}/choose", response_model=S.PlanBuild)
def choose(project_id: str, build_id: str, body: ChooseIn, request: Request, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    return svc.card(s, p, svc.choose(s, p, build_id, body.index, body.comment, _launcher(request, project_id)))


@router.post("/{build_id}/cancel", response_model=S.PlanBuild)
def cancel(project_id: str, build_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    return svc.card(s, p, svc.cancel(s, p, build_id))


@router.post("/{build_id}/apply", response_model=S.PlanView)
def apply(project_id: str, build_id: str, body: ApplyIn, s: Session = Depends(session)) -> dict[str, Any]:
    """Use the proposal as the draft plan. The director still edits it and locks it with YES."""
    p = psvc.get(s, project_id)
    svc.apply(s, p, psvc.spec_for(s, p), build_id, body.replace)
    return plan_svc.view(s, p)
