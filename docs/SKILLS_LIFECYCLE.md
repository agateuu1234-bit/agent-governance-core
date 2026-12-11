# Central Skills Lifecycle Management (`WP-TB-01`)

> **Core Invariant:** *One centrally managed Skill, available on demand to compatible Agents.* AGC never duplicates skills into an `Agent × Skill` matrix and never hijacks external or user-owned skills.

---

## 1. Architecture & Shared Core (`agc_core.skills_manager`)

Track B extends AGC Core with Python `>= 3.11` standard-library lifecycle management (`agc_core/skills_manager.py`) using system `git` hermetically (`GIT_TERMINAL_PROMPT=0`, `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=/dev/null`, `core.hooksPath=/dev/null`). Zero external Python runtime dependencies or background daemons are added.

Both CLI subcommands (`agc skill ...`) and any future optional `AGC Studio` UI call the exact same `agc_core.skills_manager` module and operate on one shared `<library>/skills-lock.json` (`schema: "agc-skills-lock/v1"`).

---

## 2. Tri-State Ownership Model

| Ownership | Condition | Operations Allowed |
|---|---|---|
| **`managed`** | `source_root == "library"` AND present in `<library>/skills-lock.json` | `list`, `search`, `verify`, `update`, `rollback`, `uninstall` (unless `REQUIRED_BY_WORKFLOW`) |
| **`unmanaged_library`** | `source_root == "library"` AND NOT in `skills-lock.json` | `list`, `search`, `discover`, `resolve`, `adopt` (`update`/`uninstall`/`rollback` fail closed with `UNMANAGED_LIBRARY_SKILL`) |
| **`external`** | `source_root != "library"` (e.g. external `--source-root`) | Read-only discovery/resolution (`update`/`uninstall`/`rollback` fail closed with `EXTERNAL_RESOURCE_PROTECTED`) |

---

## 3. CLI Commands (`agc skill <subcommand>`)

```bash
# List all central and external skills with tri-state ownership & missing dependencies
agc --library <lib> skill list

# Search central library OR inspect skills inside an external repo
agc --library <lib> skill search [--query Q] [--domain D] [--source <git_or_local>]

# Read-only stage + inspect metadata, license, full package hash, and static security scan (zero scripts run)
agc --library <lib> skill inspect --source <git_or_local> [--skill NAME] [--ref REF] [--subpath REL]

# Install atomically via hidden .agc-staging/ into <lib>/skills/<name>/ and lock in skills-lock.json
agc --library <lib> skill install --source <git_or_local> [--skill NAME] [--ref REF] [--subpath REL] [--allow-unlicensed]

# Adopt an existing unmanaged_library skill into skills-lock.json
agc --library <lib> skill adopt <name> [--allow-unlicensed]

# Update a managed skill, archiving current verified package into .agc-backups/<name>/<rev_id>/
agc --library <lib> skill update <name> [--ref REF] [--source SRC] [--allow-unlicensed]

# Symmetric rollback (snapshots active pre-rollback state too so roll-forward works; capped at 10 revisions)
agc --library <lib> skill rollback <name> [--rev REV_ID]

# Uninstall a managed skill (blocks external, unmanaged_library, and workflow-required skills)
agc --library <lib> skill uninstall <name> [--keep-backup]

# Verify managed package hashes against skills-lock.json (0=VERIFIED, 3=DRIFTED, 1=BLOCKED/MISSING/CORRUPT)
agc --library <lib> skill verify [name]
```

---

## 4. Integrity, Licensing & Security Guardrails (Fail-Closed)

1. **Full-Package Hashing (`vercel-labs/skills` v2 `computedHash`):** `compute_package_hash()` hashes every non-excluded file (`SKILL.md`, `references/`, `scripts/`, `assets/`) in sorted UTF-8 relative path order (`path\0len\0bytes`, CRLF→LF normalized for non-NUL text, rejecting broken/looping/escaping symlinks with `UNSAFE_SYMLINK`, excluding `.git`, `__pycache__`, `__pypackages__`, and `metadata.json`). Both `skills-lock.json` and `agc-state/v1` snapshots carry `package_sha256`, so `agc load` returns exit `3` (`DRIFTED`) if any bundled resource file changes even when `SKILL.md` is unchanged.
2. **Fail-Closed Lockfile Validation:** If `<library>/skills-lock.json` is malformed or invalid (`CORRUPT_LOCKFILE`), **all** CLI commands (`discover`, `resolve`, `load`, `skill *`) exit `1`.
3. **Atomic Staging & Zero Script Execution:** `install`, `search --source`, `inspect`, and `update` fetch into `<library>/.agc-staging/<uuid>/`, clean up unconditionally in `finally:`, and never execute third-party scripts or install system packages.
4. **License & Authority Gates:**
   - Approved permissive set: `MIT`, `Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, `ISC`, `MPL-2.0`.
   - Restrictive licenses (`GPL`, `AGPL`, `LGPL`, `SSPL`, `BUSL`, `Commons Clause`, `Non-Commercial`, `Proprietary`) fail strictly with `RESTRICTED_LICENSE`.
   - Missing/unknown licenses fail closed with `UNVERIFIED_LICENSE` unless `--allow-unlicensed` is passed and recorded in `skills-lock.json`.
   - Third-party skills declaring governance kinds (`domain-workflow`, `default-workflow`, `integration-skill`, `governance-policy`) fail with `UNAPPROVED_GOVERNANCE_KIND`.
   - Static security findings (`SECURITY_CHECK_FAILED`) fail strictly with no bypass flag.
