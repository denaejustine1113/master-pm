"""Suggested answers: the prompt and reply schema for questions only the director can answer.

Advisory only. A suggestion is text the director can pick, change or ignore; nothing is answered for them.
"""
from __future__ import annotations

import html
import json
from typing import Any

from pydantic import BaseModel, Field

from .brain import MONEY_FIRST, OPTION_RULES, UNTRUSTED, SuggestedAnswer
from .planner import _clean, answers_block


class Answered(BaseModel):
    id: str = Field(description="The item's id, exactly as given.")
    question: str = Field("", description="The one question to put to the director, in plain words, ending in a question mark. "
                                          "Empty if a step is work to do, or can't be decided yet.")
    options: list[SuggestedAnswer] = Field(default_factory=list, description="Two to four. Empty if there is no question.")
    recommended: int = Field(0, description="Position of the option you recommend, counting from 0.")


class Answers(BaseModel):
    items: list[Answered]


SYSTEM = f"""You help a human project director answer questions about their project by suggesting answers to pick from. {UNTRUSTED}

{MONEY_FIRST}

Rules:
- Return every item once. For an item marked "question", keep its meaning and put it in plain words.
- An item marked "step" is a step of the director's plan. If it can only be finished by the director deciding something, and
  that can be decided today, write that one question. If it is work to do, or depends on results that don't exist yet, leave
  question and options empty.
{OPTION_RULES}"""


def prompt(project: str, answers: dict[str, str], about: dict[str, Any], decided: list[str], items: list[dict[str, str]],
           excerpts: list[dict[str, Any]]) -> str:
    rows = "\n".join(f'<item id="{x["id"]}" kind="{x["kind"]}">{_clean(x["text"])}</item>' for x in items)
    docs = "\n".join(f'<document name="{html.escape(e["filename"], quote=True)}">\n{_clean(e["text"])}\n</document>' for e in excerpts)
    return (f"Project: {project}\n\n{answers_block(answers)}\n\n<data>\n"
            f"<about>{_clean(json.dumps(about, default=str))[:8_000]}</about>\n"
            f"<already_decided>{_clean(json.dumps(decided))[:6_000]}</already_decided>\n"
            f"<items>\n{rows}\n</items>\n</data>\n\nFrom the project's own files:\n{docs or '(nothing relevant found)'}")
