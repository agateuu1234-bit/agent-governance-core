"""Central Skills Lifecycle Management for AGC Core (Track B)."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any
import uuid

from .resolver import (
    ADVISORY_NOTE,
    LOCKFILE_SCHEMA,
    AgcBlockedError,
    compute_package_hash,
    discover_skills,
    load_catalog,
    load_lockfile,
    parse_frontmatter,
    resolve_safe_path,
    sha256_file,
)

DISALLOWED_GOVERNANCE_KINDS = frozenset({
    "domain-workflow",
    "default-workflow",
    "integration-skill",
    "governance-policy",
})
PERMISSIVE_LICENSES = frozenset({"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "MPL-2.0"})
RESTRICTED_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("AGPL", re.compile(r"\bGNU\s+AFFERO\s+GENERAL\s+PUBLIC\s+LICENSE\b|\bAGPL(?:-[0-9.]+)?\b", re.I)),
    ("GPL", re.compile(r"\bGNU\s+GENERAL\s+PUBLIC\s+LICENSE\b|\bGPL(?:v[0-9.]+|-[0-9.]+)?\b", re.I)),
    ("LGPL", re.compile(r"\bGNU\s+LESSER\s+GENERAL\s+PUBLIC\s+LICENSE\b|\bLGPL(?:-[0-9.]+)?\b", re.I)),
    ("SSPL", re.compile(r"\bServer\s+Side\s+Public\s+License\b|\bSSPL\b", re.I)),
    ("BUSL", re.compile(r"\bBusiness\s+Source\s+License\b|\bBUSL\b", re.I)),
    ("COMMONS-CLAUSE", re.compile(r"\bCommons\s+Clause\b", re.I)),
    ("NON-COMMERCIAL", re.compile(r"\bnon-?commercial\s+use\s+only\b", re.I)),
)
PROPRIETARY_RE = re.compile(r"\bProprietary\b|\bAll\s+Rights\s+Reserved\b", re.I)
PERMISSIVE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Apache-2.0", re.compile(r"\bApache\s+License,\s*Version\s+2\.0\b|\bApache-2\.0\b", re.I)),
    ("MIT", re.compile(r"\bMIT\s+License\b|Permission\s+is\s+hereby\s+granted,\s+free\s+of\s+charge", re.I)),
    ("BSD-3-Clause", re.compile(r"\bBSD-3-Clause\b|Neither\s+the\s+name\s+of\s+the\s+copyright\s+holder", re.I)),
    ("BSD-2-Clause", re.compile(r"\bBSD-2-Clause\b|Redistribution\s+and\s+use\s+in\s+source\s+and\s+binary\s+forms", re.I)),
    ("ISC", re.compile(r"\bISC\s+License\b", re.I)),
    ("MPL-2.0", re.compile(r"\bMozilla\s+Public\s+License,\s*version\s+2\.0\b|\bMPL-2\.0\b", re.I)),
)
SECURITY_RULES: tuple[tuple[str, re.Pattern[str], bool], ...] = (
    ("remote-pipe-exec", re.compile(r"(?:curl|wget)[^\n|]*\|\s*(?:env\s+)?(?:sh|bash|zsh|dash|ksh|python\d?|node)\b", re.I), False),
    ("base64-shell-exec", re.compile(r"base64\s+(?:-d|--decode)[^\n|]*\|\s*(?:sh|bash|zsh)\b", re.I), False),
    ("powershell-encoded", re.compile(r"powershell(?:\.exe)?\s+[^\n]*(?:-enc|-encodedcommand)\b", re.I), False),
    ("destructive-root-rm", re.compile(r"\brm\s+-[a-zA-Z]*r[a-zA-Z]*f[a-zA-Z]*\s+/(?:\s|$|\*)", re.I), False),
    ("reverse-shell-nc", re.compile(r"\bnc(?:at)?\b[^\n]*\s-e\b", re.I), False),
    ("script-downloader", re.compile(r"(?:os\.system|subprocess\.(?:run|Popen|call|check_call|check_output))\s*\([^\n]*(?:curl|wget|https?://)[^\n]*shell\s*=\s*True", re.I), True),
    ("script-eval", re.compile(r"\b(?:eval|exec)\s*\(|new\s+Function\s*\(|child_process\.(?:exec|execSync)\s*\(", re.I), True),
    ("credential-exfil", re.compile(r"(?:~|/Users/|/home/)[^\s]*\.(?:ssh|aws|npmrc|netrc)[^\n]*(?:curl|wget|fetch|http)", re.I), True),
)
SCRIPT_EXTS = frozenset({".sh", ".bash", ".zsh", ".py", ".js", ".ts", ".mjs", ".cjs", ".rb", ".ps1"})
SKILL_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$")
COMMIT_SHA_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")
MAX_BACKUP_REVISIONS = 10
MAX_SCAN_BYTES = 1024 * 1024


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{uuid.uuid4().hex}.tmp"
    try:
        tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        raise AgcBlockedError("STATE_IO_ERROR", detail=str(exc)) from exc


def _save_lockfile(lib_dir: Path, skills: dict[str, dict[str, Any]]) -> None:
    _write_json_atomic(lib_dir / "skills-lock.json", {"schema": LOCKFILE_SCHEMA, "skills": skills})


def _skill_version(fm: dict[str, Any]) -> str:
    meta = fm.get("metadata") if isinstance(fm.get("metadata"), dict) else {}
    ver = fm.get("version") or meta.get("version") or "0.0.0"
    return str(ver).strip() or "0.0.0"


def _validate_skill_name(name: str) -> str:
    if not SKILL_NAME_RE.match(name) or ".." in name:
        raise AgcBlockedError("INVALID_SKILL_NAME", skill=name)
    return name


def _normalize_git_source(source: str) -> tuple[str, str]:
    raw = source.strip()
    if not raw or raw.startswith("-"):
        raise AgcBlockedError("INVALID_SOURCE", source=source)
    if raw.startswith("file://"):
        local = Path(raw[7:]).expanduser().resolve()
        if not local.is_dir():
            raise AgcBlockedError("SOURCE_NOT_FOUND", source=source)
        return raw, "local"
    local_p = Path(raw).expanduser()
    if local_p.exists():
        if not local_p.is_dir():
            raise AgcBlockedError("SOURCE_NOT_FOUND", source=source)
        return str(local_p.resolve()), "git" if (local_p / ".git").exists() else "local"
    if re.match(r"^[a-zA-Z0-9._-]+/[a-zA-Z0-9._-]+$", raw):
        return f"https://github.com/{raw}.git", "git"
    if raw.startswith(("https://", "http://", "ssh://", "git@")):
        return raw, "git"
    raise AgcBlockedError("INVALID_SOURCE", source=source)


def _git_env() -> dict[str, str]:
    return {
        "PATH": "/usr/bin:/bin",
        "HOME": "/tmp",
        "LC_ALL": "C.UTF-8",
        "LANG": "C.UTF-8",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_LFS_SKIP_SMUDGE": "1",
    }


def _run_git(args: list[str], cwd: Path | None = None) -> str:
    git_bin = "/usr/bin/git" if Path("/usr/bin/git").is_file() else "git"
    cmd = [git_bin, "-c", "core.hooksPath=/dev/null", "-c", "core.autocrlf=false"]
    if cwd is not None:
        cmd.extend(["-C", str(cwd)])
    cmd.extend(args)
    try:
        res = subprocess.run(cmd, env=_git_env(), capture_output=True, text=True, check=False)
    except OSError as exc:
        raise AgcBlockedError("GIT_EXECUTION_FAILED", detail=str(exc)) from exc
    if res.returncode != 0:
        raise AgcBlockedError("SOURCE_FETCH_FAILED", detail=(res.stderr or res.stdout).strip())
    return res.stdout.strip()


def _fetch_source_to_dir(source: str, dest: Path, ref: str | None) -> tuple[str, str, str | None]:
    norm_src, src_type = _normalize_git_source(source)
    local_dir = Path(norm_src[7:] if norm_src.startswith("file://") else norm_src)
    if src_type == "local" and not (local_dir / ".git").exists():
        if ref:
            raise AgcBlockedError("REF_REQUIRES_GIT_SOURCE", source=source, ref=ref)
        shutil.copytree(local_dir, dest, symlinks=True)
        return norm_src, "local", None

    clone_url = f"file://{norm_src}" if Path(norm_src).is_dir() else norm_src
    if ref and not COMMIT_SHA_RE.match(ref):
        _run_git(["clone", "--depth", "1", "--branch", ref, clone_url, str(dest)])
    elif ref:
        _run_git(["clone", clone_url, str(dest)])
        _run_git(["checkout", "--detach", ref], cwd=dest)
    else:
        _run_git(["clone", "--depth", "1", clone_url, str(dest)])
    return norm_src, "git", _run_git(["rev-parse", "HEAD"], cwd=dest)


def _find_skills_in_tree(repo_dir: Path) -> list[tuple[Path, str, dict[str, Any]]]:
    found: list[tuple[Path, str, dict[str, Any]]] = []
    seen_names: dict[str, str] = {}
    for root, dirs, files in os.walk(repo_dir, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d != ".git" and not (Path(root) / d).is_symlink())
        if "SKILL.md" not in files:
            continue
        sk_dir = Path(root)
        sk_md = sk_dir / "SKILL.md"
        if sk_md.is_symlink():
            raise AgcBlockedError("UNSAFE_SYMLINK", path=str(sk_md))
        fm = parse_frontmatter(sk_md)
        name = str(fm.get("name") or sk_dir.name).strip()
        rel = sk_dir.relative_to(repo_dir).as_posix()
        if name in seen_names:
            raise AgcBlockedError("DUPLICATE_SOURCE_SKILL", skill=name, first=seen_names[name], second=rel)
        seen_names[name] = rel
        found.append((sk_dir, rel, fm))
    found.sort(key=lambda item: item[1])
    return found


def _select_skill_from_tree(
    repo_dir: Path, skill_name: str | None, subpath: str | None
) -> tuple[Path, str, dict[str, Any]]:
    if subpath:
        target = resolve_safe_path(repo_dir, subpath)
        if not (target / "SKILL.md").is_file():
            raise AgcBlockedError("SKILL_NOT_FOUND_IN_SOURCE", subpath=subpath)
        fm = parse_frontmatter(target / "SKILL.md")
        name = str(fm.get("name") or target.name).strip()
        if skill_name and name != skill_name and target.name != skill_name:
            raise AgcBlockedError("SKILL_NOT_FOUND_IN_SOURCE", skill=skill_name, subpath=subpath)
        return target, target.relative_to(repo_dir).as_posix(), fm

    candidates = _find_skills_in_tree(repo_dir)
    if not candidates:
        raise AgcBlockedError("NO_SKILLS_FOUND_IN_SOURCE")
    if not skill_name:
        if len(candidates) == 1:
            return candidates[0]
        raise AgcBlockedError("SKILL_SELECTION_REQUIRED", available=[c[2].get("name") or c[0].name for c in candidates])
    for sk_dir, rel, fm in candidates:
        if fm.get("name") == skill_name or sk_dir.name == skill_name:
            return sk_dir, rel, fm
    raise AgcBlockedError("SKILL_NOT_FOUND_IN_SOURCE", skill=skill_name)


def _classify_license_text(text: str) -> tuple[str, str]:
    for tag, pat in RESTRICTED_PATTERNS:
        if pat.search(text):
            return tag, "restricted"
    for tag, pat in PERMISSIVE_PATTERNS:
        if pat.search(text):
            return tag, "permissive"
    if PROPRIETARY_RE.search(text):
        return "PROPRIETARY", "restricted"
    return "UNKNOWN", "unknown"


def _detect_license(skill_dir: Path, repo_root: Path, fm: dict[str, Any]) -> tuple[str, str, str]:
    disk_lic: tuple[str, str, str] | None = None
    for scope, base in (("skill", skill_dir), ("repo", repo_root)):
        for fname in ("LICENSE", "LICENSE.md", "LICENSE.txt", "COPYING"):
            cand = base / fname
            if cand.is_file() and not cand.is_symlink():
                try:
                    tag, cls = _classify_license_text(cand.read_text(encoding="utf-8", errors="ignore"))
                    if cls == "restricted":
                        return tag, cls, f"{scope}:{fname}"
                    if disk_lic is None and cls != "unknown":
                        disk_lic = (tag, cls, f"{scope}:{fname}")
                except OSError:
                    continue
    meta_nested = fm.get("metadata") if isinstance(fm.get("metadata"), dict) else {}
    fm_lic = fm.get("license") or meta_nested.get("license")
    if isinstance(fm_lic, str) and fm_lic.strip():
        val = fm_lic.strip()
        if val in PERMISSIVE_LICENSES:
            return val, "permissive", "frontmatter"
        tag, cls = _classify_license_text(val)
        return tag, cls, "frontmatter"
    return disk_lic if disk_lic is not None else ("UNKNOWN", "unknown", "none")


def _scan_package_security(skill_dir: Path) -> tuple[list[dict[str, str]], list[str]]:
    findings: list[dict[str, str]] = []
    script_files: list[str] = []
    sk_res = skill_dir.resolve()
    for root, dirs, files in os.walk(skill_dir, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d != ".git")
        for fname in sorted(files):
            fp = Path(root) / fname
            rel = fp.relative_to(skill_dir).as_posix()
            try:
                target = fp.resolve() if fp.is_symlink() else fp
                if fp.is_symlink() and not target.is_relative_to(sk_res):
                    raise AgcBlockedError("UNSAFE_SYMLINK", rel_path=rel, detail="Symlink escapes skill package.")
                st = target.stat()
                is_exec = bool(st.st_mode & 0o111)
                is_script = fp.suffix.lower() in SCRIPT_EXTS or is_exec
                if is_script:
                    script_files.append(rel)
                with target.open("r", encoding="utf-8", errors="ignore") as fh:
                    text = fh.read(MAX_SCAN_BYTES)
            except OSError as exc:
                raise AgcBlockedError("STATE_IO_ERROR", detail=str(exc)) from exc
            for rule_id, pat, script_only in SECURITY_RULES:
                if (not script_only or is_script) and pat.search(text):
                    findings.append({"rule": rule_id, "file": rel})
    return findings, script_files


def _has_external_skill_on_disk(roots: dict[str, Path], name: str) -> str | None:
    for alias, root_path in roots.items():
        if alias == "library":
            continue
        for cand in (root_path / name / "SKILL.md", root_path / "skills" / name / "SKILL.md"):
            if cand.is_file():
                return alias
    return None


def _ensure_no_name_collision(
    name: str, lock: dict[str, dict[str, Any]], roots: dict[str, Path], lib_dir: Path
) -> None:
    if name in lock or (lib_dir / "skills" / name).exists():
        raise AgcBlockedError("DUPLICATE_RESOURCE_NAME", skill=name, location="library")
    for item in discover_skills(lib_dir, roots)["skills"]:
        if item["name"] == name:
            raise AgcBlockedError("DUPLICATE_RESOURCE_NAME", skill=name, location=item["source_root"])
    ext_alias = _has_external_skill_on_disk(roots, name)
    if ext_alias:
        raise AgcBlockedError("DUPLICATE_RESOURCE_NAME", skill=name, location=ext_alias)


def _validate_candidate_package(
    sk_dir: Path,
    repo_root: Path,
    allow_unlicensed: bool,
    existing_lock: dict[str, dict[str, Any]],
    roots: dict[str, Path],
    lib_dir: Path,
    allow_overwrite: bool,
) -> dict[str, Any]:
    fm = parse_frontmatter(sk_dir / "SKILL.md")
    name = _validate_skill_name(str(fm.get("name") or sk_dir.name).strip())
    kind = str(fm.get("kind") or "").strip().lower()
    if kind in DISALLOWED_GOVERNANCE_KINDS:
        raise AgcBlockedError("UNAPPROVED_GOVERNANCE_KIND", skill=name, kind=kind)

    pkg_hash, file_count = compute_package_hash(sk_dir, limit_root=sk_dir)
    md_hash = sha256_file(sk_dir / "SKILL.md")
    lic_name, lic_class, lic_src = _detect_license(sk_dir, repo_root, fm)
    if lic_class == "restricted":
        raise AgcBlockedError("RESTRICTED_LICENSE", skill=name, license=lic_name)
    if lic_class == "unknown" and not allow_unlicensed:
        raise AgcBlockedError("UNVERIFIED_LICENSE", skill=name, license=lic_name)

    findings, script_files = _scan_package_security(sk_dir)
    if findings:
        raise AgcBlockedError("SECURITY_CHECK_FAILED", skill=name, findings=findings)

    if not allow_overwrite:
        _ensure_no_name_collision(name, existing_lock, roots, lib_dir)

    return {
        "name": name,
        "version": _skill_version(fm),
        "description": str(fm.get("description") or "").strip(),
        "license": lic_name,
        "license_source": lic_src,
        "package_sha256": pkg_hash,
        "skill_md_sha256": md_hash,
        "file_count": file_count,
        "has_scripts": bool(script_files),
        "script_files": script_files,
        "requires": [str(x).strip() for x in (fm.get("requires") or []) if str(x).strip()] if isinstance(fm.get("requires"), list) else [],
        "compatible_harnesses": [str(x).strip() for x in (fm.get("compatible_harnesses") or []) if str(x).strip()] if isinstance(fm.get("compatible_harnesses"), list) else [],
    }


def _build_lock_entry(
    meta: dict[str, Any],
    source_type: str,
    source: str,
    subpath: str,
    ref: str | None,
    commit: str | None,
    allow_unlicensed: bool,
    installed_utc: str,
    previous_revisions: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "name": meta["name"],
        "version": meta["version"],
        "ownership": "managed",
        "source_type": source_type,
        "source": source,
        "subpath": subpath,
        "ref": ref,
        "commit": commit,
        "license": meta["license"],
        "license_source": meta["license_source"],
        "allow_unlicensed": bool(allow_unlicensed),
        "package_sha256": meta["package_sha256"],
        "skill_md_sha256": meta["skill_md_sha256"],
        "file_count": meta["file_count"],
        "has_scripts": meta["has_scripts"],
        "script_files": meta["script_files"],
        "requires": meta["requires"],
        "compatible_harnesses": meta["compatible_harnesses"],
        "installed_utc": installed_utc,
        "updated_utc": _now_iso(),
        "previous_revisions": previous_revisions,
    }


def _snapshot_dir_to_backup(lib_dir: Path, name: str, entry: dict[str, Any], verify_expected: bool = True) -> dict[str, Any]:
    src = lib_dir / "skills" / name
    if not src.is_dir():
        raise AgcBlockedError("MISSING_INSTALLED_SKILL", skill=name)
    active_hash, _ = compute_package_hash(src, limit_root=lib_dir / "skills")
    if verify_expected and active_hash != entry.get("package_sha256"):
        raise AgcBlockedError("PACKAGE_DRIFT_DETECTED", skill=name, expected=entry.get("package_sha256"), actual=active_hash)
    rev_id = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{(entry.get('commit') or 'local')[:7]}-{uuid.uuid4().hex[:6]}"
    bak_dir = lib_dir / ".agc-backups" / name / rev_id
    bak_dir.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, bak_dir, symlinks=False)
    bak_hash, _ = compute_package_hash(bak_dir, limit_root=lib_dir / ".agc-backups")
    if bak_hash != active_hash:
        shutil.rmtree(bak_dir, ignore_errors=True)
        raise AgcBlockedError("BACKUP_VERIFICATION_FAILED", skill=name, rev_id=rev_id)
    return {
        "rev_id": rev_id,
        "commit": entry.get("commit"),
        "version": entry.get("version"),
        "package_sha256": active_hash,
        "skill_md_sha256": sha256_file(bak_dir / "SKILL.md"),
        "license": entry.get("license"),
        "license_source": entry.get("license_source", "none"),
        "allow_unlicensed": bool(entry.get("allow_unlicensed", False)),
        "backup_rel_path": f".agc-backups/{name}/{rev_id}",
        "backed_up_utc": _now_iso(),
    }


def _plan_pruned_backups(lib_dir: Path, name: str, revs: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[Path]]:
    bak_root = lib_dir / ".agc-backups" / name
    prune_paths: list[Path] = []
    while len(revs) > MAX_BACKUP_REVISIONS:
        old = revs.pop(0)
        rid = old.get("rev_id") if isinstance(old, dict) else None
        if not isinstance(rid, str) or not SKILL_NAME_RE.match(rid) or ".." in rid:
            raise AgcBlockedError("CORRUPT_LOCKFILE", skill=name, detail="Unsafe backup rev_id.")
        prune_paths.append(resolve_safe_path(bak_root, rid))
    return revs, prune_paths


def _promote_dir_atomically(staging_src: Path, target_dir: Path) -> Path | None:
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    undo_dir: Path | None = None
    if target_dir.exists():
        undo_dir = target_dir.parent / f".undo-{target_dir.name}-{uuid.uuid4().hex[:6]}"
        os.replace(target_dir, undo_dir)
    stage_copy = target_dir.parent / f".stage-{target_dir.name}-{uuid.uuid4().hex[:6]}"
    try:
        shutil.copytree(staging_src, stage_copy, symlinks=False)
        os.replace(stage_copy, target_dir)
        return undo_dir
    except Exception:
        shutil.rmtree(stage_copy, ignore_errors=True)
        if undo_dir and undo_dir.exists() and not target_dir.exists():
            os.replace(undo_dir, target_dir)
        raise


def list_skills(lib_dir: Path, roots: dict[str, Path]) -> dict[str, Any]:
    """List all discoverable skills with tri-state ownership and dependency diagnostics."""
    lock = load_lockfile(lib_dir)
    data = discover_skills(lib_dir, roots)
    all_names = {s["name"] for s in data["skills"]}
    enriched: list[dict[str, Any]] = []
    for sk in data["skills"]:
        item = dict(sk)
        lk = lock.get(sk["name"]) if sk["ownership"] == "managed" else None
        if lk:
            item["license"] = lk.get("license", "UNKNOWN")
            item["has_scripts"] = bool(lk.get("has_scripts", False))
            item["script_files"] = list(lk.get("script_files", []))
            item["commit"] = lk.get("commit")
        item["missing_dependencies"] = sorted(set(sk.get("requires", [])) - all_names)
        enriched.append(item)
    return {"status": "OK", "advisory_note": ADVISORY_NOTE, "count": len(enriched), "skills": enriched}


def search_skills(
    lib_dir: Path, roots: dict[str, Path], query: str | None, source: str | None, domain: str | None = None
) -> dict[str, Any]:
    """Search discoverable central skills or inspect an external source repo."""
    load_lockfile(lib_dir)
    if not source:
        data = discover_skills(lib_dir, roots, domain=domain, query=query)
        return {"status": "OK", "source": "central-library", "count": data["count"], "skills": data["skills"]}

    stage_root = lib_dir / ".agc-staging" / f"search-{uuid.uuid4().hex}"
    stage_root.mkdir(parents=True, exist_ok=True)
    try:
        norm_src, src_type, commit = _fetch_source_to_dir(source, stage_root / "repo", None)
        repo_dir = stage_root / "repo"
        q_low = (query or "").strip().lower()
        d_low = (domain or "").strip().lower()
        results: list[dict[str, Any]] = []
        for sk_dir, rel, fm in _find_skills_in_tree(repo_dir):
            name = str(fm.get("name") or sk_dir.name).strip()
            desc = str(fm.get("description") or "").strip()
            tags = [str(x).lower() for x in (fm.get("domains") or []) + (fm.get("tags") or [])]
            if d_low and d_low not in tags and d_low not in desc.lower():
                continue
            if q_low and q_low not in name.lower() and q_low not in desc.lower():
                continue
            lic_name, lic_class, lic_src = _detect_license(sk_dir, repo_dir, fm)
            results.append({
                "name": name,
                "version": _skill_version(fm),
                "description": desc,
                "subpath": rel,
                "license": lic_name,
                "license_class": lic_class,
                "license_source": lic_src,
                "commit": commit,
                "source_type": src_type,
            })
        return {"status": "OK", "source": norm_src, "commit": commit, "count": len(results), "skills": results}
    finally:
        shutil.rmtree(stage_root, ignore_errors=True)


def inspect_skill(
    lib_dir: Path, roots: dict[str, Path], source: str, skill: str | None, ref: str | None, subpath: str | None
) -> dict[str, Any]:
    """Fetch source to temp staging, validate metadata/license/security without executing scripts, and clean up."""
    load_lockfile(lib_dir)
    stage_root = lib_dir / ".agc-staging" / f"inspect-{uuid.uuid4().hex}"
    stage_root.mkdir(parents=True, exist_ok=True)
    try:
        norm_src, src_type, commit = _fetch_source_to_dir(source, stage_root / "repo", ref)
        repo_dir = stage_root / "repo"
        sk_dir, rel, fm = _select_skill_from_tree(repo_dir, skill, subpath)
        name = _validate_skill_name(str(fm.get("name") or sk_dir.name).strip())
        pkg_hash, file_count = compute_package_hash(sk_dir, limit_root=repo_dir)
        lic_name, lic_class, lic_src = _detect_license(sk_dir, repo_dir, fm)
        findings, script_files = _scan_package_security(sk_dir)
        return {
            "status": "OK",
            "is_authorization_or_pass": False,
            "skill": {
                "name": name,
                "version": _skill_version(fm),
                "description": str(fm.get("description") or "").strip(),
                "source": norm_src,
                "source_type": src_type,
                "subpath": rel,
                "ref": ref,
                "commit": commit,
                "license": lic_name,
                "license_class": lic_class,
                "license_source": lic_src,
                "package_sha256": pkg_hash,
                "skill_md_sha256": sha256_file(sk_dir / "SKILL.md"),
                "file_count": file_count,
                "has_scripts": bool(script_files),
                "script_files": script_files,
                "security_findings": findings,
                "requires": fm.get("requires") if isinstance(fm.get("requires"), list) else [],
                "compatible_harnesses": fm.get("compatible_harnesses") if isinstance(fm.get("compatible_harnesses"), list) else [],
            },
        }
    finally:
        shutil.rmtree(stage_root, ignore_errors=True)


def install_skill(
    lib_dir: Path,
    roots: dict[str, Path],
    source: str,
    skill: str | None,
    ref: str | None = None,
    subpath: str | None = None,
    allow_unlicensed: bool = False,
) -> dict[str, Any]:
    """Install one third-party skill atomically into <library>/skills/<name>/ and record in skills-lock.json."""
    lock = load_lockfile(lib_dir)
    stage_root = lib_dir / ".agc-staging" / f"install-{uuid.uuid4().hex}"
    stage_root.mkdir(parents=True, exist_ok=True)
    undo_dir: Path | None = None
    target_dir: Path | None = None
    try:
        norm_src, src_type, commit = _fetch_source_to_dir(source, stage_root / "repo", ref)
        repo_dir = stage_root / "repo"
        sk_dir, rel, _ = _select_skill_from_tree(repo_dir, skill, subpath)
        meta = _validate_candidate_package(sk_dir, repo_dir, allow_unlicensed, lock, roots, lib_dir, allow_overwrite=False)
        target_dir = lib_dir / "skills" / meta["name"]
        undo_dir = _promote_dir_atomically(sk_dir, target_dir)
        entry = _build_lock_entry(meta, src_type, norm_src, rel, ref, commit, allow_unlicensed, _now_iso(), [])
        lock[meta["name"]] = entry
        _save_lockfile(lib_dir, lock)
        if undo_dir:
            shutil.rmtree(undo_dir, ignore_errors=True)
        return {"status": "INSTALLED", "is_authorization_or_pass": False, "skill": entry}
    except Exception:
        if target_dir is not None:
            shutil.rmtree(target_dir, ignore_errors=True)
            if undo_dir and undo_dir.exists():
                os.replace(undo_dir, target_dir)
        raise
    finally:
        shutil.rmtree(stage_root, ignore_errors=True)


def adopt_skill(
    lib_dir: Path, roots: dict[str, Path], skill: str, allow_unlicensed: bool = False
) -> dict[str, Any]:
    """Adopt an existing unmanaged_library skill under <library>/skills/<name>/ into skills-lock.json."""
    lock = load_lockfile(lib_dir)
    name = _validate_skill_name(skill)
    if name in lock:
        raise AgcBlockedError("ALREADY_MANAGED_SKILL", skill=name)
    sk_dir = resolve_safe_path(lib_dir / "skills", name)
    if not (sk_dir / "SKILL.md").is_file():
        raise AgcBlockedError("SKILL_NOT_FOUND", skill=name)
    meta = _validate_candidate_package(sk_dir, lib_dir / "skills", allow_unlicensed, lock, roots, lib_dir, allow_overwrite=True)
    entry = _build_lock_entry(meta, "adopted", str(sk_dir), ".", None, None, allow_unlicensed, _now_iso(), [])
    lock[name] = entry
    _save_lockfile(lib_dir, lock)
    return {"status": "ADOPTED", "is_authorization_or_pass": False, "skill": entry}


def _raise_unmanaged_or_external(lib_dir: Path, roots: dict[str, Path], name: str, missing_reason: str) -> None:
    _, skills_cat = load_catalog(lib_dir, roots)
    disc_by_name = {s["name"]: s for s in discover_skills(lib_dir, roots)["skills"]}
    if (name in disc_by_name and disc_by_name[name]["ownership"] == "external") or (
        name in skills_cat and skills_cat[name].get("source_root") != "library"
    ) or _has_external_skill_on_disk(roots, name):
        raise AgcBlockedError("EXTERNAL_RESOURCE_PROTECTED", skill=name)
    if (lib_dir / "skills" / name).exists() or (name in disc_by_name and disc_by_name[name]["ownership"] == "unmanaged_library"):
        raise AgcBlockedError("UNMANAGED_LIBRARY_SKILL", skill=name)
    raise AgcBlockedError(missing_reason, skill=name)


def update_skill(
    lib_dir: Path,
    roots: dict[str, Path],
    skill: str,
    ref: str | None = None,
    source_override: str | None = None,
    allow_unlicensed: bool | None = None,
) -> dict[str, Any]:
    """Update a managed skill atomically, saving a rollback snapshot."""
    lock = load_lockfile(lib_dir)
    name = _validate_skill_name(skill)
    if name not in lock:
        _raise_unmanaged_or_external(lib_dir, roots, name, "NOT_MANAGED_SKILL")
    cur = lock[name]
    src_to_fetch = source_override or cur["source"]
    if cur.get("source_type") == "adopted" and not source_override:
        raise AgcBlockedError("ADOPTED_SKILL_NO_UPSTREAM", skill=name)

    use_ref = ref if ref is not None else cur.get("ref")
    use_unlic = bool(cur.get("allow_unlicensed", False)) if allow_unlicensed is None else allow_unlicensed
    stage_root = lib_dir / ".agc-staging" / f"update-{uuid.uuid4().hex}"
    stage_root.mkdir(parents=True, exist_ok=True)
    undo_dir: Path | None = None
    target_dir = lib_dir / "skills" / name
    try:
        norm_src, src_type, commit = _fetch_source_to_dir(src_to_fetch, stage_root / "repo", use_ref)
        repo_dir = stage_root / "repo"
        sk_dir, rel, _ = _select_skill_from_tree(repo_dir, name, None if source_override else cur.get("subpath"))
        meta = _validate_candidate_package(sk_dir, repo_dir, use_unlic, lock, roots, lib_dir, allow_overwrite=True)
        snap = _snapshot_dir_to_backup(lib_dir, name, cur, verify_expected=True)
        revs, prune_paths = _plan_pruned_backups(lib_dir, name, list(cur.get("previous_revisions", [])) + [snap])
        undo_dir = _promote_dir_atomically(sk_dir, target_dir)
        updated = _build_lock_entry(
            meta, src_type, norm_src, rel, use_ref, commit, use_unlic, cur.get("installed_utc") or _now_iso(), revs
        )
        lock[name] = updated
        _save_lockfile(lib_dir, lock)
        for old_dir in prune_paths:
            shutil.rmtree(old_dir, ignore_errors=True)
        if undo_dir:
            shutil.rmtree(undo_dir, ignore_errors=True)
        return {"status": "UPDATED", "is_authorization_or_pass": False, "skill": updated}
    except Exception:
        if undo_dir and undo_dir.exists():
            shutil.rmtree(target_dir, ignore_errors=True)
            os.replace(undo_dir, target_dir)
        raise
    finally:
        shutil.rmtree(stage_root, ignore_errors=True)


def rollback_skill(lib_dir: Path, roots: dict[str, Path], skill: str, rev_id: str | None = None) -> dict[str, Any]:
    """Roll back a managed skill to a saved snapshot while preserving pre-rollback state for roll-forward."""
    lock = load_lockfile(lib_dir)
    name = _validate_skill_name(skill)
    if name not in lock:
        _raise_unmanaged_or_external(lib_dir, roots, name, "NOT_MANAGED_SKILL")
    cur = lock[name]
    revs = list(cur.get("previous_revisions", []))
    if not revs:
        raise AgcBlockedError("NO_ROLLBACK_REVISION", skill=name)

    target_rev = revs[-1] if rev_id is None else next((r for r in revs if r["rev_id"] == rev_id), None)
    if target_rev is None:
        raise AgcBlockedError("ROLLBACK_REVISION_NOT_FOUND", skill=name, rev=rev_id)
    bak_src = resolve_safe_path(lib_dir / ".agc-backups" / name, target_rev["rev_id"])
    if not (bak_src / "SKILL.md").is_file():
        raise AgcBlockedError("MISSING_BACKUP_SNAPSHOT", skill=name, rev_id=target_rev["rev_id"])

    bak_hash, bak_count = compute_package_hash(bak_src, limit_root=lib_dir / ".agc-backups")
    if bak_hash != target_rev.get("package_sha256"):
        raise AgcBlockedError("CORRUPT_BACKUP_SNAPSHOT", skill=name, rev_id=target_rev["rev_id"])

    pre_snap = _snapshot_dir_to_backup(lib_dir, name, cur, verify_expected=False) if (lib_dir / "skills" / name / "SKILL.md").is_file() else None
    target_dir = lib_dir / "skills" / name
    undo_dir: Path | None = None
    try:
        new_revs, prune_paths = _plan_pruned_backups(lib_dir, name, revs + ([pre_snap] if pre_snap else []))
        undo_dir = _promote_dir_atomically(bak_src, target_dir)
        restored = {
            **cur,
            "version": target_rev.get("version") or cur.get("version"),
            "commit": target_rev.get("commit"),
            "license": target_rev.get("license") or cur.get("license"),
            "license_source": target_rev.get("license_source") or cur.get("license_source", "none"),
            "allow_unlicensed": bool(target_rev.get("allow_unlicensed", cur.get("allow_unlicensed", False))),
            "package_sha256": bak_hash,
            "skill_md_sha256": sha256_file(target_dir / "SKILL.md"),
            "file_count": bak_count,
            "updated_utc": _now_iso(),
            "previous_revisions": new_revs,
        }
        lock[name] = restored
        _save_lockfile(lib_dir, lock)
        for old_dir in prune_paths:
            shutil.rmtree(old_dir, ignore_errors=True)
        if undo_dir:
            shutil.rmtree(undo_dir, ignore_errors=True)
        return {"status": "ROLLED_BACK", "is_authorization_or_pass": False, "skill": restored, "restored_rev_id": target_rev["rev_id"]}
    except Exception:
        if pre_snap:
            shutil.rmtree(lib_dir / ".agc-backups" / name / pre_snap["rev_id"], ignore_errors=True)
        if undo_dir and undo_dir.exists():
            shutil.rmtree(target_dir, ignore_errors=True)
            os.replace(undo_dir, target_dir)
        raise


def uninstall_skill(lib_dir: Path, roots: dict[str, Path], skill: str, keep_backup: bool = False) -> dict[str, Any]:
    """Uninstall a managed central skill while protecting external, unmanaged, and workflow-required skills."""
    lock = load_lockfile(lib_dir)
    name = _validate_skill_name(skill)
    workflows, _ = load_catalog(lib_dir, roots)
    if name not in lock:
        _raise_unmanaged_or_external(lib_dir, roots, name, "UNKNOWN_SKILL")

    dependents = [wf_id for wf_id, wf in workflows.items() if name in wf.get("required_skills", [])]
    if dependents:
        raise AgcBlockedError("REQUIRED_BY_WORKFLOW", skill=name, workflows=sorted(dependents))

    archived_rev = None
    if keep_backup and (lib_dir / "skills" / name).is_dir():
        archived_rev = _snapshot_dir_to_backup(lib_dir, name, lock[name], verify_expected=False)
    shutil.rmtree(lib_dir / "skills" / name, ignore_errors=True)
    if not keep_backup:
        shutil.rmtree(lib_dir / ".agc-backups" / name, ignore_errors=True)
    lock.pop(name)
    _save_lockfile(lib_dir, lock)
    return {"status": "UNINSTALLED", "is_authorization_or_pass": False, "skill": name, "kept_backup_rev": archived_rev["rev_id"] if archived_rev else None}


def verify_skills(lib_dir: Path, roots: dict[str, Path], skill: str | None = None) -> tuple[int, dict[str, Any]]:
    """Verify managed skill package hashes against skills-lock.json and check dependencies."""
    lock = load_lockfile(lib_dir)
    if skill and skill not in lock:
        raise AgcBlockedError("NOT_MANAGED_SKILL", skill=skill)
    targets = [skill] if skill else sorted(lock)

    all_disc = discover_skills(lib_dir, roots)["skills"]
    all_names = {s["name"] for s in all_disc}
    unmanaged = sorted(s["name"] for s in all_disc if s["ownership"] == "unmanaged_library")
    verified, drifted, missing, missing_deps = [], [], [], {}

    for name in targets:
        entry = lock[name]
        sk_dir = resolve_safe_path(lib_dir / "skills", name)
        if not (sk_dir / "SKILL.md").is_file():
            missing.append({"name": name, "reason": "MISSING_SKILL_DIR"})
            continue
        actual_pkg, actual_count = compute_package_hash(sk_dir, limit_root=lib_dir / "skills")
        actual_md = sha256_file(sk_dir / "SKILL.md")
        reqs = set(entry.get("requires", []))
        if reqs - all_names:
            missing_deps[name] = sorted(reqs - all_names)
        if actual_pkg != entry["package_sha256"] or actual_md != entry["skill_md_sha256"]:
            drifted.append({
                "name": name,
                "reason": "PACKAGE_HASH_MISMATCH",
                "expected_package_sha256": entry["package_sha256"],
                "actual_package_sha256": actual_pkg,
            })
        else:
            verified.append({"name": name, "package_sha256": actual_pkg, "file_count": actual_count})

    base = {
        "is_authorization_or_pass": False,
        "verified": verified,
        "drifted": drifted,
        "missing": missing,
        "missing_dependencies": missing_deps,
        "unmanaged_library_skills": unmanaged,
    }
    if missing:
        return 1, {"status": "BLOCKED", "reason": "MISSING_INSTALLED_SKILL", **base}
    if drifted:
        return 3, {"status": "DRIFTED", **base}
    return 0, {"status": "VERIFIED", "count": len(verified), **base}
