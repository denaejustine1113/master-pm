"""Keep it running: the routine, checks against the rules, money by month, and closing the project."""
from __future__ import annotations

from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlmodel import Session

from ..domain import projects as psvc, running as svc
from . import schemas as S
from .deps import llm_factory, session

router = APIRouter(prefix="/api/projects/{project_id}/running", tags=["running"])


class ItemIn(BaseModel):
    title: str
    who: str = ""
    every: Literal["once", "day", "week", "month"]
    due_on: date


class AnswersIn(BaseModel):
    finished: str
    measure: str


class RoutineStartIn(AnswersIn):
    items: list[ItemIn] = Field(default_factory=list)


class FinishIn(BaseModel):
    how: Literal["done", "skipped"]
    due_on: date = Field(description="The day it was due, as shown. Stops a double click from finishing two turns.")
    note: str = ""


class PieceIn(BaseModel):
    text: str


class MoneyIn(BaseModel):
    kind: Literal["in", "out"]
    amount: float
    on_date: date
    note: str = ""


class AdviceIn(BaseModel):
    take: bool


@router.get("", response_model=S.RunningView)
def overview(project_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    return svc.view(s, psvc.get(s, project_id))


@router.post("/suggest", response_model=S.RoutineIdea)
def suggest(project_id: str, s: Session = Depends(session), llm=Depends(llm_factory)) -> dict[str, Any]:
    """Claude's first version of the routine (one metered call). Nothing is saved."""
    return svc.suggest_routine(s, psvc.get(s, project_id), llm)


@router.post("/start", response_model=S.RunningView)
def start(project_id: str, body: RoutineStartIn, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    svc.start(s, p, body.finished, body.measure, [x.model_dump() for x in body.items])
    return svc.view(s, p)


@router.patch("", response_model=S.RunningView)
def change(project_id: str, body: AnswersIn, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    svc.update(s, p, body.finished, body.measure)
    return svc.view(s, p)


@router.post("/close", response_model=S.RunningView)
def close(project_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    svc.close(s, p)
    return svc.view(s, p)


@router.post("/reopen", response_model=S.RunningView)
def reopen(project_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    svc.reopen(s, p)
    return svc.view(s, p)


@router.post("/items", status_code=201, response_model=S.RunningView)
def add_item(project_id: str, body: ItemIn, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    svc.save_item(s, p, body.model_dump())
    return svc.view(s, p)


@router.put("/items/{item_id}", response_model=S.RunningView)
def change_item(project_id: str, item_id: str, body: ItemIn, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    svc.save_item(s, p, body.model_dump(), item_id)
    return svc.view(s, p)


@router.delete("/items/{item_id}", response_model=S.RunningView)
def remove_item(project_id: str, item_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    svc.remove_item(s, p, item_id)
    return svc.view(s, p)


@router.post("/items/{item_id}/finish", response_model=S.RunningView)
def finish(project_id: str, item_id: str, body: FinishIn, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    svc.finish_item(s, p, item_id, body.how, body.due_on, body.note)
    return svc.view(s, p)


@router.post("/items/{item_id}/check", response_model=S.RunningView)
def check(project_id: str, item_id: str, body: PieceIn, s: Session = Depends(session), llm=Depends(llm_factory)) -> dict[str, Any]:
    """Compare a finished piece with the project's rules before it goes out (one metered Claude call)."""
    p = psvc.get(s, project_id)
    svc.check_piece(s, p, item_id, body.text, llm)
    return svc.view(s, p)


@router.post("/items/{item_id}/accept", response_model=S.RunningView)
def accept(project_id: str, item_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    svc.accept_piece(s, p, item_id)
    return svc.view(s, p)


@router.post("/money", status_code=201, response_model=S.RunningView)
def add_money(project_id: str, body: MoneyIn, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    svc.add_money(s, p, body.kind, body.amount, body.on_date, body.note)
    return svc.view(s, p)


@router.delete("/money/{entry_id}", response_model=S.RunningView)
def remove_money(project_id: str, entry_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    svc.remove_money(s, p, entry_id)
    return svc.view(s, p)


@router.post("/advice", response_model=S.RunningView)
def advise(project_id: str, s: Session = Depends(session), llm=Depends(llm_factory)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    svc.advise(s, p, llm)
    return svc.view(s, p)


@router.post("/advice/answer", response_model=S.RunningView)
def answer_advice(project_id: str, body: AdviceIn, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    svc.answer_advice(s, p, body.take)
    return svc.view(s, p)
