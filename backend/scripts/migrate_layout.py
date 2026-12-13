"""Move workspaces to <PM_HOME>/projects/<id>/docs/... (dry run unless --apply). Back up PM_HOME first.

    PM_HOME=/path/to/workspaces python scripts/migrate_layout.py            # show what would move
    PM_HOME=/path/to/workspaces python scripts/migrate_layout.py --apply
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import load_settings  # noqa: E402
from app.db.session import Database  # noqa: E402
from app.domain.layout import migrate  # noqa: E402

if __name__ == "__main__":
    cfg = load_settings()
    db = Database(cfg.db_url)
    db.migrate()
    with db.write() as s:
        print(json.dumps(migrate(s, cfg.home, apply="--apply" in sys.argv), indent=2))
