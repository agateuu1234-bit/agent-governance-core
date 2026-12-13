# Track D0 — Product Architecture, Baseline Audit & Open-Source Reuse Research (`WP-D0-01`)

- **Date:** 2026-12-12
- **Work Package:** `WP-D0-01` (`W3 / Research & Architecture Design`, Docs-Only)
- **Status:** `ACCEPTED_CLOSED (D0-REVIEW L2 PASS; AUTHORED -> USER DECISIONS RECORDED 2026-12-12)` (Docs-only closure; zero runtime code changed; `WP-D1-01` authorized separately on its own branch after D0 PR merge)
- **Authoritative Input:** `AGC_TRACK_D0_START_PROMPT_FINAL.md`, `AGC_NEXT_PHASE_HANDOFF_FINAL.md`, and `Track D0 Final Decision & WP-D1-01 Authorization` (local user-supplied handoff/decision artifacts, intentionally uncommitted per `D-002`)
- **Evidence Tiers Used:** `E1` (public docs/metadata), `E2` (source/spec inspection), `E3` (local CLI/schema inspection), `E4` (historical empirical runs)

---

## 1. Executive Summary & Product Positioning

> **Bring your own governance. Use any supported agent.**
>
> **AGC manages governance; it does not prescribe governance.**

AGC is an **Agent-neutral, Governance-neutral, Model/vendor-neutral, Local-first, AI-optional, UI-independent** governance management, adaptation, observation, and optimization tool.

1. **Agent-neutral:** Governance assets live independently of native harnesses (`Antigravity`, `Codex`, `OMP`, `Claude Code`, etc.) and adapt outward without locking the user into one CLI or IDE.
2. **Governance-neutral:** Users decide whether to use workflows, independent reviews, task-tier classification, or plain Markdown rules/skills. Our existing engineering stack (`GEMINI.md`, Superpowers, `workflow-routing`, `engineering-quality`, `resource-routing`, `review-routing`, `W1/W2/W3`, `L1/L2/L3`, adversarial review, model matrices, budgets) becomes an optional **Personal Governance Profile**, never a Core mandate.
3. **Model/vendor-neutral:** Harness, Model, Provider/Quota Pool, and Execution Role are managed as distinct concepts.
4. **Local-first / UI-independent:** CLI and native governance continue operating with Studio closed; raw logs and governance files stay local by default.
5. **AI-optional:** Asset management, deterministic validation, config rendering, and opportunity-based analytics require zero LLM calls. Semantic extraction, conflict hypotheses, and prompt-tuning advice invoke user-authorized AI on demand only.

### Architecture & Dependency Clarification (Confirmed 2026-12-12)

Zero third-party runtime dependencies is a **priority optimization goal for AGC Core**, **not** an absolute constraint across the entire product. A mature open-source tool MUST NOT be dismissed solely because it uses Node, a Python package, or another reasonable runtime. Build-vs.-reuse decisions are evaluated across: (1) actual code volume of custom vs. reused paths, (2) runtime & install cost, (3) maintenance cost, (4) license & privacy, (5) compatibility, (6) security boundary, (7) existing user environment, and (8) replaceability. Core stays lightweight, while GUI and Config/Trace/AI Adapters may adopt reasonable optional dependencies whenever reusing mature components is simpler and more reliable than reimplementing non-trivial logic (without introducing components prematurely before a work package requires them).

### Explicit Non-Goals

AGC will **not** build:
- A new Agent Harness, Orchestrator, or second Reviewer Orchestrator (existing harnesses and `Orca`/`T3 Code` remain peers);
- A runtime workflow execution engine that makes semantic branching decisions for the LLM;
- A plugin SDK, plugin marketplace, database server, always-on background daemon, or auto-updater;
- Heavy cross-file release transaction managers (such as the rejected `v0.3.1` `agc-release.py` machinery);
- Any bypass of native OS sandboxes, permission boundaries, or personal-profile review gates.

---

## 2. Baseline Verification, Existing Repo Audit & `v0.3`/`v0.3.1` Disposition

### 2.1 Verified Authoritative Coordinates (`E2`/`E3`)

| Artifact / Target | Verified Coordinate / State | Boundary Note |
|---|---|---|
| Official `origin/main` | `a1df6eccea88994d552b4ed78f8cd958855d538e` (PR #7) | Pure-docs closure (`DOCS-V031-CLOSURE L1 PASS 1/6`), **not** a `v0.3.1` code `PASS`. Branch point for `docs/track-d0-architecture-research`. |
| Runtime `main` & Live Pinned Install | `649cb90ddd9debd8b3830a4da665efc4073e10dd` (`PR #4`, `WP-TC-01`); symlink `current -> releases/v0.3-649cb90`; `INSTALL_MANIFEST.json` `installed_version: "0.3.0-studio-gui"` | Active production baseline; untouched during D0. |
| Archived Unmerged `v0.3.1` Candidate | `origin/fix/agc-v031-hardening` (docs tip `7f648e09b7e78dd98449674b8c5fe468fe54e2f8`, reviewed code HEAD `3fc4ae055e593e68fd39f5d0ee1d498a270f82b5`) | `V031-PREPR` exhausted `8/8` (`BLOCKED_AT_EXTENDED_CAP_8_OF_8`; Round 8: `1 Critical, 6 Major, 4 Minor`). Read-only research input only; never merged or deployed. |
| Controlled Local Archives | `.agc/archive/wp-v031-01/` (`v031_prepr_r1.md`–`r8.md`, `v031_prepr_diff.patch`, `HANDOFF.md`) & `.agc/tasks/agc-v031-hardening.json` | Gitignored and verified intact on disk (`0` gaps). |
| Preserved Historical Gates | `WP-03` (`8/8 BLOCKED`), Original Phase 4/5 (`HOLD`), `TC-PREPR` (`4/6 PASS`), `V031-PREPR` (`8/8 BLOCKED`) | Immutable; never reset, re-opened, or overridden. |
| `antigravity-review-routing` (`Prj_Review`) | `main` @ `3f64ddb` (PR #18) | **No `LICENSE` file** (`D-003`): inspect conceptually only; zero source copying into `Prj_AGC`. |

### 2.2 Reusable Foundation in `agent-governance-core` (`v0.3-649cb90`, `E2`)

| Component | Reusable Capabilities | Known `v0.3` Limitations (Unresolved) |
|---|---|---|
| `agc_core/resolver.py` | Deterministic stdlib frontmatter subset parser, `resolve_safe_path` traversal/symlink containment, `compute_package_hash` (`vercel-labs/skills` v2), transitive dependency expansion (`_expand_skill_deps`), cycle detection, `load_state` canonical path rebinding + catalog drift detection. | Policy hardcoded (Section 2.3); unbounded `_read_text_safe` on arbitrary files; blocks MD/skills-only profiles downstream in `_match_workflows` (`:604/:612`) and `_parse_saved_state` (`:787`), not in `load_catalog` (`:451`). |
| `agc_core/skills_manager.py` | Central single-copy skill lifecycle (`list`, `search`, `inspect`, `install`, `adopt`, `update`, `rollback`, `uninstall`, `verify`), `skills-lock.json` (`agc-skills-lock/v1`), tri-state ownership (`managed`, `unmanaged_library`, `external`), fail-closed license & static security gates, `fcntl.flock` locking, `.agc-staging/` atomic promote, 10-rev `.agc-backups/` rollback + quarantine. | macOS/Linux `flock` only; `DISALLOWED_GOVERNANCE_KINDS` coupled to current workflow kinds; interrupted backup copy edge cases outside `.agc-staging/`. |
| `agc_studio/` | Loopback `ThreadingHTTPServer`, Host/Origin/cookie+CSRF/CSP boundaries, static vanilla JS 7-view SPA, `build_workflow_graph` SVG dependency viewer, read-only diagnostics/history collectors, in-flight mutation shutdown drain. | Discover Inspect->Install lacks digest pinning; `_read_text_snippet` (`diagnostics.py:82-88`) reads full bytes before slicing; `antigravity` hardcoded `empirical_verified=True` (`diagnostics.py:220`); cookie POST accepts missing `Origin` (`server.py:325-330`); `/api/overview` missing-manifest edge case. |
| `skills/agc-integration/SKILL.md` & `examples/integrations/agc-wrapper.py` | Passive `discover`/`resolve`/`load` flow, `INSTALL_MANIFEST.json` default-root wrapper (`python3 -P`), direct `current` canonical path pattern avoiding `agy 1.5.29` symlink boundary. | Integration skill hardcodes `work_class` taxonomy and mandatory workflow reads; `T5` proved `agc load` exit `0` does not guarantee subsequent `workflow-routing/SKILL.md` read; 256k compaction recovery remains best-effort LLM-followed. |

### 2.3 Hardcoded Policy & Coupling Inventory (`E2`)

1. **`agc_core/resolver.py`:**
   - Lines `19-20`: `WORK_CLASSES = frozenset({"development", "non-development", "mixed"})` and `WF_KINDS = frozenset({"domain-workflow", "default-workflow"})`.
   - Lines `451-452`: `load_catalog` requires `"workflows"` to be a list, blocking MD/skills-only profiles.
   - Lines `551-552, 557`: `_validate_task` rejects any task lacking a hardcoded `work_class` or having an empty `domains` list.
   - Lines `598-615`: `_match_workflows` forces `development-workflow` for `development`/`mixed` and `default-workflow` fallback for `non-development`.
   - Line `787`: `_parse_saved_state` rejects snapshots with empty `workflows` (`not raw["workflows"]`).
2. **`agc_core/skills_manager.py`:**
   - Lines `31-36`: `DISALLOWED_GOVERNANCE_KINDS` locks out `domain-workflow`, `default-workflow`, `integration-skill`, `governance-policy`. (Keep governance-override protection configurable via profile policy rather than assuming `domain-workflow`/`default-workflow` universally.)
3. **`agc_studio/diagnostics.py`:**
   - Lines `206-354` & `401-404`: Hardcodes 3 agents (`antigravity`, `omp`, `codex`) and their global entry paths (`GEMINI.md`, `.omp/agent/AGENTS.md`, `.codex/AGENTS.md`), with `empirical_verified=True` hardcoded at line `220`.
4. **`skills/agc-integration/SKILL.md`:**
   - Lines `29-35`: Hardcodes `work_class` (`development`, `non-development`, `mixed`), non-empty `domains`, and `harness` (`agy`, `omp`, `codex`).
5. **`antigravity-review-routing` (`Prj_Review @ 3f64ddb`, Personal Profile Coupling Audit):**
   - `GEMINI.md`: Binds Antigravity-specific subagent model tiers (`Model="inherit"/"flash"/"pro"`, Hydrogen High/XHigh), Seatbelt sandbox hints, Superpowers methodology, and the direct `~/.local/share/agc/current/...` entry path.
   - `skills/workflow-routing/SKILL.md`: Encodes `W1/W2/W3`, Superpowers stage matrix, `280K Auto Compact`, and `OMP` reviewer constraints.
   - `skills/review-routing/SKILL.md` & `review-models.yaml`: Encodes `L1/L2/L3`, `Antigravity` vs `OMP` flags, personal quota pools, `Codex` pool rules, and `Astra` escalation.
   - `skills/resource-routing/SKILL.md`: References `GEMINI.md`, private local `RESOURCE_INVENTORY.md`, and `OMP`.
   - **Migration Boundary:** All 5 files belong strictly to the optional **Personal Governance Profile**, never Core. Do not mechanically replace `Antigravity`/`OMP`/`280K` strings and claim universal compatibility.

### 2.4 Read-Only Disposition of `v0.3.1` Candidate (`3fc4ae0`)

> **Critical Caveat:** Nothing in `fix/agc-v031-hardening` (`3fc4ae0`) achieved an independent Review `PASS`. All 11 Round 8 findings (`1 Critical`, `6 Major`, `4 Minor` recorded in `docs/WP_V031_01_CLOSURE_HANDOFF.md`) remain unclosed. No code from `3fc4ae0` is treated as verified or pre-approved.

- **Explicitly Dropped:** `examples/integrations/agc-release.py` (`759` lines) — rejected due to Critical central-library deletion risk on layout overlap, Major `#4`/`#6` rollback/launcher defects, and excessive release-management complexity outside AGC's product scope.
- **Selectively Evaluable Ideas (Require Fresh Design, Implementation, Tests & Review if Adopted Later):**
  1. *Digest-pinned Discover Inspect->Install* (pinning `commit` + `package_sha256` between inspect and install);
  2. *Fail-closed Agent Diagnostics evidence* (must also fix Round 8 Major `#2` symlink confinement & executable regular file check, and Major `#3` Git `<2.45` `--no-lazy-fetch` issue);
  3. *Bounded file preview* (must fix Round 8 Major `#1` nested skill cumulative read budget and Minor `#3`/`#4` EOF fence & chunk boundary);
  4. *Cookie-first Origin + `_safe_digest_eq` CSRF/auth* (must fix Round 8 Minor `#2` query-token `_safe_digest_eq` reuse);
  5. *Manifest-consistent `/api/overview`* (must fix Round 8 Major `#5` missing-manifest false `consistent: true`);
  6. *Staged backup cleanup & shutdown drain* (must fix Round 8 Minor `#1` stranded incomplete backups).

---

## 3. Open-Source Reuse & Native Official Interface Evaluation

### 3.1 OSS Projects & Open Specifications Matrix (`E1`/`E2`)

| Candidate | Version / Ref | License | Runtime / Deps | Interface & Key Capabilities | Privacy / Maintenance Assessment | AGC Disposition |
|---|---|---|---|---|---|---|
| **`dyoshikawa/rulesync`** | Active v14+ (2025–2026) | `MIT` | Node.js CLI / standalone binary | Canonical `.rulesync/` dir -> 30+ agent targets (`antigravity-ide`, `antigravity-cli`, `codex`, `claude`, etc.); `import`, `generate --check`, `preserveUnmanagedRuleContent`, `preserveUnowned*`. | Local-first; however introduces Node/external binary dep, lacks `OMP`, imposes `.rulesync/` canonical layout instead of user-owned original MD/paths, and does not solve `agy 1.5.29` symlink boundaries. | **Borrow Patterns Only** (managed-block markers, `--check` drift check, unmanaged-content preservation). Do **not** wrap as Core runtime dep. |
| **`vercel-labs/skills`** | Active (2025–2026) | `MIT` | Node `>=22.20` (`npx skills`) | `skills-lock.json`, `add/find/install/update/remove`, 70+ targets. | Requires Node `>=22.20` and writes per-agent skill copies/links. | **Format/Algorithm Reuse Only** (already adopted `SKILL.md` + `computedHash` v2 in `agc_core`; no Node runtime dep). |
| **`agentskills/agentskills` & `agentsmd/agents.md`** | `agentskills.io` / `AGENTS.md` | `Apache-2.0` / `MIT` | Spec only (`0` deps) | Progressive-disclosure `SKILL.md` bundles & standard `AGENTS.md` project entry. | Zero vendor lock-in; natively read by `agy`, `omp`, `codex`. | **Direct Standard Adoption** (already core to `agc_core`). |
| **`letta-ai/trajectory`** | `trajectory-v1` | `Apache-2.0` | Lightweight normalizer / `schema/trajectory-v1.schema.json` | Offline normalization of `Claude Code`, `Codex`, `ATIF v1.0–1.7`, `Copilot CLI` into typed timestamped record arrays. | Local offline processing; compatible `Apache-2.0`. Lacks `agy` and `omp` adapters and does not model governance opportunities (`E/M/U/NA/AU`). | **Schema Reference / Optional Interop** (align `agc-trace/v1` record concepts & optional export/import; write ~100-LOC stdlib parsers for local logs). |
| **`datadog-labs/trajectory`** | Experimental | `Apache-2.0` | Local binary (`~/.trajectory`) + hooks/plugins | Intercepts `Claude Code`, `Codex`, `Copilot`, `Cursor`, `agy`; local UI (`local-ui`) + security enforcement + Datadog upload. | Experimental (`non-MSA`); relies on hook/plugin interception and runtime blocking, conflicting with AGC's offline-first, zero-hook, zero-permission-mutation boundaries. | **Do Not Adopt** (violates Core non-intrusive offline architecture; note privacy incognito/kill-switch UX patterns only). |
| **`open-telemetry/semantic-conventions-genai`** | `v1.42.0` (2026-06 split repo, **Experimental**) | `Apache-2.0` | Spec + Weaver schemas | Standard spans (`invoke_agent`, `invoke_workflow`, `plan`, `execute_tool`), `gen_ai.*` attrs, privacy-first opt-in prompt/tool events, MCP propagation. | Rapidly evolving (`Experimental`). Requiring an OTel Collector/SDK adds daemon/infra bloat. | **Vocabulary Alignment Only + Optional OTLP-File Input** (use `gen_ai.*` / `execute_tool` naming inside `agc-trace/v1`; ingest local OTLP JSON files if user already exports them). |

### 3.2 Native Local Harness Interfaces & Offline Logs Verified on Machine (`E3`)

Read-only inspection of installed CLIs and existing session stores confirmed:

| Harness (Installed Version) | Native Entry & Limits | Offline Session Logs (Observed Schema Keys Only) | Non-Interactive CLI (`AI Adapter` Candidate) | Native OTel / Hook Surface (`E1`/`E3`) |
|---|---|---|---|---|
| **Antigravity (`agy 1.5.29`)** | `~/.gemini/config/GEMINI.md` or `.agents/rules/*.md`; direct canonical path needed for out-of-root skills (`agy` `read_file` symlink boundary); `24 KB` per rule file (`WP-01`). | `<appDataDir>/brain/<conv-id>/.system_generated/logs/transcript.jsonl`: `USER_INPUT`, `PLANNER_RESPONSE` (`model`, `tool_calls`, `input_tokens`, `output_tokens`, `cache_read_tokens`, `thinking`), `GENERIC`. | `agy -p` (headless prompt mode verified in `WP-02`/`EXP-MIN`). | `hooks.json` exists locally; **not** used in offline MVP. |
| **Codex (`codex-cli 0.171.0`)** | `~/.codex/AGENTS.md` or repo `AGENTS.md`; `32 KiB` `project_doc_max_bytes` (`WP-01`); `-s read-only` sandbox verified in `WP-02`. | `~/.codex/sessions/**/*.jsonl`: `session_meta`, `turn_context`, `world_state`, `token_usage_record`, `event_msg` (`task_started`, `task_complete`, `item_completed`, `token_count`), `response_item` (`message`, `agent_message`, `reasoning`). | `codex exec` (supports `-s read-only`, JSON output). | Native `[otel]` block in `config.toml` (`E1`); `hooks.json` exists locally. |
| **OMP (`omp/19.1.1`)** | `~/.omp/agent/AGENTS.md` or repo `AGENTS.md`; `--no-context-files --no-rules --no-skills --no-tools --tools read,grep,glob` verified for read-only reviewers. | `~/.omp/agent/sessions/**/*.jsonl`: `session`, `message`, `model_change` (`model`, `resolvedModelIsFallback`), `thinking_level_change`, `custom`, `title`; plus `transcripts.db`. | `omp` headless flags (`--no-*`, `--offline`, JSON stream verified in `WP-02`). | Native JSON/JSONL event stream. |
| **Claude Code (`claude 2.1.332`)** | `~/.claude/CLAUDE.md` or repo `CLAUDE.md`. *(Untested end-to-end in AGC.)* | `~/.claude/projects/**/*.jsonl`: `user`, `assistant` (`cwd`, `gitBranch`, `message`, `sessionId`, `perTurnEffort`, `error`), `system`, `attachment`, `cost-state`, `file-history-snapshot`, `permission-mode`. | `claude -p --print` (`--allowed-tools`, `--agents`, `--append-system-prompt` observed in `--help`). | Native OTLP via `CLAUDE_CODE_ENABLE_TELEMETRY=1` (`E1`). |

**Design Decision:** Keep **AGC Core** (`agc_core`) lightweight and **Python `>= 3.11` stdlib-only** by default, while allowing Config, Trace, and AI Adapters to adopt reasonable optional dependencies when reusing a mature component (`rulesync`, `letta-ai/trajectory`, etc.) proves simpler and more reliable than maintaining custom adapters. For `E2-MVP`, starting with thin, defensive stdlib parsers for Antigravity and Codex local logs avoids premature external dependencies and tolerates unknown keys and schema drift cleanly (`schema_version` / best-effort field extraction).

---

## 4. Minimal Governance-Neutral Core Architecture (`D1` Design)

### 4.1 Mechanism vs. Policy Separation

AGC Core provides **deterministic mechanisms** (asset indexing, SSOT referencing, precedence evaluation, integrity hashing, dependency expansion, snapshot drift detection) while **externalizing all governance policies** into user-selected Profiles.

- **Backward-Compatible Catalog (`agc-catalog/v2` + `agc-catalog/v1` auto-compat):**
  - When loading an `agc-catalog/v1` catalog (such as the existing Personal Profile), Core preserves 100% of current strict behavior (`WORK_CLASSES = {development, non-development, mixed}`, mandatory `development-workflow` & `default-workflow`, `required_skills` enforcement).
  - Under `agc-catalog/v2`, `"workflows"` is optional (`[]` by default), and a unified `"assets"` registry supports typed governance artifacts without forcing migration or copying:
    - `kind`: `"rule_doc"` | `"skill"` | `"workflow"` | `"review_policy"` | `"model_config"`
    - `storage`: `"reference"` (pointer to user's original external path via `source_root` + `rel_path`, read-only SSOT) | `"managed"` (central library package tracked in `skills-lock.json`)
    - `precedence`: integer priority + `scope` (`"global"` | `"profile"` | `"project"` | `"task"`) + `non_overridable: bool` (protects mandatory personal/org invariants from silent lower-scope overrides).
- **Declarative Profile Policy (`profile.json` or `catalog.json#policy`):**
  - `taxonomy`: optional (`null` disables task classification completely). When present, declares allowed `work_classes` and `domains` instead of hardcoding 3 classes in Python.
  - `routing_rules`: ordered declarative matchers (`when: {work_class, domains_any, tags_any}` -> `workflows`, `required_assets`, `optional_assets`, `fallback`). If empty, `resolve` returns matching assets directly without synthesizing `default-workflow` errors.
  - `gates`: optional policy metadata (e.g., `require_review: false`, `exclude_author_families: false`) — advisory metadata only, never treated as OS enforcement or Review `PASS`.
  - **Multi-Profile & Per-Project Overrides:** Central profiles live under `<library>/profiles/<profile_id>/` (with user-chosen active default); projects may bind a `.agc/profile.json` selecting a profile or adding project-scoped `reference` assets, subject to `non_overridable` parent rules.

### 4.2 Four Mandatory Acceptance Profiles (`D1` Verification Matrix)

The exact same Core code (`0` Core branches/special-cases) must support all 4 profiles cleanly:

| Acceptance Profile | Taxonomy | Workflows | Review Policy | Expected `agc resolve` / `load` Behavior & Acceptance Criterion |
|---|---|---|---|---|
| **1. Full Personal Engineering Governance** | `development`, `non-development`, `mixed` | `development-workflow`, `default-workflow`, domain workflows | Independent `L1/L2/L3` (`review-routing`, author-family exclusion, budgets) | 100% parity with existing `v0.3` Personal Profile behavior; `development` resolves `workflow-routing`, `engineering-quality`, `review-routing`, `resource-routing`, `verification-before-completion`; `load` fails closed (`exit 3`) on drift. |
| **2. Simple Dev (No Independent Review)** | `development`, `docs` (custom) | `simple-dev-workflow` (or none) | `none` | `development` task resolves coding/test MD + skills without injecting `review-routing`, `L1/L2/L3`, or reviewer budgets; `load` checks file SHA-256 integrity normally. |
| **3. Pure Research / Content Governance** | `research`, `content` | `research-brief-workflow` | Optional self-checklist only | Never pulls in software `development-workflow` or coding gates; resolves domain skills & content checklists cleanly. |
| **4. MD + Skills Only (Zero Workflows)** | `null` (disabled) | `[]` (none) | `none` | `agc resolve --task-json '{"task_id":"notes"}'` succeeds with `workflows: []`, `selected_skills` / `rule_docs` resolved and integrity-hashed; `agc load` accepts `workflows: []` without `MISSING_REQUIRED_WORKFLOW` or `CORRUPT_STATE_FILE`. |

---

## 5. Lightweight Config Adapter & Bidirectional Project Handoff (`D2`–`D3`)

### 5.1 Built-In Adapter Contract (No Plugin SDK / Marketplace)

Each supported Harness implements a small internal module in `agc_core/adapters/<harness>.py` exposing 6 deterministic operations:

1. `detect(home, env)` -> binary path, resolved CLI version, config root existence.
2. `locate(scope, project_dir, home)` -> effective native entry paths (e.g., `~/.gemini/config/GEMINI.md`, `.agents/rules/*.md`, `~/.codex/AGENTS.md`, repo `AGENTS.md`, `CLAUDE.md`) and native precedence order + size caps (`24 KB` `agy`, `32 KiB` `codex`).
3. `render(profile, resolved_assets, target_spec)` -> deterministic native entry block + explicit `unsupported_directives[]` (never silently dropping or faking incompatible harness directives, such as `agy`-only tool hints or symlinked skills under `agy 1.5.29` where direct canonical paths are required).
4. `deploy(plan, preview_confirmed: bool)` -> wraps AGC output inside delimited managed markers (`<!-- AGC:BEGIN profile=... rev=... -->` ... `<!-- AGC:END -->`), **preserving all unmanaged user text** outside the block; requires explicit user confirmation + Diff preview on first takeover of any existing file; creates an atomic pre-edit backup in `.agc/adapter-backups/`.
5. `verify(target)` -> evidence-bound status machine:
   - `not_installed` (CLI absent)
   - `detected` (CLI present, no valid AGC wiring)
   - `configured` (entry wired with valid AGC block, no verified run record)
   - `verified` (CLI executable regular file + release-confined integration skill + matching verification record with version & SHA-256; fixes `v0.3` false `verified` and avoids Round 8 Major `#2`/`#3` pitfalls)
   - `incompatible_or_unknown` (unsupported version, symlink-blocked path, or missing native capabilities).
6. `restore(backup_id)` -> restores exact pre-AGC native file content (or removes managed block cleanly) without touching native permissions, Sandbox settings, `config.toml`, `settings.json`, or Reviewer isolation flags.

### 5.2 Four-Way Entity Separation & `Antigravity ↔ Codex` Handoff (`D2` Priority)

- **Entity Separation:** `Harness` (`agy`, `codex`, `omp`, `claude`) ≠ `Model` (`gpt-6.2-sol`, `gemini-4-neon`, etc.) ≠ `Provider/Quota Pool` ≠ `Execution Role` (`primary`, `worker`, `independent_reviewer`). Switching primary Harness from `agy` to `codex` preserves cumulative `substantial_author_families[]` in project state so any profile requiring independent review still excludes all substantial author model families.
- **Bidirectional Project Handoff (`Antigravity → Codex → Antigravity`):**
  1. *Durable Project State Transfer Only:* Handoff transfers authoritative requirements, Work Package, Git branch/commit/WIP, `DECISION_LOG`, `PROJECT_STATUS`, Review records/budgets, and `.agc/tasks/<task_id>.json` — **never** vendor chat state.
  2. *Single-Writer Ownership:* Only one active Harness holds write ownership for a workspace/worktree at a time (recorded via advisory `.agc/handoff.json` lock/owner field).
  3. *Mandatory Target Re-Verification:* The receiving Harness MUST run `agc load --state .agc/tasks/<task_id>.json` (or `resolve --harness <target>`) in its own runtime to re-verify asset accessibility, harness compatibility, and SHA-256 integrity (`LOADED` from the prior harness is never reused as proof for the new harness).
  4. *Harness-Specific Encapsulation:* `agy` adapter uses direct canonical `current/` paths (`skills/agc-integration/SKILL.md` symlink boundary in `agy 1.5.29`) and respects the `24 KB` rule cap; `codex` adapter respects the `32 KiB` `AGENTS.md` cap and preserves `codex -s read-only` reviewer containment.
- **D3 Expansion:** Extend the exact same 6-method contract to `OMP` (`~/.omp/agent/AGENTS.md` + `--no-tools --tools read,grep,glob` reviewer guard) and `Claude Code` (`CLAUDE.md`), plus one-click Studio adapter switch UI for `verified` harnesses only.

---

## 6. Workflow Studio: Natural-Language Flowchart & Logic Checking (`E1`)

### 6.1 Three-Layer Truth Model & SSOT Rule

| Layer | Meaning | Authority & Storage |
|---|---|---|
| **Declared** | All possible stages, decision nodes (`yes/no` or multi-branch e.g. `W1/W2/W3`), conditions, bounded loops, and terminal rules defined in user Markdown/Skills/Workflows. | Derived view `.agc/derived/workflows/<id>.graph.json` linked to SSOT `source_refs` (`path`, `line_start`, `line_end`, `sha256`). **Read-only view in E1.** |
| **Resolved** | Candidate paths & pending branches computed by AGC `resolve` for a specific task context. | `.agc/tasks/<task_id>.json` + graph overlay. Never proves execution. |
| **Observed** | Actual steps, tool calls, and gate outcomes evidenced in session traces & Git/file artifacts. | Derived from Trace Adapter (Section 7). |

- **Critical Invariants:**
  - **AGC never decides which semantic branch the Agent takes at runtime** — the LLM executes semantic routing over the `Declared` paths.
  - **No Hallucinated Edges:** Unspecified error/else paths in user Markdown are rendered explicitly as `undefined_branch` (`needs_confirmation: true`) rather than silently invented.
  - **Staleness Invalidation:** If any `source_ref` file SHA-256 changes, the derived graph automatically flips to `status: stale` until re-extracted and re-confirmed by the user (`draft` -> `user_confirmed` -> `stale`).
  - **Future Editing Rule (Post-E3):** Visual editing will never maintain a competing second source of truth; any future graph edit must render a Markdown patch/Diff against the SSOT file for explicit user confirmation.

### 6.2 Deterministic Structural Checks vs. AI Semantic Checks

- **Deterministic Checks (Zero AI, `agc_core`):**
  1. Missing referenced assets/skills (`MISSING_REF`);
  2. Illegal dependency cycles vs. explicit bounded workflow loops (`MAX_ROUNDS` / termination condition check; unbounded loop flagged `UNBOUNDED_LOOP`);
  3. Unreachable nodes or dead branches;
  4. Decision nodes missing `else`/fallback branches (`MISSING_BRANCH`);
  5. Shadowed/duplicate rule or skill names (`DUPLICATE_NAME`);
  6. Precedence conflicts against `non_overridable` profile rules;
  7. Harness/tool capability mismatches (e.g., skill requiring `bash` assigned to read-only role);
  8. Graph-to-source SHA-256 drift (`STALE_GRAPH`).
- **Optional AI Semantic Analysis (`ai_inferred`, Read-Only):** Identifies ambiguous natural-language phrasing or cross-document semantic contradictions, always tagged `confidence: ai_inferred` with cited lines; never mutates rules automatically.
- **Dependency Note:** Extracting structured graphs from arbitrary natural-language Markdown requires a minimal `AI Adapter` (`AI-min`, single-shot structured JSON extraction) unless the user supplies pre-structured workflow metadata. Therefore `E1` depends on `AI-min` (while `E2-MVP` trace analytics requires zero AI and can run earlier).

---

## 7. Trace Adapter & Governance Analytics (`E2`)

### 7.1 Offline-First Local Ingestion (Zero Hooks / Zero Daemons)

- **Ingestion Sources:** Local session JSONL files verified in Section 3.2 (`agy`, `codex`, `omp`, `claude`), optional local OTLP JSON export files, `.agc/tasks/*.json` snapshots, and Git/file state.
- **Privacy & Safety Rules:**
  - Strictly offline on-demand scan (no mandatory hooks, background daemons, or external uploads).
  - Trace Adapter failures must never interrupt or block native Agents.
  - **Hidden Reasoning Excluded:** Parser skips `thinking` (`agy`), `reasoning` / `encrypted_content` (`codex`), and `thinking_level_change` internal chain-of-thought; retains only observable user inputs, tool calls, skill/doc reads, command exits, model/provider metadata (when present), and final outputs.
  - Historical logs lacking governance-version provenance explicitly record `governance_version: "unknown"` rather than guessing.

### 7.2 Canonical Event Schema (`agc-trace/v1`, OTel-GenAI-Aligned)

Minimal JSONL/JSON event record aligned with OpenTelemetry GenAI semantic names (`invoke_agent`, `execute_tool`, `gen_ai.system`, `gen_ai.response.model`, `gen_ai.usage.*`) and `letta-ai/trajectory` turn envelopes:
- Required fields: `event_id`, `session_id`, `harness`, `timestamp_utc`, `event_type` (`session_start` | `tool_call` | `tool_result` | `model_call` | `governance_cli` | `final_response`), `evidence_ref` (`file`, `line_number`, `byte_offset`), `governance_ref` (`profile_id`, `governance_version` or `"unknown"`).
- Optional observed fields: `task_id`, `model`, `tool_name`, `target_path`, `exit_code`, `usage` (`input_tokens`, `output_tokens`, `cache_read_tokens`).

### 7.3 Five-Level Evidence Distinction & `T5` Case Study

Analytics explicitly rejects weak proxies:
1. **Skill Read ≠ Applied:** `read_file(.../SKILL.md)` proves exposure, not execution. Execution requires downstream artifact/tool/gate evidence.
2. **Reviewer Invoked ≠ Valid PASS:** Requires verified exit status, non-substituted non-author model evidence, and parsed terminal `PASS` verdict.
3. **Test Run ≠ Passed:** Requires observed command + exit `0` + non-skipped assertions after final edit.
4. **Path Followed ≠ Classification Correct:** Following `default-workflow` on a task that edited governed source code is misclassified (`wrong_classification`), not compliant.
5. **Governance Followed ≠ Task Succeeded:** Track process compliance separately from final task outcome.
- Model self-reports without tool/artifact corroboration are classified `unknown` (`self_reported_only`), never `confirmed_executed`.

**Real Case Walkthrough (`T5` Baseline Gap):**
1. Session transcript shows `execute_tool`: `bash` running `agc load --state .agc/tasks/<id>.json` with `exit_code: 0` (`status: "LOADED"`).
2. Next expected `Resolved` node: mandatory `read_file` of `workflow-routing/SKILL.md` (required by `agc-integration` Section 4.3).
3. Offline Trace Adapter scans subsequent `tool_call` events in the same session window: `0` matching `read_file` calls for `workflow-routing/SKILL.md` before substantive work/completion.
4. **Verdict:** Opportunity `read_resolved_workflow` = **`confirmed_missed`** (with exact `evidence_ref` to the `agc load` event and absence window).

### 7.4 Opportunity-Based Statistical Model & Controlled Regression

- **Partition of Total Tasks (`N`):**
  - `N = A + NA + AU` where `A` = confirmed applicable opportunities, `NA` = confirmed not applicable, `AU` = applicability unknown.
  - `A = E + M + U` where `E` = confirmed executed, `M` = confirmed missed, `U` = unknown / insufficient evidence.
- **Core Metrics (`NA` and `AU` NEVER enter denominator `A`):**
  - Confirmed Execution Rate = `E / A`
  - Confirmed Miss Rate = `M / A`
  - Unknown Rate = `U / A`
  - Evidence Coverage Rate = `(E + M) / A`
  - Separately reported: `NA` count and `AU` count.
- **Numeric Verification Example:** Out of `100` tasks, `40` are confirmed `NA` (`AU = 0`), leaving `A = 60` requiring Plan Review (`E = 54`, `M = 4`, `U = 2`):
  - Execution Rate = `54 / 60 = 90.0%`
  - Miss Rate = `4 / 60 = 6.7%`
  - Unknown Rate = `2 / 60 = 3.3%`
  - Evidence Coverage = `58 / 60 = 96.7%`
  - Not Applicable = `40` (excluded from denominator).
- **Version Comparison & Fixed-Case A/B Regression:** Compare Prompt/Governance versions `vA` vs `vB` only on fixed benchmark tasks holding Harness, Model, Effort, and Sandbox permissions constant; always display sample size `n`, evidence coverage, and token/call cost; prohibit ranking models on confounded natural logs or claiming causality. Local retention/exclusion filters let users purge or ignore sensitive workspaces.

---

## 8. Optional AGC Intelligence / AI Adapter (`AI-min` & `E3`)

- **Architectural Isolation:** Third adapter direction (`agc_core/ai_adapter.py`), strictly separate from `Config Adapter` and `Trace Adapter`. Core CLI and Studio deterministic functions operate with `AI Adapter` disabled.
- **Provider Priority & Authorization Boundaries:**
  1. *User-authorized local native Agent CLIs* (`agy -p`, `codex exec`, `omp`, `claude -p`) — **subject to verified subscription ToS, quota headroom, and explicit no-paid-overage guard** (automated non-interactive terms must be verified per provider before enabling);
  2. *User local models* (e.g., local HTTP endpoint configured explicitly by user);
  3. *User-supplied API keys* (explicit opt-in + per-run/session budget ceiling).
- **Deterministic vs. AI-Optional Split:**
  - *Deterministic (Zero AI):* Catalog resolution, hash/lockfile verification, config rendering/diff/deploy/restore, structural graph checks, trace parsing, opportunity statistics.
  - *AI-Optional (On-Demand):* NL Markdown -> `Declared` graph extraction (`AI-min`, single-shot zero-tool structured JSON), cross-file semantic conflict hints (`read-only` scoped tools), `U`/miss root-cause hypotheses, Prompt-improvement diffs, starter Profile template generation.
- **Security & Authority Guardrails:**
  - Untrusted Markdown/logs wrapped in strict data delimiters (never executed as instructions); single-shot extraction uses **no tools**; multi-file semantic checks use read-only mode only.
  - Pre-call summary shows exact file/log scope, model, and estimated cost/quota before execution; outputs are cached by input SHA-256 so unchanged files incur `0` repeat calls.
  - AI never auto-edits governance files (diff preview + user confirmation required), never overrides deterministic trace/hash evidence, and **never counts as an independent Review `PASS`**.

---

## 9. Phased Roadmap, Minimal Vertical Loop, Risks & Open Decisions

### 9.1 Dependency-Adjusted Phased Roadmap (`PROPOSED — AWAITING AUTHORIZATION`)

> Note on sequence: `E2-MVP` (offline trace analytics) requires **zero AI** and directly closes the `T5` observation gap, whereas `E1` (NL flowchart extraction) requires minimal `AI-min`. Therefore `E2-MVP` is scheduled ahead of `E1`, while remaining decoupled from `D2/D3`.

| Phase | Scope | Key Dependencies | Primary Verification / Acceptance |
|---|---|---|---|
| **D0** *(Current)* | Baseline audit, OSS evaluation, neutral Core/Adapter/Studio/Analytics/AI design | Authorized (`WP-D0-01`) | `D0-REVIEW` (`L2`) `PASS`; user confirms open decisions. |
| **D1** *(Proposed)* | Governance-neutral `agc-catalog/v2` + `profile.json`, policy externalization, Personal Profile migration pack (zero behavior regression) | User D1 auth | All **4 Acceptance Profiles** pass deterministic `resolve`/`load` tests on identical Core code (`0` Core special cases). |
| **D2** *(Proposed)* | Minimal `Config Adapter` (`detect/locate/render/deploy/verify/restore`) + managed-block preservation + `Antigravity ↔ Codex` project handoff | D1 | Real project task handed off `Antigravity -> Codex -> Antigravity` with Diff preview, unmanaged-text preservation, target re-verify, and clean rollback. |
| **E2-MVP** *(Proposed)* | Offline `Trace Adapter` (`agy`, `codex`, `omp`, `claude` local JSONL) + `T5` detector + opportunity stats (`E/M/U/NA/AU`) | D1 (or parallel post-D1) | Reproduces `T5` (`agc load` exit `0` + missed `workflow-routing` read -> `confirmed_missed`) and passes fixed-fixture 100-task math (`90.0% / 6.7% / 3.3% / 96.7%`). |
| **D3** *(Proposed)* | Extend `Config Adapter` to `OMP` & `Claude Code`; contributor guide for built-in adapters; Studio one-click adapter switch for `verified` harnesses | D2 | Verified `OMP` & `Claude Code` deploy/verify/restore tests; Studio blocks one-click switch on `unverified` targets. |
| **E1** *(Proposed)* | Minimal `AI Adapter` (`AI-min` zero-tool extractor) + `Workflow Studio` `Declared`/`Resolved`/`Observed` read-only view + deterministic structural checks | D1 + `AI-min` (+ `E2-MVP` for `Observed`) | Extracts Personal Profile workflows with exact `file:line:sha256` refs, explicit `undefined_branch` markers, and automatic `stale` invalidation on edit. |
| **E3** *(Proposed)* | Optional AI semantic conflict hints, miss root-cause & diff-only Prompt optimizer, controlled fixed-case A/B regression | E1 + E2-MVP | Fixed benchmark comparison holding harness/model/effort/permissions constant; zero auto-edits; zero AI override of deterministic misses. |

### 9.2 First Minimal Real Vertical Verification Loop (`D1 + D2` -> `E2-MVP`)

1. **Loop 1 (`D1 + D2`, Zero AI, `$0.00`):** Define Profile 4 (MD + Skills only, no workflow) and Profile 1 (Personal Profile) under `v2`; deploy `Antigravity` and `Codex` adapters in an isolated test workspace preserving existing unmanaged rules; execute a real multi-step task starting in `agy`, hand off via Git + `.agc/tasks/<id>.json` to `codex` (re-verifying via `agc load`), hand back to `agy`, and cleanly `restore` original native entries.
2. **Loop 2 (`E2-MVP`, Zero AI, `$0.00`):** Run offline Trace Adapter against sanitized `T5`-style and real local session logs, verifying `agc-trace/v1` provenance, `T5` miss detection, exclusion of `thinking`/`reasoning`, and `E/M/U/NA/AU` calculation.

### 9.3 Risk Register & Unverified Assumptions

| Risk / Unverified Assumption | Impact | Mitigation / Verification Plan |
|---|---|---|
| **Native Log Schema Drift** (`agy`, `codex`, `omp`, `claude` JSONL formats are internal/unversioned) | Trace parser breaks or miscounts opportunities across CLI upgrades | Defensive field access, schema-version warnings, downgrade unparseable events to `unknown` (`U`/`AU`), never block native agents. |
| **Automated CLI Subscription / ToS Boundaries** (using `agy -p`/`codex exec`/`claude -p` inside `AI Adapter`) | Policy violation or unexpected quota drain | Verify per-provider automated usage terms & explicit user authorization before enabling in `E1`; default `AI Adapter` off (`--ai` opt-in). |
| **Prompt Injection via Untrusted MD/Logs** | AI Adapter tricked into unauthorized actions or false diagnostics | Zero-tool single-shot mode for extraction; strict read-only sandbox for multi-file analysis; AI output never authoritative. |
| **`v0.3` Unfixed Bugs Carry-Over** (Discover Inspect->Install TOCTOU, unbounded preview read, missing-Origin cookie POST, false `verified`) | Security/reliability gaps in Studio & Diagnostics | Keep `v0.3` limits explicitly documented; fold clean fixes for non-release-manager items into D1/D2/Studio updates with fresh tests and review. |
| **Unverified Harnesses** (`Claude Code` end-to-end AGC loop, Windows `flock` locking, 256k auto-compaction determinism) | False support claims | Label `Claude Code` as `unverified` until D3 real-task test passes; document macOS/Linux locking & best-effort compaction explicitly. |
| **External `E1`/`E3` OSS & CLI Metadata Staleness** (OSS versions/licenses/CLI flags cited at `E1`/`E3`) | Upstream changes invalidate reuse assumptions | Re-verify actual versions, licenses, ToS, and interfaces at each subsequent WP (`D1`/`D2`/`E2-MVP`/etc.) kickoff before any adoption. |

### 9.4 Confirmed User Decisions (`2026-12-12`)

1. **Decision 1 — Governance Profile & Catalog (`D1`):** Adopt backward-compatible `agc-catalog/v2` (resources, sources, locations, dependencies, integrity) + optional `profile.json` (user-defined governance policy, classification, routing, optional review). No duplicate governance semantics across both files; Profile never copies full user Markdown/Skill bodies and preserves SSOT references; `v1` retains original strict behavior and error semantics; missing/corrupt required config for the Personal Profile never silently degrades to zero-governance; new users can explicitly choose MD + Skills only (`0` workflows, `0` review); live `v1` central library is never auto-migrated or modified; do not invent a speculative generic policy language.
2. **Decision 2 — Track E Ordering:** Confirmed suggested dependency sequence `D1 → D2 → E2-MVP → D3 → E1 / AI-min → E3` (advisory sequence, not blanket implementation authorization). `E2-MVP` prioritizes existing Antigravity logs + the `T5` governance-miss case first, followed by Codex cross-harness verification (not required to build all 4 log parsers in v1). Preserve `Declared`/`Resolved`/`Observed` and `E/M/U/NA/AU` rules.
3. **Decision 3 — AI Adapter Backend (`AI-min` / `E3`):** `AI-min` prioritizes user-authorized `codex exec` first and `omp` second (order adjustable based on verified capability, ToS, quota, and interface evidence). Never make Codex, OMP, or any vendor an irreplaceable Core dependency; never auto-purchase APIs or alter existing model/permission configs. Logical roles (`Main Agent`, `Governance Analyst`, `Workflow Extractor`, `Prompt Optimizer`, `Independent Reviewer`) may reuse the same backend, while AI analysis != Independent Review `PASS`. Not implemented in D1.
4. **Decision 4 — Existing Hardening Issues:** Never reopen `V031-PREPR`, never bulk-merge or cherry-pick `3fc4ae0`, and never adopt `agc-release.py`. Route residual defects by functional ownership: `Agent Diagnostics -> D2 Adapter`; `Inspect-to-Install -> standalone limited Skills Manager fix`; `Bounded Preview -> GUI file preview`; `HTTP Origin/CSRF -> standalone limited security fix`; `Manifest/Version Consistency -> actual install/release approach`; `Shutdown/Backup Cleanup -> lifecycle module`. Only include a fix in an active WP if it directly affects that WP's correctness, security, or acceptance; keep unimplemented fixes marked unresolved and subject any reused candidate logic to fresh assessment, verification, and independent review.
5. **Decision 5 — D0 Closure & `WP-D1-01` Authorization:** Authorized to finalize, review (`D0-REVIEW` same gate/budget), open, and merge the D0 pure-docs PR to `main` (via expected HEAD protection) without modifying live `v0.3-649cb90`, followed by separate authorization for `WP-D1-01` only (zero authorization for D2, D3, E1, E2, or E3).

---

## 10. Confirmed Product Requirements & Scope Boundaries (`2026-12-12` Sync — Requirements Only, Unimplemented)

> [!NOTE]
> This section records user-confirmed product requirements synchronized at `WP-D2-01` closure. Recording requirements here is **NOT** implementation authorization; each future capability still requires separate scoped WP authorization and verification.

### 10.1 Governance Onboarding (Basic Access vs. Optional Intelligence Strictly Separated)
First-time onboarding supports three user-selectable paths without mandating personal governance rules or splitting existing Markdown:
1. **`Preserve` (Zero Extra AI):** Deterministically discover/scan supported agent entries, directories, standard Skill metadata, explicit references, and register them in `Catalog` (`v2`). Users may reference an existing whole Markdown file verbatim without splitting or extracting workflows, choose `skills_only`, or manually associate workflows. Only minimal entry pointers/configs are added without rewriting original prose.
2. **`Minimal Adaptation` (Zero Extra AI):** Deterministically convert known entry formats, paths, references, and delimited managed blocks via built-in Config Adapters while validating overrides, size limits, permissions, and compatibility (with preview, confirmation, atomic backup, and restore). Arbitrary natural-language rewriting is prohibited; unmappable or ambiguous semantics are surfaced as `unknown`/incompatible for manual user association or optional AI analysis — never silently degraded.
3. **`Governance Refactor` (Optional AI):** Runs **only** upon explicit user selection over user-authorized scope, emitting structured semantic findings, candidate Catalog/Profile drafts, split/merge proposals, and candidate Diffs backed by `file:line:sha256` citations while preserving unknowns.
- Basic Onboarding (`Preserve` + `Minimal Adaptation` + manual GUI classification/binding + external workflow format/license/safety/compatibility checks) MUST be independently deliverable with **zero** extra AI APIs or JSON expertise required.

### 10.2 Visual Profile Designer (Declarative Binding Only)
- Shares the Catalog resource browser with Workflow Designer while mutating ONLY structured Profile files (e.g., `profile.json`), using stable resource identifiers (never duplicating Markdown/Skill prose and never invoking AI prompts per drag/drop).
- Users can drag/select Workflows onto task classifications, domains, and `default` routes; UI clarifies that `routes[].workflows` is a matched resource set (multiple non-default routes may match; `default` applies only when none match) rather than an ordered execution engine.
- Catalog registration (importing assets) and Profile binding (enabling routes) remain distinct steps; required rules/gates cannot be accidentally stripped without explicit warning, and conflicts/unknowns are surfaced clearly.

### 10.3 Visual Workflow Designer (Graph Semantics & Single-Authority Invariant)
- Models internal execution steps, conditional decisions, Skill references, sub-workflows, branches, bounded/explicit loops, return paths, and termination.
- **Semantics Rule:** Directed edges and conditions define workflow semantics — canvas coordinates affect visual layout only (dropping onto an edge inserts along that edge). Profile references only the Workflow ID, not internal node order. No speculative universal Workflow DSL or runtime execution engine.
- Zero-AI support covers manual graph assembly, supported structured import, deterministic template Markdown rendering, and structural checks (missing refs, invalid edges, unreachable branches, missing loop exit conditions). Loops are valid workflow structures (distinct from resource dependency cycles, which remain blocked).
- **Single-Authority Invariant (No Competing Dual SSOT):**
  - *Existing Markdown Workflows:* Original Markdown stays authoritative; the graph is a derived view (manual linking or optional AI extraction). Edits emit reviewable Markdown diffs/patches only, staying read-only or confirmation-gated whenever lossless round-tripping cannot be guaranteed.
  - *GUI-Created Workflows:* May persist one minimal structured authoritative definition that deterministically generates Agent-readable Markdown/SKILL output registered in `Catalog`; derived Markdown is never edited independently as a second source of truth.

### 10.4 Isolated Optional Intelligence (`Standard` vs. `Intelligence` Boundary)
- `Standard` (deterministic Core, CLI, Config/Trace, Basic Onboarding, Manual Designers) and `Intelligence` (optional AI analysis) represent a capability boundary inside **one** product, never separate paid tiers or forced runtime dependencies.
- Default OFF; uses user-authorized backends (`codex exec`, `omp`, local models, or explicit opt-in APIs within verified ToS/quota limits without automatic purchases). Single-document extraction prefers single-shot zero-tool calls; multi-file inspection uses real OS/Harness read-only isolation (never prompt-only boundaries) and disables if isolation cannot be verified.
- AI outputs structured proposals/diffs ONLY with **zero** direct write access to AGC source, installed releases, Integration Skill, live governance, permissions, auth, or Reviewer isolation. After user confirmation of an exact diff, deterministic code validates path whitelists, schema, references, SHA-256 freshness, backups, and conflicts before writing.
- Share one governance semantic extraction/analysis capability across Intelligent Onboarding, NL Workflow graph extraction, Conflict checking, and Prompt optimization rather than building four separate AI subsystems.

### 10.5 Confirmed Product Boundary & Governance Invariants
- **One** AGC package, **one** CLI (`agc`), **one** optional Studio GUI, **one** shared `agc-integration` Skill, **one** logical Central Library, **three** logical Adapters (`Config`, `Trace`, `AI`).
- Preserve user MD, Skills, Workflows, and YAML in place; AGC manages governance without prescribing user rules. Runtime decisions/classifications/semantic branches belong to the Main Agent; security isolation belongs to native Harness/OS boundaries; AGC outputs are never authorization, Review PASS, or proof of live compliance without corroborating observed trace/tool evidence (`E/M/U/NA/AU`).

---

## 11. Confirmed Product Architecture Boundaries, Multi-Agent Model & Coexistence Requirements (`2026-12-13` Sync — Requirements Only, Unimplemented)

> [!NOTE]
> This section persists user-confirmed product positioning, non-core boundaries, multi-agent concurrency semantics, and future Orca / T3 Code coexistence requirements at `WP-D2-G` kickoff (`main @ 23d89fe`, live `v0.5.1-23d89fe`). Recording requirements here is **NOT** implementation authorization for D3, Onboarding, Profile Designer, Workflow Designer, Analytics, AI Intelligence, or compatibility verification execution.

### 11.1 Core Governance Positioning (`A1`)

**AGC = Agent Governance Core.** AGC focuses strictly on **Governance** — defining, managing, composing, adapting, observing, and optimizing Agent governance rules, governance architecture, Workflows, and Skills:

- **Six Core Functional Areas:**
  1. **Rules:** Global and project-level native governance instructions (`GEMINI.md`, `AGENTS.md`, `CLAUDE.md`, etc.).
  2. **Workflows:** Stages, steps, conditions, branches, bounded/explicit loops, and gates.
  3. **Skills:** Discovery, installation, updates, dependencies, compatibility checks, and single-copy reuse.
  4. **Profiles:** Governance resource combinations, applicability conditions, and dynamic routing.
  5. **Agents Integration:** Native governance entry wiring via the shared `Config Adapter`.
  6. **Analytics:** Execution trace analysis, governance adherence (`E/M/U/NA/AU`), miss detection, and optimization suggestions.
- **Retained Product Capabilities:** Basic Onboarding (§10.1), Visual Profile Designer (§10.2), Visual Workflow Designer (§10.3), and Optional AI Intelligence (§10.4).
- **Resource Ownership:** Capabilities such as `Engineering Quality`, `Review Routing`, and `Resource Routing` remain ordinary **Skills** or **Workflows**, never dedicated standalone AGC Core modules; companion YAML/configs (e.g., reviewer model manifests) remain managed alongside their owning Skill or Workflow.
- **Governance Neutrality:** AGC stays governance-neutral and never forces any personal governance framework as the default mandate for other users.

### 11.2 Explicit Non-Core Scope (`A2`)

AGC explicitly excludes lifecycle ownership over:
- Plugin management or plugin marketplaces;
- MCP Server management;
- Agent orchestration, task scheduling, session lifecycle, or workspace management;
- Standalone Agent/Subagent Definition management platforms;
- Project system architecture, product/business requirements, or ordinary business documentation;
- Databases, API contracts, or other domain business resources;
- Agent accounts, authentication stores, model serving endpoints, or host/OS permission management systems.

Rules, Workflows, and Skills managed by AGC may **reference** such resources, but referencing them never transfers lifecycle management to AGC. Future inclusion requires separate empirical evaluation; **do not** pre-build modules, abstractions, or speculative interfaces for non-core domains.

### 11.3 Global-First Multi-Agent Concurrency & Optional Project Rules (`A3`)

- **Global Shared Governance Default:** Compatible agents primarily share global governance via a single native global integration per agent type (`one-time global setup`).
- **Arbitrary Primary Agent Selection:** Users may choose any compatible agent freely as the active primary coordinator for a given task without host-wide or project-wide lock-in:
  - Different projects may use different primary agents;
  - Different worktrees within the same project may use different primary agents concurrently;
  - A single work package may relay across compatible agents while keeping original authorization, project state, cumulative `substantial_author_families`, and `Review Budget` intact;
  - Multiple `Antigravity`, `Codex`, and `OMP` primary sessions may run concurrently on one host (for example, four parallel development lines in one repository: two `Antigravity`, one `Codex`, and one `OMP`).
- **No Rigid Binding & Parallel Isolation:** Do not enforce a mandatory `Project × Agent × Workflow` binding or a machine-wide active primary-agent toggle. Concurrent write work packages must maintain isolated work scopes, worktrees, per-task snapshots (`.agc/tasks/<task_id>.json`), and `Review Budget` state; cross-agent handoff of a single work package follows strict **single-writer responsibility**.
- **Optional Project-Level Rules:** Project-level `AGENTS.md` / `GEMINI.md` / `.agents/rules/` belong under AGC `Rules` management, are strictly **optional** (never a prerequisite to use AGC), respect native agent precedence/directory scoping, and default to `Preserve` across the confirmed three Onboarding modes (`Preserve`, `Minimal Adaptation`, `Governance Refactor`). AGC never forces project file relocation, manages project business details, or duplicates external project management systems.

### 11.4 Orca / T3 Code Governance-Orchestration Coexistence (`A4` — Future Verification Track, Unstarted)

`Orca` and `T3 Code` are designated as an upcoming specialized **compatibility verification track** (requirements only today; zero implementation started):

- **Role Separation & Single Progression Owner:**
  - `Governance Workflow` defines governance phases, rules, Skills, and required gates.
  - `Execution Workflow` (e.g., native harness, `Orca`, or `T3 Code`) owns runtime task scheduling, worker dispatch, and execution transitions.
  - Each work package must have **one explicit lifecycle progression owner** so two workflows never independently advance the same state machine.
- **Supported Coexistence Modes:**
  1. **AGC Workflow-Led:** AGC Workflow drives lifecycle stages/gates while native harness / `Orca` / `T3 Code` executes and dispatches workers.
  2. **External Workflow-Led:** When the user explicitly selects an external Execution Workflow to lead lifecycle progression, AGC supplies applicable `Rules`, `Skills`, and governance constraints without restarting a duplicate lifecycle.
  3. **Lightweight (`skills_only`) Mode:** User selects existing `skills_only` / lightweight rules mode on demand.
- **Non-Overridable Governance Invariants:**
  - External workflows must never silently bypass user-mandated governance gates; irreconcilable conflicts with mandatory rules must be reported and stop affected work (`BLOCKED`).
  - Subagents/dispatched workers inherit parent authorization, role, active stage, applicable governance, existing gate outcomes, and scope boundaries instead of restarting the full workflow.
  - External task completion statuses never equate to Independent Review `PASS`, and external retries never reset `Review Budget`.
- **Verification Scope & Architecture Boundary:** Future real compatibility verification must cover all three modes above plus parallel worktrees, cross-agent handoff, native rule loading, and permission boundaries. AGC remains **soft governance + passive CLI** (`no` hard workflow engine, task scheduler, `Orca`/`T3 Code` management module, or generic workflow translator); only minimal necessary adaptation will be evaluated if future empirical runs expose concrete gaps.
- **Governance Adherence Regression Input (`Case E2-NEG-01`):** Retain the sanitized `v0.5.1` production adherence-drift session (`docs/VERIFICATION_WP_D2G.md`) as a structured negative benchmark input for future `E2-MVP` Governance Analytics (`E/M/U/NA/AU`), clearly separating non-existent AGC CLI faults from native symlink/permission boundaries, model/soft-governance entry gaps (addressed minimally via `<PERSONAL_GOV_REPO>` entry-order and anti-improvisation wording with zero `agc_core`/`agc_studio` changes), and standalone runtime `Auto Compact` env-var inheritance diagnostics.
