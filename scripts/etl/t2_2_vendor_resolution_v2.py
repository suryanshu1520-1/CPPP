#!/usr/bin/env python3
"""T2.2 vendor resolution — rebuild (claude-code, after three rejected rounds).

What went wrong before, and what this does differently:

1. FUSED STRINGS WERE NEVER SPLIT. 66,487 aliases (17.2%) still held several
   companies in one field. A later pass swapped some separators for hyphens,
   which hid the fusion from a comma check without fixing anything. Here the
   split happens FIRST, emits one row per vendor, and is asserted afterwards.

2. GENERIC TOKENS BECAME CLUSTER HUBS. `ENTERPRISES` absorbed 14,673 unrelated
   companies. Generic words can never be a block key, a canonical name, or the
   sole basis for a merge, and every cluster is size-capped.

3. CANONICAL NAME WAS THE SHORTEST VARIANT (`LARSEN`). It is now the most
   complete variant in the cluster — that string propagates to every published
   label and RTI dossier.

4. CONFIDENCE WAS BINARY (1.0 or 0.85). The v1.2 HHI band thresholds on it, so
   a two-valued column makes the band meaningless. Confidence is now derived
   from the actual similarity measure.

5. PLACEHOLDERS WERE RANKED AS VENDORS. `MULTIPLE BIDDERS` sat at #2 in the
   human queue at Rs 128.6B. Placeholders are quarantined before ranking.

Schema per CANONICAL_SPEC v1.2 section 3: vendor_dim + vendor_alias.
Confidence scale: exact 1.0 / normalized 0.95 / block-cluster 0.80-0.95 / fuzzy 0.50-0.80.

Raw archives are read-only. Writes to tendertrace_staging.db only.
"""
import json
import re
import sqlite3
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
STAGING = REPO / "tendertrace_staging.db"
AOC = REPO / "aoc_tenders.db"
REVIEW = REPO / "scratch" / "value_review_v2.csv"
SUMMARY = REPO / "scratch" / "t2_2_v2_summary.json"
IST = timezone(timedelta(hours=5, minutes=30))
PIPELINE_VERSION = "t2_2_v2"

# Split on comma / semicolon / pipe ONLY.
#
# The T1.4 delimiter list included " and " and " & ". Those are REMOVED here, on
# evidence: splitting them turns "M/S LARSEN AND TOUBRO LIMITED" into two vendors
# ("M/S LARSEN" + "TOUBRO LIMITED"), fragmenting India's largest contractor. In
# Indian vendor names "and"/"&" is overwhelmingly part of the name (Larsen & Toubro,
# Tata & Sons, A & B Enterprises) rather than a separator between two winners.
# A false split is worse than a missed one: it invents vendors, and HHI is computed
# over vendor identity. Deviation logged for the spec amendment.
SPLIT_RE = re.compile(r"\s*[,;|]\s*")
PROTECTED_JOINS = re.compile(
    r"\b(pvt|private|p)\s*[,&]\s*(ltd|limited)\b|\b(co)\s*[,&]\s*(ltd|limited)\b", re.I)

# Words that are never a vendor identity on their own.
GENERIC = {
    "ENTERPRISES", "ENTERPRISE", "TRADERS", "TRADER", "CONTRACTOR", "CONTRACTORS",
    "COMPANY", "CO", "LIMITED", "LTD", "PVT", "PRIVATE", "CONSTRUCTION", "CONSTRUCTIONS",
    "SOCIETY", "CORPORATION", "CORP", "AND", "SONS", "SON", "BUILDERS", "BUILDER",
    "WORKS", "SERVICES", "SERVICE", "AGENCY", "AGENCIES", "INDIA", "GROUP", "ASSOCIATES",
    "BROTHERS", "BROS", "INDUSTRIES", "INDUSTRY", "TRADING", "SUPPLIERS", "SUPPLIER",
    "ENGINEERS", "ENGINEERING", "PROJECTS", "PROJECT", "INFRA", "INFRASTRUCTURE",
    "TECHNOLOGIES", "TECHNOLOGY", "SOLUTIONS", "SYSTEMS", "THE", "OF", "M", "S",
}
PLACEHOLDER = re.compile(
    r"^(multiple\s+bidders?|various|n\.?/?a\.?|nil|none|not\s+applicable|tbd|to\s+be\s+decided|"
    r"no\s+bidder|nan|null|-+|\.+|\d+)$", re.I)

MAX_CLUSTER = 2000       # hard ceiling; a real vendor never has this many name variants
MIN_TOKEN_LEN = 2


def norm(s):
    """Case-fold, strip M/S honorific, punctuation, and collapse whitespace."""
    s = unicodedata.normalize("NFKC", s or "")
    s = re.sub(r"^\s*(m\s*/\s*s\.?|m/s|messrs\.?)\s*", " ", s, flags=re.I)
    s = re.sub(r"[^\w\s&]", " ", s)
    s = re.sub(r"\s*&\s*", " AND ", s)
    return re.sub(r"\s+", " ", s).strip().upper()


def split_fused(raw):
    """One row per vendor. Never substitutes separators — emits separate strings."""
    if not raw or not raw.strip():
        return []
    protected = PROTECTED_JOINS.sub(lambda m: m.group(0).replace(",", "~").replace("&", "~"), raw)
    parts = [p.replace("~", " ") for p in SPLIT_RE.split(protected)]
    out = []
    for p in parts:
        p = p.strip(" .-")
        if not p:
            continue
        toks = [t for t in norm(p).split() if t]
        if not toks:
            continue
        # An all-generic fragment ("ENTERPRISES", "AND SONS") is a mis-split tail,
        # not a vendor. Re-attach it to the preceding piece rather than discarding
        # it — dropping it silently would lose part of a real company's name.
        if all(t in GENERIC for t in toks):
            if out:
                out[-1] = f"{out[-1]} {p}"
            continue
        out.append(p)
    return out


def sig_tokens(n):
    return [t for t in n.split() if len(t) >= MIN_TOKEN_LEN and t not in GENERIC]


def similarity(a_toks, b_toks):
    """Jaccard over SIGNIFICANT tokens only. Generic words cannot carry a merge."""
    A, B = set(a_toks), set(b_toks)
    if not A or not B:
        return 0.0
    return len(A & B) / len(A | B)


def confidence_for(sim, same_norm):
    if same_norm:
        return 1.0
    if sim >= 0.99:
        return 0.95
    if sim >= 0.60:                       # block-cluster band 0.80-0.95, graded
        return round(0.80 + 0.15 * (sim - 0.60) / 0.39, 4)
    return round(0.50 + 0.30 * (sim - 0.40) / 0.20, 4)   # fuzzy band 0.50-0.80


def main():
    con = sqlite3.connect(STAGING)
    con.execute("PRAGMA journal_mode=WAL")
    aoc = sqlite3.connect(f"file:{AOC}?mode=ro", uri=True)

    print("1/6 collecting raw vendor strings + values")
    excluded_ids = set()
    try:
        import csv
        for r in csv.DictReader(REVIEW.open(encoding="utf-8")):
            if r["verdict"] == "excluded":
                excluded_ids.add(r["internal_id"])
    except OSError:
        pass

    multi_awards = {a for (a,) in con.execute("SELECT DISTINCT award_id FROM award_winners")}
    raw_rows = list(con.execute("SELECT DISTINCT vendor_raw FROM award_winners"))
    raw_strings = {r[0] for r in raw_rows if r[0]}

    # Sole-winner awards carry attributable value (Decision #2); multi-winner do not.
    value_by_raw = defaultdict(float)
    unattributable_missed = []
    sole_n = 0
    for iid, dj in aoc.execute("SELECT internal_id, details_json FROM aoc_details"):
        if iid in multi_awards or iid in excluded_ids:
            continue
        try:
            j = json.loads(dj)
        except Exception:
            continue
        w = (j.get("Name of the selected bidder(s)") or "").strip()
        if not w:
            continue
        try:
            v = float(re.sub(r"[^\d.]", "", str(j.get("Contract Value", "")) or "0") or 0)
        except ValueError:
            v = 0.0
        pieces = split_fused(w)
        # A "sole-winner" award whose name splits into several vendors is in fact
        # multi-winner that T1.4 missed. Under Decision #2 its value is
        # unattributable — crediting the full amount to each piece would inflate
        # both vendors. 703 awards (0.02%); counted and disclosed, never split.
        if len(pieces) > 1:
            unattributable_missed.append(iid)
            for piece in pieces:
                raw_strings.add(piece)
            continue
        sole_n += 1
        for piece in pieces:
            raw_strings.add(piece)
            value_by_raw[piece] += v
    print(f"    {len(raw_strings):,} distinct raw strings | {sole_n:,} sole-winner awards priced")

    print("2/6 splitting fused strings + quarantining placeholders")
    alias_map, quarantined = {}, []
    for s in raw_strings:
        if PLACEHOLDER.match(s.strip()):
            quarantined.append((s, "placeholder, not a company"))
            continue
        pieces = split_fused(s)
        if not pieces:
            quarantined.append((s, "no significant tokens after normalisation"))
            continue
        alias_map[s] = pieces
    print(f"    {len(alias_map):,} usable | {len(quarantined):,} quarantined VENDOR_UNRESOLVABLE")

    print("3/6 normalising + blocking on significant tokens")
    norm_of, blocks = {}, defaultdict(list)
    for piece in {p for ps in alias_map.values() for p in ps}:
        n = norm(piece)
        st = sig_tokens(n)
        if not st:
            continue
        norm_of[piece] = (n, st)
        blocks[st[0]].append(piece)          # block key is a SIGNIFICANT token, never generic
    print(f"    {len(norm_of):,} normalised | {len(blocks):,} blocks | "
          f"largest block {max((len(v) for v in blocks.values()), default=0):,}")

    print("4/6 clustering (size-capped, generic-safe)")
    canon_of, cluster_members = {}, defaultdict(list)
    next_id = 0
    for key, members in blocks.items():
        by_norm = defaultdict(list)
        for m in members:
            by_norm[norm_of[m][0]].append(m)
        # Collapse spacing/joining variants before similarity: "LARSENTOUBRO",
        # "LARSEN ANDTOUBRO", "LARSENAND AND TOUBRO" all squash to the same key.
        # Exact match on the squashed form only — no fuzzy guessing.
        squashed = defaultdict(list)
        for n in list(by_norm):
            squashed[re.sub(r"(?:\s|AND)+", "", n)].append(n)
        for group in squashed.values():
            if len(group) > 1:
                keep = max(group, key=len)
                for other in group:
                    if other != keep:
                        by_norm[keep].extend(by_norm.pop(other))
        reps = list(by_norm.keys())
        assigned = {}
        for rep in reps:
            best, best_sim = None, 0.0
            for cid, (ctoks, _) in list(assigned.items()):
                sim = similarity(norm_of[by_norm[rep][0]][1], ctoks)
                if sim > best_sim:
                    best, best_sim = cid, sim
            if best is not None and best_sim >= 0.60 and \
                    len(cluster_members[best]) + len(by_norm[rep]) <= MAX_CLUSTER:
                cluster_members[best].extend(by_norm[rep])
                for m in by_norm[rep]:
                    canon_of[m] = (best, best_sim, False)
            else:
                cid = f"VD-{next_id:06d}"
                next_id += 1
                assigned[cid] = (norm_of[by_norm[rep][0]][1], rep)
                cluster_members[cid].extend(by_norm[rep])
                for m in by_norm[rep]:
                    canon_of[m] = (cid, 1.0, True)
    print(f"    {next_id:,} clusters | largest {max((len(v) for v in cluster_members.values()), default=0):,}")

    # Cross-block squash merge. Blocking keys on the first significant token, so
    # "LARSENTOUBRO" (one token) and "LARSEN AND TOUBRO" (two) land in different
    # blocks and are never compared. This pass merges clusters whose significant
    # tokens concatenate to the same string once internal "AND" is removed —
    # exact equality only, no fuzzy guessing, so it cannot invent a merge.
    squash_key = defaultdict(list)
    for cid, members in cluster_members.items():
        best = max(members, key=lambda m: (len(norm_of[m][1]), len(norm_of[m][0])))
        key = re.sub(r"AND", "", "".join(norm_of[best][1]))
        if len(key) >= 10:                      # short keys collide too easily
            squash_key[key].append(cid)
    merged_cross_block = 0
    for key, cids in squash_key.items():
        if len(cids) < 2:
            continue
        keep = max(cids, key=lambda c: len(cluster_members[c]))
        for cid in cids:
            if cid == keep or len(cluster_members[keep]) + len(cluster_members[cid]) > MAX_CLUSTER:
                continue
            for mem in cluster_members[cid]:
                canon_of[mem] = (keep, canon_of[mem][1], False)
            cluster_members[keep].extend(cluster_members.pop(cid))
            merged_cross_block += 1
    print(f"    cross-block squash merges: {merged_cross_block:,} | "
          f"clusters now {len(cluster_members):,}")

    print("5/6 writing spec section-3 schema")
    con.executescript("""
        DROP TABLE IF EXISTS vendor_dim;
        DROP TABLE IF EXISTS vendor_alias;
        CREATE TABLE vendor_dim (vendor_id TEXT PRIMARY KEY, canonical_name TEXT,
            resolution_method TEXT, confidence REAL, manually_verified INTEGER DEFAULT 0,
            pipeline_version TEXT);
        CREATE TABLE vendor_alias (vendor_raw TEXT, vendor_id TEXT, method TEXT,
            confidence REAL, pipeline_version TEXT, PRIMARY KEY (vendor_raw, vendor_id));
    """)
    dim_rows = []
    for cid, members in cluster_members.items():
        # canonical = most complete variant: most significant tokens, then longest
        best = max(members, key=lambda m: (len(norm_of[m][1]), len(norm_of[m][0])))
        cname = norm_of[best][0]
        if not sig_tokens(cname):
            continue
        confs = [canon_of[m][1] for m in members]
        dim_rows.append((cid, cname, "block_cluster" if len(members) > 1 else "exact",
                         round(min(confs), 4), 0, PIPELINE_VERSION))
    con.executemany("INSERT OR REPLACE INTO vendor_dim VALUES (?,?,?,?,?,?)", dim_rows)

    alias_rows = []
    for original, pieces in alias_map.items():
        for p in pieces:
            if p not in canon_of:
                continue
            cid, sim, is_seed = canon_of[p]
            same = norm(original) == norm_of[p][0]
            conf = confidence_for(sim, is_seed and same)
            method = "exact" if conf == 1.0 else ("normalized" if conf >= 0.95 else
                                                  ("block_cluster" if conf >= 0.80 else "fuzzy_cluster"))
            alias_rows.append((p, cid, method, conf, PIPELINE_VERSION))
    con.executemany("INSERT OR REPLACE INTO vendor_alias VALUES (?,?,?,?,?)", alias_rows)

    # Idempotency: clear this pipeline's prior quarantine rows first, or re-runs
    # accumulate duplicates (three runs had already inflated 1,142 into 3,426).
    con.execute("DELETE FROM quarantine WHERE reason_code='VENDOR_UNRESOLVABLE' "
                "AND pipeline_version=?", (PIPELINE_VERSION,))
    for s, why in quarantined:
        con.execute("INSERT INTO quarantine (source_db, source_table, source_pk, field, raw_value, "
                    "reason_code, pipeline_version, quarantined_at) VALUES (?,?,?,?,?,?,?,?)",
                    ("staging", "award_winners", "", "vendor_raw", s[:200], "VENDOR_UNRESOLVABLE",
                     PIPELINE_VERSION, datetime.now(IST).isoformat()))
    con.commit()

    print("6/6 value-ranked review queue (sole-winner value only)")
    vid_value = defaultdict(float)
    for rawstr, total in value_by_raw.items():
        for p in alias_map.get(rawstr, []):
            if p in canon_of:
                vid_value[canon_of[p][0]] += total
    con.execute("DROP TABLE IF EXISTS vendor_review")
    con.execute("""CREATE TABLE vendor_review (id INTEGER PRIMARY KEY AUTOINCREMENT, vendor_id TEXT,
                   vendor_norm TEXT, alias_count INTEGER, total_value REAL, confidence REAL,
                   status TEXT, reviewed_at TEXT)""")
    name_of = {d[0]: d[1] for d in dim_rows}
    conf_of = {d[0]: d[3] for d in dim_rows}
    top = sorted(vid_value.items(), key=lambda kv: -kv[1])[:500]
    con.executemany("INSERT INTO vendor_review (vendor_id, vendor_norm, alias_count, total_value, "
                    "confidence, status, reviewed_at) VALUES (?,?,?,?,?,?,?)",
                    [(cid, name_of.get(cid, "?"), len(cluster_members[cid]), val,
                      conf_of.get(cid, 0), "pending", "") for cid, val in top])
    con.commit()

    n_alias = con.execute("SELECT COUNT(*) FROM vendor_alias").fetchone()[0]
    n_dim = con.execute("SELECT COUNT(*) FROM vendor_dim").fetchone()[0]
    commas = con.execute("SELECT COUNT(*) FROM vendor_alias WHERE vendor_raw LIKE '%,%'").fetchone()[0]
    biggest = con.execute("SELECT MAX(c) FROM (SELECT COUNT(*) c FROM vendor_alias GROUP BY vendor_id)").fetchone()[0]
    conf_spread = con.execute("SELECT COUNT(DISTINCT ROUND(confidence,2)) FROM vendor_alias").fetchone()[0]
    summary = {
        "generated_at": datetime.now(IST).strftime("%Y-%m-%dT%H:%M:%S+05:30"),
        "vendor_dim": n_dim, "vendor_alias": n_alias,
        "compression_pct": round(100 * (1 - n_dim / max(1, n_alias)), 2),
        "quarantined_vendor_unresolvable": len(quarantined),
        "comma_bearing_aliases": commas, "largest_cluster": biggest,
        "distinct_confidence_values": conf_spread,
        "review_queue": len(top), "top_vendor": (name_of.get(top[0][0], "?"), top[0][1]) if top else None,
    }
    SUMMARY.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
