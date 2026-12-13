"""Engine, sessions and programmatic migrations."""
from __future__ import annotations

import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from alembic import command
from alembic.config import Config
from sqlalchemy import event
from sqlmodel import Session, create_engine

BACKEND_DIR = Path(__file__).resolve().parents[2]
# SQLite (dev/tests): single-writer design. API requests (middleware) and background job runners
# take this lock around their database work, so the hash-chained audit log stays linear.
# Postgres (deployments): no global lock. Correctness comes from row locks (SELECT ... FOR UPDATE on
# the project and the action being approved/executed) and a transaction-scoped advisory lock around
# audit appends. See domain/locks.py.
WRITE_LOCK = threading.Lock()


class Database:
    def __init__(self, url: str):
        self.url = url
        self.is_sqlite = url.startswith("sqlite")
        if self.is_sqlite:
            self.engine = create_engine(url, connect_args={"check_same_thread": False})

            @event.listens_for(self.engine, "connect")
            def _pragmas(dbapi_conn, _):  # noqa: ANN001
                cur = dbapi_conn.cursor()
                cur.execute("PRAGMA foreign_keys=ON")
                cur.execute("PRAGMA journal_mode=WAL")
                cur.close()
        else:
            self.engine = create_engine(url, pool_pre_ping=True, pool_size=10, max_overflow=10,
                                        connect_args={"options": "-c timezone=UTC"})

    @property
    def global_lock(self) -> bool:
        """Whether requests and job runners must serialize on WRITE_LOCK (SQLite only)."""
        return self.is_sqlite

    def migrate(self) -> None:
        cfg = Config(str(BACKEND_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(BACKEND_DIR / "app" / "db" / "migrations"))
        cfg.set_main_option("sqlalchemy.url", self.url)
        with self.engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "head")

    @contextmanager
    def session(self) -> Iterator[Session]:
        with Session(self.engine, expire_on_commit=False) as s:
            yield s

    @contextmanager
    def write(self) -> Iterator[Session]:
        """For background threads: a session, held under the process-wide write lock on SQLite."""
        if not self.global_lock:
            with Session(self.engine, expire_on_commit=False) as s:
                yield s
            return
        with WRITE_LOCK, Session(self.engine, expire_on_commit=False) as s:
            yield s
