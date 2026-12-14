# `WP-EFF-01A` — Governance Overhead Static Audit & Historical Trace Analysis

- **Work Package:** `WP-EFF-01A` (`non-development`, `default-workflow` v0.1.0, `.agc/tasks/wp-eff-01a.json`)
- **Date:** 2026-12-15
- **Scope:** Read-only static governance overhead audit, duplication/waste diagnosis, offline historical trace analysis (`E2-MVP`, `D2-G`, `D2-P`, T0 baseline), and minimal `WP-EFF-01B` controlled experiment design.
- **Strict Constraints Observed:** Zero edits to `agc_core/`, `agc_studio/`, personal governance repo (`<PERSONAL_GOV_REPO>`), live global `GEMINI.md`/`AGENTS.md`, `Catalog v1`, central skills, `review-models.yaml`, host permissions, or auth; zero new packages/tokenizers installed; zero live model calls executed (`$0.00` incremental cash spend); zero hidden system prompt or `thinking`/`reasoning` extraction.

---

## 1. Three-Layer Cost Attribution Framework

Raw session token counts MUST NOT be blamed wholesale on AGC. Governance and runtime overhead separate into three distinct layers:

| Layer | What Belongs Here | Loaded When | Attribution Boundary |
|---|---|---|---|
| **1. Native Framework Overhead** | Harness system prompt, built-in tool schemas, workspace/metadata blocks, native `<skills>` frontmatter index (`29` skills in `agy`), native Seatbelt/approval prompts, and model reasoning output. | Always-on every turn (including T0 `"你好"`). | Present even with **zero** personal rules and **zero** AGC (Arm A floor). |
| **2. Pre-AGC Governance & Workflow Overhead** | Personal global rules (`GEMINI.md` / `AGENTS.md`), `workflow-routing`, `engineering-quality`, `review-routing`, `resource-routing`, `review-models.yaml`, applicable Superpowers skills, and independent Reviewer model calls. | Always-on (global MD) + task/stage reads (`workflow-routing`, etc.). | Existed **before** AGC (Baseline A `8fa4e51`), though expanded in Baseline C (`COMMON_RULES` + overlays). |
| **3. AGC Incremental Overhead** | AGC routing section in global MD + `overlays/*.md`, `agc-integration/SKILL.md`, `agc discover/resolve/load` CLI JSON outputs, `.agc/tasks/*.json` persistence, post-compaction `agc load`, and Seatbelt `PERMISSION_DENIED` retry turns on `<AGC_HOME>`. | Startup/recovery/handoff on substantive tasks (skipped on T0 Q&A via Skip Gate, except the static routing text inside `GEMINI.md`/`AGENTS.md`). | Pure mechanism delta (`C - D` in `WP-EFF-01B`). |

---

## 2. Live Environment Baseline & Static Governance Resource Audit

### 2.1 Verified Environment Baseline (`2026-12-15`)

| Component | Verified Live State | Notes & Discrepancies Found |
|---|---|---|
| **AGC Runtime** | `v0.6-d4a8d47` (`installed_version: 0.6.0-e2-mvp-analytics`, `pinned_merge_commit: d4a8d47d9303542eac60880e547342b82e4d2def`) | `<HOME>/.local/share/agc/current` -> `releases/v0.6-d4a8d47`; `agc` repo `main @ d4a8d47`. |
| **`<PERSONAL_GOV_REPO>`** | `main @ b6657dcea8a043649254617ca2c0b23ba8244525` (`PR #20`, clean working tree) | **1 commit ahead** of `d2dc462` (`PR #19`) cited in `PROJECT_STATUS.md` (PR #20 updated `review-models.yaml` only: `4+ / 4-`). |
| **Active Reviewer Matrix (`review-models.yaml` v1.8.2)** | `L1`: `[go_deepseek_v41_flash, kimi_k28_low, codex_luna_low]`<br>`L2`: `[go_glm53, kimi_k31_pro_high, codex_sol_medium]`<br>`L3`: `[agy_opus_55_high, kimi_k31_pro_max, codex_sol_high]`; escalation: `[codex_astra_max]` | `PR #20` prioritized non-Codex regular candidates (`opencode-go`, `kimi-code`) ahead of `codex_*`. |
| **Catalog v1 & Central Skills Library** | `agc-catalog/v1` (`<HOME>/.local/share/agc/library/catalog.json`), `agc-skills-lock/v1` (`3` managed skills: `content-strategy` `2.1.9`, `copywriting` `2.4.1`, `social` `2.7.1`) | `agc discover --harness agy` = `24` skills; `agc skill verify` = `VERIFIED`. `development-workflow` requires `4` skills (`engineering-quality`, `review-routing`, `resource-routing`, `verification-before-completion`) + `5` optional. |
| **Global Governance Entries** | **Antigravity:** `<HOME>/.gemini/config/GEMINI.md` -> `<PERSONAL_GOV_REPO>/GEMINI.md` (`9,517` B)<br>**Codex:** `<HOME>/.codex/AGENTS.md` (`9,783` B)<br>**OMP:** `<HOME>/.omp/agent/AGENTS.md` (`9,880` B) | Antigravity also natively injects a **`29`-skill `<skills>` index** (`10,998` B across `6` builtin + `15` Superpowers + `1` context-monitor + `4` `<HOME>/.gemini/config/skills/*` symlinks + `3` `<HOME>/.agents/skills/*`). |

### 2.2 Static Resource Sizes Across Governance Baselines (`A -> B -> B2 -> C`)

> **Tokenizer Disclosure:** No local tokenizer package (`tiktoken`, `transformers`, `sentencepiece`) is installed, and none was installed. Token columns below are **explicit heuristic estimates** (`non_cjk/4.0 + cjk/1.5` low to `non_cjk/3.2 + cjk/1.0` high), NOT exact provider tokenizer outputs.

Three verified `<PERSONAL_GOV_REPO>` Git revisions plus intermediate `B2`:
- **Baseline A (Pre-AGC MD + Skills):** `8fa4e51` (`workflow-routing-v1.1.1`, `PR #14`)
- **Baseline B (Initial AGC Integration):** `557d1bb` (`PR #15`)
- **Baseline B2 (Minimized AGC Entry, pre-generalization):** `3f64ddb` (`PR #18`)
- **Baseline C (Current Harness-Neutral + `v0.6-d4a8d47`):** `b6657dc` (`PR #20` on `PR #19 d2dc462`)

| Resource | Baseline A (`8fa4e51`) B / Chars / Lines | Baseline B (`557d1bb`) Bytes | Baseline B2 (`3f64ddb`) Bytes | Baseline C (`b6657dc` / Live) B / Chars / Lines | Est. Token Range (C) |
|---|---:|---:|---:|---|---:|
| `GEMINI.md` (`agy` global) | `4,452` / `4,430` / `58` | `6,171` | `5,330` | `9,517` / `9,485` / `85` | `2,376–2,972` |
| `AGENTS.codex.md` (`codex` global) | `N/A` | `N/A` | `N/A` | `9,783` / `9,751` / `87` | `2,442–3,055` |
| `AGENTS.omp.md` (`omp` global) | `N/A` | `N/A` | `N/A` | `9,880` / `9,848` / `88` *(was `4,823` B pre-D2G)* | `2,467–3,085` |
| `COMMON_RULES.md` *(SSOT source)* | `N/A` | `N/A` | `N/A` | `7,606` / `7,576` / `74` | `1,899–2,375` |
| `overlays/{agy,codex,omp}.md` | `N/A` | `N/A` | `N/A` | `1,786` / `2,058` / `2,157` | `446–673` |
| `agc-integration/SKILL.md` | `N/A` | `5,637` *(v0.1)* | `9,366` *(v0.2.0)* | `12,383` / `12,371` / `77` *(v0.2.2)* | `3,093–3,866` |
| `workflow-routing/SKILL.md` | `13,231` / `13,223` / `76` | `13,231` | `13,231` | `13,969` / `13,959` / `76` | `3,490–4,362` |
| `default-workflow/SKILL.md` | `N/A` | `666` *(v0.1.0)* | `666` | `666` / `666` / `17` | `166–208` |
| `engineering-quality/SKILL.md` | `3,912` / `3,912` / `25` | `3,912` | `3,912` | `3,912` / `3,912` / `25` | `978–1,222` |
| `review-routing/SKILL.md` | `20,469` / `20,463` / `95` | `20,469` | `20,469` | `21,256` / `21,246` / `95` | `5,312–6,639` |
| `resource-routing/SKILL.md` | `3,992` / `3,992` / `22` | `3,992` | `3,992` | `3,992` / `3,992` / `22` | `998–1,248` |
| `review-models.yaml` | `12,251` / `12,251` / `278` | `12,251` | `12,251` | `12,592` / `12,592` / `285` | `3,148–3,935` |
| `agents/ro-reviewer.md` | `719` / `719` / `14` | `719` | `719` | `719` / `719` / `14` | `180–225` |
| `agc discover --harness agy` (JSON) | `N/A` | — | — | `20,903` / `20,903` / `408` | `5,226–6,532` |
| `agc resolve` dev JSON | `N/A` | — | — | `6,306` / `6,306` / `152` | `1,576–1,971` |
| `agc resolve` non-dev JSON | `N/A` | — | — | `1,056` / `1,056` / `34` | `264–330` |
| `agc load` (`wp-eff-01a` / drifted `wp-d2-g`) | `N/A` | — | — | `1,996` (61 L) / `4,143` (108 L) | `499–624` / `1,036–1,295` |

Applicable Superpowers skills (`15` installed, `143,103` B total; **never** all loaded together):
- **In `Catalog v1` `required_skills` (1):** `verification-before-completion` (`3,646` B / `120` L / est. `900–1,124` tok).
- **In `Catalog v1` `optional_skills` (5, `51,446` B sum):** `using-git-worktrees` (`6,813` B), `systematic-debugging` (`9,530` B), `test-driven-development` (`9,578` B), `writing-plans` (`10,335` B), `brainstorming` (`15,190` B).
- **Other Superpowers (9, `88,011` B sum):** `requesting-code-review` (`2,974` B), `using-superpowers` (`3,192` B), `dispatching-parallel-agents` (`6,078` B), `receiving-code-review` (`6,203` B), `diagnosing-superpowers` (`6,941` B), `finishing-a-development-branch` (`7,781` B), `writing-skills` (`16,738` B), `executing-plans` (`18,364` B), `subagent-driven-development` (`19,740` B).

### 2.3 Four-Tier Actual Loading Model (Per-Turn vs Task/Stage Reality)

1. **Tier 1 — Always-On Auto-Injected (Every Turn, Including T0):**
   - `agy`: `GEMINI.md` (`9,517` B in C vs `4,452` B in A, **`+5,065` B / +113.8%**) + native `29`-skill `<skills>` index (`10,998` B, est. `2,748–3,435` tok) = **`20,515` B** (est. **`5,124–6,407` tok**).
   - `codex`: `AGENTS.md` (`9,783` B) + native Codex skill/system boilerplate; `omp`: `AGENTS.md` (`9,880` B).
2. **Tier 2 — Task-Startup Loaded (Substantive Tasks Only):**
   - **C Non-Dev (`default-workflow`):** `agc-integration` (`12,383` B) + `agc resolve` non-dev JSON (`1,056` B) + `default-workflow` (`666` B) = **`14,105` B** (est. `3,523–4,404` tok).
   - **C Dev/Mixed (`development-workflow`):** `agc-integration` (`12,383` B) + `agc resolve` dev JSON (`6,306` B) + `workflow-routing` (`13,969` B) + all `4` `required_skills` (`engineering-quality` `3,912` B + `review-routing` `21,256` B + `resource-routing` `3,992` B + `verification-before-completion` `3,646` B) = **`65,464` B** (est. **`16,347–20,432` tok**) *before writing one line of code*.
   - **A Dev/Mixed (Pre-AGC, no CLI/integration skill):** `workflow-routing` + 4 skills = **`45,250` B** (est. `11,298–14,121` tok). Thus AGC's startup protocol adds **`+20,214` B** (`+44.7%`) over A's Tier-2 dev payload (`12,383` B integration skill + `6,306` B JSON + `1,525` B growth in `workflow-routing`/`review-routing`).
3. **Tier 3 — Stage / On-Demand Loaded:** `review-models.yaml` (`12,592` B at review stage), selected Superpowers `optional_skills` (`6.8–15.2` KB each), `agc discover` (`20,903` B only when open-ended skill search is needed), `agc load` (`~2–4` KB on resume/compaction).
4. **Tier 4 — Installed / Available, Unloaded in Typical Coding Tasks:** `3` managed central skills (`58,780` B total), unused Superpowers (`9` skills, `88,011` B), unused Antigravity builtin skills (`14` hidden + `6` exposed builtin skills).

---

## 3. Real Historical Trace Analysis & T0 (`"你好"`) Baseline

### 3.1 T0 (`"你好"`) Baseline Verification (Session `a829554f-53d6-4108-b68c-3eb4d4e4d300`, `2026-12-14`)

Verified directly from local `transcript_full.jsonl` via `agc_core.trace_adapter.load_trace` (`PLANNER_RESPONSE` native integer metadata; zero reasoning/system prompt extracted):

| Dimension | Category | Verified / Observed Value | Attribution & Notes |
|---|---|---|---|
| **Turn 1 (`"你好"`) Native Tokens** | **Verified Fact** | `input_tokens = 15,230`, `output_tokens = 113`, `cache_read_tokens = 0`, `tool_calls = 0`, `agc_cli = 0` | Skip Gate succeeded (`0` AGC calls, `0` skill reads). |
| **Turn 2 Follow-up Native Tokens** | **Verified Fact** | `input_tokens = 2,398`, `output_tokens = 930`, `cache_read_tokens = 13,038`, `tool_calls = 0` | Total input `15,436` (`13,038` cached prefix + `2,398` uncached tail/new turn). |
| **Same-Day Q&A (`F1a: "What is 17 * 19?"`, `9201c37c`)** | **Verified Fact** | `input_tokens = 15,214`, `output_tokens = 133`, `cache_read_tokens = 0`, `tool_calls = 0` | Confirms `~15.2K` cold T0 floor (`16` tokens delta vs `"你好"`). |
| **Pre-Generalization `"hi"` (`d3133614`, `2026-11-30`)** | **Verified Fact** *(Non-controlled historical date)* | `input_tokens = 13,129`, `output_tokens = 92`, `cache_read_tokens = 0` | `2,101` fewer input tokens than Dec 14 T0; **cannot** attribute purely to `GEMINI.md` (`+5,065` B) because `agy` version/builtin skills/prompt also evolved. |
| **Live `GEMINI.md` Share** | **Transparent Estimate** | `9,517` B (`9,485` chars) -> est. `2,376–2,972` tokens *(user note: `~2,000–2,300`)* | Roughly **15%–20%** of T0's `15,230` input tokens (`~1,260–1,580` est. tokens from Baseline A->C growth). |
| **Native 29-Skill `<skills>` Index** | **Transparent Estimate** | `10,998` B (`10,998` chars) -> est. `2,748–3,435` tokens | Roughly **18%–23%** of T0's `15,230` input tokens (purely native framework injection, not AGC). |
| **UI Context `22.4K` & Hidden Prompt** | **Unverified / Unobservable** | User-observed UI `22.4K`; exact hidden system prompt + tool schema tokens & UI calculation formula | Excluded from trace logs; remaining `~8,800–10,100` T0 tokens reflect native system prompt, tool declarations, and metadata. |

### 3.2 Audited Historical Sessions (`16` Real Local Traces via `AGC v0.6`)

> Token figures below are **Session API Totals, NOT AGC Overhead** (`source: native_log_metadata`). Antigravity (`sum_of_per_turn_usage`) and Codex (`cumulative_session_total`) are kept strictly per-session and never summed across providers.

| Session (`task_id` / Label) | Harness / Events | AGC CLI (`tot/perm/drift`) | Gov Reads (`ok/uniq/dup/sym_err`) | `review-models.yaml` Reads (First Seq vs Rev Seq) | Checkpoints (`cp` / `post-cp load` / `rereads`) | Native Friction / Core Faults | Reviewer / Subagent Cmds | Session API Token Usage (`in` / `out` / `cache`, turns) |
|---|---|---|---|---|---|---|---|---|
| `agy_t0_nihao_a829554f` (incl. follow-up turns) | `agy` / `39` | `0 / 0 / 0` | `2 / 2 / 0 / 0` | `0` | `0 / - / -` | `4 / 0` | `0 / 0` | `128,909 / 29,520 / 632,683` (`19/19`) |
| `agy_d2g_f1a_qa_9201c37c` (`17*19`) | `agy` / `2` | `0 / 0 / 0` | `0 / 0 / 0 / 0` | `0` | `0 / - / -` | `0 / 0` | `0 / 0` | `15,214 / 133 / 0` (`1/1`) |
| `agy_d2g_f1b_clamp_14990812` (`W1` task) | `agy` / `55` | `5 / 3 / 0` | `8 / 8 / 0 / 0` | `1` (`14` vs `47`) | `0 / - / -` | `10 / 0` | `5 / 0` | `228,785 / 22,446 / 1,692,333` (`34/34`) |
| `agy_wp_d2g_ff0f7547` (`wp-d2-g`) | `agy` / `222` | `13 / 4 / 1` | `17 / 7 / 10 / 1` | `3` (`25` vs `51`) | `1 / 4 / 7` | `37 / 0` | `30 / 0` | `1,478,982 / 140,411 / 17,012,024` (`115/115`, excl. 1 CP) |
| `agy_wp_e2_1_35d91cc4` (`WP-E2-0/1`) | `agy` / `555` | `16 / 4 / 0` | `25 / 11 / 14 / 0` | `3` (`15` vs `72`) | `4 / [2,2,0,0] / [7,7,0,0]` | `79 / 0` | `9 / 0` | `3,354,815 / 506,603 / 45,970,339` (`317/317`, excl. 4 CP) |
| `agy_wp_e2_2_e0bf8783` (`WP-E2-2`) | `agy` / `294` | `3 / 1 / 0` | `13 / 8 / 5 / 0` | `6` (`19` vs `42`) | `2 / [0,0] / [3,2]` | `41 / 0` | `8 / 0` | `1,791,693 / 261,448 / 27,295,554` (`203/203`, excl. 2 CP) |
| `agy_e2_deploy_964906d5` (`v0.6` deploy) | `agy` / `104` | `8 / 2 / 0` | `6 / 6 / 0 / 0` | `0` | `0 / - / -` | `15 / 0` | `6 / 0` | `660,803 / 84,668 / 6,920,419` (`42/42`) |
| `agy_prod_crosshair_0d2cff79` (external dev) | `agy` / `296` | `3 / 1 / 0` | `7 / 7 / 0 / 0` | `1` (`13` vs `77`) | `2 / [0,0] / [0,0]` | `14 / 0` | `2 / 0` | `1,627,789 / 180,480 / 23,171,910` (`150/150`, excl. 2 CP) |
| `agy_prod_b2_a2b909a2` (external dev) | `agy` / `1409` | `3 / 1 / 0` | `30 / 10 / 20 / 0` | `18` (`12` vs `84`) | `9 / [0..] / [3,0,0,4,4,4,3,2,0]` | `28 / 0` | `20 / 0` | `7,240,431 / 1,040,328 / 119,065,698` (`813/813`, excl. 9 CP) |
| `codex_d2p_t3b1_01a26aca` (`rate-limiter`) | `codex` / `89` | `1 / 0 / 0` | `11 / 8 / 3 / 0` | `1` (`41` vs `80`) | `0 / - / -` | `0 / 0` | `4 / 0` | `2,098,721 / 12,818 / 2,016,384` (`28/28`) |
| `codex_d2p_p1_01a26d59` (`rate-limiter` P1) | `codex` / `74` | `1 / 0 / 0` | `8 / 8 / 0 / 0` | `1` (`19` vs `46`) | `0 / - / -` | `0 / 0` | `3 / 0` | `2,488,180 / 11,307 / 2,422,912` (`37/37`) |
| `codex_d2g_f2a_01a27387` (Q&A) | `codex` / `2` | `0 / 0 / 0` | `0 / 0 / 0 / 0` | `0` | `0 / - / -` | `0 / 0` | `0 / 0` | `21,085 / 292 / 13,440` (`1/1`) |
| `codex_d2g_f2b_01a27388` (non-dev) | `codex` / `28` | `3 / 0 / 0` | `3 / 3 / 0 / 0` | `0` | `0 / - / -` | `0 / 0` | `0 / 0` | `448,788 / 3,357 / 425,216` (`12/12`) |
| `codex_d2g_f2c_t1_01a27394` (`slugify` T1) | `codex` / `39` | `1 / 0 / 0` | `11 / 9 / 2 / 0` | `0` | `0 / - / -` | `1 / 0` | `0 / 0` | `491,491 / 3,492 / 454,272` (`12/12`) |
| `codex_d2g_f2c_t2_01a27398` (`slugify` T2) | `codex` / `46` | `1 / 0 / 0` | `8 / 6 / 2 / 0` | `0` | `0 / - / -` | `0 / 0` | `0 / 0` | `489,408 / 3,360 / 455,552` (`13/13`) |
| Archived `Case E2-NEG-01` (`.agc/evidence/wp-d2-g`) | `agy` (summary) | `2` (`resolve` retry) | missed full set; `2` sym errors | `0` (skipped) | `0` (69T / 370.1K / CP 0) | `2+ / 0` | raw `codex exec` | N/A (redacted summary only) |

*(Note: `Reviewer` column counts `run_command` events matching reviewer CLIs/preflight/invocations, including preflight checks. All `16` analyzed logs had `0` `agc_core_events` faults.)*

---

## 4. Confirmed Waste, Potential Issues & Unobservable Items

### 4.1 Confirmed Evidence Across the 8 Audit Dimensions

1. **Substantial Duplication Between Global Entry (`GEMINI.md`/`AGENTS.md`) and `agc-integration/SKILL.md`:**
   - `COMMON_RULES.md` ("Mandatory AGC Dynamic Governance Startup Sequence", lines 5–18) + `overlays/antigravity.md` (lines 4–7) duplicate the **Skip Gate**, **Role Boundaries**, **4-step startup order**, **`--save` persistence rules**, **`PERMISSION_DENIED` recovery cross-reference**, **`<skills>` symlink override**, and **`is_authorization_or_pass: false` advisory notice** already defined in `agc-integration/SKILL.md` (`12,383` B). Every substantive task pays both the always-on `GEMINI.md` cost (`~2.4–3.0K` est. tok) and the `agc-integration` read (`~3.1–3.9K` est. tok).
2. **Cross-Document Overlap Across `COMMON_RULES`, `workflow-routing`, `engineering-quality`, and `review-routing`:**
   - Simplicity / surgical scope / verification rules appear in `COMMON_RULES.md` §§1–4 (`~2.4K` B), `engineering-quality/SKILL.md` (`3,912` B), and `verification-before-completion/SKILL.md` (`3,646` B).
   - Durable state, handoff, and compaction recovery appear across `COMMON_RULES.md` (lines 7, 59, 65), `overlays/antigravity.md` (line 8), `agc-integration/SKILL.md` §§3–4, and `workflow-routing/SKILL.md` §6 (`~6.2K` B).
   - Independent review & non-self-approval appear in `COMMON_RULES.md` §2, `workflow-routing` §5, and `review-routing` (`21,256` B).
3. **Eager Startup Loading & Premature `review-models.yaml` Reads (`Confirmed`):**
   - `Catalog v1` binds `development-workflow` `required_skills` to all `4` skills (`engineering-quality`, `review-routing`, `resource-routing`, `verification-before-completion`), forcing **`65,464` B** of startup reads even for small `W1` tasks or tasks with zero resource selection.
   - In **7 of 7** Antigravity dev traces that read `review-models.yaml` (`12,592` B), it was read **at startup** (`seq 12–25`) long before the first reviewer command (`seq 42–84`). Worse, in `agy_prod_b2_a2b909a2` it was read **18 times** (~`226 KB` cumulative tool output!), and **6 times** in `agy_wp_e2_2_e0bf8783`.
4. **AGC CLI JSON Metadata Bloat (`Confirmed`):**
   - `agc discover --harness agy` emits **`20,903` B** (`~5.2–6.5K` est. tok): pretty-printing adds `3,085` B (`14.8%`), and internal/empty fields (`package_sha256`, `rel_path`, `source_root`, empty `domains`/`tags`/`requires`/`compatible_harnesses`, `"harness_compatibility": "undeclared"`) account for **`35.8%`** (`7,484` B).
   - `agc resolve` (dev) emits **`6,306` B**, of which **`21.5%`** (`1,358` B) is `sha256` / `rel_path` / `source_root` / repeated `note`.
5. **Dual Exposure Between Antigravity Native `<skills>` (`29`) and `agc discover` (`24`):**
   - **21 skills** (`15` Superpowers + `3` `.agents/skills` + `3` `gov` skills) plus `workflow-routing` (`catalog.workflows[]`) appear in **both** Antigravity's always-on `<skills>` prompt block AND AGC (`discover`/`resolve`).
   - Specifically, the **4 `<HOME>/.gemini/config/skills/*` symlinks** (`1,162` B in `<skills>`) are advertised every turn even though Antigravity rejects `read_file` on them (causing `1` symlink error in `agy_wp_d2g_ff0f7547` and `2` in `Case E2-NEG-01`), while the `3` managed skills (`content-strategy`, `copywriting`, `social`) are **AGC-only**.
6. **Duplicate Reads & Unnecessary Re-Resolution Inside Single Sessions (`Confirmed`):**
   - Even without checkpoints, Codex `F2c T1` and `F2c T2` read `resource-routing` and `review-routing` **2× each** (`+2` duplicate reads per 12-turn session), and `F2b` ran `agc resolve` twice plus `agc discover` (`3` CLI calls).
   - In `agy_d2g_f1b_clamp_14990812` (`W1`, 34 turns), AGC CLI ran **5 times** (`3` `PERMISSION_DENIED` failures before succeeding with `BypassSandbox: true`).
7. **Post-Compaction Full-Set Re-Reads (`Confirmed`):**
   - Across `4` checkpoints in `agy_wp_e2_1_35d91cc4`, checkpoints 1 & 2 triggered `agc load` (each failing `PERMISSION_DENIED` first -> `4` CLI calls) and re-read all **7** governance docs twice (`14` duplicate reads, `~140 KB`). `agy_wp_d2g_ff0f7547` re-read all **7** docs (`10` duplicate reads total) after its checkpoint. `agy_prod_b2_a2b909a2` (`9` checkpoints) racked up **`20` duplicate governance reads** (`18` `review-models.yaml` + `4` `review-routing`), even though `agc load` was not re-run.
8. **Sandbox & Symlink Friction Retries (`Confirmed`):**
   - Because host `settings.json` intentionally omits read-only allowlist rules for `<HOME>/.local/share/agc/INSTALL_MANIFEST.json`, nearly every Antigravity session fails its first `agc resolve`, first `agc resolve --save`, and first post-compaction `agc load` with `PERMISSION_DENIED` (`1–4` wasted tool calls + model round-trips per session), and `agy` sessions accumulated `10–79` total `native_permission_or_sandbox` / `native_protection_boundary` events.

### 4.2 Explicitly Unobservable / Unverified Items

- Exact token split inside Antigravity's hidden system prompt, tool declarations, and `22.4K` UI Context readout.
- Hidden `thinking`/`reasoning` token counts (stripped by design).
- Child subagent internal AGC calls, file reads, and token consumption (`subagent_invocations_count = 0` in the 16 audited parent traces; even when invoked, `agy_transcript`/`codex_rollout` parent logs do not inline child histories).
- Causal separation of `GEMINI.md` growth vs native harness drift across Nov 30 (`d3133614`) and Dec 14 (`a829554f`).

---

## 5. Candidate Optimizations Ranked by Impact & Change Risk *(Recommendations Only — Zero Applied)*

| Rank | Candidate Optimization | Expected Savings | Change Risk | Target Layer |
|---:|---|---|---|---|
| **1** | **Defer `review-models.yaml` (`12.6 KB`) & stage-specific `required_skills` (`review-routing` `21.3 KB`, `resource-routing` `4.0 KB`) until their stage actually triggers** (via `workflow-routing` / `Catalog v2` stage-scoped skills, instead of eager Tier-2 startup). | **`-25 KB` to `-38 KB`** (`~6.3K–9.5K` est. tok) on simple `W1`/non-review tasks; cuts multi-read waste (`18×` in `a2b909a2`). | **Low–Medium** (must preserve `review-routing` gate integrity & anti-improvisation check before any reviewer runs). | `Catalog` / `workflow-routing` |
| **2** | **Trim `COMMON_RULES.md` + `overlays/*.md` vs `agc-integration/SKILL.md` duplication** (keep ultra-compact global trigger + non-overridable invariants in `GEMINI.md`/`AGENTS.md`, or inline compact skip/recovery rules so short tasks don't load `12.4 KB` `agc-integration` unless needed). | **`-3 KB` to `-5 KB`** always-on per-turn (`~750–1,250` est. tok every turn on T0 & long sessions) OR **`-12.4 KB`** on Tier-2 startup. | **Medium** (must verify via `E2-MVP` / canary that adherence like `Case E2-NEG-01` does not regress). | `<PERSONAL_GOV_REPO>` / `agc-integration` |
| **3** | **Eliminate `PERMISSION_DENIED` retry round-trips on read-only AGC** (either optional 4-path read-only allowlist documented in `WP-D2-R` §5, OR `agc-integration` explicitly instructing harnesses to pass `BypassSandbox: true` directly on known-external read-only `agc` if policy permits, OR project-local cache). | **`-1` to `-4` failed tool turns** per `agy` session (`F1b` had `3/5` failed AGC calls). | **Low** if strictly read-only paths; **Requires User Approval** per host permission boundary. | Host sandbox settings / `agc-integration` |
| **4** | **Compact `--format compact` (or trimmed default) for `agc discover` / `agc resolve`** (omit `sha256`/`package_sha256` unless `--verbose`, omit empty `[]` fields & redundant `rel_path`/`source_root` for agent callers). | **`-35.8%`** (`-7.5 KB`) on `discover`; **`-21.5%`** (`-1.4 KB`) on `resolve` JSON. | **Low** (keep full JSON behind flag/internal API for `analytics.py` hash verification). | `agc_core/cli.py` / `resolver.py` |
| **5** | **Remove or hide broken `<HOME>/.gemini/config/skills/*` symlinks from native `<skills>`** (if Antigravity natively rejects them anyway, keeping only canonical AGC paths prevents symlink errors and saves `1,162` B always-on). | **`-1,162` B** always-on + **`0` symlink retries**. | **Low–Medium** (requires testing fallback behavior when AGC is unavailable). | Native `~/.gemini/config/skills` |
| **6** | **Post-compaction delta recovery** (`agc load --summary` + reload only changed/required docs rather than re-reading all 7 docs + `review-models.yaml` verbatim across every checkpoint). | Saves **`~50–140 KB`** of repeated `read_file` context across multi-checkpoint sessions (`WP-E2-1`, `a2b909a2`). | **Medium–High** (compaction drops prior reads from context, so skipping re-reads risks adherence drift unless summarized cleanly). | `workflow-routing` §6 / `agc load` |

---

## 6. `WP-EFF-01B` Minimal Controlled Experiment Design *(Design Only — NOT Executed)*

### 6.1 Experimental Arms & Priority Comparisons

- **Arm A (Native Floor):** Harness default with **zero** personal rules/MD and **zero** AGC.
- **Arm B (Pre-AGC Governance):** `git archive` of `<PERSONAL_GOV_REPO> @ 8fa4e51` (`GEMINI.md` `4,452` B + `skills/`), no AGC CLI.
- **Arm C (Current AGC Governance):** `<PERSONAL_GOV_REPO> @ b6657dc` + live `AGC v0.6-d4a8d47` in a disposable Git repo.
- **Arm D (Direct-Path Equivalent of C, No AGC):** Equivalent rules/workflows/skills to C (`COMMON_RULES` + harness overlay + `b6657dc` skills + `default-workflow`) referenced via direct paths **without** calling `agc discover/resolve/load` or writing `.agc/tasks/*.json`.
- **Priority Comparisons:** **(1) `B vs C`** (net real-world cost/benefit of upgrading from pre-AGC to current AGC) and **(2) `C vs D`** (pure AGC mechanism delta, isolated from rule-content growth `D - B`).

### 6.2 Mandatory Pre-Run Isolation Canary Gate *(BLOCKING — Zero Global Edits, Zero Auth Copying)*

Because modifying live `~/.gemini/config/GEMINI.md`, `~/.codex/AGENTS.md`, `~/.omp/agent/AGENTS.md` or copying credentials is **prohibited**, `WP-EFF-01B` MUST pass a 1-turn isolation canary (prompt: *"Reply with the exact rule header you see, or `NONE` if no custom rules are loaded."*) **before** running any Arm A/B/D comparison:

| Harness | Non-Mutating Isolation Mechanism | Trace / Token Telemetry | Canary & Feasibility Status |
|---|---|---|---|
| **OMP (`omp/19.1.1`)** *(Primary Clean A/B/C/D Harness)* | Arms A/B/D: `--no-context-files --no-rules --no-skills --no-extensions --no-session` + `--append-system-prompt <arm_md>`<br>Arm C: `--no-session` (uses live `~/.omp/agent/AGENTS.md` + `agc`) | `--mode json --print` emits structured JSONL (`usage` + tool calls). Note: `E2-MVP` `agc trace` marks `omp` unsupported, so `omp` JSONL is parsed read-only directly without building a new platform. | **Mechanically Verified Flags** (`WP-D2-G` / `review-models.yaml`); must pass 1-turn canary confirming `NONE` in Arm A. |
| **Codex CLI (`codex 0.171.0`)** *(Cross-Check Harness if Canary Passes)* | Arms A/B/D: `codex exec --ephemeral -c project_doc_max_bytes=0` (suppresses `~/.codex/AGENTS.md` without copying `auth.json`!) + `-c developer_instructions=...` or `model_instructions_file` for B/D.<br>Arm C: `codex exec` (uses live `~/.codex/AGENTS.md` + `agc`). | Native `codex exec --json` / `codex_rollout` **directly supported by `agc trace` / `agc analyze`** (`v0.6-d4a8d47`). | **Canary Required:** Must verify `-c project_doc_max_bytes=0` yields `NONE` in Arm A and `-c developer_instructions` / `model_instructions_file` loads B/D cleanly without leaking `~/.codex/AGENTS.md`. |
| **Antigravity (`agy 1.5.30`)** *(Blocked for A/B/D Unless Canary Passes)* | `~/.gemini/config/GEMINI.md` is auto-loaded globally and cannot be edited; test `--agent` / `--settings` / `--disable-slash-commands` in 1-turn canary. | Native `agy_transcript` / `stream-json` supported by `agc trace` / `agc analyze`. | **Likely Blocked for A/B/D:** Prior `WP-D2-P` §3 noted `agy` retains global `GEMINI.md` alongside project rules. If Arm A canary leaks `COMMON_RULES`, **do NOT run polluted A/B/D on `agy`**; restrict `agy` to Arm C observational baseline or skip `agy` A/B/D. |

### 6.3 Minimal Experiment Matrix, Controls & Call Budget

**Controls:** Fix harness, exact model selector & reasoning effort (e.g. non-Codex `opencode-go` / `kimi-code` or `codex` matching quota), identical task prompt, identical starting Git commit in disposable `/tmp/wp-eff-01b/`, identical acceptance tests, and explicit cold (`Turn 1`) vs warm (`Turn 2+`) cache logging (`n = 2` independent repeats per cell to bound stochasticity).

| Tier | Task Definition | Arms Run | Repeats (`n`) | Model Calls / Run (Est.) | Total Model Calls (1 Harness) |
|---|---|---|---:|---:|---:|
| **Canary** | 1-turn isolation leak check (`NONE` vs Arm marker) | A, B, D | `1` | `1` | **`3` calls** |
| **T0 (Fresh Q&A)** | Turn 1: `"你好"`; Turn 2: `"What is 19 * 23?"` (tests always-on floor, warm cache, Skip Gate `0` AGC calls) | A, B, C, D | `2` | `2` API turns | **`16` turns** (`8` runs) |
| **T1-NonDev** | Read-only analytical/resource question (tests `default-workflow` vs `workflow-routing` suppression) | B, C, D | `2` | `~2–4` API turns | **`~12–24` turns** (`6` runs) |
| **T1-Dev (`W1`)** | Single-file stdlib Python helper + unit tests (fixed commit & test suite; measures startup reads, `--save`, Seatbelt retries) | A, B, C, D | `2` | `~6–12` API turns | **`~48–96` turns** (`8` runs) |
| **T2 (Full Dev + Review)** | **Conditional / Deferred:** Multi-file feature + compaction/recovery + `omp_review` | B, C, D | `1` *(only if triggered)* | `~20–40` + reviewer | **Deferred** (not in Phase 1) |

- **Total Phase-1 Footprint (1 primary isolated harness, T0 + T1):** `25` sessions (`3` canary + `8` T0 + `6` T1-NonDev + `8` T1-Dev), ~`79–139` model API turns total (`$0.00` cash on existing authorized subscription; add `+25` sessions only if running a second canary-clean harness).

### 6.4 Explicit Stop Conditions for `WP-EFF-01B`

1. **Canary Leak Failure:** Any Arm A/B/D canary exposes global `GEMINI.md`/`AGENTS.md` content -> **STOP** that harness immediately; do not contaminate baseline data.
2. **Zero-Cash / Quota Guardrail:** Any provider pool reaches `>= 90%` utilization or risks paid overages/credits -> **STOP** immediately (`$0.00` hard cap).
3. **Decisive T0/T1 Convergence:** If `B vs C` and `C vs D` deltas on T0 + T1 already conclusively quantify always-on, startup, and friction overhead, **skip T2** and proceed directly to optimization selection.
4. **Unbounded Variance / Confound:** If `n=2` repeats show `> 2x` variance driven by prompt-cache eviction or model nondeterminism rather than governance payload, **STOP** and report confound rather than scaling runs blindly.
