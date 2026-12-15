"""Availability of the optional remote GPU worker.

The platform never depends on the worker: projects, documents, plans, approvals and every other connector work
the same whether it is online, asleep, busy or switched off. This module turns "can we reach it right now?" into
one of a few plain states, with short timeouts and a small cache so the UI can ask often without cost.

States: online · busy (accepting, jobs already running) · paused (refusing new jobs: paused on the workstation,
queue full or ComfyUI down) · offline (no answer) · unauthorized (token or address refused) ·
misconfigured (token variable not set here) · outbound_blocked (kill switch on: nothing is sent).
Only online and busy accept a job.
"""
from __future__ import annotations

import re
import threading
import time
from typing import Any

from .. import outbound
from ..connectors.base import adapter_for
from ..db.tables import Connector, utcnow
from .errors import Conflict, Invalid, NotFound

CACHE_SECONDS = 15.0
AVAILABLE = ("online", "busy")
JOB_ID_RX = re.compile(r"^gj_[0-9a-f]{16}$")
_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_LOCK = threading.Lock()


def _require_kind(c: Connector) -> None:
    if c.kind != "gpu_worker":
        raise Invalid(f"{c.name} is not a GPU worker connector.")


def probe(config: dict[str, Any]) -> dict[str, Any]:
    """Ask the worker once. Never raises: every failure becomes a state."""
    checked = utcnow().isoformat()
    base = {"checked_at": checked, "available": False, "detail": "", "gpu": None, "queue": None}
    if outbound.is_blocked():
        return {**base, "state": "outbound_blocked",
                "detail": "Outbound calls are switched off server-wide; the worker was not contacted."}
    try:
        h = adapter_for("gpu_worker", config).health()
    except Exception as exc:  # noqa: BLE001 - offline, DNS, timeout, bad JSON: all "offline"
        msg = str(exc)
        if "Environment variable" in msg:
            return {**base, "state": "misconfigured", "detail": msg}
        return {**base, "state": "offline", "detail": f"No answer from the worker: {msg[:200]}"}
    if h.get("http_status") in (401, 403):
        return {**base, "state": "unauthorized",
                "detail": f"The worker refused this server ({h['http_status']}): {h.get('message', '')}"}
    if h.get("worker") != "copm-gpu-worker":
        return {**base, "state": "offline", "detail": "Something answered at that address, but not the Co-PM worker."}
    state = "paused" if not h.get("accepting") else "busy" if h.get("busy") else "online"
    return {**base, "state": state, "available": state in AVAILABLE, "detail": h.get("reason", ""),
            "gpu": h.get("gpu"), "queue": h.get("queue"), "version": h.get("version")}


def health(c: Connector, fresh: bool = False) -> dict[str, Any]:
    _require_kind(c)
    now = time.monotonic()
    with _LOCK:
        hit = _CACHE.get(c.id)
    if hit and not fresh and now - hit[0] < CACHE_SECONDS and not outbound.is_blocked():
        return {**hit[1], "cached": True}
    res = probe(c.config)
    with _LOCK:
        _CACHE[c.id] = (now, res)
    return {**res, "cached": False}


def require_available(c: Connector) -> None:
    """Before an approval is spent on a GPU job: a fresh check. Refusing here keeps the approval valid."""
    h = health(c, fresh=True)
    if not h["available"]:
        raise Conflict(f"The GPU worker is {h['state']}: {h['detail'] or 'not accepting jobs'}. Nothing was sent and "
                       "the approval is still valid until it expires; run it again when the worker is available.",
                       worker=h)


def job_status(c: Connector, job_id: str) -> dict[str, Any]:
    _require_kind(c)
    if not JOB_ID_RX.match(job_id):
        raise NotFound(f"No GPU job {job_id}.")
    if outbound.is_blocked():
        raise Conflict("Outbound calls are switched off server-wide; the worker was not contacted.")
    try:
        return adapter_for("gpu_worker", c.config).job_status(job_id)
    except Exception as exc:  # noqa: BLE001
        raise Conflict(f"Could not get the job's status from the GPU worker: {str(exc)[:300]}") from exc


def clear_cache() -> None:
    with _LOCK:
        _CACHE.clear()
