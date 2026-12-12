# Track C Verification Report — AGC Studio GUI MVP (`WP-TC-01`)

- **Work Package:** `WP-TC-01` (`Track C — AGC Studio GUI MVP`)
- **Branch:** `feat/track-c-agc-studio-gui` (PR #4, synced cleanly with `main` @ `f50af98a2ac5276e78f955d45dc483e12de163a4`)
- **Methodology & Gate Status:** `W2 — Standard` (`workflow-routing`), `engineering-quality`, `review-routing`, `resource-routing`
  - `TC-PLAN` (`L2` Plan Review): **`PASS`** (Round `2/6`, `opencode-go/glm-5.3` `high`, `0` Critical / `0` Major / `0` Minor)
  - `TC-PREPR` (`L2` Pre-PR Review, budget `3/6` used -> pending `Round 4/6` without budget reset):
    - Round `1/6`: **`PASS`** (`0` Critical / `0` Major / `3` Minor — all 3 closed in `46ace32c`)
    - Round `2/6`: **`PASS`** (`0` Critical / `0` Major / `0` Minor / `2` Suggestions — both closed alongside strict POST boolean validation in closure patch)
    - Round `3/6` (`openai-codex/gpt-6.2-sol` `medium` after `go_glm53` incomplete-stream fallback): **`REVISE`** (`0` Critical / `1` Major / `3` Minor — SIGHUP/shutdown mutation drain, explicit JSON `null` in `_opt_bool`, `AGC_STUDIO.md` POST wording, and test attribution accuracy — all closed below)
    - Round `4/6`: Pending incremental review on R3 closure commit
- **Preserved Historical State:** `WP-03` remains `BLOCKED_AT_EXTENDED_CAP_8_OF_8` (`8/8`, `CHANGES_REQUIRED`); Original Phase 4 (`P01`–`P09`) & Phase 5 remain `HOLD`.
- **Cash Spend:** `$0.00` (Python `>= 3.11` stdlib + existing system tools only)

---

## 1. Track C 11-Criterion Acceptance Verification Matrix

Verified via [`tests/test_studio.py`](../tests/test_studio.py) executing real loopback HTTP calls against `StudioHTTPServer` paired with real `python3 -m agc_core` CLI subprocesses on isolated temporary central libraries:

| # | Criterion | Verified Behavior & Evidence | Test Method | Result |
|---|---|---|---|---|
| **1** | Central Library Parity (GUI vs. CLI) | `GET /api/skills` and `agc discover` return identical ordered skill lists from the shared central library | `test_02_bidirectional_install_update_rollback_verify_and_close_gui` | `PASS` |
| **2** | GUI Install -> CLI Discover & Verify | Search, pre-install inspect (`MIT`, commit pin), single-skill `POST /api/skills/install`, bundle file tree/content view (`SKILL.md`, `references/`, `scripts/`), followed by `agc discover` and `agc skill verify` exit `0` | `test_02` | `PASS` |
| **3** | CLI Update -> GUI Refresh & History | `agc skill update` subprocess bumps version `1.0.0 -> 2.0.0`; `GET /api/skills` and `GET /api/history` show updated commit, version, and `1` backup revision | `test_02` | `PASS` |
| **4** | Drift Rollback -> Quarantine & Recovery | Tampering a skill file triggers `POST /api/skills/rollback`; unverified dir quarantined (`verified: false`), active package verified (`exit_code: 0`) via both GUI API and `agc skill verify` | `test_02` | `PASS` |
| **5** | External Read-Only Protection | `POST /api/skills/{update,rollback,uninstall}` on `ext-tool` all reject with `403 EXTERNAL_RESOURCE_PROTECTED` | `test_03_protections_gates_and_flock_contention` | `PASS` |
| **6** | Security Gates & Fail-Closed Staging | Empty search source -> `400 SOURCE_REQUIRED`; `AGPL` -> `403 RESTRICTED_LICENSE`; unknown license -> `403 UNVERIFIED_LICENSE`; `curl \| sh` script -> `403 SECURITY_CHECK_FAILED`; fake `kind: domain-workflow` -> `403 UNAPPROVED_GOVERNANCE_KIND`; zero partial artifacts discoverable | `test_02` & `test_03` | `PASS` |
| **7** | Unmanaged & Workflow-Required Guards | Unmanaged `local-note` uninstall -> `403 UNMANAGED_LIBRARY_SKILL`; explicit `adopt` -> `200 ADOPTED`; workflow-required `code-verify` adopted (`allow_unlicensed: true`) then uninstall -> `409 REQUIRED_BY_WORKFLOW` | `test_03` | `PASS` |
| **8** | Concurrent `fcntl.flock` Contention | Holding external non-blocking `LOCK_EX` on `<library>/.agc-lock` causes GUI mutation `POST /api/skills/uninstall` to return `409 LIBRARY_LOCK_BUSY` cleanly without corrupting state | `test_03` | `PASS` |
| **9** | Native Permission & Reviewer Isolation | `GET /api/agents` confirms `native_permissions_modified: false`, cleanly distinguishes `verified` / `deployed` / `not_configured` / `unknown_or_unsupported`, and preserves read-only Reviewer flags | `test_04_workflows_governance_agents_diagnostics_and_core_isolation` | `PASS` |
| **10** | Optional GUI Shutdown Continuity | Shutting down `StudioHTTPServer` (`shutdown()` + `server_close()`) leaves `agc resolve` and `agc load` completely functional (exit `0`) | `test_02` | `PASS` |
| **11** | Zero `agc_core` Coupling or Edits | `agc_core/*.py` contains zero references to `agc_studio`, `git diff origin/main -- agc_core/` is empty, and `agc_core.cli.main(["discover"])` executes unchanged | `test_04` + git diff check | `PASS` |

Additional security, graceful-drain & read-only checks verified across `test_01`, `test_03`, `test_04`, and `test_05`:
- Non-loopback host (`0.0.0.0`) refused with `ValueError` in `create_studio_server` and CLI exit `2` (`NON_LOOPBACK_HOST_REFUSED`) (`test_01`).
- Unauthenticated `GET /api/overview` and bad `/?token=...` rejected with `401` (`test_01`).
- Spoofed `Host: evil.example:8080` rejected with `403 FORBIDDEN_HOST` (`test_01`).
- Missing `X-AGC-CSRF` and cross-origin `Origin: https://evil.example` rejected with `403 CSRF_TOKEN_INVALID` / `403 FORBIDDEN_ORIGIN` (`test_01`).
- Path traversal (`../../catalog.json`), out-of-root symlinks, and cross-skill symlinks inside a library skill bundle rejected with `403 PATH_TRAVERSAL_BLOCKED` and `403 UNSAFE_SYMLINK` (`test_01`).
- Helper-level coverage on `StudioRequestHandler._send_unexpected_error` confirms sanitized `500 UNEXPECTED_INTERNAL_ERROR` JSON without raw exception text leakage and skips duplicate writes when `_response_started` is `True` (`test_01`).
- Disallowed governance doc id (`/etc/passwd`) rejected with `404 DOC_NOT_FOUND` (`test_04`).
- Strict boolean type checks reject explicit `null`, `"false"`, and `1` on `allow_unlicensed` (`/api/skills/{install,adopt,update}`) and `keep_backup` (`/api/skills/uninstall`) with `400 INVALID_REQUEST_BODY` instead of fallback/coercion (`test_03`).
- Subprocess `SIGHUP` sent during an in-flight `/api/skills/update` blocked on `.agc-lock` drains cleanly without exiting prematurely, completes the `UPDATED` write, exits `0`, and passes subsequent `agc skill verify` (`VERIFIED`) (`test_05`).

---

## 2. Headless Chrome Visual & DOM Verification

Verified with **Google Chrome `158.0.8127.108`** (`--headless=new --disable-gpu --window-size=1440,960 --virtual-time-budget=3500`) against an isolated, sanitized temporary demo library under `/tmp/agc-studio-demo` (removed immediately after capture in `finally`, zero personal paths or real user data).

All 7 routes rendered with `view_active: true`, `has_error_banner: false`, and full live API hydration:
1. `#overview` — KPI cards, source roots table, integrity summary, POSIX `fcntl.flock` honesty note.
2. `#skills` — Auto-selected skill inspector, ownership/integrity badges, canonical path, bundle file switcher (`LICENSE`, `SKILL.md`, `references/notes.md`, `scripts/check.sh`), action controls.
3. `#discover` — Explicit source search form + non-global-index honesty notice.
4. `#workflows` — Workflow cards, read-only interactive SVG dependency graph (`default-workflow`, `development-workflow`, `marketing-workflow`), `SKILL.md` viewer.
5. `#governance` — Allow-listed file/manifest table + auto-loaded `catalog.json` viewer.
6. `#agents` — Wrapped `.kv-grid` integration diagnostics across `Antigravity` (`VERIFIED`), `OMP` (`DEPLOYED`), and `Codex CLI` (`NOT_CONFIGURED`).
7. `#history` — Backup revision rollback table + `verified: false (non-promotable)` quarantined backup row.

Visual inspection after the initial capture caught and fixed three UI layout issues in [`agc_studio/static/styles.css`](../agc_studio/static/styles.css) and [`agc_studio/static/app.js`](../agc_studio/static/app.js):
- Fixed long-path horizontal overflow in `.kv-grid` and `<pre>` right-pane clipping in `.split-detail` via `min-width: 0`, `minmax(0, 1fr)`, and `overflow-wrap: anywhere`.
- Fixed SVG `renderWorkflowSvg` node widths (`320px`) and vertical `viewBox` height formula so bottom workflow nodes never clip.
- Fixed topbar subtitle remaining on `"Loading central governance state..."` in secondary views by hydrating `state.overview` once across all tabs.

---

## 3. Command Evidence & Live Environment Integrity

Exact verification results run across `tests/test_studio.py`, `tests/test_wrapper.py`, and existing `agc_core` suites (`27/27` tests total; re-run on R3 closure commit):

- `python3 -m compileall -q agc_core agc_studio examples/integrations/agc-wrapper.py tests`: **PASS** (exit `0`).
- `python3 -m unittest discover -s tests -v`: **PASS** (`Ran 27 tests ... OK` — `16` existing `agc_core` tests + `6` `test_wrapper` tests + `5` `StudioAcceptanceTests` end-to-end suites).
- `git diff origin/main -- agc_core/ examples/integrations/agc-wrapper.py skills/agc-integration/ docs/INSTALL_AND_ROLLBACK.md tests/test_wrapper.py`: **PASS** (empty diff — core, wrapper, and PR #5/#6 files untouched).
- `git diff --check`: **PASS** (exit `0`, zero whitespace issues).
- Privacy grep for personal home paths across tracked/new source & docs: **0 hits**.
- Live deployed release (`v0.2.2-9c97910`), `~/.local/share/agc/library/{catalog.json,skills-lock.json}`, global `GEMINI.md` / `AGENTS.md`, and `settings.json` remain byte-for-byte unmodified prior to PR #4 merge and upgrade.
