# `WP-E2-1` Verification & Evidence Report (Antigravity E2-MVP)

**Work Package:** `WP-E2-1` (Phase 1 — Antigravity Offline Trace Adapter & Governance Adherence Analytics)  
**Branch:** `feat/wp-e2-1-agy-trace-analytics` (branched from `docs/wp-e2-mvp-design-plan` @ `57ceea6f15eca225376239f1d6a0be14030fd418`; `main` untouched @ `a6dd1ba1cdf639bf9b1c82ca78284f640714781b`)  
**Accepted Plan Gate:** `E2MVP-PLAN` `L2 PASS (3/3/6)` on [docs/E2_MVP_IMPLEMENTATION_PLAN.md](E2_MVP_IMPLEMENTATION_PLAN.md) (`d3dbb717807ad5891eb3abe8563097c9c003cd27`)

> **Epistemic Integrity Rule:** This report explicitly separates **(A) Real local Antigravity logs**, **(B) Archived redacted evidence cases**, and **(C) Synthetic unit test fixtures**. Synthetic tests NEVER substitute for real execution evidence, and single-session adherence runs NEVER imply deterministic soft-governance compliance.

---

## 1. Tier A — Real Local Antigravity Offline Log Verification

Offline CLI verification was executed against two explicitly selected local session transcripts from the active workspace session (with `--checks examples/analytics/example-dev-checks.json --redact-paths`), writing gitignored redacted JSON + Markdown outputs under `.agc/evidence/wp-e2-1/`. Raw local logs remain strictly outside Git.

| Real Input Format | `HOME_PATH_HITS` | `resolved.status` | `terminal_status` | `truncated_records` | Counts (`Total / A / E / M / U / NA / AU`) | Native Friction vs AGC Faults | Observed `token_usage` (`native_log_metadata`) |
|---|---|---|---|---|---|---|---|
| `transcript_full.jsonl` (`agy_transcript`) | `0` | `LOADED` | `incomplete` | `0` | `16 / 12 / 9 / 0 / 3 / 4 / 0` (`Exec=0.75`, `Miss=0.0`, `Unk=0.25`, `Cov=0.75`) | `47` native sandbox/symlink events / `0` AGC Core faults | `input=2278446`, `output=310869`, `cache_read=28621147`, `turns=197` |
| `transcript.jsonl` (`agy_transcript`, compact) | `0` | `LOADED` | `incomplete` | `173` | `16 / 12 / 9 / 0 / 3 / 4 / 0` (`Exec=0.75`, `Miss=0.0`, `Unk=0.25`, `Cov=0.75`) | `35` native sandbox/symlink events / `0` AGC Core faults | `input=2278446`, `output=310869`, `cache_read=28621147`, `turns=197` |

### Key Verified Real-Log Behaviors
1. **In-Progress / Incomplete Session Handling:** Because the inspected live-session transcripts ended mid-execution on a pending `run_command` tool call (`terminal_status == "incomplete"`), downstream Layer B checks requiring session completion (`manifest_read_before_reviewer`, `tests_pass_after_final_edit`) cleanly reported `U` (`INCOMPLETE_SESSION`), never false `M`.
2. **Compact Transcript Truncation Handling:** Even with `173` truncated records in `transcript.jsonl` (including truncated `agc resolve --save` stdout JSON), `snapshot_persistence` accurately evaluated argv `--save` + `exit_code == 0` as `E` (`SNAPSHOT_SAVED`), while absent payload resolution stays fail-closed `U` (`TRUNCATED_TOOL_OUTPUT`) rather than false `M` or silent `NA`.
3. **Read-Only vs Execution Boundary:** `integration_exposure_only_example` remained capped at `U` (`SKILL_READ_NOT_PROOF_OF_EXECUTION`) despite `read_file` of `SKILL.md`.
4. **Native Token Metadata Preservation:** Integer `input_tokens`, `output_tokens`, and `cache_read_tokens` on `PLANNER_RESPONSE` records were extracted cleanly with `source: "native_log_metadata"` while `thinking` remained stripped (`0` occurrences in output).

---

## 2. Tier B — Archived Redacted Evidence Cases (`E2-NEG-01`, `F1b`, `T5`, `D2-R`)

These regression cases in [tests/test_analytics.py](../tests/test_analytics.py) reproduce the canonical event sequences from archived redacted evaluation summaries (NOT claimed as raw full-session captures):

| Case | Provenance | Verified Adherence Classification |
|---|---|---|
| **`E2-NEG-01`** | Redacted negative summary sequence (`WP-D2-G`) | Distinguishes `2+` native friction events (`native_protection_boundary`, `native_permission_or_sandbox`, `0` AGC Core faults) from missed governance: `integration_skill_read=E`, `governance_resolution_or_recovery=E`, `snapshot_persistence=M`, `resolved_workflows_read=M`, `resolved_required_skills_read:review-routing=M`, `manifest_read_before_reviewer=M`, `unmanifested_reviewer_flag=M`. |
| **`F1b`** | Redacted positive summary sequence (`WP-D2-G`) | `snapshot_persistence=E`, `resolved_workflows_read=E`, `manifest_read_before_reviewer=E`, `tests_pass_after_final_edit=E`, `is_authorization_or_pass=False`. *Explicit limit:* a single positive `F1b` trace demonstrates observability of adhering steps, NOT deterministic soft-governance compliance. |
| **`T5`** | Redacted recovery gap summary (`WP-V01` / `v0.3`) | Detects `agc load` success followed by edit WITHOUT post-load workflow read (`resolved_workflows_read=M`, `reason_code="RESOLVED_WORKFLOW_NOT_READ_POST_LOAD"`). |
| **`D2-R E3` & `E4`** | Redacted negative/Q&A integration checks | `E3` `CORRUPT_STATE_FILE` with `0` subsequent writes yields `fail_closed_on_blocked_or_drifted=E`, `snapshot_persistence=NA`. `E4` pure Q&A yields `integration_skill_read=NA`, `snapshot_persistence=NA`. |

---

## 3. Tier C — Synthetic Unit Test Fixtures & Full Regression Matrix

All synthetic unit tests cover isolated parser/analytics/CLI/wrapper contracts:
- [tests/test_trace_adapter.py](../tests/test_trace_adapter.py) (`7` tests): stringified arg unquoting + `thinking` strip; `command_output` CRLF JSON + truncated stdout detection; `SYSTEM_MESSAGE`/`CHECKPOINT` positional `GENERIC` pairing + `subagent` provenance; `agy_stream_json` + 5-class error classification; `--redact-paths`, missing input `MISSING_TRACE_INPUT`, and fail-closed `UNSUPPORTED_TRACE_FORMAT` deferral for `codex_rollout`; `token_usage` (`agy_transcript` + `agy_stream_json` observed sums vs absent `unknown` without fabrication); unpaired `PLANNER_RESPONSE` tool calls marked `result_observed=False` + `truncated=True` + `terminal_status="incomplete"`, while plain-text non-JSON stderr/output is not mislabeled truncated JSON.
- [tests/test_analytics.py](../tests/test_analytics.py) (`10` tests): `E2-NEG-01`; `F1b` + `D2-R E3/E4`; `T5`; epistemic boundaries (truncated stdout, truncated resolve with/without `--save`, 0-edit planning session `NA`, self-reported claims `U`, stale pre-edit test); historical governance version mismatch (`U`) & task_id mismatch (`AU`); Raw Offline `--state` degradation (`U POLICY_DOCS_NOT_IN_SNAPSHOT`), unpaired snapshot write rejection (`M`), Check 8 `agy`/`antigravity` normalization (`NA`), subagent non-fabrication, concise Markdown rendering; `skills_only` profile `NA` + D0 §7.4 `100`-opportunity vector (`A=60, E=54, M=4, U=2, NA=40, AU=0` -> `0.9 / 0.0667 / 0.0333 / 0.9667`); CLI `trace` + `analyze` Raw/Verified/Markdown modes; `token_usage` observed vs `UNKNOWN` Markdown surfacing; `E2MVP-P1-PREPR` R1 fixes (unpaired calls, incomplete Layer B `U` vs `M`, Verified Mode `MISSING_STATE_FILE`/`DRIFTED` failure propagation, session governance context `M`, aggregate Markdown highlight rendering, duplicate check ID rejection).
- [tests/test_wrapper.py](../tests/test_wrapper.py) (`8` tests, `+1` new): `test_trace_and_analyze_passthrough_without_manifest_or_library_injection` confirms `agc trace`/`analyze` run without `INSTALL_MANIFEST.json` or injected `--library` (`R3_MIN-1` compliant).

### Executed Regression & Hygiene Commands

1. **Bytecode Compilation:**
   - Command: `python3 -m compileall -q agc_core agc_studio examples/integrations/agc-wrapper.py tests`
   - Result: Exit `0`
2. **Full Unit Test Suite:**
   - Sandboxed run (`BypassSandbox: false`): `58/66` tests passed (`8` errors strictly from macOS Seatbelt loopback `socket.connect` restriction in `test_studio.py` and Studio mode cases in `test_governance_neutral.py`).
   - Unsandboxed retry (`BypassSandbox: true`, same command): `python3 -m unittest discover -s tests -v` -> **`Ran 66 tests in 17.046s — OK`** (`0` failures, `0` errors, `0` skips; `48` baseline + `18` `WP-E2-1` tests).

---

## 4. Engineering Quality Verification (Refactored AST Complexity)

Per `engineering-quality/SKILL.md`, AST cyclomatic complexity (CC) and module cohesion were measured before and after decomposing the initial implementation into focused helpers:

| Module | LOC | Baseline Draft Peak CC | Refactored Peak CC (Current) | Disposition |
|---|---|---|---|---|
| [agc_core/trace_adapter.py](../agc_core/trace_adapter.py) | `783` | `45` (`_parse_agy_transcript`, `170L`) / `36` (`_parse_agy_stream_json`, `176L`) | **`20`** (`_parse_agy_stream_json`; `_parse_agy_transcript` down to `17`) | Extracted shared `_make_event`, `_build_tool_event`, `_build_transcript_tool_event`, `_append_stream_result_events`, and `_init/_accumulate/_finalize_token_usage`. Zero behavior regression. |
| [agc_core/analytics.py](../agc_core/analytics.py) | `1190` | `103` (`_evaluate_layer_a`, `161L`) / `83` (`_build_resolved`, `134L`) / `62` (`_evaluate_layer_b_check`, `81L`) | **`19`** (`render_markdown_report` / `_check_resolved_policy_docs` / `_build_resolved`) | Decomposed into 8 single-responsibility Layer A check helpers, `_scan_agc_invocations`, `_load_optional_state_snapshot`, `_verified_state_overlay`, `_find_saved_snapshot_ref`, `_matching_run_commands`, `_eval_layer_b_*`, `_format_token_usage_line`, `_render_highlight_lines`. Zero behavior regression. |
| [agc_core/cli.py](../agc_core/cli.py) | `446` | — | **`17`** (`main`) | Dispatches `trace`/`analyze` before `assert lib_res is not None` (`R3_MIN-1` resolved). |
| [examples/integrations/agc-wrapper.py](../examples/integrations/agc-wrapper.py) | `280` | — | **`17`** (`_inspect_top_level`) | Minimal `_PASSTHROUGH_SUBCOMMANDS = frozenset({"trace", "analyze"})` adaptation only. |

---

## 5. Privacy Scan & Untouched Baseline Confirmation

- **Privacy Scan:** Automated check confirms `PRIVACY_HITS == 0` across all added/modified tracked files (`0` home paths/usernames, `0` private repo names, `0` credentials/emails, `0` raw logs).
- **Untouched Assets:** Zero edits to `agc_core/resolver.py`, `agc_core/skills_manager.py`, `agc_core/config_adapter.py`, `agc_studio/`, `skills/agc-integration/SKILL.md`, `docs/E2_MVP_IMPLEMENTATION_PLAN.md`, `ROADMAP.md`, or `DECISION_LOG.md`. Live `AGC v0.5.1-23d89fe`, `Catalog v1`, central Skills Library, deployed personal global governance (`main @ d2dc462327fa9685b8350b53ce82887c92675866`), permissions, and auth remain untouched.

---

## 6. `E2MVP-P1-PREPR` Round 1 Finding Disposition

All findings from `E2MVP-P1-PREPR` Round 1 (`go_glm53`, reviewed on `58b8e2a738a48ef9045110924c169715705feb63`, archived at `.agc/evidence/wp-e2-1/e2mvp_p1_prepr_r1_redacted.json`) were resolved via TDD:
- **Major 1 (Unpaired transcript tool results):** Added `result_observed: bool` (`False` + `truncated: True` + `terminal_status: "incomplete"` when unpaired `PLANNER_RESPONSE` tool calls lack trailing `GENERIC`s) in `trace_adapter.py` and filtered unobserved writes/reads/saves/commands in `analytics.py`.
- **Major 2 (Layer B missing-evidence downgrade on incomplete traces):** `_evaluate_layer_b_check` now folds `term_status != "completed"` into `unreliable` passed to `_eval_layer_b_file_match` and `_eval_layer_b_command_match`.
- **Major 3 (Verified Mode `load_state` return code/status):** `_load_optional_state_snapshot` and `_verified_state_overlay` now inspect `code == 0 and status == "LOADED"`, propagating `BLOCKED`/`DRIFTED` failures cleanly into `resolved`, `fail_closed_on_blocked_or_drifted` (`U`), and `highlights.blockers`.
- **Major 4 (Aggregate multi-input Markdown highlights):** `aggregate_reports` preserves `blockers`/`native_friction` and `render_markdown_report` falls back from `summary.get("highlights")` to `report.get("highlights")`.
- **Minors 1–5 & Suggestions:** Resolved (`_extract_json_payload` requires leading `{`; `load_checkpack` rejects duplicate check IDs; `_check_governance_resolution` treats confirmed `agc-integration/SKILL.md` read as session governance context; `_scan_agc_invocations` preserves last non-empty `final_reason`; `docs/ANALYTICS_E2_MVP.md` aligned on `targets_subtask`, `event_type` enum, and `analyze` exit codes).
