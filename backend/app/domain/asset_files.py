"""Files for assets, stored under <data>/projects/<project_id>/assets/<asset_key>/v<version>_<name>.

- Streaming: the request body is written to a temporary `.part` file chunk by chunk (hashing and counting as
  it goes) and renamed into place only when complete. Memory use stays flat whatever the file size.
- Size: refused up front when the declared Content-Length is too big, and cut off mid-stream if the body
  turns out bigger (the partial file is deleted).
- Paths: the asset key must already be folder-safe; the filename is reduced to a strict allowlist; the final
  path is checked to be inside the project's assets folder before anything is written.
"""
from __future__ import annotations

import hashlib
import mimetypes
import os
import re
import shutil
import unicodedata
import uuid
from pathlib import Path
from typing import Any, AsyncIterator

from sqlmodel import Session, func, select

from ..db.tables import Asset, AssetFile, Project
from . import audit
from .auth import who
from .errors import DomainError, Invalid, NotFound
from .locks import lock_project
from .projects import project_dir

KEY_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
MAX_NAME = 120
FREE_SPACE_MARGIN = 100 * 1024 * 1024


class TooLarge(DomainError):
    status_code = 413


class InsufficientStorage(DomainError):
    status_code = 507


def safe_filename(name: str) -> str:
    """Keep only the last path component, then only [A-Za-z0-9._-]; no leading dots, no reserved names."""
    base = re.split(r"[\\/]", name or "")[-1]
    base = unicodedata.normalize("NFKD", base)                       # é -> e + accent mark ...
    base = "".join(c for c in base if not unicodedata.combining(c))   # ... then drop the mark
    base = re.sub(r"[^A-Za-z0-9._-]", "_", base)
    base = re.sub(r"_+", "_", base)
    base = re.sub(r"\.{2,}", ".", base).strip(" ._")
    if not base:
        return "file"
    stem, dot, ext = base.rpartition(".")
    if not dot:
        stem, ext = base, ""
    if stem.upper() in WINDOWS_RESERVED or base.upper() in WINDOWS_RESERVED:
        stem = "_" + stem
    ext = ext[:16]
    stem = stem[:MAX_NAME - len(ext) - 1] if ext else stem[:MAX_NAME]
    return f"{stem}.{ext}" if ext else stem


def _asset(s: Session, project: Project, key: str) -> Asset:
    a = s.exec(select(Asset).where(Asset.project_id == project.id, Asset.key == key)).first()
    if a is None:
        raise NotFound(f"No asset {key}.")
    return a


def asset_dir(home: Path, project_id: str, key: str) -> Path:
    if not KEY_RX.match(key) or ".." in key:
        raise Invalid(f"Asset key {key!r} can't be used as a folder name: use letters, digits, dot, dash or "
                      "underscore (up to 64), starting with a letter or digit.")
    root = (project_dir(home, project_id) / "assets").resolve()
    d = (root / key).resolve()
    if d.parent != root:
        raise Invalid("Refused: the asset folder would be outside the project's assets folder.")
    return d


def check_size(declared: int | None, max_bytes: int, target_dir: Path) -> None:
    if declared is not None and declared > max_bytes:
        raise TooLarge(f"The file is {declared / 1048576:.1f} MB; the limit is {max_bytes // 1048576} MB "
                       "(PM_MAX_UPLOAD_MB).")
    probe = target_dir if target_dir.exists() else target_dir.parent
    while not probe.exists():
        probe = probe.parent
    free = shutil.disk_usage(probe).free
    if declared is not None and declared + FREE_SPACE_MARGIN > free:
        raise InsufficientStorage(f"Not enough disk space for this file ({free // 1048576} MB free).")


async def stream_to_part(chunks: AsyncIterator[bytes], target_dir: Path, max_bytes: int) -> tuple[Path, int, str]:
    """Write the body to a temporary .part file in target_dir. Returns (path, size, sha256)."""
    import anyio
    target_dir.mkdir(parents=True, exist_ok=True)
    part = target_dir / f".upload-{uuid.uuid4().hex}.part"
    h, size = hashlib.sha256(), 0
    try:
        async with await anyio.open_file(part, "wb") as f:
            async for chunk in chunks:
                if not chunk:
                    continue
                size += len(chunk)
                if size > max_bytes:
                    raise TooLarge(f"The upload passed the {max_bytes // 1048576} MB limit (PM_MAX_UPLOAD_MB) "
                                   "and was stopped; nothing was kept.")
                h.update(chunk)
                await f.write(chunk)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    if size == 0:
        part.unlink(missing_ok=True)
        raise Invalid("The upload was empty.")
    return part, size, h.hexdigest()


def commit_upload(s: Session, home: Path, project: Project, key: str, original_name: str, part: Path, size: int,
                  sha256: str, actor: str = "director") -> AssetFile:
    """Give the file its version, move it into place, record it. Removes the .part file on any failure."""
    try:
        lock_project(s, project.id)
        a = _asset(s, project, key)
        version = (s.exec(select(func.max(AssetFile.version)).where(AssetFile.asset_id == a.id)).one() or 0) + 1
        name = safe_filename(original_name)
        d = asset_dir(home, project.id, key)
        final = (d / f"v{version}_{name}").resolve()
        if final.parent != d:
            raise Invalid("Refused: the file would be stored outside the asset's folder.")
        os.replace(part, final)                         # atomic within the same folder
        rel = final.relative_to(project_dir(home, project.id).resolve()).as_posix()
        f = AssetFile(project_id=project.id, asset_id=a.id, version=version, filename=final.name,
                      original_name=(original_name or "")[:255], rel_path=rel, size_bytes=size, sha256=sha256,
                      mime=mimetypes.guess_type(name)[0] or "application/octet-stream", uploaded_by=who(actor))
        s.add(f)
        audit.record(s, project.id, actor, "asset.file_uploaded",
                     {"key": key, "file_id": f.id, "version": version, "filename": final.name,
                      "size_bytes": size, "sha256": sha256})
        s.commit()
        return f
    except BaseException:
        part.unlink(missing_ok=True)
        raise


def files_of(s: Session, project: Project, key: str) -> list[AssetFile]:
    a = _asset(s, project, key)
    return s.exec(select(AssetFile).where(AssetFile.asset_id == a.id).order_by(AssetFile.version.desc())).all()


def file_path(s: Session, home: Path, project: Project, key: str, file_id: str) -> tuple[AssetFile, Path]:
    a = _asset(s, project, key)
    f = s.get(AssetFile, file_id)
    if f is None or f.asset_id != a.id:
        raise NotFound(f"No file {file_id} on asset {key}.")
    root = project_dir(home, project.id).resolve()
    p = (root / f.rel_path).resolve()
    if root not in p.parents or not p.is_file():
        raise NotFound("The stored file is missing.")
    return f, p


def out(f: AssetFile) -> dict[str, Any]:
    return {"id": f.id, "version": f.version, "filename": f.filename, "original_name": f.original_name,
            "size_bytes": f.size_bytes, "sha256": f.sha256, "mime": f.mime, "uploaded_by": f.uploaded_by,
            "created_at": f.created_at.isoformat()}
