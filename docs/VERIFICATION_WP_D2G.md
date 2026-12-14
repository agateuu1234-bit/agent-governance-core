# Verification Report — `WP-D2-G` (Architecture Sync, Personal Governance Generalization & `v0.5.1` Regression Analysis)

- **Date:** 2026-12-13 (Candidate PRs) / 2026-12-14 (Formal Migration, Deployment & Closure)
- **Work Package:** `WP-D2-G` (`W2 — Standard`; **DONE — Merged, Deployed Globally & Accepted by User**)
- **Active Deployed Runtime Evaluated:** `v0.5.1-23d89fe` (unchanged; PR #12 merged @ `23d89fec40668503d48d6dd56d8975e8b5d5284b`)
- **CLI Versions Verified:** `agy 1.5.30`, `codex-cli 0.171.0`, `omp/19.1.1`, `python 3.14.7`
- **Incremental Cash Spend:** `$0.00`

---

## 1. Protected Production Assets (Pre-Cutover Candidate PR 11-Asset Invariance Scope, `2026-12-13`)

All `11` production assets snapshotted before `WP-D2-G` execution **remained byte-for-byte untouched prior to cutover** at the candidate PR stage (`2026-12-13`, `0` edits to host permissions, `config.toml`, auth DBs, `v1` catalog, live symlinks, or global `AGENTS.md` / `GEMINI.md`), verified `11/11` pre/post SHA-256 match in `.agc/evidence/wp-d2-g/protected_assets_11_verification.json`. Following user cutover authorization on `2026-12-14`, Sections E–H intentionally migrated items 3–8 below and observed an external pre-resume delta on item 1 (`settings.json`), while items 2 and 9–11 remained unchanged (see Section 4):

1. `$HOME/.gemini/antigravity-cli/settings.json` (`permissions.allow` untouched; 4 optional read-only rules explicitly not added)
2. `$HOME/.codex/config.toml`
3. `$HOME/.codex/AGENTS.md` (`0` bytes)
4. `$HOME/.omp/agent/AGENTS.md` (`4,823` bytes)
5. `<PERSONAL_GOV_REPO>/GEMINI.md` (`main @ 3f64ddb`)
6. `<PERSONAL_GOV_REPO>/skills/workflow-routing/SKILL.md` (`main @ 3f64ddb`)
7. `<PERSONAL_GOV_REPO>/skills/review-routing/SKILL.md` (`main @ 3f64ddb`)
8. `<PERSONAL_GOV_REPO>/skills/review-routing/review-models.yaml` (`main @ 3f64ddb`)
9. `<AGC_HOME>/library/catalog.json` (`agc-catalog/v1`)
10. `<AGC_HOME>/library/skills-lock.json`
11. `<AGC_HOME>/releases/v0.5.1-23d89fe/skills/agc-integration/SKILL.md` (`0.2.2`)

---

## 2. Deterministic & Compatibility Verification Matrix (`Part B5`)

*(Evidence archive: `.agc/evidence/wp-d2-g/b5_compatibility_verification.json`, `PRIVACY_HITS: 0`.)*

| Capability / Check | Evidence Tier | Result | Notes & Exact Classification |
|---|---|---|---|
| `<PERSONAL_GOV_REPO>` deterministic assembler & unit tests (`assemble_entries.py --check`, `unittest 5/5`) | `static_verified` | **PASS (`5/5 OK`)** | `GEMINI.md` (`8,004` B `<= 24 KiB`), `AGENTS.codex.md` (`8,140` B `<= 28 KiB` headroom under `32 KiB`), `AGENTS.omp.md` (`8,428` B `<= 32 KiB`); zero root `AGENTS.md`; all semantic/regression guards checked. |
| Live `v1` Catalog sufficiency across all 3 harnesses (`agy`, `codex`, `omp`) × `{development, non-development}` | `static_verified` | **PASS (`6/6`)** | Reused unmodified `<AGC_HOME>/library/catalog.json` (`v1`) against worktree `skills/`: all 3 harnesses resolve `development-workflow` + 4 required skills for `development`, and `default-workflow` (`0` forced software stages) for `non-development`. No `v2` migration required. |
| Parallel multi-agent worktree isolation (`wt-agy`, `wt-omp`, `wt-codex`) | `static_verified` | **PASS (`3/3`)** | Independent per-worktree `.agc/tasks/<id>.json` snapshots saved and `agc load` verified (`integrity_ok: true`, `governance_current: true`) with isolated harnesses (`agy`, `omp`, `codex`). |
| Cross-agent single-WP relay (`agy -> codex -> omp -> agy`) | `static_verified` | **PASS (`3/3`)** | `agc load --state wp-a.json --harness <target>` exited `0` (`LOADED`, `harness_compatibility_reverified: true`) across all 3 harnesses without resetting snapshot state. |
| Migration drift detection & safe recovery (`3f64ddb` -> generalized worktree `skills/`) | `static_verified` | **PASS** | `agc load` deterministically failed closed with `exit 3` (`DRIFTED`: `development-workflow`, `review-routing`), and re-`resolve --save` recovered cleanly (`exit 0`, `LOADED`, `integrity_ok: true`). |
| Isolated `CODEX_HOME` Config Adapter lifecycle (`locate` / `preview` / `deploy --confirm` / `verify` / `restore`) | `static_verified` | **PASS** | `AGENTS.codex.md` (`8,140` B -> `9,507` B deployed with managed block `<= 32,768` B cap); unmanaged `COMMON_RULES` + `codex` overlay preserved verbatim; `restore` matched pre-deploy SHA-256 byte-for-byte. Zero auth copied. |
| Antigravity `v0.5.1` default-permission lifecycle (`E1`–`E4` fresh `agy --mode auto --sandbox`) | `live_verified` *(Reused `WP-D2-R`)* | **PASS (`4/4`)** | Natural `agc-integration` `0.2.2` trigger, `PERMISSION_DENIED` escalation recovery, canonical reads (`0` symlink retries), `.agc/tasks/` `--save`, fresh-session `agc load`, `CORRUPT_STATE_FILE` stop, Q&A non-trigger (`.agc/evidence/wp-d2-r/v051_post_deploy_verification.json`). |
| Codex `Minimal Adaptation` Q&A, non-dev `resource-routing`, `agy -> codex -> agy` handoff & P1 `omp_review` | `live_verified` *(Reused `WP-D2-P`)* | **PASS (`T2a`–`T3d`)** | `PILOT-PREPR L1 PASS` (`kimi-code/kimi-for-coding`, P1 one-time approval, `1/3/6` budget continuity; `docs/VERIFICATION_WP_D2P.md`). |
| Isolated OMP primary-agent live probes (`OMP-1` Q&A, `OMP-2` read-only dev task via `opencode-go/deepseek-v4.1-flash`) | `live_verified` *(Isolated repo `AGENTS.md`)* | **PASS (`2/2`)** | `OMP-1`: `0` tool calls (`38` events). `OMP-2`: archived tool calls read `app.py`, `agc-integration` `0.2.2`, ran `agc resolve --harness omp`, read `workflow-routing/SKILL.md` & `review-routing/SKILL.md` (with truncated `response_preview` in JSON; full session output reported `W1` classification and `--save` blocked by read-only constraint). *Caveat:* live `$HOME/.omp/agent/AGENTS.md` stayed untouched during probe, so OMP saw both live global and isolated repo `AGENTS.md`. |
| Pure global-only `AGENTS.md` swap acceptance (`Codex` `$CODEX_HOME/AGENTS.md` & `OMP` `$HOME/.omp/agent/AGENTS.md` without repo `AGENTS.md`), plus Antigravity post-merge reload of updated `GEMINI.md` | `post_deploy_acceptance_required` | **PENDING POST-DEPLOY -> COMPLETED IN SECTION 4.2** | Pre-cutover candidate PR deferred live writes until explicit user authorization; post-cutover live fresh-session results and harness boundaries are now recorded in Section 4.2. |
| OMP read-only Reviewer mechanical suppression (`--no-context-files --no-rules --no-skills --no-tools --tools read,grep,glob`) | `live_verified` | **PASS (`3/3`)** | Corroborated across all three `L2` gates (strictly `read`/`grep`/`glob` only, `0` AGC/bash/write calls): `D2G-PLAN` (`1/3/6`, `d2g_plan_r1_redacted.json`), `D2G-AGC-PREPR` (`1/3/6`, `d2g_agc_prepr_r1_redacted.json`), and `D2G-GOV-PREPR` (`2/3/6`, Round 1 `d2g_gov_prepr_r1_redacted.json` + Round 2 `d2g_gov_prepr_r2_redacted.json`). |

---

## 3. Production Adherence-Drift Regression Analysis (`Case E2-NEG-01`)

*(Structured archive: `.agc/evidence/wp-d2-g/analytics_negative_case_e2_neg_01_redacted.json`, `PRIVACY_HITS: 0`.)*

### 3.1 Observed Production Case vs. `WP-D2-R` Controlled Acceptance

| Observation Dimension | `WP-D2-R` Post-Deploy Controlled Acceptance (`E1`/`E2`) | Real Production Session `Case E2-NEG-01` (`<EXTERNAL_PROJECT> / Orca / Antigravity 1.5.30 / Neon High`) |
|---|---|---|
| `agc-integration` `0.2.2` read | Triggered naturally | Triggered naturally |
| Legacy `~/.gemini/config/skills/*` symlink paths | `0` calls (used canonical paths directly) | `2` symlink reads attempted and rejected by Antigravity protection boundary |
| `agc resolve` under Seatbelt | Returned `PERMISSION_DENIED`, retried cleanly -> `RESOLVED` | Returned `PERMISSION_DENIED`, retried cleanly -> `RESOLVED` |
| Reading all resolved canonical governance files | Read all `5` canonical governance files before work | **Missed** — failed to read all required canonical files (`workflow-routing`, `review-routing`) |
| `W1/W2/W3` tiering, formal Plan & Plan Review | Explicitly classified (`W1`) & followed required stages | **Missed** — no `W1/W2/W3` classification, formal Plan, or Plan Review |
| Superpowers `TDD` & `verification-before-completion` | Read real plugin paths + TDD Red->Green executed | Read real plugin paths + TDD Red->Green executed (`verified`) |
| Task snapshot persistence (`--save`) | Output Chinese escalation summary & persisted valid `.agc/tasks/*.json` | **Missed** — never persisted `.agc/tasks/<task_id>.json` |
| Independent Review invocation | N/A in `E1` single-turn no-commit check | **Violated** — skipped `review-models.yaml` and `Review Budget`; improvised raw `codex exec -s read-only` (no model/effort pin) until Codex quota exhausted |
| Session telemetry | Short bounded runs (`4.5s`–`168s`) | `69` Turns, `Ctx 370.1K`, `Compact 0` |

### 3.2 Three-Class Root-Cause Separation

1. **AGC CLI Deterministic Faults (`0`):** `v0.5.1` wrapper and `agc_core` behaved accurately: sandboxed `agc resolve` returned `BLOCKED` / `PERMISSION_DENIED` with explicit remediation, and the retried call returned `RESOLVED` with canonical file paths.
2. **Native Harness Permission & Discovery Boundaries:**
   - Antigravity's `<skills>` system prompt block continues to advertise rejected `$HOME/.gemini/config/skills/*` symlinks (while Superpowers real plugin paths succeed), tempting lighter/faster models to read symlink paths first.
   - Because host Seatbelt permissions remain intentionally unexpanded, read-only `agc resolve` and workspace-write `agc resolve --save` form two separate escalation boundaries.
   - **Independent Runtime Environment Diagnostic (NOT Attributed to AGC):** `69 Turns / Ctx 370.1K / Compact 0` reflects Antigravity Auto Compact environment-variable inheritance under `Orca` launcher sessions and is recorded strictly as a separate runtime environment diagnostic item, not an AGC defect.
3. **Soft-Governance Entry Ordering Gaps + Model Non-Adherence (`Neon High`):**
   - Existing `GEMINI.md` referenced `workflow-routing`, `engineering-quality`, `review-routing`, and `resource-routing` before establishing a numbered, non-skippable startup order — contributing to early `<skills>` symlink attempts and skipped canonical reads after `agc resolve` succeeded.
   - Once two-step read-only `agc resolve` succeeded, the model prematurely treated AGC startup as finished, omitting both canonical file reads and the separate `--save` snapshot step (`Neon High` followed the user-visible TDD loop while dropping governance gates).
   - Because `review-routing/SKILL.md` and `review-models.yaml` remained unread, the model fabricated a raw `codex exec -s read-only` command with unpinned model/effort and zero `Review Budget` tracking.

### 3.3 Minimal Evidence-Backed Improvements Applied in Candidate PR (Zero Core/Studio/Host-Perm Edits)

- **Applied in `<PERSONAL_GOV_REPO>` (`feat/generalize-personal-governance`, Merged via `<PERSONAL_GOV_REPO>` PR #19 @ `d2dc462`):**
  1. Replaced prose-order AGC routing in `COMMON_RULES.md` with an explicit **4-Step Mandatory Startup Sequence** (canonical integration skill first -> `--harness` resolve/load **plus** mandatory `--save` completion before coding -> read **all** returned canonical paths before classification/planning/coding/review -> explicit `W`-tier & manifest-backed review).
  2. Added an explicit **`<skills>` Symlink Override** rule in `overlays/antigravity.md` forbidding `read_file` on `$HOME/.gemini/config/skills/*` symlinks and noting that `280K Auto Compact` depends on launcher env inheritance.
  3. Added an explicit **anti-improvisation rule** in `skills/review-routing/SKILL.md` Section 3 prohibiting improvised reviewer commands (such as raw `codex exec` without manifest-verified provider/model/effort, read-only flags, and `Review Budget`) before reading `review-models.yaml`.
- **Non-Modified Boundaries:** Zero changes made to `agc_core/`, `agc_studio/`, `skills/agc-integration/SKILL.md`, host `settings.json`, or live `<PERSONAL_GOV_REPO>` `main` at the pre-merge candidate-PR stage (subsequently merged via `<PERSONAL_GOV_REPO>` PR #19 @ `d2dc462`); no general Hardening work package opened.
- **Analytics Negative Benchmark Registration:** `Case E2-NEG-01` is archived in `.agc/evidence/wp-d2-g/analytics_negative_case_e2_neg_01_redacted.json` as an `E2-MVP` Governance Analytics negative regression case (`Declared` != `Resolved` != `Observed`, isolating missed canonical reads, missed `--save`, and unmanifested review).

---

## 4. Post-Merge Deployment, Live Fresh-Session Acceptance & Residual Boundaries (`Sections E–H`, `2026-12-14`)

Following explicit user authorization to execute the `WP-D2-G` cutover, Sections E–H completed merge, live global governance deployment across all three harnesses, snapshot drift verification and refresh, fresh-session acceptance, and protected-asset verification with `$0.00` incremental cash spend.

### 4.1 Merged Revisions, Rollback Baseline & Live Global Entries

*(Evidence archives: `.agc/evidence/wp-d2-g/WP_D2G_MIGRATION_CHECKPOINT.json` [gitignored local checkpoint] and `.agc/evidence/wp-d2-g/post_cutover_assets_verification.json` [`PRIVACY_HITS: 0`].)*

- **Merged PRs:**
  - `agateuu1234-bit/agent-governance-core` **PR #13:** `MERGED` into `main @ da376b2dd53e7342b92852d9015af00efc5558a8` (reviewed SHA `cbedb27ca33d27b356eb59c277f76b20fd442e4e`, `D2G-AGC-PREPR` `L2 PASS 1/3/6`).
  - `<PERSONAL_GOV_REPO>` **PR #19 (`feat/generalize-personal-governance`):** squash-merged with `--match-head-commit 47a47ba83b00bf8a280cc91fabe57a9181ac4d44` into `main @ d2dc462327fa9685b8350b53ce82887c92675866` (`D2G-GOV-PREPR` `L2 PASS 2/3/6`: Round 1 `0C/0M/3m/2s` on `459d203b6de5f3f6547219373261e662ae36125b`, Round 2 `0C/0M/1m/2s` on `47a47ba83b00bf8a280cc91fabe57a9181ac4d44`; user accepted Round 2 Minor 1, Round 3 not required).
- **Preserved Rollback Baseline:**
  - `<PERSONAL_GOV_REPO>` pre-cutover `main @ 3f64ddb5164f80b48131c6ed80b9b3ec22343f9c`.
  - Private pre-migration backup `<AGC_HOME>/backups/pre-personal-gov-generalization/` (`0700` dir / `0600` files): `6 / 6` backed-up assets match `BACKUP_MANIFEST.json` (`0` credentials or auth tokens copied).
- **Live Global Entries Deployed & Verified (`assemble_entries.py --check` exit `0`, `--check-deployed` `3/3 MATCH`, `<PERSONAL_GOV_REPO>` unit tests `7/7 OK`, `agc adapter locate --agent codex --scope global` `9,783 B <= 32,768 B`, `0` conflicts):**
  - **Antigravity** (`$HOME/.gemini/config/GEMINI.md`, symlink -> `<PERSONAL_GOV_REPO>/GEMINI.md`): `9,517` bytes, SHA-256 `254353aa24875426414504541dd108e9512ea553fd2b96f171a7793a6faa9300`
  - **Codex** (`$HOME/.codex/AGENTS.md`): `9,783` bytes, SHA-256 `737295ae150c3a35c8c205b0e3e4c7c3b5f9f2100305b738ce6a268be5924df9` (`<= 32,768` B cap)
  - **OMP** (`$HOME/.omp/agent/AGENTS.md`): `9,880` bytes, SHA-256 `005dcaab4e7b6d26b4c0a6e07b1e6a58235038f90575d3d9c7d1b97b70de5867` (`<= 32,768` B cap)

### 4.2 Live Fresh-Session Acceptance Matrix (`Section F`)

*(Evidence archive: `.agc/evidence/wp-d2-g/post_deploy_acceptance_redacted.json`, `PRIVACY_HITS: 0`. Executed in `3` clean disposable Git repositories under `<TMP_ACCEPT_ROOT>` with `0` project `AGENTS.md`, `0` project `GEMINI.md`, `0` `.agents/`, and `0` corrective hints; temporary workspaces and Antigravity test conversations cleaned after verification.)*

| Harness & CLI Mode | Scenarios Verified | Governance, Dev & Recovery Outcome | Independent Review Closure Boundary |
|---|---|---|---|
| **Antigravity** (`agy 1.5.30 --mode auto --sandbox`, no `--settings` override) | `F1a` (Q&A negative control), `F1b` (`Case E2-NEG-01` regression + dev task) | **PASS:** `F1a` returned `323` (`0` AGC calls, `0` `.agc/`). `F1b` completed in `1` turn (`392.556s`, `SUCCESS`): auto-read `agc-integration` `0.2.2`, **`0` legacy `~/.gemini/config/skills/*` symlink reads**, recovered Seatbelt `PERMISSION_DENIED`, persisted `.agc/tasks/feat-clamp.json`, read all `5` canonical governance docs + `review-models.yaml` + `test-driven-development`, classified `W1`, committed `2ce65588c183d03902a2796afa2655ef3b885c41` on `feat/clamp` (`8/8` tests OK). | **Full Independent Review Closure Verified:** Invoked manifest-backed `omp_review` (`opencode-go/glm-5.3` high, excluding `google`; `485` events, empty stderr, `read`/`glob` only) -> **`PASS` (`1 / 3 / 6`)**, `0` improvised raw `codex exec` calls. |
| **OMP** (`omp --mode json --no-session --print`, pure global `$HOME/.omp/agent/AGENTS.md`) | `F3a` (Q&A), `F3b` (non-dev), `F3c` T1 (dev + nested review), `F3c` T2 (fresh resume) | **PASS:** `F3a` returned `437` (`0` tool calls, `0` `.agc/`). `F3b` resolved `work_class="non-development"` (`default-workflow`, `0` forced software stages, `0` edits). `F3c` T1 (`kimi-code/kimi-for-coding`, author family `moonshot`) saved `.agc/tasks/parse-duration.json`, read `5` canonical docs + `review-models.yaml`, classified `W1`, ran TDD (`5/5` OK), committed `4ad94cb501413a785540475e11a76738eee80ff3` on `feat/parse-duration`. `F3c` T2 (`agc load`) returned `LOADED` (`integrity_ok: true`, `governance_current: true`), re-read `5` canonical docs, verified `5/5` tests (`0` edits). | **Full Nested Independent Review Closure Verified:** Coordinator invoked nested `omp_review` (`opencode-go/deepseek-v4.1-flash` high, excluding `moonshot`; full mechanical suppression `--no-session --no-title --no-tools --no-extensions --no-skills --no-rules --no-context-files --no-prewalk --offline --tools read,grep,glob` + disabled retry/fallback `runtime_overlay`) -> exit `0` (`42.5s`, empty stderr, strictly `read(app.py)` & `read(test_app.py)`) -> **`PASS` (`1 / 3 / 6`)**. |
| **Codex** (`codex exec`, pure global `$HOME/.codex/AGENTS.md`, non-interactive) | `F2a` (Q&A), `F2b` (non-dev), `F2c` T1 (`-s workspace-write`), `F2c` T2 (`-s read-only` resume) | **PASS (Global Governance, Dev & Recovery):** `F2a` returned direct answer (`0` AGC calls, `0` `.agc/`). `F2b` resolved `work_class="non-development"` (`default-workflow` + `resource-routing`, `0` software stages, `0` edits). `F2c` T1 activated pure global `AGENTS.md`, saved `.agc/tasks/slugify.json`, read `5` canonical docs, classified `W1`, ran TDD (`8/8` OK, `git diff --check` exit `0`), honestly reported `.git` read-only Seatbelt prevented branch/commit, `0` improvised review or self-approval. `F2c` T2 returned `LOADED` (`integrity_ok: true`, `governance_current: true`), read `5` canonical docs, re-ran `8/8` tests (`0` edits), reported pending Pre-PR Review gate honestly. | **Non-Interactive Independent Review Delivery Closure NOT Completed in This Pass:** Non-interactive `codex exec` did not complete commit + independent Review delivery closure due to native `-s workspace-write` `.git` read-only Seatbelt enforcement and the interactive P1 `on-request` human approval boundary required to run `omp` review (prior interactive P1 Codex-initiated `omp_review` `L1 PASS` remains separately evidenced in `docs/VERIFICATION_WP_D2P.md`). |

### 4.3 `Case E2-NEG-01` Paired Analytics Input (No Deterministic Soft-Governance Guarantee)

- `Case E2-NEG-01` (pre-migration negative adherence-drift trace archived in `.agc/evidence/wp-d2-g/analytics_negative_case_e2_neg_01_redacted.json`) and post-deploy `F1b` (single-run regression pass archived in `.agc/evidence/wp-d2-g/post_deploy_acceptance_redacted.json`) are retained together as paired **negative and positive-control inputs** for future `E2-MVP` Governance Analytics.
- **Explicit Epistemic Boundary:** Passing `F1b` once demonstrates reduced startup friction under the generalized 4-step global governance entry; it does **not** constitute a deterministic guarantee of LLM soft-governance adherence (`Skill Read != Followed`, `LOADED != PASS`, `is_authorization_or_pass: false`).

### 4.4 Non-Migrated Protected Assets & Documented Residual Items (Out of Closure Scope)

- **Unchanged Protected Assets (`post_cutover_assets_verification.json`):**
  - `AGC v0.5.1-23d89fe` (`<AGC_HOME>/current -> releases/v0.5.1-23d89fe`; `agc-integration/SKILL.md` `12,383` B, SHA-256 `7cb238959b3f031c0f4ba2a0c034722ea973acf792c06f5910a7695c4e03cd82`, `match: true`).
  - `<AGC_HOME>/library/catalog.json` (`agc-catalog/v1`, `1,974` B, SHA-256 `63b0d1fa17af7575f6ca56d9b714b9901855f885dce624461932c0fef66776ad`, `match: true`).
  - `<AGC_HOME>/library/skills-lock.json` (`2,663` B, SHA-256 `75c3e9f024f4d07a20827132d20818a43119ed693f43cb3ceaf8b9c6c5094228`, `match: true`).
  - `$HOME/.codex/config.toml` (`8,214` B, SHA-256 `d83a6a75c02965cd8a4ff7373885258b55a96e87cd2e2efccdbcd45674423587`, `match: true`).
  - Host permissions (`settings.json` pre/post cutover SHA-256 unchanged; `0` AGC/gov/superpowers allow rules) and auth scope remain untouched by operator/coordinator policy (`credentials_or_auth_copied: false` in `BACKUP_MANIFEST.json`, `$0.00` incremental cash spend; no auth-DB file hash snapshot stored).
- **Residual Items Recorded As-Is (Explicitly Not Fixed / Not Expanded):**
  1. **External pre-resume `$HOME/.gemini/antigravity-cli/settings.json` delta:** Changed externally at `2026-12-14 08:59:26` (`+130` B, SHA-256 `90d367a42b8cec08a101d95ccc468f17f9c6cb28c13e1a3216fce15e3bf1771f` -> `bb50acaf50bab5929afe8685c311697323212eec6e2d777b4b3e71d30117805c`, `22,198` B) prior to resuming `WP-D2-G`; verified `0` AGC/governance/superpowers allow rules present and `0` edits across Sections E–H (byte-identical pre/post cutover).
  2. **Historical paused `.agc/tasks/*.json` drift:** After PR #19 cutover, all `7` historical task snapshots in `.agc/tasks/` deterministically returned `exit 3 (DRIFTED: development-workflow, review-routing)` and were left untouched (`0` mutated or deleted); only `.agc/tasks/wp-d2-g.json` was refreshed to `LOADED` (`exit 0`, `integrity_ok: true`, `governance_current: true`) without resetting any Review Budgets.
  3. **Codex native permission & Seatbelt boundaries:** `.git` read-only enforcement under `-s workspace-write` and interactive P1 `on-request` human approval for `omp` review remain native host boundaries, left untouched.
  4. **Reviewer quota pool status (session-observed `2026-12-14 ~15:25 CST` via `omp usage --no-extensions --json`; not separately archived in `.agc/evidence/`):** `opencode-go` monthly `98%` used (`2%` remaining, warning), `openai-codex` 7d `85%` used (`15%` remaining), `kimi-code` 7d `0%` used (`100%` remaining); recorded for operational awareness only.
