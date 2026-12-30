"""Build it: the stage where the project's work comes to life, whatever it is.

    make each part -> join them -> try the whole thing -> turn it on (typed YES)

* A part is made somewhere else. The director copies its instructions out and pastes back what was made.
* The instructions make final work, so they are held until every checkpoint is passed.
* A part works only when every test passed on its newest version and the director said it's good.
* Any change to a part takes back its approval, its joins and every earlier tryout, and turns the whole thing off again.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlmodel import Session, select

from ..agents import stages as ai
from ..agents.llm import estimate_cost
from ..db.tables import Approval, Build, BuildPart, Finding, Gate, Project, StateDoc, new_id, utcnow
from . import assignments, audit, brain as brain_svc
from .auth import approval_fields
from .context import latest_plan
from .errors import ConfirmationRequired, Conflict, Invalid, NotFound
from .plan import decisions

CONFIRM = "YES"
ANSWERS = ("go", "ask", "never")
MAX_NAME, MAX_TEXT, MAX_REPORT, MAX_TESTS, MAX_PARTS, MAX_RULES, KEEP_WORK = 120, 4_000, 60_000, 20, 40, 40, 30
PARTS_MAX, CHECK_MAX = 6_000, 4_000                  # output tokens
FIRST_RULES = [("Come up with ideas and drafts", "go"), ("Publish, post or send anything", "ask"), ("Spend money", "ask"),
               ("Change something that's already decided", "never"), ("Delete anything", "never")]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def text_of(value: Any, what: str, limit: int = MAX_TEXT, required: bool = True) -> str:
    out = str(value or "").strip()
    if required and not out:
        raise Invalid(f"{what} can't be empty.")
    if len(out) > limit:
        raise Invalid(f"{what} is longer than {limit:,} characters.")
    return out


# ------------------------------------------------------------------ reading
def parts_of(s: Session, project_id: str) -> list[BuildPart]:
    return s.exec(select(BuildPart).where(BuildPart.project_id == project_id, BuildPart.removed == False)  # noqa: E712
                  .order_by(BuildPart.order_index, BuildPart.created_at)).all()


def find(s: Session, project: Project, key: str) -> BuildPart:
    p = next((x for x in parts_of(s, project.id) if x.key == key), None)
    if p is None:
        raise NotFound(f"No part {key}.")
    return p


def _build(s: Session, project: Project) -> Build:
    return s.get(Build, project.id) or Build(project_id=project.id, rules=first_rules(s, project))


def first_rules(s: Session, project: Project) -> list[dict[str, str]]:
    """Safe rules to start from, plus every limit the director gave when the plan was built."""
    limits = assignments._limits(s, p) if (p := assignments._Plan(s, project)).plan else []
    return [{"id": f"r{i}", "text": t, "answer": a} for i, (t, a) in enumerate([*FIRST_RULES, *[(x, "never") for x in limits]], 1)]


def rule_lines(rules: list[dict[str, str]]) -> list[str]:
    say = {"go": "You may do this without asking", "ask": "Ask me first", "never": "Never"}
    return [f"{r['text']}: {say[r['answer']]}." for r in rules]


def facts(s: Session, project: Project) -> dict[str, Any]:
    """What the project goes by: its state documents, and the rules found in the director's files."""
    docs = {d.name: d.data for d in s.exec(select(StateDoc).where(StateDoc.project_id == project.id))}
    found = s.exec(select(Finding).where(Finding.project_id == project.id, Finding.kind == "constraint",
                                         Finding.status != "dismissed").order_by(Finding.created_at)).all()
    return {**docs, "decisions": decisions(s, project, latest_plan(s, project.id)), "rules_from_files": [f.text for f in found[:30]]}


def waiting_gates(s: Session, project: Project) -> list[str]:
    return [g.title for g in s.exec(select(Gate).where(Gate.project_id == project.id).order_by(Gate.order_index)) if not g.passed_at]


def status_of(p: BuildPart, by: dict[str, BuildPart]) -> str:
    """waiting | to_make | needs_tests | failed | testing | look | works"""
    if not p.work:
        return "waiting" if any(not by[k].approved_at for k in p.needs if k in by) else "to_make"
    if p.approved_at:
        return "works"
    results = [t["result"] for t in p.tests]
    if not results:
        return "needs_tests"
    return "failed" if "failed" in results else "look" if all(r == "passed" for r in results) else "testing"


def is_joined(p: BuildPart) -> bool:
    return bool(p.approved_at and (p.joined_at or not p.needs))


def tried(b: Build | None, parts: list[BuildPart]) -> bool:
    """The newest tryout of the whole thing, exactly as it is now, worked."""
    now = {p.key: p.revision for p in parts}
    last = next((t for t in reversed(b.tryouts if b else []) if t["parts"] == now), None)
    return bool(last and last["worked"])


def phase(b: Build | None, parts: list[BuildPart]) -> str:
    """none | make | join | try | turn_on | on"""
    if not parts:
        return "none"
    if any(not p.approved_at for p in parts):
        return "make"
    if any(not is_joined(p) for p in parts):
        return "join"
    if not tried(b, parts):
        return "try"
    return "on" if b and b.turned_on_at else "turn_on"


def instructions(project: Project, p: BuildPart, by: dict[str, BuildPart], rules: list[dict[str, str]]) -> str:
    """What the director pastes into the tool that makes this part."""
    def bullets(xs: list[str]) -> str:
        return "\n".join(f"- {x}" for x in xs)

    needs = [f"{by[k].name}: {by[k].purpose}" for k in p.needs if k in by]
    users = [f"{x.name}: {x.purpose}" for x in by.values() if p.key in x.needs]
    out = ["You are making one part of a larger project. Make only this part, then stop.",
           f"PROJECT: {project.name}\nPART: {p.key} {p.name}", f"WHAT IT HAS TO DO\n{p.purpose}"]
    if needs:
        out.append(f"IT USES THESE PARTS\n{bullets(needs)}")
    if users:
        out.append(f"THESE PARTS WILL USE IT\n{bullets(users)}")
    if p.tests:
        out.append(f"IT HAS TO PASS THESE TESTS\n{bullets([t['text'] for t in p.tests])}")
    if rules:
        out.append(f"RULES\n{bullets(rule_lines(rules))}")
    out.append("If something is unclear, stop and ask me. Don't decide it yourself.")
    out.append("WHEN YOU STOP, REPORT BACK EXACTLY LIKE THIS\nPart: " + f"{p.key} {p.name}\nMade (file names or links):\n"
               "How each test went, one by one:\nNot done:\nDecided or changed along the way:\nQuestions for me:")
    return "\n\n".join(out)


def _part_out(p: BuildPart, by: dict[str, BuildPart]) -> dict[str, Any]:
    return {"key": p.key, "name": p.name, "purpose": p.purpose, "maker": p.maker, "needs": [k for k in p.needs if k in by],
            "tests": p.tests, "status": status_of(p, by), "version": p.work[-1]["version"] if p.work else 0,
            "passed": sum(t["result"] == "passed" for t in p.tests), "joined": is_joined(p),
            "approved_at": p.approved_at.isoformat() if p.approved_at else None}


def view(s: Session, project: Project) -> dict[str, Any]:
    parts, b, held = parts_of(s, project.id), _build(s, project), waiting_gates(s, project)
    by, st = {p.key: p for p in parts}, brain_svc.status(s, project)
    move = next_part_move(parts, b)
    return {"parts": [_part_out(p, by) for p in parts], "phase": phase(b, parts), "rules": b.rules, "waiting_on": held,
            "tryouts": [{k: t[k] for k in ("at", "what", "worked", "note")} | {"current": t["parts"] == {p.key: p.revision for p in parts}}
                        for t in reversed(b.tryouts)],
            "turned_on_at": b.turned_on_at.isoformat() if b.turned_on_at else None,
            "next": move and {"title": move[0], "why": move[1], "part": move[2]},
            "brain_enabled": st["enabled"], "suggest_cost": estimate_cost(st["model"], 30_000, PARTS_MAX)}


def detail(s: Session, project: Project, key: str) -> dict[str, Any]:
    p = find(s, project, key)
    by, st, held = {x.key: x for x in parts_of(s, project.id)}, brain_svc.status(s, project), waiting_gates(s, project)
    b = _build(s, project)
    base = len(ai.PART_CHECK_SYSTEM) + len(instructions(project, p, by, b.rules)) + 1_000

    def est(chars: int) -> float:
        return estimate_cost(st["model"], base + chars, CHECK_MAX)
    return {**_part_out(p, by), "work": list(reversed(p.work)), "fix": p.fix, "waiting_on": held,
            "text": "" if held else instructions(project, p, by, b.rules),
            "uses": [{"key": k, "name": by[k].name, "works": bool(by[k].approved_at)} for k in p.needs if k in by],
            "used_by": [{"key": x.key, "name": x.name} for x in by.values() if key in x.needs],
            "others": [{"key": x.key, "name": x.name} for x in by.values() if x.key != key],
            "brain_enabled": st["enabled"], "llm_remaining": st["llm_remaining"], "max_report": MAX_REPORT,
            "check_cost": {"base": est(0), "per_1000_chars": round((est(10_000) - est(0)) / 10, 6)}}


# ------------------------------------------------------------------ changing
def _touch(s: Session, project: Project, p: BuildPart) -> None:
    """A part changed: whoever approved it, joined it or tried it saw something else."""
    p.revision, p.approved_at, p.joined_at, p.updated_at = p.revision + 1, None, None, utcnow()
    s.add(p)
    for x in parts_of(s, project.id):
        if p.key in x.needs and x.joined_at:
            x.joined_at = None
            s.add(x)
    _off(s, project)


def _off(s: Session, project: Project) -> None:
    b = s.get(Build, project.id)
    if b and b.turned_on_at:
        b.turned_on_at, b.updated_at = None, utcnow()
        s.add(b)
        audit.record(s, project.id, "system", "build.changed_after_on", {})


def _check_needs(parts: list[BuildPart], key: str, needs: list[str]) -> list[str]:
    by = {p.key: p.needs for p in parts}
    if bad := [k for k in needs if k not in by or k == key]:
        raise Invalid(f"Unknown part {bad[0]}.")
    by[key] = needs
    todo, seen = list(needs), set()
    while todo:
        k = todo.pop()
        if k == key:
            raise Invalid("Two parts can't each wait for the other.")
        if k not in seen:
            seen.add(k)
            todo += by.get(k, [])
    return list(dict.fromkeys(needs))


def _tests(texts: list[str], old: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    texts = list(dict.fromkeys(text_of(t, "A test", 500) for t in texts if str(t).strip()))
    if len(texts) > MAX_TESTS:
        raise Invalid(f"Keep it to {MAX_TESTS} tests.")
    same = {t["text"]: t for t in old or []}
    return [same.get(t) or {"id": new_id("t"), "text": t, "result": "", "note": "", "by": "", "at": None} for t in texts]


def add_parts(s: Session, project: Project, rows: list[dict[str, Any]], actor: str = "director") -> None:
    """Add one or more parts. `needs` may name parts added in the same call."""
    parts = parts_of(s, project.id)
    if not rows:
        raise Invalid("Choose at least one part.")
    if len(parts) + len(rows) > MAX_PARTS:
        raise Invalid(f"Keep it to {MAX_PARTS} parts.")
    if s.get(Build, project.id) is None:
        s.add(_build(s, project))
    ever = len(s.exec(select(BuildPart.id).where(BuildPart.project_id == project.id)).all())
    names = {p.name.casefold(): p.key for p in parts}
    new: list[tuple[BuildPart, list[str]]] = []
    for i, r in enumerate(rows, 1):
        name = text_of(r.get("name"), "The part's name", MAX_NAME)
        if name.casefold() in names:
            raise Conflict(f"There is already a part called {name}.")
        p = BuildPart(project_id=project.id, key=f"P{ever + i}", name=name, purpose=text_of(r.get("purpose"), "What it has to do"),
                      maker=text_of(r.get("maker"), "Who makes it", MAX_NAME, False), tests=_tests(r.get("tests") or []),
                      order_index=(parts[-1].order_index if parts else 0) + i)
        names[name.casefold()] = p.key
        new.append((p, r.get("needs") or []))
    everyone = parts + [p for p, _ in new]
    for p, needs in new:
        p.needs = _check_needs(everyone, p.key, [names.get(str(n).casefold(), str(n)) for n in needs])
        s.add(p)
    _off(s, project)
    audit.record(s, project.id, actor, "build.parts_added", {"parts": [p.name for p, _ in new]})
    s.commit()


def update_part(s: Session, project: Project, key: str, changes: dict[str, Any], actor: str = "director") -> BuildPart:
    p, parts = find(s, project, key), parts_of(s, project.id)
    before = (p.name, p.purpose, p.needs, [t["text"] for t in p.tests])
    if "name" in changes:
        name = text_of(changes["name"], "The part's name", MAX_NAME)
        if any(x.key != key and x.name.casefold() == name.casefold() for x in parts):
            raise Conflict(f"There is already a part called {name}.")
        p.name = name
    if "purpose" in changes:
        p.purpose = text_of(changes["purpose"], "What it has to do")
    if "maker" in changes:
        p.maker = text_of(changes["maker"], "Who makes it", MAX_NAME, False)
    if "needs" in changes:
        p.needs = _check_needs(parts, key, changes["needs"])
    if "tests" in changes:
        p.tests = _tests(changes["tests"], p.tests)
    p.updated_at = utcnow()
    s.add(p)
    if before[1:] != (p.purpose, p.needs, [t["text"] for t in p.tests]):
        if p.purpose != before[1]:                       # it has to do something else now, so its results say nothing
            p.tests = [_untried(t) for t in p.tests]
        _touch(s, project, p)
    audit.record(s, project.id, actor, "build.part_changed", {"part": p.name, "fields": sorted(changes)})
    s.commit()
    return p


def remove_part(s: Session, project: Project, key: str, actor: str = "director") -> None:
    p = find(s, project, key)
    users = [x.name for x in parts_of(s, project.id) if key in x.needs]
    if users:
        raise Conflict(f"{', '.join(users)} use{'s' if len(users) == 1 else ''} this part. Change that first.")
    p.removed = True
    s.add(p)
    _off(s, project)
    audit.record(s, project.id, actor, "build.part_removed", {"part": p.name})
    s.commit()


def reorder(s: Session, project: Project, keys: list[str], actor: str = "director") -> None:
    parts = {p.key: p for p in parts_of(s, project.id)}
    if sorted(keys) != sorted(parts):
        raise Invalid("List every part once.")
    for i, k in enumerate(keys, 1):
        parts[k].order_index = i
        s.add(parts[k])
    s.commit()


def _untried(t: dict[str, Any]) -> dict[str, Any]:
    return {**t, "result": "", "note": "", "by": "", "at": None}


def _need_release(s: Session, project: Project) -> None:
    if held := waiting_gates(s, project):
        raise Conflict(f"Building starts after your checkpoints. Next: {held[0]}.")


def add_work(s: Session, project: Project, key: str, text: str, restore: int | None = None, actor: str = "director") -> BuildPart:
    """What was made, as a new version. Its tests start over, because they were done on the version before."""
    _need_release(s, project)
    p = find(s, project, key)
    if restore is not None:
        old = next((w for w in p.work if w["version"] == restore), None)
        if old is None:
            raise NotFound(f"No version {restore}.")
        text = old["text"]
    text = text_of(text, "What was made", MAX_REPORT)
    version = p.work[-1]["version"] + 1 if p.work else 1
    p.work = [*p.work, {"version": version, "at": _now(), "text": text, "restored_from": restore}][-KEEP_WORK:]
    p.tests, p.fix = [_untried(t) for t in p.tests], ""
    _touch(s, project, p)
    audit.record(s, project.id, actor, "build.work_added", {"part": p.name, "version": version, "restored_from": restore})
    s.commit()
    return p


def fix_text(p: BuildPart) -> str:
    bad = [t for t in p.tests if t["result"] == "failed"]
    if not bad:
        return ""
    lines = "\n".join(f"- {t['text']}" + (f"\n  What happened: {t['note']}" if t["note"] else "") for t in bad)
    return (f"{p.key} {p.name} didn't pass {'this test' if len(bad) == 1 else 'these tests'}:\n{lines}\n\n"
            "Fix only that. Keep everything that already works. Then report back the same way as before.")


def record_test(s: Session, project: Project, key: str, test_id: str, result: str, note: str = "", actor: str = "director") -> BuildPart:
    if result not in ("", "passed", "failed"):
        raise Invalid("A test passed, failed or hasn't been tried.")
    p = find(s, project, key)
    if not p.work:
        raise Conflict("Add what was made first, so there is something to test.")
    if test_id not in {t["id"] for t in p.tests}:
        raise NotFound("No such test.")
    p.tests = [{**t, "result": result, "note": text_of(note, "The note", 1_000, False), "by": "you" if result else "",
                "at": _now() if result else None} if t["id"] == test_id else t for t in p.tests]
    p.fix = fix_text(p)
    if p.approved_at and result != "passed":
        _touch(s, project, p)
    s.add(p)
    audit.record(s, project.id, actor, "build.test", {"part": p.name, "test": next(t["text"] for t in p.tests if t["id"] == test_id)[:200],
                                                      "result": result or "not tried"})
    s.commit()
    return p


def settle_tests(out: ai.PartCheck, tests: list[dict[str, Any]], report: str) -> list[dict[str, Any]]:
    """Claude's answers count only with words that are really in the report. The director's own results stay."""
    body, got = assignments._plain(report), {t.id: t for t in out.tests}
    rows = []
    for t in tests:
        c = got.get(t["id"])
        quote = assignments._plain(c.report_quote) if c else ""
        if t["by"] == "you" or c is None or c.result == "not_shown" or len(quote) < 3 or quote not in body:
            rows.append(t if t["by"] == "you" else _untried(t))
        else:
            rows.append({**t, "result": c.result, "note": f"{c.note.strip()} “{c.report_quote.strip()}”".strip()[:1_000], "by": "claude", "at": _now()})
    return rows


def check_work(s: Session, project: Project, key: str, factory: Any) -> BuildPart:
    """One metered Claude call: which tests does the newest report show as passed or failed?"""
    p = find(s, project, key)
    if not p.work or not p.tests:
        raise Conflict("It needs something that was made, and at least one test.")
    if p.approved_at:
        raise Conflict("You already said this part is good.")
    by, report, was = {x.key: x for x in parts_of(s, project.id)}, p.work[-1]["text"], p.revision
    user = ai.part_check_prompt(instructions(project, p, by, _build(s, project).rules), p.tests, report)
    s.commit()                                           # never hold the project's lock during the call
    out, _ = brain_svc._call(s, project, factory, "part_check", "json", ai.PART_CHECK_SYSTEM, user, schema=ai.PartCheck,
                             effort="high", max_tokens=CHECK_MAX)
    s.refresh(p)
    if p.revision != was:
        raise Conflict("The part changed while it was being checked. Check it again.")
    p.tests = settle_tests(out, p.tests, report)
    failed = [t for t in p.tests if t["result"] == "failed"]
    p.fix = (out.fix.strip()[:MAX_TEXT] or fix_text(p)) if failed else ""
    s.add(p)
    audit.record(s, project.id, "pm_agent", "build.checked", {"part": p.name, "failed": len(failed),
                                                              "passed": sum(t["result"] == "passed" for t in p.tests)})
    s.commit()
    return p


def approve_part(s: Session, project: Project, key: str, actor: str = "director") -> None:
    p = find(s, project, key)
    st = status_of(p, {x.key: x for x in parts_of(s, project.id)})
    if st == "works":
        return
    if st != "look":
        raise Conflict("Every test has to pass on the newest version before you can say it's good.")
    p.approved_at, p.fix = utcnow(), ""
    s.add(p)
    audit.record(s, project.id, actor, "build.part_approved", {"part": p.name})
    s.commit()


def join(s: Session, project: Project, key: str, actor: str = "director") -> None:
    p, by = find(s, project, key), {x.key: x for x in parts_of(s, project.id)}
    left = [x.name for x in [p, *[by[k] for k in p.needs if k in by]] if not x.approved_at]
    if left:
        raise Conflict(f"These parts have to work first: {', '.join(left)}.")
    p.joined_at = utcnow()
    s.add(p)
    audit.record(s, project.id, actor, "build.joined", {"part": p.name, "with": [by[k].name for k in p.needs if k in by]})
    s.commit()


def set_rules(s: Session, project: Project, rules: list[dict[str, Any]], actor: str = "director") -> None:
    if len(rules) > MAX_RULES:
        raise Invalid(f"Keep it to {MAX_RULES} rules.")
    out = []
    for r in rules:
        if r.get("answer") not in ANSWERS:
            raise Invalid("A rule is go ahead, ask me first or never.")
        out.append({"id": r.get("id") or new_id("r"), "text": text_of(r.get("text"), "A rule", 500), "answer": r["answer"]})
    b = _build(s, project)
    b.rules, b.updated_at = out, utcnow()
    s.add(b)
    audit.record(s, project.id, actor, "build.rules", {"rules": len(out)})
    s.commit()


def add_tryout(s: Session, project: Project, what: str, worked: bool, note: str = "", keys: list[str] | None = None,
               actor: str = "director") -> None:
    """The director tried some or all of the parts together. Only a tryout of all of them can lead to turning it on."""
    parts = parts_of(s, project.id)
    use = [p for p in parts if keys is None or p.key in keys]
    if not use:
        raise Invalid("Choose the parts you tried.")
    if off := [p.name for p in use if not p.approved_at]:
        raise Conflict(f"Only parts that work can be tried together. Not ready: {', '.join(off)}.")
    if len(use) == len(parts) and (apart := [p.name for p in parts if not is_joined(p)]):
        raise Conflict(f"Join these first: {', '.join(apart)}.")
    note = text_of(note, "What happened", 2_000, required=not worked)
    b = _build(s, project)
    b.tryouts = [*b.tryouts, {"at": _now(), "parts": {p.key: p.revision for p in use}, "what": text_of(what, "What you tried", 500),
                              "worked": bool(worked), "note": note}][-50:]
    if not worked and len(use) == len(parts):
        b.turned_on_at = None
    b.updated_at = utcnow()
    s.add(b)
    audit.record(s, project.id, actor, "build.tryout", {"worked": bool(worked), "parts": len(use), "of": len(parts)})
    s.commit()


def turn_on(s: Session, project: Project, confirmation: str, actor: str = "director") -> None:
    _need_release(s, project)
    parts, b = parts_of(s, project.id), _build(s, project)
    now = phase(b, parts)
    if now == "on":
        raise Conflict("It's already on.")
    if now != "turn_on":
        raise Conflict("Try the whole thing first, just as it is now, and have it work.")
    if confirmation.strip() != CONFIRM:
        raise ConfirmationRequired('Turning it on needs the exact confirmation "YES".')
    b.turned_on_at = b.updated_at = utcnow()
    s.add(b)
    s.add(Approval(project_id=project.id, target_type="build", target_id=project.id, decision="approve", confirmation=CONFIRM,
                   **approval_fields(actor)))
    audit.record(s, project.id, actor, "build.turned_on", {"parts": [p.name for p in parts]})
    s.commit()


# ------------------------------------------------------------------ suggesting the parts
def suggest(s: Session, project: Project, factory: Any = None) -> list[dict[str, Any]]:
    """Parts to choose from; nothing is saved. Free from the plan, or one metered Claude call."""
    plan = assignments._Plan(s, project)
    if plan.plan is None:
        raise Conflict("Make your plan first. The parts come from it.")
    have = [p.name for p in parts_of(s, project.id)]
    if factory is None:
        makes = [x for x in plan.steps if plan.must_generate(x) and not x.completes_on] or [x for x in plan.steps if x.owner == "tool"]
        rows = []
        for st in makes:
            about, _, done = st.description.partition("Done when:")
            rows.append({"name": st.title[:MAX_NAME], "purpose": (about.strip() or st.title)[:MAX_TEXT], "maker": "", "needs": [],
                         "tests": [done.strip()[:500]] if done.strip() else [d[:500] for d in st.deliverables[:5]]})
    else:
        steps = [{"title": x.title, "description": x.description, "makes": x.deliverables, "kind": x.kind} for x in plan.rows
                 if plan.status[x.key] != "cut"]
        user = ai.parts_prompt(project.name, steps, facts(s, project), have)
        s.commit()
        out, _ = brain_svc._call(s, project, factory, "parts", "json", ai.PARTS_SYSTEM, user, schema=ai.SuggestedParts,
                                 effort="high", max_tokens=PARTS_MAX)
        rows = [{"name": x.name.strip()[:MAX_NAME], "purpose": x.purpose.strip()[:MAX_TEXT], "maker": x.maker.strip()[:MAX_NAME],
                 "needs": x.needs, "tests": [t.strip()[:500] for t in x.tests if t.strip()][:MAX_TESTS]} for x in out.parts]
    out_rows: list[dict[str, Any]] = []
    known = {n.casefold() for n in have}
    for r in rows:                                       # a part can only use one that comes before it
        if not r["name"] or not r["purpose"] or r["name"].casefold() in known or len(out_rows) >= 12:
            continue
        r["needs"] = [n for n in r["needs"] if n.strip().casefold() in known]
        known.add(r["name"].casefold())
        out_rows.append(r)
    return out_rows


# ------------------------------------------------------------------ the next move
def next_part_move(parts: list[BuildPart], b: Build | None) -> tuple[str, str, str] | None:
    """(title, why, part key or '') for the one thing the build needs next. None: no parts, or it's on."""
    by, now = {p.key: p for p in parts}, phase(b, parts)
    if now in ("none", "on"):
        return None
    if now == "make":
        say = {"failed": ("Fix “{}”", "{} of its {} tests passed."), "look": ("Look at “{}” and say if it’s good", "Every test passed."),
               "testing": ("Finish testing “{}”", "{} of its {} tests passed so far."), "needs_tests": ("Add a test for “{}”", "You need a way to tell that it works."),
               "to_make": ("Have “{}” made", "Copy its instructions, then paste back what was made.")}
        for st in say:                                   # nearest to finished first
            if p := next((p for p in parts if status_of(p, by) == st), None):
                return say[st][0].format(p.name), say[st][1].format(sum(t["result"] == "passed" for t in p.tests), len(p.tests)), p.key
        p = next(p for p in parts if not p.approved_at)
        return f"Have “{p.name}” made", "Copy its instructions, then paste back what was made.", p.key
    if now == "join":
        p = next(p for p in parts if not is_joined(p))
        return f"Join “{p.name}” to the parts it uses", f"It uses {', '.join(by[k].name for k in p.needs if k in by)}.", p.key
    if now == "try":
        return "Try the whole thing", "Every part works and they’re joined. See if it works from start to finish.", ""
    return "Turn it on", "The whole thing worked when you tried it. Turning it on takes your YES.", ""
