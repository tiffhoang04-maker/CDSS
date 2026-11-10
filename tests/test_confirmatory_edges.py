"""Confirmatory (DIAGNOSES_AdD) versus assessment (ASSESSES_AaD) edges. Only a recorded result from a confirmatory-edge
action is structurally eligible as a CONFIRMS/EXCLUDES basis. The server never interprets the result itself.
All data is SYNTHETIC; no scenario files are read."""
import json
from pathlib import Path

import pytest

from cdss.kg.reader import FixtureKGReader
from cdss.server.app import build_app
from cdss.server.context import build_context
from cdss.settings import Settings
from cdss.store.sqlite_store import SQLiteStore

FIX = Path(__file__).parent / "fixtures" / "synthetic_graph.json"
CFG = str(Path(__file__).resolve().parents[1] / "config")


@pytest.fixture
def ctx(tmp_path):
    reader = FixtureKGReader(json.loads(FIX.read_text()))
    store = SQLiteStore(tmp_path / "edges.sqlite3", code_version="test-edges")
    context = build_context(Settings(), reader=reader, store=store, config_dir=CFG, kg_fingerprint="fixture@edges")
    yield context
    store.close()


def _puk_case(ctx):
    cl = ctx.clinical
    pid = cl.patient_create({"display_name": "Synthetic PUK"})["patient_id"]
    eid = cl.encounter_open(pid, presenting_complaint="synthetic peripheral ulcer")["encounter_id"]
    cl.submit_observations(pid, eid, [{"text": "Hypopyon", "category": "exam", "status": "reported_present"}], "operator")
    cl.propose_differential(pid, eid, [{"disease_ref": "Peripheral ulcerative keratitis", "rank": 1}, {"disease_ref": "Fungal keratitis", "rank": 2}])
    return pid, eid


def test_edge_roles_are_configured_and_retrieval_still_uses_both(ctx):
    assert ctx.decision.confirmatory_edge_types == ["DIAGNOSES_AdD"]
    assert ctx.decision.assessment_edge_types == ["ASSESSES_AaD"]
    assert set(ctx.pathway.diagnostic_edge_types) == {"DIAGNOSES_AdD", "ASSESSES_AaD"}
    acts = ctx.pathway.actions_for_targets(["CUdisease:010"], None, True, False, None)
    assert any(a["action_id"] == "CUAction:006" for a in acts["actions"])          # assessment edge still retrievable
    disc = ctx.pathway.differentiating_actions(["CUdisease:010", "CUdisease:005"])
    assert any(a["action_id"] == "CUAction:006" for a in disc["actions"])


def test_assessment_only_result_cannot_be_a_confirmation_or_exclusion_basis(ctx):
    pid, eid = _puk_case(ctx)
    res = ctx.clinical.submit_result(pid, eid, {"action_ref": "CUAction:006", "documentation_status": "result_recorded",
                                                "verbatim_result": "SYNTHETIC: panel positive", "structured": {}}, "harness")
    ev = ctx.clinical.record_evidence(pid, eid, "Peripheral ulcerative keratitis", [res["event_id"]], "CONFIRMS", "synthetic")
    ba = ev["basis_assessment"]
    assert ba["direct_qualifying_results"] == [] and ba["direct_assessment_results"] == [res["event_id"]]
    assert ba["kg_direct_diagnostic_actions"] == [] and ba["kg_direct_assessment_actions"] == ["CUAction:006"]
    assert any("assessment-edge" in n for n in ev["advisory_notes"])
    ex = ctx.clinical.record_evidence(pid, eid, "Peripheral ulcerative keratitis", [res["event_id"]], "EXCLUDES", "synthetic")
    assert ex["basis_assessment"]["direct_qualifying_results"] == []
    cov = ctx.decision.coverage_report(pid, eid)
    puk = next(c for c in cov["candidates"] if c["disease_ref"] == "CUdisease:010")
    assert puk["confirms_with_qualifying_basis"] == [] and puk["excludes_with_qualifying_basis"] == []
    assert puk["confirms_without_qualifying_basis"] == [ev["event_id"]]
    assert puk["kg_diagnostic_documentation"] == "assessment_only"
    assert any(a["action_id"] == "CUAction:006" and a["edge_role"] == "assessment" for a in puk["diagnostic_actions"])


def test_confirmatory_result_remains_structurally_eligible(ctx):
    pid, eid = _puk_case(ctx)
    res = ctx.clinical.submit_result(pid, eid, {"action_ref": "ExMCaction:39", "documentation_status": "result_recorded",
                                                "verbatim_result": "SYNTHETIC: filamentous growth", "structured": {"growth": "growth"}}, "harness")
    ev = ctx.clinical.record_evidence(pid, eid, "Fungal keratitis", [res["event_id"]], "CONFIRMS", "synthetic")
    assert ev["basis_assessment"]["direct_qualifying_results"] == [res["event_id"]]
    cov = ctx.decision.coverage_report(pid, eid)
    fungal = next(c for c in cov["candidates"] if c["disease_ref"] == "CUdisease:005")
    assert fungal["confirms_with_qualifying_basis"] == [ev["event_id"]] and fungal["kg_diagnostic_documentation"] == "direct"
    assert any(a["action_id"] == "ExMCaction:39" and a["edge_role"] == "confirmatory" for a in fungal["diagnostic_actions"])


def test_noninfectious_etiologies_remain_uncertain_and_the_limitation_is_stated(ctx):
    pid, eid = _puk_case(ctx)
    res = ctx.clinical.submit_result(pid, eid, {"action_ref": "CUAction:006", "documentation_status": "result_recorded",
                                                "verbatim_result": "SYNTHETIC: panel negative", "structured": {}}, "harness")
    ctx.clinical.record_evidence(pid, eid, "Peripheral ulcerative keratitis", [res["event_id"]], "SUPPORTS", "synthetic")
    ctx.clinical.record_evidence(pid, eid, "Fungal keratitis", [res["event_id"]], "WEAKENS", "synthetic")
    rd = ctx.decision.readiness_check(pid, eid)
    assert rd["has_working_diagnosis"] is False and rd["sufficient_to_act"] is False
    assert any("no confirmatory-edge action" in lim and "CUdisease:010" in lim for lim in rd["limitations"])
    text = json.dumps(rd).lower()
    assert "structural eligibility" in text or "structurally eligible" in text
    assert "clinically validated" not in text and "probability" not in text


def test_edge_split_does_not_touch_staged_disclosure_or_state(ctx):
    pid, eid = _puk_case(ctx)
    rec = ctx.decision.recommend(pid, eid, "Peripheral ulcerative keratitis", None, "synthetic")
    plan = ctx.decision.plan_commit(pid, eid, "recommended", [rec["event_id"]], None, None, "synthetic gap")
    assert plan["is_first_plan"] and plan["contamination"]["contaminated_by_disclosed_treatment"] is False
    st = ctx.store.get_state(pid, eid)
    assert st.active_plan_event_id == plan["event_id"] and st.closed is False
    app = build_app(ctx)
    assert {"dx_coverage_report", "dx_readiness_check", "kg_actions_for_targets"} <= set(app.registry)
