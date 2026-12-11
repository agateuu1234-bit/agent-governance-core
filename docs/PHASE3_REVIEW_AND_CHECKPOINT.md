# Phase 3 Consolidated Checkpoint & Independent Review Report (Deliverable #12)

> **Phase:** Phase 3 — Architecture Synthesis, Adversarial Review & Mandatory User Checkpoint (`WP-03`)  
> **Checkpoint Gate:** Per [`docs/REQUIREMENTS_BASELINE.md`](REQUIREMENTS_BASELINE.md#7-authorization-boundaries--mandatory-checkpoints), execution **STOPS** here upon Phase 3 completion to present all 11 consolidated checkpoint sections for explicit user GO/NO-GO approval before Phase 4/5 work.

---

## 1. GitHub Repository & Active Branches

- **Public Repository:** `agateuu1234-bit/agent-governance-core`
- **Branch Progression (Never committed directly to `main`; `0` open PRs):**
  - `main`: Initial bootstrap baseline
  - `phase0/init`: Phase 0 Charter, Requirements Baseline, Baseline Synthesis, Roadmap, Status, Decision Log (`DONE`)
  - `phase1/prior-art`: Phase 1 Prior Art & Technical Landscape Research across 11 projects/standards (`DONE`)
  - `phase2/experiments`: Phase 2 `P0` + `E01`–`E08` reproducible scripts, synthetic fixtures, sanitized JSON results, Capability Matrix (`E3`/`E4`), Experiment Report (`DONE`)
  - `phase3/architecture` *(active)*: Phase 3 Architecture Design (`0.2.0`), ADR & Bounded Scope, Independent Adversarial Review (`6/6` auto rounds exhausted -> `R6 REVISE`), Consolidated Checkpoint Report (`AWAITING USER CHECKPOINT`)

---

## 2. Core Research & Experimental Conclusions (`WP-01` & `WP-02`)

1. **No inspected OSS project solves AGC's runtime governance gap (`D-006`):** `rulesync` (`MIT`) solves static project file projection, `vercel-labs/skills` (`MIT`) solves bundle installation/lockfiles, `orca` / `t3code` (`MIT`) handle orchestrator runs/worktrees/turns, and `microsoft/agent-governance-toolkit` (`MIT`) handles hook/mesh guardrails — leaving dynamic per-task domain resolution, policy-derived software gates on Mixed Work, 5-state skill lifecycle verification, and cross-harness root budget / provenance inheritance unsolved.
2. **Pure Markdown governance cannot enforce fail-closed constraints (`E02`, `E05`, `E07`, `E08`):** `omp` natively ignored `compatible_harnesses: [codex]` frontmatter in `E02`, and natural-language rule conflict handling remained probabilistic (`E07`), proving a deterministic validator outside the LLM prompt is mandatory.
3. **Observational vs. Enforcement Boundaries Settled (`E04`, `E07`):** Prompt instructions and hooks (`agy` `PreToolUse` fires in `P0`, fails open in `E2`) are not security controls; filesystem write denial comes from OS sandboxes (`codex -s read-only`, `E04`) or stripped tool schemas (`omp --no-tools --tools read,grep,glob`, existing `agy ro-reviewer`), while ambient host reads (`codex` `-s workspace-write` reading `~/.codex/plugins/cache/`) remain uncontained without OS/container isolation.

---

## 3. Verified Core Mechanisms (`E3` / `E4`)

- **Dynamic single-session domain routing (`E01`):** One `agy` conversation switched `Development -> Marketing -> Default fallback -> Mixed Work` across 4 turns via `read_file` without modifying global `~/.gemini/` config (`339` live targets unchanged).
- **Zero-copy external skill distribution (`E02`, `E03`):** `omp` (`skill://` or `--no-skills --add-dir`), `codex` (`.agents/skills/` symlink + `--add-dir`), and `agy` (`--add-dir` + `read_file`) consumed external central skills without global duplication.
- **Cross-harness & parallel role isolation (`E03`, `E04`):** `agy` Coordinator + `omp` Developer + `codex`/`omp`/`agy` Reviewers ran in parallel on one repo; all three Reviewers blocked adversarial write targets.
- **Pluggable domain workflows (`E06`):** Adding, upgrading (`v1 -> v2`), and removing `video-workflow` left core router and `development-workflow` hashes intact, preserved Mixed Work software gates, and fell back to `default-workflow`.
- **Stateless session recovery & conflict/drift traps (`E05`, `E07`, `E08`):** Stateless `omp` sessions recovered pinned state cleanly; Phase 2 deterministic checks blocked missing/mismatched skills, incompatible harnesses, escalation, depth=0 delegation, budget reset, and SHA drift.

---

## 4. Remaining Open Questions (For Phase 4 / Post-Checkpoint Resolution)

1. **Canonical Normative Validator Implementation (`Phase 4 PoC`):** Phase 2 used a simplified probe (`verify_contract.py`); whether the strict `0.2.0` validator + `launch_binding` + root ledger + `agc audit`/`drift` + 3 harness adapters fits cleanly inside the `<= 1,500` LOC Python core ceiling must be proved in isolated Phase 4 PoC before Phase 5 MVP authorization.
2. **Codex Plugin-Cache Suppression (`--enable skip_host_skill_discovery` vs `CODEX_HOME`):** Whether `--enable skip_host_skill_discovery` suppresses `~/.codex/plugins/cache/` reads observed in `E04` (`-s workspace-write`) remains untested (`E3` gap).
3. **`agy` External Symlink Auto-Discovery Without Shell:** `agy --mode plan --sandbox` denied `run_command` and returned empty `response` when exploration needed `find/ls` (`E02`), leaving `--add-dir` + explicit path prompts as the proven pattern pending future `agy` releases.
4. **Deferred Phase 2+ Harnesses:** `Claude Code`, `OpenCode`, and `Kimi Code` adapters remain unvalidated and explicitly deferred past `v0.1`.

---

## 5. Recommended Architecture & Alternatives ([`docs/ADR_AND_MVP_SCOPE.md`](ADR_AND_MVP_SCOPE.md))

Evaluated **7 options**: `Option A` (Pure Markdown), **`Option B` (Caller-Owned State + Native Refs + Minimal Stdlib CLI `agc`)**, `Option C` (Full SDK/Plugin Framework), `Option D` (Orchestrator-Only Plugin), `Option E1` (`rulesync` Static Projection), `Option E2` (`vercel-labs/skills` + Thin Validator), and `Option F` (Standalone Engine).  
**Recommendation (`D-008` Candidate):** **`Option B`** — caller-owned canonical state, locks, immutable launch snapshots, and single-use root budget ledger paired with `SKILL.md` advisory workflows and 4 synchronous Python `>=3.11` stdlib commands (`validate`, `adapt`, `audit`, `drift`). Zero daemons, zero runtime packages, zero orchestrator duplication.

---

## 6. Reusable Projects & Licensing (`D-003`)

- **Directly Reusable Standards / Peers:** `Agent Skills` (`Apache-2.0`), `AGENTS.md` (`MIT`), `stablyai/orca` (`MIT`), `pingdotgg/t3code` (`MIT`, monotonic mode narrowing semantics), `microsoft/agent-governance-toolkit` (`MIT`, `ScopeChain` trust-ceiling semantics), `vercel-labs/skills` (`MIT`, optional external installer).
- **Strictly Excluded Source Code:** `cc-wf-studio` (`AGPL-3.0`); `antigravity-review-routing`, `ed-orchestrate`, `AgentMakefile` (no `LICENSE` file — zero source copied).
- **License Recommendation (`D-003`):** **`Apache-2.0`** (explicit patent grant, clean compatibility with both `MIT` and `Apache-2.0`), with `MIT` as acceptable alternative — deferred to **user confirmation at this checkpoint**.

---

## 7. Minimum Phase 4 PoC & Phase 5 MVP Scope (Staged Gates)

- **Gate 1 — Phase 4 Isolated PoC (`< 600` LOC stdlib Python):** Implements normative `0.2.0` contract (`ARCHITECTURE_DESIGN.md` §3) and runs 4 live isolated proofs (canonical reference handoff across `agy`/`omp`, unconditional `Mixed Work` gates, single-use root ledger blocking sibling round multiplication, and fail-closed `reviewed_snapshot_digest` + error handling).
- **Gate 2 — Phase 5 Minimal MVP (`v0.1.0`, separate post-PoC gate):** `<= 1,500` LOC across `src/agc/**/*.py` (excluding tests/docs; mandatory STOP/rescope trigger if exceeded), 4 CLI subcommands (`validate`, `adapt`, `audit`, `drift`), exact 3 tested harnesses (`agy 1.5.28`, `omp/19.1.1`, `codex-cli 0.171.0`), automated `unittest` suite, clear docs & rollback guide, and Pre-PR + Pre-Merge `review-routing` `PASS`.

---

## 8. GO / NO-GO Recommendation

- **CONDITIONAL GO — Isolated Phase 4 PoC ONLY, Strictly Subject To:**
  1. Closing the 5 residual precision findings from Independent Review Round 6 (`§11.1` below) via either user-extended Round 7 (`7/8` under `review-routing`) or L3 audit sign-off; AND
  2. Explicit user approval of Option B, license selection (`Apache-2.0` vs `MIT`), and the bounded Phase 4 PoC scope at this checkpoint.
- **HOLD Phase 5 MVP Authorization** as a separate downstream decision gated on Phase 4 PoC metrics and strict `<= 1,500` LOC budget verification.

---

## 9. Resource & Maintenance Cost

- **Incremental Cash Spend:** **`$0.00`** (zero external APIs, zero paid cloud infra; assumes existing authorized local CLI subscriptions).
- **Maintenance Burden:** Minimal single-maintainer footprint (`<= 1,500` LOC zero-dependency Python stdlib + standard `SKILL.md` docs).

---

## 10. Key Security & Compatibility Limitations

1. Prompt/Markdown instructions and `PreToolUse` CLI hooks (`agy`) are non-enforcement/fail-open layers; deterministic containment comes strictly from validator pre-checks, stripped tool profiles (`omp_ro_reviewer_v1`, `agy_ro_reviewer_v1`), or OS sandboxes (`codex_ro_sandbox_v1`, noting `-s read-only` still permits read-only shell commands inside sandbox).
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

> **Review Budget Gate (`6/6` Automatic Rounds Reached):** Per `review-routing` bounds, automatic coordinator review rounds stopped at `6/6` without forging `PASS` or launching an unauthorized Round 7. Closing these final 5 precision findings requires either an explicit user extension to `7/8` rounds (or L3 audit) during checkpoint approval before Phase 4 implementation begins.

### 11.2 Canonical 14-Item Mission §15 Audit Coverage ([`REQUIREMENTS_BASELINE.md` §5.1](REQUIREMENTS_BASELINE.md#51-mandatory-independent-adversarial-review-challenges-15))

| # | Mission §15 Challenge | Architecture Disposition |
| :--- | :--- | :--- |
| **1–2** | Harness capability fidelity & dynamic zero-copy distribution | Profile Capability Matrix (`ARCHITECTURE_DESIGN.md` §2.3, §4.2) + native `--add-dir` / `skill://` / confined symlinks |
| **3–4** | Assignment vs enforcement separation & single canonical source | 5-state audit vs 4 security dimensions (`§4.1`, `§5.1`); caller-owned lock outside child scope |
| **5–6** | Session isolation & constraint/budget non-escalation | Fresh-session rule (`§2.1`), `delegation.allowed` + `remaining_depth`, single-use atomic root ledger cap (`§2.3`) |
| **7–8** | Evidence reuse without stale acceptance & unconditional dev gates | `reviewed_snapshot_digest` checked at final CAS (`§2.3(5–6)`); authority-derived `code_scope_capable` unconditional baseline (`§2.2`) |
| **9–11** | No hidden engine, OSS reuse boundary & no premature bloat | Stateless 4-command CLI; 7-option ADR; single `0.2.0` spec + `<= 1,500` LOC ceiling with stop gate |
| **12–14** | Empirical fidelity, public release readiness & realistic GO/NO-GO | Non-normative `verify_contract.py` label; private refs redacted; original synthetic fixtures; staged Phase 4 PoC Conditional GO |

### 11.3 Public-Release Sanitization, Digest & Provenance Verification (Executed)

- **Source Provenance:** All code and fixtures under `experiments/scripts/` and `experiments/fixtures/` were authored synthetically for AGC (`0` files copied from `antigravity-review-routing`, `ed-orchestrate`, `AgentMakefile`, or `cc-wf-studio`).
- **Executed Pre-Round-6 Verification Telemetry (`Exit Code: 0`):**
  - Reproducible test-vector verification across all published `sources` manifests + canonical `pkg` JSON in [`docs/ARCHITECTURE_DESIGN.md`](ARCHITECTURE_DESIGN.md#32-normative-field-table--complete-reproducible-test-vector): `ALL_VECTOR_DIGESTS_VERIFIED: sha256:d20b611d38a16d58fa562a1a022510844fac37dfb9e5297d1b736893ac06444d`
  - Repository-wide regex privacy scan (all tracked/working non-`.git`/non-`__pycache__` files, excluding synthetic `git config` placeholder `agc-exp@example.invalid`): `PRIVACY_HITS: 0 []`
  - Repository-wide Markdown relative link verification: `LINK_ERRORS: 0 []`
  - Python compilation (`python3 -m py_compile experiments/scripts/*.py`): `Exit Code: 0`
  - Phase 2 probe self-test (`python3 experiments/scripts/verify_contract.py`): `{"verify_contract_self_test": "PASS"}` (`Exit Code: 0`)
