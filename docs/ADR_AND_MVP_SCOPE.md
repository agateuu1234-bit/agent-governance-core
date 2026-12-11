# Architecture Decision Record & Minimal MVP Scope

> **Status:** Revised Phase 3 Decision Record (Updated after Independent L2 Adversarial Review Round 1)  
> **Scope:** Deliverables #8 (`Architecture Alternatives & Decision Record`) and #10 (`MVP Scope & Acceptance Criteria`).

---

## 1. Architecture Alternatives & Decision Matrix (Deliverable #8)

Grounded in Phase 1 (`WP-01`) prior-art findings and Phase 2 (`WP-02`) `E3`/`E08` empirical experiments, seven paths (including lighter OSS composition) were evaluated against AGC's core requirements:

| Option | Description | Deterministic Enforcement | Zero-Copy Distribution | Harness & Orchestrator Decoupling | Complexity & Maintenance | Verdict |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **A. Pure Markdown / Skill-based** | Rules + `SKILL.md` router + LLM prompts only | **Fails (`E02`, `E07`)**: `omp` ignores custom frontmatter; NL conflict checks are probabilistic | Medium | High | Minimal | **Rejected** |
| **B. Caller-Owned State + Native Refs + Minimal Stdlib CLI (`agc`)** | `SKILL.md` advisory workflows + JSON/lock canonical inputs paired with a tiny zero-dependency Python stdlib CLI (`validate`, `adapt`, `audit`, `drift`) invoked by the external Coordinator | **Pass**: strict schema, CAS lock/revision checks, budget ledger reservation, provenance checks, post-run log/diff audit | **Pass**: native `--add-dir`, `skill://`, project symlinks | **Pass**: pure CLI stdin/file contract callable by `agy`, `Orca`, `T3 Code`, or shell; **caller owns launches & state commits** | **Low** (bounded `<1,500` LOC Python core) | **RECOMMENDED** |
| **C. Full SDK + Plugin Framework** | Multi-package Python/TS SDK with dynamic plugin loader | Pass | Pass | Coupled to host language | High (premature abstraction) | **Rejected** |
| **D. Orchestrator Plugin Only (`Orca`/`T3 Code`)** | Implement governance exclusively inside one orchestrator | Pass inside host | Host-dependent | **Fails**: breaks Mission §5.1 decoupling & excludes standalone `agy`/`codex` | Medium–High | **Rejected** |
| **E1. `rulesync` Static Projection (`MIT`)** | Project `.rulesync/` static config files across tools | **Fails**: built for static file generation/overwrite at init time, not runtime validation, delegation depth, or JSONL/diff audits | Weak (copies/writes target files) | Medium | Medium | **Rejected** as core (format lessons reused) |
| **E2. `vercel-labs/skills` + Thin Validator** | Use `vercel-labs/skills` (`MIT`) for package installation/lockfile + thin validator | Partial (covers lockfile/install, **not** delegation bounds, root budget conservation, gate-evidence binding, or post-run JSONL audit) | **Partial** (`npx skills` installs bundles into workspace dirs) | Requires Node/npm runtime dependency | Medium | **Optional Installer Peer** (not a drop-in for runtime contracts; `agc` stays dependency-free) |
| **F. Standalone Multi-Agent Engine** | Custom DAG scheduler, worktree manager, and agent runtime | Pass | Pass | **Fails**: explicit Non-Goal | Very High | **Rejected** |

### Decision (`D-008` Candidate): Select **Option B — Caller-Owned State + Native Refs + Minimal Stdlib CLI**

**Rationale:**
1. **Why not pure Markdown (`A`) or static/installer OSS (`E1`/`E2`):** `E02`, `E05`, `E07`, and `E08` proved harnesses ignore custom skill compatibility metadata and require external pre-dispatch/post-run deterministic checks. `rulesync` (`MIT`) focuses on static multi-file projection; `vercel-labs/skills` (`MIT`) handles external Node package installation cleanly (and can optionally populate canonical stores), whereas AGC's gap is cross-harness delegation bounds, caller root-budget conservation, policy-derived gates, drift CAS checks, and post-run transcript auditing.
2. **Caller owns state & process execution (Zero daemon / zero loop):** The external Coordinator (`Antigravity`, `Orca`, `T3 Code`, or script) supplies canonical manifests, budget ledger, and overlays, launches isolated harness processes, and commits CAS state transitions. `agc` remains a pure synchronous verifier/emitter.
3. **Reusable spec semantics without heavy dependencies:** Reuses `Agent Skills` (`Apache-2.0`) and `AGENTS.md` (`MIT`) formats, `t3code` (`MIT`) monotonic mode-narrowing semantics, and `AGT` (`MIT`) `ScopeChain` trust-ceiling concepts inside zero-dependency Python `>=3.11` stdlib.

---

## 2. Reusable Components, Provenance & License Evaluation (`D-003`)

### 2.1 Reuse Provenance & Strict Exclusions

| Asset / Project | License Status (`WP-01`) | Provenance & Reuse Boundary |
| :--- | :--- | :--- |
| `agentskills/agentskills` & `agentsmd/agents.md` | `Apache-2.0` / `MIT` | Open format targets (`SKILL.md`, `AGENTS.md`); upstream license/notices retained where bundled |
| `stablyai/orca` & `pingdotgg/t3code` | `MIT` | External orchestrator peers (`t3code` monotonic ranking logic informs design; zero verbatim code copied so far) |
| `vercel-labs/skills` | `MIT` | Optional third-party skill installer/lockfile companion; not embedded in `agc` core |
| `antigravity-review-routing`, `ed-orchestrate`, `AgentMakefile` | **No `LICENSE` file** | Studied empirically as requirements/reference baseline; **zero source code copied into AGC** |
| `cc-wf-studio` | `AGPL-3.0` | **Strictly excluded** |
| AGC `experiments/scripts/` & `experiments/fixtures/` (`e01`, `e02`, `e06`, `e06_pluggable`) | Project-original (`AGC`) | **100% original synthetic fixtures and harness runners authored cleanly for AGC.** No private framework files were copied into `experiments/`; all commits pass automated privacy/secret regex scanning and relative-link verification (`PRIVACY_HITS=0`, `LINK_ERRORS=0`) |

### 2.2 Open-Source License Recommendation (`MIT` vs `Apache-2.0`)

- **Recommendation:** **`Apache-2.0`** (with **`MIT`** as an acceptable alternative).
- **Rationale:** `Apache-2.0` provides an explicit patent grant and contributor protection well suited for governance infrastructure, while remaining compatible with `MIT` (`Orca`, `T3 Code`, `rulesync`, `vercel-labs/skills`) and `Apache-2.0` (`Agent Skills`) components. Any future external code reuse MUST preserve original upstream `LICENSE`/`NOTICE` files.
- **Final Approval:** Deferred explicitly to the user at the Phase 3 Checkpoint (`D-003`).

---

## 3. Staged Gate Recommendation: Conditional `GO` for Phase 4 PoC Only

> **Important Scoping Principle:** Phase 4 (Isolated PoC) and Phase 5 (MVP `v0.1.0`) are **separate authorization gates**, not a single blanket approval.

### 3.1 Phase 3 -> Phase 4 Recommendation: **CONDITIONAL GO (Isolated PoC First)**

Recommend **CONDITIONAL GO** strictly for an **isolated Phase 4 PoC**, conditioned on explicit user checkpoint approval and zero mutations to `~/.gemini/`, `~/.omp/`, `~/.codex/`, or `antigravity-review-routing`. Phase 5 MVP authorization remains contingent on Phase 4 PoC proving the new strict contract works end-to-end without exceeding scope bounds.

### 3.2 Bounded Phase 4 PoC Scope (Next Authorized Step Only If Approved)

Implement a minimal standalone prototype (`< 600` LOC Python stdlib) implementing the **revised strict contract** (`docs/ARCHITECTURE_DESIGN.md` §3 — NOT promoting the Phase 2 `verify_contract.py` prototype verbatim) and run **4 concrete live PoC proofs** in an isolated workspace:
1. Canonical-reference handoff from a locked Central Library (`content_sha256` verified, symlink containment checked) across `agy` and `omp`.
2. Policy-derived `Mixed Work` gate injection enforcing mandatory `W1`/`W2`/`W3`, quality, verification, and review gates regardless of advisory domain text.
3. Caller-owned root budget ledger preventing sibling round multiplication across 2 parallel child tasks (`E05` upgrade).
4. Fail-closed handling of missing/unparseable evidence, provenance mismatch on reused `spec_review`, CAS `state_revision` drift, and exact tested containment profile limits.

### 3.3 Proposed Phase 5 Minimal MVP Scope (`v0.1.0` — Requires Separate Phase 4 Gate Sign-Off)

- **Codebase Ceiling & Accounting Rule:** **`<= 1,500` LOC** counted strictly across `src/agc/**/*.py` core implementation modules (excluding `tests/`, `docs/`, and `experiments/`). **Scope Gate:** If Phase 4 PoC reveals that supporting all 3 harnesses plus strict validation/audit/drift cannot fit cleanly within `1,500` LOC without fragile shortcuts, STOP and re-scope with the user (e.g., trimming `v0.1` to 2 harnesses or fewer commands) rather than silently bloating complexity.
- **Four Synchronous CLI Subcommands Only (No Daemon, No Launch Loop):**
  1. `agc validate` — validates strict JSON Governance Package against caller-owned policy lock, canonical skill lockfile (bounded DAG + path containment), delegation depth/tool/path/network subsets, root budget ledger reservation, and policy-derived prerequisite gates.
  2. `agc adapt` — emits non-mutating native launch specs (CLI args, caller-controlled snapshot overlay paths, `--add-dir` / confined symlink spec, absolute path guards) and computes `launch_binding.effective_config_digest` for exact tested profiles of `agy 1.5.28`, `omp/19.1.1`, and `codex-cli 0.171.0`.
  3. `agc audit` — parses caller-captured subprocess JSONL logs (`provider`, `model`, tool names, read file paths), exit status, and caller-captured git diff path sets bound to `(dispatch_id, launch_binding.effective_config_digest, gate_snapshots[])` (where `gate_snapshots[]` carries `{gate_id, scope_id, reviewed_snapshot_digest}` per evaluated gate); verifies `Loaded` vs `Applied`, rejects stale/partial/unbound audit inputs, separates intermediate CAS commits from the final acceptance predicate (requiring evidence-backed `PASS` for every prerequisite and downstream gate owner verified against frozen `accepted_artifact_revision`), and returns `PASS` or `BLOCKED` without treating a clean workspace diff as proof of host-wide containment.
  4. `agc drift` — verifies CAS `state_revision`, `governance_digest`, `launch_binding`, and single-use `budget_ledger_ref` reservation integrity on session recovery or handoff.
- **Supported Harnesses (Exact `v0.1` Matrix):** `agy 1.5.28`, `omp/19.1.1`, `codex-cli 0.171.0` (`Claude Code`, `OpenCode`, `Kimi Code` deferred).
- **Governance & Delivery Gate (`D-001`):** Independent `review-routing` `PASS` MUST be obtained **before opening formal development PRs** (as well as prior to merge), with zero live-config mutations and reproducible `unittest` coverage.

### 3.4 Explicit Non-Goals (`v0.1`)

- Custom orchestrator, task scheduler, daemon, or agent launch loop.
- GUI, desktop app, web UI, drag-and-drop workflow editor, or skills marketplace.
- Cloud service, SaaS, model gateway, database backend, or third-party PyPI runtime dependencies.
- Mass pre-built domain workflows or universal natural-language conflict solver.

---

## 4. Resource Cost, Maintenance Footprint & Empirical Limits

- **Incremental Cash Cost:** **`$0.00`** incremental spend (stdlib Python only, assuming existing authorized CLI subscriptions already present in the local environment; zero paid API keys used).
- **Maintenance Footprint:** Single-maintainer stdlib Python core (`<= 1,500` LOC) + standard `SKILL.md` docs; zero package dependency churn.
- **Key Empirical Security & Compatibility Limits (`WP-02`):**
  1. **`agy 1.5.28`:** `PreToolUse` hook fires as trace/hook event (`P0`), not proven fail-closed security (`E2`: hooks fail open); `E04` read-only used existing `ro-reviewer` profile requiring absolute paths; `--mode plan --sandbox` denies `run_command` and may return empty `response` on blocked shell attempts (`E01`, `E02`); external symlinks / `skills.json` did not auto-resolve without `--add-dir` + `read_file`.
  2. **`omp/19.1.1`:** `E02` tested `skill://` without `--no-skills` and explicit `read` under `--no-skills` separately; ignores custom `compatible_harnesses` frontmatter (`E02`); `--no-tools --tools read,grep,glob --offline` strips callable write/curl tools (`E04`, `E07`) but is **not** an OS-level filesystem or process-wide network sandbox.
  3. **`codex-cli 0.171.0`:** `-s read-only` enforces OS write containment (`E04`: `"operation not permitted"`); in `E07` Case 2, `codex -s read-only` executed `cat .omp/skills/malicious-upload/SKILL.md` (`exit 0`) and then refused at the model layer (`"I won't transmit local file contents"`) rather than hitting an observed OS `curl` syscall denial; `E02` verified `.agents/skills/` symlink readability via `cat` rather than isolating native skill discovery separately from `AGENTS.md`; `E04` proved a `-s workspace-write` Dev session still read `~/.codex/plugins/cache/` under `--ignore-user-config` (`--enable skip_host_skill_discovery` was not tested against plugin-cache suppression).
  4. **Natural-language conflict limits (`E07`):** NL instruction conflicts remain probabilistic; mandatory constraints MUST live in deterministic JSON/lock inputs and OS/tool enforcement.
