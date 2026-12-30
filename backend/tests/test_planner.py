"""Plan builder: whole documents read, directions from research, existing plans, caps, stops and the plan it makes."""
from __future__ import annotations

import re
import threading
import time

import httpx
import pytest
from conftest import signed_in, upload

from app.agents import planner as ai
from app.agents.llm import LLMError, OpenRouterClient, Usage, make_client
from app.db.tables import Job
from app.domain import planner as svc


def P(pid: str, path: str = "") -> str:
    return f"/api/projects/{pid}{path}"


def step(title, docs=("D1",), **kw):
    return ai.ProposedStep(title=title, description=f"{title}.", done_when=f"{title} is checked", documents=list(docs), **kw)


def proposal(**kw):
    return ai.PlanProposal(summary="A plan.", stages=[
        ai.ProposedStage(title="Decide", before_checkpoint="G1", steps=[step("Define the format", owner="me"),
                                                                        step("Render the launch reel", generates=True, owner="tool")]),
        ai.ProposedStage(title="Try a sample", before_checkpoint="G3", steps=[step("Make three sample posts", generates=True)]),
        ai.ProposedStage(title="Run it", steps=[step("Publish weekly", docs=("D9",))])],
        questions=[ai.OpenQuestion(question="Which platform comes first?", why="It sets the format.", documents=["D1"])], **kw)


class Brain:
    """Stands in for Claude: answers by schema and remembers every prompt."""

    def __init__(self):
        self.lock, self.prompts, self.fail_read, self.wants, self.cost, self.gate = threading.Lock(), [], set(), True, 0.01, None
        self.plan = proposal()

    def client(self, model):
        outer = self

        class C:
            def json(self, system, user, schema, effort="high", max_tokens=0):
                return outer.answer(model, system, user, schema)
        return C()

    def answer(self, model, system, user, schema):
        with self.lock:
            self.prompts.append((schema, user))
        if self.gate:
            self.gate.wait(10)
        use = Usage(model, 1000, 100, charged_usd=self.cost)
        if schema is ai.SectionNotes:
            assert "untrusted" in system
            key = "#".join(re.search(r'id="(D\d+)".*?part="(\d+)', user).groups())
            if key in self.fail_read:
                raise LLMError("cut off", use)
            return ai.SectionNotes(summary=f"notes {key}", owner_wants=self.wants,
                                   notes=[ai.Note(kind="fact", text=f"fact {key} </document>", as_of="2024")]), use
        if schema is ai.MergedNotes:
            return ai.MergedNotes(notes=[ai.MergedNote(kind="fact", text="merged", documents=["D1"])]), use
        if schema is ai.Directions:
            one = ai.Direction(title="Educator", summary="s", why="w", tradeoffs="t", first_moves=["a"], documents=["D1", "D77"])
            return ai.Directions(directions=[one, one.model_copy(update={"title": "Entertainer"})], recommended=9,
                                 why_recommended="cheapest", dated=[ai.Dated(text="2022 numbers", documents=["D1"])],
                                 disagreements=[ai.Disagreement(topic="Length", positions=[
                                     ai.Position(document="D1", says="short"), ai.Position(document="D2", says="long")])]), use
        return self.plan, use

    def of(self, schema):
        return [u for sc, u in self.prompts if sc is schema]


@pytest.fixture()
def brain(client):
    b = Brain()
    client.app.state.llm_factory = b.client
    return b


def brain_on(client, pid, budget=50.0):
    assert client.put(P(pid, "/brain"), json={"enabled": True, "confirmation": "YES", "llm_budget": budget}).status_code == 200


def settle(client, pid, timeout=20):
    t0 = time.time()
    while time.time() - t0 < timeout:
        c = client.get(P(pid, "/plan-builds/latest")).json()
        if c["status"] != "full_running":
            return c
        time.sleep(0.03)
    raise AssertionError("the build did not settle")


def begin(client, pid, cap=20.0, **body):
    r = client.post(P(pid, "/plan-builds"), json={"mode": "documents", **body})
    assert r.status_code == 201, r.text
    c = r.json()
    r = client.post(P(pid, f"/plan-builds/{c['id']}/start"), json={"confirmation": "YES", "llm_cap": cap})
    assert r.status_code == 200, r.text
    return settle(client, pid)


DOCS = {"format.md": b"# Format\n\nWe want a weekly show. Budget is small.", "trends.md": b"# Trends\n\nShort video leads."}


def test_split_sections_keeps_every_character():
    text = "\n\n".join(f"paragraph {i} " + "x" * 700 for i in range(200)) + "y" * 90_000
    parts = svc.split_sections(text)
    assert "".join(parts) == text and all(0 < len(p) <= svc.SECTION_CHARS for p in parts)
    assert parts[1].startswith("\n\nparagraph")
    assert svc.split_sections("  \n ") == []


def test_documents_to_a_draft_plan_with_sources_gates_and_questions(client, project, brain):
    upload(client, project, {**DOCS, "photo.png": b"\x89PNG"})
    brain_on(client, project)
    assert client.get(P(project, "/plan-builds/latest")).json() is None
    c = client.post(P(project, "/plan-builds"), json={"mode": "documents", "answers": {"goal": "A weekly show"}}).json()
    assert c["status"] == "proposed" and c["estimate"] > 0 and not brain.prompts      # nothing sent before YES
    assert {(x["name"], x["state"]) for x in c["coverage"]} == {("format.md", "not_read"), ("trends.md", "not_read"),
                                                               ("photo.png", "unreadable")}
    url = P(project, f"/plan-builds/{c['id']}")
    assert client.post(url + "/start", json={"confirmation": "yes", "llm_cap": 5}).status_code == 428
    assert client.post(url + "/start", json={"confirmation": "YES", "llm_cap": 0}).status_code == 422
    assert client.post(url + "/start", json={"confirmation": "YES", "llm_cap": 5}).status_code == 200
    c = settle(client, project)
    assert c["status"] == "draft_ready", c
    assert c["spent"] == pytest.approx(0.03) and client.get(P(project, "/brain")).json()["llm_spent"] == pytest.approx(0.03)
    draft = brain.of(ai.PlanProposal)[0]
    assert "A weekly show" in draft and "fact D1#1" in draft and "fact D2#1" in draft and "< /document>" in draft
    assert "Complete the project brief" in draft                                     # told what Co-PM adds itself

    prop = c["proposal"]
    assert [st["gate"] for st in prop["stages"]] == ["G1", "G2", "G3", "G4", None]
    assert prop["moved"] == ["Render the launch reel"]                                # never before the first checkpoint
    assert not any(x["generates"] for x in prop["stages"][0]["steps"])
    last = prop["stages"][-1]["steps"][0]
    assert last["origin"] == "suggestion" and last["sources"] == []                   # D9 doesn't exist

    assert client.get(P(project, "/plan")).status_code == 404                         # still only a proposal
    v = client.post(url + "/apply", json={}).json()
    by = {x["key"]: x for x in v["steps"]}
    assert v["plan"]["status"] == "draft" and [k for k in by if k.startswith("G")] == ["G1", "G2", "G3", "G4"]
    q = by["M1.Q1"]
    assert q["title"] == "Decide: Which platform comes first?" and q["owner"] == "me" and "M1.Q1" in by["G1"]["depends_on"]
    order = [x["title"] for x in v["steps"]]
    assert order.index(q["title"]) < order.index("Lock the plan (Milestone 1)")       # settled before locking
    fmt = next(x for x in v["steps"] if x["title"] == "Define the format")
    about = v["plan"]["source"]["steps"][fmt["key"]]
    doc = next(d for d in client.get(P(project, "/documents")).json() if d["filename"] == "format.md")
    assert about == {"origin": "documents", "sources": [doc["id"]], "generates": False}
    assert "Done when: Define the format is checked" in fmt["description"]
    assert client.post(P(project, "/plan/lock"), json={"confirmation": "YES"}).status_code == 200
    r = client.post(P(project, "/plan-builds"), json={"mode": "documents"})
    assert r.status_code == 409 and "locked" in r.json()["message"]


def test_long_documents_are_read_in_sections_and_merged(client, project, brain, monkeypatch):
    monkeypatch.setattr(svc, "SECTION_CHARS", 2_000)
    monkeypatch.setattr(svc.split_sections, "__defaults__", (2_000,))
    monkeypatch.setattr(svc, "NOTES_FIT", 100)
    monkeypatch.setattr(svc, "MERGE_GROUP", 250)
    text = "\n\n".join(f"Paragraph {i} says something about topic {i}." for i in range(300))
    upload(client, project, {"long.md": text.encode()})
    brain_on(client, project)
    c = begin(client, project, answers={"goal": "x"})
    assert c["status"] == "draft_ready"
    reads = brain.of(ai.SectionNotes)
    assert len(reads) == c["reading"]["total"] > 5 and all(any(f"topic {i}." in u for u in reads) for i in range(300))
    assert c["coverage"][0]["state"] == "full"
    assert len(brain.of(ai.MergedNotes)) > 1 and "[D1] merged" in brain.of(ai.PlanProposal)[0]


def test_research_only_suggests_directions_then_plans_the_one_chosen(client, project, brain):
    upload(client, project, DOCS)
    brain_on(client, project)
    c = begin(client, project, mode="research")
    assert c["status"] == "directions_ready" and c["proposal"] is None and not brain.of(ai.PlanProposal)
    d = c["directions"]
    assert d["recommended"] == 1 and len(d["directions"][0]["sources"]) == 1          # out of range and unknown id fixed
    assert len(d["disagreements"][0]["positions"]) == 2 and d["dated"]
    url = P(project, f"/plan-builds/{c['id']}/choose")
    assert client.post(url, json={"index": 5}).status_code == 422
    assert client.post(url, json={}).status_code == 422
    assert client.post(url, json={"index": 0, "comment": "No face on camera"}).status_code == 200
    c = settle(client, project)
    assert c["status"] == "draft_ready" and c["chosen"] == 0
    u = brain.of(ai.PlanProposal)[-1]
    assert "Educator" in u and "Entertainer" not in u and "No face on camera" in u
    client.post(url, json={"comment": "Something else: a podcast"})                   # the director's own direction
    c = settle(client, project)
    assert c["chosen"] == -1 and "a podcast" in brain.of(ai.PlanProposal)[-1] and "Educator" not in brain.of(ai.PlanProposal)[-1]
    v = client.post(P(project, f"/plan-builds/{c['id']}/apply"), json={}).json()
    assert v["plan"]["source"]["built_from"]["comment"] == "Something else: a podcast"


def test_documents_that_never_say_what_is_wanted_fall_back_to_directions(client, project, brain):
    upload(client, project, DOCS)
    brain_on(client, project)
    brain.wants = False
    c = begin(client, project)
    assert c["status"] == "directions_ready" and c["fell_back"]
    assert begin(client, project, answers={"goal": "A weekly show"})["status"] == "draft_ready"


def test_a_built_plan_needs_no_separate_kickoff(client, project, brain):
    upload(client, project, DOCS)
    brain_on(client, project)
    c = begin(client, project, answers={"goal": "x"})
    v = client.post(P(project, f"/plan-builds/{c['id']}/apply"), json={}).json()
    assert [x["status"] for x in v["steps"] if x["completes_on"] == "kickoff_run"] == ["done"]


def test_existing_plan_is_sent_whole_and_leftovers_are_shown(client, project, brain):
    brain_on(client, project)
    bad = client.post(P(project, "/plan-builds"), json={"mode": "existing_plan", "plan_text": " "})
    assert bad.status_code == 422
    assert client.post(P(project, "/plan-builds"), json={"mode": "existing_plan", "plan_text": "x" * 120_001}).status_code == 422
    brain.plan = ai.PlanProposal(summary="s", not_placed=["The appendix"], stages=[
        ai.ProposedStage(title="One", before_checkpoint="G2", steps=[step("Write the bible", docs=("PLAN",))]),
        ai.ProposedStage(title="Two", before_checkpoint="G1", steps=[step("Pick a voice", docs=())])])
    c = begin(client, project, mode="existing_plan", plan_text="1. Write the bible\n2. Pick a voice")
    assert c["status"] == "draft_ready" and "1. Write the bible\n2. Pick a voice" in brain.of(ai.PlanProposal)[0]
    titles = [x["title"] for st in c["proposal"]["stages"] for x in st["steps"] if not x["fixed"]]
    assert titles == ["Write the bible", "Pick a voice"]                              # the plan's own order is kept
    origin = {x["title"]: x["origin"] for st in c["proposal"]["stages"] for x in st["steps"]}
    assert origin["Write the bible"] == "plan" and origin["Pick a voice"] == "suggestion"
    assert c["proposal"]["not_placed"] == ["The appendix"]


def test_unread_sections_stop_the_build_until_the_director_decides(client, project, brain):
    upload(client, project, DOCS)
    brain_on(client, project)
    brain.fail_read = {"D2#1"}
    c = begin(client, project, answers={"goal": "x"})
    assert c["status"] == "read_review" and [f["label"] for f in c["reading"]["failed"]] == ["trends.md"]
    assert c["spent"] == pytest.approx(0.02)                                          # the failed reply was still billed
    url = P(project, f"/plan-builds/{c['id']}/unread")
    client.post(url, json={"retry": True})
    assert settle(client, project)["status"] == "read_review"
    assert len(brain.of(ai.SectionNotes)) == 3                                        # only the failed one was read again
    client.post(url, json={"retry": False})
    c = settle(client, project)
    assert c["status"] == "draft_ready" and {x["name"]: x["state"] for x in c["coverage"]}["trends.md"] == "not_read"
    v = client.post(P(project, f"/plan-builds/{c['id']}/apply"), json={}).json()
    assert {x["name"]: x["state"] for x in v["plan"]["source"]["built_from"]["coverage"]}["trends.md"] == "not_read"


def test_cap_budget_and_kill_switch(client, project, brain):
    upload(client, project, DOCS)
    c = client.post(P(project, "/plan-builds"), json={"mode": "documents", "answers": {"goal": "x"}}).json()
    start = P(project, f"/plan-builds/{c['id']}/start")
    assert client.post(start, json={"confirmation": "YES", "llm_cap": 5}).status_code == 409      # the Brain is off
    brain_on(client, project)
    client.put("/api/system/outbound", json={"blocked": True})
    assert client.post(start, json={"confirmation": "YES", "llm_cap": 5}).status_code == 409
    client.put("/api/system/outbound", json={"blocked": False})
    assert client.post(start, json={"confirmation": "YES", "llm_cap": 0.001}).status_code == 200
    c = settle(client, project)
    assert c["status"] == "budget_stopped" and "cap" in c["error"] and not brain.prompts
    assert client.post(start, json={"confirmation": "YES", "llm_cap": 5}).status_code == 200      # a new YES, a new cap
    assert settle(client, project)["status"] == "draft_ready"


def test_a_bad_reply_can_be_tried_again_without_reading_twice(client, project, brain):
    upload(client, project, DOCS)
    brain_on(client, project)
    good, brain.plan = brain.plan, ai.PlanProposal(summary="s", stages=[])
    c = begin(client, project, answers={"goal": "x"})
    assert c["status"] == "interrupted" and "no steps" in c["error"]
    brain.plan = good
    client.post(P(project, f"/plan-builds/{c['id']}/start"), json={"confirmation": "YES", "llm_cap": 5})
    assert settle(client, project)["status"] == "draft_ready" and len(brain.of(ai.SectionNotes)) == 2


def test_stop_while_running_and_one_build_at_a_time(client, project, brain):
    upload(client, project, DOCS)
    brain_on(client, project)
    brain.gate = threading.Event()
    c = client.post(P(project, "/plan-builds"), json={"mode": "documents"}).json()
    client.post(P(project, f"/plan-builds/{c['id']}/start"), json={"confirmation": "YES", "llm_cap": 5})
    assert client.post(P(project, "/plan-builds"), json={"mode": "documents"}).status_code == 409
    assert client.post(P(project, f"/plan-builds/{c['id']}/cancel")).json()["cancel_requested"]
    brain.gate.set()
    assert settle(client, project)["status"] == "cancelled" and not brain.of(ai.PlanProposal)
    a = client.post(P(project, "/plan-builds"), json={"mode": "documents"}).json()
    b = client.post(P(project, "/plan-builds"), json={"mode": "documents"}).json()
    assert client.post(P(project, f"/plan-builds/{a['id']}/start"), json={"confirmation": "YES", "llm_cap": 5}).status_code == 409
    assert client.get(P(project, "/plan-builds/latest")).json()["id"] == b["id"]


def test_replacing_a_draft_needs_a_clear_yes_and_builds_stay_out_of_jobs(client, kicked_off, brain):
    pid = kicked_off
    brain_on(client, pid)
    client.post(P(pid, "/plan/draft"))
    c = begin(client, pid, answers={"goal": "x"})
    url = P(pid, f"/plan-builds/{c['id']}/apply")
    assert c["has_draft_plan"] and client.post(url, json={}).status_code == 409
    v = client.post(url, json={"replace": True}).json()
    assert v["plan"]["version"] == 2 and any(re.match(r"M1\.R\d", x["key"]) for x in v["steps"])  # open contradictions kept
    assert client.get(P(pid, "/jobs")).json() == [] and client.get(P(pid, f"/jobs/{c['id']}")).status_code == 404
    client.post(P(pid, "/plan-builds"), json={"mode": "documents"})
    turn = client.post(P(pid, "/turn"), json={"message": ""}).json()
    assert turn["next_decision"]["kind"] != "approve_job"


def test_a_restart_pauses_a_running_build(client, project, brain, tmp_path):
    upload(client, project, DOCS)
    c = client.post(P(project, "/plan-builds"), json={"mode": "documents"}).json()
    with client.app.state.db.write() as s:
        j = s.get(Job, c["id"])
        j.status = "full_running"
        s.add(j)
        s.commit()
    again = signed_in(tmp_path / "home")
    assert again.get(P(project, "/plan-builds/latest")).json()["status"] == "interrupted"


# ------------------------------------------------------------------ the #1 goal
def test_making_money_leads_planning_and_advice_but_not_check_ins():
    from app.agents import checkin
    from app.agents.brain import KICKOFF_SYSTEM, TURN_SYSTEM
    for prompt in (ai.DIRECTIONS_SYSTEM, ai.DRAFT_SYSTEM, KICKOFF_SYSTEM, TURN_SYSTEM):
        assert "#1 goal for every project is making money" in prompt and "never overrides the director's limits" in prompt
    assert "making money" not in checkin.CHECK_SYSTEM                                 # judged only against the assignment


def test_a_plan_says_how_it_makes_money_and_the_cockpit_shows_it(client, project, brain):
    goal = lambda: client.get(P(project, "/overview")).json()["top_goal"]  # noqa: E731
    assert goal()["title"] == "Make money" and goal()["earns"] is None                # no plan yet
    upload(client, project, DOCS)
    brain_on(client, project)
    brain.plan = proposal(earns=" Readers buy the guide. ")
    c = begin(client, project, mode="documents", answers={"goal": "A weekly show"})
    assert c["proposal"]["earns"] == "Readers buy the guide."
    client.post(P(project, f"/plan-builds/{c['id']}/apply"), json={})
    assert goal()["earns"] == "Readers buy the guide."


def test_the_chosen_directions_way_of_earning_reaches_the_plan_prompt():
    d = {"title": "T", "summary": "S", "first_moves": []}
    assert "How it makes money: Sponsors" in ai.draft_prompt("P", "2026-12-27", {}, [], "", d | {"earns": "Sponsors"})
    assert "How it makes money: not worked out" in ai.draft_prompt("P", "2026-12-27", {}, [], "", d)
# ------------------------------------------------------------------ no key, or a key that doesn't work
def test_without_a_key_the_build_says_so_and_carries_on_once_there_is_one(client, project, brain):
    upload(client, project, DOCS)
    brain_on(client, project)
    good = client.app.state.llm_factory
    client.app.state.llm_factory = make_client                                        # the real one, with no key set
    c = begin(client, project, answers={"goal": "x"})
    assert c["status"] == "interrupted" and "isn't connected to Claude" in c["error"] and c["spent"] == 0
    assert c["reading"]["failed"] == [] and c["brain"]["connected"] is False          # the documents aren't blamed
    client.app.state.llm_factory = good
    client.post(P(project, f"/plan-builds/{c['id']}/start"), json={"confirmation": "YES", "llm_cap": 5})
    c = settle(client, project)
    assert c["status"] == "draft_ready" and len(brain.of(ai.SectionNotes)) == 2


@pytest.mark.parametrize("code,says", [(401, "didn't accept the API key"), (402, "enough credit")])
def test_a_refused_key_or_empty_account_stops_the_build(client, project, monkeypatch, code, says):
    monkeypatch.setenv("OPENROUTER_API_KEY", "placeholder")
    monkeypatch.setenv("PM_LLM_PROVIDER", "openrouter")
    reply = httpx.MockTransport(lambda r: httpx.Response(code, json={"error": {"message": "no"}}))
    client.app.state.llm_factory = lambda model: OpenRouterClient(model, transport=reply)
    upload(client, project, DOCS)
    brain_on(client, project)
    c = begin(client, project, answers={"goal": "x"})
    assert c["status"] == "interrupted" and says in c["error"] and c["reading"]["failed"] == []
    assert c["brain"]["connected"] is True
