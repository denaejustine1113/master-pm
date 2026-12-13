"""Documents, search, kickoff (inventory + reconcile) and findings."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, UploadFile
from pydantic import BaseModel
from sqlmodel import Session, select

from ..config import Settings
from ..db.tables import Document, Finding
from ..domain import ingestion, kickoff, projects as psvc
from ..domain.errors import NotFound
from .deps import llm_factory, session, settings

router = APIRouter(prefix="/api/projects/{project_id}", tags=["documents & kickoff"])
MAX_UPLOAD_BYTES = 200 * 1024 * 1024


class RoleIn(BaseModel):
    role: str


class FindingIn(BaseModel):
    status: str
    resolution: str = ""


@router.get("/documents")
def list_documents(project_id: str, s: Session = Depends(session)) -> list[dict[str, Any]]:
    psvc.get(s, project_id)
    return [d.model_dump(mode="json") for d in
            s.exec(select(Document).where(Document.project_id == project_id).order_by(Document.created_at))]


@router.post("/documents", status_code=201)
async def upload_documents(project_id: str, files: list[UploadFile] = File(...), s: Session = Depends(session),
                           cfg: Settings = Depends(settings)) -> dict[str, Any]:
    """Upload one or more documents; each is stored, extracted, classified and indexed."""
    p = psvc.get(s, project_id)
    spec = psvc.spec_for(s, p)
    added, duplicates = [], []
    for f in files:
        data = await f.read()
        if len(data) > MAX_UPLOAD_BYTES:
            duplicates.append({"filename": f.filename, "skipped": "larger than 200 MB"})
            continue
        doc, new = ingestion.ingest(s, cfg.home, p, spec, f.filename or "file", data)
        (added if new else duplicates).append(doc.model_dump(mode="json"))
    long_docs = sum(1 for d in s.exec(select(Document).where(Document.project_id == p.id)) if d.word_count >= 1500)
    return {"added": added, "duplicates": duplicates,
            "suggest_parallel_reconcile": long_docs >= kickoff.ULTRACODE_DOC_THRESHOLD}


@router.patch("/documents/{doc_id}")
def set_role(project_id: str, doc_id: str, body: RoleIn, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    return ingestion.set_role(s, p, doc_id, body.role).model_dump(mode="json")


@router.get("/documents/{doc_id}/text")
def document_text(project_id: str, doc_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    psvc.get(s, project_id)
    d = s.get(Document, doc_id)
    if d is None or d.project_id != project_id:
        raise NotFound(f"No document {doc_id}.")
    return {"document_id": doc_id, "text": ingestion.document_text(s, doc_id)}


@router.get("/search")
def search(project_id: str, q: str, limit: int = 20, s: Session = Depends(session)) -> list[dict[str, Any]]:
    psvc.get(s, project_id)
    return ingestion.search(s, project_id, q, limit)


@router.post("/kickoff")
def run_kickoff(project_id: str, s: Session = Depends(session), llm=Depends(llm_factory)) -> dict[str, Any]:
    """Kickoff steps 1-2: inventory & map, synthesize & reconcile (+ brain pass when enabled). Then draft the plan."""
    p = psvc.get(s, project_id)
    return kickoff.run(s, p, psvc.spec_for(s, p), llm_factory=llm)


@router.get("/findings")
def list_findings(project_id: str, kind: str | None = None, status: str | None = None,
                  s: Session = Depends(session)) -> list[dict[str, Any]]:
    psvc.get(s, project_id)
    q = select(Finding).where(Finding.project_id == project_id)
    if kind:
        q = q.where(Finding.kind == kind)
    if status:
        q = q.where(Finding.status == status)
    return [f.model_dump(mode="json") for f in s.exec(q.order_by(Finding.kind, Finding.created_at))]


@router.patch("/findings/{finding_id}")
def update_finding(project_id: str, finding_id: str, body: FindingIn, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    return kickoff.resolve(s, p, finding_id, body.status, body.resolution).model_dump(mode="json")
