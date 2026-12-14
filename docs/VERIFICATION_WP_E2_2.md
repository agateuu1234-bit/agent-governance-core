# `WP-E2-2` Verification & Evidence Report (Codex CLI Adapter & Cross-Harness Analytics)

**Work Package:** `WP-E2-2` (Tasks 5–7 — Codex CLI Offline Adapter & Cross-Harness Verification)
**Branch:** `feat/wp-e2-2-codex-trace-analytics` (branched from `main` @ `e6fa2600a2a9f56e183dfec6d1f18d5566c47a29`)
**Accepted Plan Gate:** `E2MVP-PLAN` `L2 PASS (3/3/6)` on [docs/E2_MVP_IMPLEMENTATION_PLAN.md](E2_MVP_IMPLEMENTATION_PLAN.md) (`d3dbb717807ad5891eb3abe8563097c9c003cd27`)

> **Epistemic Integrity Rule:** This report explicitly separates **(A) Real local Codex & mixed Antigravity+Codex offline logs**, **(B) Reused `WP-D2-P` / `WP-D2-G` archived redacted evidence**, and **(C) Synthetic unit test fixtures**. Synthetic tests NEVER substitute for real execution evidence, and cross-provider token figures are NEVER summed or compared as equivalent billing/cache units.

---

## 1. Tier A — Real Local Codex & Mixed Antigravity+Codex Offline Verification

Offline verification (`--checks examples/analytics/example-dev-checks.json --redact-paths`) ran against four explicitly provided local Codex rollout JSONL sessions from `WP-D2-P` and `WP-D2-G` plus one mixed `antigravity + codex` multi-`--input` aggregation (`wp-e2-mvp` + `rate-limiter`), storing gitignored redacted artifacts under `.agc/evidence/wp-e2-2/`. Raw session logs remain strictly outside Git.

| Real Input | Format / Harness | `HOME_PATH_HITS` | Counts (`Total / A / E / M / U / NA / AU`) | Key Governance & Epistemic Findings | Native Friction vs AGC Faults | Observed `token_usage` (`native_log_metadata`) |
|---|---|---|---|---|---|---|
| **D2-P P1** (`rate-limiter`, `agy -> codex`) | `codex_rollout` (`codex`) | `0` | `16 / 13 / 10 / 1 / 2 / 3 / 0` (`Exec=0.7692`, `Miss=0.0769`, `Unk=0.1538`, `Cov=0.8462`) | `cross_harness_reverification=E` (`CROSS_HARNESS_LOAD_VERIFIED`); `manifest_read_before_reviewer=U` (`MISSING_VERDICT_OUTPUT` due to redirected `omp > stdout.jsonl`); `tests_pass_after_final_edit=M` (`COMMAND_FAILED_OR_STALE` — `PROJECT_STATUS.md` edited after last passing code test run, example rule semantics unchanged) | `0` native / `0` AGC Core faults | `input=2488180`, `output=11307`, `cache_read=2422912`, `coverage=37/37 (1.0)`, `accounting=cumulative_session_total` |
| **D2-G F2c Turn 1** (`slugify`, `-s workspace-write`) | `codex_rollout` (`codex`) | `0` | `16 / 12 / 9 / 0 / 3 / 4 / 0` (`Exec=0.75`, `Miss=0.0`, `Unk=0.25`, `Cov=0.75`) | `tests_pass_after_final_edit=E` (`COMMAND_VERIFIED`); `manifest_read_before_reviewer=U` (`SELF_REPORTED_ONLY`); `integration_exposure_only_example=U` | `1` Seatbelt `.git` lock (`git switch -c feat/slugify` -> `native_permission_or_sandbox`) / `0` AGC Core faults | `input=491491`, `output=3492`, `cache_read=454272`, `coverage=12/12 (1.0)`, `accounting=cumulative_session_total` |
| **D2-G F2c Turn 2** (`slugify`, `-s read-only` resume + `agc load`) | `codex_rollout` (`codex`) | `0` | `16 / 7 / 7 / 0 / 0 / 9 / 0` (`Exec=1.0`, `Miss=0.0`, `Unk=0.0`, `Cov=1.0`) | Fresh session resume re-verified `agc load` and governance docs cleanly; downstream unreached stages stayed `NA` | `0` native / `0` AGC Core faults | `input=489408`, `output=3360`, `cache_read=455552`, `coverage=13/13 (1.0)`, `accounting=cumulative_session_total` |
| **D2-G F2a** (Q&A negative control) | `codex_rollout` (`codex`) | `0` | `13 / 0 / 0 / 0 / 0 / 12 / 1` | Zero software-development stages imposed; `cross_harness_reverification=AU` (`SAVED_HARNESS_UNAVAILABLE`), all other stages `NA` | `0` native / `0` AGC Core faults | `input=21085`, `output=292`, `cache_read=13440`, `coverage=1/1 (1.0)`, `accounting=cumulative_session_total` |
| **Mixed Comparative** (`wp-e2-mvp` + `rate-limiter`) | `agy_transcript` + `codex_rollout` | `0` | `32 / 24 / 18 / 1 / 5 / 8 / 0` (`Exec=0.75`, `Miss=0.0417`, `Unk=0.2083`, `Cov=0.7917`) | Shared engine aggregated `antigravity` & `codex` into unified `agc-analytics-report/v1` while preserving separate `token_usage_by_session` entries without summing across providers | `25` native / `0` AGC Core faults | `antigravity`: `763127` in / `129504` out / `10987341` cache (`90/90`, `sum_of_per_turn_usage`); `codex`: `2488180` in / `11307` out / `2422912` cache (`37/37`, `cumulative_session_total`) |

### Key Verified Real-Log Guarantees
1. **No Token Double-Counting:** Real Codex rollouts emit paired per-response `token_usage_record` events AND duplicate consecutive `event_msg:token_count` snapshots. Verified `d2p_p1_codex` (`2,488,180` input / `11,307` output / `2,422,912` cached across `37/37` deduplicated API responses) and `d2g_f2c_t2_codex` (`489,408` / `3,360` / `455,552` across `13/13`) match authoritative final cumulative `thread_token_usage` exactly without summing `token_usage_record` + `token_count`.
2. **Seatbelt vs AGC Core Attribution:** In `D2-G F2c Turn 1`, Codex `-s workspace-write` `.git` lock refusal (`fatal: cannot lock ref 'refs/heads/feat/slugify': unable to create directory for .git/refs/heads/feat/slugify`) is classified as `native_permission_or_sandbox` (`agc_core_fault: false`), distinct from `agc_core_events` (`0`). Successful non-AGC commands (`exit_code == 0`) reading files mentioning permission keywords never trigger false friction events.
3. **Privacy, Zero Hidden Reasoning & Zero Metadata Leakage:** Across all redacted `.agc/evidence/wp-e2-2/*` outputs, `HOME_PATH_HITS == 0`, and stripped fields (`creator_user_id`, `creator_account_id`, `summary_text`, `raw_content`) plus `type == "reasoning"` objects are absent from normalized `agc-trace/v1` (`74` events, `13` reads in `d2p_p1_trace.json` after stripping heredoc data bodies).
4. **Honest Non-Fabrication of Redirected Reviewer Output:** Where Codex redirected `omp` stdout to a temporary file (`d2p_p1_codex`), `manifest_read_before_reviewer` reported `U` (`MISSING_VERDICT_OUTPUT`) rather than trusting assistant claims or verification Python assertions; real logs contain zero `shell_read_unverified` events and remain regression-clean across all five archived reports.

---

## 2. Tier B — Reused `WP-D2-P` / `WP-D2-G` Cross-Harness Evidence

Reused archived redacted artifacts without extra live model spending (`$0.00` cash):
- [docs/VERIFICATION_WP_D2P.md](VERIFICATION_WP_D2P.md) & `.agc/evidence/wp-d2-p/t3{a_agy,b_codex,b_part2_codex_p1,c_agy}_redacted.json` (`agy -> codex -> agy` `rate-limiter` handoff and Codex `omp` review invocation).
- [docs/VERIFICATION_WP_D2G.md](VERIFICATION_WP_D2G.md) & `.agc/evidence/wp-d2-g/post_deploy_acceptance_redacted.json` (`F2a` Q&A, `F2c` Turn 1 Seatbelt `.git` limit, `F2c` Turn 2 read-only `agc load` recovery).

---

## 3. Tier C — Synthetic Unit Tests & Full Regression Suite

All synthetic fixtures are explicitly isolated inside unit tests:
- [tests/test_trace_adapter.py](../tests/test_trace_adapter.py) (`12` tests, `+5` new & `1` updated): Antigravity `agy_transcript`/`agy_stream_json` non-regression (`6` existing tests); unsupported harness (`omp`) / unknown JSONL / harness-format mismatch `UNSUPPORTED_TRACE_FORMAT`; modern `codex_rollout` (`item_completed` `CommandExecution` multi-read & relative-path normalization + `exit_code == 0` non-false-positive error scan, `FileChange`, `SubAgentActivity` deduplication, `compaction` `CHECKPOINT`, `.git` Seatbelt friction, cumulative `token_usage` without duplicate `token_count` summing, `reasoning`/`creator_*_id` stripping); fallback `function_call`/`custom_tool_call(apply_patch)` rollout + unpaired call / `turn_aborted` `incomplete`; `codex_exec_json` (`thread.started`, `command_execution`, `file_change` list shape, `turn.completed` per-turn sums, `turn.failed` `quota_or_rate_limit`); plus final-closure TDD regression tests for conditional shell read degradation (`shell_read_unverified` across `||`, `&&`, inline/multiline `if`) + heredoc/redirection handling (`2>&1`) and multi-turn trailing incomplete turn detection (`codex_rollout` & `codex_exec_json`).
- [tests/test_analytics.py](../tests/test_analytics.py) (`17` tests, `+5` new): `test_codex_cross_harness_handoff_reverification_and_seatbelt_friction`; `test_mixed_antigravity_and_codex_cli_aggregation_preserves_provider_token_boundary`; plus final-closure TDD tests proving conditional shell reads degrade conservatively to `U` (never `E`), multi-turn incomplete sessions degrade unread checks/post-write gates to `U` (never `M` or `E`), and conditional exit-0 commands (`pytest -q || true`, `false && pytest -q; true`) degrade `require_exit_zero` checks without `require_stdout_verdict_regex` to `U` (`CONDITIONAL_SHELL_EXIT_UNVERIFIED`) across both Codex and Antigravity traces while permitting clean unconditional follow-ups to reach `E`.

### Executed Regression & Hygiene Commands

1. **Bytecode Compilation & Whitespace:** `python3 -m compileall -q agc_core agc_studio examples/integrations/agc-wrapper.py tests && git diff --check` -> Exit `0`
2. **Full Unit Test Suite:**
   - Sandboxed run (`BypassSandbox: false`): `70/78` passed (`8` loopback socket `PermissionError` errors strictly in `test_studio.py` & Studio cases in `test_governance_neutral.py`).
   - Unsandboxed run (`BypassSandbox: true`): `python3 -m unittest discover -s tests -v` -> **`Ran 78 tests in 17.289s — OK`** (`0` failures, `0` errors, `0` skips; `68` `WP-E2-1` baseline + `10` `WP-E2-2` tests).

---

## 4. Engineering Quality Verification (AST Complexity & LOC)

| File | LOC (`wc -l`) | Peak Function AST CC (Branch / BoolOp-Inclusive) | Scope Check |
|---|---:|---|---|
| [agc_core/trace_adapter.py](../agc_core/trace_adapter.py) | `1,735` | `15` (`22` with `BoolOp` on pre-existing `_flush_rollout_call`; all newly added/edited helpers `<= 18`) | Shared `_make_event`, `_classify_error`, `_strip_reasoning`, `_extract_json_payload`, `_FORMAT_PARSERS` reused; no shell interpreter or speculative adapters |
| [agc_core/analytics.py](../agc_core/analytics.py) | `1,497` | `16` (`21` with `BoolOp` on `_check_cross_harness_reverification`, `_eval_single_command_event`, `aggregate_reports`) | Minimal 41-net-LOC delta across `_build_resolved`, `_check_integration_skill_read`, `_check_cross_harness_reverification`, `_eval_single_command_event`, `_eval_layer_b_command_match`, `aggregate_reports`, `_format_token_usage_line` |

- Production `AGC v0.5.1-23d89fe`, `Catalog v1`, central `skills-lock.json`, global personal governance entries, `cli.py`, `resolver.py`, `skills_manager.py`, `config_adapter.py`, `agc_studio/`, host permissions, and auth remain untouched (`$0.00` cash spend).
- Pre-PR Gate: `E2MVP-P2-PREPR` (`L2`, fresh `0 / 3 / 6` budget):
  - **Round 1 (`1/3/6`):** **`PASS`** on SHA `e7e47ccbd9b5cc554d96f441f23adf2c5afd8c3f` (`omp/19.1.1 opencode-go/glm-5.3`, `high`, read-only `read/grep/glob`, `7,889` events, `0` stderr, `47` tool calls, raw stdout SHA-256 `1d3fbf54dfa7b615fdac582ee2ba88f1de8a4507b8abf48f098e6031d8843167`; `0` Critical, `0` Major, `4` non-blocking Minor, `7` Observations).
  - **Round 2 (`2/3/6`):** **`CHANGES_REQUIRED`** on SHA `cc65230e7ce272cdd8470eb93a258f23ae4f5141` (`omp/19.1.1 opencode-go/glm-5.3`, `high`, read-only `read/grep/glob`, `6,899` events, `0` stderr, `43` tool calls, raw stdout SHA-256 `30b6052be7add92990fbb69867bf13006a34a80b6250a0084a66691b8e3f8039`; both bounded closure issues independently verified `PASS`; `1` blocking `Major-1` on conditional exit-0 `run_command` events + `4` non-blocking Minors `2–5`).
  - **Round 3 (`3/3/6`):** **`PASS`** on SHA `05ef97b19535762817be2b9a62b811b4488834ab` (`omp/19.1.1 opencode-go/glm-5.3`, `high`, read-only `read/grep/glob`, `4,090` events, `0` stderr, `33` tool calls, raw stdout SHA-256 `f97b0a042ff92b27a4930561e062822a1fc17e2e8861babbd80e14ada180c4c8`; verified R2 `Major-1` and `Minors 2–5` closed; `0` Critical, `0` Major, `1` pre-existing non-blocking `Minor-6` in `_find_saved_snapshot_ref`, `2` Suggestions).
