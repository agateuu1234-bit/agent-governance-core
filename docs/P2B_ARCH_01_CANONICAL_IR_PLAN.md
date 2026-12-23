# P2B-ARCH-01 Implementation Plan: Single-Path Canonical IR & Unified Emit Redactor

- **Work Package:** `P2B-ARCH-01` (Phase 2B Architectural Milestone A)
- **Workflow Tier & Gates:** `W2 — Standard` | Gate 1: `P2B-ARCH-01-PLAN` (`L3`, before coding) | Gate 2: `P2B-ARCH-01-PREPR` (`L3`, whole-branch before handoff)
- **Base Commit:** `f7ccb6bb079d89410f17ae9537bf75eb2248f172`
- **Feature Branch:** `feat/p2b-arch-01-canonical-ir`
- **Constraints:** Python `>= 3.11` stdlib-only, `0` new dependencies, passive offline CLI preserved, zero daemons/hooks, zero production or global-governance edits, `100%` backward compatibility with all `89/89` existing unit tests on base commit.

---

## 1. Architectural Goal, Module Ownership & Acyclic Dependency Graph

Establish a single-path, lossless canonical internal representation (`agc_core/canonical_ir.py`) and a single-authority emit-time output/error redactor (`agc_core/emit_redactor.py`) that all downstream Phase 2B observability units (`token_metering`, `scoped_eval`, `reviewer_classifier`) can consume without dual-path drift or pre-redaction corruption.

### Acyclic Module Dependency Direction (Strictly One-Way DAG)
```text
resolver.py         (base: AgcBlockedError)
   ▲
   ├── emit_redactor.py   (depends ONLY on resolver.py)
   └── canonical_ir.py    (depends ONLY on resolver.py)
          ▲
          ├── trace_adapter.py  (depends on resolver.py, canonical_ir.py, emit_redactor.py)
          ├── review_eval.py    (depends on resolver.py, canonical_ir.py, trace_adapter.py)
          ├── analytics.py      (depends on resolver.py, canonical_ir.py, review_eval.py, trace_adapter.py)
          └── cli.py            (depends on analytics.py, trace_adapter.py, emit_redactor.py, resolver.py, ...)
```

- **Ownership Boundary:**
  - `canonical_ir.py` is the **sole owner** of canonical IR builders (`build_token_record`, `build_lifecycle_event`, `validate_usage_fields`, `classify_timestamp`, `opt_seq`, `event_sort_key`), the pre-redacted ingress guard, and `normalize_trace_ir(raw_trace)`. It **never** imports `trace_adapter.py`, `review_eval.py`, or `analytics.py`.
  - `trace_adapter.py` owns raw JSONL decoding and format-specific extraction for the 4 native harness log formats (`agy_transcript`, `agy_stream_json`, `codex_rollout`, `codex_exec_json`). It constructs `token_records[]` and `turn_lifecycle[]` by calling `canonical_ir.py` builders directly, assembles the trace dictionary, passes it through `normalize_trace_ir()`, and only applies `emit_redactor.redact_trace_payload()` at the very end when `redact_paths=True`.
  - `emit_redactor.py` owns all emit-time path redaction, two-pass collision-free `#hash8` display alias reservation, `"redacted": true` stamping, and `AgcBlockedError` / CLI error-stream redaction.

### In Scope
1. **New module `agc_core/canonical_ir.py` (~280–360 LOC, max CC `< 15`/fn).**
2. **New module `agc_core/emit_redactor.py` (~130–170 LOC, max CC `< 12`/fn).**
3. **Minimal surgical wiring across `agc_core/trace_adapter.py`, `agc_core/review_eval.py`, `agc_core/analytics.py`, `agc_core/cli.py`, and `agc_core/__init__.py`.**
4. **Comprehensive unit test suite (`tests/test_canonical_ir_and_redactor.py`)** plus `89/89` existing suite green (`0` failures, `0` skips).

### Explicit Non-Goals (Deferred to Downstream Units)
- No P0-1 (`token_metering`), P0-2 (`scoped_eval` / `--project-root` CLI flag), or P0-3 (`reviewer_classifier`) policy heuristics or verdict changes.
- No changes to existing `session.token_usage` summary calculations or Layer A / Layer B E/M/U verdicts on canonical inputs (existing `89/89` tests stay intact).
- No heuristic scanning of unmarked `<HOME>` substrings across raw parsers (replaced by the Owner-confirmed Privacy Boundary rule below).

---

## 2. Core Contracts & Invariants

### 2.1 Privacy Boundary & Fail-Closed Pre-Redacted Ingress
- **Rule:** `agc analyze` operates on **canonical raw inputs only**.
- **Explicit Stamp:** `load_trace(..., redact_paths=True)` and `agc trace --redact-paths` stamp top-level `"redacted": true` on emitted `agc-trace/v1` payloads.
- **Fail-Closed Rejection:**
  - `normalize_trace_ir(raw_trace)` validates input type and redaction markers BEFORE any other processing:
    - If `raw_trace` is not a `dict` -> raise `AgcBlockedError("CORRUPT_TRACE_INPUT", ...)`.
    - Inspect top-level `raw_trace.get("redacted")` and (when `isinstance(raw_trace.get("session"), dict)`) `raw_trace["session"].get("redacted")`:
      - If either is `True` -> raise `AgcBlockedError("PRE_REDACTED_INPUT_UNSUPPORTED", ...)`.
      - If either key is present with a non-`bool` value (e.g., `"true"`, `1`, `None`) -> raise `AgcBlockedError("CORRUPT_TRACE_INPUT", ...)`.
  - `load_trace(input_path, ...)` inspects whether `raw_bytes` decodes as a single JSON object (handling both pretty-printed and single-line JSON files):
    - If top-level `redacted` or `session.redacted` is `True` -> immediately raise `AgcBlockedError("PRE_REDACTED_INPUT_UNSUPPORTED", ...)` before format detection.
    - If non-boolean `redacted` on an `agc-trace/v1` or non-harness JSON object -> raise `AgcBlockedError("CORRUPT_TRACE_INPUT", ...)`.
    - If `schema == "agc-trace/v1"` and unredacted (`redacted` absent or `False`): strip hidden chain-of-thought keys (`_strip_reasoning`), validate `session` (dict) and `events` (list of dicts), verify explicit `fmt`/`harness` arguments if provided (`source.format == fmt` when `fmt != "auto"`; `session.harness == expected_harness` when `harness is not None`, failing with `UNSUPPORTED_TRACE_FORMAT` on mismatch), populate missing `source.sha256` from `raw_bytes` if absent, normalize via `normalize_trace_ir()`, and apply `redact_trace_payload()` only when `redact_paths=True`.
  - `analyze_trace` and `analyze_work_package` invoke `normalize_trace_ir()` at ingress, so both CLI piping (`agc trace --redact-paths` -> `agc analyze`) and Python API calls fail closed deterministically with `PRE_REDACTED_INPUT_UNSUPPORTED`.

### 2.2 Canonical IR Envelope, Idempotence & Serialized Schema (`agc_core/canonical_ir.py`)

- **Input Envelope of `normalize_trace_ir(raw_trace: dict[str, Any]) -> dict[str, Any]`:**
  - Accepts ONLY a trace dictionary (`agc-trace/v1` produced by `trace_adapter.py`, reloaded from JSON, or a legacy/synthetic in-memory trace dict with `session`/`events`). It does **not** accept raw JSONL bytes or `(line_no, rec)` tuples.
  - Pure function: returns newly constructed dicts/lists and never mutates caller input.
  - **Idempotence Invariant:** `normalize_trace_ir(normalize_trace_ir(x)) == normalize_trace_ir(x)` holds for all 4 native formats and all legacy/in-memory trace dicts.
- **Exact Top-Level Serialized Layout:**
  ```json
  {
    "schema": "agc-trace/v1",
    "ir_version": "agc-ir/v1",
    "source": {
      "path": "...",
      "format": "...",
      "sha256": "...",
      "line_count": 0,
      "malformed_lines": 0,
      "truncated_records": 0
    },
    "session": {
      "session_id": "...",
      "raw_session_id": "...",
      "identity_quality": "native | fallback",
      "harness": "antigravity | codex | unknown",
      "cwd": "... | null",
      "terminal_status": "completed | incomplete | failed | unknown",
      "model": "... | null",
      "governance_version": "...",
      "has_truncated_output": false,
      "has_unknown_file_change": false,
      "token_usage": { "...": "..." }
    },
    "events": [ ... ],
    "token_records": [ ... ],
    "turn_lifecycle": [ ... ]
  }
  ```
  - `schema` remains `"agc-trace/v1"` for full backward compatibility; `ir_version` is explicitly serialized at top level as `"agc-ir/v1"`; `token_records` and `turn_lifecycle` are explicitly serialized at top level alongside `events`.
  - Optional `session` keys (`parent_session_id`, `forked_from_id`, `aborted_turns_count`, `session_role_hint`) are preserved when present.

#### A. Immutable Canonical Identity
- Native parsers track `native_session_id: str | None` explicitly (initialized to `None`, using an internal sentinel `_PENDING_SESSION_ID` for pre-`session_meta` events rather than comparing `session_id == source_label`):
  - `codex_rollout`: `session_meta.payload.id`
  - `codex_exec_json`: `thread.started.thread_id`
  - `agy_stream_json`: `init.conversation_id` or `init.session_id`
  - `agy_transcript`: `None`
- When `native_session_id` is present (non-empty string): `raw_session_id = session_id = native_session_id`, `identity_quality = "native"` — **preserved verbatim even if equal to the input filename or `source_label`**.
- When no native ID exists: `raw_session_id = session_id = f"unattributed:{source_sha256[:16]}"`, `identity_quality = "fallback"` — opaque, deterministic, path-free, never leaking file paths or `source_label`.
- For legacy/in-memory trace dicts lacking `raw_session_id`/`identity_quality`:
  - Non-empty `session.session_id` not equal to `"unknown"` and not prefixed with `"unattributed:"` -> `raw_session_id = session.session_id`, `identity_quality = "native"`.
  - Prefixed with `"unattributed:"` -> preserved with `identity_quality = "fallback"`.
  - Missing, empty, or `"unknown"` -> `f"unattributed:{sha16}"` using valid 64-hex `source.sha256` if present, else SHA-256 of canonical path-free JSON of `(events, session_without_path)`.
- Optional lineage fields preserved on `session` when non-empty strings:
  - `parent_session_id`: from `session_meta.payload.parent_session_id` or `session_meta.payload.source.subagent.thread_spawn.parent_thread_id`.
  - `forked_from_id`: from `session_meta.payload.forked_from_id`.

#### B. Sequence, Ordering (`seq=None` Safe Across Consumers) & Timestamps
- `opt_seq(value: Any) -> int | None`: returns `value` iff `isinstance(value, int) and not isinstance(value, bool)`, else `None`. **Never coerces `None` to `0`.**
- `event_sort_key(ev: dict[str, Any]) -> tuple[str, int, int, str]`:
  `(str(ev.get("session_id") or ""), 0 if seq is not None else 1, seq if seq is not None else 0, str(ev.get("event_id") or ev.get("evidence_ref") or ""))` — orders integer `seq`s ascending and places `None` strictly after all ints.
- `classify_timestamp(raw: Any) -> tuple[str | None, str]`:
  - `None` or whitespace-only string -> `(None, "missing")`
  - Valid timezone-aware ISO-8601 string (`Z` or explicit UTC offset) -> `(raw.strip(), "observed")`
  - Unparseable, naive (missing tzinfo), or non-string -> `(None, "invalid")`
- **Consumer Migration for `seq=None` (Fail-Closed Ordering, Zero Crashes):**
  - `agc_core/review_eval.py`:
    - `find_clock_regressed_sessions`: sort only events with non-`None` `opt_seq` ascending when checking within-session timestamp regression (do not coerce `None` to `0`).
    - `compare_events_order`: for same-session events, read `sq_a = opt_seq(ev_a.get("seq"))`, `sq_b = opt_seq(ev_b.get("seq"))`. If either is `None`: compare strict parsed UTC timestamps if both are valid and distinct (and session is not clock-regressed); otherwise return `None` (unverifiable ordering — never coerce `None` to `0`!).
    - `order_cross_session_events`:
      - Single-session: if any event has `opt_seq(e.get("seq")) is None`, return `(sorted(events, key=event_sort_key), False)` (fail closed unless all have strictly distinct valid timestamps; keeping fail-closed `False` whenever `seq is None` prevents false ordering claims!).
      - Multi-session: if any event has `opt_seq(e.get("seq")) is None`, return `(list(events), False)` (fail closed); otherwise sort by `(dt, seq)` with non-`None` `opt_seq`.
    - `evaluate_reviewer_audit_sequence` (`_det_key`): delegate to `event_sort_key(e)`.
  - `agc_core/analytics.py`:
    - `_collect_saved_snapshot_paths`: store `opt_seq(inv.get("seq"))` instead of `int(inv["seq"])` (no `TypeError` on `seq=None`).
    - `_scan_agc_invocations`: use `event_sort_key(e)` for fallback deterministic ordering; store `opt_seq(inv.get("seq"))` for `last_resolution_seq` and `resolve_history` (never `int(None)`).
    - `_compute_read_boundary`: handle `opt_seq` cleanly (returning `min_seq: int | None` and `boundary_ev` when present).
    - `_find_canonical_read_ordered`: when `boundary_event is not None`, rely on `compare_events_order(boundary_event, f)` (which fails closed on `seq=None`); when falling back to `min_seq` without `boundary_event`, if `opt_seq(f.get("seq")) is None` or `min_seq is None`, set `saw_unverifiable = True` (never `int(None)` or `None -> 0`!).

#### C. Lossless Event Provenance
Every normalized event in `events[]` carries:
- `seq`: `int | None` (via `opt_seq`), `session_id`: canonical `session_id`
- `timestamp_utc`: `str | None`, `timestamp_status`: `"observed" | "missing" | "invalid"`
- `result_timestamp_utc`: `str | None` (`None` when unpaired/unobserved):
  - `agy_transcript`: paired `GENERIC.created_at`
  - `agy_stream_json`: `step_update.timestamp` when result observed
  - `codex_rollout`: `item_completed` record `timestamp` for `CommandExecution` (propagated to `run_command` AND all derived `read_file` events), `FileChange`, `SubAgentActivity`; fallback `function_call_output`/`custom_tool_call_output` record `timestamp` propagated to `run_command`, all derived `read_file` events, `apply_patch`, and `spawn_agent`/`update_plan`; `None` on unpaired EOF flush.
  - `codex_exec_json`: `item.completed` record `timestamp` propagated to `command_execution`, derived `read_file` events, `file_change`, `collab_tool_call`.
- `cwd`: `str | None` (non-sticky):
  - `codex_rollout`: `current_cwd` initializes from `session_meta.cwd`, updates on EVERY `turn_context` carrying `"cwd"` (clearing to `None` if explicitly empty/null), and is snapshotted at call-start (`args.workdir or current_cwd`) into `pending_calls[cid]["cwd"]` so paired flushes and pending EOF flushes preserve call-start `cwd`. `CommandExecution` and `FileChange` use `item.cwd or current_cwd`. (`session["cwd"]` retains initial observed cwd for backward compatibility.)
  - `codex_exec_json`: `item.cwd or rec.cwd` per event only — never carried across records, leaving missing `cwd` explicitly `None`.
  - `agy_stream_json`: `rec.cwd or init_cwd` (else `None`).
  - `agy_transcript`: `rec.cwd` / tool arg `Cwd` (else `None`).
- `direct_argv`: `list[str] | None`:
  - Non-empty `list` command where `os.path.basename(parts[0]) in {"zsh", "bash", "sh", "dash", "ksh"}` and `len(parts) >= 3` and `parts[-2] in {"-c", "-lc"}` -> shell wrapper: unwrap `command = parts[-1]`, `direct_argv = None`.
  - Any other non-empty `list` command (e.g., `["pytest", "-q", "tests/a b.py"]`, `["python3", "-c", "print(1)"]`) -> `direct_argv = [str(x) for x in raw_command]` alongside display `command = " ".join(parts)`.
  - Plain string command -> `direct_argv = None`.
- **Unknown/Partial File Changes (`malformed_lines` & `has_unknown_file_change`):**
  - `source["malformed_lines"]`: guaranteed non-negative `int`.
  - `session["has_unknown_file_change"]`: `bool`.
  - In `_emit_codex_file_change_events`: if `changes` is missing/empty/non-collection, OR ANY entry in a dict/list batch lacks a valid parseable path (even in a mixed batch), emit all valid parsed entries AND emit a targetless pending write event (`tool_name="edit_file"`, `raw_tool_name="file_change_unknown"`, `target_path=None`, `result_observed=False`, `truncated=True`, `call_id=f"{call_id}:fc:unknown"`) and set `has_unknown_file_change = True`.
  - In `apply_patch` (`_flush_rollout_call`): if `patch_text` is empty/unparseable, yields zero valid targets, OR contains ANY `*** Add File:` / `*** Update File:` / `*** Delete File:` / `*** Move to:` directive with an empty/unparseable path (even in a mixed patch), emit all valid parsed entries AND emit a targetless pending write event (`tool_name="edit_file"`, `raw_tool_name="apply_patch_unknown"`, `target_path=None`, `result_observed=False`, `truncated=True`, `call_id=f"{call_id}:unknown"`) and set `has_unknown_file_change = True`.
  - `normalize_trace_ir()` also sets `session["has_unknown_file_change"] = True` whenever any normalized event has `tool_name in {"write_file", "edit_file"}` and `target_path is None`.

#### D. Unified `token_records[]` & `turn_lifecycle[]` Mapping Contract

##### 1. Strict Usage Validator (`validate_usage_fields(raw_usage)`)
- Recognized keys: `input_tokens`, `output_tokens`, `cache_read_tokens` (alias: `cached_input_tokens`), `reasoning_output_tokens`, `total_tokens`.
- Normalized output dict always has keys `input_tokens`, `output_tokens`, `cache_read_tokens`, `reasoning_output_tokens`, `total_tokens` — each is `int >= 0` (non-`bool`) or `None`. **Invalid values are NEVER passed through; they are normalized to `None` and recorded in `usage_invalid_reasons`.**
- Stable `usage_invalid_reasons` codes (emitted in deterministic sorted order):
  - `"usage_not_a_dict"` — `raw_usage` is not a `dict`
  - `"explicit_null:<field>"` — recognized key present in `raw_usage` with value `None`
  - `"non_int_or_negative:<field>"` — recognized key present with `bool`, non-`int`, or `< 0`
  - `"conflicting_cache_read_aliases"` — both `cached_input_tokens` and `cache_read_tokens` present with distinct valid values
  - `"cache_read_without_input"` — valid `cache_read_tokens` present while `input_tokens` is `None`
  - `"cache_read_exceeds_input"` — `cache_read_tokens > input_tokens`
  - `"reasoning_without_output"` — valid `reasoning_output_tokens` present while `output_tokens` is `None`
  - `"reasoning_exceeds_output"` — `reasoning_output_tokens > output_tokens`
  - `"no_valid_token_counts"` — none of `input_tokens`, `output_tokens`, `total_tokens` is a valid non-negative int
- `usage_valid = (len(usage_invalid_reasons) == 0)`.

##### 2. Per-Harness `token_records[]` Extraction Table
Common fields on every entry: `record_index` (0-based int), `line_number` (`int | None`), `seq` (`int | None`), `session_id`, `harness`, `record_kind` (`"per_call_usage" | "cumulative_thread" | "cumulative_token_count" | "terminal_summary"`), `source_type`, `is_checkpoint` (`bool`), `timestamp_utc`, `timestamp_status`, `response_id`, `turn_index` (`int | None`), `reset_proven` (`bool`), `input_tokens`, `output_tokens`, `cache_read_tokens`, `reasoning_output_tokens`, `total_tokens`, `usage_valid` (`bool`), `usage_invalid_reasons` (`list[str]`).

| Source Format | Trigger Condition | `record_kind` | `source_type` | Validated Dict | `is_checkpoint` | `turn_index` / `response_id` | `reset_proven` Transition |
|---|---|---|---|---|---|---|---|
| `agy_transcript` | `PLANNER_RESPONSE` with any recognized usage key in `rec` or `"usage" in rec` | `per_call_usage` | `PLANNER_RESPONSE` | `rec["usage"]` if `"usage" in rec` else recognized keys subset of `rec` | `False` | 1-based planner turn counter / `rec.response_id or rec.id` | `False` |
| `agy_transcript` | `CHECKPOINT` with any recognized usage key in `rec` or `"usage" in rec` | `per_call_usage` | `CHECKPOINT` | `rec["usage"]` if `"usage" in rec` else recognized keys subset of `rec` | `True` | current planner turn counter or `None` / `None` | `True` |
| `agy_stream_json` | `step_update` with `"usage" in rec` | `per_call_usage` | `step_update.usage` | `rec["usage"]` | `False` | `opt_seq(rec.step_index)` / `rec.call_id` | `False` |
| `agy_stream_json` | `result` with `"usage" in rec` | `terminal_summary` | `result.usage` | `rec["usage"]` | `False` | `opt_seq(rec.num_turns)` / `None` | `False` |
| `codex_rollout` | `token_usage_record` with `"thread_token_usage" in pl` | `cumulative_thread` | `token_usage_record.thread_token_usage` | `pl["thread_token_usage"]` | `False` | `turns_started or None` / `pl.response_id` | `pending_thread_reset` (then reset to `False`) |
| `codex_rollout` | `token_usage_record` with `"usage" in pl` | `per_call_usage` | `token_usage_record.usage` | `pl["usage"]` | `False` | `turns_started or None` / `pl.response_id` | `False` |
| `codex_rollout` | `event_msg(token_count)` with `isinstance(pl.info, dict)` and `"total_token_usage" in pl.info` | `cumulative_token_count` | `token_count.total_token_usage` | `pl.info["total_token_usage"]` | `False` | `turns_started or None` / `None` | `pending_tc_reset` (then reset to `False`) |
| `codex_rollout` | `event_msg(token_count)` with `isinstance(pl.info, dict)` and `"last_token_usage" in pl.info` | `per_call_usage` | `token_count.last_token_usage` | `pl.info["last_token_usage"]` | `False` | `turns_started or None` / `None` | `False` |
| `codex_exec_json` | `turn.completed` with `"usage" in rec` | `per_call_usage` | `turn.completed` | `rec["usage"]` | `False` | `turns_started or None` / `None` | `False` |
| Legacy in-memory (no `token_records`) | `session.token_usage.status == "observed"` | `accounting` map below | `legacy_session_token_usage` | non-`None` recognized keys of `session.token_usage` | `False` | `None` / `None` | `False` |

- **`codex_rollout` compaction reset state machine:** Any `compacted` record, `response_item(type="compaction")`, or `item_completed(item.type="ContextCompaction")` sets BOTH `pending_thread_reset = True` and `pending_tc_reset = True`. Each flag is independently consumed (set back to `False`) on the next emitted `cumulative_thread` or `cumulative_token_count` record respectively. Note: `token_count` with `pl.info is None` (pre-turn heartbeat) emits no record.
- **Legacy `session.token_usage.accounting` -> `record_kind` map:**
  - `"terminal_result_summary"` -> `"terminal_summary"`
  - `"cumulative_session_total"` -> `"cumulative_thread"`
  - `"sum_of_per_turn_usage"`, `None`, or any other value -> `"per_call_usage"`
  - When `session.token_usage.status != "observed"` (or missing), `token_records = []`.

##### 3. Per-Harness `turn_lifecycle[]` Extraction Table
Common fields on every entry: `index` (0-based int), `line_number` (`int | None`), `seq` (`int | None`), `session_id`, `harness`, `kind` (one of the 9 `TURN_LIFECYCLE_KINDS`), `timestamp_utc`, `timestamp_status`, `turn_index` (`int | None`), `turn_id` (`str | None`), `call_id` (`str | None`), `status` (`str | None`), `reset_proven` (`bool`).

| Source Format | Raw Record / Condition | `kind` | `turn_index` | `turn_id` | `call_id` | `status` |
|---|---|---|---|---|---|---|
| `agy_transcript` | `PLANNER_RESPONSE` with non-empty `tool_calls` | `planner_tool_call` | 1-based planner counter | `None` | first `tool_calls[0].id` or `None` | `rec.status` |
| `agy_transcript` | `PLANNER_RESPONSE` without `tool_calls` (with content or `status=="DONE"`) | `planner_done` | 1-based planner counter | `None` | `None` | `rec.status` |
| `agy_transcript` | `GENERIC` | `tool_result` | current planner counter or `None` | `None` | paired `call_id` or `None` | `rec.status` |
| `agy_stream_json` | `init` | `session_init` | `None` | `None` | `None` | `None` |
| `agy_stream_json` | `step_update` with `tool_name` | `tool_result` | `opt_seq(rec.step_index)` | `None` | `rec.call_id or f"line-{line_no}"` | `rec.state` |
| `agy_stream_json` | `result` | `stream_result` | `opt_seq(rec.num_turns)` | `None` | `None` | `rec.status` |
| `codex_rollout` | `session_meta` | `session_init` | `None` | `None` | `None` | `None` |
| `codex_rollout` | `event_msg(task_started)` | `turn_started` | incremented `turns_started` | `pl.turn_id` | `None` | `"started"` |
| `codex_rollout` | `event_msg(task_complete)` | `turn_completed` | `turns_started or None` | `pl.turn_id` | `None` | `"completed"` |
| `codex_rollout` | `event_msg(turn_aborted)` | `turn_aborted` | `turns_started or None` | `pl.turn_id` | `None` | `pl.reason or "aborted"` |
| `codex_rollout` | `response_item(function_call / custom_tool_call)` (tracked) | `planner_tool_call` | `turns_started or None` | `None` | `call_id` | `None` |
| `codex_rollout` | `response_item(*_output)` (paired) or `item_completed(CommandExecution / FileChange / SubAgentActivity)` | `tool_result` | `turns_started or None` | `pl.turn_id` | `call_id` | `item.status` or `None` |
| `codex_exec_json` | `thread.started` | `session_init` | `None` | `None` | `None` | `None` |
| `codex_exec_json` | `turn.started` | `turn_started` | incremented `turns_started` | `rec.turn_id` | `None` | `"started"` |
| `codex_exec_json` | `turn.completed` | `turn_completed` | `turns_started or None` | `rec.turn_id` | `None` | `"completed"` |
| `codex_exec_json` | `turn.failed` or `error` | `turn_failed` | `turns_started or None` | `rec.turn_id` | `None` | `"failed"` |
| `codex_exec_json` | `item.completed(command_execution / file_change / collab_tool_call)` | `tool_result` | `turns_started or None` | `None` | `item.id` | `item.status` |
| Legacy in-memory (no `turn_lifecycle`) | Derived from `events[]` + `session.terminal_status` | `session_start`->`session_init`, tool->`planner_tool_call` (+`tool_result` if `result_observed`), `assistant_message`->`planner_done`, `session_end`->`stream_result`, terminal fallback->`turn_completed`/`turn_failed` | `None` | `None` | `ev.call_id` | derived |

---

### 2.3 Unified Emit Redactor (`agc_core/emit_redactor.py`)

#### A. Home Prefix & Pattern Detection
- `collect_home_prefixes(active_home: str | None = None) -> tuple[str, ...]`: collects raw `active_home` (default `os.environ.get("HOME") or str(Path.home())`) and `Path(active_home).resolve()` (handles macOS `/var` -> `/private/var`), strips trailing `/`, ignores `"/"`, deduplicates, and sorts longest-first.
- `redact_text(text: str, *, active_home: str | None = None) -> str`:
  - Boundary-aware replacement for each active home prefix: `re.escape(prefix) + r"(?=$|[/\\:\s\"'`,;\]\)\}>])"` -> `"<HOME>"` (prevents corrupting `/tmp/helper` when `HOME=/tmp/h`).
  - POSIX home regex: `(?<![A-Za-z0-9_])(?:/private)?(?:/Users|/home)/[^/\s\"'`,;:\]\)\}>\\]+` -> `"<HOME>"`.

#### B. Two-Pass Collision-Free Display Alias Reservation (`redact_payload`)
1. **Pass 1 (Collect & Reserve):** Traverse all nested `dict` keys (str), `dict` values, `list`s, and `tuple`s:
   - Compute `base = redact_text(s, active_home=...)`.
   - If `base == s`: add `s` to `reserved_literals`.
   - If `base != s`: add `s` to `base_to_raws[base]`.
2. **Alias Allocation (Deterministic):**
   - `reserved = set(reserved_literals)`, `alias_map = {}`.
   - For each `base` in `sorted(base_to_raws)`:
     - `raws = sorted(base_to_raws[base])`
     - If `len(raws) == 1` and `base not in reserved`: assign `alias_map[raws[0]] = base`; `reserved.add(base)`.
     - Otherwise (multiple distinct raw strings collapse to `base`, OR literal `base` already exists in `reserved`): for each `raw` in `raws`, compute `h8 = sha256(raw)[:8]`, start at `cand = f"{base}#{h8}"`, increment `-2`, `-3`, ... while `cand in reserved`, then assign `alias_map[raw] = cand` and `reserved.add(cand)`.
3. **Pass 2 (Rewrite):** Rewrite every nested string AND dict key via `alias_map.get(s, s)`.
   - **Invariant:** Every dict preserves exact key cardinality (`len(redacted_d) == len(d)`), zero literal keys are overwritten, no generated `#hash8` alias can collide with a pre-existing literal `#hash8` key/value, and zero raw home prefixes leak.

#### C. Explicit Stamp, Markdown Alias Consistency & Complete Error Boundary
- `redact_trace_payload(trace_payload, *, active_home=None) -> dict[str, Any]`: runs `redact_payload` and sets top-level `"redacted": True`.
- `redact_blocked_error(exc: AgcBlockedError, *, active_home=None) -> AgcBlockedError`: builds a new `AgcBlockedError(exc.reason, code=exc.code, **redact_payload(exc.extra))`.
- **`load_trace(..., redact_paths=True)` error isolation:** Catches `AgcBlockedError` inside `load_trace`, stores `redacted_exc = redact_blocked_error(exc)`, exits the `except` block, and executes `raise redacted_exc from None` — guaranteeing BOTH `__cause__ is None` AND `__context__ is None` so raw paths never leak via exception chaining.
- **`cli.py` error & emit boundary:**
  - Detect `redact_requested = "--redact-paths" in raw_argv` BEFORE `argparse` parses `argv`.
  - `_RedactingArgumentParser(argparse.ArgumentParser)` overrides `_print_message` to pass output through `redact_text` when `redact_requested` is True (redacting usage and `argparse` error streams on invalid flags/arguments).
  - Top-level `except AgcBlockedError` passes the emitted JSON error payload through `redact_payload` when `redact_requested` is True.
  - `_run_analyze_cmd` ALWAYS calls `load_trace(..., redact_paths=False)` internally, runs full analysis on canonical raw inputs, and ONLY AFTER analysis completes:
    - If `args.redact_paths` is True: **first** compute `payload = redact_payload(payload)` once (applying full two-pass collision-free `#hash8` alias reservation across the entire structured report dict).
    - If `args.output_format == "markdown"`: render `text = render_markdown_report(payload)` **from that already-redacted `payload`** (so Markdown receives the exact same collision-free `#hash8` aliases as JSON!), then pass `redact_text(text)` only as a defensive final safeguard against any literal home strings.
    - Else (`json`): serialize `json.dumps(payload, indent=2)` from that redacted `payload`.
  - **Exact `PR20 §4` Parity Guarantee:** Running `agc analyze` on canonical raw inputs under `$HOME/...` (with `--input`, `--state`, `--library`, `--checks`, `--review-record`) produces IDENTICAL E/M/U/NA/AU opportunity statuses, reason codes, counts, metrics, and token counts with `--redact-paths` ON vs OFF, with ZERO raw `$HOME` / `/Users/<user>` / `/home/<user>` leakage in stdout, stderr, or `--output`.

---

## 3. File Plan & Execution Order

| Step | File | Action | Target Size / Complexity |
|---|---|---|---|
| 1 | `agc_core/emit_redactor.py` | Create | ~130–170 LOC, max CC `< 12` |
| 2 | `agc_core/canonical_ir.py` | Create | ~280–360 LOC, max CC `< 15` |
| 3 | `agc_core/trace_adapter.py` | Edit (minimal wiring) | Remove duplicate `_redact_*`; use `canonical_ir` builders; populate lossless IR fields (`raw_session_id`, `identity_quality`, `parent_session_id`/`forked_from_id`, `cwd`, `direct_argv`, `result_timestamp_utc`, partial `FileChange`/`apply_patch` targetless pending write, `token_records`, `turn_lifecycle`), pre-redacted & canonical `agc-trace/v1` JSON ingress handling, `from None` error isolation, `redact_trace_payload` |
| 4 | `agc_core/review_eval.py` | Edit (minimal `seq=None` safety) | Use `opt_seq` and `event_sort_key` in `find_clock_regressed_sessions`, `compare_events_order`, `order_cross_session_events`, and `_det_key` so `seq=None` fails closed instead of coercing to `0` |
| 5 | `agc_core/analytics.py` | Edit (minimal wiring + `seq=None` safety) | Call `normalize_trace_ir()` at ingress of `analyze_trace` and `analyze_work_package`; replace `int(inv["seq"])` and `int(e.get("seq") or 0)` with `opt_seq` / `event_sort_key` fail-closed handling |
| 6 | `agc_core/cli.py` | Edit (minimal wiring) | `_RedactingArgumentParser`, canonical-internal `analyze` + single `redact_payload` before JSON/Markdown emit, redacted `AgcBlockedError` JSON payloads |
| 7 | `agc_core/__init__.py` | Edit (minimal exports) | Export `IR_VERSION`, `normalize_trace_ir`, `opt_seq`, `event_sort_key`, `redact_payload`, `redact_text`, `redact_trace_payload`, `redact_blocked_error` |
| 8 | `tests/test_canonical_ir_and_redactor.py` | Create | Comprehensive TDD unit tests covering every contract and edge case below |

---

## 4. Verification Matrix

1. **New Unit Tests (`tests/test_canonical_ir_and_redactor.py`):**
   - `PR20 §4` canonical parity: `$HOME/demo` inputs across `agc analyze` (JSON & Markdown, single-trace & work-package, with `--state` / `--checks` / `--library` / `--review-record`) produce identical E/M/U statuses, reason codes, counts, and token counts with `--redact-paths` ON vs OFF, and zero `$HOME` / `/Users/` / `/home/` leaks in stdout/stderr/`--output`.
   - Markdown + JSON collision-free alias parity: two colliding paths (`/Users/alice/report`, `/Users/bob/report`) in one report emit distinct `#hash8` display aliases in BOTH JSON and rendered Markdown.
   - `redacted: true` & `session.redacted: true` fail-closed ingress: piping `agc trace --redact-paths` output into `agc analyze`, calling `load_trace` on pretty-printed or single-line redacted JSON, and calling `analyze_trace` / `analyze_work_package` directly all raise `AgcBlockedError("PRE_REDACTED_INPUT_UNSUPPORTED")`; non-bool `redacted` fails closed with `CORRUPT_TRACE_INPUT`.
   - Unredacted `agc-trace/v1` save/reload round-trip (`write_trace` -> `load_trace`) AND `normalize_trace_ir(normalize_trace_ir(x)) == normalize_trace_ir(x)` idempotence across all 4 native formats and legacy in-memory dicts.
   - Two-pass collision-free `#hash8` redaction: dict keys + nested strings colliding with literal `<HOME>/...` AND pre-existing literal `<HOME>/...#<hash8>` preserve exact key cardinality, deterministic ordering, and zero raw leakage; boundary check (`HOME=/tmp/h` does not corrupt `/tmp/helper`).
   - Complete error boundary: `load_trace(..., redact_paths=True)` redacts `MISSING_TRACE_INPUT` / `UNSUPPORTED_TRACE_FORMAT` / `PRE_REDACTED_INPUT_UNSUPPORTED` with `__cause__ is None` and `__context__ is None`; CLI `AgcBlockedError` JSON and `argparse` errors under `--redact-paths` leak zero raw home paths.
   - Canonical identity: native ID preserved verbatim even when equal to input filename / `source_label` (`identity_quality="native"`); absent native ID produces opaque path-free `unattributed:<sha256[:16]>` (`identity_quality="fallback"`); `parent_session_id` and `forked_from_id` preserved from `session_meta`.
   - End-to-end `seq=None` safety: `opt_seq(None) is None`, `opt_seq(True) is None`, `opt_seq(0) == 0`, `event_sort_key` places `None` after ints; end-to-end `analyze_trace` and `analyze_work_package` with `seq=None` on `RESOLVED`/`LOADED` governance invocations, reads/writes, and cross-session reviewer events succeed without `TypeError` and fail closed to `U` when ordering is unverifiable.
   - Lossless event provenance: non-sticky `turn_context.cwd` across `codex_rollout` turns + call-start `cwd` on paired & EOF flush; `codex_exec_json` `item.cwd`/`rec.cwd` non-sticky with missing explicitly `None`; `direct_argv` preserved for non-shell argv lists (incl. `["python3", "-c", ...]`) and `None` for shell wrappers/strings; partial/pathless `FileChange` (mixed dict & list, empty) and `apply_patch` (mixed & unparseable) emit targetless pending write (`target_path=None, result_observed=False, truncated=True`) + `has_unknown_file_change=True`; `result_timestamp_utc` attached across all 4 formats (incl. fallback `apply_patch` & derived `read_file`) and `None` when unpaired.
   - Unified `token_records[]` & `turn_lifecycle[]`: verify exact `record_kind`, `source_type`, `kind`, `turn_index`, `turn_id`, `status`, `timestamp_status`, `response_id`, `reset_proven` compaction transitions (including independent consumption of `pending_thread_reset` / `pending_tc_reset`), `usage_valid` + `usage_invalid_reasons` (bool, negative, explicit `null`, absent optional -> `None`, `cache_read > input`, `reasoning > output`, conflicting aliases), and legacy `session.token_usage` accounting mapping without mutating caller dicts.
2. **Regression Suite:** All `89/89` existing tests (incl. narrow loopback `test_studio.py` and `test_governance_neutral.py`), `0` failures, `0` skips.
3. **Static & Quality Checks:**
   - `python3 -m py_compile` on all `agc_core/*.py` and `tests/*.py`.
   - **Scoped Privacy Leak Scan:**
     - Real active operator home directory (`os.environ["HOME"]` / `str(Path.home())`) MUST have **`0` matches** across all modified/added tracked repo files (`agc_core/`, `docs/`, `tests/`) and all emitted `--redact-paths` test outputs.
     - Literal `/Users/` or `/home/` strings in `agc_core/*.py` MUST have **`0` matches** outside the redaction regex constant in `agc_core/emit_redactor.py`.
     - Synthetic placeholder fixtures in `tests/` and `docs/` (e.g., `/Users/alice`, `/Users/bob`, `/Users/example-operator`, `/home/bob`) are explicitly allowlisted; any non-placeholder operator path is a failure.
   - AST Cyclomatic Complexity & LOC delta audit vs `f7ccb6bb079d89410f17ae9537bf75eb2248f172`.
