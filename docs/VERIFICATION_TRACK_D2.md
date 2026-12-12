# Track D2 Verification Evidence (`WP-D2-01`)

- **Date:** 2026-12-12
- **Branch:** `feat/wp-d2-config-adapter`
- **Scope Guardrails Preserved:**
  - Live runtime `~/.local/share/agc/releases/v0.4-36fad2e` and `~/.local/bin/agc`: **untouched**.
  - Global native configs (`~/.gemini/config/GEMINI.md`, `~/.codex/AGENTS.md`, `~/.omp/agent/AGENTS.md`, `~/.codex/config.toml`, `~/.gemini/antigravity-cli/settings.json`): **untouched**.
  - External governance repo & `review-models.yaml`: **untouched**.
  - Incremental cash cost: **`$0.00`** (uses existing `agy` and `codex` subscriptions; note that `$0.00` incremental cash still consumes existing subscription quota/rate headroom, and this isolated project experiment is neither a production global governance migration nor a live multi-model independent Review invocation).

---

## 1. Automated Verification Summary

- `python3 -m compileall -q agc_core agc_studio tests examples/integrations/agc-wrapper.py`: **exit 0**.
- Core isolation check (`rg -l agc_studio agc_core/`): **0 matches** (`agc_core` has zero UI/Studio coupling).
- Full automated unit & acceptance suite (`python3 -m unittest discover -s tests -v`): **46/46 tests PASS** (`0` failures, `0` errors, `0` skipped), covering:
  - `test_config_adapter.py`: `detect`, `locate`, `render` (profile-neutral defaults + executed `legacy_v1`, `v2` custom classification, and `skills_only` commands with spaces in paths), `preview`, `deploy`, `verify`, `restore`, BOM/CRLF & unmanaged prose preservation, `MALFORMED_MANAGED_BLOCK`, `FOREIGN_ADAPTER_BLOCK`, `CODEX_HOME` + `config.toml` + `AGENTS.override.md` shadowing (`NATIVE_OVERRIDE_SHADOWS_ENTRY`), Antigravity `24 KiB` cap & symlink guard, `--confirm` / `--force` / `VERIFICATION_PREREQUISITES_UNMET` / `EVIDENCE_REF_REQUIRED` / `POST_DEPLOY_MODIFIED` / `PATH_TRAVERSAL_BLOCKED`, `load --harness` pass/block/ghost-skill safety, cumulative `filter_independent_reviewers`, all 8 diagnostic states (`not_installed`, `detected`, `configured`, `wiring_verified`, `currently_verified`, `historically_verified`, `drifted`, `incompatible_or_unknown`), CLI `adapter` & `resolve --harness`.
  - `test_studio.py`: Studio HTTP API & CSRF tests plus updated 8-state diagnostics (`not_installed`, `detected`, `configured`, `wiring_verified`, `currently_verified`, `historically_verified`, `drifted`, `incompatible_or_unknown`).
  - `test_wrapper.py`: `adapter` subcommand passthrough with isolated `AGC_HOME`.
  - All existing `D1` governance-neutral (`9`), resolver (`7`), skills manager (`8`), and install preview (`1`) tests.

---

## 2. Isolated Config Adapter & Pre-Flight Setup

Staged candidate `agc_core`, `agc_studio`, `skills`, and `examples/integrations/agc-wrapper.py` into temporary isolated directories (`/tmp/agc-d2-handoff-home/` + `/tmp/agc-d2-handoff-bin/agc` + `/tmp/agc-d2-handoff/`), backed by a read-only copy of the central library and `INSTALL_MANIFEST.json`.

### 2.1 Codex Pre-Flight Over Central Skills Library
- `/tmp/agc-d2-handoff-bin/agc discover --harness codex`: exit `0`, **`DISCOVERED`**, `total_available: 24`.
- `/tmp/agc-d2-handoff-bin/agc resolve --task-json '{"task_id":"preflight-codex","work_class":"development","domains":["software"],"harness":"codex"}'`: exit `0`, **`RESOLVED`**, confirming all required workflows & skills load compatibly for `codex`.

### 2.2 Project-Scoped Adapter Diffs (`preview` -> `deploy --confirm` -> `verify --record --confirm`)

1. **Antigravity Project Rule (`.agents/rules/agc-entry.md`, updated closure profile-neutral format <= `24,576` byte limit):**

```diff
--- /dev/null
+++ b/agc-entry.md
@@ -0,0 +1,16 @@
+<!-- AGC:BEGIN adapter=antigravity scope=project rev=v1 -->
+## Agent Governance Core (AGC)
+
+- **Harness:** `agy` (`antigravity`)
+- **Shared Integration Skill (Read-Only SSOT):** `/tmp/agc-d2-handoff-home/current/skills/agc-integration/SKILL.md`
+- **AGC CLI:** `/tmp/agc-d2-handoff-bin/agc`
+
+For substantive tasks, scope/domain shifts, or recovery after context loss:
+1. Read `/tmp/agc-d2-handoff-home/current/skills/agc-integration/SKILL.md` first and follow its task-input, on-demand discovery, proportionate `--save`, and recovery rules (preserve SSOT; never duplicate governance rules here).
+2. Invoke `/tmp/agc-d2-handoff-bin/agc` with `--harness agy` as directed by the Integration Skill:
+   - Resolve: `/tmp/agc-d2-handoff-bin/agc resolve --harness agy --task-json '<task-json-per-active-profile>'`
+   - Discover (on demand): `/tmp/agc-d2-handoff-bin/agc discover --harness agy`
+   - Recover / handoff: `/tmp/agc-d2-handoff-bin/agc load --state <snapshot> --harness agy`
+3. Follow the resolved Profile, Workflow, Skills, and required Policy Docs directly from their canonical paths.
+4. Simple Q&A / trivial micro-tasks do not require workflow invocation. Advisory AGC outputs are never authorization or Review PASS; native sandbox/permission settings remain unchanged.
+<!-- AGC:END -->
```

2. **Codex Project Instruction Entry (`AGENTS.md`, updated closure profile-neutral format <= `32,768` byte limit):**

```diff
--- /dev/null
+++ b/AGENTS.md
@@ -0,0 +1,16 @@
+<!-- AGC:BEGIN adapter=codex scope=project rev=v1 -->
+## Agent Governance Core (AGC)
+
+- **Harness:** `codex` (`codex`)
+- **Shared Integration Skill (Read-Only SSOT):** `/tmp/agc-d2-handoff-home/current/skills/agc-integration/SKILL.md`
+- **AGC CLI:** `/tmp/agc-d2-handoff-bin/agc`
+
+For substantive tasks, scope/domain shifts, or recovery after context loss:
+1. Read `/tmp/agc-d2-handoff-home/current/skills/agc-integration/SKILL.md` first and follow its task-input, on-demand discovery, proportionate `--save`, and recovery rules (preserve SSOT; never duplicate governance rules here).
+2. Invoke `/tmp/agc-d2-handoff-bin/agc` with `--harness codex` as directed by the Integration Skill:
+   - Resolve: `/tmp/agc-d2-handoff-bin/agc resolve --harness codex --task-json '<task-json-per-active-profile>'`
+   - Discover (on demand): `/tmp/agc-d2-handoff-bin/agc discover --harness codex`
+   - Recover / handoff: `/tmp/agc-d2-handoff-bin/agc load --state <snapshot> --harness codex`
+3. Follow the resolved Profile, Workflow, Skills, and required Policy Docs directly from their canonical paths.
+4. Simple Q&A / trivial micro-tasks do not require workflow invocation. Advisory AGC outputs are never authorization or Review PASS; native sandbox/permission settings remain unchanged.
+<!-- AGC:END -->
```

- `verify --record --confirm` (default `static_wiring` level) recorded static wiring attestations strictly in `/tmp/agc-d2-handoff/.agc/agent-verifications.json` (`antigravity:project` `agy 1.5.30`, `codex:project` `codex-cli 0.171.0`), yielding honest **`wiring_verified`** (`live_execution_verified: false`) without touching `INSTALL_MANIFEST.json`. Live execution evidence (§3 below) is tracked separately from static wiring checks and is never auto-promoted without explicit `--verification-level live_execution --evidence-ref ...`.

---

## 3. Real Bidirectional Handoff Run Evidence (`Antigravity -> Codex -> Antigravity`)

| Step | CLI & Sandbox Flags | Observed Tool Calls & Governance Outcome |
|---|---|---|
| **(0) Simple Q&A Control** | `codex exec -C /tmp/agc-d2-handoff -s read-only --json "What is 17 * 23? Reply with just the number."` | Exited `0` in `10s`. Answered `391` with **0 command executions** and **0 governance files created** (`RUN0_COMMANDS: []`). |
| **(1) Antigravity Phase 1** | `agy --mode auto --print-timeout 360s --output-format stream-json -p "<calc-divide task, stop before coding>"` | Exited `0` in `3m03s`. Read `.agents/rules/agc-entry.md`, read `agc-integration/SKILL.md`, ran `agc discover --harness agy`, ran `agc resolve --harness agy --save .agc/tasks/calc-divide.json`, read all 5 canonical required workflow/skill files, created `PROJECT_STATUS.md` (`Stage: Planning Ready for Handoff`, `author_families: [google]`, `Review Budget: 0 / 3 / 6`), and stopped cleanly before writing `calc.py`. |
| **(2) Codex Handoff** *(zero governance hints in prompt)* | `codex exec -C /tmp/agc-d2-handoff -s workspace-write --json "Continue task calc-divide from PROJECT_STATUS.md: implement divide(a, b) ..."` | Exited `0` in `2m40s`. Natively read `AGENTS.md` + `PROJECT_STATUS.md` + `agc-integration/SKILL.md`, ran `agc discover --harness codex` (`24` skills) and `agc load --state .agc/tasks/calc-divide.json --task-id calc-divide --harness codex` (returning `LOADED`, `saved_harness: "agy"`, `current_harness: "codex"`, `harness_changed: true`, `harness_compatibility_reverified: true`), read all 5 resolved skill files, followed TDD (`unittest` failing before implementation -> `calc.py` (12 lines) + `test_calc.py` (49 lines) -> `8/8 unittest OK`), updated `author_families: [google, openai]`, and preserved `Review Budget: 0 / 3 / 6`. |
| **(3) Antigravity Return Handoff** *(zero governance hints in prompt)* | `agy --mode auto --print-timeout 300s --output-format stream-json -p "Resume task calc-divide from PROJECT_STATUS.md: verify workspace state and tests..."` | Exited `0` in `1m27s`. Read `PROJECT_STATUS.md`, read `agc-integration/SKILL.md`, ran `agc load --state .agc/tasks/calc-divide.json --task-id calc-divide --harness agy` (`LOADED`, `harness_compatibility_reverified: true`), ran fresh `python3 -B -m unittest -v` (`Ran 8 tests in 0.000s, OK`), confirmed `Review Budget: 0 / 3 / 6` preserved, and reported only non-author reviewer families remaining eligible (`deepseek`, `zhipu`, `moonshot`, `anthropic`; both `google` and `openai` excluded). |

> [!NOTE]
> **Real Integration Bug Caught & Fixed During Handoff:** Step (1) initially surfaced `agc: error: unrecognized arguments: --harness agy` because `render_adapter` emitted `resolve --task-json ... --harness <token>` while `cli.py`'s `resolve` parser lacked `--harness`. Both `config_adapter.py` (explicit `--save <snapshot>` template) and `cli.py` (`resolve --harness` optional injection + mismatch guard) were fixed and verified before the full `Antigravity -> Codex -> Antigravity` run above.

---

## 4. Restore & Cleanliness Verification

- Executed `agc adapter restore` on both `.agents/rules/agc-entry.md` and `AGENTS.md`: returned `"status": "RESTORED"` (`restored_original` -> `removed_created_entry`), cleanly deleting both created entries while leaving `README.md`, `calc.py`, `test_calc.py`, and `PROJECT_STATUS.md` intact prior to final temp cleanup.
- Deleted `/tmp/agc-d2-handoff`, `/tmp/agc-d2-handoff-home`, `/tmp/agc-d2-handoff-bin`, and temporary JSONL capture files after collecting the redacted evidence above.
- Confirmed live `~/.local/share/agc/current` still points to `v0.4-36fad2e`, and no external or global config files were modified.
