import asyncio
import json
from pathlib import Path

import pytest

from cdss.kg.reader import FixtureKGReader
from cdss.server.app import build_app
from cdss.server.app import HOST_INSTRUCTIONS
from cdss.server.context import build_context
from cdss.services.clinical import ClinicalError
from cdss.settings import Settings
from cdss.store.sqlite_store import SQLiteStore

FIX = Path(__file__).parent / "fixtures" / "synthetic_graph.json"
CFG = str(Path(__file__).resolve().parents[1] / "config")


@pytest.fixture
def ctx(tmp_path):
    reader = FixtureKGReader(json.loads(FIX.read_text()))
    store = SQLiteStore(tmp_path / "s.sqlite3", code_version="test")
    c = build_context(Settings(), reader=reader, store=store, config_dir=CFG, kg_fingerprint="fixture@000")
    yield c
    store.close()


def _open(ctx, name="Synthetic Patient A"):
    p = ctx.clinical.patient_create({"display_name": name, "current_medications": {"status": "not_documented_in_source"}})
    e = ctx.clinical.encounter_open(p["patient_id"], presenting_complaint="synthetic red painful eye")
    return p["patient_id"], e["encounter_id"]


def test_intake_statuses_lookup_and_longitudinal_history(ctx):
    cl = ctx.clinical
    p = cl.patient_create({"display_name": "Synthetic Patient A", "age_years": 40,
                           "current_medications": {"status": "not_documented_in_source"},
                           "allergies": {"status": "explicitly_absent"}})
    f = p["fields"]
    assert f["current_medications"]["status"] == "not_documented_in_source" and f["current_medications"]["value"] is None
    assert f["allergies"]["status"] == "explicitly_absent"
    assert {m["name"] for m in p["missing_fields"]} >= {"sex", "contact_lens_wear"}
    with pytest.raises(ClinicalError):
        cl.patient_create({"current_medications": []})            # empty list is ambiguous
    with pytest.raises(ClinicalError):
        cl.patient_create({"unknown_field": 1})
    with pytest.raises(ClinicalError):
        cl.patient_create({"sex": "other"})
    cl.patient_create({"display_name": "Synthetic Patient A"})   # a second patient with same name
    assert cl.patient_lookup(name="synthetic patient a")["status"] == "multiple"
    found = cl.patient_lookup(patient_id=p["patient_id"])
    assert found["status"] == "found" and found["patient"]["prior_encounters"] == []
    cl.patient_update(p["patient_id"], {"current_medications": ["synthetic drop"]}, reason="patient reported at visit")
    hist = ctx.store.patient_history(p["patient_id"])
    assert hist[0].previous_fields["current_medications"]["status"] == "not_documented_in_source"
    e1 = cl.encounter_open(p["patient_id"], mode="live", presenting_complaint="first")
    cl.encounter_close(p["patient_id"], e1["encounter_id"], "done")      # live mode: no checkpoint gates
    e2 = cl.encounter_open(p["patient_id"], presenting_complaint="second")
    view = cl.patient_lookup(patient_id=p["patient_id"])["patient"]
    assert len(view["prior_encounters"]) == 2 and "not current observations" in view["note"]
    assert cl.encounter_state(p["patient_id"], e2["encounter_id"])["state"]["observations"] == {}


def test_observations_results_and_fact_source_guard(ctx):
    cl = ctx.clinical
    pid, eid = _open(ctx)
    d = cl.submit_observations(pid, eid, [
        {"text": "Hypopyon", "category": "exam", "status": "reported_present", "reported_by": "fixture"},
        {"text": "ocular pain", "category": "symptom", "status": "reported_present"},
        {"text": "contact lens use", "category": "history", "status": "unknown"},
        {"text": "weird unmapped sign", "category": "exam", "status": "reported_absent"}], "operator")
    assert [r["grounded_ref"] for r in d["recorded"]] == ["HP:0031615", "D058447", None, None]
    assert len(d["unresolved"]) == 2 and d["gaps"][0]["observation_status"] == "unknown"
    with pytest.raises(ClinicalError):
        cl.submit_observations(pid, eid, [{"text": "x", "category": "exam", "status": "reported_present"}], "model")
    cl.propose_differential(pid, eid, [{"disease_ref": "Fungal keratitis", "rank": 1}])   # benchmark mode: results need a differential
    rej = cl.submit_result(pid, eid, {"action_ref": "ExMCaction:39", "documentation_status": "result_recorded",
                                      "structured": {"growth": "maybe"}}, "harness")
    assert not rej["accepted"] and rej["rejection_event_id"]
    pend = cl.submit_result(pid, eid, {"action_ref": "ExMCaction:39", "documentation_status": "pending"}, "harness")
    assert pend["accepted"] and pend["lifecycle"] == "attempted"           # pending never marks completion
    assert ctx.store.get_state(pid, eid).actions["ExMCaction:39"].lifecycle.value == "attempted"
    acc = cl.submit_result(pid, eid, {"action_ref": "ExMCaction:39", "documentation_status": "result_recorded",
                                      "verbatim_result": "No growth at 72 h", "structured": {"growth": "no_growth"}}, "harness")
    assert acc["accepted"] and acc["family"] == "microbiological_culture" and acc["lifecycle"] == "completed"
    with pytest.raises(ClinicalError):
        cl.submit_result(pid, eid, {"action_ref": "ExMCaction:39", "documentation_status": "pending"}, "model")
    bad_action = cl.submit_result(pid, eid, {"action_ref": "CUdisease:005", "documentation_status": "pending"}, "operator")
    assert not bad_action["accepted"]
    st = ctx.store.get_state(pid, eid)
    assert st.actions["ExMCaction:39"].lifecycle.value == "completed" and st.rejected_result_count == 2
    assert len(st.observations) == 4


def test_ledger_differential_evidence_and_alternatives(ctx):
    cl = ctx.clinical
    pid, eid = _open(ctx)
    with pytest.raises(ClinicalError):
        cl.propose_actions(pid, eid, ["CUResource:058"], "not an action")
    cl.propose_actions(pid, eid, ["ExMCaction:39", "CUAction:012"], "workup")
    with pytest.raises(ClinicalError):
        cl.set_action_status(pid, eid, "CUAction:012", "unavailable", None, "operator")
    with pytest.raises(ClinicalError):
        cl.set_action_status(pid, eid, "CUAction:012", "completed", "done", "model")
    un = cl.set_action_status(pid, eid, "CUAction:012", "unavailable", "case report documents instrument unavailable", "operator")
    assert "alternatives" in un and set(un["alternatives"]["one_of_resource_groups"]) == {"scraping_instrument"}
    dx = cl.propose_differential(pid, eid, [{"disease_ref": "Fungal keratitis", "rank": 1}, {"disease_ref": "AK", "rank": 2},
                                            {"disease_ref": "made-up disease", "rank": 3}])
    assert [c["disease_ref"] for c in dx["differential"]] == ["CUdisease:005"] and len(dx["rejected"]) == 2
    with pytest.raises(ClinicalError):
        cl.propose_differential(pid, eid, [{"disease_ref": "made-up"}])
    res = cl.submit_result(pid, eid, {"action_ref": "ExMCaction:39", "documentation_status": "result_recorded",
                                      "verbatim_result": "Fusarium species isolated", "structured": {"growth": "growth"}}, "harness")
    ev = cl.record_evidence(pid, eid, "CUdisease:005", [res["event_id"]], "SUPPORTS", "culture grew a filamentous fungus")
    assert ev["basis_assessment"]["direct_qualifying_results"] == [res["event_id"]] and ev["advisory_notes"] == []
    ev2 = cl.record_evidence(pid, eid, "Mooren's ulcer", [res["event_id"]], "EXCLUDES", "x")
    assert ev2["basis_assessment"]["non_diagnostic_basis"] == [res["event_id"]] and ev2["advisory_notes"]
    with pytest.raises(ClinicalError):
        cl.record_evidence(pid, eid, "CUdisease:005", ["ev_missing"], "SUPPORTS", None)
    cl.transition(pid, eid, "assessment", None, "operator")
    cl.set_uncertainty(pid, eid, ["insufficient_evidence_to_narrow"], None, "model")
    trail = cl.audit_trail(pid, eid)
    assert [c["type"] for c in trail["chain"]][:3] == ["encounter_opened", "action_proposed", "action_status_changed"]
    assert all(c["code_version"] == ctx.run.code_version for c in trail["chain"])


def test_propose_differential_accepts_documented_name_field(ctx):
    pid, eid = _open(ctx)
    result = ctx.clinical.propose_differential(pid, eid, [{"name": "Fungal keratitis", "rank": 1}])

    assert result["rejected"] == []
    assert result["differential"] == [{
        "disease_ref": "CUdisease:005",
        "name": "Fungal keratitis",
        "rationale": None,
        "rank": 1,
    }]


def test_encounter_isolation_through_ops(ctx):
    cl = ctx.clinical
    p1, e1 = _open(ctx, "P One")
    p2, e2 = _open(ctx, "P Two")
    cl.submit_observations(p1, e1, [{"text": "Hypopyon", "category": "exam", "status": "reported_present"}], "operator")
    from cdss.store.interface import IsolationViolation
    with pytest.raises(IsolationViolation):
        cl.encounter_state(p2, e1)
    with pytest.raises(IsolationViolation):
        cl.submit_observations(p2, e1, [{"text": "x", "category": "exam", "status": "reported_present"}], "operator")
    assert cl.encounter_state(p2, e2)["state"]["observations"] == {}


def _call(app, name, **kw):
    async def run():
        res = await app.call_tool(name, kw)
        content = res[0] if isinstance(res, tuple) else res
        text = content[0].text if isinstance(content, list) else content
        return json.loads(text) if isinstance(text, str) else text
    return asyncio.run(run())


def test_server_registry_tiers_and_envelope(ctx):
    app = build_app(ctx)
    names = set(app.registry)
    assert "kg_actions_for_targets" in names and "patient_create" in names
    assert "encounter_events" not in names and "meta_kg_version" not in names
    assert "kg_cypher" not in names   # no live adapter / read-only account in the fixture context -> never registered
    app2 = build_app(ctx, ("clinical_llm", "admin", "harness"))
    assert {"encounter_events", "meta_kg_version", "telemetry_query_log"} <= set(app2.registry)
    out = _call(app2, "resolve_disease", text_or_id="PUK")
    assert out["ok"] and out["data"]["node"]["ref"] == "CUdisease:010" and out["provenance"][0]["tier"] == "kg_fact"
    bad = _call(app2, "kg_actions_for_targets", target_refs=["CUdisease:005"], rel_types=["NOT_A_REL"])
    assert not bad["ok"] and "unsupported" in bad["errors"][0]
    pc = _call(app2, "patient_create", fields={"display_name": "Server Patient"})
    pid = pc["data"]["patient_id"]
    eo = _call(app2, "encounter_open", patient_id=pid, presenting_complaint="synthetic")
    eid = eo["data"]["encounter_id"]
    acts = _call(app2, "kg_actions_for_targets", target_refs=["CUdisease:005"], patient_id=pid, encounter_id=eid)
    assert acts["ok"] and any(a["action_id"] == "ExMCaction:39" for a in acts["data"]["actions"])
    r = _call(app2, "obs_submit_result", patient_id=pid, encounter_id=eid, action_ref="CUAction:035", documentation_status="result_recorded",
              verbatim_result="started", source="operator")
    assert not r["ok"] and "no result value" in r["errors"][0]
    tl = _call(app2, "telemetry_query_log")
    assert any(t["tool"] == "kg_actions_for_targets" for t in tl["data"]["tool_calls"])
    assert any(not t["ok"] for t in tl["data"]["tool_calls"])
    all_tl = _call(app2, "telemetry_query_log", all_runs=True)
    assert all_tl["ok"] and all_tl["data"]["summary"]["tool_calls_total"] >= len(tl["data"]["tool_calls"])
    bad_tl = _call(app2, "telemetry_query_log", run_id="x", all_runs=True)
    assert not bad_tl["ok"] and "either run_id" in bad_tl["errors"][0]
    v = _call(app2, "meta_vocabularies")
    assert "in_medkit" not in json.dumps(v["data"]) and "not_documented_in_source" in v["data"]["observation_status"]
    mk = _call(app2, "meta_kg_version")
    assert mk["data"]["kg_account"] == {"using_readonly_account": False, "readonly_username": None, "live_adapter": False}
    sch = _call(app2, "kg_schema")
    assert "ASSESSES_AaP" in sch["data"]["relationship_types"] and "literature_treatment_context" not in json.dumps(sch["data"])


def test_host_contract_starts_new_case_and_forbids_external_retrieval():
    assert "call patient_create" in HOST_INSTRUCTIONS
    assert "server generates the" in HOST_INSTRUCTIONS
    assert "Do not browse the web" in HOST_INSTRUCTIONS
    assert "search PubMed" in HOST_INSTRUCTIONS
    assert "return encounter_state and audit_trail" in HOST_INSTRUCTIONS
    assert "CASE_ASSESSMENT_COMPLETE" in HOST_INSTRUCTIONS
