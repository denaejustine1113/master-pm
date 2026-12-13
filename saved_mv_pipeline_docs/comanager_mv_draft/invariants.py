"""The nine non-negotiable pipeline invariants (System Prompt §4 / Master Spec §1).

Each check returns InvariantResult rows. FAIL blocks: a shot cannot compile
into an approved action, an action cannot be approved, and a plan cannot lock
while any FAIL stands. WARN is surfaced but does not block.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

from .audio import inspect_audio
from .models import (ActionProposal, CheckStatus, GateId, GateStatus, InvariantResult, Lane, MasterPlan, Mode,
                     ProjectBible, RenderTier, Shot, ShotStatus)
from .routing import ENGINES

INVARIANTS = {
    1: ("No Raw Lyrics to Video",
        "Never route unguided lyrics straight to text-to-video; require a conceptual-blending Global Bridge "
        "(non-literal visual spine) and repeating section motifs first."),
    2: ("External Identity Locking",
        "Never rely on text alone for character consistency; lock canonical multi-angle turnaround sheets, LoRAs, "
        "@Reference bindings, Elements, or Soul ID before rendering motion."),
    3: ("One Action, One Camera Move",
        "Cap every 2-6 second beat at one observable physical action and one decisive camera trajectory."),
    4: ("48 kHz WAV Only (No MP3 Timing)",
        "Reject MP3 files for beat-sync or stem extraction; require Bar-1-aligned uncompressed 48 kHz WAV in Mode B."),
    5: ("100% Dry Lead Vocals for Lip Sync",
        "Require an isolated dry lead vocal stem (no reverb, delay tails, doubles, or harmonies) for all lip-sync renders."),
    6: ("No Redundant Visual Re-Description in I2V",
        "When animating a locked starting frame, prompt only camera trajectory, subject motion, and environmental "
        "movement; never re-describe fixed facial or wardrobe details."),
    7: ("Draft-First Credit Discipline",
        "Never authorize full-song 1080p/4K renders until a cheap 480p/720p 4-bar / 30-second chorus stress test "
        "passes sign-off."),
    8: ("Active APIs Only",
        "Never target discontinued endpoints (OpenAI Sora API, deprecated Veo 3.1 Preview Gemini API); route to "
        "active late-2026 engines."),
    9: ("Mandatory Full-Size QC Gate",
        "Inspect every rendered clip at full readable size against the turnaround sheet (including the asymmetric "
        "QC marker) and re-roll drifted takes immediately rather than hiding continuity breaks in post."),
}

CAMERA_MOVES = ["dolly in", "dolly out", "dolly zoom", "push-in", "push in", "pull-out", "pull out", "pull back",
                "pan left", "pan right", "pan", "tilt up", "tilt down", "tilt", "orbit", "arc", "crane", "jib",
                "truck left", "truck right", "trucking", "tracking", "zoom", "whip pan", "handheld", "snorricam",
                "boom", "pedestal", "roll"]
SEQUENCE_SPLITTERS = re.compile(r"\b(then|and then|after that|before|while also|followed by)\b|;", re.I)
STOP = set("the a an and or of in on with into onto from over under her his their its to at by for is are "
           "black white silver blue only both left right side front back full worn over very".split())


def _r(n: int, status: CheckStatus, subject: str, message: str) -> InvariantResult:
    return InvariantResult(invariant=n, name=INVARIANTS[n][0], status=status, subject=subject, message=message)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9' ]+", " ", s.lower()).strip()


def count_camera_moves(text: str) -> list[str]:
    t = " " + _norm(text) + " "
    found: list[str] = []
    for m in sorted(CAMERA_MOVES, key=len, reverse=True):
        if f" {m} " in t:
            found.append(m)
            t = t.replace(f" {m} ", " ")
    return found


# --------------------------------------------------------------------------- #
# Individual invariants for shots
# --------------------------------------------------------------------------- #
def inv1_no_raw_lyrics(shot: Shot, bible: ProjectBible) -> InvariantResult:
    if not bible.global_visual_spine.strip():
        return _r(1, CheckStatus.FAIL, shot.shot_id, "No Global Bridge (global_visual_spine) in the project bible.")
    if shot.prompt_source == "lyrics":
        return _r(1, CheckStatus.FAIL, shot.shot_id, "Shot prompt is sourced directly from lyrics.")
    text = _norm(" ".join([shot.blocking_physical, shot.environmental_motion, *shot.actions]))
    for line in bible.lyrics:
        ln = _norm(line)
        if len(ln.split()) >= 4 and ln in text:
            return _r(1, CheckStatus.FAIL, shot.shot_id, f"Lyric line pasted verbatim into the shot: \"{line.strip()}\".")
    if "CHORUS" in shot.section.upper() and not shot.section_motif_token:
        return _r(1, CheckStatus.FAIL, shot.shot_id, "Chorus shot is missing the verbatim section motif token.")
    if not shot.section_motif_token:
        return _r(1, CheckStatus.WARN, shot.shot_id, "No section motif token bound to this shot.")
    return _r(1, CheckStatus.PASS, shot.shot_id, "Bridge and motif present; no raw lyric text.")


def inv2_identity_locked(shot: Shot, bible: ProjectBible) -> InvariantResult:
    if not shot.char_ids:
        return _r(2, CheckStatus.NA, shot.shot_id, "No character in frame.")
    bank = {c.char_id: c for c in bible.character_bank}
    problems = []
    for cid in shot.char_ids:
        c = bank.get(cid)
        if c is None:
            problems.append(f"{cid} is not in the character bank")
            continue
        views = {a.view for a in c.reference_assets}
        if len(views & {"front", "three_quarter", "profile", "back"}) < 3:
            problems.append(f"{cid} has fewer than 3 turnaround views")
        if not c.identity_lock_method:
            problems.append(f"{cid} has no identity lock method")
        if not c.asymmetric_qc_marker:
            problems.append(f"{cid} has no asymmetric QC marker")
        if not c.locked:
            problems.append(f"{cid} turnaround is not locked (Gate 2)")
        bound = any(r.char_id == cid for r in shot.bound_references) or bool(shot.first_frame_uri)
        if not bound:
            problems.append(f"{cid} has no bound reference slot or locked start frame on this shot")
    if problems:
        return _r(2, CheckStatus.FAIL, shot.shot_id, "; ".join(problems) + ".")
    return _r(2, CheckStatus.PASS, shot.shot_id, "Identity bound externally.")


def inv3_one_action_one_move(shot: Shot) -> InvariantResult:
    d = shot.duration_s
    moves = count_camera_moves(shot.cinematography.camera_move)
    actions = [a for a in shot.actions if a.strip()]
    if not actions and shot.blocking_physical:
        actions = [p for p in SEQUENCE_SPLITTERS.split(shot.blocking_physical) if p and p.strip()
                   and not SEQUENCE_SPLITTERS.fullmatch(p.strip())]
    beats = max(1, int(d // 6) + (1 if d % 6 > 2 else 0)) if d > 6 else 1
    msgs = []
    if len(moves) > beats:
        msgs.append(f"{len(moves)} camera moves ({', '.join(moves)}) in {d:.1f} s")
    if len(actions) > beats:
        msgs.append(f"{len(actions)} sequential actions in {d:.1f} s")
    if msgs:
        return _r(3, CheckStatus.FAIL, shot.shot_id, "; ".join(msgs) + " - cap at one action and one move per beat.")
    if not shot.cinematography.camera_move:
        return _r(3, CheckStatus.WARN, shot.shot_id, "No camera move declared (locked-off is fine; say so explicitly).")
    return _r(3, CheckStatus.PASS, shot.shot_id, "One action, one camera move.")


def inv4_wav_only(bible: ProjectBible, shot: Shot | None = None, root: Path | None = None) -> InvariantResult:
    subject = shot.shot_id if shot else "audio"
    uris = [bible.audio.master_uri] + ([shot.audio_slice_uri] if shot and shot.audio_slice_uri else [])
    uris += [s.uri for s in bible.audio.stems]
    for u in [u for u in uris if u]:
        if Path(u).suffix.lower() != ".wav":
            return _r(4, CheckStatus.FAIL, subject, f"{u} is not an uncompressed WAV (no MP3 timing).")
    if bible.mode != Mode.AUDIO_ANCHORED:
        return _r(4, CheckStatus.NA, subject, "Mode A (lyrics-only): timing is PROVISIONAL_PRE_MASTER.")
    if not bible.audio.master_uri:
        return _r(4, CheckStatus.FAIL, subject, "Mode B without a master.wav in the bible.")
    if root is not None:
        p = Path(bible.audio.master_uri)
        info = inspect_audio(p if p.is_absolute() else root / p)
        if info.get("container") == "wav" and not info.get("ok_for_timing"):
            return _r(4, CheckStatus.FAIL, subject, info.get("problem", "master is not 48 kHz"))
    if bible.audio.sample_rate not in (None, 48_000):
        return _r(4, CheckStatus.FAIL, subject, f"Master is {bible.audio.sample_rate} Hz; 48 kHz required.")
    if not bible.audio.bar1_aligned:
        return _r(4, CheckStatus.FAIL, subject, "Master is not marked Bar-1 aligned (Bar 1, Frame 0).")
    return _r(4, CheckStatus.PASS, subject, "48 kHz Bar-1-aligned WAV.")


def inv5_dry_vocal(shot: Shot, bible: ProjectBible) -> InvariantResult:
    if shot.generation_lane != Lane.LANE_B_LIPSYNC:
        return _r(5, CheckStatus.NA, shot.shot_id, "Not a lip-sync shot.")
    dry = [s for s in bible.audio.stems if s.is_dry_lead]
    if shot.audio_slice_stem != "vocal_dry":
        return _r(5, CheckStatus.FAIL, shot.shot_id, "Lip-sync audio slice is not cut from the dry lead vocal stem.")
    if not dry:
        return _r(5, CheckStatus.FAIL, shot.shot_id,
                  "No stem in the bible is a verified dry lead vocal (no reverb, delay, doubles, harmonies).")
    return _r(5, CheckStatus.PASS, shot.shot_id, "Dry lead vocal slice.")


def locked_descriptor_terms(bible: ProjectBible, char_ids: Iterable[str]) -> set[str]:
    terms: set[str] = set()
    for c in bible.character_bank:
        if c.char_id not in set(char_ids):
            continue
        for field in (c.face_lock, c.hair_lock, c.wardrobe_lock, c.asymmetric_qc_marker):
            for w in _norm(field).split():
                if len(w) >= 4 and w not in STOP:
                    terms.add(w)
    return terms


def inv6_no_redescription(shot: Shot, bible: ProjectBible) -> InvariantResult:
    if not shot.first_frame_uri:
        return _r(6, CheckStatus.NA, shot.shot_id, "Not image-to-video.")
    terms = locked_descriptor_terms(bible, shot.char_ids)
    text = set(_norm(" ".join([shot.blocking_physical, shot.environmental_motion, *shot.actions])).split())
    hits = sorted(terms & text)
    if hits:
        return _r(6, CheckStatus.FAIL, shot.shot_id,
                  f"I2V prompt re-describes locked visuals ({', '.join(hits)}); prompt only camera, motion, environment.")
    return _r(6, CheckStatus.PASS, shot.shot_id, "I2V prompt limited to camera, motion and environment.")


def inv7_draft_first(shot: Shot, gates: dict[GateId, GateStatus]) -> InvariantResult:
    if not shot.render_tier.is_final:
        return _r(7, CheckStatus.PASS, shot.shot_id, f"{shot.render_tier.value} draft tier.")
    if gates.get(GateId.G3) != GateStatus.PASSED:
        return _r(7, CheckStatus.FAIL, shot.shot_id, "Final tier requested before the Gate 3 chorus draft proof passed.")
    if gates.get(GateId.G4) != GateStatus.PASSED:
        return _r(7, CheckStatus.FAIL, shot.shot_id, "Final tier requested before Gate 4 budget approval.")
    return _r(7, CheckStatus.PASS, shot.shot_id, "Gates 3 and 4 passed.")


def inv8_active_api(engine_id: str, subject: str) -> InvariantResult:
    e = ENGINES.get(engine_id)
    if not engine_id:
        return _r(8, CheckStatus.FAIL, subject, "No target engine assigned.")
    if e is None:
        return _r(8, CheckStatus.FAIL, subject, f"{engine_id} is not in the routing registry (fail closed).")
    if e.status != "active":
        return _r(8, CheckStatus.FAIL, subject, f"{engine_id}: {e.deprecated_note} Route to {e.replacement}.")
    return _r(8, CheckStatus.PASS, subject, f"{engine_id} is active.")


def inv9_qc(shot: Shot, target: ShotStatus | None = None) -> InvariantResult:
    approving = target in (ShotStatus.DRAFT_APPROVED, ShotStatus.APPROVED_1080P, ShotStatus.APPROVED_4K)
    if not approving and shot.status not in (ShotStatus.DRAFT_APPROVED, ShotStatus.APPROVED_1080P, ShotStatus.APPROVED_4K):
        return _r(9, CheckStatus.NA, shot.shot_id, "Not at an approval step.")
    if not shot.qc:
        return _r(9, CheckStatus.FAIL, shot.shot_id, "No QC record: inspect the clip at full size first.")
    q = shot.qc[-1]
    problems = []
    if not q.full_size_inspected:
        problems.append("not inspected at full readable size")
    if shot.char_ids and not q.compared_to_turnaround:
        problems.append("not compared against the turnaround sheet")
    if shot.char_ids and q.asymmetric_marker_ok is not True:
        problems.append("asymmetric QC marker not confirmed")
    if q.identity_score is not None and q.identity_score < 0.50:
        problems.append(f"identity score {q.identity_score:.2f} < 0.50 (re-roll)")
    if q.remedy == "fix_in_post":
        problems.append("continuity break marked 'fix in post' - re-roll instead")
    if q.verdict != "pass":
        problems.append("latest QC verdict is fail")
    if problems:
        return _r(9, CheckStatus.FAIL, shot.shot_id, "; ".join(problems) + ".")
    return _r(9, CheckStatus.PASS, shot.shot_id, "Full-size QC passed.")


# --------------------------------------------------------------------------- #
# Aggregate audits
# --------------------------------------------------------------------------- #
def audit_shot(shot: Shot, bible: ProjectBible, gates: dict[GateId, GateStatus], root: Path | None = None,
               target_status: ShotStatus | None = None) -> list[InvariantResult]:
    return [inv1_no_raw_lyrics(shot, bible), inv2_identity_locked(shot, bible), inv3_one_action_one_move(shot),
            inv4_wav_only(bible, shot, root), inv5_dry_vocal(shot, bible), inv6_no_redescription(shot, bible),
            inv7_draft_first(shot, gates), inv8_active_api(shot.target_engine, shot.shot_id),
            inv9_qc(shot, target_status)]


def audit_plan(plan: MasterPlan) -> list[InvariantResult]:
    out = []
    ids = {s.step_id: s for s in plan.steps}
    for g in ("G1", "G2", "G3", "G4"):
        if g not in ids or ids[g].status == "cut":
            out.append(_r(7, CheckStatus.FAIL, "plan", f"Gate {g} is missing or cut; the four gates are mandatory."))
    order = [s.step_id for s in plan.steps if s.status != "cut"]
    if "G3" in order and "G4" in order and order.index("G3") > order.index("G4"):
        out.append(_r(7, CheckStatus.FAIL, "plan", "Gate 3 (draft proof) must come before Gate 4 (final budget)."))
    for s in plan.steps:
        if s.effort.value == "ultracode_single_task" and (s.part == "GATE" or s.approval_gate.startswith("YES")):
            out.append(_r(7, CheckStatus.FAIL, s.step_id, "ultracode is forbidden on gates and paid render steps."))
    if not out:
        out.append(_r(7, CheckStatus.PASS, "plan", "Gates present, ordered, and free of ultracode."))
    return out


def audit_action(action: ActionProposal, bible: ProjectBible, gates: dict[GateId, GateStatus],
                 shots: list[Shot], root: Path | None = None) -> list[InvariantResult]:
    out: list[InvariantResult] = []
    if action.engine:
        out.append(inv8_active_api(action.engine, action.action_id))
    tier = action.params.get("render_tier")
    if tier and RenderTier(tier).is_final:
        if gates.get(GateId.G3) != GateStatus.PASSED or gates.get(GateId.G4) != GateStatus.PASSED:
            out.append(_r(7, CheckStatus.FAIL, action.action_id, "Final-tier render before Gates 3 and 4 passed."))
    by_id = {s.shot_id: s for s in shots}
    for sid in action.shot_ids:
        s = by_id.get(sid)
        if s is None:
            out.append(_r(2, CheckStatus.FAIL, action.action_id, f"Unknown shot {sid}."))
            continue
        for r in audit_shot(s, bible, gates, root):
            if r.invariant != 9:
                out.append(r)
    return out


def blocking(results: list[InvariantResult]) -> list[InvariantResult]:
    return [r for r in results if r.status == CheckStatus.FAIL]
