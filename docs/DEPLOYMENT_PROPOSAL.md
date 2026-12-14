# Architecture proposal v2: self-hosted deployment, single owner, Postgres

Status: **approved. Phases A (single-owner sign-in, attribution, `/api/approvals`), B (Postgres, row locks,
guard boundary, data migrations) and C (images, full Compose stack, backup/restore, runbook `docs/DEPLOY.md`)
and D (brain excerpts, outbound kill switch, streamed asset uploads) are built; E is not.**
Amended after review: one owner account (the director). The server owner handles hosting only and gets no
account; if one is ever needed for troubleshooting it is read-only (the middleware already refuses its writes).
It extends `docs/ARCHITECTURE.md`. Once approved, these sections get folded into that file.

## 0. Gap check: what exists against the new constraints

| Constraint | Today | Gap |
|---|---|---|
| No cloud hosting or storage | Local only: SQLite + FTS5 + local files. No S3, no vector DB. | None. The one outbound dependency is the opt-in Claude brain (§7). |
| Docker Compose, `.env`, mounted volumes | Runs as bare processes. Files live in `workspaces/<project_id>/documents/`. | Compose stack, images, `.env`, the new volume layout. |
| The owner (several tabs) plus background jobs without write locks | **One process-wide lock serializes every request, reads included.** A 20-second brain turn or a slow paid API call stalls every other screen and the job runner. | Real concurrency (§3). |
| Owner sign-in; every approval records who and when | **Done in phase A.** | — |
| `.md .pdf .json .txt` ingestion + local full-text search | Done: these plus csv/yaml/html, pypdf extraction, FTS5, roles, dedupe by SHA-256. | Postgres search backend; brain turns retrieve chunks (§6). |
| HITL interceptor, `PENDING_APPROVAL`, `POST /approvals/{id}/approve` | Done, stricter than asked: exact payload, SHA-256 digest, estimate, typed `YES`, single use, 30-minute TTL, fail-closed. | Naming and endpoint alignment only (§5). |
| Configurable host, network and GPU | Nothing yet. | `.env` keys plus Compose profiles (§8). |

## 1. Language: stay on FastAPI / Python

Recommendation: **keep Python.** Reasons, strongest first:

1. **The media tools are Python-native.** htdemucs is PyTorch, librosa is Python, and ffmpeg is a subprocess either way. With a Node core, every audio/video step crosses a process boundary into Python anyway.
2. **MCP parity is not a differentiator.** The official Python MCP SDK (stdio + streamable HTTP clients) already runs our connector layer and its tests. Mastra's value is agent orchestration; ours is deliberately deterministic and guarded, so we'd use little of it.
3. **The safety core already exists and is tested.** Guard, audit chain, gates and 45 backend tests: a rewrite would re-open bugs that are already closed.

Node's real advantage is one language across frontend and backend. That isn't worth it here.

## 2. Services (Docker Compose)

```
                 ┌──────────── host (partner server / your machine) ────────────┐
 browser ──► [web] nginx :80 ──/api──► [api] FastAPI (uvicorn, 1 process) ──► [db] postgres:16
   (port published only        static UI       │  SSE /events                     (internal network only)
    on PM_BIND_ADDR)                           │  in-process job runner (text-only subagents)
                                               ▼
                               /data  (bind mount: PM_DATA_DIR)
 optional profiles:  proxy (Caddy TLS) · tunnel (cloudflared) · tailscale (sidecar)
                     gpu (worker-gpu: ffmpeg, torch, demucs, librosa) · backup (nightly dump)
```

- **`db`**: `postgres:16-alpine`, data in `${PM_PG_DIR}`, healthcheck. **No published port.**
- **`api`**: `python:3.13-slim`.
  - Startup runs `alembic upgrade head`, then `uvicorn --factory app.main:create_app`.
  - One process, because the SSE bus is in-process. Cross-process events come with the GPU worker (§8), not now.
  - Runs as a non-root user and mounts `/data`.
- **`web`**: `nginx:alpine` serves the built UI and proxies `/api` with SSE buffering off.
  - It is the **only service with a published port**: `${PM_BIND_ADDR:-127.0.0.1}:${PM_HTTP_PORT:-8080}`.
  - The default bind is localhost, so nothing is exposed until networking is chosen.
- **Images are built from the git checkout** (`docker compose build`). No registry, no cloud.
- **Base images are multi-arch**, so they work on an Apple Silicon laptop and an x86 server.
- **Local development, two ways:**
  - `docker compose up`: the same file as the server.
  - The current no-Docker mode: SQLite, `npm run dev`, kept for speed and for the test suite.
  - A `compose.dev.yml` override bind-mounts source for hot reload.

## 3. Database and concurrency (built in phase B)

**Postgres 16 is the deployment database (`PM_DB_URL`). SQLite (WAL) stays** for no-Docker dev and fast tests.

- **No global request lock under Postgres.** Correctness lives where it is needed (`app/domain/locks.py`):
  - **The project row** is locked (`SELECT … FOR UPDATE`) by every request that changes a project, and by the
    guard's propose/approve/reject/revise/execute. Budget checks, retry caps and state-document version checks
    therefore see committed values; two approvals can't both spend the last of the budget.
  - **The action row** is locked and re-read before approve/execute. A double-clicked Execute (two tabs, a double
    click) runs once; the second request waits, then sees `executing` and gets a 409.
  - **The audit hash chain** stays linear: appends take a transaction-scoped advisory lock.
  - **No network call inside a transaction.** Execute commits `executing` before the provider call; a Co-PM turn
    commits before the brain call; MCP Discover commits before connecting. Locks are never held across them.
- **SQLite keeps its process-wide lock** (dev/tests only). Narrowing it was dropped: some GET routes also write
  (expiry sweep, session touch), and SQLite's read-to-write upgrade can fail under concurrency.
- **Search** sits behind one function: FTS5 `bm25` on SQLite; a generated `tsvector` column + GIN index with
  `plainto_tsquery` (every term must match, English stemming, like FTS5), `ts_rank_cd` and `ts_headline` on Postgres.
- **Migrations** stay in Alembic; only the search objects branch per dialect (0001 FTS5 on SQLite, 0005 on Postgres).
- **JSON columns** stay `JSON` on Postgres for now: nothing filters on JSON content, so JSONB buys nothing yet.
- **Tests** run on both. `PM_TEST_PG_URL=<admin url> pytest` gives each test its own fresh Postgres database.
  Concurrency tests race real parallel requests; with the row locks switched off they fail on Postgres.
- **Data moves (one-shot, verified):** `scripts/migrate_sqlite_to_pg.py` (row counts and audit chain re-checked on
  Postgres, id sequences moved on) and `scripts/migrate_layout.py` (old workspaces to `projects/<id>/docs/`).
- **Connector boundary:** every adapter refuses to run without an execution permit that only `guard.execute`
  opens, bound to the approved action's tool; `tests/test_guard_boundary.py` proves no other code path builds an
  adapter, opens a permit or calls a tool.

## 4. Authentication and attribution (local, no OAuth SaaS)

- **One account: the owner (role `director`).** The server refuses to create a second director.
  - `user` table: id, username, display name, `password_hash`, role, active, created_at.
  - Passwords are hashed with scrypt (Python standard library, memory-hard; no extra dependency), at least 12 characters.
  - The hosting partner gets no account. A read-only role exists only as a safety net: such an account could read but never write.
- **Creating the owner:** `python -m app.cli create-owner --username <name>` (in Docker: `docker compose exec api …`) prompts for the password twice.
  - There is no web sign-up. Passwords are never stored in `.env`, git or logs.
  - `reset-password` (also signs out every session), `revoke-sessions` and `status` complete the tool.
- **Sessions:**
  - Login sets a random 256-bit session token in an httpOnly, `Secure` (when served over TLS), `SameSite=Strict` cookie.
  - Only a hash of the token is stored in the database.
  - Sessions end after 12 hours idle (`PM_SESSION_IDLE_HOURS`) or 7 days in total (`PM_SESSION_MAX_DAYS`); logout revokes them.
  - Login allows 5 failures per IP per 15 minutes (and 30 overall), with the same answer for a wrong username or password.
  - `X-Forwarded-For/-Proto` are trusted only with `PM_TRUST_PROXY=true` (behind the bundled reverse proxy).
- **CSRF:** SameSite=Strict, plus an Origin check, plus a required `X-PM-Request` header on every mutation.
- **Every route needs a session** except `/api/health`, `/api/auth/login` and `/api/auth/status`. SSE uses the same cookie.
- **Attribution:**
  - Permission checks keep the role `"director"`; a request-scoped current user turns it into the username for the record.
  - Each approval and rejection row (actions, gates, plan lock) stores `decided_by` (username), `decided_by_user_id`, `decided_at` (server UTC), the exact payload digest and the client IP.
  - Every audit event by the director (brain enable, budget changes, connector registration, job YES, …) carries `data.user`. Agent actors stay `pm_agent`, `subagent`, `background` and `system`.
  - The UI shows "Approved by <name> · 14:02 UTC" on cards, gates and the audit log.
- **Agents can never act as a user.** The invariant "only a director's YES unlocks paid, dispatch or destructive actions" now checks a real session, not a string.

## 5. HITL approval interceptor (align the names, keep the strictness)

There is one choke point: every connector adapter call goes through `guard.execute`. (Planned for phase B: a test asserting no other code path reaches an adapter.)

| Side effect | Behaviour |
|---|---|
| `paid`, `dispatch` (external write), `destructive` | Stored as `pending_approval` with the exact params, digest, estimate and cost basis, plus rule results. They run only after an approve, then an explicit execute. |
| `read_only` | Auto-approved, audited. |
| unknown or unclassified tool | Blocked (fail-closed). |
| `llm` (the brain) | Not approved per call. It's opted in once with YES and an LLM budget, and pre-checked and metered on every call. |

Changes:

1. **Rename the status** `awaiting_approval` → `pending_approval` with a data migration. The UI label becomes "Pending approval".
2. **Add a global approval surface**, keeping the project-scoped routes as aliases:
   - `GET /api/approvals?status=pending_approval`
   - `GET /api/approvals/{id}`
   - `POST /api/approvals/{id}/approve` with `{confirmation: "YES"}`. It records who and when, binds the approval to the digest, and is single use with a TTL.
   - `POST /api/approvals/{id}/reject` with `{reason}`.
   - `POST /api/approvals/{id}/execute`.
3. **Approve stays separate from execute.** The approve endpoint you asked for is the only way to unlock, and execute then re-checks budget and gates just before the call.
   - A per-project setting `execute_on_approve` (off by default) could merge the two steps if you prefer one click.

## 6. Storage layout and retrieval

`.env: PM_DATA_DIR` (host path) is mounted at `/data`:

```
/data/projects/<project_id>/docs/<sha8>_<filename>                 raw uploads (built in phase B)
/data/projects/<project_id>/assets/<asset_key>/v<version>_<file>   asset files (new: assets hold only a uri today)
/data/projects/<project_id>/actions/<action_id>.json               large action results (built in phase B)
/data/packs/                                                       custom packs (built-ins ship in the image)
${PM_PG_DIR}  → postgres data        ${PM_BACKUP_DIR} → dumps + tarballs
```

- **Uploads:**
  - `PM_MAX_UPLOAD_MB` caps size.
  - Filenames are sanitized, and paths are resolved and checked to stay inside the project folder.
  - Raw bytes are never executed.
- **New asset upload endpoint**, with versioned files and SHA-256 recorded on the asset.
- **Retrieval:**
  - Turns already send state, not documents.
  - When the brain is on, each turn will add the top-k FTS chunks for the message and the current step (default k=8, about 6k tokens, `PM_RETRIEVAL_*`).
  - The kickoff pass keeps its 40k-characters-per-document cap. Large sets go to the parallel reconcile job.
  - No file is ever stuffed whole into every prompt.
- **`scripts/migrate_layout.py`** moves existing workspaces into the new tree and rewrites `rel_path`.

## 7. Outbound traffic (worth a deliberate decision)

With the brain off and only dry-run or local connectors, **the server makes no outbound calls.**

The brain sends document excerpts to Anthropic's API when it's on, and paid connectors send their payloads to their providers. "No cloud hosting" doesn't forbid that, but if the partner's concern is data residency it matters. The proposed controls:

- `PM_ALLOW_OUTBOUND=false` hard-disables the brain and every non-local connector, at the guard, server-wide.
- The brain stays opt-in per project, with YES.

## 8. Settings left open (pending the partner's answers)

`.env.example` gets committed; `.env` never does (it's already in `.gitignore`; on the server, `chmod 600`).

```
# host + paths
PM_DATA_DIR=./data            PM_PG_DIR=./pgdata            PM_BACKUP_DIR=./backups
PM_BIND_ADDR=127.0.0.1        PM_HTTP_PORT=8080             PM_PUBLIC_URL=http://localhost:8080
# database
POSTGRES_DB=pm  POSTGRES_USER=pm  POSTGRES_PASSWORD=<generate>   PM_DB_URL=postgresql+psycopg://pm:...@db:5432/pm
# auth + policy
PM_SESSION_SECRET=<generate>  PM_SESSION_IDLE_HOURS=12      PM_APPROVAL_TTL_MIN=30   PM_MAX_UPLOAD_MB=200
PM_ALLOW_OUTBOUND=true
# optional secrets (only names are referenced in the app)
ANTHROPIC_API_KEY=            # brain; leave empty to run fully offline
# networking profile (pick one later)
CLOUDFLARE_TUNNEL_TOKEN=      # profile: tunnel
TS_AUTHKEY=                   # profile: tailscale (or install Tailscale on the host and set PM_BIND_ADDR to its IP)
PM_DOMAIN=                    # profile: proxy (Caddy, automatic TLS)
# gpu worker
PM_GPU_DEVICES=all            # profile: gpu (needs NVIDIA Container Toolkit on the host)
```

Profiles keep each option off until it's chosen: `docker compose --profile tunnel up`, and so on. Nothing host-specific lives in `docker-compose.yml`.

**GPU worker** (`worker-gpu`, profile `gpu`):

- The image carries ffmpeg, torch, demucs and librosa.
- It claims queued jobs with `FOR UPDATE SKIP LOCKED` and posts events back through Postgres `LISTEN/NOTIFY`.
- Its tools register as a **local** connector with declared side effects. Local compute isn't paid, but destructive tools (overwrites, deletes) still need YES.
- It is built only once the OS and GPU are confirmed. The profile and `.env` slot exist from day one.

**Backups** (profile `backup`): a nightly `pg_dump` plus a tarball of `/data` into `PM_BACKUP_DIR`, with a documented restore drill.

## 9. Build order (after approval)

| Phase | Scope | Verify |
|---|---|---|
| A ✅ | Single owner account, sessions, sign-in screen, attribution everywhere, `/api/approvals/*` surface, `pending_approval` rename | Every approval row shows the user, time and IP; sign-in, CSRF, throttling, expiry and migration tests |
| B ✅ | Postgres backend: dialect search, lock removal, `FOR UPDATE` consumption, advisory-locked audit chain, data and layout migration scripts, guard-boundary test, Compose `db` service + `.env.example` | Full suite on SQLite **and** Postgres; concurrency tests (double Execute, double Approve, budget race, parallel audit writes) |
| C ✅ | Images for api (non-root, uid 10001) and web (nginx-unprivileged), deny-by-default `.dockerignore`, full `docker compose up`, `init-data` ownership step, `deploy/backup.sh` / `deploy/restore.sh`, runbook `docs/DEPLOY.md` | From empty, root-owned folders: stack healthy, owner CLI, UI end to end through nginx; image scan (no `.env`, databases or proxy CA); backup, change, restore into fresh folders: identical counts and files, audit chain intact, refusals for damaged/non-empty targets |
| D ✅ | Brain excerpts per turn (capped, clamped, shown in "Why"), server-wide outbound kill switch (adapter-level, instant block, audited re-allow, persistent, env lock), streamed asset uploads (strict names, size limit, versions, downloads as attachments) | Static + runtime boundary tests; a 300 MB upload through nginx with flat api memory; size limit declared and chunked; kill switch across an api restart; backup/restore with 2 × 300 MB assets byte-identical |
| E | After the partner's answers: the chosen networking profile, GPU worker, server hardening checklist | On the server, over SSH, with the partner |

**Cost:** no paid calls in any phase. Image pulls come from Docker Hub only.

**Risk:** phase B is the largest change. Search and locking are where bugs would hide, hence the dual-dialect test run and the explicit concurrency test.
