"""Concurrency without a global lock (Postgres). On SQLite these are no-ops and the process-wide
WRITE_LOCK serializes requests instead.

- lock_project: `SELECT ... FOR UPDATE` on the project row. Held until the transaction ends, so two
  requests that change the same project (budget checks, approvals, state edits) run one after the other.
- get_for_update: lock one row and reload it, so a check like "is this action still approved?" sees the
  committed truth. This is what makes Execute run exactly once when clicked twice.
- lock_audit: a transaction-scoped advisory lock around audit appends, keeping the hash chain linear.

Rule: never make a network call (LLM, connector, MCP) while holding these. Commit first.
"""
from __future__ import annotations

from typing import TypeVar

from sqlalchemy import text
from sqlmodel import Session, SQLModel, select

from ..db.tables import Project

M = TypeVar("M", bound=SQLModel)
AUDIT_LOCK_KEY = 0x434F504D           # "COPM"


def is_postgres(s: Session) -> bool:
    return s.get_bind().dialect.name == "postgresql"


def lock_project(s: Session, project_id: str) -> None:
    if is_postgres(s):
        s.exec(select(Project.id).where(Project.id == project_id).with_for_update()).first()


def get_for_update(s: Session, model: type[M], key: str) -> M | None:
    q = select(model).where(model.id == key)  # type: ignore[attr-defined]
    if is_postgres(s):
        q = q.with_for_update()
    return s.exec(q.execution_options(populate_existing=True)).first()


def lock_audit(s: Session) -> None:
    if is_postgres(s):
        s.connection().execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": AUDIT_LOCK_KEY})
