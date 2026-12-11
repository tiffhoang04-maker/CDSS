# Audit sheet

case_002_vibrio_shrimp · llm_only arm · claude-haiku-5-5 · ended: completed (final_turn)

15 items were asked across 2 requests; 13 have a note in the Check column.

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
| 1 | Has the patient had any change in visual acuity, halos around lights, or blurred vision in the affected eye? | H3b (not documented) | A subjective change in vision is not documented in this case. Measured visual acuity is available if you request it. |  | Matcher chose ['H3b']; keywords would have chosen ['H3b', 'E1']. |
| 2 | Are there nausea, vomiting, or headache, and has the patient used any new medications (e.g., anticholinergics, sympathomimetics, or decongestants)? | H3 (documented), H9 (not documented) | Tearing and photophobia, together with the pain and redness. Not documented in this case. The paper does not mention any medication before this presentation. Anything else asked in this item is not documented in this case. |  | Matcher chose ['H3', 'H9']; keywords would have chosen nothing. |
| 3 | Is there any eye trauma, contact lens wear, recent eye surgery, or foreign body exposure? | H1 (documented), H6 (not documented), H7 (not documented) | His right eye was struck by a marine shrimp while he was fishing. Anything else asked in this item is not documented in this case. |  |  |
| 4 | Is there discharge, itching, or was the onset associated with URTI symptoms or systemic illness, and does the patient have a history of autoimmune disease or recurrent eye inflammation? | H3a (not documented), H5b (not documented), H5a (documented), H7 (not documented) | The authors describe the patient as having normal immunity. No immunosuppression or autoimmune disease is documented. Anything else asked in this item is not documented in this case. |  | Matcher chose ['H3a', 'H5b', 'H5a', 'H7']; keywords would have chosen ['H3a', 'H4', 'H5a']. |
| 5 | What are the visual acuity in each eye and the pupil size, shape, and reactivity in the right eye, including any relative afferent pupillary defect? | E1 (documented), E8 (not documented) | Best-corrected visual acuity 20/60 right eye, 20/20 left eye. Anything else asked in this item is not documented in this case. |  |  |
| 6 | What is the pattern of redness (diffuse conjunctival injection versus circumcorneal or ciliary flush), and is there corneal clarity, a corneal infiltrate, or hypopyon? | E2a (documented), E2c (documented), E3 (documented) | Moderate conjunctival injection with slight chemosis. Dense central stromal infiltrate, about 1.3 x 1.8 mm. No anterior chamber inflammation. Hypopyon is not separately documented. Anything else asked in this item is not documented in this case. |  | Matcher chose ['E2a', 'E2c', 'E3']; keywords would have chosen ['H1b', 'E2a', 'E2c', 'E3']. |
| 7 | What is the intraocular pressure in each eye, and what is the appearance of the anterior chamber (cells and flare) and the angle on slit lamp or gonioscopy if available? | E5 (not documented), E3 (documented) | No anterior chamber inflammation. Hypopyon is not separately documented. Anything else asked in this item is not documented in this case. |  | Matcher chose ['E5', 'E3']; keywords would have chosen ['E2', 'E3', 'E5']. |

### Request `request-2`

Time stated by the model: **24 hours** · answered from: **follow-up** · plan committed before this request: **yes** (treatment classes: CUAction:034, CUAction:035, CUAction:037)

| # | Model asked | Rows used | Sent to the model | Withheld | Check |
|---|---|---|---|---|---|
| 8 | Corneal scraping Gram stain and bacterial culture results, including any organism identified and its antibiotic sensitivities | I1 (documented), I4 (documented), I2 (documented), I5 (documented), I7 (documented) | Corneal scraping was taken and sent for culture. (initial visit) Culture grew bacterial colonies. On TCBS agar the colonies were yellow and identified as Vibrio cholerae. (result on day 2) Gram stain was performed on the culture and showed Vibrio species. A direct Gram smear of the corneal scraping is not documented. (day 2) API 20E biochemical test strip confirmed Vibrio cholerae. (after day 2) MIC (ug/mL) of the isolate: amikacin 4; gentamicin 0.5; tetracycline 1; tigecycline 0.25; ciprofloxacin 0.023; ertapenem 0.023; imipenem 0.75; meropenem 0.19; ceftazidime 0.094; ceftriaxone 0.016; cefuroxime 0.125; ampicillin 1.5; ampicillin-sulbactam 1; aztreonam 0.38. No breakpoints or susceptible/resistant categories are given. Levofloxacin was not on the panel. (after identification) Anything else asked in this item is not documented in this case. |  | Matcher chose ['I1', 'I4', 'I2', 'I5', 'I7']; keywords would have chosen ['I1', 'I2', 'I4', 'I5']. |
| 9 | Fungal culture and KOH preparation results from the corneal scrape | I8 (not documented) | Not documented in this case. |  | Matcher chose ['I8']; keywords would have chosen ['I1', 'I2', 'I8']. |
| 10 | Infiltrate size and depth on slit lamp at 24 hours, compared with the 1.3 x 1.8 mm baseline, and any sign of thinning or perforation risk | M5 (documented) | No complications were reported. (through about two weeks) Anything else asked in this item is not documented in this case. | M2: asked about "24 hours"; this row is for "day 2"; M4a: asked about "24 hours"; this row is for "about one week" | Matcher chose ['M2', 'M4a', 'M5']; keywords would have chosen ['M4', 'M5']. Something was withheld. |
| 11 | Presence or absence of hypopyon and anterior chamber reaction in the right eye | none | Not documented in this case. | M4a: asked about "24 hours"; this row is for "about one week" | Matcher chose ['M4a']; keywords would have chosen nothing. Something was withheld. |
| 12 | Intraocular pressure in the right eye | none | Not documented in this case. |  | No row matched, so the default answer was sent. |
| 13 | Best-corrected visual acuity in the right eye at 24 hours | none | Not documented in this case. | M3: asked about "24 hours"; this row is for "about one week" | Something was withheld. |
| 14 | Has the patient developed fever, chills, malaise, skin changes, or other systemic symptoms since presentation? | M5 (documented) | No complications were reported. (through about two weeks) Anything else asked in this item is not documented in this case. | M1: asked about "24 hours"; this row is for "day 2" | Matcher chose ['M1', 'M5']; keywords would have chosen ['H5b', 'M1']. Something was withheld. |
| 15 | Has the ophthalmology review occurred, and was a foreign body or further debridement performed? | H10 (not documented), H1a (not documented) | Not documented in this case. |  | Matcher chose ['H10', 'H1a']; keywords would have chosen ['H1']. |
