"""Connector registry: register, discover (MCP), classify, health, non-overlap.

Safety properties:
* Secrets are never stored: configs hold environment-variable *names* only.
* A local stdio MCP server runs a command on this machine: registering one needs the director's YES.
* Discovered tools start `unclassified` (blocked). Only the director sets a tool's side effect and cost.
* If a server changes a tool's description or input schema after classification (drift / rug-pull),
  the tool drops back to `unclassified` and every pending action for it is blocked.
* Changing a tool's classification blocks its pending actions; they must be re-proposed.
"""
from __future__ import annotations

from typing import Any

from sqlmodel import Session, select

from .. import outbound
from ..connectors.base import CLASSIFIED, ENV_NAME_RX, CostModel, HttpCall, Manifest, ToolSpec, adapter_for, check_config
from ..connectors.mcp_adapter import fingerprint
from ..db.tables import Action, Connector, Project, utcnow
from . import audit
from .errors import ConfirmationRequired, Conflict, Invalid, NotFound

PURPOSES = {"generation", "assembly", "tracking", "storage", "knowledge", "other"}
KINDS = {"dryrun", "mcp", "http", "gpu_worker"}
CONFIRM = "YES"
PENDING = ("pending_approval", "approved", "auto_approved")


def get(s: Session, project: Project, connector_id: str) -> Connector:
    c = s.get(Connector, connector_id)
    if c is None or c.project_id != project.id:
        raise NotFound(f"No connector {connector_id}.")
    return c


def _validate(kind: str, purpose: str, config: dict[str, Any], manifest: Manifest, approval_policy: str) -> None:
    if kind not in KINDS or purpose not in PURPOSES:
        raise Invalid(f"kind must be one of {sorted(KINDS)}; purpose one of {sorted(PURPOSES)}.")
    problems = check_config(config)
    if problems:
        raise Invalid("Never store secrets in connector config; reference environment variable names instead.",
                      problems=problems)
    if kind == "mcp":
        t = config.get("transport")
        if t not in ("stdio", "http"):
            raise Invalid("MCP config needs transport 'stdio' (command, args) or 'http' (url).")
        if t == "stdio" and not config.get("command"):
            raise Invalid("stdio MCP config needs a command.")
        if t == "http" and not str(config.get("url", "")).startswith(("https://", "http://127.0.0.1", "http://localhost")):
            raise Invalid("Remote MCP servers must use an https url.")
    if kind == "http":
        if not str(config.get("base_url", "")).startswith(("https://", "http://127.0.0.1", "http://localhost")):
            raise Invalid("HTTP connectors need an https base_url.")
        if not manifest.tools or any(t.http is None for t in manifest.tools):
            raise Invalid("HTTP connectors declare every tool with an http call definition.")
    if kind == "gpu_worker":
        from ..connectors.gpu_worker import url_problem
        problem = url_problem(str(config.get("url", "")))
        if problem:
            raise Invalid(f"GPU worker url: {problem}.")
        if config.get("auth_env") and not ENV_NAME_RX.match(str(config["auth_env"])):
            raise Invalid("auth_env must be an ENVIRONMENT_VARIABLE name, never the token itself.")
        if {t.name for t in manifest.tools} != {"submit_workflow"}:
            raise Invalid("A GPU worker connector has exactly one tool, submit_workflow (filled in for you).")
    if kind in ("dryrun", "http") and not manifest.tools:
        raise Invalid("A connector manifest must declare its tools.")
    if approval_policy == "auto" and any(t.side_effect != "read_only" for t in manifest.tools):
        raise Invalid("Auto approval is only allowed when every tool is classified read-only.")


def register(s: Session, project: Project, name: str, kind: str, purpose: str, manifest: dict[str, Any],
             config: dict[str, Any] | None = None, approval_policy: str = "manual", confirmation: str = "",
             actor: str = "director") -> Connector:
    config = config or {}
    if kind == "gpu_worker" and not (manifest or {}).get("tools"):
        from ..connectors.gpu_worker import TOOLS
        manifest = {"tools": TOOLS}                    # fixed, pre-classified: submit = dispatch (needs YES)
    m = Manifest.model_validate(manifest or {"tools": []})
    _validate(kind, purpose, config, m, approval_policy)
    if s.exec(select(Connector).where(Connector.project_id == project.id, Connector.name == name)).first():
        raise Conflict(f"Connector {name} already exists.")
    if kind == "mcp" and config.get("transport") == "stdio" and confirmation.strip() != CONFIRM:
        raise ConfirmationRequired(
            f'A stdio MCP server runs "{config.get("command")} {" ".join(config.get("args", []))}" on this machine. '
            'Type YES to register it.')
    for t in m.tools:                                   # declared tools are classified by the director now
        if t.side_effect != "unclassified":
            t.fingerprint = fingerprint(t.name, t.description, t.input_schema)
    c = Connector(project_id=project.id, name=name, kind=kind, purpose=purpose, config=config,
                  manifest=m.model_dump(mode="json"), approval_policy=approval_policy,
                  status="disconnected" if kind == "mcp" else "connected")
    s.add(c)
    audit.record(s, project.id, actor, "connector.registered",
                 {"name": name, "kind": kind, "purpose": purpose, "transport": config.get("transport"),
                  "tools": [t.name for t in m.tools]})
    s.commit()
    return c


def _block_pending(s: Session, project: Project, c: Connector, tool: str, reason: str, actor: str) -> list[str]:
    hit = []
    for a in s.exec(select(Action).where(Action.project_id == project.id, Action.connector_id == c.id,
                                         Action.tool == tool, Action.status.in_(PENDING))):
        a.status, a.blocked_reasons, a.updated_at = "blocked", [reason], utcnow()
        s.add(a)
        hit.append(a.id)
    if hit:
        audit.record(s, project.id, actor, "actions.invalidated", {"connector": c.name, "tool": tool,
                                                                   "actions": hit, "reason": reason})
    return hit


def discover(s: Session, project: Project, connector_id: str, actor: str = "director") -> dict[str, Any]:
    """Read-only: connect, list tools, merge into the manifest. Never calls a tool."""
    c = get(s, project, connector_id)
    if c.kind != "mcp":
        raise Invalid("Discovery is for MCP connectors; HTTP and dry-run connectors declare their tools.")
    try:
        if outbound.is_blocked():        # don't let the kill switch mark the connector "disconnected"
            raise Conflict("Outbound calls are switched off server-wide; discovery made no connection.")
        s.commit()                       # no transaction (or project lock) held across the network call
        found = adapter_for(c.kind, c.config).discover()
    except Exception as exc:  # connection problems are reported, not raised as 500s
        c.status = "disconnected"
        s.add(c)
        audit.record(s, project.id, actor, "connector.discovery_failed", {"name": c.name, "error": str(exc)[:300]})
        s.commit()
        raise Conflict(f"Could not reach {c.name}: {str(exc)[:300]}") from exc
    m = Manifest.model_validate(c.manifest)
    by = {t.name: t for t in m.tools}
    added, drifted, removed = [], [], []
    seen = set()
    for f in found:
        seen.add(f["name"])
        old = by.get(f["name"])
        if old is None:
            m.tools.append(ToolSpec(name=f["name"], description=f["description"], input_schema=f["input_schema"],
                                    annotations=f["annotations"], suggested_side_effect=f["suggested_side_effect"]))
            added.append(f["name"])
            continue
        old.annotations, old.suggested_side_effect, old.available = f["annotations"], f["suggested_side_effect"], True
        if old.side_effect != "unclassified" and old.fingerprint and old.fingerprint != f["fingerprint"]:
            old.side_effect = "unclassified"
            drifted.append(f["name"])
            _block_pending(s, project, c, f["name"], "The server changed this tool's definition; it must be "
                                                     "re-classified and the action re-proposed.", actor)
        old.description, old.input_schema = f["description"], f["input_schema"]
    for t in m.tools:
        if t.name not in seen and t.available:
            t.available = False
            removed.append(t.name)
            _block_pending(s, project, c, t.name, "The server no longer offers this tool.", actor)
    c.manifest, c.status = m.model_dump(mode="json"), "connected"
    s.add(c)
    audit.record(s, project.id, actor, "connector.discovered",
                 {"name": c.name, "added": added, "drifted": drifted, "removed": removed})
    s.commit()
    return {"connector": c.model_dump(mode="json"), "added": added, "drifted": drifted, "removed": removed}


def classify(s: Session, project: Project, connector_id: str, tool_name: str, side_effect: str,
             cost: dict[str, Any] | None = None, cost_result_path: str = "", http: dict[str, Any] | None = None,
             actor: str = "director") -> dict[str, Any]:
    if actor != "director":
        raise Conflict("Only the director classifies tools.")
    if side_effect not in CLASSIFIED:
        raise Invalid(f"side_effect must be one of {list(CLASSIFIED)}.")
    c = get(s, project, connector_id)
    m = Manifest.model_validate(c.manifest)
    t = m.tool(tool_name)
    if t is None:
        raise NotFound(f"{c.name} has no tool {tool_name}.")
    if c.kind == "gpu_worker" and side_effect == "read_only":
        raise Invalid("GPU worker jobs always need the director's approval; they cannot be classified read-only.")
    if c.approval_policy == "auto" and side_effect != "read_only":
        raise Invalid("This connector auto-approves; it may only hold read-only tools. Switch it to manual first.")
    previous = t.side_effect
    t.side_effect = side_effect
    t.cost = CostModel.model_validate(cost) if cost is not None else t.cost
    t.cost_result_path = cost_result_path or t.cost_result_path
    if http is not None:
        t.http = HttpCall.model_validate(http)
    t.fingerprint = fingerprint(t.name, t.description, t.input_schema)
    invalidated = _block_pending(s, project, c, tool_name, f"Tool classification changed ({previous} -> "
                                                           f"{side_effect}); re-propose the action.", actor)
    c.manifest = m.model_dump(mode="json")
    s.add(c)
    audit.record(s, project.id, actor, "connector.tool_classified",
                 {"name": c.name, "tool": tool_name, "from": previous, "to": side_effect,
                  "cost": t.cost.model_dump(), "invalidated": invalidated})
    s.commit()
    return {"tool": t.model_dump(mode="json"), "invalidated_actions": invalidated}


def set_status(s: Session, project: Project, connector_id: str, status: str, actor: str = "director") -> Connector:
    if status not in ("connected", "disconnected", "disabled"):
        raise Invalid("status must be connected, disconnected or disabled.")
    c = get(s, project, connector_id)
    c.status = status
    s.add(c)
    audit.record(s, project.id, actor, "connector.status", {"name": c.name, "status": status})
    s.commit()
    return c


def summary(c: Connector) -> dict[str, Any]:
    tools = c.manifest.get("tools", [])
    counts: dict[str, int] = {}
    for t in tools:
        k = t.get("side_effect", "unclassified") if t.get("available", True) else "unavailable"
        counts[k] = counts.get(k, 0) + 1
    return {**c.model_dump(mode="json"), "tool_counts": counts,
            "needs_classification": [t["name"] for t in tools
                                     if t.get("side_effect") == "unclassified" and t.get("available", True)]}


def overlap_warnings(conns: list[Connector]) -> list[str]:
    """Non-overlap rule: two active connectors should not serve the same purpose with the same tool."""
    seen: dict[tuple[str, str], str] = {}
    out = []
    for c in conns:
        if c.status != "connected" or c.kind == "dryrun":
            continue
        for t in c.manifest.get("tools", []):
            k = (c.purpose, t["name"])
            if k in seen:
                out.append(f"{c.name} and {seen[k]} both provide '{t['name']}' for {c.purpose}.")
            seen.setdefault(k, c.name)
    return out
