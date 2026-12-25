# Implementation Plan: `WP-D3-CORE` (Track D3 Backend Core)

- **Branch / Base:** `feat/wp-d3-core` off `06fb8684ee5818e761b51dedd1dfe81202855e52` (`origin/main`)
- **Workflow Tier:** `W2` (L2 Plan Review + L2 Pre-PR Review; `R1–R2` autonomous budget)
- **Source Requirements:** `ROADMAP.md` Track D3; `docs/TRACK_D0_ARCHITECTURE_AND_REUSE.md` §§5, 6, 8, 9 (and §§10.1–10.2)

## 1. Scope & Hard Constraints
- **In scope:** Pure backend (`agc_core`), CLI (`agc_core/cli.py`), Studio backend HTTP API (`agc_studio/diagnostics.py`, `agc_studio/d3_api.py`, `agc_studio/server.py`), contributor docs (`docs/ADAPTER_CONTRIBUTOR_GUIDE.md`), and isolated unit tests.
- **Explicit exclusions:** Zero edits to `agc_studio/static/*` (HTML/CSS/JS), root workspace files, `~/.local/share/agc`, `~/.agents/skills`, or native tool configs/permissions (`config.toml`, `settings.json`, `auth.json`, `hooks.json`, `agent.yml`). No push, PR, or merge.
- **Runtime & Quality:** Python `>= 3.11` stdlib-only (`0` third-party deps, `0` daemons/hooks/watchers); `agc_core` MUST NOT import `agc_studio`; every new module `<= 350 LOC`, `max CC <= 15`, `0` circular imports; no max-CC regression in modified existing modules (`config_adapter.py`, `cli.py`, `diagnostics.py`, `server.py`).
- **Governance neutrality:** Never copy governance Markdown prose into adapters or `profile.json`; keep honest `unverified` vs `currently_verified` status (never fabricate `verified` without recorded `live_execution` + `evidence_ref` in `agent-verifications.json`).

## 2. File-by-File Design

### 2.1 Config Adapters (`OMP` & `Claude Code`) + Contributor Guide
- **New `agc_core/adapter_specs.py` (`<= 280 LOC`, `max CC <= 12`):**
  - `SUPPORTED_ADAPTERS = frozenset({"antigravity", "codex", "omp", "claude"})`
  - `HARNESS_TOKENS = {"antigravity": "agy", "codex": "codex", "omp": "omp", "claude": "claude"}`
  - `AGENT_ALIASES`: adds `"claude-code"`, `"claude_code"` -> `"claude"` (plus existing `"agy"` -> `"antigravity"`).
  - Byte limits: `ANTIGRAVITY_RULE_MAX_BYTES = 24 KiB`, `CODEX_DEFAULT_DOC_MAX_BYTES = 32 KiB`, `OMP_DEFAULT_DOC_MAX_BYTES = 32 KiB`, `CLAUDE_DEFAULT_DOC_MAX_BYTES = 32 KiB`.
  - `normalize_agent_name(agent)` -> canonical ID or `AgcBlockedError("UNSUPPORTED_ADAPTER")`.
  - `resolve_omp_agent_dir(home, env_map)`: `OMP_AGENT_DIR`, else `<OMP_HOME>/agent`, else `~/.omp/agent`.
  - `resolve_claude_dir(home, env_map)`: `CLAUDE_CONFIG_DIR`, else `~/.claude`.
  - `inspect_native_config(agent, home, env_map)`: read-only non-secret layout (`agent.yml` existence only for OMP; `settings.json` existence only for Claude/Antigravity; `config.toml` non-secret keys for Codex). Never mutates native configs.
  - `locate_adapter_target(...)`:
    - `antigravity` / `codex`: exact parity with base commit.
    - `omp`: project `<proj>/AGENTS.md`, global `<omp_agent_dir>/AGENTS.md`; blocking `NATIVE_OVERRIDE_SHADOWS_ENTRY` when sibling/global `AGENTS.override.md` exists; `32 KiB` cap + precedence chain.
    - `claude`: project `<proj>/CLAUDE.md`, global `<claude_dir>/CLAUDE.md`; non-blocking `info` note `CLAUDE_LOCAL_MD_PRESENT` if `<proj>/CLAUDE.local.md` exists; `32 KiB` cap.
  - `unsupported_directives_for(agent, directives)` and `extra_render_notes_for(agent)`:
    - OMP block explicitly notes read-only reviewer isolation (`--no-tools --tools read,grep,glob`, `--no-context-files --no-rules --no-skills`) and non-mutation of `~/.omp/agent/agent.yml`.
    - Claude block explicitly notes `~/.claude/settings.json` and credentials remain untouched.
- **Edit `agc_core/config_adapter.py`:** Re-export `SUPPORTED_ADAPTERS`/`HARNESS_TOKENS`; delegate agent normalization, `detect_adapter`, `locate_adapter`, and `render_adapter` harness branches to `adapter_specs.py` (reducing LOC/CC). `FOREIGN_ADAPTER_BLOCK` automatically covers all 4 adapters via `SUPPORTED_ADAPTERS`. Add `"verification_state": "verified" if status == "currently_verified" else "unverified"` to `verify_adapter` return payload while preserving all 7 `status` values.
- **Edit `agc_core/resolver.py`:** Add `"claude"`, `"claude-code"`, `"claude_code"` -> `"claude"` to `_HARNESS_ALIASES`.
- **New `docs/ADAPTER_CONTRIBUTOR_GUIDE.md`:** 6-method contract, `adapter_specs.py` registration, symlink/size-cap/backup/post-deploy-edit invariants, `FOREIGN_ADAPTER_BLOCK`, honest `unverified` -> `verified` attestation rules, normal vs reviewer isolation, test checklist.

### 2.2 Basic Governance Onboarding (`agc_core/onboarding.py`)
- **New `agc_core/onboarding.py` (`<= 330 LOC`, `max CC <= 13`):** Zero-AI deterministic onboarding.
  - `ONBOARDING_MODES = frozenset({"preserve", "minimal_adaptation"})`; `MAX_WORKFLOW_IMPORT_BYTES = 256 KiB`.
  - `check_external_workflow_import(source_path, *, allowed_root=None, target_harnesses=None, allow_unlicensed=False, max_bytes=MAX_WORKFLOW_IMPORT_BYTES)`:
    1. Path confinement & symlink safety (`UNSAFE_SYMLINK`, `PATH_TRAVERSAL_BLOCKED`, missing/non-regular file).
    2. Format/size/binary/UTF-8/frontmatter validity (`FILE_TOO_LARGE`, `BINARY_FILE_REJECTED`, `INVALID_UTF8`, `INVALID_FRONTMATTER`/`UNSUPPORTED_FRONTMATTER`, empty body).
    3. License/provenance reuse from `skills_manager` (`PERMISSIVE_LICENSES`, `RESTRICTED_PATTERNS`, `PROPRIETARY_RE`, `PERMISSIVE_PATTERNS`): `RESTRICTED_LICENSE` blocks unconditionally; `UNVERIFIED_LICENSE` blocks unless `allow_unlicensed=True` (emitting warning `UNVERIFIED_LICENSE_ALLOWED`).
    4. Safety hygiene: reuse `SECURITY_RULES` (`SECURITY_CHECK_FAILED`), embedded `<script>`/`javascript:`/`on<event>=` (`EMBEDDED_SCRIPT_DETECTED`), prompt-injection override markers (`PROMPT_INJECTION_MARKER`), and non-blocking `MISSING_NON_OVERRIDABLE_GATE_WARNING` when review/gate keywords appear without non-overridable wording.
    5. Harness/tool compatibility: normalize `compatible_harnesses` via `normalize_harness`; block `INCOMPATIBLE_HARNESS` against `target_harnesses`; warn on unknown harnesses or undeclared/unknown tool tokens.
  - `preview_onboarding(lib_dir, roots, *, mode, docs=(), workflows=(), profile_out=None, profile_id=None, classification_field=None, allowed_values=None, target_harnesses=None, allow_unlicensed=False)`: 100% read-only. Maps every doc/workflow inside trusted `roots` (`PATH_OUTSIDE_TRUSTED_ROOTS` or `UNSAFE_SYMLINK` otherwise), never modifies or copies user Markdown prose. Runs `check_external_workflow_import` per workflow. Emits proposed `catalog.json` (`agc-catalog/v2`, preserving existing entries; warns `CATALOG_SCHEMA_UPGRADE_V1_TO_V2` when upgrading from v1) and optional `profile.json` (`agc-profile/v1`, whole-file `policy_docs` references). Returns unified diffs, `before_sha256`, `after_sha256`, `workflow_checks`, `warnings`, `blocking_issues`, `can_apply`.
    - `preserve`: keeps user docs verbatim; `skills_only` when no workflows supplied, else minimal `workflow` mode with single `default` route (optional `classification` only if user supplied `--classification-field`).
    - `minimal_adaptation`: same whole-file references + starter `classification` and per-value/`default` routes when `--classification-field` & `--allowed` are given (else `default` route for workflows or `skills_only`).
  - `apply_onboarding(..., confirm=False, expected_before_hashes=None, backup_dir=None)`: requires `confirm=True` (`CONFIRMATION_REQUIRED`); acquires `_library_write_lock(lib_dir)`; re-runs preview and fails closed if `not can_apply`; verifies `expected_before_hashes` (`STALE_ONBOARDING_TARGET`); creates timestamped backup under `<lib_dir>/.agc-backups/onboarding/<id>/` and writes atomically.

### 2.3 Declarative Profile Editor (`agc_core/profile_editor.py`)
- **New `agc_core/profile_editor.py` (`<= 330 LOC`, `max CC <= 13`):**
  - `FORBIDDEN_PROSE_KEYS = frozenset({"content", "markdown", "body", "rules_text", "instructions", "prompt"})` -> rejected with `INLINE_PROSE_PROHIBITED` at top level and inside `policy_docs[]`/`routes[]`.
  - Explicit notes clarify `routes[].workflows` is a **matched resource set** (not an execution DAG) and separate **Catalog registration** from **Profile binding**.
  - `show_profile(lib_dir, roots, *, profile_path=None)`: returns current profile JSON, `exists`, `sha256`, catalog workflow/skill IDs, and notes.
  - `preview_profile_update(lib_dir, proposed_profile, *, roots=None, current_profile_path=None)`: read-only. Validates `agc-profile/v1` schema, `fail_closed != False`, forbidden prose keys, `classification`, `routes` referencing existing catalog IDs (`MISSING_CATALOG_WORKFLOW`, `MISSING_CATALOG_SKILL`), and `policy_docs` confined to `roots`. Compares against active profile and emits `NON_OVERRIDABLE_STRIP_WARNING` items when removing/weakening: `required: true` or `non_overridable: true` policy docs, `non_overridable` routes/gates, `mode` downgrade `workflow -> skills_only`, or previously bound workflows/`required_skills`/`default` fallback. Returns `validation_errors`, `warnings`, `strip_warnings`, `requires_strip_confirmation`, `before_sha256`, `after_sha256`, `changed`, `unified_diff`, `can_apply`.
  - `apply_profile_update(..., expected_before_sha256=_UNSET, confirm=False, confirm_strip_warnings=False, backup_dir=None)`: requires `confirm=True` (`CONFIRMATION_REQUIRED`); acquires `_library_write_lock(lib_dir)`; blocks on `validation_errors`; enforces optimistic concurrency (`STALE_PROFILE`); blocks on non-empty `strip_warnings` unless `confirm_strip_warnings=True` (`NON_OVERRIDABLE_STRIP_CONFIRMATION_REQUIRED`); writes timestamped backup under `<lib_dir>/.agc-backups/profile/<id>/` + atomic replace.

### 2.4 CLI & Package Exports
- **Edit `agc_core/cli.py`:** Add lean helpers (`_register_onboard_parser`, `_register_profile_parser`, `_run_onboard_cmd`, `_run_profile_cmd`) so `main()` CC stays `<= 30`:
  - `adapter`: help text updated for `antigravity|codex|omp|claude`.
  - `onboard`: `preview|apply` (require `--library`, accept `--mode`, repeatable `--doc`/`--workflow`, `--profile-out`, `--profile-id`, `--classification-field`, `--allowed`, `--harness`, `--allow-unlicensed`, `--confirm`, `--expected-before-hashes`) and `check-workflow` (does not require `--library`; `--source`, repeatable `--harness`, `--allow-unlicensed`).
  - `profile`: `show|preview|apply` (require `--library`; `--proposed-file`, `--profile-out`, `--expected-sha256`, `--confirm`, `--confirm-strip-warnings`).
- **Edit `agc_core/__init__.py`:** Export new public constants and functions cleanly.

### 2.5 Studio Backend API (Zero `agc_studio/static/*` Edits)
- **Edit `agc_studio/diagnostics.py`:** Replace custom `_build_omp_diag` with `verify_adapter("omp", ...)` (lowers max CC from `25` to `<= 12`); add `_build_claude_diag` via `verify_adapter("claude", ...)`. Expose `verification_state` (`"verified"` | `"unverified"`) and `one_click_switch_allowed` (`True` ONLY when `status == "currently_verified"` AND `installed` AND zero blocking conflicts) on all 4 agents (`antigravity`, `omp`, `codex`, `claude`).
- **New `agc_studio/d3_api.py` (`<= 280 LOC`, `max CC <= 12`):**
  - `handle_adapter_switch(cfg, lib_dir, body)`: `agent`, `action` (`preview|deploy|restore`), `scope` (`project|global`), optional `project_dir`, `backup_id`, `confirm_first_takeover`, `allow_global_scope`, `force`.
    - `deploy`: MUST fail closed with `AgcBlockedError("UNVERIFIED_HARNESS")` (**HTTP `403`**) whenever `verify_adapter` is NOT `currently_verified` (no live-execution attestation in `agent-verifications.json`, or drifted/conflicted). `preview` stays read-only and allowed for unverified targets.
    - `deploy`/`restore` with `scope="global"`: requires `allow_global_scope=True` and target safely inside `home_dir` (`403 GLOBAL_SCOPE_NOT_PERMITTED` otherwise).
    - `deploy` on `is_first_takeover=True`: requires `confirm_first_takeover=True` (`409 FIRST_TAKEOVER_CONFIRMATION_REQUIRED`).
    - Mutating `project` scope validates `project_dir` is an explicit existing directory.
  - `handle_onboard_preview`, `handle_onboard_apply` (confines optional `profile_out` inside `lib_dir`).
  - `handle_profile_get`, `handle_profile_preview`, `handle_profile_apply`.
- **Edit `agc_studio/server.py` (minimal wiring):**
  - Add `"/api/adapters/switch"`, `"/api/onboard/apply"`, `"/api/profile/apply"` to `MUTATION_ENDPOINTS` (retaining Host/Origin/CSRF/session/`MAX_BODY_BYTES`/shutdown-drain).
  - Map all new D3 error reasons in `STATUS_MAP` (`UNVERIFIED_HARNESS: 403`, `GLOBAL_SCOPE_NOT_PERMITTED: 403`, `STALE_PROFILE: 409`, `NON_OVERRIDABLE_STRIP_CONFIRMATION_REQUIRED: 409`, `FIRST_TAKEOVER_CONFIRMATION_REQUIRED: 409`, `STALE_ONBOARDING_TARGET: 409`, `CONFIRMATION_REQUIRED: 400`, `INLINE_PROSE_PROHIBITED: 422`, `MISSING_CATALOG_WORKFLOW: 422`, `MISSING_CATALOG_SKILL: 422`, `PATH_OUTSIDE_TRUSTED_ROOTS: 403`, `FILE_TOO_LARGE: 422`, `BINARY_FILE_REJECTED: 422`, `INVALID_UTF8: 422`, `EMBEDDED_SCRIPT_DETECTED: 403`, `PROMPT_INJECTION_MARKER: 403`, `MISSING_BACKUP: 404`, `POST_DEPLOY_MODIFIED: 409`, `FOREIGN_ADAPTER_BLOCK: 409`, `NATIVE_OVERRIDE_SHADOWS_ENTRY: 409`, `SIZE_LIMIT_EXCEEDED: 422`, `UNSAFE_TARGET_PATH: 403`, `UNSUPPORTED_ADAPTER: 400`, `INVALID_SCOPE: 400`).
  - Route `GET /api/profile`, `POST /api/onboard/preview`, `POST /api/profile/preview`, and the 3 mutation routes.

## 3. Risks & Mitigations
- **Existing test expectations:** `tests/test_config_adapter.py` asserts exact `SUPPORTED_ADAPTERS`/`HARNESS_TOKENS` and omits mock `claude` binary; `tests/test_studio.py` checks `/api/agents` statuses and `hist_manifest` `omp`. Update minimally while preserving all assertions.
- **v1->v2 catalog upgrade:** `resolver.py` blocks combining `agc-catalog/v1` with `profile.json`; onboarding detects v1, warns `CATALOG_SCHEMA_UPGRADE_V1_TO_V2`, backs up original `catalog.json`, and upgrades only on explicit `apply --confirm`.
- **Global scope safety:** Studio `deploy`/`restore` refuses global scope without explicit `allow_global_scope=True` and home-dir confinement, preventing accidental host mutation.
- **Single-authority & locking:** Onboarding and profile writes acquire `_library_write_lock(lib_dir)`, use atomic temp-file replace + timestamped backups, and check optimistic SHA-256 hashes before mutating.

## 4. Verification Plan
1. Update `tests/test_config_adapter.py` (4 adapters + mock `claude`) and `tests/test_studio.py` (`claude` honest `unverified` + `one_click_switch_allowed=False`).
2. Add `tests/test_d3_adapters_onboarding_profile.py` covering: OMP/Claude 6-method lifecycle, `OMP_AGENT_DIR`/`OMP_HOME`, `AGENTS.override.md`, `CLAUDE.local.md`, symlink/size-cap/foreign-block guards, `claude-code` alias; onboarding `preserve`/`minimal_adaptation` + all 5 workflow import checks; profile editor validation, prose rejection, strip warnings, SHA-256 staleness; Studio CSRF/Origin enforcement, `403 UNVERIFIED_HARNESS` on unverified `claude`/`omp` deploy, read-only preview allowed, verified deploy+restore, global-scope guard, onboard/profile API endpoints.
3. Run isolated full suite: `env -u AGC_HOME -u CODEX_HOME HOME=<tmp> TMPDIR=<tmp> python3 -m unittest discover -s tests -v` (100% pass, 0 failures/errors).
4. Verify AST CC/LOC vs `06fb868` (new modules `<= 350 LOC`, `max CC <= 15`, no regression on modified modules), `agc_core` has zero `agc_studio` references, zero circular imports, `git diff 06fb868 -- agc_studio/static` empty, and root workspace untouched.
5. Run Gate 2 L2 Pre-PR Review (`kimi_k31_pro_high`) and record full §5 ledger in `.scratch/wp-d3-core-review-ledger.md`.
