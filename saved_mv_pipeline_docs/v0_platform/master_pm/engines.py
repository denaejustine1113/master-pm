"""Lane -> video engine router, driven by config/engines.json.

Rules from the project docs that the router enforces:
  * Single-engine lock for lip-sync: once a performer's first Lane B shot is
    routed, every later Lane B shot for that performer uses the same engine,
    even if a fallback would otherwise be picked.
  * Banned/deprecated endpoints are never returned.
  * Expired engines (`expires` in the past) are skipped automatically.
  * Take duration is clamped to the lane's complexity ceiling.
"""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / "config" / "engines.json"


@dataclass
class Routing:
    lane: str
    engine: str
    max_take_s: float
    reason: str


class EngineRouter:
    def __init__(self, config_path: Path = DEFAULT_CONFIG, today: dt.date | None = None) -> None:
        self.cfg = json.loads(Path(config_path).read_text())
        self.today = today or dt.date.today()
        self.banned = set(self.cfg.get("banned_engines", []))
        self._lipsync_lock: dict[str, str] = {}      # char_id -> engine

    def _usable(self, e: dict) -> bool:
        exp = e.get("expires")
        return e["engine"] not in self.banned and (exp is None or dt.date.fromisoformat(exp) > self.today)

    def route(self, lane: str, *, char_id: str | None = None, condition: str | None = None,
              unavailable: set[str] = frozenset()) -> Routing:
        spec = self.cfg["lanes"][lane]
        primary = spec["primary"]
        cap = primary.get("max_take_s", 8)
        if spec.get("single_engine_lock") and char_id in self._lipsync_lock:
            eng = self._lipsync_lock[char_id]
            if eng in unavailable:
                raise RuntimeError(f"lip-sync engine {eng} locked for {char_id} is unavailable: escalate to director")
            return Routing(lane, eng, cap, f"single-engine lock for {char_id}")
        ok = lambda e: self._usable(e) and e["engine"] not in unavailable
        fallbacks = spec.get("fallbacks", [])
        pick = None
        if condition:                                   # a QC failure mode asks for a specific fallback
            pick = next(((f, f"fallback: {condition}") for f in fallbacks if f.get("when") == condition and ok(f)), None)
        if pick is None and ok(primary):
            pick = (primary, "primary")
        if pick is None:                                # primary down/expired: first usable fallback
            pick = next(((f, f"fallback: primary unusable ({f.get('when')})") for f in fallbacks if ok(f)), None)
        if pick:
            e, why = pick
            if spec.get("single_engine_lock") and char_id:
                self._lipsync_lock[char_id] = e["engine"]
            return Routing(lane, e["engine"], e.get("max_take_s", cap), why)
        raise RuntimeError(f"no usable engine for {lane}: escalate to director")
