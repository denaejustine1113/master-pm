"""File-based closed-loop validation: Execution -> Evaluation -> Feedback ->
Refinement across permission-isolated directories.

    /incoming/   Executor R/W   Validator R
    /critique/   Executor R     Validator R/W
    /approved/   Executor --    Validator W (on pass only)

Permissions are enforced by *capability handles* (`ScopedFS`) here; in
production enforce them below the agent: separate IAM roles / bucket prefixes
or POSIX uids + read-only bind mounts per container. Never rely on a prompt to
keep an executor out of /approved/.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import time
import uuid
from dataclasses import asdict, dataclass, field
from enum import Flag, auto
from pathlib import Path
from typing import Any, Callable

from .agents.base import EvaluationAgent, Verdict
from .events import Event, EventLog, T
from .governance import AuditLog


class P(Flag):
    NONE = 0
    R = auto()
    W = auto()
    RW = R | W


PERMS: dict[str, dict[str, P]] = {
    "executor":  {"incoming": P.RW, "critique": P.R,  "approved": P.NONE},
    "validator": {"incoming": P.R,  "critique": P.RW, "approved": P.W},
    "human":     {"incoming": P.R,  "critique": P.R,  "approved": P.R},
}


class ScopedFS:
    def __init__(self, root: Path, role: str) -> None:
        self.root, self.role = root, role

    def _check(self, area: str, need: P) -> Path:
        have = PERMS[self.role].get(area, P.NONE)
        if need & have != need:
            raise PermissionError(f"{self.role} lacks {need} on /{area}/")
        return self.root / area

    def write(self, area: str, name: str, data: str | bytes) -> Path:
        p = self._check(area, P.W) / name
        p.parent.mkdir(parents=True, exist_ok=True)
        (p.write_bytes if isinstance(data, bytes) else p.write_text)(data)
        return p

    def read(self, area: str, name: str) -> str:
        return (self._check(area, P.R) / name).read_text()

    def list(self, area: str, pattern: str = "*") -> list[Path]:
        return sorted(self._check(area, P.R).glob(pattern))

    def promote(self, src_area: str, name: str) -> Path:
        """Copy into /approved/: needs R on source and W on approved."""
        src = self._check(src_area, P.R) / name
        dst = self._check("approved", P.W) / name
        shutil.copy2(src, dst)
        return dst


@dataclass
class MetadataView:
    """7-field typed view attached to every artifact in the loop."""
    artifact_id: str
    task_id: str
    attempt: int
    status: str                    # incoming | critiqued | approved | escalated
    score: float
    failing_criteria: list[str]
    lineage: list[str]             # parent artifact ids (refs, keyframes, prior attempts)


@dataclass
class CritiqueReport:
    artifact_id: str
    attempt: int
    verdict: dict[str, Any]
    feedback: str
    executor_model: str
    validator_model: str
    ts: float = field(default_factory=time.time)


@dataclass
class LoopOutcome:
    status: str                     # approved | escalated
    attempts: int
    final_path: Path | None
    views: list[MetadataView]
    claim_link: str | None = None


class ClosedLoopValidator:
    MAX_ATTEMPTS = 3
    CRITIQUE_WINDOW = 2             # only the last 2 critiques are loaded into the executor's context

    def __init__(self, root: Path, evaluator: EvaluationAgent, log: EventLog, audit: AuditLog,
                 correlation_id: str, executor_model: str = "fast", validator_model: str = "frontier") -> None:
        for d in ("incoming", "critique", "approved"):
            (root / d).mkdir(parents=True, exist_ok=True)
        self.root, self.ev, self.log, self.audit, self.cid = root, evaluator, log, audit, correlation_id
        self.exec_fs, self.val_fs = ScopedFS(root, "executor"), ScopedFS(root, "validator")
        self.models = (executor_model, validator_model)

    def recent_critiques(self, task_id: str) -> list[CritiqueReport]:
        files = self.exec_fs.list("critique", f"{task_id}__*.json")[-self.CRITIQUE_WINDOW:]
        return [CritiqueReport(**json.loads(p.read_text())) for p in files]

    def run(self, task_id: str, task: str, execute: Callable[[str, list[CritiqueReport]], str],
            lineage: list[str] | None = None, ext: str = "txt") -> LoopOutcome:
        """`execute(task, last_two_critiques) -> artifact text`. For media, the
        artifact is a manifest pointing at the render URI and its QC metrics."""
        views: list[MetadataView] = []
        prev_ids: list[str] = list(lineage or [])
        for attempt in range(1, self.MAX_ATTEMPTS + 1):
            aid = f"{task_id}__a{attempt}"
            # 1 Execution (executor writes only to /incoming/)
            body = execute(task, self.recent_critiques(task_id))
            name = f"{aid}.{ext}"
            self.exec_fs.write("incoming", name, body)
            # 2 Evaluation (validator reads /incoming/)
            verdict: Verdict = self.ev.judge(self.val_fs.read("incoming", name), task)
            view = MetadataView(aid, task_id, attempt, "critiqued", verdict.score, verdict.failing(), prev_ids[:])
            # 3 Feedback generation (validator writes /critique/)
            rep = CritiqueReport(aid, attempt, {k: list(v) for k, v in verdict.items.items()}, verdict.feedback,
                                 *self.models)
            self.val_fs.write("critique", f"{task_id}__{attempt:02d}.json", json.dumps(asdict(rep)))
            self.audit.append("critique", "validator", {"artifact_id": aid, "score": verdict.score,
                                                        "failing": verdict.failing()})
            if verdict.passed:
                final = self.val_fs.promote("incoming", name)
                view.status = "approved"
                views.append(view)
                link = self._claim_link(aid)
                self.log.publish(Event(T.QC_PASSED, {"asset_id": aid, "task_id": task_id, "attempt": attempt,
                                                     "score": verdict.score, "uri": str(final),
                                                     "claim_link": link}, "validator", self.cid))
                return LoopOutcome("approved", attempt, final, views, link)
            views.append(view)
            prev_ids.append(aid)
            self.log.publish(Event(T.QC_FAILED, {"asset_id": aid, "task_id": task_id, "attempt": attempt,
                                                 "failing": verdict.failing()}, "validator", self.cid))
            # 4 Refinement happens on the next iteration with the last 2 critiques
        views[-1].status = "escalated"
        self.log.publish(Event(T.QC_ESCALATED, {"task_id": task_id, "attempts": self.MAX_ATTEMPTS,
                                                "last_failing": views[-1].failing_criteria}, "validator", self.cid))
        return LoopOutcome("escalated", self.MAX_ATTEMPTS, None, views)

    def _claim_link(self, artifact_id: str) -> str:
        """Ownership transfer to the human creator: a single-use token that,
        when redeemed, re-assigns the asset's `owner` in the governance
        registry from the agent to the human and writes the transfer to audit."""
        token = uuid.uuid4().hex
        self.audit.append("claim_link_issued", "validator", {"artifact_id": artifact_id, "token_sha256": hashlib.sha256(token.encode()).hexdigest()})
        return f"claim://{artifact_id}?t={token}"
