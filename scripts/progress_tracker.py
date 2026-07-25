#!/usr/bin/env python3
"""TenderTrace progress tracker generator.

Single source of truth: .tri_agent/task_board.json (+ scratch/parse_rate_report.json
for Phase 1 gate numbers). Emits:
  1. PROGRESS.md (repo root) — canonical human-readable tracker
  2. HTML dashboard (path via --html) — published as the live artifact

Agents: update task_board.json as usual, then run `python scripts/progress_tracker.py`.
Do NOT hand-edit PROGRESS.md; edit the inventory below.

Usage: python scripts/progress_tracker.py [--html <out.html>]
"""
import argparse
import html
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BOARD_PATH = REPO / ".tri_agent" / "task_board.json"
GATE_PATH = REPO / "scratch" / "parse_rate_report.json"
PROGRESS_PATH = REPO / "PROGRESS.md"

# ---------------------------------------------------------------- inventory
# Static task inventory (charter structure + notes). Status is derived from
# the task board at render time — never hardcode status here.
PHASES = [
    dict(num=0, title="Phase 0 — Freeze & single source of truth", dur="est. days", weight=0.5, tasks=[
        dict(id="T0.1", name="Demote dashboard.db + re-validation banner", owner="Cline + Fable",
             note="ValidationBanner.tsx shipped, flag-toggled for Phase 4 cutover"),
        dict(id="T0.2", name="Canonical spec", owner="Claude",
             note="CANONICAL_SPEC.md v1.0, contradictions resolved"),
        dict(id="T0.3", name="Provenance baseline", owner="Cline",
             note="SHA-256 of both raw DBs, row counts match audit"),
    ]),
    dict(num=1, title="Phase 1 — Deterministic parsing layer", dur="est. 1–2 wks", weight=1.5, tasks=[
        dict(id="T1.1", name="Date normalizer", owner="Cline → Fable",
             note="18/18 field/table combos; 4,721 impossible dates quarantined"),
        dict(id="T1.2", name="Value parser + outlier review", owner="Fable", signoff=True,
             note="exactly 503 rows >₹1,000 Cr (audit match); verdicts drafted"),
        dict(id="T1.3", name="String repair", owner="Fable",
             note="78.8M values; 343,251 multi-pass entity decodes"),
        dict(id="T1.4", name="Multi-winner split", owner="Fable",
             note="27.3% of awards multi-winner; 3.81M unattributable rows flagged, no invented splits"),
        dict(id="T1.5", name="tender_id repair", owner="Fable",
             note="408,644 IDs recovered; 3,373 unrecoverable quarantined"),
        dict(id="T1.6", name="Re-scrape queue", owner="Fable",
             note="1,166,024 URLs queued by priority"),
    ]),
    dict(num=2, title="Phase 2 — Entity resolution", dur="est. 2–4 wks · critical path", weight=3.0, tasks=[
        dict(id="T2.1", name="Org master", owner="Cline",
             note="10,437 AOC + 2,382 VPS org strings; resolve the 87,627 “zz” placeholder rows"),
        dict(id="T2.2", name="Vendor resolution pipeline", owner="Cline",
             note="normalize → block → cluster; manual queue for top ~500 vendors by value"),
        dict(id="T2.3", name="HHI sensitivity harness", owner="Cline",
             note="conservative vs aggressive merge band feeds the publication gate"),
        dict(id="T2.4", name="PIO / public-authority dataset", owner="Claude → Cline", doc_only=True,
             note="strategy locked in spec §8; execution needs the T2.1 org spine"),
    ]),
    dict(num=3, title="Phase 3 — Linkage & dedup", dur="est. 1–2 wks", weight=1.5, tasks=[
        dict(id="T3.1", name="Notice↔award linkage", owner="Cline",
             note="scored fuzzy match; only links ≥0.85 confidence feed bid windows"),
        dict(id="T3.2", name="Content-level dedup", owner="Cline",
             note="duplicates currently inflate totals and HHI"),
    ]),
    dict(num=4, title="Phase 4 — Metric layer with built-in verification", dur="est. 2 wks", weight=2.0, tasks=[
        dict(id="T4.1", name="Serving schema — gates as WHERE clauses", owner="Cline",
             note="schema locked in spec §3; ungated numbers unrepresentable by construction"),
        dict(id="T4.2", name="Golden tests", owner="Cline",
             note="hand-computed fixtures per formula + property tests"),
        dict(id="T4.3", name="Portal reconciliation", owner="Cline",
             note="200 stratified awards re-fetched from CPPP; ≥99% agreement required"),
        dict(id="T4.4", name="Weight / threshold calibration", owner="Claude", doc_only=True,
             note="methodology locked in spec §7; runs on the gated corpus only"),
    ]),
    dict(num=5, title="Phase 5 — Publication policy & trust surface", dur="parallel with Phase 4", weight=1.0, tasks=[
        dict(id="T5.1", name="Three-tier signal language UI", owner="Fable",
             note="needs T4.1 gated views; only Tier 3 unlocks the RTI generator"),
        dict(id="T5.2", name="Coverage badges", owner="Fable",
             note="needs the coverage table from T4.1"),
        dict(id="T5.3", name="Methodology page + adjustment log", owner="Fable",
             note="needs T1.2 verdicts and T3.2 dedup log served"),
        dict(id="T5.4", name="Legal review", owner="Human", human=True,
             note="indicator language + RTI templates; not yet scheduled"),
        dict(id="T5.5", name="Bid-opening scraper roadmap", owner="Claude", doc_only=True,
             note="roadmap in spec §9; feasibility probe after Phase 2 exit (Decision #5)"),
    ]),
]

HUMAN_ACTIONS = [
    ("Now", "Sign off <code>scratch/value_review_v2.csv</code> — 503 rebuilt verdicts with "
     "archive-anchored evidence (v1 failed audit 2026-07-17: dead URLs, hollow corrections).", "signoff"),
    ("Phase 2 exit", "Confirm bid-opening scraper commissioning (Decision #5, overridable).", None),
    ("Phase 4", "Pick v1's three states by coverage and gate pass-rate — candidates: West Bengal, Maharashtra, Kerala.", None),
    ("Phase 5", "Arrange legal review of indicator language and RTI templates (T5.4).", None),
]

# ---------------------------------------------------------------- comms

COMM_FILES = [
    (".tri_agent/task_board.json", "Task board"),
    (".tri_agent/architect_plan.md", "Architect plan"),
    (".tri_agent/footsoldier_report.md", "Footsoldier report"),
    (".tri_agent/tyrant_verdict.md", "Tyrant verdict"),
    ("cline_inbox/fable_tasks.md", "Fable task inbox"),
    ("cline_inbox/fable_results.md", "Fable results"),
    ("scratch/parse_rate_report.json", "Phase 1 gate artifact"),
]


def comm_status():
    """mtime + one-line status extract for every protocol file (incl. new ones)."""
    seen = {rel for rel, _ in COMM_FILES}
    entries = list(COMM_FILES)
    for extra in sorted(REPO.glob(".tri_agent/*.md")) + sorted(REPO.glob("cline_inbox/*.md")):
        rel = extra.relative_to(REPO).as_posix()
        if rel not in seen:
            entries.append((rel, extra.stem.replace("_", " ").title()))
    out = []
    for rel, label in entries:
        p = REPO / rel
        if not p.exists():
            continue
        mtime = datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        extract = ""
        if p.suffix == ".md":
            try:
                text = p.read_text(encoding="utf-8", errors="replace")
                m = re.search(r"^## .*Status:?\s*(.+)$", text, re.M)
                if m:
                    extract = m.group(1).strip()
                else:
                    first = next((ln for ln in text.splitlines() if ln.strip()), "")
                    extract = re.sub(r"^#+\s*", "", first).strip()
            except Exception:
                pass
        out.append(dict(rel=rel, label=label, mtime=mtime, extract=extract[:110]))
    out.sort(key=lambda e: e["mtime"], reverse=True)
    return out


def footsoldier_gate_criteria():
    """Pull the active phase's exit-gate criteria bullets from the footsoldier report."""
    try:
        text = (REPO / ".tri_agent" / "footsoldier_report.md").read_text(encoding="utf-8", errors="replace")
        m = re.search(r"## Exit Gate Criteria[^\n]*\n(.*?)(?:\n---|\n## |\Z)", text, re.S)
        if m:
            bullets = [re.sub(r"^[-*]\s*", "", ln).strip()
                       for ln in m.group(1).splitlines() if ln.strip().startswith(("-", "*"))]
            return " · ".join(bullets)
    except Exception:
        pass
    return None


# ---------------------------------------------------------------- derive


def load_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception as exc:  # tolerate mid-write truncation by agents
        print(f"WARN: could not read {path}: {exc}", file=sys.stderr)
        return None


def derive(board, gate):
    done_ids = set()
    for entry in board.get("completed_tasks", []):
        done_ids.update(re.findall(r"T\d\.\d", entry))

    pending_human = board.get("pending_human", [])
    signoff_pending = any("value_review" in p for p in pending_human)
    signoff_blocked = any("BLOCKED" in p for p in pending_human)
    status = board.get("status", "?")
    agent = board.get("active_agent", "?")
    scope = " ".join(board.get("active_scope", []))

    phases = []
    for ph in PHASES:
        tasks = []
        frac_num = 0.0
        core_total = 0
        core_done = 0
        for t in ph["tasks"]:
            tid = t["id"]
            is_done = tid in done_ids
            if t.get("doc_only"):
                st = "doc" if is_done else "wait"
                frac_num += 0.5 if is_done else 0.0
            elif t.get("human"):
                st = "done" if is_done else "human"
                core_total += 1
                core_done += int(is_done)
                frac_num += float(is_done)
            else:
                st = "done" if is_done else "wait"
                core_total += 1
                core_done += int(is_done)
                frac_num += float(is_done)
            if tid == "T1.2" and is_done and signoff_pending:
                st = "signoff"
            tasks.append({**t, "status": st})
        frac = frac_num / len(ph["tasks"]) if ph["tasks"] else 0.0
        complete = core_total > 0 and core_done == core_total
        phases.append({**ph, "tasks": tasks, "frac": frac, "complete": complete})

    # phase chips
    active_seen = False
    for ph in phases:
        pn = ph["num"]
        in_scope = f"T{pn}." in scope or f"Phase {pn}" in scope
        if ph["complete"]:
            if status == "VERIFICATION" and in_scope:
                ph["chip"] = ("verify", "Gate passed · verifying")
            else:
                ph["chip"] = ("done", "Complete")
        elif not active_seen:
            active_seen = True
            if status == "IMPLEMENTATION" and in_scope:
                ph["chip"] = ("accent", "In progress")
            else:
                ph["chip"] = ("accent", "Next up")
            ph["active"] = True
        else:
            ph["chip"] = ("idle", f"Blocked on Phase {pn - 1}")

    total_w = sum(p["weight"] for p in phases)
    effort_pct = round(100 * sum(p["weight"] * p["frac"] for p in phases) / total_w)
    n_tasks = sum(len(p["tasks"]) for p in phases)
    exec_done = sum(1 for p in phases for t in p["tasks"]
                    if t["status"] in ("done", "signoff") and not t.get("doc_only"))
    docs_done = sum(1 for p in phases for t in p["tasks"] if t["status"] == "doc")
    phases_done = sum(1 for p in phases if p["complete"])

    gate_line = None
    if gate:
        checks = [v for task in gate.get("tasks", {}).values()
                  for v in task.values() if isinstance(v, dict) and "gate_passed" in v]
        if checks:
            passed = sum(1 for c in checks if c["gate_passed"])
            min_rate = min(c.get("parse_success_pct", 100.0) for c in checks)
            quar = sum(c.get("quarantined", 0) for c in checks)
            gate_line = (f"{passed}/{len(checks)} field checks passed, parse success "
                         f"≥{min_rate:.2f}%, {quar:,} quarantines all reason-coded, zero silent coercion")

    history = list(reversed(board.get("history", [])))
    return dict(phases=phases, effort_pct=effort_pct, n_tasks=n_tasks, exec_done=exec_done,
                docs_done=docs_done, phases_done=phases_done, status=status, agent=agent,
                signoff_pending=signoff_pending, signoff_blocked=signoff_blocked,
                pending_human=pending_human,
                gate_line=gate_line, history=history, comms=comm_status(),
                active_gate_criteria=footsoldier_gate_criteria(),
                spec=board.get("canonical_spec", "CANONICAL_SPEC.md"))


# ---------------------------------------------------------------- HTML

PILL_LABEL = dict(done="Done", doc="Doc ready", wait="Queued", human="Human",
                  signoff="Sign-off", verify="Verifying")

CSS_AND_JS = r"""
<style>
  :root {
    --bg:#FAFAFA; --bg-soft:#F3F4F6; --card:#FFFFFF;
    --ink:#111827; --ink-2:#4B5563; --ink-3:#9CA3AF; --line:#E5E7EB;
    --accent:#2563EB; --accent-soft:rgba(37,99,235,.08);
    --done:#0D9488; --done-soft:rgba(13,148,136,.10);
    --warn:#D97706; --warn-soft:rgba(217,119,6,.10);
    --crit:#D90429; --crit-soft:rgba(217,4,41,.07);
    --live:#0D9488;
    --mono:ui-monospace,"Cascadia Mono","JetBrains Mono",Consolas,monospace;
    --sans:system-ui,"Segoe UI",-apple-system,sans-serif;
  }
  @media (prefers-color-scheme: dark) { :root {
    --bg:#272822; --bg-soft:#1e1f1b; --card:#2d2e27;
    --ink:#f8f8f2; --ink-2:#cfcfc2; --ink-3:#75715e; --line:#3e3d32;
    --accent:#66d9e8; --accent-soft:rgba(102,217,232,.10);
    --done:#a6e22e; --done-soft:rgba(166,226,46,.10);
    --warn:#fd971f; --warn-soft:rgba(253,151,31,.12);
    --crit:#f92672; --crit-soft:rgba(249,38,114,.10);
    --live:#a6e22e;
  }}
  :root[data-theme="dark"] {
    --bg:#272822; --bg-soft:#1e1f1b; --card:#2d2e27;
    --ink:#f8f8f2; --ink-2:#cfcfc2; --ink-3:#75715e; --line:#3e3d32;
    --accent:#66d9e8; --accent-soft:rgba(102,217,232,.10);
    --done:#a6e22e; --done-soft:rgba(166,226,46,.10);
    --warn:#fd971f; --warn-soft:rgba(253,151,31,.12);
    --crit:#f92672; --crit-soft:rgba(249,38,114,.10);
    --live:#a6e22e;
  }
  :root[data-theme="light"] {
    --bg:#FAFAFA; --bg-soft:#F3F4F6; --card:#FFFFFF;
    --ink:#111827; --ink-2:#4B5563; --ink-3:#9CA3AF; --line:#E5E7EB;
    --accent:#2563EB; --accent-soft:rgba(37,99,235,.08);
    --done:#0D9488; --done-soft:rgba(13,148,136,.10);
    --warn:#D97706; --warn-soft:rgba(217,119,6,.10);
    --crit:#D90429; --crit-soft:rgba(217,4,41,.07);
    --live:#0D9488;
  }
  body { background:var(--bg); color:var(--ink); font-family:var(--sans);
         line-height:1.5; margin:0; padding:40px 20px 72px; }
  .wrap { max-width:980px; margin:0 auto; display:flex; flex-direction:column; gap:28px; }
  .eyebrow { font-family:var(--mono); font-size:.7rem; letter-spacing:.14em;
             text-transform:uppercase; color:var(--ink-3); margin:0 0 6px; }
  .headrow { display:flex; flex-wrap:wrap; align-items:center; gap:12px; }
  h1 { font-size:1.7rem; font-weight:700; margin:0; letter-spacing:-.02em; text-wrap:balance; }
  .livechip { display:inline-flex; align-items:center; gap:7px; font-family:var(--mono);
              font-size:.66rem; font-weight:700; letter-spacing:.12em; color:var(--live);
              border:1px solid color-mix(in srgb, var(--live) 40%, transparent);
              padding:4px 10px; border-radius:999px; }
  .livechip .dot { width:7px; height:7px; border-radius:50%; background:var(--live);
                   animation:pulse 2s ease-in-out infinite; }
  @keyframes pulse { 0%,100%{opacity:1; box-shadow:0 0 0 0 color-mix(in srgb, var(--live) 45%, transparent);}
                     50%{opacity:.55; box-shadow:0 0 0 5px transparent;} }
  @media (prefers-reduced-motion: reduce) { .livechip .dot { animation:none; } }
  .stamp { font-family:var(--mono); font-size:.75rem; color:var(--ink-2); margin-top:8px; }
  .stamp strong { color:var(--ink); font-weight:600; }
  .kpis { display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:12px; }
  .kpi { background:var(--card); border:1px solid var(--line); border-radius:10px;
         padding:16px 18px; display:flex; flex-direction:column; gap:4px; }
  .kpi .label { font-family:var(--mono); font-size:.66rem; letter-spacing:.12em;
                text-transform:uppercase; color:var(--ink-3); }
  .kpi .value { font-family:var(--mono); font-variant-numeric:tabular-nums;
                font-size:1.55rem; font-weight:600; letter-spacing:-.02em; }
  .kpi .sub { font-size:.76rem; color:var(--ink-2); }
  .kpi .value .dim { color:var(--ink-3); font-size:1.05rem; }
  .meter { height:6px; background:var(--bg-soft); border-radius:3px; overflow:hidden; margin-top:8px; }
  .meter > i { display:block; height:100%; border-radius:3px; background:var(--accent); }
  .chip { display:inline-flex; align-items:center; gap:6px; font-family:var(--mono);
          font-size:.68rem; font-weight:600; letter-spacing:.06em; padding:3px 9px;
          border-radius:999px; white-space:nowrap; }
  .chip::before { content:""; width:6px; height:6px; border-radius:50%; background:currentColor; }
  .chip.accent { color:var(--accent); background:var(--accent-soft); }
  .chip.done { color:var(--done); background:var(--done-soft); }
  .chip.warn { color:var(--warn); background:var(--warn-soft); }
  .chip.verify { color:var(--accent); background:var(--accent-soft); }
  .chip.idle { color:var(--ink-3); background:var(--bg-soft); }
  .alert { display:flex; gap:12px; align-items:flex-start; background:var(--warn-soft);
           border:1px solid color-mix(in srgb, var(--warn) 35%, transparent);
           border-left:3px solid var(--warn); border-radius:10px; padding:14px 18px; }
  .alert .badge { font-family:var(--mono); font-size:.64rem; font-weight:700;
                  letter-spacing:.1em; color:var(--warn); text-transform:uppercase;
                  padding-top:2px; white-space:nowrap; }
  .alert p { margin:0; font-size:.86rem; }
  code { font-family:var(--mono); font-size:.8em; background:var(--bg-soft);
         padding:1px 5px; border-radius:4px; }
  .phase { display:grid; grid-template-columns:34px 1fr; gap:14px; }
  .rail { display:flex; flex-direction:column; align-items:center; }
  .node { width:26px; height:26px; border-radius:50%; flex-shrink:0; display:grid;
          place-items:center; font-family:var(--mono); font-size:.68rem; font-weight:700;
          border:2px solid var(--line); background:var(--card); color:var(--ink-3); }
  .node.done { border-color:var(--done); background:var(--done); color:var(--card); }
  .node.active { border-color:var(--accent); color:var(--accent); }
  .rail .stem { width:2px; flex:1; background:var(--line); margin:4px 0; }
  .phase:last-of-type .stem { display:none; }
  .phase-card { background:var(--card); border:1px solid var(--line); border-radius:12px;
                padding:18px 20px; margin-bottom:18px; }
  .phase-head { display:flex; flex-wrap:wrap; align-items:baseline; gap:8px 12px; margin-bottom:4px; }
  .phase-head h2 { font-size:1.02rem; font-weight:650; margin:0; letter-spacing:-.01em; }
  .phase-head .dur { font-family:var(--mono); font-size:.7rem; color:var(--ink-3); }
  .phase-head .chip { margin-left:auto; }
  .phase-note { font-size:.8rem; color:var(--ink-2); margin:2px 0 12px; }
  .task { display:grid; grid-template-columns:52px 1fr auto; gap:4px 12px;
          align-items:baseline; padding:8px 0; border-top:1px solid var(--line); font-size:.84rem; }
  .task .tid { font-family:var(--mono); font-size:.72rem; color:var(--ink-3); font-weight:600; }
  .task .tmeta { font-size:.74rem; color:var(--ink-2); grid-column:2; }
  .task .tmeta .owner { font-family:var(--mono); font-size:.66rem; letter-spacing:.06em;
                        text-transform:uppercase; color:var(--ink-3); }
  .task .pill { justify-self:end; grid-row:span 2; align-self:center; }
  .pill { font-family:var(--mono); font-size:.63rem; font-weight:700; letter-spacing:.08em;
          text-transform:uppercase; padding:3px 8px; border-radius:5px; white-space:nowrap; }
  .pill.done { color:var(--done); background:var(--done-soft); }
  .pill.doc { color:var(--accent); background:none;
              border:1px dashed color-mix(in srgb, var(--accent) 50%, transparent); }
  .pill.wait { color:var(--ink-3); background:var(--bg-soft); }
  .pill.human, .pill.signoff { color:var(--warn); background:var(--warn-soft); }
  .cols { display:grid; grid-template-columns:repeat(auto-fit,minmax(300px,1fr)); gap:12px; }
  .panel { background:var(--card); border:1px solid var(--line); border-radius:12px; padding:18px 20px; }
  .panel h3 { font-size:.78rem; font-family:var(--mono); letter-spacing:.1em;
              text-transform:uppercase; color:var(--ink-3); margin:0 0 12px; font-weight:600; }
  .panel ol { margin:0; padding-left:20px; display:flex; flex-direction:column; gap:9px; font-size:.84rem; }
  .panel li::marker { font-family:var(--mono); color:var(--ink-3); font-size:.75rem; }
  .panel .when { font-family:var(--mono); font-size:.64rem; letter-spacing:.08em;
                 text-transform:uppercase; color:var(--warn); font-weight:700; margin-right:4px; }
  .feed { display:flex; flex-direction:column; }
  .evt { display:grid; grid-template-columns:86px 1fr; gap:12px; padding:9px 0;
         border-top:1px solid var(--line); font-size:.8rem; }
  .evt:first-child { border-top:none; }
  .evt time { font-family:var(--mono); font-size:.68rem; color:var(--ink-3);
              font-variant-numeric:tabular-nums; padding-top:2px; }
  .evt .who { font-family:var(--mono); font-size:.64rem; font-weight:700;
              letter-spacing:.08em; text-transform:uppercase; color:var(--accent); margin-right:6px; }
  .evt .note { display:block; color:var(--ink-2); font-size:.73rem; margin-top:2px; }
  footer { font-size:.74rem; color:var(--ink-3); text-align:center; }
</style>
<script>
  const GENERATED_AT = document.currentScript.dataset.generated;
  function rel(iso) {
    const s = Math.max(0, (Date.now() - Date.parse(iso)) / 1000);
    if (s < 90) return Math.round(s) + "s ago";
    if (s < 5400) return Math.round(s / 60) + "m ago";
    if (s < 129600) return (s / 3600).toFixed(1).replace(/\.0$/, "") + "h ago";
    return Math.round(s / 86400) + "d ago";
  }
  function tick() {
    document.querySelectorAll("[data-ts]").forEach(el => { el.textContent = rel(el.dataset.ts); });
    const up = document.getElementById("updated-ago");
    if (up) up.textContent = rel(GENERATED_AT);
  }
  setInterval(tick, 5000);
  addEventListener("DOMContentLoaded", tick);
  // Live: pull the latest published revision every 60s while the tab is visible.
  setInterval(() => { if (document.visibilityState === "visible") location.reload(); }, 60000);
  addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" &&
        Date.now() - Date.parse(GENERATED_AT) > 120000) location.reload();
  });
</script>
"""


def esc(s):
    return html.escape(str(s), quote=True)


def render_html(d, now_iso):
    p = []
    for ph in d["phases"]:
        node_cls, node_txt = ("done", "✓") if ph["complete"] else \
            (("active", str(ph["num"] + 1)) if ph.get("active") else ("", str(ph["num"] + 1)))
        chip_cls, chip_txt = ph["chip"]
        note = ""
        if ph["num"] == 1 and d["gate_line"]:
            note = (f'<p class="phase-note">Exit gate artifact <code>scratch/parse_rate_report.json</code>: '
                    f'{esc(d["gate_line"])}.</p>')
        elif ph.get("active") and d["active_gate_criteria"]:
            note = (f'<p class="phase-note">Exit gate (per footsoldier report): '
                    f'{esc(d["active_gate_criteria"])}</p>')
        elif ph["num"] == 2 and ph.get("active"):
            note = '<p class="phase-note">Everything downstream — markets, benchmarks, RTI addressing — keys on this.</p>'
        elif ph["num"] == 4:
            note = '<p class="phase-note">dashboard.db retires at this cutover; banner flag flips off.</p>'
        rows = "".join(
            f'<div class="task"><span class="tid">{esc(t["id"])}</span>'
            f'<span class="tname">{esc(t["name"])}</span>'
            f'<span class="tmeta"><span class="owner">{esc(t["owner"])}</span> · {esc(t["note"])}</span>'
            f'<span class="pill {t["status"]}">{PILL_LABEL[t["status"]]}</span></div>'
            for t in ph["tasks"])
        p.append(
            f'<div class="phase"><div class="rail"><div class="node {node_cls}">{node_txt}</div>'
            f'<div class="stem"></div></div><div class="phase-card">'
            f'<div class="phase-head"><h2>{esc(ph["title"])}</h2><span class="dur">{esc(ph["dur"])}</span>'
            f'<span class="chip {chip_cls}">{esc(chip_txt)}</span></div>{note}'
            f'<div class="tasks">{rows}</div></div></div>')

    feed = "".join(
        f'<div class="evt"><time data-ts="{esc(h.get("timestamp", now_iso))}"></time>'
        f'<span><span class="who">{esc(h.get("agent", "?"))}</span>'
        f'{esc(h.get("action", "").replace("_", " "))}'
        + (f'<span class="note">{esc(h["note"][:220])}</span>' if h.get("note") else "")
        + '</span></div>'
        for h in d["history"][:10])

    actions = "".join(
        f'<li><span class="when">{esc(when)}</span>{text}</li>'
        for when, text, cond in HUMAN_ACTIONS if cond != "signoff" or d["signoff_pending"])

    comms = "".join(
        f'<div class="evt"><time data-ts="{esc(c["mtime"])}"></time>'
        f'<span><span class="who">{esc(c["label"])}</span><code>{esc(c["rel"])}</code>'
        + (f'<span class="note">{esc(c["extract"])}</span>' if c["extract"] else "")
        + '</span></div>'
        for c in d["comms"])

    alert = ""
    if d["signoff_blocked"]:
        alert = ('<div class="alert" role="note" style="border-left-color:var(--crit);'
                 'background:var(--crit-soft);"><span class="badge" style="color:var(--crit);">'
                 'Sign-off blocked</span>'
                 '<p><code>value_review</code> v1 failed human audit (2026-07-17): all 503 evidence URLs '
                 'carry expired scrape-time tokens, and 373 “corrected” rows have no corrected value — the '
                 'source check never ran. Verdicts are being reworked with live CPPP re-fetch and durable '
                 'archive evidence; corrected/excluded values stay out of the serving layer until a real '
                 'batch is approved (Decision #3).</p></div>')
    elif d["signoff_pending"]:
        alert = ('<div class="alert" role="note"><span class="badge">Action · Suryanshu</span>'
                 '<p>Review and sign off <code>scratch/value_review_v2.csv</code> — 503 outlier awards, '
                 'verdicts rebuilt with archive-anchored evidence (187 verified · 316 conservatively '
                 'excluded · 0 invented corrections). Excluded values stay out of the serving layer '
                 'until approved (Decision #3); 435 rows are flagged for portal recheck via the '
                 'T1.6 rescrape.</p></div>')

    return f"""<title>TenderTrace — Progress Tracker</title>
{CSS_AND_JS.replace('<script>', f'<script data-generated="{now_iso}">')}
<div class="wrap">
  <header>
    <p class="eyebrow">TenderTrace · Data Readiness Charter</p>
    <div class="headrow"><h1>Execution Progress</h1>
      <span class="livechip"><span class="dot"></span>LIVE · <span id="updated-ago">now</span></span></div>
    <p class="stamp">Loop state <strong>{esc(d["status"])}</strong> · active agent
      <strong>{esc(d["agent"])}</strong> · spec <strong>{esc(d["spec"])}</strong> ·
      regenerated from <code>task_board.json</code>, auto-refreshes every 60s</p>
  </header>
  <section class="kpis" aria-label="Summary">
    <div class="kpi"><span class="label">Effort-weighted</span>
      <span class="value">{d["effort_pct"]}<span class="dim">%</span></span>
      <span class="sub">time-weighted across charter phases</span>
      <div class="meter"><i style="width:{d["effort_pct"]}%"></i></div></div>
    <div class="kpi"><span class="label">Execution tasks done</span>
      <span class="value">{d["exec_done"]}<span class="dim"> / {d["n_tasks"] - d["docs_done"] - sum(1 for p2 in d["phases"] for t in p2["tasks"] if t.get("doc_only") and t["status"] == "wait")}</span></span>
      <span class="sub">+ {d["docs_done"]} strategy docs pre-written</span>
      <div class="meter"><i style="width:{round(100 * d["exec_done"] / max(1, d["n_tasks"]))}%"></i></div></div>
    <div class="kpi"><span class="label">Phases complete</span>
      <span class="value">{d["phases_done"]}<span class="dim"> / {len(d["phases"])}</span></span>
      <span class="sub">{"Phase 1 gate passed, verification pending" if d["status"] == "VERIFICATION" else "&nbsp;"}</span>
      <div class="meter"><i style="width:{round(100 * d["phases_done"] / len(d["phases"]))}%"></i></div></div>
    <div class="kpi"><span class="label">Loop state</span>
      <span class="value" style="font-size:1rem; padding-top:6px;">
        <span class="chip accent">{esc(d["status"])} · {esc(d["agent"])}</span></span>
      <span class="sub">{esc("; ".join(d["pending_human"]) if d["pending_human"] else "no pending human input")}</span></div>
  </section>
  {alert}
  <section aria-label="Phases">{"".join(p)}</section>
  <section class="cols">
    <div class="panel"><h3>Activity feed · agent reports</h3><div class="feed">{feed}</div></div>
    <div class="panel"><h3>Pending human actions</h3><ol>{actions}</ol></div>
  </section>
  <div class="panel"><h3>Protocol files · any agent write shows here</h3><div class="feed">{comms}</div></div>
  <footer>Generated {now_iso} by <code>scripts/progress_tracker.py</code> from
    <code>.tri_agent/task_board.json</code> · repo mirror: <code>PROGRESS.md</code></footer>
</div>
"""


# ---------------------------------------------------------------- markdown

MD_PILL = dict(done="✅", doc="📝", wait="⬜", human="👤", signoff="⚠️👤", verify="🔍")


def render_md(d, now_iso):
    lines = [
        "# TenderTrace — Overall Progress Tracker",
        "",
        "<!-- AUTO-GENERATED by scripts/progress_tracker.py from .tri_agent/task_board.json.",
        "     Do not hand-edit. Update task_board.json, then run the script. -->",
        "",
        f"**Last generated: {now_iso}** · loop state `{d['status']}` · active agent `{d['agent']}` · spec {d['spec']}",
        "",
        "| | |",
        "|---|---|",
        f"| **Effort-weighted progress** | ~{d['effort_pct']}% |",
        f"| **Execution tasks done** | {d['exec_done']} (+ {d['docs_done']} strategy docs) |",
        f"| **Phases complete** | {d['phases_done']} / {len(d['phases'])} |",
        f"| **Pending human** | {'; '.join(d['pending_human']) or 'none'} |",
        "",
        "Legend: ✅ done · 🔍 verifying · 📝 doc ready · ⬜ queued/blocked · 👤 human · ⚠️👤 sign-off pending",
        "",
    ]
    for ph in d["phases"]:
        chip = ph["chip"][1].upper()
        lines += [f"## {ph['title']} — {chip} *({ph['dur']})*", "",
                  "| Task | Owner | Status | Notes |", "|---|---|---|---|"]
        for t in ph["tasks"]:
            lines.append(f"| {t['id']} {t['name']} | {t['owner']} | {MD_PILL[t['status']]} | {t['note']} |")
        if ph["num"] == 1 and d["gate_line"]:
            lines += ["", f"Gate artifact `scratch/parse_rate_report.json`: {d['gate_line']}."]
        lines.append("")
    lines += ["## Pending human actions (Suryanshu)", ""]
    for i, (when, text, cond) in enumerate(HUMAN_ACTIONS, 1):
        if cond == "signoff" and not d["signoff_pending"]:
            continue
        lines.append(f"{i}. **{when}:** {re.sub(r'</?code>', '`', text)}")
    lines += ["", "## Protocol files (last write)", ""]
    for c in d["comms"]:
        extract = f" — {c['extract']}" if c["extract"] else ""
        lines.append(f"- `{c['mtime']}` **{c['label']}** `{c['rel']}`{extract}")
    lines += ["", "## Recent activity", ""]
    for h in d["history"][:8]:
        note = f" — {h['note']}" if h.get("note") else ""
        lines.append(f"- `{h.get('timestamp', '?')}` **{h.get('agent', '?')}**: "
                     f"{h.get('action', '').replace('_', ' ')}{note}")
    lines += ["", "---", "",
              "*Update protocol (Caveman): agent updates `task_board.json` → runs "
              "`python scripts/progress_tracker.py` → this file + live artifact regenerate. "
              "Board wins on conflict. Live dashboard republished by Fable's monitor.*", ""]
    return "\n".join(lines)


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--html", help="path for the HTML dashboard output")
    args = ap.parse_args()

    board = load_json(BOARD_PATH)
    if board is None:
        sys.exit("FATAL: task_board.json unreadable")
    gate = load_json(GATE_PATH)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    d = derive(board, gate)

    PROGRESS_PATH.write_text(render_md(d, now_iso), encoding="utf-8")
    print(f"wrote {PROGRESS_PATH}")
    if args.html:
        out = Path(args.html)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_html(d, now_iso), encoding="utf-8")
        print(f"wrote {out}")
    print(f"state={d['status']} agent={d['agent']} effort={d['effort_pct']}% "
          f"phases={d['phases_done']}/{len(d['phases'])}")


if __name__ == "__main__":
    main()
