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
  connectors/      manifest + cost models, adapters (dry-run now; MCP/HTTP next milestone)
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
1. **Backend core** (this): ingestion + kickoff, plan co-authoring, gates, state, assets, approval spine with the
   dry-run connector, audit, OpenAPI, tests, design handoff.
2. **Frontend** from the Claude Design handoff.
3. **Connectors:** MCP client + HTTP adapters behind the same guard.
4. **Jobs:** parallel text-only subagent runs (slice test, concurrency cap, token budget).
5. **Brain:** Claude (Opus 5.5) for synthesis and turn prose, metered, off by default.
6. **Domain packs:** e.g. convert `saved_mv_pipeline_docs/` into a music-video pack (data only).
