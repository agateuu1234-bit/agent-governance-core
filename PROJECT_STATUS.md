# Project Status — Agent Governance Core (AGC)

- **Last Updated:** 2026-12-12
- **Current Phase:** `Track C: AGC Studio GUI MVP` (`WP-TC-01` on `feat/track-c-agc-studio-gui`, synced with `main` @ `f50af98a2ac5276e78f955d45dc483e12de163a4`)
- **Repository:** `agateuu1234-bit/agent-governance-core` (Public, `Apache-2.0`)
- **Active Branch:** `feat/track-c-agc-studio-gui`
- **PR / Review State:** Open PR: `#4` (`feat/track-c-agc-studio-gui` -> `main`) | **`WP-03` (Preserved):** `8/8` (`BLOCKED_AT_EXTENDED_CAP_8_OF_8`, `Last independent verdict: CHANGES_REQUIRED`, zero Round 9 / zero budget reset) | **`EXP-MIN-01`:** `PASS` (`1/6`) | **`EXP-MIN-02`:** `PASS` (`1/6`) | **`V01-PLAN`:** `PASS` (`1/6`) | **`V01-PREPR`:** `PASS` (`1/6`, PR #1) | **`TB-PLAN`:** `PASS` (`2/6`) | **`TB-PREPR`:** `PASS` (`4/6`, PR #2) | **`Phase I Semantics` (`PR #3`):** `L2 PASS` (`1/6`) | **`Minimal Entry Wrapper` (`PR #5`):** `L2 PASS` (`2/6`) | **`Docs Fix` (`PR #6`):** `L2 PASS` (`1/6`) | **`TC-PLAN` (`L2`, `WP-TC-01`):** `PASS` (`2/6`, `opencode-go/glm-5.3`, `0` Critical / `0` Major / `0` Minor) | **`TC-PREPR` (`budget: 3/6 used -> pending Round 4/6`):** R1 `PASS` (`0C/0M/3m`), R2 `PASS` (`0C/0M/0m`), R3 `REVISE` (`0C/1M/3m`), R4 pending on R3 closure commit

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
| **Phase I Semantics** | **On-Demand Loading & Recovery Precedence** | `DONE (MERGED PR #3 @ d8c5ee2)` | `L2 PASS` (`1/6`); aligned `skills/agc-integration/SKILL.md` with global `GEMINI.md` / `AGENTS.md`, upgraded live locked release to `v0.2.1-d8c5ee2`. |
| **Native Entry Wrapper & Docs** | **Default CLI Wrapper & Direct `stable current` Docs** | `DONE (MERGED PR #5 @ 9c97910, PR #6 @ f50af98)` | Added `examples/integrations/agc-wrapper.py` (`v0.2.2-9c97910`), documented `agy 1.5.29` symlink boundary & direct `~/.local/share/agc/current/skills/agc-integration/SKILL.md` path (paired with `Prj_Review` PR #18). |
| **WP-TC-01** | **Track C — AGC Studio GUI MVP** | `CLOSURE_READY_FOR_R4` (`feat/track-c-agc-studio-gui`, PR #4) | `W2 — Standard`; `TC-PLAN` `PASS` (`2/6`); `TC-PREPR` R1 `PASS`, R2 `PASS`, R3 `REVISE` (`0C/1M/3m` -> closed with `SIGHUP` mutation drain, strict `null` bool check, doc & test attribution fixes); synced with `origin/main` (`f50af98`), zero `agc_core/` or wrapper edits (`$0.00` cash). Pending `TC-PREPR` R4/6 & PR #4 squash-merge. |

---

## 2. Verified Local Environment & Reuse Baseline

- `agy`: `1.5.29` (verified in `EXP-MIN-01`/`EXP-MIN-02`), `omp`: `omp/19.1.1`, `codex`: `codex-cli 0.171.0`, `git`: `2.54.0`, `python3`: `3.14.7`.
- **Runtime dependencies added:** `0` (Python `>= 3.11` stdlib only; HTTP GUI uses `http.server.ThreadingHTTPServer` + static HTML/CSS/JS; `setuptools` metadata includes `agc-studio` script and static package data).
- **Incremental cash budget:** `$0.00` spent / `$0.00` cap.
- **Live governance configs (`~/.gemini/config/`, `~/.omp/`, `~/.codex/`, protected central skills):** `0` modifications.

---

## 3. Blockers, Limits & Next Action

- **Preserved Historical Block (`WP-03`):** `BLOCKED_AT_EXTENDED_CAP_8_OF_8` (`8/8`, `CHANGES_REQUIRED`); never reset or re-reviewed. Original Phase 4 (`P01`–`P09`) & Phase 5 remain `HOLD`.
- **Known Scope Limits:**
  - High-token 256k LLM auto-compaction remains `UNVERIFIED` (native compaction detection remains best-effort LLM-followed behavior).
  - Natural-language rule triggering and Markdown precedence remain LLM-followed behaviors, not OS-enforced controls (`IS_AUTHORIZATION_OR_PASS: false`).
  - POSIX `fcntl.flock` write locking is verified on macOS/Linux; full Windows locking support is NOT claimed.
  - `Discover` wraps `agc_core.skills_manager.search_skills` on explicit GitHub/Git/local sources (not a global internet index); visual workflow/policy editing is deferred post-MVP.
  - Untested harnesses (`Claude Code`, `OpenCode`, `Kimi Code`) are not claimed as supported; `Codex` is documented strictly as a Phase-2-bounded reference integration.
  - Current-environment agent verification status defaults fail-closed to `deployed` (`no_current_evidence`) unless matching `agent_verification_records` are recorded in `INSTALL_MANIFEST.json`; historical `T5` verified `agc load --state` recovery while leaving a post-recovery `workflow-routing/SKILL.md` read gap.
- **Current Action (`WP-V031-01` — `v0.3.1` Correctness & Hardening Closure):**
  - Branch: `fix/agc-v031-hardening` (`W2 — Standard`; `V031-PLAN` L2 `PASS` 2/6; `V031-PREPR` L3 Flagship gate active).
  - Closed 7 targeted hardening items (`docs/V0_3_1_HARDENING_PLAN.md`) and simplified release closure (`DECISION_LOG.md` `D-016`): inspect-to-install commit/SHA-256 binding, fail-closed agent diagnostics + `PI_CODING_AGENT_DIR` + `T5` gap note, filter-free read-only Git diagnostics (`ls-files -s`, `cat-file`, `difflib`), `MAX_READ_BYTES + 1` bounded previews + strict catalog type validation, strict cookie/token Origin precedence, simplified maintenance-window `agc-release.py` (`activate`/`rollback`), single-source `0.3.1` version (`agc_core/version.py`), and `_run_git` `Popen` cancellation on shutdown drain timeout with best-effort non-blocking stderr telemetry and safe `.undo-*` preservation. Long-term `Agent-neutral & Governance-neutral` direction recorded in `D-017` (not implemented in `v0.3.1`).
