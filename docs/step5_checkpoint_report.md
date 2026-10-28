# Step 5 checkpoint report (2026-10-27): advisory readiness, treatment proposals and trusted administration

Branch `dev`. This report describes uncommitted work pending user review. Dynamic Cypher remains in the earlier focused
commit `9a02506`. No MCP development case, benchmark harness or real-case simulation was used. The untracked
`cdss_mcp_server/scenarios/case_001/floor.json` file is an unrelated legacy summer test artifact; it was not read, modified
or used by Step 5 and is excluded from the proposed commit.

## 1. Implemented tools

| Tool | Registry | Behavior |
|---|---|---|
| `dx_coverage_report` | `clinical_llm` | Deterministic projection of the recorded differential, evidence and result bases; direct versus inherited diagnostic actions; unresolved free text; gaps; conflicts; remaining discriminators; no probability or confidence score. |
| `dx_readiness_check` | `clinical_llm` | Advisory evaluation of approved criteria. Failed and unconfigured criteria remain explicit. The empty high-concern list is `not_configured`, never “no high-concern candidates.” |
| `rx_recommend` | `clinical_llm` | Records a research/simulation proposal with KG retrieval paths, shared targets, resources, contraindication documentation, readiness limitations, uncertainty and disclaimer. It is idempotent and never authorization, administration or outcome. |
| `rx_record_administration` | separate `trusted_harness` process only | Records an explicitly authorized synthetic report. The server assigns source/channel from the startup-selected registry. Model-visible source/authorization fields cannot establish trust. |

## 2. Trusted-source boundary

- `clinical_llm` and `trusted_harness` cannot be combined in one registry/process.
- The clinical registry does not contain `rx_record_administration`; the trusted registry contains only that tool.
- Client fields `source`, `source_tier`, `authorized` and `operator` are rejected by the trusted tool and the rejection is
  recorded. The clinical tool-call telemetry separately records rejected calls.
- Model-facing attempts to mark a therapy attempted/completed through `action_set_status` are rejected and audited.
- Model-facing attempts to use `obs_submit_result` to create a therapy lifecycle are also rejected and audited.
- Administration accepts only actions configured in the `therapy` result family. A cited recommendation must exist in the
  same encounter and contain the administered action.
- An accepted report marks the action completed but records outcome as `not_recorded`; no response or benefit is inferred.
- Recommendation and administration idempotency keys prevent accidental duplicate events. `force_new` deliberately records
  another model proposal; `allow_duplicate` is available only inside the trusted administration registry.

For stdio, possession of the separately configured trusted MCP process is the authorization boundary. It must never be
attached to the evaluated clinical model. Network authentication is out of scope until a network transport is introduced.

## 3. Advisory semantics

- Results remain encounter facts; evidence verdicts and recommendations remain `model_inference` events.
- Direct disease edges are identified separately from ancestor, condition and phenotype paths. Non-direct actions retain
  their retrieval explanations and are labelled non-specific.
- A shared treatment action retains `shared_with_targets`; it is not silently converted into an exclusive etiology-specific
  therapy.
- Missing direct treatment edges produce `no_documented_supported_treatment`, explicitly meaning “not documented in the KG,”
  not “no treatment exists clinically.”
- Allergy detection is a lexical string-match review warning, never a server-inferred contraindication.
- `single_confirmed_or_all_excluded` is a structural criterion. An all-excluded differential can pass that criterion, but
  `has_working_diagnosis=false` and `sufficient_to_act=false` because no working diagnosis remains.
- Readiness stays advisory; provisional planning is allowed with limitations and the research/simulation disclaimer.

## 4. Persistence and telemetry

- Store schema version 3 adds `telemetry_query.category` (`startup`, `named`, `dynamic`) and
  `telemetry_tool.channel` (`clinical_llm`, `trusted_harness`, etc.).
- Migration from a populated version-2 database preserves query and tool telemetry; old records receive safe defaults.
- Context-local encounter and channel values attribute underlying queries without mutating shared adapter state.
- `telemetry_query_log` defaults to the current run and supports an explicit `all_runs=true` harness view for verifying
  separate stdio processes.
- Derived state and replay include recommendations, administration reports, rejected administration claims and idempotency
  indexes.

## 5. Verification results

All data used by the Step 5 tests and demonstration is newly invented synthetic data.

- Unit/config/integration suite: **93 passed, 8 live tests skipped**.
- Live Neo4j suite: **8 passed, 0 skipped**.
- Dedicated-account verifier: **PASS**; bounded read succeeds; all ten real write probes rejected; no probe residue;
  graph remains **3,686 nodes / 9,888 relationships**.
- Step 5 real stdio MCP demonstration:
  - clinical registry connected with 41 tools when maintainer-only `admin,harness` tiers were included;
    `rx_record_administration` absent;
  - separate trusted registry exposed only `rx_record_administration`;
  - incomplete evidence, conflicting evidence, unconfigured high-concern criterion and provisional recommendation surfaced;
  - direct clinical completion claim rejected;
  - model-facing therapy-result/lifecycle bypass rejected;
  - spoofed trusted-source fields rejected;
  - authorized synthetic administration accepted once and duplicate returned idempotently;
  - final state contained one administration, three audited rejected claims and no inferred outcome;
  - cross-process telemetry retained separate clinical/trusted channels;
  - KG fingerprint unchanged.
- Cloud Codex real-client demonstration (`gpt-5.6-sol`, `clinical_llm` registry only):
  - connected through the VS Code extension's bundled CLI in `--no-daemon` mode and discovered **33 clinical tools**;
  - `dx_coverage_report`, `dx_readiness_check` and `rx_recommend` were registered and callable;
  - `rx_record_administration` was not exposed to the model-facing client;
  - `kg_schema` and guarded `kg_cypher` returned bounded live reads through the read-only account;
  - a synthetic two-candidate differential produced the intended fungal conflict, incomplete bacterial evidence and
    `sufficient_to_act=false`;
  - `rx_recommend` still produced an explicitly provisional direct-path proposal, preserved all readiness limitations,
    and returned `Research/simulation output. Not an authorization to administer treatment.`;
  - no administration or separate lifecycle-status event was recorded by the model-facing client.
- The real-client run exposed a tool-contract defect: `dx_propose_differential` advertised `name` as an accepted candidate
  key, while the service read only `disease_ref` or `disease`. The service now accepts the documented `name` key and a
  regression test verifies that `{name: "Fungal keratitis"}` resolves to canonical `CUdisease:005`.
- The existing Step 4 stdio demonstration was rerun against the Step 5 code and passed: grounding, KG retrieval, result
  validation, encounter state, audit trail, telemetry correlation, guarded Dynamic Cypher, read-only-account reporting,
  write rejection, clinical-property projection and KG fingerprint preservation all remained intact.

Transcripts: `var/step5_demo_transcript.json` and `var/demo_transcript.json` (git-ignored).

### Reproduction commands

Run from the repository root with the configured ignored `cdss_mcp_server/.env` file and local Neo4j `integrated2`
database available:

```bash
.venv/bin/python -m pytest -q
CDSS_LIVE_KG_TESTS=1 .venv/bin/python -m pytest -q tests/test_kg_live.py
.venv/bin/python scripts/verify_readonly_account.py
.venv/bin/python scripts/step5_demo_client.py
.venv/bin/python scripts/demo_client.py
```

Expected results at this checkpoint:

- unit/config/integration: `93 passed, 8 skipped` (the eight live tests are intentionally disabled in this command);
- live Neo4j: `8 passed`;
- read-only verifier: `PASS`, ten of ten write probes rejected, no residue, 3,686 nodes / 9,888 relationships;
- Step 5 demo: separate clinical and trusted registries, spoof rejection, one authorized synthetic administration,
  idempotent duplicate, three audited rejected claims and unchanged KG fingerprint;
- Step 4 demo: successful end-to-end regression demonstration with guarded `kg_cypher` read/write checks.

## 6. Remaining limitations and deferred work

- The high-concern candidate list remains pending clinical review and is intentionally unconfigured.
- Lexical grounding preserves unmatched examination descriptions as free text; it does not invent phenotype mappings.
- The current Neo4j built-in `reader` role reads all databases. The documented database-scoped custom role remains recommended
  before production or before other databases contain sensitive data.
- Trusted authorization currently relies on separate local stdio process configuration. A future network transport requires
  authenticated principals and authorization independent of request payloads.
- The controlled Step 5 demonstration supplied known differential candidates to isolate downstream decision behavior. A
  later synthetic retrieval-driven test should start from findings only and evaluate model construction of a differential
  from `resolve_phenotype` / `resolve_term` and `kg_diseases_for_findings`; this is not a blocker for the implemented Step 5
  tool contracts.
- No development case has been selected. No benchmark harness, scoring, provider comparison or real-case simulation has begun.

## 7. Review gate

Stop here for user review. Do not commit Step 5 and do not begin a development-case simulation or benchmark harness until
explicitly approved.
