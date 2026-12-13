"""Append-only, hash-chained audit log + in-process event bus for live updates (SSE)."""
from __future__ import annotations

import asyncio
import hashlib
import json
from typing import Any

from sqlmodel import Session, select

from ..db.tables import AuditEvent


class EventBus:
    """Fan-out of audit events to SSE subscribers (single process)."""

    def __init__(self) -> None:
        self._subs: set[asyncio.Queue] = set()

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=500)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)

    def publish(self, payload: dict[str, Any]) -> None:
        for q in list(self._subs):
            try:
                q.put_nowait(payload)
            except asyncio.QueueFull:
                pass


BUS = EventBus()


def _hash(body: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


def record(s: Session, project_id: str | None, actor: str, event: str, data: dict[str, Any] | None = None) -> AuditEvent:
    last = s.exec(select(AuditEvent).order_by(AuditEvent.seq.desc()).limit(1)).first()
    prev = last.hash if last else "GENESIS"
    ev = AuditEvent(project_id=project_id, actor=actor, event=event, data=data or {}, prev_hash=prev)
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
