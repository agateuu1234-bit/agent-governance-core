# AGC Core v0.1 — Installation, Integration, Preview & Rollback Guide

This guide covers all 9 operational steps to run AGC Core v0.1 locally, reference an existing governance/skill library without duplication, register third-party skills, preview configuration changes, and cleanly roll back.

---

## 1. CLI Installation or Local Reference

AGC Core v0.1 requires **Python >= 3.11** and **zero third-party runtime packages**.

### Option A — Default-Configured CLI Wrapper + Direct Module Invocation (zero install deps, works offline)
```bash
PYTHONPATH=/path/to/agent-governance-core python3 -P -m agc_core --help
```
For standard machine-local installs under `~/.local/share/agc` (with `current -> releases/<version>` symlink, central `library/`, and `INSTALL_MANIFEST.json`), install [`examples/integrations/agc-wrapper.py`](../examples/integrations/agc-wrapper.py) to `~/.local/bin/agc` with a `python3 -P` shebang (for example `#!/path/to/python3 -P`):

```bash
{ printf '#!%s -P\n' "$(command -v python3)"; tail -n +2 examples/integrations/agc-wrapper.py; } > ~/.local/bin/agc
chmod 755 ~/.local/bin/agc
agc discover
```

When `--library` is omitted, the wrapper loads `--library ~/.local/share/agc/library` and `--source-root` entries from `~/.local/share/agc/INSTALL_MANIFEST.json` (`AGC_HOME` overrides `~/.local/share/agc`), failing closed (`exit 1` `BLOCKED`) if the manifest, library, or `current` release is missing/corrupt. Minimal `INSTALL_MANIFEST.json` structure:

```json
{
  "installed_version": "0.2.2-minimal-native-entry",
  "read_only_source_roots": {
    "gov": "/path/to/governance/skills",
    "superpowers": "/path/to/superpowers/skills"
  }
}
```

Passing explicit `--library` (and `--source-root`) flags bypasses install defaults untouched so isolated test libraries and explicit callers (`OMP`, scripts) retain strict isolation. Using Python `-P` avoids `PYTHONPATH` / CWD shadowing when running `agc` inside another Python repository.

#### Optional Least-Privilege Antigravity Sandbox Setup (User-Configured)
On macOS, Antigravity's Standard Sandbox (`sandbox-exec`) blocks reading files outside the active workspace by default, which can cause a first-attempt `No module named agc_core` when `agc` lives under `~/.local/share/agc/`. AGC never modifies Antigravity's `settings.json` automatically. If you want read-only `discover`/`resolve`/`load` commands to run cleanly on attempt 1 inside Standard Sandbox Mode without disabling sandboxing, you may optionally add user-configured `read_file(...)` rules in `~/.gemini/antigravity-cli/settings.json` (`permissions.allow`) for `~/.local/bin/agc`, `~/.local/share/agc`, and your read-only external `--source-root` directories (keep network/mutating installs gated as normal).

### Option B — Editable `pip` install (when `setuptools` is installed)
```bash
pip install --no-build-isolation -e /path/to/agent-governance-core
agc --help
```

---

## 2. Central Library & `catalog.json` Setup

Maintain **one** central library directory (for example `~/.agc-library` or `<repo>/examples/library`) containing:
- `catalog.json` (`"schema": "agc-catalog/v1"`): explicitly registers trusted `workflows`, optional explicit `skills`, and `skill_roots` directories.
- `workflows/<name>/SKILL.md`: approved workflows (`domain-workflow` or `default-workflow`).
- `skills/<name>/SKILL.md`: centrally stored professional skills (`kind: integration-skill` is excluded from `discover` task recommendations).

Starter reference: [`examples/library/catalog.json`](../examples/library/catalog.json).

---

## 3. Antigravity (`agy`) Minimal Rule Integration

Copy [`examples/integrations/antigravity-rule.md`](../examples/integrations/antigravity-rule.md) into a project's `.agents/rules/agc-entry.md` (or a dedicated rule file) and replace `<AGC_INTEGRATION_SKILL_PATH>` and `<CENTRAL_LIBRARY_PATH>` with your local paths.

For minimal global Antigravity integration in `agy 1.5.29`, note that **native skill name discovery** (seeing a skill name in `<skills>`) and **actual `read_file` loading** are distinct capabilities:

- While symlinks under `~/.gemini/config/skills/<name>/SKILL.md` are discovered by name (and readable in interactive TUI), headless `agy -p` enforces a read boundary across symlinks resolving outside `~/.gemini/config/` (and `agy 1.5.29` does not load `skills.json`).
- **Recommended approach:** Point your global `GEMINI.md` directly to the single stable canonical path `~/.local/share/agc/current/skills/agc-integration/SKILL.md` (resolved cleanly in both interactive TUI and headless `agy -p` without copying files, creating hardlinks, or editing `settings.json`).
- Because the `~/.local/bin/agc` wrapper injects `--library` and trusted `--source-root` defaults automatically, `GEMINI.md` needs no CLI paths, `--library`, `--source-root`, or duplicated CLI templates.
- Keep all central domain skills (`content-strategy`, `copywriting`, etc.) in the central library rather than registering them as permanent native skills.
- Keep global `~/.gemini/GEMINI.md` untouched during initial testing; for isolated project testing, Antigravity automatically discovers `.agents/rules/*.md` (`trigger: always_on`) without modifying existing global governance.

---

## 4. OMP (`omp`) Minimal Integration

Add the template in [`examples/integrations/omp-entry.md`](../examples/integrations/omp-entry.md) to your isolated OMP rules/context entry with your `--library` and `--source-root` paths.

- Tool-enabled OMP workers invoke AGC via `bash`.
- Read-only OMP reviewers (`--no-tools --tools read,grep,glob`) keep their strict read-only boundary and rely on parent-resolved context; never add `bash` or write tools to read-only reviewers.

> **Codex Reference:** See [`examples/integrations/codex-agents-reference.md`](../examples/integrations/codex-agents-reference.md) for Phase-2-bounded `AGENTS.md` usage notes.

---

## 5. Referencing Existing Governance & Skills (`--source-root`)

You do **not** need to copy existing production governance repositories or Superpowers into AGC's directory. Instead, map external read-only roots via `--source-root alias=/abs/path` (pointing to the canonical resolved directory, because `_resolve_safe_path` intentionally blocks symlinks escaping a root):

```bash
python3 -m agc_core \
  --library /path/to/my-library \
  --source-root gov=/path/to/real-governance/skills \
  --source-root superpowers=/path/to/superpowers/skills \
  resolve --task-json '{"task_id":"fix-api","work_class":"development","domains":["development"]}'
```

Portable catalog example: [`examples/catalog-with-existing-governance.json`](../examples/catalog-with-existing-governance.json).

---

## 6. Third-Party Professional Skill Registration & Discovery

Standard third-party `SKILL.md` files (with only `name` and `description` frontmatter) work without adding custom AGC fields:

1. Drop the skill directory (e.g. `release-notes-writer/SKILL.md` from [`examples/third-party-skill-example/SKILL.md`](../examples/third-party-skill-example/SKILL.md)) into a directory listed under `skill_roots` in `catalog.json`.
2. Discover it cleanly without loading full bodies:
   ```bash
   python3 -m agc_core --library /path/to/my-library discover --query release
   ```
3. To validate compatibility/dependencies for a task, include `"selected_skills": ["release-notes-writer"]` in the `resolve` task JSON.

---

## 7. Minimal Normal Usage Flow

```bash
# 1. Discover optional task-specific skills (metadata only)
python3 -m agc_core --library examples/library discover --domain video --harness agy

# 2. Resolve and optionally persist per-task snapshot
python3 -m agc_core --library examples/library resolve \
  --task-json '{"task_id":"launch-video","work_class":"non-development","domains":["video"],"harness":"agy","selected_skills":["sample-video-storyboard"]}' \
  --save .agc/tasks/launch-video.json

# 3. Validate snapshot before resuming in a later session
python3 -m agc_core --library examples/library load \
  --state .agc/tasks/launch-video.json \
  --task-id launch-video
```

---

## 8. Configuration Change Preview (Before Applying)

Before writing any workspace rule or updating `catalog.json`, render candidates in a temporary staging path and inspect the exact unified diff:

```bash
# Preview new or updated workspace Antigravity rule against existing file (if any)
diff -u .agents/rules/agc-entry.md /tmp/agc-entry.staged.md || true

# Preview catalog update before replacing catalog.json
diff -u ~/.agc-library/catalog.json /tmp/catalog.staged.json || true

# Dry-run catalog resolution against staged config without touching live state
python3 -m agc_core --library /tmp/staged-library discover
```

Pre-existing user skills, global `GEMINI.md` / `AGENTS.md`, and unrelated rules are never modified or deleted by AGC.

---

## 9. Uninstall & Rollback

Because AGC v0.1 modifies no global daemon, database, or existing user skill directories, rollback is deterministic and reversible:

1. **Remove workspace integration & task state (per project):**
   ```bash
   rm -f .agents/rules/agc-entry.md
   rm -rf .agc/
   ```
## Atomic Release Activation & Manifest-Synchronized Rollback (`agc-release.py`)

For locked multi-release installations under `~/.local/share/agc/releases/<release>/`:

```bash
# Always run agc-release.py from a v0.3.1+ release directory so snapshot/rollback remain available
# both before upgrading from v0.3-649cb90 and after rolling back to pre-GUI releases like v0.2.2-9c97910.
AGC_RELEASE_HELPER=~/.local/share/agc/releases/<v0.3.1-release>/examples/integrations/agc-release.py

# Record a snapshot for the live active release manifest under ~/.local/share/agc/manifests/<release>.json
python3 "$AGC_RELEASE_HELPER" snapshot --release v0.3-649cb90

# Seed a historical non-active release snapshot explicitly (requires --version and --commit)
python3 "$AGC_RELEASE_HELPER" snapshot --release v0.2.2-9c97910 --version 0.2.2 --commit 9c97910

# Atomically activate a release (updates current symlink, INSTALL_MANIFEST.json, agc, and Studio launchers; requires --commit for a new release)
python3 "$AGC_RELEASE_HELPER" activate --release <release> --version 0.3.1 --commit <merge_commit_sha>

# Atomically roll back to a snapshotted release (removes agc-studio launchers if pre-GUI; library/ stays untouched)
python3 "$AGC_RELEASE_HELPER" rollback --to v0.3-649cb90

# Recover an incomplete transaction strictly from disk backups (.release-tx-*/tx_meta.json)
python3 "$AGC_RELEASE_HELPER" recover
```

`agc-release.py` acquires `<AGC_HOME>/.agc-release.lock`, resolves any prior `"committed"` transaction journal or blocks if a `"pending"` journal remains (`PENDING_TRANSACTION_EXISTS`), confines release/manifest paths, validates protected roots bidirectionally, verifies `AGC Studio.app` bundle ownership (`CFBundleIdentifier`) before modifying or removing it, swaps existing bundles atomically via native kernel directory exchange (`renamex_np` on macOS / `renameat2` on Linux; failing closed with `ATOMIC_EXCHANGE_UNSUPPORTED` when unavailable), persists absolute recovery destinations and `"pending"`/`"committed"` state in `.release-tx-*/tx_meta.json`, backs up replaced launchers and any existing `AGC Studio.app` bundle until full content/root-mode/raw-symlink verification passes, never modifies `<AGC_HOME>/library/`, `catalog.json`, or `skills-lock.json`, and fails closed (`RELEASE_LOCK_BUSY`, `RELEASE_COMMIT_REQUIRED`, `RELEASE_IDENTITY_MISMATCH`, `MISSING_MANIFEST_SNAPSHOT`, `PENDING_TRANSACTION_EXISTS`, `RELEASE_RECOVERY_INCOMPLETE`) if preconditions or recovery fail. If a hard `SIGKILL` or restore failure leaves `.release-tx-*` on disk, run `python3 "$AGC_RELEASE_HELPER" recover` from a fresh process (which restores a `"pending"` transaction or cleans an already-`"committed"` journal without reverting the newer release).

2. **Remove CLI wrapper (and revert `GEMINI.md` entry / clean up any legacy symlink if present):**
   ```bash
   rm -f ~/.local/bin/agc
   rm -f ~/.gemini/config/skills/agc-integration/SKILL.md
   rmdir ~/.gemini/config/skills/agc-integration 2>/dev/null || true
   # Or if installed via pip:
   pip uninstall -y agent-governance-core
   ```
3. **Remove isolated central library (only if dedicated to AGC and no longer needed):**
   ```bash
   rm -rf /path/to/my-agc-library
   ```
4. Pre-existing `~/.gemini/config/`, `~/.omp/`, `~/.codex/`, and external `--source-root` governance repositories remain untouched.
