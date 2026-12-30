"""Run a realistic generic demo through the real API and save every screen's payload as design fixtures.

Domain-neutral on purpose: a product-launch video project. Nothing here is hardcoded in the platform.
"""
import io
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient  # noqa: E402

from app.config import load_settings  # noqa: E402
from app.main import create_app  # noqa: E402

OUT = Path(__file__).resolve().parents[2] / "docs" / "design" / "fixtures"
DOCS = {
    "creative_brief.md": "# Creative Brief - Aurora Launch\nThe goal is a 45-second launch film for the Aurora headphones. "
                         "Audience: commuters aged 20-35. The budget is $2500 for generation work. "
                         "We must never publish without a human review. Always keep the brand palette.",
    "technical_spec.md": "# Technical Specification\nArchitecture: storyboard, generation and assembly modules with a JSON "
                         "schema contract between them. The total budget is $3200 including assembly. Cap automatic "
                         "retries at 3 attempts per shot. Deliver 1080p H.264. The deadline is 2027-04-15.",
    "tool_stack.md": "# Tool Stack\nGeneration via fal.ai behind an MCP connector; tracking in Linear; assembly in "
                     "Shotstack. Pricing: pay-as-you-go credits, subscription tiers compared on G2 and Trustpilot.",
}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    saved = {}

    def save(name, data):
        (OUT / f"{name}.json").write_text(json.dumps(data, indent=2, default=str))
        saved[name] = True

    with tempfile.TemporaryDirectory() as d:
        app = create_app(load_settings(d))
        from app.agents import catalog
        catalog.connected = lambda: True                      # the screens as they look once a key is set
        from app.domain import auth
        with app.state.db.write() as s:                       # the single owner, signed in like the browser
            auth.create_owner(s, "owner", "fixture-only password", "Owner")
        c = TestClient(app, headers={"X-PM-Request": "1"})
        save("auth_status", {"owner_exists": True})
        save("auth_me", c.post("/api/auth/login", json={"username": "owner", "password": "fixture-only password"}).json())
        P = lambda p="": f"/api/projects/aurora-launch{p}"  # noqa: E731
        save("projects_create", c.post("/api/projects", json={"name": "Aurora Launch",
                                                              "description": "45-second product launch film"}).json())
        save("turn_00_start", c.post(P("/turn"), json={"message": "Let's start"}).json())
        save("documents_upload", c.post(P("/documents"), files=[("files", (n, io.BytesIO(t.encode())))
                                                                 for n, t in DOCS.items()]).json())
        save("documents_list", c.get(P("/documents")).json())
        save("search", c.get(P("/search"), params={"q": "budget retries"}).json())
        save("kickoff", c.post(P("/kickoff")).json())
        save("findings", c.get(P("/findings")).json())
        save("plan_draft", c.post(P("/plan/draft")).json())
        save("turn_01_plan_draft", c.post(P("/turn"), json={"message": "show me the plan"}).json())
        save("gates_initial", c.get(P("/gates")).json())
        for f in c.get(P("/findings"), params={"status": "open"}).json():
            if f["kind"] in ("contradiction", "missing_input"):
                c.patch(P(f"/findings/{f['id']}"), json={"status": "resolved", "resolution": "Director: brief value wins"})
        save("findings_resolved", c.get(P("/findings")).json())
        c.patch(P("/settings"), json={"budget_ceiling": 2500})
        st = {x["name"]: x for x in c.get(P("/state")).json()}
        c.put(P("/state/brief"), json={"base_version": st["brief"]["version"], "reason": "kickoff", "data": {
            "objective": "45-second launch film for Aurora headphones", "audience": "commuters 20-35",
            "success_criteria": ["brand team sign-off", "under budget"], "constraints": ["brand palette"],
            "deadline": "2027-04-15"}})
        save("state_list", c.get(P("/state")).json())
        c.post(P("/plan/lock"), json={"confirmation": "YES"})
        save("plan_locked", c.get(P("/plan")).json())
        c.put(P("/gates/G1/checklist/scope_reviewed"), json={"checked": True})
        save("gates_g1_ready", c.get(P("/gates")).json())
        save("gate_g1_approved", c.post(P("/gates/G1/approve"), json={"confirmation": "YES", "note": "scope agreed"}).json())
        save("state_list_after_g1", c.get(P("/state")).json())
        save("plan_after_g1", c.get(P("/plan")).json())
        con = c.post(P("/connectors"), json={
            "name": "Video API (HTTP)", "kind": "http", "purpose": "generation",
            "config": {"base_url": "https://api.example.com/v1", "headers_from_env": {"Authorization": "VIDEO_API_AUTH"}},
            "manifest": {"tools": [
                {"name": "generate_video", "side_effect": "paid", "description": "Text/image to video",
                 "cost": {"type": "per_unit", "amount": 0.24, "unit_param": "seconds"},
                 "http": {"method": "POST", "path": "/videos"}},
                {"name": "get_job", "side_effect": "read_only", "http": {"method": "GET", "path": "/jobs/{job_id}"}}]}}).json()
        c.post(P("/connectors"), json={"name": "Tracker (remote MCP)", "kind": "mcp", "purpose": "tracking",
                                       "config": {"transport": "http", "url": "https://mcp.example.com/tracker",
                                                  "headers_from_env": {"Authorization": "TRACKER_AUTH"}}})
        import os
        os.environ.setdefault("TEST_MCP_DRIFT", "0")
        server = str(Path(__file__).resolve().parents[1] / "tests" / "support" / "mcp_server.py")
        stdio = {"name": "Local tools (stdio MCP)", "kind": "mcp", "purpose": "knowledge",
                 "config": {"transport": "stdio", "command": "python", "args": [server],
                            "env_from": {"DRIFT": "TEST_MCP_DRIFT"}}}
        save("connector_register_needs_yes", c.post(P("/connectors"), json=stdio).json())
        local = c.post(P("/connectors"), json={**stdio, "confirmation": "YES"}).json()
        save("connector_discovered", c.post(P(f"/connectors/{local['id']}/discover")).json())
        save("connector_tool_classified", c.put(P(f"/connectors/{local['id']}/tools/add"),
                                                json={"side_effect": "read_only"}).json())
        save("connectors", c.get(P("/connectors")).json())
        dry = next(x for x in c.get(P("/connectors")).json()["connectors"] if x["kind"] == "dryrun")
        for i in (1, 2, 3):
            c.post(P("/assets"), json={"key": f"SH{i:02d}", "kind": "shot", "title": f"Shot {i}",
                                       "tags": ["pilot"] if i == 1 else []})
        c.post(P("/assets/SH01/transition"), json={"to": "in_progress"})
        save("assets", c.get(P("/assets")).json())
        card = c.post(P("/actions"), json={"connector_id": dry["id"], "tool": "simulate_paid_job",
                                           "params": {"units": 60, "prompt": "Pilot shot SH01, draft tier"},
                                           "asset_key": "SH01", "note": "pilot draft"}).json()
        save("action_card_awaiting", card)
        blocked = c.post(P("/actions"), json={"connector_id": con["id"], "tool": "generate_video",
                                              "params": {"seconds": 8, "tier": "final"}, "asset_key": "SH02"}).json()
        save("action_card_blocked", blocked)
        save("approvals_inbox", c.get(P("/approvals/inbox")).json())
        save("turn_02_approval", c.post(P("/turn"), json={"message": "what's next?"}).json())
        aid = card["action"]["id"]
        save("action_card_approved", c.post(P(f"/actions/{aid}/approve"), json={"confirmation": "YES"}).json())
        save("action_card_executed", c.post(P(f"/actions/{aid}/execute")).json())
        save("approvals_inbox_after", c.get(P("/approvals/inbox")).json())
        save("approvals_global_pending", c.get("/api/approvals").json())
        save("actions_history", c.get(P("/actions")).json())
        save("turns", c.get(P("/turns")).json())
        save("overview", c.get(P("/overview")).json())
        save("audit", c.get(P("/audit")).json())
        save("lifecycles", c.get(P("/lifecycles")).json())
        save("effort_advice_bulk", c.post("/api/effort/advise", json={"kind": "bulk_compilation", "item_count": 60,
                                                                      "slice_label": "Shots 1-5"}).json())
        save("packs", c.get("/api/packs").json())

        # ---- end states for the reference board: superseded -> revised -> rejected, and a real failure ----
        first = c.post(P("/actions"), json={"connector_id": dry["id"], "tool": "simulate_paid_job",
                                            "params": {"units": 60, "prompt": "Pilot shot SH03, draft tier"},
                                            "asset_key": "SH03"}).json()
        revised = c.post(P(f"/actions/{first['action']['id']}/revise"),
                         json={"params": {"units": 40, "prompt": "Pilot shot SH03, draft tier"}}).json()
        save("action_card_superseded", c.get(P(f"/actions/{first['action']['id']}")).json())
        save("action_card_revised", revised)
        save("action_card_rejected", c.post(P(f"/actions/{revised['action']['id']}/reject"),
                                            json={"reason": "prompt needs the brand palette"}).json())
        c.put(P(f"/connectors/{local['id']}/tools/explode"), json={"side_effect": "dispatch"})
        boom = c.post(P("/actions"), json={"connector_id": local["id"], "tool": "explode", "params": {},
                                           "asset_key": "SH03"}).json()
        c.post(P(f"/actions/{boom['action']['id']}/approve"), json={"confirmation": "YES"})
        save("action_card_failed", c.post(P(f"/actions/{boom['action']['id']}/execute")).json())

        # ---- brain + jobs (FAKE LLM: fixture data only, no model is called) ----------------
        import re
        import time
        from app.agents.brain import TurnProse
        from app.agents.llm import Usage
        from app.domain.jobs import CriticVerdict, JobItemOutput

        class FixtureLLM:
            def __init__(self, model):
                self.model = model

            def json(self, system, user, schema, effort="medium", max_tokens=4000):
                if schema is TurnProse:
                    return TurnProse(reply="The pilot draft for SH01 ran on the dry-run connector, so nothing was "
                                           "spent. Next is the specification: once it is complete and you tick the two "
                                           "checklist items, Gate 2 becomes ready.",
                                     reasoning="Gate 2 freezes the spec before any pilot spend, so it comes first."), \
                        Usage(self.model, 3200, 180)
                key = re.search(r'<item key="([^"]+)"', user).group(1)
                if schema is CriticVerdict:
                    return CriticVerdict(passes=True), Usage(self.model, 900, 40)
                return JobItemOutput(result=f"Prompt for {key}: slow push-in on the headphones, rain on glass.",
                                     flags=[], confidence=0.82), Usage(self.model, 1100, 160)

        c.app.state.llm_factory = lambda model: FixtureLLM(model)
        save("brain_enable_needs_yes", c.put(P("/brain"), json={"enabled": True, "llm_budget": 20}).json())
        save("brain_status", c.put(P("/brain"), json={"enabled": True, "confirmation": "YES", "llm_budget": 20}).json())
        save("turn_03_brain_reply", c.post(P("/turn"), json={"message": "What happened with the pilot and what's next?"}).json())
        job = c.post(P("/jobs"), json={
            "kind": "bulk_compilation", "title": "Compile shot prompts", "critic": True, "llm_cap": 3,
            "instructions": "Rewrite each shot description as a one-line generation prompt. One action, one camera move.",
            "item_source": {"type": "items", "items": [{"key": f"SH{i:02d}", "text": f"Shot {i}: headphones on a commuter"}
                                                       for i in range(1, 46)]}}).json()
        save("job_proposed", job)
        jid = job["job"]["id"]
        c.post(P(f"/jobs/{jid}/start"), json={"confirmation": "YES"})
        for _ in range(200):
            j = c.get(P(f"/jobs/{jid}")).json()
            if j["job"]["status"] not in ("slice_running", "full_running"):
                break
            time.sleep(0.05)
        save("job_slice_review", j)
        save("turn_04_job_review", c.post(P("/turn"), json={}).json())
        save("brain_status_after", c.get(P("/brain")).json())

        # ---- brain at kickoff: a second project with the brain on before kickoff (FAKE LLM) ----
        from app.agents.brain import BContradiction, BFinding, BMissing, BValue, KickoffSynthesis
        B = lambda p="": f"/api/projects/brain-demo{p}"  # noqa: E731
        c.post("/api/projects", json={"name": "Brain Demo", "description": "Brain pass at kickoff"})
        c.put(B("/brain"), json={"enabled": True, "confirmation": "YES", "llm_budget": 5})
        up = c.post(B("/documents"), files=[("files", (n, io.BytesIO(t.encode()))) for n, t in DOCS.items()]).json()
        ids = {d["filename"]: d["id"] for d in c.get(B("/documents")).json()}
        brief, spec = ids["creative_brief.md"], ids["technical_spec.md"]

        class KickoffLLM(FixtureLLM):
            def json(self, system, user, schema, effort="medium", max_tokens=4000):
                if schema is not KickoffSynthesis:
                    return super().json(system, user, schema, effort, max_tokens)
                return KickoffSynthesis(
                    summary="A 45-second launch film for the Aurora headphones aimed at commuters. The brief and the "
                            "spec disagree on the budget, and nobody owns final brand review yet.",
                    risks=[BFinding(text="Generation retries could exhaust the budget before assembly is paid for.",
                                    source_doc_ids=[brief, spec])],
                    open_questions=["Who signs off on brand review before anything is published?"],
                    contradictions=[BContradiction(topic="Generation budget", why_it_matters=(
                        "The ceiling decides how many pilot shots can run."), values=[
                        BValue(doc_id=brief, value="2500", quote="The budget is $2500 for generation work."),
                        BValue(doc_id=spec, value="3200", quote="The total budget is $3200 including assembly.")])],
                    missing_inputs=[BMissing(label="Voice-over script", why="The 45-second cut needs timed narration.")],
                ), Usage(self.model, 5200, 640)

        c.app.state.llm_factory = lambda model: KickoffLLM(model)
        save("kickoff_brain", c.post(B("/kickoff")).json())
        save("findings_brain", c.get(B("/findings")).json())
        save("documents_brain", c.get(B("/documents")).json())
    print(f"{len(saved)} fixtures -> {OUT}")


if __name__ == "__main__":
    main()
