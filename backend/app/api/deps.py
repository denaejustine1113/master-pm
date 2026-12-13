"""Shared API dependencies."""
from __future__ import annotations

from typing import Iterator

from fastapi import Request
from sqlmodel import Session

from ..config import Settings


def settings(request: Request) -> Settings:
    return request.app.state.settings


def llm_factory(request: Request):
    return request.app.state.llm_factory


def session(request: Request) -> Iterator[Session]:
    with request.app.state.db.session() as s:
        yield s
