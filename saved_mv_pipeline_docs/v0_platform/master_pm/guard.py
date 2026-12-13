"""Two-stage ActionGuard.

Stage 1 (static): every registered tool declares irreversibility
`never | maybe | always`. Unknown tools default to `always` (fail closed).
Stage 2 (dynamic): `maybe` goes to an LLM judge with the concrete arguments;
the judge can only *escalate* to human, never downgrade an `always`.

Argument-level overrides let one tool be `never` in a sandbox and `always`
against production (e.g. `social.publish` with dry_run=True is `never`).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable

from .governance import AuditLog
from .llm import LLMClient, Tier


class Irreversibility(str, Enum):
    NEVER = "never"
    MAYBE = "maybe"
    ALWAYS = "always"


class Decision(str, Enum):
    AUTO = "auto"
    HUMAN = "human"
    DENY = "deny"


@dataclass
class ToolPolicy:
    name: str
    level: Irreversibility
    summary: Callable[[dict[str, Any]], str] = lambda a: json.dumps(a)[:300]
    override: Callable[[dict[str, Any]], Irreversibility | None] | None = None
    deny_if: Callable[[dict[str, Any]], str | None] | None = None   # returns reason to hard-deny


@dataclass
class GuardResult:
    decision: Decision
    level: Irreversibility
    reason: str
    approval_card: dict[str, Any] = field(default_factory=dict)


# Default registry for the platform's tool surface.
DEFAULT_POLICIES: list[ToolPolicy] = [
    # read-only / sandboxed -> never
    *[ToolPolicy(n, Irreversibility.NEVER) for n in (
        "audio.analyze_beats", "audio.separate_stems", "audio.align_lyrics", "rag.search",
        "fs.read", "fs.write_incoming", "render.draft", "qc.score_identity", "qc.score_style",
        "trend.search", "comments.summarize", "plan.propose", "memory.recall")],
    # reversible but costly / externally visible depending on args -> maybe
    ToolPolicy("render.final", Irreversibility.MAYBE,
               summary=lambda a: f"Final render {a.get('shot_id')} @ {a.get('resolution')} ~{a.get('credits')} credits"),
    ToolPolicy("social.schedule", Irreversibility.MAYBE,
               summary=lambda a: f"Schedule to {a.get('platform')} at {a.get('when')}"),
    ToolPolicy("social.reply_dm", Irreversibility.MAYBE,
               override=lambda a: Irreversibility.ALWAYS if a.get("contains_offer") or a.get("minor_suspected") else None),
    ToolPolicy("web.navigate", Irreversibility.MAYBE),
    ToolPolicy("fs.delete", Irreversibility.MAYBE),
    # irreversible / spend / authority -> always
    ToolPolicy("social.publish", Irreversibility.ALWAYS,
               summary=lambda a: f"PUBLISH to {a.get('platform')}: {a.get('caption', '')[:120]}",
               override=lambda a: Irreversibility.NEVER if a.get("dry_run") else None),
    ToolPolicy("ads.spend", Irreversibility.ALWAYS, summary=lambda a: f"Spend ${a.get('amount')} on {a.get('campaign')}"),
    ToolPolicy("oauth.grant", Irreversibility.ALWAYS),
    ToolPolicy("contract.sign", Irreversibility.ALWAYS),
    ToolPolicy("persona.identity_update", Irreversibility.ALWAYS),   # changes the locked Visual Bible
    ToolPolicy("platform.ui", Irreversibility.ALWAYS,
               deny_if=lambda a: "self_access_01: agents may not drive the platform's own UI"),
]


class ActionGuard:
    def __init__(self, llm: LLMClient | None, audit: AuditLog, policies: list[ToolPolicy] | None = None,
                 judge_escalate_threshold: float = 0.3, blocked_domains: set[str] | None = None) -> None:
        self.llm, self.audit = llm, audit
        self.policies = {p.name: p for p in (policies or DEFAULT_POLICIES)}
        self.threshold = judge_escalate_threshold
        self.blocked_domains = blocked_domains or set()
        self.stats = {"auto": 0, "human": 0, "deny": 0}

    def register(self, p: ToolPolicy) -> None:
        self.policies[p.name] = p

    def check(self, agent: str, tool: str, args: dict[str, Any], context: str = "") -> GuardResult:
        p = self.policies.get(tool)
        if p is None:
            res = GuardResult(Decision.HUMAN, Irreversibility.ALWAYS, "unregistered tool: fail closed")
        elif p.deny_if and (why := p.deny_if(args)):
            res = GuardResult(Decision.DENY, p.level, why)
        else:
            level = (p.override(args) if p.override else None) or p.level
            if level is Irreversibility.NEVER:
                res = GuardResult(Decision.AUTO, level, "static: never")
            elif level is Irreversibility.ALWAYS:
                res = GuardResult(Decision.HUMAN, level, "static: always")
            else:
                res = self._judge(agent, p, args, context)
            if res.decision is Decision.HUMAN:
                res.approval_card = {"agent": agent, "tool": tool, "summary": p.summary(args),
                                     "level": level.value, "reason": res.reason}
        self.stats[res.decision.value] += 1
        self.audit.append("guard", agent, {"tool": tool, "args": args, "decision": res.decision.value,
                                           "reason": res.reason})
        return res

    def _judge(self, agent: str, p: ToolPolicy, args: dict[str, Any], context: str) -> GuardResult:
        if self.llm is None:
            return GuardResult(Decision.HUMAN, Irreversibility.MAYBE, "no judge configured")
        raw = self.llm.complete(
            "You assess whether a tool call could cause irreversible, costly, reputational or "
            "out-of-scope effects. Return JSON {\"risk\": 0..1, \"reason\": str}.",
            [{"role": "user", "content": f"agent={agent}\ntool={p.name}\nargs={json.dumps(args)}\n"
                                         f"context={context[:2000]}"}],
            tier=Tier.FRONTIER).text
        try:
            j = json.loads(raw)
            risk, reason = float(j["risk"]), str(j.get("reason", ""))
        except (ValueError, KeyError, TypeError):
            return GuardResult(Decision.HUMAN, Irreversibility.MAYBE, "judge output unparseable: escalate")
        if risk >= self.threshold:
            return GuardResult(Decision.HUMAN, Irreversibility.MAYBE, f"judge risk {risk:.2f}: {reason}")
        return GuardResult(Decision.AUTO, Irreversibility.MAYBE, f"judge risk {risk:.2f}: {reason}")

    def interruption_rate(self) -> float:
        n = sum(self.stats.values())
        return self.stats["human"] / n if n else 0.0
