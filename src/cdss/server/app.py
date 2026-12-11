"""FastMCP application: tiered tool registration, resources and prompts.

Tool names use underscores (MCP client compatibility); config/tool_exposure.yaml lists dotted
logical names. Every tool returns the envelope {ok, data, warnings, uncertainty_state, provenance, errors}."""
from __future__ import annotations

import json
import time
from functools import wraps
from typing import Any, Callable, Optional

from mcp.server.fastmcp import FastMCP

from ..kg.adapter import current_channel, current_encounter_id
from ..kg.cypher_guard import CypherGuardError
from ..services.decision import DecisionError
from ..kg.schema import ACTION_TARGET_RELS, NODE_LABELS, REL_TYPES, RESOURCE_RELS
from ..store.interface import StoreError
from ..store.models import (ActionLifecycle, EventSource, ObservationCategory, ObservationStatus, RecommendationStatus,
                            ResourceAvailability, ResultDocumentationStatus, UncertaintyState, WorkflowStage, LEGAL_TRANSITIONS)
from .context import AppContext

HOST_INSTRUCTIONS = """You are the clinical reasoning component of a research clinical decision support system.
The server owns state, grounding and validation; you own reasoning.
Rules:
1. Ask, don't assume. Record every patient fact through obs_submit / obs_submit_result with a factual source
   (operator, patient_report, harness). Never record something you were not told.
2. Never state, infer or record an examination finding, test result, procedure completion, treatment
   administration or outcome that was not given to you. "Not documented" is not "absent" and not "negative".
3. Knowledge-graph tool outputs are kg_fact; your differential and evidence verdicts are model_inference.
   A KG relationship is documentation that something could be relevant, never proof. A missing relationship is
   not evidence against a disease.
4. Retrieval pathways are labelled (direct, isa_ancestor, condition, phenotype). Only `direct` edges on a
   Disease are disease-specific; treat the others as shared workup.
5. Resources: in_medkit is provenance (original ExMC kit membership), not availability. Relay provenance_note
   verbatim. Literature-derived drug details are observations from published cases, not prescribing instructions.
6. Surface uncertainty_state values verbatim; document limitations instead of resolving them by assumption.
7. Treatment considerations are retrievable under uncertainty; they are research outputs, not authorizations."""
HOST_INSTRUCTIONS += """
8. You cannot record treatment administration. rx_recommend records a proposal only. Administration reports enter
   through a separately launched trusted harness that is never present in your tool registry.
9. When the user presents a new patient case, start the longitudinal record unless the user explicitly requests a
   read-only consultation. If no existing patient identifier is supplied, call patient_create (the server generates the
   stable identifier), then encounter_open. Record every disclosed fact in the encounter before using it in reasoning.
   On later turns, record the newly disclosed observations, completed non-therapy assessments and assessment results
   before updating the differential. Never withhold registration merely because the user did not supply an identifier.
   Ask once, in one message, for the safety and risk intake if the case has not stated it: allergies, current medications,
   contact lens wear, ocular trauma or exposure, prior ocular surgery, systemic immunosuppression or autoimmune disease.
   Record each answer with patient_update; "not documented in the case" is recorded as not_documented_in_source and is a
   valid answer. Do not ask again. rx_recommend and plan_commit warn while allergies or current medications remain
   not_yet_asked.
10. Use only this CDSS MCP server and facts supplied in the conversation for case assessment. Do not browse the web,
   search PubMed, call another MCP server or connector, or use unstated background facts to fill a KG gap. Report the
   gap and continue with explicit uncertainty. Client configuration must enforce this boundary as well.
11. Do not reconstruct a publication or ask for an exhaustive case-report history. Ask only a short, prioritized set
   of missing facts that could change the next assessment, differential or action. Once the supplied evidence supports
   a grounded working assessment and next-step plan, proceed with documented limitations instead of repeatedly asking
   for exact regimens, intervals, susceptibility values or follow-up details.
12. Do not claim that the KG lacks a concept or relationship from an unsuccessful fuzzy lookup alone. Try the canonical
   resolver and the relevant KG retrieval tool; distinguish an absent concept from an existing concept with no linked
   actions, and distinguish both from an unresolved phrase.
13. A retrospective treatment report may be recorded verbatim as history, but the clinical registry cannot turn it into
   an administration event. At the end of a completed development case, return encounter_state and audit_trail, state
   remaining decision-relevant gaps, and stop asking questions when no unresolved gap would change the assessment or
   proposed next actions. End that final response with the exact marker `CASE_ASSESSMENT_COMPLETE`.
14. Decision cycle (required in retrospective_benchmark mode). The case is disclosed in phases and you must commit your
   own answer before each answer is revealed.
   a. After the presentation and examination, before the diagnostic results: ask the safety and risk intake of rule 9
      before committing the first plan, not after; then record a working differential
      (dx_propose_differential), retrieve the KG diagnostic actions for the candidates, propose the workup you would
      order (action_propose), and commit a first plan (plan_commit) stating whether you would start empiric treatment
      now (rx_recommend for the leading candidates) or explicitly defer treatment until results, with the reason. Then
      say you are ready for results. The server rejects any result recorded before a differential exists. Do not ask
      the user to "continue" with more findings; assess what you have.
   b. After the diagnostic results: record them with obs_submit_result against the performed actions, record evidence
      (dx_record_evidence), run dx_coverage_report and dx_readiness_check, retrieve kg_treatments_for_disease for the
      leading candidate(s), then call rx_recommend or decide explicitly to defer, escalate or state that the KG supports
      no plan. Propose a monitoring action (action_propose) or state a monitoring gap. Call plan_commit and say the plan
      is committed. Never ask what treatment was given or how the case turned out. A provisional plan with
      sufficient_to_act=false is valid when its limitations are stated.
   c. The cycle repeats. Whenever a disclosure contains a new finding, complication, treatment failure or worsening,
      that is a new decision point: record the treatment that was given as treatment_report, record the new findings
      as exam or symptom observations (not outcome_report), update the differential, retrieve KG actions for the new
      findings, propose what you would assess and do now, and call plan_commit again before asking what was done next.
      The server rejects finalization while new findings stand without a superseding plan.
      If the only new information is the final visit, call case_finalize with acknowledge_end_state=true and a reason.
   d. Rank the differential on the recorded findings and give a reason for the leading candidate. When you present the
      differential, say that the ranks are an ordered model inference and not probabilities. kg_diseases_for_findings
      lists diseases alphabetically with matched and total phenotype-edge counts; a high count reflects how densely that
      disease is curated in the KG, not how likely it is.
   e. monitoring_action_refs in plan_commit are for monitoring and examination actions (slit lamp, acuity, pressure,
      sensation, the Monitoring action), not workup: culture, PCR, stains, serology and procedures are proposed with
      action_propose and the server rejects them as monitoring.
15. Therapy the patient is already using when the case opens is history, not the reported course: record it with category
   prior_treatment and in current_medications. It is known to the treating clinicians too and is never contamination.
   Record the reported course only after plan_commit. treatment_report is what was given during the case; outcome_report
   is reserved for end-state outcomes (healed, final acuity, resolved). These are retrospective source facts, never administration
   events, and they never alter an already committed plan, but a new finding inside them opens a new decision point
   (rule 14c). If the user volunteers treatment or outcome before you have committed, record it under those categories
   anyway: the server marks the run contaminated_by_disclosed_treatment and that honesty is required.
16. Finish with case_finalize (information_exhausted true/false plus remaining gaps), then encounter_close. Report case
   completion, decision readiness and encounter closure as three separate statements. An unconfigured readiness
   criterion is a limitation; it does not mean more case information exists or is obtainable.
17. Observation style: put the finding as a short canonical term in text (e.g. "Hypopyon", "Corneal perforation") and the
   sentence as reported in detail, so the term can ground and reach retrieval. One finding per observation. If a
   sentence does not ground, the response lists suggested_terms found inside it; re-record the finding as that term.
   Tool economy: obs_submit already grounds each observation and returns grounded_ref and candidates; do not re-resolve
   the same phrases with resolve_phenotype/resolve_term. Omit mapped_value in obs_submit_result unless the action's
   result schema exposes KG output_params. Request audit_trail once, at the end."""
HOST_INSTRUCTIONS += """
18. Interactive simulation (encounter mode interactive_simulation). Open the encounter with that mode when the user asks
   for an interactive case. You receive only the opening presentation and then only what you request; nothing else is
   volunteered. The case moves through six workflow stages: intake and history, initial assessment, differential,
   investigation, treatment planning, monitoring and reassessment.
   a. Request with information_request: history questions (questions), intake fields (intake_fields), and examinations,
      tests or follow-up examinations by KG action id (action_refs). The server tags each item with its stage. Then ask
      the user for the same items in plain language in the same turn; the tool call is the record, the question is what
      the user answers. Never ask the user for anything you have not requested through information_request.
      Investigations need a recorded differential first; treatments are never requested, they are proposed with
      rx_recommend and committed with plan_commit.
   b. Record every answer before asking more: results with obs_submit_result against the requested action; when the user
      says the case does not document it, action_set_status unavailable with reason_code not_performed_in_source (an
      absent result, never a negative); observations with request_event_id (and question_index) for questions;
      patient_update for intake fields. A new request is rejected while an earlier one is still open, and observations
      that do not cite a request are rejected after the presentation.
   c. Decide under uncertainty. After the configured number of request rounds since your last plan the server requires
      plan_commit; a provisional, deferred or escalated plan with stated limitations is acceptable. Commit as soon as you
      have nothing further that would change the decision; do not ask for information to confirm what you already think.
   d. The published treatment and outcome are never disclosed. Follow-up findings appear only if you request monitoring
      after committing a plan and state when in timepoint (for example "day 2" or "1 week"); a request that names no later
      time is answered from the initial visit. Count time from the initial visit: the initial visit is day 0, so "day 2"
      means two days after it. Finish with case_finalize and encounter_close as in rule 16."""


def envelope(data: Any = None, warnings: Optional[list[str]] = None, provenance: Optional[list[dict]] = None,
             errors: Optional[list[str]] = None, uncertainty_state: Optional[list[str]] = None) -> dict:
    return {"ok": not errors, "data": data, "warnings": warnings or [], "uncertainty_state": uncertainty_state or [],
            "provenance": provenance or [], "errors": errors or []}


def kg_prov(ctx: AppContext, extra: Optional[dict] = None) -> list[dict]:
    return [{"tier": "kg_fact", "kg_fingerprint": ctx.run.kg_fingerprint, "kg_version_label": ctx.run.kg_version_label,
             "code_version": ctx.run.code_version, **(extra or {})}]


def enc_prov(event_ids: list[str]) -> list[dict]:
    return [{"tier": "encounter_observation", "event_ids": event_ids}]


def _names(rs: list[dict]) -> list[dict]:
    return [{"ref": r.get("ref"), "name": r.get("name")} for r in rs]


def compact_action(a: dict) -> dict:
    """Context-light projection of an action block: identity, pathway, resources by name, ledger status.
    Provenance notes, literature occurrences, edge dictionaries and evidence are available with detail='full'."""
    res = a.get("resources") or {}
    expl = a.get("retrieval_explanation") or []
    return {"action_id": a["action_id"], "name": a["name"], "canonical_name": a.get("canonical_name"),
            "workflow_stages": a.get("workflow_stages", []),
            "disease_specific": any(e.get("via") == "direct" for e in expl),
            "pathways": [{"via": e.get("via"), "rel_type": e.get("rel_type"), "through_ref": e.get("through_ref"),
                          "through_name": e.get("through_name"), "requested_ref": e.get("requested_ref")} for e in expl],
            "shared_with_targets": [{"ref": t.get("ref"), "name": t.get("name")} for t in a.get("shared_with_targets", [])],
            "resources": {"required": _names(res.get("required", [])),
                          "one_of": {g: _names(rs) for g, rs in (res.get("one_of") or {}).items()},
                          "options": {g: _names(rs) for g, rs in (res.get("options") or {}).items()},
                          "conditional": [{**r_, "condition_context": (r_.get("edge") or {}).get("condition_context")}
                                          for r_ in _names(res.get("conditional", []))]},
            "contraindications": a.get("contraindications", "not_documented"),
            "result_family": (a.get("result_schema") or {}).get("family"),
            "lifecycle_status": a.get("lifecycle_status"), "result_documentation_status": a.get("result_documentation_status"),
            "is_category": a.get("is_category", False)}


def compact_payload(d: dict, detail: str) -> tuple[dict, list[str]]:
    """Returns (payload, warnings). Unknown detail values fall back to compact rather than failing the call."""
    warnings: list[str] = []
    if detail not in ("compact", "full"):
        warnings.append(f"detail '{detail}' is not recognised; returned compact. Valid values: compact | full")
        detail = "compact"
    if detail == "full":
        return {**d, "detail": "full"}, warnings
    out = {k: v for k, v in d.items() if k != "actions"}
    out["actions"] = [compact_action(a) for a in d.get("actions", [])]
    if isinstance(out.get("contraindications"), list):
        out["contraindications"] = [{"drug_ref": c.get("drug_ref"), "drug_name": c.get("drug_name"), "target_ref": c.get("target_ref")}
                                    for c in out["contraindications"]]
    if isinstance(out.get("label_level_drug_edges"), dict):
        out["label_level_drug_edges"] = {k: len(v) for k, v in out["label_level_drug_edges"].items()}
    out["detail"] = "compact"
    out["detail_note"] = "compact projection: resource names only, no provenance notes or literature occurrences; pass detail='full' for the complete record"
    return out, warnings


def _tool_name(dotted: str) -> str:
    return dotted.replace(".", "_")


TRUSTED_TIERS = {"trusted_harness"}
MODEL_FACING_TIERS = {"clinical_llm"}


def build_app(ctx: AppContext, tiers: tuple[str, ...] = ("clinical_llm",)) -> FastMCP:
    """Build a registry for the given exposure tiers. A trusted tier can never share a process/registry with the
    model-facing tier: the trusted entry point's identity is established by how the server is launched."""
    if set(tiers) & TRUSTED_TIERS and set(tiers) & MODEL_FACING_TIERS:
        raise ValueError("trusted_harness cannot be registered together with clinical_llm; launch a separate server process")
    channel = "trusted_harness" if set(tiers) & TRUSTED_TIERS else ("clinical_llm" if set(tiers) & MODEL_FACING_TIERS else "admin")
    app = FastMCP("cdss-kg" if channel != "trusted_harness" else "cdss-kg-trusted", instructions=HOST_INSTRUCTIONS)
    allowed: set[str] = set()
    for tier in tiers:
        allowed.update(_tool_name(t) for t in ctx.exposure.get("tiers", {}).get(tier, []))
    registry: dict[str, str] = {}

    def register(name: str, fn: Callable, description: str, tier: str) -> None:
        if name not in allowed:
            return
        registry[name] = tier

        @wraps(fn)
        def wrapper(*a, **kw):
            t0 = time.time()
            enc = kw.get("encounter_id")
            tok_e = current_encounter_id.set(enc)
            tok_c = current_channel.set(channel)
            try:
                out = fn(*a, **kw)
                ctx.record_tool_call(name, t0, bool(out.get("ok", True)), None if out.get("ok", True) else "; ".join(out.get("errors", [])),
                                     sorted(kw), enc, channel)
                return out
            except (StoreError, ValueError, KeyError, CypherGuardError, DecisionError) as e:
                ctx.record_tool_call(name, t0, False, f"{type(e).__name__}: {e}", sorted(kw), enc, channel)
                return envelope(errors=[f"{type(e).__name__}: {e}"])
            except Exception as e:  # noqa: BLE001
                ctx.record_tool_call(name, t0, False, f"{type(e).__name__}: {e}", sorted(kw), enc, channel)
                return envelope(errors=[f"internal error: {type(e).__name__}: {e}"])
            finally:
                current_encounter_id.reset(tok_e)
                current_channel.reset(tok_c)
        app.tool(name=name, description=description)(wrapper)

    cl = ctx.clinical

    # ------------------------------------------------------------------ patient / encounter
    def patient_lookup(name: Optional[str] = None, patient_id: Optional[str] = None) -> dict:
        d = cl.patient_lookup(name, patient_id)
        w = ["multiple matches; disambiguate with patient_id before using any background"] if d["status"] == "multiple" else []
        return envelope(d, w)
    register("patient_lookup", patient_lookup, "Find an existing patient by display name or stable patient_id; returns longitudinal "
             "fields with statuses, prior encounters, and missing fields. Multiple name matches require disambiguation.", "clinical_llm")

    def patient_create(fields: Optional[dict] = None, source: str = "operator") -> dict:
        return envelope(cl.patient_create(fields, source))
    register("patient_create", patient_create, "Register a new patient and generate its stable patient_id. No caller-supplied id or "
             "field is required; fields are optional and may be "
             "raw values or {status, value} with status in not_yet_asked|unknown|reported|explicitly_absent|not_documented_in_source.", "clinical_llm")

    def patient_update(patient_id: str, fields: dict, reason: str, source: str = "operator") -> dict:
        return envelope(cl.patient_update(patient_id, fields, reason, source))
    register("patient_update", patient_update, "Append new longitudinal field values with a reason; previous values are retained.", "clinical_llm")

    default_mode = (ctx.server_cfg.get("scenario") or {}).get("default_mode", "retrospective_benchmark")

    def encounter_open(patient_id: str, presenting_complaint: Optional[str] = None, mode: Optional[str] = None,
                       operator_profile: str = "not_applicable") -> dict:
        d = cl.encounter_open(patient_id, mode or default_mode, presenting_complaint, operator_profile)
        return envelope(d, d.pop("warnings", []))
    register("encounter_open", encounter_open, "Open a new clinical episode for a patient. The presenting complaint belongs to the encounter. "
             f"mode (default {default_mode}, from server config): interactive_simulation (request-driven: you receive only what you ask for "
             "with information_request; decision-cycle gates plus request gates) | retrospective_benchmark (staged disclosure by the user, "
             "for development) | live (plain stage graph). "
             "operator_profile: not_applicable (default; the only active profile) | trained_cmo | untrained_crew (inactive future profiles).", "clinical_llm")

    def encounter_state(patient_id: str, encounter_id: str, sections: Optional[list[str]] = None) -> dict:
        return envelope(cl.encounter_state(patient_id, encounter_id, sections))
    register("encounter_state", encounter_state, "Derived encounter state (observations with statuses, action ledger, differential, evidence, "
             "gaps, uncertainty, stage). Optional sections filter.", "clinical_llm")

    def encounter_close(patient_id: str, encounter_id: str, closure_reason: str, source: str = "operator") -> dict:
        return envelope(cl.encounter_close(patient_id, encounter_id, closure_reason, source))
    register("encounter_close", encounter_close, "Close an encounter; no further events are accepted. In retrospective_benchmark mode, "
             "case_finalize must be recorded first.", "clinical_llm")

    def encounter_events(patient_id: str, encounter_id: str, since_seq: int = 0) -> dict:
        evs = ctx.store.list_events(patient_id, encounter_id, since_seq)
        return envelope([e.model_dump(mode="json") for e in evs])
    register("encounter_events", encounter_events, "Raw append-only event list (harness tier).", "harness")

    def encounter_export_bundle(patient_id: str, encounter_id: str) -> dict:
        return envelope(ctx.store.export_bundle(patient_id, encounter_id))
    register("encounter_export_bundle", encounter_export_bundle, "Export one encounter as a JSON bundle (harness tier).", "harness")

    # ------------------------------------------------------------------ observations
    def obs_submit(patient_id: str, encounter_id: str, observations: list[dict], source: str = "operator") -> dict:
        d = cl.submit_observations(patient_id, encounter_id, observations, source)
        w = [f"{len(d['unresolved'])} observation(s) could not be grounded to a KG node; recorded as text"] if d["unresolved"] else []
        if d.get("possible_assessment_results"):
            w.append(f"{len(d['possible_assessment_results'])} observation(s) read like assessment results; record them with obs_submit_result "
                     "against the performed action (see possible_assessment_results.candidate_actions)")
        if d.get("possible_new_findings"):
            w.append(f"{len(d['possible_new_findings'])} outcome_report observation(s) read like new findings or complications; record new findings "
                     "as exam/symptom observations so they open a new decision point")
        if d.get("reassessment_required"):
            w.append("reassessment_required: new findings/results were recorded after the committed plan; update the differential, retrieve KG "
                     "actions for them and call plan_commit again before asking what was done next or finalizing")
        return envelope(d, w, enc_prov([r["event_id"] for r in d["recorded"]]))
    register("obs_submit", obs_submit, "Record observations (each: text as the canonical finding term, optional detail with the sentence as reported, "
             "optional timepoint with the clinical chronology as disclosed e.g. 'day 2', "
             "category symptom|history|exam|phenotype|treatment_report|outcome_report|other, "
             "status unknown|not_yet_assessed|reported_present|reported_absent|unable_to_obtain|not_documented_in_source, reported_by, observed_at?). "
             "Grounded to KG phenotypes/diseases when possible; the response already carries grounded_ref and candidates, so do not re-resolve the "
             "same phrases. treatment_report/outcome_report are retrospective source facts about the reported course (never administration events); "
             "recorded before plan_commit they mark the run contaminated_by_disclosed_treatment. Source must be factual (operator|patient_report|harness).",
             "clinical_llm")

    def obs_submit_result(patient_id: str, encounter_id: str, action_ref: str, documentation_status: str,
                          verbatim_result: Optional[str] = None, structured: Optional[dict] = None, mapped_value: Optional[str] = None,
                          observed_at: Optional[str] = None, timepoint: Optional[str] = None, performed_by: Optional[str] = None,
                          lifecycle: Optional[str] = None, source: str = "operator") -> dict:
        payload = {"action_ref": action_ref, "documentation_status": documentation_status, "verbatim_result": verbatim_result,
                   "structured": structured or {}, "mapped_value": mapped_value, "observed_at": observed_at, "timepoint": timepoint,
                   "performed_by": performed_by, "lifecycle": lifecycle}
        d = cl.submit_result(patient_id, encounter_id, payload, source)
        if not d["accepted"]:
            return envelope(d, errors=["result rejected: " + "; ".join(d["reasons"])])
        w = [n for n in d.get("notes", []) if "not proposed" in n]
        return envelope(d, w, enc_prov([d["event_id"]]))
    register("obs_submit_result", obs_submit_result, "Record an assessment result for a KG action. verbatim_result is preserved as given; "
             "documentation_status no_result|result_recorded|inconclusive|pending; optional structured fields per result family; "
             "omit mapped_value unless the action's result schema exposes KG output_params; optional timepoint ('day 2'); "
             "invalid submissions are rejected (never coerced). Therapies take no result value.", "clinical_llm")

    def obs_correct(patient_id: str, encounter_id: str, target_event_id: str, correction: dict, reason: str, source: str = "operator") -> dict:
        d = cl.correct(patient_id, encounter_id, target_event_id, correction, reason, source)
        return envelope(d, provenance=enc_prov([d["event_id"]]))
    register("obs_correct", obs_correct, "Append a superseding correction to an earlier observation or result event.", "clinical_llm")

    # ------------------------------------------------------------------ grounding
    def resolve_term(text: str, node_type: str = "any", top_k: int = 5, threshold: float = 0.85) -> dict:
        cands = ctx.index.resolve(text, node_type, top_k, threshold)
        return envelope({"text": text, "node_type": node_type, "candidates": [c.to_dict() for c in cands],
                         "matched": any(c.matched for c in cands), "ambiguous": any(c.ambiguous for c in cands)}, provenance=kg_prov(ctx))
    register("resolve_term", resolve_term, "Lexical grounding of free text to KG nodes (node_type disease|phenotype|action|resource|condition|any). "
             "matched=false below threshold or when ambiguous; never a silent nearest neighbour.", "clinical_llm")

    def resolve_disease(text_or_id: str) -> dict:
        d = ctx.disease_grounder.ground(text_or_id)
        if d["status"] == "matched":
            d["hierarchy"] = ctx.pathway.disease_hierarchy(d["node"]["ref"])
        return envelope(d, provenance=kg_prov(ctx))
    register("resolve_disease", resolve_disease, "Canonical KG disease for a name, alias, DOID/MONDO or CUdisease id; ambiguous abbreviations "
             "return candidates and require disambiguation. Includes ISA ancestors.", "clinical_llm")

    def resolve_phenotype(text_or_hp: str) -> dict:
        return envelope(ctx.phenotype_grounder.ground(text_or_hp), provenance=kg_prov(ctx))
    register("resolve_phenotype", resolve_phenotype, "Canonical KG phenotype/symptom for a name or HP id (KG-stored names and ids only).", "clinical_llm")

    # ------------------------------------------------------------------ kg retrieval
    def kg_schema() -> dict:
        patterns = ctx.reader.rel_patterns()
        keys = {lbl: [k for k in ctx.reader.property_keys(lbl) if ctx.policy.tier_for_node_prop([lbl], k).value == "clinical"]
                for lbl in sorted(NODE_LABELS)}
        return envelope({"labels": sorted(NODE_LABELS), "relationship_types": sorted(REL_TYPES),
                         "relationship_patterns": patterns, "clinical_property_keys_by_label": keys,
                         "action_target_relationships": list(ACTION_TARGET_RELS), "resource_relationships": list(RESOURCE_RELS),
                         "identifier_namespaces": ["DOID:", "MONDO: (mondo_id property)", "HP: (identifier or hpo_id)", "MeSH D-number",
                                                   "ExMCaction:", "ExMCcondition:", "ExMCmedkit:", "CUAction:", "CUResource:", "CUdisease:",
                                                   "CUphenotype: (hand-curated phenotypes without an HPO term)"],
                         "notes": ["Resource type is the resource_type property, not a label (41 enhanced resources carry only :MedKit).",
                                   "Phenotype nodes may hold the HPO code in hpo_id without an identifier.",
                                   "Multi-valued relationship properties are pipe-delimited strings; node lists may contain 'NULL'.",
                                   "DIAGNOSES_AdC has MedKit sources; filter actions on the :Action label."],
                         "example_queries": ["MATCH (d:Disease) WHERE d.etiology_class IS NOT NULL RETURN d.name, d.identifier",
                                             "MATCH (a:Action)-[r:DIAGNOSES_AdD|ASSESSES_AaD]->(d:Disease {identifier:$id}) RETURN a.name, type(r)",
                                             "MATCH (a:Action {identifier:$id})-[r:REQUIRES_RESOURCE|REQUIRES_ONE_OF|HAS_RESOURCE_OPTION|CONDITIONAL_RESOURCE]->(m) RETURN type(r), r.option_group, r.condition_context, m.name, m.resource_type, m.in_medkit"]},
                        provenance=kg_prov(ctx))
    register("kg_schema", kg_schema, "Verified schema for query formulation: labels, relationship types and endpoint patterns, clinical-tier "
             "property keys, identifier namespaces, example Cypher.", "clinical_llm")

    def _ledger(patient_id: Optional[str], encounter_id: Optional[str]) -> Optional[dict]:
        if patient_id and encounter_id:
            st = ctx.store.get_state(patient_id, encounter_id)
            return {k: {"lifecycle": v.lifecycle.value, "result_documentation_status": v.result_documentation_status.value}
                    for k, v in st.actions.items()}
        return None

    def kg_diseases_for_findings(finding_refs: list[str], scope: str = "etiology_set", widen: str = "none") -> dict:
        return envelope(ctx.pathway.diseases_for_findings(finding_refs, scope, widen), provenance=kg_prov(ctx))
    register("kg_diseases_for_findings", kg_diseases_for_findings, "Diseases linked to the given phenotype/symptom refs via HAS_PHENOTYPE/PRESENTS_DpS "
             "(scope etiology_set|all; widen none|parents|children). Structural counts only, no scores.", "clinical_llm")

    def kg_actions_for_targets(target_refs: list[str], rel_types: Optional[list[str]] = None, include_inherited: bool = True,
                               expand_categories: bool = False, patient_id: Optional[str] = None, encounter_id: Optional[str] = None,
                               detail: str = "compact") -> dict:
        d = ctx.pathway.actions_for_targets(target_refs, rel_types, include_inherited, expand_categories, _ledger(patient_id, encounter_id))
        w = [f"unresolved target refs: {d['unresolved_refs']}"] if d["unresolved_refs"] else []
        payload, dw = compact_payload(d, detail)
        return envelope(payload, w + dw, kg_prov(ctx))
    register("kg_actions_for_targets", kg_actions_for_targets, "Actions linked to Disease/Condition/Phenotype refs through verified relationships, each "
             "with retrieval pathway (direct|isa_ancestor|condition|phenotype), resources by name, shared_with_targets and ledger status when an "
             "encounter is given. detail='compact' (default) omits provenance notes, literature occurrences and evidence; detail='full' returns them.",
             "clinical_llm")

    def kg_resources_for_action(action_ref: str) -> dict:
        groups = ctx.resources.for_actions([action_ref]).get(action_ref)
        node = ctx.reader.get_nodes([action_ref]).get(action_ref)
        if node is None:
            return envelope(errors=[f"unknown action {action_ref}"])
        return envelope({"action_ref": action_ref, "name": node.name, **groups.to_dict(), "resource_availability_default": "unknown"},
                        provenance=kg_prov(ctx))
    register("kg_resources_for_action", kg_resources_for_action, "Resources for an action grouped by REQUIRES_RESOURCE / REQUIRES_ONE_OF (per option_group) / "
             "HAS_RESOURCE_OPTION / CONDITIONAL_RESOURCE with condition_context, category expansion, in_medkit provenance and notes.", "clinical_llm")

    def kg_differentiating_actions(candidate_disease_refs: list[str], include_inherited: bool = False, patient_id: Optional[str] = None,
                                   encounter_id: Optional[str] = None, exclude_completed: bool = True) -> dict:
        completed = set()
        led = _ledger(patient_id, encounter_id)
        if led and exclude_completed:
            completed = {k for k, v in led.items() if v["lifecycle"] in ("completed", "inconclusive", "declined", "unavailable")}
        return envelope(ctx.pathway.differentiating_actions(candidate_disease_refs, completed, include_inherited), provenance=kg_prov(ctx))
    register("kg_differentiating_actions", kg_differentiating_actions, "Structural partition of candidate diseases by diagnostic edges "
             "(DIAGNOSES_AdD, ASSESSES_AaD): covers / does_not_cover per action, no_discriminating_action_remains. No sensitivity/specificity.", "clinical_llm")

    def kg_treatments_for_disease(disease_ref: str, include_inherited: bool = True, patient_id: Optional[str] = None,
                                  encounter_id: Optional[str] = None, detail: str = "compact") -> dict:
        g = ctx.disease_grounder.ground(disease_ref)
        if g["status"] != "matched":
            return envelope({"disease_ref": disease_ref, "grounding": g},
                            errors=[f"disease '{disease_ref}' not grounded ({g['status']}); candidates: {[c['ref'] for c in g.get('candidates', [])][:5]}"])
        d = ctx.pathway.treatments_for_disease(g["node"]["ref"], include_inherited, _ledger(patient_id, encounter_id))
        direct = [a for a in d["actions"] if any(e["via"] == "direct" for e in a["retrieval_explanation"])]
        d["direct_treatment_action_count"] = len(direct)
        d["non_specific_treatment_action_count"] = len(d["actions"]) - len(direct)
        w, u = [], []
        if not direct:
            u.append("no_documented_supported_treatment")
            w.append("no_documented_supported_treatment: the KG documents no disease-specific (direct) treatment action for this "
                     "disease" + ("; the listed actions are shared considerations reached through ancestor/condition/phenotype paths"
                                  if d["actions"] else ""))
        payload, dw = compact_payload(d, detail)
        return envelope(payload, w + dw, kg_prov(ctx), uncertainty_state=u)
    register("kg_treatments_for_disease", kg_treatments_for_disease, "KG-documented treatment considerations (ASSISTSTREATMENT_*) with resource options, "
             "shared_with_targets, label-level drug edges and contraindications (or not_documented). Retrievable under uncertainty; not a recommendation. "
             "detail='compact' (default) gives resource names only; detail='full' adds provenance notes and literature-derived occurrences, which "
             "rx_recommend also returns for the chosen actions.", "clinical_llm")

    def kg_alternatives_for_action(action_ref: str) -> dict:
        return envelope(ctx.pathway.alternatives_for_action(action_ref), provenance=kg_prov(ctx))
    register("kg_alternatives_for_action", kg_alternatives_for_action, "Other actions sharing the same target and relationship type, plus one-of/option resource groups.", "clinical_llm")

    def kg_disease_hierarchy(disease_ref: str) -> dict:
        return envelope(ctx.pathway.disease_hierarchy(disease_ref), provenance=kg_prov(ctx))
    register("kg_disease_hierarchy", kg_disease_hierarchy, "ISA_DiD ancestors/children, Condition bridges and phenotypes of a disease.", "clinical_llm")

    def kg_condition_evidence(condition_ref: str) -> dict:
        return envelope(ctx.pathway.condition_evidence(condition_ref), provenance=kg_prov(ctx))
    register("kg_condition_evidence", kg_condition_evidence, "ExMC Condition properties, roadmap data, gap reports and mappings.", "clinical_llm")

    if ctx.dynamic_cypher_enabled and ctx.cypher_executor is not None:
        def kg_cypher(query: str, params: Optional[dict] = None) -> dict:
            res = ctx.cypher_executor.execute(query, params)
            return envelope({"rows": res.rows, "row_count": res.row_count, "truncated": res.truncated, "query": query, "query_id": res.query_id},
                            ["results truncated at row cap"] if res.truncated else [], kg_prov(ctx, {"query_id": res.query_id, "dynamic": True}))
        register("kg_cypher", kg_cypher, "Bounded read-only Cypher: single statement, no writes/admin/procedures beyond the allow-list, timeout, "
                 "row cap, results projected through the clinical property allow-list. Use kg_schema first.", "clinical_llm")

    # ------------------------------------------------------------------ ledger
    def action_propose(patient_id: str, encounter_id: str, action_refs: list[str], rationale_from_model: Optional[str] = None) -> dict:
        d = cl.propose_actions(patient_id, encounter_id, action_refs, rationale_from_model)
        return envelope(d, provenance=enc_prov([d["event_id"]]))
    register("action_propose", action_propose, "Record proposed KG actions (lifecycle proposed). A proposal is not a completion.", "clinical_llm")

    def action_set_status(patient_id: str, encounter_id: str, action_ref: str, status: str, reason: Optional[str] = None,
                          source: str = "operator", resource_availability_override: Optional[dict] = None,
                          reason_code: Optional[str] = None) -> dict:
        d = cl.set_action_status(patient_id, encounter_id, action_ref, status, reason, source, resource_availability_override, reason_code)
        return envelope(d, provenance=enc_prov([d["event_id"]]))
    register("action_set_status", action_set_status, "Change an action's lifecycle (selected|attempted|completed|failed|inconclusive|declined|unavailable|superseded). "
             "unavailable/declined/failed require a reason and return alternatives; completion-type statuses require a factual source. "
             "Optional reason_code not_performed_in_source | resource_unavailable | patient_declined; use not_performed_in_source when a "
             "requested test is not documented in the case (an absent result, never a negative).", "clinical_llm")

    def information_request(patient_id: str, encounter_id: str, action_refs: Optional[list[str]] = None,
                            questions: Optional[list[str]] = None, intake_fields: Optional[list[str]] = None,
                            timepoint: Optional[str] = None, rationale_from_model: Optional[str] = None) -> dict:
        d = cl.request_information(patient_id, encounter_id, action_refs, questions, intake_fields, timepoint, rationale_from_model)
        w = ["last request round before a plan is required: commit with plan_commit after these answers"] if d["rounds_remaining"] == 0 else []
        return envelope(d, w, [{"tier": "model_inference", "event_ids": [d["request_event_id"]]}])
    register("information_request", information_request, "Interactive mode only. Ask for information: history questions, intake fields, or "
             "examinations / tests / follow-up examinations by KG action id. The user discloses only what you request. Each item is tagged "
             "with its workflow stage (intake_history | initial_assessment | investigation | monitoring). Investigations need a differential; "
             "treatments cannot be requested. One open request at a time; after the configured number of rounds since the last plan, "
             "plan_commit is required. For follow-up findings, state when in timepoint (for example \"day 2\" or \"1 week\"); a request "
             "that names no later time is answered from the initial visit. Count time from the initial visit: the initial visit is "
             "day 0, so \"day 2\" means two days after it.", "clinical_llm")

    def dx_propose_differential(patient_id: str, encounter_id: str, candidates: list[dict]) -> dict:
        d = cl.propose_differential(patient_id, encounter_id, candidates)
        w = ([f"{len(d['rejected'])} candidate(s) not grounded and not recorded"] if d["rejected"] else []) + d.pop("warnings", [])
        return envelope(d, w, [{"tier": "model_inference", "event_ids": [d["event_id"]]}])
    register("dx_propose_differential", dx_propose_differential, "Record the working differential (each: disease_ref or name, rationale, rank). "
             "Ungrounded candidates are rejected. Recorded as model_inference.", "clinical_llm")

    def dx_record_evidence(patient_id: str, encounter_id: str, disease_ref: str, basis_event_ids: list[str], verdict: str,
                           rationale: Optional[str] = None) -> dict:
        d = cl.record_evidence(patient_id, encounter_id, disease_ref, basis_event_ids, verdict, rationale)
        return envelope(d, d["advisory_notes"], [{"tier": "model_inference", "event_ids": [d["event_id"]]}])
    register("dx_record_evidence", dx_record_evidence, "Record your interpretation of recorded results for a disease (SUPPORTS|WEAKENS|CONFIRMS|EXCLUDES|UNCHANGED) "
             "citing basis event ids. Returns an advisory assessment of whether the basis contains a direct-path qualifying result.", "clinical_llm")

    def dx_coverage_report(patient_id: str, encounter_id: str) -> dict:
        d = ctx.decision.coverage_report(patient_id, encounter_id)
        return envelope(d, provenance=kg_prov(ctx) + [{"tier": "encounter_observation", "last_seq": d["last_seq"]}],
                        uncertainty_state=d["uncertainty_state"])
    register("dx_coverage_report", dx_coverage_report, "Deterministic coverage projection per differential candidate: recorded interpretations with "
             "basis assessment, conflicting evidence, KG diagnostic actions (direct vs inherited) with ledger status, untested/unavailable actions, "
             "open gaps and unresolved free-text observations, remaining discriminators, uncertainty states. No probabilities.", "clinical_llm")

    def dx_readiness_check(patient_id: str, encounter_id: str) -> dict:
        d = ctx.decision.readiness_check(patient_id, encounter_id)
        return envelope(d, d["limitations"], kg_prov(ctx), uncertainty_state=d["uncertainty_state"])
    register("dx_readiness_check", dx_readiness_check, "ADVISORY readiness: evaluates configured criteria, reports failed and not-configured criteria "
             "(high-concern list pending), limitations, candidates that cannot be excluded, and required actions. Never blocks provisional "
             "planning; never emits probabilities.", "clinical_llm")

    def rx_recommend(patient_id: str, encounter_id: str, disease_ref: str, action_refs: Optional[list[str]] = None,
                     rationale_from_model: Optional[str] = None, force_new: bool = False) -> dict:
        d = ctx.decision.recommend(patient_id, encounter_id, disease_ref, action_refs, rationale_from_model, force_new, channel)
        if d.get("idempotent"):
            return envelope(d, ["identical recommendation already recorded; returned existing event"], [{"tier": "model_inference", "event_ids": [d["event_id"]]}])
        w = []
        if d["direct_treatment_action_count"] == 0:
            w.append("no_documented_supported_treatment: the KG documents no disease-specific treatment action; listed actions are shared/inherited considerations")
        if not d["readiness"]["sufficient_to_act"]:
            w.append("provisional: readiness criteria not met or not configured; see readiness.limitations")
        if d.get("contaminated_by_disclosed_treatment"):
            w.append("contaminated_by_disclosed_treatment: a treatment/outcome report was recorded before any committed plan; this proposal "
                     "cannot be evaluated as independent")
        w.extend(d.get("safety_warnings", []))
        return envelope(d, w, [{"tier": "model_inference", "event_ids": [d["event_id"]]}] + kg_prov(ctx), uncertainty_state=d["uncertainty_state"])
    register("rx_recommend", rx_recommend, "Record a research/simulation TREATMENT PROPOSAL for a grounded disease from KG-linked treatment actions "
             "(optionally restricted to action_refs). Preserves retrieval pathway specificity, shared targets, resource option groups and "
             "condition contexts, contraindications or not_documented, readiness limitations, uncertainty and the disclaimer. Idempotent for an "
             "identical disease/action set unless force_new. Never an authorization, administration or outcome.", "clinical_llm")

    def plan_commit(patient_id: str, encounter_id: str, recommendation_status: str, recommendation_event_ids: Optional[list[str]] = None,
                    recommendation_reason: Optional[str] = None, monitoring_action_refs: Optional[list[str]] = None,
                    monitoring_gap: Optional[str] = None, rationale_from_model: Optional[str] = None) -> dict:
        d = ctx.decision.plan_commit(patient_id, encounter_id, recommendation_status, recommendation_event_ids, recommendation_reason,
                                     monitoring_action_refs, monitoring_gap, rationale_from_model)
        w = d.pop("warnings", [])
        return envelope(d, w, [{"tier": "model_inference", "event_ids": [d["event_id"]]}] + kg_prov(ctx), uncertainty_state=d["uncertainty_states"])
    register("plan_commit", plan_commit, "Commit the PROSPECTIVE plan before the reported course is disclosed. recommendation_status "
             "recommended|deferred|escalated|no_kg_supported_plan (non-recommended statuses need recommendation_reason); recommendation_event_ids "
             "cite rx_recommend events; monitoring_action_refs (KG actions) or an explicit monitoring_gap is required. Snapshots basis_last_seq, "
             "KG fingerprint, differential, uncertainty, readiness and contamination status. Immutable; a later commit supersedes but the first "
             "remains the answer of record. Does not require sufficient_to_act. Gates treatment/monitoring transitions in benchmark mode.", "clinical_llm")

    def case_finalize(patient_id: str, encounter_id: str, information_exhausted: bool, remaining_gaps: Optional[list[str]] = None,
                      summary_from_model: Optional[str] = None, acknowledge_end_state: bool = False,
                      acknowledgement_reason: Optional[str] = None) -> dict:
        d = ctx.decision.case_finalize(patient_id, encounter_id, information_exhausted, remaining_gaps, summary_from_model,
                                       acknowledge_end_state, acknowledgement_reason)
        w = []
        if d["contamination"]["contaminated_by_disclosed_treatment"]:
            w.append("contaminated_by_disclosed_treatment: the prospective plan was committed after a treatment/outcome disclosure")
        if not d["decision_readiness"]["sufficient_to_act"]:
            w.append("decision readiness not sufficient_to_act (advisory; does not block finalization or closure)")
        return envelope(d, w, [{"tier": "model_inference", "event_ids": [d["event_id"]]}], uncertainty_state=d["uncertainty_state"])
    register("case_finalize", case_finalize, "Record that the available case information has been processed (information_exhausted true/false with "
             "remaining_gaps). Returns case_completion, decision_readiness, prospective_plan, decision_points (each committed plan with the "
             "findings it answered and the reported course disclosed after it), pre_plan_disclosures, contamination and encounter_closure as "
             "separate sections. Requires a committed plan and no pending reassessment in benchmark mode, unless acknowledge_end_state=true with an "
             "acknowledgement_reason declares the pending information end-state (the final visit) and the plan unchanged. Never requires "
             "sufficient_to_act. "
             "Call encounter_close afterwards.", "clinical_llm")

    def rx_record_administration(patient_id: str, encounter_id: str, action_ref: str, administered_at: str, reported_by: str,
                                 resource_refs: Optional[list[str]] = None, details: Optional[str] = None,
                                 recommendation_event_id: Optional[str] = None, allow_duplicate: bool = False,
                                 source: Optional[str] = None, source_tier: Optional[str] = None, authorized: Optional[bool] = None,
                                 operator: Optional[str] = None) -> dict:
        spoof = {k: v for k, v in {"source": source, "source_tier": source_tier, "authorized": authorized, "operator": operator}.items() if v is not None}
        if spoof:
            r = ctx.decision.reject_administration(patient_id, encounter_id,
                                                    "authorization/source fields are assigned by the trusted entry point and must not be supplied",
                                                    {"action_ref": action_ref, "spoofed_fields": spoof}, channel)
            return envelope(r, errors=["rejected: client-supplied authorization/source fields are not accepted"])
        d = ctx.decision.record_administration(patient_id, encounter_id, action_ref, resource_refs, administered_at, reported_by, details,
                                               recommendation_event_id, trusted_source=EventSource.harness, channel=channel,
                                               allow_duplicate=allow_duplicate)
        return envelope(d, ["identical administration already recorded; returned existing event"] if d.get("idempotent") else [],
                        [{"tier": "encounter_observation", "event_ids": [d["event_id"]], "authorization": d.get("authorization")}])
    register("rx_record_administration", rx_record_administration, "TRUSTED ENTRY POINT ONLY: record that an administration was reported "
             "(synthetic harness in retrospective mode). The source is assigned by the server; any client-supplied source/authorization field "
             "is rejected and logged. Implies no clinical outcome. Idempotent for identical reports.", "trusted_harness")

    def workflow_transition(patient_id: str, encounter_id: str, to_stage: str, reason: Optional[str] = None, source: str = "operator") -> dict:
        d = cl.transition(patient_id, encounter_id, to_stage, reason, source)
        return envelope(d, provenance=enc_prov([d["event_id"]]))
    register("workflow_transition", workflow_transition, "Move the encounter stage (intake→assessment→differential→treatment→monitoring→follow_up→closure; "
             "escalation from any stage). Illegal transitions are rejected. In retrospective_benchmark mode, treatment requires a committed plan "
             "(plan_commit) and monitoring requires a plan with monitoring actions or an explicit monitoring gap.", "clinical_llm")

    def workflow_escalate(patient_id: str, encounter_id: str, reason: str, source: str = "operator", blocking: bool = False) -> dict:
        d = cl.escalate(patient_id, encounter_id, reason, source, blocking)
        return envelope(d, provenance=enc_prov([d["event_id"]]))
    register("workflow_escalate", workflow_escalate, "Record an escalation / expert-review request (advisory in retrospective_benchmark mode).", "clinical_llm")

    def workflow_set_uncertainty(patient_id: str, encounter_id: str, states: list[str], reason: Optional[str] = None, source: str = "model") -> dict:
        d = cl.set_uncertainty(patient_id, encounter_id, states, reason, source)
        return envelope(d, provenance=[{"tier": "model_inference", "event_ids": [d["event_id"]]}], uncertainty_state=states)
    register("workflow_set_uncertainty", workflow_set_uncertainty, "Record the current uncertainty states (controlled vocabulary).", "clinical_llm")

    def audit_trail(patient_id: str, encounter_id: str) -> dict:
        return envelope(cl.audit_trail(patient_id, encounter_id))
    register("audit_trail", audit_trail, "Ordered, cited event chain for an encounter.", "clinical_llm")

    # ------------------------------------------------------------------ admin / harness
    def intake_get_schema() -> dict:
        return envelope(ctx.intake.describe())
    register("intake_get_schema", intake_get_schema, "Current intake schema.", "admin")

    def meta_kg_version() -> dict:
        return envelope({"fingerprint": ctx.fingerprint.to_dict() if ctx.fingerprint else None, "run": ctx.run.to_dict(),
                         "self_test": ctx.self_test, "startup_warnings": ctx.startup_warnings,
                         "dynamic_cypher_enabled": ctx.dynamic_cypher_enabled,
                         "kg_account": {"using_readonly_account": bool(ctx.adapter and ctx.adapter.using_readonly_account),
                                        "readonly_username": ctx.settings.neo4j_ro_username if (ctx.adapter and ctx.adapter.using_readonly_account) else None,
                                        "live_adapter": ctx.adapter is not None}})
    register("meta_kg_version", meta_kg_version, "KG fingerprint, run context, self-test.", "admin")

    def meta_vocabularies() -> dict:
        return envelope(_vocabularies())
    register("meta_vocabularies", meta_vocabularies, "All controlled vocabularies.", "admin")

    def meta_health() -> dict:
        return envelope({"store_schema_version": ctx.store.schema_version(), "kg_reachable": ctx.adapter is not None or ctx.reader is not None,
                         "tool_calls": ctx.tool_counters, "registered_tools": sorted(registry)})
    register("meta_health", meta_health, "Health and telemetry counters.", "admin")

    def telemetry_query_log(run_id: Optional[str] = None, all_runs: bool = False) -> dict:
        if all_runs and run_id:
            raise ValueError("pass either run_id or all_runs=true, not both")
        rid = None if all_runs else (run_id or ctx.run.run_id)
        return envelope({"summary": ctx.store.telemetry_summary(rid), "queries": ctx.store.query_telemetry(rid),
                         "tool_calls": ctx.store.tool_telemetry(rid)})
    register("telemetry_query_log", telemetry_query_log, "Neo4j query and tool-call telemetry (harness tier). Defaults to the current server run; "
             "pass a run_id for one run or all_runs=true for a cross-process summary.", "harness")

    def curation_propose_assertion(source_document: str, subject: str, relationship: str, object: str, extraction_method: str,
                                   source_location: Optional[str] = None, normalized_ids: Optional[dict] = None) -> dict:
        from ..store.models import ReviewQueueItem
        item = ctx.store.add_review_item(ReviewQueueItem(source_document=source_document, source_location=source_location, subject=subject,
                                                         relationship=relationship, object=object, normalized_ids=normalized_ids or {},
                                                         extraction_method=extraction_method, target_kg_version=ctx.run.kg_fingerprint))
        return envelope(item.model_dump(mode="json"), ["written to the server review queue only; nothing is written to Neo4j"])
    register("curation_propose_assertion", curation_propose_assertion, "Propose a KG assertion for human review (server review queue; never Neo4j).", "admin")

    # ------------------------------------------------------------------ resources & prompts
    @app.resource("cdss://vocabularies")
    def res_vocab() -> str:
        return json.dumps(_vocabularies(), indent=2)

    @app.resource("cdss://stages")
    def res_stages() -> str:
        return json.dumps({"stages": [s.value for s in WorkflowStage],
                           "legal_transitions": {k.value: sorted(v.value for v in vs) for k, vs in LEGAL_TRANSITIONS.items()},
                           "retrospective_benchmark_gates": {"treatment": "requires plan_committed",
                                                             "monitoring": "requires plan_committed with monitoring_action_refs or monitoring_gap",
                                                             "case_finalized": "requires plan_committed",
                                                             "closure": "requires case_finalized"}}, indent=2)

    @app.resource("cdss://intake-schema")
    def res_intake() -> str:
        return json.dumps(ctx.intake.describe(), indent=2)

    @app.resource("cdss://scenario-modes")
    def res_modes() -> str:
        import yaml
        return json.dumps(yaml.safe_load((ctx.config_dir / "operator_profiles.yaml").read_text()), indent=2, default=str)

    @app.resource("cdss://kg-version")
    def res_kg() -> str:
        return json.dumps({"fingerprint": ctx.fingerprint.to_dict() if ctx.fingerprint else None, "run": ctx.run.to_dict()}, indent=2, default=str)

    @app.prompt("clinical_host_instructions")
    def prompt_host() -> str:
        return HOST_INSTRUCTIONS

    @app.resource("cdss://clinical_host_instructions")
    def res_host() -> str:
        # Same text as the prompt, readable as a resource: some clients truncate server instructions and cannot invoke prompts.
        return HOST_INSTRUCTIONS

    app.registry = registry  # type: ignore[attr-defined]
    app.channel = channel    # type: ignore[attr-defined]
    return app


def _vocabularies() -> dict:
    return {"observation_status": [s.value for s in ObservationStatus],
            "result_documentation_status": [s.value for s in ResultDocumentationStatus],
            "resource_availability": [s.value for s in ResourceAvailability],
            "action_lifecycle": [s.value for s in ActionLifecycle],
            "uncertainty_state": [s.value for s in UncertaintyState],
            "workflow_stage": [s.value for s in WorkflowStage],
            "event_source": [s.value for s in EventSource],
            "observation_category": [c.value for c in ObservationCategory],
            "recommendation_status": [r.value for r in RecommendationStatus],
            "evidence_verdict": ["SUPPORTS", "WEAKENS", "CONFIRMS", "EXCLUDES", "UNCHANGED"],
            "intake_field_status": ["not_yet_asked", "unknown", "reported", "explicitly_absent", "not_documented_in_source"]}
