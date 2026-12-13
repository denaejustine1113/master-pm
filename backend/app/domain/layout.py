"""Move workspaces from the pre-phase-B layout (<home>/<project_id>/documents/...) to
<home>/projects/<project_id>/docs/... and update the stored paths. Idempotent; dry run by default."""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from sqlmodel import Session, select

from ..db.tables import Action, Document, Project


def plan_moves(s: Session, home: Path) -> list[dict[str, Any]]:
    moves = []
    for p in s.exec(select(Project)).all():
        old, new = home / p.id, home / "projects" / p.id
        if old.is_dir() and not new.exists():
            moves.append({"project": p.id, "from": str(old), "to": str(new)})
    return moves


def migrate(s: Session, home: Path, apply: bool = False) -> dict[str, Any]:
    moves = plan_moves(s, home)
    docs = [d for d in s.exec(select(Document)).all() if d.rel_path.startswith("documents/")]
    acts = [a for a in s.exec(select(Action)).all()
            if isinstance(a.result, dict) and str(a.result.get("stored_at", "")).split("/")[0] not in ("", "projects")]
    report = {"apply": apply, "move_dirs": moves, "document_paths": len(docs), "action_result_paths": len(acts)}
    if not apply:
        return report
    for m in moves:
        Path(m["to"]).parent.mkdir(parents=True, exist_ok=True)
        shutil.move(m["from"], m["to"])
        if (Path(m["to"]) / "documents").is_dir() and not (Path(m["to"]) / "docs").exists():
            (Path(m["to"]) / "documents").rename(Path(m["to"]) / "docs")
    for d in docs:
        d.rel_path = "docs/" + d.rel_path[len("documents/"):]
        s.add(d)
    for a in acts:
        a.result = {**a.result, "stored_at": f"projects/{a.result['stored_at']}"}
        s.add(a)
    s.commit()
    return report
