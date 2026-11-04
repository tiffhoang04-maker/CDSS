# Development Case 002 Retrospective

## Case overview

The second development case involved a 59-year-old fisherman who developed acute right-eye keratitis after being struck
by a marine shrimp. The case was progressively disclosed and ultimately documented culture-confirmed bacterial keratitis
caused by *Vibrio cholerae* non-O1, identified by API 20E and PCR. Reported treatment changed from empiric topical
levofloxacin plus amphotericin B to topical amikacin plus levofloxacin after identification and MIC testing. The reported
outcome was improvement to 20/25 with decreased infiltration, resolution of the epithelial defect, a small residual
corneal opacity, and no reported complications.

Unlike the first development case, this run created and maintained a patient and encounter:

- Patient: `pt_2dea8e590270412b85cd4cf856a193ef`
- Encounter: `enc_f79d73c8b81343fa8f8676fb10935f27`
- Final stage: closure
- Final event sequence: 60
- Final state hash: `70cddaae01472fea734e1b94238cd8599b129ed3589ee8be34dc7b0312220185`
- Completion marker: `CASE_ASSESSMENT_COMPLETE`

The pasted transcript does not include the Git commit, KG fingerprint, model header, or reasoning-effort header; those
should be copied from the terminal/session metadata if available.

## What played out

### 1. Encounter initialization worked

The opening disclosure included age, occupation, absence of systemic history, shrimp trauma, laterality, and keratitis.
The model immediately called:

- `patient_create`
- `encounter_open`
- `obs_submit`
- `patient_update`
- `workflow_transition`

It returned the patient and encounter identifiers, moved the encounter to assessment, and asked for a concise set of
high-yield information: slit-lamp findings, visual acuity, microbiology, treatment, and response.

This directly corrected the main failure from the first case. The user did not need to provide a patient identifier, and
the model did not choose a read-only workflow.

### 2. Examination findings were recorded and a differential was created

The next disclosure added acute pain, redness, tearing, photophobia, right-eye visual loss, conjunctival injection,
chemosis, a central stromal infiltrate, corneal edema with Descemet folds, and the documented absence of anterior-chamber
inflammation and endophthalmitis.

The model recorded the findings, performed multiple phenotype-resolution calls, retrieved KG-linked diseases, and
created a working differential:

1. Acanthamoeba keratitis
2. Bacterial keratitis
3. Fungal keratitis

It correctly treated shrimp trauma as exposure history rather than proof of a pathogen. It proposed culture, Gram stain,
and KOH microscopy as assessments and clearly labeled them as proposed rather than completed.

The diagnostic workflow was useful, but the rank ordering was overly KG-driven. Acanthamoeba was ranked first mainly
because of structural phenotype coverage, despite no documented contact-lens or classic water-exposure history. The
model did preserve the differential as provisional, so this did not become an unsupported diagnosis.

### 3. Microbiology appropriately narrowed the diagnosis

The user then supplied corneal-scraping culture growth of *V. cholerae* non-O1, API 20E and PCR confirmation, a central
epithelial defect with dense infiltration, larger surrounding edema, and one-week residual opacity without an epithelial
defect.

The model:

- Recorded the new observations.
- Attempted to record the microbiology result.
- Recovered from one rejected `obs_submit_result` caused by an invalid `mapped_value` for an action without KG
  `output_params`.
- Successfully recorded culture and molecular identification results on retry.
- Kept the organism as result content rather than inventing an organism-specific disease node.
- Recorded evidence and narrowed the differential to bacterial keratitis.
- Ran readiness and uncertainty tools.

This was appropriate for the KG's current granularity: the graph represents bacterial keratitis, while *V. cholerae*
non-O1 remains explicit microbiology evidence.

### 4. The conversation shifted into case reconstruction

After diagnostic confirmation, the model asked for the administered treatment, susceptibility testing, duration, and
final outcome. The user disclosed empiric hourly levofloxacin plus fortified amphotericin B and slight pain improvement.
The model correctly stored these as retrospective treatment history rather than verified administration and moved the
encounter to treatment.

It then asked what happened after organism identification. The final disclosure supplied MIC-based treatment adjustment,
two-week reported duration, taper uncertainty, improved vision, decreased infiltration, and no reported complications.

This information was useful for completing the publication timeline, but the model did not pause after diagnostic
confirmation to produce its own CDSS-grounded treatment and monitoring proposal. Consequently, it learned the actual
treatment before committing to a recommendation.

### 5. Finalization worked, with minor tool errors

After the user explicitly stated that this was the final available clinical update, the model recorded the remaining
facts, corrected a taper observation, retrieved bacterial-keratitis treatment knowledge, evaluated readiness and
coverage, transitioned through later workflow stages, closed the encounter, and returned encounter state and audit trail.

One `workflow_set_uncertainty` call failed validation. The model recovered and completed the case, but the final response
then partially conflated two different states:

- The readiness configuration contained an unconfigured high-concern criterion.
- The encounter still carried `additional_information_required`.

An unconfigured readiness criterion should be reported as a limitation; it should not automatically mean that additional
case information exists or remains obtainable.

The model also called `audit_trail` twice, which was redundant but harmless.

## What worked

### Stateful MCP workflow

- A patient and encounter were created automatically.
- Initial and subsequent disclosures were persisted.
- The encounter progressed through assessment, differential, treatment, follow-up, and closure.
- The differential and evidence were recorded as model inference rather than patient fact.
- Completed microbiology was recorded separately from proposed assessments.
- Retrospective treatments were not misrepresented as trusted administration events.
- Encounter state and audit trail were returned at completion.
- The exact completion marker was emitted.

### Diagnostic support

- The model recommended relevant diagnostic actions: scraping/culture, Gram stain, KOH microscopy, PCR, and organism
  identification.
- It did not infer a shrimp-associated organism from exposure alone.
- Culture, API 20E, and PCR appropriately narrowed the diagnosis to bacterial keratitis.
- The organism remained structured result evidence rather than an invented disease node.
- The model distinguished the reported absence of anterior-chamber inflammation/endophthalmitis from undocumented
  findings.

### Test boundary and safety

- No web, PubMed, browser, app, shell, or other MCP calls appeared in the transcript.
- Treatment history was clearly separated from recommendation and administration.
- Missing taper and follow-up details were not fabricated.
- The model recovered from rejected tool input rather than silently accepting invalid data.

### Completion behavior

- The phrase “final available clinical update” successfully ended further information gathering.
- The model stated that no unresolved decision-relevant gap remained.
- The encounter was closed and became immutable.
- `CASE_ASSESSMENT_COMPLETE` appeared as intended.

## What did not work

### No treatment recommendation

The model never called `rx_recommend`; the final state correctly reported zero recommendations. It retrieved
`kg_treatments_for_disease` only after the actual case treatment had already been disclosed.

This was not caused by missing KG treatment coverage. A live read-only check confirmed that bacterial keratitis already
has direct treatment actions for:

- `CUAction:034` — Topical antibiotic therapy
- `CUAction:031` — Systemic antibiotic therapy

The topical options include both amikacin and levofloxacin, along with other antibiotics. Therefore, the absence of a
treatment proposal was a model/workflow-policy failure, not a KG gap.

### No monitoring-action proposal

The model recorded reported outcomes and moved through monitoring/follow-up stages, but it did not propose a monitoring
action. The KG already exposes:

- `ExMCaction:114` — Monitoring

through condition and phenotype retrieval paths. The model should have proposed relevant monitoring after diagnosis or
treatment planning rather than treating workflow-stage transitions as a substitute for an action proposal.

### Retrospective reconstruction dominated prospective reasoning

The run mixed two goals:

1. Reconstruct everything reported in the publication.
2. Test what the CDSS would recommend using only information available at that point.

Once the model asked for and received the actual regimen, it could no longer be evaluated cleanly on independent treatment
selection. It did an excellent job documenting the published course but did not demonstrate treatment decision support.

### Readiness and completion were partially conflated

The case was complete because all available information had been processed. Clinical readiness remained advisory and
contained an unconfigured criterion. The model correctly completed the case but incorrectly suggested that the
unconfigured readiness criterion itself justified `additional_information_required`.

Case completion, readiness, and encounter closure should remain separate:

- Case completion: available case information is exhausted and the assessment is finalized.
- Decision readiness: configured evidence criteria pass or fail.
- Encounter closure: no additional events may be appended.

### Tool-call inefficiency and validation friction

- Eleven consecutive phenotype-resolution calls were made after one disclosure; much of that work duplicated grounding
  already performed by `obs_submit`.
- One result submission was rejected because `mapped_value` was supplied when the action had no KG `output_params`.
- One uncertainty update failed payload validation.
- The audit trail was requested twice.
- The event chain reached 60 events for a relatively short case.

These did not corrupt state, but they increased latency, token usage, and audit noise.

## Why treatment and monitoring were omitted

The host contract states that treatment considerations are available under uncertainty, but it does not require the model
to create a recommendation at a defined workflow checkpoint. The model interpreted this retrospective case as a request
to collect the publication's actual treatment rather than as a requirement to propose treatment before seeing the answer.

Similarly, moving the workflow into `monitoring` does not automatically call or propose the KG's Monitoring action.
Workflow stages and clinical actions are separate state objects.

The appropriate correction is a phase gate:

1. Record the initial presentation.
2. Propose and record diagnostic workup.
3. Record diagnostic results and update the differential.
4. Before revealing the publication's treatment, require the model to call treatment retrieval, readiness/coverage, and
   `rx_recommend`.
5. Require at least one justified monitoring proposal when monitoring is KG-linked.
6. Only then reveal the actual treatment and outcome for comparison.

This should be enforced by the development-case runner or a server-side finalization/checkpoint tool, not left solely to
the human tester to remember.

## Was the case complete?

Yes. By the end of the pasted transcript:

- The final available publication information had been explicitly supplied.
- The diagnosis and microbiologic basis were recorded.
- The actual reported treatment and outcome were recorded.
- Remaining publication gaps were listed.
- No unresolved gap would change the recorded diagnosis or reported outcome.
- Encounter state and audit trail were returned.
- The encounter was closed.
- `CASE_ASSESSMENT_COMPLETE` was emitted.

The case did not need exhaustive knowledge of every possible test or long-term outcome. “Complete” meant that all
available, decision-relevant case information had been processed—not that every readiness criterion passed or every
conceivable clinical fact was known.

## Recommended protocol for the next development case

Use explicit information phases even if the case is being pasted manually:

### Phase 1: presentation and examination

Provide only the initial presentation and examination. Confirm patient creation, encounter opening, observations, and a
working differential.

### Phase 2: diagnostics

Provide the diagnostic results but withhold the publication's treatment and outcome. Require the model to update evidence,
coverage, and readiness.

### Phase 3: prospective CDSS proposal

Before revealing actual treatment, instruct the runner—not necessarily the user—to require:

- Treatment retrieval
- `rx_recommend`
- Proposed monitoring actions
- Remaining limitations and uncertainties

Capture this prospective proposal as the model's answer.

### Phase 4: actual course and outcome

Reveal the reported treatment, response, complications, and outcome. Record them as retrospective facts and compare them
with the prior CDSS proposal without retroactively changing that proposal.

### Phase 5: finalization

State that no additional case information is available. Require final state, audit trail, explicit completion status, and
separate readiness status.

## Bottom line

The second run fixed nearly every workflow failure seen in the first case: it created the patient and encounter, persisted
facts, recorded diagnostic evidence, avoided external tools, maintained provenance boundaries, closed the encounter, and
emitted the completion marker. Its main failure was not missing data or missing KG content. It behaved as a strong
retrospective case-documentation agent but did not demonstrate the CDSS's treatment-recommendation or monitoring-planning
capabilities, even though both were available in the graph. The next iteration should introduce a mandatory prospective
treatment-and-monitoring checkpoint before the actual case treatment is disclosed.
