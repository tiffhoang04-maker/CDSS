"""Prospective checkpoint: plan_commit gate, treatment/outcome disclosure contamination, case_finalize and closure.
All data is SYNTHETIC and invented for these tests; no scenario files are read."""
import json
import re
from pathlib import Path

import pytest

from cdss.kg.reader import FixtureKGReader
from cdss.server.app import HOST_INSTRUCTIONS, build_app
from cdss.server.context import build_context
from cdss.services.decision import DecisionError
from cdss.settings import Settings
from cdss.store.interface import IllegalTransition, InvalidEvent
from cdss.store.sqlite_store import SQLiteStore

ROOT = Path(__file__).resolve().parents[1]
FIX = Path(__file__).parent / "fixtures" / "synthetic_graph.json"
CFG = str(ROOT / "config")


@pytest.fixture
def ctx(tmp_path):
    reader = FixtureKGReader(json.loads(FIX.read_text()))
    store = SQLiteStore(tmp_path / "checkpoint.sqlite3", code_version="test-checkpoint")
    context = build_context(Settings(), reader=reader, store=store, config_dir=CFG, kg_fingerprint="fixture@checkpoint")
    yield context
    store.close()


def _case(ctx, mode="retrospective_benchmark", name="Synthetic Checkpoint Patient"):
    """Synthetic presentation + diagnostics up to the differential stage, before any treatment is disclosed."""
    cl = ctx.clinical
    pid = cl.patient_create({"display_name": name})["patient_id"]
    eid = cl.encounter_open(pid, mode=mode, presenting_complaint="synthetic painful eye after synthetic trauma")["encounter_id"]
    cl.submit_observations(pid, eid, [
        {"text": "Hypopyon", "category": "exam", "status": "reported_present"},
        {"text": "synthetic stromal haze", "category": "exam", "status": "reported_present"},
    ], "operator")
    cl.transition(pid, eid, "assessment", None, "operator")
    cl.propose_differential(pid, eid, [{"disease_ref": "Fungal keratitis", "rank": 1}, {"disease_ref": "Bacterial keratitis", "rank": 2}])
    cl.transition(pid, eid, "differential", None, "operator")
    res = cl.submit_result(pid, eid, {"action_ref": "ExMCaction:39", "documentation_status": "result_recorded",
                                      "verbatim_result": "SYNTHETIC: filamentous growth", "structured": {"growth": "growth"}}, "harness")
    cl.record_evidence(pid, eid, "Fungal keratitis", [res["event_id"]], "SUPPORTS", "synthetic")
    return pid, eid


def _recommended_plan(ctx, pid, eid, monitoring_refs=("ExMCaction:65",)):
    rec = ctx.decision.recommend(pid, eid, "Fungal keratitis", ["CUAction:035"], "synthetic proposal")
    return ctx.decision.plan_commit(pid, eid, "recommended", [rec["event_id"]], None, list(monitoring_refs), None, "synthetic plan"), rec


# ------------------------------------------------------------------ gates

def test_treatment_transition_rejected_before_plan_commit(ctx):
    pid, eid = _case(ctx)
    with pytest.raises(IllegalTransition, match="committed prospective plan"):
        ctx.clinical.transition(pid, eid, "treatment", None, "operator")
    assert ctx.store.get_state(pid, eid).stage.value == "differential"
    _recommended_plan(ctx, pid, eid)
    ctx.clinical.transition(pid, eid, "treatment", None, "operator")
    assert ctx.store.get_state(pid, eid).stage.value == "treatment"


def test_monitoring_transition_rejected_without_monitoring_plan_or_gap(ctx):
    pid, eid = _case(ctx)
    # the payload model itself refuses a plan with neither monitoring actions nor a gap
    with pytest.raises(DecisionError, match="monitoring"):
        ctx.decision.plan_commit(pid, eid, "deferred", None, "awaiting synthetic susceptibility", [], None)
    with pytest.raises(IllegalTransition):
        ctx.clinical.transition(pid, eid, "treatment", None, "operator")
    # a committed plan with an explicit gap unlocks treatment and monitoring
    ctx.decision.plan_commit(pid, eid, "deferred", None, "awaiting synthetic susceptibility", [], "no monitoring action documented in KG")
    ctx.clinical.transition(pid, eid, "treatment", None, "operator")
    ctx.clinical.transition(pid, eid, "monitoring", None, "operator")
    assert ctx.store.get_state(pid, eid).stage.value == "monitoring"


def test_plan_with_recommendation_succeeds_and_snapshots_state(ctx):
    pid, eid = _case(ctx)
    plan, rec = _recommended_plan(ctx, pid, eid)
    assert plan["is_first_plan"] is True
    assert plan["recommendation_status"] == "recommended" and plan["recommendation_event_ids"] == [rec["event_id"]]
    assert plan["basis_last_seq"] == plan["seq"] - 1
    assert plan["kg_fingerprint"] == "fixture@checkpoint"
    assert [c["disease_ref"] for c in plan["differential"]] == ["CUdisease:005", "CUdisease:004"]
    assert plan["monitoring_action_refs"] == ["ExMCaction:65"]
    assert "sufficient_to_act" in plan["readiness_snapshot"] and "criteria_not_configured" in plan["readiness_snapshot"]
    assert plan["contamination"]["contaminated_by_disclosed_treatment"] is False
    assert any("monitoring flag" in w for w in plan["warnings"])    # Slit lamp carries no KG monitoring flag: warned, not rejected
    state = ctx.store.get_state(pid, eid)
    assert state.active_plan_event_id == plan["event_id"] and state.first_plan_seq == plan["seq"]
    assert state.plan_commits[0]["is_first_plan"] is True
    # replay determinism with the new event types
    assert ctx.store.rebuild_state(pid, eid).state_hash == state.state_hash


def test_plan_with_defer_and_escalate_succeeds_without_recommendation(ctx):
    pid, eid = _case(ctx)
    with pytest.raises(DecisionError, match="no rx_recommend event"):
        ctx.decision.plan_commit(pid, eid, "recommended", None, None, None, "gap")
    with pytest.raises(InvalidEvent, match="recommendation_reason"):
        ctx.decision.plan_commit(pid, eid, "deferred", None, None, None, "gap")
    deferred = ctx.decision.plan_commit(pid, eid, "deferred", None, "synthetic: awaiting KOH result", None, "synthetic monitoring gap")
    assert deferred["recommendation_event_ids"] == [] and deferred["is_first_plan"] is True
    escalated = ctx.decision.plan_commit(pid, eid, "escalated", None, "synthetic: expert review requested", None, "synthetic monitoring gap")
    assert escalated["is_first_plan"] is False and escalated["supersedes_plan_event_id"] == deferred["event_id"]
    assert "expert_review_required" in escalated["uncertainty_states"]
    none = ctx.decision.plan_commit(pid, eid, "no_kg_supported_plan", None, "synthetic: KG documents no path", None, "synthetic monitoring gap")
    assert "no_documented_supported_treatment" in none["uncertainty_states"]
    assert len(ctx.store.get_state(pid, eid).plan_commits) == 3
    with pytest.raises(DecisionError, match="not KG actions"):
        ctx.decision.plan_commit(pid, eid, "deferred", None, "r", ["CUResource:036"], None)


# ------------------------------------------------------------------ contamination

def test_early_treatment_disclosure_permanently_contaminates(ctx):
    pid, eid = _case(ctx)
    leak = ctx.clinical.submit_observations(pid, eid, [
        {"text": "synthetic case report: treated with topical antifungal drops hourly", "category": "treatment_report", "status": "reported_present"},
    ], "operator")["recorded"][0]
    state = ctx.store.get_state(pid, eid)
    assert state.contamination.contaminated_by_disclosed_treatment is True
    assert state.contamination.first_contaminating_event_id == leak["event_id"]
    assert state.contamination.first_contaminating_seq == state.last_seq
    assert state.contamination.first_contaminating_category == "treatment_report"
    plan, rec = _recommended_plan(ctx, pid, eid)
    assert rec["contaminated_by_disclosed_treatment"] is True and rec["first_contaminating_event_id"] == leak["event_id"]
    assert plan["contamination"]["contaminated_by_disclosed_treatment"] is True
    assert any("contaminated_by_disclosed_treatment" in w for w in plan["warnings"])
    # permanence: a later re-commit and a later recommendation stay contaminated
    later = ctx.decision.plan_commit(pid, eid, "deferred", None, "synthetic re-commit", None, "gap")
    assert later["contamination"]["contaminated_by_disclosed_treatment"] is True
    rec2 = ctx.decision.recommend(pid, eid, "Bacterial keratitis", ["CUAction:034"], None)
    assert rec2["contaminated_by_disclosed_treatment"] is True
    st = ctx.store.get_state(pid, eid)
    assert all(c["contaminated_by_disclosed_treatment"] for c in st.plan_commits)
    assert all(r["contaminated_by_disclosed_treatment"] for r in st.recommendations)
    assert st.contamination.first_contaminating_event_id == leak["event_id"]   # first event is retained, never overwritten


def test_reported_treatment_after_commit_does_not_contaminate(ctx):
    pid, eid = _case(ctx)
    plan, rec = _recommended_plan(ctx, pid, eid)
    ctx.clinical.transition(pid, eid, "treatment", None, "operator")
    ctx.clinical.submit_observations(pid, eid, [
        {"text": "synthetic case report: treated with topical antibiotic therapy", "category": "treatment_report", "status": "reported_present"},
        {"text": "synthetic case report: improved to synthetic acuity at two weeks", "category": "outcome_report", "status": "reported_present"},
    ], "operator")
    state = ctx.store.get_state(pid, eid)
    assert state.contamination.contaminated_by_disclosed_treatment is False
    assert state.contamination.preceded_by_treatment_disclosure is True
    assert len(state.treatment_disclosures) == 2 and all(d["before_first_plan"] is False for d in state.treatment_disclosures)
    assert state.plan_commits[0]["contaminated_by_disclosed_treatment"] is False
    assert state.recommendations[0]["contaminated_by_disclosed_treatment"] is False
    # a therapy action is still never "completed" by a treatment_report
    assert state.actions["CUAction:035"].lifecycle.value == "proposed"
    # a re-commit after disclosure is flagged as informed by it, yet the run stays clean and the first plan is unchanged
    later = ctx.decision.plan_commit(pid, eid, "deferred", None, "synthetic post-hoc", None, "gap")
    assert later["contamination"]["contaminated_by_disclosed_treatment"] is False
    assert later["contamination"]["preceded_by_treatment_disclosure"] is True
    assert ctx.store.get_state(pid, eid).plan_commits[0]["event_id"] == plan["event_id"]


def test_advisory_lexical_detector_flags_undeclared_pre_plan_disclosure(ctx):
    pid, eid = _case(ctx)
    ctx.clinical.submit_observations(pid, eid, [
        {"text": "synthetic note: patient was started on Natamycin drops before referral", "category": "history", "status": "reported_present"},
    ], "operator")
    report = ctx.decision.contamination_report(pid, eid)
    assert report["contaminated_by_disclosed_treatment"] is False            # category-based detection did not fire
    sus = report["suspected_undeclared_disclosures_before_plan"]
    assert len(sus) == 1 and "natamycin" in sus[0]["matched"] and "started on" in sus[0]["matched"]
    assert "ADVISORY" in sus[0]["note"]
    plan, _ = _recommended_plan(ctx, pid, eid)
    assert any("lexically resemble" in w for w in plan["warnings"])
    # observations after the plan are never suspected
    ctx.clinical.submit_observations(pid, eid, [{"text": "then treated with synthetic regimen", "category": "other",
                                                 "status": "reported_present"}], "operator")
    assert len(ctx.decision.contamination_report(pid, eid)["suspected_undeclared_disclosures_before_plan"]) == 1


# ------------------------------------------------------------------ readiness vs completion vs closure

def test_readiness_false_does_not_block_plan_commit_or_finalization(ctx):
    pid, eid = _case(ctx)
    readiness = ctx.decision.readiness_check(pid, eid)
    assert readiness["sufficient_to_act"] is False and "high_concern_untested" in readiness["criteria_not_configured"]
    plan, _ = _recommended_plan(ctx, pid, eid)
    assert plan["readiness_snapshot"]["sufficient_to_act"] is False
    fin = ctx.decision.case_finalize(pid, eid, True, [], "synthetic summary")
    assert fin["decision_readiness"]["sufficient_to_act"] is False
    assert fin["case_completion"]["finalized"] is True
    assert ctx.store.get_state(pid, eid).finalized is True


def test_finalization_distinguishes_readiness_from_information_exhaustion(ctx):
    pid, eid = _case(ctx)
    ctx.clinical.submit_observations(pid, eid, [{"text": "synthetic unmapped finding", "category": "exam", "status": "unknown"}], "operator")
    _recommended_plan(ctx, pid, eid)
    before = ctx.decision.readiness_check(pid, eid)
    assert "additional_information_required" in before["uncertainty_state"]
    assert before["case_completion"]["finalized"] is False and before["case_completion"]["information_exhausted"] is None
    with pytest.raises(InvalidEvent, match="remaining"):
        ctx.decision.case_finalize(pid, eid, False, [], None)
    fin = ctx.decision.case_finalize(pid, eid, True, ["synthetic taper schedule not reported"], None)
    assert set(fin) >= {"case_completion", "decision_readiness", "prospective_plan", "contamination", "encounter_closure"}
    assert fin["case_completion"]["information_exhausted"] is True
    assert fin["decision_readiness"]["sufficient_to_act"] is False
    assert "high_concern_untested" in fin["decision_readiness"]["criteria_not_configured"]
    assert fin["encounter_closure"]["closed"] is False
    assert "no_further_case_information_available" in fin["uncertainty_state"]
    assert "additional_information_required" not in fin["uncertainty_state"]
    after = ctx.decision.readiness_check(pid, eid)
    assert after["case_completion"]["information_exhausted"] is True and after["sufficient_to_act"] is False
    assert "limitation, not" in after["separation_note"]


def test_closure_requires_finalization_in_development_mode(ctx):
    pid, eid = _case(ctx)
    with pytest.raises(InvalidEvent, match="plan_commit"):
        ctx.decision.case_finalize(pid, eid, True, [], None)
    _recommended_plan(ctx, pid, eid)
    with pytest.raises(InvalidEvent, match="case_finalize first"):
        ctx.clinical.encounter_close(pid, eid, "synthetic done", "operator")
    ctx.decision.case_finalize(pid, eid, True, [], None)
    closed = ctx.clinical.encounter_close(pid, eid, "synthetic done", "operator")
    assert closed["closed"] is True
    st = ctx.store.get_state(pid, eid)
    assert st.closed and st.finalized and st.active_plan_event_id
    trail = ctx.clinical.audit_trail(pid, eid)
    types = [c["type"] for c in trail["chain"]]
    assert types[-3:] == ["plan_committed", "case_finalized", "closure"] or types[-1] == "closure"
    assert any(c["summary"].get("recommendation_status") == "recommended" for c in trail["chain"])


def test_live_mode_keeps_plain_stage_graph(ctx):
    pid, eid = _case(ctx, mode="live", name="Synthetic Live Patient")
    ctx.clinical.transition(pid, eid, "treatment", None, "operator")
    ctx.clinical.transition(pid, eid, "monitoring", None, "operator")
    ctx.clinical.transition(pid, eid, "follow_up", None, "operator")
    closed = ctx.clinical.encounter_close(pid, eid, "live close", "operator")
    assert closed["closed"] is True
    st = ctx.store.get_state(pid, eid)
    assert st.active_plan_event_id is None and st.finalized is False
    # illegal graph edges are still rejected in live mode
    pid2, eid2 = _case(ctx, mode="live", name="Synthetic Live Two")
    with pytest.raises(IllegalTransition):
        ctx.clinical.transition(pid2, eid2, "closure", None, "operator")


# ------------------------------------------------------------------ server surface

def test_tools_registered_and_round_trip_through_mcp(ctx):
    app = build_app(ctx)
    assert {"plan_commit", "case_finalize"} <= set(app.registry)
    import asyncio

    def call(name, **kw):
        async def run():
            res = await app.call_tool(name, kw)
            content = res[0] if isinstance(res, tuple) else res
            text = content[0].text if isinstance(content, list) else content
            return json.loads(text) if isinstance(text, str) else text
        return asyncio.run(run())

    pid, eid = _case(ctx)
    bad = call("workflow_transition", patient_id=pid, encounter_id=eid, to_stage="treatment")
    assert bad["ok"] is False and "plan_commit" in bad["errors"][0]
    rec = call("rx_recommend", patient_id=pid, encounter_id=eid, disease_ref="Fungal keratitis", action_refs=["CUAction:035"])
    assert rec["ok"] and rec["data"]["contaminated_by_disclosed_treatment"] is False
    plan = call("plan_commit", patient_id=pid, encounter_id=eid, recommendation_status="recommended",
                recommendation_event_ids=[rec["data"]["event_id"]], monitoring_gap="synthetic gap")
    assert plan["ok"] and plan["data"]["is_first_plan"] is True and plan["provenance"][0]["tier"] == "model_inference"
    assert any("provisional" in w for w in plan["warnings"])
    ok = call("workflow_transition", patient_id=pid, encounter_id=eid, to_stage="treatment")
    assert ok["ok"]
    obs = call("obs_submit", patient_id=pid, encounter_id=eid, observations=[
        {"text": "synthetic reported course: treated with synthetic drops", "category": "treatment_report", "status": "reported_present"}])
    assert obs["ok"]
    fin = call("case_finalize", patient_id=pid, encounter_id=eid, information_exhausted=True)
    assert fin["ok"] and fin["data"]["contamination"]["contaminated_by_disclosed_treatment"] is False
    assert fin["data"]["prospective_plan"]["reported_course_recorded_after_plan"][0]["category"] == "treatment_report"
    assert call("encounter_close", patient_id=pid, encounter_id=eid, closure_reason="synthetic")["ok"]
    vocab = call("encounter_state", patient_id=pid, encounter_id=eid, sections=["contamination", "plan_commits", "finalization"])
    assert vocab["ok"] and vocab["data"]["state"]["finalization"]["information_exhausted"] is True


def test_host_instructions_cover_checkpoint_and_tool_economy():
    for phrase in ("plan_commit", "treatment_report", "outcome_report", "case_finalize", "do not re-resolve",
                   "Omit mapped_value", "Never ask what treatment was given", "sufficient_to_act=false is valid"):
        assert phrase in HOST_INSTRUCTIONS, phrase


def test_no_legacy_scenario_files_are_read():
    """The server and these tests must not read the legacy scenario directory or its JSON files."""
    forbidden = re.compile(r"cdss_mcp_server/scenarios|floor\.json|simulation\.json|evaluation\.json")
    offenders = []
    for path in list((ROOT / "src").rglob("*.py")) + [Path(__file__)] + list((ROOT / "config").glob("*.yaml")):
        text = path.read_text()
        for i, line in enumerate(text.splitlines(), 1):
            if forbidden.search(line) and "forbidden = re.compile" not in line:
                offenders.append(f"{path.relative_to(ROOT)}:{i}")
    assert offenders == [], offenders
