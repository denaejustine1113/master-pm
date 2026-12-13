# Master Project Manager — System Specification v0.1

**What this is:** the co-manager platform that you and the agent team will use to run the master project (AI persona ops + end-to-end music video production). The five project PDFs define the *workload*: Stages 0–6, the Visual Bible, the canonical Shot JSON, CIDS gates and the compliance protocol. This document defines the *machine* that runs that workload.

**Reference code:** `master_pm/` (stdlib only, 31 tests passing, `python demo.py` runs the full music-video playbook dry).

---

## 0. Read this first: where the brief contradicts itself, and how I resolved it

The seven pillars pull from four different research systems (Magentic-UI, DeepFlow, Agyn, Fast.io/JetBrains). Taken literally they would give you **three orchestrators**: the Magentic-UI Orchestrator, the DeepFlow Manager, and the Agyn Manager. That is the biggest risk in the brief. Three planners with overlapping authority means no one owns a decision, and that is the Moral Crumple Zone failure the governance pillar is trying to prevent. The resolution:

| Concept from the brief | Role in this platform | Authority |
|---|---|---|
| **DeepFlow Manager (POSG)** | **The single orchestrator.** Owns the task graph G and is the only component that can assign work. | Plans, assigns, re-plans |
| **Magentic-UI** | **The human surface** on top of that Manager: co-planning, the ledger view, ActionGuard cards, take-control. Its "Orchestrator" *is* the Manager seen through the UI. | Nothing of its own. It renders the Manager's state and relays director input. |
| **Agyn team** | **The worker pool** for bounded autonomous runs. Its "Manager" is the same Manager, reached through the `manage` tool. | Executes assigned tasks only |
| **Fast.io closed loop** | **The acceptance protocol** at every artifact boundary | Validator alone can promote to `/approved/` |

Other places I deliberately push back on the brief:

1. **Scale.** Kafka, POSG and differential privacy are sized for a studio. Day one is one director plus agents. The spec keeps the *interfaces* production-grade (Kafka API, typed events, POSG state) but the *default deployment* is one Redpanda node, Postgres, and a single GPU box. §1.5 covers this.
2. **Differential privacy / federated learning.** These only matter once you monitor *other humans* (freelancers, a hired colorist). Monitoring your own sessions doesn't need it. §2.9 scopes DP to freelancer performance telemetry, where it is legally meaningful.
3. **"Five agents" in the project doc (Stage 2.1)** breaks Pillar 1. The Showrunner and the Cinematographer write the same artifact (the shot list). Splitting them is the telephone-game handoff Pillar 1 forbids. §1.3 collapses five roles into three agents, one shared-state service, and deterministic code.
4. **The 3-attempt cap vs. the docs' "20–100 generations per usable shot" (WNM).** These collide. The cap is per *closed-loop cycle*. A shot that fails 3× escalates to you with a re-scope choice (swap lane, simplify the action, accept with a note). It does not get unlimited gacha. The cap enforces the budget, and escalation is where you make the creative call.
5. **The seven base classes are thin on purpose.** They compose and don't form a hierarchy. Production agents are assemblies (e.g. Scene agent = `RAGKnowledgePromptAgent` wrapped by an `EvaluationAgent`).

---

## 1. System Architecture Diagram Specification

### 1.1 Planes and components

```mermaid
flowchart TB
  subgraph EXP["Experience plane"]
    UI["Web UI (Magentic-UI pattern)<br/>plan editor · ledger · approval cards · canvas/browser takeover"]
    NAV["Session Navigator<br/>(N persona/video sessions)"]
  end
  subgraph CTRL["Control plane"]
    TM["TeamManager<br/>(session state, WS fan-out)"]
    MGR["Manager Agent (POSG)<br/>16-action API · Hybrid dispatcher"]
    GUARD["ActionGuard<br/>static tier → LLM judge → human"]
    CTX["Context Manager<br/>L0–L3, re-anchor @75%"]
    MEM["MemoryBank<br/>(plan templates, ChromaDB)"]
  end
  subgraph EXEC["Execution plane (sandboxed)"]
    SR["Showrunner agent<br/>(treatment + shot list + cine RAG)"]
    RS["Researcher<br/>(trends, comments → summaries)"]
    ENG["Engineer / Compiler<br/>(dialect compile, render, assemble)"]
    REV["Reviewer / Verifier<br/>(EvaluationAgent + metrics)"]
    WEB["WebSurfer (Playwright, allow-list)"]
    COD["Coder (Docker, ≤3 retries)"]
    FS["FileSurfer (MarkItDown, Docker)"]
    MCPA["MCP agents (social APIs, render APIs)"]
    SCHED["Resource Scheduler (GPU admission)"]
  end
  subgraph DATA["Data plane"]
    BUS[("Event Log<br/>Kafka API / Redpanda")]
    PG[("Postgres<br/>EnvState snapshot, TeamManager")]
    WS[("Workspace<br/>/incoming /critique /approved")]
    BIBLE[("Visual Bible store<br/>(immutable, versioned)")]
    OBJ[("Object store + C2PA")]
  end
  subgraph GOV["Governance plane"]
    ENR["Semantic Enricher<br/>(lineage, owner, policy)"]
    CONS["Constraint engine H/S"]
    AUD[("Audit log<br/>hash-chained, WORM")]
    OTEL["Tracing (OTel GenAI)"]
  end
  UI <-->|WebSocket| TM
  NAV <--> TM
  TM <--> MGR
  MGR -->|task.assigned| BUS
  BUS -->|task.completed / failed| MGR
  MGR --> GUARD
  EXEC -->|every tool call| GUARD
  GUARD -->|approval.requested| TM
  BUS --> ENR --> BUS
  EXEC <--> WS
  REV -->|promote on pass| WS
  EXEC --> SCHED
  ENG --> OBJ
  SR <--> BIBLE
  MGR <--> MEM
  CONS --> GUARD
  GUARD --> AUD
  MGR --> AUD
  EXEC -.spans.-> OTEL
  MGR -.spans.-> OTEL
```

**Component responsibilities (one line each):**

| Component | Owns | Never does |
|---|---|---|
| Web UI | Rendering plans, ledgers, visual approval cards (thumbnails, CIDS bars, cost deltas); browser/canvas takeover | Calls tools directly |
| TeamManager | Session lifecycle, WS fan-out, persistence of UI state (SQLite per Magentic-UI; **Postgres once >1 concurrent session**) | Makes decisions |
| Manager (POSG) | G, assignment, re-planning, preference application, end-of-workflow | Produces creative artifacts |
| ActionGuard | Irreversibility decisions for every tool call | Downgrades an `always` |
| Context Manager | Per-agent window budgets, compaction, re-anchoring | Drops L0 (pinned) items |
| MemoryBank | Approved plan templates | Stores one-off answers |
| Visual Bible store | Canonical identity assets (turnarounds, LoRA ids, seed registry, kill list, asymmetric markers) | Accepts writes without a `persona.identity_update` approval |
| Semantic Enricher | Adding lineage, owner, quality and active policies to every event | Is bypassed: agents only consume enriched topics |
| Audit log | C, X, inspections, guard decisions, saga steps | Accepts UPDATE/DELETE |

### 1.2 Coordination topology: workflow → pattern

| Workflow | Pattern | Why this one |
|---|---|---|
| Project lifecycle (Stages 0–6) | **Orchestrator-Subagent** (Manager over G) | Strict dependencies plus human gates |
| Identity consistency, compliance, schema validity | **Generator-Verifier** with multi-point rubric | Deterministic checks (CIDS ≥ 0.50, one-action/one-move, beat offset ≤ 1 frame) gate before LLM judgement. A pass needs *every* criterion scored, which blocks early victory. |
| Per-shot render + QC fan-out | **Agent Team** (Agyn) under the Manager | Bounded, parallel, high-iteration. Reviewer approval is mandatory. |
| Trend research, comment digests, multi-segment QA | **Parallel subagents → summaries** | Context pollution: >1k-token inputs become 50–100-token returns |
| Cross-component notifications | **Message Bus** (event log) | Decoupling, replay, fan-out |
| Visual Bible, EnvState, workspace | **Shared State** | Many readers, few gated writers |
| Cross-platform release | **Saga** | Compensating rollbacks, with irreversible publishing last |

### 1.3 Decomposition decisions (Pillar 1 applied to the project's Stage 2 roles)

Default: one agent loop. Split only on **(a)** context pollution, **(b)** parallelizable work, or **(c)** conflicting persona/tool sets.

| Project doc role | Decision | Reason |
|---|---|---|
| Agent 1 Showrunner + Agent 3 Cinematographer | **Merged → `showrunner`** | Same artifact (shot list), same context (MIR timeline, motifs). Splitting them is problem-centric decomposition. Cinematography becomes a RAG *tool* (Melies/CineTechBench corpus), not a peer agent. |
| Agent 2 Asset & Continuity Manager | **Shared-state service + `continuity` worker** | The Visual Bible is data with gated writes. A chatty agent adds nothing over a versioned store. The worker only handles identity-lock jobs (LoRA training, turnaround generation). |
| Agent 4 Dialect Compiler & Budget Router | **Mostly deterministic code** (`compiler`) + FAST model for prose-to-dialect phrasing | Schema → engine syntax is a template problem. Budget routing is arithmetic over the credit ceiling. |
| Agent 5 Multimodal Verifier | **Separate `verifier` (blackbox)** | Clean interface boundary (clip in, verdict out). It also needs a conflicting persona (strict vs. creative). |
| Social listening / DM triage | **Researcher subagents** | Context pollution: threads are >1k tokens and return as summaries |
| Compliance checker | **Separate**, rigid persona | Conflicting persona with the creative roles. Hard constraints live in code (`governance.py`). |

Tool-count rule: before splitting an agent that holds more than 15 tools, enable **dynamic tool discovery** (tool search over the MCP registry, with the top-k tool schemas loaded per step). Split only if conflicting personas remain.

### 1.4 Orchestration runtime: **LangGraph** (primary)

| Criterion | LangGraph | CrewAI Flows | Microsoft Agent Framework |
|---|---|---|---|
| Node-level control over a graph with cycles (refine loops) | **Native** | Flows: yes. Crews: role-chat. | Typed graph workflows: yes |
| Human interrupts mid-graph, resumable | **`interrupt()` + checkpointer** | `@human_feedback` | Request/response executors |
| Durable checkpoints (crash replay) | **Postgres checkpointer** | `@persist` (SQLite default) | Checkpointing: yes |
| Magentic-One / Magentic-UI lineage | Port required | Port required | **Native Magentic pattern** |
| Tracing | LangSmith / OTel | OTel | OTel, Azure-centric |
| Lock-in | Low (Python, any model) | Low | Medium (Azure gravity) |

**Decision: LangGraph.** The Manager loop, the closed-loop validator and the ledger are explicit state machines with cycles and human interrupts, and that is LangGraph's core. **MAF is the runner-up**: choose it if you standardize on Azure or want Magentic-One's ledger code without porting. CrewAI's role-play Crews add an abstraction that conflicts with the "no peer-to-peer" rule.

Mapping: each Manager action, each closed-loop stage and each Agyn role is a LangGraph node. `EnvState` is the graph state. ActionGuard `HUMAN` decisions call `interrupt()`. The checkpointer is Postgres, and the event log stays the source of truth (checkpoints are a cache).

```python
# Adapter sketch (not in the stdlib skeleton because it needs langgraph installed)
from langgraph.graph import StateGraph, END
from langgraph.types import interrupt
g = StateGraph(dict)
g.add_node("observe",  lambda st: {"obs": api.s.observe()})
g.add_node("decide",   lambda st: {"acts": policy.decide(api, st.get("trigger"))})
g.add_node("guard",    lambda st: st if all_auto(st["acts"]) else {"approval": interrupt(cards(st["acts"]))})
g.add_node("act",      lambda st: {"results": [api.call(a, **k) for a, k in st["acts"]]})
g.add_edge("observe", "decide"); g.add_edge("decide", "guard"); g.add_edge("guard", "act")
g.add_conditional_edges("act", lambda st: END if api.s.G.complete() else "observe")
```

### 1.5 Event-driven backbone

**Broker: Kafka API.** Run Redpanda as a single node locally and on day one, then MSK or Confluent when you scale. Why not EventBridge: no consumer offsets or replay-by-offset, which Pillar 2's crash replay requires. Why not Pulsar: it would work, but it adds operational weight with no advantage at this scale.

| Layer | Implementation |
|---|---|
| **1. Event infrastructure** | Topics per §2.1. Key = `correlation_id`, so all events for one project are ordered in one partition. Schema registry (JSON Schema), with `schema_version` in every envelope. Retention: infinite on `control.*` and `governance.*` (event sourcing), 30 days on `social.*` raw. DLQ: `control.dead_letter` after 3 consumer failures. |
| **2. Agent runtime** | Each agent loop is its own consumer group. It blocks on consume (no polling), processes, then commits the offset *after* effects are durable. Idempotency key = `event.id`. On crash, the agent resumes from the last commit. The Manager rebuilds `EnvState` by replaying `control.*` for the correlation id. |
| **3. Governance & semantic context** | An enricher stream (Kafka Streams / Faust, or the `GovernanceEnricher` here) reads `raw.*` and writes enriched topics with `semantic = {lineage, owner, quality, license, policies}`. Agents subscribe only to enriched topics. Playbooks (per-prefix enrichment rules) attach e.g. active platform policies to `social.*` events. |

Patterns: **chaining** via `Event.child()` (keeps causation/correlation), **fan-out** via multiple consumer groups on one topic (e.g. `render.job.completed` goes to the verifier, the cost tracker and the UI), **event sourcing** via `replay(correlation_id)`, **sagas** via `runtime.Saga` emitting `control.saga.compensate`.

### 1.6 Key data flows

**F1 Track to final cut.** `media.track.ingested` → intake fan-out (stems ∥ MIR ∥ WhisperX) → `media.mir.extracted` → showrunner treatment → **director gate** → continuity locks the Bible (`creative.visual_bible.locked`) → **gate** → shot list → storyboard verification → **gate (budget ceiling)** → compiler fan-out per shot → draft renders through `ResourceScheduler` → closed loop per shot (`qc.artifact.passed|failed|escalated`) → **ActionGuard gate on final renders** → assembly → full-res QC + compliance → **final sign-off** → `post.cut.assembled`.

**F2 Persona release (saga).** reserve credits → final render → C2PA sign → schedule IG → schedule TikTok → schedule YT → **[always] publish**. If any scheduling step fails, the compensations run in reverse. Publish only runs after every reversible step has succeeded.

**F3 DM received.** `social.dm.received` → router → if the thread is >1k tokens, a researcher subagent writes a 50–100-token summary → community agent drafts a reply from persona RAG memory → ActionGuard (`social.reply_dm` is `maybe`; offers or a suspected minor make it `always`) → send or approval card.

**F4 Preference shift.** You move a slider ("quality over speed this week") → `control.preference.changed` → Manager `U.shift()` (normalized, history kept) → the CoT path re-evaluates READY tasks. Fast-path assignments already running are not preempted.

---

## 2. Component & API Contract Spec

### 2.1 Event envelope and topic catalog

```json
{
  "id": "hex uuid", "type": "render.job.completed", "schema_version": "1.0",
  "ts": 1765600000.123, "source": "team.engineer",
  "correlation_id": "proj_<song>", "causation_id": "<parent event id>|null",
  "payload": { "...": "topic-specific" },
  "semantic": { "lineage": [], "owner": "", "quality": {}, "license": "", "policies": [] }
}
```

| Topic | Producer | Consumers | Required payload |
|---|---|---|---|
| `media.track.ingested` | intake / UI | Manager, intake workers | `uri`, `format` (must be WAV 48k/24), `mode` (AUDIO_ANCHORED\|LYRICS_ONLY) |
| `media.mir.extracted` | intake | showrunner, compiler | `bpm`, `downbeats[]`, `sections[]`, `onsets_uri`, `lyrics_alignment_uri` |
| `creative.treatment.drafted/approved` | showrunner / director | Manager, MemoryBank | `spine`, `motifs{}`, `asset_id` |
| `creative.visual_bible.locked` | continuity | all creative agents | `bible_version`, `char_ids[]`, `lock_methods{}` |
| `creative.storyboard.drafted/approved` | showrunner / director | compiler, verifier | `shots_uri` (Canonical Shot JSON), `credit_ceiling` |
| `render.shot.compiled` | compiler | engineer | `shot_id`, `engine`, `lane`, `prompt_uri` |
| `render.job.requested/completed/failed` | engineer | verifier, cost tracker, UI | `shot_id`, `asset_id`, `resolution`, `credits`, `uri` / `error` |
| `qc.artifact.passed/failed/escalated` | validator | Manager, UI | `asset_id`, `task_id`, `attempt`, `score`/`failing[]`, `claim_link` |
| `post.cut.assembled` | assembler / Manager | publisher, UI | `artifacts[]`, `cuts{16:9,9:16}` |
| `social.trend.detected`, `social.comments.batched`, `social.dm.received` | connectors | researcher, community | `platform`, `thread_id`, `summary` (≤100 tokens), `raw_uri` |
| `social.post.scheduled/published` | publisher | analytics, audit | `platform`, `post_id`, `c2pa_hash`, `disclosures[]` |
| `control.plan.proposed/approved` | Manager / director | TeamManager, MemoryBank | `plan_id`, `version`, `plan_text` |
| `control.approval.requested/granted/denied` | Guard / director | TeamManager, Manager | `task_id`, `card{summary, level, reason, thumbnails[]}` |
| `control.task.assigned/completed/failed` | Manager / workers | workers / Manager | `task_id`, `worker_id`, `attempt`, `artifact_ids[]` |
| `control.preference.changed` | director | Manager | `weights{cost,speed,quality,compliance}` |
| `control.saga.compensate` | saga | affected services, audit | `saga`, `step` |
| `governance.policy.violated` | constraint engine | Manager, UI, audit | `constraint`, `asset_id`, `detail` |
| `control.dead_letter` | runtime | on-call / UI | original event + error |

### 2.2 POSG formalization and state schema

The Manager's problem is a POSG ⟨I, S, b₀, {Aᵢ}, {Oᵢ}, P, {Rᵢ}⟩:

- **I** = {Manager} ∪ workers (AI agents, you, freelancers). Workers are modeled as stochastic responders, not strategic adversaries, but the trust score handles unreliable ones.
- **S** ∋ s = ⟨G, W, C, X, U⟩ (`posg.EnvState`).
- **b₀** = the compiled plan template + Visual Bible + initial U.
- **A_manager** = the 16 actions (§2.3). Worker actions = their tool calls (gated by ActionGuard).
- **O_manager** = `EnvState.observe()`: task statuses, worker load/trust, the last 5 message heads, U. **No artifact bodies.** The Manager has to `inspect_task` to see more, and each inspection is audited.
- **P** = event-driven transitions: `task.completed/failed`, `preference.changed`, `approval.*`, worker on/offline.
- **R_manager** = U-weighted utility: `quality·q + compliance·c − cost·ĉ − speed·t̂`, where **any hard-constraint violation zeroes R** (§2.9).

```text
Task      { id, title, details, required_caps:set, status:enum, assignee, parent, depth,
            attempts, max_attempts=3, est_cost, est_minutes, irreversibility, artifact_ids[], rubric_id }
Worker    { id, kind: human|ai, caps:set, cost_per_task, latency_min, max_concurrent, active,
            gpu_gb, online, onboarded_at, trust∈[0,1] (EMA of Reviewer outcomes, new=0.5) }
Message   { sender, recipient, body, ts, task_id }
Artifact  { id, uri, kind, producer, task_id, parents[], scores{}, approved }
Preferences { cost, speed, quality, compliance  (Σ=1), history[(ts, weights)] }
```

**Design limits:**

- *Hierarchical decomposition:* `MAX_DEPTH=3`, `MAX_CHILDREN=8`. A decomposed parent becomes a join node that completes when its children do. Past the limit, `decompose_task` returns `failed_action` and the Manager has to refine instead. This stops recursive over-planning.
- *Non-stationary U:* every shift is an event with history. The policy re-scores READY tasks only and never preempts running ones. Shifts above 0.3 on any weight force the CoT path for the next decision.
- *Ad hoc onboarding:* a new tool or freelancer = a new `Worker` with `trust=0.5` and caps declared at registration. Workers below trust 0.6 can't take `always` tasks. Their first 3 deliverables get a FRONTIER Reviewer instead of FAST.
- *Governance by design:* every Manager action, inspection and guard decision is appended to the hash-chained audit log. `request_end_workflow` fails while any artifact is unapproved.

### 2.3 The 16-action Manager API

All calls go through `ManagerAPI.call()`. Illegal calls return `failed_action` (counted, audited) and never raise into the policy.

| # | Action | Args | Preconditions | Effect / failure |
|---|---|---|---|---|
| 1 | `get_workflow_status` | — | — | counts per status, `complete`, `t` |
| 2 | `get_available_agents` | `cap?` | — | online workers with free slots |
| 3 | `get_pending_tasks` | — | — | READY task ids |
| 4 | `inspect_task` | `task_id` | exists | task, deps, artifact metadata; **audited as an inspection** |
| 5 | `create_task` | `title, details, required_caps[], depends_on[], …` | deps exist, no cycle | new task id |
| 6 | `remove_task` | `task_id` | not RUNNING/IN_REVIEW | removes the task and its edges; dependents re-evaluate. Also used to prune false plan branches. |
| 7 | `decompose_task` | `task_id, subtasks[], sequential` | depth+1 ≤ 3, ≤ 8 children | children inherit parent deps; the parent becomes a join |
| 8 | `refine_task` | `task_id, details?, required_caps?` | exists | FAILED → PENDING (retry with new instructions) |
| 9 | `add_task_dependency` | `prereq, dependent` | **DFS cycle check** | edge, or `failed_action: cycle` |
| 10 | `remove_task_dependency` | `prereq, dependent` | — | edge removed, readiness refreshed |
| 11 | `assign_task` | `task_id, worker_id` | task READY, worker capable and free, approval gate | `control.task.assigned`, or `approval.requested` |
| 12 | `assign_all_pending_tasks` | `only_fast_path=True` | — | bulk assign by utility, critical path first |
| 13 | `send_message` | `recipient, body, task_id?` | — | appended to C |
| 14 | `noop` | `reason` | — | timestep passes (waiting on humans) |
| 15 | `failed_action` | `reason` | — | records an invalid attempt |
| 16 | `request_end_workflow` | — | G complete and all X approved | `post.cut.assembled`, or `failed_action` |

**Chain-of-Thought vs. Assign-All: the hybrid dispatcher** (`manager.HybridPolicy`):

- **Fast path:** `assign_all_pending_tasks(only_fast_path=True)`. Eligible tasks are irreversibility `never`, AI-only candidate workers, and fewer than 2 attempts. This makes no LLM call. In the demo it covers 12 of 18 assignments (two-thirds).
- **Deliberate path:** a FRONTIER CoT step over `observe()` for human-involving tasks, `always` tasks, tasks that failed twice, or a large U shift. It may refine/decompose before assigning.
- Why: assign-all alone breaks constraints on the tasks that matter. CoT alone serializes the graph behind human latency (a 30-minute director review would block every render). The hybrid lets renders proceed in parallel while gated work waits.

### 2.4 ActionGuard rules

| Level | Handling | Default tools |
|---|---|---|
| `never` | auto-execute, audited | `audio.*`, `rag.search`, `fs.read`, `fs.write_incoming`, `render.draft`, `qc.*`, `trend.search`, `comments.summarize`, `plan.propose`, `memory.recall` |
| `maybe` | FRONTIER judge returns `{risk, reason}`. risk ≥ 0.3 → human. **Unparseable → human.** | `render.final`, `social.schedule`, `social.reply_dm`, `web.navigate`, `fs.delete` |
| `always` | human approval card | `social.publish`, `ads.spend`, `oauth.grant`, `contract.sign`, `persona.identity_update` |
| **deny** | hard block | `platform.ui` (**self_access_01**: agents may not drive the platform's own UI) |

Rules: **unregistered tool → `always`** (fail closed). Argument overrides can only move risk in the declared direction: `social.publish{dry_run}` → `never`, `social.reply_dm{contains_offer|minor_suspected}` → `always`. The judge can escalate but never downgrade.

**Reviewer-fatigue controls:**

- Cards are visual: thumbnail strip, CIDS bar vs. 0.50, credit delta vs. ceiling, and a diff for text.
- Batch approvals per gate (approve all 24 final renders at once, with per-item opt-out).
- Target an interruption rate of **≤ 1 per 10 minutes of autonomous run time**. `ActionGuard.interruption_rate()` is exported as a metric. If it is exceeded for a week, review the `maybe` threshold and the policy table. Never raise it silently.

### 2.5 Closed-loop workspace (Fast.io pattern)

| Folder | Executor | Validator | Human |
|---|---|---|---|
| `/incoming/` | R/W | R | R |
| `/critique/` | R | R/W | R |
| `/approved/` | **none** | W (on pass only) | R |

- **Enforcement:** below the agent (separate IAM roles or bucket prefixes, or uid + read-only bind mounts). `ScopedFS` is the in-process reference.
- **Loop:** Execution → Evaluation → Feedback (critique JSON) → Refinement. **Max 3 attempts**, then `qc.artifact.escalated` → director.
- **Model asymmetry:** FAST executor, FRONTIER validator. Recorded in every critique report.
- **Critique retrieval:** the executor loads **only the last 2** critique reports for the task (RAG-indexed by `task_id`). Older critiques stay on disk and in the audit log.
- **Metadata View (7 fields):** `artifact_id, task_id, attempt, status, score, failing_criteria[], lineage[]`.
- **Claim link:** on approval, a single-use `claim://` token transfers `owner` from the agent to you in the governance registry. The transfer is audited.
- **Hosted MCP server:** `POST /mcp` (streamable HTTP) and `GET /sse` (legacy). Tools: `workspace.list(area)`, `workspace.read(area,name)`, `workspace.write_incoming(name,data)`, `workspace.critique(name,report)` (validator token only), `workspace.promote(name)` (validator token only), `workspace.metadata(artifact_id)`, `workspace.claim(token)`. Tokens are scoped per role, and the server enforces the matrix above.

### 2.6 Co-planning DSL, Progress Ledger, MemoryBank

```text
plan   := step+
step   := "-" agent ":" title ["|" details] ["[approve]"]
        | "parallel:" NL (INDENT step)+
        | "if" condition ":" NL (INDENT step)+ ["else:" NL (INDENT step)+]
```

- `PlanStep := (agent_name, title, details)` plus `approve_after`.
- Editor ops: add, delete, reorder, edit, regenerate. **Any edit bumps the version and clears approval.**
- `playbook.plan_to_graph()` compiles an approved plan into G through the Manager API. `parallel` becomes fan-out/fan-in edges. An `if` becomes tasks tagged `[if cond]` that the Manager resolves when they become READY: false → `remove_task`, true → untag, undecidable → ask the director.
- **Progress Ledger entry:** `{step_id, step_complete, replan, instruction, progress_summary, next_agent, ts}`. Signals: `continue | advance | replan | await_human | done`. Stall detection = 3 entries with an identical summary and no completion → `replan`.
- **Co-tasking:** `take_control()` pauses agents (await_human). `hand_back(what_i_did)` writes a ledger entry telling the agent to re-observe before acting.
- **MemoryBank:** "Learn Plan" stores only director-approved plans as templates (goal → plan text + outcome metrics). Recall uses a relevance threshold of ≥ 0.35. Production uses ChromaDB.
- **Session navigator:** one row per active session (persona or video) showing the current step, waiting-on-you badge, spend vs. ceiling, and last QC verdict. Click through to the plan/ledger.

### 2.7 Magentic-UI team, adapted to this domain

| Magentic-UI role | Here | Sandbox |
|---|---|---|
| Orchestrator | The Manager (§0) | control plane |
| WebSurfer | Reference/trend browsing, platform dashboards. **Domain allow-list**; out-of-list navigation is `web.navigate` → `maybe` → usually human. | Playwright Chromium in its own container, no host network |
| Coder | FFmpeg/ComfyUI-workflow/MIR scripts. **≤3 retries** per task in Docker. | ephemeral container, no secrets, workspace mount only |
| FileSurfer | Reading briefs, contracts, stems metadata via **MarkItDown** | Docker, read-only mounts |
| UserProxy | **You**, as a first-class agent the Manager can assign tasks to | — |
| MCP agents | Social APIs, render APIs (Kling/Seedance/Runway/Luma lanes), C2PA signer | per-connector credentials via proxy injection, never in the container |

TeamManager WebSocket messages: `plan.update`, `ledger.entry`, `approval.card`, `approval.response`, `control.take|handback`, `session.status`, `artifact.preview`.

### 2.8 Autonomous team (Agyn) contract

| Role | Tier | Tools | Rules |
|---|---|---|---|
| Manager | FRONTIER | `manage` only | The single coordination channel, with no peer-to-peer chat |
| Researcher | FRONTIER | trend/rag/comments/beat analysis | Returns ≤100-token findings with citations |
| Engineer | FAST | render, stems, alignment, assembly, `fs.write_incoming` | Automation-first prompt. One action + one camera move. |
| Reviewer | FAST → FRONTIER on borderline or new workers | `qc.*`, `fs.read` | **Must approve** before the Manager accepts. Cannot edit. |

- Exits are separate: `send_message` (a question) and `finish(task_id, artifact_ids, summary)` (a deliverable). A message is never treated as completion.
- Sandboxes are minimally provisioned (Nix-built images pinned per role).
- Shell output above **50,000 tokens** goes to a temp file, and only the path plus a head/tail preview comes back (`runtime.redirect_large_output`).
- GPU work goes through `ResourceScheduler`: best-fit admission with 2 GB headroom per card and per-card job caps. Jobs that can never fit raise `MemoryError` and get routed to a cloud lane instead of OOMing.

**Seven base classes** (`agents/base.py`): `DirectPromptAgent`, `AugmentedPromptAgent` (persona plus an automation-first suffix that forbids self-declared completion), `KnowledgeAugmentedPromptAgent` (answers only from the Bible/Brief, else `INSUFFICIENT_KNOWLEDGE`), `RAGKnowledgePromptAgent` (relevance threshold + dedupe), `EvaluationAgent` (deterministic checks first, LLM judge must score every criterion, hard items zero the score, refine loop capped), `RoutingAgent` (returns `NO_ROUTE` below threshold instead of guessing), `ActionPlanningAgent`. **Every creative worker is paired with an `EvaluationAgent`** carrying an explicit rubric. Media rubric primitives live in `team.py`: `cids_check(0.50)`, `one_action_one_move()`, `beat_alignment(42 ms)`, `asymmetric_marker()`.

### 2.9 Governance

- **Hard constraints H** (`governance.default_publish_constraints`): AI label in the caption *and* the API flag, C2PA verified, paid disclosure above the fold when sponsored, consent/prompt/seed archive, no unlicensed real likeness, landing-page parity. **Any violation sets score = 0, halts, and emits `governance.policy.violated`.**
- **Soft constraints S:** cadence band, brand-voice ≥ 0.8, hook in the first 1.5 s. Weighted penalties.
- **Audit:** a hash-chained append-only log of C, X, inspections, guard decisions, saga steps and claim transfers, stored on WORM storage. `verify()` runs nightly and before every publish saga.
- **Moral Crumple Zone defense:** every approval card records what the human was shown (summary, thumbnails, scores) next to what the agent did. Accountability attaches to the information actually presented.
- **Privacy** (inactive: no freelancers, §6): freelancer performance telemetry (latency, acceptance rate) is aggregated with differential privacy (ε ≈ 1 per month per worker) before it reaches the Manager's trust scores. Fan DM content is kept out of model training and stored with platform-mandated retention only.

### 2.10 Model routing (configured, not hard-coded)

| Tier | Used by | Examples |
|---|---|---|
| FRONTIER | Manager CoT, Researcher, Validator, Guard judge, Planner | your choice of top model per vendor |
| FAST | Engineer, executor, first-pass Reviewer, caption drafts | small/fast models |
| LOCAL | Router, redaction, embeddings | on-box models |

Video engines are routed per lane by the compiler from config. The project docs already flag deprecated endpoints, so engine ids live in `config/engines.json` with an `expires` field the router checks (§6).

---

## 3. Python Reference Skeleton

```
master_pm/
  events.py        Event envelope, topic catalog T, InMemoryLog (offsets, blocking consume, replay), GovernanceEnricher
  llm.py           LLMClient protocol, Tier, ScriptedLLM test double
  agents/base.py   The 7 base classes + RubricItem/Verdict
  guard.py         Two-stage ActionGuard + default policy table
  posg.py          EnvState <G,W,C,X,U>, TaskGraph (cycle detection, limits), Preferences
  manager.py       ManagerAPI (16 actions), HybridPolicy (fast path + CoT + branch resolution), ManagerLoop
  closed_loop.py   ScopedFS permissions, MetadataView, ClosedLoopValidator (3-cap, last-2 critiques, claim link)
  context.py       ContextManager (L0–L3, verbatim retention, re-anchor at 70–80%, TTL, dedupe, budget)
  plan.py          PlanStep DSL + parser, ProgressLedger, MemoryBank
  runtime.py       Saga, ResourceScheduler, redirect_large_output
  team.py          Agyn roles, Team.manage, media rubric checks
  engines.py       Lane -> engine router (single-engine lip-sync lock, expiry, bans)
  playbook.py      Music-video + persona-release templates, plan_to_graph
tests/test_platform.py   31 tests
demo.py                  End-to-end dry run of the music-video playbook
```

**Production swaps** (same interfaces): `InMemoryLog` → `KafkaLog` (confluent-kafka), `ScriptedLLM` → provider clients, `InMemoryVectorStore` → ChromaDB, `AuditLog` → Postgres append-only + S3 Object Lock, `ScopedFS` → IAM-scoped object storage, `ManagerLoop` → the LangGraph graph in §1.4.

---

## 4. Production Guardrails & Observability Checklist

**Context**
- [ ] Compaction/re-anchor threshold set in **[0.70, 0.80]** (asserted in code). Default 0.75 → target 0.45 after compaction.
- [ ] L0 pinned set per agent: role contract, current plan step, hard constraints, Bible version id
- [ ] Verbatim retention covers file paths, URIs, error lines, API JSON, shot/char ids, seeds
- [ ] Retrieved chunks: relevance ≥ 0.15 (BOW) / tuned per embedder, TTL 15 min, dedupe on normalized hash
- [ ] Per-agent token budget, with exhaustion escalating to the Manager (no silent truncation)
- [ ] Subagent returns ≤100 tokens for any input >1,000 tokens

**Loops and caps**
- [ ] Closed loop: **3 attempts**, then escalate
- [ ] Coder: **3 Docker retries**
- [ ] `EvaluationAgent.evaluate`: ≤3 interactions
- [ ] Manager: ≤8 actions per event, ≤3 re-decides after pruning
- [ ] Ledger stall: 3 identical summaries → replan. 2 replans on the same step → director.
- [ ] Decomposition depth ≤3, ≤8 children
- [ ] Per-song credit ceiling enforced by the compiler. Drafts at 480p/720p before any upscale.

**Concurrency and resources**
- [ ] GPU admission: best-fit, 2 GB headroom, per-card job cap. Never-fit jobs go to a cloud lane.
- [ ] CPU slots bounded (default 8). Playwright containers ≤2 concurrent per host.
- [ ] Broker consumer lag alert > 100 events or > 60 s on `control.*`
- [ ] Idempotent consumers (dedupe on `event.id`). Commit after durable effects only.

**Security**
- [ ] Separate containers for browser, code execution and file tools. No host network. No secrets in containers (proxy-injected credentials).
- [ ] WebSurfer domain allow-list. Out-of-list → human.
- [ ] **self_access_01**: `platform.ui` denied, and the platform's own origin blocked at the browser proxy
- [ ] Unregistered tools fail closed (`always`)
- [ ] Prompt-injection hygiene: web/DM/comment content is wrapped as data, never concatenated into system prompts. Workers cannot call `approval.*`.
- [ ] Folder permissions enforced by storage IAM, not by prompts
- [ ] Visual Bible writes only via `persona.identity_update` (`always`)

**Governance**
- [ ] Hard constraints block publish sagas. Publishing is the last saga step.
- [ ] Audit chain `verify()` runs nightly and pre-publish. WORM retention ≥ the statutory period for ad records.
- [ ] Approval cards persisted with exactly what was shown
- [ ] C2PA manifests preserved through transcode (the assembler re-signs)

**Observability** (OpenTelemetry GenAI conventions → Langfuse/LangSmith/Phoenix)
- [ ] Span tree: `event.consume` → `agent.step` → `llm.call` / `tool.call` → `guard.decision` → `event.publish`, all carrying `correlation_id`
- [ ] Metrics: interruption rate (target ≤1 per 10 min autonomous), QC first-pass yield, attempts per shot, escalation rate, CIDS distribution, credits per finished second, fast-path share, `failed_action` rate, context compactions/hour, consumer lag
- [ ] Dashboards per session in the navigator. Alerts on escalation rate > 20% per song or spend > 80% of the ceiling.

---

## 5. How the platform walks you through the master project

The co-manager runs `playbook.MUSIC_VIDEO_TEMPLATE`. You see the plan first and can edit it. After that, these are the only moments it needs you:

| Gate | You see | You decide |
|---|---|---|
| Plan approval | The editable plan (DSL) | Steps, order, parallelism |
| Treatment | Spine sentence, section motifs, mood refs | Creative direction |
| Identity lock | Turnaround sheet, LoRA test stills, asymmetric marker | Whether the persona looks right (locks the Bible) |
| Storyboard + budget | Keyframe strip with CIDS per frame, lane split, credit estimate | Shot list and spend ceiling |
| Escalated shots (only if any) | Three failed attempts side by side + critiques | Re-scope, swap lane, or accept |
| Final renders | Batch card: shots × credits | Spend |
| Final cut | Full-res cut + compliance report | Ship |
| Persona release | Hook variants per platform, schedule | What goes out, when. Publishing is always yours. |

Everything else (stems, MIR, alignment, compilation, drafts, QC loops, assembly) runs autonomously and shows up as ledger entries.

## 6. Decisions (made 2026-12-13, revisit if problems show up)

1. **Hosting: cloud lanes only.** There's no local GPU box. Audio pre-processing (htdemucs, WhisperX, MIR) runs as a rented GPU job. `ResourceScheduler` stays in the code but only throttles concurrent cloud jobs and local CPU work. See `config/deployment.json`.
2. **Video engines per lane** (`config/engines.json`, routed by `master_pm/engines.py`). Two core vendors plus Neural Frames, to keep identity-lock formats and accounts to a minimum:

| Lane | Primary | Fallback (trigger) | Why |
|---|---|---|---|
| A: audio-anchored performance | Seedance 2.5 | Kling 4.0 Motion Control (limb morphing on choreography) | The docs' primary for @Audio1 performance. Motion transfer is their recommended dance rescue. |
| B: lip-sync close-ups | Seedance 2.5, **single-engine lock per performer** | Kling 4.0 Lip Sync (only for a performer with no shots yet) | Same engine as Lane A, so the performer's face geometry stays consistent across performance and close-ups |
| C: narrative / optical | Kling 4.0 | Runway Gen-4.5 (escalation for composed optical hero shots) | Reuses the Kling account and identity Elements. Runway is added only if a hero shot needs it. |
| C: stem-reactive drops | Neural Frames | none | Stem-driven modulation is its job. Modulation starts low. |

Drafts render on the **same engine** as the final (720p, then 1080p, then upscale in post), so identity doesn't shift between draft and final. Sora API and the Veo 3.1 Gemini preview are banned per the project docs. Engine names come from the docs and haven't been checked against live vendor availability. The router skips any engine whose `expires` date has passed, so update the config when a vendor changes.
3. **No human specialists.** You (the director) are the only human worker. Freelancer onboarding and differential-privacy telemetry are switched off in `config/deployment.json`. Grading and editing run in the assembler with the full-res QC gate.
