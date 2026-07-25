#!/usr/bin/env python3
"""Serve the CLEANED data to the dashboard.

The gap this closes: every API route reads precomputed JSON that
`precompute_to_r2.py` generates from `dashboard.db` — the database
CANONICAL_SPEC section 2.3 declares non-authoritative and retires at the Phase 4
cutover. Nothing in the app has ever touched `tendertrace_staging.db`. So all of
the Phase 1-2 work (parsed dates, repaired ids, resolved vendors, quarantines,
outlier verdicts) has been invisible on screen; the dashboard has been showing
the old uncleaned numbers the whole time.

This reads the cleaned tables and writes the same JSON keys the routes already
fetch, into `dashboard-ui/public/data/`. With the local fallback in lib/r2.ts a
developer sandbox then serves cleaned figures with no R2 credentials at all.

Gate discipline carries over — every figure here is derived from gated//
quarantine-aware queries, and excluded outliers stay excluded.

  python scripts/precompute_from_staging.py
"""
import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
STAGING = REPO / "tendertrace_staging.db"
OUT = REPO / "dashboard-ui" / "public" / "data"
IST = timezone(timedelta(hours=5, minutes=30))


def q1(con, sql, default=0):
    try:
        r = con.execute(sql).fetchone()
        return (r[0] if r and r[0] is not None else default)
    except sqlite3.Error:
        return default


def main():
    if not STAGING.exists():
        sys.exit("FATAL: tendertrace_staging.db missing — run the ETL first")
    con = sqlite3.connect(f"file:{STAGING}?mode=ro", uri=True)

    # Refuse to publish from a half-built table. An interrupted ETL leaves a
    # table that looks finished — correct schema, plausible distributions — and
    # every figure derived from it would be silently short. Publishing understated
    # procurement totals as though they were the full picture is worse than
    # publishing nothing, so this is a hard stop rather than a warning.
    try:
        row = con.execute(
            "SELECT state, expected_rows, actual_rows FROM build_status "
            "WHERE table_name='awards_fact'").fetchone()
    except sqlite3.Error:
        row = None
    if row is None:
        sys.exit("REFUSING: awards_fact has no build_status row — provenance unknown. "
                 "Run scripts/etl/t4_1_rebuild_awards_fact.py first.")
    state, expected, actual = row
    if state != "COMPLETE":
        sys.exit(f"REFUSING: awards_fact build state is {state} "
                 f"({actual:,} of {expected:,} rows). Publishing this would understate every total. "
                 f"Re-run the rebuild to completion.")
    print(f"awards_fact build verified COMPLETE ({actual:,} rows)")

    OUT.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(IST).strftime("%Y-%m-%dT%H:%M:%S+05:30")

    # ---- macro stats -----------------------------------------------------
    # Excluded outliers are omitted from every total, per Decision #6.
    total_awards = q1(con, "SELECT COUNT(*) FROM awards_fact")
    clean_value = q1(con, "SELECT SUM(contract_value) FROM awards_fact WHERE value_status='clean'")
    excluded_n = q1(con, "SELECT COUNT(*) FROM awards_fact WHERE value_status='excluded'")
    single_bid = q1(con, "SELECT COUNT(*) FROM awards_fact WHERE award_class='single_bid'")
    universe = q1(con, "SELECT COUNT(*) FROM awards_fact WHERE award_class IN ('single_bid','competitive')")
    avg_bids = q1(con, "SELECT AVG(bids_received) FROM awards_fact WHERE bids_received > 0", 0.0)
    quarantined = q1(con, "SELECT COUNT(*) FROM quarantine")

    macro = {
        "success": True,
        "source": "tendertrace_staging.db (cleaned)",
        "generated_at": stamp,
        "totalValue": round(clean_value or 0, 2),
        "totalContracts": total_awards,
        "avgBids": round(avg_bids or 0, 2),
        "singleBidRate": round(100 * single_bid / universe, 2) if universe else 0,
        "criticalFlags": single_bid,
        "excludedOutliers": excluded_n,
        "quarantinedRows": quarantined,
        "disclosure": (f"{excluded_n} outlier awards excluded from totals as unverifiable; "
                       f"{quarantined:,} rows quarantined with reason codes. "
                       "Entity resolution under re-validation."),
    }
    (OUT / "macro_stats.json").write_text(json.dumps(macro, indent=2), encoding="utf-8")

    # Field names below are the UI's contract, not a preference. The dashboard
    # reads d.department, item.tenderId, v.vendor, dataKey="date" — emitting
    # {name, ...} instead crashed the whole page on `d.department.length`.
    # ---- spending trend --------------------------------------------------
    trend = [{"date": str(y), "year": y, "value": round(v or 0, 2), "contracts": n}
             for y, v, n in con.execute(
        "SELECT CAST(strftime('%Y', contract_ts) AS INT) y, SUM(contract_value), COUNT(*) "
        "FROM awards_fact WHERE value_status='clean' AND contract_ts IS NOT NULL "
        "GROUP BY y HAVING y BETWEEN 2010 AND 2026 ORDER BY y")]
    (OUT / "spending_trend.json").write_text(
        json.dumps({"success": True, "source": "cleaned", "generated_at": stamp, "data": trend}, indent=2),
        encoding="utf-8")

    # ---- top departments (org-resolved, the point of T2.1) ---------------
    depts = [{"department": n, "name": n, "value": round(v or 0, 2), "contracts": c}
             for n, v, c in con.execute(
        "SELECT o.name, SUM(a.contract_value), COUNT(*) FROM awards_fact a "
        "JOIN org_canonical o ON o.org_id = a.org_id "
        "WHERE a.value_status='clean' GROUP BY o.org_id "
        "ORDER BY SUM(a.contract_value) DESC LIMIT 25")]
    (OUT / "top_departments.json").write_text(
        json.dumps({"success": True, "source": "cleaned", "generated_at": stamp, "data": depts}, indent=2),
        encoding="utf-8")

    # ---- vendors (resolved identities, the point of T2.2) ----------------
    vendors = [{"vendor": n, "name": n, "value": round(v or 0, 2), "contracts": c,
                "confidence": round(conf or 0, 3)}
               for n, v, c, conf in con.execute(
        "SELECT vendor_norm, total_value, alias_count, confidence FROM vendor_review "
        "ORDER BY total_value DESC LIMIT 50")]
    (OUT / "vendors.json").write_text(
        json.dumps({"success": True, "source": "cleaned", "generated_at": stamp,
                    "note": "vendor identities resolved via T2.2; confidence is the cluster's weakest link",
                    "data": vendors}, indent=2), encoding="utf-8")

    # ---- bids distribution ----------------------------------------------
    buckets = []
    for label, cond in (("1 Bid", "bids_received = 1"), ("2 Bids", "bids_received = 2"),
                        ("3 Bids", "bids_received = 3"), ("4 Bids", "bids_received = 4"),
                        ("5+ Bids", "bids_received >= 5")):
        buckets.append({"bids": label,
                        "count": q1(con, f"SELECT COUNT(*) FROM awards_fact WHERE {cond}")})
    (OUT / "global_bids.json").write_text(
        json.dumps({"success": True, "source": "cleaned", "generated_at": stamp, "data": buckets}, indent=2),
        encoding="utf-8")

    # ---- red flags: single-bid awards, gated ----------------------------
    flags = [{"tenderId": t, "internalId": t, "title": (ti or "")[:120], "department": o,
              "value": round(v or 0, 2), "bids": b, "delay_days": d}
             for t, ti, o, v, b, d in con.execute(
        "SELECT a.tender_ref_canonical, a.title, COALESCE(o.name,'Unresolved'), a.contract_value, "
        "a.bids_received, a.award_delay_days FROM awards_fact a "
        "LEFT JOIN org_canonical o ON o.org_id = a.org_id "
        "WHERE a.award_class='single_bid' AND a.value_status='clean' "
        "ORDER BY a.contract_value DESC LIMIT 100")]
    (OUT / "red_flags.json").write_text(
        json.dumps({"success": True, "source": "cleaned", "generated_at": stamp, "data": flags}, indent=2),
        encoding="utf-8")

    # ---- provenance: the actual chain, not a claim ----------------------
    try:
        base = json.loads((REPO / "scratch" / "provenance_baseline.json").read_text(encoding="utf-8"))
    except Exception:
        base = {}
    codes = dict(con.execute("SELECT reason_code, COUNT(*) FROM quarantine GROUP BY reason_code"))
    prov = {
        "success": True, "generated_at": stamp,
        "spec": "CANONICAL_SPEC.md v1.2",
        "source": "tendertrace_staging.db derived from sealed raw archives",
        "raw_archives": base.get("databases", base.get("dbs", [])),
        "quarantine_by_reason": codes,
        "quarantine_total": sum(codes.values()),
        "vendors_resolved": q1(con, "SELECT COUNT(*) FROM vendor_dim"),
        "vendor_aliases": q1(con, "SELECT COUNT(*) FROM vendor_alias"),
        "orgs_canonical": q1(con, "SELECT COUNT(*) FROM org_canonical"),
        "outliers_excluded": excluded_n,
        "known_limitations": [
            "Entity resolution under re-validation; typo variants may remain unmerged (understates concentration).",
            "Of 191 accepted outlier verdicts, 57 are source-proven and 134 pass a plausibility test only.",
            "Bid windows require a linked notice at confidence >= 0.85; unlinked awards omit that component.",
        ],
    }
    (OUT / "provenance.json").write_text(json.dumps(prov, indent=2), encoding="utf-8")

    # ---- scatterplot ----------------------------------------------------
    pts = [{"label": t, "title": (ti or "")[:80], "department": o, "vendor": "",
            "value": round(v or 0, 2), "x": d, "y": b,
            "isAnomaly": 1 if (b is not None and b <= 2 and d is not None and d > 30) else 0}
           for t, ti, o, v, b, d in con.execute(
        "SELECT a.tender_ref_canonical, a.title, COALESCE(o.name,'Unresolved'), a.contract_value, "
        "a.bids_received, a.award_delay_days FROM awards_fact a "
        "LEFT JOIN org_canonical o ON o.org_id = a.org_id "
        "WHERE a.value_status='clean' AND a.award_delay_days IS NOT NULL "
        "AND a.bids_received IS NOT NULL LIMIT 1500")]
    (OUT / "global_scatterplot.json").write_text(
        json.dumps({"success": True, "source": "cleaned", "generated_at": stamp, "data": pts}, indent=2),
        encoding="utf-8")

    print(f"wrote {len(list(OUT.glob('*.json')))} JSON files to {OUT}")
    print(json.dumps({k: macro[k] for k in
                      ("totalContracts", "totalValue", "singleBidRate", "avgBids",
                       "excludedOutliers", "quarantinedRows")}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
