# WP-D2-G Implementation Plan — Product Architecture Persistence & Personal Governance Generalization Prep

- **Date:** 2026-12-13
- **Work Package:** `WP-D2-G` (`W2 — Standard`; `D2G-PLAN L2`, `D2G-AGC-PREPR L2`, `D2G-GOV-PREPR L2` -> Candidate PRs Only -> STOP)
- **Authoritative Baselines:**
  - Public AGC repository: `main @ 23d89fec40668503d48d6dd56d8975e8b5d5284b` (PR #12 merged; local deployed runtime `v0.5.1-23d89fe`)
  - `<PERSONAL_GOV_REPO>`: `main @ 3f64ddb` (PR #18; worked strictly inside isolated git worktree, zero edits to main checkout or live symlinks)
  - Live `v1` central library (`$HOME/.local/share/agc/library/catalog.json` & `skills-lock.json`)
  - Deployed CLI versions: `agy 1.5.30`, `codex-cli 0.171.0`, `omp/19.1.1`
- **Hard Boundaries:**
  - Zero edits to `agc_core/`, `agc_studio/`, `skills/agc-integration/SKILL.md`, `examples/`, live global rule files, `settings.json`, `config.toml`, auth DBs, or live `v1` catalog.
  - Zero automatic merges, zero live deployment of personal governance migration, zero D3 / Orca / T3 Code / Onboarding UI / Profile Designer / Workflow Designer / Analytics / AI Intelligence implementation, `$0.00` incremental cash spend.
  - Public repo privacy invariant: zero raw local usernames, home paths, private repo names, or private project names (`PRIVACY_HITS == 0`).

---

## Stage 1 — Plan Review (`D2G-PLAN`, `L2`)

1. Persist this plan in `docs/WP_D2G_ARCH_AND_GOV_PLAN.md` on branch `docs/wp-d2g-product-architecture`.
2. Execute independent read-only `L2` review (`D2G-PLAN`, `3/6` budget, non-author quota pool) via `omp/19.1.1` (`--tools read,grep,glob`, `--no-context-files --no-rules --no-skills --no-tools`), inspect JSONL events, and archive redacted evidence under `.agc/evidence/wp-d2-g/`.

---

## Stage 2 — Part A: Confirm & Persist AGC Product Architecture (Docs-Only)

Target branch: `docs/wp-d2g-product-architecture` (zero `agc_core/` or `agc_studio/` edits).

1. **`docs/TRACK_D0_ARCHITECTURE_AND_REUSE.md` (Add Section 11 — Requirements Only, Unimplemented):**
   - **11.1 Core Positioning (`A1`):** AGC (`Agent Governance Core`) focuses solely on Governance (`Rules`, `Workflows`, `Skills`, `Profiles`, `Agents Integration`, `Analytics`), keeping Basic Onboarding, Profile Designer, Workflow Designer, and optional AI Intelligence; `Engineering Quality`, `Review Routing`, and `Resource Routing` remain Skills/Workflows (YAML/companion configs managed with their owning resource), never standalone dedicated modules; AGC stays governance-neutral.
   - **11.2 Explicit Non-Core Scope (`A2`):** Exclude Plugin management, MCP Server management, Agent orchestration/scheduling/session/workspace management, standalone Agent/Subagent Definition platform, project architecture/business requirements/ordinary docs, DB/API business resources, and Agent account/auth/model-service/permission management. Rules/Workflows/Skills may reference them without AGC taking over lifecycle management; zero pre-built abstractions or interfaces.
   - **11.3 Global-First Multi-Agent Concurrency & Optional Project Rules (`A3`):** Default global shared governance (one native global entry per compatible Agent); arbitrary user selection of any compatible main Agent per project, per worktree, across cross-Agent relay, and concurrently on the same host (e.g., 4 parallel dev lines: 2 Antigravity + 1 Codex + 1 OMP); zero forced `Project × Agent × Workflow` binding and zero host-wide single active main Agent; parallel write WPs isolate work scope, worktree, task state, and Review Budget; cross-Agent relay follows single-writer responsibility; project `AGENTS.md`/`GEMINI.md` remain optional Rules-managed overrides respecting native load order & directory scope (`Preserve` default; `Preserve` / `Minimal Adaptation` / `Governance Refactor`), never force-relocating files or duplicating PM systems.
   - **11.4 Orca / T3 Code Soft-vs-Hard Workflow Coexistence (`A4` — Requirements Only, Future Verification Track):** Distinguish `Governance Workflow` vs. `Execution Workflow`; one explicit lifecycle progression owner per WP; support 3 modes (AGC Workflow leads + native/Orca/T3 executes; external Workflow leads + AGC supplies Rules/Skills/constraints without repeating lifecycle; lightweight `skills_only`); non-overridable mandatory gates; subagent inheritance of parent auth, role, stage, applicable governance, gate outcomes, and scope without restarting full workflows; external completion != Independent Review `PASS`; external retries never reset Review Budget; report & stop on irreconcilable mandatory conflicts; plan future compatibility verification across those scenarios plus parallel worktrees, cross-agent handoff, native rule loading, and permission boundaries; maintain soft governance & passive CLI (no hard Workflow Engine, scheduler, Orca/T3 module, or generic workflow translator).
2. **`ROADMAP.md`:** Sync `WP-D2-R` (`DONE`, PR #12 @ `23d89fe`, live `v0.5.1-23d89fe`), add `WP-D2-G`, record the unstarted Orca / T3 Code compatibility verification track (`A4`), and cross-reference `docs/TRACK_D0_ARCHITECTURE_AND_REUSE.md` §11.
3. **`DECISION_LOG.md`:** Sync `D-024` (`v0.5.1-23d89fe` live + 4/4 post-deploy sessions passed + 7/7 hashes intact) and append `D-025` capturing A1–A4 confirmed decisions & WP-D2-G scope.
4. **`PROJECT_STATUS.md`:** Sync `Current Phase`, `WP-D2-R` row, `WP-D2-G` row, four-way boundary, and review records (`D2G-PLAN`, `D2G-AGC-PREPR`, `D2G-GOV-PREPR`).
5. **Verification:** Confirm `git diff --name-only main` contains docs only and scan all tracked changes for privacy leaks (`PRIVACY_HITS == 0`).

---

## Stage 3 — Part B: Personal Governance Generalization (`<PERSONAL_GOV_REPO>` Isolated Worktree)

Target branch: `feat/generalize-personal-governance` inside isolated worktree (reusing `WP-D2-P` verified `COMMON_RULES.md` + overlays + assembler + minimal shared-skill diff).

1. **`COMMON_RULES.md` (Single Editable SSOT):** Preserve every shared rule from live `GEMINI.md` verbatim (`1` Think Before Coding .. `4` Goal-Driven Execution, `5` Context & Search Discipline, Autonomy & Human Intervention with Chinese escalation format, Workflow & Project Governance `1`–`3`) using coordinator-neutral AGC wording (`agc-integration/SKILL.md`, `--harness <token>`, Q&A skip, non-development boundary, recovery precedence, `v0.5.1` read-only vs. `--save`/mutating recovery, canonical path reads without symlink retries, substantive-task snapshot persistence, fail-closed `BLOCKED`/`DRIFTED`).
2. **`overlays/antigravity.md`, `overlays/codex.md`, `overlays/omp.md`:**
   - `antigravity.md`: Preserve Hydrogen High (`Model="inherit"` / `"flash"` / `"pro"`), `280K Auto Compact` safety net, global `GEMINI.md` symlink SSOT (`<= 24 KiB`), canonical `agc-integration/SKILL.md` path, and `agy 1.5.29+` symlink boundary.
   - `codex.md`: Preserve Codex sandbox semantics (`-s read-only` / `-s workspace-write`), precedence/size cap (`<= 32 KiB`), zero per-project `AGENTS.md` requirement, `--harness codex`, **P1 interactive one-time approval** for Codex -> OMP independent review (`0` permanent rules, `0` credential copy, `0` broker), and explicit unsupported Antigravity directive markers (`hydrogen_subagent_tiers`, `antigravity_builtin_tools`, `280K Auto Compact`).
   - `omp.md`: Preserve all three operational roles from existing live OMP global entry: Coordinator / Primary Agent & Mode B/C (loads canonical `agc-integration/SKILL.md`, runs `--harness omp` via `bash` within inherited auth), Mode A Resolved Executor (follows parent contract without full re-classification or expanding auth), and Independent Reviewer isolation (`--no-context-files --no-rules --no-skills --no-tools --tools read,grep,glob`, zero AGC calls, zero dev-workflow triggers, zero `bash`/write/delegation), plus explicit unsupported Antigravity directive markers.
3. **`scripts/assemble_entries.py` & `tests/test_assemble_entries.py`:** Deterministically assemble `GEMINI.md` (`<= 24 KiB`), `AGENTS.codex.md` (`<= 32 KiB`, keeping `>= 4 KiB` headroom below `32 KiB` for optional `agc adapter` block), and `AGENTS.omp.md` (`<= 32 KiB`); intentionally avoid creating root `AGENTS.md` in `<PERSONAL_GOV_REPO>` to prevent auto-load collisions during maintenance; verify `--check` and `unittest` assertions (`100%` pass).
4. **Minimal Shared-Skill Generalization (`review-routing` & `workflow-routing` only):**
   - `skills/review-routing/review-models.yaml`: Add static `main_agent: Antigravity` hint comment + `author_independence` metadata (`cumulative_author_families`, `exclude_substantial_authors: true`, `preserve_budget_on_handoff: true`, `unknown_author_policy: block_independence_claim`), leaving pools, models, priorities, and `omp_review`/`agy_review` invocations untouched.
   - `skills/review-routing/SKILL.md`: Generalize coordinator wording (`The active coordinator`), enforce cumulative actual `substantial_author_families` independence regardless of static `main_agent` or active CLI name, preserve budget/gates/auth across handoffs, and state OMP primary vs. read-only OMP reviewer suppression distinction.
   - `skills/workflow-routing/SKILL.md`: Generalize Section 6 native auto-compaction wording while explicitly retaining Antigravity `280K Auto Compact` as safety-net example, and document cross-harness handoff (`--harness <target>`, cumulative author families, non-resetting Review Budget, reviewed commit SHA, single-writer relay) + parallel worktree WP isolation.
   - `skills/engineering-quality/SKILL.md`, `skills/resource-routing/SKILL.md`, `agents/ro-reviewer.md`: zero diffs.
5. **`README.md` & `MIGRATION_AND_ROLLBACK.md` (Part B6):** File-by-file change & rule-disposition matrix, exact global switching steps for Antigravity/Codex/OMP, live-session impact & handoff-boundary timing, `.agc/tasks/*.json` `DRIFTED` (`exit 3`) recovery preserving Review Budget/authorizations, and complete rollback commands.

---

## Stage 4 — Part B5: Isolated Compatibility Verification Matrix (`docs/VERIFICATION_WP_D2G.md`)

Run zero-live-mutation checks in `/tmp/` and record redacted archive `.agc/evidence/wp-d2-g/b5_compatibility_verification.json` (`PRIVACY_HITS: 0`), plus `docs/VERIFICATION_WP_D2G.md`:
1. **`v1` Catalog Sufficiency & Multi-Agent Parallel/Relay Matrix (`agc resolve/load` against worktree `skills/`):**
   - All 3 harnesses (`agy`, `codex`, `omp`) × `{development, non-development}`.
   - Parallel worktree isolation (`wt-agy`, `wt-omp`, `wt-codex` independent snapshots).
   - Cross-agent relay (`agy -> codex -> omp -> agy` via `agc load --harness`).
   - Migration drift simulation (`3f64ddb` snapshot loaded against worktree `skills/` -> exit `3` `DRIFTED` -> re-resolve `exit 0` `LOADED`).
2. **Codex Global Entry `Config Adapter` Test (`CODEX_HOME=/tmp/.../codex_home`, zero auth copy):** `locate`, `preview`, `deploy --confirm`, `verify`, `restore --confirm`.
3. **OMP Primary-Agent Isolated Live Probe (`opencode-go/deepseek-v4.1-flash`, zero live `~/.omp/agent/AGENTS.md` edit):** Simple Q&A non-trigger (`0` `agc` calls) + read-only dev task trigger (`--harness omp`, reads canonical workflow, reports W-level & gates, leaves source untouched). Classify live-global-only behavior accurately as `post_deploy_acceptance_required`.
4. **OMP Reviewer Isolation Verification:** Corroborated via `omp_review` runs in `D2G-PLAN` / `D2G-AGC-PREPR` / `D2G-GOV-PREPR`.
5. **Reused Prior Evidence:** `WP-D2-R` `E1`–`E4` (`v0.5.1` Antigravity live acceptance) and `WP-D2-P` `T2a`–`T3d` (`Codex` Q&A, non-dev, handoff, P1 `PILOT-PREPR` `L1 PASS`).

---

## Stage 5 — Independent Pre-PR Reviews & Candidate PR Creation (STOP)

1. Commit staged changes on both feature branches cleanly.
2. Run **`D2G-AGC-PREPR` (`L2`)** on public repo branch and **`D2G-GOV-PREPR` (`L2`)** on `<PERSONAL_GOV_REPO>` worktree branch (distinct `3/6` gates, read-only `omp/19.1.1`, `opencode-go/glm-5.3`, `author_family: google` excluded). Archive redacted logs (`PRIVACY_HITS: 0`).
3. Sync review results into `PROJECT_STATUS.md` (`PRIVACY_HITS: 0`), push both branches, open both **candidate PRs** (DO NOT MERGE), verify 11/11 protected asset hashes match baseline byte-for-byte, clean `/tmp/` artifacts, and hand back for final report + STOP.
