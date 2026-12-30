"""Plan builder: turn a project's documents, research or an existing plan into a proposed plan.

    proposed -> (YES) reading -> [directions_ready -> the director picks] -> drafting -> draft_ready -> completed

* Every document is read in sections, so nothing is cut off silently. What could not be read is reported, and a
  section that fails stops the build until the director retries it or goes on without it.
* The typed YES covers one spending cap for the whole build; the project's LLM budget still applies to every call.
* The result is a proposal. It becomes the draft plan only when the director says so, and a locked plan is never touched.
* The project's checkpoints (gates) always stay, and no step that makes the final work, spends or can't be undone comes before the first one.

State lives in the existing job tables (kind `plan_build`): one Job per build, one JobItem per section read.
"""
from __future__ import annotations

import uuid
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from typing import Any, Callable

from sqlmodel import Session, select

from .. import outbound
from ..agents import planner as ai
from ..agents.brain import tidy_options
from ..agents.llm import LLMUnavailable, estimate_cost
from ..db.tables import BudgetEntry, Document, Finding, Job, JobItem, Plan, PlanStep, Project, utcnow
from . import audit, brain as brain_svc, projects as psvc
from .context import latest_plan
from .errors import ConfirmationRequired, Conflict, Invalid, NotFound
from .ingestion import document_text
from .jobs import CONFIRM, PLAN_BUILD
from .packs import PackSpec
from .plan import decisions, finding_steps, replace_draft

MODES = ("documents", "research", "existing_plan")
RUNNING = "full_running"                                # shared with jobs, so a restart marks it `interrupted`
WAITING = ("proposed", "read_review", "directions_ready", "draft_ready", "interrupted", "budget_stopped")
SECTION_CHARS, MAX_SECTIONS, MAX_PLAN_CHARS = 40_000, 400, 120_000
NOTES_MAX, MERGE_MAX, DIRECTIONS_MAX, DRAFT_MAX = 4_000, 8_000, 10_000, 20_000      # output tokens
NOTES_FIT, MERGE_GROUP = 240_000, 120_000               # characters of notes one prompt takes, and one merge takes
PARALLEL, MAX_ANSWER = 4, 2_000


# ------------------------------------------------------------------ reading documents in sections
def split_sections(text: str, limit: int = SECTION_CHARS) -> list[str]:
    """Consecutive pieces that together hold the whole text, cut at a paragraph break where there is one."""
    out = []
    while len(text) > limit:
        cut = text.rfind("\n\n", limit // 2, limit)
        cut = cut if cut > 0 else limit
        out.append(text[:cut])
        text = text[cut:]
    if text.strip():
        out.append(text)
    return out


def _item_key(alias: str, part: int) -> str:
    return f"{alias}#{part}"


def get(s: Session, project: Project, job_id: str) -> Job:
    j = s.get(Job, job_id)
    if j is None or j.project_id != project.id or j.kind != PLAN_BUILD:
        raise NotFound(f"No plan build {job_id}.")
    return j


def latest(s: Session, project: Project) -> Job | None:
    rows = s.exec(select(Job).where(Job.project_id == project.id, Job.kind == PLAN_BUILD)).all()
    # Times are whole seconds: when two builds share one, the open build is the newer (starting it closed the other).
    return max(rows, key=lambda j: (j.created_at, j.status != "cancelled"), default=None)


def _items(s: Session, job: Job, phase: str = "") -> list[JobItem]:
    q = select(JobItem).where(JobItem.job_id == job.id).order_by(JobItem.id)
    return [i for i in s.exec(q) if not phase or i.phase == phase]


def _patch(job: Job, **changes: Any) -> None:
    """Builder state sits in one JSON column: always replaced, never edited in place."""
    job.effort = {**job.effort, **changes}
    job.updated_at = utcnow()


def propose(s: Session, project: Project, mode: str, doc_ids: list[str] | None = None,
            answers: dict[str, str] | None = None, plan_doc_id: str = "", plan_text: str = "",
            actor: str = "director") -> Job:
    """Set up a build. Costs nothing and sends nothing."""
    if mode not in MODES:
        raise Invalid(f"mode must be one of {list(MODES)}.")
    if (p := latest_plan(s, project.id)) and p.status == "locked":
        raise Conflict("The plan is locked. Change it on the Plan page instead of building a new one.")
    mine = s.exec(select(Job).where(Job.project_id == project.id, Job.kind == PLAN_BUILD)).all()
    if any(j.status == RUNNING for j in mine):
        raise Conflict("A plan is already being built. Stop it before starting another.")
    clean = {k: str(v).strip() for k, v in (answers or {}).items() if str(v).strip()}
    if set(clean) - set(ai.ANSWER_LABELS):
        raise Invalid(f"answers may hold {list(ai.ANSWER_LABELS)}.")
    if any(len(v) > MAX_ANSWER for v in clean.values()):
        raise Invalid(f"Keep each answer under {MAX_ANSWER:,} characters.")

    docs = s.exec(select(Document).where(Document.project_id == project.id).order_by(Document.created_at)).all()
    by_id = {d.id: d for d in docs}
    if unknown := set(doc_ids or []) - set(by_id):
        raise NotFound(f"No document {sorted(unknown)[0]}.")
    plan_name = "Pasted plan"
    if mode == "existing_plan":
        if plan_doc_id:
            if plan_doc_id not in by_id:
                raise NotFound(f"No document {plan_doc_id}.")
            plan_text, plan_name = document_text(s, plan_doc_id), by_id[plan_doc_id].filename
        if not plan_text.strip():
            raise Invalid("Paste your plan or pick the document it is in.")
        if len(plan_text) > MAX_PLAN_CHARS:
            raise Invalid(f"That plan is longer than {MAX_PLAN_CHARS:,} characters. Build from documents instead, which "
                          "reads long files in sections.")
    picked = [d for d in docs if (doc_ids is None or d.id in doc_ids) and d.id != plan_doc_id]
    rows, unreadable, n = [], [], 0
    for d in picked:
        parts = split_sections(document_text(s, d.id)) if d.word_count > 0 else []
        if not parts:
            unreadable.append({"id": d.id, "name": d.filename})
            continue
        n += 1
        rows.append({"alias": f"D{n}", "id": d.id, "name": d.filename, "sizes": [len(x) for x in parts]})
    if not rows and mode != "existing_plan":
        raise Invalid("Pick at least one document Co-PM can read.")
    total = sum(len(r["sizes"]) for r in rows)
    if total > MAX_SECTIONS:
        raise Invalid(f"That is {total} sections of reading and one build takes {MAX_SECTIONS}. Leave out the documents "
                      "that matter least.")
    for old in mine:                                    # only one build is open at a time
        if old.status in WAITING:
            old.status, old.finished_at = "cancelled", utcnow()
            s.add(old)
    j = Job(project_id=project.id, kind=PLAN_BUILD, title="Plan build", max_parallel=PARALLEL,
            item_source={"docs": rows, "unreadable": unreadable,
                         "not_picked": [d.filename for d in docs if d not in picked and d.id != plan_doc_id],
                         "plan_name": plan_name if mode == "existing_plan" else "",
                         "plan_doc_id": plan_doc_id, "plan_text": plan_text if mode == "existing_plan" else ""},
            effort={"mode": mode, "answers": clean, "stage": "read", "directions": None, "chosen": None, "comment": "",
                    "proposal": None, "accept_unread": False, "fell_back": False})
    s.add(j)
    s.flush()
    for r in rows:
        for part in range(1, len(r["sizes"]) + 1):
            s.add(JobItem(job_id=j.id, key=_item_key(r["alias"], part), phase="read",
                          label=r["name"] + (f" (part {part} of {len(r['sizes'])})" if len(r["sizes"]) > 1 else "")))
    audit.record(s, project.id, actor, "plan.build_proposed", {"job_id": j.id, "mode": mode, "documents": len(rows),
                                                               "sections": total, "unreadable": len(unreadable)})
    s.commit()
    return j


# ------------------------------------------------------------------ what the director sees
def _may_need_directions(job: Job) -> bool:
    e = job.effort
    return e["chosen"] is None and (e["mode"] == "research" or (e["mode"] == "documents" and not e["answers"].get("goal")))


def estimate(job: Job, items: list[JobItem], model: str) -> float:
    """Upper bound for what is still to do: every reply at its full length."""
    e, size = job.effort, {(_item_key(r["alias"], i + 1)): n for r in job.item_source["docs"]
                           for i, n in enumerate(r["sizes"])}
    reads = [i for i in items if i.phase == "read"]
    todo = [i for i in reads if i.status in ("pending", "skipped")] if e["stage"] == "read" else []
    usd = sum(estimate_cost(model, len(ai.READ_SYSTEM) + size[i.key] + 300, NOTES_MAX) for i in todo)
    notes = len(reads) * NOTES_MAX * 4
    if notes > NOTES_FIT and e["stage"] in ("read", "merge"):
        groups = notes // MERGE_GROUP + 1
        usd += groups * estimate_cost(model, MERGE_GROUP + 2_000, MERGE_MAX)
    notes = min(notes, NOTES_FIT)
    if e["proposal"] is None:
        if _may_need_directions(job) and e["directions"] is None:
            usd += estimate_cost(model, notes + 12_000, DIRECTIONS_MAX)
        usd += estimate_cost(model, notes + len(job.item_source.get("plan_text", "")) + 16_000, DRAFT_MAX)
    return round(usd, 4)


def coverage(job: Job, items: list[JobItem]) -> list[dict[str, Any]]:
    """Per document: how much of it was actually read."""
    done = {i.key for i in items if i.phase == "read" and i.status == "succeeded"}
    out = []
    for r in job.item_source["docs"]:
        n = sum(1 for p in range(1, len(r["sizes"]) + 1) if _item_key(r["alias"], p) in done)
        out.append({"document_id": r["id"], "name": r["name"], "sections": len(r["sizes"]), "read": n,
                    "state": "full" if n == len(r["sizes"]) else "part" if n else "not_read"})
    if job.item_source.get("plan_name"):
        out.insert(0, {"document_id": job.item_source.get("plan_doc_id", ""), "name": job.item_source["plan_name"],
                       "sections": 1, "read": int(bool(job.effort["proposal"])),
                       "state": "full" if job.effort["proposal"] else "not_read"})
    return out + [{"document_id": d["id"], "name": d["name"], "sections": 0, "read": 0, "state": "unreadable"}
                  for d in job.item_source["unreadable"]]


def card(s: Session, project: Project, job: Job) -> dict[str, Any]:
    st, items, e = brain_svc.status(s, project), _items(s, job), job.effort
    reads = [i for i in items if i.phase == "read"]
    est, plan = estimate(job, items, st["model"]), latest_plan(s, project.id)
    warnings = []
    if job.status in WAITING and job.status != "draft_ready" and est > st["llm_remaining"]:
        warnings.append(f"This could cost up to ${est:.2f} and the project's Brain budget has "
                        f"${max(st['llm_remaining'], 0):.2f} left.")
    return {"id": job.id, "status": job.status, "stage": e["stage"], "mode": e["mode"], "answers": e["answers"],
            "cancel_requested": job.cancel_requested, "error": job.error, "llm_cap": job.llm_cap, "spent": job.spent,
            "estimate": est, "warnings": warnings, "created_at": job.created_at.isoformat(),
            "reading": {"total": len(reads), "done": sum(i.status == "succeeded" for i in reads),
                        "failed": [{"label": i.label, "error": i.error} for i in reads if i.status == "failed"]},
            "coverage": coverage(job, items), "not_picked": job.item_source["not_picked"],
            "directions": e["directions"], "chosen": e["chosen"], "comment": e["comment"], "fell_back": e["fell_back"],
            "proposal": e["proposal"], "has_draft_plan": bool(plan and plan.status == "draft"), "brain": st,
            "confirm_phrase": CONFIRM}


# ------------------------------------------------------------------ the director's moves
def _ready(s: Session, project: Project) -> None:
    if outbound.is_blocked():
        raise Conflict("Outbound calls are switched off server-wide, so Co-PM can't reach the model. Allow outbound "
                       "again first.")
    if not brain_svc.status(s, project)["enabled"]:
        raise Conflict("Building a plan uses the Brain; turn it on (with a budget) first.")


def _go(s: Session, project: Project, job: Job, launch: Callable, event: str, actor: str, **data: Any) -> Job:
    job.status, job.error, job.cancel_requested, job.updated_at = RUNNING, "", False, utcnow()
    job.started_at = job.started_at or utcnow()
    s.add(job)
    audit.record(s, project.id, actor, event, {"job_id": job.id, **data})
    s.commit()
    launch(job.id)
    return job


def _need(job: Job, *statuses: str) -> None:
    if job.status not in statuses:
        raise Conflict(f"This plan build is {job.status.replace('_', ' ')}, so that step isn't available now.")


def start(s: Session, project: Project, job_id: str, confirmation: str, llm_cap: float, launch: Callable,
          actor: str = "director") -> Job:
    """Typed YES: approves spending up to `llm_cap` on the whole build. Also continues a stopped build."""
    j = get(s, project, job_id)
    _need(j, "proposed", "interrupted", "budget_stopped")
    if confirmation.strip() != CONFIRM:
        raise ConfirmationRequired('Building the plan needs the exact confirmation "YES".')
    if llm_cap <= j.spent:
        raise Invalid(f"Set a cap above the ${j.spent:.2f} already spent." if j.spent else "Set a spending cap above 0.")
    _ready(s, project)
    j.llm_cap = llm_cap
    return _go(s, project, j, launch, "plan.build_started", actor, llm_cap=llm_cap)


def after_unread(s: Session, project: Project, job_id: str, retry: bool, launch: Callable, actor: str = "director") -> Job:
    """Some sections couldn't be read: try them again, or go on without them. Stays within the approved cap."""
    j = get(s, project, job_id)
    _need(j, "read_review")
    _ready(s, project)
    if retry:
        for i in _items(s, j, "read"):
            if i.status == "failed":
                i.status, i.error = "pending", ""
                s.add(i)
    elif not any(i.status == "succeeded" for i in _items(s, j, "read")) and not j.item_source.get("plan_text"):
        raise Conflict("Nothing could be read, so there is nothing to plan from. Try again instead.")
    _patch(j, accept_unread=not retry)
    return _go(s, project, j, launch, "plan.build_continued", actor, retry=retry)


def choose(s: Session, project: Project, job_id: str, index: int | None, comment: str, launch: Callable,
           actor: str = "director") -> Job:
    """Pick a direction, or describe another one. Drafts the plan within the approved cap."""
    j = get(s, project, job_id)
    _need(j, "directions_ready", "draft_ready")
    found = (j.effort["directions"] or {}).get("directions", [])
    comment = comment.strip()
    if not found:
        raise Conflict("This build has no directions to choose from.")
    if index is not None and not 0 <= index < len(found):
        raise Invalid("Pick one of the suggested directions.")
    if index is None and not comment:
        raise Invalid("Pick a direction or describe your own.")
    if len(comment) > MAX_ANSWER:
        raise Invalid(f"Keep the note under {MAX_ANSWER:,} characters.")
    _ready(s, project)
    _patch(j, chosen=-1 if index is None else index, comment=comment, proposal=None, stage="write")
    return _go(s, project, j, launch, "plan.build_direction", actor,
               direction="own" if index is None else found[index]["title"])


def cancel(s: Session, project: Project, job_id: str, actor: str = "director") -> Job:
    j = get(s, project, job_id)
    _need(j, RUNNING, *WAITING)
    if j.status == RUNNING:
        j.cancel_requested = True
    else:
        j.status, j.finished_at = "cancelled", utcnow()
    j.updated_at = utcnow()
    s.add(j)
    audit.record(s, project.id, actor, "plan.build_stopped", {"job_id": j.id})
    s.commit()
    return j


# ------------------------------------------------------------------ from the model's proposal to plan rows
def _fixed(spec: PackSpec) -> dict[str, list[Any]]:
    """Per gate: the template steps the platform needs for that gate to pass (locking the plan, filling in the brief)."""
    out: dict[str, list[Any]] = {g.key: [] for g in spec.gates}
    pending: list[Any] = []
    for m in spec.plan_template:
        pending += [t for t in m.steps if t.mandatory or t.completes_on in ("documents_present", "kickoff_run", "plan_drafted")
                    or any(d.startswith("state:") for d in t.deliverables)]
        if m.gate in out:
            out[m.gate], pending = pending, []
    return out


def _checkpoints(spec: PackSpec) -> list[dict[str, Any]]:
    fixed = _fixed(spec)
    return [{"key": g.key, "title": g.title, "description": g.description, "fixed": [t.title for t in fixed[g.key]]}
            for g in spec.gates]


def assemble(spec: PackSpec, out: ai.PlanProposal, ids: dict[str, str]) -> dict[str, Any]:
    """The proposal as it would look in the plan: stages in the model's order, every gate present and in order, the
    platform's own steps added, and no generating step before the first gate."""
    gates = [g.key for g in spec.gates]
    fixed, moved, held = _fixed(spec), [], []

    def sources(aliases: list[str]) -> list[str]:
        return list(dict.fromkeys(ids[a] for a in aliases if a in ids))

    def own(t: Any) -> dict[str, Any]:
        return {**t.model_dump(), "fixed": True, "origin": "copm", "sources": [], "generates": False, "done_when": ""}

    staged: list[tuple[int, dict[str, Any]]] = []
    at = 0
    for st in out.stages:
        want = gates.index(st.before_checkpoint) if st.before_checkpoint in gates else len(gates)
        at = max(at, want)                               # the order of the stages wins over the label on one of them
        rows = []
        for x in st.steps:
            row = {"title": x.title.strip()[:300], "description": x.description.strip(), "done_when": x.done_when.strip(),
                   "deliverables": [d.strip() for d in x.deliverables if d.strip()], "owner": x.owner,
                   "priority": x.priority, "effort": "standard_high", "approval": "", "mandatory": False,
                   "completes_on": "", "generates": x.generates, "fixed": False, "sources": sources(x.documents),
                   "origin": "plan" if "PLAN" in x.documents else "documents" if sources(x.documents) else "suggestion"}
            if x.owner == "me" and x.asks.strip() and not x.generates:
                row |= {"asks": x.asks.strip()[:500], **tidy_options(x.options, x.recommended)}
            if not row["title"]:
                continue
            if x.generates and at == 0 and gates:
                held.append(row)
                moved.append(row["title"])
                continue
            rows.append(row)
        if at > 0 and held:
            rows, held = held + rows, []
        if rows:
            staged.append((at, {"title": st.title.strip()[:200], "description": st.description.strip(), "steps": rows}))
    if held:
        staged.append((min(1, len(gates)), {"title": "After the first checkpoint", "description": "", "steps": held}))

    stages: list[dict[str, Any]] = []
    for i, key in enumerate(gates):
        mine = [st for n, st in staged if n == i]
        if not mine:                                    # the proposal has nothing here: keep the template's own stage
            m = next((m for m in spec.plan_template if m.gate == key), None)
            extra = [own(t) for t in (m.steps if m else [])]
            titles = {r["title"] for r in extra}
            rows = [own(t) for t in fixed[key] if t.title not in titles] + extra
            mine = [{"title": m.title if m else spec.gates[i].title, "description": (m.description if m else ""),
                     "steps": rows}]
        else:
            rows = [own(t) for t in fixed[key]]
            early = [r for r in rows if r["completes_on"] in ("documents_present", "kickoff_run")]
            mine[0]["steps"] = early + mine[0]["steps"]
            mine[-1]["steps"] = mine[-1]["steps"] + [r for r in rows if r not in early]
        mine[-1]["gate"], mine[-1]["gate_title"] = key, spec.gates[i].title
        stages += mine
    stages += [st for n, st in staged if n >= len(gates)]
    return {"summary": out.summary, "earns": out.earns.strip(), "stages": [{"gate": None, "gate_title": "", **st} for st in stages],
            "questions": [{"question": q.question.strip(), "why": q.why, "sources": sources(q.documents),
                           **tidy_options(q.options, q.recommended)}
                          for q in out.questions if q.question.strip()][:10],
            "assumptions": out.assumptions, "not_placed": out.not_placed, "moved": moved}


def apply(s: Session, project: Project, spec: PackSpec, job_id: str, replace: bool = False,
          actor: str = "director") -> Plan:
    """Turn the proposal into the draft plan. Nothing is locked, and a draft is replaced only when asked to."""
    j = get(s, project, job_id)
    _need(j, "draft_ready")
    if (old := latest_plan(s, project.id)) and old.status == "draft" and not replace:
        raise Conflict("This replaces your current draft plan and any edits in it. Confirm that first.")
    prop, items = j.effort["proposal"], _items(s, j)
    findings = s.exec(select(Finding).where(Finding.project_id == project.id, Finding.status == "open")).all()
    plan = Plan(project_id=project.id, version=replace_draft(s, project), source={})
    s.add(plan)
    s.flush()
    order, prev_gate, about, asked = 0, None, {}, {}

    def ask(key: str, question: str, why: str, x: dict[str, Any]) -> None:
        asked[key] = {"question": question, "why": why, "options": x.get("options") or [], "recommended": x.get("recommended")}

    def add(**kw: Any) -> None:
        nonlocal order
        order += 1
        s.add(PlanStep(plan_id=plan.id, order_index=order, **kw))

    for mi, st in enumerate(prop["stages"], 1):
        mk, keys = f"M{mi}", []
        gate_key = next((x["gate"] for x in prop["stages"][mi - 1:] if x["gate"]), None)
        add(key=mk, kind="milestone", title=st["title"], description=st["description"], gate_key=gate_key,
            depends_on=[prev_gate] if prev_gate else [], owner="pm_agent")
        setup = sum(x["completes_on"] in ("documents_present", "kickoff_run") for x in st["steps"])
        ask_at = min(setup + 1, len(st["steps"])) if mi == 1 else 0
        prev = ""
        for i, x in enumerate(st["steps"], 1):
            if i == ask_at:                             # everything only the director can settle, before the rest
                rows = finding_steps(findings, mk)
                for n, q in enumerate(prop["questions"], 1):
                    rows.append({"key": f"{mk}.Q{n}", "parent_key": mk, "kind": "step", "title": f"Decide: {q['question']}",
                                 "description": q["why"], "owner": "me", "priority": "high",
                                 "deliverables": ["Your answer, written into the plan"]})
                    about[f"{mk}.Q{n}"] = {"origin": "question", "sources": q["sources"], "generates": False}
                    ask(f"{mk}.Q{n}", q["question"], q["why"], q)
                for row in rows:
                    add(**row, gate_key=gate_key)
                    keys.append(row["key"])
            k = f"{mk}.{i}"
            text = x["description"] + (f"\n\nDone when: {x['done_when']}" if x["done_when"] else "")
            add(key=k, parent_key=mk, kind="step", title=x["title"], description=text.strip(),
                deliverables=x["deliverables"], owner=x["owner"], effort=x["effort"], approval=x["approval"],
                mandatory=x["mandatory"], priority=x["priority"], completes_on=x["completes_on"], gate_key=gate_key,
                depends_on=[prev] if prev else [prev_gate] if prev_gate else [])
            prev = k
            keys.append(k)
            about[k] = {"origin": x["origin"], "sources": x["sources"], "generates": x["generates"]}
            if x.get("asks"):
                ask(k, x["asks"], "", x)
        if st["gate"]:
            add(key=st["gate"], parent_key=mk, kind="gate", title=st["gate_title"], owner="me", approval="gate",
                mandatory=True, gate_key=st["gate"], depends_on=keys)
            prev_gate = st["gate"]
    e = j.effort
    chosen = e["directions"]["directions"][e["chosen"]] if (e["chosen"] or 0) >= 0 and e["chosen"] is not None else None
    plan.source = {"packs": project.packs, "steps": about, "questions": asked,
                   "built_from": {"job_id": j.id, "mode": e["mode"], "summary": prop["summary"], "earns": prop.get("earns", ""),
                                  "direction": chosen["title"] if chosen else "", "comment": e["comment"],
                                  "assumptions": prop["assumptions"], "not_placed": prop["not_placed"],
                                  "coverage": coverage(j, items), "not_picked": j.item_source["not_picked"]}}
    s.add(plan)
    j.status, j.finished_at, j.updated_at = "completed", utcnow(), utcnow()
    s.add(j)
    audit.record(s, project.id, actor, "plan.drafted", {"plan_id": plan.id, "version": plan.version, "steps": order,
                                                        "job_id": j.id})
    s.commit()
    return plan


# ------------------------------------------------------------------ runner
class _Stop(Exception):
    def __init__(self, status: str, error: str = ""):
        super().__init__(error or status)
        self.status, self.error = status, error


def _meter(s: Session, project_id: str, job: Job, key: str, usage: Any) -> None:
    job.spent = round(job.spent + usage.cost_usd, 6)
    s.add(BudgetEntry(project_id=project_id, action_id=f"plan:{job.id}:{key}:{uuid.uuid4().hex[:6]}", kind="llm",
                      amount=usage.cost_usd, note=f"plan build {usage.model} in={usage.input_tokens} "
                                                  f"out={usage.output_tokens}"))


class _Runner:
    """One background run. Holds a database session only for short reads and writes, never during a model call."""

    def __init__(self, db: Any, project_id: str, job_id: str, factory: Any):
        self.db, self.pid, self.jid, self.factory = db, project_id, job_id, factory

    def _check(self, s: Session, est: float, reserved: float = 0.0) -> str:
        """Before every call: still wanted, still allowed, still affordable. Returns the model to use."""
        job, st = s.get(Job, self.jid), brain_svc.status(s, s.get(Project, self.pid))
        if job.cancel_requested:
            raise _Stop("cancelled")
        if outbound.is_blocked():
            raise _Stop("interrupted", "Outside calls were blocked.")
        if not st["enabled"]:
            raise _Stop("interrupted", "The Brain was turned off.")
        if reserved + est > job.llm_cap - job.spent:
            raise _Stop("budget_stopped", "The next call could go over this build's spending cap.")
        if reserved + est > st["llm_remaining"]:
            raise _Stop("budget_stopped", "The next call could go over the project's Brain budget.")
        return st["model"]

    def one(self, key: str, system: str, user: str, schema: Any, max_tokens: int) -> Any:
        with self.db.write() as s:
            model = brain_svc.status(s, s.get(Project, self.pid))["model"]
            self._check(s, estimate_cost(model, len(system) + len(user), max_tokens))
        try:
            out, usage = self.factory(model).json(system, user, schema, effort="high", max_tokens=max_tokens)
            error = ""
        except LLMUnavailable as exc:
            raise _Stop("interrupted", str(exc)) from exc
        except Exception as exc:  # noqa: BLE001 - reported on the build; the director can continue it
            out, usage, error = None, getattr(exc, "usage", None), str(exc)[:400] or type(exc).__name__
        if usage:
            with self.db.write() as s:
                job = s.get(Job, self.jid)
                _meter(s, self.pid, job, key, usage)
                s.add(job)
                s.commit()
        if out is None:
            raise _Stop("interrupted", f"Claude's reply couldn't be used: {error}")
        return out

    def batch(self, phase: str, system: str, schema: Any, max_tokens: int, prompt: Callable[[Session, str], str]) -> None:
        """Run every pending item of a phase, a few at a time. A failed item is recorded and the rest carry on."""
        with self.db.write() as s:
            model = brain_svc.status(s, s.get(Project, self.pid))["model"]
            queue = [(i.id, i.key) for i in _items(s, s.get(Job, self.jid), phase) if i.status in ("pending", "skipped")]

        def work(user: str) -> tuple[Any, Any, str]:
            try:
                out, usage = self.factory(model).json(system, user, schema, effort="medium", max_tokens=max_tokens)
                return out, usage, ""
            except LLMUnavailable as exc:                # not this section's fault: it stays to be read
                return exc, None, ""
            except Exception as exc:  # noqa: BLE001
                return None, getattr(exc, "usage", None), str(exc)[:400] or type(exc).__name__

        stop: _Stop | None = None
        with ThreadPoolExecutor(max_workers=PARALLEL) as pool:
            futures: dict[Any, tuple[int, str, float]] = {}
            while queue or futures:
                while queue and len(futures) < PARALLEL and not stop:
                    item_id, key = queue[0]
                    try:
                        with self.db.write() as s:
                            user = prompt(s, key)
                            est = estimate_cost(model, len(system) + len(user), max_tokens)
                            self._check(s, est, sum(f[2] for f in futures.values()))
                    except _Stop as exc:
                        stop = exc
                        break
                    queue.pop(0)
                    futures[pool.submit(work, user)] = (item_id, key, est)
                if not futures:
                    break
                done, _ = wait(list(futures), return_when=FIRST_COMPLETED)
                for fut in done:
                    item_id, key, _est = futures.pop(fut)
                    out, usage, error = fut.result()
                    if isinstance(out, LLMUnavailable):
                        stop = _Stop("interrupted", str(out))
                        continue
                    with self.db.write() as s:
                        it, job = s.get(JobItem, item_id), s.get(Job, self.jid)
                        it.status, it.error, it.updated_at = ("failed" if error else "succeeded"), error, utcnow()
                        it.output = out.model_dump() if out else {}
                        if usage:
                            it.cost = usage.cost_usd
                            _meter(s, self.pid, job, key, usage)
                        job.updated_at = utcnow()
                        s.add(it)
                        s.add(job)
                        audit.record(s, self.pid, "subagent", "plan.build_read",
                                     {"job_id": self.jid, "label": it.label, "status": it.status})
                        s.commit()
        if stop:
            raise stop

    # -------------------------------------------------------------- stages
    def _stage(self, name: str, **changes: Any) -> None:
        with self.db.write() as s:
            job = s.get(Job, self.jid)
            _patch(job, stage=name, **changes)
            s.add(job)
            s.commit()

    def read(self) -> None:
        with self.db.write() as s:
            docs = {r["alias"]: r for r in s.get(Job, self.jid).item_source["docs"]}

        def prompt(s: Session, key: str) -> str:
            alias, part = key.split("#")
            r = docs[alias]
            return ai.section_prompt(alias, r["name"], int(part), len(r["sizes"]),
                                     split_sections(document_text(s, r["id"]))[int(part) - 1])

        self.batch("read", ai.READ_SYSTEM, ai.SectionNotes, NOTES_MAX, prompt)
        with self.db.write() as s:
            job = s.get(Job, self.jid)
            if any(i.status == "failed" for i in _items(s, job, "read")) and not job.effort["accept_unread"]:
                raise _Stop("read_review")
            for i in _items(s, job, "merge"):            # notes may have changed since an earlier attempt
                s.delete(i)
            s.commit()
        self._stage("merge")

    def _notes(self, s: Session) -> list[str]:
        """One block of notes per section, kept in document order."""
        job = s.get(Job, self.jid)
        by = {i.key: i.output for i in _items(s, job, "read") if i.status == "succeeded"}
        return [ai.notes_block([{"alias": r["alias"], "name": r["name"],
                                 "sections": [{"part": p, "parts": len(r["sizes"]), "output": by[k]}]}])
                for r in job.item_source["docs"] for p in range(1, len(r["sizes"]) + 1)
                if (k := _item_key(r["alias"], p)) in by]

    def merge(self) -> None:
        """Only when the notes are too long for one prompt: condense them in groups, keeping document ids."""
        with self.db.write() as s:
            blocks = self._notes(s)
            groups: list[str] = []
            if sum(map(len, blocks)) > NOTES_FIT:
                for b in blocks:
                    if groups and len(groups[-1]) + len(b) <= MERGE_GROUP:
                        groups[-1] += "\n" + b
                    else:
                        groups.append(b)
            job = s.get(Job, self.jid)
            have = {i.key: i for i in _items(s, job, "merge")}
            for n in range(1, len(groups) + 1):
                if f"C{n}" not in have:
                    s.add(JobItem(job_id=self.jid, key=f"C{n}", phase="merge", label=f"Combining notes {n} of {len(groups)}"))
                elif have[f"C{n}"].status == "failed":
                    have[f"C{n}"].status = "pending"
                    s.add(have[f"C{n}"])
            s.commit()
        if groups:
            self.batch("merge", ai.MERGE_SYSTEM, ai.MergedNotes, MERGE_MAX, lambda _s, key: groups[int(key[1:]) - 1])
            with self.db.write() as s:
                if bad := [i for i in _items(s, s.get(Job, self.jid), "merge") if i.status != "succeeded"]:
                    raise _Stop("interrupted", f"Combining the notes failed: {bad[0].error}")
        self._stage("write")

    def write(self) -> str:
        with self.db.write() as s:
            project, job = s.get(Project, self.pid), s.get(Job, self.jid)
            e, src, spec = job.effort, job.item_source, psvc.spec_for(s, project)
            merged = [i.output for i in _items(s, job, "merge")]
            notes = ai.merged_block(merged) if merged else "\n".join(self._notes(s)) or ai.notes_block([])
            wants = any(i.output.get("owner_wants") for i in _items(s, job, "read"))
            known = [f.text for f in s.exec(select(Finding).where(
                Finding.project_id == self.pid, Finding.status == "open",
                Finding.kind.in_(("contradiction", "missing_input")))) if not f.detail.get("outdated")]
            decided = decisions(s, project, latest_plan(s, self.pid))
            name, today = project.name, utcnow().date().isoformat()
            ids = {r["alias"]: r["id"] for r in src["docs"]}
            if src.get("plan_doc_id"):
                ids["PLAN"] = src["plan_doc_id"]
        if _may_need_directions(job) and (e["mode"] == "research" or not wants):
            out = self.one("directions", ai.DIRECTIONS_SYSTEM, ai.directions_prompt(name, today, e["answers"], notes, decided),
                           ai.Directions, DIRECTIONS_MAX)
            if not out.directions:
                raise _Stop("interrupted", "Claude suggested no directions. Try again, or say what you want.")
            real = lambda xs: list(dict.fromkeys(ids[x] for x in xs if x in ids))  # noqa: E731
            found = out.model_dump()
            found["directions"] = found["directions"][:3]
            for d in found["directions"] + found["dated"]:
                d["sources"] = real(d.pop("documents"))
            for d in found["disagreements"]:
                d["positions"] = [{"source": ids[p["document"]], "says": p["says"]} for p in d["positions"]
                                  if p["document"] in ids]
            found["disagreements"] = [d for d in found["disagreements"] if len(d["positions"]) > 1]
            found["recommended"] = min(max(found["recommended"], 0), len(found["directions"]) - 1)
            self._stage("write", directions=found, fell_back=e["mode"] == "documents")
            return "directions_ready"
        pick = e["directions"]["directions"][e["chosen"]] if e["chosen"] is not None and e["chosen"] >= 0 else None
        out = self.one("draft", ai.DRAFT_SYSTEM,
                       ai.draft_prompt(name, today, e["answers"], _checkpoints(spec), notes, pick, e["comment"],
                                       src.get("plan_text", ""), known, decided), ai.PlanProposal, DRAFT_MAX)
        if not any(st.steps for st in out.stages):
            raise _Stop("interrupted", "Claude returned a plan with no steps. Try again.")
        self._stage("write", proposal=assemble(spec, out, ids))
        return "draft_ready"

    def run(self) -> None:
        error = ""
        try:
            with self.db.write() as s:
                stage = s.get(Job, self.jid).effort["stage"]
            if stage == "read":
                self.read()
            if stage in ("read", "merge"):
                self.merge()
            status = self.write()
        except _Stop as exc:
            status, error = exc.status, exc.error
        with self.db.write() as s:
            job = s.get(Job, self.jid)
            if job.cancel_requested:
                status, error = "cancelled", ""
            job.status, job.error, job.updated_at = status, error, utcnow()
            job.finished_at = utcnow() if status == "cancelled" else None
            s.add(job)
            audit.record(s, self.pid, "system", "plan.build_paused", {"job_id": self.jid, "status": status,
                                                                      "spent": job.spent})
            s.commit()


def run_safe(db: Any, project_id: str, job_id: str, factory: Any) -> None:
    """Thread entry point: an unexpected error pauses the build with a message instead of leaving it running."""
    try:
        _Runner(db, project_id, job_id, factory).run()
    except Exception as exc:  # noqa: BLE001
        with db.write() as s:
            job = s.get(Job, job_id)
            if job and job.status == RUNNING:
                job.status, job.error, job.updated_at = "interrupted", f"Something went wrong: {str(exc)[:400]}", utcnow()
                s.add(job)
                audit.record(s, project_id, "system", "plan.build_paused", {"job_id": job_id, "status": "interrupted"})
                s.commit()
