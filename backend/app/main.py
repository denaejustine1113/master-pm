"""FastAPI application factory for the Agent Project Manager Platform."""
from __future__ import annotations

import threading

import anyio
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .api import actions, documents, gates, jobs, plan, projects, state, system
from .config import Settings, load_settings
from .db.session import WRITE_LOCK, Database
from .domain.errors import DomainError
from .domain.guard import recover_interrupted
from .domain.jobs import recover_interrupted as recover_jobs, run_safe
from .domain.packs import load_builtin_packs

API_VERSION = "0.4.0"


def _claude_factory(model: str):
    from .agents.llm import ClaudeClient
    return ClaudeClient(model)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    db = Database(settings.db_url)
    db.migrate()
    with db.session() as s:
        load_builtin_packs(s, settings.packs_dir)
        recover_interrupted(s)
        recover_jobs(s)

    app = FastAPI(title="Agent Project Manager Platform", version=API_VERSION,
                  description="Stateful co-manager: document ingestion, living state, co-authored Master Execution "
                              "Plan, milestone gates and human-in-the-loop approval for every external or paid action.")
    app.state.settings, app.state.db = settings, db
    app.state.llm_factory = _claude_factory

    def _launch(project_id: str, job_id: str, phase: str) -> threading.Thread:
        th = threading.Thread(target=run_safe, name=f"job-{job_id}", daemon=True,
                              args=(db, settings.home, project_id, job_id, phase, app.state.llm_factory))
        th.start()
        return th
    app.state.job_launcher = _launch
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                       allow_methods=["*"], allow_headers=["*"])

    @app.middleware("http")
    async def _single_writer(request: Request, call_next):  # noqa: ANN202
        if request.url.path.endswith("/events"):           # long-lived SSE stream never holds the lock
            return await call_next(request)
        await anyio.to_thread.run_sync(WRITE_LOCK.acquire)
        try:
            return await call_next(request)
        finally:
            WRITE_LOCK.release()

    @app.exception_handler(DomainError)
    async def _domain_error(_: Request, exc: DomainError):  # noqa: ANN202
        return JSONResponse(status_code=exc.status_code,
                            content={"error": exc.__class__.__name__, "message": exc.message, "detail": exc.detail})

    for r in (system.router, projects.router, documents.router, plan.router, gates.router, state.router,
              actions.router, jobs.router):
        app.include_router(r)
    return app
