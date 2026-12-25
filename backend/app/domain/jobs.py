"""Jobs: selective parallel subagent runs (`ultracode:`-style), text processing only.

Rules enforced here (platform policy, not pack data):
* Only task kinds the active packs allow (`subagent_task_kinds`); never session-wide.
* Subagents get an LLM client and nothing else: no connectors, no tools, no approvals.
* Typed YES to start the slice test; the slice must be reviewed and approved with a second YES
  before the full run (failures need an explicit accept).
* Concurrency cap (1-8; forced to 1 when the effort policy says the job is too small for parallelism).
* Per-job LLM cap, checked against the project's remaining LLM budget before every item.
* Outputs land in staging (database + workspace/staging/jobs/<job>/<item>.json); nothing is applied automatically.
* A runner interrupted by a crash leaves the job `interrupted`; resuming needs a new YES.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Any, Callable

from pydantic import BaseModel, Field
from sqlmodel import Session, select

from ..agents.brain import UNTRUSTED
from .. import outbound
from ..agents.llm import DEFAULT_MODEL, estimate_cost
from ..db.tables import Asset, BudgetEntry, Document, Job, JobItem, Project, utcnow
from . import audit, brain as brain_svc, projects as psvc
from .effort import EffortRequest, advise
from .errors import ConfirmationRequired, Conflict, Invalid, NotFound
from .ingestion import document_text
from .packs import PackSpec

CONFIRM = "YES"
PLAN_BUILD = "plan_build"            # kept in the same table, but run and shown by domain/planner.py
RUNNING = ("slice_running", "full_running")
MAX_ITEMS, MAX_ITEM_CHARS, ITEM_MAX_TOKENS = 500, 40_000, 4000
KIND_TO_EFFORT = {"doc_reconciliation": ("doc_reconciliation", "doc_count"),
                  "bulk_compilation": ("bulk_compilation", "item_count"),
                  "competing_options": ("competing_options", "item_count"),
                  "codebase_audit": ("codebase_audit", "files_touched")}


class JobItemOutput(BaseModel):
    result: str = Field(description="The work product for this item.")
    flags: list[str] = Field(default_factory=list, description="Problems or doubts worth a human look.")
    confidence: float = Field(0.5, ge=0, le=1)


class CriticVerdict(BaseModel):
    passes: bool
    issues: list[str] = Field(default_factory=list)


def _items_from_source(s: Session, project: Project, src: dict[str, Any]) -> list[dict[str, Any]]:
    t = src.get("type")
    if t == "documents":
        q = select(Document).where(Document.project_id == project.id)
        docs = [d for d in s.exec(q) if not src.get("doc_ids") or d.id in src["doc_ids"]]
        return [{"key": d.id, "label": d.filename} for d in docs if d.word_count > 0]
    if t == "assets":
        rows = s.exec(select(Asset).where(Asset.project_id == project.id)).all()
        return [{"key": a.key, "label": a.title or a.key} for a in rows
                if (not src.get("tag") or src["tag"] in a.tags) and (not src.get("status") or a.status == src["status"])]
    if t == "items":
        items = src.get("items") or []
        keys = [str(i.get("key", "")) for i in items]
        if any(not k for k in keys) or len(set(keys)) != len(keys):
            raise Invalid("Every item needs a unique key.")
        if any(len(str(i.get("text", ""))) > MAX_ITEM_CHARS for i in items):
            raise Invalid(f"Items are limited to {MAX_ITEM_CHARS} characters.")
        return [{"key": str(i["key"]), "label": str(i.get("label", i["key"]))} for i in items]
    raise Invalid("item_source.type must be documents, assets or items.")


def _item_text(s: Session, project: Project, job: Job, key: str) -> str:
    return _full_text(s, project, job, key)[:MAX_ITEM_CHARS]


def _full_text(s: Session, project: Project, job: Job, key: str) -> str:
    t = job.item_source.get("type")
    if t == "documents":
        return document_text(s, key)
    if t == "assets":
        a = s.exec(select(Asset).where(Asset.project_id == project.id, Asset.key == key)).first()
        return json.dumps({"key": a.key, "kind": a.kind, "title": a.title, "status": a.status,
                           "attributes": a.attributes}, default=str) if a else ""
    return next((str(i.get("text", "")) for i in job.item_source.get("items", []) if str(i["key"]) == key), "")


def staged_name(key: str) -> str:
    """File name for an item's staged output. Keys can be any text, so nothing in one may name a path."""
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", key)[:80].lstrip(".")
    return f"{key}.json" if safe == key else f"{safe or 'item'}-{hashlib.sha256(key.encode()).hexdigest()[:8]}.json"


def system_prompt(job: Job) -> str:
    return (f"You are a subagent of a project co-manager performing one bounded text task ({job.kind}). You have no "
            f"tools and cannot act on anything; you only return the structured result. {UNTRUSTED}\n\n"
            f"Task instructions from the director (trusted):\n{job.instructions}")


def critic_prompt(job: Job, rules: list[str]) -> str:
    listed = "\n".join(f"- {r}" for r in rules[:40]) or "- (no project rules)"
    return (f"You are an adversarial reviewer. Check a subagent's output against the director's instructions and the "
            f"project rules. {UNTRUSTED}\n\nDirector's instructions:\n{job.instructions}\n\nProject rules:\n{listed}\n\n"
            "Return passes=false with concrete, checkable issues if anything is violated or unsupported.")


def get(s: Session, project: Project, job_id: str) -> Job:
    j = s.get(Job, job_id)
    if j is None or j.project_id != project.id or j.kind == PLAN_BUILD:
        raise NotFound(f"No job {job_id}.")
    return j


def items(s: Session, job: Job) -> list[JobItem]:
    return s.exec(select(JobItem).where(JobItem.job_id == job.id).order_by(JobItem.id)).all()


def card(s: Session, project: Project, job: Job) -> dict[str, Any]:
    its = items(s, job)
    counts: dict[str, dict[str, int]] = {}
    for i in its:
        counts.setdefault(i.phase, {}).setdefault(i.status, 0)
        counts[i.phase][i.status] += 1
    st = brain_svc.status(s, project)
    model = st["model"] or DEFAULT_MODEL
    sys_len = len(system_prompt(job)) + 200
    calls = 2 if job.critic else 1
    size = {i.key: len(_full_text(s, project, job, i.key)) for i in its}
    est = {k: estimate_cost(model, sys_len + min(n, MAX_ITEM_CHARS), ITEM_MAX_TOKENS) * calls for k, n in size.items()}
    slice_ub = round(sum(v for k, v in est.items() if any(i.key == k and i.phase == "slice" for i in its)), 4)
    remaining_ub = round(sum(est[i.key] for i in its if i.status in ("pending", "skipped")), 4)
    full_ub = round(sum(est.values()), 4)
    warnings = []
    if cut := [i.label or i.key for i in its if size[i.key] > MAX_ITEM_CHARS]:
        warnings.append(f"Only the first {MAX_ITEM_CHARS:,} characters are read of: {', '.join(cut[:5])}"
                        f"{f' and {len(cut) - 5} more' if len(cut) > 5 else ''}.")
    if full_ub > job.llm_cap:
        warnings.append(f"Upper-bound estimate ${full_ub:.2f} exceeds this job's cap ${job.llm_cap:.2f}; the run "
                        "stops when the cap is reached (actual cost is usually far lower).")
    if remaining_ub > st["llm_remaining"]:
        warnings.append(f"Upper-bound estimate for the remaining items (${remaining_ub:.2f}) exceeds the project's "
                        f"remaining LLM budget (${st['llm_remaining']:.2f}).")
    return {"job": job.model_dump(mode="json"), "counts": counts, "brain": st,
            "estimate": {"basis": "upper bound: prompt chars / 4 tokens + full output budget per call",
                         "slice_upper_bound": slice_ub, "remaining_upper_bound": remaining_ub,
                         "full_upper_bound": full_ub},
            "warnings": warnings,
            "confirm_phrase": CONFIRM,
            "next": {"proposed": "start_slice", "slice_review": "approve_full", "interrupted": "resume"}.get(job.status, "")}


def propose(s: Session, project: Project, spec: PackSpec, kind: str, title: str, instructions: str,
            item_source: dict[str, Any], critic: bool = False, max_parallel: int = 4, llm_cap: float = 0.0,
            slice_size: int = 3, slice_keys: list[str] | None = None, actor: str = "director") -> Job:
    if kind not in spec.subagent_task_kinds:
        raise Invalid(f"Job kind {kind!r} is not allowed by the active packs ({spec.subagent_task_kinds}).")
    if not instructions.strip():
        raise Invalid("A job needs instructions.")
    if not 1 <= max_parallel <= 8:
        raise Invalid("max_parallel must be between 1 and 8.")
    if llm_cap <= 0:
        raise Invalid("Set an llm_cap above 0 for this job.")
    found = _items_from_source(s, project, item_source)
    if not found:
        raise Invalid("The item source matched nothing.")
    if len(found) > MAX_ITEMS:
        raise Invalid(f"Jobs are limited to {MAX_ITEMS} items; split the work.")
    ek, field = KIND_TO_EFFORT.get(kind, ("bulk_compilation", "item_count"))
    adv = advise(EffortRequest(kind=ek, description=title or kind, slice_label="the slice", **{field: len(found)}))
    keys = [f["key"] for f in found]
    if slice_keys:
        if not set(slice_keys) <= set(keys):
            raise Invalid("slice_keys must be items of this job.")
        sl = list(dict.fromkeys(slice_keys))
    else:
        sl = keys[:max(1, min(slice_size, len(keys)))]
    parallel = max_parallel if adv.mode == "ultracode_single_task" else 1
    j = Job(project_id=project.id, kind=kind, title=title or kind, instructions=instructions, item_source=item_source,
            critic=critic, max_parallel=parallel, llm_cap=llm_cap, slice_keys=sl,
            effort={**adv.model_dump(), "parallel_note": "" if parallel == max_parallel else
                    "Below the parallel threshold: runs one item at a time."})
    s.add(j)
    s.flush()
    for f in found:
        s.add(JobItem(job_id=j.id, key=f["key"], label=f["label"], phase="slice" if f["key"] in sl else "full"))
    audit.record(s, project.id, actor, "job.proposed", {"job_id": j.id, "kind": kind, "items": len(found),
                                                        "slice": len(sl), "keyword": adv.keyword})
    s.commit()
    return j


def _launch_checks(s: Session, project: Project, job: Job, confirmation: str, what: str) -> None:
    if confirmation.strip() != CONFIRM:
        raise ConfirmationRequired(f'{what} needs the exact confirmation "YES".')
    if outbound.is_blocked():
        raise Conflict("Outbound calls are switched off server-wide, so jobs can't call the model. "
                       "Allow outbound again first.")
    st = brain_svc.status(s, project)
    if not st["enabled"]:
        raise Conflict("Jobs run on the brain; enable it (with an LLM budget) first.")
    if job.spent >= job.llm_cap:
        raise Conflict("This job's LLM cap is used up; raise it by proposing a new job.")
    if st["llm_remaining"] <= 0:
        raise Conflict("The project's LLM budget is used up.")


def start_slice(s: Session, project: Project, job_id: str, confirmation: str, launch: Callable,
                actor: str = "director") -> Job:
    j = get(s, project, job_id)
    if j.status != "proposed":
        raise Conflict(f"Job is {j.status}; only proposed jobs start their slice test.")
    _launch_checks(s, project, j, confirmation, "Starting the slice test")
    j.status, j.started_at, j.updated_at = "slice_running", utcnow(), utcnow()
    s.add(j)
    audit.record(s, project.id, actor, "job.slice_started", {"job_id": j.id, "keyword": j.effort.get("keyword", "")})
    s.commit()
    launch(j.id, "slice")
    return j


def approve_full(s: Session, project: Project, job_id: str, confirmation: str, launch: Callable,
                 accept_failures: bool = False, actor: str = "director") -> Job:
    j = get(s, project, job_id)
    if j.status != "slice_review":
        raise Conflict(f"Job is {j.status}; the full run is approved only after the slice review.")
    _launch_checks(s, project, j, confirmation, "Approving the full run")
    sl = [i for i in items(s, j) if i.phase == "slice"]
    bad = [i.key for i in sl if i.status != "succeeded" or (j.critic and not i.critic.get("passes", False))]
    if bad and not accept_failures:
        raise Conflict("The slice has failures or critic objections; fix the instructions and propose a new job, "
                       "or approve with accept_failures.", items=bad)
    j.status, j.updated_at = "full_running", utcnow()
    j.effort = {**j.effort, "full_approved": True, "accepted_slice_failures": bad}
    s.add(j)
    audit.record(s, project.id, actor, "job.full_started", {"job_id": j.id, "accepted_failures": bad})
    s.commit()
    launch(j.id, "full")
    return j


def resume(s: Session, project: Project, job_id: str, confirmation: str, launch: Callable,
           actor: str = "director") -> Job:
    j = get(s, project, job_id)
    if j.status not in ("interrupted", "budget_stopped"):
        raise Conflict(f"Job is {j.status}; only interrupted or budget-stopped jobs resume.")
    _launch_checks(s, project, j, confirmation, "Resuming the job")
    pending_slice = any(i.phase == "slice" and i.status in ("pending", "skipped") for i in items(s, j))
    phase = "slice" if pending_slice or not j.effort.get("full_approved") else "full"
    j.status, j.updated_at = f"{phase}_running", utcnow()
    s.add(j)
    audit.record(s, project.id, actor, "job.resumed", {"job_id": j.id, "phase": phase})
    s.commit()
    launch(j.id, phase)
    return j


def cancel(s: Session, project: Project, job_id: str, actor: str = "director") -> Job:
    j = get(s, project, job_id)
    if j.status in RUNNING:
        j.cancel_requested = True
    elif j.status in ("proposed", "slice_review", "interrupted", "budget_stopped"):
        j.status, j.finished_at = "cancelled", utcnow()
    else:
        raise Conflict(f"Job is {j.status}.")
    j.updated_at = utcnow()
    s.add(j)
    audit.record(s, project.id, actor, "job.cancel", {"job_id": j.id})
    s.commit()
    return j


def recover_interrupted(s: Session) -> list[str]:
    ids = []
    for j in s.exec(select(Job).where(Job.status.in_(RUNNING))):
        if j.cancel_requested:                           # the director had already stopped it: never offer to resume
            j.status, j.updated_at, j.finished_at = "cancelled", utcnow(), utcnow()
            s.add(j)
            audit.record(s, j.project_id, "system", "job.phase_done",
                         {"job_id": j.id, "phase": "restart", "status": "cancelled", "spent": j.spent})
            ids.append(j.id)
            continue
        j.status, j.updated_at, j.error = "interrupted", utcnow(), "Process stopped mid-run; resume needs a new YES."
        s.add(j)
        audit.record(s, j.project_id, "system", "job.interrupted", {"job_id": j.id})
        ids.append(j.id)
    if ids:
        s.commit()
    return ids


# ----------------------------------------------------------------------------- runner
def run(db, home: Path, project_id: str, job_id: str, phase: str, factory) -> None:
    """Background runner. Holds the DB write lock only for short writes, never during LLM calls."""
    with db.write() as s:
        project = s.get(Project, project_id)
        job = s.get(Job, job_id)
        st = brain_svc.status(s, project)
        model = st["model"]
        rules = [f"{r.name}: {r.message or r.description}" for r in psvc.spec_for(s, project).rules]
        todo = [(i.id, i.key, i.label, _item_text(s, project, job, i.key)) for i in items(s, job)
                if i.phase == phase and i.status in ("pending", "skipped")]
        sys_p, crit_p = system_prompt(job), critic_prompt(job, rules)
        headroom = min(job.llm_cap - job.spent, st["llm_remaining"])
        critic, parallel = job.critic, job.max_parallel

    def work(key: str, label: str, text: str):
        """One item. Never raises: whatever was charged before a failure comes back with it, so it is always metered."""
        out, verdict, usages, error = None, None, [], ""
        try:
            client = factory(model)
            user = f'<data>\n<item key="{key}" label="{label}">\n{text}\n</item>\n</data>'
            out, usage = client.json(sys_p, user, JobItemOutput, effort="medium", max_tokens=ITEM_MAX_TOKENS)
            usages.append(usage)
            if critic:
                cu = f"{user}\n<data>\n<output>{out.model_dump_json()}</output>\n</data>"
                verdict, usage = client.json(crit_p, cu, CriticVerdict, effort="medium", max_tokens=2000)
                usages.append(usage)
        except Exception as exc:  # item failure is recorded, the job continues
            if charged := getattr(exc, "usage", None):   # billed, but the reply was unusable
                usages.append(charged)
            error = f"The work finished but its check failed: {exc}" if out else str(exc) or type(exc).__name__
        return out, verdict, [u for u in usages if u], error[:500]

    stop_reason, reserved = "", 0.0
    stage = psvc.project_dir(home, project_id) / "staging" / "jobs" / job_id
    stage.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=parallel) as pool:
        futures: dict[Any, tuple[int, str, float]] = {}
        queue = list(todo)
        while queue or futures:
            while queue and len(futures) < parallel and not stop_reason:
                with db.write() as s:
                    if s.get(Job, job_id).cancel_requested:
                        stop_reason = "cancelled"
                        break
                if outbound.is_blocked():               # kill switch: stop sending, keep the rest pending
                    stop_reason = "outbound_blocked"
                    break
                item_id, key, label, text = queue[0]
                est = estimate_cost(model, len(sys_p) + len(text) + 200, ITEM_MAX_TOKENS) * (2 if critic else 1)
                if reserved + est > headroom:
                    stop_reason = "budget_stopped"
                    break
                queue.pop(0)
                reserved += est
                futures[pool.submit(work, key, label, text)] = (item_id, key, est)
            if not futures:
                break
            done, _ = wait(list(futures), return_when=FIRST_COMPLETED)
            for fut in done:
                item_id, key, est = futures.pop(fut)
                reserved -= est
                with db.write() as s:
                    it = s.get(JobItem, item_id)
                    job = s.get(Job, job_id)
                    out, verdict, usages, error = fut.result()
                    cost = round(sum(u.cost_usd for u in usages), 6)
                    it.status, it.error = ("failed", error) if error else ("succeeded", "")
                    it.output = out.model_dump() if out else {}
                    it.critic = verdict.model_dump() if verdict else {}
                    if out:
                        try:
                            (stage / staged_name(key)).write_text(json.dumps(
                                {"key": key, "label": it.label, "output": it.output, "critic": it.critic}, indent=2))
                        except OSError as exc:           # the result is safe in the database; the spend still counts
                            it.status, it.error = "failed", f"Could not save the staged copy: {exc}"[:500]
                    it.cost, it.updated_at = cost, utcnow()
                    job.spent = round(job.spent + cost, 6)
                    headroom -= cost
                    s.add(it)
                    s.add(job)
                    for u in usages:
                        s.add(BudgetEntry(project_id=project_id, action_id=f"job:{job_id}:{key}:{uuid.uuid4().hex[:6]}",
                                          kind="llm", amount=u.cost_usd,
                                          note=f"job {job_id} {u.model} in={u.input_tokens} out={u.output_tokens}"))
                    audit.record(s, project_id, "subagent", "job.item",
                                 {"job_id": job_id, "key": key, "status": it.status, "cost_usd": cost})
                    s.commit()
    with db.write() as s:
        job = s.get(Job, job_id)
        its = items(s, job)
        if not stop_reason and job.cancel_requested and any(i.status in ("pending", "skipped") for i in its):
            stop_reason = "cancelled"                    # stopped while the phase's last items were already running
        if stop_reason == "budget_stopped":
            for it in its:
                if it.phase == phase and it.status == "pending":
                    it.status, it.error = "skipped", "LLM cap reached"
                    s.add(it)
        if stop_reason == "outbound_blocked":
            job.status = "interrupted"                   # resumable with YES once outbound is allowed again
        elif stop_reason:
            job.status = "cancelled" if stop_reason == "cancelled" else "budget_stopped"
        elif phase == "slice":
            job.status = "slice_review" if any(i.phase == "full" for i in its) else "completed"
        else:
            job.status = "completed"
        if job.status in ("completed", "cancelled"):
            job.finished_at = utcnow()
        job.updated_at = utcnow()
        s.add(job)
        audit.record(s, project_id, "system", "job.phase_done",
                     {"job_id": job_id, "phase": phase, "status": job.status, "spent": job.spent})
        s.commit()


def run_safe(db, home: Path, project_id: str, job_id: str, phase: str, factory) -> None:
    """Thread entry point: any unexpected runner error fails the job instead of leaving it 'running'."""
    try:
        run(db, home, project_id, job_id, phase, factory)
    except Exception as exc:  # noqa: BLE001
        with db.write() as s:
            job = s.get(Job, job_id)
            if job and job.status in RUNNING:
                job.status, job.error, job.updated_at = "failed", f"Runner error: {str(exc)[:400]}", utcnow()
                s.add(job)
                audit.record(s, project_id, "system", "job.failed", {"job_id": job_id, "error": str(exc)[:300]})
                s.commit()
