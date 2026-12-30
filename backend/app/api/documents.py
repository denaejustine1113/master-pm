"""Documents, search, kickoff (inventory + reconcile) and findings."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, UploadFile
from pydantic import BaseModel
from sqlmodel import Session, select

from ..config import Settings
from ..db.tables import Document, Finding
from ..domain import documents, ingestion, kickoff, projects as psvc
from ..domain.errors import Invalid
from .deps import llm_factory, session, settings

router = APIRouter(prefix="/api/projects/{project_id}", tags=["documents & kickoff"])
MAX_UPLOAD_BYTES = 200 * 1024 * 1024


class RoleIn(BaseModel):
    role: str


class NoteIn(BaseModel):
    title: str
    text: str


class ContentIn(BaseModel):
    text: str
    base_sha256: str                             # the version being edited, from GET .../content
    filename: str = ""


class DocumentContent(BaseModel):
    document_id: str
    filename: str
    sha256: str
    text: str


class DocumentChanged(BaseModel):
    document: dict[str, Any]
    stopped: list[str]                           # plan builds and jobs that were set up on the old version, now cancelled


class DocumentDeleted(BaseModel):
    deleted: str
    stopped: list[str]


class FindingIn(BaseModel):
    status: str
    resolution: str = ""


@router.get("/documents")
def list_documents(project_id: str, s: Session = Depends(session)) -> list[dict[str, Any]]:
    psvc.get(s, project_id)
    return [documents.row(d) for d in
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
        (added if new else duplicates).append(documents.row(doc))
    long_docs = sum(1 for d in s.exec(select(Document).where(Document.project_id == p.id)) if d.word_count >= 1500)
    return {"added": added, "duplicates": duplicates,
            "suggest_parallel_reconcile": long_docs >= kickoff.ULTRACODE_DOC_THRESHOLD}


@router.patch("/documents/{doc_id}")
def set_role(project_id: str, doc_id: str, body: RoleIn, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    return documents.row(ingestion.set_role(s, p, doc_id, body.role))


@router.post("/documents/notes", status_code=201)
def add_note(project_id: str, body: NoteIn, s: Session = Depends(session),
             cfg: Settings = Depends(settings)) -> dict[str, Any]:
    """Add typed or pasted text as a document, without a file."""
    p = psvc.get(s, project_id)
    return documents.row(documents.add_note(s, cfg.home, p, psvc.spec_for(s, p), body.title, body.text))


@router.get("/documents/{doc_id}/content", response_model=DocumentContent)
def document_content(project_id: str, doc_id: str, s: Session = Depends(session),
                     cfg: Settings = Depends(settings)) -> dict[str, Any]:
    """A text file exactly as stored, for editing."""
    return documents.content(s, cfg.home, psvc.get(s, project_id), doc_id)


@router.put("/documents/{doc_id}/content", response_model=DocumentChanged)
def edit_document(project_id: str, doc_id: str, body: ContentIn, s: Session = Depends(session),
                  cfg: Settings = Depends(settings)) -> dict[str, Any]:
    """Save new text (and optionally a new name). Search and the brain use only the new version."""
    p = psvc.get(s, project_id)
    d, stopped = documents.edit(s, cfg.home, p, psvc.spec_for(s, p), doc_id, body.text, body.filename, body.base_sha256)
    return {"document": documents.row(d), "stopped": stopped}


@router.put("/documents/{doc_id}/file", response_model=DocumentChanged)
def replace_document(project_id: str, doc_id: str, file: UploadFile = File(...), s: Session = Depends(session),
                     cfg: Settings = Depends(settings)) -> dict[str, Any]:
    """Swap the file for a new version. It keeps its place, and search and the brain use only the new version."""
    p = psvc.get(s, project_id)
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise Invalid("That file is larger than 200 MB.")
    d, stopped = documents.replace(s, cfg.home, p, psvc.spec_for(s, p), doc_id, file.filename or "file", data)
    return {"document": documents.row(d), "stopped": stopped}


@router.delete("/documents/{doc_id}", response_model=DocumentDeleted)
def delete_document(project_id: str, doc_id: str, s: Session = Depends(session),
                    cfg: Settings = Depends(settings)) -> dict[str, Any]:
    """Remove a document, its stored file and everything indexed from it."""
    return {"deleted": doc_id, "stopped": documents.delete(s, cfg.home, psvc.get(s, project_id), doc_id)}


@router.get("/documents/{doc_id}/text")
def document_text(project_id: str, doc_id: str, s: Session = Depends(session)) -> dict[str, Any]:
    documents.get(s, psvc.get(s, project_id), doc_id)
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
