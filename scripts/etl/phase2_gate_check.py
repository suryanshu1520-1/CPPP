#!/usr/bin/env python3
"""Phase 2 exit-gate verifier — independent of the code that produced the data.

Written by claude-code (Tyrant), NOT by the worker being graded. T2.1 passed the
worker's own review with three defects sitting in the database; this exists so
that cannot recur. Everything below is recomputed from the staging DB and the
raw archives — no worker-reported number is trusted, and nothing here reads the
worker's summary tables.

Gate criteria (charter Phase 2 exit, as amended by .tri_agent/bifurcation_phase2_rework.md):
  G1 org coverage      >= 80% of RAW award rows mapped to a canonical org
                          (award_winners is multi-winner-only, 100% unattributable
                           -> measuring there grades a biased 27.3% slice: amendment A2)
  G2 zz accounted      every 'zz' org row either recovered or quarantined ORG_PLACEHOLDER
  G3 no ghost orgs     geographic/test tokens not serving as canonical orgs
  G4 vendor schema     spec §3 vendor_dim + vendor_alias exist WITH confidence column
  G5 clustering ran    compression materially above the 8.5% normalizer baseline,
                          and known-variant probe collapses to one vendor_id
  G6 review queue      top-500 ranked by VALUE, not occurrence; garbage values excluded
  G7 no silent drops   every raw org/vendor string mapped, merged, or reason-coded
  G8 fused winners     multi-'M/S' canonical names re-split

Exit: 0 if every gate passes, 1 otherwise. Writes scratch/phase2_gate_report.json.
"""
import json
import re
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
STAGING = REPO / "tendertrace_staging.db"
AOC = REPO / "aoc_tenders.db"
VPS = REPO / "tenders_vps.db"
# Deliberately NOT scratch/phase2_gate_report.json — the worker's own C9 self-check
# writes there. Two agents writing one verdict file means the last writer wins, and
# the whole point of this verifier is that the graded party cannot author the grade.
OUT = REPO / "scratch" / "phase2_gate_verdict.json"
IST = timezone(timedelta(hours=5, minutes=30))

GEOGRAPHIC = {
    "andhra pradesh", "arunachal pradesh", "assam", "bihar", "chhattisgarh", "goa",
    "gujarat", "haryana", "himachal pradesh", "jharkhand", "karnataka", "kerala",
    "madhya pradesh", "maharashtra", "manipur", "meghalaya", "mizoram", "nagaland",
    "odisha", "punjab", "rajasthan", "sikkim", "tamil nadu", "telangana", "tripura",
    "uttar pradesh", "uttarakhand", "west bengal", "delhi", "puducherry", "ladakh",
    "jammu and kashmir", "chandigarh", "lakshadweep",
}
TEST_TOKENS = {"test", "zz", "n/a", "na", "null", "none", "-", "."}


def tables(con):
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def col_names(con, t):
    try:
        return {r[1] for r in con.execute(f"PRAGMA table_info({t})")}
    except sqlite3.Error:
        return set()


def gate(results, key, passed, detail, **extra):
    results[key] = {"passed": bool(passed), "detail": detail, **extra}
    print(f"  [{'PASS' if passed else 'FAIL'}] {key}: {detail}")
    return bool(passed)


def main():
    if not STAGING.exists():
        sys.exit("FATAL: staging DB absent")
    con = sqlite3.connect(f"file:{STAGING}?mode=ro", uri=True)
    tb = tables(con)
    r = {}
    print("Phase 2 gate check — recomputed from source, worker claims ignored\n")

    # ---- G1 org coverage over RAW award rows -----------------------------
    if {"org_mapping"} <= tb:
        mapped = {row[0] for row in con.execute("SELECT DISTINCT raw_org FROM org_mapping")}
        aoc = sqlite3.connect(f"file:{AOC}?mode=ro", uri=True)
        total = hit = 0
        for (org,) in aoc.execute("SELECT org_name FROM aoc_tenders"):
            total += 1
            if org and org in mapped:
                hit += 1
        pct = 100 * hit / total if total else 0
        gate(r, "G1_org_coverage", pct >= 80,
             f"{hit:,}/{total:,} raw AOC award rows mapped = {pct:.1f}% (gate >=80%)",
             coverage_pct=round(pct, 2), measured_over="aoc_tenders (raw), NOT award_winners")
        aoc.close()
    else:
        gate(r, "G1_org_coverage", False, "org_mapping table absent")

    # ---- G2 zz accounted -------------------------------------------------
    q_org = 0
    if "quarantine" in tb:
        q_org = con.execute(
            "SELECT COUNT(*) FROM quarantine WHERE reason_code='ORG_PLACEHOLDER'").fetchone()[0]
    # Count ROWS recovered, not distinct mappings — 653 recovered org *names* can
    # cover tens of thousands of *rows*. Comparing name-counts to row-counts would
    # invent a shortfall that does not exist.
    recovered = 0
    if "org_mapping" in tb:
        mapped_orgs = {row[0] for row in con.execute("SELECT DISTINCT raw_org FROM org_mapping")}
        vps_r = sqlite3.connect(f"file:{VPS}?mode=ro", uri=True)
        for (dj,) in vps_r.execute(
                "SELECT d.details_json FROM tenders t JOIN tender_details d USING (internal_id) "
                "WHERE LOWER(TRIM(COALESCE(t.organisation_name,'')))='zz'"):
            m = re.search(r'"Organisation Name":\s*"([^"]*)"', dj or "")
            if m and m.group(1).strip() and m.group(1).strip() in mapped_orgs:
                recovered += 1
        vps_r.close()
    # Ground truth from the raw archives. Column name differs per archive:
    # VPS calls it organisation_name, AOC calls it org_name.
    vps = sqlite3.connect(f"file:{VPS}?mode=ro", uri=True)
    zz_raw = vps.execute(
        "SELECT COUNT(*) FROM tenders WHERE LOWER(TRIM(COALESCE(organisation_name,'')))='zz'").fetchone()[0]
    vps.close()
    aoc2 = sqlite3.connect(f"file:{AOC}?mode=ro", uri=True)
    zz_raw += aoc2.execute(
        "SELECT COUNT(*) FROM aoc_tenders WHERE LOWER(TRIM(COALESCE(org_name,'')))='zz'").fetchone()[0]
    aoc2.close()
    accounted = q_org + recovered
    # Every raw zz row must be recovered OR quarantined — and never both. The
    # first version only checked accounted >= raw, which a worker passes trivially
    # by quarantining everything: over-quarantine then discards ~55k recoverable
    # org attributions while the arithmetic reads "162% accounted". A row that is
    # both mapped and quarantined is a contradiction, not coverage.
    contradictory = 0
    if "org_mapping" in tb:
        vps_c = sqlite3.connect(f"file:{VPS}?mode=ro", uri=True)
        quarantined_pks = {row[0] for row in con.execute(
            "SELECT source_pk FROM quarantine WHERE reason_code='ORG_PLACEHOLDER'")}
        for iid, dj in vps_c.execute(
                "SELECT t.internal_id, d.details_json FROM tenders t "
                "LEFT JOIN tender_details d USING (internal_id) "
                "WHERE LOWER(TRIM(COALESCE(t.organisation_name,'')))='zz'"):
            m = re.search(r'"Organisation Name":\s*"([^"]*)"', dj or "")
            nm = (m.group(1).strip() if m else "")
            if nm and nm in mapped_orgs and iid in quarantined_pks:
                contradictory += 1
        vps_c.close()
    over = max(0, accounted - zz_raw)
    gate(r, "G2_zz_accounted",
         zz_raw > 0 and q_org > 0 and accounted >= zz_raw * 0.99 and contradictory == 0 and over <= zz_raw * 0.01,
         f"raw zz={zz_raw:,}; quarantined={q_org:,}; json-recovered={recovered:,}; "
         f"accounted={accounted:,} ({100*accounted/zz_raw:.1f}%); "
         f"BOTH mapped AND quarantined={contradictory:,} (must be 0); over-count={over:,}"
         if zz_raw else "no raw zz rows found",
         zz_raw=zz_raw, quarantined=q_org, recovered=recovered, contradictory=contradictory)

    # ---- G3 no ghost orgs ------------------------------------------------
    ghosts = []
    if "org_canonical" in tb:
        for (name,) in con.execute("SELECT name FROM org_canonical"):
            n = (name or "").strip().lower()
            if n in GEOGRAPHIC or n in TEST_TOKENS:
                ghosts.append(name)
    gate(r, "G3_no_ghost_orgs", not ghosts,
         f"{len(ghosts)} geographic/test tokens present as canonical orgs"
         + (f" e.g. {ghosts[:6]}" if ghosts else ""), count=len(ghosts), sample=ghosts[:20])

    # ---- G4 vendor schema per spec §3 -----------------------------------
    have_dim, have_alias = "vendor_dim" in tb, "vendor_alias" in tb
    dim_cols, alias_cols = col_names(con, "vendor_dim"), col_names(con, "vendor_alias")
    need_dim = {"vendor_id", "canonical_name", "resolution_method", "confidence", "manually_verified"}
    need_alias = {"vendor_raw", "vendor_id", "method", "confidence"}
    missing = []
    if not have_dim:
        missing.append("vendor_dim TABLE")
    else:
        missing += [f"vendor_dim.{c}" for c in sorted(need_dim - dim_cols)]
    if not have_alias:
        missing.append("vendor_alias TABLE")
    else:
        missing += [f"vendor_alias.{c}" for c in sorted(need_alias - alias_cols)]
    gate(r, "G4_vendor_schema", not missing,
         "spec §3 schema satisfied" if not missing else f"missing: {', '.join(missing)}",
         missing=missing, legacy_tables_present=sorted(tb & {"vendor_canonical", "vendor_mapping"}))

    # ---- G5 clustering actually ran -------------------------------------
    dim_t = "vendor_dim" if have_dim else ("vendor_canonical" if "vendor_canonical" in tb else None)
    alias_t = "vendor_alias" if have_alias else ("vendor_mapping" if "vendor_mapping" in tb else None)
    if dim_t and alias_t:
        raws = con.execute(f"SELECT COUNT(DISTINCT {'vendor_raw' if have_alias else 'raw_vendor'}) FROM {alias_t}").fetchone()[0]
        canon = con.execute(f"SELECT COUNT(*) FROM {dim_t}").fetchone()[0]
        comp = 100 * (1 - canon / raws) if raws else 0
        namecol = "canonical_name" if have_dim and "canonical_name" in dim_cols else "name"
        # The probe must test IDENTITY, not substring. 'LARSEN AIR CONDITIONING' and
        # 'BILARSEN PARASETH' are different companies that merely contain the letters;
        # counting them as failed merges was a defect in this gate, not in the data.
        # Test the squashed L&T form so spacing variants count as one.
        probe = con.execute(
            f"SELECT COUNT(DISTINCT vendor_id) FROM {dim_t} "
            f"WHERE REPLACE(REPLACE(UPPER({namecol}),' ',''),'AND','') LIKE '%LARSENTOUBRO%'").fetchone()[0]
        gate(r, "G5_clustering_ran", comp > 20 and probe <= 6,
             f"compression {comp:.1f}% ({raws:,}->{canon:,}); Larsen&Toubro identity probe -> {probe} "
             f"vendor_ids (baseline 8.5% / 4 ids; ceiling 6 allows genuine subsidiaries + unmerged typos)",
             compression_pct=round(comp, 2), lt_vendor_ids=probe)
    else:
        gate(r, "G5_clustering_ran", False, "no vendor tables found")

    # ---- G6 review queue value-ranked -----------------------------------
    if "vendor_review" in tb:
        vr = col_names(con, "vendor_review")
        if "total_value" in vr:
            nz, tot = con.execute(
                "SELECT SUM(CASE WHEN COALESCE(total_value,0)>0 THEN 1 ELSE 0 END), COUNT(*) FROM vendor_review").fetchone()
            ordered = con.execute("SELECT total_value FROM vendor_review ORDER BY id LIMIT 50").fetchall()
            vals = [v[0] or 0 for v in ordered]
            desc = all(vals[i] >= vals[i + 1] for i in range(len(vals) - 1))
            gate(r, "G6_review_value_ranked", nz == tot and tot > 0 and desc,
                 f"{nz}/{tot} rows carry a non-zero value; first-50 value-descending={desc}",
                 nonzero=nz, rows=tot, descending=desc)
        else:
            gate(r, "G6_review_value_ranked", False, "vendor_review has no total_value column")
    else:
        gate(r, "G6_review_value_ranked", False, "vendor_review absent")

    # ---- G7 zero silent coercion ----------------------------------------
    codes = dict(con.execute("SELECT reason_code, COUNT(*) FROM quarantine GROUP BY reason_code")) \
        if "quarantine" in tb else {}
    phase2_codes = {k: v for k, v in codes.items() if k in ("ORG_PLACEHOLDER", "VENDOR_UNRESOLVABLE")}
    gate(r, "G7_no_silent_drops", bool(phase2_codes),
         f"phase-2 reason codes present: {phase2_codes or 'NONE — nothing was quarantined in phase 2'}",
         all_codes=codes)

    # ---- G8 fused winners re-split --------------------------------------
    if dim_t:
        namecol = "canonical_name" if have_dim and "canonical_name" in dim_cols else "name"
        fused = con.execute(
            f"SELECT COUNT(*) FROM {dim_t} WHERE (LENGTH(UPPER({namecol}))-LENGTH(REPLACE(UPPER({namecol}),'M/S','')))/3 >= 2"
        ).fetchone()[0]
        gate(r, "G8_fused_winners_split", fused == 0,
             f"{fused} canonical names still contain >=2 'M/S' markers (was 5,089)", fused=fused)
    else:
        gate(r, "G8_fused_winners_split", False, "no vendor table")

    # ---- G9 no generic-token mega-clusters ------------------------------
    # Added 2026-07-25 after G5 (compression) PASSED on data containing a single
    # 'ENTERPRISES' cluster of 14,673 unrelated vendors. Compression alone is
    # gameable: over-merging inflates it while destroying vendor identity, which
    # is precisely what HHI measures. Aggregate ratios must never be the only test.
    GENERIC = ("ENTERPRISES", "CONTRACTOR", "TRADERS", "COMPANY", "AND COMPANY",
               "SONS LIMITED", "CONSTRUCTION CO", "CONSTRUCTION COMPANY", "SOCIETY",
               "C SOCIETY LTD", "LIMITED", "LTD", "PVT LTD", "CONSTRUCTIONS", "CORPORATION")
    if dim_t and alias_t:
        namecol = "canonical_name" if have_dim and "canonical_name" in dim_cols else "name"
        rawcol = "vendor_raw" if have_alias else "raw_vendor"
        ph = ",".join("?" * len(GENERIC))
        hub_aliases = con.execute(
            f"SELECT COUNT(*) FROM {alias_t} WHERE vendor_id IN "
            f"(SELECT vendor_id FROM {dim_t} WHERE UPPER(TRIM({namecol})) IN ({ph}))", GENERIC).fetchone()[0]
        biggest = con.execute(
            f"SELECT MAX(c) FROM (SELECT COUNT(*) c FROM {alias_t} GROUP BY vendor_id)").fetchone()[0] or 0
        total_alias = con.execute(f"SELECT COUNT(*) FROM {alias_t}").fetchone()[0] or 1
        gate(r, "G9_no_generic_hubs", hub_aliases == 0 and biggest < 2000,
             f"generic-token hubs hold {hub_aliases:,} aliases ({100*hub_aliases/total_alias:.1f}%); "
             f"largest cluster = {biggest:,} aliases (ceiling 2,000)",
             hub_aliases=hub_aliases, largest_cluster=biggest)

        # ---- G10 no comma-fused multi-vendor strings --------------------
        fused = con.execute(f"SELECT COUNT(*) FROM {alias_t} WHERE {rawcol} LIKE '%,%'").fetchone()[0]
        gate(r, "G10_no_comma_fused_vendors", fused == 0,
             f"{fused:,} alias strings still contain a comma ({100*fused/total_alias:.1f}%) — "
             f"unsplit multi-winner strings entering vendor resolution as single entities",
             fused=fused)
    else:
        gate(r, "G9_no_generic_hubs", False, "no vendor tables")
        gate(r, "G10_no_comma_fused_vendors", False, "no vendor tables")

    # ---- G11 no cross-region org fabrication ----------------------------
    # Closes a loophole G3 alone leaves open. G3 catches a state token sitting as
    # a canonical org; it does NOT catch a state token being MERGED INTO a real
    # org, which hides the same damage inside a legitimate-looking name while the
    # merged entity silently absorbs another state's awards. The worker's own C9
    # currently rewards `merged >= 400`, so this failure mode is actively incentivised.
    if "org_mapping" in tb and "org_canonical" in tb:
        offenders = []
        rows = con.execute(
            "SELECT m.org_id, m.raw_org FROM org_mapping m WHERE LOWER(TRIM(m.raw_org)) IN (%s)"
            % ",".join("?" * len(GEOGRAPHIC)), tuple(GEOGRAPHIC)).fetchall()
        by_org = {}
        for oid, raw in rows:
            by_org.setdefault(oid, set()).add(raw.strip().lower())
        for oid, names in by_org.items():
            if len(names) > 1:
                offenders.append((oid, sorted(names)[:4]))
        # also: a geographic token mapped into an org whose canonical name is NOT that token
        absorbed = con.execute(
            "SELECT COUNT(*) FROM org_mapping m JOIN org_canonical c USING (org_id) "
            "WHERE LOWER(TRIM(m.raw_org)) IN (%s) AND LOWER(TRIM(c.name)) <> LOWER(TRIM(m.raw_org))"
            % ",".join("?" * len(GEOGRAPHIC)), tuple(GEOGRAPHIC)).fetchone()[0]
        gate(r, "G11_no_cross_region_merge", not offenders and absorbed == 0,
             f"{len(offenders)} org_ids span multiple state tokens; {absorbed} geographic tokens absorbed "
             f"into differently-named orgs" + (f" e.g. {offenders[:3]}" if offenders else ""),
             spanning=len(offenders), absorbed=absorbed)
    else:
        gate(r, "G11_no_cross_region_merge", False, "org tables absent")

    overall = all(v["passed"] for v in r.values())
    report = {
        "generated_at": datetime.now(IST).strftime("%Y-%m-%dT%H:%M:%S+05:30"),
        "verifier": "claude-code (independent of producing agent)",
        "spec": "CANONICAL_SPEC.md v1.1",
        "gates": r,
        "gates_passed": sum(1 for v in r.values() if v["passed"]),
        "gates_total": len(r),
        "overall_gate_passed": overall,
    }
    OUT.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nOVERALL: {'PASS' if overall else 'FAIL'} "
          f"({report['gates_passed']}/{report['gates_total']})  ->  {OUT}")
    return 0 if overall else 1


if __name__ == "__main__":
    sys.exit(main())
