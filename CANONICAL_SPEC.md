# CANONICAL SPEC — TenderTrace Data & Indicator Layer
**Version 1.2 · 2026-07-25 · Authority: supersedes all five vision documents on data, formulas, schema, and sequencing.**

Governing chain: `DATABASE_AUDIT.md` (empirical ground truth) → `DATA_READINESS_CHARTER.md` (feasibility & gates) → **this spec** (binding decisions & parameters). The vision docs (feasibility study, blueprint, dashboard architecture ×2, fraud-detection architecture) remain advisory for UX, design tokens, and legal framing only. Where any document contradicts this spec, this spec wins.

Completes: **T0.2** (canonical spec) · **T2.4** (PIO dataset strategy, §8) · **T4.4** (calibration methodology, §7) · **T5.5** (future-data roadmap, §9).

---

## 1. Locked human decisions (2026-07-16, Suryanshu)

| # | Decision | Ruling |
|---|---|---|
| 1 | Dashboard during rebuild | **Banner it.** Site stays live; all computed-metric surfaces (IRI, HHI, delays, windows, vendor/org scorecards) carry a persistent "Metrics under re-validation — figures may change" banner. Raw search/browse needs no banner. Unblocks **T0.1**. |
| 2 | Multi-winner value attribution | **Unsplittable flag.** Full value lives at award level only. `award_winners.value_attributed = NULL`, `attribution = 'unattributable'` when >1 winner. Vendor-level value metrics exclude these rows and report exclusion share. No invented splits. Governs **T1.4**. |
| 3 | >₹1,000cr outlier review | **Agent-drafted, human sign-off.** Agents verify each of the 503 rows against source URL, draft `verified / corrected / excluded` verdicts + evidence into a review sheet; Suryanshu approves the batch. Verdicts persist in `value_review(internal_id, verdict, original, corrected, evidence_url, reviewed_by, approved_at)`. Governs **T1.2**. |
| 4 | First release scope | **Narrow & bulletproof.** v1 = central portal + up to 3 states chosen at Phase 4 by best detail-coverage and gate pass-rate (candidates by volume: West Bengal, Maharashtra, Kerala). All gates enforced; no badge-only slices in v1. Expansion is state-by-state as gates pass. |
| 5 | Bid-opening scraper timing | **Scope now, commission after Phase 2 exit gate** (recommended by architect, overridable). Rationale in §9. |

---

## 2. Architecture rulings (contradictions resolved)

1. **Storage target: PostgreSQL 15 + TimescaleDB** per `migrations/001–004`. The blueprint's "SQLite-forever + FTS5 + mmap" plan is dead for serving. SQLite files (`aoc_tenders.db`, `tenders_vps.db`) are **immutable raw archives** — never written again (T0.3 hashes are the seal).
2. **Search: Postgres-native** (`pg_trgm` + `tsvector`), not SQLite FTS5. The two FTS5 schemas in the vision docs are void.
3. **`dashboard.db` is non-authoritative.** No new code reads it. It is retired at Phase 4 cutover.
4. **ETL is deterministic and versioned.** Every derived table carries `pipeline_version`; raw → serving is reproducible from archives alone. Quarantine, never silently drop or coerce.
5. **All timestamps ISO-8601 UTC** in serving layer. Portal-displayed dates parse as **Asia/Kolkata**; scraper timestamps carry their own offset (+02) and convert. Display layer renders IST.
6. **Metrics live in materialized views with gates as WHERE clauses** (T4.1). An ungated number must be unrepresentable, not merely discouraged.

---

## 3. Serving schema (binding for T4.1; Phase 1 outputs must land compatibly)

- `awards_fact(award_id PK, internal_id_raw, tender_ref_canonical, org_id FK, portal_type, title, contract_value NUMERIC, value_status ENUM(clean,corrected,excluded,missing), bids_received INT NULL, award_class ENUM(competitive,single_bid,zero_bid,unknown), published_ts, closing_ts, contract_ts, award_delay_days NUMERIC NULL, notice_id FK NULL, link_confidence NUMERIC NULL, dedup_group_id, pipeline_version)`
- `notices_fact(notice_id PK, internal_id_raw, tender_ref_canonical, org_id FK, portal_type, status, e_published_ts, submission_start_ts, submission_end_ts, opening_ts, bid_window_days NUMERIC NULL, has_corrigendum BOOL, emd NUMERIC NULL, category, location, pipeline_version)`
- `award_winners(award_id FK, vendor_id FK, vendor_raw TEXT, winner_ordinal, value_attributed NUMERIC NULL, attribution ENUM(sole,unattributable))`
- `vendor_dim(vendor_id PK, canonical_name, resolution_method, confidence, manually_verified BOOL)` + `vendor_alias(vendor_raw, vendor_id, method, confidence)`
- `org_dim(org_id PK, canonical_name, org_type ENUM per migration 001, region, parent_org_id NULL, pio_id NULL)`
- `coverage(org_id, year, listings_n, details_n, coverage_pct, value_coverage_pct)`
- `quarantine(source_db, source_table, source_pk, field, raw_value, reason_code, pipeline_version, quarantined_at)`

**Quarantine reason codes (closed set, extend by spec amendment):** `DATE_UNPARSEABLE, DATE_IMPOSSIBLE_YEAR, DATE_NEGATIVE_DURATION, VALUE_UNPARSEABLE, VALUE_EXCLUDED_REVIEW, ID_GARBAGE (tender_id ∈ {'1','2000','NULL',''} etc.), ORG_PLACEHOLDER ('zz'), WINNER_UNPARSEABLE, JSON_KEY_MISSING, DUPLICATE_CONTENT`.

**Parsing constants (T1.1):** accepted date shape `DD-MMM-YYYY[ hh:mm AM/PM]`; plausible range 2005-01-01 … 2027-12-31; outside → `DATE_IMPOSSIBLE_YEAR`. `bids_received = 0` → `award_class = 'zero_bid'` (direct/nomination pattern; excluded from IRI, reported as its own metric). HTML-entity decode: iterate until fixpoint, max 5 passes (T1.3). Winner split delimiters (T1.4): `,` `;` ` and ` ` & ` — after entity decode, with corporate-suffix guard list ("PVT, LTD" etc. never split).

---

## 4. Indicator formulas (binding; constants provisional until T4.4 calibration)

All component scores ∈ [0,1]. Display scale 0–100.

- **r_single** = 1 if `award_class = 'single_bid'` else 0. (`zero_bid`/`unknown` excluded from IRI universe.)
- **r_window** = **1 − exp(−c₁·(τ − w))** if w < τ else 0 · **c₁ = 0.5 provisional** · τ = category-specific threshold, **provisional 21 days**, replaced by per-category empirical percentile at T4.4. Window from `notices_fact` directly, or via linkage with `link_confidence ≥ 0.85` (inclusive) for award-side use.
  - *Amended v1.1 — see changelog.* The v1.0 text read `exp(−c₁·(w − τ)) for w < τ`, which is unbounded above (w=0 → 36,315) and violates this section's own "component scores ∈ [0,1]". The inverse reading `exp(−c₁·(τ − w))` is bounded but directionally wrong: it scores a 0-day window at 0.000028, i.e. treats the strongest rigging signal as clean. The adopted form is bounded [0,1), continuous at τ, and monotone decreasing in w: w=0 → 0.99997, w=14 → 0.9698, w=20 → 0.3935, w≥τ → 0.
- **r_delay** = tanh(c₂ · max((d − median_d)/median_d, 0)) · median over org's `org_type` peer group · **c₂ = 0.1905 provisional** (fraud-doc constant, adopted as convention, not "optimal", pending T4.4). Negative d is impossible by gate (quarantined upstream).
- **r_hhi** = min(HHI₁₂ₘ / 5000, 1.0), HHI on 12-month rolling award value within `org_id` market, computed via Timescale continuous aggregate (migration 002 pattern). 2500 (US-DOJ "highly concentrated") maps to 0.5.
- **IRI_contract = 0.40·r_single + 0.25·r_window + 0.20·r_hhi + 0.15·r_delay.** The 4-vector fraud-doc weighting is adopted; the three-vector 0.4/0.4/0.2 variant in older docs is void.
- **IRI_entity** (vendor/org): exponential time-decay weighted mean of contract IRIs, **half-life 365 days**.
- Missing component (e.g., no linked notice → no r_window): IRI computed on remaining weights **re-normalized**, with `components_present` bitmap stored; UI must disclose. **Bit order (fixed v1.1):** single=1, window=2, hhi=4, delay=8; all four present = 15. Empty bitmap (0) ⇒ no IRI, suppress rather than publish.

**Publication gates** (from charter §3, binding): slice publishes only if coverage ≥ 90%, n ≥ 50 (single-bid) / n ≥ 30 & ≥5 vendors (HHI) / n ≥ 10 (vendor profiles); HHI ships with sensitivity band (conservative vs aggressive vendor merge, T2.3) — band crossing a risk tier ⇒ report band not point. Zero-bid and unattributable-value exclusion shares always disclosed.

**HHI sensitivity band — discriminator fixed (v1.2).** The band is computed by thresholding `vendor_alias.confidence` on a single clustering run: **conservative = merge only where confidence ≥ 0.95; aggressive = merge where confidence ≥ 0.80.** No separate merge-policy column is required, and none may be invented. Raw-vs-canonical (no merging vs full merging) may be reported as an outer sanity bound but is NOT the gate input — it is too wide to discriminate and would force "band not point" on essentially every slice. Confidence scale for `vendor_alias.confidence`: exact 1.0 · normalized 0.95 · block-cluster 0.80–0.95 · fuzzy-cluster 0.50–0.80. A slice whose conservative and aggressive HHI fall in different risk tiers publishes the band, never a point.

**Signal tiers:** Tier 1 "Notable pattern" (one gated signal) · Tier 2 "Multiple corroborating patterns" (≥3 independent gated signals) · Tier 3 "Refer for inquiry" (Tier 2 + human editorial review; only tier that unlocks RTI generator). The fraud doc's "High-Confidence Corruption Signal" and the word "cartel" are **banned from UI copy**; rotation analytics ship as "co-winner rotation patterns."

---

## 5. What is out of scope until new data exists (binding)

95%-rule GMM, co-*bidding* networks, reservation-price analytics: **not buildable** from current data (no participant lists, no bid amounts, no estimates). No code, schema stubs, or UI affordances for them before the §9 acquisition lands. Feasible-now substitutes: co-winner rotation network + rotation Gini, per charter §3.6.

---

## 6. Phase-1 start authorization

With decisions #1–#4 locked and this spec published, **Cline is unblocked for T0.1 (banner path) and Phase 1 (T1.1–T1.5)** under §3 constants. Phase exit gates per charter §5 stand: ≥99% parsed-or-quarantined per field, zero silent coercion, reason-coded quarantine, parse-rate report artifact required at exit.

---

## 7. T4.4 — Weight & threshold calibration methodology (executed at Phase 4)

1. **Outcome proxy** (Fazekas–Tóth convention): `single_bid` as dependent variable; logistic regression of `r_window`, `r_delay`, `r_hhi` (+ controls: log value, org_type, category, year) on it, on the **gated, deduped** corpus only — never on raw.
2. **Weight derivation:** normalize standardized coefficients of the three non-single-bid vectors to 0.60 mass (r_single keeps 0.40 by convention as the anchor outcome). If any coefficient is non-significant (p ≥ 0.01) or sign-inverted, keep its provisional weight and log the finding — do not fabricate empirical authority.
3. **Thresholds:** τ per category = 10th percentile of that category's observed window distribution (floor 3 days, cap 21); delay alarm = 90th percentile per org_type. Recompute annually; version thresholds.
4. **Validation:** temporal holdout (train ≤2023, test 2024–2026), AUC reported on methodology page; sensitivity of entity rankings to ±25% weight perturbation published — if top-20 risk rankings are unstable under perturbation, rankings ship as bands.
5. **Honesty clause:** until this executes, every IRI surface carries "weights: documented convention (v1.0), calibration pending."

## 8. T2.4 — PIO / Public-authority dataset strategy (executes after T2.1 org master)

1. **Spine:** `org_dim` from T2.1. Target: PIO name/designation, postal address, email, First Appellate Authority, fee-payment mode, per org.
2. **Sources in priority order:** (a) RTI Online directory of Public Authorities (rtionline.gov.in) for ~2,400 central authorities — scrape/export; (b) each org's website "RTI" page (statutory 4(1)(b) disclosure) — agent-assisted extraction with human spot-check; (c) state RTI portals for the v1 states only (per decision #4, we need 3 states, not 28).
3. **Matching:** authority-name ↔ org_dim via the same resolution pipeline as vendors (T2.2 machinery reused), manual verification mandatory for every org that can trigger a dossier — a misaddressed RTI is a failed feature.
4. **Staleness policy:** PIO records expire after 12 months; dossier generation blocked on expired records ("verify address" prompt instead).
5. **Scope for v1:** central + 3 release states only. Est. ≤600 authorities to verify manually.

## 9. T5.5 — Future-data roadmap: bid-opening records

**Why:** participant lists + bid amounts are the single acquisition that converts the fraud-doc's strongest methods (co-bidding graphs, 95%-rule GMM, cover-bid detection) from impossible to legitimate.
**What exists:** CPPP/state eProcure portals publish *bid-opening summaries* (technical/financial opening lists naming participating bidders, sometimes quoted amounts) and *financial evaluation* documents per tender. Coverage varies by portal and year; amounts are least consistently public.
**Plan:** (1) Feasibility probe — sample 200 tenders across central + v1 states, measure what fraction expose participant names / amounts; (2) if participant-name coverage >50%, commission scraper keyed on `tender_ref_canonical` (repaired in T1.5 — this dependency is why the scraper waits for Phase 2 exit, per decision #5); (3) new `bids_fact(notice_id, bidder_vendor_id, bid_amount NULL, stage, outcome)`; (4) unlocks, in order: true co-bidding network → participation-adjusted single-bid analysis → bid-ratio distribution tests where amounts exist.
**Explicitly not promised:** reservation prices (rarely published); if absent, 95%-rule analytics remain out of scope — the roadmap does not resurrect them by assumption.

---

*Amendments to this spec require: evidence (audit-grade), a version bump, and a changelog entry. Agents building against any other document are building against the wrong document.*

---

## Changelog

### v1.2 — 2026-07-25 (claude-code, Tyrant+Architect)

1. **§4 HHI sensitivity band given a discriminator.** Evidence: drafting the T4.1 serving schema against v1.1 showed the band is *unbuildable* as specified — §3 `vendor_alias` carries no conservative/aggressive merge-policy column, so the gated HHI view could only hard-code `PENDING` and would publish **zero rows**. Rather than add a column, the band is now defined by thresholding the `confidence` value §3 already mandates: conservative ≥ 0.95, aggressive ≥ 0.80. This makes the band computable from one clustering run and keeps `vendor_alias` unchanged. Binding on T2.3 and T4.1.

### v1.1 — 2026-07-25 (claude-code, Tyrant+Architect)

1. **§4 `r_window` corrected — BLOCKING DEFECT in v1.0.** Evidence: the v1.0 form `exp(−c₁·(w − τ)) for w < τ` evaluates to 36,315.50 at w=0, 1,096.63 at w=7, 33.12 at w=14 and 1.65 at w=20 — every sub-threshold window exceeded the [0,1] bound the same section mandates, and would have dominated `IRI_contract` without limit. Found by golden-fixture authoring (T4.2, `scripts/etl/test_golden_indicators.py`), independently reached by advisory review. Adopted: `1 − exp(−c₁·(τ − w))`. Rejected: `exp(−c₁·(τ − w))` (bounded but inverted — scores a 0-day window 0.000028, treating the strongest rigging signal as clean); rejected: `1 if w ≤ τ else exp(−c₁·(w−τ))` (discards the "else 0" branch and flattens all sub-threshold windows to max risk). Both rejected variants are pinned by regression tests so neither can be reintroduced silently. **T4.4 note:** with c₁=0.5 the adopted curve saturates fast (w≤14 all ≥0.97); calibration should revisit c₁ — evaluate ~0.1–0.15 — so the sub-threshold range retains gradient.
2. **§4 `components_present` bit order fixed:** single=1, window=2, hhi=4, delay=8, full=15, empty ⇒ suppress. v1.0 mandated the bitmap without defining positions.
3. **§4 `link_confidence ≥ 0.85` declared inclusive.**
4. **Pending, not yet adopted:** §3's closed quarantine set has no code for a bid window derived from an award-publication timestamp, nor for a degenerate 0-day window, nor for `VENDOR_UNRESOLVABLE`. These are currently gate-failure labels only. Promoting them to §3 codes requires its own amendment.
