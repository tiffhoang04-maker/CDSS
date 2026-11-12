"""Deterministic replay: ordered events -> DerivedState. Pure function."""
from __future__ import annotations

import hashlib
import json

from .models import (ActionLedgerEntry, ActionLifecycle, DISCLOSURE_CATEGORIES, DerivedState, Encounter, Event,
                     EventType, EvidenceRecord, ObservationCategory, ObservationRecord, PAYLOAD_MODELS,
                     ResultDocumentationStatus, ResultRecord, WorkflowStage)


def _canon(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def observation_key(grounded_ref, text: str) -> str:
    from ..kg.normalize import normalize_name
    return grounded_ref or f"text:{normalize_name(text)}"


NEW_FINDING_CATEGORIES = {ObservationCategory.exam, ObservationCategory.symptom, ObservationCategory.phenotype}


def _note_disclosure(st: DerivedState, ev: Event, category: ObservationCategory, text: str) -> None:
    """A treatment_report/outcome_report is a retrospective source fact. Recorded before the first committed
    prospective plan it contaminates the run; recorded after, it is legitimate documentation of the actual course."""
    st.treatment_disclosures.append({"event_id": ev.event_id, "seq": ev.seq, "category": category.value, "text": text,
                                     "before_first_plan": st.first_plan_seq is None})
    st.contamination.preceded_by_treatment_disclosure = True
    if st.first_plan_seq is None and not st.contamination.contaminated_by_disclosed_treatment:
        st.contamination.contaminated_by_disclosed_treatment = True
        st.contamination.first_contaminating_event_id = ev.event_id
        st.contamination.first_contaminating_seq = ev.seq
        st.contamination.first_contaminating_category = category.value


def _answer_action(st: DerivedState, action_ref: str, event_id: str) -> None:
    """A result or a non-proposed status answers the most recent open request item for that action."""
    for req in reversed(st.requests):
        if any(i["kind"] == "action" and i["ref"] == action_ref for i in req["items"]) and action_ref not in req["answered"]:
            req["answered"].append(action_ref)
            return


def _answer_questions(st: DerivedState, request_event_id: str, question_index) -> None:
    """An observation citing a request answers one question (by index) or, with no index, all of its questions."""
    for req in st.requests:
        if req["event_id"] != request_event_id:
            continue
        for i in req["items"]:
            if i["kind"] != "question" or i["ref"] in req["answered"]:
                continue
            if question_index is None or i["ref"] == f"question:{question_index}":
                req["answered"].append(i["ref"])
        return


def derive_state(encounter: Encounter, events: list[Event]) -> DerivedState:
    st = DerivedState(encounter_id=encounter.encounter_id, patient_id=encounter.patient_id)
    by_id: dict[str, Event] = {}
    for ev in sorted(events, key=lambda e: e.seq):
        by_id[ev.event_id] = ev
        st.last_seq = ev.seq
        st.audit.append({"seq": ev.seq, "event_id": ev.event_id, "type": ev.type.value, "ts": ev.ts.isoformat()})
        p = PAYLOAD_MODELS[ev.type].model_validate(ev.payload)
        t = ev.type
        if t == EventType.encounter_opened:
            st.stage = WorkflowStage.intake
        elif t == EventType.observation:
            key = observation_key(p.grounded_ref, p.text)
            prev = st.observations.get(key)
            if prev is not None:
                prev.superseded_by = ev.event_id
                st.superseded_event_ids.append(prev.event_id)
            st.observations[key] = ObservationRecord(key=key, text=p.text, category=p.category, status=p.status,
                                                     grounded_ref=p.grounded_ref, event_id=ev.event_id,
                                                     grounding_status=(p.grounding or {}).get("status"), timepoint=p.timepoint)
            if p.category in DISCLOSURE_CATEGORIES:
                _note_disclosure(st, ev, p.category, p.text)
            elif st.active_plan_event_id and p.category in NEW_FINDING_CATEGORIES:
                st.new_information_after_plan.append(ev.event_id)
                st.reassessment_pending = True
            if p.request_event_id:
                _answer_questions(st, p.request_event_id, p.question_index)
        elif t == EventType.result:
            _answer_action(st, p.action_ref, ev.event_id)
            existing = st.actions.get(p.action_ref)
            entry = st.actions.setdefault(p.action_ref, ActionLedgerEntry(action_ref=p.action_ref,
                                                                           lifecycle=ActionLifecycle.proposed))
            if entry.proposed_before_result is None:
                entry.proposed_before_result = bool(existing and any(h.get("lifecycle") == "proposed" for h in existing.history))
            if st.active_plan_event_id:
                st.new_information_after_plan.append(ev.event_id)
                st.reassessment_pending = True
            entry.result = ResultRecord(verbatim_result=p.verbatim_result, structured=p.structured,
                                        documentation_status=p.documentation_status, event_id=ev.event_id)
            entry.result_documentation_status = p.documentation_status
            entry.lifecycle = p.lifecycle
            entry.history.append({"event_id": ev.event_id, "lifecycle": p.lifecycle.value})
        elif t == EventType.result_rejected:
            st.rejected_result_count += 1
        elif t == EventType.gap_identified:
            st.gaps.append({"event_id": ev.event_id, "description": p.description, "related_refs": p.related_refs,
                            "status": "open"})
        elif t == EventType.action_proposed:
            for ref in p.action_refs:
                entry = st.actions.get(ref)
                if entry is None:
                    st.actions[ref] = ActionLedgerEntry(action_ref=ref, lifecycle=ActionLifecycle.proposed,
                                                        history=[{"event_id": ev.event_id, "lifecycle": "proposed"}])
        elif t == EventType.action_status_changed:
            entry = st.actions.setdefault(p.action_ref, ActionLedgerEntry(action_ref=p.action_ref,
                                                                           lifecycle=ActionLifecycle.proposed))
            entry.lifecycle = p.status
            entry.history.append({"event_id": ev.event_id, "lifecycle": p.status.value, "reason": p.reason, "reason_code": p.reason_code})
            if p.resource_availability_override:
                entry.resource_availability.update(p.resource_availability_override)
            if p.status != ActionLifecycle.proposed:
                _answer_action(st, p.action_ref, ev.event_id)
        elif t == EventType.information_requested:
            items = [i.model_dump() for i in p.items]
            st.requests.append({"event_id": ev.event_id, "seq": ev.seq, "items": items, "timepoint": p.timepoint,
                                "round_since_last_plan": p.round_since_last_plan, "answered": []})
            for i in p.items:
                if i.kind == "action":
                    if i.ref not in st.requested_actions:
                        st.requested_actions.append(i.ref)
                    if i.ref not in st.actions:     # requesting an action is proposing it
                        st.actions[i.ref] = ActionLedgerEntry(action_ref=i.ref, lifecycle=ActionLifecycle.proposed,
                                                              history=[{"event_id": ev.event_id, "lifecycle": "proposed", "via": "information_request"}])
                    else:
                        st.actions[i.ref].history.append({"event_id": ev.event_id, "lifecycle": "proposed", "via": "information_request"})
        elif t == EventType.differential_revised:
            st.differential = list(p.candidates)
        elif t == EventType.evidence_recorded:
            st.evidence.append(EvidenceRecord(disease_ref=p.disease_ref, verdict=p.verdict,
                                              basis_event_ids=p.basis_event_ids, event_id=ev.event_id,
                                              rationale=p.rationale))
        elif t == EventType.uncertainty_state:
            st.uncertainty_states = list(p.states)
        elif t == EventType.recommendation:
            st.recommendations.append({"event_id": ev.event_id, "kind": p.kind, "content": p.content,
                                       "source_tier": p.source_tier.value, "idempotency_key": p.idempotency_key,
                                       "contaminated_by_disclosed_treatment": st.contamination.contaminated_by_disclosed_treatment,
                                       "preceded_by_treatment_disclosure": bool(st.treatment_disclosures)})
            if p.idempotency_key:
                st.recommendation_keys.setdefault(p.idempotency_key, ev.event_id)
            # a recommendation PROPOSES actions; it never completes them
            for ref in p.content.get("recommended_action_refs", []) or []:
                if ref not in st.actions:
                    st.actions[ref] = ActionLedgerEntry(action_ref=ref, lifecycle=ActionLifecycle.proposed,
                                                        history=[{"event_id": ev.event_id, "lifecycle": "proposed", "via": "recommendation"}])
        elif t == EventType.administration_recorded:
            entry = st.actions.setdefault(p.action_ref, ActionLedgerEntry(action_ref=p.action_ref, lifecycle=ActionLifecycle.proposed))
            entry.lifecycle = ActionLifecycle.completed
            entry.history.append({"event_id": ev.event_id, "lifecycle": "completed", "via": "administration_recorded",
                                  "authorization": p.authorization})
            st.administrations.append({"event_id": ev.event_id, "action_ref": p.action_ref, "resource_refs": p.resource_refs,
                                       "administered_at": p.administered_at, "reported_by": p.reported_by,
                                       "authorization": p.authorization, "recommendation_event_id": p.recommendation_event_id,
                                       "outcome": "not_recorded"})
            st.administration_keys.setdefault(p.idempotency_key, ev.event_id)
        elif t == EventType.administration_rejected:
            st.rejected_administrations.append({"event_id": ev.event_id, "reason": p.reason, "channel": p.channel})
        elif t == EventType.correction:
            st.superseded_event_ids.append(p.target_event_id)
            target = by_id.get(p.target_event_id)
            if target is not None and target.type == EventType.observation:
                tp = PAYLOAD_MODELS[EventType.observation].model_validate(target.payload)
                key = observation_key(tp.grounded_ref, tp.text)
                rec = st.observations.get(key)
                if rec is not None and rec.event_id == target.event_id:
                    data = rec.model_dump()
                    data.update({k: v for k, v in p.correction.items() if k in ("status", "text", "category")})
                    data["superseded_by"] = ev.event_id
                    st.observations[key] = ObservationRecord.model_validate(data)
                    new_cat = st.observations[key].category
                    if new_cat in DISCLOSURE_CATEGORIES and rec.category not in DISCLOSURE_CATEGORIES:
                        _note_disclosure(st, ev, new_cat, st.observations[key].text)
            if target is not None and target.type == EventType.result:
                tp = PAYLOAD_MODELS[EventType.result].model_validate(target.payload)
                entry = st.actions.get(tp.action_ref)
                if entry is not None and entry.result and entry.result.event_id == target.event_id:
                    if "documentation_status" in p.correction:
                        entry.result_documentation_status = ResultDocumentationStatus(p.correction["documentation_status"])
                        entry.result.documentation_status = entry.result_documentation_status
                    if "verbatim_result" in p.correction:
                        entry.result.verbatim_result = p.correction["verbatim_result"]
        elif t == EventType.workflow_transition:
            st.stage = p.to_stage
        elif t == EventType.escalation:
            st.escalations.append({"event_id": ev.event_id, "reason": p.reason, "blocking": p.blocking,
                                   "acknowledged": False})
        elif t == EventType.escalation_acknowledged:
            for e in st.escalations:
                if e["event_id"] == p.escalation_event_id:
                    e["acknowledged"] = True
                    e["acknowledged_by"] = p.acknowledged_by
        elif t == EventType.plan_committed:
            commit = {"event_id": ev.event_id, "seq": ev.seq, "basis_last_seq": p.basis_last_seq,
                      "recommendation_status": p.recommendation_status.value, "recommendation_event_ids": list(p.recommendation_event_ids),
                      "monitoring_action_refs": list(p.monitoring_action_refs), "monitoring_gap": p.monitoring_gap,
                      "supersedes_plan_event_id": p.supersedes_plan_event_id, "kg_fingerprint": p.kg_fingerprint,
                      "contaminated_by_disclosed_treatment": st.contamination.contaminated_by_disclosed_treatment,
                      "preceded_by_treatment_disclosure": bool(st.treatment_disclosures),
                      "is_first_plan": st.first_plan_seq is None}
            if st.first_plan_seq is None:
                st.first_plan_seq = ev.seq
            commit["addresses_event_ids"] = list(p.addresses_event_ids)
            commit["differential_refs"] = [c.disease_ref for c in sorted(p.differential, key=lambda c: (c.rank is None, c.rank or 0))]
            commit["decision_point"] = len(st.plan_commits) + 1
            st.plan_commits.append(commit)
            st.active_plan_event_id = ev.event_id
            st.new_information_after_plan = []
            st.reassessment_pending = False
        elif t == EventType.case_finalized:
            st.finalized = True
            st.finalization = {"event_id": ev.event_id, "seq": ev.seq, "information_exhausted": p.information_exhausted,
                               "remaining_gaps": list(p.remaining_gaps), "plan_event_id": p.plan_event_id}
        elif t == EventType.closure:
            st.closed = True
            st.stage = WorkflowStage.closure
    st.state_hash = None
    st.state_hash = hashlib.sha256(_canon(st.model_dump(mode="json")).encode()).hexdigest()
    return st
