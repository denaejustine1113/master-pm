"""Server-wide outbound kill switch.

When blocked, nothing leaves this server: no LLM call (Anthropic, OpenRouter) and no connector call
(MCP over stdio or HTTP, REST). The dry-run connector keeps working because it never leaves the process.

Enforced at the lowest layer: every network-capable adapter method and every LLM client method calls
`require_outbound()` before any I/O (tests/test_outbound.py checks this statically and at runtime).
The guard, the brain and jobs also check earlier so users get a clear message instead of a failure.

State: the database row `platformsetting['outbound']`, mirrored in memory for the hot path.
`PM_ALLOW_OUTBOUND=false` in the environment locks it blocked; the UI cannot re-enable it.
"""
from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from typing import Any


class OutboundBlocked(RuntimeError):
    """An outbound call was attempted while the kill switch is on."""


@dataclass
class _State:
    blocked: bool = False
    changed_at: str = ""
    changed_by: str = ""
    lock: threading.Lock = field(default_factory=threading.Lock)


_STATE = _State()


def env_locked() -> bool:
    return os.environ.get("PM_ALLOW_OUTBOUND", "true").strip().lower() in ("false", "0", "no", "off")


def is_blocked() -> bool:
    return env_locked() or _STATE.blocked


def require_outbound(what: str) -> None:
    if is_blocked():
        why = "locked off by the server's configuration (PM_ALLOW_OUTBOUND=false)" if env_locked() \
            else "switched off by the director"
        raise OutboundBlocked(f"Outbound calls are {why}: {what} was not sent.")


def status() -> dict[str, Any]:
    return {"blocked": is_blocked(), "locked_by_env": env_locked(), "changed_at": _STATE.changed_at,
            "changed_by": _STATE.changed_by}


def _apply(blocked: bool, changed_at: str, changed_by: str) -> None:
    with _STATE.lock:
        _STATE.blocked, _STATE.changed_at, _STATE.changed_by = blocked, changed_at, changed_by


def load(s) -> None:  # noqa: ANN001 - sqlmodel Session
    """At startup: restore the last saved state (a blocked switch stays blocked across restarts)."""
    from .db.tables import PlatformSetting
    row = s.get(PlatformSetting, "outbound")
    if row:
        _apply(bool(row.value.get("blocked")), row.updated_at.isoformat(), row.updated_by)
    else:
        _apply(False, "", "")


def set_blocked(s, blocked: bool, actor: str = "director") -> dict[str, Any]:  # noqa: ANN001
    """Blocking takes effect immediately. Re-enabling is refused while the environment locks it."""
    from .db.tables import PlatformSetting, utcnow
    from .domain import audit
    from .domain.auth import who
    from .domain.errors import Conflict
    if not blocked and env_locked():
        raise Conflict("Outbound calls are locked off by the server's configuration (PM_ALLOW_OUTBOUND=false). "
                       "The server owner must change .env and restart.")
    if blocked:
        _apply(True, utcnow().isoformat(), who(actor))          # memory first: in force before the write
    row = s.get(PlatformSetting, "outbound") or PlatformSetting(key="outbound")
    was = bool(row.value.get("blocked"))
    row.value, row.updated_at, row.updated_by = {"blocked": blocked}, utcnow(), who(actor)
    s.add(row)
    if was != blocked:
        audit.record(s, None, actor, "outbound.blocked" if blocked else "outbound.allowed",
                     {"blocked": blocked})
    s.commit()
    _apply(blocked, row.updated_at.isoformat(), row.updated_by)
    return status()
