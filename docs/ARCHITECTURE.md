# Architecture — Agent Project Manager Platform

## Principle
The core is **domain-agnostic**. It knows projects, documents, findings, plans, gates, state documents, assets,
connectors, actions, approvals, budget and audit. Everything domain-specific (document roles, required inputs,
modes, contradiction topics, deprecated APIs, state schemas, asset lifecycles, gates, rules, plan template) is a
**pack**: JSON data loaded per project (`packs/<id>/pack.json` for built-ins, `POST /api/packs` for uploads).

## Stack
| Layer | Choice | Why |
|---|---|---|
| API | Python 3.13 · FastAPI · Pydantic v2 | Typed contracts + generated OpenAPI for the UI |
| State | SQLite (WAL) · SQLModel · Alembic | Transactional single-user store; Postgres upgrade path |
| Search | SQLite FTS5 (porter) | Full-text document index without extra infrastructure |
| Live updates | Server-sent events from the audit bus | One-way, simple, proxy-friendly |
| Snapshots | `workspaces/<project>/state/<name>.json` | Living JSON readable outside the app, git-friendly |
| Frontend | React · TypeScript · Vite (next milestone) | Built from the Claude Design handoff |

## Layout
```
backend/app/
  main.py          app factory (migrations + built-in packs on start)
  config.py        PM_HOME, PM_PACKS_DIR, PM_APPROVAL_TTL_MIN
  db/              tables.py, session.py, migrations/ (Alembic; 0001 = schema + FTS5)
  domain/          projects, packs, rules, context, ingestion, kickoff, plan, gates, state, assets,
                   connectors, guard, effort, turns, audit, errors
  connectors/      manifest + cost models, adapters: dry-run, MCP (stdio/http), HTTP
  api/             routers: system, projects, documents, plan, gates, state, actions
backend/tests/     end-to-end tests through the HTTP API
backend/scripts/   export_openapi.py, make_fixtures.py
packs/generic/     the default pack (data)
docs/design/       DESIGN_HANDOFF.md, openapi.json, fixtures/
saved_mv_pipeline_docs/   paused music-video work (future project data)
```

## Approval spine (domain/guard.py)
1. **Classify** the tool from its connector manifest: `read_only | llm | paid | dispatch | destructive`. Unknown
   tools are treated as `destructive` and blocked (fail closed).
2. **Platform invariants** (cannot be turned off by any pack): the connector must be connected; subagent or
   background requesters can never trigger anything but read-only tools; the retry cap applies per asset and tool.
3. **Pack rules** (scope `action`): for example budget set, estimate fits remaining (committed approvals count),
   Gate 1 before spend, final tier only after Gates 3 and 4.
4. **Card:** exact tool, parameters, cost basis, budget before/after, rule results.
5. **Typed YES** → an approval bound to the SHA-256 digest of (connector, tool, params, asset), single use,
   expiring (default 30 min).
6. **Execute:** re-check everything, run through the adapter, record spend (`simulated` for dry-run), audit.

Read-only tools are auto-approved. Gates and the plan lock also need typed YES from the director (never an agent).

## Connectors (Milestone 3)
| Kind | Transport | Tools come from | Starts as |
|---|---|---|---|
| `dryrun` | none (simulated) | built-in manifest | connected |
| `mcp` | `stdio` (local command) or `http` (streamable HTTP, https only) | discovery (`list_tools`) | disconnected until discovered |
| `http` | REST over https | declared manifest with `http: {method, path, query, body}` | connected |

- **Credentials are never stored.** Configs hold environment-variable *names* (`headers_from_env`, `env_from`); values
  are read from the host at call time or injected by an egress proxy. Literal headers, secret-looking keys and
  credential-looking values are rejected.
- **stdio needs YES.** Registering a local MCP server runs a command on the machine, so it requires typed YES.
- **Discovery is read-only** and merges tools as `unclassified` (blocked) with a *suggested* class from the server's
  hints (`read_only_hint`, `destructive_hint`, `open_world_hint`). Only the director classifies a tool and sets its
  cost model (`fixed | per_unit | manual`, optional `cost_result_path` for actual cost).
- **Drift protection.** A fingerprint of name + description + input schema is taken at classification. If the server
  later changes the tool, rediscovery drops it back to `unclassified` and blocks every pending action for it. Tools
  the server stops offering become unavailable.
- **Reclassification invalidates** pending and approved actions for that tool; they must be re-proposed and re-approved.
- **Results:** stored inline up to 64 KB, otherwise saved to `workspaces/<project>/actions/<id>.json` with a preview.
  Paid spend is recorded as `actual` (tool-reported cost if available, else the estimate) or `simulated` (dry-run).
- **Crash safety:** actions left `executing` by a crash are marked failed on startup and never retried automatically.

## Brain (Milestone 5)
- `LLMClient` interface; `ClaudeClient` uses the Anthropic SDK: structured outputs
  (`beta.messages.parse`), explicit effort, and the server-side refusal fallback (`fallbacks="default"`).
- **Off by default.** Enabling needs typed YES and `llm_budget > 0`. Every call is pre-checked against the remaining
  LLM budget (upper-bound estimate), metered from actual token usage into the ledger (`kind=llm`) and audited.
- **Models stay current** (`agents/catalog.py`). With an API key set, the server reads the provider's own model list at
  start-up and every 12 hours, and saves the last good one. OpenRouter's list holds only what the account may use under
  its privacy settings, with prices. Anthropic's has no prices, so a brand-new model there waits until its price is
  added to `BUILT_IN`. New projects start on the newest Opus in the list; without a list, on `DEFAULT_MODEL`.
  An existing project never changes by itself: the Brain page offers a newer version in the same tier, and the
  director decides, because a new version can change price or data retention.
- **Advisory only.** It proposes kickoff findings (validated: unknown document ids and one-sided contradictions are
  dropped) and writes turn replies and reasoning. The deterministic card and decision stay authoritative. It can't
  approve, execute or call tools.
- **Untrusted text.** Document text and job items go to the model inside tags, with an instruction never to follow
  instructions found in them.

## Changing files after upload

`domain/documents.py` edits text files, replaces or deletes any file, and adds typed notes
(controls: `frontend/src/components/DocumentFiles.tsx`).

- **Only the current version is used.** A change swaps the stored file and its search index in one step and removes the
  old version from disk. The document keeps its id.
- **Findings from the old text** are marked `outdated`. They are no longer sent to the model, but stay open (so a gate
  stays closed) until the kickoff runs again, which becomes the next move.
- **Started work holds its files.** A plan build or job that has begun must be finished or stopped first. One that was
  only set up is cancelled when it can't go on, and the director is told.
- **Edits never overwrite a newer version:** each save names the version it started from.

## Importing a project

`domain/importer.py` brings a whole project in from another AI or tool (screen: `frontend/src/screens/ImportProject.tsx`).

- **Flow:** upload a zip, a folder or files (staged in `<data>/imports/<id>/`) → read → the director picks a project and
  its items → they become documents, 20 a call. No AI is used and nothing leaves the server. Staged files go after the
  import, or after a day.
- **Recognised by shape, not filename:** Claude account exports, ChatGPT exports and Gemini Takeout chats. Everything
  else is plain files, one project per folder or zip.
- **Limits of the exports themselves:** Claude's doesn't say which project a chat belongs to, so chats are offered
  unticked. It holds the text of project files, not the originals. ChatGPT's has no project names.
- **The wrap-up request** on the same screen asks the other AI to pack its own project into one zip, personas included.
- **Safety:** zip members are never extracted to the paths they name, unpacked size and count are capped, and key or
  password files are left out and listed.

## Plan builder

`domain/planner.py` turns documents, research or an existing plan into a proposed plan
(screen: `frontend/src/screens/PlanBuild.tsx`, prompts and reply schemas: `agents/planner.py`).

- **Flow:** set up (free) → typed YES with a spending cap → read → pick a direction, when the documents don't say what
  is wanted → proposal → the director makes it the draft plan. It never locks a plan or replaces a locked one, and it
  replaces a draft only when told to.
- **Whole documents:** each is read in sections of 40,000 characters, up to 400 sections a build. Notes too long for one
  prompt are condensed in groups. A failed section stops the build until the director retries or goes on without it, and
  the plan records what wasn't read.
- **Checkpoints stay:** the model places stages before the project's gates, and code adds the steps each gate needs. Any
  step marked `generates` (makes the final work, spends money or can't be undone) is moved after the first gate.
- **Storage:** the existing job tables (kind `plan_build`, hidden from the Jobs screen), so restart recovery is shared.
  Per-step sources sit in `plan.source.steps`.

## Questions and suggested answers

`domain/questions.py` lists what only the director can answer and offers answers to pick from (screens: the Plan page, a
step's own page and Questions from your files, component: `components/Questions.tsx`, prompt: `agents/questions.py`).

- **Where they come from:** the plan (`plan.source.questions`, by step key) and open findings (`finding.detail.options`). The
  plan builder and the reading of the files ask for suggestions in the calls they already make. A contradiction offers the
  values in the files, for free.
- **Anything without suggestions** gets them from one metered Brain call, up to 20 questions, with its cost shown first. That
  call also looks at the director's own steps and writes the question for each one that is really a decision.
- **An answer** is always the director's: nothing is filled in until they pick or write it. It finishes its step or settles its
  finding, before or after the lock, and isn't an amendment.
- **Where an answer goes:** `plan.decisions` adds it to new instructions for outside AIs, the facts used in Build it and Keep it
  running, the chat, and any plan built later. Instructions already saved don't change.
- **Next move:** a draft plan with unanswered questions says to answer them before locking. Locking anyway is allowed.

## The menu

The app has five places: Home, Plan, Files, Needs your OK and Settings (`frontend/src/lib/nav.ts` says which page is where).
Page addresses never changed, so links from the server (`/gates#G2`, `/assignments/M3.1`) keep working. "Needs your OK" counts
everything that waits for a typed YES: approval cards, jobs and the checkpoint that is ready (`lib/needsOk.ts`). The screens
use plain words (checkpoint, instructions, off track, your files); the API and the audit log keep gate, assignment, drift and
document. Technical parts sit behind "Show every detail".

## Assignments and check-ins

`domain/assignments.py` keeps AI agents that work elsewhere on one step of the locked plan (screens:
`frontend/src/screens/Plan.tsx` and `AssignmentStep.tsx`, prompt: `agents/checkin.py`, tables: `assignment`,
`checkin`).

- **Assignment:** one per plan step, filled in from the step for free, locked with YES. Later changes need a reason and
  make a new version. The director copies its text into the outside tool. Co-PM contacts no agent.
- **Held back:** if a step makes the final work, spends money or can't be undone (`generates`), the API withholds its text
  until every step and gate before it is settled.
- **Check-in:** a pasted report or the text of a file. Saving is free. A check is one metered Brain call that compares the
  report with the assignment: on track, drifting or can't tell, with quotes, a next move and a message for the agent.
- **Quotes are verified in code.** One that isn't in the report is dropped, and a verdict without a real quote behind it
  becomes "can't tell". "On track" becomes "drifting" when the reply itself quotes work outside the assignment.
- **Drift hold:** a drifting check holds its step until a newer report is on track, the director accepts the change, or the
  step is cut. An unchecked or "can't tell" report doesn't end it. Accepting, and marking the step done anyway, need a
  reason. Later checks are told what was accepted.
- **Progress:** only the director marks a step done. That is a `step.progress` event, not a plan amendment.
- **Due dates:** `planstep.due_on`, optional, set by the director, not an amendment. Late starts once the day has ended in
  every time zone.

## Build it (domain/build.py, screens/Build.tsx, screens/BuildPart.tsx)
Every project can split its work into parts. Tables `build` and `buildpart` (migration 0008).
- A part goes through instructions, versions of what was made, tests, "it's good", and joining. Instructions stay empty, and no
  work can be saved, until every checkpoint is passed.
- Any change to a part clears its approval and joining, the current tryout, and "turned on".
- Turning on needs a tryout that covered every part as it is now, and an exact typed YES.
- "What can happen without you?" rules (go, ask, never) are printed in every part's instructions. Co-PM runs nothing itself.
- Claude may suggest parts and read a report. A result counts only when its quote is really in the report.

## Keep it running (domain/running.py, screens/Running.tsx)
The last stage of any project. Tables `routine`, `routineitem`, `moneyentry` (migration 0008).
- Starts once every step and checkpoint is finished and the build, if there is one, is on. Or the project is closed (reversible).
- Items repeat (once, day, week, month) and feed the one next move: fix, late, due.
- A piece can be checked against the rules. One with a problem can't be finished until it's fixed or the director keeps it.
- Money is recorded by hand and shown by month, together with real spending from the budget ledger.

## Changing things from the chat (domain/changes.py)
Claude proposes changes as data (fact, step, new step, due date, instructions, part). The server checks each target, stores
before and after on the turn, and makes them only on "yes", through the same functions the screens use, so every rule still
applies. Undo works while nothing else has changed the same thing. With Claude off the chat only answers questions.

## The one next move

`domain/next_move.py` works out what the director should do next from live state. Home (overview), the chat (turns)
and the Plan page all call it, so they can't disagree. Order: drift, late steps, decisions waiting on the director
(actions, jobs, a ready gate, findings, reports to look at), then the next step in the plan. A turn stores the move it was
written with, and the screens stop offering its decision once the live move is different.

Steps still open before a gate don't block it. Passing it then needs a reason, and `gate.history` lists those steps as
`skipped`, which is how the plan shows them until the gate is reopened. Gates passed before this was recorded keep counting
everything before them as done.

## The #1 goal: making money

`agents/brain.py` holds the director's standing goal for every project: make money, with income clearly trending up within 3
to 6 months. It is part of the kickoff, directions, plan and chat prompts, and Home shows it. Directions and plans
say how they earn (`earns`), and a plan that can't say gets a warning. The goal never overrides the director's limits, an
approval or a locked plan, and check-ins still judge a report only against its assignment. Co-PM doesn't record income.

## Jobs (Milestone 4)
- **What they are:** parallel subagent runs for wide text work, limited to the pack's `subagent_task_kinds`.
- **Isolation:** runners hold only an LLM client: no connectors, tools or approvals.
- **Two YES gates:** YES starts the **slice test**; the director reviews the outputs and critic verdicts, then a
  second YES runs the rest. Critic objections need an explicit accept.
- **Concurrency:** 1–8 workers. Forced to 1 when the effort policy says the job is below the parallel threshold.
- **Cost:** a per-job LLM cap, reserved per item before submission against both the job cap and the project's
  remaining LLM budget. A failed item is still metered for whatever its calls were charged, including a reply that
  was billed but unusable (`LLMError.usage`).
- **Stop:** needs no YES. Items already running finish and are metered; a stopped job can't be resumed.
- **Screen:** `frontend/src/screens/Jobs.tsx`. It says "pieces" and "test batch" where the API says items and slice.
- **Outputs:** staged in the database and in `workspaces/<p>/staging/jobs/<job>/<item>.json`. Nothing is applied
  automatically.
- **Recovery:** after a crash, jobs come back as `interrupted`; resuming needs YES.
- **Single writer:** API requests (middleware) and job runners share one process-wide write lock, so the
  hash-chained audit log stays linear. LLM calls run outside the lock.

## Gates
Ordered per pack. Status is computed live from pack rules (scope `gate`) plus director checklist ticks.
Passing freezes the state documents listed in `locks`. Reopening (with a reason) resets that gate and every later one.

## Effort governance (domain/effort.py)
Platform policy: standard/high by default; `ultrathink` for one hard decision; `ultracode:` only as a single-task
keyword for wide text-only jobs, after explicit confirmation and a slice test. Never session-wide, never for setup,
co-authoring, gates or anything paid. Plan steps cannot carry ultracode if they are gates or need approvals.

## Audit
Every state change appends a hash-chained `auditevent` (`GET /api/audit/verify` detects edits or deletions) and is
published to the SSE bus (`GET /api/projects/{id}/events`).

## Milestones
1. **Backend core** (done): ingestion + kickoff, plan co-authoring, gates, state, assets, approval spine with the
   dry-run connector, audit, OpenAPI, tests, design handoff.
2. **Frontend** (done): React + TypeScript from the Claude Design build spec (`frontend/`).
3. **Connectors** (done): MCP client (stdio + streamable HTTP) and HTTP adapters behind the same guard.
4. **Jobs** (done): parallel text-only subagent runs (slice test, concurrency cap, LLM cap).
5. **Brain** (done): Claude for synthesis and turn prose, metered, off by default.
6. **Domain packs:** e.g. convert `saved_mv_pipeline_docs/` into a music-video pack (data only).


## Owner sign-in and attribution (phase A)

- **One account, the owner** (role `director`), created on the host with `python -m app.cli create-owner`.
  No web sign-up, no second director; a non-owner account could only read.
- **Sessions:** scrypt password hashes; a random 256-bit token in an httpOnly, SameSite=Strict cookie (Secure over
  HTTPS); only its SHA-256 is stored. 12 h idle / 7 days max; logout and password reset revoke. Failed sign-ins are
  throttled per IP and audited without the password.
- **CSRF:** every mutation needs `X-PM-Request: 1` and, when the browser sends one, an allowed `Origin`.
- **Attribution:** permission checks still use the role `"director"`; a request-scoped current user (set by the auth
  middleware) is written into every approval row (`decided_by`, `decided_by_user_id`, `client_ip`, `decided_at`)
  and into `data.user` of every director audit event. Agents (`pm_agent`, `subagent`, `background`) never sign in.
- **Approvals:** paid, dispatching and destructive actions wait as `pending_approval`. Besides the project routes,
  `GET /api/approvals`, `GET /api/approvals/{id}`, `POST /api/approvals/{id}/approve|reject|execute` use the same guard.


## Databases and concurrency (phase B)

- `PM_DB_URL` selects Postgres (deployments, `docker compose up -d db`); without it the backend uses a SQLite
  file under `PM_HOME`. Files live under `PM_HOME/projects/<project_id>/{docs,assets,state,actions,staging}`.
- SQLite serializes requests on one process-wide lock. Postgres has none: `app/domain/locks.py` locks the project
  row for every change to a project, locks and re-reads the action row before approve/execute (Execute runs once,
  however often it is clicked), and serializes audit appends with an advisory lock. No lock is held across an LLM,
  MCP or HTTP call.
- Search: FTS5 on SQLite, a generated `tsvector` + GIN index on Postgres, same AND-of-terms semantics.
- Connector boundary: adapters run only inside an execution permit that `guard.execute` opens for the approved
  action's tool; `tests/test_guard_boundary.py` checks this statically and at runtime.


## Packaging (phase C)

- `docker-compose.yml`: `db` (Postgres 16, localhost-only port), `init-data` (one-shot root `chown` of the data
  folder), `api` (uid 10001, no published port), `web` (nginx-unprivileged, uid 101: the built UI plus a `/api`
  proxy with SSE unbuffered, security headers and `/health`). Only `web` publishes a port, on `PM_BIND_ADDR`.
- Build context is the repository root with a deny-by-default `.dockerignore`.
- `deploy/backup.sh` / `deploy/restore.sh`: `pg_dump` custom format + a tarball of `/data`, checksummed. Restore
  refuses damaged backups and non-empty targets (unless `--force`) and ends by verifying the audit hash chain.
- Operations runbook: `docs/DEPLOY.md`.


## Brain excerpts, kill switch, asset files (phase D)

- **Excerpts:** a turn with the brain on retrieves the most relevant chunks for the message (any term matches,
  best first), capped by `PM_RETRIEVAL_K` / `PM_RETRIEVAL_MAX_CHARS` and clamped to 12 / 20000. They go to the model
  inside `<data><excerpts>` as untrusted quotations, and the turn stores exactly what was sent (`brain_context`),
  which the UI shows under "Why".
- **Outbound kill switch (`app/outbound.py`):** only three modules may import network libraries (LLM client, HTTP
  adapter, MCP adapter), and every network method in them calls `require_outbound()` first. The guard, brain,
  discovery and jobs check earlier for clear messages. Blocking writes memory first, then the database; re-allowing
  is audited; `PM_ALLOW_OUTBOUND=false` locks it.
- **Asset files:** `PUT /api/projects/{id}/assets/{key}/files?filename=` takes the raw body (not multipart) and
  streams it to a `.part` file (sha256 and size counted as it arrives), then renames it to `v<n>_<safe name>`.
  Keys and names are allowlisted, and the final path is checked to stay inside the asset folder. Downloads are
  always attachments. Uploads skip SQLite's global request lock and take it only to record the file.
