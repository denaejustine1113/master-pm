"""Shared API dependencies."""
from __future__ import annotations

from typing import Iterator

from fastapi import Request
from sqlmodel import Session

from ..config import Settings
from ..domain.locks import lock_project


def settings(request: Request) -> Settings:
    return request.app.state.settings


def llm_factory(request: Request):
    return request.app.state.llm_factory


def session(request: Request) -> Iterator[Session]:
    """One session per request. On Postgres, a request that changes a project first locks that project's
    row, so concurrent changes to one project apply one at a time (the lock ends at the first commit)."""
    with request.app.state.db.session() as s:
        pid = request.path_params.get("project_id")
        if pid and request.method not in ("GET", "HEAD", "OPTIONS"):
            lock_project(s, pid)
        yield s
