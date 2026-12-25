# Agent Project Manager Platform (Co-PM)

A reusable, stateful co-manager for complex projects:
- **Documents:** ingest a batch of project documents and index them into a structured workspace.
- **Plan:** co-author a Master Execution Plan with the director.
- **State:** keep living JSON state and track assets.
- **Approvals:** require a typed **YES** before any paid, external or destructive action.

Domain knowledge lives in **packs** (data), not code. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

**Status:** the backend is complete: core, connectors (MCP + HTTP), brain (Claude) and jobs (parallel text-only subagents). The frontend (React, built from the Claude Design spec) is in `frontend/`. The UI design handoff is in [docs/design/](docs/design/DESIGN_HANDOFF.md).
The paused music-video work is kept unchanged in `saved_mv_pipeline_docs/`.

## Run it

**Just want to look around?** Private preview: no API keys, no Docker, its own throwaway data.
In a GitHub codespace (or on any Linux machine with Python 3.11+ and Node 20+), run:

```bash
bash scripts/preview.sh
```

It asks for a password on the first run, then prints the address. Sign in as `owner`. The brain (Claude) and external
connectors need keys and stay off; everything else is the real app. Delete `.preview/` to start over.

**On a server (Docker): follow [docs/DEPLOY.md](docs/DEPLOY.md)**: `.env`, `docker compose up -d --build`,
create the owner, verify `/health`, backups and restore. The steps below are for local development.

```bash
pip install -r backend/requirements.txt
```

```bash
cd backend
python -m app.cli create-owner --username <you>    # once: the single owner account (hidden password prompt)
uvicorn app.main:create_app --factory --reload
```

Every route except `/api/health` and sign-in needs the owner's session.

### Postgres (the deployment database)

SQLite is the zero-setup default. To run on Postgres in Docker instead:

```bash
cp .env.example .env
```

Set `POSTGRES_PASSWORD` in `.env` and use the same password inside `PM_DB_URL`. Then:

```bash
docker compose up -d db
```

```bash
cd backend && export PM_DB_URL="$(grep '^PM_DB_URL=' ../.env | cut -d= -f2-)" && python -m app.cli create-owner --username <you>
```

```bash
cd backend && export PM_DB_URL="$(grep '^PM_DB_URL=' ../.env | cut -d= -f2-)" && uvicorn app.main:create_app --factory --reload
```

Moving existing data: `scripts/migrate_layout.py` (files into `projects/<id>/docs/`, dry run unless `--apply`) and
`scripts/migrate_sqlite_to_pg.py --from sqlite:///…/pm.db --to <PM_DB_URL>` (verifies counts and the audit chain).
The production layout (Proxmox VM, TrueNAS storage, Tailscale HTTPS, optional remote GPU worker in `gpu_worker/`) is in [docs/DEPLOY.md](docs/DEPLOY.md). Run the UI from `frontend/` (`npm install && npm run dev`, or `npm run dev:mock` without a backend; mock sign-in is `owner` / `fixture-only password`) and sign in there; the API docs at http://localhost:8000/docs then work in the same browser. See [frontend/README.md](frontend/README.md). Data goes to `./workspaces` (override with `PM_HOME`).

## Test

```bash
cd backend && python -m pytest -q
```

The same suite against Postgres (each test gets a fresh database on the Compose server):

```bash
cd backend && PM_TEST_PG_URL="$(grep '^PM_DB_URL=' ../.env | cut -d= -f2-)" python -m pytest -q
```

The web container's proxy handling (real nginx, real Docker networking, simulating `tailscale serve`):

```bash
deploy/tests/proxy-e2e.sh
```

## Regenerate the design contract

```bash
cd backend && python scripts/export_openapi.py && python scripts/make_fixtures.py
```
