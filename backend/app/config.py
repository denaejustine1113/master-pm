"""Runtime settings (environment variables, no secrets stored here)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    home: Path                 # workspaces root (per-project files + pm.db)
    packs_dir: Path            # built-in pack data
    approval_ttl_minutes: int = 30

    @property
    def db_url(self) -> str:
        return f"sqlite:///{self.home / 'pm.db'}"


def load_settings(home: str | Path | None = None) -> Settings:
    h = Path(home or os.environ.get("PM_HOME", REPO_ROOT / "workspaces")).resolve()
    h.mkdir(parents=True, exist_ok=True)
    return Settings(home=h, packs_dir=Path(os.environ.get("PM_PACKS_DIR", REPO_ROOT / "packs")).resolve(),
                    approval_ttl_minutes=int(os.environ.get("PM_APPROVAL_TTL_MIN", "30")))
