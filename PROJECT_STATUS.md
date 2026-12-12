# Project Status — Agent Governance Core (AGC)

- **Last Updated:** 2026-12-12
- **Current Phase:** `Stable Production v0.3-649cb90` (`WP-TC-01` merged via PR #4 @ `649cb90`; `WP-V031-01` closed on archived backup branch `origin/fix/agc-v031-hardening` as `BLOCKED_AT_EXTENDED_CAP_8_OF_8`; `Track D0` [`WP-D0-01`] `D0-REVIEW` `L2 PASS 1/6` on `docs/track-d0-architecture-research`, stopped awaiting user confirmation)
- **Repository:** `agateuu1234-bit/agent-governance-core` (Public, `Apache-2.0`)
- **Active Branch:** `docs/track-d0-architecture-research` (branched from `main` @ `a1df6ec`; runtime baseline remains `649cb90ddd9debd8b3830a4da665efc4073e10dd`; live installed production remains `v0.3-649cb90`, distinct from pure-docs state sync commits on `main`); preserved unmerged backup branch on `origin`: `fix/agc-v031-hardening` (`7f648e09b7e78dd98449674b8c5fe468fe54e2f8` docs tip / `3fc4ae055e593e68fd39f5d0ee1d498a270f82b5` reviewed code HEAD)
- **PR / Review State:** No open PR authorized for merge | **`WP-03` (Preserved):** `8/8` (`BLOCKED_AT_EXTENDED_CAP_8_OF_8`, `CHANGES_REQUIRED`, zero Round 9) | **`EXP-MIN-01`:** `PASS` (`1/6`) | **`EXP-MIN-02`:** `PASS` (`1/6`) | **`V01-PLAN`:** `PASS` (`1/6`) | **`V01-PREPR`:** `PASS` (`1/6`, PR #1) | **`TB-PLAN`:** `PASS` (`2/6`) | **`TB-PREPR`:** `PASS` (`4/6`, PR #2) | **`Phase I Semantics` (`PR #3`):** `L2 PASS` (`1/6`) | **`Minimal Entry Wrapper` (`PR #5`):** `L2 PASS` (`2/6`) | **`Docs Fix` (`PR #6`):** `L2 PASS` (`1/6`) | **`TC-PLAN` (`L2`, `WP-TC-01`):** `PASS` (`2/6`) | **`TC-PREPR`:** `PASS` (`4/6`, PR #4 merged @ `649cb90`) | **`V031-PLAN` (`L2`):** `PASS` (`2/6`) | **`V031-PREPR` (`L3 Flagship`, `WP-V031-01`):** `8/8` (`BLOCKED_AT_EXTENDED_CAP_8_OF_8`, `CHANGES_REQUIRED`, closed without merge or deployment) | **`DOCS-V031-CLOSURE` (`PR #7`):** `L1 PASS` (`1/6`, docs only) | **`D0-REVIEW` (`L2`, `WP-D0-01`):** `PASS` (`1/6`)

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
| **WP-TC-01** | **Track C — AGC Studio GUI MVP** | `DONE (MERGED PR #4 @ 649cb90)` | `W2 — Standard`; `TC-PLAN` `PASS` (`2/6`); `TC-PREPR` `PASS` (`4/6`); squash-merged via PR #4 into `main` (`649cb90`) and deployed as live production `v0.3-649cb90`. |
| **WP-V031-01** | **AGC v0.3.1 Hardening Closure** | `BLOCKED_AT_EXTENDED_CAP_8_OF_8 (CLOSED — NOT MERGED)` | `fix/agc-v031-hardening` (reviewed code HEAD `3fc4ae0`); `V031-PLAN` `PASS` (`2/6`); `V031-PREPR` reached `8/8` (`CHANGES_REQUIRED`: `1C/6M/4m`); `41/41` unit tests pass on `3fc4ae0` (not an independent PASS). Closed cleanly without merge/deployment; evidence & reuse inventory archived in `docs/WP_V031_01_CLOSURE_HANDOFF.md` and `.agc/archive/wp-v031-01/`. |
| **WP-D0-01** | **Track D0 — Product, Architecture & Reuse Design** | `DONE (D0-REVIEW L2 PASS 1/6 — AWAITING USER APPROVAL)` | `docs/track-d0-architecture-research` (docs-only, `0` runtime changes); delivers `docs/TRACK_D0_ARCHITECTURE_AND_REUSE.md` (baseline/hardcoding audit, OSS reuse matrix, Governance-neutral Core, Config/Trace/AI Adapters, Workflow Studio, phased roadmap & 5 open user decisions). Advisory snapshot: `.agc/tasks/track-d0-research-design.json` (gitignored, not authorization/PASS). |

---

## 2. Verified Local Environment & Reuse Baseline

- `agy`: `1.5.29` (verified in `EXP-MIN-01`/`EXP-MIN-02`), `omp`: `omp/19.1.1`, `codex`: `codex-cli 0.171.0`, `git`: `2.54.0`, `python3`: `3.14.7`.
- **Runtime dependencies added:** `0` (Python `>= 3.11` stdlib only; HTTP GUI uses `http.server.ThreadingHTTPServer` + static HTML/CSS/JS; `setuptools` metadata includes `agc-studio` script and static package data).
- **Incremental cash budget:** `$0.00` spent / `$0.00` cap.
- **Live governance configs (`~/.gemini/config/`, `~/.omp/`, `~/.codex/`, protected central skills):** `0` modifications.

---

## 3. Blockers, Limits & Next Action

- **Preserved Historical Gates:**
  - `WP-03`: `BLOCKED_AT_EXTENDED_CAP_8_OF_8` (`8/8`, `CHANGES_REQUIRED`); never reset or re-reviewed. Original Phase 4 (`P01`–`P09`) & Phase 5 remain `HOLD`.
  - `TC-PREPR`: `PASS` (`4/6`, PR #4 merged into `main` @ `649cb90`).
  - `V031-PREPR`: `BLOCKED_AT_EXTENDED_CAP_8_OF_8` (`8/8`, `CHANGES_REQUIRED`: `1 Critical`, `6 Major`, `4 Minor` remaining on `fix/agc-v031-hardening` @ `3fc4ae0`). Zero Round 9, zero manual override, zero merge/deployment.
- **Known Scope Limits:**
  - High-token 256k LLM auto-compaction remains `UNVERIFIED` (native compaction detection remains best-effort LLM-followed behavior).
  - Natural-language rule triggering and Markdown precedence remain LLM-followed behaviors, not OS-enforced controls (`IS_AUTHORIZATION_OR_PASS: false`).
  - POSIX `fcntl.flock` write locking is verified on macOS/Linux; full Windows locking support is NOT claimed.
  - `Discover` wraps `agc_core.skills_manager.search_skills` on explicit GitHub/Git/local sources (not a global internet index); visual workflow/policy editing is deferred post-MVP.
  - Untested harnesses (`Claude Code`, `OpenCode`, `Kimi Code`) are not claimed as supported; `Codex` is documented strictly as a Phase-2-bounded reference integration.
  - Current-environment agent verification status in `v0.3-649cb90` still reflects Track C MVP diagnostics; `T5` verified `agc load --state` recovery while leaving a post-recovery `workflow-routing/SKILL.md` read gap.
- **Current Action / Handoff (`WP-V031-01` STOPPED):**
  - **`WP-V031-01` is formally closed.** Installed live production and `pinned_commit` remain locked on `v0.3-649cb90` (`649cb90ddd9debd8b3830a4da665efc4073e10dd`), distinct from subsequent pure-docs state sync commits on `main`, with all protected governance/central-library baselines untouched.
  - Candidate branch `fix/agc-v031-hardening` (`7f648e0` docs tip / `3fc4ae0` reviewed code commit) is backed up on `origin` without a PR or merge; all 8 `V031-PREPR` reports are preserved locally in `.agc/archive/wp-v031-01/` and documented in `docs/WP_V031_01_CLOSURE_HANDOFF.md`.
  - **Next Stage Pending Authorization (`Track D0` Complete — `STOP`):** `WP-D0-01` deliverables are authored in `docs/TRACK_D0_ARCHITECTURE_AND_REUSE.md` (`docs/track-d0-architecture-research`, `$0.00` incremental cash, live `v0.3-649cb90` & protected governance baselines untouched) and passed independent `L2` review (`D0-REVIEW` `PASS` `1/6`). Execution **STOPS** awaiting explicit user confirmation of the 5 open decisions in `docs/TRACK_D0_ARCHITECTURE_AND_REUSE.md` Section 9.4 and separate authorization for `D1` / `Track E` (or docs PR push/merge). No implementation, deployment, or PR merge is authorized.

---

## 4. Active Review Record (`WP-D0-01` / `D0-REVIEW`)

```text
Review: WP-D0-01 Track D0 Spec & Docs Branch Review (docs/track-d0-architecture-research over main @ a1df6ec)
Tier: L2 — Deep
Reviewer requested: omp / opencode-go / glm-5.3 / high (read-only: --no-tools --tools read,grep,glob)
Runtime observed: omp/19.1.1, provider=opencode-go, model=glm-5.3, stopReason=stop, tools=[glob, grep, read], errors=none (server-side billing/effort internals not independently observable)
Reason: Cross-module architecture, OSS reuse/licensing evaluation, and durable governance record updates over main
Outcome: PASS (Critical: 0, Major: 0, Minor: 3, Suggestion: 2)
Rounds: 1 / 3 / 6
Failed invocations: 0
Fallback / escalation: none
Budget extensions: none
Unresolved blockers: none (3 non-blocking Minor wording/traceability nits + 2 Suggestions deferred for folding alongside Section 9.4 user decisions: (1) annotate local uncommitted input provenance in docs/TRACK_D0_ARCHITECTURE_AND_REUSE.md:5; (2) unify D0 status wording across PROJECT_STATUS.md/ROADMAP.md; (3) align §2.2 empty-workflows shorthand with §2.3; plus E1/E3 external metadata re-verification note and pre-existing ROADMAP Track A v0.1 heading)
```
