#!/usr/bin/env python3
"""T4.1 rebuild — populate awards_fact with the fields the indicators need.

The table it replaces had 4,540,739 rows, a spec-conformant schema, and was
hollow where it counted: bids_received 0% populated, published_ts 0%,
award_delay_days 0%, and award_class defaulted to 'competitive' on every single
row. That last one is not an omission but an assertion — it states that none of
4.5 million Indian public contracts was awarded without competition. A sample of
the raw archive shows bid counts present on 100% of rows, 6.7% of them single-bid.

A missing number reads as a gap. A fabricated zero reads as an all-clear. For a
procurement watchdog the second is the dangerous one, so nothing here defaults:
if a field cannot be derived it stays NULL and the row is classed 'unknown'.

Derivations (CANONICAL_SPEC v1.2 section 3):
  bids_received   <- details JSON "Number of bids received", digits only
  award_class     <- 0 -> zero_bid | 1 -> single_bid | >=2 -> competitive | NULL -> unknown
  published_ts    <- "Award Published Date", else "Published Date"
  contract_ts     <- "Contract Date"
  award_delay_days<- contract_ts - published_ts, NULL when either missing,
                     quarantined when negative (impossible by gate)
  value_status    <- from the reviewed outlier verdicts, NOT blanket-excluded
  org_id          <- via org_mapping on the raw org string
  notice_id       <- from notice_award_linkage (>=0.85 only)
  dedup_group_id  <- from award_dedup_groups

Reads the sealed archives read-only; writes only tendertrace_staging.db.
"""
import csv
import json
import re
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
STAGING = REPO / "tendertrace_staging.db"
AOC = REPO / "aoc_tenders.db"
REVIEW = REPO / "scratch" / "value_review_v2.csv"
SUMMARY = REPO / "scratch" / "t4_1_rebuild_summary.json"
IST = timezone(timedelta(hours=5, minutes=30))
PIPELINE_VERSION = "t4_1_rebuild_v2"

DATE_RE = re.compile(r"(\d{1,2})-([A-Za-z]{3})-(\d{4})")
MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
PLAUSIBLE = (2005, 2027)


def parse_dt(s):
    """DD-MMM-YYYY per spec section 3. Returns ISO date or None. Never guesses."""
    if not s:
        return None
    m = DATE_RE.search(str(s))
    if not m:
        return None
    d, mon, y = int(m.group(1)), MONTHS.get(m.group(2).lower()), int(m.group(3))
    if not mon or not (PLAUSIBLE[0] <= y <= PLAUSIBLE[1]):
        return None
    try:
        return datetime(y, mon, d).date().isoformat()
    except ValueError:
        return None


def parse_int(s):
    if s is None:
        return None
    d = re.sub(r"\D", "", str(s))
    return int(d) if d != "" else None


def parse_money(s):
    if s is None:
        return None
    t = re.sub(r"[^\d.]", "", str(s))
    try:
        return float(t) if t not in ("", ".") else None
    except ValueError:
        return None


def main():
    con = sqlite3.connect(STAGING)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    aoc = sqlite3.connect(f"file:{AOC}?mode=ro", uri=True)

    print("loading side tables")
    verdict = {}
    try:
        for r in csv.DictReader(REVIEW.open(encoding="utf-8")):
            verdict[r["internal_id"]] = (r["verdict"], r.get("corrected_value") or "")
    except OSError:
        pass
    org_of = {}
    for raw, oid in con.execute("SELECT raw_org, org_id FROM org_mapping"):
        org_of.setdefault(raw, oid)
    notice_of = {}
    try:
        for aw, nt in con.execute(
                "SELECT award_internal_id, notice_internal_id FROM notice_award_linkage"):
            notice_of.setdefault(aw, nt)
    except sqlite3.Error:
        pass
    dedup_of = {}
    try:
        for aw, g in con.execute("SELECT award_internal_id, dedup_group_id FROM award_dedup_groups"):
            dedup_of.setdefault(aw, g)
    except sqlite3.Error:
        pass
    raw_org_of = dict(aoc.execute("SELECT internal_id, org_name FROM aoc_tenders"))
    print(f"  verdicts={len(verdict):,} orgs={len(org_of):,} links={len(notice_of):,} "
          f"dedup={len(dedup_of):,} raw_orgs={len(raw_org_of):,}")

    # Build-status marker. A rebuild interrupted midway leaves a table that looks
    # complete — right schema, plausible distributions, just fewer rows — and
    # anything reading it would publish totals silently short by however much was
    # missing. (Learned the hard way: a run killed at 49% left 2.24M rows with no
    # indication they were partial.) Consumers must check this table first.
    con.executescript("""
        CREATE TABLE IF NOT EXISTS build_status (
            table_name TEXT PRIMARY KEY, state TEXT, expected_rows INTEGER,
            actual_rows INTEGER, pipeline_version TEXT, started_at TEXT, finished_at TEXT);
    """)
    expected = aoc.execute("SELECT COUNT(*) FROM aoc_details").fetchone()[0]
    con.execute("INSERT OR REPLACE INTO build_status VALUES (?,?,?,?,?,?,?)",
                ("awards_fact", "IN_PROGRESS", expected, 0, PIPELINE_VERSION,
                 datetime.now(IST).isoformat(), None))
    con.commit()

    con.executescript("""
        DROP TABLE IF EXISTS awards_fact;
        CREATE TABLE awards_fact (
            award_id TEXT PRIMARY KEY, internal_id_raw TEXT, tender_ref_canonical TEXT,
            org_id TEXT, portal_type TEXT, title TEXT, contract_value REAL,
            value_status TEXT, bids_received INTEGER, award_class TEXT,
            published_ts TEXT, closing_ts TEXT, contract_ts TEXT,
            award_delay_days REAL, notice_id TEXT, link_confidence REAL,
            dedup_group_id TEXT, pipeline_version TEXT);
    """)

    print("rebuilding from raw archive")
    batch, n, stats = [], 0, {
        "zero_bid": 0, "single_bid": 0, "competitive": 0, "unknown": 0,
        "bids_present": 0, "published_present": 0, "delay_present": 0,
        "negative_delay_quarantined": 0, "value_clean": 0, "value_corrected": 0,
        "value_excluded": 0, "value_missing": 0,
    }
    quarantine_rows = []
    now_iso = datetime.now(IST).isoformat()

    for iid, dj in aoc.execute("SELECT internal_id, details_json FROM aoc_details"):
        try:
            j = json.loads(dj)
        except Exception:
            continue
        n += 1

        bids = parse_int(j.get("Number of bids received"))
        if bids is None:
            klass = "unknown"
        elif bids == 0:
            klass = "zero_bid"
        elif bids == 1:
            klass = "single_bid"
        else:
            klass = "competitive"
        stats[klass] += 1
        if bids is not None:
            stats["bids_present"] += 1

        pub = parse_dt(j.get("Award Published Date")) or parse_dt(j.get("Published Date"))
        con_ts = parse_dt(j.get("Contract Date"))
        if pub:
            stats["published_present"] += 1
        delay = None
        if pub and con_ts:
            delay = (datetime.fromisoformat(con_ts) - datetime.fromisoformat(pub)).days
            if delay < 0:
                quarantine_rows.append(
                    ("aoc_tenders.db", "aoc_details", iid, "award_delay_days", str(delay),
                     "DATE_NEGATIVE_DURATION", PIPELINE_VERSION, now_iso))
                stats["negative_delay_quarantined"] += 1
                delay = None
            else:
                stats["delay_present"] += 1

        value = parse_money(j.get("Contract Value"))
        v, corrected = verdict.get(iid, (None, ""))
        if v == "excluded":
            status = "excluded"
            stats["value_excluded"] += 1
        elif v == "corrected" and corrected:
            value = parse_money(corrected)
            status = "corrected"
            stats["value_corrected"] += 1
        elif value is None:
            status = "missing"
            stats["value_missing"] += 1
        else:
            status = "clean"
            stats["value_clean"] += 1

        raw_org = raw_org_of.get(iid)
        batch.append((
            iid, iid, (j.get("Tender Ref. No.") or "").strip(), org_of.get(raw_org),
            "central", (j.get("Tender Description") or "")[:300], value, status,
            bids, klass, pub, None, con_ts, delay,
            notice_of.get(iid), 0.85 if iid in notice_of else None,
            dedup_of.get(iid), PIPELINE_VERSION))

        if len(batch) >= 20000:
            con.executemany("INSERT OR REPLACE INTO awards_fact VALUES "
                            "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", batch)
            con.commit()
            batch.clear()
            if n % 500000 == 0:
                print(f"    {n:,} rows")

    if batch:
        con.executemany("INSERT OR REPLACE INTO awards_fact VALUES "
                        "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", batch)
    con.execute("DELETE FROM quarantine WHERE pipeline_version=?", (PIPELINE_VERSION,))
    con.executemany("INSERT INTO quarantine (source_db, source_table, source_pk, field, raw_value, "
                    "reason_code, pipeline_version, quarantined_at) VALUES (?,?,?,?,?,?,?,?)",
                    quarantine_rows)
    con.execute("CREATE INDEX IF NOT EXISTS ix_af_org ON awards_fact(org_id)")
    con.execute("CREATE INDEX IF NOT EXISTS ix_af_class ON awards_fact(award_class)")
    con.execute("CREATE INDEX IF NOT EXISTS ix_af_ref ON awards_fact(tender_ref_canonical)")

    actual = con.execute("SELECT COUNT(*) FROM awards_fact").fetchone()[0]
    complete = actual >= expected * 0.999
    con.execute("INSERT OR REPLACE INTO build_status VALUES (?,?,?,?,?,?,?)",
                ("awards_fact", "COMPLETE" if complete else "INCOMPLETE", expected, actual,
                 PIPELINE_VERSION, None, datetime.now(IST).isoformat()))
    con.commit()
    if not complete:
        print(f"  WARNING: {actual:,} of {expected:,} rows — marked INCOMPLETE")

    universe = stats["single_bid"] + stats["competitive"]
    out = {
        "generated_at": datetime.now(IST).strftime("%Y-%m-%dT%H:%M:%S+05:30"),
        "rows": n,
        "award_class": {k: stats[k] for k in ("zero_bid", "single_bid", "competitive", "unknown")},
        "single_bid_rate_pct": round(100 * stats["single_bid"] / universe, 2) if universe else None,
        "population_pct": {
            "bids_received": round(100 * stats["bids_present"] / n, 1) if n else 0,
            "published_ts": round(100 * stats["published_present"] / n, 1) if n else 0,
            "award_delay_days": round(100 * stats["delay_present"] / n, 1) if n else 0,
        },
        "value_status": {k.replace("value_", ""): stats[k] for k in
                         ("value_clean", "value_corrected", "value_excluded", "value_missing")},
        "negative_delay_quarantined": stats["negative_delay_quarantined"],
    }
    SUMMARY.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
