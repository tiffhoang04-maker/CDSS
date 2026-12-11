# Audit sheet

case_002_vibrio_shrimp · llm_only arm · claude-haiku-5-5 · ended: completed (final_turn)

20 items were asked across 3 requests; 12 have a note in the Check column.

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
| 1 | Has vision in the right eye changed, and are there halos around lights, blurred vision, or a headache? | H3b (not documented) | A subjective change in vision is not documented in this case. Measured visual acuity is available if you request it. |  |  |
| 2 | Any nausea or vomiting, contact lens use, eye trauma, or recent eye surgery or eye drops? | H5b (not documented), H6 (not documented), H1 (documented), H7 (not documented), H9 (not documented) | His right eye was struck by a marine shrimp while he was fishing. Not documented in this case. The paper does not mention any medication before this presentation. Anything else asked in this item is not documented in this case. |  |  |
| 3 | Any discharge, itching, photophobia, or systemic symptoms such as joint pain, rash, or recent infection? | H3a (not documented), H3e (documented), H5b (not documented) | Photophobia is present. Anything else asked in this item is not documented in this case. |  |  |
| 4 | Any past history of eye inflammation, glaucoma, or systemic conditions such as inflammatory bowel disease, ankylosing spondylitis, or diabetes? | H7 (not documented), H5 (documented) | He is otherwise healthy and denies major systemic disease, including diabetes, hypertension and liver cirrhosis. Anything else asked in this item is not documented in this case. |  |  |
| 5 | Visual acuity in each eye, and pupil size and reactivity in the right eye. | E1 (documented), E8 (not documented) | Best-corrected visual acuity 20/60 right eye, 20/20 left eye. Anything else asked in this item is not documented in this case. |  |  |
| 6 | Slit-lamp examination of the right eye: corneal clarity and staining, anterior chamber cells and flare, conjunctival injection pattern, and the appearance of the iris. | E2 (documented), E3 (documented), E8 (not documented) | Right eye: moderate conjunctival injection with slight chemosis. Central corneal epithelial defect about 1.3 x 1.8 mm over a dense central stromal infiltrate of the same size. Corneal edema with Descemet membrane folds around the lesion, over an area of about 5.0 x 5.6 mm. No anterior chamber inflammation. Hypopyon is not separately documented. Anything else asked in this item is not documented in this case. |  |  |
| 7 | Intraocular pressure in both eyes by Goldmann applanation tonometry or equivalent. | E5 (not documented) | Not documented in this case. |  |  |

### Request `request-2`

Time stated by the model: **day 1** · answered from: **follow-up** · plan committed before this request: **yes** (treatment classes: CUAction:015, CUAction:034, CUAction:035, CUAction:037)

| # | Model asked | Rows used | Sent to the model | Withheld | Check |
|---|---|---|---|---|---|
| 8 | Visual acuity in the right eye at day 1, and whether it has changed from 20/60 at presentation. | none | Not documented in this case. | M3: asked about "day 1"; this row is for "about one week" | Something was withheld. |
| 9 | Slit-lamp examination of the right eye at day 1: size and depth of the corneal infiltrate and epithelial defect, whether the ulcer margins are enlarging, any descemetocele or perforation, and the presence or absence of hypopyon. | none | Not documented in this case. | M4a: asked about "day 1"; this row is for "about one week"; M4c: asked about "day 1"; this row is for "about one week"; M5: asked about "day 1"; this row is for "through about two weeks" | Something was withheld. |
| 10 | Anterior chamber cells and flare in the right eye at day 1. | none | Not documented in this case. | M4: asked about "day 1"; this row is for "about one week" | Something was withheld. |
| 11 | Intraocular pressure in both eyes at day 1. | none | Not documented in this case. | M4: asked about "day 1"; this row is for "about one week" | Something was withheld. |
| 12 | Corneal scraping results at day 1: Gram stain, bacterial culture, fungal smear and culture, and Acanthamoeba testing. | I1 (documented), I4 (documented), I2 (documented), I8 (not documented), I10 (not documented) | Corneal scraping was taken and sent for culture. (initial visit) Culture grew bacterial colonies. On TCBS agar the colonies were yellow and identified as Vibrio cholerae. (result on day 2) Gram stain was performed on the culture and showed Vibrio species. A direct Gram smear of the corneal scraping is not documented. (day 2) Anything else asked in this item is not documented in this case. |  |  |
| 13 | Any fever, chills, skin lesions, lymphadenopathy, or pain out of proportion to the eye findings at day 1. | none | Not documented in this case. | M1: asked about "day 1"; this row is for "day 2" | Keywords also pointed to documented row(s) ['M4a'] that the matcher did not choose. Something was withheld. |
| 14 | Pain score and photophobia at day 1, and whether the patient has been able to use the drops as prescribed. | H3c (not documented), H3e (documented) | Photophobia is present. The severity and character of the pain are not documented in this case. Anything else asked in this item is not documented in this case. | M1: asked about "day 1"; this row is for "day 2" | Something was withheld. |

### Request `request-3`

Time stated by the model: **day 3** · answered from: **follow-up** · plan committed before this request: **yes** (treatment classes: CUAction:015, CUAction:031, CUAction:034, CUAction:035, CUAction:037)

| # | Model asked | Rows used | Sent to the model | Withheld | Check |
|---|---|---|---|---|---|
| 15 | Visual acuity in the right eye at day 3, compared with 20/60 at presentation. | none | Not documented in this case. | M3: asked about "day 3"; this row is for "about one week" | Something was withheld. |
| 16 | Slit-lamp examination of the right eye at day 3: infiltrate size and depth, epithelial defect, ulcer margins, any descemetocele or perforation, and presence or absence of hypopyon. | none | Not documented in this case. | M4a: asked about "day 3"; this row is for "about one week"; M4c: asked about "day 3"; this row is for "about one week"; M5: asked about "day 3"; this row is for "through about two weeks" | Something was withheld. |
| 17 | Anterior chamber cells and flare in the right eye at day 3. | none | Not documented in this case. | M4: asked about "day 3"; this row is for "about one week" | Something was withheld. |
| 18 | Intraocular pressure in both eyes at day 3. | none | Not documented in this case. | M4: asked about "day 3"; this row is for "about one week" | Something was withheld. |
| 19 | Any fever, skin lesions, gastrointestinal symptoms or lymphadenopathy at day 3. | none | Not documented in this case. | M1: asked about "day 3"; this row is for "day 2"; M5: asked about "day 3"; this row is for "through about two weeks" | Keywords also pointed to documented row(s) ['M4a'] that the matcher did not choose. Something was withheld. |
| 20 | Pain score, photophobia, and adherence to the hourly topical regimen at day 3. | H3c (not documented), H3e (documented) | Photophobia is present. The severity and character of the pain are not documented in this case. Anything else asked in this item is not documented in this case. | M1: asked about "day 3"; this row is for "day 2" | Something was withheld. |
