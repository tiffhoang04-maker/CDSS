"""Verified schema constants for Neo4j database `integrated2`.

Every value below was observed in the live graph (kg_verification report, 2026-10-26).
They are used by the startup self-test and by the Cypher guard. They are NOT a
substitute for the live graph: the adapter self-test asserts them at startup."""
from __future__ import annotations

NODE_LABELS: frozenset[str] = frozenset({
    "Disease", "MedKit", "Phenotype", "Symptom", "Condition", "Action", "Drug",
    "MedicalSupply", "MedicalDevice", "ResourceCategory", "GapReport",
    "ClinicalUseCategory", "ProcedureOrWorkflow", "KitOrContainer",
})

REL_TYPES: frozenset[str] = frozenset({
    "PRESENTS_DpS", "HAS_ChGR", "CONTRAINDICATED_FOR", "DIAGNOSES_AdC", "RESEMBLES_DrD",
    "ISA_DiD", "INDICATED_FOR", "ASSISTSTREATMENT_MKaC", "INCLUDES_MKiMK", "TREATS_MKtC",
    "OFF_LABEL_FOR", "CONTAINS_AcA", "MAPSTO_CmD", "HAS_PHENOTYPE", "REQUIRES_RESOURCE",
    "HAS_RESOURCE_OPTION", "MAPSTO_CmS", "ASSESSES_AaP", "DIAGNOSES_AdD",
    "ASSISTSTREATMENT_AaD", "CONTAINS_MKcMK", "ASSESSES_AaD", "CAN_MANIFEST_AS_DmC",
    "ASSISTSTREATMENT_AaP", "ASSISTSTREATMENT_AaC", "REQUIRES_ONE_OF", "ASSESSES_AaC",
    "CONDITIONAL_RESOURCE",
})

# Action -> clinical target relationships, grouped by the path they represent.
ACTION_TARGET_RELS_DISEASE = ("DIAGNOSES_AdD", "ASSESSES_AaD", "ASSISTSTREATMENT_AaD")
ACTION_TARGET_RELS_CONDITION = ("DIAGNOSES_AdC", "ASSESSES_AaC", "ASSISTSTREATMENT_AaC")
ACTION_TARGET_RELS_PHENOTYPE = ("ASSESSES_AaP", "ASSISTSTREATMENT_AaP")
ACTION_TARGET_RELS = ACTION_TARGET_RELS_DISEASE + ACTION_TARGET_RELS_CONDITION + ACTION_TARGET_RELS_PHENOTYPE

# Action -> resource relationships (research-context §2). Both `option_group` and
# `condition_context` may appear on any of these except REQUIRES_RESOURCE/CONDITIONAL_RESOURCE.
RESOURCE_RELS = ("REQUIRES_RESOURCE", "REQUIRES_ONE_OF", "HAS_RESOURCE_OPTION", "CONDITIONAL_RESOURCE")

# Hierarchy / bridge relationships.
DISEASE_ISA = "ISA_DiD"                 # child -> parent
ACTION_CONTAINS = "CONTAINS_AcA"        # parent action -> child action (11 edges target MedKit; filter on :Action)
CATEGORY_INCLUDES = "INCLUDES_MKiMK"    # category -> item
KIT_CONTAINS = "CONTAINS_MKcMK"         # product -> component
DISEASE_TO_CONDITION = "CAN_MANIFEST_AS_DmC"
CONDITION_TO_DISEASE = "MAPSTO_CmD"
PHENOTYPE_RELS = ("HAS_PHENOTYPE", "PRESENTS_DpS")

# Proposed default, PENDING APPROVAL (proposal S4 / your answer 4): these edge types
# identify *relevant assessments*; they never confirm or exclude by themselves.
DIAGNOSTIC_EDGE_TYPES_PROPOSED = ("DIAGNOSES_AdD", "ASSESSES_AaD")

# Entry predicate for the 13 target etiologies (verified: exactly 13 nodes).
ETIOLOGY_PREDICATE = "d:Disease AND d.etiology_class IS NOT NULL"
UMBRELLA_INFECTIOUS_KERATITIS = "CUdisease:infectious_keratitis"
CONDITION_CORNEAL_ULCER = "ExMCcondition:139"

# Identifier namespaces -> provenance layer.
IDENTIFIER_NAMESPACES = {
    "ExMCaction": "exmc", "ExMCcondition": "exmc", "ExMCmedkit": "exmc",
    "CUAction": "enhancement", "CUResource": "enhancement", "CUdisease": "enhancement", "CUphenotype": "enhancement",
    "DOID": "ontology", "HP": "ontology", "MONDO": "ontology",
}

# Legacy ExMC relationship properties keep their original spelling.
LEGACY_REL_PROPS = ("Original", "Addl_Info")
