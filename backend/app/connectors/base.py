"""Connector manifests and adapters.

Every connector declares its tools with a side-effect class and a cost model.
Nothing calls an adapter directly: the Action Guard (domain/guard.py) is the
only caller. Milestone 1 ships the dry-run adapter; MCP and HTTP adapters
arrive in the connectors milestone and plug into the same interface.
"""
from __future__ import annotations

from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

SideEffect = Literal["read_only", "llm", "paid", "dispatch", "destructive"]
SIDE_EFFECTS = ("read_only", "llm", "paid", "dispatch", "destructive")


class CostModel(BaseModel):
    type: Literal["fixed", "per_unit", "manual"] = "manual"
    amount: float = 0.0
    unit_param: str = ""                 # params key holding the unit count (per_unit)


class ToolSpec(BaseModel):
    name: str
    side_effect: SideEffect
    description: str = ""
    cost: CostModel = Field(default_factory=CostModel)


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


class Adapter(Protocol):
    def run(self, tool: str, params: dict[str, Any]) -> dict[str, Any]: ...


class DryRunAdapter:
    """Simulates every tool. Nothing leaves the machine; spend is recorded as 'simulated'."""

    def run(self, tool: str, params: dict[str, Any]) -> dict[str, Any]:
        return {"simulated": True, "tool": tool, "echo": {k: v for k, v in params.items() if not k.startswith("_")}}


class UnavailableAdapter:
    def __init__(self, kind: str):
        self.kind = kind

    def run(self, tool: str, params: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError(f"{self.kind} connectors are not available until the connectors milestone.")


def adapter_for(kind: str) -> Adapter:
    return DryRunAdapter() if kind == "dryrun" else UnavailableAdapter(kind)
