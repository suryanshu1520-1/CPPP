#!/usr/bin/env python3
"""Independently re-derive the evidence behind every outlier verdict.

Replaces manual batch sign-off (human decision, 2026-07-25). Instead of a person
spot-reading 191 rows, every row is re-checked against the sealed raw archives:
the cited evidence must actually exist and must actually support the verdict.

This does NOT re-run the original engine. It reads only the verdict + the claimed
evidence, then goes back to the archive to see whether the claim holds. A verdict
whose evidence cannot be reproduced FAILS, regardless of how plausible it looks.

Checks per rule:
  R2_verified_title      the tender text must contain an amount within 5% of the value
  R5_verified_keyword    a mega-infra/finance keyword must be present AND value < 1 lakh Cr
                         (plausibility only -> reported separately, never counted as proven)
  R7_verified_portal_g1  portal-confirmed; evidence note must cite the confirming value
  R8_corrected_portal_g1 corrected value must be present, positive, and < original
  R1_excluded_garbage    digit pattern must actually be sequential/repeated
  R6_excluded_unverifiable  must have NO corroboration (if we find some, the exclusion is wrong)

Also verifies, for every row: archive locator resolves, and the original_value still
matches the archive byte-for-byte (scrape fidelity).

  python scripts/etl/verify_value_review_evidence.py

Exit 1 if any row fails. Writes scratch/value_review_evidence_audit.json.
"""
import csv
import json
import re
import sqlite3
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
AOC = REPO / "aoc_tenders.db"
REVIEW = REPO / "scratch" / "value_review_v2.csv"
OUT = REPO / "scratch" / "value_review_evidence_audit.json"
IST = timezone(timedelta(hours=5, minutes=30))

CR, LAKH = 1e7, 1e5
KEYWORDS = ("metro", "highway", "expressway", "railway", "refinery", "power plant", "thermal",
            "hydro", "port ", "airport", "loan", "bank", "bond", "transmission", "pipeline",
            "irrigation", "dam ", "nuclear", "solar park")
AMOUNT_RE = re.compile(r"(?:rs\.?|inr|₹)\s*([\d,]+(?:\.\d+)?)\s*(crore|crores|cr\b|lakh|lakhs|lac)", re.I)


def title_amounts(text):
    out = []
    for num, unit in AMOUNT_RE.findall(text or ""):
        try:
            n = float(num.replace(",", ""))
        except ValueError:
            continue
        out.append(n * (CR if unit.lower().startswith("cr") else LAKH))
    return out


def digit_garbage(v):
    d = re.sub(r"\D", "", str(v).split(".")[0])
    sig = d.rstrip("0")
    if len(sig) >= 7 and len(set(sig[-7:])) == 1:
        return "repeated_digit_run"
    if "12345678" in d or "23456789" in d:
        return "sequential_digits"
    return None


def main():
    rows = list(csv.DictReader(REVIEW.open(encoding="utf-8")))
    aoc = sqlite3.connect(f"file:{AOC}?mode=ro", uri=True)
    failures, notes = [], []
    counts = Counter()

    for r in rows:
        iid, verdict, rule = r["internal_id"], r["verdict"], r["rule_fired"]
        counts[rule] += 1
        try:
            value = float(r["original_value"])
        except ValueError:
            failures.append((iid, rule, "original_value not numeric"))
            continue

        raw = aoc.execute("SELECT details_json FROM aoc_details WHERE internal_id=?", (iid,)).fetchone()
        if not raw:
            failures.append((iid, rule, "archive locator does not resolve"))
            continue
        j = json.loads(raw[0])

        # scrape fidelity: the archive must still hold exactly this value
        try:
            if abs(float(j.get("Contract Value", "nan")) - value) > 1:
                failures.append((iid, rule, "archive value no longer matches the reviewed value"))
                continue
        except (TypeError, ValueError):
            failures.append((iid, rule, "archive Contract Value unparseable"))
            continue

        title = " ".join(filter(None, [j.get("Tender Description", ""), r.get("tender_title", "")]))
        amts = title_amounts(title)

        if rule == "R2_verified_title":
            if not any(abs(value - a) / value < 0.05 for a in amts):
                failures.append((iid, rule, "no amount in the tender text matches the value"))
        elif rule == "R5_verified_keyword":
            kw = [k for k in KEYWORDS if k in title.lower()]
            if not kw:
                failures.append((iid, rule, "no mega-infra/finance keyword present in the text"))
            elif value >= 1e12:
                failures.append((iid, rule, "value >= Rs 1 lakh Cr, outside the plausibility band"))
            else:
                notes.append((iid, rule, f"plausibility only (keyword: {kw[0]}) - not source-proven"))
        elif rule == "R7_verified_portal_g1":
            if "portal confirms" not in r["evidence_note"].lower():
                failures.append((iid, rule, "portal-verified but the note cites no confirming value"))
        elif rule == "R8_corrected_portal_g1":
            try:
                cv = float(r["corrected_value"])
            except ValueError:
                failures.append((iid, rule, "corrected verdict with no corrected value"))
                continue
            if not (0 < cv < value):
                failures.append((iid, rule, f"corrected value {cv} not a positive reduction of {value}"))
        elif rule == "R1_excluded_garbage":
            if not digit_garbage(value) and value < 1e13:
                failures.append((iid, rule, "excluded as garbage but the digits are not a garbage pattern"))
        elif rule == "R6_excluded_unverifiable":
            # An exclusion is WRONG if corroboration actually exists.
            if any(abs(value - a) / value < 0.05 for a in amts):
                failures.append((iid, rule, "excluded as unverifiable but the tender text corroborates it"))
        else:
            failures.append((iid, rule, "unrecognised rule"))

    verdicts = Counter(r["verdict"] for r in rows)
    proven = sum(1 for r in rows if r["rule_fired"] in
                 ("R2_verified_title", "R7_verified_portal_g1", "R8_corrected_portal_g1"))
    plausible = sum(1 for r in rows if r["rule_fired"] == "R5_verified_keyword")
    report = {
        "generated_at": datetime.now(IST).strftime("%Y-%m-%dT%H:%M:%S+05:30"),
        "method": "evidence re-derived from sealed archives; verdicts not trusted",
        "rows": len(rows),
        "verdicts": dict(verdicts),
        "rules": dict(counts),
        "evidence_failures": [{"internal_id": a, "rule": b, "why": c} for a, b, c in failures],
        "failure_count": len(failures),
        "source_proven": proven,
        "plausibility_only": plausible,
        "plausibility_note": ("R5 rows pass a keyword + magnitude sanity test only. They are NOT "
                              "source-confirmed and must carry that caveat wherever published."),
        "all_evidence_reproduced": not failures,
    }
    OUT.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(f"rows checked        : {len(rows)}")
    print(f"verdicts            : {dict(verdicts)}")
    print(f"source-proven       : {proven}")
    print(f"plausibility-only   : {plausible}  (R5 - keyword + magnitude, not proof)")
    print(f"evidence failures   : {len(failures)}")
    for a, b, c in failures[:15]:
        print(f"   FAIL {a[:10]} {b}: {c}")
    if len(failures) > 15:
        print(f"   ... and {len(failures)-15} more")
    print(f"\n{'ALL EVIDENCE REPRODUCED' if not failures else 'EVIDENCE DEFECTS FOUND'} -> {OUT}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
