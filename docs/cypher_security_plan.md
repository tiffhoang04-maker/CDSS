# Plan for enabling user/LLM-generated read-only Cypher (next phase)

You asked for an exploratory Cypher capability for the enhanced-condition clinical LLM. **Status (2026-10-27): enabled** —
`kg_cypher` is registered when the server runs on the verified read-only account `cdss_reader`. This document describes
the layered boundary, the verification performed, and the remaining privilege-scoping recommendation.

## Threats the boundary must address
1. Graph mutation (any write, schema change, index/constraint change).
2. Reading restricted content: intra-article case labels, literature-context strings, review metadata, anything
   outside the approved clinical property set.
3. Reaching outside the clinical graph: other databases (`USE system`), procedures with side effects or file/network
   access (`apoc.*`, `dbms.*`, `LOAD CSV`, `db.index.*`), user/role listing (`SHOW`).
4. Resource exhaustion: unbounded traversals, huge result sets, long-running queries.
5. Prompt-injection via graph content: property values are data, never instructions.
6. Benchmark leakage: case files, truth keys and disclosure scripts must be unreachable from any KG tool.

## Layers (defence in depth; none is sufficient alone)
| # | Layer | Enforced by | Status |
|---|---|---|---|
| 1 | Dedicated **read-only database account** | Neo4j DBMS | **Verified 2026-10-27**: `cdss_reader` with built-in `reader` role; all real write probes rejected (`scripts/verify_readonly_account.py`). Caveat: `reader` is not scoped to `integrated2` (see §Privilege scoping below). |
| 2 | `READ_ACCESS` session mode on every connection | driver/server | implemented (`kg/adapter.py`); live test passes with current account |
| 3 | Application guard: single statement, length cap, denied clauses/keywords, procedure allow-list, denied namespaces, denied internal property names | `kg/cypher_guard.py` | implemented, fixture-tested (6 allowed, 18 denied cases) |
| 4 | Server-side timeout (`Query(timeout=…)`) and client-side row cap with `truncated` flag | adapter | implemented |
| 5 | Result projection through the **property allow-list** by label/tier, plus case-reference masking on every string | `kg/property_policy.py`, guard `project_value` | implemented, tested |
| 6 | Full logging: query text, redacted params, duration, rows, truncation, error, run/encounter id | adapter telemetry → SQLite `telemetry_query` | implemented |
| 7 | Separate process/environment: the clinical MCP runtime has no filesystem access to `cases/`, truth keys or disclosure scripts; the Floor arm has no KG tools at all | deployment + harness design | design only (harness is later) |

## Known limits of the application guard (why layer 1 is mandatory)
- Keyword detection operates on text with string literals and comments removed; obfuscation through unusual
  Unicode or future Cypher syntax could evade it. It is a filter, not a sandbox.
- Property-name denial is textual; a query can still return an entire node (`RETURN n`). That is why results are
  **projected** through the allow-list (layer 5) rather than trusting the query text.
- Timeouts and row caps bound cost but not memory on the server for pathological patterns; the DB account should
  also carry a server-side transaction timeout if the deployment allows.

## Verification record (2026-10-27)
- Dedicated account `cdss_reader` (built-in `reader` role) verified with `scripts/verify_readonly_account.py`: bounded MATCH ok;
  ten real writes (CREATE/MERGE node, CREATE relationship, SET new/existing property, REMOVE property/label, DETACH DELETE,
  CREATE INDEX, CREATE CONSTRAINT) rejected by the DBMS with `Neo.ClientError.Security.Forbidden`; no residue; counts unchanged.
- Lesson: Neo4j checks write privileges only when a write actually occurs, so no-op probes (DELETE on zero matches, REMOVE of
  an absent property) prove nothing. Probes must touch existing data inside rolled-back transactions.
- Gap found and closed before exposure: the driver's `Record.data()` flattens nodes to property dicts, which bypassed label-aware
  projection for `RETURN n`. The dynamic runner now fetches raw graph values; bare maps are additionally scrubbed of every
  INTERNAL property name; `properties()`, map projections `n{.*}` and dynamic property access `n[expr]` are denied by the guard.
- `dynamic_cypher.enabled: true` set in `config/server.yaml`; `kg_cypher` registers only while the adapter runs on the read-only account.

## Privilege scoping of `cdss_reader` (inspected 2026-10-27, not changed)
`SHOW USER cdss_reader PRIVILEGES` shows the built-in `reader` role grants `ACCESS` and `MATCH {*}` on **all graphs (`*`)**, and
the `PUBLIC` role grants `EXECUTE PROCEDURE *`, `EXECUTE FUNCTION *` and `LOAD ON ALL DATA` at the DBMS level. Observed effect:
the account can read the `neo4j` database (empty) and run `SHOW DATABASES`. Writes are blocked everywhere. Today the
application guard is the only layer denying `LOAD CSV`, `apoc.*`/`dbms.*` and non-allow-listed procedures.

Recommended least-privilege role (to be created by you; the server does not manage roles):
```cypher
CREATE ROLE cdss_reader_role IF NOT EXISTS;
GRANT ACCESS ON DATABASE integrated2 TO cdss_reader_role;
GRANT MATCH {*} ON GRAPH integrated2 TO cdss_reader_role;
GRANT SHOW INDEX ON DATABASE integrated2 TO cdss_reader_role;
GRANT SHOW CONSTRAINT ON DATABASE integrated2 TO cdss_reader_role;
DENY LOAD ON ALL DATA TO cdss_reader_role;
DENY EXECUTE PROCEDURE apoc.*, dbms.*, db.create*, db.index.* ON DBMS TO cdss_reader_role;
REVOKE ROLE reader FROM cdss_reader;
GRANT ROLE cdss_reader_role TO cdss_reader;
```
After the change, rerun `scripts/verify_readonly_account.py` and the live suite; the server needs no code change.

## Exposure plan
1. You create the read-only account and set `NEO4J_RO_USERNAME/PASSWORD` in `.env` (never in chat or git).
2. Run `scripts/kg_selftest.py --readonly-account` and the live tests; the "readonly account rejects writes" test must pass.
3. Review `config/kg_property_allowlist.yaml` (clinical vs provenance vs internal tiers).
4. Flip `dynamic_cypher.enabled: true` in `config/server.yaml` **and** keep `requires_readonly_account: true`;
   the server refuses to register `kg.cypher` unless the adapter is using the read-only account.
5. `kg.cypher` responses carry `provenance_tier: kg_fact`, the literal query, `query_id`, row count, `truncated`.
6. Telemetry distinguishes dynamic from named queries so benchmark reports can count both.
