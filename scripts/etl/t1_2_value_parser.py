#!/usr/bin/env python3
"""
T1.2 — Value Parser + Policy (Lean Version)
Only quarantines + summary stats persisted. No per-row staging (disk-full fix).
Exception: value_review table (~503 rows, spec-mandated) — bounded, kept.

Parse Contract Value from AOC details JSON. Numeric cast, comma strip.
Rows >OUTLIER_THRESHOLD (₹1,000 Cr = 1e10) → value_review with drafted
verdicts (verified/corrected/excluded) per CANONICAL_SPEC §1 Decision #3.
Unparseable/negative → quarantine with reason codes.
Zero/empty → missing (per audit).

NOTE: previous version used OUTLIER_THRESHOLD=1e9 labeled "₹1,000 crore" —
wrong by 10x (1 crore = 1e7, so ₹1,000 Cr = 1e10). Fixed here.
"""
import sqlite3
import json
import re
import sys
import csv
import os
from datetime import datetime, timezone

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

PIPELINE_VERSION = "1.0"
STAGING_DB = "tendertrace_staging.db"
BATCH_SIZE = 50000
CRORE = 10_000_000  # 1e7
OUTLIER_THRESHOLD = 1_000 * CRORE      # ₹1,000 Cr = 1e10 → review queue
GARBAGE_THRESHOLD = 100_000 * CRORE    # ₹1 lakh Cr = 1e12 → draft verdict excluded
VALUE_REVIEW_CSV = "scratch/value_review.csv"

INFRA_KEYWORDS = ["highway", "expressway", "metro", "railway", "airport",
                  "port", "power", "bridge", "refinery", "pipeline", "dam"]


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
    cur.execute("""CREATE TABLE IF NOT EXISTS value_review (
        internal_id TEXT PRIMARY KEY,
        tender_id TEXT, tender_title TEXT, org_name TEXT,
        original_value REAL, verdict TEXT, corrected_value REAL,
        evidence_url TEXT, evidence_notes TEXT,
        reviewed_by TEXT, approved_at TEXT,
        pipeline_version TEXT NOT NULL)""")
    conn.commit()
    conn.close()


def parse_value(raw):
    """Returns (parsed_float, category, reason).
    category: clean | review | excluded | missing"""
    if raw is None or not str(raw).strip():
        return None, "missing", None
    cleaned = re.sub(r'[₹,\s]', '', str(raw).strip())
    cleaned = re.sub(r'^(?:Rs\.?|INR)', '', cleaned, flags=re.IGNORECASE)
    try:
        val = float(cleaned)
    except (ValueError, TypeError):
        return None, "excluded", "VALUE_UNPARSEABLE"
    if val < 0:
        return val, "excluded", "VALUE_NEGATIVE"
    if val == 0:
        return 0.0, "missing", None  # zero treated as missing per audit
    if val > OUTLIER_THRESHOLD:
        return val, "review", None
    return val, "clean", None


def scan_values():
    """Single keyset scan of aoc_details. Returns (stats, review_candidates)."""
    print("\n--- Scanning AOC Contract Values (aoc_details) ---")
    conn_raw = sqlite3.connect("aoc_tenders.db")
    conn_stg = sqlite3.connect(STAGING_DB)
    stats = {"clean": 0, "review": 0, "excluded": 0, "missing": 0, "json_err": 0, "total": 0}
    review = []   # (internal_id, value)
    q_batch = []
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
                stats["json_err"] += 1
                q_batch.append(("aoc_tenders.db", "aoc_details", pk, "details_json",
                                None, "JSON_UNPARSEABLE", PIPELINE_VERSION,
                                datetime.now(timezone.utc).isoformat()))
                continue
            raw_val = j.get("Contract Value", "")
            val, category, reason = parse_value(raw_val)
            stats[category] += 1
            if category == "excluded":
                q_batch.append(("aoc_tenders.db", "aoc_details", pk, "Contract Value",
                                str(raw_val), reason, PIPELINE_VERSION,
                                datetime.now(timezone.utc).isoformat()))
            elif category == "review":
                review.append((pk, val))
        if len(q_batch) >= 500:
            conn_stg.executemany(
                "INSERT INTO quarantine (source_db,source_table,source_pk,field,raw_value,reason_code,pipeline_version,quarantined_at) VALUES (?,?,?,?,?,?,?,?)", q_batch)
            conn_stg.commit()
            q_batch = []
        if stats["total"] % 500000 < BATCH_SIZE:
            print(f"  {stats['total']:,} rows... clean={stats['clean']:,} review={stats['review']:,} "
                  f"excluded={stats['excluded']:,} missing={stats['missing']:,}")
    if q_batch:
        conn_stg.executemany(
            "INSERT INTO quarantine (source_db,source_table,source_pk,field,raw_value,reason_code,pipeline_version,quarantined_at) VALUES (?,?,?,?,?,?,?,?)", q_batch)
    # parsed = clean + review (review rows have a numeric value pending human verdict)
    conn_stg.execute("INSERT OR REPLACE INTO parse_stats VALUES (?,?,?,?,?,?,?,?,?)",
        ("T1.2", "aoc_tenders.db", "aoc_details", "Contract Value",
         stats["clean"] + stats["review"], stats["excluded"] + stats["json_err"],
         stats["missing"], stats["total"], PIPELINE_VERSION))
    conn_stg.commit()
    conn_raw.close()
    conn_stg.close()
    print(f"  Scan done: {stats}")
    return stats, review


def fetch_review_metadata(review):
    """Chunked IN() lookups on aoc_tenders for the review candidates."""
    meta = {}
    conn = sqlite3.connect("aoc_tenders.db")
    ids = [pk for pk, _ in review]
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        ph = ",".join("?" * len(chunk))
        for pk, tid, title, org, url in conn.execute(
                f"SELECT internal_id, tender_id, title, org_name, detail_url "
                f"FROM aoc_tenders WHERE internal_id IN ({ph})", chunk):
            meta[pk] = (tid or "", (title or "")[:200], org or "", url or "")
    conn.close()
    return meta


def draft_verdicts(review, meta):
    """Draft verdicts per Decision #3: agent-drafted, human sign-off."""
    print(f"\n--- Drafting verdicts for {len(review)} outlier rows (>₹1,000 Cr) ---")
    rows = []
    for pk, val in sorted(review, key=lambda x: -x[1]):
        tid, title, org, url = meta.get(pk, ("", "", "", ""))
        title_l = title.lower()
        if val > GARBAGE_THRESHOLD:  # >₹1 lakh Cr — no single contract this big exists
            val_str = str(int(val))
            if "012345678" in val_str or "123456789" in val_str:
                verdict, corrected, notes = "excluded", None, \
                    f"Sequential digit pattern ({val_str[:20]}...). Data-entry garbage."
            else:
                verdict, corrected, notes = "excluded", None, \
                    f"₹{val/CRORE:,.0f} Cr exceeds any plausible single contract (>₹1 lakh Cr)."
        elif any(kw in title_l for kw in INFRA_KEYWORDS):
            verdict, corrected, notes = "verified", val, \
                f"₹{val/CRORE:,.0f} Cr plausible for mega infrastructure. Title keyword match."
        else:
            verdict, corrected, notes = "corrected", None, \
                f"₹{val/CRORE:,.0f} Cr needs manual check vs source URL. Title: '{title[:80]}'."
        rows.append({
            "internal_id": pk, "tender_id": tid, "tender_title": title, "org_name": org,
            "original_value": val, "verdict": verdict, "corrected_value": corrected,
            "evidence_url": url, "evidence_notes": notes,
            "reviewed_by": "fable-agent", "approved_at": ""})
    return rows


def persist_review(rows):
    conn = sqlite3.connect(STAGING_DB)
    conn.executemany(
        "INSERT OR REPLACE INTO value_review "
        "(internal_id, tender_id, tender_title, org_name, original_value, verdict, "
        "corrected_value, evidence_url, evidence_notes, reviewed_by, approved_at, pipeline_version) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        [(r["internal_id"], r["tender_id"], r["tender_title"], r["org_name"],
          r["original_value"], r["verdict"], r["corrected_value"], r["evidence_url"],
          r["evidence_notes"], r["reviewed_by"], r["approved_at"], PIPELINE_VERSION)
         for r in rows])
    conn.commit()
    conn.close()
    os.makedirs("scratch", exist_ok=True)
    with open(VALUE_REVIEW_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=[
            "internal_id", "tender_id", "tender_title", "org_name", "original_value",
            "verdict", "corrected_value", "evidence_url", "evidence_notes",
            "reviewed_by", "approved_at"])
        w.writeheader()
        w.writerows(rows)
    print(f"  Review persisted: value_review table + {VALUE_REVIEW_CSV} ({len(rows)} rows)")


def generate_report(stats):
    print(f"\n{'='*70}")
    print("  T1.2 VALUE PARSER — SUMMARY REPORT")
    print(f"{'='*70}")
    total = stats["total"]
    parsed = stats["clean"] + stats["review"]
    quarantined = stats["excluded"] + stats["json_err"]
    print(f"  Total rows:      {total:>12,}")
    print(f"  Clean:           {stats['clean']:>12,}")
    print(f"  Review (>₹1kCr): {stats['review']:>12,}")
    print(f"  Excluded (quar): {quarantined:>12,}")
    print(f"  Missing/zero:    {stats['missing']:>12,}")
    present = total - stats["missing"]
    rate = ((parsed + quarantined) / present * 100) if present else 0
    print(f"  Parsed-or-quarantined (of present): {rate:.4f}%")
    conn = sqlite3.connect(STAGING_DB)
    print("\n  Drafted verdicts:")
    for v, c in conn.execute("SELECT verdict, COUNT(*) FROM value_review GROUP BY verdict ORDER BY COUNT(*) DESC"):
        print(f"    {v:12s}: {c:>6,}")
    conn.close()


def main():
    start = datetime.now(timezone.utc)
    print(f"{'='*70}")
    print(f"  T1.2 — VALUE PARSER + POLICY (LEAN)")
    print(f"  Started: {start.isoformat()}")
    print(f"{'='*70}")
    init_staging()
    stats, review = scan_values()
    meta = fetch_review_metadata(review)
    rows = draft_verdicts(review, meta)
    persist_review(rows)
    generate_report(stats)
    print(f"\n  Elapsed: {(datetime.now(timezone.utc) - start).total_seconds():.1f}s")
    print(f"{'='*70}")


if __name__ == "__main__":
    main()
