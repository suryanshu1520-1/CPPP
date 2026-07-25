#!/usr/bin/env python3
"""
T1.3 — String Repair (Lean Version)
Only summary stats persisted — no per-row staging_strings table (disk-full fix).
Repairs are deterministic and re-derivable; Phase 4 serving-schema build re-runs
repair_string() inline. This script measures repair impact + validates the
pipeline on all rows.

Recursive HTML-entity decode (fixpoint, max 5 passes), whitespace/newline
normalization, Unicode NFC for Hindi. Per CANONICAL_SPEC §3.

Persists:
  parse_stats rows (task=T1.3, one per field): parsed = repaired+unchanged
  string_repair_summary(source_db, source_table, field, method, count) — bounded aggregate
"""
import sqlite3
import json
import re
import sys
import html
import unicodedata
from datetime import datetime, timezone
from collections import defaultdict

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

PIPELINE_VERSION = "1.0"
STAGING_DB = "tendertrace_staging.db"
BATCH_SIZE = 50000
MAX_ENTITY_PASSES = 5


def init_staging():
    conn = sqlite3.connect(STAGING_DB)
    cur = conn.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS parse_stats (
        task TEXT, source_db TEXT, source_table TEXT, field TEXT,
        parsed INTEGER, quarantined INTEGER, missing INTEGER, total INTEGER,
        pipeline_version TEXT, PRIMARY KEY (task, source_db, source_table, field))""")
    cur.execute("""CREATE TABLE IF NOT EXISTS string_repair_summary (
        source_db TEXT, source_table TEXT, field TEXT, method TEXT, count INTEGER,
        pipeline_version TEXT, PRIMARY KEY (source_db, source_table, field, method))""")
    conn.commit()
    conn.close()


def decode_html_entities(raw):
    """Decode until fixpoint or max passes. Returns (decoded, passes_that_changed)."""
    current = raw
    for i in range(MAX_ENTITY_PASSES):
        decoded = html.unescape(current)
        if decoded == current:
            return current, i
        current = decoded
    return current, MAX_ENTITY_PASSES


def repair_string(raw):
    """Returns (repaired, method). method='none' when unchanged."""
    if not raw:
        return raw, "none"
    decoded, passes = decode_html_entities(raw)
    normalized = re.sub(r' {2,}', ' ', re.sub(r'[\r\n\t]+', ' ', decoded)).strip()
    repaired = unicodedata.normalize('NFC', normalized)
    methods = []
    if passes > 0:
        methods.append(f"entity_decode({passes}p)")
    if normalized != decoded:
        methods.append("whitespace")
    if repaired != normalized:
        methods.append("unicode_nfc")
    return repaired, ("+".join(methods) if methods else "none")


class FieldCounter:
    def __init__(self):
        self.repaired = 0
        self.unchanged = 0
        self.missing = 0
        self.methods = defaultdict(int)

    def feed(self, raw):
        if not raw:
            self.missing += 1
            return
        _, method = repair_string(raw)
        if method == "none":
            self.unchanged += 1
        else:
            self.repaired += 1
            self.methods[method] += 1

    @property
    def total(self):
        return self.repaired + self.unchanged + self.missing


def flush_stats(conn_stg, source_db, source_table, counters):
    for field, c in counters.items():
        conn_stg.execute("INSERT OR REPLACE INTO parse_stats VALUES (?,?,?,?,?,?,?,?,?)",
            ("T1.3", source_db, source_table, field,
             c.repaired + c.unchanged, 0, c.missing, c.total, PIPELINE_VERSION))
        for method, count in c.methods.items():
            conn_stg.execute("INSERT OR REPLACE INTO string_repair_summary VALUES (?,?,?,?,?,?)",
                (source_db, source_table, field, method, count, PIPELINE_VERSION))
        print(f"  {field}: {c.total:,} total, {c.repaired:,} repaired, "
              f"{c.unchanged:,} unchanged, {c.missing:,} missing")
    conn_stg.commit()


def process_text_table(db_path, table, pk_col, fields, label):
    print(f"\n--- {label} ---")
    conn_raw = sqlite3.connect(db_path)
    conn_stg = sqlite3.connect(STAGING_DB)
    counters = {f: FieldCounter() for f in fields}
    col_list = ", ".join(f"[{f}]" for f in fields)
    last_rowid = 0
    n = 0
    while True:
        rows = conn_raw.execute(
            f"SELECT rowid, {col_list} FROM [{table}] WHERE rowid > ? ORDER BY rowid LIMIT ?",
            (last_rowid, BATCH_SIZE)).fetchall()
        if not rows:
            break
        last_rowid = rows[-1][0]
        for row in rows:
            for i, field in enumerate(fields):
                counters[field].feed(row[i + 1])
        n += len(rows)
        if n % 500000 < BATCH_SIZE:
            print(f"  {n:,} rows...")
    flush_stats(conn_stg, db_path, table, counters)
    conn_raw.close()
    conn_stg.close()


def process_json_table(db_path, table, fields, label):
    print(f"\n--- {label} ---")
    conn_raw = sqlite3.connect(db_path)
    conn_stg = sqlite3.connect(STAGING_DB)
    counters = {f: FieldCounter() for f in fields}
    last_rowid = 0
    n = 0
    while True:
        rows = conn_raw.execute(
            f"SELECT rowid, details_json FROM [{table}] WHERE rowid > ? ORDER BY rowid LIMIT ?",
            (last_rowid, BATCH_SIZE)).fetchall()
        if not rows:
            break
        last_rowid = rows[-1][0]
        for _, raw_json in rows:
            try:
                j = json.loads(raw_json)
            except (json.JSONDecodeError, TypeError):
                for field in fields:
                    counters[field].missing += 1
                continue
            for field in fields:
                counters[field].feed(j.get(field, ""))
        n += len(rows)
        if n % 500000 < BATCH_SIZE:
            print(f"  {n:,} rows...")
    flush_stats(conn_stg, db_path, table, counters)
    conn_raw.close()
    conn_stg.close()


def generate_report():
    print(f"\n{'='*70}")
    print("  T1.3 STRING REPAIR — SUMMARY REPORT")
    print(f"{'='*70}")
    conn = sqlite3.connect(STAGING_DB)
    cur = conn.cursor()
    cur.execute("SELECT SUM(parsed), SUM(missing), SUM(total) FROM parse_stats WHERE task='T1.3'")
    p, m, t = cur.fetchone()
    print(f"  Fields checked: values present-and-normalized {p:,} / total {t:,} ({m:,} missing)")
    cur.execute("""SELECT method, SUM(count) FROM string_repair_summary
                   GROUP BY method ORDER BY SUM(count) DESC LIMIT 20""")
    print("\n  Repair methods (top 20):")
    for method, count in cur.fetchall():
        print(f"    {method:45s}: {count:>10,}")
    cur.execute("""SELECT SUM(count) FROM string_repair_summary WHERE method LIKE '%entity_decode(2p)%'
                   OR method LIKE '%entity_decode(3p)%' OR method LIKE '%entity_decode(4p)%'
                   OR method LIKE '%entity_decode(5p)%'""")
    multi = cur.fetchone()[0] or 0
    print(f"\n  Multi-pass entity decodes (proof single-pass insufficient): {multi:,}")
    conn.close()


def main():
    start = datetime.now(timezone.utc)
    print(f"{'='*70}")
    print(f"  T1.3 — STRING REPAIR (LEAN)")
    print(f"  Started: {start.isoformat()}")
    print(f"{'='*70}")
    init_staging()
    process_text_table("aoc_tenders.db", "aoc_tenders", "internal_id",
                       ["title", "org_name", "tender_id", "ref_no"], "AOC text fields")
    process_json_table("aoc_tenders.db", "aoc_details",
                       ["Organisation Name", "Tender Ref. No.", "Tender Description",
                        "Name of the selected bidder(s)", "Address of the selected bidder(s)"],
                       "AOC JSON fields")
    process_text_table("tenders_vps.db", "tenders", "internal_id",
                       ["organisation_name", "title", "reference_number", "tender_id", "serial_number"],
                       "VPS text fields")
    process_json_table("tenders_vps.db", "tender_details",
                       ["Organisation Name", "Organisation Type", "Tender Reference Number",
                        "Tender Title", "Work Description", "Location", "Address", "Name"],
                       "VPS JSON fields")
    generate_report()
    print(f"\n  Elapsed: {(datetime.now(timezone.utc) - start).total_seconds():.1f}s")
    print(f"{'='*70}")


if __name__ == "__main__":
    main()
