# Project Status — Agent Governance Core (AGC)

- **Last Updated:** 2026-12-13
- **Current Phase:** `WP-D2-G In Progress — Product Architecture Sync & Personal Governance Generalization Prep (Live Runtime v0.5.1-23d89fe; D2G-PLAN L2 PASS 1/3/6)` (`WP-D2-R` squash-merged via PR #12 @ `23d89fe` and deployed locally as `v0.5.1-23d89fe`; `WP-D2-P` squash-merged via PR #11 @ `6bfef44`; `WP-TC-01` merged via PR #4 @ `649cb90`; `WP-V031-01` closed on archived backup branch `origin/fix/agc-v031-hardening` as `BLOCKED_AT_EXTENDED_CAP_8_OF_8`; `Track D0` [`WP-D0-01`] squash-merged via PR #8 @ `8bbd216`; `WP-D1-01` squash-merged via PR #9 @ `36fad2e` and deployed locally as `v0.4-36fad2e`; `WP-D2-01` squash-merged via PR #10 @ `f66e70d` and deployed locally as `v0.5-f66e70d`)
- **Repository:** `agateuu1234-bit/agent-governance-core` (Public, `Apache-2.0`)
- **Active Branch:** `docs/wp-d2g-product-architecture` (branched from `main` @ `23d89fec40668503d48d6dd56d8975e8b5d5284b`); preserved unmerged backup branch on `origin`: `fix/agc-v031-hardening` (`7f648e09b7e78dd98449674b8c5fe468fe54e2f8` docs tip / `3fc4ae055e593e68fd39f5d0ee1d498a270f82b5` reviewed code HEAD)
- **PR / Review State:** **`WP-D2-G` (`docs/wp-d2g-product-architecture` + isolated `<PERSONAL_GOV_REPO>` `feat/generalize-personal-governance`):** `IN_PROGRESS` (`D2G-PLAN` `L2 PASS 1/3/6`, `opencode-go/glm-5.3`; `D2G-AGC-PREPR` & `D2G-GOV-PREPR` pending) | **`WP-D2-R` (PR #12):** `DONE` (`D2R-PLAN` `L2 PASS 2/3/6`, `D2R-PREPR` `L2 PASS 2/3/6` @ `a790aaf9`, merged @ `23d89fe`, deployed `v0.5.1-23d89fe`) | **`WP-D2-P` (PR #11):** `DONE` (`D2P-PREPR L2 PASS 1/3/6`, squash-merged @ `6bfef44`) | **`WP-D2-01` (PR #10):** `DONE` (`D2-PREPR L2 PASS 3/6` @ `ead06762`, merged @ `f66e70d`) | **`WP-03` (Preserved):** `8/8` (`BLOCKED_AT_EXTENDED_CAP_8_OF_8`, `CHANGES_REQUIRED`, zero Round 9) | **`EXP-MIN-01`:** `PASS` (`1/6`) | **`EXP-MIN-02`:** `PASS` (`1/6`) | **`V01-PLAN`:** `PASS` (`1/6`) | **`V01-PREPR`:** `PASS` (`1/6`, PR #1) | **`TB-PLAN`:** `PASS` (`2/6`) | **`TB-PREPR`:** `PASS` (`4/6`, PR #2) | **`Phase I Semantics` (`PR #3`):** `L2 PASS` (`1/6`) | **`Minimal Entry Wrapper` (`PR #5`):** `L2 PASS` (`2/6`) | **`Docs Fix` (`PR #6`):** `L2 PASS` (`1/6`) | **`TC-PLAN` (`L2`, `WP-TC-01`):** `PASS` (`2/6`) | **`TC-PREPR`:** `PASS` (`4/6`, PR #4 merged @ `649cb90`) | **`V031-PLAN` (`L2`):** `PASS` (`2/6`) | **`V031-PREPR` (`L3 Flagship`, `WP-V031-01`):** `8/8` (`BLOCKED_AT_EXTENDED_CAP_8_OF_8`, `CHANGES_REQUIRED`, closed without merge or deployment) | **`DOCS-V031-CLOSURE` (`PR #7`):** `L1 PASS` (`1/6`, docs only) | **`D0-REVIEW` (`L2`, `WP-D0-01`, PR #8):** `PASS` (`2/6`, R1 `1/6` + R2 `2/6`) | **`D1-PLAN` (`L2`, `WP-D1-01`):** `PASS` (`2/6`) | **`D1-PREPR` (`L2`, `WP-D1-01`, PR #9):** `PASS` (`3/6`, merged @ `36fad2e`, deployed `v0.4-36fad2e`) | **`D2-PLAN` (`L2`, `WP-D2-01`):** `PASS` (`3/6`) | **`D2-PREPR` (`L2`, `WP-D2-01`):** `PASS` (`3/6`, R1 `0C/1M/6m/3s` -> R2 `PASS` `0C/0M/0m/2s` @ `432e3389` -> R3 targeted closure `PASS` `0C/0M/0m/5s` @ `ead06762`)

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
| **WP-D0-01** | **Track D0 — Product, Architecture & Reuse Design** | `DONE (MERGED PR #8 @ 8bbd216)` | Pure-docs PR #8 squash-merged (`D0-REVIEW` `L2 PASS 2/6`); delivers `docs/TRACK_D0_ARCHITECTURE_AND_REUSE.md` + confirmed 5 user decisions & architecture clarification (`D-019`). |
| **WP-D1-01** | **Track D1 — Minimal Governance-Neutral Core** | `MERGED_AND_DEPLOYED (PR #9 @ 36fad2e; v0.4-36fad2e)` | `W2 — Standard`; `D1-PLAN` `L2 PASS` (`2/6`); `D1-PREPR` `L2 PASS` (`3/6`); squash-merged via PR #9 (`36fad2e`) and deployed locally as `v0.4-36fad2e` while keeping `v0.3-649cb90` rollback snapshot, live `v1` catalog/lockfile, and all global agent entries untouched. |
| **WP-D2-01** | **Track D2 — Minimal Universal Config Adapter** | `MERGED_AND_DEPLOYED (PR #10 @ f66e70d; v0.5-f66e70d)` | `W2 — Standard`; `D2-PLAN` `L2 PASS` (`3/6`); `D2-PREPR` `L2 PASS` (`3/6`, R3 targeted closure `0C/0M/0m/5s` @ `ead06762`); squash-merged via PR #10 (`f66e70d`) and deployed locally as `v0.5-f66e70d` with `46/46` unit tests `OK` and Section A–E requirements preserved. |
| **WP-D2-P** | **Isolated Personal Governance Cross-Agent Pilot** | `DONE (MERGED PR #11 @ 6bfef44; D2P-PLAN L2 PASS 1/3/6; PILOT-PREPR L1 PASS 1/3/6; D2P-PREPR L2 PASS 1/3/6 @ 4330c35fc5e2c206383bbe388ae06e5bc3f7a384)` (`main` @ `6bfef44`) | `W2 — Standard`; zero `agc_core/` or `agc_studio/` changes; `17/18` protected production baseline hashes byte-identical (`$HOME/.codex/config.toml` had benign TUI project-trust & NUX counter writes only, `0` policy/model/sandbox/auth changes; user-accepted Pilot closure exception); validated `Preserve` vs. `Minimal Adaptation`, real `agy -> codex -> agy` handoff (`rate-limiter` @ `9da0093`, `12/12` tests), Codex-initiated `PILOT-PREPR` `L1 PASS` (`kimi-code/kimi-for-coding`, P1 one-time approval, `1/3/6` budget preserved), `adapter verify live_execution` + `adapter restore`, `docs/VERIFICATION_WP_D2P.md`, and `docs/PERSONAL_GOVERNANCE_MIGRATION_PROPOSAL_D2P.md` (`Pending User Authorization — NOT Applied`). |
| **WP-D2-R** | **Native Integration Reliability** | `DONE (MERGED PR #12 @ 23d89fe; DEPLOYED v0.5.1-23d89fe)` (`main` @ `23d89fe`) | `W2 — Standard`; `D2R-PLAN L2 PASS 2/3/6`, `D2R-PREPR L2 PASS 2/3/6 @ a790aaf9`; added `_MISSING_PATH_ERRNOS` + `PERMISSION_DENIED`/`IO_ERROR` separation and explicit `iterdir()` skill scan (`examples/integrations/agc-wrapper.py`, `agc_core/resolver.py`), `skills/agc-integration/SKILL.md` (`0.2.2`), `docs/INSTALL_AND_ROLLBACK.md`, `48/48` unit tests `OK`; deployed locally as `v0.5.1-23d89fe` (preserving `v0.5-f66e70d` rollback; host `settings.json` / 4 read-only rules untouched) with `4/4` post-deploy `agy --mode auto --sandbox` sessions (`E1`–`E4`) passing and `7/7` protected baseline hashes invariant (`.agc/evidence/wp-d2-r/v051_post_deploy_verification.json`). |
| **WP-D2-G** | **Product Architecture Sync & Personal Governance Generalization Prep** | `IN_PROGRESS` (`docs/wp-d2g-product-architecture` + isolated `<PERSONAL_GOV_REPO>` `feat/generalize-personal-governance`) | `W2 — Standard`; `D2G-PLAN L2 PASS 1/3/6`; persisting confirmed A1–A4 product positioning, non-core boundaries, global-first multi-agent concurrency, and Orca/T3 Code coexistence requirements in `docs/TRACK_D0_ARCHITECTURE_AND_REUSE.md` §11 / `ROADMAP.md` / `DECISION_LOG.md`, alongside isolated candidate generalization PR (`COMMON_RULES.md` + `antigravity`/`codex`/`omp` overlays + deterministic entries + B5/B6 verification/rollback). Zero `agc_core/`/`agc_studio/` changes; zero live migration. |

---

## 2. Verified Local Environment & Reuse Baseline

- `agy`: `1.5.30` (verified in `WP-D2-R`; `1.5.29` in `EXP-MIN-01`/`EXP-MIN-02`), `omp`: `omp/19.1.1`, `codex`: `codex-cli 0.171.0`, `git`: `2.54.0`, `python3`: `3.14.7`.
- **Candidate branch tests (`WP-D2-R`):** `python3 -m unittest tests.test_wrapper tests.test_resolver -v` (sandboxed) -> `15/15 OK`; `python3 -m unittest discover -s tests -v` (unsandboxed for loopback Studio HTTP sockets) -> **`Ran 48 tests — OK`** (`0` failures, `0` errors, `0` skips).
- **Official `v0.3` baseline tests (`649cb90` runtime):** `python3 -m unittest discover -s tests -v` -> `Ran 27 tests in 15.044s — OK` (`0` failures, `0` errors; verified outside Seatbelt sandbox loopback socket restrictions).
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
- **Current Stage & Authoritative Four-Way State Boundary (`WP-D2-G` In Progress):**
  - **Implemented & Deployed in Production (`v0.5.1-23d89fe`, merged PR #12 @ `23d89fe`):** Core `v0.1`–`v0.5.1` (`catalog/v1` + `v2` + `profile/v1`, Skills Manager, AGC Studio MVP, Config Adapter `detect/locate/render/preview/deploy/verify/restore`, `resolve`/`load --harness` re-verification, cumulative-author `filter_independent_reviewers`, `wiring_verified` vs. `currently_verified` diagnostics, `ENOENT`/`ENOTDIR` vs. `PERMISSION_DENIED` vs. `IO_ERROR` + explicit `iterdir()` scan, `agc-integration` `0.2.2`, `48/48` unit tests `OK`, `4/4` post-deploy `agy --mode auto --sandbox` sessions `E1`–`E4` passed, `7/7` protected hashes invariant).
  - **In Progress (`WP-D2-G`):** Public repo architecture sync (`A1`–`A4`, requirements only) + isolated `<PERSONAL_GOV_REPO>` generalization candidate PR (`COMMON_RULES.md` + `antigravity`/`codex`/`omp` overlays + deterministic entries + `MIGRATION_AND_ROLLBACK.md`).
  - **Verified in Strict Isolation (`WP-D2-P`, Merged PR #11 @ `6bfef44`):** Isolated `Preserve` vs. `Minimal Adaptation` (`COMMON_RULES.md` + thin overlays + deterministic assembler), non-development `resource-routing` (`$0` cash), `Antigravity -> Codex -> Antigravity` cross-harness handoff (`rate-limiter`, `12/12` tests), Codex-initiated `PILOT-PREPR L1 PASS` (`kimi-code/kimi-for-coding`, P1 one-time approval, `1/3/6` budget preserved), and `adapter verify live_execution` + `adapter restore` (`docs/VERIFICATION_WP_D2P.md`).
  - **Personal Governance & Host Permissions (Pending User Authorization — NOT Applied):** `<PERSONAL_GOV_REPO>` generalization PR (`AGENTS.codex.md` / `AGENTS.omp.md` / `GEMINI.md`), `$HOME/.codex/AGENTS.md` / `$HOME/.omp/agent/AGENTS.md` switching, future `v2` library migration, and `docs/VERIFICATION_WP_D2R.md` Section 5 (optional 4-path read-only `settings.json` allowlist, explicitly deferred by user) remain **NOT Applied**.
  - **Confirmed Product Requirements (Not Authorized for Implementation):** `docs/TRACK_D0_ARCHITECTURE_AND_REUSE.md` §10 (`A. Governance Onboarding`, `B. Visual Profile Designer`, `C. Visual Workflow Designer`, `D. Isolated Optional Intelligence`, `E. Unified Product Boundary`) & §11 (`A1`–`A4` Core vs. Non-Core Boundaries, Global-First Multi-Agent Concurrency, `Orca` / `T3 Code` Coexistence Verification Track), `D3`, `E2-MVP`, `E1 / AI-min`, and `E3` are persisted requirements only (`0` implementation authorized).
  - **Accurate Next-Session Starting Point:** Candidate PRs (`this repository` docs-only + `<PERSONAL_GOV_REPO>` generalization) ready for user review; live global configs, `v1` catalog, and `v0.5.1-23d89fe` remain untouched awaiting explicit user migration authorization.

---

## 4. Active Review Record (`WP-D2-G` & Merged `WP-D2-R` / `WP-D2-P`)

```text
Review: WP-D2-G Implementation Plan Review (D2G-PLAN) — docs/WP_D2G_ARCH_AND_GOV_PLAN.md
Tier: L2 — Deep
Reviewer requested / observed: omp/19.1.1 opencode-go/glm-5.3 (high, read-only read/grep/glob; author family google excluded)
Outcome: PASS (0C / 0M / 5m / 2s; 4,150 events, 0 stderr; raw stdout SHA-256: fa4e889fffed3672be5e276ce2f5e1e18e40661590739747f4d29b66dc1b4378)
Rounds: 1 / 3 / 6
Unresolved blockers: none

Review: WP-D2-G Public Docs Pre-PR Review (D2G-AGC-PREPR) — reviewed SHA cbedb27ca33d27b356eb59c277f76b20fd442e4e
Tier: L2 — Deep
Reviewer requested / observed: omp/19.1.1 opencode-go/glm-5.3 (high, read-only grep/read; author family google excluded)
Outcome: PASS (0C / 0M / 2m / 1O; 2,956 events, 0 stderr; raw stdout SHA-256: d55045aefe93f1be82954f18f78ce67eb7cfd727cf8f78042ce8efb30d0ff59c)
Rounds: 1 / 3 / 6
Unresolved blockers: none (Minors 1 & 2 resolved via status-only sync on docs/VERIFICATION_WP_D2G.md and .agc/evidence/wp-d2-g/protected_assets_11_verification.json; zero substantive edits after review)

Review: WP-D2-G Personal Governance Pre-PR Review (D2G-GOV-PREPR) — <PERSONAL_GOV_REPO> feat/generalize-personal-governance @ 459d203b6de5f3f6547219373261e662ae36125b
Tier: L2 — Deep
Reviewer requested / observed: omp/19.1.1 opencode-go/glm-5.3 (high, read-only read/glob/grep; author family google excluded)
Outcome: PASS (0C / 0M / 3m / 2s; 4,346 events, 0 stderr; raw stdout SHA-256: 4b1fa31e01737c3647219373261e662d8cd40f5c8667d46eccebb7725e19fa68)
Rounds: 1 / 3 / 6
Unresolved blockers: none (3 non-blocking Minors & 2 Suggestions disclosed in candidate PR and final report for user pre-merge decision; 459d203b6de5f3f6547219373261e662ae36125b preserved untouched)
```

*(Historical `WP-D2-R` records preserved: `D2R-PLAN` `L2 PASS 2/3/6`, `D2R-PREPR` `L2 PASS 2/3/6` @ `a790aaf903653f093f000e4cb05212cd4f71364c`, PR #12 squash-merged @ `23d89fe`, deployed `v0.5.1-23d89fe`. Historical `WP-D2-P` records preserved: `D2P-PLAN` `L2 PASS 1/3/6`, isolated `PILOT-PREPR` `L1 PASS 1/3/6`, `D2P-PREPR` `L2 PASS 1/3/6` @ `4330c35fc5e2c206383bbe388ae06e5bc3f7a384`, PR #11 squash-merged @ `6bfef44`. Historical `WP-D2-01` records preserved: `D2-PLAN` `L2 PASS 3/6`, `D2-PREPR` `L2 PASS 3/6` @ `ead06762`, PR #10 merged @ `f66e70d`, deployed `v0.5-f66e70d`. Historical `WP-D1-01` records preserved: `D1-PLAN` `L2 PASS 2/6`, `D1-PREPR` `L2 PASS 3/6`, PR #9 merged @ `36fad2e`, deployed `v0.4-36fad2e`.)*
