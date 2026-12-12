# Track D2 Implementation Plan — Minimal Universal Config Adapter (`WP-D2-01`)

- **Date:** 2026-12-12
- **Work Package:** `WP-D2-01` (`W2 — Standard`)
- **Branch:** `feat/wp-d2-config-adapter` (branched from post-D1 `main` @ `36fad2ed586cea15d6ec27fee443b226a0d3f6c6`)
- **Advisory Snapshot:** `.agc/tasks/wp-d2-config-adapter.json` (gitignored, not authorization or PASS)
- **Live System Constraint:** Zero edits to live `~/.gemini/config/GEMINI.md`, `~/.codex/AGENTS.md`, `~/.omp/agent/AGENTS.md`, `~/.codex/config.toml`, `~/.gemini/antigravity-cli/settings.json`, `review-models.yaml`, Superpowers, or installed `v0.4-36fad2e`; `$0.00` incremental cash; **Candidate PR only — no auto-merge**.

---

## 1. Product Goal & Explicit Non-Goals

- **Single Product Goal:** Enable **Antigravity (`agy`)** and **Codex CLI (`codex`)** to use the **same AGC governance assets and central skills library** with verifiable native configuration wiring, harness-aware re-verification, accurate Agent Diagnostics, and isolated **bidirectional handoff (`Antigravity -> Codex -> Antigravity`)**.
- **Explicit Non-Goals (Out of Scope for D2):**
  - Full Config Adapters for `OMP` or `Claude Code` (D3).
  - Full GUI Agent Manager or one-click Studio adapter switch UI (D3).
  - Trace Adapter / Governance Analytics (E2-MVP), AI Adapter / Workflow Studio (E1/E3), or Release Manager.
  - Bulk historical defect sweep (only `Agent Diagnostics` accuracy inside D2 scope).
  - Automatic edits to live global governance entries (`~/.gemini/config/GEMINI.md`, `~/.codex/AGENTS.md`).

---

## 2. Reuse-First Evaluation (`dyoshikawa/rulesync` vs. Built-In Thin Adapter)

Per the confirmed Architecture Clarification, Node.js (`v26.3.0` observed locally) is NOT rejected merely for being Node. We evaluate `dyoshikawa/rulesync` (`MIT`) against building a minimal built-in stdlib adapter across all 8 required criteria:

| Criterion | Wrapping `dyoshikawa/rulesync` | Thin Built-In `agc_core/config_adapter.py` |
|---|---|---|
| 1. Code Volume | Needs wrapper + Node installer/detection + custom post-checkers for AGC-specific rules (~250 LOC glue + external tool) | ~400 LOC single Python stdlib module reusing `agc_core.resolver` (`tomllib` + `difflib` + `hashlib`) |
| 2. Runtime & Install Cost | `rulesync` is **not** installed locally; requires user install (`npm install -g rulesync` / Homebrew) and Node runtime | Zero external binaries or package installs (`$0.00`, Python `>=3.11` stdlib already required by AGC) |
| 3. Maintenance Cost | Coupled to external v14+ CLI output/config schema (`.rulesync/` directory layout) | Self-contained, deterministic, unit-tested against exact `agc` contracts |
| 4. License & Privacy | MIT (compatible); local-first | Apache-2.0 matching `agent-governance-core`; zero external telemetry |
| 5. Compatibility | Generates `.rulesync/` canonical copies across targets (conflicts with AGC SSOT direct canonical paths, lacks `agy 1.5.29` symlink boundary check, lacks Codex `AGENTS.override.md` shadowing / `project_doc_max_bytes` checks, lacks `omp` diagnostics) | Tailored directly to `agy` (`GEMINI.md`, `.agents/rules/agc-entry.md`, `24 KiB` cap, symlink guard) and `codex` (`AGENTS.md`, `AGENTS.override.md` precedence, `CODEX_HOME`, `project_doc_max_bytes`, `32 KiB` default cap) |
| 6. Security Boundary | Overwrite-oriented `.rulesync/` SSOT unless carefully configured | Strict fail-closed first-takeover `--confirm`, diff preview, atomic backups, zero mutation of `config.toml`/`settings.json` |
| 7. Existing User Env | User has no `.rulesync/` dir; personal governance lives in external SSOT repo (`Prj_Review`) | Preserves user-owned SSOT files untouched; renders minimal pointer blocks (`<!-- AGC:BEGIN ... -->` ... `<!-- AGC:END -->`) |
| 8. Replaceability | Replacing `rulesync` later leaves `.rulesync/` scaffolding | Clean `detect/locate/render/preview/deploy/verify/restore` interface easily swapped if a richer adapter is needed later |

**Decision:** Borrow `rulesync`'s proven **delimited managed-block** and **drift-check** patterns in a clean, minimal `agc_core/config_adapter.py` (`0` new runtime deps) rather than wrapping `.rulesync/`.

---

## 3. Config Adapter Architecture (`agc_core/config_adapter.py` + CLI)

Expose deterministic operations for `SUPPORTED_ADAPTERS = {"antigravity", "codex"}` (via Python API and `agc adapter <cmd>` subcommands; `agc-wrapper.py` adds `"adapter"` to `_SUBCOMMANDS`):

1. **`detect(agent, *, home_dir=None, env=None, which_fn=None, version_fn=None, is_executable_fn=None)`:**
   - Locates binary (`agy` / `codex`), verifies it is an **existing executable regular file** (or allowed executable check) rather than trusting PATH alone, queries `<bin> --version`.
   - Inspects effective native config root (`~/.gemini/config` for Antigravity; `$CODEX_HOME` defaulting to `~/.codex` for Codex) and parses non-secret precedence settings from Codex `config.toml` via stdlib `tomllib` (`project_doc_max_bytes`, `project_doc_fallback_filenames`) — read-only, never leaking auth/tokens.
2. **`locate(agent, *, scope="project", project_dir=None, home_dir=None, env=None)`:**
   - Computes target instruction entry path, scope (`project` vs `global`), native precedence chain, size limits (`24 KiB` Antigravity rule cap, Codex `project_doc_max_bytes` defaulting to `32 KiB`), and native conflicts:
     - **Codex shadowing & cap check (`E1`-verified official precedence: `$CODEX_HOME/AGENTS.override.md` > `AGENTS.md`, and per-dir `AGENTS.override.md` > `AGENTS.md` > `project_doc_fallback_filenames`, `32 KiB` default cap):** Detects sibling `AGENTS.override.md` in the target directory (plus inherited ancestors), computes total effective doc bytes along ancestor directories, and reports actionable remediation hints in `conflicts[]` (e.g., inspect/merge or manually retire `AGENTS.override.md`; the adapter **never** deletes or overwrites `AGENTS.override.md`).
     - **Antigravity symlink/cap check:** Inspects whether `GEMINI.md` or `.agents/rules/agc-entry.md` is a symlink/broken symlink and checks `24 KiB` per-file size limit + canonical non-symlinked integration skill boundary observed on `agy 1.5.29`.
3. **`render(agent, *, scope="project", skill_path=None, cli_path=None, profile_id=None)`:**
   - Generates a compact, deterministic managed Markdown block bounded by `<!-- AGC:BEGIN adapter=<agent> scope=<scope> rev=v1 -->` ... `<!-- AGC:END -->`.
   - Maps adapter IDs to canonical AGC harness tokens (`HARNESS_TOKENS = {"antigravity": "agy", "codex": "codex"}`) so rendered entries point to canonical `SKILL.md` + `cli_path` (`discover` / `resolve` / `load --harness agy` or `load --harness codex`) without copying personal rules/skills (SSOT) or modifying permissions/Sandbox/models.
   - Emits `block_sha256`, `byte_size`, and explicit `unsupported_directives[]` when harness-specific features cannot map cleanly.
4. **`preview(agent, *, scope="project", project_dir=None, home_dir=None, env=None, skill_path=None, cli_path=None, profile_id=None)`:**
   - Reads existing target file (stripping optional UTF-8 BOM and normalizing CRLF cleanly for deterministic marker matching while failing closed with `MALFORMED_MANAGED_BLOCK` on nested/duplicate/unclosed AGC markers or symlink traversal).
   - Preserves **100%** of unmanaged user Markdown before/after any managed block.
   - Outputs `is_first_takeover`, `changed`, `before_sha256`, `after_sha256`, `block_sha256`, `projected_bytes`, `byte_limit`, `conflicts[]`, `unsupported_directives[]`, and `unified_diff`.
5. **`deploy(..., confirm=False, backup_dir=None)`:**
   - **Fail-closed confirmation:** Refuses write (`CONFIRMATION_REQUIRED`) unless `confirm=True`!
   - **Fail-closed conflict guard:** Refuses deploy if target has `MALFORMED_MANAGED_BLOCK` or `NATIVE_OVERRIDE_SHADOWS_ENTRY` (`AGENTS.override.md` shadows `AGENTS.md`, surfacing manual remediation guidance in `conflicts[]` rather than silently overwriting or deleting `AGENTS.override.md`).
   - Creates atomic timestamped backup under `<backup_dir>/<backup_id>/` (`meta.json` recording `target_path`, `existed`, `before_sha256`, `after_sha256`, `managed_block_sha256`, `agent`, `scope`) and writes target atomically via temp file + `os.replace`. Never touches `config.toml`, `settings.json`, `auth.json`, `hooks.json`, or `review-models.yaml`.
6. **`verify(agent, *, scope=None, project_dir=None, home_dir=None, env=None, lib_dir=None, manifest=None, verification_file=None, record=False, confirm=False, which_fn=None, version_fn=None, is_executable_fn=None)`:**
   - Defaults `scope` to `"project"` when `project_dir` is supplied and `"global"` otherwise.
   - Evaluates the honest 7-state diagnostic taxonomy (Section 5) without static `verified=True` claims.
   - **Explicit attestation writer (`record=True`, gated by `--confirm`):** Writes/updates an advisory attestation record ONLY in the dedicated `agent-verifications.json` store (`<project_dir>/.agc/agent-verifications.json` for `scope="project"`, or `<agc_home>/agent-verifications.json` / explicit `--verification-file` for `scope="global"`), **never** modifying `INSTALL_MANIFEST.json`. Refuses `--record` with `VERIFICATION_PREREQUISITES_UNMET` if the binary, wired entry, CLI, or integration skill is missing, drifted, or conflicted (`is_authorization_or_pass: false`).
7. **`restore(backup_id, *, backup_dir, force=False)`:**
   - Validates `backup_id` safely (rejecting `..` / path traversal), verifies `meta.json` + live target SHA-256 against `meta.json["after_sha256"]` (failing closed with `POST_DEPLOY_MODIFIED` if unmanaged post-deploy edits occurred unless `force=True` / `--force` is passed), then atomically restores `original.md` (when `existed=True`) or unlinks newly created entry file (when `existed=False`) cleanly without deleting unrelated user files.

*(Design delta vs. Track D0 §5.1 noted explicitly for traceability: D0 listed 6 operations and 5 verification states; D2 splits `preview` from `deploy` for explicit CLI UX and refines `verified` into `historically_verified` / `currently_verified` plus `drifted` so legacy/stale installations cannot falsely report current verification.)*

---

## 4. Harness-Change Re-Verification (`agc load --harness <HARNESS>`)

Update `agc_core/resolver.py::load_state(..., expected_harness: str | None = None)` and `agc_core/cli.py` (`load --harness`):
- Do **not** blindly reuse the prior harness's `LOADED` status when `expected_harness` is passed!
- Re-run `_check_harness_compat` ONLY over the resolved/saved skill names currently present in `skills` (`[name for name in (req_names + sel_names) if name in skills]` plus `recomputed` names, avoiding `KeyError` when a stale snapshot references an uncataloged skill), failing closed with `INCOMPATIBLE_HARNESS` exit `1` if any active/saved skill excludes the receiving harness.
- Emit additive observability keys in `LOADED`/`DRIFTED` output: `saved_harness`, `current_harness`, `harness_changed: (saved_harness != expected_harness)`, and `harness_compatibility_reverified: bool(expected_harness)`. Preserve full compatibility when `--harness` is omitted.

---

## 5. Accurate 7-State Agent Diagnostics (`agc_studio/diagnostics.py` + `app.js`)

Replace static `empirical_verified=True` and old 4-state helper with exact evidence-bound status distinctions across `antigravity`, `codex`, and `omp`:
- Booleans (no token collision with `status` values): `installed` (valid executable regular file), `entry_present` (entry file/symlink exists on disk), and existing `agc_wired` (valid AGC wiring present & not shadowed/malformed).
- Exhaustive `status` values:
  1. `not_installed`: CLI absent and no entry wiring.
  2. `detected`: CLI installed (`installed=True`), no AGC entry configured.
  3. `configured`: CLI installed + valid AGC entry wired (`agc_wired=True`), no empirical verification record.
  4. `currently_verified`: CLI installed + valid AGC entry + matching active verification record in `agent-verifications.json` whose `binary_version`, `entry_sha256`, `cli_path`, and `integration_skill_sha256` all match live state.
  5. `historically_verified`: Existing manifest (`native_skill_registrations` / `verified_agents`) or prior `agent-verifications.json` records historical verification, **but** lacks matching current version/SHA-256 attestation.
  6. `drifted`: Configured entry or verification record drifted (e.g., broken CLI/skill dependency, `AGENTS.override.md` shadowing `AGENTS.md`, `entry_sha256` mismatch against verification record, or byte limit exceeded).
  7. `incompatible_or_unknown`: Entry malformed (`MALFORMED_MANAGED_BLOCK`), broken symlink, non-executable binary, or unknown state.
- Update `agc_studio/static/app.js` `agentStatusTone` and `tests/test_studio.py` + `tests/test_config_adapter.py` to test all 7 states explicitly.

---

## 6. Personal Governance & Reviewer Portability

Document in `docs/PERSONAL_GOVERNANCE_PORTABILITY_D2.md` (zero edits to `Prj_Review` or `review-models.yaml`):
1. **Personal Governance Coupling Audit & Overlay Split:**
   - Inventory Antigravity-specific anchors in `GEMINI.md` (Hydrogen High/XHigh subagent tiers, `~/.local/share/agc/current` path), `workflow-routing` (`W1/W2/W3`, Superpowers stage matrix, `280K Auto Compact`, `OMP` reviewer notes), `review-routing` (`L1/L2/L3`, `agy` vs `omp` flags), `review-models.yaml` (`main_agent: Antigravity`, `antigravity_ultra` pool), and Superpowers physical location (`~/.gemini/config/plugins/superpowers/skills` vs Codex `~/.codex/skills/.system`).
   - Separate **Agent-neutral rules** (Think Before Coding, Simplicity First, Surgical Changes, Goal-Driven Execution, `W1/W2/W3`, Section 6 Durable State & Review Budgets) from **Harness-specific overlays** (Antigravity subagent tiering vs Codex workspace-write/read-only & `AGENTS.md` size cap; shared access to central Superpowers/gov skills via AGC canonical paths).
   - Provide exact proposed `Prj_Review` diffs clearly labeled **"Pending User Authorization — NOT Applied"**.
2. **Reviewer Model-Family Independence & Non-GPT / Gemini Reviewer Assessment:**
   - Add pure `filter_independent_reviewers(candidates, author_families)` helper in `agc_core/config_adapter.py` enforcing cumulative exclusion (`substantial_author_families` preserved across handoffs without resetting Review Budgets). *(Placement rationale: D2 adds one small pure helper inside `config_adapter.py` rather than introducing a new single-function module, keeping `agc_core` compact.)*
   - Confirm non-GPT Reviewer availability in `review-models.yaml`: `go_deepseek_v41_flash` (`deepseek`), `go_glm53` (`zhipu`, verified locally on `omp/19.1.1`), `kimi_*` (`moonshot`), and `agy_opus_55_high` (`anthropic`, when Antigravity is NOT a substantial author or checking Anthropic family independently). When Codex (`openai`) becomes primary author, ALL `codex_*` (`openai`) reviewers are excluded.
   - Assess native Gemini Reviewer feasibility (`agy --agent ro-reviewer -p ... --model gemini-4-neon-high --mode plan --sandbox --output-format stream-json`): viable conceptually at `L1`/`L2` via `antigravity_ultra` ONLY if `Antigravity (google)` was NOT a substantial author on the artifact (`author_families` check!) and only with read-only audit limits; **NOT added to `review-models.yaml`** and **zero paid probes run**.

---

## 7. Real Isolated Bidirectional Handoff Plan & Deliverables

In temporary workspace `/tmp/agc-d2-handoff/` and isolated candidate home `/tmp/agc-d2-handoff-home/` (never touching installed `~/.local/share/agc/current`, `~/.local/bin/agc`, or global entries; deleted after capturing redacted evidence in `docs/VERIFICATION_TRACK_D2.md`):

0. **Candidate CLI Isolation & Pre-Flight:**
   - Stage candidate `agc_core`, `agc_studio`, and `skills` under `/tmp/agc-d2-handoff-home/current`, link the live read-only central library + manifest `read_only_source_roots`, and expose a temporary candidate wrapper `/tmp/agc-d2-handoff-bin/agc` pinned to `AGC_HOME=/tmp/agc-d2-handoff-home` (installed `v0.4-36fad2e` wrapper is **never** invoked).
   - Pre-flight check: run `/tmp/agc-d2-handoff-bin/agc discover --harness codex` and `/tmp/agc-d2-handoff-bin/agc resolve --task-json '{"task_id":"preflight-codex","work_class":"development","domains":["software"],"harness":"codex"}'` over the shared central skills library to confirm no unexpected `compatible_harnesses` conflict blocks Codex before launching LLM runs.
1. Deploy project-scoped `.agents/rules/agc-entry.md` (`antigravity`) and `AGENTS.md` (`codex`) via candidate `agc_core.config_adapter` (`preview` + `deploy --confirm`) pointing to `/tmp/agc-d2-handoff-bin/agc` + canonical `SKILL.md`, then run `verify --record --confirm` into `/tmp/agc-d2-handoff/.agc/agent-verifications.json` confirming `currently_verified` without touching `INSTALL_MANIFEST.json`.
2. Run 4 isolated real CLI invocations (using narrow workspace-scoped flags — `codex exec -s read-only` / `-s workspace-write`, `agy -p` scoped to `/tmp/agc-d2-handoff` — `$0.00` existing subscriptions):
   - **(0) Simple Q&A control (`codex exec -s read-only`)**: verify trivial arithmetic skips AGC/workflow.
   - **(1) Antigravity Phase 1 (`agy -p --mode auto --output-format stream-json`)**: resolve real central governance via candidate `agc`, read workflow/skills, initialize `PROJECT_STATUS.md` (`author_families: [google]`, `Review Budget: 0 / 3 / 6`), save `.agc/tasks/calc-divide.json`.
   - **(2) Codex Handoff (`codex exec -s workspace-write --json`)**: zero governance explanation in prompt; Codex reads `AGENTS.md` -> runs `/tmp/agc-d2-handoff-bin/agc load --harness codex` -> implements `divide(a, b)` & tests in `calc.py` / `test_calc.py` -> runs `unittest` -> appends `openai` to `author_families` preserving `0 / 3 / 6` budget.
   - **(3) Antigravity Return Handoff (`agy -p --mode auto --output-format stream-json`)**: Antigravity reads `.agents/rules/agc-entry.md` -> runs `/tmp/agc-d2-handoff-bin/agc load --harness agy` -> re-runs `unittest` -> reports eligible non-author Reviewers excluding `{google, openai}` while keeping `0 / 3 / 6` budget.
3. Run `adapter restore` on both `.agents/rules/agc-entry.md` and `AGENTS.md`, verify clean restoration, delete `/tmp/agc-d2-handoff`, `/tmp/agc-d2-handoff-home`, `/tmp/agc-d2-handoff-bin`, and raw JSONL captures.
4. Run full `unittest`, `D2-PREPR` (`L2`), sync `PROJECT_STATUS.md` / `DECISION_LOG.md` / `ROADMAP.md`, open **Candidate PR** (no merge, no live deploy), and hand back via `enter_plan_mode`.
