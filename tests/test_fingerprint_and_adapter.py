from pathlib import Path

import pytest

from cdss.kg import queries as Q
from cdss.kg.adapter import InMemoryTelemetry, KGAdapter, KGReadError
from cdss.kg.fingerprint import compute_fingerprint, content_checksum, export_snapshot, fingerprint_from_counts
from cdss.settings import Settings

ROWS = {
    Q.GRAPH_COUNTS: [{"nodes": 3686, "rels": 9888}],
    Q.LABEL_COUNTS: [{"label": "Disease", "c": 2572}, {"label": "Action", "c": 147}],
    Q.REL_TYPE_COUNTS: [{"t": "ISA_DiD", "c": 379}, {"t": "ASSESSES_AaD", "c": 20}],
    Q.ETIOLOGY_NODES: [{"identifier": f"CUdisease:{i:03d}", "name": f"e{i}", "mondo_id": None, "etiology_class": "x"} for i in range(13)],
    Q.SNAPSHOT_NODES: [{"element_id": "n2", "labels": ["Disease"], "props": {"identifier": "CUdisease:002", "name": "b"}},
                       {"element_id": "n1", "labels": ["Disease"], "props": {"identifier": "CUdisease:001", "name": "a"}}],
    Q.SNAPSHOT_RELS: [{"element_id": "r1", "type": "ISA_DiD", "start_id": "n1", "end_id": "n2", "props": {}}],
}


class FakeRecord:
    def __init__(self, d): self._d = d
    def data(self): return self._d
    def keys(self): return list(self._d.keys())
    def __getitem__(self, k): return self._d[k]


class FakeSession:
    def __init__(self, rows): self.rows = rows
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def run(self, query, params):
        text = getattr(query, "text", query)
        if text not in self.rows:
            raise RuntimeError("unexpected query")
        return [FakeRecord(r) for r in self.rows[text]]


class FakeDriver:
    def __init__(self, rows): self.rows = rows; self.modes = []
    def session(self, database=None, default_access_mode=None):
        self.modes.append(default_access_mode); return FakeSession(self.rows)
    def close(self): pass
    def verify_connectivity(self): pass


@pytest.fixture
def adapter():
    tel = InMemoryTelemetry()
    return KGAdapter(Settings(max_rows=500), driver=FakeDriver(ROWS), telemetry=tel), tel


def test_adapter_uses_read_access_logs_and_caps(adapter):
    a, tel = adapter
    rows, truncated = a.run_named_capped("label_counts", max_rows=1)
    assert len(rows) == 1 and truncated
    assert all(m == "READ" for m in a._driver.modes)
    assert tel.records[-1].name == "label_counts" and tel.records[-1].truncated and tel.records[-1].error is None
    with pytest.raises(KGReadError):
        a.run_named("not_a_query")
    with pytest.raises(KGReadError):
        a._execute("bad", "MATCH (x) RETURN x", {})
    assert tel.records[-1].error is not None


def test_self_test_reports_missing_schema(adapter):
    a, _ = adapter
    rep = a.self_test()
    assert not rep.ok and "Disease" in rep.labels_present and "MedKit" in rep.labels_missing
    assert "REQUIRES_ONE_OF" in rep.rel_types_missing and rep.etiology_count == 13


def test_fingerprint_is_deterministic_and_order_independent():
    f1 = fingerprint_from_counts("v", 1, 2, {"A": 1, "B": 2}, {"X": 2})
    f2 = fingerprint_from_counts("v", 1, 2, {"B": 2, "A": 1}, {"X": 2})
    f3 = fingerprint_from_counts("v", 1, 3, {"B": 2, "A": 1}, {"X": 3})
    assert f1.counts_sha256 == f2.counts_sha256 != f3.counts_sha256 and f1.short.startswith("v@")


def test_snapshot_checksum_and_export(adapter, tmp_path):
    a, _ = adapter
    fp = compute_fingerprint(a)
    assert fp.node_count == 3686
    m = export_snapshot(a, tmp_path / "snap", fp)
    assert m.node_count == 2 and m.rel_count == 1 and (tmp_path / "snap" / "manifest.json").exists()
    lines = (tmp_path / "snap" / "nodes.jsonl").read_text().splitlines()
    assert '"CUdisease:001"' in lines[0]   # sorted deterministically regardless of query order
    nodes, rels = ROWS[Q.SNAPSHOT_NODES], ROWS[Q.SNAPSHOT_RELS]
    assert content_checksum(nodes, rels) == content_checksum(list(reversed(nodes)), rels) == m.content_sha256
    assert content_checksum(nodes, []) != m.content_sha256


# ---------------------------------------------------------------- query-id correlation under concurrency

import threading
import time as _time

from cdss.kg.cypher_guard import BoundedCypherExecutor, GuardPolicy
from cdss.kg.property_policy import PropertyPolicy


class SlowFakeSession(FakeSession):
    def run(self, query, params):
        _time.sleep(0.02)                       # force overlap between threads
        text = getattr(query, "text", query)
        n = int(params.get("n", 1))
        return [FakeRecord({"n": n, "i": i}) for i in range(n)]


class SlowFakeDriver(FakeDriver):
    def session(self, database=None, default_access_mode=None):
        self.modes.append(default_access_mode); return SlowFakeSession(self.rows)


def test_execute_with_id_returns_exact_id_under_concurrency(tmp_path):
    from cdss.store.sqlite_store import SQLiteStore
    store = SQLiteStore(tmp_path / "t.sqlite3")           # real SQLite telemetry sink
    a = KGAdapter(Settings(max_rows=500), driver=SlowFakeDriver({}), telemetry=store, run_id="run-x")
    results = {}

    def worker(k):
        r = a.execute_with_id("dyn", "RETURN $n", {"n": k}, max_rows=500, raw=True)
        results[k] = r

    threads = [threading.Thread(target=worker, args=(k,)) for k in range(1, 9)]
    [t.start() for t in threads]; [t.join() for t in threads]
    ids = [r.query_id for r in results.values()]
    assert len(set(ids)) == 8 and all(ids)
    log = {q["query_id"]: q for q in store.query_telemetry("run-x")}
    for k, r in results.items():
        assert r.query_id in log and log[r.query_id]["rows"] == k == len(r.rows)   # each result matches its own row
    store.close()


def test_bounded_executor_propagates_adapter_query_id(tmp_path, config_dir):
    a = KGAdapter(Settings(max_rows=500), driver=SlowFakeDriver({}), telemetry=InMemoryTelemetry())

    def runner(cypher, params, max_rows, timeout_s):
        r = a.execute_with_id("dynamic_cypher", cypher, params, max_rows=max_rows, raw=True, timeout_s=timeout_s)
        return r.rows, r.truncated, r.query_id

    ex = BoundedCypherExecutor(runner, GuardPolicy(max_rows=50), PropertyPolicy.from_yaml(config_dir / "kg_property_allowlist.yaml"))
    out = {}

    def worker(k):
        out[k] = ex.execute("MATCH (x) RETURN $n AS n", {"n": k})

    threads = [threading.Thread(target=worker, args=(k,)) for k in range(1, 7)]
    [t.start() for t in threads]; [t.join() for t in threads]
    recs = {r.query_id: r for r in a.telemetry.records}
    assert len({o.query_id for o in out.values()}) == 6
    for k, o in out.items():
        assert o.query_id in recs and recs[o.query_id].rows == k == o.row_count
    assert a.timeout_s == 10.0                              # per-call timeout does not mutate the shared adapter
