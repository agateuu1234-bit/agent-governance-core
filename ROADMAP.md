# Roadmap & Product Tracks — Agent Governance Core (AGC)

> **Methodology:** Evidence-first, KISS/YAGNI development governed by `workflow-routing` V1.1.0, `review-routing`, `engineering-quality`, and `resource-routing`. Historical `WP-03` remains preserved and frozen (`BLOCKED_AT_EXTENDED_CAP_8_OF_8`); formal Phase 4 (`P01`–`P09`) & Phase 5 remain on `HOLD`. `AGC Core v0.1` (`WP-V01`) delivers the contracted minimal product grounded in `EXP-MIN-01` and `EXP-MIN-02`.

---

## Historical Research & Gate Baseline (Preserved)

| Phase / Track | Scope | Reference Branch | Status |
|---|---|---|---|
| **Phase 0 — Initialization** (`WP-00`) | Public repo baseline, Charter, Requirements, Baseline Synthesis, Status, Decision Log | `phase0/init` | `DONE` |
| **Phase 1 — Prior Art** (`WP-01`) | 11 OSS projects/standards audit, SPDX compatibility, reuse/gap matrix | `phase1/prior-art` | `DONE` |
| **Phase 2 — Harness Experiments** (`WP-02`) | Isolated runtime matrix (`agy`, `omp`, `codex`), `E01`–`E08` | `phase2/experiments` | `DONE` |
| **Phase 3 — Architecture** (`WP-03`) | `0.3.0` formal architecture specification & Round 6–8 independent review (`R8-P1-01`–`R8-P1-04` fixed deterministically; review budget exhausted) | `phase3/architecture` (`7d921aad`) | **`BLOCKED_AT_EXTENDED_CAP_8_OF_8`** (`8/8`, `CHANGES_REQUIRED`) |
| **Original Phase 4 / Phase 5** | Full `P01`–`P09` PoC & original Phase 5 MVP | `phase3/architecture` | **`HOLD` (Preserved / Unstarted)** |
| **Minimal Integration Experiments** | `EXP-MIN-01` (`X01`–`X05`, `L2 PASS 1/6`) & `EXP-MIN-02` (`M01`–`M05`, `L2 PASS 1/6`) | `research/minimal-integration` (`b8fb5f6b`), `research/exp-min-02` (`99a889d4`) | **`DONE (PASS)`** |
| **Contracted v0.1 Product (`WP-V01`)** | `AGC Core v0.1 — Lightweight Governance Resolver` (`agc_core`, shared `agc-integration`, hardening, discovery, install/rollback) | `main` (`6e83139`) | **`DONE (MERGED PR #1)`** |
| **Track B (`WP-TB-01`)** | `AGC Central Skills Lifecycle Management` (`skills_manager`, `skills-lock.json`, `computedHash`, license/security/ownership gates, atomic staging & rollback) | `main` (`e51fa49`) | **`DONE (MERGED PR #2)`** |
| **Native Integration Semantics** | Shared `skills/agc-integration/SKILL.md` on-demand loading & recovery precedence alignment (paired with global `GEMINI.md` / `AGENTS.md`) | `main` (`d8c5ee2`) | **`DONE (MERGED PR #3, v0.2.1)`** |
| **Minimal Native Entry & Default CLI** | `examples/integrations/agc-wrapper.py` (`--library` / `--source-root` defaults via `INSTALL_MANIFEST.json`) & direct `stable current` doc semantics | `main` (`f50af98`) | **`DONE (MERGED PR #5 & #6, v0.2.2)`** |
| **Track C (`WP-TC-01`)** | `AGC Studio GUI MVP` (`agc_studio/` stdlib localhost desktop UI reusing `agc_core` directly, 7 views, read-only diagnostics) | `main` (`649cb90`) | **`DONE (MERGED PR #4, v0.3)`** |
| **Hardening (`WP-V031-01`)** | `AGC v0.3.1 Correctness & Hardening Closure` (closed without merge/deployment; reuse inventory & Round 8 `1C/6M/4m` blockers preserved in `docs/WP_V031_01_CLOSURE_HANDOFF.md`) | `origin/fix/agc-v031-hardening` (`7f648e0` / `3fc4ae0`, unmerged backup) | **`BLOCKED_AT_EXTENDED_CAP_8_OF_8` (CLOSED — NOT MERGED)** |

---

## Long-Term Product Roadmap (Tracks A–D)

### Track A — `AGC Core` (`v0.1` Merged PR #1; Active in `v0.3`)
- Passive Python `>= 3.11` stdlib-only CLI (`resolve`, `load`, `discover`) reusable by both CLI callers and future UI layers.
- Single authoritative shared Integration Skill (`skills/agc-integration/SKILL.md`).
- Trusted `catalog.json` + central/external `--source-root` references + open-ended metadata-only skill discovery.
- Proportionate per-project, per-task advisory snapshot persistence (`.agc/tasks/<task_id>.json`) validated against disk integrity AND current catalog rules.
- Verified minimal native integration for `Antigravity` and `OMP` (plus Phase-2-bounded reference notes for `Codex`).

### Track B — `Central Skills Management` (`WP-TB-01` Merged PR #2)
- Implemented in `agc_core/skills_manager.py` + `agc skill <list|search|inspect|install|adopt|update|rollback|uninstall|verify>` with `<library>/skills-lock.json` (`agc-skills-lock/v1`), full-package `vercel-labs/skills` v2 `computedHash`, tri-state ownership (`managed` / `unmanaged_library` / `external`), license & fail-closed static security gates, atomic staging, symmetric `10`-revision rollback, and `agc load` full-package drift detection.
- **Core invariant:** *One centrally managed Skill, available on demand to compatible Agents* — never duplicating an `Agent x Skill` physical copy matrix and never hijacking pre-existing external or unmanaged skills.

### Track C — `AGC Studio` (`WP-TC-01` Optional Local GUI MVP Candidate)
- Implemented in `agc_studio/` (Python `>= 3.11` stdlib `ThreadingHTTPServer` + static HTML/CSS/JS SPA, `0` new deps) directly reusing `agc_core.resolver` and `agc_core.skills_manager` with **zero** modifications to `agc_core/`.
- Delivered MVP capabilities: Central Skills Library & bundle file viewer, explicit-source Discover & Inspect/Install, Lifecycle management (adopt/update/rollback/uninstall/verify), read-only Workflows & SVG dependency graph, read-only Governance & Agent diagnostics (`Antigravity`, `OMP`, `Codex`), History & quarantined unverified backups, plus loopback-only/Host/Origin/CSRF/CSP security boundaries.
- **Core invariant:** Agents continue to use AGC passively via CLI without requiring `AGC Studio` to stay running; native permissions and Reviewer flags remain untouched (`docs/AGC_STUDIO.md`).
- **Deferred / Confirmed Requirements (Not Yet Implemented):** Visual Profile Designer (zero-AI deterministic `profile.json` route binding over matched resource sets, without copying prose or emitting AI prompts per drag), Visual Workflow Designer (edge/condition-driven flow semantics with single-authority invariant: original MD remains authoritative with diff-only edits, GUI-created workflows maintain one minimal structured definition deterministically generating Agent-readable MD), global skill search indexing, and Windows native file locking (`docs/TRACK_D0_ARCHITECTURE_AND_REUSE.md` §10.2–§10.3).

### Track D — `Governance-Neutral Core & Universal Integration`
- **D0 (`WP-D0-01`, `DONE — MERGED PR #8 @ 8bbd216`):** Read-only baseline & `v0.3`/`v0.3.1` audit, OSS reuse evaluation, Governance-neutral Core/Adapter/Studio/Analytics/AI architecture, and confirmed user decisions (`docs/TRACK_D0_ARCHITECTURE_AND_REUSE.md`).
- **D1 (`WP-D1-01`, `DONE — MERGED PR #9 @ 36fad2e; v0.4 DEPLOYED`):** Minimal policy externalization (`agc-catalog/v2` + optional `profile.json`), SSOT rule/skill/workflow referencing with canonical/rebound `policy_docs.path`, `v1` strictness preservation, unhashable JSON type safety, neutral `agc-integration` v0.2.0, and 4-profile verification (Profiles A–D, `36/36` unit tests `OK`), deployed locally as `v0.4-36fad2e` with all 6 deployment checks passing.
- **D2 (`WP-D2-01`, `DONE — MERGED PR #10 @ f66e70d; v0.5-f66e70d DEPLOYED`):** Minimal stdlib `Config Adapter` (`detect/locate/render/preview/deploy/verify/restore`), Reuse First audit (`rulesync` pattern reuse), `agc load/resolve --harness` compatibility re-verification, profile-neutral shell-safe managed-block rendering, honest static wiring (`wiring_verified`) vs. live-execution (`currently_verified`) 8-state `Agent Diagnostics`, cumulative-author Reviewer family filter, portability & external-diff proposals (`docs/PERSONAL_GOVERNANCE_PORTABILITY_D2.md`), and isolated `Antigravity <-> Codex` bidirectional handoff (`docs/VERIFICATION_TRACK_D2.md`; `46/46` unit tests `OK`).
- **D2-P (`WP-D2-P`, `DONE — MERGED PR #11 @ 6bfef44`):** Isolated personal governance cross-agent pilot comparing `Preserve` vs. `Minimal Adaptation` (`COMMON_RULES.md` + thin overlays + deterministic assembler), validating non-development `resource-routing` (`$0` cash), `Antigravity -> Codex -> Antigravity` handoff (`12/12` tests), Codex-initiated read-only `PILOT-PREPR` `L1 PASS` (`kimi-code/kimi-for-coding`, P1 one-time approval, `1/3/6` budget continuity), `adapter verify live_execution` + `adapter restore`, `17/18` protected baseline hash invariance plus benign Codex TUI trust/NUX delta (user-accepted Pilot closure exception; `docs/VERIFICATION_WP_D2P.md`), and itemized external migration/rollback proposal (`docs/PERSONAL_GOVERNANCE_MIGRATION_PROPOSAL_D2P.md`, `Pending User Authorization — NOT Applied`).
- **D2-R (`WP-D2-R`, `APPROVED_FOR_MERGE_AND_V051_DEPLOY — PR #12; D2R-PLAN L2 PASS 2/3/6; D2R-PREPR L2 PASS 2/3/6 @ a790aaf9`):** Diagnosed `agy 1.5.30` Seatbelt isolation vs. `PermissionError`/`IO_ERROR`/missing distinction and Python 3.14 `Path.glob` silent skip; added fail-closed `ENOENT`/`ENOTDIR` vs. `PERMISSION_DENIED` vs. `IO_ERROR` separation and explicit `iterdir()` skill scan (`examples/integrations/agc-wrapper.py`, `agc_core/resolver.py`), `skills/agc-integration/SKILL.md` `0.2.2` (`discover`/`resolve`/`load` recovery + read-only vs. `--save`/mutating separation), `docs/INSTALL_AND_ROLLBACK.md` sufficient-scope notes, `48/48` unit tests `OK`, and `5/5` B3 fresh-session checks (`docs/VERIFICATION_WP_D2R.md`), leaving host `settings.json` untouched and preserving `v0.5-f66e70d` rollback.
- **D3 (`UNSTARTED — AWAITING SEPARATE AUTHORIZATION`):** Extend verified `Config Adapter` to `OMP` & `Claude Code`, add **Basic Governance Onboarding** (`Preserve` & `Minimal Adaptation` with zero extra AI, whole-file MD reference, manual resource/classification binding, and external workflow import safety checks) + deterministic **Visual Profile Designer** foundation, and add Studio one-click switch UI for verified harnesses only.
- **Workflow Designer Manual Foundation (`UNSTARTED — AWAITING SEPARATE AUTHORIZATION`):** Deliver zero-AI manual structured Workflow editing, deterministic template Markdown generation, derived graph view of existing MD (diff-only edits), and structural checks prior to optional AI extraction.

### Track E — `Workflow Observability & Optional Intelligence` (`UNSTARTED — AWAITING SEPARATE AUTHORIZATION`)
> *Confirmed suggested dependency sequence:* `D1 → D2 → E2-MVP → D3 → E1 / AI-min → E3` (advisory sequence, not blanket implementation authorization; Basic Onboarding & Manual Designers do not depend on `AI-min` and prioritize before intelligent refactoring).
- **E2-MVP (`UNSTARTED`):** Offline `Trace Adapter` prioritizing Antigravity logs + `T5` governance-miss + D2 handoff case first, followed by Codex cross-harness validation; `Declared`/`Resolved`/`Observed` + `E/M/U/NA/AU` opportunity analytics (excluding `thinking`/`reasoning`, distinguishing `Skill Read != Followed`, `Reviewer Invoked != PASS`, and self-reported vs. tool-corroborated).
- **E1 (`UNSTARTED`):** Minimal `AI Adapter` (`AI-min`, isolated read-only backend prioritized via user-authorized `codex exec` / `omp`, zero production write permissions, deterministic user-confirmed Diff writes) + shared semantic extraction engine powering `Governance Refactor` (intelligent onboarding), `Workflow Studio` NL graph extraction (`Declared`/`Resolved`/`Observed`, `file:line:sha256`, `undefined_branch`, `stale` invalidation), and conflict hints.
- **E3 (`UNSTARTED`):** Optional AI miss root-cause analysis, diff-only Prompt optimization suggestions reusing the shared semantic engine, and controlled fixed-case A/B regression (`docs/TRACK_D0_ARCHITECTURE_AND_REUSE.md` §10).
