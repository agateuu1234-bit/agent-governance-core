# Project Status — Agent Governance Core (AGC)

- **Last Updated:** 2026-12-11
- **Current Phase:** `Phase 1 — Prior Art & Harness Capability Pre-Discovery` (`WP-01`)
- **Repository:** `agateuu1234-bit/agent-governance-core` (Public)
- **Active Branch:** `phase1/prior-art` (branched from `phase0/init` @ `675e1860fcafa61960c6183af6753f9adfdef296`)
- **PR / Review State:** Open PRs: `0` | Independent Review Rounds Used: `0` (Phase 3 Spec/Architecture Review pending `WP-03`)

---

## 1. Work Package Status

| ID | Phase | Status | Notes |
|---|---|---|---|
| **WP-00** | Phase 0 — Initialization | `DONE` | Public GitHub repo created; baselines ingested in isolated scratch; Charter, Requirements Baseline, Baseline Synthesis, Roadmap, Status, and Decision Log pushed on `phase0/init`. |
| **WP-01** | Phase 1 — Prior Art | `COMPLETED_PENDING_PLANNER_REVIEW` | Evaluated 11 standards/prior-art repos & community issues (`E1`/`E2`), audited SPDX compatibility, and captured `E1`/`E2` capability surface matrix for `agy 1.5.28`, `omp/19.1.1`, and `codex-cli 0.171.0` (`docs/PRIOR_ART_RESEARCH.md`, `docs/HARNESS_CAPABILITY_MATRIX.md`). |
| **WP-02** | Phase 2 — Harness Experiments | `PENDING` | Awaits planner `E01`–`E08` runtime experiment plan informed by `WP-01` isolation findings. |
| **WP-03** | Phase 3 — Architecture & Checkpoint | `PENDING` | Mandatory STOP & consolidated report to user upon completion. |

---

## 2. Verified Local Environment Baseline (Sanitized)

Observed locally during `WP-00` initialization (exact CLI versions):

- `agy`: `1.5.28`
- `omp`: `omp/19.1.1`
- `codex`: `codex-cli 0.171.0`
- `orca`: `1.4.268`
- `git`: `2.54.0`
- `python3`: `3.14.7`
- `node`: `v26.3.0`
- Future-candidate CLI presence check: `claude` not found, `opencode` not found.
- Active live governance config (`~/.gemini/config/`): untouched (read-only verification only).

---

## 3. Architectural Hypothesis Tracker (`H1`–`H7`)

| ID | Hypothesis Summary | Current Evidence | Status |
|---|---|---|---|
| **H1** | Governance decoupled from Orchestration | `E2` (boundary verified in `orca`, `t3code`, `bernstein` vs AGC gap; runtime `E3` pending) | `IN_PROGRESS` |
| **H2** | Multi-scope Governance & dynamic task re-resolution | `E1`/`E2` (static layers mapped; dynamic task/session switches unverified) | `IN_PROGRESS` |
| **H3** | Open-ended pluggable domain workflows + Default fallback + preserved dev gates | `E1`/`E2` (`agy` `skills.json`/`rules.json` triggers mapped; isolated `E06` pending) | `IN_PROGRESS` |
| **H4** | Central logical Governance & Skill Library (`Stored`/`Available`/`Assigned`/`Loaded`/`Applied`) | `E1`/`E2` (`agentskills.io` + `rulesync`/`skills` gaps mapped; 5-state lifecycle untested) | `IN_PROGRESS` |
| **H5** | Minimal verifiable Governance Package + LLM/deterministic split | `E2` (`t3code` `OrchestratorMcpDelegateTaskInput` & `AGT` spec patterns analyzed; schema deferred to `WP-03`) | `IN_PROGRESS` |
| **H6** | Role-based & recursive governance inheritance & budget preservation | `E2` (monotonic narrowing verified in `t3code` `delegatedTaskModes.ts` & `AGT` `ScopeChain`; multi-hop review budget untested) | `IN_PROGRESS` |
| **H7** | Runtime verification & fail-closed security controls | `E1`/`E2` (cli flags mapped; `agy`/`codex` hooks documented fail-open; `omp` natives cache observed; runtime `E3` pending) | `IN_PROGRESS` |

---

## 4. Experimental Scenario Tracker (`E01`–`E08`)

| Scenario | Description | Status | Evidence Tier |
|---|---|---|---|
| **E01** | Single-Agent Dynamic Routing (`agy`) | `PENDING` | `E0` |
| **E02** | Central Skill Library & Version/Missing/Conflict Handling | `PENDING` | `E0` |
| **E03** | Cross-Harness Governance Distribution (`agy` -> `omp` / `codex`) | `PENDING` | `E0` |
| **E04** | Concurrent Role Isolation (Developer vs Independent Reviewer) | `PENDING` | `E0` |
| **E05** | Recursive Delegation & Budget/Gate Inheritance | `PENDING` | `E0` |
| **E06** | Pluggable Domain Workflows & Mixed-Work Dev Gates | `PENDING` | `E0` |
| **E07** | Governance Conflict & Fail-Closed Behavior | `PENDING` | `E0` |
| **E08** | Session Recovery & Governance Drift | `PENDING` | `E0` |

---

## 5. Resource & Budget Status

- **Incremental Cash Budget:** `$0.00` spent / `$0.00` cap.
- **Resource Policy:** Reuse existing local CLIs and existing authorized subscriptions strictly within `resource-routing` boundaries; private resource inventory remains outside Git and is never exposed to public files or independent reviewers.
- **Live Governance Protection:** Zero modifications made to live `~/.gemini/config/` symlinks or `antigravity-review-routing` production state.

---

## 6. Blockers, Risks & Next Action

- **Current Blockers:** None.
- **Key Open Risks to Watch:**
  - `antigravity-review-routing` and `edmret/ed-orchestrate` currently have no `LICENSE` file; treat them strictly as test targets / architectural inspiration and do not copy code.
  - `agy 1.5.28` built-in docs (`~/.gemini/config/`, `PreToolUse`) conflict with `microsoft/agent-governance-toolkit` (`$ANTIGRAVITY_CLI_HOME/.antigravity/`, `BeforeTool`); exact runtime home isolation and hook precedence must be verified in `WP-02` before spawning concurrent sessions.
  - Both `agy` and `codex` command hooks are documented as failing open on timeout/error, and `omp/19.1.1` requires a writable `~/.omp/natives/19.1.1` directory at startup; `WP-02` (`E04`, `E07`) must verify native tool/sandbox enforcement (`omp --tools=...`, `codex -s read-only`) separately from advisory prompts/hooks.
- **Next Directly Actionable Step:**
  1. Complete `WP-01` privacy scan, link check, commit, and push `phase1/prior-art`.
  2. Hand back to planner (`enter_plan_mode`) with `WP-01` findings to design `WP-02` (`E01`–`E08` isolated runtime experiments).
