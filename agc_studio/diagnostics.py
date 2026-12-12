"""Read-only Agent Integration diagnostics, whitelisted governance doc viewer, and history collector."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
from typing import Any, Callable

from agc_core.resolver import AgcBlockedError, load_catalog, load_governance_bundle, load_lockfile, resolve_safe_path

MAX_READ_BYTES = 256 * 1024
MAX_HASH_BYTES = 2 * 1024 * 1024
GIT_TIMEOUT_S = 2.0
VER_TIMEOUT_S = 2.0


def inspect_path_state(path: Path) -> dict[str, Any]:
    """Inspect a path via os.lstat without mutating or following broken symlinks."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return {"kind": "absent", "exists": False, "path": str(path)}
    except OSError as exc:
        return {"kind": "error", "exists": False, "path": str(path), "detail": str(exc)}

    info: dict[str, Any] = {"path": str(path), "exists": True}
    if stat.S_ISLNK(st.st_mode):
        raw_target = os.readlink(path)
        info["symlink_target"] = raw_target
        if not path.exists():
            info["kind"] = "symlink_broken"
            return info
        info["kind"] = "symlink_valid"
        try:
            resolved = path.resolve()
            info["canonical_path"] = str(resolved)
            target_st = resolved.stat()
            if resolved.is_file() and target_st.st_size <= MAX_HASH_BYTES:
                info["size_bytes"] = target_st.st_size
                info["sha256"] = hashlib.sha256(resolved.read_bytes()).hexdigest()
        except OSError:
            pass
        return info

    if stat.S_ISDIR(st.st_mode):
        info["kind"] = "dir"
        return info

    info["kind"] = "file"
    info["size_bytes"] = st.st_size
    if st.st_size <= MAX_HASH_BYTES:
        try:
            info["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            pass
    return info


def _default_which(cmd: str) -> str | None:
    return shutil.which(cmd)


def _default_version(binary_path: str) -> str | None:
    try:
        res = subprocess.run(
            [binary_path, "--version"],
            capture_output=True,
            text=True,
            timeout=VER_TIMEOUT_S,
            check=False,
        )
        out = (res.stdout or res.stderr or "").strip().splitlines()
        return out[0][:120] if res.returncode == 0 and out else None
    except (OSError, subprocess.SubprocessError):
        return None


def _read_text_snippet(path: Path, max_bytes: int = MAX_READ_BYTES) -> tuple[str, bool]:
    data = path.read_bytes()
    truncated = len(data) > max_bytes
    chunk = data[:max_bytes]
    if b"\x00" in chunk:
        return "[Binary file preview omitted]", truncated
    return chunk.decode("utf-8", errors="replace"), truncated


def _read_git_meta(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    target_dir = path if path.is_dir() else path.parent
    git_bin = "/usr/bin/git" if Path("/usr/bin/git").is_file() else "git"
    try:
        top = subprocess.run(
            [git_bin, "-C", str(target_dir), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_S,
            check=False,
        )
        if top.returncode != 0:
            return None
        repo_root = Path(top.stdout.strip())
        branch = subprocess.run(
            [git_bin, "-C", str(repo_root), "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_S,
            check=False,
        ).stdout.strip()
        commit = subprocess.run(
            [git_bin, "-C", str(repo_root), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_S,
            check=False,
        ).stdout.strip()
        status = subprocess.run(
            [git_bin, "-C", str(repo_root), "status", "--porcelain", "--", str(path)],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_S,
            check=False,
        ).stdout.strip()
        return {"branch": branch or None, "commit_short": commit or None, "dirty": bool(status)}
    except (OSError, subprocess.SubprocessError):
        return None


def _read_git_diff(path: Path) -> str | None:
    if not path.exists():
        return None
    git_bin = "/usr/bin/git" if Path("/usr/bin/git").is_file() else "git"
    try:
        res = subprocess.run(
            [git_bin, "-C", str(path.parent), "diff", "--", str(path)],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_S,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout[:MAX_READ_BYTES]
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def load_manifest_summary(manifest_path: Path | None) -> dict[str, Any] | None:
    """Safely load optional INSTALL_MANIFEST.json for display/diagnostics."""
    if manifest_path is None or not manifest_path.is_file():
        return None
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _entry_mentions_agc(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
        return ("agc-integration" in text) or ("agc_core" in text) or ("/.local/bin/agc" in text)
    except OSError:
        return False


def _resolve_cli_and_skill(
    lib_dir: Path, home: Path, manifest: dict[str, Any] | None, which_fn: Callable[[str], str | None]
) -> tuple[Path, Path]:
    cli_path = home / ".local" / "bin" / "agc"
    if not cli_path.exists():
        found = which_fn("agc")
        if found:
            cli_path = Path(found)
    skill_path = lib_dir.parent / "current" / "skills" / "agc-integration" / "SKILL.md"
    if not skill_path.exists():
        rel_cand = Path(__file__).resolve().parent.parent / "skills" / "agc-integration" / "SKILL.md"
        if manifest and isinstance(manifest.get("stable_release_symlink"), dict):
            target = Path(str(manifest["stable_release_symlink"].get("target", "")))
            cand = target / "skills" / "agc-integration" / "SKILL.md"
            if cand.exists():
                skill_path = cand
        elif rel_cand.exists():
            skill_path = rel_cand
    return cli_path, skill_path


def _agent_status(
    installed: bool, entry_state: dict[str, Any], entry_has_agc: bool, empirical_verified: bool, wired_deps: bool
) -> str:
    if not installed and not entry_state.get("exists"):
        return "unknown_or_unsupported"
    if not entry_has_agc:
        return "not_configured"
    if installed and empirical_verified and wired_deps:
        return "verified"
    return "deployed"


def _build_antigravity_diag(
    home: Path,
    lib_dir: Path,
    cli_path: Path,
    skill_path: Path,
    which_fn: Callable[[str], str | None],
    version_fn: Callable[[str], str | None],
) -> dict[str, Any]:
    binary = which_fn("agy")
    version = version_fn(binary) if binary else None
    entry_path = home / ".gemini" / "config" / "GEMINI.md"
    entry_state = inspect_path_state(entry_path)
    entry_has_agc = _entry_mentions_agc(entry_path)
    wired = cli_path.exists() and skill_path.exists()
    status = _agent_status(bool(binary), entry_state, entry_has_agc, True, wired)
    return {
        "id": "antigravity",
        "name": "Antigravity (agy)",
        "installed": bool(binary),
        "binary_path": binary,
        "version": version,
        "status": status,
        "native_entry_label": "Global GEMINI.md",
        "native_entry_path": str(entry_path),
        "native_entry_state": entry_state,
        "agc_wired": entry_has_agc,
        "cli_path": str(cli_path),
        "cli_exists": cli_path.exists(),
        "integration_skill_path": str(skill_path),
        "integration_skill_exists": skill_path.exists(),
        "central_library_path": str(lib_dir),
        "verified_capabilities": [
            "Autonomous discovery & resolution via direct stable-current Shared Integration Skill and default CLI wrapper (PR #5 / PR #6 / Prj_Review PR #18)",
            "On-demand mandatory vs. optional skill loading and non-development routing",
            "Advisory snapshot save/load recovery via agc load --state",
        ],
        "unverified_capabilities": [
            "Deterministic native Auto-Compact lifecycle hook (compaction recovery remains best-effort LLM-triggered)",
        ],
        "normal_vs_reviewer": {
            "normal_agent": "Reads global GEMINI.md + agc-integration Skill; invokes agc discover/resolve/load autonomously.",
            "reviewer": "Runs as delegated OMP/subagent read-only reviewer per review-routing; never escalates permissions for AGC.",
        },
        "permission_guidance": (
            "Native Sandbox & ~/.gemini/antigravity-cli/settings.json remain untouched by AGC Studio. "
            "If Antigravity Seatbelt blocks access to ~/.local/share/agc or library roots, run agc commands with user-approved sandbox settings or workspace access."
        ),
    }


def _build_omp_diag(
    home: Path,
    lib_dir: Path,
    cli_path: Path,
    skill_path: Path,
    manifest: dict[str, Any] | None,
    which_fn: Callable[[str], str | None],
    version_fn: Callable[[str], str | None],
) -> dict[str, Any]:
    binary = which_fn("omp")
    version = version_fn(binary) if binary else None
    entry_path = home / ".omp" / "agent" / "AGENTS.md"
    entry_state = inspect_path_state(entry_path)
    entry_has_agc = _entry_mentions_agc(entry_path)
    wired = cli_path.exists() and skill_path.exists()
    omp_manifest_verified = bool(
        manifest and isinstance(manifest.get("verified_agents"), list) and "omp" in manifest["verified_agents"]
    )
    status = _agent_status(bool(binary), entry_state, entry_has_agc, omp_manifest_verified, wired)
    return {
        "id": "omp",
        "name": "OMP (oh-my-pi)",
        "installed": bool(binary),
        "binary_path": binary,
        "version": version,
        "status": status,
        "native_entry_label": "OMP Global AGENTS.md",
        "native_entry_path": str(entry_path),
        "native_entry_state": entry_state,
        "agc_wired": entry_has_agc,
        "cli_path": str(cli_path),
        "cli_exists": cli_path.exists(),
        "integration_skill_path": str(skill_path),
        "integration_skill_exists": skill_path.exists(),
        "central_library_path": str(lib_dir),
        "verified_capabilities": [
            "Mode A/B/C role boundary & read-only Independent Reviewer isolation (E01-E08, EXP-MIN-02)",
            "Shared Central Library read-only access for compatible skills",
        ],
        "unverified_capabilities": [
            "Long-running autonomous normal-agent session post-global AGENTS.md deployment",
        ],
        "normal_vs_reviewer": {
            "normal_agent": "Reads ~/.omp/agent/AGENTS.md; runs agc via bash within inherited authorization.",
            "reviewer": "Isolated with --no-context-files --no-rules --no-skills --no-tools --tools read,grep,glob; never invokes AGC.",
        },
        "permission_guidance": (
            "AGC Studio never edits ~/.omp/agent/config.yml or Reviewer isolation flags. "
            "Read-only Reviewers remain strictly decoupled from AGC CLI execution."
        ),
    }


def _build_codex_diag(
    home: Path,
    lib_dir: Path,
    cli_path: Path,
    skill_path: Path,
    which_fn: Callable[[str], str | None],
    version_fn: Callable[[str], str | None],
) -> dict[str, Any]:
    binary = which_fn("codex")
    version = version_fn(binary) if binary else None
    entry_path = home / ".codex" / "AGENTS.md"
    entry_state = inspect_path_state(entry_path)
    entry_has_agc = _entry_mentions_agc(entry_path)
    status = _agent_status(bool(binary), entry_state, entry_has_agc, False, cli_path.exists() and skill_path.exists())
    return {
        "id": "codex",
        "name": "Codex CLI",
        "installed": bool(binary),
        "binary_path": binary,
        "version": version,
        "status": status,
        "native_entry_label": "Codex AGENTS.md",
        "native_entry_path": str(entry_path),
        "native_entry_state": entry_state,
        "agc_wired": entry_has_agc,
        "cli_path": str(cli_path),
        "cli_exists": cli_path.exists(),
        "integration_skill_path": str(skill_path),
        "integration_skill_exists": skill_path.exists(),
        "central_library_path": str(lib_dir),
        "verified_capabilities": [
            "Bounded read-only sandbox containment check (`codex -s read-only`, Phase 2 E01-E08)",
        ],
        "unverified_capabilities": [
            "Full Track A/B dynamic AGC integration loop (not globally deployed)",
        ],
        "normal_vs_reviewer": {
            "normal_agent": "Reference integration pattern via ~/.codex/AGENTS.md (currently not deployed by default).",
            "reviewer": "Uses native `-s read-only` containment; must not expand write or shell permissions for AGC.",
        },
        "permission_guidance": (
            "AGC Studio never modifies ~/.codex/config.toml or ~/.codex/AGENTS.md. "
            "Deploy only after explicit per-project or user verification."
        ),
    }


def collect_agent_diagnostics(
    lib_dir: Path,
    roots: dict[str, Path],
    manifest_path: Path | None = None,
    home_dir: Path | None = None,
    which_fn: Callable[[str], str | None] | None = None,
    version_fn: Callable[[str], str | None] | None = None,
) -> dict[str, Any]:
    """Collect read-only Agent Integration diagnostics for Antigravity, OMP, and Codex."""
    home = home_dir if home_dir is not None else Path.home()
    which = which_fn if which_fn is not None else _default_which
    get_ver = version_fn if version_fn is not None else _default_version
    manifest = load_manifest_summary(manifest_path)
    cli_path, skill_path = _resolve_cli_and_skill(lib_dir, home, manifest, which)

    agents = [
        _build_antigravity_diag(home, lib_dir, cli_path, skill_path, which, get_ver),
        _build_omp_diag(home, lib_dir, cli_path, skill_path, manifest, which, get_ver),
        _build_codex_diag(home, lib_dir, cli_path, skill_path, which, get_ver),
    ]
    return {
        "status": "OK",
        "is_authorization_or_pass": False,
        "native_permissions_modified": False,
        "central_library_path": str(lib_dir),
        "source_roots": {k: str(v) for k, v in roots.items()},
        "agents": agents,
    }


def _governance_doc_specs(
    lib_dir: Path,
    roots: dict[str, Path],
    manifest_path: Path | None,
    home: Path,
    profile_path: Path | None = None,
) -> tuple[list[tuple[str, str, str, Path]], dict[str, Any] | None]:
    specs: list[tuple[str, str, str, Path]] = [
        ("catalog_json", "Central Catalog (catalog.json)", "library", lib_dir / "catalog.json"),
        ("skills_lock", "Skills Lockfile (skills-lock.json)", "library", lib_dir / "skills-lock.json"),
    ]
    if profile_path is not None or os.path.lexists(lib_dir / "profile.json"):
        specs.append(("profile-json", "Governance Profile (profile.json)", "library", profile_path or (lib_dir / "profile.json")))
    gov_error: dict[str, Any] | None = None
    try:
        bundle = load_governance_bundle(lib_dir, roots, profile_path=profile_path)
        for doc in bundle.get("policy_docs", []):
            specs.append((f"policy:{doc['id']}", f"{doc['label']} ({doc['rel_path']})", "policy_doc", Path(doc["path"])))
    except AgcBlockedError as exc:
        gov_error = {"reason": exc.reason, **exc.extra}
    if manifest_path is not None:
        specs.append(("install_manifest", "Installation Manifest (INSTALL_MANIFEST.json)", "install", manifest_path))
    _, skill_path = _resolve_cli_and_skill(lib_dir, home, load_manifest_summary(manifest_path), _default_which)
    specs.extend([
        ("integration_skill", "Shared Integration Skill (agc-integration/SKILL.md)", "agc", skill_path),
        ("gemini_md", "Antigravity Native Entry (GEMINI.md)", "native_entry", home / ".gemini" / "config" / "GEMINI.md"),
        ("omp_agents_md", "OMP Native Entry (AGENTS.md)", "native_entry", home / ".omp" / "agent" / "AGENTS.md"),
        ("codex_agents_md", "Codex Native Entry (AGENTS.md)", "native_entry", home / ".codex" / "AGENTS.md"),
    ])
    for alias, root_path in sorted(roots.items()):
        if alias == "library":
            continue
        for fname in ("README.md",):
            cand = root_path / fname
            if cand.is_file():
                specs.append((f"root_{alias}_readme", f"Source Root {alias} ({fname})", "source_root", cand))
    return specs, gov_error


def collect_governance_overview(
    lib_dir: Path,
    roots: dict[str, Path],
    manifest_path: Path | None = None,
    home_dir: Path | None = None,
    profile_path: Path | None = None,
) -> dict[str, Any]:
    """Collect whitelisted read-only governance files and source-root summaries."""
    home = home_dir if home_dir is not None else Path.home()
    docs: list[dict[str, Any]] = []
    specs, gov_error = _governance_doc_specs(lib_dir, roots, manifest_path, home, profile_path=profile_path)
    for doc_id, label, category, path in specs:
        state = inspect_path_state(path)
        git_meta = _read_git_meta(path.resolve() if state.get("kind") == "symlink_valid" else path)
        docs.append({
            "id": doc_id,
            "label": label,
            "category": category,
            "path": str(path),
            "exists": state["exists"],
            "state": state,
            "sha256": state.get("sha256"),
            "size_bytes": state.get("size_bytes"),
            "git": git_meta,
        })
    return {
        "status": "OK",
        "governance_status": "BLOCKED" if gov_error else "OK",
        **({"governance_error": gov_error} if gov_error else {}),
        "is_authorization_or_pass": False,
        "read_only": True,
        "library_path": str(lib_dir),
        "source_roots": [{"alias": k, "path": str(v), "is_external": k != "library"} for k, v in roots.items()],
        "manifest": load_manifest_summary(manifest_path),
        "documents": docs,
    }


def read_whitelisted_gov_file(
    doc_id: str,
    lib_dir: Path,
    roots: dict[str, Path],
    manifest_path: Path | None = None,
    home_dir: Path | None = None,
    profile_path: Path | None = None,
) -> dict[str, Any]:
    """Read one allow-listed governance file safely by server-mapped ID."""
    home = home_dir if home_dir is not None else Path.home()
    specs, _ = _governance_doc_specs(lib_dir, roots, manifest_path, home, profile_path=profile_path)
    spec_map = {d[0]: d for d in specs}
    if doc_id not in spec_map:
        raise AgcBlockedError("DOC_NOT_FOUND", doc_id=doc_id)
    _, label, category, path = spec_map[doc_id]
    state = inspect_path_state(path)
    if not state.get("exists") or state.get("kind") == "dir":
        raise AgcBlockedError("DOC_NOT_FOUND", doc_id=doc_id, detail="Document not present on disk.")
    target = path.resolve() if state.get("kind") == "symlink_valid" else path
    if not target.is_file():
        raise AgcBlockedError("DOC_NOT_FOUND", doc_id=doc_id)
    content, truncated = _read_text_snippet(target)
    return {
        "status": "OK",
        "id": doc_id,
        "label": label,
        "category": category,
        "path": str(path),
        "canonical_path": str(target),
        "sha256": state.get("sha256"),
        "truncated": truncated,
        "content": content,
        "git": _read_git_meta(target),
        "git_diff": _read_git_diff(target),
    }


def collect_history(lib_dir: Path) -> dict[str, Any]:
    """Collect managed revision history and quarantined unverified backup directories."""
    lock = load_lockfile(lib_dir)
    managed_history: list[dict[str, Any]] = []
    quarantined: list[dict[str, Any]] = []
    backups_root = lib_dir / ".agc-backups"

    for name in sorted(lock):
        entry = lock[name]
        revs: list[dict[str, Any]] = []
        for rev in reversed(entry.get("previous_revisions", [])):
            rid = rev.get("rev_id", "")
            bak_dir = backups_root / name / rid
            revs.append({
                "rev_id": rid,
                "version": rev.get("version"),
                "commit": rev.get("commit"),
                "source_type": rev.get("source_type"),
                "license": rev.get("license"),
                "package_sha256": rev.get("package_sha256"),
                "backed_up_utc": rev.get("backed_up_utc"),
                "backup_exists": (bak_dir / "SKILL.md").is_file(),
            })
        managed_history.append({
            "name": name,
            "version": entry.get("version"),
            "commit": entry.get("commit"),
            "source_type": entry.get("source_type"),
            "source": entry.get("source"),
            "package_sha256": entry.get("package_sha256"),
            "installed_utc": entry.get("installed_utc"),
            "updated_utc": entry.get("updated_utc"),
            "revisions": revs,
        })

    if backups_root.is_dir():
        for skill_dir in sorted(p for p in backups_root.iterdir() if p.is_dir()):
            for sub in sorted(skill_dir.iterdir()):
                if sub.is_dir() and sub.name.startswith("unverified-"):
                    quarantined.append({
                        "skill": skill_dir.name,
                        "dir_name": sub.name,
                        "path": str(sub),
                        "verified": False,
                        "promotable_to_rollback": False,
                        "note": "Quarantined drifted active directory from rollback; read-only diagnostic artifact.",
                    })

    return {
        "status": "OK",
        "is_authorization_or_pass": False,
        "managed": managed_history,
        "quarantined": quarantined,
    }


def list_safe_bundle_files(skill_dir: Path, limit_root: Path) -> list[dict[str, Any]]:
    """List non-hidden bundled files under a skill directory with strict symlink confinement."""
    base = skill_dir.resolve()
    limit = limit_root.resolve()
    files_out: list[dict[str, Any]] = []
    for root, dirs, files in os.walk(base, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in {".git", "__pycache__", "__pypackages__"})
        for fname in sorted(files):
            fp = Path(root) / fname
            rel = fp.relative_to(base).as_posix()
            if fp.is_symlink():
                if not fp.exists():
                    raise AgcBlockedError("UNSAFE_SYMLINK", rel_path=rel, detail="Broken symlink.")
                target = fp.resolve()
                if ".git" in target.parts or not target.is_relative_to(limit):
                    raise AgcBlockedError("UNSAFE_SYMLINK", rel_path=rel, detail="Symlink escapes skill boundary.")
            else:
                target = fp
            if not target.is_file():
                continue
            section = rel.split("/", 1)[0] if "/" in rel else "root"
            files_out.append({
                "rel_path": rel,
                "section": section,
                "size_bytes": target.stat().st_size,
            })
    return files_out


def read_safe_bundle_file(skill_dir: Path, limit_root: Path, rel_path: str) -> dict[str, Any]:
    """Read one bundled file inside a skill package using agc_core.resolve_safe_path."""
    base = skill_dir.resolve()
    limit = limit_root.resolve()
    candidate = base / Path(rel_path)
    if candidate.is_symlink() and not candidate.exists():
        raise AgcBlockedError("UNSAFE_SYMLINK", rel_path=rel_path, detail="Broken symlink.")
    target = resolve_safe_path(base, rel_path)
    if not target.is_relative_to(limit):
        raise AgcBlockedError("PATH_TRAVERSAL_BLOCKED", rel_path=rel_path)
    if not target.is_file():
        raise AgcBlockedError("DOC_NOT_FOUND", rel_path=rel_path)
    content, truncated = _read_text_snippet(target)
    return {
        "status": "OK",
        "rel_path": rel_path,
        "path": str(target),
        "size_bytes": target.stat().st_size,
        "truncated": truncated,
        "content": content,
    }


def build_workflow_graph(
    workflows: dict[str, dict[str, Any]],
    skills: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Build read-only Workflow -> Skill -> Dependency node/edge graph data."""
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    referenced_skills: set[str] = set()

    for wf_name in sorted(workflows):
        wf = workflows[wf_name]
        nodes.append({
            "id": f"wf:{wf_name}",
            "name": wf_name,
            "node_type": "workflow",
            "kind": wf.get("kind"),
            "source_root": wf.get("source_root"),
        })
        for sk in wf.get("required_skills", []):
            referenced_skills.add(sk)
            edges.append({"source": f"wf:{wf_name}", "target": f"sk:{sk}", "edge_type": "required"})
        for sk in wf.get("optional_skills", []):
            referenced_skills.add(sk)
            edges.append({"source": f"wf:{wf_name}", "target": f"sk:{sk}", "edge_type": "optional"})

    # Include skills that depend on or are depended on by workflow-referenced skills.
    queue = list(referenced_skills)
    while queue:
        cur = queue.pop()
        sk = skills.get(cur)
        if not sk:
            continue
        for dep in sk.get("requires", []):
            edges.append({"source": f"sk:{cur}", "target": f"sk:{dep}", "edge_type": "requires"})
            if dep not in referenced_skills:
                referenced_skills.add(dep)
                queue.append(dep)

    for sk_name in sorted(referenced_skills):
        sk = skills.get(sk_name)
        nodes.append({
            "id": f"sk:{sk_name}",
            "name": sk_name,
            "node_type": "skill",
            "ownership": sk.get("ownership") if sk else "missing",
            "integrity_ok": sk.get("integrity_ok", True) if sk else False,
            "source_root": sk.get("source_root") if sk else None,
        })

    return {
        "read_only": True,
        "note": "Read-only governance relationship view; NOT a workflow execution engine.",
        "nodes": nodes,
        "edges": edges,
    }
