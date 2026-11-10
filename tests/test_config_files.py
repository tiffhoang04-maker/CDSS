from pathlib import Path

import yaml

DRAFTS = ["server.yaml", "kg_property_allowlist.yaml", "etiology_aliases.yaml", "intake_schema.yaml",
          "result_schemas.yaml", "operator_profiles.yaml", "readiness.yaml", "tool_exposure.yaml"]


def test_all_configs_load_and_carry_a_review_status(config_dir):
    for name in DRAFTS:
        data = yaml.safe_load((config_dir / name).read_text())
        st = data.get("status", "")
        assert st.startswith("approved") or st.startswith("draft"), (name, st)


def test_readiness_high_concern_not_configured_disables_gate(config_dir):
    r = yaml.safe_load((config_dir / "readiness.yaml").read_text())
    hc = r["high_concern_candidates"]
    assert hc["entries"] == [] and hc["status"].startswith("pending") and hc["treat_empty_as"] == "not_configured"
    assert r["mode"] == "advisory" and r["unconfigured_criteria_policy"] == "report_explicitly"
    crit = {c["id"]: c for c in r["criteria"]}
    assert crit["high_concern_untested"]["enabled"] is False
    assert "probability" in r["never_outputs"]


def test_scenario_modes_and_inactive_profiles(config_dir):
    p = yaml.safe_load((config_dir / "operator_profiles.yaml").read_text())
    assert set(p["profiles"]) == {"not_applicable", "trained_cmo", "untrained_crew"}
    assert p["profiles"]["not_applicable"]["active"] is True
    assert p["profiles"]["trained_cmo"]["active"] is False and p["profiles"]["untrained_crew"]["active"] is False
    assert p["scenario_modes"]["retrospective_benchmark"]["active"] is True
    assert p["scenario_modes"]["retrospective_benchmark"]["operator_profile"] == "not_applicable"
    assert "in_medkit" not in (config_dir / "operator_profiles.yaml").read_text()


def test_tool_exposure_partitions_are_disjoint(config_dir):
    t = yaml.safe_load((config_dir / "tool_exposure.yaml").read_text())["tiers"]
    seen = {}
    for tier, tools in t.items():
        for tool in tools:
            assert tool not in seen, f"{tool} in both {seen[tool]} and {tier}"
            seen[tool] = tier
    assert "encounter.events" in t["harness"] and "kg.cypher" in t["clinical_llm"]
    assert "rx.record_administration" in t["trusted_harness"]
    assert "rx.record_administration" not in t["clinical_llm"]


def test_dynamic_cypher_guards_preserved_in_server_config(config_dir):
    s = yaml.safe_load((config_dir / "server.yaml").read_text())
    dc = s["dynamic_cypher"]
    assert dc["requires_readonly_account"] is True
    assert dc["max_rows"] <= 200 and dc["timeout_s"] <= 5 and dc["max_query_chars"] <= 4000
    assert set(dc["allowed_procedures"]) <= {"db.labels", "db.relationshipTypes", "db.propertyKeys", "db.schema.nodeTypeProperties",
                                             "db.schema.relTypeProperties", "db.schema.visualization"}
    assert s["kg"]["diagnostic_edge_types_status"] == "approved"
    assert s["kg"]["confirmatory_edge_types"] == ["DIAGNOSES_AdD"] and s["kg"]["assessment_edge_types"] == ["ASSESSES_AaD"]
    assert "diagnostic_edge_types" not in s["kg"]            # the split replaces the single list; context derives the retrieval union
