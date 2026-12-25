# Orca / T3 Code Governance-Orchestration Coexistence Verification (`WP-COEXIST-VERIFY`)

- **Date:** 2026-12-25
- **Work Package:** `WP-COEXIST-VERIFY` (`docs/TRACK_D0_ARCHITECTURE_AND_REUSE.md` §11.4 Future Verification Track)
- **Branch:** `feat/wp-coexist-verify`
- **Base Commit:** `b4fd3d32ad6e22fdac199db8dcbab266181a70c6` (`origin/main`)
- **Production Code Changes:** **None** (`0` edits under `agc_core/`, `agc_studio/`, `examples/`, or existing `tests/test_*.py`)
- **Added Artifacts:**
  1. `tests/test_coexistence_modes.py` (6 isolated end-to-end tests)
  2. `docs/COEXISTENCE_VERIFICATION.md` (this report)

---

## 1. Purpose & Coexistence Contract

Per `ROADMAP.md` and `docs/TRACK_D0_ARCHITECTURE_AND_REUSE.md` §11.4, AGC MUST remain a **passive, governance-neutral core** and empirically verify coexistence with external execution orchestrators (`Orca`, `T3 Code`, Superpowers orchestrators) **before** considering any hard workflow engine or orchestrator-specific module.

The target coexistence contract rests on three rules:
1. **Single Lifecycle Progression Owner:** Each work package declares one owner (`AGC Workflow-Led`, `External Workflow-Led`, or `skills_only`) so two state machines never advance the same lifecycle independently.
2. **Non-Overridable Governance Invariants:** External orchestrators MUST NOT bypass `non_overridable` gates, treat task completion as Independent Review `PASS`, or reset cumulative `Review Budget`.
3. **Fail-Closed Scope & Handoff Isolation:** Concurrent worktrees isolate snapshots (`--task-id`, `--workspace`), trace analyses (`--project-root`), and cross-harness handoffs (`--harness`) with explicit drift detection (`DRIFTED`, exit `3`).

---

## 2. Empirical Verification Matrix (`tests/test_coexistence_modes.py`)

All tests run exclusively inside isolated `tempfile` directories and real `git worktree add` sandboxes (with `HOME`, `TMPDIR`, and harness env vars isolated from host configs).

| Pillar | Test Method | Exercised Interfaces | Verified Behavior (Deterministic / Offline) |
|---|---|---|---|
| **Mode 1 — `AGC Workflow-Led`** | `test_01_mode1_agc_workflow_led_and_non_overridable_gates` | `save_structured_workflow`, `load_workflow_flowchart`, `validate_workflow_graph`, `agc workflow validate`, `agc resolve --compact --save`, `agc load --state --compact` | Bounded `review_gate` (`max_rounds: 8`, `non_overridable: true`, `exit_condition: "PASS or 8 rounds"`) validates `VALID` with `0` errors. Dropping the gate, clearing `non_overridable` against a baseline, or adding a bypass edge to normal `end` all fail `NON_OVERRIDABLE_CONFLICT`. Compact single-line `resolve` -> `load` succeeds (`exit 0`, `LOADED`, `is_authorization_or_pass: false`) across `antigravity`, `codex`, and `omp`. |
| **Mode 2 — `External Workflow-Led` (Discovery, Adapters, Precedence Guard & Import Checks)** | `test_02_mode2_external_workflow_led_adapters_and_passive_discover` | `agc discover`, `locate_adapter`, `deploy_adapter`, `verify_adapter`, `restore_adapter`, `check_external_workflow_import`, `agc resolve` (`fail_closed: false`) | Passive `discover` returns matching skills without starting a workflow engine. All 4 adapters (`antigravity`, `codex`, `omp`, `claude`) preserve unmanaged prose outside `<!-- AGC:BEGIN -->` / `<!-- AGC:END -->`, leave native config/permission files (`~/.gemini/antigravity-cli/settings.json`, `~/.codex/config.toml`, `~/.omp/agent/agent.yml`, `~/.claude/settings.json`) byte-for-byte unchanged (SHA-256 verified before/after deploy & restore), distinguish unrecorded `configured`/`unverified` from recorded `wiring_verified` (`verification_level: static_wiring`, `verification_state: unverified`, `live_execution_verified: false`), and restore exact pre-deploy bytes. Sibling Codex `AGENTS.override.md` shadowing `AGENTS.md` triggers blocking `NATIVE_OVERRIDE_SHADOWS_ENTRY` in `locate_adapter` and blocks `deploy_adapter`. Setting `fail_closed: false` in `agc-profile/v1` fails `BLOCKED` (`INVALID_PROFILE`). Importing an external review workflow lacking a `non_overridable` gate emits `MISSING_NON_OVERRIDABLE_GATE_WARNING`. |
| **Mode 2 — `External Workflow-Led` (Offline Audit, Revision Binding & Sidecar Exclusion)** | `test_03_mode2_external_orchestrator_offline_audit_and_budget_invariants` | `agc analyze --work-package --checks --review-record --target-revision` | (a) Completed external worker trace with passing `pytest` and **no** independent reviewer evaluates `manifest_read_before_reviewer` to `M` (external completion != Review `PASS`). (b) Multi-session trace + V2.1+ 5-line Markdown review ledger evaluates tests and review to `E`, `revision_status: matched`, and satisfies `E + M + U == A`. (b2) Mismatched `--target-revision` downgrades declared review record to `U` (`REVISION_DIFFERS_NEEDS_ASSESSMENT`). (b3) Guardian/auto-review sidecar subagent trace (`source.subagent.other = "guardian"`) is placed in `excluded_sidecar_sessions` and cannot grant `E` PASS credit. (c) Read-only trace marks write-gated checks `NA` (excluded from `A`). (d) Incomplete trace marks write-gated checks conservatively `AU`/`U` with `E == 0`. **Note:** `agc_core` parses declared review-ledger records for `outcome` and `revision_status` only; it does **not** return or enforce parsed round/invocation counters across retries (see §5). |
| **Mode 3 — `skills_only`** | `test_04_mode3_skills_only_zero_workflow_coupling` | `agc discover`, `agc resolve --save`, `agc load --state` (`agc-profile/v1`, `mode: "skills_only"`) | Resolves and reloads cleanly with `classification: null`, `routes: []`, `workflows: []`, and integrity-hashed `selected_skills` (`exit 0`, `LOADED`, `integrity_ok: true`) with zero workflow coupling. |
| **Parallel Git Worktrees & Scope Isolation** | `test_05_parallel_git_worktrees_and_multi_worker_scope_isolation` | Real `git worktree add` (`wt-a`, `wt-b`), `agc resolve --save`, `agc load`, `agc analyze --project-root` (sequential CLI calls over overlapping-timestamp traces) | Per-worktree snapshots load cleanly with matching `--task-id` and `--workspace`, and fail closed (`exit 1`, `BLOCKED`) on cross-worktree/cross-task loads (`WORKSPACE_MISMATCH`, `TASK_MISMATCH`). In offline trace analysis: (1) a disjoint incomplete structured-write-only `wt-b` session is exempted (`exempted_incomplete_sessions`) while `wt-a` stays `E`/`E`; (2) bundling a **completed** failing `wt-b` session into a `wt-a` call still scopes `scoped_last_write.path` strictly to `--project-root`, while conservatively surfacing the later failing `pytest` command as `M` (`COMMAND_EXECUTION_FAILED`); (3) separate per-worktree invocations isolate verdicts completely (`wt-a` `E`/`E`, `wt-b` `M`/`M`); (4) even when bundled with `trace_a`, `wt-b` does NOT inherit `wt-a`'s `E` for either `tests_pass_after_final_edit` (non-`E`) or `manifest_read_before_reviewer` (`U` / `PRE_READ_SCOPE_UNVERIFIED`). |
| **Cross-Agent Handoff & Drift Detection** | `test_06_cross_agent_handoff_compat_incompat_and_drift` | `agc resolve --save`, `agc load --state --harness`, `validate_workflow_graph(..., expected_harness=...)` | Worker A (`antigravity`) -> Worker B (`codex`) and Worker C (`omp`) handoff succeeds (`exit 0`, `LOADED`, `harness_changed: true`, `harness_compatibility_reverified: true`) for compatible skills. Modifying `RULES.md` or `SKILL.md` after snapshot save triggers `DRIFTED` (`exit 3`, `governance_current: false` / `integrity_ok: false`). An `agy`-only skill fails closed on handoff to `codex`/`omp` (`exit 1`, `BLOCKED`, `INCOMPATIBLE_HARNESS`), and `validate_workflow_graph(..., expected_harness="codex")` flags `CAPABILITY_MISMATCH`. |

### Key Empirical Findings for External Orchestrators

- **Per-Work-Package Trace Bundling Rule:** `agc_core.scoped_eval` scopes file writes strictly to `--project-root` and exempts disjoint incomplete sessions containing only structured file changes (no arbitrary shell commands). When **multiple completed sessions from unrelated worktrees** are passed into the same `agc analyze --work-package` invocation, later failing shell commands are evaluated conservatively (`COMMAND_EXECUTION_FAILED`) rather than silently ignored, and cross-worktree pre-reads degrade to `PRE_READ_SCOPE_UNVERIFIED`. External orchestrators (`Orca`, `T3 Code`) should pass only the target work package's own session traces per `agc analyze --work-package <WP>` call.
- **Static Wiring vs. Live Execution:** Recording `verification_level="static_wiring"` in `verify_adapter` transitions `status` to `"wiring_verified"` while keeping `verification_state: "unverified"` and `live_execution_verified: false` — preventing false claims of live end-to-end runtime verification.

---

## 3. Verification Evidence

Isolated full-suite command executed on `feat/wp-coexist-verify`:

```sh
ISOTMP=$(mktemp -d /tmp/agc-iso-XXXXXX) && \
env -u AGC_HOME -u CODEX_HOME -u OMP_AGENT_DIR -u OMP_HOME -u CLAUDE_CONFIG_DIR \
  HOME="$ISOTMP" TMPDIR="$ISOTMP" \
  python3 -m unittest discover -s tests -q
```

- **Result:** `Ran 174 tests in 20.520s — OK` (`0` failures, `0` errors, `0` skips).
- **Sandbox Note:** An earlier sandboxed run executed all 162 non-socket tests (including all 6 tests in `tests/test_coexistence_modes.py`) cleanly; the 12 errors in that sandboxed run were pre-existing loopback HTTP `127.0.0.1` bind tests (`PermissionError: [Errno 1] Operation not permitted` inside the terminal sandbox). Re-running the identical isolated command outside the socket restriction passed `174/174` tests (`OK`).

---

## 4. Architectural Conclusion

Within `agc_core`'s **passive, offline, governance-neutral boundary** (`b4fd3d32ad6e22fdac199db8dcbab266181a70c6`), the existing CLI, `agc-catalog/v2` + `agc-profile/v1`, structured workflow validation, 4-harness config adapters, scoped offline analytics, and fail-closed snapshot/handoff checks satisfy the deterministic coexistence mechanisms tested in §2 with **zero production code changes**.

Accordingly, AGC does **not** need a hard workflow engine, task scheduler, or `Orca` / `T3 Code` plugin module inside `agc_core`. However, runtime guarantees owned by external orchestrators and real native harnesses remain **explicitly `unverified`** below and must not be claimed closed by synthetic unit tests alone.

---

## 5. Honest `unverified` Disclosures (Passive Core Boundary)

The following `TRACK_D0 §11.4` / `ROADMAP.md` items are **`unverified`** by this isolated synthetic verification suite and are not claimed as passing:
1. **Runtime non-resetting `Review Budget` enforcement:** `assess_work_package_review_records()` parses declared V2.1+ ledger records for `outcome` and `revision_status` (downgrading mismatched revisions to `U`), but does **not** return, persist, or enforce parsed round/invocation counts across external retries.
2. **External orchestrator runtime gate blocking:** While `agc_core` rejects `fail_closed: false` (`INVALID_PROFILE`), flags workflow gate removals/bypasses (`NON_OVERRIDABLE_CONFLICT`), and warns on external workflow imports missing `non_overridable` gates (`MISSING_NON_OVERRIDABLE_GATE_WARNING`), halting a live external orchestrator's own scheduler (`Orca` / `T3 Code`) on irreconcilable mandatory-gate conflicts is not exercised here.
3. **Live subagent context inheritance:** Passive `agc_core` checks snapshot scope (`TASK_MISMATCH` / `WORKSPACE_MISMATCH`) and excludes guardian/auto-review sidecar traces (`excluded_sidecar_sessions`), but does **not** enforce live subagent inheritance of parent authorization, role, active stage, or existing gate outcomes inside an external orchestrator.
4. **Live native harness rule loading (`agy`, `codex`, `omp`, `claude`):** `test_02` uses fake CLI binaries to verify static wiring, unmanaged-text preservation, native config byte invariance, and static `AGENTS.override.md` shadowing detection (`NATIVE_OVERRIDE_SHADOWS_ENTRY`); it does **not** invoke real native harness CLIs to verify live rule loading/precedence at runtime.
5. **Concurrent multi-process execution locking:** `test_05` verifies per-worktree trace scoping using overlapping-timestamp traces passed to sequential CLI calls, not concurrent multi-process `agc analyze` / `agc resolve` contention.
6. **Live external hosts & platforms:** Live T3 Code desktop GUI, live multi-host remote Orca daemon, live stochastic LLM adherence under production prompts, and Windows native file locking remain `unverified`.
