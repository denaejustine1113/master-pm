"""Questions only the director can answer, with suggested answers."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlmodel import Session

from ..domain import projects as psvc, questions as svc
from . import schemas as S
from .deps import llm_factory, session

router = APIRouter(prefix="/api/projects/{project_id}/questions", tags=["questions"])


class AnswerIn(BaseModel):
    id: str
    answer: str = Field(description="Empty opens the question again.")


class SuggestIn(BaseModel):
    ids: list[str] | None = Field(None, description="Which ones; leave out for all that have no suggestions yet.")


@router.get("", response_model=S.QuestionsView)
def questions(project_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    return svc.view(s, psvc.get(s, project_id))


@router.put("/answer", response_model=S.QuestionsView)
def answer(project_id: str, body: AnswerIn, s: Session = Depends(session)) -> dict[str, Any]:
    """Save the director's answer. It finishes the step or settles the finding it belongs to."""
    p = psvc.get(s, project_id)
    svc.answer(s, p, body.id, body.answer)
    return svc.view(s, p)


@router.post("/suggest", response_model=S.QuestionsView)
def suggest(project_id: str, body: SuggestIn, s: Session = Depends(session), llm=Depends(llm_factory)) -> dict[str, Any]:
    """Suggest answers from the project's own files (one metered Brain call). Nothing is answered for the director."""
    p = psvc.get(s, project_id)
    svc.suggest(s, p, llm, body.ids)
    return svc.view(s, p)
