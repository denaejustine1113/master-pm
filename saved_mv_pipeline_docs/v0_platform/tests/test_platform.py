import json
import threading
import time

import pytest

from master_pm.agents import EvaluationAgent, RubricItem, RoutingAgent, Route, RAGKnowledgePromptAgent, Chunk
from master_pm.closed_loop import ClosedLoopValidator, ScopedFS
from master_pm.context import ContextManager
from master_pm.events import AssetRecord, Event, GovernanceEnricher, InMemoryLog, T
from master_pm.governance import AuditLog, HardConstraintViolation, default_publish_constraints
from master_pm.guard import ActionGuard, Decision
from master_pm.llm import ScriptedLLM, Tier
from master_pm.manager import HybridPolicy, ManagerAPI, ManagerLoop
from master_pm.plan import InMemoryVectorStore, LedgerEntry, MemoryBank, Plan, ProgressLedger
from master_pm.playbook import MUSIC_VIDEO_TEMPLATE, music_video_plan
from master_pm.posg import CycleError, EnvState, Task, TaskStatus, Worker
from master_pm.runtime import GPU, ResourceScheduler, Saga, SagaFailed, SagaStep, redirect_large_output
from master_pm.team import beat_alignment, cids_check, one_action_one_move

CID = "proj_test"


# ---------------------------------------------------------------- events -- #
def test_log_blocking_consume_commit_and_replay():
    log = InMemoryLog()
    got = []

    def consumer():
        got.extend(log.consume("g", [T.RENDER_COMPLETED], timeout=2.0))

    th = threading.Thread(target=consumer)
    th.start()
    time.sleep(0.05)
    root = Event(T.TRACK_INGESTED, {"uri": "master.wav"}, "intake", CID)
    log.publish(root)
    log.publish(root.child(T.RENDER_COMPLETED, {"shot": "S001"}, "engineer"))
    th.join()
    assert len(got) == 1 and got[0][1].causation_id == root.id
    log.commit("g", got[0][0])
    assert log.consume("g", [T.RENDER_COMPLETED], timeout=0.01) == []
    assert [e.type for e in log.replay(correlation_id=CID)] == [T.TRACK_INGESTED, T.RENDER_COMPLETED]


def test_governance_enrichment_adds_lineage_owner_policy():
    gov = GovernanceEnricher()
    gov.active_policies = ["eu_ai_act_art50"]
    gov.register_asset(AssetRecord("clip1", owner="engineer", parents=["kf1"], quality={"cids": 0.71}))
    log = InMemoryLog(gov)
    log.publish(Event(T.RENDER_COMPLETED, {"asset_id": "clip1"}, "engineer", CID))
    sem = log.replay()[0].semantic
    assert sem["owner"] == "engineer" and sem["lineage"] == ["kf1"] and "eu_ai_act_art50" in sem["policies"]


# ----------------------------------------------------------------- guard -- #
def make_guard(risk=0.1):
    llm = ScriptedLLM().on("irreversible", json.dumps({"risk": risk, "reason": "test"}))
    return ActionGuard(llm, AuditLog())


def test_guard_tiers():
    g = make_guard()
    assert g.check("eng", "audio.analyze_beats", {}).decision is Decision.AUTO
    assert g.check("eng", "social.publish", {"platform": "ig"}).decision is Decision.HUMAN
    assert g.check("eng", "social.publish", {"dry_run": True}).decision is Decision.AUTO
    assert g.check("eng", "render.final", {"shot_id": "S1"}).decision is Decision.AUTO      # low judge risk
    assert make_guard(0.9).check("eng", "render.final", {}).decision is Decision.HUMAN
    assert g.check("eng", "totally.new.tool", {}).decision is Decision.HUMAN               # fail closed
    assert g.check("eng", "platform.ui", {"click": "approve"}).decision is Decision.DENY    # self_access_01
    assert g.check("eng", "social.reply_dm", {"contains_offer": True}).decision is Decision.HUMAN


def test_guard_unparseable_judge_escalates():
    g = ActionGuard(ScriptedLLM(default="not json"), AuditLog())
    assert g.check("eng", "web.navigate", {"url": "x"}).decision is Decision.HUMAN


# ------------------------------------------------------------------ posg -- #
def test_graph_cycle_detection_and_readiness():
    s = EnvState()
    a, b, c = (s.G.add(Task(n, "")) for n in "abc")
    s.G.add_dependency(a.id, b.id)
    s.G.add_dependency(b.id, c.id)
    with pytest.raises(CycleError):
        s.G.add_dependency(c.id, a.id)
    assert [t.id for t in s.G.ready()] == [a.id]
    s.G.mark(a.id, TaskStatus.DONE)
    assert b.status is TaskStatus.READY and c.status is TaskStatus.PENDING


def test_preference_shift_normalises_and_keeps_history():
    s = EnvState()
    s.U.shift(quality=2.0)
    assert abs(sum(s.U.as_dict().values()) - 1) < 1e-9 and len(s.U.history) == 1


# --------------------------------------------------------------- manager -- #
def make_manager(gate=None):
    s = EnvState()
    s.W["eng_fast"] = Worker("eng_fast", "ai", {"render", "compile"}, 0.5, 2, max_concurrent=4)
    s.W["colorist"] = Worker("colorist", "human", {"grade"}, 40, 240)
    log, audit = InMemoryLog(), AuditLog()
    return ManagerAPI(s, log, audit, CID, approval_gate=gate), log, audit


def test_manager_has_exactly_16_actions():
    assert len(ManagerAPI.ACTIONS) == 16 and len(set(ManagerAPI.ACTIONS)) == 16


def test_assign_all_fast_path_skips_human_work():
    api, log, _ = make_manager()
    r1 = api.call("create_task", title="Render S001", details="", required_caps=["render"])
    r2 = api.call("create_task", title="Grade", details="", required_caps=["grade"])
    res = api.call("assign_all_pending_tasks")
    assert res.data == [(r1.data, "eng_fast")]
    assert api.s.G.tasks[r2.data].status is TaskStatus.READY


def test_illegal_actions_become_failed_action_not_exceptions():
    api, _, audit = make_manager()
    a = api.call("create_task", title="a", details="").data
    b = api.call("create_task", title="b", details="", depends_on=[a]).data
    r = api.call("add_task_dependency", prereq=b, dependent=a)
    assert not r.ok and "cycle" in r.error
    assert not api.call("request_end_workflow").ok
    assert not api.call("explode").ok
    assert api.failed_count == 3 and audit.verify()


def test_decompose_depth_limit_and_join():
    api, _, _ = make_manager()
    root = api.call("create_task", title="Chorus 1", details="").data
    kids = api.call("decompose_task", task_id=root, subtasks=[{"title": "S1", "required_caps": ["render"]},
                                                              {"title": "S2", "required_caps": ["render"]}]).data
    assert api.s.G.tasks[root].status is TaskStatus.PENDING
    cur = kids[0]
    for _ in range(2):
        cur = api.call("decompose_task", task_id=cur, subtasks=[{"title": "x"}]).data[0]
    assert not api.call("decompose_task", task_id=cur, subtasks=[{"title": "too deep"}]).ok


def test_manager_loop_event_driven_with_approval_gate():
    approved = set()
    api, log, _ = make_manager(gate=lambda t, w: w.kind == "ai" or t.id in approved)
    loop = ManagerLoop(api, HybridPolicy(llm=None))
    render = api.call("create_task", title="Render", details="", required_caps=["render"]).data
    grade = api.call("create_task", title="Grade", details="", required_caps=["grade"], depends_on=[render]).data
    loop.handle(None)
    assert api.s.G.tasks[render].status is TaskStatus.ASSIGNED
    log.publish(Event(T.TASK_COMPLETED, {"task_id": render, "artifact_ids": ["clip"]}, "eng", CID))
    loop.tick()
    assert api.s.G.tasks[grade].status is TaskStatus.READY                       # waiting on human approval
    assert any(e.type == T.APPROVAL_REQUESTED for e in log.replay())
    approved.add(grade)
    log.publish(Event(T.APPROVAL_GRANTED, {"task_id": grade}, "director", CID))
    loop.tick()
    assert api.s.G.tasks[grade].status is TaskStatus.ASSIGNED


# ---------------------------------------------------- evaluation / loops -- #
def test_early_victory_blocked_when_judge_skips_a_criterion():
    llm = ScriptedLLM().on("strict verifier", json.dumps({"story": {"pass": True, "reason": "fine"}}))
    ev = EvaluationAgent(llm, "QC", [RubricItem("story", "coherent"), RubricItem("emotion", "lands")],
                         threshold=0.5)
    v = ev.judge("artifact", "task")
    assert not v.items["emotion"][0] and v.score == 0.5 and v.passed  # weighted pass at 0.5 threshold...
    ev.threshold = 0.8
    assert not ev.judge("artifact", "task").passed                    # ...but not at a real threshold


def manifest(cids, acts=1, moves=1, off=10):
    return json.dumps({"shot": {"actions": ["a"] * acts, "camera_moves": ["m"] * moves},
                       "qc": {"cids": cids, "cut_offset_ms": off}})


def test_closed_loop_refines_with_critiques_then_approves(tmp_path):
    ev = EvaluationAgent(ScriptedLLM(), "QC", [cids_check(), one_action_one_move(), beat_alignment()])
    loop = ClosedLoopValidator(tmp_path, ev, InMemoryLog(), AuditLog(), CID)
    seen = []

    def execute(task, crits):
        seen.append(len(crits))
        return manifest(0.42, moves=2) if not crits else manifest(0.66)

    out = loop.run("S014", "render S014", execute)
    assert out.status == "approved" and out.attempts == 2 and seen == [0, 1]
    assert (tmp_path / "approved" / "S014__a2.txt").exists() and out.claim_link.startswith("claim://")
    assert set(out.views[0].failing_criteria) == {"identity_cids", "one_action_one_move"}


def test_closed_loop_caps_at_3_and_windows_critiques(tmp_path):
    ev = EvaluationAgent(ScriptedLLM(), "QC", [cids_check()])
    log = InMemoryLog()
    loop = ClosedLoopValidator(tmp_path, ev, log, AuditLog(), CID)
    seen = []
    out = loop.run("S020", "t", lambda t, c: seen.append(len(c)) or manifest(0.3))
    assert out.status == "escalated" and seen == [0, 1, 2]
    assert log.replay()[-1].type == T.QC_ESCALATED


def test_folder_permissions(tmp_path):
    for d in ("incoming", "critique", "approved"):
        (tmp_path / d).mkdir()
    ex, val = ScopedFS(tmp_path, "executor"), ScopedFS(tmp_path, "validator")
    ex.write("incoming", "a.txt", "x")
    with pytest.raises(PermissionError):
        ex.write("approved", "a.txt", "x")
    with pytest.raises(PermissionError):
        ex.list("approved")
    with pytest.raises(PermissionError):
        val.write("incoming", "b.txt", "x")
    with pytest.raises(PermissionError):
        ex.write("critique", "c.json", "{}")
    val.promote("incoming", "a.txt")


# ------------------------------------------------------- other agents ---- #
def test_router_refuses_low_confidence():
    r = RoutingAgent([Route("render", "render video shot clip", lambda p: "R"),
                      Route("dm", "reply fan direct message", lambda p: "D")], min_score=0.2)
    assert r.respond("render the chorus shot") == "R"
    assert r.respond("quarterly tax filing") == "NO_ROUTE"


def test_rag_filters_irrelevant_and_dupes():
    corpus = [Chunk("dolly zoom vertigo effect lens", "melies"), Chunk("dolly zoom vertigo effect lens", "dup"),
              Chunk("tax law", "irrelevant")]
    a = RAGKnowledgePromptAgent(ScriptedLLM(), "cine", corpus)
    got = a.retrieve("how to do a dolly zoom")
    assert len(got) == 1 and got[0].source == "melies"


# --------------------------------------------------------------- context -- #
def test_context_compaction_keeps_verbatim_and_reanchors():
    cm = ContextManager(400, summarise=lambda s: "SUMMARY", compact_at=0.75)
    cm.pin("OBJECTIVE: finish chorus shots S014-S020")
    cm.add_turn("render of /renders/S014_a1.mp4 ERROR: CUDA out of memory at step 12")
    for i in range(40):
        cm.add_turn(f"filler turn {i} " + "lorem " * 10)
    out = cm.render()
    assert cm.stats.compactions >= 1 and cm.stats.utilisation < 0.8
    assert "/renders/S014_a1.mp4" in out and "CUDA out of memory" in out
    assert out.rstrip().splitlines()[-1].startswith("OBJECTIVE")       # re-anchored at the end


def test_context_dedupe_and_budget():
    cm = ContextManager(10_000, summarise=str, budget_tokens=50)
    cm.add_retrieved("same chunk", "a")
    cm.add_retrieved("Same   chunk", "b")
    assert cm.stats.dropped_dupes == 1
    with pytest.raises(RuntimeError):
        cm.add_turn("x" * 400)


def test_context_threshold_band_enforced():
    with pytest.raises(AssertionError):
        ContextManager(1000, str, compact_at=0.95)


# ------------------------------------------------------------------ plan -- #
def test_plan_roundtrip_and_edits_invalidate_approval():
    p = music_video_plan("Song")
    assert p.to_text() == MUSIC_VIDEO_TEMPLATE.rstrip()
    p.approved = True
    p.reorder(0, 1)
    assert not p.approved and p.version == 2


def test_ledger_signals():
    p = Plan.parse("g", "- a: one [approve]\n- b: two")
    led = ProgressLedger(p)
    s0 = p.flat()[0].id
    assert led.record(LedgerEntry(s0, True, False, "", "did one", "b")) == "await_human"
    for _ in range(3):
        sig = led.record(LedgerEntry(p.flat()[1].id, False, False, "", "stuck", "b"))
    assert sig == "replan"
    led.take_control()
    assert led.record(LedgerEntry(p.flat()[1].id, True, False, "", "x", "b")) == "await_human"


def test_memory_bank_only_learns_approved_plans():
    mb = MemoryBank(InMemoryVectorStore(), min_score=0.2)
    p = music_video_plan("Neon Rain")
    with pytest.raises(ValueError):
        mb.learn_plan(p, {})
    p.approved = True
    mb.learn_plan(p, {"cost": 2.19})
    assert mb.recall("produce music video for a new song")


# --------------------------------------------------------------- runtime -- #
def test_saga_compensates_in_reverse():
    trail = []
    steps = [SagaStep("reserve", lambda c: trail.append("reserve"), lambda c: trail.append("release")),
             SagaStep("sched_ig", lambda c: trail.append("ig"), lambda c: trail.append("unsched_ig")),
             SagaStep("sched_yt", lambda c: (_ for _ in ()).throw(RuntimeError("quota")))]
    with pytest.raises(SagaFailed) as e:
        Saga("release", steps, InMemoryLog(), AuditLog(), CID).run({})
    assert trail == ["reserve", "ig", "unsched_ig", "release"] and e.value.compensated == ["sched_ig", "reserve"]


def test_scheduler_admission():
    s = ResourceScheduler([GPU("g0", 24, max_jobs=2)], headroom_gb=2)
    assert s.try_acquire(14) and not s.try_acquire(14)
    with pytest.raises(MemoryError):
        with s.gpu(40):
            pass


def test_redirect_large_output(tmp_path):
    out = redirect_large_output("x" * 300_000, str(tmp_path))
    assert out.startswith("[output") and str(tmp_path) in out
    assert redirect_large_output("small") == "small"


# ------------------------------------------------------------ governance -- #
def test_hard_constraint_zeroes_and_halts_soft_penalises():
    cs = default_publish_constraints()
    ok = dict(ai_label_caption=True, ai_label_api_flag=True, c2pa_verified=True, consent_archived=True)
    assert cs.evaluate(ok | {"voice_score": 0.5}).score == pytest.approx(0.5)
    rep = cs.evaluate(ok | {"c2pa_verified": False})
    assert rep.halted and rep.score == 0
    with pytest.raises(HardConstraintViolation):
        cs.enforce(ok | {"sponsored": True})


def test_audit_chain_detects_tampering():
    a = AuditLog()
    a.append("msg", "manager", {"body": "assign S1"})
    a.append("artifact", "engineer", {"id": "clip"})
    assert a.verify()
    a._rows[0]["data"]["body"] = "assign S2"
    assert not a.verify()


@pytest.mark.parametrize("escalated,expect_director_task", [(False, False), (True, True)])
def test_plan_branch_pruned_or_kept_by_manager(escalated, expect_director_task):
    from master_pm.playbook import plan_to_graph
    api, log, audit = make_manager()
    api.s.W["director"] = Worker("director", "human", {"director"}, 0, 30, max_concurrent=5)
    api.s.W["verifier"] = Worker("verifier", "ai", {"verifier"}, 0.1, 1)
    api.s.W["compiler"] = Worker("compiler", "ai", {"compiler"}, 0.1, 1)
    p = Plan.parse("g", "- verifier: QC\nif any shot escalated:\n  - director: Resolve [approve]\n- compiler: Final")
    p.approved = True
    ids = plan_to_graph(p, api)
    loop = ManagerLoop(api, HybridPolicy(resolve_condition=lambda c: escalated))
    loop.handle(None)
    qc = ids[p.flat()[0].id]
    log.publish(Event(T.TASK_COMPLETED, {"task_id": qc}, "verifier", CID))
    loop.tick()
    director_tid = ids[p.flat()[1].id]
    assert (director_tid in api.s.G.tasks) is expect_director_task
    final = api.s.G.tasks[ids[p.flat()[2].id]]
    assert final.status is (TaskStatus.PENDING if escalated else TaskStatus.ASSIGNED)
    assert audit.verify()


# --------------------------------------------------------------- engines -- #
def test_engine_router_defaults_lock_and_fallback(tmp_path):
    import datetime as dt
    from master_pm.engines import EngineRouter
    r = EngineRouter()
    assert r.route("LANE_A_AUDIO_PERF").engine == "SEEDANCE_2_5"
    assert r.route("LANE_A_AUDIO_PERF", condition="limb_morphing_on_choreography").engine == "KLING_4_0_MOTION_CONTROL"
    assert r.route("LANE_C_STEM_REACTIVE").engine == "NEURAL_FRAMES"
    # lip-sync single-engine lock survives a later outage of a different engine
    assert r.route("LANE_B_LIPSYNC", char_id="CHAR_LEAD").engine == "SEEDANCE_2_5"
    with pytest.raises(RuntimeError):
        r.route("LANE_B_LIPSYNC", char_id="CHAR_LEAD", unavailable={"SEEDANCE_2_5"})
    # a new performer falls back when the primary is down
    assert r.route("LANE_B_LIPSYNC", char_id="CHAR_2", unavailable={"SEEDANCE_2_5"}).engine == "KLING_4_0_LIPSYNC"
    # expired primary is skipped
    cfg = json.loads(json.dumps(r.cfg))
    cfg["lanes"]["LANE_C_NARRATIVE"]["primary"]["expires"] = "2026-01-01"
    p = tmp_path / "e.json"
    p.write_text(json.dumps(cfg))
    assert EngineRouter(p, today=dt.date(2026, 12, 13)).route("LANE_C_NARRATIVE").engine == "RUNWAY_GEN4_5"


# --------------------------------------------------------------- lipsync -- #
def test_lipsync_gate_prompt_and_qc():
    import numpy as np
    from master_pm.lipsync import Window, gate_slice, mouth_directive, mouth_check, plan_coverage
    ws = [Window(10.0, 11.0, "word", "half a tank"), Window(11.0, 12.0, "no_word"), Window(12.0, 13.0, "word")]
    sr = 1000
    out = gate_slice(np.ones((2, 4000)), sr, 10.0, ws, lead_ms=0)
    assert out[0, 500] == 1 and out[0, 1500] == 0 and out[0, 2500] == 1 and out[0, 3500] == 0
    assert mouth_directive(ws, 11.1, 11.9).startswith("mouth closed")
    assert mouth_directive(ws, 10.1, 10.9) is None
    # coverage: she may stay on screen through no-word stretches; lips still there
    cov = plan_coverage(ws, 10.0, 13.0)
    assert cov.plan == "mixed" and [k for *_, k in cov.segments] == ["sing", "still", "sing"]
    assert cov.directive and "closed between words" in cov.directive
    nw = plan_coverage(ws, 11.1, 11.9)
    assert nw.plan == "no_words" and nw.directive.startswith("mouth closed")
    assert plan_coverage(ws, 10.1, 10.9).plan == "performance"
    # QC: open mouth in the no-word gap -> director review, faceless frames pass
    series = [0.2] * 10 + [0.0] * 10 + [0.2] * 10
    assert mouth_check(series, ws, 10.0, fps=10).status == "pass"
    series[13] = series[14] = series[15] = 0.3
    r = mouth_check(series, ws, 10.0, fps=10)
    assert r.status == "review" and r.flagged_frames == [13, 14, 15, 16]  # 16: lips snapping shut is movement
    assert mouth_check([None] * 30, ws, 10.0, fps=10).status == "pass"
    # small but repeated lip movement in the gap (never wide open) is caught too
    wobble = [0.2] * 10 + [0.0, 0.03] * 5 + [0.2] * 10
    assert mouth_check(wobble, ws, 10.0, fps=10).status == "review"


def test_shotcaller_import_with_timemap(tmp_path):
    from master_pm.importers.shotcaller import TimeMap, load_cards, word_windows
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"kind": "shotcaller.cards", "v": 1, "cards": [
        {"start": 10.0, "end": 12.0, "kind": "Lyrical", "title": "V1 ", "lyrics": "half a tank\nooh, uh"},
        {"start": 14.0, "end": 15.0, "kind": "Lyrical", "title": "V1", "lyrics": "let it loop\nlet"}]}))
    tm = TimeMap([[0, -0.5], [100, -0.5]])
    cards = load_cards(str(p), tm)
    assert cards[0].start_s == 9.5 and cards[0].source_start_s == 10.0
    assert cards[0].flags == [] and any("mid-line" in f for f in cards[1].flags)
    ws = word_windows(cards, (5.0, 20.0))
    assert [w.kind for w in ws] == ["no_word", "word", "no_word", "word", "no_word"]


def test_held_words_never_in_closeups():
    from master_pm.lipsync import held_words, closeup_conflicts
    words = [{"word": "blue", "start_s": 30.4, "end_s": 30.9}, {"word": "glow", "start_s": 30.9, "end_s": 32.5}]
    assert [w["word"] for w in held_words(words)] == ["glow"]
    shots = [{"id": "S07", "coverage": "lipsync", "framing": "close-up", "start_s": 27.5, "end_s": 33.4},
             {"id": "S08", "coverage": "lipsync", "framing": "medium", "start_s": 27.5, "end_s": 33.4}]
    assert closeup_conflicts(shots, words) == [("S07", ["glow"])]
