# Connecting an MCP client (Step 5 implementation state)

The server runs over stdio. Settings (Neo4j connection, store path) come from the environment or `.env`
(see `docs/dev_setup.md`). Only the `clinical_llm` tier is registered unless `--tiers` adds `admin`/`harness`.
`kg_cypher` is registered only when `config/server.yaml: dynamic_cypher.enabled` is true **and** the server runs on
the dedicated read-only account.

## Claude Desktop (`claude_desktop_config.json`)
```json
{
  "mcpServers": {
    "cdss-kg": {
      "command": "/Users/<you>/Downloads/space-health-cdss/.venv/bin/python",
      "args": ["-m", "cdss.server", "--tiers", "clinical_llm"],
      "cwd": "/Users/<you>/Downloads/space-health-cdss",
      "env": {
        "PYTHONPATH": "/Users/<you>/Downloads/space-health-cdss/src",
        "CDSS_ENV_FILE": "/Users/<you>/Downloads/space-health-cdss/.env",
        "CDSS_STORE_PATH": "/Users/<you>/Downloads/space-health-cdss/var/cdss_store.sqlite3"
      }
    }
  }
}
```
Do not put Neo4j credentials in this file; keep them in `.env` (git-ignored).

## Generic stdio client (Python)
```python
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
params = StdioServerParameters(command=".venv/bin/python", args=["-m", "cdss.server"], env={"PYTHONPATH": "src"})
async with stdio_client(params) as (r, w):
    async with ClientSession(r, w) as s:
        await s.initialize()
        tools = await s.list_tools()
        res = await s.call_tool("resolve_disease", {"text_or_id": "Mooren ulcer"})
```
`scripts/demo_client.py` is a complete example that runs the Step 4 demonstration sequence.

## MCP-only Codex development-case run

Use `scripts/run_cdss_case.sh` for development-case testing. The invocation starts a fresh no-daemon session, does not
enable native web search, disables Apps and browser capabilities, disables the unrelated `node_repl` MCP server, and
leaves only `cdss-kg` enabled. It also supplies the case-session instruction that repository files and shell commands are
out of scope. Verify the effective MCP list before a benchmark run with the same overrides if client configuration has
changed.

This client restriction complements, but does not replace, the server prompt: `clinical_host_instructions` tells the host
not to browse, search PubMed or call other connectors. Tool availability must still be restricted by the client because a
prompt alone is not a security boundary.

## Prospective checkpoint for development cases

The manual progressive-disclosure workflow is unchanged: paste presentation/examination, then diagnostics, then the
reported treatment, then the outcome, in separate turns. What changed is that the server now enforces an order inside a
`retrospective_benchmark` encounter (the default mode):

1. Before you paste the reported treatment, the model must call `plan_commit`. That tool needs either an `rx_recommend`
   event or an explicit deferred / escalated / no_kg_supported_plan decision with a reason, plus a monitoring action or an
   explicit monitoring gap. It snapshots the differential, readiness, uncertainty, KG fingerprint and `basis_last_seq`.
2. The transitions to `treatment` and `monitoring` are rejected until a plan is committed. `case_finalize` is required
   before `encounter_close`.
3. Paste the reported treatment and outcome only after the plan is committed. The model records them as observations with
   category `treatment_report` or `outcome_report`. Recorded before the first commit, they set
   `contaminated_by_disclosed_treatment` on the run and on every later recommendation and plan; the first contaminating
   event id and sequence are kept.
4. `case_finalize` reports case completion, decision readiness, the prospective plan, contamination and closure as five
   separate sections. `sufficient_to_act=false` never blocks commitment, finalization or closure.

The ordering proof for a clean run is `plan_commit.basis_last_seq` against the turn in which you pasted the course.
Category-based detection is definitive when it fires; a lexical match of pre-plan observations against therapy names is
reported as advisory only. `live` mode keeps the plain stage graph with none of these gates.

## Step 5 trusted administration boundary

The model-facing server must continue to launch with `--tiers clinical_llm` (optionally alongside `admin,harness` for a
maintainer-run demonstration). It never registers `rx_record_administration`.

An authorized synthetic harness may launch a **separate** stdio process with:

```bash
.venv/bin/python -m cdss.server --tiers trusted_harness
```

That registry contains only `rx_record_administration`. The server refuses to start a combined
`clinical_llm,trusted_harness` registry. Do not attach the trusted process to the evaluated clinical model: possession of
that separately configured MCP connection is the authorization boundary. Request fields such as `source`, `authorized`,
`source_tier`, or `operator` cannot create trust and are rejected if supplied.

`scripts/step5_demo_client.py` demonstrates the separation with newly invented synthetic data: it uses a clinical process
for coverage/readiness/recommendation and a separate trusted process for the reported administration event.

## Tool envelope
Every tool returns `{"ok", "data", "warnings", "uncertainty_state", "provenance", "errors"}`. Provenance tiers:
`kg_fact` (with KG fingerprint), `encounter_observation` (with event ids), `model_inference` (differential, evidence,
uncertainty), `not_documented`.

## Prompt and resources
Prompt `clinical_host_instructions`; resources `cdss://vocabularies`, `cdss://stages`, `cdss://intake-schema`,
`cdss://scenario-modes`, `cdss://kg-version`.
