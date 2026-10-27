# Connecting an MCP client (Step 4 state)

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

## Tool envelope
Every tool returns `{"ok", "data", "warnings", "uncertainty_state", "provenance", "errors"}`. Provenance tiers:
`kg_fact` (with KG fingerprint), `encounter_observation` (with event ids), `model_inference` (differential, evidence,
uncertainty), `not_documented`.

## Prompt and resources
Prompt `clinical_host_instructions`; resources `cdss://vocabularies`, `cdss://stages`, `cdss://intake-schema`,
`cdss://scenario-modes`, `cdss://kg-version`.
