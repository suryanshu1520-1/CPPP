# DATABASE AUDIT — aoc_tenders.db & tenders_vps.db

**Audit date:** 2026-07-16 · **Method:** full-table chunked scans (every row of every table read and aggregated; JSON payloads validated row-by-row; ID sets extracted via covering indexes and diffed externally). No sampling was used except for JSON key discovery and value-format spot checks.

This document is the ground-truth reference for TenderTrace development. Every number below was computed directly from the files.

---

## 1. Executive summary

The two databases are **healthy at the storage level** (zero corrupt pages encountered across ~13 GB of scans, 100% of 7.7M JSON payloads parse, zero freelist waste) but have **serious logical-layer problems** that must be fixed before any analytics built on them can be trusted:

1. **No usable join key between the two databases.** Internal IDs share zero overlap (different schemes). The only bridge is `tender_id`, which is dirty in both.
2. **`tender_id` is heavily corrupted** — truncation, duplicates, embedded newlines, and placeholder values ("1" appears 207,448 times in VPS).
3. **All dates are stored as `DD-MMM-YYYY hh:mm AM` text** — unsortable, unfilterable, with impossible years (0001, 1753, 2202, 5023) present.
4. **Monetary values live as strings inside JSON** and contain garbage outliers large enough to swing national-level totals by an order of magnitude.
5. **Zero secondary indexes** in either database — every filtered query is a ~2-minute full scan.
6. **The ₹340 lakh crore figure cannot be reproduced from this data as-is.** The raw sum of all Contract Values is **₹12.88 × 10¹⁴ ≈ ₹1,288 lakh crore**, inflated by obvious garbage (a single "contract" of ₹170 lakh crore). See §6.

---

## 2. Inventory

| File | Size | Pages (4 KiB) | Journal | Freelist | Encoding |
|---|---|---|---|---|---|
| aoc_tenders.db | 6.59 GB | 1,610,063 | WAL (checkpointed, -wal is 0 B) | 0 | UTF-8 |
| tenders_vps.db | 6.67 GB | 1,629,121 | WAL | 0 | UTF-8 |

Both are point-in-time scrape snapshots: VPS details scraped **2026-06-16 → 2026-06-17**, AOC details scraped **2026-06-18 → 2026-06-24** (timestamps carry `+02` offset — scraper ran in a CET/CEST timezone, not IST; normalize before any date math).

---

## 3. aoc_tenders.db (award-of-contract data)

### 3.1 Tables

**`aoc_list_queue`** — 426,526 rows (scrape work queue)
- status: `completed` 420,977 · **`failed` 5,549 (1.30%)** → re-scrape backlog exists
- portal: central 169,720 · state 256,806

**`aoc_tenders`** — 4,921,960 rows (award listings; rowids contiguous 1…4,921,960, no deletions)
- PK `internal_id` = **MD5 of `detail_url`** (verified). Stable and collision-safe, but opaque and unshared with VPS.
- portal_type: central 2,005,258 · state 2,916,702
- year: 2011–2026 (2011: 2,808 · 2012: 43,292 · 2013: 105,903 · 2014: 158,978 · 2015: 278,672 · 2016: 229,530 · 2017: 243,442 · 2018: 423,065 · 2019: 413,935 · 2020: 349,992 · 2021: 392,929 · 2022: 415,741 · 2023: 609,184 · 2024: 536,127 · 2025: 615,047 · 2026: 103,315)
- blank titles: 0 · null tender_id: 1 · null detail_url: 0 · malformed `aoc_date`: 123
- `org_name`: 10,437 distinct — **semantic mixing**: for state-portal rows it holds the *state name* (West Bengal 785,197 · Maharashtra 537,695 · Kerala 358,799 · MP 248,689 …) while for central rows it holds the *organisation* (BHEL EDN 173,569 …). The real awarding org for state rows is only inside `details_json → "Organisation Name"`.

**`aoc_details`** — 4,540,739 rows
- **100% valid JSON, 0 empty payloads** · total 3,135,903,329 B (~2.92 GiB), avg ~691 B
- 0 orphans (every detail has a parent listing)
- **Coverage gap: 381,221 listings (7.75%) have no detail record** — partly explained by the 5,549 failed queue pages, rest is un-scraped backlog
- JSON keys: `Organisation Name`, `Tender Ref. No.`, `Tender Type`, `Tender Description`, `Published Date`, `Award Published Date`, `Contract Date`, `Contract Value`, `Number of bids received`, `Name of the selected bidder(s)`, `Address of the selected bidder(s)`, `Date of Completion/Completion Period in Days`, `Tender Document`

### 3.2 `tender_id` quality (aoc_tenders)

| Metric | Value |
|---|---|
| Rows | 4,921,960 |
| Distinct tender_id | 2,923,766 (**40.6% of rows share an ID with at least one other row**) |
| Matching canonical `YYYY_ORG_…` shape | 3,831,634 (77.8%) |
| Values containing embedded newlines | 136 lines of overflow (multi-line garbage strings) |
| Free-text garbage examples | `Maintenance`, `(via) Pedam`, quote fragments |

Top duplicates are **truncated IDs**: `2018_BHEL_EDN` ×42,339 · `2017_BHEL_EDN` ×41,307 · `2016_BHEL_EDN` ×38,423 · `2015_BHEL_EDN` ×37,051 · `1` ×12,436. The scraper cut the numeric suffix off BHEL-style IDs, collapsing tens of thousands of distinct tenders onto one ID. **Do not deduplicate or join on `tender_id` without repair.**

### 3.3 Contract Value (full scan of all 4,540,739 details)

| Metric | Value |
|---|---|
| Positive values | 4,242,187 (93.4%) |
| Zero | 221,377 |
| Empty/missing | 77,175 |
| Raw sum | **₹1,287,859,938,444,797 (~₹1,288 lakh crore)** |
| Max single value | **₹170,000,012,345,678** — ₹170 lakh crore in one row; contains "012345678"; unambiguous data-entry garbage |
| Values > ₹1,000 crore (1×10¹⁰) | 503 rows — require manual review before any aggregate is published |

Values are clean numeric strings (comma-separated) in ~98% of cases; parsing is easy, **trusting them is not**.

---

## 4. tenders_vps.db (live/archived tender listings)

### 4.1 Tables

**`tenders`** — 3,952,191 rows (contiguous rowids, no deletions)
- PK `internal_id` — **two schemes mixed in one column**: bare numeric CPPP row IDs (`2735427`) for `org` portal rows and structured composites (`026_IWD_1026650_2`) for `state` rows
- portal_type: org 3,910,366 · state 41,825
- status: archived 3,879,617 · active 72,574
- corrigendum_url present: 560,180 (14.2%)
- blank titles: 175 · null tender_id: 8 (+ ~70 literal `"NULL"` strings) · null closing date: 0 · null scraped_at: 0
- e_published year distribution: 2005–2011 tail (≈12k) · 2012: 94,087 · 2013: 119,209 · 2014: 219,060 · 2015: 325,666 · 2016: 366,949 · 2017: 398,629 · 2018: 430,224 · 2019: 387,599 · 2020: 291,614 · 2021: 263,827 · 2022: 270,579 · 2023: 219,739 · 2024: 205,080 · 2025: 194,543 · 2026: 153,283
- **Impossible dates: 25 rows** (years 0001×5, 1753, 1970, 2027, 2031, 2202×9, 5023) + 6 rows malformed outright
- `organisation_name`: 2,382 distinct. Top: BHEL 158,639 · BPCL 119,330 · IHQ of MoD (Army)-OSCC 113,003 · HPCL 104,112 · CPWD 93,940 · NRRDA 92,033 · IndianOil 90,796 · **`zz` 87,627 (placeholder garbage — 2.2% of the table)** · NTPC 81,519 · BCCL 74,496

**`tender_details`** — 3,178,485 rows
- **100% valid JSON, 0 empty** · total 3,426,454,196 B (~3.19 GiB), avg ~1,078 B
- **41 orphan details** (no parent in `tenders`) — FK violation, harmless but proves no FK enforcement
- **Coverage gap: 773,949 listings (19.6%) have no detail record**
- JSON keys: `Organisation Name`, `Organisation Type`, `Tender Reference Number`, `Tender Title`, `Tender Type`, `Tender Category`, `Product Category`, `Product Sub-Category`, `Work Description`, `Location`, `Address`, `EMD *`, `Tender Fee *`, `ePublished Date`, `Bid Submission Start/End Date`, `Bid Opening Date`, `Document Download Start/End Date`, `Tender Document`, `Name`

### 4.2 `tender_id` quality (tenders)

| Metric | Value |
|---|---|
| Distinct | 3,377,121 of 3,952,191 (14.6% duplication) |
| `"1"` as tender_id | **207,448 rows (5.2%)** — all "Tender Notification" stub rows from the org portal |
| `"BHELHYD"` | 38,418 rows — portal genuinely displays the org acronym in the ID field |
| `"2000"` | 4,537 rows |
| Canonical shape | 2,855,083 (72.2%) |

---

## 5. Cross-database relationship

| Comparison | Result |
|---|---|
| `internal_id` overlap | **0 rows** — MD5-of-URL vs portal IDs; the DBs cannot be joined on their PKs |
| Distinct `tender_id` shared | 508,300 |
| AOC-only tender_ids | 2,415,466 |
| VPS-only tender_ids | 2,868,821 |

The corpora are **largely disjoint**: VPS is the tender-notice universe (2005-heavy, org-portal dominated), AOC is the award universe (2011+, state-heavy). Only ~10–17% of either side's IDs appear in the other, and given §3.2/§4.2 corruption, even that overlap contains false matches (e.g., every `"1"` on both sides "matches"). **Linking notice → award is a fuzzy-matching problem** (org + date window + normalized ref-no + title similarity), not a key join.

---

## 6. The ₹340 lakh crore question

The tri-agent task board (`verify-340-lakh-crore`) asks to verify a headline total. Findings from the full scan:

- Raw sum of every parseable `Contract Value` = **₹1,288 lakh crore** — 3.8× the claimed figure.
- That sum is **not publishable**: one garbage row alone contributes ₹170 lakh crore (13% of the total); 503 rows exceed ₹1,000 crore and need review; 40.6% tender_id duplication means some awards may be the same contract listed on multiple portal pages (MD5-of-URL PK prevents *URL* dupes, not *content* dupes).
- It also **undercounts** in one dimension: 381,221 awards (7.75%) have no detail record and therefore no value at all.
- **Conclusion: ₹340 lakh crore is neither confirmable nor refutable from raw data.** A defensible total requires: (a) outlier capping/manual review of the >₹1,000 crore tail, (b) content-level dedup, (c) scraping the missing 7.75%. Any published figure must document these three adjustments.

---

## 7. Structural findings (performance & integrity)

1. **No secondary indexes anywhere.** Only implicit PK autoindexes exist. Every query by year, org, portal, status, or date is a full scan (~2 min cold on this hardware). Any serving layer needs indexes on at minimum: `(portal_type, year)`, `org_name`, `tender_id`, `status`, and a normalized date column.
2. **No foreign keys, no NOT NULL on aoc side, no CHECK constraints.** The 41 orphans and the `"1"`/`"zz"` placeholders got in because nothing stopped them. The Postgres target schema (`migrations/001_core_schemas.sql`) fixes this — enforce it strictly at ETL time, don't relax constraints to make dirty rows fit.
3. **Dates are display-format text** (`31-Oct-2026 12:00 AM`). MIN/MAX/BETWEEN silently return alphabetical nonsense. All 8 date-ish columns plus 7 JSON date fields must be converted to ISO-8601/`timestamptz` during ETL, with the 25 impossible-year rows and 129 malformed rows (123 AOC + 6 VPS) quarantined.
4. **Details are schemaless JSON blobs** (~6.1 GiB combined). Fine as raw archive; wrong as query surface. Promote to typed columns per the migration plan: value, bidder name/address, bid count, contract date, EMD, fee, category, location.
5. **Scrape freshness is a snapshot**, not a feed: AOC through 2026-06-24, VPS through 2026-06-17. `year=2026` is partial (~half year). Any time-series chart must annotate this.
6. **WAL sidecars**: `aoc_tenders.db-wal` is empty (fully checkpointed) — safe to copy, but always copy `-wal`/`-shm` together with the main file or `PRAGMA wal_checkpoint(TRUNCATE)` first.

---

## 8. Development bible — ordered recommendations

**P0 — before any feature work**
1. Define a **canonical tender key**: `normalized_ref_no + org_id + published_date` composite with a deterministic surrogate UUID. Never use raw `tender_id` or either DB's `internal_id` as the public key.
2. Build the **ETL quarantine pipeline**: rows failing date parse, impossible years, `tender_id IN ('1','2000','NULL')`, `org_name = 'zz'`, values > ₹1,000 crore → quarantine table with reason codes, not silent drops.
3. **Normalize all dates to `timestamptz`** (assume IST for portal dates; scraper timestamps are +02:00 — convert).

**P1 — data repair**
4. Repair truncated BHEL-style tender_ids where possible from `details_json → "Tender Ref. No."` / `"Tender Reference Number"` (the ref-no field is usually intact when tender_id is truncated).
5. Extract the real awarding organisation for AOC state rows from `details_json`, keep `org_name` as `region`. This maps cleanly onto `org_summary.region` in the Postgres schema.
6. Re-scrape: 5,549 failed queue pages, 381,221 missing AOC details, 773,949 missing VPS details.

**P2 — linkage & analytics**
7. Notice→award linkage as a scored fuzzy match (org + ref-no trigram + date window), persisted with a confidence column. The 508,300 raw tender_id matches are seed candidates only.
8. Publish monetary aggregates only from the cleaned, deduped, outlier-reviewed value column; ship the adjustment log alongside every headline number (directly addresses the ₹340 lakh crore verification task).
9. Keep the SQLite files as immutable raw archives; all fixes happen in the Postgres layer so lineage is reproducible.

---

## 9. Verification appendix

Cross-checks performed on the audit's own numbers: row counts equal max(rowid) in all 5 tables (no deletion gaps); Contract Value partitions sum exactly to the details row count (4,242,187 + 221,377 + 77,175 = 4,540,739); ID-file line counts match SQL counts (the 136-line excess in the AOC tender_id extract is itself the embedded-newline finding); orphan/coverage numbers were computed from complete sorted ID sets via `comm`, not sampling. JSON validity was checked with `json_valid()` on every row of both detail tables (0 failures in 7,719,224 rows).
