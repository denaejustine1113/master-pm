"""Importer for ShotCaller card files (`kind: shotcaller.cards`, v1), the
director's own shot-list app. Step 1 of that app defines micro sections; each
`Lyrical` card is a span with actual sung words.

Card times are on whatever audio the app loaded. If that is not the master
WAV, pass a time map (see projects/*/timemap_*.json) to convert them;
otherwise lip-sync windows will be off by up to several hundred ms.

Word windows: every Lyrical card -> `word`. Vocal regions not covered by any
card -> `no_word` (the director only cards real lyrics), unless the lyric
text marks non-word fragments explicitly.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Sequence

import numpy as np

from ..lipsync import Window

WORD_KINDS = {"lyrical", "lip sync", "lipsync"}
NON_WORD_TOKENS = {"ooh", "uh", "oh", "ah", "mm", "hm", "la"}


@dataclass
class Card:
    start_s: float
    end_s: float
    kind: str
    title: str
    lyrics: str
    mood: str = ""
    shot_type: str = ""
    movement: str = ""
    source_start_s: float = 0.0
    source_end_s: float = 0.0
    flags: list[str] = field(default_factory=list)


class TimeMap:
    def __init__(self, points: Sequence[Sequence[float]]) -> None:
        p = np.asarray(points, float)
        self.x, self.dy = p[:, 0], p[:, 1]

    @classmethod
    def load(cls, path: str) -> "TimeMap":
        return cls(json.load(open(path))["points"])

    def __call__(self, t: float) -> float:
        return round(float(t + np.interp(t, self.x, self.dy)), 3)


def is_non_word_line(line: str) -> bool:
    toks = [t.strip(",.!?’'").lower() for t in line.split()]
    return bool(toks) and all(t in NON_WORD_TOKENS for t in toks)


def load_cards(path: str, timemap: TimeMap | None = None, export_offset_s: float = 0.0) -> list[Card]:
    """`export_offset_s` shifts card times before mapping (e.g. +0.122 if the
    app's exported audio, not its labels, is the truth)."""
    data = json.load(open(path))
    if data.get("kind") != "shotcaller.cards":
        raise ValueError("not a ShotCaller cards file")
    out = []
    for c in data["cards"]:
        s0, e0 = c["start"] + export_offset_s, c["end"] + export_offset_s
        s, e = (timemap(s0), timemap(e0)) if timemap else (s0, e0)
        card = Card(s, e, c.get("kind", ""), c.get("title", "").strip(), c.get("lyrics", ""),
                    c.get("moodNotes", ""), c.get("shotType", ""), c.get("movement", ""), c["start"], c["end"])
        if any(is_non_word_line(l) for l in card.lyrics.splitlines() if l.strip()):
            card.flags.append("contains non-word lines (ooh/uh): sub-window timing needed")
        if card.lyrics.rstrip().split()[-1:] and not card.lyrics.rstrip().endswith(("\n",)) \
                and len(card.lyrics.split("\n")[-1].split()) == 1:
            card.flags.append("ends mid-line: '%s' continues into next card" % card.lyrics.split("\n")[-1])
        out.append(card)
    return sorted(out, key=lambda c: c.start_s)


def word_windows(cards: Sequence[Card], vocal_span: tuple[float, float]) -> list[Window]:
    """Lyrical cards are word windows; every other part of the vocal span is
    no_word. Cards with ooh/uh lines are kept as word windows but flagged."""
    ws: list[Window] = []
    cur = vocal_span[0]
    for c in cards:
        if c.kind.lower() not in WORD_KINDS:
            continue
        if c.start_s > cur:
            ws.append(Window(cur, c.start_s, "no_word"))
        ws.append(Window(c.start_s, c.end_s, "word", c.lyrics.replace("\n", " / ").strip(" /")))
        cur = max(cur, c.end_s)
    if cur < vocal_span[1]:
        ws.append(Window(cur, vocal_span[1], "no_word"))
    return ws
