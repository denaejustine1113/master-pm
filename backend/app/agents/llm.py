"""LLM client abstraction + Claude implementations (Anthropic SDK, or OpenRouter) + cost estimates.

The platform talks to models only through `LLMClient`. `ClaudeClient` uses the
official SDK with structured outputs (`beta.messages.parse`) and the server-side
refusal fallback. Tests inject a fake client; nothing here reads or stores keys
(the SDK resolves credentials from the environment / an egress proxy).

`OpenRouterClient` (PM_LLM_PROVIDER=openrouter) calls the same Claude models through OpenRouter's
Chat Completions API with JSON-schema structured output. OpenRouter reports the exact amount charged
(`usage.cost`), which is what gets metered against the LLM budget.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel

from ..outbound import require_outbound
from . import catalog
from .catalog import DEFAULT_MODEL

FALLBACK_BETA = "server-side-fallback-2026-07-01"

T = TypeVar("T", bound=BaseModel)


@dataclass
class Usage:
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    charged_usd: float | None = None      # exact amount the provider reports it charged, when it does

    @property
    def cost_usd(self) -> float:
        if self.charged_usd is not None:
            return round(self.charged_usd, 10)          # the provider's own figure, unrounded (it bills sub-cent)
        # Cache reads bill at 0.1x input or less, cache writes at 1.25x.
        pin, pout = catalog.price(self.model, self.input_tokens + self.cache_read_tokens + self.cache_write_tokens)
        return round((self.input_tokens * pin + self.output_tokens * pout + self.cache_read_tokens * pin * 0.1
                      + self.cache_write_tokens * pin * 1.25) / 1_000_000, 6)


class LLMError(RuntimeError):
    """The provider answered, but the reply can't be used. `usage` is what that reply cost, so callers still meter it."""

    def __init__(self, message: str, usage: Usage | None = None):
        super().__init__(message)
        self.usage = usage


class LLMRefusal(LLMError):
    pass


class LLMUnavailable(RuntimeError):
    """No call can work until the director fixes the account: no key, a rejected key or no credit. Nothing was charged."""


NOT_CONNECTED = "Co-PM isn't connected to Claude: this computer has no API key for it. Nothing was sent or charged."
KEY_REJECTED = "{} didn't accept the API key. Nothing was charged. Add a working key, then continue."


def estimate_cost(model: str, input_chars: int, max_output_tokens: int) -> float:
    """Upper-bound pre-call estimate (~4 chars per token; full output budget)."""
    # Dense text can run at 3 characters per token, so switch to a model's long-prompt price early rather than late.
    pin, pout = catalog.price(model, input_chars / 3)
    return round(((input_chars / 4) * pin + max_output_tokens * pout) / 1_000_000, 6)


class LLMClient(Protocol):
    model: str

    def json(self, system: str, user: str, schema: type[T], effort: str = "high",
             max_tokens: int = 16000) -> tuple[T, Usage]: ...

    def text(self, system: str, user: str, effort: str = "medium", max_tokens: int = 4000) -> tuple[str, Usage]: ...


def _usage(resp: Any) -> Usage:
    u = resp.usage
    return Usage(model=getattr(resp, "model", DEFAULT_MODEL) or DEFAULT_MODEL,
                 input_tokens=getattr(u, "input_tokens", 0) or 0, output_tokens=getattr(u, "output_tokens", 0) or 0,
                 cache_read_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
                 cache_write_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0)


class ClaudeClient:
    def __init__(self, model: str = DEFAULT_MODEL):
        import anthropic
        self.model = model
        if not catalog.connected():
            raise LLMUnavailable(NOT_CONNECTED)
        self.client, self._rejected = anthropic.Anthropic(), anthropic.AuthenticationError

    def _send(self, call: Any, **kw: Any) -> Any:
        try:
            return call(**kw)
        except self._rejected as exc:
            raise LLMUnavailable(KEY_REJECTED.format("Anthropic")) from exc

    def json(self, system: str, user: str, schema: type[T], effort: str = "high",
             max_tokens: int = 16000) -> tuple[T, Usage]:
        require_outbound(f"LLM call ({self.model})")
        resp = self._send(self.client.beta.messages.parse,
            model=self.model, max_tokens=max_tokens, system=system,
            messages=[{"role": "user", "content": user}], output_format=schema,
            output_config={"effort": effort}, betas=[FALLBACK_BETA], fallbacks="default")
        if resp.stop_reason == "refusal":
            raise LLMRefusal(getattr(resp.stop_details, "explanation", "") or "The model declined this request.",
                             _usage(resp))
        if resp.parsed_output is None:
            raise LLMError(f"No structured output (stop_reason={resp.stop_reason}).", _usage(resp))
        return resp.parsed_output, _usage(resp)

    def text(self, system: str, user: str, effort: str = "medium", max_tokens: int = 4000) -> tuple[str, Usage]:
        require_outbound(f"LLM call ({self.model})")
        resp = self._send(self.client.beta.messages.create,
            model=self.model, max_tokens=max_tokens, system=system,
            messages=[{"role": "user", "content": user}], output_config={"effort": effort},
            betas=[FALLBACK_BETA], fallbacks="default")
        if resp.stop_reason == "refusal":
            raise LLMRefusal(getattr(resp.stop_details, "explanation", "") or "The model declined this request.",
                             _usage(resp))
        return "".join(b.text for b in resp.content if b.type == "text"), _usage(resp)


# ---------------------------------------------------------------------------------------------- OpenRouter
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"


def openrouter_model(model: str) -> str:
    """claude-haiku-5-5 -> anthropic/claude-haiku-5.5 (OpenRouter writes the version with a dot)."""
    return "anthropic/" + re.sub(r"-(\d+)-(\d+)$", r"-\1.\2", model)


def strict_schema(node: Any) -> Any:
    """Structured-output schemas must close every object and list every property as required."""
    if isinstance(node, dict):
        out = {}
        for k, v in node.items():
            if k in ("default", "title"):          # schema annotations, not field names
                continue
            if k in ("properties", "$defs"):        # maps of name -> schema: keep every name
                out[k] = {name: strict_schema(sub) for name, sub in v.items()}
            else:
                out[k] = strict_schema(v)
        if out.get("type") == "object" and "properties" in out:
            out["additionalProperties"] = False
            out["required"] = list(out["properties"])
        return out
    if isinstance(node, list):
        return [strict_schema(x) for x in node]
    return node


class OpenRouterClient:
    def __init__(self, model: str = DEFAULT_MODEL, transport: Any = None, timeout: float = 120.0):
        import httpx
        self.model, self.timeout = model, timeout
        key = os.environ.get("OPENROUTER_API_KEY", "")
        if not key:
            raise LLMUnavailable(NOT_CONNECTED)          # a placeholder is enough when an egress proxy injects the key
        self.http = httpx.Client(timeout=timeout, transport=transport,
                                 headers={"Authorization": f"Bearer {key}", "X-Title": "Co-PM"})

    def _call(self, system: str, user: str, max_tokens: int, response_format: dict | None) -> tuple[str, Usage]:
        require_outbound(f"LLM call ({self.model} via OpenRouter)")
        body: dict[str, Any] = {"model": openrouter_model(self.model), "max_tokens": max_tokens,
                                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if response_format:
            body["response_format"] = response_format
        # The reply arrives only once it is complete, so a long one needs longer than the default to come back.
        r = self.http.post(OPENROUTER_URL, json=body, timeout=max(self.timeout, max_tokens / 40))
        if r.status_code == 401:
            raise LLMUnavailable(KEY_REJECTED.format("OpenRouter"))
        if r.status_code == 402:
            raise LLMUnavailable("Your OpenRouter account doesn't have enough credit for this. Nothing was charged. "
                                 "Add credit at openrouter.ai, then continue.")
        if r.status_code >= 400:
            try:
                msg = r.json().get("error", {}).get("message", r.text)
            except ValueError:
                msg = r.text
            raise RuntimeError(f"OpenRouter {r.status_code}: {str(msg)[:300]}")
        data = r.json()
        choice = (data.get("choices") or [{}])[0]
        u = data.get("usage") or {}
        cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens", 0) or 0
        usage = Usage(model=self.model, input_tokens=u.get("prompt_tokens", 0) or 0,
                      output_tokens=u.get("completion_tokens", 0) or 0, cache_read_tokens=0,
                      charged_usd=float(u["cost"]) if isinstance(u.get("cost"), (int, float)) else None)
        usage.cache_read_tokens = cached  # informational; cost comes from charged_usd when reported
        if choice.get("finish_reason") in ("content_filter",) or choice.get("message", {}).get("refusal"):
            raise LLMRefusal(choice.get("message", {}).get("refusal") or "The model declined this request.", usage)
        if choice.get("finish_reason") == "length" and response_format:
            raise LLMError(f"The model's reply was cut off at max_tokens={max_tokens} before the JSON was complete.",
                           usage)
        return choice.get("message", {}).get("content") or "", usage

    def json(self, system: str, user: str, schema: type[T], effort: str = "high",
             max_tokens: int = 16000) -> tuple[T, Usage]:
        fmt = {"type": "json_schema", "json_schema": {"name": schema.__name__, "strict": True,
                                                      "schema": strict_schema(schema.model_json_schema())}}
        content, usage = self._call(system, user, max_tokens, fmt)
        try:
            return schema.model_validate(json.loads(content)), usage
        except (ValueError, TypeError) as exc:
            raise LLMError(f"No valid structured output: {str(exc)[:200]}", usage) from exc

    def text(self, system: str, user: str, effort: str = "medium", max_tokens: int = 4000) -> tuple[str, Usage]:
        return self._call(system, user, max_tokens, None)


def make_client(model: str) -> LLMClient:
    if catalog.provider() == "openrouter":
        return OpenRouterClient(model)
    return ClaudeClient(model)
