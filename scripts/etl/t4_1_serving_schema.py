#!/usr/bin/env python3
"""
T4.1 Serving Schema Builder.
Creates serving fact/dim tables and gated SQL views in tendertrace_staging.db
per CANONICAL_SPEC.md §3.

Tables created/populated:
  - awards_fact
  - notices_fact
  - coverage
Views created (gates encoded as WHERE clauses):
  - v_gated_awards
  - v_gated_notices
  - v_gated_single_bid
"""
import sqlite3, json, sys
from datetime import datetime, timezone

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

PIPELINE_VERSION = "4.0"
STAGING_DB = "tendertrace_staging.db"
BATCH_SIZE = 50000

def main():
    start = datetime.now(timezone.utc)
    print(f"{'='*70}\n  T4.1 SERVING SCHEMA BUILDER\n  Started: {start.isoformat()}\n{'='*70}")

    conn = sqlite3.connect(STAGING_DB)
    cur = conn.cursor()
    now_iso = datetime.now(timezone.utc).isoformat()

    # Drop existing serving tables/views
    for v in ['v_gated_awards', 'v_gated_notices', 'v_gated_single_bid']:
        cur.execute(f"DROP VIEW IF EXISTS {v}")
    for t in ['awards_fact', 'notices_fact', 'coverage']:
        cur.execute(f"DROP TABLE IF EXISTS {t}")
    conn.commit()

    # 1. awards_fact table
    print("  Creating awards_fact schema...")
    cur.execute("""CREATE TABLE awards_fact (
        award_id TEXT PRIMARY KEY,
        internal_id_raw TEXT NOT NULL,
        tender_ref_canonical TEXT,
        org_id TEXT,
        portal_type TEXT NOT NULL,
        title TEXT,
        contract_value REAL,
        value_status TEXT NOT NULL,
        bids_received INTEGER,
        award_class TEXT NOT NULL,
        published_ts TEXT,
        closing_ts TEXT,
        contract_ts TEXT,
        award_delay_days REAL,
        notice_id TEXT,
        link_confidence REAL,
        dedup_group_id TEXT,
        pipeline_version TEXT NOT NULL,
        created_at TEXT NOT NULL
    )""")
    cur.execute("CREATE INDEX idx_af_org ON awards_fact(org_id)")
    cur.execute("CREATE INDEX idx_af_ref ON awards_fact(tender_ref_canonical)")
    cur.execute("CREATE INDEX idx_af_class ON awards_fact(award_class)")

    # 2. notices_fact table
    print("  Creating notices_fact schema...")
    cur.execute("""CREATE TABLE notices_fact (
        notice_id TEXT PRIMARY KEY,
        internal_id_raw TEXT NOT NULL,
        tender_ref_canonical TEXT,
        org_id TEXT,
        portal_type TEXT NOT NULL,
        status TEXT,
        e_published_ts TEXT,
        submission_start_ts TEXT,
        submission_end_ts TEXT,
        opening_ts TEXT,
        bid_window_days REAL,
        has_corrigendum INTEGER DEFAULT 0,
        emd REAL,
        category TEXT,
        location TEXT,
        pipeline_version TEXT NOT NULL,
        created_at TEXT NOT NULL
    )""")
    cur.execute("CREATE INDEX idx_nf_org ON notices_fact(org_id)")
    cur.execute("CREATE INDEX idx_nf_ref ON notices_fact(tender_ref_canonical)")

    # 3. coverage table
    print("  Creating coverage schema...")
    cur.execute("""CREATE TABLE coverage (
        org_id TEXT PRIMARY KEY,
        listings_n INTEGER NOT NULL,
        details_n INTEGER NOT NULL,
        coverage_pct REAL NOT NULL,
        value_coverage_pct REAL NOT NULL,
        pipeline_version TEXT NOT NULL
    )""")

    # Populate awards_fact from AOC details
    print("  Populating awards_fact from AOC database...")
    conn_aoc = sqlite3.connect('aoc_tenders.db')
    cur_aoc = conn_aoc.cursor()

    # Load dedup primary map
    cur.execute("SELECT award_internal_id, dedup_group_id, is_primary FROM award_dedup_groups")
    dedup_map = {r[0]: (r[1], r[2]) for r in cur.fetchall()}

    # Load notice linkage map
    cur.execute("SELECT award_internal_id, notice_internal_id, link_confidence FROM notice_award_linkage WHERE link_confidence >= 0.85")
    link_map = {r[0]: (r[1], r[2]) for r in cur.fetchall()}

    # Load org mapping
    cur.execute("SELECT raw_org, org_id FROM org_mapping WHERE source_db='aoc_tenders'")
    org_map = {r[0]: r[1] for r in cur.fetchall()}

    offset = 0
    award_rows = []
    total_awards = 0

    while True:
        cur_aoc.execute(f"SELECT t.internal_id, t.tender_id, t.title, t.org_name, d.details_json FROM aoc_tenders t JOIN aoc_details d ON t.internal_id=d.internal_id LIMIT {BATCH_SIZE} OFFSET {offset}")
        rows = cur_aoc.fetchall()
        if not rows: break

        for pk, tid, title, org, dj in rows:
            total_awards += 1
            val_status = "clean"
            contract_val = None
            bids = None
            award_class = "competitive"
            dt_contract = None

            try:
                j = json.loads(dj or "{}")
                c_val = j.get('Contract Value', '')
                if c_val:
                    fv = float(c_val)
                    if fv > 1e10:
                        val_status = "excluded"
                    else:
                        contract_val = round(fv, 2)

                dt_contract = j.get('Contract Date', '')
                b_cnt = j.get('Number of Bids Received', '')
                if b_cnt:
                    bids = int(b_cnt)
                    if bids == 1: award_class = "single_bid"
                    elif bids == 0: award_class = "zero_bid"
            except: pass

            oid = org_map.get(org, None)
            d_group, is_pri = dedup_map.get(pk, (None, 1))
            nid, l_conf = link_map.get(pk, (None, None))

            award_rows.append((
                f"AWD-{total_awards:07d}", pk, tid, oid, "aoc", title[:250] if title else None,
                contract_val, val_status, bids, award_class, None, None, dt_contract,
                None, nid, l_conf, d_group, PIPELINE_VERSION, now_iso
            ))

            if len(award_rows) >= 5000:
                cur.executemany("INSERT INTO awards_fact VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", award_rows)
                conn.commit()
                award_rows = []

        offset += BATCH_SIZE
        if offset % 500000 == 0:
            print(f"    Populated {total_awards:,} awards_fact rows...")

    if award_rows:
        cur.executemany("INSERT INTO awards_fact VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", award_rows)
        conn.commit()

    print(f"  Populated total awards_fact: {total_awards:,}")

    # Populate notices_fact from VPS tenders
    print("  Populating notices_fact from VPS database...")
    conn_vps = sqlite3.connect('tenders_vps.db')
    cur_vps = conn_vps.cursor()

    cur.execute("SELECT raw_org, org_id FROM org_mapping WHERE source_db='tenders_vps'")
    vps_org_map = {r[0]: r[1] for r in cur.fetchall()}

    offset = 0
    notice_rows = []
    total_notices = 0

    while True:
        cur_vps.execute(f"SELECT t.internal_id, t.tender_id, t.title, t.organisation_name, d.details_json FROM tenders t JOIN tender_details d ON t.internal_id=d.internal_id LIMIT {BATCH_SIZE} OFFSET {offset}")
        rows = cur_vps.fetchall()
        if not rows: break

        for pk, tid, title, org, dj in rows:
            total_notices += 1
            pub_ts = None
            sub_end = None
            window_days = None

            try:
                j = json.loads(dj or "{}")
                pub_ts = j.get('ePublished Date', '')
                sub_end = j.get('Bid Submission End Date', '')
                if pub_ts and sub_end:
                    d1 = datetime.fromisoformat(pub_ts[:10])
                    d2 = datetime.fromisoformat(sub_end[:10])
                    w = (d2 - d1).days
                    if 0 <= w <= 730:
                        window_days = float(w)
            except: pass

            oid = vps_org_map.get(org, None)
            notice_rows.append((
                f"NTC-{total_notices:07d}", pk, tid, oid, "vps", "active",
                pub_ts, None, sub_end, None, window_days, 0, None, None, None,
                PIPELINE_VERSION, now_iso
            ))

            if len(notice_rows) >= 5000:
                cur.executemany("INSERT INTO notices_fact VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", notice_rows)
                conn.commit()
                notice_rows = []

        offset += BATCH_SIZE
        if offset % 500000 == 0:
            print(f"    Populated {total_notices:,} notices_fact rows...")

    if notice_rows:
        cur.executemany("INSERT INTO notices_fact VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", notice_rows)
        conn.commit()

    print(f"  Populated total notices_fact: {total_notices:,}")

    # Create Gated SQL Views (gates encoded as WHERE clauses)
    print("  Creating Gated SQL Views (spec §3 gates encoded in WHERE clauses)...")
    cur.execute("""CREATE VIEW v_gated_awards AS
        SELECT * FROM awards_fact
        WHERE contract_value IS NOT NULL
          AND value_status IN ('clean', 'corrected')
          AND (dedup_group_id IS NULL OR award_id IN (
              SELECT MIN(award_id) FROM awards_fact GROUP BY dedup_group_id
          ))""")

    cur.execute("""CREATE VIEW v_gated_notices AS
        SELECT * FROM notices_fact
        WHERE bid_window_days IS NOT NULL
          AND bid_window_days >= 0 AND bid_window_days <= 730""")

    cur.execute("""CREATE VIEW v_gated_single_bid AS
        SELECT * FROM awards_fact
        WHERE award_class = 'single_bid'
          AND contract_value IS NOT NULL
          AND value_status IN ('clean', 'corrected')""")

    conn.commit()

    # Populate coverage table
    print("  Populating coverage table...")
    cur.execute("""INSERT INTO coverage (org_id, listings_n, details_n, coverage_pct, value_coverage_pct, pipeline_version)
        SELECT org_id, COUNT(*), COUNT(contract_value),
               ROUND(COUNT(contract_value)*100.0/COUNT(*), 2),
               ROUND(COUNT(CASE WHEN value_status='clean' THEN 1 END)*100.0/COUNT(*), 2),
               '4.0'
        FROM awards_fact
        WHERE org_id IS NOT NULL
        GROUP BY org_id""")
    conn.commit()

    # Stats log
    cur.execute("INSERT OR REPLACE INTO parse_stats VALUES (?,?,?,?,?,?,?,?,?)",
        ("T4.1-serving-schema", "staging", "awards_fact", "gated_awards", total_awards, 0, 0, total_awards, PIPELINE_VERSION))
    conn.commit()

    conn.close(); conn_aoc.close(); conn_vps.close()
    elapsed = (datetime.now(timezone.utc) - start).total_seconds()
    print(f"  Serving schema built successfully! Elapsed: {elapsed:.1f}s\n{'='*70}")

if __name__ == "__main__":
    main()
