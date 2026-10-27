# Enhanced ExMC Knowledge Graph: Schema and Clinical Coverage Verification Report

> **Document status.** Part I (sections 1–10, appendices A–D) is the original Checkpoint 1 report of 2026-10-25 and is preserved verbatim as the baseline. **Part II (sections 11–15)** is the targeted re-verification of 2026-10-26 performed after the KG owner applied five high-priority corrections and issued the updated research-context document. Where Part I and Part II disagree, **Part II reflects the live `integrated2` database.**

---

# Part I. Baseline verification (2026-10-25)

**Checkpoint 1 deliverable.** Read-only inspection of Neo4j database `integrated2`.
**Date:** 2026-10-25. **Branch:** `dev`. **Graph was not modified.**

---

## 1. Scope, method, and environment

| Item | Value |
|---|---|
| Neo4j server | Neo4j Kernel 2026.07.0, Enterprise edition, Cypher 5 and Cypher 25 |
| Database | `integrated2` (via `cdss_mcp_server/.env`, bolt on 127.0.0.1:7687) |
| Access mode | All sessions opened with `READ_ACCESS`; no write clauses were issued |
| Nodes | 3,687 |
| Relationships | 9,881 |
| Node labels | 14 |
| Relationship types | 28 |
| Constraints | **None** (no uniqueness or existence constraints) |
| Indexes | Two token LOOKUP indexes only (default); **no property indexes, no full-text indexes** |

Method: every label, label combination, relationship type, endpoint-label pattern, node property key, and relationship property key was enumerated with aggregate Cypher. The 13 etiologies were then traced individually. The research-context document was used only to decide *what to look for*; everything stated below about the graph is from the dump itself. Query helper: `kg_verification/kg_query.py`.

Withheld evaluation cases and truth keys were not accessed. The previous MCP server code and legacy scripts were not read (only `.env` was read for connection settings).

---

## 2. Node layer

### 2.1 Label combinations (actual, not declared)

| Label set | Count | Role | Identifier scheme |
|---|---|---|---|
| `Disease` | 2,573 | PrimeKG/DOID disease ontology plus 13 enrichment nodes | `DOID:*` (2,560), `CUdisease:*` (1), **none** (12) |
| `Symptom`+`Phenotype` | 329 | PrimeKG symptom layer (MeSH) | `D*` MeSH (318), `C*` (1), none (10) |
| `Condition` | 160 | ExMC Exploration Medical Condition List | `ExMCcondition:N` (all) |
| `Action` | 147 | Clinical actions (ExMC 110 + benchmark 37) | `ExMCaction:N` (110), `CUAction:NNN` (37) |
| `MedKit`+`Drug` | 117 | Medications | `ExMCmedkit:N` (86), `CUResource:NNN` (31) |
| `MedKit`+`MedicalSupply` | 72 | Consumables (original ExMC only) | `ExMCmedkit:N` |
| `MedKit`+`MedicalDevice` | 71 | Devices (original ExMC only) | `ExMCmedkit:N` |
| `MedKit`+`ResourceCategory` | 68 | Grouping nodes (e.g. "Antibiotic", "Tonometer") | `ExMCmedkit:N` |
| `Phenotype` only | 51 | HPO phenotypes (PrimeKG + benchmark) | `HP:*` (32), none (19) |
| `MedKit` only | 42 | **41 benchmark resources + 1 orphan** | `CUResource:NNN` (41), `ExMCmedkit:66` (1) |
| `GapReport` | 30 | NASA HRR knowledge gaps | numeric "1.01" style |
| `MedKit`+`ClinicalUseCategory` | 15 | Use-case groupings (e.g. "Eye") | `ExMCmedkit:N` |
| `MedKit`+`ProcedureOrWorkflow` | 6 | Procedure bundles | `ExMCmedkit:N` |
| `MedKit`+`KitOrContainer` | 5 | Physical kits | `ExMCmedkit:N` |
| `MedKit`+`Drug`+`MedicalSupply` | 1 | Mixed | `ExMCmedkit:N` |

Key observation: **`MedKit` is a super-label for every resource node** (397 nodes), original or enhanced. Original ExMC resources carry a second type label; the 41 benchmark-added non-drug resources do **not** carry a second label and expose their type only through the `resource_type` property (values `MedicalSupply`, `MedicalDevice`). Benchmark-added drugs (31) *do* carry `Drug`. Any query that filters on `:MedicalSupply` or `:MedicalDevice` labels will silently miss the 41 benchmark resources (slit lamp, culture media, stains, PCR platform, etc.). Use `resource_type` for typing.

### 2.2 Node properties by label (coverage out of label count)

**Disease (2,573):** `name` 2,573; `identifier` 2,561; `mondo_id` 2,523; `etiology_class` 12; `source_origin` 1 ("corneal ulcer enrichment"). Names from DOID are lowercase; the 12 enrichment nodes are Title case.

**Condition (160):** `name`, `identifier` 160; `roadmap_url`/`is_roadmap` 82; `likelihood` 50; `number_of_events` 49; `mapped_entity_type`/`ontology_id`/`ontology_source` 42; `notes` 32; `mondo_id` 23.

**Action (147):** `name`, `identifier`, `original_exmc` 147; `source_origin` 113; `is_action` 101; `duration` 89; `output_type`/`action_priority` 82; `phrase`/`output_params` 81; `canonical_name` 47; `origin` 34; `is_category` 11; `early_action`/`is_monitoring` 8; `output_format`/`general_monitor` 5; `normal_range` 4.
Split by origin:

| Group | n | phrase | output_params | duration | priority | is_category | `origin` | `source_origin` |
|---|---|---|---|---|---|---|---|---|
| ExMCaction | 110 | 81 | 81 | 89 | 82 | 11 | 0 | 110 |
| CUAction | 37 | **0** | **0** | **0** | **0** | 0 | 34 | 3 |

The 37 benchmark actions have no executable metadata (no phrase, output params, duration, priority). Provenance is stored as `origin="CornealUlcerBenchmark"` on 34 of them and as `source_origin="CornealUlcerBenchmark"` on the other 3 (CUAction:036, 037, 038). `canonical_name` is present on 47 actions and differs from `name` on 15 (e.g. "Slit lamp" → "Slit-lamp examination", "Laboratory (Culture)" → "Microbiological culture", "Ophthalmoscope" and "Fundus camera" both → "Fundus examination").

**MedKit (397) and subtypes:** `name`, `identifier`, `in_medkit`, `resource_type` 397; `source_origin` 356; `qty_in_pack`/`location` 225; `generic_name` 117; `route_of_use` 98; `strength_volume` 97; `unit` 96; `is_category` 94; `side_effects` 88; `drugbank_id` 86; `corneal_ulcer_enriched` 42; `literature_*` block 41 (`literature_source_origin`, `literature_treatment_context`, `literature_route_of_use`, `literature_formulation`, `literature_dose`, `literature_frequency`, `literature_duration`, `literature_strength_volume`, `literature_evidence_level`, `literature_occurrence_count`); `comments` 31; `formulation` 1; `review_status`/`review_reason` 1.
Almost all multi-valued fields are **Neo4j lists** (`route_of_use`, `strength_volume`, `unit`, `location`, `qty_in_pack`, `drugbank_id`, every `literature_*` except `literature_source_origin` and `literature_occurrence_count`). Lists are positionally aligned across the `literature_*` fields (index i of `literature_route_of_use` pairs with index i of `literature_formulation`, etc.). Placeholder strings are present inside lists: the literal string `"NULL"` in `literature_dose` (40 nodes), `literature_frequency` (39), `literature_duration` (37), `literature_strength_volume` (33), `literature_formulation` (29), `literature_treatment_context` (6), `literature_route_of_use` (3); the literal string `"nan"` in `route_of_use`, `strength_volume`, `unit` (7 MedicalSupply nodes each).

**Phenotype (380 total, two populations):**
- `Symptom`+`Phenotype` (329): `identifier` = MeSH `D*` (319), `hpo_id` present on 136, `clinical_type` 10, `prime_phenotype` 2.
- `Phenotype` only (51): `identifier` = `HP:*` on 32; the other 19 have **no `identifier`** and carry the HPO code only in `hpo_id` (15) or have neither (4: "Corneal Stromal Infiltrate", "Corneal epithelial necrosis", "Persistent epithelial defect", "Peripheral Corneal Ulcer", "Wreath-like anterior stromal infiltrates" — see §7). `clinical_type` (23) values: "objective sign", "subjective symptom", "sign/symptom", "subjective symptom/sign", "objective sign / complication". `source`="PRIME" (32), `source_origin`="PrimeKG" (8) or "CornealUlcerBenchmark".

**GapReport (30):** `identifier`, `name` only. Not clinically relevant to this project.

### 2.3 Orphan nodes (degree 0)

| Label | Count | Examples |
|---|---|---|
| Condition | 31 | Celestial dust exposure, Cerumen impaction, Grief reaction, … |
| MedKit only | 3 | **"Local" (ExMCmedkit:66, `resource_type=NeedsReview`, `review_status=orphan_candidate`)**, Keratoprosthesis implant (CUResource:032), Needle 27G (CUResource:034) |
| MedKit+Drug | 2 | Calcifediol (CUResource:045), Paricalcitol (CUResource:059) |
| Symptom+Phenotype | 1 | Corneal Epithelial Edema (hpo HP:6001182) |

Five of these orphans are corneal-ulcer enrichment nodes that were created but never linked. Mometasone (ExMCmedkit:277) is flagged `corneal_ulcer_enriched=true` with literature fields but has no action-resource edge (only legacy drug-disease edges).

---

## 3. Relationship layer

### 3.1 All 28 relationship types: direction, endpoints, count, properties, origin

Suffix convention: `_XyZ` encodes source/target type letters (A=Action, D=Disease, C=Condition, P=Phenotype, S=Symptom, MK=MedKit, GR=GapReport). The suffix is **not always honored** (see DIAGNOSES_AdC, CONTAINS_AcA).

| Type | Direction (src → dst) | Count | Rel. properties (coverage) | Layer |
|---|---|---|---|---|
| `PRESENTS_DpS` | Disease → Symptom/Phenotype | 4,516 | none | PrimeKG |
| `HAS_ChGR` | Condition → GapReport | 1,138 | none | ExMC |
| `CONTRAINDICATED_FOR` | Drug → Disease (803), Drug → Condition (46) | 849 | `source`="PRIME" (all) | PrimeKG |
| `DIAGNOSES_AdC` | **Action → Condition (547); MedKit → Condition (40)** | 587 | `Original` (all), `Addl_Info` (205) | ExMC |
| `RESEMBLES_DrD` | Disease → Disease | 501 | none | PrimeKG |
| `ISA_DiD` | Disease → Disease (child → parent) | 379 | none | DOID + enrichment |
| `INDICATED_FOR` | Drug → Disease (312), Drug → Condition (21) | 333 | `source`="PRIME" | PrimeKG |
| `ASSISTSTREATMENT_MKaC` | MedKit (any subtype) → Condition | 324 | `Original` (all) | ExMC |
| `INCLUDES_MKiMK` | Category MedKit → item MedKit | 316 | none | ExMC |
| `TREATS_MKtC` | MedKit → Condition | 235 | `Original` (all), `route_type` list (102), `Addl_Info` (12) | ExMC |
| `OFF_LABEL_FOR` | Drug → Disease (106), Drug → Condition (8) | 114 | `source`="PRIME" | PrimeKG |
| `CONTAINS_AcA` | **Action → Action (100); Action → MedKit (11)** | 111 | `action_priority` (83) | ExMC |
| `MAPSTO_CmD` | Condition → Disease | 75 | none | integration |
| `HAS_PHENOTYPE` | Disease → Phenotype (62+3), Condition → Phenotype (10) | 75 | `source`="PRIME" (33); `source_origin`+`ontology_source` (11); none (31) | PrimeKG + enrichment |
| `REQUIRES_RESOURCE` | Action → MedKit | 66 | none (64); `source_origin`,`route_of_use`,`formulation` (2); `strength_volume` (1) | **enhancement** |
| `HAS_RESOURCE_OPTION` | Action → MedKit | 54 | `source_origin` (44), `route_of_use` (37), `formulation` (22), `strength_volume` (17), `option_group` (11), `condition_context` (5) | **enhancement** |
| `MAPSTO_CmS` | Condition → Symptom | 51 | none | integration |
| `ASSESSES_AaP` | Action → Phenotype | 28 | none | enhancement |
| `DIAGNOSES_AdD` | Action → Disease | 21 | none | enhancement |
| `ASSISTSTREATMENT_AaD` | Action → Disease | 20 | none | enhancement |
| `CONTAINS_MKcMK` | MedKit → MedKit (component) | 16 | none | ExMC |
| `ASSESSES_AaD` | Action → Disease | 16 | none | enhancement |
| `CAN_MANIFEST_AS_DmC` | Disease → Condition | 13 | none | enhancement |
| `ASSISTSTREATMENT_AaP` | Action → Phenotype | 13 | none | enhancement |
| `ASSISTSTREATMENT_AaC` | Action → Condition | 10 | `Original` (9) | ExMC + enhancement |
| `REQUIRES_ONE_OF` | Action → MedKit | 9 | `option_group` (all), `condition_context` (3) | **enhancement** |
| `ASSESSES_AaC` | Action → Condition | 8 | none | enhancement |
| `CONDITIONAL_RESOURCE` | Action → MedKit | 3 | `condition_context` (all) | **enhancement** |

No parallel duplicate edges exist (no (src, type, dst) triple occurs more than once).

### 3.2 Direction rules confirmed

- All clinical-action edges point **from the Action to the clinical target**: `Action -[ASSESSES_*|DIAGNOSES_*|ASSISTSTREATMENT_*]-> Disease|Condition|Phenotype`.
- All resource-dependency edges point **from the Action to the resource**: `Action -[REQUIRES_RESOURCE|REQUIRES_ONE_OF|HAS_RESOURCE_OPTION|CONDITIONAL_RESOURCE]-> MedKit`.
- Drug-disease edges point **from the Drug**: `Drug -[INDICATED_FOR|OFF_LABEL_FOR|CONTRAINDICATED_FOR]-> Disease|Condition`.
- Legacy resource-condition edges point **from the resource**: `MedKit -[TREATS_MKtC|ASSISTSTREATMENT_MKaC|DIAGNOSES_AdC]-> Condition`.
- Hierarchy: `ISA_DiD` child → parent; `CONTAINS_AcA` parent → child; `INCLUDES_MKiMK` category → item; `CONTAINS_MKcMK` kit → component.
- Disease-to-ExMC bridge: `Disease -[CAN_MANIFEST_AS_DmC]-> Condition` (13 edges, all target "Corneal ulcer" ExMCcondition:139); `Condition -[MAPSTO_CmD]-> Disease` (75, incl. Corneal ulcer → DOID:8463).

### 3.3 Semantic irregularities in edge usage

1. **`DIAGNOSES_AdC` has 40 non-Action sources** (ResourceCategory 20, MedicalSupply 18, Drug 1, ProcedureOrWorkflow 1). E.g. `Fluorescein Strip -[DIAGNOSES_AdC]-> Corneal ulcer`, `Cotton Swab -[DIAGNOSES_AdC]-> Corneal ulcer`. Resources are acting as actions.
2. **`CONTAINS_AcA` has 11 MedKit targets**: "Examination Tool" contains Fluorescein Strip; "Physical Tool" contains Iodine, BZK Wipe, Lubricant, Eye Anesthetic, Gloves, Cotton Swab, Bandages, Cyclopentolate, Non-Sterile Gloves, and the "IV Insertion & Fluid Administration" workflow. Mixed action/resource containment.
3. **Several ExMC Action nodes are named after instruments or supplies**: "Slit lamp" (ExMCaction:65), "Fundus camera" (ExMCaction:29), "Ophthalmoscope", "Otoscope", "stethoscope", "Magnifying glass", "Sterile rinsing solution", "Eye spud". The enhancement then added true resource nodes with the same names: `Slit lamp` CUResource:001 and `Fundus camera` CUResource:002. The action node now `REQUIRES_RESOURCE` the resource node of the same name (Slit lamp → Slit lamp). Name-based lookup across labels is ambiguous for these.
4. **`Fluorescein Strip` (ExMCmedkit:228) carries action properties** (`is_action=true`, `phrase="Use a fluorescein strip."`, `action_priority`, `duration`) on a MedicalSupply node, while the benchmark added a separate `Fluorescein staining` Action (CUAction:018) that `REQUIRES_RESOURCE` it. Two representations of one act.
5. **`Slit lamp -[ASSISTSTREATMENT_AaP]-> Iris atrophy`** is the only ASSISTSTREATMENT edge from a purely diagnostic instrument; it is almost certainly a mis-typed ASSESSES edge.
6. **`condition_context` is not confined to `CONDITIONAL_RESOURCE`.** It also appears on 5 `HAS_RESOURCE_OPTION` edges (e.g. HSV PCR assay "HSV suspicion"; Monitoring options "IOP follow-up") and 3 `REQUIRES_ONE_OF` edges (e.g. Sabouraud agar "Fungal suspicion"). Conversely `option_group` appears on `HAS_RESOURCE_OPTION` (11) as well as `REQUIRES_ONE_OF` (9). The four edge types therefore overlap in how they express conditionality and grouping; the research-context definitions are honored in spirit, but a consumer must read both properties on all four types.
7. **Multi-valued relationship properties are pipe-delimited strings**, not lists: e.g. `route_of_use="Ophthalmic | Topical / ophthalmic"`, `formulation="Eye drops | Ointment"`, `strength_volume="0.1% | 0.03%"`. This differs from node-level lists.
8. **Provenance key inconsistency on edges**: PrimeKG edges use `source`; enhancement edges use `source_origin`; ExMC edges use `Original` / `Addl_Info` (the original spreadsheet text). `HAS_PHENOTYPE` mixes `source` (33), `source_origin`+`ontology_source` (11) and nothing (31).

---

## 4. The corneal-ulcer enhancement layer: how it is encoded

| Element | Encoding found |
|---|---|
| Etiology nodes | 12 new `Disease` nodes (no `identifier`; `etiology_class` set; `mondo_id` on 5) + 1 reused DOID node (`herpes simplex virus keratitis` DOID:0080158, `etiology_class="viral"` added) |
| Umbrella | New `Disease` "Infectious keratitis" (`CUdisease:infectious_keratitis`), ISA → `keratitis` DOID:4677 |
| Bridge to ExMC | Each of the 13 → `CAN_MANIFEST_AS_DmC` → Condition "Corneal ulcer" (ExMCcondition:139) |
| Actions | 37 new `Action` nodes `CUAction:001-038` (no 025) + 7 reused ExMC actions given etiology edges (Biopsy, Laboratory (Culture), PCR testing, Microscopy, drug susceptibility, gram stains, IOP device) and 6 reused for Condition-139 assessment/monitoring (Slit lamp, Fundus camera, Visual acuity charts, Monitoring, Ophthalmoscope, MRI) |
| Resources | 41 `CUResource:001-041` non-drug (label `MedKit` only) + 31 `CUResource:042-072` drugs (`MedKit`+`Drug`) ; 11 original ExMC drugs annotated `corneal_ulcer_enriched=true` with `literature_*` fields |
| Phenotypes | ~29 HPO/benchmark phenotypes linked via `HAS_PHENOTYPE` (objective signs, 42 edges) and `PRESENTS_DpS` (symptoms, 20 edges) |
| Action→phenotype | `ASSESSES_AaP` (28) and `ASSISTSTREATMENT_AaP` (13) |
| Action→resource | `REQUIRES_RESOURCE` 66, `HAS_RESOURCE_OPTION` 54, `REQUIRES_ONE_OF` 9, `CONDITIONAL_RESOURCE` 3 (132 edges, 92 distinct resources) |
| Provenance markers | Node: `origin`/`source_origin`="CornealUlcerBenchmark", `source_origin`="Corneal ulcer case literature", `source_origin`="corneal ulcer enrichment", `corneal_ulcer_enriched=true`, `in_medkit=false`, `original_exmc=false`. Edge: `source_origin`="CornealUlcerBenchmark" |

No `CONTAINS_AcA` hierarchy exists for CU actions; they are flat.

### 4.1 Research-context validation examples

| Claim to check | Result |
|---|---|
| Corneal scraping has Kimura spatula / 21G needle alternatives | **Confirmed.** `Corneal scraping (CUAction:012) -[REQUIRES_ONE_OF {option_group:"scraping_instrument"}]-> Kimura spatula, Needle 21G`. Also `REQUIRES_RESOURCE` Sterile Gloves Large and Tetracaine (0.5%, 15 mL), and `CONDITIONAL_RESOURCE` Clean microscope slides ("If preparing specimen for microscopy"). |
| Culture involves condition-specific media | **Confirmed.** `Laboratory (Culture) (ExMCaction:39) -[REQUIRES_ONE_OF]->` Blood agar (`culture_solid_medium`, "Routine bacterial culture"), Sabouraud agar (`culture_solid_medium`, "Fungal suspicion"), BHI / Cooked meat / Thioglycollate broths (`culture_liquid_medium`); `-[CONDITIONAL_RESOURCE {condition_context:"Suspected Acanthamoeba"}]->` Non-nutrient agar; `-[REQUIRES_RESOURCE]->` Microbiology incubator. Two option groups exist on one action, so "one of" must be evaluated **per `option_group`**, not per action. |
| HAS_RESOURCE_OPTION carries route/dose/formulation | **Partially.** Drug options carry `route_of_use` (37/54), `formulation` (22), `strength_volume` (17). No dose or frequency on edges; those exist only in node-level `literature_dose`/`literature_frequency` lists, which are mostly the string "NULL". |
| Grouping/category nodes are not tangible items | **Confirmed and relevant.** Two option/requirement edges target `ResourceCategory` nodes: `IOP device -[REQUIRES_RESOURCE]-> Tonometer (category)` which `INCLUDES_MKiMK` only Tonometer Battery and Tonometer Tip Cover; `Ophthalmoscope -[HAS_RESOURCE_OPTION]-> Panoptic (category)` → Panoptic Handle/Bulb/Head. `Monitoring -[HAS_RESOURCE_OPTION]-> Tonometer (category)`. |

---

## 5. `in_medkit` and provenance

| Population | `in_medkit` | `source_origin` | n |
|---|---|---|---|
| Original ExMC resources (all subtypes) | `true` | "NASA medkit contents and reference PDF" | 325 |
| Benchmark non-drug resources (`MedKit` only) | `false` | **null** | 41 |
| Benchmark drugs (`MedKit`+`Drug`) | `false` | "Corneal ulcer case literature" | 31 |

- `in_medkit` is present on **all 397** resource nodes; there are no nulls, so the "missing" case in the research context does not arise in this dump.
- 72 resources have `in_medkit=false`; all are `CUResource:*`. No original ExMC resource is marked false.
- The 41 benchmark non-drug resources lack any `source_origin`; their provenance is inferable only from the `CUResource` identifier prefix and `in_medkit=false`.
- Among the 92 distinct resources attached to actions via the four enhancement edge types, **70 are `in_medkit=false`** and 22 are original. Diagnostic actions for the 13 etiologies depend almost entirely on enhanced resources (see §6.3: every etiology-level diagnostic action has zero original-kit resources).
- Original-kit ophthalmic drugs (route "Eye"/"Ophthalmic"): Carboxymethylcellulose, Cyclopentolate, Erythromycin (ointment), Hypromellose, Mineral oil/petrolatum, Moxifloxacin, Olopatadine, Tetracaine, Tobramycin (ExMCmedkit:318, no strength), Tobradex, Tropicamide. Of these, only Moxifloxacin, Olopatadine and Tropicamide are wired to benchmark therapy actions. **Erythromycin, Tobramycin (ExMCmedkit:318), Tobradex and Cyclopentolate are in the original kit but have no `HAS_RESOURCE_OPTION` edge**; Cyclopentolate is reachable only through "Physical Tool" CONTAINS_AcA and the "Eye" use category.
- **Duplicate drug identities across provenance:** `Tobramycin` exists as ExMCmedkit:318 (original, route Ophthalmic) and CUResource:067 (enhanced, with literature fields and the HAS_RESOURCE_OPTION edge). `Ciprofloxacin` exists as ExMCmedkit:319 (original) and CUResource:049 (enhanced). The enhanced copies are the ones linked to therapy actions, so a naive reading will report tobramycin and ciprofloxacin as "not in the original medkit" even though generic equivalents are.

Per the research context: all resources are retrievable regardless of `in_medkit`; the server must attach the provenance note for `in_medkit=false` resources and must maintain a separate `resource_availability` field (default unknown) that is never derived from `in_medkit`. The dump supports this: the data needed (identifier prefix, `in_medkit`, `source_origin`, `literature_source_origin`) is present.

---

## 6. Clinical coverage across the 13 etiologies

### 6.1 Identity table

| # | Etiology (node `name`) | `identifier` | `mondo_id` | `etiology_class` | ISA parents | → Condition 139 |
|---|---|---|---|---|---|---|
| 1 | herpes simplex virus keratitis | DOID:0080158 | MONDO:0015288 | viral | Infectious keratitis, keratitis | yes |
| 2 | Bacterial keratitis | **none** | none | bacterial | Infectious keratitis, keratitis | yes |
| 3 | Fungal keratitis | **none** | MONDO:0033821 | fungal | Infectious keratitis, keratitis | yes |
| 4 | Nocardia keratitis | **none** | none | bacterial | Infectious keratitis, Bacterial keratitis | yes |
| 5 | Acanthamoeba keratitis | **none** | MONDO:0005629 | protozoal | Infectious keratitis, keratitis | yes |
| 6 | Pythium keratitis | **none** | none | oomycete | Infectious keratitis, keratitis | yes |
| 7 | Nontuberculous mycobacterial keratitis | **none** | none | bacterial | Infectious keratitis, Bacterial keratitis | yes |
| 8 | Adenoviral keratitis | **none** | none | viral | Infectious keratitis, keratitis | yes |
| 9 | Mpox keratitis | **none** | none | viral | Infectious keratitis, keratitis | yes |
| 10 | Atopic keratoconjunctivitis | **none** | MONDO:0015599 | allergic_inflammatory | **none** | yes |
| 11 | Mooren ulcer | **none** | MONDO:0001032 | noninfectious_inflammatory | Peripheral ulcerative keratitis | yes |
| 12 | Neurotrophic keratitis | **none** | MONDO:0015290 | neurotrophic | keratitis | yes |
| 13 | Peripheral ulcerative keratitis | **none** | none | **none** | keratitis | yes |

Notes: Only HSV keratitis has a stable identifier. PUK has no `etiology_class`, so filtering on that property returns 12, not 13. Atopic keratoconjunctivitis is not in the keratitis ISA tree. A second node "Mooren's ulcer" (DOID:10439, same MONDO:0001032) exists from DOID with a single edge (ISA → corneal ulcer DOID:8463) and no clinical links; the two Mooren nodes are not connected. None of the 13 reaches DOID `corneal ulcer` (DOID:8463) through ISA; the only bridge to corneal-ulcer concepts is `CAN_MANIFEST_AS_DmC` → ExMC Condition 139, which itself `MAPSTO_CmD` → DOID:8463.

### 6.2 Coverage matrix

Counts are direct edges on the etiology node. "Dx" = `DIAGNOSES_AdD`, "Assess" = `ASSESSES_AaD`, "Tx" = `ASSISTSTREATMENT_AaD`, "Phen" = `HAS_PHENOTYPE` + `PRESENTS_DpS`, "Drug opts" = distinct drugs reachable via Tx action → `HAS_RESOURCE_OPTION` (in original kit / total), "Direct drug" = PrimeKG `INDICATED_FOR`/`OFF_LABEL_FOR`/`CONTRAINDICATED_FOR` edges.

| Etiology | Dx | Assess | Tx | Phen | Drug opts (orig/total) | Direct drug edges |
|---|---|---|---|---|---|---|
| HSV keratitis | 1 | 1 | 1 | 2 | 1/5 | 10 CONTRAINDICATED (steroids, lidocaine, bacitracin) |
| Bacterial keratitis | 4 | 1 | 2 | 4 | 3/13 | 0 |
| Fungal keratitis | 5 | 0 | 4 | 8 | 2/8 (+2 procedures) | 0 |
| Nocardia keratitis | 2 | 0 | 2 | 2 | 3/13 | 0 |
| Acanthamoeba keratitis | 3 | 1 | 1 | 14 | 0/2 | 0 |
| Pythium keratitis | 1 | 0 | 1 (surgical) | 3 | 0/0 | 0 |
| NTM keratitis | 2 | 1 | 1 | 1 | 2/11 | 0 |
| Adenoviral keratitis | 1 | 0 | **0** | 3 | 0/0 | 0 |
| Mpox keratitis | 2 | 0 | 1 | 3 | 1/5 | 0 |
| Atopic keratoconjunctivitis | **0** | **0** | 3 | 8 | 3/9 | 0 |
| Mooren ulcer | **0** | 1 | 1 | 5 | 1/4 | 0 |
| Neurotrophic keratitis | **0** | 1 | **0** | 3 | 0/0 | 0 |
| Peripheral ulcerative keratitis | **0** | 1 | 1 | 5 | 0/3 | 0 |

### 6.3 Per-etiology detail

**1. HSV keratitis.** Dx: PCR testing (ExMCaction:60; option HSV PCR assay "HSV suspicion"). Assess: Serology/antigen testing (REQUIRES_ONE_OF serology kit or ANA kit). Tx: Antiviral therapy → Acyclovir (ophthalmic drops, enhanced), Trifluridine (ophthalmic, enhanced), Valacyclovir (systemic, **original kit**), Cidofovir (IV, enhanced), Tecovirimat (oral, enhanced). Phenotypes: Corneal Perforation, Corneal erosion only (no dendritic ulcer, no decreased sensation on this node). PrimeKG contraindications are the only etiology-specific safety signal in the graph: Dexamethasone, Hydrocortisone, Tobradex, Ciprodex, Fluticasone, Bacitracin, four lidocaine products. Note: Antiviral therapy is shared with Mpox and the option list does not distinguish which antiviral suits which virus (Tecovirimat/Cidofovir are mpox agents; Trifluridine/Acyclovir are HSV agents) — only `condition_context` on the PCR assay edge discriminates.

**2. Bacterial keratitis.** Richest diagnostic pathway: Culture, PCR, Sequencing, TOF mass spectrometry; Assess via gram stains. Tx: Topical antibiotic therapy (11 options: Moxifloxacin and Levofloxacin in original kit; Amikacin, Chloramphenicol, Ciprofloxacin, Colistin, Gatifloxacin, Gentamicin, Rifampicin, Sulfisoxazole, Tobramycin enhanced) and Systemic antibiotic therapy (Bactrim original; Ceftezole enhanced). Phenotypes: Corneal Stromal Infiltrate, Hypopyon, Ocular pain, Red eye. ISA children: Nocardia, NTM.

**3. Fungal keratitis.** Dx: Culture (Sabouraud "Fungal suspicion"), KOH wet-mount, Confocal microscopy, Biopsy, Sequencing. Tx: Topical antifungal (Natamycin, Amphotericin B, Voriconazole enhanced; Fluconazole original), Systemic antifungal (Fluconazole original; Itraconazole, Ketoconazole, Voriconazole enhanced), Intracameral/intrastromal therapy (Amphotericin B, Voriconazole, Vancomycin enhanced; Fluconazole original; requires Needle 25G + Syringe 10 mL, both original), Posterior chamber wash. Phenotypes (8) include Corneal epithelial necrosis, Raised IOP, Persistent epithelial defect.

**4. Nocardia keratitis.** Dx: Culture, Sequencing. Tx: Topical + Systemic antibiotic therapy (same shared option lists as bacterial; no Nocardia-specific weighting such as amikacin preference is encoded on edges). Phenotypes: Corneal Stromal Infiltrate, **Wreath-like anterior stromal infiltrates** (unique discriminator, assessable by Slit lamp). No Giemsa/acid-fast link despite Giemsa staining existing as an action (it assesses "Infectious keratitis" only).

**5. Acanthamoeba keratitis.** Dx: Culture (NNA conditional "Suspected Acanthamoeba"), PCR, Biopsy. Assess: Confocal microscopy. Tx: Topical antiamoebic therapy → PHMB, Propamidine (both enhanced; no original-kit option). 14 phenotypes, the largest set, but 10 of them are PrimeKG-inherited morphology terms (Abnormal cornea morphology, Iris atrophy, Punctate opacification…) rather than the classic ring infiltrate / radial keratoneuritis / disproportionate pain pattern. Decreased Corneal Sensation and Photophobia are present.

**6. Pythium keratitis.** Dx: PCR only. Tx: Anterior vitrectomy only (surgical); **no drug options at all** (no linezolid/azithromycin, no antifungal link despite clinical overlap). Phenotypes: Corneal Perforation, Stromal Infiltrate, Hypopyon. Thinnest infectious pathway.

**7. NTM keratitis.** Dx: Acid-fast/Kinyoun staining (unique discriminator), Culture. Assess: gram stains. Tx: Topical antibiotic therapy (shared list; Amikacin present but not flagged as NTM-preferred). Phenotype: Corneal Stromal Infiltrate only.

**8. Adenoviral keratitis.** Dx: PCR (Multiplex respiratory virus PCR assay, "Viral differential"). **No treatment action, no assessment action.** Phenotypes: Photophobia, Purulent Eye Discharge, Red eye. Only etiology with no Tx link.

**9. Mpox keratitis.** Dx: PCR, Culture. Tx: Antiviral therapy (shared with HSV; Tecovirimat/Cidofovir are the relevant options). Phenotypes: Corneal erosion, Decreased Corneal Sensation, Persistent epithelial defect.

**10. Atopic keratoconjunctivitis.** **No Dx or Assess action.** Tx: Anti-allergic ocular therapy (Cromolyn, Olopatadine, both original kit), Corticosteroid therapy (Dexamethasone original; Fluorometholone, Prednisolone, Triamcinolone enhanced), Immunomodulatory therapy (Tacrolimus, Cyclophosphamide, Dapsone enhanced). 8 phenotypes incl. Ocular Pruritus, Palpebral Edema, Epiphora, Blurred Vision. Not in the keratitis ISA tree; only reachable via `CAN_MANIFEST_AS_DmC` or `etiology_class`.

**11. Mooren ulcer.** Assess: Autoimmune/rheumatologic evaluation (ANA kit / serology kit options). Tx: Corticosteroid therapy. **No Dx edge.** Phenotypes: Peripheral Corneal Ulcer, Decreased Corneal Thickness, Conjunctival Hyperemia, Corneal Perforation, Ocular pain. ISA → Peripheral ulcerative keratitis (correct clinically). Mooren and PUK share 5/5 phenotypes and the same assessment action; the graph cannot discriminate them except that PUK links to Immunomodulatory therapy while Mooren links to Corticosteroid therapy.

**12. Neurotrophic keratitis.** Assess: Corneal sensation assessment (Corneal esthesiometer, enhanced). **No Dx, no Tx.** Phenotypes: Decreased Corneal Sensation, Corneal erosion, Epiphora. No link to Therapeutic contact lens placement, Amniotic membrane transplantation, lubricants, or tarsorrhaphy-type actions, although those actions exist.

**13. Peripheral ulcerative keratitis.** Assess: Autoimmune/rheumatologic evaluation. Tx: Immunomodulatory therapy. **No Dx**, no `etiology_class`, no `mondo_id`. Phenotypes identical to Mooren.

**Umbrella "Infectious keratitis"** has 5 `ASSESSES_AaD` edges (Giemsa staining, Culture, PCR, Sequencing, drug susceptibility) and no phenotypes. "keratitis" (DOID:4677) has `ASSESSES_AaD` from Microscopy and Tele-ophthalmology does not link to any of the 13 (it links only to Eye Penetration).

### 6.4 Shared vs. unique actions

| Action | Etiologies linked (Dx/Assess/Tx) |
|---|---|
| Polymerase chain reaction (PCR) testing | HSV, Bacterial, Acanthamoeba, Pythium, Adenoviral, Mpox (+ Infectious keratitis) |
| Laboratory (Culture) | Bacterial, Fungal, Nocardia, Acanthamoeba, NTM, Mpox (+ Infectious keratitis) |
| Topical antibiotic therapy | Bacterial, Nocardia, NTM |
| Sequencing / molecular identification | Bacterial, Fungal, Nocardia (+ Infectious keratitis) |
| Biopsy | Acanthamoeba, Fungal |
| Confocal microscopy | Acanthamoeba (assess), Fungal (dx) |
| gram stains | Bacterial, NTM |
| Antiviral therapy | HSV, Mpox |
| Corticosteroid therapy | Atopic, Mooren |
| Immunomodulatory / immunosuppressive therapy | Atopic, PUK |
| Autoimmune / rheumatologic evaluation | Mooren, PUK |
| Systemic antibiotic therapy | Bacterial, Nocardia |
| Unique: Acid-fast staining (NTM), KOH wet-mount (Fungal), TOF-MS (Bacterial), Serology/antigen (HSV), Corneal sensation assessment (Neurotrophic), Topical antiamoebic (Acanthamoeba), Anti-allergic ocular (Atopic), Anterior vitrectomy (Pythium), Topical/Systemic antifungal, Intracameral therapy, Posterior chamber wash (Fungal) |

### 6.5 Condition-level (ExMC) pathway for "Corneal ulcer" (ExMCcondition:139)

In-edges: `ASSESSES_AaC` from Anterior chamber assessment, Fluorescein staining, Fundus camera, IOP device, Monitoring, OCT, Slit lamp, Visual acuity charts (8); `ASSISTSTREATMENT_AaC` from Corneal cross-linking; `DIAGNOSES_AdC` from Magnifying glass, Ophthalmoscope, Sterile rinsing solution, camera (Actions) and Cotton Swab, Fluorescein Strip (resources); `TREATS_MKtC` from categories Antibiotic ("Antibiotic topical ophthalmic solution…", route_type ophthalmic/topical) and Pain Reliever; `ASSISTSTREATMENT_MKaC` from Bandages; PrimeKG drug edges (INDICATED: Tobradex, Ciprodex, Dexamethasone, Hydrocortisone; OFF_LABEL: Bacitracin, Lisinopril; CONTRAINDICATED: four lidocaine products). Out-edges: `HAS_PHENOTYPE` → 4 PrimeKG corneal phenotypes (incl. "Juvenile epithelial corneal dystrophy", "Map-dot-fingerprint corneal dystrophy", which are noise for this use case); `MAPSTO_CmD` → DOID:8463; 10 `HAS_ChGR`.

Other eye Conditions (Eye Abrasion 137, Eye Chemical Burn 157, Eye Penetration 138, Eye infection 9) have only legacy MedKit/Action edges and no bridge to the 13 etiologies.

### 6.6 Generic workup actions not tied to any etiology

Slit lamp, Fluorescein staining, Visual acuity charts, IOP device, Anterior chamber assessment, OCT, Fundus camera, Monitoring are linked to Condition 139 and to phenotypes, but **not** to any etiology via `ASSESSES_AaD`. Corneal scraping (CUAction:012) `ASSESSES_AaD` → Infectious keratitis only. Likewise the supportive/surgical actions (Therapeutic contact lens, Amniotic membrane, Tissue adhesive, Keratoplasty, Corneal debridement, Lid revision, Cycloplegic therapy, Corneal cross-linking) link to **phenotypes** (Corneal Perforation, Persistent epithelial defect, etc.) or to Condition 139, not to etiologies. Enucleation and Evisceration have resource edges only and no clinical target at all. Cataract extraction `ASSISTSTREATMENT_AaD` → a non-corneal disease.

Implication: etiology-level traversal alone under-reports the workup; the complete pathway for any etiology is the union of (etiology edges) ∪ (Condition 139 edges) ∪ (phenotype-mediated edges via the etiology's phenotypes).

---

## 7. Phenotype layer for the 13 etiologies

29 distinct phenotype nodes are linked to the 13 etiologies.

| Discriminating power | Phenotypes |
|---|---|
| Shared by ≥5 | Corneal Perforation (6), Ocular pain (6), Corneal Stromal Infiltrate (5) |
| Shared by 3–4 | Corneal erosion (4), Conjunctival Hyperemia, Decreased Corneal Sensation, Hypopyon, Persistent epithelial defect, Red eye (3 each) |
| Shared by 2 | Decreased Corneal Thickness, Epiphora, Peripheral Corneal Ulcer (Mooren+PUK), Photophobia, Visual loss |
| Unique to one etiology | Wreath-like anterior stromal infiltrates (Nocardia); Corneal epithelial necrosis, Raised IOP (Fungal); Purulent Eye Discharge (Adenoviral); Ocular Pruritus, Palpebral Edema, Blurred Vision (Atopic); Abnormal anterior chamber/cornea/corneal epithelium/posterior segment morphology, Iris atrophy, Punctate opacification, Corneal Stromal Edema, Corneal ulceration (Acanthamoeba, mostly PrimeKG-inherited) |

**Assessability:** 17 of the 29 have at least one `ASSESSES_AaP` action (Slit lamp covers 11). **12 have none**: Conjunctival Hyperemia, Corneal epithelial necrosis, Epiphora, Iris atrophy (mis-typed as ASSISTSTREATMENT from Slit lamp), Ocular Pruritus, Ocular pain, Palpebral Edema, Peripheral Corneal Ulcer, Photophobia, Punctate opacification, Purulent Eye Discharge, Red eye. Most of these are history/inspection findings, so a "how do I elicit this finding" query will return nothing for them.

**Identifier inconsistency within the phenotype layer:**
- Two populations with different id schemes: MeSH `D*` in `identifier` for Symptom+Phenotype nodes; HPO in `identifier` for 32 pure Phenotype nodes but only in `hpo_id` for 24 benchmark-added nodes (e.g. Hypopyon, Corneal Perforation, Corneal erosion carry `hpo_id` and **no `identifier`**).
- 5 phenotype nodes have **no ontology code at all**: Corneal Stromal Infiltrate, Corneal epithelial necrosis, Persistent epithelial defect, Peripheral Corneal Ulcer, Wreath-like anterior stromal infiltrates.
- Same HP code on multiple nodes elsewhere in the graph (Syncope, Arrhythmia, Thromboembolism), showing the MeSH and HPO populations were never reconciled; no corneal case found, but "Abnormal corneal epithelium morphology" (HP:0011495) is the only etiology phenotype where `identifier` and `hpo_id` both exist and agree.
- Edge type used for phenotype depends on provenance, not semantics: `HAS_PHENOTYPE` for benchmark/PrimeKG objective signs (42), `PRESENTS_DpS` for symptoms (20). Both must be traversed.

---

## 8. Identifier and naming summary

| Space | Pattern | Notes |
|---|---|---|
| Disease | `DOID:n` (2,560), `CUdisease:slug` (1), none (12) | `mondo_id` secondary (2,523); 13 MONDO ids are shared by two DOID nodes (incl. Mooren) |
| Condition | `ExMCcondition:n` | `mondo_id` on 23; `ontology_id` (HPO/MONDO) on 42 |
| Action | `ExMCaction:n`, `CUAction:nnn` | `canonical_name` on 47 |
| Resource | `ExMCmedkit:n`, `CUResource:nnn` | `drugbank_id` list on 86 original drugs; none on enhanced drugs |
| Symptom | MeSH `Dnnnnnn` | `hpo_id` on 136 |
| Phenotype | `HP:nnnnnnn` or none | see §7 |
| GapReport | "n.nn" string | — |

Name collisions that matter for the corneal-ulcer domain (case-insensitive, across labels):
`Corneal ulcer` (Condition 139 vs Disease DOID:8463) · `Slit lamp` (Action vs CUResource) · `Fundus camera` (Action vs CUResource) · `Tobramycin` (ExMCmedkit:318 vs CUResource:067) · `Ciprofloxacin` (ExMCmedkit:319 vs CUResource:049) · `Mooren ulcer` vs `Mooren's ulcer` · `Otoscope`/`Stethoscope` (Action vs MedKit). Case differs systematically (DOID lowercase, enrichment Title case). No uniqueness constraints exist on `identifier` or `name`, so nothing in the database prevents further collisions.

---

## 9. Consolidated list of limitations and inconsistencies

Severity: **H** = will produce wrong or missing answers if not handled; **M** = degrades quality or precision; **L** = cosmetic / hygiene. "Handle" = server must work around; "KG fix" = recommend correction by the KG owner (not performed here).

| # | Finding | Sev | Handle / KG fix |
|---|---|---|---|
| 1 | 12 of 13 etiology nodes have no `identifier`; PUK also lacks `etiology_class` and `mondo_id` | H | Handle: address etiologies by `elementId` or exact `name`; KG fix: assign `CUdisease:*` ids and set `etiology_class` on PUK |
| 2 | 41 benchmark resources carry only `MedKit` label; type is in `resource_type` only | H | Handle: type by `resource_type`, never by label; KG fix: add subtype labels |
| 3 | Duplicate Mooren nodes (enhanced "Mooren ulcer" vs DOID "Mooren's ulcer"), unlinked | M | Handle: merge on `mondo_id` at read time; KG fix: `SAME_AS` or merge |
| 4 | Duplicate Tobramycin and Ciprofloxacin (original vs enhanced nodes); therapy edges point only at the enhanced copies | H | Handle: reconcile by `generic_name`/name so original-kit provenance is reported correctly |
| 5 | Adenoviral keratitis has no treatment action; Neurotrophic keratitis has no treatment; Pythium has no drug therapy; Atopic has no diagnostic/assessment; Mooren/PUK/Neurotrophic have no `DIAGNOSES_AdD` | H | Handle: report gaps explicitly ("no KG-documented treatment"), never fill from model knowledge silently; KG fix: add literature-backed edges |
| 6 | Mooren vs PUK indistinguishable by phenotypes; HSV vs Mpox share one undifferentiated Antiviral therapy option list | M | Handle: surface `condition_context` and literature_treatment_context; KG fix: add discriminating phenotypes / per-etiology option edges |
| 7 | Generic workup actions (slit lamp, fluorescein, VA, IOP, AC assessment, OCT, Monitoring) and supportive procedures are linked to Condition 139 or phenotypes, not to etiologies | H | Handle: pathway retrieval must union etiology, Condition-139 and phenotype-mediated edges |
| 8 | Enucleation, Evisceration have no clinical target; Keratoprosthesis implant, Needle 27G, Calcifediol, Paricalcitol are orphans; Mometasone enriched but unlinked | L | Handle: expose via resource search; KG fix: link or remove |
| 9 | `condition_context` and `option_group` appear across HAS_RESOURCE_OPTION, REQUIRES_ONE_OF and CONDITIONAL_RESOURCE; Laboratory (Culture) has two option groups | M | Handle: evaluate "one-of" per `option_group`; read both properties on all four edge types |
| 10 | Two requirement/option edges target `ResourceCategory` nodes (Tonometer, Panoptic) whose `INCLUDES_MKiMK` children are accessories, not the instrument | M | Handle: expand categories and label them as categories; do not present "Tonometer Battery" as satisfying the tonometer requirement |
| 11 | Multi-valued edge properties are pipe-delimited strings; node properties are lists; placeholder strings "NULL"/"nan" inside lists | M | Handle: normalize at the data-access layer |
| 12 | `Slit lamp -[ASSISTSTREATMENT_AaP]-> Iris atrophy` is a mis-typed edge | L | KG fix |
| 13 | Legacy `DIAGNOSES_AdC` from resource nodes and `CONTAINS_AcA` to resource nodes; Fluorescein Strip has action properties; several ExMC actions are named as instruments | M | Handle: treat `Action` label as the only executable-action signal; treat `MedKit` as resource regardless of `is_action` |
| 14 | Provenance keys vary: `source` (PrimeKG), `source_origin` (enhancement), `origin` (34 CU actions), `Original`/`Addl_Info` (ExMC); 41 CUResources have no `source_origin` | M | Handle: derive provenance from identifier prefix first, properties second |
| 15 | 12 of 29 etiology phenotypes have no assessing action; 5 have no ontology code; 24 have HPO only in `hpo_id` | M | Handle: match phenotypes by `coalesce(identifier, hpo_id)` and by normalized name |
| 16 | PrimeKG inheritance adds noisy phenotypes (e.g. corneal dystrophies on Condition 139; morphology abstractions on Acanthamoeba) and a 48-item `RESEMBLES_DrD` differential around DOID corneal ulcer that includes only 1 of the 13 (HSV) | L | Handle: rank enhancement-origin phenotypes above PrimeKG-inherited ones; do not use RESEMBLES_DrD as the etiology differential |
| 17 | Only HSV keratitis and DOID `corneal ulcer` have drug contraindication edges; no contraindications for fungal (steroids), Acanthamoeba, etc. | M | Handle: state that safety data is limited to PrimeKG coverage |
| 18 | No constraints, no property or full-text indexes | L | Handle: parameterized exact-match + `toLower` CONTAINS; consider asking KG owner for indexes on `identifier`, `name` |
| 19 | CU actions have no `phrase`, `output_params`, `duration`, `action_priority` | M | Handle: server must generate presentation text; no ExMC-style discrete outputs available for benchmark actions |
| 20 | `DIAGNOSES_AdD` vs `ASSESSES_AaD` distinction is applied inconsistently (Confocal microscopy *assesses* Acanthamoeba but *diagnoses* Fungal; gram stain *assesses* bacterial) | L | Handle: treat both as "diagnostic workup" with the raw type preserved in output |

---

## 10. Facts to carry into the architecture discussion (no design proposed here)

- Entry points into the corneal-ulcer domain are three: `Disease.etiology_class IS NOT NULL OR name='Peripheral ulcerative keratitis'` (13 nodes), `Condition {identifier:'ExMCcondition:139'}`, and `Disease {identifier:'CUdisease:infectious_keratitis'}`. All 13 reach Condition 139 in exactly one hop via `CAN_MANIFEST_AS_DmC`.
- Complete pathway for an etiology = etiology edges ∪ Condition-139 edges ∪ edges on the etiology's phenotypes ∪ parent-umbrella edges (Infectious keratitis, Bacterial keratitis, keratitis).
- Resource resolution for an action requires reading four edge types, grouping `REQUIRES_ONE_OF`/`HAS_RESOURCE_OPTION` by `option_group`, carrying `condition_context`, expanding `ResourceCategory` targets via `INCLUDES_MKiMK` with a category flag, and attaching `in_medkit`/`source_origin`/identifier-prefix provenance plus the mandated provenance note when `in_medkit=false`.
- `resource_availability` has no counterpart in the graph and must live in the server's scenario/encounter layer, defaulting to unknown.
- Drug-level dose/frequency evidence exists only as positionally aligned `literature_*` lists on 42 drug nodes, heavily "NULL"; edge-level `route_of_use`/`formulation`/`strength_volume` strings are the more reliable source for options.
- Safety signals: PrimeKG `CONTRAINDICATED_FOR` reaches HSV keratitis (10 drugs) and DOID corneal ulcer (4 lidocaine products). Note the tension: Corneal scraping `REQUIRES_RESOURCE` Tetracaine (not contraindicated), while lidocaine products are contraindicated for corneal ulcer.

---

## Appendix A. Benchmark actions (37)

CUAction:001 Acid-fast / Kinyoun staining · 002 Amniotic membrane transplantation · 003 Anterior chamber assessment · 004 Anterior vitrectomy · 005 Antiviral therapy · 006 Autoimmune / rheumatologic evaluation · 007 Therapeutic contact lens placement (canonical: Bandage contact lens placement) · 008 Cataract extraction · 009 Confocal microscopy · 010 Corneal cross-linking · 011 Corneal debridement · 012 Corneal scraping · 013 Corneal sensation assessment · 014 Corneal tissue adhesive application · 015 Corticosteroid therapy · 016 Enucleation · 017 Evisceration · 018 Fluorescein staining · 019 Giemsa staining · 020 Immunomodulatory / immunosuppressive therapy · 021 Intracameral / intrastromal therapy · 022 Potassium hydroxide (KOH) wet-mount microscopy · 023 Lid revision surgery · 024 Time-of-flight (TOF) mass spectrometry identification · 026 Optical coherence tomography (OCT) · 027 Pars plana vitrectomy · 028 Posterior chamber wash · 029 Sequencing / molecular identification · 030 Serology / antigen testing · 031 Systemic antibiotic therapy · 032 Systemic antifungal therapy · 033 Therapeutic keratoplasty · 034 Topical antibiotic therapy · 035 Topical antifungal therapy · 036 Anti-allergic ocular therapy · 037 Cycloplegic therapy · 038 Topical antiamoebic therapy. (No CUAction:025.)

ExMC actions enriched with etiology/phenotype/resource edges: ExMCaction:5 Biopsy · 29 Fundus camera · 34 IOP device (Tono-Pen) · 39 Laboratory (Culture) · 44 MRI · 47 Microscopy · 53 Ophthalmoscope · 60 PCR testing · 65 Slit lamp · 77 Visual acuity charts · 94 drug susceptibility · 98 gram stains · 114 Monitoring.

## Appendix B. Benchmark non-drug resources (41, label `MedKit` only, `in_medkit=false`)

Devices (`resource_type=MedicalDevice`): 001 Slit lamp · 002 Fundus camera · 003 Light microscope · 004 In vivo confocal microscope · 005 PCR thermocycler / molecular diagnostic platform · 006 OCT device · 007 MRI scanner · 008 Corneal esthesiometer · 009 TOF mass spectrometry system · 010 DNA/RNA sequencing platform · 011 Microbiology incubator · 012 Corneal cross-linking UVA device · 013 Vitrectomy system · 014 Ophthalmic surgical instrument set · 032 Keratoprosthesis implant (orphan).
Supplies (`resource_type=MedicalSupply`): 015 Kimura spatula · 016 Needle 21G · 017 KOH reagent · 018 Gram stain reagent set · 019 Giemsa stain reagent · 020 Acid-fast/Kinyoun stain reagent set · 021 Antimicrobial susceptibility testing discs/media · 022 PCR assay reagents/consumables · 023 HSV PCR assay · 024 Multiplex respiratory virus PCR assay · 025 ANA / autoimmune serology test kit · 026 Serology / antigen test kit · 027 Amniotic membrane graft · 028 Therapeutic contact lens · 029 Cyanoacrylate tissue adhesive · 030 Fibrin glue · 031 Corneal donor tissue / graft · 033 Sterile ophthalmic irrigation solution · 034 Needle 27G (orphan) · 035 Clean microscope slides · 036 Blood agar plate · 037 Sabouraud glucose agar plate · 038 BHI broth · 039 Cooked meat broth · 040 Thioglycollate broth · 041 Non-nutrient agar.

## Appendix C. Benchmark drugs (31, `MedKit`+`Drug`, `in_medkit=false`, `source_origin`="Corneal ulcer case literature")

042 Acyclovir · 043 Amikacin · 044 Amphotericin B · 045 Calcifediol (orphan) · 046 Ceftezole · 047 Chloramphenicol · 048 Cidofovir · 049 Ciprofloxacin · 050 Colistin · 051 Cyclophosphamide · 052 Dapsone · 053 Fluorometholone · 054 Gatifloxacin · 055 Gentamicin · 056 Itraconazole hydrochloride · 057 Ketoconazole · 058 Natamycin · 059 Paricalcitol (orphan) · 060 Polyhexamethylene biguanide · 061 Prednisolone · 062 Propamidine isethionate · 063 Rifampicin · 064 Sulfisoxazole · 065 Tacrolimus · 066 Tecovirimat · 067 Tobramycin · 068 Triamcinolone acetonide · 069 Trifluridine · 070 Vancomycin · 071 Voriconazole · 072 Riboflavin.

Original ExMC drugs annotated `corneal_ulcer_enriched=true` (11): Atropine, Cromolyn, Dexamethasone, Fluconazole, Levofloxacin, Mometasone (unlinked), Moxifloxacin, Olopatadine, Bactrim DS, Tropicamide, Valacyclovir.

## Appendix D. Reproducibility

All figures were produced with `kg_verification/kg_query.py` (read-only driver session, `READ_ACCESS`). Representative queries:

```cypher
// label combinations
MATCH (n) RETURN labels(n), count(*) ORDER BY count(*) DESC;
// relationship endpoint patterns
MATCH (a)-[r]->(b) RETURN type(r), labels(a), labels(b), count(*) ORDER BY type(r);
// 13 etiologies
MATCH (d:Disease) WHERE d.etiology_class IS NOT NULL OR d.name='Peripheral ulcerative keratitis' RETURN d;
// action->resource edges with properties
MATCH (a:Action)-[r:REQUIRES_RESOURCE|REQUIRES_ONE_OF|HAS_RESOURCE_OPTION|CONDITIONAL_RESOURCE]->(m)
RETURN type(r), a.name, m.name, m.resource_type, m.in_medkit, properties(r);
```

---

# Part II. Targeted re-verification (2026-10-26)

## 11. Scope and method of the re-verification

Read-only inspection of the live `integrated2` database after the KG owner reported five high-priority corrections. Inputs: Part I of this report; the updated research-context document (`CDSS_KG_Research_Context_updated.pdf`); the live graph. The graph was not modified. No MCP code was written. Withheld cases were not accessed.

**Global deltas vs. baseline**

| Measure | Baseline (10-25) | Live (10-26) | Δ | Explanation |
|---|---|---|---|---|
| Nodes | 3,687 | 3,686 | −1 | Duplicate Mooren node removed |
| Relationships | 9,881 | 9,888 | +7 | +4 `ASSESSES_AaD`, +3 `ASSISTSTREATMENT_AaD`, +1 `ASSESSES_AaP`, −1 `ASSISTSTREATMENT_AaP` |
| `Disease` nodes | 2,573 | 2,572 | −1 | Mooren merge |
| `ASSESSES_AaD` | 16 | 20 | +4 | Atopic ×3, Neurotrophic ×1 |
| `ASSISTSTREATMENT_AaD` | 20 | 23 | +3 | Adenoviral ×2, Pythium ×1 |
| `ASSESSES_AaP` / `ASSISTSTREATMENT_AaP` | 28 / 13 | 29 / 12 | +1 / −1 | Slit lamp → Iris atrophy retyped |
| `CAN_MANIFEST_AS_DmC` | 13 | 13 | 0 | All 13 bridges intact |
| Label combinations, other rel types, constraints, indexes | — | — | 0 | Unchanged (still no constraints or property indexes) |
| Property key inventory (Disease, Action, MedKit, Phenotype, Condition) | — | — | 0 | No new keys; `etiology_class` now on 13 Disease nodes (was 12) |

The observed deltas account exactly for the five reported corrections. No other structural change was detected.

## 12. Recheck of the five high-priority findings

### 12.1 Disease identifier completeness, uniqueness, namespace — **RESOLVED**

| Etiology | `identifier` | `etiology_class` (live) | Intended (updated doc) | Match |
|---|---|---|---|---|
| Acanthamoeba keratitis | CUdisease:001 | protozoal | protozoal | ✓ |
| Adenoviral keratitis | CUdisease:002 | viral | viral | ✓ |
| Atopic keratoconjunctivitis | CUdisease:003 | allergic_inflammatory | allergic_inflammatory | ✓ |
| Bacterial keratitis | CUdisease:004 | bacterial | bacterial | ✓ |
| Fungal keratitis | CUdisease:005 | fungal | fungal | ✓ |
| Mpox keratitis | CUdisease:006 | viral | viral | ✓ |
| Neurotrophic keratitis | CUdisease:007 | neurotrophic | neurotrophic | ✓ |
| Nocardia keratitis | CUdisease:008 | bacterial | bacterial | ✓ |
| Nontuberculous mycobacterial keratitis | CUdisease:009 | bacterial | bacterial | ✓ |
| Peripheral ulcerative keratitis | CUdisease:010 | immune_inflammatory | immune_inflammatory | ✓ (was missing) |
| Pythium keratitis | CUdisease:011 | oomycete | oomycete | ✓ |
| Mooren's ulcer | DOID:10439 | immune_inflammatory | immune_inflammatory | ✓ (was `noninfectious_inflammatory`) |
| herpes simplex virus keratitis | DOID:0080158 | viral | viral | ✓ |

- Zero `Disease` nodes lack `identifier` (was 12).
- `identifier` is unique across **all** nodes in the graph (no value shared by two nodes).
- Namespaces: `DOID:*` (2,560), `CUdisease:*` (12: `001`–`011` plus `infectious_keratitis`). The umbrella node keeps a slug-style id rather than a number; harmless but note the mixed style within the `CUdisease` namespace.
- `etiology_class` value set is exactly the seven classes in the updated document; `WHERE d.etiology_class IS NOT NULL` now returns exactly the 13 target etiologies, and the "Infectious keratitis" hierarchy node is correctly excluded (no class), matching the document's statement that it is not a fourteenth target.

### 12.2 Duplicate Mooren's ulcer nodes — **RESOLVED**

One node remains: `Mooren's ulcer` (DOID:10439, MONDO:0001032, `etiology_class=immune_inflammatory`). All clinical edges from the former enhancement node were preserved on it: `ASSESSES_AaD` ← Autoimmune/rheumatologic evaluation; `ASSISTSTREATMENT_AaD` ← Corticosteroid therapy; 5 phenotype edges (Decreased Corneal Thickness, Conjunctival Hyperemia, Corneal Perforation via `HAS_PHENOTYPE`; Peripheral Corneal Ulcer, Ocular pain via `PRESENTS_DpS`); `CAN_MANIFEST_AS_DmC` → Corneal ulcer (139); `ISA_DiD` → Peripheral ulcerative keratitis **and** → corneal ulcer (DOID:8463). Mooren is therefore now the only etiology that reaches the DOID corneal-ulcer subtree through ISA; this is correct and not a problem.

No other ophthalmic MONDO duplicate exists except `keratoconjunctivitis sicca`/`dry eye syndrome` (MONDO:0006733), which is outside scope.

**New minor note (N3):** the surviving name contains a straight apostrophe (`Mooren's ulcer`). The updated document uses a curly apostrophe in its numbered list and a straight one in its table. Name matching in the server must normalize apostrophe variants (and the apostrophe-less "Mooren ulcer").

### 12.3 Medication/resource identity and distinct formulations — **RESOLVED BY DESIGN DECISION; residual handled in server**

The KG owner's decision is to keep the paired nodes distinct because they represent different formulations. Live state:

| Node | Labels | `in_medkit` | What it is | Edges |
|---|---|---|---|---|
| Tobramycin **ExMCmedkit:318** | MedKit, Drug, MedicalSupply | true | Component of Tobradex (`CONTAINS_MKcMK` ← Tobradex), route Ophthalmic, no strength, no `generic_name` | component edge only |
| Tobramycin **CUResource:067** | MedKit, Drug | false | Standalone topical monotherapy from literature (4 occurrences; drops 0.3%) | `HAS_RESOURCE_OPTION` ← Topical antibiotic therapy |
| Ciprofloxacin **ExMCmedkit:319** | MedKit, **MedicalSupply only** | true | Component of Ciprodex (`CONTAINS_MKcMK` ← Ciprodex); no route, strength or `generic_name` | component edge only |
| Ciprofloxacin **CUResource:049** | MedKit, Drug | false | Standalone topical monotherapy from literature (6 occurrences; drops 0.3%) | `HAS_RESOURCE_OPTION` ← Topical antibiotic therapy |

Verified consequences:
- The original-kit nodes are **components of combination products**, not standalone dispensable items. The combination parents are Tobradex (route **Eye**, 0.3%/0.1%, 10 mL) and Ciprodex (route **Ear**, 0.3%/0.1%, 7.5 mL). Both parents carry PrimeKG `INDICATED_FOR → Corneal ulcer` (Condition 139).
- There is **no cross-reference edge or property** linking an original component node to its enhanced monotherapy counterpart. The component nodes have no `generic_name`, so reconciliation must be by normalized `name`.
- Original ciprofloxacin is not labeled `Drug`; a `:Drug`-label query will not find it.

Server implication (carried forward, not a KG defect): when presenting an enhanced monotherapy with `in_medkit=false`, the server should be able to state that the same active ingredient exists in the original kit **only as a component of a combination product** (and, for Ciprodex, an **otic** one). This preserves both the provenance note and the formulation distinction. See N4 in §14.

### 12.4 Slit lamp → Iris atrophy relationship — **RESOLVED**

`(Slit lamp ExMCaction:65)-[:ASSESSES_AaP {}]->(Iris atrophy)` is present; the `ASSISTSTREATMENT_AaP` edge is gone. All 12 remaining `ASSISTSTREATMENT_AaP` edges originate from therapeutic or surgical actions (Amniotic membrane transplantation, Anti-allergic ocular therapy, Corneal debridement, Tissue adhesive, Cycloplegic therapy, Lid revision, Therapeutic contact lens, Therapeutic keratoplasty). Etiology-linked phenotypes without any assessing action drop from 12 to 11.

### 12.5 Newly added action–disease relationships — **VERIFIED; no case-specific properties**

New edges (all with **empty property maps**):

| Etiology | New edge | Action |
|---|---|---|
| Adenoviral keratitis | `ASSISTSTREATMENT_AaD` | Antiviral therapy (CUAction:005) |
| Adenoviral keratitis | `ASSISTSTREATMENT_AaD` | Topical antibiotic therapy (CUAction:034) |
| Atopic keratoconjunctivitis | `ASSESSES_AaD` | Slit lamp (ExMCaction:65) |
| Atopic keratoconjunctivitis | `ASSESSES_AaD` | Fluorescein staining (CUAction:018) |
| Atopic keratoconjunctivitis | `ASSESSES_AaD` | Visual acuity charts (ExMCaction:77) |
| Neurotrophic keratitis | `ASSESSES_AaD` | Confocal microscopy (CUAction:009) |
| Pythium keratitis | `ASSISTSTREATMENT_AaD` | Therapeutic keratoplasty (CUAction:033) |

Case-specificity scan across the whole graph:
- **Relationship properties:** the complete set of relationship property keys is `action_priority, Addl_Info, Original, route_type, source, source_origin, ontology_source, route_of_use, formulation, strength_volume, option_group, condition_context`. None is case-identifying. Every `*_AaD`/`AdD`/`*_AaP` edge has an empty property map. Value scan hits were only legacy ExMC text ("as required per the patient's clinical state", "if patient is unconscious").
- **Node properties:** no key named like case/patient/PMID/truth exists. One value-level hit: `literature_treatment_context` contains the strings **"Case 1 treatment" / "Case 2 treatment"** on four drug nodes (Moxifloxacin ExMCmedkit:189, Ciprofloxacin CUResource:049, Polyhexamethylene biguanide CUResource:060, Propamidine isethionate CUResource:062). These are intra-article case numbers from multi-case reports, not identifiers of withheld evaluation cases, and they do not name a source. Recorded as N2 in §14.

## 13. Reconciliation of Part I findings (§9) with the live KG and the updated research context

Status key: **R** resolved · **P** partially resolved · **O** outstanding (server must handle) · **D** resolved by documented design decision.

| # | Part I finding | Status | Evidence / disposition |
|---|---|---|---|
| 1 | 12 etiologies lack `identifier`; PUK lacks `etiology_class` | **R** | §12.1 |
| 2 | 41 benchmark resources carry only `MedKit` label | **O** | Unchanged (42 `MedKit`-only nodes). Not in the five priorities. Server types resources by `resource_type`; never by subtype label. Updated doc's "do not treat every resource node as an action" is satisfied by using the `Action` label as the sole action signal. |
| 3 | Duplicate Mooren nodes | **R** | §12.2 |
| 4 | Duplicate Tobramycin / Ciprofloxacin nodes | **D** | §12.3. Kept intentionally as distinct formulations. Server reconciles by normalized name to produce an accurate provenance statement. |
| 5 | Coverage gaps: Adenoviral no Tx; Neurotrophic no Tx; Pythium no drug Tx; Atopic no Dx/Assess; Mooren/PUK/Neurotrophic no Dx | **P** | Adenoviral now has 2 Tx; Atopic has 3 Assess; Neurotrophic has 2 Assess; Pythium has keratoplasty. **Still open:** Neurotrophic has no Tx; Pythium has no drug option; Atopic, Mooren, PUK, Neurotrophic have no `DIAGNOSES_AdD`. The updated doc explicitly says not to assume complete coverage, so these are reported as KG facts, not blockers. The server must say "no KG-documented treatment" rather than fill from model knowledge. |
| 6 | Mooren vs PUK indistinguishable; HSV vs Mpox share one antiviral option list | **O** | Mooren and PUK still share exactly the same 5 phenotypes and the same assessment action; Mooren `ISA` PUK makes this a parent/child relation the server can present as such. The shared "Antiviral therapy" option list is now attached to **three** etiologies (HSV, Mpox, Adenoviral) — see N1. |
| 7 | Generic workup linked to Condition 139 / phenotypes, not etiologies | **P** | Atopic now has direct Slit lamp, Fluorescein, VA edges. For the other 12 the pathway must still be the union of etiology edges ∪ Condition-139 edges ∪ phenotype-mediated edges ∪ umbrella (Infectious keratitis / Bacterial keratitis / keratitis) edges. |
| 8 | Unlinked nodes: Enucleation, Evisceration (no target); Keratoprosthesis, Needle 27G, Calcifediol, Paricalcitol (orphans); Mometasone unlinked | **O** (low) | Unchanged. Not reopened. |
| 9 | `condition_context` / `option_group` span three edge types; two option groups on Culture | **O** | Unchanged. Server evaluates one-of per `option_group` and reads both properties on all four resource edge types. |
| 10 | Requirement/option edges target `ResourceCategory` (Tonometer, Panoptic) | **O** | Unchanged. Server expands via `INCLUDES_MKiMK` and flags category vs. item, per updated doc §2 "grouping/category nodes are not necessarily tangible". |
| 11 | Pipe-delimited edge strings; list node props; "NULL"/"nan" placeholders | **O** | Unchanged. Normalize in the data-access layer. |
| 12 | Slit lamp → Iris atrophy mis-typed | **R** | §12.4 |
| 13 | Legacy irregularities (`DIAGNOSES_AdC` from resources, `CONTAINS_AcA` to resources, Fluorescein Strip with action props, instrument-named actions) | **O** | Unchanged. Server: `Action` label = executable action; `MedKit` label = resource, regardless of `is_action`. |
| 14 | Provenance keys vary (`source`/`source_origin`/`origin`/`Original`); 41 CUResources lack `source_origin` | **O** | Unchanged. Derive provenance from identifier prefix first (`ExMC*` vs `CU*`), properties second. |
| 15 | 12 etiology phenotypes unassessed; 5 lack ontology codes; HPO often only in `hpo_id` | **P** | 11 unassessed (Iris atrophy fixed). Match phenotypes by `coalesce(identifier, hpo_id)` and normalized name. |
| 16 | PrimeKG noise (dystrophy phenotypes on Condition 139; `RESEMBLES_DrD` differential) | **O** (low) | Unchanged. Rank enhancement-origin over PrimeKG-inherited; do not use `RESEMBLES_DrD` as the etiology differential. |
| 17 | Contraindication data only for HSV and DOID corneal ulcer | **O** | Unchanged. Server states the scope of safety data. |
| 18 | No constraints or indexes | **O** (low) | Unchanged. Exact-match parameterized lookups by `identifier`; `toLower` for names. |
| 19 | CU actions lack `phrase`/`output_params`/`duration`/`priority` | **O** | Unchanged. Server generates presentation text. |
| 20 | `DIAGNOSES_AdD` vs `ASSESSES_AaD` applied inconsistently | **O** (low) | Unchanged; the new edges follow the same loose convention (e.g. Confocal microscopy *assesses* Neurotrophic and Acanthamoeba but *diagnoses* Fungal). Treat both as "diagnostic workup". |

Facts in Part I §10 remain valid, with one update: the entry-point predicate for the 13 etiologies is now simply `Disease.etiology_class IS NOT NULL` (no PUK special case), and etiologies can also be addressed by `identifier`.

### 13.1 Alignment with the updated research-context document

| Document statement | Live KG | Status |
|---|---|---|
| 13 etiologies with the listed `etiology_class` values | Exact match (§12.1) | ✓ |
| `immune_inflammatory` groups Mooren and PUK; PUK is not a definitive etiologic diagnosis | Both carry the class; Mooren `ISA` PUK | ✓ (server should surface the hierarchy and the caveat) |
| "Infectious keratitis" is a hierarchy node, not a 14th etiology | No `etiology_class`; `ISA` parent of 9 etiologies; carries 5 `ASSESSES_AaD` workup edges | ✓ (server must traverse it for inherited workup but never rank it as a diagnosis) |
| Hierarchy must be read from edges, not inferred from class | `ISA_DiD` edges exist for 12 of 13; **Atopic keratoconjunctivitis has no `ISA_DiD` parent** | ✓ as stated; note Atopic is reachable only via `etiology_class` / `CAN_MANIFEST_AS_DmC` |
| Four resource edge types with stated semantics | Present; property spread as in finding 9 | ✓ with handling |
| `in_medkit` = provenance only; all resources available; provenance note for `false` | 397/397 populated, 72 `false`, all `CUResource:*`; no nulls | ✓ |
| `resource_availability` must be a separate field, default unknown, never derived from `in_medkit` | No such property exists in the KG | ✓ (server-side field, as the doc intends) |
| Do not fabricate results; action proposal ≠ completion | KG stores no results or completions anywhere | ✓ |

## 14. Remaining issues that matter for implementation, clinical reasoning, or benchmark validity

Only issues that could block implementation, produce incorrect clinical reasoning, or compromise benchmark validity are listed. None is a hard blocker; each has a concrete server-side mitigation.

| ID | Issue | Risk | Mitigation (server) | Optional KG action |
|---|---|---|---|---|
| **N1** | **Adenoviral keratitis → Antiviral therapy (CUAction:005).** The action's option list is shared with HSV and Mpox: Acyclovir, Trifluridine, Valacyclovir (HSV agents), Cidofovir, Tecovirimat (mpox agents). None is an established adenoviral keratitis therapy, and the edge carries no qualifier. An LLM following the graph could recommend acyclovir for adenoviral keratitis. | **Clinical reasoning (M–H)** | Treatment tools must return drug options **with their edge-level `route_of_use`/`condition_context` and node-level `literature_treatment_context`**, must label them as "KG-documented options for the therapy class", and must never assert etiology-specific indication for an option unless an etiology-specific edge or context exists. Present shared therapy classes as shared. | Add per-etiology `condition_context` on the option edges (e.g. "HSV", "Mpox") or split the action. Not required to proceed. |
| **N2** | `literature_treatment_context` contains "Case 1 treatment" / "Case 2 treatment" on 4 drug nodes. | **Benchmark hygiene (L–M)**: intra-article case numbering could cue a model that a source contained multiple cases; it does not identify any withheld case or source. | Server redacts or generalizes these strings (e.g. to "Treatment") before returning them to the model. | KG owner may generalize the strings. |
| **N3** | Surviving Mooren node name uses a straight apostrophe; the updated document uses both straight and curly forms; the old form "Mooren ulcer" no longer exists. | Implementation (L): failed name lookups. | Normalize apostrophes and possessives in all name matching; prefer `identifier` lookups. | None. |
| **N4** | Original-kit ciprofloxacin exists only as a **MedicalSupply-labeled component of Ciprodex, an otic (route "Ear") product** that PrimeKG marks `INDICATED_FOR → Corneal ulcer`; original tobramycin exists only as a component of Tobradex (eye). No link to the enhanced monotherapy nodes. | Clinical reasoning (M): a naive provenance statement ("ciprofloxacin is in the original kit") or a naive PrimeKG read ("Ciprodex is indicated for corneal ulcer") would be misleading. | Reconcile by normalized name; when stating original-kit presence of an active ingredient, include the parent product, its route, and that it is a combination. Surface `route_of_use` with every drug. Treat PrimeKG `INDICATED_FOR` as label-level data distinct from the enhancement's option edges. | None required (distinct-formulation decision stands). |
| **N5** | Neurotrophic keratitis still has **no treatment edge**, although Therapeutic contact lens placement, Amniotic membrane transplantation and ocular lubricants exist in the graph. Pythium has only surgical treatment. | Coverage (M), not a defect: the updated doc instructs reporting coverage as found. | Return an explicit "no KG-documented treatment for this etiology" result; optionally offer phenotype-mediated supportive actions (e.g. via Persistent epithelial defect / Corneal erosion) clearly labeled as phenotype-level, not etiology-level. | Owner's choice; not needed to proceed. |
| **N6** | The 41 `MedKit`-only resources (Part I #2) remain. | Implementation (H if ignored, L if handled) | Type by `resource_type`. This is a single data-access rule. | Add subtype labels at convenience. |

Everything else in §13 marked **O** is a known data-access rule rather than a risk to correctness, and is not reopened here.

## 15. Readiness assessment

- **Five of five high-priority corrections are confirmed in the live graph**, with no collateral change beyond the expected seven-edge / one-node delta.
- **No hard blocker remains.** The outstanding items are (a) data-access rules the server must implement regardless of KG state (resource typing, option-group handling, provenance derivation, string normalization) and (b) two content-level cautions (N1 shared antiviral list; N4 combination-product provenance) that are addressed by how the server presents options, not by schema changes.
- **Benchmark validity:** no case-identifying properties exist on any relationship; the only case-numbered strings are intra-article labels on four drug nodes (N2) and should be masked by the server.
- **Recommendation: proceed to Checkpoint 2 (MCP architecture and tool-surface proposal).** The architecture should treat N1–N6 and the §13 "O" items as explicit design requirements for the data-access and presentation layers.

## Appendix E. Re-verification queries

```cypher
// 12.1 identity and class
MATCH (d:Disease) WHERE d.etiology_class IS NOT NULL
RETURN d.name, d.identifier, d.mondo_id, d.etiology_class ORDER BY d.name;
MATCH (d:Disease) WHERE d.identifier IS NULL RETURN count(*);
MATCH (n) WHERE n.identifier IS NOT NULL
WITH n.identifier AS id, collect(n) AS ns WHERE size(ns)>1 RETURN id;
// 12.2 Mooren
MATCH (d:Disease) WHERE d.mondo_id='MONDO:0001032' OPTIONAL MATCH (d)-[r]-(o)
RETURN d.name, properties(d), collect(type(r)+':'+o.name);
// 12.3 tobramycin / ciprofloxacin
MATCH (m:MedKit) WHERE toLower(m.name) IN ['tobramycin','ciprofloxacin']
OPTIONAL MATCH (m)-[r]-(o) RETURN m.identifier, labels(m), properties(m), collect(type(r)+':'+o.name);
// 12.4
MATCH (:Action {identifier:'ExMCaction:65'})-[r]->(p) WHERE p.name='Iris atrophy' RETURN type(r), properties(r);
// 12.5 new edges and property check
MATCH (a:Action)-[r:DIAGNOSES_AdD|ASSESSES_AaD|ASSISTSTREATMENT_AaD]->(d:Disease)
WHERE d.etiology_class IS NOT NULL RETURN d.name, type(r), a.name, properties(r);
MATCH ()-[r]->() UNWIND keys(r) AS k RETURN collect(DISTINCT k);
```

---

*Note (2026-10-26): the diff against the prior proposal's §1 schema and the review of legacy scripts requested
by the build specification were intentionally skipped on the owner's instruction not to consult those sources.
`Fake_treat` does not exist in `integrated2` as a label, relationship type, or property.*
