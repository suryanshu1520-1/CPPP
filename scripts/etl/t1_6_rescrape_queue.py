#!/usr/bin/env python3
"""
T1.6 — Re-Scrape Queue (Lean Version)
Queue URLs needing re-scrape:
  1. Failed AOC list pages (status='failed')
  2. AOC listings with no detail record (~381k, they carry values — priority)
  3. VPS listings with no detail record (~774k)
  4. Quarantine-driven: rows with unparseable dates / garbage IDs (from staging)

Lean: minimal CSV columns (id, url, priority) — no titles/orgs (re-derivable).
Counts persisted to rescrape_summary in staging DB.
"""
import sqlite3
import csv
import sys
import os
from datetime import datetime, timezone

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

PIPELINE_VERSION = "1.0"
STAGING_DB = "tendertrace_staging.db"
OUTPUT_DIR = "scratch"
AOC_FAILED_CSV = f"{OUTPUT_DIR}/rescrape_aoc_failed.csv"
AOC_MISSING_CSV = f"{OUTPUT_DIR}/rescrape_aoc_missing.csv"
VPS_MISSING_CSV = f"{OUTPUT_DIR}/rescrape_vps_missing.csv"
QUARANTINE_CSV = f"{OUTPUT_DIR}/rescrape_quarantine_driven.csv"


def init_staging():
    conn = sqlite3.connect(STAGING_DB)
    conn.execute("""CREATE TABLE IF NOT EXISTS rescrape_summary (
        queue TEXT PRIMARY KEY, count INTEGER, csv_path TEXT,
        pipeline_version TEXT, generated_at TEXT)""")
    conn.commit()
    conn.close()


def record_summary(queue, count, path):
    conn = sqlite3.connect(STAGING_DB)
    conn.execute("INSERT OR REPLACE INTO rescrape_summary VALUES (?,?,?,?,?)",
                 (queue, count, path, PIPELINE_VERSION,
                  datetime.now(timezone.utc).isoformat()))
    conn.commit()
    conn.close()


def queue_aoc_failed():
    print("\n--- Queueing AOC failed list pages ---")
    conn = sqlite3.connect("aoc_tenders.db")
    n = 0
    with open(AOC_FAILED_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["list_url", "portal_type", "year", "page_num", "priority"])
        for url, portal, year, page in conn.execute(
                "SELECT list_url, portal_type, year, page_num FROM aoc_list_queue WHERE status='failed'"):
            w.writerow([url, portal, year, page, "high" if portal == "central" else "medium"])
            n += 1
    conn.close()
    record_summary("aoc_failed_pages", n, AOC_FAILED_CSV)
    print(f"  Queued {n:,} → {AOC_FAILED_CSV}")
    return n


def queue_aoc_missing_details():
    print("\n--- Queueing AOC listings missing detail records ---")
    conn = sqlite3.connect("aoc_tenders.db")
    n = 0
    with open(AOC_MISSING_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["internal_id", "detail_url", "portal_type", "year", "priority"])
        for pk, url, portal, year in conn.execute("""
                SELECT t.internal_id, t.detail_url, t.portal_type, t.year
                FROM aoc_tenders t LEFT JOIN aoc_details d ON t.internal_id = d.internal_id
                WHERE d.internal_id IS NULL"""):
            prio = "high" if portal == "central" and (year or 0) >= 2023 else \
                   "medium" if portal == "central" else "low"
            w.writerow([pk, url, portal, year, prio])
            n += 1
            if n % 100000 == 0:
                print(f"  {n:,} queued...")
    conn.close()
    record_summary("aoc_missing_details", n, AOC_MISSING_CSV)
    print(f"  Queued {n:,} → {AOC_MISSING_CSV}")
    return n


def queue_vps_missing_details():
    print("\n--- Queueing VPS listings missing detail records ---")
    conn = sqlite3.connect("tenders_vps.db")
    n = 0
    with open(VPS_MISSING_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["internal_id", "detail_url", "status", "priority"])
        for pk, url, status in conn.execute("""
                SELECT t.internal_id, t.detail_url, t.status
                FROM tenders t LEFT JOIN tender_details d ON t.internal_id = d.internal_id
                WHERE d.internal_id IS NULL"""):
            w.writerow([pk, url, status, "high" if status == "active" else "low"])
            n += 1
            if n % 100000 == 0:
                print(f"  {n:,} queued...")
    conn.close()
    record_summary("vps_missing_details", n, VPS_MISSING_CSV)
    print(f"  Queued {n:,} → {VPS_MISSING_CSV}")
    return n


def queue_quarantine_driven():
    """Rows whose dates/IDs failed parsing — candidates for detail re-fetch."""
    print("\n--- Queueing quarantine-driven re-scrapes ---")
    stg = sqlite3.connect(STAGING_DB)
    targets = {}  # (source_db, source_pk) -> set(reasons)
    for sdb, spk, reason in stg.execute("""
            SELECT DISTINCT source_db, source_pk, reason_code FROM quarantine
            WHERE reason_code IN ('DATE_UNPARSEABLE','DATE_IMPOSSIBLE_YEAR',
                                  'ID_GARBAGE','JSON_UNPARSEABLE')"""):
        targets.setdefault((sdb, spk), set()).add(reason)
    stg.close()

    lookups = {
        "aoc_tenders.db": sqlite3.connect("aoc_tenders.db"),
        "tenders_vps.db": sqlite3.connect("tenders_vps.db"),
    }
    url_sql = {
        "aoc_tenders.db": "SELECT detail_url FROM aoc_tenders WHERE internal_id = ?",
        "tenders_vps.db": "SELECT detail_url FROM tenders WHERE internal_id = ?",
    }
    n = 0
    with open(QUARANTINE_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["source_db", "internal_id", "detail_url", "reasons", "priority"])
        for (sdb, spk), reasons in targets.items():
            conn = lookups.get(sdb)
            if conn is None:
                continue
            row = conn.execute(url_sql[sdb], (spk,)).fetchone()
            url = row[0] if row else ""
            if not url:
                continue
            prio = "high" if "ID_GARBAGE" in reasons or "JSON_UNPARSEABLE" in reasons else "medium"
            w.writerow([sdb, spk, url, "|".join(sorted(reasons)), prio])
            n += 1
            if n % 100000 == 0:
                print(f"  {n:,} queued...")
    for conn in lookups.values():
        conn.close()
    record_summary("quarantine_driven", n, QUARANTINE_CSV)
    print(f"  Queued {n:,} → {QUARANTINE_CSV}")
    return n


def main():
    start = datetime.now(timezone.utc)
    print(f"{'='*70}")
    print(f"  T1.6 — RE-SCRAPE QUEUE (LEAN)")
    print(f"  Started: {start.isoformat()}")
    print(f"{'='*70}")
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    init_staging()
    a = queue_aoc_failed()
    b = queue_aoc_missing_details()
    c = queue_vps_missing_details()
    d = queue_quarantine_driven()
    print(f"\n{'='*70}")
    print("  T1.6 RE-SCRAPE QUEUE — SUMMARY")
    print(f"{'='*70}")
    print(f"  AOC failed pages:      {a:>10,}")
    print(f"  AOC missing details:   {b:>10,}")
    print(f"  VPS missing details:   {c:>10,}")
    print(f"  Quarantine-driven:     {d:>10,}")
    print(f"  TOTAL:                 {a + b + c + d:>10,}")
    print(f"  Priority: AOC details first (they carry contract values)")
    print(f"\n  Elapsed: {(datetime.now(timezone.utc) - start).total_seconds():.1f}s")
    print(f"{'='*70}")


if __name__ == "__main__":
    main()
