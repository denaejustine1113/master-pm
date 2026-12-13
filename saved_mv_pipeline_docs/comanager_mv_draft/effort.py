"""Effort-level & `ultracode` orchestration governance (System Prompt §2).

`advise()` turns a described task into an EffortAdvice. Rules:
  * default: standard interactive mode at `high` effort;
  * one hard architectural/creative decision: `ultrathink` (single turn, no subagents);
  * `ultracode:` only as a single-task keyword, only for the four approved wide
    text jobs, only after explicit confirmation, and slice-tested first;
  * session-wide ultracode is never allowed; forbidden on setup, small edits,
    co-authoring, gates 1-4 and anything that dispatches paid media calls.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from .models import EffortAdvice, EffortMode

TaskKind = Literal[
    "setup", "small_edit", "routine", "architecture_decision", "creative_decision",
    "doc_reconciliation", "competing_treatments", "prompt_compilation", "codebase_audit",
    "creative_alignment", "gate_review", "paid_render", "media_dispatch",
]

APPROVED_ULTRACODE = {
    "doc_reconciliation": "Large kickoff document reconciliation (10-30+ documents).",
    "competing_treatments": "Competing visual treatments + adversarial critic scored on the 9 invariants (optional).",
    "prompt_compilation": "Full-song shot prompt compilation + adversarial 9-invariant QA (highest ROI).",
    "codebase_audit": "Large codebase / script audit (only for a 20+ file software build).",
}
FORBIDDEN_ULTRACODE = {
    "setup": "PM setup: folders, starter JSON contracts (poor token ROI, no mid-run steering).",
    "small_edit": "Edits under ~20 files.",
    "creative_alignment": "Interactive co-authoring cannot be steered mid-run.",
    "gate_review": "Milestone Gates 1-4 always run in standard interactive mode.",
    "paid_render": "Never invoke paid image/video endpoints inside an unattended swarm.",
    "media_dispatch": "Media MCP dispatch stays behind manual approval.",
}
SAFETY_RECS = [
    "Slice-test first (e.g. Chorus 1 only) before the full song.",
    "Set workflowSizeGuideline to 'small' in /config during initial validation.",
    "Monitor live subagent token burn in /workflows; save the proven run as a reusable workflow command.",
]


class EffortRequest(BaseModel):
    kind: TaskKind
    description: str = ""
    doc_count: int = 0
    shot_count: int = 0
    files_touched: int = 0
    slice_tested: bool = False       # has a slice (e.g. Chorus 1) already passed?
    slice_label: str = "CHORUS_1"
    session_wide: bool = False       # someone asked for /effort ultracode or "ultracode": true


def advise(req: EffortRequest) -> EffortAdvice:
    if req.session_wide:
        return EffortAdvice(
            mode=EffortMode.STANDARD_HIGH, allowed=False,
            reasons=["Session-wide ultracode (/effort ultracode or \"ultracode\": true) disables the Large Workflow "
                     "warning, the concurrent subagent cap and first-launch approval. Never configured."],
            recommendations=["Propose ultracode only as a single-task keyword and wait for explicit confirmation."])

    if req.kind in FORBIDDEN_ULTRACODE:
        return EffortAdvice(mode=EffortMode.STANDARD_HIGH, reasons=[
            f"Standard interactive mode at high effort. ultracode is forbidden here: {FORBIDDEN_ULTRACODE[req.kind]}"])

    if req.kind in ("architecture_decision", "creative_decision"):
        return EffortAdvice(mode=EffortMode.ULTRATHINK, reasons=[
            "A single deep decision: use ultrathink (or one-turn xhigh/max effort) without spawning subagents."])

    if req.kind in APPROVED_ULTRACODE:
        too_small = ((req.kind == "doc_reconciliation" and req.doc_count < 10)
                     or (req.kind == "prompt_compilation" and req.shot_count < 40)
                     or (req.kind == "codebase_audit" and req.files_touched < 20))
        if too_small:
            return EffortAdvice(mode=EffortMode.STANDARD_HIGH, reasons=[
                f"Below the ultracode threshold for {req.kind} (docs={req.doc_count}, shots={req.shot_count}, "
                f"files={req.files_touched}); run it in standard mode."])
        if req.kind == "prompt_compilation" and not req.slice_tested:
            kw = f"ultracode: compile and adversarially audit prompts for {req.slice_label} only (slice test)"
            return EffortAdvice(mode=EffortMode.ULTRACODE_SINGLE_TASK, keyword=kw, requires_confirmation=True,
                                slice_test_first=True,
                                reasons=[APPROVED_ULTRACODE[req.kind], "Slice test required before the full song."],
                                recommendations=SAFETY_RECS)
        subject = req.description or APPROVED_ULTRACODE[req.kind]
        return EffortAdvice(mode=EffortMode.ULTRACODE_SINGLE_TASK, keyword=f"ultracode: {subject}",
                            requires_confirmation=True, slice_test_first=req.kind == "prompt_compilation",
                            reasons=[APPROVED_ULTRACODE[req.kind]], recommendations=SAFETY_RECS)

    return EffortAdvice(mode=EffortMode.STANDARD_HIGH, reasons=["Default: standard interactive mode at high effort."])
