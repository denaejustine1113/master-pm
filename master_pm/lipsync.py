"""Lip-sync discipline: the mouth moves ONLY on sung words.

Director rule (Blue Hour Nocturne, applies to every SCERENA project): when the
vocal track carries sound that is not an actual lyric (vocoder pads, hums,
textures), there is NO mouth movement. Enforced at three layers:

1. Audio:  `gate_slice` mutes every non-word stretch in the audio sent to a
           lip-sync engine (short fades, no clicks), so the engine has nothing
           to animate the mouth to.
2. Prompt: `mouth_directive` adds a closed-mouth instruction to any shot that
           overlaps a non-word window (lip-sync or not).
3. QC:     `no_mouth_outside_words` is a HARD rubric item. It fails a clip if
           mouth openness during any non-word window exceeds the threshold.
           Mouth openness comes from a face-landmark pass on the render
           (lip gap / face height per frame).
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


def no_mouth_outside_words(windows: Sequence[Window], shot_start_s: float, fps: float = 24.0,
                           max_open: float = 0.04, max_frames_over: int = 2) -> RubricItem:
    """Artifact must be a JSON manifest containing qc.mouth_open: per-frame
    lip-gap / face-height ratios for the shot. Fails if more than
    `max_frames_over` frames inside non-word windows exceed `max_open`."""
    def chk(artifact: str) -> tuple[bool, str]:
        try:
            series = json.loads(artifact)["qc"]["mouth_open"]
        except (KeyError, ValueError, TypeError):
            return False, "no mouth_open series in manifest"
        bad = 0
        for i, v in enumerate(series):
            t = shot_start_s + i / fps
            in_word = any(w.kind == "word" and w.start_s <= t < w.end_s for w in windows)
            if not in_word and v > max_open:
                bad += 1
        return bad <= max_frames_over, f"{bad} frames with mouth open outside lyric words"
    return RubricItem("no_mouth_outside_words", "No mouth movement where the vocal has no actual words",
                      3.0, True, chk)
