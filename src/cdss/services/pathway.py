"""Pathway retrieval: actions for targets along four labelled paths, structural
differentiation, treatments, alternatives, hierarchy, condition evidence, findings→diseases."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from ..kg.normalize import mask_case_refs
from ..kg.property_policy import PropertyPolicy, Tier
from ..kg.reader import Edge, KGReader, NodeRec
from ..kg.schema import (ACTION_TARGET_RELS, ACTION_TARGET_RELS_CONDITION, ACTION_TARGET_RELS_DISEASE,
                         ACTION_TARGET_RELS_PHENOTYPE)
from .resources import ResourceGroups, ResourceResolver
from .results import ResultSchemaRegistry

TREATMENT_RELS = ("ASSISTSTREATMENT_AaD", "ASSISTSTREATMENT_AaC", "ASSISTSTREATMENT_AaP")
STAGE_BY_REL = {"ASSESSES": "assessment", "DIAGNOSES": "differential", "ASSISTSTREATMENT": "treatment"}


@dataclass
class ExpandedTarget:
    node: NodeRec
    via: str                 # direct | isa_ancestor | condition | phenotype
    requested_ref: str
    depth: int = 0
    link_rel: Optional[str] = None


@dataclass
class ActionBlock:
    action_id: str
    name: str
    canonical_name: Optional[str]
    clinical_purpose: str
    workflow_stages: list[str]
    targets: list[dict]
    retrieval_explanation: list[dict]
    supporting_evidence: list[dict]
    source_provenance: dict
    properties: dict
    resources: dict
    contraindications: str = "not_documented"
    shared_with_targets: list[dict] = field(default_factory=list)
    plain_language_phrase: Optional[str] = None
    plain_language_unavailable: bool = False
    result_schema: dict = field(default_factory=dict)
    category_members: list[dict] = field(default_factory=list)
    lifecycle_status: Optional[str] = None
    result_documentation_status: Optional[str] = None
    is_category: bool = False

    def to_dict(self) -> dict:
        return self.__dict__.copy()


class PathwayService:
    def __init__(self, reader: KGReader, policy: PropertyPolicy, resources: ResourceResolver,
                 result_schemas: ResultSchemaRegistry, diagnostic_edge_types: Iterable[str],
                 isa_max_depth: int = 4, kg_fingerprint: Optional[str] = None,
                 condition_ulcer_ref: str = "ExMCcondition:139") -> None:
        self.reader, self.policy, self.resources, self.result_schemas = reader, policy, resources, result_schemas
        self.diagnostic_edge_types = list(diagnostic_edge_types)
        self.isa_max_depth = isa_max_depth
        self.kg_fingerprint = kg_fingerprint
        self.condition_ulcer_ref = condition_ulcer_ref

    # ----------------------------------------------------------------- expansion
    def expand_targets(self, requested_refs: list[str], include_inherited: bool = True) -> tuple[list[ExpandedTarget], list[str]]:
        nodes = self.reader.get_nodes(requested_refs)
        unresolved = [r for r in requested_refs if r not in nodes]
        out: list[ExpandedTarget] = []
        seen: set[tuple[str, str]] = set()

        def add(t: ExpandedTarget):
            key = (t.node.ref, t.via)
            if key not in seen:
                seen.add(key); out.append(t)

        for req in requested_refs:
            n = nodes.get(req)
            if n is None:
                continue
            add(ExpandedTarget(n, "direct", req))
            if not include_inherited:
                continue
            if "Disease" in n.labels:
                for anc, depth in self.reader.ancestors(n.ref, self.isa_max_depth):
                    add(ExpandedTarget(anc, "isa_ancestor", req, depth, "ISA_DiD"))
                for c in self.reader.conditions_of(n.ref):
                    add(ExpandedTarget(c, "condition", req, 1, "CAN_MANIFEST_AS_DmC"))
            if "Disease" in n.labels or "Condition" in n.labels:
                for e in self.reader.phenotypes_of(n.ref):
                    add(ExpandedTarget(e.dst, "phenotype", req, 1, e.rel_type))
        return out, unresolved

    # ----------------------------------------------------------------- blocks
    def _stages(self, props: dict, rel_types: set[str]) -> list[str]:
        stages = []
        if props.get("early_action"):
            stages.append("assessment")
        if props.get("is_monitoring") or props.get("general_monitor"):
            stages.append("monitoring")
        for rt in sorted(rel_types):
            for k, v in STAGE_BY_REL.items():
                if rt.startswith(k) and v not in stages:
                    stages.append(v)
        return stages or ["unspecified"]

    def _build_blocks(self, edges: list[Edge], expanded: dict[str, list[ExpandedTarget]],
                      requested_refs: list[str], ledger: Optional[dict] = None, with_shared: bool = True) -> list[ActionBlock]:
        by_action: dict[str, list[tuple[Edge, ExpandedTarget]]] = {}
        for e in edges:
            for t in expanded.get(e.dst.ref, []):
                by_action.setdefault(e.src.ref, []).append((e, t))
        action_refs = sorted(by_action)
        if not action_refs:
            return []
        res_groups = self.resources.for_actions(action_refs)
        members = self.reader.contains_members(action_refs)
        shared_edges = self.reader.action_targets(action_refs, list(ACTION_TARGET_RELS)) if with_shared else []
        blocks: list[ActionBlock] = []
        for aref in action_refs:
            hits = by_action[aref]
            anode = hits[0][0].src
            props = self.policy.filter_node_props(anode.labels, anode.props, Tier.CLINICAL)
            prov = self.policy.filter_node_props(anode.labels, anode.props, Tier.PROVENANCE)
            rel_types = {e.rel_type for e, _ in hits}
            targets, expl, evidence = [], [], []
            seen_t = set()
            for e, t in sorted(hits, key=lambda h: (h[1].via != "direct", h[1].depth, h[0].rel_type, h[0].dst.name)):
                key = (e.dst.ref, e.rel_type, t.via)
                if key in seen_t:
                    continue
                seen_t.add(key)
                targets.append({"ref": e.dst.ref, "name": e.dst.name, "labels": e.dst.labels, "rel_type": e.rel_type,
                                "direction": "action_to_target", "via": t.via, "requested_ref": t.requested_ref})
                expl.append({"via": t.via, "requested_ref": t.requested_ref, "through_ref": e.dst.ref,
                             "through_name": e.dst.name, "rel_type": e.rel_type, "depth": t.depth,
                             "link_rel": t.link_rel,
                             "disease_specific": t.via == "direct" and "Disease" in e.dst.labels})
                ev = self.policy.filter_rel_props(e.rel_type, e.props, Tier.CLINICAL)
                if ev:
                    evidence.append({"rel_type": e.rel_type, "target_ref": e.dst.ref, **mask_case_refs(ev)})
            phrase = anode.props.get("phrase")
            purpose = phrase or next((ev.get("Original") for ev in evidence if ev.get("Original")), None) or "not_documented"
            shared = []
            req = set(requested_refs) | {t.node.ref for ts in expanded.values() for t in ts}
            for se in shared_edges:
                if se.src.ref == aref and se.dst.ref not in req:
                    shared.append({"ref": se.dst.ref, "name": se.dst.name, "labels": se.dst.labels, "rel_type": se.rel_type})
            ledger_entry = (ledger or {}).get(aref) or {}
            blk = ActionBlock(
                action_id=aref, name=anode.name, canonical_name=anode.props.get("canonical_name"),
                clinical_purpose=mask_case_refs(purpose), workflow_stages=self._stages(anode.props, rel_types),
                targets=targets, retrieval_explanation=expl, supporting_evidence=evidence,
                source_provenance={"tier": "kg_fact", "kg_fingerprint": self.kg_fingerprint,
                                   "layer": "enhancement" if str(aref).startswith("CU") else "exmc", **prov},
                properties=mask_case_refs(props), resources=res_groups.get(aref, ResourceGroups()).to_dict(),
                shared_with_targets=sorted(shared, key=lambda d: (d["rel_type"], d["name"])),
                plain_language_phrase=phrase, plain_language_unavailable=phrase is None,
                result_schema=self.result_schemas.schema_for(aref, anode.props),
                category_members=[{"ref": m.dst.ref, "name": m.dst.name} for m in members if m.src.ref == aref],
                lifecycle_status=ledger_entry.get("lifecycle"),
                result_documentation_status=ledger_entry.get("result_documentation_status"),
                is_category=bool(anode.props.get("is_category")),
            )
            blocks.append(blk)
        return blocks

    def actions_for_targets(self, target_refs: list[str], rel_types: Optional[list[str]] = None,
                            include_inherited: bool = True, expand_categories: bool = False,
                            ledger: Optional[dict] = None) -> dict:
        rels = list(rel_types) if rel_types else list(ACTION_TARGET_RELS)
        bad = [r for r in rels if r not in ACTION_TARGET_RELS]
        if bad:
            raise ValueError(f"unsupported relationship types: {bad}; allowed: {list(ACTION_TARGET_RELS)}")
        expanded, unresolved = self.expand_targets(target_refs, include_inherited)
        exp_by_ref: dict[str, list[ExpandedTarget]] = {}
        for t in expanded:
            exp_by_ref.setdefault(t.node.ref, []).append(t)
        edges = self.reader.actions_targeting(list(exp_by_ref), rels)
        blocks = self._build_blocks(edges, exp_by_ref, target_refs, ledger)
        if expand_categories and blocks:
            parents = [b.action_id for b in blocks if b.category_members]
            member_edges = self.reader.contains_members(parents)
            existing = {b.action_id for b in blocks}
            extra_nodes = {m.dst.ref: m for m in member_edges if m.dst.ref not in existing}
            for ref, m in sorted(extra_nodes.items()):
                props = self.policy.filter_node_props(m.dst.labels, m.dst.props, Tier.CLINICAL)
                blocks.append(ActionBlock(
                    action_id=ref, name=m.dst.name, canonical_name=m.dst.props.get("canonical_name"),
                    clinical_purpose=m.dst.props.get("phrase") or "not_documented", workflow_stages=self._stages(m.dst.props, set()),
                    targets=[], retrieval_explanation=[{"via": "category_member", "requested_ref": None, "through_ref": m.src.ref,
                                                        "through_name": m.src.name, "rel_type": "CONTAINS_AcA", "depth": 1,
                                                        "link_rel": "CONTAINS_AcA", "disease_specific": False}],
                    supporting_evidence=[], source_provenance={"tier": "kg_fact", "kg_fingerprint": self.kg_fingerprint},
                    properties=mask_case_refs(props), resources=ResourceGroups().to_dict(),
                    plain_language_phrase=m.dst.props.get("phrase"), plain_language_unavailable=m.dst.props.get("phrase") is None,
                    result_schema=self.result_schemas.schema_for(ref, m.dst.props)))
        return {"actions": [b.to_dict() for b in blocks], "unresolved_refs": unresolved,
                "expanded_targets": [{"ref": t.node.ref, "name": t.node.name, "via": t.via, "requested_ref": t.requested_ref,
                                      "depth": t.depth} for t in expanded],
                "rel_types": rels, "include_inherited": include_inherited, "expand_categories": expand_categories,
                "path_semantics": {"direct": "edge on the requested node (disease-specific when the node is a Disease)",
                                   "isa_ancestor": "inherited from an ISA_DiD ancestor; not specific to the requested disease",
                                   "condition": "shared through a Condition bridge (CAN_MANIFEST_AS_DmC); not specific",
                                   "phenotype": "mediated by a phenotype/symptom of the requested node; not specific",
                                   "category_member": "child of a retrieved category action (CONTAINS_AcA)"}}

    # ----------------------------------------------------------------- differentiation
    def differentiating_actions(self, candidate_refs: list[str], completed_refs: Optional[set[str]] = None,
                                include_inherited: bool = False) -> dict:
        completed_refs = completed_refs or set()
        nodes = self.reader.get_nodes(candidate_refs)
        unresolved = [r for r in candidate_refs if r not in nodes]
        cands = [r for r in candidate_refs if r in nodes]
        coverage: dict[str, dict] = {}
        edges = self.reader.actions_targeting(cands, self.diagnostic_edge_types)
        for e in edges:
            c = coverage.setdefault(e.src.ref, {"action_id": e.src.ref, "name": e.src.name, "covers": {}, "via": "direct"})
            c["covers"].setdefault(e.dst.ref, set()).add(e.rel_type)
        if include_inherited:
            for ref in cands:
                for anc, depth in self.reader.ancestors(ref, self.isa_max_depth):
                    for e in self.reader.actions_targeting([anc.ref], self.diagnostic_edge_types):
                        c = coverage.setdefault(e.src.ref, {"action_id": e.src.ref, "name": e.src.name, "covers": {}, "via": "isa_ancestor"})
                        c["covers"].setdefault(ref, set()).add(f"{e.rel_type} via {anc.ref}")
        rows = []
        for aref, c in sorted(coverage.items()):
            covers = sorted(c["covers"])
            does_not = [r for r in cands if r not in c["covers"]]
            rows.append({"action_id": aref, "name": c["name"], "covers": covers, "does_not_cover": does_not,
                         "rel_types": {k: sorted(v) for k, v in c["covers"].items()},
                         "partition_size": min(len(covers), len(does_not)), "completed": aref in completed_refs,
                         "via": c["via"]})
        remaining = [r for r in rows if not r["completed"] and r["partition_size"] > 0]
        return {"candidates": cands, "unresolved_refs": unresolved, "actions": rows,
                "no_discriminating_action_remains": len(remaining) == 0,
                "note": "structural partition only: which candidates each action has a diagnostic edge to. "
                        "No sensitivity/specificity exists in the KG; a missing edge is not evidence against a disease.",
                "diagnostic_edge_types": self.diagnostic_edge_types}

    # ----------------------------------------------------------------- treatments
    def treatments_for_disease(self, disease_ref: str, include_inherited: bool = True, ledger: Optional[dict] = None) -> dict:
        res = self.actions_for_targets([disease_ref], list(TREATMENT_RELS), include_inherited, False, ledger)
        node = self.reader.get_nodes([disease_ref]).get(disease_ref)
        refs = [disease_ref] + ([a.ref for a, _ in self.reader.ancestors(disease_ref, self.isa_max_depth)] if include_inherited and node else [])
        drug_edges = self.reader.drug_edges_to(refs)
        label_level = {"INDICATED_FOR": [], "OFF_LABEL_FOR": [], "CONTRAINDICATED_FOR": []}
        for e in drug_edges:
            label_level[e.rel_type].append({"drug_ref": e.src.ref, "drug_name": e.src.name, "target_ref": e.dst.ref,
                                            "target_name": e.dst.name, "via": "direct" if e.dst.ref == disease_ref else "isa_ancestor",
                                            "in_medkit": e.src.props.get("in_medkit"), "source": e.props.get("source")})
        contra = label_level["CONTRAINDICATED_FOR"]
        return {**res, "disease_ref": disease_ref, "disease_name": node.name if node else None,
                "contraindications": contra if contra else "not_documented",
                "label_level_drug_edges": {k: v for k, v in label_level.items() if k != "CONTRAINDICATED_FOR"},
                "notes": ["Treatment actions are KG-documented considerations, retrievable under uncertainty; "
                          "they are not recommendations, authorizations or outcomes.",
                          "shared_with_targets lists other diseases/conditions/phenotypes the same action is linked to; "
                          "option lists of shared actions are not etiology-specific unless condition_context says so.",
                          "label_level_drug_edges come from PrimeKG drug labels (INDICATED_FOR/OFF_LABEL_FOR); they are "
                          "distinct from the enhancement's treatment-option edges."]}

    # ----------------------------------------------------------------- alternatives
    def alternatives_for_action(self, action_ref: str) -> dict:
        node = self.reader.get_nodes([action_ref]).get(action_ref)
        if node is None:
            return {"action_ref": action_ref, "unresolved": True}
        my_edges = self.reader.action_targets([action_ref], list(ACTION_TARGET_RELS))
        alts: dict[str, dict] = {}
        for e in my_edges:
            for o in self.reader.actions_targeting([e.dst.ref], [e.rel_type]):
                if o.src.ref != action_ref:
                    a = alts.setdefault(o.src.ref, {"action_id": o.src.ref, "name": o.src.name, "shared_targets": []})
                    a["shared_targets"].append({"ref": e.dst.ref, "name": e.dst.name, "rel_type": e.rel_type})
        groups = self.resources.for_actions([action_ref]).get(action_ref, ResourceGroups())
        return {"action_ref": action_ref, "name": node.name,
                "alternative_actions": sorted(alts.values(), key=lambda a: a["name"]),
                "one_of_resource_groups": {g: [r.to_dict() for r in rs] for g, rs in groups.one_of.items()},
                "option_resource_groups": {g: [r.to_dict() for r in rs] for g, rs in groups.options.items()},
                "note": "alternatives share the same target and relationship type; this is structural, not evidence of equivalence"}

    # ----------------------------------------------------------------- hierarchy / condition
    def disease_hierarchy(self, ref: str) -> dict:
        node = self.reader.get_nodes([ref]).get(ref)
        if node is None:
            return {"ref": ref, "unresolved": True}
        return {"ref": ref, "name": node.name, "identifier": node.identifier, "mondo_id": node.props.get("mondo_id"),
                "etiology_class": node.props.get("etiology_class"),
                "ancestors": [{"ref": a.ref, "name": a.name, "depth": d, "etiology_class": a.props.get("etiology_class"),
                               "is_target_etiology": bool(a.props.get("etiology_class"))} for a, d in self.reader.ancestors(ref, self.isa_max_depth)],
                "children": [{"ref": c.ref, "name": c.name, "etiology_class": c.props.get("etiology_class")} for c in self.reader.children(ref)],
                "manifests_as_conditions": [{"ref": c.ref, "name": c.name} for c in self.reader.conditions_of(ref)],
                "phenotypes": [{"ref": e.dst.ref, "name": e.dst.name, "rel_type": e.rel_type,
                                "clinical_type": e.dst.props.get("clinical_type")} for e in self.reader.phenotypes_of(ref)],
                "note": "Infectious keratitis (CUdisease:infectious_keratitis) is a hierarchy node, not a target etiology."}

    def condition_evidence(self, ref: str) -> dict:
        node = self.reader.get_nodes([ref]).get(ref)
        if node is None or "Condition" not in node.labels:
            return {"ref": ref, "unresolved": True}
        props = self.policy.filter_node_props(node.labels, node.props, Tier.CLINICAL)
        prov = self.policy.filter_node_props(node.labels, node.props, Tier.PROVENANCE)
        return {"ref": ref, "name": node.name, "properties": props, "provenance": prov,
                "gap_reports": [{"identifier": g.identifier, "name": g.name} for g in self.reader.gap_reports(ref)],
                "mappings": [{"rel_type": e.rel_type, "ref": e.dst.ref, "name": e.dst.name} for e in self.reader.condition_mappings(ref)]}

    # ----------------------------------------------------------------- findings -> diseases
    def diseases_for_findings(self, finding_refs: list[str], scope: str = "etiology_set", widen: str = "none") -> dict:
        scope_refs = None
        if scope == "etiology_set":
            scope_refs = [n.ref for n in self.reader.etiologies()] + ["CUdisease:infectious_keratitis", "DOID:4677", "DOID:8463"]
        edges = self.reader.diseases_for_phenotypes(finding_refs, scope_refs)
        per: dict[str, dict] = {}
        matched_findings: set[str] = set()
        for e in edges:
            d = per.setdefault(e.src.ref, {"disease_ref": e.src.ref, "name": e.src.name, "etiology_class": e.src.props.get("etiology_class"),
                                           "matched_findings": [], "unmatched_findings": [], "via": "direct"})
            d["matched_findings"].append({"finding_ref": e.dst.ref, "name": e.dst.name, "rel_type": e.rel_type})
            matched_findings.add(e.dst.ref)
        requested = set(finding_refs)
        for d in per.values():
            have = {m["finding_ref"] for m in d["matched_findings"]}
            d["unmatched_findings"] = sorted(requested - have)
        widened = []
        if widen in ("parents", "children") and per:
            for ref in list(per):
                rel = self.reader.ancestors(ref, 1) if widen == "parents" else [(c, 1) for c in self.reader.children(ref)]
                for n, _ in rel:
                    if n.ref not in per:
                        widened.append({"disease_ref": n.ref, "name": n.name, "etiology_class": n.props.get("etiology_class"),
                                        "via": f"isa_{widen}_of", "of": ref})
        for ref, d in per.items():
            d["matched_count"] = len(d["matched_findings"])
            d["total_phenotype_edges"] = len(self.reader.phenotypes_of(ref))
        return {"findings": finding_refs, "findings_with_no_match": sorted(requested - matched_findings),
                "diseases": sorted(per.values(), key=lambda d: d["name"]),          # by name: no implied ranking
                "widened": widened, "scope": scope, "widen": widen,
                "note": "diseases are listed alphabetically. matched_count and total_phenotype_edges are structural; a high count reflects "
                        "curation density of that disease in the KG, not likelihood. Rank candidates on the recorded findings, not on these counts"}
