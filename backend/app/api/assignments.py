"""Assignments for outside agents, their check-ins and step progress."""
from __future__ import annotations

from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, UploadFile
from pydantic import BaseModel, Field
from sqlmodel import Session

from ..domain import assignments as svc, next_move, projects as psvc
from ..domain.errors import Invalid
from . import schemas as S
from .deps import llm_factory, session

router = APIRouter(prefix="/api/projects/{project_id}/assignments", tags=["assignments"])
MAX_FILE = 20 * 1024 * 1024


class AssignmentIn(BaseModel):
    platform: str = ""
    goal: str
    deliverables: list[str] = Field(default_factory=list)
    off_limits: list[str] = Field(default_factory=list)
    done_when: str
    generates: bool = False
    reason: str = Field("", description="Required once the assignment is locked.")


class Confirm(BaseModel):
    confirmation: str


class CheckInIn(BaseModel):
    text: str
    filename: str = ""


class ProgressIn(BaseModel):
    status: Literal["todo", "in_progress", "done"]
    note: str = Field("", description="Required to mark a step done while its agent is drifting.")


class Reason(BaseModel):
    reason: str


class DueIn(BaseModel):
    due_on: date | None = None


@router.get("", response_model=S.AssignmentsView)
def overview(project_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    return {**svc.overview(s, p), **next_move.view(s, p, psvc.spec_for(s, p))}


@router.post("/read-file", response_model=S.ReportText)
async def read_file(project_id: str, file: UploadFile = File(...), s: Session = Depends(session)) -> dict[str, str]:
    """The text inside a report file, to look over before saving it as a check-in. Nothing is stored."""
    psvc.get(s, project_id)
    data = await file.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise Invalid("That file is larger than 20 MB. Paste what the agent said instead.")
    return svc.read_file(file.filename or "file", data)


@router.get("/{key}", response_model=S.AssignmentView)
def detail(project_id: str, key: str, s: Session = Depends(session)) -> dict[str, Any]:
    """One step's assignment. Before one exists, `fields` is a first version taken from the plan step."""
    return svc.detail(s, psvc.get(s, project_id), key)


@router.put("/{key}", response_model=S.AssignmentView)
def save(project_id: str, key: str, body: AssignmentIn, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    svc.save(s, p, key, body.model_dump(exclude={"reason"}), body.reason)
    return svc.detail(s, p, key)


@router.post("/{key}/lock", response_model=S.AssignmentView)
def lock(project_id: str, key: str, body: Confirm, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    svc.lock(s, p, key, body.confirmation)
    return svc.detail(s, p, key)


@router.post("/{key}/check-ins", status_code=201, response_model=S.AssignmentView)
def add_check_in(project_id: str, key: str, body: CheckInIn, s: Session = Depends(session)) -> dict[str, Any]:
    """Save a report. Free; checking it is a separate call."""
    p = psvc.get(s, project_id)
    svc.add_check_in(s, p, key, body.text, body.filename)
    return svc.detail(s, p, key)


@router.post("/{key}/check-ins/{check_in_id}/check", response_model=S.AssignmentView)
def check(project_id: str, key: str, check_in_id: str, s: Session = Depends(session), llm=Depends(llm_factory)) -> dict[str, Any]:
    """Compare a saved report with the assignment (one metered Brain call)."""
    p = psvc.get(s, project_id)
    svc.check(s, p, check_in_id, llm)
    return svc.detail(s, p, key)


@router.post("/{key}/accept-drift", response_model=S.AssignmentView)
def accept_drift(project_id: str, key: str, body: Reason, s: Session = Depends(session)) -> dict[str, Any]:
    """The director accepts what the last check called drifting, with a reason. The step comes off hold."""
    p = psvc.get(s, project_id)
    svc.accept_drift(s, p, key, body.reason)
    return svc.detail(s, p, key)


@router.put("/{key}/due", response_model=S.AssignmentView)
def due(project_id: str, key: str, body: DueIn, s: Session = Depends(session)) -> dict[str, Any]:
    """Set, move or clear a step's due date. Not an amendment: the plan doesn't change."""
    p = psvc.get(s, project_id)
    svc.set_due(s, p, key, body.due_on)
    return svc.detail(s, p, key)


@router.post("/{key}/progress", response_model=S.AssignmentView)
def progress(project_id: str, key: str, body: ProgressIn, s: Session = Depends(session)) -> dict[str, Any]:
    """The director marks where a step stands. Not an amendment: the plan doesn't change."""
    p = psvc.get(s, project_id)
    svc.set_progress(s, p, key, body.status, body.note)
    return svc.detail(s, p, key)
