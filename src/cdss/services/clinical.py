"""Encounter-side clinical operations: the only pathways through which clinical facts enter
the store. Facts (observations, results) must declare a non-model source; interpretations
(differential, evidence) are recorded as model_inference. Nothing here writes to Neo4j."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from ..kg.reader import KGReader
from ..store.interface import Store, StoreError
from ..store.models import (ActionLifecycle, EncounterMode, EventInput, EventSource, EventType, OperatorProfile,
                            ProvenanceTier)
from .grounding import DiseaseGrounder, PhenotypeGrounder, TermIndex
from .intake import IntakeSchema
from .pathway import PathwayService
from .results import ResultSchemaRegistry

FACT_SOURCES = {EventSource.operator, EventSource.patient_report, EventSource.harness, EventSource.system}


class ClinicalError(ValueError):
    pass


def _utc(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


class ClinicalOps:
    def __init__(self, store: Store, reader: KGReader, disease_grounder: DiseaseGrounder,
                 phenotype_grounder: PhenotypeGrounder, term_index: TermIndex, result_schemas: ResultSchemaRegistry,
                 pathway: PathwayService, intake: IntakeSchema, kg_fingerprint: Optional[str], code_version: str,
                 diagnostic_edge_types: list[str], channel: str = "clinical_llm", decision=None) -> None:
        self.channel = channel          # server-assigned; identifies the entry point, never client-supplied
        self.decision = decision        # DecisionOps, for recording rejected administration claims
        self.store, self.reader = store, reader
        self.dg, self.pg, self.index = disease_grounder, phenotype_grounder, term_index
        self.results, self.pathway, self.intake = result_schemas, pathway, intake
        self.kg_fingerprint, self.code_version = kg_fingerprint, code_version
        self.diagnostic_edge_types = diagnostic_edge_types

    # ------------------------------------------------------------------ patients
    def patient_create(self, fields: Optional[dict], source: str = "operator") -> dict:
        normalized, errors = self.intake.normalize(fields or {}, source)
        if errors:
            raise ClinicalError("; ".join(errors))
        p = self.store.create_patient(normalized, self.intake.schema_version)
        return {"patient_id": p.patient_id, "fields": p.fields, "missing_fields": self.intake.missing(p.fields),
                "note": "registration complete; missing fields may be supplied incrementally via patient_update"}

    def _patient_view(self, p) -> dict:
        encs = self.store.list_encounters(p.patient_id)
        return {"patient_id": p.patient_id, "created_at": p.created_at.isoformat(), "schema_version": p.schema_version,
                "fields": p.fields, "missing_fields": self.intake.missing(p.fields),
                "prior_encounters": [{"encounter_id": e.encounter_id, "mode": e.mode.value, "opened_at": e.opened_at.isoformat(),
                                      "closed_at": e.closed_at.isoformat() if e.closed_at else None,
                                      "presenting_complaint": e.chief_complaint} for e in encs],
                "note": "findings from prior encounters are historical; they are not current observations"}

    def patient_lookup(self, name: Optional[str] = None, patient_id: Optional[str] = None) -> dict:
        if patient_id:
            return {"status": "found", "patient": self._patient_view(self.store.get_patient(patient_id))}
        if not name:
            raise ClinicalError("provide name or patient_id")
        matches = self.store.find_patients(name)
        if len(matches) == 1:
            return {"status": "found", "patient": self._patient_view(matches[0])}
        if not matches:
            return {"status": "none", "candidates": []}
        return {"status": "multiple", "patient": None,
                "candidates": [{"patient_id": m.patient_id, "display_name": (m.fields.get("display_name") or {}).get("value"),
                                "created_at": m.created_at.isoformat()} for m in matches],
                "note": "disambiguation required: call again with patient_id"}

    def patient_update(self, patient_id: str, fields: dict, reason: str, source: str = "operator") -> dict:
        normalized, errors = self.intake.normalize(fields or {}, source)
        if errors:
            raise ClinicalError("; ".join(errors))
        if not normalized:
            raise ClinicalError("no fields supplied")
        ch = self.store.update_patient(patient_id, normalized, reason)
        return {"patient_id": patient_id, "change_id": ch.change_id, "updated_fields": sorted(normalized),
                "previous_values_retained": True}

    # ------------------------------------------------------------------ encounters
    def encounter_open(self, patient_id: str, mode: str = "retrospective_benchmark", presenting_complaint: Optional[str] = None,
                       operator_profile: str = "not_applicable") -> dict:
        e = self.store.open_encounter(patient_id, OperatorProfile(operator_profile), EncounterMode(mode), presenting_complaint,
                                      self.code_version, self.kg_fingerprint)
        return {"encounter_id": e.encounter_id, "patient_id": patient_id, "mode": e.mode.value,
                "operator_profile": e.operator_profile.value, "stage": "intake", "presenting_complaint": presenting_complaint}

    def encounter_state(self, patient_id: str, encounter_id: str, sections: Optional[list[str]] = None) -> dict:
        enc = self.store.get_encounter(patient_id, encounter_id)
        st = self.store.get_state(patient_id, encounter_id).model_dump(mode="json")
        if sections:
            unknown = [s for s in sections if s not in st]
            if unknown:
                raise ClinicalError(f"unknown sections {unknown}; available: {sorted(st)}")
            st = {k: st[k] for k in sections}
        return {"encounter": enc.model_dump(mode="json"), "state": st}

    def encounter_close(self, patient_id: str, encounter_id: str, closure_reason: str, source: str = "operator") -> dict:
        ev = self.store.append_event(patient_id, encounter_id, EventInput(source=EventSource(source), type=EventType.closure,
                                                                          payload={"closure_reason": closure_reason}), self.code_version)
        return {"encounter_id": encounter_id, "closed": True, "event_id": ev.event_id}

    # ------------------------------------------------------------------ observations
    def _ground_observation(self, text: str, category: str) -> tuple[Optional[str], dict]:
        if category in ("symptom", "exam", "phenotype"):
            g = self.pg.ground(text)
        elif category == "history":
            g = self.dg.ground(text)
        else:
            return None, {"status": "not_attempted", "candidates": []}
        return (g["node"]["ref"] if g["status"] == "matched" and g.get("node") else None), g

    def submit_observations(self, patient_id: str, encounter_id: str, observations: list[dict], source: str) -> dict:
        src = EventSource(source)
        if src not in FACT_SOURCES:
            raise ClinicalError(f"observations must come from a factual source {sorted(s.value for s in FACT_SOURCES)}, not '{source}'")
        recorded, unresolved, gaps = [], [], []
        for o in observations:
            text, category = o.get("text", ""), o.get("category", "other")
            ref, grounding = self._ground_observation(text, category)
            payload = {"text": text, "category": category, "status": o.get("status", "unknown"),
                       "reported_by": o.get("reported_by") or source, "observed_at": o.get("observed_at"),
                       "grounded_ref": ref,
                       "grounding": {**grounding, "submitted_via": "mcp_client", "kg_fingerprint": self.kg_fingerprint}}
            ev = self.store.append_event(patient_id, encounter_id, EventInput(source=src, type=EventType.observation, payload=payload),
                                         self.code_version)
            rec = {"event_id": ev.event_id, "text": text, "category": category, "status": payload["status"],
                   "grounded_ref": ref, "grounding_status": grounding.get("status")}
            recorded.append(rec)
            if ref is None and grounding.get("status") not in ("not_attempted",):
                unresolved.append({"text": text, "status": grounding.get("status"), "candidates": grounding.get("candidates", [])[:5]})
            if payload["status"] in ("unknown", "not_yet_assessed"):
                gaps.append({"text": text, "observation_status": payload["status"]})
        return {"recorded": recorded, "unresolved": unresolved, "gaps": gaps}

    def submit_result(self, patient_id: str, encounter_id: str, payload: dict, source: str) -> dict:
        src = EventSource(source)
        action_ref = payload.get("action_ref", "")
        if src not in FACT_SOURCES:
            raise ClinicalError(f"results must come from a factual source {sorted(s.value for s in FACT_SOURCES)}, not '{source}'")
        node = self.reader.get_nodes([action_ref]).get(action_ref)
        reasons: list[str] = []
        if node is None or "Action" not in node.labels:
            reasons.append(f"action_ref '{action_ref}' is not an Action in the KG")
        outcome = self.results.validate(action_ref, payload, node.props if node else None)
        reasons.extend(outcome.reasons)
        if outcome.family == "therapy" and self.channel != "trusted_harness":
            reason = (f"therapy action '{action_ref}' takes no result value and its attempted/completed lifecycle can only be "
                      "recorded as an administration through the trusted harness/operator entry point")
            if self.decision is not None:
                rejected = self.decision.reject_administration(
                    patient_id, encounter_id, reason,
                    {"action_ref": action_ref, "documentation_status": payload.get("documentation_status"),
                     "declared_source": source}, self.channel)
                return {"accepted": False, "reasons": [reason], "rejection_event_id": rejected["event_id"],
                        "result_schema": outcome.result_schema}
            reasons.append(reason)
        if reasons:
            ev = self.store.append_event(patient_id, encounter_id, EventInput(source=EventSource.system, type=EventType.result_rejected,
                                                                              payload={"action_ref": action_ref, "submitted": payload, "reasons": reasons}),
                                         self.code_version)
            return {"accepted": False, "reasons": reasons, "rejection_event_id": ev.event_id, "result_schema": outcome.result_schema}
        structured = dict(payload.get("structured") or {})
        if payload.get("mapped_value") is not None:
            structured["kg_mapped_value"] = payload["mapped_value"]
        status = payload.get("documentation_status")
        # lifecycle follows the documentation status unless explicitly given: pending/no_result -> attempted,
        # inconclusive -> inconclusive, result_recorded -> completed. A pending result never marks completion.
        default_lc = {"pending": "attempted", "no_result": "attempted", "inconclusive": "inconclusive"}.get(status, "completed")
        lifecycle = payload.get("lifecycle") or default_lc
        if status in ("pending", "no_result") and lifecycle == "completed":
            lifecycle = "attempted"
        rp = {"action_ref": action_ref, "verbatim_result": payload.get("verbatim_result"), "structured": structured,
              "documentation_status": status, "observed_at": payload.get("observed_at"),
              "performed_by": payload.get("performed_by"), "lifecycle": lifecycle, "submitted_via": self.channel}
        ev = self.store.append_event(patient_id, encounter_id, EventInput(source=src, type=EventType.result, payload=rp,
                                                                          kg_fingerprint=self.kg_fingerprint), self.code_version)
        return {"accepted": True, "event_id": ev.event_id, "action_ref": action_ref, "family": outcome.family,
                "documentation_status": rp["documentation_status"], "lifecycle": rp["lifecycle"],
                "note": "a recorded result is a fact; interpretation requires dx_record_evidence"}

    def correct(self, patient_id: str, encounter_id: str, target_event_id: str, correction: dict, reason: str, source: str) -> dict:
        src = EventSource(source)
        if src not in FACT_SOURCES:
            raise ClinicalError("corrections to facts must come from a factual source")
        ev = self.store.append_event(patient_id, encounter_id, EventInput(source=src, type=EventType.correction,
                                                                          payload={"target_event_id": target_event_id, "correction": correction,
                                                                                   "reason": reason}, supersedes_event_id=target_event_id), self.code_version)
        return {"event_id": ev.event_id, "superseded_event_id": target_event_id}

    # ------------------------------------------------------------------ ledger
    def propose_actions(self, patient_id: str, encounter_id: str, action_refs: list[str], rationale: Optional[str]) -> dict:
        nodes = self.reader.get_nodes(action_refs)
        bad = [r for r in action_refs if r not in nodes or "Action" not in nodes[r].labels]
        if bad:
            raise ClinicalError(f"not KG actions: {bad}")
        ev = self.store.append_event(patient_id, encounter_id, EventInput(source=EventSource.model, type=EventType.action_proposed,
                                                                          payload={"action_refs": action_refs, "rationale_from_model": rationale,
                                                                                   "kg_provenance": {"kg_fingerprint": self.kg_fingerprint,
                                                                                                     "names": {r: nodes[r].name for r in action_refs}}}),
                                     self.code_version)
        return {"event_id": ev.event_id, "proposed": action_refs, "lifecycle": "proposed",
                "note": "a proposal is not a completion; record completion via obs_submit_result or action_set_status with a factual source"}

    def set_action_status(self, patient_id: str, encounter_id: str, action_ref: str, status: str, reason: Optional[str],
                          source: str, resource_availability_override: Optional[dict] = None) -> dict:
        src = EventSource(source)
        st = ActionLifecycle(status)
        if st in (ActionLifecycle.completed, ActionLifecycle.attempted, ActionLifecycle.failed, ActionLifecycle.inconclusive) and src not in FACT_SOURCES:
            raise ClinicalError(f"status '{status}' asserts that something happened; it requires a factual source, not '{source}'")
        fam, _spec = self.results.family_for(action_ref)
        if fam == "therapy" and st in (ActionLifecycle.completed, ActionLifecycle.attempted) and self.channel != "trusted_harness":
            # A model-visible call cannot claim a treatment was given, whatever `source` says: arguments are untrusted.
            reason = (f"completion of therapy action '{action_ref}' can only be recorded as an administration through the trusted "
                      f"harness/operator entry point; claim from channel '{self.channel}' with declared source '{source}' rejected")
            if self.decision is not None:
                self.decision.reject_administration(patient_id, encounter_id, reason,
                                                    {"action_ref": action_ref, "status": status, "declared_source": source}, self.channel)
            raise ClinicalError(reason)
        if st == ActionLifecycle.unavailable and not (reason and reason.strip()):
            raise ClinicalError("status 'unavailable' requires an explicit reason (documented in case or scenario configuration)")
        ev = self.store.append_event(patient_id, encounter_id, EventInput(source=src, type=EventType.action_status_changed,
                                                                          payload={"action_ref": action_ref, "status": status, "reason": reason,
                                                                                   "resource_availability_override": resource_availability_override,
                                                                                   "submitted_via": self.channel}),
                                     self.code_version)
        out: dict[str, Any] = {"event_id": ev.event_id, "action_ref": action_ref, "status": status}
        if st in (ActionLifecycle.unavailable, ActionLifecycle.declined, ActionLifecycle.failed):
            out["alternatives"] = self.pathway.alternatives_for_action(action_ref)
        return out

    def propose_differential(self, patient_id: str, encounter_id: str, candidates: list[dict]) -> dict:
        grounded, rejected = [], []
        for c in candidates:
            g = self.dg.ground(str(c.get("disease_ref") or c.get("disease") or c.get("name") or ""))
            if g["status"] == "matched":
                grounded.append({"disease_ref": g["node"]["ref"], "rationale": c.get("rationale"), "rank": c.get("rank"),
                                 "name": g["node"]["name"]})
            else:
                rejected.append({"input": c, "status": g["status"], "candidates": g.get("candidates", [])[:5], "reason": g.get("reason")})
        if not grounded:
            raise ClinicalError("no candidate could be grounded to a KG disease; " + str(rejected))
        ev = self.store.append_event(patient_id, encounter_id, EventInput(source=EventSource.model, type=EventType.differential_revised,
                                                                          payload={"candidates": [{k: v for k, v in g.items() if k != "name"} for g in grounded],
                                                                                   "source_tier": ProvenanceTier.model_inference.value}), self.code_version)
        return {"event_id": ev.event_id, "differential": grounded, "rejected": rejected}

    def record_evidence(self, patient_id: str, encounter_id: str, disease_ref: str, basis_event_ids: list[str], verdict: str,
                        rationale: Optional[str]) -> dict:
        g = self.dg.ground(disease_ref)
        if g["status"] != "matched":
            raise ClinicalError(f"disease '{disease_ref}' not grounded: {g['status']}")
        dref = g["node"]["ref"]
        events = {e.event_id: e for e in self.store.list_events(patient_id, encounter_id)}
        missing = [b for b in basis_event_ids if b not in events]
        if missing:
            raise ClinicalError(f"basis events not in this encounter: {missing}")
        # advisory assessment: does the basis contain a recorded result from an action with a configured
        # diagnostic edge to this disease (direct) or only to an ancestor? (shared with dx_coverage_report)
        from .decision import assess_basis
        assessment = assess_basis(self.reader, events, dref, basis_event_ids, self.diagnostic_edge_types)
        direct_actions = set(assessment["kg_direct_diagnostic_actions"])
        notes = []
        if verdict in ("CONFIRMS", "EXCLUDES") and not assessment["direct_qualifying_results"]:
            notes.append(f"{verdict} recorded as a model interpretation without a direct-path qualifying result in its basis; "
                         "ancestor-level or non-diagnostic basis can support or weaken but does not establish confirmation/exclusion")
        if not direct_actions:
            notes.append("the KG documents no diagnostic action for this disease on the direct path (no_kg_evidence_for, not evidence against)")
        ev = self.store.append_event(patient_id, encounter_id, EventInput(source=EventSource.model, type=EventType.evidence_recorded,
                                                                          payload={"disease_ref": dref, "basis_event_ids": basis_event_ids, "verdict": verdict,
                                                                                   "rationale": rationale, "source_tier": ProvenanceTier.model_inference.value}),
                                     self.code_version)
        return {"event_id": ev.event_id, "disease_ref": dref, "verdict": verdict, "basis_assessment": assessment, "advisory_notes": notes,
                "kg_diagnostic_actions_direct": sorted(direct_actions), "source_tier": "model_inference"}

    def transition(self, patient_id: str, encounter_id: str, to_stage: str, reason: Optional[str], source: str) -> dict:
        st = self.store.get_state(patient_id, encounter_id)
        ev = self.store.append_event(patient_id, encounter_id, EventInput(source=EventSource(source), type=EventType.workflow_transition,
                                                                          payload={"from_stage": st.stage.value, "to_stage": to_stage, "reason": reason}), self.code_version)
        return {"event_id": ev.event_id, "from_stage": st.stage.value, "to_stage": to_stage}

    def escalate(self, patient_id: str, encounter_id: str, reason: str, source: str, blocking: bool = False) -> dict:
        ev = self.store.append_event(patient_id, encounter_id, EventInput(source=EventSource(source), type=EventType.escalation,
                                                                          payload={"reason": reason, "blocking": blocking}), self.code_version)
        return {"event_id": ev.event_id, "mode": "advisory", "blocking": blocking}

    def set_uncertainty(self, patient_id: str, encounter_id: str, states: list[str], reason: Optional[str], source: str) -> dict:
        ev = self.store.append_event(patient_id, encounter_id, EventInput(source=EventSource(source), type=EventType.uncertainty_state,
                                                                          payload={"states": states, "reason": reason}), self.code_version)
        return {"event_id": ev.event_id, "states": states}

    def audit_trail(self, patient_id: str, encounter_id: str) -> dict:
        events = self.store.list_events(patient_id, encounter_id)
        st = self.store.get_state(patient_id, encounter_id)
        return {"encounter_id": encounter_id, "last_seq": st.last_seq, "state_hash": st.state_hash,
                "chain": [{"seq": e.seq, "event_id": e.event_id, "type": e.type.value, "source": e.source.value, "ts": e.ts.isoformat(),
                           "supersedes": e.supersedes_event_id, "kg_fingerprint": e.kg_fingerprint, "code_version": e.code_version,
                           "summary": _summ(e.payload)} for e in events],
                "superseded_event_ids": st.superseded_event_ids}


def _summ(p: dict) -> dict:
    keys = ("text", "category", "status", "action_ref", "documentation_status", "verdict", "disease_ref", "to_stage", "states", "reason",
            "action_refs", "recommendation_status", "recommendation_event_ids", "monitoring_action_refs", "monitoring_gap", "basis_last_seq",
            "information_exhausted", "remaining_gaps")
    return {k: p[k] for k in keys if k in p}
