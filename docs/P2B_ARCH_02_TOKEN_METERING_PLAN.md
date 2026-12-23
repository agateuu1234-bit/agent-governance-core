# P2B-ARCH-02 Implementation Plan: Single-Path Token Metering & Windowed Projection

- **Work Package:** `P2B-ARCH-02` (Phase 2B Architectural Milestone B)
- **Workflow Tier & Gates:** `W2 — Standard` | Gate 1: `P2B-ARCH-02-PLAN` (`L3`, before coding) | Gate 2: `P2B-ARCH-02-PREPR` (`L3`, whole-branch before handoff)
- **Base Commit:** `66810f00d07590e19acc57e2b307b0481d0f712a` (`feat/p2b-arch-01-canonical-ir`, verified `103/103` tests)
- **Feature Branch:** `feat/p2b-arch-02-token-metering` (independent local clone at `.scratch/worktrees/p2b-arch-02-token`)
- **Constraints:** Python `>= 3.11` stdlib-only, `0` new dependencies, passive offline CLI preserved, zero daemons/hooks, zero production or global-governance edits, zero access to private business logs or logs after `2026-12-19T03:50:00Z`. Sealed historical 21-rollout / 4-package replay remains explicitly marked `unverified`.

---

## 1. Architectural Goal, Module Ownership & Acyclic Dependency Graph

Eliminate dual-path token metering and window-slicing drift by building ONE pure, cohesive, low-complexity module **`agc_core/token_metering.py`** (target ~420–550 LOC, every function `CC <= 15`) consuming **EXCLUSIVELY** the Canonical IR (`agc_core/canonical_ir.py` -> `normalize_trace_ir()`). All 4 native trace formats (`agy_transcript`, `agy_stream_json`, `codex_rollout`, `codex_exec_json`) AND legacy/synthetic in-memory trace dicts normalize through `normalize_trace_ir()` FIRST so `token_metering.py` has **zero** modern-vs-legacy branches.

### Acyclic Module Dependency Graph (Strictly One-Way DAG)
```text
resolver.py            (base: AgcBlockedError)
   ▲
   ├── emit_redactor.py      (depends ONLY on resolver.py)
   └── canonical_ir.py       (depends ONLY on resolver.py)
          ▲
          ├── token_metering.py     (depends ONLY on resolver.py, canonical_ir.py)
          ├── trace_adapter.py      (depends on resolver.py, canonical_ir.py, emit_redactor.py, token_metering.py)
          ├── review_eval.py        (depends on resolver.py, canonical_ir.py, trace_adapter.py)
          ├── analytics.py          (depends on resolver.py, canonical_ir.py, token_metering.py, review_eval.py, trace_adapter.py)
          └── cli.py                (depends on analytics.py, trace_adapter.py, emit_redactor.py, resolver.py, ...)
```

### Module Ownership Boundaries
- **`agc_core/canonical_ir.py` (minimal surgical enhancement, ~35 LOC):**
  - Enforce strict boolean `reset_proven = (reset_proven is True)` in `build_token_record` and `build_lifecycle_event` (never `bool("false") -> True`).
  - Preserve optional `turn_id: str | None`, `inherited_from_session_id: str | None`, `covered_turn_count: int | None` (only set when adapting pre-summed legacy `session.token_usage` with `turns_with_usage > 1`), and explicit boolean `missing_response_id = (response_id is None)` on every `token_records[]` entry.
  - Losslessly adapt legacy in-memory `session.token_usage` (`status in {"observed", "partial"}`, `turns_total`, `turns_with_usage`, `checkpoint_turns_excluded`, `accounting`) into uniform `token_records[]` + `turn_lifecycle[]` while preserving strict idempotence (`normalize_trace_ir(normalize_trace_ir(x)) == normalize_trace_ir(x)`) and existing `test_canonical_ir_and_redactor.py` behavior when `turns_total` is omitted.
- **`agc_core/token_metering.py` (new pure module, ~420–550 LOC, `CC <= 15`/fn):**
  - Sole owner of:
    1. UTC half-open window validation (`parse_window_bounds`, `WindowBounds`).
    2. Coherent workflow window projection (`project_workflow_window`) with upfront `dated` vs `undated` partition, chronological UTC `turn_lifecycle[]` evaluation, late post-`window_end` tool-result scrubbing, and `failed > incomplete > unknown > completed` precedence.
    3. Pre-slice deduplication & conflict detection (`dedup_scope="single_analysis_input"`), keyed vs unkeyed rules, cumulative-only epoch stitching & reset provenance, and proven vs unproven parent/child replay handling.
    4. Uniform canonical turn coverage (`turns_total`, `turns_with_usage`, `coverage_ratio`) across single-session, multi-trace shared-session, and mixed-accounting WP groups.
    5. Sidecar isolation (trace-local scan for standalone sidecars vs primary-only WP composition), provider-scoped WP composition (never summing across providers or mixing per-call/cumulative/terminal numbers), `cumulative_reference` propagation, and `aggregate_reports` half-open interval overlap detection.
- **`agc_core/trace_adapter.py` (thin delegation + LOC reduction):**
  - Delete legacy duplicate accumulators (`_init_token_usage_acc`, `_accumulate_token_usage`, `_finalize_token_usage`, `_extract_codex_usage_dict`, `_finalize_codex_rollout_token_usage`) and delegate `session.token_usage` computation in `load_trace` to `token_metering.meter_trace`.
  - Add optional `window_start: str | None = None`, `window_end: str | None = None`, `slice_workflow: bool = False` to `load_trace(...)` (defaulting to `None`/`False`).
  - Remove raw trailing `GENERIC(DONE)` completion fallback from `_infer_transcript_terminal_status` (`R8 M3`: requires closing non-error `PLANNER_RESPONSE` with zero `tool_calls`, never satisfied by a trailing `GENERIC` or tool-call turn).
  - Propagate `turn_id` (`pl.turn_id or current_turn_id`) and optional `inherited_from_session_id` onto `codex_rollout` / `codex_exec_json` `token_records[]` entries.
- **`agc_core/analytics.py` (thin delegation, net zero/minimal LOC growth):**
  - Add optional `window_start: str | None = None`, `window_end: str | None = None`, `slice_workflow: bool | None = None` (default `True` whenever either window bound is set, else `False`) to `analyze_trace` and `analyze_work_package`.
  - Delegate token metering, workflow window projection, WP provider composition, and `aggregate_reports` window/overlap synthesis to `token_metering.py`.
  - Update `_normalize_token_usage` to preserve `observed`, `partial`, `unknown`, `accounting`, `source`, `scope`, `dedup_scope`, `window_start`, `window_end`, `reasoning_output_tokens`, `reasons`, `overlap_warnings`, and `cumulative_reference`.
  - Update `aggregate_reports` and `render_markdown_report` / `_format_token_usage_line` for full JSON + Markdown parity.
- **`agc_core/cli.py` (thin flag wiring):**
  - Add `--window-start` and `--window-end` (default `None`) to `agc analyze`, forwarding them to `analyze_trace` / `analyze_work_package` while keeping `load_trace(..., redact_paths=False)` canonical-internal and calling `redact_payload(payload)` once before JSON/Markdown emit (`PR20 §4`).
- **`agc_core/__init__.py` & `docs/ANALYTICS_E2_MVP.md`:**
  - Export public `token_metering` primitives (`WindowBounds`, `parse_window_bounds`, `meter_trace`, `meter_work_package`, `project_workflow_window`, `detect_report_window_overlaps`).
  - Update `docs/ANALYTICS_E2_MVP.md` concisely for the new metering/window semantics, keeping sealed historical replay explicitly marked `unverified`.

---

## 2. Core Contracts & Invariants

### 2.1 Half-Open UTC Windows & Boundary Validation (`PR20 §2`, `R8 M3`)
- `parse_window_bounds(window_start, window_end) -> WindowBounds`:
  - Both `None` -> `WindowBounds(active=False, start_iso=None, end_iso=None, start_dt=None, end_dt=None)`.
  - Either non-`None`: must be a non-empty `str` parseable as timezone-aware ISO-8601 (`Z` or explicit offset, converted to UTC). Naive timestamps, malformed strings, non-strings, or `start_dt >= end_dt` raise `AgcBlockedError("INVALID_WINDOW_BOUNDARY", ...)`.
- **Half-open membership `[window_start, window_end)`:**
  - `dt >= start_dt` (when `start_dt is not None`) AND `dt < end_dt` (when `end_dt is not None`).
  - **5-Window Additivity Invariant:** For any `t0 < t1 < t2 < t3 < t4 < t5`, five contiguous windows `[t0,t1)`, `[t1,t2)`, `[t2,t3)`, `[t3,t4)`, `[t4,t5)` over deduplicated per-call usage MUST sum identically to `[t0, t5)`.
- **Coherent `slice_workflow=True` Projection (`project_workflow_window`):**
  1. Partition `events[]` into `dated_events` (`timestamp_status == "observed"`) vs `undated_events`, and `turn_lifecycle[]` into `dated_lc` vs `undated_lc` upfront.
  2. When `bounds.active` and `slice_workflow=True`:
     - Retain ONLY `dated_events` whose call timestamp `dt` is in `[window_start, window_end)`.
     - **Late/Unverifiable Tool Result Scrubbing:** For every retained tool/governance event (`event_type in {"tool_call", "governance_cli"}`) with `result_observed=True` when `bounds.end_dt is not None`: if `result_timestamp_utc` is missing/invalid OR `parse_utc(result_timestamp_utc) >= bounds.end_dt`, scrub the late result completely (`result_observed=False`, `truncated=True`, `result_timestamp_utc=None`, `exit_code=None`, `is_error=False`, `error_class="none"`, `agc_payload=None`, `agc_payload_truncated=False`, `command_output_preview=None`). Because `P2B-ARCH-01` propagates `result_timestamp_utc` to fallback `apply_patch` and derived `read_file` events, late post-`window_end` outputs cannot backfill in-window `E` or leak post-window errors/reads.
  3. **Chronological Lifecycle Evaluation:** Sort all `dated_lc` entries with `dt < end_dt` (or all `dated_lc` if `end_dt is None`) by `(utc_dt, index)` — NEVER raw file line order. Evaluate state transitions strictly in UTC timestamp order:
     - `turn_failed` -> `failed`.
     - `stream_result`: `status.upper() in {"ERROR", "FAILED"}` -> `failed`; `status.upper() == "SUCCESS"` -> `completed` (unless open/unpaired tools remain); else `unknown`.
     - `turn_started` -> opens turn (`incomplete`); `turn_aborted` -> `incomplete` (unless a later timestamped turn completes cleanly with no unpaired tools); `turn_completed` -> closes matching turn (`completed` when no other open turns/unpaired tools remain).
     - `agy_transcript` (`R8 M3`): `planner_tool_call` opens active turn (`incomplete`, clears `planner_done`); `tool_result` (`GENERIC`) NEVER establishes `completed` AND clears any earlier `planner_done`; `planner_done` establishes `completed` ONLY when `status` is non-error (`(status or "").upper() not in {"ERROR", "FAILED"}`), else `failed`.
     - When `bounds.active`, any retained in-window unpaired tool (`result_observed=False`) forces `incomplete`; any `undated_events` or `undated_lc` prevents `completed` (degrading to `unknown` unless `failed` or `incomplete` already applies).
     - **Explicit Precedence:** `failed` > `incomplete` > `unknown` > `completed` (both single-session and WP multi-session aggregation).
  4. Emit `workflow_event_window` metadata on reports (`active`, `window_start`, `window_end`, `boundary_semantics="half_open_utc"`, `slice_workflow`, `events_in_window`, `events_excluded_out_of_window`, `events_excluded_undated`, `late_results_scrubbed`, `windowed_terminal_status`).

### 2.2 Pre-Slice Dedup, Conflict, Reset Provenance & Parent/Child Rules (`PR20 §3`, `P0-2`)
- **Single-Analysis-Input Dedup (`dedup_scope="single_analysis_input"`), Scoped by `provider` (`harness`):**
  1. **Exact `source_sha256` Dedup:** Within primary traces of a provider, duplicate `(provider, raw_session_id, source_sha256)` inputs collapse to the first copy for WP metering (recording `overlap_warnings: ["duplicate_source_sha256_deduplicated:<sha16>"]` while retaining raw per-input rows in `token_usage_by_session`).
  2. **Authoritative Per-Call Stream:** `record_kind == "per_call_usage"` with `is_checkpoint == False` and `source_type != "token_count.last_token_usage"` (excluding Codex `token_count.last_token_usage` heartbeat echoes so `codex_rollout` never double-counts `token_usage_record.usage` + repeated `token_count` heartbeats).
  3. **Checkpoints (`is_checkpoint == True`):** Never summed; counted in `checkpoint_turns_excluded` (under active window, only checkpoints with valid observed timestamp inside `[window_start, window_end)` are counted).
  4. **Keyed Per-Call Dedup `(provider, raw_session_id, response_id)` (pre-slice across full input):**
     - If ANY occurrence has `usage_valid == False` OR distinct usage tuples `(input, output, cache_read, reasoning, total)` `> 1` -> **CONFLICT**: exclude ALL occurrences + `overlap_warnings` + reason (`invalid_usage_payload` / `conflicting_response_id_usage`).
     - Under active window: if ANY occurrence has `timestamp_status != "observed"` -> **CONFLICT**: exclude ALL occurrences + `overlap_warnings` + reason `conflicting_or_missing_duplicate_timestamp`.
     - Otherwise (all occurrences valid with identical usage, and if active window all observed timestamps): collapse to ONE canonical record attributed to the **earliest valid UTC timestamp** (`min(dt)`). Thus a response logged at `10:01` and re-logged at `10:02` is attributed strictly to `10:01`: counted once in `[10:00, 10:02)` and `[10:00, 10:03)`, and `0` times in `[10:02, 10:03)` (`PR20 §3`).
  5. **Unkeyed Per-Call (`response_id is None`):**
     - NEVER collapsed onto key `None`.
     - Cross-trace same-session overlap: if `>= 2` distinct-SHA traces share `(provider, raw_session_id)` and `>= 2` of them contain authoritative unkeyed `per_call_usage` records -> exclude ALL unkeyed records for that `(provider, raw_session_id)` + `overlap_warnings` + reason `unkeyed_cross_trace_same_session_overlap`.
     - Within a single trace: each unkeyed record is evaluated independently; invalid usage or missing/invalid timestamp under an active window excludes that record and degrades status with explicit reason.
  6. **Cumulative-Only Monotonicity, Epoch Stitching & Reset Provenance:**
     - Per `(provider, raw_session_id)`: prefer `cumulative_thread` if any `cumulative_thread` record exists (valid or invalid), else `cumulative_token_count`.
     - Across `>= 2` distinct-SHA traces sharing `(provider, raw_session_id)`: sort strictly by `(utc_dt, trace_idx, record_index)` if ALL cumulative records have observed timestamps; if ANY lacks an observed timestamp -> fail closed to `unknown` (`unorderable_cross_trace_cumulative_snapshots`).
     - Any invalid cumulative record (`usage_valid == False`, including explicit `null`) -> fail closed to `unknown` (`invalid_cumulative_usage_payload`).
     - Walk ordered valid snapshots `(prev -> curr)`:
       - Keyed duplicate (`curr.response_id == prev.response_id` non-`None`): identical usage -> skip (never start new epoch even if `reset_proven is True`); mismatched usage -> fail closed `unknown` (`conflicting_cumulative_response_id`).
       - Drop on any comparable field (`curr < prev`): requires `curr.reset_proven is True` -> close previous epoch (`prev`) and start new epoch (`curr`), summing epoch totals (`2000 -> 400` => `2400`). Without `reset_proven is True` -> fail closed `unknown` (`unproven_counter_reset`).
       - Equal counts (`curr == prev`) with `curr.reset_proven is True`: if either `response_id` is `None` -> fail closed `unknown` (`ambiguous_cumulative_reset_repeat`); if both have distinct non-`None` `response_id`s -> close previous epoch and start new epoch.
       - Equal counts with `reset_proven is not True` -> benign heartbeat duplicate (skip).
       - Monotonic non-drop continuation (`curr >= prev`) -> advance `prev = curr` in current epoch.
     - **Active Window Guard:** Cumulative-only sessions AND `terminal_summary` (`agy_stream_json` `result.usage` / legacy `terminal_result_summary`) under ANY active window MUST return `status="unknown"`, `None` counts, and explicit reason (`cumulative_only_unsliceable_under_window` / `terminal_summary_unsliceable_under_window`).
  7. **Proven vs Unproven Parent/Child Replay Across Distinct `raw_session_id`s (WP Provider Scope):**
     - Group keyed per-call records by `(provider, response_id)` across distinct `raw_session_id`s (INCLUDING invalid occurrences before skipping them, so a child's invalid `usage: null` with parent's `response_id` blocks counting the parent's matching `response_id`!).
     - **Proven inheritance replay** requires ALL of:
       (a) every occurrence is `usage_valid == True` with identical usage counts;
       (b) every occurrence has identical observed UTC timestamp (or both missing when unwindowed);
       (c) no session in the group had a within-session conflict on this `response_id`;
       (d) explicit acyclic lineage connecting every non-root session to a unique root session via `session.parent_session_id`, `session.forked_from_id`, or record-level `inherited_from_session_id`.
       -> Keep the ancestor's single canonical record once in the WP provider meter (raw per-session rows in `token_usage_by_session` remain untouched).
     - **Unproven cross-session duplicate `response_id`** (any condition above fails) -> exclude ALL occurrences of `(provider, response_id)` from the WP provider meter + degrade to `partial`/`unknown` + `overlap_warnings` + reason `unproven_cross_session_response_id_overlap`.
  8. **Strict Subset & All-or-None Optional-Field Algebra:**
     - `cache_read_tokens <= input_tokens` and `reasoning_output_tokens <= output_tokens` (enforced by `canonical_ir.validate_usage_fields`, never double-added).
     - For `N >= 1` included valid records/epochs/summaries: each count field (`input_tokens`, `output_tokens`, `cache_read_tokens`, `reasoning_output_tokens`) is numeric ONLY when EVERY included item supplies a valid non-`None` int, else `None`.

### 2.3 Single-Path Unified Turn Coverage (`turns_total`, `turns_with_usage`, `coverage_ratio`)
- Canonical turn key per item: `tid:<turn_id>` if `turn_id` is non-empty, else `idx:<turn_index>` if `turn_index is not None`, else synthetic `lc:<trace_idx>:<idx>` (namespaced globally as `(raw_session_id, key)`).
- `expected_turns` (denominator `turns_total`): union of namespaced turn keys across ALL turn-level `turn_lifecycle[]` entries (`turn_started`, `turn_completed`, `turn_aborted`, `turn_failed`, `planner_tool_call`, `planner_done`, `stream_result`, where `stream_result(turn_index=N)` expands `idx:1..idx:N` or `idx:1` when `None`), filtered to `[window_start, window_end)` when `bounds.active` — **explicitly counting started/unfinished in-window turns (`turn_started`, `planner_tool_call`)** AND **deduplicating shared `(raw_session_id, turn_key)` across distinct-SHA traces**.
- `covered_turns` (numerator `turns_with_usage`): union of namespaced turn keys across included valid records (with `covered_turn_count` expansion only when `canonical_ir` adapted a pre-summed legacy dict), capped/intersected cleanly with `expected_turns |= covered_turns` so `turns_with_usage <= turns_total` and multiple calls inside Turn 1 count as `1` covered turn (never masking an uninstrumented Turn 2!).
- **Mixed-Accounting WP Parity:** Every primary session in a provider group (`per_call`, `terminal_summary`, `cumulative_only`, `unknown`) contributes its canonical turn keys to the provider group's `expected_turns` uniformly through the exact same function — whether modern (`token_records` present) or legacy (`token_records` absent, adapted by `normalize_trace_ir()`).
- When `turns_with_usage < turns_total` (with `turns_with_usage > 0`) -> status degrades to `"partial"` with reason `"partial_per_call_turn_coverage"`. When `bounds.active` and any turn-level `turn_lifecycle` entry is undated -> degrades with `"undated_turn_lifecycle_under_window"`.

### 2.4 Sidecar Isolation, WP Provider Composition, `aggregate_reports` & Markdown Parity
- **Sidecar Isolation:** Standalone `analyze_trace` / `meter_trace` on an `auto_review_sidecar` trace runs a trace-local scan. `analyze_work_package` / `meter_work_package` meters each `auto_review_sidecar` trace strictly trace-locally (emitting its row in `token_usage_by_session` and listing its `eff_sid` in `excluded_sidecar_sessions`) and excludes all sidecars from primary pre-slice dedup and provider WP composition.
- **Provider WP Composition (`observed.token_usage_deduplicated_by_provider`):**
  - Strictly partitioned by `provider` (`harness`); NEVER sums tokens across providers or mixes per-call/cumulative/terminal numbers into one sum.
  - Propagates reconciled `cumulative_reference` onto single-primary-session (`len(unique_primary_raw_sids) == 1`) WP provider meters, verbatim-mirrored single-provider `observed.token_usage`, and WP Markdown (`cumulative_ref`).
  - Single-provider WP mirrors `by_provider[only_provider]` verbatim onto `observed.token_usage` (preserving exact `accounting`, `status`, `reasons`, `overlap_warnings`, `cumulative_reference`); multi-provider WP keeps `observed.token_usage` as `status="unknown"` (`reasons=["multiple_providers_not_summed"]`).
  - Zero-per-call provider groups: homogeneous/partial `terminal_summary` sums valid summaries (degrading to `partial` with propagated reasons/warnings when mixed with uninstrumented/invalid sessions, or `unknown` under active window); `cumulative_only` preserves reconciled single-session or multi-session cumulative totals when unwindowed (`unknown` under active window); mixing `terminal_summary` + `cumulative_only` fails closed to `unknown` (`incompatible_non_per_call_accounting_sources`).
- **`aggregate_reports` & Markdown Parity:**
  - Preserves full `token_usage_by_session` rows from WP reports (including `raw_session_id`, `source_sha256`, `session_role_hint`, `token_usage`), preserves `wp_token_meters`, preserves `per_report_windows` and uniform `workflow_event_window` (with `windowed_terminal_status` computed via `failed > incomplete > unknown > completed`), and emits half-open interval `overlap_warnings` (`(e1 is None or s2 is None or s2 < e1) and (e2 is None or s1 is None or s1 < e2)`, so contiguous `[t0,t1)` + `[t1,t2)` do NOT warn).
  - `render_markdown_report` renders `observed`, `partial`, and `unknown` with `input`, `output`, `cache_read`, `reasoning`, `coverage`, `accounting`, `reasons`, `overlap_warnings`, `cumulative_ref`, `wp_token_meters`, and `workflow_event_window` (including `windowed_terminal_status`).

---

## 3. File Plan & Execution Order

| Step | File | Action | Notes / Target Size |
|---|---|---|---|
| 1 | `agc_core/canonical_ir.py` | Edit (surgical ~35 LOC) | Strict `reset_proven is True`; preserve `turn_id`, `inherited_from_session_id`, `missing_response_id`, `covered_turn_count`; lossless legacy `turns_total`/`checkpoint_turns_excluded` adaptation preserving idempotence |
| 2 | `agc_core/token_metering.py` | Create (~420–550 LOC, `CC <= 15`) | Single-path pure metering & coherent workflow window engine consuming exclusively `canonical_ir` |
| 3 | `agc_core/trace_adapter.py` | Edit (thin wiring, net LOC reduction) | Remove legacy `_finalize_token_usage` / `_finalize_codex_rollout_token_usage`; add optional `window_start`/`window_end`/`slice_workflow` on `load_trace` delegating to `token_metering.meter_trace`; remove raw trailing `GENERIC(DONE)` fallback (`R8 M3`); attach `turn_id` + `inherited_from_session_id` |
| 4 | `agc_core/analytics.py` | Edit (thin delegation) | Add `window_start`/`window_end`/`slice_workflow` on `analyze_trace`/`analyze_work_package`; delegate metering/windowing/overlap to `token_metering.py`; upgrade `_normalize_token_usage`, `aggregate_reports`, and `render_markdown_report` |
| 5 | `agc_core/cli.py` | Edit (thin wiring) | Add `--window-start` / `--window-end` to `agc analyze`, preserving `PR20 §4` canonical-internal + redact-on-emit parity |
| 6 | `agc_core/__init__.py` | Edit (exports) | Export public `token_metering` functions |
| 7 | `docs/ANALYTICS_E2_MVP.md` | Edit (concise update) | Document P2B-ARCH-02 token metering, half-open UTC windows, dedup/reset/inheritance rules, and explicit `unverified` status for sealed historical replay |
| 8 | `tests/test_trace_adapter.py` | Edit (4 contract-aligned fixture updates) | Update only the 4 legacy assertions explicitly superseded by P0-2/`R8 M3`: (1) `:95` add closing `PLANNER_RESPONSE` for removed `GENERIC(DONE)` fallback; (2) `:366` fix invalid `cache_read_tokens=900 > input_tokens=250` to valid subset + updated meter schema keys; (3) `:463` `1/2` partial turn coverage asserts `status="partial"` + `reasons`; (4) `:762` dual per-call+cumulative rollout asserts per-call primary + `cumulative_reference` |
| 9 | `tests/test_token_metering.py` | Create | Comprehensive unit & CLI test suite covering every invariant below |

---

## 4. Verification Matrix

1. **Comprehensive New Suite (`tests/test_token_metering.py`):**
   - **Window Validation & Half-Open Bounds:** Naive/malformed/`start >= end` raise `AgcBlockedError("INVALID_WINDOW_BOUNDARY")`; 5 contiguous windows `[t0,t1)..[t4,t5)` over deduplicated per-call usage (including duplicates straddling boundaries) sum identically to `[t0, t5)`; empty/dedup-only sub-window returns `unknown` (`no_in_window_token_records`, never double-counting).
   - **Coherent Workflow Cutoff (`PR20 §2`, `R8 M3`):** `10:05`, `10:07`, `10:08` cutoff reproducer; late post-`window_end` tool results (including fallback `apply_patch` and derived `read_file` commands) scrubbed cleanly (`result_observed=False`, `exit_code=None`, `is_error=False`); missing `result_timestamp_utc` under active `window_end` fails closed; out-of-file-order `turn_lifecycle[]` evaluated in UTC timestamp order; `agy_transcript` trailing `GENERIC(DONE)` (alone or after earlier `planner_done`) never reports `completed`; `failed > incomplete > unknown > completed` precedence in single-session and WP.
   - **Pre-Slice Dedup, Conflict, Reset & Inheritance (`PR20 §3`, `P0-2`):** Exact `source_sha256` dedup; keyed `(provider, raw_session_id, response_id)` identical replay (`10:01` + `10:02`), usage mismatch, invalid occurrence, and valid+missing/invalid timestamp conflict under active window; cross-provider isolation when two harnesses share `raw_session_id`; unkeyed single-trace preservation vs cross-trace same-session exclusion; non-boolean `"reset_proven": "false"` rejected; `2000 -> 400 (reset_proven=True)` stitches to `2400`, `2000 -> 400 (reset_proven=False)` -> `unknown`, keyed duplicate post-reset dedups to `2400`, unkeyed equal-count repeat post-reset -> `unknown` (`ambiguous_cumulative_reset_repeat`), cross-trace cumulative chronological ordering vs missing timestamp fail-closed; cumulative-only and `terminal_summary` under active window -> `unknown`; proven parent/child replay (session lineage AND record-only `inherited_from_session_id`) deducted once vs unproven/conflicted/invalid-child cross-session `response_id` excluded; strict subset (`cache_read > input`, `reasoning > output`) rejection & all-or-None optional-field algebra (including mixed present/absent `reasoning_output_tokens`).
   - **Single-Path Unified Coverage & Mixed-Accounting WP:** Started/unfinished in-window `task_started(t2)` degrades to `partial` (`1/2`); multi-call Turn 1 cannot mask uninstrumented Turn 2 (`1/2`, not `2/2`); shared-session distinct-SHA WP turn dedup (`(raw_sid, tid:t1)`); mixed `per_call` + `terminal_summary` / `cumulative_only` / `unknown` WP produces **identical** `turns_with_usage` / `turns_total` / `coverage_ratio` whether non-per-call trace is modern (`token_records` present) or legacy shallow copy (`token_records` absent); valid 1-turn window subset of multi-turn trace stays `observed`.
   - **Sidecar Isolation, `cumulative_reference`, `aggregate_reports`, CLI & `--redact-paths` (`PR20 §4`):** Standalone `auto_review_sidecar` trace meters locally; WP isolates sidecars from primary dedup/composition; single-primary-session WP propagates `cumulative_reference` onto `observed.token_usage_deduplicated_by_provider`, mirrored `observed.token_usage`, and Markdown (`cumulative_ref`); `aggregate_reports` preserves full WP `token_usage_by_session`, `wp_token_meters`, uniform `windowed_terminal_status` in JSON & Markdown, and half-open interval overlap warnings (contiguous `[t0,t1)` + `[t1,t2)` emit `0` warnings; overlapping/unbounded emit warnings); CLI `agc analyze --window-start/--window-end --redact-paths` maintains exact `PR20 §4` parity (JSON & Markdown) with zero home leaks and fails closed on `redacted: true` inputs.
2. **Full Isolated Regression Suite:** Complete unittest suite (`env -u AGC_HOME -u CODEX_HOME`, isolated temp `HOME`/`TMPDIR`), including narrow-loopback `test_studio.py` + `test_governance_neutral.py` — `0` failures, `0` skips.
3. **Static, Privacy & Engineering Quality Checks:**
   - `python3 -m py_compile` across all `agc_core/*.py` and `tests/*.py`.
   - Scoped privacy scan: `0` matches for active operator `HOME` across all tracked repo files and emitted `--redact-paths` outputs; `0` literal `/Users/` or `/home/` strings in modified/added `agc_core/*.py` outside `emit_redactor.py`.
   - AST Cyclomatic Complexity & LOC delta audit vs base `66810f00d07590e19acc57e2b307b0481d0f712a` verifying `token_metering.py` stays cohesive (~420–550 LOC, `CC <= 15`/fn) and `analytics.py`/`trace_adapter.py` do not bloat.
