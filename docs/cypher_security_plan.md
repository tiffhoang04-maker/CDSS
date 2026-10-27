# Plan for enabling user/LLM-generated read-only Cypher (next phase)

You asked for an exploratory Cypher capability for the enhanced-condition clinical LLM. It is **not** exposed yet.
This document describes the layered boundary, what exists today, and what must be true before the tool is published.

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
| 1 | Dedicated **read-only database account** (role `reader` or equivalent, scoped to `integrated2`) | Neo4j DBMS | **Required before publishing.** Not created by this code. Setup instructions in `docs/dev_setup.md`. Live enforcement test is reported *not verified* until configured. |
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

## Exposure plan
1. You create the read-only account and set `NEO4J_RO_USERNAME/PASSWORD` in `.env` (never in chat or git).
2. Run `scripts/kg_selftest.py --readonly-account` and the live tests; the "readonly account rejects writes" test must pass.
3. Review `config/kg_property_allowlist.yaml` (clinical vs provenance vs internal tiers).
4. Flip `dynamic_cypher.enabled: true` in `config/server.yaml` **and** keep `requires_readonly_account: true`;
   the server refuses to register `kg.cypher` unless the adapter is using the read-only account.
5. `kg.cypher` responses carry `provenance_tier: kg_fact`, the literal query, `query_id`, row count, `truncated`.
6. Telemetry distinguishes dynamic from named queries so benchmark reports can count both.
