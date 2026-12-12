# Implementation Plan — Track C: AGC Studio GUI MVP (`WP-TC-01`)

- **Work Package:** `WP-TC-01` (`Track C — AGC Studio GUI MVP`)
- **Workflow Level:** `W2 — Standard` (`development`, `workflow-routing` V1.1.1)
- **Target Branch:** `feat/track-c-agc-studio-gui` (branched from `main` @ `d8c5ee2fd739a39158d819060d46a778e80df08c`)
- **License:** `Apache-2.0`
- **Historical & Scope Context:** Historical `WP-03` remains `BLOCKED_AT_EXTENDED_CAP_8_OF_8` (`8/8`, `CHANGES_REQUIRED`); original Phase 4 (`P01`–`P09`) & Phase 5 remain `HOLD`. Track C (`WP-TC-01`) delivers the read-only governance/workflow visualization and active central skills management GUI MVP; `ROADMAP.md` Track C future extensions (visual workflow editing/association, governance policy mutation, and Git/PR write management) are explicitly deferred out of `WP-TC-01` pending empirical need. Grounded in `agc_core` (`main` @ `d8c5ee2`).

---

## 1. Product Positioning & Architectural Invariants

**AGC Studio** is an **optional local desktop graphical management application** for Agent Governance Core (AGC).

- **What AGC Studio IS:**
  - A local GUI over the single authoritative central library, `catalog.json`, `skills-lock.json`, `INSTALL_MANIFEST.json`, and `agc_core` (`resolver` + `skills_manager`).
  - A practical operator interface for central Skills browsing, inspection, installation, updating, rollback, uninstalling, integrity verification, workflow dependency visualization, read-only governance file inspection, and read-only Agent Integration diagnostics.
- **What AGC Studio is NOT:**
  - **NOT** an Agent Runtime, Workflow Execution Engine, Orchestrator, Agent Launcher, Permission Engine, or Review Budget Engine.
  - **NOT** a background daemon (`0` persistent services; runs on-demand and exits cleanly on `SIGINT`/`SIGTERM`).
  - **NOT** a second Source of Truth (`0` SQLite DBs, `0` duplicate catalogs or lockfiles, `0` `Agent × Skill` copy matrices).
- **Zero Disruption Invariants:**
  1. Closing `AGC Studio` completely leaves `agc` CLI, Antigravity, OMP, Codex, and Central Library 100% functional.
  2. `agc_core/` requires **zero edits** — `agc_core/__init__.py` already exports `discover_skills`, `load_catalog`, `load_lockfile`, `load_state`, `parse_source_roots`, `resolve_task`, `list_skills`, `search_skills`, `inspect_skill`, `install_skill`, `adopt_skill`, `update_skill`, `rollback_skill`, `uninstall_skill`, `verify_skills`, `compute_package_hash`, and `AgcBlockedError` (plus `resolve_safe_path` in `agc_core.resolver`).
  3. **Native Permissions Remain Native:** `AGC Studio` never modifies `settings.json`, `config.yml`, `config.toml`, `GEMINI.md`, `AGENTS.md`, or Reviewer launch flags (`--no-context-files`, `--no-rules`, `--no-skills`, `--tools`).

---

## 2. Prior-Art Reuse & Tech Stack Selection (`resource-routing`)

### 2.1 Reused Open-Source Research (from Phase 1 `WP-01`)

| Source / Standard | License / Compatibility | Reused / Adapted in Track C | Explicitly Avoided |
|---|---|---|---|
| **`vercel-labs/skills` (`skills-lock.json` v2)** | `MIT` (compatible) | `computedHash` / `package_sha256` integrity & lock verification via `agc_core` | N/A |
| **`Agent Skills` (`SKILL.md` standard)** | Open spec | Progressive disclosure UI: metadata table + `SKILL.md` + `references/`, `scripts/`, `assets/` file tree viewer | N/A |
| **`xingkongliang/skills-manager`** | `MIT` (compatible) | `os.lstat`-based symlink-aware native entry diagnostics (`symlink_valid`, `symlink_broken`, `file`, `absent`) | Mutating live harness configs silently |
| **`Skill Canvas`** | `Apache-2.0` (compatible) | Read-only bundle file tree + Workflow → Skill node/edge SVG relationship viewer | Claiming visual canvas is an execution engine |
| **`CC Workflow Studio` / `SkillBuddy` / `SkillFlow` / `CC-Switch`** | `AGPL-3.0` / `MIT` | Inspected interaction lessons only | `AGPL-3.0` code, symlink flattening, dual-SSOT JSON/SQLite stores, paid LLM calls |

### 2.2 Desktop GUI Tech Stack Evaluation

Local machine environment audit confirmed: Python `3.14.7` (stdlib `http.server`, `webbrowser`, `secrets`, `hmac`, `fcntl`), Node `v26.3.0`, Apple Swift `6.4.2`, Google Chrome `158`, `34 GiB` free disk (`92%` used); `_tkinter`, `pywebview`, `cargo`/`rustc`, `electron`, and `playwright` are **absent**.

| Option | Footprint / Dependencies | `agc_core` Integration | Offline / Security | Cross-Platform Notes | Verdict |
|---|---|---|---|---|---|
| **Option A: Python Stdlib Localhost Desktop App (`agc_studio`)** (`ThreadingHTTPServer` + zero-CDN SPA + optional Chrome `--app` desktop window) | `0` new dependencies, `~0 MB` extra disk, `$0.00` | Direct **in-process** calls to `agc_core.resolver` & `skills_manager`; shares exact `fcntl.flock` mutex | `100%` offline, `127.0.0.1` only, CSPRNG token + `HttpOnly; SameSite=Strict` + CSRF + `Host`/`Origin` checks | UI works on macOS/Linux/Windows browsers; **`fcntl.flock` library write lock is POSIX-only (macOS/Linux verified; Windows full support NOT claimed)** | **SELECTED** |
| Option B: Tauri (`Rust` + WebView) | Needs `rustc`/`cargo` (~2–3 GB toolchain download) + Python IPC bridge | Indirect (JSON-RPC / subprocess) | Requires bundling IPC & Rust bridge | Cross-platform desktop binary | Rejected (toolchain absent, disk waste, IPC complexity) |
| Option C: Electron (`Node` + Chromium) | `~300 MB` runtime + npm build chain + Python bridge | Indirect (subprocess/IPC) | Extra npm supply-chain surface | Cross-platform | Rejected (bloat vs. KISS/YAGNI) |
| Option D: SwiftUI Native App | macOS-only, Xcode compilation, IPC to Python | Indirect (subprocess/JSON) | macOS native sandbox | Zero Linux/cross-platform UI portability | Rejected (tight OS lock-in + Python IPC overhead) |

---

## 3. Module Architecture (`agc_studio/`)

Keep `agc_core/` completely untouched (`git diff origin/main -- agc_core/` stays empty). Update `pyproject.toml` only to register `agc_studio*`, add `[tool.setuptools.package-data]` (`agc_studio = ["static/*"]`) so packaged wheels include static UI assets, and register optional `agc-studio = "agc_studio.__main__:main"` with `dependencies = []`.

```text
agc_studio/
├── __init__.py          # Exports StudioConfig, create_studio_server, run_studio
├── __main__.py          # CLI: --library, --source-root, --manifest, --host (loopback only),
│                        #      --port (0 = ephemeral), --window (Chrome --app), --no-browser, --print-url
├── server.py            # ThreadingHTTPServer, Host/Token/CSRF/Origin security middleware,
│                        # AgcBlockedError -> HTTP mapper, in-process agc_core API endpoints
├── diagnostics.py       # Injectable read-only Agent Integration diagnostics (Antigravity/OMP/Codex),
│                        # lstat symlink inspector, whitelisted governance doc + git diff viewer,
│                        # previous_revisions & quarantined unverified-* history collector
└── static/
    ├── index.html       # Zero-CDN desktop shell (CSP-hardened, system fonts, 7-view sidebar)
    ├── styles.css       # Clean light workspace UI + modal/drawer + SVG graph styles
    └── app.js           # Safe DOM-builder SPA (textContent only, zero untrusted innerHTML),
                         # interactive Workflow SVG graph, hash-routing across login redirect
```

### 3.1 CLI & Window Behavior (`agc_studio/__main__.py`)
- Validate `--host` strictly against `{"127.0.0.1", "localhost"}` — reject `0.0.0.0` or external hosts fail-closed with exit code `2`.
- Default `--port 0` binds an ephemeral loopback port; `--library` defaults to `~/.local/share/agc/library`.
- `--manifest` auto-loads `<library>/../INSTALL_MANIFEST.json` **only** when `--library` resolves to that manifest's library path, preventing host source roots from leaking into isolated test libraries.
- `--window` attempts to launch Google Chrome (`/Applications/Google Chrome.app/Contents/MacOS/Google Chrome` on macOS, if present) with `--app=<url>` for a native-feeling standalone window, falling back cleanly to `webbrowser.open(url)`.
- `--no-browser` skips launching a browser and emits JSON status on stdout (`{"status": "LISTENING", "host": "127.0.0.1", "port": ..., "token_required": true}`); `--print-url` includes `url` (`http://127.0.0.1:<port>/?token=...`, preferring `127.0.0.1` over `localhost` to avoid IPv6 `::1` resolution mismatches on macOS) for automated test harnesses.
- `SIGINT`/`SIGTERM` calls `server.shutdown()` and `server.server_close()` cleanly (`0` daemon processes).

### 3.2 Localhost Security Boundary (`agc_studio/server.py`)
1. **Loopback & DNS Rebinding Protection:** Bind strictly to `127.0.0.1` (or resolved `localhost`). Reject any request whose `Host` header is not `127.0.0.1:<port>` or `localhost:<port>` (`403 FORBIDDEN`).
2. **Session Authentication:** Per-launch `session_token = secrets.token_urlsafe(32)` and `csrf_token = secrets.token_urlsafe(24)`.
   - `GET /?token=<tok>` validates via `hmac.compare_digest`, sets `Set-Cookie: agc_studio_session=<tok>; HttpOnly; SameSite=Strict; Path=/`, and returns `302 Location: /`. *(Tradeoff acknowledged: an initial `?token=` query parameter appears in local browser history; acceptable for an ephemeral per-launch loopback token paired with immediate `302 /` redirect and `SameSite=Strict` cookie.)*
   - Every `/api/*` request requires either valid `agc_studio_session` cookie or `X-AGC-Token` header (`401 UNAUTHORIZED` otherwise). Static `/styles.css` and `/app.js` require the session cookie.
   - `GET /` injects `<meta name="agc-csrf" content="...">` into served HTML with strict CSP (`default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'`).
3. **CSRF & Origin Protection:** Every mutating `POST /api/*` request must include matching `X-AGC-CSRF` header AND (when `Origin` is present) an `Origin` matching `http://127.0.0.1:<port>` or `http://localhost:<port>` (`403 FORBIDDEN` otherwise). JSON request bodies are capped at `64 KiB`.
4. **Path Traversal Protection:**
   - Skill file viewing uses canonical skill directories resolved through `load_catalog(lib_dir, roots)` + `agc_core.resolver.resolve_safe_path(skill_dir, rel_path)` + symlink target confinement within `skill_dir` (for `library`) or `roots[source_root]` (for `external`), capped at `256 KiB`.
   - Governance file viewing accepts **only allow-listed `doc_id` keys** mapped on the server — never raw filesystem paths from query parameters.

---

## 4. Exact HTTP API & Error Mapping Contract

| Endpoint | Method | Underlying `agc_core` / Helper Call | Notes / Safety Rule |
|---|---|---|---|
| `/api/overview` | `GET` | `load_catalog`, `discover_skills`, `load_lockfile`, `verify_skills` | Summary counts (`managed`, `unmanaged_library`, `external`), integrity status, advisory banner (`is_authorization_or_pass: false`), POSIX lock note. |
| `/api/skills` | `GET` | `list_skills` + `load_lockfile` | Enriches managed skills (`source`, `subpath`, `ref`, `license_source`, `allow_unlicensed`, `file_count`, timestamps, `previous_revisions`); filter/sort params. |
| `/api/skills/<name>/files` | `GET` | `load_catalog` + safe tree walk | Lists bundled files (`SKILL.md`, `references/`, `scripts/`, `assets/`) excluding `.git`/`__pycache__`; flags external symlinks fail-closed. |
| `/api/skills/<name>/file` | `GET` | `load_catalog` + `resolve_safe_path` | Reads `?path=<rel>` safely (`256 KiB` cap; indicates binary files without decoding errors). |
| `/api/skills/search` | `POST` | `search_skills(..., source=source)` | **Requires non-empty `source`** (`400 SOURCE_REQUIRED` otherwise; central library browsing uses `GET /api/skills`, reserving `POST /api/skills/search` strictly for explicit external repository inspection). |
| `/api/skills/inspect` | `POST` | `inspect_skill` | Returns commit, version, license/license_class/license_source, `script_files`, `security_findings`, `package_sha256` without running scripts. |
| `/api/skills/install` | `POST` | `install_skill` | Calls `agc_core` directly (which owns `_library_write_lock`); enforces license, security, governance-kind, and collision checks. |
| `/api/skills/adopt` | `POST` | `adopt_skill` | Calls `agc_core` directly to adopt an `unmanaged_library` skill into `skills-lock.json`. |
| `/api/skills/update` | `POST` | `update_skill` | Calls `agc_core` directly to update a managed skill atomically and snapshot the previous verified revision. |
| `/api/skills/rollback` | `POST` | `rollback_skill` | Calls `agc_core` directly to restore a verified backup snapshot and quarantine any drifted active folder to `unverified-*`. |
| `/api/skills/uninstall` | `POST` | `uninstall_skill` | Calls `agc_core` directly; blocks `external`, `unmanaged_library`, and workflow-required skills. |
| `/api/skills/verify` | `POST` | `verify_skills` | Verifies one or all managed skills; returns exit code (`0`/`1`/`3`) + detailed lists. |
| `/api/workflows` | `GET` | `load_catalog` + `discover_skills` | Returns workflows (`domains`, `work_classes`, `required_skills`, `optional_skills`, governance source) + read-only graph nodes/edges. |
| `/api/workflows/<name>/doc` | `GET` | `load_catalog` + `resolve_safe_path` | Reads workflow `SKILL.md` safely. |
| `/api/governance` | `GET` | `collect_governance_overview` | Lists whitelisted governance docs (`catalog.json`, `skills-lock.json`, `INSTALL_MANIFEST.json`, `GEMINI.md`, `AGENTS.md`, `agc-integration/SKILL.md`), SHA-256, source roots, and git revision info. |
| `/api/governance/doc` | `GET` | `read_whitelisted_gov_file` | Reads allow-listed `?id=<doc_id>` + read-only `git diff` if inside a git repo. |
| `/api/agents` | `GET` | `collect_agent_diagnostics` | Read-only diagnostics for `Antigravity`, `OMP`, `Codex`: `verified` / `deployed` / `not_configured` / `unknown_or_unsupported`, native entry `lstat` state, Reviewer isolation flags, non-mutating permission guidance. |
| `/api/history` | `GET` | `collect_history` | Managed revision history (`previous_revisions` + on-disk backup status) and quarantined `unverified-*` directories (`verified: false`). |

> **Lock Ownership Rule (No Self-Deadlock):** HTTP mutation handlers MUST call `install_skill`, `adopt_skill`, `update_skill`, `rollback_skill`, and `uninstall_skill` directly and **MUST NOT** acquire `_library_write_lock` themselves; locking on `<library>/.agc-lock` (`fcntl.flock`) is non-reentrant per open file description and owned exclusively by `agc_core.skills_manager`.

### Structured `AgcBlockedError` -> HTTP Status Mapping
- Never swallow or downgrade blocks. Every `AgcBlockedError` (mapped or unmapped) returns JSON `{"status": "BLOCKED", "reason": exc.reason, "exit_code": exc.code, "is_authorization_or_pass": false, ...extra}`:
  - `409 Conflict`: `LIBRARY_LOCK_BUSY`, `DUPLICATE_RESOURCE_NAME`, `REQUIRED_BY_WORKFLOW`, `ALREADY_MANAGED_SKILL`, `NO_ROLLBACK_REVISION`
  - `403 Forbidden`: `EXTERNAL_RESOURCE_PROTECTED`, `UNMANAGED_LIBRARY_SKILL`, `RESTRICTED_LICENSE`, `UNVERIFIED_LICENSE`, `SECURITY_CHECK_FAILED`, `UNAPPROVED_GOVERNANCE_KIND`, `PATH_TRAVERSAL_BLOCKED`, `UNSAFE_SYMLINK`
  - `404 Not Found`: `SKILL_NOT_FOUND`, `NOT_MANAGED_SKILL`, `UNKNOWN_SKILL`, `ROLLBACK_REVISION_NOT_FOUND`, `WORKFLOW_NOT_FOUND`, `DOC_NOT_FOUND`
  - `422 Unprocessable Entity`: `PACKAGE_DRIFT_DETECTED`, `INCOMPATIBLE_HARNESS`, `ADOPTED_SKILL_NO_UPSTREAM`, `SOURCE_FETCH_FAILED`, `SOURCE_NOT_FOUND`, `GIT_EXECUTION_FAILED`, `REF_REQUIRES_GIT_SOURCE`, `DUPLICATE_SOURCE_SKILL`, `SKILL_NOT_FOUND_IN_SOURCE`, `NO_SKILLS_FOUND_IN_SOURCE`, `SKILL_SELECTION_REQUIRED`, `UNSUPPORTED_FRONTMATTER`, `INVALID_*` (including `INVALID_FRONTMATTER`, `INVALID_SKILL_NAME`, `INVALID_SOURCE`, `INVALID_SOURCE_ROOT`)
  - `500 Internal Server Error` (plus **Default Fallback** for any unmapped `AgcBlockedError.reason`): `IO_ERROR`, `STATE_IO_ERROR`, `UNINSTALL_IO_ERROR`, `CORRUPT_LOCKFILE`, `CORRUPT_BACKUP_SNAPSHOT`, `MISSING_BACKUP_SNAPSHOT`, `MISSING_INSTALLED_SKILL`, `BACKUP_VERIFICATION_FAILED`, `MISSING_CATALOG_ASSET`, `MISSING_OR_INVALID_CATALOG`, `UNKNOWN_SOURCE_ROOT`, and any future/unlisted `AgcBlockedError` (never bare text `500`, never swallowed).

---

## 5. UI Views & Safe DOM Rendering (`agc_studio/static/`)

Seven focused navigation views with zero empty placeholder pages and zero external CDN assets:
1. **Overview:** KPI cards (Total / Managed / Unmanaged / External Skills, Workflows, Live Integrity Status `VERIFIED`/`DRIFTED`/`BLOCKED`), library path & source roots, quick "Verify All" action, advisory & POSIX lock scope notice.
2. **Skills Library:** Search input, Ownership filter, Source Root filter, Sort dropdown, sortable table + right detail drawer showing ownership badge, integrity badge, license, commit, dependency pills (`requires` & `missing_dependencies`), **File Tree Browser** (`SKILL.md`, `references/`, `scripts/`, `assets/`), and **contextual Lifecycle Actions** (External skills strictly read-only with clear explanation).
3. **Discover & Install:** Explicit repository source search (`owner/repo`, Git URL, local path + query/domain + explicit disclaimer: *searches the specified repository only, NOT a global internet index*) -> Inspect modal (commit, version, license class, script inventory, security scan findings) -> explicit single-skill Install button (`allow_unlicensed` opt-in strictly gated for `unknown` licenses with copyright warning).
4. **Workflows & Graph:** Workflow cards (`work_classes`, `domains`, `required_skills`, `optional_skills`), **Interactive Read-Only SVG Dependency Graph** (Workflow -> Required [solid] / Optional [dashed] / Skill `requires` [dotted], clickable node highlight + clear banner: *Read-only governance relationship view — NOT an execution engine*), plus Workflow `SKILL.md` viewer.
5. **Governance & Settings:** Whitelisted Governance File Browser (`catalog.json`, `skills-lock.json`, `INSTALL_MANIFEST.json`, `GEMINI.md`, `AGENTS.md`, `agc-integration/SKILL.md`) with SHA-256, Git branch/commit/diff tab, Source Roots table, and runtime/security metadata.
6. **Agents Integration:** Diagnostic cards for **Antigravity**, **OMP**, and **Codex** showing strict state badges (`VERIFIED` / `DEPLOYED` / `NOT CONFIGURED` / `UNKNOWN OR UNSUPPORTED`), binary/version, native MD `lstat` state, CLI/Integration Skill/Central Library paths, Verified vs. Unverified capability lists, **Normal Agent vs. Read-Only Reviewer** comparison table, and collapsible read-only Permission/Sandbox guidance (zero config edits).
7. **History & Verification:** Managed skill revision history timeline with per-revision Rollback triggers, quarantined `unverified-*` backup directories clearly labeled `verified: false` (non-promotable), and full Verify report panel.

---

## 6. Bidirectional Acceptance & Verification Matrix (`§8`)

Automated `unittest` suite (`tests/test_studio.py`) against isolated temp libraries and local git fixture repos will prove all 11 acceptance criteria plus security, diagnostics, and static checks:

| # | Acceptance Criterion (`§8`) | Deterministic Proof Method |
|---|---|---|
| 1 | GUI & CLI see same central library | Compare `GET /api/skills` against `agc_core.cli` `discover` JSON on the same library |
| 2 | GUI install -> CLI `discover` finds it | `POST /api/skills/search` -> `inspect` -> `install` -> subprocess `agc discover` & `agc skill verify` |
| 3 | CLI update -> GUI reflects state | Subprocess `agc skill update` on v2 commit -> `GET /api/skills` & `GET /api/history` reflect new hash/revision |
| 4 | GUI rollback -> integrity `verify` passes | `POST /api/skills/rollback` -> `POST /api/skills/verify` + CLI `agc skill verify` exit `0` + quarantine test |
| 5 | External resources protected | `POST /api/skills/{update,rollback,uninstall}` on `external` skill -> `403 EXTERNAL_RESOURCE_PROTECTED` |
| 6 | Failures report clear error & recovery | Missing `source`, missing skill, `REQUIRED_BY_WORKFLOW`, invalid path traversal -> structured JSON error payloads |
| 7 | GUI never bypasses license/integrity/ownership | `AGPL` (`RESTRICTED_LICENSE`), `unknown` (`UNVERIFIED_LICENSE`), malicious script (`SECURITY_CHECK_FAILED`), workflow-kind (`UNAPPROVED_GOVERNANCE_KIND`), `unmanaged_library` (`UNMANAGED_LIBRARY_SKILL`) |
| 8 | CLI & GUI share mutex (`fcntl.flock`) | Hold `<lib>/.agc-lock` via `fcntl.flock` while calling GUI mutation -> verify `409 LIBRARY_LOCK_BUSY` & intact lockfile |
| 9 | Closing GUI leaves AGC working | Stop server cleanly -> CLI `discover`, `resolve`, `load`, `skill verify` succeed with `0` lingering processes |
| 10 | Zero second SSOT created | Assert library directory contains zero DBs/extra lock/catalog files |
| 11 | Removing GUI leaves AGC Core intact | Verify `git diff origin/main -- agc_core/` is empty; run all 16 existing `agc_core` tests without `agc_studio` imported |

Plus:
- **Real Rendered GUI Verification:** Launch `agc_studio` against an isolated sanitized `/tmp` demo library, capture `1440x960` PNG screenshots of all main views via headless Google Chrome, check `--dump-dom` / zero runtime errors, and visually inspect the rendered PNGs.
- **Static & Privacy Checks:** `python3 -m unittest discover -s tests -v`, `python3 -m compileall -q agc_core agc_studio tests`, AST complexity audit, `git diff --check`, privacy grep, BEFORE/AFTER SHA-256 verification of live `~/.local/share/agc/`, `~/.gemini/`, `~/.omp/`, and `~/Coding/Prj_Review/`.
