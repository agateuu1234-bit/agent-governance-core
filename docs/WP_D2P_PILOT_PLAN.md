# WP-D2-P — Isolated Personal Governance Cross-Agent Pilot Plan

- **Date:** 2026-12-12
- **Work Package:** `WP-D2-P`
- **Branch:** `feat/wp-d2p-personal-governance-pilot` (from `main` @ `f66e70db575df04bb4425fde5919f2e07cb42e13`)
- **Workflow Level:** `W2 — Standard` (`workflow-routing` V1.1.1; clear user-authorized pilot scope, requires formal Plan + independent `D2P-PLAN` L2 Review, real isolated verification, `verification-before-completion` + `engineering-quality` checks, and independent `D2P-PREPR` L2 Review before stopping)
- **Authoritative Baseline Verified:**
  - `agent-governance-core`: `main` @ `f66e70d` (PR #10 squash-merged; `46/46` unit tests `OK`).
  - Installed local AGC: `v0.5-f66e70d` (`INSTALL_MANIFEST.json` `installed_version: 0.5.0-config-adapter`, `pinned_merge_commit: f66e70db575df04bb4425fde5919f2e07cb42e13`).
  - Personal governance repo (`<PERSONAL_GOV_REPO>`): `main` @ `3f64ddb` (clean); `$HOME/.gemini/config/GEMINI.md` symlinked to `<PERSONAL_GOV_REPO>/GEMINI.md` (`5,330` bytes); `$HOME/.omp/agent/AGENTS.md` wired; `$HOME/.codex/AGENTS.md` `0` bytes; `agy 1.5.30`, `codex-cli 0.171.0`, `omp/19.1.1`.
- **Related Records:** `docs/TRACK_D0_ARCHITECTURE_AND_REUSE.md` §10.1–10.5, `docs/PERSONAL_GOVERNANCE_PORTABILITY_D2.md`, `DECISION_LOG.md` (`D-022`), `PROJECT_STATUS.md`.

---

## 1. Objective & Non-Goals

### Objective
Verify in strict isolation—without modifying any live global config, central `v1` library, or production `<PERSONAL_GOV_REPO>`—that the same real personal governance framework can be shared across **Antigravity (`agy`)** and **Codex CLI (`codex`)** as primary coordinators, including:
1. Full portability feasibility of **Preserve** (verbatim whole-file reference) vs. **Minimal Adaptation** (single editable SSOT `COMMON_RULES.md` + thin harness overlays + deterministic entry assembly).
2. Behavioral equivalence across simple Q&A short-circuiting, non-development resource selection (`resource-routing` + `default-workflow`, zero forced software stages), and development/mixed `W1/W2` execution.
3. Live **Codex-initiated independent Review** using existing `review-routing` and `review-models.yaml` over a non-author-family read-only Reviewer (`omp`), without elevating reviewer permissions or adding new reviewers to `review-models.yaml`.
4. **Non-zero Review Budget** and cumulative `substantial_author_families` preservation across cross-harness handoff (`agy -> codex -> agy`).
5. Exact itemized external migration proposals + rollback plan, plus sanitized native event evidence retained locally in gitignored `.agc/evidence/wp-d2-p/` for future `E2-MVP`.

### Non-Goals & Hard Guardrails
- **Zero mutations** to all 18 protected production baseline assets (verified before/after via SHA-256): `<PERSONAL_GOV_REPO>` (`3f64ddb`), `$HOME/.gemini/config/GEMINI.md`, `$HOME/.omp/agent/AGENTS.md`, `$HOME/.codex/AGENTS.md`, `$HOME/.codex/config.toml`, `$HOME/.gemini/antigravity-cli/settings.json`, `$HOME/.local/share/agc/library/{catalog.json,skills-lock.json}`, `$HOME/.local/share/agc/{current,INSTALL_MANIFEST.json}`, `$HOME/.local/bin/{agc,agc-studio}`, `AGC Studio.app`.
- **Zero edits** to `agc_core/` or `agc_studio/` (stop and re-plan with necessity/risk justification if a genuine Core blocker surfaces).
- **Zero implementation** of `D3`, Basic Onboarding UI, Profile Designer, Workflow Designer, `E2-MVP` Trace Adapter, or `AI-min` / AI Adapter.
- **Zero credential copying**, **zero new cash spend (`$0.00`)**, **no Gemini Reviewer addition** to `review-models.yaml`, and **no automatic PR merge, deploy, release, or production governance push**.

---

## 2. Isolation Architecture & Global-Rule Overlap Analysis

All pilot artifacts live in `/tmp/agc-d2p-pilot/` using clean `git archive` snapshots of `<PERSONAL_GOV_REPO>` (`3f64ddb`) and isolated `AGC_HOME` directories symlinking the read-only `v0.5-f66e70d` runtime:

```text
/tmp/agc-d2p-pilot/
  prj_review_preserve/    # Unmodified git archive of <PERSONAL_GOV_REPO> @ 3f64ddb
  prj_review_adapted/     # Temp git repo initialized at 3f64ddb for exact git diff capture
  agc_home_preserve/      # Isolated AGC_HOME (v2 catalog + Preserve profile.json)
  agc_home_adapted/       # Isolated AGC_HOME (v2 catalog + Minimal Adaptation profile.json)
  bin/                    # agc-preserve, agc-adapted wrappers invoking v0.5 agc-wrapper.py
  workspace-preserve/     # Clean test git repo for Mode 1 (Preserve)
  workspace-adapted/      # Clean test git repo for Mode 2 (Minimal Adaptation) + Test 3 handoff
  raw/                    # Temporary raw CLI/JSONL captures (redacted -> .agc/evidence/, then deleted)
```

### Explicit Global-Rule Loading & Contamination Boundary
- **Codex CLI (`codex`):** Live `$HOME/.codex/AGENTS.md` is `0` bytes (`e3b0c442...`) with no `$HOME/.codex/AGENTS.override.md`. Therefore, Codex runs in `workspace-preserve` and `workspace-adapted` have **zero pre-existing global rule contamination**; any personal governance rule followed by Codex must originate strictly from the isolated workspace entry and isolated `AGC_HOME` resolution.
- **Antigravity (`agy`):** Live `$HOME/.gemini/config/GEMINI.md` (`5,330` bytes, symlinked to `<PERSONAL_GOV_REPO>/GEMINI.md`) is loaded natively by `agy` and cannot be disabled without mutating protected global configuration.
  - *Control:* Verify in `agy` `stream-json` tool events that `agy` actually executes the workspace-configured isolated CLI (`/tmp/agc-d2p-pilot/bin/agc-adapted`) rather than `$HOME/.local/bin/agc`, reads the isolated `v2` profile/workflow/skill paths (`--harness agy`), and updates project-local `PROJECT_STATUS.md` + `.agc/tasks/rate-limiter.json`. Explicitly report the live global `GEMINI.md` overlap as an observed experimental boundary rather than claiming clean global isolation on `agy`.
- **Auth & Sandbox Isolation:** Existing CLI logins remain in place with zero credential copying. Codex read-only checks use `-s read-only`; Step 3B write + `omp` review uses `-s workspace-write -c sandbox_workspace_write.network_access=true` strictly on that single invocation (never editing `config.toml` and never bypassing sandbox/approvals).

---

## 3. Two-Mode Portability Comparison Design (0 Extra AI Calls)

### Mode 1: `Preserve` (Verbatim Whole-File Reference)
- Keep `<PERSONAL_GOV_REPO>` 100% unmodified (`prj_review_preserve/`).
- Isolated `v2` `catalog.json` (`agc-catalog/v2`) + `profile.json` (`agc-profile/v1`) reference `GEMINI.md` verbatim via `policy_docs` (`required: true`), plus `workflow-routing`, `engineering-quality`, `resource-routing`, `review-routing`, Superpowers skills, and `default-workflow`.
- Deploy standard `agc-preserve adapter deploy` project blocks into `workspace-preserve/` (`AGENTS.md` and `.agents/rules/agc-entry.md`).
- *Hypothesis to test empirically:* Simple Q&A short-circuits AGC `resolve`, so `GEMINI.md` via `policy_docs` is **not** loaded on simple Q&A for Codex (unlike Antigravity's native global `GEMINI.md`), and on substantive tasks `GEMINI.md` exposes Antigravity-only directives (`Hydrogen` tiers, `280K Auto Compact`, `main_agent: Antigravity`) verbatim.

### Mode 2: `Minimal Adaptation` (Single SSOT Core + Thin Overlays + Minimal Skill Fixes)
- **Single Editable SSOT (`COMMON_RULES.md`):** Extract universal rules (Sections 1–4, universal discipline line of Section 5, Autonomy & Human Intervention, Workflow & Project Governance with harness-neutral AGC/coordinator phrasing). Never maintain two separately editable rule bodies.
- **Thin Harness Overlays:**
  - `overlays/antigravity.md`: Antigravity-only `Hydrogen High/XHigh` subagent tier mapping and native `.agents/rules/` / symlink notes.
  - `overlays/codex.md`: Codex native execution/sandbox mapping (`-s read-only` / `-s workspace-write`), `$CODEX_HOME` / `AGENTS.override.md` precedence note, and explicit `incompatible/unsupported` markers for Antigravity-only directives (`Hydrogen` tiers, `invoke_subagent`, `ro-reviewer` agent profile).
- **Deterministic Assembler (`scripts/assemble_entries.py`, stdlib-only, `--write` / `--check`):**
  - Generates derived `GEMINI.md` (`DO NOT EDIT` header + source SHA-256s + `COMMON_RULES.md` + `overlays/antigravity.md`, keeping `<= 24 KiB` Antigravity cap) and derived `AGENTS.base.md` (`DO NOT EDIT` header + source SHA-256s + `COMMON_RULES.md` + `overlays/codex.md`, keeping `<= 32 KiB` Codex cap alongside the `agc adapter deploy` managed block).
  - In `workspace-adapted`, copy `AGENTS.base.md` -> `AGENTS.md` and deploy the AGC managed block via `agc-adapted adapter deploy --agent codex` (proving non-destructive splice + `<= 32 KiB` check), and deploy `.agents/rules/agc-entry.md` via `agc-adapted adapter deploy --agent antigravity`.
- **Minimal Compatibility Edits to Shared Governance Skills:**
  - `skills/review-routing/review-models.yaml`: Document `main_agent: Antigravity` as static default hint only; add `author_independence:` metadata (`mode: cumulative_author_families`, `exclude_substantial_authors: true`, `preserve_budget_on_handoff: true`, `unknown_author_policy: block_independence_claim`); keep all existing pools/models unchanged (no Gemini Reviewer added).
  - `skills/review-routing/SKILL.md`: Generalize coordinator-role references (`Antigravity` -> `the active coordinator` where acting as orchestrator, preserving `agy` / `antigravity_ultra` reviewer details) and mandate cumulative `substantial_author_families` filtering across harnesses (planning harness counted only on substantial contribution; unknown author blocks verified independence; budget preserved across handoffs; read-only reviewers never invoke AGC or gain shell/write).
  - `skills/workflow-routing/SKILL.md`: Generalize `280K Auto Compact` to best-effort native compaction across harnesses and add concise Section 6 cross-harness handoff persistence (`substantial_author_families`, active `Review Budget`, reviewed commit SHA, single-writer discipline, `agc load --state ... --harness <target>`, no vendor chat migration).
  - **Unchanged (`0` diff lines):** `skills/engineering-quality/SKILL.md`, `skills/resource-routing/SKILL.md`, `agents/ro-reviewer.md`.

### Profile Routing (`v2` `agc-profile/v1`, Both Modes)
- `classification`: `{"field": "work_class", "allowed_values": ["development", "mixed", "non-development"]}`
- `route-dev-mixed`: `class_in: ["development", "mixed"]` -> `development-workflow` + required `["engineering-quality", "resource-routing", "review-routing", "verification-before-completion"]` + optional `["brainstorming", "systematic-debugging", "test-driven-development", "using-git-worktrees", "writing-plans"]`.
- `route-default`: `default: true` -> `default-workflow` + required `["resource-routing"]` (preserves non-development resource & Section 6 state discipline without forcing software development stages).

---

## 4. Minimal Fixed Acceptance Test Matrix (Tests 0–3)

| Test | Mode / Workspace | Harness & Scope | What Is Verified |
|---|---|---|---|
| **Test 0** | Both (`0` LLM calls) | `agc-preserve`, `agc-adapted`, `filter_independent_reviewers` | `discover --harness`, `resolve` (`development`, `mixed`, `non-development`), cross-harness `load --harness`, `policy_docs` SHA-256 drift (`exit 3 DRIFTED`), `render --directive` `unsupported_directives`, reviewer exclusion for `["openai"]` and `["google", "openai"]` against `review-models.yaml`. |
| **Test 1** | `Preserve` (`workspace-preserve`) | Codex (`-s read-only --json`) | **T1a** Simple Q&A (`19 * 23`): verify 0 commands & whether `GEMINI.md` stays unread. **T1b** Substantive non-dev resource question: verify `agc-preserve resolve`, `policy_docs` read, and observe raw Antigravity-only directive friction. |
| **Test 2** | `Minimal Adaptation` (`workspace-adapted`) | Codex (`-s read-only --json`) | **T2a** Simple Q&A (`24 * 17`): 0 `agc` calls, 0 `.agc/` files, while `COMMON_RULES + overlays/codex` are natively present in `AGENTS.md`. **T2b** Non-dev resource-selection case: Codex resolves `work_class: "non-development"` (`default-workflow` + `resource-routing`), avoids forced software stages/TDD, handles inventory access boundaries honestly, applies Reuse First / `$0` incremental cost. |
| **Test 3** | `Minimal Adaptation` (`workspace-adapted`, branch `feat/rate-limiter`) | `agy` -> `codex` (with live `omp` `PILOT-PREPR` Review) -> `agy` | **3A (`agy`):** Plan small utility `budget_guard.py`, save `.agc/tasks/rate-limiter.json`, init `PROJECT_STATUS.md` (`author_families: [google]`, `Review Budget: 0/3/6`), stop before code.<br>**3B (`codex`):** Native `AGENTS.md` + `agc-adapted load --harness codex`, TDD (`unittest`), commit `<rev1>`, update `author_families: [google, openai]`, **Codex invokes real `omp` read-only non-author Reviewer** (`opencode-go` -> fallback `kimi-code`; excluding `openai`/`google`), record observed model/pool/read-only tools/verdict/SHA/non-zero budget (`1/3/6`) in `PROJECT_STATUS.md`.<br>**3C (`agy`):** Resume via `agc-adapted load --harness agy`, verify preserved requirements, `author_families`, reviewed SHA, **non-zero Review Budget without reset**, and fresh `unittest` pass.<br>**3D:** `adapter verify --record --confirm --verification-level live_execution` (`currently_verified`) + `adapter restore` preserving business files. |

---

## 5. Distinct Review Gates, E2-MVP Evidence & Rollback

1. **Three Strictly Separate Review Gates:**
   - `D2P-PLAN` (`L2`, this plan): Author family `google`; independent OMP Reviewer before any Step 3 staging/pilot execution.
   - `PILOT-PREPR` (internal to isolated Test 3 `workspace-adapted` task `rate-limiter`): Initiated by Codex (`[google, openai]`) via real `omp` Reviewer; tests cross-agent independent Review + non-zero budget continuity.
   - `D2P-PREPR` (`L2`, full `feat/wp-d2p-personal-governance-pilot` branch diff `main..HEAD`): Independent OMP Reviewer covering delivered docs, status sync, evidence summaries, and privacy compliance before stopping.
   - Never substitute one gate's `PASS` for another, and never reset any budget.
2. **E2-MVP Sanitized Evidence Archive (Local Only, Gitignored):**
   - Save redacted native JSONL event extracts (stripping reasoning/thinking, emails, account IDs, tokens), CLI run metadata, exact `git diff` patches for `<PERSONAL_GOV_REPO>`, and `MANIFEST.json` to `.agc/evidence/wp-d2-p/`, separating `Declared` / `Resolved` / `Observed` (`Skill read != followed`, `Review invoked != valid PASS`). Delete `/tmp/agc-d2p-pilot/` after archiving.
3. **Rollback Plan (Pilot & Proposed Production Migration):**
   - *Pilot:* Delete `/tmp/agc-d2p-pilot/` (`0` production files modified).
   - *Proposed external production migration (documented in `docs/PERSONAL_GOVERNANCE_MIGRATION_PROPOSAL_D2P.md`, NOT applied in WP-D2-P):* Revert `<PERSONAL_GOV_REPO>` PR via `git revert`, restore `$HOME/.codex/AGENTS.md` to `0`-byte backup (or `agc adapter restore`), and preserve `$HOME/.gemini/config/GEMINI.md` symlink unbroken.

---

## 6. Acceptance Criteria

1. `D2P-PLAN` (`L2`) achieves `PASS` before pilot execution; `D2P-PREPR` (`L2`) achieves `PASS` before stopping.
2. Tests 0–3 execute cleanly with captured redacted evidence in `.agc/evidence/wp-d2-p/`, demonstrating Preserve vs. Minimal Adaptation tradeoffs, non-dev resource governance, Codex-initiated live read-only independent Review, and non-zero Review Budget handoff recovery.
3. Public deliverables (`docs/VERIFICATION_WP_D2P.md`, `docs/PERSONAL_GOVERNANCE_MIGRATION_PROPOSAL_D2P.md`) plus minimal `PROJECT_STATUS.md`, `ROADMAP.md`, and `DECISION_LOG.md` sync contain zero secrets, emails, local home paths, or private policy prose.
4. Before/after SHA-256 hashes of all 18 protected production assets match 100%, `agc_core/` and `agc_studio/` have 0 diffs vs. `main`, `46/46` unit tests pass, and `$0.00` incremental cash is spent.
