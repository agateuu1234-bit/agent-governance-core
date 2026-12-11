# Decision Log — Agent Governance Core (AGC)

> Records material architectural, governance, licensing, and operational decisions with provenance, rationale, tradeoffs, and evidence tier.

---

## `D-001` — GitHub-First Branching & Non-Destructive PR Strategy
- **Date:** 2026-12-11
- **Status:** `ACCEPTED` (Governance Policy)
- **Evidence Tier:** `E2` (aligned with active `GEMINI.md` and `workflow-routing` V1.1.0)
- **Decision:** All work occurs on dedicated phase/task branches (starting with `phase0/init`), never directly on `main`. No formal development PRs are opened or merged without required independent review (`review-routing`) and explicit user authorization where gated.
- **Rationale:** Preserves auditability, clean rollback, and strict adherence to GitHub-first governance while keeping Phase 0–3 research branches cleanly separated from unapproved MVP integration.

## `D-002` — Public Repository Privacy & Scratch Isolation Policy
- **Date:** 2026-12-11
- **Status:** `ACCEPTED` (Security / Privacy Policy)
- **Evidence Tier:** `E2`
- **Decision:** `agateuu1234-bit/agent-governance-core` is public; therefore:
  1. Private baseline clones (including `agent-governance-studio-research`) and temporary test runs reside strictly outside the Git working tree (e.g., conversation scratch or isolated `/tmp` directories).
  2. Public documents summarize verified technical conclusions in original wording with provenance; no verbatim dumps of private repos, raw logs, local home paths, emails, billing/account IDs, hardware specs, or `RESOURCE_INVENTORY.md` contents enter the repository.
  3. An automated privacy/secret regex scan runs before every commit/push.
- **Rationale:** Prevents accidental exposure of private infrastructure or sensitive records in a public repository.

## `D-003` — Permissive Open-Source License Evaluation (`MIT` vs `Apache-2.0`)
- **Date:** 2026-12-11
- **Status:** `UNDER EVALUATION (WP-01 AUDIT COMPLETE)`
- **Evidence Tier:** `E1`/`E2` (`WP-01` SPDX & dependency compatibility audit)
- **Decision:** Both **`MIT`** and **`Apache-2.0`** pass `WP-01` ecosystem compatibility checks: `orca`, `t3code`, `rulesync`, `vercel-labs/skills`, `agentsmd/agents.md`, and `microsoft/agent-governance-toolkit` are `MIT`; `agentskills/agentskills`, `bernstein`, and `skill-canvas` are `Apache-2.0`; `cc-wf-studio` (`AGPL-3.0`) is excluded; `antigravity-review-routing`, `ed-orchestrate`, and `AgentMakefile` have no `LICENSE` file and therefore cannot have source code copied into AGC. Defer final choice between **`Apache-2.0`** (explicit patent grant, clean bidirectional fit with both `MIT` and `Apache-2.0` tools) and **`MIT`** (dominant CLI/TS convention) to the Phase 3 Checkpoint (`WP-03`) once implementation footprint is decided.
- **Rationale:** Ensures zero incompatible copyleft or unlicensed code enters the public repository while tying final license selection to the approved Phase 3 architecture.

## `D-004` — Prior Research Reuse & Non-Duplication Policy
- **Date:** 2026-12-11
- **Status:** `ACCEPTED`
- **Evidence Tier:** `E3`/`E4` (inherited from verified Governance Studio Research `f6703c6`)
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
  1. **Hybrid Split Is Mandatory:** LLM harnesses reliably classify dynamic domains (`E01`, `E06`), read explicit/skill paths (`E02`, `E03`), and execute multi-hop workflows (`E05`), **but** native harnesses do not enforce custom skill compatibility/dependency frontmatter (`E02`), monotonic delegation depth/budgets (`E05`), drift hashes (`E08`), or fail-closed conflict checks (`E07`). Therefore, AGC Phase 3 architecture MUST pair lightweight `SKILL.md` / `AGENTS.md` routing with a small deterministic validator (`verify_contract` pattern) and native OS/tool containment (`codex -s read-only`, `omp --tools=...`, `agy ro-reviewer` + `stream-json` audit).
  2. **Harness-Specific Guardrails Established:** `agy` fires `PreToolUse` (not `BeforeTool`, `P0`), terminates turns on denied `run_command` in `--mode plan --sandbox` (`E01`/`E02`), requires absolute paths in `ro-reviewer` (`E04`), and resolves external skills reliably via `--add-dir` (`E02`); `codex` still touches `~/.codex/plugins/cache/` under `--ignore-user-config` unless host skill discovery is skipped (`E04`); `omp` exposes the strongest CLI isolation flags (`--no-rules --no-context-files --no-skills --no-tools --tools ...`).
- **Rationale:** Eliminates unverified assumptions before Phase 3 architecture selection (`WP-03`).
