"""Append-only, hash-chained audit log + in-process event bus for live updates (SSE)."""
from __future__ import annotations

import asyncio
import hashlib
import json
import threading
from typing import Any

from sqlmodel import Session, select

from ..db.tables import AuditEvent
from .auth import OWNER_ROLE, current
from .locks import lock_audit


class EventBus:
    """Fan-out of audit events to SSE subscribers (single process, thread-safe).

    Subscribers live on the server's event loop; events may be published from
    worker threads (sync endpoints, job runners), so delivery goes through
    `loop.call_soon_threadsafe`.
    """

    def __init__(self) -> None:
        self._subs: dict[asyncio.Queue, asyncio.AbstractEventLoop] = {}
        self._lock = threading.Lock()

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=500)
        with self._lock:
            self._subs[q] = asyncio.get_running_loop()
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        with self._lock:
            self._subs.pop(q, None)

    @staticmethod
    def _offer(q: asyncio.Queue, payload: dict[str, Any]) -> None:
        try:
            q.put_nowait(payload)
        except asyncio.QueueFull:
            pass

    def publish(self, payload: dict[str, Any]) -> None:
        with self._lock:
            subs = list(self._subs.items())
        for q, loop in subs:
            try:
                loop.call_soon_threadsafe(self._offer, q, payload)
            except RuntimeError:          # loop closed
                self.unsubscribe(q)


BUS = EventBus()


def _hash(body: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


def record(s: Session, project_id: str | None, actor: str, event: str, data: dict[str, Any] | None = None) -> AuditEvent:
    """Append to the chain (callers commit). Linear because appends are serialized: WRITE_LOCK on SQLite,
    a transaction-scoped advisory lock on Postgres."""
    lock_audit(s)                                        # Postgres: one appender at a time (until commit)
    last = s.exec(select(AuditEvent).order_by(AuditEvent.seq.desc()).limit(1)).first()
    prev = last.hash if last else "GENESIS"
    data = dict(data or {})
    u = current()
    if actor == OWNER_ROLE and u and "user" not in data:   # director events name the signed-in owner
        data["user"] = u.username
    ev = AuditEvent(project_id=project_id, actor=actor, event=event, data=data, prev_hash=prev)
    s.add(ev)
    s.flush()                                            # assigns seq
    ev.hash = _hash(_body(ev, prev))
    s.add(ev)
    BUS.publish({"seq": ev.seq, "project_id": project_id, "event": event, "actor": actor, "data": ev.data,
                 "at": ev.at.isoformat()})
    return ev


def _body(ev: AuditEvent, prev: str) -> dict[str, Any]:
    # Timestamp without tz suffix: SQLite returns naive datetimes, so the hash input must match both ways.
    return {"seq": ev.seq, "project_id": ev.project_id, "at": ev.at.strftime("%Y-%m-%dT%H:%M:%S"),
            "actor": ev.actor, "event": ev.event, "data": ev.data, "prev": prev}


def verify(s: Session) -> dict[str, Any]:
    prev = "GENESIS"
    n = 0
    for ev in s.exec(select(AuditEvent).order_by(AuditEvent.seq)):
        n += 1
        if ev.prev_hash != prev:
            return {"ok": False, "entries": n, "problem": f"chain broken at seq {ev.seq}"}
        if _hash(_body(ev, prev)) != ev.hash:
            return {"ok": False, "entries": n, "problem": f"entry {ev.seq} was modified"}
        prev = ev.hash
    return {"ok": True, "entries": n, "problem": ""}
