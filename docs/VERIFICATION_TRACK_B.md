# Verification Report — Track B (`WP-TB-01`: Central Skills Lifecycle Management)

- **Work Package:** `WP-TB-01` (`feat/track-b-skills-lifecycle`, branched from `main` @ `6e83139`)
- **Methodology:** `W2 — Standard` (`TB-PLAN` L2 PASS `2/6` via `opencode-go/glm-5.3` -> TDD Red/Green -> Deterministic + AST Quality Checks -> Isolated Real OSS Acceptance)
- **Incremental Cash Spent:** `$0.00`
- **Live Environment Impact:** `0` modifications to live user configs, official `v0.1-6e83139` install, or live central library.

---

## 1. Automated Unit & Regression Suite (`unittest`)

Command:
```bash
python3 -m unittest discover -s tests -v
```
Result: **`Ran 16 tests in 5.188s — OK`** (`0` failures, `0` errors):
- `test_install_preview_rollback` (`1/1` OK) — backward compatibility preserved.
- `test_resolver` (`7/7` OK) — existing resolution, traversal/symlink bounds, F1/F2/F5/F6 hardening, 8 negative recovery checks, pluggable workflow discovery preserved (`100%` backward compatible).
- `test_skills_manager` (`8/8` OK):
  1. `test_vercel_v2_computed_hash_vectors_and_crlf_exclusions`: exact match against all 3 published `vercel-labs/skills` v2 `computedHash` vectors (`e3b0c442...` / count `0`, `93c36952...` / count `1`, `b22c4d22...` / count `2` with CRLF→LF + `metadata.json` + `__pycache__` exclusions) and fail-closed `UNSAFE_SYMLINK`.
  2. `test_corrupt_lockfile_fails_closed_across_all_commands`: `CORRUPT_LOCKFILE` (exit `1`) across `discover`, `resolve`, `load`, `skill list`, `skill verify`.
  3. `test_full_lifecycle_inspect_install_discover_resolve_update_drift_rollback_uninstall`: script non-execution sentinel verified across `inspect`/`install`/`update`; full package + nested `metadata.version` preserved; non-`SKILL.md` reference update triggers `agc load` exit `3` (`DRIFTED`); symmetric `--rev` / default `rollback` + `10`-revision oldest rollback restores exit `0` (`LOADED`); `skill verify` exit `0`/`3`/`1`; `uninstall --keep-backup` archives backup without touching external roots.
  4. `test_security_license_ownership_and_atomic_staging_fail_closed`: `UNAPPROVED_GOVERNANCE_KIND` (`domain-workflow` & `integration-skill`), `DUPLICATE_RESOURCE_NAME`, `UNVERIFIED_LICENSE` + `--allow-unlicensed`, `RESTRICTED_LICENSE` (`GPL-3.0` + frontmatter permissive spoof over repo GPL), `SECURITY_CHECK_FAILED` (`curl | bash` + internal-symlink security scan), `UNSAFE_SYMLINK` (out-of-package symlink rejected), path-traversal lockfile key rejected (`CORRUPT_LOCKFILE`), `EXTERNAL_RESOURCE_PROTECTED` / `UNMANAGED_LIBRARY_SKILL` across `update`/`rollback`/`uninstall`, `adopt`, `REQUIRED_BY_WORKFLOW`, clean `.agc-staging/` invariant.
  5. `test_managed_integrity_enforcement_resolve_load_discover_rollback`: tampered `references/guide.md` and `SKILL.md` block `resolve` for the affected skill (`MANAGED_SKILL_DRIFTED`, exit `1`) while leaving unrelated tasks (exit `0`), `discover` (`integrity_ok: false`), `skill verify` (exit `3`), `load` (exit `3`), and `rollback` unblocked.
  6. `test_rollback_quarantines_unverified_and_restores_full_metadata`: tampered active directory moves to `.agc-backups/<name>/unverified-<ts>-<uuid>/` (`quarantined_unverified_path`), never enters `previous_revisions`, and restores full v1 metadata (`version`, `commit`, `has_scripts`, `script_files`, `compatible_harnesses`).
  7. `test_uninstall_transitive_workflow_protection_and_atomic_io_failure`: blocks transitive workflow dependency (`REQUIRED_BY_WORKFLOW`) and rolls back active skill restoration on simulated `_save_lockfile` `STATE_IO_ERROR`.
  8. `test_library_write_lock_busy_and_concurrent_installs`: verifies POSIX `fcntl.flock` `LIBRARY_LOCK_BUSY` contention and 2-process concurrent `install` preserving both entries with zero hidden staging directories left in `skills/`.

---

## 2. Static & Code Quality Checks (`engineering-quality`)

- `python3 -m compileall -q agc_core tests`: exit `0`.
- `git diff --check`: exit `0`.
- AST size & complexity audit across `agc_core/*.py`:
  - `agc_core/__init__.py`: `52` non-comment LOC, max branches=`0`
  - `agc_core/__main__.py`: `5` non-comment LOC, max branches=`0`
  - `agc_core/cli.py`: `120` non-comment LOC, max branches=`8`
  - `agc_core/resolver.py`: `778` non-comment LOC, max branches=`14`
  - `agc_core/skills_manager.py`: `877` non-comment LOC, max branches=`22`

---

## 3. Isolated Real Open-Source Acceptance (`/tmp/agc_tb_acceptance`, cleaned after verification)

1. **`remotion-dev/skills` (`remotion-best-practices`, v`4.0.549`, commit `95b307d6c8b2de01548b5c8f8a1e396c18c83bbd`, `129` files, `6` script files):**
   - `skill inspect`: exit `0`, `license: UNKNOWN`, `license_class: unknown`, `security_findings: []`, zero disk writes, zero script execution.
   - `skill install`: exit `1`, `BLOCKED` (`UNVERIFIED_LICENSE`), zero leftover files or `skills-lock.json`.
2. **`coreyhaines31/marketingskills` (`MIT`, commit `0e8a5183e8c9837db26a5645cdb536912c548ceb`):**
   - Installed `content-strategy` (v`2.1.9`, `4` files, `package_sha256: 36d68269151f5cf18c122516124e9427a1034132a2eb4ba977cb96a6c5ab927c`) and `social` (v`2.7.1`, `13` files, `package_sha256: 04a090089fa5f39d2ddbe1ae1db0548a66101c8a541f8b3874769643bfcef7ad`) once into central library.
   - `skill verify`: exit `0` (`VERIFIED`, count `2`).
   - `discover --query content-strategy` & `resolve --save`: immediately discovered and resolved `content-strategy` + `social` (`ownership: "managed"`) without modifying `catalog.json` or workflows, emitting `package_sha256` into `state.json`.
   - **Cross-harness single-copy read:** isolated headless `agy` (`gemini-4-hydrogen-low`) and isolated `omp` (`-p --no-session --no-context-files --no-rules --no-skills --no-tools --tools read`) both read the exact same central `skills/content-strategy/SKILL.md` (`name: content-strategy`, `metadata.version: 2.1.9`, `# Content Strategy`) with `0` per-agent copies.
   - **Update / Drift / Rollback / Uninstall:** updated `content-strategy` via a local git mirror modifying only a non-`SKILL.md` reference file (`2df7cf05...` -> `8ee6420d...`, `package_sha256` -> `ea31f924...`) -> `agc load` returned exit `3` (`DRIFTED`) -> `skill rollback` restored commit `2df7cf05...` -> `agc load` returned exit `0` (`LOADED`) -> `skill uninstall social` exited `0` (`UNINSTALLED`).

---

## 4. Antigravity Sandbox Findings & Real-Project Trial Evidence (`agc-promo-trial`)

### 4.1 Real-Project Dynamic Routing Trial (`agc-promo-trial`, Non-Development Task)
Observed tool telemetry from a fresh Antigravity session in a separate real mini-program promotion worktree (`agc-promo-trial`, user prompt did **not** mention AGC):
- Automatically read the shared `agc-integration` skill.
- Executed `agc discover` and `agc resolve`.
- Classified the task accurately as `non-development` across `marketing`, `growth`, and `research` domains; selected `resource-routing`; read both `default-workflow` and `resource-routing`; continued project analysis and promotion research in the **same session** without triggering software development workflow gates.
- Confirmed limitations & observations (preserved without redundant re-testing):
  1. First `agc discover` call failed with `No module named agc_core` under macOS sandbox before succeeding on the second attempt (root cause & least-privilege fix below).
  2. Existing 21 skills lacked marketing/growth/content skills — directly confirming Track B's value.
  3. Shared Integration Skill was read twice consecutively (minor observation; no complex deduplication mechanism added).
  4. Automatic snapshot save/resume and real high-token LLM auto-compaction were not exercised in this trial.

### 4.2 Root Cause of `No module named agc_core` & Minimal-Privilege Sandbox Fix
- **Empirical Headless Probe (`agy 1.5.29`):** `--sandbox --add-dir` and `--sandbox --settings` probes confirmed `agy -p --sandbox` blocks all `Bash`/`run_command` executions unconditionally (`denied_actions: [{"action": "command", "display_name": "Bash"}]`).
- **Root Cause Reproduction (`cd /tmp && <HOME>/.local/bin/agc --help` in Standard Sandbox Mode):** Exit `1`, `No module named agc_core`. On macOS, Seatbelt (`sandbox-exec`) blocks reading paths outside the active workspace, `/tmp`, and system toolchains by default — hiding `<HOME>/.local/share/agc/releases/...` (`PYTHONPATH`), the central library, and external `--source-root` paths on attempt 1; attempt 2 succeeded only after sandbox bypass. (Future wrapper hardening note: invoke `python3 -P` so CWD `./agc_core` cannot shadow the locked release when invoked from the AGC source repo.)
- **Official Native Least-Privilege Recommendation (`https://antigravity.google/docs/sandbox.md`, *"CLI permissions integration"*):** Add read-only `read_file(<abs-path>)` allow rules in `<HOME>/.gemini/antigravity-cli/settings.json` (`permissions.allow`) for `<HOME>/.local/bin/agc`, `<HOME>/.local/share/agc`, and read-only external `--source-root` directories so macOS Seatbelt mounts them **read-only inside the sandbox**. Read-only commands (`discover`, `resolve`, `load`) then succeed on attempt 1 inside Standard Sandbox Mode with zero network access, zero outside-workspace writes, and zero global sandbox disabling (only mutating/network commands such as `skill install`/`update` ever need outside-sandbox approval). Live settings were **not** modified by this session.
