#!/usr/bin/env python3
"""
T2.2 Rebuild: C4-C8 combined (efficient O(n) clustering).
C4: Token-index clustering — O(n) single pass
C5: Spec §3 vendor_dim + vendor_alias with confidence
C6: Value-ranked top-500 from sole-winner set
C7: Re-split fused M/S names
C8: Truncation measurement
"""
import sqlite3, re, sys, json
from datetime import datetime, timezone
from collections import defaultdict

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

PIPELINE_VERSION = "2.0"
STAGING_DB = "tendertrace_staging.db"
BATCH_SIZE = 50000
TOP_REVIEW = 500

SUFFIX_RE = re.compile(r'\s+(LTD|LIMITED|PVT|PRIVATE|CORP|CORPORATION|INC|INCORPORATED|CO|LLP|LLC)[.\s]*$', re.I)
NOISE_RE = re.compile(r'\b(THE|AND|OF|FOR|IN)\b', re.I)
MULTISPACE_RE = re.compile(r'\s+')

def normalize(raw):
    if not raw: return ""
    n = raw.strip()
    n = re.sub(r'^["\'\(\)\[\]\s]+', '', n)
    n = re.sub(r'["\'\(\)\[\]\s]+$', '', n)
    n = n.upper()
    n = re.sub(r'^(M/S[.\s]*|M\s*/?\s*S\s*|MESSRS[.\s]*)', '', n).strip()
    if not n: return ""
    n = re.sub(r'\.$', '', n)
    n = re.sub(r'[^A-Z0-9\s/&-]', ' ', n)
    return MULTISPACE_RE.sub(' ', n).strip()

def block_key(raw):
    n = normalize(raw)
    n = SUFFIX_RE.sub('', n)
    n = NOISE_RE.sub('', n)
    return MULTISPACE_RE.sub(' ', n).strip()

def main():
    start = datetime.now(timezone.utc)
    print(f"{'='*70}\n  T2.2 REBUILD C4-C8 (O(n) clustering)\n  Started: {start.isoformat()}\n{'='*70}")
    conn = sqlite3.connect(STAGING_DB)
    cur = conn.cursor()
    now_iso = datetime.now(timezone.utc).isoformat()

    # Drop old tables
    for t in ['vendor_canonical','vendor_mapping','vendor_review','vendor_dim','vendor_alias']:
        cur.execute(f"DROP TABLE IF EXISTS [{t}]")
    conn.commit()

    # Create spec §3 schema
    cur.execute("""CREATE TABLE vendor_dim (
        vendor_id TEXT PRIMARY KEY, canonical_name TEXT NOT NULL,
        resolution_method TEXT NOT NULL, confidence REAL NOT NULL DEFAULT 0.0,
        manually_verified INTEGER DEFAULT 0,
        pipeline_version TEXT NOT NULL, created_at TEXT NOT NULL)""")
    cur.execute("""CREATE TABLE vendor_alias (
        alias_id INTEGER PRIMARY KEY AUTOINCREMENT,
        vendor_raw TEXT NOT NULL, vendor_id TEXT NOT NULL,
        method TEXT NOT NULL, confidence REAL NOT NULL DEFAULT 0.0,
        pipeline_version TEXT NOT NULL)""")
    cur.execute("""CREATE TABLE IF NOT EXISTS vendor_review (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        vendor_raw TEXT, vendor_norm TEXT, vendor_id TEXT,
        occurrences INTEGER, total_value REAL,
        suggestion TEXT, status TEXT DEFAULT 'pending', reviewed_at TEXT)""")
    conn.commit()

    # =========================================
    # C7: Re-split fused names
    # =========================================
    print("\n--- C7: Re-split fused names ---")
    cur.execute("SELECT vendor_raw, COUNT(*) FROM award_winners GROUP BY vendor_raw")
    all_vendors = [(r[0], r[1]) for r in cur.fetchall()]
    total = len(all_vendors)

    cleaned_map = {}
    fused_count = 0
    for raw, cnt in all_vendors:
        if ',' in raw or '|' in raw:
            parts = [p.strip() for p in re.split(r'[,|]+', raw) if len(p.strip()) > 3]
            if parts:
                cleaned_map[raw] = parts[0]
                fused_count += 1
            else:
                cleaned_map[raw] = raw
        else:
            cleaned_map[raw] = raw
    print(f"  Total: {total:,}  Fused: {fused_count:,}")

    # =========================================
    # C8: Truncation
    # =========================================
    print("\n--- C8: Truncation ---")
    length_dist = defaultdict(int)
    for raw, cnt in all_vendors:
        length_dist[len(raw)] += cnt
    print("  Top lengths:", [(l, c) for l, c in sorted(length_dist.items(), key=lambda x: -x[1])[:5]])

    # =========================================
    # C4: O(n) token-index clustering
    # =========================================
    print("\n--- C4: Token-index clustering ---")

    # Build: raw -> norm, block_key
    norms = {}
    blocks = defaultdict(list)
    for raw, cnt in all_vendors:
        clean = cleaned_map[raw]
        n = normalize(clean)
        bk = block_key(clean)
        norms[raw] = n
        blocks[bk].append((raw, n))

    print(f"  Norm forms: {len(set(norms.values())):,}  Blocks: {len(blocks):,}")

    # O(n) clustering: token -> vendor_id index
    token_index = defaultdict(set)
    vendor_dim = {}
    alias_rows = []
    vid = 0

    block_count = 0
    for bk, items in sorted(blocks.items(), key=lambda x: -len(x[1])):
        block_count += 1
        if block_count % 10000 == 0:
            print(f"    Processed {block_count}/{len(blocks)} blocks, {len(vendor_dim)} vendors...")
        items.sort(key=lambda x: -len(x[1]))
        for raw, n in items:
            if not n:
                continue
            tokens = set(n.split())
            # Find matching vendors via token index
            candidates = set()
            for t in tokens:
                candidates.update(token_index.get(t, set()))
            # Score candidates
            best_vid = None
            best_score = 0.0
            for cvid in candidates:
                cname = vendor_dim[cvid]['name']
                ctokens = set(cname.split())
                inter = tokens & ctokens
                union = tokens | ctokens
                jaccard = len(inter) / len(union) if union else 0.0
                containment = len(inter) / min(len(tokens), len(ctokens)) if tokens and ctokens else 0.0
                score = max(jaccard, containment * 0.8)
                if score >= 0.6 and score > best_score:
                    best_vid = cvid
                    best_score = score

            if best_vid:
                # Map to existing cluster
                alias_rows.append((raw, best_vid, 'cluster', round(best_score, 4)))
            else:
                # Create new vendor
                v_id = f"VD-{vid:05d}"
                vid += 1
                conf = 1.0 if normalize(raw).upper() == n else 0.95
                vendor_dim[v_id] = {'name': n, 'method': 'normalized', 'confidence': conf}
                alias_rows.append((raw, v_id, 'normalized', conf))
                # Index tokens
                for t in tokens:
                    token_index[t].add(v_id)

    # Dedup exact norm matches
    norm_to_vid = {}
    final_dim = {}
    final_aliases = []
    for raw, v_id, method, conf in alias_rows:
        n = norms.get(raw, '')
        if n in norm_to_vid:
            final_aliases.append((raw, norm_to_vid[n], 'deduped_norm', min(conf + 0.05, 1.0)))
        else:
            norm_to_vid[n] = v_id
            final_aliases.append((raw, v_id, method, conf))
            if v_id in vendor_dim:
                final_dim[v_id] = vendor_dim[v_id]

    print(f"  Vendor dims: {len(final_dim):,}  Aliases: {len(final_aliases):,}")
    compression = (total - len(final_dim)) / total * 100
    print(f"  Compression: {compression:.1f}%")

    # =========================================
    # C5: Write spec schema
    # =========================================
    print("\n--- C5: Writing spec schema ---")
    for v_id, info in final_dim.items():
        cur.execute("INSERT OR REPLACE INTO vendor_dim VALUES (?,?,?,?,?,?,?)",
            (v_id, info['name'][:200], info['method'], round(info['confidence'], 4), 0, PIPELINE_VERSION, now_iso))
    cur.executemany("INSERT INTO vendor_alias (vendor_raw, vendor_id, method, confidence, pipeline_version) VALUES (?,?,?,?,?)",
        [(raw, v_id, method, conf, PIPELINE_VERSION) for raw, v_id, method, conf in final_aliases])
    conn.commit()

    # =========================================
    # C6: Value-ranked top-500
    # =========================================
    print("\n--- C6: Value-ranked top-500 ---")
    sole_values = defaultdict(float)
    sole_counts = defaultdict(int)

    # AOC sole-winner values
    conn_aoc = sqlite3.connect('aoc_tenders.db')
    cur_aoc = conn_aoc.cursor()
    offset = 0
    sole_total = 0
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
                        sole_values[n] += v
                        sole_counts[n] += 1
                        sole_total += 1
            except: pass
        offset += BATCH_SIZE

    # VPS sole-winner values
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
                        sole_values[n] += v
                        sole_counts[n] += 1
                        sole_total += 1
            except: pass
        offset += BATCH_SIZE

    print(f"  Sole-winner awards: {sole_total:,}")

    # Build review queue
    top = sorted(sole_values.items(), key=lambda x: -x[1])[:TOP_REVIEW]
    reviews = []
    for n, val in top:
        cnt = sole_counts[n]
        v_id = norm_to_vid.get(n, 'UNMAPPED')
        raw_example = n
        for raw, vid, method, conf in final_aliases:
            if normalize(raw).upper() == n:
                raw_example = raw
                break
        reviews.append((raw_example, n, v_id, cnt, round(val, 2), 'review', 'pending', None))

    if reviews:
        cur.executemany("INSERT INTO vendor_review (vendor_raw, vendor_norm, vendor_id, occurrences, total_value, suggestion, status, reviewed_at) VALUES (?,?,?,?,?,?,?,?)", reviews)
    conn.commit()

    print(f"  Review queue: {len(reviews)}")
    for r in reviews[:5]:
        print(f"    ₹{r[4]:>15,.0f}  x{r[3]:>4}  {r[0][:50]}")

    # Stats
    cur.execute("INSERT OR REPLACE INTO parse_stats VALUES (?,?,?,?,?,?,?,?,?)",
        ("T2.2-rebuild", "staging", "vendor_dim", "clustering", len(final_dim), 0, 0, total, PIPELINE_VERSION))
    conn.commit()

    conn.close(); conn_aoc.close(); conn_vps.close()
    print(f"\n  Compression: {compression:.1f}%")
    print(f"  Elapsed: {(datetime.now(timezone.utc)-start).total_seconds():.1f}s\n{'='*70}")

if __name__ == "__main__":
    main()