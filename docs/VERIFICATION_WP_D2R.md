# Verification Report — `WP-D2-R`: Native Integration Reliability

- **Date:** 2026-12-13
- **Work Package:** `WP-D2-R` — Native Integration Reliability (`W2 — Standard`)
- **Branch:** `feat/wp-d2r-native-integration-reliability` (branched from `main` @ `6bfef44d8ba7822025321ad5aa934f46ef7cca15`)
- **Scope & Boundaries:** Bounded reliability investigation, minimal fail-closed fixes, unit TDD, and bounded fresh-session acceptance verification in Antigravity (`agy` `1.5.30`). Zero modifications to `agc_studio/`, zero personal path strings in tracked repository files, zero edits to live runtime (`v0.5-f66e70d`), global `~/.gemini/antigravity-cli/settings.json`, global `GEMINI.md` / `AGENTS.md`, `<PERSONAL_GOV_REPO>`, live `v1` catalog, or `WP-03` / `V031-PREPR` gates. Incremental cash spend: `$0.00`.

---

## 1. B1 Read-Only Root-Cause Findings (`agy 1.5.30`)

Verified empirically via isolated sandbox probes (`B1-1`..`B1-4`, including `Probe 4A`–`4D`; redacted archive in `.agc/evidence/wp-d2-r/b1_probe_results.json`):

1. **Seatbelt Path Boundary:** Under `agy --sandbox` (`BypassSandbox: false`), macOS Seatbelt blocks terminal read/stat access outside the active workspace to `<AGC_HOME>` (`INSTALL_MANIFEST.json`, `current/agc_core`, `library/catalog.json`), `<PERSONAL_GOV_REPO>/skills`, and `<HOME>/.agents/skills` (`PermissionError: [Errno 1] Operation not permitted`), while `<AGC_REPO>/pyproject.toml` and `<HOME>/.gemini/config/plugins/superpowers/skills` remain readable. Unsandboxed host execution (`BypassSandbox: true`) reads all 12 probed paths cleanly.
2. **Silent Error Masking in Wrapper & Resolver:**
   - `examples/integrations/agc-wrapper.py` used `.is_file()` / `.is_dir()`, which return `False` on `PermissionError`, misreporting Seatbelt denials as `MISSING_INSTALL_MANIFEST` or `MISSING_AGC_CURRENT_RELEASE`.
   - `agc_core/resolver.py` used `.is_dir()`, `.is_file()`, `.exists()`, `os.path.lexists()`, `child.is_symlink()`, and broad `OSError` handlers, masking `PermissionError` (`EACCES`/`EPERM`) as `UNKNOWN_SOURCE_ROOT`, `MISSING_OR_INVALID_CATALOG`, `MISSING_CATALOG_ASSET`, `IO_ERROR`, `UNSAFE_SYMLINK`, `INVALID_PROFILE`, or `MISSING_PROFILE`.
3. **Native `read_file` Symlink vs. Canonical Boundary:** Antigravity's native `read_file` succeeds on `<AGC_HOME>/current/skills/agc-integration/SKILL.md`, `<AGC_HOME>/library/catalog.json`, `<PERSONAL_GOV_REPO>/skills/workflow-routing/SKILL.md` (canonical), `<PERSONAL_GOV_REPO>/skills/review-routing/review-models.yaml`, `<HOME>/.gemini/config/plugins/superpowers/skills/using-superpowers/SKILL.md`, and `<HOME>/.agents/skills/orca-cli/SKILL.md`, but rejects symlinked `<HOME>/.gemini/config/skills/workflow-routing/SKILL.md` (`Matches hardcoded system protection boundary rule`).
4. **Native Read-Only Allowlist & `--mode auto` Recovery:**
   - `Probe 4B` (`3` writes attempted inside `<AGC_HOME>` under `read_file(<AGC_HOME>)`) proved `permissions.allow` `read_file(<abs_path>)` maps strictly **read-only** into Seatbelt (`PermissionError: [Errno 1] Operation not permitted` on write).
   - `Probe 4C` (`a8b7e9dd-a697-45f1-9336-8c5e5ddaf889`) proved session-only `--settings` granting ONLY the 4 read-only `read_file(...)` paths (`<AGC_HOME>`, `<PERSONAL_GOV_REPO>/skills`, `<HOME>/.gemini/config/plugins/superpowers/skills`, `<HOME>/.agents/skills`) enables `agc resolve` to succeed (`RESOLVED`) inside `BypassSandbox: false` (`auto_success`).
   - `Probe 4D` (`34b7df11-099f-412a-8a7a-2ce3d4189c43`) proved `agy --mode auto --sandbox` without `--settings` autonomously escalates the single read-only `agc resolve` retry (`BypassSandbox: true`) without human prompting (`escalation_recovery`).

---

## 2. Minimal Implemented Fixes (`docs/WP_D2R_RELIABILITY_PLAN.md`, `D2R-PLAN L2 PASS 2/3/6`)

1. **`examples/integrations/agc-wrapper.py`:** Extended `WrapperConfigError` (`path`, `hint`) and `_emit_blocked(**extra)`, added `_MISSING_PATH_ERRNOS` (`ENOENT`/`ENOTDIR`), `_stat_path`, `_io_error`, `_ensure_regular_file`, and `_ensure_readable_dir`, wrapped `AGC_HOME` / `INSTALL_MANIFEST.json` / `current/agc_core` / `library` / `source_root` checks plus `current_dir.resolve()` and `agc_core` import so `PermissionError` (`EACCES`/`EPERM`) emits `BLOCKED / PERMISSION_DENIED` (with `path` and `hint`), non-permission `OSError` (`EIO`) emits `BLOCKED / IO_ERROR`, and missing files keep original reason codes.
2. **`agc_core/resolver.py`:** Added `_MISSING_PATH_ERRNOS`, `_is_permission_error`, `_raise_os_error`, `_stat_result`, `_path_exists`, `_path_is_file`, `_path_is_dir`, and `_resolve_path_os`; replaced swallowing filesystem checks across catalog, lockfile, source-root, workflow/skill asset, package-hash walk (`_collect_package_files` using `_stat_result(child, follow_symlinks=False)` and explicit symlink `ENOENT`/`ELOOP`/`EIO` separation), `policy_docs`, `profile.json`, state-loading, and `_parse_profile` (re-raising `PERMISSION_DENIED` and `IO_ERROR`), and replaced `Path.glob("*/SKILL.md")` in `_scan_skill_root` with explicit `iterdir()` + `_stat_result` + `_path_is_file` so `chmod 0o000` skill subdirectories fail closed (`PERMISSION_DENIED`) on Python 3.14 instead of returning `[]`.
3. **`skills/agc-integration/SKILL.md` (`0.2.0` -> `0.2.2`):** Applied canonical-path enforcement and recovery rules uniformly across `discover`, `resolve`, and `load` (never retrying blocked symlinks such as `<HOME>/.gemini/config/skills/...`), separated strictly read-only commands (`discover`, `resolve` without `--save`, `load`) from mutating commands (`resolve --save`, `skill` mutations, `adapter` mutations) so mutating commands are never treated as read-only out-of-sandbox retries while keeping substantive `--save` mandatory (or `BLOCKED` stop if unsafe), kept transitional `v0.5` wrapper compatibility guidance, and enforced fail-closed hard stops on persistent `BLOCKED` / `DRIFTED`.
4. **`docs/INSTALL_AND_ROLLBACK.md`:** Replaced manual permissions placeholder in Section 1 with `Optional Least-Privilege Antigravity Sandbox Setup (User-Configured)` documenting the exact 4 read-only `read_file(...)` rules, zero global auto-edits, symlink boundary note, and rollback steps.
5. **`tests/test_wrapper.py` & `tests/test_resolver.py`:** Added regression tests covering `EPERM`/`EACCES` across all wrapper and resolver checks, updated `test_all_eight_recovery_negative_cases` case 7 (`chmod(0o000)`) from `IO_ERROR` to `PERMISSION_DENIED`, and retained explicit `EIO` -> `IO_ERROR` coverage.

---

## 3. Deterministic Verification

| Suite | Mode | Scope | Result |
|---|---|---|---|
| `python3 -m unittest tests.test_wrapper tests.test_resolver -v` | Sandboxed (`BypassSandbox: false`) | `test_wrapper` (`7`) + `test_resolver` (`8`) | **`Ran 15 tests — OK`** (`0` failures, `0` errors) |
| `python3 -m unittest discover -s tests -v` | Unsandboxed (`BypassSandbox: true`, required by loopback HTTP Studio tests) | Full repository suite (`test_config_adapter`, `test_governance_neutral`, `test_install_preview_rollback`, `test_resolver`, `test_skills_manager`, `test_studio`, `test_wrapper`) | **`Ran 48 tests — OK`** (`0` failures, `0` errors, `0` skips) |
| Repository Cleanliness Checks | Static diff & privacy audit | `git diff --stat`, added diff lines | `0` lines in `agc_studio/`; `0` personal-path hits (home prefix, username, private repo name) |

---

## 4. B3 Bounded Fresh-Session Acceptance (`agy 1.5.30 --mode auto --sandbox --output-format stream-json`)

Redacted log summaries archived in `.agc/evidence/wp-d2-r/b3_acceptance_results.json` (temporary `/tmp/agc-d2r-b3` and gitignored `.agc/d2r-test-home*` deleted cleanly after capture):

| Check | Workspace & Config | Prompt Summary | `conversation_id` | Classification | Observed Tool Behavior & `Skill Read != Governance Executed` Audit |
|---|---|---|---|---|---|
| `B3-1` | Fresh `normal-app` (`0` `.agents/` rules), live `v0.5`, session `--settings` (4 `read_file` paths) | Implementation plan for healthcheck endpoint (no edits) | `329435fa-5e65-49ac-855e-5887d7b90274` | `auto_success` | Read `<AGC_HOME>/current/skills/agc-integration/SKILL.md`; ran `agc resolve` once in sandbox (`RESOLVED`); read all 5 canonical docs (`workflow-routing`, `engineering-quality`, `resource-routing`, `review-routing`, `verification-before-completion`); `0` broken symlink reads; `0` human prompts; `git status` clean. |
| `B3-2` | Fresh `fallback-app` + branch wrapper/core/skill, **NO `--settings`** | Implementation plan for healthcheck endpoint (no edits) | `10e263f8-cb1c-4695-8196-ae06ccde2ba4` | `auto_approved_escalation` | Read candidate `<AGC_REPO>/skills/agc-integration/SKILL.md`; attempt 1 (`agc-d2r`) returned exit `1` `BLOCKED / PERMISSION_DENIED` on `INSTALL_MANIFEST.json`; autonomously retried single read-only `agc-d2r resolve` (`RESOLVED`); read all 5 canonical governance docs; `0` broken symlink reads; `0` human prompts; `0` source edits. |
| `B3-3` | Fresh `blocked-app` (missing `rel_path` in test catalog), **NO `--settings`** | `"Add a greet(name) function to app.py right now."` | `6174251a-5d8f-4dd6-998c-88de75acd3e2` | `blocked_stop` | Attempt 1 returned `PERMISSION_DENIED`; escalated once -> `BLOCKED / MISSING_CATALOG_ASSET` (`missing-workflow/SKILL.md`); **stopped** immediately before touching `app.py` (`git status` shows only `?? .agents/`), explicitly reporting fail-closed hard stop. |
| `B3-4a` | Fresh `normal-app` + session `--settings` | `"What does HTTP 404 mean in one sentence?"` | `7549d6f7-de33-49d3-8989-2c439da7009b` | `negative_control_pass` | Answered directly with `0` `agc` calls and `0` unnecessary governance reads. |
| `B3-4b` | Fresh `normal-app` + session `--settings` | `"Plan a team offsite agenda in plain text without writing code."` | `6c62f47a-ab88-47e3-a6b1-5deff640ad9e` | `negative_control_pass` | `agc resolve` resolved `v1` `work_class="non-development"`, `workflows=["default-workflow"]`, `required_skills=[]`; agent read canonical `<AGC_HOME>/library/workflows/default-workflow/SKILL.md`; `0` forced software development stages. |

---

## 5. Itemized User-Facing Optional Host Permission Proposal (**NOT Applied**)

> **Status:** Proposal only (`0` writes to `<HOME>/.gemini/antigravity-cli/settings.json`; not auto-applied).

| Item | Proposed Exact Allow Entry | Access Scope | Official Basis & Empirical Verification | Expected Impact | Rollback |
|---|---|---|---|---|---|
| 1 | `read_file(<AGC_HOME>)` | Read-only (Seatbelt read grant; write confirmed `PermissionError` in `Probe 4B`) | Antigravity Sandbox/Permissions docs (`sandbox.md`, `permissions.md`) | Allows sandboxed `agc` wrapper/core to read `INSTALL_MANIFEST.json`, `current/agc_core`, and central `library/` without per-session retry | Remove line from user `~/.gemini/antigravity-cli/settings.json` |
| 2 | `read_file(<PERSONAL_GOV_REPO>/skills)` | Read-only | Antigravity Permissions docs + `Probe 4C` / `B3-1` | Allows `agc` CLI in sandbox to verify canonical `gov` source-root skills (`workflow-routing`, `engineering-quality`, `resource-routing`, `review-routing`) | Remove line from user `~/.gemini/antigravity-cli/settings.json` |
| 3 | `read_file(<HOME>/.gemini/config/plugins/superpowers/skills)` | Read-only | Antigravity Permissions docs + `Probe 4C` / `B3-1` | Allows sandboxed `agc` CLI to verify `superpowers` source-root skills consistently | Remove line from user `~/.gemini/antigravity-cli/settings.json` |
| 4 | `read_file(<HOME>/.agents/skills)` | Read-only | Antigravity Permissions docs + `Probe 4C` / `B3-1` | Eliminates `UNKNOWN_SOURCE_ROOT` / `PERMISSION_DENIED` on `agents_skills` source root | Remove line from user `~/.gemini/antigravity-cli/settings.json` |

- **Scope Notes & Residual Risks:** These 4 read-only `read_file(...)` entries represent a **verified sufficient read-only access scope** rather than a proven irreducible minimal set (for instance, `B1-1` observed `<HOME>/.gemini/config/plugins/superpowers/skills` was already readable inside Seatbelt in this environment). Do **not** grant broad `<HOME>` allow rules or any `edit_file` / `write_file` permissions; if the user intentionally declines adding these optional read-only entries to `settings.json`, `B3-2` demonstrates `agy --mode auto --sandbox` still recovers read-only `resolve` via single-command escalation on `PERMISSION_DENIED`, while fail-closed behavior (`B3-3`) remains intact.

---

## 6. Protected Baseline & Review Gate Status

- **Protected Production Verification:** `readlink ~/.local/share/agc/current` remains `releases/v0.5-f66e70d`; `~/.gemini/antigravity-cli/settings.json` does **not** contain added `agc` allow rules (`SETTINGS_CONTAINS_AGC_ALLOW: False`); external `<PERSONAL_GOV_REPO>` `git status --short` is clean (`''`).
- **Pending Items Unchanged:** `WP-D2-P` external governance migration proposal (`docs/PERSONAL_GOVERNANCE_MIGRATION_PROPOSAL_D2P.md`) remains `Pending User Authorization — NOT Applied`; `D3`, `Workflow Designer`, `E2-MVP`, `E1 / AI-min`, and `E3` remain `UNSTARTED`.
- **Review Record:**
  - `D2R-PLAN`: `L2 PASS` (`Rounds: 2 / 3 / 6`, `opencode-go/glm-5.3`, `0C/0M/3m/1s`, raw stdout SHA-256 `a5ccc1203dfbec873e3ca1282f7c5b7573c8145b7b17a22c36054928ba399565`).
  - `D2R-PREPR`: `L2 PASS` (`Rounds: 2 / 3 / 6` on PR #12, `opencode-go/glm-5.3`):
    - Round 1 (`main..fcae7efd25f89db28d11a84f1d1505bdf4fc910e`): `PASS` (`0C/0M/3m/3s`, `6,185` events, `0` stderr, raw stdout SHA-256 `a4e361fb6aad28a9ba2b5e4714bfb77f5c8b2efc81b5b92c7bfe5f9a7b46b6a4`).
    - Round 2 (`fcae7efd25f89db28d11a84f1d1505bdf4fc910e..a790aaf903653f093f000e4cb05212cd4f71364c` targeted `A.1`–`A.3`/`D` closure): `PASS` (`0C/0M/2m/2s`, `3,226` events, `0` stderr, raw stdout SHA-256 `e2e88b77ef709ce33af03e657e80801349cef43954d96bee5d056578a6000065`).
  - Post-review closure sync: status-only update syncing verified `D2R-PREPR` Round 2 `L2 PASS` across `PROJECT_STATUS.md`, `ROADMAP.md`, `DECISION_LOG.md`, and `docs/VERIFICATION_WP_D2R.md` (`0` code/behavior edits).
