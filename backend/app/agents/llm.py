"""LLM client abstraction + Claude implementation (Anthropic SDK) + token pricing.

The platform talks to models only through `LLMClient`. `ClaudeClient` uses the
official SDK with structured outputs (`beta.messages.parse`) and the server-side
refusal fallback. Tests inject a fake client; nothing here reads or stores keys
(the SDK resolves credentials from the environment / an egress proxy).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel

DEFAULT_MODEL = "claude-opus-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"

# USD per million tokens (input, output). Cache reads bill at 0.1x input, cache writes at 1.25x.
PRICES: dict[str, tuple[float, float]] = {
    "claude-fable-5-2": (8.0, 40.0), "claude-opus-5-5": (4.0, 20.0), "claude-opus-5": (5.0, 25.0),
    "claude-opus-4-8": (5.0, 25.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-sonnet-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
}
T = TypeVar("T", bound=BaseModel)


@dataclass
class Usage:
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    @property
    def cost_usd(self) -> float:
        pin, pout = PRICES.get(self.model, PRICES[DEFAULT_MODEL])
        return round((self.input_tokens * pin + self.output_tokens * pout + self.cache_read_tokens * pin * 0.1
                      + self.cache_write_tokens * pin * 1.25) / 1_000_000, 6)


class LLMRefusal(RuntimeError):
    pass


def estimate_cost(model: str, input_chars: int, max_output_tokens: int) -> float:
    """Upper-bound pre-call estimate (~4 chars per token; full output budget)."""
    pin, pout = PRICES.get(model, PRICES[DEFAULT_MODEL])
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
        self.client = anthropic.Anthropic()

    def json(self, system: str, user: str, schema: type[T], effort: str = "high",
             max_tokens: int = 16000) -> tuple[T, Usage]:
        resp = self.client.beta.messages.parse(
            model=self.model, max_tokens=max_tokens, system=system,
            messages=[{"role": "user", "content": user}], output_format=schema,
            output_config={"effort": effort}, betas=[FALLBACK_BETA], fallbacks="default")
        if resp.stop_reason == "refusal":
            raise LLMRefusal(getattr(resp.stop_details, "explanation", "") or "The model declined this request.")
        if resp.parsed_output is None:
            raise RuntimeError(f"No structured output (stop_reason={resp.stop_reason}).")
        return resp.parsed_output, _usage(resp)

    def text(self, system: str, user: str, effort: str = "medium", max_tokens: int = 4000) -> tuple[str, Usage]:
        resp = self.client.beta.messages.create(
            model=self.model, max_tokens=max_tokens, system=system,
            messages=[{"role": "user", "content": user}], output_config={"effort": effort},
            betas=[FALLBACK_BETA], fallbacks="default")
        if resp.stop_reason == "refusal":
            raise LLMRefusal(getattr(resp.stop_details, "explanation", "") or "The model declined this request.")
        return "".join(b.text for b in resp.content if b.type == "text"), _usage(resp)
