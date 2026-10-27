from pathlib import Path

import pytest
import yaml

from cdss.kg import queries as Q
from cdss.kg.cypher_guard import (BoundedCypherExecutor, CypherGuardError, GuardPolicy, project_value,
                                  validate_query)
from cdss.kg.property_policy import PropertyPolicy

CASES = yaml.safe_load((Path(__file__).parent / "fixtures" / "cypher_cases.yaml").read_text())


def policy(config_dir) -> GuardPolicy:
    pp = PropertyPolicy.from_yaml(config_dir / "kg_property_allowlist.yaml")
    return GuardPolicy(max_rows=3, denied_property_names=pp.internal_property_names())


@pytest.mark.parametrize("q", CASES["allowed"])
def test_allowed_queries_pass(q, config_dir):
    v = validate_query(q, policy(config_dir))
    assert v.ok, v.reasons


@pytest.mark.parametrize("case", CASES["denied"], ids=[c["why"] for c in CASES["denied"]])
def test_denied_queries_rejected(case, config_dir):
    v = validate_query(case["q"], policy(config_dir))
    assert not v.ok
    assert any(case["why"].lower() in r.lower() for r in v.reasons), v.reasons


def test_all_named_queries_are_read_only(config_dir):
    # internal named queries are trusted (never LLM-facing) and may use properties() for snapshot export;
    # they must still contain no write/admin construct
    pol = GuardPolicy(denied_property_names=frozenset(), deny_untyped_maps=False)
    for name, cy in Q.NAMED_QUERIES.items():
        v = validate_query(cy, pol)
        assert v.ok, (name, v.reasons)


class FakeNode:
    def __init__(self, labels, props, eid="4:x:1"):
        self.labels = frozenset(labels); self._p = props; self.element_id = eid
    def items(self): return self._p.items()


class FakeRel:
    def __init__(self, typ, props, start, end, eid="5:x:1"):
        self.type = typ; self._p = props; self.start_node = start; self.end_node = end; self.element_id = eid
    def items(self): return self._p.items()


def test_projection_applies_allowlist_and_masking(config_dir):
    pp = PropertyPolicy.from_yaml(config_dir / "kg_property_allowlist.yaml")
    n = FakeNode(["MedKit", "Drug"], {"name": "Ciprofloxacin", "in_medkit": False,
                                      "literature_treatment_context": ["Case 1 treatment"], "resource_type": "Drug"})
    out = project_value(n, pp)
    assert out["_kind"] == "node" and set(out["properties"]) == {"name", "resource_type"}
    r = FakeRel("HAS_RESOURCE_OPTION", {"condition_context": "Case 2 treatment only", "source_origin": "x"}, n, n)
    pr = project_value(r, pp)
    assert "source_origin" not in pr["properties"]
    assert "Case 2" not in pr["properties"]["condition_context"]
    assert project_value({"a": ["Case 3 x", 1]}, pp) == {"a": ["[case-ref redacted] x", 1]}
    # bare maps are scrubbed of internal keys regardless of label context
    assert project_value({"name": "x", "literature_treatment_context": ["Case 1"], "review_status": "y"}, pp) == {"name": "x"}


def test_executor_enforces_row_cap_and_logs(config_dir):
    calls = []
    def runner(cypher, params, max_rows, timeout_s):
        calls.append((cypher, params, max_rows, timeout_s))
        recs = [{"n": i} for i in range(10)]
        return recs[:max_rows], True, "qid1"
    ex = BoundedCypherExecutor(runner, policy(config_dir), PropertyPolicy.from_yaml(config_dir / "kg_property_allowlist.yaml"))
    res = ex.execute("MATCH (n) RETURN n.identifier AS n", {"x": 1})
    assert res.truncated and res.row_count == 3 and calls[0][2] == 3 and calls[0][3] == 5.0
    with pytest.raises(CypherGuardError):
        ex.execute("MATCH (n) DELETE n")
    with pytest.raises(CypherGuardError):
        ex.execute("MATCH (n) RETURN n", {"bad-name": 1})
    assert len(calls) == 1   # denied queries never reach the runner
