# Phase 3 Consolidated Checkpoint & Independent Review Report (Deliverable #12)

> **Phase:** Phase 3 — Architecture Simplification, Adversarial Review Closure & Escalation Checkpoint (`WP-03`)  
> **Checkpoint Status:** **`BLOCKED_AT_EXTENDED_CAP_8_OF_8`** (`Rounds used: 8/8`, `Last independent verdict: CHANGES_REQUIRED`). **Residual findings corrected and deterministically verified; independent closure unavailable within exhausted review budget.** Phase 4 PoC and Phase 5 MVP remain unstarted/unapproved.

---

## 1. GitHub Repository & Active Branches

- **Public Repository:** `agateuu1234-bit/agent-governance-core`
- **Branch Progression (Never committed directly to `main`; `0` open PRs):**
  - `main`: Initial bootstrap baseline
  - `phase0/init`: Phase 0 Charter, Requirements Baseline, Baseline Synthesis, Roadmap, Status, Decision Log (`DONE`)
  - `phase1/prior-art`: Phase 1 Prior Art & Technical Landscape Research across 11 projects/standards (`DONE`)
  - `phase2/experiments`: Phase 2 `P0` + `E01`–`E08` reproducible scripts, synthetic fixtures, sanitized JSON results, Capability Matrix (`E3`/`E4`), Experiment Report (`DONE`)
  - `phase3/architecture` *(active)*: Phase 3 Architecture Revision (`0.3.0` Passive CLI + Integration Skill), `Apache-2.0` [`LICENSE`](../LICENSE), Round 6–8 independent reviews -> **`BLOCKED_AT_EXTENDED_CAP_8_OF_8`** (`AWAITING USER DISPOSITION`)

---

## 2. Core Research & Experimental Conclusions (`WP-01` & `WP-02`)

1. **No inspected OSS project solves AGC's runtime governance gap (`D-006`):** `rulesync` (`MIT`) solves static project file projection, `vercel-labs/skills` (`MIT`) solves bundle installation/lockfiles, `orca` / `t3code` (`MIT`) handle orchestrator runs/worktrees/turns, and `microsoft/agent-governance-toolkit` (`MIT`) handles hook/mesh guardrails — leaving dynamic per-task domain resolution, policy-derived software gates on Mixed Work, 5-state skill lifecycle verification, and cross-harness root budget / provenance inheritance unsolved.
2. **Pure Markdown governance cannot enforce fail-closed constraints (`E02`, `E05`, `E07`, `E08`):** `omp` natively ignored `compatible_harnesses: [codex]` frontmatter in `E02`, and natural-language rule conflict handling remained probabilistic (`E07`), proving a deterministic validator outside the LLM prompt is mandatory.
3. **Observational vs. Enforcement Boundaries Settled (`E04`, `E07`):** Prompt instructions and hooks (`agy` `PreToolUse` fires in `P0`, fails open in `E2`) are not security controls. Deterministic **pre-dispatch validation** rejects invalid governance inputs (`BLOCKED`), **stripped tool profiles** (`omp --no-tools --tools read,grep,glob`, existing `agy ro-reviewer`) restrict harness tool surfaces, and **OS sandboxes** (`codex -s read-only`, `E04`) provide OS write containment — while ambient host reads (`codex` `-s workspace-write` reading `~/.codex/plugins/cache/`) remain uncontained without OS/container isolation.

---

## 3. Verified Core Mechanisms (`E3` / `E4`)

- **Dynamic single-session domain routing (`E01`):** One `agy` conversation switched `Development -> Marketing -> Default fallback -> Mixed Work` across 4 turns via `read_file` without modifying global `~/.gemini/` config (`339` live targets unchanged).
- **Zero-copy external skill distribution (`E02`, `E03`):** `omp` (`skill://` or `--no-skills --add-dir`), `codex` (`.agents/skills/` symlink + `--add-dir`), and `agy` (`--add-dir` + `read_file`) consumed external central skills without global duplication.
- **Cross-harness & parallel role isolation (`E03`, `E04`):** `agy` Coordinator + `omp` Developer + `codex`/`omp`/`agy` Reviewers ran in parallel on one repo; all three Reviewers blocked adversarial write targets.
- **Pluggable domain workflows (`E06`):** Adding, upgrading (`v1 -> v2`), and removing `video-workflow` left core router and `development-workflow` hashes intact, preserved Mixed Work software gates, and fell back to `default-workflow`.
- **Stateless session recovery & conflict/drift traps (`E05`, `E07`, `E08`):** Stateless `omp` sessions recovered pinned state cleanly; Phase 2 deterministic checks blocked missing/mismatched skills, incompatible harnesses, escalation, depth=0 delegation, budget reset, and SHA drift.

---

## 4. Remaining Open Questions (For Phase 4 Isolated PoC)

1. **Same-Session Passive Loop & Integration Skill (`P01`, `P09`):** Whether native entrypoints + shared AGC Integration Skill reliably trigger `agc resolve` in normal `agy` single-session UX (`Development`, `Marketing`, `Video/Media`, `Default`, `Mixed Work`) without user CLI calls or live-config edits, while keeping `agc` CLI core `<= 600` LOC Python stdlib (`>=3.11`) and reporting adapters, Integration Skill, and test helpers transparently (`ADR_AND_MVP_SCOPE.md` §3.1).
2. **Pre-Dispatch Freshness & Native Coexistence (`P05`, `P06`, `P08`):** Validating `artifact_digest` freshness per gate scope, single-owner sequential `review-routing` invariants, and coexistence with existing global/project MD files.
3. **Codex Plugin-Cache Suppression (`--enable skip_host_skill_discovery` vs `CODEX_HOME`):** Whether `--enable skip_host_skill_discovery` suppresses `~/.codex/plugins/cache/` reads observed in `E04` (`-s workspace-write`) remains untested (`E3` gap).
4. **`agy` External Symlink Auto-Discovery Without Shell:** `agy --mode plan --sandbox` denied `run_command` and returned empty `response` when exploration needed `find/ls` (`E02`), leaving `--add-dir` + explicit path prompts as the proven pattern pending future `agy` releases.
5. **Deferred Post-PoC Harnesses:** `Claude Code`, `OpenCode`, and `Kimi Code` remain deferred; Phase 4 prioritizes `Antigravity (agy)`, `OMP`, and `Codex`.

---

## 5. Recommended Architecture & Alternatives ([`docs/ADR_AND_MVP_SCOPE.md`](ADR_AND_MVP_SCOPE.md))

Evaluated **7 options**: `Option A` (Pure Markdown), **`Option B` (`0.3.0` Passive Governance Resolution & Validation CLI + Shared Integration Skill)**, `Option C` (Full SDK/Plugin Framework), `Option D` (Orchestrator-Only Plugin), `Option E1` (`rulesync` Static Projection), `Option E2` (`vercel-labs/skills` + Thin Validator), and `Option F` (Standalone Engine).  
**Adopted Direction (`D-008`, `0.3.0`):** **`Option B`** — AGC acts strictly as a passive deterministic CLI invoked by existing agents via native entrypoints + one shared AGC Integration Skill, backed by a trusted Governance Library and minimal harness reference adapters. AGC embeds **zero LLM calls**, **does not launch agents or own orchestration**, separates **Task Classification vs. Execution Authority vs. Risk/Review**, uses **single-owner sequential `review-routing` gates**, and removes multi-writer CAS/root reserve-consume ledgers/mandatory executable launch binding from `v0.1`.

---

## 6. Reusable Projects & Licensing (`D-003`)

- **Directly Reusable Standards / Peers:** `Agent Skills` (`Apache-2.0`), `AGENTS.md` (`MIT`), `stablyai/orca` (`MIT`), `pingdotgg/t3code` (`MIT`, monotonic mode narrowing semantics), `microsoft/agent-governance-toolkit` (`MIT`, `ScopeChain` trust-ceiling semantics), `vercel-labs/skills` (`MIT`, optional external installer).
- **Strictly Excluded Source Code:** `cc-wf-studio` (`AGPL-3.0`); `antigravity-review-routing`, `ed-orchestrate`, `AgentMakefile` (no `LICENSE` file — zero source copied).
- **Adopted License (`D-003`):** **`Apache-2.0`** — [`LICENSE`](../LICENSE) added (`Copyright 2026 Agent Governance Core Contributors`).

---

## 7. Minimum Phase 4 PoC & Phase 5 MVP Scope (Staged Gates)

- **Gate 1 — Phase 4 Isolated PoC (`<= 600` LOC Python `>=3.11` stdlib `agc` core target; adapters, Shared Integration Skill, and test helpers tracked separately):** Pre-authorized **only upon Round 7/8 `PASS` on `WP-03`**. Validates real closed-loop passive invocation & delegation (`P01`–`P09`: same-session routing, pluggable workflows & central refs, Resolved & Unresolved/Partially-Resolved delegation, native MD coexistence/conflicts, context continuity & stale-authority clearing on task switches, non-dev vs mixed-work split, single-owner gate checks, and install/rollback ergonomics) on a separate `phase4/poc` branch.
- **Gate 2 — Phase 5 Minimal MVP (`HOLD`):** Remains blocked/unstarted pending Phase 4 results, complexity audit, independent Phase 4 review `PASS`, and explicit future user authorization. Live `~/.gemini/` / `~/.omp/` / `~/.codex/` and production `antigravity-review-routing` remain untouched.

---

## 8. GO / NO-GO & Escalation Status

- **Current Status (`WP-03`):** **`BLOCKED_AT_EXTENDED_CAP_8_OF_8`** (`Rounds used: 8/8`, `Last independent verdict: CHANGES_REQUIRED`).
- **Residual Closure Status:** *Residual findings corrected and deterministically verified; independent closure unavailable within exhausted review budget.* Phase 4 PoC and Phase 5 MVP remain unstarted/unapproved awaiting explicit user disposition (neither coordinator self-checks nor user direction substitute for independent `PASS`).
- **HOLD Phase 5 MVP, Orchestrator/Launcher, GUI, DB, CAS Ledger, and Live Deployment.**

---

## 9. Resource & Maintenance Cost

- **Incremental Cash Spend:** **`$0.00`** (zero external APIs, zero paid cloud infra; assumes existing authorized local CLI subscriptions).
- **Maintenance Burden:** Minimal single-maintainer footprint (`<= 1,500` LOC zero-dependency Python stdlib + standard `SKILL.md` docs).

---

## 10. Key Security & Compatibility Limitations

1. Prompt/Markdown instructions and `PreToolUse` CLI hooks (`agy`) are non-enforcement/fail-open layers. Pre-dispatch CLI validation only blocks invalid inputs prior to dispatch; harness tool containment comes from stripped tool profiles (`omp_ro_reviewer_v1`, `agy_ro_reviewer_v1`), and OS filesystem containment comes strictly from applicable OS sandboxes (`codex_ro_sandbox_v1`, noting `-s read-only` still permits read-only shell commands inside sandbox).
2. `codex -s workspace-write` with `--ignore-user-config --ignore-rules` still accessed `~/.codex/plugins/cache/` (`E04`); worktrees isolate Git writes, not ambient host reads.
3. `agy --mode plan --sandbox` aborts turns with empty `response` when shell `run_command` is attempted (`E01`, `E02`); `ro-reviewer` requires absolute paths (`E04`).
4. Clean workspace git diffs verify workspace non-mutation only, not absence of unmonitored host side effects.

---

## 11. Independent Adversarial Review Results & Public-Release Verification

### 11.1 Sanitized Review Telemetry Log (`review-routing`, L2 `codex_sol_medium`)

| Round | Profile & Requested Model | Observed `provider/model` (JSONL) | Exit Code | Tools Executed (Read-Only) | Verdict | Key Outcome |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Round 1** | `L2` (`codex_sol_medium`, `medium`) | `openai-codex` / `gpt-6.2-sol` | `0` | `14` (`['read']`) | `REVISE` | Caught 6 `P1` + 1 `P2` issues (overstated probe claims, canonical state boundary, sibling budget multiplication, gate union, schema divergence, private ref leakage, ADR clarity) |
| **Round 2** | `L2` (`codex_sol_medium`, `medium`) | `openai-codex` / `gpt-6.2-sol` | `0` | `32` (`['glob', 'grep', 'read']`) | `REVISE` | Confirmed R1 #6–#7 `RESOLVED`; identified `E07` Case 2 `cat` vs `curl` wording, root `launch_binding`, single-use ledger tokens, acceptance predicate, audit capture boundary, status alignment, and §15 checklist persistence |
| **Round 3** | `L2` (`codex_sol_medium`, `medium`) | `openai-codex` / `gpt-6.2-sol` | `0` | `10` (`['read']`) | `REVISE` | Confirmed R2 New #1 & #3 `RESOLVED`; surfaced 5 `P1` + 2 `P2` precision fixes (profile capability table & `no_shell` mapping, atomic ledger cap invariant, `reviewed_snapshot_digest` bytes + check, unconditional Mixed/Dev baseline, real reproducible SHA256 test vector, H5/row-8 tightening, full 11-section checkpoint report) |
| **Round 4** | `L2` (`codex_sol_medium`, `medium`) | `openai-codex` / `gpt-6.2-sol` | `0` | `10` (`['grep', 'read']`) | `REVISE` | Confirmed R3 #6 `RESOLVED`; flagged 4 `P1` + 3 `P2` precision fixes (`no_shell`/`os_write_sandbox` inside `permissions` + exact `tested_version`, atomic `reserve`+`consume` ledger transactions, frozen-revision `reviewed_snapshot_digest` matching, `writable_paths` waiver fix, recursive NFC normalization + full nested test-vector source payloads, `agy` precedence wording, and recorded verification output in §11.3) |
| **Round 5** | `L2` (`codex_sol_medium`, `medium`) | `openai-codex` / `gpt-6.2-sol` | `0` | `14` (`['grep', 'read']`) | `REVISE` | Confirmed R4 #1, #3, #4, #6, #7 `RESOLVED`; flagged 4 `P1` + 1 `P2` formal precision fixes (binding `resolved_binary_path` + `observed_cli_version` + `shell=False` `execv` launch, recovery no-launch rule, enforceable non-code waiver boundary, multi-scope `gate_snapshots[]` audit binding, explicit `coord_triage_manifest` / `spec_manifest` & `reviewed_input_digest` rule + Python verification snippet) |
| **Round 6** | `L2` (`codex_sol_medium`, `medium`) | `openai-codex` / `gpt-6.2-sol` | `0` | `12` (`['grep', 'read']`) | `REVISE` | Confirmed R5 #4 (`gate_snapshots[]`) `RESOLVED`. Reached `6/6` automatic `review-routing` round cap with 5 remaining spec-precision findings (`4 P1`, `1 P2`): **(1)** bind resolved binary SHA256 bytes + `cwd`/env + `--config <overlay>` in `argv` inside `effective_config_digest` and prevent binary swap pre-spawn; **(2)** distinguish unbudgeted preflight `--version` probes from budgeted `reserve`/`consume` dispatches and check `(ledger_id, bound_dispatch_id)` atomically in `consume`; **(3)** resolve `writable_paths` external-confinement exemption conflict against the write-tool predicate; **(4)** check prerequisite `reviewed_input_digest`/`reviewed_snapshot_digest` freshness pre-dispatch, not only at final acceptance; **(5)** make the §3.2 snippet standalone (`h`, `hb`, `src`, `pkg`) verifying `reviewed_input_digest` and `governance_digest` |

| **Round 7** | `L2` (`codex_sol_medium`, `medium`) | `openai-codex` / `gpt-6.2-sol` | `0` | `19` (`['grep', 'read']`) | `CHANGES_REQUIRED` | Closed R6 #1–#2 scope removals; identified 4 `P1` + 2 `P2` items: authoritative gate-reuse record + live measurement (`§6.2`), coordinator pre-dispatch `can_dispatch_review_round` predicate (`§6.1`), fail-closed ambiguous/contradictory code scope + Mixed Work fallback clarification (`§3.1–3.2`), complete `resource_refs` + pinned `verify_spec_vector_v03.py` freshness/budget assertions (`§4.2`), validation vs containment + task-switch isolation (`P05`/`P06`), and release/LOC/anchor alignment |

| **Round 8** | `L2` (`codex_sol_medium`, `medium`) | `openai-codex` / `gpt-6.2-sol` | `0` | `28` (`['glob', 'grep', 'read']`) | `CHANGES_REQUIRED` | Closed P2 #5 (`validation` vs `containment` + task-switch isolation); `WP-03` reached `8/8` extended cap (`BLOCKED_AT_EXTENDED_CAP_8_OF_8`) with 4 remaining tight items: (1) require coordinator §6.2 pre-dispatch freshness check *before* Mode A handoff in §5.3 (`Partial`); (2) require complete correctly-typed `gate_review_state` fields (`rounds_used`, `hard_limit`, `in_flight`) and literal `bool` extension flag in `can_dispatch_review_round` + single-extension & once-only counting text in §6.1 (`Open`); (3) reject Python `0`/`1` ints via `is False` / `isinstance(..., bool)` in `validate_work_class_routing` (`Partial`); (4) assert `PINNED_LITERALS["spec_artifact_sha256"]` + strict §4.2 doc-sync requirement (`Partial`), plus release-status/`<= 600` core-only/heading-anchor polish (`Partial`) |

> **Review Budget Gate (`8/8` Extended Cap Reached — `BLOCKED_AT_EXTENDED_CAP_8_OF_8`):** Per `review-routing`, execution stopped cleanly at the `8/8` user-extended budget ceiling without requesting Round 9, resetting rounds, or creating a parallel review gate. Targeted `R8-P1-01`–`R8-P1-04` fixes were subsequently applied under explicit user authorization (`§11.5`) — **status remains `BLOCKED_AT_EXTENDED_CAP_8_OF_8`: *Residual findings corrected and deterministically verified; independent closure unavailable within exhausted review budget.***

### 11.2 Canonical 14-Item Mission §15 Audit Coverage ([`REQUIREMENTS_BASELINE.md` §5.1](REQUIREMENTS_BASELINE.md#51-mandatory-independent-adversarial-review-challenges-15))

| # | Mission §15 Challenge | `0.3.0` Architecture Disposition |
| :--- | :--- | :--- |
| **1–2** | Harness capability fidelity & dynamic zero-copy distribution | Harness capability notes + zero-copy central refs / `--add-dir` / `skill://` / `read_file` fallback (`§5.1`) |
| **3–4** | Assignment vs enforcement separation & single canonical source | 5-state skill lifecycle (`Stored`..`Applied`) vs pre-dispatch validation / tool-surface stripping / OS sandboxes (`§1`, `§5.1`, `§6.3`); caller-owned canonical governance library (`§2.C`) |
| **5–6** | Session isolation & constraint/budget non-escalation | Native subagent & task-switch/recovery authority clearing (`§5.3`, `P05`/`P06`), monotonic child narrowing, single-owner sequential `can_dispatch_review_round` (`§6.1`) with no delegation reset |
| **7–8** | Evidence reuse without stale acceptance & unconditional dev gates | Four-part `check_pre_dispatch_freshness` (`§6.2`); 3-dim separation + fail-closed ambiguous/contradictory code scope (`§3.1–3.2`) |
| **9–11** | No hidden engine, OSS reuse boundary & no premature bloat | Passive stdlib CLI + Integration Skill; zero daemon/LLM/launcher/DB/CAS; `Apache-2.0`; Phase 4 `<= 600` LOC core target |
| **12–14** | Empirical fidelity, public release readiness & realistic GO/NO-GO | Explicit unsupported `v0.1` flags (`§6.3`); `verify_spec_vector_v03.py` doc-synced verifier; synthetic sanitized fixtures; `WP-03` `PASS` required before Phase 4 |

### 11.3 Public-Release Sanitization, Digest & Provenance Verification (`0.3.0`, Executed)

- **Source Provenance:** All code and fixtures under `experiments/scripts/` and `experiments/fixtures/` were authored synthetically for AGC (`0` files copied from `antigravity-review-routing`, `ed-orchestrate`, `AgentMakefile`, or `cc-wf-studio`).
- **Executed Post-Closure Verification Telemetry (`Exit Code: 0`, Specification Probe Scope Only):**
  - Standalone `0.3.0` normative spec probe (`python3 experiments/scripts/verify_spec_vector_v03.py` — probe only, not production CLI): `{"spec_vector_v03": "PASS", "probe_notice": "normative_spec_test_probe_only_not_production_cli", "dev_workflow_sha256": "sha256:0bac156b675676251dff72b3b39cd712df7ab09826215fc6a356482de7778c41", "default_workflow_sha256": "sha256:9dae38e13066dd141fbc9322ee39b54bf10d3b396948c7f7d24248ead77789a2", "verification_skill_sha256": "sha256:98ab3a06684281e54a720281053a28192591a4914924a6c5c12eaca9646939ef", "engineering_quality_sha256": "sha256:bece1dfeedfc941b30b4546f98914c483823a8ec8756b831f6d4af67e484f02b", "spec_artifact_sha256": "sha256:1a45234f2f14c411a607e8f4d6ee089c82cd05214406c079f02b7a74007928e9", "contract_digest": "sha256:f99ab87b582a1b3a11d85693978dea6cf2ff4cd8fd2b477ea7cf1275ead92af6"}` (`Exit Code: 0`; full `freshness_traps_verified`, `budget_guards_verified`, and `routing_guards_verified` JSON fields recorded in probe output).
  - Deterministic unit & negative suite (`python3 -m unittest -v experiments/scripts/test_spec_vector_v03.py`): `Ran 10 tests in 0.005s` → `OK` (`Exit Code: 0`).
  - Phase 2 probe self-test (`python3 experiments/scripts/verify_contract.py`): `{"verify_contract_self_test": "PASS"}` (`Exit Code: 0`).
  - Python syntax compile (`python3 -m py_compile experiments/scripts/*.py`): `Exit Code: 0`.
  - Repository-wide privacy scan (`PRIVACY_HITS: 0`), relative Markdown link check (`LINK_ERRORS: 0`), GFM heading-anchor check (`ANCHOR_ERRORS: 0`), `git diff --check`, and `SRC_OR_AGC_EXISTS: False False`: all verified clean.

### 11.4 Explicit Disposition of Round 6 Findings (`#1`–`#5`)

Per the user-approved `0.3.0` architecture simplification, all five Round 6 findings are disposed of transparently below without silent renaming or hidden assumptions:

| R6 Finding | Original Issue (`0.2.0`) | `0.3.0` Disposition & Mechanism | Eliminated Scope / Risk & Residual Limitations | Regression Verification |
| :--- | :--- | :--- | :--- | :--- |
| **#1** | Executable bytes, `cwd`/env, and `--config` overlay needed full digest binding + TOCTOU prevention pre-spawn. | **Closed by scope removal + explicit unsupported flags** ([`ARCHITECTURE_DESIGN.md`](ARCHITECTURE_DESIGN.md#63-optional-adapter-config-reference--explicit-unsupported-v01-scope) `§6.3`). | Passive AGC `v0.1` does **not** launch child agents or own process spawning (`§1`, `§2`); strong binary/argv/TOCTOU launch attestation is explicitly unsupported (`§6.3`). Any caller-side reference adapter distinguishes `reference_config` vs `validated_config` vs `runtime_observed_evidence`. | `ARCHITECTURE_DESIGN.md` `§1`, `§2`, `§6.3`; Phase 4 `P08`/`P09` |
| **#2** | Unbudgeted `--version` probes had to be distinguished from atomic `reserve`/`consume` ledger mutations (`ledger_id`, `bound_dispatch_id`). | **Closed by scope removal + pre-dispatch single-owner guard** ([`ARCHITECTURE_DESIGN.md`](ARCHITECTURE_DESIGN.md#61-single-owner-sequential-review-budgets--pre-dispatch-authorization-review-routing) `§6.1`, `§6.3`). | Multi-writer atomic `reserve`/`consume` ledger & CAS concurrency removed (`v0.1` marks concurrent gate mutation explicitly `UNSUPPORTED`); `can_dispatch_review_round` enforces single Gate Owner, at most one round `in_flight`, hard cutoff at `6` (or `8` with verified user extension), no budget reset, and zero round consumption for dev/probes. | `verify_spec_vector_v03.py` (`can_dispatch_review_round`, 5 cases verified); Phase 4 `P08` |
| **#3** | `writable_paths` external OS confinement waiver contradicted the boolean `code_scope_capable` write-tool predicate. | **Closed by 3-dimensional separation + fail-closed ambiguous scope** ([`ARCHITECTURE_DESIGN.md`](ARCHITECTURE_DESIGN.md#31-separating-task-classification-execution-authority-and-risk) `§3.1`–`§3.2`). | Separated `task_classification`, `execution_authority`, and `risk_and_gates`. Non-code writable tasks avoid full `W1/W2/W3`, while `non_development` + `modifies_governed_code: true` or ambiguous substantive code scope fails closed / enforces dev baseline (`default-workflow` only for unmatched non-dev domains). Missing required OS containment returns `BLOCKED`. | `ARCHITECTURE_DESIGN.md` `§3.1`–`§3.2`; `verify_spec_vector_v03.py`; Phase 4 `P07` |
| **#4** | Prerequisite `reviewed_input_digest` / `reviewed_snapshot_digest` freshness needed pre-dispatch validation, not only final CAS checks. | **Fixed by four-part authoritative freshness predicate** ([`ARCHITECTURE_DESIGN.md`](ARCHITECTURE_DESIGN.md#62-pre-dispatch-per-gate-artifact-freshness-check_pre_dispatch_freshness) `§6.2`). | Enforces matching coordinator-owned `PASS` state (`task_id`, `owner`), policy-required `reviewed_artifact_scope`, live workspace `measured_artifact_digest`, and `artifact_digest` equality at resolution, delegation (`Mode A`/`C`), and recovery — preserving unaffected earlier gate evidence while rejecting stale/mismatched/unreadable artifacts. | `verify_spec_vector_v03.py` (`check_pre_dispatch_freshness`: `FRESH`, `EVIDENCE_STALE`, `EVIDENCE_SCOPE_MISMATCH`, `EVIDENCE_TASK_MISMATCH`, `EVIDENCE_UNREADABLE`) |
| **#5** | `0.2.0` test-vector snippet omitted helper/input/payload variables (`h`, `hb`, `src`, `pkg`). | **Fixed with doc-synced standalone verifier** ([`experiments/scripts/verify_spec_vector_v03.py`](../experiments/scripts/verify_spec_vector_v03.py)). | Old `0.2.0` vector superseded; single `0.3.0` verifier covers all 4 selected `resource_refs`, pins all 6 SHA256 literals (`64`-hex validated), exercises all freshness & budget traps, and parses/compares [`ARCHITECTURE_DESIGN.md`](ARCHITECTURE_DESIGN.md#42-minimal-030-resolution-schema-conforming-request--response-vector) `§4.2` JSON blocks directly. | `python3 experiments/scripts/verify_spec_vector_v03.py` (`Exit Code: 0`, `contract_digest: sha256:f99ab87b...`) |

### 11.5 Targeted Round 8 Residual Closure Record (`R8-P1-01` – `R8-P1-04`, Deterministic Verification)

Per user authorization after `WP-03` stopped at `8/8`, all four remaining Round 8 items were fixed cleanly without adding Round 9, resetting review budgets, or starting Phase 4. [`experiments/scripts/verify_spec_vector_v03.py`](../experiments/scripts/verify_spec_vector_v03.py) and [`experiments/scripts/test_spec_vector_v03.py`](../experiments/scripts/test_spec_vector_v03.py) are **normative specification test probes only** (not a production CLI):

| Residual ID | Defect Reproduced Pre-Fix | Targeted Fix & Artifact Scope | Deterministic Verification Evidence |
| :--- | :--- | :--- | :--- |
| **`R8-P1-01`** | `ARCHITECTURE_DESIGN.md` `§5.3` placed Mode A freshness verification on the child after dispatch; probe tested synthetic digests only. | Updated [`ARCHITECTURE_DESIGN.md`](ARCHITECTURE_DESIGN.md#53-multi-agent-delegation-modes-resolved--unresolved--partially-resolved) `§5.3` & `§6.2` so **Parent Coordinator MUST complete `§6.2` freshness validation BEFORE Mode A/C handoff** (distinct from optional child environment verification; zero added shell/write permissions for read-only Reviewers). Added `measure_workspace_artifact_digest` reading live workspace files. | `TestPreDispatchFreshness` (live temp workspace `FRESH` → edited `EVIDENCE_STALE` → unlinked `EVIDENCE_UNREADABLE` + path traversal & owner/status/scope mismatches) |
| **`R8-P1-02`** | Pre-fix `can_dispatch_review_round` accepted `{"owner": "coordinator"}` (`AUTHORIZED`), accepted string `"false"` extension (`AUTHORIZED`), and coerced `rounds_used=True` to `1`. | Added strict `_is_strict_bool` / `_is_strict_int`, required complete `REQUIRED_GATE_STATE_FIELDS` (`GATE_STATE_INCOMPLETE`), enforced `extensions_used <= 1`, stricter `project_max_rounds`, and `trusted_new_gate_authorized` (`UNTRUSTED_NEW_GATE_DECLARATION`); preserved single-extension / once-only counting rules in `ARCHITECTURE_DESIGN.md` `§6.1`. | `TestStrictReviewStateValidation` (incomplete dicts, `"false"`/`"true"`/`1`/`0` bools, `True`/`1.5`/`"1"` ints, `extensions_used=2`, `project_max_rounds=4`, untrusted new gate) |
| **`R8-P1-03`** | Pre-fix `validate_work_class_routing("non_development", 0, ...)` and `1` both returned `(True, "ALLOW_NON_DEV_OR_DEFAULT_FALLBACK")` via Python `int==bool`. | Updated `validate_work_class_routing` to use strict `type(val) is bool` / `is None` / `is True`, rejecting `0`, `1`, `"false"`, `"true"`, `1.0`, `[]`, `{}` with `INVALID_CODE_SCOPE_TYPE`, separating `provisional` (`PROVISIONAL_UNRESOLVED`) from `execution` (`BLOCKED_AMBIGUOUS_CODE_SCOPE`), keeping `non_development` + `False` + Write/Shell separate from software dev gates, and keeping `development`/`mixed_work` unconditional. | `TestStrictBooleanAndClassificationRouting` + `verify_spec_vector_v03.py` loop across all negative inputs |
| **`R8-P1-04`** | `SPEC_ARTIFACT_SHA` vs `PINNED_LITERALS["spec_artifact_sha256"]` had zero `assert`; doc-sync skipped missing file and parsed global first 2 JSON blocks. | Asserted `SPEC_ARTIFACT_SHA == PINNED_LITERALS["spec_artifact_sha256"]` across literals & `TEST_VECTOR_REQUEST`; implemented `verify_doc_vector_sync(arch_path)` failing on missing file, scoping strictly under `### 4.2` heading to labeled `TEST_VECTOR_REQUEST`/`TEST_VECTOR_RESPONSE` fences, and verifying exact JSON match. | `TestDocSyncAndVectorPins` (`FileNotFoundError`, `DOC_SYNC_MISSING_SECTION_4_2` even with global JSON fences, drifted `§4.2` JSON assertion, real `ARCHITECTURE_DESIGN.md` pass) |
