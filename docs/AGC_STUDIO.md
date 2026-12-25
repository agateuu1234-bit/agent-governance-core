# AGC Studio — Optional Local Governance Management UI (v1.0)

> **Core Principle:** *One Central Library. One Shared Integration Skill. One AGC Core. One Source of Truth. Optional GUI. Native Permissions Remain Native.*

`AGC Studio` (`agc_studio` / `python3 -m agc_studio`) is an optional, purely local desktop management web application for Agent Governance Core (AGC). It shares the **exact same** `agc_core` Python modules, `<library>/catalog.json`, `<library>/skills-lock.json`, optional `<library>/profile.json`, and central skill store as the `agc` CLI.

Closing AGC Studio **never** interrupts `agc` CLI commands or any AI agent (`Antigravity`, `OMP`, `Codex`, `Claude Code`). There is no background daemon, no independent SQL database, no separate trust store, and no Agent × Skill copy matrix.

---

## Architecture & Direct Reuse of `agc_core`

- **Runtime:** Python `>= 3.11` standard library only (`http.server.ThreadingHTTPServer`, `secrets`, `hmac`, `json`, `pathlib`, `argparse`, `webbrowser`). Zero third-party Python or Node/npm runtime dependencies (`pyproject.toml` `dependencies = []`).
- **UI Assets (Modular Vanilla ES2020, Zero Build Step):** Static HTML/CSS/JS served from `agc_studio/static/` via an explicit `STATIC_ASSETS` filename allowlist in `agc_studio/server.py` (`/styles.css`, `/flowchart.js`, `/d3_views.js`, `/ai_views.js`, `/app.js`). All modules use safe DOM builders (`el`, `svgEl`, `textContent`, `createTextNode`, `addEventListener`), with **zero** `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `eval(`, `new Function(`, inline `<script>` bodies, or inline `on*=` HTML event handlers.
- **Direct Reuse:** `agc_studio.server`, `workflow_api.py`, `d3_api.py`, `ai_api.py`, and `diagnostics.py` call `agc_core` directly in-process.
- **Zero Coupling Reverse Direction:** `agc_core/` contains zero references to `agc_studio` (`git diff d58c9dc -- agc_core/` is empty).

### Concurrency & Lock Discipline

- `agc_core.skills_manager` already protects all central library mutations (`install`, `adopt`, `update`, `rollback`, `uninstall`) using a non-reentrant POSIX `fcntl.flock` lock on `<library>/.agc-lock` (with a 5-second timeout raising `LIBRARY_LOCK_BUSY`).
- **Ownership Rule:** HTTP POST handlers in `agc_studio.server` MUST NOT wrap `skills_manager` calls in an extra `_library_write_lock` (doing so would self-deadlock on non-reentrant `flock`). Concurrent CLI and Studio mutations contend cleanly on `.agc-lock`, surfacing `409 Conflict` (`LIBRARY_LOCK_BUSY`) in the GUI without partial artifacts.
- **Cross-Platform Honesty Note:** Full POSIX `fcntl.flock` write locking is verified on **macOS** and **Linux**. Full locking and process isolation on **Windows** are **not** verified or claimed in Track C MVP.

---

## Security & Trust Boundaries

1. **Loopback-Only Binding (`Fail-Closed`):** `StudioConfig` and CLI `--host` strictly accept only `127.0.0.1` or `localhost`. Any non-loopback address (such as `0.0.0.0` or LAN IPs) is refused with exit code `2` and `NON_LOOPBACK_HOST_REFUSED`.
2. **Host Header Validation:** Every request checks `Host` against `127.0.0.1:<port>` or `localhost:<port>`, returning `403 FORBIDDEN_HOST` against DNS rebinding attacks.
3. **Ephemeral Token + `HttpOnly` Cookie + CSRF:**
   - Each server process generates a fresh 256-bit `secrets.token_urlsafe(32)` token plus a random `secrets.token_urlsafe(24)` CSRF secret.
   - Visiting `/?token=<session_token>` sets an `HttpOnly; SameSite=Strict` session cookie via `302` redirect to `/`.
   - All `POST /api/...` mutations require authentication (either the `agc_studio_session` cookie or `X-AGC-Token` header), a matching `X-AGC-CSRF` header validated via `hmac.compare_digest` (`403 CSRF_TOKEN_INVALID`), and — whenever an `Origin` header is present — a matching loopback `Origin` (`http://127.0.0.1:<port>` or `http://localhost:<port>`, else `403 FORBIDDEN_ORIGIN`).
4. **Content Security Policy & Static Allowlist:** Responses set strict CSP (`default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'`) and `X-Content-Type-Options: nosniff`. Only paths explicitly listed in `STATIC_ASSETS` are served via `resolve_safe_path(STATIC_DIR, filename)` after session authentication (`401` unauthenticated; `404` on traversal or unknown files). Every `POST` request uses `apiPost` sending `X-AGC-CSRF` + `credentials: "same-origin"` (strict loopback `Origin`/`Referer` + CSRF enforcement on `MUTATION_ENDPOINTS` and `AI_STRICT_ORIGIN_ENDPOINTS`).
5. **Safe Bundle File Inspection:** `/api/skills/<name>/files` and `/api/skills/<name>/file?path=...` resolve files strictly through `agc_core.resolver.resolve_safe_path`, rejecting `..` traversal (`403 PATH_TRAVERSAL_BLOCKED`) and out-of-root symlinks (`403 UNSAFE_SYMLINK`), and cap file previews at 256 KiB.
6. **Governance & External Protection Preserved:**
   - External skills (`ownership == "external"`) are strictly read-only (`403 EXTERNAL_RESOURCE_PROTECTED` on update/rollback/uninstall).
   - Unmanaged library skills (`ownership == "unmanaged_library"`) cannot be uninstalled unless explicitly adopted first (`403 UNMANAGED_LIBRARY_SKILL`).
   - Workflow-required skills cannot be uninstalled (`409 REQUIRED_BY_WORKFLOW`).
   - Third-party license, static security, and `unapproved-governance-kind` gates fail closed before entering `<library>/skills/` (`403`).
   - Native agent configurations, sandbox rules, `settings.json`, `config.yml`, `config.toml`, and read-only Reviewer flags (`--no-context-files --no-rules --no-skills --no-tools --tools read,grep,glob`) are **read-only diagnostics only** and never modified by AGC Studio.

---

## Views & Capabilities (v1.0)

| View | Module / Backing API | Write Actions |
|---|---|---|
| **Overview** | `app.js` · `/api/overview` | Global Verify trigger |
| **Skills Library** | `app.js` · `/api/skills*` | Verify, Adopt, Update, Rollback, Uninstall |
| **Discover & Install** | `app.js` · `/api/skills/search`, `inspect`, `install` | Install single skill (explicit unknown-license opt-in checkbox when applicable) |
| **Workflows & Flowchart** | `flowchart.js` + `app.js` · `/api/workflows`, `/api/workflows/<id>/flowchart`, `validate`, `render-diff`, `save` | Default **`Stage Flowchart`** SVG (`start`/`end`/`stage`/`decision`/`review_gate`/`skill_ref`/`sub_workflow` + visual-only synthetic `policy_ref` badges, directed `<marker>` paths incl. curved `loop_back`, `authority_mode`, `STALE_GRAPH`, `undefined_branches`, Node Inspector, live 8-check validation) + **`Dependency Graph`** tab + **Manual Structured Workflow Designer** (`structured_ssot` only; `derived_from_markdown` strictly read-only) |
| **Governance & Settings** | `app.js` + `d3_views.js` · `/api/governance*`, `/api/profile*`, `/api/onboard/*` | 3 sub-tabs: **`Overview & Docs`** (read-only allowlisted browser), **`Visual Profile Designer`** (matched-set route editor, key-allowlist serializer, `NON_OVERRIDABLE_STRIP_WARNING` confirmation, `expected_before_sha256`), **`Basic Onboarding`** (zero-AI `preserve`/`minimal_adaptation`, 5-point external workflow safety checks, `expected_before_hashes`) |
| **Agents Integration** | `d3_views.js` · `/api/agents`, `/api/adapters/switch` | All 4 adapters (`Antigravity`, `OMP`, `Codex`, `Claude Code`) with honest `verified`/`unverified` pills; `Preview Diff` (with `precedence_chain`) read-only for all 4; **`One-Click Deploy` strictly disabled unless `one_click_switch_allowed === true`**; `Restore Backup` keyed by `(agent, scope, project_dir)` |
| **History & Verify** | `app.js` · `/api/history`, `/api/skills/verify`, `rollback` | Rollback to verified revision |
| **AI-min & Benchmarks** | `ai_views.js` · `/api/ai/plan`, `propose`, `validate-proposal`, `/api/benchmark/compare` | Default-OFF advisory panel (`ai_opt_in` unchecked by default gates `Generate Diff Proposal`; aligned `plan_digest` binding; read-only deterministic proposal validator; never overrides `E`/`M`/`U` or counts as Review `PASS`) + controlled fixed-case A/B benchmark comparator with fail-closed `AB_CONTROL_MISMATCH` / `AB_CASE_SET_MISMATCH` banners |

---

## Running AGC Studio

```bash
# Directly from repository checkout
python3 -m agc_studio \
  --library ~/.local/share/agc/library \
  --manifest ~/.local/share/agc/INSTALL_MANIFEST.json \
  --window

# Headless / manual URL mode (for debugging or scripted tests)
python3 -m agc_studio \
  --library /path/to/library \
  --source-root ext=/path/to/external-skills \
  --no-browser \
  --print-url
```

If `agc` is installed with editable or package entry points (`pyproject.toml` exposes `agc-studio = "agc_studio.__main__:main"`), `agc-studio` starts the same entrypoint. For locked local macOS releases under `~/.local/share/agc/current/`, an isolated `~/.local/bin/agc-studio` wrapper (`python3 -P -m agc_studio`) plus optional double-click launchers (`~/.local/share/agc/AGC Studio.command` and `~/Applications/AGC Studio.app`) provide one-click startup without any background daemon (`SIGHUP`/`SIGINT`/`SIGTERM` stop the server cleanly). When `--window` is passed on macOS and `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome` is present, Studio launches Chrome in standalone `--app=<url>` window mode; otherwise it falls back cleanly to `webbrowser.open(url)`.

## Surgical Rollback

Because `AGC Studio` stores **zero persistent daemon state**, **zero databases**, and leaves all central library files and native agent configurations untouched at rest:

1. Stop the `python3 -m agc_studio` / `agc-studio` process (`Ctrl+C`, Terminal close/`SIGHUP`, or `SIGTERM`).
2. To revert code or entry points, check out `main` or remove any optional local wrapper/launchers (`rm -f ~/.local/bin/agc-studio ~/.local/share/agc/"AGC Studio.command" && rm -rf ~/Applications/"AGC Studio.app"`) or editable install — `<library>/catalog.json`, `<library>/skills-lock.json`, installed skill packages, `.agc/tasks/*.json`, and native `GEMINI.md` / `AGENTS.md` files continue working with `agc` CLI unchanged.

## Deferred & Unverified Scope

- `product_experience` UI visual review: **`OWNER_DEFERRED (2026-12-25)`** (`chatgpt_codex` 7d exhausted; explicitly deferred by Owner and never substituted with L2 text review).
- Real host live-session attestation for `OMP` and `Claude Code` adapters (`unverified` until `live_execution` evidence is recorded).
- Global cross-ecosystem skill search index (Studio intentionally wraps explicit user-specified sources).
- Windows native lock backend replacement, Option B offline editable install, and native code-signed Electron/Swift wrappers.
