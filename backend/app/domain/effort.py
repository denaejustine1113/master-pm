"""Effort-level & parallel-subagent (`ultracode:`-style) governance - platform policy, not pack data.

* Default: standard interactive mode at high effort.
* One hard decision: `ultrathink` (single turn, no subagents).
* `ultracode:` only as a single-task keyword, only for wide text-processing jobs,
  only after explicit confirmation, slice-tested first. Never session-wide.
* Forbidden for setup, small edits, co-authoring, gate reviews and anything that
  can spend money or dispatch externally.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

TaskKind = Literal["setup", "small_edit", "routine", "decision", "doc_reconciliation", "competing_options",
                   "bulk_compilation", "codebase_audit", "co_authoring", "gate_review", "paid_action",
                   "external_dispatch"]

APPROVED = {
    "doc_reconciliation": ("Large document reconciliation", "doc_count", 10),
    "competing_options": ("Competing options + adversarial critic (optional)", None, 0),
    "bulk_compilation": ("Bulk compilation + adversarial QA (highest ROI)", "item_count", 40),
    "codebase_audit": ("Large codebase / script audit", "files_touched", 20),
}
FORBIDDEN = {
    "setup": "workspace setup and starter contracts (poor token ROI, no mid-run steering)",
    "small_edit": "edits touching fewer than ~20 files",
    "co_authoring": "interactive co-authoring cannot be steered mid-run",
    "gate_review": "milestone gates always run in standard interactive mode",
    "paid_action": "paid endpoints never run inside an unattended swarm",
    "external_dispatch": "external dispatch stays behind manual approval",
}
SAFETY = ["Slice-test first (one representative slice) before the full run.",
          "Use a small workflow size during initial validation (workflowSizeGuideline: small).",
          "Watch live subagent token burn; save the proven run as a reusable workflow."]


class EffortRequest(BaseModel):
    kind: TaskKind
    description: str = ""
    doc_count: int = 0
    item_count: int = 0
    files_touched: int = 0
    slice_tested: bool = False
    slice_label: str = "the first slice"
    session_wide: bool = False


class EffortAdvice(BaseModel):
    mode: Literal["standard_high", "ultrathink", "ultracode_single_task"]
    allowed: bool = True
    keyword: str = ""
    requires_confirmation: bool = False
    slice_test_first: bool = False
    reasons: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)


def advise(req: EffortRequest) -> EffortAdvice:
    if req.session_wide:
        return EffortAdvice(mode="standard_high", allowed=False, reasons=[
            "Session-wide ultracode disables the large-workflow warning, the concurrent subagent cap and "
            "first-launch approval. It is never configured; propose a single-task keyword instead."])
    if req.kind in FORBIDDEN:
        return EffortAdvice(mode="standard_high", reasons=[f"Standard mode. ultracode is forbidden: {FORBIDDEN[req.kind]}."])
    if req.kind == "decision":
        return EffortAdvice(mode="ultrathink", reasons=["One hard decision: deeper single-turn reasoning, no subagents."])
    if req.kind in APPROVED:
        label, field, threshold = APPROVED[req.kind]
        if field and getattr(req, field) < threshold:
            return EffortAdvice(mode="standard_high", reasons=[
                f"Below the threshold for a parallel run ({field}={getattr(req, field)} < {threshold})."])
        if req.kind == "bulk_compilation" and not req.slice_tested:
            return EffortAdvice(mode="ultracode_single_task", requires_confirmation=True, slice_test_first=True,
                                keyword=f"ultracode: {req.description or label} - {req.slice_label} only (slice test)",
                                reasons=[label, "A slice test must pass before the full run."], recommendations=SAFETY)
        return EffortAdvice(mode="ultracode_single_task", requires_confirmation=True,
                            slice_test_first=req.kind == "bulk_compilation",
                            keyword=f"ultracode: {req.description or label}", reasons=[label], recommendations=SAFETY)
    return EffortAdvice(mode="standard_high", reasons=["Default: standard interactive mode at high effort."])


def step_effort_allowed(effort: str, kind: str, approval: str) -> str | None:
    """Returns a reason when a plan step may not carry this effort mode."""
    if effort == "ultracode_single_task" and (kind == "gate" or approval):
        return "ultracode is forbidden on gates and on steps that need approvals (paid or dispatching work)."
    return None
