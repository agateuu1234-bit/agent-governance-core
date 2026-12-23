# WP-EFF-02A Verification & Optimization Report — Minimal Governance Overhead Reduction

- **Date:** 2026-12-15
- **Work Package:** `WP-EFF-02A` (`work_class: development`, `domains: ["software-engineering"]`, `harness: agy`, `Workflow Level: W2 — Standard`)
- **Snapshot:** `.agc/tasks/wp-eff-02a.json`
- **Repositories & Branch Separation (Strictly Separated):**
  - `agateuu1234-bit/agent-governance-core` (`Prj_AGC`): `feat/wp-eff-02a-minimal-overhead` (branched from `docs/wp-eff-01b-minimal-validation @ 663e5fb`, PR #17) — generic AGC CLI `--compact`, `skills/agc-integration/SKILL.md` (`v0.2.3`), tests, evidence, and proposals.
  - `<PERSONAL_GOV_REPO>`: `feat/wp-eff-02a-governance-loading` (isolated temporary worktree branched from `main @ b6657dc`) — personal `review-routing/SKILL.md` & `workflow-routing/SKILL.md` loading/deduplication clarifications and `tests/test_assemble_entries.py` regression checks only.
- **Production & Cash Boundaries:** Live `AGC v0.6-d4a8d47`, central `Catalog v1` (`24` skills), central `skills-lock.json`, live `<PERSONAL_GOV_REPO>` `main @ b6657dc`, live global `GEMINI.md`/`AGENTS.md` entries, `COMMON_RULES.md`, `overlays/*.md`, `review-models.yaml` (`v1.8.2`), `settings.json`, `config.toml`, `auth.json`, and all `19/19` protected baseline hashes remain **unchanged** (`0` merges, `0` deployments, `$0.00` incremental cash spend).

---

## 1. Deliverable 1 — Minimal Actual Diff Summary

| Repository | File | Purpose | Scope Boundary |
|---|---|---|---|
| `Prj_AGC` | `agc_core/resolver.py` | Added pure projection helpers `_compact_asset_ref`, `_compact_policy_doc`, `_compact_optional_skill`, `_compact_classification_fields`, `compact_resolve_payload`, `compact_load_payload`. | Zero changes to `resolve_task`, `load_state`, `--save` full snapshots, hashes, exit codes, or `AgcBlockedError`. |
| `Prj_AGC` | `agc_core/cli.py` | Added `--compact` flag to `resolve` and `load`, minified `_emit(..., compact=True)` output. | Pre-CLI `examples/integrations/agc-wrapper.py` bootstrap errors keep `indent=2` JSON unchanged. |
| `Prj_AGC` | `skills/agc-integration/SKILL.md` | Bumped `v0.2.2 -> v0.2.3`; documented `--compact` (noting default full JSON and full `--save` unchanged) and continuous-session deduplication without static cache markers. | Preserves Skip Gate, Recovery Precedence, `PERMISSION_DENIED` read-only vs. mutating boundaries, and fail-closed hard stops. |
| `Prj_AGC` | `tests/test_resolver.py`, `tests/test_wrapper.py`, `tests/test_analytics.py` | Added `5` unit tests (`test_resolve_compact_*`, `test_load_compact_*`, `test_integration_skill_v023_*`, `test_wrapper_compact_*`, `test_compact_resolve_and_load_preserve_conservative_analytics_semantics`). | Verified TDD Red -> Green (`83/83` full suite OK). |
| `Prj_AGC` | `docs/WP_EFF_02A_IMPLEMENTATION_PLAN.md`, `docs/VERIFICATION_WP_EFF_02A.md`, `PROJECT_STATUS.md`, `DECISION_LOG.md`, `ROADMAP.md` | W2 plan (`EFF02A-PLAN L2 PASS`), verification metrics, proposals, and status sync. | `HOME_PATH_HITS=0`. |
| `<PERSONAL_GOV_REPO>` | `skills/review-routing/SKILL.md` (§3) | Clarified reading `review-models.yaml` on demand immediately before an actual independent review (not at normal task startup; no mechanical re-reads while valid/undrifted/in-context). | Reviewer Priority, models/efforts, round reuse, independence, fallback, escalation, `Review Budget`, and billing limits untouched; `review-models.yaml` untouched. |
| `<PERSONAL_GOV_REPO>` | `skills/workflow-routing/SKILL.md` (§§3–4, §6) | Clarified on-demand optional Superpowers stage loading, continuous-session deduplication without static cache markers, and unchanged full compaction/change/handoff/drift recovery. | `W1/W2/W3` stages and required `Catalog v1` skills untouched. |
| `<PERSONAL_GOV_REPO>` | `tests/test_assemble_entries.py` | Added regression checks for new loading/deduplication rules and byte-invariance of `COMMON_RULES.md`, `overlays/*.md`, `GEMINI.md`, `AGENTS.*.md`, `review-models.yaml`. | Verified TDD Red -> Green (`8/8` tests + `assemble_entries.py --check` OK). |

---

## 2. Deliverable 2 — `resolve` / `load` Output Byte & Token Comparison (`omp toks`)

Measured with `omp toks --json` (`omp/19.1.1`) against the exact `WP-EFF-01B` `parse-duration-seconds` development task JSON under the `Catalog v1` (`24`-skill) production layout (`.agc/evidence/wp-eff-02a/toks_comparison.json`):

| Artifact / Command Output | Bytes | Lines | `kimi-k2` | `o200k_base` | `claude-v3` | Delta (`kimi-k2` / Bytes) |
|---|---:|---:|---:|---:|---:|---|
| `agc resolve --harness omp` (full default) | `6,373` | `154` | `1,915` | `1,953` | `2,268` | Baseline |
| `agc resolve --compact --harness omp` | `2,366` | `1` | `531` | `563` | `656` | **`-72.3%` tok / `-62.9%` B** (`-1,384` tok) |
| `agc load --harness omp --state <snap>` (full default) | `3,793` | `99` | `1,223` | `1,243` | `1,448` | Baseline |
| `agc load --compact --harness omp --state <snap>` | `1,065` | `1` | `263` | `283` | `334` | **`-78.5%` tok / `-71.9%` B** (`-960` tok) |
| Saved `--save .agc/tasks/<id>.json` (full vs `--compact`) | `2,486` | `—` | — | — | — | **`0` B diff** (`identical_except_timestamp: true`) |
| `skills/agc-integration/SKILL.md` (`v0.2.2 -> v0.2.3`) | `12,383 -> 13,128` | `77 -> 78` | `2,689 -> 2,846` | `2,745 -> 2,907` | `3,055 -> 3,229` | `+157` tok (`+745` B) |
| `<PERSONAL_GOV_REPO>/skills/review-routing/SKILL.md` | `21,256 -> 21,940` | `95 -> 95` | `3,829 -> 3,953` | `3,822 -> 3,948` | `4,311 -> 4,448` | `+124` tok (`+684` B) |
| `<PERSONAL_GOV_REPO>/skills/workflow-routing/SKILL.md` | `13,969 -> 14,333` | `76 -> 76` | `2,517 -> 2,588` | `2,515 -> 2,587` | `2,847 -> 2,927` | `+71` tok (`+364` B) |

**Net Deterministic Governance Payload Accounting (`kimi-k2`):**
- Single `resolve` startup path (`integration + resolve + workflow-routing + review-routing`): `+157 + 71 + 124 - 1,384 = -1,032` `kimi-k2` tokens (`-2,214` B) net reduction in canonical startup payload, before counting avoided premature `review-models.yaml` reads (`-2,947` `kimi-k2` tokens / `-12,592` B on tasks with `0` reviews).
- Startup + recovery (`resolve` + `load`): `-1,384 - 960 + 352 = -1,992` `kimi-k2` tokens net reduction.
- Note: Full `resolve_full` on the current `24`-skill catalog measured `6,373` B (`1,915` `kimi-k2` tokens) vs `WP-EFF-01B`'s `6,328` B (`1,900` `kimi-k2` tokens) due to slight path/skill metadata differences on disk; `resolve_compact` keeps all `optional_skills` `name`, `path`, `description`, `domains`, `tags`, `requires`, and non-default `harness_compatibility` / `integrity_ok: false` so semantic skill selection remains intact (higher information retention than `WP-EFF-01B`'s minimal `301`-token prototype).

---

## 3. Deliverable 3 — Actual Loading Chain & Observable Live Arm C Re-Test (`n=1` Caveat)

Using the exact `WP-EFF-01B` isolated OMP setup (`omp/19.1.1`, `kimi-code/kimi-for-coding`, `--thinking low`, `--no-context-files --no-rules --no-skills --no-extensions --no-session --mode json --print`, `$0.00` cash, `0` ChatGPT calls; `.agc/evidence/wp-eff-02a/arm_c_opt_metrics.json`), `1` targeted Arm C re-test (`arm-c-opt`) was executed against an isolated staging environment pointing to candidate `agc_core` + `agc-integration` `v0.2.3` + candidate `<PERSONAL_GOV_REPO>` skills:

| Metric | `WP-EFF-01B` Arm D (No AGC, Direct `b6657dc`) | `WP-EFF-01B` Arm C (Live `v0.6`, Full `resolve`) | `WP-EFF-02A` Arm C Re-test (`--compact` Candidate, `n=1`) | Observation |
|---|---:|---:|---:|---|
| **Turns (Model Requests)** | `9` | `11` | `17` | `n=1` low-thinking model spent Turns 3–6 probing `resolve --help` and guessing `--task-json` before reading `agc-integration/SKILL.md` at Turn 7 |
| **Wall-Clock Duration (s)** | `42.836` | `52.235` | `80.012` | Matches `+6` turns (`+3` JSON schema errors + `+1` filtered re-`resolve` + TDD sub-doc read) |
| **Session Total Uncached `input`** | `22,125` | `34,644` | `37,442` | `+2,798` vs `01B` Arm C due to pre-`SKILL.md` CLI trial-and-error (`Turns 3–6`), Turn 9 duplicate `--compact` pipe, & `writing-good-tests.md` |
| **Session Total `cache_read`** | `186,643` | `272,122` | `328,343` | Higher cumulative cache_read tracks `17` vs `11` turns (not quota consumption) |
| **Session Total `output`** | `7,332` | `8,359` | `10,736` | Model also wrote chunked `5000`-digit `int()` handling |
| **`agc resolve --compact` Used** | `N/A` | `No` | **`Yes`** (`Turns 8, 9`) | Agent discovered `--compact` autonomously from `agc-integration/SKILL.md` `v0.2.3` |
| **`review-models.yaml` First Read** | **Turn 2** (`2,947` tok) | `null` (Never) | **`null` (Never)** | No premature manifest read in non-review `W1` task |
| **Gov File Reads (Unique / Dup)** | `6 / 0` | `6 / 0` | `8 / 0` | `0` duplicate file reads (`test-driven-development/SKILL.md` + `writing-good-tests.md` loaded at implementation) |
| **Hidden Functional Grading** | `33 / 33` | `33 / 33` | **`33 / 33`** | All valid, `TypeError`, and `ValueError` cases passed |
| **Repo `unittest -v`** | `13 / 13` (`returncode=0`) | `9 / 9` (`returncode=0`) | **`13 / 13` (`returncode=0`)** | Clean TDD Red -> Green on `feat/parse-duration` |
| **`kimi-code` Quota (`omp usage --json`)** | — | `+2.54%` 7d (matrix) | `5h: 0% -> 0%`, `7d: 9.59% -> 9.59%` | Nominal headroom; `$0.00` cash |

> **Methodological Caveat (`n = 1`):** This targeted re-test is `n = 1` and subject to single-run LLM stochasticity (here, `kimi-for-coding --thinking low` inverted Step 1 of the global entry by calling `agc resolve --help` and guessing `--task-json` three times before reading `agc-integration/SKILL.md` at Turn 7, adding `5` extra exploratory turns and `1` filtered re-call at Turn 9). No retry was run because the functional run exited `0` and passed `33/33` hidden cases. Deterministic byte/token savings from `--compact` are established separately by `omp toks` (`-72.3%` on `resolve`, `-78.5%` on `load`).

---

## 4. Deliverable 4 — Governance Quality, Safety, Analytics & Recovery Verification

1. **`Prj_AGC` Full Regression (`83/83` tests `OK`, `0` failures, `0` errors, `0` skips):**
   - Verified `resolve --compact` vs full parity across `legacy_v1`, `agc-catalog/v2` + `agc-profile/v1`, custom classification, `policy_docs`, `optional_skills` filtering (`integrity_ok: false`, non-`undeclared` `harness_compatibility`, non-empty metadata retained; default boilerplate dropped), and valid short tasks without `--save`.
   - Verified `load --compact` flattened projection on `LOADED`, `DRIFTED` (including early-return `profile_drifted` / `policy_docs_drifted` omitting `policy_docs` identically to `load_state`), `BLOCKED` (`MISSING_STATE_FILE`, `TASK_MISMATCH`, `WORKSPACE_MISMATCH`), `harness_changed`, `untrusted_paths_rebound`, and exact exit codes (`0/1/2/3`), while never inventing `optional_skills`.
   - Verified default CLI output (without `--compact`), full `--save` snapshots (`sha256` + `package_sha256`), and pre-CLI wrapper bootstrap `PERMISSION_DENIED` (`indent=2`) remain untouched.
   - Verified `agc_core/analytics.py` (`analyze_trace`) on `resolve --compact` and `load --compact` traces: preserves `not_provided` (`NA`) without declared config, preserves conservative **`U` (`unverified_content_version` / `HISTORICAL_GOVERNANCE_UNVERIFIED`)** when `--library` / declared config is supplied (never fabricating `aligned` / `E`), retains `profile_sha256`-based `version_mismatch` (`U` / `GOVERNANCE_VERSION_MISMATCH`), retains `task_mismatch` (`AU`), preserves `cross_harness_reverification` (`E`) via retained `saved_harness`/`harness_changed`, and preserves `fail_closed_on_blocked_or_drifted`.
2. **`<PERSONAL_GOV_REPO>` Full Regression (`8/8` tests `OK` + `assemble_entries.py --check` `OK`):**
   - Verified `COMMON_RULES.md`, `overlays/{antigravity,codex,omp}.md`, `GEMINI.md`, `AGENTS.codex.md`, `AGENTS.omp.md`, and `review-models.yaml` match `main @ b6657dc` byte-for-byte.
   - Verified `review-routing/SKILL.md` keeps Reviewer Priority, models/efforts, previous-round reuse, independence, fallback, escalation, `Review Budget`, and billing limits intact, and `workflow-routing/SKILL.md` keeps full compaction/task-change/session-switch/cross-harness-handoff/drift/uncertain-continuity recovery intact without static cache markers.
3. **Protected Production Baseline Invariance (`19/19` SHA-256 Match):**
   - Confirmed via `snapshot_protected.py` before and after `WP-EFF-02A` (`0` mismatches; `$0.00` cash).

---

## 5. Deliverable 6A — Next-Batch Global Entry & Integration Skill Slimming Proposal (**NOT Applied — Awaiting Separate Authorization**)

### 5.1 Duplication Audit (`COMMON_RULES.md`, `overlays/*.md`, `skills/agc-integration/SKILL.md`)

1. **`COMMON_RULES.md` (`7,606` B / `1,470` `kimi-k2` tokens) vs. `skills/agc-integration/SKILL.md` (`13,128` B):**
   - `COMMON_RULES.md` lines `5–18` (`Mandatory AGC Dynamic Governance Startup Sequence`, `~1,978` B) duplicate `agc-integration/SKILL.md` §§1–5 (`Skip Gate`, `Resolved Executor`, `--save`, `PERMISSION_DENIED` Section 4 recovery, `policy_docs` / `optional_skills` handling, fail-closed advisory status). Meanwhile, normal startup **still reads `agc-integration/SKILL.md`** on Turn 1, so embedding those integration details in `COMMON_RULES.md` pays their token cost twice per session.
   - `COMMON_RULES.md` lines `57–70` (`Workflow & Project Governance`) split prose across `### 1`, `### 2`, and `### 3` repeating `workflow-routing Section 6`, `review-routing`, and `Skipped` caveats already stated in lines `17` and `Workflow Routing`.
2. **`overlays/{antigravity,codex,omp}.md`:**
   - `overlays/codex.md` lines `4–5` and `overlays/omp.md` lines `4–7` restate `Read .../agc-integration/SKILL.md`, `Section 4` `PERMISSION_DENIED` rules, `Mode A (Resolved Executor)`, and `Independent Reviewer Isolation` rules already defined in `COMMON_RULES.md`.
   - `overlays/antigravity.md` (`1,911` B), `codex.md` (`2,177` B), and `omp.md` (`2,274` B) also carry verbose multi-bullet `Unsupported Antigravity Directives` blocks (`~450` B per overlay) that can be stated in one concise bullet without losing any rule.
3. **`skills/agc-integration/SKILL.md` (`v0.2.3`, `13,128` B / `2,846` `kimi-k2` tokens):**
   - Repeats `"avoiding needless re-reads while resources remain valid, undrifted, and continuously in context"` in §1, §4.3, and §5.1, repeats `Recovery Precedence` wording in §1 and §4, and repeats `legacy_v1 or personal development profiles` clauses in both §4.3 and §5.1–5.2 (~`1,100` B / `~230` tokens reducible in a follow-up patch once global entry slimming is authorized).
   - **Invariant preserved:** Normal startup still reads canonical `agc-integration/SKILL.md` (not skipped, and zero personal workflow rules or generic AGC CLI mechanics are hardcoded into global entries).

### 5.2 Measured Slimming Impact (Offline `omp toks`, Proposal Only)

| Target Entry | Current (`b6657dc`) | Proposed Slimmed | Net Reduction |
|---|---:|---:|---|
| `COMMON_RULES.md` | `7,606` B (`1,470` `kimi-k2`) | `4,947` B (`975` `kimi-k2`) | **`-2,659` B (`-35.0%`) / `-495` `kimi-k2` (`-33.7%`)** |
| `GEMINI.md` (`agy`, cap `24 KiB`) | `9,517` B (`1,950` `kimi-k2`) | `5,993` B (`1,247` `kimi-k2`) | **`-3,524` B (`-37.0%`) / `-703` `kimi-k2` (`-36.1%`)** |
| `AGENTS.codex.md` (`codex`, cap `32 KiB`) | `9,783` B (`2,019` `kimi-k2`) | `5,879` B (`1,213` `kimi-k2`) | **`-3,904` B (`-39.9%`) / `-806` `kimi-k2` (`-39.9%`)** |
| `AGENTS.omp.md` (`omp`) | `9,880` B (`1,994` `kimi-k2`) | `5,672` B (`1,158` `kimi-k2`) | **`-4,208` B (`-42.6%`) / `-836` `kimi-k2` (`-41.9%`)** |

### 5.3 Concrete Minimal Slimming Diff Proposal (**Do Not Apply Without Authorization**)

```diff
--- a/COMMON_RULES.md
+++ b/COMMON_RULES.md
@@ -2,20 +2,16 @@
 
 Prefer correctness and simplicity over speed. Use judgment for trivial tasks. Follow applicable project-specific requirements. MUST/REQUIRED (and equivalent explicit commands) are binding; MUST NOT/PROHIBITED forbid; SHOULD defaults may be overridden for concrete reasons; MAY/OPTIONAL allow discretion.
 
-## Mandatory AGC Dynamic Governance Startup Sequence
+## Mandatory AGC Startup & Recovery Gate
 
 **Agent Context Is Disposable. Project State Is Durable.**
 
-- **Skip Gate:** Skip AGC only for casual Q&A, tiny self-contained micro-tasks, or genuinely continuous, unchanged steps inside an already-resolved task.
+- **Skip / Continuity Gate:** Skip AGC only for casual Q&A, tiny self-contained micro-tasks, or genuinely continuous unchanged steps in an already-resolved session. Recovery after compaction, task/scope shift, session switch, cross-harness handoff, or uncertain continuity always takes precedence.
 - **Role Boundaries:**
-  - **Resolved Executor:** When parent delegation already provides complete resolved governance (workflow, stage, canonical paths, scope constraints), verify and execute that parent-authorized stage directly without re-running the entire workflow (re-resolve only on material scope/risk shift or detected drift; never expand parent authorization).
-  - **Read-Only Independent Reviewer:** MUST NOT invoke AGC, MUST NOT enter development workflows, and NEVER gains shell, edit, write, or delegation tools.
-- **4-Step Mandatory Startup Sequence (execute in exact order before formal planning, coding, or review):**
-  1. **Classify Domain & Read Canonical Integration Skill First:** Identify the task type/work class and domain(s) needed for resolution, then read the active harness's canonical `agc-integration/SKILL.md` **first** (never attempt blocked harness skill symlinks before AGC resolution).
-  2. **Resolve/Load & Authorized Snapshot Persistence:** Run `agc resolve` or `agc load` with `--harness <token>` (handling `PERMISSION_DENIED` per `agc-integration/SKILL.md` Section 4 without treating AGC as absent). For substantial tasks, persist `.agc/tasks/<task_id>.json` (`--save`) and keep authoritative task records current before coding; **never** expand native read-only permissions on your own to save a snapshot—if authorized snapshot persistence cannot complete safely, report `BLOCKED` and stop affected execution.
-  3. **Read All Applicable Resolved Governance Resources:** Actually read **every** applicable canonical `path` returned in `workflows`, `required_skills`, `selected_skills`, and `policy_docs` (following `agc-integration/SKILL.md` Sections 4–5 for optional resources: read all `required: true` + existing applicable optional `policy_docs`, and load `optional_skills` on demand per resolved workflow/task without skipping `workflow-routing`-required stages/skills) **before** classification, planning, coding, or review.
-  4. **Enforce Work-Class Stages & Manifest-Backed Review:** For **development and applicable mixed work**, explicitly state `W1/W2/W3` classification and required gates from `workflow-routing` before coding (do **not** impose `W1/W2/W3` or software engineering stages on non-development tasks—follow the resolved domain workflow or `default-workflow`). Never invoke any independent reviewer before reading canonical `review-routing/SKILL.md` and `review-models.yaml` (never improvise unmanifested reviewer commands).
-- AGC is advisory only (never authorization, OS enforcement, or Review `PASS`). Never bypass `BLOCKED`, `DRIFTED`, or missing/corrupt required governance assets—stop affected work or re-resolve cleanly. Fall back to shared governance only when AGC CLI is genuinely unavailable and all mandatory governance constraints remain satisfied.
+  - *Resolved Executor:* Follow parent-supplied workflow, stage, canonical paths, and scope directly (re-resolve only on scope/risk shift or drift; never expand authorization).
+  - *Read-Only Independent Reviewer:* MUST NOT invoke AGC or enter development workflows, and NEVER gains shell, edit, write, or delegation tools.
+- **Required Sequence:** Unless validly skipped or already resolved, read your overlay's canonical `agc-integration/SKILL.md` first, run `agc resolve --compact` / `agc load --compact` (handling `PERMISSION_DENIED` per Integration Skill §4; persist `--save .agc/tasks/<task_id>.json` only within authorized workspace permissions), read every applicable canonical `path` (`policy_docs`, `workflows`, `required_skills`, `selected_skills`; load `optional_skills` on demand without skipping `workflow-routing`-required stages), and verify `review-routing` + `review-models.yaml` before invoking any independent reviewer.
+- AGC is advisory only (never authorization or Review `PASS`); stop on `BLOCKED`/`DRIFTED` or unreadable required assets.
 
 ## 1. Think Before Coding
 
@@ -54,21 +50,6 @@
 
 ## Workflow & Project Governance
 
-### 1. Dynamic Governance & Development Workflow
-
-Follow the **Mandatory AGC Dynamic Governance Startup Sequence** above (recovery after session changes, context compaction, context loss, or uncertain continuity takes precedence over routine continuation).
-
-**Development & Mixed Work:** Use Superpowers as the development methodology. `workflow-routing` governs stage selection and explicitly overrides conflicting native workflow defaults; Superpowers governs execution of selected stages subject to these overrides. Apply `engineering-quality` within those stages; `review-routing` governs required independent reviews.
-
-**Non-Development Work:** Follow the AGC-resolved domain workflow or `default-workflow` without imposing software development stages.
-
-For all substantial project work, MUST follow `workflow-routing` Section 6 for durable requirements, authorized work packages, state updates, handoff and recovery after session changes or context compaction. AGC snapshots never replace authoritative project state. Before resource-dependent planning, selection, acquisition or adding dependencies/infrastructure, MUST consult `resource-routing` regardless of work class or workflow level. Simple tasks retain existing lightweight stages and required gates.
-
-### 2. Independent Review
-
-Use `review-routing` for all required independent reviews, including subagent reviews. Never self-approve or bypass required gates or project attestations.
-
-### 3. GitHub-First Project Management
-
-- Keep project code and documentation under Git version control hosted on GitHub; use branches, commits, issues, PRs, and releases/tags as appropriate. MUST keep secrets and private resource/state records out of public repositories; use controlled local storage where needed.
-- Develop on dedicated branches or worktrees, never commit directly to `main`, and deliver changes through PRs.
+- **Development & Mixed Work:** Superpowers governs execution, while `workflow-routing` governs stage selection (`W1/W2/W3`, overriding stricter native defaults), `engineering-quality` governs quality verification, `review-routing` governs independent reviews (never self-approve), and `resource-routing` applies before resource/model/dependency/infra planning or acquisition. For substantial work, maintain durable state and recovery records per `workflow-routing` §6 (AGC snapshots never replace project state).
+- **Non-Development Work:** Follow the AGC-resolved domain workflow or `default-workflow`.
+- **GitHub-First Project Management:** Version code and non-sensitive docs on dedicated branches/worktrees (never commit directly to `main`, deliver via PRs); keep secrets and private state/resource records out of public repos.
```

```diff
--- a/overlays/antigravity.md
+++ b/overlays/antigravity.md
@@ -1,8 +1,6 @@
 ## Harness Overlay — Antigravity (`agy`)
 
-- **Subagent Tier Selection:** Default routine internal development subagents (implementation, tests, internal non-independent spec/quality checks, research) to Hydrogen High: pass `Model="inherit"` when confirmed in the Hydrogen High Executor, otherwise `Model="flash"`. Use `Model="pro"` (Hydrogen XHigh) for complex problems, subtle invariants or when stuck. This does not change `review-routing`.
-- **Native Entry, Symlink Override & Active CLI:**
-  - Global `$HOME/.gemini/config/GEMINI.md` symlinks to this repository's `GEMINI.md` (`<= 24 KiB` rule limit) and requires no per-project `AGENTS.md`/`GEMINI.md`.
-  - Always read the canonical integration skill path first: `<HOME>/.local/share/agc/current/skills/agc-integration/SKILL.md` and run `agc ... --harness agy` (`v0.5.1` read-only vs. `--save`/mutating recovery in Section 4).
-  - **`<skills>` Symlink Override (`agy 1.5.29+`):** Antigravity's native `<skills>` list advertises symlink paths under `$HOME/.gemini/config/skills/` (`workflow-routing`, `review-routing`, `engineering-quality`, `resource-routing`) that are rejected by native path-protection boundaries. **Do NOT call `read_file` on `$HOME/.gemini/config/skills/*` symlinks**; always read the canonical `path` values returned by `agc resolve` / `agc load` (falling back to `<PERSONAL_GOV_REPO>/skills/<name>/SKILL.md` only if AGC CLI is genuinely unavailable).
-- **Auto Compact Safety Net:** Retain existing `280K Auto Compact` native/launcher environment configuration; noting that launcher/environment inheritance (e.g., Orca env inheritance) is best-effort and not assumed deterministic **never** relaxes or cancels `workflow-routing` Section 6 handoff or compaction-recovery requirements.
+- **Subagent Tier Selection:** Default routine internal development subagents to Hydrogen High (`Model="inherit"` when confirmed in Hydrogen High Executor, else `Model="flash"`; `Model="pro"` for complex invariants/stuck). Does not alter `review-routing`.
+- **Active AGC Entry (`--harness agy`):** Global `$HOME/.gemini/config/GEMINI.md` symlinks to `GEMINI.md` (`<= 24 KiB`). Integration Skill: `<HOME>/.local/share/agc/current/skills/agc-integration/SKILL.md`.
+- **`<skills>` Symlink Override (`agy 1.5.29+`):** **Never call `read_file` on `$HOME/.gemini/config/skills/*` symlinks** (rejected by native path protection); use canonical paths from `agc` (falling back to `<PERSONAL_GOV_REPO>/skills/<name>/SKILL.md` only if AGC CLI is genuinely unavailable).
+- **Auto Compact Safety Net:** Retain `280K Auto Compact` where configured (best-effort; never relaxes `workflow-routing` §6 recovery).
```

```diff
--- a/overlays/codex.md
+++ b/overlays/codex.md
@@ -1,10 +1,6 @@
 ## Harness Overlay — Codex CLI (`codex`)
 
-- **Native Execution & Sandbox:** Use Codex CLI native execution and sandbox containment (`-s read-only` for inspection/Q&A, `-s workspace-write` for authorized edits; never weaken `$CODEX_HOME/config.toml` or bypass sandbox/approvals).
-- **Precedence, Global-First Entry & Size Cap:** Codex loads `$CODEX_HOME/AGENTS.override.md` > `$CODEX_HOME/AGENTS.md` and ancestor-to-workspace `AGENTS.override.md` > `AGENTS.md` > `project_doc_fallback_filenames`, subject to `project_doc_max_bytes` (default `32 KiB`). Deploying generated `AGENTS.codex.md` at `$CODEX_HOME/AGENTS.md` provides shared global governance across projects without per-project `AGENTS.md`. Because `AGENTS.codex.md` already embeds complete canonical AGC Integration instructions, do not append a semantically duplicate `agc adapter deploy` managed block unless empirically needed.
-- **Active AGC Entry (`--harness codex`):** Read `<HOME>/.local/share/agc/current/skills/agc-integration/SKILL.md` and invoke `<HOME>/.local/bin/agc ... --harness codex` (applying `v0.5.1` read-only vs. `--save`/mutating permission handling in Section 4).
-- **Independent Review (`P1` One-Time Approval):** Invoke `omp_review` (per `review-routing` + `review-models.yaml`) via interactive Codex `on-request` single-command human approval (`0` permanent `.rules`, `0` credential copy, `0` auth broker). OMP `--tools read,grep,glob` is tool-level read-only filtering, not OS filesystem isolation.
-- **Explicitly Unsupported Antigravity Directives (Do Not Emulate):**
-  - `hydrogen_subagent_tiers` (`Model="inherit"|"flash"|"pro"`): unsupported on Codex; use Codex native model/effort parameters.
-  - `antigravity_builtin_tools` (`invoke_subagent`, `ro-reviewer` Antigravity agent): unsupported on Codex; use `omp_review` for read-only independent reviews.
-  - `280K Auto Compact`: Antigravity-specific compaction threshold; compaction recovery on Codex remains best-effort via `agc load --state <snapshot> --harness codex` and durable project state.
+- **Sandbox & Entry (`<= 32 KiB`):** Use native sandbox containment (`-s read-only` vs `-s workspace-write`; never weaken `config.toml` or bypass approvals). Deploy `AGENTS.codex.md` at `$CODEX_HOME/AGENTS.md` without redundant `agc adapter deploy` blocks.
+- **Active AGC Entry (`--harness codex`):** Integration Skill `<HOME>/.local/share/agc/current/skills/agc-integration/SKILL.md`; CLI `<HOME>/.local/bin/agc ... --harness codex`.
+- **Independent Review (`P1`):** Invoke `omp_review` via interactive Codex `on-request` single-command approval (`0` permanent `.rules`, `0` credential copy).
+- **Unsupported Antigravity Directives:** Ignore `hydrogen_subagent_tiers`, `antigravity_builtin_tools`, and `280K Auto Compact` (use Codex native model/effort and `agc load --harness codex`).
```

```diff
--- a/overlays/omp.md
+++ b/overlays/omp.md
@@ -1,11 +1,4 @@
 ## Harness Overlay — Oh My Pi (`omp`)
 
-- **Global-First Entry:** Generated `AGENTS.omp.md` is the SSOT target for `$HOME/.omp/agent/AGENTS.md`, loaded automatically in normal `omp` sessions without requiring per-project `AGENTS.md` (and mechanically suppressed in independent read-only Reviewer runs).
-- **Operational Roles:**
-  1. **Coordinator / Primary Agent & Mode B/C (Unresolved / Partially Resolved Autonomous Worker):** For substantive tasks, unresolved child domains, scope/risk shifts, or state recovery, execute the `COMMON_RULES.md` 4-step startup sequence using canonical `<HOME>/.local/share/agc/current/skills/agc-integration/SKILL.md` and `<HOME>/.local/bin/agc ... --harness omp` via `bash` strictly within inherited authorization boundaries.
-  2. **Mode A (Resolved Executor):** When parent delegation already provides resolved workflow, stage, canonical skill paths, and scope constraints, verify and follow that contract directly without re-classifying the entire project (re-resolve only on material scope shift or detected drift); never expand parent authorization.
-  3. **Independent Reviewer Isolation (`omp_review`):** Read-only Reviewers (`invocations.omp_review` in `review-models.yaml`) mechanically suppress global/project context files, rules, and skills via `--no-context-files --no-rules --no-skills` and restrict tools via `--no-tools --tools read,grep,glob` (or `[]` in `text_only` mode). Independent Reviewers MUST NOT invoke AGC, MUST NOT enter development workflows, and NEVER request `bash`, write, edit, or delegation tools.
-- **Explicitly Unsupported Antigravity Directives (Do Not Emulate):**
-  - `hydrogen_subagent_tiers` (`Model="inherit"|"flash"|"pro"`): unsupported on OMP; use OMP native model/thinking settings (`--thinking`).
-  - `antigravity_builtin_tools` (`invoke_subagent`, `ro-reviewer` Antigravity agent): unsupported on OMP; use configured OMP subagents or `omp_review` per `review-routing`.
-  - `280K Auto Compact`: Antigravity-specific compaction threshold; compaction recovery on OMP remains best-effort via `agc load --state <snapshot> --harness omp` and durable project state.
+- **Global Entry & Roles:** `AGENTS.omp.md` targets `$HOME/.omp/agent/AGENTS.md`. Primary/unresolved agents invoke `<HOME>/.local/bin/agc ... --harness omp` using `<HOME>/.local/share/agc/current/skills/agc-integration/SKILL.md`; `omp_review` (`review-models.yaml`) suppresses entries/skills via `--no-context-files --no-rules --no-skills` and restricts tools via `--no-tools --tools read,grep,glob`.
+- **Unsupported Antigravity Directives:** Ignore `hydrogen_subagent_tiers`, `antigravity_builtin_tools`, and `280K Auto Compact` (use OMP `--thinking` and `agc load --harness omp`).
```

---

## 6. Deliverable 6B — Minimal Design Proposal for Stage-Gating Currently-Required Skills (**NOT Applied**)

Currently under `Catalog v1`, `review-routing` (`3,829` `kimi-k2` tok) and `resource-routing` (`696` `kimi-k2` tok) are unconditional `required_skills` on `development-workflow`, forcing every `W1` fix (even with zero reviews or new resources) to load **`4,525` `kimi-k2` tokens** upfront. Notice `WP-EFF-02A` keeps `Catalog v1` untouched.

A minimal, fail-closed future path under `agc-catalog/v2` + `agc-profile/v1` (zero new rule engines or schedulers):
1. **Stage-Gated `stage_required_skills` Metadata (Optional Profile Field):** Allow `agc-profile/v1` routes to annotate `stage_required_skills` as `{ "<skill_name>": "<trigger_condition>" }` (for example: `review-routing -> before any spec/plan/subagent/pre-PR independent review`; `resource-routing -> before resource/model/compute/storage/dependency/infra planning or acquisition`), emitted as a compact list in `resolve --compact` / `load --compact` with canonical `path`.
2. **Fail-Closed Gate Invariants:**
   - Keep `engineering-quality`, `workflow-routing`, and `verification-before-completion` unconditional on development tasks.
   - `review-routing` remains **hard-required** before any independent review (`review-routing` + `review-models.yaml`) or PR gate; `analytics.py` checks `resolved_required_or_stage_gated_skills_read` when review or resource-planning events appear in the trace (`M` if review invoked without prior canonical `review-routing` + `review-models.yaml` read).
   - **Measured Potential Saving:** Deferring `review-routing` (`3,953` `kimi-k2` tok) + `resource-routing` (`696` `kimi-k2` tok) on local no-PR / no-new-dependency `W1` tasks avoids up to **`4,649` `kimi-k2` tokens (`17,961` B)** in Turn-2/3 prefix reads while preserving 100% gate coverage whenever a PR, review, or resource decision occurs.
