"""Global approval queue: every paid, dispatching or destructive action waits here as pending_approval.

Thin wrappers over the same guard as the project-scoped routes (/api/projects/{id}/actions/...), so the
rules are identical: exact typed YES, bound to the payload digest, single use, time-boxed, re-checked at
execution. Only the signed-in owner can call these (see the auth middleware).
"""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends
from sqlmodel import Session, select

from ..config import Settings
from ..db.tables import Action, Project
from ..domain import guard, projects as psvc
from ..domain.errors import NotFound
from . import schemas as S
from .actions import Confirm, Reason
from .deps import session, settings

router = APIRouter(prefix="/api/approvals", tags=["connectors & approvals"])
Status = Literal["pending_approval", "approved", "blocked", "rejected", "expired", "superseded", "succeeded",
                 "failed", "executing", "auto_approved"]


def _locate(s: Session, action_id: str) -> tuple[Project, Action]:
    a = s.get(Action, action_id)
    if a is None:
        raise NotFound(f"No action {action_id}.")
    return psvc.get(s, a.project_id), a


@router.get("", response_model=list[S.ActionCard])
def list_approvals(status: Status = "pending_approval", project_id: str | None = None,
                   s: Session = Depends(session)) -> list[dict[str, Any]]:
    """Approval cards across projects (default: everything waiting on the owner's YES), oldest first."""
    projects = [psvc.get(s, project_id)] if project_id else s.exec(select(Project)).all()
    out = []
    for p in projects:
        guard.sweep_expired(s, p)
        rows = s.exec(select(Action).where(Action.project_id == p.id, Action.status == status)
                      .order_by(Action.created_at)).all()
        out += [guard.card(s, p, a) for a in rows]
    return out


@router.get("/{action_id}", response_model=S.ActionCard)
def get_approval(action_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    p, a = _locate(s, action_id)
    return guard.card(s, p, a)


@router.post("/{action_id}/approve", response_model=S.ActionCard)
def approve(action_id: str, body: Confirm, s: Session = Depends(session)) -> dict[str, Any]:
    p, _ = _locate(s, action_id)
    return guard.card(s, p, guard.approve(s, p, psvc.spec_for(s, p), action_id, body.confirmation))


@router.post("/{action_id}/reject", response_model=S.ActionCard)
def reject(action_id: str, body: Reason, s: Session = Depends(session)) -> dict[str, Any]:
    p, _ = _locate(s, action_id)
    return guard.card(s, p, guard.reject(s, p, action_id, body.reason))


@router.post("/{action_id}/execute", response_model=S.ActionCard)
def execute(action_id: str, s: Session = Depends(session), cfg: Settings = Depends(settings)) -> dict[str, Any]:
    p, _ = _locate(s, action_id)
    return guard.card(s, p, guard.execute(s, p, psvc.spec_for(s, p), action_id, home=cfg.home))
