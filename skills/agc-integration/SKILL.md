---
name: agc-integration
version: 0.1.0
kind: integration-skill
description: Shared AGC integration skill for passive governance resolution, open-ended skill discovery, proportionate persistence, and safe recovery.
---

# AGC Integration Skill (v0.1.0)

Use this skill when your workspace governance entry directs you to resolve, discover, persist, or recover task governance via the local AGC CLI (`python3 -m agc_core` or `agc`).

## 1. When to Call `resolve` vs. Skip

Call `resolve` when:
- Starting a new substantive task whose governance configuration has not yet been resolved.
- Task domain, `work_class`, risk, role, or scope changes materially (for example switching from `non-development` to `development` or `mixed`).

You may skip calling AGC for:
- Casual conversation, simple Q&A, or tiny self-contained micro-tasks that do not require specialized skills or workflow governance.
- Routine continuation steps within the same already-resolved task.

**Guardrail:** Never label changes to governed source code, tests, build configs, or deployment files as "simple" to bypass development governance gates.

## 2. Task Classification & Open-Ended Skill Discovery

Construct structured JSON for `resolve`:
- `task_id`: concise stable lowercase slug (e.g. `"checkout-fix"`).
- `work_class`:
  - `"development"`: modifies, creates, or fixes governed source code, tests, build, or deployment files.
  - `"non-development"`: copywriting, research briefs, docs, storyboards, or media edits (even when writing non-code files or running non-dev tools) as long as governed software/build/deploy code is untouched.
  - `"mixed"`: combines non-development work and governed code changes (never split artificially to avoid dev gates).
- `domains`: non-empty JSON array of lowercase domain labels (e.g. `["development"]`, `["marketing"]`, `["video"]`, or a descriptive label when no specialized workflow exists).
- Optional: `harness` (`"agy"`, `"omp"`, `"codex"`), `workspace`, `selected_skills`.

When a task may benefit from domain-specific professional skills beyond workflow `required_skills`:
1. Run `discover` with optional `--domain <domain>`, `--harness <harness>`, or `--query <keyword>` to inspect compact skill metadata (`name`, `description`, `domains`, `tags`, `requires`, `harness_compatibility`) without loading full skill bodies.
2. Semantically pick relevant skill names and pass them as `"selected_skills": [...]` to `resolve` so dependencies and harness compatibility are deterministically validated.

Command template (using the `--library` and any `--source-root` flags from your workspace entry):
```bash
<AGC_CLI> --library <CENTRAL_LIB_PATH> [SOURCE_ROOT_FLAGS] resolve --task-json '<JSON>'
```

## 3. Proportionate Automatic Persistence

Decide `--save` automatically based on task needs (do not ask the user to pass `--save`):
- **One-off / short tasks:** Omit `--save` and leave no `.agc/` files.
- **Substantive, multi-step, code, review, or handoff tasks:** Pass `--save .agc/tasks/<task_id>.json` (strictly per-project, per-task; **never** a single global `current-task.json`). If `PROJECT_STATUS.md` exists, record the `.agc/tasks/<task_id>.json` reference there while keeping dynamic phase progress, approvals, and review budgets in their existing authoritative records.
- If resolved governance changes materially, re-run `resolve ... --save .agc/tasks/<task_id>.json`.

## 4. Autonomous Recovery & Drift Stop Rule

When resuming pending work or recovering after context loss without an explicit state path:
1. Locate the task snapshot under `.agc/tasks/` (or via `PROJECT_STATUS.md`).
2. Run:
   `<AGC_CLI> --library <CENTRAL_LIB_PATH> [SOURCE_ROOT_FLAGS] load --state <state_path> --task-id <task_id>`
3. Handle the exit status:
   - Exit `3` (`DRIFTED`) or exit `1` (`BLOCKED`): **STOP** relying on the stale or invalid snapshot. Report the drifted/missing items (`missing_workflows`, `missing_required_skills`, `path_drifted`, `drifted`) or re-resolve via `resolve` (updating `.agc/tasks/<task_id>.json` if authorized) before proceeding.
   - Exit `0` (`LOADED`, `integrity_ok: true`, `governance_current: true`): call `read_file` on every canonical `path` in `state.workflows`, `state.required_skills`, and `state.selected_skills` before continuing work.

## 5. Execution, Coexistence & Boundaries

1. On `RESOLVED`, call `read_file` on every `path` in `workflows`, `required_skills`, and `selected_skills`. Never claim a skill was applied merely from its name.
2. Follow returned governance workflows and skills (`workflow-routing`, `engineering-quality`, `review-routing`, `resource-routing`, etc.) in the **same session** without restarting a redundant planning loop.
3. Preserve compatible native project/user rules; never overwrite global rule files. If a mandatory rule conflict cannot be resolved safely, stop and report `BLOCKED`.
4. **Delegation & Review Routing:** Continue using your native delegation or `review-routing` mechanism.
   - *Resolved delegation:* pass resolved workflow, stage, paths, and scope boundaries to the worker; never grant shell or write permissions to a read-only Reviewer just to invoke AGC.
   - *Unresolved / partially resolved delegation:* tool-capable workers inherit parent constraints and invoke the same AGC CLI for unresolved child domains.
5. `RESOLVED`, `LOADED`, `DISCOVERED`, and `.agc/tasks/*.json` are advisory resolution and integrity checks ONLY (`is_authorization_or_pass: false`). Never present them as user authorization, completed gates, OS-enforced permissions, or Review `PASS`, and do not print synthetic compliance tokens to normal users.
