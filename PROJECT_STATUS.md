# Project Status — Agent Governance Core (AGC)

- **Last Updated:** 2026-12-11
- **Current Phase:** `Phase 3 — Simplified 0.3.0 Architecture Revision & Review Closure` (`WP-03`)
- **Repository:** `agateuu1234-bit/agent-governance-core` (Public, `Apache-2.0`)
- **Active Branch:** `phase3/architecture` (branched from `phase2/experiments` @ `613f9ce84ae57120ebad9d08a17326fc4de3d332`)
- **PR / Review State:** Open PRs: `0` | Independent Review Rounds Used: `8/8` (`L2` `openai-codex/gpt-6.2-sol`; Rounds 1–6 `REVISE`; user extended `WP-03` budget to `8`; Round 7 `CHANGES_REQUIRED`; Round 8 `CHANGES_REQUIRED` — **STOPPED at `8/8` cap**)

---

## 1. Work Package Status

| ID | Phase | Status | Notes |
|---|---|---|---|
| **WP-00** | Phase 0 — Initialization | `DONE` | Public GitHub repo created; baselines ingested in isolated scratch; Charter, Requirements Baseline, Baseline Synthesis, Roadmap, Status, and Decision Log pushed on `phase0/init`. |
| **WP-01** | Phase 1 — Prior Art | `DONE` | Evaluated 11 standards/prior-art repos & issues (`E1`/`E2`), audited SPDX compatibility, and captured `E1`/`E2` capability matrix on `phase1/prior-art`. |
| **WP-02** | Phase 2 — Harness Experiments | `DONE` | Executed `P0` + `E01`–`E08` across `agy 1.5.28`, `omp/19.1.1`, `codex-cli 0.171.0`; upgraded `HARNESS_CAPABILITY_MATRIX.md` to `E3`/`E4`, authored `docs/EXPERIMENT_REPORT.md` & `experiments/README.md` (`live_config_unchanged: true`, `$0.00` incremental cash). |
| **WP-03** | Phase 3 — Architecture & Closure | `BLOCKED_AT_EXTENDED_CAP_8_OF_8` | Adopted `Apache-2.0` ([`LICENSE`](LICENSE)); simplified architecture to `0.3.0`; closed R6 `#1`–`#2` and R7 P2 `#5`; Round 8 (`8/8`) returned `CHANGES_REQUIRED` on 4 remaining spec/verifier items + release-doc sync ([`docs/PHASE3_REVIEW_AND_CHECKPOINT.md`](docs/PHASE3_REVIEW_AND_CHECKPOINT.md) §11.1). Stopped cleanly at `8/8` cap; Phase 4 remains gated / not started. |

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

- **Current Blockers:** **`WP-03` `BLOCKED_AT_EXTENDED_CAP_8_OF_8` (`CHANGES_REQUIRED` at Round 8/8):** Remaining items are (1) require coordinator §6.2 pre-dispatch freshness check *before* Mode A handoff in `ARCHITECTURE_DESIGN.md` §5.3 (`Partial`), (2) require complete strictly-typed `gate_review_state` fields and literal `bool` extension in `can_dispatch_review_round` plus explicit single-extension & once-only counting rule in §6.1 (`Open`), (3) reject Python `0`/`1` ints via `is False` / `isinstance(..., bool)` in `validate_work_class_routing` (`Partial`), (4) assert `PINNED_LITERALS["spec_artifact_sha256"]` and strict §4.2 doc-sync requirement in `verify_spec_vector_v03.py` (`Partial`), and (5) minor release/status/`<= 600` core-only/anchor polish (`Partial`).
- **Key Open Risks to Watch:**
  - `antigravity-review-routing` and `edmret/ed-orchestrate` have no `LICENSE` file; keep them strictly as test targets / architectural inspiration and do not copy code.
  - Native harness gaps confirmed in `WP-02`: `agy --mode plan --sandbox` terminates turns cleanly-empty on denied `run_command`; `agy ro-reviewer` rejects relative paths; `codex` still reads `~/.codex/plugins/cache/` under `--ignore-user-config`; NL rule precedence is probabilistic (`E07`).
- **Next Directly Actionable Step:**
  1. **STOP at `8/8` Extended Cap:** Present the `WP-03` `BLOCKED_AT_EXTENDED_CAP_8_OF_8` status, Round 8 findings, and `phase3/architecture` commit to the user for explicit disposition (do not request Round 9 or enter Phase 4).
