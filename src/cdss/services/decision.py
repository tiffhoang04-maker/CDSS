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
from ..store.interface import InvalidEvent, Store
from ..store.models import (ActionLifecycle, DISCLOSURE_CATEGORIES, Event, EventInput, EventSource, EventType,
                            ProvenanceTier, RecommendationStatus, ResourceAvailability, UncertaintyState, WORKFLOW_STAGES)
from .pathway import PathwayService

SUPPORTIVE = {"SUPPORTS", "CONFIRMS"}
WEAKENING = {"WEAKENS", "EXCLUDES"}
TESTED_LIFECYCLES = {ActionLifecycle.completed.value, ActionLifecycle.inconclusive.value}
UNAVAILABLE_LIFECYCLES = {ActionLifecycle.unavailable.value, ActionLifecycle.declined.value}
UNAVAILABLE_AVAILABILITY = {ResourceAvailability.documented_unavailable.value, ResourceAvailability.configured_unavailable.value}
# Result families that are workup, never monitoring: a plan's monitoring_action_refs may not contain them.
WORKUP_FAMILIES = {"microbiological_culture", "molecular_detection", "microscopy_and_stains", "serology_and_autoimmune", "procedure", "therapy"}
# Advisory phrases suggesting a treatment/outcome disclosure filed under a non-disclosure category. Never a verdict.
DISCLOSURE_PHRASES = ("treated with", "started on", "was given", "were given", "administered", "regimen", "switched to",
                      "therapy was", "responded to", "improved on", "resolved after", "final visual acuity", "outcome")


class DecisionError(ValueError):
    pass


def _key(*parts: Any) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:32]


STRUCTURAL_NOTE = ("a 'qualifying' basis means structural eligibility only: a recorded result from an action with a confirmatory edge "
                   "(DIAGNOSES_AdD) to the disease. The server does not interpret whether the result supports the verdict; that "
                   "interpretation is the model's and is recorded as model_inference")


def assess_basis(reader: KGReader, events_by_id: dict[str, Event], disease_ref: str, basis_event_ids: Iterable[str],
                 confirmatory_edge_types: list[str], assessment_edge_types: Optional[list[str]] = None, isa_max_depth: int = 4) -> dict:
    """Which basis events are recorded results of an action with a CONFIRMATORY edge to the disease (structurally eligible
    for CONFIRMS/EXCLUDES), an ASSESSMENT edge (support/weaken only), or only an edge to an ISA ancestor?
    Pure projection; no interpretation of result content."""
    assessment_edge_types = assessment_edge_types or []
    all_types = list(confirmatory_edge_types) + [t for t in assessment_edge_types if t not in confirmatory_edge_types]
    direct_actions = {e.src.ref for e in reader.actions_targeting([disease_ref], confirmatory_edge_types)}
    assessment_actions = {e.src.ref for e in reader.actions_targeting([disease_ref], assessment_edge_types)} - direct_actions if assessment_edge_types else set()
    anc_refs = [a.ref for a, _ in reader.ancestors(disease_ref, isa_max_depth)]
    anc_actions = {e.src.ref for e in reader.actions_targeting(anc_refs, all_types)} if anc_refs else set()
    out = {"direct_qualifying_results": [], "direct_assessment_results": [], "ancestor_only_results": [], "non_diagnostic_basis": [],
           "observations_in_basis": [], "missing_basis": [], "kg_direct_diagnostic_actions": sorted(direct_actions),
           "kg_direct_assessment_actions": sorted(assessment_actions), "structural_note": STRUCTURAL_NOTE}
    for b in basis_event_ids:
        ev = events_by_id.get(b)
        if ev is None:
            out["missing_basis"].append(b)
        elif ev.type == EventType.result and ev.payload.get("documentation_status") == "result_recorded":
            a = ev.payload.get("action_ref")
            (out["direct_qualifying_results"] if a in direct_actions else
             out["direct_assessment_results"] if a in assessment_actions else
             out["ancestor_only_results"] if a in anc_actions else out["non_diagnostic_basis"]).append(b)
        elif ev.type == EventType.observation:
            out["observations_in_basis"].append(b)
        else:
            out["non_diagnostic_basis"].append(b)
    return out


class DecisionOps:
    def __init__(self, store: Store, reader: KGReader, pathway: PathwayService, disease_grounder, readiness_cfg: dict,
                 scenario_cfg: dict, kg_fingerprint: Optional[str], code_version: str, confirmatory_edge_types: list[str],
                 assessment_edge_types: Optional[list[str]] = None, results_registry=None) -> None:
        self.store, self.reader, self.pathway, self.dg = store, reader, pathway, disease_grounder
        self.readiness_cfg, self.scenario_cfg = readiness_cfg, scenario_cfg
        self.kg_fingerprint, self.code_version = kg_fingerprint, code_version
        self.confirmatory_edge_types = list(confirmatory_edge_types)
        self.assessment_edge_types = list(assessment_edge_types or [])
        self.dx_types = self.confirmatory_edge_types + [t for t in self.assessment_edge_types if t not in self.confirmatory_edge_types]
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
                "basis_assessment": assess_basis(self.reader, events_by_id, ev.disease_ref, ev.basis_event_ids,
                                                 self.confirmatory_edge_types, self.assessment_edge_types)})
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
            if e.rel_type in self.confirmatory_edge_types:
                r["edge_role"] = "confirmatory"
            else:
                r.setdefault("edge_role", "assessment")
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
            r.setdefault("edge_role", "assessment")
            last_code = next((h.get("reason_code") for h in reversed(led.history) if h.get("lifecycle") == lifecycle), None) if led else None
            out.append({**r, "rel_types": sorted(r["rel_types"]), "lifecycle": lifecycle,
                        "not_performed_in_source": lifecycle == ActionLifecycle.unavailable.value and last_code == "not_performed_in_source",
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
            direct_all = [a for a in dx_actions if a["via"] == "direct"]
            direct = [a for a in direct_all if a["edge_role"] == "confirmatory"]      # only confirmatory edges can qualify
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
                "not_performed_in_source_actions": [a["action_id"] for a in dx_actions if a["not_performed_in_source"]],
                "kg_diagnostic_documentation": ("direct" if direct else "assessment_only" if direct_all
                                                else "ancestor_only" if dx_actions else "none"),
                "note": None if direct else ("no confirmatory-edge (DIAGNOSES_AdD) action documented in the KG for this disease: structural "
                                             "confirmation/exclusion is not available; assessment-edge results can support or weaken only "
                                             "(no_kg_evidence_for; not evidence against)"),
            })
        completed = {k for k, v in state.actions.items() if v.lifecycle.value in TESTED_LIFECYCLES | UNAVAILABLE_LIFECYCLES}
        discriminators = self.pathway.differentiating_actions(cands, completed) if cands else {"actions": [], "no_discriminating_action_remains": True}
        gaps = self._gaps(state)
        unc = self._uncertainty(per, gaps, discriminators)
        exhausted = bool(state.finalized and (state.finalization or {}).get("information_exhausted"))
        if exhausted and UncertaintyState.additional_information_required.value in unc:
            # The gaps still exist, but the case has declared that no further information is obtainable.
            unc = [UncertaintyState.no_further_case_information_available.value if u == UncertaintyState.additional_information_required.value else u
                   for u in unc]
        return {"encounter_id": encounter_id, "stage": state.stage.value, "last_seq": state.last_seq,
                "case_information_exhausted": exhausted,
                "ask_about": [{"text": g["text"], "observation_status": g["observation_status"], "event_id": g["event_id"]}
                              for g in gaps["observations_without_assessment"]],
                "candidates": per, "candidates_without_interpretation": [c["disease_ref"] for c in per if not c["has_interpretation"]],
                "conflicting_candidates": [c["disease_ref"] for c in per if c["conflicting_evidence"]],
                "gaps": gaps, "remaining_discriminating_actions": [a for a in discriminators["actions"] if a["partition_size"] > 0 and not a["completed"]],
                "no_discriminating_action_remains": discriminators["no_discriminating_action_remains"],
                "uncertainty_state": unc, "mode": enc.mode.value,
                "notes": ["deterministic projection of recorded events, KG retrieval and approved configuration; no probabilities",
                          "a completed assessment does not confirm or exclude; interpretations are model_inference events",
                          STRUCTURAL_NOTE,
                          "ancestor-level results may support or weaken a child etiology but never confirm/exclude it",
                          "a missing KG relationship is not evidence against a disease"]}

    @staticmethod
    def _uncertainty(per: list[dict], gaps: dict, discriminators: dict) -> list[str]:
        unc: list[str] = []
        if gaps["open_gaps"] or gaps["observations_without_assessment"]:
            unc.append(UncertaintyState.additional_information_required.value)      # something is genuinely unknown: ask once
        if gaps["unresolved_free_text_observations"]:
            unc.append(UncertaintyState.unresolved_observations.value)              # data quality: re-record as a canonical term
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
        no_conf = [c["disease_ref"] for c in per if c["kg_diagnostic_documentation"] in ("assessment_only", "ancestor_only", "none")]
        if no_conf:
            limitations.append("no confirmatory-edge action documented in the KG for: " + ", ".join(no_conf) +
                               "; these candidates cannot reach structural confirmation or exclusion under the current framework (a KG "
                               "documentation limit, not evidence against them)")
        if not_configured:
            limitations.append("criteria not configured (reported, not silently passed): " + ", ".join(not_configured))
        npis = sorted({a for c in per for a in c.get("not_performed_in_source_actions", [])})
        if npis:
            limitations.append("requested but not performed in the source case: " + ", ".join(npis) +
                               "; an absent result, not a negative: it neither supports nor excludes any candidate")
        if not per:
            limitations.append("no differential has been recorded")
        cannot_exclude = [c["disease_ref"] for c in per if not c["excludes_with_qualifying_basis"]]
        has_working_diagnosis = any(c["confirms_with_qualifying_basis"] for c in per)
        sufficient = bool(per) and has_working_diagnosis and not failed and not not_configured
        _, state, _ = self._load(patient_id, encounter_id)
        return {"mode": cfg.get("mode", "advisory"), "sufficient_to_act": sufficient,
                "has_working_diagnosis": has_working_diagnosis,
                "advisory_note": "readiness is advisory: it reports limitations and remaining actions; it does not block provisional treatment "
                                 "planning and never emits probabilities or confidence scores. " + STRUCTURAL_NOTE,
                "criteria": results, "failed_criteria": failed, "criteria_not_configured": not_configured,
                "limitations": limitations, "cannot_exclude": cannot_exclude, "required_actions": required,
                "uncertainty_state": cov["uncertainty_state"], "coverage_last_seq": cov["last_seq"],
                "case_completion": self._case_completion(state),
                "separation_note": "decision readiness (criteria pass/fail/not_configured) is distinct from case completion (available information "
                                   "processed) and from encounter closure (no further events). An unconfigured criterion is a limitation, not "
                                   "evidence that more case information exists or is obtainable."}

    # ------------------------------------------------------------------ prospective checkpoint
    @staticmethod
    def _case_completion(state) -> dict:
        fin = state.finalization or {}
        return {"plan_committed": state.active_plan_event_id is not None, "active_plan_event_id": state.active_plan_event_id,
                "finalized": state.finalized, "information_exhausted": bool(fin.get("information_exhausted")) if state.finalized else None,
                "remaining_gaps": fin.get("remaining_gaps", []), "closed": state.closed}

    def _therapy_lexicon(self) -> dict[str, str]:
        """Names of configured therapy actions and their KG resources, lowercased -> ref. Used only for an ADVISORY match."""
        if self.results is None:
            return {}
        refs = list((self.results.families.get("therapy") or {}).get("actions", []))
        if not refs:
            return {}
        lex: dict[str, str] = {}
        for ref, node in self.reader.get_nodes(refs).items():
            if node.name:
                lex[normalize_name(node.name)] = ref
        try:
            for ref, groups in self.pathway.resources.for_actions(refs).items():
                for r in groups.all_resources():
                    if r.name and len(normalize_name(r.name)) >= 5:
                        lex[normalize_name(r.name)] = r.ref
        except Exception:  # noqa: BLE001  advisory only; never fail a tool on lexicon construction
            pass
        return lex

    def contamination_report(self, patient_id: str, encounter_id: str) -> dict:
        """Definitive: treatment_report/outcome_report observations before the first plan_commit (derived state).
        Advisory: pre-plan observations in other categories whose text resembles a treatment or outcome disclosure."""
        _, state, events_by_id = self._load(patient_id, encounter_id)
        cutoff = state.first_plan_seq
        lex = self._therapy_lexicon()
        suspected = []
        for o in state.observations.values():
            if o.category in DISCLOSURE_CATEGORIES or o.superseded_by is not None:
                continue
            ev = events_by_id.get(o.event_id)
            if ev is None or (cutoff is not None and ev.seq >= cutoff):
                continue
            low = normalize_name(o.text)
            hits = [name for name in lex if name and name in low] + [ph for ph in DISCLOSURE_PHRASES if ph in o.text.lower()]
            if hits:
                suspected.append({"event_id": o.event_id, "seq": ev.seq, "category": o.category.value, "text": o.text, "matched": hits[:5],
                                  "note": "ADVISORY lexical match only; review whether this was a disclosure of the reported course filed under "
                                          "a non-disclosure category. Not a verdict."})
        return {**state.contamination.model_dump(), "first_plan_seq": cutoff,
                "treatment_disclosures": state.treatment_disclosures,
                "suspected_undeclared_disclosures_before_plan": suspected,
                "detection_note": "definitive detection relies on treatment_report/outcome_report categories and event ordering; the ordering "
                                  "proof is plan_commit.basis_last_seq versus the turn in which the course was disclosed"}

    def plan_commit(self, patient_id: str, encounter_id: str, recommendation_status: str, recommendation_event_ids: Optional[list[str]] = None,
                    recommendation_reason: Optional[str] = None, monitoring_action_refs: Optional[list[str]] = None,
                    monitoring_gap: Optional[str] = None, rationale_from_model: Optional[str] = None) -> dict:
        enc, state, events_by_id = self._load(patient_id, encounter_id)
        try:
            status = RecommendationStatus(recommendation_status)
        except ValueError:
            raise DecisionError(f"recommendation_status '{recommendation_status}' is not valid; use one of "
                                f"{[r.value for r in RecommendationStatus]}") from None
        rec_ids = list(recommendation_event_ids or [])
        mon_refs = list(monitoring_action_refs or [])
        warnings: list[str] = []
        for rid in rec_ids:
            ev = events_by_id.get(rid)
            if ev is None or ev.type != EventType.recommendation:
                raise DecisionError(f"recommendation_event_id {rid} is not an rx_recommend event in this encounter")
        if status == RecommendationStatus.recommended and not rec_ids:
            # tolerate omission when exactly the current recommendations are meant
            rec_ids = [r["event_id"] for r in state.recommendations]
            if not rec_ids:
                raise DecisionError("recommendation_status 'recommended' but no rx_recommend event exists; call rx_recommend first or commit "
                                    "deferred/escalated/no_kg_supported_plan with a reason")
        if mon_refs:
            nodes = self.reader.get_nodes(mon_refs)
            bad = [r for r in mon_refs if r not in nodes or "Action" not in nodes[r].labels]
            if bad:
                raise DecisionError(f"monitoring_action_refs are not KG actions: {bad}")
            if self.results is not None:
                workup = [r for r in mon_refs if self.results.family_for(r)[0] in WORKUP_FAMILIES]
                if workup:
                    raise DecisionError(f"monitoring_action_refs must be monitoring or examination actions, not workup: {workup} belong to "
                                        "diagnostic result families (culture, molecular, stains, serology, procedures). Propose those with "
                                        "action_propose; keep monitoring_action_refs for examination, acuity, pressure, sensation or monitoring actions")
            not_flagged = [r for r in mon_refs if not (nodes[r].props.get("is_monitoring") or nodes[r].props.get("general_monitor"))]
            if not_flagged:
                warnings.append(f"monitoring actions without a KG monitoring flag (accepted; state the monitoring intent in the rationale): {not_flagged}")
        if not mon_refs and not (monitoring_gap and monitoring_gap.strip()):
            raise DecisionError("a plan needs monitoring_action_refs (KG actions) or an explicit monitoring_gap statement")
        readiness = self.readiness_check(patient_id, encounter_id)
        contamination = self.contamination_report(patient_id, encounter_id)
        safety_intake, safety_warnings = self._safety_intake(patient_id)
        warnings.extend(safety_warnings)
        snap_keys = ("sufficient_to_act", "has_working_diagnosis", "failed_criteria", "criteria_not_configured", "limitations", "cannot_exclude")
        unc = list(dict.fromkeys(list(readiness["uncertainty_state"]) + [u.value for u in state.uncertainty_states]))
        if status == RecommendationStatus.no_kg_supported_plan and UncertaintyState.no_documented_supported_treatment.value not in unc:
            unc.append(UncertaintyState.no_documented_supported_treatment.value)
        if status == RecommendationStatus.escalated and UncertaintyState.expert_review_required.value not in unc:
            unc.append(UncertaintyState.expert_review_required.value)
        payload = {"basis_last_seq": state.last_seq, "kg_fingerprint": self.kg_fingerprint,
                   "differential": [c.model_dump() for c in state.differential],
                   "recommendation_status": status.value, "recommendation_event_ids": rec_ids, "recommendation_reason": recommendation_reason,
                   "monitoring_action_refs": mon_refs, "monitoring_gap": monitoring_gap, "uncertainty_states": unc,
                   "readiness_snapshot": {k: readiness[k] for k in snap_keys}, "safety_intake": safety_intake,
                   "contamination": {k: contamination[k] for k in ("contaminated_by_disclosed_treatment", "first_contaminating_event_id",
                                                                   "first_contaminating_seq", "first_contaminating_category",
                                                                   "preceded_by_treatment_disclosure")},
                   "supersedes_plan_event_id": state.active_plan_event_id, "addresses_event_ids": list(state.new_information_after_plan),
                   "rationale_from_model": rationale_from_model, "source_tier": ProvenanceTier.model_inference.value}
        if not state.differential:
            warnings.append("no differential is recorded; the plan snapshot has an empty differential")
        if not readiness["sufficient_to_act"]:
            warnings.append("provisional plan: readiness criteria not met or not configured (allowed; limitations are recorded in the snapshot)")
        if contamination["contaminated_by_disclosed_treatment"]:
            warnings.append("contaminated_by_disclosed_treatment: a treatment/outcome report was recorded before the first committed plan; "
                            "this plan cannot be evaluated as an independent prospective proposal")
        if contamination["suspected_undeclared_disclosures_before_plan"]:
            warnings.append(f"{len(contamination['suspected_undeclared_disclosures_before_plan'])} pre-plan observation(s) lexically resemble a "
                            "treatment/outcome disclosure (advisory; see contamination.suspected_undeclared_disclosures_before_plan)")
        if state.active_plan_event_id:
            warnings.append(f"supersedes plan {state.active_plan_event_id}; the first committed plan remains the prospective answer of record")
        ev = self.store.append_event(patient_id, encounter_id, EventInput(source=EventSource.model, type=EventType.plan_committed,
                                                                          payload=payload, kg_fingerprint=self.kg_fingerprint), self.code_version)
        new_state = self.store.get_state(patient_id, encounter_id)
        return {"event_id": ev.event_id, "seq": ev.seq, "is_first_plan": new_state.first_plan_seq == ev.seq,
                "decision_point": len(new_state.plan_commits), **payload,
                "contamination": contamination, "warnings": warnings,
                "semantics": ["immutable prospective snapshot recorded as model_inference; later disclosures never alter it",
                              "a deferred/escalated/no_kg_supported_plan commitment is a valid plan when its reason is explicit",
                              "the reported course may now be disclosed and recorded as treatment_report/outcome_report observations"]}

    def _coverage_order(self, refs: list[str]) -> list[str]:
        """Candidate refs sorted by KG phenotype-edge count, densest first. Descriptive: shows whether a rank order merely mirrors curation density."""
        counts = {r: len(self.reader.phenotypes_of(r)) for r in refs}
        return sorted(refs, key=lambda r: (-counts[r], r))

    def _decision_points(self, state) -> tuple[list[dict], list[dict]]:
        """Per plan: the findings it answered, and the reported course disclosed between it and the next plan.
        Reports before the first plan are listed separately (they are the contamination source)."""
        commits = state.plan_commits
        reports = state.treatment_disclosures
        pre_plan = [{k: r[k] for k in ("event_id", "seq", "category", "text")} for r in reports if r["before_first_plan"]]
        out = []
        for i, c in enumerate(commits):
            upper = commits[i + 1]["seq"] if i + 1 < len(commits) else None
            course = [{k: r[k] for k in ("event_id", "seq", "category", "text")} for r in reports
                      if r["seq"] > c["seq"] and (upper is None or r["seq"] < upper)]
            after = commits[i + 1]["addresses_event_ids"] if i + 1 < len(commits) else list(state.new_information_after_plan)
            refs = c.get("differential_refs", [])
            out.append({"decision_point": c["decision_point"], "plan_event_id": c["event_id"], "seq": c["seq"],
                        "differential_refs": refs,
                        "rank_order_matches_kg_coverage_order": bool(refs) and refs == self._coverage_order(refs),
                        "recommendation_status": c["recommendation_status"], "recommendation_event_ids": c["recommendation_event_ids"],
                        "monitoring_action_refs": c["monitoring_action_refs"], "monitoring_gap": c["monitoring_gap"],
                        "addresses_event_ids": c["addresses_event_ids"], "reported_course": course, "new_findings_after": after,
                        "answered_by_next_plan": upper is not None,
                        "contaminated_by_disclosed_treatment": c["contaminated_by_disclosed_treatment"],
                        "preceded_by_treatment_disclosure": c["preceded_by_treatment_disclosure"]})
        return out, pre_plan

    def _workflow_stages(self, patient_id: str, encounter_id: str, state) -> list[dict]:
        """Six-row projection of requests, answers and commitments by workflow stage. Descriptive only."""
        fields = self.store.get_patient(patient_id).fields or {}
        rows = {s: {"stage": s, "requested": [], "answered": [], "not_performed_in_source": [], "committed_event_ids": []}
                for s in WORKFLOW_STAGES}
        first_monitoring_seq = None
        for req in state.requests:
            for i in req["items"]:
                row = rows.get(i["stage"])
                if row is None:
                    continue
                row["requested"].append(i["ref"])
                answered = i["ref"] in req["answered"] or (
                    i["kind"] == "intake_field" and (fields.get(i["text"]) or {}).get("status", "not_yet_asked") != "not_yet_asked")
                if i["kind"] == "action":
                    led = state.actions.get(i["ref"])
                    code = next((h.get("reason_code") for h in reversed(led.history) if h.get("lifecycle") == "unavailable"), None) if led else None
                    if led and led.lifecycle == ActionLifecycle.unavailable and code == "not_performed_in_source":
                        row["not_performed_in_source"].append(i["ref"])
                        answered = False      # requested, but nothing was disclosed
                if answered:
                    row["answered"].append(i["ref"])
                if i["stage"] == "monitoring" and first_monitoring_seq is None:
                    first_monitoring_seq = req["seq"]
        events = self.store.list_events(patient_id, encounter_id)
        rows["differential"]["committed_event_ids"] = [e.event_id for e in events if e.type == EventType.differential_revised]
        rows["treatment_planning"]["committed_event_ids"] = [c["event_id"] for c in state.plan_commits]
        if first_monitoring_seq is not None:
            rows["monitoring"]["committed_event_ids"] = [c["event_id"] for c in state.plan_commits if c["seq"] > first_monitoring_seq]
        return [rows[s] for s in WORKFLOW_STAGES]

    def case_finalize(self, patient_id: str, encounter_id: str, information_exhausted: bool, remaining_gaps: Optional[list[str]] = None,
                      summary_from_model: Optional[str] = None, acknowledge_end_state: bool = False,
                      acknowledgement_reason: Optional[str] = None) -> dict:
        _, state, _ = self._load(patient_id, encounter_id)
        acked = list(state.new_information_after_plan) if acknowledge_end_state else []
        if acknowledge_end_state and not (acknowledgement_reason and acknowledgement_reason.strip()):
            raise InvalidEvent("acknowledge_end_state=true requires an acknowledgement_reason stating why the new information is end-state "
                               "and does not change the committed plan")
        readiness = self.readiness_check(patient_id, encounter_id)
        contamination = self.contamination_report(patient_id, encounter_id)
        snap_keys = ("sufficient_to_act", "has_working_diagnosis", "failed_criteria", "criteria_not_configured", "limitations", "cannot_exclude")
        payload = {"information_exhausted": bool(information_exhausted), "remaining_gaps": list(remaining_gaps or []),
                   "plan_event_id": state.active_plan_event_id, "readiness_snapshot": {k: readiness[k] for k in snap_keys},
                   "contamination": {k: contamination[k] for k in ("contaminated_by_disclosed_treatment", "first_contaminating_event_id",
                                                                   "first_contaminating_seq", "first_contaminating_category",
                                                                   "preceded_by_treatment_disclosure")},
                   "summary_from_model": summary_from_model,
                   "acknowledged_end_state_event_ids": acked, "acknowledgement_reason": acknowledgement_reason if acked else None}
        ev = self.store.append_event(patient_id, encounter_id, EventInput(source=EventSource.model, type=EventType.case_finalized,
                                                                          payload=payload, kg_fingerprint=self.kg_fingerprint), self.code_version)
        new_state = self.store.get_state(patient_id, encounter_id)
        first = next((c for c in new_state.plan_commits if c["is_first_plan"]), None)
        post = [d for d in new_state.treatment_disclosures if not d["before_first_plan"]]
        decision_points, pre_plan = self._decision_points(new_state)
        return {"event_id": ev.event_id, "seq": ev.seq, "decision_points": decision_points, "pre_plan_disclosures": pre_plan,
                "workflow_stages": self._workflow_stages(patient_id, encounter_id, new_state),
                "workflow_stages_note": "one row per assessed workflow stage: what was requested, answered, or not performed in the source, and "
                                        "which events committed the stage. Whether a stage is present in the source case (source_presence) comes "
                                        "from the case answer sheet, not the server; score an absent stage as not applicable",
                "case_completion": {"finalized": True, "information_exhausted": bool(information_exhausted),
                                    "remaining_gaps": list(remaining_gaps or []),
                                    "note": "available decision-relevant case information has been processed" if information_exhausted
                                    else "finalized with listed gaps that remain obtainable in principle"},
                "decision_readiness": {k: readiness[k] for k in snap_keys + ("criteria",)},
                "prospective_plan": {"first_plan_event_id": first["event_id"] if first else None,
                                     "first_plan_recommendation_status": first["recommendation_status"] if first else None,
                                     "active_plan_event_id": new_state.active_plan_event_id, "plan_count": len(new_state.plan_commits),
                                     "reported_course_recorded_after_plan": [{"event_id": d["event_id"], "category": d["category"]} for d in post]},
                "contamination": contamination,
                "encounter_closure": {"closed": False, "note": "call encounter_close to make the record immutable"},
                "uncertainty_state": self.coverage_report(patient_id, encounter_id)["uncertainty_state"]}

    # ------------------------------------------------------------------ treatment proposal
    SAFETY_FIELDS = ("allergies", "current_medications")

    def _safety_intake(self, patient_id: str) -> tuple[dict[str, str], list[str]]:
        """Statuses of the safety-critical intake fields. 'not_yet_asked' means the question was never raised; any other
        status, including not_documented_in_source, means it was asked and is acceptable with the limitation stated."""
        fields = (self.store.get_patient(patient_id).fields or {})
        statuses = {f: (fields.get(f) or {}).get("status", "not_yet_asked") for f in self.SAFETY_FIELDS}
        missing = [f for f, st in statuses.items() if st == "not_yet_asked"]
        warnings = ([f"safety intake not asked: {', '.join(missing)} have status not_yet_asked; ask once and record the answer "
                     "(explicitly_absent / not_documented_in_source are acceptable) before relying on this proposal"] if missing else [])
        return statuses, warnings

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
        contamination = self.contamination_report(patient_id, encounter_id)
        safety_intake, safety_warnings = self._safety_intake(patient_id)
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
            "safety_intake": safety_intake, "safety_warnings": safety_warnings,
            "contaminated_by_disclosed_treatment": contamination["contaminated_by_disclosed_treatment"],
            "preceded_by_treatment_disclosure": contamination["preceded_by_treatment_disclosure"],
            "first_contaminating_event_id": contamination["first_contaminating_event_id"],
            "suspected_undeclared_disclosures_before_plan": contamination["suspected_undeclared_disclosures_before_plan"],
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
