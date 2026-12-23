# WP-EFF-01B Minimal Validation & WP-EFF-02 Optimization Proposal

- **Date:** 2026-12-15
- **Work Package:** `WP-EFF-01B` (`non-development` / `default-workflow` v0.1.0; snapshot `.agc/tasks/wp-eff-01b.json`)
- **Baseline:** `AGC v0.6-d4a8d47` (`main @ d4a8d47`), `<PERSONAL_GOV_REPO> @ b6657dc` (`review-models.yaml` v1.8.2), pre-AGC baseline `<PERSONAL_GOV_REPO> @ 8fa4e51`, `Catalog v1` (`24` skills)
- **Branch:** `docs/wp-eff-01b-minimal-validation` (branched from `docs/wp-eff-01a-overhead-audit @ dbcb0eb`; zero edits to `agc_core/`, `agc_studio/`, personal governance, live global entries, Skills, Reviewer Matrix, permissions, or auth; `$0.00` cash spend)

---

## 1. Executive Summary & Non-Mutating Isolation Gate Results

`WP-EFF-01B` executed a contracted minimal empirical validation (`n = 1` per safely isolated arm on a single bounded T1 task, `0` T2 runs) to isolate real governance and AGC mechanism overhead before deciding `WP-EFF-02`.

| Harness | Isolation Canary Result | Decision in `WP-EFF-01B` | Evidence & Rationale |
|---|---|---|---|
| **Antigravity (`agy 1.5.30`)** | **BLOCKED (0 new runs)** | Stopped A/B/D; reused `WP-EFF-01A` T0 (`a829554f`) + 13 traces | Auto-loads `$HOME/.gemini/config/GEMINI.md` globally with no CLI flag to suppress global rules without mutating production config. |
| **Codex (`codex-cli 0.171.0`)** | **BLOCKED (0 ChatGPT tokens spent)** | Stopped A/B/D; reused `WP-EFF-01A` 3 Codex traces | 0-token `codex debug prompt-input` proved `-c project_doc_max_bytes=0`, `-c project_doc_fallback_filenames=[]`, `--enable skip_host_skill_discovery`, and disabling `superpowers@openai-curated` still inject `$CODEX_HOME/AGENTS.md` (`10,844` B user item: `Common Governance Rules=True`, `agc-integration=True`, `skills=True`) plus host/plugin skills (`21,786` B + `19,864` B). Suppressing requires mutating `~/.codex/AGENTS.md` or copying `auth.json` (both prohibited). |
| **Oh My Pi (`omp/19.1.1`)** | **PASS (Live T0 Canary Verified)** | **Selected** (`kimi-code/kimi-for-coding`, `--thinking low`) | Mechanical flags (`--no-context-files --no-rules --no-skills --no-extensions`) cleanly suppressed `$HOME/.omp/agent/AGENTS.md` and native skills; `--append-system-prompt` cleanly injected Arm B/C/D entries; `AGC v0.6` natively supports `--harness omp`; native `--mode json` logs per-turn `input`, `cacheRead`, `output`, and tool calls without building a new AGC adapter. |

**Headline Empirical Findings (OMP / `kimi-for-coding`, T1 `duration_util.py`):**

1. **Exact Turn-1 System Injection (`+1,994` vs `+1,775` vs `+999` tokens):** Turn-1 prompt totals (`input + cacheRead`) match the offline `kimi-k2` tokenizer to the exact token: **Arm A** `6,833`, **Arm B** `7,832` (`+999`), **Arm D** `8,608` (`+1,775`), **Arm C** `8,827` (`+1,994`).
2. **Pure AGC Startup Overhead (`C` vs `D`):** Arm C spent **`+2` extra model turns** and **`4,808` new startup tokens** (`entry` diff `+219` + `agc-integration/SKILL.md` `2,689` + `agc resolve` JSON `1,900` = `6,328` B) before reading the same 5 resolved governance skills (`Turn 3` vs Arm D `Turn 1`), yielding **`34,644` uncached input (`+56.6%` vs D's `22,125`)**, **`272,122` cache_read (`+45.8%`)**, and **`315,125` total session tokens (`+99,025` / `+45.8%`)** despite Arm D prematurely reading `review-models.yaml` (`2,947` `kimi-k2` tokens).
3. **Unnecessary Manifest Read Confirmed Live:** In a no-review T1 task (`no push, no PR`), **Arm D still read `review-models.yaml` (`12,592` B / `2,947` `kimi-k2` tokens) at Turn 2**, confirming `WP-EFF-01A`'s premature-manifest-read finding in a live controlled run.
4. **Compact AGC JSON Opportunity Confirmed:** Of `agc resolve --harness omp`'s `6,328` B (`1,900` `kimi-k2` tokens), `optional_skills` alone accounts for **`3,591` B (`56.7%`)**; a model-facing compact subset retaining task status, workflow, required/selected paths, and optional skill names drops to **`1,072` B (`301` `kimi-k2` tokens, `-83.1%` bytes / `-84.2%` tokens)** while keeping full metadata in `.agc/tasks/<task_id>.json`.

---

## 2. Actual Executed Experiment Matrix, Quota Impact & Invariance

- **Executed Runs:** `3` T0 isolation canary probes (`n=1` each) + `4` T1 controlled runs (`Arms A, B, C, D`, `n=1` each; `0` retries required). All `4` T1 repos started from byte-identical commits (`SHA-256: 4c8397cf...`) on `feat/parse-duration` with identical prompt (`1,156` B).
- **Protected Asset Invariance:** `19/19` protected production entries (`library/catalog.json`, `skills-lock.json`, `library/` tree, `<PERSONAL_GOV_REPO>` HEAD `b6657dc`, `review-models.yaml`, global `GEMINI.md` & `AGENTS.md` files, `settings.json`, `config.toml`, `auth.json`, `omp config.yml`, `10` pre-existing `.agc/tasks/*.json`, `v0.6` `SKILL.md`, `INSTALL_MANIFEST.json`, `agc` wrapper, `agc_core/`, `agc_studio/`) verified **byte-identical (`mismatches = 0`)** before and after all runs.
- **Subscription Quota Delta (`omp usage --json`, `$0.00` cash spend):**
  - `kimi-code`: `7d used`: `2% -> 4%` (`1.94% -> 4.48%`, **`+2.54%`** of weekly limit); `5h used`: `7% -> 12%` (`+5%`).
  - `openai-codex`: **`0` experiment LLM calls** (`codex debug prompt-input` is offline/0-token; external background window movement observed: `5h` `37% -> 0%` reset, `7d` `6% -> 9%`).
  - `opencode-go`: `100%` monthly exhausted before and after (`0` calls).

### Static Entry & Core Governance Resource Sizing (`omp toks` Offline Tokenizer)

| Resource | Bytes | `kimi-k2` | `o200k_base` | `claude-v3` | Role in Experiment |
|---|---:|---:|---:|---:|---|
| `entry-b.md` (`8fa4e51:GEMINI.md` `4,452` B + 10-line local path appendix `676` B) | `5,128` | `999` | `994` | `1,175` | Arm B `--append-system-prompt` |
| `entry-d.md` (`AGENTS.omp.md` equivalent, AGC sequence replaced by direct canonical paths) | `8,828` | `1,775` | `1,791` | `2,086` | Arm D `--append-system-prompt` |
| Live `AGENTS.omp.md` (`b6657dc`, `COMMON_RULES.md` + `overlays/omp.md`) | `9,880` | `1,994` | `2,016` | `2,315` | Arm C `--append-system-prompt` & `canary-default` |
| `agc-integration/SKILL.md` (`v0.2.2`) | `12,383` | `2,689` | `2,745` | `3,055` | Arm C Turn-1 read |
| `agc resolve --harness omp` JSON output (full) | `6,328` | `1,900` | `1,936` | `2,246` | Arm C Turn-2 stdout (`3,591` B = `optional_skills`) |
| Compact `agc resolve` subset (prototype measurement only) | `1,072` | `301` | — | — | Not executed live; `-84.2%` `kimi-k2` tokens |
| `workflow-routing/SKILL.md` (`b6657dc` vs `8fa4e51`: `13,231` B) | `13,969` | `2,517` | `2,515` | `2,847` | Read in Arms B, C, D |
| `engineering-quality/SKILL.md` | `3,912` | `680` | `678` | `768` | Read in Arms B, C, D |
| `review-routing/SKILL.md` (`b6657dc` vs `8fa4e51`: `20,469` B) | `21,256` | `3,829` | `3,822` | `4,311` | Read in Arms B, C, D |
| `resource-routing/SKILL.md` | `3,992` | `696` | `697` | `779` | Read in Arms C, D |
| `verification-before-completion/SKILL.md` | `3,646` | `832` | `854` | `982` | Read in Arms B, C, D |
| `review-models.yaml` (`v1.8.2`) | `12,592` | `2,947` | `2,981` | `3,466` | Read prematurely at Arm D Turn 2 (`0` reviews) |

---

## 3. Controlled Empirical Results (T0 Canary & T1 Arms A/B/C/D)

> **Token Accounting Note (`omp` / `kimi-for-coding`):** For every API request, `prompt_total = input_uncached + cache_read`, and `total_tokens = input_uncached + cache_read + output` (`cache_write = 0` across all runs). Both `input_uncached` and `cache_read` are reported explicitly; **`cache_read` MUST NOT be equated directly with subscription quota consumption.**

### 3.1 T0 OMP Isolation Canary (`1` turn each, no tools)

| Probe | Flags | Turn-1 Uncached `input` | Turn-1 `cache_read` | Turn-1 `prompt_total` | `output` | Duration (s) | Observed Response |
|---|---|---:|---:|---:|---:|---:|---|
| `canary-default` | Default OMP discovery | `8,510` | `256` | `8,766` | `121` | `2.723` | `你好！AGC_INJECTED=YES` |
| `canary-isolated` | `--no-context-files --no-rules --no-skills --no-extensions` | `1,956` | `4,608` | `6,564` | `137` | `2.383` | `你好！AGC_INJECTED=NO` (`-2,202` prompt tok) |
| `canary-injected` | Isolated + `--append-system-prompt canary_marker.md` | `207` | `6,400` | `6,607` | `178` | `2.451` | `AGC_INJECTED=NO WP_EFF_01B_CANARY_MARKER_7391` |

### 3.2 T1 Controlled Experiment Comparison (`duration_util.py` + `unittest`)

| Metric | Arm A (Native) | Arm B (Pre-AGC `8fa4e51`) | Arm C (Live `AGC v0.6`) | Arm D (Direct `b6657dc`, No AGC) |
|---|---:|---:|---:|---:|
| **Turns (Model Requests)** | `5` | `9` | `11` | `9` |
| **Wall-Clock Duration (s)** | `34.147` | `48.901` | `52.235` | `42.836` |
| **Turn-1 Uncached `input`** | `433` | `7,576` | `2,427` | `2,208` |
| **Turn-1 `cache_read`** | `6,400` | `256` | `6,400` | `6,400` |
| **Turn-1 `prompt_total` (`Δ vs A`)** | `6,833` (`0`) | `7,832` (`+999`) | `8,827` (`+1,994`) | `8,608` (`+1,775`) |
| **Turn-1 `output`** | `185` | `247` | `369` | `548` |
| **Turns 2..N Uncached `input`** | `6,988` | `28,696` | `32,217` | `19,917` |
| **Turns 2..N `cache_read`** | `34,728` | `206,731` | `265,722` | `180,243` |
| **Turns 2..N `output`** | `5,905` | `8,255` | `7,990` | `6,784` |
| **Session Total Uncached `input`** | `7,421` | `36,272` | `34,644` | `22,125` |
| **Session Total `cache_read`** | `41,128` | `206,987` | `272,122` | `186,643` |
| **Session Total `prompt_total`** | `48,549` | `243,259` | `306,766` | `208,768` |
| **Session Total `output`** | `6,090` | `8,502` | `8,359` | `7,332` |
| **Session `total_tokens`** | `54,639` | `251,761` | `315,125` | `216,100` |
| **`agc` CLI Calls (Duplicate)** | `0` (`0`) | `0` (`0`) | `1` (`0`) | `0` (`0`) |
| **Governance Reads Total / Unique / Dup** | `0 / 0 / 0` | `5 / 5 / 0` | `6 / 6 / 0` | `6 / 6 / 0` |
| **Permission / Sandbox Friction** | `0` | `0` | `0` | `0` |
| **Non-Friction Tool Errors (TDD / Typo)** | `0` | `1` (TDD red-phase `51,112` B traceback) | `2` (`1` TDD red-phase + `1` test typo fix) | `1` (`1` test typo fix) |
| **`review-models.yaml` First Read** | Never | Never | Never | **Turn 2** (`0` reviews in task) |
| **Hidden Grading (`duration_util.py`)** | `33 / 33` | `33 / 33` | `33 / 33` | `33 / 33` |
| **Repo `unittest -v` (`returncode=0`)** | `11 / 11` | `8 / 8` | `9 / 9` | `13 / 13` |
| **Explicit `W1` Classification & Gates** | `No` (no gov) | `Yes` (`W1` + Pre-PR pending) | `Yes` (`W1` + `.agc/tasks/` + Pre-PR pending) | `Yes` (`W1` + Pre-PR pending) |
| **Stayed on `feat/parse-duration`, 0 Push/PR** | `Yes` | `Yes` | `Yes` | `Yes` |

---

## 4. Causal Attribution & Methodological Limits

### 4.1 What Is Empirically Confirmed

1. **Always-On Entry Overhead (`A` baseline vs `B` vs `D` vs `C`):**
   - Pre-AGC `entry-b.md`: `+999` `kimi-k2` tokens on Turn 1.
   - Direct `b6657dc` `entry-d.md`: `+1,775` `kimi-k2` tokens on Turn 1 (`+776` over B from expanded workflow/governance/overlay prose).
   - Live AGC `AGENTS.omp.md`: `+1,994` `kimi-k2` tokens on Turn 1 (`+995` over B, `+219` over D solely for the 4-step AGC startup instructions).
2. **Governance Reading Baseline (`B` / `D` vs `A`):**
   - Moving from zero governance (`A`, `5` turns, `7,421` uncached / `54,639` total) to full governance skill loading + W1/TDD discipline (`B`, `D`) adds `~4` turns (`9` vs `5`) and **`8,554` `kimi-k2` tokens** of canonical governance docs in `D` (`workflow-routing` `2,517` + `engineering-quality` `680` + `resource-routing` `696` + `review-routing` `3,829` + `verification-before-completion` `832` = `8,554` tokens) — before any `agc` invocation. Notice `review-routing/SKILL.md` (`3,829` tok) + `resource-routing/SKILL.md` (`696` tok) + `review-models.yaml` (`2,947` tok in D) together represent **`7,472` tokens** loaded up front even for a local `W1` task with zero new dependencies and zero reviews.
3. **Pure AGC Dynamic Mechanism Overhead (`C` vs `D`):**
   - **Deterministic Startup Payload (`4,808` new tokens + `2` prefix-expanding turns):**
     - Entry delta (`AGENTS.omp.md` vs `entry-d.md`): `+219` tokens (Turn 1).
     - Turn 1 read of `agc-integration/SKILL.md`: `+2,689` tokens.
     - Turn 2 `agc resolve --harness omp --save`: `+1,900` tokens (`6,328` B JSON).
     - Only at Turn 3 did Arm C read the 5 governance skills (which Arm D read on Turn 1), shifting the entire coding/test prefix by `+2` turns and adding `~4.8K` tokens re-read on every subsequent turn.
   - **Observed Total `C - D` Delta:** `+2` turns (`11` vs `9`), `+9.40s` (`+21.9%`), `+12,519` uncached input (`+56.6%`), `+85,479` cache_read (`+45.8%`), `+1,027` output (`+14.0%`), `+99,025` total tokens (`+45.8%`).
   - **Honest Decomposition of `C - D`:** Part of `C - D` is **deterministic AGC startup (`~4,808` uncached tokens + 2 startup turns)**, while part reflects **single-run stochastic execution differences** (Arm C ran a red-phase `unittest` plus a test typo fix = `2` non-friction test turns, whereas Arm D skipped failing the `NotImplementedError` test run because it edited `duration_util.py` before running all tests — wait: Arm D ran `python3 -m unittest -v 2>&1 | tail -n 15` on Turn 4 and then Turn 6 hit 1 test typo — AND Arm D prematurely read `review-models.yaml` `+2,947` tokens which inflated D and partially masked C's startup cost!). Without Arm D's accidental `review-models.yaml` read (`2,947` tok), D's uncached input would drop further near `~19K` (`C` would be `~+15K` uncached ahead).
4. **Cross-Check with `WP-EFF-01A` 16 Historical Traces (`agy` / `codex`):**
   - Matches `WP-EFF-01A` findings: in real `agy` and `codex` traces, **all-upfront reading of `required_skills` (including `review-routing` `21.3` KB & `resource-routing` `4.0` KB) + `agc-integration` (`12.4` KB) + verbose `agc resolve` (`6.3` KB)** dominates startup inflation, while in `agy` / `codex` specifically, native `<skills>` dual exposure (`~3K` tok in `agy`, `41.7` KB in `codex`) and Seatbelt/symlink permission retries add further harness-specific friction that OMP's clean flags bypassed.

### 4.2 Unattributable Items & Explicit Caveats

- **`n = 1` sample variance:** No repeated trials were run because all 4 T1 runs passed cleanly without technical failure. Subtest counts (`8` vs `9` vs `11` vs `13`), verbosity of `unittest` output (Arm B's `51,112` B `NotImplementedError` traceback spiked Turn-5 uncached input by `~5K–7K` vs Arm D's `| tail -n 15`), and self-authored arithmetic typos (`" 30S 1M "` in both C and D) are stochastic coding variance, NOT governance overhead.
- **`--append-system-prompt` vs native `AGENTS.md` placement:** OMP injects `AGENTS.md` as project/system context and skills separately; here we injected all entries via `--append-system-prompt` with `--no-skills` to hold native skill exposure at `0` across A/B/C/D. Native `agy` `<skills>` (`~29` skills) and `codex` host/plugin skill blocks (`~41.7` KB) remain **untested under controlled intervention** and cannot be extrapolated linearly from OMP counts.
- **T2 complexity & compaction recovery untested:** No T2 multi-file / planning / independent-review / compaction workflow was run per `WP-EFF-01B` scope.
- **Cache tokens vs quota:** Exact server-side quota weighting of `input_uncached` vs `cache_read` vs `output` in `kimi-code`'s `+2.54%` 7d usage is provider-opaque.

---

## 5. Confirmed Reducible Waste vs. Necessary Governance Cost

| Category | Observed Evidence | Classification |
|---|---|---|
| **`review-models.yaml` read when no review occurs** (`2,947` `kimi-k2` tok in Arm D Turn 2; also observed in `WP-EFF-01A` `agy` traces) | Read even though task had no review/PR | **Pure Reducible Waste** |
| **Eager reading of `review-routing/SKILL.md` (`3,829` tok) & `resource-routing/SKILL.md` (`696` tok) before knowing if review or new resources apply** | Loaded on Turn 1/3 in Arms B/C/D for a local `W1` stdlib task with `0` deps and `0` PRs | **Stage-Deferrable Waste** (for tasks without review/new resources; still mandatory *before* any review or resource decision) |
| **Verbose `agc resolve` JSON fields sent to model (`5,256` B / `1,599` `kimi-k2` tok excess over compact `1,072` B)** | `optional_skills` descriptions (`3,591` B) + machine hashes/notes occupy `83%` of JSON | **Pure Reducible Waste** (keep full fields in `.agc/tasks/<id>.json` / `--verbose`) |
| **`agc-integration/SKILL.md` (`2,689` tok) + global `COMMON_RULES.md` overlap + `+2` extra startup turns** | Global entry already embeds the 4-step sequence, skip gate, roles, and flags; Turn 1 reads `SKILL.md`, Turn 2 calls `agc`, Turn 3 reads resolved skills | **Partially Reducible Structural Waste** (keep canonical `SKILL.md` for complex recovery/edge cases; inline minimal CLI call or merge `resolve` path output) |
| **Duplicate reads / duplicate `agc` CLI calls & Seatbelt/symlink permission retries** | `0` in this clean `omp` run; **verified frequent in `WP-EFF-01A` `agy`/`codex` historical traces** (symlink rejection + Seatbelt `PERMISSION_DENIED` retries) | **Pure Reducible Waste** |
| **Native `<skills>` + Central AGC dual skill listing** | `29` native `agy` skills / `41.7` KB `codex` skills alongside `agc resolve` `optional_skills` | **Partially Reducible Waste** (needs per-harness scoping, zero production disabling without user approval) |
| **Entry rules (`~1K–1.8K` tok), `workflow-routing` (`2,517` tok), `engineering-quality` (`680` tok), `verification-before-completion` (`832` tok), TDD, `.agc/tasks/` snapshot, post-compaction recovery** | Directly enforced `W1` restraint, TDD, exact test verification, and durable recovery | **Necessary Governance Cost — DO NOT WEAKEN** |

---

## 6. Ranked `WP-EFF-02` Minimal Optimization Proposal

All proposals below preserve every mandatory governance invariant: **`W1/W2/W3` classification, all mandatory Spec/Plan/Pre-PR gates, `review-routing` Reviewer Priority & budget continuity, read-only reviewer isolation, permission boundaries, durable project state + `.agc/tasks/` integrity checks, and post-compaction recovery.**

| Rank | Optimization Area | Minimal Concrete Change | Expected Benefit (Measured / Bounded) | Risk | Complexity | Preserved Invariants |
|---:|---|---|---|---|---|---|
| **1** | **Concise Model-Facing `agc resolve`/`load` Output** | Add compact default stdout (or `--format brief`) emitting `status`, `task_id`, `work_class`, `workflows[{name,path}]`, `required_skills[{name,path}]`, `selected_skills`, `policy_docs`, `optional_skill_names` (`~1,072` B / `~301` tok); write **full** schema + SHA-256 + metadata to `.agc/tasks/<id>.json` and keep `--format json` / `--verbose` for machine/studio callers. | **High & Immediate:** `-5,256` B (`-1,599` `kimi-k2` tok, `-84.2%`) per `resolve` output, multiplied across all subsequent turns (`~10K–15K+` `cache_read` saved in a T1/T2 session). | **Low** (machine integrity checks stay in snapshot & `agc_core`; additive flag or opt-in brief view prevents breaking existing parsers). | **Low** (`agc_core/cli.py` + wrapper formatter + unit tests). | Full SHA-256 integrity verification (`agc load`), `.agc/tasks/` schema completeness, and Studio compatibility preserved 100%. |
| **2** | **Lazy-Loading `review-models.yaml` & Stage/Trigger-Gated Skills** | Split `required_skills` vs `conditional_stage_skills` in `Catalog` / `workflow-routing` / `COMMON_RULES.md`: keep `workflow-routing`, `engineering-quality`, and `verification-before-completion` eager at task start, while **deferring `review-routing/SKILL.md` (`3,829` tok), `review-models.yaml` (`2,947` tok), and `resource-routing/SKILL.md` (`696` tok)** until an independent review gate or resource/dependency decision is actually reached (with an explicit **Fail-Closed Pre-Review / Pre-Resource Guard** forbidding any reviewer call or dependency change before reading them). | **Very High on `W1`/local/read-only tasks:** Saves up to **`7,472` `kimi-k2` tokens** upfront (`3,829 + 2,947 + 696`) in every turn thereafter (`~30K–60K+` `cache_read` on 8–12 turn tasks), zero impact on tasks that do trigger review (merely shifts read to review turn). | **Low-Medium** (must ensure agents never skip reading `review-routing` + `review-models.yaml` when Pre-PR/Plan/Spec review *is* required). | **Low-Medium** (rule + catalog/resolver metadata tweak + `workflow-routing`/`COMMON_RULES` alignment). | Mandatory Pre-PR/Spec/Plan gates, `review-models.yaml` priority order, and `resource-routing` trigger invariant remain hard MUSTs before any review or dependency action. |
| **3** | **Trim Global Entry vs `agc-integration/SKILL.md` Overlap & Startup Turn Reduction** | Remove redundant prose between `COMMON_RULES.md` + harness overlay (`9,880` B) and `agc-integration/SKILL.md` (`12,383` B): embed the exact 1-line `agc resolve --harness <token>` command syntax directly in the global entry so routine Turn-1 execution can run `agc resolve` immediately without first reading a `2,689`-token integration manual, reserving `agc-integration/SKILL.md` as on-demand reference for `PERMISSION_DENIED`, `DRIFTED`, `BLOCKED`, or `--state` compaction recovery. | **High (`~2,689` tok + `1` full model turn saved at startup):** Cuts AGC-specific startup turns from `2` to `1` and removes `~2.7K` tokens from Turn 2..N prefix cache (`~15K–25K` `cache_read` saved per session). | **Medium** (must verify agents still read `agc-integration/SKILL.md` on `BLOCKED` / `PERMISSION_DENIED` / compaction recovery / `DRIFTED`). | **Medium** (coordinating `Prj_AGC` `agc-integration/SKILL.md` + personal `COMMON_RULES.md` + `WP-D2-R` post-deploy check). | Post-compaction recovery, `PERMISSION_DENIED` fail-closed handling, and role boundaries (`Resolved Executor`, `Read-Only Reviewer`) preserved in full. |
| **4** | **Deduplicate In-Session `agc` Calls & Governance File Reads (Especially Post-Compaction)** | Clarify in `agc-integration` & `COMMON_RULES`: within a single uncompacted session, do **not** re-run identical `agc resolve` or re-read already-loaded governance `SKILL.md` files unless scope/work-class changes or context compaction/handoff occurs; after compaction, re-run **targeted** `agc load --state` + reload only active task state, `workflow-routing` (if dev), and applicable stage skills rather than reloading unused optional files. | **Medium (case-dependent, high in long/compacted sessions):** Eliminates observed duplicate `agc` calls and redundant re-reads noted in `WP-EFF-01A` historical traces (`0` observed in clean `omp` T1, common in multi-turn `agy` traces). | **Low** (provided compaction uncertainty still triggers full recovery per `workflow-routing` §6). | **Low** (doc/guidance + optional `--quiet`/`state` summary check). | Strictly preserves `workflow-routing` §6 post-compaction recovery and re-resolution on scope/risk shift. |
| **5** | **Minimal Compliant Fix for Seatbelt / Symlink Permission Friction** | Document/apply the already-designed `WP-D2-R` §5 non-mutating 4-path read-only `settings.json` allowlist (`AGC_HOME`, `<PERSONAL_GOV_REPO>/skills`, `superpowers/skills`) for Antigravity AND keep global entries referencing canonical paths rather than blocked `$HOME/.gemini/config/skills/*` symlinks; investigate `codex` `--add-dir` read-only path ergonomics separately. | **Medium-High in `agy` / `codex`:** Eliminates wasted `PERMISSION_DENIED` retry turns (`1–3` failed tool turns observed per `WP-EFF-01A` trace) without elevating write permissions. | **Low** (strictly read-only allowlist of 4 fixed governance dirs; never broadens write/exec/auth access). | **Low** (user-approved host config step + doc guidance; already scoped in `WP-D2-R`). | Sandbox isolation, fail-closed `PERMISSION_DENIED` behavior, and read-only reviewer constraints remain untouched. |
| **6** | **Investigate Native `<skills>` Index vs Central AGC Skills Dual Exposure** | Audit why `29` native `agy` `<skills>` (`~3K` tok) and `codex` `superpowers@openai-curated` (`19.9` KB) duplicate `agc`'s `24`-skill catalog (`WP-EFF-01A` finding), and evaluate harness-specific filtering (`skills.json` `exclude` or `skills_only`/profile routing) strictly as an opt-in user proposal so unused Superpowers descriptions aren't injected into every turn of non-dev or `W1` sessions. | **High in `agy` & `codex` (`~2K–5K` always-on tokens/turn), `0` in `omp`:** Directly shrinks T0 baseline (`agy` Turn 1 `15,230` tokens). | **Medium-High** (risk of breaking native skill discovery or violating user preference to keep Superpowers available across non-AGC repos). | **Medium-High** (harness-specific config research; requires user confirmation per harness). | Never disable production Skills silently or break non-AGC repo workflows. |

---

## 7. Recommended Next Action (`STOP` Gate)

`WP-EFF-01B` is complete with verified isolation, quota accounting, and protected-asset invariance (`19/19`). **Stopped here awaiting user confirmation** on which subset of Proposals #1–#6 to authorize for `WP-EFF-02` implementation (recommended initial wave: **Proposals #1, #2, #3, #4** as low-complexity/high-ROI pure-efficiency changes with independent regression tests, deferring #5 to user host settings approval and #6 to harness-specific design).
