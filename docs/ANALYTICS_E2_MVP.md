# AGC Governance Execution Observability & Analytics (E2-MVP — `WP-E2-1` + `WP-E2-2`)

**Status:** E2-MVP Historical Production Record (`v0.6-d4a8d47`: `WP-E2-1` Merged PR `#15` @ `e6fa2600`, `WP-E2-2` Merged PR `#16` @ `d4a8d47`); Phase 2A-R Candidate Merged on `main` (`PR #19` @ `a94719b`, Undeployed)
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
# Normalize an explicit local Antigravity or Codex log to agc-trace/v1
agc trace --input <PATH> [--harness antigravity|codex] [--format auto|agy_transcript|agy_stream_json|codex_rollout|codex_exec_json] [--redact-paths] [--output <FILE>]

# Raw Offline Mode (without --library; does NOT assert current catalog against trace)
agc analyze --input <PATH> [--input <PATH2> ...] [--state <SNAP.json>] [--checks <CHECKS.json>] [--window-start <ISO-UTC>] [--window-end <ISO-UTC>] [--output-format json|markdown] [--redact-paths] [--output <FILE>]

# Verified Mode (with --library; runs load_state integrity check on --state and checks historical correlation)
agc --library <LIB_DIR> [--profile <PROFILE.json>] analyze --input <PATH> [--state <SNAP.json>] [--checks <CHECKS.json>] [--output-format json|markdown] [--redact-paths]
```

Exit behavior follows AGC fail-closed semantics: `agc analyze` exits `0` whenever a valid report JSON/Markdown is emitted (**never** equating exit `0` with governance adherence `PASS`, even when `M > 0`), whereas missing/unreadable/invalid inputs raise `AgcBlockedError` (non-zero exit with distinct `PERMISSION_DENIED` vs `MISSING_TRACE_INPUT` / `MISSING_STATE_FILE` / `MISSING_CHECKPACK` / `CORRUPT_CHECKPACK` / `UNSUPPORTED_TRACE_FORMAT` JSON payloads and `is_authorization_or_pass: false`).

---

## 4. Schemas

### 4.1 `agc-trace/v1` (`agc_core/trace_adapter.py`)

- `schema`: `"agc-trace/v1"`
- `source`: `{ path, format ("agy_transcript" | "agy_stream_json" | "codex_rollout" | "codex_exec_json"), sha256, line_count, malformed_lines, truncated_records }`
- `session`: `{ session_id, harness ("antigravity" | "codex"), cwd, terminal_status ("completed" | "incomplete" | "failed" | "unknown"), model, governance_version, has_truncated_output, token_usage }`
  - `token_usage`: Computed via the single-path pure metering engine (`agc_core/token_metering.py`) over normalized `agc-ir/v1` `token_records[]` + `turn_lifecycle[]`. Prefers deduplicated per-call usage (`PLANNER_RESPONSE`, `step_update.usage`, `token_usage_record.usage`, `turn.completed`) and keeps reconciled cumulative totals (`thread_token_usage` / `token_count.total_token_usage`) separate in `cumulative_reference`. Enforces strict subset bounds (`cache_read_tokens <= input_tokens`, `reasoning_output_tokens <= output_tokens`; never double-added), all-or-None optional-field aggregation, `status` in `{"observed", "partial", "unknown"}` with explicit `reasons` and `overlap_warnings`, excludes Antigravity `CHECKPOINT` turns and Codex `token_count.last_token_usage` heartbeat echoes, and never fabricates counts from text.
- `events[]`: `{ event_id, seq, session_id, harness, timestamp_utc, event_type ("user_input" | "assistant_message" | "tool_call" | "governance_cli" | "subagent_invocation" | "system_note" | "session_end"), evidence_ref, truncated, result_observed, tool_name, raw_tool_name, call_id, target_path, command, bypass_sandbox, exit_code, is_error, error_class, agc_payload, agc_payload_truncated, command_output_preview?, text_preview, actor_provenance }` (tool results and error metadata fold directly into call events rather than emitting separate `tool_result`/`error` records).
- **Ingest-Time Redaction:** `thinking`, `reasoning`, `encrypted_content`, `summary_text`, `raw_content` keys and objects with `type == "reasoning"` (case-insensitive) are recursively stripped during JSONL parsing and never appear in `agc-trace/v1`. Sensitive Codex `session_meta` account/user IDs (`creator_user_id`, `creator_account_id`) are never extracted.

### 4.2 `agc-analytics-checks/v1`

- `schema`: `"agc-analytics-checks/v1"`
- `checks_id`: string identifier (unique check `id` values required; duplicate IDs raise `AgcBlockedError("CORRUPT_CHECKPACK")`)
- `checks[]`: `{ id, title, stage, applies_when?, stage_order_gate?, epistemic_cap?, evidence_rule: { kind: "file_read_match" | "file_write_match" | "command_match" | "reviewer_audit_match", targets_subtask?, ... } }`

### 4.3 `agc-analytics-report/v1` (`agc_core/analytics.py`)

- `schema`: `"agc-analytics-report/v1"`
- Single-session reports expose `report_unit` (`task_id`, `session_ids[]`, `primary_harnesses[]`), `declared`, `resolved`, `observed` (includes `token_usage`, `native_permission_or_sandbox_events`, `agc_core_events`, `runtime_or_quota_events`, `subagent_invocations`, `truncation_and_completeness`), `stages[]`, `summary`, and `opportunities[]` (`status` in `{"E", "M", "U", "NA", "AU"}`).
- Multi-session aggregated reports (`aggregate_reports`) expose `task_ids`, `session_ids`, `primary_harnesses`, `token_usage_by_session` (strictly per-session non-summed/non-compared provider entries), `stages`, `counts`, `metrics`, and `highlights`. Never sums or compares provider cache counts or subscription token totals across heterogeneous harnesses.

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
9. **Native Friction vs AGC Core Faults:** Antigravity `SYSTEM` path-protection symlink blocks (`native_protection_boundary`), wrapper/sandbox `PERMISSION_DENIED` (`native_permission_or_sandbox`), and Codex Seatbelt `.git` lock / `SQLITE_READONLY` / read-only rejections (`native_permission_or_sandbox`) are tracked separately (`agc_core_fault: false`) from `agc_core_events` (`agc_io_or_corrupt`). Successful commands (`exit_code == 0`, non-AGC) never scan read file contents for error keywords.
10. **No Hidden Reasoning Inspection:** `thinking`, `reasoning`, `encrypted_content`, `summary_text`, `raw_content` and `type == "reasoning"` objects are stripped on ingest.
11. **Non-Fabrication & Scope of Token Counts:** Token statistics are emitted only from explicit native numeric metadata (`source: "native_log_metadata"`), preserve `null` for unseen fields, report turn coverage (`turns_with_usage`/`turns_total`) and `accounting` semantics (`sum_of_per_turn_usage`, `terminal_result_summary`, or `cumulative_session_total`), denote session API totals rather than AGC overhead, and are never summed across providers in multi-session aggregation. They stay `UNKNOWN` otherwise.

---

## 6. Capability Boundaries (`E2-MVP`)

| Capability | Status | Details & Limits |
|---|---|---|
| Antigravity `transcript_full.jsonl` & compact `transcript.jsonl` (`agy_transcript`) | **Supported & Verified** | Unquotes JSON-stringified args, pairs positional `PLANNER_RESPONSE.tool_calls` with `GENERIC` across `SYSTEM_MESSAGE`/`CHECKPOINT`, detects truncated JSON payloads, extracts native numeric `token_usage`. |
| Antigravity `--output-format stream-json` (`agy_stream_json`) | **Supported (Unit Tested)** | Parses `init`, tool records, errors, `result` terminal status, and `result.usage`. Live multi-turn CLI `stream-json` capture outside offline unit tests remains unexecuted. |
| Codex CLI rollout JSONL (`codex_rollout`) | **Supported & Verified** | Normalizes modern `item_completed` (`CommandExecution`, `FileChange`, `SubAgentActivity`, `UserMessage`, `AgentMessage`), fallback `function_call`/`custom_tool_call` pairing, `compaction` checkpoints, Seatbelt `.git`/`SQLITE_READONLY` friction, and deduplicated `cumulative_session_total` token accounting across real local `D2-P`/`D2-G` logs. |
| Codex CLI `codex exec --json` (`codex_exec_json`) | **Supported (Unit Tested)** | Parses `thread.started`, `turn.started`/`completed`/`failed`, `item.completed` (`command_execution`, `file_change`, `agent_message`, `collab_tool_call`, `error`), and per-turn `usage`. Schema verified against local `codex 0.171.0` binary; live `codex exec --json` run omitted to avoid unnecessary `$0` model calls. |
| Layer A protocol checks + Historical Correlation Guard + Cross-Harness Check 8 | **Supported & Verified** | 9 generic protocol checks, post-compaction recovery boundary, strict `agy <-> codex` handoff `agc load` re-verification (`CROSS_HARNESS_LOAD_VERIFIED`, `BEFORE_LOAD`, `HARNESS_MISMATCH`, `LOAD_TRUNCATED`), and non-summed multi-session aggregation. |
| Optional Layer B Checkpacks (`agc-analytics-checks/v1`) | **Supported & Verified** | Deterministic pattern/ordering/epistemic-cap checks without becoming a second SSOT. Redirected reviewer stdout (e.g., `omp ... > file.jsonl`) degrades conservatively to `U` (`CONDITIONAL_SHELL_EXIT_UNVERIFIED` under `P2B-P03-STD` §12; previously `MISSING_VERDICT_OUTPUT` in `E2-MVP`) without fabricating `PASS`. |
| Oh My Pi (`omp`) & other harness traces | **Unsupported (Future Backlog)** | Fails closed with `AgcBlockedError("UNSUPPORTED_TRACE_FORMAT")`; see Section 7.2 for the multi-harness roadmap matrix. |
| Subtask governance inheritance (`subagent` internal steps) | **Partial / Unobservable** | Parent logs track `invoke_subagent` / `SubAgentActivity` / `spawn_agent` dispatch provenance without inline child histories; absent child logs yield `U` (`SUBTASK_LOG_NOT_OBSERVED`). |
| Token attribution per governance phase / reasoning tokens | **Unobservable / Out of Scope** | Only session-total non-sensitive `input_tokens`, `output_tokens`, `cache_read_tokens` (plus coverage & accounting) are extracted; A/B/C attribution and hidden reasoning tokens are out of scope. |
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
| **Codex CLI (`codex`)** | `partial` (interactive Review / `-s workspace-write` `.git` boundaries documented in `WP-D2-G`) | `verified` (`codex_rollout`) / `implemented` (`codex_exec_json`) | Implemented in `WP-E2-2`; offline verified against real local `D2-P` / `D2-G` rollout JSONLs (`0` double counting, Seatbelt `.git` separated). |
| **Oh My Pi (`omp`)** | `verified` (`WP-D2-G`) | `unsupported` *(Recommended Priority Next After `E2-MVP`)* | Primary priority candidate following `E2-MVP` when separately authorized. |
| **Kimi Code CLI** | `unknown` | `unsupported` | Pending future authorization as needed. |
| **Claude Code** | `unknown` | `unsupported` | Pending future authorization as needed. |
| **OpenCode** | `unknown` | `unsupported` | Pending future authorization as needed. |
| **Gemini CLI** | `unknown` | `unsupported` | Pending future authorization as needed. |

*(Only explicit verified capabilities are claimed above; untested harnesses carry zero implied support claims.)*

---

## 8. E2-MVP Consolidated Acceptance & Minimal Deployment Recommendations

With `WP-E2-1` (Antigravity adapter & core analytics, PR `#15`) and `WP-E2-2` (Codex adapter & cross-harness verification, PR `#16`), the `E2-MVP` track satisfied all plan requirements in [docs/E2_MVP_IMPLEMENTATION_PLAN.md](E2_MVP_IMPLEMENTATION_PLAN.md) (`Tasks 1–7`) while preserving `0` extra runtime dependencies, strict epistemic boundaries, and cross-harness reuse.

> **Historical Production Record vs. Code Candidates:** `v0.6-d4a8d47` (`PR #15` + `PR #16` on `main @ d4a8d47`) is recorded as the historical deployed `E2-MVP` production baseline (preserving `v0.5.1-23d89fe` as rollback). Subsequent `Phase 2A-R` additions (`PR #19 @ a94719b`, Section 9 below) are merged on `main` as **undeployed code candidates**, and `WP-EFF-02A` (`--compact` CLI candidate) remains an **unmerged/undeployed code candidate**.

### Minimal Deployment Recommendations (Do Not Auto-Deploy Without Authorization)

1. **Zero-Risk Immediate Offline Use (No Production Change Required):** Run `python3 -m agc_core trace` / `python3 -m agc_core analyze` directly from a tagged/merged checkout against explicit local traces — keeping the recorded production release (`v0.6-d4a8d47` / rollback `v0.5.1-23d89fe`) untouched.
2. **Controlled Local Upgrade (When Explicitly Authorized):** After PR merge, cut a point release (e.g. `v0.6.x-<sha>`) preserving the prior release rollback snapshot, keeping `Catalog v1`, central `skills-lock.json`, `GEMINI.md` / `AGENTS.md`, host permissions, and auth untouched.
3. **Future Separate Work Packages (Unstarted):** `omp` trace adapter, Governance Overhead Benchmark (Section 7.1), `D3`, and `E1/E3` remain out of `E2-MVP` scope and require dedicated future authorization.


---

## 9. Phase 2A-R Additions (Conservative Observability Scope)

Phase 2A-R extends passive, offline, stdlib-only analytics with a deterministic, fail-closed conservative scope:

- **Review Truthfulness, Conservative Shell Boundary & Strict Verdicts (`agc_core/review_eval.py`):**
  - `command_match` and `reviewer_audit_match` separate preflight commands (`omp usage`, `omp --help`, `codex --version`, `--dry-run`, `env`) while ignoring `#` comment lines.
  - When `require_exit_zero: true` is configured, **both** reviewer and non-reviewer checks validate shell structure **before** verdict evaluation: only a single unconditional command or pure top-level `&&` chain may achieve `E` (`COMMAND_VERIFIED`); complex multi-statement, pipeline, semicolon, subshell, heredoc, or `#`-comment shell commands conservatively degrade to `U` (`CONDITIONAL_SHELL_EXIT_UNVERIFIED`) rather than emulating shell options (`_update_shell_opts`).
  - `extract_review_verdict` accepts verdicts strictly from unanimous structured labels (`Verdict:`, `Final Verdict:`, `Outcome:`, `Result:`, JSON `"verdict"`/`"outcome"`) or exact standalone verdict lines without natural-language negation heuristics (`_NEGATED_PASS_RE` removed). Free-form prose with single-class words (e.g., `Not **APPROVED**`) degrades cleanly to `U` (`UNKNOWN / unstructured_verdict_output`), and conflicting verdict classes yield `AMBIGUOUS` (`U / AMBIGUOUS_VERDICT_OUTPUT`). Unsupported complex commands and free-prose outputs stay represented in denominator `A` (`U`), trading heuristic coverage for zero false-`PASS` determinism.
  - [example-native-md-checks.json](../examples/analytics/example-native-md-checks.json) anchors verification checks to actual test execution (`pytest`, `python3 -m unittest/pytest`, `swift test`, `xcodebuild ... test/test-without-building`) and excludes non-executing inspection/enumeration invocations (`--collect-only`, `-list`, `--list-tests`, `swift test list`, `-enumerate-tests`, etc.). Single-segment POSIX unquoting (`shlex.split`) is applied across command, exclusion, preflight, launcher, and disallow checks, and unparseable or ANSI-C quoted shell segments degrade conservatively to `U` (`CONDITIONAL_SHELL_EXIT_UNVERIFIED`).
  - Review records (`parse_review_records_markdown`) require strict contiguous JSON, legacy or `Review Routing V2.1.0 §5` fixed 5-line compound KV blocks (`Review`, `Run & Model`, `Outcome & Coverage`, `Rounds & Pools`, `Notes & Blockers` with `Tier/type`), or Markdown summary tables (`col1 | col2` with >=1 valid row). Outcomes require exact enum matching strictly on designated outcome fields (never notes/remarks), and incomplete V2.1.0 blocks, malformed/non-contiguous blocks, empty tables, or same-block conflicting outcomes fail closed (`CORRUPT_REVIEW_RECORD`) while legacy KV, JSON, and Markdown tables stay compatible.
- **Exclusive Epistemic Partition & Codex `0.178.0` Trace Compatibility:**
  - `summary.execution_breakdown` provides an exact partition of applicable (`A`) checks across six mutually exclusive buckets (`confirmed_pass_or_met`, `executed_but_failed_or_blocked`, `confirmed_omissions`, `approval_denied_not_executed`, `stale_coverage_needs_assessment`, `evidence_missing_or_unobservable`, summing strictly to `counts["A"] == E + M + U`).
  - `agc_core/trace_adapter.py` handles Codex `0.178.0` `compacted` / `ContextCompaction` checkpoints (`CHECKPOINT`), multi-turn `turn_aborted` termination (`completed` only when a later completed turn has no unpaired tool calls, else `incomplete`), `guardian` auto-review sidecars (`session_role_hint="auto_review_sidecar"`), `approval_denied` errors, and backfills pre-`session_meta` events to the resolved session ID.
- **Native MD + Skill Governance Mode:**
  - Checkpacks accept `governance_mode` (`"agc"` or `"native_md"`), while CLI `--governance-mode` and Python `analyze(..., governance_mode=...)` / `analyze_trace(..., governance_mode=...)` / `analyze_work_package(..., governance_mode=...)` accept `"auto"`, `"agc"`, or `"native_md"`. Reports surface the resolved mode as `declared["analytics_governance_mode"]`, keep `resolved["governance_mode"]` untouched, and suppress legacy `agc resolve` / `agc lockfile` protocol failures when `native_md` applies. See [examples/analytics/example-native-md-checks.json](../examples/analytics/example-native-md-checks.json).
- **Work-Package Multi-Session Aggregation (`analyze_work_package` & `--work-package`):**
  - Aggregates primary, subagent, and reviewer/guardian sidecar traces for a work package while keeping sidecar token attribution explicitly tracked in `token_usage_by_session` (`excluded_sidecar_sessions`) via trace-local scans rather than collapsing into primary harnesses, pre-slice dedup, or Layer A.
  - Enforces cross-session timestamp ordering (`timestamp_utc` required when comparing events from different `session_id`s, surfacing `"CROSS_SESSION_ORDERING_UNVERIFIABLE"` otherwise) and ingests normalized `review-routing §5` / JSON / Markdown `--review-record` files with `--target-revision` alignment and conflict checks.

---

## 10. Phase 2B Milestone B Additions (`P2B-ARCH-02` Single-Path Token Metering & Windowed Projection)

- **Single-Path Canonical Metering (`agc_core/token_metering.py`):** Consumes exclusively `agc_core/canonical_ir.py` (`normalize_trace_ir`) for all 4 native formats and legacy/synthetic dicts with zero dual-path branches.
- **Half-Open UTC Windows (`--window-start`, `--window-end`):** Validated tz-aware ISO-8601 bounds (`AgcBlockedError("INVALID_WINDOW_BOUNDARY")` on naive/malformed/`start >= end`) with half-open `[window_start, window_end)` membership so contiguous sub-windows over deduplicated per-call usage sum identically to the spanning window. Coherent workflow projection evaluates `turn_lifecycle[]` in UTC timestamp order, scrubs post-`window_end` or undated paired tool results (preventing late outputs from backfilling in-window `E`), removes raw trailing `GENERIC(DONE)` completion fallback on `agy_transcript`, isolates post-window truncation from earlier clean windows, and applies `failed > incomplete > unknown > completed` precedence.
- **Pre-Slice Dedup, Reset Provenance & Parent/Child Rules (`dedup_scope: "single_analysis_input"`):** Provider-scoped exact `source_sha256` dedup; keyed `(provider, raw_session_id, response_id)` dedup to earliest verifiable UTC timestamp (excluding all occurrences on usage/invalid/timestamp conflicts with `overlap_warnings`); unkeyed records never collapsed onto `None` (cross-trace same-session overlap excluded); cumulative-only monotonicity & epoch stitching requires strict `reset_proven is True` (ambiguous unkeyed equal-count repeats fail closed to `unknown`; cumulative-only and `terminal_summary` fail closed to `unknown` under any active window); proven parent/child replay (explicit lineage + identical usage/timestamp) is deducted once in WP provider meters while unproven cross-session `response_id` duplicates are excluded.
- **Provider WP Composition, `aggregate_reports` & Redact-on-Emit Parity:** Never sums tokens across providers or mixes per-call/cumulative/terminal numbers into one sum; propagates reconciled `cumulative_reference` onto single-primary-session WP provider meters, verbatim-mirrored single-provider `observed.token_usage`, and Markdown (`cumulative_ref`); `aggregate_reports` preserves full WP `token_usage_by_session`, `wp_token_meters`, uniform `windowed_terminal_status`, and half-open interval `overlap_warnings` (disjoint contiguous intervals do not warn); `--redact-paths` preserves exact analysis parity on canonical raw inputs and rejects pre-redacted `redacted: true` inputs fail-closed.
- **Historical Replay Status:** Sealed historical 21-rollout / 4-package replay (`<= 2026-12-19T03:50:00Z`) remains explicitly marked `unverified` in this milestone (verified strictly via offline synthetic and unit regression suites).


---

## 11. Phase 2B Arch Milestone D Additions (`P2B-ARCH-04`: Scoped Completion Evaluation / `P0-1`)

Building directly on the `P2B-ARCH-01` Canonical IR (`agc_core/canonical_ir.py`) and `P2B-ARCH-02` windowed single-path metering (`agc_core/token_metering.py`), `agc_core/scoped_eval.py` adds per-check scoped completion evaluation while keeping `analytics.py` and `review_eval.py` thin and preserving Python `>= 3.11` stdlib-only offline execution:

- **Strict Structured-Only Positive Disjoint Incomplete-Session Exemption:**
  - Single-session `analyze_trace` behavior and raw multi-session `observed.truncation_and_completeness.terminal_status` (`raw_terminal_status`) are preserved unchanged.
  - Multi-session `analyze_work_package` exempts an incomplete session from Layer B ONLY with positive proof that `malformed_lines == 0`, `truncated_records == 0`, zero truncated/pending/governance_cli/unknown/shell events, zero `has_unknown_file_change` or targetless writes, and >=1 structured file event with every canonical path strictly disjoint from the active worktree scope (never blanket-exempting `/tmp` or `/private/tmp`). Exempted sessions never provide `E` pass credit and never mask failures, later in-scope writes, or review conflicts.
  - Pending/incomplete/targetless writes prevent short-circuiting `requires_file_writes` checks to `NA / STAGE_NOT_REACHED` and degrade write-dependent verification to `U / INCOMPLETE_WRITE_OR_SCOPE_UNVERIFIABLE`.
- **Owner-Confirmed Static-Trace Conservative `U` Ceilings (Never Relaxed to False `E`):**
  1. **Missing `cwd` (`cwd=None`):** Any command lacking proven worktree scope (`eff_cwd is None`, including `codex_exec_json` or `agy_transcript` without `Cwd`/`cwd`/leading `cd`, even when no explicit anchor is passed) degrades conservatively to `U / WORKTREE_SCOPE_UNVERIFIED`. Explicit contradictory `ev.cwd` or `cd /other` always yields `U`.
  2. **External Pre-Reads Without `lib_dir`:** `review-models.yaml` pre-reads inside the active worktree or explicitly configured `lib_dir` / `roots["library"]` are valid (`E`); proven sibling-worktree pre-reads or configured-library mismatches are rejected (`M / MISSING_REQUIRED_PRE_READ` if no valid pre-read exists); single-session external pre-reads outside the active worktree when `lib_dir` / `roots["library"]` is NOT configured degrade conservatively to `U / PRE_READ_SCOPE_UNVERIFIED`.
  3. **Static Shell Boundary:** Detects literal redirections (`>`, `>>`, `>|`, `<>`, `&>`, `&>>`, `1>`, `2>`) and `tee` (ignoring fd duplications `2>&1`/`>&2`/`>&-` and `/dev/null`), respects `direct_argv` boundaries and strict 3-arg absolute-path Codex `-lc` transport unwrapping, catches post-test confirmed shell writes as `M / COMMAND_STALE_AFTER_WRITE`, degrades masked `; true` / pipeline `| tee` / same-segment `pytest >> file` / wrapper-only test invocations to `U`, and documents statically opaque non-shell mutators (`sed -i`, `./mutate.sh`, `python3 -c` file I/O) as outside static trace scope (no general shell interpreter).
- **Non-Short-Circuit Final Verification, Dual Review Correlation & Scoped Summary:**
  - Post-write verification orders all matching post-write candidates and evaluates the final candidate (never short-circuiting on an earlier pass before a later fail/pending/conditional/incomparable run).
  - Evaluated `opportunities` retain baseline Pass-1 + Pass-2 (`pre_pr <-> independent_review`) correlation while `raw_review_opps` conflict overlay uses `exact_stage_only=True`.
  - Reports emit `verification_scope_summary` in both JSON and Markdown (`raw_terminal_status`, `retained_terminal_status`, `exempted_incomplete_sessions`, `scoped_last_write`, `verification_checks`, prioritized `final_matching_verification`, and `incomplete_or_uncertain_write_refs`). Real `#304` sealed replay remains explicitly `unverified`.

---

## 12. Phase 2B Milestone E Additions (`P2B-P03-STD` / `v0.9`: Threat-Model-Scoped Reviewer Gate / `P0-3`)

`agc_core/reviewer_gate.py` provides a pure, stdlib-only leaf classifier (`0` internal `agc_core` imports) shared by Layer A (`agc_core/analytics.py`) and Layer B (`agc_core/review_eval.py`, `agc_core/scoped_eval.py`) for `reviewer_audit_match`, while leaving generic `command_match` untouched.

- **Owner-Approved Passive Threat Model (`2026-12-24`, Option 2):**
  - **In Scope (Honest-Agent Static Observability):**
    1. **Strict Direct Allowlist (`CATEGORY_DIRECT`, eligible for `E` ONLY when clean single segment):** Accepts only unwrapped direct invocations (`direct_argv`, exact 3-element `[sh|bash|zsh, -c|-lc, single_cmd]`, or a single POSIX `shlex.split`-parseable segment with optional leading `VAR=VAL` env assignments and standard POSIX `#` comments, with zero shell operators `&&`/`||`/`;`/`|`/`&`/`\n`, zero redirections `>`/`<`, zero expansions `$`/`` ` ``, zero subshells/grouping `(`/`)`/`{`/`}`, and zero `!` negation). Allowed direct reviewer families: `omp` (`--print`/`-p`), `agy` (`--agent <reviewer_profile>` + `-p`/`--prompt`, excluding `coder`/ordinary agents via exact token matching or rule `reviewer_profiles`), and `codex review` or profiled `codex exec --profile <reviewer_profile>` (never ordinary `codex exec -s/--sandbox read-only`).
    2. **Preflight Filtering (`CATEGORY_PREFLIGHT`):** `omp usage|models|config|--help|--version`, `agy usage|agents|models|config|--help|--version`, `codex --help|review --help|exec --help`, and pure `&&` preflight chains are filtered cleanly (`attempt=False`, `executed=False`).
    3. **Wrapper Separation (`CATEGORY_WRAPPER` -> `U / WRAPPER_REVIEWER_UNVERIFIED`, NEVER `E`):** Direct review scripts (`./run_review.sh`, `scripts/review.py`) and interpreters invoking a review script as first positional operand after simple zero-arg flags (`python3 scripts/review.py`, `bash run_review.sh`) degrade conservatively to `U / WRAPPER_REVIEWER_UNVERIFIED` (or `U / CONDITIONAL_SHELL_EXIT_UNVERIFIED` when launcher-wrapped/compound), while inline-code/value-option negative controls (`python3 -c 'print("PASS")' omp`, `bash -O review.sh`, `cat review.py`, `echo omp --print`) remain `non_reviewer`.
    4. **Conservative Fail-Closed `U` for Ordinary Compound / Redirection / Launcher / Malformed Reviewer Commands:** Ordinary compound, conditional, redirection, expansion, negated, background, launcher-wrapped (`timeout`, `env`, `time`, `nice`, `ionice`, `nohup`, `sudo`, `stdbuf`, `command`, `exec`, `builtin`), and unclosed-quote malformed reviewer commands never yield `E` and degrade to `U / CONDITIONAL_SHELL_EXIT_UNVERIFIED` (`executed=False`, `verdict_verified=False`; malformed keeps `attempt=False`).
    5. **Independent `disallow_command_regex` & Unified Precedence:** Matches `disallow_command_regex` across both `command` and `direct_argv` (including shell/launcher wrappers and compound commands), skipping only clean single-segment read-only non-executing utilities (`echo`, `printf`, `cat`, `head`, `tail`, `grep`, `wc`, `cut`, `uniq`, `tr`, `true`, `false`, `:`, `which`, `type`, `command -v`/`-V`, `rg` without `--pre`, `git log|status|rev-parse` without exec/config flags, `python3 -c ...` — never mutating utilities like `sort`, `git branch`, `git tag`), single-segment preflight, or single-segment `exclude_command_regex`. Precedence enforces `disallowed_observed` (`M / DISALLOWED_COMMAND_PATTERN`) first, guarantees `disallowed_unobserved` never yields `E` (`U / EXECUTION_RESULT_UNOBSERVED` unless a higher `M` fires), checks `shell_unverified` before `execution_unobserved`/`executed_failed`, and guards clean `PASS` against later, incomparable, or clock-regressed-session wrappers/malformed runs.
  - **Explicitly Out of Scope:** Adversarial shell obfuscation intended to evade static log inspection — ANSI-C/octal/hex/unicode/backslash-spliced executable names (`$'omp'`, `$'\157\155\160'`, `o\mp`, `co\dex`) and dynamic command-head/variable/glob/brace/Zsh `EQUALS`/IFS/alias/indirect `eval`/nested multi-shell obfuscation (`o$(:)mp`, `om?`, `o{m,x}p`, `zsh -c '=omp'`, `codex exec -s $(printf read-only)`, `python3 -c 'os.system(...)'`) — belongs to OS/sandbox/runtime `execve` interception layers, not passive post-hoc log parsing.
- **Layer A / Layer B Shared Parity & Redaction:** Layer A (`observed.reviewer_invocations`, `observed.reviewer_wrapper_invocations`, `observed.reviewer_denied_attempts`, merged and session-qualified in `_merge_wp_observed` with checkpack `reviewer_profiles` propagation) and Layer B (`evaluate_reviewer_audit_sequence` `review_facts` including `canonical_verdict_verified_rounds` and `verdict_verified_rounds`) share `assess_reviewer_event()`, and `--redact-paths` redacts all reviewer buckets while preserving E/M/U and token parity.
- **Historical Real-Log Disclosure:** The `56` historical real-log entries remain explicitly `unverified` in offline synthetic validation for `P2B-P03-STD` (`v0.9`).
