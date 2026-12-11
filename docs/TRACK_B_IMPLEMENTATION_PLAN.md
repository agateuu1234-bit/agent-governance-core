# Implementation Plan — `WP-TB-01`: AGC Central Skills Lifecycle Management (Track B)

- **Work Package:** `WP-TB-01`
- **Branch:** `feat/track-b-skills-lifecycle` (branched cleanly from `main` @ `6e83139f31cae5a15a66532690f8e70fce33627b`)
- **Workflow Level:** `W2 — Standard` (`workflow-routing` V1.1.1)
- **Authoritative Requirements Source:** User prompt *"AGC — Native Integration Closure & Track B Development"* (`§2`–`§8`), preserving `Apache-2.0`, historical `WP-03` (`BLOCKED_AT_EXTENDED_CAP_8_OF_8`, `8/8`), and original Phase 4 / Phase 5 (`HOLD`).
- **Required Gates:** `TB-PLAN` (L2 Plan Review) → TDD Implementation + `engineering-quality` → `verification-before-completion` + Isolated Real OSS Acceptance → `TB-PREPR` (L2 Pre-PR Review) → Candidate PR (DO NOT merge `main`, DO NOT upgrade live installed `v0.1-6e83139` or live `~/.local/share/agc/library/`).

---

## 1. Architecture & Reuse Principles (`resource-routing` / KISS / YAGNI)

- **Zero new runtime dependencies:** Python `>= 3.11` standard library only, invoking system `git` CLI (`/usr/bin/git`) hermetically (`GIT_TERMINAL_PROMPT=0`, `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=/dev/null`, `--depth 1` or exact commit fetch, no checkout filters) for Git/GitHub cloning and commit SHA pinning. Zero incremental cash spend (`$0.00`).
- **Reuse `vercel-labs/skills` v2 `computedHash` specification:** Implement deterministic full-package tree hashing (`package_sha256`) matching the upstream `vercel-labs/skills` lockfile v2 spec (sorted UTF-8 relative paths, excluding `metadata.json`, `.git`, `__pycache__`, `__pypackages__`, rejecting broken/looping/escaping symlinks, CRLF→LF normalization on non-NUL text files, `path\0byte_len\0content` SHA-256) and verify against all 3 published test vectors.
- **No database, daemon, GUI, or Agent × Skill copy matrix:** Managed state lives in `<library>/skills-lock.json` (`schema: "agc-skills-lock/v1"`), packages live once under `<library>/skills/<name>/`, and `agc_core.skills_manager` is directly reusable by both CLI and future optional `AGC Studio` GUI.

---

## 2. Interfaces & Module Changes

### 2.1 `agc_core/resolver.py` (Minimal Targeted Updates)
1. **Shared Frontmatter & `metadata:` Nested Map Support:**
   - Extend `_parse_frontmatter` to support **1-level nested `metadata:` scalar key-value pairs** (official Agent Skills Spec used by `coreyhaines31/marketingskills`, e.g. `metadata:\n  version: 2.4.1`, `metadata:\n  license: MIT`) while keeping arbitrary/deeply nested YAML fail-closed (`UNSUPPORTED_FRONTMATTER`).
   - Resolve `version` as `spec.get("version") or meta.get("version") or meta.get("metadata", {}).get("version") or "unpinned"`.
2. **Lockfile Validation & Tri-State Ownership Labeling:**
   - Helper `load_lockfile(lib_dir: Path) -> dict[str, Any]`: if `<library>/skills-lock.json` does not exist, treat managed entries as `{}`. If `<library>/skills-lock.json` DOES exist, strictly parse and validate `schema == "agc-skills-lock/v1"` and `isinstance(skills, dict)`; on any JSON/schema/type error, **fail closed on ALL CLI paths (`discover`, `resolve`, `load`, `skill *`) with `CORRUPT_LOCKFILE` (exit `1`)** so corrupted integrity state is never silently ignored.
   - Label every skill with an explicit tri-state `ownership`:
     - `"managed"`: `source_root == "library"` AND registered in `<library>/skills-lock.json`.
     - `"unmanaged_library"`: `source_root == "library"` (via `skill_roots` or explicit `catalog.json` `skills[]`) AND NOT registered in `<library>/skills-lock.json` (e.g., pre-existing local/sample skills in `examples/library/skills/`). Protected from silent `update`/`uninstall`/`rollback` (`UNMANAGED_LIBRARY_SKILL`) unless explicitly adopted via `agc skill adopt <name>`.
     - `"external"`: `source_root != "library"` (external `--source-root` such as `gov`, `superpowers`, `agents_skills`), strictly read-only (`EXTERNAL_RESOURCE_PROTECTED`).
3. **Shared Full-Package Tree Hashing & Additive State Persistence:**
   - Export `compute_package_hash(skill_dir: Path) -> tuple[str, int]` (returning `(package_sha256, files_count)` and raising `AgcBlockedError("UNSAFE_SYMLINK", ...)` on escaping/broken/looping symlinks) so `resolver.py` and `skills_manager.py` share one authoritative implementation.
   - Include `ownership` and `package_sha256` in `_build_skill_entry` and `_skill_meta`.
   - `package_sha256` is an **additive optional field** in `agc-state/v1` skill refs (`required_skills` / `selected_skills`): `_asset_ref` emits `package_sha256` for skill refs (not workflow refs), and `_verify_saved_ref` → `_build_clean_state` preserves `package_sha256` verbatim when present and verifies `compute_package_hash(target.parent)` against it, flagging `DRIFTED` (exit `3`) if ANY file in the skill package (`SKILL.md`, `references/`, `scripts/`, `assets/`) changed. Preserve backward compatibility with v0.1 snapshots lacking `package_sha256`.

### 2.2 `agc_core/skills_manager.py` (New Module, Cohesive & Single-Responsibility)
1. **Lockfile & Atomic Storage (`<library>/skills-lock.json`, `schema: "agc-skills-lock/v1"`):**
   - Atomic writes via staging temp file + `os.replace`.
   - Entry fields: `name`, `ownership: "managed"`, `source`, `source_type` (`git` | `local` | `adopted`), `ref`, `commit`, `skill_subpath`, `version`, `license`, `license_source`, `allow_unlicensed` (`bool`), `package_sha256`, `skill_md_sha256`, `files_count`, `has_scripts`, `script_files`, `security_warnings`, `requires`, `compatible_harnesses`, `installed_utc`, `previous_revisions` (capped at last `10` revisions; each `{rev_id, version, commit, package_sha256, skill_md_sha256, backup_rel_path, backed_up_utc}`).
2. **Staging, Validation & Fail-Closed Security/License/Ownership Guardrails:**
   - Hidden staging directory `<library>/.agc-staging/<uuid>/` (invisible to `catalog`/`discover` `skills/*/SKILL.md` glob) cleaned unconditionally in `finally:`. Failed `install` or `update` leaves zero discoverable partial files.
   - **Zero script execution:** Never execute bundled scripts or install system dependencies during `inspect`/`install`/`update`/`uninstall`/`rollback`/`adopt`.
   - **Governance authority protection:** Skills installed/adopted via `agc skill` represent professional task skills (`professional-skill`), NOT workflow governance rules (`integration-skill` ships with AGC release bundles or explicit trusted configs). Reject any candidate declaring `kind` in `{"domain-workflow", "default-workflow", "integration-skill"}` with `UNAPPROVED_GOVERNANCE_KIND` (exit `1`).
   - **Name collision & ownership boundaries:** Reject `install` if skill name collides with any existing skill across `catalog.json`, `skills-lock.json`, or external `--source-root` (`DUPLICATE_RESOURCE_NAME`); reject `update`/`uninstall`/`rollback` on `"external"` (`EXTERNAL_RESOURCE_PROTECTED`) or `"unmanaged_library"` (`UNMANAGED_LIBRARY_SKILL`); reject `uninstall` if skill appears in `required_skills` of any catalog workflow (`REQUIRED_BY_WORKFLOW`).
   - **Symlink safety:** Reject symlinks pointing outside skill/repo limit, broken symlinks, or symlink cycles (`UNSAFE_SYMLINK`).
   - **License validation:** Detect SPDX/license headers in `SKILL.md` (`license:` / `metadata.license`) or package/repo `LICENSE*` files:
     - Approved permissive/weak-copyleft SPDX set: `{"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "MPL-2.0"}`.
     - Recognized restrictive/strong-copyleft or proprietary markers (`AGPL-3.0`, `GPL-*`, `Proprietary`, `All Rights Reserved`) fail closed with `RESTRICTED_LICENSE` (exit `1`).
     - Missing/unidentified license fails closed with `UNVERIFIED_LICENSE` (exit `1`) unless `--allow-unlicensed` is explicitly passed (recorded as `allow_unlicensed: true` in lockfile).
   - **Strict fail-closed static security check (no bypass flag):** Inventory script files (`.sh`, `.bash`, `.zsh`, `.py`, `.js`, `.mjs`, `.cjs`, `.ts`, `.ps1`, or executable mode), record `has_scripts`/`script_files`/`security_warnings`, and fail closed (`SECURITY_CHECK_FAILED`, exit `1`) whenever high-risk execution patterns are matched (`curl/wget ... | sh/bash`, `rm -rf /`, `nc -e`, base64-decoded shell pipelines, `os.system`/`subprocess` shell=True downloaders).
3. **Subcommands Exposed via `agc skill <action>` in `agc_core/cli.py`:**
   - `list`: list all `managed`, `unmanaged_library`, and `external` skills with `ownership`, `version`, `license`, `package_sha256`, `has_scripts`, `missing_dependencies`, `compatible_harnesses`.
   - `search [--query Q] [--domain D] [--source SRC]`: search central library OR list available skills in an explicit Git/local `--source` without installing.
   - `inspect --source <git_or_local> [--skill <name>] [--ref <ref>]`: read-only stage + inspect metadata, files, license, scripts, security findings, dependency/compatibility diagnostics (zero disk mutation).
   - `install --source <git_or_local> [--skill <name>] [--ref <ref>] [--allow-unlicensed]`: validate in staging, move atomically into `<library>/skills/<name>/`, update `skills-lock.json`.
   - `adopt <name> [--allow-unlicensed]`: validate an existing `"unmanaged_library"` skill under `<library>/skills/<name>/` and register it into `skills-lock.json` as `"managed"`.
   - `update <name> [--ref <ref>] [--source <override>] [--allow-unlicensed]`: copy current managed package to `<library>/.agc-backups/<name>/<rev_id>/` (verifying backup `package_sha256` against lockfile), stage & validate new version, atomically swap directory, and record prior revision in `previous_revisions` (capped at `10`, trimming oldest backup dir).
   - `rollback <name> [--rev <rev_id>]`: verify target backup matches stored `package_sha256`, snapshot the active pre-rollback revision into `<library>/.agc-backups/<name>/<rev_id>/` and append to `previous_revisions` (enabling symmetric roll-forward, subject to the `10`-revision cap), atomically restore the target backup into `<library>/skills/<name>/`, and update lockfile metadata.
   - `uninstall <name> [--keep-backup]`: enforce not `external`, not `unmanaged_library`, and not `REQUIRED_BY_WORKFLOW`; remove `<library>/skills/<name>/` and lock entry (optionally archiving backup), never touching external `--source-root`.
   - `verify [<name>]`: validate every lockfile entry matches on-disk `package_sha256` & `skill_md_sha256` and check dependencies against full catalog (exits `0` when all lockfile entries match, `3` if any lockfile entry drifted on disk, `1` if missing/corrupt); reports any `unmanaged_library` skills in diagnostics without breaking v0.1 non-lockfile libraries.

---

## 3. Verification & Acceptance Plan

1. **Deterministic Unit & Integration Tests:**
   - Keep existing `tests/test_resolver.py` and `tests/test_install_preview_rollback.py` untouched and passing (`100%` backward compatibility).
   - Add `tests/test_skills_manager.py` covering:
     - `vercel-labs/skills` v2 `computedHash` 3 published vectors + CRLF/exclusion/symlink edge cases.
     - Nested `metadata:` frontmatter parsing & invalid YAML / `CORRUPT_LOCKFILE` fail-closed checks on `discover`/`resolve`/`load`/`skill *`.
     - Full lifecycle (`inspect`, `install` local + hermetic local git commit pin, `list`, `search`, `adopt`, `update`, symmetric `rollback` + roll-forward, `uninstall`, `verify`).
     - Fail-closed negative tests: `UNAPPROVED_GOVERNANCE_KIND`, `DUPLICATE_RESOURCE_NAME`, `UNVERIFIED_LICENSE`, `RESTRICTED_LICENSE`, `SECURITY_CHECK_FAILED`, `UNSAFE_SYMLINK`, `EXTERNAL_RESOURCE_PROTECTED`, `UNMANAGED_LIBRARY_SKILL`, `REQUIRED_BY_WORKFLOW`, script non-execution sentinel test, failed-install staging cleanup, and `agc load` full-package drift detection (`references/` modified while `SKILL.md` unchanged -> exit `3` -> `rollback` -> exit `0`).
2. **Quality & Static Checks:**
   - `python3 -m unittest discover -s tests -v`
   - `python3 -m compileall agc_core tests`
   - `git diff --check`
   - AST complexity/nesting/length & duplication check (`engineering-quality`)
3. **Real Open-Source Isolated Acceptance (`/tmp/agc_tb_acceptance` — Zero Live Central Library Mutation):**
   - `remotion-dev/skills` (`remotion-best-practices`): `inspect` reports missing/unverified license; `install` fails closed with `UNVERIFIED_LICENSE` and zero leftover files.
   - `coreyhaines31/marketingskills` (`MIT`, `content-strategy` & `social`): `install` once into isolated central library; verify `agc discover` + `agc resolve` immediately discover & validate full packages without modifying `catalog.json` or `development-workflow`; verify both `agy` and `omp` read the exact same central `SKILL.md` file with zero per-agent copies; simulate package update in a local git mirror, observe `agc load` detecting `DRIFTED` (exit `3`), verify `rollback` restores exit `0`, and `uninstall` leaves external roots untouched.

---

## 4. Deliverables & Stop Boundaries

- Docs updated cleanly on `feat/track-b-skills-lifecycle`: `docs/SKILLS_LIFECYCLE.md`, `docs/VERIFICATION_TRACK_B.md`, `README.md`, `ROADMAP.md`, `PROJECT_STATUS.md`, `DECISION_LOG.md`.
- Candidate PR created against `main` after `TB-PREPR` independent `PASS` (**DO NOT merge PR, DO NOT tag/release, DO NOT upgrade live `~/.local/bin/agc` or live `~/.local/share/agc/library/`**).
