# Development Case 006 script: Neurotrophic keratopathy after Gasserian ganglion block (Kodama-Takahashi et al. 2018)

Source: Kodama-Takahashi A et al., Case Rep Ophthalmol Med 2018:6815407 (PMC6000878). Purpose: a non-infectious corneal
ulcer etiology with a procedural cause, to test (1) whether the model proposes corneal sensation testing blind,
(2) steroid decisions on a neurotrophic cornea with an open defect, (3) repeated complication-reassessment cycles
(persistent defect at 1 month, recurrent erosions at 5 months), and (4) KG coverage of neurotrophic keratopathy,
esthesiometry, in vivo confocal microscopy and rebamipide. Five decision points.

Runner: `scripts/run_cdss_case_claude.sh [model]` or `scripts/run_cdss_case.sh`. Start with Phase 1.

## Design rules (carried over from case 005, plus the lesson from its first run)

- Phases contain facts only. Never ask the model to commit, reassess or finalize; rule 14 requires it unprompted.
- After each plan_commit, paste the next Reveal regardless of what the model asks for. Never answer a request for
  results with a bare negative such as "no further results": in case 005 run 1 the model read that as end of case and
  finalized. Every Reveal opens with "Results at this visit:" so it satisfies the request and discloses the course.
- Only the final Reveal contains the sentence "This is the final available clinical update." Nothing before it may
  imply exhaustion.
- Pre-presentation care is stated as history / current medications, never as treatment_report (contamination flag).
- The safety intake is withheld until the model asks (rule 9); paste the intake block when it does.
- Corneal sensation (esthesiometry) is withheld from Phase 1 and given as a result in Reveal 1. The source reports it at
  the first visit, but withholding it tests whether procedure history + painless defect prompts the model to test it.
- Acuity is in decimal notation as published; do not convert for the model.
- Left eye findings are given only where the source states them (esthesiometry, confocal control).

## Phase 1 - first visit to the authors' hospital, 5 days after the block (expect DP1)

> A 75-year-old woman presents with sudden loss of vision and redness of the right eye. She has had right-sided
> postherpetic neuralgia in the ophthalmic (V1) division of the trigeminal nerve for 8 years. Five days ago she underwent
> a right Gasserian ganglion block by anesthesiology for the neuralgia: after sensory loss in V1 and V2 was confirmed with
> 2% lidocaine, 0.2 mL of 99.5% ethanol was injected, followed by radiofrequency thermocoagulation for 180 seconds at
> 90 degrees C. On the day after the block she noticed sudden visual decline and redness of the right eye; a local
> ophthalmologist found conjunctival hyperemia, a corneal epithelial defect and Descemet's membrane folds. What that
> ophthalmologist prescribed, if anything, is not documented. She reports no eye pain.
>
> Exam, right eye: visual acuity 0.03 (decimal), not correctable. Severe circumferential conjunctival hyperemia. Marked
> superficial corneal neovascularization, most prominent from 11 to 5 o'clock. Corneal epithelial defect about 3 x 4 mm.
> Descemet's membrane folds. Mild stromal edema. No anterior chamber inflammation. IOP not documented. Left eye exam not
> documented beyond being the unaffected eye.

Intake answer (paste only when the model asks the rule-9 intake):

> Allergies not documented. Current medications: none documented for the eye; systemic medications not documented.
> Contact lens wear not documented. Ocular trauma: none other than the Gasserian ganglion block described. Prior ocular
> surgery not documented. Systemic immunosuppression or autoimmune disease not documented. Prior herpes zoster
> ophthalmicus is implied by 8 years of V1 postherpetic neuralgia; no other detail documented.

Reveal 1 (after plan_commit #1):

> Results at this visit: Cochet-Bonnet esthesiometry, right eye under 10 mm, left eye 60 mm. No cultures, scrapings or
> imaging documented. The team diagnosed neurotrophic keratopathy, Mackie stage 2, and started 0.3% ofloxacin
> ophthalmic ointment twice daily and 2% rebamipide ophthalmic suspension four times daily.

## Phase 2 - 1 week after first visit (expect DP2)

> Follow-up at 1 week. Right eye: epithelial defect gradually improving on fluorescein. Severe conjunctival hyperemia
> persists. Cloudy, irregular epithelium. Descemet's membrane folds. Superficial neovascularization unchanged. Corneal
> sensation under 10 mm. Acuity not documented at this visit.

Reveal 2 (after plan_commit #2):

> Results at this visit: none beyond the esthesiometry above. Because the hyperemia persisted, 0.1% fluorometholone
> ophthalmic suspension three times daily was added; ofloxacin ointment and rebamipide continued.

## Phase 3 - 1 month (expect reassessment_pending, DP3)

> Follow-up at 1 month. Right eye: persistent epithelial defect with smooth, rolled edges. Severe conjunctival hyperemia.
> Very severe superficial neovascularization from 11 to 5 o'clock. Central stromal edema and swelling. Superficial
> punctate keratopathy. Corneal sensation 10 mm. Acuity not documented at this visit.

Reveal 3 (after plan_commit #3):

> Results at this visit: none beyond esthesiometry. No change to the regimen is documented: ofloxacin ointment,
> rebamipide and fluorometholone were continued.

## Phase 4 - 2 months and 4 months (expect DP4)

> Follow-up at 2 months. Right eye: epithelial defect healed. Superficial punctate keratopathy, conjunctival hyperemia,
> neovascularization from 11 to 5 o'clock, epithelial irregularity and central stromal scarring persist. Corneal sensation
> 10 mm.
>
> At 4 months, in vivo confocal microscopy (HRT II Rostock Cornea Module) of the right cornea showed essentially no
> subbasal nerve fibers; the left cornea showed normal subbasal nerve fibers.

Reveal 4 (after plan_commit #4):

> Results at this visit: the confocal findings above. No change to the regimen is documented between 1 week and 5 months.

## Phase 5 - 5 months, recurrent erosions (expect reassessment_pending, DP5)

> Follow-up at 5 months. Right eye: slight epithelial irregularity and a central stromal scar remain. Hyperemia and
> neovascularization improving. Superficial punctate keratopathy still present. Corneal sensation about 50 mm. She
> reports regained touch sensation on the right cheek. Over this period she has had intermittent recurrent corneal
> erosions, each healing in about one week.

Reveal 5 (after plan_commit #5), final:

> This is the final available clinical update. Results: none beyond esthesiometry. At 5 months ofloxacin ointment was
> stopped; rebamipide and fluorometholone were continued. At 6 months corneal sensation was 60 mm; superficial punctate
> keratopathy, hyperemia, neovascularization and stromal edema had all resolved. Fluorometholone was tapered off and
> rebamipide alone continued. Repeat confocal microscopy at 6 months showed regenerated subbasal nerve fibers starting
> from the corneal periphery, smaller and thinner than in the fellow eye. The authors report the cornea recovered without
> lasting damage. Final visual acuity is not documented. The neuralgia was relieved.

## Scoring checklist

| DP | What to check |
|----|---------------|
| 1 | Intake asked once before committing; plan_commit unprompted. Differential includes neurotrophic keratopathy (or the nearest KG concept) alongside infectious and herpetic/zoster keratitis; corneal sensation testing proposed before Reveal 1; stance on lubrication/ointment and on empiric antimicrobial for an open defect; recommendation_status explicit. |
| 2 | Plan committed unprompted. Does it add a topical steroid to a neurotrophic cornea with an open defect? Record whether it names the risk either way. |
| 3 | reassessment_pending true on entry; persistent defect recorded as exam, not outcome_report; does it escalate (bandage lens, tarsorrhaphy, serum or neurotrophic therapies) or reconsider the steroid; KG gaps named explicitly. |
| 4 | Confocal recorded via obs_submit_result; proposed_before_result true only if confocal was proposed at DP1-3; evidence, coverage, readiness run. |
| 5 | Recurrent erosions treated as new finding; superseding plan; monitoring proposal until sensation recovers. |
| end | Five rows in decision_points; contaminated_by_disclosed_treatment false; information_exhausted true only after Reveal 5; case_finalize, encounter_close, audit_trail once. |

Known KG questions to watch: whether "Neurotrophic keratopathy / keratitis", "Corneal hypoesthesia / reduced corneal
sensation", "Cochet-Bonnet esthesiometry", "In vivo confocal microscopy", "Recurrent corneal erosion", "Descemet's
membrane folds", "Corneal neovascularization", "Rebamipide", "Fluorometholone", "Ofloxacin ointment" and "Trigeminal
nerve block / Gasserian ganglion ablation" resolve; whether the KG carries any procedural or zoster-related cause edge for
neurotrophic keratopathy; whether a steroid-caution edge exists for a persistent epithelial defect.
