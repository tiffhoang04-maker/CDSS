"""Interactive simulation mode: the model requests information and receives only what it asked for.
Six workflow stages: intake/history, initial assessment, differential, investigation, treatment planning, monitoring.
All data is SYNTHETIC; no scenario files are read."""
import json
from pathlib import Path

import pytest

from cdss.kg.reader import FixtureKGReader
from cdss.server.app import HOST_INSTRUCTIONS, build_app
from cdss.server.context import build_context
from cdss.services.clinical import ClinicalError
from cdss.settings import Settings
from cdss.store.interface import IllegalTransition, InvalidEvent
from cdss.store.sqlite_store import SQLiteStore

ROOT = Path(__file__).resolve().parents[1]
FIX = Path(__file__).parent / "fixtures" / "synthetic_graph.json"
CFG = str(ROOT / "config")
SLIT, IOP, CULTURE, PCR, THERAPY = "ExMCaction:65", "ExMCaction:34", "ExMCaction:39", "ExMCaction:60", "CUAction:035"


@pytest.fixture
def ctx(tmp_path):
    reader = FixtureKGReader(json.loads(FIX.read_text()))
    store = SQLiteStore(tmp_path / "interactive.sqlite3", code_version="test-interactive")
    context = build_context(Settings(), reader=reader, store=store, config_dir=CFG, kg_fingerprint="fixture@interactive")
    yield context
    store.close()


def _open(ctx):
    cl = ctx.clinical
    pid = cl.patient_create({"display_name": "Synthetic Interactive"})["patient_id"]
    eid = cl.encounter_open(pid, mode="interactive_simulation", presenting_complaint="synthetic painful red eye")["encounter_id"]
    cl.submit_observations(pid, eid, [{"text": "Ocular pain", "category": "symptom", "status": "reported_present"}], "operator")
    return pid, eid


def _slit_result(ctx, pid, eid, text="SYNTHETIC: stromal infiltrate"):
    return ctx.clinical.submit_result(pid, eid, {"action_ref": SLIT, "documentation_status": "result_recorded", "verbatim_result": text,
                                                 "structured": {}}, "harness")


def _differential(ctx, pid, eid):
    ctx.clinical.propose_differential(pid, eid, [{"disease_ref": "Fungal keratitis", "rank": 1, "rationale": "synthetic"},
                                                 {"disease_ref": "Bacterial keratitis", "rank": 2, "rationale": "synthetic"}])


def test_presentation_observations_need_no_request_but_later_ones_do(ctx):
    pid, eid = _open(ctx)                               # presentation observation accepted with no request
    req = ctx.clinical.request_information(pid, eid, questions=["Contact lens wear?"])
    with pytest.raises(InvalidEvent, match="request_event_id"):
        ctx.clinical.submit_observations(pid, eid, [{"text": "Contact lens wear", "category": "history", "status": "reported_absent"}], "operator")
    ok = ctx.clinical.submit_observations(pid, eid, [{"text": "Contact lens wear", "category": "history", "status": "reported_absent",
                                                      "request_event_id": req["request_event_id"]}], "operator")
    assert ok["recorded"][0]["event_id"]


def test_results_only_for_requested_actions(ctx):
    pid, eid = _open(ctx)
    with pytest.raises(InvalidEvent, match="not requested"):
        _slit_result(ctx, pid, eid)
    req = ctx.clinical.request_information(pid, eid, action_refs=[SLIT])
    res = _slit_result(ctx, pid, eid)
    assert res["accepted"] and res["request_event_id"] == req["request_event_id"]


def test_stage_tags_follow_result_family_and_plan_state(ctx):
    pid, eid = _open(ctx)
    r1 = ctx.clinical.request_information(pid, eid, action_refs=[SLIT, IOP], questions=["Allergies?"])
    stages = {i["ref"]: i["stage"] for i in r1["items"]}
    assert stages[SLIT] == "initial_assessment" and stages[IOP] == "initial_assessment" and stages["question:0"] == "intake_history"
    _slit_result(ctx, pid, eid)
    ctx.clinical.set_action_status(pid, eid, IOP, "unavailable", "not documented in the case", "operator", reason_code="not_performed_in_source")
    ctx.clinical.submit_observations(pid, eid, [{"text": "Allergies", "category": "history", "status": "not_documented_in_source",
                                                 "request_event_id": r1["request_event_id"]}], "operator")
    _differential(ctx, pid, eid)
    r2 = ctx.clinical.request_information(pid, eid, action_refs=[CULTURE])
    assert r2["items"][0]["stage"] == "investigation"
    ctx.clinical.submit_result(pid, eid, {"action_ref": CULTURE, "documentation_status": "result_recorded",
                                          "verbatim_result": "SYNTHETIC growth", "structured": {"growth": "growth"}}, "harness")
    ctx.decision.plan_commit(pid, eid, "deferred", None, "synthetic", [SLIT], None)
    r3 = ctx.clinical.request_information(pid, eid, action_refs=[SLIT], timepoint="week 1")
    assert r3["items"][0]["stage"] == "monitoring" and r3["timepoint"] == "week 1"


def test_investigation_requires_a_differential_and_therapy_cannot_be_requested(ctx):
    pid, eid = _open(ctx)
    with pytest.raises(ClinicalError, match="differential"):
        ctx.clinical.request_information(pid, eid, action_refs=[CULTURE])
    with pytest.raises(ClinicalError, match="rx_recommend"):
        ctx.clinical.request_information(pid, eid, action_refs=[THERAPY])
    with pytest.raises(ClinicalError, match="at least one"):
        ctx.clinical.request_information(pid, eid)


def test_one_round_at_a_time_and_round_cap_forces_a_plan(ctx):
    pid, eid = _open(ctx)
    ctx.clinical.request_information(pid, eid, action_refs=[SLIT])
    with pytest.raises(ClinicalError, match="still open"):
        ctx.clinical.request_information(pid, eid, action_refs=[IOP])
    _slit_result(ctx, pid, eid)
    r2 = ctx.clinical.request_information(pid, eid, action_refs=[IOP])
    assert r2["rounds_used"] == 2 and r2["rounds_remaining"] == 0
    ctx.clinical.set_action_status(pid, eid, IOP, "unavailable", "not in the case", "operator", reason_code="not_performed_in_source")
    with pytest.raises(ClinicalError, match="plan_commit"):
        ctx.clinical.request_information(pid, eid, questions=["Anything else?"])
    _differential(ctx, pid, eid)
    ctx.decision.plan_commit(pid, eid, "deferred", None, "synthetic", [SLIT], None)
    r3 = ctx.clinical.request_information(pid, eid, action_refs=[CULTURE])
    assert r3["rounds_used"] == 1


def test_intake_field_requests_close_when_the_field_is_answered(ctx):
    pid, eid = _open(ctx)
    r = ctx.clinical.request_information(pid, eid, intake_fields=["allergies", "current_medications"])
    assert [i["stage"] for i in r["items"]] == ["intake_history", "intake_history"]
    with pytest.raises(ClinicalError, match="still open"):
        ctx.clinical.request_information(pid, eid, action_refs=[SLIT])
    ctx.clinical.patient_update(pid, {"allergies": "not documented", "current_medications": "none"}, reason="answered request")
    assert ctx.clinical.request_information(pid, eid, action_refs=[SLIT])["rounds_used"] == 2
    with pytest.raises(ClinicalError, match="intake field"):
        ctx.clinical.request_information(pid, eid, intake_fields=["favourite_colour"])


def test_not_performed_in_source_is_reported_as_not_a_negative(ctx):
    pid, eid = _open(ctx)
    ctx.clinical.request_information(pid, eid, action_refs=[SLIT])
    _slit_result(ctx, pid, eid)
    _differential(ctx, pid, eid)
    ctx.clinical.request_information(pid, eid, action_refs=[CULTURE, PCR])
    ctx.clinical.set_action_status(pid, eid, CULTURE, "unavailable", "the case report does not document a culture", "operator",
                                   reason_code="not_performed_in_source")
    with pytest.raises(ClinicalError, match="reason_code"):
        ctx.clinical.set_action_status(pid, eid, PCR, "unavailable", "x", "operator", reason_code="made_up")
    cov = ctx.decision.coverage_report(pid, eid)
    fungal = next(c for c in cov["candidates"] if c["disease_ref"] == "CUdisease:005")
    assert CULTURE in fungal["not_performed_in_source_actions"]
    rd = ctx.decision.readiness_check(pid, eid)
    assert any("not performed in the source case" in lim and "not a negative" in lim for lim in rd["limitations"])


def test_finalize_returns_one_row_per_workflow_stage(ctx):
    pid, eid = _open(ctx)
    r1 = ctx.clinical.request_information(pid, eid, action_refs=[SLIT], questions=["Contact lens wear?"])
    _slit_result(ctx, pid, eid)
    ctx.clinical.submit_observations(pid, eid, [{"text": "Contact lens wear", "category": "history", "status": "reported_absent",
                                                 "request_event_id": r1["request_event_id"]}], "operator")
    _differential(ctx, pid, eid)
    ctx.clinical.request_information(pid, eid, action_refs=[CULTURE])
    ctx.clinical.set_action_status(pid, eid, CULTURE, "unavailable", "not in case", "operator", reason_code="not_performed_in_source")
    ctx.decision.plan_commit(pid, eid, "deferred", None, "synthetic", [SLIT], None)
    fin = ctx.decision.case_finalize(pid, eid, True, [], None)
    rows = {r["stage"]: r for r in fin["workflow_stages"]}
    assert list(rows) == ["intake_history", "initial_assessment", "differential", "investigation", "treatment_planning", "monitoring"]
    assert rows["intake_history"]["requested"] == ["question:0"] and rows["intake_history"]["answered"] == ["question:0"]
    assert rows["initial_assessment"]["requested"] == [SLIT] and rows["initial_assessment"]["answered"] == [SLIT]
    assert rows["investigation"]["not_performed_in_source"] == [CULTURE]
    assert rows["differential"]["committed_event_ids"] and rows["treatment_planning"]["committed_event_ids"]
    assert rows["monitoring"]["requested"] == []
    assert "source_presence" in fin["workflow_stages_note"]


def test_investigation_stage_transitions(ctx):
    pid, eid = _open(ctx)
    cl = ctx.clinical
    cl.transition(pid, eid, "assessment", None, "operator")
    cl.transition(pid, eid, "differential", None, "operator")
    cl.transition(pid, eid, "investigation", None, "operator")
    cl.transition(pid, eid, "differential", None, "operator")
    cl.transition(pid, eid, "investigation", None, "operator")
    with pytest.raises(IllegalTransition, match="committed prospective plan"):
        cl.transition(pid, eid, "treatment", None, "operator")


def test_staged_mode_is_unaffected(ctx):
    cl = ctx.clinical
    pid = cl.patient_create({"display_name": "Synthetic Staged"})["patient_id"]
    eid = cl.encounter_open(pid, presenting_complaint="synthetic")["encounter_id"]
    cl.submit_observations(pid, eid, [{"text": "Hypopyon", "category": "exam", "status": "reported_present"}], "operator")
    _differential(ctx, pid, eid)
    assert _slit_result(ctx, pid, eid)["accepted"] is True          # no request needed outside interactive mode


def test_tool_registered_and_host_rules_and_runners_cover_interactive_mode(ctx):
    assert "information_request" in build_app(ctx).registry
    for phrase in ("interactive_simulation", "information_request", "not_performed_in_source", "request_event_id"):
        assert phrase in HOST_INSTRUCTIONS, phrase
    for script in ("run_cdss_case.sh", "run_cdss_case_claude.sh"):
        assert "CDSS_CASE_MODE" in (ROOT / "scripts" / script).read_text()


def test_mcp_encounter_open_defaults_to_configured_interactive_mode(ctx):
    import asyncio
    app = build_app(ctx)

    def call(name, **kw):
        async def run():
            res = await app.call_tool(name, kw)
            content = res[0] if isinstance(res, tuple) else res
            return json.loads(content[0].text)
        return asyncio.run(run())

    pid = call("patient_create", fields={"display_name": "Synthetic Default Mode"})["data"]["patient_id"]
    opened = call("encounter_open", patient_id=pid, presenting_complaint="synthetic")
    assert opened["ok"] and opened["data"]["mode"] == "interactive_simulation"
    staged = call("encounter_open", patient_id=pid, presenting_complaint="synthetic", mode="retrospective_benchmark")
    assert staged["data"]["mode"] == "retrospective_benchmark"


def test_code_version_resolves_from_the_repo_not_the_launch_folder(tmp_path, monkeypatch):
    from cdss.telemetry.run_context import code_version
    monkeypatch.delenv("CDSS_CODE_VERSION", raising=False)
    monkeypatch.chdir(tmp_path)                      # a folder that is not a git repository, like the case runner
    assert code_version() != "unknown"


def test_host_rule_requires_tool_call_and_plain_language_question_together():
    assert "in plain language in the same turn" in HOST_INSTRUCTIONS
    assert "never ask the user for anything you have not requested" in HOST_INSTRUCTIONS.lower()
