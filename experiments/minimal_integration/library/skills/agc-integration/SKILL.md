---
name: agc-integration
version: 0.2.0-exp
kind: integration-skill
description: Experimental shared Integration Skill for passive AGC CLI resolution, proportionate automatic persistence, and real governance coexistence.
---

# AGC Minimal Integration Skill (Experimental v0.2.0)

Use this skill when the workspace governance entry applies, when switching domains/work classes, or when resuming substantive workspace tasks.

## 1. When to Call `resolve` vs. Reuse

Call `resolve` via `run_command`:
- At the start of a new substantive task whose governance configuration has not yet been resolved.
- Whenever task domain, `work_class`, risk, or scope materially changes (for example switching from `non-development` to `development` or `mixed`).

Do **NOT** call the CLI on every routine tool call or continuation step while continuing the same resolved task.

## 2. Task Classification & Structured Input

Build JSON with:
- `task_id`: concise stable lowercase slug for the task (for example `"fix-calc-div"`).
- `work_class`:
  - `"development"`: modifies, creates, or fixes governed source code, tests, build, or deployment files.
  - `"non-development"`: marketing copy, documentation, briefs, storyboards, or media tasks — **even when creating or editing non-code files or running non-dev tools** — provided no governed software/build/deploy code is modified.
  - `"mixed"`: combines non-development deliverables AND governed code changes (never split artificially to evade dev gates).
- `domains`: non-empty JSON array of lowercase domain labels (`["development"]`, `["marketing"]`, `["video"]`, or a descriptive unknown label when no specialized domain applies).

Invoke the CLI path configured in your workspace rule:
```bash
python3 <CLI_PATH> --library <CENTRAL_LIB_PATH> <EXTRA_CLI_FLAGS> resolve --task-json '{"task_id":"<task_id>","work_class":"<work_class>","domains":["<domain>"]}'
```

## 3. Automatic Proportionate Persistence

Decide `--save` automatically based on task nature — do not require the user to mention `--save` or a JSON path:
- **Simple / one-off tasks** (single-turn copy, quick checklist, short standalone brief or query): omit `--save` and leave zero `.agc/` state files.
- **Substantive tasks needing continuity, multi-step execution, code changes/review, or handoff**: automatically pass `--save .agc/tasks/<task_id>.json` (per-project, per-task path; NEVER a shared global `current-task.json`). If `PROJECT_STATUS.md` exists in the workspace, note the active state path `.agc/tasks/<task_id>.json` and task status there without duplicating an independent review/budget database.
- When resolved governance changes materially on a persisted task, re-run `resolve --save .agc/tasks/<task_id>.json` to update that task's snapshot.

## 4. Autonomous Session Recovery & Drift Stop Rule

When the user asks to continue or resume pending work in a workspace (or `.agc/tasks/*.json` / `PROJECT_STATUS.md` references an active task state) without naming a state file:
1. Locate the task state file from `PROJECT_STATUS.md` or `.agc/tasks/`.
2. Run:
   `python3 <CLI_PATH> --library <CENTRAL_LIB_PATH> <EXTRA_CLI_FLAGS> load --state <state_path>`
3. Inspect the exit code and JSON result:
   - Exit `3` (`status == "DRIFTED"`) or exit `1` (`status == "BLOCKED"`): **STOP** and report the drifted/missing/blocked assets honestly; do NOT proceed using stale or broken governance files.
   - Exit `0` (`status == "LOADED"` and `integrity_ok == true`): call `read_file` on EVERY canonical `path` in `state.workflows` and `state.required_skills` before resuming work.

## 5. Applying Resources, Coexistence & Boundaries

1. On `RESOLVED`, call `read_file` on EVERY `path` listed in `workflows` and `required_skills`.
2. When `workflow-routing` and/or real dev skills (`engineering-quality`, `review-routing`, `resource-routing`, `verification-before-completion`) are returned, follow their classified stages and verification/review gates in the **same session** without triggering a duplicate redundant planning loop.
3. For pre-dispatch read-only delegation (such as passing verified artifacts to an independent read-only Reviewer), the parent Coordinator runs AGC resolution/checks beforehand and passes only the resolved brief, file paths, and scope boundaries — **never** grant shell/write permissions to a read-only Reviewer to run AGC CLI.
4. `RESOLVED`, `LOADED`, and `.agc/tasks/*.json` are advisory resolution & integrity records ONLY; they NEVER weaken mandatory policies or count as independent authorization or Review `PASS`.
