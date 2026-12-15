"""No code path reaches a connector tool without passing through the approval guard.

Two layers, both tested here:
1. Static: in the whole `app/` package, only guard.execute opens an execution permit and calls `.run()` on an
   adapter; adapters are only built by `adapter_for` (and used elsewhere for read-only discovery); every
   adapter class checks the permit first thing in `run`.
2. Runtime: calling any adapter's `run` without the guard's permit raises GuardBypass before any I/O, and a
   permit for one tool does not unlock another.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from app.connectors.base import (DryRunAdapter, GuardBypass, ToolSpec, adapter_for, execution_permit,
                                 require_permit)

APP = Path(__file__).resolve().parents[1] / "app"
ADAPTER_CLASSES = {"DryRunAdapter", "MCPAdapter", "HTTPAdapter", "GPUWorkerAdapter"}


def _modules():
    for f in sorted(APP.rglob("*.py")):
        yield f.relative_to(APP).as_posix(), ast.parse(f.read_text(encoding="utf-8"))


def _enclosing_functions(tree: ast.AST) -> dict[ast.AST, str]:
    owner: dict[ast.AST, str] = {}
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for n in ast.walk(fn):
                owner.setdefault(n, fn.name) if n is not fn else None
    return owner


def test_only_guard_execute_opens_a_permit_and_runs_a_tool():
    permits, runs = [], []
    for name, tree in _modules():
        owner = _enclosing_functions(tree)
        for n in ast.walk(tree):
            if not isinstance(n, ast.Call):
                continue
            f = n.func
            if isinstance(f, ast.Name) and f.id == "execution_permit" or \
               isinstance(f, ast.Attribute) and f.attr == "execution_permit":
                permits.append((name, owner.get(n)))
            # <adapter>.run(...) where <adapter> is adapter_for(...) or an adapter class instance
            if isinstance(f, ast.Attribute) and f.attr == "run" and isinstance(f.value, ast.Call):
                inner = f.value.func
                built = inner.id if isinstance(inner, ast.Name) else getattr(inner, "attr", "")
                if built in {"adapter_for"} | ADAPTER_CLASSES:
                    runs.append((name, owner.get(n)))
    assert permits == [("domain/guard.py", "execute")]
    assert runs == [("domain/guard.py", "execute")]


def test_adapters_are_only_built_by_adapter_for_and_used_elsewhere_only_to_discover():
    for name, tree in _modules():
        owner = _enclosing_functions(tree)
        for n in ast.walk(tree):
            if isinstance(n, ast.Call):
                f = n.func
                callee = f.id if isinstance(f, ast.Name) else getattr(f, "attr", "")
                if callee in ADAPTER_CLASSES:
                    assert (name, owner.get(n)) == ("connectors/base.py", "adapter_for"), (name, callee)
                if callee == "adapter_for" and name != "connectors/base.py":
                    parent_attr = next((p.attr for p in ast.walk(tree) if isinstance(p, ast.Attribute)
                                        and p.value is n), None)
                    # tool calls only in the guard; elsewhere only read-only status calls (discovery, worker health)
                    assert (name, parent_attr) in {("domain/guard.py", "run"), ("domain/connectors.py", "discover"),
                                                   ("domain/gpu_worker.py", "health"),
                                                   ("domain/gpu_worker.py", "job_status")}, \
                        (name, parent_attr)


def test_every_adapter_checks_the_permit_before_anything_else():
    found = set()
    for name, tree in _modules():
        if not name.startswith("connectors/"):
            continue
        for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
            run = next((m for m in cls.body if isinstance(m, ast.FunctionDef) and m.name == "run"), None)
            if run is None or cls.name == "Adapter":            # the Protocol declares run without a body
                continue
            found.add(cls.name)
            first = run.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):   # skip a docstring
                first = run.body[1]
            call = first.value if isinstance(first, (ast.Expr, ast.Assign)) else None    # require_permit(...) or p = …
            assert isinstance(call, ast.Call) and getattr(call.func, "id", "") == "require_permit", \
                f"{cls.name}.run must call require_permit first"
    assert found == ADAPTER_CLASSES


# ------------------------------------------------------------------ runtime
TOOL = ToolSpec(name="simulate_paid_job", side_effect="paid")


@pytest.mark.parametrize("kind,config", [
    ("dryrun", {}),
    ("mcp", {"transport": "http", "url": "http://127.0.0.1:9/never-contacted"}),
    ("http", {"base_url": "http://127.0.0.1:9"}),
    ("gpu_worker", {"url": "http://127.0.0.1:9"}),
])
def test_running_a_tool_outside_the_guard_is_refused_before_any_io(kind, config):
    tool = TOOL if kind != "http" else ToolSpec(name="t", side_effect="paid", http={"method": "POST", "path": "/x"})
    with pytest.raises(GuardBypass, match="only through the approval guard"):
        adapter_for(kind, config).run(tool, {"units": 1})


def test_a_permit_unlocks_only_its_own_tool_and_closes_after():
    with execution_permit("act_1", "simulate_paid_job"):
        assert DryRunAdapter().run(TOOL, {"units": 1})["simulated"] is True
        with pytest.raises(GuardBypass, match="permit is for simulate_paid_job"):
            DryRunAdapter().run(ToolSpec(name="simulate_delete", side_effect="destructive"), {})
    with pytest.raises(GuardBypass):
        require_permit(TOOL)
