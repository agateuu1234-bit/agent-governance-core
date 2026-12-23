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
- **`agc_core/canonical_ir.py` (minimal surgical enhancement, ~65 LOC):**
  - Enforce strict boolean `reset_proven = (reset_proven is True)` in `build_token_record` and `build_lifecycle_event` (never `bool("false") -> True`).
  - Preserve optional `turn_id: str | None`, `inherited_from_session_id: str | None`, `covered_turn_keys: list[str] | None` (set ONLY when adapting a multi-turn pre-summed legacy `session.token_usage` with `turns_with_usage > 1`), and explicit boolean `missing_response_id = (response_id is None)` on every `token_records[]` entry.
  - **Shared Logical-Turn Alias Canonicalizer (`build_turn_alias_map` / `canonical_turn_key`):**
    - Export `build_turn_alias_map(turn_lifecycle, token_records) -> dict[int, str]` and `canonical_turn_key(item, idx_to_tid) -> str | None` in `canonical_ir.py` so **both** `_adapt_legacy_token_records` and `token_metering.py` resolve aliases through ONE single function.
    - Whenever any row in `turn_lifecycle` or `token_records` carries BOTH a non-empty `turn_id` and an int `turn_index`, collect `idx -> set[turn_id]`; keep every unambiguous mapping (`len(tids) == 1`) in `idx_to_tid[turn_index] = only_tid`.
    - `canonical_turn_key(item, idx_to_tid)`: returns `f"tid:{turn_id}"` if `turn_id` is non-empty; else if `turn_index is not None`, returns `f"tid:{idx_to_tid[turn_index]}"` when `turn_index in idx_to_tid` else `f"idx:{turn_index}"`; else `None`.
    - Thus a tool-bearing Codex rollout containing `turn_started(turn_id="t1", turn_index=1)`, `planner_tool_call(turn_id=None, turn_index=1)`, and `turn_completed(turn_id="t1", turn_index=1)` collapses ALL three rows onto ONE logical key `"tid:t1"` (`1/1`, NEVER `{tid:t1, idx:1}` = `1/2`) even on pre-existing serialized IR traces!
  - **Normalization Order & Lossless Legacy Adaptation (Strictly Idempotent):**
    - `normalize_trace_ir` normalizes `turn_lifecycle` **BEFORE** `token_records`, computes `idx_to_tid = build_turn_alias_map(norm_lc, [])`, and resolves `norm_lc_keys` through `canonical_turn_key(lc, idx_to_tid)` so legacy token adaptation sees deduplicated canonical logical turn keys (never wasting `selected_keys[:W]` on an `idx:1` alias of `tid:t1`!). On any second pass both `turn_lifecycle` and `token_records` are already lists, guaranteeing `normalize_trace_ir(normalize_trace_ir(x)) == normalize_trace_ir(x)`.
    1. **Logical-Turn Lifecycle Derivation (`_derive_legacy_lifecycle`, runs ONLY when `raw_trace.get("turn_lifecycle") is None`):**
       - First derive lifecycle entries from `events[]` + `session.terminal_status` identically to `P2B-ARCH-01` (preserving exact `["planner_tool_call", "tool_result", "planner_done", "turn_completed"]` for `tests/test_canonical_ir_and_redactor.py:662-696`).
       - Group derived rows into **logical turns** starting at `cur_turn = 1`: `session_init` keeps `turn_index = None`; all rows of the current turn (`planner_tool_call`, `tool_result`, `planner_done`, `stream_result`, and the trailing terminal fallback `turn_completed`/`turn_failed`) share the **same** `turn_index = cur_turn`. Increment `cur_turn` ONLY when a turn-closing row (`planner_done` or `stream_result`) is followed by a new turn's activity (`planner_tool_call`, `planner_done`, or `stream_result`), NEVER on the trailing terminal fallback row. Thus `[planner_tool_call, tool_result, planner_done, turn_completed]` all receive `turn_index = 1` (`1` logical turn `{idx:1}`, zero denominator inflation!).
       - Let `L` be the count of distinct logical turns derived (`0` if none). If `session.token_usage` declares an explicit positive int `T = opt_seq(tu.get("turns_total"))`:
         - If `L < T`: append `T - L` entries with `turn_index = L + 1 .. T` (`kind="turn_started"` if `terminal_status == "incomplete"`, `"turn_failed"` if `"failed"`, else `"turn_completed"`).
         - If `L > T`: clamp every derived non-`None` `turn_index` to `min(turn_index, T)` so the logical turn set has **exact** cardinality `T` (`{idx:1..idx:T}`).
       - Works identically for legacy `observed`, `partial`, AND `unknown` traces.
    2. **Checkpoints (all legacy statuses: `observed`, `partial`, `unknown`; runs ONLY when `raw_trace.get("token_records") is None`):** If `session.token_usage` is a dict and `cp = opt_seq(tu.get("checkpoint_turns_excluded"))` with `cp and cp > 0`, emit `cp` checkpoint records (`record_kind="per_call_usage"`, `source_type="legacy_checkpoint"`, `is_checkpoint=True`, `raw_usage={"input_tokens": 0}`, `reset_proven=True`).
    3. **Usage Record Adaptation (`status in {"observed", "partial"}`; runs ONLY when `raw_trace.get("token_records") is None`):**
       - Map `accounting`: `"terminal_result_summary" -> "terminal_summary"`, `"cumulative_session_total" -> "cumulative_thread"`, else `"per_call_usage"`.
       - Collect `norm_lc_keys` via ordered deduplication **after** resolving every turn-level lifecycle row through `canonical_turn_key(lc, idx_to_tid)` — including resolving every expanded `stream_result` index `i in 1..max(1, opt_seq(lc.get("turn_index")) or 1)` through `canonical_turn_key({"turn_index": i}, idx_to_tid)` (so `["tid:t1", "idx:1", "tid:t2", "idx:2"]` collapses to `["tid:t1", "tid:t2"]` before slicing `[:eff_twu]`).
       - Let `twu = opt_seq(tu.get("turns_with_usage"))`; `eff_twu = twu if (twu is not None and twu > 0) else 1`.
       - Select `selected_keys = norm_lc_keys[:eff_twu]`; if `len(selected_keys) < eff_twu`, pad sequentially with `f"idx:{k}"` (`k = 1, 2, ...`, skipping keys already in `selected_keys`) until `len(selected_keys) == eff_twu`.
       - Emit 1 `token_record` (`source_type="legacy_session_token_usage"`):
         - When `eff_twu == 1`: bind directly to `selected_keys[0]` — if `"tid:<id>"` set `turn_id = <id>, turn_index = None, covered_turn_keys = None`; if `"idx:<n>"` set `turn_index = <n>, turn_id = None, covered_turn_keys = None`. (A Codex shallow copy with `token_records` stripped and `turn_lifecycle` keeping `tid:t1` therefore binds to `tid:t1` -> **exact `1/1` parity**!)
         - When `eff_twu > 1`: set `covered_turn_keys = selected_keys` (and `turn_index = eff_twu` when `kind == "terminal_summary"`, else `turn_index = None`), so `per_call_usage`, `terminal_summary`, AND `cumulative_thread` all cover exact `W` turns (**`W/W`**, never `1/W`)!
       - For `status == "unknown"` (or missing), emit 0 usage records (only any `legacy_checkpoint` records).
- **`agc_core/token_metering.py` (new pure module, ~420–550 LOC, `CC <= 15`/fn):**
  - Imports ONLY stdlib, `.canonical_ir`, and `.resolver`.
  - Sole owner of:
    1. UTC half-open window validation (`parse_window_bounds`, `WindowBounds`).
    2. Coherent workflow window projection (`project_workflow_window`) with upfront `dated` vs `undated` partition, chronological UTC `turn_lifecycle[]` evaluation, late/missing post-`window_end` tool-result scrubbing, projected `session.terminal_status` / `session.has_truncated_output` replacement, and `failed > incomplete > unknown > completed` precedence (`aggregate_terminal_statuses`).
    3. Pre-slice deduplication & conflict detection (`dedup_scope="single_analysis_input"`), keyed vs unkeyed rules, cumulative-only reconciliation & secondary `cumulative_reference` reconciliation, and proven vs unproven parent/child replay handling.
    4. Uniform canonical turn coverage (`turns_total`, `turns_with_usage`, `coverage_ratio`) across single-session, multi-trace shared-session, native `terminal_summary`, and mixed-accounting WP groups.
    5. Sidecar isolation (trace-local scan for standalone sidecars vs primary-only WP composition), provider-scoped WP composition (complete deterministic matrix below), `cumulative_reference` propagation, and `aggregate_reports` interval overlap detection.
- **`agc_core/trace_adapter.py` (thin delegation + net LOC reduction):**
  - Delete all 5 obsolete legacy accumulators (`_init_token_usage_acc`, `_accumulate_token_usage`, `_finalize_token_usage`, `_extract_codex_usage_dict`, `_finalize_codex_rollout_token_usage`).
  - Add optional `window_start: str | None = None`, `window_end: str | None = None`, `slice_workflow: bool = False` to `load_trace(...)` (defaulting to `None`/`False`).
  - After `normalize_trace_ir(payload)`, compute `session.token_usage` via `token_metering.meter_trace(ir, window_start=window_start, window_end=window_end)`, and if `slice_workflow=True` apply `project_workflow_window(ir, bounds, slice_workflow=True)` so `events`, `session.terminal_status`, and `session.has_truncated_output` reflect the coherent window before optional `redact_trace_payload()`.
  - Remove raw trailing `GENERIC(DONE)` completion fallback from `_infer_transcript_terminal_status` (`R8 M3`: requires closing non-error `PLANNER_RESPONSE` with zero `tool_calls`, never satisfied by a trailing `GENERIC` or tool-call turn).
  - Propagate `current_turn_id` onto ALL `codex_rollout` and `codex_exec_json` `turn_lifecycle[]` rows (`turn_started`, `turn_completed`, `turn_aborted`, `turn_failed`, `planner_tool_call`, `tool_result`) AND onto `token_records[]` (`pl.turn_id or current_turn_id`), plus optional `inherited_from_session_id`.
- **`agc_core/analytics.py` (thin delegation):**
  - Add optional `window_start: str | None = None`, `window_end: str | None = None`, `slice_workflow: bool | None = None` (default `True` whenever either window bound is non-`None`, else `False`) to `analyze_trace` and `analyze_work_package`.
  - **Mandatory Evaluation Wiring:** Both `analyze_trace` and `analyze_work_package` run `project_workflow_window()` **BEFORE** `_extract_observed`, `_build_resolved`, `_evaluate_layer_a`, `_evaluate_layer_b_check`, and `_merge_wp_observed`, feeding the projected `events[]`, projected `session.terminal_status`, and projected `session.has_truncated_output` into ALL analytics checks! `_merge_wp_observed` computes `wp_term` using `aggregate_terminal_statuses` (`failed > incomplete > unknown > completed`) instead of collapsing all non-`completed` values to `"incomplete"`.
  - Delegate token metering, WP provider composition, and `aggregate_reports` window/overlap synthesis to `token_metering.py`.
  - Update `_normalize_token_usage` to preserve `observed`, `partial`, `unknown`, `accounting`, `source`, `scope`, `dedup_scope`, `window_start`, `window_end`, `reasoning_output_tokens`, `reasons`, `overlap_warnings`, and `cumulative_reference`.
  - Update `aggregate_reports` and `render_markdown_report` / `_format_token_usage_line` for complete JSON + Markdown parity.
- **`agc_core/cli.py`, `agc_core/__init__.py` & `docs/ANALYTICS_E2_MVP.md`:**
  - `cli.py`: add `--window-start` and `--window-end` (default `None`) to `agc analyze`, forwarding to `analyze_trace` / `analyze_work_package` while keeping `load_trace(..., redact_paths=False)` canonical-internal and redacting once via `redact_payload(payload)` before JSON/Markdown emit (`PR20 §4`).
  - `__init__.py`: export `WindowBounds`, `aggregate_terminal_statuses`, `detect_report_window_overlaps`, `meter_trace`, `meter_work_package`, `parse_window_bounds`, `project_workflow_window`.
  - `docs/ANALYTICS_E2_MVP.md`: concise update for P2B-ARCH-02 metering & window semantics, keeping sealed historical replay explicitly marked `unverified`.

---

## 2. Core Contracts & Invariants

### 2.1 Half-Open UTC Windows & Coherent Workflow Projection (`PR20 §2`, `R8 M3`)
- `parse_window_bounds(window_start, window_end) -> WindowBounds`:
  - Both `None` -> `WindowBounds(active=False, start_iso=None, end_iso=None, start_dt=None, end_dt=None)`.
  - Either non-`None`: must be a non-empty `str` parseable as tz-aware ISO-8601 (`Z` or explicit offset such as `+08:00`, normalized to UTC). Naive timestamps, malformed strings, non-strings, or `start_dt >= end_dt` raise `AgcBlockedError("INVALID_WINDOW_BOUNDARY", ...)`. One-sided windows (`window_start` only or `window_end` only) are valid and `active=True`.
- **Half-open membership `[window_start, window_end)`:**
  - `dt >= start_dt` (when `start_dt is not None`) AND `dt < end_dt` (when `end_dt is not None`).
  - **5-Window Additivity Invariant:** For any `t0 < t1 < t2 < t3 < t4 < t5`, five contiguous windows `[t0,t1)..[t4,t5)` over deduplicated per-call usage MUST sum identically to `[t0, t5)`.
- **Coherent `project_workflow_window(trace, bounds, *, slice_workflow) -> tuple[dict, dict]`:**
  1. Partition `events[]` into `dated_events` (`timestamp_status == "observed"`) vs `undated_events`, and `turn_lifecycle[]` into `dated_lc` vs `undated_lc` upfront.
  2. When `bounds.active` and `slice_workflow=True`:
     - Retain ONLY `dated_events` whose call timestamp `dt` satisfies `in_window(dt, bounds)`.
     - **Late/Unverifiable Tool Result Scrubbing:** For every retained tool/governance event (`event_type in {"tool_call", "governance_cli"}`) with `result_observed=True` when `bounds.end_dt is not None`: if `result_timestamp_utc` is missing/invalid OR `parse_utc(result_timestamp_utc) >= bounds.end_dt`, scrub the result completely (`result_observed=False`, `truncated=True`, `result_timestamp_utc=None`, `exit_code=None`, `is_error=False`, `error_class="none"`, `agc_payload=None`, `agc_payload_truncated=False`, `command_output_preview=None`). Covers fallback `apply_patch` and derived `read_file` commands automatically via `P2B-ARCH-01` `result_timestamp_utc` propagation.
  3. **Chronological Lifecycle Evaluation (UTC Timestamp Order, NOT Raw File Line Order):**
     - Collect `eligible_lc = [lc for lc in dated_lc if (bounds.end_dt is None or parse_utc(lc["timestamp_utc"]) < bounds.end_dt)]` sorted strictly by `(utc_dt, index)`.
     - Evaluate transitions in UTC order:
       - `turn_failed` -> `failed`.
       - `stream_result`: `status.upper() in {"ERROR", "FAILED"}` -> `failed`; `status.upper() == "SUCCESS"` -> `completed` (unless open/unpaired tools remain); else `unknown`.
       - `turn_started` -> opens turn (`incomplete`); `turn_aborted` -> `incomplete` (unless a later timestamped turn completes cleanly with no unpaired tools); `turn_completed` -> closes matching turn (`completed` when no other open turns/unpaired tools remain).
       - `agy_transcript` (`R8 M3`): `planner_tool_call` opens active turn (`incomplete`, clears `planner_done`); `tool_result` (`GENERIC`) NEVER sets `completed` AND clears any earlier `planner_done`; `planner_done` sets `completed` ONLY when `(status or "").upper() not in {"ERROR", "FAILED"}`, else `failed`.
     - When `bounds.active` and `slice_workflow=True`: any retained in-window unpaired tool (`result_observed=False`) forces `incomplete`; any `undated_events` or `undated_lc` prevents `completed` (yielding `unknown` unless `failed` or `incomplete` already applies).
     - **Explicit Precedence (`aggregate_terminal_statuses`):** `failed` > `incomplete` > `unknown` > `completed` (applied uniformly to single-session projection, WP `_merge_wp_observed`, and uniform-window `aggregate_reports`).
  4. **Projected Trace Mutation Boundary (Pure Return Copy):** Returns `(projected_trace, workflow_event_window)` where `projected_trace["events"] = projected_events`, `projected_trace["session"]["terminal_status"] = windowed_terminal_status`, and `projected_trace["session"]["has_truncated_output"] = bool(orig_has_trunc or late_results_scrubbed > 0 or any(ev.get("truncated") for ev in projected_events))`. Downstream `_extract_observed`, Layer A, Layer B (including `requires_session_complete`), and `_merge_wp_observed` all read this projected trace directly.
  5. `workflow_event_window` payload: `{active, window_start, window_end, boundary_semantics: "half_open_utc", slice_workflow, events_in_window, events_excluded_out_of_window, events_excluded_undated, late_results_scrubbed, windowed_terminal_status}`.

### 2.2 Pre-Slice Dedup, Conflict, Reset Provenance & Parent/Child Rules (`PR20 §3`, `P0-2`)
- **Single-Analysis-Input Dedup (`dedup_scope="single_analysis_input"`), Scoped by `provider` (`harness`):**
  1. **Exact `source_sha256` Dedup:** Within primary traces of a provider, duplicate `(provider, raw_session_id, source_sha256)` inputs collapse to the first copy for WP metering (recording `overlap_warnings: ["duplicate_source_sha256_deduplicated:<sha16>"]` while retaining raw per-input rows in `token_usage_by_session`).
  2. **Authoritative Per-Call Stream:** `record_kind == "per_call_usage"` with `is_checkpoint == False` and `source_type != "token_count.last_token_usage"` (excluding Codex `token_count.last_token_usage` heartbeat echoes so `codex_rollout` never double-counts `token_usage_record.usage` + repeated `token_count` heartbeats).
  3. **Checkpoints (`is_checkpoint == True`):** Never summed; counted in `checkpoint_turns_excluded` (under active window, only checkpoints with observed timestamp inside `[window_start, window_end)` are counted).
  4. **Keyed Per-Call Dedup `(provider, raw_session_id, response_id)` (pre-slice across full input):**
     - Any occurrence with `usage_valid == False` OR distinct usage tuples `(input, output, cache_read, reasoning, total)` `> 1` -> **CONFLICT**: exclude ALL occurrences + `overlap_warnings` + reason (`invalid_usage_payload` / `conflicting_response_id_usage`).
     - Under active window: any occurrence with `timestamp_status != "observed"` -> **CONFLICT**: exclude ALL occurrences + `overlap_warnings` + reason `conflicting_or_missing_duplicate_timestamp`.
     - Otherwise (all valid identical usage, and if active window all observed timestamps): collapse to ONE canonical record attributed to the **earliest valid UTC timestamp** (`min(dt)`). Thus `10:01` + `10:02` is attributed strictly to `10:01`: counted once in `[10:00, 10:02)` and `[10:00, 10:03)`, and `0` times in `[10:02, 10:03)` (`PR20 §3`, returning `status="unknown"`, `None` counts, `reasons=["no_in_window_token_records"]` for `[10:02, 10:03)`).
  5. **Unkeyed Per-Call (`response_id is None`):**
     - NEVER collapsed onto key `None`.
     - If `>= 2` distinct-SHA traces share `(provider, raw_session_id)` and `>= 2` contain authoritative unkeyed `per_call_usage` records -> exclude ALL unkeyed records for that `(provider, raw_session_id)` + `overlap_warnings` + reason `unkeyed_cross_trace_same_session_overlap`.
     - Within a single trace: each unkeyed record is evaluated independently; invalid usage or missing/invalid timestamp under an active window excludes that record and degrades status with explicit reason.
  6. **Cumulative Reconciliation (Used Identically for Cumulative-Only Sessions AND Secondary `cumulative_reference`):**
     - Per `(provider, raw_session_id)`: prefer `cumulative_thread` if ANY `cumulative_thread` record exists (valid or invalid), else `cumulative_token_count`.
     - Across `>= 2` distinct-SHA traces sharing `(provider, raw_session_id)`: sort by `(utc_dt, trace_idx, record_index)` if ALL cumulative records have observed timestamps; if ANY lacks an observed timestamp -> fail closed `unknown` (`unorderable_cross_trace_cumulative_snapshots`).
     - Any invalid cumulative record (`usage_valid == False`, including explicit `null`) -> fail closed `unknown` (`invalid_cumulative_usage_payload`).
     - Walk ordered valid snapshots `(prev -> curr)`:
       - Keyed duplicate (`curr.response_id == prev.response_id` non-`None`): identical usage -> skip (never start new epoch even if `reset_proven is True`); mismatched usage -> fail closed `unknown` (`conflicting_cumulative_response_id`).
       - Drop on any comparable field (`curr < prev`): requires `curr.reset_proven is True` -> close previous epoch (`prev`) and start new epoch (`curr`), summing epoch totals (`2000 -> 400` => `2400`, all-or-None optional algebra across epochs). Without `reset_proven is True` -> fail closed `unknown` (`unproven_counter_reset`).
       - Equal counts (`curr == prev`) with `curr.reset_proven is True`: if either `response_id` is `None` -> fail closed `unknown` (`ambiguous_cumulative_reset_repeat`); if both have distinct non-`None` `response_id`s -> close previous epoch and start new epoch.
       - Equal counts with `reset_proven is not True` -> benign heartbeat duplicate (skip).
       - Monotonic non-drop continuation (`curr >= prev`) -> advance `prev = curr` in current epoch.
     - **Active Window Guard:**
       - Cumulative-only primary meter AND `terminal_summary` primary meter under ANY active window -> `status="unknown"`, `None` counts, `accounting=None`, `reasons` includes `cumulative_only_unsliceable_under_window` / `terminal_summary_unsliceable_under_window` plus any underlying reasons.
       - Secondary `cumulative_reference` (when authoritative `per_call_usage` ALSO exists): when unwindowed, holds the reconciled cumulative dict (`status="observed" | "unknown"`, `source_type`, `input_tokens`, `output_tokens`, `cache_read_tokens`, `reasoning_output_tokens`, `reasons`); when `bounds.active == True`, holds `status="unknown"`, `None` counts, `reasons=sorted({"cumulative_only_unsliceable_under_window"} | underlying_reasons)`.
  7. **Proven vs Unproven Parent/Child Replay Across Distinct `raw_session_id`s (WP Provider Scope):**
     - Group ALL keyed per-call occurrences by `(provider, response_id)` across distinct `raw_session_id`s **BEFORE** skipping invalid occurrences (so a child's invalid `usage: null` with parent's `response_id` blocks counting the parent!).
     - **Proven inheritance replay** requires ALL of: (a) every occurrence is `usage_valid == True` with identical usage tuple; (b) every occurrence has identical observed UTC timestamp (or both missing when unwindowed); (c) no session had a within-session conflict on this `response_id`; (d) explicit acyclic lineage connecting every non-root session to a unique root session via `session.parent_session_id`, `session.forked_from_id`, or record-level `inherited_from_session_id`. -> Keep ancestor's single canonical record once in WP provider meter (raw per-session rows in `token_usage_by_session` remain intact).
     - **Unproven cross-session duplicate `response_id`** -> exclude ALL occurrences of `(provider, response_id)` from WP provider meter + degrade to `partial`/`unknown` + `overlap_warnings` + reason `unproven_cross_session_response_id_overlap`.
  8. **Strict Subset & All-or-None Optional-Field Algebra:**
     - `cache_read_tokens <= input_tokens` and `reasoning_output_tokens <= output_tokens` (enforced by `canonical_ir.validate_usage_fields`, never double-added).
     - For `N >= 1` included valid records/epochs/summaries: each count (`input_tokens`, `output_tokens`, `cache_read_tokens`, `reasoning_output_tokens`) is numeric ONLY when EVERY included item supplies a valid non-`None` int, else `None`.

### 2.3 Single-Path Unified Turn Coverage (`turns_total`, `turns_with_usage`, `coverage_ratio`)
- **Canonical Turn Keys (always resolved via `canonical_ir.build_turn_alias_map` + `canonical_turn_key` and namespaced as `(raw_session_id, key)`):**
  - Before computing turn keys for a trace (or shared-`raw_session_id` trace group), compute `idx_to_tid = build_turn_alias_map(turn_lifecycle, token_records)` so any `turn_index` paired with a unique `turn_id` (e.g., `planner_tool_call(turn_id=None, turn_index=1)` alongside `turn_started(turn_id="t1", turn_index=1)`) resolves to the exact same `tid:t1` key!
  - **Lifecycle entries** (`kind in {"turn_started", "turn_completed", "turn_aborted", "turn_failed", "planner_tool_call", "planner_done", "stream_result"}`, filtered to `[window_start, window_end)` when `bounds.active`):
    - `stream_result`: expands to `{canonical_turn_key({"turn_index": i}, idx_to_tid) for i in range(1, max(1, opt_seq(lc.get("turn_index")) or 1) + 1)}` (so `num_turns=2` -> `{idx:1, idx:2}`, omitted `num_turns` -> `{idx:1}`).
    - Any other turn-level lifecycle entry: `{key}` from `canonical_turn_key(lc, idx_to_tid)` if non-`None`, else `{f"lc:{trace_idx}:{lc_idx}"}`.
  - **Token records** (included valid records, evaluated uniformly across ALL `record_kind`s):
    - **First (universal override for pre-summed multi-turn records):** If `rec.get("covered_turn_keys")` is a non-empty list of strings -> canonicalize any `"idx:<n>"` entry through `idx_to_tid` and return the resulting key set (honored identically for `per_call_usage`, `terminal_summary`, `cumulative_thread`, AND `cumulative_token_count`, so legacy `cumulative_session_total` with `turns_with_usage=W>1` yields exact `W/W`!).
    - Else if `rec["record_kind"] == "terminal_summary"`: if `rec.get("turn_id")` is set -> `{f"tid:{rec['turn_id']}"}`; else expand identically to `stream_result` -> `{canonical_turn_key({"turn_index": i}, idx_to_tid) for i in range(1, max(1, opt_seq(rec.get("turn_index")) or 1) + 1)}` (native `num_turns=2` gives `2/2 (1.0)`, omitted `num_turns` gives `1/1 (1.0)`).
    - Else if `rec["record_kind"] in {"cumulative_thread", "cumulative_token_count"}` (unwindowed reconciled): union of `covered_turn_keys` / `canonical_turn_key(snap, idx_to_tid)` across unique non-duplicate snapshots, or `{canonical_turn_key({"turn_index": i}, idx_to_tid) for i in range(1, unique_steps + 1)}` when snapshots lack turn keys.
    - Else (`per_call_usage`): `{key}` from `canonical_turn_key(rec, idx_to_tid)` if non-`None`, else `{f"rec:{trace_idx}:{rec_idx}"}`.
  - **Reconciliation Invariant:** `expected_turns |= covered_turns`, `turns_total = len(expected_turns)`, `turns_with_usage = len(covered_turns)`, `coverage_ratio = round(turns_with_usage / turns_total, 4)` if `(turns_total > 0 and turns_with_usage > 0)` else `None`.
  - Guarantees: started/unfinished in-window turns (`turn_started`, `planner_tool_call`) are counted in `turns_total`; multiple calls in Turn 1 yield `1` covered turn (never masking an uninstrumented Turn 2); distinct-SHA traces sharing `(raw_session_id, tid:t1)` deduplicate cleanly; mixed-accounting WP groups union `expected_turns` across ALL primary sessions in the provider group uniformly (modern or legacy).
  - Degradations: `0 < turns_with_usage < turns_total` -> `"partial"` + `"partial_per_call_turn_coverage"` (or `"partial_turn_coverage"` for non-per-call); `bounds.active` with undated turn-level `turn_lifecycle` -> `"undated_turn_lifecycle_under_window"`.

### 2.4 Sidecar Isolation, Deterministic WP Provider Composition Matrix, `aggregate_reports` & Markdown Parity
- **Sidecar Isolation:** Standalone `analyze_trace` / `meter_trace` on an `auto_review_sidecar` trace runs a trace-local scan. `analyze_work_package` / `meter_work_package` meters each `auto_review_sidecar` trace strictly trace-locally (recording its row in `token_usage_by_session` and listing its `eff_sid` in `excluded_sidecar_sessions`) and excludes all sidecars from primary pre-slice dedup and provider WP composition.
- **Deterministic WP Provider Composition Matrix (per `provider`, after exact-`source_sha256` dedup):**

| Provider Group Composition | Numeric Counts | `accounting` | `status` & `reasons` | `turns_with_usage / turns_total` | `cumulative_reference` |
|---|---|---|---|---|---|
| **1. Any `per_call` session** (pure OR mixed with `terminal_summary` / `cumulative_only` / `unknown`) | Sum ONLY clean deduped in-window `per_call_usage` records (all-or-None optional algebra); NEVER add `terminal_summary` or `cumulative_only` numbers | `"deduplicated_wp_per_call_usage"` (or `None` if 0 clean records remain) | `0` clean records -> `"unknown"` (+ window/conflict/mixed reasons); `>= 1` clean record -> `"observed"` ONLY if pure per-call, `0` exclusions/conflicts/undated-lc, `0` uninstrumented sessions, and `turns_with_usage == turns_total`; else `"partial"` with explicit reasons (`mixed_accounting_sources_in_provider_group`, `uninstrumented_sessions_in_provider_group`, `partial_per_call_turn_coverage`, propagated invalid/window/conflict reasons) & `overlap_warnings` | `covered_turns` of included per-call records / `expected_turns` across ALL sessions in provider group | Propagated reconciled `cumulative_reference` iff `len(unique_primary_raw_sids) == 1`; else `None` |
| **2. Zero `per_call`; `terminal_summary` (+ optional `unknown`)** | Windowed: `None`; Unwindowed: sum valid `terminal_summary` sessions (all-or-None optional algebra) | Windowed: `None`; Unwindowed: `"terminal_result_summary"` (1 session) or `"sum_of_terminal_result_summaries"` (`>= 2` sessions), `None` if 0 valid | Windowed -> `"unknown"` (`terminal_summary_unsliceable_under_window` + propagated reasons); Unwindowed -> `"observed"` iff all sessions valid `terminal_summary` and full coverage, `"partial"` if `>= 1` valid + any invalid/`unknown` session (propagating all reasons/warnings), `"unknown"` if 0 valid | `covered_turns` of valid summaries / `expected_turns` across ALL sessions in provider group | `None` |
| **3. Zero `per_call`; `cumulative_only` (+ optional `unknown`)** | Windowed: `None`; Unwindowed: sum reconciled valid `cumulative_only` raw sessions (all-or-None optional algebra) | Windowed: `None`; Unwindowed: `"cumulative_session_total"` (1 unique raw sid) or `"sum_of_cumulative_session_totals"` (`>= 2`), `None` if 0 valid | Windowed -> `"unknown"` (`cumulative_only_unsliceable_under_window` + propagated reasons); Unwindowed -> `"observed"` iff all sessions reconciled cleanly, `"partial"` if `>= 1` valid + any failed/`unknown` session (propagating reasons), `"unknown"` if 0 valid | `covered_turns` of valid cumulative sessions / `expected_turns` across ALL sessions in provider group | `None` (primary meter already IS cumulative) |
| **4. Zero `per_call`; BOTH `terminal_summary` AND `cumulative_only`** | `None` (never mix into one sum) | `None` | `"unknown"` (`incompatible_non_per_call_accounting_sources` + window/propagated reasons) | `0` / `expected_turns` across ALL sessions in provider group | `None` |
| **5. All `unknown`** | `None` | `None` | `"unknown"` (propagated reasons/warnings) | `0` / `expected_turns` across ALL sessions in provider group | `None` |

- **Single-Provider vs Multi-Provider WP Mirror:**
  - `len(by_provider) == 1`: mirror `by_provider[only_provider]` **verbatim** onto `observed.token_usage` (exact `accounting`, `status`, counts, `reasons`, `overlap_warnings`, AND `cumulative_reference`).
  - `len(by_provider) != 1`: `observed.token_usage` stays `status="unknown"`, `None` counts, `reasons=["multiple_providers_not_summed"]` (or `["no_primary_sessions"]` if 0).
- **`aggregate_reports(reports)` & Overlap Detection (`detect_report_window_overlaps`):**
  - Preserves full `token_usage_by_session` rows from every WP report (with `raw_session_id`, `source_sha256`, `session_role_hint`, `token_usage`) and single-session report; preserves `wp_token_meters`; preserves `per_report_windows`; populates uniform `workflow_event_window` (including `windowed_terminal_status` via `aggregate_terminal_statuses`) whenever all input reports share the exact same active `(window_start, window_end)`.
  - **Pairwise Overlap Rules (comparing reports `i < j`):**
    - First check identity intersection: reports `i` and `j` share either a `(provider, raw_session_id)` OR a `source_sha256`. If disjoint in BOTH `(provider, raw_session_id)` and `source_sha256` -> **NO warning** (ordinary multi-session unwindowed aggregation like `agy` + `codex` emits `0` warnings).
    - When they DO share a `(provider, raw_session_id)` or `source_sha256`:
      - **Both active:** warn iff half-open intervals overlap: `(e1 is None or s2 is None or s2 < e1) and (e2 is None or s1 is None or s1 < e2)` (disjoint contiguous `[t0,t1)` + `[t1,t2)` do NOT warn; one-sided active windows like `[t0, None)` vs `[t1, t2)` DO warn when `t0 < t2`).
      - **One active, one inactive (unwindowed):** ALWAYS warn (unwindowed report subsumes the windowed slice).
      - **Both inactive (unwindowed):** ALWAYS warn (duplicate unwindowed reports for the same session/file must not be summed silently).
- **Markdown Rendering Parity (`render_markdown_report`):**
  - Renders `observed`, `partial` (`[PARTIAL]`), and `unknown` (`UNKNOWN`) with `input`, `output`, `cache_read`, `reasoning`, `coverage`, `accounting`, `reasons`, `overlap_warnings`, `cumulative_ref`, `wp_token_meters`, and `workflow_event_window` (including `windowed_terminal_status`) consistently across single-session, WP, and `aggregate_reports` outputs.

---

## 3. File Plan & Execution Order

| Step | File | Action | Notes / Target Size |
|---|---|---|---|
| 1 | `agc_core/canonical_ir.py` | Edit (surgical ~65 LOC) | Strict `reset_proven is True`; preserve `turn_id`, `inherited_from_session_id`, `missing_response_id`, `covered_turn_keys`; export shared `build_turn_alias_map`/`canonical_turn_key`; normalize `turn_lifecycle` before `token_records`; logical-turn legacy lifecycle grouping & `tid:`-preserving legacy adaptation with strict idempotence |
| 2 | `agc_core/token_metering.py` | Create (~420–550 LOC, `CC <= 15`) | Single-path pure metering & coherent workflow projection engine consuming exclusively `canonical_ir` |
| 3 | `agc_core/trace_adapter.py` | Edit (thin wiring, net LOC reduction) | Delete 5 obsolete legacy accumulators; add optional `window_start`/`window_end`/`slice_workflow` on `load_trace`; remove raw trailing `GENERIC(DONE)` fallback (`R8 M3`); propagate `turn_id` + `inherited_from_session_id` |
| 4 | `agc_core/analytics.py` | Edit (thin delegation) | Add `window_start`/`window_end`/`slice_workflow` on `analyze_trace`/`analyze_work_package`; run `project_workflow_window` BEFORE `_extract_observed`/Layer A/B/`_merge_wp_observed`; wire `aggregate_terminal_statuses`; upgrade `_normalize_token_usage`, `aggregate_reports`, and `render_markdown_report` |
| 5 | `agc_core/cli.py` | Edit (thin wiring) | Add `--window-start` / `--window-end` to `agc analyze`, preserving `PR20 §4` canonical-internal + single `redact_payload` on emit |
| 6 | `agc_core/__init__.py` | Edit (exports) | Export public `token_metering` API |
| 7 | `docs/ANALYTICS_E2_MVP.md` | Edit (concise update) | Document P2B-ARCH-02 metering/window semantics; keep sealed historical replay explicitly `unverified` |
| 8 | `tests/test_trace_adapter.py` | Edit (4 contract-aligned updates) | Update only the 4 legacy assertions superseded by P0-2/`R8 M3`: (1) `:95` add closing `PLANNER_RESPONSE`; (2) `:366` fix invalid `cache_read_tokens=900 > input_tokens=250` to valid subset + canonical meter keys; (3) `:463` `1/2` coverage asserts `status="partial"` + `reasons`; (4) `:762` dual per-call+cumulative rollout asserts per-call primary + `cumulative_reference` |
| 9 | `tests/test_token_metering.py` | Create | Comprehensive unit & CLI test suite covering every matrix item below |

---

## 4. Verification Matrix

1. **Comprehensive New Suite (`tests/test_token_metering.py`):**
   - **Window Validation, One-Sided & Non-UTC Offsets, 5-Window Additivity:** Naive/malformed/`start >= end` raise `AgcBlockedError("INVALID_WINDOW_BOUNDARY")`; one-sided windows (`window_start` only, `window_end` only) and non-UTC offsets (`+08:00` vs `Z`) obey half-open `[start, end)`; 5 contiguous windows `[t0,t1)..[t4,t5)` over deduplicated per-call usage (incl. duplicates straddling boundaries) sum identically to `[t0, t5)`; empty/dedup-only sub-window returns `unknown` (`no_in_window_token_records`).
   - **End-to-End Coherent Workflow Cutoff (`PR20 §2`, `R8 M3`):** `10:05`, `10:07`, `10:08` cutoff reproducer asserting Layer B `E` vs `U` and `requires_session_complete` consuming projected `windowed_terminal_status` in BOTH single-session and WP reports; late post-`window_end` tool results (including fallback `apply_patch` and derived `read_file` commands) scrubbed (`result_observed=False`, `exit_code=None`, `is_error=False`); missing `result_timestamp_utc` under active `window_end` fails closed; out-of-file-order `turn_lifecycle[]` evaluated in UTC timestamp order; `agy_transcript` trailing `GENERIC(DONE)` (alone or after earlier `planner_done`) never reports `completed`; `failed > incomplete > unknown > completed` precedence in single-session and WP.
   - **Native `terminal_summary`, Tool-Bearing Codex `tid:`/`idx:` Alias Parity & Legacy IR Idempotence:** Native `agy_stream_json` `result.usage` with `num_turns=2` (`2/2`, `1.0`) and omitted `num_turns` (`1/1`, `1.0`); multi-event 1-turn legacy fixture (`[planner_tool_call, tool_result, planner_done, turn_completed]`) yields `1/1` both with omitted `turns_total` and `turns_total=1` (plus `L > T` clamp test); complete tool-bearing Codex rollout (`turn_started` + `planner_tool_call` + `tool_result` + `turn_completed`, including pre-existing IR rows where `planner_tool_call` lacks `turn_id`) yields `1/1` (`1.0`) for single-turn AND `W/W` (`1.0`) for multi-turn across BOTH modern traces AND stripped-`token_records` shallow copies (both `per_call` and `cumulative_session_total`); legacy `observed`, `partial`, and `unknown` traces with `turns_total` / `checkpoint_turns_excluded` verifying exact `normalize_trace_ir(normalize_trace_ir(x)) == normalize_trace_ir(x)` idempotence and consistent metering.
   - **Pre-Slice Dedup, Conflict, Reset & Inheritance (`PR20 §3`, `P0-2`):** Exact `source_sha256` dedup; keyed `(provider, raw_session_id, response_id)` identical replay (`10:01` + `10:02`), usage mismatch, invalid occurrence, valid+missing/invalid timestamp conflict under window; cross-provider isolation when two harnesses share `raw_session_id`; unkeyed single-trace vs cross-trace same-session exclusion; non-boolean `"reset_proven": "false"` rejected; `2000 -> 400 (reset_proven=True)` stitches to `2400`, `2000 -> 400 (reset_proven=False)` -> `unknown`, keyed duplicate post-reset -> `2400`, unkeyed equal-count repeat post-reset -> `unknown` (`ambiguous_cumulative_reset_repeat`), cross-trace cumulative chronological ordering vs missing timestamp fail-closed; cumulative-only and `terminal_summary` under active window -> `unknown`; proven parent/child replay (session lineage AND record-only `inherited_from_session_id`) deducted once vs unproven/conflicted/invalid-child cross-session `response_id` excluded; strict subset (`cache_read > input`, `reasoning > output`) rejection & all-or-None optional-field algebra (including mixed present/absent `reasoning_output_tokens`).
   - **Unified Turn Coverage & Full Mixed-Accounting WP Matrix:** Started/unfinished in-window `task_started(t2)` degrades to `partial` (`1/2`); multi-call Turn 1 cannot mask uninstrumented Turn 2 (`1/2`); shared-session distinct-SHA WP turn dedup (`(raw_sid, tid:t1)`); valid 1-turn window subset stays `observed`; assert BOTH exact numeric token totals, status, accounting, reasons, AND turn coverage across all 5 WP composition matrix rows (`per_call` + `terminal_summary`, `per_call` + `cumulative_only`, `per_call` + `unknown`, `terminal_summary` + `unknown`, `cumulative_only` + `unknown`, `terminal_summary` + `cumulative_only`, windowed vs unwindowed, modern vs legacy shallow copy).
   - **Sidecar Isolation, `cumulative_reference`, `aggregate_reports`, CLI & `--redact-paths` (`PR20 §4`):** Standalone `auto_review_sidecar` vs WP sidecar isolation; single-primary-session WP propagates reconciled `cumulative_reference` (unwindowed & windowed) onto `observed.token_usage_deduplicated_by_provider`, verbatim-mirrored `observed.token_usage`, and Markdown (`cumulative_ref`); `aggregate_reports` preserves full WP `token_usage_by_session`, `wp_token_meters`, uniform `windowed_terminal_status` in JSON & Markdown, and tests all overlap combinations (distinct unwindowed -> 0 warnings; same-session unwindowed -> warns; active+inactive same-session -> warns; active contiguous `[t0,t1)`+`[t1,t2)` -> 0 warnings; active overlapping / one-sided active -> warns); CLI `agc analyze --window-start/--window-end --redact-paths` maintains exact `PR20 §4` parity (JSON & Markdown) with zero home leaks and fails closed on `redacted: true` inputs.
2. **Full Isolated Regression Suite:** Complete unittest suite (`env -u AGC_HOME -u CODEX_HOME`, isolated temp `HOME`/`TMPDIR`), including narrow-loopback `test_studio.py` + `test_governance_neutral.py` — `0` failures, `0` skips.
3. **Static, Privacy & Architectural Boundary Checks:**
   - `python3 -m py_compile` across all `agc_core/*.py` and `tests/*.py`.
   - **AST Import-Boundary & Obsolete-Symbol Audit:** Verify `token_metering.py` imports ONLY stdlib + `.canonical_ir` + `.resolver` (acyclic DAG), neither `canonical_ir.py` nor `emit_redactor.py` imports `token_metering`, and all 5 obsolete accumulators (`_init_token_usage_acc`, `_accumulate_token_usage`, `_finalize_token_usage`, `_extract_codex_usage_dict`, `_finalize_codex_rollout_token_usage`) are absent from `trace_adapter.py`.
   - **Scoped Privacy Scan:** `0` matches for active operator `HOME` across all tracked repo files and emitted `--redact-paths` outputs; `0` literal `/Users/` or `/home/` strings in modified/added `agc_core/*.py` outside `emit_redactor.py`.
   - **AST Cyclomatic Complexity & LOC Delta Audit** vs `66810f00d07590e19acc57e2b307b0481d0f712a` verifying `token_metering.py` stays cohesive (~420–550 LOC, `CC <= 15`/fn) and `analytics.py`/`trace_adapter.py` do not bloat.
