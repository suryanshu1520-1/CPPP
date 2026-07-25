#!/usr/bin/env python3
"""
C6: Value-ranked top-500 from sole-winner set.
Reads AOC + VPS JSON for sole-winner awards (single bidder, no comma, no M/S).
Aggregates by normalized vendor name, maps to vendor_dim, writes top 500 by value.
"""
import sqlite3, json, sys
from datetime import datetime, timezone
from collections import defaultdict

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

PIPELINE_VERSION = "2.0"
STAGING_DB = "tendertrace_staging.db"
BATCH_SIZE = 50000
TOP_REVIEW = 500

def normalize(raw):
    if not raw: return ""
    import re
    n = raw.strip()
    n = re.sub(r'^["\'\(\)\[\]\s]+', '', n)
    n = re.sub(r'["\'\(\)\[\]\s]+$', '', n)
    n = n.upper()
    n = re.sub(r'^(M/S[.\s]*|M\s*/?\s*S\s*|MESSRS[.\s]*)', '', n).strip()
    if not n: return ""
    n = re.sub(r'\.$', '', n)
    n = re.sub(r'[^A-Z0-9\s/&-]', ' ', n)
    return re.sub(r'\s+', ' ', n).strip()

def main():
    start = datetime.now(timezone.utc)
    print(f"{'='*70}\n  C6: VALUE-RANKED TOP-500\n  Started: {start.isoformat()}\n{'='*70}")

    conn = sqlite3.connect(STAGING_DB)
    cur = conn.cursor()

    # Load norm_to_vid mapping from vendor_dim + vendor_alias
    print("  Loading vendor mapping...")
    norm_to_vid = {}
    cur.execute("SELECT vendor_raw, vendor_id FROM vendor_alias")
    for raw, vid in cur.fetchall():
        n = normalize(raw)
        if n: norm_to_vid[n] = vid
    # Also add vendor_dim names
    cur.execute("SELECT canonical_name, vendor_id FROM vendor_dim")
    for name, vid in cur.fetchall():
        n = normalize(name)
        if n: norm_to_vid[n] = vid
    print(f"  Loaded {len(norm_to_vid):,} norm->vid mappings")

    # Scan AOC sole-winner values
    print("  Scanning AOC sole-winner values...")
    sole_values = defaultdict(float)
    sole_counts = defaultdict(int)
    sole_total = 0

    conn_aoc = sqlite3.connect('aoc_tenders.db')
    cur_aoc = conn_aoc.cursor()
    offset = 0
    while True:
        cur_aoc.execute(f"SELECT details_json FROM aoc_details LIMIT {BATCH_SIZE} OFFSET {offset}")
        rows = cur_aoc.fetchall()
        if not rows: break
        for r in rows:
            try:
                j = json.loads(r[0])
                bidders = j.get('Name of the selected bidder(s)', '')
                val = j.get('Contract Value', '')
                if not val: continue
                v = float(val)
                if v <= 0 or v > 1e10: continue
                if bidders and ',' not in bidders and 'M/S' not in bidders.upper()[:3]:
                    name = bidders.strip()
                    if name:
                        n = normalize(name)
                        if n:
                            sole_values[n] += v
                            sole_counts[n] += 1
                            sole_total += 1
            except: pass
        offset += BATCH_SIZE
        if offset % 500000 == 0:
            print(f"    AOC scanned {offset:,} rows, found {sole_total:,} sole-winner awards...")
    print(f"  AOC done: {sole_total:,} sole-winner awards")

    # Scan VPS sole-winner values
    print("  Scanning VPS sole-winner values...")
    conn_vps = sqlite3.connect('tenders_vps.db')
    cur_vps = conn_vps.cursor()
    offset = 0
    while True:
        cur_vps.execute(f"SELECT j.details_json FROM tenders t JOIN tender_details j ON t.internal_id=j.internal_id LIMIT {BATCH_SIZE} OFFSET {offset}")
        rows = cur_vps.fetchall()
        if not rows: break
        for r in rows:
            try:
                j = json.loads(r[0])
                bidders = j.get('Name of the selected bidder(s)', '')
                val = j.get('Contract Value', '')
                if not val: continue
                v = float(val)
                if v <= 0 or v > 1e10: continue
                if bidders and ',' not in bidders and 'M/S' not in bidders.upper()[:3]:
                    name = bidders.strip()
                    if name:
                        n = normalize(name)
                        if n:
                            sole_values[n] += v
                            sole_counts[n] += 1
                            sole_total += 1
            except: pass
        offset += BATCH_SIZE
        if offset % 500000 == 0:
            print(f"    VPS scanned {offset:,} rows, total sole-winner: {sole_total:,}...")
    print(f"  VPS done. Total sole-winner awards: {sole_total:,}")

    # Build review queue
    print(f"\n  Building review queue (top {TOP_REVIEW} by value)...")
    top = sorted(sole_values.items(), key=lambda x: -x[1])[:TOP_REVIEW]
    reviews = []
    for n, val in top:
        cnt = sole_counts[n]
        v_id = norm_to_vid.get(n, 'UNMAPPED')
        reviews.append((n, n, v_id, cnt, round(val, 2), 'review', 'pending', None))

    # Clear old review queue and write new one
    cur.execute("DELETE FROM vendor_review")
    if reviews:
        cur.executemany(
            "INSERT INTO vendor_review (vendor_raw, vendor_norm, vendor_id, occurrences, total_value, suggestion, status, reviewed_at) "
            "VALUES (?,?,?,?,?,?,?,?)", reviews)
    conn.commit()

    print(f"  Review queue: {len(reviews)}")
    for r in reviews[:10]:
        print(f"    ₹{r[4]:>15,.0f}  x{r[3]:>4}  {r[0][:50]}")

    # Stats
    cur.execute("INSERT OR REPLACE INTO parse_stats VALUES (?,?,?,?,?,?,?,?,?)",
        ("T2.2-rebuild", "staging", "vendor_review", "value_ranking", len(reviews), 0, 0, len(sole_values), PIPELINE_VERSION))
    conn.commit()

    conn.close(); conn_aoc.close(); conn_vps.close()
    print(f"\n  Elapsed: {(datetime.now(timezone.utc)-start).total_seconds():.1f}s\n{'='*70}")

if __name__ == "__main__":
    main()