# Authoritative Requirements Baseline

> **Record Purpose:** Durable requirements, scope, constraints, and authorization record maintained per `workflow-routing` §6.
> **Provenance & Redaction Note:** Derived directly from the project initialization directive (2026-12-11). Private local paths, account details, and personal resource inventory specifics are excluded per public-repository data-minimization rules; no effective requirement, constraint, or boundary is altered or omitted.

---

## 1. Mission & Core Objectives

- **Project Name:** Agent Governance Core (AGC)
- **GitHub Repository:** `agateuu1234-bit/agent-governance-core` (Public)
- **Positioning:** An agent-agnostic governance, workflow resolution and skill distribution layer for single-agent and multi-agent systems.
- **Core Capabilities Required for Research & Design:**
  1. Dynamically identify task domain, role, risk level, and execution stage from actual tasks.
  2. Select applicable governance rules, workflows, specialized skills, quality requirements, and review gates.
  3. Distribute effective configurations to heterogeneous agent harnesses.
  4. Verify actual runtime effectiveness, permission boundaries, and role isolation.
  5. Support dynamic task switching within a single-agent session.
  6. Support multi-agent delegation and recursive governance.
  7. Support independently evolving, pluggable domain workflows.
  8. Avoid duplicate installation, duplicate maintenance, duplicate governance, and unnecessary context consumption.

## 2. Existing Baselines Required to Ingest & Reuse

1. **Active Governance Framework (`agateuu1234-bit/antigravity-review-routing`):**
   - Inspect effective `GEMINI.md`, `workflow-routing`, `review-routing`, `review-models.yaml`, `engineering-quality`, `resource-routing`, `agents/ro-reviewer.md`, Superpowers integration, persistent project state, work packages, session recovery, GitHub PR governance, and local symlink deployment.
   - Treat as a primary real-world test subject and reference baseline; do **not** modify or refactor the live production system.
2. **Prior Governance Studio Research (`[REDACTED-PRIVATE-RESEARCH-ARCHIVE]`):**
   - Read D01–D07, test logs, diffs, screenshots, sanitized fixtures, `PROJECT_STATUS.md`, and `DECISION_LOG.md`.
   - Reuse verified conclusions without mechanically duplicating completed experiments.
   - Generate sanitized, original technical summaries with provenance; **never** copy private repository contents verbatim into this public repository.
   - Do **not** treat the earlier rejection of a full custom Governance Studio GUI as a rejection of AGC.

## 3. Core Architectural Hypotheses to Validate (`H1`–`H7`)

1. **Governance vs. Orchestration (`H1`):** Logical separation between Governance Library, Governance Resolver, Governance Package, Harness Adapter, Runtime Verification, and Orchestrator. Reuse Antigravity, Orca, T3 Code, or other existing orchestrators rather than reimplementing one; avoid premature multi-service or heavy module splits.
2. **Governance Scopes (`H2`):** Evaluate Global, Project, Workspace/Worktree, Session/Role, and Task scopes (lifecycle, precedence, inheritance, conflict resolution, updates). Worktrees isolate execution/writes, not task types. Task domain classification must update dynamically upon material task/role/risk/scope changes while reusing valid prior resolutions.
3. **Open-ended Workflow Discovery (`H3`):** Pluggable, independently updatable domain workflows without a closed enum. Distinguish Development, Non-development, and Mixed Work strictly to determine software-engineering governance applicability. Mature domain workflows declare Applicability, Execution Stages, Required/Optional Skills, Quality Requirements, Review Gates, Cross-domain Requirements, and Role/Delegation Requirements via `SKILL.md` or minimal compatible metadata. Fall back to a concise Default Workflow + skills when no domain workflow exists. Preserve W1/W2/W3, Superpowers, Engineering Quality, and review gates for development and mixed tasks. Evaluate extracting `development-workflow` from `workflow-routing` in an isolated copy only.
4. **Central Governance & Skill Library (`H4`):** Single authoritative source where possible; origin/version/dependency/compatibility tracking; local shared reuse; version locking & integrity verification for third-party skills; minimal duplication/copying; no requirement to pre-install all skills everywhere; explicit distinction of `Stored`, `Available`, `Assigned`, `Loaded`, and `Applied` (none of which equals permission enforcement).
5. **Governance Package (`H5`):** Minimal, explainable, verifiable contract (evaluating candidate fields such as identity, workspace, role, harness, domains, workflow/stage, policy refs, skill refs, versions/deps, permissions, acceptance criteria, verification, gates/owners, existing approvals/evidence, delegation constraints, resource/budget limits) passing references/pinned versions rather than bulk file copies. Establish clear boundary: LLM handles semantic understanding/selection; deterministic mechanisms enforce permissions, versions, required fields, gate state, and integrity.
6. **Role-based & Recursive Governance (`H6`):** Separate Harness from Role (Coordinator, Sub-coordinator, Executor, Developer, Researcher, Independent Reviewer, domain roles). Executors run assigned stages rather than restarting project workflows; Independent Reviewers remain independent, read-only, and context-isolated. Child tasks inherit parent constraints without silently expanding permissions, authority, budgets, or scope; valid prior stage/review evidence is reusable; review budgets must never reset across splits/switches/recursion; mandatory gates have explicit owners and cannot be mutually assumed complete; prevent infinite recursion or redundant planning/review.
7. **Runtime Verification & Security (`H7`):** Markdown/SKILL.md/prompts are instructions, not security controls. Verify native permissions, sandboxes, tool allowlists, filesystem/network boundaries, read-only execution, context isolation, discovery/loading, precedence, drift, and runtime identity. Fail closed (`BLOCKED`) when a mandatory requirement cannot be reliably implemented or verified.

## 4. Target Harnesses & Mandatory Prior Art Research

- **Phase 1 Harnesses:** Antigravity CLI (`agy`), Oh My Pi (`omp`), Codex CLI (`codex`).
- **Subsequent Candidates:** Claude Code, OpenCode, Kimi Code (do not build all adapters upfront).
- **Harness Validation Dimensions:** Global/project/CWD/parent discovery, custom agents/roles, CLI/session config, skill manifests, explicit path refs, disabling default discovery, override/inheritance precedence, mid-run reload, multi-session isolation, native permissions/sandbox, headless/non-interactive invocation, and observable runtime evidence. Validate against installed versions, docs, and source — never extrapolate from `--help`/README alone or invent flags.
- **Mandatory Prior Art Search:** Agent Skills spec & progressive disclosure, `AGENTS.md`, `rulesync`, `vercel-labs/skills`, `AgentMakefile`, Orca native orchestration/plugins, T3 Code harness adapters & delegation, `ed-orchestrate`, Microsoft Agent Governance Toolkit, and related policy/harness/context/delegation projects. Verify actual existence, maintenance status, license, capabilities, and community demand/ecosystem overlap before designing custom solutions.

## 5. Mandatory Experimental Scenarios & Deliverables

- **Mandatory Scenarios:** `E01` through `E08` as specified in [docs/CHARTER.md](CHARTER.md#5-mandatory-experimental-scenarios-e01e08).
- **Expected Research & Design Deliverables (consolidatable to avoid artificial duplication):**
  1. Project Charter
  2. Prior Art & Ecosystem Research
  3. Harness Capability Matrix
  4. Native Harness Experiment Report
  5. Governance Scope & Inheritance Model
  6. Governance Package Design
  7. Skill Distribution Strategy
  8. Architecture Alternatives & Decision Record
  9. Security & Runtime Verification Model
  10. MVP Scope & Acceptance Criteria
  11. Reproducible Experimental Scripts & Fixtures
  12. Independent Review Results

### 5.1 Mandatory Independent Adversarial Review Challenges (§15)

All Phase 3 architecture proposals and subsequent milestones MUST be adversarially audited against these 14 governance challenges under `review-routing` (respecting model family isolation, tool restrictions, round budgets, and `PASS` / `BLOCKED` semantics):

1. Does the design misunderstand or overstate actual tested capabilities of target harnesses (`agy`, `omp`, `codex`)?
2. Does it implement genuine dynamic governance distribution rather than disguised static file copying?
3. Does it cleanly separate skill/task assignment (`Stored`/`Available`/`Assigned`/`Loaded`/`Applied`) from actual runtime permission enforcement?
4. Does it risk creating a competing second authoritative governance source alongside live setups?
5. Does it prevent task-level, session-level, and cross-role configuration pollution?
6. Does it prevent unauthorized constraint weakening, scope bypass, or privilege/budget escalation across scopes and recursive delegation?
7. Does it avoid duplicating existing workflows and redundant review loops across parent/child hops?
8. Does it retain mandatory software development and review gates (including on Mixed Work and ambiguous code scope)?
9. Does it avoid introducing an unnecessary execution engine or hidden orchestrator?
10. Does it overlook a simpler, more mature, directly reusable open-source solution?
11. Does it avoid premature schemas, adapter frameworks, or plugin system over-engineering?
12. Is it maintainable and strictly faithful to genuine `E3`/`E4` runtime evidence?
13. Is the repository ready for public release (privacy sanitization, permissive license audit, zero unlicensed/AGPL code copying)?
14. Does it demonstrate defensible technical differentiation and realistic scope bounds?

## 6. Design Constraints, Governance & Security Prohibitions

- **v1 Out of Scope:** Standalone orchestrator, generic scheduler, GUI/desktop app, drag-and-drop workflow editor, skills marketplace, model gateway, custom runtime, enterprise IAM portal, SaaS/cloud service, large DB/complex state machine, mass pre-built workflows, mass pre-built adapters.
- **Premature Complexity Ban:** Do not prematurely create complex directory trees, microservices, multi-package monorepos, plugin frameworks, or databases.
- **Language Policy:** Public README and core technical docs prioritize English; internal research notes/logs or user reports may use Chinese.
- **Zero-Modification & Isolation Prohibitions:**
  - MUST NOT modify or replace the active production governance framework or global symlinks.
  - MUST NOT temporarily overwrite real global agent configs or disrupt other running agent sessions.
  - MUST NOT compromise Independent Reviewer isolation or permissions.
  - MUST NOT use unverified experimental governance rules to downgrade reviews or bypass official governance for AGC itself.
  - MUST NOT upload secrets, credentials, tokens, cookies, private resource inventories, private project requirements, or unredacted sensitive logs to the public repository.
  - MUST NOT run unvetted third-party install scripts or send data to unauthorized APIs/services.
- **Cost & Resource Limits:** Prioritize existing resources/subscriptions; **incremental cash expenditure = `$0`**.

## 7. Authorization Boundaries & Mandatory Checkpoints

- **Authorized Now:** Public repository creation, workspace initialization, Phase 0, Phase 1, Phase 2, and Phase 3 research, isolated experiments, small test scripts, candidate comparisons, isolated technical PoCs where needed, and required independent reviews — autonomously without per-step user prompts.
- **Mandatory Stop & Consolidated Report Checkpoint (End of Phase 3):**
  Upon reaching the Phase 3 architecture decision gate, **STOP** and present a consolidated report covering:
  1. GitHub repository & branches
  2. Core research & experimental conclusions
  3. Verified core mechanisms
  4. Remaining open questions
  5. Recommended architecture & alternatives
  6. Reusable projects & components
  7. Minimum MVP scope
  8. GO / NO-GO recommendation
  9. Resource & maintenance costs
  10. Key security & compatibility limitations
  11. Independent Review results
- **Actions Prohibited Without Further Explicit User Authorization:**
  - Modifying or replacing the live governance framework.
  - Deploying AGC to production agent environments.
  - Merging unapproved formal development PRs.
  - Incurring additional paid costs.
  - Starting large-scale formal MVP implementation ahead of Phase 3 approval.
  - Developing an independent orchestrator or GUI.
