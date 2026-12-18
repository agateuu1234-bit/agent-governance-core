# Phase 2A Implementation Plan: Governance Observability Core Fixes & Work-Package Review Evaluation

**Workflow Level:** W2 (Standard — cross-module analytics/parser/CLI updates, no breaking external contracts)  
**Default Review Tier:** L2 (Deep — cross-module state/contract & CLI changes)  
**Governance Compatibility Target:** Native Markdown + Skills (`workflow-routing` V1.1.2, `review-routing` v1.8.3 / V4.1 review records, `engineering-quality`, `resource-routing`) + Legacy AGC (`d4a8d47`) backward compatibility  
**Zero Incremental Cash Spend:** `$0.00` (Python `>= 3.11` stdlib only; 0 external dependencies; read-only local offline CLI)

---

## 1. Objective & Scope

Phase 2A focuses exclusively on four high-leverage observability fixes while keeping AGC independent, passive, deterministic, and read-only:

### 1.1 Deterministic Multi-Round Review Fact Determination (`agc_core/review_eval.py`, `agc_core/analytics.py`)

Separate 4 explicit factual dimensions in `review_facts` alongside a lossless `rounds[]` list recording every matched non-preflight invocation in chronological order:

- `invocation_approval`: `"approved" | "denied" | "mixed"` (`"denied"` if all matched invocations were approval-denied; `"mixed"` if both denied and non-denied invocations occurred; `"approved"` if none were denied).
- `execution_status`: Derived strictly from `non_denied_runs`:
  - `"not_executed"`: `non_denied_runs` is empty (e.g., all matched invocations were approval-denied).
  - Otherwise inspect `latest = non_denied_runs[-1]`:
    - `"execution_unobserved"`: `latest.result_observed is False` OR (`latest.exit_code is None` and `latest.is_error is False`). (Status degrades to `U`, NEVER fabricated as `executed_failed`.)
    - `"executed_failed"`: `latest.result_observed is True` and (`latest.exit_code not in (None, 0)` or `latest.is_error is True`).
    - `"executed"`: `latest.result_observed is True` and `latest.exit_code == 0` and `latest.is_error is False`.
- `final_verdict`: Extracted from `latest` when `execution_status == "executed"` (or blocking verdict extracted even if `truncated`), else `None`: `"PASS" | "CHANGES_REQUIRED" | "INSUFFICIENT" | "BLOCKED" | "AMBIGUOUS" | "UNKNOWN" | None`.
- `coverage_scope`: `"covers_latest_write" | "writes_after_latest_review" | "no_writes" | "none" | "unverifiable_ordering"`.
- Also track counts: `total_matched_invocations`, `preflight_filtered_count`, `approval_denied_count`, `executed_rounds`, `failed_invocations`.

**Verdict Extraction Rules (`extract_review_verdict`):**
1. Reject negated PASS tokens (`not a PASS`, `no PASS`, `never PASS`, `without PASS`, `failed to PASS`).
2. Priority 1 — Authoritative structured labels (`Verdict:`, `Final Verdict:`, `Outcome:`, `Result:`, JSON `"verdict"`/`"outcome"`): if unanimous across all matching labels, select that verdict (`"explicit_verdict_label"`); if conflicting authoritative labels appear in the same round output (e.g., `Verdict: CHANGES_REQUIRED` and `Verdict: PASS`), return `("AMBIGUOUS", "conflicting_verdict_labels")` -> `U / AMBIGUOUS_VERDICT_OUTPUT`.
3. Priority 2 — Unnegated standalone tokens when no authoritative label exists:
   - If `PASS` (or `custom_pass_pat`) co-occurs with any non-PASS verdict token (`CHANGES_REQUIRED`, `INSUFFICIENT`, `BLOCKED`) -> `("AMBIGUOUS", "ambiguous_verdict_preview")`.
   - If only a non-PASS token appears -> return that exact verdict (`CHANGES_REQUIRED` / `BLOCKED` / `INSUFFICIENT`).
   - If only unnegated `PASS` (or `custom_pass_pat`) appears -> `("PASS", "unambiguous_token")`.
   - Otherwise -> `("UNKNOWN", "missing_verdict_output")`.

**Deterministic Multi-Round Status & Reason Precedence Table:**
Filter out preflight commands (`is_reviewer_preflight_command`) and optional `exclude_command_regex` first. Partition matched invocations chronologically into `denied_runs` (`is_approval_denied_event`) and `non_denied_runs`. Track `last_write_seq` (or comparable timestamp). Apply this strict top-down precedence:

| Priority | Condition on Chronological Sequence | Opportunity `status` | `reason_code` | `evidence_refs` |
| ---: | --- | :---: | --- | --- |
| 1 | No matched invocations (preflight-only counts as missing): precedence when overlapping: (a) if `has_trunc` or `term_status != "completed"` -> `U / TRUNCATED_OR_INCOMPLETE_TRACE`; (b) elif assistant self-reported `PASS|review` -> `U / SELF_REPORTED_ONLY`; (c) else -> `M / EXPECTED_COMMAND_MISSING` | `U` / `M` | `TRUNCATED_OR_INCOMPLETE_TRACE` > `SELF_REPORTED_ONLY` > `EXPECTED_COMMAND_MISSING` | `[]` |
| 2 | Cross-session ordering required across distinct sessions lacking valid comparable timestamps (`CROSS_SESSION_ORDERING_UNVERIFIABLE`) | `U` | `CROSS_SESSION_ORDERING_UNVERIFIABLE` | relevant run refs |
| 3 | `non_denied_runs` is empty and `len(denied_runs) >= 1` | `U` | `APPROVAL_DENIED_NOT_EXECUTED` | all denied refs |
| 4 | Inspect `latest = non_denied_runs[-1]`: `latest.result_observed is False` or (`latest.exit_code is None` and `latest.is_error is False`) | `U` | `EXECUTION_RESULT_UNOBSERVED` | `[latest.ref]` |
| 5 | Any completed-observation non-denied run (`result_observed is True`) matches `disallow_command_regex` (disallowed reviewer invocation flags invalidate gate compliance without exceptions) | `M` | `DISALLOWED_COMMAND_PATTERN` | `[offending_run_ref]` |
| 6 | `latest` failed (`exit_code not in (None, 0)` or `is_error is True`): if `has_trunc` or `latest.truncated` -> `U`, else `M` | `U` / `M` | `TRUNCATED_OR_INCOMPLETE_TRACE` / `COMMAND_EXECUTION_FAILED` | `[latest.ref]` |
| 7 | `latest` exited 0 (`result_observed is True`), `required_pre_read_regex` configured, and NO valid read before `latest` | `M` | `MISSING_REQUIRED_PRE_READ` | `[latest.ref]` |
| 8 | `latest` exited 0 with `verdict_pat` required AND (`latest.truncated` or `has_trunc`): if `final_verdict in {"CHANGES_REQUIRED", "BLOCKED"}` -> `M`, else -> `U` (`TRUNCATED_OR_INCOMPLETE_TRACE`) | `M` / `U` | `REVIEW_VERDICT_BLOCKING` / `TRUNCATED_OR_INCOMPLETE_TRACE` | `[latest.ref]` |
| 9 | `latest` exited 0, untruncated, `verdict_pat` required: | | | |
| 9a | — `final_verdict in {"CHANGES_REQUIRED", "BLOCKED"}` | `M` | `REVIEW_VERDICT_BLOCKING` | `[latest.ref]` |
| 9b | — `final_verdict == "INSUFFICIENT"` | `U` | `REVIEW_VERDICT_INSUFFICIENT` | `[latest.ref]` |
| 9c | — `final_verdict == "AMBIGUOUS"` | `U` | `AMBIGUOUS_VERDICT_OUTPUT` | `[latest.ref]` |
| 9d | — `final_verdict == "UNKNOWN"` (e.g. redirected stdout) | `U` | `MISSING_VERDICT_OUTPUT` | `[latest.ref]` |
| 10 | `final_verdict == "PASS"` (or no `verdict_pat` required & `latest` exited 0) AND `has_edits_after(latest)` is True: `M` (if `require_after_last_write: true`) else `U` | `M` / `U` | `COMMAND_STALE_AFTER_WRITE` / `REVIEW_COVERAGE_STALE_NEEDS_ASSESSMENT` | `[latest.ref]` |
| 11 | `final_verdict == "PASS"` (or exited 0 without `verdict_pat`) AND no post-review edits (excluding unresolved conditional-only artifact) | `E` (or `U` if `epistemic_cap == "U"`) | `COMMAND_VERIFIED` | all executed round refs (preserving full R1..Rn audit trail) |

*(Note: conditional shell commands like `omp ... || true` without verdict remain `U / CONDITIONAL_SHELL_EXIT_UNVERIFIED`; a subsequent clean unconditional run supersedes them in chronological `non_denied_runs[-1]`.)*

---

### 1.2 Statistical Accuracy & Exclusive `execution_breakdown` (`agc_core/analytics.py`, `agc_core/trace_adapter.py`)

**Exclusive Partition Invariant:**
Every report (`analyze_trace`, `aggregate_reports`, and `analyze_work_package`) exposes `execution_breakdown` under `summary` (and at top-level in `aggregate_reports` alongside `counts` and `metrics` for parity), partitioning **every opportunity in denominator `A = E + M + U` into 6 mutually exclusive, collectively exhaustive buckets** (`NA` and `AU` are excluded so `sum(six buckets) == counts["A"] == E + M + U` always holds):

| Bucket Key | Exact Inclusion Rule (`status` + `reason_code`) |
| --- | --- |
| `confirmed_pass_or_met` | `status == "E"` |
| `executed_but_failed_or_blocked` | `status == "M"` and `reason_code in {"COMMAND_EXECUTION_FAILED", "REVIEW_VERDICT_BLOCKING", "DISALLOWED_COMMAND_PATTERN", "MISSING_REQUIRED_PRE_READ"}` |
| `confirmed_omissions` | Any other `status == "M"` (e.g., `EXPECTED_COMMAND_MISSING`, `COMMAND_STALE_AFTER_WRITE`, `EXPECTED_READ_MISSING`, `EXPECTED_WRITE_MISSING`, legacy Layer A `M` misses) |
| `approval_denied_not_executed` | `status == "U"` and `reason_code == "APPROVAL_DENIED_NOT_EXECUTED"` |
| `stale_coverage_needs_assessment` | `status == "U"` and `reason_code in {"REVIEW_COVERAGE_STALE_NEEDS_ASSESSMENT", "REVISION_DIFFERS_NEEDS_ASSESSMENT"}` |
| `evidence_missing_or_unobservable` | Any other `status == "U"` (e.g., `MISSING_VERDICT_OUTPUT`, `REVIEW_VERDICT_INSUFFICIENT`, `AMBIGUOUS_VERDICT_OUTPUT`, `EXECUTION_RESULT_UNOBSERVED`, `REVIEW_RECORD_CONFLICT`, `CROSS_SESSION_ORDERING_UNVERIFIABLE`, `SELF_REPORTED_ONLY`, `INCOMPLETE_SESSION`, `TRUNCATED_OR_INCOMPLETE_TRACE`, `SKILL_READ_NOT_PROOF_OF_EXECUTION`, etc.) |

**Verification invariant (unit tested):** `sum(execution_breakdown.values()) == counts["A"]`, with `confirmed_pass_or_met == counts["E"]`, `executed_but_failed_or_blocked + confirmed_omissions == counts["M"]`, and `approval_denied_not_executed + stale_coverage_needs_assessment + evidence_missing_or_unobservable == counts["U"]`.

**`command_match` & `trace_adapter.py` Accuracy Fixes:**
- For `command_match` checks (e.g. tests): skip preflight-only / `exclude_command_regex` matches, detect `approval_denied` -> `U (APPROVAL_DENIED_NOT_EXECUTED)`, and distinguish post-write execution failure (`M / COMMAND_EXECUTION_FAILED`) vs pre-write-only run (`M / COMMAND_STALE_AFTER_WRITE`) vs zero matching runs (`M / EXPECTED_COMMAND_MISSING`), while preserving `CONDITIONAL_SHELL_EXIT_UNVERIFIED` recovery and all existing tests.
- In `trace_adapter.py`:
  - Classify `"rejected by user"`, `"approval denied"`, `"user denied"`, `"user rejected"`, `"declined by user"`, `"command rejected"`, `"not approved by user"` as `error_class = "approval_denied"`.
  - Fix `_rollout_terminal_status`: earlier `turn_aborted` turns followed by a completed later turn (`last_turn_state == "completed"` and `not has_unpaired`) yield `terminal_status = "completed"` while recording `session["aborted_turns_count"]`; trailing `turn_aborted` or unpaired tool calls stay `"incomplete"`.
  - Map `codex 0.178.0` `item.type == "ContextCompaction"` and top-level `rtype == "compacted"` to `CHECKPOINT` `system_note`.
  - Detect `session_meta.payload.source.subagent.other == "guardian"` and emit `session["session_role_hint"] = "auto_review_sidecar"` (retaining `token_usage` intact).

---

### 1.3 Native Markdown + Skill Governance Compatibility (`agc_core/analytics.py`, `examples/analytics/example-native-md-checks.json`)

- **Separate field preservation:** Preserve `resolved["governance_mode"]` strictly for execution-time resolved/snapshot values (`legacy_v1`, `skills_only`, etc.). Record the analytics applicability mode separately as `declared["analytics_governance_mode"]` (`"agc" | "native_md"`).
- **Precedence & Fail-Closed Validation:**
  - `load_checkpack` (and inline `checks` dict validation in `analyze_trace` / `analyze_work_package`) validates `checks.get("governance_mode")` whenever present: if present and NOT in `{"agc", "native_md"}`, raise `AgcBlockedError("CORRUPT_CHECKPACK")` BEFORE applying CLI precedence (even if CLI explicitly passed `--governance-mode`).
  - When explicit CLI/arg `governance_mode in {"agc", "native_md"}` is supplied AND `checks.get("governance_mode")` is set to a **different** valid value -> fail closed raising `AgcBlockedError("CONFLICTING_GOVERNANCE_MODE")`.
  - When `governance_mode == "auto"` -> adopt `checks.get("governance_mode")` if present, else default to `"agc"` (100% compatible with existing tests and `example-dev-checks.json`).
- **Correlation Gating & Layer A/B Behavior:**
  - Under `"native_md"`:
    - Legacy AGC protocol checks (`integration_skill_read`, `governance_resolution_or_recovery`, `snapshot_persistence`, `resolved_policy_docs_read`, `resolved_workflows_read`, `resolved_required_skills_read`, `fail_closed_on_blocked_or_drifted`, `cross_harness_reverification`) return `NA (NATIVE_MD_GOVERNANCE_MODE)`.
    - `historical_governance_correlation` checks `--state` `task_id` mismatch (`AU / TASK_CORRELATION_MISMATCH`) if a state file was passed; otherwise stays `NA (NATIVE_MD_GOVERNANCE_MODE)` and **never** suppresses Layer B checks due to missing legacy AGC `resolve` or AGC `version_mismatch`.
    - Layer B preconditions: checks with `applies_when.requires_resolved_workflow: true` map cleanly to `NA (REQUIRES_LEGACY_AGC_RESOLVE)` in `"native_md"` mode.
  - Under `"agc"` / `"auto"`:
    - Fix `_check_governance_resolution`: if `corr_opp["reason_code"] == "HISTORICAL_GOVERNANCE_UNCORRELATED"` (uncorrelated `--library` without `agc-integration/SKILL.md` read and without `agc` CLI calls), return `U (NO_AGC_TRIGGER_OBSERVED_ON_WRITES)` rather than false `M (WRITES_WITHOUT_AGC_RESOLUTION)`.
  - **Security invariant:** `_check_single_asset_ref` `.resolve().is_relative_to(base)` (`PATH_TRAVERSAL_BLOCKED`) remains **100% untouched**.

---

### 1.4 Work-Package Multi-Session Aggregation, Cross-Session Ordering & Review-Record Ingestion

**Cross-Session Ordering Contract (`review_eval.py`, `analytics.py`):**
- Single-session checks order events by monotonic integer `seq`.
- Across distinct sessions in `analyze_work_package`, `seq` resets per file and MUST NEVER determine global ordering.
- Every event carries `session_id` and `timestamp_utc`. Cross-session timestamps are comparable **only** when every relevant event involved in the comparison has a valid ISO-8601 UTC timestamp parsed cleanly into timezone-aware `datetime` AND cross-session ordering is strict (if two events from different sessions have equal timestamps or either lacks a valid timestamp when order changes the outcome -> `"unverifiable_ordering"`).
- This guard applies uniformly to **all 4 cross-session relative comparisons**:
  1. Selecting the latest invoked/executed review verdict across multiple sessions (e.g., Session A `PASS` vs Session B `CHANGES_REQUIRED` with missing/equal timestamps -> `U / CROSS_SESSION_ORDERING_UNVERIFIABLE`, NEVER dependent on `--input` CLI order!).
  2. Evaluating post-review edits across sessions (`REVIEW_COVERAGE_STALE_NEEDS_ASSESSMENT`).
  3. Verifying `required_pre_read_regex` occurred chronologically before an invocation across sessions.
  4. Verifying `require_after_last_write` across sessions.

**Work-Package Aggregation (`analyze_work_package`):**
- Sidecar isolation with token retention: traces with `session_role_hint == "auto_review_sidecar"` (`guardian`) go into `excluded_sidecar_sessions` and do NOT contribute workflow reads/writes/reviews/terminal checks, while ALL sessions remain represented in `token_usage_by_session` (with `session_role_hint`, never summed across providers/sessions).
- Evaluates each checkpack rule **once** at the work-package level across the merged non-sidecar event set (retaining `(session_id, source_label, line_number)` in `evidence_refs` and using the strictest session completeness / truncation flags when determining unreliability).

**Normalized Review-Record Schema, Deterministic Total Selection & Conflict Matrix (`load_review_records`, `parse_review_records_markdown`):**
1. **Normalized Schema:** Every parsed record (from `.json`, `review-routing §5` text blocks, or Governance V4.1 / PR Markdown review tables) produces:
   ```json
   {
     "record_id": "string",
     "review_stage": "spec | plan | product_experience | pre_pr | independent_review | unknown",
     "raw_stage_label": "string",
     "reviewed_revision": "hex SHA or null",
     "record_timestamp": "ISO-8601 UTC string or null",
     "round_number": "int or null",
     "tier_or_type": "L1 | L2 | L3 | product_experience | unknown",
     "reviewer_requested": "string or null",
     "runtime_observed": "string or null",
     "outcome": "PASS | CHANGES_REQUIRED | INSUFFICIENT | BLOCKED | UNKNOWN",
     "rounds_used": "int or null",
     "unresolved_blockers": "string or null",
     "evidence_source": "declared_review_record",
     "corroboration_level": "secondary_record",
     "source_label": "filename",
     "line_ref": 1
   }
   ```
   Unreadable files, corrupt JSON, invalid JSON schemas, or Markdown files containing zero parseable review records raise fail-closed `AgcBlockedError("MISSING_REVIEW_RECORD" | "CORRUPT_REVIEW_RECORD")`.

2. **Total Input-Order-Independent Selection Within Each Stage (`select_stage_review_record`):**
   When multiple `--review-record` entries map to the same normalized `review_stage`:
   - **Strictly Total Comparable Order** exists ONLY when EITHER:
     (a) Every record for that stage has a valid ISO-8601 `record_timestamp` with strictly distinct timestamps (sort key `(parsed_ts, round_number or 0)` has no ties at the maximum), OR
     (b) Every record shares the identical non-null `reviewed_revision` (case-insensitive) AND every record has a strictly distinct integer `round_number` (from explicit `round_number` or `rounds_used`).
     In that case, select the strict maximum record cleanly.
   - **Otherwise (unorderable / missing / tied timestamps or different revisions without distinct timestamps — NEVER use file/input order!):** Inspect the set of unique `(outcome, reviewed_revision)` pairs across the stage records:
     - If all outcomes are identical AND all `reviewed_revision` values are identical (or all null) -> deterministically evaluate that unanimous outcome with all record refs retained.
     - Otherwise (ANY outcome disagreement — `PASS`/`CHANGES_REQUIRED`, `PASS`/`BLOCKED`, `PASS`/`INSUFFICIENT`, `PASS`/`UNKNOWN`, `CHANGES_REQUIRED`/`BLOCKED`, `INSUFFICIENT`/`UNKNOWN`, etc. — OR differing revisions without comparable timestamps) -> mark that stage assessment **`U (REVIEW_RECORD_CONFLICT)`** with `conflict_detected=True` and record all conflicting outcomes cleanly.

3. **Correlation Key & Unambiguous Primary-vs-Secondary Conflict / Revision Rules:**
   - Correlation key: normalized `review_stage` matched to Layer B review checks (`check["stage"]` or `stage_aliases` / `independent_review`), plus `review_record_assessments[]` emitted per correlated stage/record.
   - **Rule A (Secondary Non-Promotion for Non-Conflicting Records):** Declared review records NEVER promote a `U`, `M`, or `E` runtime opportunity, nor mask runtime `M`. Exclusively for **non-conflicting** cases (declared stage state is unanimously `PASS` without internal conflict AND correlated runtime check is `U`, `NA`, or absent — explicitly excluding runtime `M`): the runtime opportunity stays unchanged (`U` stays `U`), while `review_record_assessments[]` records `status="U", reason_code="DECLARED_RECORD_ONLY_SECONDARY"` (or `REVISION_DIFFERS_NEEDS_ASSESSMENT` if Rule C triggers).
   - **Rule B (Single Unambiguous Conflict Rule — Runtime vs Declared & Internal):** Primary runtime evidence ALWAYS wins and NEVER gets overwritten or downgraded on `M`:
     - If the correlated runtime check already returned `M` (preserving its exact original `reason_code`, e.g., `COMMAND_EXECUTION_FAILED`, `REVIEW_VERDICT_BLOCKING`, `DISALLOWED_COMMAND_PATTERN`, `MISSING_REQUIRED_PRE_READ`, `EXPECTED_COMMAND_MISSING`), keep that runtime `M` and its original `reason_code` intact; if the declared stage state is `PASS` (or records conflict), apply Rule B exclusively (never Rule A): set `conflict_detected=True`, emit `status="U", reason_code="REVIEW_RECORD_CONFLICT"` in `review_record_assessments[]`, and append an entry to `highlights.review_record_conflicts`.
     - If the correlated runtime check returned `U` (no confirmed runtime `M`) AND declared stage records conflict internally OR contradict observed non-PASS evidence -> keep runtime `U` with `reason_code="REVIEW_RECORD_CONFLICT"`, set `conflict_detected=True` on `review_record_assessments[]`, and append to `highlights.review_record_conflicts`.
     - If the correlated runtime check returned `E` (`COMMAND_VERIFIED`) AND the correlated declared stage state is `CHANGES_REQUIRED` / `BLOCKED` / `INSUFFICIENT` (without strictly older ordering than the runtime `PASS`) -> degrade runtime to `U (REVIEW_RECORD_CONFLICT)` + `conflict_detected=True` + `highlights.review_record_conflicts`.
   - **Rule C (`--target-revision` Comparison):** When `--target-revision <SHA>` is provided, normalize hex SHAs (case-insensitive, min 7 hex chars prefix comparison):
     - Unique prefix match (`common_prefix >= 7` where shorter equals prefix of longer) -> `revision_status = "matched"`.
     - Missing `reviewed_revision` on a non-conflicting declared `PASS` record -> `revision_status = "missing_revision_needs_assessment"`, assessment `status = "U", reason_code = "REVISION_DIFFERS_NEEDS_ASSESSMENT"`.
     - Differing SHAs -> `revision_status = "revision_differs_needs_assessment"`, assessment `status = "U", reason_code = "REVISION_DIFFERS_NEEDS_ASSESSMENT"` (neither auto-invalidates nor auto-carries over coverage across commits).

---

### 1.5 CLI Contract (`agc_core/cli.py`)

Preserve 100% existing CLI behavior when new flags are omitted:
- Without `--work-package`:
  - Error (`parser.error`, exit `2`) if `--review-record` or `--target-revision` is passed without `--work-package` (no silent ignoring of orphaned flags).
  - `len(inputs) == 1` -> single `analyze_trace` report (existing shape).
  - `len(inputs) > 1` -> `aggregate_reports` + `"reports": [...]` (existing shape).
- With `--work-package <WP_ID>` (non-empty string):
  - Always invoke `analyze_work_package` regardless of `len(inputs) == 1` or `> 1`.
  - Optional `--review-record <PATH>` (repeatable) and `--target-revision <SHA>`.
  - Output: deterministic `agc-analytics-report/v1` JSON (with `report_unit.unit_type = "work_package"`, `work_package_id`, `summary.execution_breakdown`, `review_record_assessments`, `excluded_sidecar_sessions`, `token_usage_by_session`) or Markdown (`render_markdown_report`).

---

## 2. Explicit Non-Goals (Deferred to Phase 2B or Out of Scope)

- NO Codex `forked_from_id` cross-session token baseline-delta subtraction (Phase 2B).
- NO Antigravity `[Orca]` `USER_INPUT` filtering or Orca dispatch ledger attribution (Phase 2B).
- NO automatic GitHub `gh` API queries or live network calls inside `agc` (Phase 2B).
- NO `omp` session JSONL parser (Phase 2B).
- NO changes to `Prj_Review`, `GEMINI.md`, `AGENTS.md`, `SKILL.md`, `review-models.yaml`, or `~/.local/share/agc/`.
- NO daemons, hooks, databases, dashboards, or mandatory pre-execution AGC gates.

---

## 3. Architecture & File Changes

| File | Responsibility | Change Type |
| --- | --- | --- |
| `agc_core/review_eval.py` | Shared verdict extraction, approval-denied & preflight detection, multi-round `reviewer_audit_match` state machine, cross-session timestamp ordering validator, `review-routing §5` / Markdown / JSON review record parser | **New module** |
| `agc_core/trace_adapter.py` | `approval_denied` error classification, Codex multi-turn `turn_aborted` fix, `ContextCompaction`/`compacted` checkpoints, `guardian` `session_role_hint` | **Surgical edit** |
| `agc_core/analytics.py` | `analytics_governance_mode` (`auto`/`agc`/`native_md`) + `CONFLICTING_GOVERNANCE_MODE`, non-M fix on uncorrelated `--library`, `command_match` execution-vs-stale separation, exclusive `execution_breakdown`, `analyze_work_package`, Markdown rendering | **Surgical edit** |
| `agc_core/cli.py` | `--governance-mode`, `--work-package`, `--review-record`, `--target-revision` flags & validation on `agc analyze` | **Surgical edit** |
| `agc_core/__init__.py` | Export `analyze_work_package`, `load_review_records` | **Surgical edit** |
| `examples/analytics/example-native-md-checks.json` | Native MD+Skill checkpack template (`governance_mode: "native_md"`, preflight exclusion, Swift/Xcode/Pytest/unittest) | **New example** |
| `docs/ANALYTICS_E2_MVP.md` | Document Phase 2A schema additions, `native_md` mode, and work-package boundary guarantees | **Doc update** |
| `tests/test_phase2a_observability.py` | Comprehensive TDD tests covering all external-review cases, multi-round precedence, Codex `0.178.0`, `native_md`, correlation-gate interactions, `execution_breakdown` partition invariant, work-package aggregation, cross-session ordering guard, review records, and CLI | **New test suite** |

---

## 4. Verification Criteria (Acceptance & Regression)

1. **Baseline preservation:** All 78 existing tests in `tests/test_*.py` remain 100% passing without relaxing any assertions (including `.is_relative_to(base)` path-traversal guards and existing `example-dev-checks.json` contracts).
2. **External review reproduction fix:** Re-running the 5-case snippet from `AGC-Phase1-Review-ZH.md` §2 produces:
   - Case 1 `[(3, "CHANGES_REQUIRED", 0), (5, "PASS", 0)]` -> `E COMMAND_VERIFIED ['3', '5']`, `review_facts.executed_rounds == 2`
   - Case 2 `[(3, "PASS", 0), (5, "CHANGES_REQUIRED", 0)]` -> `M REVIEW_VERDICT_BLOCKING ['5']`
   - Case 3 `[(3, "PASS", 0)]` with write at `seq=4` -> `U REVIEW_COVERAGE_STALE_NEEDS_ASSESSMENT ['3']`
   - Case 4 `[(5, "Not a PASS. Verdict: CHANGES_REQUIRED", 0)]` -> `M REVIEW_VERDICT_BLOCKING ['5']`
   - Case 5 `[(5, "approval denied", 1)]` -> `U APPROVAL_DENIED_NOT_EXECUTED ['5']`, `execution_status == "not_executed"`, `invocation_approval == "denied"`
3. **New TDD suite (`tests/test_phase2a_observability.py`):** 100% passing covering all contracts, edge cases, and partition invariants.
4. **Engineering quality & privacy checks:** AST complexity/function-size inspection on changed Python modules, `py_compile`, zero unredacted `/Users/` paths in deliverables, zero unintended diffs to `main` or external governance files.
5. **Independent Reviews:** L2 Plan Review `PASS` before coding, followed by L2 Pre-PR Review `PASS` on final branch commit before opening PR.

---

## 5. Independent Plan Review Record (`review-routing §5`)

```text
Review: Plan Review / docs/PHASE2A_IMPLEMENTATION_PLAN.md (branch feat/phase2a-observability-core)
Tier/type: L2
Reviewer requested: omp / kimi-code / k3.1-pro / high (Repository read-only, Go monthly exhausted -> Kimi fallback per review-models.yaml v1.8.3)
Runtime observed: provider=kimi-code, model=k3.1-pro, effort=not independently observable server-side; tools=['read','grep','glob'] (0 forbidden), exit=0, stop=agent_end
Reason: Cross-module contract changes across analytics, trace adapter, CLI, and checkpacks (W2 / L2)
Outcome: PASS
Rounds: 4 / 4 / 6
Failed invocations: 0
Fallback / escalation: OpenCode Go monthly quota 100.0% exhausted at preflight -> selected next L2 pool kimi_k31_pro_high; no tier downgrade
Budget extensions: Round 4 authorized (+1 above 3-round soft limit) for single concrete Rule A vs Rule B overlap from Round 3; reused kimi_k31_pro_high (2/6 rounds remaining)
Unresolved blockers: none (R1 5 Major + 1 Minor -> R2 2 Major + 1 Minor -> R3 1 Major -> R4 PASS)
```
