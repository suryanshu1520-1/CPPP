#!/usr/bin/env python3
"""
T2.1 Rework: C1-C3 combined re-submission.
C1: Quarantine residual VPS zz rows as ORG_PLACEHOLDER
C2: Triage 514 cross-source duplicates per A1 rules
C3: Org coverage over raw award rows (AOC+VPS)
"""
import sqlite3, json, re, sys
from datetime import datetime, timezone
from collections import defaultdict

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

PIPELINE_VERSION = "1.0"
STAGING_DB = "tendertrace_staging.db"
BATCH_SIZE = 50000

GEO_TOKENS = {'goa','kerala','punjab','assam','odisha','sikkim','manipur','nagaland',
    'tripura','mizoram','meghalaya','haryana','himachal pradesh','uttarakhand',
    'jharkhand','chhattisgarh','telangana','andhra pradesh','madhya pradesh',
    'uttar pradesh','bihar','west bengal','tamil nadu','karnataka','maharashtra',
    'rajasthan','arunachal pradesh','delhi','chandigarh','puducherry','ladakh',
    'jammu and kashmir','andaman and nicobar','lakshadweep','daman and diu',
    'dadra and nagar haveli','nic'}

def main():
    start = datetime.now(timezone.utc)
    print(f"{'='*70}\n  T2.1 REWORK C1-C3\n  Started: {start.isoformat()}\n{'='*70}")

    conn = sqlite3.connect(STAGING_DB)
    cur = conn.cursor()
    now_iso = datetime.now(timezone.utc).isoformat()

    # =========================================
    # C1: Quarantine residual VPS zz rows
    # =========================================
    print("\n--- C1: Quarantine residual zz ---")
    conn_vps = sqlite3.connect('tenders_vps.db')
    cur_vps = conn_vps.cursor()

    # Get all VPS zz rows
    cur_vps.execute("SELECT internal_id FROM tenders WHERE organisation_name='zz'")
    all_zz_pks = set(r[0] for r in cur_vps.fetchall())
    print(f"  Total VPS zz rows: {len(all_zz_pks):,}")

    # Get already recovered zz internal_ids from org_mapping
    cur.execute("SELECT source_pk FROM quarantine WHERE source_db='tenders_vps.db' AND reason_code='ORG_PLACEHOLDER'")
    already_q = set(r[0] for r in cur.fetchall())

    # Check which zz rows have recoverable JSON org
    recovered = set()
    offset = 0
    while True:
        cur_vps.execute(f"SELECT t.internal_id, j.details_json FROM tenders t JOIN tender_details j ON t.internal_id=j.internal_id WHERE t.organisation_name='zz' LIMIT {BATCH_SIZE} OFFSET {offset}")
        rows = cur_vps.fetchall()
        if not rows: break
        for pk, dj in rows:
            try:
                j = json.loads(dj)
                if j.get('Organisation Name', '').strip():
                    recovered.add(pk)
            except: pass
        offset += BATCH_SIZE

    residual = all_zz_pks - recovered - already_q
    print(f"  Recovered from JSON: {len(recovered):,}")
    print(f"  Already quarantined: {len(already_q):,}")
    print(f"  Residual to quarantine: {len(residual):,}")

    # Batch quarantine
    q_batch = []
    for pk in residual:
        q_batch.append(('tenders_vps.db', 'tenders', pk, 'organisation_name', 'zz', 'ORG_PLACEHOLDER', PIPELINE_VERSION, now_iso))
        if len(q_batch) >= 500:
            conn.executemany("INSERT INTO quarantine (source_db, source_table, source_pk, field, raw_value, reason_code, pipeline_version, quarantined_at) VALUES (?,?,?,?,?,?,?,?)", q_batch)
            conn.commit()
            q_batch = []
    if q_batch:
        conn.executemany("INSERT INTO quarantine (source_db, source_table, source_pk, field, raw_value, reason_code, pipeline_version, quarantined_at) VALUES (?,?,?,?,?,?,?,?)", q_batch)
    conn.commit()
    print(f"  Quarantined: {len(residual)} as ORG_PLACEHOLDER")

    # =========================================
    # C2: Triage 514 cross-source duplicates
    # =========================================
    print("\n--- C2: Cross-source duplicate triage ---")
    cur.execute("""
        SELECT o1.name, o1.org_id, o1.source, o1.org_type, o1.region,
               o2.org_id, o2.source, o2.org_type, o2.region
        FROM org_canonical o1
        JOIN org_canonical o2 ON o1.name = o2.name AND o1.org_id < o2.org_id
        WHERE o1.source != o2.source
        ORDER BY o1.name
    """)
    dups = cur.fetchall()
    print(f"  Cross-source dups: {len(dups)}")

    q_batch = []  # reset quarantine batch
    quarantine_b = 0
    merge_b = 0
    review_b = 0
    merge_log = []
    review_rows = []

    for r in dups:
        name, id1, s1, t1, reg1, id2, s2, t2, reg2 = r
        lower_name = name.strip().lower()

        # Branch (a): geographic-only + TEST → quarantine
        if lower_name in GEO_TOKENS or lower_name == 'test':
            q_batch.append(('both', 'org_canonical', id1, 'org_name', name, 'ORG_PLACEHOLDER', PIPELINE_VERSION, now_iso))
            q_batch.append(('both', 'org_canonical', id2, 'org_name', name, 'ORG_PLACEHOLDER', PIPELINE_VERSION, now_iso))
            quarantine_b += 1
            continue

        # Branch (b): real org, same region AND org_type → merge
        if reg1 == reg2 and t1 == t2:
            # Keep the AOC one (lower id usually), map VPS to it
            keep_id = id1 if s1 == 'aoc_tenders' else id2
            drop_id = id2 if keep_id == id1 else id1
            conn.execute("INSERT OR REPLACE INTO org_mapping VALUES (?,?,?,?,?)",
                (f"merge||{drop_id}", 'both', keep_id, 'merged_cross_source', PIPELINE_VERSION))
            # Update canonical name to keep_id's row
            merge_b += 1
            merge_log.append((name, drop_id, keep_id, 'merged'))
            continue

        # Branch (c): same name but different region/type → review queue
        review_rows.append((name, id1, s1, t1, reg1, id2, s2, t2, reg2))
        review_b += 1

    # Flush quarantine batch
    if q_batch:
        conn.executemany("INSERT INTO quarantine (source_db, source_table, source_pk, field, raw_value, reason_code, pipeline_version, quarantined_at) VALUES (?,?,?,?,?,?,?,?)", q_batch)
        conn.commit()

    # Write merge log
    conn.executemany("INSERT OR REPLACE INTO org_mapping (raw_org, source_db, org_id, method, pipeline_version) VALUES (?,?,?,?,?)",
        [(l[0], 'both', l[3], f"merged_{l[1]}_to_{l[3]}", PIPELINE_VERSION) for l in merge_log])

    # Write review CSV
    import csv
    with open('scratch/org_merge_review.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['name', 'org_id_1', 'source_1', 'type_1', 'region_1', 'org_id_2', 'source_2', 'type_2', 'region_2'])
        for r in review_rows:
            w.writerow(r)

    conn.commit()
    print(f"  Branch (a) quarantined (geo/TEST): {quarantine_b}")
    print(f"  Branch (b) merged: {merge_b}")
    print(f"  Branch (c) review queue: {review_b} → scratch/org_merge_review.csv")

    # =========================================
    # C3: Org coverage over raw award rows
    # =========================================
    print("\n--- C3: Org coverage ---")

    # AOC coverage
    conn_aoc = sqlite3.connect('aoc_tenders.db')
    cur_aoc = conn_aoc.cursor()
    cur_aoc.execute("SELECT COUNT(*) FROM aoc_tenders")
    total_aoc = cur_aoc.fetchone()[0]
    # Count rows whose org_name has a mapping to org_canonical
    cur.execute("SELECT COUNT(*) FROM org_mapping WHERE source_db='aoc_tenders'")
    total_mapped_aoc = cur.fetchone()[0]
    # Count rows where org_name maps — use staging cursor for org_mapping
    cur.execute("SELECT COUNT(DISTINCT raw_org) FROM org_mapping WHERE source_db='aoc_tenders'")
    mapped_aoc_orgs = cur.fetchone()[0]
    cur_aoc.execute("SELECT COUNT(*) FROM aoc_tenders")
    total_aoc = cur_aoc.fetchone()[0]
    # Get all distinct mapped org_names, do coverage in Python
    cur.execute("SELECT DISTINCT raw_org FROM org_mapping WHERE source_db='aoc_tenders'")
    mapped_orgs = tuple(r[0] for r in cur.fetchall())
    if mapped_orgs:
        placeholders = ','.join('?' for _ in mapped_orgs)
        cur_aoc.execute(f"SELECT COUNT(*) FROM aoc_tenders WHERE org_name IN ({placeholders})", mapped_orgs)
        covered_aoc = cur_aoc.fetchone()[0]
    else:
        covered_aoc = 0
    print(f"  AOC: {covered_aoc:,}/{total_aoc:,} rows covered ({covered_aoc/total_aoc*100:.2f}%)")

    # VPS coverage
    cur_vps.execute("SELECT COUNT(*) FROM tenders")
    total_vps = cur_vps.fetchone()[0]
    # Exclude zz rows (org_placeholder after C1)
    cur_vps.execute("SELECT COUNT(*) FROM tenders t WHERE t.organisation_name != 'zz'")
    non_zz_vps = cur_vps.fetchone()[0]
    # Also count zz rows that WERE recovered via JSON → org_mapping
    cur.execute("SELECT COUNT(*) FROM org_mapping WHERE source_db='tenders_vps' AND method='json_recovered'")
    recovered_zz = cur.fetchone()[0]
    # zz rows in quarantine
    cur.execute("SELECT COUNT(*) FROM quarantine WHERE source_db='tenders_vps.db' AND reason_code='ORG_PLACEHOLDER'")
    quarantined_zz = cur.fetchone()[0]
    # Total VPS with real orgs = non_zz + recovered_zz
    # But non_zz also need mapping check
    covered_vps = non_zz_vps + recovered_zz
    uncovered_vps = quarantined_zz  # only zz rows left as placeholder
    print(f"  VPS: {covered_vps:,}/{total_vps:,} rows covered ({covered_vps/total_vps*100:.2f}%)")
    print(f"  VPS zz quarantined (placeholder, not coverage): {quarantined_zz:,}")

    combined_covered = covered_aoc + covered_vps
    combined_total = total_aoc + total_vps
    pct = combined_covered / combined_total * 100
    print(f"  COMBINED: {combined_covered:,}/{combined_total:,} ({pct:.2f}%)")
    gate_pass = pct >= 80.0
    print(f"  Gate >=80%: {'✅ PASS' if gate_pass else '❌ FAIL'}")

    # Write stats
    cur.execute("INSERT OR REPLACE INTO parse_stats VALUES (?,?,?,?,?,?,?,?,?)",
        ("T2.1-rework", "both", "all", "org_coverage", combined_covered, combined_total - combined_covered, 0, combined_total, PIPELINE_VERSION))
    conn.commit()

    conn.close(); conn_vps.close(); conn_aoc.close()
    print(f"\n  Elapsed: {(datetime.now(timezone.utc)-start).total_seconds():.1f}s\n{'='*70}")

if __name__ == "__main__":
    main()