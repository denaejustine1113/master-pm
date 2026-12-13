"""Single-owner authentication, CSRF, attribution of every approval, and the global approval API."""
from __future__ import annotations

import io
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app.cli import main as cli
from app.config import load_settings
from app.db.tables import Approval, AuditEvent, AuthSession, User, utcnow
from app.domain import auth
from app.domain.errors import Conflict, Invalid
from app.main import create_app
from conftest import OWNER, OWNER_PW, app_settings, pass_g1, signed_in

P = lambda pid, path="": f"/api/projects/{pid}{path}"  # noqa: E731


def anon(home) -> TestClient:
    return TestClient(create_app(app_settings(home)), headers={"X-PM-Request": "1"})


# ------------------------------------------------------------------ sign-in is required everywhere
def test_every_route_needs_the_owner_session_except_public_ones(client):
    home = client.app.state.settings.home
    a = anon(home)
    assert a.get("/api/health").status_code == 200
    assert a.get("/api/auth/status").json() == {"owner_exists": True}
    for method, path in (("GET", "/api/projects"), ("POST", "/api/projects"), ("GET", "/api/approvals"),
                         ("GET", "/api/auth/me"), ("GET", "/api/audit/verify"), ("GET", "/openapi.json")):
        r = a.request(method, path, json={"name": "x"} if method == "POST" else None)
        assert r.status_code == 401, (method, path)
        assert r.json()["message"] == "Sign in to continue."
    me = client.get("/api/auth/me").json()
    assert me["username"] == OWNER and me["role"] == "director"


def test_mutations_need_the_csrf_header_and_an_allowed_origin(client):
    bare = TestClient(client.app)
    bare.cookies = client.cookies
    r = bare.post("/api/projects", json={"name": "No header"})
    assert r.status_code == 403 and "X-PM-Request" in r.json()["message"]
    r = client.post("/api/projects", json={"name": "Evil"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403 and "evil.example" in r.json()["message"]
    ok = client.post("/api/projects", json={"name": "Fine"}, headers={"Origin": "http://localhost:5173"})
    assert ok.status_code == 201


def test_login_failures_are_generic_audited_and_throttled(client):
    a = anon(client.app.state.settings.home)
    for _ in range(5):
        r = a.post("/api/auth/login", json={"username": OWNER, "password": "wrong password!!"})
        assert r.status_code == 401 and r.json()["message"] == "Wrong username or password."
    assert a.post("/api/auth/login", json={"username": "nobody", "password": "x" * 12}).status_code == 429
    r = a.post("/api/auth/login", json={"username": OWNER, "password": OWNER_PW})
    assert r.status_code == 429 and "Too many failed sign-ins" in r.json()["message"]   # even the right one
    with client.app.state.db.session() as s:
        fails = s.exec(select(AuditEvent).where(AuditEvent.event == "auth.login_failed")).all()
    assert len(fails) == 5 and all(e.data["username"] == OWNER for e in fails)
    assert not any("wrong password" in str(e.data) for e in fails)          # passwords never reach the log


def test_cookie_is_httponly_strict_and_only_a_hash_is_stored(tmp_path):
    a = signed_in(tmp_path / "h")
    a2 = TestClient(a.app, headers={"X-PM-Request": "1"})
    r = a2.post("/api/auth/login", json={"username": OWNER, "password": OWNER_PW})
    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Secure" not in cookie   # plain http in dev
    token = r.cookies[auth.COOKIE]
    with a.app.state.db.session() as s:
        stored = [x.token_hash for x in s.exec(select(AuthSession)).all()]
    assert token not in stored and len(stored) == 2


def test_exactly_one_owner_and_a_password_policy(client):
    with client.app.state.db.write() as s:
        with pytest.raises(Conflict):
            auth.create_owner(s, "second", "another long password", "Second")
        with pytest.raises(Invalid):
            auth.reset_password(s, OWNER, "short")
        assert len(s.exec(select(User)).all()) == 1


def test_logout_idle_timeout_and_password_reset_end_sessions(client, tmp_path):
    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/projects").status_code == 401
    c = signed_in(client.app.state.settings.home)
    with c.app.state.db.write() as s:                                  # 13 hours idle > 12-hour limit
        for x in s.exec(select(AuthSession)).all():
            x.last_seen_at = utcnow() - timedelta(hours=13)
            s.add(x)
        s.commit()
    assert c.get("/api/projects").status_code == 401
    c = signed_in(client.app.state.settings.home)
    with c.app.state.db.write() as s:
        auth.reset_password(s, OWNER, "a brand new long passphrase")
    assert c.get("/api/projects").status_code == 401


def test_a_non_owner_account_could_only_read(client):
    """No second account is created today; if one ever is, the middleware keeps it read-only."""
    with client.app.state.db.write() as s:
        s.add(User(username="ops", password_hash=auth.hash_password("server-ops-only-pw"), role="viewer"))
        s.commit()
    v = TestClient(client.app, headers={"X-PM-Request": "1"})
    assert v.post("/api/auth/login", json={"username": "ops", "password": "server-ops-only-pw"}).status_code == 200
    assert v.get("/api/projects").status_code == 200
    r = v.post("/api/projects", json={"name": "nope"})
    assert r.status_code == 403 and "read-only" in r.json()["message"]


# ------------------------------------------------------------------ who approved, and when
def test_every_approval_records_the_signed_in_owner(client, kicked_off):
    pid = kicked_off
    client.patch(P(pid, "/settings"), json={"budget_ceiling": 50})
    pass_g1(client, pid)                                               # plan lock + G1 pass
    con = client.get(P(pid, "/connectors")).json()["connectors"][0]["id"]
    a = client.post(P(pid, "/actions"), json={"connector_id": con, "tool": "simulate_paid_job",
                                              "params": {"units": 2}}).json()["action"]
    assert a["status"] == "pending_approval"
    card = client.post(f"/api/approvals/{a['id']}/approve", json={"confirmation": "YES"}).json()
    assert card["approval"]["decided_by"] == OWNER and card["approval"]["decided_at"]
    with client.app.state.db.session() as s:
        rows = s.exec(select(Approval)).all()
        assert {r.target_type for r in rows} == {"plan", "gate", "action"}
        owner_id = auth.owner(s).id
        assert all(r.decided_by == OWNER and r.decided_by_user_id == owner_id and r.client_ip for r in rows)
        ev = s.exec(select(AuditEvent).where(AuditEvent.event == "action.approved")).one()
        assert ev.actor == "director" and ev.data["user"] == OWNER
    g1 = next(g for g in client.get(P(pid, "/gates")).json() if g["key"] == "G1")
    assert g1["approved_by"] == OWNER
    assert client.get("/api/audit/verify").json()["ok"] is True               # chain intact with user fields


def test_global_approval_api_keeps_every_rule(client, kicked_off):
    pid = kicked_off
    client.patch(P(pid, "/settings"), json={"budget_ceiling": 50})
    pass_g1(client, pid)
    con = client.get(P(pid, "/connectors")).json()["connectors"][0]["id"]
    aid = client.post(P(pid, "/actions"), json={"connector_id": con, "tool": "simulate_paid_job",
                                                "params": {"units": 3}}).json()["action"]["id"]
    pending = client.get("/api/approvals").json()
    assert [c["action"]["id"] for c in pending] == [aid] and pending[0]["cost"]["estimate"] == 0.3
    assert client.post(f"/api/approvals/{aid}/execute").status_code == 409          # not approved yet
    assert client.post(f"/api/approvals/{aid}/approve", json={"confirmation": "yes"}).status_code == 428
    assert client.post(f"/api/approvals/{aid}/approve", json={"confirmation": "YES"}).json()["action"]["status"] == "approved"
    assert client.post(f"/api/approvals/{aid}/approve", json={"confirmation": "YES"}).status_code == 409  # single use
    assert client.post(f"/api/approvals/{aid}/execute").json()["action"]["status"] == "succeeded"
    assert client.post(f"/api/approvals/{aid}/execute").status_code == 409          # runs once
    assert client.get("/api/approvals/act_missing").status_code == 404
    assert anon(client.app.state.settings.home).post(f"/api/approvals/{aid}/approve",
                                                     json={"confirmation": "YES"}).status_code == 401


# ------------------------------------------------------------------ CLI
def test_cli_creates_exactly_one_owner(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PM_HOME", str(tmp_path / "cli"))
    monkeypatch.setattr("sys.stdin", io.StringIO("a long enough password\n"))
    assert cli(["create-owner", "--username", "Boss", "--password-stdin"]) == 0
    monkeypatch.setattr("sys.stdin", io.StringIO("another long password\n"))
    assert cli(["create-owner", "--username", "other", "--password-stdin"]) == 2
    assert "already exists" in capsys.readouterr().err
    assert cli(["status"]) == 0 and "owner: boss" in capsys.readouterr().out


def test_migration_0004_renames_waiting_actions_both_ways(tmp_path):
    import sqlite3

    from alembic import command
    from alembic.config import Config

    from app.db.session import BACKEND_DIR, Database
    url = f"sqlite:///{tmp_path / 'm.db'}"
    db = Database(url)
    db.migrate()
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "app" / "db" / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)

    def run(fn, rev):
        with db.engine.begin() as conn:
            cfg.attributes["connection"] = conn
            fn(cfg, rev)

    run(command.downgrade, "0003")
    raw = sqlite3.connect(tmp_path / "m.db")
    raw.execute("INSERT INTO project (id, name, description, status, packs, settings, created_at, updated_at) "
                "VALUES ('p', 'P', '', 'active', '[]', '{}', '2026-01-01', '2026-01-01')")
    raw.execute("INSERT INTO action (id, project_id, connector_id, connector_name, tool, params, digest, side_effect, "
                "estimated_cost, cost_basis, requested_by, note, status, blocked_reasons, rule_results, result, "
                "created_at, updated_at) VALUES ('a', 'p', 'c', 'c', 't', '{}', '', 'paid', 0, '', 'pm_agent', '', "
                "'awaiting_approval', '[]', '[]', '{}', '2026-01-01', '2026-01-01')")
    raw.commit()
    run(command.upgrade, "head")
    assert raw.execute("SELECT status FROM action").fetchone() == ("pending_approval",)
    run(command.downgrade, "0003")
    assert raw.execute("SELECT status FROM action").fetchone() == ("awaiting_approval",)


def test_an_owner_named_like_the_role_is_still_recorded(tmp_path, monkeypatch):
    import conftest
    monkeypatch.setattr(conftest, "OWNER", "director")
    c = conftest.signed_in(tmp_path / "d")
    pid = c.post("/api/projects", json={"name": "Named"}).json()["id"]
    c.patch(P(pid, "/settings"), json={"budget_ceiling": 5})
    ev = [e for e in c.get(P(pid, "/audit")).json() if e["event"] == "project.settings_changed"][0]
    assert ev["actor"] == "director" and ev["data"]["user"] == "director"
