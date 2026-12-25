"""The live Claude model list: refreshed from the provider, limited to what the account can use, never trusted blindly,
and never a reason to change a project's model without the director."""
from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest

from app import outbound
from app.agents import catalog
from app.agents.catalog import ModelListing
from app.agents.llm import Usage, estimate_cost
from conftest import signed_in

P = lambda pid, path="": f"/api/projects/{pid}{path}"  # noqa: E731


def row(mid: str, pin: float, pout: float, **extra) -> dict:
    return {"id": mid, "pricing": {"prompt": f"{pin / 1e6:.10f}", "completion": f"{pout / 1e6:.10f}", **extra}}


ROWS = [
    row("anthropic/claude-opus-5.7", 6, 30), row("anthropic/claude-opus-5.5", 4, 20),
    row("anthropic/claude-sonnet-5.6", 2, 10),
    row("anthropic/claude-haiku-5.5", 0.1, 0.5,
        overrides=[{"min_prompt_tokens": 100000, "prompt": "0.0000005", "completion": "0.0000025"}]),
    # never offered:
    row("anthropic/claude-opus-4.1", 15, 75), row("anthropic/claude-opus-5.7:batch", 3, 15),
    row("anthropic/claude-opus-5.7-fast", 12, 60), row("~anthropic/claude-opus-latest", 6, 30),
    row("openai/gpt-9", 1, 1), row("anthropic/claude-opus-5.8", 0, 0), {"id": "anthropic/claude-opus-5.9"},
]


@pytest.fixture()
def openrouter(monkeypatch):
    monkeypatch.setenv("PM_LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "placeholder")


def listing(rows=ROWS, status=200, seen=None) -> ModelListing:
    def handler(req: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(req)
        return httpx.Response(status, json={"data": rows})
    return ModelListing("openrouter", transport=httpx.MockTransport(handler))


def test_live_list_replaces_the_built_in_one(client, project, openrouter):
    seen = []
    assert catalog.refresh(client.app.state.db, listing(seen=seen))
    assert str(seen[0].url) == "https://openrouter.ai/api/v1/models/user"          # this account's list, not everyone's
    assert seen[0].method == "GET" and seen[0].headers["authorization"] == "Bearer placeholder" and not seen[0].content
    st = client.get(P(project, "/brain")).json()
    assert [m["id"] for m in st["models"]] == ["claude-opus-5-7", "claude-opus-5-5", "claude-sonnet-5-6", "claude-haiku-5-5"]
    assert st["models"][0]["input_per_mtok"] == 6.0 and st["models"][0]["output_per_mtok"] == 30.0
    assert st["models_source"]["live"] and st["models_source"]["provider"] == "openrouter"
    # a model this account can't use can't be picked, even though this version of the app knows it
    r = client.put(P(project, "/brain"), json={"enabled": False, "model": "claude-opus-5-6"})
    assert r.status_code == 422 and "isn't available" in r.json()["message"]


def test_newer_version_is_offered_but_only_the_director_switches(client, project, openrouter):
    catalog.refresh(client.app.state.db, listing())
    client.put(P(project, "/brain"), json={"enabled": True, "confirmation": "YES", "llm_budget": 5})
    st = client.get(P(project, "/brain")).json()
    assert st["model"] == "claude-opus-5-5" and st["upgrade"]["id"] == "claude-opus-5-7"      # offered, not applied
    assert client.put(P(project, "/brain"), json={"enabled": True, "model": "claude-opus-5-7"}).status_code == 428
    st = client.put(P(project, "/brain"), json={"enabled": True, "confirmation": "YES", "model": "claude-opus-5-7"}).json()
    assert st["model"] == "claude-opus-5-7" and st["upgrade"] is None and st["llm_budget"] == 5.0


def test_new_projects_start_on_the_newest_opus_the_account_can_use(client, openrouter):
    def model_of(name):
        return client.post("/api/projects", json={"name": name}).json()["settings"]["brain_model"]
    assert model_of("Before") == "claude-opus-5-5"
    catalog.refresh(client.app.state.db, listing())
    assert model_of("After") == "claude-opus-5-7"
    assert client.get(P("before", "/brain")).json()["model"] == "claude-opus-5-5"


def test_model_that_disappears_is_flagged_and_keeps_its_price(client, project, openrouter):
    catalog.refresh(client.app.state.db, listing([row("anthropic/claude-sonnet-5.6", 2, 10)]))
    st = client.get(P(project, "/brain")).json()
    assert st["model"] == "claude-opus-5-5" and st["model_available"] is False and st["upgrade"] is None
    assert catalog.price("claude-opus-5-5") == (4.0, 20.0)
    assert client.put(P(project, "/brain"), json={"enabled": False}).status_code == 200      # turning off always works


@pytest.mark.parametrize("bad", [listing(status=500), listing([]), listing([row("openai/gpt-9", 1, 1)])])
def test_a_failed_refresh_keeps_the_last_good_list(client, openrouter, bad):
    db = client.app.state.db
    assert not catalog.refresh(db, bad)
    assert catalog.usable().keys() == catalog.BUILT_IN.keys()
    assert catalog.refresh(db, listing()) and not catalog.refresh(db, bad)
    assert "claude-opus-5-7" in catalog.usable()


def test_list_survives_a_restart_but_not_a_provider_change(tmp_path, openrouter, monkeypatch):
    monkeypatch.setattr(catalog, "start", lambda db: None)
    c = signed_in(tmp_path / "home")
    catalog.refresh(c.app.state.db, listing())
    monkeypatch.setattr(catalog, "_live", None)
    signed_in(tmp_path / "home")
    assert "claude-opus-5-7" in catalog.usable()
    monkeypatch.setenv("PM_LLM_PROVIDER", "anthropic")
    signed_in(tmp_path / "home")
    assert catalog.usable().keys() == catalog.BUILT_IN.keys()


def test_kill_switch_stops_the_refresh(client, openrouter):
    seen = []
    client.put("/api/system/outbound", json={"blocked": True})
    assert not catalog.refresh(client.app.state.db, listing(seen=seen))
    with pytest.raises(outbound.OutboundBlocked):
        listing(seen=seen).fetch()
    assert seen == []


def test_no_background_refresh_without_a_key(client):
    assert catalog.start(client.app.state.db) is None


def test_anthropic_list_offers_only_models_with_a_known_price(client, monkeypatch):
    import anthropic

    class Stub:
        def __init__(self, **kw):
            ids = ("claude-opus-9", "claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-4-5-20251001")
            self.models = SimpleNamespace(list=lambda limit: [SimpleNamespace(id=i) for i in ids])

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(anthropic, "Anthropic", Stub)
    assert catalog.refresh(client.app.state.db)
    assert list(catalog.usable()) == ["claude-opus-5-6", "claude-sonnet-5-6"]


def test_long_prompts_use_the_long_prompt_price(client, openrouter):
    def check():
        assert estimate_cost("claude-haiku-5-5", 200_000, 1000) == round((50_000 * 0.10 + 1000 * 0.50) / 1e6, 6)
        assert estimate_cost("claude-haiku-5-5", 800_000, 1000) == round((200_000 * 0.50 + 1000 * 2.50) / 1e6, 6)
        assert Usage("claude-haiku-5-5", input_tokens=99_999).cost_usd == round(99_999 * 0.10 / 1e6, 6)
        assert Usage("claude-haiku-5-5", input_tokens=200_000).cost_usd == 0.1
    check()                                              # the built-in list
    catalog.refresh(client.app.state.db, listing())
    check()                                              # and the live one
