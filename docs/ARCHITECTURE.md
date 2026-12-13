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
2. **Frontend** from the Claude Design handoff.
3. **Connectors** (done): MCP client (stdio + streamable HTTP) and HTTP adapters behind the same guard.
4. **Jobs:** parallel text-only subagent runs (slice test, concurrency cap, token budget).
5. **Brain:** Claude (Opus 5.5) for synthesis and turn prose, metered, off by default.
6. **Domain packs:** e.g. convert `saved_mv_pipeline_docs/` into a music-video pack (data only).
