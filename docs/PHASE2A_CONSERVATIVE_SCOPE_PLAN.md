# Phase 2A-R Implementation Plan: Conservative Scope Observability Core

**Workflow Level:** W2 (Standard — cross-module scope simplification & correctness fixes, stdlib-only, offline)  
**Default Review Tier:** L2 (Deep — cross-module contracts across `review_eval.py`, `analytics.py`, `trace_adapter.py`, `tests/`)  
**Predecessor Plan (Preserved Untouched):** [docs/PHASE2A_IMPLEMENTATION_PLAN.md](PHASE2A_IMPLEMENTATION_PLAN.md) (`feat/phase2a-observability-core @ 3496382c4d76b4ad04ccc4ccaa02ac86c8261483`)  
**Incremental Cash Spend:** `$0.00` (Python `>= 3.11` stdlib only; 0 external dependencies; no daemons, hooks, or runtime model calls)

---

## 1. Governance Authority & Scope Change Basis (`workflow-routing §5`)

Under explicit user product-scope revision (approving Option 3), AGC Governance Observability is scoped to a **lightweight, passive, deterministic, conservative fail-closed execution & evidence verifier**. This constitutes a genuinely new, explicitly approved acceptance contract (`workflow-routing V1.1.2 §5`):

1. **Removed requirements (explicitly out of scope):**
   - Arbitrary complex shell control-flow/option emulation (`set -o pipefail`, `set -e; cmd; echo done`, positional `set`, subshells, heredocs, comment-split multi-line scripts, redirects inside pipelines).
   - Natural-language negation heuristics (`Not a _PASS_`, `Not **APPROVED**`) or free-prose verdict extraction.
   - Heuristic recovery of malformed, loosely interleaved, or non-contiguous Markdown review records.
2. **Preserved historical state & gate integrity (zero budget reset / zero bypass):**
   - Branch `feat/phase2a-observability-core` MUST remain intact at `3496382c4d76b4ad04ccc4ccaa02ac86c8261483` with its original artifacts (`docs/PHASE2A_IMPLEMENTATION_PLAN.md`), Phase 2A v1 Plan Review `PASS` (`4/4/6`), and Phase 2A v1 Pre-PR Review **`BLOCKED (8/8/8)`** preserved verbatim.
   - This new work operates exclusively on dedicated branch `feat/phase2a-conservative-observability`, undergoes a fresh **L2 Plan Review (`PASS` before code changes)**, retains and closes all 6 Round 8 findings under the new contract, and completes a fresh **L2 Pre-PR Review (`PASS` on full `main..HEAD` diff)** before opening a PR against `main`.

---

## 2. Explicit Supported Input Grammar & Coverage-Tradeoff Disclosure

Because the primary goal is **zero false-`PASS`, determinism, explainability, and low maintenance cost**, unsupported or ambiguous inputs fail closed into `U` / `AU` / `CORRUPT_REVIEW_RECORD` and **remain counted in denominator `A = E + M + U` (or `AU`) — NEVER silently dropped**:

| Surface | Explicitly Supported (Can Yield `E` or `M`) | Out of Scope / Conservative Degradation | Explicit Coverage Tradeoff |
| --- | --- | --- | --- |
| Shell command verification (`has_unverified_shell_exit`) | Single unconditional command or pure top-level `&&` chain without unquoted `;`, `\n`, `\r`, `\|`, single `&`, `#`, `(`, `)`, `` ` ``, `$(`, `<<`, or unclosed quotes/trailing escapes; leading unquoted `# ...` comment lines are ignored in segment scanning. Validated **before** verdict evaluation on both `reviewer_audit_match` and non-reviewer `command_match` whenever `require_exit_zero: true`. | Any command containing unquoted `;`, `\n`, `\r`, `\|`, single `&`, `#`, `(`, `)`, `` ` ``, `$(`, `<<`, unclosed quotes, or double-quoted subshell `` ` `` / `$(` -> **`U / CONDITIONAL_SHELL_EXIT_UNVERIFIED`** when `require_exit_zero: true` (`_update_shell_opts`, `_strip_heredoc_bodies`, and the `and not verdict_pat` skip are deleted). | Multi-statement / pipeline commands that previously relied on `set -o pipefail && cmd \| tee ...` or `set -e; cmd; echo done` degrade cleanly to `U` rather than inferring shell exit semantics. |
| Verdict extraction (`extract_review_verdict`) | 1) Unanimous authoritative structured labels (`Verdict:`, `Final Verdict:`, `Outcome:`, `Result:`, JSON `"verdict"` / `"outcome"`) whose cleaned value matches a canonical token (`PASS`, `CHANGES_REQUIRED`, `INSUFFICIENT`, `BLOCKED`) or `fullmatch`es `custom_pass_pat`.<br>2) Output whose every non-empty line, after delimiter stripping, is an exact standalone canonical token or `custom_pass_pat.fullmatch`. | Any conflicting labels or `>=2` distinct verdict classes in free prose -> **`AMBIGUOUS`** (`U / AMBIGUOUS_VERDICT_OUTPUT`); any free-form prose, negated wording (`Not **APPROVED**`), or unrecognized label value -> **`UNKNOWN`** (`U / MISSING_VERDICT_OUTPUT`, reason `"unstructured_verdict_output"`). `_NEGATED_PASS_RE` is removed completely. | Reviewers wrapping verdicts in conversational prose without an authoritative `Verdict:`/`Outcome:` line intentionally yield `U` (`evidence_missing_or_unobservable`) instead of heuristic regex `PASS`. |
| Markdown review records (`parse_review_records_markdown`) | Strict contiguous blocks only: 1) JSON review records array/object; 2) contiguous `review-routing §5` Key-Value blocks (`Review:` through valid metadata keys including `Outcome:`/`Verdict:`, bounded cleanly by blank line, code fence, heading, or EOF); 3) contiguous Markdown review tables (`col1 \| col2` with optional outer pipes, matching separator row, >=1 valid non-empty rows, terminated only by blank line, heading, fence, or EOF). | Incomplete KV blocks missing `Outcome`, non-KV text touching a KV block, tables directly touched by bare non-`\|` text lines, malformed/empty table rows (`Spec \| `) anywhere in the file—even after a preceding valid KV record (`bad_md_row_nopipe.md`, `kv_plus_bad_tbl.md`)—or 0-row review tables -> fail closed **`AgcBlockedError("CORRUPT_REVIEW_RECORD")`**. No cross-gap heuristic table boundary guessing (`valid_kv_start_lines` removed). | Loosely formatted mixed Markdown without blank-line separation fails closed instead of silently dropping rows. |
| Legacy workflow ambiguity (`analyze_trace` / `analyze_work_package`) | Distinct non-conflicting resolved `workflows` or `native_md` mode. | Untimestamped multi-session `LOADED` payloads disagreeing on resolved `workflows` -> `resolved["ambiguous_cross_session_resolution"] = True`, asset lists cleared, `requires_resolved_workflow` checks emit **`AU / WORKFLOW_RESOLUTION_AMBIGUOUS`** identically regardless of session ID order. | Eliminates session-ID sort nondeterminism across conflicting untimestamped sessions. |
| Pre-metadata Codex events & work-package `session_id` | Valid Codex rollouts regardless of whether initial events precede `session_meta`. | `trace_adapter.load_trace` backfills pre-`session_meta` events matching empty/`source_label` to final `session["session_id"]` and `evidence_ref["session_id"]`; `analytics._qualify_wp_item` & `_merge_wp_observed` unconditionally normalize both `session_id` and `evidence_ref["session_id"]` to `eff_sid`. | Same-basename pre-metadata events from separate traces can never be falsely compared by local `seq`. |

---

## 3. Preserved Round 8 Findings & Exact Disposition Matrix

All 6 findings from Phase 2A v1 Pre-PR Round 8 (`3496382`, `CHANGES_REQUIRED`) are retained and mapped directly to deterministic closures:

| Round 8 Finding | Original Defect | Phase 2A-R Closure & Affected Files |
| --- | --- | --- |
| **1. Blocking** `review_eval.py:126` | Shell splitter treated `# note; set -e` comment semicolons as delimiters, misinterpreting subsequent `pytest -q; true`. | Delete `_update_shell_opts` / `_strip_heredoc_bodies`; ignore unquoted `#` comments in `_split_top_level_delims`; degrade any `;`, `\n`, `\r`, `\|`, single `&`, `#`, subshell, or heredoc in `has_unverified_shell_exit` to `U`. (`agc_core/review_eval.py`) |
| **2. Blocking** `review_eval.py:54` | `_NEGATED_PASS_RE` handled only `PASS`, letting `Not **APPROVED**` / `Not **PASSED**` match `custom_pass_pat`. | Delete `_NEGATED_PASS_RE` and free-prose PASS inference; only authoritative structured labels (`fullmatch`) or standalone verdict-only lines can match canonical/custom verdicts; free prose (`Not **APPROVED**`) degrades to `UNKNOWN` (`U`) or `AMBIGUOUS`. (`agc_core/review_eval.py`) |
| **3. Major** `review_eval.py:848` | Bare `Review: Pre-PR` across table row + blank line + `Outcome: PASS` satisfied `starts_kv`, silently dropping `BLOCKED` table row. | Strict contiguous KV + table parsing: disallow blank/non-KV continuation of `Review:` blocks, require `Outcome:` on KV flush, remove `starts_kv` heuristic terminator in `_parse_markdown_review_tables`; invalid adjacency raises `CORRUPT_REVIEW_RECORD`. (`agc_core/review_eval.py`) |
| **4. Major** `analytics.py:1547` | Ambiguous untimestamped `LOADED` payloads still leaked session-ID-sorted `workflows` into `requires_resolved_workflow`. | Clear resolved asset lists when `ambig_res=True`, expose `resolved["ambiguous_cross_session_resolution"]`, and return `AU / WORKFLOW_RESOLUTION_AMBIGUOUS` in `_check_layer_b_preconditions`. (`agc_core/analytics.py`) |
| **5. Major** `analytics.py:2044` | Pre-`session_meta` Codex event retained source basename instead of effective `session_id`, allowing cross-session `seq` comparison. | Backfill empty/`source_label` event IDs in `trace_adapter.load_trace` AND unconditionally stamp `eff_sid` onto both top-level `session_id` and `evidence_ref["session_id"]` in `_qualify_wp_item` / `_merge_wp_observed`. (`agc_core/trace_adapter.py`, `agc_core/analytics.py`) |
| **6. Minor** `review_eval.py:982` | `_record_tiebreak_key` omitted `raw_stage_label`, making identical-coordinate tie selection order-dependent. | Sort `_record_tiebreak_key` by `(source_label, line_ref, json.dumps(rec, sort_keys=True, ensure_ascii=True, default=str))`. (`agc_core/review_eval.py`) |

---

## 4. Executable Implementation Tasks & Files Changed

1. **`agc_core/review_eval.py`**:
   - Shell simplification (`has_unverified_shell_exit`, comment-aware `_split_top_level_delims`, keep `has_unverified_pipeline_exit` alias).
   - Move shell exit validation (`if rule.get("require_exit_zero"): ... -> U / CONDITIONAL_SHELL_EXIT_UNVERIFIED`) **before** `if verdict_pat is not None:` inside `evaluate_reviewer_audit_sequence` so unsupported shell wrappers (`omp --print || true`) always degrade cleanly even when output contains `Verdict: PASS` or `Verdict: CHANGES_REQUIRED`.
   - Strict structured/standalone `extract_review_verdict`, strict contiguous `parse_review_records_markdown` (supporting standard `col1 | col2` tables with optional outer pipes while rejecting any malformed table suffix even after a valid KV block), and full-record `_record_tiebreak_key` determinism. Target net reduction in complexity/branches (`_update_shell_opts`, `_strip_heredoc_bodies`, `_NEGATED_PASS_RE`, `valid_kv_start_lines` removed).
2. **`agc_core/trace_adapter.py`**: Backfill pre-`session_meta` events matching `(None, "", source_label)` to final `session["session_id"]` and update `evidence_ref["session_id"]` inside `load_trace`.
3. **`agc_core/analytics.py`**:
   - Propagate `ambiguous_cross_session_resolution` and return `AU / WORKFLOW_RESOLUTION_AMBIGUOUS` in `_check_layer_b_preconditions`; unconditionally normalize `session_id` and `evidence_ref["session_id"]` to `eff_sid` in `_qualify_wp_item` and `_merge_wp_observed`.
   - Update `_eval_single_command_event` (non-reviewer `command_match` & `command_after_last_write`) to: (a) enforce shell-exit verification **before** verdict inspection whenever `rule.get("require_exit_zero")` (removing `and not verdict_pat`); (b) route `verdict_pat` checks strictly through `extract_review_verdict(out_prev, custom_pass_pat=verdict_pat)` instead of `verdict_pat.search(out_prev)`, mapping `CHANGES_REQUIRED`/`BLOCKED` -> `M / REVIEW_VERDICT_BLOCKING`, `INSUFFICIENT` -> `U / REVIEW_VERDICT_INSUFFICIENT`, `AMBIGUOUS` -> `U / AMBIGUOUS_VERDICT_OUTPUT`, `UNKNOWN` -> `MISSING_VERDICT_OUTPUT`, and preserving candidate precedence cleanly in `_eval_layer_b_command_match`.
4. **`docs/ANALYTICS_E2_MVP.md`**: Update §9 with Phase 2A-R conservative grammar boundaries and coverage-tradeoff disclosure.
5. **`tests/test_phase2a_observability.py`**:
   - Update complex-shell assertions to expect conservative `U / CONDITIONAL_SHELL_EXIT_UNVERIFIED`, migrate lines 230–231 negated-PASS assertions from `missing_verdict_output` to `unstructured_verdict_output` (preserving `UNKNOWN`), add conservative-degradation controls (`cd /repo && pytest -q` -> `E`, `# pytest -q` -> `M`), retain `bad_md_row_nopipe.md` and `kv_plus_bad_tbl.md`, and add dedicated regression assertions closing all 6 Round 8 findings PLUS Kimi Plan Review Critical #1/#2 cases (`omp --print || true` with `Verdict: PASS` -> `U`, `omp --print || true` with `Verdict: CHANGES_REQUIRED` -> `U`, and non-reviewer `command_match` with `require_stdout_verdict_regex: "\bPASS\b"` on `Not a PASS`, `AMBIGUOUS`, `CHANGES_REQUIRED`, and `pytest -q || true` + `Verdict: PASS` -> `U`). All 78 baseline unit tests remain untouched and 100% passing.

*(Untouched by design: `docs/PHASE2A_IMPLEMENTATION_PLAN.md`, `feat/phase2a-observability-core @ 3496382`, `Prj_Review`, host governance files, live K-Line Trainer.)*

---

## 5. Verification & Gate Criteria

After final edit, ALL of the following must pass with zero skipped/relaxed assertions:
- All 10 unit test modules (`tests/test_phase2a_observability.py`, `test_analytics.py`, `test_trace_adapter.py`, `test_config_adapter.py`, `test_install_preview_rollback.py`, `test_resolver.py`, `test_skills_manager.py`, `test_wrapper.py`, `test_governance_neutral.py`, `test_studio.py`).
- All 78 existing baseline tests from `main` pass untouched.
- External review 5 reproduction cases (`R1 CHANGES_REQUIRED -> R2 PASS`, `R1 PASS -> R2 CHANGES_REQUIRED`, stale `PASS` before write, `Not a PASS. Verdict: CHANGES_REQUIRED`, `approval denied`) continue passing identically.
- `python3 -m py_compile` on all touched Python modules + `cli` Markdown E2E (`--work-package WP-CLI-E2E --review-record ... --target-revision abc1234 --output-format markdown`).
- Privacy scan across `agc_core/`, `docs/`, `examples/`, `tests/` (`/(?:Users|home)/` matches strictly expected synthetic/regex literals, 0 leaked home paths).
- Fresh **L2 Plan Review `PASS`** before Step 3 coding, and fresh **L2 Pre-PR Review `PASS`** on committed `HEAD` diff `main..HEAD` before pushing `feat/phase2a-conservative-observability` and opening a PR against `main`.

---

## 6. Independent Plan Review Record (`review-routing §5`)

```text
Review: Plan Review / docs/PHASE2A_CONSERVATIVE_SCOPE_PLAN.md (branch feat/phase2a-conservative-observability)
Tier/type: L2
Reviewer requested: omp / kimi-code / k3.1-pro / high (Repository read-only; OpenCode Go Monthly 100% exhausted -> Kimi candidate per review-models.yaml v1.8.3)
Runtime observed: exit=0, agent_end=True, provider=kimi-code, model=k3.1-pro, tools=19 (read-only), forbidden=0 (server-side effort not independently observable)
Reason: Revised Phase 2A-R conservative scope & contract across review_eval.py, trace_adapter.py, analytics.py, docs, tests (W2 / L2)
Outcome: PASS
Rounds: 2 / 3 / 6
Failed invocations: 0
Fallback / escalation: Opencode Go Monthly quota exhausted (100%) -> selected L2 candidate kimi_k31_pro_high; reused same reviewer for R2
Budget extensions: none
Unresolved blockers: none (R1 2 Critical + 1 Major + 1 Minor -> R2 PASS)
```
