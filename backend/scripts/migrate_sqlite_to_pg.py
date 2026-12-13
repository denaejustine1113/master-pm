"""Copy the SQLite database into an empty Postgres database, then verify counts and the audit chain.

    python scripts/migrate_sqlite_to_pg.py --from sqlite:////path/to/pm.db \\
        --to postgresql+psycopg://pm:<password>@127.0.0.1:5432/pm

Stop the backend first. The SQLite file is only read, never changed.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db.transfer import copy_sqlite_to_postgres  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="src", required=True)
    ap.add_argument("--to", dest="dst", required=True)
    a = ap.parse_args()
    report = copy_sqlite_to_postgres(a.src, a.dst)
    print(json.dumps({k: v for k, v in report.items()}, indent=2, default=str))
    sys.exit(0 if not report["mismatched"] and report["audit_chain"]["ok"] else 1)
