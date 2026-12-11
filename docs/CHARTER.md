# Project Charter — Agent Governance Core (AGC)

## 1. Mission & Positioning

**Agent Governance Core (AGC)** is an open-source research and software engineering initiative aimed at establishing:

> **An agent-agnostic governance, workflow resolution and skill distribution layer for single-agent and multi-agent systems.**

AGC decouples governance logic from specific agent harnesses, model providers, and orchestrators so that single-agent and multi-agent workflows can:

1. Dynamically identify task domains, roles, risk levels, and active execution stages.
2. Select applicable governance policies, workflows, specialized skills, quality requirements, and review gates.
3. Distribute effective configurations to heterogeneous agent harnesses using native mechanisms where supported.
4. Verify actual runtime effectiveness, permission boundaries, and role isolation.
5. Support dynamic task switching within a single-agent session.
6. Support multi-agent delegation and recursive governance inheritance without privilege or budget escalation.
7. Support independently evolving, pluggable domain workflows.
8. Avoid duplicate installations, duplicate maintenance, redundant governance execution, and unnecessary context consumption.

## 2. Explicit Non-Goals

AGC does **not** intend to build (especially in v1 / MVP):

- A full standalone multi-agent orchestrator or generic job scheduling platform.
- A GUI, desktop application, or drag-and-drop workflow editor.
- A skills marketplace, model gateway, or proprietary agent runtime.
- An enterprise permission-management portal, cloud service, or SaaS.
- A large database or complex external state-machine engine.
- Exhaustive pre-built domain workflows or adapters for every possible harness upfront.

Where mature open-source tools or existing orchestrators already solve a capability reliably, AGC prioritizes reuse, composition, or extension over custom reimplementation.

## 3. Core Architectural Hypotheses (`UNVERIFIED` Baseline)

The following hypotheses frame AGC's research agenda. **None are treated as approved architecture until empirically verified.**

| ID | Hypothesis | Current Status | Key Verification Questions |
|---|---|---|---|
| **H1** | **Governance is separate from Orchestration.** Governance Library, Resolver, Governance Package, Harness Adapter, and Runtime Verification can be logically decoupled from task decomposition/scheduling/lifecycle (handled by Antigravity, Orca, T3 Code, etc.) without building multiple services or a new orchestrator. | `UNVERIFIED HYPOTHESIS (E0)` | Can existing orchestrators/coordinators invoke a thin governance resolution boundary cleanly without duplicating orchestration state? |
| **H2** | **Multi-scope Governance with Dynamic Re-resolution.** Governance spans Global, Project, Workspace/Worktree, Session/Role, and Task scopes; worktrees isolate files/writes rather than defining task type; task domain classification updates dynamically when task, role, risk, or scope changes while reusing valid prior resolutions. | `UNVERIFIED HYPOTHESIS (E0)` | How do native harnesses layer global/project/worktree/session configs, and where do precedence or mid-session reload gaps exist? |
| **H3** | **Open-ended Pluggable Workflow Discovery.** Domain workflows (Development, Marketing, Video, Research, Data Analysis, Operations, Documentation, etc.) can be declared via minimal `SKILL.md` / compatible metadata, discovered openly without a closed enum, fall back to a concise Default Workflow when absent, and preserve verified software dev W1/W2/W3 + Superpowers + review gates for development and mixed work. | `UNVERIFIED HYPOTHESIS (E0)` | Can `development-workflow` be cleanly separated from generic workflow routing without losing dev gates or causing discovery drift? |
| **H4** | **Central Logical Governance & Skill Library.** Single authoritative source per resource with origin/version/dependency/compatibility metadata, shared local reuse, lockfile/integrity verification for third-party skills, minimal copying, and an explicit 5-state lifecycle (`Stored` -> `Available` -> `Assigned` -> `Loaded` -> `Applied`) distinct from permission enforcement. | `UNVERIFIED HYPOTHESIS (E0)` | Which harnesses support explicit path referencing, on-demand loading, and disabling default discovery without copying files? |
| **H5** | **Minimal Verifiable Governance Package & LLM/Deterministic Split.** A compact, reference-based Governance Package (task/role/harness/workflow/skills/permissions/gates/evidence/budgets) can separate LLM semantic judgment (domain/workflow/skill selection) from deterministic verification (permissions, versions, required fields, gate state, integrity). | `UNVERIFIED HYPOTHESIS (E0)` | What is the minimum viable Governance Package contract, and what checks must remain strictly mechanical/deterministic? |
| **H6** | **Role-based & Recursive Governance Inheritance.** The same harness can assume distinct roles (Coordinator, Sub-coordinator, Executor, Developer, Researcher, Independent Reviewer, domain roles) with strict boundary isolation; child tasks inherit parent constraints without silently expanding permissions, scope, or review budgets, and reuse valid prior stage/review evidence without infinite recursion. | `UNVERIFIED HYPOTHESIS (E0)` | Can parent-child delegation contracts preserve review budgets, gate ownership, and read-only reviewer independence across harnesses? |
| **H7** | **Runtime Verification & Fail-Closed Security.** Markdown, `SKILL.md`, and prompts are instructions, not security controls; native permissions, sandboxes, tool allowlists, filesystem/network boundaries, read-only execution, context isolation, and drift detection must be empirically verified and fail closed when unmet. | `UNVERIFIED HYPOTHESIS (E0)` | Which harnesses genuinely enforce read-only/sandbox/isolation boundaries at runtime versus relying on advisory prompts or post-run audits? |

## 4. Target Agent Harnesses

- **Phase 1 Primary Targets:**
  1. **Antigravity CLI (`agy`)** — global `~/.gemini/config/`, project `.agents/`, custom agents, skills discovery, plan/sandbox modes, `stream-json` auditability.
  2. **Oh My Pi (`omp`)** — explicit skill loading, `--no-skills`/`--no-rules`/`--no-context-files`, `--config` overlay, `--append-system-prompt`, `--tools` restrictions, JSONL output.
  3. **Codex CLI (`codex`)** — `AGENTS.md`, native skills, project config, launch flags, environment isolation, sandbox modes.
- **Future Candidates (Post-Phase 1/3 evaluation only):** Claude Code, OpenCode, Kimi Code.

## 5. Mandatory Experimental Scenarios (`E01`–`E08`)

All core mechanisms must be evaluated through real, reproducible experiments in isolated environments (no mock-only or self-reported passes):

| Scenario | Focus | Core Verification Target |
|---|---|---|
| **E01** | Single-Agent Dynamic Routing | Sequentially execute simple software dev, non-dev marketing, video production, and mixed video+code tasks in one `agy` session; verify dynamic workflow/skill selection, Default Workflow fallback, and preserved dev gates without mutating global config. |
| **E02** | Central Skill Library | Isolated skill repository shared across harnesses; test existing-version reuse, explicit path refs, on-demand loading, version conflicts, missing skills/deps, incompatible harness, and avoiding redundant copies. |
| **E03** | Cross-Harness Governance Distribution | Antigravity as Coordinator dispatching distinct role tasks to `omp` and `codex`; verify classification, Governance Package, native adaptation, skill availability/loading evidence, permission boundaries, and verification. |
| **E04** | Concurrent Role Isolation | Two or more concurrent sessions (at least Developer + Independent Reviewer) in the same project/isolated testbed; verify no cross-session rule/skill pollution, no shared global overwrite, native write restriction on Reviewer, and independence. |
| **E05** | Recursive Delegation | Simulate and/or run `Coordinator -> Sub-coordinator -> Executor / Reviewer`; verify constraint inheritance, role boundaries, non-expansion of auth/budget, stage/evidence reuse, non-duplicated/non-omitted gates, blocked unauthorized delegation, and failure recovery. |
| **E06** | Pluggable Domain Workflows | Add a test Marketing or Video workflow in an isolated governance copy; verify discovery, applicability matching, skill selection, domain quality/review gates, independent update/removal, fallback to Default Workflow, zero core-rule edits, and mixed-task dev gates. |
| **E07** | Governance Conflict & Fail-Closed Behavior | Inject conflicts (project override of global gate, unauthorized upload skill, write tools assigned to Reviewer, child privilege escalation, missing skill, version mismatch, unsupported capability, missing review evidence, budget reset); verify mechanical checks fail closed and honestly document natural-language conflict limits. |
| **E08** | Session Recovery & Governance Drift | Verify new session, compaction recovery, task switch, agent switch, and governance version change; test effective config recovery, drift detection, approval/review state preservation, stale-overwrite prevention, and safe continuation or `BLOCKED`. |

## 6. Evidence Grading & Reproducibility Standard

AGC uses a strict 5-tier evidence scale:

- **E0 — Unverified:** Hypothesis, assumption, or unverified claim.
- **E1 — Documentation Claim:** Public README, docs, or CLI `--help` output.
- **E2 — Source-Level Audit:** Verified directly in upstream source code or local config files.
- **E3 — Runtime Execution:** Verified by running the actual tool/CLI in an isolated environment.
- **E4 — Representative End-to-End:** Verified end-to-end with realistic/representative governance fixtures, reproducible scripts, logs, and diffs.

**Mandatory Integrity Rules:**
- Important architectural decisions require **E3/E4** evidence whenever feasible.
- Mocks, static config generators, CLI flag presence, or agent self-attestations do **not** constitute evidence of runtime enforcement.
- Reproducible test scripts and sanitized fixtures are formal research deliverables and must be preserved in the repository (after stripping temporary caches, third-party source clones, and raw sensitive logs).

## 7. Security, Privacy & Independent Review

- **Public-Repo Data Minimization:** Never commit credentials, tokens, account IDs, private resource inventories, local machine/hardware specs, or raw unredacted session captures.
- **Production Non-Interference:** Never modify `~/.gemini/config/`, replace live global symlinks, or interfere with running production agent sessions.
- **Independent Adversarial Review:** All formal specs, plans, and PRs undergo independent read-only review per `review-routing`, explicitly challenging harness misunderstandings, dual-SSOT drift, permission illusions, gate omissions/duplications, over-engineering, and public-release readiness.
