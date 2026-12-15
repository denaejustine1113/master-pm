"""Connectors and the action approval queue (credit circuit breaker)."""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from ..config import Settings
from ..db.tables import Action, Connector
from ..domain import connectors as csvc, context, gpu_worker, guard, projects as psvc
from . import schemas as S
from .deps import session, settings

router = APIRouter(prefix="/api/projects/{project_id}", tags=["connectors & approvals"])


class ConnectorIn(BaseModel):
    name: str
    kind: Literal["dryrun", "mcp", "http", "gpu_worker"] = "mcp"
    purpose: str = "other"
    manifest: dict[str, Any] = Field(default_factory=lambda: {"tools": []})
    config: dict[str, Any] = Field(default_factory=dict, description="Non-secret settings; credentials only as "
                                                                     "environment variable names (headers_from_env, env_from).")
    approval_policy: Literal["manual", "auto"] = "manual"
    confirmation: str = Field("", description="YES - required for stdio MCP servers (runs a local command).")


class Classify(BaseModel):
    side_effect: Literal["read_only", "llm", "paid", "dispatch", "destructive"]
    cost: dict[str, Any] | None = Field(None, description="{type: fixed|per_unit|manual, amount, unit_param}")
    cost_result_path: str = Field("", description="Dotted path to the actual cost in the tool's result data.")
    http: dict[str, Any] | None = None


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
    return {"connectors": [csvc.summary(c) for c in rows], "overlap_warnings": csvc.overlap_warnings(rows)}


@router.post("/connectors", status_code=201)
def register_connector(project_id: str, body: ConnectorIn, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    return csvc.summary(csvc.register(s, p, body.name, body.kind, body.purpose, body.manifest, body.config,
                                      body.approval_policy, body.confirmation))


@router.post("/connectors/{connector_id}/discover")
def discover(project_id: str, connector_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    """Read-only: connect to the MCP server and merge its tool list (new tools arrive unclassified)."""
    res = csvc.discover(s, psvc.get(s, project_id), connector_id)
    return {**res, "connector": csvc.summary(csvc.get(s, psvc.get(s, project_id), connector_id))}


@router.put("/connectors/{connector_id}/tools/{tool_name}")
def classify(project_id: str, connector_id: str, tool_name: str, body: Classify,
             s: Session = Depends(session)) -> dict[str, Any]:
    """Director sets a tool's side effect and cost model. Pending actions for the tool are invalidated."""
    return csvc.classify(s, psvc.get(s, project_id), connector_id, tool_name, body.side_effect, body.cost,
                         body.cost_result_path, body.http)


@router.put("/connectors/{connector_id}/status")
def connector_status(project_id: str, connector_id: str, body: ConnectorStatus,
                     s: Session = Depends(session)) -> dict[str, Any]:
    return csvc.summary(csvc.set_status(s, psvc.get(s, project_id), connector_id, body.status))


@router.get("/connectors/{connector_id}/health")
def connector_health(project_id: str, connector_id: str, fresh: bool = False,
                     s: Session = Depends(session)) -> dict[str, Any]:
    """GPU worker connectors: is the remote worker reachable and accepting jobs? Short timeouts, cached for 15 s
    (fresh=true skips the cache). Never fails because the worker is down: that is reported as state=offline."""
    c = csvc.get(s, psvc.get(s, project_id), connector_id)
    s.commit()                                       # no transaction held across the network call
    return gpu_worker.health(c, fresh=fresh)


@router.get("/connectors/{connector_id}/jobs/{job_id}")
def connector_job(project_id: str, connector_id: str, job_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    """GPU worker connectors: a submitted job's state and output file names (read-only)."""
    c = csvc.get(s, psvc.get(s, project_id), connector_id)
    s.commit()
    return gpu_worker.job_status(c, job_id)


@router.get("/actions")
def list_actions(project_id: str, status: str | None = None, s: Session = Depends(session)) -> list[dict[str, Any]]:
    p = psvc.get(s, project_id)
    guard.sweep_expired(s, p)
    q = select(Action).where(Action.project_id == project_id)
    if status:
        q = q.where(Action.status == status)
    return [a.model_dump(mode="json") for a in s.exec(q.order_by(Action.created_at.desc()))]


@router.get("/approvals/inbox", response_model=S.Inbox)
def inbox(project_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    """Approval cards for every action waiting on the director, plus the budget."""
    p = psvc.get(s, project_id)
    guard.sweep_expired(s, p)
    rows = s.exec(select(Action).where(Action.project_id == project_id, Action.status == "pending_approval")
                  .order_by(Action.created_at)).all()
    return {"budget": context.budget(s, p), "cards": [guard.card(s, p, a) for a in rows]}


@router.post("/actions", status_code=201, response_model=S.ActionCard)
def propose(project_id: str, body: ActionIn, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    a = guard.propose(s, p, psvc.spec_for(s, p), body.connector_id, body.tool, body.params, body.asset_key,
                      body.requested_by, body.note)
    return guard.card(s, p, a)


@router.get("/actions/{action_id}", response_model=S.ActionCard)
def get_action(project_id: str, action_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    return guard.card(s, p, guard.get(s, p, action_id))


@router.post("/actions/{action_id}/approve", response_model=S.ActionCard)
def approve(project_id: str, action_id: str, body: Confirm, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    return guard.card(s, p, guard.approve(s, p, psvc.spec_for(s, p), action_id, body.confirmation))


@router.post("/actions/{action_id}/reject", response_model=S.ActionCard)
def reject(project_id: str, action_id: str, body: Reason, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    return guard.card(s, p, guard.reject(s, p, action_id, body.reason))


@router.post("/actions/{action_id}/execute", response_model=S.ActionCard)
def execute(project_id: str, action_id: str, s: Session = Depends(session),
            cfg: Settings = Depends(settings)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    return guard.card(s, p, guard.execute(s, p, psvc.spec_for(s, p), action_id, home=cfg.home))


@router.post("/actions/{action_id}/revise", status_code=201, response_model=S.ActionCard)
def revise(project_id: str, action_id: str, body: Revise, s: Session = Depends(session)) -> dict[str, Any]:
    """Changed parameters = a new action that needs a new YES."""
    p = psvc.get(s, project_id)
    return guard.card(s, p, guard.revise(s, p, psvc.spec_for(s, p), action_id, body.params))
