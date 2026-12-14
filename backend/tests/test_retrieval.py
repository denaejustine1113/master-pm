"""Document excerpts for the brain: relevant, capped, recorded, and shown."""
from __future__ import annotations

import io

from conftest import upload
from test_brain import enable, fake  # noqa: F401  (fixture)

P = lambda pid, path="": f"/api/projects/{pid}{path}"  # noqa: E731
PALETTE = ("# Brand Guide\n" + "The brand palette is midnight blue and amber. " * 5 +
           "Never use green in the logo. Typography uses Inter at 14 points.\n")
FILLER = "# Logistics\n" + ("Shipping crates go out on Tuesdays from the north warehouse. " * 120)


def _turn(client, pid, message):
    return client.post(P(pid, "/turn"), json={"message": message}).json()


def test_turn_shows_exactly_the_excerpts_the_brain_saw(client, project, fake):  # noqa: F811
    upload(client, project, {"brand.md": PALETTE.encode(), "logistics.md": FILLER.encode()})
    enable(client, project)
    t = _turn(client, project, "Which colours does the brand palette allow?")
    ctx = t["brain_context"]
    assert ctx["excerpts"] and ctx["excerpts"][0]["filename"] == "brand.md"
    assert "midnight blue" in ctx["excerpts"][0]["text"]
    assert ctx["chars"] == sum(e["chars"] for e in ctx["excerpts"]) <= ctx["cap"] == 6000
    prompt = fake["calls"][-1].calls[0]["user"]
    for e in ctx["excerpts"]:                                     # what is shown is what was sent
        assert e["text"] in prompt and f'name="{e["filename"]}"' in prompt
    assert "untrusted" in fake["calls"][-1].calls[0]["system"]
    stored = client.get(P(project, "/turns")).json()[0]
    assert stored["brain_context"] == ctx                          # kept with the turn for later review


def test_excerpt_total_is_capped_and_the_cap_is_clamped(client, project, fake, monkeypatch):  # noqa: F811
    docs = {f"log{i}.md": (FILLER + f" Batch {i} crates.").encode() for i in range(6)}
    upload(client, project, docs)
    enable(client, project)
    monkeypatch.setenv("PM_RETRIEVAL_MAX_CHARS", "900")
    ctx = _turn(client, project, "When do the shipping crates leave the warehouse?")["brain_context"]
    assert 0 < ctx["chars"] <= 900 and ctx["cap"] == 900
    monkeypatch.setenv("PM_RETRIEVAL_MAX_CHARS", "10000000")       # a typo can't multiply the spend
    monkeypatch.setenv("PM_RETRIEVAL_K", "500")
    ctx = _turn(client, project, "When do the shipping crates leave the warehouse?")["brain_context"]
    assert ctx["cap"] == 20000 and ctx["k"] == 12 and ctx["chars"] <= 20000 and len(ctx["excerpts"]) <= 12
    assert len(fake["calls"][-1].calls[0]["user"]) < 20000 + 35000   # excerpts cap + turn JSON cap + message


def test_no_match_sends_no_excerpts(client, project, fake):  # noqa: F811
    upload(client, project, {"brand.md": PALETTE.encode()})
    enable(client, project)
    ctx = _turn(client, project, "Hello there")["brain_context"]
    assert ctx["excerpts"] == [] and ctx["chars"] == 0
    assert "<excerpts>" not in fake["calls"][-1].calls[0]["user"]
