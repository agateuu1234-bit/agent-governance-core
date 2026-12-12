# WP-V031-01 — Final BLOCKED Closure & Durable Handoff

- **Date:** 2026-12-12
- **Work Package:** `WP-V031-01` (`AGC v0.3.1 Correctness & Hardening Closure`, `W2 — Standard`)
- **Final Status:** **`BLOCKED_AT_EXTENDED_CAP_8_OF_8` (CLOSED — NOT MERGED / NOT DEPLOYED)**
- **Authorization State:** Development stopped at the hard 8/8 extended review cap per user decision. **No Round 9, no gate reset/split, no manual override, no PR creation/merge, no live deployment, and no active authorization to start Track D0, Track D, Track E, or any new implementation.**

---

## 1. Authoritative Baseline & Candidate Coordinates

- **Active Production Baseline (Unchanged):**
  - Git `main` runtime baseline: `649cb90ddd9debd8b3830a4da665efc4073e10dd` (`PR #4` merged; subsequent pure-docs commits on `main` update project records only without changing runtime code)
  - Installed live production release: `v0.3-649cb90` (`pinned_commit: 649cb90ddd9debd8b3830a4da665efc4073e10dd`, `~/.local/share/agc/current -> ~/.local/share/agc/releases/v0.3-649cb90`)
- **Candidate Branch (Archived on `origin` as Historical Backup Branch Only — No PR, Not Merged, Not Deployed):** `fix/agc-v031-hardening` (docs closure tip `7f648e09b7e78dd98449674b8c5fe468fe54e2f8`; reviewed code HEAD `3fc4ae055e593e68fd39f5d0ee1d498a270f82b5`)
- **Exhausted Review & Closure Handoff:** `V031-PREPR` exhausted `8/8` (`BLOCKED_AT_EXTENDED_CAP_8_OF_8`). Candidate code remains unmerged and undeployed; `Track D0` has not started and awaits independent user authorization.
- **Full Commit Chain Preserved From `649cb90`:**
  - `a012a31` — initial `v0.3.1` 7-item closure implementation
  - `f44cd08` — V031-PREPR R1 fixes & regression tests
  - `b95296d` — V031-PREPR R2 fixes
  - `a1cfc21` — V031-PREPR R3 fixes
  - `9f08564` — V031-PREPR R4 fixes
  - `4be72ee` — V031-PREPR R5/R6 candidate (`8,212`-line diff vs `649cb90`; `examples/integrations/agc-release.py` at `1,586` lines)
  - `3c53f4c` — Option B simplification removing release tx journal, `renamex_np`, `.release-tx-*`, `snapshot`, and `recover` (`agc-release.py` reduced from `1,586` to `686` lines)
  - `3fc4ae055e593e68fd39f5d0ee1d498a270f82b5` — R7 fixes (`24` files changed, `+6,210 / -401` lines vs `649cb90`; `agc-release.py` `759` lines; `7,966`-line full diff patch)
- **Deterministic Checks Observed on `3fc4ae0` (NOT an Independent Review `PASS`):**
  - `python3 -m compileall -q agc_core agc_studio examples/integrations tests && git diff --check` -> exit `0` (`0` private home-path hits; `0` `agc_studio` imports in `agc_core/`)
  - `python3 -m unittest discover -s tests -v` -> `Ran 41 tests in 31.166s — OK`

---

## 2. Exhausted Review Budget & Preserved Evidence

- **`V031-PLAN` (`L2`):** `PASS` (`2/6`)
- **`V031-PREPR` (`L3 Flagship`):** **`8/8` exhausted (`BLOCKED_AT_EXTENDED_CAP_8_OF_8`)**
  - Initial 6-round automatic hard cap reached at Round 6 (`4be72ee`); user granted one-time `+2` extension alongside Option B simplification (total hard cap `8`).
  - **Round 1 (`a012a31`):** `CHANGES_REQUIRED` (`Critical: 0 · Major: 9 · Minor: 3 · Suggestion: 1`)
  - **Round 2 (`f44cd08`):** `CHANGES_REQUIRED` (`Critical: 0 · Major: 7 · Minor: 4 · Suggestion: 1`)
  - **Round 3 (`b95296d`):** `CHANGES_REQUIRED` (`Critical: 0 · Major: 7 · Minor: 3 · Suggestion: 1`)
  - **Round 4 (`a1cfc21`):** `CHANGES_REQUIRED` (`Critical: 0 · Major: 8 · Minor: 2 · Suggestion: 1`)
  - **Round 5 (`9f08564`):** `CHANGES_REQUIRED` (`Critical: 0 · Major: 7 · Minor: 2 · Suggestion: 0`)
  - **Round 6 (`4be72ee`):** `CHANGES_REQUIRED` (`Critical: 0 · Major: 8 · Minor: 1 · Suggestion: 1`)
  - **Round 7 (`3c53f4c`):** `CHANGES_REQUIRED` (`Critical: 0 · Major: 9 · Minor: 3 · Suggestion: 1`)
  - **Round 8 (`3fc4ae0`):** `CHANGES_REQUIRED` (`Critical: 1 · Major: 6 · Minor: 4 · Suggestion: 0`) — hard stop executed.
- **Controlled Local Archive Paths (`.agc/` is gitignored):**
  - `.agc/archive/wp-v031-01/v031_prepr_r1.md` through `v031_prepr_r8.md` (all 8 independent review outputs)
  - `.agc/archive/wp-v031-01/v031_prepr_diff.patch` (`7,966`-line diff `649cb90..3fc4ae0`)
  - `.agc/archive/wp-v031-01/HANDOFF.md` (copy of this handoff readable regardless of checked-out branch)
  - `.agc/tasks/agc-v031-hardening.json` (advisory task resolution snapshot)

---

## 3. Closure Rationale & Future Product Shift

Although Option B simplification reduced `examples/integrations/agc-release.py` from `1,586` lines to `759` lines, the overall candidate patch grew to `24` files (`+6,210 / -401` lines) around release management, deployment, recovery, and coordination complexity while still retaining `1 Critical`, `6 Major`, and `4 Minor` findings after 8 independent review rounds.

The user elected to halt further investment in `WP-V031-01` cleanly rather than pursue manual overrides or additional release-manager hardening. AGC's next stage will be scoped under separate user direction toward:
- Agent-neutral, Governance-neutral, and Model-neutral design
- User-supplied Governance Profiles
- Universal Agent Adapters
- Unified Rules / MD / Skills / Workflow management
- Natural-language Workflow flowcharts
- Actual agent execution trajectory feedback & governance compliance statistics
- Optional AI semantic analysis and prompt optimization

This closure **does not** declare any `WP-V031-01` blocker resolved and **does not** authorize bypassing `V031-PREPR` or any other historical gate via future work.

---

## 4. Reuse Inventory

### A. Potentially Reusable Candidate Implementations

> **CRITICAL CAVEAT:** None of the items below achieved a final independent Review `PASS`. Any future reuse **MUST** independently re-verify applicability, risks, dependencies, test coverage, and revision-scoped `review-routing` requirements.

- **Inspect-to-Install consistency** (`agc_studio/static/app.js`, `agc_studio/server.py`, `agc_core/skills_manager.py`, `tests/test_studio.py` `test_08`/`test_11`, `tests/test_skills_manager.py`)
- **Local & Git skill package integrity verification** (`agc_core/skills_manager.py`, `agc_core/resolver.py`)
- **Agent Diagnostics evidence accuracy** (`agc_studio/diagnostics.py`, `tests/test_studio.py` `test_09`) — subject to Round 8 Major 2 & Major 3 caveats below
- **Bounded File Preview** (`agc_studio/diagnostics.py`, `agc_core/resolver.py`, `tests/test_studio.py` `test_10`) — subject to Round 8 Major 1 & Minor 3/4 caveats below
- **HTTP Host / Origin / Cookie / Token / CSRF security boundaries** (`agc_studio/server.py`, `tests/test_studio.py` `test_07`) — subject to Round 8 Minor 2 caveat below
- **GUI in-flight mutation shutdown drain & non-blocking stderr telemetry** (`agc_studio/server.py`, `agc_core/skills_manager.py`, `tests/test_studio.py` `test_06`/`test_12`) — subject to Round 8 Minor 1 caveat below
- **Deterministic regression test suites** (`tests/test_studio.py`, `tests/test_skills_manager.py`, `tests/test_resolver.py`, `tests/test_wrapper.py`)

### B. Not Recommended for Further Expansion

- Heavy release-management machinery in `examples/integrations/agc-release.py`
- Over-complex deployment, recovery, and multi-target coordination logic
- Secondary failure-handling mechanisms introduced to mitigate non-essential release machinery

### C. Unresolved Risks (Round 8 Findings Preserved Intact)

- **Critical (1):**
  1. `examples/integrations/agc-release.py:185-212, 366-380, 422-427` — release switch does not reject overlap between resolved managed `AGC Studio.app` and `AGC_HOME` or `bin_dir`, allowing upgrade/rollback bundle removal to delete the central library.
- **Major (6):**
  1. `agc_core/resolver.py:614-647, 666-682`, `agc_studio/server.py:742-743`, `agc_studio/diagnostics.py:105-120` — previewing a separately catalogued nested `SKILL.md` through its parent bundle misses prefix reuse and rereads from byte `0`, exceeding cumulative `MAX_READ_BYTES + 1`.
  2. `agc_studio/diagnostics.py:569-583, 701, 790, 872`, `tests/test_studio.py:1262-1263, 1298-1299` — `_is_skill_from_active_current` checks lexical path equality without verifying symlink confinement inside the active release, and diagnostics builders accept non-executable CLI wrappers.
  3. `agc_studio/diagnostics.py:162-179` — unconditional `--no-lazy-fetch` disables Git diagnostics on Git `< 2.45` because `/usr/bin/git` is preferred over `PATH` and unsupported-option errors are treated as non-repository.
  4. `examples/integrations/agc-release.py:552-565` — `_resolve_rollback_metadata` only verifies canonical snapshot targets when `stable_release_symlink.target` exists on disk, skipping validation when absent or malformed.
  5. `agc_studio/__main__.py:34-37`, `agc_studio/server.py:631-676, 714-720` — missing `INSTALL_MANIFEST.json` alongside a valid `current` symlink and matching package version reports `installed_version: null` with `consistent: true` in `/api/overview`.
  6. `examples/integrations/agc-release.py:355, 450, 731-733` — relative `--bin-dir` embeds relative executable paths into desktop launchers (`AGC Studio.app` and `AGC Studio.command`).
- **Minor (4):**
  1. `agc_core/skills_manager.py:113-122, 636-645, 703-712`, `agc_studio/server.py:232, 325-330` — shutdown timeout can strand incomplete backup files in `.agc-backups` outside `.agc-staging` cleanup sweep.
  2. `agc_studio/server.py:588-593` — query-token bootstrap exchange calls `hmac.compare_digest` without `_safe_digest_eq` (`.isascii()` guard), risking HTTP `500` on non-ASCII input.
  3. `agc_core/resolver.py:25, 312-318` — bounded frontmatter parsing rejects a valid closing `---` fence at EOF when not followed by a newline.
  4. `tests/test_resolver.py:528-537`, `agc_core/resolver.py:24, 294-302` — UTF-8 chunk-boundary fixture splits at `4096` bytes while `_FM_CHUNK_BYTES` is `64 KiB`.

---

## 5. Production Protection & Preserved Historical Gates

- **Live Production Intact (`v0.3-649cb90`):** `main`, `~/.local/share/agc/current`, installed CLI (`~/.local/bin/agc`), AGC Studio, `INSTALL_MANIFEST.json`, `GEMINI.md`, OMP/Codex `AGENTS.md`, protected governance Skills, `review-models.yaml`, permission/sandbox settings, central `catalog.json`, `skills-lock.json`, and installed marketing Skills remain completely unmodified (verified via SHA-256 baseline audit).
- **Preserved Historical Gates (Never Reset or Overwritten):**
  - `WP-03`: `BLOCKED_AT_EXTENDED_CAP_8_OF_8`
  - Original Phase 4 (`P01`–`P09`) & Phase 5: `HOLD`
  - `TC-PREPR`: `PASS` (`4/6`)
  - `V031-PREPR`: `BLOCKED_AT_EXTENDED_CAP_8_OF_8`
