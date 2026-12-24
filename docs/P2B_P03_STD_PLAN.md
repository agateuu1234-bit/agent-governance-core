# P2B-P03-STD Implementation Plan — Threat-Model-Scoped P0-3 Reviewer Gate (`v0.9`)

- **Work Package:** `P2B-P03-STD` (Owner-Approved Threat-Model-Scoped P0-3 Reviewer Gate)
- **Workflow Tier:** `W2 — Standard`
- **Required Independent Gates:**
  1. `P2B-P03-STD-PLAN` (`L2` Plan Review BEFORE any code or test edits)
  2. `P2B-P03-STD-PREPR` (`L2` Whole-Branch Pre-PR Review AFTER implementation and full isolated verification)
- **Base Commit:** `0b41875d72b46a19501f30590eff6c36203c9227` (merged `origin/main`, tree `85fc7bcdeb9f7f41c38fc10b4ff0967ad251f28b`)
- **Branch:** `feat/p2b-p03-std-reviewer-gate`
- **Runtime Dependencies Added:** `0` (Python `>= 3.11` stdlib only; `$0.00` incremental cash)
- **Untouched Boundaries:** `agc_core/trace_adapter.py` MUST NOT be modified (Codex rollout 1-to-1 dedup is already verified and merged in `0b41875`). Generic `command_match` behavior remains 100% untouched.
- **Recorded Retired Lineage (Permanently Preserved — Zero Resets):**
  - `PR #20 (8/8)` — `BLOCKED`
  - `Gate A (6/6)` — `BLOCKED`
  - `U3-PLAN (8/8)` — `BLOCKED`
  - `P2B-INTEGRATION-PREPR (8/8)` — `BLOCKED`
  - `P2B-ARCH-03-PREPR (8/8 @ 827de13c)` — `BLOCKED`
  - `P2B-P03-ALLOWLIST-PREPR (8/8 @ da47efd9)` — `BLOCKED`
- **Fresh Cumulative Review Ledger:** `.scratch/p2b-p03-std-review-ledger.md` (local scratch outside Git)

---

## 1. Objective & Problem Statement

In base `0b41875`, Layer A (`agc_core/analytics.py`) classifies reviewer commands via a broad regex (`\b(?:omp|codex\s+exec|agy\s+--agent\s+ro-reviewer)\b`) while Layer B (`agc_core/review_eval.py` + `agc_core/scoped_eval.py`) pre-filters events by `command_regex` before calling `evaluate_reviewer_audit_sequence` (`CC = 96`). This causes five concrete observability defects for honest agent runs:

1. **False positives on non-reviewer commands:** Ordinary `codex exec -s read-only`, `codex exec --sandbox read-only`, `agy --agent coder`, `echo "omp --print"`, or `python3 -c 'print("PASS")' omp` can be misclassified as reviewer invocations or pollute Layer A buckets.
2. **Wrapper blindness & false omission:** Review wrapper scripts (`./run_review.sh`, `python3 scripts/review.py`, `bash run_review.sh`) are dropped by `command_regex` pre-filtering instead of surfacing conservatively as `U / WRAPPER_REVIEWER_UNVERIFIED` (never `E`).
3. **Permissive shell compounds on reviewer commands:** Compound/redirection/expansion/launcher/malformed reviewer invocations can evade strict single-segment verification or bypass `CONDITIONAL_SHELL_EXIT_UNVERIFIED` ordering.
4. **Coupled disallowed-command detection:** Pre-filtering by `command_regex` hides disallowed commands (e.g. `codex exec -s read-only`) when `command_regex` does not match, or fails to separate `disallowed_observed` (`M`) from `disallowed_unobserved` (`U`) and `disallowed_denied` (`U`).
5. **Layer A / Layer B drift & high complexity:** Layer A and Layer B lack a single shared classifier (`assess_reviewer_event`), and `evaluate_reviewer_audit_sequence` has `CC = 96`.

`P2B-P03-STD` introduces a lean, stdlib-only leaf module `agc_core/reviewer_gate.py` (`<= 280 LOC`, `max CC <= 15`, `0` functions `> 15`, `0` internal `agc_core` imports) scoped strictly to the Owner-approved passive honest-agent threat model, wires Layer A and Layer B through one shared classifier, and reduces `agc_core/review_eval.py` `max CC` from `96` to `<= 55` (target `49`).

---

## 2. Owner-Approved Passive Threat Model (`2026-12-24`, `"批准"`)

The owner explicitly approved Option 2 on `2026-12-24`: scope passive offline `P0-3` (`agc_core/reviewer_gate.py`) to **honest, non-obfuscated agent commands**, explicitly excluding **adversarial shell obfuscation** (which belongs to OS/sandbox/runtime `execve` layers, not passive post-hoc log parsing).

### 2.1 In Scope (Honest-Agent Static Observability)

1. **Strict Direct Allowlist (`CATEGORY_DIRECT`, eligible for `E` ONLY when clean single segment):**
   - Accepts ONLY unwrapped direct invocations:
     - Raw `direct_argv` (not starting with a shell/launcher/env-assignment),
     - Exact 3-element shell transport `[sh|bash|zsh, -c|-lc, single_cmd]` (matching basename of `argv[0]`, e.g. `/bin/zsh -lc ...`), where `single_cmd` is a clean single segment, OR
     - A single POSIX `shlex.split`-parseable command string segment with optional leading `VAR=VAL` env assignments, ignoring standard POSIX `#` comments at token-start (including comment-only lines and inline `# ...` comments), and:
       - **ZERO** shell operators (`&&`, `||`, `;`, `|`, `&`, or non-trailing `\n` separating commands),
       - **ZERO** redirections (`>`, `<`),
       - **ZERO** expansions (unquoted `$` or `` ` ``; double-quoted unescaped `$` or `` ` ``; note single-quoted `'$WT'` is literal and NOT an expansion, and `~` in paths like `--config ~/.omp/review-overlay.yaml` is permitted),
       - **ZERO** subshells/grouping (`(`, `)`, `{`, `}`),
       - **ZERO** `!` negation.
   - Allowed reviewer executables & positive forms (scanning flags strictly BEFORE `--`, rejecting duplicate/conflicting flag values):
     - **`omp`**: requires `--print` or `-p` before `--` (excluding preflight subcommands `usage`, `models`, `config`, and flags `--help`, `-h`, `--version`, `-v` before `--`).
     - **`agy`**: requires `--agent <reviewer_profile>` (or `--agent=<reviewer_profile>`) before `--` with no conflicting `--agent` values AND `-p` or `--prompt` (or `--prompt=...`/`-p=...`) before `--` (excluding preflight `usage`, `agents`, `models`, `config`, `--help`, `-h`, `--version`, `-v` before `--`). Default reviewer profile predicate splits `name.lower()` into exact word tokens on `[^a-z0-9]+` (`tokens = {t for t in re.split(r"[^a-z0-9]+", name.lower()) if t}`), rejects first if `tokens & {"non", "no", "coder", "builder", "writer"}` is non-empty, and accepts iff `tokens & {"review", "reviewer", "audit", "auditor"}` is non-empty (exact token membership, never substring matching — so `ro-reviewer`, `code-review`, `security-audit` pass, while `coder`, `nonreviewer`, `non-reviewer`, `previewer`, `ceo-coordinator` are rejected); when `reviewer_profiles` is explicitly configured on a check rule, exact case-insensitive set membership in `reviewer_profiles` is used.
     - **`codex`**:
       - `codex review ...` (excluding `--help`, `-h`, `--version`, `-v` before `--`), OR
       - `codex exec ...` ONLY when explicitly invoking a reviewer profile via `--profile <reviewer_profile>` / `-p <reviewer_profile>` (or `=` form) before `--` matching the reviewer profile predicate with no conflicting `--profile`/`-p` values and no conflicting or writable `-s`/`--sandbox` flags (`workspace-write`, `danger-full-access`). Ordinary `codex exec -s read-only`, `codex exec --sandbox read-only`, and `codex exec --sandbox=read-only` (without a reviewer profile) NEVER qualify as `CATEGORY_DIRECT`.
2. **Preflight Filtering (`CATEGORY_PREFLIGHT`):**
   - Single-segment `omp usage|models|config|--help|-h|--version|-v`, `agy usage|agents|models|config|--help|-h|--version|-v`, `codex --help|-h|--version|-v`, `codex review --help`, `codex exec --help|--version` (flags strictly before `--`; `codex exec -s read-only -- --help` is NOT preflight).
   - Pure top-level `&&` chains where every segment is preflight, lookup (`command -v`/`-V`, `which`, `type`), or benign non-executing utility (`true`, `echo`) AND at least one segment is reviewer preflight (e.g., `command -v omp && omp --version && omp --help`) -> `CATEGORY_PREFLIGHT` (never `attempt`/`executed`).
3. **Wrapper Separation (`CATEGORY_WRAPPER` -> `U / WRAPPER_REVIEWER_UNVERIFIED`, NEVER `E`):**
   - Direct script invocation (`./run_review.sh`, `scripts/review.py`, `/path/to/audit.sh` — path containing `/` whose basename matches `(?:^|[/_-])(?:review|reviewer|audit|auditor)(?:[._-]|$)` with script extension or executable name) OR
   - Supported interpreter (`python`/`python3[.x]`, `sh`/`bash`/`zsh`/`dash`/`ksh`, `node`/`ruby`/`perl`) running a review script as the **first positional operand** after **simple zero-arg flags only** (and optional `--`).
   - Any inline-code or value-taking option (`-c`, `-m`, `-e`, `-W`, `-X`, `-O`, `+O`, `-o`, `+o`, attached `-c'...'`, or any unrecognized flag) immediately terminates wrapper matching so negative controls (`python3 -c 'print("PASS")' omp`, `python3 -c'print(0)' review.py`, `bash -O review.sh`, `cat review.py`, `echo omp --print`) remain `CATEGORY_NON_REVIEWER`.
4. **Conservative Fail-Closed `U` for Ordinary Compound / Redirection / Launcher / Malformed Reviewer Commands:**
   - Normal compound, conditional, redirection, expansion, negated, background, control-flow (`if`/`then`/`while`), command-substitution (`$(omp --print)`), or launcher-wrapped (`timeout`, `env`, `time`, `nice`, `ionice`, `nohup`, `sudo`, `stdbuf`, `command`, `exec`, `builtin` — supporting both short and long value-taking options such as `env --unset FOO`, `env --chdir /tmp`, `timeout --kill-after 5 10`, `time -p`, and failing closed on unrecognized launcher flags when a reviewer token follows) reviewer invocations:
     - Classify as `CATEGORY_DIRECT` (or `CATEGORY_WRAPPER` for launcher-wrapped/compound review scripts) with `shell_unverified=True`, `executed=False`, `verdict=None`, `verdict_verified=False`, `canonical_verdict_verified=False`.
     - MUST NEVER yield `E` — any `shell_unverified=True` reviewer (whether direct or wrapper, e.g., `timeout 5 ./run_review.sh`) degrades consistently to `U / CONDITIONAL_SHELL_EXIT_UNVERIFIED`, whereas clean single-segment wrappers (`shell_unverified=False`, e.g., `./run_review.sh`, `python3 scripts/review.py`) yield `U / WRAPPER_REVIEWER_UNVERIFIED`.
   - Unclosed-quote / trailing-escape malformed reviewer commands (including after balanced leading `VAR=VAL` assignments such as `REVIEW_DIR="/tmp/my reviews" omp --print 'unclosed`):
     - Classify as `CATEGORY_MALFORMED` with `shell_unverified=True`, `attempt=False`, `executed=False`, `verdict_verified=False`, degrading to `U / CONDITIONAL_SHELL_EXIT_UNVERIFIED`.
   - Ordinary non-executing utilities, even under simple launchers (`echo "omp --print"`, `time -p echo "omp --print"`), remain `CATEGORY_NON_REVIEWER`.
5. **Independent `disallow_command_regex` Across `command` & `direct_argv`:**
   - Evaluates `dis_pat` independently on ALL non-governance `run_command` events across BOTH `command` and `direct_argv` (including `sh`/`bash`/`zsh` `-c`/`-lc` wrappers, launcher wrappers, POSIX-unquoted tokens, and compound commands like `codex exec -s read-only smoke && omp --help` or `sh -c 'codex "exec" "-s" "read-only" smoke && omp --help'`).
   - Skips **ONLY** clean single-segment events matching:
     - Provably non-executing read-only utilities: `echo`, `printf`, `cat`, `head`, `tail`, `grep`, `wc`, `cut`, `uniq`, `tr`, `true`, `false`, `:`, `which`, `type`, `command -v`/`-V` (NEVER `command -p`), `rg` without `--pre`/`--pre=*`, `git` read-only subcommands strictly in `{"log", "status", "rev-parse"}` without `-c`/`--config`/`--exec-path`/`--pager`/`--ext-diff` (mutating/output-writing utilities such as `sort`, `git branch`, and `git tag` are NEVER exempted), and `python`/`python3` with `-c ...`;
     - Single-segment preflight (`codex exec --help`, `omp usage`, `agy --version`; NEVER flags after `--` like `codex exec -s read-only -- --help`);
     - Single-segment `exclude_command_regex` when configured on the check rule.
   - Distinguishes `disallowed_observed` (`result_observed=True` and `(exit_code is not None or is_error)` and not `approval_denied`), `disallowed_unobserved` (not `approval_denied` and `(not result_observed or (exit_code is None and not is_error))`), and `disallowed_denied` (`approval_denied`).

### 2.2 Explicitly Out of Scope (Owner-Approved `2026-12-24` Passive Threat Model)

**Adversarial shell obfuscation intended to evade static log inspection** is explicitly outside the threat model of passive post-hoc log parsing (belonging instead to OS `execve`/sandbox/runtime interception layers):

- ANSI-C / octal / hex / unicode / backslash-spliced executable names (`$'omp'`, `$'\157\155\160'`, `o\mp`, `co\dex`);
- Dynamic command-head splicing / variable / glob / brace / Zsh `EQUALS` (`=cmd`) / `IFS` / alias / indirect `eval` / nested multi-shell obfuscation (`o$(:)mp`, `om?`, `o{m,x}p`, `zsh -c '=omp'`, `codex exec -s $(printf read-only)`, `python3 -c 'os.system(...)'`).

Implementation MUST NOT add ANSI-C decoders, glob/brace/zsh-equals scanners, or obfuscation-chasing heuristics.

---

## 3. Architecture & Exact Module Contracts

### 3.1 New Pure Leaf Module: `agc_core/reviewer_gate.py`

- **Hard Budgets:** `<= 280 LOC`, `max CC <= 15`, `0` functions `> 15`, `0` internal `agc_core.*` imports (stdlib only: `dataclasses`, `pathlib.Path`, `re`, `shlex`, `typing`).
- **Public API:**
  - Constants: `CATEGORY_DIRECT`, `CATEGORY_WRAPPER`, `CATEGORY_PREFLIGHT`, `CATEGORY_MALFORMED`, `CATEGORY_NON_REVIEWER`.
  - `@dataclass(frozen=True) class ReviewerAssessment`:
    - `category: str`
    - `reviewer_tool: str | None` (`"omp" | "agy" | "codex" | "wrapper" | None`)
    - `shell_unverified: bool`
    - `attempt: bool` (`True` for `direct`/`wrapper`, `False` for `preflight`/`malformed`/`non_reviewer`)
    - `approval_denied: bool`
    - `executed: bool` (`category == CATEGORY_DIRECT and not approval_denied and not shell_unverified and result_observed and exit_code == 0 and not is_error`)
    - `canonical_verdict: str | None`
    - `canonical_verdict_source: str`
    - `canonical_verdict_verified: bool` (`executed and not truncated and canonical_verdict == "PASS"`)
    - `verdict: str | None` (equals `canonical_verdict` when no `custom_verdict_fn` is passed; otherwise result of `custom_verdict_fn`)
    - `verdict_source: str`
    - `verdict_verified: bool` (`executed and not truncated and verdict == "PASS"`)
  - `assess_reviewer_event(ev: dict[str, Any], *, reviewer_profiles: frozenset[str] | None = None, extra_reviewer_profiles: frozenset[str] | None = None, verdict_fn: Callable[[str], tuple[str, str]] | None = None, custom_verdict_fn: Callable[[str], tuple[str, str]] | None = None) -> ReviewerAssessment`
    - Profile matching contract: when `reviewer_profiles` is set (Layer B rule override), exact case-insensitive membership in `reviewer_profiles`; otherwise default exact-token predicate OR membership in `extra_reviewer_profiles` (used by Layer A when a checkpack configures custom `reviewer_profiles` across one or more checks, guaranteeing Layer A captures every invocation matched by any Layer B check).
    - Self-contained approval-denial detection matching `canonical_ir.is_approval_denied_text` tokens (`error_class == "approval_denied"` or denial token in lowercased `command_output_preview`).
    - Classifies `direct_argv` / `command` via the clean-segment scanner, exact 3-arg shell transport unwrapper, launcher unwrapper, wrapper detector, compound segment scanner, and malformed head detector.
    - When `executed` is True, invokes `verdict_fn(preview)` for `canonical_verdict`/`canonical_verdict_source` (defaulting to a minimal fallback if omitted) and `custom_verdict_fn(preview)` if supplied (else mirrors canonical verdict). Sets `canonical_verdict_verified` and `verdict_verified` to `False` whenever `ev.get("truncated")` is True.
  - `matches_disallowed_command(ev: dict[str, Any], dis_pat: re.Pattern[str] | None, *, excl_pat: re.Pattern[str] | None = None, reviewer_profiles: frozenset[str] | None = None) -> bool`
    - Applies the single-segment exemption rules in §2.1.5, then searches `dis_pat` across raw `command`, joined `direct_argv`, unwrapped shell/launcher inner strings, and POSIX-unquoted segment token strings (bounded unwrap depth `<= 2`).

### 3.2 Thin Wiring in `agc_core/review_eval.py`

- **Target Hook:** `_derive_execution_status` & `evaluate_reviewer_audit_sequence` (`agc_core/review_eval.py:985-1168`, base `CC = 96`).
- **Refactoring Plan:** Split `evaluate_reviewer_audit_sequence` into small cohesive helpers (each `CC <= 15`, dropping module `max CC` from `96` to `49 <= 55`):
  1. `_partition_reviewer_events(...)`: iterates ALL non-governance `run_command` events, runs `matches_disallowed_command` (independent of `command_regex`) into `disallowed_observed`, `disallowed_unobserved`, `disallowed_denied`, and runs `assess_reviewer_event(ev, reviewer_profiles=..., verdict_fn=extract_review_verdict, custom_verdict_fn=custom_fn)` into `direct_items` (filtered by `command_regex` when configured and single-segment `exclude_command_regex` when clean), `wrapper_items`, `malformed_items`, and `preflight_filtered` count.
  2. `_build_reviewer_rounds_and_facts(...)`: orders direct runs via `order_cross_session_events` (preserving deterministic display order when denied runs lack timestamps), builds `rounds[]` and `review_facts` including backward-compatible keys (`invocation_approval`, `execution_status`, `final_verdict`, `coverage_scope`, `total_matched_invocations`, `preflight_filtered_count`, `approval_denied_count`, `executed_rounds`, `failed_invocations`, `rounds`) PLUS additive P0-3 parity keys (`verdict_verified_rounds`, `canonical_verdict_verified_rounds`, `wrapper_invocations_count`, `wrapper_denied_count`, `malformed_invocations_count`, `disallowed_observed_count`, `disallowed_unobserved_count`).
  3. `_eval_empty_direct_fallback(...)`: implements Priority 6 exact fallback order:
     `disallowed_observed (M / DISALLOWED_COMMAND_PATTERN)` -> `disallowed_unobserved (U / EXECUTION_RESULT_UNOBSERVED, execution_status="execution_unobserved")` -> `disallowed_denied (U / APPROVAL_DENIED_NOT_EXECUTED, invocation_approval="denied")` -> `malformed (U / CONDITIONAL_SHELL_EXIT_UNVERIFIED)` -> `non_denied_wrappers with shell_unverified=True (U / CONDITIONAL_SHELL_EXIT_UNVERIFIED)` -> `clean non_denied_wrappers (U / WRAPPER_REVIEWER_UNVERIFIED)` -> `denied_wrappers (U / APPROVAL_DENIED_NOT_EXECUTED, invocation_approval="denied")` -> `has_trunc or term_status != "completed" (U / TRUNCATED_OR_INCOMPLETE_TRACE)` -> `assistant_messages self-report (U / SELF_REPORTED_ONLY)` -> `M / EXPECTED_COMMAND_MISSING`.
  4. `_eval_latest_direct_run(...)`: implements Priority 5 exact gate order on `latest` (latest non-denied direct run):
     - `shell_unverified` -> `U / CONDITIONAL_SHELL_EXIT_UNVERIFIED` (checked BEFORE `execution_unobserved` and `executed_failed`, with `execution_status="shell_unverified"`, `final_verdict=None`)
     - `execution_unobserved` -> `U / EXECUTION_RESULT_UNOBSERVED`
     - `executed_failed` -> `U / TRUNCATED_OR_INCOMPLETE_TRACE` if `has_trunc or latest.get("truncated")` else `M / COMMAND_EXECUTION_FAILED`
     - `required_pre_read_regex` (preserving `pre_read_scope_checker`!) -> `CROSS_SESSION_ORDERING_UNVERIFIABLE` / `PRE_READ_SCOPE_UNVERIFIED` / `MISSING_REQUIRED_PRE_READ`
     - `require_stdout_verdict_regex` & truncation guard -> `REVIEW_VERDICT_BLOCKING` / `TRUNCATED_OR_INCOMPLETE_TRACE` / `REVIEW_VERDICT_INSUFFICIENT` / `AMBIGUOUS_VERDICT_OUTPUT` / `MISSING_VERDICT_OUTPUT`
     - `cwd_scope_checker` -> `U / WORKTREE_SCOPE_UNVERIFIED`
     - `_check_edits_after` & `incomplete_write_refs` -> `CROSS_SESSION_ORDERING_UNVERIFIABLE` / `COMMAND_STALE_AFTER_WRITE` / `REVIEW_COVERAGE_STALE_NEEDS_ASSESSMENT` / `INCOMPLETE_WRITE_OR_SCOPE_UNVERIFIABLE`
     - Later or incomparable unverified malformed or non-denied wrapper relative to `latest` (`compare_events_order(latest, ev, regressed_sessions=reg) in {None, -1, 0}`, where `reg` is passed in by caller or computed via `find_clock_regressed_sessions(files_read + files_written + cmd_evts)`): if any malformed or `shell_unverified=True` wrapper -> `U / CONDITIONAL_SHELL_EXIT_UNVERIFIED`; else if any clean non-denied wrapper -> `U / WRAPPER_REVIEWER_UNVERIFIED` (prevents an earlier clean `PASS` from masking a subsequent, unorderable, or clock-regressed-session wrapper/malformed run, while allowing a verifiably later clean direct `PASS` to supersede an earlier wrapper/malformed attempt)
     - All gates pass -> `_apply_epistemic_cap("E", cap) / COMMAND_VERIFIED`.
  5. Unified Top-Level Priority in `evaluate_reviewer_audit_sequence`:
     1. `disallowed_observed` -> ALWAYS `M / DISALLOWED_COMMAND_PATTERN` (preserving full `review_facts` including denied rounds; never suppressed by denied-only runs, ordering uncertainty, or another event's unobserved status).
     2. Empty `direct_items` -> `_eval_empty_direct_fallback(...)`.
     3. `not order_ok` -> `U / CROSS_SESSION_ORDERING_UNVERIFIABLE` (or `U / EXECUTION_RESULT_UNOBSERVED` if `disallowed_unobserved`).
     4. `denied`-only direct attempts (`not non_denied_runs and denied_runs`) -> `U / EXECUTION_RESULT_UNOBSERVED` if `disallowed_unobserved` else `U / APPROVAL_DENIED_NOT_EXECUTED` (`executed_rounds == 0`, preserving `review_facts.rounds`).
     5. `_eval_latest_direct_run(...)`; if `disallowed_unobserved` is non-empty and the direct-run result is not `M`, override to `U / EXECUTION_RESULT_UNOBSERVED` so `disallowed_unobserved` NEVER yields `E` (while allowing any higher direct-run `M` to fire).
- **Decoupling Guarantee:** All generic `command_match` helpers (`command_matches_pattern`, `has_executable_command_segment`, `has_unverified_shell_exit`, `is_approval_denied_event`, `_segment_is_preflight`) remain 100% untouched.

### 3.3 Thin Wiring in `agc_core/analytics.py`, `agc_core/scoped_eval.py`, `agc_core/emit_redactor.py`, `agc_core/__init__.py`

- **`agc_core/analytics.py`:**
  - Helper `_collect_checkpack_reviewer_profiles(checks: dict[str, Any] | None) -> frozenset[str] | None`: extracts the union of any explicit `evidence_rule.reviewer_profiles` strings across all `reviewer_audit_match` checks in the checkpack (or `None` when none configured), and passes `extra_reviewer_profiles` into `_extract_observed` and `_merge_wp_observed` in both `analyze_trace` and `analyze_work_package` (including multi-check work packages).
  - `_record_command_artifact` (`lines 255-300`) & `_extract_observed` (`lines 301-385`): use `assess_reviewer_event(ev, extra_reviewer_profiles=extra_profiles, verdict_fn=extract_review_verdict)` on every non-governance `run_command` event (supporting both `command` and `direct_argv`) to populate:
    - `observed.reviewer_invocations` (non-denied `CATEGORY_DIRECT` events, preserving all legacy fields + `category`, `reviewer_tool`, `shell_unverified`, `approval_denied`, `executed`, `verdict`, `verdict_source`, `verdict_verified`)
    - `observed.reviewer_wrapper_invocations` (non-denied `CATEGORY_WRAPPER` events)
    - `observed.reviewer_denied_attempts` (approval-denied direct or wrapper attempts)
  - Layer A / Layer B Projected Parity Invariant: for any `reviewer_audit_match` check evaluated over the retained session events, projecting `observed.reviewer_invocations` to that check's rule scope (matching `command_regex`, excluding clean single-segment `exclude_command_regex`, and matching `reviewer_profiles` when overridden) yields the exact same event set as **non-denied `direct_items`** (while projecting direct entries of `observed.reviewer_denied_attempts` to the same rule scope matches denied `direct_items`), and `sum(1 for item in projected if item["verdict_verified"]) == review_facts["canonical_verdict_verified_rounds"]` (including when `reviewer_profiles` contains custom profiles outside the default predicate such as `{"security"}`).
  - `_merge_wp_observed` (`lines 1875-1940`): accept `extra_reviewer_profiles`, forward it to `_extract_observed`, and merge + session-qualify (`ensure_sid=True`) `reviewer_wrapper_invocations` and `reviewer_denied_attempts` alongside `reviewer_invocations`.
  - `_eval_layer_b_command_match` (`lines 1561-1590`): for `kind == "reviewer_audit_match"`, pass ALL non-governance `run_command` events (having `command` or `direct_argv`) directly to `evaluate_reviewer_audit_sequence` without `cmd_pat` pre-filtering; keep `command_match` untouched.
- **`agc_core/scoped_eval.py`:**
  - `eval_scoped_command_match` (`lines 1276-1294`): for `kind == "reviewer_audit_match"`, pass ALL non-governance `run_command` events (having `command` or `direct_argv`) directly to `evaluate_reviewer_audit_sequence` without `cmd_pat` pre-filtering; keep `command_match` 100% untouched.
- **`agc_core/emit_redactor.py`:**
  - `redact_payload` (`lines 141-150`) recursively traverses all nested dicts/lists/strings, automatically redacting `observed.reviewer_invocations`, `observed.reviewer_wrapper_invocations`, `observed.reviewer_denied_attempts`, and `opportunities[*].review_facts`. Zero code changes needed unless tests reveal an edge case; verified explicitly under `--redact-paths`.
- **`agc_core/__init__.py`:**
  - Export `CATEGORY_DIRECT`, `CATEGORY_WRAPPER`, `CATEGORY_PREFLIGHT`, `CATEGORY_MALFORMED`, `CATEGORY_NON_REVIEWER`, `ReviewerAssessment`, `assess_reviewer_event`, `matches_disallowed_command`.

### 3.4 Checkpack Templates & Documentation

- **`examples/analytics/example-dev-checks.json` (`lines 18-25`)** & **`examples/analytics/example-native-md-checks.json` (`lines 74-82`)**:
  - Update `manifest_read_before_reviewer` (`kind: "reviewer_audit_match"`) `command_regex` to `"\\b(?:omp|codex\\s+(?:review|exec)|agy\\s+--agent(?:=|\\s+)\\S+)\\b"` so all three direct allowlisted families (`omp`, `codex review` / profiled `codex exec`, `agy --agent <reviewer_profile>`) match cleanly while ordinary `codex exec -s read-only` and `agy --agent coder` remain excluded by `reviewer_gate.py`.
  - Keep `unmanifested_reviewer_flag` (`kind: "command_match"`) untouched.
- **`docs/ANALYTICS_E2_MVP.md`:**
  - Append Section 12 documenting `P2B-P03-STD` (`v0.9` P0-3 Threat-Model-Scoped Reviewer Gate): verbatim Owner-approved passive non-obfuscated threat-model boundary (In Scope & Explicitly Out of Scope), Layer A/B shared classifier contract, priority table, wrapper separation, and explicit disclosure that the `56` historical real-log entries remain `unverified`.

---

## 4. Test & Verification Plan

### 4.1 New Comprehensive Unit & Integration Suite: `tests/test_reviewer_gate.py`

1. **Direct Allowlist Positive & Negative Controls:**
   - Positive: `omp --print`, `omp -p "review"`, `omp --config ~/.omp/review-overlay.yaml --print`, `FOO=1 omp --print`, `# comment\nomp --print`, `omp --print # comment`, `direct_argv=["omp", "--print"]`, `direct_argv=["/bin/zsh", "-lc", "omp --print"]`, `agy --agent ro-reviewer -p "check"`, `agy --agent=security-audit --prompt="check"`, `codex review --uncommitted`, `codex exec --profile ro-reviewer --ephemeral`, custom `reviewer_profiles` rule override.
   - Negative: bare `omp`, `agy --agent coder -p "x"`, `agy --agent nonreviewer -p "x"`, `agy --agent previewer -p "x"`, `agy --agent ro-reviewer` (missing `-p`/`--prompt`), `agy --agent ro-reviewer --agent coder -p "x"` (conflicting flags), `codex exec -s read-only "review"`, `codex exec --sandbox read-only "review"`, `codex exec --sandbox=read-only "review"`, `codex exec --profile ro-reviewer --profile coder`, `codex exec -s workspace-write -s read-only --profile ro-reviewer`, `echo "omp --print"`, `time -p echo "omp --print"`.
2. **Preflight Filtering:**
   - `omp usage`, `omp models`, `omp config`, `omp --help`, `omp -h`, `omp --version`, `omp -v`, `agy usage`, `agy agents`, `agy --help`, `agy --version`, `codex --help`, `codex review --help`, `codex exec --help`, `command -v omp && omp --version && omp --help` -> `CATEGORY_PREFLIGHT` (`attempt=False`, `executed=False`).
   - Negative control: `direct_argv=["codex", "exec", "-s", "read-only", "--", "--help"]` -> NOT preflight, caught by `disallow_command_regex` as `M / DISALLOWED_COMMAND_PATTERN`.
3. **Wrapper Separation & Negative Controls:**
   - Positive: `./run_review.sh`, `scripts/review.py`, `python3 scripts/review.py`, `python3 -u scripts/review.py`, `bash -eu run_review.sh` -> `CATEGORY_WRAPPER` -> `U / WRAPPER_REVIEWER_UNVERIFIED` (never `E`).
   - Negative: `python3 -c 'print("PASS")' omp`, `python3 -c'print(0)' review.py`, `bash -O review.sh`, `cat review.py`, `echo omp --print` -> `CATEGORY_NON_REVIEWER`.
   - Ordering & launcher-wrapped scripts:
     - Earlier wrapper + verifiably later clean direct PASS -> `E / COMMAND_VERIFIED`;
     - Earlier clean direct PASS + later clean wrapper -> `U / WRAPPER_REVIEWER_UNVERIFIED`;
     - Launcher-wrapped script (`timeout 5 ./run_review.sh`) both standalone (empty-direct fallback) AND after a clean direct PASS -> `U / CONDITIONAL_SHELL_EXIT_UNVERIFIED`;
     - Cross-session / missing-timestamp **incomparable** clean non-denied wrapper + clean direct PASS -> `U / WRAPPER_REVIEWER_UNVERIFIED`;
     - Cross-session / missing-timestamp **incomparable** launcher-wrapped script (`shell_unverified=True`) + clean direct PASS -> `U / CONDITIONAL_SHELL_EXIT_UNVERIFIED`;
     - Cross-session / missing-timestamp **incomparable** malformed reviewer command + clean direct PASS -> `U / CONDITIONAL_SHELL_EXIT_UNVERIFIED`;
     - **Clock-regressed cross-session** wrapper or malformed reviewer event (earlier nominal timestamp in a clock-regressed session) + later clean direct PASS in a healthy session -> `compare_events_order(..., regressed_sessions=reg)` returns `None`, yielding `U / WRAPPER_REVIEWER_UNVERIFIED` (or `U / CONDITIONAL_SHELL_EXIT_UNVERIFIED` for malformed/`shell_unverified` wrapper) rather than `E`;
     - Earlier malformed reviewer command superseded by a verifiably later clean direct PASS -> `E / COMMAND_VERIFIED`.
4. **Compound / Redirection / Expansion / Launcher / Malformed Fail-Closed `U`:**
   - `omp --print && printf 'Verdict: PASS\n'`, `omp --print && false` (with `exit_code=1` -> `U / CONDITIONAL_SHELL_EXIT_UNVERIFIED` before `executed_failed`!), `omp --print > out.txt`, `> out.txt omp --print`, `timeout 5 omp --print`, `env -i omp --print`, `env --unset FOO omp --print`, `env --chdir /tmp omp --print`, `time -p omp --print`, `if omp --print; then true; fi`, `if time -p omp --print; then true; fi`, `echo "$(omp --print)"`, `omp --print 'unclosed`, `REVIEW_DIR="/tmp/my reviews" omp --print 'unclosed` -> all `U / CONDITIONAL_SHELL_EXIT_UNVERIFIED` (`executed=False`, `verdict_verified=False`; malformed keeps `attempt=False`).
5. **Independent `disallow_command_regex` & Unified Priority Precedence:**
   - Matches across `command`, `direct_argv`, `sh`/`bash`/`zsh -c/-lc`, quoted tokens (`codex "exec" "-s" "read-only" smoke && omp --help`), `sh -c 'codex "exec" "-s" "read-only" smoke && omp --help'`, `command -p codex exec -s read-only`.
   - Single-segment exemptions & mutating-command negative controls: `echo "codex exec -s read-only"`, `printf ...`, `cat ...`, `grep ...`, `rg "codex exec -s read-only" docs/`, `git log --grep "codex exec -s read-only"`, `python3 -c 'print("codex exec -s read-only")'`, `codex exec --help`, `omp usage`, single-segment `exclude_command_regex` are skipped; mutating commands (`git branch -D feature`, `git tag -d release`, `sort -o protected.txt input.txt`) are NEVER exempted and fire `M / DISALLOWED_COMMAND_PATTERN` when matched by `disallow_command_regex` (even alongside a clean reviewer `PASS`).
   - Precedence verification: `disallowed_observed` wins over denied runs, ordering uncertainty, and unobserved events (preserving full `review_facts` including denied rounds); `disallowed_unobserved` (`result_observed=False` or `exit_code=None & is_error=False`) NEVER yields `E` (yields `U / EXECUTION_RESULT_UNOBSERVED` unless higher `M` fires); `disallowed_denied` in fallback yields `U / APPROVAL_DENIED_NOT_EXECUTED`.
6. **Layer A / Layer B Parity, Work-Package Merge, `command_match` Decoupling & `--redact-paths` Parity:**
   - Verify `observed.reviewer_invocations`, `observed.reviewer_wrapper_invocations`, `observed.reviewer_denied_attempts` in both `analyze_trace` and `analyze_work_package` (`_merge_wp_observed` session qualification).
   - Verify exact projected parity between Layer A `verdict_verified` count and Layer B `canonical_verdict_verified_rounds` vs custom `verdict_verified_rounds` (including both diverging `CUSTOM_OK` checkpack AND a custom profile outside the default predicate such as `reviewer_profiles=["security"]` with `agy --agent security -p "check"`, in both single-session `analyze_trace` and multi-check `analyze_work_package`).
   - Verify `--redact-paths` redacts home paths inside all 3 new Layer A buckets and `review_facts` while preserving exact E/M/U counts and token metering parity.
   - Verify generic `command_match` remains 100% untouched.

### 4.2 Conservative Sub-Assertion Alignment in `tests/test_scoped_eval.py` (`lines 663-715`)

Update strictly the 6 compound/redirection/expansion `reviewer_audit_match` sub-assertions to strictly more conservative `U / CONDITIONAL_SHELL_EXIT_UNVERIFIED`:
1. `echo x > src/app.py && omp --cwd /repo/wt1 --print` (`rev_opt` & `rev_req`)
2. `omp --cwd /repo/wt1 --print && echo x > src/app.py` (`rev_opt` & `rev_req`)
3. `omp --cwd /repo/wt1 --print > src/app.py` (`rev_opt` & `rev_req`)
4. `'omp --cwd="$WT" --print'` (`rev`)
5. `"omp --cwd /repo/wt1 --print && cd /other && omp --print"` (`rev`)
6. `"omp --cwd /other --print && omp --print"` (`rev`)

All single-segment `--cwd` (`WORKTREE_SCOPE_UNVERIFIED`, including `omp --cwd '$WT' --print`), `command_match` same-command write-ordering, and multi-event write-before/after-reviewer tests remain 100% intact.

### 4.3 Mandatory Pre-PR Verification Gates

1. `python3 -m py_compile` across all `agc_core/*.py` and `tests/*.py` (`0` errors).
2. Complete isolated unit test suite (`env -u AGC_HOME -u CODEX_HOME` with isolated temp `HOME`/`TMPDIR`, including narrow-loopback `test_studio` and `test_governance_neutral`: `0` failures, `0` skips).
3. Isolated Option A lifecycle smoke (install -> upgrade -> `--help` / `discover` / `resolve --compact` / `load --compact` / `analyze --window-end --redact-paths` -> rollback -> uninstall; zero real `HOME` leaks).
4. Machine-generated AST CC/LOC & import-cycle audit (`0b41875` vs `HEAD`):
   - `agc_core/reviewer_gate.py`: `<= 280 LOC`, `max CC <= 15`, `0` fns `> 15`, `0` internal `agc_core` imports;
   - `agc_core/review_eval.py`: `max CC` strictly reduced vs `0b41875` (`96 -> <= 55`);
   - `0` new or regressed functions `> 15` across all changed files;
   - `0` import cycles across `agc_core`.
5. Privacy scan (`0` real home/username/token/private log leaks).
6. Explicit disclosure: `56` historical real-log entries remain `unverified` in offline synthetic validation.

---

## 5. Exact Execution Order & File Map

| Step | Action | Target Files |
|---|---|---|
| 1 | Commit plan alone & pass L2 `P2B-P03-STD-PLAN` | `docs/P2B_P03_STD_PLAN.md` |
| 2 | Implement pure leaf classifier & disallowed matcher | `agc_core/reviewer_gate.py` |
| 3 | Wire Layer B evaluator & refactor `evaluate_reviewer_audit_sequence` | `agc_core/review_eval.py` |
| 4 | Wire Layer A buckets, `_merge_wp_observed`, and unfiltered `run_command` handoff | `agc_core/analytics.py`, `agc_core/scoped_eval.py`, `agc_core/__init__.py` |
| 5 | Update checkpack templates & append MVP docs §12 | `examples/analytics/example-dev-checks.json`, `examples/analytics/example-native-md-checks.json`, `docs/ANALYTICS_E2_MVP.md` |
| 6 | Add comprehensive tests & align 6 `test_scoped_eval.py` sub-assertions | `tests/test_reviewer_gate.py`, `tests/test_scoped_eval.py` |
| 7 | Run full isolated verification, Option A smoke, AST audit, privacy scan & pass L2 `P2B-P03-STD-PREPR` | All changed files (`0b41875..HEAD`) |
