# Implementation Plan: `WP-D3-CORE` (Track D3 Backend Core)

- **Branch / Base:** `feat/wp-d3-core` off `06fb8684ee5818e761b51dedd1dfe81202855e52` (`origin/main`)
- **Workflow Tier:** `W2` (L2 Plan Review + L2 Pre-PR Review; `R1–R2` autonomous budget)
- **Source Requirements:** `ROADMAP.md` Track D3; `docs/TRACK_D0_ARCHITECTURE_AND_REUSE.md` §§5, 6, 8, 9, 10.1–10.2
- **Revision:** R2 (addresses all 8 Major & 4 Minor findings from `WP-D3-CORE-PLAN` R1)

## 1. Scope & Hard Constraints
- **In scope:** Pure backend (`agc_core`), CLI (`agc_core/cli.py`), Studio backend HTTP API (`agc_studio/diagnostics.py`, `agc_studio/d3_api.py`, `agc_studio/server.py`), contributor docs (`docs/ADAPTER_CONTRIBUTOR_GUIDE.md`), and isolated automated tests.
- **Explicit exclusions:** Zero edits to `agc_studio/static/*`, root workspace files, `~/.local/share/agc`, `~/.agents/skills`, or real host native configs (`config.toml`, `settings.json`, `auth.json`, `hooks.json`, `agent.yml`). No push, PR, or merge.
- **Runtime & Quality:** Python `>= 3.11` stdlib-only (`0` new deps, `0` daemons/hooks/watchers); `agc_core` MUST NOT import `agc_studio`; every new module `<= 350 LOC`, `max CC <= 15`, `0` circular imports; no max-CC regression on modified existing modules (`config_adapter.py`, `cli.py`, `diagnostics.py`, `server.py`).
- **Governance neutrality & honesty:** Never copy Markdown prose into adapters or `profile.json`. Adapters default strictly to **`unverified`**; synthetic test fixtures NEVER mark real host `omp`/`claude` as `verified` (requires real isolated/live execution + recorded `evidence_ref` in `agent-verifications.json`).

## 2. File-by-File Design

### 2.1 Config Adapters (`OMP` & `Claude Code`) + Contributor Guide
- **New `agc_core/adapter_specs.py` (`<= 280 LOC`, `max CC <= 12`):**
  - `SUPPORTED_ADAPTERS = frozenset({"antigravity", "codex", "omp", "claude"})`
  - `HARNESS_TOKENS = {"antigravity": "agy", "codex": "codex", "omp": "omp", "claude": "claude"}`
  - `AGENT_ALIASES`: adds `"claude-code"`, `"claude_code"` -> `"claude"` (keeps `"agy"` -> `"antigravity"`).
  - Byte limits: `ANTIGRAVITY_RULE_MAX_BYTES = 24 KiB`, `CODEX_DEFAULT_DOC_MAX_BYTES = 32 KiB`, `OMP_DEFAULT_DOC_MAX_BYTES = 32 KiB`, `CLAUDE_DEFAULT_DOC_MAX_BYTES = 32 KiB`.
  - `resolve_omp_agent_dir(home, env_map)`: `OMP_AGENT_DIR`, else `<OMP_HOME>/agent`, else `~/.omp/agent`.
  - `resolve_claude_dir(home, env_map)`: `CLAUDE_CONFIG_DIR`, else `~/.claude`.
  - `inspect_native_config(agent, home, env_map)`: read-only non-secret layout (`agent.yml` existence only for OMP; `settings.json` existence only for Claude/Antigravity; `config.toml` non-secret keys for Codex).
  - `locate_adapter_target(...)`:
    - `antigravity` / `codex`: exact parity with base commit.
    - `omp`: project `<proj>/AGENTS.md`, global `<omp_agent_dir>/AGENTS.md`; blocking `NATIVE_OVERRIDE_SHADOWS_ENTRY` when sibling/global `AGENTS.override.md` exists; `32 KiB` cap + precedence chain.
    - `claude`: project `<proj>/CLAUDE.md`, global `<claude_dir>/CLAUDE.md`; non-blocking `info` note `CLAUDE_LOCAL_MD_PRESENT` if `<proj>/CLAUDE.local.md` exists; `32 KiB` cap.
  - `unsupported_directives_for(agent, directives)` and `extra_render_notes_for(agent)`:
    - OMP block states read-only reviewer isolation (`--no-tools --tools read,grep,glob`, `--no-context-files --no-rules --no-skills`) and non-mutation of `~/.omp/agent/agent.yml`.
    - Claude block states `~/.claude/settings.json` and credentials remain untouched.
- **Edit `agc_core/config_adapter.py`:**
  - Re-export `SUPPORTED_ADAPTERS`/`HARNESS_TOKENS`; delegate normalization, `detect_adapter`, `locate_adapter`, and `render_adapter` harness branching to `adapter_specs.py` (reducing LOC/CC). `FOREIGN_ADAPTER_BLOCK` covers all 4 adapters via `SUPPORTED_ADAPTERS`.
  - Generalize verify-time oversize check (`config_adapter.py:1321`) from `ag == "antigravity"` to ALL adapters (`size_bytes > int(loc["byte_limit"])`).
  - Add optional `expected_before_sha256: Any = _UNSET` to `deploy_adapter()` (when provided, fail closed with `AgcBlockedError("STALE_ADAPTER_TARGET")` if `prev["before_sha256"] != expected_before_sha256`; `None` asserts target did not exist).
  - Add `"verification_state": "verified" if status == "currently_verified" else "unverified"` to `verify_adapter()` output while preserving all 7 `status` values.
- **Edit `agc_core/resolver.py`:** Add `"claude"`, `"claude-code"`, `"claude_code"` -> `"claude"` to `_HARNESS_ALIASES`.
- **New `docs/ADAPTER_CONTRIBUTOR_GUIDE.md`:** 6-method contract, `adapter_specs.py` registration, symlink/size-cap/backup/post-deploy-edit/preview-hash invariants, `FOREIGN_ADAPTER_BLOCK`, honest `unverified -> verified` attestation rules (explicitly requiring real execution evidence, never mock tests), normal vs reviewer isolation, test checklist.

### 2.2 Basic Governance Onboarding (`agc_core/onboarding.py`)
- **New `agc_core/onboarding.py` (`<= 345 LOC`, `max CC <= 13`):** Zero-AI deterministic onboarding.
  - `ONBOARDING_MODES = frozenset({"preserve", "minimal_adaptation"})`; `MAX_WORKFLOW_IMPORT_BYTES = 256 KiB`.
  - `check_external_workflow_import(source_path, *, allowed_root=None, target_harnesses=None, allow_unlicensed=False, max_bytes=MAX_WORKFLOW_IMPORT_BYTES)`:
    1. **Path & symlink safety:** Fail closed on traversal, escaping/broken symlink, missing or non-regular file (`UNSAFE_SYMLINK`, `PATH_TRAVERSAL_BLOCKED`).
    2. **Format/UTF-8/frontmatter:** Reject `> max_bytes` (`FILE_TOO_LARGE`), NUL bytes (`BINARY_FILE_REJECTED`), bad UTF-8 (`INVALID_UTF8`), invalid frontmatter, empty body.
    3. **License & provenance:** Reuse `PERMISSIVE_LICENSES`, `RESTRICTED_PATTERNS`, `PROPRIETARY_RE`, `PERMISSIVE_PATTERNS` from `skills_manager`. Inspect frontmatter (`license`, `spdx`, `author`, `source`/`origin`) AND sibling `LICENSE`/`LICENSE.md`/`LICENSE.txt` confined within `allowed_root` (no escaping symlink). Return `provenance: {license, license_source, author, source, spdx, status}` (`verified_permissive` | `restricted` | `conflicting` | `unverified`). Block `RESTRICTED_LICENSE` unconditionally, block `CONFLICTING_LICENSE` when frontmatter and sibling LICENSE disagree, block `UNVERIFIED_LICENSE` unless `allow_unlicensed=True` (warning `UNVERIFIED_LICENSE_ALLOWED`). Warn `MISSING_PROVENANCE_WARNING` when neither `author` nor `source`/`origin` is present.
    4. **Safety hygiene:** Reuse `SECURITY_RULES` (`SECURITY_CHECK_FAILED`), embedded `<script>`/`javascript:`/`on<event>=` (`EMBEDDED_SCRIPT_DETECTED`), prompt-injection override markers (`PROMPT_INJECTION_MARKER`), and non-blocking `MISSING_NON_OVERRIDABLE_GATE_WARNING` when review/gate terms appear without non-overridable wording.
    5. **Harness/tool compatibility:** Normalize `compatible_harnesses` via `normalize_harness`; block `INCOMPATIBLE_HARNESS` against `target_harnesses`; warn on unknown harnesses or unknown tool tokens (`tools` / `required_tools` frontmatter).
  - `preview_onboarding(lib_dir, roots, *, mode, docs=(), workflows=(), profile_out=None, profile_id=None, classification_field=None, allowed_values=None, target_harnesses=None, allow_unlicensed=False, project_dir=None, home_dir=None, directives=())`:
    - 100% read-only. Maps every doc/workflow inside trusted `roots` (`PATH_OUTSIDE_TRUSTED_ROOTS` or `UNSAFE_SYMLINK` otherwise), never modifying or copying user Markdown prose. Runs `check_external_workflow_import` per workflow.
    - Builds proposed `catalog.json` (`agc-catalog/v2`, preserving existing entries; warns `CATALOG_SCHEMA_UPGRADE_V1_TO_V2` on v1 upgrade) and optional `profile.json` (`agc-profile/v1`, whole-file `policy_docs` references).
    - **`preserve`:** Keeps user docs verbatim and does **not** touch agent entries. `skills_only` if no workflows, else `workflow` mode with single `default` route.
    - **`minimal_adaptation`:** Same whole-file references + starter `classification`/routes when given **plus** deterministic `preview_adapter()` plans for any specified `target_harnesses` (requires `project_dir` for project-scoped entry plans; validates overrides, byte caps, symlinks, and `unsupported_directives` as non-blocking/blocking findings; never rewrites natural-language prose). Unmappable directives are surfaced cleanly in `adapter_plans[].unsupported_directives`.
    - Returns unified diffs for `catalog.json`, `profile.json`, and `adapter_plans`, plus `before_hashes` (`sha256` or `None` when absent), `workflow_checks`, `warnings`, `blocking_issues`, `can_apply`.
  - `apply_onboarding(..., confirm=False, expected_before_hashes=_UNSET, backup_dir=None)`:
    - Requires `confirm=True` (`CONFIRMATION_REQUIRED`); acquires `_library_write_lock(lib_dir)`; re-runs preview and fails closed if `not can_apply`.
    - When `expected_before_hashes is not _UNSET`, verifies exact match for every target key (`catalog.json`, `profile.json`, and planned adapter targets; `None` asserts absent), failing with `STALE_ONBOARDING_TARGET` on mismatch.
    - **Multi-file rollback-on-failure:** Writes timestamped backup (`meta.json` + originals) under `<lib_dir>/.agc-backups/onboarding/<id>/` BEFORE any mutation. Applies `catalog.json` -> `profile.json` -> optional adapter blocks (`deploy_adapter(..., expected_before_sha256=...)`). On any exception after the first write, immediately restores previously written `catalog.json`/`profile.json` from backup (or unlinks newly created files) and restores any deployed adapter backups, then re-raises. Post-write validates `load_governance_bundle` inside the same rollback guard so a torn v1+profile or v2-without-profile state is impossible.

### 2.3 Declarative Profile Editor (`agc_core/profile_editor.py`)
- **New `agc_core/profile_editor.py` (`<= 340 LOC`, `max CC <= 13`):** Strictly matches the existing `agc-profile/v1` runtime contract in `agc_core/resolver.py:607-759` (no phantom `non_overridable` or `gates` fields that runtime discards).
  - **Strict per-object key allowlists** (zero bypass via unknown keys or prose-bearing labels):
    - Top-level: `{"schema", "profile_id", "mode", "fail_closed", "classification", "routes", "policy_docs"}`
    - `classification`: `{"field", "allowed_values"}`
    - `policy_docs[]`: `{"id", "label", "source_root", "rel_path", "required"}`
    - `routes[]`: `{"id", "when", "workflows", "required_skills", "optional_skills"}`
    - `routes[].when`: `{"default", "class_in", "domain_in"}`
    - Any unknown key (including prose keys like `content`, `markdown`, `body`, `rules_text`, `instructions`, `prompt`) fails with `INLINE_PROSE_PROHIBITED` (known prose names) or `UNKNOWN_PROFILE_KEY` (other unknown keys).
    - Bounded single-line validation: `profile_id` (`<= 128`, single-line), `policy_docs[].id` (`<= 128`, single-line), `policy_docs[].label` (`<= 160`, single-line, no `\n`/`\r`).
  - Notes clarify `routes[].workflows` is a **matched resource set** (not an execution DAG) and separate **Catalog registration** from **Profile binding**.
  - `show_profile(lib_dir, roots, *, profile_path=None)`: returns current profile JSON, `exists`, `sha256`, catalog workflow/skill IDs, and notes.
  - `preview_profile_update(lib_dir, proposed_profile, *, roots=None, current_profile_path=None)`: read-only. Validates allowlists, `agc-profile/v1`, `fail_closed != False`, `classification`, `routes` referencing existing catalog IDs (`MISSING_CATALOG_WORKFLOW`, `MISSING_CATALOG_SKILL`), and `policy_docs` confined in `roots`. Compares against active `agc-profile/v1` profile and emits structured `NON_OVERRIDABLE_STRIP_WARNING` items strictly for runtime-enforced protections being removed/weakened:
    - Removing a `required: true` `policy_docs` entry or flipping `required: true -> false`;
    - Downgrading `mode` from `"workflow"` to `"skills_only"`;
    - Removing a previously bound workflow ID, `required_skills` entry, `default: true` route fallback, or `classification.allowed_values` entry / `classification.field`.
  - `apply_profile_update(..., expected_before_sha256=_UNSET, confirm=False, confirm_strip_warnings=False, backup_dir=None)`: requires `confirm=True`; acquires `_library_write_lock(lib_dir)`; blocks on `validation_errors`; enforces optimistic concurrency when `expected_before_sha256 is not _UNSET` (`STALE_PROFILE`; `None` asserts profile did not exist); blocks on non-empty `strip_warnings` unless `confirm_strip_warnings=True` (`NON_OVERRIDABLE_STRIP_CONFIRMATION_REQUIRED`); writes timestamped backup under `<lib_dir>/.agc-backups/profile/<id>/` + atomic replace.

### 2.4 CLI & Package Exports
- **Edit `agc_core/cli.py`:** Add lean helpers (`_register_onboard_parser`, `_register_profile_parser`, `_run_onboard_cmd`, `_run_profile_cmd`) so `main()` CC stays `<= 30`:
  - `cli.py:515` exemption: allow `args.library is None` when `args.cmd == "onboard" and args.onboard_cmd == "check-workflow"`.
  - `adapter`: help text updated for `antigravity|codex|omp|claude`; `deploy` adds optional `--expected-before-sha256` (value `"__ABSENT__"` maps to `None`).
  - `onboard`: `preview|apply` (require `--library`; `--mode`, `--doc`, `--workflow`, `--profile-out`, `--profile-id`, `--classification-field`, `--allowed`, `--harness`, `--project-dir`, `--allow-unlicensed`, `--confirm`, `--expected-hashes-json`), `check-workflow` (`--source`, `--allowed-root`, `--harness`, `--allow-unlicensed`).
  - `profile`: `show|preview|apply` (require `--library`; `--proposed-file`, `--profile-out`, `--expected-sha256` where `"__ABSENT__"` maps to `None`, `--confirm`, `--confirm-strip-warnings`).
- **Edit `agc_core/__init__.py`:** Export new public constants and functions cleanly.

### 2.5 Studio Backend API (Zero `agc_studio/static/*` Edits)
- **Edit `agc_studio/diagnostics.py`:** Replace custom `_build_omp_diag` with `verify_adapter("omp", ...)` (lowers max CC from `25` to `<= 12`); add `_build_claude_diag` via `verify_adapter("claude", ...)`. Expose:
  - `verification_state`: `"verified"` if `status == "currently_verified"` else `"unverified"`.
  - `one_click_switch_allowed`: `True` ONLY when `status == "currently_verified"` AND `installed` AND zero conflicts with `severity == "blocking"` OR `deploy_blocked == True`.
- **New `agc_studio/d3_api.py` (`<= 280 LOC`, `max CC <= 12`):**
  - `handle_adapter_switch(cfg, lib_dir, body)`: `agent`, `action` (`preview|deploy|restore`), `scope` (`project|global`), optional `project_dir`, `backup_id`, `confirm_first_takeover`, `allow_global_scope`, `force`, and **required `expected_before_sha256` key on `deploy`** (`None` if target expected absent, else hex digest; missing key -> `400 EXPECTED_HASH_REQUIRED`; mismatch -> `409 STALE_ADAPTER_TARGET`).
    - `deploy`: MUST fail closed with `UNVERIFIED_HARNESS` (**HTTP `403`**) whenever `verify_adapter` is NOT `currently_verified`. `preview` stays read-only and allowed for unverified targets.
    - `deploy`/`restore` on `scope="global"`: require `allow_global_scope=True` and target safely inside `home_dir` (`403 GLOBAL_SCOPE_NOT_PERMITTED`).
    - `deploy` on `is_first_takeover=True`: require `confirm_first_takeover=True` (`409 FIRST_TAKEOVER_CONFIRMATION_REQUIRED`).
  - `handle_onboard_preview`, `handle_onboard_apply` (confines optional `profile_out` inside `lib_dir`; `apply` requires `expected_before_hashes` dict key).
  - `handle_profile_get`, `handle_profile_preview`, `handle_profile_apply` (`apply` requires `expected_before_sha256` key).
- **Edit `agc_studio/server.py` (minimal wiring):**
  - Add `"/api/adapters/switch"`, `"/api/onboard/apply"`, `"/api/profile/apply"` to `MUTATION_ENDPOINTS`.
  - Add `_D3_STRICT_ORIGIN_ENDPOINTS` equal to those 3 routes: reject missing OR disallowed `Origin` header with `403 FORBIDDEN_ORIGIN` (closing the missing-Origin cookie-POST gap for all D3 mutations without altering legacy tests).
  - Map all new D3 error codes in `STATUS_MAP` (`UNVERIFIED_HARNESS: 403`, `GLOBAL_SCOPE_NOT_PERMITTED: 403`, `FORBIDDEN_ORIGIN: 403`, `STALE_ADAPTER_TARGET: 409`, `STALE_PROFILE: 409`, `STALE_ONBOARDING_TARGET: 409`, `NON_OVERRIDABLE_STRIP_CONFIRMATION_REQUIRED: 409`, `FIRST_TAKEOVER_CONFIRMATION_REQUIRED: 409`, `EXPECTED_HASH_REQUIRED: 400`, `CONFIRMATION_REQUIRED: 400`, `INLINE_PROSE_PROHIBITED: 422`, `UNKNOWN_PROFILE_KEY: 422`, `MISSING_CATALOG_WORKFLOW: 422`, `MISSING_CATALOG_SKILL: 422`, `PATH_OUTSIDE_TRUSTED_ROOTS: 403`, `CONFLICTING_LICENSE: 403`, `FILE_TOO_LARGE: 422`, `BINARY_FILE_REJECTED: 422`, `INVALID_UTF8: 422`, `EMBEDDED_SCRIPT_DETECTED: 403`, `PROMPT_INJECTION_MARKER: 403`, `MISSING_BACKUP: 404`, `POST_DEPLOY_MODIFIED: 409`, `FOREIGN_ADAPTER_BLOCK: 409`, `NATIVE_OVERRIDE_SHADOWS_ENTRY: 409`, `SIZE_LIMIT_EXCEEDED: 422`, `UNSAFE_TARGET_PATH: 403`, `UNSUPPORTED_ADAPTER: 400`, `INVALID_SCOPE: 400`).

## 3. Risks & Mitigations
- **Live host verification boundary:** `WP-D3-CORE` keeps real host `omp` and `claude` strictly **`unverified`**. In addition to mock unit tests, we execute isolated-`HOME` CLI checks (`detect/locate/render/preview/deploy/verify/restore`) with real local `omp`/`claude` binaries if available in `$PATH` without touching real `~/.omp` or `~/.claude`; true end-to-end live-session attestation for `claude` remains a separate authorized follow-up step before `one_click_switch_allowed` becomes `True`.
- **v1->v2 catalog upgrade:** Onboarding warns `CATALOG_SCHEMA_UPGRADE_V1_TO_V2`, backs up original `catalog.json`, writes inside rollback guard, and validates `load_governance_bundle` post-write.
- **Existing test parity:** Update `tests/test_config_adapter.py` (4 adapters + mock `claude`) and `tests/test_studio.py` (`claude` honest `unverified` + `one_click_switch_allowed=False`) minimally.

## 4. Verification Plan
1. `tests/test_d3_adapters_onboarding_profile.py` covering:
   - OMP & Claude 6-method lifecycle, `OMP_AGENT_DIR`/`OMP_HOME`, `AGENTS.override.md`, `CLAUDE.local.md`, symlink/size-cap (including generalized verify-time oversize for OMP/Claude)/`FOREIGN_ADAPTER_BLOCK`, `claude-code` alias, `deploy_blocked` excluding valid symlink from `one_click_switch_allowed`.
   - Onboarding `preserve` (no agent entry touch) & `minimal_adaptation` (adapter conversion preview/deploy/restore + `unsupported_directives`), `check_external_workflow_import` (all 5 checks + sibling `LICENSE` provenance + `CONFLICTING_LICENSE` + `MISSING_PROVENANCE_WARNING`), CLI `onboard check-workflow` without `--library`, injected second-write-failure rollback test proving no torn `catalog.json`+`profile.json` state.
   - Profile editor allowlist rejection (nested unknown keys, multiline `label`, prose keys), catalog ref checks, `NON_OVERRIDABLE_STRIP_WARNING` on runtime-enforced fields only, `STALE_PROFILE` + `EXPECTED_HASH_REQUIRED`.
   - Studio API: `403 FORBIDDEN_ORIGIN` on **both missing `Origin` and cross-origin `Origin`** for D3 mutations; `403 UNVERIFIED_HARNESS` on unverified `claude`/`omp` deploy; read-only preview allowed; preview -> external edit -> deploy rejected (`409 STALE_ADAPTER_TARGET`); verified deploy+restore; `403 GLOBAL_SCOPE_NOT_PERMITTED`; onboard/profile endpoints.
2. Run isolated full suite: `env -u AGC_HOME -u CODEX_HOME HOME=<tmp> TMPDIR=<tmp> python3 -m unittest discover -s tests -v` (`100% OK`).
3. Verify AST CC/LOC vs `06fb868`, zero `agc_studio` refs in `agc_core`, zero circular imports, `git diff 06fb868 -- agc_studio/static` empty, root workspace untouched.
4. Optional non-mutating isolated-`HOME` smoke check with local `omp`/`claude` binaries if present (never mutating host `~/.omp` or `~/.claude`; never marking host verified).
5. Run Gate 2 L2 Pre-PR Review (`kimi_k31_pro_high`) and record §5 ledger.
