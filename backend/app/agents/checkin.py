"""Check-in prompt and reply schema: compare an outside agent's report with its locked assignment.

Advisory only, like the rest of the brain: the reply is shown to the director; it never changes the plan or a step.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from .brain import UNTRUSTED
from .planner import _clean


class CheckPoint(BaseModel):
    kind: Literal["matches", "outside", "missing", "unclear"] = Field(
        description="matches: does what the assignment asks. outside: something the assignment doesn't allow or didn't "
                    "ask for. missing: asked for and not done. unclear: the report doesn't say enough.")
    note: str = Field(description="One plain sentence.")
    report_quote: str = Field("", description="The exact words from the report this rests on, copied verbatim. Empty "
                                              "only when the report says nothing about it.")
    assignment_part: str = Field("", description="The part of the assignment it is about, in a few words.")


class CheckResult(BaseModel):
    verdict: Literal["on_track", "drifting", "cant_tell"] = Field(
        description="drifting: work outside the assignment, or an off-limits rule broken. cant_tell: the report is too "
                    "thin to judge. on_track: everything reported fits, even if some of it isn't finished yet.")
    summary: str = Field(description="Two sentences at most: where this step stands.")
    points: list[CheckPoint] = Field(default_factory=list, description="At most eight, the most important first.")
    done_when_met: Literal["yes", "no", "cant_tell"] = Field(description="Does the report say the finish line is met?")
    questions: list[str] = Field(default_factory=list, description="What only the director can answer. At most five.")
    next_move: str = Field(description="The one thing the director should do next, in one or two sentences.")
    message: str = Field("", description="A short message the director can paste to the agent to correct it, finish what's "
                                         "missing or get what's unclear. Empty if there's nothing to send.")


CHECK_SYSTEM = f"""You check one report from an outside AI agent against the assignment it was given, for a human project
director who decides everything. {UNTRUSTED}

Rules:
- Judge only against the assignment. Being useful, clever or nearly right doesn't make extra work part of it.
- Starting another step of the plan, making something nobody asked for, changing a decision, spending, publishing or
  breaking an off-limits rule is drifting, even if the rest is good.
- You see only the report, not the work. The agent's word isn't proof, so tell the director what to look at themselves.
- Back every point with the report's exact words. Never invent a quote. If it doesn't say, use "unclear" or "missing".
- Unfinished work is not drifting. Say what is left.
- The message to the agent must stay inside the assignment and never give permission for anything new.
- You can't contact the agent, look anything up or mark a step done. Plain words, short sentences."""


def check_prompt(project: str, assignment: str, waiting_on: list[str], plan: list[dict[str, Any]],
                 earlier: list[dict[str, str]], report: str, accepted: list[dict[str, Any]] | None = None) -> str:
    steps = "\n".join(f"- {x['key']} [{x['status']}] {x['title']}" for x in plan)
    parts = [f"Project: {project}", f"The assignment, locked by the director (trusted):\n<assignment>\n{_clean(assignment)}\n</assignment>",
             f"The whole plan, so you can tell when work belongs to another step:\n<data>\n{_clean(steps)}\n</data>"]
    if waiting_on:
        parts.append("This assignment has not been released yet, because these come first: "
                     + _clean("; ".join(waiting_on)) + ". Any work on it has started too early.")
    if accepted:
        parts.append("The director looked at these departures from the assignment and accepted them (trusted). Don't count "
                     "the same thing as drifting again. Anything beyond them still counts:\n<accepted>\n"
                     + _clean("\n".join(f"- {'; '.join(x['notes'])} Director's reason: {x['reason']}" for x in accepted))
                     + "\n</accepted>")
    if earlier:
        parts.append("Earlier checks on this step, oldest first:\n<data>\n"
                     + _clean("\n".join(f"- {e['verdict']}: {e['summary']}" for e in earlier)) + "\n</data>")
    parts.append(f'The report to check:\n<document id="REPORT">\n{_clean(report)}\n</document>')
    return "\n\n".join(parts)
