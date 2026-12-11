# Project Status — Agent Governance Core (AGC)

- **Last Updated:** 2026-12-12
- **Current Phase:** `Track C: AGC Studio GUI MVP` (`WP-TC-01` on `feat/track-c-agc-studio-gui`, branched cleanly from `main` @ `d8c5ee2fd739a39158d819060d46a778e80df08c`)
- **Repository:** `agateuu1234-bit/agent-governance-core` (Public, `Apache-2.0`)
- **Active Branch:** `feat/track-c-agc-studio-gui`
- **PR / Review State:** Open PRs: `0` (Track C candidate PR pending `TC-PREPR`) | **`WP-03` (Preserved):** `8/8` (`BLOCKED_AT_EXTENDED_CAP_8_OF_8`, `Last independent verdict: CHANGES_REQUIRED`, zero Round 9 / zero budget reset) | **`EXP-MIN-01`:** `PASS` (`1/6`) | **`EXP-MIN-02`:** `PASS` (`1/6`) | **`V01-PLAN`:** `PASS` (`1/6`) | **`V01-PREPR`:** `PASS` (`1/6`, PR #1) | **`TB-PLAN`:** `PASS` (`2/6`) | **`TB-PREPR`:** `PASS` (`4/6`, PR #2) | **`Phase I Semantics` (`PR #3`):** `L2 PASS` (`1/6`) | **`TC-PLAN` (`L2`, `WP-TC-01`):** `PASS` (`2/6`, `opencode-go/glm-5.3`, `0` Critical / `0` Major / `0` Minor) | **`TC-PREPR`:** Pending independent review (`budget: 0/6`)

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
| **WP-V01** | **AGC Core v0.1 — Lightweight Governance Resolver** | `DONE (MERGED PR #1 @ 6e83139)` | Grounded in `EXP-MIN-01`/`EXP-MIN-02` (independent of frozen `WP-03`). `V01-PLAN` `PASS` (`1/6`), `V01-PREPR` `PASS` (`1/6`), squash-merged via PR #1, installed locally at locked `v0.1-6e83139` (unchanged during Track B). |
| **WP-TB-01** | **Track B — Central Skills Lifecycle Management** | `DONE (MERGED PR #2 @ e51fa49)` | `TB-PLAN` `PASS` (`2/6`), `TB-PREPR` `PASS` (`4/6`), squash-merged PR #2 (`e51fa49`), deployed at `v0.2-e51fa49`. |
| **Phase I Semantics** | **On-Demand Loading & Recovery Precedence** | `DONE (MERGED PR #3 @ d8c5ee2)` | `L2 PASS` (`1/6`); aligned `skills/agc-integration/SKILL.md` with global `GEMINI.md` / `AGENTS.md`, upgraded live locked release to `v0.2.1-d8c5ee2` (unchanged during Track C). |
| **WP-TC-01** | **Track C — AGC Studio GUI MVP** | `IMPLEMENTED_VERIFIED` (`feat/track-c-agc-studio-gui`) | `W2 — Standard`; `TC-PLAN` `PASS` (`2/6`); `20/20` unit & bidirectional Studio acceptance tests + 7-view headless Chrome visual verification PASS + zero `agc_core/` edits (`$0.00` cash, live configs untouched). Pending `TC-PREPR` & candidate PR. |

---

## 2. Verified Local Environment & Reuse Baseline

- `agy`: `1.5.29` (verified in `EXP-MIN-01`/`EXP-MIN-02`), `omp`: `omp/19.1.1`, `codex`: `codex-cli 0.171.0`, `git`: `2.54.0`, `python3`: `3.14.7`.
- **Runtime dependencies added:** `0` (Python `>= 3.11` stdlib only; HTTP GUI uses `http.server.ThreadingHTTPServer` + static HTML/CSS/JS; `setuptools` metadata includes `agc-studio` script and static package data).
- **Incremental cash budget:** `$0.00` spent / `$0.00` cap.
- **Live governance configs (`~/.gemini/config/`, `~/.omp/`, `~/.codex/`, `~/.local/share/agc/v0.2.1-d8c5ee2`):** `0` modifications during Track C.

---

## 3. Blockers, Limits & Next Action

- **Preserved Historical Block (`WP-03`):** `BLOCKED_AT_EXTENDED_CAP_8_OF_8` (`8/8`, `CHANGES_REQUIRED`); never reset or re-reviewed. Original Phase 4 (`P01`–`P09`) & Phase 5 remain `HOLD`.
- **Known Scope Limits:**
  - High-token 256k LLM auto-compaction remains `UNVERIFIED` (native compaction detection remains best-effort LLM-followed behavior).
  - Natural-language rule triggering and Markdown precedence remain LLM-followed behaviors, not OS-enforced controls (`IS_AUTHORIZATION_OR_PASS: false`).
  - POSIX `fcntl.flock` write locking is verified on macOS/Linux; full Windows locking support is NOT claimed.
  - `Discover` wraps `agc_core.skills_manager.search_skills` on explicit GitHub/Git/local sources (not a global internet index); visual workflow/policy editing is deferred post-MVP.
  - Untested harnesses (`Claude Code`, `OpenCode`, `Kimi Code`) are not claimed as supported; `Codex` is documented strictly as a Phase-2-bounded reference integration.
- **Current Action:** Complete `TC-PREPR` independent `L2` review on `feat/track-c-agc-studio-gui` and open candidate PR against `main` (**do NOT** merge `main`, tag/release, or upgrade live `v0.2.1-d8c5ee2`).
