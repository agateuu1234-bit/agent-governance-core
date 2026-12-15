---
name: agc-integration
version: 0.2.3
kind: integration-skill
description: Shared AGC integration skill for governance-neutral resolution, open-ended skill discovery, proportionate persistence, and safe recovery.
---

# AGC Integration Skill (v0.2.3)

Use this skill when your workspace governance entry directs you to resolve, discover, persist, or recover task governance via the local AGC CLI (`agc` wrapper, or `python3 -m agc_core` with explicit `--library` and optional `--profile <PATH>`).

## 1. When to Call `resolve` vs. Skip

Call `resolve` when:
- Starting a new substantive task whose governance configuration has not yet been resolved.
- Task domain, task classification (for example `work_class` or another profile-defined field), risk, role, or scope changes materially.

You may skip calling AGC (and avoid repeating identical `resolve`, `load`, or `discover` calls or mechanically re-reading valid, undrifted `policy_docs`, workflows, and skills already in context) for:
- Casual conversation, simple Q&A, or tiny self-contained micro-tasks that do not require specialized skills or workflow governance.
- Genuinely continuous, unchanged steps within the same already-resolved task, provided those governance documents remain in the active session context (never assume rules from a static cache marker or compressed memory).

**Recovery Precedence:** When session switch, context compaction (e.g., native summary markers such as `CONTEXT_SUMMARY`), context loss, or uncertain continuity occurs, recovery takes precedence—do NOT skip recovery as an unchanged or routine continuation step. Follow Section 4 before continuing affected substantive work (native compaction detection is best-effort and not guaranteed deterministic across harnesses).

**Guardrail:** Never label changes to assets governed by the active catalog or profile (such as governed source code, tests, build configs, or deployment files when a development or `legacy_v1` governance profile is active) as "simple" to bypass required governance gates.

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
agc [--profile <PROFILE_JSON>] resolve [--compact] --task-json '<JSON>' [--save .agc/tasks/<task_id>.json]
```
Pass `--compact` on `resolve` (or `load`) to emit minified governance-preserving output (`policy_docs`, canonical paths, classification, compact `optional_skills`); default full JSON (when `--compact` is omitted) and full `--save` snapshots remain unchanged.
If any initial `discover` or `resolve` call encounters `PERMISSION_DENIED` (or legacy wrapper sandbox denials), follow the read-only vs. mutating command permission recovery rules in Section 4 immediately rather than treating AGC as absent or skipping governance.

## 3. Proportionate Automatic Persistence

Decide `--save` automatically based on task needs (do not ask the user to pass `--save`):
- **One-off / short tasks:** Omit `--save` and leave no `.agc/` files.
- **Substantive, multi-step, code, review, or handoff tasks:** Pass `--save .agc/tasks/<task_id>.json` (strictly per-project, per-task; **never** a single global `current-task.json`). Do **not** drop `--save` or skip snapshots for substantive tasks because of terminal sandbox restrictions, and never hand-fabricate `.agc/tasks/<task_id>.json` from stdout. If sandboxed `resolve --save` fails with `PERMISSION_DENIED`, follow Section 4's snapshot persistence rule; if snapshot persistence cannot complete safely, report `BLOCKED` and stop affected work. If `PROJECT_STATUS.md` exists, record the `.agc/tasks/<task_id>.json` reference there while keeping dynamic phase progress, approvals, and review budgets in their existing authoritative records.
- If resolved governance changes materially, re-run `resolve ... --save .agc/tasks/<task_id>.json`.

## 4. Autonomous Recovery & Drift Stop Rule

These permission-handling and fail-closed rules apply uniformly across **all** initial and recovery AGC calls (`discover`, `resolve`, and `load`).

When resuming pending work or recovering after session switch, context compaction (e.g., native summary markers such as `CONTEXT_SUMMARY`), context loss, or uncertain continuity (recovery takes precedence over routine continuation; native compaction detection is best-effort and not guaranteed deterministic across harnesses):
1. Use the known task snapshot path if available; otherwise locate it via project records (e.g., `PROJECT_STATUS.md`) or `.agc/tasks/`. Prefer `load` when a valid snapshot exists rather than needlessly re-running `resolve`; if no valid snapshot exists, re-resolve per applicable governance without expanding authorization or resetting Review Budget.
2. Run (`--state` and `--task-id` syntax unchanged; omit `--library` on standard wrapper installs or pass explicit flags for custom libraries, and re-supply `--profile <PROFILE_JSON>` if an explicit `--profile` was used during `resolve`, otherwise profile drift causes fail-closed exit `3`; optional `--compact` flattens `state` to top-level canonical paths while preserving drift details):
   `agc [--profile <PROFILE_JSON>] load [--compact] --state <state_path> --task-id <task_id>`
3. Handle the exit status (for `discover`, `resolve`, or `load`):
   - Exit `3` (`DRIFTED`) or exit `1` (`BLOCKED`):
     - **Sandbox permission recovery (`PERMISSION_DENIED`) — read-only vs. mutating boundary:** If `agc` returns `BLOCKED` with `reason: "PERMISSION_DENIED"` (or, on un-updated runtimes such as `v0.5-f66e70d`, `MISSING_INSTALL_MANIFEST`, `MISSING_AGC_CURRENT_RELEASE`, or `UNKNOWN_SOURCE_ROOT` alongside a sandbox access error), do **not** treat AGC as uninstalled or skip governance:
       - *Strictly read-only AGC commands* (`agc discover ...`, `agc resolve ...` **without `--save`**, and `agc load --state ...`): unless read-only sandbox allowlists already grant access, retry that **single read-only** `agc` command **once** using your native single-command escalation (`BypassSandbox: true` / native command approval), without modifying global settings, disabling sandboxing globally, or chaining unrelated commands.
       - *Mutating AGC commands* (`agc resolve ... --save .agc/tasks/<task_id>.json`, `agc skill install|adopt|update|rollback|uninstall`, `agc adapter deploy|verify --record|restore`): **never** treat mutating commands as read-only commands for mechanical out-of-sandbox retry. For required substantive-task `resolve --save .agc/tasks/<task_id>.json`, first verify/resolve governance read-only if needed, then use authorized workspace-write permissions or request explicit native user/command approval identifying the exact single workspace-write snapshot target `.agc/tasks/<task_id>.json` (never chaining unrelated commands or writing outside the workspace); if authorized snapshot persistence cannot complete, report `BLOCKED` and stop affected work.
     - **Fail-closed hard stop:** For any other `BLOCKED` or `DRIFTED` exit—or if permission escalation or required `--save` persistence is denied/fails—**STOP** affected substantive work immediately. Report the exact blocked/drifted reason, missing/drifted items, or unreadable path(s) (`missing_workflows`, `missing_required_skills`, `path_drifted`, `drifted`, `path`) before proceeding, or re-resolve via `resolve` if authorized.
   - Exit `0` (`LOADED`, `integrity_ok: true`, `governance_current: true`): read every existing canonical `path` in `policy_docs` (all `required: true` entries plus any existing applicable optional entries; never skip missing, drifted, or unreadable required `policy_docs`), along with the canonical `path` of `workflows`, `required_skills`, and `selected_skills` (under `state.*` in default JSON, or top-level in `load --compact`; avoiding needless re-reads while resources remain valid, undrifted, and continuously in context). Always read the canonical `path` returned by AGC—never fall back to or repeatedly retry broken harness skill symlink paths rejected by native protection boundaries. Handle `optional_skills` and durable state recovery according to the active profile and resolved workflows (under `legacy_v1` or personal development profiles that resolve `workflow-routing` / `review-routing`, keep all on-demand optional-skill stage selection, durable Project State recovery per `workflow-routing` Section 6, stage gates, and independent Review records/budgets intact without weakening them).

## 5. Execution, Coexistence & Boundaries

1. On `RESOLVED`, call `read_file` on every existing canonical `path` in `policy_docs` (all `required: true` entries and any existing applicable optional entries; optional entries with `exists: false` and `path: null` do not block, whereas missing, drifted, or unreadable required entries must block), and on every canonical `path` in `workflows`, `required_skills`, and `selected_skills` before affected execution (avoiding needless re-reads while resources remain valid, undrifted, and continuously in context; never claim a policy doc or skill was applied merely from its name, and never fall back to broken harness symlink paths when canonical paths are available). If any required governance document, workflow, or skill remains unreadable after recovery, **STOP** affected substantive work immediately and report the exact blocked path. Treat `optional_skills` as candidates selected and loaded on demand per the active profile, resolved workflow stage, and task needs—never mechanically load all candidates or treat full candidate reading as a governance quality metric, and under `legacy_v1` or personal development profiles that resolve `workflow-routing`, never skip a stage or skill that `workflow-routing` determines is required merely because it first appeared as an optional candidate.
2. Follow the active catalog/profile's resolved `policy_docs`, workflows, and skills in the **same session** without restarting a redundant planning loop. Under `legacy_v1` or personal development profiles, preserve all resolved governance gates, independent review rules, and review budgets; under lightweight or `skills_only` profiles, apply only the resolved `policy_docs`, workflows (if any), and skills.
3. Preserve compatible native project/user rules; never overwrite global rule files. If a mandatory rule conflict cannot be resolved safely, stop and report `BLOCKED`.
4. **Delegation & Review Routing:** Continue using your native delegation mechanism and whatever review or gate policy the active profile or resolved workflows require (such as `review-routing` when resolved).
   - *Resolved delegation:* pass resolved workflow, stage, paths, and scope boundaries to the worker; never grant shell or write permissions to a read-only Reviewer just to invoke AGC.
   - *Unresolved / partially resolved delegation:* tool-capable workers inherit parent constraints and invoke the same AGC CLI for unresolved child domains.
5. `RESOLVED`, `LOADED`, `DISCOVERED`, and `.agc/tasks/*.json` are advisory resolution and integrity checks ONLY (`is_authorization_or_pass: false`). Never present them as user authorization, completed gates, OS-enforced permissions, or Review `PASS`, and do not print synthetic compliance tokens to normal users.
