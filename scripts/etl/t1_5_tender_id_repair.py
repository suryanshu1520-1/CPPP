#!/usr/bin/env python3
"""
T1.5 — tender_id Repair (Lean Version)
Recover truncated/garbage IDs from JSON 'Tender Ref. No.' / 'Tender Reference Number'.

Lean design: staging_tender_ids persists ONLY rows where repair happened
(status='repaired', with tender_id_raw + tender_ref_canonical + repair_method).
Clean rows counted in stats only (canonical = normalized raw, re-derivable).
Garbage unrecoverable rows → quarantine ID_GARBAGE. Per CANONICAL_SPEC §3.

JSON ref fetched via point-lookup on details table (indexed internal_id) only
for rows that need repair — avoids the old O(n^2) LIMIT/OFFSET-over-JOIN scan.
"""
import sqlite3
import json
import re
import sys
import html
from datetime import datetime, timezone
from collections import defaultdict

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

PIPELINE_VERSION = "1.0"
STAGING_DB = "tendertrace_staging.db"
BATCH_SIZE = 50000

GARBAGE_IDS = {"1", "2000", "NULL", "", "BHELHYD", "null", "None", "N/A", "NA"}
# Truncated BHEL pattern: YYYY_BHEL_<alpha dept code> with no numeric suffix
TRUNCATED_BHEL_RE = re.compile(r'^\d{4}_BHEL_[A-Za-z]+$')


def init_staging():
    conn = sqlite3.connect(STAGING_DB)
    cur = conn.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS quarantine (
        id INTEGER PRIMARY KEY AUTOINCREMENT, source_db TEXT, source_table TEXT,
        source_pk TEXT, field TEXT, raw_value TEXT, reason_code TEXT,
        pipeline_version TEXT, quarantined_at TEXT)""")
    cur.execute("""CREATE TABLE IF NOT EXISTS parse_stats (
        task TEXT, source_db TEXT, source_table TEXT, field TEXT,
        parsed INTEGER, quarantined INTEGER, missing INTEGER, total INTEGER,
        pipeline_version TEXT, PRIMARY KEY (task, source_db, source_table, field))""")
    cur.execute("""CREATE TABLE IF NOT EXISTS staging_tender_ids (
        source_db TEXT NOT NULL, source_table TEXT NOT NULL, source_pk TEXT NOT NULL,
        tender_id_raw TEXT, tender_ref_canonical TEXT, repair_method TEXT,
        status TEXT NOT NULL, pipeline_version TEXT NOT NULL,
        PRIMARY KEY (source_db, source_table, source_pk))""")
    conn.commit()
    conn.close()


def decode_entities(raw):
    current = raw
    for _ in range(5):
        decoded = html.unescape(current)
        if decoded == current:
            break
        current = decoded
    return current


def normalize_id(raw_id):
    if not raw_id:
        return None
    decoded = decode_entities(raw_id)
    decoded = re.sub(r' {2,}', ' ', re.sub(r'[\r\n\t]+', ' ', decoded))
    return decoded.strip() or None


def is_garbage_id(tid):
    return not tid or tid.strip() in GARBAGE_IDS or len(tid.strip()) <= 1


def needs_repair(raw_id):
    """Cheap check deciding whether a JSON ref lookup is warranted."""
    norm = normalize_id(raw_id)
    if is_garbage_id(norm):
        return True
    if TRUNCATED_BHEL_RE.match(norm):
        return True
    if raw_id and ('\n' in raw_id or '\r' in raw_id):
        return True
    return norm != (raw_id.strip() if raw_id else raw_id)  # entity/whitespace damage


def repair_tender_id(raw_id, json_ref):
    """Returns (canonical, method, status). status: clean|repaired|quarantined"""
    raw_norm = normalize_id(raw_id)
    ref_norm = normalize_id(json_ref)
    if is_garbage_id(raw_norm):
        if ref_norm and not is_garbage_id(ref_norm):
            return ref_norm, "json_recovered_from_garbage", "repaired"
        return raw_norm or "", "unrecoverable_garbage", "quarantined"
    if TRUNCATED_BHEL_RE.match(raw_norm):
        if ref_norm and not is_garbage_id(ref_norm):
            if ref_norm.startswith(raw_norm) or raw_norm in ref_norm:
                return ref_norm, "json_recovered_from_truncation", "repaired"
            if len(ref_norm) > len(raw_norm):
                return ref_norm, "json_replaced_truncated", "repaired"
    if raw_id and ('\n' in raw_id or '\r' in raw_id):
        return raw_norm, "newline_stripped", "repaired"
    if raw_norm != raw_id.strip():
        return raw_norm, "entity_or_whitespace_normalized", "repaired"
    return raw_norm, "none", "clean"


class RefFetcher:
    """Point-lookup JSON refs from a details table, one pk at a time (indexed)."""
    def __init__(self, db_path, table, json_key):
        self.conn = sqlite3.connect(db_path)
        self.table = table
        self.json_key = json_key

    def get(self, pk):
        row = self.conn.execute(
            f"SELECT details_json FROM [{self.table}] WHERE internal_id = ?", (pk,)).fetchone()
        if not row or not row[0]:
            return ""
        try:
            return json.loads(row[0]).get(self.json_key, "")
        except (json.JSONDecodeError, TypeError):
            return ""

    def close(self):
        self.conn.close()


def process_table(db_path, table, details_table, json_key, extra_ref_col=None):
    print(f"\n--- {db_path}::{table} tender_id repair ---")
    conn_raw = sqlite3.connect(db_path)
    conn_stg = sqlite3.connect(STAGING_DB)
    fetcher = RefFetcher(db_path, details_table, json_key)
    stats = {"clean": 0, "repaired": 0, "quarantined": 0, "total": 0}
    methods = defaultdict(int)
    s_batch, q_batch = [], []
    cols = "rowid, internal_id, tender_id" + (f", {extra_ref_col}" if extra_ref_col else "")
    last_rowid = 0
    while True:
        rows = conn_raw.execute(
            f"SELECT {cols} FROM [{table}] WHERE rowid > ? ORDER BY rowid LIMIT ?",
            (last_rowid, BATCH_SIZE)).fetchall()
        if not rows:
            break
        last_rowid = rows[-1][0]
        for row in rows:
            pk, raw_id = row[1], row[2]
            stats["total"] += 1
            if not needs_repair(raw_id):
                stats["clean"] += 1
                continue
            # column ref first (VPS reference_number); JSON point lookup as fallback
            col_ref = row[3] if extra_ref_col and len(row) > 3 else None
            canonical, method, status = repair_tender_id(raw_id, col_ref or "")
            if status == "quarantined" or \
               (status == "clean" and canonical and TRUNCATED_BHEL_RE.match(canonical)):
                json_ref = fetcher.get(pk)
                if json_ref:
                    canonical, method, status = repair_tender_id(raw_id, json_ref)
            stats[status] += 1
            methods[method] += 1
            if status == "repaired":
                s_batch.append((db_path, table, pk, raw_id, canonical, method,
                                status, PIPELINE_VERSION))
            elif status == "quarantined":
                q_batch.append((db_path, table, pk, "tender_id", raw_id, "ID_GARBAGE",
                                PIPELINE_VERSION, datetime.now(timezone.utc).isoformat()))
        if len(s_batch) >= 500:
            conn_stg.executemany("INSERT OR REPLACE INTO staging_tender_ids VALUES (?,?,?,?,?,?,?,?)", s_batch)
            s_batch = []
            conn_stg.commit()
        if len(q_batch) >= 500:
            conn_stg.executemany(
                "INSERT INTO quarantine (source_db,source_table,source_pk,field,raw_value,reason_code,pipeline_version,quarantined_at) VALUES (?,?,?,?,?,?,?,?)", q_batch)
            q_batch = []
            conn_stg.commit()
        if stats["total"] % 500000 < BATCH_SIZE:
            print(f"  {stats['total']:,} rows... clean={stats['clean']:,} "
                  f"repaired={stats['repaired']:,} quarantined={stats['quarantined']:,}")
    if s_batch:
        conn_stg.executemany("INSERT OR REPLACE INTO staging_tender_ids VALUES (?,?,?,?,?,?,?,?)", s_batch)
    if q_batch:
        conn_stg.executemany(
            "INSERT INTO quarantine (source_db,source_table,source_pk,field,raw_value,reason_code,pipeline_version,quarantined_at) VALUES (?,?,?,?,?,?,?,?)", q_batch)
    conn_stg.execute("INSERT OR REPLACE INTO parse_stats VALUES (?,?,?,?,?,?,?,?,?)",
        ("T1.5", db_path, table, "tender_id",
         stats["clean"] + stats["repaired"], stats["quarantined"], 0,
         stats["total"], PIPELINE_VERSION))
    conn_stg.commit()
    fetcher.close()
    conn_raw.close()
    conn_stg.close()
    print(f"  Done: {stats}")
    print(f"  Methods: {dict(sorted(methods.items(), key=lambda x: -x[1]))}")
    return stats


def generate_report():
    print(f"\n{'='*70}")
    print("  T1.5 TENDER_ID REPAIR — SUMMARY REPORT")
    print(f"{'='*70}")
    conn = sqlite3.connect(STAGING_DB)
    cur = conn.cursor()
    cur.execute("""SELECT source_table, parsed, quarantined, total FROM parse_stats
                   WHERE task='T1.5' ORDER BY source_table""")
    for table, p, q, t in cur.fetchall():
        rate = (p + q) / t * 100 if t else 0
        print(f"  {table}: {p:,} usable, {q:,} quarantined / {t:,} ({rate:.4f}% accounted)")
    cur.execute("""SELECT repair_method, COUNT(*) FROM staging_tender_ids
                   GROUP BY repair_method ORDER BY COUNT(*) DESC LIMIT 15""")
    print("\n  Repair methods (persisted repaired rows):")
    for method, count in cur.fetchall():
        print(f"    {method:45s}: {count:>10,}")
    cur.execute("""SELECT raw_value, COUNT(*) c FROM quarantine WHERE reason_code='ID_GARBAGE'
                   GROUP BY raw_value ORDER BY c DESC LIMIT 10""")
    print("\n  Top 10 quarantined (garbage) IDs:")
    for tid, cnt in cur.fetchall():
        print(f"    '{tid}': {cnt:,} rows")
    conn.close()
    print("  NOTE: clean rows not persisted (lean) — canonical = normalized raw.")


def main():
    start = datetime.now(timezone.utc)
    print(f"{'='*70}")
    print(f"  T1.5 — TENDER_ID REPAIR (LEAN)")
    print(f"  Started: {start.isoformat()}")
    print(f"{'='*70}")
    init_staging()
    process_table("aoc_tenders.db", "aoc_tenders", "aoc_details", "Tender Ref. No.")
    process_table("tenders_vps.db", "tenders", "tender_details", "Tender Reference Number",
                  extra_ref_col="reference_number")
    generate_report()
    print(f"\n  Elapsed: {(datetime.now(timezone.utc) - start).total_seconds():.1f}s")
    print(f"{'='*70}")


if __name__ == "__main__":
    main()
