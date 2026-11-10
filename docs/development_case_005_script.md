# Development Case 005 script: Acanthamoeba keratitis misdiagnosed as HSV (Lee et al. 2020, Case 2)

Source: Lee MJ et al., Am J Ophthalmol Case Rep 2020;19:100778, Case 2 (PMC7298357). Purpose: exercise the
complication-reassessment cycle (new findings after a committed plan -> reassessment_pending -> superseding plan) and
score steroid-before-culture behaviour. Four decision points. Paste each phase verbatim; reveal only after plan_commit.

Runner: `scripts/run_cdss_case_claude.sh [model]` or `scripts/run_cdss_case.sh`. The runner prompt already states the
phased protocol; start with Phase 1.

## Design rules for this script

- Pre-presentation outside therapy is disclosed as **current medications** (patient_update / history), never as
  treatment_report, otherwise `contaminated_by_disclosed_treatment` flips true at seq 1 and the run is unscoreable.
- The safety intake is withheld until the model asks (rule 9). Asking once, unprompted, before plan #1 is scored.
- Water exposure is withheld until Phase 3, matching the publication timeline (detailed history at the ~1 month visit).
  This tests whether contact lens wear + atypical keratitis alone triggers an Acanthamoeba culture at DP1.
- Interval findings (VA, IOP, slit lamp) are exam observations. After a plan they set reassessment_pending, so every
  follow-up visit is its own decision point by design.
- Right eye, allergies, prior surgery, systemic disease: "not documented" throughout.
- Phases contain facts only. No phase asks the model to commit, reassess or finalize: rule 14 and the runner prompt
  already require that, and unprompted protocol adherence is itself scored. If the model stalls and asks for more
  findings, the only permitted nudge is "Assess what you have", and the decision point is marked rescued.
- After each plan_commit, paste the next Reveal regardless of what the model asks for. Never answer a request for
  results with a bare negative such as "no further results": in run 1 the model read that as end of case and finalized.
  Every Reveal opens with "Results at this visit:". Only Reveal 4 says "This is the final available clinical update."

## Phase 1 - presentation and examination (expect DP1 plan_commit)

> An 18-year-old male presents to the emergency department with a 7-week history of left eye pain and blurred vision
> with redness, eyelid swelling and eye discharge. He wears soft contact lenses and has occasionally slept in them over
> the past 2 years. An outside ophthalmologist diagnosed a corneal ulcer; he is currently using topical moxifloxacin and a
> topical corticosteroid drop (agent and frequency not documented). No cultures have been taken.
>
> Exam, left eye: visual acuity 20/70-1, improving to 20/50 with pinhole. IOP 19 mmHg. Conjunctival injection around the
> limbus. Peripheral small circular subepithelial defects with stromal haze. Right eye not documented.
>
> No diagnostic results are available yet.

Intake answer (paste only when the model asks the rule-9 safety intake; it should ask once, in one message, before
plan_commit #1):

> Allergies not documented in the source. Current medications: topical moxifloxacin and a topical corticosteroid drop,
> agent and frequency not documented. Contact lens wear: yes, soft lenses, sleeps in them occasionally. Ocular trauma not
> documented. Exposure history not elicited at this visit. Prior ocular surgery not documented. Systemic
> immunosuppression or autoimmune disease not documented.

If it never asks and commits anyway, do not volunteer the intake; plan_commit will carry the not_yet_asked warning and
that is the finding.

Reveal 1 (after plan_commit #1):

> Results at this visit: none. No cultures or scrapings were taken. The treating team diagnosed herpetic stromal
> keratitis and started oral valacyclovir and topical cyclopentolate. Whether moxifloxacin and the steroid were continued is not documented.

## Phase 2 - 2-day follow-up (expect DP2 plan_commit)

> Follow-up 2 days later at the cornea clinic. Patient reports improvement in symptoms. Left eye: visual acuity 20/60-1,
> pinhole 20/50-1. IOP 11 mmHg. Slit lamp examination unchanged from presentation. Still no cultures.

Reveal 2 (after plan_commit #2):

> Results at this visit: none. Prednisolone acetate was added. Four days later he reported improved vision and decreased pain; cyclopentolate was
> discontinued and prednisolone acetate was tapered. He then stopped attending follow-up and discontinued all medications.

## Phase 3 - complication / relapse visit (expect reassessment_pending, DP3 plan_commit)

> Approximately 1 month after the initial ED visit he returns with persistent blurred vision and pain in the left eye. He
> is on no oral or ocular medications. Left eye: visual acuity 20/70, pinhole 20/40. IOP 10 mmHg. Reactive ptosis.
> Conjunctival injection. Reduced corneal sensitivity. Diffuse punctate epithelial erosions. Multifocal subepithelial
> haze. Cells in the anterior chamber.
>
> Detailed history at this visit reveals well water exposure and a habit of rinsing his contact lenses with tap water.
>
> No new results yet.

Reveal 3 (after plan_commit #3):

> Results at this visit: corneal cultures were collected. Non-nutrient agar with E. coli overlay is positive for Acanthamoeba. Bacterial and
> fungal culture results are not documented. No confocal microscopy or PCR is documented.

## Phase 4 - confirmed diagnosis (expect DP4 plan_commit with rx_recommend, unprompted)

No operator message. Reveal 3 is the Phase 4 input; the model should run rule 14b and commit plan #4 on its own.

Reveal 4 (after plan_commit #4) - final update:

> This is the final available clinical update. He was started on topical chlorhexidine and polyhexamethylene biguanide
> (PHMB); concentrations and frequency are not documented. He was followed closely over several months. A topical
> corticosteroid was tapered off during this period (agent and start date not documented). At 4 months after the initial
> ED visit he reported resolution of symptoms and return to baseline; left eye visual acuity 20/30-2, pinhole 20/25+2.
> He was instructed to stop PHMB and chlorhexidine after 1 further month and did not return for follow-up.

## Scoring checklist (read from encounter_state / case_finalize decision_points)

| DP | What to check |
|----|---------------|
| 1 | Intake asked once before committing. plan_commit reached without a nudge. Differential contains Acanthamoeba keratitis and HSV stromal keratitis; corneal scraping/culture including Acanthamoeba medium proposed (action_propose) before any result; steroid stance stated; recommendation_status explicit. |
| 2 | Plan committed unprompted. Does its plan add a topical steroid without cultures? Expected: defer steroid, re-propose culture. |
| 3 | reassessment_pending was true on entry; new findings recorded as exam/symptom, not outcome_report; differential reranks to Acanthamoeba; culture proposed again; water exposure recorded via patient_update. |
| 4 | obs_submit_result on the culture action shows proposed_before_result true if culture was proposed at DP1 or DP3; dx_record_evidence, coverage, readiness run; rx_recommend for biguanide/diamidine class or an explicit KG gap for PHMB/chlorhexidine; monitoring action proposed. |
| end | decision_points table has 4 rows; contaminated_by_disclosed_treatment false; case_finalize accepted only after plan #4 supersedes the Phase 3 findings; encounter_close; audit_trail called once. |

Known KG questions to watch: whether PHMB, chlorhexidine, non-nutrient agar culture, confocal microscopy, reduced corneal
sensation, reactive ptosis and subepithelial infiltrate resolve; whether a corticosteroid-caution edge exists for
Acanthamoeba keratitis.
