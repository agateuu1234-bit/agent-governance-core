# Agent Governance Core (AGC)

**An agent-agnostic governance, workflow resolution and skill distribution layer for single-agent and multi-agent systems.**

---

## Overview

Agent Governance Core (AGC) is an open-source research and engineering project exploring how to decouple **agent governance** (rules, workflows, domain skills, quality criteria, permission boundaries, and review gates) from specific **agent harnesses**, **model providers**, and **orchestrators**.

Modern single-agent and multi-agent setups frequently couple governance rules tightly to one CLI/IDE config directory or duplicate prompts and skills across tools. AGC investigates a lightweight, evidence-backed layer that enables single-agent and multi-agent systems to:

- Dynamically identify task domains, roles, risk levels, and execution stages.
- Select and compose applicable governance rules, domain workflows, skills, quality requirements, and review gates.
- Distribute effective configurations across heterogeneous agent harnesses without duplicating sources of truth or clobbering global setups.
- Verify runtime effectiveness, permission boundaries, and role isolation (fail-closed rather than prompt-only trust).
- Support dynamic in-session task switching, recursive multi-agent delegation with constraint inheritance, and pluggable domain workflows.

## Project Status & Methodology

- **Current Phase:** **Phase 3 — Architecture Synthesis & Adversarial Review Checkpoint (`WP-03`)** (on branch `phase3/architecture`; `6/6` L2 review rounds completed with `R6: REVISE` — awaiting user GO/NO-GO and review-closure authorization).
- **Methodology:** Research-driven development. Phases 0–3 cover baseline synthesis, prior-art landscape analysis, isolated native harness experiments (`E01`–`E08`), and architecture decision / independent review before any MVP commitment or formal implementation.
- **Evidence Standard:** Architectural claims are explicitly graded (`E0` unverified through `E4` end-to-end verified with representative fixtures). Hypotheses remain marked `UNVERIFIED` until backed by reproducible runtime experiments.

## Explicit Non-Goals (v1 / Current Scope)

AGC is **not**:

- A standalone multi-agent orchestrator or generic task scheduler.
- A GUI, desktop app, or drag-and-drop workflow editor.
- A skills marketplace, model gateway, or custom agent runtime.
- An enterprise IAM portal, cloud SaaS, or complex database-backed state machine.

## Repository Navigation

| Document | Purpose |
|---|---|
| [docs/CHARTER.md](docs/CHARTER.md) | Mission, non-goals, architectural hypotheses (`H1`–`H7`), target harnesses, experimental scenarios (`E01`–`E08`), and evidence rubric |
| [docs/REQUIREMENTS_BASELINE.md](docs/REQUIREMENTS_BASELINE.md) | Authoritative durable requirements, constraints, authorization boundaries, and expected deliverables |
| [docs/BASELINE_SYNTHESIS.md](docs/BASELINE_SYNTHESIS.md) | Synthesis of the existing governance baseline (`antigravity-review-routing`), sanitized prior research conclusions, and non-duplication map |
| [docs/PRIOR_ART_RESEARCH.md](docs/PRIOR_ART_RESEARCH.md) | `WP-01` prior-art & standards evaluation, reuse vs. build-gap analysis, community pain points, and license audit |
| [docs/HARNESS_CAPABILITY_MATRIX.md](docs/HARNESS_CAPABILITY_MATRIX.md) | `WP-02` `E3`/`E4`-verified capability matrix & limitations across `agy`, `omp`, and `codex` |
| [docs/EXPERIMENT_REPORT.md](docs/EXPERIMENT_REPORT.md) | Consolidated Phase 2 empirical report covering `P0` and `E01`–`E08`, hypothesis verdicts (`H1`–`H7`), and evidence links |
| [docs/ARCHITECTURE_DESIGN.md](docs/ARCHITECTURE_DESIGN.md) | Phase 3 Governance Scopes, Inheritance, Canonical `0.2.0` Package Schema, Skill Distribution & Security Model |
| [docs/ADR_AND_MVP_SCOPE.md](docs/ADR_AND_MVP_SCOPE.md) | Phase 3 Architecture Decision Record (`Option B`), License Recommendation (`Apache-2.0` vs `MIT`), & Bounded Phase 4/5 Scope |
| [docs/PHASE3_REVIEW_AND_CHECKPOINT.md](docs/PHASE3_REVIEW_AND_CHECKPOINT.md) | Phase 3 Independent Adversarial Review Audit Record & Deliverable #1–#12 Checkpoint Index |
| [experiments/README.md](experiments/README.md) | Reproduction guide, safety invariants, and index of test scripts, fixtures, and sanitized results |
| [ROADMAP.md](ROADMAP.md) | Research-driven roadmap (Phases 0–5) and structured work packages (`WP-00`–`WP-03`) |
| [PROJECT_STATUS.md](PROJECT_STATUS.md) | Recoverable project state, hypothesis/scenario trackers, budget status, and next actions |
| [DECISION_LOG.md](DECISION_LOG.md) | Recorded architectural and governance decisions with rationale and evidence tier |

## Target Harnesses

- **Phase 1 Primary:** Antigravity CLI (`agy`), Oh My Pi (`omp`), Codex CLI (`codex`).
- **Future Candidates:** Claude Code, OpenCode, Kimi Code.

## License

Permissive open-source licensing (**MIT** vs **Apache-2.0**) is under evaluation during Phase 1 prior-art and dependency compatibility review and will be finalized at the Phase 3 architecture decision checkpoint.
