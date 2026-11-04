import json
from pathlib import Path

import pytest

from cdss.kg.property_policy import PropertyPolicy
from cdss.kg.reader import FixtureKGReader
from cdss.services.aliases import AliasTable
from cdss.services.grounding import DiseaseGrounder, PhenotypeGrounder, TermIndex
from cdss.services.pathway import PathwayService
from cdss.services.resources import ResourceResolver
from cdss.services.results import ResultSchemaRegistry

FIX = Path(__file__).parent / "fixtures" / "synthetic_graph.json"


@pytest.fixture(scope="module")
def reader():
    return FixtureKGReader(json.loads(FIX.read_text()))


@pytest.fixture(scope="module")
def svc(reader):
    cfg = Path(__file__).resolve().parents[1] / "config"
    policy = PropertyPolicy.from_yaml(cfg / "kg_property_allowlist.yaml")
    res = ResourceResolver(reader, policy)
    rs = ResultSchemaRegistry.from_yaml(cfg / "result_schemas.yaml")
    return PathwayService(reader, policy, res, rs, ["DIAGNOSES_AdD", "ASSESSES_AaD"], 4, "fixture@000")


def _by_id(d):
    return {a["action_id"]: a for a in d["actions"]}


def test_pathways_are_labelled_separately(svc):
    d = svc.actions_for_targets(["CUdisease:005"])
    a = _by_id(d)
    # direct, disease-specific
    cult = a["ExMCaction:39"]
    vias = {(e["via"], e["rel_type"]) for e in cult["retrieval_explanation"]}
    assert ("direct", "DIAGNOSES_AdD") in vias and ("isa_ancestor", "ASSESSES_AaD") in vias
    assert any(e["disease_specific"] for e in cult["retrieval_explanation"])
    # phenotype + condition mediated (not disease specific)
    slit = a["ExMCaction:65"]
    svias = {e["via"] for e in slit["retrieval_explanation"]}
    assert svias == {"phenotype", "condition"} and not any(e["disease_specific"] for e in slit["retrieval_explanation"])
    # inherited from keratitis (depth 2)
    micro = a["ExMCaction:47"]
    assert micro["retrieval_explanation"][0]["via"] == "isa_ancestor" and micro["retrieval_explanation"][0]["depth"] == 2
    # treatment present, PCR absent (no edge to fungal or its ancestors/phenotypes)
    assert "CUAction:035" in a and "ExMCaction:60" not in a
    assert "assessment" in slit["workflow_stages"] and "treatment" in a["CUAction:035"]["workflow_stages"]
    # without inheritance only direct
    d2 = svc.actions_for_targets(["CUdisease:005"], include_inherited=False)
    assert all(e["via"] == "direct" for blk in d2["actions"] for e in blk["retrieval_explanation"])
    assert d2["unresolved_refs"] == []
    assert svc.actions_for_targets(["nope:1"])["unresolved_refs"] == ["nope:1"]


def test_shared_targets_and_category_expansion(svc):
    d = svc.actions_for_targets(["CUdisease:004"], expand_categories=True)
    a = _by_id(d)
    shared = {s["ref"] for s in a["CUAction:034"]["shared_with_targets"]}
    assert "CUdisease:002" in shared                      # antibiotic therapy is shared with adenoviral
    assert a["ExMCaction:39"]["is_category"] and [m["ref"] for m in a["ExMCaction:39"]["category_members"]] == ["ExMCaction:2"]
    assert a["ExMCaction:2"]["retrieval_explanation"][0]["via"] == "category_member"
    assert "ExMCmedkit:231" not in a                       # CONTAINS_AcA to a MedKit is ignored
    assert a["ExMCaction:60"]["plain_language_phrase"] and a["CUAction:034"]["plain_language_unavailable"]
    assert a["ExMCaction:60"]["result_schema"]["kg_contract"]["output_params"] == ["Normal", "Abnormal"]
    assert a["ExMCaction:39"]["result_schema"]["family"] == "microbiological_culture"


def test_resource_grouping_contexts_categories_and_provenance(svc):
    r = svc.resources.for_actions(["ExMCaction:39", "CUAction:012", "ExMCaction:34", "CUAction:035", "CUAction:034"])
    cult = r["ExMCaction:39"]
    assert set(cult.one_of) == {"culture_solid_medium"} and len(cult.one_of["culture_solid_medium"]) == 2
    sab = next(v for v in cult.one_of["culture_solid_medium"] if v.ref == "CUResource:037")
    assert sab.edge["condition_context"] == "Fungal suspicion" and sab.resource_type == "MedicalSupply" and sab.labels == ["MedKit"]
    assert sab.in_medkit is False and "not part of the original ExMC medkit" in sab.provenance_note
    assert cult.conditional[0].edge["condition_context"] == "Suspected Acanthamoeba"
    assert [v.ref for v in cult.required] == ["CUResource:011"]
    scr = r["CUAction:012"]
    assert {v.ref for v in scr.one_of["scraping_instrument"]} == {"CUResource:015", "CUResource:016"}
    tet = next(v for v in scr.required if v.ref == "ExMCmedkit:229")
    assert tet.in_medkit is True and tet.provenance_note is None and tet.edge["route_of_use"] == ["Eye"]   # pipe-capable props are always lists
    gloves = next(v for v in scr.required if v.ref == "ExMCmedkit:160")
    assert "qty_in_pack" not in gloves.properties and "location" not in gloves.properties   # provenance tier, not clinical
    ton = r["ExMCaction:34"].required[0]
    assert ton.is_category and {m["ref"] for m in ton.category_members} == {"ExMCmedkit:173", "ExMCmedkit:174"}
    assert "category_note" in ton.properties
    nat = next(v for v in r["CUAction:035"].options["ungrouped"] if v.ref == "CUResource:058")
    assert [v.ref for v in r["CUAction:035"].options["ungrouped"]] == ["ExMCmedkit:194", "CUResource:058"]   # sorted by name
    assert nat.edge["route_of_use"] == ["Topical / ophthalmic", "Ophthalmic / topical"]   # pipe split
    assert nat.literature_occurrences == [
        {"route_of_use": "Topical / ophthalmic", "formulation": None, "dose": None, "frequency": None, "duration": None, "strength_volume": None},
        {"route_of_use": "Ophthalmic / topical", "formulation": "Eye drops", "dose": None, "frequency": "Every 30 minutes", "duration": None, "strength_volume": None}]
    assert nat.literature_note and "literature_treatment_context" not in nat.properties
    assert "literature_dose" not in nat.properties           # exposed only as aligned occurrences
    tob = r["CUAction:034"].options["ungrouped"][0]
    rels = {(x["ref"], x["relationship"]) for x in tob.original_kit_relations}
    assert ("ExMCmedkit:318", "same_name_original_kit_item") in rels
    assert all("Not clinically interchangeable" in x["note"] for x in tob.original_kit_relations)


def test_no_internal_properties_leak_anywhere(svc):
    d = svc.actions_for_targets(["CUdisease:005", "CUdisease:004"], expand_categories=True)
    blob = json.dumps(d)
    for forbidden in ("literature_treatment_context", "Case 1", "review_status"):
        assert forbidden not in blob
    t = svc.treatments_for_disease("CUdisease:005")
    assert "Case 1" not in json.dumps(t)


def test_differentiating_partition(svc):
    d = svc.differentiating_actions(["CUdisease:005", "CUdisease:004", "CUdisease:001"])
    a = {r["action_id"]: r for r in d["actions"]}
    assert a["ExMCaction:39"]["covers"] == ["CUdisease:004", "CUdisease:005"] and a["ExMCaction:39"]["does_not_cover"] == ["CUdisease:001"]
    assert a["ExMCaction:60"]["partition_size"] == 1 and a["CUAction:022"]["covers"] == ["CUdisease:005"]
    assert d["no_discriminating_action_remains"] is False
    d2 = svc.differentiating_actions(["CUdisease:005", "CUdisease:004"], completed_refs={"ExMCaction:39", "ExMCaction:60", "CUAction:022"})
    assert d2["no_discriminating_action_remains"] is True
    d3 = svc.differentiating_actions(["CUdisease:010", "DOID:10439"])
    assert d3["actions"][0]["partition_size"] == 0        # autoimmune eval covers both: not discriminating


def test_treatments_contraindications_and_notes(svc):
    t = svc.treatments_for_disease("CUdisease:005")
    assert [a["action_id"] for a in t["actions"]] == ["CUAction:035"] and t["contraindications"] == "not_documented"
    opts = t["actions"][0]["resources"]["options"]["ungrouped"]
    assert {o["ref"] for o in opts} == {"CUResource:058", "ExMCmedkit:194"}
    m = svc.treatments_for_disease("DOID:10439")
    assert m["actions"] == [] and m["contraindications"][0]["drug_ref"] == "ExMCmedkit:98" and m["contraindications"][0]["via"] == "isa_ancestor"
    assert m["label_level_drug_edges"]["INDICATED_FOR"] == []  # condition-targeted INDICATED edge is not a disease edge
    ad = svc.treatments_for_disease("CUdisease:002")
    assert {s["ref"] for s in ad["actions"][0]["shared_with_targets"]} == {"CUdisease:004"}


def test_alternatives_hierarchy_condition_findings(svc):
    alt = svc.alternatives_for_action("ExMCaction:39")
    assert {a["action_id"] for a in alt["alternative_actions"]} == {"CUAction:022", "ExMCaction:60", "CUAction:012"}
    assert set(alt["one_of_resource_groups"]) == {"culture_solid_medium"}
    h = svc.disease_hierarchy("DOID:10439")
    assert [a["ref"] for a in h["ancestors"]][:2] == ["CUdisease:010", "DOID:8463"] and h["ancestors"][0]["is_target_etiology"]
    assert h["manifests_as_conditions"][0]["ref"] == "ExMCcondition:139"
    c = svc.condition_evidence("ExMCcondition:139")
    assert c["gap_reports"][0]["identifier"] == "1.01" and c["mappings"][0]["ref"] == "DOID:8463" and "roadmap_url" in c["provenance"]
    f = svc.diseases_for_findings(["HP:0031615", "D058447"])
    names = {d["disease_ref"]: d for d in f["diseases"]}
    assert set(names) == {"CUdisease:005", "CUdisease:004", "DOID:10439"}       # unrelated DOID:99999 excluded by scope
    assert names["DOID:10439"]["unmatched_findings"] == ["HP:0031615"]
    f2 = svc.diseases_for_findings(["D058447"], scope="all")
    assert "DOID:99999" in {d["disease_ref"] for d in f2["diseases"]}
    f3 = svc.diseases_for_findings(["HP:0031615"], widen="parents")
    assert {w["disease_ref"] for w in f3["widened"]} == {"CUdisease:infectious_keratitis"}
    assert svc.diseases_for_findings(["HP:9999999"])["findings_with_no_match"] == ["HP:9999999"]


def test_grounding(reader):
    cfg = Path(__file__).resolve().parents[1] / "config"
    idx = TermIndex(reader)
    dg = DiseaseGrounder(idx, AliasTable.from_yaml(cfg / "etiology_aliases.yaml"), reader)
    pg = PhenotypeGrounder(idx, reader)
    assert dg.ground("Mooren ulcer")["node"]["ref"] == "DOID:10439"
    assert dg.ground("MONDO:0033821")["node"]["ref"] == "CUdisease:005"
    amb = dg.ground("AK")
    assert amb["status"] == "ambiguous" and {c["ref"] for c in amb["candidates"]} == {"CUdisease:001", "CUdisease:002"}
    assert dg.ground("keratitis")["node"]["ref"] == "DOID:4677"        # exact KG name, not an etiology
    assert dg.ground("totally unknown disease xyz")["status"] == "unmatched"
    assert pg.ground("HP:0031615")["node"]["ref"] == "HP:0031615"
    assert pg.ground("hypopyon")["node"]["name"] == "Hypopyon"
    assert pg.ground("corneal stromal infiltrate")["node"]["ref"] == "name:corneal stromal infiltrate"
    lex = idx.resolve("stromal infiltrates of the cornea", "phenotype", threshold=0.95)
    assert lex and not lex[0].matched                                  # below threshold: candidate, not a match
    act = idx.resolve("slit-lamp examination", "action")
    assert act[0].ref == "ExMCaction:65" and act[0].matched            # canonical_name variant
    assert idx.resolve("Fungal keratitis", "action") == [] or not any(c.matched for c in idx.resolve("Fungal keratitis", "action"))


def test_grounding_embedded_names_and_head_noun_guard():
    from cdss.kg.reader import FixtureKGReader
    reader = FixtureKGReader({"nodes": [
        {"labels": ["Phenotype"], "props": {"name": "Anterior Chamber Cells", "hpo_id": "HP:0025560"}},
        {"labels": ["Phenotype"], "props": {"name": "Corneal Epithelial Edema"}},
        {"labels": ["Phenotype"], "props": {"name": "Persistent epithelial defect",
                                                   "aliases": ["persistent non-healing corneal epithelial defect"]}},
    ], "edges": []})
    idx = TermIndex(reader)

    embedded = idx.resolve("anterior chamber cells and flare", "phenotype")
    assert embedded[0].ref == "HP:0025560" and embedded[0].matched and embedded[0].match_kind == "embedded_name"
    ped = idx.resolve("bilateral persistent epithelial defect after surgery", "phenotype")
    assert ped[0].ref == "name:persistent epithelial defect" and ped[0].matched
    alias = idx.resolve("persistent non-healing corneal epithelial defect", "phenotype")
    assert alias[0].ref == "name:persistent epithelial defect" and alias[0].matched and alias[0].match_kind == "variant"
    misleading = idx.resolve("corneal epithelial defect", "phenotype")
    edema = next(c for c in misleading if c.ref == "name:corneal epithelial edema")
    assert edema.score >= 0.85 and not edema.matched


def test_result_schema_validation():
    cfg = Path(__file__).resolve().parents[1] / "config"
    rs = ResultSchemaRegistry.from_yaml(cfg / "result_schemas.yaml")
    ok = rs.validate("ExMCaction:39", {"documentation_status": "result_recorded", "verbatim_result": "No growth at 72 h",
                                        "structured": {"growth": "no_growth"}})
    assert ok.ok and ok.family == "microbiological_culture"
    bad = rs.validate("ExMCaction:39", {"documentation_status": "result_recorded", "structured": {"growth": "maybe", "colour": "x"}})
    assert not bad.ok and len(bad.reasons) == 3
    ther = rs.validate("CUAction:035", {"documentation_status": "result_recorded", "verbatim_result": "started"})
    assert not ther.ok and "no result value" in ther.reasons[0]
    proc = rs.validate("CUAction:012", {"documentation_status": "result_recorded", "verbatim_result": "scraping performed",
                                         "structured": {"specimen_obtained": "yes"}})
    assert proc.ok
    kg = rs.validate("ExMCaction:65", {"documentation_status": "result_recorded", "verbatim_result": "hypopyon 1 mm", "mapped_value": "Abnormal"},
                     {"output_params": ["Normal", "Abnormal"]})
    assert kg.ok
    kgbad = rs.validate("ExMCaction:65", {"documentation_status": "result_recorded", "verbatim_result": "x", "mapped_value": "Positive"},
                        {"output_params": ["Normal", "Abnormal"]})
    assert not kgbad.ok
    assert rs.schema_for("CUAction:999")["source"] == "none"
