"""Planner prompts and reply schemas: read documents in sections, suggest directions, draft a project plan.

Advisory only, like the rest of the brain: replies become a proposal the director reviews; nothing here changes a plan.
Documents are named D1, D2, ... in prompts; the service maps those back to real document ids and drops any others.
"""
from __future__ import annotations

import html
from typing import Any, Literal

from pydantic import BaseModel, Field

from .brain import MONEY_FIRST, OPTION_RULES, UNTRUSTED, SuggestedAnswer


# ------------------------------------------------------------------ replies
class Note(BaseModel):
    kind: Literal["want", "limit", "decision", "step", "recommendation", "fact", "risk"]
    text: str = Field(description="One or two plain sentences. Keep names, numbers and dates exact.")
    as_of: str = Field("", description="The date or year this information is from, if the text says. Otherwise empty.")


class SectionNotes(BaseModel):
    summary: str = Field(description="Two sentences: what this section covers.")
    owner_wants: bool = Field(False, description="True only if the text states what the owner of this project wants, "
                                                 "decided or requires. False for research, advice or market reports.")
    notes: list[Note] = Field(default_factory=list, description="At most 15 notes, the most useful for planning first.")


class MergedNote(Note):
    documents: list[str] = Field(default_factory=list, description="Ids of every document this comes from.")


class MergedNotes(BaseModel):
    notes: list[MergedNote] = Field(description="At most 40 notes. Merge repeats; keep every want, limit and decision, "
                                                "and keep disagreements as separate notes.")


class Position(BaseModel):
    document: str = Field(description="Document id, such as D2.")
    says: str


class Disagreement(BaseModel):
    topic: str
    positions: list[Position]


class Dated(BaseModel):
    text: str = Field(description="What looks out of date, and why.")
    documents: list[str] = Field(default_factory=list)


class Direction(BaseModel):
    title: str = Field(description="At most eight words.")
    summary: str = Field(description="Two or three sentences: what the project would be.")
    why: str = Field(description="What in the documents supports it.")
    tradeoffs: str = Field(description="What it costs, risks or gives up.")
    earns: str = Field("", description="How it would make money, roughly how soon, and what is still unproven. One or two "
                                       "sentences.")
    first_moves: list[str] = Field(default_factory=list, description="Two to four first steps.")
    documents: list[str] = Field(default_factory=list, description="Ids of the documents that support it.")


class Directions(BaseModel):
    directions: list[Direction] = Field(description="Two or three genuinely different directions.")
    recommended: int = Field(description="Position of the recommended direction, counting from 0.")
    why_recommended: str
    disagreements: list[Disagreement] = Field(default_factory=list)
    dated: list[Dated] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list, description="What was assumed because nobody said.")


class ProposedStep(BaseModel):
    title: str = Field(description="Starts with a verb. At most twelve words.")
    description: str = Field(description="What to do, in one to three plain sentences.")
    done_when: str = Field(description="How a person can check that it is finished.")
    deliverables: list[str] = Field(default_factory=list)
    owner: Literal["me", "pm_agent", "tool"] = Field(
        "me", description="me: the director decides or does it. tool: an outside AI tool or agent does it. "
                          "pm_agent: Co-PM reads, compares or writes it up.")
    priority: Literal["high", "normal", "low"] = "normal"
    generates: bool = Field(False, description="True if it makes the final work (whatever this project delivers), "
                                               "spends money, or does something that can't be undone, such as "
                                               "publishing, sending or deleting. False for deciding, planning, "
                                               "drafting and reviewing.")
    documents: list[str] = Field(default_factory=list, description="Ids of the documents this step comes from. Empty "
                                                                   "if it is your own suggestion.")
    asks: str = Field("", description="Only for a step with owner=me that is finished by the director deciding something, and "
                                      "that can be decided before the work starts: the one question to answer, in plain words. "
                                      "Otherwise empty.")
    options: list[SuggestedAnswer] = Field(default_factory=list, description="Suggested answers to `asks`. Empty without it.")
    recommended: int = Field(0, description="Position of the option you recommend, counting from 0.")


class ProposedStage(BaseModel):
    title: str
    description: str = ""
    before_checkpoint: str = Field("", description="Key of the checkpoint this stage must finish before, or empty if "
                                                   "it comes after the last one.")
    steps: list[ProposedStep]


class OpenQuestion(BaseModel):
    question: str
    why: str = Field(description="What depends on the answer.")
    options: list[SuggestedAnswer] = Field(default_factory=list, description="Two to four suggested answers.")
    recommended: int = Field(0, description="Position of the option you recommend, counting from 0.")
    documents: list[str] = Field(default_factory=list)


class PlanProposal(BaseModel):
    summary: str = Field(description="Three or four sentences: what this plan delivers and in what order.")
    earns: str = Field("", description="How this plan makes money: who pays for what, when the first income could come, and "
                                       "how the director will see it growing. Two sentences at most. Empty if neither the "
                                       "documents nor the director's answers support one.")
    stages: list[ProposedStage]
    questions: list[OpenQuestion] = Field(default_factory=list, description="Gaps and disagreements only the director "
                                                                            "can settle. At most ten.")
    assumptions: list[str] = Field(default_factory=list)
    not_placed: list[str] = Field(default_factory=list, description="Parts of an existing plan that didn't fit.")


# ------------------------------------------------------------------ prompts
READ_SYSTEM = f"""You take planning notes on one section of a document for a human project director. {UNTRUSTED}

Rules:
- Note what a planner needs: what the owner wants, limits, decisions, steps, recommendations, key facts and risks.
- Always note anything about making money: who pays, prices, sales, costs, and how long income took.
- Write "want", "limit" or "decision" only for what this project's owner said. A report's advice is "recommendation".
- Do not invent anything. If the section is irrelevant to planning, return few or no notes."""

MERGE_SYSTEM = f"""You condense planning notes taken from many documents so a planner can use them together. {UNTRUSTED}

Rules:
- Merge notes that say the same thing and list every document id they came from.
- Keep every want, limit and decision. Keep names, numbers and dates exact.
- When documents disagree, keep each side as its own note. Do not settle it and do not invent anything."""

DIRECTIONS_SYSTEM = f"""You help a human director choose what a project should be. The documents are mostly research and don't
settle it. Suggest two or three genuinely different directions and recommend one. {UNTRUSTED}

{MONEY_FIRST}

Rules:
- The director's own answers come first. Never suggest something that breaks a limit they gave.
- Base each direction on the documents and list their ids. You can't look anything up, so never claim more recent
  knowledge than the documents hold.
- Say plainly where documents disagree, and which information looks out of date compared with today's date.
- Recommend the direction with the best-supported route to growing income within 3 to 6 months, unless a limit rules it out.
- Popular is not the same as right for this director. Weigh cost, effort and risk too.
- Plain words, short sentences, no hype."""

DRAFT_SYSTEM = f"""You draft a project plan for a human director, who will edit it before anything starts. {UNTRUSTED}

{MONEY_FIRST}

Rules:
- Build the plan for this project, not a general one. Three to eight stages, usually three to seven steps in each.
- Decide before making. Everything that defines the work (goal, audience, style, limits, quality bar) comes before any
  step that makes the final work, spends money or can't be undone. No step with generates=true may come before the first checkpoint.
- Include steps that settle how the project makes money, test that real buyers will pay before the full amount is made, start
  selling as early as the checkpoints allow, and compare income month by month. If it isn't clear how it can make money, ask.
- Make a small sample and have the director review it before the full amount is made.
- Each step is one piece of work that one person or one AI agent can finish and someone else can check.
- Put stages in order. Set before_checkpoint using the listed checkpoints, in the order they are listed.
- Co-PM adds the fixed steps listed under each checkpoint itself. Don't repeat them.
- List the document ids each step comes from. Leave them out for steps you suggest yourself.
- Where documents disagree or something is missing, ask a question instead of picking an answer.
- Every question, and every step with asks, comes with suggested answers. Don't ask the same thing in both places.
{OPTION_RULES}
- You can't look anything up or act. Plain words, no jargon."""

KEEP_PLAN = """The director already has a plan, given in <existing_plan>. Break it into stages and steps.
- Keep its order, meaning and wording as closely as the format allows. Don't drop or merge its parts silently.
- If it has no steps for making money, add them as your own suggestions.
- Use the document id PLAN for every step that comes from it. A step you add yourself must not use PLAN.
- Anything in it that you couldn't turn into a step goes in not_placed."""


def _clean(text: str) -> str:
    """Untrusted text can't close the tag it sits in."""
    return text.replace("</", "< /")


def section_prompt(alias: str, name: str, part: int, parts: int, text: str) -> str:
    return (f'<document id="{alias}" name="{html.escape(name, quote=True)}" part="{part} of {parts}">\n{_clean(text)}\n'
            "</document>")


def notes_block(docs: list[dict[str, Any]]) -> str:
    """docs: [{alias, name, sections: [{part, parts, output}]}]"""
    out = []
    for d in docs:
        lines = []
        for sec in d["sections"]:
            o = sec["output"]
            lines.append(f"[part {sec['part']} of {sec['parts']}] {o.get('summary', '')}")
            lines += [f"- ({n['kind']}{', ' + n['as_of'] if n.get('as_of') else ''}) {n['text']}" for n in o.get("notes", [])]
        out.append(f'<document id="{d["alias"]}" name="{html.escape(d["name"], quote=True)}">\n'
                   + _clean("\n".join(lines)) + "\n</document>")
    return "Notes taken from the project's documents:\n" + ("\n".join(out) or "(no documents)")


def merged_block(groups: list[dict[str, Any]]) -> str:
    lines = [f"- ({n['kind']}{', ' + n['as_of'] if n.get('as_of') else ''}) [{', '.join(n.get('documents', []))}] {n['text']}"
             for g in groups for n in g.get("notes", [])]
    return ("Notes taken from the project's documents, condensed. Document ids are in square brackets:\n<data>\n"
            + _clean("\n".join(lines)) + "\n</data>")


ANSWER_LABELS = {"goal": "What they want", "budget": "Budget", "time": "Deadline or time available",
                 "limits": "Hard limits, things that must never happen"}


def answers_block(answers: dict[str, str]) -> str:
    given = [f"- {label}: {answers[k]}" for k, label in ANSWER_LABELS.items() if answers.get(k)]
    blank = [label for k, label in ANSWER_LABELS.items() if not answers.get(k)]
    return ("The director's own answers (trusted):\n" + ("\n".join(given) or "- none given")
            + (f"\nNot answered: {'; '.join(blank)}. Say what you assume." if blank else ""))


def decided_block(decided: list[str] | None) -> str:
    """What the director already answered, so it isn't asked again."""
    return ("The director has already settled these. Go by their answers and don't ask again:\n<data>\n"
            + _clean("\n".join(f"- {d}" for d in decided)) + "\n</data>\n\n") if decided else ""


def directions_prompt(project: str, today: str, answers: dict[str, str], notes: str, decided: list[str] | None = None) -> str:
    return f"Project: {project}\nToday: {today}\n\n{answers_block(answers)}\n\n{decided_block(decided)}{notes}"


def draft_prompt(project: str, today: str, answers: dict[str, str], checkpoints: list[dict[str, Any]], notes: str,
                 direction: dict[str, Any] | None = None, comment: str = "", existing_plan: str = "",
                 known: list[str] | None = None, decided: list[str] | None = None) -> str:
    cps = "\n".join(f"- {c['key']}: {c['title']}. {c['description']}"
                    + (f" Fixed steps: {'; '.join(c['fixed'])}." if c["fixed"] else "") for c in checkpoints) or "- none"
    parts = [f"Project: {project}\nToday: {today}", answers_block(answers), f"Checkpoints, in order:\n{cps}"]
    if direction:
        parts.append("The director chose this direction. Plan for it, not the others:\n"
                     + _clean(f"{direction['title']}\n{direction['summary']}\nHow it makes money: "
                              f"{direction.get('earns') or 'not worked out'}\nFirst moves: "
                              + "; ".join(direction.get("first_moves", []))))
    if comment:
        parts.append(f"The director adds (trusted): {comment}")
    if known:
        parts.append("Co-PM already lists these gaps and contradictions as steps. Don't ask about them again:\n<data>\n"
                     + _clean("\n".join(f"- {k}" for k in known)) + "\n</data>")
    if existing_plan:
        parts.append(f"{KEEP_PLAN}\n<document id=\"PLAN\">\n<existing_plan>\n{_clean(existing_plan)}\n</existing_plan>\n</document>")
    parts.append(decided_block(decided) + notes)
    return "\n\n".join(parts)
