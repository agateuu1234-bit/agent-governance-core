# AGC Governance Execution Observability & Analytics (E2-MVP Phase 1 — `WP-E2-1`)

**Status:** Phase 1 Implementation (`WP-E2-1`, Antigravity Offline Adapter & Core Analytics)  
**Accepted Plan Baseline:** [docs/E2_MVP_IMPLEMENTATION_PLAN.md](E2_MVP_IMPLEMENTATION_PLAN.md) (`E2MVP-PLAN L2 PASS 3/3/6`)  
**Runtime Dependencies Added:** `0` (Python `>= 3.11` stdlib only)

---

## 1. Product Scope & Design Principles

`WP-E2-1` provides offline, zero-AI, read-only execution observability and adherence analytics for explicit local agent traces. It substitutes for manual session-log auditing without introducing a background daemon, hook interception framework, orchestration engine, database, or second workflow SSOT.

1. **Task / Work Package Primary Unit:** Reports (`agc-analytics-report/v1`) aggregate at the **Task / Work Package** level (`report_unit.task_id`), with **Workflow Stage** as the secondary grouping (`stages[]`).
2. **Progressive Disclosure:** Normal execution behavior is summarized quantitatively; deviations (`M`), blockers (`BLOCKED`/`DRIFTED`/core errors), unknowns (`U`/`AU`), native boundary friction, and concise evidence references (`evidence_refs`) are surfaced first.
3. **Agents & Subagents as Evidence Provenance Only:** `actor_provenance` (`primary` vs `subagent` + `parent_call_id`) traces where evidence came from on demand. Missing child logs yield `U` (`SUBTASK_LOG_NOT_OBSERVED`) for Layer B checks explicitly opting into `targets_subtask: true`, while Layer A checks analyze primary-stream tool evidence only without fabricating child-log verdicts; subagents are never required to duplicate parent `agc resolve` calls.
4. **Offline Explicit-Input Privacy:** Only explicitly provided `--input` files are read. There is no recursive scanning of user session directories, no telemetry upload, and `--redact-paths` rewrites home directory prefixes to `<HOME>` at serialization time.

---

## 2. Architecture & Three-Layer Separation

`WP-E2-1` separates three independent truth layers:

1. **Declared (`declared`):** Governance configuration context provided at analysis time (external `--library` catalog/profile metadata, optional Layer B `--checks` checkpack IDs, and `correlation_status`), NOT assumed identical to what governed historical execution.
2. **Resolved (`resolved`):** Execution-time governance state extracted from in-trace `agc resolve` / `agc load` JSON payloads and optional `--state` snapshots (Verified Mode when `--library` is supplied, Raw Offline Mode otherwise). Always preserves `is_authorization_or_pass: false`.
3. **Observed (`observed`):** Concrete normalized runtime tool evidence (`read_file`, `write_file`/`edit_file`, `run_command`, `governance_cli`, `subagent`), categorized error classes, non-sensitive `token_usage` metadata when explicitly logged, and truncation/completeness markers (`terminal_status`, `has_truncated_output`, `truncated_records`, `malformed_lines`).

### Governance Check Layers

- **Layer A (Universal AGC Protocol Checks):** Hardcoded protocol checks derived from AGC's own CLI and integration contract (`historical_governance_correlation`, `integration_skill_read`, `governance_resolution_or_recovery`, `snapshot_persistence`, `resolved_policy_docs_read`, `resolved_workflows_read`, `resolved_required_skills_read`, `fail_closed_on_blocked_or_drifted`, `cross_harness_reverification`). User governance taxonomies (`W1/W2/W3`, personal reviewer matrices, etc.) are NEVER hardcoded into Layer A.
- **Layer B (Optional Lightweight Checkpack — `agc-analytics-checks/v1`):** User-supplied JSON patterns (`file_read_match`, `file_write_match`, `command_match`, `reviewer_audit_match`) with applicability guards (`applies_when`), stage-order gates (`stage_order_gate`), and optional `epistemic_cap`. Checkpacks are an optional analytics convenience ONLY — never a workflow SSOT, rule engine, or DSL. See [examples/analytics/example-dev-checks.json](../examples/analytics/example-dev-checks.json).

---

## 3. CLI & Wrapper Interface

Both `python3 -m agc_core` and the installed `agc` wrapper expose `trace` and `analyze` as passthrough offline commands (no `INSTALL_MANIFEST.json` lookup and no forced `--library` injection):

```bash
# Normalize an explicit local Antigravity log to agc-trace/v1
agc trace --input <PATH> [--harness antigravity] [--format auto|agy_transcript|agy_stream_json] [--redact-paths] [--output <FILE>]

# Raw Offline Mode (without --library; does NOT assert current catalog against trace)
agc analyze --input <PATH> [--input <PATH2> ...] [--state <SNAP.json>] [--checks <CHECKS.json>] [--output-format json|markdown] [--redact-paths] [--output <FILE>]

# Verified Mode (with --library; runs load_state integrity check on --state and checks historical correlation)
agc --library <LIB_DIR> [--profile <PROFILE.json>] analyze --input <PATH> [--state <SNAP.json>] [--checks <CHECKS.json>] [--output-format json|markdown] [--redact-paths]
```

Exit behavior follows AGC fail-closed semantics: `agc analyze` exits `0` whenever a valid report JSON/Markdown is emitted (**never** equating exit `0` with governance adherence `PASS`, even when `M > 0`), whereas missing/unreadable/invalid inputs raise `AgcBlockedError` (non-zero exit with distinct `PERMISSION_DENIED` vs `MISSING_TRACE_INPUT` / `MISSING_STATE_FILE` / `MISSING_CHECKPACK` / `CORRUPT_CHECKPACK` / `UNSUPPORTED_TRACE_FORMAT` JSON payloads and `is_authorization_or_pass: false`).

---

## 4. Schemas

### 4.1 `agc-trace/v1` (`agc_core/trace_adapter.py`)

- `schema`: `"agc-trace/v1"`
- `source`: `{ path, format ("agy_transcript" | "agy_stream_json"), sha256, line_count, malformed_lines, truncated_records }`
- `session`: `{ session_id, harness ("antigravity"), cwd, terminal_status ("completed" | "incomplete" | "failed" | "unknown"), model, governance_version, has_truncated_output, token_usage }`
  - `token_usage`: When native logs explicitly contain integer usage metadata (`PLANNER_RESPONSE.{input_tokens, output_tokens, cache_read_tokens}` in `agy_transcript` or `result.usage` in `agy_stream_json`), `{ status: "observed", source: "native_log_metadata", accounting ("sum_of_per_turn_usage" | "terminal_result_summary"), scope: "session_api_total_not_agc_overhead", input_tokens, output_tokens, cache_read_tokens, turns_with_usage, turns_total, coverage_ratio, checkpoint_turns_excluded }` (missing individual fields remain `null`; `CHECKPOINT` compaction summarizer turns are excluded from planner totals). Otherwise `{ status: "unknown", source: null, accounting: null, scope: "session_api_total_not_agc_overhead", input_tokens: null, output_tokens: null, cache_read_tokens: null, turns_with_usage: 0, turns_total, coverage_ratio, checkpoint_turns_excluded }`. Never estimated from character counts and never attributed as AGC overhead.
- `events[]`: `{ event_id, seq, session_id, harness, timestamp_utc, event_type ("user_input" | "assistant_message" | "tool_call" | "governance_cli" | "subagent_invocation" | "system_note" | "session_end"), evidence_ref, truncated, result_observed, tool_name, raw_tool_name, call_id, target_path, command, bypass_sandbox, exit_code, is_error, error_class, agc_payload, agc_payload_truncated, command_output_preview?, text_preview, actor_provenance }` (tool results and error metadata fold directly into call events rather than emitting separate `tool_result`/`error` records).
- **Ingest-Time Redaction:** `thinking`, `reasoning`, and `encrypted_content` keys are recursively stripped during JSONL parsing and never appear in `agc-trace/v1`.

### 4.2 `agc-analytics-checks/v1`

- `schema`: `"agc-analytics-checks/v1"`
- `checks_id`: string identifier (unique check `id` values required; duplicate IDs raise `AgcBlockedError("CORRUPT_CHECKPACK")`)
- `checks[]`: `{ id, title, stage, applies_when?, stage_order_gate?, epistemic_cap?, evidence_rule: { kind: "file_read_match" | "file_write_match" | "command_match" | "reviewer_audit_match", targets_subtask?, ... } }`

### 4.3 `agc-analytics-report/v1` (`agc_core/analytics.py`)

- `schema`: `"agc-analytics-report/v1"`
- `report_unit`: `{ unit_type: "task_or_work_package", task_id, work_package_ref, session_ids[], primary_harnesses[] }`
- `declared`, `resolved`, `observed` (includes `token_usage`, `native_permission_or_sandbox_events`, `agc_core_events`, `runtime_or_quota_events`, `subagent_invocations`, `truncation_and_completeness`)
- `stages[]`: stage-level `{ stage, counts, deviations[], unknowns[] }`
- `summary`: `{ counts: { total, A, E, M, U, NA, AU }, metrics, highlights: { deviations, blockers, unknowns, native_friction, key_evidence_refs } }`
- `opportunities[]`: individual checks with `status` in `{"E", "M", "U", "NA", "AU"}` and `reason_code`.

---

## 5. Epistemic Boundaries & Adherence Math

All classification and aggregation obey `TRACK_D0_ARCHITECTURE_AND_REUSE.md` §7.4 and the `WP-E2-1` epistemic contract:

1. **Opportunity Denominator (`A`):** `A = E + M + U`; `total = A + NA + AU`.
   - `confirmed_execution_rate = E / A`
   - `confirmed_miss_rate = M / A`
   - `unknown_rate = U / A`
   - `evidence_coverage_rate = (E + M) / A`
2. **Read vs Execution:** `read_file` of a `SKILL.md` establishes `tool_exposure` (`integration_skill_read`, `resolved_workflows_read`, `resolved_required_skills_read`), NEVER proof that the skill's behavioral guidance was followed.
3. **Resolve/Load vs Gate PASS:** `AGC RESOLVED` / `LOADED` records governance discovery/integrity only (`is_authorization_or_pass: false`), NEVER workflow completion or Review PASS.
4. **Reviewer/Test Execution vs Outcome:** Running a reviewer or test command is distinct from exit `0` + parsed output; stale test runs before the final `write_file`/`edit_file` do not pass `require_after_last_write`.
5. **No Trust in Uncorroborated Claims:** Assistant assertions ("PASS", "tests passed") without tool calls yield `U` (`SELF_REPORTED_ONLY`), never `E`.
6. **Absence of Evidence != Violation:** Missing/truncated output (`has_truncated_output`, `agc_payload_truncated`), `incomplete` sessions, unlogged child subagents, and raw sessions lacking an `--library` baseline map to `U` or `AU`, never `M`.
7. **Valid Optional Skips & Unreached Stages:** Empty `workflows` (`skills_only`) or downstream coding/verification stages with zero workspace writes map cleanly to `NA`.
8. **Historical Governance Correlation Guard:** Selects strictly the latest coherent `agc load` or `agc resolve` snapshot without mixing resources across older/newer calls. `historical_governance_correlation` checks `task_id` alignment between `--state` and in-trace `resolve`/`load` (`AU` `TASK_CORRELATION_MISMATCH`), `catalog_schema`/`profile_id` match (`U` `GOVERNANCE_VERSION_MISMATCH`), and complete content-version proof: `_verify_resolved_asset_hashes` evaluates every referenced resolved asset (`matched` only when `checked > 0` and zero applicable references remain `unverifiable`, returning `partial` or `mismatch` instead of masking missing hashes; external `state_verified` never short-circuits trace asset checks or replaces in-trace `resolve`/`load`, and matching `profile_sha256` alone never implies `aligned`). Matching schema/profile IDs without full hash proof report `U` (`HISTORICAL_GOVERNANCE_UNVERIFIED`); supplying no external `--library` declared config reports `correlation_status="not_provided"` (`NA` `NO_EXTERNAL_DECLARED_CONFIG`), never `"aligned"`. Mismatched/unverified states suppress false current-rule `M` verdicts and skip Layer B rules where applicable. Also enforces a consistent recovery boundary (latest post-load/post-checkpoint boundary across workflows, required skills, and policy docs, without requiring mechanical re-reads during continuous execution) and requires completed, untruncated, post-block-clean evidence for `STOPPED_FAIL_CLOSED` (`U` otherwise).
9. **Native Friction vs AGC Core Faults:** Antigravity `SYSTEM` path-protection symlink blocks (`native_protection_boundary`) and wrapper/sandbox `PERMISSION_DENIED` (`native_permission_or_sandbox`) are tracked separately (`agc_core_fault: false`) from `agc_core_events` (`agc_io_or_corrupt`).
10. **No Hidden Reasoning Inspection:** `thinking` / `reasoning` / `encrypted_content` are stripped on ingest.
11. **Non-Fabrication & Scope of Token Counts:** Token statistics are emitted only from explicit native numeric metadata (`source: "native_log_metadata"`), preserve `null` for unseen fields, report turn coverage (`turns_with_usage`/`turns_total`) and `accounting` semantics, and denote session API totals rather than AGC overhead. They stay `UNKNOWN` otherwise.

---

## 6. Capability Boundaries (`WP-E2-1`)

| Capability | Status | Details & Limits |
|---|---|---|
| Antigravity `transcript_full.jsonl` & compact `transcript.jsonl` (`agy_transcript`) | **Supported & Verified** | Unquotes JSON-stringified args, pairs positional `PLANNER_RESPONSE.tool_calls` with `GENERIC` across `SYSTEM_MESSAGE`/`CHECKPOINT`, detects truncated JSON payloads, extracts native numeric `token_usage`. |
| Antigravity `--output-format stream-json` (`agy_stream_json`) | **Supported (Unit Tested)** | Parses `init`, tool records, errors, `result` terminal status, and `result.usage`. Not yet validated against a live multi-turn real `agy` CLI `stream-json` capture in `WP-E2-1`. |
| Layer A protocol checks + Historical Correlation Guard | **Supported & Verified** | 9 generic protocol checks (`historical_governance_correlation` + 8 AGC protocol checks); tested on real transcripts and `E2-NEG-01`/`F1b`/`T5`/`D2-R` cases. |
| Optional Layer B Checkpacks (`agc-analytics-checks/v1`) | **Supported & Verified** | Deterministic pattern/ordering/epistemic-cap checks without becoming a second SSOT. |
| Codex CLI traces (`codex_rollout`, `codex_exec_json`) | **Unsupported (Deferred to `WP-E2-2`)** | Fails closed with `AgcBlockedError("UNSUPPORTED_TRACE_FORMAT")` referencing `WP-E2-2`. |
| Oh My Pi (`omp`) & other harness traces | **Unsupported (Future Backlog)** | Not implemented; see Section 7.2 for the multi-harness roadmap matrix. |
| Subtask governance inheritance (`subagent` internal steps) | **Unobservable** | Antigravity parent transcripts record `invoke_subagent` dispatch without inline child tool histories; tracked strictly as `U` when child logs are absent. |
| Token attribution per governance phase / reasoning tokens | **Unobservable / Out of Scope** | Only session-total non-sensitive `input_tokens`, `output_tokens`, `cache_read_tokens` (plus turn coverage & accounting metadata) are collected in `WP-E2-1`; A/B/C attribution and hidden reasoning tokens are out of scope. |
| Post-`read_file` cognitive adherence ("Skill Followed") | **Unobservable** | Behavioral adherence is approximated via downstream tool/stage artifacts (`E`), never inferred from `read_file` alone or hidden reasoning. |

---

## 7. Persisted Long-Term Product Requirements *(Not Implemented in `WP-E2-1`)*

The following two requirements were confirmed by the project owner during `WP-E2-1` as long-term AGC Analytics product requirements. **They do NOT authorize implementation, new Review Gates, or additional work packages within `WP-E2-1`.**

### 7.1 Governance Overhead / Efficiency Evaluation

Future versions of AGC Analytics will evaluate **Governance Overhead / Efficiency** alongside **Governance Adherence**:

- **Controlled A/B/C Comparison Design:** Future reproducible experiments will compare:
  - **A:** Native agent without extra governance;
  - **B:** Pre-AGC `MD + Skills` governance;
  - **C:** Full AGC governance.
  - Primary evaluation compares **B vs C** while holding task, model, reasoning effort, acceptance criteria, and applicable governance standards constant.
- **Overhead Attribution Boundaries:** Future overhead analytics must separate:
  1. AGC framework/CLI/snapshot overhead (`agc resolve`/`load`/`discover` + integration skill reads);
  2. Pre-existing workflow/skill overhead;
  3. Independent reviewer execution consumption;
  4. Model reasoning and prompt cache statistics (`cache_read_tokens`).
  Raw total session tokens MUST NOT be blindly blamed on AGC.
- **Hard Guardrails:** No synthetic token estimation from character/byte counts (`UNKNOWN` when native usage is absent), no reading of hidden thinking content, no billing/quota system construction, and no weakening of mandatory governance gates to reduce token count.

### 7.2 Multi-Harness Compatibility Matrix & Strategy

AGC remains strictly **Harness-neutral**: AGC Core (`resolver.py`, `skills_manager.py`, Profile, Trace Schema `agc-trace/v1`, Analytics semantics `agc-analytics-report/v1`, and Central Skills Library) stays shared across all harnesses. Harnesses adapt ONLY at native governance entry points, permission/sandbox boundaries, and trace adapters—never maintaining separate governance rules per harness and never pre-building speculative unused adapters.

Two compatibility axes are tracked independently across five states: **`verified`**, **`implemented`**, **`partial`**, **`unknown`**, **`unsupported`**.

| Harness | Governance Integration | Analytics Integration | Scope & Ordering Notes |
|---|---|---|---|
| **Antigravity (`agy`)** | `verified` | `verified` (`agy_transcript`) / `implemented` (`agy_stream_json`) | Active `WP-E2-1` baseline; real local `transcript_full.jsonl` & `transcript.jsonl` offline runs verified. |
| **Codex CLI (`codex`)** | `partial` (interactive Review / `-s workspace-write` `.git` boundaries documented in `WP-D2-G`) | `unsupported` *(Next: `WP-E2-2`)* | Deferred to `WP-E2-2` (2nd PR); fails closed in `WP-E2-1`. |
| **Oh My Pi (`omp`)** | `verified` (`WP-D2-G`) | `unsupported` *(Recommended Priority Next After `WP-E2-2`)* | Primary priority candidate following Codex `WP-E2-2` when separately authorized. |
| **Kimi Code CLI** | `unknown` | `unsupported` | Pending future authorization as needed. |
| **Claude Code** | `unknown` | `unsupported` | Pending future authorization as needed. |
| **OpenCode** | `unknown` | `unsupported` | Pending future authorization as needed. |
| **Gemini CLI** | `unknown` | `unsupported` | Pending future authorization as needed. |

*(Only explicit verified capabilities are claimed above; untested harnesses carry zero implied support claims.)*

---

## 8. Minimal `WP-E2-2` Codex Adapter Handoff Notes

1. **Extension Hook (`agc_core/trace_adapter.py`):**
   - `DEFERRED_CODEX_FORMATS = frozenset({"codex_rollout", "codex_exec_json"})` and the early `harness == "codex"` guard in `load_trace` intentionally isolate Codex deferral.
   - `_FORMAT_PARSERS` already dispatches `fmt -> parser(records, source_label) -> (session, events, truncated_records)`. Register `_parse_codex_rollout` and `_parse_codex_exec_json` there without changing `analytics.py` core evaluation logic.
2. **Contract Invariants for `WP-E2-2`:**
   - Emit `session.harness = "codex"` (`analytics.py` Check 8 already uses `normalize_harness` to equate `"codex"` / `"codex-cli"` cleanly against `saved_harness`).
   - Strip `"thinking"`, `"reasoning"`, and `"encrypted_content"` (already enforced globally by `_parse_jsonl_records` via `_strip_reasoning`).
   - Populate `token_usage` strictly from explicit native numeric usage fields or emit `status: "unknown"`.
   - Map Codex Seatbelt read-only `.git` / sandbox rejections to `native_permission_or_sandbox` (`agc_core_fault: false`) so native friction stays distinct from AGC Core errors.
3. **Remaining `WP-E2-2` Verification Needed:**
   - Real local Codex rollout JSONL & `codex exec --json` captures, cross-harness `agy -> codex -> agy` Check 8 trace validation (`E` vs `M`), and `--redact-paths` verification across Codex workspace metadata.
