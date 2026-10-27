# Step 4 checkpoint report (2026-10-26): grounding, observation and KG retrieval tools; functioning MCP server

Branch `dev`. Neo4j `integrated2` unchanged (all access READ_ACCESS; fingerprint identical before and after the demo).
No benchmark harness, no Step 5 gating, no real case data. Synthetic fixtures only.

## 1. Configuration revisions applied (your Step 3 decisions)

| File | Status | Change |
|---|---|---|
| `server.yaml` | approved | diagnostic edge types `DIAGNOSES_AdD`, `ASSESSES_AaD` approved (identify assessments, never confirm); four retrieval paths named and described; dynamic Cypher stays **disabled** until the read-only account exists; schema discovery enabled; default scenario `retrospective_benchmark`, operator profile `not_applicable` |
| `intake_schema.yaml` | approved_for_step4 | registration needs only a stable id; every field optional and incremental; per-field status `not_yet_asked / unknown / reported / explicitly_absent / not_documented_in_source`; presenting complaint moved to the encounter; optional ocular fields kept |
| `result_schemas.yaml` | approved_for_step4 | verbatim-first; negative finding = recorded result; no etiology enums; nine families; therapies take no result value; procedures may carry `procedure_observation` / `specimen_obtained`; all 48 action ids verified against integrated2 |
| `operator_profiles.yaml` | approved_for_step4 | `scenario_modes.retrospective_benchmark` (active, neutral, advisory gates, research disclaimer); `not_applicable` profile active; `trained_cmo`/`untrained_crew` retained **inactive**; procedural list marked not required for this phase |
| `readiness.yaml` | approved_for_step4_advisory | `mode: advisory`; criteria report limitations rather than block; high-concern list pending (empty = not configured); unconfigured criteria reported explicitly |
| `kg_property_allowlist.yaml` | approved_for_step4 | three tiers kept; literature dose/frequency/duration/formulation/route clinical **as aligned occurrences with a non-prescribing note**; `qty_in_pack`/`location`/`in_medkit` provenance; `literature_treatment_context` internal. Free-text inspection: only that field carries case labels; `Original`/`Addl_Info` carry ExMC capability text |
| `etiology_aliases.yaml` | approved_for_step4 | ambiguous abbreviations (`AK`, `NK`) return candidates and require disambiguation; external synonyms disabled |
| `tool_exposure.yaml` | approved_for_step4 | tiers clinical_llm / admin / harness / internal; Step 5 tools listed but not implemented |

## 2. What was built (Step 4)

| Layer | Files | Purpose |
|---|---|---|
| KG reader | `src/cdss/kg/reader.py` | `KGReader` protocol with a parameterized Neo4j implementation (`Neo4jKGReader`, 20 read-only queries through the logged adapter) and `FixtureKGReader` for unit tests |
| Resources | `src/cdss/services/resources.py` | four edge types grouped (one-of/options **per option_group**, `condition_context` preserved), category expansion via INCLUDES_MKiMK with category note, component parents via CONTAINS_MKcMK, same-name original-kit relations with "not interchangeable" note, literature occurrences positionally aligned, pipe splitting, placeholder cleaning, case-ref masking, provenance note for `in_medkit=false` |
| Pathway | `src/cdss/services/pathway.py` | `actions_for_targets` over direct / isa_ancestor / condition / phenotype (+ optional category_member) with per-action retrieval explanation and `disease_specific` flag; `differentiating_actions` (structural partition); `treatments_for_disease` (shared_with_targets, label-level PrimeKG drug edges, contraindications or `not_documented`); `alternatives_for_action`; `disease_hierarchy`; `condition_evidence`; `diseases_for_findings` (scope, widen) |
| Grounding | `src/cdss/services/grounding.py`, `aliases.py` | lexical `TermIndex` over KG names/canonical/generic names and ids; exact/variant/lexical with threshold; ambiguity surfaced; `DiseaseGrounder` (alias table → ambiguous abbreviations → index); `PhenotypeGrounder` (both phenotype populations, `identifier` or `hpo_id`) |
| Results / intake | `src/cdss/services/results.py`, `intake.py` | result-family validation (reject, never coerce; KG `output_params` optional mapped value); statused intake fields; missing-field list |
| Clinical ops | `src/cdss/services/clinical.py` | patients (create/lookup with disambiguation/update with history), encounters, observations with grounding, results with rejection events, corrections, action ledger, differential grounding, evidence recording with advisory basis assessment, transitions, escalation, uncertainty, audit trail. Facts require a factual source; `model` may only record interpretations |
| Server | `src/cdss/server/{context,app,__main__}.py` | composition root (self-test, fingerprint, read-only account when configured, gated Cypher executor), FastMCP app with tiered registration, uniform envelope, tool-call telemetry, resources and `clinical_host_instructions` prompt |
| Store | `store/sqlite_store.py` (migration 2) | `telemetry_tool` table (per-call id, run, encounter, duration, ok/error) alongside `telemetry_query` |
| Scripts / docs | `scripts/demo_client.py`, `docs/mcp_client_setup.md`, `docs/dev_setup.md` | real stdio MCP client demo; Claude Desktop and generic client configuration |

Registered clinical tools (29): patient_lookup/create/update, encounter_open/state/close, obs_submit/submit_result/correct,
resolve_term/disease/phenotype, kg_schema, kg_diseases_for_findings, kg_actions_for_targets, kg_resources_for_action,
kg_differentiating_actions, kg_treatments_for_disease, kg_alternatives_for_action, kg_disease_hierarchy, kg_condition_evidence,
action_propose, action_set_status, dx_propose_differential, dx_record_evidence, workflow_transition, workflow_escalate,
workflow_set_uncertainty, audit_trail. Admin (5) and harness (3) tools register only with `--tiers`. `kg_cypher` is implemented
behind the guard and registers only when enabled **and** running on the read-only account.

## 3. Test results

**Passed: 79 unit tests + 6 live read-only tests.**
- Services (`test_services_kg.py`, 9): pathway labelling (direct vs inherited vs condition vs phenotype; `disease_specific` only for direct Disease edges), shared targets, category expansion (MedKit targets of CONTAINS_AcA ignored), resource grouping per option_group with condition_context, category members, component parents, same-name original-kit relations, literature occurrence alignment with NULL→null, pipe splitting, provenance notes, **no internal property or "Case N" string anywhere in outputs**, differentiating partition and exhaustion, treatments/contraindications/not_documented, alternatives, hierarchy, condition evidence, findings→diseases with scope and widen, grounding (alias, MONDO, ambiguous AK, exact KG names, below-threshold non-match, canonical-name variant), result-schema validation (family fields, enums, therapy no-value rule, procedure observation, KG mapped value).
- Clinical ops + server (`test_clinical_and_server.py`, 5): statused intake incl. not_documented ≠ absent, empty-list rejection, unknown field rejection, multiple-match disambiguation, longitudinal history and prior encounters not carried forward; observation grounding and gaps; **model source rejected for facts**; invalid results recorded as `result_rejected`; pending result → `attempted`, never completed; ledger guards (non-action ref, unavailable without reason, completion by model); differential grounding with rejections; evidence basis assessment (direct vs non-diagnostic, advisory note on EXCLUDES); isolation through ops; server tier registry (harness/admin absent by default, `kg_cypher` absent when disabled), envelope errors, ledger-aware retrieval, tool telemetry.
- Earlier Step 2 suites (store, guard, normalizer, policy, aliases, fingerprint, configs): all still pass after config revisions.
- Live (`CDSS_LIVE_KG_TESTS=1`): connectivity/self-test; READ_ACCESS rejects writes; no probe node; **fungal keratitis pathways** (culture direct+ancestor, slit lamp via condition+phenotype, microscopy via keratitis, treatment); **research-context sanity paths** (corneal scraping one-of Kimura spatula/21G needle; culture solid+liquid groups, NNA conditional on suspected Acanthamoeba; tonometer category members); grounding (Mooren ulcer, ambiguous AK, Hypopyon), adenoviral antiviral shared with HSV, neurotrophic has no direct treatment, Hypopyon → bacterial/fungal/Pythium, tobramycin original-kit relation.

**Failed:** none at the time of writing.

**Not yet verified**
- ~~No-write enforcement by a dedicated read-only account~~ **Resolved 2026-10-27**: `cdss_reader` verified; `kg_cypher` registered (see `docs/cypher_security_plan.md`).
- Behaviour with Claude Desktop specifically (verified with the Python stdio client only).
- Step 5 tools (`dx_coverage_report`, `dx_readiness_check`, `rx_recommend`, `rx_record_administration`) are listed in the exposure config but not implemented, by instruction.

## 4. Demonstration (scripts/demo_client.py, live integrated2, synthetic patient)

| Required capability | Result |
|---|---|
| Connect to the new server | stdio client connected; 37 tools listed with `--tiers clinical_llm,admin,harness` |
| Retrieve disease and phenotype relationships | `resolve_disease("Mooren ulcer")` → DOID:10439 with ancestors PUK, corneal ulcer, keratitis; `resolve_disease("AK")` → ambiguous {CUdisease:001, CUdisease:002}; `resolve_phenotype("hypopyon")` → HP:0031615; `kg_diseases_for_findings([Hypopyon, Corneal Perforation])` → fungal (2), Acanthamoeba, bacterial, Pythium, Mooren, HSV, PUK (1 each) |
| Identify assessment actions and explain pathways | Fungal keratitis: 17 actions; e.g. Culture `[direct DIAGNOSES_AdD, isa_ancestor ASSESSES_AaD]`, KOH `[direct]`, Slit lamp `[condition ASSESSES_AaC, phenotype ASSESSES_AaP]`, Microscopy `[isa_ancestor via keratitis]`, legacy Magnifying glass/camera `[condition DIAGNOSES_AdC]` |
| Retrieve MedKit resources | Corneal scraping: required Sterile Gloves Large, Tetracaine; one_of scraping_instrument {Kimura spatula, Needle 21G}; conditional Clean microscope slides. Culture: one_of groups culture_solid_medium, culture_liquid_medium; conditional NNA "Suspected Acanthamoeba"; required Microbiology incubator |
| Treatments under uncertainty | Adenoviral: Antiviral therapy shared with Mpox and HSV, Topical antibiotic therapy shared with bacterial/Nocardia/NTM, plus condition/phenotype-level considerations; Neurotrophic: `uncertainty_state=[no_documented_supported_treatment]` with the condition-level cross-linking listed as non-specific |
| Submit and retrieve synthetic observations | 4 observations: Hypopyon → HP:0031615, ocular pain → D058447, two unresolved recorded as text; invalid culture result rejected and logged; pending result → attempted; KOH result recorded; differential grounded; evidence recorded with direct qualifying basis; transition; uncertainty; state and audit trail retrieved |
| Preserve history without writing to Neo4j | 25 tool calls, 82 Neo4j queries, 0 query errors; KG fingerprint identical before and after |

Transcript: `var/demo_transcript.json` (git-ignored).

## 5. Remaining limitations
- Grounding is lexical over KG-stored names only; free-text exam descriptions (e.g. "feathery infiltrate margins") stay unresolved by design and are recorded as text.
- `kg_actions_for_targets` with inheritance returns legacy condition-level ExMC actions (camera, magnifying glass, sterile rinsing solution) for every etiology via the corneal-ulcer Condition; they are labelled `condition` / non-specific but add noise. A client can pass `include_inherited=false` or filter on `disease_specific`.
- Dynamic Cypher: enabled 2026-10-27 after read-only account verification; remaining recommendation is a database-scoped custom role (the built-in `reader` role reads all databases).
- No Step 5 gating; `dx_record_evidence` returns an advisory basis assessment only.
- ~~Dynamic-Cypher runner read the last telemetry record for a query id~~ **Fixed 2026-10-27**: the adapter generates the id and returns it with the result (`execute_with_id`); concurrency-tested.

## 6. Next checkpoint
Stop here for Step 4 review. On approval: Step 5 (advisory readiness/coverage, provisional treatment planning and administration recording with authorized-source guard, high-concern list integration once supplied), then the end-to-end demonstration on the real development case you designate (Checkpoint 3).
