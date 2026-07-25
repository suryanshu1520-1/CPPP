#!/usr/bin/env python3
"""
Phase 1 Exit Gate — Parse Rate Report (Lean Version)
Reads parse_stats (lean pipeline output) — not per-row staging tables.

Gate per charter §5: >=99% parsed-or-quarantined per field, zero silent
coercion, reason-coded quarantine. In the lean pipeline every non-missing
value is parsed or quarantined by construction, so the gate check is:
  (parsed + quarantined + missing) == total  → nothing silently dropped
  parsed / (parsed + quarantined) reported as parse-success rate
  missing share reported honestly per field (coverage, not parse failure)
"""
import sqlite3
import json
import sys
import os
from datetime import datetime, timezone

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

STAGING_DB = "tendertrace_staging.db"
OUTPUT_FILE = "scratch/parse_rate_report.json"
GATE_THRESHOLD = 99.0


def main():
    print(f"{'='*70}")
    print("  PHASE 1 EXIT GATE — PARSE RATE REPORT")
    print(f"  Generated: {datetime.now(timezone.utc).isoformat()}")
    print(f"{'='*70}")

    conn = sqlite3.connect(STAGING_DB)
    cur = conn.cursor()
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "gate_threshold_pct": GATE_THRESHOLD,
        "gate_definition": ">=99% of non-missing values parsed-or-quarantined per field; "
                           "zero silent coercion (parsed+quarantined+missing == total); "
                           "all quarantines reason-coded",
        "tasks": {},
    }

    all_passed = True
    cur.execute("""SELECT task, source_db, source_table, field, parsed, quarantined, missing, total
                   FROM parse_stats ORDER BY task, source_db, source_table, field""")
    rows = cur.fetchall()
    if not rows:
        print("  ERROR: parse_stats empty — pipeline has not run.")
        sys.exit(1)

    current_task = None
    for task, sdb, stable, field, parsed, quarantined, missing, total in rows:
        if task != current_task:
            current_task = task
            print(f"\n--- {task} ---")
            report["tasks"].setdefault(task, {})
        present = total - missing
        accounted = parsed + quarantined + missing
        no_silent_loss = (accounted == total)
        poq_rate = (parsed + quarantined) / present * 100 if present > 0 else 100.0
        success_rate = parsed / (parsed + quarantined) * 100 if (parsed + quarantined) > 0 else 100.0
        missing_pct = missing / total * 100 if total > 0 else 0
        passed = no_silent_loss and poq_rate >= GATE_THRESHOLD
        all_passed = all_passed and passed
        key = f"{stable}.{field}"
        report["tasks"][task][key] = {
            "source_db": sdb, "total": total, "parsed": parsed,
            "quarantined": quarantined, "missing": missing,
            "parsed_or_quarantined_of_present_pct": round(poq_rate, 4),
            "parse_success_pct": round(success_rate, 4),
            "missing_pct": round(missing_pct, 2),
            "zero_silent_coercion": no_silent_loss,
            "gate_passed": passed,
        }
        flag = "PASS" if passed else "FAIL"
        warn = f"  [coverage warning: {missing_pct:.1f}% missing]" if missing_pct > 25 else ""
        print(f"  {key:55s}: {poq_rate:8.4f}% acct | {success_rate:8.4f}% ok | {flag}{warn}")

    # Quarantine reason codes
    print("\n--- Quarantine Summary ---")
    cur.execute("SELECT reason_code, COUNT(*) FROM quarantine GROUP BY reason_code ORDER BY COUNT(*) DESC")
    qsum = {}
    uncoded = 0
    for reason, count in cur.fetchall():
        qsum[reason or "(NULL)"] = count
        if not reason:
            uncoded = count
        print(f"  {(reason or '(NULL)'):30s}: {count:>10,}")
    report["quarantine_summary"] = qsum
    report["total_quarantined"] = sum(qsum.values())
    report["all_quarantines_reason_coded"] = (uncoded == 0)
    all_passed = all_passed and uncoded == 0

    # Value review queue (T1.2 Decision #3)
    cur.execute("SELECT verdict, COUNT(*) FROM value_review GROUP BY verdict")
    vr = {v: c for v, c in cur.fetchall()}
    if vr:
        report["value_review"] = {**vr, "total": sum(vr.values()),
                                  "human_signoff": "PENDING (approved_at empty until Suryanshu approves)"}
        print(f"\n  Value review queue: {sum(vr.values()):,} rows — verdicts {vr} (human sign-off pending)")

    # Multi-winner + rescrape context
    cur.execute("SELECT COUNT(*), COUNT(DISTINCT award_id) FROM award_winners")
    w, a = cur.fetchone()
    report["award_winners_persisted"] = {"multi_winner_rows": w, "multi_winner_awards": a,
                                         "note": "sole winners re-derived at Phase 4 (lean)"}
    try:
        cur.execute("SELECT queue, count FROM rescrape_summary")
        report["rescrape_queues"] = {q: c for q, c in cur.fetchall()}
    except sqlite3.OperationalError:
        report["rescrape_queues"] = {}

    report["overall_gate_passed"] = all_passed
    print(f"\n{'='*70}")
    print(f"  OVERALL GATE: {'PASSED' if all_passed else 'FAILED'}")
    print(f"  Total quarantined rows: {report['total_quarantined']:,}")
    print(f"  Zero silent coercion: {'YES' if all_passed else 'CHECK FIELD FLAGS'}")
    print(f"{'='*70}")

    os.makedirs("scratch", exist_ok=True)
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)
    print(f"\n  Report written: {OUTPUT_FILE}")
    conn.close()


if __name__ == "__main__":
    main()
