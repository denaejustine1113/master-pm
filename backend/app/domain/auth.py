"""Single-owner local authentication and request attribution.

- Exactly one account: the owner (role ``director``). It is created from the command line
  (``python -m app.cli create-owner``), never from the browser, and never from ``.env``.
- Passwords: stdlib scrypt (memory-hard), per-user salt, constant-time compare.
- Sessions: random 256-bit token in an httpOnly SameSite=Strict cookie; only its SHA-256 is stored.
  Idle timeout and absolute lifetime both apply; logout and password reset revoke.
- Attribution: the auth middleware puts the signed-in user in a context variable. Domain code keeps
  using the role string ``"director"`` for permission checks; ``who()`` turns it into the username
  for approval rows and audit entries. Agent actors (pm_agent, subagent, background, system) pass through.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlmodel import Session, select

from ..db.tables import AuthSession, User, utcnow
from .errors import Conflict, Invalid

OWNER_ROLE = "director"
MIN_PASSWORD = 12
COOKIE = "pm_session"
_N, _R, _P, _DKLEN = 2 ** 15, 8, 1, 32


@dataclass(frozen=True)
class CurrentUser:
    id: str
    username: str
    display_name: str
    role: str
    ip: str = ""


CURRENT: ContextVar[CurrentUser | None] = ContextVar("pm_current_user", default=None)


def current() -> CurrentUser | None:
    return CURRENT.get()


def who(actor: str) -> str:
    """The name to record for an action: the signed-in owner for 'director', else the agent actor."""
    u = CURRENT.get()
    return u.username if (actor == OWNER_ROLE and u) else actor


def approval_fields(actor: str) -> dict[str, Any]:
    u = CURRENT.get()
    if actor == OWNER_ROLE and u:
        return {"decided_by": u.username, "decided_by_user_id": u.id, "client_ip": u.ip}
    return {"decided_by": actor}


# ------------------------------------------------------------------ passwords
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=_DKLEN, maxmem=64 * 1024 * 1024)
    enc = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return f"scrypt${_N}${_R}${_P}${enc(salt)}${enc(dk)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, want = stored.split("$")
        if algo != "scrypt":
            return False
        dk = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                            dklen=len(base64.b64decode(want)), maxmem=64 * 1024 * 1024)
        return hmac.compare_digest(dk, base64.b64decode(want))
    except (ValueError, TypeError):
        return False


_DUMMY = None


def _dummy_hash() -> str:
    global _DUMMY
    if _DUMMY is None:
        _DUMMY = hash_password(secrets.token_hex(16))
    return _DUMMY


def _check_password_policy(password: str, username: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise Invalid(f"Use at least {MIN_PASSWORD} characters.")
    if username and username.lower() in password.lower():
        raise Invalid("The password must not contain the username.")


# ------------------------------------------------------------------ the owner account
def owner(s: Session) -> User | None:
    return s.exec(select(User).where(User.role == OWNER_ROLE, User.active == True)).first()  # noqa: E712


def create_owner(s: Session, username: str, password: str, display_name: str = "") -> User:
    username = username.strip().lower()
    if not username or not username.replace("_", "").replace("-", "").replace(".", "").isalnum():
        raise Invalid("Username: letters, digits, dot, dash or underscore.")
    if s.exec(select(User).where(User.role == OWNER_ROLE)).first():
        raise Conflict("An owner account already exists. This platform has exactly one director; "
                       "use reset-password to change its password.")
    _check_password_policy(password, username)
    u = User(username=username, display_name=display_name.strip() or username, password_hash=hash_password(password))
    s.add(u)
    from . import audit
    audit.record(s, None, "system", "auth.owner_created", {"username": username})
    s.commit()
    return u


def reset_password(s: Session, username: str, password: str) -> User:
    u = s.exec(select(User).where(User.username == username.strip().lower())).first()
    if not u:
        raise Invalid(f"No account named {username}.")
    _check_password_policy(password, u.username)
    u.password_hash, u.password_changed_at = hash_password(password), utcnow()
    s.add(u)
    revoke_all(s, u.id, commit=False)
    from . import audit
    audit.record(s, None, "system", "auth.password_reset", {"username": u.username})
    s.commit()
    return u


# ------------------------------------------------------------------ sessions
def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def login(s: Session, username: str, password: str, ip: str, user_agent: str) -> tuple[User, str] | None:
    u = s.exec(select(User).where(User.username == (username or "").strip().lower(), User.active == True)).first()  # noqa: E712
    ok = verify_password(password or "", u.password_hash if u else _dummy_hash())   # same work either way
    from . import audit
    if not (u and ok):
        audit.record(s, None, "system", "auth.login_failed", {"username": (username or "")[:64], "ip": ip})
        s.commit()
        return None
    token = secrets.token_urlsafe(32)
    s.add(AuthSession(token_hash=_token_hash(token), user_id=u.id, ip=ip, user_agent=user_agent[:200]))
    audit.record(s, None, "system", "auth.login", {"username": u.username, "ip": ip})
    s.commit()
    return u, token


def resolve(s: Session, token: str | None, idle_hours: float, max_days: float, touch: bool = True) -> User | None:
    if not token:
        return None
    sess = s.exec(select(AuthSession).where(AuthSession.token_hash == _token_hash(token))).first()
    if not sess or sess.revoked:
        return None
    now = utcnow().replace(tzinfo=None)
    last, created = sess.last_seen_at.replace(tzinfo=None), sess.created_at.replace(tzinfo=None)
    if now - last > timedelta(hours=idle_hours) or now - created > timedelta(days=max_days):
        sess.revoked = True
        s.add(sess)
        s.commit()
        return None
    u = s.get(User, sess.user_id)
    if not u or not u.active:
        return None
    if touch and (now - last).total_seconds() > 60:
        sess.last_seen_at = utcnow()
        s.add(sess)
        s.commit()
    return u


def logout(s: Session, token: str | None) -> None:
    if not token:
        return
    sess = s.exec(select(AuthSession).where(AuthSession.token_hash == _token_hash(token))).first()
    if sess and not sess.revoked:
        sess.revoked = True
        s.add(sess)
        from . import audit
        u = s.get(User, sess.user_id)
        audit.record(s, None, "system", "auth.logout", {"username": u.username if u else ""})
        s.commit()


def revoke_all(s: Session, user_id: str | None = None, commit: bool = True) -> int:
    q = select(AuthSession).where(AuthSession.revoked == False)  # noqa: E712
    if user_id:
        q = q.where(AuthSession.user_id == user_id)
    n = 0
    for sess in s.exec(q):
        sess.revoked = True
        s.add(sess)
        n += 1
    if commit:
        s.commit()
    return n


# ------------------------------------------------------------------ login throttling (in memory)
class Throttle:
    """At most `limit` failed logins per IP per `window` seconds, and `global_limit` overall."""

    def __init__(self, limit: int = 5, window: float = 900, global_limit: int = 30):
        self.limit, self.window, self.global_limit = limit, window, global_limit
        self.fails: dict[str, list[float]] = {}

    def _recent(self, key: str) -> list[float]:
        now = time.monotonic()
        xs = [t for t in self.fails.get(key, []) if now - t < self.window]
        self.fails[key] = xs
        return xs

    def blocked(self, ip: str) -> float:
        """Seconds to wait, or 0."""
        for key, lim in ((ip, self.limit), ("*", self.global_limit)):
            xs = self._recent(key)
            if len(xs) >= lim:
                return round(self.window - (time.monotonic() - xs[0]), 0)
        return 0

    def fail(self, ip: str) -> None:
        for key in (ip, "*"):
            self._recent(key).append(time.monotonic())

    def clear(self, ip: str) -> None:
        self.fails.pop(ip, None)
