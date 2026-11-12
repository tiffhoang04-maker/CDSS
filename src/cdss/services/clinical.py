"""Encounter-side clinical operations: the only pathways through which clinical facts enter
the store. Facts (observations, results) must declare a non-model source; interpretations
(differential, evidence) are recorded as model_inference. Nothing here writes to Neo4j."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from ..kg.reader import KGReader
from ..store.interface import Store, StoreError
from ..store.models import (ActionLifecycle, EncounterMode, EventInput, EventSource, EventType, EvidenceVerdict,
                            ObservationCategory, ObservationStatus, OperatorProfile, ProvenanceTier, ResultDocumentationStatus,
                            UNAVAILABLE_REASON_CODES)
from .grounding import DiseaseGrounder, PhenotypeGrounder, TermIndex
from .intake import IntakeSchema
from .pathway import PathwayService
from .results import ResultSchemaRegistry

FACT_SOURCES = {EventSource.operator, EventSource.patient_report, EventSource.harness, EventSource.system}


class ClinicalError(ValueError):
    pass


_RESULT_WORDS = ("negative", "positive", "grew", "growth", "isolated", "revealed", "detected", "not detected", "screening", "was normal",
                 "was abnormal", "result", "mmhg", "20/", "6/", "confirmed", "showed",
                 "decreased", "reduced", "elevated", "increased", " mm", " seconds", " sec", "µg", "ug/ml", "mic")


_NEW_FINDING_WORDS = ("developed", "increased", "decreased", "worsened", "worsening", "enlarged", "progressed", "persisted", "failed",
                      "recurred", "recurrence", "perforat", "new ", "rose to", "elevated", "abrupt", "despite", "did not heal", "non-healing")
_END_STATE_WORDS = ("healed", "resolved", "controlled", "absent", "improved", "final")


def _looks_like_new_finding(text: str) -> bool:
    low = (text or "").lower()
    if any(w in low for w in _NEW_FINDING_WORDS):
        return True
    return False


def _looks_like_result(text: str) -> bool:
    low = (text or "").lower()
    return any(w in low for w in _RESULT_WORDS)


def _utc(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


class ClinicalOps:
    def __init__(self, store: Store, reader: KGReader, disease_grounder: DiseaseGrounder,
                 phenotype_grounder: PhenotypeGrounder, term_index: TermIndex, result_schemas: ResultSchemaRegistry,
                 pathway: PathwayService, intake: IntakeSchema, kg_fingerprint: Optional[str], code_version: str,
                 confirmatory_edge_types: list[str], assessment_edge_types: Optional[list[str]] = None,
                 channel: str = "clinical_llm", decision=None, max_request_rounds: int = 2) -> None:
        self.max_request_rounds = max(1, int(max_request_rounds))   # interactive mode: request rounds per decision point
        self.channel = channel          # server-assigned; identifies the entry point, never client-supplied
        self.decision = decision        # DecisionOps, for recording rejected administration claims
        self.store, self.reader = store, reader
        self.dg, self.pg, self.index = disease_grounder, phenotype_grounder, term_index
        self.results, self.pathway, self.intake = result_schemas, pathway, intake
        self.kg_fingerprint, self.code_version = kg_fingerprint, code_version
        self.confirmatory_edge_types = list(confirmatory_edge_types)
        self.assessment_edge_types = list(assessment_edge_types or [])

    # ------------------------------------------------------------------ patients
    def patient_create(self, fields: Optional[dict], source: str = "operator") -> dict:
        normalized, errors = self.intake.normalize(fields or {}, source)
        if errors:
            raise ClinicalError("; ".join(errors))
        p = self.store.create_patient(normalized, self.intake.schema_version)
        return {"patient_id": p.patient_id, "fields": p.fields, "missing_fields": self.intake.missing(p.fields),
                "aliases": self.intake.last_aliases,
                "note": "registration complete; missing fields may be supplied incrementally via patient_update. Ask once for the safety "
                        "and risk fields (allergies, current_medications, contact_lens_wear, ocular_trauma, prior_ocular_surgery, "
                        "immunosuppression_or_systemic_autoimmune_disease, occupation_or_exposure); not_documented_in_source is a valid answer"}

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
        warnings: list[str] = []
        if operator_profile not in {p.value for p in OperatorProfile}:
            # Profiles other than not_applicable are inactive; an invented name is noise, not a decision. Fall back and say so.
            warnings.append(f"operator_profile '{operator_profile}' is not a known profile; opened with not_applicable "
                            f"(valid: {[p.value for p in OperatorProfile]}; only not_applicable is active)")
            operator_profile = OperatorProfile.not_applicable.value
        if mode not in {m.value for m in EncounterMode}:
            raise ClinicalError(f"unknown mode '{mode}'; valid: {[m.value for m in EncounterMode]} (development cases use retrospective_benchmark)")
        e = self.store.open_encounter(patient_id, OperatorProfile(operator_profile), EncounterMode(mode), presenting_complaint,
                                      self.code_version, self.kg_fingerprint)
        return {"encounter_id": e.encounter_id, "patient_id": patient_id, "mode": e.mode.value,
                "operator_profile": e.operator_profile.value, "stage": "intake", "presenting_complaint": presenting_complaint,
                "warnings": warnings}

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

    _STOP = {"the", "a", "an", "of", "in", "on", "at", "to", "and", "or", "was", "were", "is", "are", "no", "not", "with", "after",
             "before", "both", "eye", "eyes", "right", "left", "developed", "present", "observed", "noted", "mild", "moderate", "severe"}

    def _suggest_terms(self, text: str, category: str, max_terms: int = 3) -> list[dict]:
        """Narrow, advisory concept suggestions for a sentence that did not ground as a whole: ground 1-4 token sub-spans with the
        category's canonical grounder at its normal threshold. Suggestions never set grounded_ref; the model re-records the term."""
        if category in ("symptom", "exam", "phenotype"):
            grounder, node_type = self.pg, "phenotype"
        elif category == "history":
            grounder, node_type = self.dg, "disease"
        else:
            return []
        tokens = [t.strip(".,;:()[]") for t in text.split()]
        tokens = [t for t in tokens if t]
        if len(tokens) < 2:
            return []
        found: list[dict] = []
        seen: set[str] = set()
        for n in (1, 2, 3, 4):          # shortest span first so the suggestion is the term, not the clause around it
            for i in range(0, len(tokens) - n + 1):
                span = tokens[i:i + n]
                if all(t.lower() in self._STOP for t in span):
                    continue
                g = grounder.ground(" ".join(span))
                if g["status"] == "matched" and g.get("node") and g["node"]["ref"] not in seen:
                    seen.add(g["node"]["ref"])
                    found.append({"span": " ".join(span), "ref": g["node"]["ref"], "name": g["node"]["name"], "node_type": node_type})
                    if len(found) >= max_terms:
                        return found
        return found

    def submit_observations(self, patient_id: str, encounter_id: str, observations: list[dict], source: str) -> dict:
        src = EventSource(source)
        if src not in FACT_SOURCES:
            raise ClinicalError(f"observations must come from a factual source {sorted(s.value for s in FACT_SOURCES)}, not '{source}'")
        valid_status = [x.value for x in ObservationStatus]
        valid_category = [x.value for x in ObservationCategory]
        for o in observations:                       # validate the whole batch before anything is appended
            st_, cat_ = o.get("status", "unknown"), o.get("category", "other")
            if st_ not in valid_status:
                raise ClinicalError(f"observation status '{st_}' is not valid; use one of {valid_status}")
            if cat_ not in valid_category:
                raise ClinicalError(f"observation category '{cat_}' is not valid; use one of {valid_category}")
            if not (o.get("text") or "").strip():
                raise ClinicalError("observation text is required")
        recorded, unresolved, gaps, result_like, new_finding_like = [], [], [], [], []
        for o in observations:
            text, category = o.get("text", ""), o.get("category", "other")
            ref, grounding = self._ground_observation(text, category)
            if category == "outcome_report" and _looks_like_new_finding(text):
                new_finding_like.append({"text": text,
                                         "note": "ADVISORY: this outcome_report reads as a new clinical finding or complication rather than an "
                                                 "end-state outcome. Record new findings as exam or symptom observations so they open a new "
                                                 "decision point (differential update, KG actions, superseding plan_commit)."})
            if category not in ("treatment_report", "outcome_report", "prior_treatment"):
                hinted = self.results.actions_hinted_by_text(text)
                if hinted and _looks_like_result(text):
                    result_like.append({"text": text, "candidate_actions": hinted[:6],
                                        "note": "ADVISORY: this reads as an assessment result. Results belong in obs_submit_result against the "
                                                "performed KG action so the ledger, coverage and readiness can see them; an observation cannot "
                                                "complete an action."})
            payload = {"text": text, "detail": o.get("detail"), "timepoint": o.get("timepoint"), "category": category, "status": o.get("status", "unknown"),
                       "request_event_id": o.get("request_event_id"), "question_index": o.get("question_index"),
                       "reported_by": o.get("reported_by") or source, "observed_at": o.get("observed_at"),
                       "grounded_ref": ref,
                       "grounding": {**grounding, "submitted_via": "mcp_client", "kg_fingerprint": self.kg_fingerprint}}
            ev = self.store.append_event(patient_id, encounter_id, EventInput(source=src, type=EventType.observation, payload=payload),
                                         self.code_version)
            suggested = self._suggest_terms(text, category) if ref is None else []
            rec = {"event_id": ev.event_id, "text": text, "category": category, "status": payload["status"],
                   "grounded_ref": ref, "grounding_status": grounding.get("status"), "suggested_terms": suggested,
                   "suggestion_note": ("ADVISORY: the sentence did not ground, but these KG terms appear inside it; if one is the finding, "
                                       "re-record it with the canonical term as text and the sentence as detail so it can reach retrieval. "
                                       "No grounded_ref was assigned.") if suggested else None}
            recorded.append(rec)
            if ref is None and grounding.get("status") not in ("not_attempted",):
                unresolved.append({"text": text, "status": grounding.get("status"), "candidates": grounding.get("candidates", [])[:5]})
            if payload["status"] in ("unknown", "not_yet_assessed"):
                gaps.append({"text": text, "observation_status": payload["status"]})
        st = self.store.get_state(patient_id, encounter_id)
        return {"recorded": recorded, "unresolved": unresolved, "gaps": gaps, "possible_assessment_results": result_like,
                "possible_new_findings": new_finding_like, "reassessment_required": st.reassessment_pending,
                "new_information_after_plan": list(st.new_information_after_plan)}

    def submit_result(self, patient_id: str, encounter_id: str, payload: dict, source: str) -> dict:
        src = EventSource(source)
        action_ref = payload.get("action_ref", "")
        if src not in FACT_SOURCES:
            raise ClinicalError(f"results must come from a factual source {sorted(s.value for s in FACT_SOURCES)}, not '{source}'")
        node = self.reader.get_nodes([action_ref]).get(action_ref)
        reasons: list[str] = []
        valid_doc = [x.value for x in ResultDocumentationStatus]
        if payload.get("documentation_status") not in valid_doc:
            reasons.append(f"documentation_status '{payload.get('documentation_status')}' is not valid; use one of {valid_doc}")
        if node is None or "Action" not in node.labels:
            reasons.append(f"action_ref '{action_ref}' is not an Action in the KG")
        outcome = self.results.validate(action_ref, payload, node.props if node else None)
        reasons.extend(r for r in outcome.reasons if r not in reasons)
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
        prior_state = self.store.get_state(patient_id, encounter_id)
        request_id = next((r["event_id"] for r in reversed(prior_state.requests)
                           if any(i["kind"] == "action" and i["ref"] == action_ref for i in r["items"])), None)
        rp = {"action_ref": action_ref, "verbatim_result": payload.get("verbatim_result"), "structured": structured,
              "documentation_status": status, "observed_at": payload.get("observed_at"), "timepoint": payload.get("timepoint"),
              "performed_by": payload.get("performed_by"), "lifecycle": lifecycle, "submitted_via": self.channel,
              "request_event_id": request_id}
        ev = self.store.append_event(patient_id, encounter_id, EventInput(source=src, type=EventType.result, payload=rp,
                                                                          kg_fingerprint=self.kg_fingerprint), self.code_version)
        led = self.store.get_state(patient_id, encounter_id).actions.get(action_ref)
        proposed_blind = bool(led and led.proposed_before_result)
        notes = ["a recorded result is a fact; interpretation requires dx_record_evidence"]
        if not proposed_blind:
            notes.append(f"action {action_ref} was not proposed before its result arrived (benchmark signal, not an error): the workup "
                         "for this test was not part of the blind proposal")
        return {"accepted": True, "event_id": ev.event_id, "action_ref": action_ref, "family": outcome.family,
                "documentation_status": rp["documentation_status"], "lifecycle": rp["lifecycle"],
                "proposed_before_result": proposed_blind, "request_event_id": request_id, "notes": notes, "note": notes[0]}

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
                          source: str, resource_availability_override: Optional[dict] = None, reason_code: Optional[str] = None) -> dict:
        src = EventSource(source)
        st = ActionLifecycle(status)
        if reason_code is not None and reason_code not in UNAVAILABLE_REASON_CODES:
            raise ClinicalError(f"reason_code '{reason_code}' is not valid; use one of {list(UNAVAILABLE_REASON_CODES)}")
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
                                                                                   "reason_code": reason_code,
                                                                                   "resource_availability_override": resource_availability_override,
                                                                                   "submitted_via": self.channel}),
                                     self.code_version)
        out: dict[str, Any] = {"event_id": ev.event_id, "action_ref": action_ref, "status": status, "reason_code": reason_code}
        if reason_code == "not_performed_in_source":
            out["note"] = "recorded as not performed in the source case: this is an absent result, never a negative result"
        if st in (ActionLifecycle.unavailable, ActionLifecycle.declined, ActionLifecycle.failed):
            out["alternatives"] = self.pathway.alternatives_for_action(action_ref)
        return out

    # ------------------------------------------------------------------ interactive mode: request-driven disclosure
    def _open_request_items(self, patient_id: str, state) -> list[dict]:
        """Items of earlier requests that have not been answered. Intake-field items close when the patient field has any status
        other than not_yet_asked (an answer of not_documented_in_source closes it)."""
        fields = self.store.get_patient(patient_id).fields or {}
        open_items = []
        for req in state.requests:
            for i in req["items"]:
                if i["ref"] in req["answered"]:
                    continue
                if i["kind"] == "intake_field" and (fields.get(i["text"]) or {}).get("status", "not_yet_asked") != "not_yet_asked":
                    continue
                open_items.append({"request_event_id": req["event_id"], "ref": i["ref"], "kind": i["kind"], "text": i["text"]})
        return open_items

    def request_information(self, patient_id: str, encounter_id: str, action_refs: Optional[list[str]] = None,
                            questions: Optional[list[str]] = None, intake_fields: Optional[list[str]] = None,
                            timepoint: Optional[str] = None, rationale: Optional[str] = None) -> dict:
        """Interactive mode only. The model states what it wants: KG actions to perform (examination, tests, monitoring), history
        questions, or intake fields. The tester discloses only these. One round at a time; a capped number of rounds per decision
        point, after which a plan must be committed. Treatments are never requested."""
        enc = self.store.get_encounter(patient_id, encounter_id)
        if enc.mode != EncounterMode.interactive_simulation:
            raise ClinicalError("information_request is for interactive_simulation encounters; in other modes the user discloses the case in stages")
        action_refs = list(action_refs or [])
        questions = [q.strip() for q in (questions or []) if q and q.strip()]
        intake_fields = list(intake_fields or [])
        if not (action_refs or questions or intake_fields):
            raise ClinicalError("an information_request needs at least one action_ref, question or intake field")
        st = self.store.get_state(patient_id, encounter_id)
        has_plan = bool(st.active_plan_event_id)
        nodes = self.reader.get_nodes(action_refs) if action_refs else {}
        bad = [r for r in action_refs if r not in nodes or "Action" not in nodes[r].labels]
        if bad:
            raise ClinicalError(f"not KG actions: {bad}; request examinations and tests by KG action id")
        items: list[dict] = []
        for ref in action_refs:
            stage = self.results.stage_for(ref, has_plan)
            if stage == "treatment_planning":
                raise ClinicalError(f"{ref} is a treatment; treatments are proposed with rx_recommend and committed with plan_commit, never requested")
            if stage == "investigation" and not st.differential:
                raise ClinicalError(f"{ref} is a diagnostic investigation: record a working differential with dx_propose_differential "
                                    "before requesting investigations (examination and history may be requested first)")
            items.append({"ref": ref, "kind": "action", "stage": stage, "text": nodes[ref].name})
        for n, q in enumerate(questions):
            items.append({"ref": f"question:{n}", "kind": "question", "stage": "monitoring" if has_plan else "intake_history", "text": q})
        for f in intake_fields:
            name = self.intake.aliases.get(f, f)
            if name not in self.intake.fields:
                raise ClinicalError(f"unknown intake field '{f}'; known: {sorted(self.intake.fields)}")
            items.append({"ref": f"intake:{name}", "kind": "intake_field", "stage": "intake_history", "text": name})
        open_items = self._open_request_items(patient_id, st)
        if open_items:
            raise ClinicalError(f"a previous request is still open: {[(o['ref'], o['text']) for o in open_items]}. Record each answer first: "
                                "obs_submit_result for performed actions, action_set_status unavailable with reason_code not_performed_in_source "
                                "when the case does not document it, obs_submit citing request_event_id for questions, patient_update for intake fields")
        last_plan_seq = st.plan_commits[-1]["seq"] if st.plan_commits else 0
        rounds = sum(1 for r in st.requests if r["seq"] > last_plan_seq)
        if rounds >= self.max_request_rounds:
            raise ClinicalError(f"{rounds} request round(s) since the last committed plan (limit {self.max_request_rounds}): decide now. Commit a "
                                "plan with plan_commit (a provisional, deferred or escalated plan with stated limitations is acceptable), then "
                                "request more if needed")
        ev = self.store.append_event(patient_id, encounter_id, EventInput(
            source=EventSource.model, type=EventType.information_requested,
            payload={"items": items, "timepoint": timepoint, "rationale_from_model": rationale, "round_since_last_plan": rounds + 1,
                     "source_tier": ProvenanceTier.model_inference.value}), self.code_version)
        return {"request_event_id": ev.event_id, "items": items, "timepoint": timepoint, "rounds_used": rounds + 1,
                "rounds_remaining": self.max_request_rounds - (rounds + 1),
                "note": "the user will answer only these items. Record each answer: results against the action, "
                        "action_set_status unavailable with reason_code not_performed_in_source if the case does not document it, "
                        "observations with request_event_id for questions, patient_update for intake fields"}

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
        warnings: list[str] = []
        lead = min(grounded, key=lambda g: (g.get("rank") is None, g.get("rank") or 0))
        if not (lead.get("rationale") or "").strip():
            warnings.append(f"rank-1 candidate {lead['disease_ref']} has no rationale; state why it leads so the audit trail can show the "
                            "ranking was reasoned rather than inherited from retrieval order")
        ev = self.store.append_event(patient_id, encounter_id, EventInput(source=EventSource.model, type=EventType.differential_revised,
                                                                          payload={"candidates": [{k: v for k, v in g.items() if k != "name"} for g in grounded],
                                                                                   "source_tier": ProvenanceTier.model_inference.value}), self.code_version)
        return {"event_id": ev.event_id, "differential": grounded, "rejected": rejected, "warnings": warnings}

    def record_evidence(self, patient_id: str, encounter_id: str, disease_ref: str, basis_event_ids: list[str], verdict: str,
                        rationale: Optional[str]) -> dict:
        if verdict not in {v.value for v in EvidenceVerdict}:
            raise ClinicalError(f"verdict '{verdict}' is not valid; use one of {[v.value for v in EvidenceVerdict]}")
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
        assessment = assess_basis(self.reader, events, dref, basis_event_ids, self.confirmatory_edge_types, self.assessment_edge_types)
        direct_actions = set(assessment["kg_direct_diagnostic_actions"])
        notes = []
        if verdict in ("CONFIRMS", "EXCLUDES") and not assessment["direct_qualifying_results"]:
            if assessment["direct_assessment_results"]:
                notes.append(f"{verdict} recorded as a model interpretation whose basis holds only assessment-edge (ASSESSES_AaD) results; "
                             "these are structurally eligible to support or weaken, not to confirm or exclude")
            else:
                notes.append(f"{verdict} recorded as a model interpretation without a structurally eligible result in its basis; "
                             "ancestor-level or non-diagnostic basis can support or weaken but does not establish confirmation/exclusion")
        if not direct_actions:
            notes.append("the KG documents no confirmatory-edge (DIAGNOSES_AdD) action for this disease on the direct path "
                         "(no_kg_evidence_for, not evidence against)")   # the structural-eligibility note travels inside basis_assessment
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
    keys = ("text", "category", "status", "timepoint", "action_ref", "documentation_status", "verdict", "disease_ref", "to_stage", "states", "reason",
            "action_refs", "recommendation_status", "recommendation_event_ids", "monitoring_action_refs", "monitoring_gap", "basis_last_seq",
            "information_exhausted", "remaining_gaps")
    return {k: p[k] for k in keys if k in p}
