"""End-to-end tests of the Milestone 1 spine: ingestion -> kickoff -> plan -> gates -> approvals."""
from __future__ import annotations

from sqlmodel import select

from app.db.tables import Approval, AuditEvent
from conftest import pass_g1, upload, wav_bytes


def P(pid: str, path: str = "") -> str:
    return f"/api/projects/{pid}{path}"


# ------------------------------------------------------------------ projects
def test_project_initialises_state_gates_connector_and_audit(client, project):
    gates = client.get(P(project, "/gates")).json()
    assert [g["key"] for g in gates] == ["G1", "G2", "G3", "G4"]
    assert [g["status"] for g in gates] == ["NOT_READY", "BLOCKED", "BLOCKED", "BLOCKED"]
    assert {d["name"] for d in client.get(P(project, "/state")).json()} == {"brief", "spec"}
    conns = client.get(P(project, "/connectors")).json()["connectors"]
    assert conns[0]["name"] == "dry-run" and conns[0]["kind"] == "dryrun"
    assert client.post("/api/projects", json={"name": "Spring Launch"}).status_code == 409
    assert client.get("/api/audit/verify").json()["ok"] is True


def test_settings_validation(client, project):
    assert client.patch(P(project, "/settings"), json={"budget_ceiling": 100}).json()["settings"]["budget_ceiling"] == 100
    assert client.patch(P(project, "/settings"), json={"retry_cap": 0}).status_code == 422


# ------------------------------------------------------------------ ingestion
def test_upload_classify_index_search_and_dedupe(client, project):
    r = upload(client, project, {"brief.md": b"Creative brief: concept, audience, tone and story.",
                                 "master.wav": wav_bytes()})
    assert r.status_code == 201
    docs = {d["filename"]: d for d in r.json()["added"]}
    assert docs["brief.md"]["role"] == "Creative Brief" and docs["brief.md"]["status"] == "indexed"
    assert docs["master.wav"]["role"] == "Asset" and docs["master.wav"]["meta"]["wav"]["sample_rate"] == 48000
    hits = client.get(P(project, "/search"), params={"q": "audience tone"}).json()
    assert hits and hits[0]["filename"] == "brief.md" and "[" in hits[0]["snippet"]
    again = upload(client, project, {"copy.md": b"Creative brief: concept, audience, tone and story."}).json()
    assert again["added"] == [] and len(again["duplicates"]) == 1
    doc_id = docs["brief.md"]["id"]
    assert client.patch(P(project, f"/documents/{doc_id}"), json={"role": "Research Report"}).json()["role"] == "Research Report"


# ------------------------------------------------------------------ kickoff
def test_kickoff_finds_contradictions_and_missing_inputs_and_keeps_resolutions(client, kicked_off):
    pid = kicked_off
    f = client.get(P(pid, "/findings")).json()
    kinds = {x["kind"] for x in f}
    assert {"goal", "constraint", "contradiction", "missing_input"} <= kinds
    budget = next(x for x in f if x["kind"] == "contradiction" and x["detail"]["topic"] == "Budget amount")
    assert set(sum(budget["detail"]["values"].values(), [])) == {"5000", "8000"}
    assert any(x["text"].startswith("Success criteria") for x in f if x["kind"] == "missing_input")
    assert client.patch(P(pid, f"/findings/{budget['id']}"), json={"status": "resolved"}).status_code == 422
    client.patch(P(pid, f"/findings/{budget['id']}"), json={"status": "resolved", "resolution": "$5000 wins"})
    client.post(P(pid, "/kickoff"))
    again = [x for x in client.get(P(pid, "/findings")).json() if x["kind"] == "contradiction"
             and x["detail"].get("topic") == "Budget amount"]
    assert len(again) == 1 and again[0]["status"] == "resolved"


# ------------------------------------------------------------------ plan
def test_plan_draft_coauthor_lock_and_amend(client, kicked_off):
    pid = kicked_off
    view = client.post(P(pid, "/plan/draft")).json()
    keys = [x["key"] for x in view["steps"]]
    assert keys[:1] == ["M1"] and "G1" in keys and keys.index("G1") < keys.index("G2") < keys.index("G4")
    assert any(x["title"].startswith("Provide:") for x in view["steps"])
    assert any(x["title"].startswith("Resolve:") for x in view["steps"])
    assert client.post(P(pid, "/plan/steps/G1/cut"), json={}).status_code == 409
    assert client.post(P(pid, "/plan/steps/M1.1/cut"), json={}).status_code == 409          # mandatory
    assert client.post(P(pid, "/plan/steps/M1.4/cut"), json={}).json()["status"] == "cut"
    bad = client.patch(P(pid, "/plan/steps/M4.2"), json={"changes": {"effort": "ultracode_single_task"}})
    assert bad.status_code == 422                                                            # paid step
    ok = client.patch(P(pid, "/plan/steps/M3.1"), json={"changes": {"owner": "me", "priority": "high"}})
    assert ok.json()["owner"] == "me"
    new = client.post(P(pid, "/plan/steps"), json={"parent_key": "M3", "title": "Legal review"}).json()
    assert new["key"] == "M3.X1"
    rev = list(reversed(keys + ["M3.X1"]))
    assert client.post(P(pid, "/plan/reorder"), json={"keys": rev}).status_code == 422
    assert client.post(P(pid, "/plan/lock"), json={"confirmation": "yes"}).status_code == 428
    locked = client.post(P(pid, "/plan/lock"), json={"confirmation": "YES"}).json()
    assert locked["plan"]["status"] == "locked"
    assert client.patch(P(pid, "/plan/steps/M3.1"), json={"changes": {"notes": "x"}}).status_code == 409
    amended = client.patch(P(pid, "/plan/steps/M3.1"), json={"changes": {"notes": "x"}, "reason": "scope note"})
    assert amended.status_code == 200
    plan = client.get(P(pid, "/plan")).json()["plan"]
    assert plan["version"] == 2 and plan["amendments"][0]["reason"] == "scope note"
    assert client.post(P(pid, "/plan/draft")).status_code == 409


# ------------------------------------------------------------------ gates + state locks
def test_gate_order_yes_locks_and_reopen(client, kicked_off):
    pid = kicked_off
    g1 = client.get(P(pid, "/gates")).json()[0]
    assert g1["status"] == "NOT_READY" and any(r["status"] == "fail" for r in g1["rule_results"])
    assert client.post(P(pid, "/gates/G2/approve"), json={"confirmation": "YES"}).status_code == 409
    pass_g1(client, pid)
    gates = client.get(P(pid, "/gates")).json()
    assert gates[0]["status"] == "PASSED" and gates[1]["status"] == "NOT_READY"
    brief = next(d for d in client.get(P(pid, "/state")).json() if d["name"] == "brief")
    assert brief["locked_by"] == "G1"
    r = client.put(P(pid, "/state/brief"), json={"base_version": brief["version"], "data": brief["data"]})
    assert r.status_code == 409
    assert client.post(P(pid, "/gates/G1/reopen"), json={"reason": ""}).status_code == 422
    assert client.post(P(pid, "/gates/G1/reopen"), json={"reason": "audience changed"}).json()["reset"] == ["G1"]
    assert client.put(P(pid, "/state/brief"), json={"base_version": brief["version"],
                                                     "data": brief["data"]}).status_code == 200


def test_state_versioning_and_schema(client, project):
    spec = next(d for d in client.get(P(project, "/state")).json() if d["name"] == "spec")
    assert spec["valid"] is False
    bad = client.put(P(project, "/state/spec"), json={"base_version": spec["version"], "data": {"summary": 5}})
    assert bad.status_code == 422
    good = client.put(P(project, "/state/spec"), json={
        "base_version": spec["version"], "data": {"summary": "s", "requirements": ["r"], "deliverables": ["d"]}})
    assert good.json()["valid"] is True and good.json()["version"] == 2
    stale = client.put(P(project, "/state/spec"), json={"base_version": 1, "data": good.json()["data"]})
    assert stale.status_code == 409
    assert [h["version"] for h in client.get(P(project, "/state/spec/history")).json()] == [2, 1]


# ------------------------------------------------------------------ approvals (credit circuit breaker)
def _dry_run(client, pid):
    return client.get(P(pid, "/connectors")).json()["connectors"][0]["id"]


def test_paid_action_blocked_until_budget_and_scope_lock(client, kicked_off):
    pid = kicked_off
    con = _dry_run(client, pid)
    card = client.post(P(pid, "/actions"), json={"connector_id": con, "tool": "simulate_paid_job",
                                                 "params": {"units": 10}}).json()
    assert card["action"]["status"] == "blocked"
    reasons = " ".join(card["blocked_reasons"])
    assert "budget ceiling" in reasons.lower() and "Gate 1" in reasons


def test_paid_action_full_yes_flow_single_use(client, kicked_off, tmp_path):
    pid = kicked_off
    client.patch(P(pid, "/settings"), json={"budget_ceiling": 50})
    pass_g1(client, pid)
    con = _dry_run(client, pid)
    card = client.post(P(pid, "/actions"), json={"connector_id": con, "tool": "simulate_paid_job",
                                                 "params": {"units": 20}}).json()
    a = card["action"]
    assert a["status"] == "awaiting_approval" and card["cost"]["estimate"] == 2.0 and card["needs_confirmation"]
    assert card["cost"]["budget_remaining_after"] == 48.0
    inbox = client.get(P(pid, "/approvals/inbox")).json()
    assert [c["action"]["id"] for c in inbox["cards"]] == [a["id"]]
    assert client.post(P(pid, f"/actions/{a['id']}/execute")).status_code == 409           # not approved
    assert client.post(P(pid, f"/actions/{a['id']}/approve"), json={"confirmation": "ok"}).status_code == 428
    ok = client.post(P(pid, f"/actions/{a['id']}/approve"), json={"confirmation": "YES"}).json()
    assert ok["action"]["status"] == "approved" and ok["approval"]["digest"] == a["digest"]
    done = client.post(P(pid, f"/actions/{a['id']}/execute")).json()
    assert done["action"]["status"] == "succeeded" and done["action"]["result"]["simulated"] is True
    assert client.post(P(pid, f"/actions/{a['id']}/execute")).status_code == 409           # single use
    ov = client.get(P(pid, "/overview")).json()
    assert ov["actions"]["succeeded"] == 1
    rev = client.post(P(pid, f"/actions/{a['id']}/revise"), json={"params": {"units": 5}})
    assert rev.status_code == 409                                                           # executed: propose new


def test_approval_expires(client, kicked_off):
    pid = kicked_off
    client.patch(P(pid, "/settings"), json={"budget_ceiling": 50})
    pass_g1(client, pid)
    a = client.post(P(pid, "/actions"), json={"connector_id": _dry_run(client, pid), "tool": "simulate_paid_job",
                                              "params": {"units": 1}}).json()["action"]
    client.post(P(pid, f"/actions/{a['id']}/approve"), json={"confirmation": "YES"})
    from datetime import datetime, timezone
    with client.app.state.db.session() as s:
        ap = s.exec(select(Approval).where(Approval.target_id == a["id"])).one()
        ap.expires_at = datetime(2000, 1, 1, tzinfo=timezone.utc)
        s.add(ap)
        s.commit()
    assert client.post(P(pid, f"/actions/{a['id']}/execute")).status_code == 409
    assert client.get(P(pid, f"/actions/{a['id']}")).json()["action"]["status"] == "expired"


def test_unattended_unknown_tool_and_read_only(client, kicked_off):
    pid = kicked_off
    client.patch(P(pid, "/settings"), json={"budget_ceiling": 50})
    pass_g1(client, pid)
    con = _dry_run(client, pid)
    sub = client.post(P(pid, "/actions"), json={"connector_id": con, "tool": "simulate_paid_job",
                                                "params": {"units": 1}, "requested_by": "subagent"}).json()
    assert sub["action"]["status"] == "blocked" and "subagent" in sub["blocked_reasons"][0]
    unk = client.post(P(pid, "/actions"), json={"connector_id": con, "tool": "rm_rf"}).json()
    assert unk["action"]["status"] == "blocked" and unk["action"]["side_effect"] == "destructive"
    ro = client.post(P(pid, "/actions"), json={"connector_id": con, "tool": "echo", "params": {"x": 1},
                                               "requested_by": "subagent"}).json()
    assert ro["action"]["status"] == "auto_approved" and not ro["needs_confirmation"]
    assert client.post(P(pid, f"/actions/{ro['action']['id']}/execute")).json()["action"]["status"] == "succeeded"
    disp = client.post(P(pid, "/actions"), json={"connector_id": con, "tool": "simulate_delete"}).json()
    assert disp["action"]["status"] == "awaiting_approval"                                 # destructive needs YES


def test_retry_cap_and_final_tier_rule(client, kicked_off):
    pid = kicked_off
    client.patch(P(pid, "/settings"), json={"budget_ceiling": 50, "retry_cap": 1})
    pass_g1(client, pid)
    con = _dry_run(client, pid)
    body = {"connector_id": con, "tool": "simulate_paid_job", "params": {"units": 1}, "asset_key": "A1"}
    a = client.post(P(pid, "/actions"), json=body).json()["action"]
    client.post(P(pid, f"/actions/{a['id']}/approve"), json={"confirmation": "YES"})
    client.post(P(pid, f"/actions/{a['id']}/execute"))
    second = client.post(P(pid, "/actions"), json=body).json()
    assert second["action"]["status"] == "blocked" and "Retry cap" in second["blocked_reasons"][0]
    final = client.post(P(pid, "/actions"), json={**body, "asset_key": "A2",
                                                  "params": {"units": 1, "tier": "final"}}).json()
    assert final["action"]["status"] == "blocked" and any("Gate 3" in r for r in final["blocked_reasons"])


def test_card_end_state_fields(client, kicked_off):
    """Cards name what superseded them, who rejected them and why, and the retry count against the cap."""
    pid = kicked_off
    client.patch(P(pid, "/settings"), json={"budget_ceiling": 50})
    pass_g1(client, pid)
    con = _dry_run(client, pid)
    body = {"connector_id": con, "tool": "simulate_paid_job", "params": {"units": 2}, "asset_key": "A1"}
    old = client.post(P(pid, "/actions"), json=body).json()
    assert old["superseded_by"] is None and old["retry"] == {"attempts": 0, "cap": 3}
    new = client.post(P(pid, f"/actions/{old['action']['id']}/revise"), json={"params": {"units": 1}}).json()
    assert new["action"]["revised_from"] == old["action"]["id"]
    assert client.get(P(pid, f"/actions/{old['action']['id']}")).json()["superseded_by"] == new["action"]["id"]
    rej = client.post(P(pid, f"/actions/{new['action']['id']}/reject"), json={"reason": "wrong palette"}).json()
    assert rej["rejection"]["reason"] == "wrong palette" and rej["rejection"]["by"] == "director"
    a = client.post(P(pid, "/actions"), json=body).json()["action"]
    client.post(P(pid, f"/actions/{a['id']}/approve"), json={"confirmation": "YES"})
    done = client.post(P(pid, f"/actions/{a['id']}/execute")).json()
    assert done["retry"] == {"attempts": 1, "cap": 3}
    brain = client.get(P(pid, "/brain")).json()
    assert brain["model"] and any(m["default"] for m in brain["models"])


def test_budget_ceiling_is_enforced_including_commitments(client, kicked_off):
    pid = kicked_off
    client.patch(P(pid, "/settings"), json={"budget_ceiling": 3})
    pass_g1(client, pid)
    con = _dry_run(client, pid)
    a = client.post(P(pid, "/actions"), json={"connector_id": con, "tool": "simulate_paid_job",
                                              "params": {"units": 20}}).json()["action"]      # 2.00
    client.post(P(pid, f"/actions/{a['id']}/approve"), json={"confirmation": "YES"})
    b = client.post(P(pid, "/actions"), json={"connector_id": con, "tool": "simulate_paid_job",
                                              "params": {"units": 20}}).json()                # 2.00 > 1.00 left
    assert b["action"]["status"] == "blocked" and any("remaining budget" in r for r in b["blocked_reasons"])
    assert client.post(P(pid, f"/actions/{a['id']}/execute")).json()["action"]["status"] == "succeeded"


# ------------------------------------------------------------------ assets
def test_asset_lifecycle_requires_full_size_review(client, project):
    assert client.post(P(project, "/assets"), json={"key": "P1", "tags": ["pilot"]}).json()["status"] == "planned"
    for to in ("in_progress", "review"):
        assert client.post(P(project, "/assets/P1/transition"), json={"to": to}).status_code == 200
    assert client.post(P(project, "/assets/P1/transition"), json={"to": "planned"}).status_code == 409
    r = client.post(P(project, "/assets/P1/transition"), json={"to": "approved"})
    assert r.status_code == 409 and "full-size" in r.json()["detail"]["problems"][0]
    client.patch(P(project, "/assets/P1"), json={"changes": {"attributes": {"review": {"full_size": True,
                                                                                       "verdict": "pass"}}}})
    assert client.post(P(project, "/assets/P1/transition"), json={"to": "approved"}).json()["status"] == "approved"
    assert len(client.get(P(project, "/assets/P1")).json()["events"]) == 4


# ------------------------------------------------------------------ turns, packs, effort, connectors, audit
def test_turn_is_four_part_and_tracks_progress(client, project):
    t = client.post(P(project, "/turn"), json={"message": "where are we?"}).json()
    assert set(t) >= {"state", "action", "checks", "next_decision"}
    assert t["next_decision"]["question"].startswith("Upload")
    upload(client, project, {"brief.md": b"The goal is a launch film. Budget is $100."})
    client.post(P(project, "/kickoff"))
    client.post(P(project, "/plan/draft"))
    t = client.post(P(project, "/turn"), json={}).json()
    assert "lock" in t["next_decision"]["question"].lower() and "No budget ceiling" in t["checks"]["cost"]


def test_custom_pack_is_data_not_code(client, project):
    pack = {"id": "demo-domain", "name": "Demo domain", "version": "1",
            "deprecated": [{"name": "OLD_API", "patterns": [r"\bold api\b"], "note": "shut down", "replacement": "NEW_API"}],
            "modes": [{"id": "B", "label": "Data available", "when": {"op": "gte", "path": "documents.exts.wav", "value": 1}},
                      {"id": "A", "label": "No data yet", "when": {"op": "true"}}]}
    assert client.post("/api/packs", json=pack).status_code == 201
    assert client.post("/api/packs", json={"id": "generic", "name": "x"}).status_code == 422
    client.put(P(project, "/packs"), json={"packs": ["demo-domain", "generic"]})
    upload(client, project, {"notes.md": b"We currently call the old api for renders. It must be replaced."})
    k = client.post(P(project, "/kickoff")).json()
    assert k["counts"]["deprecated"] == 1 and k["mode"]["id"] == "A"
    dep = client.get(P(project, "/findings"), params={"kind": "deprecated"}).json()[0]
    assert dep["detail"]["replacement"] == "NEW_API"


def test_effort_policy(client):
    adv = lambda **kw: client.post("/api/effort/advise", json=kw).json()  # noqa: E731
    assert adv(kind="routine", session_wide=True)["allowed"] is False
    assert adv(kind="gate_review")["mode"] == "standard_high"
    assert adv(kind="paid_action")["mode"] == "standard_high"
    assert adv(kind="decision")["mode"] == "ultrathink"
    assert adv(kind="doc_reconciliation", doc_count=4)["mode"] == "standard_high"
    big = adv(kind="bulk_compilation", item_count=80, slice_label="section 1")
    assert big["mode"] == "ultracode_single_task" and big["slice_test_first"] and big["requires_confirmation"]
    assert big["keyword"].startswith("ultracode:") and "section 1" in big["keyword"]


def test_connector_registration_rules(client, project):
    tools = {"tools": [{"name": "render", "side_effect": "paid", "cost": {"type": "fixed", "amount": 1},
                        "http": {"method": "POST", "path": "/render"}}]}
    assert client.post(P(project, "/connectors"), json={"name": "x", "manifest": tools,
                                                       "config": {"api_key": "k"}}).status_code == 422
    assert client.post(P(project, "/connectors"), json={"name": "x", "manifest": tools,
                                                       "approval_policy": "auto"}).status_code == 422
    for n in ("gen-a", "gen-b"):
        assert client.post(P(project, "/connectors"), json={"name": n, "kind": "http", "purpose": "generation",
                                                           "config": {"base_url": "https://api.example.com"},
                                                           "manifest": tools}).status_code == 201
    assert client.get(P(project, "/connectors")).json()["overlap_warnings"]
    con = client.get(P(project, "/connectors")).json()["connectors"][1]
    act = client.post(P(project, "/actions"), json={"connector_id": con["id"], "tool": "render"}).json()
    assert act["action"]["status"] == "blocked"                       # no budget, no G1


def test_audit_chain_detects_tampering(client, project):
    assert client.get("/api/audit/verify").json()["ok"]
    with client.app.state.db.session() as s:
        ev = s.exec(select(AuditEvent).order_by(AuditEvent.seq)).first()
        ev.data = {"tampered": True}
        s.add(ev)
        s.commit()
    v = client.get("/api/audit/verify").json()
    assert v["ok"] is False and "modified" in v["problem"]
    assert client.get(P(project, "/audit")).json()[0]["event"]


def test_derived_step_status_and_latest_turn(client, kicked_off):
    pid = kicked_off
    view = client.post(P(pid, "/plan/draft")).json()
    st = {x["key"]: x["status"] for x in view["steps"]}
    assert st["M1.1"] == "done" and st["M1.2"] == "done" and st["M2.1"] == "done"     # completes_on
    assert st["M2.3"] == "todo" and st["G1"] == "todo"
    assert view["milestones"][0]["state"] in ("current", "done")
    pass_g1(client, pid)
    view = client.get(P(pid, "/plan")).json()
    st = {x["key"]: x["status"] for x in view["steps"]}
    assert st["M2.3"] == "done" and st["G1"] == "done" and st["M2.2"] == "done"      # lock + gate horizon
    ms = {m["key"]: m["state"] for m in view["milestones"]}
    assert ms["M1"] == "done" and ms["M2"] == "done" and ms["M3"] == "current" and ms["M4"] == "upcoming"
    ov = client.get(P(pid, "/overview")).json()
    assert ov["plan"]["steps"].get("done", 0) >= 8 and ov["plan"]["milestones"][2]["state"] == "current"
    for i in range(3):
        client.post(P(pid, "/turn"), json={"message": f"m{i}"})
    assert client.get(P(pid, "/overview")).json()["last_turn"]["next_decision"]
    turns = client.get(P(pid, "/turns")).json()
    assert [t["user_message"] for t in turns[:3]] == ["m2", "m1", "m0"]


def test_turn_before_plan_follows_upload_kickoff_settle_draft(client, project):
    from conftest import BRIEF, SPEC
    t = client.post(P(project, "/turn"), json={}).json()
    assert t["action"]["title"] == "Upload the project documents"
    upload(client, project, {"brief.md": BRIEF.encode(), "spec.md": SPEC.encode()})
    t = client.post(P(project, "/turn"), json={}).json()
    assert t["action"]["title"] == "Run the kickoff" and "2 uploaded documents" in t["next_decision"]["question"]
    client.post(P(project, "/kickoff"))
    t = client.post(P(project, "/turn"), json={}).json()                      # the budget figures disagree
    assert t["action"]["title"] == "Settle the kickoff findings" and t["next_decision"]["kind"] == "input"
    for f in client.get(P(project, "/findings"), params={"status": "open"}).json():
        if f["kind"] in ("contradiction", "missing_input"):
            client.patch(P(project, f"/findings/{f['id']}"), json={"status": "resolved", "resolution": "decided"})
    t = client.post(P(project, "/turn"), json={}).json()
    assert t["action"]["title"] == "Draft the Master Execution Plan"
    assert t["next_decision"]["question"] == "Draft the Master Execution Plan now?"
