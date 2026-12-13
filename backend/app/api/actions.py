"""Connectors and the action approval queue (credit circuit breaker)."""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from ..db.tables import Action, Connector
from ..domain import connectors as csvc, context, guard, projects as psvc
from .deps import session

router = APIRouter(prefix="/api/projects/{project_id}", tags=["connectors & approvals"])


class ConnectorIn(BaseModel):
    name: str
    kind: Literal["dryrun", "mcp", "http"] = "mcp"
    purpose: str = "other"
    manifest: dict[str, Any]
    config: dict[str, Any] = Field(default_factory=dict)
    approval_policy: Literal["manual", "auto"] = "manual"


class ConnectorStatus(BaseModel):
    status: Literal["connected", "disconnected", "disabled"]


class ActionIn(BaseModel):
    connector_id: str
    tool: str
    params: dict[str, Any] = Field(default_factory=dict)
    asset_key: str | None = None
    requested_by: Literal["director", "pm_agent", "subagent", "background"] = "pm_agent"
    note: str = ""


class Confirm(BaseModel):
    confirmation: str


class Reason(BaseModel):
    reason: str = ""


class Revise(BaseModel):
    params: dict[str, Any]


@router.get("/connectors")
def list_connectors(project_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    psvc.get(s, project_id)
    rows = s.exec(select(Connector).where(Connector.project_id == project_id).order_by(Connector.created_at)).all()
    return {"connectors": [c.model_dump(mode="json") for c in rows], "overlap_warnings": csvc.overlap_warnings(rows)}


@router.post("/connectors", status_code=201)
def register_connector(project_id: str, body: ConnectorIn, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    return csvc.register(s, p, body.name, body.kind, body.purpose, body.manifest, body.config,
                         body.approval_policy).model_dump(mode="json")


@router.put("/connectors/{connector_id}/status")
def connector_status(project_id: str, connector_id: str, body: ConnectorStatus,
                     s: Session = Depends(session)) -> dict[str, Any]:
    return csvc.set_status(s, psvc.get(s, project_id), connector_id, body.status).model_dump(mode="json")


@router.get("/actions")
def list_actions(project_id: str, status: str | None = None, s: Session = Depends(session)) -> list[dict[str, Any]]:
    p = psvc.get(s, project_id)
    guard.sweep_expired(s, p)
    q = select(Action).where(Action.project_id == project_id)
    if status:
        q = q.where(Action.status == status)
    return [a.model_dump(mode="json") for a in s.exec(q.order_by(Action.created_at.desc()))]


@router.get("/approvals/inbox")
def inbox(project_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    """Approval cards for every action waiting on the director, plus the budget."""
    p = psvc.get(s, project_id)
    guard.sweep_expired(s, p)
    rows = s.exec(select(Action).where(Action.project_id == project_id, Action.status == "awaiting_approval")
                  .order_by(Action.created_at)).all()
    return {"budget": context.budget(s, p), "cards": [guard.card(s, p, a) for a in rows]}


@router.post("/actions", status_code=201)
def propose(project_id: str, body: ActionIn, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    a = guard.propose(s, p, psvc.spec_for(s, p), body.connector_id, body.tool, body.params, body.asset_key,
                      body.requested_by, body.note)
    return guard.card(s, p, a)


@router.get("/actions/{action_id}")
def get_action(project_id: str, action_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    return guard.card(s, p, guard.get(s, p, action_id))


@router.post("/actions/{action_id}/approve")
def approve(project_id: str, action_id: str, body: Confirm, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    return guard.card(s, p, guard.approve(s, p, psvc.spec_for(s, p), action_id, body.confirmation))


@router.post("/actions/{action_id}/reject")
def reject(project_id: str, action_id: str, body: Reason, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    return guard.card(s, p, guard.reject(s, p, action_id, body.reason))


@router.post("/actions/{action_id}/execute")
def execute(project_id: str, action_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    return guard.card(s, p, guard.execute(s, p, psvc.spec_for(s, p), action_id))


@router.post("/actions/{action_id}/revise", status_code=201)
def revise(project_id: str, action_id: str, body: Revise, s: Session = Depends(session)) -> dict[str, Any]:
    """Changed parameters = a new action that needs a new YES."""
    p = psvc.get(s, project_id)
    return guard.card(s, p, guard.revise(s, p, psvc.spec_for(s, p), action_id, body.params))
