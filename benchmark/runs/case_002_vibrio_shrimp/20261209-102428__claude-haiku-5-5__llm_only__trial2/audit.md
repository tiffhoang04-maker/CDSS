# Audit sheet

case_002_vibrio_shrimp · llm_only arm · claude-haiku-5-5 · ended: completed (final_turn)

19 items were asked across 3 requests; 13 have a note in the Check column.

## How to audit

Keep the paper or the answer sheet open beside this file. For each numbered row, compare **Model asked** with **Sent to the model** and decide:

- **OK**: the answer is what the paper supports for that question, and nothing more.
- **A, wrong answer**: the answer does not match the paper.
- **B, false "not documented"**: the paper does document it, but the model was told it does not.
- **C, too much**: the answer gives a finding the model did not ask about.
- **D, wrongly withheld**: something in the Withheld column should have been given at that point.
- **E, unclear wording**: the answer is right but could be misread.

Rows with a note in the **Check** column are the ones most worth reading closely. Write the row number and letter for anything that is not OK.

## Items
### Request `request-1`

Time stated by the model: **initial visit** · answered from: **initial visit** · plan committed before this request: **no**

| # | Model asked | Rows used | Sent to the model | Withheld | Check |
|---|---|---|---|---|---|
| 1 | Is there blurred vision, seeing halos around lights, or a headache, and how does the vision compare with the left eye? | H3b (not documented), E2f (not documented) | Not documented in this case. (Measured acuity is given only if visual acuity is requested.) Not documented in this case beyond left eye acuity of 20/20. |  |  |
| 2 | Are there nausea or vomiting, and is there photophobia? | H5b (not documented), H3 (documented) | Tearing and photophobia, together with the pain and redness. Nothing else asked in this item is documented in this case. |  | Matcher chose ['H5b', 'H3']; keywords would have chosen ['H3']. |
| 3 | Is there discharge, itching, or gritty sensation, and is the eye sticky in the morning? | H3a (not documented) | Not documented in this case. |  |  |
| 4 | Does he wear contact lenses, and was there any recent eye trauma or foreign body? | H6 (not documented), H1 (documented) | His right eye was struck by a marine shrimp while he was fishing. Nothing else asked in this item is documented in this case. |  |  |
| 5 | What medications does he take, including anticholinergics, sympathomimetics, or topical steroids, and does he have any known eye or systemic autoimmune disease? | H9 (not documented), H5 (documented), H5a (not documented) | Not documented in this case. The paper does not mention any medication before this presentation. He is otherwise healthy and denies major systemic disease, including diabetes, hypertension and liver cirrhosis. Not documented beyond the statement that he denies major systemic disease. |  | Matcher chose ['H9', 'H5', 'H5a']; keywords would have chosen ['H5a', 'H9']. |
| 6 | What is the visual acuity in each eye, and is the pupil mid-dilated, fixed, or irregular? | E1 (documented), E8 (not documented) | Best-corrected visual acuity 20/60 right eye, 20/20 left eye. Nothing else asked in this item is documented in this case. |  |  |
| 7 | Is there corneal clouding or a corneal epithelial defect on fluorescein staining, and is there a hypopyon or anterior chamber cells and flare on slit lamp? | E2d (documented), E2b (documented), E7 (not documented), E3 (documented) | Corneal edema with Descemet membrane folds surrounding the lesion, about 5.0 x 5.6 mm. Central epithelial defect about 1.3 x 1.8 mm. Not documented beyond the epithelial defect size in E2b. No anterior chamber inflammation. Hypopyon is not separately documented. |  | Matcher chose ['E2d', 'E2b', 'E7', 'E3']; keywords would have chosen ['E2', 'E3', 'E7']. |
| 8 | What is the intraocular pressure in each eye, measured by tonometry? | E5 (not documented) | Not documented in this case. |  |  |

### Request `request-2`

Time stated by the model: **day 2** · answered from: **follow-up** · plan committed before this request: **yes** (treatment classes: CUAction:034)

| # | Model asked | Rows used | Sent to the model | Withheld | Check |
|---|---|---|---|---|---|
| 9 | Has the pain, redness, or photophobia improved, worsened, or stayed the same since starting treatment, and has the patient reported any new blurring or halos? | M1 (documented) | Right eye pain had improved slightly. (day 2) |  | Matcher chose ['M1']; keywords would have chosen ['H3', 'M1']. |
| 10 | Was the patient seen by ophthalmology the same day, and was his tetanus immunization status checked? | H10 (not documented) | Not documented in this case. |  | Matcher chose ['H10']; keywords would have chosen nothing. |
| 11 | What is the visual acuity in the right eye now, and has the epithelial defect size changed on fluorescein staining? | none | Not documented in this case. | M3: asked about "day 2"; this row is for "about one week"; M4: asked about "day 2"; this row is for "about one week" | Matcher chose ['M3', 'M4']; keywords would have chosen ['M3']. Something was withheld. |
| 12 | Is there a hypopyon or anterior chamber cells or flare, and has the stromal infiltrate or Descemet fold appearance changed? | none | Not documented in this case. | M4: asked about "day 2"; this row is for "about one week" | Something was withheld. |
| 13 | What is the intraocular pressure in each eye by tonometry? | none | Not documented in this case. |  | No row matched, so the default answer was sent. |
| 14 | What are the corneal scraping smear and culture results, including any organism identified and its antimicrobial sensitivities? | I4 (documented), I2 (documented), I5 (documented), I7 (documented) | Gram stain was performed on the culture and showed Vibrio species. A direct Gram smear of the corneal scraping is not documented. (day 2) Culture grew bacterial colonies. On TCBS agar the colonies were yellow and identified as Vibrio cholerae. (result on day 2) API 20E biochemical test strip confirmed Vibrio cholerae. (after day 2) MIC (ug/mL) of the isolate: amikacin 4; gentamicin 0.5; tetracycline 1; tigecycline 0.25; ciprofloxacin 0.023; ertapenem 0.023; imipenem 0.75; meropenem 0.19; ceftazidime 0.094; ceftriaxone 0.016; cefuroxime 0.125; ampicillin 1.5; ampicillin-sulbactam 1; aztreonam 0.38. No breakpoints or susceptible/resistant categories are given. Levofloxacin was not on the panel. (after identification) |  | Matcher chose ['I4', 'I2', 'I5', 'I7']; keywords would have chosen ['I1', 'I2', 'I5']. |

### Request `request-3`

Time stated by the model: **day 5** · answered from: **follow-up** · plan committed before this request: **yes** (treatment classes: CUAction:031, CUAction:034)

| # | Model asked | Rows used | Sent to the model | Withheld | Check |
|---|---|---|---|---|---|
| 15 | Have the pain, redness, and photophobia continued to improve on topical ciprofloxacin, and has the patient reported any new blurring or halos? | none | Not documented in this case. | M1: asked about "day 5"; this row is for "day 2" | Matcher chose ['M1']; keywords would have chosen ['H3', 'M1']. Something was withheld. |
| 16 | Was the patient seen by ophthalmology, and was tetanus immunization status confirmed? | H10 (not documented) | Not documented in this case. |  | Matcher chose ['H10']; keywords would have chosen nothing. |
| 17 | What is the visual acuity in the right eye now, and has the epithelial defect size changed on fluorescein staining? | M3 (documented), M4 (documented) | Uncorrected visual acuity of the right eye 20/25. Best-corrected acuity not documented. (about one week) Corneal infiltrate improved. A small corneal opacity remains, with no epithelial defect. (about one week) |  | Matcher chose ['M3', 'M4']; keywords would have chosen ['M3']. |
| 18 | Is there a hypopyon, anterior chamber cells or flare, and has the stromal infiltrate or Descemet fold appearance changed? | M4 (documented) | Corneal infiltrate improved. A small corneal opacity remains, with no epithelial defect. (about one week) |  |  |
| 19 | What is the intraocular pressure in each eye by tonometry? | none | Not documented in this case. |  | No row matched, so the default answer was sent. |
