"""Co-planning DSL, Progress Ledger and task-centric MemoryBank.

PlanStep := (agent_name, title, details)
Extended grammar (text form the director edits in the UI):

    plan      := step+
    step      := "-" agent ":" title ["|" details] [guard]
               | "parallel:" NEWLINE (INDENT step)+
               | "if" condition ":" NEWLINE (INDENT step)+ ["else:" NEWLINE (INDENT step)+]
    guard     := "[approve]"            # forces a human gate after this step
"""
from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Iterable, Protocol


@dataclass
class PlanStep:
    agent_name: str
    title: str
    details: str = ""
    approve_after: bool = False
    id: str = field(default_factory=lambda: "s_" + uuid.uuid4().hex[:6])


@dataclass
class Parallel:
    branches: list["Node"]


@dataclass
class Branch:
    condition: str              # evaluated by the Orchestrator against the ledger, or asked of the human
    then: list["Node"]
    otherwise: list["Node"] = field(default_factory=list)


Node = PlanStep | Parallel | Branch


@dataclass
class Plan:
    goal: str
    steps: list[Node]
    id: str = field(default_factory=lambda: "p_" + uuid.uuid4().hex[:8])
    version: int = 1
    approved: bool = False

    # director edits ------------------------------------------------------- #
    def add(self, step: Node, index: int | None = None) -> None:
        self.steps.insert(len(self.steps) if index is None else index, step)
        self._bump()

    def delete(self, index: int) -> None:
        self.steps.pop(index)
        self._bump()

    def reorder(self, src: int, dst: int) -> None:
        self.steps.insert(dst, self.steps.pop(src))
        self._bump()

    def edit(self, index: int, **kw: Any) -> None:
        s = self.steps[index]
        if not isinstance(s, PlanStep):
            raise TypeError("edit targets PlanStep only")
        for k, v in kw.items():
            setattr(s, k, v)
        self._bump()

    def regenerate(self, index: int, planner: Callable[[str, "Plan"], PlanStep]) -> None:
        self.steps[index] = planner(f"Regenerate step {index}", self)
        self._bump()

    def _bump(self) -> None:
        self.version += 1
        self.approved = False                 # any edit invalidates approval

    def flat(self) -> list[PlanStep]:
        out: list[PlanStep] = []

        def walk(ns: Iterable[Node]) -> None:
            for n in ns:
                if isinstance(n, PlanStep):
                    out.append(n)
                elif isinstance(n, Parallel):
                    walk(n.branches)
                else:
                    walk(n.then)
                    walk(n.otherwise)
        walk(self.steps)
        return out

    def to_text(self) -> str:
        lines: list[str] = []

        def emit(ns: list[Node], ind: str) -> None:
            for n in ns:
                if isinstance(n, PlanStep):
                    g = " [approve]" if n.approve_after else ""
                    d = f" | {n.details}" if n.details else ""
                    lines.append(f"{ind}- {n.agent_name}: {n.title}{d}{g}")
                elif isinstance(n, Parallel):
                    lines.append(f"{ind}parallel:")
                    emit(n.branches, ind + "  ")
                else:
                    lines.append(f"{ind}if {n.condition}:")
                    emit(n.then, ind + "  ")
                    if n.otherwise:
                        lines.append(f"{ind}else:")
                        emit(n.otherwise, ind + "  ")
        emit(self.steps, "")
        return "\n".join(lines)

    @staticmethod
    def parse(goal: str, text: str) -> "Plan":
        rows = [(len(l) - len(l.lstrip()), l.strip()) for l in text.splitlines() if l.strip()]
        pos = 0

        def block(indent: int) -> list[Node]:
            nonlocal pos
            out: list[Node] = []
            while pos < len(rows) and rows[pos][0] == indent:
                _, s = rows[pos]
                pos += 1
                if s == "parallel:":
                    out.append(Parallel(block(rows[pos][0])))
                elif s.startswith("if ") and s.endswith(":"):
                    br = Branch(s[3:-1].strip(), block(rows[pos][0]))
                    if pos < len(rows) and rows[pos] == (indent, "else:"):
                        pos += 1
                        br.otherwise = block(rows[pos][0])
                    out.append(br)
                elif s.startswith("- "):
                    approve = s.endswith("[approve]")
                    s = s[2:].removesuffix("[approve]").strip()
                    agent, _, rest = s.partition(":")
                    title, _, details = rest.partition("|")
                    out.append(PlanStep(agent.strip(), title.strip(), details.strip(), approve))
                else:
                    raise ValueError(f"unparseable plan line: {s!r}")
            return out
        return Plan(goal, block(rows[0][0] if rows else 0))


@dataclass
class LedgerEntry:
    """One Orchestrator self-assessment, written after every agent turn."""
    step_id: str
    step_complete: bool
    replan: bool
    instruction: str             # next instruction to the selected agent
    progress_summary: str
    next_agent: str
    ts: float = field(default_factory=time.time)


class ProgressLedger:
    def __init__(self, plan: Plan, stall_limit: int = 3) -> None:
        self.plan, self.entries, self.stall_limit = plan, [], stall_limit
        self.cursor = 0
        self.paused_by_human = False

    def record(self, e: LedgerEntry) -> str:
        """Returns the control signal: continue | advance | replan | await_human | done."""
        self.entries.append(e)
        if self.paused_by_human:
            return "await_human"
        if e.replan or self._stalled():
            return "replan"
        if e.step_complete:
            step = self.plan.flat()[self.cursor]
            self.cursor += 1
            if self.cursor >= len(self.plan.flat()):
                return "done"
            return "await_human" if step.approve_after else "advance"
        return "continue"

    def _stalled(self) -> bool:
        tail = self.entries[-self.stall_limit:]
        return len(tail) == self.stall_limit and not any(x.step_complete for x in tail) \
            and len({x.progress_summary for x in tail}) == 1

    # co-tasking: director takes and returns control
    def take_control(self) -> None:
        self.paused_by_human = True

    def hand_back(self, what_i_did: str) -> None:
        self.paused_by_human = False
        self.entries.append(LedgerEntry(self.plan.flat()[self.cursor].id, False, False,
                                        f"Director did: {what_i_did}. Re-observe state before acting.",
                                        what_i_did, "orchestrator"))


class VectorStore(Protocol):
    def add(self, id: str, text: str, metadata: dict[str, Any]) -> None: ...
    def query(self, text: str, k: int) -> list[tuple[str, float, dict[str, Any]]]: ...


class MemoryBank:
    """Stores *plans*, not answers. "Learn Plan" saves an approved, successful
    plan as a template keyed by its goal; recall returns templates for the
    planner to adapt. Back with ChromaDB in production (`ChromaStore`)."""

    def __init__(self, store: VectorStore, min_score: float = 0.35) -> None:
        self.store, self.min_score = store, min_score

    def learn_plan(self, plan: Plan, outcome: dict[str, Any]) -> str:
        if not plan.approved:
            raise ValueError("only director-approved plans can be learned")
        tid = f"tmpl_{plan.id}_v{plan.version}"
        self.store.add(tid, plan.goal, {"plan_text": plan.to_text(), "outcome": json.dumps(outcome)})
        return tid

    def recall(self, goal: str, k: int = 3) -> list[tuple[str, float, str]]:
        return [(i, s, m["plan_text"]) for i, s, m in self.store.query(goal, k) if s >= self.min_score]


class InMemoryVectorStore:
    def __init__(self) -> None:
        from .agents.base import bow_embed, cosine
        self._e, self._c = bow_embed, cosine
        self.rows: list[tuple[str, Any, dict[str, Any]]] = []

    def add(self, id: str, text: str, metadata: dict[str, Any]) -> None:
        self.rows.append((id, self._e(text), metadata))

    def query(self, text: str, k: int) -> list[tuple[str, float, dict[str, Any]]]:
        q = self._e(text)
        return sorted(((i, self._c(q, v), m) for i, v, m in self.rows), key=lambda x: -x[1])[:k]
