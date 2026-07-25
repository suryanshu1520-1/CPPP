#!/usr/bin/env python3
"""
T3.2 Content-Level Deduplication Engine.
Detects identical awards published under multiple portal URLs.

Dedup composite key:
  MD5(canonical_ref + normalized_winner + contract_value + contract_date)

Outputs to staging DB:
  award_dedup_groups (dedup_group_id, award_internal_id, is_primary)
"""
import sqlite3, json, hashlib, re, sys
from datetime import datetime, timezone
from collections import defaultdict

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

PIPELINE_VERSION = "3.0"
STAGING_DB = "tendertrace_staging.db"
BATCH_SIZE = 50000

def normalize_text(text):
    if not text: return ""
    s = text.upper().strip()
    s = re.sub(r'^(M/S[.\s]*|M\s*/?\s*S\s*)', '', s)
    s = re.sub(r'[^A-Z0-9]', '', s)
    return s

def make_dedup_key(ref, winner, val, dt):
    ref_norm = normalize_text(ref)
    w_norm = normalize_text(winner)
    val_norm = str(round(float(val), 2)) if val and float(val) > 0 else ""
    dt_norm = str(dt).strip()[:10] if dt else ""
    raw_str = f"{ref_norm}|{w_norm}|{val_norm}|{dt_norm}"
    return hashlib.md5(raw_str.encode('utf-8')).hexdigest()

def main():
    start = datetime.now(timezone.utc)
    print(f"{'='*70}\n  T3.2 CONTENT-LEVEL DEDUPLICATION ENGINE\n  Started: {start.isoformat()}\n{'='*70}")

    conn = sqlite3.connect(STAGING_DB)
    cur = conn.cursor()

    # Create dedup table
    cur.execute("DROP TABLE IF EXISTS award_dedup_groups")
    cur.execute("""CREATE TABLE award_dedup_groups (
        dedup_group_id TEXT NOT NULL,
        award_internal_id TEXT PRIMARY KEY,
        is_primary INTEGER NOT NULL,
        pipeline_version TEXT NOT NULL,
        created_at TEXT NOT NULL
    )""")
    cur.execute("CREATE INDEX idx_dedup_group ON award_dedup_groups(dedup_group_id)")
    conn.commit()

    # Scan AOC details for dedup keys
    print("  Scanning AOC details for content deduplication keys...")
    conn_aoc = sqlite3.connect('aoc_tenders.db')
    cur_aoc = conn_aoc.cursor()

    groups = defaultdict(list)  # dedup_key -> list of (internal_id, contract_date)
    offset = 0
    scanned = 0

    while True:
        cur_aoc.execute(f"SELECT internal_id, tender_id, details_json FROM aoc_details LIMIT {BATCH_SIZE} OFFSET {offset}")
        rows = cur_aoc.fetchall()
        if not rows: break

        for pk, tid, dj in rows:
            scanned += 1
            try:
                j = json.loads(dj)
                winner = j.get('Name of the selected bidder(s)', '')
                val = j.get('Contract Value', '')
                dt = j.get('Contract Date', '')
                if not val or not winner: continue

                key = make_dedup_key(tid, winner, val, dt)
                groups[key].append((pk, dt))
            except: pass

        offset += BATCH_SIZE
        if offset % 500000 == 0:
            print(f"    Scanned {scanned:,} awards, cataloged {len(groups):,} unique keys...")

    print(f"  Scanned total: {scanned:,} awards | Unique keys: {len(groups):,}")

    # Identify duplicate clusters
    print("  Writing deduplication group records...")
    dup_clusters = 0
    total_duplicates = 0
    batch = []
    now_iso = datetime.now(timezone.utc).isoformat()

    for key, members in groups.items():
        if len(members) > 1:
            dup_clusters += 1
            total_duplicates += (len(members) - 1)
            # Pick first member as primary
            primary_pk = members[0][0]
            for idx, (pk, dt) in enumerate(members):
                is_pri = 1 if idx == 0 else 0
                batch.append((key, pk, is_pri, PIPELINE_VERSION, now_iso))

                if len(batch) >= 5000:
                    cur.executemany("INSERT INTO award_dedup_groups VALUES (?,?,?,?,?)", batch)
                    conn.commit()
                    batch = []

    if batch:
        cur.executemany("INSERT INTO award_dedup_groups VALUES (?,?,?,?,?)", batch)
        conn.commit()

    print(f"  Duplicate clusters found: {dup_clusters:,}")
    print(f"  Total redundant award rows: {total_duplicates:,}")
    print(f"  Dedup reduction rate: {total_duplicates / scanned * 100:.2f}%")

    # Stats log
    cur.execute("INSERT OR REPLACE INTO parse_stats VALUES (?,?,?,?,?,?,?,?,?)",
        ("T3.2-dedup", "staging", "award_dedup_groups", "duplicate_rows", total_duplicates, 0, 0, scanned, PIPELINE_VERSION))
    conn.commit()

    conn.close(); conn_aoc.close()
    elapsed = (datetime.now(timezone.utc) - start).total_seconds()
    print(f"  Elapsed: {elapsed:.1f}s\n{'='*70}")

if __name__ == "__main__":
    main()
