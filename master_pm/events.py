"""Layer 1 + 3 of the EDA backbone: immutable event envelopes, a durable log
with consumer-group offsets, and the governance/semantic enrichment stage.

`InMemoryLog` is the reference/test broker. In production, `KafkaLog` (not
included) implements the same `EventLog` protocol on Kafka/Redpanda: topics map
1:1, `commit()` maps to consumer-group offset commits, `replay()` maps to
seeking a consumer to an offset. Nothing in the agent runtime polls: consumers
block on `EventLog.consume()` (Kafka long-poll / push), and agent loops resume
from their last committed offset after a crash.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field, replace
from typing import Any, Callable, Iterable, Protocol

SCHEMA_VERSION = "1.0"


# --------------------------------------------------------------------------- #
# Canonical topics. Naming: <domain>.<entity>.<past-tense-verb>
# --------------------------------------------------------------------------- #
class T:
    # Project / creative lifecycle (maps to master project Stages 0-6)
    TRACK_INGESTED = "media.track.ingested"
    MIR_EXTRACTED = "media.mir.extracted"
    TREATMENT_DRAFTED = "creative.treatment.drafted"
    TREATMENT_APPROVED = "creative.treatment.approved"
    BIBLE_LOCKED = "creative.visual_bible.locked"
    STORYBOARD_DRAFTED = "creative.storyboard.drafted"
    STORYBOARD_APPROVED = "creative.storyboard.approved"
    SHOT_COMPILED = "render.shot.compiled"
    RENDER_REQUESTED = "render.job.requested"
    RENDER_COMPLETED = "render.job.completed"
    RENDER_FAILED = "render.job.failed"
    QC_PASSED = "qc.artifact.passed"
    QC_FAILED = "qc.artifact.failed"
    QC_ESCALATED = "qc.artifact.escalated"
    CUT_ASSEMBLED = "post.cut.assembled"
    # Persona / social ops
    POST_SCHEDULED = "social.post.scheduled"
    POST_PUBLISHED = "social.post.published"
    DM_RECEIVED = "social.dm.received"
    COMMENT_BATCH = "social.comments.batched"
    TREND_SIGNAL = "social.trend.detected"
    # Control plane
    PLAN_PROPOSED = "control.plan.proposed"
    PLAN_APPROVED = "control.plan.approved"
    APPROVAL_REQUESTED = "control.approval.requested"
    APPROVAL_GRANTED = "control.approval.granted"
    APPROVAL_DENIED = "control.approval.denied"
    PREFERENCE_CHANGED = "control.preference.changed"
    TASK_ASSIGNED = "control.task.assigned"
    TASK_COMPLETED = "control.task.completed"
    TASK_FAILED = "control.task.failed"
    SAGA_COMPENSATE = "control.saga.compensate"
    POLICY_VIOLATION = "governance.policy.violated"
    DEAD_LETTER = "control.dead_letter"


@dataclass(frozen=True)
class Event:
    """Immutable envelope. `payload` must be JSON-serialisable.

    `causation_id` = id of the event that directly caused this one (chaining).
    `correlation_id` = id of the root workflow/saga (one per project run).
    `semantic` is written ONLY by the governance enricher (Layer 3).
    """

    type: str
    payload: dict[str, Any]
    source: str
    correlation_id: str
    causation_id: str | None = None
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    ts: float = field(default_factory=time.time)
    schema_version: str = SCHEMA_VERSION
    semantic: dict[str, Any] = field(default_factory=dict)

    def child(self, type: str, payload: dict[str, Any], source: str) -> "Event":
        """Event chaining: derive a follow-on event preserving lineage."""
        return Event(type=type, payload=payload, source=source,
                     correlation_id=self.correlation_id, causation_id=self.id)

    def digest(self) -> str:
        body = json.dumps(asdict(self), sort_keys=True, default=str)
        return hashlib.sha256(body.encode()).hexdigest()


class EventLog(Protocol):
    def publish(self, event: Event) -> int: ...
    def consume(self, group: str, topics: Iterable[str], timeout: float = 1.0) -> list[tuple[int, Event]]: ...
    def commit(self, group: str, offset: int) -> None: ...
    def replay(self, from_offset: int = 0, correlation_id: str | None = None) -> list[Event]: ...


class InMemoryLog:
    """Single-partition append-only log with consumer-group offsets.

    Blocking consume via a Condition variable: no busy polling.
    """

    def __init__(self, enricher: "GovernanceEnricher | None" = None) -> None:
        self._log: list[Event] = []
        self._offsets: dict[str, int] = {}
        self._cv = threading.Condition()
        self._enricher = enricher

    def publish(self, event: Event) -> int:
        if self._enricher:
            event = self._enricher.enrich(event)
        with self._cv:
            self._log.append(event)
            self._cv.notify_all()
            return len(self._log) - 1

    def consume(self, group: str, topics: Iterable[str], timeout: float = 1.0) -> list[tuple[int, Event]]:
        wanted = set(topics)
        match = (lambda t: True) if "*" in wanted else (lambda t: t in wanted)
        deadline = time.time() + timeout
        with self._cv:
            while True:
                start = self._offsets.get(group, 0)
                batch = [(i, e) for i, e in enumerate(self._log[start:], start) if match(e.type)]
                if batch or time.time() >= deadline:
                    return batch
                self._cv.wait(max(0.0, deadline - time.time()))

    def commit(self, group: str, offset: int) -> None:
        with self._cv:
            self._offsets[group] = max(self._offsets.get(group, 0), offset + 1)

    def replay(self, from_offset: int = 0, correlation_id: str | None = None) -> list[Event]:
        with self._cv:
            evs = self._log[from_offset:]
        return [e for e in evs if correlation_id is None or e.correlation_id == correlation_id]

    def __len__(self) -> int:
        return len(self._log)


# --------------------------------------------------------------------------- #
# Layer 3: Governance & Semantic Context (Metadata Change Log / Playbook)
# --------------------------------------------------------------------------- #
@dataclass
class AssetRecord:
    asset_id: str
    owner: str                       # human or agent id accountable for it
    parents: list[str] = field(default_factory=list)   # lineage
    quality: dict[str, float] = field(default_factory=dict)
    license: str = "unspecified"
    c2pa_manifest: str | None = None


class GovernanceEnricher:
    """Enriches raw events with lineage, ownership, quality and active policy
    ids before they reach any agent. Agents never see un-enriched events."""

    def __init__(self) -> None:
        self.assets: dict[str, AssetRecord] = {}
        self.active_policies: list[str] = []
        self._playbooks: dict[str, Callable[[Event], dict[str, Any]]] = {}

    def register_asset(self, rec: AssetRecord) -> None:
        self.assets[rec.asset_id] = rec

    def register_playbook(self, topic_prefix: str, fn: Callable[[Event], dict[str, Any]]) -> None:
        self._playbooks[topic_prefix] = fn

    def enrich(self, event: Event) -> Event:
        sem: dict[str, Any] = {"policies": list(self.active_policies)}
        aid = event.payload.get("asset_id")
        if aid and aid in self.assets:
            rec = self.assets[aid]
            sem["lineage"] = rec.parents
            sem["owner"] = rec.owner
            sem["quality"] = rec.quality
            sem["license"] = rec.license
        for prefix, fn in self._playbooks.items():
            if event.type.startswith(prefix):
                sem.update(fn(event))
        return replace(event, semantic=sem)
