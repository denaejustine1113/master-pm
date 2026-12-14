"""Asset files: streamed uploads (raw request body), listing and download."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool
from sqlmodel import Session

from ..domain import asset_files as afs, projects as psvc
from . import schemas as S
from .deps import session

router = APIRouter(prefix="/api/projects/{project_id}/assets/{key}/files", tags=["state & assets"])


@router.get("", response_model=S.AssetFileList)
def list_files(project_id: str, key: str, request: Request, s: Session = Depends(session)) -> dict[str, Any]:
    p = psvc.get(s, project_id)
    return {"files": [afs.out(f) for f in afs.files_of(s, p, key)],
            "max_upload_mb": request.app.state.settings.max_upload_mb}


@router.put("", response_model=S.AssetFileOut, status_code=201,
            openapi_extra={"requestBody": {"required": True, "content": {"application/octet-stream": {
                "schema": {"type": "string", "format": "binary"}}}}})
async def upload(project_id: str, key: str, request: Request,
                 filename: str = Query(..., max_length=255, description="The original file name.")) -> dict[str, Any]:
    """Stream the raw request body into a new version of this asset's file. Not multipart: the bytes go
    straight to disk, so memory stays flat for large audio/video. The size limit is PM_MAX_UPLOAD_MB."""
    cfg, db = request.app.state.settings, request.app.state.db
    max_bytes = cfg.max_upload_mb * 1024 * 1024
    declared = request.headers.get("content-length")

    def prepare():
        with db.session() as s:
            p = psvc.get(s, project_id)
            afs._asset(s, p, key)                              # 404 before reading a byte
        d = afs.asset_dir(cfg.home, project_id, key)
        afs.check_size(int(declared) if declared and declared.isdigit() else None, max_bytes, d)
        return d

    d = await run_in_threadpool(prepare)
    part, size, digest = await afs.stream_to_part(request.stream(), d, max_bytes)

    def commit():
        with db.write() as s:
            return afs.out(afs.commit_upload(s, cfg.home, psvc.get(s, project_id), key, filename, part, size, digest))
    return await run_in_threadpool(commit)


@router.get("/{file_id}")
def download(project_id: str, key: str, file_id: str, request: Request, s: Session = Depends(session)) -> FileResponse:
    """Always served as a download (attachment), never rendered in the browser."""
    f, path = afs.file_path(s, request.app.state.settings.home, psvc.get(s, project_id), key, file_id)
    return FileResponse(path, media_type="application/octet-stream", filename=f.filename,
                        headers={"X-Content-Type-Options": "nosniff"})
