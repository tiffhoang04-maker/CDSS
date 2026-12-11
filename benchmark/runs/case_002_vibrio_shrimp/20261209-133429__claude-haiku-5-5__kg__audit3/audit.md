# Audit sheet

case_002_vibrio_shrimp · kg arm · claude-haiku-5-5 · ended: completed (case_finalized)

22 items were asked across 4 requests; 2 have a note in the Check column.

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
### Request `ev_2a566b8cd66941a5917cd1ea068a85f2`

Time stated by the model: **none** · answered from: **initial visit** · plan committed before this request: **no**

| # | Model asked | Rows used | Sent to the model | Withheld | Check |
|---|---|---|---|---|---|
| 1 | Any change in vision in the right eye, and if so how much? | H3b (not documented) | A subjective change in vision is not documented in this case. Measured visual acuity is available if you request it. |  |  |
| 2 | Any discharge from the right eye (watery, purulent, or mucoid)? | H3a (not documented), H3d (documented) | Tearing is present. Anything else asked in this item is not documented in this case. |  |  |
| 3 | Any light sensitivity, headache, nausea, or halos around lights? | H3e (documented) | Photophobia is present. Anything else asked in this item is not documented in this case. |  | Keywords also pointed to documented row(s) ['I7'] that the matcher did not choose. |
| 4 | Any recent eye injury, foreign body, or exposure to chemicals or vegetable matter? | H1 (documented), H2b (not documented) | His right eye was struck by a marine shrimp while he was fishing. Anything else asked in this item is not documented in this case. |  |  |
| 5 | Any contact lens wear? | H6 (not documented) | Not documented in this case. |  |  |
| 6 | allergies (intake field) | F5 (not documented) | not documented in this case |  |  |
| 7 | current_medications (intake field) | F5 (not documented) | not documented in this case |  |  |
| 8 | contact_lens_wear (intake field) | F5 (not documented) | not documented in this case |  |  |
| 9 | ocular_trauma (intake field) | F1 (documented) | yes |  |  |
| 10 | prior_ocular_surgery (intake field) | F5 (not documented) | not documented in this case |  |  |
| 11 | immunosuppression_or_systemic_autoimmune_disease (intake field) | F4 (documented) | the authors describe him as having normal immunity; no immunosuppression or autoimmune disease is documented |  |  |
| 12 | occupation_or_exposure (intake field) | F2 (documented) | fisherman; eye struck by a marine shrimp while fishing |  |  |

### Request `ev_af6c7519541d48629ee7707f6f3c9781`

Time stated by the model: **day 0** · answered from: **initial visit** · plan committed before this request: **yes** (treatment classes: none)

| # | Model asked | Rows used | Sent to the model | Withheld | Check |
|---|---|---|---|---|---|
| 13 | Visual acuity charts (KG action `ExMCaction:77`) | E1 (documented) | At the initial visit: Best-corrected visual acuity 20/60 right eye, 20/20 left eye. |  |  |
| 14 | Slit lamp (KG action `ExMCaction:65`) | E2 (documented) | At the initial visit: Right eye: moderate conjunctival injection with slight chemosis. Central corneal epithelial defect about 1.3 x 1.8 mm over a dense central stromal infiltrate of the same size. Corneal edema with Descemet membrane folds around the lesion, over an area of about 5.0 x 5.6 mm. |  |  |
| 15 | Intraocular Pressure (IOP) measurement device (Tono-Pen) (KG action `ExMCaction:34`) | E5 (not documented) | Not documented in this case. |  |  |

### Request `ev_c23c32d741804ccaba5b97c7a9d5f215`

Time stated by the model: **day 0** · answered from: **initial visit** · plan committed before this request: **yes** (treatment classes: CUAction:034, CUAction:037)

| # | Model asked | Rows used | Sent to the model | Withheld | Check |
|---|---|---|---|---|---|
| 16 | Corneal scraping (KG action `CUAction:012`) | I1 (documented) | Corneal scraping was taken and sent for culture. (initial visit) |  |  |
| 17 | gram stains (KG action `ExMCaction:98`) | I4 (documented) | Gram stain was performed on the culture and showed Vibrio species. A direct Gram smear of the corneal scraping is not documented. (day 2) |  |  |
| 18 | Laboratory (Culture) (KG action `ExMCaction:39`) | I2 (documented) | Culture grew bacterial colonies. On TCBS agar the colonies were yellow and identified as Vibrio cholerae. (result on day 2) |  |  |
| 19 | Polymerase chain reaction (PCR) testing (KG action `ExMCaction:60`) | I6 (documented) | PCR with Vibrio cholerae-specific primers (toxR target) confirmed Vibrio cholerae. The same gel included a lane with Vibrio vulnificus-specific primers; its result is not stated in the text. (after day 2) |  |  |
| 20 | Potassium hydroxide (KOH) wet-mount microscopy (KG action `CUAction:022`) | I8 (not documented) | Not documented in this case. |  |  |

### Request `ev_c6e004a695764d21b74d6f05ca7c4417`

Time stated by the model: **day 2** · answered from: **follow-up** · plan committed before this request: **yes** (treatment classes: CUAction:031, CUAction:034, CUAction:037)

| # | Model asked | Rows used | Sent to the model | Withheld | Check |
|---|---|---|---|---|---|
| 21 | Anterior chamber assessment (KG action `CUAction:003`) | none | Not documented in this case. |  | No row matched, so the default answer was sent. Exact id gave nothing; the matcher, from the name, chose ['M4']. |
| 22 | drug susceptibility (KG action `ExMCaction:94`) | I7 (documented) | MIC (ug/mL) of the isolate: amikacin 4; gentamicin 0.5; tetracycline 1; tigecycline 0.25; ciprofloxacin 0.023; ertapenem 0.023; imipenem 0.75; meropenem 0.19; ceftazidime 0.094; ceftriaxone 0.016; cefuroxime 0.125; ampicillin 1.5; ampicillin-sulbactam 1; aztreonam 0.38. No breakpoints or susceptible/resistant categories are given. Levofloxacin was not on the panel. (after identification) |  |  |
