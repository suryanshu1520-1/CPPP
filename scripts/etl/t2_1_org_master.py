#!/usr/bin/env python3
"""
T2.1 — Org Master Extraction (v2)
Strategy:
- AOC: org_name is already canonical. State names (West Bengal, etc.) ARE the org.
  JSON sub-orgs (8,912 per Andhra) are departments within the state — not separate orgs.
  Map all 10,437 AOC org_names directly to canonical orgs.
- VPS: organisation_name is already canonical for 2,295 orgs.
  Recover 87,627 'zz' rows from JSON Organisation Name.
"""
import sqlite3, json, re, sys
from datetime import datetime, timezone
from collections import defaultdict

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

PIPELINE_VERSION = "1.0"
STAGING_DB = "tendertrace_staging.db"
BATCH_SIZE = 50000

ORG_TYPE_MAP = {
    'state government': 'state_govt', 'state govt.': 'state_govt',
    'central government': 'central_govt', 'central govt.': 'central_govt',
    'central govt. ministry/department': 'central_govt', 'central govt ministry/department': 'central_govt',
    'public sector undertakings': 'psu', 'public sector undertaking': 'psu',
    'psu': 'psu', 'state psu': 'psu',
    'local self government': 'local_govt', 'local body': 'local_govt',
    'autonomous body': 'autonomous', 'autonomous': 'autonomous',
    'others': 'other', 'other': 'other',
}

def classify_org_type(t):
    if not t: return 'unknown'
    return ORG_TYPE_MAP.get(t.strip().lower(), 'other')

def init_staging():
    conn = sqlite3.connect(STAGING_DB)
    cur = conn.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS org_canonical (
        org_id TEXT PRIMARY KEY, name TEXT NOT NULL, org_type TEXT DEFAULT 'unknown',
        region TEXT, parent_org_id TEXT, source TEXT NOT NULL,
        pipeline_version TEXT NOT NULL, created_at TEXT NOT NULL)""")
    cur.execute("""CREATE TABLE IF NOT EXISTS org_mapping (
        raw_org TEXT NOT NULL, source_db TEXT NOT NULL,
        org_id TEXT NOT NULL, method TEXT NOT NULL, pipeline_version TEXT NOT NULL,
        PRIMARY KEY (raw_org, source_db))""")
    cur.execute("""CREATE TABLE IF NOT EXISTS quarantine (
        id INTEGER PRIMARY KEY AUTOINCREMENT, source_db TEXT, source_table TEXT,
        source_pk TEXT, field TEXT, raw_value TEXT, reason_code TEXT,
        pipeline_version TEXT, quarantined_at TEXT)""")
    cur.execute("""CREATE TABLE IF NOT EXISTS parse_stats (
        task TEXT, source_db TEXT, source_table TEXT, field TEXT,
        parsed INTEGER, quarantined INTEGER, missing INTEGER, total INTEGER,
        pipeline_version TEXT, PRIMARY KEY (task, source_db, source_table, field))""")
    conn.commit(); conn.close()

def process_aoc_orgs():
    """AOC: map all 10,437 org_names directly to canonical orgs."""
    print("\n--- AOC Org Master ---")
    conn_raw = sqlite3.connect('aoc_tenders.db')
    conn_stg = sqlite3.connect(STAGING_DB)
    cur = conn_raw.cursor()

    cur.execute("SELECT org_name, COUNT(*) FROM aoc_tenders GROUP BY org_name ORDER BY COUNT(*) DESC")
    org_counts = dict(cur.fetchall())
    print(f"  Distinct AOC org_names: {len(org_counts):,}")

    org_map = {}; org_canonical = {}
    for i, (org, cnt) in enumerate(sorted(org_counts.items(), key=lambda x: -x[1])):
        org_id = f"AOC-{i:05d}"
        org_map[org] = org_id
        org_canonical[org_id] = {'name': org.strip(), 'org_type': 'unknown', 'region': None, 'parent': None, 'source': 'aoc_tenders'}

    # Write
    conn_stg.executemany(
        "INSERT OR REPLACE INTO org_canonical VALUES (?,?,?,?,?,?,?,?)",
        [(z, v['name'], v['org_type'], v['region'], v['parent'], v['source'], PIPELINE_VERSION, datetime.now(timezone.utc).isoformat()) for z, v in org_canonical.items()])
    conn_stg.executemany(
        "INSERT OR REPLACE INTO org_mapping VALUES (?,?,?,?,?)",
        [(raw, 'aoc_tenders', oid, 'direct', PIPELINE_VERSION) for raw, oid in org_map.items()])
    conn_stg.execute("INSERT OR REPLACE INTO parse_stats VALUES (?,?,?,?,?,?,?,?,?)",
        ("T2.1", "aoc_tenders", "aoc_tenders", "org_name", len(org_map), 0, 0, len(org_counts), PIPELINE_VERSION))
    conn_stg.commit()
    print(f"  Canonical: {len(org_canonical):,}  Mappings: {len(org_map):,}")
    conn_raw.close(); conn_stg.close()
    return org_map, org_canonical

def process_vps_orgs(org_map, org_canonical):
    """VPS: map existing orgs + recover zz from JSON."""
    print("\n--- VPS Org Master ---")
    conn_raw = sqlite3.connect('tenders_vps.db')
    conn_stg = sqlite3.connect(STAGING_DB)
    cur = conn_raw.cursor()

    cur.execute("SELECT organisation_name, COUNT(*) FROM tenders GROUP BY organisation_name ORDER BY COUNT(*) DESC")
    org_counts = dict(cur.fetchall())
    zz_count = org_counts.get('zz', 0)
    print(f"  Distinct VPS org_names: {len(org_counts):,}  zz rows: {zz_count:,}")

    vps_map = {}; oid = len(org_canonical)

    # Non-zz orgs → direct mapping
    for org, cnt in sorted(org_counts.items(), key=lambda x: -x[1]):
        if org == 'zz': continue
        oid += 1; z = f"VPS-{oid:05d}"
        vps_map[org] = z
        org_canonical[z] = {'name': org.strip(), 'org_type': 'unknown', 'region': None, 'parent': None, 'source': 'tenders_vps'}

    # Recover zz rows from JSON — batched
    zz_rec = 0; zz_q = []; offset = 0
    print("  Recovering zz rows from JSON...")
    while True:
        cur.execute(f"SELECT t.internal_id, j.details_json FROM tenders t JOIN tender_details j ON t.internal_id = j.internal_id WHERE t.organisation_name='zz' LIMIT {BATCH_SIZE} OFFSET {offset}")
        rows = cur.fetchall()
        if not rows: break
        for pk, dj in rows:
            try:
                j = json.loads(dj); jo = j.get('Organisation Name', '').strip(); jt = j.get('Organisation Type', '')
                if jo:
                    # Check if this JSON org already mapped in VPS
                    norm = jo.upper().strip()
                    existing = next((oid for raw, oid in vps_map.items() if raw.upper().strip() == norm), None)
                    if existing:
                        vps_map[f"zz||{jo}"] = existing
                    else:
                        oid += 1; z = f"VPS-{oid:05d}"
                        vps_map[f"zz||{jo}"] = z
                        org_canonical[z] = {'name': jo, 'org_type': classify_org_type(jt), 'region': None, 'parent': None, 'source': 'tenders_vps'}
                    zz_rec += 1
                else:
                    zz_q.append(('tenders_vps.db', 'tenders', pk, 'organisation_name', 'zz', 'ORG_UNRECOVERABLE', PIPELINE_VERSION, datetime.now(timezone.utc).isoformat()))
            except:
                zz_q.append(('tenders_vps.db', 'tenders', pk, 'organisation_name', 'zz', 'JSON_PARSE_FAIL', PIPELINE_VERSION, datetime.now(timezone.utc).isoformat()))
        offset += BATCH_SIZE

    if zz_q:
        conn_stg.executemany("INSERT INTO quarantine VALUES (NULL,?,?,?,?,?,?,?,?)", zz_q)

    # Write VPS orgs
    for z, v in org_canonical.items():
        if z.startswith('VPS-'):
            conn_stg.execute("INSERT OR REPLACE INTO org_canonical VALUES (?,?,?,?,?,?,?,?)",
                (z, v['name'], v['org_type'], v['region'], v['parent'], v['source'], PIPELINE_VERSION, datetime.now(timezone.utc).isoformat()))
    for raw, oid in vps_map.items():
        conn_stg.execute("INSERT OR REPLACE INTO org_mapping VALUES (?,?,?,?,?)",
            (raw, 'tenders_vps', oid, 'direct' if '||' not in raw else 'json_recovered', PIPELINE_VERSION))
    conn_stg.execute("INSERT OR REPLACE INTO parse_stats VALUES (?,?,?,?,?,?,?,?,?)",
        ("T2.1", "tenders_vps.db", "tenders", "organisation_name", len(vps_map), len(zz_q), 0, len(org_counts), PIPELINE_VERSION))
    conn_stg.commit()
    print(f"  zz recovered: {zz_rec:,}  quarantined: {len(zz_q):,}")
    conn_raw.close(); conn_stg.close()

def report():
    conn = sqlite3.connect(STAGING_DB)
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM org_canonical"); print(f"\n  Total canonical orgs: {cur.fetchone()[0]:,}")
    cur.execute("SELECT COUNT(*) FROM org_mapping"); print(f"  Total mappings: {cur.fetchone()[0]:,}")
    cur.execute("SELECT source, COUNT(*) FROM org_canonical GROUP BY source")
    for r in cur.fetchall(): print(f"    {r[0]}: {r[1]:,}")
    cur.execute("SELECT reason_code, COUNT(*) FROM quarantine WHERE source_db='tenders_vps.db' GROUP BY reason_code")
    for r in cur.fetchall(): print(f"  Q: {r[0]}: {r[1]}")
    conn.close()

def main():
    start = datetime.now(timezone.utc)
    print(f"{'='*70}\n  T2.1 — ORG MASTER EXTRACTION v2\n  Started: {start.isoformat()}\n{'='*70}")
    init_staging()
    org_map, org_canonical = process_aoc_orgs()
    process_vps_orgs(org_map, org_canonical)
    report()
    print(f"\n  Elapsed: {(datetime.now(timezone.utc)-start).total_seconds():.1f}s\n{'='*70}")

if __name__ == "__main__":
    main()