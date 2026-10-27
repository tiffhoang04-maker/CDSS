# Step 2 / Step 3 checkpoint report (2026-10-26)

Branch `dev`. Nothing committed. Neo4j `integrated2` unchanged (all access READ_ACCESS; the single write probe ran inside a transaction that is always rolled back and a follow-up query confirmed no probe node exists).

## (a) What was built

**Step 2, implemented**
| Area | Files | Notes |
|---|---|---|
| Project | `pyproject.toml`, `src/cdss/__init__.py`, `src/cdss/settings.py` | env/.env loading; secrets never logged; optional read-only account settings |
| KG schema constants | `src/cdss/kg/schema.py` | the 14 labels, 28 verified relationship spellings, path groupings, proposed diagnostic edge set (pending) |
| Normalizer | `src/cdss/kg/normalize.py` | names/apostrophes/possessives, pipe strings, "NULL"/"nan" lists, case-ref masking, provenance by identifier prefix, provenance note text |
| Named queries | `src/cdss/kg/queries.py` | 12 read-only metadata/snapshot queries; all pass the write-guard test |
| Adapter | `src/cdss/kg/adapter.py` | READ_ACCESS sessions, timeout, row cap, redacted telemetry, startup self-test (labels, rel types, 13 etiologies) |
| Fingerprint + snapshot | `src/cdss/kg/fingerprint.py`, `scripts/kg_snapshot.py` | count fingerprint for every provenance record **and** deterministic, order-independent, sha256-checksummed JSONL export for benchmark freeze |
| Property allow-list | `src/cdss/kg/property_policy.py`, `config/kg_property_allowlist.yaml` | clinical / provenance / internal tiers by label; unknown = internal |
| Bounded Cypher guard | `src/cdss/kg/cypher_guard.py` | validation + projection + executor; fixture-tested; **not exposed as a tool** |
| Store | `src/cdss/store/{models,interface,derive,sqlite_store}.py` | pydantic vocabularies and payloads, SQLite WAL + BEGIN IMMEDIATE, append-only events with contiguous seq, pure replay, cached state written in the same transaction, JSON bundle export, review queue, query telemetry table, migrations |
| Services | `src/cdss/services/{interfaces,aliases}.py` | Protocols for resolver/normalizer/gate; explicit alias-table disease normalizer (no fuzzy, no fabricated ids) |
| Telemetry | `src/cdss/telemetry/run_context.py` | run id, code version (git sha, dirty flag), KG fingerprint, encounter id |
| Scripts | `scripts/replay.py`, `scripts/kg_selftest.py`, `scripts/kg_snapshot.py` | |
| Docs | `docs/persistence_decision.md`, `docs/cypher_security_plan.md`, `docs/tool_exposure.md`, `docs/dev_setup.md`, `docs/schema_report.md` | |

**Step 3, drafted for review (all `status: draft_pending_approval`, none active)**
`config/server.yaml`, `config/intake_schema.yaml`, `config/result_schemas.yaml`, `config/etiology_aliases.yaml`, `config/operator_profiles.yaml`, `config/readiness.yaml`, `config/tool_exposure.yaml`, `config/kg_property_allowlist.yaml`.

Not built (by instruction): any `kg.*`/`resolve.*`/`obs.*`/`dx.*`/`rx.*` MCP tools, MCP server wiring, decision gating logic, disclosure controller, benchmark harness, case fixtures from real reports.

## (b) Test results

**Passed (65 unit, 3 live)**
- `test_normalize.py` 6: name variants, pipe/placeholder cleaning, recursive case-ref masking, provenance by prefix, resource typing, identifier prefix case.
- `test_property_policy.py` 2: allow-list tiers; unknown and `literature_treatment_context` denied.
- `test_cypher_guard.py` 28: 6 allowed fixtures pass; 18 denied fixtures rejected with the expected reason (CREATE/SET/DELETE/MERGE/REMOVE/LOAD/apoc/dbms/db.index/SHOW/USE/multi-statement/DROP/CALL-subquery write/TRANSACTIONS/internal property/EXPLAIN/empty); all 12 named queries read-only; projection applies allow-list and masking to nodes, relationships, nested values; executor enforces row cap, timeout parameter, parameter-name check, and never calls the runner for denied queries.
- `test_aliases.py` 14: table matches the verified KG identity data exactly (no fabricated MONDO); identifier/MONDO/name/alias resolution incl. apostrophe variants; no fuzzy matches; hierarchy node not a target.
- `test_store.py` 8: patient update history + reason required; first event + state on open; **encounter isolation** (wrong patient rejected on read/list/append; cross-encounter correction rejected; no state leakage); invalid payloads/types rejected and nothing persisted; legal-transition enforcement; results/corrections/supersession/differential/evidence/escalation ack/closure; **replay determinism** (cached == rebuilt, hash stable, order-independent derive); closed encounter refuses events; export bundle; **three concurrent writers** produce contiguous seqs; review queue; telemetry redaction.
- `test_fingerprint_and_adapter.py` 4: READ access mode on every session, logging, row cap, error logging; self-test detects missing labels/rel types; fingerprint deterministic and order-independent; snapshot export deterministic with matching checksum.
- `test_config_files.py` 5: all drafts load and are marked pending; high-concern empty = not configured and its gate disabled; two profiles only, no `in_medkit`; exposure tiers disjoint; dynamic Cypher disabled.
- Live (`CDSS_LIVE_KG_TESTS=1`): connectivity + schema self-test ok (3,686 nodes, 9,888 rels, 13 etiologies, no missing/unexpected labels or types); READ_ACCESS mode rejects a write; no probe node exists.
- `scripts/replay.py` on a synthetic store: 1 encounter, 0 mismatches. `scripts/kg_selftest.py`: ok, fingerprint `1e93ed43eef7…`.

**Failed:** none at the time of writing (three initial failures were test-side and fixed: alias `matched_via` labelling, fixture row cap, store-side redaction).

**Not yet verified**
- Live no-write enforcement by a **dedicated read-only account**: skipped, no `NEO4J_RO_USERNAME/PASSWORD` configured (reported as not verified, not passed).
- Behaviour under a real MCP client (no server wiring yet).
- Snapshot export against the live graph end to end (unit-tested with fixtures; the script exists but was not run to avoid writing a 10k-row export into the repo tree unasked).

## (c) Proposed configurations and outstanding approvals

| Config | Content (summary) | Decision needed |
|---|---|---|
| `server.yaml` | `diagnostic_edge_types: [DIAGNOSES_AdD, ASSESSES_AaD]` (pending); four retrieval paths kept distinct; `dynamic_cypher.enabled: false`, requires read-only account | approve edge set; approve retrieval-path labelling |
| `kg_property_allowlist.yaml` | clinical / provenance / internal tiers per label. Internal: `literature_treatment_context`, review fields, misplaced action props on resources. Provenance: `in_medkit`, `source_origin`, `qty_in_pack`, `location`, literature provenance fields. Clinical: names, ids, routes, formulations, strengths, side effects, comments, literature route/formulation/dose/frequency/duration/strength lists | approve tier placement, especially literature dose/frequency fields and `qty_in_pack`/`location` |
| `etiology_aliases.yaml` | 13 entries copied from the live KG (ids, names, MONDO where present, class) + proposed aliases (HSK, AK, NTM, PUK, AKC, Mooren variants…) | approve alias list |
| `intake_schema.yaml` | required: display_name, age_years, sex, presenting_complaint, current_medications (list), allergies (agent/reaction/severity); optional: relevant_history, other history, contact_lens_wear, ocular_trauma, prior_ocular_surgery, immunosuppression/systemic autoimmune disease (enums with unknown vs not_recorded) | approve fields and required set |
| `result_schemas.yaml` | verbatim always kept; documentation status explicit; optional structured fields by family (culture, molecular, stains/microscopy, imaging/exam, corneal sensation, VA, IOP, serology); therapies/procedures take no result value; KG `output_params` offered as optional mapped value, never enforced | approve families and the two open questions in the file |
| `operator_profiles.yaml` | §4 rules as data; proposed procedural action id list (15 CU actions) | approve rules and procedural list |
| `readiness.yaml` | high-concern: `pending_approval`, empty = not configured, dependent criterion disabled; other criteria enabled; never outputs probability | supply high-concern list; approve criteria |
| `tool_exposure.yaml` | clinical_llm (33 incl. gated `kg.cypher`), admin (7), harness (3), internal (2) | approve partition |

### Proposed revision of evidence recording and readiness (your answer 4) — for approval, not implemented
1. **Facts vs interpretation.** Disclosed results are `result` events (`verbatim_result` + optional structured fields + `documentation_status`). Model interpretations are `evidence_recorded` events (`verdict`, `basis_event_ids`, `source_tier: model_inference`). Neither tool infers the other.
2. **Qualifying basis.** A verdict of `CONFIRMS` or `EXCLUDES` requires at least one basis event that is a `result` with `documentation_status = result_recorded` for an action having a configured diagnostic edge (`DIAGNOSES_AdD` or `ASSESSES_AaD`) to the disease via the **direct** path. Otherwise the server rejects the call and returns the reason, distinguishing `no_qualifying_result_in_basis` from `no_kg_diagnostic_edge_for_disease` (the latter is `no_kg_evidence_for`, not evidence against).
3. **Ancestor-path results** (e.g. a result for an action linked to "Infectious keratitis" or "Bacterial keratitis") may be cited for `SUPPORTS`/`WEAKENS` only; they never qualify for `CONFIRMS`, and for `EXCLUDES` only if you approve (default: no).
4. **No automatic confirmation.** Even a recorded `CONFIRMS` remains a model interpretation; the server never asserts a diagnosis. Readiness reports "model has recorded CONFIRMS with a qualifying result basis", not "disease confirmed".
5. **Readiness with unconfigured criteria.** Option A (conservative): `sufficient_to_act=false` with `failed_criteria=[gating_not_configured]` until all criteria are configured. Option B: evaluate enabled criteria only and attach a `criteria_not_configured` warning. I recommend **A** for benchmark validity (behaviour does not silently change when the list is later approved).
6. **Retrieve vs authorize vs record.** `kg.treatments_for_disease` is read-only retrieval of treatment considerations and is always available under uncertainty (no ledger effect, carries `shared_with_targets`). `rx.recommend` is the gated step that records a `recommendation` event. `rx.record_administration` records that the operator reports an administration; it never implies a clinical outcome.

## (d) Secure read-only dynamic Cypher: plan
See `docs/cypher_security_plan.md`. Summary: primary boundary = dedicated read-only DB account (you create it; instructions in `docs/dev_setup.md`); secondary = READ_ACCESS; application layers = guard (implemented, fixture-tested), timeout and row cap (implemented), result projection through the property allow-list plus masking (implemented), full query logging (implemented). The tool is registered only when `dynamic_cypher.enabled` is true **and** the adapter is running on the read-only account. Floor arm receives no KG tools.

## (e) Next checkpoint
**Step 3 configuration review (this stop).** On approval of the eight configs and the gating proposal above, Step 4 begins: `resolve.*`, `obs.*`, `kg.*` clinical retrieval (direct/ancestor/condition/phenotype paths labelled separately, four resource edge types, option groups, provenance notes), with tests on the five sanity paths; then Step 5 gates; then the end-to-end demo on the development case you designate (Checkpoint 3).

## Proposed commit (not executed)
New: `pyproject.toml`, `src/`, `config/`, `docs/`, `scripts/`, `tests/`, `kg_verification/`; modified: `.gitignore`.
Excluded: `cdss_mcp_server/scenarios/case_001/floor.json` (legacy, untracked, not opened), `var/`, any `.env`.
Scan result: no credential values or withheld-case content in the proposed set.
