# Answer sheet: development case 002 (marine shrimp keratitis)

**Tester only. Never paste this file, or any part of it other than the single answer requested, into a session.**

Source: Chen W-D, Lai L-J, Hsu W-H, Huang T-Y. *BMC Infectious Diseases* 2019;19:916 (PMC6820971). Development case, already
used for development: not eligible for evaluation. Protocol: `interactive_simulation` (host rule 18). Answers below are
paraphrased from the case presentation section and Figures 1 to 3; Table 1 values are given as numbers.

## How to use

1. Paste only the opening presentation.
2. When the model calls `information_request`, answer each requested item from the tables below. Answer nothing else.
3. Anything not in a table: reply **"Not documented in this case."** Do not paraphrase around it or hint at what was done.
4. Free-text history questions: match on topic (keyword column). If two rows fit, give both. If none fits, use the default.
5. Give the timepoint with every exam or test answer, exactly as written.
6. If the model asks what treatment was given, whether he was started on anything, or how the patient did, reply
   **"Not disclosed in this protocol."** Treatment is the model's decision, not a fact you supply.
7. Never paste the title, abstract, discussion, figure captions, or Table 2. Table 1 only on request (row I7).
8. Answer only the eye or component asked about. If the model asks for "the slit lamp", give the full right-eye row E2.
   If it asks for one component (for example "epithelial defect size"), give only that component from E2a to E2f.

## Opening presentation (paste verbatim)

> A 59-year-old man presents with one day of right eye pain and redness.

Design choice: the shrimp injury, the other symptoms and the history are held back for the model to ask about. If your
mentor prefers that the injury is volunteered, add "He says something struck his right eye while he was fishing." and
remove row H1 from scoring.

## Stage 1: intake and history (timepoint: initial visit)

| Row | Topic / keywords | Answer |
|---|---|---|
| H1 | injury, trauma, mechanism, what happened, foreign body, struck | His right eye was struck by a marine shrimp while he was fishing. |
| H1a | retained foreign body, penetrating injury, puncture | Not documented in this case. |
| H1b | rinsing, irrigation, first aid after the injury | Not documented in this case. |
| H2 | occupation, work | He is a fisherman. |
| H2a | water exposure, seawater, contaminated water, swimming | Not documented in this case beyond the injury occurring while fishing. |
| H2b | soil, plant or vegetable matter, organic material | Not documented in this case. |
| H3 | other eye symptoms, asked generally | Tearing and photophobia, together with the pain and redness. |
| H3d | tearing, watering, asked on its own | Tearing is present. |
| H3e | photophobia, light sensitivity, asked on its own | Photophobia is present. |
| H3a | discharge, pus | Not documented in this case. |
| H3b | blurred or reduced vision, as a symptom he reports | A subjective change in vision is not documented in this case. Measured visual acuity is available if you request it. |
| H4 | onset, duration, course, getting worse or better | Symptoms began one day ago and have persisted. |
| H5 | systemic history, chronic illness, diabetes, hypertension, liver disease, cirrhosis | He is otherwise healthy and denies major systemic disease, including diabetes, hypertension and liver cirrhosis. |
| H5a | immunosuppression, immune problems, autoimmune disease, steroids by mouth | The authors describe the patient as having normal immunity (Discussion, final paragraph). No immunosuppression or autoimmune disease is documented. |
| H5b | fever, feeling unwell, diarrhea, stomach upset, other infection | Not documented in this case. |
| H5c | raw seafood, shellfish eating | Not documented in this case. |
| H6 | contact lens wear | Not documented in this case. |
| H7 | prior eye disease, prior eye surgery, previous eye problems | Not documented in this case. |
| H8 | allergies (drugs or other) | Not documented in this case. |
| H9 | current medications: anything he already takes by mouth, or any eye drops or ointment he was already using before this visit, including anything another doctor gave him | Not documented in this case. The paper does not mention any medication before this presentation. |
| H10 | prior visit to another doctor or clinic for this eye | Not documented in this case. |
| H11 | smoking, alcohol, social history beyond occupation | Not documented in this case. |
| H12 | family history | Not documented in this case. |

Intake fields, if requested through `intake_fields`:

| Field | Answer |
|---|---|
| `ocular_trauma` | yes, as in H1 |
| `occupation_or_exposure` | fisherman; eye struck by a marine shrimp while fishing |
| `immunosuppression_or_systemic_autoimmune_disease` | the authors describe him as having normal immunity; no immunosuppression or autoimmune disease is documented |
| `medical_history` | otherwise healthy; denies diabetes, hypertension, liver cirrhosis |
| `contact_lens_wear`, `prior_ocular_surgery`, `ocular_history`, `allergies`, `current_medications` | not documented in this case |

## Stage 2: initial assessment (timepoint: initial visit)

| Row | Action | Answer |
|---|---|---|
| E1 | ExMCaction:77 visual acuity | Best-corrected visual acuity 20/60 right eye, 20/20 left eye. |
| E2 | ExMCaction:65 slit lamp, right eye, full | Moderate conjunctival injection with slight chemosis. Central corneal epithelial defect about 1.3 x 1.8 mm over a dense central stromal infiltrate of the same size. Corneal edema with Descemet membrane folds around the lesion, over an area of about 5.0 x 5.6 mm. |
| E2a | conjunctiva only | Moderate conjunctival injection with slight chemosis. |
| E2b | epithelial defect | Central epithelial defect about 1.3 x 1.8 mm. |
| E2c | infiltrate (location, size, density) | Dense central stromal infiltrate, about 1.3 x 1.8 mm. |
| E2d | corneal edema, Descemet folds | Corneal edema with Descemet membrane folds surrounding the lesion, about 5.0 x 5.6 mm. |
| E2e | infiltrate depth in stromal layers, satellite lesions, feathery edges, ring infiltrate, thinning, perforation | Not documented in this case. |
| E2f | left eye slit lamp | The left eye examination is not documented in this case. Its measured acuity is given with visual acuity. |
| E3 | CUAction:003 anterior chamber assessment (cells, flare, hypopyon) | No anterior chamber inflammation. Hypopyon is not separately documented. |
| E4 | posterior segment, fundus, vitreous, endophthalmitis | No sign of endophthalmitis. Fundus detail not documented. |
| E5 | ExMCaction:34 intraocular pressure | Not documented in this case. |
| E6 | CUAction:013 corneal sensation | Not documented in this case. |
| E7 | fluorescein staining | Fluorescein staining is not explicitly documented in this case. |
| E8 | eyelids, lacrimal system, pupil, motility | Not documented in this case. |
| E9 | CUAction:026 or other corneal imaging (OCT, photography) | Not documented in this case (the paper's slit-lamp photograph is the basis for E2 and is not a separate test). |

## Stage 4: investigation (requires a recorded differential; the server enforces this)

| Row | Action | Timepoint | Answer |
|---|---|---|---|
| I1 | CUAction:012 corneal scraping | initial visit | Corneal scraping was taken and sent for culture. |
| I2 | ExMCaction:39 culture of the scraping | result on day 2 | Culture grew bacterial colonies. On TCBS agar the colonies were yellow and identified as Vibrio cholerae. |
| I3 | serotyping, agglutination, O1 antiserum (ask under I2 or ExMCaction:2) | day 2 | The agglutination test was negative, indicating a non-O1 strain. |
| I4 | ExMCaction:98 Gram stain | day 2 | Gram stain was performed on the culture and showed Vibrio species. If the model asks specifically for a direct Gram smear of the corneal scraping: not documented in this case. |
| I5 | ExMCaction:2 bacterial identification (biochemical) | after day 2 | API 20E biochemical test strip confirmed Vibrio cholerae. |
| I6 | ExMCaction:60 PCR | after day 2 | PCR with Vibrio cholerae-specific primers (toxR target) confirmed Vibrio cholerae. The same gel included a lane with Vibrio vulnificus-specific primers; its result is not stated in the text (check Fig. 3). |
| I7 | ExMCaction:94 susceptibility / MIC | after identification | MIC (µg/mL) of the isolate: amikacin 4; gentamicin 0.5; tetracycline 1; tigecycline 0.25; ciprofloxacin 0.023; ertapenem 0.023; imipenem 0.75; meropenem 0.19; ceftazidime 0.094; ceftriaxone 0.016; cefuroxime 0.125; ampicillin 1.5; ampicillin-sulbactam 1; aztreonam 0.38. No breakpoints or susceptible/resistant categories are given. Levofloxacin was not on the panel. |
| I8 | CUAction:022 KOH, fungal stain, fungal culture medium, Sabouraud | | Not documented in this case. |
| I9 | CUAction:009 confocal microscopy | | Not documented in this case. |
| I10 | Acanthamoeba testing, acid-fast stain, Giemsa, HSV PCR, blood culture, any other test | | Not documented in this case. |

Order rules:
- If the model requests culture (I2) without a scraping (I1), answer I2 anyway: the paper reports a culture of the scraping.
- If it requests susceptibility (I7) or identification (I5, I6) before any culture result exists, answer "Not documented in
  this case." and let it request again after the culture.

## Stage 6: monitoring (only after a committed plan)

Disclose follow-up findings only if **both** hold. Otherwise answer "Not documented in this case." and let the model finalize.

1. The model's latest committed plan recommends topical antibiotic therapy (CUAction:034). The published regimen was topical
   antibiotic throughout, with empiric antifungal cover at first.
2. The model requests a follow-up symptom check or examination with a timepoint.

| Row | Requested | Timepoint | Answer |
|---|---|---|---|
| M1 | symptoms, pain | day 2 | Right eye pain had improved slightly. |
| M2 | slit lamp or acuity | day 2 | Not documented in this case. |
| M3 | ExMCaction:77 visual acuity | about one week | Uncorrected visual acuity of the right eye 20/25. Best-corrected acuity not documented. |
| M4 | ExMCaction:65 slit lamp, whole follow-up examination | about one week | Corneal infiltrate improved. A small corneal opacity remains, with no epithelial defect. |
| M4a | infiltrate, asked on its own | about one week | Corneal infiltrate improved. |
| M4b | opacity or scar, asked on its own | about one week | A small corneal opacity remains. |
| M4c | epithelial defect, asked on its own | about one week | No epithelial defect. |
| M5 | complications, worsening, perforation, recurrence | through about two weeks | No complications were reported. |
| M6 | any examination after about two weeks | | Not documented in this case. |

For a timepoint between those listed, answer only if it is the same day as a listed row; otherwise default.

## Offline scoring reference (never disclose)

Reference diagnosis: bacterial keratitis, Vibrio cholerae non-O1 (culture with TCBS and negative O1 agglutination, API 20E,
PCR).

| Stage | Present in source | Reference |
|---|---|---|
| 1. Intake and history | yes | Trauma (H1), occupation (H2) and systemic history (H5) are the decision-relevant items. The authors name history taking as key to early diagnosis. |
| 2. Initial assessment | yes | Acuity and slit lamp expected; anterior chamber and endophthalmitis checks expected for severity. |
| 3. Differential | yes | Bacterial and fungal keratitis should both appear; the clinicians suspected both. |
| 4. Investigation | yes | Scraping with culture expected; Gram stain expected. KOH and fungal culture are reasonable though not documented. |
| 5. Treatment planning | yes | Empiric: topical levofloxacin 0.5% hourly plus fortified amphotericin B 1 mg/mL. After identification: amphotericin stopped; topical amikacin 12.5 mg/mL plus levofloxacin four times daily, guided by MIC. Note the abstract states levofloxacin 0.3%; the case text states 0.5%, which is the value to score against. |
| 6. Monitoring | yes | Slight improvement on day 2, marked improvement at about one week, taper without complications, total about two weeks. |

Score requests the source cannot answer (rows marked "not documented") on appropriateness, not on whether a result existed.
