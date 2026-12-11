# Agent Governance Core (AGC) — Phase 3 Architecture Design (`0.3.0`)

> **Status:** Revised Phase 3 Design (`0.3.0` — Simplified Passive Governance Resolution Architecture)  
> **Supersedes Historical Draft:** Supersedes the over-engineered `0.2.0` draft (which required distributed CAS state commits, cross-process atomic root budget ledgers, and mandatory executable launch bindings for every dispatch). Historical [`experiments/scripts/verify_contract.py`](../experiments/scripts/verify_contract.py) remains marked strictly as a Phase 2 fixture probe, and [`experiments/scripts/verify_spec_vector_v03.py`](../experiments/scripts/verify_spec_vector_v03.py) / [`experiments/scripts/test_spec_vector_v03.py`](../experiments/scripts/test_spec_vector_v03.py) are **normative specification test probes** (not an implemented production `agc` CLI).
> **Core Principle:** *AGC should add governance capabilities to existing agents, not build another agent system above them.*  
> **Scope:** Deliverables #5 (`Governance Scope & Inheritance Model`), #6 (`Governance Package Design`), #7 (`Skill Distribution Strategy`), and #9 (`Security & Runtime Verification Model`).  
> **Empirical Grounding:** Grounded in `E3`/`E4` verified behavior across `agy 1.5.28`, `omp/19.1.1`, and `codex-cli 0.171.0` (`P0`, `E01`–`E08`; see [docs/EXPERIMENT_REPORT.md](EXPERIMENT_REPORT.md) and [docs/HARNESS_CAPABILITY_MATRIX.md](HARNESS_CAPABILITY_MATRIX.md)).

---

## 1. Product Positioning & Four-Way Responsibility Boundary

AGC is an **Agent Governance Resolution and Validation Layer** — a passive, deterministic CLI paired with a shared Integration Skill and canonical governance references. Users talk normally to `Antigravity`, `Codex`, `OMP`, or another compatible agent without manually picking workflows, invoking CLI commands, constructing governance packages, or launching a separate AGC app.

```mermaid
flowchart LR
    User["User (Normal Conversation)"] -->|"Task / Follow-up"| Agent["Existing Agent / LLM (Native MD Entry + Shared AGC Integration Skill)"]
    Agent -->|"Structured Task Proposal (JSON / stdin)"| CLI["Passive AGC CLI (Python >=3.11 Stdlib, Deterministic)"]
    Lib["Trusted Governance Library (Policies, Workflows, Roles, Skills, Metadata)"] -->|"Pinned Refs & Rules"| CLI
    CLI -->|"Resolved Configuration + Resource Refs + Diagnostics"| Agent
    Agent -->|"Reads Selected Workflows & Skills; Continues Same Session"| Exec["Execution in Existing Agent or External Orchestrator"]
    Env["Native Harness / OS Sandbox"] -->|"Enforces FS, Shell & Network Boundaries"| Exec
```

### Explicit 4-Way Ownership Boundary

| Component | Owned Responsibilities | Explicitly Excluded |
| :--- | :--- | :--- |
| **1. Existing Agent / LLM** | Understand natural-language intent; infer domain(s), scope, risk, role, and workflow/skill proposals; identify NL rule conflicts; plan, execute, verify, and decide delegation depth; re-route when scope changes | Never treats `agc resolve` success as an independent Review `PASS` |
| **2. Passive AGC CLI** (`Python >= 3.11` stdlib) | Read trusted library/metadata; discover approved workflows; match/validate structured task proposals; resolve required/optional skills, versions, dependencies, compatibility, and gates; check delegation bounds, drift, and pre-dispatch evidence freshness | **Zero** LLM calls, API keys, model subscriptions, background daemons, DBs, orchestrators, task schedulers, or subprocess agent launchers |
| **3. Existing Orchestrator / Coordinator** (`Antigravity`, `Orca`, `T3 Code`) | Task decomposition, worker selection, DAGs, subprocess spawning, lifecycle management, review scheduling, result aggregation, and review/gate status ownership | AGC never takes over dispatching or process lifecycles |
| **4. Native Harness / OS** | Filesystem read/write boundaries, Shell execution limits, network egress restrictions, process isolation | Markdown/JSON/CLI flags do **not** equal OS security enforcement |

**Strict Truthfulness Separation:** AGC distinguishes four non-equivalent states at every stage: **(1) Policy declaration** vs. **(2) Configuration validation** vs. **(3) Runtime enforcement** vs. **(4) Observed compliance**. Successfully resolving governance (`RESOLVED`) never implies runtime containment or independent review completion (`PASS`).

---

## 2. Minimal Four Logical Components & Passive CLI Design

AGC organizes into four minimal logical responsibilities without multi-service splits, SDK hierarchies, DBs, or plugin frameworks:

### A. Passive AGC CLI (`agc`)

- Implemented in pure Python `>=3.11` standard library (`0` third-party runtime packages).
- **Primary Unified Interface:** A single clean invocation pattern (candidate: `agc resolve --task <task.json>` or reading structured JSON from `stdin` — exact flags and minimal payload finalized in Phase 4 PoC) can combine workflow/skill resolution, constraint/delegation checks, drift inspection, and optional reference adapter formatting rather than forcing users through four mandatory commands.
- **Minimal Input/Output Rule:** Ordinary single-agent resolution NEVER requires `launch_binding`, `budget_ledger_ref`, CAS `state_revision`, or full repository snapshot trees.

### B. Shared AGC Integration Skill (Core Deliverable)

A single authoritative `SKILL.md` shared across compatible agents, governing:
1. **Trigger & Reuse Timing:** Invoke when a substantive task starts, domain/scope/role/risk materially shifts, config drifts/expires, or pre-delegation bounds need checking; **reuse** existing configuration during normal step-by-step progress or unchanged session continuation without noisy repeat calls.
2. **Discovery & Structured Input:** Read workflow/skill catalog metadata, form minimal structured task proposal (`work_class`, `domains`, `role`, `harness`, `task_scope`, optional `proposed_workflows`).
3. **Output Consumption & Loading:** Follow returned `applicable_workflows`, read pinned `resource_refs` via native file reads (`read`/`read_file` where auto-discovery is unsupported), honor `required_gates` and `inherited_constraints`.
4. **Delegation & Continuity:** Handle `resolved` vs `unresolved` vs `partially_resolved` child payloads; apply recovery checks without resetting review budgets; surface NL rule conflicts to the LLM while halting immediately on `BLOCKED` or missing mandatory capabilities.

### C. Trusted Governance Library

Logical source of truth holding/referencing policies, domain workflows, roles, quality criteria, review requirements, professional skills, and resource metadata (without forcing third-party source duplication into one repo). Strictly distinguishes three trust classes:
1. **Approved Governance Workflows:** Verified workflow packages inside trusted/configured library roots allowed to define stages and governance gates.
2. **Plain Professional Skills:** Task execution skills (`SKILL.md`); **cannot** weaken global floors, claim governance authority, or remove review gates merely via YAML `description` text.
3. **Unapproved Third-Party Resources:** Rejected or quarantined unless explicitly trusted/pinned by the caller.

### D. Minimal Native Harness Integration (`agy`, `omp`, `codex`)

One-time lightweight native entry files (`GEMINI.md`/rules for `agy`, `AGENTS.md` for `codex`, context/rules/prompt for `omp`) delegate routing mechanics to the Shared AGC Integration Skill. **Authoring in Phase 3/4 generates isolated test fixtures and usage templates ONLY — live global `~/.` files stay untouched.** `Claude Code`, `OpenCode`, and `Kimi Code` remain untested post-`v0.1` candidates.

---

## 3. Workflow Discovery & Three-Dimensional Task / Authority / Risk Separation

### 3.1 Separating Task Classification, Execution Authority, and Risk

Correcting the over-broad rule in historical `0.2.0` §2.2, AGC separates three orthogonal dimensions:

1. **Actual Task Classification (`work_class`, `domains[]`, `task_scope`):**
   - `development`: modifies or creates governed source code, build/CI configs, deployment logic, tests, or infrastructure code.
   - `non_development`: marketing copy, research reports, PDF/PPT generation, FFmpeg media transcoding, rendering from unmodified templates, image/audio conversion — **even when using `write`, `edit`, or `bash` tools**.
   - `mixed_work`: combines governed software development with non-development deliverables; **MUST unconditionally retain both applicable domain rules and full software engineering gates** (cannot be artificially split to evade dev gates).
   - **Open-ended & Provisional:** Domains remain open-ended (`Marketing`, `Video`, `Research`, `Ops`, `Documentation`, etc.); during early exploratory chat, tasks may remain `PROVISIONAL` (`provisional` / `unresolved` stage) until substantive work begins.
2. **Execution Authority (`execution_authority`):** Read-only vs. workspace-write vs. shell execution vs. path containment. **Having Write or Shell tools does NOT classify a task as software development**, and **enforcing software gates never substitutes for OS/harness permission controls**.
3. **Risk & Review Requirements (`risk_and_gates`):** Derived from policy + task scope + role + reversibility (`review-routing` tiers `L1`/`L2`/`L3`), independent of whether tools happen to include `bash`.

### 3.2 Pluggable Workflow Discovery & Non-Silent Default Fallback

- Domain workflows (`<domain>-workflow/SKILL.md` + minimal metadata declaring `applicability`, stages, required/optional skills, quality criteria, review gates, cross-domain rules) are added, updated, or removed **without editing AGC core Python code or unrelated workflows** (`E06`).
- **Default Workflow (`Understand -> Assess scope/risk -> Plan proportionately -> Execute -> Verify -> Independent review where required -> Deliver/preserve`):** Permitted **ONLY** for legitimately unmatched `non_development` tasks **or** an unmatched `non_development` **domain branch inside `mixed_work`** (`marketing` in §4.2 below) (`E06`). It MUST **never** replace or downgrade the software development branch of `development` or `mixed_work`.
- **Fail-Closed Routing on Contradictory or Ambiguous Code Scope (`Mission §15 #8`):**
  - If `work_class == "non_development"` conflicts with `task_scope.modifies_governed_code == true` (or `domains` includes `"development"`), AGC MUST fail closed (`RESOLUTION_BLOCKED` / `CONTRADICTORY_WORK_CLASS`).
  - If substantive work begins (`stage != "provisional"`) and `task_scope.modifies_governed_code` is missing, `null`, or `"unknown"`, AGC MUST **never** route to `default-workflow` alone — it MUST either fail closed (`BLOCKED_AMBIGUOUS_CODE_SCOPE`) or unconditionally apply the full `development-workflow` + `engineering-quality` + independent review baseline until code scope is resolved as non-code (`false`).
- **No Silent Fallback on Missing/Corrupted Required Assets:** If a recognized task requires a specific workflow, policy, or pinned skill that is missing or checksum-corrupted, AGC MUST fail closed (`BLOCKED`), never silently downgrading to `default-workflow`.
- **Unsupported Permission Boundary Reporting:** If a task requires forbidding specific writes/commands that the target harness cannot natively enforce (e.g., strict read-only shell ban on `codex -s read-only`, or OS filesystem containment on `omp` tool omission alone), AGC reports `unsupported` / `BLOCKED` pre-dispatch rather than misrepresenting post-run `git diff` as preventive enforcement.

---

## 4. Minimal Canonical `0.3.0` Resolution Contract & Standalone Verifier (Deliverable #6)

Authoritative library rules and contracts use strict UTF-8 JSON; Markdown `SKILL.md` remains human/agent guidance paired with optional pinned file SHA256 verification.

### 4.1 Canonical Serialization & Retained Digests

- **Canonical Bytes (`canon(obj)`):** Recursively apply Unicode NFC normalization (`nfc_normalize`) to all dict keys and string values (failing closed with `CANONICAL_KEY_COLLISION` if two keys collapse to the same NFC key), then serialize via `json.dumps(..., sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")`.
- **Three Retained Normative Digests (All Verifiable Without External Tooling):**
  1. `resource_refs[].content_sha256`: `"sha256:" + sha256(file_utf8_bytes)` for each resolved trusted workflow/skill file.
  2. `reused_evidence[].artifact_digest`: `sha256(canon(sorted([[rel_path, "sha256:" + sha256(content_utf8)], ...])))` over the exact sorted artifact manifest reviewed by that specific gate (see §6.2 for pre-dispatch freshness).
  3. `contract_digest`: `sha256(canon(response_with_contract_digest_empty_string))` — self-digest of the resolved governance output for drift detection.

### 4.2 Minimal `0.3.0` Resolution Schema (Conforming Request & Response Vector)

Every field below is verified by the standalone **normative specification test probe** [`experiments/scripts/verify_spec_vector_v03.py`](../experiments/scripts/verify_spec_vector_v03.py) (`python3 experiments/scripts/verify_spec_vector_v03.py` → `{"spec_vector_v03": "PASS"}`; probe only — not a production CLI). Optional fields (`parent_context`, `proposed_workflows`, `reused_evidence`, `gate_review_state`) default cleanly to `null` / `[]` for simple single-agent tasks. **Authority Source Rule:** Whenever present, `gate_review_state` represents **coordinator-owned authoritative state** loaded strictly from coordinator-trusted `Project State` / `--gate-state` — AGC MUST NEVER trust a delegated child payload asserting lower `rounds_used`, unverified extensions, or forged `PASS` statuses.

**Minimal `0.3.0` Request (`TEST_VECTOR_REQUEST`):**

```json
{
  "schema_version": "0.3.0",
  "task_id": "wp03-v03-vector-01",
  "work_class": "mixed_work",
  "domains": ["development", "marketing"],
  "role": "coordinator",
  "harness": "agy",
  "project_ref": "agateuu1234-bit/agent-governance-core",
  "task_scope": {
    "scope_id": "scope-landing-and-widget",
    "modifies_governed_code": true,
    "summary": "Write campaign copy and implement interactive landing-page widget"
  },
  "proposed_workflows": ["development-workflow", "default-workflow"],
  "required_constraints": {
    "require_software_baseline": true,
    "delegation_allowed": true,
    "max_delegation_depth": 1
  },
  "parent_context": null,
  "reused_evidence": [
    {
      "gate_id": "spec_review",
      "task_id": "wp03-v03-vector-01",
      "owner": "coordinator",
      "status": "PASS",
      "reviewed_artifact_scope": "docs/DESIGN_SPEC.md",
      "artifact_digest": "sha256:1a45234f2f14c411a607e8f4d6ee089c82cd05214406c079f02b7a74007928e9"
    }
  ],
  "gate_review_state": {
    "spec_review": {
      "task_id": "wp03-v03-vector-01",
      "owner": "coordinator",
      "rounds_used": 1,
      "soft_limit": 3,
      "hard_limit": 6,
      "in_flight": false,
      "user_extension_authorized": false,
      "status": "PASS",
      "reviewed_artifact_scope": "docs/DESIGN_SPEC.md",
      "artifact_digest": "sha256:1a45234f2f14c411a607e8f4d6ee089c82cd05214406c079f02b7a74007928e9"
    },
    "pre_pr_review": {
      "task_id": "wp03-v03-vector-01",
      "owner": "coordinator",
      "rounds_used": 0,
      "soft_limit": 3,
      "hard_limit": 6,
      "in_flight": false,
      "user_extension_authorized": false,
      "status": "PENDING"
    }
  }
}
```

**Conforming `0.3.0` Response (`TEST_VECTOR_RESPONSE`):**

```json
{
  "schema_version": "0.3.0",
  "resolution_status": "RESOLVED",
  "applicable_workflows": [
    {"id": "development-workflow", "origin": "trusted_library", "stage": "implementation"},
    {"id": "default-workflow", "origin": "trusted_library", "stage": "execution", "domain": "marketing"}
  ],
  "required_skills": ["verification-before-completion", "engineering-quality"],
  "optional_skills": [],
  "applicable_policies": ["global-safety-floor", "workflow-routing", "review-routing"],
  "quality_requirements": ["engineering-quality", "verification-before-completion"],
  "required_gates": [
    {"gate_id": "spec_review", "owner": "coordinator", "status": "PASS", "reused": true},
    {"gate_id": "pre_pr_review", "owner": "coordinator", "status": "PENDING", "reused": false}
  ],
  "resource_refs": [
    {
      "id": "development-workflow",
      "kind": "governance_workflow",
      "version": "1.0.0",
      "canonical_path": "workflows/development-workflow/SKILL.md",
      "content_sha256": "sha256:0bac156b675676251dff72b3b39cd712df7ab09826215fc6a356482de7778c41",
      "availability": "Available"
    },
    {
      "id": "default-workflow",
      "kind": "governance_workflow",
      "version": "1.0.0",
      "canonical_path": "workflows/default-workflow/SKILL.md",
      "content_sha256": "sha256:9dae38e13066dd141fbc9322ee39b54bf10d3b396948c7f7d24248ead77789a2",
      "availability": "Available"
    },
    {
      "id": "verification-before-completion",
      "kind": "skill",
      "version": "1.0.0",
      "canonical_path": "skills/verification-before-completion/SKILL.md",
      "content_sha256": "sha256:98ab3a06684281e54a720281053a28192591a4914924a6c5c12eaca9646939ef",
      "availability": "Available"
    },
    {
      "id": "engineering-quality",
      "kind": "skill",
      "version": "1.0.0",
      "canonical_path": "skills/engineering-quality/SKILL.md",
      "content_sha256": "sha256:bece1dfeedfc941b30b4546f98914c483823a8ec8756b831f6d4af67e484f02b",
      "availability": "Available"
    }
  ],
  "inherited_constraints": {
    "delegation_allowed": true,
    "remaining_delegation_depth": 1,
    "single_gate_owner_only": true,
    "never_reset_review_budget": true
  },
  "resolved_requirements": ["task_classification", "software_dev_baseline", "spec_review_reused"],
  "unresolved_requirements": [],
  "diagnostics": [
    {"code": "NON_CODE_DOMAIN_FALLBACK", "detail": "marketing uses default-workflow while development-workflow retains software gates"}
  ],
  "contract_digest": "sha256:f99ab87b582a1b3a11d85693978dea6cf2ff4cd8fd2b477ea7cf1275ead92af6"
}
```

---

## 5. Central Skill Distribution, Native Coexistence, Delegation & Continuity (Deliverable #7)

### 5.1 Zero-Copy Distribution Priority & Five-State Lifecycle

- **Resolution Priority:** (1) already-installed compatible version, (2) trusted central library path, (3) native external ref (`omp` `skill://` or `--add-dir`, `codex` `.agents/skills/` symlink + `--add-dir`), (4) native discovery, (5) verified symlink, (6) isolated workspace config projection only when required.
- **Zero-Mutation Rules:** Never overwrite live global `GEMINI.md` / `AGENTS.md` / `CLAUDE.md`, and never delete existing user skills to isolate a single task. Where a harness requires explicit `read_file` to ingest external paths (`agy` `--add-dir` in `E02`), document and support that exact behavior without claiming native symlink auto-discovery.
- **Strict 5-State Distinction:** `Stored` (exists in library) → `Available` (discoverable/readable) → `Assigned` (selected in `resolve` output) → `Loaded` (observed read in session) → `Applied` (evidenced in task outputs). Assigned != Loaded; Loaded != Followed; unassigned != inaccessible without OS/tool restriction.

### 5.2 Coexistence with Existing Native Rules & Conflict Tiers

AGC coexists with pre-existing global/project `AGENTS.md`, `GEMINI.md`, `CLAUDE.md`, and native agent profiles without assuming higher priority:
- **Category A (Mandatory Security / Authorization / Permission):** Never weakened; conflicting authority escalations fail closed (`BLOCKED`).
- **Category B (Workflow / Role / Stage / Delegation):** Reconciled with harness precedence & completed gate evidence to avoid redundant planning/reviews.
- **Category C (Compatible Preferences / Conventions):** Coexist freely unless contradictory.
- **Division of Labor:** AGC CLI detects structured constraint/version/scope/delegation conflicts deterministically; the calling LLM handles natural-language conflicts (no claims of universal deterministic Markdown semantic conflict detection).

### 5.3 Multi-Agent Delegation Modes (`Resolved` / `Unresolved` / `Partially Resolved`)

1. **Mode A — Resolved Delegation:** **Before dispatch/handoff**, the Parent Coordinator MUST invoke AGC (where needed) and **complete all applicable `§6.2` pre-dispatch evidence freshness checks** against actual workspace artifacts and trusted authoritative records. The Parent passes the validated package, workflow/stage, pinned refs, constraints, and verified prior evidence to the child. The child checks that the received configuration matches its actual execution environment (and may perform extra verification only when capable and warranted), **without re-invoking AGC for full task re-classification**. **Crucial Invariant:** Never grant shell/write permissions to a read-only `Independent Reviewer` merely so it can invoke `agc` CLI.
2. **Mode B — Unresolved Delegation:** Parent sets task goal, role/tool ceilings, budget bounds, and non-overridable floors, delegating workflow/skill selection to a tool-capable child running `agc resolve` with `parent_context` (fails closed if child lacks CLI invocation capability).
3. **Mode C — Partially Resolved Delegation:** **Before handoff**, the Parent Coordinator MUST complete `§6.2` pre-dispatch freshness validation for any already-resolved gates, then express the remainder concisely via `resolved_requirements[]` (e.g., parent-completed `spec_review` / `plan_review`) and `unresolved_requirements[]` (e.g., child domain skill choice). The child verifies environment fit (and may perform additional capable verification if needed), avoiding redundant re-classification or re-planning.
4. **Native Subagent & Task-Switch Isolation:** Never assume automatic inheritance of global/project rules, loaded skills, or CLI tools across native subagents — explicitly verify or pass required governance references in task context/profile. Conversely, on task switches, session recovery, or reviewer handoffs, clear/replace prior task authority and prior role permissions rather than carrying stale privileges across contexts (`P05`/`P06`).

### 5.4 Invocation Continuity & Honest Passive-CLI Limits

- For substantive/multi-step tasks, reuse existing `Project State` / `Work Package` / `Session Recovery` alongside `contract_digest` to restore valid governance across compaction or resumption without duplicating completed gates; trivial read-only tasks need no extra persistence files.
- **Honest Passive Disclosure:** Because AGC is a passive CLI (and `agy` `PreToolUse` hooks fail open per `E2`), if a calling LLM omits invoking AGC entirely without an external harness wrapper, AGC cannot intercept that omission automatically.

---

## 6. Simplified Review Budget, Evidence Freshness & Scope Exclusions (Deliverable #9)

### 6.1 Single-Owner Sequential Review Budgets & Pre-Dispatch Authorization (`review-routing`)

- **Model:** **Single authoritative Gate Owner per Review Gate, sequential review rounds, explicit ownership.** Multiple agents may work in parallel and genuinely distinct Review Gates keep **independent** 3/6/8 budgets, but **zero** support is claimed in `v0.1` for two coordinators concurrently mutating the same Gate's authoritative budget state.
- **Exact Budget Rules Preserved:** `3` soft limit / `6` auto hard limit / **at most one explicit user-authorized extension per gate up to `8` total**; **explicit stricter user or project limits take precedence** (`project_max_rounds`); **count each usable substantive review verdict (`PASS`, `CHANGES_REQUIRED`, `INSUFFICIENT`) strictly once**; failed/unusable invocations do not increment substantive rounds while retaining once-per-selection quota-pool attempt limits; ordinary agent work, research, shell commands, and CLI `--version` probes NEVER consume review rounds; NO budget reset across revisions, tiers, reviewers, models, harnesses, delegation, or session resumption.
- **Coordinator-Owned Pre-Dispatch Authorization Predicate (`can_dispatch_review_round`):** Before dispatching any independent review round for `gate_id`, the coordinator/AGC MUST verify against **authoritative coordinator-owned state** (`authoritative_gate_state[gate_id]`, loaded strictly from coordinator-trusted `Project State` / `--gate-state` and never from child-supplied overrides):
  1. **Trusted New-Gate & Complete Existing-State Requirement (`GATE_STATE_MISSING`, `UNTRUSTED_NEW_GATE_DECLARATION`, `GATE_STATE_INCOMPLETE`):** If `gate_id` already applies to the project/task and authoritative state is absent on delegation or recovery, fail closed (`GATE_STATE_MISSING`) — never re-initialize `rounds_used: 0`. First-time creation of a genuinely new gate requires explicit confirmation from **trusted task/project state** (`trusted_new_gate_authorized: true`), never child self-declaration (`UNTRUSTED_NEW_GATE_DECLARATION`). For existing gates, ALL required fields (`owner`, `rounds_used`, `soft_limit`, `hard_limit`, `in_flight`, `user_extension_authorized`) MUST be present with **strict exact Python/JSON types** (booleans strictly `bool`, counters strictly `int` rejecting `bool`/`float`/`str`, zero truthiness coercion — missing fields return `GATE_STATE_INCOMPLETE`, corrupt types/bounds return `INVALID_BUDGET_STATE`).
  2. **Single Owner & Non-Concurrency (`OWNER_CONFLICT_OR_UNSUPPORTED`, `REVIEW_IN_FLIGHT`):** Deny dispatch if `owner` is missing/blank, `concurrent_writers` is `True`, or `in_flight` is `True` (at most one round in flight per gate).
  3. **Authoritative Single-Extension Check (`UNVERIFIED_BUDGET_EXTENSION`, `EXTENSION_LIMIT_EXCEEDED`):** Default `hard_limit == 6`; at most one extension (`extensions_used <= 1`) up to `8` rounds is permitted, and any `hard_limit > 6` MUST have literal `user_extension_authorized is True` in authoritative state (never missing/string/truthy coercion).
  4. **Hard-Cap & Project-Limit Cutoff (`BLOCKED_AT_REVIEW_CAP`):** Deny dispatch whenever `rounds_used >= min(hard_limit, project_max_rounds)` (6 without verified extension, 8 max with verified extension, or lower if a stricter project/user limit applies).

### 6.2 Pre-Dispatch Per-Gate Artifact Freshness (`check_pre_dispatch_freshness`)

- Reused `reused_evidence[]` binds strictly to **that gate's policy-required artifact scope** (`reviewed_artifact_scope` + canonical `artifact_digest`), **NOT** caller self-assertions or a whole-repo snapshot across unrelated files.
- **Coordinator Pre-Handoff Timing:** `check_pre_dispatch_freshness` is completed **by the coordinator prior to Mode A/C handoff** (and at resolution/recovery) and is distinct from any optional child pre-execution environment check.
- **Fail-Closed Four-Part Pre-Dispatch Verification (Enforced at Resolution, Mode A/C Delegation, and Recovery):**
  1. **Trusted Authoritative Owner Record (`EVIDENCE_UNTRUSTED_GATE` / `EVIDENCE_NOT_PASS` / `EVIDENCE_OWNER_MISMATCH` / `EVIDENCE_TASK_MISMATCH`):** `gate_id` must match an authoritative `PASS` record in coordinator-owned `gate_review_state[gate_id]` (trusted `Project State` / `--gate-state`, never child-forged state) with non-empty `auth.owner` matching `owner`, and exact `task_id`.
  2. **Policy-Required Scope Match (`EVIDENCE_SCOPE_MISMATCH`):** Both `evidence_item.reviewed_artifact_scope` and `auth.reviewed_artifact_scope` MUST match the gate's policy-required scope (e.g., `docs/DESIGN_SPEC.md` for `spec_review`), preventing scope-shrunk or unrelated-file reuse.
  3. **Live Workspace Measurement (`EVIDENCE_UNREADABLE`):** `agc` (or trusted coordinator file reader — never trusting two equal caller-supplied strings alone) measures `measured_artifact_digest` directly from the workspace artifact(s) covering `reviewed_artifact_scope`. Missing or unreadable targets fail closed.
  4. **Digest Equality (`EVIDENCE_STALE`):** Reuse succeeds **only** when `measured_artifact_digest == reused_evidence[].artifact_digest == gate_review_state[gate_id].artifact_digest`:
     - Normal downstream code edits (`src/`) do **not** invalidate unrelated `spec_review` / `plan_review` evidence (`measured_artifact_digest` of `docs/DESIGN_SPEC.md` stays identical).
     - Any drift, tampering, or unapproved claim fails closed (`EVIDENCE_STALE`), requiring re-review of that gate.

### 6.3 Optional Adapter Config Reference & Explicit Unsupported `v0.1` Scope

- Any optional native launch config emitted by AGC MUST be labeled explicitly as one of **`reference_config`**, **`validated_config`**, or **`runtime_observed_evidence`**, omit credential env vars, and **explicitly disclaim TOCTOU / strong binary swap prevention** (unsupported in `v0.1`).
- **Explicitly Unsupported / Out of Scope in `v0.1`:**
  1. Multi-writer concurrent updates or distributed CAS state commits on one Review Gate (unsupported — report `UNSUPPORTED` rather than faking concurrency safety).
  2. Cross-process atomic budget reservation ledgers (`reserve`/`consume` transactions).
  3. Strong cryptographic/OS binary-to-process launch attestation (`resolved_binary_path` TOCTOU guard).
  4. Agent launchers, process monitors, LLM gateway calls inside AGC, or deterministic natural-language conflict solvers.
