"""Packs: domain knowledge as data, never as platform code.

A pack declares document roles, required inputs, modes, contradiction topics,
deprecated APIs, state-document schemas, asset lifecycles, gates, rules and a
plan template. Projects activate one or more packs (priority order). The
platform core stays domain-agnostic; a music-video pack, for example, is just
another JSON file uploaded later.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlmodel import Session

from ..db.tables import Pack
from .errors import Invalid


class RoleSpec(BaseModel):
    role: str
    keywords: list[str] = Field(default_factory=list)
    extensions: list[str] = Field(default_factory=list)


class DeprecatedSpec(BaseModel):
    name: str
    patterns: list[str]
    note: str = ""
    replacement: str = ""


class TopicSpec(BaseModel):
    topic: str
    pattern: str                      # regex; captured groups are the stated value


class RequiredInput(BaseModel):
    key: str
    label: str
    satisfied_when: dict[str, Any]    # rules expression over the kickoff context


class ModeSpec(BaseModel):
    id: str
    label: str
    when: dict[str, Any]
    note: str = ""


class StateDocSpec(BaseModel):
    name: str
    title: str = ""
    json_schema: dict[str, Any] = Field(default_factory=dict, alias="schema")
    initial: dict[str, Any] = Field(default_factory=dict)

    model_config = {"populate_by_name": True}


class Transition(BaseModel):
    from_: str = Field(alias="from")
    to: str
    requires: dict[str, Any] | None = None
    message: str = ""

    model_config = {"populate_by_name": True}


class Lifecycle(BaseModel):
    initial: str
    statuses: list[str]
    transitions: list[Transition]
    approved_statuses: list[str] = Field(default_factory=list)


class ChecklistItem(BaseModel):
    id: str
    item: str


class GateSpec(BaseModel):
    key: str
    title: str
    description: str = ""
    rules: list[str] = Field(default_factory=list)
    checklist: list[ChecklistItem] = Field(default_factory=list)
    locks: list[str] = Field(default_factory=list)     # state docs frozen once the gate passes


class RuleSpec(BaseModel):
    key: str
    name: str
    description: str = ""
    severity: Literal["block", "warn"] = "block"
    scope: Literal["action", "gate", "asset_transition", "plan", "state"] = "gate"
    applies_when: dict[str, Any] | None = None
    check: dict[str, Any]
    message: str = ""


class TemplateStep(BaseModel):
    title: str
    description: str = ""
    deliverables: list[str] = Field(default_factory=list)
    owner: Literal["me", "pm_agent", "tool"] = "pm_agent"
    effort: Literal["standard_high", "ultrathink", "ultracode_single_task"] = "standard_high"
    approval: str = ""
    mandatory: bool = False
    priority: Literal["high", "normal", "low"] = "normal"
    completes_on: Literal["", "documents_present", "kickoff_run", "findings_settled", "plan_drafted", "plan_locked"] = ""


class TemplateMilestone(BaseModel):
    key: str
    title: str
    description: str = ""
    steps: list[TemplateStep] = Field(default_factory=list)
    gate: str | None = None                            # gate placed at the end of this milestone


class PackSpec(BaseModel):
    id: str
    name: str
    version: str = "1"
    description: str = ""
    document_roles: list[RoleSpec] = Field(default_factory=list)
    known_tools: list[str] = Field(default_factory=list)
    deprecated: list[DeprecatedSpec] = Field(default_factory=list)
    contradiction_topics: list[TopicSpec] = Field(default_factory=list)
    required_inputs: list[RequiredInput] = Field(default_factory=list)
    modes: list[ModeSpec] = Field(default_factory=list)
    state_docs: list[StateDocSpec] = Field(default_factory=list)
    lifecycles: dict[str, Lifecycle] = Field(default_factory=dict)
    gates: list[GateSpec] = Field(default_factory=list)
    rules: list[RuleSpec] = Field(default_factory=list)
    plan_template: list[TemplateMilestone] = Field(default_factory=list)
    subagent_task_kinds: list[str] = Field(default_factory=list)


def load_builtin_packs(s: Session, packs_dir: Path) -> list[str]:
    ids = []
    for f in sorted(packs_dir.glob("*/pack.json")):
        spec = PackSpec.model_validate(json.loads(f.read_text(encoding="utf-8")))
        row = s.get(Pack, spec.id) or Pack(id=spec.id, name=spec.name)
        row.name, row.version, row.description, row.builtin = spec.name, spec.version, spec.description, True
        row.spec = spec.model_dump(mode="json", by_alias=True)
        s.add(row)
        ids.append(spec.id)
    s.commit()
    return ids


def register_pack(s: Session, data: dict[str, Any]) -> Pack:
    try:
        spec = PackSpec.model_validate(data)
    except Exception as exc:  # pydantic ValidationError
        raise Invalid(f"Pack does not match the pack schema: {exc}") from exc
    existing = s.get(Pack, spec.id)
    if existing and existing.builtin:
        raise Invalid(f"{spec.id} is a built-in pack; upload under a new id.")
    row = existing or Pack(id=spec.id, name=spec.name)
    row.name, row.version, row.description = spec.name, spec.version, spec.description
    row.spec = spec.model_dump(mode="json", by_alias=True)
    s.add(row)
    return row


def merged_spec(s: Session, pack_ids: list[str]) -> PackSpec:
    """Merge active packs in priority order (earlier wins on key clashes)."""
    specs = []
    for pid in pack_ids:
        row = s.get(Pack, pid)
        if row is None:
            raise Invalid(f"Unknown pack {pid}.")
        specs.append(PackSpec.model_validate(row.spec))
    if not specs:
        return PackSpec(id="none", name="none")

    def by_key(attr: str, key: str) -> list:
        seen, out = set(), []
        for sp in specs:
            for item in getattr(sp, attr):
                k = getattr(item, key)
                if k not in seen:
                    seen.add(k)
                    out.append(item)
        return out

    first = lambda attr: next((getattr(sp, attr) for sp in specs if getattr(sp, attr)), [])  # noqa: E731
    lifecycles: dict[str, Lifecycle] = {}
    for sp in reversed(specs):
        lifecycles.update(sp.lifecycles)
    return PackSpec(
        id="+".join(sp.id for sp in specs), name=" + ".join(sp.name for sp in specs),
        document_roles=by_key("document_roles", "role"),
        known_tools=sorted({t for sp in specs for t in sp.known_tools}),
        deprecated=by_key("deprecated", "name"),
        contradiction_topics=by_key("contradiction_topics", "topic"),
        required_inputs=by_key("required_inputs", "key"),
        modes=first("modes"), state_docs=by_key("state_docs", "name"), lifecycles=lifecycles,
        gates=first("gates"), rules=by_key("rules", "key"), plan_template=first("plan_template"),
        subagent_task_kinds=sorted({k for sp in specs for k in sp.subagent_task_kinds}),
    )
