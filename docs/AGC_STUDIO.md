# AGC Studio — Optional Local Governance Management UI (Track C MVP)

> **Core Principle:** *One Central Library. One Shared Integration Skill. One AGC Core. One Source of Truth. Optional GUI. Native Permissions Remain Native.*

`AGC Studio` (`agc_studio` / `python3 -m agc_studio`) is an optional, purely local desktop management web application for Agent Governance Core (AGC). It shares the **exact same** `agc_core.resolver` and `agc_core.skills_manager` Python functions, `<library>/catalog.json`, `<library>/skills-lock.json`, and central skill store as the `agc` CLI.

Closing AGC Studio **never** interrupts `agc` CLI commands or any AI agent (`Antigravity`, `OMP`, `Codex`). There is no background daemon, no independent SQL database, no separate trust store, and no Agent × Skill copy matrix.

---

## Architecture & Direct Reuse of `agc_core`

- **Runtime:** Python `>= 3.11` standard library only (`http.server.ThreadingHTTPServer`, `secrets`, `hmac`, `json`, `pathlib`, `argparse`, `webbrowser`). Zero third-party Python or Node/npm runtime dependencies (`pyproject.toml` `dependencies = []`). *(Test suite prerequisite: `node` on `PATH` is required to run the full automated test suite — specifically UI JavaScript DOM checks in `tests/test_studio.py` `test_11` — and is not a runtime dependency of AGC Studio.)*
- **UI Assets:** Static HTML/CSS/ES5-compatible vanilla JavaScript served from `agc_studio/static/` using DOM helpers (`textContent` + `createElement`, never `innerHTML`) and inline read-only SVG workflow dependency rendering.
- **Direct Reuse:** `agc_studio.server` imports and invokes `agc_core.resolver` (`load_catalog`, `load_lockfile`, `parse_source_roots`, `resolve_safe_path`) and `agc_core.skills_manager` (`list_skills`, `search_skills`, `inspect_skill`, `install_skill`, `adopt_skill`, `update_skill`, `rollback_skill`, `uninstall_skill`, `verify_skills`) directly inside the same Python process.
- **Zero Coupling Reverse Direction:** `agc_core/` contains zero imports or runtime references to `agc_studio`.

### Concurrency & Lock Discipline

- `agc_core.skills_manager` already protects all central library mutations (`install`, `adopt`, `update`, `rollback`, `uninstall`) using a non-reentrant POSIX `fcntl.flock` lock on `<library>/.agc-lock` (with a 5-second timeout raising `LIBRARY_LOCK_BUSY`).
- **Ownership Rule:** HTTP POST handlers in `agc_studio.server` MUST NOT wrap `skills_manager` calls in an extra `_library_write_lock` (doing so would self-deadlock on non-reentrant `flock`). Concurrent CLI and Studio mutations contend cleanly on `.agc-lock`, surfacing `409 Conflict` (`LIBRARY_LOCK_BUSY`) in the GUI without partial artifacts.
- **Cross-Platform Honesty Note:** Full POSIX `fcntl.flock` write locking is verified on **macOS** and **Linux**. Full locking and process isolation on **Windows** are **not** verified or claimed in Track C MVP.

---

## Security & Trust Boundaries

1. **Loopback-Only Binding (`Fail-Closed`):** `StudioConfig` and CLI `--host` strictly accept only `127.0.0.1` or `localhost`. Any non-loopback address (such as `0.0.0.0` or LAN IPs) is refused with exit code `2` and `NON_LOOPBACK_HOST_REFUSED`.
2. **Host Header Validation:** Every request checks for a single `Host` header matching `127.0.0.1:<port>` or `localhost:<port>`, returning `403 FORBIDDEN_HOST` (including on duplicate `Host` headers) against DNS rebinding attacks.
3. **Ephemeral Token + `HttpOnly` Cookie + CSRF + Origin Contract:**
   - Each server process generates a fresh 256-bit `secrets.token_urlsafe(32)` token plus a random `secrets.token_urlsafe(24)` CSRF secret.
   - Visiting `/?token=<session_token>` sets an `HttpOnly; SameSite=Strict` session cookie via `302` redirect to `/`.
   - API requests fail closed (`401 UNAUTHORIZED`) on any duplicate `Cookie` or duplicate `X-AGC-Token` header without falling back to the other credential channel.
   - All `POST /api/...` mutations require valid authentication (either the `agc_studio_session` cookie or `X-AGC-Token` header), a matching single `X-AGC-CSRF` header validated via `hmac.compare_digest` (`403 CSRF_TOKEN_INVALID`), and single/non-duplicate `Origin` validation (`403 FORBIDDEN_ORIGIN` on duplicate `Origin`, whenever `Origin` is present and does not equal `http://<Host>`, or whenever cookie authentication is used with a missing/`null`/mismatched `Origin`; non-browser `X-AGC-Token` + `X-AGC-CSRF` callers may omit `Origin`).
4. **Content Security Policy:** Responses set strict CSP (`default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'`) and `X-Content-Type-Options: nosniff`.
5. **Safe Bundle File Inspection:** `/api/skills/<name>/files` and `/api/skills/<name>/file?path=...` resolve files strictly through `agc_core.resolver.resolve_safe_path`, rejecting `..` traversal (`403 PATH_TRAVERSAL_BLOCKED`) and out-of-root symlinks (`403 UNSAFE_SYMLINK`), and cap file previews at 256 KiB.
6. **Governance & External Protection Preserved:**
   - External skills (`ownership == "external"`) are strictly read-only (`403 EXTERNAL_RESOURCE_PROTECTED` on update/rollback/uninstall).
   - Unmanaged library skills (`ownership == "unmanaged_library"`) cannot be uninstalled unless explicitly adopted first (`403 UNMANAGED_LIBRARY_SKILL`).
   - Workflow-required skills cannot be uninstalled (`409 REQUIRED_BY_WORKFLOW`).
   - Third-party license, static security, and `unapproved-governance-kind` gates fail closed before entering `<library>/skills/` (`403`).
   - Native agent configurations, sandbox rules, `settings.json`, `config.yml`, `config.toml`, and read-only Reviewer flags (`--no-context-files --no-rules --no-skills --no-tools --tools read,grep,glob`) are **read-only diagnostics only** and never modified by AGC Studio.

---

## Views & Capabilities (MVP)

| View | Capability | Write Actions |
|---|---|---|
| **Overview** | Library counts, integrity summary, registered source roots, platform note | Global Verify trigger |
| **Skills Library** | Filter by query/ownership/source root, sort, inspect canonical path/deps/package SHA-256, view `SKILL.md`, `references/`, `scripts/`, `assets/` | Verify, Adopt, Update, Rollback, Uninstall |
| **Discover & Install** | Search an **explicit** GitHub `owner/repo`, Git URL, or local directory (not a global internet index); inspect commit, license class, and static risk findings (never executing third-party scripts) | Install single skill (with explicit unknown-license opt-in checkbox when applicable) |
| **Workflows & Graph** | Workflow cards, read-only SVG dependency graph (`required_skills`, `optional_skills`, skill `requires`) with node click highlighting, `SKILL.md` viewer | None (read-only) |
| **Governance & Settings** | Allow-listed read-only browser for `catalog.json`, `skills-lock.json`, `INSTALL_MANIFEST.json`, `agc-integration/SKILL.md`, native entries, git SHA/dirty state | None (read-only) |
| **Agents Integration** | Honest per-agent integration diagnostics (`Antigravity`, `OMP`, `Codex`) distinguishing `verified`, `deployed`, `not_configured`, and `unknown_or_unsupported`, plus normal vs. read-only Reviewer differences | None (read-only) |
| **History & Verify** | Lock revision backup table, quarantined `verified: false` unverified backups (non-promotable diagnostics), full verify output | Rollback to verified revision |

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

## Architectural Security & Hardening Guarantees (`v0.3.1`)

- **Inspect-to-Install Binding:** Discover inspections bind one-time `expected_commit` (without poisoning persistent `ref` for future updates), `expected_package_sha256`, `expected_license_sha256`, and strict raw+exec-mode (`0o777`) `expected_payload_sha256` digests (`409 INSPECTED_PACKAGE_MISMATCH` / `409 INSPECTED_COMMIT_MISMATCH` / `400 INVALID_EXPECTED_HASH` / `400 INVALID_EXPECTED_COMMIT`), invalidating stale UI inspections on input edits or mismatched installs while retaining all license, static security, and governance-kind checks.
- **Evidence-Accurate Agent Diagnostics:** Current-environment verification fails closed (`deployed` / `no_current_evidence`) unless `INSTALL_MANIFEST.json` `agent_verification_records` matches live binary version, native entry SHA-256, Integration Skill SHA-256, entry path, active release, `installed`, and `wired`; `PI_CODING_AGENT_DIR` is checked explicitly (`unknown_or_unsupported` if unconfirmed) and historical `T5` `workflow-routing` post-recovery gap is reported transparently.
- **HTTP Origin & Auth Precedence:** Browser cookie-authenticated `POST` requests strictly require an exact Host-matched same-origin `Origin` (`403 FORBIDDEN_ORIGIN` on missing, empty, `"null"`, or cross-origin/cross-alias `Origin`, even when `X-AGC-Token` is also supplied, plus `401 UNAUTHORIZED` on duplicate `Cookie`/`X-AGC-Token` headers and `403 FORBIDDEN_HOST`/`403 FORBIDDEN_ORIGIN` on duplicate `Host`/`Origin` headers); non-browser `X-AGC-Token` + `X-AGC-CSRF` callers may omit `Origin` but still fail `403 FORBIDDEN_ORIGIN` if a non-matching/`"null"` `Origin` is sent.
- **Bounded Previews, Read-Only Git Inspection & Safe Shutdown Drain:** Skill bundle files, allow-listed governance documents, and `/api/workflows/<name>/doc` read at most `MAX_READ_BYTES + 1` bytes from disk; Git document inspection uses strictly read-only, filter-free plumbing (`ls-files -s`, `cat-file -s`, `cat-file blob`, `rev-parse`, `GIT_OPTIONAL_LOCKS=0`, `-c core.fsmonitor=false`, Python `difflib`) and never invokes `git status` or `git diff`; `run_studio` cancels active `_run_git` process groups and cancellable local copy/backup staging cleanly, emits best-effort non-blocking `SHUTDOWN_COMMIT_WAIT_TIMEOUT` / `SHUTDOWN_DRAIN_TIMEOUT` JSON telemetry to stderr (skipping/dropping without stalling shutdown if stderr is closed or blocked), sweeps abandoned forward write-staging directories under `.agc-staging` on the next exclusive library write lock while preserving `.undo-*` backups, and exits `1` on drain timeout.

## Surgical Rollback

Because `AGC Studio` stores **zero persistent daemon state**, **zero databases**, and leaves all central library files and native agent configurations untouched at rest:

1. Stop the `python3 -m agc_studio` / `agc-studio` process (`Ctrl+C`, Terminal close/`SIGHUP`, or `SIGTERM`).
2. To switch between locked releases during a quiet maintenance window (using per-path temp+`os.replace` writes, preserving `<AGC_HOME>/library/` and `skills-lock.json` read-only, and removing Studio launchers cleanly when rolling back to a pre-GUI release such as `v0.2.2`), use:
   ```bash
   RELEASE_NAME="v0.3.1-649cb90" # substitute installed v0.3.1+ release dir
   TARGET_RELEASE="v0.3-649cb90"
   python3 "$HOME/.local/share/agc/releases/$RELEASE_NAME/examples/integrations/agc-release.py" rollback --to "$TARGET_RELEASE"
   ```
3. To remove optional local Studio launchers manually: `rm -f ~/.local/bin/agc-studio ~/.local/share/agc/"AGC Studio.command" && rm -rf ~/Applications/"AGC Studio.app"` — `<library>/catalog.json`, `<library>/skills-lock.json`, installed skill packages, `.agc/tasks/*.json`, and native `GEMINI.md` / `AGENTS.md` files continue working with `agc` CLI unchanged.

## Deferred Post-MVP Scope

- Visual workflow graph editing and governance policy editing under explicit Git branch/diff/review workflows.
- Global cross-ecosystem skill search index (Track C MVP intentionally wraps `agc_core.skills_manager.search_skills` against explicit user-specified repositories/directories).
- Windows lock backend replacement or native code-signed Electron/Swift wrappers.
