"""The four hard milestone gates (Baseline Part A, Step 4).

Checklists are computed live from the living state; a gate passes only when its
checklist is complete, every earlier gate has passed, and the director types YES.
Gates always run in standard interactive mode and can be reopened with a reason,
which resets every later gate.
"""
from __future__ import annotations

from .invariants import audit_shot, blocking
from .models import (Gate, GateCheck, GateId, GateStatus, Mode, ProjectBible, RenderTier, Shot, ShotList,
                     ShotStatus, now_iso)
from .routing import bar_s, estimate_cost, is_quantized

TITLES = {
    GateId.G1: "Treatment Spine, Section Motifs & Quantized Beat Grid Lock",
    GateId.G2: "Character Turnaround Sheet & Lighting / Aspect Ratio Lock",
    GateId.G3: "30-Second / 4-Bar Chorus Draft Proof (480p/720p)",
    GateId.G4: "Full-Song 1080p/4K Batch Render Budget Approval",
}
ORDER = [GateId.G1, GateId.G2, GateId.G3, GateId.G4]
CONFIRM_WORD = "YES"


def default_gates() -> list[Gate]:
    return [Gate(gate_id=g, title=TITLES[g]) for g in ORDER]


def _c(item: str, ok: bool, detail: str = "") -> GateCheck:
    return GateCheck(item=item, ok=bool(ok), detail=detail)


def checklist_g1(b: ProjectBible, shots: ShotList) -> list[GateCheck]:
    out = [_c("Mode determined (A lyrics-only / B audio-anchored)", b.mode != Mode.UNDETERMINED, b.mode.value),
           _c("Global Bridge (non-literal visual spine) written", bool(b.global_visual_spine.strip()))]
    secs = b.sections
    out.append(_c("Song sections mapped", len(secs) > 0, f"{len(secs)} sections"))
    missing_bridge = [s.section for s in secs if not s.local_bridge.strip()]
    out.append(_c("Every section has a local bridge (b_l)", secs and not missing_bridge,
                  ", ".join(missing_bridge) or "all present"))
    chorus_no_motif = [s.section for s in secs if "CHORUS" in s.section.upper() and not s.motif_token.strip()]
    has_motif = any(s.motif_token.strip() for s in secs)
    out.append(_c("Repeating section motif tokens defined (every chorus)", has_motif and not chorus_no_motif,
                  ", ".join(chorus_no_motif) or ("ok" if has_motif else "none defined")))
    if b.mode == Mode.AUDIO_ANCHORED:
        out.append(_c("Beat grid locked from master.wav (BPM, Bar-1 downbeat)", b.bpm and b.beat_grid_locked,
                      f"{b.bpm} BPM, bar1 {b.bar1_offset_s}s"))
    else:
        out.append(_c("Provisional genre BPM set and flagged PROVISIONAL_PRE_MASTER", b.bpm and b.timing_provisional,
                      f"{b.bpm} BPM (provisional)"))
    unq = [s.shot_id for s in shots.shots
           if not (is_quantized(s.timecode_start_s, b.fps) and is_quantized(s.timecode_end_s, b.fps))]
    out.append(_c(f"All shot boundaries quantized to 1/{b.fps} s", not unq, ", ".join(unq[:8]) or "ok"))
    return out


def checklist_g2(b: ProjectBible) -> list[GateCheck]:
    out = [_c("At least one character in the character bank", len(b.character_bank) > 0)]
    for c in b.character_bank:
        views = {a.view for a in c.reference_assets}
        n = len(views & {"front", "three_quarter", "profile", "back"})
        out.append(_c(f"{c.char_id}: 3/4-view turnaround (front, 3/4, profile[, back]) cropped per view", n >= 3,
                      f"{n} views"))
        out.append(_c(f"{c.char_id}: asymmetric QC marker", bool(c.asymmetric_qc_marker), c.asymmetric_qc_marker))
        out.append(_c(f"{c.char_id}: identity lock method bound", bool(c.identity_lock_method), c.identity_lock_method))
    out.append(_c("Location plates", len(b.location_plates) > 0, f"{len(b.location_plates)}"))
    out.append(_c("Immutable lighting token (key/fill/rim, Kelvin)", bool(b.immutable_lighting_token.strip()),
                  b.immutable_lighting_token))
    out.append(_c("Aspect ratio locked", bool(b.aspect_ratio), b.aspect_ratio))
    return out


def chorus_slice(b: ProjectBible, shots: ShotList) -> list[Shot]:
    """The draft-proof slice: the first chorus's shots, capped at 30 s / 4 bars (whichever is longer)."""
    chorus = sorted((s for s in shots.shots if "CHORUS" in s.section.upper()), key=lambda s: s.timecode_start_s)
    if not chorus:
        return []
    first = chorus[0].section
    cap = max(30.0, bar_s(b.bpm) * 4 if b.bpm else 0.0)
    start = chorus[0].timecode_start_s
    return [s for s in chorus if s.section == first and s.timecode_end_s - start <= cap + 1e-6]


def checklist_g3(b: ProjectBible, shots: ShotList, gate_status: dict) -> list[GateCheck]:
    sl = chorus_slice(b, shots)
    span = (sl[-1].timecode_end_s - sl[0].timecode_start_s) if sl else 0.0
    out = [_c("Chorus slice (<= 30 s / 4 bars) identified", bool(sl),
              f"{len(sl)} shots, {span:.1f} s" if sl else "no CHORUS shots in shot_list.json")]
    drafts = [s for s in sl if s.render_tier in (RenderTier.DRAFT_480P, RenderTier.DRAFT_720P)]
    out.append(_c("Slice rendered at 480p/720p draft tier", sl and len(drafts) == len(sl)))
    approved = [s for s in sl if s.status == ShotStatus.DRAFT_APPROVED]
    out.append(_c("Every slice shot passed full-size QC (likeness, pacing, beat sync)", sl and len(approved) == len(sl),
                  f"{len(approved)}/{len(sl)} approved"))
    fails = []
    for s in sl:
        fails += [f"{s.shot_id}#{r.invariant}" for r in blocking(audit_shot(s, b, gate_status)) if r.invariant != 7]
    out.append(_c("No invariant failures in the slice", sl and not fails, ", ".join(fails[:10]) or "ok"))
    return out


def full_song_estimate(b: ProjectBible, shots: ShotList) -> tuple[float, list[str]]:
    total, notes = 0.0, []
    for s in shots.shots:
        tier = s.render_tier if s.render_tier.is_final else RenderTier.FINAL_1080P
        cost, basis = estimate_cost(s.target_engine, s.duration_s + s.handle_frames_extra / b.fps, tier)
        total += cost
        if cost == 0.0:
            notes.append(f"{s.shot_id}: {basis}")
    return round(total, 2), notes


def checklist_g4(b: ProjectBible, shots: ShotList, gate_status: dict) -> list[GateCheck]:
    est, notes = full_song_estimate(b, shots)
    remaining = b.budget.per_song_ceiling - b.budget.spent
    out = [_c("Per-song budget ceiling set", b.budget.per_song_ceiling > 0, f"{b.budget.currency} {b.budget.per_song_ceiling}"),
           _c("Full-song final-tier estimate fits the remaining budget", b.budget.per_song_ceiling > 0 and est <= remaining,
              f"estimate {est} vs remaining {round(remaining, 2)}" + (f"; {len(notes)} shots unpriced" if notes else "")),
           _c("Every shot compiled for its engine", shots.shots and all(s.compiled for s in shots.shots),
              f"{sum(1 for s in shots.shots if s.compiled)}/{len(shots.shots)}")]
    fails = []
    for s in shots.shots:
        fails += [f"{s.shot_id}#{r.invariant}" for r in blocking(audit_shot(s, b, gate_status))
                  if r.invariant not in (7, 9)]
    out.append(_c("No invariant failures across the full shot list", shots.shots and not fails,
                  ", ".join(fails[:10]) or "ok"))
    return out


def evaluate(gates: list[Gate], b: ProjectBible, shots: ShotList) -> list[Gate]:
    by = {g.gate_id: g for g in (gates or default_gates())}
    status = {g: (GateStatus.PASSED if by[g].passed_at else GateStatus.NOT_READY) for g in ORDER}
    prev_passed = True
    for g in ORDER:
        gate = by[g]
        if g == GateId.G1:
            gate.checklist = checklist_g1(b, shots)
        elif g == GateId.G2:
            gate.checklist = checklist_g2(b)
        elif g == GateId.G3:
            gate.checklist = checklist_g3(b, shots, status)
        else:
            gate.checklist = checklist_g4(b, shots, status)
        if gate.passed_at:
            gate.status = GateStatus.PASSED
        elif not prev_passed:
            gate.status = GateStatus.BLOCKED
        else:
            gate.status = GateStatus.READY if all(c.ok for c in gate.checklist) else GateStatus.NOT_READY
        prev_passed = gate.status == GateStatus.PASSED
    return [by[g] for g in ORDER]


class GateError(ValueError):
    pass


def approve(gates: list[Gate], gate_id: GateId, confirmation: str, note: str = "") -> Gate:
    if confirmation.strip() != CONFIRM_WORD:
        raise GateError('Gate approval needs the exact confirmation "YES".')
    g = next(x for x in gates if x.gate_id == gate_id)
    if g.status != GateStatus.READY:
        open_items = [c.item for c in g.checklist if not c.ok]
        raise GateError(f"{gate_id.value} is {g.status.value}; open items: {open_items}")
    g.passed_at, g.approved_note, g.status = now_iso(), note, GateStatus.PASSED
    g.history.append({"at": g.passed_at, "event": "passed", "note": note})
    return g


def reopen(gates: list[Gate], gate_id: GateId, reason: str) -> list[str]:
    if not reason.strip():
        raise GateError("Reopening a gate needs a reason.")
    reset = []
    hit = False
    for g in gates:
        if g.gate_id == gate_id:
            hit = True
        if hit and g.passed_at:
            g.passed_at = None
            g.history.append({"at": now_iso(), "event": "reopened", "reason": reason, "trigger": gate_id.value})
            reset.append(g.gate_id.value)
    return reset
