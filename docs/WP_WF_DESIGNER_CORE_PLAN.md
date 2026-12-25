# Plan: `WP-WF-DESIGNER-CORE` — Workflow Designer Manual Foundation

- **Base commit:** `06fb8684ee5818e761b51dedd1dfe81202855e52` (`origin/main`)
- **Branch:** `feat/wp-wf-designer-core` (isolated clone)
- **Tier / Gates:** `W2` — L2 Plan Review (`R1–R2`), L2 Pre-PR Review (`R1–R2`)
- **References:** `ROADMAP.md` ("Workflow Designer Manual Foundation"), `docs/TRACK_D0_ARCHITECTURE_AND_REUSE.md` §§6.1, 6.2, 10.3

## 1. Scope & Non-Goals
- **In scope:** Pure Python `>= 3.11` stdlib backend (`agc_core`), CLI (`agc workflow ...`), Studio HTTP backend API (`agc_studio/workflow_api.py` + minimal registration in `agc_studio/server.py`), and isolated tests (`tests/test_workflow_graph.py`).
- **Explicit non-goals (MUST NOT touch):** `agc_studio/static/*` (HTML/CSS/JS), `agc_core/config_adapter.py`, `agc_core/resolver.py` (read raw catalog/profile metadata in workflow helper without changing resolver), root workspace, `~/.local/share/agc`, `~/.agents/skills`, global configs. Zero AI calls, zero third-party deps, zero daemons/hooks, zero pushes/PRs/merges.

## 2. Architecture & Acyclic Import DAG
All new modules target `<= 350` physical LOC and `max CC <= 15` per function, zero circular imports:
1. `agc_core/workflow_graph.py` — schema constants (`agc-workflow-graph/v1`), ID/structure normalization, `canonical_graph_sha256`, deterministic Markdown parser (`parse_markdown_workflow`), trusted-root file confinement helper, and library loader (`load_workflow_flowchart`, `load_workflow_context`). Imports only stdlib + `.resolver`.
2. `agc_core/workflow_checks.py` — all 8 deterministic structural checks (`validate_workflow_graph` + Tarjan SCC loop/escape checker + separate `CIRCULAR_SKILL_DEPENDENCY` detection + explicit `checks_skipped` when bundle/source absent). Imports only stdlib + `.resolver` + `.workflow_graph`.
3. `agc_core/workflow_compiler.py` — deterministic `SKILL.md` renderer (`render_workflow_markdown`), read-only diff preview (`preview_structured_workflow_save`), and locked multi-file transactional save with rollback (`save_structured_workflow`). Imports only stdlib + `.resolver` + `.skills_manager` (`_library_write_lock`) + `.workflow_graph` + `.workflow_checks`.
4. `agc_core/cli.py` + `agc_core/__init__.py` — minimal `workflow` subcommand registration, helper dispatch, and public exports.
5. `agc_studio/workflow_api.py` — Studio handlers + strict request validation + trusted-root confinement + mandatory `register_in_catalog=True` on save. Imports only stdlib + `agc_core`.
6. `agc_studio/server.py` — minimal route registration (`MUTATION_ENDPOINTS`, `STATUS_MAP`, GET/POST dispatch).

## 3. Schema (`agc-workflow-graph/v1`) & Single-Authority Invariant
- **Top-level fields:** `schema` (`"agc-workflow-graph/v1"`), `workflow_id`, `name`, `description`, `version`, `kind`, `domains`, `work_classes`, `authority_mode` (`"derived_from_markdown"` | `"structured_ssot"`), `layer` (`"declared"`), `source_path`, `source_sha256`, `lossless_editable` (`bool`), `non_overridable` (`bool`), `required_harnesses`, `required_tools`, `required_gates`, `policy_refs` (`list[str]`), `nodes`, `edges`, `undefined_branches`, `parse_warnings`.
- **Node types (`nodes[]`, exact 7):** `start`, `stage`, `decision`, `skill_ref`, `sub_workflow`, `review_gate`, `end`. Fields: `id`, `type`, `label`, `ref_id`, `max_rounds`, `exit_condition`, `non_overridable`, `outcome`, `policy_refs`, `required_tools`, `required_harnesses`, `source_ref` (`{file, line, end_line, sha256}`), `provenance` (`"explicit"` | `"inferred"`).
- **Edge kinds (`edges[]`, exact 5):** `sequence`, `branch`, `loop_back`, `return`, `fallback`. Fields: `from`, `to`, `kind`, `condition`, `label`, `bounded`, `max_rounds`, `exit_condition`, `source_ref`.
- **Two distinct digests:**
  - `source_sha256`: raw bytes SHA-256 of the authoritative source file on disk (`SKILL.md` for derived, `workflow.graph.json` for structured).
  - `canonical_graph_sha256(graph)`: SHA-256 over canonical sorted JSON **including** `authority_mode` and `lossless_editable` (so authority semantics are integrity-bound), excluding only volatile metadata (`source_path`, `source_sha256`, `compiled_markdown_sha256`, `compiled_markdown_stale`, `stale`, `is_new`, `parse_warnings`, `source_ref`).
- **Single-authority rules:**
  - *Existing Markdown (`derived_from_markdown`):* `SKILL.md` is the sole SSOT; `lossless_editable=False`. Direct save/overwrite fails closed with `READ_ONLY_DERIVED_WORKFLOW` (`409`). If a persisted derived snapshot exists at `<lib>/.agc-derived/workflows/<id>.graph.json` (read-only lookup; never auto-created on GET) or the caller supplies `expected_source_sha256` / candidate `source_sha256`, any raw-file SHA drift flags `STALE_GRAPH`.
  - *Structured (`structured_ssot`):* `<lib>/workflows/<id>/workflow.graph.json` is the sole SSOT (`lossless_editable=True`). Compiles deterministically to `<lib>/workflows/<id>/SKILL.md` with YAML frontmatter + `<!-- AGC:GENERATED_FROM workflow.graph.json sha256=<canonical_sha256> -->`. Staleness compares **both** the provenance marker AND `sha256(full_skill_md_bytes) == sha256(render_workflow_markdown(graph).encode("utf-8"))`, so body edits preserving the marker still trigger `STALE_GRAPH`.

## 4. Deterministic Markdown Parser (`parse_markdown_workflow`)
- Computes `sha256_file(md_path)` and locates frontmatter closing `---` so body line numbers are exact 1-indexed.
- **Explicit syntax only (zero fabricated sequencing):**
  - Ordered numbered stages (`1. ...`, `2. ...`) emit sequential `stage` nodes linked in stated order, wrapped with `start -> stage_1` and `stage_N -> end` (`provenance: "inferred"` on implicit wrappers, exact line span on every stage node).
  - Inline backticked known skills or `skill: <id>` inside a stage attach as `skill_ref` nodes linked directly from that **owning stage** (never relocated after all stages; e.g., `code-verify` stays linked from stage 3 in `development-workflow/SKILL.md`). Frontmatter `required_skills` not referenced in body link from `start` as explicit metadata refs.
  - Explicit `workflow: <id>` / `sub-workflow: <id>` emit `sub_workflow` nodes; `If`/`When`/`Decision:` emit `decision`; review-gate lines (`review gate`, `independent review`, `L1`/`L2`/`L3`, `non-overridable`) emit `review_gate`; `On PASS:`, `On FAIL:`, `Otherwise:`, `Else:`, `If ... -> ...` emit typed `branch`/`fallback` edges; `loop back`/`retry`/`repeat` with `max N rounds`/`MAX_ROUNDS` emit `loop_back`.
  - **Honesty invariant:** Unstructured prose-only or empty Markdown emits NO invented stage chain or end edge; it records a `parse_warnings` entry (`"unstructured_markdown_no_explicit_flow"`). Any `decision`/`review_gate` lacking 2 valid distinct outgoing branches records an `undefined_branches[]` item (`needs_confirmation: True`, `source_ref`) instead of fabricating an edge.

## 5. Eight Deterministic Structural Checks (`validate_workflow_graph`)
Accepts `graph`, optional `catalog`, `profile`, `baseline_graph`, `trusted_roots`, `source_file`, `expected_source_sha256`, `expected_harness`, `available_tools`. Returns `{schema: "agc-workflow-validation/v1", status: "VALID"|"VALID_PARTIAL"|"INVALID", valid: bool, partial: bool, is_authorization_or_pass: False, workflow_id, checks_run, checks_skipped, errors, warnings, summary: {error_count, warning_count, by_code}}`. When `catalog`/`profile`/`source_file` is absent (e.g., standalone `agc workflow validate --graph`), affected checks appear in `checks_skipped` and status is `VALID_PARTIAL` (never unqualified `VALID`).
1. **`MISSING_REF`:** Missing `skill_ref` in `catalog.skills`, missing `sub_workflow` in `catalog.workflows`, missing `policy_refs` ID in `profile.policy_docs`, missing on-disk file inside `trusted_roots`, or dangling edge `from`/`to` node ID.
2. **`UNBOUNDED_LOOP` (distinct from `CIRCULAR_SKILL_DEPENDENCY`):**
   - Tarjan SCC over graph edges detects self-loops and multi-node cycles. A non-trivial SCC is valid ONLY if: (a) it contains `>= 1` explicit `loop_back` edge; (b) EVERY `loop_back` edge in the SCC has explicit `max_rounds > 0` (`int`, not `bool`) and non-empty `exit_condition` (may inherit from its unambiguous source node only when the edge omits it; conflicting edge vs node bounds fail `UNBOUNDED_LOOP`); and (c) at least one edge exits the SCC to a node that can reach an `end` node or `return` edge (reverse BFS).
   - Separate dependency-cycle DFS over `catalog.skills[s].requires` and `sub_workflow` edges emits `CIRCULAR_SKILL_DEPENDENCY`.
3. **`UNREACHABLE_NODE`:** Missing `start` node; nodes unreachable from `start`; non-terminal nodes (not `end`, no outgoing `return`) unable to reach any `end` or `return`.
4. **`MISSING_BRANCH`:** `decision`/`review_gate` nodes require `>= 2` outgoing edges with `kind in {"branch", "fallback", "loop_back", "return"}` (plain `sequence` does not count) and **distinct normalized non-empty conditions** (or explicit `fallback`); duplicate conditions (e.g., two `PASS` edges) or any `undefined_branches[]` item fail `MISSING_BRANCH`.
5. **`DUPLICATE_NAME`:** Duplicate `node.id` within `nodes[]` (preserved during normalization, never dropped); more than one `start` node; workflow `workflow_id` colliding on create (`is_new`) or mismatched canonical path with another catalog workflow; display `name` colliding with a different `workflow_id`.
6. **`NON_OVERRIDABLE_CONFLICT`:** `load_workflow_context` reads optional raw metadata from `catalog.json` (`non_overridable`, `required_gates`) and `profile.json` (`non_overridable`, `non_overridable_gates`, `required_gates`, `required_skills`) without altering `resolver.py`. Checks dropped/disabled required gates/skills, clearing `non_overridable: False` against catalog/profile/`baseline_graph`, and any bypass path from `start` to a normal `end` (`outcome` not in `{"abort", "blocked"}`) when removing a `non_overridable` `review_gate`.
7. **`CAPABILITY_MISMATCH`:** Normalized `expected_harness` vs workflow/node `required_harnesses` and referenced skill `compatible_harnesses`; workflow `required_harnesses` incompatible with node or referenced skill compatibility; `available_tools` (when provided) missing workflow/node `required_tools`.
8. **`STALE_GRAPH`:** Live SHA-256 of trusted-root-resolved source file vs `source_sha256`, `expected_source_sha256`, and `source_ref.sha256`; missing source file; for `structured_ssot`, mismatch of provenance marker OR full rendered `SKILL.md` bytes vs `render_workflow_markdown(graph)`.

Note: `normalize_workflow_graph` preserves duplicate IDs and dangling edges for reporting; only malformed non-graph payloads or unknown node/edge types raise `INVALID_WORKFLOW_GRAPH` (`code=2`).

## 6. Path Confinement, Multi-File Transactional Save & Catalog v1/v2
- **Confinement (read & write):** Candidate-supplied `source_path`, `source_ref.file`, and referenced paths are **never** `stat()`/hashed directly as arbitrary absolute paths. All filesystem reads resolve strictly through `trusted_roots` via `resolve_safe_path` (rejecting absolute paths outside trusted roots, `..`, broken/escaping symlinks, and non-regular files with `PATH_TRAVERSAL_BLOCKED` / `UNSAFE_SYMLINK` `403`).
- **`render_workflow_markdown(graph)`:** Deterministic frontmatter + `AGC:GENERATED_FROM` header + `Stages`, `Decisions & Branches`, `Review Gates`, `Loops & Return Paths`, `Referenced Skills & Sub-Workflows`, `Termination`, and footer.
- **`preview_structured_workflow_save(...)`:** Validates `workflow_id` (`WORKFLOW_ID_RE`, no `..`) and confines writes to `workflows/<wf_id>/`. Blocks existing MD-only workflows (`READ_ONLY_DERIVED_WORKFLOW`, `409`), checks optimistic `expected_source_sha256` (`STALE_GRAPH`, `409`), prepares `catalog.json` update preserving all unrelated fields (`kind: "domain-workflow"` for `v1` with default `work_classes`/`domains`; `kind: "workflow"` for `v2`), validates against live catalog/profile/`baseline_graph`, and returns unified diffs with zero writes.
- **`save_structured_workflow(...)`:** Acquires `_library_write_lock(lib_dir)`, re-runs preview inside lock, fails closed on validation errors (`WORKFLOW_VALIDATION_FAILED`, `code=2`). Transaction order: (1) write temp files for `workflow.graph.json`, `SKILL.md`, and `catalog.json` (if modified); (2) copy pre-existing targets into `<lib>/.agc-backups/workflows/<wf_id>/<rev_id>/`; (3) apply `os.replace` sequentially tracking applied targets; (4) on any `OSError`, rollback already-replaced targets in reverse order (restore backup or unlink new file), clean leftover temps, and raise `STATE_IO_ERROR` (preserving backup path if rollback itself errors).

## 7. CLI & Studio Backend API
- **CLI (`agc workflow`):**
  - `workflow graph --workflow <id> [--validate] [--harness <h>] [--tools <csv>] [--compact]` (`--library` required; exit `0`/`2`/`1`).
  - `workflow validate (--graph <path> | --workflow <id>) [--harness <h>] [--tools <csv>]` (`--library` required only for `--workflow`; without `--library` returns `VALID_PARTIAL` + `checks_skipped`; exit `0`/`2`/`1`).
  - `workflow render-md --graph <path> [--out <path>]` (renders Markdown preview or atomic write + diff).
- **Studio API (`agc_studio/workflow_api.py` + `agc_studio/server.py`, NO `static/*` edits):**
  - `GET /api/workflows/<id>/flowchart` — graph + `authority_mode`, `lossless_editable`, `stale`, and live 8-check validation.
  - `POST /api/workflows/validate` — read-only candidate validation against live catalog/profile (`trusted_roots` enforced).
  - `POST /api/workflows/render-diff` — read-only diff + validation preview (`409 READ_ONLY_DERIVED_WORKFLOW` on MD-only workflows).
  - `POST /api/workflows/save` — registered in `MUTATION_ENDPOINTS` (Host, Auth, CSRF, Origin, `MAX_BODY_BYTES`, shutdown drain); always registers in catalog (`register_in_catalog=False` rejected with `400`).
  - `STATUS_MAP` additions: `READ_ONLY_DERIVED_WORKFLOW: 409`, `STALE_GRAPH: 409`, `WORKFLOW_VALIDATION_FAILED: 422`, `INVALID_WORKFLOW_GRAPH: 422`, `INVALID_WORKFLOW_ID: 422`.

## 8. Verification Plan
1. **Isolated `tests/test_workflow_graph.py`:**
   - Real `examples/library/workflows/*/SKILL.md` parsing (inline `code-verify` attached to stage 3, 0-error validation, exact 1-indexed `source_ref`).
   - Honesty invariant (`On PASS`-only `review_gate` -> `undefined_branches` + `MISSING_BRANCH`; empty/prose-only -> no fabricated stage chain).
   - All 8 checks positive & negative: `MISSING_REF` (incl. `policy_refs`), `UNBOUNDED_LOOP` (multi-back-edge SCC, conflicting/missing bounds, non-terminating escape) vs valid bounded retry loop vs `CIRCULAR_SKILL_DEPENDENCY`, `UNREACHABLE_NODE` + missing/multiple `start`, `MISSING_BRANCH` (incl. duplicate `PASS` conditions & plain `sequence` edges), `DUPLICATE_NAME`, `NON_OVERRIDABLE_CONFLICT` (profile/catalog/baseline bypass & drop), `CAPABILITY_MISMATCH`, `STALE_GRAPH` (derived snapshot/candidate SHA drift & marker-preserving compiled MD body edit).
   - Single-authority, transactionality & compatibility: `structured_ssot` round-trip in both `catalog v1` and `v2`, stale SHA `409`, MD-only `READ_ONLY_DERIVED_WORKFLOW` `409`, injected mid-save `OSError` rollback verification, `LIBRARY_LOCK_BUSY` contention, and standalone CLI `VALID_PARTIAL` + `checks_skipped`.
   - CLI `agc workflow graph|validate|render-md` exit codes `0`/`1`/`2` and `--compact`.
   - Studio `/api/workflows/*` through real `StudioHTTPServer` dispatch: unauthenticated (`401`), bad `Host` (`403`), missing CSRF (`403`), disallowed `Origin` (`403`) vs missing `Origin` with valid CSRF (allowed per existing `server.py:325-334`), oversized body `MAX_BODY_BYTES` (`400`), absolute-path / `..` / symlink-escape candidate paths (`403`), `READ_ONLY_DERIVED_WORKFLOW` / `STALE_GRAPH` (`409`), invalid workflow (`422`), valid save (`200`) + reload as `structured_ssot`.
2. **Full isolated suite:** `env -u AGC_HOME -u CODEX_HOME HOME=<tmp> TMPDIR=<tmp> python3 -m unittest discover -s tests -v` (`100%` pass).
3. **AST quality & scope audit vs `06fb868`:** Verify new modules `<= 350 LOC`, `max CC <= 15`, zero circular imports, and empty diff on `agc_studio/static`, `agc_core/config_adapter.py`, and `agc_core/resolver.py`.
4. **Gates:** Commit plan -> Gate 1 L2 Plan Review R2 (`kimi_k31_pro_high`) -> implement -> verify -> commit -> Gate 2 L2 Pre-PR Review (`kimi_k31_pro_high`). Record full §5 ledger before deleting raw captures.
