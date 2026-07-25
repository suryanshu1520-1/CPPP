#!/usr/bin/env python3
"""
T1.1 — Date Normalizer (Lean Version)
Only quarantines + summary stats persisted (not every parsed row).
Portal dates: Asia/Kolkata (IST). Scraper timestamps: +02:00 CET.
Per CANONICAL_SPEC.md §3.
"""
import sqlite3, json, re, sys
from datetime import datetime, timezone, timedelta
from collections import defaultdict

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

PIPELINE_VERSION = "1.0"
STAGING_DB = "tendertrace_staging.db"
BATCH_SIZE = 50000
IST = timezone(timedelta(hours=5, minutes=30))
CET = timezone(timedelta(hours=2))
MIN_DATE = datetime(2005, 1, 1, tzinfo=timezone.utc)
MAX_DATE = datetime(2027, 12, 31, 23, 59, 59, tzinfo=timezone.utc)

DATE_RE = re.compile(r'^(\d{1,2})-([A-Za-z]{3})-(\d{4})(?:\s+(\d{1,2}):(\d{2})\s*(AM|PM))?\s*$')
MONTH_MAP = {'jan':1,'feb':2,'mar':3,'apr':4,'may':5,'jun':6,'jul':7,'aug':8,'sep':9,'oct':10,'nov':11,'dec':12,
    'january':1,'february':2,'march':3,'april':4,'june':6,'july':7,'august':8,'september':9,'october':10,'november':11,'december':12}


def parse_portal_date(raw):
    if not raw or not raw.strip():
        return None, None
    raw = raw.strip()
    m = DATE_RE.match(raw)
    if not m:
        return None, "DATE_UNPARSEABLE"
    day, mon_str, year = int(m.group(1)), m.group(2).lower(), int(m.group(3))
    month = MONTH_MAP.get(mon_str)
    if not month:
        return None, "DATE_UNPARSEABLE"
    if year < 2005 or year > 2027:
        return None, "DATE_IMPOSSIBLE_YEAR"
    hour, minute = 0, 0
    if m.group(4) and m.group(5) and m.group(6):
        hour = int(m.group(4))
        minute = int(m.group(5))
        ampm = m.group(6).upper()
        if ampm == "PM" and hour != 12:
            hour += 12
        elif ampm == "AM" and hour == 12:
            hour = 0
    try:
        dt_ist = datetime(year, month, day, hour, minute, 0, tzinfo=IST)
        return dt_ist.astimezone(timezone.utc).isoformat(), None
    except (ValueError, OverflowError):
        return None, "DATE_UNPARSEABLE"


def parse_scraper_timestamp(raw):
    if not raw or not raw.strip():
        return None, None
    raw = raw.strip()
    try:
        dt = datetime.fromisoformat(raw.replace('Z', '+00:00'))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=CET)
        dt_utc = dt.astimezone(timezone.utc)
        if MIN_DATE <= dt_utc <= MAX_DATE:
            return dt_utc.isoformat(), None
        return None, "DATE_IMPOSSIBLE_YEAR"
    except (ValueError, TypeError):
        pass
    return parse_portal_date(raw)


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
    conn.commit()
    conn.close()


def process_text_dates(db_path, table, pk_col, fields, label):
    print(f"\n--- {label} ---")
    conn_raw = sqlite3.connect(db_path)
    conn_stg = sqlite3.connect(STAGING_DB)
    for field in fields:
        stats = {"parsed": 0, "quarantined": 0, "missing": 0, "total": 0}
        q_batch = []
        offset = 0
        while True:
            cur = conn_raw.execute(f"SELECT {pk_col}, [{field}] FROM [{table}] LIMIT {BATCH_SIZE} OFFSET {offset}")
            rows = cur.fetchall()
            if not rows:
                break
            for pk, raw in rows:
                stats["total"] += 1
                iso, reason = parse_portal_date(raw)
                if raw and raw.strip() and iso is None and reason:
                    q_batch.append((db_path, table, pk, field, raw, reason, PIPELINE_VERSION, datetime.now(timezone.utc).isoformat()))
                    stats["quarantined"] += 1
                elif iso is None:
                    stats["missing"] += 1
                else:
                    stats["parsed"] += 1
            if len(q_batch) >= 500:
                conn_stg.executemany("INSERT INTO quarantine (source_db,source_table,source_pk,field,raw_value,reason_code,pipeline_version,quarantined_at) VALUES (?,?,?,?,?,?,?,?)", q_batch)
                conn_stg.commit()
                q_batch = []
            offset += BATCH_SIZE
        if q_batch:
            conn_stg.executemany("INSERT INTO quarantine (source_db,source_table,source_pk,field,raw_value,reason_code,pipeline_version,quarantined_at) VALUES (?,?,?,?,?,?,?,?)", q_batch)
        conn_stg.execute("INSERT OR REPLACE INTO parse_stats VALUES (?,?,?,?,?,?,?,?,?)",
            ("T1.1", db_path, table, field, stats["parsed"], stats["quarantined"], stats["missing"], stats["total"], PIPELINE_VERSION))
        conn_stg.commit()
        print(f"  {field}: {stats['total']:,} total, {stats['parsed']:,} parsed, {stats['quarantined']:,} quarantined, {stats['missing']:,} missing")
    conn_raw.close()
    conn_stg.close()


def process_json_dates(db_path, table, pk_col, fields, label):
    print(f"\n--- {label} ---")
    conn_raw = sqlite3.connect(db_path)
    conn_stg = sqlite3.connect(STAGING_DB)
    for field in fields:
        stats = {"parsed": 0, "quarantined": 0, "missing": 0, "total": 0, "json_err": 0}
        q_batch = []
        offset = 0
        while True:
            cur = conn_raw.execute(f"SELECT {pk_col}, details_json FROM [{table}] LIMIT {BATCH_SIZE} OFFSET {offset}")
            rows = cur.fetchall()
            if not rows:
                break
            for pk, raw_json in rows:
                stats["total"] += 1
                try:
                    j = json.loads(raw_json)
                    raw = j.get(field, "")
                except (json.JSONDecodeError, TypeError):
                    stats["json_err"] += 1
                    continue
                iso, reason = parse_portal_date(raw)
                if raw and raw.strip() and iso is None and reason:
                    q_batch.append((db_path, table, pk, field, raw, reason, PIPELINE_VERSION, datetime.now(timezone.utc).isoformat()))
                    stats["quarantined"] += 1
                elif iso is None:
                    stats["missing"] += 1
                else:
                    stats["parsed"] += 1
            if len(q_batch) >= 500:
                conn_stg.executemany("INSERT INTO quarantine (source_db,source_table,source_pk,field,raw_value,reason_code,pipeline_version,quarantined_at) VALUES (?,?,?,?,?,?,?,?)", q_batch)
                conn_stg.commit()
                q_batch = []
            offset += BATCH_SIZE
        if q_batch:
            conn_stg.executemany("INSERT INTO quarantine (source_db,source_table,source_pk,field,raw_value,reason_code,pipeline_version,quarantined_at) VALUES (?,?,?,?,?,?,?,?)", q_batch)
        conn_stg.execute("INSERT OR REPLACE INTO parse_stats VALUES (?,?,?,?,?,?,?,?,?)",
            ("T1.1", db_path, table, field, stats["parsed"], stats["quarantined"], stats["missing"], stats["total"], PIPELINE_VERSION))
        conn_stg.commit()
        print(f"  {field}: {stats['total']:,} total, {stats['parsed']:,} parsed, {stats['quarantined']:,} quarantined, {stats['missing']:,} missing")
    conn_raw.close()
    conn_stg.close()


def process_scraper_timestamps(db_path, tables_pks):
    print(f"\n--- Scraper timestamps ({db_path}) ---")
    conn_raw = sqlite3.connect(db_path)
    conn_stg = sqlite3.connect(STAGING_DB)
    for table, pk_col in tables_pks:
        stats = {"parsed": 0, "quarantined": 0, "missing": 0, "total": 0}
        q_batch = []
        offset = 0
        while True:
            cur = conn_raw.execute(f"SELECT {pk_col}, scraped_at FROM [{table}] LIMIT {BATCH_SIZE} OFFSET {offset}")
            rows = cur.fetchall()
            if not rows:
                break
            for pk, raw in rows:
                stats["total"] += 1
                iso, reason = parse_scraper_timestamp(raw)
                if raw and raw.strip() and iso is None and reason:
                    q_batch.append((db_path, table, pk, "scraped_at", raw, reason, PIPELINE_VERSION, datetime.now(timezone.utc).isoformat()))
                    stats["quarantined"] += 1
                elif iso is None:
                    stats["missing"] += 1
                else:
                    stats["parsed"] += 1
            if len(q_batch) >= 500:
                conn_stg.executemany("INSERT INTO quarantine (source_db,source_table,source_pk,field,raw_value,reason_code,pipeline_version,quarantined_at) VALUES (?,?,?,?,?,?,?,?)", q_batch)
                conn_stg.commit()
                q_batch = []
            offset += BATCH_SIZE
        if q_batch:
            conn_stg.executemany("INSERT INTO quarantine (source_db,source_table,source_pk,field,raw_value,reason_code,pipeline_version,quarantined_at) VALUES (?,?,?,?,?,?,?,?)", q_batch)
        conn_stg.execute("INSERT OR REPLACE INTO parse_stats VALUES (?,?,?,?,?,?,?,?,?)",
            ("T1.1", db_path, table, "scraped_at", stats["parsed"], stats["quarantined"], stats["missing"], stats["total"], PIPELINE_VERSION))
        conn_stg.commit()
        print(f"  {table}.scraped_at: {stats['total']:,} total, {stats['parsed']:,} parsed, {stats['quarantined']:,} quarantined")
    conn_raw.close()
    conn_stg.close()


def generate_report():
    print(f"\n{'='*70}")
    print("  T1.1 DATE NORMALIZER — SUMMARY REPORT")
    print(f"{'='*70}")
    conn = sqlite3.connect(STAGING_DB)
    cur = conn.cursor()
    cur.execute("SELECT field, parsed, quarantined, missing, total FROM parse_stats WHERE task='T1.1' ORDER BY field")
    gp = gq = gm = gt = 0
    for field, p, q, m, t in cur.fetchall():
        poq = p + q
        rate = (poq / t * 100) if t > 0 else 0
        print(f"  {field:40s}: {rate:.4f}% ({poq:,}/{t:,})")
        gp += p; gq += q; gm += m; gt += t
    gpoq = gp + gq
    grate = (gpoq / gt * 100) if gt > 0 else 0
    print(f"\n  OVERALL: {grate:.4f}% ({gpoq:,}/{gt:,})")
    print(f"  Parsed: {gp:,}  Quarantined: {gq:,}  Missing: {gm:,}")
    cur.execute("SELECT reason_code, COUNT(*) FROM quarantine GROUP BY reason_code ORDER BY COUNT(*) DESC")
    print("\n  Quarantine by reason:")
    for r, c in cur.fetchall():
        print(f"    {r:25s}: {c:>8,}")
    conn.close()


def main():
    start = datetime.now(timezone.utc)
    print(f"{'='*70}")
    print(f"  T1.1 — DATE NORMALIZER (LEAN)")
    print(f"  Started: {start.isoformat()}")
    print(f"{'='*70}")
    init_staging()
    process_text_dates("aoc_tenders.db", "aoc_tenders", "internal_id", ["aoc_date", "closing_date"], "AOC text dates")
    process_json_dates("aoc_tenders.db", "aoc_details", "internal_id", ["Published Date", "Contract Date", "Award Published Date"], "AOC JSON dates")
    process_text_dates("tenders_vps.db", "tenders", "internal_id", ["e_published_date", "bid_submission_closing_date", "tender_opening_date"], "VPS text dates")
    process_json_dates("tenders_vps.db", "tender_details", "internal_id", ["ePublished Date", "Bid Submission Start Date", "Bid Submission End Date", "Bid Opening Date", "Document Download Start Date", "Document Download End Date"], "VPS JSON dates")
    process_scraper_timestamps("aoc_tenders.db", [("aoc_list_queue", "list_url"), ("aoc_details", "internal_id")])
    process_scraper_timestamps("tenders_vps.db", [("tenders", "internal_id"), ("tender_details", "internal_id")])
    generate_report()
    elapsed = (datetime.now(timezone.utc) - start).total_seconds()
    print(f"\n  Elapsed: {elapsed:.1f}s")
    print(f"{'='*70}")


if __name__ == "__main__":
    main()