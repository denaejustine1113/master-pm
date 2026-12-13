"""Master Execution Plan: baseline (System Prompt §5-6), tailoring, co-authoring.

`draft_plan()` adapts the baseline using the kickoff synthesis (Mode A/B, missing
inputs, contradictions, deprecated APIs). Co-authoring operations edit, cut,
reorder, add and lock steps. Gates and invariant-mandated steps cannot be cut;
after Milestone 1 lock, every change is an amendment with a reason.
"""
from __future__ import annotations

from .models import EffortMode, MasterPlan, Mode, Owner, PlanStep, Synthesis, now_iso

S, U, X = EffortMode.STANDARD_HIGH, EffortMode.ULTRATHINK, EffortMode.ULTRACODE_SINGLE_TASK
ME, PM, TOOL = Owner.ME, Owner.PM_AGENT, Owner.AUTOMATED_TOOL


def _baseline(mode: Mode) -> list[PlanStep]:
    if mode == Mode.LYRICS_ONLY:
        b0_deliv = ["Lyrical stanzas parsed into Intro / Verse / Pre-Chorus / Chorus / Bridge / Outro blocks",
                    "Genre-calibrated provisional BPM and bar counts (3-8 s beat blocks per couplet)",
                    "All boundaries quantized to 1/24 s and tagged PROVISIONAL_PRE_MASTER"]
        b0_desc = "Mode A (lyrics-only) fallback: provisional timing that snaps to the real grid once master.wav arrives."
    else:
        b0_deliv = ["master.wav standardized to 48 kHz / 24-bit, aligned to Bar 1, Frame 0",
                    "5 Bar-1-aligned stems via htdemucs: drums, bass, stem_vocal_dry, stem_vocal_bg, other",
                    "Structure segmentation (SongFormer / allin1)",
                    "BPM, beat and downbeat grid (librosa / madmom) - signal-level, never LLM timestamps",
                    "Word timestamps (Whisper on the dry vocal) + LLM verification against ground-truth lyrics",
                    "Every boundary quantized to 1/24 s",
                    "Multimodal emotional listening profile (Gemini) - semantic only, not timing"]
        b0_desc = "Mode B (audio-anchored): signal-level MIR on the mastered WAV."
    return [
        PlanStep(step_id="A1", part="A", title="Constitution, playbooks & living state files",
                 description="Split the constitution from the playbooks and stand up the living JSON state.",
                 deliverables=["00_MASTER_RULES.md", "01_MODEL_ROUTING_AND_DIALECTS.md", "project_bible.json",
                               "shot_list.json", "/assets/ (audio_48k, stems, turnarounds, drafts_480p, finals_4k)"],
                 owner=PM, effort=S, ultracode_note="Forbidden: PM setup.", mandatory=True),
        PlanStep(step_id="A2", part="A", title="Convert pipeline stages into reusable skills / saved workflows",
                 description="Run each stage interactively until sharp, then lock it via /skill-creator (or a saved "
                             "/workflows script for validated ultracode text-compilation runs).",
                 deliverables=["Audio & MIR Prep skill", "Conceptual-Blending Showrunner skill",
                               "Turnaround & Identity Locker skill", "Cinematographer & Engine Dialect Compiler skill",
                               "Draft Executor & Multimodal Verifier skill"],
                 owner=PM, effort=S, depends_on=["A1"],
                 ultracode_note="Only the Dialect Compiler skill is ultracode-eligible (40+ shots, after a slice test)."),
        PlanStep(step_id="A3", part="A", title="Wire non-overlapping media & tracking connectors",
                 description="Connect only distinct-purpose connectors: generation (fal.ai, Runway, Wireflow, "
                             "Higgsfield, ComfyUI MCP) and assembly/tracking (Shotstack, Notion, Linear or GitHub) "
                             "to sync shot statuses.",
                 deliverables=["Connector registry with purpose + paid flag", "Paid connectors set to manual approval",
                               "Shot status sync target chosen"],
                 owner=ME, effort=S, depends_on=["A1"], approval_gate="YES per connector that can spend"),
        PlanStep(step_id="A4", part="A", title="Human-in-the-loop credit circuit breakers & four gates",
                 description="Read-only auto-allowed; paid generation, API dispatch and destructive writes need an "
                             "explicit YES after engine, parameters and estimated cost are shown.",
                 deliverables=["Action approval queue", "Per-song budget ceiling", "Retry cap (2-3 per shot)",
                               "Gates 1-4 configured"],
                 owner=PM, effort=S, depends_on=["A1"], mandatory=True),
        PlanStep(step_id="A5", part="A", title="Graduate-as-you-repeat rollout",
                 description="Start interactive (PM + local scripts + gated MCPs + selective ultracode) -> move "
                             "deterministic plumbing (stem splitting, batch dispatch, approval galleries) to n8n -> "
                             "code-first state machines only if this becomes a multi-user product.",
                 deliverables=["Graduation checklist per skill"], owner=ME, effort=S, priority="low",
                 depends_on=["A2"]),
        PlanStep(step_id="B0", part="B", title="Stage 0 - Input ingestion, audio prep & MIR", description=b0_desc,
                 deliverables=b0_deliv, owner=TOOL, effort=S, depends_on=["A1"], mandatory=True,
                 notes="Mode B blocked until a 48 kHz WAV exists (invariant 4)." if mode != Mode.LYRICS_ONLY else ""),
        PlanStep(step_id="B1", part="B", title="Stage 1 - Creative direction & human-film grounding",
                 description="Non-literal Global Bridge (B_g), compatible Local Section Bridges (b_l), repeating chorus "
                             "motif, stem-to-visual behavioral map; ground camera grammar in film-technique libraries "
                             "(Melies / CineTechBench) or 2-FPS reverse prompting of reference videos.",
                 deliverables=["B_g (one sentence)", "b_l per section", "Chorus motif token",
                               "Stem map: drums->cuts, vocal->hero close-ups, bass->camera travel, pads->lighting"],
                 owner=PM, effort=U, depends_on=["B0"], approval_gate="G1",
                 ultracode_note="Optional single-task ultracode: competing treatments + adversarial critic, "
                                "only with explicit confirmation."),
        PlanStep(step_id="G1", part="GATE", title="Gate 1 - Treatment spine, section motifs & quantized beat grid lock",
                 owner=ME, effort=S, depends_on=["B1"], approval_gate="G1", mandatory=True,
                 ultracode_note="Forbidden: gates run in standard interactive mode."),
        PlanStep(step_id="B2", part="B", title="Stage 2 - State machine & canonical JSON contract",
                 description="Populate project_bible.json and shot_list.json with exact shot IDs, quantized timecodes, "
                             "handle frames, lane assignments, bound references, physical blocking and seeds.",
                 deliverables=["project_bible.json (complete)", "shot_list.json (canonical schema)"],
                 owner=PM, effort=S, depends_on=["G1"]),
        PlanStep(step_id="B3", part="B", title="Stage 3 - Identity locking & storyboard verification",
                 description="3/4-view character turnaround sheets + asymmetric QC marker + location plates; lock "
                             "lighting Kelvin tokens and aspect ratio; configure LoRA / Soul ID / Kling Elements / "
                             "@Reference slots. Crop single views before any I2V.",
                 deliverables=["Turnaround sheet per character", "Asymmetric QC marker", "Location plates",
                               "Lighting token + aspect ratio", "Reference slot bindings"],
                 owner=ME, effort=S, depends_on=["B2"], approval_gate="YES per paid image call"),
        PlanStep(step_id="G2", part="GATE", title="Gate 2 - Character turnaround & lighting / aspect ratio lock",
                 owner=ME, effort=S, depends_on=["B3"], approval_gate="G2", mandatory=True,
                 ultracode_note="Forbidden: gates run in standard interactive mode."),
        PlanStep(step_id="B4", part="B", title="Stage 4 - Cinematography grammar, pacing & dialect compilation",
                 description="Map BPM/bars to durations (verse 3.5-8 s, chorus 1.5-3 s, drops 0.5-1.5 s), inject "
                             "optical mechanics (dolly vs zoom vs dolly zoom, 3-phase speed ramps, whip-pan direction "
                             "matching, hard match cuts vs morphs), compile each shot into its engine dialect and run "
                             "the adversarial 9-invariant audit.",
                 deliverables=["Compiled prompts per shot", "9-invariant audit report"], owner=PM, effort=X,
                 depends_on=["G2"],
                 ultracode_note="Prime ultracode stage: slice-test Chorus 1 first, explicit confirmation required, "
                                "never touches paid endpoints."),
        PlanStep(step_id="B5a", part="B", title="Stage 5a - Chorus draft stress test (480p/720p)",
                 description="Route the chorus slice across Lanes A/B/C at draft tier; full-size QC against the "
                             "turnaround (asymmetric marker); re-roll drift, rewrite only the failed instruction.",
                 deliverables=["30 s / 4-bar chorus draft", "QC records per shot"], owner=PM, effort=S,
                 depends_on=["B4"], approval_gate="YES per paid call",
                 ultracode_note="Forbidden: paid renders stay behind manual approval."),
        PlanStep(step_id="G3", part="GATE", title="Gate 3 - 30-second / 4-bar chorus draft proof",
                 owner=ME, effort=S, depends_on=["B5a"], approval_gate="G3", mandatory=True,
                 ultracode_note="Forbidden: gates run in standard interactive mode."),
        PlanStep(step_id="G4", part="GATE", title="Gate 4 - Full-song 1080p/4K batch render budget approval",
                 owner=ME, effort=S, depends_on=["G3"], approval_gate="G4", mandatory=True,
                 ultracode_note="Forbidden: gates run in standard interactive mode."),
        PlanStep(step_id="B5b", part="B", title="Stage 5b - Full-song final renders",
                 description="Final 1080p/4K renders per approved batch; same QC loop and retry cap.",
                 deliverables=["Approved finals per shot (APPROVED_1080P / APPROVED_4K)"], owner=PM, effort=S,
                 depends_on=["G4"], approval_gate="YES per paid call", mandatory=True,
                 ultracode_note="Forbidden: paid renders stay behind manual approval."),
        PlanStep(step_id="B6", part="B", title="Stage 6 - Stem-guided NLE assembly, finishing & compliance",
                 description="master.wav + muted drum/vocal guide stems in Resolve or Premiere; cut to downbeats using "
                             "handles; one LUT plus uniform overlays; swap back to clean master audio; check sync on "
                             "headphones and a phone speaker; IP training-clause audit; YouTube and EU AI Act "
                             "Article 50 disclosures.",
                 deliverables=["Final cut", "Dual-device sync QA", "IP training-clause audit", "AI disclosures"],
                 owner=ME, effort=S, depends_on=["B5b"]),
    ]


def draft_plan(synthesis: Synthesis | None, mode: Mode | None = None) -> MasterPlan:
    mode = mode or (synthesis.mode if synthesis else Mode.UNDETERMINED)
    steps = _baseline(mode)
    if synthesis:
        extra: list[PlanStep] = []
        if synthesis.ultracode_recommended:
            extra.append(PlanStep(
                step_id="X0", part="CUSTOM", title="Optional: single-task ultracode read-and-reconcile pass",
                description="10+ long documents uploaded. Run `ultracode: cross-check all kickoff documents for "
                            "requirements, contradictions and deprecated APIs` only after you confirm.",
                owner=ME, effort=X, priority="low"))
        for i, item in enumerate(synthesis.missing_inputs, 1):
            extra.append(PlanStep(step_id=f"X{i}", part="CUSTOM", title=f"Provide: {item}", owner=ME, effort=S,
                                  priority="high", deliverables=[item]))
        if synthesis.contradictions:
            extra.append(PlanStep(
                step_id=f"X{len(synthesis.missing_inputs) + 1}", part="CUSTOM",
                title="Resolve document contradictions", owner=ME, effort=S, priority="high",
                deliverables=[c.topic for c in synthesis.contradictions],
                description="; ".join(f"{c.topic}: {c.values}" for c in synthesis.contradictions)))
        if synthesis.deprecated_apis:
            for s in steps:
                if s.step_id in ("A3", "B4"):
                    s.notes = (s.notes + " Documents mention deprecated APIs; routing excludes them (invariant 8).").strip()
        idx = next(i for i, s in enumerate(steps) if s.step_id == "B0")
        steps[idx:idx] = extra
        for s in steps:
            if s.step_id == "B0":
                s.depends_on = sorted(set(s.depends_on + [e.step_id for e in extra if e.priority == "high"]))
    return MasterPlan(mode=mode, steps=steps)


class PlanError(ValueError):
    pass


EDITABLE = {"title", "description", "deliverables", "owner", "priority", "notes", "status", "effort", "depends_on"}


def _guard_locked(plan: MasterPlan, reason: str | None, what: str) -> None:
    if plan.locked:
        if not (reason and reason.strip()):
            raise PlanError("The plan is locked (Milestone 1). Changes need an amendment reason.")
        plan.amendments.append({"at": now_iso(), "change": what, "reason": reason})
        plan.version += 1


def _step(plan: MasterPlan, step_id: str) -> PlanStep:
    for s in plan.steps:
        if s.step_id == step_id:
            return s
    raise PlanError(f"No step {step_id}.")


def update_step(plan: MasterPlan, step_id: str, changes: dict, reason: str | None = None) -> PlanStep:
    s = _step(plan, step_id)
    bad = set(changes) - EDITABLE
    if bad:
        raise PlanError(f"Not editable: {sorted(bad)}")
    if changes.get("status") == "cut":
        raise PlanError("Use cut_step to cut a step.")
    if "effort" in changes and EffortMode(changes["effort"]) == X and (
            s.part == "GATE" or s.approval_gate.startswith("YES") or s.step_id in ("A1", "A3", "A4", "B1")):
        raise PlanError("ultracode is forbidden on gates, paid steps, setup and co-authoring.")
    _guard_locked(plan, reason, f"update {step_id}: {sorted(changes)}")
    for k, v in changes.items():
        setattr(s, k, v if k not in ("owner", "effort") else (Owner(v) if k == "owner" else EffortMode(v)))
    return s


def cut_step(plan: MasterPlan, step_id: str, reason: str | None = None) -> PlanStep:
    s = _step(plan, step_id)
    if s.mandatory:
        raise PlanError(f"{step_id} is mandatory (gate or invariant-required) and cannot be cut.")
    _guard_locked(plan, reason, f"cut {step_id}")
    s.status = "cut"
    return s


def add_step(plan: MasterPlan, step: PlanStep, after: str | None = None, reason: str | None = None) -> PlanStep:
    if any(s.step_id == step.step_id for s in plan.steps):
        raise PlanError(f"{step.step_id} already exists.")
    if step.effort == X and step.approval_gate.startswith("YES"):
        raise PlanError("A paid step cannot be marked ultracode.")
    _guard_locked(plan, reason, f"add {step.step_id}")
    idx = len(plan.steps) if after is None else [s.step_id for s in plan.steps].index(after) + 1
    plan.steps.insert(idx, step)
    return step


def reorder(plan: MasterPlan, order: list[str], reason: str | None = None) -> MasterPlan:
    ids = [s.step_id for s in plan.steps]
    if sorted(order) != sorted(ids):
        raise PlanError("Reorder must list every step exactly once.")
    pos = {sid: i for i, sid in enumerate(order)}
    for s in plan.steps:
        for d in s.depends_on:
            if d in pos and pos[d] > pos[s.step_id]:
                raise PlanError(f"{s.step_id} depends on {d}, which would come after it.")
    if [g for g in order if g.startswith("G")] != sorted(g for g in order if g.startswith("G")):
        raise PlanError("Gates must stay in order G1 -> G2 -> G3 -> G4.")
    _guard_locked(plan, reason, "reorder")
    by = {s.step_id: s for s in plan.steps}
    plan.steps = [by[i] for i in order]
    return plan


def lock(plan: MasterPlan, confirmation: str) -> MasterPlan:
    from .invariants import audit_plan, blocking   # local import avoids a cycle at module load
    if confirmation.strip() != "YES":
        raise PlanError('Locking Milestone 1 needs the exact confirmation "YES".')
    fails = blocking(audit_plan(plan))
    if fails:
        raise PlanError("Plan violates invariants: " + "; ".join(f.message for f in fails))
    plan.locked, plan.locked_at = True, now_iso()
    return plan
