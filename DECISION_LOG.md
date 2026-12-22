# Decision Log — Agent Governance Core (AGC)

> Records material architectural, governance, licensing, and operational decisions with provenance, rationale, tradeoffs, and evidence tier.

---

## `D-001` — GitHub-First Branching & Non-Destructive PR Strategy
- **Date:** 2026-12-11
- **Status:** `ACCEPTED` (Governance Policy)
- **Evidence Tier:** `E2` (aligned with active `GEMINI.md` and `workflow-routing` V1.1.0)
- **Decision:** All work occurs on dedicated branches, never directly on `main`. Required independent review (`review-routing` `PASS`) MUST be satisfied **before opening** (as well as prior to merging) formal development PRs, alongside explicit user authorization where gated.

## `D-002` — Public Repository Privacy & Scratch Isolation Policy
- **Date:** 2026-12-11
- **Status:** `ACCEPTED` (Security / Privacy Policy)
- **Evidence Tier:** `E2`
- **Decision:** Keep private clones, raw logs, local home paths, emails, credentials, and unlicensed third-party governance sources strictly outside the public repository; enforce automated privacy scanning prior to every commit/push.

## `D-003` — Permissive Open-Source License (`Apache-2.0`)
- **Date:** 2026-12-11
- **Status:** `ACCEPTED (Apache-2.0; LICENSE committed)`
- **Evidence Tier:** `E1`/`E2` (`WP-01` SPDX & dependency compatibility audit on `phase1/prior-art`)
- **Decision:** Adopt `Apache-2.0` (`LICENSE`), excluding copyleft (`AGPL-3.0`) and unlicensed third-party source copies (`antigravity-review-routing`, `ed-orchestrate`, `AgentMakefile`).

## `D-004` — Prior Research Reuse & Non-Duplication Policy
- **Date:** 2026-12-11
- **Status:** `ACCEPTED`
- **Evidence Tier:** `E3`/`E4`
- **Decision:** Reuse prior verified static-sync findings (`rulesync`, `vercel-labs/skills`) rather than re-running redundant experiments; validate only unverified runtime governance deltas.

## `D-005` — Research-Driven Gating & Mandatory Phase 3 Checkpoint
- **Date:** 2026-12-11
- **Status:** `ACCEPTED (Historical Phase 0–3 Boundary)`
- **Evidence Tier:** `E2`
- **Decision:** Restrict `phase0/init`–`phase2/experiments` to research and require checkpoint gating before formal architecture execution.

## `D-006` — `WP-01` Prior-Art Reuse vs. Build-Gap Finding
- **Date:** 2026-12-11
- **Status:** `ACCEPTED` (`phase1/prior-art`:`docs/PRIOR_ART_RESEARCH.md`)
- **Evidence Tier:** `E1`/`E2`
- **Decision:** Adopt `Agent Skills` (`SKILL.md`) and `AGENTS.md` rather than inventing bespoke artifact formats; treat orchestrators (`Orca`, `T3 Code`) as peers and keep OS/tool sandboxes separate from advisory Markdown.

## `D-007` — `WP-02` Empirical Harness & Deterministic Governance Split Findings
- **Date:** 2026-12-11
- **Status:** `ACCEPTED` (`phase2/experiments`:`docs/EXPERIMENT_REPORT.md`)
- **Evidence Tier:** `E3`/`E4`
- **Decision:** Pair LLM semantic classification with deterministic validation and native harness containment (`codex -s read-only`, `omp --tools`, `agy --add-dir`).

## `D-008` — Phase 3 Architecture (`0.3.0`), `6 -> 8` Cap & `WP-03` Block Preservation
- **Date:** 2026-12-11
- **Status:** `BLOCKED_AT_EXTENDED_CAP_8_OF_8` (`phase3/architecture` @ `7d921aad`)
- **Evidence Tier:** `E3`/`E4`
- **Decision:** Preserved historical record: `WP-03` reached `8/8` (`CHANGES_REQUIRED`); `R8-P1-01`–`R8-P1-04` were deterministically verified, while independent review closure remains unavailable within the exhausted budget. Original Phase 4 (`P01`–`P09`) & Phase 5 remain `HOLD`.

## `D-009` — Recorded Future Product Direction (Central Skills, AGC Studio, Lightweight Persistence)
- **Date:** 2026-12-11
- **Status:** `ACCEPTED` (`ROADMAP.md` Tracks B–D)
- **Evidence Tier:** `E1`
- **Decision:** Document long-term product tracks (unified central skill library, optional future `AGC Studio` GUI sharing CLI logic, lightweight per-project/per-task persistence without an AI memory DB or CAS) without building them prematurely.

## `D-010` — Architecture Loop Closure & `EXP-MIN-01` (`research/minimal-integration` @ `b8fb5f6b`)
- **Date:** 2026-12-11
- **Status:** `ACCEPTED (L2 REVIEW PASS 1/6 — WP-03 HELD BLOCKED)`
- **Evidence Tier:** `E4`
- **Decision:** Freeze `WP-03` and validate a passive stdlib CLI + Integration Skill in real `agy 1.5.29` single-agent sessions (`X01`–`X05`).

## `D-011` — Real Governance Integration `EXP-MIN-02` (`research/exp-min-02` @ `99a889d4`)
- **Date:** 2026-12-11
- **Status:** `ACCEPTED (L2 REVIEW PASS 1/6 — WP-03 HELD BLOCKED)`
- **Evidence Tier:** `E4`
- **Decision:** Validate trusted `catalog.json`, `--source-root`, canonical `load` path rebinding, automatic proportionate persistence/recovery, read-only `omp` review delegation, and real governance coexistence while capturing `F1`–`F6` hardening items.

## `D-012` — Transition to Minimal Product `AGC Core v0.1` (`feat/agc-core-v0.1`)
- **Date:** 2026-12-11
- **Status:** `ACCEPTED (V01-PLAN L2 PASS 1/6; WP-03 HELD BLOCKED)`
- **Evidence Tier:** `E2`/`E4`
- **Decision:** Transition from exploratory research to a tightly contracted minimal product **`AGC Core v0.1 — Lightweight Governance Resolver`** grounded directly in `EXP-MIN-01`/`EXP-MIN-02` rather than the frozen `WP-03` `0.3.0` formal spec. Branch `feat/agc-core-v0.1` cleanly from `main` (`14b815f`) so the candidate PR contains only auditable v0.1 deliverables, zero external runtime dependencies (Python `>= 3.11` stdlib only), hardened `F1`/`F2`/`F5`/`F6` + catalog-validated `load` + metadata-only `discover`, clean rollback docs, and full-branch `L2` Pre-PR Review (`V01-PREPR`) while keeping historical research branches intact and `main` unmerged until explicit user approval.
- **Rationale:** Ships a practical, verifiable, zero-dependency governance resolver without reviving over-engineered 0.3.0 specs or pulling unreviewed historical research commits into `main`.

## `D-013` — Central Skills Lifecycle Design (`WP-TB-01`, `feat/track-b-skills-lifecycle`)
- **Date:** 2026-12-11
- **Status:** `ACCEPTED (TB-PLAN L2 PASS 2/6; TB-PREPR PASS 4/6; MERGED PR #2 @ e51fa49)`
- **Evidence Tier:** `E2`/`E3`/`E4`
- **Decision:** Implement Track B Central Skills Lifecycle Management (`agc_core/skills_manager.py`, `agc skill <list|search|inspect|install|adopt|update|rollback|uninstall|verify>`) using Python `>= 3.11` stdlib + hermetic system `git` CLI (`0` new runtime deps, `$0.00`), reusing the `vercel-labs/skills` v2 `computedHash` algorithm, `<library>/skills-lock.json` (`agc-skills-lock/v1`), tri-state ownership (`managed` / `unmanaged_library` / `external`), fail-closed license and static security gates, hidden atomic `.agc-staging/`, symmetric `10`-revision `.agc-backups/`, and full-package `package_sha256` drift detection in `agc load`.
- **Rationale:** Delivers deterministic single-copy central skill lifecycle management directly reusable by future `AGC Studio` UI without installing Node/npm runtime dependencies or creating `Agent × Skill` copies.

## `D-014` — Native Integration Governance Semantics & `v0.2.1` Locked Upgrade (`PR #3 @ d8c5ee2`)
- **Date:** 2026-12-12
- **Status:** `ACCEPTED (L2 REVIEW PASS 1/6; MERGED PR #3; LIVE UPGRADE v0.2.1-d8c5ee2)`
- **Evidence Tier:** `E2`/`E4` (paired with `Prj_Review` PR #16/`348cb22` & PR #17/`ed0cfa9`)
- **Decision:** Restore explicit `Superpowers` / `workflow-routing` / `engineering-quality` / `review-routing` hierarchy, restrict mandatory path reads strictly to `workflows`, `required_skills`, and `selected_skills` (treating `optional_skills` as on-demand candidates per stage), give recovery precedence over routine continuation on session switch/compaction while documenting honest best-effort compaction detection limits, and publish immutable release `v0.2.1-d8c5ee2` without modifying `agc_core` Python source or native Sandbox/Reviewer permissions.

## `D-015` — Track C: Optional Local `AGC Studio` GUI Architecture (`WP-TC-01`, `feat/track-c-agc-studio-gui`)
- **Date:** 2026-12-12
- **Status:** `ACCEPTED (TC-PLAN L2 PASS 2/6; TC-PREPR R1 & R2 PASS; Synced w/ main f50af98 — WP-03 HELD BLOCKED)`
- **Evidence Tier:** `E2`/`E4` (`docs/TRACK_C_IMPLEMENTATION_PLAN.md`, `docs/VERIFICATION_TRACK_C.md`)
- **Decision:** Build `AGC Studio` as an isolated `agc_studio/` package on top of Python `>= 3.11` stdlib `http.server.ThreadingHTTPServer` + static HTML/CSS/vanilla JS (`dependencies = []`, `$0.00` cash), reusing `agc_core.resolver` and `agc_core.skills_manager` directly without modifying `agc_core/`. Enforce loopback-only binding, Host/Origin validation, 256-bit ephemeral token exchanged for `HttpOnly; SameSite=Strict` cookie + `X-AGC-CSRF` header, strict boolean & string POST field checks, sanitized 500 fallback, CSP, `resolve_safe_path` bundle inspection, non-reentrant `.agc-lock` delegation to `skills_manager`, and read-only workflow/governance/agent views that never touch native permissions or Reviewer flags.
- **Rationale:** Satisfies optional visual central-library management with zero daemon, zero Electron/Node bloat, zero `Agent × Skill` copy matrix, and complete CLI parity even when Studio is closed.

## `D-016` — `AGC v0.3.1` Correctness & Hardening Closure (`WP-V031-01`, `fix/agc-v031-hardening`)
- **Date:** 2026-12-12
- **Status:** `BLOCKED_AT_EXTENDED_CAP_8_OF_8 (CLOSED — NOT MERGED / NOT DEPLOYED; V031-PLAN L2 PASS 2/6; V031-PREPR L3 CHANGES_REQUIRED 8/8)`
- **Evidence Tier:** `E2`/`E3` (`docs/V0_3_1_HARDENING_PLAN.md` on archived backup branch `origin/fix/agc-v031-hardening` @ `3fc4ae0`, not merged to `main`)
- **Decision:** Close seven targeted correctness, security, and release-consistency gaps without expanding Studio features: (1) bind Discover Inspect->Install to immutable Git `commit` + `expected_package_sha256` while preserving all license/security/kind gates; (2) fail-closed agent verification (`deployed`/`no_current_evidence` unless `agent_verification_records` matches live version, entry/skill SHA-256, entry path, and active release) plus explicit `PI_CODING_AGENT_DIR` handling, `T5` `workflow-routing` read-gap reporting, and strictly read-only filter-free Git blob diagnostics (`ls-files -s`, `cat-file`, `difflib`); (3) enforce `<= MAX_READ_BYTES + 1` disk reads across skill, governance, and workflow doc previews and strict catalog entry string/kind validation; (4) require same-origin `Origin` on cookie-authenticated POSTs using cookie-first auth precedence while preserving `X-AGC-Token` + `X-AGC-CSRF` non-browser callers; (5) add simplified maintenance-window `examples/integrations/agc-release.py` (`activate`/`rollback`) using per-path `os.replace` writes to sync `current`, `INSTALL_MANIFEST.json`, `manifests/<release>.json`, and Studio launchers without touching `library/`; (6) single-source `__version__ = "0.3.1"` in `agc_core/version.py`; (7) support `cancel_event` process-group termination for `_run_git` during shutdown drain timeouts with best-effort non-blocking stderr telemetry (`SHUTDOWN_COMMIT_WAIT_TIMEOUT`, `SHUTDOWN_DRAIN_TIMEOUT`).
- **Rationale:** Hardens security boundaries, deployment/rollback integrity, and diagnostic honesty with zero new runtime dependencies, minimal maintenance-window release logic instead of a cross-file transaction journal, and without resetting historical `WP-03` (`8/8`) or Track C (`4/6`) gates.

## `D-017` — Future Product Positioning: Agent-Neutral AND Governance-Neutral (`v0.4+`, Record-Only)
- **Date:** 2026-12-12
- **Status:** `RECORDED (FUTURE DIRECTION — NOT IMPLEMENTED IN v0.3.1)`
- **Decision:** Record the long-term architectural principle that AGC should be both **Agent-neutral** (Antigravity, OMP, Codex, Claude Code, etc.) and **Governance-neutral** (agnostic to any specific personal/team rule set or workflow methodology), remaining a passive deterministic resolver CLI + optional local Studio GUI rather than an agent runtime or orchestrator.
- **Scope Guard:** Deferred past `v0.3.1`; zero adapters, governance-neutral refactors, MD rule editors, or workflow visualizers are implemented in `WP-V031-01`.

## `D-018` — `WP-V031-01` Final `BLOCKED` Closure, Reuse Inventory & Expanded Next-Stage Direction
- **Date:** 2026-12-12
- **Status:** `CLOSED_BLOCKED_AT_8_OF_8 (NO ROUND 9; NO MERGE; NO DEPLOYMENT; TRACK D0 UNSTARTED PENDING USER AUTHORIZATION)`
- **Evidence Tier:** `E2`/`E3`/`E4` (`docs/WP_V031_01_CLOSURE_HANDOFF.md`, local `.agc/archive/wp-v031-01/`)
- **Decision:** Formally halt `WP-V031-01` at the exhausted `V031-PREPR` 8/8 extended cap (`CHANGES_REQUIRED` on `3fc4ae055e593e68fd39f5d0ee1d498a270f82b5`: `1 Critical`, `6 Major`, `4 Minor` remaining; `41/41` deterministic unit tests passed on `3fc4ae0` but never constitute an independent `PASS`). Reject manual override and halt further release-manager patching/simplification while preserving `origin/fix/agc-v031-hardening` (`7f648e0` / `3fc4ae0`, `3c53f4c`, `4be72ee`, and earlier commits as an unmerged backup branch without PR) plus all 8 review reports locally in `.agc/archive/wp-v031-01/`.
- **Production & Gates Preserved:** Keep live installed production and `pinned_commit` untouched on `v0.3-649cb90` (`649cb90ddd9debd8b3830a4da665efc4073e10dd`), distinct from pure-docs state sync commits on `main`; preserve `WP-03` (`8/8` BLOCKED), Original Phase 4/5 (`HOLD`), `TC-PREPR` (`4/6` PASS), and `V031-PREPR` (`8/8` BLOCKED) without resetting budgets or splitting gates.
- **Reuse & Next-Stage Record:** Catalog potentially reusable hardening components (excluding heavy `agc-release.py` machinery, and requiring fresh risk/dependency/verification/review checks before any future adoption) in `docs/WP_V031_01_CLOSURE_HANDOFF.md`. Record that `Track D0` has not started and awaits independent user authorization; the next stage of AGC shifts toward Agent-neutral, Governance-neutral, Model-neutral architecture, user-supplied Governance Profiles, universal Agent Adapters, unified Rules/MD/Skills/Workflow management, natural-language workflow flowcharts, agent execution trajectory feedback, governance compliance statistics, and optional AI semantic analysis/prompt optimization.

## `D-019` — Track D0 Architecture, OSS Reuse, Dependency Policy & Roadmap Decisions (`WP-D0-01`)
- **Date:** 2026-12-12
- **Status:** `ACCEPTED (USER DECISIONS RECORDED 2026-12-12; D0-REVIEW L2 PASS)` (`docs/track-d0-architecture-research`; docs-only, `0` runtime changes)
- **Evidence Tier:** `E1`/`E2`/`E3` (`docs/TRACK_D0_ARCHITECTURE_AND_REUSE.md`)
- **Decision:**
  1. **Governance-Neutral Core (`D1`):** Adopt backward-compatible `agc-catalog/v2` (resources, sources, locations, deps, integrity) + optional `profile.json` (user policy, classification, routing, optional review) with zero duplicate governance semantics, SSOT references (no full MD/Skill copying in Profile), strict `v1` compat (never silently degrading missing/corrupt Personal Profile configs), explicit MD+Skills-only mode, zero auto-migration of live `v1` central library, and no speculative generic policy language.
  2. **Architecture & Dependency Principle Clarification:** Zero third-party runtime dependencies is a priority optimization goal for **AGC Core**, not an absolute product-wide constraint; GUI and Config/Trace/AI Adapters may adopt reasonable optional dependencies when mature components are simpler and more reliable across code volume, install/maintenance cost, license/privacy, compatibility, security boundary, user environment, and replaceability (without premature additions).
  3. **Track E Ordering & Scope (`D1 → D2 → E2-MVP → D3 → E1 / AI-min → E3`):** Suggested dependency sequence only (not blanket authorization). `E2-MVP` prioritizes existing Antigravity logs + the `T5` governance-miss case first, followed by Codex cross-harness verification (not all 4 parsers in v1), preserving `Declared`/`Resolved`/`Observed` and `E/M/U/NA/AU`.
  4. **AI Adapter Backend (`AI-min` / `E3`):** Prioritize user-authorized `codex exec` first and `omp` second (adjustable by capability/ToS/quota/evidence); never make Codex/OMP/any vendor an irreplaceable Core dep; logical roles may share one backend, while AI analysis != Independent Review `PASS` (not implemented in D1).
  5. **Residual Hardening Disposition:** Never reopen `V031-PREPR`, never bulk-merge/cherry-pick `3fc4ae0`, and never adopt `agc-release.py`. Route defects by ownership (`Agent Diagnostics -> D2 Adapter`; `Inspect-to-Install -> standalone Skills Manager fix`; `Bounded Preview -> GUI preview`; `HTTP Origin/CSRF -> standalone security fix`; `Manifest/Version -> actual install/release approach`; `Shutdown/Backup -> lifecycle module`), fixing within an active WP only when directly affecting that WP's correctness/security/acceptance and keeping unimplemented items marked unresolved.
  6. **Authorization Boundary:** Authorized D0 pure-docs PR merge to `main` (without deploying or modifying `v0.3-649cb90`) and subsequent independent `WP-D1-01` candidate PR only (zero D2/D3/E implementation authorization).
- **Rationale:** Balances Core simplicity and zero-dependency reliability with pragmatic adapter/UI reuse, keeps historical gates untouched, and establishes the minimal `WP-D1-01` neutrality scope before cross-agent or observability work.

## `D-020` — `WP-D1-01` Minimal Governance-Neutral Core (`agc-catalog/v2` + Optional `agc-profile/v1`)
- **Date:** 2026-12-12
- **Status:** `CANDIDATE_PR_READY (D1-PLAN L2 PASS 2/6; D1-PREPR L2 PASS 2/6 @ 319c90e8; NOT MERGED / NOT DEPLOYED)` (`feat/wp-d1-governance-neutral-core`)
- **Evidence Tier:** `E2`/`E3` (`docs/TRACK_D1_IMPLEMENTATION_PLAN.md`, `docs/VERIFICATION_TRACK_D1.md`, `34/34` unit tests `OK` outside sandbox)
- **Decision:** Implement minimal policy externalization across `agc_core`, `agc-wrapper.py`, `agc_studio`, and candidate `skills/agc-integration/SKILL.md` (`0.2.0`) while adding zero third-party dependencies and keeping `load_catalog(lib_dir, roots) -> (workflows, skills)` signature 100% compatible:
  1. `agc-catalog/v1` without `profile.json` / `--profile` preserves strict legacy `WORK_CLASSES` / `development-workflow` / `default-workflow` behavior and pre-D1 `agc-state/v1` snapshot compatibility.
  2. `agc-catalog/v2` + optional `<library>/profile.json` or `--profile PATH` (`agc-profile/v1`) separates resource inventory (`catalog.json`) from user classification, deterministic route matching, and safe `resolve_safe_path` `policy_docs` references (`SSOT`), with explicit `mode: "skills_only"` opt-in requiring only `task_id`.
  3. Missing/corrupt required profiles, `v1` + `profile.json` mismatches (`CATALOG_PROFILE_SCHEMA_MISMATCH`), `v2` missing both profile and explicit `skills_only` (`MISSING_PROFILE`), and traversal (`PATH_TRAVERSAL_BLOCKED`) fail closed unconditionally; `load_state` verifies profile/`policy_docs` SHA-256 drift (exit `3`) before task re-validation.
- **Boundary:** Live installation `v0.3-649cb90`, user rule entries, and historical `WP-03`/`V031-PREPR` gates remain untouched.

## `D-020b` — `WP-D1-01` Targeted Closure, PR #9 Merge, Controlled `v0.4` Deploy & Sequential `WP-D2-01` Authorization (2026-12-12)
- **Status:** `ACCEPTED`
- **Context:** Direct source inspection of PR #9 flagged three targeted items before merging `WP-D1-01`: unconditional personal-governance wording in `skills/agc-integration/SKILL.md` v0.2.0, missing canonical `path` + consumption/rebind guarantees for `policy_docs`, and unguarded `mode not in {...}` `TypeError` on unhashable JSON types (`list`/`dict`).
- **Decision:**
  1. Complete only those three targeted fixes on `feat/wp-d1-governance-neutral-core` (`9e4d26cf`) without expanding into general hardening, adding deterministic regression tests (`36/36` `OK`) and obtaining `D1-PREPR` Round 3/6 `L2 PASS` (`0C/0M/0m/1s`, shared `D1-PREPR` budget preserved).
  2. Squash-merge PR #9 into `main` with `--match-head-commit` protection and execute a minimal, controlled local `v0.4-<short_sha>` deployment reusing immutable release snapshots, `current` symlink, `~/.local/bin/agc`, `INSTALL_MANIFEST.json`, and Studio launchers while preserving `v0.3-649cb90` + rollback path, live `v1` catalog/lockfile, and all global configs untouched.
  3. After all 6 D1 deployment acceptance checks pass, initiate `WP-D2-01` (Minimal Universal Config Adapter: `Antigravity` <-> `Codex` bidirectional handoff, Reuse First evaluation including `Rulesync`, Personal Governance & Reviewer portability audit, and accurate Agent Diagnostics; candidate PR only, zero automatic merge or live global entry edits).

## `D-021` — `WP-D2-01` Minimal Config Adapter (`Antigravity` ↔ `Codex`), Harness Re-Verification & Honest 7-State Diagnostics
- **Date:** 2026-12-12
- **Status:** `CANDIDATE_PR_READY (D2-PLAN L2 PASS 3/6; D2-PREPR L2 PASS 2/6; NOT MERGED / NOT DEPLOYED)` (`feat/wp-d2-config-adapter`)
- **Evidence Tier:** `E1`/`E2`/`E3` (`docs/TRACK_D2_IMPLEMENTATION_PLAN.md`, `docs/PERSONAL_GOVERNANCE_PORTABILITY_D2.md`, `docs/VERIFICATION_TRACK_D2.md`, `45/45` unit tests `OK`)
- **Decision:**
  1. **Reuse-First Adapter (`agc_core/config_adapter.py`):** Adopt `rulesync` (`MIT`) delimited managed-block and drift-check patterns directly inside a minimal stdlib module (`0` new runtime deps, zero `agc_studio` imports) exposing `detect`, `locate`, `render`, `preview`, `deploy`, `verify`, and `restore` for `antigravity` (`agy`) and `codex`. Enforce explicit `--confirm`, fail-closed `NATIVE_OVERRIDE_SHADOWS_ENTRY` (`AGENTS.override.md`), `24 KiB` / `project_doc_max_bytes` (`32 KiB`) size caps, symlink & traversal rejection, BOM/CRLF preservation, `FOREIGN_ADAPTER_BLOCK` distinction, and `--force`-guarded backup restoration without ever mutating `config.toml`, `settings.json`, `auth.json`, or `INSTALL_MANIFEST.json`.
  2. **Harness-Change Re-Verification:** Update `load_state(..., expected_harness=...)` and `agc resolve/load --harness` (`agc_core/resolver.py`, `agc_core/cli.py`, `agc-wrapper.py`) to re-check `_check_harness_compat` across saved and recomputed catalog skills without `KeyError` on uncataloged snapshots, blocking `INCOMPATIBLE_HARNESS` handoffs before reusing prior `LOADED` state.
  3. **Honest 7-State Agent Diagnostics:** Remove the static `empirical_verified=True` claim in `agc_studio/diagnostics.py`, evaluate `not_installed` / `detected` / `configured` / `currently_verified` / `historically_verified` / `drifted` / `incompatible_or_unknown` uniformly across `antigravity`, `codex`, and `omp` via `agent-verifications.json` (written only by `verify --record --confirm`) and read-only manifest evidence, and align `agc_studio/static/app.js`.
  4. **Personal Governance & Reviewer Independence:** Add cumulative `filter_independent_reviewers(candidates, author_families)` (recording `INVALID_CANDIDATE`, `UNKNOWN_MODEL_FAMILY`, `AUTHOR_MODEL_FAMILY_CONFLICT`) and document the Agent-Neutral Core + Harness Overlay split, non-GPT reviewer matrix, and native Gemini Reviewer feasibility in `docs/PERSONAL_GOVERNANCE_PORTABILITY_D2.md` with proposed external diffs labeled `Pending User Authorization — NOT Applied`.
- **Boundary:** Live runtime `v0.4-36fad2e`, global `~/.gemini/config/GEMINI.md`, `~/.codex/AGENTS.md`, `Prj_Review`, `review-models.yaml`, and preserved historical gates (`WP-03`, Phase 4/5 `HOLD`, `V031-PREPR 8/8 BLOCKED`) remain completely untouched.

## `D-022` — `WP-D2-01` Targeted Closure, Confirmed Product Requirements Sync (`A–E`) & Controlled `v0.5` Authorization
- **Date:** 2026-12-12
- **Status:** `APPROVED_FOR_MERGE_AND_V05_DEPLOY (D2-PREPR L2 PASS 3/6 @ ead06762)` (`feat/wp-d2-config-adapter`, PR #10)
- **Evidence Tier:** `E1`/`E2`/`E3` (`docs/TRACK_D0_ARCHITECTURE_AND_REUSE.md` §10, `docs/PERSONAL_GOVERNANCE_PORTABILITY_D2.md`, `docs/VERIFICATION_TRACK_D2.md`, `46/46` unit tests `OK`, `D2-PREPR` R3 `PASS` `0C/0M/0m/5s`)
- **Decision:**
  1. **Targeted Closure (`1.1`–`1.3`):** Make `render_adapter` profile-neutral (adapting examples for `legacy_v1`, `v2` custom classification, and `skills_only`, moving global `--profile` before subcommands with shell-safe quoting, and delegating task semantics to the shared Integration Skill); separate static wiring verification (`wiring_verified` via `static_wiring`) from attested live execution (`currently_verified` only when `verification_level="live_execution"` + non-empty `evidence_ref` and full target/binary/CLI/release bindings match); and correct `docs/PERSONAL_GOVERNANCE_PORTABILITY_D2.md` on existing Antigravity/OMP wiring, symlinked `GEMINI.md` SSOT protection, incomplete Codex global inheritance without `COMMON_RULES`, `kimi_code` pool attribution, and cumulative artifact-author independence.
  2. **Confirmed Product Requirements Persistence (Requirements Only — Unimplemented):** Record Section A–E requirements (`Governance Onboarding` 3 modes with zero-AI `Preserve` & `Minimal Adaptation`; `Visual Profile Designer`; `Visual Workflow Designer` with edge-based semantics & single-authority invariant; `Isolated Optional Intelligence`; unified `AGC` product boundary) in `docs/TRACK_D0_ARCHITECTURE_AND_REUSE.md` §10 and `ROADMAP.md`. Zero new runtime code is implemented for A–E in D2.
  3. **Merge & Controlled `v0.5` Deployment Gate:** Only after targeted unit/integration verification and `D2-PREPR` Round 3/6 `L2 PASS` (same gate/budget, zero reset), squash-merge PR #10 with `--match-head-commit` protection and deploy `v0.5-<short_sha>` alongside preserved `v0.4-36fad2e`, keeping live `v1` central library, external `Prj_Review`, and global agent configs untouched. Next proposed (unstarted) work package is a bounded isolated personal governance cross-agent pilot (`D2-P`).

## `D-023` — `WP-D2-P` Isolated Personal Governance Cross-Agent Pilot & Migration Proposal (Not Applied)
- **Date:** 2026-12-13
- **Status:** `MERGED_PR_11 (@ 6bfef44; D2P-PLAN L2 PASS 1/3/6; PILOT-PREPR L1 PASS 1/3/6; D2P-PREPR L2 PASS 1/3/6 @ 4330c35fc5e2c206383bbe388ae06e5bc3f7a384; PRODUCTION MIGRATION NOT APPLIED; USER ACCEPTED 17/18 + BENIGN CODEX TUI CONFIG.TOML EXCEPTION)` (`feat/wp-d2p-personal-governance-pilot`)
- **Evidence Tier:** `E1`/`E2`/`E3` (`docs/WP_D2P_PILOT_PLAN.md`, `docs/VERIFICATION_WP_D2P.md`, `docs/PERSONAL_GOVERNANCE_MIGRATION_PROPOSAL_D2P.md`, `46/46` unit tests `OK`, `17/18` protected production baseline hashes byte-identical + benign interactive Codex TUI project-trust/NUX delta on `$HOME/.codex/config.toml`)
- **Decision:**
  1. **Recommend `Minimal Adaptation` (`COMMON_RULES.md` + Thin Overlays + Deterministic Assembler) Over `Preserve`:** Empirical Codex runs (`T1a`–`T2b`) showed `Preserve` leaves universal rules unloaded when simple Q&A short-circuits `agc` and leaks hardcoded global skill paths (`T1b`), whereas `Minimal Adaptation` keeps one editable SSOT (`COMMON_RULES.md`), deterministic entry generation (`GEMINI.md` `6,074` B `<= 24 KiB`, `AGENTS.base.md` `6,440` B, deployed `AGENTS.md` `7,856` B `<= 32 KiB`), and `0` forced software stages on non-development `resource-routing` (`$0` cash).
  2. **Cross-Harness Handoff, Non-Zero Budget & P1 Permission Boundary (`Test 3A`–`3D`):** Real `Antigravity -> Codex -> Antigravity` execution on `rate-limiter` (`9da0093`, `12/12` `unittest` `OK`) preserved cumulative `substantial_author_families: [google, openai]`, original requirements, and non-zero `PILOT-PREPR` Review Budget (`0/3/6 -> 1/3/6`) without reset. Codex invoked `omp` (`kimi-code/kimi-for-coding`, `L1 PASS`, `--tools read,grep,glob`) via interactive single-run P1 human `on-request` approval (`0` permanent `.rules` added, rejecting P2, `--add-dir ~/.omp/agent`, credential copying, and `auth-broker`), explicitly documenting that OMP tool filtering is not OS-level filesystem read-only isolation.
  3. **Retain Isolation Regression Cases & Defer Production Changes:** Preserve three empirical findings (`Preserve` global path leak, `agy` live global `GEMINI.md` overlap, Codex Seatbelt vs. OMP SQLite WAL conflict) as concrete regression inputs for future Basic Onboarding / Config Adapter / Trace Adapter work without expanding `agc_core/` or `agc_studio/` (`0` diffs vs. `main`). Any edits to `<PERSONAL_GOV_REPO>`, `$HOME/.codex/AGENTS.md`, or `$HOME/.local/share/agc/library/` remain `Pending User Authorization — NOT Applied`.

## `D-024` — `WP-D2-R` Native Integration Reliability & Non-Masking Permission Architecture
- **Date:** 2026-12-13
- **Status:** `MERGED_PR_12_AND_DEPLOYED_V051 (@ 23d89fe; v0.5.1-23d89fe LIVE; 4/4 POST-DEPLOY SESSIONS PASSED; 7/7 BASELINE HASHES INTACT; HOST SETTINGS UNTOUCHED)`
- **Evidence Tier:** `E1`/`E2`/`E3`/`E4` (`docs/WP_D2R_RELIABILITY_PLAN.md`, `docs/VERIFICATION_WP_D2R.md`, `48/48` unit tests `OK`, `D2R-PREPR L2 PASS 2/3/6`, and `.agc/evidence/wp-d2-r/v051_post_deploy_verification.json`)
- **Decision:**
  1. **Confirmed `agy 1.5.30` Root Causes:** macOS Seatbelt blocks terminal read/stat access outside the active workspace to `<AGC_HOME>` and external `read_only_source_roots`; `agc-wrapper.py` (`.is_file()`/`.is_dir()`) and `agc_core/resolver.py` (`.is_dir()`/`.is_file()`/`.exists()`/`os.path.lexists()`/`child.is_symlink()`/`_parse_profile`/generic `OSError`) masked `PermissionError` (`EACCES`/`EPERM`) as missing or invalid asset codes; native `read_file` rejects symlinked `<HOME>/.gemini/config/skills/...` while reading canonical `<PERSONAL_GOV_REPO>/skills/...`; session `permissions.allow` `read_file(<abs_path>)` maps strictly read-only into Seatbelt; and `--mode auto` evaluates single safe read-only `BypassSandbox: true` escalation cleanly without human prompts.
  2. **Minimal Governance-Neutral Fixes:** Preserve strict `ENOENT`/`ENOTDIR` vs. `PERMISSION_DENIED` (with `path` and remediation `hint`) vs. non-permission `IO_ERROR` separation across `examples/integrations/agc-wrapper.py` and `agc_core/resolver.py` (including optional `skills-lock.json`, `profile.json`, `policy_docs`, `state_path`, and `_collect_package_files` symlink `ENOENT`/`ELOOP`/`EIO` checks), plus explicit `iterdir()` scanning in `_scan_skill_root` (preventing Python 3.14 `Path.glob` silent skip on `chmod 0o000` skill subdirectories); update `skills/agc-integration/SKILL.md` (`0.2.2`) for uniform `discover`/`resolve`/`load` canonical-path recovery, strict read-only vs. `--save`/mutating retry boundaries, and fail-closed hard stops; document verified sufficient-scope optional read-only rules in `docs/INSTALL_AND_ROLLBACK.md` without modifying `agc_studio/`, `skills_manager.py`, or personal governance repos.
  3. **Controlled `v0.5.1` Deployment & Host Permission Acceptance (`2026-12-13`):** Squash-merged PR #12 (`main @ 23d89fec40668503d48d6dd56d8975e8b5d5284b`) and deployed `v0.5.1-23d89fe` locally preserving `v0.5-f66e70d` rollback. All `4/4` fresh `agy --mode auto --sandbox` post-deploy sessions (`E1`–`E4`, zero host permission edits, zero `.agents/` overrides) passed, `7/7` protected baseline hashes matched pre/post, and the user accepted keeping host `settings.json` untouched without adding the 4 optional global read-only rules (`docs/VERIFICATION_WP_D2R.md` Section 5 remains an optional reference only).

## `D-025` — Confirmed Product Architecture Boundaries (`A1`–`A4`) & Personal Governance Generalization Prep (`WP-D2-G`)
- **Date:** 2026-12-13
- **Status:** `MERGED_PR_13 (@ da376b2) & SUPERSEDED_TO_DEPLOYED_BY_D-026` (`docs/wp-d2g-product-architecture`)
- **Evidence Tier:** `E1`/`E2`/`E3` (`docs/WP_D2G_ARCH_AND_GOV_PLAN.md`, `docs/TRACK_D0_ARCHITECTURE_AND_REUSE.md` §11, `ROADMAP.md`, `docs/VERIFICATION_WP_D2G.md`)
- **Decision:**
  1. **Core vs. Non-Core Positioning (`A1`/`A2`, Requirements Only):** AGC focuses strictly on Governance across `Rules`, `Workflows`, `Skills`, `Profiles`, `Agents Integration`, and `Analytics` (retaining Basic Onboarding, Visual Profile Designer, Visual Workflow Designer, and Optional AI Intelligence) while staying governance-neutral. `Engineering Quality`, `Review Routing`, and `Resource Routing` remain Skills/Workflows (with companion YAML/configs managed alongside their owning resource), never standalone Core modules. Plugin, MCP Server, orchestration/session/workspace, standalone Agent/Subagent Definition platform, project architecture/business docs, DB/API contracts, and account/auth/permission management systems stay explicitly out of Core scope (reference-only, zero pre-built abstractions).
  2. **Global-First Multi-Agent Concurrency & Orca / T3 Code Coexistence (`A3`/`A4`, Requirements Only):** Compatible agents default to one-time global shared governance without project/host primary-agent lock-in; users may run arbitrary primary agents across projects, parallel worktrees, concurrent host instances (e.g., 2 `Antigravity` + 1 `Codex` + 1 `OMP`), and single-writer cross-agent handoffs, with optional `Preserve`-default project-level Rules. Add `Orca` and `T3 Code` as a dedicated future compatibility verification track (`UNSTARTED`): one lifecycle progression owner per work package across 3 modes (`AGC-led`, `external-led`, `skills_only`), non-overridable mandatory gates, subagent inheritance without restarting workflows, external completion != Independent Review `PASS`, non-resetting `Review Budget`, and passive CLI preservation (zero hard Workflow Engine or Orca/T3 module).
  3. **Personal Governance Generalization Candidate Boundary & Entry Naming (`Part B`):** Prepare `<PERSONAL_GOV_REPO>` generalization in an isolated worktree reusing `WP-D2-P` (`COMMON_RULES.md` + thin overlays + deterministic assembler + minimal `review-routing`/`workflow-routing` edits + OMP primary-vs-reviewer isolation + B5/B6 verification/rollback). Explicitly supersede the single-file `AGENTS.base.md` proposal from `docs/PERSONAL_GOVERNANCE_MIGRATION_PROPOSAL_D2P.md` §2/§5.1 with split generated targets `AGENTS.codex.md` and `AGENTS.omp.md` (and avoid generating root `AGENTS.md` inside `<PERSONAL_GOV_REPO>` to prevent project auto-load collisions). Incorporate evidence-backed 4-step startup-order, `<skills>` symlink avoidance, and anti-improvisation reviewer wording derived from sanitized `v0.5.1` production adherence-drift `Case E2-NEG-01` (retaining `Case E2-NEG-01` for future `E2-MVP` Governance Analytics and tracking runtime `Auto Compact` env-var inheritance separately from AGC, with zero `agc_core`/`agc_studio` changes). Keep `agc_core/`, `agc_studio/`, live `v1` catalog, host permissions, and live global governance entries (`GEMINI.md`, `~/.codex/AGENTS.md`, `~/.omp/agent/AGENTS.md`) completely untouched pending explicit user PR review and migration authorization.

## `D-026` — `WP-D2-G` Formal Global Governance Cutover, Accepted Harness Boundaries & Closure
- **Date:** 2026-12-14
- **Status:** `ACCEPTED_AND_CLOSED (PR #13 @ da376b2; PERSONAL GOV PR #19 @ d2dc462; LIVE GLOBAL ENTRIES DEPLOYED; PERSONAL GOVERNANCE GENERALIZATION CLOSED)`
- **Evidence Tier:** `E1`/`E2`/`E3`/`E4` (`docs/VERIFICATION_WP_D2G.md` §4, `.agc/evidence/wp-d2-g/post_cutover_assets_verification.json`, `.agc/evidence/wp-d2-g/post_deploy_acceptance_redacted.json`, `.agc/evidence/wp-d2-g/WP_D2G_MIGRATION_CHECKPOINT.json`)
- **Decision:**
  1. **Formal Cutover & Preserved Rollback Baseline:** Record final merged SHAs (`agateuu1234-bit/agent-governance-core` PR #13 @ `da376b2dd53e7342b92852d9015af00efc5558a8`; `<PERSONAL_GOV_REPO>` PR #19 @ `d2dc462327fa9685b8350b53ce82887c92675866` merged via `--match-head-commit 47a47ba83b00bf8a280cc91fabe57a9181ac4d44`), live global entry digests (`$HOME/.gemini/config/GEMINI.md` `9,517` B / `254353aa...`; `$HOME/.codex/AGENTS.md` `9,783` B / `737295ae...`; `$HOME/.omp/agent/AGENTS.md` `9,880` B / `005dcaab...`), `3/3 MATCH`, `7/7` unit tests, and preserved rollback baseline (`3f64ddb5164f80b48131c6ed80b9b3ec22343f9c` + `6/6` `0700`/`0600` backup at `<AGC_HOME>/backups/pre-personal-gov-generalization/`). Keep `AGC v0.5.1-23d89fe`, `Catalog v1`, central `skills-lock.json`, and `$HOME/.codex/config.toml` digest-verified unchanged, with host permissions and auth scope untouched by operator/coordinator policy (`credentials_or_auth_copied: false`, `$0.00` incremental cash spend).
  2. **Accepted Harness Boundaries & Non-Deterministic Analytics Input:** Accept full independent Review closure on Antigravity (`F1b` `L2 PASS 1/3/6`) and OMP (`F3c` nested `L1 PASS 1/3/6`) alongside pure global governance, TDD (`8/8`), and fresh `agc load` recovery on Codex (`F2a`–`F2c`), explicitly documenting that Codex non-interactive full independent Review delivery closure was not completed in this pass due to native `-s workspace-write` `.git` read-only Seatbelt enforcement and P1 interactive approval boundaries (`docs/VERIFICATION_WP_D2P.md` retains prior interactive P1 review evidence). Retain `Case E2-NEG-01` + post-deploy `F1b` regression pass as paired negative/positive-control inputs for future `E2-MVP` Governance Analytics, explicitly making **no** claim of deterministic guarantees for soft-governance adherence (`Skill Read != Followed`, `LOADED != PASS`).
  3. **Residual Items Recorded As-Is & Minimal Closure Boundary:** Record external pre-resume `$HOME/.gemini/antigravity-cli/settings.json` delta (`90d367a4...` -> `bb50acaf...`, `+130` B at `2026-12-14 08:59:26`, `0` AGC/gov/superpowers allow rules, `0` edits during Sections E–H), `7` historical `.agc/tasks/*.json` snapshots remaining `DRIFTED (exit 3)` untouched (`.agc/tasks/wp-d2-g.json` refreshed to `LOADED`), Codex native Seatbelt/P1 boundaries, and session-observed Reviewer quota pool status (`opencode-go` monthly `98%` used / `2%` remaining via `omp usage` snapshot) without expanding fix scope. Formally close personal governance generalization work; do **not** start `E2-MVP`, `D3`, or other feature work without separate user authorization.

## `D-027` — `E2-MVP` Closure, Controlled `v0.6-d4a8d47` Deployment & Next-Priority Governance Overhead Baseline
- **Date:** 2026-12-14
- **Status:** `ACCEPTED_AND_DEPLOYED_V06 (PR #15 @ e6fa260 & PR #16 @ d4a8d47 MERGED; LIVE v0.6-d4a8d47; WP-E2-0/1/2 CLOSED)`
- **Evidence Tier:** `E1`/`E2`/`E3`/`E4` (`docs/VERIFICATION_WP_E2_1.md`, `docs/VERIFICATION_WP_E2_2.md`, `.agc/evidence/e2-mvp-deploy/v06_post_deploy_verification.json`, `78/78` staged unit tests `OK`)
- **Decision:**
  1. **Formal Closure of `WP-E2-0`, `WP-E2-1` & `WP-E2-2`:** Accept `E2MVP-P2-PREPR` `L2 PASS (3/3/6)` (`05ef97b1`), `78/78` unit tests, PR #16 merge (`d4a8d47d9303542eac60880e547342b82e4d2def`), and all recorded non-blocking residuals including `Minor-6` in `_find_saved_snapshot_ref`. Sync PR #16 body post-merge to reflect the final `78/78` test suite and `3/3/6` Round 3 `PASS` without altering historical verdicts or triggering redundant code review.
  2. **Controlled `v0.6-d4a8d47` Deployment & Rollback Preservation:** Stage `v0.6-d4a8d47` (`installed_version: 0.6.0-e2-mvp-analytics`) from `main @ d4a8d47d9303542eac60880e547342b82e4d2def`, pass `78/78` candidate unit tests (`18.645s`) and isolated wrapper checks, back up `v0.5.1-23d89fe` assets under `<AGC_HOME>/backups/pre-v0.6-d4a8d47/`, execute atomic cutover (`current` -> `agc` wrapper `-P` -> `INSTALL_MANIFEST.json` -> Studio launcher metadata), and pass all live acceptance checks (`discover`, isolated `resolve`/`--save`/`load`, `skill list`/`verify`, `agc-studio` loopback `/api/overview`/`/api/skills`/`/api/agents` without disturbing running Studio instance, real Antigravity & Codex `trace`/`analyze` JSON/Markdown + mixed comparative with `HOME_PATH_HITS=0`, no-`--library` passthrough, and sandbox `PERMISSION_DENIED`/fail-closed checks). Preserve `v0.5.1-23d89fe` and all `16/16` protected baseline asset digests unchanged (`Catalog v1`, central skills, `<PERSONAL_GOV_REPO>`, 3 global entries, permissions, auth, and `9` `.agc/tasks/*.json`; `$0.00` cash).
  3. **Next Product Priority (`Governance Overhead Baseline`, Unstarted):** Prioritize controlled, small-scale reproducible A/B/C/(optional D) experiments reusing existing `E2-MVP` Analytics (same model, effort, task, and acceptance criteria; no new Benchmark platform, no governance file edits, no D3/OMP Adapter work started until separately authorized).

## `D-028` — `E2-MVP` Formal Acceptance & `WP-EFF-01A` Overhead Audit / `WP-EFF-01B` Design
- **Date:** 2026-12-15
- **Status:** `WP-EFF-01A_DONE_STOPPED_AT_DESIGN (E2-MVP CLOSED; WP-EFF-01B UNSTARTED)`
- **Evidence Tier:** `E1`/`E2` (`docs/WP_EFF_01A_OVERHEAD_AUDIT_AND_TRACE_ANALYSIS.md`, `.agc/tasks/wp-eff-01a.json`, `.agc/evidence/wp-eff-01a/`)
- **Decision:**
  1. **Formal `E2-MVP` Closure:** Accept `v0.6-d4a8d47` deployment and recorded non-blocking residuals without reopening any closed `E2-MVP` Review, Hardening, or refactor.
  2. **`WP-EFF-01A` Static & Historical Trace Audit:** Record verified live baseline (`v0.6-d4a8d47`, `<PERSONAL_GOV_REPO>` `main @ b6657dc` PR #20, `Catalog v1`, `29` native `agy` `<skills>` vs `24` `agc discover` skills), static 4-tier loading model across Baselines A/B/B2/C, 8-point duplication/bloat/friction evidence across 16 real local traces (including T0 `"你好"` `a829554f` Turn 1 `15,230` in / `113` out, Turn 2 `13,038` cache_read), and ranked candidate optimizations without editing any production governance, AGC Core, permissions, or auth (`$0.00` cash).
  3. **Boundary & Stop:** Deliver `WP-EFF-01B` minimal controlled experiment design (including blocking non-mutating isolation canary gate) and **STOP** awaiting user confirmation; do not execute `WP-EFF-01B` live model runs, apply optimizations, or start `D3`/`OMP Adapter` without separate authorization.

### D-029 — `WP-EFF-01B` Minimal Controlled Overhead Validation & `WP-EFF-02` Optimization Proposal
- **Date:** 2026-12-15
- **Scope:** `WP-EFF-01B` (`non-development` / `default-workflow`, branch `docs/wp-eff-01b-minimal-validation`)
- **Evidence Tier:** `E1`/`E2` (`docs/WP_EFF_01B_MINIMAL_VALIDATION_AND_EFF02_PROPOSAL.md`, `.agc/tasks/wp-eff-01b.json`, `.agc/evidence/wp-eff-01b/`)
- **Decision:**
  1. **Isolation Canary Gate Enforcement:** Stop Antigravity and Codex A/B/D arms without mutating production entries or copying auth (`codex debug prompt-input` 0-token canary proved `$CODEX_HOME/AGENTS.md` + host/plugin skills still inject under `project_doc_max_bytes=0`; `0` ChatGPT tokens spent). Execute minimal controlled `n=1` T1 (`Arms A/B/C/D`) only on `omp/19.1.1` (`kimi-code/kimi-for-coding`, `--thinking low`) after live T0 isolation canary (`+2.54%` 7d `kimi-code` quota, `$0.00` cash, `19/19` protected assets byte-identical).
  2. **Measured Findings & `WP-EFF-02` Proposal:** Record exact Turn-1 prompt deltas (`+1,994` vs `+1,775` vs `+999` `kimi-k2` tokens), pure AGC startup amplification (`C` `11` turns / `34,644` uncached / `315,125` total vs `D` `9` turns / `22,125` uncached / `216,100` total), live premature `review-models.yaml` read (`Arm D Turn 2`, `2,947` tokens), and `84.2%` compact `agc resolve` JSON savings (`1,900 -> 301` `kimi-k2` tokens). Rank 6 minimal `WP-EFF-02` candidates without weakening mandatory gates, Reviewer Priority, isolation, or post-compaction recovery.
  3. **Stop Gate:** **STOP** after committing `WP-EFF-01B` report & proposal; do not start `WP-EFF-02` implementation, modify governance/Core/permissions, or start `D3`/`OMP Adapter`/`AI Intelligence` until user confirmation.

### D-030 — `WP-EFF-02A` Minimal Governance Overhead Reduction (Candidate Branches & Proposals; Unmerged/Undeployed)
- **Date:** 2026-12-15
- **Scope:** `WP-EFF-02A` (`W2 — Standard`, `.agc/tasks/wp-eff-02a.json`), separated across `Prj_AGC` (`feat/wp-eff-02a-minimal-overhead`) and `<PERSONAL_GOV_REPO>` (`feat/wp-eff-02a-governance-loading` @ `6bda3e4`)
- **Evidence Tier:** `E1`/`E2`/`E3` (`docs/VERIFICATION_WP_EFF_02A.md`, `.agc/evidence/wp-eff-02a/toks_comparison.json`, `.agc/evidence/wp-eff-02a/arm_c_opt_metrics.json`, `83/83` `Prj_AGC` tests `OK`, `8/8` `<PERSONAL_GOV_REPO>` tests `OK`)
- **Decision:**
  1. **Compact CLI Projection Without Weakening Evidence or Snapshots:** Add optional `--compact` to `resolve` and `load` (`agc_core/resolver.py`, `agc_core/cli.py`), cutting `resolve` stdout by **`72.3%`** (`1,915 -> 531` `kimi-k2` tokens) and `load` stdout by **`78.5%`** (`1,223 -> 263` `kimi-k2` tokens) while keeping default full JSON, full `--save` snapshots, wrapper bootstrap `PERMISSION_DENIED` (`indent=2`), exit codes (`0/1/2/3`), `profile_sha256` mismatch detection, and conservative `analytics.py` `U`/`AU` semantics unchanged.
  2. **On-Demand Manifest/Stage Loading & Continuous-Session Deduplication (`<PERSONAL_GOV_REPO>` + `agc-integration` `v0.2.3`):** Clarify on-demand `review-models.yaml` reading immediately before an actual independent review, stage-based optional Superpowers loading, and continuous-session deduplication without static cache markers, leaving `Catalog v1` `required_skills`, Reviewer Priority, models/efforts, independence filtering, fallback, escalation, `Review Budget`, billing limits, and full recovery rules intact.
  3. **Proposals & Hard Stop Boundary:** Deliver concrete unapplied global-entry slimming diff (`-36%` to `-42%` across `GEMINI.md`/`AGENTS.codex.md`/`AGENTS.omp.md` while keeping normal startup `agc-integration/SKILL.md` reads) and `Catalog v2` `stage_required_skills` design proposals in `docs/VERIFICATION_WP_EFF_02A.md` awaiting separate authorization. Keep `v0.6-d4a8d47`, central `Catalog v1`, `<PERSONAL_GOV_REPO>` `main @ b6657dc`, live global entries, permissions, and auth untouched (`19/19` protected hashes verified, `$0.00` cash).

### D-031 — `WP-EFF` Integration onto `main @ a94719b` (`Phase 2A-R`) & Deployment-Status Reconciliation
- **Date:** 2026-12-22
- **Scope:** Isolated integration branch `feat/wp-eff-integration` (`main @ a94719b` + PR #17 `663e5fb` + PR #18 `d1077fb`, `W2 — Standard`)
- **Evidence Tier:** `E1`/`E2` (`89/89` unit tests `OK` in isolated temp `HOME`/`TMPDIR`, compact CLI positive/negative controls, local `engineering-quality` comparison vs `main @ a94719b`)
- **Decision:**
  1. **Clean Baseline Integration (`a94719b` + `#17` + `#18`):** Merge PR #17 (`docs/wp-eff-01b-minimal-validation @ 663e5fb`) and PR #18 (`feat/wp-eff-02a-minimal-overhead @ d1077fb`) onto `main @ a94719b` (`PR #19` Phase 2A-R) on isolated branch `feat/wp-eff-integration`, keeping `agc_core/resolver.py`, `agc_core/cli.py`, `agc_core/analytics.py` (hardened so terminal `DRIFTED`/`BLOCKED` after an earlier `RESOLVED` sets `resolution_complete: false` and `governance_current` from terminal payload, precluding false `aligned`/`E`), `agc_core/review_eval.py`, `agc_core/trace_adapter.py`, `skills/agc-integration/SKILL.md` (`v0.2.3`), conservative `U`/`AU` analytics semantics, full `--save` snapshots, and all historical review ledgers intact.
  2. **Historical Production Record vs. Undeployed Code Candidates:** Reconcile `PROJECT_STATUS.md`, `ROADMAP.md`, and `docs/ANALYTICS_E2_MVP.md` to separate the historical production record (`v0.6-d4a8d47` from `main @ d4a8d47` + `<PERSONAL_GOV_REPO> @ b6657dc`) from undeployed code candidates (`Phase 2A-R` `PR #19 @ a94719b` merged on `main`, `WP-EFF-01B` #17, `WP-EFF-02A` #18, `feat/wp-eff-integration`, and `<PERSONAL_GOV_REPO>` `feat/wp-eff-02a-governance-loading @ 6bda3e4`).
  3. **Unverified Live Items Disclosed & Delivery Boundary:** Record explicitly that live production paths (`~/.local/share/agc/...`) were untouched and not probed in isolated verification, and no new live `agy`/`codex`/`omp` LLM runs were executed on the post-PR #19 integrated branch. Keep `0` git push, `0` PR open/merge, `0` live deployment, and `$0.00` cash spend pending Coordinator decision after independent L2 Pre-PR integration review.
