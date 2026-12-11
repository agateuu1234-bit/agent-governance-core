# Roadmap & Work Packages — Agent Governance Core (AGC)

> **Methodology:** Research-driven development governed by `workflow-routing` §6 (persistent project state & work packages). Large-scale formal MVP development does **not** begin until Phase 3 reaches a validated architecture decision, passes required independent review, and receives explicit user GO authorization.

---

## High-Level Phases (Phases 0–5)

| Phase | Scope | Gate / Exit Requirement | Authorization Status |
|---|---|---|---|
| **Phase 0 — Initialization** (`WP-00`) | Public GitHub repo creation, Charter, Requirements Baseline, Baseline Synthesis, Roadmap, Project Status, Decision Log | Clean privacy audit; branch `phase0/init` pushed; planner review | **DONE (`phase0/init`)** |
| **Phase 1 — Prior Art & Technical Landscape** (`WP-01`) | Open-source standards & projects (`Agent Skills`, `AGENTS.md`, `AgentMakefile`, Orca, T3 Code, `ed-orchestrate`, `microsoft/agent-governance-toolkit`, etc.), reuse vs gap matrix, community demand/differentiation | Verifiable citations, license/maintenance audit, non-duplication evidence matrix | **DONE (`phase1/prior-art`)** |
| **Phase 2 — Native Harness Experiments** (`WP-02`) | Isolated runtime experiments (`E01`–`E08`) across `agy`, `omp`, and `codex` with reproducible scripts, fixtures, sanitized logs, and diffs | Empirical `E3`/`E4` evidence for each hypothesis `H1`–`H7` and scenarios `E01`–`E08` | **DONE (`phase2/experiments`)** |
| **Phase 3 — Architecture, Review & GO/NO-GO** (`WP-03`) | Simplified `0.3.0` Passive CLI + Integration Skill architecture, `Apache-2.0` [`LICENSE`](LICENSE), Round 6–8 independent adversarial review (`8/8` reached) | Independent `PASS` under user-extended `WP-03` budget (`8` max rounds) | **BLOCKED (`8/8` Cap Reached: `R8 CHANGES_REQUIRED` — Stopped Cleanly)** |
| **Phase 4 — Minimal Proof of Concept** | Isolated runtime PoC (`P01`–`P09`, `<= 600` LOC core-only Python stdlib target; helpers/skills/tests tracked separately) with existing coordinator, no daemon/CAS/orchestrator | Conditional GO gated strictly upon Phase 3 `PASS` / user disposition | **BLOCKED (Awaiting User Disposition of `WP-03` `8/8` Stop)** |
| **Phase 5 — Minimal Viable Product (MVP)** | Bounded MVP docs, automated tests, rollback, Pre-PR Review & PR delivery | Separate future explicit user **GO** approval after Phase 4 | **HOLD (Requires Post-Phase-4 Authorization)** |

---

## Work Package Definitions (`WP-00` – `WP-03`)

> **Session & Context Discipline (`workflow-routing` §6):** Large independent work packages (`WP-01`, `WP-02`, `WP-03`) should evaluate fresh-session handoff at package boundaries whenever context capacity or isolation requires it, preserving zero-ambiguity state in `PROJECT_STATUS.md`.

### `WP-00` — Phase 0 Initialization & Baseline Ingestion
- **Objective & Scope:** Create public GitHub repo `agateuu1234-bit/agent-governance-core`, establish `phase0/init` branch, ingest `antigravity-review-routing` and sanitized prior Governance Studio research conclusions, and write durable project initialization records.
- **Requirement Mapping:** Mission §1–§3, §8 (Phase 0), §11, §13.
- **Dependencies:** None.
- **Deliverables:** `.gitignore`, `README.md`, `docs/CHARTER.md`, `docs/REQUIREMENTS_BASELINE.md`, `docs/BASELINE_SYNTHESIS.md`, `ROADMAP.md`, `PROJECT_STATUS.md`, `DECISION_LOG.md`.
- **Acceptance Criteria:** Public repo live; zero commits to `main`; zero leaked private identifiers/paths/credentials; all markdown links valid; prior verified findings mapped without duplication.
- **Authorization & Resource Limits:** `$0` incremental cash; read-only ingestion of reference repos in scratch outside repo; no modifications to live `~/.gemini/config/`.
- **Applicable Checks / Reviews:** Automated privacy/secret grep scan, relative link check, Git status verification, planner handback. (No PR opened in `WP-00`; Pre-PR Review gates any PR opened later.)
- **Git / PR Strategy:** Commit and push to `phase0/init` only; never commit to `main`.
- **Handoff / Stop Criteria:** Stop upon pushing `phase0/init` and hand back baseline synthesis + local environment versions to planner.

### `WP-01` — Prior Art, Standards & Orchestrator Landscape (`Phase 1`)
- **Objective & Scope:** Audit `Agent Skills` standard & progressive disclosure, `AGENTS.md`, `AgentMakefile`, Orca native orchestration/plugins, T3 Code harness adapters & delegation, `ed-orchestrate`, `microsoft/agent-governance-toolkit` (deep dive beyond E1/E2), and additional policy/context/delegation/drift projects; assess licenses (`MIT` vs `Apache-2.0` compatibility), community issues/demand, and reusable components.
- **Requirement Mapping:** Mission §7, §8 (Phase 1), §14 (Deliverable 2).
- **Dependencies:** `WP-00`.
- **Deliverables:** Prior Art & Ecosystem Research report, License & Reuse Compatibility Matrix, updated `DECISION_LOG.md` & `PROJECT_STATUS.md`.
- **Acceptance Criteria:** Every named project independently verified (existence, commit/version, maintenance status, license, actual capabilities vs claims); clear reuse vs build-gap evidence.
- **Authorization & Resource Limits:** `$0` incremental cash; read-only web/GitHub API/local shallow clones in scratch only; no unvetted install scripts.
- **Applicable Checks / Reviews:** Source/doc verification (`E1`/`E2` minimum), privacy scan, state update.
- **Git / PR Strategy:** Dedicated branch (`phase1/prior-art` or stacked on approved base); no unapproved merges to `main`.
- **Handoff / Stop Criteria:** Reconcile findings with `WP-02` experiment needs and hand back for `WP-02` execution/review or fresh-session boundary.

### `WP-02` — Native Harness Experiments (`Phase 2`, `E01`–`E08`)
- **Objective & Scope:** Design and execute reproducible, isolated `E3`/`E4` experiments across `agy`, `omp`, and `codex` covering harness capability matrix dimensions (§6) and scenarios `E01`–`E08` (§9), avoiding duplication of already-verified `rulesync`/`vercel-skills` static sync tests.
- **Requirement Mapping:** Mission §5, §6, §8 (Phase 2), §9 (`E01`–`E08`), §12, §14 (Deliverables 3, 4, 11).
- **Dependencies:** `WP-00`, `WP-01`.
- **Deliverables:** Reproducible test scripts, sanitized fixtures, Harness Capability Matrix (`agy`, `omp`, `codex`), Native Harness Experiment Report (`E01`–`E08` logs/diffs/findings), updated Hypothesis & Scenario trackers.
- **Acceptance Criteria:** Real isolated runtime evidence (`E3`/`E4`) for supported capabilities; explicit `BLOCKED`/limitation reports where harnesses lack native enforcement; zero live global config modifications; reproducible scripts preserved in repo while raw/sensitive captures are stripped.
- **Authorization & Resource Limits:** `$0` incremental cash; existing local subscriptions/CLIs only; strict workspace/HOME/temp isolation; no desktop focus stealing.
- **Applicable Checks / Reviews:** Privacy/sanitization audit on all scripts/logs/fixtures; empirical check that no claims rely on mocks or CLI `--help` extrapolation.
- **Git / PR Strategy:** Dedicated branch (`phase2/experiments`); retain reproducible scripts & sanitized evidence; never commit raw JSONL/tokens.
- **Handoff / Stop Criteria:** Checkpoint at scenario group boundaries if context grows; complete all `E01`–`E08` assessments before `WP-03`.

### `WP-03` — Architecture Synthesis, Independent Review & Phase 3 Decision Checkpoint (`Phase 3`)
- **Objective & Scope:** Synthesize `WP-01` and `WP-02` evidence to evaluate architecture alternatives (Markdown/Skill-only, Markdown+CLI, lightweight library/SDK, existing orchestrator integration, OSS extension, or minimal custom layer), define Scope/Inheritance/Governance Package/Skill Distribution/Verification designs (if warranted), submit for `review-routing` independent adversarial review, and prepare the mandatory Phase 3 Consolidated Decision Report (`GO` / `NO-GO`).
- **Requirement Mapping:** Mission §5, §8 (Phase 3), §10, §14 (Deliverables 5–10, 12), §15, §16.
- **Dependencies:** `WP-01`, `WP-02`.
- **Deliverables:** Architecture Alternatives & Decision Record, Governance Scope & Inheritance Model, Governance Package Design, Skill Distribution Strategy, Security & Runtime Verification Model, MVP Scope & Acceptance Criteria (or `NO-GO` / reuse recommendation), Independent Review Record, Consolidated Phase 3 Report.
- **Acceptance Criteria:** All Section 15 review challenges evaluated; valid independent `PASS` (per `review-routing`, L2/L3 as risk dictates without resetting budgets); explicit `GO`/`NO-GO` recommendation backed by `E3`/`E4` evidence.
- **Authorization & Resource Limits:** `$0` incremental cash; existing `review-routing` reviewer pools only (`review-models.yaml`); strict reviewer read-only isolation.
- **Applicable Checks / Reviews:** Mandatory independent adversarial review under `review-routing` (L2/L3) before presenting final Phase 3 recommendation.
- **Git / PR Strategy:** Dedicated branch (`phase3/architecture`); do not merge formal dev PRs without explicit user authorization.
- **Handoff / Stop Criteria:** Pre-authorized conditional transition to isolated Phase 4 PoC (`P01`–`P09`) occurs upon formal `WP-03` independent `PASS` (without lifting `Phase 5 MVP` `HOLD`); if Round 8 also fails to `PASS`, stop cleanly as `BLOCKED` and report remaining blockers without exceeding 8 rounds.
