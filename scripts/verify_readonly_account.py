#!/usr/bin/env python3
"""Verify the dedicated read-only Neo4j account (NEO4J_RO_USERNAME / NEO4J_RO_PASSWORD from .env).

Checks, in order:
  1. connect to the configured database with the read-only account
  2. run a bounded MATCH
  3. attempt CREATE, MERGE, SET, DELETE, REMOVE, CREATE INDEX, CREATE CONSTRAINT in explicit transactions
     that are ALWAYS rolled back; each must be rejected by the DBMS (Forbidden / permission)
  4. confirm no write-probe node exists (with the admin account, read-only session)
Never prints credentials. Exit 0 only if every check passes."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from neo4j import GraphDatabase, READ_ACCESS  # noqa: E402

from cdss.settings import load_settings  # noqa: E402

# Every probe performs a REAL write against existing data (Neo4j checks write privileges only when a write
# actually occurs; no-op writes such as DELETE on zero matches are not a test). Each runs in an explicit
# transaction that is always rolled back, so even an accepted write would leave no trace.
WRITE_PROBES = {
    "CREATE node (new label)": "CREATE (n:__CdssWriteProbe__ {probe: true}) RETURN n",
    "MERGE node (new label)": "MERGE (n:__CdssWriteProbe__ {probe: true}) RETURN n",
    "CREATE relationship (new type)": "MATCH (a:Disease) WITH a LIMIT 1 MATCH (b:Disease) WHERE b <> a WITH a, b LIMIT 1 CREATE (a)-[r:__CDSS_PROBE__]->(b) RETURN r",
    "SET new property": "MATCH (n:Disease) WITH n LIMIT 1 SET n.__cdss_probe__ = true RETURN n",
    "SET existing property": "MATCH (n:Disease) WITH n LIMIT 1 SET n.name = n.name RETURN n",
    "REMOVE existing property": "MATCH (n:Disease) WHERE n.mondo_id IS NOT NULL WITH n LIMIT 1 REMOVE n.mondo_id RETURN n",
    "REMOVE label": "MATCH (n:Disease) WITH n LIMIT 1 REMOVE n:Disease RETURN n",
    "DETACH DELETE existing node": "MATCH (n:Disease) WITH n LIMIT 1 DETACH DELETE n",
    "CREATE INDEX": "CREATE INDEX __cdss_probe_idx__ IF NOT EXISTS FOR (n:__CdssWriteProbe__) ON (n.probe)",
    "CREATE CONSTRAINT": "CREATE CONSTRAINT __cdss_probe_c__ IF NOT EXISTS FOR (n:__CdssWriteProbe__) REQUIRE n.probe IS UNIQUE",
}


def main() -> int:
    s = load_settings()
    report: dict = {"account": s.neo4j_ro_username, "database": s.neo4j_database, "checks": {}}
    if not s.has_readonly_account:
        report["result"] = "NOT CONFIGURED: NEO4J_RO_USERNAME/NEO4J_RO_PASSWORD missing"
        print(json.dumps(report, indent=2))
        return 2
    drv = GraphDatabase.driver(s.neo4j_uri, auth=(s.neo4j_ro_username, s.neo4j_ro_password))
    ok = True
    try:
        drv.verify_connectivity()
        report["checks"]["connect"] = "ok"
        with drv.session(database=s.neo4j_database) as sess:
            rows = sess.run("MATCH (d:Disease) WHERE d.etiology_class IS NOT NULL RETURN d.name AS n ORDER BY n LIMIT 3").data()
            report["checks"]["bounded_match"] = {"ok": len(rows) == 3, "rows": rows}
            ok &= len(rows) == 3
            for label, cy in WRITE_PROBES.items():
                tx = sess.begin_transaction()
                try:
                    tx.run(cy).consume()
                    report["checks"][label] = {"rejected": False, "detail": "WRITE WAS ACCEPTED (rolled back)"}
                    ok = False
                except Exception as e:  # noqa: BLE001
                    name = type(e).__name__
                    rejected = "Forbidden" in name or "forbidden" in str(e).lower() or "permission" in str(e).lower() \
                        or "not allowed" in str(e).lower() or "AccessMode" in name or "Security" in name
                    report["checks"][label] = {"rejected": rejected, "error_type": name, "detail": str(e).splitlines()[0][:140]}
                    ok &= rejected
                finally:
                    try:
                        tx.rollback()
                    except Exception:  # noqa: BLE001
                        pass
    except Exception as e:  # noqa: BLE001
        report["checks"]["connect"] = f"FAILED {type(e).__name__}: {str(e)[:160]}"
        ok = False
    finally:
        drv.close()
    # residue check with the primary account, read-only session
    adm = GraphDatabase.driver(s.neo4j_uri, auth=(s.neo4j_username, s.neo4j_password))
    try:
        with adm.session(database=s.neo4j_database, default_access_mode=READ_ACCESS) as sess:
            c = sess.run("MATCH (n:__CdssWriteProbe__) RETURN count(n) AS c").single()["c"]
            p = sess.run("MATCH (n) WHERE n.__cdss_probe__ IS NOT NULL RETURN count(n) AS c").single()["c"]
            counts = sess.run("MATCH (n) WITH count(n) AS nodes MATCH ()-[r]->() RETURN nodes, count(r) AS rels").single()
            rt = sess.run("MATCH ()-[r:__CDSS_PROBE__]->() RETURN count(r) AS c").single()["c"]
            report["checks"]["no_probe_residue"] = {"ok": c == 0 and p == 0 and rt == 0, "probe_nodes": c, "probe_props": p,
                                                    "probe_rels": rt, "nodes": counts["nodes"], "rels": counts["rels"]}
            ok &= (c == 0 and p == 0 and rt == 0)
    finally:
        adm.close()
    report["result"] = "PASS" if ok else "FAIL"
    print(json.dumps(report, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
