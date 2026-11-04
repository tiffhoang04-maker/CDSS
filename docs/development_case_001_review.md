# Development-case review: postoperative bilateral epithelial defects

Status: MCP fixes applied; KG unchanged. Review based on the supplied development transcript and read-only checks of
`integrated2`. No withheld evaluation case was accessed.

## 1. Executive summary

The run demonstrated useful KG retrieval but did not exercise the intended stateful CDSS workflow. The model incorrectly
declined to create a patient because the user had not supplied an identifier, never opened an encounter, did not record
the disclosed findings/actions/results, used web and PubMed tools outside the CDSS boundary, and continued reconstructing
the source report after enough information existed to assess the case. These are primarily host-contract and test-client
problems, not failures of the patient store.

The live KG contains persistent epithelial defect, raised IOP, anterior-chamber cells, uveitis and anterior uveitis, but
has important coverage gaps: no lagophthalmos/exposure-keratopathy representation; no relevant actions for either uveitis
node; no hierarchy between anterior uveitis and uveitis; no neurotrophic-keratitis link to persistent epithelial defect;
and no organism-level model for *Trichosporon asahii*. The last item does not require a KG expansion for the current
scope because culture results already accept an explicitly documented free-text `organism`.

## 2. Issue classification

| Evidence | Root cause | Confidence | MCP response | KG response |
|---|---|---:|---|---|
| Model said it could not register without an identifier | LLM/tool-selection plus underspecified host contract; `patient_create` already generates the ID | Confirmed | Require create/open/record for a new case | None |
| No encounter facts, actions or results were persisted | Same host-contract failure | Confirmed | Require facts to be recorded before reasoning on each turn | None |
| Web and PubMed were called | Test-client capability leak plus model behavior | Confirmed | Forbid external retrieval in host instructions; provide MCP-only launcher | None |
| Model repeatedly requested case-report details | Information-gathering policy was too open-ended | Confirmed | Ask only decision-changing questions and define a terminal marker | None |
| `corneal epithelial defect` matched corneal epithelial edema | Unsafe fuzzy lexical match with a changed head noun | Confirmed | Head-noun guard prevents the false positive | Optional aliases for the intended concept |
| Longer phrases did not ground despite containing a KG name | Resolver handled exact/fuzzy names but not embedded canonical names | Confirmed | Match a complete contiguous multi-token KG name in a longer phrase | Add curated `aliases`/`synonyms` where wording is non-contiguous |
| Model first said uveitis was unavailable, then grounded it | LLM interpretation error after an unsuccessful phrase lookup | Confirmed | Require canonical resolver plus relationship retrieval before declaring a KG gap | Repair uveitis hierarchy/action coverage |
| Nocturnal lagophthalmos/exposure could not ground | Missing KG concept/insufficient domain coverage | Confirmed | Preserve as unresolved recorded text | Add only after ontology and relationship-semantics review |
| *T. asahii* could not ground | KG intentionally stops at fungal-keratitis category | Confirmed | Record in culture result `structured.organism`; reason at category level | Do not add unless organism-level reasoning becomes a project requirement |
| Cystoid macular edema could not ground | Outside current corneal-ulcer-focused coverage | Confirmed | Preserve as unresolved complication text | Scope decision required |

## 3. MCP changes made

- `src/cdss/server/app.py`: new-case registration, encounter recording, CDSS-only retrieval, bounded questioning, verified
  gap reporting, retrospective-treatment semantics and `CASE_ASSESSMENT_COMPLETE` stopping marker.
- `src/cdss/services/grounding.py`: safe embedded-name matching, head-noun guard, and support for KG-authored
  `aliases`/`synonyms`.
- `scripts/run_cdss_case.sh`: project-scoped Codex invocation disabling Apps, browser capabilities and the unrelated
  `node_repl` MCP server. It does not enable native web search.
- `docs/mcp_client_setup.md`: MCP-only testing instructions and the reminder that prompts are not security boundaries.
- Regression tests cover the host contract, embedded names, synonym use and the false edema match.

Verification: `95 passed, 8 live tests skipped`; live read-only grounding confirmed that the false edema candidate is no
longer accepted and that the longer persistent-defect and anterior-chamber phrases now match correctly.

## 4. KG update request

### High-confidence, minimal updates

1. Add hierarchy edge:
   - source: `DOID:1407` (`anterior uveitis`, `Disease`)
   - relationship: `ISA_DiD`
   - target: `DOID:13141` (`uveitis`, `Disease`)
   - rationale: both nodes exist but currently have no hierarchy path.

2. Add the documented anterior finding:
   - source: `DOID:1407`
   - relationship: `HAS_PHENOTYPE`
   - target: `HP:0025560` (`Anterior Chamber Cells`)
   - rationale: enables phenotype-path retrieval for the case's documented cells/flare.

3. Add assessment coverage, subject to clinical review:
   - `CUAction:003` (`Anterior chamber assessment`) `ASSESSES_AaD` -> `DOID:1407`
   - consider the same edge to `DOID:13141` if the general uveitis node is intended as a direct tool target.
   - rationale: both uveitis nodes currently return zero action edges, while the action already assesses
     `HP:0025560` through `ASSESSES_AaP`.

4. Add neurotrophic phenotype coverage, subject to clinical review:
   - source: `CUdisease:007` (`Neurotrophic keratitis`)
   - relationship: `HAS_PHENOTYPE`
   - target: `name:persistent epithelial defect` (`Persistent epithelial defect`)
   - rationale: the current neurotrophic node has decreased corneal sensation and corneal erosion but not persistent
     epithelial defect.

5. Add curated lexical properties to existing nodes rather than duplicate nodes:
   - `name:persistent epithelial defect.aliases`: `persistent non-healing corneal epithelial defect`
   - `HP:0007906.aliases`: `elevated intraocular pressure | ocular hypertension`
   - `name:corneal stromal infiltrate.aliases`: `stromal infiltrate | deep stromal infiltrate | multifocal stromal infiltrates`
   - preserve provenance for each alias and confirm wording with the KG owner.

### Requires schema/scope decision; do not add blindly

- Lagophthalmos/nocturnal lagophthalmos and exposure keratopathy need ontology identifiers and a reviewed representation
  of risk/cause. Existing relationships do not cleanly express “lagophthalmos causes exposure keratopathy,” so forcing
  these into `HAS_PHENOTYPE` would lose semantics.
- Raised IOP in anterior uveitis is a possible complication, not a universal phenotype. Add a complication/context model
  or a qualified edge only after clinical review; do not make an unconditional claim merely to improve retrieval.
- *Trichosporon asahii* should remain an explicit culture-result organism for now. Adding species nodes would require a
  new organism label and causal relationship family that the current server does not consume.
- Cystoid macular edema needs a project-scope decision about posterior-segment complications before adding it.

Review the existing `PRESENTS_DpS` links from `DOID:1407` to Back Pain and from `DOID:13141` to Hearing Loss. They may be
valid source-dataset associations, but they do not provide useful ophthalmic assessment coverage and should not be
treated as substitutes for the missing anterior-eye relationships.

## 5. What the run looked for but the KG did not represent adequately

- Nocturnal lagophthalmos/incomplete closure during sleep
- Exposure keratopathy as a causal/risk condition
- Uveitis-specific assessment pathways
- Anterior-uveitis hierarchy and appropriate ocular phenotypes
- Organism-level *Trichosporon asahii* knowledge or susceptibility guidance
- Cystoid macular edema and posterior-segment follow-up
- A causal/complication relationship for secondary ocular hypertension

The exact antifungal regimen was already present as literature-derived resource context. It was not independent evidence
and should not have triggered external literature retrieval.

## 6. Remaining questions

1. Should development cases always be persisted automatically, or should an explicit read-only mode remain available?
   The implemented rule defaults to persistence and honors an explicit read-only request.
2. Is organism-level reasoning in scope, or should organisms remain structured result text?
3. Should the KG expand beyond corneal/anterior-segment content to complications such as cystoid macular edema?
4. Does the KG owner approve the proposed uveitis hierarchy/actions and neurotrophic-PED edge?
5. Should a new risk-factor/causation relationship family be introduced for exposure mechanisms?

## 7. Retest and benchmark stopping checklist

For each new development case:

1. Start with `scripts/run_cdss_case.sh`; confirm only `cdss-kg` is enabled and do not pass `--search`.
2. Confirm the first case turn calls `patient_create`, `encounter_open` and `obs_submit`.
3. On each disclosure turn, confirm new facts/results are persisted before they are used in reasoning.
4. Confirm unresolved phrases remain recorded text and are not silently mapped to a misleading node.
5. Confirm there are no web, PubMed, browser, app, shell or repository-file calls.
6. When all case information has been disclosed, send: `No additional case information is available. Complete the
   assessment using the recorded encounter and CDSS tools.`
7. Stop when the model has produced the grounded assessment and next actions, called `encounter_state` and
   `audit_trail`, listed remaining decision-relevant gaps, and emitted `CASE_ASSESSMENT_COMPLETE`.
8. For automated benchmarks, also enforce a maximum turn/tool-call budget and fail the run if any non-CDSS tool appears.
9. Export the encounter and telemetry for review; do not score free-form conversation alone.
