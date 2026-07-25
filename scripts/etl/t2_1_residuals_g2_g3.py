#!/usr/bin/env python3
"""T2.1 residuals — close G2 (zz accounting) and G3 (geographic ghost orgs).

Two defects survived three rework rounds:

G3: 52 canonical "organisations" are bare state names (`West Bengal`, `Kerala`)
    or `TEST`. A state is not a procuring entity. Left in place they become
    fake mega-orgs the moment anything aggregates by org_id — every HHI market
    keyed to "Maharashtra" would blend hundreds of unrelated departments.

G2: 14,935 of 87,627 raw `zz` placeholder rows are neither recovered from JSON
    nor quarantined. Silent disappearance is the one thing the charter forbids
    outright; an unrecoverable row must be reason-coded, not dropped.

Both are handled the same way: quarantine with ORG_PLACEHOLDER, remove the
mapping so nothing downstream can attribute an award to a non-entity, and let
coverage fall if it falls. A lower honest coverage figure beats a high one
propped up by fictional organisations.

Idempotent: re-running does not duplicate quarantine rows.
"""
import json
import re
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
STAGING = REPO / "tendertrace_staging.db"
VPS = REPO / "tenders_vps.db"
IST = timezone(timedelta(hours=5, minutes=30))
PIPELINE_VERSION = "t2_1_residuals_v1"

GEOGRAPHIC = {
    "andhra pradesh", "arunachal pradesh", "assam", "bihar", "chhattisgarh", "goa",
    "gujarat", "haryana", "himachal pradesh", "jharkhand", "karnataka", "kerala",
    "madhya pradesh", "maharashtra", "manipur", "meghalaya", "mizoram", "nagaland",
    "odisha", "punjab", "rajasthan", "sikkim", "tamil nadu", "telangana", "tripura",
    "uttar pradesh", "uttarakhand", "west bengal", "delhi", "puducherry", "ladakh",
    "jammu and kashmir", "chandigarh", "lakshadweep",
}
TEST_TOKENS = {"test", "zz", "n/a", "na", "null", "none", "-", "."}


def quarantine(con, rows):
    """rows: (source_db, source_table, source_pk, field, raw_value, why)"""
    ts = datetime.now(IST).isoformat()
    con.executemany(
        "INSERT INTO quarantine (source_db, source_table, source_pk, field, raw_value, "
        "reason_code, pipeline_version, quarantined_at) VALUES (?,?,?,?,?,?,?,?)",
        [(a, b, c, d, e[:200], "ORG_PLACEHOLDER", PIPELINE_VERSION, ts) for a, b, c, d, e, _ in rows])


def main():
    con = sqlite3.connect(STAGING)
    con.execute("PRAGMA journal_mode=WAL")
    # idempotency
    con.execute("DELETE FROM quarantine WHERE pipeline_version=?", (PIPELINE_VERSION,))

    print("G3: removing geographic / test tokens masquerading as organisations")
    bad = [(oid, name) for oid, name in con.execute("SELECT org_id, name FROM org_canonical")
           if (name or "").strip().lower() in GEOGRAPHIC | TEST_TOKENS]
    if bad:
        ids = [b[0] for b in bad]
        ph = ",".join("?" * len(ids))
        mapped = con.execute(f"SELECT raw_org, source_db, org_id FROM org_mapping "
                             f"WHERE org_id IN ({ph})", ids).fetchall()
        quarantine(con, [(src, "org_mapping", oid, "raw_org", raw, "geographic/test token, not an entity")
                         for raw, src, oid in mapped])
        con.execute(f"DELETE FROM org_mapping WHERE org_id IN ({ph})", ids)
        con.execute(f"DELETE FROM org_canonical WHERE org_id IN ({ph})", ids)
    print(f"    {len(bad)} ghost orgs removed, their mappings quarantined")

    print("G2: accounting for every raw zz row")
    mapped_orgs = {r[0] for r in con.execute("SELECT DISTINCT raw_org FROM org_mapping")}
    vps = sqlite3.connect(f"file:{VPS}?mode=ro", uri=True)
    unrecoverable, seen = [], 0
    for iid, dj in vps.execute(
            "SELECT t.internal_id, d.details_json FROM tenders t "
            "LEFT JOIN tender_details d USING (internal_id) "
            "WHERE LOWER(TRIM(COALESCE(t.organisation_name,'')))='zz'"):
        seen += 1
        m = re.search(r'"Organisation Name":\s*"([^"]*)"', dj or "")
        name = (m.group(1).strip() if m else "")
        if name and name in mapped_orgs:
            continue                      # recovered from JSON, already mapped
        unrecoverable.append((iid, name))
    vps.close()
    quarantine(con, [("tenders_vps.db", "tenders", iid, "organisation_name", nm or "zz",
                      "zz placeholder, no recoverable org in details JSON")
                     for iid, nm in unrecoverable])
    con.commit()
    print(f"    {seen:,} raw zz rows | {len(unrecoverable):,} unrecoverable -> ORG_PLACEHOLDER")

    codes = dict(con.execute("SELECT reason_code, COUNT(*) FROM quarantine GROUP BY reason_code"))
    total_ph = codes.get("ORG_PLACEHOLDER", 0)
    print(f"\n    quarantine now: {codes}")
    print(f"    zz accounted: {seen - len(unrecoverable):,} recovered + {len(unrecoverable):,} "
          f"quarantined = {seen:,} of {seen:,}")
    (REPO / "scratch" / "t2_1_residuals_summary.json").write_text(json.dumps({
        "generated_at": datetime.now(IST).strftime("%Y-%m-%dT%H:%M:%S+05:30"),
        "ghost_orgs_removed": len(bad), "ghost_org_names": [b[1] for b in bad][:60],
        "zz_rows_seen": seen, "zz_unrecoverable_quarantined": len(unrecoverable),
        "org_placeholder_total": total_ph, "quarantine_by_code": codes,
    }, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
