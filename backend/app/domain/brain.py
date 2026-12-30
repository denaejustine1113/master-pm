"""Brain service: opt-in (typed YES), metered against an LLM budget, audited, advisory only."""
from __future__ import annotations

import os
import uuid
from typing import Any, Callable

from sqlmodel import Session, func, select

from .. import outbound
from ..agents import brain as tasks
from ..agents import catalog
from ..agents.llm import DEFAULT_MODEL, LLMClient, LLMRefusal, LLMUnavailable, Usage, estimate_cost
from ..db.tables import BudgetEntry, Document, Finding, Project
from . import audit
from .errors import ConfirmationRequired, Conflict, Invalid
from .ingestion import document_text

LLMFactory = Callable[[str], LLMClient]
CONFIRM = "YES"


def spent(s: Session, project_id: str) -> float:
    return round(float(s.exec(select(func.coalesce(func.sum(BudgetEntry.amount), 0.0)).where(
        BudgetEntry.project_id == project_id, BudgetEntry.kind == "llm")).one()), 10)


def status(s: Session, project: Project) -> dict[str, Any]:
    st = project.settings
    calls = s.exec(select(func.count()).select_from(BudgetEntry).where(
        BudgetEntry.project_id == project.id, BudgetEntry.kind == "llm")).one()
    budget = float(st.get("llm_budget", 0) or 0)
    used = spent(s, project.id)
    model, models, start_on = st.get("brain_model") or DEFAULT_MODEL, catalog.usable(), catalog.default_model()
    newer = catalog.upgrade_for(model)
    return {"enabled": bool(st.get("brain_enabled")), "model": model, "connected": catalog.connected(),
            "key_command": os.environ.get("PM_KEY_COMMAND", ""),
            "llm_budget": budget, "llm_spent": used, "llm_remaining": round(budget - used, 10), "calls": calls,
            "fallbacks": "server-side refusal fallback enabled (fallbacks=default)",
            "models": [_model_out(m, start_on) for m in models.values()], "models_source": catalog.source(),
            "model_available": model in models, "upgrade": _model_out(newer, start_on) if newer else None}


def _model_out(m: catalog.Model, start_on: str) -> dict[str, Any]:
    long = {"from_tokens": m.long_from, "input_per_mtok": m.long_input, "output_per_mtok": m.long_output}
    return {"id": m.id, "input_per_mtok": m.input, "output_per_mtok": m.output, "default": m.id == start_on,
            "long_prompt": long if m.long_from else None}


def enable(s: Session, project: Project, enabled: bool, confirmation: str = "", llm_budget: float | None = None,
           model: str | None = None, actor: str = "director") -> dict[str, Any]:
    if actor != "director":
        raise Conflict("Only the director turns the brain on or off.")
    st = dict(project.settings)
    if model is not None:
        if model not in catalog.usable():
            raise Invalid(f"{model} isn't available; choose one of {', '.join(catalog.usable())}.")
        st["brain_model"] = model
    if llm_budget is not None:
        if llm_budget < 0:
            raise Invalid("llm_budget must be >= 0.")
        st["llm_budget"] = float(llm_budget)
    if enabled:
        if confirmation.strip() != CONFIRM:
            raise ConfirmationRequired("Turning on the brain allows metered LLM calls up to the LLM budget. "
                                       'Type YES to enable it.')
        if float(st.get("llm_budget", 0) or 0) <= 0:
            raise Invalid("Set an llm_budget above 0 before enabling the brain.")
    st["brain_enabled"] = bool(enabled)
    project.settings = st
    s.add(project)
    audit.record(s, project.id, actor, "brain.enabled" if enabled else "brain.disabled",
                 {"model": st.get("brain_model"), "llm_budget": st.get("llm_budget")})
    s.commit()
    return status(s, project)


def _meter(s: Session, project: Project, purpose: str, usage: Usage | None) -> None:
    if usage is None:
        return
    s.add(BudgetEntry(project_id=project.id, action_id=f"llm:{purpose}:{uuid.uuid4().hex[:8]}", kind="llm",
                      amount=usage.cost_usd, currency="USD",
                      note=f"{usage.model} in={usage.input_tokens} out={usage.output_tokens} "
                           f"cache_r={usage.cache_read_tokens} cache_w={usage.cache_write_tokens}"))


def _call(s: Session, project: Project, factory: LLMFactory, purpose: str, kind: str, system: str, user: str,
          schema=None, effort: str = "high", max_tokens: int = 16000):
    st = status(s, project)
    if not st["enabled"]:
        raise Conflict("The brain is off for this project.")
    if outbound.is_blocked():
        raise Conflict("Outbound calls are switched off server-wide; the brain made no call.")
    est = estimate_cost(st["model"], len(system) + len(user), max_tokens)
    if est > st["llm_remaining"]:
        raise Conflict(f"This call could cost up to ${est:.4f}; only ${st['llm_remaining']:.4f} of the LLM budget "
                       "remains. Raise llm_budget to continue.")
    try:
        client = factory(st["model"])
        if kind == "json":
            out, usage = client.json(system, user, schema, effort=effort, max_tokens=max_tokens)
        else:
            out, usage = client.text(system, user, effort=effort, max_tokens=max_tokens)
    except LLMRefusal as exc:
        _meter(s, project, purpose, exc.usage)           # a declined or unusable reply can still be billed
        audit.record(s, project.id, "pm_agent", "llm.refused", {"purpose": purpose, "reason": str(exc)[:300]})
        s.commit()
        raise Conflict(f"The model declined: {exc}") from exc
    except Exception as exc:  # network/auth/etc.
        _meter(s, project, purpose, getattr(exc, "usage", None))
        audit.record(s, project.id, "pm_agent", "llm.failed", {"purpose": purpose, "error": str(exc)[:300]})
        s.commit()
        raise Conflict(str(exc) if isinstance(exc, LLMUnavailable) else f"LLM call failed: {str(exc)[:300]}") from exc
    _meter(s, project, purpose, usage)
    audit.record(s, project.id, "pm_agent", "llm.call",
                 {"purpose": purpose, "model": usage.model, "input_tokens": usage.input_tokens,
                  "output_tokens": usage.output_tokens, "cost_usd": usage.cost_usd})
    s.commit()
    return out, usage


def kickoff_pass(s: Session, project: Project, factory: LLMFactory) -> dict[str, Any]:
    """Brain reads the documents and proposes findings; only validated items are kept."""
    docs = s.exec(select(Document).where(Document.project_id == project.id)).all()
    payload = [{"id": d.id, "name": d.filename, "role": d.role, "text": document_text(s, d.id)} for d in docs]
    payload = [p for p in payload if p["text"].strip()]
    if not payload:
        return {"status": "skipped", "reason": "no text documents"}
    existing = s.exec(select(Finding).where(Finding.project_id == project.id)).all()
    seen = {f.text.strip().lower() for f in existing}
    out, usage = _call(s, project, factory, "kickoff", "json", tasks.KICKOFF_SYSTEM,
                       tasks.kickoff_prompt(payload, [f"{f.kind}: {f.text}" for f in existing if not f.detail.get("outdated")]),
                       schema=tasks.KickoffSynthesis, effort="high")
    ids = {d.id for d in docs}
    added: dict[str, int] = {}

    def add(kind: str, text: str, sources: list[str], detail: dict[str, Any] | None = None) -> None:
        text = text.strip()[:400]
        if not text or text.lower() in seen:
            return
        seen.add(text.lower())
        s.add(Finding(project_id=project.id, kind=kind, text=text, source_doc_ids=[x for x in sources if x in ids],
                      detail={"source": "brain", **(detail or {})}))
        added[kind] = added.get(kind, 0) + 1

    for g in out.goals:
        add("goal", g.text, g.source_doc_ids)
    for c in out.constraints:
        add("constraint", c.text, c.source_doc_ids)
    for r in out.risks:
        add("risk", r.text, r.source_doc_ids)
    for q in out.open_questions:
        add("question", q, [])
    for m in out.missing_inputs:
        add("missing_input", m.label, [], {"why": m.why, **tasks.tidy_options(m.options, m.recommended)})
    for c in out.contradictions:
        vals = [v for v in c.values if v.doc_id in ids]
        if len({v.doc_id for v in vals}) >= 2 and len({v.value.strip().lower() for v in vals}) >= 2:
            add("contradiction", f"{c.topic}: documents disagree ({', '.join(v.value for v in vals)})",
                [v.doc_id for v in vals],
                {"topic": c.topic, "values": {v.doc_id: [v.value] for v in vals},
                 "quotes": {v.doc_id: v.quote[:300] for v in vals}, "why": c.why_it_matters})
    s.commit()
    return {"status": "ok", "summary": out.summary[:2000], "added": added, "cost_usd": usage.cost_usd,
            "model": usage.model, **tasks.kickoff_unread(payload)}


# Excerpts per turn: configurable, but clamped so a setting can never quietly multiply the spend.
RETRIEVAL_K_MAX, RETRIEVAL_CHARS_MAX = 12, 20_000


def retrieval_limits() -> tuple[int, int]:
    k = int(os.environ.get("PM_RETRIEVAL_K", "6") or 0)
    chars = int(os.environ.get("PM_RETRIEVAL_MAX_CHARS", "6000") or 0)
    return max(0, min(k, RETRIEVAL_K_MAX)), max(0, min(chars, RETRIEVAL_CHARS_MAX))


def turn_prose(s: Session, project: Project, factory: LLMFactory, turn: dict[str, Any], message: str,
               changeable: dict[str, Any] | None = None) -> dict[str, Any]:
    from .ingestion import retrieve
    k, cap = retrieval_limits()
    ctx = retrieve(s, project.id, f"{message} {turn['action'].get('title', '')}", k, cap)
    out, usage = _call(s, project, factory, "turn", "json", tasks.TURN_SYSTEM,
                       tasks.turn_prompt(turn, message, ctx["excerpts"], changeable),
                       schema=tasks.TurnProse, effort="medium", max_tokens=4000)
    return {"reply": out.reply[:3000], "reasoning": out.reasoning[:2000], "cost_usd": usage.cost_usd,
            "context": ctx, "changes": out.changes}
