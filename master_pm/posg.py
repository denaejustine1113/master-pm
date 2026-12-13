"""POSG environment state s = <G, W, C, X, U>.

G: task-dependency DAG          W: worker registry (human + AI, caps, cost)
C: communication history        X: artifacts (pointers + lineage + scores)
U: stakeholder preference weights over {cost, speed, quality, compliance},
   time-indexed so non-stationary shifts are first-class.

The Manager only ever sees an *observation* o = observe(s) (partial: task
summaries, not artifact bodies; worker status, not worker transcripts).
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class TaskStatus(str, Enum):
    PENDING = "pending"         # deps unmet
    READY = "ready"             # deps met, unassigned
    ASSIGNED = "assigned"
    RUNNING = "running"
    IN_REVIEW = "in_review"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class Task:
    title: str
    details: str
    required_caps: set[str] = field(default_factory=set)
    id: str = field(default_factory=lambda: "t_" + uuid.uuid4().hex[:8])
    status: TaskStatus = TaskStatus.PENDING
    assignee: str | None = None
    parent: str | None = None              # decomposition tree
    depth: int = 0
    attempts: int = 0
    max_attempts: int = 3
    est_cost: float = 0.0
    est_minutes: float = 0.0
    irreversibility: str = "never"
    artifact_ids: list[str] = field(default_factory=list)
    rubric_id: str | None = None


class CycleError(ValueError):
    pass


class TaskGraph:
    """G. Edges u -> v mean v depends on u."""

    MAX_DEPTH = 3          # hierarchical decomposition limit
    MAX_CHILDREN = 8

    def __init__(self) -> None:
        self.tasks: dict[str, Task] = {}
        self.deps: dict[str, set[str]] = {}     # task -> prerequisites

    def add(self, t: Task) -> Task:
        self.tasks[t.id] = t
        self.deps.setdefault(t.id, set())
        self._refresh(t.id)
        return t

    def remove(self, tid: str) -> None:
        self.tasks.pop(tid)
        self.deps.pop(tid, None)
        for d in self.deps.values():
            d.discard(tid)
        for k in self.tasks:
            self._refresh(k)

    def _reachable(self, src: str, dst: str) -> bool:
        """Is dst a (transitive) prerequisite of src?"""
        stack, seen = [src], set()
        while stack:
            n = stack.pop()
            if n == dst:
                return True
            if n in seen:
                continue
            seen.add(n)
            stack.extend(self.deps.get(n, ()))
        return False

    def add_dependency(self, prereq: str, dependent: str) -> None:
        if prereq == dependent or self._reachable(prereq, dependent):
            raise CycleError(f"{prereq} -> {dependent} would create a cycle")
        self.deps[dependent].add(prereq)
        self._refresh(dependent)

    def remove_dependency(self, prereq: str, dependent: str) -> None:
        self.deps[dependent].discard(prereq)
        self._refresh(dependent)

    def _refresh(self, tid: str) -> None:
        t = self.tasks[tid]
        if t.status in (TaskStatus.PENDING, TaskStatus.READY):
            met = all(self.tasks[p].status is TaskStatus.DONE for p in self.deps[tid] if p in self.tasks)
            t.status = TaskStatus.READY if met else TaskStatus.PENDING

    def mark(self, tid: str, status: TaskStatus) -> None:
        self.tasks[tid].status = status
        if status is TaskStatus.DONE:
            for k, pre in self.deps.items():
                if tid in pre:
                    self._refresh(k)

    def ready(self) -> list[Task]:
        return [t for t in self.tasks.values() if t.status is TaskStatus.READY]

    def topo_order(self) -> list[str]:
        indeg = {k: len(v) for k, v in self.deps.items()}
        out, q = [], [k for k, d in indeg.items() if d == 0]
        while q:
            n = q.pop()
            out.append(n)
            for k, pre in self.deps.items():
                if n in pre:
                    indeg[k] -= 1
                    if indeg[k] == 0:
                        q.append(k)
        return out

    def complete(self) -> bool:
        return all(t.status in (TaskStatus.DONE, TaskStatus.CANCELLED) for t in self.tasks.values())


@dataclass
class Worker:
    id: str
    kind: str                      # "human" | "ai"
    caps: set[str]
    cost_per_task: float           # USD or credits
    latency_min: float             # expected minutes per task (humans >> AI)
    max_concurrent: int = 1
    active: int = 0
    gpu_gb: float = 0.0            # resource footprint per task, for the scheduler
    online: bool = True
    onboarded_at: float = field(default_factory=time.time)
    trust: float = 0.5             # updated from Reviewer outcomes; new workers start low

    def can_take(self, t: Task) -> bool:
        return self.online and self.active < self.max_concurrent and t.required_caps <= self.caps


@dataclass
class Message:
    sender: str
    recipient: str
    body: str
    ts: float = field(default_factory=time.time)
    task_id: str | None = None


@dataclass
class Artifact:
    id: str
    uri: str
    kind: str                      # shot_spec | keyframe | clip | caption | cut | ...
    producer: str
    task_id: str
    parents: list[str] = field(default_factory=list)
    scores: dict[str, float] = field(default_factory=dict)
    approved: bool = False


@dataclass
class Preferences:
    """U. Weights are normalised; history makes shifts auditable."""
    cost: float = 0.25
    speed: float = 0.25
    quality: float = 0.35
    compliance: float = 0.15
    history: list[tuple[float, dict[str, float]]] = field(default_factory=list)

    def as_dict(self) -> dict[str, float]:
        return {"cost": self.cost, "speed": self.speed, "quality": self.quality, "compliance": self.compliance}

    def shift(self, **w: float) -> None:
        self.history.append((time.time(), self.as_dict()))
        cur = self.as_dict() | w
        s = sum(cur.values()) or 1.0
        for k, v in cur.items():
            setattr(self, k, v / s)

    def utility(self, cost: float, minutes: float, quality: float, compliance: float,
                cost_scale: float = 10.0, time_scale: float = 120.0) -> float:
        return (self.quality * quality + self.compliance * compliance
                - self.cost * min(1.0, cost / cost_scale) - self.speed * min(1.0, minutes / time_scale))


@dataclass
class EnvState:
    G: TaskGraph = field(default_factory=TaskGraph)
    W: dict[str, Worker] = field(default_factory=dict)
    C: list[Message] = field(default_factory=list)
    X: dict[str, Artifact] = field(default_factory=dict)
    U: Preferences = field(default_factory=Preferences)
    t: int = 0                       # manager timestep

    def observe(self) -> dict[str, Any]:
        """Partial observation o_manager: summaries only."""
        return {
            "t": self.t,
            "tasks": {k: {"title": v.title, "status": v.status.value, "assignee": v.assignee,
                          "attempts": v.attempts, "deps": sorted(self.G.deps[k])} for k, v in self.G.tasks.items()},
            "workers": {k: {"kind": w.kind, "caps": sorted(w.caps), "busy": w.active, "online": w.online,
                            "cost": w.cost_per_task, "latency_min": w.latency_min, "trust": round(w.trust, 2)}
                        for k, w in self.W.items()},
            "recent_messages": [(m.sender, m.recipient, m.body[:120]) for m in self.C[-5:]],
            "preferences": self.U.as_dict(),
        }
