"""Questions only the director can answer: suggested answers, picking one, and where the answer goes."""
from __future__ import annotations

import pytest
from conftest import upload
from test_planner import DOCS, Brain, P, begin, brain_on, step

from app.agents import brain as tasks
from app.agents import planner as ai
from app.agents import questions as qa
from app.agents.llm import Usage

ONE = [tasks.SuggestedAnswer(answer="Instagram first.", why="Its length fits."), tasks.SuggestedAnswer(answer="YouTube first."),
       tasks.SuggestedAnswer(answer="Instagram first.")]


class Asker(Brain):
    def __init__(self):
        super().__init__()
        self.reply = lambda user: []
        self.plan = ai.PlanProposal(summary="A plan.", stages=[ai.ProposedStage(title="Decide", before_checkpoint="G1", steps=[
            step("Choose how it earns", owner="me", asks="How will it make money?", options=ONE[:2], recommended=1),
            step("Gather the photos", owner="me"),
            step("Write the guide", owner="tool", asks="Ignored?", options=ONE)])],
            questions=[ai.OpenQuestion(question="Which platform comes first?", why="It sets the format.", options=ONE, recommended=0)])

    def answer(self, model, system, user, schema):
        if schema is qa.Answers:
            self.prompts.append((schema, user))
            return qa.Answers(items=self.reply(user)), Usage(model, 1000, 100, charged_usd=self.cost)
        if schema is tasks.TurnProse:
            self.prompts.append((schema, user))
            return tasks.TurnProse(reply="r", reasoning="w"), Usage(model, 10, 10)
        return super().answer(model, system, user, schema)


@pytest.fixture()
def brain(client):
    b = Asker()
    client.app.state.llm_factory = b.client
    return b


@pytest.fixture()
def drafted(client, project, brain):
    upload(client, project, DOCS)
    brain_on(client, project)
    c = begin(client, project, answers={"goal": "A weekly show", "limits": "Never show faces"})
    client.post(P(project, f"/plan-builds/{c['id']}/apply"), json={})
    return project


def ask(client, pid):
    v = client.get(P(pid, "/questions")).json()
    return v, {x["step_key"] or x["question"]: x for x in v["questions"]}


def steps(client, pid):
    return {x["title"]: x for x in client.get(P(pid, "/plan")).json()["steps"]}


def put(client, pid, qid, text):
    return client.put(P(pid, "/questions/answer"), json={"id": qid, "answer": text})


def test_a_built_plan_brings_its_questions_with_answers_to_pick(client, drafted, brain):
    v, by = ask(client, drafted)
    q = by["M1.Q1"]
    assert q["question"] == "Which platform comes first?" and q["why"] == "It sets the format."
    assert [o["answer"] for o in q["options"]] == ["Instagram first.", "YouTube first."] and q["recommended"] == 0      # repeats dropped
    earn = by[steps(client, drafted)["Choose how it earns"]["key"]]
    assert earn["question"] == "How will it make money?" and earn["recommended"] == 1
    assert "Ignored?" not in str(v)                                                   # only the director's own steps ask
    move = client.get(P(drafted, "/overview")).json()["next_move"]
    assert "questions about your plan" in move["title"] and move["page"] == "/plan"


def test_an_answer_finishes_the_step_and_reaches_the_work(client, drafted, brain):
    _, by = ask(client, drafted)
    assert put(client, drafted, "step:M1.Q1", " Instagram first.\nYouTube later. ").status_code == 200
    assert steps(client, drafted)["Decide: Which platform comes first?"]["status"] == "done"
    assert ask(client, drafted)[1]["M1.Q1"]["answer"] == "Instagram first.\nYouTube later."
    put(client, drafted, "step:M1.Q1", "")
    assert steps(client, drafted)["Decide: Which platform comes first?"]["status"] == "todo" and not ask(client, drafted)[1]["M1.Q1"]["answered"]
    put(client, drafted, "step:M1.Q1", "Instagram first.")
    assert client.post(P(drafted, "/plan/lock"), json={"confirmation": "YES"}).status_code == 200
    key = steps(client, drafted)["Choose how it earns"]["key"]
    assert put(client, drafted, f"step:{key}", "Readers pay monthly.").status_code == 200       # after the lock it's progress
    v = client.get(P(drafted, "/plan")).json()
    assert v["plan"]["amendments"] == [] and steps(client, drafted)["Choose how it earns"]["status"] == "done"
    goal = client.get(P(drafted, f"/assignments/{steps(client, drafted)['Write the guide']['key']}")).json()["fields"]["goal"]
    assert "Already decided:\n- Which platform comes first? Instagram first.\n- How will it make money? Readers pay monthly." in goal
    client.post(P(drafted, "/turn"), json={"message": "where do we post?"})
    assert "Readers pay monthly." in brain.prompts[-1][1]
    assert put(client, drafted, "step:M9.9", "x").status_code == 404
    assert put(client, drafted, "step:M1.Q1", "x" * 2_001).status_code == 422


def test_suggestions_for_a_plan_that_has_none_cost_one_call_and_answer_nothing(client, drafted, brain):
    photos = steps(client, drafted)["Gather the photos"]["key"]
    v, _ = ask(client, drafted)
    maybe = v["maybe"]
    assert f"step:{photos}" in maybe and v["suggest_cost"]["base"] > 0 and v["suggest_cost"]["per_question"] > 0
    assert not any(steps(client, drafted)[t]["key"] in str(maybe) for t in ("Complete the project brief", "Lock the plan (Milestone 1)"))
    brain.reply = lambda user: [qa.Answered(id="Q1", question="Where are the photos?", options=ONE, recommended=7), qa.Answered(id="Q99", question="?", options=ONE)]
    v = client.post(P(drafted, "/questions/suggest"), json={"ids": [f"step:{photos}"]}).json()
    q = next(x for x in v["questions"] if x["step_key"] == photos)
    assert q["question"] == "Where are the photos?" and q["recommended"] is None and not q["answered"] and f"step:{photos}" not in v["maybe"]
    prompt = brain.of(qa.Answers)[0]
    assert "Gather the photos" in prompt and "Never show faces" in prompt and len(brain.of(qa.Answers)) == 1
    assert client.post(P(drafted, "/questions/suggest"), json={"ids": [f"step:{photos}"]}).status_code == 409 and len(brain.of(qa.Answers)) == 1


def test_a_step_that_is_work_is_not_offered_again(client, drafted, brain):
    photos = f"step:{steps(client, drafted)['Gather the photos']['key']}"
    brain.reply = lambda user: [qa.Answered(id="Q1")]
    v = client.post(P(drafted, "/questions/suggest"), json={"ids": [photos]}).json()
    assert photos not in v["maybe"] and photos not in [x["id"] for x in v["questions"]]


def test_suggesting_needs_the_brain_and_room_in_its_budget(client, drafted, brain):
    client.put(P(drafted, "/brain"), json={"enabled": True, "confirmation": "YES", "llm_budget": 0.04})
    r = client.post(P(drafted, "/questions/suggest"), json={})
    assert r.status_code == 409 and not brain.of(qa.Answers)
    client.put(P(drafted, "/brain"), json={"enabled": False})
    assert client.post(P(drafted, "/questions/suggest"), json={}).status_code == 409


def test_questions_from_the_files_get_suggestions_that_survive_reading_again(client, kicked_off, brain):
    pid = kicked_off
    v, _ = ask(client, pid)
    clash = next(x for x in v["questions"] if x["kind"] == "contradiction")
    assert any(o["answer"].startswith("Use ") and "from brief.md" in o["answer"] for o in clash["options"])      # free, from the files
    gap = next(x for x in v["questions"] if x["kind"] == "missing_input")
    assert gap["options"] == []
    brain_on(client, pid)
    brain.reply = lambda user: [qa.Answered(id="Q1", question="ignored", options=ONE, recommended=1)]
    v = client.post(P(pid, "/questions/suggest"), json={"ids": [gap["id"]]}).json()
    now = next(x for x in v["questions"] if x["id"] == gap["id"])
    assert now["question"] == gap["question"] and now["recommended"] == 1
    client.put(P(pid, "/brain"), json={"enabled": False})
    client.post(P(pid, "/kickoff"))
    v, _ = ask(client, pid)
    again = next(x for x in v["questions"] if x["question"] == gap["question"])
    assert [o["answer"] for o in again["options"]] == ["Instagram first.", "YouTube first."]
    put(client, pid, again["id"], "YouTube first.")
    f = next(x for x in client.get(P(pid, "/findings")).json() if f"finding:{x['id']}" == again["id"])
    assert f["status"] == "resolved" and f["resolution"] == "YouTube first."
    brain_on(client, pid)
    begin(client, pid, answers={"goal": "x"})
    assert "YouTube first." in brain.of(ai.PlanProposal)[-1]                          # a plan built later goes by it


def test_missing_inputs_found_by_claude_come_with_answers():
    m = tasks.BMissing(label="Voice-over script", why="w", options=ONE, recommended=2)
    assert tasks.tidy_options(m.options, m.recommended) == {"options": [
        {"answer": "Instagram first.", "why": ""}, {"answer": "YouTube first.", "why": ""}], "recommended": 0}
    assert "suggest answers" in tasks.KICKOFF_SYSTEM and "two to four answers" in ai.DRAFT_SYSTEM
