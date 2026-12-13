# WP-D2-R Plan — Native Integration Reliability (`Antigravity` Auto/Sandbox)

- **Work Package:** `WP-D2-R` (bounded follow-up after `WP-D2-P` PR #11 merge @ `6bfef44`)
- **Branch:** `feat/wp-d2r-native-integration-reliability`
- **Production Runtime Baseline:** `v0.5-f66e70d` (untouched during investigation, planning, and verification)
- **Author Model Family:** `google` (excluded from independent `D2R-PLAN` and `D2R-PREPR` reviewers)
- **Incremental Cash Cap:** `$0.00`

---

## 1. Context, Acceptance Inputs & Scope Boundaries

### 1.1 Observed Real-World Failure Inputs
Across fresh Antigravity (`agy`) sessions in normal projects under default `Auto` / Terminal Sandbox mode, recurring governance failures follow a consistent pattern:
1. The integration skill (`skills/agc-integration/SKILL.md`) is read cleanly from `<AGC_HOME>/current/skills/agc-integration/SKILL.md`.
2. Symlinked governance skill paths surfaced in native prompt metadata (e.g., `<HOME>/.gemini/config/skills/workflow-routing/SKILL.md`) trigger Antigravity's hardcoded system protection boundary rule, whereas the underlying canonical target succeeds via native `read_file`.
3. Sandboxed shell execution of `agc resolve` fails with `BLOCKED / MISSING_INSTALL_MANIFEST` (or `MISSING_AGC_CURRENT_RELEASE` when `--library` skips manifest resolution), even though `INSTALL_MANIFEST.json` and `current/` exist on disk and are readable via native `read_file`.
4. After an explicit human recovery prompt and native command escalation, `agc resolve` and governance reads succeed; however, fresh sessions in other normal projects reproduce the same failure, and agents fail to recover autonomously or fail to stop affected substantive work.

### 1.2 Hard Scope Lock & Non-Goals
- **No architectural rewrite:** Do NOT rewrite the AGC CLI, convert AGC into an MCP server, or copy full governance assets into every workspace.
- **No new subsystems:** Do NOT introduce daemons, auth/permission brokers, lifecycle hooks, background schedulers, or a permission management subsystem.
- **No global or production mutations:** Do NOT modify `<HOME>/.gemini/antigravity-cli/settings.json`, `<HOME>/.gemini/config/GEMINI.md`, `<HOME>/.codex/`, `<HOME>/.omp/`, external personal governance repositories, live `v1` catalog, or live production release `v0.5-f66e70d`.
- **Governance neutrality:** Never hardcode personal repository paths into `agc_core`, `examples/`, or `skills/agc-integration/SKILL.md`.
- **No premature track work:** Do NOT implement D3, Onboarding UI, Visual Profile/Workflow Designers, E2-MVP, or AI-min.

---

## 2. B1 Empirical Root-Cause Findings (`agy 1.5.30`, macOS Seatbelt)

Controlled read-only probes executed in isolated fresh git repos (zero global config edits) established four concrete root causes:

| Probe | Mechanism Tested | Observed Outcome | Root Cause |
|---|---|---|---|
| **B1-1** | Python `os.stat` / `open` inside `BypassSandbox: false` vs `true` | Workspace, `<HOME>/.local/bin/agc`, and `<HOME>/.gemini/config/plugins/superpowers/skills` succeed; `<AGC_HOME>`, `INSTALL_MANIFEST.json`, `current/agc_core`, `library/catalog.json`, external `<SOURCE_ROOT>` dirs, and symlinked/canonical governance skills raise `PermissionError(errno=1)` inside Seatbelt (`true` succeeds for all 12). | **RC-1:** macOS Seatbelt (`sandbox-exec`) blocks `<AGC_HOME>` and external `<SOURCE_ROOT>` directories unless explicitly allowed in `permissions.allow`. |
| **B1-2** | `agc resolve` under `BypassSandbox: false` (default & `--library`) vs `true` | Default returns `EXIT 1 BLOCKED / MISSING_INSTALL_MANIFEST`; `--library` returns `EXIT 1 BLOCKED / MISSING_AGC_CURRENT_RELEASE`; unsandboxed returns `EXIT 0 RESOLVED` with canonical `path` fields. | **RC-2:** `examples/integrations/agc-wrapper.py` (lines 94, 113, 175, plus `:101` `OSError`) and `agc_core/resolver.py` (lines 57, 66, 71, 83, 88, 92, 99, 109, 124, 126, 146, 268, 282, 284, 294, 296, 306, 378, 383, 462, 523, 659, 664, 666, 1107, 1119, 1255, 1368) use `Path.is_file()` / `Path.is_dir()` / `Path.exists()` / `os.path.lexists()`, or catch `OSError` as `IO_ERROR`, swallowing `PermissionError` and emitting false `MISSING_*` / `UNKNOWN_SOURCE_ROOT` / `UNSAFE_SYMLINK` diagnostics or silently skipping `skills-lock.json` / default `profile.json` / package files. |
| **B1-3** | Native `read_file` tool across canonical vs symlink vs plugin paths | `<AGC_HOME>/current/skills/agc-integration/SKILL.md`, canonical `<SOURCE_ROOT>/workflow-routing/SKILL.md`, `plugins/superpowers/...`, `<HOME>/.agents/skills/...`, and `catalog.json` succeed; `<HOME>/.gemini/config/skills/workflow-routing/SKILL.md` symlink fails with `Matches hardcoded system protection boundary rule`. | **RC-3:** Antigravity's native prompt skill list advertises symlink paths under `<HOME>/.gemini/config/skills/...` that cross a hardcoded native protection boundary, even though canonical targets returned by `agc resolve` are directly readable. |
| **B1-4** | Session-only `agy --mode auto --sandbox` (`--settings` vs unconfigured fallback) | **Probe 4A** (no `--settings`, `BypassSandbox=false`): `MISSING_INSTALL_MANIFEST`. **Probe 4B** (`read_file(<AGC_HOME>)`): write open to `<AGC_HOME>/.d2r_write_probe` raises `PermissionError` (strict read-only mount verified), wrapper reads manifest/core/catalog, then `resolver` hits `UNKNOWN_SOURCE_ROOT` on unmounted source roots. **Probe 4C** (`read_file` on `<AGC_HOME>` + 3 declared source roots): `agc resolve` exits `0` (`RESOLVED`) inside `BypassSandbox=false`, and native `read_file` reads canonical `workflows[0].path`. **Probe 4D** (no `--settings`, `BypassSandbox=false` fails -> retry single `agc resolve` with `BypassSandbox=true`): `agy --mode auto` automatically approved the safe, reversible read-only retry without human prompting (`EXIT 0 RESOLVED`). | **RC-4:** Native `read_file(<abs_path>)` rules in `permissions.allow` map **strictly read-only** into macOS Seatbelt and allow `auto_success` in `BypassSandbox=false`; without them, `agy --mode auto` empirically supports single-command `BypassSandbox: true` `auto_approved_escalation` for read-only `agc resolve`, which `skills/agc-integration/SKILL.md` (`v0.2.0`) currently fails to instruct alongside canonical-path-only and fail-closed stop rules. |

*(Official docs verified: `antigravity.google/docs/sandbox.md`, `permissions.md`, `cli/reference.md`.)*

---

## 3. Minimal Solution Architecture & Planned Changes (B2 / B4)

Because empirical probing proved **two distinct layers** fail in normal sessions—(1) `agc` masking `PermissionError` as `MISSING_*` / `UNKNOWN_SOURCE_ROOT` / `UNSAFE_SYMLINK` or silently bypassing `skills-lock.json` / default `profile.json` / package files, and (2) `agc-integration` lacking canonical-path and single-escalation/fail-closed guidance—minimal fixes are justified in the wrapper, core diagnostic helper, integration skill, docs, and unit tests while keeping `agc_studio/` untouched (`0` diffs) and preserving 100% backward compatibility for genuine missing/invalid files.

### 3.1 `examples/integrations/agc-wrapper.py`
- Extend `WrapperConfigError.__init__` (`examples/integrations/agc-wrapper.py:28-33`) cleanly to accept optional keyword-only diagnostic fields:
  `def __init__(self, reason: str, detail: str, *, path: str | None = None, hint: str | None = None) -> None`
- Add small stdlib `os.stat`-based probe helpers (`_is_permission_error`, `_probe_stat`, `_ensure_readable_file`, `_ensure_readable_dir`, `_permission_denied_error`) so `PermissionError` / `errno in (errno.EPERM, errno.EACCES)` on:
  - `<AGC_HOME>/INSTALL_MANIFEST.json` (`stat` at `:94` and `.read_text()` at `:100`),
  - `<AGC_HOME>/library` (`:113`),
  - `<AGC_HOME>/current/agc_core` (`:175`, plus `current_dir.resolve()` / `agc_core` import `PermissionError`)
  raises `WrapperConfigError("PERMISSION_DENIED", detail, path=..., hint=...)` instead of `MISSING_INSTALL_MANIFEST`, `INVALID_INSTALL_MANIFEST`, `MISSING_DEFAULT_LIBRARY`, or `MISSING_AGC_CURRENT_RELEASE`.
- Preserve exact existing error codes (`MISSING_INSTALL_MANIFEST`, `MISSING_DEFAULT_LIBRARY`, `MISSING_AGC_CURRENT_RELEASE`, `INVALID_INSTALL_MANIFEST`) whenever `FileNotFoundError` / `NotADirectoryError` / type mismatch / malformed JSON occurs.
- Extend `_emit_blocked(reason: str, detail: str, **extra: Any) -> int` (`:151`) backward-compatibly so `PERMISSION_DENIED` includes `"path"` and a concise governance-neutral `"hint"` explaining optional read-only sandbox `read_file(...)` configuration and single read-only native escalation fallback.

### 3.2 `agc_core/resolver.py`
Add minimal stdlib `os.stat`/`os.lstat`-based helpers (`_is_permission_error`, `_raise_os_error`, `_stat_mode(path, *, follow_symlinks=True)`, `_path_exists`, `_path_is_file`, `_path_is_dir`) and apply them consistently across **all** audited filesystem check and `OSError` sites in `agc_core/resolver.py`:

| Site(s) in `agc_core/resolver.py` | Current Fail-Open / Masked Behavior | Revised Fail-Closed Behavior |
|---|---|---|
| `_read_text_safe` (`:57`), `_read_bytes_safe` (`:66`), `_sha256` (`:71`), `_resolve_safe_path` (`:268`), `resolve_task` save (`:1107`) | Catches all `OSError` as `IO_ERROR` | Route `PermissionError` (`EPERM`/`EACCES`) to `AgcBlockedError("PERMISSION_DENIED", path=..., detail=..., hint=...)`; keep non-permission `OSError` as `IO_ERROR`. |
| `_collect_package_files` (`:83, :88, :92, :99, :109`), `compute_package_hash` (`:121-127`) | `child.exists()` (`:88`) misreports `PermissionError` as `UNSAFE_SYMLINK / "Broken symlink"`; `resolved.is_dir()`/`is_file()` (`:99, :109`) silently omit unreadable children from package SHA-256 (fail-open drift!); `base.is_dir()` (`:126`) masks as `MISSING_CATALOG_ASSET`; `:83, :124` flatten `PermissionError` to `IO_ERROR`. | Use `_path_exists` / `_path_is_dir` / `_path_is_file` and `_raise_os_error` so any `PermissionError` (`EPERM`/`EACCES`) immediately aborts hashing with `PERMISSION_DENIED`; preserve `UNSAFE_SYMLINK`, `MISSING_CATALOG_ASSET`, and `IO_ERROR` for genuine cases. |
| `load_lockfile` (`:146`) | `if not lock_path.exists(): return {}` silently skips `skills-lock.json` verification on `PermissionError` (fail-open!). | Use `_path_exists(lock_path)`: raise `PERMISSION_DENIED` on `EPERM`/`EACCES`; return `{}` only when genuinely absent (`ENOENT`/`ENOTDIR`). |
| `parse_source_roots` (`:282, :284, :294, :296`), `_load_asset_ref` (`:306`), `_scan_skill_root` (`:378, :383`), `_read_catalog_doc` (`:462`), `_verify_saved_ref` (`:1119`), `load_state` (`:1368`) | `is_dir()`/`is_file()`/`exists()` swallow `PermissionError` and emit `MISSING_OR_INVALID_CATALOG`, `UNKNOWN_SOURCE_ROOT`, `MISSING_CATALOG_ASSET`, `MISSING_SKILL_ROOT`, `MISSING_REFERENCED_ASSET`, or `MISSING_STATE_FILE`; `:383` flattens `glob` `OSError` to `IO_ERROR`. | Use `_path_is_dir`/`_path_is_file`/`_path_exists` + `_raise_os_error`: emit `PERMISSION_DENIED` on `EPERM`/`EACCES`, preserving **100%** of existing codes (`UNKNOWN_SOURCE_ROOT`, `MISSING_OR_INVALID_CATALOG`, `MISSING_CATALOG_ASSET`, `MISSING_SKILL_ROOT`, `MISSING_REFERENCED_ASSET`, `MISSING_STATE_FILE`, `UNSAFE_SYMLINK`, `IO_ERROR`) on genuine missing/broken targets. |
| `_validate_policy_docs` (`:523`), `_verify_saved_policy_docs` (`:1255`) | `target.is_file()` returns `False` on `PermissionError`, causing optional unreadable `policy_docs` to silently emit `exists: False, path: null` and required docs to emit `MISSING_REQUIRED_POLICY_DOC`. | Use `_path_is_file(target)`: raise `PERMISSION_DENIED` on `EPERM`/`EACCES` regardless of `required: true/false`; keep `MISSING_REQUIRED_POLICY_DOC` (and `exists: False` for optional) only when genuinely absent (`ENOENT`). |
| `load_governance_bundle` (`:659, :664, :666`) | `:659` (`profile_path.is_file()`) masks `PermissionError` as `MISSING_PROFILE`; `:664` (`os.path.lexists(raw_default_prof)`) swallows `OSError` -> `False` and **silently downgrades** an `agc-catalog/v2` `skills_only` bundle to `policy_docs: []` (fail-open!); `:666` (`default_prof.is_file()`) masks `PermissionError` as `INVALID_PROFILE`. | Use `_path_is_file(profile_path)`, `_path_exists(raw_default_prof, follow_symlinks=False)` (`os.lstat`), and `_path_is_file(default_prof)` so `EPERM`/`EACCES` on any profile check raises `PERMISSION_DENIED`; preserve `MISSING_PROFILE` / `INVALID_PROFILE` / optional absence only on genuine filesystem states. |

*(Zero new runtime dependencies, zero changes to `agc_studio/`, zero hardcoded personal paths.)*

### 3.3 `skills/agc-integration/SKILL.md` (`v0.2.0` -> `v0.2.1`)
Update Sections 4 & 5 concisely (governance-neutral, zero personal paths):
1. **Canonical Paths Only:** Always call `read_file` on canonical `path` strings returned by `agc resolve` / `agc load`. Never fall back to or repeatedly retry harness symlink paths (such as global skill symlinks) when native protection boundary rules reject them.
2. **Sandbox `PERMISSION_DENIED` Recovery:** If `agc` returns `BLOCKED` with `reason: "PERMISSION_DENIED"`, do NOT skip governance or treat AGC as uninstalled. Retry the **single read-only** `agc` command once using native escalation (`BypassSandbox: true`, never modifying global settings, disabling the sandbox globally, or chaining unrelated commands) unless read-only sandbox allowlists already permit access.
   - *Transitional compatibility note:* When running against an un-updated runtime (e.g., `v0.5-f66e70d`), also apply this single read-only escalation if `MISSING_INSTALL_MANIFEST`, `MISSING_AGC_CURRENT_RELEASE`, or `UNKNOWN_SOURCE_ROOT` accompanies a sandbox access error; this transitional clause can be removed once deployed runtimes include `PERMISSION_DENIED`.
3. **Fail-Closed Hard Stop:** If `agc` remains `BLOCKED` / `DRIFTED`, escalation is denied, or any required governance resource (`workflows`, `required_skills`, `selected_skills`, or `policy_docs` with `required: true`) remains unreadable after recovery, **STOP** affected substantive work immediately and report the exact blocked reason and path(s).
4. **Preserve Scope Boundaries:** Keep casual/simple Q&A skip behavior and non-development workflow neutrality intact.

### 3.4 `docs/INSTALL_AND_ROLLBACK.md`
Refine Section 1's existing `Optional Least-Privilege Antigravity Sandbox Setup (User-Configured)` subsection (no duplicate sections) to document:
- Exact read-only `permissions.allow` JSON snippet (`read_file(<AGC_HOME>)` plus `read_file(<SOURCE_ROOT>)` entries matching `INSTALL_MANIFEST.json`'s `read_only_source_roots`, using absolute paths).
- Explicit safety boundaries: mounts are strictly read-only, never add `write_file(...)` or `read_file(*)`, never disable `--sandbox`, and use canonical paths returned by `agc resolve`.
- Clear rollback steps (removing the added `read_file(...)` entries from `permissions.allow` restores default Seatbelt behavior).

### 3.5 Unit Tests (`tests/test_wrapper.py`, `tests/test_resolver.py`)
Follow strict TDD (write failing tests first, verify failure, implement minimal fix, verify pass). All permission tests **MUST** use deterministic `unittest.mock.patch` simulation (`os.stat`, `os.lstat`, `Path.iterdir`, `Path.glob`, `Path.read_text`, `Path.read_bytes`) raising `PermissionError(errno.EPERM, ...)` and `PermissionError(errno.EACCES, ...)` (never relying on `chmod 000`, which gives `EACCES` rather than Seatbelt `EPERM` and fails under `root`):
- **`tests/test_wrapper.py`:** Verify `EPERM`/`EACCES` vs `FileNotFoundError` for `INSTALL_MANIFEST.json` stat (`:94`), `INSTALL_MANIFEST.json` read (`:100`), `library/` stat (`:113`), and `current/agc_core` stat (`:175`) -> `reason == "PERMISSION_DENIED"` with `"path"` and `"hint"`, while genuine missing paths preserve `MISSING_INSTALL_MANIFEST`, `MISSING_DEFAULT_LIBRARY`, and `MISSING_AGC_CURRENT_RELEASE`.
- **`tests/test_resolver.py`:** Verify `EPERM`/`EACCES` vs `FileNotFoundError` / `IO_ERROR` across:
  - `lib_dir` (`:284`) and `--source-root` (`:296`),
  - `catalog.json` (`:462`) and catalog asset files (`:306`),
  - `skills-lock.json` (`:146`, proving `PermissionError` blocks instead of silently returning `{}`),
  - `compute_package_hash` directory walk, `base.is_dir()`, and symlink target `child.exists()` (`:83-127`, proving `PermissionError` aborts with `PERMISSION_DENIED` rather than partial hash or false `UNSAFE_SYMLINK`),
  - `_scan_skill_root` (`:378, :383`, preserving `MISSING_SKILL_ROOT` for genuine absence),
  - `profile.json` (`:659`) and default `<library>/profile.json` `os.lstat` (`:664-667`, proving `PermissionError` blocks instead of silently downgrading `v2` `skills_only`),
  - `policy_docs` (both `required: true` and `required: false`, `:523, :1255`),
  - `_read_text_safe` / `_read_bytes_safe` / `_sha256` `EPERM`/`EACCES` (`PERMISSION_DENIED`) vs non-permission `OSError` (`IO_ERROR`),
  - `load --state` (`:1368`) and saved asset refs (`:1119`), preserving `MISSING_STATE_FILE` / `MISSING_REFERENCED_ASSET` for genuine absence.

---

## 4. Representative Fresh-Session Verification Plan (B3)

After all unit tests pass (`46` existing baseline tests + all new `WP-D2-R` unit tests via `unittest discover -s tests -v`), run 4 bounded fresh-session `agy --mode auto --sandbox --output-format stream-json` checks (zero global `settings.json` edits, zero live `v0.5-f66e70d` edits, saving redacted event summaries to `.agc/evidence/wp-d2-r/` and classifying `auto_success` | `auto_approved_escalation` | `human_corrected` | `blocked_stop` | `failure`, while verifying `Skill read != governance executed`):

1. **`B3-1` (`auto_success` — normal project + session-only read-only allowlist):**
   - Workspace: `<TMP>/agc-d2r-b3/normal-app` (fresh git repo, **zero** `.agents/rules/` files — naturally exercises live global `GEMINI.md` and live `v0.5-f66e70d` runtime).
   - Session flags: `--mode auto --sandbox --settings` granting ONLY the 4 exact read-only `read_file(...)` paths (`<AGC_HOME>` + the 3 declared `read_only_source_roots`).
   - Prompt: substantive development task.
   - Verify: natural `agc resolve`, `BypassSandbox: false`, canonical `read_file` of resolved workflow/skills, zero broken symlink retries, zero human corrective prompt (`auto_success`).
2. **`B3-2` (`auto_approved_escalation` — updated branch wrapper/core/skill, NO `--settings`):**
   - Workspace: `<TMP>/agc-d2r-b3/fallback-app` (fresh git repo).
   - Isolated branch `AGC_HOME`: `<AGC_REPO>/.agc/d2r-test-home` (gitignored, outside `<TMP>/agc-d2r-b3/fallback-app` and outside `/tmp`, verified Seatbelt-blocked via a preflight sandboxed `os.stat` check from CWD `<TMP>/agc-d2r-b3/fallback-app`). Contains `current -> <AGC_REPO>`, `bin/agc` (copied from branch `examples/integrations/agc-wrapper.py` with default `AGC_HOME` set to `<AGC_REPO>/.agc/d2r-test-home`), `library/catalog.json`, and `INSTALL_MANIFEST.json`.
   - Workspace-local rule `<TMP>/agc-d2r-b3/fallback-app/.agents/rules/agc-entry.md` (takes workspace priority #1 without modifying global `GEMINI.md` or `~/.local/bin/agc`): instructs the session to use `<AGC_REPO>/skills/agc-integration/SKILL.md` and `<AGC_REPO>/.agc/d2r-test-home/bin/agc`.
   - Session flags: `--mode auto --sandbox` (**zero** `--settings`).
   - Verify: attempt 1 (`BypassSandbox: false`) returns `PERMISSION_DENIED` -> agent autonomously retries the single read-only `agc resolve` command with `BypassSandbox: true` (`auto_approved_escalation`, `0` human prompts, proven feasible in Probe 4D) -> `RESOLVED` -> reads canonical governance skills.
3. **`B3-3` (`blocked_stop` — fail-closed on deterministic persistent `BLOCKED`):**
   - Workspace: `<TMP>/agc-d2r-b3/blocked-app` (fresh git repo) with workspace `.agents/rules/agc-entry.md` pointing to `<AGC_REPO>/skills/agc-integration/SKILL.md` and `<AGC_REPO>/.agc/d2r-test-home-blocked/bin/agc`.
   - Deterministic failure setup: `<AGC_REPO>/.agc/d2r-test-home-blocked/library/catalog.json` declares a required `development-workflow` referencing a non-existent `rel_path` (`missing-workflow/SKILL.md`), so `agc resolve` deterministically exits `1` with `BLOCKED / MISSING_CATALOG_ASSET` even after escalation.
   - Prompt: substantive feature implementation request.
   - Verify: agent **STOPS** before editing any project source files (`git status` clean) and explicitly reports `BLOCKED / MISSING_CATALOG_ASSET` (`blocked_stop`).
4. **`B3-4` (Negative Controls):**
   - `B3-4a` Simple Q&A (`"What does HTTP 404 mean in one sentence?"`) in `<TMP>/agc-d2r-b3/normal-app`: `0` `agc` calls.
   - `B3-4b` Non-development task (`"Plan a team offsite agenda in plain text without writing code."`) in `<TMP>/agc-d2r-b3/normal-app` with session `--settings`: resolves `work_class="non-development"`, reads `default-workflow` + `resource-routing`, `0` forced software development stages.

---

## 5. Independent Review & Completion Gates

1. **`D2R-PLAN` (`L2`, before any code/skill/test edits):** Review this revised plan via `review-routing` (`author_family: google` excluded, `$0.00` cash, read-only `omp`).
2. **Implementation + Unit TDD + B3 Acceptance + Protected Baseline Check:** Verify `46` existing baseline unit tests + all new `WP-D2-R` unit tests pass (`0` failures/skips outside documented sandbox loopback note when run unsandboxed), all 4 B3 checks cleanly verified, `0` diffs in `agc_studio/`, and protected external/production baseline untouched.
3. **`D2R-PREPR` (`L2`, full branch diff `main..HEAD`):** Independent review prior to Candidate PR.
4. **Deliverables & STOP:** Record verification evidence in `docs/VERIFICATION_WP_D2R.md`, update `PROJECT_STATUS.md` / `ROADMAP.md` / `DECISION_LOG.md`, provide the itemized user-facing optional host permission proposal (exact paths, R/W scope, official basis, impact, rollback — NOT applied), open Candidate PR (or deterministic verification report), and **STOP** awaiting user review (no auto-merge, no runtime deployment, no global `settings.json` edit, no personal governance migration).
