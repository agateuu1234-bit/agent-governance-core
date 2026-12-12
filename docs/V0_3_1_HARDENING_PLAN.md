# Implementation Plan — AGC v0.3.1 Correctness & Hardening Closure (`WP-V031-01`)

- **Work Package:** `WP-V031-01` (`AGC v0.3.1 — Correctness & Hardening Closure`)
- **Workflow Level:** `W2 — Standard` (`development`, `workflow-routing` V1.1.1; bounded high-risk hardening fixes with zero architecture redesign or new product features)
- **Branch:** `fix/agc-v031-hardening` (from `main` @ `649cb90ddd9debd8b3830a4da665efc4073e10dd`)
- **License:** `Apache-2.0`
- **Review Gates:** `V031-PLAN` (`L2`, fresh 6-round budget) -> Implementation + Full Verification -> `V031-PREPR` (`L3 Flagship`, fresh 6-round budget per `review-routing` §2 because changes affect HTTP Origin/CSRF auth boundaries, inspect-to-install integrity, rollback consistency, and shutdown drain safety).
- **Historical & Governance Records Preserved:** Historical `WP-03` remains `BLOCKED_AT_EXTENDED_CAP_8_OF_8` (`8/8`, `CHANGES_REQUIRED`); Track C `TC-PLAN` (`2/6`) and `TC-PREPR` (`4/6 PASS`) remain closed/unmodified; Original Phase 4 / Phase 5 remain `HOLD`.

---

## 1. Strict Prohibitions & Non-Goals

Must NOT modify:
- `~/.gemini/config/GEMINI.md`, `~/.omp/agent/AGENTS.md`, `~/.codex/AGENTS.md`, `skills/agc-integration/SKILL.md`
- `workflow-routing`, `engineering-quality`, `review-routing`, `resource-routing`, `review-models.yaml`, Superpowers
- Agent permissions, Sandbox settings, `settings.json`, `config.yml`, `config.toml`, Reviewer launch flags
- Official Central `catalog.json`, `skills-lock.json`, or the 3 installed managed marketing skills (`content-strategy`, `copywriting`, `social`)

Explicitly out of scope (zero scope creep, zero third-party runtime dependencies, `$0.00` cash):
- No workflow visual editor, no online global skills search index, no new agent integrations, no Codex main-agent verification, no database, no daemon, no auto-updater service, no `T1–T6` rerun, no `Auto-Compact` hooks.

---

## 2. Targeted Fixes & Acceptance Criteria

### 2.1 Inspect-to-Install Consistency (`agc_core/skills_manager.py`, `agc_core/cli.py`, `agc_studio/server.py`, `agc_studio/static/app.js`)
- **Root Cause:** `renderDiscover()` in `agc_studio/static/app.js` displays commit/license/security from `POST /api/skills/inspect`, yet installs with `{source: state.discoverSource, skill, subpath, allow_unlicensed}` — omitting the inspected immutable `ref` (commit SHA) and package integrity digest (`package_sha256`), and allowing mutable page inputs or upstream updates between Inspect and Install to silently install uninspected contents.
- **Fix:**
  - `agc_core/skills_manager.py`:
    - Add `SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")` and optional backward-compatible keyword args `expected_package_sha256: str | None = None` and `cancel_event: threading.Event | None = None` to `install_skill(...)`.
    - Validate `expected_package_sha256` format pre-fetch (`INVALID_EXPECTED_HASH`, exit `2` -> HTTP `400`).
    - Inside `_library_write_lock`:
      1. Fetch via `_fetch_source_to_dir(source, stage_root / "repo", ref)`.
      2. If `ref` matches `COMMIT_SHA_RE` and `src_type == "git"`, verify fetched `commit` starts with `ref` (case-insensitive), else raise `AgcBlockedError("INSPECTED_COMMIT_MISMATCH", ...)` (`409`).
      3. Run full `_validate_candidate_package(...)` (governance `kind`, license, static security scan, name collision — NEVER skipped even when pinned).
      4. If `expected_package_sha256` is set and `meta["package_sha256"] != expected_package_sha256`, fail BEFORE `_swap_staged_dir` and BEFORE `_save_lockfile` with `AgcBlockedError("INSPECTED_PACKAGE_MISMATCH", ...)` (`409`).
  - `agc_core/cli.py`: expose optional `--expected-package-sha256` on `skill install`.
  - `agc_studio/server.py`: map `INSPECTED_PACKAGE_MISMATCH` (`409`), `INSPECTED_COMMIT_MISMATCH` (`409`), `INVALID_EXPECTED_HASH` (`400`), `OPERATION_CANCELLED` (`503`); pass `expected_package_sha256` and `cancel_event` in `/api/skills/install`.
  - `agc_studio/static/app.js`:
    - Search/Inspect binds `ref` to immutable `sk.commit` when `source_type === "git"`.
    - Track `state.inspectedSourceInput`; editing `srcIn` invalidates `state.inspectedSkill` & `state.inspectedSourceInput` inside a separate results container without breaking input focus and warns the user to re-search/re-inspect.
    - Install reads `source`, `skill`, `subpath`, `ref` (`sk.source_type === "git" ? sk.commit : null`), and `expected_package_sha256: sk.package_sha256` exclusively from the validated `state.inspectedSkill.skill`; on `INSPECTED_PACKAGE_MISMATCH` / `INSPECTED_COMMIT_MISMATCH` / `SOURCE_FETCH_FAILED`, clears stale inspection state and prompts re-inspection.

### 2.2 Agent Diagnostics Evidence Accuracy (`agc_studio/diagnostics.py`, `agc_studio/static/app.js`)
- **Root Cause:** `_build_antigravity_diag` hardcodes `empirical_verified=True`, `_build_omp_diag` accepts a bare unversioned `manifest["verified_agents"]` list, `collect_agent_diagnostics` only passes `manifest` to `_build_omp_diag`, `PI_CODING_AGENT_DIR` is ignored, and Antigravity capability bullets omit the `T5` `workflow-routing` read gap.
- **Fix:**
  - Update `collect_agent_diagnostics(...)` to pass `manifest` to all three builders (`_build_antigravity_diag`, `_build_omp_diag`, `_build_codex_diag`) plus `active_release_name` (from `lib_dir.parent / "current"` resolved basename if present).
  - Replace hardcoded `True` and the bare `verified_agents` list shortcut with unified `_evaluate_current_env_verification(...)` checking optional `manifest.agent_verification_records[agent_id]` (a dict whose schema is `{verified_agent_version, verified_entry_sha256, verified_skill_sha256, optional verified_entry_path, optional verified_release}`) against live observed values (`binary_version`, `entry_state.get("sha256")`, `skill_state.get("sha256")`, `str(entry_path)`, `active_release_name`).
  - Live `INSTALL_MANIFEST.json` currently has **no** `agent_verification_records` (and for `v0.3.1` deployment no `T1–T6` rerun is performed), so `_evaluate_current_env_verification` fails closed with `no_current_evidence` and accurately reports Antigravity as `"deployed"` (never falsely `"verified"`). Both the fail-closed `"deployed"` path (missing/stale record) and the `"verified"` path (matching record) will be verified by unit tests.
  - Support `env: Mapping[str, str] | None = None` injection in `collect_agent_diagnostics(...)` / `_build_omp_diag(...)` and inspect `PI_CODING_AGENT_DIR` for OMP: if set and `<dir>/AGENTS.md` is missing or directory cannot be confirmed, mark `entry_path_source = "PI_CODING_AGENT_DIR (unconfirmed)"` and `status = "unknown_or_unsupported"` rather than silently falling back to `~/.omp/agent/AGENTS.md`.
  - Separate historical harness evidence from current-environment verification status in backend diagnostics and UI (`Historical Harness Evidence (Not Current-Env Proof)` + `Current Env Verification`), and explicitly record under Antigravity `unverified_capabilities` that `T5` verified `agc load --state` recovery while leaving a post-recovery `workflow-routing/SKILL.md` read gap (NOT a full governance-compliance `PASS`).

### 2.3 Bounded File Preview (`agc_studio/diagnostics.py`, `agc_studio/server.py`)
- **Root Cause:** `_read_text_snippet` calls `path.read_bytes()` (reading unbounded files into memory before slicing `[:max_bytes]`), `_entry_mentions_agc` reads unbounded text, and `/api/workflows/<name>/doc` calls `target.read_text()`.
- **Fix:**
  - Read at most `max_bytes + 1` bytes via `with path.open("rb") as fh: data = fh.read(max_bytes + 1)` in `_read_text_snippet` (and expose `read_bounded_text_preview`).
  - Bound `_entry_mentions_agc` similarly to `MAX_READ_BYTES`.
  - Switch `/api/workflows/<name>/doc` in `agc_studio/server.py` to `read_bounded_text_preview(target)` and include `"truncated": truncated`.

### 2.4 HTTP Security Contract (`agc_studio/server.py`)
- **Root Cause:** `_check_post_csrf_and_origin` uses `if origin and origin not in self._allowed_origins()`, allowing missing `Origin` (or empty `Origin` header) on browser Cookie-authenticated POST requests.
- **Fix:**
  - Replace `_is_authenticated(allow_header)` with `_authenticate_request(allow_header: bool = True) -> str | None` checking **cookie first** (`"cookie"`), then `X-AGC-Token` header if `allow_header` (`"token_header"`), else `None`. Cookie-first precedence ensures any request carrying a valid browser session cookie always undergoes strict same-origin `Origin` enforcement.
  - Update all 4 callers cleanly: `_serve_index_or_auth` (`allow_header=False`), `_serve_static` (`allow_header=False`), `do_GET /api/*` (`allow_header=True`), and `do_POST` (`allow_header=True`).
  - In `_check_post_csrf_and_origin(self, auth_mode: str)`:
    - When `auth_mode == "cookie"`: **require** non-empty `Origin` strictly in `self._allowed_origins()`; reject missing, empty, `"null"`, or cross-origin `Origin` with `403 FORBIDDEN_ORIGIN`.
    - When `auth_mode == "token_header"` (non-browser API client using `X-AGC-Token`): reject any present `Origin` header (including `""` or `"null"`) not in `self._allowed_origins()` with `403 FORBIDDEN_ORIGIN`; allow omitted `Origin` (`Origin` header absent) only alongside valid `X-AGC-Token` + `X-AGC-CSRF`.
  - Retain Host header check (`403 FORBIDDEN_HOST`), loopback-only bind, and process-scoped ephemeral token contract.

### 2.5 Deployment & Rollback Integrity (`examples/integrations/agc-release.py`)
- **Root Cause:** Prior rollback instructions updated `current` symlink and deleted launchers without restoring `INSTALL_MANIFEST.json`, risking manifest/CLI/GUI version drift, while naïve snapshots could threaten central `library/` skills.
- **Fix:**
  - Add stdlib-only `examples/integrations/agc-release.py` providing atomic `activate`, `snapshot` (to seed pre-existing releases), and `rollback` subcommands:
    - Snapshots `INSTALL_MANIFEST.json` per release under `<AGC_HOME>/manifests/<release>.json` using atomic `os.replace`.
    - Pre-existing releases (`v0.3-649cb90`, `v0.2.2-9c97910`) are seeded into `<AGC_HOME>/manifests/<release>.json` prior to `v0.3.1` activation; `rollback --to <release>` checks `<AGC_HOME>/manifests/<release>.json` first, falls back read-only to `<AGC_HOME>/releases/<release>/INSTALL_MANIFEST.json` if present, and fails closed (`MISSING_MANIFEST_SNAPSHOT`) if neither exists.
    - Switches `<AGC_HOME>/current` atomically via temp symlink + `os.replace`.
    - Writes ONLY `<AGC_HOME>/INSTALL_MANIFEST.json` atomically (`os.replace`) from the restored manifest snapshot (with `installed_version`, `pinned_merge_commit`, `stable_release_symlink.target`, `studio_launchers`, rollback commands, and read-only `managed_central_skills` list refreshed from current `skills-lock.json`); `<AGC_HOME>/manifests/<release>.json` and `<AGC_HOME>/library/` (`catalog.json`, `skills-lock.json`, `skills/`) are NEVER modified.
    - GUI-capability detection rule: target release supports AGC Studio iff `(<AGC_HOME>/releases/<release>/agc_studio/__main__.py).is_file()`; `activate`/`rollback` creates/updates `agc-studio` + macOS launchers when `True` and removes them when `False` (e.g. rolling back to pre-GUI `v0.2.2-9c97910`).

### 2.6 Version Identity Consistency (`agc_core/version.py`, `pyproject.toml`, `agc_core/`, `agc_studio/`, `examples/integrations/agc-wrapper.py`)
- **Root Cause:** `pyproject.toml`, `agc_core/__init__.py`, and `agc_studio/__init__.py` hardcoded `"0.1.0"`, diverging from `INSTALL_MANIFEST.json` and active release snapshots.
- **Fix:**
  - Single authoritative source: `agc_core/version.py` (`__version__ = "0.3.1"`).
  - `pyproject.toml` uses `dynamic = ["version"]` (`attr = "agc_core.version.__version__"`).
  - `agc_core/__init__.py` and `agc_studio/__init__.py` import `__version__` from `agc_core.version`.
  - Expose `--version` in `agc_core/cli.py` and `agc_studio/__main__.py`; `examples/integrations/agc-wrapper.py` explicitly lists `"--version"` alongside `"-h"`, `"--help"` (self-documenting passthrough parity) so `agc --version` runs cleanly without `INSTALL_MANIFEST.json`.
  - Extend `GET /api/overview` (`package_version`, `active_release`, `release_consistency`) and Overview UI to surface any version/symlink mismatch clearly.

### 2.7 Shutdown During Active Mutations (`agc_core/skills_manager.py`, `agc_studio/server.py`, `agc_studio/__main__.py`)
- **Root Cause:** `_run_git` uses blocking `subprocess.run` without timeout or cancellation support, so `drain_mutations(timeout=30.0)` cannot abort a slow network `git clone` cleanly, and `run_studio` discards the `drain_mutations` boolean return without reporting timeout.
- **Fix:**
  - Thread `cancel_event: threading.Event | None = None` from `StudioHTTPServer.cancel_event` -> `install_skill` / `update_skill` / `rollback_skill` / `uninstall_skill` -> `_fetch_source_to_dir` / `_stage_copy_for_promotion` / `_snapshot_dir_to_backup` -> `_run_git` and `_copy_tree_cancellable`.
  - Update `_run_git(..., cancel_event=None)` to use `subprocess.Popen` (with `start_new_session=True` on POSIX) polling `cancel_event` every `0.05s` (plus optional timeout), and wrap local directory copies & backup snapshots in `_copy_tree_cancellable` checking `cancel_event.is_set()` per file; if `cancel_event` triggers before library commit, terminate/kill any active `git` process group immediately and raise `AgcBlockedError("OPERATION_CANCELLED")`, letting `finally:` delete staging/backup artifacts cleanly before touching `<library>/skills/` or `skills-lock.json` (and sweeping any abandoned write-staging dirs under `.agc-staging` on the next `_library_write_lock`).
  - Also check `cancel_event.is_set()` right BEFORE `_swap_staged_dir` (and before `_snapshot_dir_to_backup` in `update_skill`, `rollback_skill`, and `uninstall_skill`).
  - On `drain_mutations` timeout, set `_commit_closed = True` and `cancel_event`, wait up to `commit_grace` (default `2.0s`) for any already-entered `commit_guard` atomic commit/restore (`SHUTDOWN_COMMIT_WAIT_TIMEOUT` is emitted to `stderr` if that wait exceeds `commit_grace`, while still waiting for the unrecoverable commit/restore to finish cleanly without leaving a split swap), and then wait up to remaining `commit_grace` for pre-commit cleanup.
  - Have `run_studio` return `bool` (`drained`) and emit structured `{"status": "SHUTDOWN_DRAIN_TIMEOUT", ...}` to `stderr` when not drained; `__main__.py` exits `0` when drained, `1` on drain timeout.

---

## 3. Regression Verification Matrix

1. Git Commit `A` inspected -> upstream moves to `B` -> install with inspected `ref=A` & `expected_package_sha256` installs `A`; mismatched hash fails `409 INSPECTED_PACKAGE_MISMATCH`; invalid hash format fails `400 INVALID_EXPECTED_HASH` (CLI exit `2`).
2. Local directory inspected -> content changes -> install blocked (`409 INSPECTED_PACKAGE_MISMATCH`), requires re-inspection; Discover UI clears inspection on source edits.
3. License/security/governance-kind gates remain fail-closed (`403`) even when inspected `ref` and `expected_package_sha256` are provided.
4. Agent diagnostics never hardcode `verified`; version/entry/skill/release changes downgrade to `deployed`; missing/unconfirmed `PI_CODING_AGENT_DIR` yields `unknown_or_unsupported`; T5 gap recorded accurately.
5. `> 512 KiB` previews in skill bundle, governance doc, and workflow doc read `<= MAX_READ_BYTES + 1` bytes from disk (verified via `open`/`read` spy).
6. Cookie POST rejects missing/`""`/`"null"`/cross-origin `Origin` (`403 FORBIDDEN_ORIGIN`); `X-AGC-Token` POST without `Origin` succeeds with valid `X-AGC-CSRF` and rejects bad CSRF (`403 CSRF_TOKEN_INVALID`); `X-AGC-Token` POST with present cross-origin/`"null"` `Origin` fails `403 FORBIDDEN_ORIGIN`; `Host` validation enforced.
7. Isolated `v0.3 -> v0.3.1 -> v0.3` (and `v0.2.2` pre-GUI lacking `agc_studio/`) upgrade & rollback via `agc-release.py` preserves skills installed in the central library while keeping `current`, manifest, CLI, and Studio launchers consistent.
8. Shutdown drain timeout cancels an in-flight slow `git clone` (`_run_git` `Popen`) cleanly, removes temp staging, reports `SHUTDOWN_DRAIN_TIMEOUT`, and leaves central library `VERIFIED`.
9. Single-source version `0.3.1` across `pyproject.toml`, `agc_core`, `agc_studio`, `agc --version`, `agc-studio --version`, `/api/overview`, and deployed `INSTALL_MANIFEST.json`.
10. Full `python3 -m compileall`, `python3 -m unittest discover -s tests -v`, `git diff --check`, zero personal path leak check, and live Studio startup/shutdown + BEFORE==AFTER SHA-256 verification.
