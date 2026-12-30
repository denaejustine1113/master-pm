"""Questions only the director can answer, each with suggested answers to pick from.

They come from two places and are shown as one list:
* the plan: `plan.source["questions"]`, step key -> question, options and the director's answer
* the files: open findings (missing inputs, contradictions, open questions), options in `finding.detail`

Suggestions arrive with the plan or the reading of the files, which already ask Claude. For anything without them, `suggest`
makes one metered call. An answer finishes its step, and `plan.decisions` passes it on to instructions, building and the chat.
"""
from __future__ import annotations

from typing import Any

from sqlmodel import Session, select

from ..agents import questions as ai
from ..agents.brain import tidy_options
from ..agents.llm import estimate_cost
from ..db.tables import Document, Finding, Job, Plan, PlanStep, Project, StateDoc
from . import assignments, audit, brain as brain_svc, kickoff
from .errors import Conflict, Invalid, NotFound
from .ingestion import retrieve
from .plan import SETTLED, decisions

FROM_FILES = ("missing_input", "contradiction", "question")
MAX_ANSWER, MAX_ITEMS, MAX_ITEM = 2_000, 20, 1_200           # characters, questions in one call, characters
EXCERPTS, EXCERPT_CHARS = 3, 3_000                            # from the files, for each question
OUT_BASE, OUT_EACH = 3_000, 600                               # output tokens


def _stored(plan: Plan | None) -> dict[str, dict[str, Any]]:
    return (plan.source.get("questions") or {}) if plan else {}


def _put(s: Session, plan: Plan, key: str, **changes: Any) -> None:
    """One JSON column: always replaced, never edited in place."""
    now = _stored(plan)
    plan.source = {**plan.source, "questions": {**now, key: {**now.get(key, {}), **changes}}}
    s.add(plan)


def _finding_of(st: PlanStep) -> str:
    return st.notes.removeprefix("finding ") if st.notes.startswith("finding ") else ""


def _maybe(p: assignments._Plan) -> list[PlanStep]:
    """The director's own open steps nobody has looked at yet: each may be a decision or just work."""
    known = _stored(p.plan)
    return [x for x in p.steps if x.owner == "me" and p.status[x.key] not in SETTLED and x.key not in known
            and not x.completes_on and not x.mandatory and not _finding_of(x) and not p.must_generate(x)
            and not any(d.startswith("state:") for d in x.deliverables)]


def _from_files(s: Session, project: Project, p: assignments._Plan) -> list[dict[str, Any]]:
    step = {_finding_of(x): x.key for x in p.steps if _finding_of(x)}
    names = {d.id: d.filename for d in s.exec(select(Document).where(Document.project_id == project.id))}
    rows = s.exec(select(Finding).where(Finding.project_id == project.id, Finding.kind.in_(FROM_FILES), Finding.status != "dismissed")
                  .order_by(Finding.created_at)).all()
    out = []
    for f in sorted(rows, key=lambda f: FROM_FILES.index(f.kind)):
        options, recommended = f.detail.get("options") or [], f.detail.get("recommended")
        if f.kind == "contradiction":                    # the files already hold the choices
            options = [{"answer": f"Use {', '.join(v)} from {names.get(d, 'a deleted file')}.", "why": ""}
                       for d, v in (f.detail.get("values") or {}).items()]
        out.append({"id": f"finding:{f.id}", "kind": f.kind, "step_key": step.get(f.id, ""), "question": f.text,
                    "why": f.detail.get("why", ""), "options": options, "recommended": recommended,
                    "answer": f.resolution if f.status == "resolved" else "", "answered": f.status == "resolved"})
    return out


def rows(s: Session, project: Project, p: assignments._Plan | None = None) -> list[dict[str, Any]]:
    p = p or assignments._Plan(s, project)
    out, known = _from_files(s, project, p), _stored(p.plan)
    for st in p.steps:
        q = known.get(st.key) or {}
        answer = q.get("answer", "")
        if not q.get("question") or (p.status[st.key] in SETTLED and not answer):
            continue
        out.append({"id": f"step:{st.key}", "kind": "step", "step_key": st.key, "question": q["question"], "why": q.get("why", ""),
                    "options": q.get("options") or [], "recommended": q.get("recommended"), "answer": answer, "answered": bool(answer)})
    return out


def waiting(s: Session, project: Project, p: assignments._Plan | None = None) -> int:
    """Questions the plan is waiting on. An open question somebody's file asks is worth answering, but holds nothing up."""
    return sum(not x["answered"] and x["kind"] != "question" for x in rows(s, project, p))


def _estimate(model: str, n: int) -> float:
    each = MAX_ITEM + EXCERPTS * 1_500
    return estimate_cost(model, len(ai.SYSTEM) + 26_000 + n * each, OUT_BASE + n * OUT_EACH)


def view(s: Session, project: Project) -> dict[str, Any]:
    p, st = assignments._Plan(s, project), brain_svc.status(s, project)
    one, two = _estimate(st["model"], 1), _estimate(st["model"], 2)
    return {"questions": rows(s, project, p), "maybe": [f"step:{x.key}" for x in _maybe(p)], "max_items": MAX_ITEMS,
            "suggest_cost": {"base": round(2 * one - two, 6), "per_question": round(two - one, 6)},
            "brain_enabled": st["enabled"], "llm_remaining": st["llm_remaining"]}


# ------------------------------------------------------------------ the director's answer
def answer(s: Session, project: Project, qid: str, text: str, actor: str = "director") -> None:
    """Save an answer and finish the step it belongs to. An empty answer opens the question again."""
    text = text.strip()
    if len(text) > MAX_ANSWER:
        raise Invalid(f"Keep an answer under {MAX_ANSWER:,} characters.")
    kind, _, ref = qid.partition(":")
    if kind == "finding":
        kickoff.resolve(s, project, ref, "resolved" if text else "open", text, actor)
        return
    p = assignments._Plan(s, project)
    if kind != "step" or not (_stored(p.plan).get(ref) or {}).get("question"):
        raise NotFound("That question isn't in the plan any more.")
    st = p.step(ref)
    want = "done" if text else "todo"
    if p.locked and st.status != want:
        assignments.set_progress(s, project, ref, want, actor=actor)      # keeps its rules: drift, passed checkpoints
    st.status = want
    s.add(st)
    _put(s, p.plan, ref, answer=text)
    audit.record(s, project.id, actor, "question.answered" if text else "question.reopened", {"step": ref, "answer": text[:500]})
    s.commit()


# ------------------------------------------------------------------ asking Claude for suggestions
def _item(x: dict[str, Any]) -> dict[str, str]:
    return {"ref": x["id"], "kind": "question", "text": f"{x['question']}\n{x['why']}".strip()[:MAX_ITEM]}


def suggest(s: Session, project: Project, factory: Any, ids: list[str] | None = None) -> None:
    """One metered call for up to MAX_ITEMS questions that have nothing to pick from. Answers nothing by itself."""
    p = assignments._Plan(s, project)
    todo = [_item(x) for x in rows(s, project, p) if not x["answered"] and not x["options"]]
    todo += [{"ref": f"step:{x.key}", "kind": "step", "text": f"{x.title}\n{x.description}".strip()[:MAX_ITEM]} for x in _maybe(p)]
    todo = [x for x in todo if ids is None or x["ref"] in ids][:MAX_ITEMS]
    if not todo:
        raise Conflict("Every question already has suggestions.")
    excerpts: dict[Any, dict[str, Any]] = {}
    for n, x in enumerate(todo, 1):
        x["id"] = f"Q{n}"
        for e in retrieve(s, project.id, x["text"], EXCERPTS, EXCERPT_CHARS)["excerpts"]:
            excerpts.setdefault(e["chunk_id"], e)
    built = (p.plan.source.get("built_from") or {}) if p.plan else {}
    job = s.get(Job, built.get("job_id") or "")
    about = {**{k: built.get(k) for k in ("summary", "direction", "earns") if built.get(k)}, "description": project.description,
             "facts": {d.name: d.data for d in s.exec(select(StateDoc).where(StateDoc.project_id == project.id))}}
    user = ai.prompt(project.name, (job.effort.get("answers") or {}) if job else {}, about, decisions(s, project, p.plan), todo,
                     list(excerpts.values()))
    s.commit()                                           # never hold the project's lock during the call
    out, _ = brain_svc._call(s, project, factory, "answers", "json", ai.SYSTEM, user, schema=ai.Answers, effort="medium",
                             max_tokens=OUT_BASE + len(todo) * OUT_EACH)
    s.expire_all()                                       # the plan may have changed while Claude was thinking
    p = assignments._Plan(s, project)
    by, live = {x["id"]: x for x in todo}, {x.key for x in p.steps}
    for r in out.items:
        x = by.pop(r.id, None)
        if x is None:
            continue
        kind, _, ref = x["ref"].partition(":")
        found = tidy_options(r.options, r.recommended)
        if kind == "finding":
            f = s.get(Finding, ref)
            if f and found["options"]:
                f.detail = {**f.detail, **found}
                s.add(f)
        elif ref in live:
            old = _stored(p.plan).get(ref) or {}
            if x["kind"] == "question" and found["options"]:
                _put(s, p.plan, ref, **found)
            elif x["kind"] == "step" and not old.get("question"):          # an empty question: looked at, and it's work
                _put(s, p.plan, ref, **found, question=r.question.strip()[:500] if found["options"] else "", why="")
    audit.record(s, project.id, "pm_agent", "question.suggested", {"asked": len(todo), "answered": len(todo) - len(by)})
    s.commit()
