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

## Interactive simulation protocol (benchmark default)

Request-driven disclosure, adopted after mentor review on 2026-11-10. Launch either runner with
`CDSS_CASE_MODE=interactive_simulation` (the default); `CDSS_CASE_MODE=retrospective_benchmark` keeps the staged protocol below
for development. Host rule 18 carries the protocol.

1. **Opening presentation only.** Paste age, sex, the chief complaint and anything the patient says unprompted. No
   examination findings, no test results, no history the patient would not volunteer.
2. **The model asks; you answer from the answer sheet.** The model calls `information_request` with history questions, intake
   fields, and examinations or tests by KG action id. The server tags each item with one of six workflow stages: intake and
   history, initial assessment, differential, investigation, treatment planning, monitoring. Answer only the requested items,
   from the case answer sheet prepared before the run. For anything the sheet does not hold, say "not documented in this case";
   the model records it as `unavailable` with reason code `not_performed_in_source`, which is never a negative result.
3. **Server gates.** A result is accepted only for a requested action. After the presentation, every observation must cite the
   request it answers. Investigations require a recorded differential. Treatments cannot be requested. Only one request may be
   open at a time, and after `max_request_rounds_per_decision_point` rounds (config `server.yaml`, default 2) since the last
   plan, `plan_commit` is required before further requests.
4. **No reported course.** The published treatment and outcome are never disclosed. Follow-up findings are given only when the
   model requests monitoring after a committed plan, and only if its committed treatment is in the same action class as the
   published one; otherwise the case ends at the treatment decision. Scoring against the published course is done offline.
5. **Finalization** adds `workflow_stages`: one row per stage with the items requested, answered and not performed in the
   source, and the events that committed the differential and plans. Whether a stage exists in the source case comes from the
   answer sheet; a stage the source lacks is scored as not applicable.

The stage of a requested action comes from its result family in `config/result_schemas.yaml` (`workflow_stage`, with
per-action overrides in `workflow_stage_overrides`).

## Decision-cycle protocol for development cases

The manual progressive-disclosure workflow is unchanged: you paste the case in phases and reveal each answer only after
the model has committed its own. The runner paragraph now only points the model at the server prompt
`clinical_host_instructions`; the protocol itself lives in host rules 14 to 17. In a `retrospective_benchmark` encounter
(the default) the server enforces the order:

1. **Presentation, then blind workup.** After the presentation and examination the model records a differential and
   proposes the workup it would order. The server rejects any result recorded before a differential exists. Each result
   records whether its action was proposed beforehand (`proposed_before_result`), which is the benchmark signal for the
   diagnostic step.
2. **Results, then plan.** Results go through `obs_submit_result`; result-like sentences sent as observations get an
   advisory warning naming candidate actions. The model then calls `plan_commit` (a recommendation or an explicit
   deferred / escalated / no_kg_supported_plan decision, plus a monitoring action or gap). Treatment and monitoring
   transitions are rejected until a plan exists.
3. **Course, and repeat on complications.** The treatment given is recorded as `treatment_report`. New findings
   (complications, worsening, treatment failure) are recorded as exam or symptom observations; they put the encounter
   into reassessment and finalization is rejected until a superseding `plan_commit` answers them. `outcome_report` is
   reserved for end-state outcomes and never reopens the cycle; one that reads like a complication gets an advisory
   warning.
4. **Finalize, then close.** `case_finalize` returns one row per decision point: the plan, the findings it answered, and
   the reported course disclosed between it and the next plan. Reports disclosed before any plan are listed separately
   and set `contaminated_by_disclosed_treatment`. `sufficient_to_act=false` never blocks commitment, finalization or
   closure.

Observation style matters for grounding: put the finding as a canonical term in `text` and the sentence in `detail`.
Report categories are never grounded. A typed observation that does not ground as a whole returns `suggested_terms`
found inside it, as advice only; no `grounded_ref` is assigned from a sub-span.

**Confirmation is structural, never clinical.** `config/server.yaml` separates `confirmatory_edge_types` (`DIAGNOSES_AdD`)
from `assessment_edge_types` (`ASSESSES_AaD`). Both drive retrieval, differential exploration and discriminating actions.
Only a recorded result from a confirmatory-edge action is structurally eligible as the basis of a CONFIRMS or EXCLUDES
verdict; an assessment-edge result can support or weaken only. Structural eligibility means the cited result exists and
comes from the right kind of action. The server never interprets whether the result supports the verdict; that is the
model's inference and is recorded as such. Etiologies with no confirmatory-edge action in the KG (currently the
noninfectious ones) therefore remain diagnostically uncertain under readiness, and the limitation is reported in words.
This is intentional: the server does not establish clinical diagnoses from history or phenotype observations.

Retrieval tools default to `detail="compact"` (resource names, pathways, ledger status); pass `detail="full"` for
provenance notes and literature occurrences. Restart the server after upgrading: an older process cannot read
encounters that contain newer event types. `live` mode keeps the plain stage graph with none of these gates.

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
