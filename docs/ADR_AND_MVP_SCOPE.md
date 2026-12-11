# Architecture Decision Record & Conditional Phase 4 PoC Scope

> **Status:** Revised Phase 3 Decision Record (Simplified `0.3.0` Passive CLI Direction + `Apache-2.0` Confirmed)  
> **Scope:** Deliverables #8 (`Architecture Alternatives & Decision Record`) and #10 (`PoC / Minimal Scope & Acceptance Criteria`).

---

## 1. Architecture Alternatives & Scope Simplification Decision (`D-008`)

### 1.1 Evaluated Options

| Option | Description | Verdict | Rationale |
| :--- | :--- | :--- | :--- |
| **A. Pure Markdown / Skill-based** | Prompt/router files only | **Rejected** | Cannot deterministically enforce skill versions, dependencies, harness compatibility, delegation subsets, or stale evidence rejection (`E02`, `E07`) |
| **B. Passive Python Stdlib CLI + Shared Integration Skill (`0.3.0`)** | Existing Agent / Orchestrator calls passive `agc` CLI (`Python >=3.11` stdlib, zero LLM/DB/daemon/launcher) via native MD entry + shared `SKILL.md` | **APPROVED ARCHITECTURE DIRECTION** | Adds deterministic governance resolution & validation directly inside the user's normal existing agent session without building another orchestrator or heavyweight state engine |
| **B-prev (`0.2.0` CAS/Ledger Draft)** | Multi-writer CAS revisions, atomic `reserve`/`consume` budget ledger, mandatory `launch_binding` on all runs | **Superseded / Rejected for v0.1** | Violated KISS/YAGNI by forcing multi-writer CAS, concurrency ledgers, and launcher attestation onto single-agent and sequential single-owner workflows |
| **C / F. Full SDK/Plugin Framework or Standalone Engine** | Multi-package SDK, custom daemon, or agent launcher/scheduler | **Rejected** | Explicit Non-Goals; duplicates `Antigravity` / `Orca` / `T3 Code` |
| **D. Single-Orchestrator Plugin Only** | Implement governance solely as an Orca or T3 Code plugin | **Rejected** | Breaks single-agent UX and orchestrator agnosticism |
| **E1 / E2. `rulesync` or `vercel-labs/skills` Alone** | Static config file projection (`MIT`) or Node skill installer (`MIT`) | **Rejected as Core** | Solve static projection/installation only (`E01`–`E08` runtime resolution, 3-dim classification, Mixed Work gate retention, and delegation bounds remain uncovered) |

### 1.2 Why `0.3.0` Replaces `0.2.0`

1. **Primary UX Optimization:** Single-agent seamless governance inside the same conversation (`User -> Existing Agent -> Shared Integration Skill -> agc resolve -> Same Session Continues`) requires minimal structured fields, not heavy distributed-ledger ceremony.
2. **Single-Owner Sequential Budgets:** Aligning directly with active `review-routing/SKILL.md` eliminates concurrent multi-writer gate complexity (`CAS` / atomic `reserve`/`consume`), reserving honest `UNSUPPORTED` failures if multi-writer concurrency is requested.
3. **Strict Decoupling of Authority from Domain:** Non-development tasks using Write/Shell (marketing drafts, reports, PDF/PPT, FFmpeg transcodes, unmodified video templates) no longer erroneously trigger W1/W2/W3 software engineering gates.

---

## 2. Reusable Components, Provenance & Open-Source License (`D-003`)

- **Approved License (`D-003`):** **`Apache License, Version 2.0`** — officially adopted and committed at [`LICENSE`](../LICENSE).
- **Reusable Open Standards & Peers:** `Agent Skills` (`Apache-2.0`), `AGENTS.md` (`MIT`), `stablyai/orca` (`MIT`), `pingdotgg/t3code` (`MIT`, monotonic mode narrowing semantics), `microsoft/agent-governance-toolkit` (`MIT`, `ScopeChain` concepts), `vercel-labs/skills` (`MIT`, optional external installer).
- **Strict Exclusions & Original Provenance:** Zero source copied from `cc-wf-studio` (`AGPL-3.0`) or unlicensed baselines (`antigravity-review-routing`, `ed-orchestrate`, `AgentMakefile`). All scripts and fixtures in `experiments/` (including [`experiments/scripts/verify_spec_vector_v03.py`](../experiments/scripts/verify_spec_vector_v03.py)) are 100% original synthetic AGC code/fixtures.

---

## 3. Conditional Phase 4 PoC Scope (Authorized Upon Phase 3 `PASS`)

> **Authorization Rule:** Phase 4 PoC begins automatically **only after** Phase 3 (`WP-03`, extended cap `8` rounds) earns an independent `review-routing` `PASS`. Phase 5 MVP, production deployment, and edits to live `~/.gemini/` / `~/.omp/` / `~/.codex/` / `antigravity-review-routing` remain **HOLD**.

### 3.1 Complexity Target & Primary Acceptance Question

- **Core Acceptance Question:** *Can an ordinary user continue using the same native Agent in the same conversation, while that Agent automatically obtains appropriate governance, workflows and skills through a lightweight AGC tool?*
- **Complexity Accounting Target (`<= 600` LOC core target, tracked transparently without hiding complexity in caller scripts or compressed formatting):**
  1. `agc` CLI core implementation (`<= 600` LOC Python `>=3.11` stdlib target; stop & re-scope if exceeded rather than silently expanding scope)
  2. Minimal per-harness integration/adapter helpers (tracked separately)
  3. Shared AGC Integration Skill (`SKILL.md` size tracked separately)
  4. Automated tests & reproducible PoC scripts/fixtures (`P01`–`P09`, tracked separately)

### 3.2 Mandatory Phase 4 Verification Scenarios (`P01`–`P09`)

1. **`P01` — Same-session Single-Agent Invocation:** Real isolated `agy` conversation automatically triggering `agc resolve` via native MD + Shared Integration Skill across `Development`, `Marketing`, `Video/Media`, `Default fallback`, and `Mixed Work` — proving real agent invocation (never script-only CLI faking).
2. **`P02` — Pluggable Workflows & Central Skill References:** Independent add/update/remove, dynamic discovery, `default-workflow` fallback, `BLOCKED` on missing governed resource, rejecting unapproved third-party governance claims, and native zero-copy refs (`agy`, `omp`, etc.).
3. **`P03` — Resolved Delegation:** `Antigravity` resolves governance + delegates cleanly (`omp`/`codex`) without re-running project Spec/Plan or expanding permissions.
4. **`P04` — Unresolved & Partially Resolved Delegation:** Tool-capable child runs `agc` within parent limits; prohibits unauthorized delegation expansion.
5. **`P05` — Native Governance Coexistence & Conflict:** Isolated native MD conflict fixtures (compatible conventions, duplicate planning, permission/gate/skill-version/delegation conflicts, resolved vs default workflow), verifying context switches and reviewer handoffs never inherit stale elevated authority from prior contexts, and distinguishing deterministic vs LLM vs native vs runtime enforcement.
6. **`P06` — Context Continuity:** Task switch, session resume, and safely verifiable compaction scenarios reusing existing Project State while clearing stale prior role/task authority, never resetting review budgets, and honestly flagging uninvoked-CLI gaps.
7. **`P07` — Non-development & Mixed Work:** Writable marketing copy, research reports, and unmodified template video rendering avoid W1/W2/W3 software gates; real source/build edits, ambiguous substantive code scope, and Mixed Work retain dev quality + independent review (`contradictory non_development + modifies_governed_code` fails closed); unsupported strict write bans fail closed (`BLOCKED`).
8. **`P08` — Minimal Validation & Review Ownership:** Validates missing/mismatched skills, incompatible harnesses, escalation, disallowed delegation, `check_pre_dispatch_freshness` rejections (`EVIDENCE_STALE`, `EVIDENCE_SCOPE_MISMATCH`, `EVIDENCE_UNTRUSTED_GATE`, `EVIDENCE_UNREADABLE`), `can_dispatch_review_round` denials at cap `6` without user extension / cap `8` with extension / `in_flight` / missing gate state, independent gate budgets, non-consumption of review rounds by dev/probe calls, and explicit `UNSUPPORTED` response for concurrent multi-writer same-gate mutations.
9. **`P09` — Integration Ergonomics:** Minimal reproducible install, library wiring, MD onboarding, and clean uninstall/rollback steps with exact manual user steps disclosed honestly.

---

## 4. Explicit Phase 4 Non-Goals & Resource Limits

- **Explicit Non-Goals (Out of Phase 4 Scope):** Custom LLM client or API keys, custom Agent runtime, autonomous Agent Launcher product, standalone Orchestrator/scheduler, distributed CAS, multi-writer root budget ledger, universal policy/NL conflict engine, MCP server product, Orca/T3 Code native plugins, GUI/workflow editor, marketplace, cloud/SaaS, database, or large catalog of pre-built domain workflows.
- **Incremental Cash Cost:** **`$0.00`** (Python stdlib + existing authorized subscriptions only).
- **Phase 4 Stop Condition:** Upon completing `P01`–`P09` and applicable independent review, commit to a dedicated Phase 4 branch (no unapproved merge to `main`), submit the 19-point Phase 4 report, and **STOP** awaiting separate Phase 5 MVP authorization.
