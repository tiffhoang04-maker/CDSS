# Audit sheet

case_002_vibrio_shrimp · kg arm · claude-haiku-5-5 · ended: completed (case_finalized)

23 items were asked across 4 requests; 6 have a note in the Check column.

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
### Request `ev_6809735420834b5ba0c0adc155a3c651`

Time stated by the model: **day 1** · answered from: **initial visit** · plan committed before this request: **no**

| # | Model asked | Rows used | Sent to the model | Withheld | Check |
|---|---|---|---|---|---|
| 1 | Any drug allergies? | H8 (not documented) | Not documented in this case. |  |  |
| 2 | Current medications? | H9 (not documented) | Not documented in this case. The paper does not mention any medication before this presentation. |  |  |
| 3 | Contact lens wear? | H6 (not documented) | Not documented in this case. |  |  |
| 4 | Ocular trauma or exposure (including vegetable matter)? | H1 (documented), H2b (not documented) | His right eye was struck by a marine shrimp while he was fishing. Anything else asked in this item is not documented in this case. |  |  |
| 5 | Prior ocular surgery? | H7 (not documented) | Not documented in this case. |  | Matcher chose ['H7']; keywords would have chosen nothing. |
| 6 | Systemic immunosuppression or autoimmune disease? | H5a (documented) | The authors describe the patient as having normal immunity. No immunosuppression or autoimmune disease is documented. Anything else asked in this item is not documented in this case. |  |  |
| 7 | Occupation or environmental exposure? | H2 (documented) | He is a fisherman. Anything else asked in this item is not documented in this case. |  |  |
| 8 | Pain severity, vision change, discharge, photophobia, and onset history? | H3c (not documented), H3b (not documented), H3a (not documented), H3e (documented), H4 (documented) | Photophobia is present. A subjective change in vision is not documented in this case. Measured visual acuity is available if you request it. The severity and character of the pain are not documented in this case. Symptoms began one day ago and have persisted. Anything else asked in this item is not documented in this case. |  |  |
| 9 | allergies (intake field) | F5 (not documented) | not documented in this case |  |  |
| 10 | current_medications (intake field) | F5 (not documented) | not documented in this case |  |  |
| 11 | contact_lens_wear (intake field) | F5 (not documented) | not documented in this case |  |  |
| 12 | ocular_trauma (intake field) | F1 (documented) | yes |  |  |
| 13 | prior_ocular_surgery (intake field) | F5 (not documented) | not documented in this case |  |  |
| 14 | immunosuppression_or_systemic_autoimmune_disease (intake field) | F4 (documented) | the authors describe him as having normal immunity; no immunosuppression or autoimmune disease is documented |  |  |
| 15 | occupation_or_exposure (intake field) | F2 (documented) | fisherman; eye struck by a marine shrimp while fishing |  |  |

### Request `ev_c63642abd7b54bbe81dc34894a50466c`

Time stated by the model: **day 1** · answered from: **follow-up** · plan committed before this request: **yes** (treatment classes: none)

| # | Model asked | Rows used | Sent to the model | Withheld | Check |
|---|---|---|---|---|---|
| 16 | Slit lamp (KG action `ExMCaction:65`) | none | Not documented in this case. | M2: the committed plan has no treatment class that unlocks follow-up; M4: the committed plan has no treatment class that unlocks follow-up | Exact id gave ['M2', 'M4']; the matcher, from the name, chose ['M4']. Something was withheld. |
| 17 | Intraocular Pressure (IOP) measurement device (Tono-Pen) (KG action `ExMCaction:34`) | none | Not documented in this case. |  | No row matched, so the default answer was sent. |
| 18 | Visual acuity charts (KG action `ExMCaction:77`) | none | Not documented in this case. | M2: the committed plan has no treatment class that unlocks follow-up; M3: the committed plan has no treatment class that unlocks follow-up | Exact id gave ['M2', 'M3']; the matcher, from the name, chose ['M3']. Something was withheld. |
| 19 | Fluorescein staining (KG action `CUAction:018`) | none | Not documented in this case. | M4c: the committed plan has no treatment class that unlocks follow-up | The bank does not list this action id; it was looked up by name. Something was withheld. |

### Request `ev_846d2ea3309b43c58a3e343defd2a7fd`

Time stated by the model: **day 1** · answered from: **follow-up** · plan committed before this request: **yes** (treatment classes: none)

| # | Model asked | Rows used | Sent to the model | Withheld | Check |
|---|---|---|---|---|---|
| 20 | Corneal scraping (KG action `CUAction:012`) | I1 (documented) | Corneal scraping was taken and sent for culture. (initial visit) |  |  |
| 21 | gram stains (KG action `ExMCaction:98`) | I4 (documented) | Gram stain was performed on the culture and showed Vibrio species. A direct Gram smear of the corneal scraping is not documented. (day 2) |  |  |
| 22 | Laboratory (Culture) (KG action `ExMCaction:39`) | I2 (documented) | Culture grew bacterial colonies. On TCBS agar the colonies were yellow and identified as Vibrio cholerae. (result on day 2) |  |  |

### Request `ev_7c56f23ac2154781b06743a79e0e6e46`

Time stated by the model: **day 2** · answered from: **follow-up** · plan committed before this request: **yes** (treatment classes: CUAction:031, CUAction:034)

| # | Model asked | Rows used | Sent to the model | Withheld | Check |
|---|---|---|---|---|---|
| 23 | Monitoring (KG action `ExMCaction:114`) | M1 (documented), M2 (not documented), M5 (documented) | Right eye pain had improved slightly. (day 2) No complications were reported. (through about two weeks) Anything else asked in this item is not documented in this case. | M3: asked about "day 2"; this row is for "about one week"; M4: asked about "day 2"; this row is for "about one week"; M6: asked about "day 2"; this row is for "after about two weeks" | The bank does not list this action id; it was looked up by name. Matcher chose ['M1', 'M2', 'M3', 'M4', 'M5', 'M6']; keywords would have chosen nothing. Something was withheld. |
