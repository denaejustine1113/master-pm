"""Project workspace (Baseline Part A, Step 1) and living state files.

Layout created for every project:

    00_MASTER_RULES.md                 constitution: 9 invariants + PM governance
    01_MODEL_ROUTING_AND_DIALECTS.md   routing tables + cinematography/dialect syntax
    project_bible.json                 living state (read before every action)
    shot_list.json                     living state (updated after every approved render)
    assets/audio_48k  assets/stems  assets/turnarounds  assets/drafts_480p  assets/finals_4k
    assets/keyframes  assets/slices
    documents/                         uploaded research, specs, briefs (context)
    .comanager/                        plan, gates, actions, synthesis, connectors, skills, audit log
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel

from .invariants import INVARIANTS
from .models import (ActionProposal, ConnectorSpec, DocumentRecord, Gate, MasterPlan, ProjectBible, ShotList,
                     SkillSpec, Synthesis, TurnResponse, now_iso)
from .routing import routing_markdown

ASSET_DIRS = ["audio_48k", "stems", "turnarounds", "drafts_480p", "finals_4k", "keyframes", "slices"]
M = TypeVar("M", bound=BaseModel)


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s or "project"


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def master_rules_markdown(project_name: str) -> str:
    inv = "\n".join(f"{n}. **{name}.** {text}" for n, (name, text) in INVARIANTS.items())
    return f"""# 00 - Master Rules: {project_name}

The constitution for this project. The co-manager reads this before every action.

## Role
Executive Producer & AI Pipeline Project Manager. Partner with the director interactively: no rushing ahead, no
guessing missing parameters, no unattended agent swarms across sessions, and no generation spend without an
explicit approval.

## The nine non-negotiable invariants
{inv}

## Effort & `ultracode` governance
- Default: standard interactive mode at `high` effort. One hard decision: `ultrathink` (single turn, no subagents).
- Never session-wide `/effort ultracode` or `"ultracode": true`.
- `ultracode:` only as a single-task keyword, after explicit confirmation, for: large document reconciliation,
  competing treatments + critic (optional), full-song prompt compilation + adversarial QA, large codebase audits.
- Forbidden: setup and small edits, co-authoring and Gates 1-4, any paid image/video endpoint or media MCP dispatch.
- Slice-test first (Chorus 1 before the full song); workflowSizeGuideline `small` during validation.

## Human-in-the-loop credit circuit breakers
- Read-only (reading files, beat grids, drafting prompts, estimating costs): auto-allow.
- Paid generation, API dispatch, destructive writes: explicit **YES** after the exact engine, parameters and
  estimated cost are shown. One YES covers one action; changed parameters need a new YES.
- Paid connectors stay on manual approval; background agents can never trigger spend.
- Retries capped at the project retry cap (2-3 per shot); per-song budget ceiling enforced.

## Four hard milestone gates (standard interactive mode only, never bypassed)
1. Gate 1 - Treatment spine, section motifs & quantized beat grid lock
2. Gate 2 - Character turnaround sheet & lighting / aspect ratio lock
3. Gate 3 - 30-second / 4-bar chorus draft proof (480p/720p)
4. Gate 4 - Full-song 1080p/4K batch render budget approval

## Response format for every working turn
1. Current milestone & state summary  2. Action / deliverable  3. Cost, risk, invariant & effort check
4. Next decision required from the director
"""


class AuditLog:
    """Append-only, hash-chained JSONL log. `verify()` detects edits or deletions."""

    def __init__(self, path: Path):
        self.path = path

    def _last_hash(self) -> str:
        if not self.path.exists():
            return "GENESIS"
        last = "GENESIS"
        with open(self.path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    last = json.loads(line)["hash"]
        return last

    def append(self, actor: str, event: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
        entries = self.read()
        rec = {"seq": len(entries) + 1, "at": now_iso(), "actor": actor, "event": event, "data": data or {},
               "prev": self._last_hash()}
        rec["hash"] = hashlib.sha256(json.dumps(rec, sort_keys=True).encode()).hexdigest()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, sort_keys=True) + "\n")
        return rec

    def read(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        with open(self.path, encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]

    def verify(self) -> tuple[bool, str]:
        prev = "GENESIS"
        for i, rec in enumerate(self.read(), 1):
            body = {k: v for k, v in rec.items() if k != "hash"}
            if rec.get("prev") != prev or rec.get("seq") != i:
                return False, f"chain broken at seq {i}"
            if hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest() != rec["hash"]:
                return False, f"entry {i} was modified"
            prev = rec["hash"]
        return True, "ok"


class ProjectMeta(BaseModel):
    project_id: str
    name: str
    created_at: str
    brain: str = "offline"              # offline | claude
    automation_stage: str = "interactive"   # interactive -> n8n -> code_state_machine (Part A, Step 5)


class Workspace:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.state = self.root / ".comanager"
        self.audit = AuditLog(self.state / "audit.jsonl")

    # ---------------------------------------------------------------- create
    @classmethod
    def create(cls, home: Path, name: str, project_id: str | None = None) -> "Workspace":
        pid = project_id or slugify(name)
        ws = cls(Path(home) / pid)
        if (ws.state / "project.json").exists():
            raise FileExistsError(f"project {pid} already exists")
        for d in ASSET_DIRS:
            (ws.root / "assets" / d).mkdir(parents=True, exist_ok=True)
        (ws.root / "documents").mkdir(parents=True, exist_ok=True)
        _atomic_write(ws.root / "00_MASTER_RULES.md", master_rules_markdown(name))
        _atomic_write(ws.root / "01_MODEL_ROUTING_AND_DIALECTS.md", routing_markdown())
        ws.save_meta(ProjectMeta(project_id=pid, name=name, created_at=now_iso()))
        ws.save_bible(ProjectBible(song_title=name))
        ws.save_shots(ShotList())
        ws.audit.append("system", "project.created", {"project_id": pid, "name": name})
        return ws

    # ---------------------------------------------------------------- generic io
    def _read(self, path: Path, model: type[M], default: M) -> M:
        if not path.exists():
            return default
        return model.model_validate_json(path.read_text(encoding="utf-8"))

    def _write(self, path: Path, obj: BaseModel) -> None:
        _atomic_write(path, obj.model_dump_json(indent=2))

    def _read_list(self, path: Path, model: type[M]) -> list[M]:
        if not path.exists():
            return []
        return [model.model_validate(x) for x in json.loads(path.read_text(encoding="utf-8"))]

    def _write_list(self, path: Path, items: list[BaseModel]) -> None:
        _atomic_write(path, json.dumps([i.model_dump(mode="json") for i in items], indent=2))

    # ---------------------------------------------------------------- meta
    def meta(self) -> ProjectMeta:
        return ProjectMeta.model_validate_json((self.state / "project.json").read_text(encoding="utf-8"))

    def save_meta(self, m: ProjectMeta) -> None:
        self._write(self.state / "project.json", m)

    # ---------------------------------------------------------------- living state
    def bible(self) -> ProjectBible:
        return self._read(self.root / "project_bible.json", ProjectBible, ProjectBible())

    def save_bible(self, b: ProjectBible) -> None:
        b.updated_at = now_iso()
        self._write(self.root / "project_bible.json", b)

    def shots(self) -> ShotList:
        return self._read(self.root / "shot_list.json", ShotList, ShotList())

    def save_shots(self, s: ShotList, bump: bool = True) -> None:
        if bump and (self.root / "shot_list.json").exists():
            s.version += 1
        s.updated_at = now_iso()
        self._write(self.root / "shot_list.json", s)

    # ---------------------------------------------------------------- co-manager state
    def documents(self) -> list[DocumentRecord]:
        return self._read_list(self.state / "documents.json", DocumentRecord)

    def save_documents(self, docs: list[DocumentRecord]) -> None:
        self._write_list(self.state / "documents.json", docs)

    def synthesis(self) -> Synthesis | None:
        p = self.state / "synthesis.json"
        return Synthesis.model_validate_json(p.read_text(encoding="utf-8")) if p.exists() else None

    def save_synthesis(self, s: Synthesis) -> None:
        self._write(self.state / "synthesis.json", s)

    def plan(self) -> MasterPlan | None:
        p = self.state / "plan.json"
        return MasterPlan.model_validate_json(p.read_text(encoding="utf-8")) if p.exists() else None

    def save_plan(self, p: MasterPlan) -> None:
        p.updated_at = now_iso()
        self._write(self.state / "plan.json", p)

    def gates(self) -> list[Gate]:
        return self._read_list(self.state / "gates.json", Gate)

    def save_gates(self, g: list[Gate]) -> None:
        self._write_list(self.state / "gates.json", g)

    def actions(self) -> list[ActionProposal]:
        return self._read_list(self.state / "actions.json", ActionProposal)

    def save_actions(self, a: list[ActionProposal]) -> None:
        self._write_list(self.state / "actions.json", a)

    def connectors(self) -> list[ConnectorSpec]:
        return self._read_list(self.state / "connectors.json", ConnectorSpec)

    def save_connectors(self, c: list[ConnectorSpec]) -> None:
        self._write_list(self.state / "connectors.json", c)

    def skills(self) -> list[SkillSpec]:
        return self._read_list(self.state / "skills.json", SkillSpec)

    def save_skills(self, s: list[SkillSpec]) -> None:
        self._write_list(self.state / "skills.json", s)

    def append_turn(self, t: TurnResponse) -> None:
        self.state.mkdir(parents=True, exist_ok=True)
        with open(self.state / "turns.jsonl", "a", encoding="utf-8") as f:
            f.write(t.model_dump_json() + "\n")

    def turns(self, limit: int = 50) -> list[TurnResponse]:
        p = self.state / "turns.jsonl"
        if not p.exists():
            return []
        lines = [line for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
        return [TurnResponse.model_validate_json(line) for line in lines[-limit:]]
