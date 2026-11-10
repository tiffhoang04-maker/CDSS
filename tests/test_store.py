import sqlite3
import threading

import pytest

from cdss.store.derive import derive_state
from cdss.store.interface import EncounterClosed, IllegalTransition, InvalidEvent, IsolationViolation, NotFound, StoreError
from cdss.store.models import (EncounterMode, EventInput, EventSource, EventType, OperatorProfile, ReviewQueueItem,
                               WorkflowStage)
from cdss.kg.adapter import QueryRecord
from cdss.store.sqlite_store import SQLiteStore, _MIGRATIONS


def ev(type_, payload, source=EventSource.operator, **kw):
    return EventInput(source=source, type=type_, payload=payload, **kw)


def open_enc(store, profile=OperatorProfile.trained_cmo):
    p = store.create_patient({"display_name": "Test Fixture One", "allergies": []}, "intake-draft-0")
    e = store.open_encounter(p.patient_id, profile, EncounterMode.retrospective_benchmark, "synthetic fixture", "test", "fp1")
    return p, e


def test_patient_update_appends_history(store):
    p = store.create_patient({"display_name": "Fixture"}, "intake-draft-0")
    with pytest.raises(StoreError):
        store.update_patient(p.patient_id, {"age_years": 40}, reason="")
    store.update_patient(p.patient_id, {"age_years": 40}, reason="intake correction")
    hist = store.patient_history(p.patient_id)
    assert len(hist) == 1 and hist[0].previous_fields == {"display_name": "Fixture"}
    assert store.get_patient(p.patient_id).fields["age_years"] == 40
    assert store.find_patients("fixture")[0].patient_id == p.patient_id
    assert store.find_patients("nobody") == []
    with pytest.raises(NotFound):
        store.get_patient("pt_missing")


def test_open_encounter_writes_first_event_and_state(store):
    p, e = open_enc(store)
    events = store.list_events(p.patient_id, e.encounter_id)
    assert [x.type for x in events] == [EventType.encounter_opened] and events[0].seq == 1
    assert events[0].kg_fingerprint == "fp1" and events[0].code_version == "test"
    st = store.get_state(p.patient_id, e.encounter_id)
    assert st.stage == WorkflowStage.intake and st.last_seq == 1


def test_encounter_isolation(store):
    p1, e1 = open_enc(store)
    p2, e2 = open_enc(store)
    store.append_event(p1.patient_id, e1.encounter_id, ev(EventType.observation, {
        "text": "ocular pain", "category": "symptom", "status": "reported_present", "reported_by": "patient"}))
    with pytest.raises(IsolationViolation):
        store.get_encounter(p2.patient_id, e1.encounter_id)
    with pytest.raises(IsolationViolation):
        store.list_events(p2.patient_id, e1.encounter_id)
    with pytest.raises(IsolationViolation):
        store.append_event(p2.patient_id, e1.encounter_id, ev(EventType.gap_identified, {"description": "x"}))
    assert store.get_state(p2.patient_id, e2.encounter_id).observations == {}
    assert len(store.get_state(p1.patient_id, e1.encounter_id).observations) == 1
    # a correction may not reference an event from another encounter
    other = store.list_events(p1.patient_id, e1.encounter_id)[-1]
    with pytest.raises(InvalidEvent):
        store.append_event(p2.patient_id, e2.encounter_id, ev(EventType.correction, {
            "target_event_id": other.event_id, "correction": {"status": "reported_absent"}, "reason": "cross"}))


def test_invalid_payloads_and_types_rejected(store):
    p, e = open_enc(store)
    with pytest.raises(InvalidEvent):
        store.append_event(p.patient_id, e.encounter_id, ev(EventType.observation, {"text": ""}))
    with pytest.raises(InvalidEvent):   # unavailable without reason
        store.append_event(p.patient_id, e.encounter_id, ev(EventType.action_status_changed, {
            "action_ref": "CUAction:012", "status": "unavailable"}))
    with pytest.raises(InvalidEvent):   # result_recorded without any value
        store.append_event(p.patient_id, e.encounter_id, ev(EventType.result, {
            "action_ref": "ExMCaction:39", "documentation_status": "result_recorded"}))
    with pytest.raises(InvalidEvent):   # pending must not carry a value
        store.append_event(p.patient_id, e.encounter_id, ev(EventType.result, {
            "action_ref": "ExMCaction:39", "documentation_status": "pending", "verbatim_result": "growth"}))
    with pytest.raises(InvalidEvent):   # encounter_opened only first
        store.append_event(p.patient_id, e.encounter_id, ev(EventType.encounter_opened, {}))
    with pytest.raises(ValueError):
        EventInput(source="operator", type="not_a_type", payload={})
    # nothing above was persisted
    assert store.get_state(p.patient_id, e.encounter_id).last_seq == 1


def test_workflow_transitions_enforced(store):
    p, e = open_enc(store)
    with pytest.raises(IllegalTransition):
        store.append_event(p.patient_id, e.encounter_id, ev(EventType.workflow_transition, {
            "from_stage": "intake", "to_stage": "treatment"}))
    with pytest.raises(IllegalTransition):   # from_stage must match current
        store.append_event(p.patient_id, e.encounter_id, ev(EventType.workflow_transition, {
            "from_stage": "assessment", "to_stage": "differential"}))
    store.append_event(p.patient_id, e.encounter_id, ev(EventType.workflow_transition, {
        "from_stage": "intake", "to_stage": "assessment"}))
    store.append_event(p.patient_id, e.encounter_id, ev(EventType.workflow_transition, {
        "from_stage": "assessment", "to_stage": "escalation"}))
    assert store.get_state(p.patient_id, e.encounter_id).stage == WorkflowStage.escalation


def test_results_corrections_closure_and_replay(store):
    p, e = open_enc(store)
    a = store.append_event
    a(p.patient_id, e.encounter_id, ev(EventType.action_proposed, {"action_refs": ["ExMCaction:39", "ExMCaction:60"],
                                                                   "rationale_from_model": "r"}, EventSource.model))
    with pytest.raises(InvalidEvent):      # benchmark mode: a result needs a recorded differential first
        a(p.patient_id, e.encounter_id, ev(EventType.result, {"action_ref": "ExMCaction:39", "documentation_status": "pending"}))
    a(p.patient_id, e.encounter_id, ev(EventType.differential_revised, {"candidates": [
        {"disease_ref": "CUdisease:004", "rank": 1}, {"disease_ref": "CUdisease:005", "rank": 2}]}, EventSource.model))
    a(p.patient_id, e.encounter_id, ev(EventType.result, {"action_ref": "ExMCaction:39", "documentation_status": "pending"}))
    r = a(p.patient_id, e.encounter_id, ev(EventType.result, {"action_ref": "ExMCaction:39", "verbatim_result": "No growth at 72 h",
                                                              "structured": {"growth": "no_growth"},
                                                              "documentation_status": "result_recorded"}, EventSource.harness))
    a(p.patient_id, e.encounter_id, ev(EventType.result_rejected, {"action_ref": "ExMCaction:60", "submitted": {"v": 1},
                                                                   "reasons": ["bad"]}, EventSource.system))
    obs = a(p.patient_id, e.encounter_id, ev(EventType.observation, {"text": "Hypopyon", "category": "exam",
                                                                     "status": "reported_present", "reported_by": "op",
                                                                     "grounded_ref": "HP:0031615"}))
    a(p.patient_id, e.encounter_id, ev(EventType.correction, {"target_event_id": obs.event_id,
                                                              "correction": {"status": "reported_absent"}, "reason": "misread"}))
    a(p.patient_id, e.encounter_id, ev(EventType.differential_revised, {"candidates": [
        {"disease_ref": "CUdisease:004", "rank": 1}, {"disease_ref": "CUdisease:005", "rank": 2}]}, EventSource.model))
    a(p.patient_id, e.encounter_id, ev(EventType.evidence_recorded, {"disease_ref": "CUdisease:004",
                                                                     "basis_event_ids": [r.event_id], "verdict": "WEAKENS"}, EventSource.model))
    a(p.patient_id, e.encounter_id, ev(EventType.uncertainty_state, {"states": ["insufficient_evidence_to_narrow"]}))
    esc = a(p.patient_id, e.encounter_id, ev(EventType.escalation, {"reason": "crew profile", "blocking": True}))
    a(p.patient_id, e.encounter_id, ev(EventType.escalation_acknowledged, {"escalation_event_id": esc.event_id,
                                                                           "acknowledged_by": "flight surgeon"}))
    st = store.get_state(p.patient_id, e.encounter_id)
    led = st.actions["ExMCaction:39"]
    assert led.lifecycle.value == "completed" and led.result.verbatim_result == "No growth at 72 h"
    assert led.result_documentation_status.value == "result_recorded"
    assert st.actions["ExMCaction:60"].lifecycle.value == "proposed" and st.rejected_result_count == 1
    assert st.observations["HP:0031615"].status.value == "reported_absent" and obs.event_id in st.superseded_event_ids
    assert [c.disease_ref for c in st.differential] == ["CUdisease:004", "CUdisease:005"]
    assert st.evidence[0].verdict.value == "WEAKENS" and st.escalations[0]["acknowledged"] is True
    # replay determinism: cached == rebuilt, hash stable, derive is pure
    rebuilt = store.rebuild_state(p.patient_id, e.encounter_id)
    assert rebuilt.model_dump(mode="json") == st.model_dump(mode="json") and rebuilt.state_hash == st.state_hash
    evs = store.list_events(p.patient_id, e.encounter_id)
    enc = store.get_encounter(p.patient_id, e.encounter_id)
    assert derive_state(enc, evs).state_hash == derive_state(enc, list(reversed(evs))).state_hash
    # closure in retrospective_benchmark mode needs the prospective checkpoint first
    with pytest.raises(InvalidEvent):
        a(p.patient_id, e.encounter_id, ev(EventType.closure, {"closure_reason": "fixture complete"}))
    seq = store.get_state(p.patient_id, e.encounter_id).last_seq
    a(p.patient_id, e.encounter_id, ev(EventType.plan_committed, {"basis_last_seq": seq, "recommendation_status": "deferred",
                                                                  "recommendation_reason": "fixture defers", "monitoring_gap": "fixture gap"},
                                       EventSource.model))
    a(p.patient_id, e.encounter_id, ev(EventType.case_finalized, {"information_exhausted": True}, EventSource.model))
    evs = store.list_events(p.patient_id, e.encounter_id)
    a(p.patient_id, e.encounter_id, ev(EventType.closure, {"closure_reason": "fixture complete"}))
    with pytest.raises(EncounterClosed):
        a(p.patient_id, e.encounter_id, ev(EventType.gap_identified, {"description": "late"}))
    assert store.get_encounter(p.patient_id, e.encounter_id).closed_at is not None
    bundle = store.export_bundle(p.patient_id, e.encounter_id)
    assert bundle["derived_state"]["closed"] is True and len(bundle["events"]) == len(evs) + 1
    assert bundle["encounter"]["encounter_id"] == e.encounter_id and "patient_history" in bundle


def test_seq_contiguous_under_concurrent_writers(store):
    p1, e1 = open_enc(store)
    p2, e2 = open_enc(store)
    errors = []

    def worker(pid, eid, n):
        try:
            for i in range(n):
                store.append_event(pid, eid, ev(EventType.gap_identified, {"description": f"g{i}"}))
        except Exception as ex:  # noqa: BLE001
            errors.append(ex)

    ts = [threading.Thread(target=worker, args=(p1.patient_id, e1.encounter_id, 25)),
          threading.Thread(target=worker, args=(p2.patient_id, e2.encounter_id, 25)),
          threading.Thread(target=worker, args=(p1.patient_id, e1.encounter_id, 25))]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert not errors
    s1 = [x.seq for x in store.list_events(p1.patient_id, e1.encounter_id)]
    s2 = [x.seq for x in store.list_events(p2.patient_id, e2.encounter_id)]
    assert s1 == list(range(1, 52)) and s2 == list(range(1, 27))


def test_review_queue_and_telemetry_sink(store):
    item = store.add_review_item(ReviewQueueItem(source_document="PMID:0000000", subject="X", relationship="TREATS",
                                                 object="Y", extraction_method="manual"))
    assert store.list_review_items("pending")[0].item_id == item.item_id
    store.record_query(QueryRecord("q1", "graph_counts", "MATCH (n) RETURN count(n)", {"password": "x"}, 0.0, 1.2, 1,
                                   False, None, "run1", None))
    log = store.query_telemetry("run1")
    assert log[0]["name"] == "graph_counts" and "<redacted>" in log[0]["params_json"]
    assert store.schema_version() == 3
    assert log[0]["category"] == "named"


def test_schema_v2_migrates_to_v3_without_losing_telemetry(tmp_path):
    path = tmp_path / "v2.sqlite3"
    conn = sqlite3.connect(path)
    for stmt in _MIGRATIONS[1]:
        conn.execute(stmt)
    conn.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (1, 'before')")
    for stmt in _MIGRATIONS[2]:
        conn.execute(stmt)
    conn.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (2, 'before')")
    conn.execute("INSERT INTO telemetry_query VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                 ("old-q", "old-run", None, "graph_counts", "MATCH (n) RETURN count(n)", "{}", 1.0, 2.0, 1, 0, None))
    conn.execute("INSERT INTO telemetry_tool VALUES (?,?,?,?,?,?,?,?,?)",
                 ("old-t", "old-run", None, "meta_health", 1.0, 2.0, 1, None, ""))
    conn.commit()
    conn.close()

    migrated = SQLiteStore(path)
    try:
        assert migrated.schema_version() == 3
        assert migrated.query_telemetry("old-run")[0]["category"] == "named"
        assert migrated.tool_telemetry("old-run")[0]["channel"] is None
        summary = migrated.telemetry_summary("old-run")
        assert summary["neo4j_queries_by_category"] == {"named": 1}
        assert summary["tool_calls_by_channel"] == {"unknown": 1}
    finally:
        migrated.close()
