# P2B-ARCH-01 Implementation Plan: Single-Path Canonical IR & Unified Emit Redactor

- **Work Package:** `P2B-ARCH-01` (Phase 2B Architectural Milestone A)
- **Workflow Tier & Gates:** `W2 — Standard` | Gate 1: `P2B-ARCH-01-PLAN` (`L3`, before coding) | Gate 2: `P2B-ARCH-01-PREPR` (`L3`, whole-branch before handoff)
- **Base Commit:** `f7ccb6bb079d89410f17ae9537bf75eb2248f172`
- **Feature Branch:** `feat/p2b-arch-01-canonical-ir`
- **Constraints:** Python `>= 3.11` stdlib-only, `0` new dependencies, passive offline CLI preserved, zero daemons/hooks, zero production or global-governance edits, `100%` backward compatibility with all `89/89` existing unit tests on base commit.

---

## 1. Architectural Goal & Scope Boundary

Establish a single-path, lossless canonical internal representation (`agc_core/canonical_ir.py`) and a single-authority emit-time output/error redactor (`agc_core/emit_redactor.py`) that all downstream Phase 2B observability units (`token_metering`, `scoped_eval`, `reviewer_classifier`) can consume without dual-path drift or pre-redaction corruption.

### In Scope
1. **New module `agc_core/canonical_ir.py` (~250–380 LOC, max CC `< 15`/fn):** Single-authority `normalize_trace_ir(raw_trace)` normalizing all 4 native harness formats (`codex_rollout`, `codex_exec_json`, `agy_transcript`, `agy_stream_json`) AND legacy/in-memory trace dicts into one canonical IR schema, plus explicit fail-closed pre-redacted ingress rejection (`PRE_REDACTED_INPUT_UNSUPPORTED`).
2. **New module `agc_core/emit_redactor.py` (~120–180 LOC, max CC `< 12`/fn):** Pure emit-time redactor with two-pass collision-free display alias reservation (`<HOME>...#<hash8>`), explicit `"redacted": true` stamp for emitted `agc-trace/v1` payloads, and complete error-boundary redaction (`AgcBlockedError`, `load_trace(..., redact_paths=True)` with `from None` cause/context isolation, and `argparse` / CLI error output).
3. **Minimal surgical wiring (`agc_core/trace_adapter.py`, `agc_core/cli.py`, `agc_core/analytics.py`, `agc_core/__init__.py`):**
   - `trace_adapter.py` populates lossless IR provenance and delegates redaction to `emit_redactor.py`.
   - `cli.py` `analyze` parses and evaluates canonical raw traces internally (`redact_paths=False`) and applies `emit_redactor` strictly on emitted JSON/Markdown output and error streams when `--redact-paths` is active, guaranteeing `PR20 §4` parity.
   - `analytics.py` normalizes every trace through `normalize_trace_ir()` at ingress of `analyze_trace` and `analyze_work_package`.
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
  - `normalize_trace_ir(raw_trace)` checks `raw_trace.get("redacted")` and `raw_trace.get("session", {}).get("redacted")` BEFORE any other processing:
    - If either is `True` -> raise `AgcBlockedError("PRE_REDACTED_INPUT_UNSUPPORTED", ...)`.
    - If either is present and not `bool` (e.g., `"true"`, `1`) -> raise `AgcBlockedError("CORRUPT_TRACE_INPUT", ...)`.
    - If `raw_trace` is not a `dict` -> raise `AgcBlockedError("CORRUPT_TRACE_INPUT", ...)`.
  - `load_trace(input_path, ...)` inspects whether `raw_bytes` decodes as a single JSON object (handling both pretty-printed and single-line `agc-trace/v1` JSON files):
    - If top-level `redacted` or `session.redacted` is `True` -> immediately raise `AgcBlockedError("PRE_REDACTED_INPUT_UNSUPPORTED", ...)` before format detection.
    - If non-boolean `redacted` on a non-harness JSON object -> raise `AgcBlockedError("CORRUPT_TRACE_INPUT", ...)`.
    - If `schema == "agc-trace/v1"` and unredacted (`redacted` absent or `False`): validate explicit `fmt`/`harness` hints if provided, strip hidden chain-of-thought keys (`_strip_reasoning`), validate `session` (dict) and `events` (list of dicts), normalize via `normalize_trace_ir()`, and apply `redact_trace_payload()` only if `redact_paths=True`.
  - `analyze_trace` and `analyze_work_package` invoke `normalize_trace_ir()` at ingress, so both CLI piping (`agc trace --redact-paths` -> `agc analyze`) and Python API calls fail closed deterministically with `PRE_REDACTED_INPUT_UNSUPPORTED`.

### 2.2 Canonical IR Schema (`agc_core/canonical_ir.py`)

`IR_VERSION = "agc-ir/v1"`. `normalize_trace_ir(raw_trace)` is pure (does not mutate caller dicts/lists) and guarantees every returned trace conforms to one unified shape:

#### A. Immutable Canonical Identity
- `session["raw_session_id"]`: immutable canonical identity string.
- `session["identity_quality"]`: strictly `"native"` or `"fallback"`.
- `session["session_id"]`: equals `raw_session_id` (until work-package collision disambiguation if duplicate traces are combined).
- **Resolution rules:**
  - Native parsers extract explicit `native_session_id`:
    - `codex_rollout`: `session_meta.payload.id`
    - `codex_exec_json`: `thread.started.thread_id`
    - `agy_stream_json`: `init.conversation_id` or `init.session_id`
    - `agy_transcript`: `None` (no native session ID in transcript JSONL)
  - When `native_session_id` is present (non-empty string): `raw_session_id = native_session_id`, `identity_quality = "native"`. **Preserved verbatim even if equal to the input filename or `source_label`!** Pre-`session_meta` events use an internal sentinel rather than comparing `session_id == source_label`.
  - When no native ID exists: `raw_session_id = f"unattributed:{source_sha256[:16]}"`, `identity_quality = "fallback"`. Never leaks file paths or `source_label`.
  - For legacy/in-memory trace dicts lacking `raw_session_id`/`identity_quality`:
    - If `session.session_id` is a non-empty string other than `"unknown"` and not prefixed with `"unattributed:"`: preserve it as `raw_session_id` with `identity_quality = "native"`.
    - If `session.session_id` starts with `"unattributed:"`: preserve it with `identity_quality = "fallback"`.
    - Otherwise (missing, empty, or `"unknown"`): compute `f"unattributed:{sha16}"` using valid 64-hex `source.sha256` if present, else SHA-256 of canonical path-free JSON of `(events, session_without_path)`.
  - Optional lineage fields on `session`: preserve `parent_session_id` (from `session_meta.payload.parent_session_id` or `session_meta.payload.source.subagent.thread_spawn.parent_thread_id`) and `forked_from_id` (from `session_meta.payload.forked_from_id`) when present as non-empty strings.

#### B. Sequence, Ordering & Timestamp Helpers
- `opt_seq(value: Any) -> int | None`: returns `value` iff `isinstance(value, int) and not isinstance(value, bool)`, else `None`. **Never coerces `None` to `0`.**
- `event_sort_key(ev: dict[str, Any]) -> tuple[str, int, int, str]`:
  `(str(ev.get("session_id") or ""), 0 if seq is not None else 1, seq if seq is not None else 0, str(ev.get("event_id") or ev.get("evidence_ref") or ""))` — deterministically orders integer `seq`s ascending and places `None` strictly after all ints.
- `classify_timestamp(raw: Any) -> tuple[str | None, str]`:
  - `None` or whitespace-only string -> `(None, "missing")`
  - Valid timezone-aware ISO-8601 string (`Z` or explicit UTC offset) -> `(raw.strip(), "observed")`
  - Unparseable, naive (missing tzinfo), or non-string -> `(None, "invalid")`

#### C. Lossless Event Provenance
Every normalized event in `events[]` carries:
- `seq`: `int | None` (via `opt_seq`)
- `session_id`: canonical `session_id`
- `timestamp_utc`: `str | None` + `timestamp_status`: `"observed" | "missing" | "invalid"`
- `result_timestamp_utc`: `str | None` (paired tool result timestamp; `None` if unpaired/unobserved):
  - `agy_transcript`: paired `GENERIC.created_at`
  - `agy_stream_json`: `step_update.timestamp` when result observed
  - `codex_rollout`: `item_completed` record `timestamp` for `CommandExecution` (propagated to `run_command` AND all derived `read_file` events), `FileChange`, `SubAgentActivity`; fallback `function_call_output`/`custom_tool_call_output` record `timestamp` passed into `_flush_rollout_call` and propagated to `run_command`, all derived `read_file` events, `apply_patch`, and `spawn_agent`/`update_plan`; `None` on unpaired EOF flush.
  - `codex_exec_json`: `item.completed` record `timestamp` propagated to `command_execution`, derived `read_file` events, `file_change`, `collab_tool_call`.
- `cwd`: `str | None` (non-sticky):
  - `codex_rollout`: `current_cwd` initializes from `session_meta.cwd`, updates on EVERY `turn_context` carrying `"cwd"` (clearing to `None` if explicitly empty/null), and is snapshotted at call-start (`args.workdir or current_cwd`) into `pending_calls[cid]["cwd"]` so paired flushes and pending EOF flushes NEVER use a later stale `cwd`. `CommandExecution` and `FileChange` use `item.cwd or current_cwd`. (`session["cwd"]` retains initial observed cwd for backward compatibility.)
  - `codex_exec_json`: `item.cwd or rec.cwd` per event only — never carried across records, leaving missing `cwd` explicitly `None`.
  - `agy_stream_json`: `rec.cwd or init_cwd` (else `None`).
  - `agy_transcript`: `rec.cwd` / tool arg `Cwd` (else `None`).
- `direct_argv`: `list[str] | None`:
  - When `raw_command` is a non-empty `list`, check if it is a POSIX shell wrapper (`os.path.basename(parts[0]) in {"zsh", "bash", "sh", "dash", "ksh"}` and `len(parts) >= 3` and `parts[-2] in {"-c", "-lc"}`).
    - Shell wrapper list: unwrap `command = parts[-1]`, set `direct_argv = None`.
    - Non-shell argv list (e.g., `["pytest", "-q", "tests/a b.py"]`, `["python3", "-c", "print(1)"]`): preserve `direct_argv = [str(x) for x in raw_command]` verbatim alongside display `command = " ".join(parts)`.
  - Plain string command: `direct_argv = None`.
- **Unknown/Partial File Changes (`malformed_lines` & `has_unknown_file_change`):**
  - `source["malformed_lines"]`: guaranteed non-negative `int`.
  - `session["has_unknown_file_change"]`: `bool`.
  - In `_emit_codex_file_change_events`: if `changes` is missing/empty/non-collection, or ANY entry in a dict/list batch lacks a valid parseable path (even in a mixed batch!), emit all valid parsed entries AND emit a targetless pending write event (`tool_name="edit_file"`, `raw_tool_name="file_change_unknown"`, `target_path=None`, `result_observed=False`, `truncated=True`, `call_id=f"{call_id}:fc:unknown"`) and set `has_unknown_file_change = True`.
  - In `apply_patch` (`_flush_rollout_call`): if `patch_text` is empty/unparseable, yields zero valid targets, or contains ANY `*** Add File:` / `*** Update File:` / `*** Delete File:` / `*** Move to:` directive with an empty/unparseable path (even in a mixed patch!), emit all valid parsed entries AND emit a targetless pending write event (`tool_name="edit_file"`, `raw_tool_name="apply_patch_unknown"`, `target_path=None`, `result_observed=False`, `truncated=True`, `call_id=f"{call_id}:unknown"`) and set `has_unknown_file_change = True`.
  - `normalize_trace_ir()` also sets `session["has_unknown_file_change"] = True` if any normalized event has `tool_name in {"write_file", "edit_file"}` and `target_path is None`.

#### D. Unified `token_records[]` & `turn_lifecycle[]` (Zero Dual-Path Drift)
- **`TOKEN_RECORD_KINDS`:** `"per_call_usage"`, `"cumulative_thread"`, `"cumulative_token_count"`, `"terminal_summary"`.
- **Fields on every `token_records[]` entry:**
  `record_index`, `line_number`, `seq`, `session_id`, `harness`, `record_kind`, `source_type`, `is_checkpoint`, `timestamp_utc`, `timestamp_status`, `response_id`, `turn_index`, `reset_proven`, `input_tokens`, `output_tokens`, `cache_read_tokens`, `reasoning_output_tokens`, `total_tokens`, `usage_valid`, `usage_invalid_reasons`.
- **Strict `usage_valid` predicate (`validate_usage_fields`):**
  - Recognized fields: `input_tokens`, `output_tokens`, `cache_read_tokens` (alias `cached_input_tokens`), `reasoning_output_tokens`, `total_tokens`.
  - Absent optional key -> normalized value `None` (valid).
  - Explicit `null` (`key in raw and raw[key] is None`), `bool`, negative `int`, or non-`int` on any recognized key -> `usage_valid = False` with explicit reason code.
  - Conflicting `cached_input_tokens` and `cache_read_tokens` in the same dict -> `usage_valid = False`.
  - `cache_read_tokens is not None` requires `input_tokens is not None and cache_read_tokens <= input_tokens`; otherwise `usage_valid = False`.
  - `reasoning_output_tokens is not None` requires `output_tokens is not None and reasoning_output_tokens <= output_tokens`; otherwise `usage_valid = False`.
  - At least one of `input_tokens`, `output_tokens`, `total_tokens` must be a valid non-negative int for `usage_valid = True`.
- **`reset_proven`:** `True` on checkpoint records and on the first cumulative record following an observed compaction/checkpoint boundary (`CHECKPOINT`, `compacted`, `response_item.compaction`, `ContextCompaction`); `False` otherwise.
- **`TURN_LIFECYCLE_KINDS`:** `"turn_started"`, `"turn_completed"`, `"turn_aborted"`, `"turn_failed"`, `"planner_tool_call"`, `"tool_result"`, `"planner_done"`, `"session_init"`, `"stream_result"`.
- **Fields on every `turn_lifecycle[]` entry:**
  `index`, `line_number`, `seq`, `session_id`, `harness`, `kind`, `timestamp_utc`, `timestamp_status`, `turn_index`, `turn_id`, `call_id`, `status`, `reset_proven`.
- **Single-Path Legacy Adaptation in `normalize_trace_ir()`:**
  - Traces already carrying `token_records` / `turn_lifecycle` are validated and normalized through the same builders.
  - Legacy/in-memory trace dicts lacking `token_records` are adapted from `session.token_usage` (when `status == "observed"`, mapping `accounting` to `terminal_summary` / `cumulative_thread` / `per_call_usage`, omitting legacy summary `None` placeholders for unseen optional keys while preserving strict validation on present values; empty list when `status != "observed"`).
  - Legacy/in-memory trace dicts lacking `turn_lifecycle` are deterministically derived from `events[]` (`session_start` -> `session_init`, tool events -> `planner_tool_call` + `tool_result` if `result_observed`, `assistant_message` -> `planner_done`, `session_end` -> `stream_result`, plus terminal `turn_completed`/`turn_failed` fallback from `session.terminal_status` when no terminal marker exists).
  - Result: downstream consumers NEVER branch on "modern IR vs legacy trace".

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
     - If `len(raws) == 1` and `base not in reserved`: assign `alias_map[raws[0]] = base`; `reserved.add(base)` (preserves clean `<HOME>/...` output when collision-free).
     - Otherwise (multiple distinct raw strings collapse to `base`, OR literal `base` already exists in `reserved`): for each `raw` in `raws`, compute `h8 = sha256(raw)[:8]`, start at `cand = f"{base}#{h8}"`, increment `-2`, `-3`, ... while `cand in reserved`, then assign `alias_map[raw] = cand` and `reserved.add(cand)`.
3. **Pass 2 (Rewrite):** Rewrite every nested string AND dict key via `alias_map.get(s, s)`.
   - **Invariant:** Every dict preserves exact key cardinality (`len(redacted_d) == len(d)`), zero literal keys are overwritten, no generated `#hash8` alias can collide with a pre-existing literal `#hash8` key/value, and zero raw home prefixes leak.

#### C. Explicit Stamp & Complete Error Boundary
- `redact_trace_payload(trace_payload, *, active_home=None) -> dict[str, Any]`: runs `redact_payload` and sets top-level `"redacted": True`.
- `redact_blocked_error(exc: AgcBlockedError, *, active_home=None) -> AgcBlockedError`: builds a new `AgcBlockedError(exc.reason, code=exc.code, **redact_payload(exc.extra))`.
- **`load_trace(..., redact_paths=True)` error isolation:** Catches `AgcBlockedError` inside `load_trace`, stores `redacted_exc = redact_blocked_error(exc)`, exits the `except` block, and executes `raise redacted_exc from None` — guaranteeing BOTH `__cause__ is None` AND `__context__ is None` so raw paths can never leak via exception chaining!
- **`cli.py` error & emit boundary:**
  - Detect `redact_requested = "--redact-paths" in raw_argv` BEFORE `argparse` parses `argv`.
  - `_RedactingArgumentParser(argparse.ArgumentParser)` overrides `_print_message` to pass output through `redact_text` when `redact_requested` is True (redacting usage and `argparse` error streams on invalid flags/arguments).
  - Top-level `except AgcBlockedError` passes the emitted JSON error payload through `redact_payload` when `redact_requested` is True.
  - `_run_analyze_cmd` ALWAYS calls `load_trace(..., redact_paths=False)` internally, runs full analysis on canonical raw inputs, and ONLY when `args.redact_paths` is True applies `redact_payload(payload)` (plus `redact_text` on rendered Markdown) before writing stdout or `--output`.
  - **Exact `PR20 §4` Parity Guarantee:** Running `agc analyze` on canonical raw inputs under `$HOME/...` (with `--input`, `--state`, `--library`, `--checks`, `--review-record`) produces IDENTICAL E/M/U/NA/AU opportunity statuses, reason codes, counts, metrics, and token counts with `--redact-paths` ON vs OFF, with ZERO raw `$HOME` / `/Users/<user>` / `/home/<user>` leakage in stdout, stderr, or `--output`.

---

## 3. File Plan & Execution Order

| Step | File | Action | Target Size / Complexity |
|---|---|---|---|
| 1 | `agc_core/emit_redactor.py` | Create | ~130–170 LOC, max CC `< 12` |
| 2 | `agc_core/canonical_ir.py` | Create | ~280–360 LOC, max CC `< 15` |
| 3 | `agc_core/trace_adapter.py` | Edit (minimal wiring) | Remove duplicate `_redact_*`; populate lossless IR fields (`raw_session_id`, `identity_quality`, `parent_session_id`/`forked_from_id`, `cwd`, `direct_argv`, `result_timestamp_utc`, partial `FileChange`/`apply_patch` targetless pending write, `token_records`, `turn_lifecycle`), pre-redacted JSON ingress guard, `from None` error isolation, `redact_trace_payload` |
| 4 | `agc_core/analytics.py` | Edit (minimal wiring) | Call `normalize_trace_ir()` at ingress of `analyze_trace` and `analyze_work_package` |
| 5 | `agc_core/cli.py` | Edit (minimal wiring) | `_RedactingArgumentParser`, canonical-internal `analyze` + redact-on-emit JSON/Markdown, redacted `AgcBlockedError` JSON payloads |
| 6 | `agc_core/__init__.py` | Edit (minimal exports) | Export `IR_VERSION`, `normalize_trace_ir`, `opt_seq`, `event_sort_key`, `redact_payload`, `redact_text`, `redact_trace_payload`, `redact_blocked_error` |
| 7 | `tests/test_canonical_ir_and_redactor.py` | Create | Comprehensive TDD unit tests covering all new contracts & edge cases |

---

## 4. Verification Matrix

1. **New Unit Tests (`tests/test_canonical_ir_and_redactor.py`):**
   - `PR20 §4` canonical parity: `$HOME/demo` inputs across `agc analyze` (JSON & Markdown, single-trace & work-package, with `--state` / `--checks` / `--library` / `--review-record`) produce identical E/M/U statuses, reason codes, counts, and token counts with `--redact-paths` ON vs OFF, and zero `$HOME` / `/Users/` / `/home/` leaks in stdout/stderr/`--output`.
   - `redacted: true` & `session.redacted: true` fail-closed ingress: piping `agc trace --redact-paths` output into `agc analyze`, calling `load_trace` on pretty-printed or single-line redacted JSON, and calling `analyze_trace` / `analyze_work_package` directly all raise `AgcBlockedError("PRE_REDACTED_INPUT_UNSUPPORTED")`; non-bool `redacted` fails closed with `CORRUPT_TRACE_INPUT`; unredacted canonical `agc-trace/v1` works cleanly.
   - Two-pass collision-free `#hash8` redaction: dict keys + nested strings colliding with literal `<HOME>/...` AND pre-existing literal `<HOME>/...#<hash8>` preserve exact key cardinality, deterministic ordering, and zero raw leakage; boundary check (`HOME=/tmp/h` does not corrupt `/tmp/helper`).
   - Complete error boundary: `load_trace(..., redact_paths=True)` redacts `MISSING_TRACE_INPUT` / `UNSUPPORTED_TRACE_FORMAT` / `PRE_REDACTED_INPUT_UNSUPPORTED` with `__cause__ is None` and `__context__ is None`; CLI `AgcBlockedError` JSON and `argparse` errors under `--redact-paths` leak zero raw home paths.
   - Canonical identity: native ID preserved verbatim even when equal to input filename / `source_label` (`identity_quality="native"`); absent native ID produces opaque path-free `unattributed:<sha256[:16]>` (`identity_quality="fallback"`); `parent_session_id` and `forked_from_id` preserved from `session_meta`.
   - Lossless event provenance:
     - `opt_seq(None) is None`, `opt_seq(True) is None`, `opt_seq(0) == 0`, `event_sort_key` orders ints before `None`.
     - Non-sticky `turn_context.cwd` across `codex_rollout` turns AND call-start `cwd` preserved on paired & pending EOF flush; `codex_exec_json` `item.cwd`/`rec.cwd` non-sticky with missing explicitly `None`.
     - `direct_argv` preserved for non-shell argv lists (including `["python3", "-c", ...]`) and `None` for shell wrappers (`["/bin/zsh", "-lc", ...]`) and string commands.
     - Partial/pathless `FileChange` (mixed dict & list batches, empty batch) and `apply_patch` (mixed & unparseable patches) emit targetless pending write (`target_path=None, result_observed=False, truncated=True`) and set `has_unknown_file_change=True`.
     - `result_timestamp_utc` populated on paired `agy_transcript`, `agy_stream_json`, `codex_rollout` (`item_completed`, fallback `exec_command` + derived `read_file`, fallback `apply_patch`), `codex_exec_json`, and `None` on unpaired calls.
   - Unified `token_records[]` & `turn_lifecycle[]`:
     - All 4 native formats emit expected `record_kind` / `kind`, `timestamp_status`, `response_id`, `turn_index`, `reset_proven` (compaction boundary), and `usage_valid` (testing `bool`, negative int, explicit `null`, absent optional -> `None`, `cache_read > input`, `reasoning > output`).
     - Legacy/in-memory trace dicts lacking `token_records` / `turn_lifecycle` normalize into the exact same canonical IR shape without mutating inputs.
2. **Regression Suite:** All `89/89` existing tests (incl. narrow loopback `test_studio.py` and `test_governance_neutral.py`), `0` failures, `0` skips.
3. **Static & Quality Checks:** `python3 -m py_compile` on all `agc_core/*.py` and `tests/*.py`; `/Users/` + `/home/` privacy leak scan on tracked repo files; AST cyclomatic complexity & LOC delta audit vs `f7ccb6bb079d89410f17ae9537bf75eb2248f172`.
