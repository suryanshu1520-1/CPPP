# Fable Task Inbox: Phase 1 ETL Pipeline — Resume Handoff

Source: `DATA_READINESS_CHARTER.md` Phase 1 (Deterministic Parsing Layer).
Bifurcation manifest: `.tri_agent/task_bifurcation.md`
Previous executor: Cline (interrupted mid-T1.1 due to disk-full crash, then lean rewrite).

---

## STATE AT HANDOFF (2026-07-17T02:34 UTC)

T1.1 date_normalizer.py is **still running** in terminal. 4/16 fields complete:
- aoc_date: 4,921,960 total, 4,921,829 parsed, 131 quarantined
- closing_date: 4,921,960 total, 4,921,960 parsed, 0 quarantined
- Published Date: 4,540,739 total, 1,739,680 parsed, 0 quarantined, 2,801,059 missing
- Contract Date: 4,540,739 total, 4,540,614 parsed, 125 quarantined

Remaining 12 fields: Award Published Date, e_published_date, bid_submission_closing_date, tender_opening_date, ePublished Date, Bid Submission Start/End Date, Bid Opening Date, Document Download Start/End Date, scraped_at (4 tables).

Staging DB: `tendertrace_staging.db` (lean design — only quarantines + stats, ~44KB).
Raw DBs: `aoc_tenders.db` (~6GB), `tenders_vps.db` (~6GB) — immutable, not modified.

---

## EXACT TASKS TO COMPLETE

### T1.1 — Date Normalizer (resume from interruption)
Script: `scripts/etl/t1_1_date_normalizer.py`
What it does: Parses 16 date fields across 2 raw DBs (text cols + JSON fields + scraper timestamps) → ISO-8601 UTC. Portal dates: Asia/Kolkata (IST). Scraper timestamps: +02:00 CET. Impossible/malformed → quarantine with reason codes.
Design: Lean version — only quarantines + summary stats persisted (not every parsed row). Original version filled disk (59M rows).
**Resume:** Script is running. Let it finish. If crashed, re-run: `python scripts/etl/t1_1_date_normalizer.py`
Output: `parse_stats` table (16 rows) + `quarantine` table (bad rows only) in `tendertrace_staging.db`.

### T1.2 — Value Parser + Policy
Script: `scripts/etl/t1_2_value_parser.py` (EXISTS but needs lean rewrite)
What it does: Numeric cast, comma strip, winsorization policy. 503 rows >₹1,000cr → review queue with verdicts (verified/corrected/excluded).
**Action needed:** Rewrite to lean pattern (same as T1.1 — only quarantines + stats, no storing every parsed value). Then execute.
Output: `parse_stats` + `quarantine` rows in `tendertrace_staging.db`.

### T1.3 — String Repair
Script: `scripts/etl/t1_3_string_repair.py` (EXISTS but needs lean rewrite)
What it does: Recursive HTML-entity decode, whitespace/newline normalization, Unicode normalization for Hindi.
**Action needed:** Rewrite to lean pattern. Then execute.

### T1.4 — Multi-Winner Splitting
Script: `scripts/etl/t1_4_multi_winner_split.py` (EXISTS but needs lean rewrite)
What it does: `Name of the selected bidder(s)` → `award_winners` child table. Split on delimiters. Value apportionment rule documented.
**Action needed:** Rewrite to lean pattern. Then execute.

### T1.5 — tender_id Repair
Script: `scripts/etl/t1_5_tender_id_repair.py` (EXISTS but needs lean rewrite)
What it does: Recover truncated IDs from JSON `Tender Ref. No.` / `Tender Reference Number`. Store `tender_id_raw` + `tender_ref_canonical` + repair method.
**Action needed:** Rewrite to lean pattern. Then execute.

### T1.6 — Re-Scrape Queue
Script: `scripts/etl/t1_6_rescrape_queue.py` (EXISTS but needs lean rewrite)
What it does: Generate queue of URLs needing re-scrape (missing JSON, truncated IDs, unparseable dates).
**Action needed:** Rewrite to lean pattern. Then execute.

### Parse-Rate Report
Script: `scripts/etl/parse_rate_report.py` (EXISTS but needs lean rewrite)
What it does: Aggregate parse_stats into final report showing parse rates per field, quarantine breakdown, overall quality score.
**Action needed:** Rewrite to lean pattern. Execute last (after all T1.x complete).

---

## EXECUTION ORDER

```
T1.1 (running) → T1.2 → T1.3 → T1.4 → T1.5 → T1.6 → parse_rate_report
```

Each script reads from immutable raw DBs, writes quarantines + stats to `tendertrace_staging.db`.
All scripts use BATCH_SIZE=50000, pipeline_version=1.0.

---

## LEAN REWRITE PATTERN (copy from T1.1)

The original scripts stored every parsed row → 59M+ rows → disk full (24GB free).
The fix: only persist quarantines + summary stats. Reference `scripts/etl/t1_1_date_normalizer.py` for the pattern:

1. `init_staging()` — creates `quarantine` + `parse_stats` tables
2. Process in BATCH_SIZE chunks
3. Batch-insert quarantines every 500 rows
4. `INSERT OR REPLACE INTO parse_stats` per field after completion
5. `generate_report()` at end

---

## PHASE 2-4 (after Phase 1 complete)

### T2.1 — Org Master
Extract real org from details JSON for 59% state rows. `org_canonical(org_id, name, org_type, region, parent)`. Map AOC 10,437 strings + VPS 2,382. Kill `zz` (87,627 rows → quarantine or recover).

### T2.2 — Vendor Resolution Pipeline
Normalize (case, punctuation, M/S, &/AND, entity decode) → block (token/phonetic) → similarity cluster → confidence score. Manual verification queue for top ~500 vendors by total value.

### T2.3 — HHI Sensitivity Harness
Compute concentration under conservative vs aggressive merge settings.

### T3.1 — Notice↔Award Linkage
Scored fuzzy match (canonical ref no + org + date window + title trigram).

### T3.2 — Content-Level Dedup
Same award via multiple portal URLs. Dedup key = canonical ref + winner entity + value + contract date.

### T4.1 — Serving Schema
`awards_fact`, `notices_fact`, `award_winners`, vendor/org dims, coverage table. All metrics as materialized views with gates encoded as WHERE clauses.

### T4.2 — Golden Tests
Hand-computed fixtures for every formula. Property tests.

### T4.3 — Portal Reconciliation
200 stratified random awards re-fetched from CPPP UI. ≥99% agreement.

---

## FILES REFERENCE

| File | Purpose |
|------|---------|
| `scripts/etl/t1_1_date_normalizer.py` | T1.1 (lean, running) |
| `scripts/etl/t1_2_value_parser.py` | T1.2 (needs lean rewrite) |
| `scripts/etl/t1_3_string_repair.py` | T1.3 (needs lean rewrite) |
| `scripts/etl/t1_4_multi_winner_split.py` | T1.4 (needs lean rewrite) |
| `scripts/etl/t1_5_tender_id_repair.py` | T1.5 (needs lean rewrite) |
| `scripts/etl/t1_6_rescrape_queue.py` | T1.6 (needs lean rewrite) |
| `scripts/etl/parse_rate_report.py` | Parse-rate report (needs lean rewrite) |
| `scripts/etl/_check_progress.py` | Helper: check T1.1 progress |
| `scripts/etl/_inspect_schemas.py` | Schema inspection utility |
| `scripts/provenance_baseline.py` | T0.3 SHA-256 baseline |
| `.tri_agent/task_bifurcation.md` | Full task breakdown |
| `.tri_agent/footsoldier_report.md` | Cline's execution report |
| `tendertrace_staging.db` | Staging DB (quarantines + stats) |
| `aoc_tenders.db` | Raw AOC DB (~6GB, immutable) |
| `tenders_vps.db` | Raw VPS DB (~6GB, immutable) |

---

## COORDINATION

- Completion → write results to `cline_inbox/fable_results.md`
- Questions → write to `cline_inbox/questions.md`
- Update `.tri_agent/task_board.json` status after each task
- Update `.tri_agent/footsoldier_report.md` with progress