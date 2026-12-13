"""Dry-run walkthrough: the music-video playbook executed end to end by the
event-driven Manager, with simulated workers, the closed-loop shot validator
and director approval gates. No external models or APIs are called."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from master_pm.agents import EvaluationAgent
from master_pm.closed_loop import ClosedLoopValidator
from master_pm.events import Event, GovernanceEnricher, InMemoryLog, T
from master_pm.governance import AuditLog
from master_pm.llm import ScriptedLLM
from master_pm.manager import HybridPolicy, ManagerAPI, ManagerLoop
from master_pm.playbook import music_video_plan, plan_to_graph
from master_pm.posg import EnvState, TaskStatus, Worker
from master_pm.team import beat_alignment, cids_check, one_action_one_move

CID = "proj_demo_song"
ROLES = ["intake", "showrunner", "continuity", "compiler", "verifier", "assembler"]


def main() -> None:
    log, audit = InMemoryLog(GovernanceEnricher()), AuditLog()
    s = EnvState()
    for r in ROLES:
        s.W[r] = Worker(r, "ai", {r}, cost_per_task=0.4, latency_min=3, max_concurrent=3)
    s.W["director"] = Worker("director", "human", {"director"}, cost_per_task=0, latency_min=30, max_concurrent=5)

    approved: set[str] = set()
    state = {"escalated": False}

    def gate(t, w) -> bool:
        """Assigning to the director IS the approval request. AI work flagged
        `always` (e.g. final renders that spend credits) needs a prior OK."""
        return w.id == "director" or t.id in approved or (w.kind == "ai" and t.irreversibility != "always")

    api = ManagerAPI(s, log, audit, CID, approval_gate=gate)
    loop = ManagerLoop(api, HybridPolicy(llm=None, resolve_condition=lambda c: state["escalated"]
                                         if c == "any shot escalated" else None))

    plan = music_video_plan("Demo Song")
    print("PLAN (editable by director before approval):\n" + plan.to_text() + "\n")
    plan.approved = True
    plan_to_graph(plan, api)

    qc = ClosedLoopValidator(Path(tempfile.mkdtemp()) / "ws",
                             EvaluationAgent(ScriptedLLM(), "QC", [cids_check(), one_action_one_move(),
                                                                   beat_alignment()]), log, audit, CID)
    def render(shot: str):
        def execute(task, crits):           # S002 drifts on attempt 1, fixed after critique
            cids = 0.44 if shot == "S002" and not crits else 0.68
            return json.dumps({"shot": {"actions": ["turns"], "camera_moves": ["push-in"]},
                               "qc": {"cids": cids, "cut_offset_ms": 12}})
        return execute

    loop.handle(None)
    for _ in range(200):
        batch = log.consume("workers", [T.TASK_ASSIGNED, T.APPROVAL_REQUESTED], timeout=0.01)
        for off, ev in batch:
            log.commit("workers", off)
            p = ev.payload
            t = s.G.tasks[p["task_id"]]
            if ev.type == T.APPROVAL_REQUESTED:
                print(f"  [ACTION GUARD] approve '{t.title}' for {p['worker_id']}?  -> director: yes")
                approved.add(t.id)
                log.publish(Event(T.APPROVAL_GRANTED, {"task_id": t.id}, "director", CID))
                continue
            arts = []
            if t.title == "Closed-loop QC per shot":
                for shot in ("S001", "S002", "S003"):
                    out = qc.run(shot, f"render {shot}", render(shot))
                    state["escalated"] |= out.status == "escalated"
                    print(f"    QC {shot}: {out.status} after {out.attempts} attempt(s)")
                    arts.append(f"{shot}__a{out.attempts}")
            tag = "DIRECTOR signs off" if p["worker_id"] == "director" else f"done  [{p['worker_id']:>10}]"
            print(f"  {tag} {t.title}")
            log.publish(Event(T.TASK_COMPLETED, {"task_id": t.id, "artifact_ids": arts}, p["worker_id"], CID))
        loop.tick()
        if s.G.complete():
            break

    print("\nworkflow complete:", s.G.complete(), "| manager steps:", s.t,
          "| failed actions:", api.failed_count, "| events:", len(log), "| audit rows:", len(audit),
          "| audit chain valid:", audit.verify())


if __name__ == "__main__":
    main()
