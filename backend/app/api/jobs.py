"""Jobs: parallel text-only subagent runs with slice test + typed-YES gates."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from ..db.tables import Job
from ..domain import jobs as svc, projects as psvc
from . import schemas as S
from .deps import session

router = APIRouter(prefix="/api/projects/{project_id}/jobs", tags=["jobs"])


class JobIn(BaseModel):
    kind: str = Field(description="One of the active packs' subagent_task_kinds.")
    title: str = ""
    instructions: str
    item_source: dict[str, Any] = Field(description='{"type":"documents","doc_ids":[]} | {"type":"assets","tag":"",'
                                                    '"status":""} | {"type":"items","items":[{"key","text","label"}]}')
    critic: bool = False
    max_parallel: int = 4
    llm_cap: float
    slice_size: int = 3
    slice_keys: list[str] | None = None


class Confirm(BaseModel):
    confirmation: str
    accept_failures: bool = False


def _launcher(request: Request, project_id: str):
    return lambda job_id, phase: request.app.state.job_launcher(project_id, job_id, phase)


def _card(s: Session, project_id: str, job: Job, with_items: bool = False) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    c = svc.card(s, p, job)
    if with_items:
        c["items"] = [i.model_dump(mode="json") for i in svc.items(s, job)]
    return c


@router.get("", response_model=list[S.JobCard])
def list_jobs(project_id: str, s: Session = Depends(session)) -> list[dict[str, Any]]:
    psvc.get(s, project_id)
    rows = s.exec(select(Job).where(Job.project_id == project_id, Job.kind != svc.PLAN_BUILD)
                  .order_by(Job.created_at.desc())).all()
    return [_card(s, project_id, j) for j in rows]


@router.post("", status_code=201, response_model=S.JobCard)
def propose(project_id: str, body: JobIn, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    j = svc.propose(s, p, psvc.spec_for(s, p), body.kind, body.title, body.instructions, body.item_source,
                    body.critic, body.max_parallel, body.llm_cap, body.slice_size, body.slice_keys)
    return _card(s, project_id, j)


@router.get("/{job_id}", response_model=S.JobCard)
def get_job(project_id: str, job_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    return _card(s, project_id, svc.get(s, psvc.get(s, project_id), job_id), with_items=True)


@router.post("/{job_id}/start", response_model=S.JobCard)
def start(project_id: str, job_id: str, body: Confirm, request: Request, s: Session = Depends(session)) -> dict[str, Any]:
    """Typed YES: run the slice test only."""
    j = svc.start_slice(s, psvc.get(s, project_id), job_id, body.confirmation, _launcher(request, project_id))
    return _card(s, project_id, j)


@router.post("/{job_id}/approve-full", response_model=S.JobCard)
def approve_full(project_id: str, job_id: str, body: Confirm, request: Request,
                 s: Session = Depends(session)) -> dict[str, Any]:
    """Typed YES after reviewing the slice: run the remaining items."""
    j = svc.approve_full(s, psvc.get(s, project_id), job_id, body.confirmation, _launcher(request, project_id),
                         body.accept_failures)
    return _card(s, project_id, j)


@router.post("/{job_id}/resume", response_model=S.JobCard)
def resume(project_id: str, job_id: str, body: Confirm, request: Request, s: Session = Depends(session)) -> dict[str, Any]:
    j = svc.resume(s, psvc.get(s, project_id), job_id, body.confirmation, _launcher(request, project_id))
    return _card(s, project_id, j)


@router.post("/{job_id}/cancel", response_model=S.JobCard)
def cancel(project_id: str, job_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    return _card(s, project_id, svc.cancel(s, psvc.get(s, project_id), job_id))
