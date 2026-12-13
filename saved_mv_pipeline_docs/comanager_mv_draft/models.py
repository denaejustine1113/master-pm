"""Canonical data contracts for the AI Music Video Pipeline co-manager.

Everything the platform persists or serves is one of these Pydantic models.
The shot and bible shapes follow the Master System Specification §2.2
("Canonical Shot Specification JSON Schema - Inter-Agent Contract"), extended
with the status/QC/approval fields the co-manager needs to run the gates.
"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --------------------------------------------------------------------------- #
# Enumerations
# --------------------------------------------------------------------------- #
class Mode(str, Enum):
    AUDIO_ANCHORED = "AUDIO_ANCHORED"   # Mode B: mastered 48 kHz WAV available
    LYRICS_ONLY = "LYRICS_ONLY"         # Mode A: lyrics + genre + artist profile
    UNDETERMINED = "UNDETERMINED"


class DocRole(str, Enum):
    RESEARCH_REPORT = "Research Report"
    TECHNICAL_SPECIFICATION = "Technical Specification"
    CREATIVE_BRIEF = "Creative Brief"
    TOOL_STACK = "Tool Stack"
    AUDIO_LYRIC_ASSET = "Audio/Lyric Asset"
    BUDGET_CONSTRAINT = "Budget Constraint"
    ARTIST_PROFILE = "Artist Profile"
    VISUAL_REFERENCE = "Visual Reference"
    TIMING_DATA = "Timing Data"
    OTHER = "Other"


class Owner(str, Enum):
    ME = "Me"                       # the director / user
    PM_AGENT = "PM Agent"
    AUTOMATED_TOOL = "Automated Tool"


class EffortMode(str, Enum):
    STANDARD_HIGH = "standard_high"              # default interactive mode
    ULTRATHINK = "ultrathink"                    # single-turn deeper reasoning, no subagents
    ULTRACODE_SINGLE_TASK = "ultracode_single_task"  # keyword-scoped, needs explicit OK


class ActionClass(str, Enum):
    READ_ONLY = "READ_ONLY"                  # auto-allow
    LLM_CALL = "LLM_CALL"                    # metered, allowed when the brain is enabled
    PAID_GENERATION = "PAID_GENERATION"      # explicit YES
    API_DISPATCH = "API_DISPATCH"            # explicit YES
    DESTRUCTIVE_WRITE = "DESTRUCTIVE_WRITE"  # explicit YES


class GateId(str, Enum):
    G1 = "G1"
    G2 = "G2"
    G3 = "G3"
    G4 = "G4"


class GateStatus(str, Enum):
    BLOCKED = "BLOCKED"      # an earlier gate has not passed
    NOT_READY = "NOT_READY"  # open, but its checklist is incomplete
    READY = "READY"          # checklist complete, awaiting the director's YES
    PASSED = "PASSED"


class ShotStatus(str, Enum):
    PLANNED = "PLANNED"
    COMPILED = "COMPILED"            # dialect prompt compiled + invariant audit run
    DRAFTING = "DRAFTING"            # approved draft render in flight
    DRAFT_READY = "DRAFT_READY"      # rendered, awaiting full-size QC
    QC_FAILED = "QC_FAILED"          # re-roll required (never hide it in post)
    DRAFT_APPROVED = "DRAFT_APPROVED"
    FINAL_RENDERING = "FINAL_RENDERING"
    FINAL_READY = "FINAL_READY"
    APPROVED_1080P = "APPROVED_1080P"
    APPROVED_4K = "APPROVED_4K"
    ESCALATED = "ESCALATED"          # retry cap reached; director decides


class Lane(str, Enum):
    LANE_A_AUDIO_PERF = "LANE_A_AUDIO_PERF"
    LANE_B_LIPSYNC = "LANE_B_LIPSYNC"
    LANE_C_NARRATIVE = "LANE_C_NARRATIVE"
    LANE_C_STEM_REACTIVE = "LANE_C_STEM_REACTIVE"


class RenderTier(str, Enum):
    DRAFT_480P = "DRAFT_480P"
    DRAFT_720P = "DRAFT_720P"
    FINAL_1080P = "FINAL_1080P"
    FINAL_4K = "FINAL_4K"

    @property
    def is_final(self) -> bool:
        return self in (RenderTier.FINAL_1080P, RenderTier.FINAL_4K)


class CheckStatus(str, Enum):
    PASS = "pass"
    FAIL = "fail"
    WARN = "warn"
    NA = "n/a"


# --------------------------------------------------------------------------- #
# Project bible (Visual Bible + timing + audio + budget)
# --------------------------------------------------------------------------- #
class RefAsset(BaseModel):
    view: Literal["front", "three_quarter", "profile", "back", "full_body", "closeup", "other"]
    uri: str


class Character(BaseModel):
    char_id: str
    name: str = ""
    reference_assets: list[RefAsset] = Field(default_factory=list)
    identity_lock_method: Literal["", "LORA", "SOUL_ID", "KLING_ELEMENT", "SEEDANCE_REF", "OMNI_REFERENCE"] = ""
    asymmetric_qc_marker: str = ""
    face_lock: str = ""
    hair_lock: str = ""
    wardrobe_lock: str = ""
    locked: bool = False           # set when Gate 2 passes


class LocationPlate(BaseModel):
    loc_id: str
    description: str = ""
    uri: str = ""


class Stem(BaseModel):
    kind: Literal["drums", "bass", "vocal_dry", "vocal_bg", "other"]
    uri: str
    sample_rate: int | None = None
    bar1_aligned: bool = False
    has_reverb: bool = False
    has_delay: bool = False
    has_doubles: bool = False
    has_harmonies: bool = False

    @property
    def is_dry_lead(self) -> bool:
        return self.kind == "vocal_dry" and not (self.has_reverb or self.has_delay or self.has_doubles or self.has_harmonies)


class AudioSpec(BaseModel):
    master_uri: str = ""
    sample_rate: int | None = None
    bit_depth: int | None = None
    bar1_aligned: bool = False
    stems: list[Stem] = Field(default_factory=list)


class SectionBridge(BaseModel):
    section: str                    # e.g. VERSE_1, CHORUS_1
    start_s: float | None = None
    end_s: float | None = None
    local_bridge: str = ""          # b_l, compatible with the global spine
    motif_token: str = ""           # verbatim repeating motif (pasted into every chorus shot)


class Budget(BaseModel):
    currency: str = "USD"
    per_song_ceiling: float = 0.0   # 0 = not set (paid actions blocked until set)
    spent: float = 0.0
    retry_cap: int = 3              # spec: cap automatic retries at 2-3 per shot


class ProjectBible(BaseModel):
    song_title: str = ""
    artist: str = ""
    genres: list[str] = Field(default_factory=list)
    mode: Mode = Mode.UNDETERMINED
    timing_provisional: bool = True  # PROVISIONAL_PRE_MASTER until a real grid is locked
    bpm: float | None = None
    time_signature: str = "4/4"
    bar1_offset_s: float = 0.0
    fps: int = 24
    beat_grid_locked: bool = False
    aspect_ratio: Literal["", "16:9", "21:9", "9:16"] = ""
    global_visual_spine: str = ""    # B_g
    sections: list[SectionBridge] = Field(default_factory=list)
    immutable_lighting_token: str = ""
    negative_global_kill_list: list[str] = Field(
        default_factory=lambda: ["on-screen text", "subtitles", "watermarks", "morphing limbs"])
    character_bank: list[Character] = Field(default_factory=list)
    location_plates: list[LocationPlate] = Field(default_factory=list)
    audio: AudioSpec = Field(default_factory=AudioSpec)
    lyrics: list[str] = Field(default_factory=list)
    budget: Budget = Field(default_factory=Budget)
    updated_at: str = Field(default_factory=now_iso)


# --------------------------------------------------------------------------- #
# Shot list
# --------------------------------------------------------------------------- #
class BoundReference(BaseModel):
    slot: str                        # "@Image1", "@Audio1", "Element:CHAR_LEAD"
    uri: str
    scope: str = ""                  # plain-language scope ("face and jacket only; ignore background")
    char_id: str | None = None


class Cinematography(BaseModel):
    shot_size: str = ""
    angle: str = ""
    lens_mm: str = ""
    camera_move: str = ""            # ONE decisive move
    focus_behavior: str = ""
    transition_out: Literal["", "HARD_CUT", "WHIP_PAN_LEFT", "WHIP_PAN_RIGHT", "MATCH_CUT", "FIRST_LAST_MORPH"] = ""


class QCRecord(BaseModel):
    at: str = Field(default_factory=now_iso)
    reviewer: Literal["director", "mllm"] = "director"
    render_uri: str = ""
    full_size_inspected: bool = False
    compared_to_turnaround: bool = False
    asymmetric_marker_ok: bool | None = None   # None when no character is in frame
    identity_score: float | None = None        # ArcFace CIDS; < 0.50 triggers a re-roll
    beat_sync_ok: bool | None = None
    physical_ok: bool | None = None
    verdict: Literal["pass", "fail"] = "fail"
    remedy: Literal["", "reroll", "rewrite_failed_instruction", "accept", "fix_in_post"] = ""
    notes: str = ""


class CompiledPrompt(BaseModel):
    engine: str
    prompt: str
    negative: str = ""
    params: dict[str, Any] = Field(default_factory=dict)
    references: list[BoundReference] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    compiled_at: str = Field(default_factory=now_iso)


class Shot(BaseModel):
    shot_id: str
    section: str = ""
    section_motif_token: str = ""
    timecode_start_s: float = 0.0
    timecode_end_s: float = 0.0
    handle_frames_extra: int = 24
    generation_lane: Lane = Lane.LANE_C_NARRATIVE
    target_engine: str = ""
    audio_slice_uri: str = ""
    audio_slice_stem: Literal["", "master", "drums", "bass", "vocal_dry", "vocal_bg", "other"] = ""
    stem_driver: Literal["", "LEAD_VOCAL", "DRUMS", "BASS", "PADS"] = ""
    char_ids: list[str] = Field(default_factory=list)
    bound_references: list[BoundReference] = Field(default_factory=list)
    first_frame_uri: str | None = None
    last_frame_uri: str | None = None
    cinematography: Cinematography = Field(default_factory=Cinematography)
    actions: list[str] = Field(default_factory=list)  # observable physical actions (max 1 per 2-6 s beat)
    blocking_physical: str = ""
    environmental_motion: str = ""
    prompt_source: Literal["bridge", "manual", "lyrics"] = "bridge"
    render_tier: RenderTier = RenderTier.DRAFT_480P
    seed: int | None = None
    status: ShotStatus = ShotStatus.PLANNED
    attempts: int = 0
    qc: list[QCRecord] = Field(default_factory=list)
    compiled: dict[str, CompiledPrompt] = Field(default_factory=dict)
    renders: list[str] = Field(default_factory=list)
    notes: str = ""

    @property
    def duration_s(self) -> float:
        return round(self.timecode_end_s - self.timecode_start_s, 6)


class ShotList(BaseModel):
    version: int = 1
    shots: list[Shot] = Field(default_factory=list)
    updated_at: str = Field(default_factory=now_iso)


# --------------------------------------------------------------------------- #
# Checks, advice, documents, plan, gates, actions
# --------------------------------------------------------------------------- #
class InvariantResult(BaseModel):
    invariant: int                   # 1..9
    name: str
    status: CheckStatus
    subject: str = ""                # shot id / plan / action id
    message: str = ""


class EffortAdvice(BaseModel):
    mode: EffortMode
    allowed: bool = True
    keyword: str = ""                # e.g. "ultracode: compile CHORUS_1 prompts (slice test)"
    requires_confirmation: bool = False
    slice_test_first: bool = False
    reasons: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)


class DocumentRecord(BaseModel):
    doc_id: str
    name: str
    path: str
    size_bytes: int = 0
    media_type: str = ""
    role: DocRole = DocRole.OTHER
    role_confidence: float = 0.0
    role_reason: str = ""
    word_count: int = 0
    audio: dict[str, Any] | None = None    # WAV/MP3 inspection results
    added_at: str = Field(default_factory=now_iso)


class Finding(BaseModel):
    text: str
    sources: list[str] = Field(default_factory=list)   # doc ids


class Contradiction(BaseModel):
    topic: str
    values: dict[str, str]          # doc id -> stated value
    resolution_hint: str = ""


class Synthesis(BaseModel):
    mode: Mode = Mode.UNDETERMINED
    mode_reason: str = ""
    goals: list[Finding] = Field(default_factory=list)
    preferred_tools: list[Finding] = Field(default_factory=list)
    hard_constraints: list[Finding] = Field(default_factory=list)
    contradictions: list[Contradiction] = Field(default_factory=list)
    deprecated_apis: list[Finding] = Field(default_factory=list)
    missing_inputs: list[str] = Field(default_factory=list)
    ultracode_recommended: bool = False
    generated_by: str = "offline"
    at: str = Field(default_factory=now_iso)


class PlanStep(BaseModel):
    step_id: str                     # A1..A5, B0..B6, G1..G4, X1.. (custom)
    part: Literal["A", "B", "GATE", "CUSTOM"]
    title: str
    description: str = ""
    deliverables: list[str] = Field(default_factory=list)
    owner: Owner = Owner.PM_AGENT
    effort: EffortMode = EffortMode.STANDARD_HIGH
    ultracode_note: str = ""
    approval_gate: str = ""          # "G1".."G4", "YES per paid call", ""
    depends_on: list[str] = Field(default_factory=list)
    status: Literal["todo", "in_progress", "blocked", "done", "cut"] = "todo"
    priority: Literal["high", "normal", "low"] = "normal"
    mandatory: bool = False          # invariant/gate-mandated: cannot be cut
    notes: str = ""


class MasterPlan(BaseModel):
    version: int = 1
    locked: bool = False
    locked_at: str | None = None
    mode: Mode = Mode.UNDETERMINED
    steps: list[PlanStep] = Field(default_factory=list)
    amendments: list[dict[str, Any]] = Field(default_factory=list)
    updated_at: str = Field(default_factory=now_iso)


class GateCheck(BaseModel):
    item: str
    ok: bool
    detail: str = ""


class Gate(BaseModel):
    gate_id: GateId
    title: str
    status: GateStatus = GateStatus.BLOCKED
    checklist: list[GateCheck] = Field(default_factory=list)
    passed_at: str | None = None
    approved_note: str = ""
    history: list[dict[str, Any]] = Field(default_factory=list)


class Approval(BaseModel):
    by: str = "director"
    at: str = Field(default_factory=now_iso)
    confirmation: str = ""
    digest: str = ""


class ActionProposal(BaseModel):
    action_id: str
    kind: str                         # render_draft, render_final, generate_keyframe, stem_separation, delete_file, llm_call ...
    action_class: ActionClass
    summary: str = ""
    engine: str = ""
    connector: str = ""
    params: dict[str, Any] = Field(default_factory=dict)
    shot_ids: list[str] = Field(default_factory=list)
    estimated_cost_usd: float = 0.0
    cost_basis: str = ""
    requested_by: Literal["director", "pm_agent", "background"] = "pm_agent"
    invariant_results: list[InvariantResult] = Field(default_factory=list)
    gate_requirements: list[str] = Field(default_factory=list)
    effort: EffortAdvice | None = None
    status: Literal["PENDING", "APPROVED", "REJECTED", "EXECUTED", "BLOCKED", "FAILED"] = "PENDING"
    blocked_reasons: list[str] = Field(default_factory=list)
    digest: str = ""
    approval: Approval | None = None
    result: dict[str, Any] | None = None
    created_at: str = Field(default_factory=now_iso)


class ConnectorSpec(BaseModel):
    name: str
    purpose: Literal["GENERATION", "ASSEMBLY", "TRACKING", "STORAGE"]
    capabilities: list[str] = Field(default_factory=list)
    paid: bool = True
    approval: Literal["manual", "auto"] = "manual"
    status: Literal["not_connected", "connected", "disabled"] = "not_connected"
    notes: str = ""


class SkillSpec(BaseModel):
    skill_id: str
    name: str
    stage: str
    purpose: str
    inputs: list[str]
    outputs: list[str]
    procedure: list[str]
    invariants: list[int]
    ultracode_eligible: str = ""
    maturity: Literal["interactive", "candidate", "locked"] = "interactive"
    successful_runs: int = 0
    lock_via: str = "/skill-creator"


# --------------------------------------------------------------------------- #
# The four-part interactive turn (System Prompt §7)
# --------------------------------------------------------------------------- #
class TurnState(BaseModel):
    milestone: str
    summary: str
    locked: list[str] = Field(default_factory=list)
    pending: list[str] = Field(default_factory=list)


class TurnAction(BaseModel):
    title: str
    deliverable: str = ""
    body: str = ""                    # markdown/plain text body (LLM or template)
    artifacts: list[str] = Field(default_factory=list)


class TurnChecks(BaseModel):
    cost: str = ""
    risks: list[str] = Field(default_factory=list)
    invariants: list[InvariantResult] = Field(default_factory=list)
    effort: EffortAdvice | None = None


class TurnDecision(BaseModel):
    question: str
    kind: Literal["approval_gate", "approve_action", "choice", "input", "info"] = "choice"
    options: list[str] = Field(default_factory=list)
    ref: str = ""                     # gate id / action id / plan step id


class TurnResponse(BaseModel):
    turn_id: str
    at: str = Field(default_factory=now_iso)
    user_message: str = ""
    state: TurnState
    action: TurnAction
    checks: TurnChecks
    next_decision: TurnDecision
