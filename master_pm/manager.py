"""Human-on-the-loop Manager Agent: the 16-action API over EnvState and an
event-driven control loop (no polling: it blocks on the event log).

CoT vs Assign-All: the Manager runs a *hybrid dispatcher*.
  * FAST PATH (assign-all): READY tasks whose irreversibility is `never`, that
    need only AI capabilities, and touch no hard constraint are bulk-assigned by
    a utility-maximising heuristic in one step (no LLM call). This is ~80% of
    render/QC volume.
  * DELIBERATE PATH (CoT): anything involving a human worker, an `always`
    action, a failed-twice task, or a preference shift gets a frontier-model
    reasoning step that may decompose/refine/re-route before assigning.
This keeps constraint adherence where it matters and stops sequential human
latency from serialising the whole graph.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

from .events import Event, EventLog, T
from .governance import AuditLog
from .llm import LLMClient, Tier
from .posg import CycleError, EnvState, Message, Task, TaskGraph, TaskStatus, Worker


@dataclass
class ActionResult:
    ok: bool
    action: str
    data: Any = None
    error: str | None = None


class ManagerAPI:
    """Exactly 16 actions. Every call is audited; graph mutations are
    cycle-checked; illegal calls become `failed_action` (never exceptions
    leaking into the policy loop)."""

    ACTIONS = (
        # observability
        "get_workflow_status", "get_available_agents", "get_pending_tasks", "inspect_task",
        # graph-modifying
        "create_task", "remove_task", "decompose_task", "refine_task", "add_task_dependency",
        "remove_task_dependency",
        # delegation / termination
        "assign_task", "assign_all_pending_tasks", "send_message", "noop", "failed_action",
        "request_end_workflow",
    )

    def __init__(self, s: EnvState, log: EventLog, audit: AuditLog, correlation_id: str,
                 approval_gate: Callable[[Task, Worker], bool] | None = None) -> None:
        self.s, self.log, self.audit, self.cid = s, log, audit, correlation_id
        self.approval_gate = approval_gate     # returns True if assignment may proceed now
        self.failed_count = 0

    # dispatch -------------------------------------------------------------- #
    def call(self, action: str, **kw: Any) -> ActionResult:
        if action not in self.ACTIONS:
            return self.failed_action(reason=f"unknown action {action}")
        try:
            res: ActionResult = getattr(self, action)(**kw)
        except (KeyError, CycleError, ValueError, TypeError) as e:
            res = self.failed_action(reason=f"{action}: {e}")
        self.audit.append("manager_action", "manager", {"action": action, "args": kw, "ok": res.ok,
                                                        "error": res.error})
        self.s.t += 1
        return res

    # observability --------------------------------------------------------- #
    def get_workflow_status(self) -> ActionResult:
        counts: dict[str, int] = {}
        for t in self.s.G.tasks.values():
            counts[t.status.value] = counts.get(t.status.value, 0) + 1
        return ActionResult(True, "get_workflow_status", {"counts": counts, "complete": self.s.G.complete(),
                                                           "t": self.s.t})

    def get_available_agents(self, cap: str | None = None) -> ActionResult:
        ws = [w for w in self.s.W.values() if w.online and w.active < w.max_concurrent
              and (cap is None or cap in w.caps)]
        return ActionResult(True, "get_available_agents", [w.id for w in ws])

    def get_pending_tasks(self) -> ActionResult:
        return ActionResult(True, "get_pending_tasks", [t.id for t in self.s.G.ready()])

    def inspect_task(self, task_id: str) -> ActionResult:
        t = self.s.G.tasks[task_id]
        arts = [self.s.X[a].__dict__ for a in t.artifact_ids if a in self.s.X]
        self.audit.append("inspection", "manager", {"task_id": task_id})   # inspections are evidence too
        return ActionResult(True, "inspect_task", {"task": t.__dict__ | {"status": t.status.value},
                                                   "deps": sorted(self.s.G.deps[task_id]), "artifacts": arts})

    # graph-modifying ------------------------------------------------------- #
    def create_task(self, title: str, details: str, required_caps: list[str] | None = None,
                    depends_on: list[str] | None = None, **extra: Any) -> ActionResult:
        t = self.s.G.add(Task(title, details, set(required_caps or []), **extra))
        for d in depends_on or []:
            self.s.G.add_dependency(d, t.id)
        return ActionResult(True, "create_task", t.id)

    def remove_task(self, task_id: str) -> ActionResult:
        t = self.s.G.tasks[task_id]
        if t.status in (TaskStatus.RUNNING, TaskStatus.IN_REVIEW):
            return self.failed_action(reason=f"cannot remove {task_id} while {t.status.value}")
        self.s.G.remove(task_id)
        return ActionResult(True, "remove_task", task_id)

    def decompose_task(self, task_id: str, subtasks: list[dict[str, Any]], sequential: bool = True) -> ActionResult:
        parent = self.s.G.tasks[task_id]
        if parent.depth + 1 > TaskGraph.MAX_DEPTH:
            return self.failed_action(reason=f"decomposition depth limit {TaskGraph.MAX_DEPTH} reached")
        if len(subtasks) > TaskGraph.MAX_CHILDREN:
            return self.failed_action(reason=f"max {TaskGraph.MAX_CHILDREN} children per decomposition")
        ids, prev = [], None
        for st in subtasks:
            child = self.s.G.add(Task(st["title"], st.get("details", ""), set(st.get("required_caps", [])),
                                      parent=task_id, depth=parent.depth + 1))
            for p in self.s.G.deps[task_id]:
                self.s.G.add_dependency(p, child.id)
            if sequential and prev:
                self.s.G.add_dependency(prev, child.id)
            prev = child.id
            ids.append(child.id)
        # parent becomes a join node: depends on all children, done when they are
        for c in ids:
            self.s.G.add_dependency(c, task_id)
        parent.required_caps = {"join"}
        return ActionResult(True, "decompose_task", ids)

    def refine_task(self, task_id: str, details: str | None = None, required_caps: list[str] | None = None) -> ActionResult:
        t = self.s.G.tasks[task_id]
        if details is not None:
            t.details = details
        if required_caps is not None:
            t.required_caps = set(required_caps)
        if t.status is TaskStatus.FAILED:
            t.status = TaskStatus.PENDING
            self.s.G._refresh(task_id)
        return ActionResult(True, "refine_task", task_id)

    def add_task_dependency(self, prereq: str, dependent: str) -> ActionResult:
        self.s.G.add_dependency(prereq, dependent)
        return ActionResult(True, "add_task_dependency", (prereq, dependent))

    def remove_task_dependency(self, prereq: str, dependent: str) -> ActionResult:
        self.s.G.remove_dependency(prereq, dependent)
        return ActionResult(True, "remove_task_dependency", (prereq, dependent))

    # delegation / termination --------------------------------------------- #
    def assign_task(self, task_id: str, worker_id: str) -> ActionResult:
        t, w = self.s.G.tasks[task_id], self.s.W[worker_id]
        if t.status is not TaskStatus.READY:
            return self.failed_action(reason=f"{task_id} is {t.status.value}, not ready")
        if not w.can_take(t):
            return self.failed_action(reason=f"{worker_id} cannot take {task_id}")
        if self.approval_gate and not self.approval_gate(t, w):
            self.log.publish(Event(T.APPROVAL_REQUESTED, {"task_id": task_id, "worker_id": worker_id,
                                                         "title": t.title}, "manager", self.cid))
            return ActionResult(True, "assign_task", {"pending_approval": task_id})
        t.status, t.assignee = TaskStatus.ASSIGNED, worker_id
        t.attempts += 1
        w.active += 1
        self.log.publish(Event(T.TASK_ASSIGNED, {"task_id": task_id, "worker_id": worker_id, "title": t.title,
                                                 "details": t.details, "attempt": t.attempts}, "manager", self.cid))
        return ActionResult(True, "assign_task", (task_id, worker_id))

    def assign_all_pending_tasks(self, only_fast_path: bool = True) -> ActionResult:
        done = []
        for t in sorted(self.s.G.ready(), key=lambda t: -len(self._dependents(t.id))):   # critical path first
            if t.required_caps == {"join"}:
                continue
            if only_fast_path and not self.fast_path_eligible(t):
                continue
            w = self.best_worker(t)
            if w:
                r = self.assign_task(t.id, w.id)
                if r.ok:
                    done.append((t.id, w.id))
        return ActionResult(True, "assign_all_pending_tasks", done)

    def send_message(self, recipient: str, body: str, task_id: str | None = None) -> ActionResult:
        m = Message("manager", recipient, body, task_id=task_id)
        self.s.C.append(m)
        return ActionResult(True, "send_message", m.__dict__)

    def noop(self, reason: str = "") -> ActionResult:
        return ActionResult(True, "noop", reason)

    def failed_action(self, reason: str) -> ActionResult:
        self.failed_count += 1
        return ActionResult(False, "failed_action", error=reason)

    def request_end_workflow(self) -> ActionResult:
        pending_review = [x for x in self.s.X.values() if not x.approved]
        if not self.s.G.complete() or pending_review:
            return self.failed_action(reason="workflow not complete or artifacts unapproved")
        self.log.publish(Event(T.CUT_ASSEMBLED, {"artifacts": list(self.s.X)}, "manager", self.cid))
        return ActionResult(True, "request_end_workflow", True)

    # helpers --------------------------------------------------------------- #
    def _dependents(self, tid: str) -> list[str]:
        return [k for k, pre in self.s.G.deps.items() if tid in pre]

    def fast_path_eligible(self, t: Task) -> bool:
        if t.irreversibility != "never" or t.attempts >= 2:
            return False
        cands = [w for w in self.s.W.values() if t.required_caps <= w.caps]
        return bool(cands) and all(w.kind == "ai" for w in cands)

    def best_worker(self, t: Task) -> Worker | None:
        cands = [w for w in self.s.W.values() if w.can_take(t)]
        if not cands:
            return None
        return max(cands, key=lambda w: self.s.U.utility(w.cost_per_task, w.latency_min, w.trust, 1.0))

    # event ingestion (environment transition P) --------------------------- #
    def on_task_result(self, ev: Event) -> None:
        tid, ok = ev.payload["task_id"], ev.type == T.TASK_COMPLETED
        t = self.s.G.tasks.get(tid)
        if not t:
            return
        w = self.s.W.get(t.assignee or "")
        if w:
            w.active = max(0, w.active - 1)
            w.trust = 0.9 * w.trust + 0.1 * (1.0 if ok else 0.0)
        if ok:
            for a in ev.payload.get("artifact_ids", []):
                t.artifact_ids.append(a)
            self.s.G.mark(tid, TaskStatus.DONE)
            self._close_joins()
        else:
            self.s.G.mark(tid, TaskStatus.FAILED)

    def _close_joins(self) -> None:
        changed = True
        while changed:
            changed = False
            for t in self.s.G.tasks.values():
                if t.required_caps == {"join"} and t.status is TaskStatus.READY:
                    self.s.G.mark(t.id, TaskStatus.DONE)
                    changed = True


class ManagerPolicy(Protocol):
    def decide(self, api: ManagerAPI, trigger: Event | None) -> list[tuple[str, dict[str, Any]]]: ...


class HybridPolicy:
    """Fast path heuristics + LLM CoT for the deliberate path."""

    def __init__(self, llm: LLMClient | None = None,
                 resolve_condition: Callable[[str], bool | None] | None = None) -> None:
        self.llm = llm
        self.resolve_condition = resolve_condition     # None = undecidable yet -> ask director

    def _conditional(self, api: ManagerAPI) -> tuple[list[tuple[str, dict[str, Any]]], set[str]]:
        """Plan branches compile to tasks tagged `[if <cond>]`. When one becomes
        READY the Manager resolves it; a false branch is pruned via remove_task
        (one of the 16 actions, so the pruning itself is audited)."""
        acts, held = [], set()
        for t in api.s.G.ready():
            if t.details.startswith("[if "):
                cond = t.details[4:t.details.index("]")]
                val = self.resolve_condition(cond) if self.resolve_condition else None
                if val is False:
                    acts.append(("remove_task", {"task_id": t.id}))
                    held.add(t.id)
                elif val is True:
                    t.details = t.details[t.details.index("]") + 1:].lstrip()
                else:
                    held.add(t.id)
                    acts.append(("send_message", {"recipient": "director", "task_id": t.id,
                                                  "body": f"Branch condition undecidable: {cond}"}))
        return acts, held

    def decide(self, api: ManagerAPI, trigger: Event | None) -> list[tuple[str, dict[str, Any]]]:
        acts, held = self._conditional(api)
        if held:
            return acts           # re-decide after pruning so dependents see the new graph
        acts.append(("assign_all_pending_tasks", {"only_fast_path": True}))
        slow = [t for t in api.s.G.ready() if t.required_caps != {"join"} and not api.fast_path_eligible(t)]
        failed = [t for t in api.s.G.tasks.values() if t.status is TaskStatus.FAILED]
        if (slow or failed or (trigger and trigger.type == T.PREFERENCE_CHANGED)) and self.llm:
            acts += self._cot(api, trigger)
        elif slow:     # no LLM: assign deliberately one by one (approval gate still applies)
            for t in slow:
                w = api.best_worker(t)
                if w:
                    acts.append(("assign_task", {"task_id": t.id, "worker_id": w.id}))
        for t in failed:
            if t.attempts >= t.max_attempts:
                acts.append(("send_message", {"recipient": "director",
                                              "body": f"Task {t.id} '{t.title}' failed {t.attempts}x; needs your call.",
                                              "task_id": t.id}))
        return acts

    def _cot(self, api: ManagerAPI, trigger: Event | None) -> list[tuple[str, dict[str, Any]]]:
        obs = json.dumps(api.s.observe(), default=str)
        raw = self.llm.complete(
            "You are the Manager of a human+AI music-video/persona studio. Think step by step about "
            "constraints, preferences U and worker latency, then output JSON "
            '{"reasoning": str, "actions": [{"action": <one of the 16>, "args": {...}}]}. '
            "Never assign an `always` task without an approval step. Prefer refine/decompose over "
            "re-assigning a task that failed twice.",
            [{"role": "user", "content": f"trigger={trigger.type if trigger else None}\nobservation={obs}"}],
            tier=Tier.FRONTIER).text
        try:
            plan = json.loads(raw)
            return [(a["action"], a.get("args", {})) for a in plan.get("actions", [])]
        except (json.JSONDecodeError, KeyError, TypeError):
            return [("noop", {"reason": "policy output unparseable"})]


class ManagerLoop:
    """Consumes control-plane events from a durable offset and acts. Crash-safe:
    on restart, `EnvState` is rebuilt by replaying the log (event sourcing) and
    consumption resumes from the committed offset."""

    TRIGGERS = (T.TASK_COMPLETED, T.TASK_FAILED, T.PREFERENCE_CHANGED, T.APPROVAL_GRANTED,
                T.APPROVAL_DENIED, T.PLAN_APPROVED, T.QC_ESCALATED)

    def __init__(self, api: ManagerAPI, policy: ManagerPolicy, group: str = "manager",
                 max_steps_per_event: int = 8) -> None:
        self.api, self.policy, self.group, self.max_steps = api, policy, group, max_steps_per_event
        self.approved: set[str] = set()

    def tick(self, timeout: float = 0.05) -> int:
        batch = self.api.log.consume(self.group, self.TRIGGERS, timeout=timeout)
        for off, ev in batch:
            self.handle(ev)
            self.api.log.commit(self.group, off)
        return len(batch)

    def handle(self, ev: Event | None) -> None:
        if ev is not None:
            if ev.type in (T.TASK_COMPLETED, T.TASK_FAILED):
                self.api.on_task_result(ev)
            elif ev.type == T.PREFERENCE_CHANGED:
                self.api.s.U.shift(**ev.payload["weights"])
            elif ev.type == T.APPROVAL_GRANTED:
                self.approved.add(ev.payload["task_id"])
        for _ in range(3):                      # bounded re-decide after graph pruning
            acts = self.policy.decide(self.api, ev)[: self.max_steps]
            for name, args in acts:
                self.api.call(name, **args)
            if not any(n == "remove_task" for n, _ in acts):
                break
            ev = None
