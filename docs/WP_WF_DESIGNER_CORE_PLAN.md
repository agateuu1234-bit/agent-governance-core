# Plan: `WP-WF-DESIGNER-CORE` — Workflow Designer Manual Foundation

- **Base commit:** `06fb8684ee5818e761b51dedd1dfe81202855e52` (`origin/main`)
- **Branch:** `feat/wp-wf-designer-core` (isolated clone)
- **Tier / Gates:** `W2` — L2 Plan Review (`R1–R2`), L2 Pre-PR Review (`R1–R2`)
- **References:** `ROADMAP.md` ("Workflow Designer Manual Foundation"), `docs/TRACK_D0_ARCHITECTURE_AND_REUSE.md` §§8.1, 8.3, 8.4, 9, 10.3

## 1. Scope & Non-Goals
- **In scope:** Pure Python `>= 3.11` stdlib backend (`agc_core`), CLI (`agc workflow ...`), Studio HTTP backend API (`agc_studio/workflow_api.py` + minimal registration in `agc_studio/server.py`), and isolated tests (`tests/test_workflow_graph.py`).
- **Explicit non-goals (MUST NOT touch):** `agc_studio/static/*` (HTML/CSS/JS), `agc_core/config_adapter.py`, root workspace, `~/.local/share/agc`, `~/.agents/skills`, global configs. Zero AI calls, zero third-party deps, zero daemons/hooks, zero pushes/PRs/merges.

## 2. Architecture & Acyclic Import DAG
All new modules target `<= 350` physical LOC and `max CC <= 15` per function, with zero circular imports:
1. `agc_core/workflow_graph.py` — schema constants (`agc-workflow-graph/v1`), ID/structure normalization, `canonical_graph_sha256`, deterministic Markdown parser (`parse_markdown_workflow`), and library loader (`load_workflow_flowchart`). Imports only stdlib + `.resolver`.
2. `agc_core/workflow_checks.py` — all 8 deterministic structural checks (`validate_workflow_graph` + separate `CIRCULAR_SKILL_DEPENDENCY` detection). Imports only stdlib + `.resolver` + `.workflow_graph`.
3. `agc_core/workflow_compiler.py` — deterministic `SKILL.md` renderer (`render_workflow_markdown`), read-only diff preview (`preview_structured_workflow_save`), and locked atomic save + optional `catalog.json` registration (`save_structured_workflow`). Imports only stdlib + `.resolver` + `.skills_manager` (`_library_write_lock`, `_write_json_atomic`) + `.workflow_graph` + `.workflow_checks`.
4. `agc_core/cli.py` + `agc_core/__init__.py` — minimal `workflow` subcommand registration and helper dispatch + public exports.
5. `agc_studio/workflow_api.py` — Studio handler functions + strict request-body validation. Imports only stdlib + `agc_core`.
6. `agc_studio/server.py` — minimal route registration (`MUTATION_ENDPOINTS`, `STATUS_MAP`, GET/POST dispatch).

## 3. Schema (`agc-workflow-graph/v1`) & Single-Authority Invariant
- **Top-level fields:** `schema` (`"agc-workflow-graph/v1"`), `workflow_id`, `name`, `description`, `version`, `kind`, `domains`, `work_classes`, `authority_mode` (`"derived_from_markdown"` | `"structured_ssot"`), `layer` (`"declared"`), `source_path`, `source_sha256`, `lossless_editable` (`bool`), `non_overridable` (`bool`), `required_harnesses`, `required_tools`, `required_gates`, `nodes`, `edges`, `undefined_branches`.
- **Node types (`nodes[]`):** `start`, `stage`, `decision`, `skill_ref`, `sub_workflow`, `review_gate`, `end`. Fields: `id`, `type`, `label`, `ref_id`, `max_rounds`, `exit_condition`, `non_overridable`, `outcome`, `required_tools`, `required_harnesses`, `source_ref` (`{file, line, end_line, sha256}`), `provenance` (`"explicit"` | `"inferred"`).
- **Edge kinds (`edges[]`):** `sequence`, `branch`, `loop_back`, `return`, `fallback`. Fields: `from`, `to`, `kind`, `condition`, `label`, `bounded`, `max_rounds`, `exit_condition`, `source_ref`.
- **Single-authority rules:**
  - *Existing Markdown workflows (`derived_from_markdown`):* `SKILL.md` is the sole SSOT; graph carries `source_path`, `source_sha256`, `lossless_editable=False`, and per-node/edge `source_ref`. Direct save/overwrite is blocked with `READ_ONLY_DERIVED_WORKFLOW` (`409`). Any MD change triggers `STALE_GRAPH`.
  - *Structured workflows (`structured_ssot`):* `<lib>/workflows/<id>/workflow.graph.json` is the sole SSOT; deterministically compiles to `<lib>/workflows/<id>/SKILL.md` carrying `<!-- AGC:GENERATED_FROM workflow.graph.json sha256=<canonical_sha256> -->` and YAML frontmatter compatible with `parse_frontmatter`. Mismatch/manual edit of compiled `SKILL.md` triggers `STALE_GRAPH`.
- **Canonical digest:** `canonical_graph_sha256(graph)` hashes normalized sorted JSON excluding volatile fields (`source_path`, `source_sha256`, `compiled_markdown_stale`, `stale`, `is_new`, `authority_mode`, `lossless_editable`, `source_ref`).

## 4. Deterministic Markdown Parser (`parse_markdown_workflow`)
- Computes `sha256_file(md_path)`, parses frontmatter end line via `parse_frontmatter` + fence scan so body line numbers are exact 1-indexed.
- Extracts: numbered stages (`1. ...`) and stage headings (`##`/`###`), decisions (`If`/`When`/`Decision:`), review gates (`review gate`, `independent review`, `L1`/`L2`/`L3`, `PASS`/`FAIL`, `non-overridable`), branch directives (`On PASS:`, `On FAIL:`, `Otherwise:`, `Else:`, `If ... -> ...`), loop directives (`loop back`/`retry`/`repeat`, `max N rounds`/`MAX_ROUNDS`, exit condition), explicit skill refs (frontmatter `required_skills`, `skill: <id>`, backticked known skills), and explicit sub-workflow refs (`workflow: <id>`, `sub-workflow: <id>`, backticked known workflows).
- **Honesty invariant (zero hallucinated edges):** If a `decision` or `review_gate` has fewer than 2 explicit outgoing branches, NEVER invent an edge; record an entry in `undefined_branches[]` with `needs_confirmation: True` and `source_ref`, which triggers `MISSING_BRANCH`.
- Empty/prose-only workflows still produce a minimal honest `start` -> `stage`(s) -> `skill_ref`(s) -> `end` chain linked to exact line spans.

## 5. Eight Deterministic Structural Checks (`validate_workflow_graph`)
Returns `{schema: "agc-workflow-validation/v1", status: "VALID"|"INVALID", valid: bool, is_authorization_or_pass: False, workflow_id, checks_run, errors, warnings, summary: {error_count, warning_count, by_code}}`.
1. **`MISSING_REF`:** Missing `skill_ref` in `catalog.skills`, missing `sub_workflow` in `catalog.workflows`, missing `policy_ref` in `profile.policy_docs`, missing on-disk file for referenced asset (when `path` provided), or dangling edge `from`/`to` node ID.
2. **`UNBOUNDED_LOOP` (and distinct `CIRCULAR_SKILL_DEPENDENCY`):**
   - Execution cycles (DFS/SCC across edges + `loop_back`): valid ONLY when explicit `max_rounds > 0` (int, not bool), non-empty `exit_condition`, and an outgoing edge escapes the cycle toward termination; otherwise `UNBOUNDED_LOOP`.
   - Separate dependency-cycle check over `catalog.skills[s].requires` and `sub_workflow` references emits `CIRCULAR_SKILL_DEPENDENCY`.
3. **`UNREACHABLE_NODE`:** Missing `start` node; nodes unreachable from `start`; non-terminal nodes (not `end`, no outgoing `return`) unable to reach any `end` or `return`.
4. **`MISSING_BRANCH`:** `decision` or `review_gate` with `< 2` distinct outgoing branches, plus any explicit `undefined_branches[]` items.
5. **`DUPLICATE_NAME`:** Duplicate `node.id` within `nodes[]` (preserved during normalization, never silently deduplicated); workflow `workflow_id` colliding on create (`is_new`) or mismatched `source_path` with another catalog workflow; display `name` colliding with a different `workflow_id`.
6. **`NON_OVERRIDABLE_CONFLICT`:** Dropping/disabling `non_overridable` gates/skills required by `profile`/`catalog`; clearing `non_overridable: False` when catalog/profile requires `True`; or any path from `start` to a normal `end` (excluding `outcome` in `{"abort", "blocked"}`) bypassing a `non_overridable` `review_gate`.
7. **`CAPABILITY_MISMATCH`:** Normalized `expected_harness` vs workflow/node `required_harnesses` and referenced skill `compatible_harnesses`; workflow `required_harnesses` incompatible with node or referenced skill compatibility; `available_tools` (when provided) missing workflow/node `required_tools`.
8. **`STALE_GRAPH`:** Live SHA-256 of `source_file`/`source_path` differs from `source_sha256` or any `source_ref.sha256` referencing that file, or source file missing; for `structured_ssot`, compiled `SKILL.md` missing/mismatched `AGC:GENERATED_FROM` SHA-256.

Note: `normalize_workflow_graph` preserves duplicate IDs and dangling edges for reporting rather than raising; only malformed non-graph payloads or unknown node/edge types raise `INVALID_WORKFLOW_GRAPH` (`code=2`).

## 6. Atomic Compiler & Safe Save (`workflow_compiler.py`)
- `render_workflow_markdown(graph)` produces deterministic frontmatter + provenance header + `Stages`, `Decisions & Branches`, `Review Gates`, `Loops & Return Paths`, `Referenced Skills & Sub-Workflows`, `Termination`, and footer.
- `preview_structured_workflow_save(...)` validates `workflow_id` (`WORKFLOW_ID_RE`, no `..`) and confines paths via `resolve_safe_path(lib_dir, f"workflows/{wf_id}/...")`. Blocks existing MD-only workflows (`READ_ONLY_DERIVED_WORKFLOW`), checks optimistic `expected_source_sha256` (`STALE_GRAPH`), prepares `catalog.json` update (preserving `v1` vs `v2` schema), runs `validate_workflow_graph`, and returns unified diffs with zero disk writes.
- `save_structured_workflow(...)` holds `_library_write_lock(lib_dir)`, re-runs preview inside lock, fails closed on any validation errors (`WORKFLOW_VALIDATION_FAILED`, `code=2`), backs up overwritten files + `catalog.json` under `<lib>/.agc-backups/workflows/<wf_id>/<rev_id>/`, and writes atomically via temp file + `os.replace`.

## 7. CLI & Studio Backend API
- **CLI (`agc workflow`):**
  - `workflow graph --workflow <id> [--validate] [--harness <h>] [--tools <csv>] [--compact]` (`--library` required; exit `0`/`2`/`1`).
  - `workflow validate (--graph <path> | --workflow <id>) [--harness <h>] [--tools <csv>]` (`--library` required only for `--workflow`; exit `0`/`2`/`1`).
  - `workflow render-md --graph <path> [--out <path>]` (renders Markdown preview or atomic write + diff if `--out` exists).
- **Studio API (`agc_studio/workflow_api.py` + `agc_studio/server.py`, NO `static/*` edits):**
  - `GET /api/workflows/<id>/flowchart` — graph + `authority_mode`, `lossless_editable`, `stale`, and live 8-check validation.
  - `POST /api/workflows/validate` — read-only candidate validation against live catalog/profile.
  - `POST /api/workflows/render-diff` — read-only diff + validation preview (`409 READ_ONLY_DERIVED_WORKFLOW` on MD-only workflows).
  - `POST /api/workflows/save` — registered in `MUTATION_ENDPOINTS` (Host, Auth, CSRF, Origin, `MAX_BODY_BYTES`, shutdown drain); atomic save with optimistic SHA-256 check.
  - `STATUS_MAP` additions: `READ_ONLY_DERIVED_WORKFLOW: 409`, `STALE_GRAPH: 409`, `WORKFLOW_VALIDATION_FAILED: 422`, `INVALID_WORKFLOW_GRAPH: 422`, `INVALID_WORKFLOW_ID: 422`.

## 8. Verification Plan
1. **Isolated `tests/test_workflow_graph.py`:**
   - Real `examples/library/workflows/*/SKILL.md` parsing + 0-error validation + exact 1-indexed `source_ref` checks.
   - Honesty invariant (`On PASS`-only `review_gate` -> `undefined_branches` + `MISSING_BRANCH`).
   - Positive & negative cases for all 8 checks (including bounded retry loop PASS vs unbounded loop FAIL vs `CIRCULAR_SKILL_DEPENDENCY` FAIL).
   - Single-authority round-trip (`structured_ssot` save/reload/update/backup, stale SHA rejection, MD-only `READ_ONLY_DERIVED_WORKFLOW` block).
   - CLI `agc workflow graph|validate|render-md` exit codes `0`/`1`/`2` and `--compact`.
   - Studio `/api/workflows/*` auth (`401`), CSRF/Origin (`403`), read-only enforcement (`409`), validation errors (`422`), and valid save (`200`).
2. **Full isolated suite:** `env -u AGC_HOME -u CODEX_HOME HOME=<tmp> TMPDIR=<tmp> python3 -m unittest discover -s tests -v` (`100%` pass).
3. **AST quality & scope audit vs `06fb868`:** Verify new modules `<= 350 LOC`, `max CC <= 15`, zero circular imports, and empty diff on `agc_studio/static` and `agc_core/config_adapter.py`.
4. **Gates:** Commit plan -> Gate 1 L2 Plan Review (`kimi_k31_pro_high`) -> implement -> verify -> commit -> Gate 2 L2 Pre-PR Review (`kimi_k31_pro_high`). Record full §5 ledger before deleting raw captures.
