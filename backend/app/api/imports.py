"""Import a whole project from another AI or tool."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel
from sqlmodel import Session

from ..config import Settings
from ..domain import importer, projects as psvc
from ..domain.errors import Invalid
from . import schemas as S
from .deps import session, settings

router = APIRouter(prefix="/api", tags=["import"])


class BringInIn(BaseModel):
    import_id: str
    items: list[str]


@router.post("/imports", status_code=201, response_model=S.ImportStarted)
def start_import(cfg: Settings = Depends(settings)) -> dict[str, str]:
    return {"import_id": importer.start(cfg.home)}


@router.post("/imports/{import_id}/files", status_code=204)
def add_files(import_id: str, files: list[UploadFile] = File(...), paths: list[str] = Form(...),
              cfg: Settings = Depends(settings)) -> None:
    """Add files. `paths` gives each file's place in its folder, in the same order. A big folder comes in several calls."""
    if len(files) != len(paths):
        raise Invalid("Send one path for each file.")
    for f, path in zip(files, paths):
        importer.add_file(cfg.home, import_id, path, f.file.read())


@router.post("/imports/{import_id}/read", response_model=S.ImportContents)
def read_import(import_id: str, cfg: Settings = Depends(settings)) -> dict:
    """What the upload holds, grouped into projects. Free: no AI is used and nothing leaves the server."""
    return importer.read(cfg.home, import_id)


@router.delete("/imports/{import_id}", status_code=204)
def discard_import(import_id: str, cfg: Settings = Depends(settings)) -> None:
    importer.discard(cfg.home, import_id)


@router.post("/projects/{project_id}/import", response_model=S.ImportResult)
def bring_in(project_id: str, body: BringInIn, s: Session = Depends(session),
             cfg: Settings = Depends(settings)) -> dict:
    """Add picked items to a project as documents, up to 50 at a time."""
    p = psvc.get(s, project_id)
    return importer.bring_in(s, cfg.home, p, psvc.spec_for(s, p), body.import_id, body.items)
