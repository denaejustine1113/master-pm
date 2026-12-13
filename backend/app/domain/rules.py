"""Declarative rule expressions (pack data) evaluated against a context dict.

Expression forms (JSON):
  {"op": "true"} / {"op": "false"}
  {"op": "exists", "path": "state.brief.objective"}          non-empty value
  {"op": "eq"|"ne"|"gt"|"gte"|"lt"|"lte", "path": "...", "value": x}    or "value_path": "..."
  {"op": "in"|"not_in", "path": "...", "values": [...]}
  {"op": "regex"|"not_regex", "path": "...", "pattern": "..."}
  {"op": "len_gte"|"len_lte", "path": "...", "value": n}
  {"op": "all"|"any", "exprs": [...]}   {"op": "not", "expr": {...}}
Paths are dotted; list indices allowed ("state.spec.requirements.0").
"""
from __future__ import annotations

import re
from typing import Any

from .errors import Invalid

MISSING = object()


def resolve(ctx: dict[str, Any], path: str) -> Any:
    cur: Any = ctx
    for part in path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part, MISSING)
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return MISSING
        if cur is MISSING:
            return MISSING
    return cur


def _num(x: Any) -> float | None:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def evaluate(expr: dict[str, Any], ctx: dict[str, Any]) -> bool:
    op = expr.get("op")
    if op == "true":
        return True
    if op == "false":
        return False
    if op == "all":
        return all(evaluate(e, ctx) for e in expr.get("exprs", []))
    if op == "any":
        return any(evaluate(e, ctx) for e in expr.get("exprs", []))
    if op == "not":
        return not evaluate(expr["expr"], ctx)
    if "path" not in expr:
        raise Invalid(f"Rule expression {op!r} needs a path.")
    v = resolve(ctx, expr["path"])
    if op == "exists":
        return v is not MISSING and v not in (None, "", [], {})
    other = resolve(ctx, expr["value_path"]) if "value_path" in expr else expr.get("value")
    if op == "eq":
        return v == other
    if op == "ne":
        return v != other
    if op in ("gt", "gte", "lt", "lte"):
        a, b = _num(None if v is MISSING else v), _num(None if other is MISSING else other)
        if a is None or b is None:
            return False
        return {"gt": a > b, "gte": a >= b, "lt": a < b, "lte": a <= b}[op]
    if op == "in":
        return v in expr.get("values", [])
    if op == "not_in":
        return v not in expr.get("values", [])
    if op in ("regex", "not_regex"):
        hit = isinstance(v, str) and re.search(expr["pattern"], v, re.I) is not None
        return hit if op == "regex" else not hit
    if op in ("len_gte", "len_lte"):
        n = len(v) if isinstance(v, (list, dict, str)) else 0
        return n >= other if op == "len_gte" else n <= other
    raise Invalid(f"Unknown rule operator {op!r}.")


def run_rules(rules: list, scope: str, ctx: dict[str, Any], only: list[str] | None = None) -> list[dict[str, Any]]:
    """Evaluate pack rules of one scope. Returns result rows (status pass | fail | n/a)."""
    out = []
    for r in rules:
        if r.scope != scope or (only is not None and r.key not in only):
            continue
        if r.applies_when and not evaluate(r.applies_when, ctx):
            status = "n/a"
        else:
            status = "pass" if evaluate(r.check, ctx) else "fail"
        out.append({"rule": r.key, "name": r.name, "severity": r.severity, "status": status,
                    "message": "" if status != "fail" else (r.message or r.description or r.name)})
    return out


def blocking(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in results if r["status"] == "fail" and r["severity"] == "block"]
