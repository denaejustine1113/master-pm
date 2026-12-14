"""HTTP (REST) connector adapter.

Config (non-secret): base_url (https), headers_from_env {Header: HOST_ENV_NAME}, timeout_s.
Each manifest tool carries `http: {method, path, query[], body}`; `{name}` placeholders
in the path are filled from params, `query` params go to the query string, the rest
go in the JSON body (body="rest") or nowhere (body="none").
"""
from __future__ import annotations

import re
from typing import Any, Callable

import httpx

from ..outbound import require_outbound
from .base import ToolSpec, env_values, require_permit, strip_internal

MAX_TEXT = 200_000
# Tests inject an httpx transport here (e.g. httpx.MockTransport); None = real network.
TRANSPORT_FACTORY: Callable[[], httpx.BaseTransport] | None = None


class HTTPAdapter:
    def __init__(self, config: dict[str, Any]):
        self.config = config
        base = config.get("base_url", "")
        if not base.startswith(("https://", "http://127.0.0.1", "http://localhost")):
            raise RuntimeError("HTTP connectors must use an https base_url.")
        self.base = base.rstrip("/")
        self.timeout = float(config.get("timeout_s", 60))

    def run(self, tool: ToolSpec, params: dict[str, Any]) -> dict[str, Any]:
        require_permit(tool)
        require_outbound(f"HTTP tool {tool.name}")
        if tool.http is None:
            raise RuntimeError(f"Tool {tool.name} has no http call definition.")
        p = strip_internal(params)
        used = set(re.findall(r"{(\w+)}", tool.http.path))
        missing = used - set(p)
        if missing:
            raise RuntimeError(f"Missing path parameters: {sorted(missing)}")
        path = re.sub(r"{(\w+)}", lambda m: str(p[m.group(1)]), tool.http.path)
        query = {k: p[k] for k in tool.http.query if k in p}
        rest = {k: v for k, v in p.items() if k not in used and k not in tool.http.query}
        body = rest if tool.http.body == "rest" and tool.http.method != "GET" else None
        headers = {"Accept": "application/json", **env_values(self.config.get("headers_from_env", {}))}
        kw: dict[str, Any] = {"timeout": self.timeout, "headers": headers}
        if TRANSPORT_FACTORY is not None:
            kw["transport"] = TRANSPORT_FACTORY()
        with httpx.Client(**kw) as c:
            r = c.request(tool.http.method, self.base + path, params=query or None, json=body)
        try:
            data = r.json()
        except ValueError:
            data = None
        if r.status_code >= 400:
            raise RuntimeError(f"HTTP {r.status_code} from {tool.http.method} {path}: {r.text[:300]}")
        return {"status": r.status_code, "data": data, "text": None if data is not None else r.text[:MAX_TEXT]}
