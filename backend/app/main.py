"""FastAPI application factory for the Agent Project Manager Platform."""
from __future__ import annotations

import re
import threading

import anyio
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .api import actions, approvals, assignments, asset_files, auth as auth_api, build, documents, gates, imports, jobs, plan, planner, projects, questions, running, state, system
from .config import Settings, load_settings
from .agents import catalog
from .db.session import WRITE_LOCK, Database
from . import outbound
from .domain import auth
from .domain.errors import DomainError
from .domain.guard import recover_interrupted
from .domain.jobs import recover_interrupted as recover_jobs, run_safe
from .domain.packs import load_builtin_packs
from .domain.planner import run_safe as run_plan_build

API_VERSION = "0.5.0"
PUBLIC_PATHS = {"/api/health", "/api/auth/login", "/api/auth/status"}
UPLOAD_RX = re.compile(r"^/api/projects/[^/]+/assets/[^/]+/files$")


def _deny(status: int, error: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": error, "message": message, "detail": {}})


def _claude_factory(model: str):
    from .agents.llm import make_client
    return make_client(model)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    db = Database(settings.db_url)
    db.migrate()
    with db.session() as s:
        outbound.load(s)                                  # a blocked kill switch stays blocked across restarts
        catalog.load(s)
        load_builtin_packs(s, settings.packs_dir)
        recover_interrupted(s)
        recover_jobs(s)
    catalog.start(db)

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

    def _launch_plan(project_id: str, job_id: str) -> threading.Thread:
        th = threading.Thread(target=run_plan_build, name=f"plan-{job_id}", daemon=True,
                              args=(db, project_id, job_id, app.state.llm_factory))
        th.start()
        return th
    app.state.plan_launcher = _launch_plan
    app.state.login_throttle = auth.Throttle()
    app.add_middleware(CORSMiddleware, allow_origins=list(settings.allowed_origins),
                       allow_methods=["*"], allow_headers=["*"])

    def _authenticate(request: Request, touch: bool) -> JSONResponse | auth.CurrentUser | None:
        """Every route needs the owner's session except the public ones. Mutations also need the
        X-PM-Request header and, when the browser sends one, an allowed Origin (CSRF)."""
        path, method = request.url.path, request.method
        if method not in ("GET", "HEAD", "OPTIONS"):
            if request.headers.get("x-pm-request") != "1":
                return _deny(403, "Forbidden", "Missing the X-PM-Request header (cross-site requests are refused).")
            origin = (request.headers.get("origin") or "").rstrip("/")
            if origin and origin not in settings.allowed_origins and origin.split("://")[-1] != request.headers.get("host"):
                return _deny(403, "Forbidden", f"Requests from {origin} are not allowed.")
        if path in PUBLIC_PATHS:
            return None
        with db.session() as s:
            u = auth.resolve(s, request.cookies.get(auth.COOKIE), settings.session_idle_hours,
                             settings.session_max_days, touch=touch)
        if u is None:
            return _deny(401, "Unauthorized", "Sign in to continue.")
        if u.role != auth.OWNER_ROLE and method not in ("GET", "HEAD", "OPTIONS"):
            return _deny(403, "Forbidden", "This account is read-only.")
        return auth.CurrentUser(u.id, u.username, u.display_name, u.role, auth_api.client_ip(request))

    async def _guarded(request: Request, call_next, touch: bool):  # noqa: ANN202
        res = await anyio.to_thread.run_sync(_authenticate, request, touch)
        if isinstance(res, JSONResponse):
            return res
        token = auth.CURRENT.set(res)        # set in this task so the endpoint (thread or task) inherits it
        try:
            return await call_next(request)
        finally:
            auth.CURRENT.reset(token)

    @app.middleware("http")
    async def _single_writer(request: Request, call_next):  # noqa: ANN202
        if request.url.path.endswith("/events"):           # long-lived SSE stream never holds the lock
            return await _guarded(request, call_next, False)
        if UPLOAD_RX.match(request.url.path) and request.method == "PUT":
            return await _guarded(request, call_next, True)  # streams for minutes: locks only to record it
        if not db.global_lock:                             # Postgres: row and advisory locks instead
            return await _guarded(request, call_next, True)
        await anyio.to_thread.run_sync(WRITE_LOCK.acquire)
        try:
            return await _guarded(request, call_next, True)
        finally:
            WRITE_LOCK.release()

    @app.exception_handler(DomainError)
    async def _domain_error(_: Request, exc: DomainError):  # noqa: ANN202
        return JSONResponse(status_code=exc.status_code,
                            content={"error": exc.__class__.__name__, "message": exc.message, "detail": exc.detail})

    for r in (auth_api.router, system.router, projects.router, documents.router, imports.router, plan.router, planner.router, questions.router, gates.router, state.router,
              actions.router, approvals.router, asset_files.router, jobs.router, assignments.router, build.router, running.router):
        app.include_router(r)
    return app
