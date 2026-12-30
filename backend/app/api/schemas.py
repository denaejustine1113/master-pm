"""Response models for the main screens, so the OpenAPI contract (and generated TS types) is precise.

`extra="allow"` keeps any additional fields the services add, so a model can never silently drop data.
"""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class Open(BaseModel):
    model_config = ConfigDict(extra="allow")


# ---------------------------------------------------------------- shared
class RuleResult(Open):
    rule: str
    name: str
    severity: Literal["block", "warn"]
    status: Literal["pass", "fail", "n/a"]
    message: str = ""


class Budget(Open):
    currency: str
    ceiling: float
    spent: float
    committed: float
    simulated: float = 0.0
    remaining: float
    llm_budget: float = 0.0
    llm_spent: float = 0.0
    llm_remaining: float = 0.0


class EffortAdvice(Open):
    mode: Literal["standard_high", "ultrathink", "ultracode_single_task"]
    allowed: bool = True
    keyword: str = ""
    requires_confirmation: bool = False
    slice_test_first: bool = False
    reasons: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------- turn
class NextMove(Open):
    """The one thing to do next. Worked out live, the same way everywhere it is shown."""
    kind: Literal["drift", "late", "decision", "step", "done"]
    title: str
    why: str
    page: str                                # below /p/{project}
    step_key: str = ""


class TurnState(Open):
    milestone: str
    summary: str
    locked: list[str]
    pending: list[str]


class TurnAction(Open):
    title: str
    deliverable: str = ""
    body: str = ""
    step_key: str = ""
    reasoning: Optional[str] = None


class TurnEffort(Open):
    mode: Literal["standard_high", "ultrathink", "ultracode_single_task"]
    requires_confirmation: bool
    note: str
    keyword: Optional[str] = None
    slice_test_first: bool = False
    recommendations: list[str] = []


class TurnChecks(Open):
    cost: str
    risks: list[str]
    rules: list[RuleResult]
    effort: TurnEffort


class TurnDecision(Open):
    question: str
    kind: Literal["approve_action", "approval_gate", "approve_job", "choice", "input", "open"]
    options: list[str]
    ref: str = ""


class BrainExcerpt(Open):
    document_id: str
    filename: str
    chunk_id: int
    chars: int
    text: str


class BrainContext(Open):
    """Exactly what the brain was shown for this turn (retrieved document excerpts), and the caps applied."""
    terms: list[str]
    excerpts: list[BrainExcerpt]
    chars: int
    cap: int
    k: int


class ChatChange(Open):
    """One change proposed in the chat, exactly as it would be made."""
    kind: Literal["fact", "step", "new_step", "due_date", "instructions", "part"]
    label: str
    before_text: str
    after_text: str
    blocked: str = ""                        # why it can't be made right now
    page: str = ""                           # where to unblock it, below /p/{project}
    made: str = ""
    error: str = ""


class Proposal(Open):
    status: Literal["waiting", "changed", "declined", "undone", "blocked"]
    changes: list[ChatChange]
    left_out: int = 0                        # what Claude proposed that doesn't fit this project


class Turn(Open):
    turn_id: str
    at: str
    user_message: str = ""
    state: TurnState
    action: TurnAction
    checks: TurnChecks
    next_decision: TurnDecision
    next_move: Optional[NextMove] = None     # what it was when this turn was written; the overview has the current one
    reply: Optional[str] = None
    brain_error: Optional[str] = None
    brain_context: Optional[BrainContext] = None
    proposal: Optional[Proposal] = None


# ---------------------------------------------------------------- action card
class ActionRow(Open):
    id: str
    project_id: str
    connector_id: str
    connector_name: str
    tool: str
    params: dict[str, Any]
    digest: str
    side_effect: Literal["read_only", "llm", "paid", "dispatch", "destructive"]
    estimated_cost: float
    cost_basis: str
    asset_key: Optional[str] = None
    requested_by: Literal["director", "pm_agent", "subagent", "background"]
    note: str = ""
    status: Literal["blocked", "pending_approval", "auto_approved", "approved", "executing", "succeeded", "failed",
                    "rejected", "expired", "superseded"]
    blocked_reasons: list[str]
    rule_results: list[RuleResult]
    result: dict[str, Any]
    revised_from: Optional[str] = None
    created_at: str
    updated_at: str
    executed_at: Optional[str] = None


class CardConnector(Open):
    name: str
    kind: str
    purpose: str


class CardTool(Open):
    name: str
    description: str
    side_effect: str


class CardCost(Open):
    estimate: float
    basis: str
    currency: str
    budget_remaining_before: float
    budget_remaining_after: float


class ApprovalRow(Open):
    id: str
    target_type: str
    target_id: str
    decision: Literal["approve", "reject"]
    confirmation: str = ""
    digest: str = ""
    decided_by: str
    note: str = ""
    decided_at: str
    expires_at: Optional[str] = None
    consumed: bool


class CardRejection(Open):
    by: str
    reason: str
    at: str


class CardRetry(Open):
    attempts: int
    cap: int


class ActionCard(Open):
    action: ActionRow
    connector: CardConnector
    tool: CardTool
    params: dict[str, Any]
    cost: CardCost
    rule_results: list[RuleResult]
    blocked_reasons: list[str]
    needs_confirmation: bool
    confirm_phrase: str
    approval: Optional[ApprovalRow] = None
    dry_run: bool
    superseded_by: Optional[str] = None
    rejection: Optional[CardRejection] = None
    retry: Optional[CardRetry] = None


class Inbox(Open):
    budget: Budget
    cards: list[ActionCard]


# ---------------------------------------------------------------- gates
class ChecklistItem(Open):
    id: str
    item: str
    checked: bool


class OpenStep(Open):
    key: str
    title: str
    drifting: bool


class Gate(Open):
    key: str
    title: str
    description: str
    status: Literal["BLOCKED", "NOT_READY", "READY", "PASSED"]
    rule_results: list[RuleResult]
    checklist: list[ChecklistItem]
    locks: list[str]
    passed_at: Optional[str] = None
    approved_by: str = ""
    approval_note: str = ""
    history: list[dict[str, Any]]
    open_steps: list[OpenStep]               # not settled before this gate; passing it anyway needs a reason


# ---------------------------------------------------------------- plan
class PlanRow(Open):
    id: str
    project_id: str
    version: int
    status: Literal["draft", "locked"]
    locked_at: Optional[str] = None
    amendments: list[dict[str, Any]]
    source: dict[str, Any]
    created_at: str
    updated_at: str


class PlanStep(Open):
    id: str
    plan_id: str
    key: str
    parent_key: Optional[str] = None
    kind: Literal["milestone", "step", "gate"]
    title: str
    description: str
    deliverables: list[str]
    owner: Literal["me", "pm_agent", "tool"]
    effort: Literal["standard_high", "ultrathink", "ultracode_single_task"]
    gate_key: Optional[str] = None
    approval: str
    depends_on: list[str]
    status: Literal["todo", "in_progress", "blocked", "done", "cut", "skipped"]
    raw_status: str
    priority: Literal["high", "normal", "low"]
    mandatory: bool
    order_index: int
    notes: str
    completes_on: str = ""
    due_on: Optional[str] = None


class MilestoneSummary(Open):
    key: str
    title: str
    state: Literal["done", "current", "upcoming"]
    counts: dict[str, int]
    gate_key: Optional[str] = None


class PlanView(Open):
    plan: PlanRow
    steps: list[PlanStep]
    milestones: list[MilestoneSummary]


# ---------------------------------------------------------------- overview
class OverviewGate(Open):
    key: str
    title: str
    status: Literal["BLOCKED", "NOT_READY", "READY", "PASSED"]
    passed_at: Optional[str] = None


class OverviewPlan(Open):
    exists: bool
    status: Optional[Literal["draft", "locked"]] = None
    version: int
    steps: dict[str, int]
    milestones: list[MilestoneSummary]


class OverviewFindings(Open):
    open: dict[str, int]
    total: int


class TopGoal(Open):
    """The standing #1 goal of every project."""
    title: str
    aim: str
    earns: Optional[str] = None              # how the current plan makes money; empty: it doesn't say; null: not known


class PartsStage(Open):
    phase: Literal["none", "make", "join", "try", "turn_on", "on"]
    parts: int
    working: int


class RunningStage(Open):
    status: Literal["none", "running", "closed"]
    items: int


class Stages(Open):
    build: PartsStage
    running: RunningStage


class Overview(Open):
    project: dict[str, Any]
    top_goal: TopGoal
    budget: Budget
    kickoff: Optional[dict[str, Any]] = None
    gates: list[OverviewGate]
    plan: OverviewPlan
    findings: OverviewFindings
    actions: dict[str, int]
    assets: dict[str, int]
    last_turn: Optional[dict[str, Any]] = None
    stages: Stages
    next_move: NextMove
    also: list[NextMove]                     # what else is waiting on the director, most pressing first
    also_more: int


# ---------------------------------------------------------------- brain + jobs
class LongPromptPrice(Open):
    """The price of a whole request once its prompt reaches this many tokens."""
    from_tokens: int
    input_per_mtok: float
    output_per_mtok: float


class BrainModel(Open):
    id: str
    input_per_mtok: float
    output_per_mtok: float
    default: bool = False
    long_prompt: Optional[LongPromptPrice] = None


class ModelsSource(Open):
    """live: the provider's own list for this account. Otherwise the list built into this version of the app."""
    live: bool
    provider: str
    checked_at: Optional[str] = None


class BrainStatus(Open):
    enabled: bool
    connected: bool = True                   # false: the server has no API key, so no call to Claude can work
    key_command: str = ""                    # the command that adds one on this install, when there is one
    model: Optional[str] = None
    llm_budget: float
    llm_spent: float
    llm_remaining: float
    calls: int
    fallbacks: str
    models: list[BrainModel] = []
    models_source: ModelsSource
    model_available: bool = True             # false: the provider no longer offers the saved model to this account
    upgrade: Optional[BrainModel] = None     # a newer version in the saved model's tier; never applied by itself


class JobCard(Open):
    job: dict[str, Any]
    counts: dict[str, dict[str, int]]
    brain: BrainStatus
    estimate: dict[str, Any]
    warnings: list[str]
    confirm_phrase: str
    next: str
    items: Optional[list[dict[str, Any]]] = None


# ---------------------------------------------------------------- plan builder
class BuildReading(Open):
    total: int
    done: int
    failed: list[dict[str, str]]


class BuildCoverage(Open):
    document_id: str
    name: str
    sections: int
    read: int
    state: Literal["full", "part", "not_read", "unreadable"]


class BuildDirection(Open):
    title: str
    summary: str
    why: str
    tradeoffs: str
    earns: str = ""
    first_moves: list[str]
    sources: list[str]


class BuildDated(Open):
    text: str
    sources: list[str]


class BuildPosition(Open):
    source: str
    says: str


class BuildDisagreement(Open):
    topic: str
    positions: list[BuildPosition]


class BuildDirections(Open):
    directions: list[BuildDirection]
    recommended: int
    why_recommended: str
    disagreements: list[BuildDisagreement]
    dated: list[BuildDated]
    assumptions: list[str]


class SuggestedAnswer(Open):
    answer: str
    why: str


class BuildStep(Open):
    title: str
    description: str
    done_when: str
    deliverables: list[str]
    owner: Literal["me", "pm_agent", "tool"]
    generates: bool
    fixed: bool                              # added by Co-PM because a checkpoint needs it
    origin: Literal["documents", "plan", "suggestion", "copm"]
    sources: list[str]
    asks: str = ""                           # the question the director answers to finish this step
    options: list[SuggestedAnswer] = []


class BuildStage(Open):
    title: str
    description: str
    gate: Optional[str] = None
    gate_title: str
    steps: list[BuildStep]


class BuildQuestion(Open):
    question: str
    why: str
    sources: list[str]
    options: list[SuggestedAnswer] = []


class BuildProposal(Open):
    summary: str
    earns: str = ""                          # empty: the plan doesn't say how it makes money
    stages: list[BuildStage]
    questions: list[BuildQuestion]
    assumptions: list[str]
    not_placed: list[str]
    moved: list[str]                         # generating steps held back until after the first checkpoint


class PlanBuild(Open):
    id: str
    status: Literal["proposed", "full_running", "read_review", "directions_ready", "draft_ready", "interrupted",
                    "budget_stopped", "completed", "cancelled"]
    stage: Literal["read", "merge", "write"]
    mode: Literal["documents", "research", "existing_plan"]
    answers: dict[str, str]
    cancel_requested: bool
    error: str
    llm_cap: float
    spent: float
    estimate: float                          # upper bound for what is left to do
    warnings: list[str]
    created_at: str
    reading: BuildReading
    coverage: list[BuildCoverage]
    not_picked: list[str]
    directions: Optional[BuildDirections] = None
    chosen: Optional[int] = None             # position in `directions`; -1 when the director described their own
    comment: str
    fell_back: bool                          # the documents didn't say what is wanted, so directions were suggested
    proposal: Optional[BuildProposal] = None
    has_draft_plan: bool
    brain: BrainStatus
    confirm_phrase: str


# ---------------------------------------------------------------- questions only the director can answer
class Question(Open):
    id: str                                  # step:<key> or finding:<id>
    kind: Literal["step", "missing_input", "contradiction", "question"]
    step_key: str                            # the plan step it finishes, if there is one
    question: str
    why: str
    options: list[SuggestedAnswer]
    recommended: Optional[int] = None        # position in `options`
    answer: str
    answered: bool


class SuggestCost(Open):
    base: float
    per_question: float


class QuestionsView(Open):
    questions: list[Question]
    maybe: list[str]                         # the director's own steps that may turn out to be questions
    max_items: int                           # most one call for suggestions covers
    suggest_cost: SuggestCost                # upper bound
    brain_enabled: bool
    llm_remaining: float


class AuthStatus(Open):
    owner_exists: bool


class AuthUser(Open):
    id: str
    username: str
    display_name: str
    role: str
    client_ip: str | None = None        # /me only: the address approvals and the audit log record for you
    https: bool | None = None           # /me only: whether the server sees this request as HTTPS


class AssetFileOut(Open):
    id: str
    version: int
    filename: str
    original_name: str
    size_bytes: int
    sha256: str
    mime: str
    uploaded_by: str
    created_at: str


class AssetFileList(Open):
    files: list[AssetFileOut]
    max_upload_mb: int


class OutboundStatus(Open):
    blocked: bool
    locked_by_env: bool
    changed_at: str = ""
    changed_by: str = ""


# ---------------------------------------------------------------- assignments + check-ins
class StepRef(Open):
    key: str
    title: str
    kind: Literal["step", "gate"]


class MilestoneRef(Open):
    key: str
    title: str


class AssignmentRow(Open):
    key: str
    title: str
    description: str
    milestone: str
    owner: Literal["me", "pm_agent", "tool"]
    status: Literal["todo", "in_progress", "blocked", "done", "skipped"]
    mandatory: bool
    due_on: Optional[str] = None
    late: bool
    drifting: bool                           # on hold: the agent drifted and that isn't settled
    generates: bool
    waiting_on: list[StepRef]                # every step and checkpoint before this one that isn't done
    held: bool                               # generates, and something before it isn't done: its text is withheld
    assignment: Literal["none", "draft", "locked"]
    version: int
    platform: str
    check_ins: int
    last_verdict: Literal["", "on_track", "drifting", "cant_tell"]
    last_check_in_at: Optional[str] = None


class AssignmentsView(Open):
    plan: Literal["none", "draft", "locked"]
    next_move: NextMove
    also: list[NextMove]
    also_more: int
    milestones: list[MilestoneRef]
    steps: list[AssignmentRow]


class AssignmentFields(Open):
    platform: str
    goal: str
    deliverables: list[str]
    off_limits: list[str]
    done_when: str
    generates: bool


class AssignmentChange(Open):
    at: str
    by: str
    reason: str
    version: int
    before: dict[str, Any]


class AcceptedDrift(Open):
    at: str
    by: str
    reason: str
    check_in_id: str
    notes: list[str]


class CheckPoint(Open):
    kind: Literal["matches", "outside", "missing", "unclear"]
    note: str
    assignment_part: str
    quote: str                               # verified to be in the report; empty if it wasn't


class CheckResult(Open):
    verdict: Literal["on_track", "drifting", "cant_tell"]
    adjusted: str                            # why Co-PM changed Claude's overall answer, if it did
    summary: str
    points: list[CheckPoint]
    done_when_met: Literal["yes", "no", "cant_tell"]
    questions: list[str]
    next_move: str
    message: str


class CheckInRow(Open):
    id: str
    assignment_version: int
    text: str
    filename: str
    verdict: Literal["", "on_track", "drifting", "cant_tell"]
    result: Optional[CheckResult] = None
    error: str
    cost: float
    created_at: str
    checked_at: Optional[str] = None


class CheckCost(Open):
    base: float
    per_1000_chars: float


class AssignmentView(AssignmentRow):
    plan: Literal["draft", "locked"]
    fixed_generates: bool                    # the plan itself says it makes the final work or spends
    fields: AssignmentFields
    locked_at: Optional[str] = None
    changes: list[AssignmentChange]
    accepted: list[AcceptedDrift]
    step_changed: bool                       # the plan step was amended after the assignment was locked
    text: str                                # what to paste into the outside tool; empty until locked and released
    history: list[CheckInRow]
    brain_enabled: bool
    llm_remaining: float
    check_cost: CheckCost
    max_report: int


class ReportText(Open):
    filename: str
    text: str


# ---------------------------------------------------------------- build it
class PartTest(Open):
    id: str
    text: str
    result: Literal["", "passed", "failed"]
    note: str
    by: Literal["", "you", "claude"]
    at: Optional[str] = None


class PartRow(Open):
    key: str
    name: str
    purpose: str
    maker: str
    needs: list[str]
    tests: list[PartTest]
    status: Literal["waiting", "to_make", "needs_tests", "failed", "testing", "look", "works"]
    version: int
    passed: int
    joined: bool
    approved_at: Optional[str] = None


class BuildRule(Open):
    id: str
    text: str
    answer: Literal["go", "ask", "never"]


class Tryout(Open):
    at: str
    what: str
    worked: bool
    note: str
    current: bool                            # it covered every part exactly as it is now


class BuildNext(Open):
    title: str
    why: str
    part: str


class BuildView(Open):
    parts: list[PartRow]
    phase: Literal["none", "make", "join", "try", "turn_on", "on"]
    rules: list[BuildRule]
    waiting_on: list[str]                    # checkpoints to pass before anything is made
    tryouts: list[Tryout]
    turned_on_at: Optional[str] = None
    next: Optional[BuildNext] = None
    brain_enabled: bool
    suggest_cost: float


class PartIdea(Open):
    name: str
    purpose: str
    maker: str
    needs: list[str]                         # names, not keys: nothing is saved yet
    tests: list[str]


class PartWork(Open):
    version: int
    at: str
    text: str
    restored_from: Optional[int] = None


class PartRef(Open):
    key: str
    name: str


class PartUse(PartRef):
    works: bool


class PartView(PartRow):
    work: list[PartWork]                     # newest first
    fix: str                                 # what to send back; empty unless a test failed
    waiting_on: list[str]
    text: str                                # its instructions; empty while a checkpoint is still ahead
    uses: list[PartUse]
    used_by: list[PartRef]
    others: list[PartRef]
    brain_enabled: bool
    llm_remaining: float
    check_cost: CheckCost
    max_report: int


# ---------------------------------------------------------------- keep it running
class RoutineDone(Open):
    due_on: str
    at: str
    how: Literal["done", "skipped"]
    note: str
    title: str = ""


class PieceProblem(Open):
    rule: str
    note: str
    quote: str


class PieceResult(Open):
    problems: list[PieceProblem]             # each one backed by words from the piece
    unsure: list[PieceProblem]
    fix: str


class Piece(Open):
    text: str
    at: str
    result: Optional[PieceResult] = None
    accepted: bool


class RoutineRow(Open):
    id: str
    title: str
    who: str
    every: Literal["once", "day", "week", "month"]
    due_on: str
    state: Literal["fix", "late", "due", "later"]
    log: list[RoutineDone]
    piece: Optional[Piece] = None


class RoutineIdeaItem(Open):
    title: str
    who: str
    every: Literal["once", "day", "week", "month"]
    due_on: str


class RoutineIdea(Open):
    finished: str
    measure: str
    items: list[RoutineIdeaItem]


class MoneyMonth(Open):
    month: str                               # YYYY-MM
    income: float
    spent: float
    kept: float


class MoneyTrend(Open):
    kind: Literal["none", "early", "up", "down", "flat"]
    text: str


class MoneyRow(Open):
    id: str
    on_date: str
    kind: Literal["in", "out"]
    amount: float
    note: str


class MoneyView(Open):
    currency: str
    months: list[MoneyMonth]
    trend: MoneyTrend
    entries: list[MoneyRow]


class RoutineAdvice(Open):
    text: str
    title: str
    at: str


class RunningView(Open):
    status: Literal["none", "running", "closed"]
    not_ready: list[str]                     # what is still open before the project counts as finished
    finished: str
    measure: str
    started_at: Optional[str] = None
    closed_at: Optional[str] = None
    suggested: Optional[RoutineIdea] = None  # the four answers filled in from the plan, until the routine starts
    items: list[RoutineRow]
    log: list[RoutineDone]
    money: MoneyView
    advice: Optional[RoutineAdvice] = None
    brain_enabled: bool
    ask_cost: float


# ---------------------------------------------------------------- import a whole project
class ImportStarted(Open):
    import_id: str


class ImportGroup(Open):
    id: str
    name: str
    source: str                              # Claude | ChatGPT | Files
    description: str = ""
    note: str = ""
    counts: dict[str, int]                   # items by kind


class ImportItem(Open):
    id: str
    group: str                               # "" when the upload doesn't say which project it belongs to
    kind: Literal["instructions", "memory", "file", "chat"]
    name: str
    source: str
    date: str = ""
    size: int


class ImportSkipped(Open):
    path: str
    reason: str


class ImportContents(Open):
    import_id: str
    groups: list[ImportGroup]
    items: list[ImportItem]
    skipped: list[ImportSkipped]
    skipped_total: int


class ImportResult(Open):
    added: int
    already_there: int
    not_readable: list[str]                  # kept in the project, but Co-PM can't read their text
