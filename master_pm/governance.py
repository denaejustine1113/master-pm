"""Governance by design: hard (H) vs soft (S) constraints and an immutable,
hash-chained audit trail of communications (C), artifacts (X) and Manager
inspections. The chain makes after-the-fact edits detectable, which is what
keeps accountability from collapsing onto whichever human clicked "approve"
last (the Moral Crumple Zone)."""
from __future__ import annotations

import hashlib
import json
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable


class HardConstraintViolation(Exception):
    def __init__(self, constraint: str, detail: str) -> None:
        super().__init__(f"{constraint}: {detail}")
        self.constraint, self.detail = constraint, detail


@dataclass
class Constraint:
    id: str
    description: str
    predicate: Callable[[dict[str, Any]], bool]   # True = satisfied
    hard: bool
    weight: float = 1.0                           # soft only


@dataclass
class ConstraintReport:
    score: float
    halted: bool
    violations: list[str] = field(default_factory=list)
    penalties: dict[str, float] = field(default_factory=dict)


class ConstraintSet:
    def __init__(self, constraints: list[Constraint]) -> None:
        self.hard = [c for c in constraints if c.hard]
        self.soft = [c for c in constraints if not c.hard]

    def evaluate(self, ctx: dict[str, Any], base_score: float = 1.0) -> ConstraintReport:
        for c in self.hard:
            if not c.predicate(ctx):
                return ConstraintReport(0.0, True, [c.id])
        pen = {c.id: c.weight for c in self.soft if not c.predicate(ctx)}
        total = sum(c.weight for c in self.soft) or 1.0
        return ConstraintReport(max(0.0, base_score * (1 - sum(pen.values()) / total)), False,
                                list(pen), pen)

    def enforce(self, ctx: dict[str, Any]) -> ConstraintReport:
        rep = self.evaluate(ctx)
        if rep.halted:
            c = next(c for c in self.hard if c.id == rep.violations[0])
            raise HardConstraintViolation(c.id, c.description)
        return rep


# Hard constraints lifted from the project's compliance docs. Context keys are
# populated by the pre-publish pipeline.
def default_publish_constraints() -> ConstraintSet:
    return ConstraintSet([
        Constraint("H1_ai_disclosure", "AI-generated label present in caption and platform flag",
                   lambda c: c.get("ai_label_caption") and c.get("ai_label_api_flag"), hard=True),
        Constraint("H2_c2pa", "C2PA manifest embedded and verified", lambda c: c.get("c2pa_verified"), hard=True),
        Constraint("H3_paid_disclosure", "Paid/sponsored disclosure before truncation when sponsored",
                   lambda c: not c.get("sponsored") or c.get("paid_tag_above_fold"), hard=True),
        Constraint("H4_consent_archive", "Prompts, seeds, reference consents archived",
                   lambda c: c.get("consent_archived"), hard=True),
        Constraint("H5_no_real_likeness", "No unlicensed real-person likeness detected",
                   lambda c: not c.get("third_party_likeness_detected"), hard=True),
        Constraint("H6_landing_parity", "Linked landing page claims match the ad",
                   lambda c: not c.get("has_link") or c.get("landing_parity_ok"), hard=True),
        Constraint("S1_post_cadence", "Within persona's cadence band", lambda c: c.get("cadence_ok", True),
                   hard=False, weight=1.0),
        Constraint("S2_brand_voice", "Brand-voice score >= 0.8", lambda c: c.get("voice_score", 1) >= 0.8,
                   hard=False, weight=2.0),
        Constraint("S3_hook_window", "Hook lands in first 1.5 s", lambda c: c.get("hook_s", 0) <= 1.5,
                   hard=False, weight=1.0),
    ])


class AuditLog:
    """Append-only, hash-chained. Back it with WORM object storage (S3 Object
    Lock) or an append-only Postgres table with no UPDATE/DELETE grants."""

    def __init__(self) -> None:
        self._rows: list[dict[str, Any]] = []
        self._lock = threading.Lock()

    def append(self, kind: str, actor: str, data: dict[str, Any]) -> str:
        with self._lock:
            prev = self._rows[-1]["hash"] if self._rows else "GENESIS"
            row = {"seq": len(self._rows), "ts": time.time(), "kind": kind, "actor": actor,
                   "data": data, "prev": prev}
            row["hash"] = hashlib.sha256(json.dumps(row, sort_keys=True, default=str).encode()).hexdigest()
            self._rows.append(row)
            return row["hash"]

    def verify(self) -> bool:
        prev = "GENESIS"
        for r in self._rows:
            body = {k: v for k, v in r.items() if k != "hash"}
            if r["prev"] != prev or hashlib.sha256(
                    json.dumps(body, sort_keys=True, default=str).encode()).hexdigest() != r["hash"]:
                return False
            prev = r["hash"]
        return True

    def query(self, kind: str | None = None, actor: str | None = None) -> list[dict[str, Any]]:
        return [r for r in self._rows if (kind is None or r["kind"] == kind)
                and (actor is None or r["actor"] == actor)]

    def __len__(self) -> int:
        return len(self._rows)
