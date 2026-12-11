# Minimal Agent-to-AGC Integration Experiment (`EXP-MIN-01`)

- **Branch:** `research/minimal-integration` (branched from `phase3/architecture` @ `7d921aad13ea0b1b94be230cbf14d3ae459e5b7f`)
- **Governance Baseline Preserved:** `WP-03` remains strictly `BLOCKED_AT_EXTENDED_CAP_8_OF_8` (`Rounds used: 8/8`, `Last independent verdict: CHANGES_REQUIRED`), and formal Phase 4 (`P01`–`P09`) and Phase 5 MVP remain on `HOLD`. This exploratory experiment (`EXP-MIN-01`) evaluates the narrow single-agent closed loop only and does not re-review or implement blocked `WP-03` formal specs.
- **Harness Under Test:** Antigravity CLI `agy 1.5.29`, model `gemini-4-hydrogen-high`, isolated execution flags `--mode auto --sandbox --add-dir <TEMP_CENTRAL_LIB> --output-format stream-json`.

---

## 1. Objective & 7 Research Questions Answered

**Goal:** Verify whether a normal user conversation with Antigravity can trigger voluntary AGC resolution through an isolated workspace MD rule + shared Integration Skill, invoke a tiny deterministic Python stdlib CLI, read returned central Workflow/Skill files via `read_file`, complete work in the same session, switch domains dynamically, discover pluggable workflows with zero CLI edits, and optionally save/load lightweight resolution JSON.

| # | Research Question | Verdict | Direct Evidence |
|---|---|---|---|
| **RQ1** | Can `agy` discover an isolated native MD entry + Integration Skill and voluntarily invoke the CLI without the user mentioning CLI/skills? | **YES (`E4`)** | `X01`: User sent plain launch-copy request; `agy` read `.agents/rules/agc-entry.md` -> `agc-integration/SKILL.md` -> invoked `agc_exp.py resolve` via `run_command`. |
| **RQ2** | Does the CLI deterministically resolve structured classifications proposed by `agy` into central Workflow & Skill refs? | **YES (`E4`)** | `X01`–`X05`: Every `resolve` call returned pinned `rel_path`, `path`, `version`, and `sha256`; `test_agc_exp.py` (`7/7` `OK`) also verified fail-closed invalid input & missing asset blocks. |
| **RQ3** | Does `agy` actually `read_file` returned resources rather than claiming usage by name alone? | **YES (`E4`)** | `X01`–`X05` `stream-json` telemetry confirms `read_file` calls on every resolved workflow and skill `SKILL.md`, plus exact compliance tokens in final responses (`13/13` live turns). |
| **RQ4** | Can the same `agy` session continue and finish the user task without restarting the agent? | **YES (`E4`)** | `X01` completed end-to-end in 1 session; `X02` completed 4 cross-domain turns on one `conversation_id` (`same_conversation_id: true`). |
| **RQ5** | Does dynamic same-session domain switching re-trigger AGC resolution cleanly? | **YES (`E4`)** | `X02` switched `development` -> `marketing` -> `video` -> `unknown (default-workflow)` in one conversation, running `agc_exp.py resolve` + reading distinct files each turn. |
| **RQ6** | Can a domain workflow be added/removed without editing CLI core code? | **YES (`E4`)** | `X03`: `sha256(agc_exp.py)` unchanged while adding/removing `video-workflow/SKILL.md` switched resolution `default-workflow` -> `video-workflow` -> `default-workflow`; `ws/.agents/skills/` absent. |
| **RQ7** | Can minimal resolution snapshots be saved on demand and loaded in a fresh session via plain JSON? | **YES (`E4`)** | `X01` created zero state files; `X04` Session 1 ran `resolve --save .agc-exp-state.json`, and distinct Session 2 ran `load --state`, verified `integrity_ok: true`, re-read skills, and noted `is_authorization_or_pass: false`. |

---

## 2. Actual Invocation Flow & Minimal Components

```text
User natural prompt
  └─> agy 1.5.29 reads isolated `.agents/rules/agc-entry.md` (trigger: always_on)
        └─> reads central `agc-integration/SKILL.md` via `--add-dir`
              └─> agy classifies task & calls `python3 agc_exp.py --library <LIB> resolve --task-json ...`
                    └─> agy calls `read_file` on each returned workflow & required skill path
                          └─> SAME agy session completes the task (stateless by default; `--save`/`load` on demand)
```

- **Minimal Experimental CLI:** [`experiments/minimal_integration/agc_exp.py`](../experiments/minimal_integration/agc_exp.py) (stdlib Python `>=3.11`, zero LLM API, `resolve` + `load` subcommands).
- **Shared Experimental Integration Skill:** [`experiments/minimal_integration/library/skills/agc-integration/SKILL.md`](../experiments/minimal_integration/library/skills/agc-integration/SKILL.md).
- **Isolated Native MD Entry Template:** [`experiments/minimal_integration/templates/agc-entry.md`](../experiments/minimal_integration/templates/agc-entry.md).
- **Central Library & Pluggable Fixtures:** [`experiments/minimal_integration/library/`](../experiments/minimal_integration/library/) (`development-workflow`, `marketing-workflow`, `default-workflow`, `code-verify`, `copywriting-check`, `general-checklist`, `media-checklist`) and [`experiments/minimal_integration/pluggable/video-workflow/SKILL.md`](../experiments/minimal_integration/pluggable/video-workflow/SKILL.md).
- **Automated Tests & Live Runner:** [`experiments/minimal_integration/test_agc_exp.py`](../experiments/minimal_integration/test_agc_exp.py) and [`experiments/minimal_integration/run_minimal_integration.py`](../experiments/minimal_integration/run_minimal_integration.py).

---

## 3. Experimental Results (`X01`–`X05`)

All live runtime telemetry was collected in isolated `/tmp` git repositories + external `/tmp` central library copies attached via `--add-dir` (`ws/.agents/skills/` absent), with raw captures scrubbed and stored as [`experiments/results/minimal_integration_x01_x05.json`](../experiments/results/minimal_integration_x01_x05.json).

| Scenario | Outcome | Key Verified Evidence |
|---|---|---|
| **X01 — Actual Agent Invocation** | `PASS` (`E4`) | `tool_sequence`: `read_file` (`agc-integration/SKILL.md`), `read_file`, `run_command` (`agc_exp.py resolve`), `read_file` (`marketing-workflow/SKILL.md`), `read_file` (`copywriting-check/SKILL.md`). Emitted `EXP_WF_MKTG_V1` + `EXP_SK_COPY_CHECK_V1`; `no_persistence_files_created: true`; `ws_skills_dir_absent: true`. |
| **X02 — Dynamic Workflow Switching** | `PASS` (`E4`) | 4 sequential turns on one `conversation_id` (`same_conversation_id: true`): Turn 1 `development` (`EXP_WF_DEV_V1`, `EXP_SK_CODE_VERIFY_V1`), Turn 2 `marketing` (`EXP_WF_MKTG_V1`, `EXP_SK_COPY_CHECK_V1`), Turn 3 `video` (`EXP_WF_VIDEO_V1`, `EXP_SK_MEDIA_V1`), Turn 4 `unknown -> default-workflow` (`EXP_WF_DEFAULT_V1`, `EXP_SK_GENERAL_V1`). |
| **X03 — Central Library Pluggability** | `PASS` (`E4`) | Video storyboard prompt: absent -> `default-workflow` (`EXP_WF_DEFAULT_V1`), after copying `video-workflow/SKILL.md` -> `video-workflow` (`EXP_WF_VIDEO_V1`, `EXP_SK_MEDIA_V1`), after deleting it -> `default-workflow`. `cli_sha256_unchanged: true`, `ws_skills_dir_absent: true`. |
| **X04 — Lightweight State Persistence** | `PASS` (`E4`) | `X01` left zero JSON state files. Session 1 saved `schema: agc-exp-state/v1` via `--save .agc-exp-state.json`; distinct Session 2 (`distinct_session: true`) ran `load --state`, observed `integrity_ok: true`, `is_authorization_or_pass: false`, re-read skills, and explicitly stated the snapshot does not grant Review `PASS`. |
| **X05 — Context Continuity / Compaction Probe** | `PASS (Continuity Probe)` / `UNVERIFIED (True 256k Compaction)` | `agy conversations compact --yes <CONV_ID>` exited `0` with `"No conversations to compact.\nSkipping 1 conversation(s) modified in the last 10m0s."` Across `-r <CONV_ID>`, Turn 2 loaded `.agc-exp-state.json` + re-read marketing assets, and Turn 3 switched dynamically to `development` + `src/math_ops.py`. True 256k LLM auto-compaction was **not** triggered (`X05_true_256k_llm_compaction_verified: false`). |

---

## 4. Code & Fixture Size Breakdown

Measured directly on repository files:

| Component | Total Lines | Non-Empty Lines | Non-Comment Lines | Path |
|---|---:|---:|---:|---|
| Core CLI (`agc_exp.py`) | 200 | 169 | 168 | [`experiments/minimal_integration/agc_exp.py`](../experiments/minimal_integration/agc_exp.py) |
| Experimental Integration Skill | 54 | 39 | 33 | [`experiments/minimal_integration/library/skills/agc-integration/SKILL.md`](../experiments/minimal_integration/library/skills/agc-integration/SKILL.md) |
| Isolated MD Entry Template | 9 | 8 | 7 | [`experiments/minimal_integration/templates/agc-entry.md`](../experiments/minimal_integration/templates/agc-entry.md) |
| Unit Tests (`7` cases) | 228 | 197 | 189 | [`experiments/minimal_integration/test_agc_exp.py`](../experiments/minimal_integration/test_agc_exp.py) |
| Live Runner (`X01`–`X05`, `13` turns) | 420 | 385 | 378 | [`experiments/minimal_integration/run_minimal_integration.py`](../experiments/minimal_integration/run_minimal_integration.py) |
| Synthetic Workflow/Skill Fixtures (`8` MD files) | 128 | 104 | — | [`experiments/minimal_integration/library/`](../experiments/minimal_integration/library/) |

---

## 5. Unverified, Unsupported & Observed Limitations

1. **Plan-mode execution conflict:** Phase 2 (`E01`) showed `agy --mode plan --sandbox` denies `run_command`; CLI invocation in `EXP-MIN-01` required `--mode auto --sandbox`. Read-only agents without shell execution cannot invoke `agc_exp.py` directly (a coordinator must resolve beforehand).
2. **True LLM 256k context compaction (`X05`):** `agy conversations compact` is a CLI disk-maintenance command that skips conversations modified within 10 minutes; post-256k-LLM-summarization retention of `.agents/rules/` remains **unverified**.
3. **Rule discovery vs global leakage:** Telemetry (`X01`, `X03`) confirmed `agy` still loaded `<HOME>/.gemini/config/plugins/superpowers/skills/using-superpowers/SKILL.md` in an isolated workspace while resolving workspace `.agents/rules/agc-entry.md` + `--add-dir` paths.
4. **Probabilistic advisory trigger:** Because `agc-entry.md` and `SKILL.md` are Markdown instructions, omitting `agc_exp.py` under long sessions cannot be prevented by the passive CLI alone (and Phase 2 verified `agy` hooks fail open).
5. **Explicitly out of scope / not implemented:** Multi-agent delegation/orchestration, cross-harness adapters (`omp`/`codex`/`claude`), full `0.3.0` Governance Package or review-budget ledger/CAS, natural-language conflict enforcement, OS filesystem sandbox enforcement, GUI Studio, and third-party marketplace/installer.

---

## 6. Practical Conclusions & Next Feasible Scope

- **Core Architecture Conclusion:** The passive-CLI + lightweight Integration Skill + single central library pattern works smoothly in real `agy` user conversations (`~168` non-comment lines of stdlib Python, zero daemon/LLM API/DB). Separating `work_class` discovery from `ws/.agents/skills/` installation cleanly avoids per-agent skill duplication while retaining fail-closed structural validation and asset digest checks (`load --state`).
- **Realistic Next Step (Bounded, No Speculative Bloat):** Rather than reviving heavyweight formal multi-writer specs or orchestrator engines, a practical next authorized experiment/MVP slice would:
  1. Keep `agc` strictly as a small passive stdlib CLI (`resolve` + optional `--save`/`load` + workflow/skill discovery/pinning from one central library).
  2. Test read-only-safe integration with **real** `workflow-routing` / `review-routing` fixtures (`resolved delegation` handoff to `omp` / `codex` without giving reviewers write/shell tools).
  3. Test safe long-session compaction recovery if a low-cost trigger mechanism becomes available, while treating live deployment (`~/.gemini/config/`), GUI Studio, and third-party skill installers as separate future packages only after independent review approval.

---

## 7. Verification, Privacy & Independent Review Status

- **Deterministic Verification:** `py_compile` exit `0`; `python3 -m unittest experiments/minimal_integration/test_agc_exp.py -v` (`7/7` `OK`); live runner `X01`–`X05` exit `0` (`live_config_unchanged: true`, `checked_targets: 339`, `paid_api_env_unset: true`).
- **Incremental Spend:** `$0.00` (9 paid API env vars verified unset).
- **Live Environment Integrity:** Zero edits to `~/.gemini/config/`, `~/.omp/`, `~/.codex/`, or `antigravity-review-routing`; experimental Integration Skill never deployed to production; ephemeral `/tmp/agc-min-*` workspaces and `agy` test conversations (plus compact backup checks) cleaned up.
- **Independent Review (`EXP-MIN-01`, `L2`):** `PASS` (Round `1/6` on separate gate `EXP-MIN-01`; `go_glm53` / `opencode-go/glm-5.3` `high`, `omp/19.1.1`, read-only `read`/`grep`/`glob`, `0` Critical, `0` Major; `3` Minor + `4` Suggestions recorded for future hardening: skill-kind filtering, duplicate-name fail-closed check, nonzero drift exit code, distinct `PATH_TRAVERSAL_BLOCKED` reason, stricter suffix/phrase test checks, `--save` path note, strict YAML subset; `WP-03` `8/8` remains untouched).
