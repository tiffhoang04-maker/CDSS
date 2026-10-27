# CDSS MCP Server: Recommended Architecture and Tool Surface (Checkpoint 2 proposal)

**Status:** proposal for review. No code has been written. Branch `dev`. Date 2026-10-26.
**Inputs used:** the build specification (user message), the updated research-context document, and the verified live graph as documented in `kg_verification/KG_SCHEMA_VERIFICATION_REPORT.md` (Parts I and II). The legacy server, Charlotte's scripts and the prior proposal were **not** consulted, per instruction.

---

## 1. Specification corrections required by the verified KG

These are places where the specification, as written, would wire a tool to something that does not exist or would omit something that does. Each is a proposed amendment; none is applied without approval.

| # | Spec statement | Verified KG fact | Proposed amendment |
|---|---|---|---|
| S1 | Relationship names `ASSESSED_AaD`, `ASISSTSTREATMENT_AaD`, `DIAGNOSES_AaD` | Stored as **`ASSESSES_AaD`**, **`ASSISTSTREATMENT_AaD`**, **`DIAGNOSES_AdD`** (note `AdD`). Property is `Addl_Info`, not `Addl_info`. | Use stored spellings everywhere; a startup self-test asserts all 28 relationship types and the property keys exist. |
| S2 | `kg.actions_for_targets` retrieves via `*_AaD / *_AaC / DIAGNOSES_AdC` | The generic ophthalmic workup (slit lamp, fluorescein, visual acuity, IOP, anterior-chamber assessment, OCT, monitoring) and all supportive surgery are attached to **phenotypes** via `ASSESSES_AaP` (29) and `ASSISTSTREATMENT_AaP` (12), and to Condition 139 via `ASSESSES_AaC`. Omitting `*_AaP` drops the entire examination layer. | Add `ASSESSES_AaP` and `ASSISTSTREATMENT_AaP` to the retrieval set; add an `include_inherited` option that also follows `ISA_DiD` ancestors (Infectious keratitis carries 5 workup edges) and `CAN_MANIFEST_AS_DmC` to Condition 139. |
| S3 | `DIAGNOSES_AdC` is an action edge | 40 of 587 `DIAGNOSES_AdC` edges start at **MedKit** nodes; 11 `CONTAINS_AcA` edges end at MedKit nodes. | All action retrieval filters on the `Action` label; MedKit-sourced legacy edges are ignored for actions and ignored for resources (they are not one of the four resource relationships). |
| S4 | `dx.record_evidence` CONFIRMS/EXCLUDES requires a completed result from an action with a **diagnostic edge** | If "diagnostic edge" means `DIAGNOSES_AdD` only, four etiologies (Atopic keratoconjunctivitis, Mooren's ulcer, PUK, Neurotrophic keratitis) have **zero** such edges and could never be confirmed or excluded, so `dx.readiness_check` could never pass and `rx.recommend` would be permanently blocked for them. | Define `diagnostic_edge_types = [DIAGNOSES_AdD, ASSESSES_AaD]` in config (the KG applies the two inconsistently, Part I finding 20). With both, every one of the 13 has at least one qualifying action. Return the raw type in the evidence record. |
| S5 | Result validation uses `output_type / output_params / normal_range` from the KG | Present on 81–82 of 110 ExMC actions; **absent on all 37 benchmark actions** (and on Laboratory (Culture), Biopsy, Monitoring). | Add `config/result_schemas.yaml` with per-action overrides and a minimal default for test-type actions (proposed: `Discrete` with `[Positive, Negative, Inconclusive]`, plus optional free-text `organism`/`finding`). Therapy and procedure actions take `completed|failed` only, no result value. Requires approval at Checkpoint 2. |
| S6 | Plain-language phrase "if the KG node has one" | `phrase` exists on 81 ExMC actions only, in operator-instruction form ("Use a Slit lamp to examine crew member."). No benchmark action has one. | Keep the rule; expect `plain_language_unavailable` on all 37 benchmark actions. Do not author phrases server-side without approval. |
| S7 | `resolve.disease` uses `mondo_doid_mappings.csv` | File is **not in the repo**. The KG already stores `mondo_id` on 2,522 of 2,572 Disease nodes. Eight of the 13 etiologies have **neither** DOID nor MONDO (CUdisease:002, 004, 006, 008, 009, 010, 011 and the umbrella). | Normalization = KG `identifier`/`mondo_id` first, the mapping file second if supplied, plus **`config/etiology_aliases.yaml`** (names, abbreviations, apostrophe variants, intended MONDO/DOID where known) for the 13. The scorer uses the same module. Please supply the mapping file or confirm it is optional. |
| S8 | Diff schema report against proposal §1; read Charlotte's scripts for workflow contract | Both forbidden by your later instruction. `Fake_treat` does not exist as a label, relationship type or property. | `docs/schema_report.md` = the verified report (copied), with a short note that the proposal diff was skipped by instruction. The result-elicitation contract is taken from the KG properties directly (S5). |
| S9 | `kg.cypher(read_only_query)` alongside "all Cypher allow-listed" | Contradictory. Ad-hoc Cypher also breaks provenance accounting (arm B metric "fraction of actions with kg_fact provenance") and `contraindications: not_documented` semantics. | Ship `kg.cypher` behind `config.allow_adhoc_cypher=false`; when enabled it runs in a `READ_ACCESS` session under a read-only DB user, rejects write clauses by parse, and tags results `kg_fact` with the literal query. Disabled in benchmark mode. |
| S10 | `kg_version` on every provenance record | The KG stores no version property. | Compute a fingerprint at startup (node count, relationship count, hash of label and relationship-type counts) and combine with `config.kg_version_label`. Refuse to start if the fingerprint changes mid-encounter unless `--allow-kg-change`. |
| S11 | Spec §1 lists "Mooren ulcer" | Node is now **"Mooren's ulcer"** (DOID:10439), straight apostrophe. | Alias table (S7) covers "Mooren ulcer", "Mooren's", curly apostrophe. |
| S12 | `in_medkit` labelled "provenance" | 397/397 populated; 72 false, all `CUResource:*`. Original ciprofloxacin and tobramycin exist **only as components of Ciprodex (otic) and Tobradex**; no link to the enhanced monotherapy nodes. | Resource output gains `provenance_note` (verbatim text from the research-context doc when `in_medkit=false`) and `original_kit_equivalent` (resolved by normalized name through `CONTAINS_MKcMK`, reporting parent product and route). |
| S13 | Treatment options "as stored" | `literature_treatment_context` contains "Case 1 treatment"/"Case 2 treatment" on 4 drug nodes (benchmark hygiene). Edge strings are pipe-delimited; node lists contain the strings "NULL"/"nan". | Data-access layer masks `Case N` to "Treatment", splits pipes into lists, converts "NULL"/"nan" to `null`. Masking is logged so it is auditable. |
| S14 | `kg.diseases_for_findings` over `PRESENTS_DpS` widened by `ISA_DiD` | `PRESENTS_DpS` has 4,516 edges over 2,573 diseases; "Ocular pain" alone reaches many non-ocular diseases. Atopic keratoconjunctivitis has **no** `ISA_DiD` parent. | Add `scope` parameter: `etiology_set` (default: the 13 + Infectious keratitis + DOID keratitis/corneal-ulcer subtree) or `all`. Make widening direction explicit (`widen: none|parents|children`). Return Atopic via `etiology_class`, not hierarchy. |
| S15 | Treatment semantics per etiology | "Antiviral therapy" is one action shared by HSV, Mpox and (newly) Adenoviral, with one option list mixing HSV and mpox agents. "Topical antibiotic therapy" shared by Bacterial, Nocardia, NTM, Adenoviral. | Per-action block gains `shared_with_targets[]`; `rx.recommend` labels options as "KG-documented options for this therapy class", never as etiology-specific unless an option edge carries `condition_context`. |

Everything else in the specification is consistent with the verified graph.

---

## 2. Recommended architecture

```
┌──────────────────────────────── MCP transport (stdio; optional streamable-HTTP) ─────────────────────────────┐
│  server/tools/   patient · intake · encounter · obs · resolve · kg · action · dx · rx · workflow · audit · curation │
│  server/resources+prompts/  stages, vocabularies, profile rules, intake schema, clinical_host_instructions   │
├──────────────────────────────── domain services (pure Python, no I/O) ───────────────────────────────────────┤
│  grounding      pathway        resources        gating            derivation                                   │
│  (resolve.*)    (action        (four edge types, (readiness,       (event replay →                             │
│                 retrieval,     option groups,    evidence guard,   DerivedState)                               │
│                 inheritance,   category expand,  profile gates,                                                │
│                 partition)     provenance)       transitions)                                                  │
├──────────────────────────────── adapters ────────────────────────────────────────────────────────────────────┤
│  kg/  Cypher module (one fn per query, parameterized, READ_ACCESS, read-only user), normalizer, fingerprint  │
│  store/  Store interface → SQLite (WAL, BEGIN IMMEDIATE); tables patient, encounter, event, derived_state,   │
│          review_queue, schema_migrations; JSON bundle export                                                   │
│  config/  operator_profiles.yaml · intake_schema.yaml · result_schemas.yaml · etiology_aliases.yaml ·        │
│           readiness.yaml (incl. high_concern list, supplied by you) · prices.yaml · server.yaml               │
└──────────────────────────────── benchmark/ (separate package; imports server only via MCP client) ───────────┘
```

Design rules that follow from the KG verification:

1. **Typing by property, not label.** Resource type = `resource_type`; action = `Action` label; disease = `Disease` label; phenotype = `Phenotype` label (both populations). Never filter resources by `:MedicalSupply`/`:MedicalDevice`.
2. **Identity by `identifier`, fallback by `elementId`.** All refs passed between tools are `identifier` strings (unique across the graph, verified). Name matching is a grounding step, never an identity step. Names are normalized (case, apostrophes, possessives, whitespace).
3. **Provenance derived from identifier prefix first** (`ExMC*` original, `CU*` enhancement, `DOID`/`HP`/`D` ontology), node/edge properties second.
4. **Pathway = union, not single hop.** For an etiology: direct edges ∪ `ISA_DiD` ancestor edges (Bacterial keratitis, Infectious keratitis, keratitis) ∪ Condition-139 edges via `CAN_MANIFEST_AS_DmC` ∪ edges on the etiology's phenotypes. Every returned action states which path retrieved it (`retrieval_explanation`).
5. **Resource resolution reads four edge types**, groups `REQUIRES_ONE_OF` and grouped `HAS_RESOURCE_OPTION` **per `option_group`**, carries `condition_context` wherever it appears, expands `ResourceCategory` targets through `INCLUDES_MKiMK` and marks them `is_category=true` (Tonometer category expands only to battery and tip cover; the server must not present those as satisfying the requirement).
6. **No clinical content authored server-side.** Readiness criteria, high-concern list, intake fields, result vocabularies and plain-language text come from config you approve.
7. **Encounter facts enter only through `obs.*`**; KG facts only through `kg.*`; model text is echoed, never generated.

---

## 3. Tool surface (proposed: 41 tools in 12 groups)

Legend: ✔ as specified · ✎ modified · ✚ added · ⊖ proposed merge (your call).

**patient (3)** ✔ `patient.lookup` · ✔ `patient.create` · ✔ `patient.update`
**intake (2)** ✔ `intake.get_schema` · ✔ `intake.set_schema` (require_approval=true writes a pending schema; activation needs a second explicit call with approval token)
**encounter (4)** ✔ `encounter.open` · ✔ `encounter.state` · ✔ `encounter.events` · ✔ `encounter.close`
**obs (3)** ✔ `obs.submit` · ✎ `obs.submit_result` (validation schema = KG properties, else `result_schemas.yaml`; rejects, never coerces) · ✔ `obs.correct`
**resolve (3)** ✔ `resolve.term` · ✎ `resolve.disease` (KG ids + alias table + optional mapping file) · ✎ `resolve.phenotype` (matches `coalesce(identifier, hpo_id)` across both phenotype populations; HPO synonym expansion only if you approve)
**kg (9)**
- ✎ `kg.diseases_for_findings(finding_refs[], scope=etiology_set|all, widen=none|parents|children)` — via `PRESENTS_DpS` + `HAS_PHENOTYPE`; returns matched/unmatched per disease; no scores.
- ✎ `kg.actions_for_targets(target_refs[], stage_filter?, rel_types?, include_inherited=true, expand_categories=true)` — rel set adds `*_AaP`; per-action block §4.
- ✎ `kg.resources_for_action(action_ref)` — four groups + `option_group` + `condition_context` + category expansion + `provenance_note` + `original_kit_equivalent`.
- ✎ `kg.differentiating_actions(candidate_refs[], exclude_completed, diagnostic_edge_types=config)` — structural partition only.
- ✎ `kg.treatments_for_disease(disease_ref)` — composition of actions_for_targets(ASSISTSTREATMENT_*) + resources_for_action; adds `shared_with_targets[]`; `contraindications` from `CONTRAINDICATED_FOR` to the disease or its `ISA_DiD` ancestors, else `not_documented`.
- ✔ `kg.alternatives_for_action` · ✔ `kg.disease_hierarchy` · ✔ `kg.condition_evidence` · ✎ `kg.cypher` (gated, S9).
**action (2)** ✔ `action.propose` · ✔ `action.set_status`
**dx (4)** ✔ `dx.propose_differential` · ✎ `dx.record_evidence` (diagnostic edge set S4; distinguishes `no_kg_evidence_for` vs `kg_evidence_against`) · ✔ `dx.coverage_report` · ✔ `dx.readiness_check`
**rx (2)** ✎ `rx.recommend` (profile-gated; options as `HAS_RESOURCE_OPTION` sets with `shared_with_targets`, `provenance_note`, string-match `allergy_match_possible`; `no_documented_supported_treatment` when none — expect this for Neurotrophic keratitis) · ✔ `rx.record_administration`
**workflow (3)** ✔ `workflow.transition` · ✔ `workflow.escalate` · ✔ `workflow.set_uncertainty`
**audit (1)** ✔ `audit.trail`
**curation (1)** ✔ `curation.propose_assertion`
**meta (4) ✚** `meta.kg_version` (fingerprint, counts, self-test result) · `meta.vocabularies` (all enums; also an MCP resource) · `meta.operator_profiles` · `meta.health` (store + KG connectivity, read-only check).

⊖ Candidates for merging if you want a smaller surface: `workflow.set_uncertainty` into `workflow.transition` (uncertainty as optional field); `dx.coverage_report` into `encounter.state(sections=["coverage"])`; `kg.treatments_for_disease` into `kg.actions_for_targets` with `rel_types=[ASSISTSTREATMENT_*]` plus a `with_resources` flag. I recommend keeping them separate for the benchmark's tool-call accounting, where distinct intents should be countable.

MCP resources: `cdss://stages`, `cdss://vocabularies`, `cdss://operator-profiles`, `cdss://intake-schema`, `cdss://kg-version`. Prompt: `clinical_host_instructions` (ask-don't-assume; everything via `obs.*`; never state an ungiven result; surface `uncertainty_state` verbatim; treat `provenance_note` as mandatory to relay).

---

## 4. Per-action structured block (spec §6 with additions)

Spec fields retained verbatim. Additions, all derived from verified data:

| Field | Source |
|---|---|
| `provenance_tier` | `kg_fact` for everything retrieved from Neo4j |
| `kg_identifier`, `origin` | `identifier`; `ExMC` vs `CornealUlcerBenchmark` from prefix + `source_origin`/`origin` |
| `plain_language_phrase` or `plain_language_unavailable` | `phrase` (81 ExMC actions) |
| `result_schema` | `output_type/output_params/normal_range` or `result_schemas.yaml` entry, with `result_schema_source: kg|config|none` |
| `shared_with_targets[]` | other Disease/Condition/Phenotype nodes this action has the same rel-type to (S15) |
| per resource: `resource_type`, `is_category`, `category_members[]`, `option_group`, `condition_context`, `in_medkit` (provenance), `provenance_note`, `original_kit_equivalent`, `resource_availability` (ledger, default `unknown`) | four edge types + `INCLUDES_MKiMK` + `CONTAINS_MKcMK` |
| `workflow_stage` | `early_action`/`is_monitoring` when present; else from rel-type (`ASSESSES_*`→assessment, `DIAGNOSES_*`→differential, `ASSISTSTREATMENT_*`→treatment); surgical/medical split from a small approved config list, not inferred |
| `retrieval_explanation` | `{target_ref, rel_type, via: direct|isa_ancestor|condition_139|phenotype}` |

`supporting_evidence` carries `Original`, `Addl_Info`, `condition_context`, `source`/`source_origin` exactly as stored (after S13 normalization).

---

## 5. Gates, concretized against the KG

- **Evidence guard.** `CONFIRMS`/`EXCLUDES` requires ≥1 basis event that is a `result` with `result_documentation_status=result_recorded` for an action having a `DIAGNOSES_AdD` or `ASSESSES_AaD` edge (config S4) to the disease **or to one of its `ISA_DiD` ancestors inside the etiology scope** (so a positive culture recorded against "Infectious keratitis" can support, but not confirm, a child; confirm needs the child's own edge or an organism-level result — rule to be approved).
- **Readiness.** As specified, with `high_concern_candidates` read from `readiness.yaml` (you supply). Discriminator exhaustion uses `kg.differentiating_actions` with the configured edge set. Never emits probabilities.
- **Profile gates.** `operator_profiles.yaml` keyed by profile; each tool consults `gate(profile, tool, context)`. `untrained_crew`: `rx.recommend` output carries `expert_review_required`; treatment-stage transition blocked until an acknowledged escalation event exists; procedural actions (config list of action ids, e.g. CUAction:012 corneal scraping, 011 debridement, all surgical CU actions) carry `operator_capability: not_assessed`.
- **No-KG-write assertion.** Driver sessions use `READ_ACCESS`; tests also run under a read-only Neo4j user and assert a write attempt fails. **I need you to create that user** (e.g. role `reader` on `integrated2`); I will not run DBMS commands.
- **Legal transitions.** `intake → assessment → differential → treatment → monitoring → follow_up → closure`; `escalation` reachable from any stage; monitoring via re-proposal of `is_monitoring` actions or any action with `general_monitor`, plus `Monitoring` (ExMCaction:114) options.

---

## 6. Data model (spec §3 adopted; two additions)

Adopted as written: Patient, Encounter, Event (append-only, `seq`, `supersedes_event_id`), DerivedState (replay-derived, cached), the four status vocabularies, SQLite WAL with `BEGIN IMMEDIATE`, `scripts/replay.py`, JSON bundle export. Additions: event type `result_rejected` (so refused submissions are auditable without entering state) and `kg_fingerprint` on every `kg`-sourced event payload. `docs/persistence_decision.md` will record why SQLite is chosen (JSON files fail the concurrency and atomicity criteria).

---

## 7. Benchmark harness notes (built after Checkpoint 3)

Adopted as specified. KG-driven refinements: (a) scorer normalizes through the same alias module as `resolve.disease`; (b) add an `etiology_class` match tier alongside exact and ISA-parent tiers, because the ISA parent of most etiologies is the "Infectious keratitis" umbrella while Nocardia/NTM roll up to Bacterial keratitis; (c) premature-certainty uses the configured diagnostic edge set; (d) fabrication detection is string-level against disclosures plus (arm B) tool payloads, with the adjudication column left blank as specified; (e) the dev-case guard list must include whatever `cdss_mcp_server/scenarios/case_001` is, if it is a development case. Provider adapter: Anthropic, OpenAI-compatible, Ollama, model strings from config.

---

## 8. Implementation checkpoints and order of work

| Step | Deliverable | Gate |
|---|---|---|
| 1 ✅ | Schema verification (done; `kg_verification/` → copied to `docs/schema_report.md`) | ⏸1 passed |
| 2 | Repo skeleton, `kg/` Cypher module + normalizer + fingerprint + startup self-test (asserts S1 spellings), `store/` SQLite + replay + export, unit tests for replay determinism and no-write | — |
| 3 | `patient.*`, `intake.*`, default `intake_schema.yaml`, `result_schemas.yaml` default, `etiology_aliases.yaml`, `operator_profiles.yaml` | **⏸2: approve intake schema, result-schema default, alias table, profile rules, diagnostic-edge set, high-concern list** |
| 4 | `resolve.*`, `obs.*`, `kg.*` with per-action block; tests for grounding refusals and resource grouping on the five sanity paths | — |
| 5 | `action.*`, `dx.*`, `rx.*`, `workflow.*`, `audit.*`, `curation.*`; guard tests (invalid result rejected; EXCLUDES without diagnostic edge rejected; `unavailable` without reason rejected; profile blocking) | — |
| 6 | End-to-end retrospective encounter on one development case via a real MCP client; README with Claude Desktop and generic configs | **⏸3: demo review** |
| 7 | `benchmark/`: disclosure agent, provider adapter, runner, scorer, report | — |
| 8 | Dry run on one development case, both arms | — |
| 9 | Hand over run command for withheld cases | — |

---

## 9. Open questions (answers needed before Step 3)

1. **Model strings and providers** for the two evaluated LLMs.
2. **HPO synonym expansion:** match phenotypes only against names/`hpo_id` stored in the KG, or also against external HPO synonyms? (External expansion needs an HPO file you supply; the KG stores no synonyms.)
3. **High-concern candidate list** for `dx.readiness_check` (I will not invent one).
4. **Diagnostic edge set:** approve `[DIAGNOSES_AdD, ASSESSES_AaD]` (S4), and whether ancestor edges may *confirm* or only *support*.
5. **Default result schema for benchmark actions** (S5) and whether culture/PCR results may carry a free-text organism field.
6. **Read-only Neo4j user** for `integrated2` (name/password) for the no-write tests.
7. **`mondo_doid_mappings.csv`**: supply it, or confirm KG `mondo_id` + alias table suffices.
8. **Development case list** and whether `cdss_mcp_server/scenarios/case_001/floor.json` is one of them (I have not opened it).
9. **`kg.cypher`**: keep gated-off by default as proposed?
10. **Tool merges** in §3 ⊖: keep separate (recommended) or merge?
