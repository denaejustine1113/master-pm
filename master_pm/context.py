"""Layered context-window engineering. Treat the window like RAM.

L0 PINNED     never evicted: role contract, current plan step, hard constraints,
              Visual Bible lock ids. (defends: Lost Information)
L1 WORKING    recent turns, trimmed oldest-first. (defends: Context Overload)
L2 SUMMARY    selective-retention summaries; file paths, exact errors and API
              responses are extracted VERBATIM before summarising. (Lost Info)
L3 RETRIEVED  relevance-filtered, deduped, TTL'd chunks. (Irrelevant Retrieval,
              Stale Context, Duplicated Information)

At 70-80% utilisation the manager compacts L1->L2 and *re-anchors*: it
re-emits the pinned objective + plan step at the END of the window, where
recency bias helps rather than hurts. A per-agent token budget defends against
Excessive Token Consumption.
"""
from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass, field
from typing import Callable

from .llm import rough_tokens

VERBATIM_PATTERNS = [
    re.compile(r"(?:/[\w.\-]+)+\.\w+"),                         # file paths
    re.compile(r"(?:s3|gs|https?|claim)://\S+"),               # URIs
    re.compile(r"(?im)^.*(?:error|exception|traceback|failed|denied).*$"),   # exact errors
    re.compile(r"\{\s*\"(?:status|code|error|id)\".{0,400}?\}", re.S),       # API response snippets
    re.compile(r"\b(?:S\d{3}|CHAR_[A-Z_]+|seed[=:]\s*\d+)\b"),   # shot ids, char ids, seeds
]


@dataclass
class Item:
    text: str
    layer: int
    ts: float = field(default_factory=time.time)
    ttl_s: float | None = None
    source: str = ""

    @property
    def tokens(self) -> int:
        return rough_tokens(self.text)

    @property
    def key(self) -> str:
        return hashlib.sha1(re.sub(r"\s+", " ", self.text.strip().lower()).encode()).hexdigest()


@dataclass
class ContextStats:
    utilisation: float
    compactions: int
    reanchors: int
    dropped_stale: int
    dropped_dupes: int
    tokens_spent: int


class ContextManager:
    def __init__(self, window_tokens: int, summarise: Callable[[str], str],
                 compact_at: float = 0.75, target_after: float = 0.45, budget_tokens: int | None = None) -> None:
        assert 0.70 <= compact_at <= 0.80, "re-anchor threshold must sit in the 70-80% band"
        self.window, self.summarise = window_tokens, summarise
        self.compact_at, self.target_after = compact_at, target_after
        self.budget = budget_tokens
        self.items: list[Item] = []
        self._keys: set[str] = set()
        self.stats = ContextStats(0, 0, 0, 0, 0, 0)

    # ----------------------------------------------------------------- write #
    def pin(self, text: str, source: str = "pinned") -> None:
        self._add(Item(text, 0, source=source))

    def add_turn(self, text: str, source: str = "turn") -> None:
        self._add(Item(text, 1, source=source))

    def add_retrieved(self, text: str, source: str, ttl_s: float = 900) -> None:
        self._add(Item(text, 3, ttl_s=ttl_s, source=source))

    def _add(self, it: Item) -> None:
        if it.key in self._keys and it.layer != 0:
            self.stats.dropped_dupes += 1
            return
        if self.budget is not None and self.stats.tokens_spent + it.tokens > self.budget:
            raise RuntimeError(f"token budget exhausted ({self.budget}); escalate to Manager")
        self._keys.add(it.key)
        self.items.append(it)
        self.stats.tokens_spent += it.tokens
        self._maintain()

    # -------------------------------------------------------------- maintain #
    def used(self) -> int:
        return sum(i.tokens for i in self.items)

    def _maintain(self) -> None:
        now = time.time()
        fresh = [i for i in self.items if i.ttl_s is None or now - i.ts <= i.ttl_s]
        self.stats.dropped_stale += len(self.items) - len(fresh)
        self.items = fresh
        if self.used() / self.window >= self.compact_at:
            self.compact()
        self.stats.utilisation = self.used() / self.window

    def compact(self) -> None:
        self.stats.compactions += 1
        # drop retrieved first (re-fetchable), then fold working turns into a summary
        while self.used() / self.window > self.target_after and any(i.layer == 3 for i in self.items):
            self.items.remove(next(i for i in self.items if i.layer == 3))
        working = [i for i in self.items if i.layer == 1]
        if self.used() / self.window > self.target_after and len(working) > 2:
            fold = working[:-2]
            blob = "\n".join(i.text for i in fold)
            verbatim = sorted({m.group(0).strip() for p in VERBATIM_PATTERNS for m in p.finditer(blob)})
            summary = self.summarise(blob)
            text = summary + ("\nVERBATIM:\n" + "\n".join(verbatim) if verbatim else "")
            self.items = [i for i in self.items if i not in fold]
            self.items.insert(self._first_non_pinned(), Item(text, 2, source="summary"))
        self.reanchor()

    def _first_non_pinned(self) -> int:
        return next((n for n, i in enumerate(self.items) if i.layer != 0), len(self.items))

    def reanchor(self) -> None:
        pinned = [i for i in self.items if i.layer == 0]
        if pinned:
            self.stats.reanchors += 1
            self.items = [i for i in self.items if not (i.source == "reanchor")]
            self.items.append(Item("RE-ANCHOR (current objective):\n" + "\n".join(p.text for p in pinned),
                                   1, source="reanchor"))

    # ------------------------------------------------------------------ read #
    def render(self) -> str:
        order = sorted(self.items, key=lambda i: (i.source == "reanchor", {0: 0, 2: 1, 3: 2, 1: 3}[i.layer], i.ts))
        return "\n\n".join(i.text for i in order)
