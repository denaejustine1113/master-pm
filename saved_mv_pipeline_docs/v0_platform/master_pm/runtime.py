"""Runtime infrastructure: saga orchestration, resource-aware GPU scheduling,
and sandbox output redirection."""
from __future__ import annotations

import os
import tempfile
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator

from .events import Event, EventLog, T
from .governance import AuditLog
from .llm import rough_tokens


# --------------------------------------------------------------------------- #
# Saga: ordered steps with compensations, executed in reverse on failure.
# --------------------------------------------------------------------------- #
@dataclass
class SagaStep:
    name: str
    action: Callable[[dict[str, Any]], Any]
    compensate: Callable[[dict[str, Any]], None] | None = None


class SagaFailed(Exception):
    def __init__(self, step: str, cause: Exception, compensated: list[str]) -> None:
        super().__init__(f"saga failed at {step}: {cause}; compensated {compensated}")
        self.step, self.cause, self.compensated = step, cause, compensated


class Saga:
    """Example: cross-platform release = [reserve_credits, final_render, c2pa_sign,
    schedule_ig, schedule_tiktok, schedule_yt]. If schedule_yt fails, unschedule
    tiktok + ig, void signature, release credits. Published posts cannot be
    compensated, which is why `social.publish` is ActionGuard `always` and sits
    LAST in any saga, after every reversible step has succeeded."""

    def __init__(self, name: str, steps: list[SagaStep], log: EventLog, audit: AuditLog, correlation_id: str) -> None:
        self.name, self.steps, self.log, self.audit, self.cid = name, steps, log, audit, correlation_id

    def run(self, ctx: dict[str, Any]) -> dict[str, Any]:
        done: list[SagaStep] = []
        for s in self.steps:
            try:
                ctx[s.name] = s.action(ctx)
                done.append(s)
                self.audit.append("saga_step", self.name, {"step": s.name, "ok": True})
            except Exception as e:  # noqa: BLE001 - any failure triggers compensation
                comp = []
                for d in reversed(done):
                    if d.compensate:
                        self.log.publish(Event(T.SAGA_COMPENSATE, {"saga": self.name, "step": d.name},
                                               "saga", self.cid))
                        d.compensate(ctx)
                        comp.append(d.name)
                self.audit.append("saga_failed", self.name, {"step": s.name, "error": str(e), "compensated": comp})
                raise SagaFailed(s.name, e, comp) from e
        return ctx


# --------------------------------------------------------------------------- #
# Resource-aware scheduler: admission control on GPU memory + slots so that
# parallel render/QC fan-out never OOMs the host.
# --------------------------------------------------------------------------- #
@dataclass
class GPU:
    id: str
    mem_gb: float
    used_gb: float = 0.0
    jobs: int = 0
    max_jobs: int = 2


@dataclass
class ResourceScheduler:
    gpus: list[GPU]
    headroom_gb: float = 2.0              # never fill a card completely (fragmentation, CUDA ctx)
    cpu_slots: int = 8
    _cv: threading.Condition = field(default_factory=threading.Condition)
    _cpu_used: int = 0

    def _fit(self, need_gb: float) -> GPU | None:
        ok = [g for g in self.gpus if g.mem_gb - g.used_gb - self.headroom_gb >= need_gb and g.jobs < g.max_jobs]
        return min(ok, key=lambda g: g.mem_gb - g.used_gb - need_gb, default=None)   # best-fit

    def try_acquire(self, need_gb: float) -> GPU | None:
        with self._cv:
            g = self._fit(need_gb)
            if g:
                g.used_gb += need_gb
                g.jobs += 1
            return g

    @contextmanager
    def gpu(self, need_gb: float, timeout: float | None = None) -> Iterator[GPU]:
        if need_gb > max(g.mem_gb for g in self.gpus) - self.headroom_gb:
            raise MemoryError(f"job needs {need_gb} GB; no GPU can ever fit it - route to cloud lane")
        with self._cv:
            ok = self._cv.wait_for(lambda: self._fit(need_gb) is not None, timeout)
            if not ok:
                raise TimeoutError("GPU admission timeout")
            g = self._fit(need_gb)
            assert g
            g.used_gb += need_gb
            g.jobs += 1
        try:
            yield g
        finally:
            with self._cv:
                g.used_gb -= need_gb
                g.jobs -= 1
                self._cv.notify_all()

    @contextmanager
    def cpu(self) -> Iterator[None]:
        with self._cv:
            self._cv.wait_for(lambda: self._cpu_used < self.cpu_slots)
            self._cpu_used += 1
        try:
            yield
        finally:
            with self._cv:
                self._cpu_used -= 1
                self._cv.notify_all()


# --------------------------------------------------------------------------- #
# Sandbox output redirection
# --------------------------------------------------------------------------- #
REDIRECT_TOKENS = 50_000


def redirect_large_output(output: str, workdir: str | None = None, limit_tokens: int = REDIRECT_TOKENS) -> str:
    """Shell outputs above the limit never enter context: write to a temp file
    and return only its path plus a short head/tail preview."""
    if rough_tokens(output) <= limit_tokens:
        return output
    fd, path = tempfile.mkstemp(prefix="out_", suffix=".log", dir=workdir)
    with os.fdopen(fd, "w") as f:
        f.write(output)
    return (f"[output {rough_tokens(output)} tokens redirected to {path}]\n"
            f"head: {output[:300]!r}\ntail: {output[-300:]!r}\nUse fs.read with offsets or grep to inspect.")
