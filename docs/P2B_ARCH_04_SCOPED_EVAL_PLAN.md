# P2B-ARCH-04 Implementation Plan: Scoped Completion Evaluation (`P0-1`)

- **Work Package:** `P2B-ARCH-04` (Phase 2B Architectural Milestone D — Scoped Completion Evaluation / `P0-1`)
- **Workflow Tier & Gates:** `W2 — Standard`
  - Gate 1: `P2B-ARCH-04-PLAN` (`L2`, formal Plan review before coding; Worker budget `R1–R3` of `8`)
  - Gate 2: `P2B-ARCH-04-PREPR` (`L2`, whole-branch Pre-PR review after valid Plan `PASS`; Worker budget `R1–R3` of `8`)
- **Base Commit:** Originally drafted against `66810f00d07590e19acc57e2b307b0481d0f712a` (`feat/p2b-arch-01-canonical-ir`); sequentially stacked onto verified Step 1 `cc833e5ae7130b82d3ae05c2d3419d20d76a3449` (`feat/p2b-seq-01-ir-and-token`, `P2B-ARCH-01 + P2B-ARCH-02`, L3 R3 `PASS`, `122/122` tests PASS).
- **Feature Branch:** `feat/p2b-seq-04-stacked-scoped` (hardened lineage from `feat/p2b-arch-04-scoped-eval @ 8d34a2cf` -> `feat/p2b-seq-03-scoped-hardened @ 03a022c2`)
- **Constraints:** Python `>= 3.11` stdlib-only, `0` new runtime dependencies, external passive offline CLI preserved, zero daemons/hooks, zero production or global-governance edits, zero access to private business logs or logs after `2026-12-19T03:50:00Z`. Real `#304` and `21`-rollout/`4`-package sealed replays remain explicitly **`unverified`**.

> **Post-Hardening & Sequential Stacking Footprint Note (Transparent Reconciliation):** The original pre-hardening plan sketched `agc_core/scoped_eval.py` at ~320–450 LOC (`CC <= 15` target) and `agc_core/trace_adapter.py` at ~20–30 LOC. Across `P2B-ARCH-04-PREPR` R1–R6 fixes, carried-forward R1–R8 P0-1 hardening (per-segment effective CWD/uncertainty tracking, symlink/realpath scope containment, Codex rollout `CommandExecution`/`FileChange` deduplication and concurrent-write tainting, `codex_exec_json` `item.started` pairing, fail-closed native-parser CWD ingestion), and sequential stacking onto verified Step 1 (`cc833e5a`), the actual audited footprint is: `agc_core/scoped_eval.py` = `1527 LOC` (`81` functions, `max CC = 20`, `0` functions `> 20`, `5` functions in `16–20`, `mean CC = 8.28`), `agc_core/analytics.py` net LOC reduced `2484 -> 2370` (`-114 LOC`, `CC > 20` reduced `8 -> 6`), and `agc_core/trace_adapter.py` = `3548 LOC` (`max CC = 21`, `>20 = 2`, unchanged vs base `>20 = 2`). Strict conservative allowlists (no permissive POSIX shell flag emulators) and acyclic module boundaries are preserved without metric gaming.

---

## 1. Architectural Goal, Module Ownership & Acyclic DAG

Build ONE cohesive, low-complexity pure module **`agc_core/scoped_eval.py`** (initial pre-hardening sketch ~320–450 LOC; audited post-hardening `1527 LOC`, `max CC = 20`, `0` functions `> 20`) directly over the verified `P2B-ARCH-01` Canonical IR (`agc_core/canonical_ir.py`) and `P2B-ARCH-02` windowed projection (`agc_core/token_metering.py`) to implement per-check scoped completion evaluation (`P0-1`) without bloating `analytics.py`.

### Strictly One-Way Acyclic Dependency Direction
```text
resolver.py            (base: AgcBlockedError, load_state, normalize_harness)
   ▲
   ├── emit_redactor.py  (depends ONLY on resolver.py)
   └── canonical_ir.py   (depends ONLY on resolver.py; owns shared IR & leaf shell/denial predicates)
          ▲
          ├── token_metering.py (depends ONLY on canonical_ir.py, resolver.py)
          ├── review_eval.py    (depends ONLY on canonical_ir.py, resolver.py)
          ├── scoped_eval.py    (depends ONLY on canonical_ir.py, resolver.py, review_eval.py)  [NEW]
          ├── trace_adapter.py  (depends on canonical_ir.py, emit_redactor.py, resolver.py, review_eval.py, token_metering.py)
          ├── analytics.py      (depends on canonical_ir.py, resolver.py, review_eval.py, scoped_eval.py, token_metering.py)
          └── cli.py            (depends on analytics.py, config_adapter.py, emit_redactor.py, resolver.py, skills_manager.py, trace_adapter.py)
```

### Responsibility & Change Scope
1. **New `agc_core/scoped_eval.py` (~320–450 LOC):** Owns scope anchor selection (`ScopeContext`), strict structured-only positive disjoint incomplete-session exemption, unified quote-aware static shell analysis (`analyze_shell_command` for literal redirections/`tee`, leading `cd`, `direct_argv` boundaries, and outer wrapper unwrapping), per-event worktree & pre-read scope checks, non-short-circuit post-write verification evaluation, and `verification_scope_summary` construction + Markdown rendering.
2. **Thin surgical wiring in `agc_core/review_eval.py`:**
   - Optional `direct_argv` boundary support on `command_matches_pattern`, `has_unverified_shell_exit`, and `has_executable_command_segment` (default `None` for 100% backward compatibility), plus wrapper-aware matching honoring each check's own `command_regex`/`exclude_command_regex`.
   - Same-event segment ordering in `compare_events_order`: requires non-`None` equal `seq`; distinct `_cmd_seg_idx` orders segments, while equal `_cmd_seg_idx` with differing `_is_shell_redirect` returns `None` (unknown -> conservative `U`).
   - Optional `cwd_scope_checker`, `pre_read_scope_checker`, and `incomplete_write_refs` parameters on `evaluate_reviewer_audit_sequence` (default `None`).
   - Optional `raw_review_opps` parameter on `assess_work_package_review_records` using `_correlate_stage_opportunity(..., exact_stage_only=True)` for raw conflict overlay while keeping baseline Pass-1 + Pass-2 (`pre_pr <-> independent_review`) intact on evaluated `opportunities`.
3. **Thin surgical wiring in `agc_core/analytics.py`:**
   - Propagate `"workspace": None if ambig_res else _first_non_empty_value(auth_sources, "workspace")` in `_build_resolved` (and include `workspace` in `_agc_payload_signature` so conflicting cross-session workspaces set `ambiguous_cross_session_resolution=True` and `resolved["workspace"]=None`).
   - Delegate Layer B scoped evaluation and `verification_scope_summary` emission in `analyze_trace` and `analyze_work_package` to `scoped_eval.py`.
   - Render `verification_scope_summary` in `render_markdown_report` (preserving redact-on-emit consistency via `cli.py` `redact_payload` before Markdown rendering).
   - Preserve single `load_state` authority (`call_count == 1` per analysis call) and keep raw `observed.truncation_and_completeness.terminal_status` untouched.
4. **Targeted fixes in `agc_core/trace_adapter.py` (~20–30 LOC):**
   - Tighten `_unwrap_shell_command_with_argv` to unwrap **strictly** 3-argument absolute-path Codex login-shell transport (`len == 3`, `bin.startswith("/")`, `basename(bin) in _SHELL_WRAPPER_BINS`, flag `== "-lc"` — e.g., `["/bin/zsh", "-lc", "..."]` or `"/bin/zsh -lc '...'"`). Preserve `direct_argv` for all other list commands (including `["sh", "-c", "echo x > /repo/src/app.py"]`, `["bash", "-c", "..."]`, `["/bin/sh", "-c", "..."]`, `["/bin/bash", "-e", "-c", "..."]`) and preserve the raw command string without unwrapping for all non-transport string wrappers (including `"sh -c 'echo x > /repo/src/app.py && pytest -q'"`, `"bash -c 'pytest -q'"`).
   - Track leading `cd <dir>` along pure `&&` chains in `_extract_shell_reads_with_confidence` (returning per-read `(path, read_cwd, is_unverified)`), so `cd /repo/wt2 && cat review-models.yaml` emits `target_path="/repo/wt2/review-models.yaml"` and `cwd="/repo/wt2"` instead of falsely resolving against `/repo/wt1`.
5. **Exports & Docs:** Export clean public symbols if appropriate in `agc_core/__init__.py` (or keep internal wiring clean) and add a concise Phase 2B `P0-1` scoped-evaluation subsection to `docs/ANALYTICS_E2_MVP.md`.
6. **Tests:** Add comprehensive `tests/test_scoped_eval.py` plus 3 transparent, Owner-ceiling-aligned baseline test updates documented in Section 5.

---

## 2. Core Contracts & Invariants

### 2.1 Strict Structured-Only Positive Disjoint Incomplete-Session Exemption
- **Single-session preservation:** `analyze_trace` NEVER exempts its own session. Exemption applies ONLY in multi-session `analyze_work_package` (`len(primary_entries) > 1`) when a valid, unambiguous active worktree anchor is proven from completed primary sessions.
- **Raw vs Retained Terminal Status:**
  - `observed["truncation_and_completeness"]["terminal_status"]` ALWAYS retains the unmodified raw work-package terminal status (`raw_terminal_status`).
  - `retained_terminal_status` is computed across non-exempted primary sessions (`completed` iff non-empty and all retained primary sessions are `completed`, else `incomplete` / `unknown`) and governs Layer B `requires_session_complete` and trace-reliability preconditions.
- **Mandatory Positive Proof for Exemption (ALL must hold):**
  1. Session `terminal_status != "completed"`.
  2. `source.malformed_lines == 0` AND `source.truncated_records == 0`.
  3. `not session.has_truncated_output` AND `not session.has_unknown_file_change`.
  4. Zero events with `truncated == True`, `result_observed == False`, or `event_type == "governance_cli"`.
  5. Zero events with `tool_name` outside `{"read_file", "write_file", "edit_file"}` (specifically zero `run_command`, `subagent`, `other`, or unknown tools; pure non-tool events like `user_input`/`assistant_message`/`session_start`/`session_end`/`system_note` with `tool_name is None` are permitted when non-error/untruncated).
  6. Zero `write_file`/`edit_file` events with `target_path is None` (targetless/partial `FileChange` always fails closed).
  7. At least one structured file event exists (`read_file`, `write_file`, or `edit_file`), AND EVERY observed structured file event resolves to a canonical absolute path (`norm_abs_path(target_path, base_cwd=ev_or_sess_cwd) is not None`) that is **strictly disjoint** from the active scope root(s) (neither inside active root nor an ancestor of active root).
  8. **No Blanket `/tmp` Exemption:** `/tmp`, `/private/tmp`, `/var/tmp`, `/`, `/Users`, `/home` are classified as unsafe broad roots (`_UNSAFE_BROAD_ROOTS`) and are NEVER blanket-exempted; a project located at `/tmp/my-project` is scoped strictly to `/tmp/my-project`, so `/tmp/my-project/a.py` is in-scope while `/tmp/other/note.txt` is disjoint.
- **Non-Credit / Non-Masking Rule:**
  - Exempted sessions are listed in `verification_scope_summary["exempted_incomplete_sessions"]` and completely excluded from retained Layer B events (`files_read`, `files_written`, `events`). They NEVER provide `E` pass credit and NEVER mask failures, later in-scope writes, or pending reviews.
- **Pending / Incomplete / Targetless Writes:**
  - Retained events produce `incomplete_or_uncertain_writes` whenever any retained `write_file`/`edit_file` has `result_observed == False` or `target_path is None` or unresolvable relative path (unless `is_error == True` with a known strictly disjoint path), whenever any retained session has `has_unknown_file_change == True`, or whenever any retained command has an uncertain/masked/unresolvable in-scope shell write.
  - When `applies_when.requires_file_writes` is True and `scoped_writes` is empty, a non-empty `incomplete_or_uncertain_writes` prevents short-circuiting to `NA / STAGE_NOT_REACHED` and instead returns **`U / INCOMPLETE_WRITE_OR_SCOPE_UNVERIFIABLE`** with `incomplete_or_uncertain_write_refs`.
  - On write-dependent verification (`require_after_last_write` or reviewer audit over writes), a non-empty `incomplete_or_uncertain_writes` blocks `E` -> degrades conservatively to **`U / INCOMPLETE_WRITE_OR_SCOPE_UNVERIFIABLE`** (while preserving confirmed `M` failures such as `DISALLOWED_COMMAND_PATTERN`, `COMMAND_EXECUTION_FAILED`, or `REVIEW_VERDICT_BLOCKING`).

### 2.2 Per-Event Worktree Scope & Owner-Confirmed Conservative `U` Ceilings
- **Canonical Path & Anchor Selection (`select_scope_context`):**
  - Explicit anchor (`anchor_is_explicit=True`): `roots.get("workspace")` or `roots.get("project")` or absolute `resolved.get("workspace")`.
  - Explicit library allowlist (`library_roots`): deduplicated normalized absolute paths from `[lib_dir, roots.get("library")]`.
  - Inferred anchor (`anchor_is_explicit=False`): derived from completed primary sessions (falling back to all primary sessions if none completed):
    - Prefer valid non-broad `session.cwd` values that contain observed structured writes (`anchor_owns_writes=True`). If multiple disjoint write-owning roots exist without an explicit anchor -> `anchor_ambiguous=True` (`U / WORKTREE_SCOPE_UNVERIFIED`).
    - Otherwise, if primary sessions share a single valid non-broad `session.cwd` -> use that `session.cwd` (`anchor_owns_writes=False`) alongside `active_write_roots` (valid common write ancestor of in-scope writes, supporting synthetic fixtures where `session.cwd="/tmp/ws"` and writes are `/repo/...`).
    - Otherwise (`session.cwd` absent across sessions, e.g., `agy_transcript` or `codex_exec_json` with `cwd=None`) -> `anchor=None`, `active_write_roots` derived from absolute write paths.
  - Non-active session `cwd` roots (from sibling sessions outside the active anchor) are recorded in `disjoint_session_roots`.
- **Owner-Confirmed Ceiling #1 — Missing `cwd` (`cwd=None`) -> Conservative `U`:**
  - Effective command `cwd` (`eff_cwd`) is computed per event from `canonical_ir` non-sticky `ev["cwd"]` (falling back to `session.cwd` of `ev["session_id"]`), updated by pure-`&&` leading `cd <dir>` and checked against explicit reviewer `--cwd <dir>` flags.
  - Whenever `eff_cwd is None` (e.g., `codex_exec_json` or `agy_transcript` lacking `ev.cwd`, `session.cwd`, and leading `cd`, **even when no explicit anchor is passed**) OR `cmd_info.cwd_uncertain` OR `scope_ctx.anchor_ambiguous` -> **`U / WORKTREE_SCOPE_UNVERIFIED`** (NEVER `E`!).
  - `anchor_owns_writes == False` NEVER bypasses scope checking: explicit contradictory `ev["cwd"]` (e.g., `ev.cwd="/other"` with `session.cwd="/tmp/ws"` and writes in `/repo`) or `cd /other && pytest -q` ALWAYS yields **`U / WORKTREE_SCOPE_UNVERIFIED`**. Out-of-anchor `eff_cwd` is accepted ONLY for non-explicit synthetic anchors where `eff_cwd` is a valid non-broad root containing ALL scoped writes (e.g., `cd /repo && pytest -q` for `/repo/app.py`).
  - Relative write paths with `cwd=None` cannot be resolved to a canonical path and are recorded in `incomplete_or_uncertain_writes` -> conservative `U`.
- **Owner-Confirmed Ceiling #2 — External Pre-Reads Without `lib_dir` -> Conservative `U`:**
  - `check_pre_read_scope(scope_ctx, read_ev, cmd_ev)` classifies each candidate `required_pre_read_regex` read as `"ok" | "out_of_scope" | "unverified"`:
    1. Canonical `rpath` is `None` (unresolvable relative read with `cwd=None`) -> `"unverified"` (`U / PRE_READ_SCOPE_UNVERIFIED`).
    2. `library_roots` (`lib_dir` or `roots["library"]`) is configured and `rpath` is inside `library_roots` -> `"ok"`.
    3. `rpath` is inside active worktree root (or `active_write_roots` for non-explicit synthetic anchors where `not anchor_owns_writes`) -> `"ok"`.
    4. **Proven sibling worktree or configured-library rejection -> `"out_of_scope"`** (rejected -> `M / MISSING_REQUIRED_PRE_READ` if no valid pre-read exists):
       - `rpath` is inside `disjoint_session_roots` (proven sibling session worktree), OR
       - `read_ev.cwd` is explicitly inside `disjoint_session_roots` (proven sibling execution), OR
       - `library_roots` IS configured (`lib_dir` or `roots["library"]`) and `rpath` is outside both active worktree and `library_roots`.
    5. **Any other external `rpath` outside active worktree when `library_roots` is NOT configured and no sibling worktree is proven** (including a single session in `/repo/wt1` calling `read_file("/outside/review-models.yaml")` or `cd /outside && cat review-models.yaml`) -> **`"unverified"`** -> degrades conservatively to **`U / PRE_READ_SCOPE_UNVERIFIED`** (NEVER false `E`, and NEVER premature `M` without configured `lib_dir` or proven sibling worktree!).
  - Coexisting valid in-scope/library pre-read + sibling out-of-scope pre-read still satisfies the pre-read (`"ok"` takes precedence over rejected siblings).
- **Owner-Confirmed Ceiling #3 — Static Shell Analysis Boundary (No General Shell Interpreter):**
  - Single shared quote-aware scanner (`scan_shell_segments`) splits top-level shell segments (`&&`, `||`, `|`, `;`, `\n`) outside quotes, escapes, and `#` comments.
  - **Literal Redirection & `tee` Detection:**
    - Detects unquoted redirection operators (`>`, `>>`, `>|`, `<>`, `&>`, `&>>`, `1>`, `1>>`, `2>`, `2>>`) and `tee` file targets, ignoring fd duplications (`2>&1`, `>&2`, `1>&2`, `>&-`) and `/dev/null`.
    - Tracks `cd <dir>` along pure `&&` chains so `cd /repo/wt1 && echo x > src/app.py` resolves against `/repo/wt1`; dynamic/non-`&&` `cd` marks `cwd_uncertain=True`.
    - Confirmed write (`uncertain=False`): `exit_code == 0`, `not is_error`, `result_observed`, pure single command or pure `&&` chain (unmasked), non-dynamic canonical path. Post-test confirmed write -> **`M / COMMAND_STALE_AFTER_WRITE`**.
    - Uncertain/masked write (`uncertain=True`): `; true` masked redirect, pipeline redirect (`echo x | tee src/app.py`), non-zero/unobserved redirect, dynamic `$VAR` target, or outer shell wrapper write (`["sh", "-c", "echo x > /repo/src/app.py"]`) -> degrades conservatively to **`U`** (never false `E`).
    - Same-event ordering (requires non-`None` equal `seq`):
      - `pytest -q >> src/app.py`: same `seq` and same `_cmd_seg_idx` with differing `_is_shell_redirect` -> `compare_events_order` returns `None` -> **`U`** (never `E`).
      - `pytest -q >/dev/null 2>&1`: `/dev/null` and `2>&1` ignored -> 0 writes -> **`E`**.
      - `echo x > src/app.py && pytest -q` (non-`None` `seq`): write `_cmd_seg_idx=0 < 1` -> **`E`** (and when `seq=None` -> **`U`**).
      - `pytest -q && echo x > src/app.py` (non-`None` `seq`): write `_cmd_seg_idx=1 > 0` -> **`M / COMMAND_STALE_AFTER_WRITE`** (and when `seq=None` -> **`U`**).
  - **`direct_argv` & Codex Wrapper Provenance Preservation:**
    - `trace_adapter._unwrap_shell_command_with_argv` unwraps ONLY strict 3-arg absolute-path Codex login-shell transport (`[abs_shell_bin, "-lc", body]` or `"abs_shell_bin -lc body"`). All other list wrappers (`["sh", "-c", "echo x > /repo/src/app.py"]`, `["bash", "-c", "pytest -q"]`, `["/bin/bash", "-e", "-c", "pytest -q"]`) preserve `direct_argv`, and all non-transport string wrappers (`"sh -c 'echo x > /repo/src/app.py && pytest -q'"`) stay unwrapped.
    - Non-empty `ev["direct_argv"]` is NEVER shell-split: `["echo", "&&", "pytest", "-q"]` and `["echo", "&&", "omp", "--print"]` stay single non-exec `echo` segments (`M / EXPECTED_COMMAND_MISSING`); `["printf", "%s", ">", "/repo/src/app.py"]` never fabricates a write (`E`); `["tee", "/repo/src/app.py"]` detects the target write (`M / COMMAND_STALE_AFTER_WRITE`); strict 3-arg POSIX shell wrapper `["sh"|"bash"|"zsh"|"dash"|"ksh", "-c"|"-lc", body]` scans `body` as an uncertain wrapper write (`U`) and never awards pure-`&&` `E` (even for `["sh", "-c", "echo x > /repo/src/app.py && pytest -q"]`); `python3 -c` is NEVER unwrapped.
  - **Recognized Wrapper-Only Test Invocations:**
    - Outer POSIX shell/launcher wrappers (`sh`/`bash`/`zsh`/`dash`/`ksh -c|-lc`, `env`, `command`, `builtin`, `exec`, `nohup`, `timeout`, `nice`, `ionice`, `sudo` after POSIX unquoting & leading `VAR=val` stripping) unwrap the inner command (bounded depth <= 3) and test it against the check's **own** `command_regex`, `exclude_command_regex`, and preflight filter.
    - When inner command matches the check's own non-preflight test runner (e.g., `FOO="a b" sh -c 'pytest -q'`, `b\ash -c 'pytest -q'`, `en\v pytest -q`), the event is matched and then degraded by `has_unverified_shell_exit` to **`U / CONDITIONAL_SHELL_EXIT_UNVERIFIED`** (while `sh -c 'pytest --collect-only'`, `./custom.sh`, or `sh -c 'python3 -m unittest'` under a `pytest`-only check remain **`M / EXPECTED_COMMAND_MISSING`**).
  - **Explicit Static-Trace Non-Goals / Ceilings:**
    - Statically opaque non-shell file mutators (`sed -i`, `./mutate.sh`, `git checkout -- .`, `python3 -c "open(...).write(...)"`) without structured tool write events or shell redirection/`tee` are explicitly outside static trace observability (no general shell interpreter or syscall tracing; never fabricated as writes and never claimed to prove absence of hidden script side effects).

### 2.3 Non-Short-Circuit Final Verification, Dual Review Correlation & `opt_seq` Safety
- **Non-Short-Circuit Post-Write Evaluation (`eval_post_write_final_command`):**
  1. Check `disallow_command_regex` across ALL observed `non_denied` candidates (preserving `M / DISALLOWED_COMMAND_PATTERN` precedence).
  2. For `require_after_last_write=True`: partition `non_denied` against `scoped_writes` into:
     - `post_write`: strictly after ALL scoped writes (`after_ok == True and order_ok == True`);
     - `unorderable`: ordering unknown against any write (`order_ok == False`, including same-segment `pytest -q >> src/app.py` and `seq=None` / missing cross-session timestamps);
     - `stale`: proven NOT strictly after all writes (`after_ok == False and order_ok == True`).
  3. **Empty-`post_write` Branch (all candidates stale or unorderable):**
     - If `unorderable` is non-empty -> return **`U / CROSS_SESSION_ORDERING_UNVERIFIABLE`** (latest unorderable ref).
     - Else if `stale` is non-empty and `scoped_writes` is non-empty -> return `U / TRUNCATED_OR_INCOMPLETE_TRACE` when `has_trunc` else **`M / COMMAND_STALE_AFTER_WRITE`** (latest stale ref; staleness takes precedence over pre-write test exit status because the latest write was never verified, covering `pytest -q && echo x > src/app.py` and all-stale traces).
     - Else (no `scoped_writes`, e.g., `requires_file_writes=False` with zero writes) -> evaluate `non_denied` via the non-`post_write` ordered-final path (failing with `M / COMMAND_EXECUTION_FAILED` on non-zero exit, or `U / INCOMPLETE_WRITE_OR_SCOPE_UNVERIFIABLE` if `incomplete_or_uncertain_writes` is non-empty).
  4. **Non-Empty-`post_write` Branch:**
     - If `unorderable` is non-empty -> return **`U / CROSS_SESSION_ORDERING_UNVERIFIABLE`** (an earlier passing post-write run never masks an incomparable candidate).
     - Order `post_write` via `order_cross_session_events`. If `not order_ok` -> return **`U / CROSS_SESSION_ORDERING_UNVERIFIABLE`**.
     - Evaluate the **final** post-write candidate (`final_ev = ordered_post[-1]`):
       - `_is_unobserved_execution(final_ev)` -> `U / EXECUTION_RESULT_UNOBSERVED`
       - `check_cwd_scope(final_ev) != "ok"` -> `U / WORKTREE_SCOPE_UNVERIFIED`
       - `require_exit_zero` and (`exit_code != 0` or `is_error`) -> `U / TRUNCATED_OR_INCOMPLETE_TRACE` if truncated else `M / COMMAND_EXECUTION_FAILED`
       - `required_pre_read_regex` (with `check_pre_read_scope`) -> `U` (`CROSS_SESSION_ORDERING_UNVERIFIABLE` / `PRE_READ_SCOPE_UNVERIFIED`) or `M / MISSING_REQUIRED_PRE_READ`
       - unparseable / conditional / unverified shell exit (respecting `direct_argv`) -> `U / CONDITIONAL_SHELL_EXIT_UNVERIFIED`
       - `require_stdout_verdict_regex` -> `M` / `U` per verdict rules
       - `incomplete_or_uncertain_writes` non-empty -> `U / INCOMPLETE_WRITE_OR_SCOPE_UNVERIFIABLE`
       - Else -> `E / COMMAND_VERIFIED` (with `_apply_epistemic_cap`).
     - Examples: pass->fail yields `M / COMMAND_EXECUTION_FAILED`; pass->pending yields `U / EXECUTION_RESULT_UNOBSERVED`; pass->`pytest; true` yields `U / CONDITIONAL_SHELL_EXIT_UNVERIFIED`; fail->pass yields `E / COMMAND_VERIFIED`.
- **Dual Review Correlation:**
  - `assess_work_package_review_records(records, opportunities, *, target_revision=None, raw_review_opps=None)` preserves baseline Pass-1 + Pass-2 (`pre_pr <-> independent_review`) correlation on evaluated `opportunities`, while applying `raw_review_opps` conflict overlay strictly with `exact_stage_only=True` (matching ONLY `stage_aliases` or `normalize_review_stage(opp["stage"]) == stage`; zero ID-token inference, zero Pass-2 cross-stage fallback).
  - `analyze_work_package` builds `raw_review_opps` only when incomplete sessions were exempted (or raw runtime reviewer checks could differ) WITHOUT re-invoking `load_state` (`load_state.call_count == 1`).
- **`opt_seq` Total-Order Safety:**
  - Use `opt_seq` and `event_sort_key` everywhere; zero `int(None)` crashes, zero `None -> 0` coercion in reviewer `rounds[]` or `verification_scope_summary`, and same-event `_cmd_seg_idx` comparison requires `sq_a is not None and sq_b is not None and sq_a == sq_b`.

---

## 3. `verification_scope_summary` Schema (JSON & Markdown)

Attached at top-level `report["verification_scope_summary"]` on both `analyze_trace` and `analyze_work_package` reports (and automatically redacted on emit by `cli.py` `redact_payload` before JSON or Markdown rendering):

```json
{
  "scope_anchor": "/repo/wt1",
  "anchor_source": "explicit_root | resolved_workspace | session_cwd | write_root | none | ambiguous",
  "raw_terminal_status": "completed | incomplete | failed | unknown",
  "retained_terminal_status": "completed | incomplete | failed | unknown",
  "exempted_incomplete_sessions": ["sess-ext"],
  "scoped_last_write": {
    "ordering_status": "none | ordered | unorderable",
    "path": "/repo/wt1/src/app.py",
    "session_id": "w1",
    "seq": 2,
    "timestamp_utc": "2026-12-18T10:01:00Z",
    "source": "tool_write | shell_redirect | null",
    "evidence_ref": {}
  },
  "incomplete_or_uncertain_write_refs": [],
  "verification_checks": [
    {
      "check_id": "tests_pass_after_final_edit",
      "stage": "verification",
      "status": "E | M | U | NA | AU",
      "reason_code": "COMMAND_VERIFIED",
      "matched_command": "pytest -q",
      "exit_code": 0,
      "effective_cwd": "/repo/wt1",
      "session_id": "w1",
      "seq": 3,
      "timestamp_utc": "2026-12-18T10:02:00Z",
      "evidence_ref": {}
    }
  ],
  "final_matching_verification": {
    "check_id": "tests_pass_after_final_edit",
    "stage": "verification",
    "status": "E",
    "reason_code": "COMMAND_VERIFIED",
    "matched_command": "pytest -q",
    "exit_code": 0,
    "effective_cwd": "/repo/wt1",
    "session_id": "w1",
    "seq": 3,
    "timestamp_utc": "2026-12-18T10:02:00Z",
    "evidence_ref": {}
  }
}
```

- **`final_matching_verification` Priority:** Across `verification_checks` (Layer B `command_match` checks with `stage == "verification"` or `require_after_last_write == True`), prioritize latest `"M"` > latest `"U"`/`"AU"` > latest `"E"` > latest `"NA"` (or `None` when no verification check exists).
- **Markdown Rendering:** `render_markdown_report` renders a concise `## Verification Scope Summary` section displaying anchor, raw vs retained terminal status, exempted incomplete sessions, `scoped_last_write` (`ordering_status`, path, seq/session), `final_matching_verification` (`check_id`, status/reason, command, exit code, effective cwd), and count of `incomplete_or_uncertain_write_refs`.

---

## 4. Implementation Sequence

1. **Step 1 (`trace_adapter.py`):**
   - Tighten `_unwrap_shell_command_with_argv` to strict 3-arg absolute-path Codex `-lc` transport unwrapping only, preserving `direct_argv` and string wrapper provenance for all user/non-transport shell wrappers.
   - Update `_extract_shell_reads_with_confidence` and `_collect_codex_command_reads` to track pure-`&&` leading `cd <dir>` and propagate effective per-read `cwd` on emitted `read_file` events.
2. **Step 2 (`review_eval.py`):**
   - Update `compare_events_order` for non-`None` equal-`seq` `_cmd_seg_idx` / `_is_shell_redirect` rules.
   - Add optional `direct_argv` support to `command_matches_pattern`, `has_unverified_shell_exit`, and `has_executable_command_segment`, plus bounded outer wrapper unwrapping enforcing the check's own `cmd_pat`/`excl_pat`.
   - Add optional `cwd_scope_checker`, `pre_read_scope_checker`, and `incomplete_write_refs` hooks to `evaluate_reviewer_audit_sequence` (preserving `opt_seq(ev.get("seq"))` in `rounds[]`).
   - Add optional `raw_review_opps` + `exact_stage_only` mode to `_correlate_stage_opportunity` and `assess_work_package_review_records`.
3. **Step 3 (`scoped_eval.py` — New Pure Module):** Implement `ScopeContext`, `select_scope_context`, `exempt_disjoint_incomplete_sessions`, `analyze_shell_command`, `collect_scoped_writes`, `check_cwd_scope`, `check_pre_read_scope`, `eval_scoped_layer_b_checks`, `build_verification_scope_summary`, and `render_verification_scope_markdown` cleanly with low CC (`<= 15` per function target).
4. **Step 4 (`analytics.py`, `__init__.py`, `docs/ANALYTICS_E2_MVP.md`):** Wire `analyze_trace`, `analyze_work_package`, and `render_markdown_report` cleanly into `scoped_eval.py`, preserving single `load_state` authority (`call_count == 1`), raw WP `terminal_status`, and redact-on-emit consistency. Document P0-1 scoped evaluation and static-trace ceilings in `docs/ANALYTICS_E2_MVP.md`.
5. **Step 5 (Tests & Full Isolated Verification):** Apply the 3 transparent baseline test alignments in Section 5, author comprehensive `tests/test_scoped_eval.py`, run full isolated test suite + `py_compile` + privacy scan + AST CC/LOC audit vs `66810f00`.

---

## 5. Transparent Baseline Test Alignments (Zero Silent Weakening)

Enforcing the Owner-confirmed conservative `U` ceilings requires exactly **3 transparent, narrow baseline test updates** (each paired with explicit negative/ceiling regression tests in `tests/test_scoped_eval.py`):

1. **`tests/test_phase2a_observability.py:1363-1384` (3 wrapper commands `M -> U`):** Move `FOO="a b" sh -c 'pytest -q'`, `r"b\ash -c 'pytest -q'"`, and `r"en\v pytest -q"` from the `M / EXPECTED_COMMAND_MISSING` list to the `U / CONDITIONAL_SHELL_EXIT_UNVERIFIED` list for `example-native-md-checks.json` (matching P0-1 wrapper-uncertainty mandate and existing `dev` checkpack parity at lines 455–457; `sh -c 'pytest --collect-only'` and non-test commands stay `M`).
2. **`tests/test_phase2a_observability.py:1324` (S8 synthetic fixture `Cwd` for positive command-regex test loop):** Add `"Cwd": "/repo"` to the appended `run_command` args in `test_cli_work_package_and_orphaned_flags` (leaving `S8_skill_loaded_not_executed.jsonl` untouched) so positive test-runner regex assertions continue verifying command matching under Owner Ceiling #1, while `tests/test_scoped_eval.py` explicitly verifies that S8 / `codex_exec_json` WITHOUT `Cwd`/`cwd` degrades conservatively to `U / WORKTREE_SCOPE_UNVERIFIED`.
3. **`tests/test_analytics.py:255` (`test_f1b_positive_control_and_d2r_e1_to_e4`):** Pass `roots={"library": Path("/gov")}` to `analyze_trace(f1b_trace, checks=_dev_checkpack(), roots={"library": Path("/gov")})` to declare the fixture's `/gov` central library root explicitly under Owner Ceiling #2, while `tests/test_scoped_eval.py` explicitly verifies that external `/gov/.../review-models.yaml` WITHOUT `lib_dir`/`roots["library"]` degrades conservatively to `U / PRE_READ_SCOPE_UNVERIFIED` (never false `E`).

---

## 6. Verification & Acceptance Criteria

- **New Unit Suite (`tests/test_scoped_eval.py`):**
  1. `TC-P01-01` clean multi-session positive control: completed Worker writes `/repo/src/app.py` + `pytest -q`, incomplete external session writes `/outside/aux.txt` -> `raw_terminal_status="incomplete"`, `retained_terminal_status="completed"`, `exempted_incomplete_sessions=["ext"]`, tests=`E`; plus negative controls: `/tmp` non-blanket exemption, malformed JSONL (`malformed_lines > 0`), `truncated_records > 0`, `run_command`/unknown tool in incomplete session, partial `FileChange` (`target_path=None`), and exempted session NEVER granting `E` credit.
  2. Pending/incomplete write prevents `NA / STAGE_NOT_REACHED` short-circuit -> `U / INCOMPLETE_WRITE_OR_SCOPE_UNVERIFIABLE`; partial `FileChange` + passing `pytest` -> `U / INCOMPLETE_WRITE_OR_SCOPE_UNVERIFIABLE`.
  3. Per-event worktree scope & Ceiling #1: `codex_rollout` `turn_context` switch `wt1 -> wt2` -> `U / WORKTREE_SCOPE_UNVERIFIED`; `codex_exec_json` `cwd=None` (with AND without explicit anchor!) -> `U / WORKTREE_SCOPE_UNVERIFIED`; `agy_transcript` S8 without `Cwd` -> `U` vs `cd /repo && pytest -q` -> `E`; contradictory explicit `ev.cwd="/other"` with `session.cwd="/tmp/ws"` -> `U`; explicit `resolved["workspace"]` anchoring (in-workspace `E`, out-of-workspace `U`, and ambiguous cross-session resolution clearing `resolved["workspace"] = None`).
  4. Pre-read scope & Ceiling #2: active worktree pre-read -> `E`; configured `lib_dir`/`roots["library"]` central pre-read -> `E`; single-session external pre-read WITHOUT `lib_dir`/`roots["library"]` (both `read_file("/outside/review-models.yaml")` AND `cd /outside && cat review-models.yaml`) -> `U / PRE_READ_SCOPE_UNVERIFIED` (never false `E`, never premature `M`); sibling `wt2` pre-read (multi-session disjoint root, `cd /repo/wt2 && cat review-models.yaml` with `lib_dir` or sibling session, or configured `lib_dir` rejecting non-library external path) -> `M / MISSING_REQUIRED_PRE_READ`; coexisting `wt1 + wt2` pre-reads -> `E`.
  5. `TC-P01-02`/`03` & Ceiling #3 shell boundaries: post-test `echo text > src/app.py` (unmasked exit 0) -> `M / COMMAND_STALE_AFTER_WRITE`; all-stale post-write regression (including failing pre-write `pytest` followed by later write -> `M / COMMAND_STALE_AFTER_WRITE`); masked `; true` or `echo x | tee src/app.py` -> `U`; `pytest -q >> src/app.py` -> `U`; `pytest -q >/dev/null 2>&1` -> `E`; `echo x > src/app.py && pytest -q` -> `E` (and `U` when `seq=None`); `pytest -q && echo x > src/app.py` -> `M` (and `U` when `seq=None`); `direct_argv` `["echo", "&&", "pytest", "-q"]` -> `M`, `["echo", "&&", "omp", "--print"]` -> `M`, `["printf", "%s", ">", "/repo/src/app.py"]` -> `E`, `["tee", "/repo/src/app.py"]` post-test -> `M`; **`load_trace`-level Codex list & string wrapper regressions** (`["sh", "-c", "echo x > /repo/src/app.py"]`, `["sh", "-c", "echo x > /repo/src/app.py && pytest -q"]`, `["/bin/bash", "-e", "-c", "pytest -q"]`, `"sh -c 'echo x > /repo/src/app.py && pytest -q'"`, `"bash -c 'pytest -q'"` -> `U`; while Codex transport `["/bin/zsh", "-lc", "pytest -q"]` -> `E` and `["python3", "-c", "..."]` never unwrapped); wrapper parity (`FOO="a b" sh -c 'pytest -q'`, `b\ash -c 'pytest -q'`, `en\v pytest -q` -> `U`; `sh -c 'python3 -m unittest'` under `pytest`-only check -> `M`).
  6. Non-short-circuit final verification: pass->fail (`M`), pass->pending (`U`), pass->`pytest; true` (`U`), pass + timestamp-less other-session fail (`U`), fail->pass (`E`), multi-check summary surfacing failing check in `final_matching_verification`.
  7. Dual review correlation: evaluated `independent_review` blocking opp + `pre_pr` `PASS` -> `1` conflict (baseline preserved); `raw_review_opps` with `id="pre_pr_named_but_indep_stage", stage="independent_review"` + `pre_pr` `PASS` -> `0` conflicts; same raw opp + `independent_review` `PASS` -> `1` conflict.
  8. `opt_seq=None` safety (`_find_canonical_read_ordered`, reviewer `rounds[]` preserving `None`, `compare_events_order`, `agc resolve --save`), single `load_state` (`call_count == 1`), CLI JSON & Markdown E2E emitting `verification_scope_summary` cleanly with `--redact-paths`.
- **Full Isolated Suite & Quality Checks:**
  - Complete unit suite under `env -u AGC_HOME -u CODEX_HOME` with temporary `HOME`/`TMPDIR` (all non-socket tests sandboxed + narrow-loopback `test_studio` and `test_governance_neutral`), `0` failures, `0` skips.
  - `python3 -m py_compile` on all modified/added `agc_core/*.py` and `tests/*.py`.
  - Privacy scan on all added/modified files (zero private/operator `/Users/` paths, zero private logs).
  - AST CC & LOC delta audit vs `66810f00d07590e19acc57e2b307b0481d0f712a` confirming `scoped_eval.py` stays concise (~320–450 LOC, `CC <= 15` target) and `analytics.py`/`review_eval.py` remain clean.
