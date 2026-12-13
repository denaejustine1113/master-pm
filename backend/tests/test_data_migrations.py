"""The one-shot data tools: old workspace layout -> projects/<id>/docs, and SQLite -> Postgres."""
from __future__ import annotations

import io
import shutil

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app.config import load_settings
from app.db.tables import Document
from app.domain.layout import migrate
from app.main import create_app
from conftest import BRIEF, OWNER, OWNER_PW, PG_ADMIN, SPEC, _pg, pass_g1

P = lambda pid, path="": f"/api/projects/{pid}{path}"  # noqa: E731


def _sqlite_client(home) -> TestClient:
    from app.domain import auth
    app = create_app(load_settings(home, db_url=""))                 # always SQLite, whatever the test mode
    with app.state.db.write() as s:
        if auth.owner(s) is None:
            auth.create_owner(s, OWNER, OWNER_PW, "Owner")
    c = TestClient(app, headers={"X-PM-Request": "1"})
    assert c.post("/api/auth/login", json={"username": OWNER, "password": OWNER_PW}).status_code == 200
    return c


def _populate(c) -> str:
    pid = c.post("/api/projects", json={"name": "Carry Over"}).json()["id"]
    c.post(P(pid, "/documents"), files=[("files", ("brief.md", io.BytesIO(BRIEF.encode()))),
                                        ("files", ("spec.md", io.BytesIO(SPEC.encode())))])
    c.post(P(pid, "/kickoff"))
    c.patch(P(pid, "/settings"), json={"budget_ceiling": 50})
    pass_g1(c, pid)
    con = c.get(P(pid, "/connectors")).json()["connectors"][0]["id"]
    aid = c.post(P(pid, "/actions"), json={"connector_id": con, "tool": "simulate_paid_job",
                                           "params": {"units": 5}}).json()["action"]["id"]
    c.post(f"/api/approvals/{aid}/approve", json={"confirmation": "YES"})
    c.post(f"/api/approvals/{aid}/execute")
    c.post(P(pid, "/turn"), json={"message": "what next?"})
    return pid


def test_layout_migration_moves_old_workspaces(tmp_path):
    home = tmp_path / "ws"
    c = _sqlite_client(home)
    pid = _populate(c)
    # recreate the pre-phase-B layout by hand: <home>/<pid>/documents/...
    shutil.move(home / "projects" / pid, home / pid)
    (home / pid / "docs").rename(home / pid / "documents")
    db = c.app.state.db
    with db.write() as s:
        for d in s.exec(select(Document)).all():
            d.rel_path = "documents/" + d.rel_path.split("/", 1)[1]
            s.add(d)
        s.commit()
        dry = migrate(s, home)
        assert dry["move_dirs"] and dry["document_paths"] == 2 and (home / pid).is_dir()   # nothing moved yet
        done = migrate(s, home, apply=True)
        assert done["document_paths"] == 2
        for d in s.exec(select(Document)).all():
            assert d.rel_path.startswith("docs/") and (home / "projects" / pid / d.rel_path).is_file()
        assert migrate(s, home, apply=True)["move_dirs"] == []                           # idempotent
    assert not (home / pid).exists()


@pytest.mark.skipif(not PG_ADMIN, reason="needs PM_TEST_PG_URL (Postgres)")
def test_sqlite_data_copies_into_postgres_and_keeps_working(tmp_path):
    import uuid

    from app.db.transfer import copy_sqlite_to_postgres
    home = tmp_path / "src"
    c = _sqlite_client(home)
    pid = _populate(c)
    before = c.get(P(pid, "/overview")).json()
    name = f"pmtest_{uuid.uuid4().hex[:12]}"
    _pg(f'CREATE DATABASE "{name}"')
    dst = PG_ADMIN.rsplit("/", 1)[0] + "/" + name
    try:
        report = copy_sqlite_to_postgres(f"sqlite:///{home / 'pm.db'}", dst)
        assert report["mismatched"] == {} and report["audit_chain"]["ok"] is True
        assert report["copied"]["approval"] >= 3 and report["copied"]["chunk"] >= 2
        pg_app = create_app(load_settings(home, db_url=dst))
        pg = TestClient(pg_app, headers={"X-PM-Request": "1"})
        assert pg.post("/api/auth/login", json={"username": OWNER, "password": OWNER_PW}).status_code == 200
        after = pg.get(P(pid, "/overview")).json()
        assert after["budget"] == before["budget"] and after["gates"] == before["gates"]
        assert pg.get(P(pid, "/search"), params={"q": "budget"}).json()                    # tsv derived on copy
        pg.post(P(pid, "/documents"), files=[("files", ("new.md", io.BytesIO(b"# New\nA fresh budget note.")))])
        assert pg.get("/api/audit/verify").json()["ok"] is True                              # sequences moved on
        pg_app.state.db.engine.dispose()
    finally:
        _pg(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
