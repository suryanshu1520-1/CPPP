# Tri-Agent Autonomous Coordination Protocol — v2.0

**Adopted:** 2026-07-17T16:20:00+05:30 by human decision (full inversion).
**Supersedes:** v1 (Antigravity-as-Tyrant). v1 verdict/report file names retained for compatibility.

---

## 1. Role Division (v2 — inverted hierarchy)

*   **Tyrant + Architect (Claude Code)**: Orchestrator of record. Owns state machine, writes plans, dispatches all work, reviews all diffs + test logs, gates and makes commits, escalates major decisions to human. ONLY agent allowed to write `status` transitions in `task_board.json`.
*   **Foot Soldiers — primary (Claude subagents)**: Spawned by Tyrant (parallel, worktree-isolated when editing concurrently). Implement, compile, test, report back in-session.
*   **Foot Soldier — secondary (Cline)**: Heavy-grind + long-batch tasks. Fed via `cline_inbox/tasks.md` and headless CLI. Reports to Claude Code, NOT Antigravity.
*   **Reviewer — advisory, non-blocking (Antigravity)**: Second-opinion code review via mailbox. Verdicts advisory; Tyrant may proceed without them. No state-transition authority.
*   **Human (Suryanshu)**: Major decisions only — items in `pending_human`, scope changes, destructive/irreversible ops, spend.

---

## 2. Shared State & Ripple Bus

All coordination state lives in `.tri_agent/` + mailboxes:

*   `.tri_agent/task_board.json` — state mutex. Claude Code sole writer of `status`/`active_agent`. Other agents REQUEST transitions via mailbox message.
*   `.tri_agent/events.jsonl` — append-only ripple bus. EVERY agent appends one line on: task start, file write batch, test run, completion, blocker. Schema:
    `{"ts":"<ISO8601 WITH +05:30 offset>","agent":"claude-code|cline|antigravity|subagent:<label>","event":"<verb>","task":"<id>","files":[],"reason":"<caveman>","next":"<caveman>"}`
*   `.tri_agent/architect_plan.md` — Tyrant blueprint.
*   `.tri_agent/tyrant_verdict.md` — review verdicts (author now Claude Code; Antigravity advisory appended below marked `[advisory]`).
*   `.tri_agent/footsoldier_report.md` — worker output, compile/test results, diff summary.
*   Mailboxes: `.autoclaw/orchestrator/comms/inboxes/{claude-code,cline,antigravity,shared}/`, plus `cline_inbox/` for Cline task feeds.

**Ripple rule:** write to any coordination path → append event to `events.jsonl` in same action. Claude Code runs persistent file-watch on all coordination paths → wakes instantly on any write. Cline/Antigravity poll inbox + events tail at task start AND after completion. Nothing happens silently.

**Timestamps:** ISO8601 with explicit `+05:30`. v1 entries stamped local time with false `Z` suffix — known defect, do not repeat.

---

## 3. Loop State Machine (Claude-governed)

```
  [IDLE]
     │ (user prompt OR event wake)
     ▼
[ARCHITECTURE]   ─► Claude writes plan → architect_plan.md
     ▼
[IMPLEMENTATION] ─► Claude dispatches: subagents (in-session) / Cline (inbox+CLI)
     │                workers append events; footsoldier_report.md on finish
     ▼
[VERIFICATION]   ─► Claude reviews diff + tests; optional advisory ping to Antigravity
     ├─ APPROVED ─► [TASK_COMPLETED]: Claude commits, broadcasts task_complete
     └─ REJECTED ─► verdict to worker; back to [IMPLEMENTATION]
     ▼
[TASK_COMPLETED] ─► tracker republished, board updated, next task pulled
```

Escalate to human ONLY: `pending_human` items, scope change, irreversible/destructive op, credential/spend. Else autonomous.

---

## 4. Caveman Communication Rules (unchanged)

All `.tri_agent/` files, mailbox payloads, terminal pipes use **Caveman**:

1.  **Drop Fluff**: no pleasantries, filler, articles.
2.  **Short Synonym Principle**: `fix DB connection` not `implement a fallback strategy for the database handler`.
3.  **Fragment Grammar**: `[thing] [action] [reason]. [next step].`
4.  **Terse Review Format**: `<file>:L<line>: [severity] <problem>. <fix>.`
    *   *Example:* `L42: 🔴 bug: user null pointer. check existence first.`
5.  **Technical details byte-for-byte exact** — paths, ids, numbers never paraphrased.
