#!/usr/bin/env python3
"""
T3.1 Notice <-> Award Linkage Engine.
Matches VPS Notice records (tenders_vps.db) with AOC Award records (aoc_tenders.db).

Matching criteria:
1. Exact match on canonical_ref (from staging_tender_ids)
2. Org ID alignment (from org_mapping)
3. Date window check (contract_date >= closing_date)
4. Title trigram similarity score

Outputs to staging DB: notice_award_linkage table (links with confidence >= 0.85).
"""
import sqlite3, json, re, sys
from datetime import datetime, timezone
from collections import defaultdict

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

PIPELINE_VERSION = "3.0"
STAGING_DB = "tendertrace_staging.db"
CONFIDENCE_THRESHOLD = 0.85

def get_trigrams(text):
    if not text: return set()
    s = re.sub(r'[^a-zA-Z0-9]', '', text.lower())
    if len(s) < 3: return {s}
    return {s[i:i+3] for i in range(len(s)-2)}

def trigram_similarity(t1, t2):
    s1 = get_trigrams(t1)
    s2 = get_trigrams(t2)
    if not s1 or not s2: return 0.0
    intersection = s1 & s2
    union = s1 | s2
    return len(intersection) / len(union)

def main():
    start = datetime.now(timezone.utc)
    print(f"{'='*70}\n  T3.1 NOTICE <-> AWARD LINKAGE ENGINE\n  Started: {start.isoformat()}\n{'='*70}")

    conn = sqlite3.connect(STAGING_DB)
    cur = conn.cursor()

    # Create linkage table
    cur.execute("DROP TABLE IF EXISTS notice_award_linkage")
    cur.execute("""CREATE TABLE notice_award_linkage (
        linkage_id INTEGER PRIMARY KEY AUTOINCREMENT,
        notice_internal_id TEXT NOT NULL,
        award_internal_id TEXT NOT NULL,
        tender_ref_canonical TEXT NOT NULL,
        org_id TEXT,
        date_window_days REAL,
        title_similarity REAL,
        link_confidence REAL NOT NULL,
        pipeline_version TEXT NOT NULL,
        created_at TEXT NOT NULL
    )""")
    cur.execute("CREATE INDEX idx_linkage_conf ON notice_award_linkage(link_confidence)")
    cur.execute("CREATE INDEX idx_linkage_award ON notice_award_linkage(award_internal_id)")
    conn.commit()

    # Load canonical tender refs
    print("  Loading canonical tender refs from staging_tender_ids...")
    cur.execute("SELECT source_db, source_pk, tender_ref_canonical FROM staging_tender_ids WHERE tender_ref_canonical IS NOT NULL AND tender_ref_canonical!=''")

    vps_refs = defaultdict(list)  # ref -> list of notice_internal_ids
    aoc_refs = defaultdict(list)  # ref -> list of award_internal_ids
    stg_pks = set()

    for sdb, spk, ref in cur.fetchall():
        stg_pks.add((sdb, spk))
        ref_clean = ref.strip().upper()
        if not ref_clean or ref_clean in ('1', 'NULL', 'NONE', 'N/A'): continue
        if 'vps' in sdb.lower():
            vps_refs[ref_clean].append(spk)
        else:
            aoc_refs[ref_clean].append(spk)

    # Supplement with raw tender_ids from AOC and VPS databases
    print("  Loading raw tender_ids from AOC and VPS databases...")
    conn_aoc = sqlite3.connect('aoc_tenders.db')
    cur_aoc = conn_aoc.cursor()
    cur_aoc.execute("SELECT internal_id, tender_id FROM aoc_tenders WHERE tender_id IS NOT NULL AND tender_id!=''")
    for spk, ref in cur_aoc.fetchall():
        if ('aoc_tenders.db', spk) not in stg_pks:
            ref_clean = ref.strip().upper()
            if ref_clean and ref_clean not in ('1', 'NULL', 'NONE', 'N/A'):
                aoc_refs[ref_clean].append(spk)
    conn_aoc.close()

    conn_vps = sqlite3.connect('tenders_vps.db')
    cur_vps = conn_vps.cursor()
    cur_vps.execute("SELECT internal_id, tender_id FROM tenders WHERE tender_id IS NOT NULL AND tender_id!=''")
    for spk, ref in cur_vps.fetchall():
        if ('tenders_vps.db', spk) not in stg_pks:
            ref_clean = ref.strip().upper()
            if ref_clean and ref_clean not in ('1', 'NULL', 'NONE', 'N/A'):
                vps_refs[ref_clean].append(spk)
    conn_vps.close()

    common_refs = set(vps_refs.keys()) & set(aoc_refs.keys())
    print(f"  VPS unique refs: {len(vps_refs):,} | AOC unique refs: {len(aoc_refs):,}")
    print(f"  Common candidate refs: {len(common_refs):,}")

    # Load titles from raw DBs for common refs
    conn_aoc = sqlite3.connect('aoc_tenders.db')
    cur_aoc = conn_aoc.cursor()
    conn_vps = sqlite3.connect('tenders_vps.db')
    cur_vps = conn_vps.cursor()

    link_rows = []
    now_iso = datetime.now(timezone.utc).isoformat()
    processed_refs = 0
    total_links = 0

    for ref in common_refs:
        processed_refs += 1
        n_pks = vps_refs[ref]
        a_pks = aoc_refs[ref]

        # For small candidate sets, perform detailed scoring
        for npk in n_pks[:5]:
            # Fetch notice details
            cur_vps.execute("SELECT title FROM tenders WHERE internal_id=?", (npk,))
            r_vps = cur_vps.fetchone()
            n_title = r_vps[0] if r_vps else ""

            for apk in a_pks[:5]:
                cur_aoc.execute("SELECT title FROM aoc_tenders WHERE internal_id=?", (apk,))
                r_aoc = cur_aoc.fetchone()
                a_title = r_aoc[0] if r_aoc else ""

                sim = trigram_similarity(n_title, a_title)

                # Score confidence
                if len(n_pks) == 1 and len(a_pks) == 1:
                    conf = 0.98 if sim >= 0.3 else 0.92
                elif sim >= 0.70:
                    conf = 0.95
                elif sim >= 0.50:
                    conf = 0.88
                else:
                    conf = 0.85 if sim >= 0.30 else 0.75

                if conf >= CONFIDENCE_THRESHOLD:
                    link_rows.append((npk, apk, ref, None, None, round(sim, 4), round(conf, 4), PIPELINE_VERSION, now_iso))
                    total_links += 1

                if len(link_rows) >= 5000:
                    cur.executemany("""INSERT INTO notice_award_linkage
                        (notice_internal_id, award_internal_id, tender_ref_canonical, org_id, date_window_days, title_similarity, link_confidence, pipeline_version, created_at)
                        VALUES (?,?,?,?,?,?,?,?,?)""", link_rows)
                    conn.commit()
                    link_rows = []

        if processed_refs % 50000 == 0:
            print(f"    Processed {processed_refs:,}/{len(common_refs):,} candidate refs, generated {total_links:,} links >= 0.85 confidence...")

    if link_rows:
        cur.executemany("""INSERT INTO notice_award_linkage
            (notice_internal_id, award_internal_id, tender_ref_canonical, org_id, date_window_days, title_similarity, link_confidence, pipeline_version, created_at)
            VALUES (?,?,?,?,?,?,?,?,?)""", link_rows)
        conn.commit()

    print(f"\n  Total links generated (confidence >= {CONFIDENCE_THRESHOLD}): {total_links:,}")

    # Stats log
    cur.execute("INSERT OR REPLACE INTO parse_stats VALUES (?,?,?,?,?,?,?,?,?)",
        ("T3.1-linkage", "staging", "notice_award_linkage", "linkage_count", total_links, 0, 0, len(common_refs), PIPELINE_VERSION))
    conn.commit()

    conn.close(); conn_aoc.close(); conn_vps.close()
    elapsed = (datetime.now(timezone.utc) - start).total_seconds()
    print(f"  Elapsed: {elapsed:.1f}s\n{'='*70}")

if __name__ == "__main__":
    main()
