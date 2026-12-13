"""Connectors milestone: MCP (real stdio server), HTTP adapter, classification, drift, recovery."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app.config import load_settings
from app.connectors import http_adapter
from app.db.tables import Action, BudgetEntry
from app.main import create_app
from conftest import pass_g1

SERVER = str(Path(__file__).parent / "support" / "mcp_server.py")


def P(pid: str, path: str = "") -> str:
    return f"/api/projects/{pid}{path}"


def stdio_body(name="local-tools"):
    return {"name": name, "kind": "mcp", "purpose": "generation",
            "config": {"transport": "stdio", "command": "python", "args": [SERVER],
                       "env_from": {"DRIFT": "TEST_MCP_DRIFT"}, "timeout_s": 60}}


@pytest.fixture()
def mcp_con(client, kicked_off, monkeypatch):
    monkeypatch.setenv("TEST_MCP_DRIFT", "0")
    pid = kicked_off
    r = client.post(P(pid, "/connectors"), json=stdio_body())
    assert r.status_code == 428                                     # runs a local command: needs YES
    r = client.post(P(pid, "/connectors"), json={**stdio_body(), "confirmation": "YES"})
    assert r.status_code == 201, r.text
    con = r.json()
    assert con["status"] == "disconnected"
    d = client.post(P(pid, f"/connectors/{con['id']}/discover"))
    assert d.status_code == 200, d.text
    return pid, d.json()


def test_discovery_lists_tools_unclassified_with_suggestions(client, mcp_con):
    pid, d = mcp_con
    assert set(d["added"]) == {"add", "render", "big", "explode"}
    con = d["connector"]
    assert con["status"] == "connected" and set(con["needs_classification"]) == set(d["added"])
    tools = {t["name"]: t for t in con["manifest"]["tools"]}
    assert tools["add"]["suggested_side_effect"] == "read_only"
    assert tools["render"]["suggested_side_effect"] == "dispatch"
    assert all(t["side_effect"] == "unclassified" for t in tools.values())


def test_unclassified_tool_is_blocked_until_director_classifies(client, mcp_con):
    pid, d = mcp_con
    cid = d["connector"]["id"]
    card = client.post(P(pid, "/actions"), json={"connector_id": cid, "tool": "add", "params": {"a": 1, "b": 2}}).json()
    assert card["action"]["status"] == "blocked" and "classified" in card["blocked_reasons"][0]
    r = client.put(P(pid, f"/connectors/{cid}/tools/add"), json={"side_effect": "read_only"})
    assert r.status_code == 200
    card = client.post(P(pid, "/actions"), json={"connector_id": cid, "tool": "add", "params": {"a": 1, "b": 2},
                                                 "requested_by": "subagent"}).json()
    assert card["action"]["status"] == "auto_approved"
    done = client.post(P(pid, f"/actions/{card['action']['id']}/execute")).json()
    assert done["action"]["status"] == "succeeded" and done["action"]["result"]["data"] == {"result": 3}


def test_paid_mcp_tool_full_flow_records_reported_cost(client, mcp_con):
    pid, d = mcp_con
    cid = d["connector"]["id"]
    client.put(P(pid, f"/connectors/{cid}/tools/render"), json={
        "side_effect": "paid", "cost": {"type": "per_unit", "amount": 0.25, "unit_param": "seconds"},
        "cost_result_path": "cost_usd"})
    client.patch(P(pid, "/settings"), json={"budget_ceiling": 10})
    pass_g1(client, pid)
    card = client.post(P(pid, "/actions"), json={"connector_id": cid, "tool": "render",
                                                 "params": {"prompt": "test", "seconds": 4}}).json()
    assert card["action"]["status"] == "awaiting_approval" and card["cost"]["estimate"] == 1.0
    assert not card["dry_run"]
    client.post(P(pid, f"/actions/{card['action']['id']}/approve"), json={"confirmation": "YES"})
    done = client.post(P(pid, f"/actions/{card['action']['id']}/execute")).json()
    assert done["action"]["status"] == "succeeded" and done["action"]["result"]["data"]["job"] == "done"
    with client.app.state.db.session() as s:
        e = s.exec(select(BudgetEntry).where(BudgetEntry.action_id == card["action"]["id"])).one()
    assert e.kind == "actual" and e.amount == 0.5 and "reported by the tool" in e.note
    assert client.get(P(pid, "/overview")).json()["budget"]["spent"] == 0.5


def test_tool_drift_declassifies_and_blocks_pending_actions(client, mcp_con, monkeypatch):
    pid, d = mcp_con
    cid = d["connector"]["id"]
    client.put(P(pid, f"/connectors/{cid}/tools/render"), json={"side_effect": "dispatch"})
    pass_g1(client, pid)
    a = client.post(P(pid, "/actions"), json={"connector_id": cid, "tool": "render",
                                              "params": {"prompt": "p"}}).json()["action"]
    assert a["status"] == "awaiting_approval"
    monkeypatch.setenv("TEST_MCP_DRIFT", "1")                   # server changes the tool's description
    d2 = client.post(P(pid, f"/connectors/{cid}/discover")).json()
    assert d2["drifted"] == ["render"]
    assert client.get(P(pid, f"/actions/{a['id']}")).json()["action"]["status"] == "blocked"
    again = client.post(P(pid, "/actions"), json={"connector_id": cid, "tool": "render", "params": {"prompt": "p"}})
    assert again.json()["action"]["status"] == "blocked"


def test_reclassifying_invalidates_pending_actions(client, mcp_con):
    pid, d = mcp_con
    cid = d["connector"]["id"]
    client.put(P(pid, f"/connectors/{cid}/tools/render"), json={"side_effect": "dispatch"})
    pass_g1(client, pid)
    a = client.post(P(pid, "/actions"), json={"connector_id": cid, "tool": "render",
                                              "params": {"prompt": "p"}}).json()["action"]
    client.post(P(pid, f"/actions/{a['id']}/approve"), json={"confirmation": "YES"})
    r = client.put(P(pid, f"/connectors/{cid}/tools/render"), json={"side_effect": "read_only"}).json()
    assert r["invalidated_actions"] == [a["id"]]
    assert client.post(P(pid, f"/actions/{a['id']}/execute")).status_code == 409


def test_tool_errors_and_large_results(client, mcp_con):
    pid, d = mcp_con
    cid = d["connector"]["id"]
    for t in ("big", "explode"):
        client.put(P(pid, f"/connectors/{cid}/tools/{t}"), json={"side_effect": "read_only"})
    big = client.post(P(pid, "/actions"), json={"connector_id": cid, "tool": "big"}).json()["action"]
    res = client.post(P(pid, f"/actions/{big['id']}/execute")).json()["action"]
    assert res["status"] == "succeeded" and res["result"]["stored_at"].endswith(f"{big['id']}.json")
    home = client.app.state.settings.home
    assert json.loads((home / res["result"]["stored_at"]).read_text())["text"][0] == "x" * 100_000
    ex = client.post(P(pid, "/actions"), json={"connector_id": cid, "tool": "explode"}).json()["action"]
    res = client.post(P(pid, f"/actions/{ex['id']}/execute")).json()["action"]
    assert res["status"] == "failed" and "MCP tool error" in res["result"]["error"]


def test_discovery_failure_is_reported(client, kicked_off):
    pid = kicked_off
    body = {**stdio_body("broken"), "confirmation": "YES"}
    body["config"] = {**body["config"], "args": ["/nonexistent/server.py"], "env_from": {}, "timeout_s": 10}
    cid = client.post(P(pid, "/connectors"), json=body).json()["id"]
    r = client.post(P(pid, f"/connectors/{cid}/discover"))
    assert r.status_code == 409 and "Could not reach" in r.json()["message"]


# ------------------------------------------------------------------ HTTP adapter
def http_con(client, pid, auth_env=None):
    cfg = {"base_url": "https://api.example.com/v1"}
    if auth_env:
        cfg["headers_from_env"] = {"Authorization": auth_env}
    return client.post(P(pid, "/connectors"), json={"name": "rest", "kind": "http", "purpose": "tracking", "config": cfg,
                                                     "manifest": {"tools": [
        {"name": "get_item", "side_effect": "read_only", "http": {"method": "GET", "path": "/items/{item_id}",
                                                                   "query": ["fields"]}},
        {"name": "update_item", "side_effect": "dispatch", "http": {"method": "PATCH", "path": "/items/{item_id}"}}]}})


def test_http_adapter_paths_query_body_and_env_headers(client, kicked_off, monkeypatch):
    pid = kicked_off
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if req.url.path.endswith("/404"):
            return httpx.Response(404, text="nope")
        return httpx.Response(200, json={"ok": True, "path": req.url.path})

    monkeypatch.setattr(http_adapter, "TRANSPORT_FACTORY", lambda: httpx.MockTransport(handler))
    monkeypatch.setenv("TEST_REST_AUTH", "Bearer test-value")
    cid = http_con(client, pid, "TEST_REST_AUTH").json()["id"]
    a = client.post(P(pid, "/actions"), json={"connector_id": cid, "tool": "get_item",
                                              "params": {"item_id": 7, "fields": "name"}}).json()["action"]
    res = client.post(P(pid, f"/actions/{a['id']}/execute")).json()["action"]
    assert res["status"] == "succeeded" and res["result"]["data"]["path"] == "/v1/items/7"
    assert seen[0].url.params["fields"] == "name" and seen[0].headers["authorization"] == "Bearer test-value"
    a = client.post(P(pid, "/actions"), json={"connector_id": cid, "tool": "get_item",
                                              "params": {"item_id": "404"}}).json()["action"]
    res = client.post(P(pid, f"/actions/{a['id']}/execute")).json()["action"]
    assert res["status"] == "failed" and "HTTP 404" in res["result"]["error"]
    monkeypatch.delenv("TEST_REST_AUTH")
    a = client.post(P(pid, "/actions"), json={"connector_id": cid, "tool": "get_item",
                                              "params": {"item_id": 1}}).json()["action"]
    res = client.post(P(pid, f"/actions/{a['id']}/execute")).json()["action"]
    assert res["status"] == "failed" and "TEST_REST_AUTH" in res["result"]["error"]
    assert "test-value" not in json.dumps(client.get(P(pid, "/audit")).json())


def test_dispatch_needs_yes_and_scope_lock(client, kicked_off, monkeypatch):
    pid = kicked_off
    monkeypatch.setattr(http_adapter, "TRANSPORT_FACTORY",
                        lambda: httpx.MockTransport(lambda r: httpx.Response(200, json=json.loads(r.content))))
    cid = http_con(client, pid).json()["id"]
    body = {"connector_id": cid, "tool": "update_item", "params": {"item_id": 3, "status": "done"}}
    assert client.post(P(pid, "/actions"), json=body).json()["action"]["status"] == "blocked"   # G1 not passed
    pass_g1(client, pid)
    a = client.post(P(pid, "/actions"), json=body).json()["action"]
    assert a["status"] == "awaiting_approval"
    client.post(P(pid, f"/actions/{a['id']}/approve"), json={"confirmation": "YES"})
    res = client.post(P(pid, f"/actions/{a['id']}/execute")).json()["action"]
    assert res["status"] == "succeeded" and res["result"]["data"] == {"status": "done"}


def test_secret_and_transport_validation(client, project):
    bad = [
        {"kind": "http", "config": {"base_url": "https://x", "headers": {"Authorization": "Bearer abc"}}},
        {"kind": "http", "config": {"base_url": "https://x", "headers_from_env": {"Authorization": "Bearer abcdef"}}},
        {"kind": "http", "config": {"base_url": "http://insecure.example.com"}},
        {"kind": "mcp", "config": {"transport": "http", "url": "http://remote.example.com/mcp"}},
        {"kind": "mcp", "config": {"transport": "stdio"}},
        {"kind": "mcp", "config": {"transport": "http", "url": "https://x/mcp", "token": "abc"}},
    ]
    for i, b in enumerate(bad):
        r = client.post(P(project, "/connectors"), json={"name": f"c{i}", "manifest": {"tools": [
            {"name": "t", "side_effect": "read_only", "http": {"method": "GET", "path": "/"}}]}, **b})
        assert r.status_code == 422, (i, r.text)
    ok = client.post(P(project, "/connectors"), json={"name": "remote", "kind": "mcp", "purpose": "generation",
                                                      "config": {"transport": "http", "url": "https://mcp.example.com/mcp",
                                                                 "headers_from_env": {"Authorization": "FAL_AUTH"}}})
    assert ok.status_code == 201 and ok.json()["status"] == "disconnected"


# ------------------------------------------------------------------ crash safety
def test_interrupted_execution_is_failed_not_retried(tmp_path, client, kicked_off):
    pid = kicked_off
    with client.app.state.db.session() as s:
        dry = client.get(P(pid, "/connectors")).json()["connectors"][0]["id"]
        s.add(Action(project_id=pid, connector_id=dry, connector_name="dry-run", tool="simulate_paid_job",
                     side_effect="paid", status="executing", estimated_cost=1.0))
        s.commit()
    home = client.app.state.settings.home
    c2 = TestClient(create_app(load_settings(home)))
    acts = c2.get(P(pid, "/actions")).json()
    stuck = [a for a in acts if a["tool"] == "simulate_paid_job"]
    assert stuck[0]["status"] == "failed" and "Not retried automatically" in stuck[0]["result"]["error"]
    assert any(e["event"] == "action.interrupted" for e in c2.get(P(pid, "/audit")).json())
