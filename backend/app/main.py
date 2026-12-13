"""FastAPI application factory for the Agent Project Manager Platform."""
from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .api import actions, documents, gates, plan, projects, state, system
from .config import Settings, load_settings
from .db.session import Database
from .domain.errors import DomainError
from .domain.guard import recover_interrupted
from .domain.packs import load_builtin_packs

API_VERSION = "0.3.0"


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

    app = FastAPI(title="Agent Project Manager Platform", version=API_VERSION,
                  description="Stateful co-manager: document ingestion, living state, co-authored Master Execution "
                              "Plan, milestone gates and human-in-the-loop approval for every external or paid action.")
    app.state.settings, app.state.db = settings, db
    app.state.llm_factory = _claude_factory
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                       allow_methods=["*"], allow_headers=["*"])

    @app.exception_handler(DomainError)
    async def _domain_error(_: Request, exc: DomainError):  # noqa: ANN202
        return JSONResponse(status_code=exc.status_code,
                            content={"error": exc.__class__.__name__, "message": exc.message, "detail": exc.detail})

    for r in (system.router, projects.router, documents.router, plan.router, gates.router, state.router,
              actions.router):
        app.include_router(r)
    return app
