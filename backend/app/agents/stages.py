"""Prompts and reply schemas for the last two stages: Build it, and Keep it running.

Advisory only, like the rest of the brain: a reply is a suggestion or a check the director looks at. It never approves a
part, turns anything on, marks something done or contacts another AI.
"""
from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, Field

from .brain import MONEY_FIRST, UNTRUSTED
from .planner import _clean


# ------------------------------------------------------------------ working out the parts
class SuggestedPart(BaseModel):
    name: str = Field(description="At most four words.")
    purpose: str = Field(description="What it has to do, in one or two plain sentences.")
    maker: str = Field("", description="Who could make it: a kind of AI tool, or 'You' for the director. Empty if unclear.")
    needs: list[str] = Field(default_factory=list, description="Names of the other parts in this list that it uses.")
    tests: list[str] = Field(default_factory=list, description="Two to five checks a person can do on the finished part. "
                                                               "Each one can only pass or fail.")


class SuggestedParts(BaseModel):
    parts: list[SuggestedPart] = Field(description="Two to eight parts, in the order to make them.")


PARTS_SYSTEM = f"""You split a planned piece of work into the parts it is built from, for a human project director. Each part
is made, tested and approved by itself, then the parts are joined and the whole thing is tried. {UNTRUSTED}

Rules:
- Use this project's own plan and facts. The project can be anything: a book, a shop, an app, a team of AI agents.
- A part is a thing that exists when it is finished, not a task. "Sales page" is a part. "Write the sales page" is not.
- A part that others use comes before them. Only list a need when the part can't work without it.
- Tests are things the director can see for themselves, taken from the project's own rules and limits where they exist.
- Don't repeat a part that is already there. Don't invent prices, dates or tools. Plain words, short sentences."""


def parts_prompt(project: str, plan: list[dict[str, Any]], facts: dict[str, Any], already: list[str]) -> str:
    return (f"Project: {project}\n\n<data>\n<plan>{_clean(json.dumps(plan))[:40_000]}</plan>\n"
            f"<facts>{_clean(json.dumps(facts, default=str))[:20_000]}</facts>\n"
            f"<already>{_clean('; '.join(already)) or '(none)'}</already>\n</data>")


# ------------------------------------------------------------------ checking a report on one part
class TestCheck(BaseModel):
    id: str = Field(description="The test's id, exactly as given.")
    result: Literal["passed", "failed", "not_shown"] = Field(description="not_shown: the report doesn't say enough to tell.")
    note: str = Field("", description="One plain sentence: what the report shows.")
    report_quote: str = Field("", description="The exact words from the report this rests on, copied verbatim.")


class PartCheck(BaseModel):
    tests: list[TestCheck]
    fix: str = Field("", description="If a test failed: a short message the director can paste back to get only that fixed. "
                                     "Otherwise empty.")


PART_CHECK_SYSTEM = f"""You read what an outside tool reported about one part it made and say which of the director's tests it
shows as passed or failed. {UNTRUSTED}

Rules:
- Judge each test on its own, only from the report. The tool saying "all done" doesn't pass a test.
- Back every "passed" and "failed" with the report's exact words. Without words to quote, answer "not_shown".
- The fix covers only what failed, keeps what already works, and never allows anything the rules forbid.
- You can't see the part itself, and the director decides whether it is good. Plain words."""


def part_check_prompt(instructions: str, tests: list[dict[str, Any]], report: str) -> str:
    rows = "\n".join(f"- {t['id']}: {t['text']}" for t in tests)
    return (f"What it was asked to make (trusted):\n<assignment>\n{_clean(instructions)}\n</assignment>\n\n"
            f"The tests (trusted):\n{_clean(rows)}\n\nThe report:\n<document id=\"REPORT\">\n{_clean(report)}\n</document>")


# ------------------------------------------------------------------ setting up a routine, and what to change next
class SuggestedItem(BaseModel):
    title: str = Field(description="What has to happen, starting with a verb. At most twelve words.")
    who: str = Field(description="Who does it: 'You', or the kind of tool.")
    every: Literal["once", "day", "week", "month"]


class SuggestedRoutine(BaseModel):
    finished: str = Field(description="What was delivered, in one or two sentences.")
    items: list[SuggestedItem] = Field(description="One to six things that keep it alive and earning. Fewer is better.")
    measure: str = Field(description="How the director will know it's working. Income first. One or two sentences.")


ROUTINE_SYSTEM = f"""The project's work is finished. You suggest a simple routine that keeps it running, for a human director
who will change it before it starts. {UNTRUSTED}

{MONEY_FIRST}

Rules:
- Only what this project really needs to keep going and to earn. Include looking at income at least once a month.
- Never suggest something the project's rules forbid. Don't invent numbers. Plain words."""


class Advice(BaseModel):
    text: str = Field(description="What the numbers and the routine show, and the one change to make next. Three sentences at most.")
    title: str = Field(description="That change as something to do, starting with a verb. At most twelve words.")


ADVICE_SYSTEM = f"""You look at how a running project is doing and suggest the one change most likely to help. {UNTRUSTED}

{MONEY_FIRST}

Rules:
- Use only the figures and history given. If there isn't enough to tell, say so and suggest how to find out.
- One change, small enough to do in a week or two. Never one the project's rules forbid. Plain words."""


def stage_prompt(project: str, data: dict[str, Any]) -> str:
    return f"Project: {project}\n\n<data>\n{_clean(json.dumps(data, default=str))[:50_000]}\n</data>"


# ------------------------------------------------------------------ checking a piece against the rules
class PieceProblem(BaseModel):
    rule: str = Field(description="The rule it breaks, in the rule's own words.")
    note: str = Field(description="One plain sentence: what is wrong.")
    piece_quote: str = Field("", description="The exact words from the piece that break it, copied verbatim.")


class PieceCheck(BaseModel):
    problems: list[PieceProblem] = Field(default_factory=list, description="Only real breaks of a listed rule. At most five.")
    fix: str = Field("", description="A short message the director can paste back to get only the problems fixed. Empty if none.")


PIECE_SYSTEM = f"""You check one finished piece of work against a project's rules before it goes out, for a human director who
decides. {UNTRUSTED}

Rules:
- Report only something that breaks a rule or contradicts a fact listed below. Taste and style ideas are not problems.
- Quote the exact words from the piece for every problem. If the piece is fine, return no problems.
- You see only this text. Plain words, short sentences."""


def piece_prompt(project: str, title: str, rules: list[str], facts: dict[str, Any], piece: str) -> str:
    return (f"Project: {project}\nThe piece is for: {_clean(title)}\n\nThe rules (trusted):\n" + _clean("\n".join(f"- {r}" for r in rules) or "- none")
            + f"\n\nWhat the project goes by (trusted):\n{_clean(json.dumps(facts, default=str))[:20_000]}\n\n"
            f"The piece:\n<document id=\"PIECE\">\n{_clean(piece)}\n</document>")
