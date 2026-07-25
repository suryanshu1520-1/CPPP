#!/usr/bin/env python3
"""
T2.2 — Vendor Resolution Pipeline (v2)
Normalize 385K distinct vendor names from T1.4 award_winners.
Block + norm cluster → canonical vendor.
Top 500 by occurrence count → vendor_review queue.
value_attributed is NULL (unsplittable per Decision #2), so rank by COUNT.
"""
import sqlite3, re, sys
from datetime import datetime, timezone
from collections import defaultdict

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

PIPELINE_VERSION = "1.0"
STAGING_DB = "tendertrace_staging.db"
TOP_REVIEW = 500

SUFFIX_RE = re.compile(r'\s+(LTD|LIMITED|PVT|PRIVATE|CORP|CORPORATION|INC|INCORPORATED|CO|LLP|LLC)[.\s]*$', re.I)
NOISE_RE = re.compile(r'\b(THE|AND|OF|FOR|IN)\b', re.I)
MULTISPACE_RE = re.compile(r'\s+')
NONALPHA_RE = re.compile(r'[^A-Z0-9\s./&-]')

def init_staging():
    conn = sqlite3.connect(STAGING_DB)
    cur = conn.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS vendor_canonical (
        vendor_id TEXT PRIMARY KEY, name TEXT NOT NULL,
        pipeline_version TEXT NOT NULL, created_at TEXT NOT NULL)""")
    cur.execute("""CREATE TABLE IF NOT EXISTS vendor_mapping (
        raw_vendor TEXT NOT NULL, source_db TEXT NOT NULL,
        vendor_id TEXT NOT NULL, method TEXT NOT NULL,
        pipeline_version TEXT NOT NULL, PRIMARY KEY (raw_vendor, source_db))""")
    cur.execute("""CREATE TABLE IF NOT EXISTS vendor_review (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        vendor_raw TEXT, vendor_norm TEXT, vendor_id TEXT,
        occurrences INTEGER, total_value REAL,
        suggestion TEXT, status TEXT DEFAULT 'pending', reviewed_at TEXT)""")
    conn.commit(); conn.close()

def normalize(raw, depth=0):
    if not raw or depth > 2: return ""
    n = raw.strip()
    n = re.sub(r'^["\'\(\)\[\]\s]+', '', n)
    n = re.sub(r'["\'\(\)\[\]\s]+$', '', n)
    n = n.upper()
    n = re.sub(r'^(M/S[.\s]*|M\s*/?\s*S\s*|MESSRS[.\s]*)', '', n).strip()
    if not n: return normalize(raw.strip(), depth + 1)
    n = re.sub(r'\.$', '', n)  # strip trailing dot
    n = NONALPHA_RE.sub(' ', n)
    return MULTISPACE_RE.sub(' ', n).strip()

def block_key(raw):
    n = normalize(raw)
    n = SUFFIX_RE.sub('', n)
    n = NOISE_RE.sub('', n)
    return MULTISPACE_RE.sub(' ', n).strip()

def main():
    start = datetime.now(timezone.utc)
    print(f"{'='*70}\n  T2.2 — VENDOR RESOLUTION v2\n  Started: {start.isoformat()}\n{'='*70}")
    init_staging()
    conn = sqlite3.connect(STAGING_DB)
    cur = conn.cursor()

    # Step 1: Get all distinct vendor_raw with counts
    cur.execute("SELECT vendor_raw, COUNT(*) FROM award_winners GROUP BY vendor_raw")
    vendors = [(r[0], r[1]) for r in cur.fetchall()]
    total = len(vendors)
    print(f"  Distinct vendor_raw: {total:,}")

    norms = {}
    blocks = defaultdict(list)
    for raw, cnt in vendors:
        n = normalize(raw)
        bk = block_key(raw)
        norms[raw] = n
        blocks[bk].append(raw)

    print(f"  Normalization forms: {len(set(norms.values())):,}")
    print(f"  Blocks: {len(blocks):,}")

    # Step 3: Canonical vendors from blocks
    vid = 0
    canonical = {}
    mapping = {}
    for bk, raws in sorted(blocks.items(), key=lambda x: -len(x[1])):
        seen = {}
        for raw in raws:
            n = norms[raw]
            if n in seen:
                mapping[raw] = seen[n]
            else:
                v = f"VENDOR-{vid:05d}"
                vid += 1
                seen[n] = v
                mapping[raw] = v
                canonical[v] = n if n else raw.strip()

    print(f"  Canonical: {len(canonical):,}")
    print(f"  Merged: {total - len(canonical):,}")

    # Write
    now = datetime.now(timezone.utc).isoformat()
    conn.executemany("INSERT OR REPLACE INTO vendor_canonical VALUES (?,?,?,?)",
        [(z, n, PIPELINE_VERSION, now) for z, n in canonical.items()])
    conn.executemany("INSERT OR REPLACE INTO vendor_mapping VALUES (?,?,?,?,?)",
        [(raw, 'staging', mapping[raw], 'normalized_block', PIPELINE_VERSION) for raw in mapping])
    conn.commit()

    # Top N by occurrence count
    print(f"\n  Review queue (top {TOP_REVIEW} by occurrence)...")
    vendor_counts = defaultdict(int)
    for raw, cnt in vendors:
        vendor_counts[mapping[raw]] += cnt

    top = sorted(vendor_counts.items(), key=lambda x: -x[1])[:TOP_REVIEW]
    reviews = []
    for v, cnt in top:
        raws_for_v = [raw for raw, vid in mapping.items() if vid == v]
        most_common_raw = max(raws_for_v, key=lambda r: dict(vendors).get(r, 0))
        n = canonical.get(v, '')
        reviews.append((most_common_raw, n, v, cnt, 0.0, 'review', 'pending', None))

    conn.executemany("INSERT INTO vendor_review (vendor_raw, vendor_norm, vendor_id, occurrences, total_value, suggestion, status, reviewed_at) VALUES (?,?,?,?,?,?,?,?)", reviews)
    conn.commit()

    # Stats
    print(f"  Review queue: {len(reviews)}")
    cur.execute("SELECT occurrences, vendor_raw FROM vendor_review ORDER BY occurrences DESC LIMIT 10")
    for r in cur.fetchall():
        print(f"    {r[0]:>8,}  {r[1][:50]}")
    print(f"\n  Canonical: {len(canonical):,}")
    print(f"  Mappings: {len(mapping):,}")
    conn.close()
    print(f"\n  Elapsed: {(datetime.now(timezone.utc)-start).total_seconds():.1f}s\n{'='*70}")

if __name__ == "__main__":
    main()