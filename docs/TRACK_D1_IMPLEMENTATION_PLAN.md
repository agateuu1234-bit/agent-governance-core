# Track D1 Implementation Plan (`WP-D1-01`) — Minimal Governance-Neutral Core

> **Work Package:** `WP-D1-01` (`W2 — Standard`)
> **Branch:** `feat/wp-d1-governance-neutral-core` (branched from `main` @ `8bbd216`)
> **Baseline:** `v0.3-649cb90` (`27/27` baseline tests verified `OK` outside sandbox before edits; live install `~/.local/share/agc/current` untouched; `$0.00` incremental cash)
> **Preserved Historical Gates:** `WP-03` (`8/8 BLOCKED`), Phase 4/5 (`HOLD`), `TC-PREPR` (`4/6 PASS`), `V031-PREPR` (`8/8 BLOCKED`)
> **Plan Review Gate (`D1-PLAN` `L2`):** Round 1 `REVISE` (`1C/4M/5m/3s`) -> Round 2 **`PASS`** (`0C/0M/2m/3s`, `opencode-go/glm-5.3` `high`; non-blocking 2m/3s folded below).

> **D-019 Scope Note:** Per `D-019` Decision 1 ("do not invent a speculative generic policy language"), the `agc-catalog/v2` + `agc-profile/v1` schema below intentionally simplifies D0 §4.1's richer sketch (`assets`/`taxonomy`/`gates`/multi-profile directories are deferred until needed).

---

## 1. Product Goal & Design Constraints

**Single Goal:** Prove the same AGC Core (`agc_core`) hosts completely different user governance frameworks (and a no-workflow MD + Skills mode) without editing Core source code or mutating user governance files.

**Non-Negotiable Constraints (from Track D0 Decisions `D-019`):**
1. **Strict Separation (`Catalog` vs. `Profile`) — No Duplicate Semantics:**
   - **Catalog (`agc-catalog/v1` or `agc-catalog/v2`)** owns **resources**: trusted `source_root`/`rel_path`/`subdir` locations, skill/workflow dependency declarations (`required_skills`, `optional_skills`, `requires`), compatibility tags, and lockfile/content integrity.
   - **Profile (`agc-profile/v1`, optional `profile.json`)** owns **user governance policy**: `profile_id`, `mode` (`"workflow"` or `"skills_only"`), task classification rules (`classification.field` + `allowed_values`), routing rules (`routes`), and optional read-only `policy_docs` references.
   - `Profile` NEVER duplicates full Markdown/Skill contents or catalog integrity tables; `policy_docs` reference existing user files inside trusted `source_roots` (`SSOT`).
2. **Active-Profile Discovery & Fail-Closed Guarantee:**
   - **Discovery Precedence:** If explicit `--profile PATH` (`profile_path`) is supplied, Core uses that path and fails closed (`MISSING_PROFILE`, exit `1`) if it does not exist. Otherwise, Core checks `<library>/profile.json` (colocated with `<library>/catalog.json`).
   - **Legacy `v1` Mode:** When `catalog.json` uses `agc-catalog/v1` and NO `profile.json` / `--profile` is present, Core preserves exact `v1` behavior (`WORK_CLASSES`, `development-workflow` / `default-workflow`, exit codes `0/1/2/3`, and exact error reason strings).
   - **Schema Mismatch Guard:** Combining `agc-catalog/v1` with an active `profile.json` or `--profile` fails closed (`CATALOG_PROFILE_SCHEMA_MISMATCH`, exit `1`).
   - **No Silent Downgrade:** Missing, unreadable, corrupt, schema-invalid, or inconsistent required profiles/resources ALWAYS fail closed (`BLOCKED` / `ERROR`, `is_authorization_or_pass: false`) — NEVER silently downgrade to `skills_only` / no-governance mode. There is NO `fail_closed: false` profile knob; individual optional rule docs use `"required": false`.
   - **Explicit `skills_only` Opt-In (Profile D):** `skills_only` requires explicit opt-in via `"mode": "skills_only"` in `profile.json` OR explicit `"mode": "skills_only"` in `agc-catalog/v2` when `profile.json` is omitted.
3. **Security & Inventory Invariants Preserved:**
   - Existing `resolve_safe_path` root-containment checks apply to `policy_docs` (reusing existing `PATH_TRAVERSAL_BLOCKED`, exit `1`).
   - `DISALLOWED_GOVERNANCE_KINDS` protects workflows, integration skills, governance policies, governance profiles, and rule docs from third-party skill install/uninstall confusion.
   - `uninstall_skill` checks `load_governance_bundle` whenever `--profile` or `<library>/profile.json` is present (failing closed on corrupt/mismatched profiles and blocking removal of skills required by active workflows OR `routes[].required_skills`); on a `v2` catalog without `profile.json`, `uninstall_skill` enforces catalog workflow `required_skills` only.
   - Inventory/catalog commands (`discover`, `skill list/search/inspect/install/adopt/update/rollback/verify`) operate directly on `load_catalog` and succeed on valid `v1` or `v2` catalogs without reading `profile.json`.
4. **KISS / YAGNI / Minimal Diff:**
   - Preserve `load_catalog(lib_dir, roots) -> (workflows, skills)` 2-tuple signature for callers/tests while upgrading its body to parse both `v1` and `v2`.
   - Add zero third-party runtime dependencies.
   - Do not modify live personal configs (`~/.local/share/agc/`, `~/.gemini/`, `~/.omp/`, `~/.codex/`, `Prj_Review`).

---

## 2. Mechanism vs. Policy Boundary

| Concern | Generic Core Mechanism (`agc_core`) | External User Policy (`catalog` v2 + `profile.json`) |
|---|---|---|
| Resource inventory & path containment | `parse_source_roots`, `resolve_safe_path`, `discover_skills`, `compute_package_hash`, `load_lockfile` | `catalog.json` (`skill_roots`, `workflows`, optional `"mode": "skills_only"`) |
| Task classification validation | Generic validator reading `classification.field` & `allowed_values` when `mode == "workflow"` | `profile.json` `classification` (`field`, `allowed_values`) — omitted in `skills_only` |
| Workflow & skill routing | Deterministic `when` evaluator (`class_in`, `domain_in`, `default`), dependency closure, compat checks | `profile.json` `routes[]` referencing catalog workflow & skill names |
| Rule Markdown documents | Safe hash + path validation in trusted `source_roots`; read-only diagnostics exposure | `profile.json` `policy_docs[]` (`id`, `label`, `source_root`, `rel_path`, `required`) |
| Snapshot & drift checks | Records active governance profile metadata + policy doc hashes; compares state BEFORE task re-validation on `load_state` | Changes to `profile.json`, `catalog.json`, or `policy_docs` trigger `DRIFTED` (exit `3`) |

---

## 3. Exact Schema & Resolution Contracts

### 3.1 `agc-catalog/v2` (`catalog.json`)
```json
{
  "schema": "agc-catalog/v2",
  "mode": "skills_only",
  "workflows": [
    {
      "name": "impl-and-test-workflow",
      "kind": "workflow",
      "domains": ["coding"],
      "required_skills": ["unit-test-guide"],
      "optional_skills": [],
      "source_root": "library",
      "rel_path": "workflows/impl-and-test/SKILL.md",
      "version": "1.0.0"
    }
  ],
  "skill_roots": [
    { "source_root": "library", "subdir": "skills" }
  ]
}
```
- `schema`: `"agc-catalog/v1"` or `"agc-catalog/v2"`.
- Under `v1`: preserves exact strict validation (`workflows` required & non-empty, `kind` required & in `{"domain-workflow", "default-workflow"}`).
- Under `v2`:
  - `workflows` is optional (defaults to `[]` if omitted; may be `[]` in `skills_only` mode).
  - Workflow entries default `kind` to `"workflow"` when omitted; allowed workflow kinds: `ALL_WF_KINDS = {"workflow", "domain-workflow", "default-workflow"}`.
  - `_scan_skill_root` skips `ALL_WF_KINDS` conservatively; `_load_catalog_skills` explicit `skills[]` guard uses `ALL_WF_KINDS` under `v2` (and preserves `WF_KINDS` under `v1`). Workflow assets belong in `workflows`, not `skill_roots`.
  - `mode`: optional `"skills_only"` ONLY honored when no `profile.json` / `--profile` is present. If `schema == "agc-catalog/v2"` without active profile AND without `"mode": "skills_only"`, `resolve`/`load`/policy checks fail closed (`MISSING_PROFILE`, exit `1`).

### 3.2 `agc-profile/v1` (`<library>/profile.json` or `--profile PATH`)
```json
{
  "schema": "agc-profile/v1",
  "profile_id": "simple-dev",
  "mode": "workflow",
  "classification": {
    "field": "task_type",
    "allowed_values": ["feature", "docs"]
  },
  "routes": [
    {
      "id": "feature-route",
      "when": { "class_in": ["feature"], "domain_in": ["coding"] },
      "workflows": ["impl-and-test-workflow"],
      "required_skills": ["unit-test-guide"],
      "optional_skills": []
    },
    {
      "id": "fallback-route",
      "when": { "default": true },
      "workflows": ["docs-review-workflow"]
    }
  ],
  "policy_docs": [
    { "id": "team-rules", "label": "Team Rules", "source_root": "library", "rel_path": "RULES.md", "required": true }
  ]
}
```
**Validation & Evaluation Rules:**
1. **Top-level checks (`INVALID_PROFILE`, exit `1`):** Must be a JSON object with `schema == "agc-profile/v1"`, non-empty string `profile_id`, and `mode in {"workflow", "skills_only"}`. Reject unknown non-dict root or malformed fields (never fall back).
2. **`"workflow"` mode rules:**
   - `routes` MUST be a non-empty list of objects; each route MUST specify `when` (non-empty dict containing `default: true` and/or non-empty `class_in` / `domain_in` string lists) and `workflows` (non-empty list of strings).
   - Every workflow named in `routes[].workflows` MUST exist in catalog (`MISSING_REQUIRED_WORKFLOW`, exit `1`).
   - Optional `classification`: if present, `field` MUST be a non-empty string and `allowed_values` a non-empty list of strings (`INVALID_PROFILE`, exit `1`); task input MUST provide a non-empty string `task[field]` in `allowed_values` (`INVALID_TASK_INPUT`, exit `2`). `domains` is optional (list of strings, default `[]`; an empty `domains` list simply does not match `domain_in` predicates, falling through to `default` or `NO_MATCHING_ROUTE`). If `classification` is omitted, routes match using `domain_in` / `default` without requiring `work_class`.
   - **Route Matching & Deterministic Aggregation:**
     - Evaluate non-`default` routes first. A non-`default` route matches iff every predicate present in `when` matches (`class_in`: `task_class in class_in`; `domain_in`: `bool(set(task_domains) & set(domain_in))`).
     - If >= 1 non-`default` route matches (`fallback_used = False`), collect matched workflow names across matching routes; else if `default: true` route(s) exist (`fallback_used = True`), collect their workflow names; else fail closed (`NO_MATCHING_ROUTE`, exit `1`).
     - Matched workflow names are deduplicated and sorted alphabetically (`sorted(...)`, matching `v1` parity).
     - `required_skills` = deduplicated sorted union of matched workflows' `required_skills` and matched routes' `required_skills`.
     - `optional_skills` = deduplicated sorted union of matched workflows' `optional_skills`, matched routes' `optional_skills`, and task `optional_skills`, excluding any skill already in `required_skills`.
3. **`"skills_only"` mode rules:**
   - `classification` and `routes` are not required.
   - Task input requires ONLY `task_id` (non-empty string); `workspace`, `domains`, `harness`, `selected_skills`, `optional_skills`, and any classification field are optional (matching D0 Profile 4 `{"task_id":"notes"}` directly).
   - Resolution returns `status: "RESOLVED"`, `governance_mode: "skills_only"`, `workflows: []`, `required_skills: []`, resolves any explicit `selected_skills` / `optional_skills` (enforcing dependency closure, integrity, and harness checks), and includes verified `policy_docs`.
4. **`policy_docs` checks:**
   - Each entry (`id`, `label`, `source_root`, `rel_path`, optional `required` default `True`) MUST resolve `source_root` in `roots` and validate path containment via `resolve_safe_path` (`PATH_TRAVERSAL_BLOCKED`, exit `1`).
   - Missing file when `required: true` blocks (`MISSING_REQUIRED_POLICY_DOC`, exit `1`). Verified docs record `sha256` and `rel_path`/`source_root`.

### 3.3 Snapshot & Drift (`resolve_task`, `_parse_saved_state`, `load_state`)
- `resolve_task(..., profile_path=None)` parses JSON syntax, validates `load_governance_bundle` first (fail-closed precedence on broken/missing governance configs -> exit `1`), validates task inputs via `_validate_task`, preserves `schema: "agc-state/v1"`, and includes governance metadata:
  - `catalog_schema`, `governance_mode` (`"legacy_v1"` | `"workflow"` | `"skills_only"`), `profile_id` (`str | None`), `profile_sha256` (`str | None`), `classification_field` (`str | None`), `classification_value` (`str | None`), `policy_docs` (`list[dict]`).
- `_build_clean_state` returns verified state with `schema: "agc-state/v1"`, `task_id`, `domains`, `work_class` (when `legacy_v1`), `catalog_schema`, `governance_mode`, `profile_id`, `profile_sha256`, `classification_field`, `classification_value`, `policy_docs`, `workflows`, `required_skills`, `selected_skills`, plus optional `harness`, `workspace`, `saved_utc`, and `note`.
- `load_state(lib_dir, roots, state_path, expected_task_id=None, expected_workspace=None, profile_path=None)` executes in this exact order:
  1. Load `load_lockfile(lib_dir)` and check `state_path.exists()`.
  2. Load `bundle = load_governance_bundle(lib_dir, roots, profile_path)` FIRST (so missing/corrupt profile fails closed).
  3. Parse raw JSON state structurally (`_parse_saved_state`) WITHOUT forcing hardcoded `_validate_task` or non-empty `workflows`:
     - Missing `catalog_schema` / `governance_mode` / `profile_id` / `profile_sha256` / `policy_docs` in pre-D1 snapshots defaults cleanly to `("agc-catalog/v1", "legacy_v1", None, None, [])` (preserving strict backward compat: pre-D1 snapshot + `v1` catalog -> exit `0` `LOADED`).
     - Empty `workflows: []` is allowed iff `governance_mode == "skills_only"`; otherwise raises `CORRUPT_STATE_FILE` (exit `1`).
  4. Verify `expected_task_id` (`TASK_MISMATCH`, exit `1`) and `expected_workspace` (`WORKSPACE_MISMATCH`, exit `1`), then run `_build_clean_state` (disk existence/rebind/hash checks for saved workflows & skills).
  5. Compare saved `(catalog_schema, governance_mode, profile_id, profile_sha256)` AND saved `policy_docs` `(id, source_root, rel_path, sha256)` against `bundle` BEFORE task re-validation: any mismatch marks `governance_current = False` and returns exit `3` (`DRIFTED`, with `profile_drifted` / `policy_docs_drifted`) — preventing cross-profile snapshots from falsely reporting `CORRUPT_STATE_FILE`.
  6. Re-validate saved task input against `bundle`'s classification contract (or legacy `_validate_task` when `governance_mode == "legacy_v1"`), verify workflow/skill integrity, recompute resolution, and check path/version/set drift -> exit `0` `LOADED` or exit `3` `DRIFTED`.

### 3.4 Deterministic Error Reason -> Exit / HTTP Status Map
- `MISSING_PROFILE`: CLI exit `1`, Studio HTTP `422`
- `INVALID_PROFILE`: CLI exit `1`, Studio HTTP `422`
- `CATALOG_PROFILE_SCHEMA_MISMATCH`: CLI exit `1`, Studio HTTP `409`
- `NO_MATCHING_ROUTE`: CLI exit `1`, Studio HTTP `422`
- `MISSING_REQUIRED_POLICY_DOC`: CLI exit `1`, Studio HTTP `422`
- `PATH_TRAVERSAL_BLOCKED`: CLI exit `1`, Studio HTTP `403` (existing)
- `INVALID_TASK_INPUT`: CLI exit `2`, Studio HTTP `400` (existing)
- `DRIFTED`: CLI exit `3`

---

## 4. Surgical File Change Plan

| File | Exact Minimal Change | Necessity Justification |
|---|---|---|
| `agc_core/resolver.py` | Keep `load_catalog(lib_dir, roots) -> (workflows, skills)` 2-tuple signature intact while supporting both `v1` and `v2` (`workflows` optional, `ALL_WF_KINDS`, `_scan_skill_root` and `_load_catalog_skills` kind guard use `ALL_WF_KINDS` under `v2`). Add `load_governance_bundle(lib_dir, roots, profile_path=None)`, `agc-profile/v1` validator, route evaluator, `policy_docs` safe hash checks, `skills_only` task validator, pre-D1 state compat + profile/policy_doc drift in `load_state`. | Core mechanism: externalizes classification/routing/policy docs without breaking `v1` callers or inventory commands. |
| `agc_core/skills_manager.py` | Include active `<library>/profile.json` / `profile_path` route `required_skills` in `_workflow_required_dependents`; add optional `profile_path: Path | None = None` to `uninstall_skill`; add `"workflow"`, `"rule-doc"`, `"governance-profile"` to `DISALLOWED_GOVERNANCE_KINDS`. | Protects profile-required skills & prevents installing non-skill governance assets. |
| `agc_core/cli.py` | Add top-level `--profile` (`type=Path`, `default=None`); forward `args.profile` to `resolve_task`, `load_state`, `uninstall_skill`. | CLI parity with zero breaking change. |
| `examples/integrations/agc-wrapper.py` | Parse `--profile PATH` / `--profile=PATH` in `_inspect_top_level` so wrapper gating still detects `resolve`/`load`/`skill uninstall` and `--library`. | Preserves wrapper enforcement parity when `--profile` is supplied. |
| `agc_studio/__main__.py` | Add `--profile` (`type=Path`, `default=None`) argument and pass to `StudioConfig`. | Enables launching Studio explicitly with a custom profile path. |
| `agc_studio/diagnostics.py` | Add `profile_path: Path | None = None` support to `collect_governance_overview` and `read_whitelisted_gov_file`: surface `profile.json` + safe `resolve_safe_path` `policy_docs` (read-only) and explicit `BLOCKED` governance errors. | Read-only governance diagnostics for user profiles & docs. |
| `agc_studio/server.py` | Add `profile_path: Path | None = None` to `StudioConfig`; add 4xx `STATUS_MAP` entries for new error reasons; use `load_governance_bundle` in `/api/overview`, `/api/workflows`, `/api/governance`, and `uninstall_skill`; return `catalog_schema`, `governance_mode`, `profile`, `counts.policy_docs`, `governance_status`, and `governance_error`. | Ensures honest Studio reporting (`BLOCKED` / `skills_only` / `workflow` / `legacy_v1`). |
| `agc_studio/static/app.js` | Render `governance_mode` / `profile_id` badge in Overview, show explicit `BLOCKED` governance banner when broken, and show honest `skills_only` empty state in Workflows view. | Prevents false healthy/missing-workflow impressions in UI. |
| `skills/agc-integration/SKILL.md` | Bump repo copy to `0.2.0` (preserve `kind: integration-skill` for `tests/test_resolver.py`); document profile-driven classification, `skills_only` mode, and re-supplying `--profile` on `load`. | Neutralizes repo integration skill template cleanly. |
| `tests/test_governance_neutral.py` | Isolated tests covering Profiles A–D, pre-D1 snapshot regression, fail-closed errors, path traversal, profile/policy_doc drift, wrapper `--profile`, `skills_manager` protection, and Studio `skills_only` / `BLOCKED` honesty. | Acceptance & regression verification. |

---

## 5. Verification Matrix (`tests/test_governance_neutral.py` + Existing Suite)

| Case / Profile | Setup in Isolated Temp Dir | Must Prove |
|---|---|---|
| **Pre-D1 Snapshot + `v1` Regress** | Legacy `v1` catalog + pre-D1 `agc-state/v1` JSON (no profile/catalog_schema keys) | `load` exits `0` `LOADED`; all `27` baseline tests pass unchanged |
| **Profile A (Full Personal Dev)** | `agc-catalog/v2` + `profile.json` modeling `work_class` (`development`/`non-development`/`mixed`), `development-workflow` + `default-workflow`, Superpowers/Review skills, required `policy_docs` | Resolves & reloads cleanly; missing required workflow, skill, or required `policy_doc` fails closed (`exit 1`) |
| **Profile B (Simple Dev)** | `agc-catalog/v2` + `profile.json` with custom `task_type` (`feature`/`docs`), `impl-and-test-workflow`, `unit-test-guide` ONLY (no Superpowers, no review-routing) | `resolve` + `load` exit `0` with zero review/superpowers skills; invalid `task_type` -> `INVALID_TASK_INPUT` (`exit 2`) |
| **Profile C (Pure Research / Content)** | `agc-catalog/v2` + `profile.json` with `track` (`literature-review`/`editorial`) and `research-brief-workflow` (`development-workflow` & `default-workflow` absent!) | `resolve` + `load` exit `0`; proves non-`v1` classification & workflow names work seamlessly |
| **Profile D (MD + Skills Only)** | `agc-catalog/v2` (`workflows: []`) + explicit `"mode": "skills_only"` (tested both via `profile.json` and catalog-level `mode: "skills_only"`) | `discover`, `skill list/inspect/install/verify/uninstall`, `resolve` (`{"task_id":"notes"}`), `load` (with `workflows: []`), and Studio `/api/overview`, `/api/workflows`, `/api/governance` succeed with `governance_mode: "skills_only"` |
| **Fail-Closed & Schema Mismatch** | (1) Missing `--profile` path; (2) corrupt `profile.json`; (3) `v2` without `profile.json` or `"mode": "skills_only"`; (4) `v1` catalog + `profile.json` present | All 4 fail closed (`exit 1` `MISSING_PROFILE` / `INVALID_PROFILE` / `CATALOG_PROFILE_SCHEMA_MISMATCH`); Studio `/api/overview` reports `governance_status: "BLOCKED"` |
| **Security & Drift** | (1) `policy_docs` `../secret.md`; (2) editing `profile.json` or `policy_docs` or switching profiles before `load`; (3) `uninstall_skill` on profile-required skill; (4) `--profile` through `agc-wrapper.py`; (5) `DISALLOWED_GOVERNANCE_KINDS` | (1) `PATH_TRAVERSAL_BLOCKED` (`exit 1`); (2) `DRIFTED` (`exit 3`, `governance_current: false`); (3) blocked; (4) gated & forwarded cleanly; (5) rejected |

---

## 6. Execution & Gate Sequence

1. **Plan Gate (`D1-PLAN` `L2`):** Re-run read-only review on this revised plan; clean temp files once `PASS`.
2. **TDD First:** Author `tests/test_governance_neutral.py` and verify new tests fail before runtime edits.
3. **Minimal Implementation:** Apply surgical edits in Section 4.
4. **Full Verification:** `python3 -m compileall -q agc_core agc_studio examples/integrations/agc-wrapper.py`, `python3 -m unittest discover -s tests -v` (`BypassSandbox: true`), zero `agc_studio` imports in `agc_core/`, `git diff --check main`, privacy scan (`PRIVACY_HITS: 0`), `engineering-quality` audit, and write `docs/VERIFICATION_TRACK_D1.md` + status docs.
5. **Pre-PR Gate (`D1-PREPR` `L2`):** Independent read-only review of `main..HEAD` + `docs/TRACK_D1_IMPLEMENTATION_PLAN.md` + `docs/VERIFICATION_TRACK_D1.md`.
6. **Candidate PR & Stop:** Push `feat/wp-d1-governance-neutral-core`, open candidate PR (NO merge, NO deploy), confirm live `v0.3-649cb90` untouched, and **STOP**.
