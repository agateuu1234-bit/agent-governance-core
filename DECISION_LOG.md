# Decision Log — Agent Governance Core (AGC)

> Records material architectural, governance, licensing, and operational decisions with provenance, rationale, tradeoffs, and evidence tier.

---

## `D-001` — GitHub-First Branching & Non-Destructive PR Strategy
- **Date:** 2026-12-11
- **Status:** `ACCEPTED` (Governance Policy)
- **Evidence Tier:** `E2` (aligned with active `GEMINI.md` and `workflow-routing` V1.1.0)
- **Decision:** All work occurs on dedicated phase/task branches (starting with `phase0/init`), never directly on `main`. No formal development PRs are opened or merged without required independent review (`review-routing`) and explicit user authorization where gated.
- **Rationale:** Preserves auditability, clean rollback, and strict adherence to GitHub-first governance while keeping Phase 0–3 research branches cleanly separated from unapproved MVP integration.

## `D-002` — Public Repository Privacy & Scratch Isolation Policy
- **Date:** 2026-12-11
- **Status:** `ACCEPTED` (Security / Privacy Policy)
- **Evidence Tier:** `E2`
- **Decision:** `agateuu1234-bit/agent-governance-core` is public; therefore:
  1. Private baseline clones (including `agent-governance-studio-research`) and temporary test runs reside strictly outside the Git working tree (e.g., conversation scratch or isolated `/tmp` directories).
  2. Public documents summarize verified technical conclusions in original wording with provenance; no verbatim dumps of private repos, raw logs, local home paths, emails, billing/account IDs, hardware specs, or `RESOURCE_INVENTORY.md` contents enter the repository.
  3. An automated privacy/secret regex scan runs before every commit/push.
- **Rationale:** Prevents accidental exposure of private infrastructure or sensitive records in a public repository.

## `D-003` — Permissive Open-Source License Evaluation (`MIT` vs `Apache-2.0`)
- **Date:** 2026-12-11
- **Status:** `PROVISIONAL / UNDER EVALUATION`
- **Evidence Tier:** `E1`/`E2` (pending `WP-01` dependency audit)
- **Decision:** Defer adding a `LICENSE` file until `WP-01` completes compatibility checks across all candidate reusable components and dependencies, evaluating **MIT** vs **Apache-2.0** (noting prior baseline `rulesync` and `vercel-labs/skills` are MIT, `skill-canvas` is Apache-2.0, `cc-wf-studio` root is AGPL-3.0 [excluded], and `antigravity-review-routing` currently has no license file). Present final recommendation at the Phase 3 checkpoint (or escalate earlier if commercial/irreversible licensing decisions arise).
- **Rationale:** Avoids choosing a license prematurely before dependency compatibility and reuse boundaries are fully mapped.

## `D-004` — Prior Research Reuse & Non-Duplication Policy
- **Date:** 2026-12-11
- **Status:** `ACCEPTED`
- **Evidence Tier:** `E3`/`E4` (inherited from verified Governance Studio Research `f6703c6`)
- **Decision:** Reuse prior verified findings (`rulesync v46.0.0` project-sync round-trip & `--global` symlink-refusal `STDERR` behavior, `vercel-labs/skills v1.10.1` lockfile behavior, `skill-buddy` `install()` symlink-flattening defect, `T08` lack of semantic conflict checks in static tools, and Markdown+YAML+Git SSOT retention) without re-running identical GUI-canvas or static-sync experiments. Focus AGC Phase 1–2 experiments on the unverified runtime governance layers: dynamic scoping/routing (`E01`), central skill 5-state lifecycle (`E02`), cross-harness distribution (`E03`), concurrent role isolation (`E04`), recursive delegation (`E05`), pluggable domain discovery (`E06`), fail-closed constraints (`E07`), and drift/recovery (`E08`).
- **Rationale:** Eliminates redundant test effort while respecting that rejecting a custom GUI Governance Studio does not settle AGC's runtime resolution and isolation questions.

## `D-005` — Research-Driven Gating & Mandatory Phase 3 Checkpoint
- **Date:** 2026-12-11
- **Status:** `ACCEPTED` (Authorization Boundary)
- **Evidence Tier:** `E2`
- **Decision:** Keep the repository minimal and documentation-focused through Phase 0 (`WP-00`). Do not create application source trees, monorepos, CLI/adapter frameworks, schemas, or databases before `WP-01` (Prior Art) and `WP-02` (Native Harness Experiments `E01`–`E08`) provide `E3`/`E4` evidence, and stop at the Phase 3 Architecture Decision Checkpoint for independent review and user approval before any Phase 4 PoC or Phase 5 MVP build.
- **Rationale:** Enforces YAGNI/KISS, prevents premature abstraction, and allows research evidence to dictate whether AGC should be a pure skill/pattern, lightweight tool, extension of an existing project, or `NO-GO`.
