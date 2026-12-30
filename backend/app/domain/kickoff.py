"""Kickoff protocol: Inventory & Map -> Synthesize & Reconcile (pack-driven, offline).

Produces findings (goal, constraint, tool, contradiction, deprecated, missing_input)
that the director resolves or dismisses. Re-running keeps every finding the
director already resolved or dismissed and refreshes only the open ones.
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from sqlmodel import Session, select

from ..db.tables import Connector, Document, Finding, Project, utcnow
from . import audit, context
from .effort import EffortRequest, advise
from .errors import Invalid, NotFound
from .ingestion import document_text
from .packs import PackSpec
from .rules import evaluate

GOAL_RX = re.compile(r"\b(goal|objective|deliverable|we want|aim is|mission|success criteria)\b", re.I)
CONSTRAINT_RX = re.compile(r"\b(never|must|always|do not|don't|non-negotiable|required|mandatory|shall)\b", re.I)
LONG_DOC_WORDS, ULTRACODE_DOC_THRESHOLD = 1500, 10


def _sentences(text: str) -> list[str]:
    text = re.sub(r"(?m)^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$", r"\1.", text)   # markdown headings end a sentence
    flat = re.sub(r"\s+", " ", text)
    return [x.strip() for x in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", flat) if 20 <= len(x.strip()) <= 400]


def run(s: Session, project: Project, spec: PackSpec, actor: str = "pm_agent", llm_factory=None) -> dict[str, Any]:
    docs = s.exec(select(Document).where(Document.project_id == project.id)).all()
    goals: dict[str, set] = defaultdict(set)
    cons: dict[str, set] = defaultdict(set)
    tools: dict[str, set] = defaultdict(set)
    depr: dict[str, set] = defaultdict(set)
    facts: dict[str, dict[str, set]] = defaultdict(dict)
    tool_names = list(spec.known_tools) + [c.name for c in s.exec(
        select(Connector).where(Connector.project_id == project.id)) if c.kind != "dryrun"]

    for d in docs:
        text = document_text(s, d.id)
        if not text:
            continue
        for sent in _sentences(text):
            if GOAL_RX.search(sent):
                goals[sent[:300]].add(d.id)
            if CONSTRAINT_RX.search(sent):
                cons[sent[:300]].add(d.id)
            for dep in spec.deprecated:
                if any(re.search(p, sent, re.I) for p in dep.patterns):
                    depr[f"{dep.name}: {sent[:240]}"].add(d.id)
        for t in tool_names:
            if re.search(rf"\b{re.escape(t)}\b", text, re.I):
                tools[t].add(d.id)
        for topic in spec.contradiction_topics:
            vals = {"-".join(g for g in m.groups() if g) for m in re.finditer(topic.pattern, text, re.I)}
            if vals:
                facts[topic.topic][d.id] = vals

    rank = lambda b: sorted(b.items(), key=lambda kv: (-len(kv[1]), kv[0]))  # noqa: E731
    fresh: list[Finding] = []
    for t, src in rank(goals)[:12]:
        fresh.append(Finding(project_id=project.id, kind="goal", text=t, source_doc_ids=sorted(src)))
    for t, src in rank(cons)[:15]:
        fresh.append(Finding(project_id=project.id, kind="constraint", text=t, source_doc_ids=sorted(src)))
    for t, src in rank(tools):
        fresh.append(Finding(project_id=project.id, kind="tool", text=t, source_doc_ids=sorted(src)))
    for t, src in rank(depr)[:12]:
        name = t.split(":")[0]
        dep = next(x for x in spec.deprecated if x.name == name)
        fresh.append(Finding(project_id=project.id, kind="deprecated", text=t, source_doc_ids=sorted(src),
                             detail={"note": dep.note, "replacement": dep.replacement}))
    for topic, per_doc in facts.items():
        distinct = {v for vs in per_doc.values() for v in vs}
        if len(per_doc) >= 2 and len(distinct) > 1:
            fresh.append(Finding(project_id=project.id, kind="contradiction",
                                 text=f"{topic}: documents disagree ({', '.join(sorted(distinct))})",
                                 detail={"topic": topic, "values": {k: sorted(v) for k, v in per_doc.items()}},
                                 source_doc_ids=sorted(per_doc)))
    ctx = context.build(s, project, spec)
    for ri in spec.required_inputs:
        if not evaluate(ri.satisfied_when, ctx):
            fresh.append(Finding(project_id=project.id, kind="missing_input", text=ri.label, detail={"key": ri.key}))

    existing = s.exec(select(Finding).where(Finding.project_id == project.id)).all()
    offered = {(f.kind, f.text): {k: f.detail[k] for k in ("options", "recommended") if k in f.detail} for f in existing}
    settled = {(f.kind, f.text) for f in existing if f.status != "open"}
    for f in existing:
        if f.status == "open":
            s.delete(f)
    s.flush()
    kept = [f for f in fresh if (f.kind, f.text) not in settled]
    for f in kept:
        f.detail = {**f.detail, **offered.get((f.kind, f.text), {})}      # suggested answers already paid for
        s.add(f)

    mode = next((m for m in spec.modes if evaluate(m.when, ctx)), None)
    long_count = sum(1 for d in docs if d.word_count >= LONG_DOC_WORDS)
    effort = advise(EffortRequest(kind="doc_reconciliation", doc_count=long_count,
                                  description="cross-check every kickoff document for requirements, contradictions "
                                              "and deprecated APIs (read-and-reconcile only)"))
    summary = {
        "at": utcnow().isoformat(), "documents": len(docs),
        "roles": ctx["documents"]["roles"],
        "counts": {k: sum(1 for f in kept if f.kind == k) for k in
                   ("goal", "constraint", "tool", "contradiction", "deprecated", "missing_input")},
        "mode": {"id": mode.id, "label": mode.label, "note": mode.note} if mode else None,
        "ultracode_recommended": long_count >= ULTRACODE_DOC_THRESHOLD,
        "effort": effort.model_dump(),
    }
    # Store a copy: `summary` is extended below, and an in-place edit of the stored dict would make the
    # JSON column compare equal to itself and silently skip the write (expire_on_commit=False).
    project.settings = {**project.settings, "kickoff": dict(summary)}
    s.add(project)
    audit.record(s, project.id, actor, "kickoff.reconciled", {"counts": summary["counts"], "mode": summary["mode"]})
    s.commit()
    if llm_factory is not None and project.settings.get("brain_enabled"):
        from . import brain
        from .errors import DomainError
        try:
            summary["brain"] = brain.kickoff_pass(s, project, llm_factory)
        except DomainError as exc:
            summary["brain"] = {"status": "error", "message": exc.message}
        opened = s.exec(select(Finding).where(Finding.project_id == project.id, Finding.status == "open")).all()
        summary["counts"] = {k: sum(1 for f in opened if f.kind == k) for k in
                             ("goal", "constraint", "tool", "contradiction", "deprecated", "missing_input",
                              "risk", "question")}
        project.settings = {**project.settings, "kickoff": summary}
        s.add(project)
        s.commit()
    return summary


def resolve(s: Session, project: Project, finding_id: str, status: str, resolution: str,
            actor: str = "director") -> Finding:
    if status not in ("resolved", "dismissed", "open"):
        raise Invalid("status must be resolved, dismissed or open.")
    f = s.get(Finding, finding_id)
    if f is None or f.project_id != project.id:
        raise NotFound(f"No finding {finding_id}.")
    if status != "open" and f.kind in ("contradiction", "missing_input") and not resolution.strip():
        raise Invalid("Say how it was resolved (or why it is dismissed).")
    f.status, f.resolution, f.updated_at = status, resolution, utcnow()
    s.add(f)
    audit.record(s, project.id, actor, f"finding.{status}", {"finding_id": f.id, "kind": f.kind,
                                                              "resolution": resolution})
    s.commit()
    return f
