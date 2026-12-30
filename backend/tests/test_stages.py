"""The last stages (Build it, Keep it running) and changing things from the chat."""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from conftest import pass_g1
from sqlmodel import select

from app.agents import brain as chat, stages as ai
from app.agents.llm import LLMError, Usage
from app.db.tables import BudgetEntry, Gate, Plan, PlanStep, RoutineItem, utcnow
from app.domain import assignments, running


class Claude:
    """Answers with whatever the test put in `out`, and remembers what it was asked."""
    def __init__(self):
        self.out, self.prompts, self.fail = None, [], False

    def __call__(self, model):
        outer = self

        class C:
            def json(self, system, user, schema, effort="high", max_tokens=0):
                assert "untrusted" in system
                outer.prompts.append(user)
                if outer.fail:
                    raise LLMError("cut off", Usage(model, 10, 1, charged_usd=0.01))
                assert isinstance(outer.out, schema)
                return outer.out, Usage(model, 1000, 100, charged_usd=0.02)
        return C()


@pytest.fixture()
def claude(client):
    c = Claude()
    client.app.state.llm_factory = c
    return c


@pytest.fixture()
def pid(client, kicked_off):
    pass_g1(client, kicked_off)
    return kicked_off


def on(client, pid):
    assert client.put(f"/api/projects/{pid}/brain", json={"enabled": True, "confirmation": "YES", "llm_budget": 5}).status_code == 200


def B(pid, path=""):
    return f"/api/projects/{pid}/build{path}"


def R(pid, path=""):
    return f"/api/projects/{pid}/running{path}"


def ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json()


def pass_all(client, pid):
    with client.app.state.db.write() as s:
        for g in s.exec(select(Gate).where(Gate.project_id == pid)):
            g.passed_at = g.passed_at or utcnow()
            s.add(g)
        s.commit()


def finish_plan(client, pid):
    pass_all(client, pid)
    with client.app.state.db.write() as s:
        plan = s.exec(select(Plan).where(Plan.project_id == pid)).first()
        for st in s.exec(select(PlanStep).where(PlanStep.plan_id == plan.id, PlanStep.kind == "step")):
            st.status = "done"
            s.add(st)
        s.commit()


def two_parts(client, pid):
    return ok(client.post(B(pid, "/parts"), json={"parts": [
        {"name": "Recipes", "purpose": "Forty tested recipes", "tests": ["Every recipe has amounts", "No real names"]},
        {"name": "Pages", "purpose": "The layout", "needs": ["Recipes"], "tests": ["Fits on A5"]}]}), 201)


def make_good(client, pid, key):
    v = ok(client.post(B(pid, f"/parts/{key}/work"), json={"text": f"made {key}"}), 201)
    for t in v["tests"]:
        ok(client.put(B(pid, f"/parts/{key}/tests/{t['id']}"), json={"result": "passed"}))
    return ok(client.post(B(pid, f"/parts/{key}/approve")))


def move(client, pid):
    return ok(client.get(f"/api/projects/{pid}/overview"))["next_move"]


# ------------------------------------------------------------------ build it
def test_a_build_goes_from_parts_to_turned_on(client, pid):
    v = two_parts(client, pid)
    assert [p["key"] for p in v["parts"]] == ["P1", "P2"] and v["parts"][1]["needs"] == ["P1"]
    assert v["phase"] == "make" and v["waiting_on"] and [p["status"] for p in v["parts"]] == ["to_make", "waiting"]
    assert {r["answer"] for r in v["rules"]} == {"go", "ask", "never"}
    # making final work waits for the checkpoints, and the project's next step is still the plan's
    assert ok(client.get(B(pid, "/parts/P1")))["text"] == ""
    assert client.post(B(pid, "/parts/P1/work"), json={"text": "early"}).status_code == 409
    assert not move(client, pid)["page"].startswith("/build")
    pass_all(client, pid)
    text = ok(client.get(B(pid, "/parts/P1")))["text"]
    assert "Forty tested recipes" in text and "No real names" in text and "Spend money: Ask me first." in text and "Pages" in text
    assert move(client, pid)["page"] == "/build/P1"

    p = ok(client.post(B(pid, "/parts/P1/work"), json={"text": "made it"}), 201)
    a, b = p["tests"]
    assert client.post(B(pid, "/parts/P1/approve")).status_code == 409
    ok(client.put(B(pid, f"/parts/P1/tests/{a['id']}"), json={"result": "passed"}))
    p = ok(client.put(B(pid, f"/parts/P1/tests/{b['id']}"), json={"result": "failed", "note": "Rose is named"}))
    assert p["status"] == "failed" and "Rose is named" in p["fix"] and "Every recipe has amounts" not in p["fix"]
    assert move(client, pid)["title"] == "Fix “Recipes”"
    p = ok(client.post(B(pid, "/parts/P1/work"), json={"text": "version two"}), 201)
    assert p["version"] == 2 and p["fix"] == "" and {t["result"] for t in p["tests"]} == {""}      # tested again from the start
    p = ok(client.post(B(pid, "/parts/P1/work"), json={"restore": 1}), 201)
    assert (p["version"], p["work"][0]["text"], p["work"][0]["restored_from"]) == (3, "made it", 1)

    make_good(client, pid, "P1")
    assert client.post(B(pid, "/parts/P2/join")).status_code == 409
    assert client.post(B(pid, "/tryouts"), json={"what": "both", "worked": True}).status_code == 409
    ok(client.post(B(pid, "/tryouts"), json={"what": "one alone", "worked": True, "parts": ["P1"]}), 201)
    make_good(client, pid, "P2")
    assert ok(client.get(B(pid)))["phase"] == "join" and move(client, pid)["page"] == "/build/P2"
    ok(client.post(B(pid, "/parts/P2/join")))
    assert ok(client.get(B(pid)))["phase"] == "try"
    assert client.post(B(pid, "/turn-on"), json={"confirmation": "YES"}).status_code == 409          # not tried as a whole yet
    assert client.post(B(pid, "/tryouts"), json={"what": "all", "worked": False}).status_code == 422  # say what happened
    ok(client.post(B(pid, "/tryouts"), json={"what": "all", "worked": True}), 201)
    assert client.post(B(pid, "/turn-on"), json={"confirmation": "yes"}).status_code == 428
    v = ok(client.post(B(pid, "/turn-on"), json={"confirmation": "YES"}))
    assert v["phase"] == "on" and v["turned_on_at"] and v["next"] is None
    assert not move(client, pid)["page"].startswith("/build")
    # any change takes the approval, the join and the tryout back
    ok(client.patch(B(pid, "/parts/P1"), json={"purpose": "Fifty recipes"}))
    v = ok(client.get(B(pid)))
    assert v["phase"] == "make" and not v["turned_on_at"] and not v["parts"][1]["joined"] and not v["tryouts"][0]["current"]


def test_a_newer_failed_tryout_takes_back_the_older_good_one(client, pid):
    ok(client.post(B(pid, "/parts"), json={"parts": [{"name": "Shop", "purpose": "Sells", "tests": ["Takes an order"]}]}), 201)
    pass_all(client, pid)
    make_good(client, pid, "P1")
    ok(client.post(B(pid, "/tryouts"), json={"what": "order", "worked": True}), 201)
    assert ok(client.get(B(pid)))["phase"] == "turn_on"
    v = ok(client.post(B(pid, "/tryouts"), json={"what": "order", "worked": False, "note": "no email"}), 201)
    assert v["phase"] == "try"


def test_parts_can_be_changed_but_not_tangled(client, pid):
    two_parts(client, pid)
    assert client.patch(B(pid, "/parts/P1"), json={"needs": ["P2"]}).status_code == 422                # each waits for the other
    assert client.patch(B(pid, "/parts/P1"), json={"needs": ["P9"]}).status_code == 422
    assert client.post(B(pid, "/parts"), json={"parts": [{"name": "recipes", "purpose": "again"}]}).status_code == 409
    assert client.delete(B(pid, "/parts/P1")).status_code == 409                                       # Pages uses it
    v = ok(client.put(B(pid, "/order"), json={"keys": ["P2", "P1"]}))
    assert [p["key"] for p in v["parts"]] == ["P2", "P1"]
    ok(client.delete(B(pid, "/parts/P2")))
    v = ok(client.post(B(pid, "/parts"), json={"parts": [{"name": "Photos", "purpose": "Pictures"}]}), 201)
    assert [p["key"] for p in v["parts"]] == ["P1", "P3"]                                              # keys are never reused
    v = ok(client.put(B(pid, "/rules"), json={"rules": [{"text": "Post in public", "answer": "never"}]}))
    assert [r["text"] for r in v["rules"]] == ["Post in public"]


def test_parts_are_suggested_free_from_the_plan_or_by_claude(client, pid, claude):
    free = ok(client.post(B(pid, "/suggest"), json={}))
    assert free and not claude.prompts and ok(client.get(B(pid)))["parts"] == []
    assert client.post(B(pid, "/suggest"), json={"use_claude": True}).status_code == 409                # Claude is off
    on(client, pid)
    claude.out = ai.SuggestedParts(parts=[
        ai.SuggestedPart(name="Memory", purpose="Holds the facts", tests=["Knows the name"]),
        ai.SuggestedPart(name="Writer", purpose="Writes", needs=["Memory", "Ghost"]),
        ai.SuggestedPart(name="memory", purpose="again")])
    rows = ok(client.post(B(pid, "/suggest"), json={"use_claude": True}))
    assert [(r["name"], r["needs"]) for r in rows] == [("Memory", []), ("Writer", ["Memory"])]
    v = ok(client.post(B(pid, "/parts"), json={"parts": rows}), 201)
    assert v["parts"][1]["needs"] == ["P1"]


def test_claude_only_passes_a_test_with_words_from_the_report(client, pid, claude):
    two_parts(client, pid)
    pass_all(client, pid)
    on(client, pid)
    p = ok(client.post(B(pid, "/parts/P1/work"), json={"text": "All amounts are listed. Recipe 4 is by Rose Miller."}), 201)
    a, b = p["tests"]
    claude.out = ai.PartCheck(tests=[ai.TestCheck(id=a["id"], result="passed", report_quote="everything is perfect"),
                                     ai.TestCheck(id=b["id"], result="failed", note="Names someone.", report_quote="by Rose Miller")], fix="Take the name out.")
    p = ok(client.post(B(pid, "/parts/P1/check")))
    assert [t["result"] for t in p["tests"]] == ["", "failed"] and p["fix"] == "Take the name out."
    # what the director recorded stays, whatever Claude says
    ok(client.put(B(pid, f"/parts/P1/tests/{b['id']}"), json={"result": "passed"}))
    p = ok(client.post(B(pid, "/parts/P1/check")))
    assert (p["tests"][1]["result"], p["tests"][1]["by"], p["fix"], p["approved_at"]) == ("passed", "you", "", None)


# ------------------------------------------------------------------ keep it running
def item(**kw):
    return {"title": "Post a picture", "who": "You", "every": "week", "due_on": str(assignments._today()), **kw}


def begin(client, pid, *items):
    finish_plan(client, pid)
    return ok(client.post(R(pid, "/start"), json={"finished": "The shop", "measure": "Income", "items": list(items) or [item()]}))


def test_every_finished_project_reaches_this_stage(client, pid):
    v = ok(client.get(R(pid)))
    assert v["status"] == "none" and v["not_ready"] and v["suggested"]["items"]
    assert client.post(R(pid, "/start"), json={"finished": "x", "measure": "y", "items": [item()]}).status_code == 409
    assert client.post(R(pid, "/close")).status_code == 409
    finish_plan(client, pid)
    assert move(client, pid)["page"] == "/running" and ok(client.get(R(pid)))["not_ready"] == []
    two_parts(client, pid)                                        # something still being built isn't finished
    assert ok(client.get(R(pid)))["not_ready"] and move(client, pid)["page"].startswith("/build")


def test_things_come_due_and_come_back(client, pid):
    today = assignments._today()
    v = begin(client, pid, item(), item(title="Check the price", every="month", due_on=str(today + timedelta(days=9))), item(title="Old one", every="once", due_on=str(today - timedelta(days=3))))
    by = {x["title"]: x for x in v["items"]}
    assert [by[k]["state"] for k in ("Old one", "Post a picture", "Check the price")] == ["late", "due", "later"]
    assert move(client, pid)["title"] == "Old one" and move(client, pid)["kind"] == "late"
    post = by["Post a picture"]
    done = {"how": "done", "due_on": post["due_on"], "note": "went well"}
    v = ok(client.post(R(pid, f"/items/{post['id']}/finish"), json=done))
    assert next(x for x in v["items"] if x["id"] == post["id"])["due_on"] == str(today + timedelta(days=7))
    assert client.post(R(pid, f"/items/{post['id']}/finish"), json=done).status_code == 409             # a double click
    v = ok(client.post(R(pid, f"/items/{by['Old one']['id']}/finish"), json={"how": "skipped", "due_on": by["Old one"]["due_on"]}))
    assert "Old one" not in [x["title"] for x in v["items"]] and v["log"][0]["how"] == "skipped"
    m = move(client, pid)
    assert m["kind"] == "done" and "Post a picture" in m["why"]


def test_monthly_things_keep_their_day():
    assert running.next_due(date(2027, 1, 31), "month", 31) == date(2027, 2, 28)
    assert running.next_due(date(2027, 2, 28), "month", 31) == date(2027, 3, 31)
    assert running.next_due(date(2027, 12, 5), "month", 5) == date(2028, 1, 5)


def test_a_piece_that_breaks_a_rule_is_held(client, pid, claude):
    v = begin(client, pid)
    on(client, pid)
    x = v["items"][0]
    fin = {"how": "done", "due_on": x["due_on"]}
    claude.out = ai.PieceCheck(problems=[ai.PieceProblem(rule="No names", note="Names Rose.", piece_quote="Grandma Rose"),
                                         ai.PieceProblem(rule="Tone", note="Too loud.", piece_quote="not in there")], fix="Drop the name.")
    v = ok(client.post(R(pid, f"/items/{x['id']}/check"), json={"text": "Grandma Rose's secret recipes"}))
    r = v["items"][0]["piece"]["result"]
    assert (len(r["problems"]), len(r["unsure"]), v["items"][0]["state"]) == (1, 1, "fix")
    assert move(client, pid)["kind"] == "drift"
    assert client.post(R(pid, f"/items/{x['id']}/finish"), json=fin).status_code == 409
    claude.fail = True                                            # the new text is kept even when the check fails
    assert client.post(R(pid, f"/items/{x['id']}/check"), json={"text": "The family recipes"}).status_code == 409
    assert ok(client.get(R(pid)))["items"][0]["piece"]["text"] == "The family recipes"
    claude.fail = False
    ok(client.post(R(pid, f"/items/{x['id']}/check"), json={"text": "Grandma Rose again"}))
    ok(client.post(R(pid, f"/items/{x['id']}/accept")))
    ok(client.post(R(pid, f"/items/{x['id']}/finish"), json=fin))


def test_money_by_month_and_whether_it_grows(client, pid):
    begin(client, pid)
    today = str(assignments._today())
    v = ok(client.post(R(pid, "/money"), json={"kind": "in", "amount": 40, "on_date": today, "note": "first sale"}), 201)
    v = ok(client.post(R(pid, "/money"), json={"kind": "out", "amount": 60.5, "on_date": today}), 201)
    with client.app.state.db.write() as s:
        s.add(BudgetEntry(project_id=pid, action_id="a", kind="actual", amount=2, at=utcnow()))
        s.add(BudgetEntry(project_id=pid, action_id="b", kind="simulated", amount=99, at=utcnow()))
        s.commit()
    v = ok(client.get(R(pid)))["money"]
    assert sum(m["income"] for m in v["months"]) == 40 and sum(m["spent"] for m in v["months"]) == 62.5 and v["trend"]["kind"] == "early"
    ok(client.delete(R(pid, f"/money/{v['entries'][0]['id']}")))
    for bad in ({"kind": "in", "amount": 0, "on_date": today}, {"kind": "in", "amount": 5, "on_date": "2999-01-01"}):
        assert client.post(R(pid, "/money"), json=bad).status_code == 422


def test_trend_compares_whole_months():
    def row(m, n):
        return {"month": m, "income": n}
    assert running.trend([], "2027-03")["kind"] == "none"
    assert running.trend([row("2027-02", 5), row("2027-03", 90)], "2027-03")["kind"] == "early"
    assert running.trend([row("2027-01", 5), row("2027-02", 9), row("2027-03", 1)], "2027-03")["kind"] == "up"
    assert running.trend([row("2026-12", 5)], "2027-02")["kind"] == "down"                              # nothing came in since
    assert running.trend([row("2026-12", 5), row("2027-01", 5)], "2027-02")["kind"] == "flat"


def test_closing_keeps_everything_and_can_be_undone(client, pid):
    v = begin(client, pid, item(every="day"))
    x = v["items"][0]["id"]
    v = ok(client.post(R(pid, "/close")))
    assert v["status"] == "closed" and move(client, pid)["title"] == "This project is closed"
    assert ok(client.get(f"/api/projects/{pid}"))["status"] == "closed"
    assert client.post(R(pid, "/items"), json=item()).status_code == 409
    with client.app.state.db.write() as s:
        row = s.get(RoutineItem, x)
        row.due_on = assignments._today() - timedelta(days=40)
        s.add(row)
        s.commit()
    v = ok(client.post(R(pid, "/reopen")))
    assert v["status"] == "running" and v["items"][0]["due_on"] == str(assignments._today())            # nothing piled up


def test_claudes_ideas_wait_for_an_answer(client, pid, claude):
    begin(client, pid)
    on(client, pid)
    claude.out = ai.Advice(text="Sales came from gifts.", title="Offer a gift bundle")
    v = ok(client.post(R(pid, "/advice")))
    assert v["advice"]["title"] == "Offer a gift bundle" and len(v["items"]) == 1
    v = ok(client.post(R(pid, "/advice/answer"), json={"take": True}))
    assert v["advice"] is None and {x["title"] for x in v["items"]} == {"Post a picture", "Offer a gift bundle"}
    assert client.post(R(pid, "/advice/answer"), json={"take": True}).status_code == 409


# ------------------------------------------------------------------ changing things from the chat
def say(client, claude, pid, *changes, reply="Here's what I'll change."):
    claude.out = chat.TurnProse(reply=reply, reasoning="", changes=[chat.ProposedChange(**c) for c in changes])
    return ok(client.post(f"/api/projects/{pid}/turn", json={"message": "Make it 90 seconds"}))


def reply_to(client, pid, t, answer):
    return client.post(f"/api/projects/{pid}/turns/{t['turn_id']}/changes", json={"answer": answer})


def step(client, pid, key="M3.1"):
    return next(x for x in ok(client.get(f"/api/projects/{pid}/plan"))["steps"] if x["key"] == key)


def test_the_chat_changes_nothing_until_yes_and_can_undo(client, pid, claude):
    on(client, pid)
    before = step(client, pid)
    spec = {"kind": "fact", "target": "spec", "field": "summary", "value": "A 90-second film"}
    t = say(client, claude, pid, spec, {"kind": "step", "target": "M3.1", "field": "title", "value": "Write the 90-second spec"},
            {"kind": "due_date", "target": "M3.1", "value": "2027-02-01"}, {"kind": "new_step", "target": "M3", "value": "Tell the client"},
            {"kind": "step", "target": "M3.1", "field": "owner", "value": "tool"}, {"kind": "fact", "target": "nope", "field": "x", "value": "y"})
    assert "<changeable>" in claude.prompts[-1]
    prop = t["proposal"]
    assert (prop["status"], len(prop["changes"]), prop["left_out"]) == ("waiting", 4, 2)
    assert prop["changes"][1]["before_text"] == before["title"] and step(client, pid) == before           # nothing moved yet
    done = ok(reply_to(client, pid, t, "yes"))["proposal"]
    assert done["status"] == "changed" and all(c["made"] and not c["error"] for c in done["changes"])
    after = step(client, pid)
    assert (after["title"], after["due_on"]) == ("Write the 90-second spec", "2027-02-01")
    plan = ok(client.get(f"/api/projects/{pid}/plan"))
    assert "Make it 90 seconds" in plan["plan"]["amendments"][-1]["reason"] and any(x["title"] == "Tell the client" for x in plan["steps"])
    assert reply_to(client, pid, t, "yes").status_code == 409
    assert ok(reply_to(client, pid, t, "undo"))["proposal"]["status"] == "undone"
    back = step(client, pid)
    assert (back["title"], back["due_on"]) == (before["title"], None)
    assert next(x for x in ok(client.get(f"/api/projects/{pid}/plan"))["steps"] if x["title"] == "Tell the client")["status"] == "cut"
    assert "summary" not in {k for k, v in next(d for d in ok(client.get(f"/api/projects/{pid}/state")) if d["name"] == "spec")["data"].items() if v}


def test_a_locked_fact_says_so_and_no_means_no(client, pid, claude):
    on(client, pid)
    t = say(client, claude, pid, {"kind": "fact", "target": "brief", "field": "objective", "value": "Something else"})
    assert t["proposal"]["status"] == "blocked" and t["proposal"]["changes"][0]["page"] == "/gates#G1"
    assert reply_to(client, pid, t, "yes").status_code == 409
    t = say(client, claude, pid, {"kind": "step", "target": "M3.1", "field": "title", "value": "New name"})
    assert ok(reply_to(client, pid, t, "no"))["proposal"]["status"] == "declined"
    assert reply_to(client, pid, t, "yes").status_code == 409 and step(client, pid)["title"] != "New name"
    assert "proposal" not in {k for k, v in say(client, claude, pid).items() if v}                         # a plain question


def test_yes_never_lands_on_something_that_moved(client, pid, claude):
    on(client, pid)
    t = say(client, claude, pid, {"kind": "step", "target": "M3.1", "field": "title", "value": "From the chat"})
    ok(client.patch(f"/api/projects/{pid}/plan/steps/M3.1", json={"changes": {"title": "By hand"}, "reason": "me"}))
    assert reply_to(client, pid, t, "yes").status_code == 409 and step(client, pid)["title"] == "By hand"
    t = say(client, claude, pid, {"kind": "step", "target": "M3.1", "field": "title", "value": "From the chat"})
    ok(reply_to(client, pid, t, "yes"))
    ok(client.patch(f"/api/projects/{pid}/plan/steps/M3.1", json={"changes": {"title": "By hand"}, "reason": "me"}))
    assert reply_to(client, pid, t, "undo").status_code == 409 and step(client, pid)["title"] == "By hand"


def test_the_chat_can_change_a_part_and_instructions(client, pid, claude):
    on(client, pid)
    two_parts(client, pid)
    ok(client.put(f"/api/projects/{pid}/assignments/M3.1", json={"platform": "ChatGPT", "goal": "Write it", "deliverables": ["A"], "off_limits": ["B"],
                                                                 "done_when": "Done", "generates": False}))
    t = say(client, claude, pid, {"kind": "part", "target": "P1", "field": "purpose", "value": "Fifty recipes"},
            {"kind": "instructions", "target": "M3.1", "field": "off_limits", "value": "- B\n- C"})
    done = ok(reply_to(client, pid, t, "yes"))["proposal"]
    assert [c["error"] for c in done["changes"]] == ["", ""]
    assert ok(client.get(B(pid, "/parts/P1")))["purpose"] == "Fifty recipes"
    assert ok(client.get(f"/api/projects/{pid}/assignments/M3.1"))["fields"]["off_limits"] == ["B", "C"]
