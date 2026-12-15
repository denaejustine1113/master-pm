"""Connector manifests, cost models and the adapter registry.

Every connector declares (or discovers) its tools. A tool's side-effect class is
set by the director: discovered tools start as `unclassified` and are blocked
until classified. Nothing calls an adapter directly: the Action Guard
(domain/guard.py) is the only caller.

Credentials are never stored. Configs reference *environment variable names*
(`headers_from_env`, `env_from`); values are read from the host environment at
call time, or injected by an egress proxy.
"""
from __future__ import annotations

import os
import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Iterator, Literal, Protocol

from pydantic import BaseModel, Field

SideEffect = Literal["unclassified", "read_only", "llm", "paid", "dispatch", "destructive"]
CLASSIFIED = ("read_only", "llm", "paid", "dispatch", "destructive")
SECRET_KEY_RX = re.compile(r"(api[_-]?key|token|secret|password|passwd|bearer|credential|authorization)", re.I)
ENV_NAME_RX = re.compile(r"^[A-Z_][A-Z0-9_]{0,63}$")


class CostModel(BaseModel):
    type: Literal["fixed", "per_unit", "manual"] = "manual"
    amount: float = 0.0
    unit_param: str = ""                 # params key holding the unit count (per_unit)


class HttpCall(BaseModel):
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"] = "POST"
    path: str = "/"                      # may contain {param} placeholders
    query: list[str] = Field(default_factory=list)
    body: Literal["rest", "none"] = "rest"   # rest = params not used in path/query go in the JSON body


class ToolSpec(BaseModel):
    name: str
    side_effect: SideEffect = "unclassified"
    description: str = ""
    cost: CostModel = Field(default_factory=CostModel)
    cost_result_path: str = ""           # dotted path to the actual cost in the tool result
    input_schema: dict[str, Any] = Field(default_factory=dict)
    annotations: dict[str, Any] = Field(default_factory=dict)   # server hints, never trusted on their own
    suggested_side_effect: str = ""
    fingerprint: str = ""                # hash of name+description+schema at classification time
    available: bool = True               # false when the server stopped advertising the tool
    http: HttpCall | None = None


class Manifest(BaseModel):
    tools: list[ToolSpec] = Field(default_factory=list)

    def tool(self, name: str) -> ToolSpec | None:
        return next((t for t in self.tools if t.name == name), None)


def estimate(tool: ToolSpec, params: dict[str, Any]) -> tuple[float, str]:
    if "_estimated_cost" in params:
        v = float(params["_estimated_cost"])
        return v, f"manual estimate supplied with the action ({v})"
    c = tool.cost
    if c.type == "fixed":
        return c.amount, f"fixed {c.amount} per call (manifest)"
    if c.type == "per_unit":
        units = float(params.get(c.unit_param, 0) or 0)
        return round(c.amount * units, 4), f"{units} x {c.amount} per {c.unit_param} (manifest)"
    return 0.0, "no cost model: add params._estimated_cost"


def check_config(config: dict[str, Any]) -> list[str]:
    """Reject anything that looks like a stored secret; env references must be variable *names*."""
    problems = []

    def walk(obj: Any, path: str) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                p = f"{path}.{k}" if path else k
                if k in ("headers_from_env", "env_from"):
                    if not isinstance(v, dict) or not all(isinstance(x, str) and ENV_NAME_RX.match(x) for x in v.values()):
                        problems.append(f"{p} must map names to ENVIRONMENT_VARIABLE names, never values.")
                    continue
                if k == "headers":
                    problems.append(f"{p}: literal headers are not stored; use headers_from_env.")
                    continue
                if SECRET_KEY_RX.search(k):
                    problems.append(f"{p}: never store secrets in connector config.")
                walk(v, p)
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                walk(v, f"{path}[{i}]")
        elif isinstance(obj, str) and re.search(r"(sk-[A-Za-z0-9]{12,}|Bearer\s+\S{12,}|Key\s+\S{16,})", obj):
            problems.append(f"{path}: looks like a credential value.")
    walk(config, "")
    return problems


def env_values(mapping: dict[str, str]) -> dict[str, str]:
    """Resolve {header_or_var: ENV_NAME} from the host environment. Missing names raise with the name only."""
    out, missing = {}, []
    for key, env_name in (mapping or {}).items():
        val = os.environ.get(env_name)
        if val is None:
            missing.append(env_name)
        else:
            out[key] = val
    if missing:
        raise RuntimeError(f"Environment variable(s) not set on this machine: {', '.join(missing)}.")
    return out


class Adapter(Protocol):
    def run(self, tool: ToolSpec, params: dict[str, Any]) -> dict[str, Any]: ...


# ------------------------------------------------------------------ execution permits
# A tool call can only happen inside guard.execute: after the action's approval, budget and gate checks,
# the guard opens a permit for exactly that action and tool. Every adapter's run() checks it first, so a
# code path that skips the guard fails closed instead of calling the outside world.
@dataclass(frozen=True)
class _Permit:
    action_id: str
    tool: str


_PERMIT: ContextVar[_Permit | None] = ContextVar("pm_execution_permit", default=None)


class TargetUnavailable(RuntimeError):
    """The remote end could not be reached or refused before doing anything: nothing ran, the call may be retried."""


class GuardBypass(RuntimeError):
    """A connector tool was called without passing through the approval guard."""


@contextmanager
def execution_permit(action_id: str, tool: str) -> Iterator[None]:
    """Only guard.execute may open this (enforced by tests/test_guard_boundary.py)."""
    token = _PERMIT.set(_Permit(action_id, tool))
    try:
        yield
    finally:
        _PERMIT.reset(token)


def require_permit(tool: ToolSpec) -> _Permit:
    p = _PERMIT.get()
    if p is None:
        raise GuardBypass(f"Refused to call {tool.name}: connector tools run only through the approval guard.")
    if p.tool != tool.name:
        raise GuardBypass(f"Refused to call {tool.name}: the open permit is for {p.tool} ({p.action_id}).")
    return p


class DryRunAdapter:
    """Simulates every tool. Nothing leaves the machine; spend is recorded as 'simulated'."""

    def run(self, tool: ToolSpec, params: dict[str, Any]) -> dict[str, Any]:
        require_permit(tool)
        return {"simulated": True, "tool": tool.name,
                "echo": {k: v for k, v in params.items() if not k.startswith("_")}}


def adapter_for(kind: str, config: dict[str, Any]) -> Adapter:
    if kind == "dryrun":
        return DryRunAdapter()
    if kind == "mcp":
        from .mcp_adapter import MCPAdapter
        return MCPAdapter(config)
    if kind == "http":
        from .http_adapter import HTTPAdapter
        return HTTPAdapter(config)
    if kind == "gpu_worker":
        from .gpu_worker import GPUWorkerAdapter
        return GPUWorkerAdapter(config)
    raise RuntimeError(f"No adapter for connector kind {kind!r}.")


def strip_internal(params: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in params.items() if not k.startswith("_")}
