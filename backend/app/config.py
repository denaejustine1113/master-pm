"""Runtime settings (environment variables, no secrets stored here)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .proxy import parse_networks

REPO_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    home: Path                 # workspaces root (per-project files + pm.db)
    packs_dir: Path            # built-in pack data
    approval_ttl_minutes: int = 30
    session_idle_hours: float = 12
    session_max_days: float = 7
    trust_proxy: bool = False           # trust X-Forwarded-For/-Proto only behind the bundled reverse proxy
    trusted_proxies: tuple = ()         # PM_TRUSTED_PROXIES: CIDRs of our proxies; empty = the direct peer only
    cookie_secure: str = "auto"         # auto (Secure when the request came over https) | true | false
    allowed_origins: tuple[str, ...] = ("http://localhost:5173", "http://127.0.0.1:5173")
    database_url: str = ""              # PM_DB_URL (postgresql+psycopg://...); empty = SQLite file under home
    max_upload_mb: int = 200            # PM_MAX_UPLOAD_MB: asset uploads (nginx enforces the same limit)

    @property
    def db_url(self) -> str:
        return self.database_url or f"sqlite:///{self.home / 'pm.db'}"


def load_settings(home: str | Path | None = None, db_url: str | None = None) -> Settings:
    h = Path(home or os.environ.get("PM_HOME", REPO_ROOT / "workspaces")).resolve()
    h.mkdir(parents=True, exist_ok=True)
    origins = [o.strip().rstrip("/") for o in os.environ.get("PM_ALLOWED_ORIGINS", "").split(",") if o.strip()]
    if os.environ.get("PM_PUBLIC_URL"):
        origins.append(os.environ["PM_PUBLIC_URL"].strip().rstrip("/"))
    return Settings(home=h, packs_dir=Path(os.environ.get("PM_PACKS_DIR", REPO_ROOT / "packs")).resolve(),
                    approval_ttl_minutes=int(os.environ.get("PM_APPROVAL_TTL_MIN", "30")),
                    session_idle_hours=float(os.environ.get("PM_SESSION_IDLE_HOURS", "12")),
                    session_max_days=float(os.environ.get("PM_SESSION_MAX_DAYS", "7")),
                    cookie_secure=os.environ.get("PM_COOKIE_SECURE", "auto").lower(),
                    trust_proxy=os.environ.get("PM_TRUST_PROXY", "false").lower() == "true",
                    trusted_proxies=parse_networks(os.environ.get("PM_TRUSTED_PROXIES", "")),
                    allowed_origins=tuple(origins) or Settings.allowed_origins,
                    database_url=db_url if db_url is not None else _db_url_from_env(),
                    max_upload_mb=int(os.environ.get("PM_MAX_UPLOAD_MB", "200") or 200))


def _db_url_from_env() -> str:
    """PM_DB_URL wins. Otherwise, inside Docker Compose, build the URL from the separate POSTGRES_* settings
    so a password with special characters never has to be escaped by hand."""
    if os.environ.get("PM_DB_URL"):
        return os.environ["PM_DB_URL"]
    if os.environ.get("POSTGRES_HOST"):
        from sqlalchemy.engine import URL
        return URL.create("postgresql+psycopg", username=os.environ.get("POSTGRES_USER", "pm"),
                          password=os.environ.get("POSTGRES_PASSWORD", ""), host=os.environ["POSTGRES_HOST"],
                          port=int(os.environ.get("POSTGRES_PORT", "5432")),
                          database=os.environ.get("POSTGRES_DB", "pm")).render_as_string(hide_password=False)
    return ""
