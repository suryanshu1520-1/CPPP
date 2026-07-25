#!/usr/bin/env python3
"""T1.6 rescrape worker — P0: resolve the outlier cohort against live CPPP.

Design basis: .tri_agent/architect_plan.md, amended by a URL-structure finding.

WHY NOT THE STORED URLS: every detail URL in the queue CSVs carries a scrape-time
token; the portal returns an "Invalid" shell for all of them. 1.16M of the 1.17M
queued entries are unfetchable as stored.

THE OPENING: the listing route is a *constructable query*. Decoded,
  /cppp/resultoftendersnew/cpppdata/by<B64( b64('select') A13h1 A13h1 A13h1 A13h1 b64(YEAR) A13h1 b64(STATUS) )>?page=N
so any year can be walked, and each listing page carries the tender reference in
plain text alongside a freshly-minted detail link. That means we can match the
cohort straight off the listing and only fetch details for actual hits.

PK TRAP (do not remove this note): the raw archives key rows by MD5-of-URL, and
the token changes on every render, so the same tender re-scrapes to a *different*
internal_id. Results are therefore keyed by (tender_id, tender_ref) and land in
their own table. Raw archives stay immutable; reconciliation happens at T3.2.

Politeness: 1 req/s, identified UA, backoff on error, resumable checkpoint.
Only public listing/detail pages are touched — the CAPTCHA-gated search is not.

Usage:
  python scripts/etl/t1_6_rescrape_worker.py --p0 [--years 2014-2026] [--max-pages N]
"""
import argparse
import base64
import csv
import hashlib
import json
import re
import sqlite3
import ssl
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
STAGING = REPO / "tendertrace_staging.db"
REVIEW = REPO / "scratch" / "value_review_v2.csv"
STATE = REPO / "scratch" / "rescrape_state.json"
EVIDENCE = REPO / "scratch" / "evidence_html"
EVENTS = REPO / ".tri_agent" / "events.jsonl"
IST = timezone(timedelta(hours=5, minutes=30))
PIPELINE_VERSION = "t1_6_worker_v1"

BASE = "https://eprocure.gov.in/cppp/resultoftendersnew/cpppdata/by"
UA = "TenderTrace-research/1.0 (public procurement transparency; contact suryanshu@dehatindia.org)"
RATE_S = 1.0
REF_RE = re.compile(r"\b(20\d\d_[A-Za-z]{2,8}_\d{3,8}_\d+)\b")
LINK_RE = re.compile(r'href="([^"]*(?:aocfullview|tendersfullview)[^"]*)"')

_ctx = ssl.create_default_context()
_ctx.check_hostname = False
_ctx.verify_mode = ssl.CERT_NONE


def b64(s):
    return base64.b64encode(str(s).encode()).decode()


def listing_url(year, page, status="Published"):
    inner = "A13h1".join([b64("select"), "", "", "", b64(year), b64(status)])
    return f"{BASE}{b64(inner)}?page={page}"


def fetch(url, tries=3):
    """Returns (html, sha256) or (None, reason). Never raises."""
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            raw = urllib.request.urlopen(req, timeout=45, context=_ctx).read()
            return raw.decode("utf-8", "replace"), hashlib.sha256(raw).hexdigest()
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):
                return None, f"HTTP_{e.code}"
            time.sleep(2 ** attempt)
        except Exception:
            time.sleep(2 ** attempt)
    return None, "FETCH_FAILED"


def ensure_tables(con):
    con.executescript("""
        CREATE TABLE IF NOT EXISTS rescrape_details (
            tender_ref TEXT, tender_id TEXT, fetched_at TEXT, detail_json TEXT,
            html_sha256 TEXT, list_url TEXT, detail_url TEXT, portal_type TEXT,
            year INTEGER, pipeline_version TEXT,
            PRIMARY KEY (tender_ref, fetched_at));
        CREATE TABLE IF NOT EXISTS rescrape_log (
            ts TEXT, year INTEGER, page INTEGER, refs_seen INTEGER,
            cohort_hits INTEGER, status TEXT, pipeline_version TEXT);
    """)
    con.commit()


def parse_detail(html):
    """Extract the AOC field table. Portal renders label/value pairs in <td>."""
    cells = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", c)).strip()
             for c in re.findall(r"<td[^>]*>(.*?)</td>", html, re.S | re.I)]
    out, i = {}, 0
    while i < len(cells) - 1:
        k, v = cells[i], cells[i + 1]
        if k and len(k) < 60 and k.endswith(tuple(":abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ)")):
            out[k.rstrip(":").strip()] = v
        i += 1
    return out


def load_state():
    if STATE.exists():
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"done_pages": [], "hits": {}, "pages_fetched": 0}


def save_state(st):
    STATE.write_text(json.dumps(st), encoding="utf-8")


def ripple(event, reason, nxt, files=()):
    line = {"ts": datetime.now(IST).strftime("%Y-%m-%dT%H:%M:%S+05:30"),
            "agent": "claude-code", "event": event, "task": "T1.6-worker",
            "files": list(files), "reason": reason, "next": nxt}
    with EVENTS.open("a", encoding="utf-8") as f:
        f.write(json.dumps(line) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--p0", action="store_true", help="resolve the outlier cohort")
    ap.add_argument("--years", default="2014-2026")
    ap.add_argument("--max-pages", type=int, default=400)
    args = ap.parse_args()
    if not args.p0:
        sys.exit("only --p0 is implemented; P1-P3 await review of P0 yield")

    cohort = {}
    for r in csv.DictReader(REVIEW.open(encoding="utf-8")):
        if r["needs_portal_check"] == "yes":
            cohort.setdefault(r["tender_id"], []).append(r)
    lo, hi = (int(x) for x in args.years.split("-"))
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(STAGING)
    ensure_tables(con)
    st = load_state()
    print(f"P0 cohort: {len(cohort)} tender_ids needing portal check")

    hits = dict(st["hits"])
    pages = st["pages_fetched"]
    empty_streak = 0
    for year in range(hi, lo - 1, -1):        # newest first: outliers skew recent
        page = 1
        while pages < args.max_pages:
            key = f"{year}:{page}"
            if key in st["done_pages"]:
                page += 1
                continue
            url = listing_url(year, page)
            html, meta = fetch(url)
            pages += 1
            time.sleep(RATE_S)
            if html is None:
                con.execute("INSERT INTO rescrape_log VALUES (?,?,?,?,?,?,?)",
                            (datetime.now(IST).isoformat(), year, page, 0, 0, meta, PIPELINE_VERSION))
                con.commit()
                break
            refs = REF_RE.findall(html)
            links = LINK_RE.findall(html)
            found = [r for r in refs if r in cohort]
            for ref in found:
                idx = refs.index(ref)
                durl = links[idx] if idx < len(links) else None
                if not durl or ref in hits:
                    continue
                dhtml, dsha = fetch(durl)
                time.sleep(RATE_S)
                if dhtml is None:
                    continue
                (EVIDENCE / f"{ref}.html").write_text(dhtml, encoding="utf-8")
                fields = parse_detail(dhtml)
                con.execute("INSERT OR REPLACE INTO rescrape_details VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (ref, ref, datetime.now(IST).isoformat(), json.dumps(fields),
                             dsha, url, durl, "central", year, PIPELINE_VERSION))
                hits[ref] = fields.get("Contract Value", "")
                print(f"  HIT {ref}: Contract Value={fields.get('Contract Value','?')}")
            con.execute("INSERT INTO rescrape_log VALUES (?,?,?,?,?,?,?)",
                        (datetime.now(IST).isoformat(), year, page, len(refs), len(found), "ok", PIPELINE_VERSION))
            con.commit()
            st["done_pages"].append(key)
            st["hits"] = hits
            st["pages_fetched"] = pages
            if page % 10 == 0:
                save_state(st)
                print(f"  ...{year} p{page}: {pages} pages, {len(hits)} cohort hits")
            empty_streak = empty_streak + 1 if not refs else 0
            if empty_streak >= 3:
                break
            page += 1
        if pages >= args.max_pages:
            break

    save_state(st)
    summary = {"pages_fetched": pages, "cohort_size": len(cohort), "cohort_hits": len(hits),
               "yield_pct": round(100 * len(hits) / max(1, len(cohort)), 2)}
    (REPO / "scratch" / "rescrape_p0_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    ripple("t1_6_p0_batch_complete",
           f"walked {pages} listing pages, {len(hits)}/{len(cohort)} cohort tenders resolved with fresh evidence",
           "review yield; decide targeted-vs-exhaustive strategy for remaining cohort",
           ["scratch/rescrape_p0_summary.json"])


if __name__ == "__main__":
    main()
