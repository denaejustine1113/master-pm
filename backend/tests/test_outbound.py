"""The server-wide outbound kill switch: enforced where network I/O happens, instant to turn on, audited to
turn off, persistent across restarts, and lockable from the server's environment."""
from __future__ import annotations

import ast
import json
from pathlib import Path

import httpx
import pytest
from sqlmodel import select

from app import outbound
from app.agents.llm import OpenRouterClient
from app.connectors import http_adapter
from app.connectors.base import ToolSpec, adapter_for, execution_permit
from app.db.tables import AuditEvent
from conftest import pass_g1, signed_in
from test_brain import enable, fake  # noqa: F401  (fixture)
from test_connectors import http_con

APP = Path(__file__).resolve().parents[1] / "app"
P = lambda pid, path="": f"/api/projects/{pid}{path}"  # noqa: E731
NET_LIBS = {"httpx", "anthropic", "mcp", "requests", "urllib.request", "socket", "aiohttp", "http.client"}
NET_MODULES = {"agents/llm.py", "agents/catalog.py", "connectors/http_adapter.py", "connectors/mcp_adapter.py", "connectors/gpu_worker.py"}
# (module, class, method): every method that can open a network connection
NET_METHODS = {("connectors/mcp_adapter.py", "MCPAdapter", "run"), ("connectors/mcp_adapter.py", "MCPAdapter", "discover"),
               ("connectors/http_adapter.py", "HTTPAdapter", "run"), ("connectors/gpu_worker.py", "GPUWorkerAdapter", "run"),
               ("connectors/gpu_worker.py", "GPUWorkerAdapter", "health"),
               ("connectors/gpu_worker.py", "GPUWorkerAdapter", "job_status"), ("agents/llm.py", "ClaudeClient", "json"),
               ("agents/llm.py", "ClaudeClient", "text"), ("agents/llm.py", "OpenRouterClient", "_call"),
               ("agents/catalog.py", "ModelListing", "fetch")}


def block(client, on=True):
    r = client.put("/api/system/outbound", json={"blocked": on})
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ static: where network I/O can happen
def test_only_the_network_modules_import_network_libraries():
    found = set()
    for f in APP.rglob("*.py"):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for n in ast.walk(tree):
            names = [a.name for a in n.names] if isinstance(n, ast.Import) else \
                [n.module or ""] if isinstance(n, ast.ImportFrom) else []
            if any(m == lib or m.startswith(lib + ".") for m in names for lib in NET_LIBS):
                found.add(f.relative_to(APP).as_posix())
    assert found == NET_MODULES


def test_every_network_method_checks_the_kill_switch_before_any_io():
    seen = set()
    for mod in NET_MODULES:
        tree = ast.parse((APP / mod).read_text(encoding="utf-8"))
        for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
            for fn in (m for m in cls.body if isinstance(m, ast.FunctionDef)):
                if (mod, cls.name, fn.name) not in NET_METHODS:
                    continue
                seen.add((mod, cls.name, fn.name))
                head = [st for st in fn.body[:3] if isinstance(st, ast.Expr) and isinstance(st.value, ast.Call)]
                names = [getattr(st.value.func, "id", "") for st in head]
                assert "require_outbound" in names, f"{cls.name}.{fn.name} must call require_outbound first"
    assert seen == NET_METHODS


# ------------------------------------------------------------------ runtime: blocked means nothing is sent
def test_blocked_adapters_and_llm_clients_send_nothing(client, monkeypatch):
    sent = []
    monkeypatch.setattr(http_adapter, "TRANSPORT_FACTORY", lambda: httpx.MockTransport(lambda r: sent.append(r) or httpx.Response(200)))
    block(client)
    tool = ToolSpec(name="t", side_effect="dispatch", http={"method": "POST", "path": "/x"})
    with execution_permit("act_x", "t"):
        with pytest.raises(outbound.OutboundBlocked, match="switched off"):
            adapter_for("http", {"base_url": "https://example.invalid"}).run(tool, {})
        with pytest.raises(outbound.OutboundBlocked):
            adapter_for("mcp", {"transport": "http", "url": "http://127.0.0.1:9/x"}).run(tool, {})
    with pytest.raises(outbound.OutboundBlocked):
        adapter_for("mcp", {"transport": "http", "url": "http://127.0.0.1:9/x"}).discover()
    monkeypatch.setenv("OPENROUTER_API_KEY", "placeholder")
    with pytest.raises(outbound.OutboundBlocked):
        OpenRouterClient("claude-haiku-5-5", transport=httpx.MockTransport(lambda r: sent.append(r))).text("s", "u")
    assert sent == []
    with execution_permit("act_y", "t"):                       # the in-process dry run still works
        assert adapter_for("dryrun", {}).run(ToolSpec(name="t", side_effect="paid"), {})["simulated"] is True


def test_switch_api_guard_brain_discover_and_audit(client, kicked_off, fake, monkeypatch):  # noqa: F811
    pid = kicked_off
    monkeypatch.setattr(http_adapter, "TRANSPORT_FACTORY", lambda: httpx.MockTransport(
        lambda r: httpx.Response(200, json={"ok": True})))
    client.patch(P(pid, "/settings"), json={"budget_ceiling": 50})
    pass_g1(client, pid)
    cid = http_con(client, pid).json()["id"]
    live = client.post(P(pid, "/actions"), json={"connector_id": cid, "tool": "update_item",
                                                 "params": {"item_id": 1}}).json()["action"]["id"]
    client.post(f"/api/approvals/{live}/approve", json={"confirmation": "YES"})
    dry_con = client.get(P(pid, "/connectors")).json()["connectors"][0]["id"]
    dry = client.post(P(pid, "/actions"), json={"connector_id": dry_con, "tool": "simulate_dispatch"}).json()["action"]["id"]
    client.post(f"/api/approvals/{dry}/approve", json={"confirmation": "YES"})
    enable(client, pid)

    st = block(client)                                          # instant: no confirmation field at all
    assert st["blocked"] is True and st["changed_by"] == "owner" and st["locked_by_env"] is False
    r = client.post(f"/api/approvals/{live}/execute")
    assert r.status_code == 409 and "switched off" in r.json()["message"]
    assert client.get(f"/api/approvals/{live}").json()["action"]["status"] == "approved"   # approval not used up
    assert client.post(f"/api/approvals/{dry}/execute").json()["action"]["status"] == "succeeded"
    t = client.post(P(pid, "/turn"), json={"message": "what next?"}).json()
    assert "switched off" in t["brain_error"] and fake["calls"] == []
    mcp = client.post(P(pid, "/connectors"), json={"name": "remote", "kind": "mcp", "purpose": "knowledge",
                                                   "config": {"transport": "http", "url": "http://127.0.0.1:9/x"}}).json()
    r = client.post(P(pid, f"/connectors/{mcp['id']}/discover"))
    assert r.status_code == 409 and "switched off" in r.json()["message"]
    assert next(c for c in client.get(P(pid, "/connectors")).json()["connectors"]
                if c["id"] == mcp["id"])["status"] == mcp["status"]                       # not marked disconnected

    assert block(client, False)["blocked"] is False
    assert client.post(f"/api/approvals/{live}/execute").json()["action"]["status"] == "succeeded"
    with client.app.state.db.session() as s:
        evs = s.exec(select(AuditEvent).where(AuditEvent.event.in_(("outbound.blocked", "outbound.allowed")))
                     .order_by(AuditEvent.seq)).all()
    assert [(e.event, e.data["user"], e.project_id) for e in evs] == [
        ("outbound.blocked", "owner", None), ("outbound.allowed", "owner", None)]
    shown = [e["event"] for e in client.get(P(pid, "/audit")).json() if e["event"].startswith("outbound.")]
    assert shown == ["outbound.allowed", "outbound.blocked"]                 # visible in the project's audit log
    assert client.get("/api/audit/verify").json()["ok"] is True


def test_blocked_survives_restart_and_env_lock_cannot_be_lifted(client, monkeypatch):
    block(client)
    again = signed_in(client.app.state.settings.home)           # a fresh app on the same data
    assert again.get("/api/system/outbound").json()["blocked"] is True
    block(again, False)
    monkeypatch.setenv("PM_ALLOW_OUTBOUND", "false")
    st = again.get("/api/system/outbound").json()
    assert st["blocked"] is True and st["locked_by_env"] is True
    r = again.put("/api/system/outbound", json={"blocked": False})
    assert r.status_code == 409 and "PM_ALLOW_OUTBOUND" in r.json()["message"]


def test_jobs_refuse_to_start_while_blocked(client, kicked_off, fake):  # noqa: F811
    pid = kicked_off
    enable(client, pid)
    job = client.post(P(pid, "/jobs"), json={
        "kind": "bulk_compilation", "title": "t", "critic": False, "llm_cap": 1,
        "instructions": "Rewrite.", "item_source": {"type": "items", "items": [{"key": "a", "text": "x"}]}}).json()
    block(client)
    r = client.post(P(pid, f"/jobs/{job['job']['id']}/start"), json={"confirmation": "YES"})
    assert r.status_code == 409 and "switched off" in r.json()["message"] and fake["calls"] == []
