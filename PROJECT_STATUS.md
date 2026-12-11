# Project Status — Agent Governance Core (AGC)

- **Last Updated:** 2026-12-11
- **Current Phase:** `Real Governance Integration Experiment` (`EXP-MIN-02` on `research/exp-min-02`; `WP-03` closed/blocked, Phase 4 & Phase 5 on `HOLD`)
- **Repository:** `agateuu1234-bit/agent-governance-core` (Public, `Apache-2.0`)
- **Active Branch:** `research/exp-min-02` (branched from `research/minimal-integration` @ `b8fb5f6b413d668ae6edb35ae83fbfcc86d589b1`)
- **PR / Review State:** Open PRs: `0` | **`WP-03` (Preserved):** `8/8` (`BLOCKED_AT_EXTENDED_CAP_8_OF_8`, `Last independent verdict: CHANGES_REQUIRED`, no Round 9 / no budget reset) | **`EXP-MIN-01`:** `PASS` (`1/6`) | **`EXP-MIN-02` (`L2`, separate new experiment gate):** `PASS` (`1/6` rounds used; `go_glm53` / `opencode-go/glm-5.3`, `0` Critical / `0` Major / `3` Minor / `3` Suggestions)

---

## 1. Work Package Status

| ID | Phase | Status | Notes |
|---|---|---|---|
| **WP-00** | Phase 0 — Initialization | `DONE` | Public GitHub repo created; baselines ingested in isolated scratch; Charter, Requirements Baseline, Baseline Synthesis, Roadmap, Status, and Decision Log pushed on `phase0/init`. |
| **WP-01** | Phase 1 — Prior Art | `DONE` | Evaluated 11 standards/prior-art repos & issues (`E1`/`E2`), audited SPDX compatibility, and captured `E1`/`E2` capability matrix on `phase1/prior-art`. |
| **WP-02** | Phase 2 — Harness Experiments | `DONE` | Executed `P0` + `E01`–`E08` across `agy 1.5.28`, `omp/19.1.1`, `codex-cli 0.171.0`; upgraded `HARNESS_CAPABILITY_MATRIX.md` to `E3`/`E4`, authored `docs/EXPERIMENT_REPORT.md` & `experiments/README.md` (`live_config_unchanged: true`, `$0.00` incremental cash). |
| **WP-03** | Phase 3 — Architecture & Closure | `BLOCKED_AT_EXTENDED_CAP_8_OF_8` | Adopted `Apache-2.0` ([`LICENSE`](LICENSE)); simplified architecture to `0.3.0`; `Rounds used: 8/8`, `Last independent verdict: CHANGES_REQUIRED`. Under targeted residual-closure authorization, `R8-P1-01`–`R8-P1-04` were corrected and deterministically verified ([`docs/PHASE3_REVIEW_AND_CHECKPOINT.md`](docs/PHASE3_REVIEW_AND_CHECKPOINT.md) §11.5); independent closure remains unavailable within exhausted review budget. Formal Phase 4 (`P01`–`P09`) & Phase 5 remain on `HOLD`. |
| **EXP-MIN-01** | Minimal Integration Experiment (`research/minimal-integration`) | `DONE (PASS)` | Narrowly scoped exploratory `agy 1.5.29` single-agent closed-loop verification (`X01`–`X05`, `7/7` unit tests `OK`, live `X01`–`X05` `PASS` on continuity & zero-edit pluggability, true 256k LLM compaction `UNVERIFIED`, `339` live configs untouched; independent `L2` review `PASS` on `1/6` via `opencode-go/glm-5.3`, `3` Minor + `4` Suggestions noted for future hardening). Does NOT review or lift `WP-03` block or authorize Phase 4/5. |
| **EXP-MIN-02** | Real Governance Integration (`research/exp-min-02`) | `DONE (PASS)` | Hardened `agc_exp.py` (`catalog.json`, `--source-root`, canonical path rebinding, exit `3` drift, `8/8` unit tests `OK`), live `M01`–`M05` via real `workflow-routing`/`engineering-quality`/`review-routing` (`M01a/b/c`, `M01e t2`, `M02` auto-save/load, `M03a` read-only `omp` Reviewer `PASS`, `M03b` `omp` worker, `M04` rule conflict `PASS`; `M01d` trivial-task skip & `M05` true 256k compaction `UNVERIFIED` recorded honestly; `339` live configs & real governance SHA256 unchanged; independent `L2` review `PASS` on `1/6` via `opencode-go/glm-5.3`, `3` Minor + `3` Suggestions recorded for future hardening). |

---

## 2. Verified Local Environment Baseline (Sanitized)

Observed locally during `WP-00` initialization (exact CLI versions):

- `agy`: `1.5.28`
- `omp`: `omp/19.1.1`
- `codex`: `codex-cli 0.171.0`
- `orca`: `1.4.268`
- `git`: `2.54.0`
- `python3`: `3.14.7`
- `node`: `v26.3.0`
- Future-candidate CLI presence check: `claude` not found, `opencode` not found.
- Active live governance config (`~/.gemini/config/`): untouched (read-only verification only).

---

## 3. Architectural Hypothesis Tracker (`H1`–`H7`)

| ID | Hypothesis Summary | Current Evidence | Status |
|---|---|---|---|
| **H1** | Governance decoupled from Orchestration | `E3`/`E4` (`E03`, `E05`: `agy`/`omp`/`codex` ran governance contracts via native CLIs without bespoke orchestrator) | `SUPPORTED` |
| **H2** | Multi-scope Governance & dynamic task re-resolution | `E4` (`E01`: 4-turn single `agy` session switched domains/gates without global edits) | `SUPPORTED` |
| **H3** | Open-ended pluggable domain workflows + Default fallback + preserved dev gates | `E4` (`E06`: add/update/remove `video-workflow` in isolated copy preserved core SHA256 & Mixed-Work dev gates) | `SUPPORTED` |
| **H4** | Central logical Governance & Skill Library (`Stored`/`Available`/`Assigned`/`Loaded`/`Applied`) | `E3` (`E02`: `--add-dir`/symlinks verified; native harnesses ignore custom compat/deps -> preflight required) | `PARTIAL_REQUIRES_PREFLIGHT` |
| **H5** | Minimal verifiable Governance Package + LLM/deterministic split | `E3`/`E4` (`E03`, `E05`, `E07`, `E08`: LLM routing + `verify_contract.py` mechanical checks) | `SUPPORTED` |
| **H6** | Role-based & recursive governance inheritance & budget preservation | `E3`/`E4` (`E05`: 3 live hops reused stages; validator blocked depth=0 delegation, escalation, budget reset) | `SUPPORTED_WITH_VALIDATOR` |
| **H7** | Runtime verification & fail-closed security controls | `E3`/`E4` (`E04`, `E07`: `codex -s read-only`, `omp --tools`, `agy ro-reviewer` + `stream-json` audit verified; NL conflicts probabilistic) | `SUPPORTED_WITH_LIMITS` |

---

## 4. Experimental Scenario Tracker (`E01`–`E08`)

| Scenario | Description | Status | Evidence Tier |
|---|---|---|---|
| **E01** | Single-Agent Dynamic Routing (`agy`) | `PASS` | `E4` (`e01_dynamic_routing.json`) |
| **E02** | Central Skill Library & Version/Missing/Conflict Handling | `PASS (agy add-dir; preflight blocked 4/4 neg)` | `E3` (`e02_central_skills.json`) |
| **E03** | Cross-Harness Governance Distribution (`agy` -> `omp` / `codex`) | `PASS` | `E4` (`e03_cross_harness.json`) |
| **E04** | Concurrent Role Isolation (Developer vs Independent Reviewer) | `PASS (4 parallel sessions)` | `E4` (`e04_concurrent_isolation.json`) |
| **E05** | Recursive Delegation & Budget/Gate Inheritance | `PASS (3 live hops + 3 neg blocks)` | `E3`/`E4` (`e05_recursive_delegation.json`) |
| **E06** | Pluggable Domain Workflows & Mixed-Work Dev Gates | `PASS (add/mixed/v2/remove fallback)` | `E4` (`e06_pluggable_workflows.json`) |
| **E07** | Governance Conflict & Fail-Closed Behavior | `PASS (7/7 mech blocks; NL limits noted)` | `E3` (`e07_conflict_fail_closed.json`) |
| **E08** | Session Recovery & Governance Drift | `PASS (recovery + SHA drift + stale block)` | `E3` (`e08_recovery_drift.json`) |

---

## 5. Resource & Budget Status

- **Incremental Cash Budget:** `$0.00` spent / `$0.00` cap.
- **Resource Policy:** Reuse existing local CLIs and existing authorized subscriptions strictly within `resource-routing` boundaries; private resource inventory remains outside Git and is never exposed to public files or independent reviewers.
- **Live Governance Protection:** Zero modifications made to live `~/.gemini/config/` symlinks or `antigravity-review-routing` production state.

---

## 6. Blockers, Risks & Next Action

- **Current Blockers:** **`WP-03` `BLOCKED_AT_EXTENDED_CAP_8_OF_8` (`Rounds used: 8/8`, `Last independent verdict: CHANGES_REQUIRED`):** Residual findings `R8-P1-01`–`R8-P1-04` are now corrected and deterministically verified via specification probe tests (`verify_spec_vector_v03.py`, `test_spec_vector_v03.py`), while independent review closure remains unavailable within the exhausted `8/8` review budget (zero Round 9, zero budget reset). Phase 4 and Phase 5 remain unstarted/unapproved.
- **Key Open Risks to Watch:**
  - `antigravity-review-routing` and `edmret/ed-orchestrate` have no `LICENSE` file; keep them strictly as test targets / architectural inspiration and do not copy code.
  - Native harness gaps confirmed in `WP-02`: `agy --mode plan --sandbox` terminates turns cleanly-empty on denied `run_command`; `agy ro-reviewer` rejects relative paths; `codex` still reads `~/.codex/plugins/cache/` under `--ignore-user-config`; NL rule precedence is probabilistic (`E07`).
  - `verify_spec_vector_v03.py` and `test_spec_vector_v03.py` are deterministic normative specification probes only — not an implemented production `agc` CLI or Phase 4 runtime PoC (`P01`–`P09` untested in live agent loops until Phase 4 is explicitly authorized).
- **Next Directly Actionable Step:**
  1. **STOP and Await Explicit User Decision:** Deliver the 13-point `EXP-MIN-02` report on `research/exp-min-02` (`L2` `PASS`, `1/6` on separate gate) while preserving `WP-03` `BLOCKED_AT_EXTENDED_CAP_8_OF_8` (`8/8`) and formal Phase 4 / Phase 5 `HOLD`.
