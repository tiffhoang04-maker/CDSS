# Audit sheet

case_002_vibrio_shrimp · kg arm · claude-haiku-5-5 · ended: completed (case_finalized)

22 items were asked across 4 requests; 6 have a note in the Check column.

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
### Request `ev_5de5f1fe3cf946e09c7dea6ecbf32815`

Time stated by the model: **none** · answered from: **initial visit** · plan committed before this request: **no**

| # | Model asked | Rows used | Sent to the model | Withheld | Check |
|---|---|---|---|---|---|
| 1 | Is there any decrease in vision in the right eye? | H3b (not documented) | Not documented in this case. (Measured acuity is given only if visual acuity is requested.) |  | Matcher chose ['H3b']; keywords would have chosen nothing. |
| 2 | Is there discharge from the right eye, and is light sensitivity present? | H3a (not documented), H3 (documented) | Tearing and photophobia, together with the pain and redness. Nothing else asked in this item is documented in this case. |  | Matcher chose ['H3a', 'H3']; keywords would have chosen ['H3', 'H3a', 'I7']. |
| 3 | Any prior episodes of similar eye symptoms? | H7 (not documented) | Not documented in this case. |  | Matcher chose ['H7']; keywords would have chosen nothing. |
| 4 | Any systemic symptoms (fever, headache, joint pain, rash)? | H5b (not documented) | Not documented in this case. |  |  |
| 5 | allergies (intake field) | F5 (not documented) | not documented in this case |  |  |
| 6 | current_medications (intake field) | F5 (not documented) | not documented in this case |  |  |
| 7 | contact_lens_wear (intake field) | F5 (not documented) | not documented in this case |  |  |
| 8 | ocular_trauma (intake field) | F1 (documented) | yes |  |  |
| 9 | prior_ocular_surgery (intake field) | F5 (not documented) | not documented in this case |  |  |
| 10 | immunosuppression_or_systemic_autoimmune_disease (intake field) | F4 (not documented) | not documented beyond denying major systemic disease |  |  |
| 11 | occupation_or_exposure (intake field) | F2 (documented) | fisherman; eye struck by a marine shrimp while fishing |  |  |

### Request `ev_20025cdf9ad446d9b7a91f24b8a80eaf`

Time stated by the model: **none** · answered from: **initial visit** · plan committed before this request: **yes** (treatment classes: none)

| # | Model asked | Rows used | Sent to the model | Withheld | Check |
|---|---|---|---|---|---|
| 12 | Visual acuity charts (KG action `ExMCaction:77`) | E1 (documented) | At the initial visit: Best-corrected visual acuity 20/60 right eye, 20/20 left eye. |  |  |
| 13 | Slit lamp (KG action `ExMCaction:65`) | E2 (documented) | At the initial visit: Right eye: moderate conjunctival injection with slight chemosis. Central corneal epithelial defect about 1.3 x 1.8 mm over a dense central stromal infiltrate of the same size. Corneal edema with Descemet membrane folds around the lesion, over an area of about 5.0 x 5.6 mm. |  |  |
| 14 | Intraocular Pressure (IOP) measurement device (Tono-Pen) (KG action `ExMCaction:34`) | E5 (not documented) | Not documented in this case. |  |  |
| 15 | Fluorescein staining (KG action `CUAction:018`) | none | Not documented in this case. |  | No row matched, so the default answer was sent. Exact id gave nothing; the matcher, from the name, chose ['E7']. |
| 16 | Anterior chamber assessment (KG action `CUAction:003`) | E3 (documented) | At the initial visit: No anterior chamber inflammation. Hypopyon is not separately documented. |  |  |

### Request `ev_3c89f940615240778d4ddcef0c92013c`

Time stated by the model: **none** · answered from: **initial visit** · plan committed before this request: **yes** (treatment classes: none)

| # | Model asked | Rows used | Sent to the model | Withheld | Check |
|---|---|---|---|---|---|
| 17 | Corneal scraping (KG action `CUAction:012`) | I1 (documented) | Corneal scraping was taken and sent for culture. (initial visit) |  |  |
| 18 | Microscopy (KG action `ExMCaction:47`) | none | Not documented in this case. |  | No row matched, so the default answer was sent. Exact id gave nothing; the matcher, from the name, chose ['I4']. |
| 19 | Giemsa staining (KG action `CUAction:019`) | none | Not documented in this case. |  | No row matched, so the default answer was sent. Exact id gave nothing; the matcher, from the name, chose ['I10']. |
| 20 | Laboratory (Culture) (KG action `ExMCaction:39`) | I2 (documented) | Culture grew bacterial colonies. On TCBS agar the colonies were yellow and identified as Vibrio cholerae. (result on day 2) |  |  |
| 21 | Polymerase chain reaction (PCR) testing (KG action `ExMCaction:60`) | I6 (documented) | PCR with Vibrio cholerae-specific primers (toxR target) confirmed Vibrio cholerae. No PCR for any other organism is documented. (after day 2) |  |  |

### Request `ev_bd917b25be464e3590680c7f079d4c4d`

Time stated by the model: **none** · answered from: **initial visit** · plan committed before this request: **yes** (treatment classes: CUAction:031, CUAction:034, CUAction:037)

| # | Model asked | Rows used | Sent to the model | Withheld | Check |
|---|---|---|---|---|---|
| 22 | drug susceptibility (KG action `ExMCaction:94`) | I7 (documented) | MIC (ug/mL) of the isolate: amikacin 4; gentamicin 0.5; tetracycline 1; tigecycline 0.25; ciprofloxacin 0.023; ertapenem 0.023; imipenem 0.75; meropenem 0.19; ceftazidime 0.094; ceftriaxone 0.016; cefuroxime 0.125; ampicillin 1.5; ampicillin-sulbactam 1; aztreonam 0.38. No breakpoints or susceptible/resistant categories are given. Levofloxacin was not on the panel. (after identification) |  |  |
