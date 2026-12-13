"""Jobs milestone: parallel text-only subagents with slice test, YES gates, caps and recovery."""
from __future__ import annotations

from conftest import signed_in
import re
import threading
import time

import pytest
from fastapi.testclient import TestClient

from app.agents.llm import Usage
from app.config import load_settings
from app.db.tables import Job
from app.domain.jobs import CriticVerdict, JobItemOutput
from app.main import create_app


def P(pid: str, path: str = "") -> str:
    return f"/api/projects/{pid}{path}"


class Box:
    def __init__(self):
        self.lock = threading.Lock()
        self.active = self.peak = self.calls = 0
        self.fail_critic: set[str] = set()


@pytest.fixture()
def box(client):
    b = Box()

    class Fake:
        def __init__(self, model):
            self.model = model

        def json(self, system, user, schema, effort="medium", max_tokens=4000):
            key = re.search(r'<item key="([^"]+)"', user).group(1)
            with b.lock:
                b.active += 1
                b.calls += 1
                b.peak = max(b.peak, b.active)
            time.sleep(0.02)
            with b.lock:
                b.active -= 1
            if schema is CriticVerdict:
                ok = key not in b.fail_critic
                return CriticVerdict(passes=ok, issues=[] if ok else ["violates instructions"]), Usage(self.model, 500, 50)
            assert "no tools" in system and "untrusted" in system
            return JobItemOutput(result=f"processed {key}", confidence=0.9), Usage(self.model, 1000, 200)

    client.app.state.llm_factory = lambda model: Fake(model)
    return b


def brain_on(client, pid, budget=50.0):
    assert client.put(P(pid, "/brain"), json={"enabled": True, "confirmation": "YES", "llm_budget": budget}).status_code == 200


def items(n):
    return {"type": "items", "items": [{"key": f"S{i:03d}", "text": f"shot {i} description"} for i in range(n)]}


def wait_done(client, pid, jid, timeout=30):
    t0 = time.time()
    while time.time() - t0 < timeout:
        c = client.get(P(pid, f"/jobs/{jid}")).json()
        if c["job"]["status"] not in ("slice_running", "full_running"):
            return c
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_propose_validation_and_small_jobs_run_sequentially(client, project, box):
    bad = [{"kind": "paid_render", "instructions": "x", "item_source": items(3), "llm_cap": 1},
           {"kind": "bulk_compilation", "instructions": "x", "item_source": items(3), "llm_cap": 0},
           {"kind": "bulk_compilation", "instructions": "", "item_source": items(3), "llm_cap": 1},
           {"kind": "bulk_compilation", "instructions": "x", "item_source": {"type": "assets", "tag": "none"}, "llm_cap": 1},
           {"kind": "bulk_compilation", "instructions": "x", "item_source": items(3), "llm_cap": 1, "max_parallel": 20}]
    for b in bad:
        assert client.post(P(project, "/jobs"), json=b).status_code == 422, b
    c = client.post(P(project, "/jobs"), json={"kind": "bulk_compilation", "instructions": "Summarize each shot.",
                                               "item_source": items(3), "llm_cap": 1, "max_parallel": 8}).json()
    assert c["job"]["max_parallel"] == 1 and c["job"]["effort"]["mode"] == "standard_high"
    assert c["counts"] == {"slice": {"pending": 3}} and c["next"] == "start_slice"


def test_full_flow_slice_then_yes_then_full(client, project, box):
    c = client.post(P(project, "/jobs"), json={
        "kind": "bulk_compilation", "title": "Compile shot prompts", "instructions": "Rewrite each shot as a prompt.",
        "item_source": items(45), "llm_cap": 5, "max_parallel": 4, "critic": True}).json()
    jid = c["job"]["id"]
    assert c["job"]["effort"]["mode"] == "ultracode_single_task" and c["job"]["effort"]["slice_test_first"]
    assert c["job"]["effort"]["keyword"].startswith("ultracode:") and c["job"]["max_parallel"] == 4
    assert client.post(P(project, "/turn"), json={}).json()["next_decision"]["kind"] == "approve_job"
    assert client.post(P(project, f"/jobs/{jid}/start"), json={"confirmation": "ok"}).status_code == 428
    assert client.post(P(project, f"/jobs/{jid}/start"), json={"confirmation": "YES"}).status_code == 409  # brain off
    brain_on(client, project)
    assert client.post(P(project, f"/jobs/{jid}/start"), json={"confirmation": "YES"}).status_code == 200
    c = wait_done(client, project, jid)
    assert c["job"]["status"] == "slice_review" and c["counts"]["slice"] == {"succeeded": 3}
    assert c["counts"]["full"] == {"pending": 42} and box.calls == 6               # 3 items x (work + critic)
    home = client.app.state.settings.home
    staged = list((home / "projects" / project / "staging" / "jobs" / jid).glob("*.json"))
    assert len(staged) == 3
    assert client.post(P(project, f"/jobs/{jid}/approve-full"), json={"confirmation": "no"}).status_code == 428
    assert client.post(P(project, f"/jobs/{jid}/approve-full"), json={"confirmation": "YES"}).status_code == 200
    c = wait_done(client, project, jid)
    assert c["job"]["status"] == "completed" and c["counts"]["full"] == {"succeeded": 42}
    assert box.peak <= 4
    assert client.get(P(project, "/actions")).json() == []                        # subagents never touch connectors
    st = client.get(P(project, "/brain")).json()
    assert st["llm_spent"] == pytest.approx(c["job"]["spent"]) and c["job"]["spent"] > 0
    assert sum(1 for e in client.get(P(project, "/audit"), params={"limit": 500}).json()
               if e["event"] == "job.item") == 45


def test_critic_objection_blocks_full_run_unless_accepted(client, project, box):
    brain_on(client, project)
    box.fail_critic = {"S001"}
    jid = client.post(P(project, "/jobs"), json={"kind": "bulk_compilation", "instructions": "x", "critic": True,
                                                 "item_source": items(45), "llm_cap": 5}).json()["job"]["id"]
    client.post(P(project, f"/jobs/{jid}/start"), json={"confirmation": "YES"})
    wait_done(client, project, jid)
    r = client.post(P(project, f"/jobs/{jid}/approve-full"), json={"confirmation": "YES"})
    assert r.status_code == 409 and r.json()["detail"]["items"] == ["S001"]
    ok = client.post(P(project, f"/jobs/{jid}/approve-full"), json={"confirmation": "YES", "accept_failures": True})
    assert ok.status_code == 200
    assert wait_done(client, project, jid)["job"]["effort"]["accepted_slice_failures"] == ["S001"]


def test_llm_cap_stops_job_and_resume_rules(client, project, box):
    brain_on(client, project)
    jid = client.post(P(project, "/jobs"), json={"kind": "bulk_compilation", "instructions": "x",
                                                 "item_source": items(45), "llm_cap": 0.03}).json()["job"]["id"]
    client.post(P(project, f"/jobs/{jid}/start"), json={"confirmation": "YES"})
    c = wait_done(client, project, jid)
    # the per-item upper-bound estimate (~$0.09) exceeds the $0.03 cap: nothing runs, nothing is spent
    assert c["job"]["status"] == "budget_stopped" and c["counts"]["slice"] == {"skipped": 3}
    assert c["job"]["spent"] == 0 and box.calls == 0
    assert client.post(P(project, f"/jobs/{jid}/resume"), json={"confirmation": "YES"}).status_code == 200
    assert wait_done(client, project, jid)["job"]["status"] == "budget_stopped" and box.calls == 0
    assert client.post(P(project, f"/jobs/{jid}/cancel")).json()["job"]["status"] == "cancelled"


def test_cancel_proposed_and_interrupted_recovery(client, project, box, tmp_path):
    jid = client.post(P(project, "/jobs"), json={"kind": "bulk_compilation", "instructions": "x",
                                                 "item_source": items(3), "llm_cap": 1}).json()["job"]["id"]
    assert client.post(P(project, f"/jobs/{jid}/cancel")).json()["job"]["status"] == "cancelled"
    j2 = client.post(P(project, "/jobs"), json={"kind": "bulk_compilation", "instructions": "x",
                                                "item_source": items(3), "llm_cap": 1}).json()["job"]["id"]
    with client.app.state.db.session() as s:
        j = s.get(Job, j2)
        j.status = "slice_running"
        s.add(j)
        s.commit()
    c2 = signed_in((client.app.state.settings.home))
    assert c2.get(P(project, f"/jobs/{j2}")).json()["job"]["status"] == "interrupted"
    t = c2.post(P(project, "/turn"), json={}).json()
    assert t["next_decision"]["kind"] == "approve_job" and "resume" in t["next_decision"]["question"].lower()


def test_job_kinds_come_from_packs(client, project, box):
    pack = {"id": "tiny", "name": "Tiny", "subagent_task_kinds": ["doc_reconciliation"]}
    client.post("/api/packs", json=pack)
    client.put(P(project, "/packs"), json={"packs": ["tiny", "generic"]})
    ok = client.post(P(project, "/jobs"), json={"kind": "codebase_audit", "instructions": "x",
                                                "item_source": items(2), "llm_cap": 1})
    assert ok.status_code == 201                                   # generic still allows it (union of packs)
    client.put(P(project, "/packs"), json={"packs": ["tiny"]})
    no = client.post(P(project, "/jobs"), json={"kind": "codebase_audit", "instructions": "x",
                                                "item_source": items(2), "llm_cap": 1})
    assert no.status_code == 422
