# Plan: `WP-E1-E3-AI-CORE` — Track E1 `AI-min` + Semantic Extraction & Track E3 Root-Cause / Prompt Optimizer / Fixed-Case A/B Benchmark

- **Base commit:** `b4fd3d32ad6e22fdac199db8dcbab266181a70c6` (`origin/main`)
- **Branch:** `feat/wp-e1-e3-ai-core` (isolated clone)
- **Tier / Gates:** `W2` — L3 Plan Review (`R1–R2`), L3 Pre-PR Review (`R1–R2`)
- **References:** `ROADMAP.md` (Track E1 & E3), `docs/TRACK_D0_ARCHITECTURE_AND_REUSE.md` §§7, 8, 9, 10

## 1. Scope & Non-Goals
- **In scope:** Pure Python `>= 3.11` stdlib-only backend (`agc_core`), CLI (`agc ai ...`, `agc benchmark compare`), Studio HTTP backend API (`agc_studio/ai_api.py` + minimal wiring in `agc_studio/server.py`), and isolated offline tests (`tests/test_ai_min_e1_e3.py`).
- **Explicit non-goals (MUST NOT touch):** `agc_studio/static/*` (HTML/CSS/JS), `tests/test_coexistence_modes.py`, `docs/COEXISTENCE_VERIFICATION.md`, root workspace, PR `#20`, `~/.local/share/agc`, `~/.agents/skills`, global governance/security configs. Zero new third-party deps, zero daemons/hooks, zero pushes/PRs/merges, zero live LLM API calls in tests.

## 2. Acyclic Module DAG & Quality Budgets
Every new module targets `<= 350` physical LOC, `max CC <= 15` per function, `0` circular imports, and `agc_core` NEVER imports `agc_studio`:
1. `agc_core/workflow_graph.py` (~6-line additive update): add `"ai_inferred"` to `PROVENANCE_VALUES` and validate/preserve optional `"provenance"` on edges in `_normalize_edge` (omitted when absent so existing snapshots remain byte-identical).
2. `agc_core/ai_proposal.py` (`<= 280 LOC`): deterministic post-confirmation proposal validator (`validate_ai_diff_proposal`) and locked confirmed applier (`apply_validated_proposal`). Imports stdlib + `.resolver`, `.skills_manager`, `.config_adapter`, `.workflow_graph`, `.workflow_checks`, `.profile_editor`.
3. `agc_core/ai_adapter.py` (`<= 300 LOC`): isolated `AI-min` adapter (`omp`, `codex`, `local_http`, `callable`), isolation enforcement, nonced prompt-injection delimiters, strict bounded JSON parser (`parse_bounded_ai_json`), SHA-256 input cache, read-only `plan_ai_call`, `invoke_ai_min`; re-exports `validate_ai_diff_proposal` & `apply_validated_proposal`. Imports stdlib + `.resolver`, `.config_adapter`, `.ai_proposal`.
4. `agc_core/semantic_extract.py` (`<= 320 LOC`): Track E1 shared semantic engine (`propose_governance_refactor`, `extract_nl_workflow_flowchart`, `detect_ai_conflict_hints`). Imports stdlib + `.resolver`, `.ai_adapter`, `.ai_proposal`, `.workflow_graph`, `.workflow_checks`.
5. `agc_core/optimizer_benchmark.py` (`<= 330 LOC`): Track E3 (`analyze_miss_root_cause`, `propose_prompt_optimization`, pure deterministic zero-AI `compare_ab_benchmark`). Imports stdlib + `.resolver`, `.ai_adapter`, `.ai_proposal`.
6. `agc_core/cli_ai.py` (`<= 220 LOC`) + minimal wiring in `agc_core/cli.py` & `agc_core/__init__.py`.
7. `agc_studio/ai_api.py` (`<= 240 LOC`) + minimal wiring in `agc_studio/server.py`.
8. `tests/test_ai_min_e1_e3.py`: complete isolated offline verification matrix.

## 3. Core Security & Isolation Invariants (`TRACK_D0` §7–§8, §10.4)
- **Default OFF:** Every AI invocation requires explicit `--ai` / `ai_opt_in=True`; otherwise fail closed with `AgcBlockedError("AI_OPT_IN_REQUIRED", code=1)` (Studio returns `403`). Only read-only `plan_ai_call` dry-run works without opt-in.
- **Zero Direct Write & Advisory-Only:** AI backends NEVER mutate repo/library/governance files. All AI results carry `is_authorization_or_pass: False`. Track E3 outputs also carry `overrides_deterministic_verdict: False`. AI outputs never count as independent Review `PASS`.
- **Prompt-Injection Boundary (`build_delimited_prompt`):** Derives a deterministic 12-hex nonce guaranteed absent from every input text; wraps each untrusted doc in `<<<AGC_UNTRUSTED_DATA_BEGIN id="<nonce>" path="<rel_path>" sha256="<sha>">>> ... <<<AGC_UNTRUSTED_DATA_END id="<nonce>">>>` with an explicit passive-data JSON-only instruction.
- **Strict Bounded JSON Parser (`parse_bounded_ai_json`):** Rejects non-str or UTF-8 size `> MAX_AI_OUTPUT_BYTES` (`128 KiB`, `AI_OUTPUT_TOO_LARGE`). Accepts raw JSON or a single whole-body ```` ```json ... ``` ```` fence only (never scrapes JSON from prose, never uses `eval`/shell). Enforces `dict`, nesting depth `<= 12`, and top-level key allowlist (`AI_SCHEMA_VIOLATION`).
- **Isolation Modes:**
  - `single_doc`: zero-tool single-shot call; total input bytes `<= MAX_AI_INPUT_BYTES` (`128 KiB`, `AI_INPUT_TOO_LARGE`).
  - `multi_file`: fails closed with `AI_ISOLATION_UNVERIFIED` unless backend enforces verified OS/Harness read-only isolation (`omp` with `--no-tools --tools read,grep,glob` verified in argv, `codex` with adjacent `-s read-only` verified in argv, or `callable` with `verified_isolation=True`). `local_http` always fails closed in `multi_file` mode.
- **Backends (`AI_BACKENDS = {"omp", "codex", "local_http", "callable"}`):**
  - `omp`: `subprocess.run(..., shell=False, input=prompt_bytes, timeout=...)` with `--no-session --no-title --no-extensions --no-skills --no-rules --no-context-files --no-prewalk --offline --mode json`, plus `--no-tools` (`single_doc`) or `--no-tools --tools read,grep,glob` (`multi_file`), `--model <m>`, `--print`. Parses final completed assistant text from JSONL.
  - `codex`: `subprocess.run(..., shell=False)` with `codex exec -s read-only --ephemeral --skip-git-repo-check --json -m <m>` (optional `--cd <cwd>`). Extracts final assistant text from JSONL.
  - `local_http`: stdlib `urllib.request`; permits `http`/`https` only without embedded credentials; enforces hostname in `{"127.0.0.1", "localhost", "::1"}` unless explicit `allow_remote_http=True` (else `AI_REMOTE_ENDPOINT_BLOCKED`); custom no-redirect handler raises `AI_REDIRECT_BLOCKED` on 3xx; caps response read at `MAX_AI_OUTPUT_BYTES + 1` (`AI_OUTPUT_TOO_LARGE`); parses OpenAI (`choices[0].message.content`) or Ollama (`response` / `message.content`).
  - `callable`: deterministic injected callable for offline testing (`dict` serialized to JSON or `str`).
- **SHA-256 Input Cache:** Key = `sha256(canonical_json(backend, model, task_kind, prompt_version, isolation_mode, sorted[(rel_path, sha256)]))`. Stored at `<cache_dir>/<key>.json` (non-symlink confined inside resolved `cache_dir`). Cache hit returns `cache_hit: True, ai_calls_made: 0` after verifying `entry["cache_key"] == cache_key` and re-validating schema allowlist; any 1-byte drift invalidates automatically.
- **Dry-Run Planner (`plan_ai_call`):** Pure read-only summary returning `{schema: "agc-ai-plan/v1", ai_opt_in, backend, model, task_kind, prompt_version, isolation_mode, input_files, total_bytes, estimated_input_tokens, cache_key, cache_hit, ai_calls_needed, is_authorization_or_pass: False}`.

## 4. Deterministic Proposal Validator & Confirmed Apply (`agc_core/ai_proposal.py`)
- **`validate_ai_diff_proposal`:** Checks before any user-confirmed write:
  1. Payload: dict with `target_path`, `proposed_content` (`<= 256 KiB` UTF-8), explicit `"expected_before_sha256"` (`None` or 64-hex str).
  2. Path confinement: strictly inside `trusted_roots` (rejects `..`, `\x00`, absolute escapes, symlink targets or symlink intermediate components, and directories -> `PATH_TRAVERSAL_BLOCKED`, `UNSAFE_SYMLINK`, `TARGET_IS_DIRECTORY`).
  3. Target whitelist/denylist: blocks forbidden names (`settings.json`, `settings.local.json`, `config.toml`, `auth.json`, `hooks.json`, `agent.yml`, `agent.yaml`, `credentials.json`, `.env`, `skills-lock.json`, `install_manifest.json`, `review-models.yaml`), forbidden segments (`.git`, `.agc-backups`, `.agc-staging`, `agc_core`, `agc_studio`), disallowed suffixes (only `.md`, `.json`, `.yaml`, `.yml`), and disallowed `.json` filenames (only `catalog.json`, `profile.json`, `workflow.graph.json`, `*.profile.json`, `*.graph.json`) -> `FORBIDDEN_TARGET_FILE`. Enforces `create_only` -> `TARGET_ALREADY_EXISTS`.
  4. Optimistic freshness: `expected_before_sha256` must match on-disk SHA-256 (or `None` if absent) -> `STALE_TARGET`.
  5. Schema/format validation: `profile.json` reuses `preview_profile_update` (when `lib_dir` set) or schema check; `workflow.graph.json` reuses `validate_workflow_graph`; `catalog.json` checks schema v1/v2, list types, and safe `rel_path`; `.yaml`/`.yml` checks non-empty clean key lines; `.md` with `---` frontmatter validates via `parse_frontmatter`.
  6. Backup readiness & unified diff: verifies backup dir ancestor is non-symlink; returns `{schema: "agc-ai-proposal-validation/v1", valid, target_path, before_sha256, after_sha256, changed, errors, warnings, diff, backup_ready, is_authorization_or_pass: False}`.
- **`apply_validated_proposal`:** Refuses `confirmed=False` (`CONFIRMATION_REQUIRED`); re-runs `validate_ai_diff_proposal` inside `_library_write_lock(lib_dir)`; creates atomic backup (`original.bak` + `meta.json`); atomically writes bytes (restoring backup on write error).

## 5. Track E1 Semantic Extraction (`agc_core/semantic_extract.py`)
1. **`propose_governance_refactor`:** Returns diff-only `catalog.json`/`profile.json` bindings + new-file `split_proposals[]` (`create_only=True`), validated via `validate_ai_diff_proposal`. Any attempt to modify an existing `.md` prose file fails closed with `PROSE_MUTATION_BLOCKED`.
2. **`extract_nl_workflow_flowchart`:** Always `single_doc` zero-tool cached extraction into `agc-workflow-graph/v1` (`authority_mode="derived_from_markdown"`, `lossless_editable=False`). Forces `provenance="ai_inferred"` on every node and edge and deterministically validates every `source_ref` (`file` matches source, `1 <= line <= end_line <= total_lines`, `sha256` matches live SHA -> else `INVALID_AI_SOURCE_REF`). Preserves unstated branches as explicit `undefined_branches[]` (`needs_confirmation: True`, `provenance: "ai_inferred"`). Annotates explicit three-layer structure `layers: {declared, resolved, observed}`. Runs all 8 checks via `validate_workflow_graph` and flags `stale=True` on `STALE_GRAPH`.
3. **`detect_ai_conflict_hints`:** Returns advisory `ai_inferred` conflict hints, each requiring verified `evidence_refs[]` within real input doc line bounds and SHA-256 (`INVALID_AI_SOURCE_REF` otherwise), tagged `provenance: "ai_inferred"`, `advisory_only: True`, `is_authorization_or_pass: False`.

## 6. Track E3 Root-Cause, Prompt Optimizer & Controlled A/B Benchmark (`agc_core/optimizer_benchmark.py`)
1. **`analyze_miss_root_cause`:** Preserves deterministic `counts` and `M`/`U` `original_verdicts` verbatim; hashes canonical report into cache key (`__analyze_report__`). Fails closed with `AI_VERDICT_OVERRIDE_BLOCKED` if AI sets `overrides_deterministic_verdict=True`, `is_authorization_or_pass=True`, `verdict="PASS"`, or attempts to reclassify any `M`/`U` check to `E`/`PASS`/`NA` or disagree with original deterministic status. Validates `evidence_refs` against real doc line bounds or valid `check_id`.
2. **`propose_prompt_optimization`:** `single_doc` diff-only candidate patch targeting instruction doc, validated via `validate_ai_diff_proposal`, zero disk writes, rejects verdict overrides (`AI_VERDICT_OVERRIDE_BLOCKED`).
3. **`compare_ab_benchmark(baseline_run, candidate_run, *, cases=None)` (Pure Deterministic, Zero AI):**
   - Strictly enforces identical `control_env` (`harness`, `model`, `effort`, `sandbox` all non-empty strings) -> `AB_CONTROL_MISMATCH`.
   - Enforces identical unique `case_id` sets (and optional `cases` manifest) -> `AB_CASE_SET_MISMATCH`.
   - Computes exact `n`, per-status (`E`/`M`/`U`/`NA`/`AU`/`A`) counts & deltas, `miss_rate_delta`, `execution_rate_delta`, `evidence_coverage_baseline` vs `evidence_coverage_candidate` (fraction of cases with `U == 0 and AU == 0 and (E+M+NA) > 0`), `cost_deltas` (`input_tokens`, `output_tokens`, `total_tokens`, `tool_calls`, `ai_calls`), `regressions[]`, and `is_authorization_or_pass: False`.

## 7. CLI & Studio Backend API
- **CLI (`agc_core/cli_ai.py` + `agc_core/cli.py`):**
  - `agc ai plan --task ... --input <path> ... [--backend ...] [--model ...] [--cache-dir ...] [--isolation-mode ...]`
  - `agc ai extract-workflow|refactor|conflict-hints|root-cause|optimize-prompt [--ai] ...` (missing `--ai` exits `1` with `AI_OPT_IN_REQUIRED`).
  - `agc benchmark compare --baseline <a.json> --candidate <b.json> [--cases <c.json>] [--out <o.json>]` (no `--library` required).
- **Studio API (`agc_studio/ai_api.py` + `agc_studio/server.py`, zero `static/*` edits):**
  - `POST /api/ai/plan`, `POST /api/ai/validate-proposal`, `POST /api/benchmark/compare`, `POST /api/ai/propose` (`ai_opt_in: True` required, else `403 AI_OPT_IN_REQUIRED`; never writes target files to disk).
  - All 4 endpoints added to `STRICT_ORIGIN_ENDPOINTS` (enforcing Host, Session Auth, CSRF, strict loopback Origin/Referer, and `MAX_BODY_BYTES`).
  - Optional `ai_backend_fn` and `ai_cache_dir` on `StudioConfig` for isolated testing.

## 8. Verification Plan & Gates
1. **Isolated tests (`tests/test_ai_min_e1_e3.py`):** Covers opt-in gating, dry-run planning, SHA-256 caching/invalidation/tamper rejection, `omp`/`codex` argv isolation flags, `multi_file` fail-closed, real loopback `http.server` `local_http` (OpenAI + Ollama) + remote/redirect/size blocks, prompt-injection delimiter breakout & schema rejection, proposal validator (traversal/symlink/denylist/stale/schema/diff) & locked confirmed apply, E1 refactor (`PROSE_MUTATION_BLOCKED`), NL workflow extraction (`Declared`/`Resolved`/`Observed`, `file:line:sha256`, `undefined_branches`, `STALE_GRAPH`), conflict hints, E3 root-cause anti-override (`AI_VERDICT_OVERRIDE_BLOCKED`), prompt optimizer, A/B benchmark (`AB_CONTROL_MISMATCH`, `AB_CASE_SET_MISMATCH`, exact deltas/coverage/cost), CLI subcommands, and Studio 4-endpoint HTTP security/CSRF/Origin matrix.
2. **Full suite:** `env -u AGC_HOME -u CODEX_HOME HOME=<tmp> TMPDIR=<tmp> python3 -m unittest discover -s tests -v` (`100%` pass).
3. **AST & Scope Audit vs `b4fd3d32`:** New modules `<= 350 LOC`, `max CC <= 15`, `0` circular imports, `0` `agc_studio` imports in `agc_core`, empty diff on `agc_studio/static/*`, `tests/test_coexistence_modes.py`, `docs/COEXISTENCE_VERIFICATION.md`.
4. **Gates:** L3 Plan Review (`kimi_k31_pro_max`, R1–R2) -> implement -> verify -> L3 Pre-PR Review (`kimi_k31_pro_max`, R1–R2), full §5 ledger recorded before deleting raw captures.
