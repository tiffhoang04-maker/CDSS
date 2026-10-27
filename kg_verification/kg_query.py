"""Read-only helper: run Cypher against the integrated2 DB and print JSON.
Usage: python3 -I kg_query.py "<cypher>" [param_json]
Uses READ access mode; the server will reject any write."""
import sys, json, os
from pathlib import Path
from neo4j import GraphDatabase, READ_ACCESS

env = {}
for line in Path(__file__).resolve().parents[1].joinpath("cdss_mcp_server/.env").read_text().splitlines():
    if "=" in line and not line.strip().startswith("#"):
        k, v = line.split("=", 1)
        env[k.strip()] = v.split("#", 1)[0].strip()

def run(cypher, params=None):
    drv = GraphDatabase.driver(env["NEO4J_URI"], auth=(env["NEO4J_USERNAME"], env["NEO4J_PASSWORD"]))
    with drv.session(database=env["NEO4J_DATABASE"], default_access_mode=READ_ACCESS) as s:
        return [r.data() for r in s.run(cypher, params or {})]

if __name__ == "__main__":
    params = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    for row in run(sys.argv[1], params):
        print(json.dumps(row, default=str, ensure_ascii=False))
