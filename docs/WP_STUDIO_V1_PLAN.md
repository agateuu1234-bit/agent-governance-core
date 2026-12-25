# WP-STUDIO-V1 — AGC Studio v1.0 Frontend UI Upgrade & Docs Consolidation Plan

- **Base Commit:** `d58c9dc9c51f7b2a4fbcf740cd289a7fb160f569` (`origin/main`) | **Branch:** `feat/wp-studio-v1`
- **Risk Tier:** `L2` (Gate 1 Plan + Gate 2 Pre-PR via `kimi_k31_pro_high`, autonomous `R1–R2` budget)
- **Visual Review:** `product_experience: OWNER_DEFERRED (2026-12-25)` — `chatgpt_codex` 7d exhausted; explicitly deferred by Owner, NEVER substituted with text review.

## 1. Scope & Hard Constraints
- Zero third-party JS/CSS libraries, zero CDNs, zero build step; vanilla ES2020 + HTML + CSS vars.
- Zero edits to `agc_core/*`. Minimal edits to `agc_studio/server.py` (`STATIC_ASSETS` filename allowlist only, preserving `CSP_HEADER`, `MAX_BODY_BYTES`, `MUTATION_ENDPOINTS`, `STATUS_MAP`, CSRF/Origin/Host guards) and `agc_studio/d3_api.py` (add `precedence_chain` from existing `locate_adapter()` to adapter `preview` response).
- Strict CSP & XSS invariants across all `agc_studio/static/*`: zero `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `eval(`, `new Function(`, inline `<script>` bodies, or inline `on*=` HTML attributes; safe DOM builders (`el`, `svgEl`, `textContent`, `addEventListener`). Every `POST` uses `apiPost` (`X-AGC-CSRF`, `credentials: "same-origin"`).
- Non-goals: no push/PR/merge, no live deployment to `~/.local/share/agc`, no changes to global configs.

## 2. File Layout & Line Budgets
| File | Change | Budget / Notes |
|---|---|---|
| `agc_studio/server.py` | Add `STATIC_ASSETS` dict mapping `/styles.css`, `/app.js`, `/flowchart.js`, `/d3_views.js`, `/ai_views.js` | Minimal diff; allowlist only |
| `agc_studio/d3_api.py` | Enrich `action: "preview"` response with `precedence_chain` from `locate_adapter()` | Minimal 3-line addition |
| `agc_studio/static/index.html` | Rename nav to `Workflows & Flowchart`, add `AI-min & Benchmarks` nav + `#view-ai`, load scripts in order before `/app.js` | Zero inline scripts/`on*=` |
| `agc_studio/static/styles.css` | Styles for sub-tabs, textareas, form grids, flowchart SVG, diffs, gap lists, A/B deltas | Reuses existing CSS vars |
| `agc_studio/static/flowchart.js` | Stage Flowchart SVG + Node Inspector + 8-Check panel + Manual Structured Designer | `<= 350` lines, exports `window.AGCStudioFlowchart` |
| `agc_studio/static/d3_views.js` | Visual Profile Designer + Basic Onboarding Wizard + Verified-Only Adapter Switch | `<= 350` lines, exports `window.AGCStudioD3` |
| `agc_studio/static/ai_views.js` | AI-min Plan/Proposal/Validate + Fixed-Case A/B Benchmark Comparator | `<= 350` lines, exports `window.AGCStudioAI` |
| `agc_studio/static/app.js` | Wire new state, loaders, dual-tab Workflows, 3-tab Governance, Agents/AI delegation | Keeps `renderWorkflowSvg` intact |
| `tests/test_studio.py` | Add `test_07` (CSP/traversal/XSS audit/line limits), `test_08` (Studio v1.0 E2E API contracts incl. `precedence_chain`), + `test_09` (executable zero-dep Node DOM-shim smoke test loading `flowchart.js`, `d3_views.js`, `ai_views.js`) | Zero regression on existing tests |
| `ROADMAP.md`, `PROJECT_STATUS.md`, `docs/AGC_STUDIO.md` | Consolidate v1.0 capabilities + honest `unverified` & `OWNER_DEFERRED` disclosures | Accurate to `d58c9dc` + Studio UI |

## 3. Exact API Contracts Mapped to UI Controls
All 3 UI modules receive shared `ctx` (`{ el, clear, svgEl, pill, apiGet, apiPost, openModal, closeModal, showAlert, handleError, state, rerender, refreshAll, selectWorkflow }`) from `app.js`.

### 3.1 `Workflows & Flowchart` (`flowchart.js` + `app.js`)
- Default active tab: **`Stage Flowchart`**; secondary tab: **`Dependency Graph`** (existing `renderWorkflowSvg`).
- `GET /api/workflows/<id>/flowchart` -> `{ workflow_id, authority_mode, lossless_editable, stale, flowchart: { nodes[], edges[], undefined_branches[], source_path, source_sha256, ... }, validation: { status, valid, checks_run, checks_skipped, errors, warnings } }`.
  - Distinct SVG shapes/colors: `start`/`end` pills, `stage` cards, `decision` diamond-ended polygon (amber), `review_gate` double-bordered box (indigo/red when `non_overridable`, shows `max_rounds`), `skill_ref`/`sub_workflow` annotation badges, plus visual-only synthetic `policy_ref` badges derived from `node.policy_refs` (never serialized as `type: "policy_ref"` nodes in `agc-workflow-graph/v1`).
  - Directed `<marker>` paths + labels for `sequence`, `branch` (`condition`), `loop_back` (curved dashed arc with `max_rounds`/`exit_condition`), `return`, `fallback`.
  - Banners: `authority_mode` (`derived_from_markdown` Read-Only SSOT vs `structured_ssot` Editable), `STALE_GRAPH` drift alert, `undefined_branches[]` gap list, live 8-check validation panel.
  - Click node -> Node Inspector (`id`, `type`, `role`, `label`, `ref_id`, `provenance`, `source_ref` `file:line[-end_line]:sha256`, `non_overridable`, `max_rounds`, `exit_condition`, `outcome`, `policy_refs`, `required_harnesses`, `required_tools`).
- Manual Structured Designer (`New` / `Edit`, `Edit` disabled on `derived_from_markdown`):
  - Serializes `agc-workflow-graph/v1` (integers or `null` for `max_rounds`, never `""`).
  - `POST /api/workflows/validate` `{ graph, expected_source_sha256? }` -> `{ validation }`.
  - `POST /api/workflows/render-diff` `{ graph, register_in_catalog: true, expected_source_sha256? }` -> `{ diffs, rendered_markdown, validation, previous_source_sha256, new_source_sha256 }`.
  - `POST /api/workflows/save` (modal confirm) `{ graph, register_in_catalog: true, expected_source_sha256? }` -> `{ status: "SAVED", paths, source_sha256, validation }`.

### 3.2 `Governance & Settings` Sub-Tabs (`d3_views.js` + `app.js`)
- Tabs: `Overview & Docs` (existing browser) | `Visual Profile Designer` | `Basic Onboarding`.
- **Visual Profile Designer:** `GET /api/profile` -> `{ exists, sha256, profile, catalog_workflows, catalog_skills, route_semantics_note, separation_note }`.
  - Displays notes clarifying `routes[].workflows` is a matched resource set separate from Catalog registration, never copying Markdown prose.
  - Serializer honors strict `profile_editor.py` key allowlists (omits empty `classification`, empty `class_in`/`domain_in`, unused `when.default`, and empty `routes` in `skills_only`).
  - `POST /api/profile/preview` `{ profile }` -> `{ before_sha256, after_sha256, unified_diff, validation_errors, strip_warnings, requires_strip_confirmation, can_apply }`.
  - `POST /api/profile/apply` `{ profile, expected_before_sha256, confirm_strip_warnings }` (disabled unless `can_apply` and strip checkbox acknowledged when `requires_strip_confirmation`).
- **Basic Onboarding Wizard (Zero-AI):** `mode` (`preserve` | `minimal_adaptation`), `docs[]`, `workflows[]`, `profile_id`, `classification_field`, `allowed_values[]`, `target_harnesses[]`, `project_dir`, `allow_unlicensed`.
  - `POST /api/onboard/preview` -> `{ catalog_diff, profile_diff, workflow_checks, adapter_plans, before_hashes, warnings, blocking_issues, can_apply }`.
  - `POST /api/onboard/apply` `{ ...params, expected_before_hashes }` (disabled unless `can_apply`).

### 3.3 `Agents Integration` Verified-Only Switch (`d3_views.js`)
- `GET /api/agents` -> 4 adapters (`antigravity`, `omp`, `codex`, `claude`) with `verification_state`, `status`, `one_click_switch_allowed`, `version`, `conflicts`, `drift_reasons`, `normal_vs_reviewer`.
- Scope bar (`project` + `project_dir` | `global`).
- `Preview Diff`: `POST /api/adapters/switch` `{ agent, action: "preview", scope, project_dir? }` (allowed for all 4; `d3_api.py` enriches response with `precedence_chain` from `locate_adapter()`, alongside `projected_bytes`, `byte_limit`, `is_first_takeover`, `conflicts`, `unified_diff`).
- `One-Click Deploy`: strictly `disabled` when `!one_click_switch_allowed` with explicit helper text. Modal preview binds `expected_before_sha256` (`null` if absent), `confirm_first_takeover` (when `is_first_takeover`), and `allow_global_scope` (when `scope === "global"`), sending `action: "deploy"`.
- `Restore Backup`: `action: "restore"` with `backup_id` keyed by `(agent, scope, project_dir)` (empty `project_dir` when `scope === "global"`) so changing scope/project never selects a stale backup, plus optional `allow_global_scope`.

### 3.4 `AI-min & Benchmarks` (`ai_views.js`)
- Top banner: Optional Local AI (`Default OFF`) — advisory diff-only; NEVER overrides `E`/`M`/`U` or counts as independent Review `PASS`.
- **AI-min Plan & Proposal:** `task` (`extract-workflow` | `refactor` | `conflict-hints` | `root-cause` | `optimize-prompt`), `inputs`/`source`/`docs`, optional `target`/`report`, `backend` (`omp` | `local_http`), `endpoint`, `model`, `ai_opt_in` checkbox (default unchecked).
  - Keeps `plan` and `propose` doc payloads aligned (`extract-workflow` sends `source` + `inputs: [source]`; `refactor`/`conflict-hints`/`root-cause` send `docs` + `inputs: docs`; `optimize-prompt` sends `target` + `report`).
  - `POST /api/ai/plan` -> `{ plan_digest, input_files, total_bytes, prompt_bytes, estimated_input_tokens, quota_impact, cache_key, cache_hit, ai_calls_needed }`.
  - `POST /api/ai/propose` (disabled unless `ai_opt_in` checked; sends `ai_opt_in: true`, `expected_plan_digest`) -> advisory read-only proposal/diff.
  - `POST /api/ai/validate-proposal` `{ proposal }` -> `{ valid, target_path, target_policy, before_sha256, after_sha256, confirmation_digest, errors, warnings, requires_strip_confirmation, diff }`.
- **Controlled Fixed-Case A/B Benchmark:** Baseline JSON, Candidate JSON, optional Cases JSON, sample fixture loader -> `POST /api/benchmark/compare` `{ baseline, candidate, cases? }` -> renders `control_env`, `n`, `status_deltas` (`E`/`M`/`U`/`NA`/`AU`/`A`), `evidence_coverage_*`, `cost_deltas`, `regressions[]`, and fail-closed inline banner on `AB_CONTROL_MISMATCH` / `AB_CASE_SET_MISMATCH` / `INVALID_BENCHMARK_BUNDLE`.

## 4. Verification Plan
1. `test_07`: All 5 static assets + `/` return 200 with strict `CSP_HEADER` + `nosniff`; unauth returns 401; traversal/`server.py`/`unknown.js` return 404; HTML script order & `data-view="ai"`; static audit asserts ZERO `innerHTML`/`outerHTML`/`insertAdjacentHTML`/`eval(`/ `new Function(`/inline `<script>`/inline `on*=`; new JS modules each `<= 350` lines.
2. `test_08`: E2E loopback HTTP checks for flowchart/validate/render-diff/save (+ `409 READ_ONLY_DERIVED_WORKFLOW`), profile/preview/apply (+ strip warning `409`), onboard/preview, agents (`claude` preview ok with `precedence_chain`, deploy `403 UNVERIFIED_HARNESS`), ai/plan, ai/propose (`403 AI_OPT_IN_REQUIRED`), ai/validate-proposal, benchmark/compare (200 + `422 AB_CONTROL_MISMATCH`).
3. `test_09`: Executable nonvisual frontend smoke suite via zero-dependency Node.js (`node` built-in `vm` + lightweight fake DOM/event/fetch shim) loading `flowchart.js`, `d3_views.js`, and `ai_views.js`, invoking exported renders & control handlers to assert: (a) Flowchart SVG nodes + synthetic `policy_ref` badges excluded from serialized graph + Node Inspector + `save` binds `expected_source_sha256` & `register_in_catalog: true`; (b) Profile Designer serializer omits empty disallowed keys + `confirm_strip_warnings` checkbox gates `apply`; (c) Onboarding `apply` binds `expected_before_hashes`; (d) Adapter `deploy` disabled when `!one_click_switch_allowed`, `(agent, scope, project_dir)` backup keying, `expected_before_sha256` + `confirm_first_takeover` binding; (e) AI-min `ai_opt_in` default unchecked gating `propose`, aligned `plan`->`propose` payloads + `expected_plan_digest` binding, and inline `AB_CONTROL_MISMATCH` banner rendering.
4. Per-file `node --check` on every `agc_studio/static/*.js`, `wc -l`, empty `git diff -- agc_core/`.
5. Full isolated `unittest` suite (`env -u AGC_HOME -u CODEX_HOME -u OMP_AGENT_DIR -u OMP_HOME -u CLAUDE_CONFIG_DIR HOME=<tmp> TMPDIR=<tmp> python3 -m unittest discover -s tests -v`), 100% pass.
6. Gate 2 whole-branch L2 Pre-PR Review via `kimi_k31_pro_high` and §5 ledger recording.
