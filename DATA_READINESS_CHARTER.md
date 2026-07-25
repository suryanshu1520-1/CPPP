# DATA READINESS CHARTER — TenderTrace
### The task set before any rebuild: whats, hows, whys

**Date:** 2026-07-16 · **Basis:** DATABASE_AUDIT.md (full-scan audit of both raw DBs) + review of all five vision documents (feasibility study, watchdog blueprint, dashboard architecture ×2 identical copies, fraud-detection architecture) + a fresh forensic spot-check of `dashboard.db`'s derived columns against raw JSON.

**Reframing of the brief:** *Before touching the product, decide what this tool can honestly tell the public, prove that each promised indicator is computable from the data we actually have, and sequence the data work so that no metric ships before its evidence base is sound.* Everything below serves that.

---

## 1. Verdict on the current build (why a data reset is justified)

The suspicion that the initial build rests on half-baked analysis is **confirmed empirically**, not just architecturally. Spot-checking `dashboard.db.aoc_clean` against the raw JSON:

| Evidence | What it means |
|---|---|
| `published_date == closing_date` on award rows (e.g., both `2026-01-20 18:55:00`), giving `bid_window_days = 0.0` | The ETL used the **award-publication timestamp** for both fields. The bid window — the second-largest weight in every IRI formula in every vision doc — is computed from the wrong dates and is **structurally zero/garbage**. |
| Row with publish 2018-03-22, closing 2018-04-16, contract date **2014-11-30** — yet `award_delay_days = 59.4` (positive) | Award delay doesn't reflect its own inputs. A true delay here would be ≈ −1,233 days. The formula or its date sources are wrong. |
| Delay values `51.2118055555…`, `60.2118055555…`, `59.3993055555…` share the identical fractional tail | A constant time-offset artifact is baked into every delay value. |
| Vendor `ASIAN ELECTRICAL &ampampamp ENGINEERING WORKS` | Triple-encoded HTML entities survived "cleaning" — vendor identity is polluted at the string level. |
| Vendor `TARUN GHOSH,ANANYA ENTERPRISE` as one string | Multi-winner awards are stored as a single fused vendor — every market-share metric miscounts. |
| `org_summary` has 1,793 orgs; the raw data has 10,437 distinct org_name values | The aggregation layer was built on a different (partial or collapsed) universe than the raw data. |
| `monthly_summary` has 224 rows keyed on `year_month` | Built from the broken dates above. |

**Consequence:** every IRI score, scatterplot quadrant, delay metric, and vendor profile the current dashboard serves is unreliable. `dashboard.db` must be demoted from "operational truth" to "disposable artifact." The raw DBs (audited, healthy at storage level) are the only legitimate source.

---

## 2. The capability boundary: what this data can and cannot say

This is the single most important correction to the vision documents. The dataset is **winners-only award metadata plus notice metadata**. It contains:

- ✅ who won, at what stated value, under which org, with how many bids received
- ✅ notice-side dates (publish, submission start/end, opening) — in VPS details JSON
- ✅ award-side dates (contract date, award publication) — in AOC
- ❌ **no losing bidders** (no participant lists)
- ❌ **no bid amounts** (not even the winner's vs. estimate)
- ❌ **no reservation price / departmental estimate**
- ❌ **no vendor identity numbers** (no GSTIN/PAN/CIN — names only)
- ❌ **no org hierarchy** (no ministry→department→division mapping)

### What this kills or transforms in the fraud-detection architecture

| Promised capability (fraud doc) | Data required | Status |
|---|---|---|
| **95% Rule / GMM bimodality** on bid ratios | All bids per tender + reservation price | **Infeasible.** Neither exists in the data. Cannot be approximated. |
| **Bipartite co-bidding network → Louvain cartel detection** | Participant lists (who bid, not just who won) | **Infeasible as specified.** Only a *co-winning / bid-rotation* network is buildable — a related but weaker construct that detects rotation of *wins*, not coordinated *bidding*. Must be renamed and re-interpreted honestly. |
| **Dango Gini within detected cartel cliques** | Cliques from co-bidding graph | **Transformable:** Gini of award values among frequent co-winners within an org × period. Valid as a rotation-pattern screen, not proof of collusion. |
| **"High-Confidence Corruption Signal" gate** | Requires 95%-rule flag + Gini collapse simultaneously | **Logically unreachable** — its own preconditions depend on data we don't have. Under its own rules the engine can never legitimately emit this signal. The tiering must be redesigned around available evidence. |
| IRI (single-bid, window, delay, HHI) | Award + notice metadata | **Feasible after repair** (see §3), with honest framing. |
| Isolation Forest / March-rush time series | Normalized dates | Feasible after date repair. |
| Logistic-regression-derived weights | An outcome variable | Partially feasible using the Fazekas–Tóth convention (regress red flags on single-bidding as proxy outcome). The fraud doc's constants (c₂ = 0.1905, γ = 2.2, τ = 21) are presented as "mathematically optimal" but are unvalidated imports — they must be re-derived from *our* distributions or labeled as conventions. |

Also note: the five documents contradict each other (IRI weights 0.4/0.4/0.2 in three docs vs 0.4/0.25/0.2/0.15 in the fraud doc; different FTS schemas; SQLite-forever vs PostgreSQL/TimescaleDB). **A single canonical spec must supersede all five.**

### The honest product thesis

The tool cannot detect corruption. It can detect **competition-restriction patterns and procedural anomalies that warrant public inquiry**, with every number traceable to a government source row. That is still a powerful, defensible, and rare public utility — arguably more credible than one that overclaims. All public-facing language, and the RTI generator especially, must be built on this thesis. (This also aligns with the CCI jurisprudence the fraud doc cites: circumstantial *economic* evidence is presented to authorities — the tool equips the citizen to trigger the inquiry, it does not adjudicate.)

---

## 3. Indicator validity framework — "what makes sure the data is saying X"

For each indicator: what it claims, what must be true for the claim to hold, and the **gate** that must pass before it ships. An indicator that fails its gate for a given org/period is *suppressed for that slice*, not fudged.

### 3.1 Single-Bid Rate — *"competition was absent"*
- **Needs:** `Number of bids received` parsed as integer; denominator = awards with a known bid count.
- **Audit reality:** field exists and samples parse cleanly; `0` values occur (an award with zero bids is a semantic contradiction — likely nomination/direct award; must be its own category, not counted as "1" or dropped silently).
- **Validity threats:** state vs central portals may record bids differently; missing details (7.75% AOC) may be non-random.
- **Gate:** bid count present & >0 on ≥90% of the slice's awards; n ≥ 50 awards; portal-type reported alongside. Zero-bid awards reported separately as "direct/nomination-pattern awards."

### 3.2 Bid Window — *"the ad period was compressed"*
- **Needs:** true tender publish date and submission deadline.
- **Audit reality:** available **only in VPS details JSON** (`ePublished Date`, `Bid Submission End Date`) — 3.18M records. AOC-side awards lack a publish date (the field is empty in details; the listing's `aoc_date` is award publication, which is what broke the current build).
- **Validity threats:** date format garbage (25 impossible-year rows, malformed strings); corrigenda extend deadlines (560k notices carry corrigendum URLs — the *original* deadline may not be the *effective* one).
- **Gate:** both dates parse to ISO; window ≥ 0 and ≤ 730 days; corrigendum-flagged notices marked "window may be understated/overstated." For award-side windows: only via notice↔award linkage above the linkage confidence threshold (§5, Phase 3).
- **Threshold honesty:** the "7-day rush" / "21-day statutory" constants differ by procurement category and state rules. Compute *empirical percentile* thresholds per category from our own distribution; cite statutory minima only where the applicable rule is verified.

### 3.3 Award Delay — *"evaluation stalled suspiciously"*
- **Needs:** submission closing date and contract date, same record.
- **Audit reality:** both exist in AOC (listing `closing_date` + JSON `Contract Date`) — computable **within AOC alone** after date normalization. Current build's version is broken (§1).
- **Gate:** delay ≥ 0 (negative → quarantine, it means date corruption, cf. the 2014-contract-on-2018-tender row); delay ≤ 1,500 days else review; benchmark = per-org-type median, as the fraud doc correctly proposes (its tanh normalization is a reasonable shape — the constant must be fit to our data).

### 3.4 HHI / Market Concentration — *"this department's market is captured"*
- **Needs:** (a) resolved vendor entities, (b) meaningful market definition, (c) clean values.
- **Audit reality — three blockers:**
  1. Vendor names are free text with HTML-entity pollution, comma-fused multi-winners, and inevitable spelling variants. **HHI is hypersensitive to entity resolution**: unmerged variants deflate it; generic strings ("authorized dealer") falsely merge firms and inflate it.
  2. `org_name` = *state name* for 59% of AOC rows — "West Bengal" (785k awards) is not a market. Real org is in JSON `Organisation Name`.
  3. Value garbage: a ₹170-lakh-crore row and 503 values >₹1,000 crore distort share-of-value calculations.
- **Gate:** publish HHI only for slices where (i) real org extracted, (ii) top-10 vendors of the slice pass entity-resolution review (automated confidence + manual verification of the biggest), (iii) values winsorized per the value policy, (iv) n ≥ 30 awards and ≥ 5 distinct vendors, (v) a **sensitivity band** is computed (HHI under aggressive vs conservative name-merging) — if the band crosses a risk-tier boundary, report the band, not a point.

### 3.5 Vendor Captivity / Single-Bid Specialist — *"this vendor lives off one department / off uncontested wins"*
- Same entity-resolution dependency as HHI. The "specialist" metric is only the **share of wins that were single-bid** (we can't see their losses). Gate: resolved vendor with ≥ 10 awards; phrase strictly as win-composition, never win-rate.

### 3.6 Co-Winner Rotation Network + Rotation Gini — *"wins rotate among a fixed clique"*
- The honest replacement for the co-bidding cartel graph. Nodes = resolved vendors; edge = both won in same org × window. Gini of award values within dense clusters.
- **Gate:** cluster stability across time-window perturbation; minimum cluster size 3; always labeled "rotation pattern," never "cartel" (a legal term of art requiring bid evidence).

### 3.7 Fiscal-Rush ("March Madness") Heatmap
- Feasible after date normalization. Gates: exclude partial years from annual comparisons (2026 is half-year; VPS pre-2012 coverage is thin — normalize per year's coverage); use award value with outlier policy applied.

### 3.8 Macro totals (the ₹340 lakh crore class of claims)
- Raw sum = ₹1,288 lakh crore, garbage-dominated; coverage-incomplete by 7.75%. **No headline total ships** until the value policy (winsorization + 503-row manual review + dedup) exists, and every published total links to its adjustment log. This resolves the `verify-340-lakh-crore` task board item: *the number is currently neither verifiable nor falsifiable; the pipeline that makes such numbers verifiable is the deliverable.*

### 3.9 RTI Dossier Generator — highest stakes, strictest gate
- **Needs:** correct tender reference, correct PIO/public authority, correct facts.
- **Audit reality:** tender_id is 40% duplicated/truncated in AOC (a dossier citing `2018_BHEL_EDN` is unanswerable and discrediting); PIO addressing is impossible while org_name is a state name; no PIO address dataset exists yet.
- **Gate (all must pass per dossier):** tender ref verified against JSON `Tender Ref. No.` and unique in corpus; org resolved to a named public authority with verified PIO address; every stated number regenerated from raw at generation time; template legally reviewed; wording requests *records*, asserts *no wrongdoing*.

---

## 4. Stakeholders: what each actually needs from the data layer

- **Journalist / researcher** — traceability above all. Data needs: row-level provenance hash, source URL per record, coverage disclosure per slice, exportable evidence bundle. *A single wrong flag they publish destroys the tool's reputation; the gates in §3 are their protection.*
- **SME / contractor** — decision support ("is this market enterable?"). Data needs: resolved org + category history, single-bid composition, incumbent concentration, corrigendum behavior. Tolerant of bands/uncertainty; intolerant of stale data (snapshot is June 2026 — freshness must be displayed).
- **Institutional reformer** — benchmarking cover. Data needs: peer-group comparisons (their org vs state/national median), which require the org master + coverage weighting to be fair. An unfair benchmark gets the tool dismissed internally.
- **Citizen / civic advocate** — comprehension. Data needs: every number contextualized (percentile, peer median), bilingual labels, and the confidence tier made visible in plain language ("strong signal / weak signal / not enough data"). Accessibility here *is* a data problem: percentile and peer-context columns must exist in the serving layer, not be computed ad hoc in the UI.

---

## 5. The task set (do these in order; each phase has an exit gate)

### Phase 0 — Freeze and single source of truth *(days)*
- **T0.1 Demote `dashboard.db`.** Mark all derived columns non-authoritative; the UI may keep running but every number gets an "under re-validation" banner or the dashboard is paused. *Why: §1 — serving known-wrong IRI components is the exact credibility risk the blueprint warns about.*
- **T0.2 Canonical spec.** One document supersedes the five vision docs; every indicator carries its §3 gate. Resolve the weight/schema contradictions explicitly. *Why: agents keep building from whichever doc they read last.*
- **T0.3 Provenance baseline.** SHA-256 both raw DBs, record scrape windows, publish the audit. This is the first link of the provenance chain the blueprint promises. *(Raw DBs stay immutable archives forever.)*
- **Exit gate:** team (and agents) can answer "which doc governs?" with one filename.

### Phase 1 — Deterministic parsing layer, from raw only *(1–2 weeks)*
- **T1.1 Date normalizer.** All 8 text date columns + 7 JSON date fields → ISO/UTC with IST assumption documented; impossible/malformed dates (25 + 129 rows found) → quarantine with reason codes. *Why: three of four IRI components are date math.*
- **T1.2 Value parser + policy.** Numeric cast, comma stripping; winsorization policy; the 503 >₹1,000cr rows reviewed once, verdicts stored (`verified / corrected / excluded`). *Why: §3.8.*
- **T1.3 String repair.** Recursive HTML-entity decode (`&ampampamp` proves single-pass is insufficient), whitespace/newline normalization (136 embedded-newline IDs), unicode normalization for Hindi text.
- **T1.4 Multi-winner splitting.** `Name of the selected bidder(s)` → award_winners child table (split on delimiters, value apportionment rule documented — equal split vs. flagged-unknown). *Why: §3.4–3.6 all miscount otherwise.*
- **T1.5 tender_id repair.** Recover truncated IDs from JSON `Tender Ref. No.` / `Tender Reference Number`; store `tender_id_raw` + `tender_ref_canonical` + repair method. *Why: dedup, linkage, and RTI all key on it.*
- **T1.6 Re-scrape queue.** 5,549 failed pages; 381k missing AOC details; 774k missing VPS details. Prioritize AOC details (they carry values). *Why: §3.1 gate needs coverage; missingness is a bias.*
- **Exit gate:** parse-rate report per field (target ≥99% parsed-or-quarantined, 0% silently coerced); every quarantined row has a reason code.

### Phase 2 — Entity resolution (the critical path) *(2–4 weeks, iterative)*
- **T2.1 Org master.** Extract real org from details JSON for all state rows; `org_canonical(org_id, name, org_type, region, parent)`; map AOC's 10,437 strings and VPS's 2,382 (kill `zz`, 87,627 rows → quarantine or recover from JSON). *Why: markets, benchmarks, and RTI addressing are all org-keyed.*
- **T2.2 Vendor resolution pipeline.** Normalize (case, punctuation, M/S, &/AND, entity decode) → block (token/phonetic) → similarity cluster → confidence score. Manual verification queue for the top ~500 vendors by total value (they dominate every concentration metric). Persist `vendor_raw → vendor_id` mapping with method + confidence; never overwrite raw.
- **T2.3 HHI sensitivity harness.** Compute concentration metrics under conservative vs aggressive merge settings; the spread feeds the §3.4 gate. *Why: this converts "unknowable ETL error" into "quantified uncertainty" — the difference between a defensible and indefensible metric.*
- **T2.4 PIO/public-authority dataset.** Seed from org master; source addresses from RTI Online directory. Without it the dossier generator stays off.
- **Exit gate:** ≥95% of total award value maps to verified-or-high-confidence vendor entities; org master covers ≥99% of award value.

### Phase 3 — Linkage and dedup *(1–2 weeks)*
- **T3.1 Notice↔award linkage.** Scored fuzzy match (canonical ref no + org + date window + title trigram); persist score; only links above threshold feed award-side bid windows. The 508k raw tender_id overlaps are candidates, not truths.
- **T3.2 Content-level dedup.** Same award via multiple portal URLs (MD5-of-URL PK hides this); dedup key = canonical ref + winner entity + value + contract date. *Why: duplicates inflate totals and HHI.*
- **Exit gate:** linkage precision spot-checked on a 200-pair random sample ≥95%; dedup rate reported.

### Phase 4 — Metric layer with built-in verification *(2 weeks)*
- **T4.1 Serving schema** (maps to the existing Postgres migration plan): awards_fact, notices_fact, award_winners, vendor/org dims, coverage table (org × year × detail-coverage %), all metrics as materialized views **with their gates encoded as WHERE clauses** — an ungated number is unrepresentable by construction.
- **T4.2 Golden tests.** Hand-computed fixtures for every formula; property tests (delay ≥ 0, shares sum to 1, HHI ∈ (0,10000]); the §1 bugs become regression tests.
- **T4.3 Portal reconciliation.** 200 stratified random awards re-fetched from CPPP UI and field-compared; ≥99% agreement or investigate. *Why: the provenance manifesto is only as good as scrape fidelity.*
- **T4.4 Weight/threshold calibration.** Re-derive IRI weights on our data (Fazekas–Tóth convention: regress vectors on single-bid outcome) or ship documented-convention weights with a methodology note. Percentile-based rush/delay thresholds per category.
- **Exit gate:** every public metric has: formula doc, gate, test, sensitivity note, and a provenance path to raw rows.

### Phase 5 — Publication policy & the trust surface *(parallel with 4)*
- **T5.1 Three-tier signal language** replacing the unreachable "high-confidence corruption signal": **Tier 1 "Notable pattern"** (single gate passed) · **Tier 2 "Multiple corroborating patterns"** (≥3 independent gated signals) · **Tier 3 "Refer for inquiry"** (Tier 2 + human editorial review) — only Tier 3 unlocks the RTI generator.
- **T5.2 Coverage badges** on every entity page ("Data covers 92% of this org's awards, 2012–2026").
- **T5.3 Methodology page + adjustment log** (public, versioned — this *is* the provenance manifesto, operationalized).
- **T5.4 Legal review** of indicator language and RTI templates (defamation exposure sits in adjectives, not numbers).
- **T5.5 Future-data roadmap:** the truly cartel-grade analytics (95% rule, co-bidding graphs) require **bid-opening records** — scope a scraper for CPPP bid-opening summaries / state portal participant lists as the next data acquisition, because that single source would unlock the fraud doc's strongest methods legitimately.

---

## 6. Open decisions (need your call, not an agent's)

1. **Dashboard now:** pause it, or banner it while Phases 1–2 run?
2. **Value apportionment** for multi-winner awards: equal split vs. unsplittable-flag (affects every vendor total).
3. **Outlier policy:** winsorize at a percentile vs. hard review threshold — who reviews the 503 rows?
4. **Scope of first credible release:** narrow-and-bulletproof (e.g., 3 states + central, full gates) vs. everything-with-badges. Recommend narrow first: one indisputable state beats fifty disputable ones.
5. **Bid-opening scraper** (T5.5): commission now in parallel, or after Phase 4?

---

*Charter prepared from verified audit data. Companion document: DATABASE_AUDIT.md. The five vision documents remain valuable for UX, design system, and legal framing — this charter overrides them only on data feasibility and sequencing.*
