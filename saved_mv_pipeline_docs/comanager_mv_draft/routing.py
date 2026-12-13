"""Model routing, engine dialects, musical pacing and cost estimates.

Source: Master System Specification §1.1 (LLM routing matrix), §4.1 (BPM-to-shot
pacing), §4.2 (mechanical cinematography syntax), §4.3 (engine dialect table),
Stage 5 (three lanes + error-prevention controls) and §3 (cost realities).

Prices are benchmark-derived ESTIMATES from the research documents, never quotes:
every paid action shows its cost basis and `verify_before_spend` is always on.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from .models import CompiledPrompt, Lane, ProjectBible, RenderTier, Shot

# --------------------------------------------------------------------------- #
# Video engines
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class EngineSpec:
    engine_id: str
    vendor: str
    status: str                       # active | deprecated
    lanes: tuple[str, ...] = ()
    max_clip_s: float | None = None
    references: str = ""
    negative_style: str = "param"     # param | closing_line | plain_sentences | bare_nouns | none
    dialect: str = ""
    cost_per_s_720p: float | None = None
    cost_source: str = ""
    deprecated_note: str = ""
    replacement: str = ""
    notes: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


_A, _B, _C, _CS = (Lane.LANE_A_AUDIO_PERF.value, Lane.LANE_B_LIPSYNC.value,
                   Lane.LANE_C_NARRATIVE.value, Lane.LANE_C_STEM_REACTIVE.value)

ENGINES: dict[str, EngineSpec] = {e.engine_id: e for e in [
    EngineSpec("SEEDANCE_2_5", "ByteDance", "active", (_A, _B), 30,
               "up to 10 image, 5 video, 5 audio @references", "closing_line",
               "Contiguous whole-second beat blocks (0-4s, 4-8s...), 2-3 s per action; lead with [Style]. [Who]. "
               "[Where].; close with a constancy anchor. Use Draft Mode (480p) before 1080p/4K.",
               0.24, "fal Seedance 2.0 Fast 720p list price ~$0.2419/s (closest published figure; verify 2.5)"),
    EngineSpec("KLING_4_0", "Kuaishou", "active", (_A, _B, _C), 30,
               "Omni-Reference up to 15 assets; up to 4 images per Element", "param",
               "Kinetic limb-level action verbs + quantified camera movement ('pan left ~30 deg') + explicit "
               "foreground/midground/background depth layers.",
               0.123, "~$3.69-3.70 raw per 30 s at 720p (spec §3)"),
    EngineSpec("KLING_3_0", "Kuaishou", "active", (_A, _C), 30,
               "native 4K/60fps, multi-shot cuts, start/end frames, Motion Control", "param",
               "Same dialect as Kling 4.0.", 0.364, "~$10.91 finished per 30 s before audio/4K (spec §3)"),
    EngineSpec("KLING_4_0_LIPSYNC", "Kuaishou", "active", (_B,), 30, "locked image + dry vocal slice", "param",
               "Front-facing or gentle 3/4, unblocked mouth, static camera or slow push-in.", 0.123,
               "assumed Kling 4.0 rate (verify)"),
    EngineSpec("KLING_MOTION_CONTROL", "Kuaishou", "active", (_A,), 30,
               "3-30 s single-take frontal reference video; Bind Face Subject", "param",
               "Motion transfer onto the locked character image; Character Orientation Video (<=30 s) or Image (<=10 s)."),
    EngineSpec("RUNWAY_GEN4_5", "Runway", "active", (_C,), 10,
               "single-reference cross-scene consistency; Multi-Motion Brush; Aleph 2.0 post-edits", "none",
               "Concise cinematographer-grade camera and lens prose (35mm, 85mm, rack focus, whip pan); single-action "
               "restraint; mask static zones with Motion Brush instead of long negative lists.",
               0.187, "~$5.60 raw per 30 s at 720p (Gen-4.5 Pro, spec §3); ~$27.65 finished"),
    EngineSpec("GEMINI_OMNI_FLASH_1_2", "Google", "active", (_A, _C), 15,
               "up to 6 reference images, max 3 per character", "plain_sentences",
               "Natural-language prose, no tag lists or JSON: framing/camera -> subject/action -> location -> lighting "
               "-> style -> 'Sound design:' line. Start with 'In a single continuous shot' to prevent auto-cuts."),
    EngineSpec("VEO_3_1_VERTEX", "Google", "active", (_C,), 8,
               "4, 6 or 8 s clips; up to 3 character refs; lastFrame / first-and-last-frame", "bare_nouns",
               "5-part meta-prompt or hierarchical JSON (output, global_style, continuity, scenes[], audio) inside "
               "Flow/Vertex. Negative field takes bare nouns only."),
    EngineSpec("LUMA_RAY_3_2", "Luma", "active", (_C,), 10,
               "up to 16 keyframes; tracks posture + facial performance for up to 8 faces; 16-bit EXR (silent)", "none",
               "Rich atmospheric and physical motion prose paired with explicit keyframe anchors; check background "
               "fidelity against plates.", 0.20, "~$6.00 finished per 30 s at 720p SDR (spec §3)"),
    EngineSpec("HIGGSFIELD_CINEMA_STUDIO", "Higgsfield", "active", (_C,), 60,
               "virtual camera bodies, anamorphic lenses, presets", "none",
               "Restrict to single clean camera moves. Verify live caps (30 s/720p vs 1 min/4K discrepancy)."),
    EngineSpec("NEURAL_FRAMES", "Neural Frames", "active", (_CS, _B), 900,
               "8-stem audio analysis; MiniMax H3 lip sync inside", "none",
               "Bind a stem driver to modulation; clamp amplitudes low at first so frames breathe instead of jitter.",
               None, "subscription ($39/mo; $99/mo for 4K)"),
    EngineSpec("COMFYUI_LOCAL", "self-hosted", "active", (_CS, _C), None, "LoRA / PuLID / audio-reactive nodes",
               "none", "Local graph; seed lock + one-parameter-per-retry mutation.", 0.0, "local compute"),
    EngineSpec("MINIMAX_H3", "MiniMax", "active", (_B,), None, "image + dry vocal", "none",
               "Cost-efficient lip-sync tier (also inside Neural Frames)."),
    EngineSpec("HIGGSFIELD_LIPSYNC_STUDIO", "Higgsfield", "active", (_B,), None, "image + dry vocal", "none", ""),
    EngineSpec("HIGGSFIELD_GENJUTSU", "Higgsfield", "active", (_A,), 30, "4-30 s motion transfer, up to 30 refs",
               "none", ""),
    EngineSpec("SOUNDVERSE_LIPSYNC", "Soundverse", "active", (_B,), None, "up to 9 cast/set refs", "none", ""),
    EngineSpec("OMNIHUMAN_2_0", "ByteDance", "active", (_B,), None, "image + audio performance engine", "none", ""),
    EngineSpec("HEDRA_CHARACTER_3", "Hedra", "active", (_B,), None, "image + audio", "none", ""),
    EngineSpec("HEYGEN_AVATAR", "HeyGen", "active", (_B,), None, "Avatar IV/V; verified performer consent required",
               "none", ""),
    # ---- deprecated: invariant 8 rejects these -----------------------------
    EngineSpec("SORA_API", "OpenAI", "deprecated", deprecated_note="OpenAI Sora API discontinued September 24, 2026.",
               replacement="SEEDANCE_2_5 / KLING_4_0 / RUNWAY_GEN4_5"),
    EngineSpec("VEO_3_1_PREVIEW_GEMINI_API", "Google", "deprecated",
               deprecated_note="Veo 3.1 Preview Gemini API endpoints shut down October 22, 2026.",
               replacement="GEMINI_OMNI_FLASH_1_2"),
]}

DEPRECATED_PATTERNS = [
    (re.compile(r"\bsora\b", re.I), "SORA_API"),
    (re.compile(r"veo[\s-]*3\.1[\s-]*preview|veo-3\.1-[a-z-]*preview", re.I), "VEO_3_1_PREVIEW_GEMINI_API"),
]

LIPSYNC_SINGLE_ENGINE_NOTE = ("Route every singing close-up of one performer through ONE lip-sync engine per video "
                              "to prevent facial geometry shifts.")

# --------------------------------------------------------------------------- #
# LLM routing matrix (spec §1.1) - informational; the co-manager's own brain is Claude
# --------------------------------------------------------------------------- #
LLM_ROUTING = [
    {"task": "Master visual treatment & conceptual metaphor", "primary": "Claude Fable 5.2 or Claude Opus 5.5",
     "fallback": "Gemini 4 Argon", "guardrail": "Inject an explicit banned-cliche kill list; 'return raw structured output only'."},
    {"task": "Multimodal ingestion (audio + mood boards + ref clips)", "primary": "Gemini 4 Argon",
     "fallback": "Gemini 3.8 Flash", "guardrail": "Audit Flash outputs against ground-truth timestamps."},
    {"task": "Divergent concept brainstorming (10+ angles)", "primary": "GPT-6 Astra / GPT-6.2 Astra",
     "fallback": "Claude Sonnet 5.5", "guardrail": "Pass the winning concept to Claude Opus 5.5 for the cohesive treatment."},
    {"task": "Strict JSON shot lists & metadata compilation", "primary": "GPT-6.1 Sol / GPT-6.2 Sol",
     "fallback": "Claude Opus 5.5", "guardrail": "Strict schema validation before dispatch to any video API."},
    {"task": "Unreleased label IP / NDA runs", "primary": "Qwen3.8 Max (self-hosted)",
     "fallback": "Qwen3.6-27B (LoRA bridge)", "guardrail": "Keep unreleased lyrics and concepts inside private infrastructure."},
]

# --------------------------------------------------------------------------- #
# Musical pacing (spec §4.1) and timing math
# --------------------------------------------------------------------------- #
PACING = {
    "intro_verse": {"cadence": "every 2-4 bars", "min_s": 3.5, "max_s": 8.0,
                    "rule": "Restrained, atmospheric: wide establishing shots, slow dollies, static portraits, slow arcs."},
    "pre_chorus": {"cadence": "accelerating 2 bars -> 1 bar -> half-bar", "min_s": 1.5, "max_s": 4.0,
                   "rule": "Escalate tension: push-ins, tighter framing, rising lighting contrast into the drop."},
    "chorus": {"cadence": "every bar (or 3 shots per 4-bar phrase)", "min_s": 1.5, "max_s": 3.0,
               "rule": "Contrast shot scales across bars: wide -> medium performance -> extreme detail on the accent."},
    "drop": {"cadence": "single-beat accents", "min_s": 0.5, "max_s": 1.5,
             "rule": "Crash zooms, whip pans, flash cuts or 3-phase speed ramps on kick/snare; 1-2 s extra handles."},
}
COMPLEXITY_CEILINGS_S = {"simple": 10.0, "moderate": 8.0, "dense": 6.0}
GENRE_BPM = {"hip-hop": 90, "hiphop": 90, "rap": 90, "pop": 120, "house": 120, "edm": 128, "techno": 128,
             "dnb": 174, "drum and bass": 174, "drum & bass": 174}
TIER_MULTIPLIER = {RenderTier.DRAFT_480P: 0.5, RenderTier.DRAFT_720P: 1.0,
                   RenderTier.FINAL_1080P: 4.0, RenderTier.FINAL_4K: 8.0}


def section_kind(section: str) -> str:
    s = section.upper()
    if any(k in s for k in ("DROP", "FILL")):
        return "drop"
    if any(k in s for k in ("PRE_CHORUS", "PRECHORUS", "PRE-CHORUS", "BUILD")):
        return "pre_chorus"
    if any(k in s for k in ("CHORUS", "HOOK", "MONTAGE")):
        return "chorus"
    return "intro_verse"


def beat_s(bpm: float) -> float:
    return 60.0 / bpm


def bar_s(bpm: float, beats_per_bar: int = 4) -> float:
    return beat_s(bpm) * beats_per_bar


def quantize(t: float, fps: int = 24) -> float:
    """Snap a timestamp to the frame grid (1/24 s by default)."""
    return round(round(t * fps) / fps, 6)


def is_quantized(t: float, fps: int = 24, tol: float = 1e-4) -> bool:
    return abs(t * fps - round(t * fps)) < tol * fps


def provisional_bpm(genres: list[str]) -> float:
    for g in genres:
        for key, bpm in GENRE_BPM.items():
            if key in g.lower():
                return float(bpm)
    return 120.0


def pacing_check(shot: Shot) -> list[str]:
    """Soft warnings (not invariants) against the section pacing table."""
    out = []
    p = PACING[section_kind(shot.section)]
    d = shot.duration_s
    if d < p["min_s"] - 1e-6 or d > p["max_s"] + 1e-6:
        out.append(f"{shot.shot_id}: {d:.2f} s is outside the {section_kind(shot.section)} target "
                   f"{p['min_s']}-{p['max_s']} s ({p['cadence']}).")
    if d > COMPLEXITY_CEILINGS_S["simple"]:
        out.append(f"{shot.shot_id}: {d:.2f} s exceeds the 8-10 s single-take coherence ceiling; chain in post.")
    return out


def estimate_cost(engine_id: str, seconds: float, tier: RenderTier, attempts: int = 1) -> tuple[float, str]:
    e = ENGINES.get(engine_id)
    if not e or e.cost_per_s_720p is None:
        return 0.0, f"No published per-second figure for {engine_id}; set a manual estimate before approving."
    cost = e.cost_per_s_720p * TIER_MULTIPLIER[tier] * seconds * max(1, attempts)
    basis = (f"{seconds:.1f} s x ${e.cost_per_s_720p:.3f}/s (720p basis: {e.cost_source}) x {TIER_MULTIPLIER[tier]} "
             f"for {tier.value} x {max(1, attempts)} attempt(s). Estimate only: verify live credit tables.")
    return round(cost, 2), basis


# --------------------------------------------------------------------------- #
# Dialect compiler (spec §4.3) - canonical shot -> engine-specific prompt
# --------------------------------------------------------------------------- #
AUDIO_LOCK = ("Use @Audio1 exactly from 0.00-{x:.2f}s. Preserve original tempo, mix, lyrics, breaths, and pauses. "
              "Do not replace, remix, time-stretch, or add sound effects or extra vocals.")
LIPSYNC_FRAMING = ("Front-facing or gentle three-quarter view, unblocked mouth, soft frontal key light, minimal head "
                   "rotation, static camera or slow push-in.")
POST_TEXTURE_NOTE = "No heavy glitch overlays, fake VHS tracking bars, or film burns."


def _beat_blocks(duration: float, action: str, move: str, env: str) -> str:
    """Seedance: contiguous whole-second blocks, 2-3 s per action."""
    total = max(1, int(round(duration)))
    if total <= 3:
        return f"0-{total}s: {action}; {move}."
    mid = max(2, min(3, total // 2))
    first = f"0-{mid}s: {action}, {move}."
    second = f"{mid}-{total}s: {env or 'the move completes and settles'}."
    return f"{first} {second}"


def _cine(shot: Shot) -> tuple[str, str, str]:
    c = shot.cinematography
    framing = ", ".join(x for x in (c.shot_size, c.angle, c.lens_mm) if x)
    move = c.camera_move or "locked-off camera"
    focus = c.focus_behavior
    return framing, move, focus


def _references_text(shot: Shot) -> list[str]:
    return [f"{r.slot} is {r.scope}" if r.scope else f"{r.slot}: {r.uri}" for r in shot.bound_references]


def compile_shot(shot: Shot, bible: ProjectBible, engine_id: str | None = None) -> CompiledPrompt:
    engine_id = engine_id or shot.target_engine
    e = ENGINES.get(engine_id)
    warnings: list[str] = []
    if e is None:
        raise ValueError(f"Unknown engine {engine_id!r}; refusing to compile (fail closed).")
    if e.status != "active":
        raise ValueError(f"{engine_id} is deprecated: {e.deprecated_note} Use {e.replacement}.")
    if e.max_clip_s and shot.duration_s > e.max_clip_s:
        warnings.append(f"Shot is {shot.duration_s:.1f} s; {engine_id} caps clips at {e.max_clip_s:.0f} s.")
    warnings += pacing_check(shot)

    i2v = bool(shot.first_frame_uri)
    framing, move, focus = _cine(shot)
    action = shot.actions[0] if shot.actions else (shot.blocking_physical or "subject holds the moment")
    env = shot.environmental_motion
    motif = shot.section_motif_token
    lighting = "" if i2v else bible.immutable_lighting_token   # I2V: lighting is already in the pixels
    refs = [] if i2v else _references_text(shot)
    who = "the performer in the start frame" if i2v else ("the performer bound in " + ", ".join(
        r.slot for r in shot.bound_references if r.char_id) if any(r.char_id for r in shot.bound_references) else "")
    kill = bible.negative_global_kill_list
    params: dict = {"duration_s": shot.duration_s, "aspect_ratio": bible.aspect_ratio or None,
                    "render_tier": shot.render_tier.value, "seed": shot.seed,
                    "first_frame_uri": shot.first_frame_uri, "last_frame_uri": shot.last_frame_uri}
    negative = ""

    if engine_id == "SEEDANCE_2_5":
        head = ". ".join(x for x in ([motif] if motif else []) + ([who] if who else []) + refs if x)
        body = _beat_blocks(shot.duration_s, action, move, env)
        anchor = f"{lighting} throughout." if lighting else "Lighting and weather constant throughout."
        parts = [head, f"{framing}." if framing else "", body, anchor]
        if shot.generation_lane == Lane.LANE_A_AUDIO_PERF:
            parts.append(AUDIO_LOCK.format(x=shot.duration_s))
            params["audio_ref"] = shot.audio_slice_uri
        if shot.generation_lane == Lane.LANE_B_LIPSYNC:
            parts.append(LIPSYNC_FRAMING)
            params["audio_ref"] = shot.audio_slice_uri
        parts.append("No on-screen text, no subtitles.")
        prompt = " ".join(p for p in parts if p)
        params["draft_mode"] = not shot.render_tier.is_final
    elif engine_id.startswith("KLING"):
        layers = f"Foreground: {env or 'rain-wet surface detail'}. Midground: {action}. Background: holds still."
        prompt = " ".join(x for x in [motif, who, f"{framing}." if framing else "", f"Camera: {move}.", layers,
                                      lighting, " ".join(refs)] if x)
        negative = ", ".join(kill + ["morphing", "extra fingers", "flicker"])
        if shot.generation_lane == Lane.LANE_B_LIPSYNC:
            prompt += " " + LIPSYNC_FRAMING
            params["audio_ref"] = shot.audio_slice_uri
    elif engine_id == "RUNWAY_GEN4_5":
        prompt = " ".join(x for x in [f"{framing}." if framing else "", f"{move}.", f"{action}.",
                                      f"Focus {focus}." if focus else "", env, lighting, motif] if x)
        params["motion_brush"] = "mask static zones rather than listing negatives"
    elif engine_id == "GEMINI_OMNI_FLASH_1_2":
        prompt = " ".join(x for x in [
            "In a single continuous shot,", f"{framing}, {move}." if framing else f"{move}.",
            f"{action}.", f"{env}." if env else "", f"{lighting}." if lighting else "", motif,
            "Sound design: none, the music is added in post."] if x)
        negative = " ".join(f"No {k}." for k in kill) + " No music."
    elif engine_id == "VEO_3_1_VERTEX":
        prompt = (f"Output: {shot.duration_s:.0f}s shot. Global style: {lighting or 'project look'}. Continuity: "
                  f"{motif or 'match previous shot'}. Scene: {framing}; {move}; {action}; {env}. Audio: none.")
        negative = ", ".join(k.split()[-1] for k in kill)   # bare nouns only
    elif engine_id == "LUMA_RAY_3_2":
        prompt = " ".join(x for x in [f"{action}, {env}." if env else f"{action}.", f"{framing}; {move}.",
                                      lighting, "Keyframe anchors: start frame and end frame bound."] if x)
        params["silent"] = True
    elif engine_id in ("NEURAL_FRAMES", "COMFYUI_LOCAL"):
        prompt = " ".join(x for x in [motif, env or action, lighting] if x)
        params.update({"stem_driver": shot.stem_driver or "DRUMS", "modulation_amplitude": 0.2,
                       "note": "clamp low first; raise only after a clean draft"})
    else:   # dedicated lip-sync / avatar / motion-transfer engines
        prompt = " ".join(x for x in [LIPSYNC_FRAMING if shot.generation_lane == Lane.LANE_B_LIPSYNC else "",
                                      f"{move}.", action] if x)
        params["audio_ref"] = shot.audio_slice_uri

    if shot.generation_lane == Lane.LANE_B_LIPSYNC:
        params["audio_preroll_beats"] = 1      # slice starts one full beat before the first sung syllable
        params["single_engine_lock"] = LIPSYNC_SINGLE_ENGINE_NOTE
    if not i2v and not shot.bound_references and shot.char_ids:
        warnings.append("Character in shot but no bound references: identity would rely on text (invariant 2).")
    return CompiledPrompt(engine=engine_id, prompt=re.sub(r"\s+", " ", prompt).strip(), negative=negative,
                          params={k: v for k, v in params.items() if v is not None},
                          references=[] if i2v else shot.bound_references, warnings=warnings)


def routing_markdown() -> str:
    """Render 01_MODEL_ROUTING_AND_DIALECTS.md from the registry (single source of truth)."""
    lines = ["# 01 - Model Routing & Engine Dialects", "",
             "Generated by the co-manager from `comanager/routing.py`. Edit the registry, not this file.", "",
             "## LLM routing matrix", "", "| Task | Primary | Fallback | Guardrail |", "|---|---|---|---|"]
    lines += [f"| {r['task']} | {r['primary']} | {r['fallback']} | {r['guardrail']} |" for r in LLM_ROUTING]
    lines += ["", "## Video engines", "", "| Engine | Status | Lanes | Max clip | References | Dialect | Negatives | Cost basis |",
              "|---|---|---|---|---|---|---|---|"]
    for e in ENGINES.values():
        status = e.status if e.status == "active" else f"**DEPRECATED** ({e.deprecated_note} Use {e.replacement})"
        lines.append(f"| {e.engine_id} | {status} | {', '.join(e.lanes)} | {e.max_clip_s or ''} | {e.references} | "
                     f"{e.dialect} | {e.negative_style} | {e.cost_source} |")
    lines += ["", "## Lanes", "",
              "- **Lane A (audio-anchored performance):** Seedance 2.5 with @Audio1 + audio-lock directive; "
              "Kling Motion Control / Higgsfield Genjutsu for complex choreography.",
              f"- **Lane B (lip-sync hero close-ups):** dry lead vocal slice only, starting one beat early. {LIPSYNC_SINGLE_ENGINE_NOTE}",
              "- **Lane C (narrative / optical / stem-reactive):** Runway Gen-4.5, Higgsfield Cinema Studio, Kling, "
              "Luma Ray 3.2; Neural Frames / ComfyUI for stem-reactive drops.", "",
              "## Pacing (4/4)", "", "| Section | Cadence | Target length | Rule |", "|---|---|---|---|"]
    lines += [f"| {k} | {v['cadence']} | {v['min_s']}-{v['max_s']} s | {v['rule']} |" for k, v in PACING.items()]
    lines += ["", "Single-take coherence ceilings: 8-10 s simple single subject, 6-8 s moderate, 5-6 s dense.",
              "Quantize every boundary to 1/24 s. Never cut a face close-up in the middle of a sung word.", "",
              f"Post textures: keep raw renders clean ({POST_TEXTURE_NOTE}) and apply overlays uniformly in the NLE.", ""]
    return "\n".join(lines)
