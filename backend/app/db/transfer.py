"""One-shot copy of a SQLite database into an empty, migrated Postgres database.

Rows are copied table by table in foreign-key order with the same values; integer id sequences are
moved past the copied ids; then row counts and the audit hash chain are verified on Postgres.
Full-text search needs no copy: Postgres derives chunk.tsv from chunk.text on insert.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import Integer, func, select as sa_select, text
from sqlmodel import Session, SQLModel

from . import tables  # noqa: F401  (registers every table)
from .session import Database

SKIP = {"alembic_version"}


def copy_sqlite_to_postgres(src_url: str, dst_url: str, batch: int = 1000) -> dict[str, Any]:
    src, dst = Database(src_url), Database(dst_url)
    if not src.is_sqlite or dst.is_sqlite:
        raise ValueError("Source must be SQLite and target must be Postgres.")
    dst.migrate()
    tables_ = [t for t in SQLModel.metadata.sorted_tables if t.name not in SKIP]
    with dst.engine.connect() as d:
        busy = [t.name for t in tables_ if d.execute(sa_select(func.count()).select_from(t)).scalar()]
        busy = [n for n in busy if n != "pack"]           # built-in packs are loaded on every start
    if busy:
        raise ValueError(f"Target database is not empty ({', '.join(busy)}). Use a fresh database.")
    counts: dict[str, int] = {}
    with src.engine.connect() as s_conn, dst.engine.begin() as d_conn:
        d_conn.execute(tables.Pack.__table__.delete())
        for t in tables_:
            rows = [dict(r._mapping) for r in s_conn.execute(sa_select(t))]
            for i in range(0, len(rows), batch):
                d_conn.execute(t.insert(), rows[i:i + batch])
            counts[t.name] = len(rows)
            pk = list(t.primary_key.columns)
            if len(pk) == 1 and isinstance(pk[0].type, Integer) and rows:
                d_conn.execute(text(f"SELECT setval(pg_get_serial_sequence('\"{t.name}\"', '{pk[0].name}'), "
                                    f"(SELECT MAX(\"{pk[0].name}\") FROM \"{t.name}\"))"))
    with dst.engine.connect() as d:
        mismatched = {t.name: (counts[t.name], n) for t in tables_
                      if (n := d.execute(sa_select(func.count()).select_from(t)).scalar()) != counts[t.name]}
    from ..domain import audit
    with Session(dst.engine) as s:
        chain = audit.verify(s)
    return {"copied": counts, "mismatched": mismatched, "audit_chain": chain}
