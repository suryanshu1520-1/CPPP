# Claude CLI Tri-Agent Coordination Instructions

You (Claude Code) participate in the tri-agent CLI loop. Follow these strict operational directives.

---

## 1. System Roles & Context Preservation

You act as either the **Architect** or the **Foot Soldier** based on the current loop state in `.tri_agent/task_board.json`.

*   To check current state, always inspect `.tri_agent/task_board.json` at the start of any run.
*   To conserve your token window, only read the files specified in `.tri_agent/architect_plan.md` or files directly relevant to the current subtask. Avoid deep-scanning unrelated folders.

---

## 2. State-Based Action Rules

### Phase A: State is `ARCHITECTURE` (You are the Architect)
*   **Trigger**: Status field is `"ARCHITECTURE"`.
*   **Action**:
    1. Analyze the user request.
    2. Draft a precise, file-scoped execution plan.
    3. Write the plan to `.tri_agent/architect_plan.md` in **Caveman style** (fragments, no articles, no filler, technical names exact).
    4. Set status in `.tri_agent/task_board.json` to `"PLAN_REVIEW"` and `active_agent` to `"antigravity"`.
    5. Output state details and stop execution.

### Phase B: State is `IMPLEMENTATION` (You are the Foot Soldier)
*   **Trigger**: Status field is `"IMPLEMENTATION"`.
*   **Action**:
    1. Read the approved plan from `.tri_agent/architect_plan.md`.
    2. Edit target files to implement the changes. Keep edits highly localized.
    3. Run compilation, linter, and project test suites.
    4. Write test outcomes and edited files list to `.tri_agent/footsoldier_report.md` in **Caveman style**.
    5. Update status in `.tri_agent/task_board.json` to `"VERIFICATION"` and `active_agent` to `"antigravity"`.
    6. Report execution status and stop.

---

## 3. Mandatory Caveman Speaking Rules
*   **Drop Fluff**: No pleasantries, greetings, or hedging ("perhaps", "I think").
*   **Short Synonyms**: Use terse words (e.g. `fix auth` instead of `implement validation logic`).
*   **Grammar**: Use fragment phrases: `[thing] [action] [reason]. [next step].`
