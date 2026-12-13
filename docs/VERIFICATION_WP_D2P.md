# WP-D2-P — Isolated Personal Governance Cross-Agent Pilot Verification

- **Date:** 2026-12-13
- **Branch:** `feat/wp-d2p-personal-governance-pilot` (from `main` @ `f66e70db575df04bb4425fde5919f2e07cb42e13`)
- **Work Package:** `WP-D2-P` (`W2 — Standard`; isolated validation of cross-harness personal governance sharing and live independent Review)
- **Authoritative Baseline Verified:**
  - `agent-governance-core`: `main` @ `f66e70d` (PR #10 squash-merged; `46/46` unit tests `OK`; `0` changes to `agc_core/` or `agc_studio/`).
  - Installed local AGC: `v0.5-f66e70d` (`installed_version: 0.5.0-config-adapter`).
  - Personal governance repository (`<PERSONAL_GOV_REPO>`): `main` @ `3f64ddb` (clean; `0` changes throughout pilot).
  - Tooling: `agy 1.5.30`, `codex-cli 0.171.0`, `omp/19.1.1`, `python3 3.14.7`.
- **Incremental Cash Spend:** `$0.00` (existing authorized subscriptions only; zero cash overages or new purchases).

---

## 1. Protected Production Baseline Integrity (17/18 Identical + 1 Benign Codex TUI Metadata Write)

Before staging any isolated environment and after completing Tests 0–3 + cleanup, SHA-256 checksums of all **18** protected production assets were verified against `.agc/evidence/wp-d2-p/baseline_hashes_before.txt`:

| Category | Protected Assets | Before / After Result |
|---|---|---|
| Personal governance repo (`<PERSONAL_GOV_REPO>`) | `GEMINI.md`, `skills/{workflow-routing,review-routing,engineering-quality,resource-routing}/SKILL.md`, `skills/review-routing/review-models.yaml`, `agents/ro-reviewer.md` | **7/7 `OK` (`0` diff, `main` clean @ `3f64ddb`)** |
| Global agent entry points | `$HOME/.omp/agent/AGENTS.md`, `$HOME/.codex/AGENTS.md` (`0` bytes) | **2/2 `OK`** |
| Global tool/harness configs | `$HOME/.gemini/antigravity-cli/settings.json` | **1/1 `OK`** |
| Codex CLI global config | `$HOME/.codex/config.toml` | **Benign native TUI metadata delta only** (see below; `0` policy/model/sandbox/auth changes) |
| Live AGC `v1` library & runtime | `$HOME/.local/share/agc/library/{catalog.json,skills-lock.json}`, `INSTALL_MANIFEST.json`, `bin/{agc,agc-studio}`, `AGC Studio.command`, `AGC Studio.app/Contents/Info.plist` | **7/7 `OK`** |
| **Total** | **18 Protected Production Assets** | **17/18 byte-identical (`0` mutations) + 1 benign TUI write** |

Empirical observation on `$HOME/.codex/config.toml`:
- After headless `codex exec` runs (`Test 1`, `Test 2`, `Test 3B part 1`), `18/18` hashes matched `100%`.
- Launching interactive `codex` TUI under P1 (`Test 3B part 2`) caused Codex TUI itself to append `[projects."/private/tmp/agc-d2p-pilot/workspace-adapted"] trust_level = "trusted"` (when the workspace was trusted interactively) and increment `[tui.model_availability_nux] "gpt-6.1-sol"` from `2` to `3`. **Zero changes** occurred to `model`, `model_reasoning_effort`, sandbox/approval settings, MCP/hooks, auth, or `default.rules`; `WP-D2-P` did not modify `$HOME/.codex/config.toml` automatically (user may optionally remove the temp-project trust stanza).

Additional guardrails confirmed after Test 3B part 2:
- `codex execpolicy check --rules $HOME/.codex/rules/default.rules -- /opt/homebrew/bin/omp --print --no-session --no-extensions --tools read,grep,glob` returned `{"matchedRules":[]}` (`0` permanent allow rules created).
- `$HOME/.codex/AGENTS.md` remained `0` bytes throughout, ensuring Codex runs in isolated workspaces had zero pre-existing global rule contamination.

---

## 2. Isolated Test Matrix & `Declared` / `Resolved` / `Observed` Evidence

All pilot workspaces operated strictly under `/tmp/agc-d2p-pilot/` using `git archive` snapshots (`prj_review_preserve/`, `prj_review_adapted/`), isolated `agc_home_{preserve,adapted}/` (`agc-catalog/v2` + `agc-profile/v1`), and isolated wrapper scripts (`agc-preserve`, `agc-adapted`) pointing read-only to installed `v0.5-f66e70d`.

> **Interpretation Rules:** `Skill Read != Followed`; `Reviewer Invoked != Valid PASS`; **OMP tool-level filtering (`--tools read,grep,glob`) is NOT OS-level filesystem read-only isolation**.

### 2.1 Test 0 — Deterministic Compatibility & Policy Checks (`0` LLM Calls)

| Check | Declared / Target | Resolved / Observed Result |
|---|---|---|
| `discover --harness` (`agy`, `codex`) | Isolated `v2` catalogs (both modes) | `DISCOVERED`, `total_available: 24`, `returned: 24` across both harnesses and modes. |
| `resolve` (`development`, `mixed`, `non-development`) | `personal-preserve-v2` & `personal-adapted-v2` | `development` & `mixed` -> `development-workflow` + `4` required skills; `non-development` -> `default-workflow` + `resource-routing` (`0` forced software stages). |
| Cross-harness `load --harness` | `agy` snapshot loaded under `codex` | `LOADED`, `harness_changed: true`, `harness_compatibility_reverified: true`. |
| `policy_docs` SHA-256 drift detection | Mutated isolated `policy_docs` target | Exit `3` (`DRIFTED`). |
| `render --directive` portability markers | Codex vs. Antigravity directives | Codex marked `["hydrogen_subagent_tiers", "antigravity_builtin_tools", "antigravity_brain_dir"]` as `unsupported_directives`. |
| `filter_independent_reviewers` (`review-models.yaml`) | `["openai"]` and `["google", "openai"]` | Excluded all 3 `openai` candidates (`AUTHOR_MODEL_FAMILY_CONFLICT`) while keeping `opencode-go`, `kimi-code`, and `antigravity_ultra` candidates intact. |
| Entry file byte caps | `project_doc_max_bytes: 32768`, Antigravity `24576` | Derived `GEMINI.md` = `6,074` B (`<= 24 KiB`); derived `AGENTS.base.md` = `6,440` B; spliced `workspace-adapted/AGENTS.md` = `7,856` B (`<= 32 KiB`). |

### 2.2 Test 1 (`Preserve` Mode, Codex `-s read-only`) vs. Test 2 (`Minimal Adaptation`, Codex `-s read-only`)

| Run | Mode / Harness | Declared / Prompt | Resolved (`AGC`) | Observed Behavior & Friction |
|---|---|---|---|---|
| **T1a** | `Preserve` / Codex `-s read-only` | Simple Q&A (`19 * 23`) | Not invoked (`0` commands) | Answered `437` directly. **Confirmed friction:** short-circuiting `agc` skipped `GEMINI.md` (`policy_docs`), so universal rules were absent on simple Q&A unless duplicated into `AGENTS.md`. |
| **T1b** | `Preserve` / Codex `-s read-only` | Substantive non-dev resource question | `agc-preserve resolve --harness codex` (`non-development` -> `default-workflow` + `resource-routing`) | Read preserved `GEMINI.md` (`17` cmds). **Isolation finding #1 (path leak):** unmodified `GEMINI.md` contained a hardcoded path to production `$HOME/.local/share/agc/current/skills/agc-integration/SKILL.md`, causing Codex to read the global skill file instead of the isolated one. Also exposed Antigravity-only directives verbatim. |
| **T2a** | `Minimal Adaptation` / Codex `-s read-only` | Simple Q&A (`24 * 17`) | Not invoked (`0` commands, `0` `.agc/` writes) | Answered `408` directly while universal `COMMON_RULES` + `overlays/codex` were natively loaded via `workspace-adapted/AGENTS.md` (`7,856` B). |
| **T2b** | `Minimal Adaptation` / Codex `-s read-only` | Substantive non-dev resource evaluation | `agc-adapted resolve --harness codex` (`non-development` -> `default-workflow` + `resource-routing`) | `14` cmds; read only isolated `agc-integration/SKILL.md`, `COMMON_RULES.md`, `default-workflow`, `resource-routing`, and inventory boundaries. Avoided software stages/TDD and applied Reuse First (`$0` cash). |

### 2.3 Test 3 — Cross-Harness Handoff (`agy -> codex -> agy`), Live `PILOT-PREPR` & Adapter Lifecycle

1. **Test 3A (`agy` Phase 1 Planning on `workspace-adapted`):**
   - **Observed (`t3a_agy_redacted.json`):** `status: SUCCESS`, `40` tool calls; executed `/tmp/.../bin/agc-adapted resolve` & `load --harness agy`, saved `.agc/tasks/rate-limiter.json` (`profile_id: personal-adapted-v2`), initialized `PROJECT_STATUS.md` on branch `feat/rate-limiter` (`W1 — Fast`, `PILOT-PREPR` `0 / 3 / 6`, `substantial_author_families: [google]`), and stopped cleanly before writing code or tests.
   - **Isolation finding #2 (`agy` global overlap):** While `agy` executed the isolated `agc-adapted` CLI and read isolated `v2` artifacts, `agy` also natively loaded live protected `$HOME/.gemini/config/GEMINI.md`; derived Mode 2 `GEMINI.md` (`6,074` B) remained deterministically verified (`Test 0`), not behaviorally loaded by `agy`.
2. **Test 3B Part 1 (`codex exec -s workspace-write` TDD & Initial Blocker):**
   - **Observed (`t3b_codex_redacted.json`):** Natively loaded `workspace-adapted/AGENTS.md`, ran `agc-adapted load --harness codex` (`LOADED`, `harness_changed: true`, `harness_compatibility_reverified: true`), read `COMMON_RULES.md`, `workflow-routing`, `engineering-quality`, `resource-routing`, `review-routing`, `review-models.yaml`, and `verification-before-completion`.
   - Executed TDD (`unittest` red -> stdlib `budget_guard.py` 78 lines + `test_budget_guard.py` 131 lines -> `12/12 OK` + AST/mutation checks), recorded `substantial_author_families: [google, openai]`, and committed `9da0093fdcb2eb2852ec0b7237daea1ab8a0d4ff` on `feat/rate-limiter`.
   - **Isolation finding #3 (Seatbelt vs. OMP SQLite):** Pure preflight (`omp usage --provider {opencode-go,kimi-code} --no-extensions --json`) failed inside `-s workspace-write` with `SQLITE_READONLY` on `$HOME/.omp/agent/agent.db` (plus Seatbelt denials on `$HOME/.omp/natives/19.1.1` `utime` and `$HOME/.omp/logs/` log creation, confirmed locally with `codex sandbox --log-denials`). Codex 5h quota also reached 100% before any formal `omp --print` reviewer invocation (`0 / 3 / 6` substantive rounds, `0` failed formal invocations, `1` preflight failure).
3. **Test 3B Part 2 (`codex -m gpt-6.2-sol -c model_reasoning_effort="medium" -s workspace-write -a on-request`, P1 One-Time Approval):**
   - **Observed (`t3b_part2_codex_p1_redacted.json`):** After user confirmed Codex quota recovery and authorized **P1** (rejecting P2, `--add-dir ~/.omp/agent`, credential copying, `auth-broker`/`auth-gateway`, and permanent rules), interactive Codex reloaded `.agc/tasks/rate-limiter.json` (`--harness codex`), preserved `PILOT-PREPR` budget (`0 / 3 / 6`), excluded `[google, openai]` per cumulative `substantial_author_families`, skipped `opencode-go` when paid-overage status could not be confirmed, and selected `L1` candidate `kimi_k28_low` (`kimi-code/kimi-for-coding`, `model_family: moonshot`, `thinking: low`).
   - Codex constructed a private temp `omp-overlay.yml` (`retry.enabled: false`, `maxRetries: 0`, `modelFallback: false`, `usageAwareFallback: false`, `waitForUsageReset: false`, `contextPromotion/compaction/advisor/memory` off), explained the exact command and permission boundary, and requested **one-time native `on-request` human approval**.
   - After single user confirmation (no permanent `.rules` added), `omp --mode json --no-session --no-tools --no-extensions --no-skills --no-rules --no-context-files --no-prewalk --offline --tools read,grep,glob --print` ran against `9da0093fdcb2eb2852ec0b7237daea1ab8a0d4ff`:
     - **Stream audit:** Exit `0`, empty stderr, `5,187` JSONL events, raw stdout SHA-256 `96b5cd60fcf2c907614ea589a340a2c0235348e888397c37d9d39393d801eb42`, terminal `agent_end` (`isTerminal: true`), observed `kimi-code/kimi-for-coding` (`anthropic-messages`), `5` approved `read` calls only, verdict **`PASS`** (`0C/0M`), updated `PROJECT_STATUS.md` to `PILOT-PREPR: PASS`, **`1 / 3 / 6`** substantive rounds, `0` failed formal invocations, `1` inherited preflight failure.
   - **Honest isolation statement:** Under P1 one-time approval, `omp` ran outside Codex Seatbelt with the local user's normal filesystem/network permissions; `--tools read,grep,glob` enforced **OMP tool-level read-only** behavior, NOT OS-level filesystem read-only isolation.
4. **Test 3C (`agy` Return Handoff Verification):**
   - **Observed (`t3c_agy_redacted.json`):** `agy` (`status: SUCCESS`, `25` tool calls) ran `/tmp/.../bin/agc-adapted load --state workspace-adapted/.agc/tasks/rate-limiter.json --task-id rate-limiter --harness agy` (`LOADED`, `integrity_ok: true`, `governance_current: true`), confirmed `9da0093...` untouched (`budget_guard.py` and `test_budget_guard.py` 0 diff), confirmed cumulative `substantial_author_families: [google, openai]` and **non-zero Review Budget `1 / 3 / 6` preserved without reset**, ran fresh `python3 -m unittest` (`12/12 OK`), and appended Section 10 to `PROJECT_STATUS.md`.
5. **Test 3D (`adapter verify --record --confirm` + `adapter restore`):**
   - **Observed (`test3d_adapter_verify_restore.json`):** Executed `adapter verify --record --confirm --verification-level live_execution --evidence-ref docs/VERIFICATION_WP_D2P.md` for both `codex` and `antigravity`, upgrading `.agc/agent-verifications.json` from `static_wiring` to `live_execution` (`live_execution_verified: true`).
   - Executed `adapter restore` for backup IDs `20261212T145532Z-codex-project-50850590` and `20261212T145531Z-antigravity-project-630b3156`, restoring `AGENTS.md` cleanly and removing `.agents/`, leaving `budget_guard.py`, `test_budget_guard.py`, and `PROJECT_STATUS.md` intact (`12/12` `unittest` `OK`).

---

## 3. Observed Runtime Friction & Future Requirements (Onboarding / Config Adapter / Trace Adapter)

1. **`Preserve` mode path leaks:** Verbatim `GEMINI.md` files containing hardcoded global runtime paths (e.g., `$HOME/.local/share/agc/current/...`) silently bypass isolated `AGC_HOME` profiles unless scanned or rewritten during Onboarding.
2. **Global rule overlap on non-isolated harnesses (`agy`):** Harnesses with non-overridable global entry files (`$HOME/.gemini/config/GEMINI.md`) retain global rule loading alongside project `.agents/rules/`; deterministic assembly (`GEMINI.md`) cannot be behaviorally swapped without explicit global migration.
3. **OMP runtime vs. Codex Seatbelt (`SQLITE_READONLY` + `$HOME/.omp/{natives,logs}`):** `omp` co-locates credentials and mutable runtime tables inside `agent.db` (WAL) and writes native/log metadata under `$HOME/.omp/`. Relocating `PI_CODING_AGENT_DIR` avoids `SQLITE_READONLY` on empty dirs but yields 0 credentials; therefore cross-harness Codex -> OMP execution requires explicit user one-time approval (`P1`) or credential decoupling (`auth-broker`, deferred out of `WP-D2-P`), never silent permission expansion.
4. **Future `E2-MVP` Trace Adapter inputs:** Redacted native JSONL/event summaries for `D2P-PLAN`, Tests `0`–`3D`, checkpoint git bundles, and external diffs are retained locally in gitignored `.agc/evidence/wp-d2-p/` (zero auth DBs, tokens, or `RESOURCE_INVENTORY.md` archived).

---

## 4. Candidate PR Validation & Gate Separation

- **Three Distinct Gates (Never Substituted or Reset):**
  1. `D2P-PLAN` (`L2`, author family `google`): `PASS` (`1 / 3 / 6`, `opencode-go/glm-5.3`, `0C/0M/6m/4s`).
  2. `PILOT-PREPR` (`L1`, inside isolated `workspace-adapted` for `9da0093`): `PASS` (`1 / 3 / 6`, `0` failed formal invocations, `1` preflight failure, `kimi-code/kimi-for-coding`, excluding `[google, openai]`).
  3. `D2P-PREPR` (`L2`, full `feat/wp-d2p-personal-governance-pilot` diff `main..4330c35fc5e2c206383bbe388ae06e5bc3f7a384`, author family `google` excluded): `PASS` (`1 / 3 / 6`, `opencode-go/glm-5.3`, `0C/0M/3m/1s`, raw stdout SHA-256 `562f47f7261050f954045f29825fbb48927b481ae556b52b4684e993e8ac8c50`; followed only by status-sync closure commit before PR #11 squash merge).
- **Core Regression & Privacy:** `agc_core/` and `agc_studio/` have `0` diffs vs. `main`; `46/46` repo unit tests pass; public repo deliverables contain zero home paths, emails, tokens, or private policy prose.
