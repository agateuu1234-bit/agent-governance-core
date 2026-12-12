# Track D1 Verification & Governance Report (`WP-D1-01`)

- **Branch:** `feat/wp-d1-governance-neutral-core` (from `main` @ `8bbd216`)
- **Work Package:** `WP-D1-01` — Minimal Governance-Neutral Core (`W2 — Standard`)
- **Design / Implementation Plan:** [docs/TRACK_D1_IMPLEMENTATION_PLAN.md](docs/TRACK_D1_IMPLEMENTATION_PLAN.md) (`D1-PLAN` `L2`: R1 `REVISE` `1C/4M/5m/3s` -> R2 **`PASS`** `0C/0M/2m/3s`)
- **Pre-PR Review (`D1-PREPR` `L2`):** `PASS` (`2/6`: R1 `CHANGES_REQUIRED` `0C/1M/3m/3s` -> R2 **`PASS`** `0C/0M/2m/1s`, reviewed code commit `319c90e8ff83d10bbfa1de056e2576b84a6f903b` via `omp/19.1.1` `opencode-go/glm-5.3` `high`, read-only `--tools read,grep,glob`). Non-blocking R2 notes documented in `TRACK_D1_IMPLEMENTATION_PLAN.md`.
- **Live Production Impact:** Zero modifications to `~/.local/share/agc/current` (`v0.3-649cb90`), `~/.gemini/`, `~/.omp/`, `~/.codex/`, or `Prj_Review`. Zero third-party dependencies added (`$0.00` incremental cash).

---

## 1. Mechanism vs. Policy Boundary Implemented

| Mechanism (`agc_core`) | External Policy (`agc-catalog/v2` + `agc-profile/v1`) | Code Anchor |
|---|---|---|
| Catalog loader (`v1` & `v2`) | Resource locations, workflow deps, optional `workflows: []`, optional `mode: "skills_only"` | `agc_core/resolver.py` (`load_catalog`, `_read_catalog_doc`) |
| Profile loader & guards | `profile_id`, `mode`, `classification`, `routes[]`, SSOT `policy_docs[]` | `agc_core/resolver.py` (`load_governance_bundle`, `_parse_profile`) |
| Task validator & router | Generic classification validator + `class_in` / `domain_in` / `default` evaluation | `agc_core/resolver.py` (`_validate_task`, `_match_profile_routes`) |
| Snapshot & drift engine | Pre-D1 compat defaults + profile/policy_doc SHA-256 drift detection before task re-validation | `agc_core/resolver.py` (`_parse_saved_state`, `_compare_profile_and_docs`, `load_state`) |
| Uninstall route guard | Protects both catalog workflow `required_skills` and active profile route `required_skills` | `agc_core/skills_manager.py` (`_workflow_required_dependents`, `uninstall_skill`) |
| CLI & wrapper passthrough | Optional top-level `--profile <PATH>` / `--profile=<PATH>` | `agc_core/cli.py`, `examples/integrations/agc-wrapper.py`, `agc_studio/__main__.py` |
| Studio honesty & docs | Bundle-aware `/api/overview`, `/api/workflows`, `/api/governance` (`skills_only`, `BLOCKED`) | `agc_studio/server.py`, `agc_studio/diagnostics.py`, `agc_studio/static/app.js` |

---

## 2. Change Scale & Reuse Ratio

- **Reused unchanged:** `parse_source_roots`, `compute_package_hash`, `load_lockfile`, `_resolve_safe_path`, `_expand_skill_deps`, `_check_harness_compat`, full `skills_manager` lifecycle (`list`, `search`, `inspect`, `install`, `adopt`, `update`, `rollback`, `verify`), `StudioHTTPServer` auth/CSRF/CSP/shutdown framework.
- **Exact runtime & skill diff vs. `main` (`8bbd216`):** `9` files, `+754 / -116` lines (`agc_core`: `cli.py` `+9/-6`, `resolver.py` `+548/-57`, `skills_manager.py` `+63/-21`; `examples/integrations/agc-wrapper.py` `+8/-0`; `agc_studio`: `__main__.py` `+2/-0`, `diagnostics.py` `+21/-5`, `server.py` `+64/-6`, `app.js` `+23/-3`; `skills/agc-integration/SKILL.md` `+16/-18`). Plus `tests/test_governance_neutral.py`, `docs/TRACK_D1_IMPLEMENTATION_PLAN.md`, `docs/VERIFICATION_TRACK_D1.md`, and status/roadmap/decision docs.
- **Additive v1 metadata note:** Legacy `agc-catalog/v1` `resolve`/`load` CLI responses gain additive governance fields (`catalog_schema`, `governance_mode: "legacy_v1"`, `profile_id: null`, `profile_sha256: null`, `classification_field`, `classification_value`, `policy_docs: []`), while `--save` snapshots omit those keys in `legacy_v1` to remain byte-compatible with pre-D1 state files.
- **Core / Studio module totals:** `agc_core/*.py` = `2578` LOC (`0` `agc_studio` imports); `agc_studio/*.py` = `1517` LOC; `0` third-party dependencies.

---

## 3. Acceptance Profiles & Verification Evidence

All `34` unit/integration tests pass (`Ran 34 tests in 14.949s — OK`, `0` failures, `0` errors) outside Seatbelt loopback sandbox (`tests/test_governance_neutral.py` + all `27` baseline tests across `test_resolver.py`, `test_skills_manager.py`, `test_studio.py`, `test_wrapper.py`, `test_install_preview_rollback.py`):

1. **Profile A — Full Personal Development (`test_profile_a_full_personal_dev_and_fail_closed`):**
   - `agc-catalog/v2` + `profile.json` modeling `work_class` (`development`/`non-development`/`mixed`), `development-workflow` + `default-workflow`, 4 required skills (`engineering-quality`, `resource-routing`, `review-routing`, `verification-before-completion`), and required `GEMINI.md` `policy_docs`.
   - Verified `resolve` -> `save` -> `load` exits `0` (`LOADED`), deleting `GEMINI.md` blocks (`MISSING_REQUIRED_POLICY_DOC`, exit `1`), deleting required skill blocks (`MISSING_REQUIRED_SKILL`, exit `1`).
2. **Profile B — Simple Development (`test_profile_b_simple_dev_without_superpowers_or_review`):**
   - Custom `task_type` (`feature`/`docs`), `impl-and-test-workflow`, `docs-review-workflow`, and `unit-test-guide` only (zero Superpowers, zero `review-routing`).
   - Verified direct match (`fallback_used: false`), default fallback (`fallback_used: true`), snapshot `load` (`classification_field: "task_type"`), and invalid value rejection (`INVALID_TASK_INPUT`, exit `2`).
3. **Profile C — Pure Research / Content Ops (`test_profile_c_pure_research_ops`):**
   - Custom `track` (`literature-review`/`editorial`), `research-brief-workflow`, `source-citation`, with zero `WORK_CLASSES`, `development-workflow`, or `default-workflow`.
   - Verified `resolve` -> `save` -> `load` exits `0`, and rejected `"software-dev"` with exit `2`.
4. **Profile D — MD & Skills Only (`test_profile_d_md_and_skills_only_cli_and_studio`):**
   - Tested BOTH via `profile.json` (`mode: "skills_only"`, `workflows: []`, `policy_docs`) AND catalog-level `mode: "skills_only"` without `profile.json`.
   - Verified `discover` (skipping `kind: workflow` inside `skill_roots`), `skill list/inspect/install/verify/uninstall`, `resolve {"task_id": "notes"}`, `load` with `workflows: []`, and Studio `/api/overview`, `/api/workflows`, `/api/governance` returning honest `governance_mode: "skills_only"`.

---

## 4. Compatibility, Security & Hygiene Checks

- **Pre-D1 snapshot regression (`test_pre_d1_snapshot_legacy_v1_regression`):** Pre-D1 `agc-state/v1` snapshot without additive keys loads cleanly against `v1` catalog (`exit 0`, `LOADED`, `governance_current: true`).
- **Fail-closed & schema mismatch (`test_fail_closed_and_schema_mismatch_guards`):** Missing explicit `--profile` -> `MISSING_PROFILE` (`exit 1`); corrupt `profile.json` -> `INVALID_PROFILE` (`exit 1` CLI, `governance_status: "BLOCKED"` in Studio `/api/overview`, HTTP `422` in `/api/workflows`); `v2` without profile or `skills_only` -> `MISSING_PROFILE`; `v1` + `profile.json` -> `CATALOG_PROFILE_SCHEMA_MISMATCH` (`exit 1`).
- **Security, Drift & Protection (`test_security_drift_skills_manager_and_wrapper`):**
  - `policy_docs` `../secret.md` blocked with `PATH_TRAVERSAL_BLOCKED` (`exit 1`).
  - Editing `policy_docs` or switching `--profile` after `--save` triggers exit `3` (`DRIFTED`, `governance_current: false`).
  - `skills_manager.uninstall_skill` protects profile-required skills (`REQUIRED_BY_WORKFLOW`, emitting active `routes` separately from `workflows`); `DISALLOWED_GOVERNANCE_KINDS` blocks `"workflow"`, `"governance-profile"`, `"rule-doc"`.
  - Studio `/api/workflows` verified on `CATALOG_PROFILE_SCHEMA_MISMATCH` (`409`) and `MISSING_PROFILE` (`422`) in addition to `/api/overview` `BLOCKED` (`INVALID_PROFILE`).
  - `examples/integrations/agc-wrapper.py` handles `--profile PATH` / `--profile=PATH` cleanly without polluting explicit `--library` calls.
- **Static checks:** `python3 -m compileall -q agc_core agc_studio examples/integrations/agc-wrapper.py` (exit `0`), `STUDIO_IMPORTS_IN_CORE: []`, `git diff --check main` (exit `0`), `PRIVACY_HITS: 0`.
