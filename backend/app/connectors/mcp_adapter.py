"""MCP connector adapter (official `mcp` SDK, v2 client).

Config (non-secret):
  transport: "stdio" | "http"
  stdio:  command, args[], cwd, env_from {SERVER_VAR: HOST_ENV_NAME}
  http:   url, headers_from_env {Header-Name: HOST_ENV_NAME}
  timeout_s: per-call timeout (default 120)

Discovery (`list_tools`) is read-only. `call_tool` runs only through the Action Guard.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sys
from typing import Any

from ..outbound import require_outbound
from .base import ToolSpec, env_values, require_permit, strip_internal

DEFAULT_TIMEOUT_S = 120.0


def _run(coro):
    """Run a coroutine from sync code (FastAPI runs sync endpoints in worker threads without a loop)."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor(1) as ex:
        return ex.submit(asyncio.run, coro).result()


def fingerprint(name: str, description: str, schema: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps({"n": name, "d": description, "s": schema}, sort_keys=True).encode()).hexdigest()[:16]


def suggest(annotations: dict[str, Any]) -> str:
    """Server hints -> a *suggestion* for the director. Never applied automatically."""
    if annotations.get("read_only_hint") is True:
        return "read_only"
    if annotations.get("destructive_hint") is True:
        return "destructive"
    if annotations.get("open_world_hint") is True:
        return "dispatch"
    return ""


class MCPAdapter:
    def __init__(self, config: dict[str, Any]):
        self.config = config
        self.timeout = float(config.get("timeout_s", DEFAULT_TIMEOUT_S))

    def _target(self):
        from mcp import StdioServerParameters
        t = self.config.get("transport", "stdio")
        if t == "stdio":
            cmd = self.config.get("command") or ""
            if not cmd:
                raise RuntimeError("stdio MCP connector has no command.")
            env = {**{k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG", "PYTHONPATH")},
                   **env_values(self.config.get("env_from", {}))}
            return StdioServerParameters(command=sys.executable if cmd == "python" else cmd,
                                         args=list(self.config.get("args", [])), cwd=self.config.get("cwd") or None,
                                         env=env)
        if t == "http":
            from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client
            url = self.config.get("url") or ""
            if not url.startswith(("https://", "http://127.0.0.1", "http://localhost")):
                raise RuntimeError("Remote MCP servers must use https.")
            client = create_mcp_http_client(headers=env_values(self.config.get("headers_from_env", {})))
            return streamable_http_client(url, http_client=client)
        raise RuntimeError(f"Unknown MCP transport {t!r}.")

    async def _discover(self) -> list[dict[str, Any]]:
        from mcp import Client
        async with Client(self._target(), read_timeout_seconds=self.timeout) as c:
            res = await c.list_tools()
        out = []
        for t in res.tools:
            ann = t.annotations.model_dump(exclude_none=True) if t.annotations else {}
            schema = t.input_schema or {}
            out.append({"name": t.name, "description": t.description or "", "input_schema": schema,
                        "annotations": ann, "suggested_side_effect": suggest(ann),
                        "fingerprint": fingerprint(t.name, t.description or "", schema)})
        return out

    def discover(self) -> list[dict[str, Any]]:
        require_outbound("MCP discovery")
        return _run(asyncio.wait_for(self._discover(), self.timeout))

    async def _call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        from mcp import Client
        async with Client(self._target(), read_timeout_seconds=self.timeout) as c:
            r = await c.call_tool(name, args, read_timeout_seconds=self.timeout)
        texts = [b.text for b in r.content if getattr(b, "type", "") == "text"]
        data: Any = r.structured_content
        if data is None and len(texts) == 1:
            try:
                data = json.loads(texts[0])
            except (ValueError, TypeError):
                data = None
        if r.is_error:
            raise RuntimeError("MCP tool error: " + (" ".join(texts)[:500] or "unknown error"))
        return {"data": data, "text": texts, "other_content": [b.type for b in r.content if b.type != "text"]}

    def run(self, tool: ToolSpec, params: dict[str, Any]) -> dict[str, Any]:
        require_permit(tool)
        require_outbound(f"MCP tool {tool.name}")
        return _run(asyncio.wait_for(self._call(tool.name, strip_internal(params)), self.timeout))
