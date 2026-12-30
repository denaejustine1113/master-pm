"""Which Claude models the brain can use, and what they cost.

The provider's own model list is the source, so new Claude versions appear without a code change:
- OpenRouter: the models this account may use under its own privacy settings, with prices.
- Anthropic: the models this key may use. That list has no prices, so a model is offered only once its price is
  known here (`BUILT_IN`); a budget cap must never rest on a guessed price.

The last good list is saved (`platformsetting['claude_models']`) and reused after a restart. Without one, or without an
API key, `BUILT_IN` is used. A refresh is free, sends no project data and obeys the outbound kill switch.
A project's saved model never changes by itself: `upgrade_for` only finds a newer version to offer the director.
"""
from __future__ import annotations

import logging
import os
import re
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

from ..outbound import is_blocked, require_outbound

log = logging.getLogger(__name__)

SETTING = "claude_models"
REFRESH_SECONDS, RETRY_SECONDS = 12 * 3600, 15 * 60
OLDEST = (4, 8)          # earlier versions don't take the requests this app sends
DEFAULT_MODEL = "claude-opus-5-5"    # until a live list says which Opus this account can use


@dataclass(frozen=True)
class Model:
    """USD per million tokens. `long_*` apply to the whole request once its prompt has `long_from` tokens."""
    id: str
    input: float
    output: float
    long_from: int = 0
    long_input: float = 0.0
    long_output: float = 0.0

    def price(self, prompt_tokens: float) -> tuple[float, float]:
        if self.long_from and prompt_tokens >= self.long_from:
            return self.long_input, self.long_output
        return self.input, self.output


BUILT_IN: dict[str, Model] = {m.id: m for m in (
    Model("claude-fable-5-2", 8.0, 40.0), Model("claude-opus-5-6", 4.0, 20.0), Model("claude-opus-5-5", 4.0, 20.0),
    Model("claude-opus-5", 5.0, 25.0), Model("claude-opus-4-8", 5.0, 25.0), Model("claude-sonnet-5-6", 2.0, 10.0),
    Model("claude-sonnet-5-5", 2.0, 10.0), Model("claude-sonnet-5", 2.0, 10.0),
    Model("claude-haiku-5-5", 0.10, 0.50, 100_000, 0.50, 2.50),
)}


def parse(model_id: str) -> tuple[str, tuple[int, int]] | None:
    """claude-opus-5-6 -> ("opus", (5, 6)). None for anything else: dated snapshots, -fast, :batch, other vendors."""
    m = re.fullmatch(r"claude-([a-z]+)-(\d{1,2})(?:-(\d{1,2}))?", model_id)
    return (m[1], (int(m[2]), int(m[3] or 0))) if m else None


def _supported(model_id: str) -> bool:
    p = parse(model_id)
    return p is not None and p[1] >= OLDEST


def _from_openrouter(row: dict[str, Any]) -> Model | None:
    mid = str(row.get("id", ""))
    if not mid.startswith("anthropic/"):
        return None
    mid = mid.removeprefix("anthropic/").replace(".", "-")
    if not _supported(mid):
        return None
    try:
        def usd(p: dict[str, Any], k: str) -> float:
            return round(float(p[k]) * 1_000_000, 6)
        p = row["pricing"]
        base = usd(p, "prompt"), usd(p, "completion")
        if min(base) <= 0:
            return None
        # Several long-prompt steps would be unusual; the dearest one from the lowest threshold never under-estimates.
        steps = [(int(o["min_prompt_tokens"]), usd({**p, **o}, "prompt"), usd({**p, **o}, "completion"))
                 for o in p.get("overrides") or [] if o.get("min_prompt_tokens")]
    except (KeyError, TypeError, ValueError):
        return None                                      # no usable price: don't offer it
    if not steps:
        return Model(mid, *base)
    return Model(mid, *base, min(x[0] for x in steps), max(x[1] for x in steps), max(x[2] for x in steps))


class ModelListing:
    """The provider's live model list. The only network access in this module."""

    def __init__(self, provider: str, transport: Any = None):
        self.provider, self.transport = provider, transport

    def fetch(self) -> list[Model]:
        require_outbound(f"The Claude model list ({self.provider})")
        if self.provider == "openrouter":
            import httpx
            with httpx.Client(timeout=20, transport=self.transport) as c:
                r = c.get("https://openrouter.ai/api/v1/models/user",
                          headers={"Authorization": f"Bearer {os.environ.get('OPENROUTER_API_KEY', '')}"})
                r.raise_for_status()
                found = [_from_openrouter(row) for row in r.json()["data"]]
        else:
            import anthropic
            with anthropic.Anthropic(timeout=20) as c:
                found = [BUILT_IN.get(m.id) for m in c.models.list(limit=100)]
        models = [m for m in found if m]
        if not models:
            raise RuntimeError("the list has no Claude model this app can use")
        return models


# ------------------------------------------------------------------ state: the last good list, in memory
@dataclass(frozen=True)
class _Live:
    provider: str
    checked_at: str
    models: dict[str, Model]


_live: _Live | None = None


def provider() -> str:
    """PM_LLM_PROVIDER: anthropic (default) or openrouter."""
    return "openrouter" if os.environ.get("PM_LLM_PROVIDER", "anthropic").lower() == "openrouter" else "anthropic"


def connected() -> bool:
    """Whether this server has a key (or another sign-in) for its provider. Says nothing about whether the key works."""
    names = ("OPENROUTER_API_KEY",) if provider() == "openrouter" else (
        "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "ANTHROPIC_FEDERATION_RULE_ID")
    return any(os.environ.get(n, "").strip() for n in names)


def _use(value: dict[str, Any] | None) -> None:
    global _live
    _live = None
    if value and value.get("provider") == provider():     # a list from the other provider says nothing about this one
        models = [Model(**m) for m in value["models"]]
        _live = _Live(value["provider"], value["checked_at"], {m.id: m for m in models})


def load(s) -> None:  # noqa: ANN001 - sqlmodel Session
    """At startup: the last good list, so a provider outage or a blocked kill switch loses nothing."""
    from ..db.tables import PlatformSetting
    row = s.get(PlatformSetting, SETTING)
    try:
        _use(row.value if row else None)
    except (KeyError, TypeError):
        log.warning("The saved Claude model list is unreadable; using the built-in list.")


def refresh(db, listing: ModelListing | None = None) -> bool:  # noqa: ANN001 - db.session.Database
    """Fetch, save and use the live list. On any failure the current list stays."""
    from ..db.tables import PlatformSetting, utcnow
    if is_blocked():
        return False
    listing = listing or ModelListing(provider())
    try:
        models = listing.fetch()                          # outside the write lock: this can take seconds
        value = {"provider": listing.provider, "checked_at": datetime.now(timezone.utc).isoformat(),
                 "models": [asdict(m) for m in models]}
        with db.write() as s:
            row = s.get(PlatformSetting, SETTING) or PlatformSetting(key=SETTING)
            row.value, row.updated_at, row.updated_by = value, utcnow(), "system"
            s.add(row)
            s.commit()
    except Exception as exc:  # network, auth, an unexpected reply: the app works without a refresh
        log.warning("Could not refresh the Claude model list (%s); keeping the current one.", type(exc).__name__)
        return False
    _use(value)
    return True


def start(db) -> threading.Thread | None:  # noqa: ANN001
    """Refresh now and then twice a day, in the background. Does nothing without an API key."""
    if not os.environ.get("OPENROUTER_API_KEY" if provider() == "openrouter" else "ANTHROPIC_API_KEY"):
        return None

    def loop() -> None:
        wait = threading.Event()
        while True:
            wait.wait(REFRESH_SECONDS if refresh(db) else RETRY_SECONDS)

    th = threading.Thread(target=loop, name="claude-models", daemon=True)
    th.start()
    return th


# ------------------------------------------------------------------ what the rest of the app asks
def usable() -> dict[str, Model]:
    """The models to offer, best tier first and newest first within a tier."""
    models = _live.models if _live else BUILT_IN
    best: dict[str, float] = {}
    for m in models.values():
        tier = parse(m.id)[0]
        best[tier] = max(best.get(tier, 0), m.output)
    order = sorted(models.values(), key=lambda m: (-best[parse(m.id)[0]], parse(m.id)[0],
                                                   [-v for v in parse(m.id)[1]]))
    return {m.id: m for m in order}


def source() -> dict[str, Any]:
    return {"live": _live is not None, "provider": provider(), "checked_at": _live.checked_at if _live else None}


def price(model_id: str, prompt_tokens: float = 0) -> tuple[float, float]:
    """USD per million tokens (input, output); a model that left the live list keeps its built-in price."""
    m = (_live.models.get(model_id) if _live else None) or BUILT_IN.get(model_id) or BUILT_IN[DEFAULT_MODEL]
    return m.price(prompt_tokens)


def _newest(tier: str) -> Model | None:
    same = [m for m in usable().values() if parse(m.id)[0] == tier]
    return max(same, key=lambda m: parse(m.id)[1], default=None)


def default_model() -> str:
    """What new projects start on: the newest Opus this account can use."""
    newest = _newest("opus") if _live else None
    return newest.id if newest else DEFAULT_MODEL


def upgrade_for(model_id: str) -> Model | None:
    """A newer version in the same tier, to offer. Only from a live list: the built-in one can't tell what this
    account may use."""
    p = parse(model_id)
    newest = _newest(p[0]) if _live and p else None
    return newest if newest and parse(newest.id)[1] > p[1] else None
