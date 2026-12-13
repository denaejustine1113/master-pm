"""Lip-sync discipline: the mouth moves ONLY on sung words.

Director rule (Blue Hour Nocturne, applies to every SCERENA project): when the
vocal track carries sound that is not an actual lyric (vocoder pads, hums,
textures), there is NO mouth movement.

Coverage (director rule, refined): she CAN be on screen during no-word
stretches, face and close-ups included. What is forbidden is lip movement:
her lips move only inside the ShotCaller card windows. B-roll is a creative
choice, not a requirement. Enforced at four layers:

0. Plan:   `plan_coverage` labels each shot span: performance (words only),
           mixed (words + no-word, one shot, mouth still between words), or
           no_words (her with a still mouth, or B-roll; either is fine).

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
    # Pure B-roll: she is not in frame. Optional for no-word stretches.
    "pure": [
        "rain hitting wet asphalt, cyan and magenta neon reflections rippling",
        "neon sign flickering on the beat, out of focus, unreadable",
        "empty wet street at blue hour, traffic light changing, mist",
        "rooftop vents and neon glow through rain, slow push",
        "bus stop shelter in rain, empty, neon spill",
        "puddle reflection of the city skyline, ripples on the kick",
    ],
    # Faceless SCERENA: body in frame, no face. Optional; she may also be shown
    # face-on (even close-up) with a still, closed mouth.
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
    plan: str                 # performance | mixed | no_words
    segments: list[tuple[float, float, str]]   # (start, end, "sing" | "still")
    directive: str | None


def plan_coverage(windows: Sequence[Window], start: float, end: float) -> Coverage:
    """Label a shot span. "sing" segments are card windows (lips move);
    "still" segments are everything else (she may be on screen, face and
    close-ups included, but her lips do not move). No forced cut to B-roll."""
    words = word_windows_in(windows, start, end)
    segs: list[tuple[float, float, str]] = []
    cur = start
    for w in words:
        ws, we = max(w.start_s, start), min(w.end_s, end)
        if ws > cur:
            segs.append((cur, ws, "still"))
        segs.append((ws, we, "sing"))
        cur = we
    if cur < end:
        segs.append((cur, end, "still"))
    kinds = {k for _, _, k in segs}
    plan = "no_words" if kinds == {"still"} else "performance" if kinds == {"sing"} else "mixed"
    return Coverage(start, end, plan, segs, mouth_directive(windows, start, end))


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
                fps: float = 24.0, relaxed_max: float = 0.04, tolerate_frames: int = 2,
                move_max: float = 0.015) -> MouthReport:
    """`series[i]` = lip gap / face height at frame i, or None when no face is
    detected. Inside no-word windows a frame is flagged when the lips are open
    beyond `relaxed_max` OR moving (change from the previous frame above
    `move_max`). More than `tolerate_frames` flagged frames -> review card for
    the director, who decides keep or replace."""
    flagged, peak, prev = [], 0.0, None
    for i, v in enumerate(series):
        if v is None:
            prev = None
            continue
        t = shot_start_s + i / fps
        if any(w.kind == "word" and w.start_s <= t < w.end_s for w in windows):
            prev = v
            continue
        peak = max(peak, v)
        moving = prev is not None and abs(v - prev) > move_max and not (
            i > 0 and any(w.kind == "word" and w.start_s <= shot_start_s + (i - 1) / fps < w.end_s for w in windows))
        if v > relaxed_max or moving:
            flagged.append(i)
        prev = v
    if len(flagged) > tolerate_frames:
        return MouthReport("review", flagged, peak,
                           f"lips open or moving on {len(flagged)} frames where there are no words (peak {peak:.2f}); "
                           "keep, regenerate, or cover this span another way?")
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
    return RubricItem("mouth_quiet_outside_words", "Lips move only inside ShotCaller card windows",
                      3.0, False, chk)


# --------------------------------------------------------------------------- #
# Held (drawn-out) words: lip-sync them, but never in a close-up
# --------------------------------------------------------------------------- #
HELD_MIN_S = 0.95   # about two beats at 123 BPM


def held_words(words: Sequence[dict], min_s: float = HELD_MIN_S) -> list[dict]:
    """`words` = guide word timings ({word, start_s, end_s}). A word sung for
    `min_s` or longer is held: the mouth stays open on one vowel, which reads
    badly in a close-up (director rule)."""
    return [w for w in words if w["end_s"] - w["start_s"] >= min_s]


def closeup_conflicts(shots: Sequence[dict], words: Sequence[dict], min_s: float = HELD_MIN_S) -> list[tuple[str, list[str]]]:
    """Lip-sync close-ups that contain a held word -> [(shot id, [words])]."""
    held = held_words(words, min_s)
    out = []
    for s in shots:
        if s.get("coverage") != "lipsync" or s.get("framing") != "close-up":
            continue
        hit = [w["word"] for w in held if w["start_s"] < s["end_s"] and w["end_s"] > s["start_s"]]
        if hit:
            out.append((s["id"], hit))
    return out
