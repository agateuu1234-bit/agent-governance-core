# Baseline Synthesis — Governance Framework & Prior Research

> **Purpose:** Consolidate the existing live governance baseline and sanitized conclusions from prior internal research so that AGC Phases 1–3 build directly on verified evidence without duplicating completed experiments.

---

## A. Active Governance Framework (`antigravity-review-routing`)

- **Public Baseline Repository:** `agateuu1234-bit/antigravity-review-routing`
- **Verified Reference Commit:** `6aab9a9b1094a7e2abf67661769a3c1f8e8ce3f1`
- **License Status:** No `LICENSE` file present in repository root (recorded for Phase 1 dependency/reuse licensing checks).
- **Role in AGC:** Read-only reference baseline and real-world test subject. **Not** modified or refactored by AGC.

### Key Components & Deployment Mechanism

| Component | Path in Reference Repo | Core Function |
|---|---|---|
| Global Rules | `GEMINI.md` | Engineering principles (Think Before Coding, Simplicity First, Surgical Changes, Goal-Driven Execution), resource/context discipline, autonomy & human-escalation rules, Superpowers + `workflow-routing` + `review-routing` binding, GitHub-first PR rules. |
| Workflow Routing | `skills/workflow-routing/SKILL.md` (V1.1.0) | Classifies development tasks into `W1` (Fast), `W2` (Standard), `W3` (Full); defines `MUST`/`OPTIONAL` stages & independent review gates; overrides stricter native defaults via `SHOULD` practices; specifies §6 persistent project state, work packages, start/resume, and session handoff. |
| Review Routing | `skills/review-routing/SKILL.md` | Risk classification (`L1` Lightweight, `L2` Deep, `L3` Flagship); heterogeneous model-family isolation; pool-based fallback; 3-soft / 6-auto / 8-user-extended round budgets; escalation for risk/dispute/stagnation; `PASS` / `CHANGES_REQUIRED` / `INSUFFICIENT` / `BLOCKED` verdicts; JSON/JSONL runtime event auditing. |
| Review Model Manifest | `skills/review-routing/review-models.yaml` (v1.8.2) | Coordinator manifest defining quota pools, tier candidates (`L1`/`L2`/`L3` + `escalation_candidates`), tool modes (`repository_read_only`, `text_only`), strict OMP `runtime_overlay` (disabling retry/fallback/compaction/memory/skills/rules), and `omp_review` / `agy_review` argv & audit contracts. |
| Engineering Quality | `skills/engineering-quality/SKILL.md` | Proportionate KISS/YAGNI/DRY/SOLID design, boundary validation, complexity/maintainability screening signals, and verification evidence requirements within existing stages. |
| Resource Routing | `skills/resource-routing/SKILL.md` (V1.0.0) | Requires consulting a private local resource inventory outside Git checkouts before resource-dependent planning; enforces Quality/Resource/Reuse First, Incremental Cost Last, and strict privacy isolation from reviewers. |
| Read-only Reviewer Agent | `agents/ro-reviewer.md` | Custom `agy` agent (`mainAgent: true`, `subagent: false`, `inheritMcp: false`, `excludeDefaultComponents: true`, `tools: [read_file]`) restricting tool schema for `agy_review`. |

**Deployment Mechanism:** Uses real local directories under `~/.gemini/config/` (so directory-scanning loaders do not skip symlinked directories) containing **file-level symlinks** pointing back to the cloned governance repository (`GEMINI.md`, `agents/ro-reviewer.md`, `skills/*/SKILL.md`, and `skills/review-routing/review-models.yaml`).

**Key Structural Observations for AGC:**
1. `workflow-routing` currently combines development stage classification (`W1`/`W2`/`W3`) with cross-domain §6 durable project state — directly motivating AGC's investigation into separating `development-workflow` from generic state/domain routing (`H3`).
2. `review-models.yaml` demonstrates an early pattern of a **coordinator-side manifest** carrying explicit harness argv/overlay/audit contracts rather than relying solely on markdown prompts (`H5`/`H7`).
3. `ro-reviewer.md` + `omp_review` highlight a real contrast between **structural tool stripping / CLI sandbox flags** and **post-run stream auditing** (`H7`).

---

## B. Sanitized Prior Research Synthesis (Governance Studio Research)

Prior internal research evaluated 16 open-source repositories (`E2` source audits + `E3`/`E4` isolated sandbox tests against sanitized copies of the governance framework) to determine whether an existing GUI/workflow tool could serve as an **Agent Governance Studio**.

> **Attribution & Scope Distinction:** The earlier research focused on **visual governance editing and tool selection** and rejected building a custom full GUI Governance Studio (`Option D`) in favor of `Markdown + YAML + Git` as SSOT plus read-only visualization (`Obsidian JSON Canvas`) and project-level sync (`rulesync`). That conclusion does **not** settle AGC's scope, which targets **runtime governance resolution, scoping, dynamic skill distribution, role/recursive inheritance, and verification**.

### Verified Open-Source Candidate Findings (Reused Baseline)

| Candidate | Version / Commit | License | Highest Evidence | Verified Technical Findings Relevant to AGC |
|---|---|---|---|---|
| `dyoshikawa/rulesync` | `v46.0.0` (`58a7ce7`) | MIT | **E4** | Supports project-level sync for `antigravity-cli`, `codexcli`, `kimi-code`, `omp`, `opencode`. Produced **0-diff** round-trip on `.agents/skills/` + `AGENTS.md` + companion `review-models.yaml`; `.omp` only folded long YAML `description` (`>-`) and trimmed blank line after frontmatter with zero body loss. Under `--global`, explicitly refused on `STDERR` to write through symlinks escaping target root — **critical caveat:** can still exit `0` when refusing, so automated gates must inspect `STDERR` (`Refusing to write`). Project-level distribution candidate; does not perform dynamic task resolution, runtime enforcement, or semantic conflict detection. |
| `vercel-labs/skills` | `v1.10.1` (`ebec9a7`) | MIT | **E3** | Discovered/installed test skills into shared `.agents/skills/` across 6 agent targets (`antigravity`, `antigravity-cli`, `codex`, `kimi-code-cli`, `pi`, `opencode`) and generated SHA-256 `skills-lock.json` (v2) + clean uninstall. Candidate building block for third-party skill version locking and integrity (`H4`), though not a runtime resolver or permission layer. |
| `xingkongliang/skills-manager` | `v1.45.0` (`c907d45`) | MIT | **E2** | Accurately distinguishes Antigravity runtime dir (`~/.gemini/antigravity/`) vs active config (`~/.gemini/config/skills/`), plus `.agents/skills/`, `~/.omp/agent/skills`, `~/.codex/skills`, `.kimi-code/skills`. Implements strong `TargetState` classification (`Absent`, `LinkToSource`, `ForeignLink`, `RealDir`) via `symlink_metadata()` to protect external symlinks. Skills-only; does not govern rules, workflows, or runtime enforcement. |
| `intellectronica/ruler` | `v0.3.46` (`1897a4c`) | MIT | **E2** | Enforces strong `lstat` symlink protection, but project-only, targets older `.agent/rules/` conventions, and lacks Kimi / global `~/.gemini/config/` coverage; largely superseded by `rulesync`. |
| `konnga/skill-buddy` | `v0.2.0` (`2bf11b9`) | MIT | **E4** | Multi-agent scanner (`Agy`/`Codex`/`OMP`/`Kimi`/`OpenCode`) and `gh`/`glab` PR workflow, **disqualified for formal deployment** because `SkillDirAdapter.install()` flattens file-level symlinks into regular copied files and strips unknown YAML frontmatter (e.g., `license`). Also failed semantic conflict detection (`T08` test fixture only triggered a structural bridge notice). |
| `alaturqua/skill-canvas` | `v0.4.0` (`989a40c`) | Apache-2.0 | **E4** | Lossless `SKILL.md` body round-trip and preserves companion files (`otherFiles`), plus parses `ro-reviewer.md` extra fields (`mainAgent`, `subagent`, `inheritMcp`, `excludeDefaultComponents`), though normalizing `tools` array to comma-separated string. Ignores `GEMINI.md`/`AGENTS.md` and multi-file dependency edges (`edges: []`). |
| `breaking-brake/cc-wf-studio` | CLI `0.2.2` (`a7bf24a`) | **AGPL-3.0** (root) | **E3/E4** | Canonical `workflow.json` dual-SSOT, no Markdown import, exports `.agent/skills/` (not `.agents/skills/`), rigid identifier regexes, AGPL-3.0 copyleft risk at root. Unsuitable as governance core. |
| `farion1231/cc-switch` | `v4.0.52` (`e34b91c`) | MIT | **E2** | SQLite SSOT oriented toward provider/MCP/prompt switching; creates dual-SSOT risk if allowed to manage Git-versioned governance. |
| `hubertlim/SkillForge` & `tabtab-ai/skill-flow` | `391af7e` / `c3aa4ae` | MIT / Apache-2.0 | **E4 / E2** | `SkillForge` corrupts Markdown headings/frontmatter and flattens graphs; `skill-flow` requires external paid LLM parsing and proprietary HTML anchors. Both disqualified. |
| `aignerdevelopment/harnessator` | `71a0dd4` | Apache-2.0 | **E2** | Early-stage (0★) Go CLI using `harnessator.toml` + lockfile + `git archive` read-only store + POSIX symlinks; conceptual prior art for `H4` store/pinning. |
| `microsoft/agent-governance-toolkit` | — | MIT | **E1/E2** | Python runtime zero-trust/policy/sandbox SDK; orthogonal to Markdown config UI, but **directly relevant to AGC Phase 1 prior-art analysis** for runtime enforcement (`H7`). |
| `github/gh-aw` | — | MIT | **E1/E2** | GitHub Actions agentic workflow compiler; CI execution platform rather than local cross-harness governance resolver. |
| `lasoons/AgentSkillsManager` & `awesome-skills/agent-skills-manager` | `f603f68` / `7c834a4` | MIT / **No License** | **E2** | Narrow `.agent/skills` VS Code extension or unlicensed `rsync --delete` script; disqualified. |

### Verified Cross-Cutting Technical Conclusions

1. **Markdown + YAML + Git must remain SSOT** for human-authored governance rules (`GEMINI.md`, `AGENTS.md`, `SKILL.md`, `review-models.yaml`); rigid JSON/DAG round-trippers lose conditional prose, tables, and review-budget semantics.
2. **File-level symlinks require `lstat` / `symlink_metadata()` discipline:** Naive installers overwrite file symlinks with regular files, silently detaching local deployment from the Git source.
3. **No tested config/sync tool detects natural-language semantic conflicts:** Static tools only validate filenames, syntax, or structural links; semantic contradictions (e.g., a project `AGENTS.md` overriding a global review gate) went undetected in `T08`.
4. **Native path conventions diverge across harnesses:** Antigravity uses `~/.gemini/config/` (active) vs `~/.gemini/antigravity/` (app runtime) vs project `.agents/skills/` (while older tools emit `.agent/skills/`). Codex uses `.codex/` + `.agents/skills/` + `AGENTS.md`; OMP uses `~/.omp/agent/`, `.omp/`, `--config`, `--no-skills`/`--no-rules`/`--no-context-files`; Kimi uses `--skills-dir` / `--agent-file` / `.kimi-code/`.

---

## C. Reuse & Non-Duplication Map (Prior Findings -> AGC Work)

| Topic | Already Verified (Do NOT Redo Mechanically) | Remaining Gap for AGC (Phases 1–2) |
|---|---|---|
| **`rulesync` & `vercel-labs/skills` static sync/lockfile mechanics** | **E3/E4 verified:** `.agents` 0-diff round-trip, `--global` symlink refusal (`STDERR` + exit `0` quirk), `skills-lock.json` v2 SHA-256 generation across 6 targets. | Evaluate how `rulesync` / `vercel-labs/skills` fit into AGC's dynamic Task/Session/Role resolution (`H2`/`H4`), or whether they only serve static project distribution. |
| **CLI discovery paths & help flags (`agy`, `omp`, `codex`)** | **E2/E3 verified:** Directory paths and CLI `--help` flags inspected; `omp` read-only review verified in prior WP-05 (`--no-skills`, `--no-rules`, `--no-context-files`, `--tools read,grep,glob`). | **Empirical runtime verification (`E01`–`E08`):** Live precedence when multiple scopes (`Global` + `Project` + `Worktree` + `Session`) coexist; mid-session task switching (`E01`); explicit skill path loading & disabling defaults in `agy`, `omp`, and `codex` (`E02`/`E03`); real multi-session isolation & write enforcement (`E04`); recursive delegation (`E05`); fail-closed gates (`E07`); drift & compaction recovery (`E08`). |
| **Static Markdown-to-DAG GUI editors** | **E3/E4 verified:** Evaluated 4 visual editors and established none safely edit complex governance Markdown. | Do not re-test GUI workflow canvas tools; keep AGC focused on governance resolution, skill distribution, and runtime verification. |
| **Runtime policy & delegation prior art** | `microsoft/agent-governance-toolkit` flagged at E1/E2 only; Orca, T3 Code, `AgentMakefile`, `ed-orchestrate`, `AGENTS.md` spec, and Agent Skills progressive disclosure not yet audited. | **Phase 1 (`WP-01`) priority:** Deep audit of runtime governance, orchestration adapters (Orca, T3 Code), delegation contracts, and Agent Skills / `AGENTS.md` specifications. |
| **Natural-language vs. mechanical conflict checks** | **E4 verified:** `skill-buddy` and `rulesync` do not detect semantic rule overrides (`T08`). | **E07:** Design and test deterministic mechanical fail-closed checks (missing skills, version mismatch, forbidden tool assignment, budget reset, unauthorized delegation) and clearly bound semantic checks. |
