# Developer setup (Step 5 implementation state)

```bash
# from repo root, using the existing virtualenv
.venv/bin/python -m pip install -e ".[dev]"      # or: pip install pytest pyyaml (already done locally)
.venv/bin/python -m pytest -q                     # unit tests (no Neo4j needed)
CDSS_LIVE_KG_TESTS=1 .venv/bin/python -m pytest -q tests/test_kg_live.py   # read-only live checks
.venv/bin/python scripts/kg_selftest.py           # schema self-test + fingerprint (read-only)
.venv/bin/python scripts/kg_snapshot.py var/kg_snapshot   # checksummed export for benchmark freeze
.venv/bin/python scripts/replay.py                # rebuild all derived states and compare with cache
.venv/bin/python -m cdss.server --tiers clinical_llm            # run the MCP server over stdio
.venv/bin/python scripts/demo_client.py           # end-to-end MCP client demo (live KG, synthetic patient)
.venv/bin/python scripts/step5_demo_client.py     # Step 5 clinical + separate trusted-harness stdio demonstration
```
Client configuration: `docs/mcp_client_setup.md`.

## Environment
Settings are read from the process environment, then from the first existing file among `$CDSS_ENV_FILE`,
`./.env`, `./cdss_mcp_server/.env`. Keys: `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`, `NEO4J_DATABASE`,
optional `NEO4J_RO_USERNAME`, `NEO4J_RO_PASSWORD`, `CDSS_STORE_PATH`, `CDSS_CONFIG_DIR`, `CDSS_KG_VERSION_LABEL`,
`CDSS_QUERY_TIMEOUT_S`, `CDSS_MAX_ROWS`, `CDSS_CODE_VERSION`. `.env*` is git-ignored.

## Dedicated read-only Neo4j account (you run this, not the code)
The server never creates or modifies DBMS users. In Neo4j Browser or `cypher-shell` connected to the `system`
database as an administrator, create a reader-only account (choose your own name and password; do not paste them in
chat or commit them):

```cypher
CREATE USER cdss_reader SET PASSWORD '<choose>' CHANGE NOT REQUIRED;
GRANT ROLE reader TO cdss_reader;
```
Enterprise edition allows scoping further:
```cypher
CREATE ROLE cdss_reader_role;
GRANT ACCESS ON DATABASE integrated2 TO cdss_reader_role;
GRANT MATCH {*} ON GRAPH integrated2 TO cdss_reader_role;
GRANT ROLE cdss_reader_role TO cdss_reader;
```
Then add `NEO4J_RO_USERNAME` / `NEO4J_RO_PASSWORD` to `.env` and verify with `.venv/bin/python scripts/verify_readonly_account.py`.
Status 2026-10-27: `cdss_reader` (built-in `reader` role) is configured and verified; the live suite runs the enforcement test.
See `docs/cypher_security_plan.md` for the recommended database-scoped role.

## Layout
```
src/cdss/            package (settings, kg/, store/, services/, server/, telemetry/)
config/              reviewed YAML configurations and explicitly pending clinical-review fields
docs/                design docs, schema report, this file
scripts/             replay.py, KG verification/snapshot scripts, Step 4 and Step 5 stdio demos
tests/               unit tests + fixtures; live tests gated by CDSS_LIVE_KG_TESTS=1
var/                 local store / snapshots (git-ignored)
```
