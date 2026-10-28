"""Step 5 decision support: diagnostic coverage, advisory readiness, treatment proposals, and the
trusted administration boundary.

Everything here is a deterministic projection of (recorded events) x (KG retrieval) x (approved config).
Nothing here creates clinical facts, probabilities or confidence scores. Strict separation is kept among:
  KG facts (kg_fact) | recorded observations/results (encounter_observation) | model interpretations
  (model_inference) | treatment proposals (recommendation events) | explicitly authorized reported
  administration (administration_recorded, source assigned by the trusted entry point).
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Iterable, Optional

from ..kg.normalize import normalize_name
from ..kg.reader import KGReader
from ..store.interface import Store
from ..store.models import (ActionLifecycle, Event, EventInput, EventSource, EventType, ProvenanceTier,
                            ResourceAvailability, UncertaintyState)
from .pathway import PathwayService

SUPPORTIVE = {"SUPPORTS", "CONFIRMS"}
WEAKENING = {"WEAKENS", "EXCLUDES"}
TESTED_LIFECYCLES = {ActionLifecycle.completed.value, ActionLifecycle.inconclusive.value}
UNAVAILABLE_LIFECYCLES = {ActionLifecycle.unavailable.value, ActionLifecycle.declined.value}
UNAVAILABLE_AVAILABILITY = {ResourceAvailability.documented_unavailable.value, ResourceAvailability.configured_unavailable.value}


class DecisionError(ValueError):
    pass


def _key(*parts: Any) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:32]


def assess_basis(reader: KGReader, events_by_id: dict[str, Event], disease_ref: str, basis_event_ids: Iterable[str],
                 diagnostic_edge_types: list[str], isa_max_depth: int = 4) -> dict:
    """Which basis events are recorded results of an action with a configured diagnostic edge to the disease
    (direct) or only to an ISA ancestor? Pure projection; no interpretation."""
    direct_actions = {e.src.ref for e in reader.actions_targeting([disease_ref], diagnostic_edge_types)}
    anc_refs = [a.ref for a, _ in reader.ancestors(disease_ref, isa_max_depth)]
    anc_actions = {e.src.ref for e in reader.actions_targeting(anc_refs, diagnostic_edge_types)} if anc_refs else set()
    out = {"direct_qualifying_results": [], "ancestor_only_results": [], "non_diagnostic_basis": [], "observations_in_basis": [],
           "missing_basis": [], "kg_direct_diagnostic_actions": sorted(direct_actions)}
    for b in basis_event_ids:
        ev = events_by_id.get(b)
        if ev is None:
            out["missing_basis"].append(b)
        elif ev.type == EventType.result and ev.payload.get("documentation_status") == "result_recorded":
            a = ev.payload.get("action_ref")
            (out["direct_qualifying_results"] if a in direct_actions else
             out["ancestor_only_results"] if a in anc_actions else out["non_diagnostic_basis"]).append(b)
        elif ev.type == EventType.observation:
            out["observations_in_basis"].append(b)
        else:
            out["non_diagnostic_basis"].append(b)
    return out


class DecisionOps:
    def __init__(self, store: Store, reader: KGReader, pathway: PathwayService, disease_grounder, readiness_cfg: dict,
                 scenario_cfg: dict, kg_fingerprint: Optional[str], code_version: str, diagnostic_edge_types: list[str],
                 results_registry=None) -> None:
        self.store, self.reader, self.pathway, self.dg = store, reader, pathway, disease_grounder
        self.readiness_cfg, self.scenario_cfg = readiness_cfg, scenario_cfg
        self.kg_fingerprint, self.code_version = kg_fingerprint, code_version
        self.dx_types = list(diagnostic_edge_types)
        self.results = results_registry

    # ------------------------------------------------------------------ helpers
    def _load(self, patient_id: str, encounter_id: str):
        enc = self.store.get_encounter(patient_id, encounter_id)
        state = self.store.get_state(patient_id, encounter_id)
        events = self.store.list_events(patient_id, encounter_id)
        return enc, state, {e.event_id: e for e in events}

    def _disclaimer(self, mode: str) -> str:
        return (self.scenario_cfg.get("scenario_modes", {}).get(mode, {}) or {}).get(
            "output_disclaimer", "Research/simulation output. Not an authorization to administer treatment.")

    def _candidate_evidence(self, state, events_by_id) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {}
        superseded = set(state.superseded_event_ids)
        for ev in state.evidence:
            if ev.event_id in superseded:
                continue
            out.setdefault(ev.disease_ref, []).append({
                "event_id": ev.event_id, "verdict": ev.verdict.value, "basis_event_ids": ev.basis_event_ids,
                "rationale": ev.rationale, "source_tier": "model_inference",
                "basis_assessment": assess_basis(self.reader, events_by_id, ev.disease_ref, ev.basis_event_ids, self.dx_types)})
        return out

    @staticmethod
    def _qualified(ev_list: list[dict], verdict: str) -> list[str]:
        """Evidence events with the given verdict whose basis contains a direct-path qualifying result."""
        return [e["event_id"] for e in ev_list if e["verdict"] == verdict and e["basis_assessment"]["direct_qualifying_results"]]

    def _diagnostic_actions_for(self, disease_ref: str, state) -> list[dict]:
        rows: dict[str, dict] = {}
        for e in self.reader.actions_targeting([disease_ref], self.dx_types):
            r = rows.setdefault(e.src.ref, {"action_id": e.src.ref, "name": e.src.name, "via": "direct", "rel_types": set()})
            r["rel_types"].add(e.rel_type)
        for anc, depth in self.reader.ancestors(disease_ref, 4):
            for e in self.reader.actions_targeting([anc.ref], self.dx_types):
                if e.src.ref not in rows:
                    rows[e.src.ref] = {"action_id": e.src.ref, "name": e.src.name, "via": "isa_ancestor", "rel_types": set(),
                                       "through_ref": anc.ref, "through_name": anc.name, "depth": depth}
                rows[e.src.ref]["rel_types"].add(e.rel_type)
        out = []
        for r in sorted(rows.values(), key=lambda x: (x["via"] != "direct", x["name"])):
            led = state.actions.get(r["action_id"])
            lifecycle = led.lifecycle.value if led else None
            avail = {k: v.value for k, v in led.resource_availability.items()} if led else {}
            out.append({**r, "rel_types": sorted(r["rel_types"]), "lifecycle": lifecycle,
                        "result_documentation_status": led.result_documentation_status.value if led else None,
                        "resource_availability": avail or "unknown",
                        "tested": lifecycle in TESTED_LIFECYCLES,
                        "unavailable": lifecycle in UNAVAILABLE_LIFECYCLES or any(v in UNAVAILABLE_AVAILABILITY for v in avail.values()),
                        "disease_specific": r["via"] == "direct"})
        return out

    @staticmethod
    def _gaps(state) -> dict:
        unresolved = [{"text": o.text, "category": o.category.value, "grounding_status": o.grounding_status, "event_id": o.event_id}
                      for o in state.observations.values() if o.grounded_ref is None and o.grounding_status in ("unmatched", "ambiguous")
                      and o.superseded_by is None]
        unknown = [{"text": o.text, "observation_status": o.status.value, "event_id": o.event_id}
                   for o in state.observations.values() if o.status.value in ("unknown", "not_yet_assessed") and o.superseded_by is None]
        return {"open_gaps": [g for g in state.gaps if g.get("status") == "open"], "unresolved_free_text_observations": unresolved,
                "observations_without_assessment": unknown}

    # ------------------------------------------------------------------ coverage
    def coverage_report(self, patient_id: str, encounter_id: str) -> dict:
        enc, state, events_by_id = self._load(patient_id, encounter_id)
        evidence = self._candidate_evidence(state, events_by_id)
        cands = [c.disease_ref for c in state.differential]
        nodes = self.reader.get_nodes(cands) if cands else {}
        per = []
        for ref in cands:
            evs = evidence.get(ref, [])
            verdicts = {}
            for e in evs:
                verdicts[e["verdict"]] = verdicts.get(e["verdict"], 0) + 1
            dx_actions = self._diagnostic_actions_for(ref, state)
            direct = [a for a in dx_actions if a["via"] == "direct"]
            conflicting = bool(set(verdicts) & SUPPORTIVE) and bool(set(verdicts) & WEAKENING)
            per.append({
                "disease_ref": ref, "name": nodes[ref].name if ref in nodes else ref,
                "etiology_class": nodes[ref].props.get("etiology_class") if ref in nodes else None,
                "has_interpretation": bool(evs), "evidence": evs, "verdict_counts": verdicts, "conflicting_evidence": conflicting,
                "confirms_with_qualifying_basis": self._qualified(evs, "CONFIRMS"),
                "excludes_with_qualifying_basis": self._qualified(evs, "EXCLUDES"),
                "confirms_without_qualifying_basis": [e["event_id"] for e in evs if e["verdict"] == "CONFIRMS" and not e["basis_assessment"]["direct_qualifying_results"]],
                "excludes_without_qualifying_basis": [e["event_id"] for e in evs if e["verdict"] == "EXCLUDES" and not e["basis_assessment"]["direct_qualifying_results"]],
                "diagnostic_actions": dx_actions,
                "untested_direct_diagnostic_actions": [a["action_id"] for a in direct if not a["tested"] and not a["unavailable"]],
                "unavailable_direct_diagnostic_actions": [a["action_id"] for a in direct if a["unavailable"]],
                "kg_diagnostic_documentation": "direct" if direct else ("ancestor_only" if dx_actions else "none"),
                "note": None if direct else "no direct-path diagnostic action documented in the KG for this disease (no_kg_evidence_for; not evidence against)",
            })
        completed = {k for k, v in state.actions.items() if v.lifecycle.value in TESTED_LIFECYCLES | UNAVAILABLE_LIFECYCLES}
        discriminators = self.pathway.differentiating_actions(cands, completed) if cands else {"actions": [], "no_discriminating_action_remains": True}
        gaps = self._gaps(state)
        unc = self._uncertainty(per, gaps, discriminators)
        return {"encounter_id": encounter_id, "stage": state.stage.value, "last_seq": state.last_seq,
                "candidates": per, "candidates_without_interpretation": [c["disease_ref"] for c in per if not c["has_interpretation"]],
                "conflicting_candidates": [c["disease_ref"] for c in per if c["conflicting_evidence"]],
                "gaps": gaps, "remaining_discriminating_actions": [a for a in discriminators["actions"] if a["partition_size"] > 0 and not a["completed"]],
                "no_discriminating_action_remains": discriminators["no_discriminating_action_remains"],
                "uncertainty_state": unc, "mode": enc.mode.value,
                "notes": ["deterministic projection of recorded events, KG retrieval and approved configuration; no probabilities",
                          "a completed assessment does not confirm or exclude; interpretations are model_inference events",
                          "ancestor-level results may support or weaken a child etiology but never confirm/exclude it",
                          "a missing KG relationship is not evidence against a disease"]}

    @staticmethod
    def _uncertainty(per: list[dict], gaps: dict, discriminators: dict) -> list[str]:
        unc: list[str] = []
        if gaps["open_gaps"] or gaps["observations_without_assessment"] or gaps["unresolved_free_text_observations"]:
            unc.append(UncertaintyState.additional_information_required.value)
        if any(c["conflicting_evidence"] for c in per):
            unc.append(UncertaintyState.conflicting_evidence.value)
        not_excluded = [c for c in per if not c["excludes_with_qualifying_basis"]]
        confirmed = [c for c in per if c["confirms_with_qualifying_basis"]]
        if len(not_excluded) > 1 and not confirmed:
            unc.append(UncertaintyState.insufficient_evidence_to_narrow.value)
        if any(c["unavailable_direct_diagnostic_actions"] for c in per):
            unc.append(UncertaintyState.diagnostic_test_unavailable.value)
            if any(a["partition_size"] > 0 and not a["completed"] for a in discriminators.get("actions", [])):
                unc.append(UncertaintyState.alternative_assessment_recommended.value)
        return unc

    # ------------------------------------------------------------------ readiness (advisory)
    def readiness_check(self, patient_id: str, encounter_id: str) -> dict:
        cov = self.coverage_report(patient_id, encounter_id)
        cfg = self.readiness_cfg
        hc = cfg.get("high_concern_candidates", {})
        hc_configured = bool(hc.get("entries")) and hc.get("status", "").startswith("approved")
        results: list[dict] = []
        failed, not_configured, limitations, required = [], [], [], []
        per = cov["candidates"]
        for crit in cfg.get("criteria", []):
            cid = crit["id"]
            if not crit.get("enabled", False) or (cid == "high_concern_untested" and not hc_configured):
                results.append({"id": cid, "status": "not_configured",
                                "detail": "high_concern_candidates is empty/pending: an empty list is NOT 'none are high concern'" if cid == "high_concern_untested" else "disabled in configuration"})
                not_configured.append(cid)
                continue
            if cid == "every_candidate_has_evidence":
                missing = cov["candidates_without_interpretation"]
                ok = not missing and bool(per)
                results.append({"id": cid, "status": "pass" if ok else "fail", "detail": {"candidates_without_interpretation": missing, "candidate_count": len(per)}})
            elif cid == "single_confirmed_or_all_excluded":
                confirmed = [c["disease_ref"] for c in per if c["confirms_with_qualifying_basis"]]
                excluded = [c["disease_ref"] for c in per if c["excludes_with_qualifying_basis"]]
                remaining = [c["disease_ref"] for c in per if c["disease_ref"] not in confirmed and c["disease_ref"] not in excluded]
                single_confirmed = len(confirmed) == 1 and not remaining
                all_excluded = bool(per) and not confirmed and len(excluded) == len(per)
                # The configured structural criterion is satisfied by either state. All-excluded still leaves no
                # working diagnosis, so the overall sufficient_to_act calculation below remains false.
                ok = single_confirmed or all_excluded
                results.append({"id": cid, "status": "pass" if ok else "fail",
                                "detail": {"confirmed_with_qualifying_basis": confirmed, "excluded_with_qualifying_basis": excluded, "remaining": remaining,
                                           "single_confirmed": single_confirmed, "all_excluded": all_excluded,
                                           "confirms_without_qualifying_basis": {c["disease_ref"]: c["confirms_without_qualifying_basis"] for c in per if c["confirms_without_qualifying_basis"]},
                                           "excludes_without_qualifying_basis": {c["disease_ref"]: c["excludes_without_qualifying_basis"] for c in per if c["excludes_without_qualifying_basis"]}}})
                if not ok:
                    limitations.append("no single candidate is confirmed with a direct-path qualifying result; remaining candidates: " + ", ".join(remaining))
                elif all_excluded:
                    limitations.append("all recorded differential candidates are excluded with direct-path qualifying results; no working diagnosis remains")
            elif cid == "discriminators_exhausted":
                rem = cov["remaining_discriminating_actions"]
                ok = not rem
                results.append({"id": cid, "status": "pass" if ok else "fail", "detail": {"remaining": [{"action_id": a["action_id"], "name": a["name"], "covers": a["covers"]} for a in rem]}})
                required.extend({"action_id": a["action_id"], "name": a["name"], "reason": "discriminates between candidates", "covers": a["covers"]} for a in rem)
            elif cid == "no_unresolved_conflict":
                conf = cov["conflicting_candidates"]
                results.append({"id": cid, "status": "pass" if not conf else "fail", "detail": {"conflicting_candidates": conf}})
                if conf:
                    limitations.append("conflicting supporting and weakening evidence for: " + ", ".join(conf))
            else:
                results.append({"id": cid, "status": "not_configured", "detail": "unknown criterion id"})
                not_configured.append(cid)
            if results[-1]["status"] == "fail":
                failed.append(cid)
        for c in per:
            for a in c["untested_direct_diagnostic_actions"]:
                if not any(r["action_id"] == a for r in required):
                    required.append({"action_id": a, "name": next(x["name"] for x in c["diagnostic_actions"] if x["action_id"] == a),
                                     "reason": f"untested direct diagnostic action for {c['disease_ref']}"})
        if cov["candidates_without_interpretation"]:
            limitations.append("candidates without any recorded interpretation: " + ", ".join(cov["candidates_without_interpretation"]))
        if not_configured:
            limitations.append("criteria not configured (reported, not silently passed): " + ", ".join(not_configured))
        if not per:
            limitations.append("no differential has been recorded")
        cannot_exclude = [c["disease_ref"] for c in per if not c["excludes_with_qualifying_basis"]]
        has_working_diagnosis = any(c["confirms_with_qualifying_basis"] for c in per)
        sufficient = bool(per) and has_working_diagnosis and not failed and not not_configured
        return {"mode": cfg.get("mode", "advisory"), "sufficient_to_act": sufficient,
                "has_working_diagnosis": has_working_diagnosis,
                "advisory_note": "readiness is advisory: it reports limitations and remaining actions; it does not block provisional treatment "
                                 "planning and never emits probabilities or confidence scores",
                "criteria": results, "failed_criteria": failed, "criteria_not_configured": not_configured,
                "limitations": limitations, "cannot_exclude": cannot_exclude, "required_actions": required,
                "uncertainty_state": cov["uncertainty_state"], "coverage_last_seq": cov["last_seq"]}

    # ------------------------------------------------------------------ treatment proposal
    def _patient_allergy_agents(self, patient_id: str) -> list[str]:
        p = self.store.get_patient(patient_id)
        f = (p.fields or {}).get("allergies") or {}
        if f.get("status") != "reported" or not isinstance(f.get("value"), list):
            return []
        agents = []
        for item in f["value"]:
            agent = item.get("agent") if isinstance(item, dict) else item
            if agent:
                agents.append(str(agent))
        return agents

    def recommend(self, patient_id: str, encounter_id: str, disease_ref: str, action_refs: Optional[list[str]],
                  rationale_from_model: Optional[str], force_new: bool = False, channel: str = "clinical_llm") -> dict:
        enc, state, _ = self._load(patient_id, encounter_id)
        g = self.dg.ground(disease_ref)
        if g["status"] != "matched":
            raise DecisionError(f"disease '{disease_ref}' not grounded ({g['status']}); candidates: {[c['ref'] for c in g.get('candidates', [])]}")
        dref = g["node"]["ref"]
        tx = self.pathway.treatments_for_disease(dref, include_inherited=True,
                                                 ledger={k: {"lifecycle": v.lifecycle.value, "result_documentation_status": v.result_documentation_status.value}
                                                         for k, v in state.actions.items()})
        by_id = {a["action_id"]: a for a in tx["actions"]}
        requested = list(action_refs or [])
        not_linked = [r for r in requested if r not in by_id]
        if not_linked:
            raise DecisionError(f"actions not KG-linked to {dref} via any treatment pathway: {not_linked}")
        chosen = [by_id[r] for r in requested] if requested else list(by_id.values())
        key = _key("rx_recommend", dref, sorted(a["action_id"] for a in chosen), enc.mode.value)
        existing = state.recommendation_keys.get(key)
        if existing and not force_new:
            return {"idempotent": True, "event_id": existing, "idempotency_key": key, "disease_ref": dref,
                    "note": "an identical recommendation (same disease, same action set, same mode) already exists; no new event was created. "
                            "Pass force_new=true to record a new one deliberately."}
        allergy_agents = self._patient_allergy_agents(patient_id)
        readiness = self.readiness_check(patient_id, encounter_id)
        recs = []
        for a in chosen:
            direct = any(e["via"] == "direct" for e in a["retrieval_explanation"])
            res = a["resources"]
            options = {grp: [{"ref": r["ref"], "name": r["name"], "resource_type": r["resource_type"], "in_medkit": r["in_medkit"],
                              "provenance_note": r["provenance_note"], "edge": r["edge"], "literature_note": r["literature_note"],
                              "literature_occurrences": r["literature_occurrences"]} for r in rs] for grp, rs in res["options"].items()}
            cond = [{"ref": r["ref"], "name": r["name"], "condition_context": r["edge"].get("condition_context")} for r in res["conditional"]]
            matches = []
            for grp, rs in options.items():
                for r in rs:
                    nm = normalize_name(r["name"])
                    for ag in allergy_agents:
                        if normalize_name(ag) and normalize_name(ag) in nm:
                            matches.append({"resource_ref": r["ref"], "resource_name": r["name"], "allergy_agent": ag,
                                            "kind": "lexical_string_match", "note": "possible string match requiring human review; NOT a server-inferred contraindication"})
            recs.append({"action_id": a["action_id"], "name": a["name"], "disease_specific": direct,
                         "association": "direct" if direct else "non_specific",
                         "retrieval_explanation": a["retrieval_explanation"], "shared_with_targets": a["shared_with_targets"],
                         "workflow_stages": a["workflow_stages"], "lifecycle_status": a["lifecycle_status"],
                         "resource_options": options, "required_resources": [{"ref": r["ref"], "name": r["name"]} for r in res["required"]],
                         "one_of_resources": {g_: [{"ref": r["ref"], "name": r["name"]} for r in rs] for g_, rs in res["one_of"].items()},
                         "conditional_resources": cond, "allergy_string_matches": matches,
                         "kg_provenance": a["source_provenance"],
                         "note": None if direct else "shared/inherited therapy consideration; option lists are not etiology-specific unless condition_context says so"})
        direct_count = sum(1 for r in recs if r["disease_specific"])
        unc = list(dict.fromkeys(readiness["uncertainty_state"] + ([UncertaintyState.no_documented_supported_treatment.value] if direct_count == 0 else [])))
        content = {
            "disease_ref": dref, "disease_name": tx.get("disease_name"), "requested_action_refs": requested,
            "recommended_action_refs": [r["action_id"] for r in recs], "recommendations": recs,
            "direct_treatment_action_count": direct_count, "non_specific_treatment_action_count": len(recs) - direct_count,
            "contraindications": tx["contraindications"], "label_level_drug_edges": tx["label_level_drug_edges"],
            "readiness": {k: readiness[k] for k in ("sufficient_to_act", "failed_criteria", "criteria_not_configured", "limitations", "cannot_exclude")},
            "uncertainty_state": unc, "rationale_from_model": rationale_from_model,
            "disclaimer": self._disclaimer(enc.mode.value),
            "semantics": ["treatment proposal for research/simulation; not an authorization, prescription, administration record or outcome",
                          "missing disease-specific treatment edges mean 'not documented in the KG', not 'no treatment exists'",
                          "no dosing, duration, route or instruction is generated by the server; only KG-stored values are relayed"],
            "idempotency_key": key, "kg_fingerprint": self.kg_fingerprint,
        }
        ev = self.store.append_event(patient_id, encounter_id, EventInput(
            source=EventSource.model, type=EventType.recommendation,
            payload={"kind": "rx_recommend", "content": content, "source_tier": ProvenanceTier.model_inference.value,
                     "idempotency_key": key, "submitted_via": channel}, kg_fingerprint=self.kg_fingerprint), self.code_version)
        return {"idempotent": False, "event_id": ev.event_id, **content}

    # ------------------------------------------------------------------ trusted administration boundary
    def record_administration(self, patient_id: str, encounter_id: str, action_ref: str, resource_refs: Optional[list[str]],
                              administered_at: str, reported_by: str, details: Optional[str], recommendation_event_id: Optional[str],
                              *, trusted_source: EventSource, channel: str, allow_duplicate: bool = False) -> dict:
        """Only callable from a server-registered trusted entry point. `trusted_source`/`channel` are set by the server."""
        if trusted_source not in (EventSource.harness, EventSource.operator):
            raise DecisionError("administration can only be recorded by a trusted harness/operator entry point")
        enc, state, events_by_id = self._load(patient_id, encounter_id)
        nodes = self.reader.get_nodes([action_ref] + list(resource_refs or []))
        if action_ref not in nodes or "Action" not in nodes[action_ref].labels:
            raise DecisionError(f"'{action_ref}' is not a KG action")
        family, _ = self.results.family_for(action_ref) if self.results is not None else (None, {})
        if family != "therapy":
            raise DecisionError(f"'{action_ref}' is not configured as a therapy action; administration records accept therapies only")
        bad = [r for r in (resource_refs or []) if r not in nodes or "MedKit" not in nodes[r].labels]
        if bad:
            raise DecisionError(f"not KG resources: {bad}")
        if recommendation_event_id:
            recommendation = events_by_id.get(recommendation_event_id)
            if recommendation is None:
                raise DecisionError("recommendation_event_id does not exist in this encounter")
            if recommendation.type != EventType.recommendation:
                raise DecisionError("recommendation_event_id is not a recommendation event")
            recommended = recommendation.payload.get("content", {}).get("recommended_action_refs", [])
            if action_ref not in recommended:
                raise DecisionError("the cited recommendation does not contain this action_ref")
        key = _key("administration", action_ref, sorted(resource_refs or []), administered_at, reported_by)
        existing = state.administration_keys.get(key)
        if existing and not allow_duplicate:
            return {"idempotent": True, "event_id": existing, "idempotency_key": key,
                    "note": "an identical administration report (same action, resources, time, reporter) already exists; no new event created. "
                            "Pass allow_duplicate=true only for a genuinely repeated administration with identical fields."}
        payload = {"action_ref": action_ref, "resource_refs": list(resource_refs or []), "administered_at": administered_at,
                   "reported_by": reported_by, "details": details, "recommendation_event_id": recommendation_event_id,
                   "idempotency_key": key, "authorization": f"trusted_entry_point:{channel}", "submitted_via": channel}
        ev = self.store.append_event(patient_id, encounter_id, EventInput(source=trusted_source, type=EventType.administration_recorded,
                                                                          payload=payload, kg_fingerprint=self.kg_fingerprint), self.code_version)
        return {"idempotent": False, "event_id": ev.event_id, "idempotency_key": key, "action_ref": action_ref,
                "source": trusted_source.value, "authorization": payload["authorization"], "outcome": "not_recorded",
                "note": "administration recorded as reported by the trusted entry point; no clinical outcome is implied"}

    def reject_administration(self, patient_id: str, encounter_id: str, reason: str, submitted: dict, channel: str) -> dict:
        ev = self.store.append_event(patient_id, encounter_id, EventInput(source=EventSource.system, type=EventType.administration_rejected,
                                                                          payload={"reason": reason, "submitted": submitted, "channel": channel}), self.code_version)
        return {"event_id": ev.event_id, "rejected": True, "reason": reason}
