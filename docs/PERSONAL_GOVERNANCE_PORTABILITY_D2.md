# Personal Governance & Reviewer Portability Audit (`WP-D2-01`)

- **Date:** 2026-12-12
- **Work Package:** `WP-D2-01` (`feat/wp-d2-config-adapter`)
- **Governance Scope:** Advisory design & audit only. **Zero** modifications were applied to live `~/.gemini/config/GEMINI.md`, `~/.codex/AGENTS.md`, `~/.omp/agent/AGENTS.md`, external `Prj_Review` assets, `review-models.yaml`, Superpowers, or native Sandbox/Permission configs.

---

## 1. Purpose

Personal governance assets in the user's private governance repository were originally authored around Antigravity (`agy`) conventions. To make those external assets portable across **Antigravity (`agy`)** and **Codex CLI (`codex`)** using the same AGC Core + Central Library without duplicating rules or hardcoding personal policy into AGC Core, this audit maps:

1. Harness-specific anchors currently embedded in external personal governance files.
2. A minimal **Agent-Neutral Core + Harness Overlay** split that preserves SSOT.
3. Concrete proposed diffs for external personal governance files (**Pending User Authorization — NOT Applied**).
4. Cross-harness **Reviewer Model-Family Independence**, non-GPT reviewer availability, and **Native Gemini Reviewer** feasibility.

---

## 2. Harness-Specific Anchors Observed in External Governance Assets

| External Asset (`$HOME` / external repo) | Observed Antigravity-Specific Anchors | Cross-Harness Impact on Codex CLI |
|---|---|---|
| Global `GEMINI.md` | References Hydrogen High/XHigh executor tiers (`Model="inherit"`, `"flash"`, `"pro"`), native subagent dispatch framing, and explicit `~/.local/share/agc/current/skills/agc-integration/SKILL.md` path. | Codex CLI runs single-agent or subagent threads under `$CODEX_HOME/config.toml` without Antigravity model tier names (`Hydrogen High/XHigh`). |
| `skills/workflow-routing/SKILL.md` | `W1/W2/W3` stage matrix names Superpowers skills, references Antigravity `280K Auto Compact` context recovery triggers, and mentions `OMP` reviewer notes alongside `.agc/tasks/` snapshots. | Core workflow stages (`W1/W2/W3`) and durable state (`PROJECT_STATUS.md`, `.agc/tasks/*.json`) are already harness-neutral; only compaction & native subagent tier phrases are Antigravity-specific. |
| `skills/review-routing/SKILL.md` | Orchestrator commands and escalation examples assume Antigravity coordinator invoking `omp` or subagents, with Antigravity-specific flag guidance (`--no-context-files`, etc.). | Orchestrator role can be played by Codex CLI (`codex exec` / interactive), provided Review Budgets are preserved across handoffs and author model families are tracked cumulatively. |
| `skills/review-routing/review-models.yaml` | Static `main_agent: Antigravity` (`google` family) and `antigravity_ultra` pool metadata assume Antigravity is always the sole author. | When Codex (`openai` family) is primary or co-author on an artifact, static `main_agent: Antigravity` alone fails to block `codex_*` (`openai`) self-review and needlessly conflates orchestrator with author family. |
| Superpowers skill tree | Installed under `~/.gemini/config/plugins/superpowers/skills` rather than Codex's native `$CODEX_HOME/skills/.system`. | Exposed to Codex cleanly through the AGC Central Library (`library/catalog.json` / `read_only_source_roots`) via `agc discover --harness codex` and canonical `SKILL.md` paths without duplicating files into `~/.codex/skills`. |

### Additional Runtime Differences Observed

- **Entry Precedence & Limits:**
  - Antigravity reads `~/.gemini/config/GEMINI.md` and project `.agents/rules/*.md` (`24 KiB` rule size limit; `agy 1.5.29` blocks symlinked custom skill bundles).
  - Codex CLI reads `$CODEX_HOME/AGENTS.override.md` > `$CODEX_HOME/AGENTS.md` and per-directory `AGENTS.override.md` > `AGENTS.md` > `project_doc_fallback_filenames`, subject to `project_doc_max_bytes` (`32 KiB` default).
- **Tool & Permission Mapping:**
  - Antigravity native subagents (`invoke_subagent`) map cleanly only on Antigravity; Codex CLI maps execution containment via `-s read-only` / `-s workspace-write` without changing user `config.toml`.
  - `agc_core.config_adapter.render_adapter` explicitly surfaces unmappable directives in `unsupported_directives[]` rather than silently rewriting behavior.

---

## 3. Minimal Agent-Neutral + Harness-Overlay Split

Rather than maintaining two parallel copies of personal governance Markdown (which violates SSOT and invites drift), personal governance stays organized as:

1. **Agent-Neutral Shared Layer (SSOT):**
   - Engineering & behavioral principles (correctness first, surgical changes, measurable acceptance criteria, honesty/verification discipline).
   - Workflow routing (`W1/W2/W3`, Stage gates, durable `PROJECT_STATUS.md` / `DECISION_LOG.md`, `.agc/tasks/<id>.json` save/load).
   - Model-family-independent review rule & fixed `Review Budget` (`0/6`, `2/6`, etc. carried untouched across harness switches).
   - Q&A short-circuit rule: trivial single-fact questions do not trigger governance workflows.
2. **Thin Harness Overlays (Pointer + Execution Mapping Only):**
   - **Antigravity Overlay:** `GEMINI.md` / `.agents/rules/agc-entry.md` points to Shared Integration Skill (`SKILL.md`) with `--harness agy`, Hydrogen tier mapping, and `invoke_subagent` delegation rules.
   - **Codex Overlay:** `AGENTS.md` managed block points to the **same** Shared Integration Skill (`SKILL.md`) and `~/.local/bin/agc` CLI with `--harness codex`, workspace sandbox conventions (`read-only` vs `workspace-write`), and `$CODEX_HOME` / `AGENTS.override.md` conflict awareness.

---

## 4. Proposed External Governance Diffs (**Pending User Authorization — NOT Applied**)

> [!NOTE]
> The unified diffs below target external private governance files and are **NOT applied** in `WP-D2-01`. They contain only structural pointer/portability adjustments and omit any proprietary policy prose.

### 4.1 Proposed Global Overlay Pointer Note (Codex `~/.codex/AGENTS.md` — Optional Global Entry)

Rendered cleanly via `agc adapter preview --agent codex --scope global`:

```diff
--- /dev/null
+++ b/.codex/AGENTS.md
@@ -0,0 +1,14 @@
+<!-- AGC:BEGIN adapter=codex scope=global rev=v1 -->
+## Agent Governance Core (AGC)
+
+- **Harness:** `codex` (`codex`)
+- **Shared Integration Skill (Read-Only SSOT):** `~/.local/share/agc/current/skills/agc-integration/SKILL.md`
+- **AGC CLI:** `~/.local/bin/agc`
+
+For substantive tasks, workflow transitions, or recovery after context loss:
+1. Read `~/.local/share/agc/current/skills/agc-integration/SKILL.md` first (preserve SSOT; never duplicate governance rules here).
+2. Run `~/.local/bin/agc discover --harness codex` and `~/.local/bin/agc resolve --task-json ... --harness codex` (or `~/.local/bin/agc load --state <snapshot> --harness codex` on handoff/recovery).
+3. Follow the resolved Profile, Workflow, Skills, and required Policy Docs directly from their canonical paths.
+4. Simple Q&A / trivial single-fact lookups do not require workflow invocation. Advisory AGC outputs are never authorization or Review PASS; native sandbox/permission settings remain unchanged.
+<!-- AGC:END -->
```

### 4.2 Proposed Minimal Diff in External `GEMINI.md` (Clarify Harness-Scoped Subagent Tiers)

```diff
--- a/GEMINI.md
+++ b/GEMINI.md
@@ -XX,4 +XX,6 @@
 ## 5. Resource & Context Discipline (Antigravity)
 
-- Default routine internal development subagents ... to Hydrogen High ...
+- **Antigravity Harness Overlay:** Default routine internal Antigravity subagents ... to Hydrogen High ...
+- **Other Harnesses (e.g., Codex CLI):** Retain native execution tiers; do not require Antigravity-only model tier aliases, and route cross-harness handoff through `agc load --state <snapshot> --harness <harness>`.
```

### 4.3 Proposed Minimal Diff in External `skills/review-routing/review-models.yaml` & `SKILL.md`

```diff
--- a/skills/review-routing/review-models.yaml
+++ b/skills/review-routing/review-models.yaml
@@ -1,4 +1,9 @@
 # Static default orchestrator hint only; independence MUST filter by
 # cumulative `substantial_author_families` recorded on the artifact/state.
 main_agent: Antigravity
+author_independence_rule:
+  mode: cumulative_author_families
+  filter_priority: highest
+  reset_budget_on_handoff: false
```

```diff
--- a/skills/workflow-routing/SKILL.md
+++ b/skills/workflow-routing/SKILL.md
@@ -XX,4 +XX,6 @@
-## Compaction & State Recovery
+## Cross-Harness Handoff & Context Recovery
+- Always preserve task `author_families` and active `Review Budget` in durable state (`PROJECT_STATUS.md` / task snapshot); run `agc load --state <snapshot> --harness <target>` on harness switch.
```

---

## 5. Reviewer Model-Family Independence & Candidate Assessment

### 5.1 Cumulative Author Exclusion (Implemented in `agc_core.config_adapter.filter_independent_reviewers`)

- **Core Invariant:** *Active Main Agent != Author Model Family*. An artifact touched substantially by Antigravity (`google`) and then handed to Codex (`openai`) accumulates `author_families = ["google", "openai"]`.
- **Budget Continuity:** Switching harnesses (`Antigravity -> Codex -> Antigravity`) keeps the exact same task `Review Budget` counter (`e.g., 0/6 -> 0/6` or `2/6 -> 2/6`); harness switches **never** reset review round limits.

### 5.2 Non-GPT Reviewer Candidates Confirmed Available Locally

Inspection of `review-models.yaml` (read-only) and local CLI toolchains confirms multiple non-GPT (`!= openai`) Reviewer candidates:

| Candidate ID | Model Family | Verified Backing Pool / Harness | Notes on Cross-Harness Use |
|---|---|---|---|
| `go_glm53` | `zhipu` | `opencode-go/glm-5.3` (`omp 19.1.1`) | Actively verified with strict read-only tools (`--no-context-files --no-rules --no-skills --no-tools --tools read,grep,glob`); independent of both `google` and `openai`. |
| `go_deepseek_v41_flash` | `deepseek` | OpenCode Go (`omp`) | Fast non-GPT L1/L2 candidate independent of `{google, openai}`. |
| `kimi_*` (configured entries) | `moonshot` | OpenCode Go (`omp`) | Non-GPT fallback independent of `{google, openai}`. |
| `agy_opus_55_high` | `anthropic` | `claude-opus-5-5-high` via Antigravity / Claude pool | Eligible against Codex (`openai`) and Antigravity (`google`) artifacts, provided Anthropic models were NOT substantial authors. |

All `codex_*` (`openai`) reviewers are deterministically rejected with `AUTHOR_MODEL_FAMILY_CONFLICT` whenever `"openai"` appears in `author_families`.

### 5.3 Native Gemini Reviewer Feasibility Assessment

Observed local Antigravity CLI capabilities (`agy models`, `agy agents`):

- Models present: `gemini-4-neon-high`, `gemini-4-hydrogen-high`.
- Read-only reviewer profile present: `ro-reviewer`.
- Conceptually viable CLI invocation:
  `agy --agent ro-reviewer -p "<audit prompt>" --model gemini-4-neon-high --mode plan --sandbox --output-format stream-json`
- **Strict Independence & Governance Constraints:**
  1. **Blocked for Google-authored artifacts:** If Antigravity (`google`) is in `substantial_author_families` (even as Phase 1 planner before a Codex handoff), a Gemini Reviewer (`google`) **MUST be excluded** (`AUTHOR_MODEL_FAMILY_CONFLICT`). It is ONLY eligible when non-Google agents (e.g., pure Codex `openai` or Claude `anthropic`) authored the artifact.
  2. **Workspace Read-Only Isolation:** Must remain constrained via `--agent ro-reviewer --mode plan --sandbox` and never invoke `agc` mutations.
  3. **D2 Decision:** Documented here as feasible under the above exclusion rule; **NOT** added to `review-models.yaml` in D2 and **zero** paid probes were launched.
