"""Database tables (SQLite via SQLModel). Schema changes go through Alembic.

JSON columns hold structured, pack-defined data. Always reassign a JSON field
(never mutate it in place) so SQLAlchemy records the change.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import Any, Optional

from sqlalchemy import JSON, BigInteger, Column, Text
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def J(default=dict):  # noqa: N802 - JSON column helper
    return Field(default_factory=default, sa_column=Column(JSON, nullable=False))


class Project(SQLModel, table=True):
    id: str = Field(primary_key=True)
    name: str
    description: str = ""
    status: str = "active"                       # active | archived
    packs: list = J(list)                        # active pack ids, in priority order
    settings: dict = J(dict)                     # currency, budget_ceiling, retry_cap, approval_ttl_minutes
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Pack(SQLModel, table=True):
    id: str = Field(primary_key=True)
    name: str
    version: str = "1"
    description: str = ""
    builtin: bool = False
    spec: dict = J(dict)
    created_at: datetime = Field(default_factory=utcnow)


class Document(SQLModel, table=True):
    id: str = Field(default_factory=lambda: new_id("doc"), primary_key=True)
    project_id: str = Field(index=True, foreign_key="project.id")
    filename: str
    rel_path: str
    sha256: str = Field(index=True)
    mime: str = ""
    ext: str = ""
    size_bytes: int = 0
    role: str = "Other"
    role_confidence: float = 0.0
    role_reason: str = ""
    word_count: int = 0
    status: str = "uploaded"                     # uploaded | indexed | unsupported | failed
    error: str = ""
    meta: dict = J(dict)
    created_at: datetime = Field(default_factory=utcnow)


class Chunk(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    document_id: str = Field(index=True, foreign_key="document.id")
    project_id: str = Field(index=True)
    ordinal: int
    text: str = Field(sa_column=Column(Text, nullable=False))


class Finding(SQLModel, table=True):
    id: str = Field(default_factory=lambda: new_id("fnd"), primary_key=True)
    project_id: str = Field(index=True, foreign_key="project.id")
    kind: str                                    # goal | constraint | tool | contradiction | deprecated | missing_input
    text: str
    detail: dict = J(dict)
    source_doc_ids: list = J(list)
    status: str = "open"                         # open | resolved | dismissed
    resolution: str = ""
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Plan(SQLModel, table=True):
    id: str = Field(default_factory=lambda: new_id("plan"), primary_key=True)
    project_id: str = Field(index=True, foreign_key="project.id")
    version: int = 1
    status: str = "draft"                        # draft | locked
    locked_at: Optional[datetime] = None
    amendments: list = J(list)
    source: dict = J(dict)                       # template pack id, tailoring notes
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class PlanStep(SQLModel, table=True):
    id: str = Field(default_factory=lambda: new_id("stp"), primary_key=True)
    plan_id: str = Field(index=True, foreign_key="plan.id")
    key: str                                     # M1, M1.2, G1, X3
    parent_key: Optional[str] = None             # milestone key for steps / gates
    kind: str = "step"                           # milestone | step | gate
    title: str
    description: str = ""
    deliverables: list = J(list)
    owner: str = "pm_agent"                      # me | pm_agent | tool
    effort: str = "standard_high"                # standard_high | ultrathink | ultracode_single_task
    gate_key: Optional[str] = None               # the gate this step feeds (or the gate itself)
    approval: str = ""                           # "" | "YES per paid action" | "gate"
    depends_on: list = J(list)
    status: str = "todo"                         # todo | in_progress | blocked | done | cut
    priority: str = "normal"                     # high | normal | low
    mandatory: bool = False
    order_index: int = 0
    notes: str = ""
    completes_on: str = ""                       # documents_present | kickoff_run | findings_settled | plan_drafted | plan_locked
    due_on: Optional[date] = None                # the director's own target date; setting it is not a plan amendment


class Assignment(SQLModel, table=True):
    """What one outside AI agent or tool is asked to do: exactly one step of the locked plan."""
    id: str = Field(default_factory=lambda: new_id("asg"), primary_key=True)
    project_id: str = Field(index=True, foreign_key="project.id")
    plan_id: str = Field(index=True, foreign_key="plan.id")
    step_key: str                                # one assignment per step
    version: int = 1                             # bumped by every change after the lock
    status: str = "draft"                        # draft | locked
    platform: str = ""                           # where the agent runs: "ChatGPT", "Midjourney", ...
    goal: str = Field(default="", sa_column=Column(Text, nullable=False))
    deliverables: list = J(list)
    off_limits: list = J(list)
    done_when: str = Field(default="", sa_column=Column(Text, nullable=False))
    generates: bool = False                      # makes the final work, spends money or can't be undone: held back until
                                                 # everything before it is done
    step_text: str = Field(default="", sa_column=Column(Text, nullable=False))   # the plan step as it was at the lock
    changes: list = J(list)                      # [{at, by, reason, version, before}]
    accepted: list = J(list)                     # drift the director accepted: [{at, by, reason, check_in_id, notes}]
    locked_at: Optional[datetime] = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class CheckIn(SQLModel, table=True):
    """A report pasted back from an outside agent, and what the check against its assignment found."""
    id: str = Field(default_factory=lambda: new_id("chk"), primary_key=True)
    project_id: str = Field(index=True, foreign_key="project.id")
    assignment_id: str = Field(index=True, foreign_key="assignment.id")
    assignment_version: int
    text: str = Field(sa_column=Column(Text, nullable=False))
    filename: str = ""
    verdict: str = ""                            # "" (not checked) | on_track | drifting | cant_tell
    result: dict = J(dict)
    error: str = ""
    cost: float = 0.0
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))   # microseconds: keeps their order
    checked_at: Optional[datetime] = None


class Gate(SQLModel, table=True):
    id: str = Field(default_factory=lambda: new_id("gate"), primary_key=True)
    project_id: str = Field(index=True, foreign_key="project.id")
    key: str                                     # G1..Gn
    title: str
    description: str = ""
    order_index: int = 0
    criteria: dict = J(dict)                     # {rules: [...], checklist: [{id, item}], locks: [state doc names]}
    checklist_state: dict = J(dict)              # checklist id -> bool (ticked by the director)
    passed_at: Optional[datetime] = None
    approved_by: str = ""
    approval_note: str = ""
    history: list = J(list)


class StateDoc(SQLModel, table=True):
    id: str = Field(default_factory=lambda: new_id("st"), primary_key=True)
    project_id: str = Field(index=True, foreign_key="project.id")
    name: str
    version: int = 1
    data: dict = J(dict)
    updated_at: datetime = Field(default_factory=utcnow)


class StateDocVersion(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    state_doc_id: str = Field(index=True, foreign_key="statedoc.id")
    version: int
    data: dict = J(dict)
    changed_by: str = ""
    reason: str = ""
    created_at: datetime = Field(default_factory=utcnow)


class Asset(SQLModel, table=True):
    id: str = Field(default_factory=lambda: new_id("ast"), primary_key=True)
    project_id: str = Field(index=True, foreign_key="project.id")
    key: str                                     # user-facing id, unique per project
    kind: str = "item"
    title: str = ""
    uri: str = ""
    lifecycle: str = "default"
    status: str = ""
    tags: list = J(list)
    attributes: dict = J(dict)
    version: int = 1
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class AssetEvent(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    asset_id: str = Field(index=True, foreign_key="asset.id")
    from_status: str = ""
    to_status: str
    actor: str = ""
    note: str = ""
    data: dict = J(dict)
    at: datetime = Field(default_factory=utcnow)


class Connector(SQLModel, table=True):
    id: str = Field(default_factory=lambda: new_id("con"), primary_key=True)
    project_id: str = Field(index=True, foreign_key="project.id")
    name: str
    kind: str = "dryrun"                         # dryrun | mcp | http
    purpose: str = "other"                       # generation | assembly | tracking | storage | knowledge | other
    manifest: dict = J(dict)                     # {tools: [{name, side_effect, cost, description}]}
    config: dict = J(dict)                       # non-secret settings (endpoint, server name)
    approval_policy: str = "manual"              # manual (always for side effects) | auto (read-only only)
    status: str = "connected"                    # connected | disconnected | disabled
    created_at: datetime = Field(default_factory=utcnow)


class Action(SQLModel, table=True):
    id: str = Field(default_factory=lambda: new_id("act"), primary_key=True)
    project_id: str = Field(index=True, foreign_key="project.id")
    connector_id: str = Field(index=True)
    connector_name: str = ""
    tool: str
    params: dict = J(dict)
    digest: str = ""
    side_effect: str = "read_only"               # read_only | llm | paid | dispatch | destructive
    estimated_cost: float = 0.0
    cost_basis: str = ""
    asset_key: Optional[str] = None
    requested_by: str = "pm_agent"               # director | pm_agent | subagent | background
    note: str = ""
    status: str = "proposed"                     # see domain/guard.py STATUS
    blocked_reasons: list = J(list)
    rule_results: list = J(list)
    result: dict = J(dict)
    revised_from: Optional[str] = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    executed_at: Optional[datetime] = None


class Approval(SQLModel, table=True):
    id: str = Field(default_factory=lambda: new_id("apr"), primary_key=True)
    project_id: str = Field(index=True, foreign_key="project.id")
    target_type: str                             # action | gate | plan | build
    target_id: str = Field(index=True)
    decision: str                                # approve | reject
    confirmation: str = ""
    digest: str = ""
    decided_by: str = "director"                 # the signed-in owner's username (agents never approve)
    decided_by_user_id: Optional[str] = None
    client_ip: str = ""
    note: str = ""
    decided_at: datetime = Field(default_factory=utcnow)
    expires_at: Optional[datetime] = None
    consumed: bool = False


class BudgetEntry(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    project_id: str = Field(index=True, foreign_key="project.id")
    action_id: str = Field(index=True)
    kind: str                                    # committed | actual | simulated
    amount: float = 0.0
    currency: str = "USD"
    note: str = ""
    at: datetime = Field(default_factory=utcnow)


class AuditEvent(SQLModel, table=True):
    seq: Optional[int] = Field(default=None, primary_key=True)
    project_id: Optional[str] = Field(default=None, index=True)
    at: datetime = Field(default_factory=utcnow)
    actor: str = "system"
    event: str
    data: dict = J(dict)
    prev_hash: str = ""
    hash: str = ""


class Turn(SQLModel, table=True):
    id: str = Field(default_factory=lambda: new_id("trn"), primary_key=True)
    project_id: str = Field(index=True, foreign_key="project.id")
    user_message: str = ""
    response: dict = J(dict)
    at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))   # microseconds: orders same-second turns


class Job(SQLModel, table=True):
    id: str = Field(default_factory=lambda: new_id("job"), primary_key=True)
    project_id: str = Field(index=True, foreign_key="project.id")
    kind: str                                    # pack subagent_task_kinds
    title: str = ""
    instructions: str = Field(default="", sa_column=Column(Text, nullable=False))
    item_source: dict = J(dict)
    critic: bool = False
    status: str = "proposed"                     # see domain/jobs.py STATUSES
    effort: dict = J(dict)
    max_parallel: int = 4
    llm_cap: float = 0.0
    spent: float = 0.0
    slice_keys: list = J(list)
    cancel_requested: bool = False
    error: str = ""
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None


class JobItem(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    job_id: str = Field(index=True, foreign_key="job.id")
    key: str
    label: str = ""
    phase: str = "full"                          # slice | full
    status: str = "pending"                      # pending | succeeded | failed | skipped
    output: dict = J(dict)
    critic: dict = J(dict)
    cost: float = 0.0
    error: str = ""
    updated_at: datetime = Field(default_factory=utcnow)


class BuildPart(SQLModel, table=True):
    """One part of the thing being built. It is made somewhere else, then tested and approved here by itself."""
    id: str = Field(default_factory=lambda: new_id("prt"), primary_key=True)
    project_id: str = Field(index=True, foreign_key="project.id")
    key: str                                     # P1, P2 ... unique per project, never reused
    name: str
    purpose: str = Field(default="", sa_column=Column(Text, nullable=False))
    maker: str = ""                              # who makes it: "ChatGPT", "You", ...
    needs: list = J(list)                        # keys of the parts it uses
    tests: list = J(list)                        # [{id, text, result: ""|passed|failed, note, by: you|claude, at}]
    work: list = J(list)                         # [{version, at, text, restored_from}] oldest first
    fix: str = Field(default="", sa_column=Column(Text, nullable=False))   # what to send back, when a test failed
    revision: int = 1                            # goes up with every change, so an old tryout stops counting
    approved_at: Optional[datetime] = None
    joined_at: Optional[datetime] = None
    removed: bool = False
    order_index: int = 0
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Build(SQLModel, table=True):
    """What belongs to the whole build: the rules for working without the director, the tryouts, and the YES to turn it on."""
    project_id: str = Field(primary_key=True, foreign_key="project.id")
    rules: list = J(list)                        # [{id, text, answer: go|ask|never}]
    tryouts: list = J(list)                      # [{at, parts: {key: revision}, what, worked, note}]
    turned_on_at: Optional[datetime] = None
    updated_at: datetime = Field(default_factory=utcnow)


class Routine(SQLModel, table=True):
    """What happens once the work is delivered. Every project ends here: it keeps running, or it is closed."""
    project_id: str = Field(primary_key=True, foreign_key="project.id")
    status: str = "running"                      # running | closed
    finished: str = Field(default="", sa_column=Column(Text, nullable=False))
    measure: str = Field(default="", sa_column=Column(Text, nullable=False))
    advice: dict = J(dict)                       # Claude's latest idea: {text, title, at, status: waiting|added|dismissed}
    started_at: Optional[datetime] = None
    closed_at: Optional[datetime] = None
    updated_at: datetime = Field(default_factory=utcnow)


class RoutineItem(SQLModel, table=True):
    """One thing that has to keep happening, or one thing to do once."""
    id: str = Field(default_factory=lambda: new_id("rti"), primary_key=True)
    project_id: str = Field(index=True, foreign_key="project.id")
    title: str
    who: str = ""
    every: str = "week"                          # once | day | week | month
    due_on: Optional[date] = None                # null once a one-time item is done
    anchor_day: int = 0                          # monthly items: the day of the month they were set for
    active: bool = True
    log: list = J(list)                          # [{due_on, at, how: done|skipped, note}]
    piece: dict = J(dict)                        # the piece for this time, checked against the rules: {text, at, result, accepted}
    created_at: datetime = Field(default_factory=utcnow)


class MoneyEntry(SQLModel, table=True):
    """Income and costs the director records by hand. What Co-PM spends itself is in BudgetEntry."""
    id: str = Field(default_factory=lambda: new_id("mon"), primary_key=True)
    project_id: str = Field(index=True, foreign_key="project.id")
    on_date: date
    kind: str                                    # in | out
    amount: float
    note: str = ""
    created_at: datetime = Field(default_factory=utcnow)


def as_dict(row: SQLModel) -> dict[str, Any]:
    return row.model_dump(mode="json")


class User(SQLModel, table=True):
    """Local accounts. Today exactly one: the owner (role director). No external identity provider."""
    id: str = Field(default_factory=lambda: new_id("usr"), primary_key=True)
    username: str = Field(index=True, unique=True)
    display_name: str = ""
    password_hash: str
    role: str = "director"
    active: bool = True
    created_at: datetime = Field(default_factory=utcnow)
    password_changed_at: datetime = Field(default_factory=utcnow)


class AuthSession(SQLModel, table=True):
    """Server-side sessions. Only a SHA-256 of the cookie token is stored."""
    id: str = Field(default_factory=lambda: new_id("ses"), primary_key=True)
    token_hash: str = Field(index=True, unique=True)
    user_id: str = Field(index=True, foreign_key="user.id")
    created_at: datetime = Field(default_factory=utcnow)
    last_seen_at: datetime = Field(default_factory=utcnow)
    revoked: bool = False
    ip: str = ""
    user_agent: str = ""


class PlatformSetting(SQLModel, table=True):
    """Server-wide settings (not per project), e.g. the outbound kill switch."""
    key: str = Field(primary_key=True)
    value: dict = J(dict)
    updated_at: datetime = Field(default_factory=utcnow)
    updated_by: str = ""


class AssetFile(SQLModel, table=True):
    """A file stored for an asset under projects/<project_id>/assets/<asset_key>/v<version>_<name>."""
    id: str = Field(default_factory=lambda: new_id("afl"), primary_key=True)
    project_id: str = Field(index=True, foreign_key="project.id")
    asset_id: str = Field(index=True, foreign_key="asset.id")
    version: int
    filename: str                                # sanitized name as stored (original kept in original_name)
    original_name: str = ""
    rel_path: str                                # relative to the project folder
    size_bytes: int = Field(sa_column=Column(BigInteger, nullable=False))
    sha256: str
    mime: str = "application/octet-stream"
    uploaded_by: str = ""
    created_at: datetime = Field(default_factory=utcnow)
