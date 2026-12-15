"""The optional remote GPU worker, end to end over real HTTP on 127.0.0.1:

Co-PM api  --(bearer token)-->  gpu_worker/copm_worker.py  -->  a stand-in for ComfyUI

* Jobs pass the same guard as every tool: G1, the director's YES bound to the parameters, the kill switch.
* Offline, asleep, paused or busy is a state, never an error page; the approval stays unspent and the rest of
  the platform carries on.
* The worker only talks to the right token from allowed addresses.
"""
from __future__ import annotations

import socket
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlmodel import select

from app.connectors import gpu_worker as gw_adapter
from app.db.tables import Approval, AuditEvent
from app.domain import gpu_worker
from conftest import pass_g1

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "gpu_worker"))
import copm_worker  # noqa: E402

TOKEN = "t" * 40
WORKFLOW = {"3": {"class_type": "KSampler", "inputs": {"seed": 1}}, "9": {"class_type": "SaveImage", "inputs": {}}}
P = lambda pid, path="": f"/api/projects/{pid}{path}"  # noqa: E731


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Served:
    """Run an ASGI app on a real port in a background thread."""

    def __init__(self, app):
        self.port = free_port()
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="error"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        deadline = time.time() + 10
        while not self.server.started:
            assert time.time() < deadline, "server did not start"
            time.sleep(0.02)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def stop(self):
        self.server.should_exit = True
        self.thread.join(5)


def fake_comfyui():
    app, st = FastAPI(), {"prompts": [], "running": [], "pending": [], "done": {}}

    @app.get("/queue")
    def queue():
        return {"queue_running": [[0, p] for p in st["running"]], "queue_pending": [[1, p] for p in st["pending"]]}

    @app.post("/prompt")
    def prompt(body: dict):
        pid = f"p{len(st['prompts']) + 1}"
        st["prompts"].append(body)
        st["done"][pid] = {"status": {"status_str": "success", "completed": True},
                           "outputs": {"9": {"images": [{"filename": f"{pid}_00001_.png", "subfolder": "", "type": "output"}]}}}
        return {"prompt_id": pid, "number": len(st["prompts"])}

    @app.get("/history/{pid}")
    def history(pid: str):
        return {pid: st["done"][pid]} if pid in st["done"] else {}
    return app, st


@pytest.fixture()
def stack(tmp_path, monkeypatch):
    comfy_app, comfy = fake_comfyui()
    comfy_srv = Served(comfy_app)
    cfg = copm_worker.Config(token=TOKEN, comfyui_url=comfy_srv.url, pause_file=tmp_path / "PAUSED",
                             state_file=tmp_path / "jobs.json")
    worker = Served(copm_worker.create_app(cfg))
    monkeypatch.setenv("PM_GPU_WORKER_TOKEN", TOKEN)
    gpu_worker.clear_cache()
    yield {"worker": worker, "comfy": comfy, "cfg": cfg}
    worker.stop()
    comfy_srv.stop()
    gpu_worker.clear_cache()


def register(client, pid, url, **cfg):
    r = client.post(P(pid, "/connectors"), json={"name": "gpu-box", "kind": "gpu_worker", "purpose": "generation",
                                                 "config": {"url": url, **cfg}})
    assert r.status_code == 201, r.text
    return r.json()


def propose_and_approve(client, pid, cid):
    a = client.post(P(pid, "/actions"), json={"connector_id": cid, "tool": "submit_workflow",
                                              "params": {"workflow": WORKFLOW}}).json()["action"]
    assert a["status"] == "pending_approval", a                     # a GPU job always needs the YES
    assert client.post(P(pid, f"/actions/{a['id']}/approve"), json={"confirmation": "YES"}).status_code == 200
    return a["id"]


# ------------------------------------------------------------------ happy path
def test_gpu_job_needs_g1_and_yes_then_runs_and_reports_status(client, kicked_off, stack):
    pid = kicked_off
    con = register(client, pid, stack["worker"].url)
    assert con["manifest"]["tools"][0]["name"] == "submit_workflow"
    assert con["manifest"]["tools"][0]["side_effect"] == "dispatch"
    h = client.get(P(pid, f"/connectors/{con['id']}/health")).json()
    assert h["state"] == "online" and h["available"] is True
    blocked = client.post(P(pid, "/actions"), json={"connector_id": con["id"], "tool": "submit_workflow",
                                                    "params": {"workflow": WORKFLOW}}).json()["action"]
    assert blocked["status"] == "blocked"                           # gate G1 not passed yet
    pass_g1(client, pid)
    aid = propose_and_approve(client, pid, con["id"])
    res = client.post(P(pid, f"/actions/{aid}/execute")).json()["action"]
    assert res["status"] == "succeeded", res
    job_id = res["result"]["data"]["job_id"]
    assert stack["comfy"]["prompts"][0]["prompt"] == WORKFLOW
    assert stack["comfy"]["prompts"][0]["client_id"] == f"copm-{aid}"
    st = client.get(P(pid, f"/connectors/{con['id']}/jobs/{job_id}")).json()
    assert st["state"] == "succeeded" and st["outputs"][0]["filename"].endswith(".png")
    assert client.get(P(pid, f"/connectors/{con['id']}/jobs/../../etc")).status_code == 404
    assert client.get(P(pid, f"/connectors/{con['id']}/jobs/gj_0123456789abcdef")).status_code == 409   # unknown
    assert client.post(P(pid, f"/actions/{aid}/execute")).status_code == 409                  # single use


def test_cli_check_reports_the_worker(stack, capsys, tmp_path, monkeypatch):
    from app import cli
    monkeypatch.setenv("PM_HOME", str(tmp_path / "cli"))
    monkeypatch.delenv("PM_DB_URL", raising=False)
    monkeypatch.delenv("POSTGRES_HOST", raising=False)
    assert cli.main(["gpu-worker-check", "--url", stack["worker"].url]) == 0
    assert "gpu worker: online" in capsys.readouterr().out
    assert cli.main(["gpu-worker-check", "--url", f"http://127.0.0.1:{free_port()}"]) == 1
    assert "gpu worker: offline" in capsys.readouterr().out


# ------------------------------------------------------------------ offline, asleep, paused, busy
def test_offline_worker_is_a_state_and_the_platform_keeps_working(client, kicked_off, monkeypatch):
    pid = kicked_off
    monkeypatch.setenv("PM_GPU_WORKER_TOKEN", TOKEN)
    gpu_worker.clear_cache()
    con = register(client, pid, f"http://127.0.0.1:{free_port()}")       # nothing listens there
    t = time.monotonic()
    h = client.get(P(pid, f"/connectors/{con['id']}/health")).json()
    assert h["state"] == "offline" and h["available"] is False and time.monotonic() - t < 5
    assert client.get(P(pid, f"/connectors/{con['id']}/health")).json()["cached"] is True
    pass_g1(client, pid)
    aid = propose_and_approve(client, pid, con["id"])                     # proposing and approving still work
    r = client.post(P(pid, f"/actions/{aid}/execute"))
    assert r.status_code == 409 and "offline" in r.json()["message"] and "still valid" in r.json()["message"]
    act = client.get(P(pid, f"/actions/{aid}")).json()["action"]
    assert act["status"] == "approved"                                    # approval not spent
    with client.app.state.db.session() as s:
        assert s.exec(select(Approval).where(Approval.target_id == aid)).one().consumed is False
    # everything else is untouched: listing, the dry-run connector, plans, audit
    assert client.get(P(pid, "/connectors")).status_code == 200
    dry = client.get(P(pid, "/connectors")).json()["connectors"][0]["id"]
    ro = client.post(P(pid, "/actions"), json={"connector_id": dry, "tool": "simulate_lookup", "params": {}})
    assert ro.status_code == 201
    assert client.get(P(pid, "/plan")).status_code == 200
    assert client.get("/api/audit/verify").json()["ok"] is True


def test_paused_then_resumed_uses_the_same_approval(client, kicked_off, stack):
    pid = kicked_off
    con = register(client, pid, stack["worker"].url)
    pass_g1(client, pid)
    aid = propose_and_approve(client, pid, con["id"])
    stack["cfg"].pause_file.write_text("gaming tonight")
    h = client.get(P(pid, f"/connectors/{con['id']}/health"), params={"fresh": True}).json()
    assert h["state"] == "paused" and "paused" in h["detail"]
    r = client.post(P(pid, f"/actions/{aid}/execute"))
    assert r.status_code == 409 and "paused" in r.json()["message"]
    assert stack["comfy"]["prompts"] == []
    stack["cfg"].pause_file.unlink()
    res = client.post(P(pid, f"/actions/{aid}/execute")).json()["action"]
    assert res["status"] == "succeeded" and len(stack["comfy"]["prompts"]) == 1


def test_busy_worker_still_accepts_and_full_queue_refuses(client, kicked_off, stack):
    pid = kicked_off
    con = register(client, pid, stack["worker"].url)
    stack["comfy"]["running"].append("other")
    assert client.get(P(pid, f"/connectors/{con['id']}/health"), params={"fresh": True}).json()["state"] == "busy"
    stack["comfy"]["pending"].extend(["a", "b", "c", "d"])
    h = client.get(P(pid, f"/connectors/{con['id']}/health"), params={"fresh": True}).json()
    assert h["state"] == "paused" and "queue full" in h["detail"]


@pytest.mark.parametrize("failure", [httpx.ConnectError, httpx.ConnectTimeout])   # refused, or a sleeping peer
def test_worker_vanishing_between_check_and_send_hands_the_approval_back(client, kicked_off, monkeypatch, failure):
    pid = kicked_off
    monkeypatch.setenv("PM_GPU_WORKER_TOKEN", TOKEN)

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/v1/health":
            return httpx.Response(200, json={"worker": "copm-gpu-worker", "accepting": True, "busy": False})
        raise failure("no connection", request=req)
    monkeypatch.setattr(gw_adapter, "TRANSPORT_FACTORY", lambda: httpx.MockTransport(handler))
    con = register(client, pid, "http://100.101.102.103:8765")
    pass_g1(client, pid)
    aid = propose_and_approve(client, pid, con["id"])
    r = client.post(P(pid, f"/actions/{aid}/execute"))
    assert r.status_code == 409 and "still valid" in r.json()["message"]
    assert client.get(P(pid, f"/actions/{aid}")).json()["action"]["status"] == "approved"
    with client.app.state.db.session() as s:
        assert s.exec(select(AuditEvent).where(AuditEvent.event == "action.deferred")).first() is not None


@pytest.mark.parametrize("failure", [httpx.ConnectError, httpx.ConnectTimeout])
def test_comfyui_closing_between_check_and_submit_is_a_503_and_the_approval_is_kept(client, kicked_off, tmp_path,
                                                                                      monkeypatch, failure):
    """The worker is up, its health check saw ComfyUI, then ComfyUI went away before /prompt."""
    def comfy(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/queue":
            return httpx.Response(200, json={"queue_running": [], "queue_pending": []})
        raise failure("ComfyUI closed", request=req)
    cfg = copm_worker.Config(token=TOKEN, pause_file=tmp_path / "PAUSED", state_file=tmp_path / "jobs.json")
    worker = Served(copm_worker.create_app(cfg, transport=httpx.MockTransport(comfy)))
    try:
        direct = httpx.post(f"{worker.url}/v1/jobs", json={"workflow": WORKFLOW, "client_ref": "act_x"},
                            headers={"Authorization": f"Bearer {TOKEN}"})
        assert direct.status_code == 503 and "ComfyUI stopped answering" in direct.json()["message"]
        assert not (tmp_path / "jobs.json").exists()                       # nothing recorded as queued
        pid = kicked_off
        monkeypatch.setenv("PM_GPU_WORKER_TOKEN", TOKEN)
        gpu_worker.clear_cache()
        con = register(client, pid, worker.url)
        pass_g1(client, pid)
        aid = propose_and_approve(client, pid, con["id"])
        r = client.post(P(pid, f"/actions/{aid}/execute"))
        assert r.status_code == 409 and "still valid" in r.json()["message"], r.text
        assert client.get(P(pid, f"/actions/{aid}")).json()["action"]["status"] == "approved"
        with client.app.state.db.session() as s:
            assert s.exec(select(Approval).where(Approval.target_id == aid)).one().consumed is False
    finally:
        worker.stop()
        gpu_worker.clear_cache()


# ------------------------------------------------------------------ kill switch and credentials
def test_kill_switch_stops_jobs_and_health_checks_without_contacting_the_worker(client, kicked_off, monkeypatch):
    pid = kicked_off
    monkeypatch.setenv("PM_GPU_WORKER_TOKEN", TOKEN)
    sent = []
    monkeypatch.setattr(gw_adapter, "TRANSPORT_FACTORY",
                        lambda: httpx.MockTransport(lambda r: sent.append(r) or httpx.Response(500)))
    con = register(client, pid, "http://100.101.102.103:8765")
    pass_g1(client, pid)
    aid = propose_and_approve(client, pid, con["id"])
    assert client.put("/api/system/outbound", json={"blocked": True}).status_code == 200
    h = client.get(P(pid, f"/connectors/{con['id']}/health")).json()
    assert h["state"] == "outbound_blocked"
    r = client.post(P(pid, f"/actions/{aid}/execute"))
    assert r.status_code == 409 and "switched off" in r.json()["message"]
    assert client.get(P(pid, f"/connectors/{con['id']}/jobs/gj_0123456789abcdef")).status_code == 409
    assert sent == []
    client.put("/api/system/outbound", json={"blocked": False})


def test_wrong_token_or_missing_token_are_reported(client, kicked_off, stack, monkeypatch):
    pid = kicked_off
    con = register(client, pid, stack["worker"].url, auth_env="OTHER_WORKER_TOKEN")
    h = client.get(P(pid, f"/connectors/{con['id']}/health")).json()
    assert h["state"] == "misconfigured" and "OTHER_WORKER_TOKEN" in h["detail"]
    monkeypatch.setenv("OTHER_WORKER_TOKEN", "")                 # Compose passes an unset .env value as ""
    h = client.get(P(pid, f"/connectors/{con['id']}/health"), params={"fresh": True}).json()
    assert h["state"] == "misconfigured"
    monkeypatch.setenv("OTHER_WORKER_TOKEN", "x" * 40)
    h = client.get(P(pid, f"/connectors/{con['id']}/health"), params={"fresh": True}).json()
    assert h["state"] == "unauthorized"
    assert TOKEN not in str(client.get(P(pid, "/audit")).json())


def test_worker_refuses_bad_tokens_and_other_addresses(tmp_path):
    cfg = copm_worker.Config(token=TOKEN, comfyui_url="http://127.0.0.1:9", pause_file=tmp_path / "P",
                             state_file=tmp_path / "j.json", allow_from=["100.64.0.0/10"])
    outsider = TestClient(copm_worker.create_app(cfg), client=("192.168.1.50", 1))
    assert outsider.get("/v1/health", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 403
    pm = TestClient(copm_worker.create_app(cfg), client=("100.101.102.103", 1))
    assert pm.get("/v1/health").status_code == 401
    assert pm.get("/v1/health", headers={"Authorization": "Bearer wrong"}).status_code == 401
    h = pm.get("/v1/health", headers={"Authorization": f"Bearer {TOKEN}"}).json()
    assert h["accepting"] is False and h["reason"] == "ComfyUI is not running"
    r = pm.post("/v1/jobs", json={"workflow": WORKFLOW}, headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 503
    bad = pm.post("/v1/jobs", json={"workflow": {"1": "rm -rf /"}}, headers={"Authorization": f"Bearer {TOKEN}"})
    assert bad.status_code == 422
    with pytest.raises(SystemExit):
        copm_worker.create_app(cfg.model_copy(update={"token": "short"}))


def test_worker_never_queues_the_same_action_twice(stack):
    c = httpx.Client(base_url=stack["worker"].url, headers={"Authorization": f"Bearer {TOKEN}"})
    a = c.post("/v1/jobs", json={"workflow": WORKFLOW, "client_ref": "act_1"}).json()
    b = c.post("/v1/jobs", json={"workflow": WORKFLOW, "client_ref": "act_1"}).json()
    assert a["job_id"] == b["job_id"] and b["duplicate"] is True and len(stack["comfy"]["prompts"]) == 1


# ------------------------------------------------------------------ registration rules
def test_registration_and_classification_rules(client, project):
    def reg(cfg, name="g", manifest=None):
        body = {"name": name, "kind": "gpu_worker", "purpose": "generation", "config": cfg}
        if manifest:
            body["manifest"] = manifest
        return client.post(P(project, "/connectors"), json=body)
    assert reg({"url": "http://192.168.1.20:8765"}).status_code == 422          # plain http off the tailnet
    assert reg({"url": "http://gpubox:8765"}).status_code == 422                # short names: use the IP or *.ts.net
    assert reg({"url": "http://100.101.102.103:8765", "auth_env": "Bearer abc"}).status_code == 422
    assert reg({"url": "http://100.101.102.103:8765", "token": "abc"}).status_code == 422
    assert reg({"url": "http://100.1.2.3:8765"}, manifest={"tools": [
        {"name": "run_shell", "side_effect": "dispatch"}]}).status_code == 422
    assert reg({"url": "http://gpubox.tail1234.ts.net:8765"}, name="g1").status_code == 201
    ok = reg({"url": "http://100.101.102.103:8765"}, name="g2")
    assert ok.status_code == 201
    r = client.put(P(project, f"/connectors/{ok.json()['id']}/tools/submit_workflow"), json={"side_effect": "read_only"})
    assert r.status_code == 422 and "always need" in r.json()["message"]
    auto = client.post(P(project, "/connectors"), json={"name": "g3", "kind": "gpu_worker", "approval_policy": "auto",
                                                        "config": {"url": "http://100.101.102.103:8765"}})
    assert auto.status_code == 422
    other = client.get(P(project, "/connectors")).json()["connectors"][0]["id"]       # the dry-run connector
    assert client.get(P(project, f"/connectors/{other}/health")).status_code == 422
