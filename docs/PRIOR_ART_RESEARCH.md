# Prior Art & Technical Landscape Research (`WP-01`)

> **Phase:** Phase 1 — Prior Art & Ecosystem Research  
> **Evidence Baseline:** `E1` (public docs / help / issue metadata) and `E2` (source & specification inspection) as of **2026-12-11**  
> **Scope Rule:** This report documents verified capabilities, gaps, and license constraints of existing standards and open-source tools. It avoids speculative market sizing and preserves strict isolation from any private operational inventories.

---

## Executive Summary

Across 11 inspected projects, open specifications, and orchestrators, **the ecosystem has largely solved static rule file generation (`rulesync`), package-style skill installation (`vercel-labs/skills`), process-level orchestration (`orca`, `t3code`), and security/guardrail interception (`microsoft/agent-governance-toolkit`, `bernstein`), yet no inspected open-source tool provides AGC's core missing layer:**

1. **Dynamic per-task governance resolution** — classifying task domains, risk, roles, and workflow stages on the fly within or across sessions rather than syncing static project-wide markdown files at init time.
2. **Pluggable, domain-independent workflow discovery** — separating software engineering workflows (`W1/W2/W3`, Superpowers, quality/review gates) from non-development or mixed-domain workflows without locking into a closed taxonomy.
3. **5-state skill & policy observability** — distinguishing `Stored → Available → Assigned → Loaded → Applied` (and separating advisory instructions from deterministic enforcement).
4. **Role-based recursive governance & review-budget inheritance** — keeping coordinator, sub-coordinator, executor, and read-only independent reviewer contracts coherent across harnesses (`agy`, `omp`, `codex`) without silently expanding permissions or resetting review budgets.

Therefore, **AGC has genuine technical differentiation as a thin governance-resolution and contract-distribution layer**, designed to **compose with** existing orchestrators (`orca`, `t3code`, single-agent coordinators), existing sync/skill standards (`AGENTS.md`, `Agent Skills`), and optional security guardrails rather than rebuilding any of them.

---

## 1. Open Standards & Foundational Conventions

| Standard / Repo | Maintainer / License | Verified Scale / Activity | Core Mechanism | Governance Implications & Gaps |
|---|---|---|---|---|
| **Agent Skills Specification** (`agentskills/agentskills`, `agentskills.io`) | LF Projects / `Apache-2.0` (`E1`) | 28,061★, active (`pushed_at: 2026-11-04`) | Directory-based skill bundles centered on `SKILL.md` YAML frontmatter + **Progressive Disclosure** (only `name` & `description` injected at startup; body & supporting scripts loaded on demand). | Solves packaging and context efficiency at rest, but does **not** define cross-harness enforcement, dependency/version locking semantics, runtime loading verification (`Loaded` vs `Available`), or workflow/gate ownership. |
| **`AGENTS.md`** (`agentsmd/agents.md`) | Agentic AI Foundation (LF) / `MIT` (`E1`) | 25,956★, active (`pushed_at: 2026-09-10`) | Open markdown convention at repository/subdirectory roots for agent build, test, and coding instructions. Supported natively by `agy`, `omp`, and `codex`. | Provides a universal cross-harness instruction carrier, but remains an **unstructured advisory prompt** subject to directory size caps (e.g., 24 KB per file in `agy`, 32 KiB `project_doc_max_bytes` in `codex`), context bloat, and semantic override by prompts or nested files. |

---

## 2. Prior-Art Inventory & Evaluation Matrix

### 2.1 Master Comparison Matrix

| Project / Repo | Version / Ref | License | Stars / Activity (2026-12) | Primary Role | Reuse Potential for AGC | Core Gap vs. AGC Requirements |
|---|---|---|---|---|---|---|
| **`Teaonly/AgentMakefile`** | SHA `6a0a5304` (`E2`) | **None detected** (`E2`) | 5★, stale (`2024-10-17`) | C++ CLI + GNU Makefile prompt runner | **None** | Unrelated waterfall template runner for standalone translation/exam tasks; no cross-harness coding governance. |
| **`stablyai/orca`** | CLI `1.4.268`, repo `main` (`E1`/`E2`) | `MIT` (`E1`) | 173,762★, very active (`2026-12-11`) | Multi-agent workspace, worktree, terminal & structured-chat orchestrator | **High (Host / Orchestrator Peer)** | Orchestrates worktrees, tasks, DAGs, and worker launches (`worker-start`), and checks CLI capabilities (`acpStructuredAgentDefinition`). Does **not** dynamically resolve domain workflows (`W1/W2/W3`), review budgets, or 5-state skill lifecycles. |
| **`pingdotgg/t3code`** | `main` (`E1`/`E2`) | `MIT` (`E1`) | 96,175★, very active (`2026-12-11`) | Orchestration control plane & Effect-based provider adapters | **High (Reference Patterns / Orchestrator Peer)** | Strong `resolveRuntimeMode` / `resolveInteractionMode` monotonic narrowing in `delegatedTaskModes.ts` (`E2`). Yet `delegate_task` passes free-form `task` text + optional `role`/`isolation`; it has no governance resolver, skill distribution layer, or gate/evidence inheritance. |
| **`edmret/ed-orchestrate`** | SHA `1572c835` (`E2`) | **None detected** (`E2`) | 0★, recent (`2026-10-11`) | Skills-only role roster & harness bridge atop Orca | **Conceptual Reference Only (No code reuse — unlicensed)** | Demonstrates `.orchestrate/agents.json` role-to-harness mapping and deny-lists (`no-self-code`), plus practical harness pain points (`--dangerously-skip-permissions` for headless `agy`, `CLAUDE.md`/`GEMINI.md` bridging). Static init-time setup; no `omp`, no dynamic task routing, no budget/evidence tracking. |
| **`microsoft/agent-governance-toolkit`** (`AGT`) | `5.0.0`, SHA `1656992c` (`E1`/`E2`) | `MIT` (`E1`) | Active (`2026-12-11`) | Multi-runtime security guardrails, zero-trust mesh identity, and CLI hook packages | **Medium–High (Security Spec Patterns & Optional Guardrail Integration)** | `AGENTMESH-IDENTITY-TRUST-1.0.md` formalizes monotonic capability narrowing, `ScopeChain`, `max_depth`, and `trust_ceiling` (`E2`). CLI packages (`agy`, `codex`, `claude-code`, `opencode`, `copilot`) implement hook/MCP security guardrails, **not** workflow/skill resolution or review gates. |
| **`dyoshikawa/rulesync`** | `main` (`E1`) | `MIT` (`E1`) | 1,715★, very active (`2026-12-11`) | Unified CLI translating `.rulesync/` into tool-specific rule/skill/MCP files | **Medium–High (Static Projection / Adapter Reference)** | Solves project-level static file generation and parity across many harnesses. Does **not** perform runtime task classification, session/role switching, non-duplicating on-demand resolution, or runtime verification. |
| **`vercel-labs/skills`** | `main` (`E1`) | `MIT` (`E1`) | 43,165★, very active (`2026-12-11`) | Package manager CLI (`npx skills`) for installing & syncing Agent Skills | **Medium (Reference / Optional Installer Backend)** | Solves registry distribution and lockfiles for `SKILL.md` bundles. Does **not** handle governance scoping, role isolation, or distinguishing `Installed/Available` from `Loaded/Applied`. |
| **`sipyourdrink-ltd/bernstein`** | `main` (`E1`) | `Apache-2.0` (`E1`) | 1,221★, very active (`2026-12-11`) | Declarative policy-as-code orchestrator with signed tamper-evident run receipts | **Low–Medium (Receipt / Tamper-Verification Pattern)** | Compelling cryptographic audit/receipt pattern (`verify receipt`) and branch-safety guards, but embeds its own execution loop/SDD opinionation rather than acting as an orchestrator-agnostic governance resolution layer. |
| **`build-with-ai-hq/ai-coding-agent-governance`** | `main` (`E1`) | `MIT` (`E1`) | 0★, (`2026-10-28`) | Agent skill for enterprise rollout, gateway setup, MDM allowlists | **Low (Pattern Reference)** | Focuses on LLM gateway keys, MDM policies, and secret audits rather than per-task workflow/skill/role resolution across CLI harnesses. |
| **`antigravity-review-routing`** *(internal baseline)* | Baseline (`E2`, ref omitted) | **No `LICENSE` file** (`E2`) | Private/User baseline | Production Antigravity governance baseline (`workflow-routing`, `review-routing`, `resource-routing`, `engineering-quality`) | **Mandatory Baseline Test Target** | Proven W1/W2/W3 lifecycle, L1–L3 review pools, and state persistence, but coupled directly to Antigravity paths (`~/.gemini/config/`) and lacks cross-harness portability to `omp`/`codex`. |
| *Prior Governance Studio Candidates* *(from `WP-00` baseline)* | `skill-canvas`, `cc-wf-studio` (`E1`) | `Apache-2.0` / `AGPL-3.0` | Evaluated in `WP-00` synthesis | Visual skill/workflow UIs | **Excluded** (`cc-wf-studio` is AGPL-3.0; GUI out of scope) | Prior studio evaluation rejected custom GUI builders; `skill-canvas` concepts remain `Apache-2.0` compatible reference only. |

---

### 2.2 Detailed Profile Notes on Key Candidates

1. **`stablyai/orca` (`MIT`)**
   - Source inspection (`src/main/acp/session/acp-structured-agent-definitions.ts`, `docs/site/content/docs/cli/orchestration.mdx`, `config/scripts/skills/bundle-generation/skill-stub-composition.mjs`, `E2`) confirms Orca models per-agent transport capabilities (`ACP`, `approvalEnforcement: 'orca'`, per-worker `--model` and `--effort`, worktree isolation, and skill-stub composition blocks).
   - **Boundary with AGC:** Orca explicitly acts as the **Orchestrator** (Run, Tasks, Dispatches, worker spawning, terminal/chat panes, decision gates). Orca does not decide *which domain workflow*, *which quality/review gates*, or *which task-scoped skill subset* an agent should adopt—nor does it enforce cross-layer review budgets across recursive sub-tasks. AGC cleanly sits **above/beside** Orca as a pre-launch governance resolver and verification layer.

2. **`pingdotgg/t3code` (`MIT`)**
   - Source inspection (`apps/server/src/mcp/toolkits/orchestrator/tools.ts`, `apps/server/src/mcp/delegatedTaskModes.ts`, `packages/contracts/src/orchestratorMcp.ts`, `E2`) reveals clean Effect-based provider abstractions (`AntigravityAdapterV2`, `CodexAdapterV2`, `PiAdapterV2`, etc.) and a directly reusable **monotonic mode-narrowing rule**:
     - `resolveRuntimeMode(parentMode, requested, target)` compares numeric ranks (`approval-required: 0 < auto-accept-edits: 1 < auto: 2 < full-access: 3`) and fails with `runtime_mode_escalation_denied` if a child requests broader privileges than its parent (`E2`).
     - Similarly, `resolveInteractionMode` narrows `default` vs `plan`.
   - **Gap:** `OrchestratorMcpDelegateTaskInput` passes `{ task, target, title, role, isolation, mode, runtimeMode, interactionMode }` — there is no governance package schema, skill manifest binding, policy precedence check, or stage/review-budget inheritance.

3. **`edmret/ed-orchestrate` (No License)**
   - Inspection of `README.md`, `references/harness-agy.md`, `references/harness-codex.md`, and `references/no-self-code.md` (`E2`) surfaces concrete multi-harness integration lessons:
     - Uses `.orchestrate/agents.json` (`role -> harness + model + provider`) and renders a shared `AGENTS.md` team roster plus per-harness instruction bridges.
     - Documents practical friction: `agy` non-interactive headless invocations (`-p`) hanging or failing on prompts without permission modes, Antigravity's lack of per-directory `.claude/settings.json` parity, and Codex's `32 KiB` `project_doc_max_bytes` truncation limit on `AGENTS.md`.
   - **Why non-reusable directly:** No OSS license file (cannot copy code), static project-initialization model, and no runtime separation between instruction text and enforced permissions.

4. **`microsoft/agent-governance-toolkit` (`MIT`, v5.0.0)**
   - Source and spec inspection (`AGENTMESH-IDENTITY-TRUST-1.0.md`, `agent-governance-antigravity-cli`, `agent-governance-codex-cli`, `agent-governance-opencode`, `E2`) shows two distinct layers:
     - **Spec & SDK (`agentmesh` / `agent-control-spec`):** Formalizes zero-trust agent identity, `ScopeChain` delegation, `max_depth`, and `trust_ceiling` monotonic narrowing (§15 in `AGENTMESH-IDENTITY-TRUST-1.0.md`).
     - **CLI Harness Adapters:** Uses `SessionStart`, `UserPromptSubmit`/`BeforeAgent`, `PreToolUse`/`BeforeTool`, and `PostToolUse`/`AfterTool` command hooks plus bundled stdio MCP servers (`agt_policy_status`, `agt_policy_check_text`) to guard against prompt injection, secret exfiltration, and dangerous shell commands.
   - **Critical Operational Finding (`E2`):** Even Microsoft's own AGT READMEs document that CLI subprocess hooks in **Antigravity CLI** and **Codex CLI** **fail open** on runtime errors or 30-second timeouts unless externally managed, and Codex hooks require explicit trust approval (or `--dangerously-bypass-hook-trust`). Additionally, **AGT targets `ANTIGRAVITY_CLI_HOME/.antigravity/extensions/...` (`BeforeTool`)**, whereas local **`agy 1.5.28`** built-in docs specify **`~/.gemini/config/` and `plugins/<name>/hooks.json` (`PreToolUse`)** — an essential divergence to verify in `WP-02`.

---

## 3. Mapping Prior Art Against AGC Hypotheses (`H1`–`H7`)

| Hypothesis | What Prior Art Already Covers (`E1`/`E2`) | Remaining Unsolved Gap for AGC | Reuse / Design Stance |
|---|---|---|---|
| **`H1` Governance Separate from Orchestration** | `orca` & `t3code` handle worktrees, processes, and turns; `bernstein` mixes governance with its own execution loop. | Clean separation between orchestrator task dispatch and **domain/workflow/skill/gate resolution** without adding a new orchestrator. | **Build thin resolver/contract**, integrate via CLI/MCP/files with Orca, T3 Code, or single-agent coordinators. |
| **`H2` Dynamic Scopes & Lifecycle** | `agy`, `omp`, `codex` support Global → Project → Subdirectory layers; `rulesync` projects static project files. | **Task-level** and **Session/Role-level** dynamic re-resolution on task/risk transitions inside one conversation without mutating global defaults. | **Unexplored core differentiator.** Must test clean per-task / per-session injection mechanisms in `WP-02`. |
| **`H3` Open-Ended Workflow Discovery** | `antigravity-review-routing` proves W1/W2/W3 + Superpowers works well for SE; `agentskills.io` provides modular `SKILL.md`. | Decoupling `development-workflow` from core routing and supporting pluggable non-dev / mixed workflows with deterministic gate retention. | Extract & validate in an **isolated copy** during `WP-02` (`E06`), preserving production untouched. |
| **`H4` Central Library & 5-State Lifecycle** | `vercel-labs/skills` manages installing/syncing skill directories; `agy` has `skills.json`/`plugins.json` (`include_only`, `exclude`). | Distinguishing `Stored` → `Available` → `Assigned` → `Loaded` → `Applied` without copying every skill into every agent home directory. | Reuse `SKILL.md` standard + native explicit skill/plugin references where supported. |
| **`H5` Governance Package & Deterministic Split** | `t3code` `OrchestratorMcpDelegateTaskInput` defines launch contract fields; `bernstein` hashes run receipts; `AGT` models `ExecutionPolicy`. | Minimal task-level **Governance Package** binding domain workflow, stage, inherited gates, review budgets, and machine-checkable invariants. | Define minimal YAML/JSON schema in `WP-03` **only after** `WP-02` proves what each harness can actually enforce. |
| **`H6` Role & Recursive Delegation Inheritance** | `t3code` `resolveRuntimeMode` (`E2`) & `AGT` `ScopeChain`/`trust_ceiling` (`E2`) prove monotonic narrowing of execution privileges. | Inheriting **semantic governance state**: completed stages, review evidence provenance, and **non-resetting Review Budgets** across Coordinator → Sub-coordinator → Executor/Reviewer. | Reuse monotonic narrowing model from `t3code`/`AGT` spec; design minimal inheritance & budget checks in AGC. |
| **`H7` Runtime Verification & Fail-Closed Security** | `AGT` hooks guard tool inputs/outputs; `codex -s read-only` and `omp --tools=read,grep,glob` provide native sandboxes/tool allowlists (`E1`). | Distinguishing advisory Markdown compliance from **native sandbox/tool enforcement**, detecting config drift, and preventing hooks/prompts from failing open silently. | Verify every harness's real fail-closed behavior empirically in `WP-02` (`E04`, `E07`, `E08`). |

---

## 4. Community Pain Points & Ecosystem Evolution (`E1`)

Inspection of recent open issues/PRs in `dyoshikawa/rulesync`, `vercel-labs/skills`, `agentsmd/agents.md`, `stablyai/orca`, and `pingdotgg/t3code` reveals four active pain points across teams adopting multi-agent workflows:

1. **Fragmented Tool Formats & Drift (`rulesync` PRs #4024, #4174, #4190; `agentsmd/agents.md` discussions):** Every coding agent invents slightly different rule/plugin directories, leading to rule mismatch warnings and silent configuration drift when one project surface updates without others.
2. **Skill Sync & Provenance Friction (`vercel-labs/skills` issues #3043, #3048, #3056):** Users report fragile symlinks/updates when syncing skills across tools and request third-party security/audit indexing (`skills.sh` Snyk audit requests) before trusting community skills.
3. **Context Bloat & "Rule Pile-up":** Packing every guideline into root `AGENTS.md` / `CLAUDE.md` degrades instruction following and collides with hard truncation caps (`24 KB` per rule file and `20k` token rule budget in `agy`, `32 KiB` in `codex`).
4. **Orchestrators Lack Governance State (`orca`, `t3code`):** Both leading open-source orchestrators actively invest in cross-CLI protocol adapters (ACP, Codex app-server, Antigravity, Pi) and basic sandbox/approval ceilings, leaving workflow selection, role-scoped skill loading, and multi-hop review budgets outside the orchestrator layer.

*(No unverified market-size or willingness-to-pay claims are made here.)*

---

## 5. License Compatibility Audit (`MIT` vs. `Apache-2.0`)

Per Mission §2 and `D-003`, all candidate components and standards were checked for SPDX license compatibility:

| Candidate / Standard | SPDX License | Compatible with `MIT` AGC? | Compatible with `Apache-2.0` AGC? | Audit Note |
|---|---|---|---|---|
| `agentskills/agentskills` | `Apache-2.0` | Yes (format/spec) | Yes | Apache-2.0 grants explicit patent license. |
| `agentsmd/agents.md` | `MIT` | Yes | Yes | Fully permissive. |
| `stablyai/orca`, `pingdotgg/t3code`, `dyoshikawa/rulesync`, `vercel-labs/skills`, `microsoft/agent-governance-toolkit` | `MIT` | Yes | Yes | Any MIT code snippets/adapters can be consumed under both MIT and Apache-2.0 (retaining copyright/MIT notice). |
| `sipyourdrink-ltd/bernstein`, `skill-canvas` | `Apache-2.0` | Careful if linking/vendoring Apache-2.0 code into pure-MIT distribution; fine in combined Apache-2.0 repo | Yes | `Apache-2.0` is compatible **into** `Apache-2.0` cleanly, whereas pure `MIT` repos embedding `Apache-2.0` dependencies expose downstream users to `Apache-2.0` patent/notice clauses anyway. |
| `antigravity-review-routing` | **Missing `LICENSE` file** (`E2`) | **Needs explicit licensing by owner before code copying** | **Needs explicit licensing by owner before code copying** | Authoritative local test baseline only; do not vendor code into public repo unless licensed. |
| `edmret/ed-orchestrate`, `Teaonly/AgentMakefile` | **Missing `LICENSE` file** (`E2`) | **No code reuse allowed** | **No code reuse allowed** | All Rights Reserved by default under copyright law; treat strictly as architectural ideas only. |
| `cc-wf-studio` *(prior baseline)* | `AGPL-3.0` (`E1`) | **Incompatible — Excluded** | **Incompatible — Excluded** | Rejected cleanly. |

### Preliminary License Recommendation (`D-003` Update)
- Either **`MIT`** or **`Apache-2.0`** is viable for AGC infrastructure; **`Apache-2.0`** offers explicit patent protection and direct bidirectional compatibility with both `MIT` (`orca`, `t3code`, `rulesync`, `AGT`) and `Apache-2.0` (`agentskills`, `bernstein`), while **`MIT`** matches the widest CLI/TypeScript tooling convention (`rulesync`, `vercel-labs/skills`, `t3code`, `orca`). Final license selection will be anchored with the MVP stack decision at the **Phase 3 Checkpoint**.
