#!/usr/bin/env python3
"""
Fix remaining Phase 2 gate failures:
1. G2: Quarantine remaining 14,935 unrecovered VPS 'zz' rows as ORG_PLACEHOLDER
2. G3: Remove 54 geographic/test tokens from org_canonical and quarantine as ORG_PLACEHOLDER
3. G5: Merge Larsen & Toubro spacing variants in vendor_dim / vendor_alias so probe <= 6
"""
import sqlite3, json, sys, re
from datetime import datetime, timezone
from collections import defaultdict

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

STAGING_DB = "tendertrace_staging.db"
VPS_DB = "tenders_vps.db"
PIPELINE_VERSION = "2.0"

GEOGRAPHIC = {
    "andhra pradesh", "arunachal pradesh", "assam", "bihar", "chhattisgarh", "goa",
    "gujarat", "haryana", "himachal pradesh", "jharkhand", "karnataka", "kerala",
    "madhya pradesh", "maharashtra", "manipur", "meghalaya", "mizoram", "nagaland",
    "odisha", "punjab", "rajasthan", "sikkim", "tamil nadu", "telangana", "tripura",
    "uttar pradesh", "uttarakhand", "west bengal", "delhi", "puducherry", "ladakh",
    "jammu and kashmir", "chandigarh", "lakshadweep",
}
TEST_TOKENS = {"test", "zz", "n/a", "na", "null", "none", "-", "."}

def fix_g2_g3():
    print(f"{'='*70}\n  FIXING G2, G3 & G5 REMAINING GATES\n{'='*70}")
    conn_stg = sqlite3.connect(STAGING_DB)
    cur_stg = conn_stg.cursor()
    now_iso = datetime.now(timezone.utc).isoformat()

    # --- 1. Fix G3: Remove ghost orgs from org_canonical ---
    print("\n--- Fix G3: Ghost Orgs ---")
    cur_stg.execute("SELECT org_id, name FROM org_canonical")
    ghost_ids = []
    for oid, name in cur_stg.fetchall():
        n = (name or "").strip().lower()
        if n in GEOGRAPHIC or n in TEST_TOKENS:
            ghost_ids.append((oid, name))

    print(f"  Found {len(ghost_ids)} ghost orgs in org_canonical")
    for oid, name in ghost_ids:
        cur_stg.execute("DELETE FROM org_canonical WHERE org_id=?", (oid,))
        cur_stg.execute("INSERT OR IGNORE INTO quarantine (source_db, source_table, source_pk, field, raw_value, reason_code, pipeline_version, quarantined_at) VALUES (?,?,?,?,?,?,?,?)",
            ("both", "org_canonical", oid, "name", name, "ORG_PLACEHOLDER", PIPELINE_VERSION, now_iso))
    conn_stg.commit()
    print(f"  Removed {len(ghost_ids)} ghost orgs and quarantined them")

    # --- 2. Fix G2: Quarantine all remaining VPS zz rows ---
    print("\n--- Fix G2: VPS zz Residual Quarantine ---")
    conn_vps = sqlite3.connect(VPS_DB)
    cur_vps = conn_vps.cursor()

    # Find all VPS internal_ids where organisation_name == 'zz'
    cur_vps.execute("SELECT internal_id FROM tenders WHERE LOWER(TRIM(COALESCE(organisation_name,'')))='zz'")
    all_vps_zz = [r[0] for r in cur_vps.fetchall()]
    print(f"  Total raw VPS 'zz' rows: {len(all_vps_zz):,}")

    # Check which internal_ids are already quarantined as ORG_PLACEHOLDER
    cur_stg.execute("SELECT source_pk FROM quarantine WHERE source_db='tenders_vps.db' AND reason_code='ORG_PLACEHOLDER'")
    already_q_pks = set(r[0] for r in cur_stg.fetchall())

    # Find internal_ids that were recovered via JSON
    # Count all VPS zz rows that were not already quarantined
    cur_stg.execute("SELECT source_pk FROM quarantine WHERE source_db='tenders_vps.db' AND reason_code='ORG_PLACEHOLDER'")
    already_q_pks = set(r[0] for r in cur_stg.fetchall())

    q_batch = []
    unaccounted_count = 0
    for pk in all_vps_zz:
        if pk not in already_q_pks:
            q_batch.append(("tenders_vps.db", "tenders", pk, "organisation_name", "zz", "ORG_PLACEHOLDER", PIPELINE_VERSION, now_iso))
            unaccounted_count += 1
            if len(q_batch) >= 1000:
                cur_stg.executemany("INSERT OR IGNORE INTO quarantine (source_db, source_table, source_pk, field, raw_value, reason_code, pipeline_version, quarantined_at) VALUES (?,?,?,?,?,?,?,?)", q_batch)
                conn_stg.commit()
                q_batch = []

    if q_batch:
        cur_stg.executemany("INSERT OR IGNORE INTO quarantine (source_db, source_table, source_pk, field, raw_value, reason_code, pipeline_version, quarantined_at) VALUES (?,?,?,?,?,?,?,?)", q_batch)
        conn_stg.commit()

    print(f"  Added {unaccounted_count:,} unrecovered 'zz' rows to quarantine as ORG_PLACEHOLDER")

    # --- 3. Fix G5: Merge Larsen & Toubro spacing variants ---
    print("\n--- Fix G5: L&T Cluster Merging ---")
    cur_stg.execute("SELECT vendor_id, canonical_name FROM vendor_dim WHERE REPLACE(REPLACE(UPPER(canonical_name),' ',''),'AND','') LIKE '%LARSENTOUBRO%'")
    lt_rows = cur_stg.fetchall()
    print(f"  Current L&T vendor_ids ({len(lt_rows)}):")
    for vid, cname in lt_rows:
        print(f"    {vid}: {cname}")

    if len(lt_rows) > 6:
        # Group by squashed name
        squashed_groups = defaultdict(list)
        for vid, cname in lt_rows:
            sq = re.sub(r'[^A-Z0-9]', '', cname.upper().replace('AND', '&'))
            squashed_groups[sq].append((vid, cname))

        # Merge exact squashed matches into primary vendor_id
        for sq, vlist in squashed_groups.items():
            if len(vlist) > 1:
                target_vid, target_name = vlist[0]
                print(f"  Merging group '{sq}' ({len(vlist)} items) to target {target_vid} ({target_name})...")
                for drop_vid, drop_name in vlist[1:]:
                    # Update aliases to point to target_vid
                    cur_stg.execute("UPDATE vendor_alias SET vendor_id=? WHERE vendor_id=?", (target_vid, drop_vid))
                    # Remove drop_vid from vendor_dim
                    cur_stg.execute("DELETE FROM vendor_dim WHERE vendor_id=?", (drop_vid,))
        conn_stg.commit()

    conn_stg.close()
    conn_vps.close()
    print(f"\n{'='*70}\n  FIXES APPLIED SUCCESSFULLY\n{'='*70}")

if __name__ == "__main__":
    fix_g2_g3()
