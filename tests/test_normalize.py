from cdss.kg import normalize as N


def test_name_variants_apostrophes_and_possessive():
    assert "mooren's ulcer" in N.name_variants("Mooren’s Ulcer")
    assert "mooren ulcer" in N.name_variants("Mooren's ulcer")
    assert N.normalize_name("  Herpes   Simplex ") == "herpes simplex"
    assert N.name_variants(None) == []


def test_split_pipe_and_placeholders():
    assert N.split_pipe("Ophthalmic | Topical / ophthalmic") == ["Ophthalmic", "Topical / ophthalmic"]
    assert N.split_pipe(["a | b", "NULL", "c"]) == ["a", "b", "c"]
    assert N.clean_list(["Eye drops", "NULL", "nan", "Ointment"]) == ["Eye drops", None, None, "Ointment"]
    assert N.clean_scalar("nan") is None and N.clean_scalar("0.3%") == "0.3%"


def test_case_ref_masking_recursive():
    v = {"ctx": ["Treatment", "Case 1 treatment", "case #2 treatment"], "n": "Case 12 report"}
    out = N.mask_case_refs(v)
    assert out["ctx"][1] == f"{N.CASE_REF_REPLACEMENT} treatment"
    assert out["ctx"][2] == f"{N.CASE_REF_REPLACEMENT} treatment"
    assert N.CASE_REF_REPLACEMENT in out["n"]
    assert N.contains_case_ref(v) and not N.contains_case_ref(out)
    assert not N.contains_case_ref("in case of perforation")   # 'case' without a number is not a case ref


def test_provenance_from_identifier_prefix():
    assert N.provenance_layer("ExMCmedkit:318") == "exmc"
    assert N.provenance_layer("CUResource:067") == "enhancement"
    assert N.provenance_layer("DOID:10439") == "ontology"
    assert N.provenance_layer("1.01") == "unknown" and N.provenance_layer(None) == "unknown"


def test_resource_typing_and_provenance_note():
    enhanced = {"resource_type": "MedicalDevice", "in_medkit": False}
    original = {"resource_type": "Drug", "in_medkit": True}
    assert N.resource_type_of(enhanced) == "MedicalDevice"
    assert N.provenance_note(enhanced) == N.PROVENANCE_NOTE_NOT_ORIGINAL
    assert N.provenance_note(original) is None
    assert "cannot be determined" in N.provenance_note({})


def test_normalize_identifier_prefix_case():
    assert N.normalize_identifier(" doid:10439 ") == "DOID:10439"
    assert N.normalize_identifier("hp:0031615") == "HP:0031615"
    assert N.normalize_identifier("CUdisease:001") == "CUdisease:001"


def test_custom_phenotype_namespace_is_enhancement_layer():
    from cdss.kg.normalize import provenance_layer
    assert provenance_layer("CUphenotype:003") == "enhancement"
    assert provenance_layer("HP:0030953") == "ontology"
