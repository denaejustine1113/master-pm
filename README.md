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

```bash
pip install -r backend/requirements.txt
```

```bash
cd backend
python -m app.cli create-owner --username <you>    # once: the single owner account (hidden password prompt)
uvicorn app.main:create_app --factory --reload
```

Every route except `/api/health` and sign-in needs the owner's session. Run the UI from `frontend/` (`npm install && npm run dev`, or `npm run dev:mock` without a backend; mock sign-in is `owner` / `fixture-only password`) and sign in there; the API docs at http://localhost:8000/docs then work in the same browser. See [frontend/README.md](frontend/README.md). Data goes to `./workspaces` (override with `PM_HOME`).

## Test

```bash
cd backend && python -m pytest -q
```

## Regenerate the design contract

```bash
cd backend && python scripts/export_openapi.py && python scripts/make_fixtures.py
```
