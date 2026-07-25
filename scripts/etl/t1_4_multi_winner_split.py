#!/usr/bin/env python3
"""
T1.4 — Multi-Winner Splitting (Lean Version)
Split 'Name of the selected bidder(s)' → award_winners child table.

Lean deviation from full spec table: only MULTI-winner awards persisted to
award_winners (attribution='unattributable', value_attributed=NULL per
CANONICAL_SPEC §1 Decision #2). Sole-winner rows are NOT persisted — they are
trivially re-derivable from raw JSON at Phase-4 serving-schema build (winner =
repaired bidder string, attribution='sole'). Keeps staging DB small; multi-winner
splits are the expensive, decision-bearing output.

Split on delimiters , ; ' and ' ' & ' after entity decode, with
corporate-suffix guard list ("PVT, LTD" never split). Per CANONICAL_SPEC §3.
Raw values that decode/normalize to empty → quarantine WINNER_UNPARSEABLE.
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

CORPORATE_SUFFIXES = [
    "PVT", "PRIVATE", "LTD", "LIMITED", "LLP", "LLC",
    "INC", "CORP", "CORPORATION", "CO", "COMPANY",
    "ENTERPRISES", "ENTERPRISE", "WORKS", "INDUSTRIES",
    "ASSOCIATES", "ASSOCIATION", "GROUP", "AGENCY",
    "TRADERS", "TRADING", "CONTRACTORS", "CONTRACTOR",
    "ENGINEERS", "ENGINEERING", "BUILDERS", "BUILDER",
    "SUPPLIERS", "SUPPLIER", "SERVICES", "SERVICE",
    "SOLUTIONS", "SOLUTION", "SYSTEMS", "SYSTEM",
    "TECHNOLOGIES", "TECHNOLOGY", "TECH",
    "INFRASTRUCTURE", "INFRA", "PROJECTS", "PROJECT",
    "DEVELOPERS", "DEVELOPMENT", "DEV",
    "CONSTRUCTIONS", "CONSTRUCTION",
    "ELECTRICALS", "ELECTRICAL",
    "ENGINEERING WORKS", "ENGG WORKS",
    "AND SONS", "AND BROTHERS",
]

SPLIT_DELIMITERS = [
    r'\s+and\s+',
    r'\s+&\s+',
    r'\s*;\s*',
    r'\s*,\s*',
]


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
    cur.execute("""CREATE TABLE IF NOT EXISTS award_winners (
        award_id TEXT NOT NULL,
        vendor_raw TEXT NOT NULL,
        winner_ordinal INTEGER NOT NULL,
        value_attributed REAL,
        attribution TEXT NOT NULL,
        pipeline_version TEXT NOT NULL,
        PRIMARY KEY (award_id, winner_ordinal))""")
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


def normalize_name(name):
    return re.sub(r' {2,}', ' ', re.sub(r'[\r\n\t]+', ' ', name)).strip()


SUFFIX_TOKENS = {t for s in CORPORATE_SUFFIXES for t in s.split()} | {"SONS", "BROTHERS"}


def is_bare_suffix(text):
    """True when a split fragment is only a corporate suffix ('LTD', 'PVT. LTD.') —
    i.e. the delimiter chopped a company name mid-suffix and we must rejoin."""
    tokens = re.sub(r'\.', '', text.upper()).split()
    return bool(tokens) and all(t in SUFFIX_TOKENS for t in tokens)


def split_winners(raw_name):
    """Returns list of winner names (possibly length 1), or [] if empty."""
    if not raw_name or not raw_name.strip():
        return []
    decoded = normalize_name(decode_entities(raw_name))
    if not decoded:
        return []
    for delimiter in SPLIT_DELIMITERS:
        parts = re.split(delimiter, decoded)
        if len(parts) > 1:
            winners = []
            i = 0
            while i < len(parts):
                part = parts[i].strip()
                if not part:
                    i += 1
                    continue
                # Rejoin "FOO PVT" + "LTD" style false splits
                while i + 1 < len(parts) and is_bare_suffix(parts[i + 1].strip()):
                    part = f"{part}, {parts[i + 1].strip()}"
                    i += 1
                winners.append(part)
                i += 1
            if len(winners) > 1:
                return winners
    return [decoded]


def process_aoc_winners():
    print("\n--- Processing AOC multi-winner splitting (aoc_details) ---")
    conn_raw = sqlite3.connect("aoc_tenders.db")
    conn_stg = sqlite3.connect(STAGING_DB)
    stats = {"sole": 0, "multi": 0, "missing": 0, "quarantined": 0,
             "multi_winner_rows": 0, "total": 0}
    winner_hist = defaultdict(int)
    w_batch, q_batch = [], []
    last_rowid = 0
    while True:
        rows = conn_raw.execute(
            "SELECT rowid, internal_id, details_json FROM aoc_details "
            "WHERE rowid > ? ORDER BY rowid LIMIT ?", (last_rowid, BATCH_SIZE)).fetchall()
        if not rows:
            break
        last_rowid = rows[-1][0]
        for _, pk, raw_json in rows:
            stats["total"] += 1
            try:
                j = json.loads(raw_json)
            except (json.JSONDecodeError, TypeError):
                stats["missing"] += 1
                continue
            raw_name = j.get("Name of the selected bidder(s)", "")
            winners = split_winners(raw_name)
            if not winners:
                if raw_name and raw_name.strip():
                    q_batch.append(("aoc_tenders.db", "aoc_details", pk,
                                    "Name of the selected bidder(s)", raw_name,
                                    "WINNER_UNPARSEABLE", PIPELINE_VERSION,
                                    datetime.now(timezone.utc).isoformat()))
                    stats["quarantined"] += 1
                else:
                    stats["missing"] += 1
                continue
            if len(winners) == 1:
                stats["sole"] += 1
            else:
                stats["multi"] += 1
                stats["multi_winner_rows"] += len(winners)
                winner_hist[len(winners)] += 1
                for ordinal, winner in enumerate(winners):
                    w_batch.append((pk, winner, ordinal, None, "unattributable", PIPELINE_VERSION))
        if len(w_batch) >= 500:
            conn_stg.executemany(
                "INSERT OR REPLACE INTO award_winners VALUES (?,?,?,?,?,?)", w_batch)
            w_batch = []
            conn_stg.commit()
        if len(q_batch) >= 500:
            conn_stg.executemany(
                "INSERT INTO quarantine (source_db,source_table,source_pk,field,raw_value,reason_code,pipeline_version,quarantined_at) VALUES (?,?,?,?,?,?,?,?)", q_batch)
            q_batch = []
            conn_stg.commit()
        if stats["total"] % 500000 < BATCH_SIZE:
            print(f"  {stats['total']:,} rows... sole={stats['sole']:,} multi={stats['multi']:,}")
    if w_batch:
        conn_stg.executemany("INSERT OR REPLACE INTO award_winners VALUES (?,?,?,?,?,?)", w_batch)
    if q_batch:
        conn_stg.executemany(
            "INSERT INTO quarantine (source_db,source_table,source_pk,field,raw_value,reason_code,pipeline_version,quarantined_at) VALUES (?,?,?,?,?,?,?,?)", q_batch)
    conn_stg.execute("INSERT OR REPLACE INTO parse_stats VALUES (?,?,?,?,?,?,?,?,?)",
        ("T1.4", "aoc_tenders.db", "aoc_details", "Name of the selected bidder(s)",
         stats["sole"] + stats["multi"], stats["quarantined"], stats["missing"],
         stats["total"], PIPELINE_VERSION))
    conn_stg.commit()
    conn_raw.close()
    conn_stg.close()
    print(f"  Done: {stats}")
    print(f"  Winner-count histogram (multi only): {dict(sorted(winner_hist.items()))}")
    return stats


def generate_report():
    print(f"\n{'='*70}")
    print("  T1.4 MULTI-WINNER SPLITTING — SUMMARY REPORT")
    print(f"{'='*70}")
    conn = sqlite3.connect(STAGING_DB)
    cur = conn.cursor()
    cur.execute("SELECT parsed, quarantined, missing, total FROM parse_stats WHERE task='T1.4'")
    row = cur.fetchone()
    if row:
        p, q, m, t = row
        print(f"  Awards with winner extracted: {p:,} / {t:,} ({q:,} quarantined, {m:,} missing)")
    cur.execute("SELECT COUNT(*), COUNT(DISTINCT award_id) FROM award_winners")
    winners, awards = cur.fetchone()
    print(f"  Persisted multi-winner rows: {winners:,} across {awards:,} awards (unattributable)")
    print(f"  NOTE: sole-winner rows not persisted (lean) — re-derived at Phase 4 build.")
    cur.execute("""SELECT award_id, COUNT(*) c FROM award_winners
                   GROUP BY award_id ORDER BY c DESC LIMIT 10""")
    print("\n  Top 10 multi-winner awards:")
    for award_id, cnt in cur.fetchall():
        print(f"    {award_id}: {cnt} winners")
    conn.close()


def main():
    start = datetime.now(timezone.utc)
    print(f"{'='*70}")
    print(f"  T1.4 — MULTI-WINNER SPLITTING (LEAN)")
    print(f"  Started: {start.isoformat()}")
    print(f"{'='*70}")
    init_staging()
    process_aoc_winners()
    generate_report()
    print(f"\n  Elapsed: {(datetime.now(timezone.utc) - start).total_seconds():.1f}s")
    print(f"{'='*70}")


if __name__ == "__main__":
    main()
