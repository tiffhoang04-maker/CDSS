import asyncio
import json
from pathlib import Path

import pytest

from cdss.kg.reader import FixtureKGReader
from cdss.server.app import build_app
from cdss.server.context import build_context
from cdss.settings import Settings
from cdss.store.interface import IsolationViolation
from cdss.store.sqlite_store import SQLiteStore


FIX = Path(__file__).parent / "fixtures" / "synthetic_graph.json"
CFG = str(Path(__file__).resolve().parents[1] / "config")


@pytest.fixture
def ctx(tmp_path):
    reader = FixtureKGReader(json.loads(FIX.read_text()))
    store = SQLiteStore(tmp_path / "step5.sqlite3", code_version="test-step5")
    context = build_context(Settings(), reader=reader, store=store, config_dir=CFG, kg_fingerprint="fixture@step5")
    yield context
    store.close()


def _call(app, name, **kw):
    async def run():
        result = await app.call_tool(name, kw)
        content = result[0] if isinstance(result, tuple) else result
        value = content[0].text if isinstance(content, list) else content
        return json.loads(value) if isinstance(value, str) else value
    return asyncio.run(run())


def _encounter(ctx, name="Step 5 Synthetic"):
    patient = ctx.clinical.patient_create({"display_name": name})
    encounter = ctx.clinical.encounter_open(patient["patient_id"], presenting_complaint="synthetic red painful eye")
    return patient["patient_id"], encounter["encounter_id"]


def _two_candidate_workup(ctx):
    pid, eid = _encounter(ctx)
    ctx.clinical.submit_observations(pid, eid, [
        {"text": "Hypopyon", "category": "exam", "status": "reported_present"},
        {"text": "synthetic feathery edge", "category": "exam", "status": "reported_present"},
        {"text": "contact lens history", "category": "history", "status": "unknown"},
    ], "operator")
    ctx.clinical.propose_differential(pid, eid, [
        {"disease_ref": "Fungal keratitis", "rank": 1},
        {"disease_ref": "Bacterial keratitis", "rank": 2},
    ])
    result = ctx.clinical.submit_result(pid, eid, {
        "action_ref": "ExMCaction:39", "documentation_status": "result_recorded",
        "verbatim_result": "SYNTHETIC: filamentous growth", "structured": {"growth": "growth"},
    }, "harness")
    return pid, eid, result["event_id"]


def test_coverage_and_advisory_readiness_surface_conflict_and_unconfigured_criterion(ctx):
    pid, eid, result_id = _two_candidate_workup(ctx)
    ctx.clinical.record_evidence(pid, eid, "Fungal keratitis", [result_id], "SUPPORTS", "synthetic support")
    ctx.clinical.record_evidence(pid, eid, "Fungal keratitis", [result_id], "WEAKENS", "synthetic conflict")

    coverage = ctx.decision.coverage_report(pid, eid)
    assert coverage["conflicting_candidates"] == ["CUdisease:005"]
    assert coverage["gaps"]["unresolved_free_text_observations"]
    assert coverage["gaps"]["observations_without_assessment"]
    fungal = next(c for c in coverage["candidates"] if c["disease_ref"] == "CUdisease:005")
    assert fungal["kg_diagnostic_documentation"] == "direct"
    assert any(a["disease_specific"] for a in fungal["diagnostic_actions"])
    assert "conflicting_evidence" in coverage["uncertainty_state"]

    readiness = ctx.decision.readiness_check(pid, eid)
    assert readiness["mode"] == "advisory" and readiness["sufficient_to_act"] is False
    assert "high_concern_untested" in readiness["criteria_not_configured"]
    assert "no_unresolved_conflict" in readiness["failed_criteria"]
    assert "probability" not in json.dumps(readiness).lower()


def test_readiness_all_excluded_satisfies_structure_but_has_no_working_diagnosis(ctx):
    pid, eid, result_id = _two_candidate_workup(ctx)
    ctx.clinical.record_evidence(pid, eid, "Fungal keratitis", [result_id], "EXCLUDES", "synthetic exclusion")
    ctx.clinical.record_evidence(pid, eid, "Bacterial keratitis", [result_id], "EXCLUDES", "synthetic exclusion")
    readiness = ctx.decision.readiness_check(pid, eid)
    criterion = next(c for c in readiness["criteria"] if c["id"] == "single_confirmed_or_all_excluded")
    assert criterion["status"] == "pass" and criterion["detail"]["all_excluded"] is True
    assert readiness["has_working_diagnosis"] is False and readiness["sufficient_to_act"] is False
    assert any("no working diagnosis" in x for x in readiness["limitations"])


def test_recommendation_is_provisional_specificity_preserving_and_idempotent(ctx):
    pid, eid, _ = _two_candidate_workup(ctx)
    first = ctx.decision.recommend(pid, eid, "Fungal keratitis", ["CUAction:035"], "synthetic", False)
    assert first["idempotent"] is False
    assert first["disclaimer"].startswith("Research/simulation")
    assert first["readiness"]["sufficient_to_act"] is False
    assert first["recommendations"][0]["disease_specific"] is True
    assert "not an authorization" in first["semantics"][0]
    state = ctx.store.get_state(pid, eid)
    assert state.actions["CUAction:035"].lifecycle.value == "proposed"

    again = ctx.decision.recommend(pid, eid, "Fungal keratitis", ["CUAction:035"], "different prose", False)
    assert again["idempotent"] is True and again["event_id"] == first["event_id"]
    assert len(ctx.store.get_state(pid, eid).recommendations) == 1


def test_recommendation_marks_shared_therapy_and_missing_disease_specific_documentation(ctx):
    pid, eid = _encounter(ctx, "Shared Treatment")
    shared = ctx.decision.recommend(pid, eid, "Adenoviral keratitis", ["CUAction:034"], None)
    item = shared["recommendations"][0]
    assert item["disease_specific"] is True
    assert any(t["ref"] == "CUdisease:004" for t in item["shared_with_targets"])
    assert "shared_with_targets" in json.dumps(shared)

    pid2, eid2 = _encounter(ctx, "Missing Treatment")
    missing = ctx.decision.recommend(pid2, eid2, "synthetic unrelated eye disease", None, None)
    assert missing["direct_treatment_action_count"] == 0 and missing["recommendations"] == []
    assert "no_documented_supported_treatment" in missing["uncertainty_state"]
    assert any("not 'no treatment exists'" in note for note in missing["semantics"])


def test_allergy_matching_is_only_a_review_warning(ctx):
    patient = ctx.clinical.patient_create({
        "display_name": "Allergy String Match",
        "allergies": {"status": "reported", "value": [{"agent": "Natamycin", "reaction": "SYNTHETIC"}]},
    })
    encounter = ctx.clinical.encounter_open(patient["patient_id"], presenting_complaint="synthetic")
    rec = ctx.decision.recommend(patient["patient_id"], encounter["encounter_id"],
                                 "Fungal keratitis", ["CUAction:035"], None)
    matches = rec["recommendations"][0]["allergy_string_matches"]
    assert matches and matches[0]["kind"] == "lexical_string_match"
    assert "human review" in matches[0]["note"] and "NOT a server-inferred contraindication" in matches[0]["note"]


def test_trusted_administration_registry_and_spoof_guards(ctx):
    clinical = build_app(ctx, ("clinical_llm",))
    trusted = build_app(ctx, ("trusted_harness",))
    assert "rx_record_administration" not in clinical.registry
    assert set(trusted.registry) == {"rx_record_administration"}
    with pytest.raises(ValueError, match="cannot be registered together"):
        build_app(ctx, ("clinical_llm", "trusted_harness"))

    pid, eid = _encounter(ctx, "Administration Boundary")
    rejected = _call(clinical, "action_set_status", patient_id=pid, encounter_id=eid, action_ref="CUAction:035",
                     status="completed", reason="claimed", source="operator")
    assert rejected["ok"] is False and "trusted" in rejected["errors"][0]
    state = ctx.store.get_state(pid, eid)
    assert state.actions.get("CUAction:035") is None
    assert len(state.rejected_administrations) == 1

    result_bypass = _call(clinical, "obs_submit_result", patient_id=pid, encounter_id=eid, action_ref="CUAction:035",
                          documentation_status="pending", source="harness")
    assert result_bypass["ok"] is False and "trusted" in result_bypass["errors"][0]
    state = ctx.store.get_state(pid, eid)
    assert state.actions.get("CUAction:035") is None and len(state.rejected_administrations) == 2

    spoofed = _call(trusted, "rx_record_administration", patient_id=pid, encounter_id=eid,
                    action_ref="CUAction:035", administered_at="SYNTHETIC T+1", reported_by="synthetic harness",
                    source="operator")
    assert spoofed["ok"] is False
    assert len(ctx.store.get_state(pid, eid).administrations) == 0
    assert len(ctx.store.get_state(pid, eid).rejected_administrations) == 3

    non_therapy = _call(trusted, "rx_record_administration", patient_id=pid, encounter_id=eid,
                        action_ref="ExMCaction:39", administered_at="SYNTHETIC T+1", reported_by="synthetic harness")
    assert non_therapy["ok"] is False and "therapies only" in non_therapy["errors"][0]

    accepted = _call(trusted, "rx_record_administration", patient_id=pid, encounter_id=eid,
                     action_ref="CUAction:035", administered_at="SYNTHETIC T+1", reported_by="synthetic harness")
    assert accepted["ok"] is True and accepted["data"]["source"] == "harness"
    duplicate = _call(trusted, "rx_record_administration", patient_id=pid, encounter_id=eid,
                      action_ref="CUAction:035", administered_at="SYNTHETIC T+1", reported_by="synthetic harness")
    assert duplicate["data"]["idempotent"] is True and duplicate["data"]["event_id"] == accepted["data"]["event_id"]
    state = ctx.store.get_state(pid, eid)
    assert len(state.administrations) == 1 and state.administrations[0]["outcome"] == "not_recorded"
    assert len(state.rejected_administrations) == 3
    assert state.actions["CUAction:035"].lifecycle.value == "completed"
    assert ctx.store.rebuild_state(pid, eid).model_dump(mode="json") == state.model_dump(mode="json")
    summary = ctx.store.telemetry_summary(ctx.run.run_id)
    assert summary["tool_calls_by_channel"]["clinical_llm"] >= 1
    assert summary["tool_calls_by_channel"]["trusted_harness"] >= 3


def test_decision_operations_preserve_encounter_isolation(ctx):
    p1, e1 = _encounter(ctx, "One")
    p2, _ = _encounter(ctx, "Two")
    with pytest.raises(IsolationViolation):
        ctx.decision.coverage_report(p2, e1)
    with pytest.raises(IsolationViolation):
        ctx.decision.recommend(p2, e1, "Fungal keratitis", None, None)
