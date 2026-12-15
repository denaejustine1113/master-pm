"""Co-PM GPU worker: a small, optional service on the GPU workstation.

It sits in front of the workstation's own ComfyUI and lets the Co-PM server (on the same tailnet) do exactly
three things, all with a bearer token, all from allowed addresses only:

    GET  /v1/health          is the worker up, is the GPU busy, will it accept a job right now
    POST /v1/jobs            queue one ComfyUI workflow (idempotent per client_ref = the Co-PM action id)
    GET  /v1/jobs/<job_id>   queued / running / succeeded / failed, plus output file names

It never runs shell commands it was sent, never reads files it was asked for, and holds no Co-PM data.
The Co-PM server decides *whether* a job may run (approval, budget, gates, kill switch); this only runs it.

Settings (environment, or a `.env` file next to this script):
    COPM_WORKER_TOKEN        required, at least 32 characters (same value as PM_GPU_WORKER_TOKEN on the server)
    COPM_WORKER_BIND         address to listen on: this machine's Tailscale IP (default 127.0.0.1)
    COPM_WORKER_PORT         default 8765
    COPM_WORKER_ALLOW_FROM   CIDRs allowed to connect (default: the Tailscale ranges + localhost)
    COMFYUI_URL              default http://127.0.0.1:8188
    COPM_WORKER_MAX_QUEUE    refuse new jobs while ComfyUI already has this many waiting (default 4)
    COPM_WORKER_PAUSE_FILE   while this file exists, new jobs are refused (default: ./PAUSED next to this script)
    COPM_WORKER_STATE        where job ids are remembered across restarts (default: ./jobs.json)

Run:  python copm_worker.py
"""
from __future__ import annotations

import hmac
import ipaddress
import json
import os
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

VERSION = "1"
HERE = Path(__file__).resolve().parent
MAX_WORKFLOW_BYTES = 2_000_000
DEFAULT_ALLOW = "100.64.0.0/10,fd7a:115c:a1e0::/48,127.0.0.1/32,::1/128"


def _load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.split(" #", 1)[0].strip().strip('"').strip("'"))


class Config(BaseModel):
    token: str
    bind: str = "127.0.0.1"
    port: int = 8765
    allow_from: list[str] = Field(default_factory=lambda: DEFAULT_ALLOW.split(","))
    comfyui_url: str = "http://127.0.0.1:8188"
    max_queue: int = 4
    pause_file: Path = HERE / "PAUSED"
    state_file: Path = HERE / "jobs.json"

    @classmethod
    def from_env(cls) -> "Config":
        _load_dotenv(HERE / ".env")
        e = os.environ
        return cls(token=e.get("COPM_WORKER_TOKEN", ""), bind=e.get("COPM_WORKER_BIND", "127.0.0.1"),
                   port=int(e.get("COPM_WORKER_PORT", "8765")),
                   allow_from=[x.strip() for x in e.get("COPM_WORKER_ALLOW_FROM", DEFAULT_ALLOW).split(",") if x.strip()],
                   comfyui_url=e.get("COMFYUI_URL", "http://127.0.0.1:8188").rstrip("/"),
                   max_queue=int(e.get("COPM_WORKER_MAX_QUEUE", "4")),
                   pause_file=Path(e.get("COPM_WORKER_PAUSE_FILE", HERE / "PAUSED")),
                   state_file=Path(e.get("COPM_WORKER_STATE", HERE / "jobs.json")))


class JobIn(BaseModel):
    engine: str = "comfyui"
    workflow: dict[str, Any]
    client_ref: str = Field(default="", max_length=128)


def gpu_info() -> dict[str, Any] | None:
    """One line of nvidia-smi, or None when there is no NVIDIA tool on this machine."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "--query-gpu=name,memory.used,memory.total,utilization.gpu",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=3).stdout
        name, used, total, util = [x.strip() for x in out.splitlines()[0].split(",")]
        return {"name": name, "memory_used_mb": int(float(used)), "memory_total_mb": int(float(total)),
                "utilization_pct": int(float(util))}
    except Exception:  # noqa: BLE001 - health must never fail because of a driver hiccup
        return None


class Jobs:
    """job_id -> {prompt_id, client_ref, created}. Persisted so a restart doesn't forget or double-submit."""

    def __init__(self, path: Path):
        self.path, self.lock = path, threading.Lock()
        try:
            self.data: dict[str, dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}

    def by_ref(self, ref: str) -> tuple[str, dict[str, Any]] | None:
        return next(((k, v) for k, v in self.data.items() if ref and v.get("client_ref") == ref), None)

    def add(self, prompt_id: str, ref: str) -> str:
        job_id = "gj_" + uuid.uuid4().hex[:16]
        with self.lock:
            self.data[job_id] = {"prompt_id": prompt_id, "client_ref": ref, "created": time.time()}
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data), encoding="utf-8")
            tmp.replace(self.path)
        return job_id


def create_app(cfg: Config, transport: httpx.BaseTransport | None = None) -> FastAPI:
    if len(cfg.token) < 32:
        raise SystemExit("COPM_WORKER_TOKEN must be set and at least 32 characters (openssl rand -hex 32).")
    nets = [ipaddress.ip_network(n, strict=False) for n in cfg.allow_from]
    jobs = Jobs(cfg.state_file)
    app = FastAPI(title="Co-PM GPU worker", version=VERSION, docs_url=None, redoc_url=None, openapi_url=None)

    def comfy() -> httpx.Client:
        kw: dict[str, Any] = {"base_url": cfg.comfyui_url, "timeout": httpx.Timeout(10, connect=2)}
        if transport is not None:
            kw["transport"] = transport
        return httpx.Client(**kw)

    def err(status: int, error: str, message: str) -> JSONResponse:
        return JSONResponse(status_code=status, content={"error": error, "message": message})

    @app.middleware("http")
    async def _gate(request: Request, call_next):  # noqa: ANN202
        peer = request.client.host if request.client else ""
        try:
            ok = any(ipaddress.ip_address(peer) in n for n in nets)
        except ValueError:
            ok = peer == "testclient" and "127.0.0.1/32" in cfg.allow_from     # starlette's test client
        if not ok:
            return err(403, "Forbidden", "This address may not use the worker.")
        auth = request.headers.get("authorization", "")
        if not hmac.compare_digest(auth.encode(), f"Bearer {cfg.token}".encode()):
            return err(401, "Unauthorized", "Missing or wrong worker token.")
        return await call_next(request)

    def queue() -> dict[str, Any]:
        with comfy() as c:
            q = c.get("/queue").json()
        return {"running": len(q.get("queue_running", [])), "pending": len(q.get("queue_pending", []))}

    @app.get("/v1/health")
    def health() -> dict[str, Any]:
        paused = cfg.pause_file.exists()
        try:
            q, reachable = queue(), True
        except Exception:  # noqa: BLE001
            q, reachable = {"running": 0, "pending": 0}, False
        accepting = reachable and not paused and q["pending"] < cfg.max_queue
        reason = "" if accepting else "paused on the workstation" if paused else \
            "ComfyUI is not running" if not reachable else f"queue full ({q['pending']} waiting)"
        return {"status": "ok", "worker": "copm-gpu-worker", "version": VERSION, "busy": q["running"] + q["pending"] > 0,
                "accepting": accepting, "reason": reason, "queue": q, "gpu": gpu_info(),
                "engines": {"comfyui": {"reachable": reachable}}}

    @app.post("/v1/jobs", status_code=202)
    def submit(body: JobIn) -> Any:
        if body.engine != "comfyui":
            return err(422, "Invalid", f"Unknown engine {body.engine!r}; this worker runs 'comfyui'.")
        if len(json.dumps(body.workflow)) > MAX_WORKFLOW_BYTES or not body.workflow or \
                not all(isinstance(n, dict) and "class_type" in n for n in body.workflow.values()):
            return err(422, "Invalid", "workflow must be a ComfyUI API-format graph (node id -> {class_type, inputs}).")
        hit = jobs.by_ref(body.client_ref)
        if hit:                                              # same Co-PM action again: never queue it twice
            return {"job_id": hit[0], "state": "queued", "duplicate": True}
        h = health()
        if not h["accepting"]:
            return err(503, "Unavailable", f"Not accepting jobs: {h['reason']}.")
        try:
            with comfy() as c:
                r = c.post("/prompt", json={"prompt": body.workflow, "client_id": "copm-" + (body.client_ref or "manual")})
        except (httpx.ConnectError, httpx.ConnectTimeout):  # ComfyUI closed since the check: nothing was queued
            return err(503, "Unavailable", "Not accepting jobs: ComfyUI stopped answering.")
        if r.status_code >= 400:
            return err(422, "Rejected", f"ComfyUI refused the workflow: {r.text[:500]}")
        job_id = jobs.add(r.json()["prompt_id"], body.client_ref)
        return {"job_id": job_id, "state": "queued", "queue_position": h["queue"]["pending"], "duplicate": False}

    @app.get("/v1/jobs/{job_id}")
    def status(job_id: str) -> Any:
        j = jobs.data.get(job_id)
        if j is None:
            return err(404, "NotFound", f"No job {job_id}.")
        pid = j["prompt_id"]
        with comfy() as c:
            hist = c.get(f"/history/{pid}").json().get(pid)
            if hist is None:
                q = c.get("/queue").json()
                running = any(len(x) > 1 and x[1] == pid for x in q.get("queue_running", []))
                return {"job_id": job_id, "state": "running" if running else "queued", "outputs": []}
        st = hist.get("status", {})
        outputs = [{"node": node, "filename": f.get("filename"), "subfolder": f.get("subfolder", ""), "type": f.get("type")}
                   for node, o in hist.get("outputs", {}).items() for files in o.values() if isinstance(files, list)
                   for f in files if isinstance(f, dict) and f.get("filename")]
        failed = st.get("status_str") == "error"
        return {"job_id": job_id, "state": "failed" if failed else "succeeded", "outputs": outputs,
                "error": json.dumps(st.get("messages", []))[:1000] if failed else ""}

    return app


if __name__ == "__main__":
    import uvicorn
    c = Config.from_env()
    uvicorn.run(create_app(c), host=c.bind, port=c.port, log_level="info", proxy_headers=False)
