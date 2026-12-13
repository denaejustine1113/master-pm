"""The master project as plan templates the co-manager walks you through.

These templates encode the project docs' Stages 0-6 and the persona-ops loop
using CONTEXT-CENTRIC agent boundaries (see docs/SPEC.md section 1.3):

  showrunner  = Showrunner/Screenwriter + Cinematographer merged: both write the
                same artifact (the shot list), so splitting them is a telephone game.
  continuity  = Asset & Continuity Manager is SHARED STATE (Visual Bible store)
                plus an identity-lock worker, not a conversational agent.
  compiler    = Engine Dialect Compiler + Budget Router: mostly deterministic code.
  verifier    = blackbox Generator-Verifier at the clip interface.
  director    = you (UserProxy).
"""
from __future__ import annotations

from .plan import Plan

MUSIC_VIDEO_TEMPLATE = """\
- intake: Standardise master audio | Export 48 kHz/24-bit WAV aligned to Bar 1 Frame 0; reject MP3 for timing
parallel:
  - intake: 5-stem separation | htdemucs; print 100% dry lead vocal for lip-sync
  - intake: MIR extraction | BPM, downbeats, sections, spectral-flux onsets, energy curve
  - intake: Import ShotCaller cards | Card time spans = word windows (primary for lip-sync); see docs/DIRECTOR_RULES.md
- showrunner: Treatment via conceptual blending | Global visual spine + section motifs; never literal lyric-to-video
- director: Review treatment | Approve spine, motifs, mood refs [approve]
- continuity: Lock Visual Bible | Turnarounds, wardrobe, Kelvin lighting token, seed registry, banned list, asymmetric QC marker
- director: Approve identity lock | Character sheet + LoRA/ref test stills [approve]
- showrunner: Frame-quantised shot list | Canonical Shot JSON; one action + one camera move per 2-6 s beat
- verifier: Storyboard verification | Keyframes vs Bible: CIDS, wardrobe, continuity, beat grid
- director: Approve storyboard + budget ceiling | Per-song credit cap and lane split [approve]
parallel:
  - compiler: Lane A/B/C dialect compile | Engine-specific prompt syntax; never re-describe locked visuals in I2V
  - compiler: Draft renders at 480p/720p | Cheap validation before any upscale
- verifier: Closed-loop QC per shot | Max 3 attempts; CIDS < 0.50 => re-prompt; escalate on cap
if any shot escalated:
  - director: Resolve escalated shots | Re-scope, swap lane, or accept with note [approve]
- compiler: Final renders + upscale | Only QC-passed drafts [approve]
- assembler: Stem-guided assembly | Beat-locked edit, grade, handles, platform cuts (16:9, 9:16)
- verifier: Full-res QC + compliance | C2PA, disclosure, likeness, audio sync
- director: Final cut sign-off [approve]
"""

PERSONA_RELEASE_TEMPLATE = """\
parallel:
  - researcher: Cross-platform trend scan | Return <=100-token summaries per platform
  - researcher: Comment + DM digest | Subagent summarises >1k-token threads to 50-100 tokens
- showrunner: Hook + caption variants | 3 hooks per platform, first 1.5 s, persona voice
- verifier: Brand-voice + compliance pre-check | Hard: AI label, C2PA, paid tag; Soft: cadence, voice
- director: Choose variants + schedule [approve]
- publisher: Schedule cross-platform release saga | Reversible steps first; publish last [approve]
- community: Post-launch engagement window | RAG persona memory; DMs with offers or minors => human
"""


def music_video_plan(song_title: str) -> Plan:
    return Plan.parse(f"Produce music video: {song_title}", MUSIC_VIDEO_TEMPLATE)


def persona_release_plan(asset: str) -> Plan:
    return Plan.parse(f"Release persona content: {asset}", PERSONA_RELEASE_TEMPLATE)


def plan_to_graph(plan: Plan, api) -> dict[str, str]:
    """Compile an approved Plan into the Manager's task graph via the Manager
    API (so every mutation is cycle-checked and audited). `agent_name` becomes
    the required capability; `director` steps are human tasks; steps under an
    `if` carry their condition in `details` for the Orchestrator to resolve.
    Returns {plan_step_id: task_id}."""
    from .plan import Branch, Parallel, PlanStep

    if not plan.approved:
        raise ValueError("compile only director-approved plans")
    ids: dict[str, str] = {}

    def make(step: PlanStep, deps: list[str], condition: str | None) -> str:
        details = (f"[if {condition}] " if condition else "") + step.details
        tid = api.call("create_task", title=step.title, details=details, required_caps=[step.agent_name],
                       depends_on=deps,
                       irreversibility="always" if step.approve_after else "never").data
        ids[step.id] = tid
        return tid

    def walk(nodes, deps: list[str], condition: str | None = None) -> list[str]:
        for n in nodes:
            if isinstance(n, PlanStep):
                deps = [make(n, deps, condition)]
            elif isinstance(n, Parallel):
                deps = [t for b in n.branches for t in walk([b], deps, condition)]
            elif isinstance(n, Branch):
                ends = walk(n.then, deps, n.condition) + walk(n.otherwise, deps, f"not ({n.condition})")
                deps = ends or deps
        return deps

    walk(plan.steps, [])
    return ids
