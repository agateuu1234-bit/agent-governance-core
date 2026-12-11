# AGC Core v0.1 — Implementation Plan (`WP-V01`)

- **Date:** 2026-12-11
- **Branch:** `feat/agc-core-v0.1` (branched cleanly from `main` @ `14b815f`)
- **License:** `Apache-2.0` (`LICENSE`)
- **Workflow Level:** `W2 — Standard` (`workflow-routing` V1.1.0)
- **Section Reference Provenance:** All requirement section references in this plan (`§3`, `§4.3`, `§5`, `§5.2`, `§6`–`§14`) refer strictly to the user's `AGC — Transition from Research to Minimal Product v0.1` authorization prompt (validated in `EXP-MIN-01`/`EXP-MIN-02`), **never** to the frozen historical `WP-03` `0.3.0` architecture document.
- **Review Gates:** `V01-PLAN` (`L2`, before code) -> `V01-PREPR` (`L2`, full branch diff `main..HEAD` before candidate PR)

---

## 1. Governance & Lawful Scope Confirmation

1. **Lawful Independence from Blocked `WP-03`:**
   - Historical `WP-03` (`0.3.0` formal architecture specification on `phase3/architecture` @ `7d921aad`, `BLOCKED_AT_EXTENDED_CAP_8_OF_8`, `Rounds used: 8/8`, `Last independent verdict: CHANGES_REQUIRED`) and original Phase 4 (`P01`–`P09`) / Phase 5 (`HOLD`) remain completely untouched, frozen, and un-reset.
   - `AGC Core v0.1 — Lightweight Governance Resolver` (`WP-V01`) is a separately authorized, sharply contracted product scope grounded directly in the independently `PASS`ed `EXP-MIN-01` (`research/minimal-integration` @ `b8fb5f6b`, `L2 PASS 1/6`) and `EXP-MIN-02` (`research/exp-min-02` @ `99a889d4`, `L2 PASS 1/6`) implementations.
   - Historical research branches (`phase0/init`, `phase1/prior-art`, `phase2/experiments`, `phase3/architecture`, `research/minimal-integration`, `research/exp-min-02`) remain preserved in Git; branching `feat/agc-core-v0.1` from `main` keeps the candidate PR diff clean and prevents merging unreviewed historical blobs into `main`.
2. **Resource Routing (`resource-routing`):**
   - Python `>= 3.11` standard library only (`0` external runtime dependencies, `$0.00` incremental cash spend).
   - Because `setuptools` is not installed in the offline test environment, local verification uses `python3 -m agc_core` and a wrapper script, while `pyproject.toml` provides standard PEP 621 metadata for `pip install -e .` where `setuptools` is available.
3. **Core Principles:**
   - *AGC adds governance capabilities to existing agents, rather than building another agent system above them.*
   - *Reuse existing proven capabilities (`workflow-routing`, `review-routing`, `engineering-quality`, `resource-routing`, `Superpowers`). Validate only the integration delta.*

---

## 2. Target Repository Layout (`feat/agc-core-v0.1`)

- `LICENSE` (`Apache-2.0`) & `.gitignore`
- `pyproject.toml` (PEP 621 zero-runtime-dependency metadata, script entry `agc = agc_core.cli:main`)
- `agc_core/`
  - `__init__.py` (public Python API: `AgcBlockedError`, `parse_source_roots`, `load_catalog`, `discover_skills`, `resolve_task`, `load_state`)
  - `__main__.py` (`python3 -m agc_core` entrypoint)
  - `resolver.py` (deterministic catalog loader, strict frontmatter subset, path containment, discovery, resolution, and recovery validation)
  - `cli.py` (`resolve`, `load`, `discover` subcommands with structured JSON stdout)
- `skills/agc-integration/SKILL.md` (single authoritative shared Integration Skill)
- `examples/`
  - `examples/library/catalog.json`, starter workflows (`development-workflow`, `marketing-workflow`, `default-workflow`), starter skills (`code-verify`, `copywriting-check`, `general-checklist`, `sample-video-storyboard`)
  - `examples/catalog-with-existing-governance.json` (portable `--source-root gov=...` reference template)
  - `examples/third-party-skill-example/SKILL.md` (standard Agent Skill without custom AGC `kind`/`version`)
  - `examples/integrations/antigravity-rule.md`, `omp-entry.md`, `codex-agents-reference.md`
- `docs/`
  - `docs/V0_1_IMPLEMENTATION_PLAN.md` (this plan)
  - `docs/INSTALL_AND_ROLLBACK.md` (installation, preview diff, usage, rollback)
  - `docs/VERIFICATION_V0_1.md` (deterministic + live integration delta verification report)
- `README.md`, `ROADMAP.md`, `PROJECT_STATUS.md`, `DECISION_LOG.md`
- `tests/`
  - `tests/test_resolver.py`
  - `tests/test_install_preview_rollback.py`

---

## 3. CLI & Resolver Contract (`agc_core`)

Reuses and hardens `experiments/minimal_integration/agc_exp.py` (`99a889d4`) while keeping functions small (`<= 45` lines, `approx_cc <= 10`, stdlib only):

### 3.1 Subcommands (`cli.py`)
Top-level flags: `--library <path>` (required), `--source-root <alias=path>` (repeatable).
1. `resolve [--task-json STR | --task-file PATH] [--save PATH]` (reads stdin if neither json nor file is passed).
2. `load --state PATH [--task-id STR] [--workspace STR]`
3. `discover [--domain STR] [--harness STR] [--query STR]`

Exit codes: `0` (`RESOLVED`/`LOADED`/`DISCOVERED`), `1` (all `AgcBlockedError` conditions: `BLOCKED`), `2` (only `INVALID_TASK_INPUT` JSON/schema parse failures on `resolve`), `3` (`DRIFTED` / stale governance snapshot on `load`). All failure modes emit structured JSON with `"is_authorization_or_pass": false`.

### 3.2 Hardening Items (`F1`, `F2`, `F5`, `F6`)
- **`F1` (`OSError` -> `IO_ERROR`):** Wrap all file/directory reads and writes (`--task-file`, `--save`, `--state`, catalog, skill/workflow files) in `OSError` handlers raising `AgcBlockedError("IO_ERROR", detail=...)` instead of uncaught tracebacks.
- **`F2` (Fail-closed `skill_roots`):** Missing declared `skill_roots` subdirectories MUST raise `AgcBlockedError("MISSING_SKILL_ROOT", ...)`, never silently `return`.
- **`F5` (Schema-filtered state output):** `load_state` reconstructs the returned `state` dict using only schema-known keys (`schema == "agc-state/v1"`), stripping arbitrary untrusted fields injected into the JSON file.
- **`F6` (Strict minimal frontmatter subset without a full YAML parser):**
  - Supports `---`-fenced frontmatter; files starting with `---` without a closing `---` fail closed with `INVALID_FRONTMATTER`.
  - Strips matching outer single/double quotes on scalar values.
  - Keeps scalar keys (`name`, `version`, `kind`, `description`) strictly as strings (never splitting `[note] desc` into lists).
  - Supports indented folded/literal continuation (`>` / `|` / `>-` / `|-`) for `description` ONLY; rejects unsupported block scalars or nested mappings (`  subkey: val`) on structured list keys (`domains`, `tags`, `requires`, `compatible_harnesses`, `work_classes`, `required_skills`, `optional_skills`) with `UNSUPPORTED_FRONTMATTER`.
  - Supports single-line `[a, b]` and 2-space `  - item` lists on structured list keys.

### 3.3 Open-Ended Professional Skill Discovery (`discover_skills`)
- Distinguishes mandatory/workflow `required_skills`, workflow `optional_skills`, and task-specific `selected_skills`.
- `discover` excludes workflows and `kind == "integration-skill"`, filters optionally by `domain` (matches `domains`/`tags`), `harness` (annotates `harness_compatibility`: `compatible | incompatible | undeclared`), and `query` (case-insensitive substring match against `name`, `description`, `domains`, `tags`).
- Returns compact metadata ONLY (`name`, `version`, `description`, `domains`, `tags`, `requires`, `compatible_harnesses`, `source_root`, `rel_path`, `path`, plus `total_available`) — **never** full `SKILL.md` bodies.
- `resolve` accepts optional `selected_skills`, validates existence (`MISSING_SELECTED_SKILL`), resolves transitive `requires` dependencies with cycle detection (`MISSING_SKILL_DEPENDENCY` / `CIRCULAR_SKILL_DEPENDENCY`), and enforces declared `compatible_harnesses` when `harness` is supplied (`INCOMPATIBLE_HARNESS`; undeclared `compatible_harnesses` resolves fail-open so standard Agent Skills work seamlessly).

### 3.4 Recovery Validation Against Current Catalog (`load_state`, §5.2)
`load` validates BOTH stored file integrity AND current governance validity by sharing `_compute_resolution` with `resolve_task`:
1. Verifies `schema == "agc-state/v1"` and task fields (`CORRUPT_STATE_FILE`), plus optional `--task-id` (`TASK_MISMATCH`) and `--workspace` (`WORKSPACE_MISMATCH`).
2. Checks duplicate asset names (`DUPLICATE_STATE_REFERENCE`), unknown `source_root` (`UNKNOWN_SOURCE_ROOT`), unsafe `rel_path` / escaping symlinks (`PATH_TRAVERSAL_BLOCKED`), missing files (`MISSING_REFERENCED_ASSET`), and rebinds every `path` to its canonical resolved path.
3. Loads current `catalog.json` via `load_catalog`, rejects any saved workflow not present in current trusted workflows (`UNAPPROVED_WORKFLOW_IN_STATE`, exit `1`), and recomputes expected resolution for `(work_class, domains, selected_skills, harness)`.
4. Detects `missing_workflows`, `extra_workflows`, `missing_required_skills`, `extra_required_skills`, `missing_selected_skills`, `extra_selected_skills`, `path_drifted` (`(source_root, rel_path)` mismatch vs current catalog), and `drifted` (SHA256 mismatch) — exiting `3` (`DRIFTED`, `integrity_ok: false`, `governance_current: false`) whenever any mismatch exists.

---

## 4. Shared Integration Skill, Native Entries & Docs

- **`skills/agc-integration/SKILL.md`:** Covers when to invoke `resolve` vs skip trivial/unchanged steps (while forbidding bypassing dev/mixed gates), `discover` + `selected_skills` open-ended choice, automatic proportionate `--save .agc/tasks/<task_id>.json` (never global `current-task.json`), autonomous recovery via `load` + stop/re-resolve on exit `1`/`3`, coexistence with native rules & `review-routing` (no duplicate budget/launcher logic, no granting shell/write to read-only reviewers), no synthetic compliance tokens, and explicit disclaimer that `RESOLVED`/`LOADED` != Review `PASS` or runtime enforcement.
- **Harnesses & Coexistence:** Official support documented and verified for `Antigravity` and `OMP`; `Codex` provided strictly as a reference integration within verified Phase 2 bounds; untested harnesses (`Claude Code`, `OpenCode`, `Kimi Code`) explicitly marked unsupported/untested.
- **Install, Preview & Rollback (`docs/INSTALL_AND_ROLLBACK.md`):** Documents all 9 §9 items including `diff -u` config preview and exact rollback leaving pre-existing user files untouched.
- **Explicit Non-Goals (§12):** Zero LLM API calls, agent launcher, orchestrator, task scheduler, `review-routing`/budget/quota engine, CAS, multi-writer ledger, DB, daemon, MCP server, GUI, marketplace, full YAML parser, or copying unlicensed files from `antigravity-review-routing`.

---

## 5. Verification & Independent Review Plan (§10, §13)

1. **Gate `V01-PLAN` (`L2` Plan Review, `0/6`):** Read-only `omp/19.1.1` review of this plan before implementing `agc_core/`.
2. **Deterministic Tests (`tests/test_resolver.py`, `tests/test_install_preview_rollback.py`):**
   - Core routing, mixed work preservation, zero-CLI-edit pluggability, standard third-party skill support, `discover` metadata-only & `selected_skills` validation.
   - `F1`, `F2`, `F5`, `F6` edge cases; path traversal, escaping symlinks, tampered state `path` rebinding.
   - All 8 §5.2 negative recovery tests (deleted required skill, deleted `development-workflow`, unapproved workflow in state, catalog adds new required skill, mismatched task/workspace, path & SHA256 drift, unreadable/unwritable I/O, duplicate/malformed state refs).
   - Isolated `/tmp` install + `diff -u` preview + rollback test leaving pre-existing rules/skills untouched.
   - `py_compile`, complexity/CC screening, `git diff --check`, automated privacy scan (`PRIVACY_HITS: 0`), and relative link + GFM anchor check (`LINK_ERRORS: 0`, `ANCHOR_ERRORS: 0`).
3. **Focused Live Integration Delta (§10):** Reuse `EXP-MIN-01`/`EXP-MIN-02` `E4` findings where unchanged; verify ONLY the delta in isolated `/tmp`:
   - `D01` (`agy 1.5.29` `--mode auto --sandbox --add-dir`): open-ended `discover` + `resolve` + selective `read_file` on a natural storyboard task without compliance tokens.
   - `D02` (`agy 1.5.29`): fresh-session `load` catching newly added catalog required skill (exit `3` `DRIFTED`) and stopping/re-resolving before acting.
   - `D03` (`omp/19.1.1` `--tools read,bash`): executing `python3 -m agc_core` `discover` & `resolve` cleanly via `omp-entry.md` without modifying `~/.omp/`.
   - Live config SHA256 snapshot verification (`live_config_unchanged: true`, `$0.00` incremental cash).
4. **Gate `V01-PREPR` (`L2` Full-Branch Pre-PR Review, `0/6`):** Read-only `omp/19.1.1` inspection of the full `main..HEAD` diff before opening the candidate PR (no merge, no release, no live deployment).
