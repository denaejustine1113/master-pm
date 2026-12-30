"""Changing, replacing and deleting a project's files after upload, and notes written in the app.

* The document keeps its id through a change, so findings and plan steps still point at it. Its stored file, text and
  search index are swapped for the new version, and the old version is removed from disk.
* Everything that feeds the AI or search reads the index, so only the current version is ever used. Findings that came
  from the old text are marked `outdated`: they stay visible, and keep a gate closed, until the kickoff runs again, but
  their text is no longer sent to the model.
* A plan build or job that has started on a file holds it: change the file once that is finished or stopped.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from sqlmodel import Session, select

from ..db.tables import Document, Finding, Job, JobItem, Project, utcnow
from . import audit, ingestion
from .errors import Conflict, Invalid, NotFound
from .jobs import PLAN_BUILD
from .packs import PackSpec
from .projects import project_dir

MAX_EDIT_BYTES, MAX_NAME = 2 * 1024 * 1024, 200
FINISHED = ("completed", "cancelled", "failed")


def get(s: Session, project: Project, doc_id: str) -> Document:
    d = s.get(Document, doc_id)
    if d is None or d.project_id != project.id:
        raise NotFound("That file is no longer in this project.")
    return d


def row(d: Document) -> dict[str, Any]:
    return {**d.model_dump(mode="json"), "editable": d.ext in ingestion.TEXT_EXT and d.size_bytes <= MAX_EDIT_BYTES}


def _raw_text(home: Path, d: Document) -> str:
    """The file's own text, exactly. Indexed text can't be edited: its pieces overlap and its spacing is reduced."""
    if not row(d)["editable"]:
        raise Invalid(f"{d.filename} can't be edited here. Change it on your computer, then use Replace.")
    try:
        return (project_dir(home, d.project_id) / d.rel_path).read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise Invalid(f"{d.filename} is saved in a text format that can't be edited here. Use Replace instead.") from exc
    except OSError as exc:
        raise NotFound(f"The stored copy of {d.filename} is missing. Use Replace to upload it again.") from exc


def content(s: Session, home: Path, project: Project, doc_id: str) -> dict[str, Any]:
    d = get(s, project, doc_id)
    return {"document_id": d.id, "filename": d.filename, "sha256": d.sha256, "text": _raw_text(home, d)}


def _name(name: str) -> str:
    name = re.sub(r"[\x00-\x1f]+", " ", name).strip()
    if not name or len(name) > MAX_NAME:
        raise Invalid(f"Give it a name of 1 to {MAX_NAME} characters.")
    return name


def _encode(text: str) -> bytes:
    if not text.strip():
        raise Invalid("There is no text to save.")
    data = text.encode("utf-8", "replace")
    if len(data) > MAX_EDIT_BYTES:
        raise Invalid("That is too long to save here. Upload it as a file instead.")
    return data


def add_note(s: Session, home: Path, project: Project, spec: PackSpec, title: str, text: str,
             actor: str = "director") -> Document:
    title = re.sub(r"\.(md|txt)$", "", _name(re.sub(r"[\\/]+", "-", title)), flags=re.I)
    name = _name(f"{title}.md")
    if any(d.filename.lower() == name.lower() for d in
           s.exec(select(Document).where(Document.project_id == project.id))):
        raise Conflict(f"There is already a file called {name}. Edit that one, or use another title.")
    # The title goes into the text too, so a search for it finds the note.
    body = text.strip()
    data = _encode(body and f"# {title}\n\n{body}\n")
    doc, new = ingestion.ingest(s, home, project, spec, name, data, actor)
    if not new:
        raise Conflict(f"{doc.filename} already holds exactly this text.")
    return doc


# ------------------------------------------------------------------ what a change touches
def _release(s: Session, project: Project, d: Document, readable: bool, actor: str) -> list[str]:
    """Refuse while started work holds this file. Work that was only set up, and can't go on, is cancelled (it cost
    nothing). Returns the titles of what was cancelled."""
    stop: list[Job] = []
    for j in s.exec(select(Job).where(Job.project_id == project.id, Job.status.not_in(FINISHED))):
        build, src = j.kind == PLAN_BUILD, j.item_source
        if build:
            uses = d.id == src.get("plan_doc_id") or any(r["id"] == d.id for r in src.get("docs", []))
        else:
            uses = src.get("type") == "documents" and s.exec(
                select(JobItem.id).where(JobItem.job_id == j.id, JobItem.key == d.id)).first() is not None
        if not uses:
            continue
        if j.status != "proposed":
            what, where = ("The plan being built", "Plan") if build else (f"The job “{j.title}”", "Jobs")
            raise Conflict(f"{what} is using {d.filename}. Finish or stop it on the {where} page, then change the file.")
        if build or not readable:                       # a build's sections are measured when it is set up
            stop.append(j)
    for j in stop:
        j.status, j.finished_at, j.updated_at = "cancelled", utcnow(), utcnow()
        s.add(j)
        audit.record(s, project.id, actor, "plan.build_stopped" if j.kind == PLAN_BUILD else "job.cancel", {"job_id": j.id})
    return [j.title for j in stop]


def _outdate(s: Session, project: Project, d: Document) -> None:
    for f in s.exec(select(Finding).where(Finding.project_id == project.id)):
        if d.id in f.source_doc_ids:
            f.detail = {**f.detail, "outdated": True}
            s.add(f)
    if ko := project.settings.get("kickoff"):
        project.settings = {**project.settings, "kickoff": {**ko, "files_changed": True}}
        s.add(project)


# ------------------------------------------------------------------ changes
def _change(s: Session, home: Path, project: Project, spec: PackSpec, d: Document, name: str, data: bytes,
            how: str, actor: str) -> tuple[Document, list[str]]:
    old_name, old_sha, folder = d.filename, d.sha256, project_dir(home, project.id)
    f = ingestion.store(folder, name, data)
    if f.rel_path == d.rel_path and name == old_name:
        return d, []                                    # nothing changed
    same = s.exec(select(Document).where(Document.project_id == project.id, Document.sha256 == f.sha256,
                                         Document.id != d.id)).first()
    old_path, new_path = folder / d.rel_path, folder / f.rel_path
    try:
        if same:
            raise Conflict(f"{same.filename} already holds exactly this. Nothing was changed.")
        stopped = _release(s, project, d, bool(f.text.strip()), actor)
        role, conf, why = d.role, d.role_confidence, d.role_reason
        if not why.startswith("set by "):               # a role the director picked stays
            role, conf, why = ingestion.classify(spec, new_path, f.text)
        d.filename, d.role, d.role_confidence, d.role_reason = name, role, conf, why
        for k, v in f.fields().items():
            setattr(d, k, v)
        d.meta = {**d.meta, "changed_at": utcnow().isoformat()}
        s.add(d)
        ingestion.unindex(s, d.id)
        ingestion.index(s, d, f.text)
        if f.sha256 != old_sha:
            _outdate(s, project, d)
        audit.record(s, project.id, actor, "document.changed",
                     {"document_id": d.id, "filename": name, "was": old_name, "how": how, "status": d.status})
        s.commit()
    except Exception:
        s.rollback()
        if new_path != old_path and not (same and same.rel_path == f.rel_path):
            new_path.unlink(missing_ok=True)
        raise
    if new_path != old_path:
        old_path.unlink(missing_ok=True)
    return d, stopped


def edit(s: Session, home: Path, project: Project, spec: PackSpec, doc_id: str, text: str, filename: str,
         base_sha256: str, actor: str = "director") -> tuple[Document, list[str]]:
    """Save new text. `base_sha256` is the version the edit started from, so a newer change is never overwritten."""
    d = get(s, project, doc_id)
    before = _raw_text(home, d)
    if d.sha256 != base_sha256:
        raise Conflict("This file changed after you opened it. Copy your text, then open the file again.")
    name = _name(filename or d.filename)
    if Path(name).suffix.lower() != d.ext:
        name = _name(name + d.ext)
    text = text.replace("\r\n", "\n")                   # a browser edits with plain newlines: keep the file's own kind
    crlf = "\r\n" in before
    if text == before.replace("\r\n", "\n"):
        data = (project_dir(home, project.id) / d.rel_path).read_bytes()        # only the name changed
    else:
        data = _encode(text.replace("\n", "\r\n") if crlf else text)
    return _change(s, home, project, spec, d, name, data, "edited", actor)


def replace(s: Session, home: Path, project: Project, spec: PackSpec, doc_id: str, filename: str, data: bytes,
            actor: str = "director") -> tuple[Document, list[str]]:
    d = get(s, project, doc_id)
    if not data:
        raise Invalid("That file is empty.")
    return _change(s, home, project, spec, d, _name(filename), data, "replaced", actor)


def delete(s: Session, home: Path, project: Project, doc_id: str, actor: str = "director") -> list[str]:
    d = get(s, project, doc_id)
    stopped = _release(s, project, d, False, actor)
    path = project_dir(home, project.id) / d.rel_path
    _outdate(s, project, d)
    ingestion.unindex(s, d.id)
    s.delete(d)
    audit.record(s, project.id, actor, "document.deleted", {"document_id": d.id, "filename": d.filename})
    s.commit()
    path.unlink(missing_ok=True)
    return stopped
