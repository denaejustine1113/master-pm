"""Model abstraction + tier routing.

Tiers implement the Agyn asymmetry: reasoning-heavy roles (Manager, Researcher,
Validator) get FRONTIER; high-iteration roles (Engineer, Executor, Reviewer
first-pass) get FAST. Concrete model ids live in config, never in code, because
vendor endpoints churn (the project docs already list deprecated video APIs).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Protocol


class Tier(str, Enum):
    FRONTIER = "frontier"   # planning, judging, validation
    FAST = "fast"           # execution, drafting, retries
    LOCAL = "local"         # cheap classifiers, routing, redaction


@dataclass
class LLMResponse:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    tool_calls: list[dict[str, Any]] = field(default_factory=list)

    def json(self) -> Any:
        return json.loads(self.text)


class LLMClient(Protocol):
    def complete(self, system: str, messages: list[dict[str, str]], *, tier: Tier,
                 max_tokens: int = 2048, response_format: str | None = None) -> LLMResponse: ...


def rough_tokens(text: str) -> int:
    """~4 chars/token heuristic. Replace with the provider's token counter."""
    return max(1, len(text) // 4)


class ScriptedLLM:
    """Deterministic stub for tests and dry-runs. `script` maps a
    (tier, substring-in-last-message) matcher to a response or a callable."""

    def __init__(self, default: str = "ok") -> None:
        self.rules: list[tuple[Tier | None, str, str | Callable[[str], str]]] = []
        self.default = default
        self.calls: list[tuple[Tier, str, str]] = []

    def on(self, contains: str, reply: str | Callable[[str], str], tier: Tier | None = None) -> "ScriptedLLM":
        self.rules.append((tier, contains, reply))
        return self

    def complete(self, system, messages, *, tier, max_tokens=2048, response_format=None):
        last = messages[-1]["content"] if messages else ""
        self.calls.append((tier, system[:80], last[:200]))
        for t, needle, reply in self.rules:
            if (t is None or t == tier) and needle in (system + "\n" + last):
                text = reply(last) if callable(reply) else reply
                return LLMResponse(text, rough_tokens(system + last), rough_tokens(text))
        return LLMResponse(self.default, rough_tokens(system + last), 1)
