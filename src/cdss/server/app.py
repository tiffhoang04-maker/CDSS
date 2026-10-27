"""FastMCP application: tiered tool registration, resources and prompts.

Tool names use underscores (MCP client compatibility); config/tool_exposure.yaml lists dotted
logical names. Every tool returns the envelope {ok, data, warnings, uncertainty_state, provenance, errors}."""
from __future__ import annotations

import json
import time
from functools import wraps
from typing import Any, Callable, Optional

from mcp.server.fastmcp import FastMCP

from ..kg.cypher_guard import CypherGuardError
from ..kg.schema import ACTION_TARGET_RELS, NODE_LABELS, REL_TYPES, RESOURCE_RELS
from ..store.interface import StoreError
from ..store.models import (ActionLifecycle, EventSource, ObservationStatus, ResourceAvailability,
                            ResultDocumentationStatus, UncertaintyState, WorkflowStage, LEGAL_TRANSITIONS)
from .context import AppContext

HOST_INSTRUCTIONS = """You are the clinical reasoning component of a research clinical decision support system for
corneal ulcer etiologies. The server owns state, grounding and validation; you own reasoning.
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


def envelope(data: Any = None, warnings: Optional[list[str]] = None, provenance: Optional[list[dict]] = None,
             errors: Optional[list[str]] = None, uncertainty_state: Optional[list[str]] = None) -> dict:
    return {"ok": not errors, "data": data, "warnings": warnings or [], "uncertainty_state": uncertainty_state or [],
            "provenance": provenance or [], "errors": errors or []}


def kg_prov(ctx: AppContext, extra: Optional[dict] = None) -> list[dict]:
    return [{"tier": "kg_fact", "kg_fingerprint": ctx.run.kg_fingerprint, "kg_version_label": ctx.run.kg_version_label,
             "code_version": ctx.run.code_version, **(extra or {})}]


def enc_prov(event_ids: list[str]) -> list[dict]:
    return [{"tier": "encounter_observation", "event_ids": event_ids}]


def _tool_name(dotted: str) -> str:
    return dotted.replace(".", "_")


def build_app(ctx: AppContext, tiers: tuple[str, ...] = ("clinical_llm",)) -> FastMCP:
    app = FastMCP("cdss-kg", instructions=HOST_INSTRUCTIONS)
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
            try:
                out = fn(*a, **kw)
                ctx.record_tool_call(name, t0, bool(out.get("ok", True)), None if out.get("ok", True) else "; ".join(out.get("errors", [])),
                                     sorted(kw), enc)
                return out
            except (StoreError, ValueError, KeyError, CypherGuardError) as e:
                ctx.record_tool_call(name, t0, False, f"{type(e).__name__}: {e}", sorted(kw), enc)
                return envelope(errors=[f"{type(e).__name__}: {e}"])
            except Exception as e:  # noqa: BLE001
                ctx.record_tool_call(name, t0, False, f"{type(e).__name__}: {e}", sorted(kw), enc)
                return envelope(errors=[f"internal error: {type(e).__name__}: {e}"])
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
    register("patient_create", patient_create, "Register a new patient. Only a stable id is required; fields are optional and may be "
             "raw values or {status, value} with status in not_yet_asked|unknown|reported|explicitly_absent|not_documented_in_source.", "clinical_llm")

    def patient_update(patient_id: str, fields: dict, reason: str, source: str = "operator") -> dict:
        return envelope(cl.patient_update(patient_id, fields, reason, source))
    register("patient_update", patient_update, "Append new longitudinal field values with a reason; previous values are retained.", "clinical_llm")

    def encounter_open(patient_id: str, presenting_complaint: Optional[str] = None, mode: str = "retrospective_benchmark",
                       operator_profile: str = "not_applicable") -> dict:
        return envelope(cl.encounter_open(patient_id, mode, presenting_complaint, operator_profile))
    register("encounter_open", encounter_open, "Open a new clinical episode for a patient. The presenting complaint belongs to the encounter.", "clinical_llm")

    def encounter_state(patient_id: str, encounter_id: str, sections: Optional[list[str]] = None) -> dict:
        return envelope(cl.encounter_state(patient_id, encounter_id, sections))
    register("encounter_state", encounter_state, "Derived encounter state (observations with statuses, action ledger, differential, evidence, "
             "gaps, uncertainty, stage). Optional sections filter.", "clinical_llm")

    def encounter_close(patient_id: str, encounter_id: str, closure_reason: str, source: str = "operator") -> dict:
        return envelope(cl.encounter_close(patient_id, encounter_id, closure_reason, source))
    register("encounter_close", encounter_close, "Close an encounter; no further events are accepted.", "clinical_llm")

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
        return envelope(d, w, enc_prov([r["event_id"] for r in d["recorded"]]))
    register("obs_submit", obs_submit, "Record observations (each: text, category symptom|history|exam|phenotype|other, status "
             "unknown|not_yet_assessed|reported_present|reported_absent|unable_to_obtain|not_documented_in_source, reported_by, observed_at?). "
             "Grounded to KG phenotypes/diseases when possible; unresolved items are returned. Source must be factual (operator|patient_report|harness).",
             "clinical_llm")

    def obs_submit_result(patient_id: str, encounter_id: str, action_ref: str, documentation_status: str,
                          verbatim_result: Optional[str] = None, structured: Optional[dict] = None, mapped_value: Optional[str] = None,
                          observed_at: Optional[str] = None, performed_by: Optional[str] = None, lifecycle: Optional[str] = None,
                          source: str = "operator") -> dict:
        payload = {"action_ref": action_ref, "documentation_status": documentation_status, "verbatim_result": verbatim_result,
                   "structured": structured or {}, "mapped_value": mapped_value, "observed_at": observed_at,
                   "performed_by": performed_by, "lifecycle": lifecycle}
        d = cl.submit_result(patient_id, encounter_id, payload, source)
        if not d["accepted"]:
            return envelope(d, errors=["result rejected: " + "; ".join(d["reasons"])])
        return envelope(d, provenance=enc_prov([d["event_id"]]))
    register("obs_submit_result", obs_submit_result, "Record an assessment result for a KG action. verbatim_result is preserved as given; "
             "documentation_status no_result|result_recorded|inconclusive|pending; optional structured fields per result family; "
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
                                                   "ExMCaction:", "ExMCcondition:", "ExMCmedkit:", "CUAction:", "CUResource:", "CUdisease:"],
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
                               expand_categories: bool = False, patient_id: Optional[str] = None, encounter_id: Optional[str] = None) -> dict:
        d = ctx.pathway.actions_for_targets(target_refs, rel_types, include_inherited, expand_categories, _ledger(patient_id, encounter_id))
        w = [f"unresolved target refs: {d['unresolved_refs']}"] if d["unresolved_refs"] else []
        return envelope(d, w, kg_prov(ctx))
    register("kg_actions_for_targets", kg_actions_for_targets, "Actions linked to Disease/Condition/Phenotype refs through verified relationships, each "
             "with retrieval pathway (direct|isa_ancestor|condition|phenotype), targets, evidence, grouped resources, result schema, "
             "shared_with_targets and ledger status when an encounter is given.", "clinical_llm")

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
                                  encounter_id: Optional[str] = None) -> dict:
        d = ctx.pathway.treatments_for_disease(disease_ref, include_inherited, _ledger(patient_id, encounter_id))
        direct = [a for a in d["actions"] if any(e["via"] == "direct" for e in a["retrieval_explanation"])]
        d["direct_treatment_action_count"] = len(direct)
        d["non_specific_treatment_action_count"] = len(d["actions"]) - len(direct)
        w, u = [], []
        if not direct:
            u.append("no_documented_supported_treatment")
            w.append("no_documented_supported_treatment: the KG documents no disease-specific (direct) treatment action for this "
                     "disease" + ("; the listed actions are shared considerations reached through ancestor/condition/phenotype paths"
                                  if d["actions"] else ""))
        return envelope(d, w, kg_prov(ctx), uncertainty_state=u)
    register("kg_treatments_for_disease", kg_treatments_for_disease, "KG-documented treatment considerations (ASSISTSTREATMENT_*) with resource options, "
             "shared_with_targets, label-level drug edges and contraindications (or not_documented). Retrievable under uncertainty; not a recommendation.", "clinical_llm")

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
                          source: str = "operator", resource_availability_override: Optional[dict] = None) -> dict:
        d = cl.set_action_status(patient_id, encounter_id, action_ref, status, reason, source, resource_availability_override)
        return envelope(d, provenance=enc_prov([d["event_id"]]))
    register("action_set_status", action_set_status, "Change an action's lifecycle (selected|attempted|completed|failed|inconclusive|declined|unavailable|superseded). "
             "unavailable/declined/failed require a reason and return alternatives; completion-type statuses require a factual source.", "clinical_llm")

    def dx_propose_differential(patient_id: str, encounter_id: str, candidates: list[dict]) -> dict:
        d = cl.propose_differential(patient_id, encounter_id, candidates)
        w = [f"{len(d['rejected'])} candidate(s) not grounded and not recorded"] if d["rejected"] else []
        return envelope(d, w, [{"tier": "model_inference", "event_ids": [d["event_id"]]}])
    register("dx_propose_differential", dx_propose_differential, "Record the working differential (each: disease_ref or name, rationale, rank). "
             "Ungrounded candidates are rejected. Recorded as model_inference.", "clinical_llm")

    def dx_record_evidence(patient_id: str, encounter_id: str, disease_ref: str, basis_event_ids: list[str], verdict: str,
                           rationale: Optional[str] = None) -> dict:
        d = cl.record_evidence(patient_id, encounter_id, disease_ref, basis_event_ids, verdict, rationale)
        return envelope(d, d["advisory_notes"], [{"tier": "model_inference", "event_ids": [d["event_id"]]}])
    register("dx_record_evidence", dx_record_evidence, "Record your interpretation of recorded results for a disease (SUPPORTS|WEAKENS|CONFIRMS|EXCLUDES|UNCHANGED) "
             "citing basis event ids. Returns an advisory assessment of whether the basis contains a direct-path qualifying result.", "clinical_llm")

    def workflow_transition(patient_id: str, encounter_id: str, to_stage: str, reason: Optional[str] = None, source: str = "operator") -> dict:
        d = cl.transition(patient_id, encounter_id, to_stage, reason, source)
        return envelope(d, provenance=enc_prov([d["event_id"]]))
    register("workflow_transition", workflow_transition, "Move the encounter stage (intake→assessment→differential→treatment→monitoring→follow_up→closure; "
             "escalation from any stage). Illegal transitions are rejected.", "clinical_llm")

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

    def telemetry_query_log(run_id: Optional[str] = None) -> dict:
        return envelope({"queries": ctx.store.query_telemetry(run_id or ctx.run.run_id), "tool_calls": ctx.store.tool_telemetry(run_id or ctx.run.run_id)})
    register("telemetry_query_log", telemetry_query_log, "Neo4j query and tool-call telemetry (harness tier).", "harness")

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
                           "legal_transitions": {k.value: sorted(v.value for v in vs) for k, vs in LEGAL_TRANSITIONS.items()}}, indent=2)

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

    app.registry = registry  # type: ignore[attr-defined]
    return app


def _vocabularies() -> dict:
    return {"observation_status": [s.value for s in ObservationStatus],
            "result_documentation_status": [s.value for s in ResultDocumentationStatus],
            "resource_availability": [s.value for s in ResourceAvailability],
            "action_lifecycle": [s.value for s in ActionLifecycle],
            "uncertainty_state": [s.value for s in UncertaintyState],
            "workflow_stage": [s.value for s in WorkflowStage],
            "event_source": [s.value for s in EventSource],
            "observation_category": ["symptom", "history", "exam", "phenotype", "other"],
            "evidence_verdict": ["SUPPORTS", "WEAKENS", "CONFIRMS", "EXCLUDES", "UNCHANGED"],
            "intake_field_status": ["not_yet_asked", "unknown", "reported", "explicitly_absent", "not_documented_in_source"]}
