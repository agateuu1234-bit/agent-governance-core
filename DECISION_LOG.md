# Decision Log — Agent Governance Core (AGC)

> Records material architectural, governance, licensing, and operational decisions with provenance, rationale, tradeoffs, and evidence tier.

---

## `D-001` — GitHub-First Branching & Non-Destructive PR Strategy
- **Date:** 2026-12-11
- **Status:** `ACCEPTED` (Governance Policy)
- **Evidence Tier:** `E2` (aligned with active `GEMINI.md` and `workflow-routing` V1.1.0)
- **Decision:** All work occurs on dedicated phase/task branches (starting with `phase0/init`), never directly on `main`. Required independent review (`review-routing` `PASS`) MUST be satisfied **before opening** (as well as prior to merging) formal development PRs, alongside explicit user authorization where gated.
- **Rationale:** Preserves auditability, clean rollback, and strict adherence to GitHub-first governance while keeping Phase 0–3 research branches cleanly separated from unapproved MVP integration.

## `D-002` — Public Repository Privacy & Scratch Isolation Policy
- **Date:** 2026-12-11
- **Status:** `ACCEPTED` (Security / Privacy Policy)
- **Evidence Tier:** `E2`
- **Decision:** `agateuu1234-bit/agent-governance-core` is public; therefore:
  1. Private baseline clones (including `[REDACTED-PRIVATE-RESEARCH-ARCHIVE]`) and temporary test runs reside strictly outside the Git working tree (e.g., conversation scratch or isolated `/tmp` directories).
  2. Public documents summarize verified technical conclusions in original wording with provenance; no verbatim dumps of private repos, raw logs, local home paths, emails, billing/account IDs, hardware specs, or `RESOURCE_INVENTORY.md` contents enter the repository.
  3. An automated privacy/secret regex scan runs before every commit/push.
- **Rationale:** Prevents accidental exposure of private infrastructure or sensitive records in a public repository.

## `D-003` — Permissive Open-Source License (`Apache-2.0`)
- **Date:** 2026-12-11
- **Status:** `ACCEPTED (Apache-2.0; LICENSE added)`
- **Evidence Tier:** `E1`/`E2` (`WP-01` SPDX & dependency compatibility audit)
- **Decision:** Both **`MIT`** and **`Apache-2.0`** passed `WP-01` ecosystem compatibility checks (`orca`, `t3code`, `rulesync`, `vercel-labs/skills`, `agentsmd/agents.md`, and `microsoft/agent-governance-toolkit` are `MIT`; `agentskills/agentskills`, `bernstein`, and `skill-canvas` are `Apache-2.0`; `cc-wf-studio` (`AGPL-3.0`) and unlicensed baselines `antigravity-review-routing`, `ed-orchestrate`, `AgentMakefile` remain strictly excluded from source copying). **`Apache-2.0`** is officially adopted and committed at [`LICENSE`](LICENSE) (explicit patent grant + clean bidirectional fit with `MIT` and `Apache-2.0` ecosystems).
- **Rationale:** Ensures zero incompatible copyleft or unlicensed code enters the public repository while locking a permissive Apache-2.0 baseline for open-source distribution.

## `D-004` — Prior Research Reuse & Non-Duplication Policy
- **Date:** 2026-12-11
- **Status:** `ACCEPTED`
- **Evidence Tier:** `E3`/`E4` (inherited from verified internal Governance Studio Research archive)
- **Decision:** Reuse prior verified findings (`rulesync v46.0.0` project-sync round-trip & `--global` symlink-refusal `STDERR` behavior, `vercel-labs/skills v1.10.1` lockfile behavior, `skill-buddy` `install()` symlink-flattening defect, `T08` lack of semantic conflict checks in static tools, and Markdown+YAML+Git SSOT retention) without re-running identical GUI-canvas or static-sync experiments. Focus AGC Phase 1–2 experiments on the unverified runtime governance layers: dynamic scoping/routing (`E01`), central skill 5-state lifecycle (`E02`), cross-harness distribution (`E03`), concurrent role isolation (`E04`), recursive delegation (`E05`), pluggable domain discovery (`E06`), fail-closed constraints (`E07`), and drift/recovery (`E08`).
- **Rationale:** Eliminates redundant test effort while respecting that rejecting a custom GUI Governance Studio does not settle AGC's runtime resolution and isolation questions.

## `D-005` — Research-Driven Gating & Mandatory Phase 3 Checkpoint
- **Date:** 2026-12-11
- **Status:** `ACCEPTED` (Authorization Boundary)
- **Evidence Tier:** `E2`
- **Decision:** Keep the repository minimal and documentation-focused through Phase 0 (`WP-00`). Do not create application source trees, monorepos, CLI/adapter frameworks, schemas, or databases before `WP-01` (Prior Art) and `WP-02` (Native Harness Experiments `E01`–`E08`) provide `E3`/`E4` evidence, and stop at the Phase 3 Architecture Decision Checkpoint for independent review and user approval before any Phase 4 PoC or Phase 5 MVP build.
- **Rationale:** Enforces YAGNI/KISS, prevents premature abstraction, and allows research evidence to dictate whether AGC should be a pure skill/pattern, lightweight tool, extension of an existing project, or `NO-GO`.

## `D-006` — `WP-01` Prior-Art Reuse vs. Build-Gap Finding
- **Date:** 2026-12-11
- **Status:** `ACCEPTED (RESEARCH FINDING — PENDING WP-02 E3/E4 VALIDATION)`
- **Evidence Tier:** `E1`/`E2` (`docs/PRIOR_ART_RESEARCH.md`)
- **Decision:** Confirm via 11-project evaluation that **no existing open-source tool already fulfills AGC's core goals** (dynamic per-task workflow/skill resolution, open-ended domain routing preserving dev gates, 5-state skill lifecycle verification, and recursive review-budget/evidence inheritance). Adopt a **Compose-and-Reuse** posture:
  1. Reuse `Agent Skills` (`SKILL.md` progressive disclosure) and `AGENTS.md` as primary artifact formats rather than inventing bespoke formats.
  2. Treat `orca` and `t3code` as orchestrator peers rather than rebuilding orchestration; reuse `t3code`'s `resolveRuntimeMode` and `AGT`'s `ScopeChain` monotonic narrowing semantics as design references.
  3. Do not treat fail-open CLI hooks (`agy`/`codex` subprocess hooks) or advisory Markdown as security boundaries where OS sandboxes or stripped tool allowlists are required.
- **Rationale:** Grounds `WP-02` experiments in real harness capabilities and prevents duplicating static file sync (`rulesync`), package installation (`vercel-labs/skills`), or orchestrator runtimes (`orca`/`t3code`).

## `D-007` — `WP-02` Empirical Harness & Deterministic Governance Split Findings
- **Date:** 2026-12-11
- **Status:** `ACCEPTED (PHASE 2 EMPIRICAL FINDING)`
- **Evidence Tier:** `E3`/`E4` (`docs/EXPERIMENT_REPORT.md`, `experiments/results/*.json`)
- **Decision:** Based on isolated runtime verification across `agy 1.5.28`, `omp/19.1.1`, and `codex-cli 0.171.0` (`P0`, `E01`–`E08`, zero live global config mutations):
  1. **Hybrid Split Is Mandatory:** LLM harnesses reliably classify dynamic domains (`E01`, `E06`), read explicit/skill paths (`E02`, `E03`), and execute multi-hop workflows (`E05`), **but** native harnesses do not enforce custom skill compatibility/dependency frontmatter (`E02`), monotonic delegation depth/budgets (`E05`), drift hashes (`E08`), or fail-closed conflict checks (`E07`). Therefore, AGC Phase 3 architecture MUST pair lightweight `SKILL.md` / `AGENTS.md` advisory routing with a strict deterministic validator and native containment (`codex -s read-only` OS write sandbox, `omp --tools=...` tool stripping, existing `agy ro-reviewer` profile + JSONL/diff observational audit).
  2. **Harness-Specific Guardrails Established:** `agy` fires `PreToolUse` (not `BeforeTool`, `P0` — though hooks fail open), terminates turns on denied `run_command` in `--mode plan --sandbox` (`E01`/`E02`), requires absolute paths in `ro-reviewer` (`E04`), and resolves external skills reliably via `--add-dir` (`E02`); `codex` still read `~/.codex/plugins/cache/` under `--ignore-user-config` (`E04`, cache suppression via `skip_host_skill_discovery` untested); `omp` exposes the strongest CLI flag suppression (`--no-rules --no-context-files --no-skills --no-tools --tools ...`) while remaining tool-omission rather than an OS filesystem sandbox.
- **Rationale:** Eliminates unverified assumptions before Phase 3 architecture selection (`WP-03`).

## `D-008` — Phase 3 Architecture Simplification (`Option B` `0.3.0`), `6 -> 8` Review Extension & Conditional Phase 4 PoC
- **Date:** 2026-12-11
- **Status:** `BLOCKED_AT_EXTENDED_CAP_8_OF_8`
- **Evidence Tier:** `E3`/`E4` (`docs/EXPERIMENT_REPORT.md`, `docs/ARCHITECTURE_DESIGN.md` `0.3.0`, `docs/ADR_AND_MVP_SCOPE.md`, `docs/PHASE3_REVIEW_AND_CHECKPOINT.md`, `experiments/scripts/verify_spec_vector_v03.py`)
- **Decision:** Following the Round 6 checkpoint (`6/6` automatic cap, `R6 REVISE`), user direction formalized **Option B (`0.3.0`)** as an **Agent Governance Resolution and Validation Layer**: passive Python `>=3.11` stdlib CLI (`agc resolve` primary entrypoint, `<= 600` LOC core-only Phase 4 PoC target with adapters/skill/tests tracked separately) paired with a shared **AGC Integration Skill**, trusted **Governance Library**, and minimal native harness entrypoints. Removed `v0.1` multi-writer CAS, root `reserve`/`consume` atomic budget ledgers, and mandatory executable launch binding in favor of single-owner sequential `review-routing` ownership, pre-dispatch per-gate `artifact_digest` freshness, and 3-dimensional separation (`Task Classification` vs `Execution Authority` vs `Risk/Review`). Adopted **`Apache-2.0`** ([`LICENSE`](LICENSE)). Round 7 (`CHANGES_REQUIRED`) closed R6 #1–#2; Round 8 (`8/8`, `CHANGES_REQUIRED`) closed R7 P2 #5 and stopped cleanly at `BLOCKED_AT_EXTENDED_CAP_8_OF_8`. Under targeted Phase 3 residual-closure authorization (zero Round 9, zero budget reset, Phase 4/5 unstarted), `R8-P1-01`–`R8-P1-04` were corrected and deterministically verified ([`docs/PHASE3_REVIEW_AND_CHECKPOINT.md`](docs/PHASE3_REVIEW_AND_CHECKPOINT.md) §11.5); independent closure remains unavailable within the exhausted `8/8` budget.
- **Rationale:** Matches AGC's core goal ("add governance capabilities to existing agents, not build another agent system above them"), preserves honest `BLOCKED_AT_EXTENDED_CAP_8_OF_8` status without converting self-tests or user direction into independent `PASS`, and maintains `$0.00` incremental spend.

## `D-009` — Recorded Future Product Direction (Central Skill Library, Future AGC Studio, Lightweight Governance State Persistence)
- **Date:** 2026-12-11
- **Status:** `RECORDED_FUTURE_DIRECTION (OUT_OF_CURRENT_CLOSURE_SCOPE)`
- **Evidence Tier:** `E1` (user product direction archived in `ROADMAP.md` for future authorized phases; zero premature design/code expansion now)
- **Decision:** Record three long-term product directions cleanly without adding current closure gates or premature implementation:
  1. **Central Skill Library:** One unified central install source referenced on demand by compatible agents (no `Agent x Skill` per-agent copy matrix as primary model, never deleting/overwriting/hijacking user skills, reusing mature skill tooling while allowing genuine harness dependency differences).
  2. **Future AGC Studio:** Optional future GUI sharing the same governance library and operational logic as the CLI (zero second SSOT, GUI not required to run for agents to use AGC, zero GUI work in Phase 3/4).
  3. **Lightweight Governance State Persistence:** Separate static governance resources, AGC-generated resolved output, and dynamic agent task state; no independent Memory System, database, AI-memory dependency, or CAS; future PoC evaluates optional per-project/per-task CLI output saving for persistent tasks (simple tasks remain stateless), `Project State`/`Work Package` reuse, resume/compaction verification (`reading != verifying authority`), and honest per-harness lifecycle hook limits.
- **Rationale:** Preserves product continuity in durable Git state while honoring strict KISS/YAGNI and current Phase 3 boundary constraints.

## `D-010` — Architecture Loop Closure (`WP-03` Held `BLOCKED`) & Narrow Minimal Integration Experiment (`EXP-MIN-01`)
- **Date:** 2026-12-11
- **Status:** `ACCEPTED (L2 REVIEW PASS — WP-03 HELD BLOCKED)`
- **Evidence Tier:** `E4` (`docs/MINIMAL_INTEGRATION_EXPERIMENT.md`, `experiments/results/minimal_integration_x01_x05.json`, `experiments/minimal_integration/test_agc_exp.py`)
- **Decision:** Stop refining the formal Phase 3 architecture specification (`WP-03` remains strictly `BLOCKED_AT_EXTENDED_CAP_8_OF_8`, `Rounds used: 8/8`, `CHANGES_REQUIRED`; formal Phase 4 `P01`–`P09` and Phase 5 MVP remain `HOLD`). Execute only a tightly scoped exploratory experiment (`EXP-MIN-01` on `research/minimal-integration`) testing whether `agy 1.5.29` in a normal isolated conversation (`--mode auto --sandbox`) voluntarily discovers `.agents/rules/agc-entry.md`, reads a shared `--add-dir` Integration Skill, runs a passive stdlib CLI (`agc_exp.py`, `168` non-comment lines), reads returned central Workflow/Skill `SKILL.md` files via `read_file`, switches domains dynamically (`X02`), handles zero-CLI-edit pluggable workflows (`X03`), and supports optional minimal JSON state save/load (`X04`) without modifying `~/.gemini/config/` (`339` targets unchanged). Note `X05` limitation honestly: `agy conversations compact` skips recent conversations (`<10m`), so true 256k LLM compaction remains unverified.
- **Rationale:** Validates the core passive-CLI + Integration-Skill single-agent user experience in real `agy` runs without prematurely resuming formal Phase 4 or bypassing `WP-03` gates.

## `D-011` — Real Governance Integration Experiment (`EXP-MIN-02`)
- **Date:** 2026-12-11
- **Status:** `ACCEPTED (L2 REVIEW PASS — WP-03 HELD BLOCKED)`
- **Evidence Tier:** `E4` (`docs/REAL_GOVERNANCE_EXPERIMENT.md`, `experiments/results/real_governance_exp_min_02.json`, `experiments/minimal_integration/test_agc_exp.py`)
- **Decision:** Keep `WP-03` (`BLOCKED_AT_EXTENDED_CAP_8_OF_8`, `8/8`, `CHANGES_REQUIRED`) and original Phase 4/5 (`HOLD`) frozen; extend `agc_exp.py` (`284` non-comment lines) incrementally with maintainer `catalog.json` + `--source-root`, standard Agent Skill support, duplicate-name blocks, `_resolve_safe_path` traversal/symlink-escape containment, canonical `cmd_load` path rebinding, and exit `3` (`DRIFTED`). Reference live `workflow-routing`, `engineering-quality`, `review-routing`, `resource-routing`, and `superpowers/verification-before-completion` read-only via `--add-dir` / `--source-root` without copying unlicensed files into the public repo (`339` live configs & governance SHA256 unchanged). Record both `E4` successes (`M01a/b/c`, `M01e t2`, `M02` auto-save & fresh-session recovery, `M03a` read-only `omp` Reviewer `PASS`, `M03b` `omp` worker, `M04` rule-conflict handling, `M05` `/compact` command continuity) and honest negative boundaries (`M01d` trivial-checklist skip, `M01e t1` skip, and `M05` true 256k auto-compaction `UNVERIFIED`).
- **Rationale:** Proves passive-CLI resolution + Integration Skill works against actual production governance & cross-agent read-only review without rebuilding formal `0.3.0` state machinery, while surfacing exact LLM trigger limits for minimal MVP design.
