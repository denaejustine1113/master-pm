"""Deployable autonomous team (Agyn pattern) with media-domain tools.

Four roles, distinct identities, hub-and-spoke only:
  Manager    FRONTIER  owns `manage`; the ONLY coordination channel
  Researcher FRONTIER  trends, refs, cinematography RAG, comment summaries
  Engineer   FAST      compiles shot specs to engine dialect, renders, assembles
  Reviewer   FAST first pass -> FRONTIER on borderline; MUST approve deliverables

There is no peer-to-peer messaging: workers return results to the Manager via
`finish`, or ask it something via `send_message`; these are separate tools so a
question can never be mistaken for a completed deliverable.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable

from .agents.base import AugmentedPromptAgent, EvaluationAgent, RubricItem
from .events import Event, EventLog, T
from .guard import ActionGuard, Decision
from .llm import LLMClient, Tier
from .runtime import redirect_large_output


@dataclass
class Tool:
    name: str
    fn: Callable[..., Any]
    description: str
    gpu_gb: float = 0.0


@dataclass
class RoleSpec:
    name: str
    tier: Tier
    persona: str
    tools: list[str]


ROLES = {
    "manager": RoleSpec("manager", Tier.FRONTIER,
                        "You are the Manager. You coordinate exclusively through the `manage` tool. "
                        "You never produce creative artifacts yourself.", ["manage"]),
    "researcher": RoleSpec("researcher", Tier.FRONTIER,
                           "You are the Researcher. You return compact, cited findings (<=100 tokens per "
                           "finding) - never raw dumps.",
                           ["trend.search", "rag.search", "comments.summarize", "audio.analyze_beats"]),
    "engineer": RoleSpec("engineer", Tier.FAST,
                         "You are the Engineer. Automation-first: write the spec, run the tool, return the "
                         "artifact path. One action and one camera move per shot.",
                         ["render.draft", "render.final", "audio.separate_stems", "audio.align_lyrics",
                          "fs.write_incoming", "post.assemble"]),
    "reviewer": RoleSpec("reviewer", Tier.FAST,
                         "You are the Reviewer. You approve or reject with per-criterion reasons. You cannot "
                         "edit artifacts.", ["qc.score_identity", "qc.score_style", "fs.read"]),
}


class TeamMember:
    def __init__(self, spec: RoleSpec, llm: LLMClient, tools: dict[str, Tool], guard: ActionGuard) -> None:
        self.spec, self.guard = spec, guard
        self.agent = AugmentedPromptAgent(llm, spec.persona, spec.name, spec.tier)
        self.tools = {n: tools[n] for n in spec.tools if n in tools}
        self.outbox: list[dict[str, Any]] = []

    def use(self, tool: str, **args: Any) -> Any:
        if tool not in self.tools:
            raise PermissionError(f"{self.spec.name} is not provisioned with {tool}")
        g = self.guard.check(self.spec.name, tool, args)
        if g.decision is Decision.DENY:
            raise PermissionError(g.reason)
        if g.decision is Decision.HUMAN:
            return {"status": "awaiting_approval", "card": g.approval_card}
        out = self.tools[tool].fn(**args)
        return redirect_large_output(out) if isinstance(out, str) else out

    # the two separated exits
    def send_message(self, body: str) -> None:
        self.outbox.append({"type": "question", "from": self.spec.name, "body": body})

    def finish(self, task_id: str, artifact_ids: list[str], summary: str) -> dict[str, Any]:
        msg = {"type": "finish", "from": self.spec.name, "task_id": task_id, "artifact_ids": artifact_ids,
               "summary": summary[:600]}
        self.outbox.append(msg)
        return msg


class Team:
    """Bounded autonomous workflow: Engineer produces, Reviewer must approve,
    Manager accepts. Publishes TASK_COMPLETED / TASK_FAILED for the POSG loop."""

    def __init__(self, llm: LLMClient, tools: dict[str, Tool], guard: ActionGuard, log: EventLog,
                 correlation_id: str, review_rubric: list[RubricItem]) -> None:
        self.members = {n: TeamMember(s, llm, tools, guard) for n, s in ROLES.items()}
        self.reviewer = EvaluationAgent(llm, ROLES["reviewer"].persona, review_rubric, "reviewer", Tier.FRONTIER)
        self.log, self.cid = log, correlation_id

    def manage(self, task_id: str, role: str, instruction: str,
               produce: Callable[[TeamMember, str], tuple[str, str]]) -> dict[str, Any]:
        """The Manager's single coordination tool. `produce` returns (artifact_id, artifact_text)."""
        worker = self.members[role]
        artifact_id, text = produce(worker, instruction)
        verdict = self.reviewer.judge(text, instruction)
        if verdict.passed:
            worker.finish(task_id, [artifact_id], f"approved score={verdict.score:.2f}")
            self.log.publish(Event(T.TASK_COMPLETED, {"task_id": task_id, "artifact_ids": [artifact_id],
                                                      "review": verdict.score}, f"team.{role}", self.cid))
            return {"accepted": True, "artifact_id": artifact_id, "score": verdict.score}
        self.log.publish(Event(T.TASK_FAILED, {"task_id": task_id, "failing": verdict.failing(),
                                               "feedback": verdict.feedback}, f"team.{role}", self.cid))
        return {"accepted": False, "failing": verdict.failing()}


# Media-domain rubric primitives (deterministic where possible) ------------- #
def cids_check(min_cids: float = 0.50) -> RubricItem:
    """ArcFace CIDS gate from the project docs: below 0.50 triggers re-prompt."""
    def chk(a: str) -> tuple[bool, str]:
        try:
            v = float(json.loads(a)["qc"]["cids"])
        except (KeyError, ValueError, TypeError):
            return False, "no CIDS score in manifest"
        return v >= min_cids, f"CIDS {v:.3f} (min {min_cids})"
    return RubricItem("identity_cids", "ArcFace identity similarity to locked reference", 3.0, True, chk)


def one_action_one_move() -> RubricItem:
    def chk(a: str) -> tuple[bool, str]:
        try:
            s = json.loads(a)["shot"]
        except (KeyError, ValueError, TypeError):
            return False, "no shot spec"
        n_act, n_cam = len(s.get("actions", [])), len(s.get("camera_moves", []))
        return n_act <= 1 and n_cam <= 1, f"{n_act} actions, {n_cam} camera moves"
    return RubricItem("one_action_one_move", "<=1 primary action and <=1 camera move per shot", 2.0, True, chk)


def beat_alignment(max_offset_ms: float = 42.0) -> RubricItem:
    """One frame at 24 fps ~= 42 ms."""
    def chk(a: str) -> tuple[bool, str]:
        try:
            off = abs(float(json.loads(a)["qc"]["cut_offset_ms"]))
        except (KeyError, ValueError, TypeError):
            return False, "no beat offset"
        return off <= max_offset_ms, f"cut offset {off:.0f} ms"
    return RubricItem("beat_alignment", "Cut lands within one frame of the beat grid", 2.0, False, chk)


def asymmetric_marker() -> RubricItem:
    return RubricItem("asymmetric_marker", "The character's asymmetric QC marker (e.g. left-ear hoop) is "
                      "visible and on the correct side", 1.0, False)
