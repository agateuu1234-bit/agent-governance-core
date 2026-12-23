# WP-EFF-02A Implementation Plan — Minimal Governance Overhead Reduction

- **Work Package:** `WP-EFF-02A` (`work_class: development`, `domains: ["software-engineering"]`, `harness: agy`)
- **Workflow Level:** **`W2 — Standard`** (`workflow-routing` §2–§3)
- **Snapshot:** `.agc/tasks/wp-eff-02a.json`
- **Source Requirements:** User authorization for `WP-EFF-02A` following `docs/WP_EFF_01A_OVERHEAD_AUDIT_AND_TRACE_ANALYSIS.md` and `docs/WP_EFF_01B_MINIMAL_VALIDATION_AND_EFF02_PROPOSAL.md` (`docs/wp-eff-01b-minimal-validation @ 663e5fb`, PR #17).
- **Branches & Repository Separation:**
  - `Prj_AGC`: `feat/wp-eff-02a-minimal-overhead` (branched from `docs/wp-eff-01b-minimal-validation @ 663e5fb`; generic AGC CLI + shared integration skill + tests + evidence/proposals).
  - `<PERSONAL_GOV_REPO>`: `feat/wp-eff-02a-governance-loading` in an isolated temporary worktree from `main @ b6657dc` (personal `review-routing` / `workflow-routing` loading & deduplication policies ONLY; never touch live checkout).
- **Strict Boundaries:** Zero auto-merge, zero live deployment (`v0.6-d4a8d47`, `Catalog v1`, central skills, live global `GEMINI.md`/`AGENTS.md`, `COMMON_RULES.md`, `overlays/*.md`, `review-models.yaml`, `settings.json`, `config.toml`, `auth.json` remain untouched), `$0.00` incremental cash spend, zero ChatGPT calls for routine overhead experiments, no 4-path allowlist, no OMP Trace Adapter, and no D3 / Workflow Designer / AI Intelligence work.

---

## 1. Requirement Mapping & Acceptance Criteria

| Req # | Authorized Scope | Target Asset(s) | Measurable Acceptance Criteria |
|---|---|---|---|
| **1** | **AGC CLI Compact Output (`--compact`)** | `agc_core/resolver.py`, `agc_core/cli.py`, `tests/test_resolver.py`, `tests/test_wrapper.py`, `tests/test_analytics.py` | `resolve --compact` emits minified JSON retaining all governance decision fields (`status`, `compact: true`, `task_id`, classification, `catalog_schema`, `governance_mode`, `profile_id`, `profile_sha256` when non-null, `policy_docs`, `workflows`, `required_skills`, `selected_skills`, compact `optional_skills`, `is_authorization_or_pass: false`). `load --compact` emits minified JSON retaining `status`, `compact: true`, `task_id`, classification, `catalog_schema`, `governance_mode`, `profile_id`, `profile_sha256` (when non-null), `integrity_ok`, `governance_current`, `policy_docs` (when present in `load_state` output), `workflows`, `required_skills`, `selected_skills`, harness/rebound fields, `is_authorization_or_pass: false`, and all non-empty drift/diff fields (without inventing `optional_skills`, which belong to `resolve` only). Default output (without `--compact`), `--save` full snapshot, exit codes (`0/1/2/3`), wrapper-level pre-CLI bootstrap errors, permission errors, and fail-closed guards remain 100% unchanged. Analytics (`analyze_trace`) never fabricates `E`/`aligned` when asset hashes are absent in `--compact`, retaining `U`/`AU` conservatively while preserving `profile_sha256`-based `version_mismatch` detection. |
| **2** | **Reviewer Manifest & Stage Resource Loading** | `<PERSONAL_GOV_REPO>/skills/review-routing/SKILL.md`, `skills/workflow-routing/SKILL.md`, `tests/test_assemble_entries.py` | Personal governance clarifies: `review-models.yaml` is read on demand immediately before actual independent review (not preloaded at normal task startup); optional Superpowers skills load per applicable stage; valid, undrifted, continuously in-context configs are not mechanically re-read; full current `review-routing` + manifest remain mandatory before any review. `Catalog v1` `required_skills` are NOT converted to `optional`; Reviewer Priority, independence, budgets, fallback, and escalation remain unchanged. |
| **3** | **Deduplication Without Static Cache Claims** | `skills/agc-integration/SKILL.md` (`0.2.3`), `<PERSONAL_GOV_REPO>/skills/workflow-routing/SKILL.md` | Clarifies continuous-session deduplication reusing existing Skip Gate / Recovery Precedence without introducing a parallel rules engine or static cache markers; preserves full compaction, task-change, session-switch, cross-harness handoff, drift, and uncertain-continuity recovery. |
| **4** | **Global Entry Slimming Analysis Only** | `docs/VERIFICATION_WP_EFF_02A.md` | Audits real duplication across `COMMON_RULES.md`, `overlays/*.md`, and `skills/agc-integration/SKILL.md` and delivers a concrete minimal diff proposal **only** (no production edits to `COMMON_RULES.md`, `overlays/*.md`, `GEMINI.md`, or `AGENTS.*.md`). |
| **5** | **Strict Boundaries & Docs Sync** | PR #17 (`docs/wp-eff-01b-minimal-validation`), `protected_sha256_{before,after}.json` | `WP-EFF-01A/01B` docs sync PR opened cleanly without reopening historical gates; `19/19` protected baseline assets verified byte-identical before & after. |
| **6** | **Verification, Tokenizer & Isolated Arm C Re-test** | `omp toks`, isolated `/tmp/wp-eff-02a-eval/` OMP `kimi-code/kimi-for-coding` (`--thinking low`), `EFF02A-PLAN`, `EFF02A-AGC-PREPR`, `EFF02A-GOV-PREPR` | Full unit suite (`78+` tests) passes; `omp toks` (`kimi-k2`, `o200k_base`, `claude-v3`) measures exact byte & token deltas; `n=1` isolated Arm C re-test passes `33/33` hidden cases + `unittest` with `review-models.yaml` unread (`null`), explicit `n=1` caveat, and separate L2 Pre-PR `PASS` PRs on both repos. |

---

## 2. Technical Design

### 2.1 `agc_core/resolver.py` & `agc_core/cli.py` (`--compact`)

Keep `resolve_task(...)` and `load_state(...)` return structures, `--save` full `.agc/tasks/<task_id>.json` persistence, SHA-256 verification, harness checks, exit codes (`0/1/2/3`), and `AgcBlockedError` behavior completely unchanged. Add pure projection helpers:

1. `_compact_asset_ref(ref)`: emits `{"name": ref["name"], "path": ref["path"]}` (omits `version`, `source_root`, `rel_path`, `sha256`, `package_sha256`).
2. `_compact_policy_doc(doc)`: emits `{"id": doc["id"], "required": doc["required"], "exists": doc["exists"], "path": doc["path"]}` plus `"label"` only when distinct from `id`.
3. `_compact_optional_skill(item)`: always emits `"name"`, `"path"`; emits `"description"` when non-empty; emits `"domains"`, `"tags"`, `"requires"` only when non-empty; emits `"harness_compatibility"` only when `!= "undeclared"`; emits `"integrity_ok": false` only when `False`. Omits hashes, `ownership`, `source_root`, `rel_path`, `compatible_harnesses`, empty lists, and default `true`/`"undeclared"` boilerplate.
4. `compact_resolve_payload(payload)`: when `status == "RESOLVED"`, emits minified JSON (`separators=(",", ":")`) with `"compact": True`, core task/profile metadata (`task_id`, `work_class` when non-null, `classification_field`/`classification_value` when non-null and not redundant with `legacy_v1` `work_class`, non-empty `domains`, `harness`/`workspace` when present, `catalog_schema`, `governance_mode`, `profile_id` and `profile_sha256` when non-null), explicit list fields `"policy_docs"`, `"workflows"`, `"required_skills"`, `"selected_skills"`, `"optional_skills"` (retained as lists even when empty so consumers and `analytics.py` always observe consistent keys), `"fallback_used"`, `"is_authorization_or_pass": False`, `"available_skills_count"`, and `"unresolved_optional_skills"` when non-empty. Omit redundant `note` prose and empty optional-skill boilerplate.
5. `compact_load_payload(payload)`: when `status in {"LOADED", "DRIFTED"}`, flattens `state` into top-level `"compact": True` output (eliminating nested duplicate `state` and duplicate `workflows`), retains core task/profile metadata including `"profile_sha256"` from `state` when non-null, retains `"policy_docs"` whenever present in `payload`/`state` (always present on `LOADED`, omitted only on early-return `DRIFTED` where `load_state` itself omits it), retains `"workflows"`, `"required_skills"`, `"selected_skills"` as compact refs (explicitly scoping `optional_skills` to `resolve` only, since snapshots and `load_state` neither persist nor return `optional_skills`), retains harness/rebound metadata when meaningful, and preserves **all** non-empty drift/diff keys (`drifted`, `profile_drifted`, `policy_docs_drifted`, `missing_*`, `extra_*`, `path_drifted`, `version_drifted`) verbatim.
6. Error / `BLOCKED` / `INVALID_TASK_INPUT` payloads from `agc_core` CLI (`cli.py`) retain all fields and exit codes unchanged, serialized compactly when `--compact` is parsed. Pre-CLI wrapper bootstrap errors in `examples/integrations/agc-wrapper.py` (such as `PERMISSION_DENIED` on `INSTALL_MANIFEST.json`, `MISSING_INSTALL_MANIFEST`, `MISSING_AGC_CURRENT_RELEASE` before `cli.main()` runs) are explicitly exempted and keep their existing `indent=2` JSON output untouched so wrapper bootstrap/permission handling remains 100% unchanged; tests will cover both wrapper-level `PERMISSION_DENIED` and core-originated `BLOCKED`/`ERROR`.

### 2.2 Analytics Evidence Integrity (`agc_core/analytics.py` Compatibility)

Verify (and keep without weakening) that when `analyze_trace` inspects a trace containing `resolve --compact` or `load --compact`:
- `policy_docs` remains an explicit list (`[]` when empty), so `policy_docs_known` stays `True` when applicable, while omitted asset `sha256` on `workflows`/`required_skills`/`selected_skills` causes `_verify_resolved_asset_hashes` to return `"unverifiable"` and `_assess_historical_correlation` (when `--library` is supplied) to conservatively return `"unverified_content_version"` (`U`, `HISTORICAL_GOVERNANCE_UNVERIFIED`) rather than fabricating `"aligned"` (`E`).
- Retained `"profile_sha256"` (for `agc-profile/v1` profiles) allows `_has_correlation_mismatch` to continue detecting same-`profile_id` / different-hash `version_mismatch` (`U`, `GOVERNANCE_VERSION_MISMATCH`) identically.
- Without `--library`, correlation continues returning `"not_provided"` (`NA`).
- `task_mismatch` (`AU`), Layer A read checks (`E`/`M`), `fail_closed_on_blocked_or_drifted`, and `cross_harness_reverification` continue functioning identically.

### 2.3 `skills/agc-integration/SKILL.md` (`v0.2.2 -> v0.2.3`)

- Add concise continuous-session deduplication guidance in Section 1 (avoid identical re-`resolve`/`load`/`discover` calls and mechanical re-reads of valid, undrifted in-context governance docs during continuous unchanged steps; never rely on static cache markers; Recovery Precedence unchanged).
- Document optional `--compact` on `resolve` and `load` in Sections 2 and 4 while explicitly stating default full JSON and full `--save` snapshots remain unchanged.

### 2.4 `<PERSONAL_GOV_REPO>` (`feat/wp-eff-02a-governance-loading` in Isolated Worktree)

- `skills/review-routing/SKILL.md` (§3): explicitly specify reading `review-models.yaml` on demand immediately prior to an actual independent review (not preloaded at normal task startup, not mechanically re-read while valid/undrifted/in-context, full current manifest mandatory before any review).
- `skills/workflow-routing/SKILL.md` (§§3–4, §6): explicitly clarify on-demand loading of optional Superpowers skills per stage, continuous-session deduplication without static cache markers, and unchanged full compaction/handoff/drift recovery.
- `tests/test_assemble_entries.py`: add regression assertions verifying the new clauses and confirming `COMMON_RULES.md`, `overlays/*.md`, `GEMINI.md`, `AGENTS.codex.md`, `AGENTS.omp.md`, and `review-models.yaml` remain unchanged.

---

## 3. Verification & Independent Review Plan

1. **TDD Red -> Green:** Write tests first in `tests/test_resolver.py`, `tests/test_wrapper.py`, `tests/test_analytics.py` (`Prj_AGC`) and `tests/test_assemble_entries.py` (`Prj_Review` worktree), confirm Red, implement, then run full regression (`python3 -m unittest discover -s tests -v`).
2. **Measurements:** Run `omp toks` (`kimi-k2`, `o200k_base`, `claude-v3`) on before/after CLI outputs and edited skills; run `1` isolated OMP Arm C re-test (`kimi-code/kimi-for-coding`, `--thinking low`, T1 `duration_util.py` + `33`-case hidden grader, `$0.00` cash, `0` ChatGPT calls).
3. **Independent Reviews & PRs:**
   - `EFF02A-PLAN` (`L2`) before implementation.
   - `EFF02A-AGC-PREPR` (`L2`) before opening `Prj_AGC` candidate PR.
   - `EFF02A-GOV-PREPR` (`L2`) before opening `<PERSONAL_GOV_REPO>` candidate PR.
   - Deliver both PRs unmerged and un-deployed, verify `19/19` protected baseline assets unchanged, and `STOP`.
