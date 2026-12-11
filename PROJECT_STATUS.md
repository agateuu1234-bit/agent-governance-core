# Project Status — Agent Governance Core (AGC)

- **Last Updated:** 2026-12-11
- **Current Phase:** `Contracted Minimal Product v0.1` (`WP-V01` on `feat/agc-core-v0.1`, branched cleanly from `main` @ `14b815f`)
- **Repository:** `agateuu1234-bit/agent-governance-core` (Public, `Apache-2.0`)
- **Active Branch:** `feat/agc-core-v0.1`
- **PR / Review State:** Open PRs: `0` (candidate PR pending push) | **`WP-03` (Preserved):** `8/8` (`BLOCKED_AT_EXTENDED_CAP_8_OF_8`, `Last independent verdict: CHANGES_REQUIRED`, zero Round 9 / zero budget reset) | **`EXP-MIN-01`:** `PASS` (`1/6`) | **`EXP-MIN-02`:** `PASS` (`1/6`) | **`V01-PLAN` (`L2`, `WP-V01`):** `PASS` (`1/6`, `opencode-go/glm-5.3`, `0` Critical / `0` Major / `2` Minor / `3` Suggestions) | **`V01-PREPR` (`L2`, full branch `main..HEAD`):** `PASS` (`1/6`, `opencode-go/glm-5.3`, `0` Critical / `0` Major / `6` Minor / `3` Suggestions)

---

## 1. Work Package Status

| ID | Phase / Track | Status | Notes |
|---|---|---|---|
| **WP-00** | Phase 0 — Initialization | `DONE` (`phase0/init`) | Public repo created; baselines ingested in isolated scratch; Charter, Requirements, Synthesis, Roadmap, Status, and Decision Log archived on `phase0/init`. |
| **WP-01** | Phase 1 — Prior Art | `DONE` (`phase1/prior-art`) | Evaluated 11 OSS repos/standards & SPDX compatibility on `phase1/prior-art` (`docs/PRIOR_ART_RESEARCH.md`). |
| **WP-02** | Phase 2 — Harness Experiments | `DONE` (`phase2/experiments`) | Executed `P0` + `E01`–`E08` across `agy 1.5.28`, `omp/19.1.1`, `codex-cli 0.171.0` (`live_config_unchanged: true`, `$0.00` cash). |
| **WP-03** | Phase 3 — Architecture & Closure | `BLOCKED_AT_EXTENDED_CAP_8_OF_8` (`phase3/architecture` @ `7d921aad`) | `Apache-2.0` adopted; `0.3.0` formal architecture reached `Rounds used: 8/8`, `Last independent verdict: CHANGES_REQUIRED`. Residual findings `R8-P1-01`–`R8-P1-04` were deterministically verified; independent closure unavailable within exhausted budget. Original Phase 4 (`P01`–`P09`) & Phase 5 remain **`HOLD`**. |
| **EXP-MIN-01** | Minimal Integration Experiment | `DONE (PASS)` (`research/minimal-integration` @ `b8fb5f6b`) | Single-agent `agy 1.5.29` closed loop (`X01`–`X05`, `7/7` unit tests, `L2 PASS 1/6` via `opencode-go/glm-5.3`; true 256k LLM compaction `UNVERIFIED`). |
| **EXP-MIN-02** | Real Governance Integration | `DONE (PASS)` (`research/exp-min-02` @ `99a889d4`) | Hardened `agc_exp.py`, real `workflow-routing`/`engineering-quality`/`review-routing`/`resource-routing` routing, auto-persistence/recovery, read-only `omp` Reviewer & worker, `L2 PASS 1/6` via `opencode-go/glm-5.3` (`F1`–`F6` recorded). |
| **WP-V01** | **AGC Core v0.1 — Lightweight Governance Resolver** | `READY_FOR_CANDIDATE_PR` (`feat/agc-core-v0.1`) | Grounded in `EXP-MIN-01`/`EXP-MIN-02` (independent of frozen `WP-03`). `W2 — Standard`; `V01-PLAN` `PASS` (`1/6`); `8/8` deterministic tests + isolated install/rollback + live delta `D01`/`D01b`/`D02`/`D03` verified (`live_config_unchanged: true`, `$0.00` cash); `V01-PREPR` full-branch `L2` review `PASS` (`1/6`); post-review corner-case Minors addressed and re-verified before PR creation. |

---

## 2. Verified Local Environment & Reuse Baseline

- `agy`: `1.5.29` (verified in `EXP-MIN-01`/`EXP-MIN-02`), `omp`: `omp/19.1.1`, `codex`: `codex-cli 0.171.0`, `git`: `2.54.0`, `python3`: `3.14.7`.
- Runtime dependencies added: `0` (Python `>= 3.11` stdlib only; `setuptools` absent locally, so local verification executes `python3 -m agc_core`).
- Incremental cash budget: `$0.00` spent / `$0.00` cap.
- Live governance configs (`~/.gemini/config/`, `~/.omp/`, `~/.codex/`): `0` modifications.

---

## 3. Blockers, Limits & Next Action

- **Preserved Historical Block (`WP-03`):** `BLOCKED_AT_EXTENDED_CAP_8_OF_8` (`8/8`, `CHANGES_REQUIRED`); never reset or re-reviewed. Original Phase 4 (`P01`–`P09`) & Phase 5 remain `HOLD`.
- **Known Scope Limits (v0.1):**
  - High-token 256k LLM auto-compaction remains `UNVERIFIED`.
  - Natural-language rule triggering and Markdown precedence remain LLM-followed behaviors, not OS-enforced controls (`IS_AUTHORIZATION_OR_PASS: false`).
  - Untested harnesses (`Claude Code`, `OpenCode`, `Kimi Code`) are not claimed as supported; `Codex` is documented strictly as a Phase-2-bounded reference integration.
- **Current Action:** Push `feat/agc-core-v0.1` and open a candidate PR against `main` for user decision (**do NOT** merge `main`, create a release, or deploy to live user configs).
