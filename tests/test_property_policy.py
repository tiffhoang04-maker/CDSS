from cdss.kg.property_policy import PropertyPolicy, Tier


def test_policy_loads_and_denies_unknown(config_dir):
    pol = PropertyPolicy.from_yaml(config_dir / "kg_property_allowlist.yaml")
    assert pol.status.startswith(("draft", "approved"))
    props = {"name": "Tobramycin", "in_medkit": False, "literature_treatment_context": ["Case 1 treatment"],
             "mystery_prop": 1, "resource_type": "Drug"}
    clinical = pol.filter_node_props(["MedKit", "Drug"], props, Tier.CLINICAL)
    assert set(clinical) == {"name", "resource_type"}
    prov = pol.filter_node_props(["MedKit", "Drug"], props, Tier.PROVENANCE)
    assert "in_medkit" in prov and "literature_treatment_context" not in prov and "mystery_prop" not in prov
    assert "literature_treatment_context" in pol.internal_property_names()


def test_rel_props_wildcard(config_dir):
    pol = PropertyPolicy.from_yaml(config_dir / "kg_property_allowlist.yaml")
    props = {"condition_context": "Fungal suspicion", "source_origin": "CornealUlcerBenchmark", "secret": 1}
    assert pol.filter_rel_props("REQUIRES_ONE_OF", props) == {"condition_context": "Fungal suspicion"}
    assert set(pol.filter_rel_props("REQUIRES_ONE_OF", props, Tier.PROVENANCE)) == {"condition_context", "source_origin"}
