#!/usr/bin/env python3
"""T1.2 rework — re-verify the 503 >Rs1,000 Cr outlier awards with durable evidence.

v1 review failed human audit 2026-07-17: evidence URLs were expired scrape-time
tokens and 373 'corrected' rows were never actually checked. CPPP search is
CAPTCHA-gated, so live re-fetch is not automatable; this pass derives verdicts
from the sealed raw archives (T0.3 hashes) using deterministic, quantitative
rules, and flags rows a future portal recheck (T1.6 rescrape) should revisit.

Rules, in order (first match wins):
  R1 excluded_garbage   — sequential/repeated digit patterns, or value >= 1e13
                          (Rs 10 lakh Cr) with no title corroboration
  R2 verified_title     — an amount stated in the tender title/description
                          matches contract value (within 5%)
  R3 verified_emd       — linked VPS notice EMD/value ratio in [1e-4, 0.2]
  R4 corrected_scale    — EMD ratio proves value inflated by exactly one
                          standard factor (x100 paise / x1e5 lakh / x1e7 crore);
                          corrected_value = value/factor lands ratio in band
  R5 verified_keyword   — mega-infra/finance keyword AND value < Rs 1 lakh Cr
                          (plausibility only; needs_portal_check=True)
  R6 excluded_unverifiable — no corroboration found; conservatively excluded
                          from value metrics until portal recheck

Evidence per row: raw-archive locator (db + T0.3 sha256 + table + internal_id),
VPS notice locator when used, the corroborating field values, and rule id.
Output: scratch/value_review_v2.csv (+ summary json). approved_at left empty —
Decision #3 sign-off still required.
"""
import csv
import json
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
AOC = REPO / "aoc_tenders.db"
VPS = REPO / "tenders_vps.db"
SRC = REPO / "scratch" / "value_review.csv"
OUT = REPO / "scratch" / "value_review_v2.csv"
SUMMARY = REPO / "scratch" / "value_review_v2_summary.json"

BASELINE = json.loads((REPO / "scratch" / "provenance_baseline.json").read_text(encoding="utf-8"))


def db_sha(name):
    for entry in BASELINE.get("databases", BASELINE.get("dbs", [])):
        if isinstance(entry, dict) and name in str(entry.get("file", entry.get("path", ""))):
            return entry.get("sha256", "")
    return ""


AOC_SHA = db_sha("aoc_tenders") or "see provenance_baseline.json"
VPS_SHA = db_sha("tenders_vps") or "see provenance_baseline.json"

CR = 1e7
LAKH = 1e5

KEYWORDS = ("metro", "highway", "expressway", "railway", "refinery", "power plant",
            "thermal", "hydro", "port ", "airport", "loan", "bank", "bond",
            "transmission", "pipeline", "irrigation", "dam ", "nuclear", "solar park")

AMOUNT_RE = re.compile(
    r"(?:rs\.?|inr|₹)\s*([\d,]+(?:\.\d+)?)\s*(crore|crores|cr\b|lakh|lakhs|lac)", re.I)


def digits_sequential(s, run=6):
    inc = "".join(str((int(s[0]) + i) % 10) for i in range(len(s)))
    return any(inc[i:i + run] in s for i in range(0, len(inc) - run)) or \
        "1234567" in s or "0123456" in s


def digit_garbage(v_str):
    d = re.sub(r"\D", "", v_str.split(".")[0])
    sig = d.rstrip("0")  # round numbers (trailing zeros) are normal, not garbage
    if len(sig) >= 7 and len(set(sig[-7:])) == 1:
        return "repeated_digit_run"
    if "12345678" in d or "23456789" in d:
        return "sequential_digits"
    return None


def title_amounts(text):
    out = []
    for num, unit in AMOUNT_RE.findall(text or ""):
        try:
            n = float(num.replace(",", ""))
        except ValueError:
            continue
        out.append(n * (CR if unit.lower().startswith("cr") else LAKH))
    return out


def parse_money(raw):
    try:
        return float(re.sub(r"[^\d.]", "", str(raw)) or 0)
    except ValueError:
        return 0.0


def main():
    rows = list(csv.DictReader(SRC.open(encoding="utf-8")))
    aoc = sqlite3.connect(f"file:{AOC}?mode=ro", uri=True)
    vps = sqlite3.connect(f"file:{VPS}?mode=ro", uri=True)

    # Linkage key is the tender REFERENCE, not tender_id — VPS tender_id is
    # poisoned by the garbage-ID epidemic ('1' alone matches 166k notices,
    # per T1.5). Refs come from the AOC award JSON; one full VPS scan with a
    # cheap string extraction (no per-row json.loads) collects EMD/fee for
    # matching refs. Raw archives are immutable, so no index can be added.
    refs = {}
    for r in rows:
        raw = aoc.execute("SELECT details_json FROM aoc_details WHERE internal_id=?",
                          (r["internal_id"],)).fetchone()
        j = json.loads(raw[0]) if raw else {}
        ref = (j.get("Tender Ref. No.") or j.get("Tender Reference Number") or "").strip()
        refs[r["internal_id"]] = (ref, j)

    refset = {ref for ref, _ in refs.values() if ref}
    key = '"Tender Reference Number": "'
    notice_by_ref = {}
    for n_iid, dj in vps.execute("SELECT internal_id, details_json FROM tender_details"):
        i = dj.find(key)
        if i < 0:
            continue
        i += len(key)
        nref = dj[i:dj.index('"', i)].strip()
        if nref in refset and nref not in notice_by_ref:
            notice_by_ref[nref] = (n_iid, dj)

    out_rows, dist = [], Counter()
    vps_hits = 0
    for r in rows:
        iid = r["internal_id"]
        v = float(r["original_value"])
        ref, j = refs[iid]
        title = " ".join(filter(None, [j.get("Tender Description", ""), r.get("tender_title", "")]))

        emd = fee = None
        vps_iid = ""
        n = notice_by_ref.get(ref) if ref else None
        if n:
            nj = json.loads(n[1])
            vps_iid = n[0]
            emd = parse_money(nj.get("EMD"))
            fee = parse_money(nj.get("Tender Fee"))
            vps_hits += 1

        verdict, corrected, rule, note = None, "", None, ""
        t_amts = title_amounts(title)

        g = digit_garbage(r["original_value"])
        if g or (v >= 1e13 and not any(abs(v - a) / v < 0.05 for a in t_amts)):
            verdict, rule = "excluded", "R1_excluded_garbage"
            note = g or "value >= Rs 10 lakh Cr, no title corroboration"
        elif any(abs(v - a) / v < 0.05 for a in t_amts):
            verdict, rule = "verified", "R2_verified_title"
            match = next(a for a in t_amts if abs(v - a) / v < 0.05)
            note = f"title states amount ~{match:.0f} INR, matches value"
        elif emd and 1e-4 <= emd / v <= 0.2:
            verdict, rule = "verified", "R3_verified_emd"
            note = f"EMD {emd:.0f} = {100 * emd / v:.2f}% of value (plausible band)"
        elif emd and emd / v < 1e-6:
            candidates = [k for k in (100, 1e5, 1e7)
                          if 0.001 <= emd / (v / k) <= 0.10 and (v / k) >= 1e6]
            if len(candidates) == 1:
                k = candidates[0]
                verdict, rule = "corrected", "R4_corrected_scale"
                corrected = f"{v / k:.2f}"
                note = (f"EMD {emd:.0f} vs value {v:.0f} ratio {emd / v:.1e}; "
                        f"/{k:g} lands EMD at {100 * emd / (v / k):.2f}% (plausible)")
            else:
                verdict, rule = "excluded", "R6_excluded_unverifiable"
                note = f"EMD {emd:.0f} contradicts value (ratio {emd / v:.1e}); no unique scale fix"
        elif any(k in title.lower() for k in KEYWORDS) and v < 1e12:
            verdict, rule = "verified", "R5_verified_keyword"
            note = "mega-infra/finance keyword, value < Rs 1 lakh Cr; portal recheck advised"
        else:
            verdict, rule = "excluded", "R6_excluded_unverifiable"
            note = "no corroborating evidence in archives; excluded pending portal recheck"

        dist[rule] += 1
        out_rows.append({
            "internal_id": iid,
            "tender_id": r["tender_id"],
            "tender_ref": ref,
            "original_value": r["original_value"],
            "verdict": verdict,
            "corrected_value": corrected,
            "rule_fired": rule,
            "evidence_note": note,
            "evidence_archive_ref": f"aoc_tenders.db#sha256:{AOC_SHA[:16]}…#aoc_details#{iid}",
            "evidence_vps_ref": (f"tenders_vps.db#sha256:{VPS_SHA[:16]}…#tender_details#{vps_iid}"
                                 if vps_iid else ""),
            "emd": f"{emd:.0f}" if emd else "",
            "tender_fee": f"{fee:.0f}" if fee else "",
            "needs_portal_check": "yes" if rule in ("R5_verified_keyword",
                                                    "R6_excluded_unverifiable") else "no",
            "reviewed_by": "fable-agent-v2",
            "approved_at": "",
        })

    with OUT.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out_rows[0].keys()))
        w.writeheader()
        w.writerows(out_rows)

    verdicts = Counter(x["verdict"] for x in out_rows)
    summary = dict(rows=len(out_rows), verdicts=dict(verdicts), rules=dict(dist),
                   vps_notice_matches=vps_hits,
                   needs_portal_check=sum(1 for x in out_rows if x["needs_portal_check"] == "yes"))
    SUMMARY.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    sys.exit(main())
