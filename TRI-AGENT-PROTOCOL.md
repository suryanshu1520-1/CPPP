# Tri-Agent Autonomous Coordination Protocol

This document defines the coordination protocol between **Claude Code CLI** (Architect & Foot Soldier) and **Antigravity** (Tyrant & Coordinator) working in the local terminal.

---

## 1. Role Division

*   **Architect (Claude CLI)**: Formulates implementation plans, design patterns, and database migration paths. Writes plans to `.tri_agent/architect_plan.md`.
*   **Tyrant & Coordinator (Antigravity)**: Governs state transitions, monitors command executions, reviews code modifications for security/correctness, and commits the work.
*   **Foot Soldier (Claude CLI)**: Implements the code changes, runs compiler and testing suites, and resolves bugs autonomously.

---

## 2. Directory Layout & Shared State

All coordination state and communication logs are stored in the `.tri_agent/` folder:

*   `.tri_agent/task_board.json` — The state mutex containing task details, status, and historical logs.
*   `.tri_agent/architect_plan.md` — The blueprint written by Claude.
*   `.tri_agent/tyrant_verdict.md` — Quality reviews, lint issues, and approve/reject verdicts from Antigravity.
*   `.tri_agent/footsoldier_report.md` — Cline/Claude execution output, compile/test results, and diff summaries.

---

## 3. Loop State Machine

```
  [IDLE]
     │ (User prompt)
     ▼
[ARCHITECTURE] ──► Spawns Claude CLI to write plan to `.tri_agent/architect_plan.md`
     │
     ▼
[PLAN_REVIEW]  ──► Antigravity checks plan against global codebase
     │
     ├─► APPROVED  ──► Set state to [IMPLEMENTATION]
     └─► REJECTED  ──► Sends feedback to Claude stdin; resets to [ARCHITECTURE]
     │
     ▼
[IMPLEMENTATION] ─► Spawns Claude CLI to write code & execute tests
     │
     ▼
[MONITORING]   ──► Antigravity streams stdout; sends stdin fixes on errors
     │
     ▼
[VERIFICATION] ──► Antigravity reviews git diffs and test logs
     │
     ├─► APPROVED  ──► Set state to [TASK_COMPLETED], commits changes
     └─► REJECTED  ──► Sends review items to Claude stdin; resets to [IMPLEMENTATION]
```

---

## 4. Caveman Communication Rules (Token Savings)

To prevent token window bloat and reduce cost, all files in `.tri_agent/` and instructions piped to the terminal must use **Caveman** style:

1.  **Drop Fluff**: No pleasantries ("Happy to help"), helper/filler words ("just", "really"), or articles ("a", "the", "an").
2.  **Short Synonym Principle**: Use short technical terms. E.g., `fix DB connection` instead of `implement a fallback strategy for the database handler`.
3.  **Fragment Grammar**: Use `[thing] [action] [reason]. [next step].`
4.  **Terrifyingly Terse Code Review**: Tyrant comments follow: `<file>:L<line>: [severity] <problem>. <fix>.`
    *   *Example:* `L42: 🔴 bug: user null pointer. check existence first.`
