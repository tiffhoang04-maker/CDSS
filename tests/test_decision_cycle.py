"""Decision cycles: blind diagnostic proposal before results, complication reassessment, numbered decision points.
All data is SYNTHETIC; no scenario files are read."""
import json
from pathlib import Path

import pytest

from cdss.kg.reader import FixtureKGReader
from cdss.server.app import HOST_INSTRUCTIONS
from cdss.server.context import build_context
from cdss.settings import Settings
from cdss.services.decision import DecisionError
from cdss.store.interface import InvalidEvent
from cdss.store.sqlite_store import SQLiteStore

ROOT = Path(__file__).resolve().parents[1]
FIX = Path(__file__).parent / "fixtures" / "synthetic_graph.json"
CFG = str(ROOT / "config")


@pytest.fixture
def ctx(tmp_path):
    reader = FixtureKGReader(json.loads(FIX.read_text()))
    store = SQLiteStore(tmp_path / "cycle.sqlite3", code_version="test-cycle")
    context = build_context(Settings(), reader=reader, store=store, config_dir=CFG, kg_fingerprint="fixture@cycle")
    yield context
    store.close()


def _presentation(ctx, mode="retrospective_benchmark"):
    cl = ctx.clinical
    pid = cl.patient_create({"display_name": "Synthetic Cycle Patient"})["patient_id"]
    eid = cl.encounter_open(pid, mode=mode, presenting_complaint="synthetic non-healing epithelial defect")["encounter_id"]
    cl.submit_observations(pid, eid, [{"text": "Hypopyon", "category": "exam", "status": "reported_present"}], "operator")
    cl.transition(pid, eid, "assessment", None, "operator")
    return pid, eid


CULTURE = {"action_ref": "ExMCaction:39", "documentation_status": "result_recorded",
           "verbatim_result": "SYNTHETIC: yeast-like growth", "structured": {"growth": "growth"}}


# ------------------------------------------------------------------ batch 1: blind diagnostic proposal

def test_result_rejected_until_a_differential_is_recorded_in_benchmark_mode(ctx):
    pid, eid = _presentation(ctx)
    with pytest.raises(InvalidEvent, match="dx_propose_differential"):
        ctx.clinical.submit_result(pid, eid, dict(CULTURE), "harness")
    assert ctx.store.get_state(pid, eid).actions == {}
    ctx.clinical.propose_differential(pid, eid, [{"disease_ref": "Fungal keratitis", "rank": 1}])
    accepted = ctx.clinical.submit_result(pid, eid, dict(CULTURE), "harness")
    assert accepted["accepted"] is True


def test_result_ledger_records_whether_the_action_was_proposed_blind(ctx):
    pid, eid = _presentation(ctx)
    ctx.clinical.propose_differential(pid, eid, [{"disease_ref": "Fungal keratitis", "rank": 1}])
    ctx.clinical.propose_actions(pid, eid, ["ExMCaction:39"], "synthetic workup")
    proposed = ctx.clinical.submit_result(pid, eid, dict(CULTURE), "harness")
    assert proposed["proposed_before_result"] is True
    unproposed = ctx.clinical.submit_result(pid, eid, {"action_ref": "ExMCaction:60", "documentation_status": "result_recorded",
                                                       "verbatim_result": "SYNTHETIC: negative", "structured": {}}, "harness")
    assert unproposed["proposed_before_result"] is False
    assert any("not proposed" in n for n in unproposed["notes"])
    st = ctx.store.get_state(pid, eid)
    assert st.actions["ExMCaction:39"].proposed_before_result is True
    assert st.actions["ExMCaction:60"].proposed_before_result is False


def test_live_mode_accepts_results_without_a_differential(ctx):
    pid, eid = _presentation(ctx, mode="live")
    assert ctx.clinical.submit_result(pid, eid, dict(CULTURE), "harness")["accepted"] is True


def test_result_like_text_in_obs_submit_is_flagged_advisory(ctx):
    pid, eid = _presentation(ctx)
    out = ctx.clinical.submit_observations(pid, eid, [
        {"text": "Culture from the right corneal ulcer grew a synthetic yeast", "category": "other", "status": "reported_present"},
        {"text": "Rheumatoid factor screening was negative", "category": "other", "status": "reported_absent"},
        {"text": "Mild conjunctival hyperemia", "category": "exam", "status": "reported_present"},
    ], "operator")
    flagged = out["possible_assessment_results"]
    assert len(flagged) == 2
    assert all("obs_submit_result" in f["note"] for f in flagged)
    assert any("ExMCaction:39" in f["candidate_actions"] for f in flagged)   # culture action suggested for the culture sentence


def test_host_instructions_and_runner_require_the_blind_workup():
    assert "before the diagnostic results" in HOST_INSTRUCTIONS.lower() or "before diagnostic results" in HOST_INSTRUCTIONS.lower()
    assert "action_propose" in HOST_INSTRUCTIONS
    assert "empiric treatment" in HOST_INSTRUCTIONS and "defer treatment until results" in HOST_INSTRUCTIONS   # day-1 plan is a decision point
    script = (ROOT / "scripts" / "run_cdss_case.sh").read_text()
    assert "clinical_host_instructions" in script
    assert "treatment_report" not in script      # the protocol lives in the server prompt, not in the runner paragraph


# ------------------------------------------------------------------ batch 2: complication reassessment

def _committed_case(ctx, mode="retrospective_benchmark"):
    pid, eid = _presentation(ctx, mode)
    ctx.clinical.propose_differential(pid, eid, [{"disease_ref": "Fungal keratitis", "rank": 1}])
    ctx.clinical.propose_actions(pid, eid, ["ExMCaction:39"], "synthetic workup")
    ctx.clinical.submit_result(pid, eid, dict(CULTURE), "harness")
    rec = ctx.decision.recommend(pid, eid, "Fungal keratitis", ["CUAction:035"], "synthetic")
    plan = ctx.decision.plan_commit(pid, eid, "recommended", [rec["event_id"]], None, None, "synthetic monitoring gap")
    return pid, eid, plan


def test_new_exam_finding_after_plan_requires_a_superseding_plan_before_finalization(ctx):
    pid, eid, plan = _committed_case(ctx)
    ctx.clinical.submit_observations(pid, eid, [
        {"text": "synthetic reported course: therapeutic lens placed", "category": "treatment_report", "status": "reported_present"}], "operator")
    assert ctx.store.get_state(pid, eid).reassessment_pending is False       # treatment reports alone do not reopen the cycle
    out = ctx.clinical.submit_observations(pid, eid, [
        {"text": "Hypopyon", "category": "exam", "status": "reported_present"},
        {"text": "synthetic abrupt pressure rise", "category": "exam", "status": "reported_present"}], "operator")
    assert out["reassessment_required"] is True
    st = ctx.store.get_state(pid, eid)
    assert st.reassessment_pending is True and len(st.new_information_after_plan) == 2
    with pytest.raises(InvalidEvent, match="superseding plan"):
        ctx.decision.case_finalize(pid, eid, True, [], None)
    second = ctx.decision.plan_commit(pid, eid, "deferred", None, "synthetic: reassess after new findings", ["ExMCaction:34"], None)
    assert second["supersedes_plan_event_id"] == plan["event_id"]
    assert sorted(second["addresses_event_ids"]) == sorted(st.new_information_after_plan)
    st2 = ctx.store.get_state(pid, eid)
    assert st2.reassessment_pending is False and st2.new_information_after_plan == []
    assert ctx.decision.case_finalize(pid, eid, True, [], None)["case_completion"]["finalized"] is True


def test_new_result_after_plan_also_reopens_the_cycle(ctx):
    pid, eid, _ = _committed_case(ctx)
    late = ctx.clinical.submit_result(pid, eid, {"action_ref": "ExMCaction:60", "documentation_status": "result_recorded",
                                                 "verbatim_result": "SYNTHETIC late molecular result", "structured": {}}, "harness")
    assert late["accepted"] is True
    st = ctx.store.get_state(pid, eid)
    assert st.reassessment_pending is True and st.new_information_after_plan == [late["event_id"]]


def test_end_state_outcome_reports_do_not_reopen_the_cycle(ctx):
    pid, eid, _ = _committed_case(ctx)
    out = ctx.clinical.submit_observations(pid, eid, [
        {"text": "synthetic reported course: antifungal drops given", "category": "treatment_report", "status": "reported_present"},
        {"text": "At one month the lesion had healed and acuity was 20/20", "category": "outcome_report", "status": "reported_present"}], "operator")
    assert out["reassessment_required"] is False and out["possible_new_findings"] == []
    assert ctx.store.get_state(pid, eid).reassessment_pending is False
    assert ctx.decision.case_finalize(pid, eid, True, [], None)["case_completion"]["finalized"] is True


def test_outcome_report_that_reads_like_a_complication_is_flagged_advisory_only(ctx):
    pid, eid, _ = _committed_case(ctx)
    out = ctx.clinical.submit_observations(pid, eid, [
        {"text": "Sterile uveitis developed and intraocular pressure abruptly increased", "category": "outcome_report", "status": "reported_present"},
        {"text": "At four months the wound size had increased in both eyes", "category": "outcome_report", "status": "reported_present"}], "operator")
    flagged = out["possible_new_findings"]
    assert len(flagged) == 2 and all("exam" in f["note"] for f in flagged)
    assert ctx.store.get_state(pid, eid).reassessment_pending is False       # advisory: reports are never re-typed by the server


def test_live_mode_has_no_reassessment_gate(ctx):
    pid, eid, _ = _committed_case(ctx, mode="live")
    ctx.clinical.submit_observations(pid, eid, [{"text": "Hypopyon", "category": "exam", "status": "reported_present"}], "operator")
    assert ctx.decision.case_finalize(pid, eid, True, [], None)["case_completion"]["finalized"] is True


# ------------------------------------------------------------------ batch 3: numbered decision points

def test_finalize_associates_reported_course_with_the_plan_it_answers(ctx):
    pid, eid, plan1 = _committed_case(ctx)
    assert plan1["decision_point"] == 1
    tr1 = ctx.clinical.submit_observations(pid, eid, [
        {"text": "synthetic course 1: antifungal drops given", "category": "treatment_report", "status": "reported_present"}], "operator")["recorded"][0]
    finding = ctx.clinical.submit_observations(pid, eid, [
        {"text": "Hypopyon", "category": "exam", "status": "reported_present"}], "operator")["recorded"][0]
    plan2 = ctx.decision.plan_commit(pid, eid, "escalated", None, "synthetic: complication, expert review", ["ExMCaction:34"], None)
    assert plan2["decision_point"] == 2 and plan2["addresses_event_ids"] == [finding["event_id"]]
    tr2 = ctx.clinical.submit_observations(pid, eid, [
        {"text": "synthetic course 2: pressure-lowering drops given", "category": "treatment_report", "status": "reported_present"},
        {"text": "At four months the defect had healed", "category": "outcome_report", "status": "reported_present"}], "operator")["recorded"]
    fin = ctx.decision.case_finalize(pid, eid, True, [], None)
    dps = fin["decision_points"]
    assert [d["decision_point"] for d in dps] == [1, 2]
    assert dps[0]["plan_event_id"] == plan1["event_id"] and dps[0]["recommendation_status"] == "recommended"
    assert [r["event_id"] for r in dps[0]["reported_course"]] == [tr1["event_id"]]
    assert dps[0]["new_findings_after"] == [finding["event_id"]]
    assert dps[1]["recommendation_status"] == "escalated" and dps[1]["addresses_event_ids"] == [finding["event_id"]]
    assert sorted(r["event_id"] for r in dps[1]["reported_course"]) == sorted(r["event_id"] for r in tr2)
    assert {r["category"] for r in dps[1]["reported_course"]} == {"treatment_report", "outcome_report"}
    assert fin["pre_plan_disclosures"] == []
    st = ctx.store.get_state(pid, eid)
    assert [c["decision_point"] for c in st.plan_commits] == [1, 2]


def test_finalize_lists_pre_plan_disclosures_separately(ctx):
    pid, eid = _presentation(ctx)
    ctx.clinical.propose_differential(pid, eid, [{"disease_ref": "Fungal keratitis", "rank": 1}])
    leak = ctx.clinical.submit_observations(pid, eid, [
        {"text": "synthetic leak: antifungal drops given", "category": "treatment_report", "status": "reported_present"}], "operator")["recorded"][0]
    ctx.decision.plan_commit(pid, eid, "deferred", None, "synthetic", None, "gap")
    fin = ctx.decision.case_finalize(pid, eid, True, [], None)
    assert [r["event_id"] for r in fin["pre_plan_disclosures"]] == [leak["event_id"]]
    assert fin["decision_points"][0]["reported_course"] == []
    assert fin["decision_points"][0]["contaminated_by_disclosed_treatment"] is True


# ------------------------------------------------------------------ batch 4: compact retrieval, documented profiles

def _call(app, name, **kw):
    import asyncio

    async def run():
        res = await app.call_tool(name, kw)
        content = res[0] if isinstance(res, tuple) else res
        text = content[0].text if isinstance(content, list) else content
        return json.loads(text) if isinstance(text, str) else text
    return asyncio.run(run())


def test_retrieval_tools_default_to_compact_output(ctx):
    from cdss.server.app import build_app
    app = build_app(ctx)
    compact = _call(app, "kg_actions_for_targets", target_refs=["CUdisease:005"])
    full = _call(app, "kg_actions_for_targets", target_refs=["CUdisease:005"], detail="full")
    assert compact["ok"] and full["ok"]
    assert compact["data"]["detail"] == "compact" and full["data"]["detail"] == "full"
    assert {a["action_id"] for a in compact["data"]["actions"]} == {a["action_id"] for a in full["data"]["actions"]}
    c = next(a for a in compact["data"]["actions"] if a["action_id"] == "ExMCaction:39")
    assert set(c) >= {"action_id", "name", "pathways", "disease_specific", "resources", "workflow_stages"}
    assert "retrieval_explanation" not in c and "source_provenance" not in c and "supporting_evidence" not in c
    assert isinstance(c["resources"], dict) and all(isinstance(v, (list, dict)) for v in c["resources"].values())
    assert len(json.dumps(compact["data"])) < 0.5 * len(json.dumps(full["data"]))
    tx = _call(app, "kg_treatments_for_disease", disease_ref="Fungal keratitis")
    assert tx["ok"] and tx["data"]["detail"] == "compact" and tx["data"]["direct_treatment_action_count"] >= 1
    t = next(a for a in tx["data"]["actions"] if a["action_id"] == "CUAction:035")
    assert t["disease_specific"] is True and "Natamycin" in json.dumps(t["resources"])
    assert "literature_occurrences" not in json.dumps(tx["data"])
    tx_full = _call(app, "kg_treatments_for_disease", disease_ref="Fungal keratitis", detail="full")
    assert "retrieval_explanation" in json.dumps(tx_full["data"]["actions"][0])


def test_encounter_open_documents_and_validates_profiles(ctx):
    from cdss.server.app import build_app
    from cdss.services.clinical import ClinicalError
    app = build_app(ctx)
    desc = app._tool_manager.get_tool("encounter_open").description
    assert "not_applicable" in desc and "retrospective_benchmark" in desc and "live" in desc
    pid = ctx.clinical.patient_create({"display_name": "Synthetic Profile"})["patient_id"]
    opened = ctx.clinical.encounter_open(pid, operator_profile="clinical_development_case")   # unknown profile: fall back, warn
    assert opened["operator_profile"] == "not_applicable" and any("not_applicable" in w for w in opened["warnings"])
    with pytest.raises(ClinicalError, match="retrospective_benchmark"):
        ctx.clinical.encounter_open(pid, mode="development")


# ------------------------------------------------------------------ batch 5: grounding policy for reports and sentences

def test_report_categories_are_never_grounded(ctx):
    pid, eid, _ = _committed_case(ctx)
    out = ctx.clinical.submit_observations(pid, eid, [
        {"text": "Hypopyon", "category": "treatment_report", "status": "reported_present"},      # exact phenotype name, still not grounded
        {"text": "Hypopyon", "category": "outcome_report", "status": "reported_present"},
    ], "operator")
    assert all(r["grounded_ref"] is None and r["grounding_status"] == "not_attempted" for r in out["recorded"])
    assert out["recorded"][0]["suggested_terms"] == [] and out["recorded"][1]["suggested_terms"] == []


def test_sentence_observations_get_narrow_term_suggestions_without_auto_grounding(ctx):
    pid, eid = _presentation(ctx)
    out = ctx.clinical.submit_observations(pid, eid, [
        {"text": "Hypopyon developed in the right eye after the procedure", "category": "exam", "status": "reported_present",
         "detail": "SYNTHETIC: noted at the one-week visit"},
    ], "operator")
    rec = out["recorded"][0]
    assert rec["grounded_ref"] is None                                      # the sentence itself is not a KG concept
    assert rec["suggested_terms"] == [{"span": "Hypopyon", "ref": "HP:0031615", "name": "Hypopyon", "node_type": "phenotype"}]
    assert "re-record" in rec["suggestion_note"]
    ev = next(e for e in ctx.store.list_events(pid, eid) if e.event_id == rec["event_id"])
    assert ev.payload["detail"] == "SYNTHETIC: noted at the one-week visit"
    assert ctx.store.get_state(pid, eid).observations[f"text:{'hypopyon developed in the right eye after the procedure'}"].grounded_ref is None


def test_term_suggestions_do_not_produce_misleading_matches(ctx):
    pid, eid = _presentation(ctx)
    out = ctx.clinical.submit_observations(pid, eid, [
        {"text": "Oral ulcer present in the mouth", "category": "exam", "status": "reported_present"},
        {"text": "Sterile uveitis developed and intraocular pressure abruptly increased", "category": "exam", "status": "reported_present"},
        {"text": "Corneal perforation was not observed", "category": "exam", "status": "reported_absent"},
    ], "operator")
    recs = {r["text"]: r for r in out["recorded"]}
    assert recs["Oral ulcer present in the mouth"]["suggested_terms"] == []           # must not suggest corneal ulcer or corneal perforation
    assert recs["Sterile uveitis developed and intraocular pressure abruptly increased"]["suggested_terms"] == []
    # a complete multi-token KG name inside the sentence grounds the sentence itself (embedded-name rule); no suggestion needed
    perf = recs["Corneal perforation was not observed"]
    assert perf["grounded_ref"] == "HP:0100583" and perf["suggested_terms"] == []


# ------------------------------------------------------------------ run 5 fixes: readable vocabulary errors, timepoints

def test_observation_vocabulary_errors_list_the_allowed_values(ctx):
    from cdss.services.clinical import ClinicalError
    pid, eid = _presentation(ctx)
    with pytest.raises(ClinicalError) as bad_status:
        ctx.clinical.submit_observations(pid, eid, [{"text": "Hypopyon", "category": "exam", "status": "present"}], "operator")
    assert "reported_present" in str(bad_status.value) and "not_documented_in_source" in str(bad_status.value)
    with pytest.raises(ClinicalError) as bad_cat:
        ctx.clinical.submit_observations(pid, eid, [{"text": "Hypopyon", "category": "finding", "status": "reported_present"}], "operator")
    assert "treatment_report" in str(bad_cat.value) and "exam" in str(bad_cat.value)
    assert ctx.store.get_state(pid, eid).last_seq == 3          # nothing was recorded by the failed calls (opened + 1 obs + transition)


def test_timepoint_is_stored_on_observations_and_results_and_shown_in_audit(ctx):
    pid, eid = _presentation(ctx)
    obs = ctx.clinical.submit_observations(pid, eid, [
        {"text": "Hypopyon", "category": "exam", "status": "reported_present", "timepoint": "day 2"}], "operator")["recorded"][0]
    ctx.clinical.propose_differential(pid, eid, [{"disease_ref": "Fungal keratitis", "rank": 1}])
    res = ctx.clinical.submit_result(pid, eid, {**CULTURE, "timepoint": "day 2"}, "harness")
    events = {e.event_id: e for e in ctx.store.list_events(pid, eid)}
    assert events[obs["event_id"]].payload["timepoint"] == "day 2"
    assert events[res["event_id"]].payload["timepoint"] == "day 2"
    trail = ctx.clinical.audit_trail(pid, eid)
    assert sum(1 for c in trail["chain"] if c["summary"].get("timepoint") == "day 2") == 2
    st = ctx.store.get_state(pid, eid)
    assert st.observations["HP:0031615"].timepoint == "day 2"


# ------------------------------------------------------------------ run 6 fixes: uncertainty split, vocabulary tolerance, intake, safety fields

def test_ungrounded_text_is_unresolved_observations_not_additional_information(ctx):
    pid, eid = _presentation(ctx)
    ctx.clinical.submit_observations(pid, eid, [
        {"text": "synthetic unmapped exam finding", "category": "exam", "status": "reported_present"}], "operator")
    cov = ctx.decision.coverage_report(pid, eid)
    assert "unresolved_observations" in cov["uncertainty_state"]
    assert "additional_information_required" not in cov["uncertainty_state"]
    ctx.clinical.submit_observations(pid, eid, [
        {"text": "contact lens wear", "category": "history", "status": "unknown"}], "operator")   # a genuinely unknown fact
    cov = ctx.decision.coverage_report(pid, eid)
    assert "additional_information_required" in cov["uncertainty_state"] and "unresolved_observations" in cov["uncertainty_state"]
    assert cov["ask_about"] == [{"text": "contact lens wear", "observation_status": "unknown", "event_id": cov["gaps"]["observations_without_assessment"][0]["event_id"]}]


def test_vocabulary_tolerance_for_detail_status_and_verdict(ctx):
    from cdss.server.app import build_app
    from cdss.services.clinical import ClinicalError
    app = build_app(ctx)
    out = _call(app, "kg_actions_for_targets", target_refs=["CUdisease:005"], detail="summary")
    assert out["ok"] and out["data"]["detail"] == "compact" and any("summary" in w for w in out["warnings"])
    pid, eid = _presentation(ctx)
    ctx.clinical.propose_differential(pid, eid, [{"disease_ref": "Fungal keratitis", "rank": 1}])
    with pytest.raises(DecisionError, match="recommended"):
        ctx.decision.plan_commit(pid, eid, "recommend", None, None, None, "gap")
    with pytest.raises(ClinicalError, match="SUPPORTS"):
        ctx.clinical.record_evidence(pid, eid, "Fungal keratitis", [], "supports", None)


def test_intake_aliases_and_exposure_field(ctx):
    p = ctx.clinical.patient_create({"age": 59, "gender": "male", "occupation": "fisherman", "medications": ["synthetic drop"]})
    f = p["fields"]
    assert f["age_years"]["value"] == 59 and f["sex"]["value"] == "male"
    assert f["occupation_or_exposure"]["value"] == "fisherman" and f["current_medications"]["value"] == ["synthetic drop"]
    assert "aliases" in p and p["aliases"] == {"age": "age_years", "gender": "sex", "occupation": "occupation_or_exposure", "medications": "current_medications"}


def test_safety_intake_statuses_are_surfaced_on_recommend_and_plan(ctx):
    pid, eid = _presentation(ctx)
    ctx.clinical.propose_differential(pid, eid, [{"disease_ref": "Fungal keratitis", "rank": 1}])
    rec = ctx.decision.recommend(pid, eid, "Fungal keratitis", ["CUAction:035"], "synthetic")
    assert rec["safety_intake"] == {"allergies": "not_yet_asked", "current_medications": "not_yet_asked"}
    assert any("not_yet_asked" in w for w in rec["safety_warnings"])
    plan = ctx.decision.plan_commit(pid, eid, "recommended", [rec["event_id"]], None, None, "gap")
    assert plan["safety_intake"] == {"allergies": "not_yet_asked", "current_medications": "not_yet_asked"}
    assert any("allergies" in w and "current_medications" in w for w in plan["warnings"])
    ctx.clinical.patient_update(pid, {"allergies": {"status": "explicitly_absent"}, "current_medications": {"status": "not_documented_in_source"}},
                                reason="asked at intake")
    rec2 = ctx.decision.recommend(pid, eid, "Fungal keratitis", ["CUAction:035"], "synthetic", force_new=True)
    assert rec2["safety_intake"] == {"allergies": "explicitly_absent", "current_medications": "not_documented_in_source"}
    assert rec2["safety_warnings"] == []          # asked and answered, even as 'not documented', is acceptable


def test_host_instructions_ask_the_safety_intake_once():
    assert "allergies" in HOST_INSTRUCTIONS and "current medications" in HOST_INSTRUCTIONS
    assert "once" in HOST_INSTRUCTIONS and "not_documented_in_source" in HOST_INSTRUCTIONS


# ------------------------------------------------------------------ run 7 fixes: allergy items, profile fallback, result words

def test_allergy_items_must_name_an_agent_and_statuses_go_on_the_field(ctx):
    from cdss.services.clinical import ClinicalError
    with pytest.raises(ClinicalError, match="agent"):
        ctx.clinical.patient_create({"allergies": [{"status": "not_documented_in_source"}]})
    ok = ctx.clinical.patient_create({"allergies": {"status": "not_documented_in_source"}})
    assert ok["fields"]["allergies"]["status"] == "not_documented_in_source" and ok["fields"]["allergies"]["value"] is None
    ok2 = ctx.clinical.patient_create({"allergies": [{"agent": "synthetic agent", "reaction": "synthetic"}]})
    assert ok2["fields"]["allergies"]["value"][0]["agent"] == "synthetic agent"


def test_unknown_operator_profile_falls_back_with_a_warning(ctx):
    pid = ctx.clinical.patient_create({"display_name": "Synthetic Profile Fallback"})["patient_id"]
    out = ctx.clinical.encounter_open(pid, operator_profile="clinical_host")
    assert out["operator_profile"] == "not_applicable"
    assert any("clinical_host" in w and "not_applicable" in w for w in out["warnings"])
    from cdss.services.clinical import ClinicalError
    with pytest.raises(ClinicalError, match="retrospective_benchmark"):      # mode is still strict: it changes server behaviour
        ctx.clinical.encounter_open(pid, mode="development")


def test_result_like_detector_catches_quantitative_test_phrasing(ctx):
    pid, eid = _presentation(ctx)
    out = ctx.clinical.submit_observations(pid, eid, [
        {"text": "Decreased Schirmer test 5 mm both eyes", "category": "exam", "status": "reported_present"},
        {"text": "Tear film break-up time reduced to 5 seconds", "category": "exam", "status": "reported_present"},
        {"text": "Mild conjunctival hyperemia", "category": "exam", "status": "reported_present"},
    ], "operator")
    flagged = {f["text"]: f for f in out["possible_assessment_results"]}
    assert len(flagged) == 2 and "Mild conjunctival hyperemia" not in flagged
    assert "CUAction:040" in flagged["Decreased Schirmer test 5 mm both eyes"]["candidate_actions"]
    assert "CUAction:041" in flagged["Tear film break-up time reduced to 5 seconds"]["candidate_actions"]


# ------------------------------------------------------------------ run 8 fixes: prior treatment, end-state ack, intake strings, result errors,
# ------------------------------------------------------------------ retrieval ordering, rank-1 rationale

def test_prior_treatment_before_first_plan_is_not_contamination(ctx):
    pid, eid = _presentation(ctx)
    out = ctx.clinical.submit_observations(pid, eid, [
        {"text": "Moxifloxacin", "category": "prior_treatment", "status": "reported_present", "timepoint": "current at presentation"}], "operator")
    assert out["recorded"][0]["grounding_status"] == "not_attempted"
    st = ctx.store.get_state(pid, eid)
    assert st.contamination.contaminated_by_disclosed_treatment is False and st.treatment_disclosures == []
    assert st.reassessment_pending is False
    ctx.clinical.propose_differential(pid, eid, [{"disease_ref": "Fungal keratitis", "rank": 1, "rationale": "synthetic"}])
    rec = ctx.decision.recommend(pid, eid, "Fungal keratitis", ["CUAction:035"], "synthetic")
    assert rec["contaminated_by_disclosed_treatment"] is False
    assert "prior_treatment" in HOST_INSTRUCTIONS


def test_finalize_can_acknowledge_end_state_information_instead_of_a_dummy_plan(ctx):
    pid, eid, _ = _committed_case(ctx)
    late = ctx.clinical.submit_result(pid, eid, {"action_ref": "ExMCaction:60", "documentation_status": "result_recorded",
                                                 "verbatim_result": "SYNTHETIC end-state measurement", "structured": {}, "timepoint": "month 4"}, "harness")
    with pytest.raises(InvalidEvent, match="superseding plan"):
        ctx.decision.case_finalize(pid, eid, True, [], None)
    with pytest.raises(InvalidEvent, match="reason"):
        ctx.decision.case_finalize(pid, eid, True, [], None, acknowledge_end_state=True)
    fin = ctx.decision.case_finalize(pid, eid, True, [], None, acknowledge_end_state=True,
                                     acknowledgement_reason="synthetic: month-4 measurement is the end state; plan unchanged")
    assert fin["case_completion"]["finalized"] is True
    ev = next(e for e in ctx.store.list_events(pid, eid) if e.type.value == "case_finalized")
    assert ev.payload["acknowledged_end_state_event_ids"] == [late["event_id"]]
    assert "end state" in ev.payload["acknowledgement_reason"]
    assert len(ctx.store.get_state(pid, eid).plan_commits) == 1


def test_list_intake_fields_accept_plain_status_strings(ctx):
    p = ctx.clinical.patient_create({"allergies": "not documented", "current_medications": "none"})
    assert p["fields"]["allergies"]["status"] == "not_documented_in_source" and p["fields"]["allergies"]["value"] is None
    assert p["fields"]["current_medications"]["status"] == "explicitly_absent"
    p2 = ctx.clinical.patient_create({"allergies": "unknown"})
    assert p2["fields"]["allergies"]["status"] == "unknown"
    from cdss.services.clinical import ClinicalError
    with pytest.raises(ClinicalError, match="agent"):
        ctx.clinical.patient_create({"allergies": "penicillin"})           # a real agent must be given as a list item


def test_result_status_error_lists_allowed_values(ctx):
    pid, eid = _presentation(ctx)
    ctx.clinical.propose_differential(pid, eid, [{"disease_ref": "Fungal keratitis", "rank": 1, "rationale": "synthetic"}])
    out = ctx.clinical.submit_result(pid, eid, {"action_ref": "ExMCaction:39", "documentation_status": "completed",
                                                "verbatim_result": "SYNTHETIC"}, "harness")
    assert out["accepted"] is False
    assert any("result_recorded" in r and "no_result" in r and "pending" in r for r in out["reasons"])


def test_disease_retrieval_is_sorted_by_name_with_density_counts(ctx):
    d = ctx.pathway.diseases_for_findings(["D058447"])          # ocular pain: linked to several fixture etiologies
    names = [x["name"] for x in d["diseases"]]
    assert names == sorted(names)
    for x in d["diseases"]:
        assert x["matched_count"] == len(x["matched_findings"]) and x["total_phenotype_edges"] >= x["matched_count"]
    assert "curation density" in d["note"]


def test_rank_one_without_rationale_is_warned_and_coverage_order_is_reported(ctx):
    pid, eid = _presentation(ctx)
    dx = ctx.clinical.propose_differential(pid, eid, [{"disease_ref": "Acanthamoeba keratitis", "rank": 1},
                                                       {"disease_ref": "Fungal keratitis", "rank": 2, "rationale": "synthetic"}])
    assert any("rationale" in w for w in dx["warnings"])
    dx2 = ctx.clinical.propose_differential(pid, eid, [{"disease_ref": "Fungal keratitis", "rank": 1, "rationale": "synthetic reason"}])
    assert dx2["warnings"] == []
    plan = ctx.decision.plan_commit(pid, eid, "deferred", None, "synthetic", None, "gap")
    fin = ctx.decision.case_finalize(pid, eid, True, [], None)
    dp = fin["decision_points"][0]
    assert dp["plan_event_id"] == plan["event_id"]
    assert isinstance(dp["rank_order_matches_kg_coverage_order"], bool)
    assert dp["differential_refs"] == ["CUdisease:005"]


# ------------------------------------------------------------------ run 9 fixes: monitoring refs, intake ordering, ordinal ranking wording

def test_workup_actions_are_rejected_as_monitoring_refs(ctx):
    pid, eid = _presentation(ctx)
    ctx.clinical.propose_differential(pid, eid, [{"disease_ref": "Fungal keratitis", "rank": 1, "rationale": "synthetic"}])
    with pytest.raises(DecisionError, match="action_propose") as err:
        ctx.decision.plan_commit(pid, eid, "deferred", None, "synthetic", ["ExMCaction:39", "ExMCaction:60", "CUAction:012", "ExMCaction:65"], None)
    assert "ExMCaction:39" in str(err.value) and "ExMCaction:65" not in str(err.value)
    plan = ctx.decision.plan_commit(pid, eid, "deferred", None, "synthetic", ["ExMCaction:65", "ExMCaction:34"], None)
    assert plan["monitoring_action_refs"] == ["ExMCaction:65", "ExMCaction:34"]


def test_host_rules_order_intake_before_first_plan_and_label_rankings_ordinal():
    text = HOST_INSTRUCTIONS
    assert "before committing the first plan" in text
    assert "ordered model inference" in text and "not probabilities" in text
    assert "monitoring_action_refs" in text and "not workup" in text
