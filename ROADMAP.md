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

### Track A — `AGC Core` (Current v0.1 Delivery)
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
- **Deferred Post-MVP:** Visual workflow/policy editing with Git PR flows, global skill search indexing, and Windows native file locking.

### Track D — `Future Integration & Next-Stage Evolution` (`Track D0` Not Started — Pending Independent User Authorization)
- Additional harnesses (`Claude Code`, `OpenCode`, `Kimi Code`) once empirically verified.
- Native lifecycle/compaction hooks and more reliable high-token compaction recovery where harnesses provide verifiable hooks.
- **Expanded Next-Stage Direction (`D-017` / `D-018`, `Track D0` Unstarted):** Agent-neutral, Governance-neutral, Model-neutral architecture; user-supplied Governance Profiles; universal Agent Adapters; unified Rules/MD/Skills/Workflow management; natural-language Workflow flowcharts; actual agent execution trace feedback and governance compliance statistics; optional AI semantic analysis & prompt optimization (all strictly unstarted pending independent user direction and authorization).
- Optional visual workflow editing and `Orca` / `T3 Code` ecosystem integrations.
