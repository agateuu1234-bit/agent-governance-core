# Verification Report — `WP-D2-G` (Architecture Sync, Personal Governance Generalization & `v0.5.1` Regression Analysis)

- **Date:** 2026-12-13
- **Work Package:** `WP-D2-G` (`W2 — Standard`; Candidate PRs Only — **NOT Merged / NOT Applied to Production**)
- **Active Deployed Runtime Evaluated:** `v0.5.1-23d89fe` (PR #12 merged @ `23d89fec40668503d48d6dd56d8975e8b5d5284b`)
- **CLI Versions Verified:** `agy 1.5.30`, `codex-cli 0.171.0`, `omp/19.1.1`, `python 3.14.7`
- **Incremental Cash Spend:** `$0.00`

---

## 1. Protected Production Assets (11-Asset Invariance Scope)

All `11` production assets snapshotted before `WP-D2-G` execution remain **byte-for-byte untouched** (`0` edits to host permissions, `config.toml`, auth DBs, `v1` catalog, live symlinks, or global `AGENTS.md` / `GEMINI.md`), verified `11/11` pre/post SHA-256 match in `.agc/evidence/wp-d2-g/protected_assets_11_verification.json`:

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
| Isolated OMP primary-agent live probes (`OMP-1` Q&A, `OMP-2` read-only dev task via `opencode-go/deepseek-v4.1-flash`) | `live_verified` *(Isolated repo `AGENTS.md`)* | **PASS (`2/2`)** | `OMP-1`: `0` tool calls (`38` events). `OMP-2`: read `app.py` and `agc-integration` `0.2.2`, ran `agc resolve --harness omp`, read `workflow-routing/SKILL.md` & `review-routing/SKILL.md`, classified `W1`, and honestly reported `--save` blocked by read-only constraint. *Caveat:* live `$HOME/.omp/agent/AGENTS.md` stayed untouched during probe, so OMP saw both live global and isolated repo `AGENTS.md`. |
| Pure global-only `AGENTS.md` swap acceptance (`Codex` `$CODEX_HOME/AGENTS.md` & `OMP` `$HOME/.omp/agent/AGENTS.md` without repo `AGENTS.md`), plus Antigravity post-merge reload of updated `GEMINI.md` | `post_deploy_acceptance_required` | **PENDING POST-DEPLOY** | Intentionally deferred because this WP prohibits editing live global rule files prior to explicit user approval. |
| OMP read-only Reviewer mechanical suppression (`--no-context-files --no-rules --no-skills --no-tools --tools read,grep,glob`) | `live_verified` | **PASS (`3/3`)** | Corroborated across all three `L2` gates (`1/3/6` each, strictly `read`/`grep`/`glob` only, `0` AGC/bash/write calls): `D2G-PLAN` (`d2g_plan_r1_redacted.json`), `D2G-AGC-PREPR` (`d2g_agc_prepr_r1_redacted.json`), and `D2G-GOV-PREPR` (`d2g_gov_prepr_r1_redacted.json`). |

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

- **Applied in `<PERSONAL_GOV_REPO>` (`feat/generalize-personal-governance`, Pending User Approval):**
  1. Replaced prose-order AGC routing in `COMMON_RULES.md` with an explicit **4-Step Mandatory Startup Sequence** (canonical integration skill first -> `--harness` resolve/load **plus** mandatory `--save` completion before coding -> read **all** returned canonical paths before classification/planning/coding/review -> explicit `W`-tier & manifest-backed review).
  2. Added an explicit **`<skills>` Symlink Override** rule in `overlays/antigravity.md` forbidding `read_file` on `$HOME/.gemini/config/skills/*` symlinks and noting that `280K Auto Compact` depends on launcher env inheritance.
  3. Added an explicit **anti-improvisation rule** in `skills/review-routing/SKILL.md` Section 3 prohibiting improvised reviewer commands (such as raw `codex exec` without manifest-verified provider/model/effort, read-only flags, and `Review Budget`) before reading `review-models.yaml`.
- **Non-Modified Boundaries:** Zero changes made to `agc_core/`, `agc_studio/`, `skills/agc-integration/SKILL.md`, host `settings.json`, or live `<PERSONAL_GOV_REPO>` `main`; no general Hardening work package opened.
- **Analytics Negative Benchmark Registration:** `Case E2-NEG-01` is archived in `.agc/evidence/wp-d2-g/analytics_negative_case_e2_neg_01_redacted.json` as an `E2-MVP` Governance Analytics negative regression case (`Declared` != `Resolved` != `Observed`, isolating missed canonical reads, missed `--save`, and unmanifested review).
