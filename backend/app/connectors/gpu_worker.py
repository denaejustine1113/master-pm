"""Remote GPU worker adapter (gpu_worker/copm_worker.py on the GPU workstation, reached over Tailscale).

Optional and independent: nothing in the platform waits on it. Every call has short timeouts, and an
unreachable worker is reported as a state ("offline"), never as a crash.

Config (non-secret):
    url        http://100.x.y.z:8765 (a Tailscale address; WireGuard encrypts it) or any https:// URL
    auth_env   NAME of the host environment variable holding the shared token (default PM_GPU_WORKER_TOKEN)
    timeout_s  for job submission (default 20)

Only `submit_workflow` is a tool, so only it goes through the approval guard (permit) like any other tool.
`health` and `job_status` are read-only status calls, like MCP discovery. All three respect the kill switch.
"""
from __future__ import annotations

import ipaddress
from typing import Any, Callable
from urllib.parse import urlsplit

import httpx

from ..outbound import require_outbound
from .base import TargetUnavailable, ToolSpec, env_values, require_permit, strip_internal

DEFAULT_AUTH_ENV = "PM_GPU_WORKER_TOKEN"
HEALTH_TIMEOUT = httpx.Timeout(4.0, connect=2.0)
TAILNET_V4 = ipaddress.ip_network("100.64.0.0/10")
TAILNET_V6 = ipaddress.ip_network("fd7a:115c:a1e0::/48")
# Tests inject an httpx transport here (e.g. httpx.MockTransport); None = real network.
TRANSPORT_FACTORY: Callable[[], httpx.BaseTransport] | None = None

TOOLS = [{
    "name": "submit_workflow", "side_effect": "dispatch",
    "description": "Queue one ComfyUI workflow (API format) on the remote GPU workstation. Params: workflow "
                   "(object), optional engine ('comfyui'). Returns the worker's job id.",
    "cost": {"type": "fixed", "amount": 0.0},
    "input_schema": {"type": "object", "required": ["workflow"],
                     "properties": {"workflow": {"type": "object"}, "engine": {"type": "string", "enum": ["comfyui"]}}},
}]


def url_problem(url: str) -> str:
    """'' if the URL is acceptable: https anywhere, plain http only inside the tailnet (or on this machine)."""
    try:
        u = urlsplit(url)
    except ValueError:
        return "not a URL"
    if u.scheme == "https" and u.hostname:
        return ""
    if u.scheme != "http" or not u.hostname:
        return "use http://<tailscale-ip>:8765 or an https:// URL"
    host = u.hostname
    if host in ("localhost", "127.0.0.1") or host.endswith(".ts.net"):
        return ""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return "plain http is only allowed to a Tailscale address (100.x.y.z or *.ts.net)"
    if ip in TAILNET_V4 or ip in TAILNET_V6:
        return ""
    return "plain http is only allowed to a Tailscale address (100.64.0.0/10)"


class GPUWorkerAdapter:
    def __init__(self, config: dict[str, Any]):
        problem = url_problem(str(config.get("url", "")))
        if problem:
            raise RuntimeError(f"GPU worker url: {problem}.")
        self.base = str(config["url"]).rstrip("/")
        self.auth_env = config.get("auth_env") or DEFAULT_AUTH_ENV
        self.timeout = float(config.get("timeout_s", 20))

    def _client(self, timeout: httpx.Timeout | float) -> httpx.Client:
        token = env_values({"t": self.auth_env})["t"].strip()
        if not token:                                # Compose passes an unset .env value as ""
            raise RuntimeError(f"Environment variable(s) not set on this machine: {self.auth_env}.")
        kw: dict[str, Any] = {"base_url": self.base, "timeout": timeout,
                              "headers": {"Authorization": f"Bearer {token}", "Accept": "application/json"}}
        if TRANSPORT_FACTORY is not None:
            kw["transport"] = TRANSPORT_FACTORY()
        return httpx.Client(**kw)

    def run(self, tool: ToolSpec, params: dict[str, Any]) -> dict[str, Any]:
        permit = require_permit(tool)
        require_outbound(f"GPU worker tool {tool.name}")
        if tool.name != "submit_workflow":
            raise RuntimeError(f"The GPU worker has no tool {tool.name}.")
        p = strip_internal(params)
        body = {"engine": p.get("engine", "comfyui"), "workflow": p.get("workflow"), "client_ref": permit.action_id}
        try:
            with self._client(httpx.Timeout(self.timeout, connect=3.0)) as c:
                r = c.post("/v1/jobs", json=body)
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:   # never connected (asleep, off): nothing was sent
            raise TargetUnavailable(f"The GPU worker at {self.base} is offline or unreachable ({exc}).") from exc
        if r.status_code == 503:                     # refused before queueing (paused, busy, ComfyUI down)
            raise TargetUnavailable(f"The GPU worker is not accepting jobs: {_message(r)}")
        if r.status_code in (401, 403):
            raise RuntimeError(f"The GPU worker refused the credentials ({r.status_code}): check {self.auth_env} "
                               "matches COPM_WORKER_TOKEN and this server's Tailscale IP is allowed.")
        if r.status_code >= 400:
            raise RuntimeError(f"GPU worker HTTP {r.status_code}: {_message(r)}")
        return {"status": r.status_code, "data": r.json(), "text": None}

    def health(self) -> dict[str, Any]:
        require_outbound("GPU worker health check")
        with self._client(HEALTH_TIMEOUT) as c:
            r = c.get("/v1/health")
        if r.status_code in (401, 403):
            return {"http_status": r.status_code, "message": _message(r)}
        r.raise_for_status()
        return {"http_status": r.status_code, **r.json()}

    def job_status(self, job_id: str) -> dict[str, Any]:
        require_outbound("GPU worker job status")
        with self._client(HEALTH_TIMEOUT) as c:
            r = c.get(f"/v1/jobs/{job_id}")
        if r.status_code >= 400:
            raise RuntimeError(f"GPU worker HTTP {r.status_code}: {_message(r)}")
        return r.json()


def _message(r: httpx.Response) -> str:
    try:
        return str(r.json().get("message", ""))[:300] or r.text[:300]
    except ValueError:
        return r.text[:300]
