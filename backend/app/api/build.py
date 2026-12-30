"""Build it: the parts, their tests, joining them, trying the whole thing and turning it on."""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlmodel import Session

from ..domain import build as svc, projects as psvc
from . import schemas as S
from .deps import llm_factory, session

router = APIRouter(prefix="/api/projects/{project_id}/build", tags=["build"])


class PartIn(BaseModel):
    name: str
    purpose: str
    maker: str = ""
    needs: list[str] = Field(default_factory=list, description="Keys, or names of parts added in the same call.")
    tests: list[str] = Field(default_factory=list)


class PartsIn(BaseModel):
    parts: list[PartIn]


class PartPatch(BaseModel):
    name: str | None = None
    purpose: str | None = None
    maker: str | None = None
    needs: list[str] | None = None
    tests: list[str] | None = None


class SuggestIn(BaseModel):
    use_claude: bool = False


class OrderIn(BaseModel):
    keys: list[str]


class WorkIn(BaseModel):
    text: str = ""
    restore: int | None = Field(None, description="Go back to this version instead: its text becomes the newest version.")


class TestIn(BaseModel):
    result: Literal["", "passed", "failed"]
    note: str = ""


class RuleIn(BaseModel):
    id: str = ""
    text: str
    answer: Literal["go", "ask", "never"]


class RulesIn(BaseModel):
    rules: list[RuleIn]


class TryoutIn(BaseModel):
    what: str
    worked: bool
    note: str = ""
    parts: list[str] | None = Field(None, description="The parts that were tried. Leave out for all of them.")


class Confirm(BaseModel):
    confirmation: str


@router.get("", response_model=S.BuildView)
def overview(project_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    return svc.view(s, psvc.get(s, project_id))


@router.post("/suggest", response_model=list[S.PartIdea])
def suggest(project_id: str, body: SuggestIn, s: Session = Depends(session), llm=Depends(llm_factory)) -> list[dict[str, Any]]:
    """Parts to choose from. Nothing is saved. Free from the plan, or one metered Claude call."""
    return svc.suggest(s, psvc.get(s, project_id), llm if body.use_claude else None)


@router.post("/parts", status_code=201, response_model=S.BuildView)
def add(project_id: str, body: PartsIn, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    svc.add_parts(s, p, [x.model_dump() for x in body.parts])
    return svc.view(s, p)


@router.put("/order", response_model=S.BuildView)
def order(project_id: str, body: OrderIn, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    svc.reorder(s, p, body.keys)
    return svc.view(s, p)


@router.put("/rules", response_model=S.BuildView)
def rules(project_id: str, body: RulesIn, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    svc.set_rules(s, p, [x.model_dump() for x in body.rules])
    return svc.view(s, p)


@router.post("/tryouts", status_code=201, response_model=S.BuildView)
def tryout(project_id: str, body: TryoutIn, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    svc.add_tryout(s, p, body.what, body.worked, body.note, body.parts)
    return svc.view(s, p)


@router.post("/turn-on", response_model=S.BuildView)
def turn_on(project_id: str, body: Confirm, s: Session = Depends(session)) -> dict[str, Any]:
    """The director's typed YES that the whole thing works and starts for real."""
    p = psvc.get(s, project_id)
    svc.turn_on(s, p, body.confirmation)
    return svc.view(s, p)


@router.get("/parts/{key}", response_model=S.PartView)
def part(project_id: str, key: str, s: Session = Depends(session)) -> dict[str, Any]:
    return svc.detail(s, psvc.get(s, project_id), key)


@router.patch("/parts/{key}", response_model=S.PartView)
def change(project_id: str, key: str, body: PartPatch, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    svc.update_part(s, p, key, body.model_dump(exclude_none=True))
    return svc.detail(s, p, key)


@router.delete("/parts/{key}", response_model=S.BuildView)
def remove(project_id: str, key: str, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    svc.remove_part(s, p, key)
    return svc.view(s, p)


@router.post("/parts/{key}/work", status_code=201, response_model=S.PartView)
def work(project_id: str, key: str, body: WorkIn, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    svc.add_work(s, p, key, body.text, body.restore)
    return svc.detail(s, p, key)


@router.put("/parts/{key}/tests/{test_id}", response_model=S.PartView)
def test(project_id: str, key: str, test_id: str, body: TestIn, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    svc.record_test(s, p, key, test_id, body.result, body.note)
    return svc.detail(s, p, key)


@router.post("/parts/{key}/check", response_model=S.PartView)
def check(project_id: str, key: str, s: Session = Depends(session), llm=Depends(llm_factory)) -> dict[str, Any]:
    """Claude reads the newest report and fills in the tests it can back with the report's own words."""
    p = psvc.get(s, project_id)
    svc.check_work(s, p, key, llm)
    return svc.detail(s, p, key)


@router.post("/parts/{key}/approve", response_model=S.PartView)
def approve(project_id: str, key: str, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    svc.approve_part(s, p, key)
    return svc.detail(s, p, key)


@router.post("/parts/{key}/join", response_model=S.PartView)
def join(project_id: str, key: str, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    svc.join(s, p, key)
    return svc.detail(s, p, key)
