# Sign-off request: outlier value verdicts (Decision #3)

**File to approve:** `scratch/value_review_v2_signoff.csv` — 191 rows, sorted by value descending.
**Not in this batch:** 312 rows still marked `excluded`. Deliberately deferred, see below.

## What you are approving

191 of the 503 awards over ₹1,000 Cr, each with evidence you can re-check yourself:

| Rule | Rows | What it means |
|---|---|---|
| `R2_verified_title` | 53 | The tender's own text states the amount and it matches the recorded value. |
| `R5_verified_keyword` | 134 | Mega-infrastructure or finance tender, value under ₹1 lakh Cr — plausible, not source-confirmed. Weakest tier. |
| `R7_verified_portal_g1` | 2 | Live portal lookup confirms the value exactly (BHEL, ₹13,200 Cr and ₹10,136 Cr). |
| `R8_corrected_portal_g1` | 2 | Live portal shows a smaller true value; the archive number has a second 6-digit number concatenated onto it. Corrected value is in the sheet. |

Evidence per row: `evidence_archive_ref` points into the sealed raw archive (database + T0.3 SHA-256 + `internal_id`), so any row can be traced to immutable source. Portal-checked rows cite the live lookup.

**One check worth your own eyes:** filter where `emd` is non-empty. Those rows have an earnest-money deposit that looks small against the contract value. They passed on keyword plausibility, not on evidence.

## Why 312 rows are held back

They are marked `excluded` because no corroboration exists in the archives — not because they are proven wrong. An independent portal spot-check found roughly **22% of sampled excluded rows actually had valid portal values**, which extrapolates to ~65 real awards currently being discarded. Approving those exclusions now would bake in that error.

They stay flagged `VALUE_EXCLUDED_REVIEW` and out of every published figure until the portal recheck resolves them. That recheck is blocked on a scale decision (see the rescrape item on the tracker).

## What approval does

Sets `approved_at` on these 191 rows. Their values become usable in the Phase 4 serving layer. Nothing else changes; the excluded cohort stays excluded and disclosed.

**How to approve:** reply with approval, or add your name and a date to the `approved_at` column and save. Reject any individual row by changing its `verdict` — that is a normal outcome, not a failure.
