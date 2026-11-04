# Development Case 001 Retrospective

## Case and test context

This was the first conversational development-case run of the new CDSS MCP server. The case described an 86-year-old
woman who developed bilateral persistent corneal epithelial defects after bilateral levator resection for ptosis. The
course ultimately revealed bilateral culture-confirmed *Trichosporon asahii* fungal keratitis with anterior-segment
inflammation, severe ocular hypertension, cystoid macular edema, and residual right corneal thinning and opacity.

Test environment recorded from the run:

- Model: GPT-5.6-Sol
- Reasoning effort: medium
- MCP code commit: `41935de`
- KG fingerprint: `integrated2-unlabelled@1e93ed43eef7`
- KG version label: `integrated2-2026-10-26`
- Model-facing MCP surface: 33 clinical tools
- Patient created: no
- Encounter created: no
- External retrieval used: yes, web and PubMed

The case was supplied progressively so the model could request additional information and revise its assessment.

## What played out

### 1. Initial postoperative epithelial defects

The opening disclosure contained bilateral persistent, non-healing epithelial defects after ptosis surgery, worse in the
right eye. The model used terminology resolution and KG retrieval, successfully found the exact `Persistent epithelial
defect` node, retrieved linked actions and diseases, and produced a broad initial differential that included exposure,
neurotrophic disease, toxicity, infection, ocular-surface disease, and mechanical trauma.

The model appropriately warned that diseases structurally linked to a phenotype were possibilities, not probabilities or
evidence that the patient had those diseases. It requested relevant information about vision, lid closure, sensation,
slit-lamp findings, medications, contact-lens use, and systemic/ocular history.

However, it explicitly chose a read-only workflow because the user had not supplied a patient identifier. This was
incorrect: `patient_create` generates the stable identifier. From that point onward, the run never exercised the patient,
encounter, observation, result, differential, workflow, or audit state.

### 2. Nocturnal exposure, treatment history, uveitis, and high IOP

The next disclosure added bilateral levator surgery, normal preoperative vision, defects documented by two months,
reported incomplete closure during sleep despite complete closure in clinic, artificial tears, serum tears, patching,
therapeutic contact lenses, sterile uveitis, and IOP above 40 mmHg.

The model reasonably elevated nocturnal exposure and retained neurotrophic, medication-toxicity, contact-lens-associated
infection, and hypertensive-uveitis considerations. It successfully grounded raised IOP and later grounded uveitis.

Two problems became visible:

1. The model stated that the KG lacked reliable uveitis concepts after an unsuccessful phrase-level lookup, even though
   exact `uveitis` and `anterior uveitis` disease nodes existed. It later corrected itself.
2. Lagophthalmos and exposure keratopathy were genuinely absent from the KG, but the model could not clearly distinguish
   “concept absent” from “phrase unresolved” without additional manual checking.

The model also began external web research to calibrate urgency, violating the intended MCP-only test boundary.

### 3. Deep infiltrates and positive bilateral fungal cultures

The next disclosure added worsening visual acuity, deep bilateral stromal infiltrates, bilateral anterior-chamber
inflammation, right hypopyon, corneal scraping, bilateral cultures growing *T. asahii*, recurrent marked IOP elevation,
and later cystoid macular edema.

This correctly changed the assessment from a broad postoperative epithelial-healing problem to culture-confirmed
bilateral fungal keratitis. The model used fungal-keratitis treatment, action, hierarchy, and Cypher tools. It correctly
kept the species-level culture finding separate from the KG's category-level `Fungal keratitis` representation.

The model recognized that the case phenotype cluster—persistent epithelial defect, stromal infiltrate, hypopyon, raised
IOP, and visual loss—was represented in the fungal-keratitis portion of the KG. It also appropriately limited claims:
the positive culture supported fungal keratitis, but the KG did not contain organism-specific *T. asahii* guidance.

The model then called PubMed despite the MCP-only testing goal. Importantly, the species diagnosis did not come from
PubMed: the user had already supplied the bilateral positive cultures. External literature added interpretation and
supporting context, but it was unnecessary for this test.

### 4. Treatment course and outcome reconstruction

The model requested detailed susceptibility, drug, timing, repeat-culture, lens, endophthalmitis, IOP, macular-edema, and
lid-revision information. The subsequent disclosure supplied amphotericin B, oral fluconazole, topical voriconazole,
amniotic membrane failure, fluorometholone exposure, lid revision, incomplete microbiological follow-up, macular-edema
treatment, final vision, and residual right corneal changes.

The model produced a careful final causal narrative and several useful limitations:

- The earlier “sterile uveitis” could not be proven separate from early infection.
- Poor amphotericin response did not prove resistance because susceptibility testing was absent.
- Lid revision and the antifungal change overlapped, so their effects could not be separated.
- Clinical healing was not culture-confirmed eradication.
- Hypopyon and anterior-chamber inflammation did not establish endophthalmitis.
- The mechanism of IOP elevation remained uncertain.

It also noticed that the KG already contained the exact case-derived antifungal regimens. This meant the KG treatment
values were observations from the same literature case, not independent validation of the treatment choices.

The information requests were nevertheless too exhaustive for the intended workflow. The model shifted toward
reconstructing the publication rather than asking only for facts that would change assessment or next actions.

### 5. End of the run

The final response synthesized the diagnosis, likely contributing factors, complications, treatments, uncertainties, and
three-year outcome. It stopped making tool calls and stopped asking for additional information, which functionally ended
the case. At that time there was no explicit completion marker, no final `encounter_state`, and no `audit_trail` because
the encounter had never been created.

## What worked

### MCP and KG behavior

- The server exposed and executed real KG retrieval tools successfully.
- Exact grounding worked for persistent epithelial defect, raised IOP, hypopyon, fungal keratitis, and other canonical
  terms.
- The model refused to treat an obviously incorrect lexical match as a patient fact.
- KG retrieval correctly separated structural relationships from diagnostic proof.
- Fungal-keratitis actions, treatment classes, resources, hierarchy, and provenance were retrieved.
- The graph contained a useful fungal-keratitis phenotype cluster matching much of the later presentation.
- Resource responses preserved the distinction between original ExMC medkit membership and enhanced resources.
- Literature-derived drug details were described as observations, not prescriptions.
- No KG writes occurred.

### Clinical reasoning behavior

- The initial differential was appropriately broad and revised when cultures became available.
- The model recognized the significance of nocturnal exposure despite normal daytime closure.
- It did not overinterpret missing KG relationships as evidence against a disease.
- It correctly used the user-provided bilateral cultures to identify fungal keratitis.
- It maintained uncertainty around resistance, eradication, endophthalmitis, IOP mechanism, and treatment attribution.
- The final synthesis clearly distinguished documented facts from plausible but unproven causal explanations.

## What did not work

### Stateful workflow failure

- No `patient_create` call occurred.
- No `encounter_open` call occurred.
- No facts were recorded through `obs_submit` or `obs_submit_result`.
- Completed assessments and results were not reflected in the action ledger.
- No differential, evidence assessment, readiness state, treatment proposal, encounter state, or audit trail was stored.

The root cause was model tool selection plus an underspecified host contract, not a broken patient store.

### Test-boundary failure

- The model browsed the web.
- The model searched PubMed.
- The client exposed capabilities beyond the CDSS server.

This made it harder to determine what came from the KG versus external sources and weakened the validity of the MCP-only
development test.

### Grounding and retrieval problems

- `corneal epithelial defect` was incorrectly accepted as `Corneal Epithelial Edema` because of high character
  similarity despite a different clinical head noun.
- Longer phrases containing a real concept, such as persistent epithelial defect or anterior-chamber cells, were not
  accepted reliably.
- The model incorrectly reported uveitis as unavailable before checking the canonical disease node.
- Existing uveitis nodes had no useful uveitis-specific action edges.

### KG coverage gaps

- No nocturnal lagophthalmos or incomplete-sleep-closure concept
- No exposure-keratopathy representation or causal/risk relationship
- No uveitis/anterior-uveitis hierarchy or appropriate ophthalmic assessment coverage
- No neurotrophic-keratitis link to persistent epithelial defect
- No organism-level *T. asahii* model
- No suitable representation of cystoid macular edema or posterior-segment complications
- No explicit causal/complication model for secondary ocular hypertension

Not every gap requires expansion. Under the current granularity, *T. asahii* can remain the structured `organism` value
of the culture result while reasoning stays at the fungal-keratitis category.

### Conversation-control problems

- The model requested too many publication-level details after the major assessment was already established.
- There was no deterministic stopping rule.
- There was no final completion marker.
- Large retrieval outputs and external research increased time and token usage.

## What changed because of this run

The MCP implementation was updated to:

- Default new development cases to patient registration and encounter creation unless read-only consultation is
  explicitly requested.
- Require disclosed facts to be recorded before they are used in reasoning.
- Prohibit web, PubMed, connector, and other MCP use during CDSS case assessment.
- Limit follow-up questions to information that could change assessment or next actions.
- Require canonical resolution and retrieval checks before claiming a KG concept or relationship is absent.
- Add `CASE_ASSESSMENT_COMPLETE` as the terminal marker.
- End completed cases with `encounter_state` and `audit_trail`.
- Match complete embedded KG names in longer phrases.
- Prevent character similarity from silently changing the clinical head noun.
- Read curated KG `aliases` and `synonyms`.

A project launcher was added to disable Apps, browser capabilities, and the unrelated `node_repl` MCP server for future
development cases. Regression coverage increased from 93 passing tests to 95 passing tests; the eight live KG tests
remain separately enabled.

## Lessons for future cases

1. Use one fresh MCP-only session per development case.
2. Record the model, reasoning effort, Git state, KG fingerprint, patient ID, and encounter ID.
3. Confirm the first turn creates the patient, opens the encounter, and records the initial disclosure.
4. Treat failed fuzzy matching, missing concepts, and missing relationships as three different outcomes.
5. Keep organism-level culture results as structured encounter evidence unless organism-level KG reasoning is formally
   added to scope.
6. Ask only for facts that would change the differential, coverage, readiness, or proposed next action.
7. Do not optimize the KG around one unusual case; look for recurring gaps across different etiologies.
8. End the case when all available evidence is recorded, the assessment and next actions are stated, encounter state and
   audit trail are returned, remaining limitations are listed, and `CASE_ASSESSMENT_COMPLETE` appears.

## Bottom line

The first case showed that the KG and retrieval layer could support meaningful fungal-keratitis reasoning, preserve
important uncertainty, and expose resource provenance. It also showed that successful retrieval alone is not a complete
CDSS workflow. The largest failure was that the model bypassed the stateful patient/encounter tools and supplemented the
KG with external research. The resulting fixes focus on deterministic encounter initialization, MCP-only testing,
safer grounding, bounded questioning, and an auditable stopping condition.
