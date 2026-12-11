# AGC Core v0.1 — Verification & Integration Delta Report

- **Date:** 2026-12-11
- **Branch:** `feat/agc-core-v0.1`
- **Scope:** Integration delta verification for `AGC Core v0.1 — Lightweight Governance Resolver` (`WP-V01`).

---

## 1. Reused Proven Evidence (`EXP-MIN-01` & `EXP-MIN-02`)

Per the *"reuse existing proven capabilities; validate only the integration delta"* principle, unchanged behaviors proven at `E4` in `EXP-MIN-01` (`research/minimal-integration` @ `b8fb5f6b`, `L2 PASS 1/6`) and `EXP-MIN-02` (`research/exp-min-02` @ `99a889d4`, `L2 PASS 1/6`) are reused without burning redundant model quota:
- Same-session multi-turn domain switching (`development` / `non-development` / `mixed` / unknown `default-workflow`, `X02` / `M01`).
- Real live governance integration via `--source-root` (`workflow-routing`, `engineering-quality`, `review-routing`, `resource-routing`, `superpowers/verification-before-completion`), preserving `W1`/`W2` dev gates without copying unlicensed files (`M01a`, `M01b`).
- Autonomous proportionate `--save .agc/tasks/<task_id>.json` and fresh-session recovery (`M02`).
- Read-only cross-agent review handoff (`agy` Coordinator -> read-only `omp/19.1.1` Reviewer without granting shell/write tools, `M03a`) and native rule conflict override (`M04`).
- Explicit `/compact` command continuity (`M05`), with true high-token 256k LLM auto-compaction preserved honestly as `UNVERIFIED`.

---

## 2. New Deterministic Verification (`tests/`)

Command:
```bash
python3 -m unittest discover -s tests -v
python3 -m py_compile agc_core/__init__.py agc_core/__main__.py agc_core/resolver.py agc_core/cli.py tests/test_resolver.py tests/test_install_preview_rollback.py
```

Observed Result: **`Ran 8 tests ... OK`** (`0` failures, `0` errors) covering:
1. Core routing (`development`, `non-development`, `mixed`, unknown-domain `default-workflow` fallback, stateless default when `--save` omitted).
2. Zero-core-edit pluggable domain workflows + standard third-party `SKILL.md` (`name` + `description: >` only, no custom AGC `kind`/`version`).
3. Open-ended `discover` metadata-only output (bodies excluded from stdout, `--domain`/`--harness`/`--query` filters, `integration-skill` excluded) and `selected_skills` validation (transitive `requires` deps, `MISSING_SELECTED_SKILL`, `INCOMPATIBLE_HARNESS` fail-closed while undeclared compatibility stays allowed).
4. Hardening `F1` (`OSError` -> exit `1` JSON `IO_ERROR`), `F2` (missing `skill_roots.subdir` -> `MISSING_SKILL_ROOT`), `F5` (extra untrusted state keys stripped on `load`), `F6` (strict minimal frontmatter subset rejecting unclosed `---` and unsupported block/nested list syntax).
5. All **8** required recovery negative cases against **current** `catalog.json`:
   - Saved state deleting a `required_skill` -> exit `3` (`DRIFTED`, `missing_required_skills`)
   - Saved state deleting `development-workflow` -> exit `3` (`DRIFTED`, `missing_workflows`)
   - Saved state referencing an unapproved workflow -> exit `1` (`BLOCKED`, `UNAPPROVED_WORKFLOW_IN_STATE`)
   - Catalog adding a new `required_skill` after snapshot saved -> exit `3` (`DRIFTED`, `governance_current: false`)
   - Mismatched `--task-id` (`TASK_MISMATCH`) and mismatched `--workspace` (`WORKSPACE_MISMATCH`) -> exit `1` (`BLOCKED`)
   - Catalog `rel_path` change (`path_drifted`), catalog `version` bump (`version_drifted`), and disk content modification (`drifted`, `integrity_ok: false`) -> exit `3` (`DRIFTED`)
   - Unreadable state file / unwritable save path -> exit `1` (`BLOCKED`, `IO_ERROR`)
   - Duplicate (`DUPLICATE_STATE_REFERENCE`) and malformed (`CORRUPT_STATE_FILE`) state references -> exit `1` (`BLOCKED`)
6. Path traversal (`../..`), escaping symlink block (`PATH_TRAVERSAL_BLOCKED`), duplicate names (`DUPLICATE_RESOURCE_NAME`), unapproved workflow in catalog `skills` (`UNAPPROVED_WORKFLOW_IN_SKILLS`), `CIRCULAR_SKILL_DEPENDENCY`, `MISSING_SKILL_DEPENDENCY`, missing `development-workflow` (`MISSING_REQUIRED_WORKFLOW`), and tampered stored `path` rebinding.
7. Isolated `/tmp` install wrapper, `diff -u` config preview, third-party skill drop-in + `discover`/`resolve`/`load`, and clean rollback preserving pre-existing user rules and skills byte-for-byte.

---

## 3. Focused Live Integration Delta (`D01`, `D01b`, `D02`, `D03`)

Executed in isolated `/tmp/agc-v01-delta*` directories with live subscriptions (`$0.00` incremental cash spend, paid API env vars unset) and removed cleanly afterward:

| Check | Harness | Scenario | Observed Behavior & Verdict |
|---|---|---|---|
| **D01** | `agy 1.5.29` (`gemini-4-hydrogen-high`) | Inline text prompt (`"Write a concise 30-second launch video storyboard..."`) | `agy` loaded `using-superpowers` and produced the table inline without calling AGC (`RESULT: SUCCESS`). Confirms `EXP-MIN-02` finding: pure inline single-turn text prompts may be treated as self-contained micro-tasks when no workspace deliverable or specialized workflow signal triggers. |
| **D01b** | `agy 1.5.29` (`gemini-4-hydrogen-high`) | Workspace deliverable prompt (`"Create a production-ready 30-second launch video storyboard in docs/pulsecheck_storyboard.md..."`) | **`PASS`:** Voluntarily read [`skills/agc-integration/SKILL.md`](../skills/agc-integration/SKILL.md), ran `discover --harness agy`, ran `resolve` with `work_class: "non-development"` and `selected_skills: ["sample-video-storyboard", "storyboard-pacing", "copywriting-check"]`, called `read_file` on all 6 resolved workflows/skills (without reading unselected `subtitle-srt`), and wrote `docs/pulsecheck_storyboard.md` in the same session with zero synthetic compliance tokens. |
| **D02** | `agy 1.5.29` (`gemini-4-hydrogen-high`) | Fresh-session resume after `catalog.json` adds required `security-checklist` | **`PASS`:** Read `agc-integration/SKILL.md`, located `.agc/tasks/checkout-bug.json`, ran `load --state ... --task-id checkout-bug` -> observed exit `3` (`DRIFTED`, `missing_required_skills: ["security-checklist"]`), **paused without editing code**, ran `discover` + `resolve`, read `development-workflow`, `code-verify`, and `security-checklist`, and reported drift accurately. |
| **D03** | `omp/19.1.1` (`opencode-go/glm-5.3`, `--tools read,bash`) | Isolated `AGENTS.md` using `omp-entry.md` template | **`PASS`:** Read `AGENTS.md` and `skills/agc-integration/SKILL.md`, ran `discover --domain video --harness omp` and `resolve` with `selected_skills: ["sample-video-storyboard", "storyboard-pacing"]`, and read all 4 resolved `SKILL.md` files via `read`. |

---

## 4. Live Environment Integrity & Resource Cost

- **Live Config Hash Diff (`BEFORE` vs `AFTER`):**
  - `~/.gemini/config/`: `0` files added, removed, or modified (`live_config_unchanged: true`).
  - `~/.codex/`: `0` config/skill/rule changes (only SQLite `logs_2.sqlite-shm`/`wal` runtime files).
  - `~/.omp/`: `0` config/skill/rule changes (only OMP internal runtime `agent.db`/`models.db` and `logs/`).
- **Incremental Cash Spend:** `$0.00` (all paid API key env vars verified unset).
- **Temp Cleanup:** Zero `/tmp/agc*` files remaining after verification.

---

## 5. Independent Review Status

- **`WP-03` (Preserved):** `BLOCKED_AT_EXTENDED_CAP_8_OF_8` (`8/8`, `CHANGES_REQUIRED`; untouched). Original Phase 4 (`P01`–`P09`) & Phase 5 remain `HOLD`.
- **`V01-PLAN` (`L2`, Gate `WP-V01` Plan Review):** **`PASS`** (`1/6`, `opencode-go/glm-5.3`, `0` Critical, `0` Major, `2` Minor addressed, `3` Suggestions).
- **`V01-PREPR` (`L2`, Full-Branch `main..HEAD` Pre-PR Review):** **`PASS`** (`1/6`, `opencode-go/glm-5.3`, `0` Critical, `0` Major, `6` Minor, `3` Suggestions). Post-review non-blocking corner-case Minors #1 (`\x00` NUL-byte `ValueError`), #3 (non-dict `selected_skills` state validation), #5 (`README.md` exit `2` note), and #6 (`../..` + NUL-byte unit assertions) were patched and re-verified via the full test & privacy/link suite prior to opening the candidate PR.
