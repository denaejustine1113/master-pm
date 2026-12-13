"""The seven composable base agent classes.

Design rule: composition over deep inheritance. Each class adds exactly one
capability on top of an LLM call. Production agents are assembled from these
(e.g. the Scene agent = RAGKnowledgePromptAgent wrapped by an EvaluationAgent).
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

from ..llm import LLMClient, Tier


class Agent(Protocol):
    name: str
    def respond(self, prompt: str) -> str: ...


# 1 ------------------------------------------------------------------------- #
class DirectPromptAgent:
    """Bare model call, no persona. Use for utility transforms only."""

    def __init__(self, llm: LLMClient, name: str = "direct", tier: Tier = Tier.FAST) -> None:
        self.llm, self.name, self.tier = llm, name, tier

    def _call(self, system: str, prompt: str, **kw: Any) -> str:
        return self.llm.complete(system, [{"role": "user", "content": prompt}], tier=self.tier, **kw).text

    def respond(self, prompt: str) -> str:
        return self._call("", prompt)


# 2 ------------------------------------------------------------------------- #
class AugmentedPromptAgent(DirectPromptAgent):
    """Adds a persona / role contract as the system prompt."""

    def __init__(self, llm: LLMClient, persona: str, name: str = "augmented", tier: Tier = Tier.FAST) -> None:
        super().__init__(llm, name, tier)
        self.persona = persona

    def system(self) -> str:
        return (f"{self.persona}\n"
                "Automation-first: prefer producing the artifact over asking questions. "
                "Never claim a task is complete; completion is decided by your evaluator.")

    def respond(self, prompt: str) -> str:
        return self._call(self.system(), prompt)


# 3 ------------------------------------------------------------------------- #
class KnowledgeAugmentedPromptAgent(AugmentedPromptAgent):
    """Answers ONLY from supplied knowledge (e.g. the Persona Brief or the
    locked Visual Bible). Used where hallucinated facts are a defect."""

    def __init__(self, llm: LLMClient, persona: str, knowledge: str, name: str = "knowledge",
                 tier: Tier = Tier.FAST) -> None:
        super().__init__(llm, persona, name, tier)
        self.knowledge = knowledge

    def system(self) -> str:
        return (super().system() + "\nUse ONLY the knowledge below. If it does not contain the "
                "answer, reply exactly `INSUFFICIENT_KNOWLEDGE`.\n<knowledge>\n"
                f"{self.knowledge}\n</knowledge>")


# 4 ------------------------------------------------------------------------- #
def bow_embed(text: str) -> Counter:
    return Counter(re.findall(r"[a-z0-9]+", text.lower()))


def cosine(a: Counter, b: Counter) -> float:
    dot = sum(a[k] * b.get(k, 0) for k in a)
    na, nb = math.sqrt(sum(v * v for v in a.values())), math.sqrt(sum(v * v for v in b.values()))
    return dot / (na * nb) if na and nb else 0.0


@dataclass
class Chunk:
    text: str
    source: str
    score: float = 0.0


class RAGKnowledgePromptAgent(AugmentedPromptAgent):
    """Retrieval with relevance filtering (defends against Irrelevant
    Retrieval). `embed`/`similarity` are pluggable; defaults are bag-of-words so
    tests run offline. Production: a real embedding model + vector store."""

    def __init__(self, llm: LLMClient, persona: str, corpus: list[Chunk], name: str = "rag",
                 tier: Tier = Tier.FAST, k: int = 4, min_score: float = 0.15,
                 embed: Callable[[str], Any] = bow_embed,
                 similarity: Callable[[Any, Any], float] = cosine) -> None:
        super().__init__(llm, persona, name, tier)
        self.k, self.min_score, self.embed, self.sim = k, min_score, embed, similarity
        self.index = [(c, embed(c.text)) for c in corpus]

    def retrieve(self, query: str) -> list[Chunk]:
        q = self.embed(query)
        scored = [Chunk(c.text, c.source, self.sim(q, v)) for c, v in self.index]
        scored = [c for c in scored if c.score >= self.min_score]
        seen, out = set(), []
        for c in sorted(scored, key=lambda c: -c.score):   # dedupe (Duplicated Information)
            key = c.text.strip()[:200]
            if key not in seen:
                seen.add(key)
                out.append(c)
        return out[: self.k]

    def respond(self, prompt: str) -> str:
        chunks = self.retrieve(prompt)
        ctx = "\n".join(f"[{c.source} | {c.score:.2f}] {c.text}" for c in chunks) or "(no relevant context)"
        return self._call(self.system() + f"\n<retrieved>\n{ctx}\n</retrieved>", prompt)


# 5 ------------------------------------------------------------------------- #
@dataclass
class RubricItem:
    """One acceptance criterion. `check` is a deterministic predicate when one
    exists (schema, duration, CIDS threshold); otherwise the LLM judge scores
    it. `hard=True` items are pass/fail gates: any failure zeroes the score."""

    name: str
    description: str
    weight: float = 1.0
    hard: bool = False
    check: Callable[[str], tuple[bool, str]] | None = None


@dataclass
class Verdict:
    passed: bool
    score: float
    items: dict[str, tuple[bool, str]]
    feedback: str

    def failing(self) -> list[str]:
        return [k for k, (ok, _) in self.items.items() if not ok]


class EvaluationAgent(AugmentedPromptAgent):
    """Generator-Verifier. Scores EVERY rubric item (no early victory: a pass
    requires all hard items AND weighted score >= threshold AND the judge must
    return a verdict for every item, otherwise it counts as failed)."""

    def __init__(self, llm: LLMClient, persona: str, rubric: list[RubricItem], name: str = "evaluator",
                 tier: Tier = Tier.FRONTIER, threshold: float = 0.8) -> None:
        super().__init__(llm, persona, name, tier)
        self.rubric, self.threshold = rubric, threshold

    def judge(self, artifact: str, task: str) -> Verdict:
        results: dict[str, tuple[bool, str]] = {}
        llm_items = []
        for it in self.rubric:
            if it.check:
                results[it.name] = it.check(artifact)
            else:
                llm_items.append(it)
        if llm_items:
            spec = "\n".join(f"- {i.name}: {i.description}" for i in llm_items)
            raw = self._call(
                self.system() + "\nYou are a strict verifier. Return JSON "
                '{"<criterion>": {"pass": bool, "reason": str}} for EVERY criterion.',
                f"TASK:\n{task}\n\nCRITERIA:\n{spec}\n\nARTIFACT:\n{artifact}")
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                parsed = {}
            for it in llm_items:
                r = parsed.get(it.name)
                results[it.name] = (bool(r.get("pass")), str(r.get("reason", ""))) if isinstance(r, dict) \
                    else (False, "judge returned no verdict for this criterion")
        total = sum(i.weight for i in self.rubric) or 1.0
        hard_fail = any(not results[i.name][0] for i in self.rubric if i.hard)
        score = 0.0 if hard_fail else sum(i.weight for i in self.rubric if results[i.name][0]) / total
        fb = "\n".join(f"- {k}: {why}" for k, (ok, why) in results.items() if not ok)
        return Verdict(not hard_fail and score >= self.threshold, score, results, fb)

    def evaluate(self, worker: Agent, task: str, max_interactions: int = 3) -> tuple[str, Verdict, int]:
        """Worker->judge->feedback->refine loop, hard-capped."""
        prompt, artifact, verdict = task, "", Verdict(False, 0.0, {}, "")
        for attempt in range(1, max_interactions + 1):
            artifact = worker.respond(prompt)
            verdict = self.judge(artifact, task)
            if verdict.passed:
                return artifact, verdict, attempt
            prompt = (f"{task}\n\nYour previous attempt failed these criteria:\n{verdict.feedback}\n"
                      f"Previous attempt:\n{artifact}\nFix ONLY what failed.")
        return artifact, verdict, max_interactions


# 6 ------------------------------------------------------------------------- #
@dataclass
class Route:
    name: str
    description: str
    handler: Callable[[str], str]
    _vec: Any = field(default=None, repr=False)


class RoutingAgent:
    """Semantic router. Returns NO_ROUTE below `min_score` instead of guessing,
    so unknown intents go to the Manager (or human), not a random worker."""

    def __init__(self, routes: list[Route], name: str = "router", min_score: float = 0.1,
                 embed: Callable[[str], Any] = bow_embed, similarity: Callable[[Any, Any], float] = cosine) -> None:
        self.name, self.min_score, self.embed, self.sim = name, min_score, embed, similarity
        self.routes = routes
        for r in routes:
            r._vec = embed(r.description)

    def pick(self, prompt: str) -> tuple[Route | None, float]:
        q = self.embed(prompt)
        best = max(((r, self.sim(q, r._vec)) for r in self.routes), key=lambda x: x[1], default=(None, 0.0))
        return best if best[1] >= self.min_score else (None, best[1])

    def respond(self, prompt: str) -> str:
        r, _ = self.pick(prompt)
        return r.handler(prompt) if r else "NO_ROUTE"


# 7 ------------------------------------------------------------------------- #
class ActionPlanningAgent(KnowledgeAugmentedPromptAgent):
    """Turns a goal into ordered steps grounded in a knowledge base of
    procedures (here: plan templates from the MemoryBank)."""

    def __init__(self, llm: LLMClient, knowledge: str, name: str = "planner", tier: Tier = Tier.FRONTIER) -> None:
        super().__init__(llm, "You decompose goals into executable steps.", knowledge, name, tier)

    def extract_steps(self, goal: str) -> list[str]:
        raw = self._call(self.system() + "\nReturn one step per line, no numbering, no commentary.", goal)
        return [s.strip(" -*\t") for s in raw.splitlines() if s.strip(" -*\t")]
