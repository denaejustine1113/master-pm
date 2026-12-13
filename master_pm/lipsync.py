"""Lip-sync discipline: the mouth moves ONLY on sung words.

Director rule (Blue Hour Nocturne, applies to every SCERENA project): when the
vocal track carries sound that is not an actual lyric (vocoder pads, hums,
textures), there is NO mouth movement.

Coverage preference (strive for it, not absolute): during no-word stretches,
do not show her at all; cut to B-roll. Showing her there needs a director
override, and even then any visibly open mouth is flagged for director review
(sometimes acceptable, usually too dramatic). Enforced at four layers:

0. Plan:   `plan_coverage` labels each shot span: performance (words only),
           broll (no words), or split (cut at the word boundary so the
           no-word part becomes B-roll).

1. Audio:  `gate_slice` mutes every non-word stretch in the audio sent to a
           lip-sync engine (short fades, no clicks), so the engine has nothing
           to animate the mouth to.
2. Prompt: `mouth_directive` adds a closed-mouth instruction to any shot that
           overlaps a non-word window (lip-sync or not).
3. QC:     `mouth_check` measures mouth openness per frame (lip gap / face
           height from a face-landmark pass) inside no-word windows. Closed or
           barely parted passes; anything more goes to the director as a
           review card with the offending frames. Frames with no face
           detected (B-roll, back views) pass automatically.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Sequence

import numpy as np

from .agents.base import RubricItem


@dataclass(frozen=True)
class Window:
    start_s: float
    end_s: float
    kind: str            # "word" | "no_word"
    text: str = ""       # lyric text for word windows (optional)


def load_windows(path: str) -> list[Window]:
    rows = json.load(open(path))
    return [Window(r["start_s"], r["end_s"], r["kind"], r.get("text", "")) for r in rows]


def word_windows_in(windows: Sequence[Window], start: float, end: float) -> list[Window]:
    return [w for w in windows if w.kind == "word" and w.end_s > start and w.start_s < end]


def gate_slice(audio: np.ndarray, sr: int, slice_start_s: float, windows: Sequence[Window],
               fade_ms: float = 15.0, lead_ms: float = 60.0) -> np.ndarray:
    """Return `audio` (channels x samples, already cut to the shot) with
    everything outside word windows muted. `lead_ms` opens the gate slightly
    before each word so the mouth can anticipate the first syllable."""
    a = np.atleast_2d(audio).astype(np.float32)
    n = a.shape[1]
    gate = np.zeros(n, np.float32)
    f = max(1, int(sr * fade_ms / 1000))
    for w in windows:
        if w.kind != "word":
            continue
        s = int((w.start_s - slice_start_s - lead_ms / 1000) * sr)
        e = int((w.end_s - slice_start_s) * sr)
        s, e = max(0, s), min(n, e)
        if e <= s:
            continue
        gate[s:e] = 1.0
        rs, re_ = min(f, e - s), min(f, e - s)
        gate[s:s + rs] = np.minimum(gate[s:s + rs], np.linspace(0, 1, rs))
        gate[e - re_:e] = np.minimum(gate[e - re_:e], np.linspace(1, 0, re_))
    return a * gate


def mouth_directive(windows: Sequence[Window], start: float, end: float) -> str | None:
    overlapping_no_word = any(w.kind == "no_word" and w.end_s > start and w.start_s < end for w in windows)
    if not word_windows_in(windows, start, end):
        return "mouth closed and relaxed throughout, not singing, no lip movement"
    if overlapping_no_word:
        return "she sings only on the lyric lines; mouth stays closed between words, no humming movement"
    return None


# --------------------------------------------------------------------------- #
# Coverage planning
# --------------------------------------------------------------------------- #
BROLL_CATALOG = {
    # Pure B-roll: she is not in frame. First choice for no-word stretches.
    "pure": [
        "rain hitting wet asphalt, cyan and magenta neon reflections rippling",
        "neon sign flickering on the beat, out of focus, unreadable",
        "empty wet street at blue hour, traffic light changing, mist",
        "rooftop vents and neon glow through rain, slow push",
        "bus stop shelter in rain, empty, neon spill",
        "puddle reflection of the city skyline, ripples on the kick",
    ],
    # Faceless SCERENA: body in frame, no face or mouth visible. Second choice;
    # keeps her presence without any lip question. Director may veto.
    "faceless": [
        "close on black shaggy leg warmers and platform boots walking through puddles, echo trail",
        "from behind: hood up, fur trim, walking away down the neon street",
        "hands pulling the fur-trimmed hood up, face out of frame",
        "silhouette against a bright neon storefront, backlit, face unreadable",
    ],
}


@dataclass
class Coverage:
    start_s: float
    end_s: float
    plan: str                 # performance | broll | split
    segments: list[tuple[float, float, str]]   # (start, end, "her" | "broll")
    directive: str | None


def plan_coverage(windows: Sequence[Window], start: float, end: float, min_seg_s: float = 0.975) -> Coverage:
    """Default coverage for a shot span. No-word stretches become B-roll.
    Stretches shorter than `min_seg_s` (half a bar) are absorbed by the
    neighbouring segment: a sub-half-bar B-roll flash reads as a glitch, so
    a tiny gap stays on her with the closed-mouth directive."""
    words = word_windows_in(windows, start, end)
    if not words:
        return Coverage(start, end, "broll", [(start, end, "broll")], None)
    segs: list[tuple[float, float, str]] = []
    cur = start
    for w in words:
        ws, we = max(w.start_s, start), min(w.end_s, end)
        if ws > cur:
            segs.append((cur, ws, "broll"))
        segs.append((ws, we, "her"))
        cur = we
    if cur < end:
        segs.append((cur, end, "broll"))
    merged: list[tuple[float, float, str]] = []
    for s0, e0, k in segs:
        if k == "broll" and e0 - s0 < min_seg_s and merged:
            k = "her"
        if merged and merged[-1][2] == k:
            merged[-1] = (merged[-1][0], e0, k)
        else:
            merged.append((s0, e0, k))
    kinds = {k for _, _, k in merged}
    plan = "performance" if kinds == {"her"} else "split"
    return Coverage(start, end, plan, merged, mouth_directive(windows, start, end) if "her" in kinds else None)


# --------------------------------------------------------------------------- #
# QC: open mouth during no-word windows -> director review
# --------------------------------------------------------------------------- #
@dataclass
class MouthReport:
    status: str               # pass | review
    flagged_frames: list[int]
    peak_open: float
    note: str


def mouth_check(series: Sequence[float | None], windows: Sequence[Window], shot_start_s: float,
                fps: float = 24.0, relaxed_max: float = 0.04, tolerate_frames: int = 2) -> MouthReport:
    """`series[i]` = lip gap / face height at frame i, or None when no face is
    detected. Inside no-word windows, values above `relaxed_max` (more than
    barely parted lips) are flagged. More than `tolerate_frames` flagged
    frames -> review card for the director, who decides keep or replace."""
    flagged, peak = [], 0.0
    for i, v in enumerate(series):
        if v is None:
            continue
        t = shot_start_s + i / fps
        if any(w.kind == "word" and w.start_s <= t < w.end_s for w in windows):
            continue
        peak = max(peak, v)
        if v > relaxed_max:
            flagged.append(i)
    if len(flagged) > tolerate_frames:
        return MouthReport("review", flagged, peak,
                           f"mouth open on {len(flagged)} frames where there are no words (peak {peak:.2f}); "
                           "keep, or replace this span with B-roll?")
    return MouthReport("pass", flagged, peak, "mouth quiet outside words")


def mouth_rubric(windows: Sequence[Window], shot_start_s: float, fps: float = 24.0) -> RubricItem:
    """Soft rubric item for the closed loop. A failure is NOT re-rendered
    automatically: the shot goes to the director's review queue."""
    def chk(artifact: str) -> tuple[bool, str]:
        try:
            series = json.loads(artifact)["qc"]["mouth_open"]
        except (KeyError, ValueError, TypeError):
            return False, "no mouth_open series in manifest"
        r = mouth_check(series, windows, shot_start_s, fps)
        return r.status == "pass", r.note
    return RubricItem("mouth_quiet_outside_words", "No visible mouth movement where the vocal has no words",
                      3.0, False, chk)
