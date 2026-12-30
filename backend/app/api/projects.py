"""Projects, settings, packs, overview, the 4-part turn, audit log and live events."""
from __future__ import annotations

import asyncio
import json
from collections import Counter
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import literal_column
from sqlmodel import Session, select

from ..agents.brain import TOP_GOAL, TOP_GOAL_AIM
from ..config import Settings
from ..db.tables import Action, Asset, AuditEvent, Finding, Project, Turn
from ..domain import brain as brain_svc, build as build_svc, changes, context, gates as gates_svc, next_move, projects as svc, running as running_svc, turns
from ..domain.audit import BUS
from ..domain.context import latest_plan
from ..domain.plan import derived_statuses, milestone_summary, steps_of
from . import schemas as S
from .deps import llm_factory, session, settings

router = APIRouter(prefix="/api/projects", tags=["projects"])


class ProjectIn(BaseModel):
    name: str
    description: str = ""
    packs: list[str] = Field(default_factory=lambda: ["generic"])
    project_id: str | None = None


class SettingsIn(BaseModel):
    currency: str | None = None
    budget_ceiling: float | None = None
    retry_cap: int | None = None
    approval_ttl_minutes: int | None = None


class PacksIn(BaseModel):
    packs: list[str]


class TurnIn(BaseModel):
    message: str = ""


def _newest_turns(s: Session, project_id: str):
    """Newest first. Turns carry microsecond timestamps; SQLite rowid breaks ties in rows written before that."""
    q = select(Turn).where(Turn.project_id == project_id)
    if s.get_bind().dialect.name == "sqlite":
        return q.order_by(Turn.at.desc(), literal_column("turn.rowid").desc())
    return q.order_by(Turn.at.desc(), Turn.id.desc())


def _project_out(p: Project) -> dict[str, Any]:
    return p.model_dump(mode="json")


@router.get("")
def list_projects(s: Session = Depends(session)) -> list[dict[str, Any]]:
    return [_project_out(p) for p in s.exec(select(Project).order_by(Project.created_at.desc()))]


@router.post("", status_code=201)
def create_project(body: ProjectIn, s: Session = Depends(session), cfg: Settings = Depends(settings)) -> dict[str, Any]:
    return _project_out(svc.create(s, cfg.home, body.name, body.description, body.packs, body.project_id))


@router.get("/{project_id}")
def get_project(project_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    return _project_out(svc.get(s, project_id))


@router.patch("/{project_id}/settings")
def update_settings(project_id: str, body: SettingsIn, s: Session = Depends(session)) -> dict[str, Any]:
    p = svc.get(s, project_id)
    return _project_out(svc.update_settings(s, p, body.model_dump(exclude_none=True)))


@router.put("/{project_id}/packs")
def set_packs(project_id: str, body: PacksIn, s: Session = Depends(session),
              cfg: Settings = Depends(settings)) -> dict[str, Any]:
    p = svc.get(s, project_id)
    return _project_out(svc.set_packs(s, cfg.home, p, body.packs))


def _stages(s: Session, p: Project) -> dict[str, Any]:
    """Where the last two stages stand: Build it, and Keep it running."""
    parts, r = build_svc.parts_of(s, p.id), running_svc.get(s, p.id)
    return {"build": {"phase": build_svc.phase(build_svc._build(s, p), parts), "parts": len(parts),
                      "working": sum(bool(x.approved_at) for x in parts)},
            "running": {"status": r.status if r else "none", "items": len(running_svc.items_of(s, p.id)) if r else 0}}


@router.get("/{project_id}/overview", response_model=S.Overview)
def overview(project_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    """Everything the cockpit needs in one call."""
    p = svc.get(s, project_id)
    spec = svc.spec_for(s, p)
    plan = latest_plan(s, p.id)
    steps = steps_of(s, plan) if plan else []
    status = derived_statuses(s, p, plan, steps) if plan else {}
    finds = s.exec(select(Finding).where(Finding.project_id == p.id)).all()
    acts = s.exec(select(Action).where(Action.project_id == p.id)).all()
    assets = s.exec(select(Asset).where(Asset.project_id == p.id)).all()
    last = s.exec(_newest_turns(s, p.id)).first()
    gates = gates_svc.evaluate(s, p, spec)
    return {
        "project": _project_out(p),
        "top_goal": {"title": TOP_GOAL, "aim": TOP_GOAL_AIM,
                     "earns": (plan.source.get("built_from") or {}).get("earns") if plan else None},
        "budget": context.budget(s, p),
        "kickoff": p.settings.get("kickoff"),
        "gates": [{k: g[k] for k in ("key", "title", "status", "passed_at")} for g in gates],
        "plan": {"exists": plan is not None, "status": plan.status if plan else None,
                 "version": plan.version if plan else 0,
                 "steps": dict(Counter(status[x.key] for x in steps if x.kind != "milestone")),
                 "milestones": milestone_summary(steps, status) if plan else []},
        "findings": {"open": dict(Counter(f.kind for f in finds if f.status == "open")),
                     "total": len(finds)},
        "actions": dict(Counter(a.status for a in acts)),
        "assets": dict(Counter(a.status for a in assets)),
        "last_turn": last.response if last else None,
        "stages": _stages(s, p),
        **next_move.view(s, p, spec, gates),
    }


@router.post("/{project_id}/turn", response_model=S.Turn)
def turn(project_id: str, body: TurnIn, s: Session = Depends(session), llm=Depends(llm_factory)) -> dict[str, Any]:
    """The 4-part co-manager response: state, action, checks, next decision (+ brain reply when enabled)."""
    p = svc.get(s, project_id)
    return turns.compose(s, p, svc.spec_for(s, p), body.message, llm_factory=llm)


class ProposalAnswer(BaseModel):
    answer: Literal["yes", "no", "undo"]


@router.post("/{project_id}/turns/{turn_id}/changes", response_model=S.Turn)
def answer_changes(project_id: str, turn_id: str, body: ProposalAnswer, s: Session = Depends(session),
                   cfg: Settings = Depends(settings)) -> dict[str, Any]:
    """Say yes or no to the changes proposed in one chat answer, or undo them. This is the only way they are made."""
    p = svc.get(s, project_id)
    t = changes.answer(s, cfg.home, p, svc.spec_for(s, p), turn_id, body.answer)
    return {"turn_id": t.id, "at": t.at.isoformat(), "user_message": t.user_message, **t.response}


class BrainIn(BaseModel):
    enabled: bool
    confirmation: str = ""
    llm_budget: float | None = None
    model: str | None = None


@router.get("/{project_id}/brain", response_model=S.BrainStatus)
def brain_status(project_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    return brain_svc.status(s, svc.get(s, project_id))


@router.put("/{project_id}/brain", response_model=S.BrainStatus)
def brain_set(project_id: str, body: BrainIn, s: Session = Depends(session)) -> dict[str, Any]:
    """Turn the brain on (typed YES + llm_budget > 0) or off. LLM spend is metered against llm_budget."""
    return brain_svc.enable(s, svc.get(s, project_id), body.enabled, body.confirmation, body.llm_budget, body.model)


@router.get("/{project_id}/turns", response_model=list[S.Turn])
def list_turns(project_id: str, limit: int = 20, s: Session = Depends(session)) -> list[dict[str, Any]]:
    svc.get(s, project_id)
    rows = s.exec(_newest_turns(s, project_id).limit(limit)).all()
    return [{"turn_id": t.id, "at": t.at.isoformat(), "user_message": t.user_message, **t.response} for t in rows]


@router.get("/{project_id}/audit")
def audit_log(project_id: str, limit: int = 200, s: Session = Depends(session)) -> list[dict[str, Any]]:
    svc.get(s, project_id)
    # Server-wide kill-switch events affect every project, so every project's log shows them.
    server_wide = (AuditEvent.project_id == None) & AuditEvent.event.startswith("outbound.")  # noqa: E711
    rows = s.exec(select(AuditEvent).where((AuditEvent.project_id == project_id) | server_wide)
                  .order_by(AuditEvent.seq.desc()).limit(limit)).all()
    return [r.model_dump(mode="json") for r in rows]


@router.get("/{project_id}/events")
async def events(project_id: str, request: Request) -> StreamingResponse:
    """Server-sent events: every audit event for this project, live."""
    q = BUS.subscribe()

    async def gen():  # noqa: ANN202
        try:
            yield "event: ready\ndata: {}\n\n"
            while not await request.is_disconnected():
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                if ev.get("project_id") == project_id or str(ev.get("event", "")).startswith("outbound."):
                    yield f"event: {ev['event']}\ndata: {json.dumps(ev, default=str)}\n\n"
        finally:
            BUS.unsubscribe(q)

    return StreamingResponse(gen(), media_type="text/event-stream")
