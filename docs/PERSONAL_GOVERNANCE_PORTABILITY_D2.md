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

## 2. Current Local Integration Baseline & Harness-Specific Anchors

### 2.1 Existing Local Agent Entry Baseline (Read-Only Observation)

| Agent / Harness | Live Entry Path | Current Baseline Status | Important Architectural Boundary |
|---|---|---|---|
| **Antigravity (`agy`)** | `~/.gemini/config/GEMINI.md` (symlink -> external personal governance `GEMINI.md`) | **Already wired to AGC** (`direct canonical ~/.local/share/agc/current/skills/agc-integration/SKILL.md`). | Symlink preserves external personal governance SSOT. `config_adapter.py` intentionally rejects symlinks (`SYMLINK_TARGET`) on mutation; future `GEMINI.md` edits must go through external repo PRs without breaking the symlink into a regular file. |
| **OMP (`omp`)** | `~/.omp/agent/AGENTS.md` | **Already wired to AGC** (`4,823` bytes role-aware normal-agent entry). | Read-only Reviewers suppress context/rules via `--no-context-files --no-rules --no-skills --no-tools --tools read,grep,glob` and never invoke AGC. |
| **Codex CLI (`codex`)** | `~/.codex/AGENTS.md` | Currently `0` bytes (not wired globally; pending future user review/pilot). | Adding only a minimal AGC pointer block to `~/.codex/AGENTS.md` does **NOT** automatically inherit universal personal rules currently living inside external `GEMINI.md` (`COMMON_RULES` + overlay split is required first). |

### 2.2 Harness-Specific Anchors Observed in External Governance Assets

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

> [!IMPORTANT]
> Deploying ONLY this pointer block in isolation does **NOT** make Codex inherit the universal personal engineering, workflow, resource, or review rules currently residing inside `GEMINI.md`. A full global personal migration requires applying the **Common Core + Overlay** split (§4.2–§4.3) after isolated pilot verification.

```diff
--- /dev/null
+++ b/.codex/AGENTS.md
@@ -0,0 +1,16 @@
+<!-- AGC:BEGIN adapter=codex scope=global rev=v1 -->
+## Agent Governance Core (AGC)
+
+- **Harness:** `codex` (`codex`)
+- **Shared Integration Skill (Read-Only SSOT):** `~/.local/share/agc/current/skills/agc-integration/SKILL.md`
+- **AGC CLI:** `~/.local/bin/agc`
+
+For substantive tasks, scope/domain shifts, or recovery after context loss:
+1. Read `~/.local/share/agc/current/skills/agc-integration/SKILL.md` first and follow its task-input, on-demand discovery, proportionate `--save`, and recovery rules (preserve SSOT; never duplicate governance rules here).
+2. Invoke `~/.local/bin/agc` with `--harness codex` as directed by the Integration Skill:
+   - Resolve: `~/.local/bin/agc resolve --harness codex --task-json '<task-json-per-active-profile>'`
+   - Discover (on demand): `~/.local/bin/agc discover --harness codex`
+   - Recover / handoff: `~/.local/bin/agc load --state <snapshot> --harness codex`
+3. Follow the resolved Profile, Workflow, Skills, and required Policy Docs directly from their canonical paths.
+4. Simple Q&A / trivial micro-tasks do not require workflow invocation. Advisory AGC outputs are never authorization or Review PASS; native sandbox/permission settings remain unchanged.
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

### 5.1 Cumulative Author Exclusion (`agc_core.config_adapter.filter_independent_reviewers`)

- **Core Invariant (`Harness != Model Family`):** *Reviewer Model Family != Any Actual Substantial Author Model Family of the Artifact Under Review*. A planning harness is added to `author_families` **only when** it substantively authored or shaped the specific artifact/design being reviewed; conversely, an artifact touched substantially by Antigravity (`google`) and then handed to Codex (`openai`) accumulates `author_families = ["google", "openai"]`.
- **Budget Continuity:** Switching harnesses (`Antigravity -> Codex -> Antigravity`) keeps the exact same task `Review Budget` counter (`e.g., 0/6 -> 0/6` or `2/6 -> 2/6`); harness switches **never** reset review round limits.
- **Integration Boundary:** `filter_independent_reviewers` is verified deterministically via unit tests inside `Prj_AGC`; this **does NOT mean** external personal `review-routing` is already integrated with automated `author_families` tracking or that a live multi-model independent review has been exercised in D2.

### 5.2 Non-GPT Reviewer Candidates Confirmed in Authoritative `review-models.yaml` (`1.8.2`)

Inspection of external `review-models.yaml` (`1.8.2`, read-only) shows the configured `L1`/`L2`/`L3` candidate matrix and actual provider/quota pool bindings:

| Tier | Non-GPT / Non-Google Candidates | Model Family | Authoritative Provider / Quota Pool | Notes on Cross-Harness Use |
|---|---|---|---|---|
| `L1` | `go_deepseek_v41_flash` (`deepseek-v4.1-flash`) | `deepseek` | `opencode-go` / `opencode_go` | Independent of `{google, openai}`. (`L1` OpenAI candidate `codex_luna_low` is excluded whenever `"openai"` is an author.) |
| `L1` | `kimi_k28_low` (`kimi-for-coding`, effort `low`) | `moonshot` | `kimi-code` / `kimi_code` | Uses **`kimi_code`** subscription pool (distinct from `opencode_go`); independent of `{google, openai}`. |
| `L2` | `go_glm53` (`glm-5.3`, effort `high`) | `zhipu` | `opencode-go` / `opencode_go` | Actively verified on `omp/19.1.1` with `--no-context-files --no-rules --no-skills --no-tools --tools read,grep,glob`; independent of `{google, openai}`. (`L2` `codex_sol_medium` excluded for `"openai"`.) |
| `L2` | `kimi_k31_pro_high` (`k3.1-pro`, effort `high`) | `moonshot` | `kimi-code` / `kimi_code` | Uses **`kimi_code`** quota pool; independent of `{google, openai}`. |
| `L3` | `agy_opus_55_high` (`claude-opus-5-5-high`, `agy_review`) | `anthropic` | `antigravity` / `antigravity_ultra` | Eligible against `openai`/`google` artifacts only when Anthropic models were NOT substantial authors and local Antigravity `ro-reviewer` preconditions hold. (`L3` `codex_sol_high` & escalation `codex_astra_max` excluded for `"openai"`.) |
| `L3` | `kimi_k31_pro_max` (`k3.1-pro`, effort `max`) | `moonshot` | `kimi-code` / `kimi_code` | Uses **`kimi_code`** quota pool; independent of `{google, openai}`. |

All `codex_*` (`openai` family / `openai-codex` provider) reviewers are deterministically rejected with `AUTHOR_MODEL_FAMILY_CONFLICT` whenever `"openai"` appears in `author_families`.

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
