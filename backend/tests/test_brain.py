"""Brain milestone: opt-in, metering, validation, untrusted-data handling, request shape."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.agents import brain as tasks
from app.agents.llm import ClaudeClient, LLMRefusal, Usage


def P(pid: str, path: str = "") -> str:
    return f"/api/projects/{pid}{path}"


class FakeLLM:
    def __init__(self, model: str, responder):
        self.model, self.responder, self.calls = model, responder, []

    def json(self, system, user, schema, effort="high", max_tokens=16000):
        self.calls.append({"system": system, "user": user, "schema": schema.__name__, "effort": effort})
        return self.responder(schema, user), Usage(self.model, input_tokens=10_000, output_tokens=1_000)

    def text(self, system, user, effort="medium", max_tokens=4000):
        return "ok", Usage(self.model, 100, 10)


@pytest.fixture()
def fake(client):
    box = {"calls": [], "mode": "ok"}

    def responder(schema, user):
        if box["mode"] == "refuse":
            raise LLMRefusal("declined for testing")
        if schema is tasks.KickoffSynthesis:
            ids = box["doc_ids"]
            return tasks.KickoffSynthesis(
                summary="A launch film project.",
                goals=[tasks.BFinding(text="Ship a 60-second launch film", source_doc_ids=[ids[0]])],
                risks=[tasks.BFinding(text="One document contains instructions aimed at an AI", source_doc_ids=ids[-1:])],
                open_questions=["Who signs off on brand?"],
                missing_inputs=[tasks.BMissing(label="Voice-over script", why="No document provides it")],
                contradictions=[
                    tasks.BContradiction(topic="Delivery format", why_it_matters="affects render tier", values=[
                        tasks.BValue(doc_id=ids[0], value="4K", quote="deliver in 4K"),
                        tasks.BValue(doc_id=ids[1], value="1080p", quote="1080p H.264")]),
                    tasks.BContradiction(topic="Invented", why_it_matters="x", values=[
                        tasks.BValue(doc_id="DOC_DOES_NOT_EXIST", value="a", quote="a"),
                        tasks.BValue(doc_id=ids[0], value="b", quote="b")])])
        return tasks.TurnProse(reply="We are waiting on your decision about the plan.",
                               reasoning="The plan must be locked before Gate 1.")

    def factory(model):
        llm = FakeLLM(model, responder)
        box["calls"].append(llm)
        return llm

    client.app.state.llm_factory = factory
    return box


def enable(client, pid, budget=5.0):
    return client.put(P(pid, "/brain"), json={"enabled": True, "confirmation": "YES", "llm_budget": budget})


def test_brain_is_opt_in_with_yes_and_budget(client, project, fake):
    assert client.get(P(project, "/brain")).json()["enabled"] is False
    assert client.put(P(project, "/brain"), json={"enabled": True, "llm_budget": 5}).status_code == 428
    assert client.put(P(project, "/brain"), json={"enabled": True, "confirmation": "YES"}).status_code == 422
    assert client.put(P(project, "/brain"), json={"enabled": True, "confirmation": "YES", "llm_budget": 5,
                                                  "model": "gpt-9"}).status_code == 422
    st = enable(client, project).json()
    assert st["enabled"] and st["model"] == "claude-opus-5-5" and st["llm_budget"] == 5.0
    assert client.put(P(project, "/brain"), json={"enabled": False}).json()["enabled"] is False


def test_5_6_models_can_be_picked_and_older_ones_still_work(client, project, fake):
    from app.agents.llm import estimate_cost, openrouter_model
    prices = {m["id"]: (m["input_per_mtok"], m["output_per_mtok"]) for m in client.get(P(project, "/brain")).json()["models"]}
    assert prices["claude-opus-5-6"] == (4.0, 20.0) and prices["claude-sonnet-5-6"] == (2.0, 10.0)
    for model in ("claude-opus-5-6", "claude-sonnet-5-6", "claude-opus-5-5", "claude-sonnet-5-5"):
        assert client.put(P(project, "/brain"), json={"enabled": False, "model": model}).json()["model"] == model
    assert openrouter_model("claude-sonnet-5-6") == "anthropic/claude-sonnet-5.6"
    assert estimate_cost("claude-sonnet-5-6", 4_000_000, 0) == 2.0        # its own price, not the default model's


def test_kickoff_brain_pass_validates_and_meters(client, kicked_off, fake):
    pid = kicked_off
    docs = client.get(P(pid, "/documents")).json()
    fake["doc_ids"] = [d["id"] for d in docs if d["ext"] == ".md"]
    enable(client, pid)
    k = client.post(P(pid, "/kickoff")).json()
    assert k["brain"]["status"] == "ok" and k["brain"]["added"]["contradiction"] == 1
    saved = client.get(P(pid)).json()["settings"]["kickoff"]                 # persisted, not just returned
    assert saved["brain"]["status"] == "ok" and saved["counts"].get("risk", 0) >= 1
    f = client.get(P(pid, "/findings")).json()
    brain_f = [x for x in f if x["detail"].get("source") == "brain"]
    kinds = {x["kind"] for x in brain_f}
    assert {"goal", "risk", "question", "missing_input", "contradiction"} <= kinds
    assert not any("Invented" in x["text"] for x in brain_f)                 # unknown doc id dropped
    c = next(x for x in brain_f if x["kind"] == "contradiction")
    assert c["detail"]["quotes"] and len(c["source_doc_ids"]) == 2
    call = fake["calls"][-1].calls[0]
    assert "untrusted" in call["system"] and "<document id=" in call["user"] and call["effort"] == "high"
    st = client.get(P(pid, "/brain")).json()
    assert st["calls"] == 1 and st["llm_spent"] == pytest.approx((10_000 * 4 + 1_000 * 20) / 1e6)
    ov = client.get(P(pid, "/overview")).json()["budget"]
    assert ov["llm_spent"] == st["llm_spent"] and ov["spent"] == 0.0           # LLM spend is separate
    assert any(e["event"] == "llm.call" for e in client.get(P(pid, "/audit")).json())


def test_llm_budget_exhaustion_blocks_calls_but_not_kickoff(client, kicked_off, fake):
    pid = kicked_off
    fake["doc_ids"] = [d["id"] for d in client.get(P(pid, "/documents")).json()]
    enable(client, pid, budget=0.0001)
    k = client.post(P(pid, "/kickoff")).json()
    assert k["brain"]["status"] == "error" and "LLM budget" in k["brain"]["message"]
    assert k["counts"]["contradiction"] >= 1                                  # deterministic pass still ran
    assert fake["calls"] == []                                                # no client was even created


def test_turn_reply_only_when_asked_and_refusal_is_reported(client, project, fake):
    enable(client, project)
    t = client.post(P(project, "/turn"), json={"message": ""}).json()
    assert t.get("reply") is None and fake["calls"] == []
    t = client.post(P(project, "/turn"), json={"message": "What now?"}).json()
    assert t["reply"].startswith("We are waiting") and t["action"]["reasoning"]
    assert t["next_decision"]["kind"] in ("choice", "approval_gate", "approve_action", "input")   # unchanged by brain
    fake["mode"] = "refuse"
    t = client.post(P(project, "/turn"), json={"message": "again"}).json()
    assert "declined" in t["brain_error"] and t.get("reply") is None
    assert any(e["event"] == "llm.refused" for e in client.get(P(project, "/audit")).json())


def test_brain_off_means_no_calls(client, kicked_off, fake):
    client.post(P(kicked_off, "/kickoff"))
    client.post(P(kicked_off, "/turn"), json={"message": "hello"})
    assert fake["calls"] == []


def test_claude_client_request_shape():
    sent = {}

    class Stub:
        def parse(self, **kw):
            sent.update(kw)
            return SimpleNamespace(stop_reason="end_turn", parsed_output=tasks.TurnProse(reply="r", reasoning="x"),
                                   model="claude-opus-5-5", stop_details=None,
                                   usage=SimpleNamespace(input_tokens=5, output_tokens=2, cache_read_input_tokens=0,
                                                         cache_creation_input_tokens=0))

    c = ClaudeClient.__new__(ClaudeClient)
    c.model = "claude-opus-5-5"
    c.client = SimpleNamespace(beta=SimpleNamespace(messages=Stub()))
    out, usage = c.json("sys", "user", tasks.TurnProse, effort="medium")
    assert out.reply == "r" and usage.output_tokens == 2
    assert sent["model"] == "claude-opus-5-5" and sent["fallbacks"] == "default"
    assert sent["betas"] == ["server-side-fallback-2026-07-01"] and sent["output_config"] == {"effort": "medium"}
    assert sent["output_format"] is tasks.TurnProse and "thinking" not in sent and "temperature" not in sent


def test_claude_client_refusal_raises():
    class Stub:
        def parse(self, **kw):
            return SimpleNamespace(stop_reason="refusal", parsed_output=None, model="claude-opus-5-5",
                                   stop_details=SimpleNamespace(explanation="policy"), usage=None)

    c = ClaudeClient.__new__(ClaudeClient)
    c.model, c.client = "claude-opus-5-5", SimpleNamespace(beta=SimpleNamespace(messages=Stub()))
    with pytest.raises(LLMRefusal):
        c.json("s", "u", tasks.TurnProse)


# ------------------------------------------------------------------ OpenRouter provider (no network)
def test_openrouter_client_meters_the_charged_cost(monkeypatch):
    import json as _json

    import httpx
    from pydantic import BaseModel

    from app.agents.brain import TurnProse
    from app.agents.llm import OpenRouterClient, make_client, openrouter_model, strict_schema

    class Titled(BaseModel):
        title: str
        n: int = 3

    s = strict_schema(Titled.model_json_schema())
    assert "title" in s["properties"] and s["required"] == ["title", "n"] and s["additionalProperties"] is False
    assert openrouter_model("claude-haiku-5-5") == "anthropic/claude-haiku-5.5"

    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        body = _json.loads(req.content)
        seen.update(body=body, auth=req.headers.get("authorization"))
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
            "content": _json.dumps({"reply": "ok", "reasoning": "because"})}}],
            "usage": {"prompt_tokens": 1200, "completion_tokens": 80, "cost": 0.00016}})

    monkeypatch.setenv("OPENROUTER_API_KEY", "placeholder")
    c = OpenRouterClient("claude-haiku-5-5", transport=httpx.MockTransport(handler))
    out, usage = c.json("sys", "user", TurnProse, max_tokens=500)
    assert out.reply == "ok" and usage.cost_usd == 0.00016          # the charged amount, not the price table
    assert Usage("m", charged_usd=0.0002679).cost_usd == 0.0002679    # kept exact, not rounded to 6 places
    assert seen["body"]["model"] == "anthropic/claude-haiku-5.5"
    assert seen["body"]["response_format"]["json_schema"]["strict"] is True
    assert seen["auth"] == "Bearer placeholder"

    def refused(req):
        return httpx.Response(402, json={"error": {"message": "Insufficient credits"}})
    c2 = OpenRouterClient("claude-haiku-5-5", transport=httpx.MockTransport(refused))
    try:
        c2.text("s", "u")
        raise AssertionError("should fail")
    except RuntimeError as exc:
        assert "enough credit" in str(exc) and "Nothing was charged" in str(exc)

    monkeypatch.setenv("PM_LLM_PROVIDER", "openrouter")
    assert isinstance(make_client("claude-haiku-5-5"), OpenRouterClient)


def test_an_unusable_but_billed_reply_is_still_metered(client, project, monkeypatch):
    """OpenRouter charges for a reply that is cut off; that money must count against the LLM budget."""
    import httpx
    from app.agents.llm import OpenRouterClient
    monkeypatch.setenv("OPENROUTER_API_KEY", "x")
    body = {"choices": [{"finish_reason": "length", "message": {"content": "{"}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 10, "cost": 0.02}}
    client.app.state.llm_factory = lambda m: OpenRouterClient(
        m, transport=httpx.MockTransport(lambda r: httpx.Response(200, json=body)))
    base = f"/api/projects/{project}"
    client.put(f"{base}/brain", json={"enabled": True, "confirmation": "YES", "llm_budget": 5})
    assert "cut off" in client.post(f"{base}/turn", json={"message": "hi"}).json()["brain_error"]
    assert client.get(f"{base}/brain").json()["llm_spent"] == pytest.approx(0.02)
