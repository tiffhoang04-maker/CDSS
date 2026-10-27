"""Live, read-only checks against integrated2. Enabled only with CDSS_LIVE_KG_TESTS=1.
The write probe runs inside an explicit transaction that is ALWAYS rolled back."""
import os

import pytest
from neo4j import GraphDatabase, READ_ACCESS

from cdss.kg.adapter import KGAdapter
from cdss.kg.fingerprint import compute_fingerprint
from cdss.settings import load_settings
from conftest import live_kg_enabled

pytestmark = pytest.mark.live_kg
skip_live = pytest.mark.skipif(not live_kg_enabled(), reason="set CDSS_LIVE_KG_TESTS=1 to run against live Neo4j")


@pytest.fixture(scope="module")
def settings():
    return load_settings()


@skip_live
def test_connectivity_and_schema_self_test(settings):
    a = KGAdapter(settings)
    try:
        a.verify_connectivity()
        rep = a.self_test()
        assert rep.ok, rep
        assert rep.etiology_count == 13
        fp = compute_fingerprint(a)
        assert fp.node_count == rep.node_count and fp.rel_count == rep.rel_count
    finally:
        a.close()


def _write_probe(uri, auth, database):
    """Attempt a write in a READ_ACCESS transaction; return the error type name or None.
    The transaction is never committed."""
    drv = GraphDatabase.driver(uri, auth=auth)
    try:
        with drv.session(database=database, default_access_mode=READ_ACCESS) as s:
            tx = s.begin_transaction()
            try:
                tx.run("CREATE (n:__CdssWriteProbe__ {probe: true}) RETURN n").consume()
                return None
            except Exception as e:  # noqa: BLE001
                return type(e).__name__ + ": " + str(e)[:120]
            finally:
                try:
                    tx.rollback()
                except Exception:  # noqa: BLE001
                    pass
    finally:
        drv.close()


@skip_live
def test_read_access_mode_rejects_writes(settings):
    err = _write_probe(settings.neo4j_uri, (settings.neo4j_username, settings.neo4j_password), settings.neo4j_database)
    assert err is not None and ("AccessMode" in err or "read access mode" in err.lower() or "Forbidden" in err), err


@skip_live
def test_readonly_account_rejects_writes_or_unverified(settings):
    if not settings.has_readonly_account:
        pytest.skip("NOT VERIFIED: no dedicated read-only Neo4j account configured (NEO4J_RO_USERNAME/PASSWORD)")
    drv = GraphDatabase.driver(settings.neo4j_uri, auth=(settings.neo4j_ro_username, settings.neo4j_ro_password))
    try:
        with drv.session(database=settings.neo4j_database) as s:   # default (write-capable) mode on purpose
            tx = s.begin_transaction()
            try:
                tx.run("CREATE (n:__CdssWriteProbe__ {probe: true}) RETURN n").consume()
                pytest.fail("read-only account was able to run a write statement")
            except Exception as e:  # noqa: BLE001
                assert "Forbidden" in type(e).__name__ or "forbidden" in str(e).lower() or "permission" in str(e).lower(), e
            finally:
                try:
                    tx.rollback()
                except Exception:  # noqa: BLE001
                    pass
    finally:
        drv.close()


@skip_live
def test_no_probe_node_exists(settings):
    a = KGAdapter(settings)
    try:
        rows, _ = a._execute("probe_check", "MATCH (n:__CdssWriteProbe__) RETURN count(n) AS c", {})
        assert rows[0]["c"] == 0
    finally:
        a.close()


# ---------------------------------------------------------------- live retrieval pathways (read-only)

@pytest.fixture(scope="module")
def live_ctx(settings, tmp_path_factory):
    if not live_kg_enabled():
        pytest.skip("live KG tests disabled")
    from cdss.server.context import build_context
    from cdss.store.sqlite_store import SQLiteStore
    store = SQLiteStore(tmp_path_factory.mktemp("live") / "s.sqlite3", code_version="live-test")
    ctx = build_context(settings, store=store, config_dir="config")
    yield ctx
    if ctx.adapter:
        ctx.adapter.close()
    store.close()


@skip_live
def test_live_pathways_fungal_keratitis(live_ctx):
    d = live_ctx.pathway.actions_for_targets(["CUdisease:005"])
    a = {x["action_id"]: x for x in d["actions"]}
    vias = {(e["via"], e["rel_type"]) for e in a["ExMCaction:39"]["retrieval_explanation"]}
    assert ("direct", "DIAGNOSES_AdD") in vias and ("isa_ancestor", "ASSESSES_AaD") in vias
    assert {e["via"] for e in a["ExMCaction:65"]["retrieval_explanation"]} >= {"condition", "phenotype"}
    assert any(e["via"] == "isa_ancestor" and e["through_ref"] == "DOID:4677" for e in a["ExMCaction:47"]["retrieval_explanation"])
    assert "CUAction:035" in a and "treatment" in a["CUAction:035"]["workflow_stages"]
    assert "Case 1" not in str(d) and "literature_treatment_context" not in str(d)


@skip_live
def test_live_sanity_paths_from_research_context(live_ctx):
    r = live_ctx.resources.for_actions(["CUAction:012", "ExMCaction:39", "ExMCaction:34"])
    scr = r["CUAction:012"]
    assert {v.name for v in scr.one_of["scraping_instrument"]} == {"Kimura spatula", "Needle 21G"}
    cult = r["ExMCaction:39"]
    assert set(cult.one_of) == {"culture_solid_medium", "culture_liquid_medium"}
    nna = cult.conditional[0]
    assert nna.name.startswith("Non-nutrient agar") and nna.edge["condition_context"] == "Suspected Acanthamoeba"
    assert nna.labels == ["MedKit"] and nna.resource_type == "MedicalSupply" and nna.in_medkit is False and nna.provenance_note
    ton = r["ExMCaction:34"].required[0]
    assert ton.is_category and {m["name"] for m in ton.category_members} == {"Tonometer Battery", "Tonometer Tip Cover"}


@skip_live
def test_live_grounding_treatments_and_findings(live_ctx):
    g = live_ctx.disease_grounder.ground("Mooren ulcer")
    assert g["node"]["ref"] == "DOID:10439"
    assert live_ctx.disease_grounder.ground("AK")["status"] == "ambiguous"
    assert live_ctx.phenotype_grounder.ground("Hypopyon")["node"]["ref"] == "HP:0031615"
    t = live_ctx.pathway.treatments_for_disease("CUdisease:002")
    shared = {s["ref"] for a in t["actions"] for s in a["shared_with_targets"]}
    assert "DOID:0080158" in shared                     # antiviral therapy shared with HSV
    nt = live_ctx.pathway.treatments_for_disease("CUdisease:007")
    assert not any(e["via"] == "direct" for a in nt["actions"] for e in a["retrieval_explanation"])   # no disease-specific treatment
    assert {a["action_id"] for a in nt["actions"]} == {"CUAction:010"}                                 # cross-linking via Condition 139 only
    f = live_ctx.pathway.diseases_for_findings(["HP:0031615"])
    assert {d["disease_ref"] for d in f["diseases"]} == {"CUdisease:004", "CUdisease:005", "CUdisease:011"}
    tob = live_ctx.resources.for_actions(["CUAction:034"])["CUAction:034"]
    t067 = next(v for g_ in tob.options.values() for v in g_ if v.ref == "CUResource:067")
    assert any(x["ref"] == "ExMCmedkit:318" for x in t067.original_kit_relations)
