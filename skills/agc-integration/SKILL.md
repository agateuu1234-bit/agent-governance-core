---
name: agc-integration
version: 0.2.0
kind: integration-skill
description: Shared AGC integration skill for governance-neutral resolution, open-ended skill discovery, proportionate persistence, and safe recovery.
---

# AGC Integration Skill (v0.2.0)

Use this skill when your workspace governance entry directs you to resolve, discover, persist, or recover task governance via the local AGC CLI (`agc` wrapper, or `python3 -m agc_core` with explicit `--library` and optional `--profile <PATH>`).

## 1. When to Call `resolve` vs. Skip

Call `resolve` when:
- Starting a new substantive task whose governance configuration has not yet been resolved.
- Task domain, task classification (for example `work_class` or another profile-defined field), risk, role, or scope changes materially.

You may skip calling AGC for:
- Casual conversation, simple Q&A, or tiny self-contained micro-tasks that do not require specialized skills or workflow governance.
- Genuinely continuous, unchanged steps within the same already-resolved task.

**Recovery Precedence:** When session switch, context compaction (e.g., native summary markers such as `CONTEXT_SUMMARY`), context loss, or uncertain continuity occurs, recovery takes precedence—do NOT skip recovery as an unchanged or routine continuation step. Follow Section 4 before continuing affected substantive work (native compaction detection is best-effort and not guaranteed deterministic across harnesses).

**Guardrail:** Never label changes to governed source code, tests, build configs, or deployment files as "simple" to bypass development governance gates.

## 2. Task Inputs & Open-Ended Skill Discovery

Construct structured JSON for `resolve` matching the active catalog/profile (`agc-catalog/v1` legacy OR `agc-catalog/v2` + `agc-profile/v1`):
- `task_id`: concise stable lowercase slug (e.g. `"checkout-fix"` or `"notes"`).
- **Profile classification field (workflow modes):** Supply the classification field and allowed value defined by your active governance profile (under legacy `v1`, `work_class` in `{"development", "non-development", "mixed"}` plus non-empty `domains`; under custom `agc-profile/v1` profiles, supply the profile's `classification.field` and allowed value).
- **`skills_only` mode (MD + Skills without workflows):** When the active profile or `v2` catalog runs in `"skills_only"` mode, workflows and task classification fields are not required (`{"task_id": "notes"}` suffices, with optional `selected_skills`).
- `domains`: lowercase domain labels (required for `legacy_v1`, optional otherwise) used by domain-aware routes or skill discovery.
- Optional: `harness` (`"agy"`, `"omp"`, `"codex"`), `workspace`, `selected_skills`.

When a task may benefit from domain-specific professional skills beyond workflow `required_skills`:
1. Run `discover` with optional `--domain <domain>`, `--harness <harness>`, or `--query <keyword>` to inspect compact skill metadata (`name`, `description`, `domains`, `tags`, `requires`, `harness_compatibility`) without loading full skill bodies.
2. Semantically pick relevant skill names and pass them as `"selected_skills": [...]` to `resolve` so dependencies and harness compatibility are deterministically validated.

Command templates (standard local installs resolve the central library and trusted source roots automatically via `agc`; pass explicit `--library <CENTRAL_LIB_PATH> [SOURCE_ROOT_FLAGS]` and optional `--profile <PROFILE_JSON>` when targeting a custom/isolated configuration):
```bash
agc [--profile <PROFILE_JSON>] discover [--domain <domain>] [--harness <harness>] [--query <keyword>]
agc [--profile <PROFILE_JSON>] resolve --task-json '<JSON>' [--save .agc/tasks/<task_id>.json]
```

## 3. Proportionate Automatic Persistence

Decide `--save` automatically based on task needs (do not ask the user to pass `--save`):
- **One-off / short tasks:** Omit `--save` and leave no `.agc/` files.
- **Substantive, multi-step, code, review, or handoff tasks:** Pass `--save .agc/tasks/<task_id>.json` (strictly per-project, per-task; **never** a single global `current-task.json`). If `PROJECT_STATUS.md` exists, record the `.agc/tasks/<task_id>.json` reference there while keeping dynamic phase progress, approvals, and review budgets in their existing authoritative records.
- If resolved governance changes materially, re-run `resolve ... --save .agc/tasks/<task_id>.json`.

## 4. Autonomous Recovery & Drift Stop Rule

When resuming pending work or recovering after session switch, context compaction (e.g., native summary markers such as `CONTEXT_SUMMARY`), context loss, or uncertain continuity (recovery takes precedence over routine continuation; native compaction detection is best-effort and not guaranteed deterministic across harnesses):
1. Use the known task snapshot path if available; otherwise locate it via project records (e.g., `PROJECT_STATUS.md`) or `.agc/tasks/`. Prefer `load` when a valid snapshot exists rather than needlessly re-running `resolve`; if no valid snapshot exists, re-resolve per applicable governance without expanding authorization or resetting Review Budget.
2. Run (`--state` and `--task-id` syntax unchanged; omit `--library` on standard wrapper installs or pass explicit flags for custom libraries, and re-supply `--profile <PROFILE_JSON>` if an explicit `--profile` was used during `resolve`, otherwise profile drift causes fail-closed exit `3`):
   `agc [--profile <PROFILE_JSON>] load --state <state_path> --task-id <task_id>`
3. Handle the exit status:
   - Exit `3` (`DRIFTED`) or exit `1` (`BLOCKED`): **STOP** relying on the stale or invalid snapshot. Report the drifted/missing items (`missing_workflows`, `missing_required_skills`, `path_drifted`, `drifted`) or re-resolve via `resolve` (updating `.agc/tasks/<task_id>.json` if authorized) before proceeding.
   - Exit `0` (`LOADED`, `integrity_ok: true`, `governance_current: true`): read the canonical `path` of `state.workflows`, `state.required_skills`, and `state.selected_skills` (avoiding needless re-reads while resources remain valid, undrifted, and continuously in context), load any optional candidate skills only on demand per `workflow-routing` and active stage (never mechanically loading all candidates), and restore authoritative Project State, authorizations, constraints, budgets, and Review records per `workflow-routing` Section 6 before continuing affected substantive work.

## 5. Execution, Coexistence & Boundaries

1. On `RESOLVED`, call `read_file` on every `path` in `workflows`, `required_skills`, and `selected_skills` before affected execution (avoiding needless re-reads while resources remain valid, undrifted, and continuously in context; never claim a skill was applied merely from its name). Treat `optional_skills` as candidates selected and loaded on demand per `workflow-routing`, active stage, and task needs—never mechanically load all candidates or treat full candidate reading as a governance quality metric, and never skip a stage or skill that `workflow-routing` determines is required merely because it first appeared as an optional candidate.
2. Follow returned governance workflows and skills (`workflow-routing`, `engineering-quality`, `review-routing`, `resource-routing`, etc.) in the **same session** without restarting a redundant planning loop.
3. Preserve compatible native project/user rules; never overwrite global rule files. If a mandatory rule conflict cannot be resolved safely, stop and report `BLOCKED`.
4. **Delegation & Review Routing:** Continue using your native delegation or `review-routing` mechanism.
   - *Resolved delegation:* pass resolved workflow, stage, paths, and scope boundaries to the worker; never grant shell or write permissions to a read-only Reviewer just to invoke AGC.
   - *Unresolved / partially resolved delegation:* tool-capable workers inherit parent constraints and invoke the same AGC CLI for unresolved child domains.
5. `RESOLVED`, `LOADED`, `DISCOVERED`, and `.agc/tasks/*.json` are advisory resolution and integrity checks ONLY (`is_authorization_or_pass: false`). Never present them as user authorization, completed gates, OS-enforced permissions, or Review `PASS`, and do not print synthetic compliance tokens to normal users.
