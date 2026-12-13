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
cd backend && uvicorn app.main:create_app --factory --reload
```

Then open http://127.0.0.1:8000/docs for the API, and run the UI from `frontend/` (`npm install && npm run dev`, or `npm run dev:mock` without a backend). See [frontend/README.md](frontend/README.md). Data goes to `./workspaces` (override with `PM_HOME`).

## Test

```bash
cd backend && python -m pytest -q
```

## Regenerate the design contract

```bash
cd backend && python scripts/export_openapi.py && python scripts/make_fixtures.py
```
