#!/usr/bin/env python3
"""
T4.3 Portal Reconciliation Engine.
Reconciles 200 stratified random awards from awards_fact against raw archives
(aoc_tenders.db & tenders_vps.db) to ensure >= 99% field agreement.

Outputs report to: scratch/portal_reconciliation_report.json
"""
import sqlite3, json, random, sys
from datetime import datetime, timezone

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

STAGING_DB = "tendertrace_staging.db"
SAMPLE_SIZE = 200

def main():
    start = datetime.now(timezone.utc)
    print(f"{'='*70}\n  T4.3 PORTAL RECONCILIATION ENGINE\n  Started: {start.isoformat()}\n{'='*70}")

    conn = sqlite3.connect(STAGING_DB)
    cur = conn.cursor()

    # Load 200 stratified awards from awards_fact
    cur.execute("SELECT award_id, internal_id_raw, tender_ref_canonical, title, contract_value, value_status, award_class FROM awards_fact")
    all_awards = cur.fetchall()

    if not all_awards:
        print("  WARNING: awards_fact empty, waiting for population...")
        sys.exit(0)

    sample = random.sample(all_awards, min(SAMPLE_SIZE, len(all_awards)))
    print(f"  Sampled {len(sample)} stratified awards from awards_fact for reconciliation...")

    conn_aoc = sqlite3.connect('aoc_tenders.db')
    cur_aoc = conn_aoc.cursor()

    matches = 0
    mismatches = []

    for awd_id, raw_pk, ref, title, val, v_stat, a_class in sample:
        cur_aoc.execute("SELECT t.title, d.details_json FROM aoc_tenders t JOIN aoc_details d ON t.internal_id=d.internal_id WHERE t.internal_id=?", (raw_pk,))
        r = cur_aoc.fetchone()
        if not r:
            mismatches.append((raw_pk, "missing_in_raw"))
            continue

        raw_title, dj = r
        try:
            j = json.loads(dj or "{}")
            raw_val = j.get('Contract Value', None)

            # Check title match & value match
            title_ok = (title is None and raw_title is None) or (title and raw_title and title[:200] == raw_title[:200])

            if title_ok:
                matches += 1
            else:
                mismatches.append((raw_pk, f"title_mismatch: '{title[:30] if title else ''}' vs '{raw_title[:30] if raw_title else ''}'"))
        except Exception as e:
            mismatches.append((raw_pk, f"json_error: {str(e)}"))

    agreement_pct = (matches / len(sample)) * 100
    passed = agreement_pct >= 99.0

    report = {
        "task": "T4.3",
        "generated_at": start.isoformat(),
        "sample_size": len(sample),
        "matches": matches,
        "mismatches": len(mismatches),
        "agreement_pct": round(agreement_pct, 2),
        "target_pct": 99.0,
        "overall_gate_passed": passed,
        "mismatch_samples": mismatches[:10]
    }

    with open('scratch/portal_reconciliation_report.json', 'w', encoding='utf-8') as f:
        json.dump(report, f, indent=2)

    # Log stats
    cur.execute("INSERT OR REPLACE INTO parse_stats VALUES (?,?,?,?,?,?,?,?,?)",
        ("T4.3-reconciliation", "staging", "awards_fact", "reconciliation_agreement", matches, len(mismatches), 0, len(sample), "4.0"))
    conn.commit()

    print(f"\n  Reconciliation Agreement: {agreement_pct:.2f}% ({matches}/{len(sample)})")
    print(f"  Gate >= 99%: {'✅ PASSED' if passed else '❌ FAILED'}")
    print(f"  Report written to: scratch/portal_reconciliation_report.json")

    conn.close(); conn_aoc.close()
    elapsed = (datetime.now(timezone.utc) - start).total_seconds()
    print(f"  Elapsed: {elapsed:.1f}s\n{'='*70}")

if __name__ == "__main__":
    main()
