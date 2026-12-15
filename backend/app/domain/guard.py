"""Action Guard: the single policy decision point for every connector tool call.

propose -> classify (manifest; unknown tools fail closed) -> platform invariants
(no unattended spend, connector connected, retry cap) -> pack action rules
(budget, gates, ...) -> approval card -> typed YES bound to the parameter digest
(single use, expiring) -> execute through the adapter -> ledger + audit.

Read-only tools are auto-approved. Everything with a side effect (llm, paid,
dispatch, destructive) needs the director's YES. Requests from subagents or
background processes are never approvable for anything but read-only tools.
"""
from __future__ import annotations

import hashlib
import json
from datetime import timedelta
from typing import Any

from sqlmodel import Session, func, select

from pathlib import Path

from .. import outbound
from ..connectors.base import Manifest, TargetUnavailable, adapter_for, estimate, execution_permit
from ..db.tables import Action, Approval, BudgetEntry, Connector, Project, utcnow
from . import audit, context
from .auth import approval_fields
from .locks import get_for_update, lock_project
from .errors import ConfirmationRequired, Conflict, Invalid, NotFound
from .packs import PackSpec
from .rules import blocking, run_rules

CONFIRM = "YES"
UNATTENDED = {"subagent", "background"}
REQUESTERS = {"director", "pm_agent", "subagent", "background"}
OPEN_STATUSES = {"pending_approval", "approved", "auto_approved"}
ATTEMPT_STATUSES = {"approved", "executing", "succeeded", "failed"}


def digest(connector_id: str, tool: str, params: dict[str, Any], asset_key: str | None) -> str:
    body = json.dumps({"c": connector_id, "t": tool, "p": params, "a": asset_key}, sort_keys=True, default=str)
    return hashlib.sha256(body.encode()).hexdigest()


def _checks(s: Session, project: Project, spec: PackSpec, a: Action, conn: Connector | None,
            exclude_self: bool = False) -> tuple[list[str], list[dict[str, Any]]]:
    reasons: list[str] = []
    if conn is None:
        reasons.append("Connector not found.")
    elif conn.status != "connected":
        reasons.append(f"Connector {conn.name} is {conn.status}.")
    if a.requested_by in UNATTENDED and a.side_effect != "read_only":
        reasons.append(f"Platform invariant: a {a.requested_by} can never trigger {a.side_effect} actions; "
                       "only the director's YES can.")
    if a.asset_key and a.side_effect != "read_only":
        q = select(func.count()).select_from(Action).where(
            Action.project_id == project.id, Action.asset_key == a.asset_key, Action.tool == a.tool,
            Action.status.in_(ATTEMPT_STATUSES))
        if exclude_self:
            q = q.where(Action.id != a.id)
        attempts = s.exec(q).one()
        cap = int(project.settings.get("retry_cap", 3))
        if attempts >= cap:
            reasons.append(f"Retry cap reached for {a.asset_key}/{a.tool}: {attempts} of {cap} attempts used. "
                           "Rewrite the failed instruction or raise the cap deliberately.")
    ctx = context.build(s, project, spec, {"action": {
        "tool": a.tool, "connector": a.connector_name, "side_effect": a.side_effect, "params": a.params,
        "estimated_cost": a.estimated_cost, "requested_by": a.requested_by, "asset_key": a.asset_key}})
    if exclude_self and a.status == "approved" and a.side_effect == "paid":   # don't count our own commitment
        ctx["budget"]["remaining"] = round(ctx["budget"]["remaining"] + a.estimated_cost, 4)
    results = run_rules(spec.rules, "action", ctx)
    reasons += [r["message"] for r in blocking(results)]
    return reasons, results


def propose(s: Session, project: Project, spec: PackSpec, connector_id: str, tool: str, params: dict[str, Any],
            asset_key: str | None = None, requested_by: str = "pm_agent", note: str = "",
            revised_from: str | None = None) -> Action:
    if requested_by not in REQUESTERS:
        raise Invalid(f"requested_by must be one of {sorted(REQUESTERS)}.")
    lock_project(s, project.id)                  # budget and retry-cap checks see committed spend
    conn = s.get(Connector, connector_id)
    if conn is not None and conn.project_id != project.id:
        conn = None
    spec_tool = Manifest.model_validate(conn.manifest).tool(tool) if conn else None
    a = Action(project_id=project.id, connector_id=connector_id, connector_name=conn.name if conn else "",
               tool=tool, params=params, asset_key=asset_key, requested_by=requested_by, note=note,
               revised_from=revised_from, digest=digest(connector_id, tool, params, asset_key))
    results: list[dict[str, Any]] = []
    if spec_tool is None:
        a.side_effect = "destructive"                   # fail closed
        reasons = [f"Tool '{tool}' is not declared in the connector manifest (fail closed)."]
    elif spec_tool.side_effect == "unclassified":
        a.side_effect = "destructive"                   # fail closed until the director classifies it
        reasons = [f"Tool '{tool}' has not been classified yet: the director must set its side effect and cost."]
    elif not spec_tool.available:
        a.side_effect = spec_tool.side_effect
        reasons = [f"Tool '{tool}' is no longer offered by {conn.name}."]
    else:
        a.side_effect = spec_tool.side_effect
        a.estimated_cost, a.cost_basis = estimate(spec_tool, params)
        reasons, results = _checks(s, project, spec, a, conn)
    a.blocked_reasons, a.rule_results = reasons, results
    if reasons:
        a.status = "blocked"
    elif a.side_effect == "read_only":
        a.status = "auto_approved"
    else:
        a.status = "pending_approval"
    s.add(a)
    audit.record(s, project.id, requested_by, "action.proposed",
                 {"action_id": a.id, "tool": tool, "connector": a.connector_name, "side_effect": a.side_effect,
                  "estimated_cost": a.estimated_cost, "status": a.status, "blocked": reasons})
    s.commit()
    return a


def get(s: Session, project: Project, action_id: str) -> Action:
    a = s.get(Action, action_id)
    if a is None or a.project_id != project.id:
        raise NotFound(f"No action {action_id}.")
    return a


def _locked(s: Session, project: Project, action_id: str) -> Action:
    """The project and the action row, locked until this transaction ends, with the action re-read."""
    lock_project(s, project.id)
    a = get_for_update(s, Action, action_id)
    if a is None or a.project_id != project.id:
        raise NotFound(f"No action {action_id}.")
    return a


def _approval(s: Session, a: Action) -> Approval | None:
    return s.exec(select(Approval).where(Approval.target_type == "action", Approval.target_id == a.id,
                                         Approval.decision == "approve").order_by(Approval.decided_at.desc())).first()


def sweep_expired(s: Session, project: Project) -> int:
    n = 0
    now = utcnow().replace(tzinfo=None)
    for a in s.exec(select(Action).where(Action.project_id == project.id, Action.status == "approved")):
        ap = _approval(s, a)
        if ap and ap.expires_at and ap.expires_at.replace(tzinfo=None) < now:
            a.status, a.updated_at = "expired", utcnow()
            s.add(a)
            audit.record(s, project.id, "system", "action.expired", {"action_id": a.id})
            n += 1
    if n:
        s.commit()
    return n


def card(s: Session, project: Project, a: Action) -> dict[str, Any]:
    """Everything the director must see before typing YES."""
    conn = s.get(Connector, a.connector_id)
    tool = Manifest.model_validate(conn.manifest).tool(a.tool) if conn else None
    b = context.budget(s, project)
    ap = _approval(s, a)
    return {
        "action": a.model_dump(mode="json"),
        "connector": {"name": a.connector_name, "kind": conn.kind if conn else "", "purpose": conn.purpose if conn else ""},
        "tool": {"name": a.tool, "description": tool.description if tool else "", "side_effect": a.side_effect},
        "params": {k: v for k, v in a.params.items() if not k.startswith("_")},
        "cost": {"estimate": a.estimated_cost, "basis": a.cost_basis, "currency": b["currency"],
                 "budget_remaining_before": b["remaining"] + (a.estimated_cost if a.status == "approved" else 0),
                 "budget_remaining_after": b["remaining"] - (0 if a.status == "approved" else
                                                            (a.estimated_cost if a.side_effect == "paid" else 0))},
        "rule_results": a.rule_results,
        "blocked_reasons": a.blocked_reasons,
        "needs_confirmation": a.status == "pending_approval",
        "confirm_phrase": CONFIRM,
        "approval": ap.model_dump(mode="json") if ap else None,
        "dry_run": conn is not None and conn.kind == "dryrun",
        "superseded_by": _superseded_by(s, a),
        "rejection": _rejection(s, a),
        "retry": _retry(s, project, a),
    }


def _superseded_by(s: Session, a: Action) -> str | None:
    if a.status != "superseded":
        return None
    nxt = s.exec(select(Action).where(Action.project_id == a.project_id, Action.revised_from == a.id)
                 .order_by(Action.created_at.desc())).first()
    return nxt.id if nxt else None


def _rejection(s: Session, a: Action) -> dict[str, Any] | None:
    if a.status != "rejected":
        return None
    r = s.exec(select(Approval).where(Approval.target_type == "action", Approval.target_id == a.id,
                                      Approval.decision == "reject").order_by(Approval.decided_at.desc())).first()
    return {"by": r.decided_by, "reason": r.note, "at": r.decided_at.isoformat()} if r else None


def _retry(s: Session, project: Project, a: Action) -> dict[str, int] | None:
    """Attempts used against the retry cap for this asset + tool (cap applies to non-read-only actions)."""
    if not a.asset_key or a.side_effect == "read_only":
        return None
    used = s.exec(select(func.count()).select_from(Action).where(
        Action.project_id == project.id, Action.asset_key == a.asset_key, Action.tool == a.tool,
        Action.status.in_(ATTEMPT_STATUSES))).one()
    return {"attempts": int(used), "cap": int(project.settings.get("retry_cap", 3))}


def approve(s: Session, project: Project, spec: PackSpec, action_id: str, confirmation: str,
            actor: str = "director") -> Action:
    sweep_expired(s, project)
    a = _locked(s, project, action_id)
    if actor != "director":
        raise Conflict("Only the director can approve actions.")
    if a.status != "pending_approval":
        raise Conflict(f"Action is {a.status}; only pending_approval actions can be approved.")
    if confirmation.strip() != CONFIRM:
        raise ConfirmationRequired('Approving a side-effect action needs the exact confirmation "YES".')
    conn = s.get(Connector, a.connector_id)
    reasons, results = _checks(s, project, spec, a, conn)
    if reasons:
        a.status, a.blocked_reasons, a.rule_results, a.updated_at = "blocked", reasons, results, utcnow()
        s.add(a)
        audit.record(s, project.id, actor, "action.blocked_at_approval", {"action_id": a.id, "reasons": reasons})
        s.commit()
        raise Conflict("The action no longer passes its checks.", reasons=reasons)
    ttl = int(project.settings.get("approval_ttl_minutes", 30))
    s.add(Approval(project_id=project.id, target_type="action", target_id=a.id, decision="approve",
                   confirmation=CONFIRM, digest=a.digest, **approval_fields(actor),
                   expires_at=utcnow() + timedelta(minutes=ttl)))
    a.status, a.updated_at = "approved", utcnow()
    s.add(a)
    audit.record(s, project.id, actor, "action.approved",
                 {"action_id": a.id, "digest": a.digest, "estimated_cost": a.estimated_cost, "ttl_minutes": ttl})
    s.commit()
    return a


def reject(s: Session, project: Project, action_id: str, reason: str, actor: str = "director") -> Action:
    a = _locked(s, project, action_id)
    if a.status not in OPEN_STATUSES | {"blocked"}:
        raise Conflict(f"Action is {a.status}.")
    s.add(Approval(project_id=project.id, target_type="action", target_id=a.id, decision="reject",
                   note=reason, **approval_fields(actor)))
    a.status, a.updated_at = "rejected", utcnow()
    s.add(a)
    audit.record(s, project.id, actor, "action.rejected", {"action_id": a.id, "reason": reason})
    s.commit()
    return a


def execute(s: Session, project: Project, spec: PackSpec, action_id: str, actor: str = "director",
            home: Path | None = None) -> Action:
    sweep_expired(s, project)                    # may commit, so lock afterwards
    _preflight_remote(s, project, action_id)     # network check before any lock is taken
    a = _locked(s, project, action_id)           # a second Execute waits here, then sees "executing"
    if a.status not in ("approved", "auto_approved"):
        raise Conflict(f"Action is {a.status}; it must be approved (or auto-approved read-only) to run.")
    conn = s.get(Connector, a.connector_id)
    if digest(a.connector_id, a.tool, a.params, a.asset_key) != a.digest:
        raise Conflict("Parameters changed after approval; propose a revision and approve it again.")
    if conn is not None and conn.kind != "dryrun" and outbound.is_blocked():
        raise Conflict("Outbound calls are switched off server-wide. Nothing was sent and the approval is still "
                       "valid until it expires; allow outbound again to run it.")
    ap = None
    if a.status == "approved":
        ap = _approval(s, a)
        if ap is None or ap.consumed or ap.digest != a.digest:
            raise Conflict("No valid, unused approval bound to these exact parameters.")
        if a.requested_by in UNATTENDED and a.side_effect != "read_only":
            raise Conflict("Unattended requesters cannot execute side-effect actions.")
    reasons, results = _checks(s, project, spec, a, conn, exclude_self=True)
    if reasons:
        a.status, a.blocked_reasons, a.rule_results, a.updated_at = "blocked", reasons, results, utcnow()
        s.add(a)
        audit.record(s, project.id, actor, "action.blocked_at_execution", {"action_id": a.id, "reasons": reasons})
        s.commit()
        raise Conflict("The action no longer passes its checks.", reasons=reasons)
    ready_status = a.status
    a.status = "executing"
    s.add(a)
    if ap:
        ap.consumed = True
        s.add(ap)
    s.commit()
    tool_spec = Manifest.model_validate(conn.manifest).tool(a.tool)
    actual, actual_note = a.estimated_cost, "estimate (tool reported no cost)"
    try:
        with execution_permit(a.id, a.tool):
            result = adapter_for(conn.kind, conn.config).run(tool_spec, a.params)
        a.status = "succeeded"
        reported = _at_path(result.get("data"), tool_spec.cost_result_path) if tool_spec.cost_result_path else None
        if isinstance(reported, (int, float)):
            actual, actual_note = float(reported), f"reported by the tool at '{tool_spec.cost_result_path}'"
        a.result = _store_result(home, project.id, a.id, result)
    except TargetUnavailable as exc:  # nothing reached the remote end: hand the approval back, untouched
        a.status, a.updated_at = ready_status, utcnow()
        s.add(a)
        if ap:
            ap.consumed = False
            s.add(ap)
        audit.record(s, project.id, actor, "action.deferred", {"action_id": a.id, "reason": str(exc)[:300]})
        s.commit()
        raise Conflict(f"{exc} Nothing was sent and the approval is still valid until it expires.") from exc
    except Exception as exc:  # adapter failures are recorded, not raised
        a.status, a.result = "failed", {"error": str(exc)[:2000]}
    a.executed_at = a.updated_at = utcnow()
    s.add(a)
    if a.side_effect == "paid" and (a.status == "succeeded" or conn.kind != "dryrun"):
        s.add(BudgetEntry(project_id=project.id, action_id=a.id, amount=actual,
                          kind="simulated" if conn.kind == "dryrun" else "actual",
                          currency=project.settings.get("currency", "USD"),
                          note=f"{actual_note}; basis: {a.cost_basis}"))
    audit.record(s, project.id, actor, "action.executed",
                 {"action_id": a.id, "status": a.status, "dry_run": conn.kind == "dryrun"})
    s.commit()
    return a


def _preflight_remote(s: Session, project: Project, action_id: str) -> None:
    """A GPU worker job is only attempted when the worker says it will take it (fresh health check). When it is
    offline, asleep, paused or busy, the director gets a clear refusal and the approval stays unspent."""
    a = get(s, project, action_id)
    if a.status not in ("approved", "auto_approved") or outbound.is_blocked():
        return                                   # the normal checks below give the right message
    conn = s.get(Connector, a.connector_id)
    if conn is not None and conn.kind == "gpu_worker":
        from . import gpu_worker
        s.commit()                               # hold no transaction across the network call
        gpu_worker.require_available(conn)


def revise(s: Session, project: Project, spec: PackSpec, action_id: str, params: dict[str, Any],
           actor: str = "director") -> Action:
    old = _locked(s, project, action_id)
    if old.status in ("executing", "succeeded", "failed"):
        raise Conflict("Executed actions cannot be revised; propose a new one.")
    if old.status in OPEN_STATUSES | {"blocked"}:
        old.status, old.updated_at = "superseded", utcnow()
        s.add(old)
        audit.record(s, project.id, actor, "action.superseded", {"action_id": old.id})
        s.commit()
    return propose(s, project, spec, old.connector_id, old.tool, params, old.asset_key, old.requested_by,
                   old.note, revised_from=old.id)


MAX_INLINE_RESULT = 64_000


def _at_path(data: Any, path: str) -> Any:
    cur = data
    for part in path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None
    return cur


def _store_result(home: Path | None, project_id: str, action_id: str, result: dict[str, Any]) -> dict[str, Any]:
    """Keep results small in the database; spill large ones to the workspace."""
    body = json.dumps(result, default=str)
    if len(body) <= MAX_INLINE_RESULT or home is None:
        return result if len(body) <= MAX_INLINE_RESULT else {"truncated": True, "preview": body[:4000]}
    from .projects import project_dir
    path = project_dir(home, project_id) / "actions" / f"{action_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return {"stored_at": str(path.relative_to(home)), "bytes": len(body), "preview": body[:4000]}


def recover_interrupted(s: Session) -> list[str]:
    """On startup: actions left 'executing' by a crash are failed, never retried automatically."""
    ids = []
    for a in s.exec(select(Action).where(Action.status == "executing")):
        a.status, a.updated_at = "failed", utcnow()
        a.result = {"error": "Interrupted while executing (process stopped). Not retried automatically: check "
                             "the provider before proposing it again."}
        s.add(a)
        audit.record(s, a.project_id, "system", "action.interrupted", {"action_id": a.id, "tool": a.tool})
        ids.append(a.id)
    if ids:
        s.commit()
    return ids
