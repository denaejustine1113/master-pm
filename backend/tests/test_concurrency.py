"""Parallel requests against one project: each guarantee holds on SQLite (global lock) and on Postgres
(row locks, no global lock). Run on Postgres with PM_TEST_PG_URL set (see conftest)."""
from __future__ import annotations

import threading
import time

from fastapi.testclient import TestClient
from sqlmodel import select

from app.connectors.base import DryRunAdapter
from app.db.tables import Approval, AuditEvent, BudgetEntry
from conftest import pass_g1

P = lambda pid, path="": f"/api/projects/{pid}{path}"  # noqa: E731


def _twin(client: TestClient) -> TestClient:
    c = TestClient(client.app, headers={"X-PM-Request": "1"})
    c.cookies = client.cookies                                 # same signed-in owner, second "tab"
    return c


def _race(calls) -> list[int]:
    """Start every call at the same moment; return their HTTP status codes, sorted."""
    gate, out = threading.Barrier(len(calls)), []

    def go(fn):
        gate.wait()
        out.append(fn().status_code)
    threads = [threading.Thread(target=go, args=(fn,)) for fn in calls]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    return sorted(out)


def _setup(client, kicked_off, units=10, budget=50):
    pid = kicked_off
    client.patch(P(pid, "/settings"), json={"budget_ceiling": budget})
    pass_g1(client, pid)
    con = client.get(P(pid, "/connectors")).json()["connectors"][0]["id"]
    return pid, con


def _propose(client, pid, con, units):
    return client.post(P(pid, "/actions"), json={"connector_id": con, "tool": "simulate_paid_job",
                                                 "params": {"units": units}}).json()["action"]["id"]


def test_double_clicked_execute_runs_exactly_once(client, kicked_off, monkeypatch):
    pid, con = _setup(client, kicked_off)
    aid = _propose(client, pid, con, 10)
    client.post(P(pid, f"/actions/{aid}/approve"), json={"confirmation": "YES"})
    original = DryRunAdapter.run

    def slow(self, tool, params):                              # a provider call that takes a while
        time.sleep(0.5)
        return original(self, tool, params)
    monkeypatch.setattr(DryRunAdapter, "run", slow)
    other = _twin(client)
    codes = _race([lambda: client.post(P(pid, f"/actions/{aid}/execute")),
                   lambda: other.post(f"/api/approvals/{aid}/execute")])
    assert codes == [200, 409]
    with client.app.state.db.session() as s:
        assert len(s.exec(select(BudgetEntry).where(BudgetEntry.action_id == aid)).all()) == 1
        executed = [e for e in s.exec(select(AuditEvent).where(AuditEvent.event == "action.executed")).all()
                    if e.data.get("action_id") == aid]
        assert len(executed) == 1
    assert client.get(P(pid, f"/actions/{aid}")).json()["action"]["status"] == "succeeded"
    assert client.get("/api/audit/verify").json()["ok"] is True


def test_double_approve_records_one_approval(client, kicked_off):
    pid, con = _setup(client, kicked_off)
    aid = _propose(client, pid, con, 10)
    other = _twin(client)
    codes = _race([lambda: client.post(P(pid, f"/actions/{aid}/approve"), json={"confirmation": "YES"}),
                   lambda: other.post(f"/api/approvals/{aid}/approve", json={"confirmation": "YES"})])
    assert codes == [200, 409]
    with client.app.state.db.session() as s:
        assert len(s.exec(select(Approval).where(Approval.target_id == aid)).all()) == 1


def test_two_approvals_cannot_both_spend_the_last_of_the_budget(client, kicked_off):
    pid, con = _setup(client, kicked_off, budget=10)
    a1, a2 = _propose(client, pid, con, 60), _propose(client, pid, con, 60)     # 6.00 each, 10.00 ceiling
    other = _twin(client)
    codes = _race([lambda: client.post(P(pid, f"/actions/{a1}/approve"), json={"confirmation": "YES"}),
                   lambda: other.post(P(pid, f"/actions/{a2}/approve"), json={"confirmation": "YES"})])
    assert codes == [200, 409]
    statuses = sorted(client.get(P(pid, f"/actions/{x}")).json()["action"]["status"] for x in (a1, a2))
    assert statuses == ["approved", "blocked"]
    assert client.get(P(pid, "/overview")).json()["budget"]["committed"] == 6.0


def test_many_parallel_writers_keep_the_audit_chain_linear(client, kicked_off):
    pid = kicked_off
    clients = [_twin(client) for _ in range(6)]
    codes = _race([lambda c=c, i=i: c.post("/api/projects", json={"name": f"Parallel {i}"})
                   for i, c in enumerate(clients)])
    assert codes == [201] * 6
    v = client.get("/api/audit/verify").json()
    assert v["ok"] is True, v
