# CDSS Research Project — Development Handoff

Written for: a developer or coding assistant resuming this project in a new environment, with no access to prior
Claude Code conversations.

**How to read this document.** Every claim below is marked:
- **CONFIRMED** — read directly from a file, `git` output, or a command run in this session on 2026-12-11.
- **ASSUMPTION** — inferred from naming, comments, or context; not directly verified. Check before relying on it.
- **UNVERIFIED** — I could not check this in this session (tool access was blocked) and am not guessing. A command
  is given so you can check it yourself.

Nothing in the repository was modified to produce this document. It is a new file (`DEVELOPMENT_HANDOFF.md`) at the
repo root. No application code, dependency files, benchmark files, database content, or experimental results were
changed.

---

## 0. Orientation: two systems in one repo

This repository currently holds **two generations of the same research idea**, both present on the `dev` branch:

1. **`cdss_mcp_server/` + root-level legacy scripts** (`charlotte_model_scripts/`, old `README.md`) — an earlier
   prototype. **CONFIRMED** stale: `README.md` describes a `server.py`/`state_manager.py` layout at the repo root
   that does not match the current code. Do not use `README.md` as an architecture reference for current work.
2. **`src/cdss/` (the MCP server) + `src/cdss_bench/` (the benchmark harness) + `config/`** — the current,
   actively developed system. This is what the rest of this document describes. **CONFIRMED** from `git log`,
   `pyproject.toml`, and `docs/dev_setup.md`.

A standing project constraint (recorded in prior session notes, **ASSUMPTION** — I did not re-derive this from the
user in this session but it is consistent with the repo's structure): do not use `cdss_mcp_server/` or
`charlotte_model_scripts/` as architectural references for the current server; they are legacy.

---

## 1. Repository architecture and purpose of major directories

**CONFIRMED** by directory listing and file contents read in this session.

| Path | Purpose | Status |
|---|---|---|
| `src/cdss/` | The current MCP server package: `settings.py`, `kg/` (Neo4j adapter, Cypher guard, schema, fingerprint, normalization, property allow-list), `services/` (clinical logic, decision/readiness, intake, grounding, resources, pathway, aliases), `store/` (SQLite event-sourced store, derived-state models), `server/` (MCP app wiring, `app.py` registers all tools and the host instruction prompt), `telemetry/` (run context, code-version stamping). | Active |
| `src/cdss_bench/` | The benchmark harness (see §7). Deliberately does **not** import `cdss` — it drives the server only through the MCP protocol and a separate export script, so the harness can't cheat by reaching into server internals. | Active |
| `config/` | Reviewed, status-tagged YAML configuration: `server.yaml` (KG connection params, retrieval-path labels, dynamic Cypher gating, interactive-simulation limits), `operator_profiles.yaml`, `result_schemas.yaml`, `intake_schema.yaml`, `readiness.yaml`, `kg_property_allowlist.yaml`, `etiology_aliases.yaml`, `tool_exposure.yaml`. Each file carries a `status:` field (e.g. `approved_for_step4`, `approved_2026-10-26`) recording its review state. | Active |
| `tests/` | Unit tests for the current server (`src/cdss`) and the benchmark harness (`src/cdss_bench`). `tests/fixtures/` holds a synthetic graph and Cypher-guard test cases so most tests run without Neo4j. One marker, `live_kg`, gates tests that need a reachable database (`CDSS_LIVE_KG_TESTS=1`). | Active |
| `docs/` | Design docs and decision records: `dev_setup.md`, `mcp_client_setup.md`, `mcp_architecture_proposal.md`, `persistence_decision.md`, `cypher_security_plan.md`, `schema_report.md`, `tool_exposure.md`, step-checkpoint reports, development-case retrospectives, `docs/answer_sheets/` (human-readable case answer keys). | Active |
| `scripts/` | Operational scripts: `replay.py` (event-sourcing integrity check), `kg_selftest.py`, `kg_snapshot.py`, `verify_readonly_account.py`, `export_run_state.py` (benchmark harness reads server state through this, not by importing `cdss`), `demo_client.py`, `step5_demo_client.py`, `run_cdss_case.sh` / `run_cdss_case_claude.sh` (locked-down case-runner wrappers for Codex/Claude Code), `cdss_mcp_claude.json` (MCP client config template). | Active |
| `benchmark/` | Benchmark case assets and run outputs: `references/<case_id>/` (answer bank, question bank, rubric — the ground truth), `runs/<case_id>/<run folder>/` (per-run transcripts, decisions, scores — **these ARE committed to git**, see §8), `matcher_calibration/` (calibration configs and dated result folders), `prompts/llm_only_arm_instructions.md`, `treatment_classes.yaml`, `disease_names.yaml`. | Active |
| `metadata/` | CSV exports of KG nodes and relationships (`Action.csv`, `Disease.csv`, `Symptom.csv`, `Condition.csv`, `MedKit.csv`, `GapReport.csv`, and relationship CSVs). **CONFIRMED tracked in git.** Per a prior project note (**ASSUMPTION**, unverified this session), these may reflect an older graph version than the current `integrated2` database — verify against `config/server.yaml`'s `kg.version_label` before treating them as current. |
| `kg_integration/raw_data/` | Source mapping data for KG construction, e.g. `mondo.sssom.tsv` (MONDO/DOID cross-references), `filter_mondo_doid.py`. Contains its own `.venv/` (**CONFIRMED** present in the directory listing — do not treat this as the project's main virtualenv). |
| `kg_verification/` | `KG_SCHEMA_VERIFICATION_REPORT.md` and `kg_query.py` — the schema verification work that preceded the current server build. |
| `var/` | **Git-ignored** local state: the live SQLite event store (`cdss_store.sqlite3` + WAL/SHM files), KG snapshots, demo transcripts, and (see §8/§Flags) a credential backup file. Nothing here survives a plain `git clone`. |
| `exmc.dump` | A Neo4j dump file. **CONFIRMED tracked in git**, 1.3 MB. The project's own `README.md` claims a dump is "too big for GitHub" and lives on SharePoint instead — that claim is **stale relative to this file**, or this is a different (smaller/older) dump than the one on SharePoint. Verify which is current before relying on either (see §8). |
| `CDSS/`, `charlotte_model_scripts/` (root copy) | Legacy/duplicate material. `CDSS/` contains its own nested `.git` directory. **UNVERIFIED**: whether git treats `CDSS/` as ignored, as an untracked plain directory, or as a gitlink/embedded-repo entry. Repeated checks (`git ls-tree HEAD CDSS`, `git status --porcelain --ignored=matching -- CDSS`) could not be run in this session (blocked by sandbox policy, not by a git error). **Before migrating, run these yourself**: `git ls-files CDSS` (returned empty when I ran it — no files under `CDSS/` are individually tracked) and `git check-ignore -v CDSS`. If `CDSS/` is not tracked and not ignored, decide whether to add it to `.gitignore`, delete it, or commit it properly — a stray nested `.git` can cause confusing behavior (e.g. `git add -A` silently skipping it). |
| `chainlit_ui/`, `.chainlit/`, `chainlit.md` | A Chainlit-based chat UI, separate from the MCP server/benchmark work. **ASSUMPTION**: not part of the current research pipeline, based on it not appearing in any `src/cdss` or `src/cdss_bench` import. |
| `.claude/settings.local.json`, `.mcp.json` | Local Claude Code / MCP client settings. **CONFIRMED git-ignored** (`.mcp.json` is explicitly listed in `.gitignore`); these will not transfer via `git clone` and must be recreated per machine (see §6). |

---

## 2. Current state of the `dev` branch

**CONFIRMED** via `git branch -a`, `git log`, `git status`, `git diff main...dev --stat`.

- Current branch: `dev`, up to date with `origin/dev`, working tree clean at the time of writing.
- `main` is far behind `dev`: `git diff main...dev --stat` shows **204 files changed, 94,791 insertions** — essentially the entire current server and benchmark harness exist only on `dev`. Per a prior project note (**ASSUMPTION**, not re-confirmed with the user this session): all CDSS work happens on `dev`; `main` should not be used as the working branch or merge target without explicit instruction.
- `dev` branch history (most recent first):
  ```
  dac8245 emergency commit because of gov shutdown: benchmarking folder for development vibrio shrimp case
  1087d99 Interactive simulation mode: request-driven disclosure, workflow stages, default mode, repo-based code version
  c039ef8 Add decision-cycle protocol, confirmatory edge split, and development-run fixes
  60c6b88 Add prospective checkpoint workflow for development cases
  41935de Complete Step 5 advisory readiness and trusted administration
  9a02506 Enable guarded dynamic Cypher on the verified read-only account
  43a0eea New CDSS MCP server (Steps 1-4): KG verification, event store, retrieval tools, MCP server
  ```
- The HEAD commit (`dac8245`) is explicitly labeled an **"emergency commit because of gov shutdown"** and adds the
  entire `benchmark/` tree (118 files, 82,111 insertions) in one commit, including live run outputs under
  `benchmark/runs/`. This suggests it was a hurried, as-is commit rather than a curated one — **worth a deliberate
  review pass** (what's in `benchmark/runs/` vs. what should be, whether run outputs belong in version control
  long-term, whether anything half-finished got swept in) rather than assuming it's in a settled state.
- An additional branch exists: `remotes/origin/agents/sad-poem-recital` (local: `agents/sad-poem-recital`), 3
  commits ahead of a point in main history, last commit "Add initial floor.json for remote expedition medical case
  scenario." **UNVERIFIED** what this branch is for — the name does not match this project's naming conventions
  elsewhere. Confirm with the repo owner before deleting or merging it.
- `remotes/origin/HEAD -> origin/main` — the GitHub default branch is `main`, not `dev`. A fresh `git clone` checks
  out `main` by default; **you must explicitly `git checkout dev`** after cloning to get the current work (this is
  almost certainly why the previous migration attempt looked incomplete).

---

## 3. Installation and environment setup

**CONFIRMED** from `docs/dev_setup.md`, `pyproject.toml`, and `.gitignore`.

```bash
# From repo root
python3.11 -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"

# Unit tests (no Neo4j needed)
.venv/bin/python -m pytest -q

# Live KG checks (needs a reachable Neo4j instance; see §5)
CDSS_LIVE_KG_TESTS=1 .venv/bin/python -m pytest -q tests/test_kg_live.py

# Schema self-test + fingerprint (read-only)
.venv/bin/python scripts/kg_selftest.py

# Rebuild all derived states from events and compare with cache (event-sourcing integrity check)
.venv/bin/python scripts/replay.py

# Run the MCP server over stdio
.venv/bin/python -m cdss.server --tiers clinical_llm

# End-to-end MCP client demo
.venv/bin/python scripts/demo_client.py
```

**I could not run `pytest` in this session** — the command was blocked by the sandbox's permission layer
(`Auto mode is unavailable`), not by a test failure. **UNVERIFIED: current pass/fail state of the test suite.**
Run `.venv/bin/python -m pytest -q` yourself as the first step after setup, before assuming anything in `src/cdss`
or `src/cdss_bench` works end to end.

### Environment file resolution (CONFIRMED, `docs/dev_setup.md`)
Settings are read from the process environment, then from the first existing file among: `$CDSS_ENV_FILE`,
`./.env`, `./cdss_mcp_server/.env`. A `cdss_mcp_server/.env` file **exists in this repo** (confirmed by directory
listing) — its contents were not read into this document (see §5/credentials policy).

### Separate environments that are NOT the main project venv
- `kg_integration/raw_data/.venv/` — **CONFIRMED present**, a separate virtualenv for the KG mapping scripts.
  Do not confuse with the project root `.venv/`.
- `chainlit_ui/` and `charlotte_model_scripts/` each have their own `requirements.txt` — these are for the legacy
  UI/prototype, not the current server or benchmark harness.

---

## 4. Required software and dependency versions

**CONFIRMED** from `pyproject.toml`:

```toml
requires-python = ">=3.11"
dependencies = [
  "neo4j>=5.20",
  "pydantic>=2.6",
  "PyYAML>=6.0",
  "python-dotenv>=1.0",
  "mcp>=1.0",
]
[project.optional-dependencies]
dev = ["pytest>=8"]
```

**CONFIRMED** from the root `requirements.txt` (this is a **pinned, frozen** list from a working environment, much
broader than `pyproject.toml`'s declared dependencies — it appears to be the output of `pip freeze` from a venv that
also had the Chainlit UI, OpenTelemetry instrumentation for many LLM providers, and Ollama tooling installed, not a
minimal spec for the current server). Notably pinned: `neo4j==6.2.0`, `mcp==1.28.1`, `pydantic==2.13.4`,
`anthropic==0.116.0`, `chainlit==2.11.1`. **ASSUMPTION**: for just running `src/cdss` and `src/cdss_bench`, the
narrower `pyproject.toml` dependency set is what actually matters; the root `requirements.txt` is closer to "every
package ever installed in this venv" than a curated spec. Recommend installing via `pip install -e ".[dev]"` first
and only falling back to `requirements.txt` if something is missing.

**Also required, not pip-installable:**
- **The `claude` CLI (Claude Code)**, logged in with a usable subscription/API access. **CONFIRMED critical
  dependency**: `src/cdss_bench/session.py` and `src/cdss_bench/llm_matcher.py` both drive the model under test and
  the semantic matcher through `claude -p` subprocess calls, not a direct API client. The benchmark harness will not
  run at all without this CLI installed and authenticated on the machine. `src/cdss_bench/llm_matcher.py` locates it
  via `shutil.which`/known install paths — confirm `claude --version` resolves before running any benchmark case.
- **Neo4j** — version not pinned explicitly anywhere found in this session beyond the `neo4j` Python driver
  requiring `>=5.20` (driver version, not server version). **UNVERIFIED** which Neo4j server version the
  `integrated2` database / `exmc.dump` was produced with. Check this before standing up a new instance — a
  significant server-version mismatch with an old dump can cause import failures.

---

## 5. Neo4j database requirements, configuration, and connection parameters

**CONFIRMED**, with credential values redacted/replaced by placeholders per instructions. No actual credentials
appear below or were included in any file this document references you to.

### Environment variables (names only — set actual values locally, never commit them)
From `docs/dev_setup.md`:
```
NEO4J_URI=<placeholder, e.g. neo4j://localhost:7687 or neo4j+s://<host>:7687>
NEO4J_USERNAME=<placeholder>
NEO4J_PASSWORD=<placeholder>
NEO4J_DATABASE=<placeholder — current config/server.yaml uses "integrated2">
NEO4J_RO_USERNAME=<placeholder, optional — dedicated read-only account>
NEO4J_RO_PASSWORD=<placeholder, optional>
CDSS_STORE_PATH=<path to SQLite store, e.g. var/cdss_store.sqlite3>
CDSS_CONFIG_DIR=<path to config/>
CDSS_KG_VERSION_LABEL=<optional override>
CDSS_QUERY_TIMEOUT_S=<optional override>
CDSS_MAX_ROWS=<optional override>
CDSS_CODE_VERSION=<optional override; otherwise derived from git rev-parse>
```
A `cdss_mcp_server/.env` file exists in the working copy with real values set — **do not copy its contents into
any document, chat, or committed file.** Transfer it to the new machine directly (e.g. `scp`, secure copy, or a
password manager), never via a channel this assistant can read or that gets logged in version control.

### Database configuration (`config/server.yaml`, CONFIRMED, non-secret)
```yaml
kg:
  database: integrated2
  version_label: integrated2-2026-10-26
  query_timeout_s: 10
  max_rows: 500
  confirmatory_edge_types: [DIAGNOSES_AdD]
  assessment_edge_types: [ASSESSES_AaD]
  isa_max_depth: 4
dynamic_cypher:
  enabled: true
  requires_readonly_account: true
  max_rows: 200
  timeout_s: 5
  max_query_chars: 4000
  allowed_procedures: [db.labels, db.relationshipTypes, db.propertyKeys, db.schema.nodeTypeProperties,
                       db.schema.relTypeProperties, db.schema.visualization]
```

### Required database account setup (CONFIRMED from `docs/dev_setup.md`)
The server **never creates or modifies DBMS users** — this is done manually against Neo4j Browser/`cypher-shell`
as an administrator:
```cypher
CREATE USER cdss_reader SET PASSWORD '<choose a real password; do not reuse this placeholder>' CHANGE NOT REQUIRED;
GRANT ROLE reader TO cdss_reader;
```
Optionally, on Enterprise edition, scope it to the specific database instead of the built-in `reader` role:
```cypher
CREATE ROLE cdss_reader_role;
GRANT ACCESS ON DATABASE integrated2 TO cdss_reader_role;
GRANT MATCH {*} ON GRAPH integrated2 TO cdss_reader_role;
GRANT ROLE cdss_reader_role TO cdss_reader;
```
Per `docs/cypher_security_plan.md` (**CONFIRMED**): as of the last recorded status (2026-10-27), the project used
the **built-in `reader` role, not the database-scoped role** — i.e. the scoped-role recommendation in that same
document had not been applied. This is a standing, documented limitation, not an oversight to silently fix — see
§9/§10.

After creating the account, set `NEO4J_RO_USERNAME`/`NEO4J_RO_PASSWORD` and verify with:
```bash
.venv/bin/python scripts/verify_readonly_account.py
```
This checks that real write probes (CREATE/MERGE/SET/REMOVE/DELETE/index/constraint operations) are rejected by
the DBMS. `kg_cypher` (dynamic Cypher) only registers as an MCP tool while the server is confirmed to be running
on this read-only account.

### Data import
`exmc.dump` (1.3 MB, tracked in git at the repo root) is **a** Neo4j dump for this project. Whether it is the
authoritative/current dump or an older one is **UNVERIFIED** — see §8 for the discrepancy with the project's own
documentation about dump storage location.

---

## 6. MCP server configuration and startup instructions

**CONFIRMED** from `src/cdss/server/`, `docs/mcp_client_setup.md`, `scripts/`.

### Starting the server directly
```bash
.venv/bin/python -m cdss.server --tiers clinical_llm
```
- Runs over **stdio**.
- `--tiers` controls which tool registry loads: `clinical_llm` (the model-facing tools), `admin`, `harness`, and
  `trusted_harness` (contains only `rx_record_administration`). **The server refuses to start a combined
  `clinical_llm,trusted_harness` registry** — this is a deliberate authorization boundary, not a bug. The
  model-facing server must never also hold the administration-recording tool.
- `kg_cypher` registers only when `config/server.yaml: dynamic_cypher.enabled: true` **and** the live connection
  is confirmed to be the read-only account.

### MCP client configuration
Template at `scripts/cdss_mcp_claude.json` (**CONFIRMED**, paths in it are machine-specific and currently point
at the original developer's `/Users/tmhoang2/...` home directory — **this file must be edited for the new
machine**, or regenerated). General shape (placeholders only):
```json
{
  "mcpServers": {
    "cdss-kg": {
      "command": "<repo>/.venv/bin/python",
      "args": ["-m", "cdss.server", "--tiers", "clinical_llm"],
      "env": {
        "CDSS_CONFIG_DIR": "<repo>/config",
        "CDSS_ENV_FILE": "<repo>/cdss_mcp_server/.env",
        "CDSS_STORE_PATH": "<repo>/var/cdss_store.sqlite3",
        "PYTHONPATH": "<repo>/src"
      }
    }
  }
}
```
`docs/mcp_client_setup.md` also documents a Claude Desktop config shape and a generic Python stdio client example
— both use the same environment variables.

### Locked-down case-runner wrappers
`scripts/run_cdss_case.sh` (Codex) and `scripts/run_cdss_case_claude.sh` (Claude Code) start a scratch, no-daemon
session with only the `cdss-kg` MCP server enabled and all other tools (web, shell, file access, other MCP servers)
explicitly disallowed. **CONFIRMED** critical detail: these scripts resolve the `claude` binary via `PATH` or a
VS Code extension install path — **this resolution logic is machine-specific and must be re-verified on the new
machine** (confirm `which claude` or the VS Code extension path exists before relying on these scripts).

They accept `CDSS_CASE_MODE` = `interactive_simulation` (default) or `retrospective_benchmark`, selecting which
host-instruction protocol variant the model is told to follow (see §11 for what these modes mean).

### Restart requirement
**CONFIRMED** (`docs/mcp_client_setup.md`): "Restart the server after upgrading: an older process cannot read
encounters that contain newer event types." If you change `src/cdss/store/models.py` event types, kill and
restart any running server process rather than expecting hot-reload.

---

## 7. Benchmarking workflow for the LLM-only and KG-MCP arms

**CONFIRMED** from `src/cdss_bench/run.py`, `arm_llm_only.py`, `arm_kg.py`, `disclosure.py`, `score.py`,
`audit.py`, `calibrate.py`, `treatment.py`, and sample files under `benchmark/`.

### Design
Both arms are driven by the **same disclosure logic** (`src/cdss_bench/disclosure.py`), so the only difference
between arms is whether the model under test has MCP tools or not — this is the controlled variable of the
experiment:
- **`llm_only` arm**: the model has no tools. It ends every reply with one JSON block (a request, a plan, or a
  final answer), parsed by `arm_llm_only.py`. Treatments are classified post hoc from free text by an LLM
  classifier (`treatment.py`) that never shows the model a list of treatment types (avoids leaking the taxonomy).
- **`kg` arm**: the model works through the actual CDSS MCP server (`arm_kg.py`), launched per-run with its own
  **empty, isolated SQLite store** (`write_mcp_config` creates `<run_dir>/server_store.sqlite3`) so runs never
  share state. After each model turn, the loop reads the server's open `information_request` via
  `scripts/export_run_state.py` (run only between model turns, never while the server is mid-call) and answers
  through the same disclosure code as the LLM-only arm.

### Running a single case/arm/model combination
```bash
PYTHONPATH=src .venv/bin/python -m cdss_bench.run \
  --case case_002_vibrio_shrimp --arm llm_only --model claude-haiku-5-5

PYTHONPATH=src .venv/bin/python -m cdss_bench.run \
  --case case_002_vibrio_shrimp --arm kg --model claude-haiku-5-5
```
Key flags (from `run.py`, **CONFIRMED**): `--effort`, `--matcher` (default `claude-sonnet-5-5@low`), `--label`
(free label appended to the run folder name, e.g. `trial`), `--max-turns` (default from `Limits.max_model_turns`),
`--max-cost` (default `Limits.max_cost_usd`), `--runs-dir` (default `benchmark/runs`).

Each run gets its own timestamped folder: `benchmark/runs/<case>/<timestamp>__<model>__<arm>__<label>/`, containing
(**CONFIRMED** from a real run's file listing): `manifest.json`, `transcript.md`, `turns.jsonl`,
`decisions.json` (llm_only arm) or `server_export.json` (kg arm), `simulator_log.jsonl`, `matcher_calls.jsonl`,
`routing_cache.json`, and (kg arm only) `mcp_config.json`. Run outcomes: `completed` (can be scored), `invalid`
(matcher, treatment classifier, or tested model failed — reason in `manifest.json`), `stopped_limit` (turn/cost
limit), `stalled` (several turns with no valid progress).

### Scoring
```bash
PYTHONPATH=src .venv/bin/python -m cdss_bench.score benchmark/runs/<case>/<run folder>
```
Writes a `score/` subfolder: `record.json` (arm-independent shape — requests, plans, final answer, in order),
`neutral_record.md` (same, with tool names/graph ids redacted — **this is what judge models are shown**, so the
judge cannot infer which arm it is scoring), `code_scores.json` (criteria decided by rule from the record — no
model call), `judge_items.json` (criteria needing a judge, with exact wording sent), `score.md` (readable sheet).
Rubrics live per-case at `benchmark/references/<case>/rubric.yaml`; criteria reference `source: documented |
external | both | protocol` and cite guideline page/quote where `source` includes `external`.

### Auditing
```bash
PYTHONPATH=src .venv/bin/python -m cdss_bench.audit benchmark/runs/<case>/<run folder>
```
Writes `audit.md` — one row per information request the model made, what was sent back, what was withheld and
why, with a human-reviewable OK/A–E error-code scheme (wrong answer, false "not documented", gave too much,
wrongly withheld, unclear wording). **Calls no model.**

### Matcher calibration
```bash
python -m cdss_bench.calibrate benchmark/matcher_calibration/<case>.yaml \
  --config keyword --config claude-sonnet-5-5@low --config claude-sonnet-5-5@high \
  --config claude-opus-5-5@low --repeat claude-sonnet-5-5@low --out benchmark/matcher_calibration/results
```
Scores candidate matchers (which model/effort routes free-text requests to answer-bank rows correctly) against a
labelled routing set, before any disclosure rules are applied. **CONFIRMED** five dated result folders already
exist under `benchmark/matcher_calibration/results/` (2026-11-30 through 2026-12-09), indicating this calibration
has been run and re-run as the matcher or routing rules changed.

### Case assets (per case, under `benchmark/references/<case_id>/`)
- `answer_bank.yaml` — the rows the disclosure engine answers from (verbatim text, action refs, keywords,
  timepoints, gating conditions). This is what §11 below modifies most.
- `question_bank.yaml` — physician-facing reference questions, tiered `relevance: critical | relevant | optional`
  and `category: A` (case documents the answer) / `category: B` (clinically indicated, case does not document it).
- `rubric.yaml` — scoring criteria, each tagged `scoring: {method: code | judge}`, `source: documented | external
  | both | protocol`, and (where external) a cited guideline with a verification status (`verified` /
  `investigator_judgment` / `needs_verification`). **CONFIRMED**: `case_002_vibrio_shrimp`'s rubric cites the AAO
  Bacterial Keratitis Preferred Practice Pattern (Rhee et al., Ophthalmology 2024, DOI in the rubric file) with
  page-checked quotes. **CONFIRMED `status: draft`** on both the rubric and question bank — not yet signed off as
  final.

### Case role: development vs. evaluation
**CONFIRMED** (`docs/answer_sheets/case_002_vibrio_shrimp.md`, and `case_role: "development"` in run manifests):
`case_002_vibrio_shrimp` is a **development case** — it was used to build and test the harness itself and is
**explicitly marked not eligible for evaluation**. Do not report benchmark numbers from this case as if they were
evaluation results; treat them as harness validation only.

---

## 8. Required external data, indexes, mappings, and other artifacts not tracked by Git

### Confirmed git-ignored (from `.gitignore`, verified not in `git ls-files`)
- `var/` (any depth) — includes the live SQLite event store (`cdss_store.sqlite3` + WAL/SHM), KG snapshots
  (`var/kg_snapshot_2026-11-04/`), demo transcripts, and **`var/.env.backup-20261027142411`** — a 266-byte
  credential backup file. **This file exists and was not read by this assistant beyond confirming its existence
  and size.** It almost certainly needs to migrate for continuity, but it is a credentials file: do not transfer
  it through any channel that logs or retains content (chat, uncredentialed cloud storage, etc.) — copy it
  directly between your own machines.
- `.mcp.json`, `.claude/settings.local.json` — machine-specific client configuration. Must be recreated per
  machine, not copied verbatim (they contain absolute paths).
- `.env`, `.env.*`, `*.pem`, `*.key`, `credentials.*`, `secrets.*` — standard secret-file patterns.
- `*.sqlite3` and WAL/SHM variants.
- `benchmark/cases/`, `cases/` — **note**: this is distinct from `benchmark/runs/` and `benchmark/references/`,
  both of which **are** tracked (see below). If you're looking for case run history after a clone and can't find
  it, check whether it was written under `benchmark/cases/` by mistake or genuinely lives under
  `benchmark/runs/`.

### Confirmed tracked in git (will transfer via `git clone`, no extra action needed)
- `exmc.dump` (1.3 MB) — see caveat below.
- `metadata/nodes/*.csv`, `metadata/relationships/*.csv` — KG CSV exports.
- `benchmark/references/`, `benchmark/runs/`, `benchmark/matcher_calibration/` (configs and results) —
  **confirmed tracked**, including full run transcripts and scores. This resolves the earlier open question about
  why case-run data didn't seem to clone: it does clone, as long as you check out the `dev` branch (§2) — the
  default `main` branch does not have it.

### Discrepancy requiring your attention
The project's own `README.md` states the Neo4j dump "is too big to be on GitHub" and points to a SharePoint
location (`INVENTORY_FILE.md` gives the same pointer, with contact `tiffhoang04@berkeley.edu` for access). But
`exmc.dump` **is** tracked in git, at 1.3 MB — small enough for GitHub. Two possibilities, **neither confirmed**:
(a) this is a smaller/placeholder dump and the authoritative one is still on SharePoint, or (b) the README is
stale and the SharePoint copy is no longer the current source. **Resolve this before treating either copy as
authoritative** — importing the wrong dump into a fresh Neo4j instance could silently give you an outdated graph
that still "works" (server starts, queries return results) but doesn't match `config/server.yaml`'s
`kg.version_label: integrated2-2026-10-26`.

### Flagged: requires authorization before external retention or transfer
- **SharePoint-hosted KG backups** (per `INVENTORY_FILE.md`) — institutional storage; access requires contacting
  the project owner (`tiffhoang04@berkeley.edu`), not something this assistant can or should retrieve.
- **`var/.env.backup-20261027142411`** and any `.env`/credential file — contains live database credentials;
  explicit human authorization and a secure transfer channel required, never committed or pasted into chat.
- **NASA/UC Berkeley CITRIS institutional affiliation** — `README.md`'s acknowledgments section identifies this as
  a NASA-collaboration research project developed through a UC Berkeley CITRIS internship. Any data-sharing
  agreement, institutional IP terms, or export-control consideration tied to that affiliation is outside what this
  assistant has visibility into. If "permanent migration to a new authorized development environment" involves a
  different institution, cloud provider, or jurisdiction than the original work, **confirm with the
  project/institutional owner that the migration itself is authorized**, independent of the technical steps in
  this document.

---

## 9. Major technical and methodological decisions made during development

**CONFIRMED** from `docs/persistence_decision.md`, `docs/cypher_security_plan.md`, `config/*.yaml` status headers,
`docs/mcp_client_setup.md`, and source comments.

1. **Event-sourced SQLite store, not JSON files** (`docs/persistence_decision.md`). Chosen over JSON for schema
   validation (Pydantic on every payload), atomic writes (`BEGIN IMMEDIATE`/WAL), concurrency safety, versioned
   migrations, and deterministic replay (`scripts/replay.py` asserts cached state == rebuilt state from the event
   log). Append-only: no UPDATE/DELETE on the `event` table; corrections are new events that supersede earlier
   ones. Every Neo4j query issued through the adapter is also logged to a `telemetry_query` table for benchmark
   reporting.

2. **Defense-in-depth Cypher security model** (`docs/cypher_security_plan.md`), seven layers: (1) dedicated
   read-only DB account, (2) `READ_ACCESS` session mode, (3) application-level guard (single statement, length
   cap, denied clauses/keywords/procedures/namespaces), (4) server-side timeout + row cap, (5) property allow-list
   projection + case-reference masking, (6) full query telemetry logging, (7) process/environment separation (the
   clinical MCP runtime has no filesystem access to case files or truth keys). Explicitly designed against six
   named threats including prompt injection via graph content and benchmark leakage.

3. **Structural vs. clinical confirmation, kept strictly separate** (`config/server.yaml`,
   `docs/mcp_client_setup.md`). `confirmatory_edge_types: [DIAGNOSES_AdD]` vs. `assessment_edge_types:
   [ASSESSES_AaD]`. Only a result from a confirmatory-edge action is *structurally eligible* as the basis of a
   CONFIRMS/EXCLUDES verdict — the server never itself decides whether a result supports that verdict; that
   judgment is always the model's, recorded as `model_inference`. Etiologies with no confirmatory-edge action in
   the KG remain diagnostically uncertain under readiness by design, not by omission.

4. **Retrospective disclosures never retroactively alter a committed plan.** `treatment_report`/`outcome_report`
   observations are recorded as history but cannot reopen or edit an already-committed prospective plan; a new
   *finding* (not a report of what was done) is what triggers reassessment. A report disclosed before any plan
   commit is flagged `contaminated_by_disclosed_treatment` rather than silently accepted — this is the mechanism
   for detecting whether a model's "decision" was actually informed by the answer.

5. **Interactive, request-driven disclosure protocol** (adopted per "mentor review 2026-11-10",
   `docs/mcp_client_setup.md`): the model receives only the opening presentation, then only what it explicitly
   requests via `information_request`. This replaced (for the default/benchmark case) an earlier
   `retrospective_benchmark` mode where the tester disclosed the case in fixed phases. Both modes still exist in
   the server (`EncounterMode` enum); `interactive_simulation` is now the default.

6. **Benchmark harness is structurally decoupled from the server implementation.** `src/cdss_bench/` imports
   nothing from `src/cdss` — it drives the server only via the MCP protocol (subprocess + stdio) and reads server
   state only via `scripts/export_run_state.py`. This is stated explicitly in code comments as deliberate, so the
   harness can't accidentally depend on (or leak through) server internals.

7. **The administration-recording tool (`rx_record_administration`) is isolated behind a separate server
   process/tier (`trusted_harness`), never combined with `clinical_llm`.** Client-supplied authorization/source
   fields on that tool are rejected outright — trust is established only by which MCP connection you have, not by
   any request parameter.

8. **Matching/disclosure never generates answer text.** `src/cdss_bench/disclosure.py` only decides *which*
   answer-bank row(s) answer a request and whether they may be disclosed yet (via `requires_answered_rows` and
   `monitoring_gate` conditions); the disclosed text is always the row's pre-written `answer`, verbatim. An LLM
   matcher is used only for routing free-text requests to row ids, never for generating clinical content.

9. **Treatment classification happens out of the tested model's sight.** In the `llm_only` arm, the model's free
   text is classified into KG-aligned treatment classes by a separate model call *after* the turn — the tested
   model is never shown the treatment-class taxonomy, to avoid leaking the answer shape.

---

## 10. Known bugs, limitations, unresolved issues, and outstanding tasks

**Distinguishing confirmed limitations (explicitly documented as such) from things I could not verify:**

### Confirmed, explicitly documented as open/incomplete
- **Read-only Neo4j account is not database-scoped.** `docs/cypher_security_plan.md` recommends scoping
  `cdss_reader` to the `integrated2` database specifically (Enterprise-only `GRANT ACCESS ON DATABASE ...`), but
  the last recorded status is that the **built-in, unscoped `reader` role** is what's actually in use. This is a
  real, standing security gap if the Neo4j instance ever hosts more than this one database.
- **Layer 7 of the Cypher security plan ("separate process/environment... Floor arm has no KG tools at all") is
  marked "design only (harness is later)"** in `docs/cypher_security_plan.md` — confirm whether `src/cdss_bench`
  (built later) actually satisfies this, or whether it's still outstanding.
- **`high_concern_candidates` in `config/readiness.yaml` is empty and explicitly marked `pending_clinical_review`**
  with `entries: []` and a comment `treat_empty_as: not_configured`. This is a deliberate placeholder, not a bug,
  but it means the "high-concern untested" readiness criterion is permanently disabled until someone populates it.
- **`procedural_action_ids` in `config/operator_profiles.yaml` are `status: pending_clinical_review_not_required_for_current_phase`** — a list of action ids awaiting clinical sign-off, currently inert because the `live`
  scenario mode (which would use them) is `active: false`.
- **`benchmark/references/case_002_vibrio_shrimp/{rubric,question_bank}.yaml` are both `status: draft`**, and the
  rubric file header states explicitly: "Investigator-developed and literature-informed; **not clinically
  validated**." Treat any benchmark scores from this case as provisional.
- **Some guideline citations in the rubric are `external_source.status: needs_verification` or
  `investigator_judgment`** rather than `verified` — i.e. not every cited guideline quote has been checked against
  the primary source yet. Check `rubric.yaml`/`question_bank.yaml` per-criterion before treating a citation as
  settled.
- **Legacy `README.md` is stale** relative to the current `src/cdss`/`src/cdss_bench` architecture (§0). It should
  be rewritten or clearly marked historical before a new developer reads it as current.
- **The `dac8245` "emergency commit because of gov shutdown"** bundled the entire benchmark tree into one commit
  with no apparent review/curation step (§2). Worth a dedicated pass to confirm nothing incomplete or
  accidentally-included rode along.

### Unverified in this session (I could not check; check these yourself)
- **Current unit test pass/fail state** — `pytest` execution was blocked by sandbox policy, not by a code issue.
  Run it first.
- **Whether `metadata/*.csv` reflects the current `integrated2` graph or an older snapshot** — a prior project
  note (not re-verified this session) suggested these CSVs might be from an older graph version.
- **Which Neo4j server version `exmc.dump` requires**, and **whether `exmc.dump` or the SharePoint-hosted dump is
  current** (§8).
- **The purpose and status of the `agents/sad-poem-recital` branch** (§2).
- **Whether `CDSS/`'s nested `.git` directory is tracked, ignored, or a stray gitlink** (§1) — resolve before it
  causes confusing `git add -A`/`git status` behavior on the new machine.
- **Whether `chainlit_ui/` is still an active part of this research pipeline** or purely legacy — I found no
  import relationship from `src/cdss`/`src/cdss_bench` to it, but did not exhaustively search for other call
  sites (e.g. shell scripts, CI config) that might launch it.

---

## 11. Recent modifications to the benchmarking information-disclosure and auditing logic

**CONFIRMED** from `git log`, `git show --stat` on the two most recent commits touching this area, and the module
docstrings themselves.

- **`1087d99` "Interactive simulation mode: request-driven disclosure, workflow stages, default mode, repo-based
  code version"** — this is the commit that introduced the current `information_request`/stage-tagged disclosure
  model into the **server** (`src/cdss/services/clinical.py`, `src/cdss/server/app.py`), plus
  `tests/test_interactive_mode.py` (221 lines) and the human-readable answer sheet
  `docs/answer_sheets/case_002_vibrio_shrimp.md`. This predates the benchmark harness's own disclosure module.

- **`dac8245` "emergency commit because of gov shutdown"** — this commit added the entire `src/cdss_bench/`
  package, including `disclosure.py` (499 lines) and `audit.py` (119 lines) **for the first time** as tracked
  files, alongside `score.py`, `calibrate.py`, `llm_matcher.py`, `treatment.py`, `session.py`, `runlib.py`,
  `run.py`, `answer_bank.py`, and their tests (`test_benchmark_matcher.py`, `test_benchmark_run.py`,
  `test_benchmark_score.py` — 834 lines of tests combined). It also updated
  `docs/answer_sheets/case_002_vibrio_shrimp.md` (+21/-lines) and `src/cdss/server/app.py` (+12/-lines) and added
  `cdss_mcp_server/scenarios/case_001/floor.json`.

**What the current disclosure/auditing logic does** (reading `disclosure.py`'s own docstring, **CONFIRMED**):
the harness-side `DisclosureSession` decides which answer-bank row(s) answer each model request and whether each
row may be disclosed yet, using matching paths tried in order and recorded on every result: `exact_action`
(KG action id matches a row), `action_by_name` (no row claims that action id, so its name is routed like free
text), `exact_intake` (structured intake field match), `keyword` (word-boundary, case-insensitive free-text
match), `treatment_question` (regex-detected questions about what treatment was given or how the patient did —
these are deliberately never answered with case content), `opening_presentation` (regex-detected questions about
facts the opening sentence already states, e.g. age/sex/laterality — answered by re-sending the opening sentence
verbatim rather than treating it as a new disclosure), and `unmatched` (falls through to a constrained LLM
fallback, or the row's default "not documented" answer). It never generates answer text itself. A `timepoint_range`
parser converts stated timepoints ("about one week", "through two weeks") into day ranges from the initial visit,
so a request for a finding at the wrong timepoint is correctly withheld or redirected.

The **auditing** logic (`audit.py`) builds a per-run `audit.md`, one row per requested item, with a fixed
human-coding scheme (OK / A wrong answer / B false "not documented" / C gave too much / D wrongly withheld / E
unclear wording) — it calls no model; it's a diffing/presentation tool over the already-recorded
request-and-answer log, meant to be read alongside the source case.

**If you are picking this work back up**, the natural next step implied by the file structure and the `draft`
status markers in §10 is: validate the `case_002_vibrio_shrimp` rubric/question bank against a clinician (or at
minimum finish the `needs_verification` guideline citations), then either promote it toward evaluation-eligible
status on a *different* case (since this one is marked development-only and ineligible), or add a second case.

---

## 12. Recommended smoke tests to verify successful migration

Run these in order. Each is read-only or isolated (writes only to `var/` or a fresh benchmark run folder), so none
will touch committed experimental results.

1. **Environment sanity**
   ```bash
   python3 --version        # expect 3.11+
   claude --version         # Claude Code CLI must be installed and authenticated — required by the benchmark harness
   .venv/bin/python -c "import cdss, cdss_bench; print('import OK')"
   ```

2. **Unit tests (no Neo4j required)**
   ```bash
   .venv/bin/python -m pytest -q
   ```
   This is the single most informative smoke test — it exercises the store, services, Cypher guard (against
   fixtures), decision cycle, prospective checkpoint, confirmatory-edge logic, and the benchmark matcher/run/score
   modules, all without a live database.

3. **KG connectivity and schema**
   ```bash
   .venv/bin/python scripts/kg_selftest.py
   ```
   Confirms the configured Neo4j database is reachable and its schema matches what the server expects. This is
   where a dump-version mismatch (§8) would most likely surface.

4. **Read-only account enforcement**
   ```bash
   .venv/bin/python scripts/verify_readonly_account.py
   ```
   Confirms the dedicated read-only account actually rejects write probes — critical before enabling
   `kg_cypher` on a new instance.

5. **Live KG tests**
   ```bash
   CDSS_LIVE_KG_TESTS=1 .venv/bin/python -m pytest -q tests/test_kg_live.py
   ```

6. **Event-sourcing integrity**
   ```bash
   .venv/bin/python scripts/replay.py
   ```
   If you migrated the existing `var/cdss_store.sqlite3`, this confirms every encounter's cached derived state can
   be rebuilt identically from its event log on the new machine (catches, e.g., a Python/Pydantic version drift
   that silently changes derivation).

7. **MCP server starts and responds**
   ```bash
   .venv/bin/python -m cdss.server --tiers clinical_llm &
   .venv/bin/python scripts/demo_client.py
   ```

8. **End-to-end locked-down case run** (exercises the full host-instruction/tool-restriction setup)
   ```bash
   CDSS_CASE_MODE=interactive_simulation scripts/run_cdss_case_claude.sh haiku
   ```
   Confirms the `claude` binary resolution logic in the wrapper script still finds a working binary on the new
   machine (§6) and that the MCP config template's paths have been correctly updated for the new filesystem.

9. **One full benchmark run, both arms, on the development case only**
   ```bash
   PYTHONPATH=src .venv/bin/python -m cdss_bench.run --case case_002_vibrio_shrimp --arm llm_only \
     --model claude-haiku-5-5 --label migration_smoke_test
   PYTHONPATH=src .venv/bin/python -m cdss_bench.run --case case_002_vibrio_shrimp --arm kg \
     --model claude-haiku-5-5 --label migration_smoke_test
   PYTHONPATH=src .venv/bin/python -m cdss_bench.score benchmark/runs/case_002_vibrio_shrimp/<new run folder>
   ```
   Use `case_002_vibrio_shrimp` for this because it is explicitly the development/harness-validation case (§7) —
   appropriate for a smoke test, not for generating any number you'd report as a result.

---

*Document generated 2026-12-11 from direct inspection of the repository on the `dev` branch (commit `dac8245`
at the time of writing). No credentials, tokens, or institutional authentication details are included. Where a
command could not be run due to sandbox restrictions in the authoring session, this is stated explicitly rather
than inferred.*
