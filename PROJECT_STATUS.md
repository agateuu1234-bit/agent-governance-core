# Project Status — Agent Governance Core (AGC)

- **Last Updated:** 2026-12-11
- **Current Phase:** `Phase 0 — Initialization` (`WP-00`)
- **Repository:** `agateuu1234-bit/agent-governance-core` (Public)
- **Active Branch:** `phase0/init` (branched from `main` @ `14b815f6a136e4c86bc93bd1bdfd595f96fab70a`)
- **PR / Review State:** Open PRs: `0` | Independent Review Rounds Used: `0` (Phase 3 Spec/Architecture Review pending `WP-03`)

---

## 1. Work Package Status

| ID | Phase | Status | Notes |
|---|---|---|---|
| **WP-00** | Phase 0 — Initialization | `COMPLETED_PENDING_PLANNER_REVIEW` | Public GitHub repo created; baselines ingested in isolated scratch; Charter, Requirements Baseline, Baseline Synthesis, Roadmap, Status, and Decision Log authored. |
| **WP-01** | Phase 1 — Prior Art | `PENDING` | Awaits planner task breakdown using `WP-00` baseline synthesis. |
| **WP-02** | Phase 2 — Harness Experiments | `PENDING` | Awaits `WP-01` findings and `E01`–`E08` experiment plan. |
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
| **H1** | Governance decoupled from Orchestration | `E0` | `UNVERIFIED` |
| **H2** | Multi-scope Governance & dynamic task re-resolution | `E0` | `UNVERIFIED` |
| **H3** | Open-ended pluggable domain workflows + Default fallback + preserved dev gates | `E0` (partial context from prior `T05` showing `cc-wf-studio`/`skill-canvas` lack dir-based auto-discovery) | `UNVERIFIED` |
| **H4** | Central logical Governance & Skill Library (`Stored`/`Available`/`Assigned`/`Loaded`/`Applied`) | `E0` (`rulesync` & `vercel-labs/skills` static sync/lockfile verified at `E3`/`E4` in prior research; dynamic 5-state lifecycle untested) | `UNVERIFIED` |
| **H5** | Minimal verifiable Governance Package + LLM/deterministic split | `E0` (`review-models.yaml` provides reference manifest precedent; `T08` confirmed static tools lack semantic conflict checks) | `UNVERIFIED` |
| **H6** | Role-based & recursive governance inheritance & budget preservation | `E0` | `UNVERIFIED` |
| **H7** | Runtime verification & fail-closed security controls | `E0` (`omp_review` read-only overlay verified in prior WP-05; cross-harness enforcement & drift untested) | `UNVERIFIED` |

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
  - `antigravity-review-routing` currently has no `LICENSE` file; clarify licensing boundaries before reusing/deriving files publicly.
  - Native `agy`, `omp`, and `codex` isolation/override boundaries are not yet verified at `E3`/`E4` for concurrent roles and recursive delegation (`E03`–`E05`).
- **Next Directly Actionable Step:**
  1. Complete `WP-00` privacy scan, link check, commit, and push `phase0/init`.
  2. Hand back to planner with baseline synthesis to plan `WP-01` (Prior Art & Technical Landscape) and `WP-02` (`E01`–`E08` experiments).
