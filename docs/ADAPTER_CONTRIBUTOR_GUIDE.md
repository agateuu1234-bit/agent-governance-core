# Config Adapter Contributor Guide

This guide describes how to add or maintain a built-in Harness Config Adapter in `agc_core` (Track D3+). Adapters stay pure Python `>= 3.11` stdlib-only and never mutate native tool permissions or credential stores (`config.toml`, `settings.json`, `auth.json`, `hooks.json`, `agent.yml`).

## 1. Architecture & Where to Register

- **Harness metadata & layout helpers:** `agc_core/adapter_specs.py`
  - Add canonical agent ID to `SUPPORTED_ADAPTERS`.
  - Add CLI harness token to `HARNESS_TOKENS`.
  - Add optional aliases to `AGENT_ALIASES` (and mirror them in `_HARNESS_ALIASES` inside `agc_core/resolver.py`).
  - Add read-only non-secret config inspection in `inspect_native_config(...)`.
  - Add entry-file resolution, native override/precedence chain, and byte cap in `locate_adapter_target(...)`.
  - Add non-portable directive mappings in `_UNSUPPORTED_DIRECTIVES` and optional isolation reminders in `extra_render_notes_for(...)`.
- **Shared 6-method lifecycle engine:** `agc_core/config_adapter.py` (do NOT duplicate splice/backup/hash logic per adapter).
- **Studio diagnostics:** `agc_studio/diagnostics.py` delegates directly to `verify_adapter(...)` so every adapter shares identical verification semantics.

## 2. The 6-Method Contract

Every adapter inherits the exact deterministic contract exposed by `agc_core.config_adapter`:

1. **`detect_adapter(agent, ...)`** — Locate executable regular-file binary (`is_executable_file`), read `--version`, inspect non-secret config layout. Never read auth tokens or write native config files.
2. **`locate_adapter(agent, scope, project_dir, ...)`** — Return `target_path`, `target_state` (via `os.lstat`), `byte_limit`, `effective_doc_bytes`, `precedence_chain`, and `conflicts`.
3. **`render_adapter(agent, ...)`** — Render minimal deterministic managed block delimited by `<!-- AGC:BEGIN adapter=<id> scope=<scope> rev=v1 --> ... <!-- AGC:END -->`. Never copy governance Markdown prose; return `unsupported_directives[]`.
4. **`preview_adapter(...)`** (dry-run before `deploy`) — 100% read-only. Validates target safety, byte limits, and single managed-block span; computes `before_sha256`, `after_sha256`, and unified diff while preserving 100% of unmanaged user text (including BOM and CRLF).
5. **`deploy_adapter(..., confirm=True, expected_before_sha256=...)`** — Fails closed without `confirm=True` (`CONFIRMATION_REQUIRED`), rejects blocking conflicts, verifies optional `expected_before_sha256` (`STALE_ADAPTER_TARGET`; `None` asserts absent), writes atomic backup + `meta.json`, then atomically replaces target (`tempfile.mkstemp` + `fsync` + `os.replace`).
6. **`verify_adapter(...)` & `restore_adapter(backup_id, ...)`** — Evaluates honest 7-state `status` plus binary `verification_state` (`"verified"` only when `status == "currently_verified"`, else `"unverified"`). `restore_adapter` validates `backup_id` against path traversal, checks post-deploy edits (`POST_DEPLOY_MODIFIED` unless `force=True`), verifies `original.md` SHA-256, and restores original bytes (or unlinks newly created files).

## 3. Mandatory Safety Invariants

- **Symlink & unsafe-path fail-closed:** Any symlinked target or ancestor within the scope root (or dir/special/error file kind) emits blocking `SYMLINK_TARGET` / `UNSAFE_TARGET_PATH` and blocks `deploy_adapter`. Valid wired symlinks remain readable in `verify_adapter` as `info` with `deploy_blocked: True`, which MUST disable `one_click_switch_allowed`.
- **Size caps:** Enforce native per-file/combined byte limits during both `preview_adapter` and `verify_adapter` (generalized across all adapters, never hardcoded to one agent).
- **`FOREIGN_ADAPTER_BLOCK`:** If a target file contains a managed block owned by a different adapter in `SUPPORTED_ADAPTERS`, fail closed with `FOREIGN_ADAPTER_BLOCK` instead of overwriting it.
- **Role isolation:** Managed blocks MUST preserve read-only Reviewer boundaries (for example, OMP `--no-tools --tools read,grep,glob`, `--no-context-files --no-rules --no-skills`).
- **Native config immutability:** Never edit `~/.omp/agent/agent.yml`, `~/.claude/settings.json`, `~/.codex/config.toml`, `~/.gemini/antigravity-cli/settings.json`, or any auth/hook store.

## 4. Honest `unverified` → `verified` Evidence Rules

- Adding an adapter in code leaves it strictly **`unverified`** (`configured` / `detected` / `wiring_verified` / `historically_verified` are NOT `verified`).
- **`currently_verified` (`verification_state: "verified"`)** requires:
  1. Installed executable binary + valid non-conflicting AGC wiring + live executable `agc` CLI + non-symlink `agc-integration/SKILL.md`.
  2. An explicit record in `agent-verifications.json` created with `--record --confirm --verification-level live_execution --evidence-ref <report>`.
  3. Exact SHA-256 match for `entry_sha256`, `binary_path`, `binary_version`, `cli_sha256`, `integration_skill_sha256`, and `release_target`.
- **Never** fabricate `live_execution` attestations from mock unit tests.
- Studio one-click deploy (`POST /api/adapters/switch` with `action: "deploy"`) MUST fail closed with HTTP `403 UNVERIFIED_HARNESS` when the target is not `currently_verified` (read-only `preview` remains allowed).

## 5. New Adapter Test Checklist

- [ ] `detect` with present/absent/non-executable binary and custom env vars (`CODEX_HOME`, `OMP_AGENT_DIR`, `OMP_HOME`, `CLAUDE_CONFIG_DIR`).
- [ ] `locate` project & global paths, override/precedence detection (blocking vs non-blocking `info`), symlink target/parent rejection, and non-regular file rejection.
- [ ] `render` deterministic markers, alias normalization, `--harness` token accuracy, `unsupported_directives`, and reviewer-isolation / non-mutation notes.
- [ ] `preview` / `deploy` / `restore` preserving unmanaged text, BOM/CRLF, first-takeover detection, `expected_before_sha256` staleness guard (`STALE_ADAPTER_TARGET`), `POST_DEPLOY_MODIFIED` guard, and `FOREIGN_ADAPTER_BLOCK`.
- [ ] `verify` honest 7-state progression (`not_installed` → `detected` → `configured` → `wiring_verified` → `currently_verified` → `drifted` / `historically_verified`), generalized oversize rejection, and `verification_state` parity.
- [ ] Studio `/api/agents` exposes `verification_state` and `one_click_switch_allowed` (including `deploy_blocked` exclusion).
- [ ] Isolated `unittest` run (`env -u AGC_HOME -u CODEX_HOME HOME=<tmp> TMPDIR=<tmp>`) passes with zero writes outside `<tmp>`.
