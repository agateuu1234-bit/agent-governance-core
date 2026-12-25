"""Deterministic governance catalog loading, skill discovery, resolution, and state recovery.

Frontmatter subset: parses `---`-fenced top-level `key: value`, single-line `[a, b]`
lists, and 2-space `- item` lists for structured list keys (`domains`, `tags`,
`requires`, `compatible_harnesses`, `work_classes`, `required_skills`,
`optional_skills`), plus indented folded/literal continuation (`>` / `|`) for scalar
keys such as `description`. Intentionally NOT a full YAML parser.
"""
from __future__ import annotations

from datetime import datetime, timezone
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from typing import Any, NoReturn

WORK_CLASSES = frozenset({"development", "non-development", "mixed"})
WF_KINDS = frozenset({"domain-workflow", "default-workflow"})
ALL_WF_KINDS = frozenset({"workflow", "domain-workflow", "default-workflow"})
CATALOG_SCHEMAS = frozenset({"agc-catalog/v1", "agc-catalog/v2"})
PROFILE_SCHEMA = "agc-profile/v1"
LOCKFILE_SCHEMA = "agc-skills-lock/v1"
LOCK_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$")
PACKAGE_EXCLUDED_DIRS = frozenset({".git", "__pycache__", "__pypackages__"})
PACKAGE_EXCLUDED_FILES = frozenset({"metadata.json"})
LIST_FM_KEYS = frozenset({
    "domains",
    "tags",
    "requires",
    "compatible_harnesses",
    "work_classes",
    "required_skills",
    "optional_skills",
})
STATE_SCHEMA = "agc-state/v1"
ADVISORY_NOTE = (
    "Advisory resolution snapshot only; NOT independent authorization, "
    "runtime enforcement, or Review PASS."
)
_MISSING_PATH_ERRNOS = frozenset({errno.ENOENT, errno.ENOTDIR})
PERMISSION_DENIED_HINT = (
    "Access blocked by OS/sandbox permissions (not a missing governance asset). "
    "Grant read-only read_file(<abs_path>) permissions for the blocked path, or retry "
    "the single read-only AGC command with native approval."
)


class AgcBlockedError(Exception):
    """Fail-closed operational block with structured reason and exit code."""

    def __init__(self, reason: str, code: int = 1, **extra: Any) -> None:
        super().__init__(reason)
        self.reason = reason
        self.code = code
        self.extra = extra


def _is_permission_error(exc: BaseException) -> bool:
    return isinstance(exc, PermissionError) or (
        isinstance(exc, OSError) and exc.errno in {errno.EPERM, errno.EACCES}
    )


def _raise_os_error(path: Path, exc: OSError, **extra: Any) -> NoReturn:
    # Check PermissionError before generic IO_ERROR because PermissionError subclasses OSError.
    if _is_permission_error(exc):
        raise AgcBlockedError(
            "PERMISSION_DENIED",
            path=str(path),
            detail=f"Permission denied accessing {path}: {exc}",
            hint=PERMISSION_DENIED_HINT,
            **extra,
        ) from exc
    raise AgcBlockedError("IO_ERROR", detail=str(exc), **extra) from exc


def _stat_result(path: Path, *, follow_symlinks: bool = True, **extra: Any) -> os.stat_result | None:
    try:
        return os.stat(path) if follow_symlinks else os.lstat(path)
    except OSError as exc:
        if _is_permission_error(exc):
            _raise_os_error(path, exc, **extra)
        if exc.errno in _MISSING_PATH_ERRNOS:
            return None
        _raise_os_error(path, exc, **extra)


def _path_exists(path: Path, *, follow_symlinks: bool = True, **extra: Any) -> bool:
    return _stat_result(path, follow_symlinks=follow_symlinks, **extra) is not None


def _path_is_file(path: Path, **extra: Any) -> bool:
    st = _stat_result(path, follow_symlinks=True, **extra)
    return st is not None and stat.S_ISREG(st.st_mode)


def _path_is_dir(path: Path, **extra: Any) -> bool:
    st = _stat_result(path, follow_symlinks=True, **extra)
    return st is not None and stat.S_ISDIR(st.st_mode)


def _resolve_path_os(path: Path, **extra: Any) -> Path:
    try:
        return path.resolve()
    except OSError as exc:
        _raise_os_error(path, exc, **extra)


def _read_text_safe(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        _raise_os_error(path, exc)
    except UnicodeDecodeError as exc:
        raise AgcBlockedError("INVALID_FRONTMATTER", rel_path=path.name, detail=str(exc)) from exc


def _read_bytes_safe(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as exc:
        _raise_os_error(path, exc)


def _sha256(path: Path) -> str:
    return hashlib.sha256(_read_bytes_safe(path)).hexdigest()


def _collect_package_files(
    current: Path,
    base: Path,
    limit: Path,
    seen_dirs: set[tuple[int, int]],
    entries: list[tuple[str, bytes]],
) -> None:
    try:
        children = sorted(current.iterdir(), key=lambda p: p.name.encode("utf-8"))
    except OSError as exc:
        _raise_os_error(current, exc)

    for child in children:
        lst = _stat_result(child, follow_symlinks=False, rel_path=child.relative_to(base).as_posix())
        is_link = lst is not None and stat.S_ISLNK(lst.st_mode)
        if is_link:
            rel_pos = child.relative_to(base).as_posix()
            try:
                os.stat(child)
            except OSError as exc:
                if _is_permission_error(exc):
                    _raise_os_error(child, exc, rel_path=rel_pos)
                if exc.errno in _MISSING_PATH_ERRNOS:
                    raise AgcBlockedError("UNSAFE_SYMLINK", rel_path=rel_pos, detail="Broken symlink.") from exc
                if exc.errno == errno.ELOOP:
                    raise AgcBlockedError("UNSAFE_SYMLINK", rel_path=rel_pos, detail=f"Symlink cycle: {exc}") from exc
                _raise_os_error(child, exc, rel_path=rel_pos)
            try:
                resolved = child.resolve()
            except OSError as exc:
                if _is_permission_error(exc):
                    _raise_os_error(child, exc, rel_path=rel_pos)
                if exc.errno == errno.ELOOP:
                    raise AgcBlockedError("UNSAFE_SYMLINK", rel_path=rel_pos, detail=str(exc)) from exc
                _raise_os_error(child, exc, rel_path=rel_pos)
            except RuntimeError as exc:
                raise AgcBlockedError("UNSAFE_SYMLINK", detail=str(exc)) from exc
            if ".git" in resolved.parts or not resolved.is_relative_to(limit):
                raise AgcBlockedError("UNSAFE_SYMLINK", rel_path=rel_pos, detail="Symlink escapes allowed root.")
        else:
            resolved = child

        st = _stat_result(resolved, follow_symlinks=True)
        if st is not None and stat.S_ISDIR(st.st_mode):
            if child.name in PACKAGE_EXCLUDED_DIRS:
                continue
            dir_id = (st.st_dev, st.st_ino)
            if dir_id in seen_dirs:
                raise AgcBlockedError("UNSAFE_SYMLINK", rel_path=child.relative_to(base).as_posix(), detail="Symlink cycle detected.")
            seen_dirs.add(dir_id)
            _collect_package_files(child, base, limit, seen_dirs, entries)
            seen_dirs.remove(dir_id)
        elif st is not None and stat.S_ISREG(st.st_mode):
            if child.name in PACKAGE_EXCLUDED_FILES:
                continue
            data = _read_bytes_safe(resolved)
            if b"\x00" not in data:
                data = data.replace(b"\r\n", b"\n")
            entries.append((child.relative_to(base).as_posix(), data))


def compute_package_hash(skill_dir: Path, limit_root: Path | None = None) -> tuple[str, int]:
    """Compute deterministic vercel-labs/skills v2 computedHash over a skill directory."""
    try:
        base = skill_dir.resolve()
        limit = (limit_root or base).resolve()
    except OSError as exc:
        _raise_os_error(skill_dir, exc)
    st = _stat_result(base, follow_symlinks=True)
    if st is None or not stat.S_ISDIR(st.st_mode):
        raise AgcBlockedError("MISSING_CATALOG_ASSET", detail=f"Skill directory not found: {skill_dir}")

    entries: list[tuple[str, bytes]] = []
    _collect_package_files(base, base, limit, {(st.st_dev, st.st_ino)}, entries)
    entries.sort(key=lambda item: item[0].encode("utf-8"))

    digest = hashlib.sha256()
    for rel_posix, data in entries:
        digest.update(rel_posix.encode("utf-8"))
        digest.update(b"\x00")
        digest.update(str(len(data)).encode("ascii"))
        digest.update(b"\x00")
        digest.update(data)
    return digest.hexdigest(), len(entries)


def load_lockfile(lib_dir: Path) -> dict[str, dict[str, Any]]:
    """Load and strictly validate `<library>/skills-lock.json` if present."""
    lock_path = _resolve_safe_path(lib_dir, "skills-lock.json")
    if not _path_exists(lock_path):
        return {}
    try:
        raw = json.loads(_read_text_safe(lock_path))
    except json.JSONDecodeError as exc:
        raise AgcBlockedError("CORRUPT_LOCKFILE", detail=f"Invalid JSON in skills-lock.json: {exc}") from exc
    if not isinstance(raw, dict) or raw.get("schema") != LOCKFILE_SCHEMA or not isinstance(raw.get("skills"), dict):
        raise AgcBlockedError("CORRUPT_LOCKFILE", detail=f"skills-lock.json must use schema '{LOCKFILE_SCHEMA}' with a 'skills' map.")
    validated: dict[str, dict[str, Any]] = {}
    for name, entry in raw["skills"].items():
        if not isinstance(name, str) or not LOCK_NAME_RE.match(name) or ".." in name or not isinstance(entry, dict):
            raise AgcBlockedError("CORRUPT_LOCKFILE", detail="Malformed or unsafe skill name in skills-lock.json.")
        for req_key in ("name", "package_sha256", "skill_md_sha256", "version"):
            if not isinstance(entry.get(req_key), str) or not entry[req_key].strip():
                raise AgcBlockedError("CORRUPT_LOCKFILE", detail=f"Missing or invalid '{req_key}' for '{name}' in skills-lock.json.")
        if entry["name"] != name:
            raise AgcBlockedError("CORRUPT_LOCKFILE", detail=f"Lockfile key mismatch for '{name}'.")
        revs = entry.get("previous_revisions", [])
        if not isinstance(revs, list):
            raise AgcBlockedError("CORRUPT_LOCKFILE", detail=f"Invalid previous_revisions for '{name}'.")
        for rev in revs:
            rid = rev.get("rev_id") if isinstance(rev, dict) else None
            if not isinstance(rid, str) or not LOCK_NAME_RE.match(rid) or ".." in rid:
                raise AgcBlockedError("CORRUPT_LOCKFILE", detail=f"Malformed or unsafe backup rev_id for '{name}'.")
        validated[name] = entry
    return validated


def _strip_quotes(val: str) -> str:
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
        return val[1:-1]
    return val


def _parse_list_value(key: str, val: str, name: str) -> tuple[list[str], bool]:
    if val == "":
        return [], True
    if val in {">", "|", ">-", "|-"}:
        raise AgcBlockedError("UNSUPPORTED_FRONTMATTER", rel_path=name, detail=f"Block scalar unsupported for '{key}'.")
    if val.startswith("[") and val.endswith("]") and "[" not in val[1:-1] and "]" not in val[1:-1]:
        return [_strip_quotes(x.strip()) for x in val[1:-1].split(",") if x.strip()], False
    raise AgcBlockedError("UNSUPPORTED_FRONTMATTER", rel_path=name, detail=f"Unsupported list syntax for '{key}'.")


def _handle_fm_kv(meta: dict[str, Any], line: str, name: str) -> tuple[str | None, str | None, str | None]:
    if ":" not in line:
        raise AgcBlockedError("INVALID_FRONTMATTER", rel_path=name, detail=f"Malformed frontmatter line: {line}")
    k, v = (s.strip() for s in line.split(":", 1))
    if k in LIST_FM_KEYS:
        items, is_multiline = _parse_list_value(k, v, name)
        meta[k] = items
        return (k if is_multiline else None), None, None
    if k == "metadata" and v == "":
        meta["metadata"] = {}
        return None, None, "metadata"
    if v in {">", "|", ">-", "|-"}:
        meta[k] = ""
        return None, k, None
    meta[k] = _strip_quotes(v)
    return None, None, None


def _parse_frontmatter(path: Path) -> dict[str, Any]:
    lines = _read_text_safe(path).splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    meta: dict[str, Any] = {}
    list_key: str | None = None
    block_key: str | None = None
    map_key: str | None = None
    block_lines: list[str] = []

    for line in lines[1:]:
        if line.strip() == "---":
            if block_key:
                meta[block_key] = " ".join(block_lines).strip()
            return meta
        if not line.strip() or (not line.startswith((" ", "\t")) and line.lstrip().startswith("#")):
            continue
        if block_key and line.startswith((" ", "\t")):
            block_lines.append(line.strip())
            continue
        if block_key:
            meta[block_key] = " ".join(block_lines).strip()
            block_key, block_lines = None, []
        if line.startswith((" ", "\t")):
            stripped = line.lstrip()
            if stripped.startswith("- ") and list_key:
                item = _strip_quotes(stripped[2:].strip())
                if item:
                    meta[list_key].append(item)
                continue
            if map_key and ":" in stripped and not stripped.startswith("- "):
                sk, sv = (s.strip() for s in stripped.split(":", 1))
                if sv in {">", "|", ">-", "|-"} or not sk:
                    raise AgcBlockedError("UNSUPPORTED_FRONTMATTER", rel_path=path.name, detail=f"Unsupported nested metadata syntax: {stripped}")
                meta[map_key][sk] = _strip_quotes(sv)
                continue
            raise AgcBlockedError("UNSUPPORTED_FRONTMATTER", rel_path=path.name, detail=f"Unsupported indentation: {line.strip()}")
        list_key, block_key, map_key = _handle_fm_kv(meta, line, path.name)
    raise AgcBlockedError("INVALID_FRONTMATTER", rel_path=path.name, detail="Unclosed YAML frontmatter fence.")


parse_frontmatter = _parse_frontmatter
sha256_file = _sha256


def _as_str_list(val: Any) -> list[str]:
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()]
    return [str(val).strip()] if isinstance(val, str) and val.strip() else []


def _resolve_safe_path(root: Path, rel_path: str) -> Path:
    if not isinstance(rel_path, str) or not rel_path.strip() or rel_path != rel_path.strip() or "\x00" in rel_path:
        raise AgcBlockedError("PATH_TRAVERSAL_BLOCKED", detail="Empty, padded, or NUL-containing relative path.")
    rel = Path(rel_path)
    if rel.is_absolute() or ".." in rel.parts:
        raise AgcBlockedError("PATH_TRAVERSAL_BLOCKED", rel_path=rel_path)
    try:
        root_res = root.resolve()
        target = (root_res / rel).resolve()
    except OSError as exc:
        _raise_os_error(root / rel, exc)
    except ValueError as exc:
        raise AgcBlockedError("IO_ERROR", detail=str(exc)) from exc
    if not target.is_relative_to(root_res):
        raise AgcBlockedError("PATH_TRAVERSAL_BLOCKED", rel_path=rel_path)
    return target


resolve_safe_path = _resolve_safe_path


def parse_source_roots(lib_dir: Path, root_specs: list[str]) -> dict[str, Path]:
    """Validate and resolve `--library` and `--source-root alias=path` declarations."""
    try:
        lib_res = lib_dir.resolve()
    except OSError as exc:
        _raise_os_error(lib_dir, exc)
    except ValueError as exc:
        raise AgcBlockedError("IO_ERROR", detail=str(exc)) from exc
    if not _path_is_dir(lib_res):
        raise AgcBlockedError("MISSING_OR_INVALID_CATALOG", detail="Library directory not found.")
    roots: dict[str, Path] = {"library": lib_res}
    for spec in root_specs:
        alias, sep, raw_path = spec.partition("=")
        alias, raw_path = alias.strip(), raw_path.strip()
        if not sep or not alias or not raw_path or alias == "library":
            raise AgcBlockedError("INVALID_SOURCE_ROOT", spec=spec)
        try:
            root_path = Path(raw_path).resolve()
        except OSError as exc:
            _raise_os_error(Path(raw_path), exc, source_root=alias)
        except ValueError as exc:
            raise AgcBlockedError("IO_ERROR", detail=str(exc)) from exc
        if not _path_is_dir(root_path, source_root=alias):
            raise AgcBlockedError("UNKNOWN_SOURCE_ROOT", source_root=alias)
        roots[alias] = root_path
    return roots


def _load_asset_ref(roots: dict[str, Path], source_root: str, rel_path: str) -> Path:
    if source_root not in roots:
        raise AgcBlockedError("UNKNOWN_SOURCE_ROOT", source_root=source_root)
    target = _resolve_safe_path(roots[source_root], rel_path)
    if not _path_is_file(target, source_root=source_root, rel_path=rel_path):
        raise AgcBlockedError("MISSING_CATALOG_ASSET", source_root=source_root, rel_path=rel_path)
    return target


def _register_unique(store: dict[str, dict[str, Any]], entry: dict[str, Any]) -> None:
    if entry["name"] in store:
        raise AgcBlockedError("DUPLICATE_RESOURCE_NAME", name=entry["name"])
    store[entry["name"]] = entry


def _build_skill_entry(
    name: str,
    src: str,
    rel_path: str,
    target: Path,
    meta: dict[str, Any],
    spec: dict[str, Any] | None = None,
    roots: dict[str, Path] | None = None,
    lock_skills: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    spec = spec or {}
    lock_skills = lock_skills or {}
    meta_nested = meta.get("metadata") if isinstance(meta.get("metadata"), dict) else {}
    pick = lambda key: _as_str_list(spec[key] if spec.get(key) is not None else meta.get(key))
    ownership = "managed" if (src == "library" and name in lock_skills) else ("unmanaged_library" if src == "library" else "external")
    limit = _resolve_path_os(roots[src]) if (roots and src in roots and src != "library") else _resolve_path_os(target.parent)
    pkg_sha, _ = compute_package_hash(target.parent, limit_root=limit)
    md_sha = _sha256(target)
    integrity_ok = True
    expected_pkg: str | None = None
    expected_md: str | None = None
    if ownership == "managed":
        lk = lock_skills[name]
        expected_pkg = lk.get("package_sha256")
        expected_md = lk.get("skill_md_sha256")
        integrity_ok = bool(expected_pkg and expected_md and pkg_sha == expected_pkg and md_sha == expected_md)
    entry: dict[str, Any] = {
        "name": name,
        "version": str(spec.get("version") or meta.get("version") or meta_nested.get("version") or "unpinned").strip(),
        "kind": str(meta.get("kind") or "professional-skill").strip(),
        "ownership": ownership,
        "integrity_ok": integrity_ok,
        "description": str(spec.get("description") or meta.get("description") or "").strip(),
        "domains": pick("domains"),
        "tags": pick("tags"),
        "requires": pick("requires"),
        "compatible_harnesses": pick("compatible_harnesses"),
        "source_root": src,
        "rel_path": rel_path,
        "path": str(target),
        "sha256": md_sha,
        "package_sha256": pkg_sha,
    }
    if not integrity_ok:
        entry["expected_package_sha256"] = expected_pkg
        entry["expected_sha256"] = expected_md
    return entry


def _should_skip_external_symlink_entry(entry: Path, root_res: Path, src: str, subdir: str) -> bool:
    """Skip top-level escaping, dangling, or cyclic symlinks in non-library skill roots before traversal."""
    if src == "library":
        return False
    lst = _stat_result(entry, follow_symlinks=False, source_root=src, subdir=subdir)
    if lst is None:
        return True
    if not stat.S_ISLNK(lst.st_mode):
        return False
    try:
        resolved = entry.resolve(strict=False)
        if not resolved.is_relative_to(root_res):
            return True
        strict_resolved = entry.resolve(strict=True)
    except RuntimeError:
        return True
    except OSError as exc:
        if exc.errno in _MISSING_PATH_ERRNOS or exc.errno == errno.ELOOP:
            return True
        _raise_os_error(entry, exc, source_root=src, subdir=subdir)
    return not strict_resolved.is_relative_to(root_res)


def _scan_skill_root(
    roots: dict[str, Path],
    sr: Any,
    skills: dict[str, dict[str, Any]],
    lock_skills: dict[str, dict[str, Any]],
) -> None:
    if not isinstance(sr, dict) or not isinstance(sr.get("subdir"), str) or not sr["subdir"].strip():
        raise AgcBlockedError("MISSING_OR_INVALID_CATALOG", detail="Invalid skill_roots entry.")
    src = str(sr.get("source_root", "library"))
    if src not in roots:
        raise AgcBlockedError("UNKNOWN_SOURCE_ROOT", source_root=src)
    base = _resolve_safe_path(roots[src], sr["subdir"])
    if not _path_is_dir(base, source_root=src, subdir=sr["subdir"]):
        raise AgcBlockedError("MISSING_SKILL_ROOT", source_root=src, subdir=sr["subdir"])
    root_res = _resolve_path_os(roots[src], source_root=src)
    try:
        entries = sorted(base.iterdir(), key=lambda p: p.name.encode("utf-8"))
    except OSError as exc:
        _raise_os_error(base, exc, source_root=src, subdir=sr["subdir"])
    for entry in entries:
        if entry.name.startswith("."):
            continue
        if _should_skip_external_symlink_entry(entry, root_res, src, sr["subdir"]):
            continue
        st = _stat_result(entry, follow_symlinks=True, source_root=src, subdir=sr["subdir"])
        if st is None or not stat.S_ISDIR(st.st_mode):
            continue
        md = entry / "SKILL.md"
        if not _path_is_file(md, source_root=src, subdir=sr["subdir"]):
            continue
        target = _resolve_safe_path(root_res, (Path(sr["subdir"]) / entry.name / "SKILL.md").as_posix())
        meta = _parse_frontmatter(target)
        if meta.get("kind") in ALL_WF_KINDS:
            continue  # Ignore workflow assets inside skill directories.
        name = str(meta.get("name") or entry.name).strip()
        _register_unique(
            skills,
            _build_skill_entry(name, src, target.relative_to(root_res).as_posix(), target, meta, None, roots, lock_skills),
        )


def _load_catalog_workflows(
    raw_workflows: list[Any], roots: dict[str, Path], *, catalog_schema: str = "agc-catalog/v1"
) -> dict[str, dict[str, Any]]:
    workflows: dict[str, dict[str, Any]] = {}
    allowed_kinds = ALL_WF_KINDS if catalog_schema == "agc-catalog/v2" else WF_KINDS
    for wf in raw_workflows:
        if not isinstance(wf, dict) or not wf.get("name") or not wf.get("rel_path"):
            raise AgcBlockedError("MISSING_OR_INVALID_CATALOG", detail="Invalid workflow catalog entry.")
        kind = wf.get("kind")
        if kind is None and catalog_schema == "agc-catalog/v2":
            kind = "workflow"
        if not isinstance(kind, str) or kind not in allowed_kinds:
            raise AgcBlockedError("MISSING_OR_INVALID_CATALOG", detail="Invalid workflow catalog entry.")
        src = str(wf.get("source_root", "library"))
        target = _load_asset_ref(roots, src, str(wf["rel_path"]))
        meta = _parse_frontmatter(target)
        _register_unique(workflows, {
            "name": str(wf["name"]).strip(),
            "version": str(wf.get("version") or meta.get("version") or "unpinned").strip(),
            "kind": str(kind),
            "domains": _as_str_list(wf.get("domains")),
            "work_classes": _as_str_list(wf.get("work_classes")),
            "required_skills": _as_str_list(wf.get("required_skills")),
            "optional_skills": _as_str_list(wf.get("optional_skills")),
            "source_root": src,
            "rel_path": str(wf["rel_path"]),
            "path": str(target),
            "sha256": _sha256(target),
        })
    return workflows


def _load_catalog_skills(
    cat: dict[str, Any],
    roots: dict[str, Path],
    lock_skills: dict[str, dict[str, Any]],
    *,
    catalog_schema: str = "agc-catalog/v1",
) -> dict[str, dict[str, Any]]:
    skills: dict[str, dict[str, Any]] = {}
    wf_kinds = ALL_WF_KINDS if catalog_schema == "agc-catalog/v2" else WF_KINDS
    for sk in cat.get("skills", []) or []:
        if not isinstance(sk, dict) or not sk.get("name") or not sk.get("rel_path"):
            raise AgcBlockedError("MISSING_OR_INVALID_CATALOG", detail="Invalid skill catalog entry.")
        src = str(sk.get("source_root", "library"))
        target = _load_asset_ref(roots, src, str(sk["rel_path"]))
        meta = _parse_frontmatter(target)
        sk_kind = sk.get("kind")
        if sk_kind is not None and not isinstance(sk_kind, str):
            raise AgcBlockedError("MISSING_OR_INVALID_CATALOG", detail="Invalid skill catalog entry.")
        if (isinstance(sk_kind, str) and sk_kind in wf_kinds) or meta.get("kind") in wf_kinds:
            raise AgcBlockedError("UNAPPROVED_WORKFLOW_IN_SKILLS", name=str(sk["name"]))
        _register_unique(
            skills,
            _build_skill_entry(str(sk["name"]).strip(), src, str(sk["rel_path"]), target, meta, sk, roots, lock_skills),
        )
    for sr in cat.get("skill_roots", []) or []:
        _scan_skill_root(roots, sr, skills, lock_skills)
    return skills


def _read_catalog_doc(lib_dir: Path) -> tuple[dict[str, Any], str]:
    cat_path = _resolve_safe_path(lib_dir, "catalog.json")
    if not _path_is_file(cat_path):
        raise AgcBlockedError("MISSING_OR_INVALID_CATALOG", detail="catalog.json not found.")
    try:
        cat = json.loads(_read_text_safe(cat_path))
        if not isinstance(cat, dict):
            raise ValueError("catalog.json must be an object.")
        schema = str(cat.get("schema") or "agc-catalog/v1")
        if schema not in CATALOG_SCHEMAS:
            raise ValueError(f"Unsupported catalog schema: {schema}")
        if schema == "agc-catalog/v1":
            if not isinstance(cat.get("workflows"), list):
                raise ValueError("catalog.json must be an object with a workflows list.")
        else:
            raw_wf = cat.get("workflows")
            if raw_wf is not None and not isinstance(raw_wf, list):
                raise ValueError("catalog.json workflows must be a list when provided.")
    except (json.JSONDecodeError, ValueError) as exc:
        raise AgcBlockedError("MISSING_OR_INVALID_CATALOG", detail=str(exc)) from exc
    return cat, schema


def load_catalog(lib_dir: Path, roots: dict[str, Path]) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Load trusted catalog workflows and discoverable skills."""
    lock_skills = load_lockfile(lib_dir)
    cat, schema = _read_catalog_doc(lib_dir)
    raw_workflows = cat.get("workflows") if cat.get("workflows") is not None else []
    return (
        _load_catalog_workflows(raw_workflows, roots, catalog_schema=schema),
        _load_catalog_skills(cat, roots, lock_skills, catalog_schema=schema),
    )


def _validate_policy_docs(raw_docs: Any, roots: dict[str, Path]) -> list[dict[str, Any]]:
    if raw_docs is None:
        return []
    if not isinstance(raw_docs, list):
        raise AgcBlockedError("INVALID_PROFILE", detail="Field 'policy_docs' must be a list.")
    docs: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for doc in raw_docs:
        if not isinstance(doc, dict):
            raise AgcBlockedError("INVALID_PROFILE", detail="Each policy_docs entry must be an object.")
        doc_id = doc.get("id")
        label = doc.get("label")
        rel_path = doc.get("rel_path")
        if not all(isinstance(v, str) and v.strip() for v in (doc_id, label, rel_path)):
            raise AgcBlockedError("INVALID_PROFILE", detail="policy_docs entry requires non-empty id, label, and rel_path.")
        doc_id_clean = doc_id.strip()
        if doc_id_clean in seen_ids:
            raise AgcBlockedError("INVALID_PROFILE", detail=f"Duplicate policy_docs id: {doc_id_clean}")
        seen_ids.add(doc_id_clean)
        src_raw = doc.get("source_root", "library")
        if not isinstance(src_raw, str) or not src_raw.strip():
            raise AgcBlockedError("INVALID_PROFILE", detail=f"policy_docs[{doc_id_clean}].source_root must be a non-empty string.")
        src = src_raw.strip()
        if src not in roots:
            raise AgcBlockedError("UNKNOWN_SOURCE_ROOT", source_root=src)
        required = doc.get("required", True)
        if not isinstance(required, bool):
            raise AgcBlockedError("INVALID_PROFILE", detail=f"policy_docs[{doc_id_clean}].required must be a boolean.")
        target = _resolve_safe_path(roots[src], rel_path.strip())
        exists = _path_is_file(target, doc_id=doc_id_clean, source_root=src, rel_path=rel_path.strip())
        if not exists and required:
            raise AgcBlockedError("MISSING_REQUIRED_POLICY_DOC", doc_id=doc_id_clean, source_root=src, rel_path=rel_path.strip())
        docs.append({
            "id": doc_id_clean,
            "label": label.strip(),
            "source_root": src,
            "rel_path": rel_path.strip(),
            "required": required,
            "exists": exists,
            "path": str(target) if exists else None,
            "sha256": _sha256(target) if exists else None,
        })
    return docs


def _validate_profile_routes(
    raw_routes: Any,
    workflows: dict[str, dict[str, Any]],
    has_classification: bool,
) -> list[dict[str, Any]]:
    if not isinstance(raw_routes, list) or not raw_routes:
        raise AgcBlockedError("INVALID_PROFILE", detail="Workflow-mode profile requires a non-empty 'routes' list.")
    cleaned: list[dict[str, Any]] = []
    for idx, r in enumerate(raw_routes):
        if not isinstance(r, dict):
            raise AgcBlockedError("INVALID_PROFILE", detail=f"routes[{idx}] must be an object.")
        when = r.get("when")
        if not isinstance(when, dict) or not when:
            raise AgcBlockedError("INVALID_PROFILE", detail=f"routes[{idx}].when must be a non-empty object.")
        is_default = when.get("default", False)
        if not isinstance(is_default, bool):
            raise AgcBlockedError("INVALID_PROFILE", detail=f"routes[{idx}].when.default must be a boolean.")
        class_in: list[str] = []
        domain_in: list[str] = []
        if "class_in" in when:
            if not has_classification:
                raise AgcBlockedError("INVALID_PROFILE", detail=f"routes[{idx}].when.class_in requires profile 'classification'.")
            try:
                class_in = _validate_str_list(when["class_in"], f"routes[{idx}].when.class_in", non_empty=True)
            except ValueError as exc:
                raise AgcBlockedError("INVALID_PROFILE", detail=str(exc)) from exc
        if "domain_in" in when:
            try:
                domain_in = _validate_str_list(when["domain_in"], f"routes[{idx}].when.domain_in", non_empty=True, lowercase=True)
            except ValueError as exc:
                raise AgcBlockedError("INVALID_PROFILE", detail=str(exc)) from exc
        if not is_default and not class_in and not domain_in:
            raise AgcBlockedError("INVALID_PROFILE", detail=f"routes[{idx}].when requires default:true, class_in, or domain_in.")
        try:
            wf_names = _validate_str_list(r.get("workflows"), f"routes[{idx}].workflows", non_empty=True)
            req_skills = _validate_str_list(r.get("required_skills", []), f"routes[{idx}].required_skills")
            opt_skills = _validate_str_list(r.get("optional_skills", []), f"routes[{idx}].optional_skills")
        except ValueError as exc:
            raise AgcBlockedError("INVALID_PROFILE", detail=str(exc)) from exc
        for wf_name in wf_names:
            if wf_name not in workflows:
                raise AgcBlockedError("MISSING_REQUIRED_WORKFLOW", missing=wf_name)
        cleaned.append({
            "id": str(r.get("id") or f"route-{idx}"),
            "default": is_default,
            "class_in": class_in,
            "domain_in": domain_in,
            "workflows": wf_names,
            "required_skills": req_skills,
            "optional_skills": opt_skills,
        })
    return cleaned


def _parse_profile(
    prof_path: Path,
    workflows: dict[str, dict[str, Any]],
    roots: dict[str, Path],
) -> dict[str, Any]:
    try:
        raw_bytes = _read_bytes_safe(prof_path)
        raw = json.loads(raw_bytes.decode("utf-8"))
    except AgcBlockedError as exc:
        if exc.reason in {"PERMISSION_DENIED", "IO_ERROR"}:
            raise
        raise AgcBlockedError("INVALID_PROFILE", detail=str(exc)) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AgcBlockedError("INVALID_PROFILE", detail=str(exc)) from exc
    if not isinstance(raw, dict):
        raise AgcBlockedError("INVALID_PROFILE", detail="Profile must be a JSON object.")
    if raw.get("schema") != PROFILE_SCHEMA:
        raise AgcBlockedError("INVALID_PROFILE", detail=f"Unsupported or missing profile schema (expected {PROFILE_SCHEMA}).")
    pid = raw.get("profile_id")
    if not isinstance(pid, str) or not pid.strip():
        raise AgcBlockedError("INVALID_PROFILE", detail="Field 'profile_id' must be a non-empty string.")
    fail_closed = raw.get("fail_closed")
    if fail_closed is not None and not isinstance(fail_closed, bool):
        raise AgcBlockedError("INVALID_PROFILE", detail="Field 'fail_closed' must be a boolean when provided.")
    if fail_closed is False:
        raise AgcBlockedError("INVALID_PROFILE", detail="Disabling fail-closed governance enforcement is not supported.")
    mode = raw.get("mode")
    if not isinstance(mode, str) or mode not in {"workflow", "skills_only"}:
        raise AgcBlockedError("INVALID_PROFILE", detail="Field 'mode' must be 'workflow' or 'skills_only'.")

    classification: dict[str, Any] | None = None
    if raw.get("classification") is not None:
        cls = raw.get("classification")
        if not isinstance(cls, dict) or not isinstance(cls.get("field"), str) or not cls["field"].strip():
            raise AgcBlockedError("INVALID_PROFILE", detail="Profile 'classification.field' must be a non-empty string.")
        try:
            allowed = _validate_str_list(cls.get("allowed_values"), "classification.allowed_values", non_empty=True)
        except ValueError as exc:
            raise AgcBlockedError("INVALID_PROFILE", detail=str(exc)) from exc
        classification = {"field": cls["field"].strip(), "allowed_values": allowed}

    routes: list[dict[str, Any]] = []
    if mode == "workflow":
        routes = _validate_profile_routes(raw.get("routes"), workflows, classification is not None)
    policy_docs = _validate_policy_docs(raw.get("policy_docs"), roots)
    return {
        "profile_id": pid.strip(),
        "profile_path": str(_resolve_path_os(prof_path)),
        "profile_sha256": hashlib.sha256(raw_bytes).hexdigest(),
        "mode": mode,
        "classification": classification,
        "routes": routes,
        "policy_docs": policy_docs,
    }


def load_governance_bundle(
    lib_dir: Path,
    roots: dict[str, Path],
    profile_path: Path | None = None,
) -> dict[str, Any]:
    """Load catalog resources plus active user governance profile policy with strict fail-closed guards."""
    lock_skills = load_lockfile(lib_dir)
    cat, cat_schema = _read_catalog_doc(lib_dir)
    raw_workflows = cat.get("workflows") if cat.get("workflows") is not None else []
    workflows = _load_catalog_workflows(raw_workflows, roots, catalog_schema=cat_schema)
    skills = _load_catalog_skills(cat, roots, lock_skills, catalog_schema=cat_schema)

    active_prof_path: Path | None = None
    if profile_path is not None:
        if not _path_is_file(profile_path):
            raise AgcBlockedError("MISSING_PROFILE", profile_path=str(profile_path))
        active_prof_path = profile_path
    else:
        raw_default_prof = lib_dir / "profile.json"
        if _path_exists(raw_default_prof, follow_symlinks=False):
            default_prof = _resolve_safe_path(lib_dir, "profile.json")
            if not _path_is_file(default_prof):
                raise AgcBlockedError("INVALID_PROFILE", detail=f"{default_prof} is not a regular file.")
            active_prof_path = default_prof

    if cat_schema == "agc-catalog/v1":
        if active_prof_path is not None:
            raise AgcBlockedError(
                "CATALOG_PROFILE_SCHEMA_MISMATCH",
                detail="agc-catalog/v1 cannot be combined with profile.json/--profile; upgrade catalog to agc-catalog/v2.",
            )
        return {
            "catalog_schema": "agc-catalog/v1",
            "governance_mode": "legacy_v1",
            "profile_id": None,
            "profile_path": None,
            "profile_sha256": None,
            "classification": {"field": "work_class", "allowed_values": sorted(WORK_CLASSES)},
            "routes": [],
            "policy_docs": [],
            "workflows": workflows,
            "skills": skills,
        }

    # agc-catalog/v2
    if active_prof_path is None:
        if cat.get("mode") == "skills_only":
            return {
                "catalog_schema": "agc-catalog/v2",
                "governance_mode": "skills_only",
                "profile_id": "catalog-skills-only",
                "profile_path": None,
                "profile_sha256": None,
                "classification": None,
                "routes": [],
                "policy_docs": [],
                "workflows": workflows,
                "skills": skills,
            }
        raise AgcBlockedError(
            "MISSING_PROFILE",
            detail="agc-catalog/v2 requires profile.json, --profile, or explicit catalog mode='skills_only'.",
        )

    prof = _parse_profile(active_prof_path, workflows, roots)
    return {
        "catalog_schema": "agc-catalog/v2",
        "governance_mode": prof["mode"],
        "profile_id": prof["profile_id"],
        "profile_path": prof["profile_path"],
        "profile_sha256": prof["profile_sha256"],
        "classification": prof["classification"],
        "routes": prof["routes"],
        "policy_docs": prof["policy_docs"],
        "workflows": workflows,
        "skills": skills,
    }


def _asset_ref(item: dict[str, Any]) -> dict[str, str]:
    ref = {k: item[k] for k in ("name", "version", "source_root", "rel_path", "path", "sha256")}
    if "package_sha256" in item:
        ref["package_sha256"] = item["package_sha256"]
    return ref


def _skill_meta(item: dict[str, Any], harness: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        k: item[k]
        for k in (
            "name",
            "version",
            "ownership",
            "integrity_ok",
            "description",
            "domains",
            "tags",
            "requires",
            "compatible_harnesses",
            "source_root",
            "rel_path",
            "path",
            "package_sha256",
        )
    }
    if harness:
        compat = {h.lower() for h in item["compatible_harnesses"]}
        out["harness_compatibility"] = "undeclared" if not compat else ("compatible" if harness.lower() in compat else "incompatible")
    return out


def _skill_matches(sk: dict[str, Any], dom_q: str | None, har_q: str | None, text_q: str | None) -> dict[str, Any] | None:
    if dom_q and dom_q not in {d.lower() for d in sk["domains"] + sk["tags"]}:
        return None
    meta = _skill_meta(sk, har_q)
    if har_q and meta.get("harness_compatibility") == "incompatible":
        return None
    if text_q:
        hay = " ".join([sk["name"], sk["description"], *sk["domains"], *sk["tags"]]).lower()
        if text_q not in hay:
            return None
    return meta


def discover_skills(
    lib_dir: Path,
    roots: dict[str, Path],
    domain: str | None = None,
    harness: str | None = None,
    query: str | None = None,
) -> dict[str, Any]:
    """Return compact metadata for open-ended professional skills (never SKILL.md bodies)."""
    _, skills = load_catalog(lib_dir, roots)
    pro_skills = [sk for sk in skills.values() if sk["kind"] != "integration-skill"]
    norm = lambda s: s.strip().lower() if isinstance(s, str) and s.strip() else None
    dom_q, har_q, text_q = norm(domain), norm(harness), norm(query)
    matched = [m for sk in sorted(pro_skills, key=lambda x: x["name"]) if (m := _skill_matches(sk, dom_q, har_q, text_q))]
    return {
        "status": "DISCOVERED",
        "is_authorization_or_pass": False,
        "note": ADVISORY_NOTE,
        "total_available": len(pro_skills),
        "skills": matched,
    }


def _validate_opt_str(raw: dict[str, Any], key: str) -> str | None:
    val = raw.get(key)
    if val is None:
        return None
    if not isinstance(val, str) or not val.strip():
        raise ValueError(f"Field '{key}' must be a non-empty string when provided.")
    return val.strip()


def _validate_str_list(val: Any, field: str, non_empty: bool = False, lowercase: bool = False) -> list[str]:
    if not isinstance(val, list) or (non_empty and not val):
        raise ValueError(f"Field '{field}' must be a{' non-empty' if non_empty else ''} list of strings.")
    out: list[str] = []
    for item in val:
        if not isinstance(item, str) or not item.strip() or (lowercase and item != item.strip().lower()):
            raise ValueError(f"Invalid item in '{field}'.")
        out.append(item.strip())
    return list(dict.fromkeys(out))


def _validate_task(raw: Any, bundle: dict[str, Any] | None = None) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("Task input must be a JSON object.")
    tid = raw.get("task_id")
    if not isinstance(tid, str) or not tid.strip():
        raise ValueError("Field 'task_id' must be a non-empty string.")
    sel = [] if raw.get("selected_skills") is None else raw.get("selected_skills")
    opt = [] if raw.get("optional_skills") is None else raw.get("optional_skills")
    mode = bundle["governance_mode"] if bundle else "legacy_v1"

    if mode == "legacy_v1":
        wc = raw.get("work_class")
        if not isinstance(wc, str) or wc not in WORK_CLASSES:
            raise ValueError(f"Field 'work_class' must be one of {sorted(WORK_CLASSES)}.")
        return {
            "task_id": tid.strip(),
            "work_class": wc,
            "classification_field": "work_class",
            "classification_value": wc,
            "domains": _validate_str_list(raw.get("domains"), "domains", non_empty=True, lowercase=True),
            "selected_skills": _validate_str_list(sel, "selected_skills"),
            "optional_skills": _validate_str_list(opt, "optional_skills"),
            "harness": _validate_opt_str(raw, "harness"),
            "workspace": _validate_opt_str(raw, "workspace"),
        }

    dom_raw = [] if raw.get("domains") is None else raw.get("domains")
    domains = _validate_str_list(dom_raw, "domains", non_empty=False, lowercase=True)
    cls_field: str | None = None
    cls_val: str | None = None
    cls_cfg = bundle.get("classification") if bundle else None
    if mode == "workflow" and cls_cfg is not None:
        cls_field = str(cls_cfg["field"])
        allowed = list(cls_cfg["allowed_values"])
        raw_val = raw.get(cls_field)
        if not isinstance(raw_val, str) or raw_val not in allowed:
            raise ValueError(f"Field '{cls_field}' must be one of {allowed}.")
        cls_val = raw_val

    return {
        "task_id": tid.strip(),
        "work_class": cls_val if cls_field == "work_class" else None,
        "classification_field": cls_field,
        "classification_value": cls_val,
        "domains": domains,
        "selected_skills": _validate_str_list(sel, "selected_skills"),
        "optional_skills": _validate_str_list(opt, "optional_skills"),
        "harness": _validate_opt_str(raw, "harness"),
        "workspace": _validate_opt_str(raw, "workspace"),
    }


def _expand_skill_deps(roots: list[str], skills: dict[str, dict[str, Any]], missing_reason: str) -> list[str]:
    ordered: list[str] = []
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(name: str, is_root: bool) -> None:
        if name in visited:
            return
        if name in visiting:
            raise AgcBlockedError("CIRCULAR_SKILL_DEPENDENCY", skill=name)
        if name not in skills:
            raise AgcBlockedError(missing_reason if is_root else "MISSING_SKILL_DEPENDENCY", missing=[name])
        visiting.add(name)
        for dep in skills[name]["requires"]:
            visit(dep, False)
        visiting.remove(name)
        visited.add(name)
        ordered.append(name)

    for root_name in sorted(dict.fromkeys(roots)):
        visit(root_name, True)
    return ordered


_HARNESS_ALIASES: dict[str, str] = {
    "antigravity": "agy",
    "agy": "agy",
    "codex": "codex",
    "omp": "omp",
    "claude": "claude",
    "claude-code": "claude",
    "claude_code": "claude",
}


def normalize_harness(harness: str | None) -> str | None:
    if harness is None or not str(harness).strip():
        return None
    low = str(harness).strip().lower()
    return _HARNESS_ALIASES.get(low, low)


def _check_harness_compat(skill_names: list[str], skills: dict[str, dict[str, Any]], harness: str | None) -> None:
    norm = normalize_harness(harness)
    if not norm:
        return
    for name in skill_names:
        compat = {h.lower() for h in skills[name]["compatible_harnesses"]}
        if compat and norm not in compat:
            raise AgcBlockedError("INCOMPATIBLE_HARNESS", skill=name, harness=norm, compatible_harnesses=skills[name]["compatible_harnesses"])


def _match_workflows(workflows: dict[str, dict[str, Any]], wc: str, doms: list[str]) -> tuple[dict[str, dict[str, Any]], bool]:
    matched: dict[str, dict[str, Any]] = {}
    fallback_used = False
    if wc in {"development", "mixed"}:
        dev_wf = workflows.get("development-workflow")
        if not dev_wf or wc not in dev_wf["work_classes"]:
            raise AgcBlockedError("MISSING_REQUIRED_WORKFLOW", missing="development-workflow")
        matched["development-workflow"] = dev_wf
    for wf in workflows.values():
        if wf["kind"] == "domain-workflow" and wc in wf["work_classes"] and set(doms) & set(wf["domains"]):
            matched[wf["name"]] = wf
    if wc == "non-development" and not matched:
        default_wf = workflows.get("default-workflow")
        if not default_wf or "non-development" not in default_wf["work_classes"]:
            raise AgcBlockedError("MISSING_REQUIRED_WORKFLOW", missing="default-workflow")
        matched["default-workflow"] = default_wf
        fallback_used = True
    return matched, fallback_used


def _match_profile_routes(
    bundle: dict[str, Any], task: dict[str, Any]
) -> tuple[dict[str, dict[str, Any]], list[str], list[str], bool]:
    workflows = bundle["workflows"]
    routes = bundle["routes"]
    dom_set = set(task["domains"])
    cls_val = task.get("classification_value")

    non_default = [r for r in routes if not r["default"]]
    matched_routes = [
        r for r in non_default
        if (not r["class_in"] or cls_val in r["class_in"])
        and (not r["domain_in"] or bool(dom_set & set(r["domain_in"])))
    ]
    fallback_used = False
    if not matched_routes:
        matched_routes = [r for r in routes if r["default"]]
        if not matched_routes:
            raise AgcBlockedError(
                "NO_MATCHING_ROUTE",
                profile_id=bundle.get("profile_id"),
                classification_value=cls_val,
                domains=task["domains"],
            )
        fallback_used = True

    matched_wf: dict[str, dict[str, Any]] = {}
    route_req: list[str] = []
    route_opt: list[str] = []
    for r in matched_routes:
        for wf_name in r["workflows"]:
            if wf_name not in workflows:
                raise AgcBlockedError("MISSING_REQUIRED_WORKFLOW", missing=wf_name)
            matched_wf[wf_name] = workflows[wf_name]
        route_req.extend(r["required_skills"])
        route_opt.extend(r["optional_skills"])
    return matched_wf, route_req, route_opt, fallback_used


def _compute_resolution(
    workflows: dict[str, dict[str, Any]],
    skills: dict[str, dict[str, Any]],
    task: dict[str, Any],
    enforce_managed_integrity: bool = True,
    bundle: dict[str, Any] | None = None,
) -> dict[str, Any]:
    mode = bundle["governance_mode"] if bundle else "legacy_v1"
    if mode == "legacy_v1":
        matched, fallback_used = _match_workflows(workflows, task["work_class"], task["domains"])
        req_roots = [sk for wf in matched.values() for sk in wf["required_skills"]]
        opt_roots = [sk for wf in matched.values() for sk in wf["optional_skills"]]
    elif mode == "skills_only":
        matched, fallback_used = {}, False
        req_roots = []
        opt_roots = list(task.get("optional_skills", []))
    else:
        assert bundle is not None
        matched, route_req, route_opt, fallback_used = _match_profile_routes(bundle, task)
        req_roots = [sk for wf in matched.values() for sk in wf["required_skills"]] + route_req
        opt_roots = [sk for wf in matched.values() for sk in wf["optional_skills"]] + route_opt + list(task.get("optional_skills", []))

    req_names = sorted(_expand_skill_deps(req_roots, skills, "MISSING_REQUIRED_SKILL"))
    sel_all = _expand_skill_deps(task["selected_skills"], skills, "MISSING_SELECTED_SKILL")
    sel_names = sorted(s for s in sel_all if s not in set(req_names))
    _check_harness_compat(req_names + sel_names, skills, task.get("harness"))
    if enforce_managed_integrity:
        drifted_managed = [
            {
                "name": s,
                "expected_package_sha256": skills[s].get("expected_package_sha256"),
                "actual_package_sha256": skills[s].get("package_sha256"),
                "expected_sha256": skills[s].get("expected_sha256"),
                "actual_sha256": skills[s].get("sha256"),
            }
            for s in req_names + sel_names
            if skills[s].get("ownership") == "managed" and not skills[s].get("integrity_ok", True)
        ]
        if drifted_managed:
            raise AgcBlockedError("MANAGED_SKILL_DRIFTED", skills=drifted_managed)

    opt_names = sorted(set(opt_roots) - set(req_names))
    pro_count = sum(1 for sk in skills.values() if sk["kind"] != "integration-skill")
    return {
        "fallback_used": fallback_used,
        "workflows": [_asset_ref(matched[k]) for k in sorted(matched)],
        "required_skills": [_asset_ref(skills[k]) for k in req_names],
        "selected_skills": [_asset_ref(skills[k]) for k in sel_names],
        "optional_skills": [_skill_meta(skills[k], task.get("harness")) for k in opt_names if k in skills],
        "unresolved_optional_skills": [k for k in opt_names if k not in skills],
        "available_skills_count": pro_count,
    }


def _policy_doc_refs(bundle: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "id": d["id"],
            "label": d["label"],
            "source_root": d["source_root"],
            "rel_path": d["rel_path"],
            "required": d["required"],
            "exists": d["exists"],
            "path": d["path"],
            "sha256": d["sha256"],
        }
        for d in bundle.get("policy_docs", [])
    ]


def _governance_meta_fields(bundle: dict[str, Any], task: dict[str, Any]) -> dict[str, Any]:
    return {
        "catalog_schema": bundle["catalog_schema"],
        "governance_mode": bundle["governance_mode"],
        "profile_id": bundle["profile_id"],
        "profile_sha256": bundle["profile_sha256"],
        "classification_field": task.get("classification_field"),
        "classification_value": task.get("classification_value"),
        "policy_docs": _policy_doc_refs(bundle),
    }


def _task_meta_payload(task: dict[str, Any], bundle: dict[str, Any]) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "task_id": task["task_id"],
        "domains": task["domains"],
        **({"work_class": task["work_class"]} if task.get("work_class") is not None else {}),
        **({"harness": task["harness"]} if task.get("harness") else {}),
        **({"workspace": task["workspace"]} if task["workspace"] else {}),
    }
    if bundle["governance_mode"] != "legacy_v1" or bundle.get("catalog_schema") != "agc-catalog/v1":
        meta.update(_governance_meta_fields(bundle, task))
    return meta


def resolve_task(
    lib_dir: Path,
    roots: dict[str, Path],
    raw_json: str,
    save_path: Path | None = None,
    profile_path: Path | None = None,
) -> tuple[int, dict[str, Any]]:
    """Resolve governance workflows and skills for a validated task description."""
    try:
        raw_obj = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        return 2, {"status": "ERROR", "reason": "INVALID_TASK_INPUT", "is_authorization_or_pass": False, "detail": str(exc)}

    bundle = load_governance_bundle(lib_dir, roots, profile_path=profile_path)
    try:
        task = _validate_task(raw_obj, bundle=bundle)
    except ValueError as exc:
        return 2, {"status": "ERROR", "reason": "INVALID_TASK_INPUT", "is_authorization_or_pass": False, "detail": str(exc)}

    computed = _compute_resolution(bundle["workflows"], bundle["skills"], task, bundle=bundle)
    base_meta = _task_meta_payload(task, bundle)
    res: dict[str, Any] = {
        "status": "RESOLVED",
        **base_meta,
        **_governance_meta_fields(bundle, task),
        "fallback_used": computed["fallback_used"],
        "is_authorization_or_pass": False,
        "note": ADVISORY_NOTE,
        **{k: computed[k] for k in ("workflows", "required_skills", "selected_skills", "optional_skills", "unresolved_optional_skills", "available_skills_count")},
    }
    if save_path:
        snap = {
            "schema": STATE_SCHEMA,
            **base_meta,
            **{k: computed[k] for k in ("workflows", "required_skills", "selected_skills")},
            "saved_utc": datetime.now(timezone.utc).isoformat(),
            "note": ADVISORY_NOTE,
        }
        try:
            save_path.parent.mkdir(parents=True, exist_ok=True)
            save_path.write_text(json.dumps(snap, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            _raise_os_error(save_path, exc)
    return 0, res


def _verify_saved_ref(roots: dict[str, Path], ref: Any) -> tuple[dict[str, str], bool, dict[str, str] | None]:
    if not isinstance(ref, dict) or not all(isinstance(ref.get(k), str) and ref[k] for k in ("name", "source_root", "rel_path", "sha256")):
        raise AgcBlockedError("CORRUPT_STATE_FILE", detail="Malformed asset reference.")
    src = ref["source_root"]
    if src not in roots:
        raise AgcBlockedError("UNKNOWN_SOURCE_ROOT", source_root=src)
    target = _resolve_safe_path(roots[src], ref["rel_path"])
    if not _path_is_file(target, source_root=src, rel_path=ref["rel_path"]):
        raise AgcBlockedError("MISSING_REFERENCED_ASSET", rel_path=ref["rel_path"])
    canonical_path = str(target)
    rebound = ref.get("path") != canonical_path
    clean_ref: dict[str, str] = {
        "name": ref["name"],
        "version": str(ref.get("version") or "unpinned"),
        "source_root": src,
        "rel_path": ref["rel_path"],
        "path": canonical_path,
        "sha256": ref["sha256"],
    }
    cur_sha = _sha256(target)
    drift_fields: dict[str, str] = {}
    if cur_sha != ref["sha256"]:
        drift_fields = {"expected": ref["sha256"], "actual": cur_sha}

    saved_pkg_sha = ref.get("package_sha256")
    if isinstance(saved_pkg_sha, str) and saved_pkg_sha.strip():
        clean_ref["package_sha256"] = saved_pkg_sha
        limit = _resolve_path_os(roots[src], source_root=src) if src != "library" else _resolve_path_os(target.parent)
        cur_pkg_sha, _ = compute_package_hash(target.parent, limit_root=limit)
        if cur_pkg_sha != saved_pkg_sha:
            drift_fields["expected_package_sha256"] = saved_pkg_sha
            drift_fields["actual_package_sha256"] = cur_pkg_sha

    drift = {"name": ref["name"], "source_root": src, "rel_path": ref["rel_path"], **drift_fields} if drift_fields else None
    return clean_ref, rebound, drift


def _verify_ref_list(roots: dict[str, Path], raw_refs: Any) -> tuple[list[dict[str, str]], int, list[dict[str, str]]]:
    if not isinstance(raw_refs, list):
        raise AgcBlockedError("CORRUPT_STATE_FILE", detail="Asset reference field must be a list.")
    seen: set[str] = set()
    cleaned, rebound_total, drifted = [], 0, []
    for ref in raw_refs:
        clean_ref, rebound, drift = _verify_saved_ref(roots, ref)
        if clean_ref["name"] in seen:
            raise AgcBlockedError("DUPLICATE_STATE_REFERENCE", name=clean_ref["name"])
        seen.add(clean_ref["name"])
        cleaned.append(clean_ref)
        rebound_total += int(rebound)
        if drift:
            drifted.append(drift)
    return cleaned, rebound_total, drifted


def _compare_catalog_state(
    clean_state: dict[str, Any],
    workflows: dict[str, dict[str, Any]],
    skills: dict[str, dict[str, Any]],
    computed: dict[str, Any],
) -> dict[str, Any]:
    names = lambda items: {x["name"] for x in items}
    path_drifted, version_drifted = [], []
    for saved_list, cat_map in ((clean_state["workflows"], workflows), (clean_state["required_skills"] + clean_state["selected_skills"], skills)):
        for ref in saved_list:
            cur = cat_map.get(ref["name"])
            if not cur:
                continue
            if cur["source_root"] != ref["source_root"] or cur["rel_path"] != ref["rel_path"]:
                path_drifted.append({"name": ref["name"], "saved_ref": f"{ref['source_root']}:{ref['rel_path']}", "catalog_ref": f"{cur['source_root']}:{cur['rel_path']}"})
            if cur["version"] != ref["version"]:
                version_drifted.append({"name": ref["name"], "saved_version": ref["version"], "catalog_version": cur["version"]})
    return {
        "missing_workflows": sorted(names(computed["workflows"]) - names(clean_state["workflows"])),
        "extra_workflows": sorted(names(clean_state["workflows"]) - names(computed["workflows"])),
        "missing_required_skills": sorted(names(computed["required_skills"]) - names(clean_state["required_skills"])),
        "extra_required_skills": sorted(names(clean_state["required_skills"]) - names(computed["required_skills"])),
        "missing_selected_skills": sorted(names(computed["selected_skills"]) - names(clean_state["selected_skills"])),
        "extra_selected_skills": sorted(names(clean_state["selected_skills"]) - names(computed["selected_skills"])),
        "path_drifted": path_drifted,
        "version_drifted": version_drifted,
    }


def _parse_saved_state(state_path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        raw = json.loads(_read_text_safe(state_path))
        if not isinstance(raw, dict) or raw.get("schema") != STATE_SCHEMA:
            raise ValueError(f"Unsupported or missing state schema (expected {STATE_SCHEMA}).")
        gov_mode = str(raw.get("governance_mode") or "legacy_v1")
        raw_wf = raw.get("workflows")
        raw_req = raw.get("required_skills")
        raw_sel = raw.get("selected_skills", [])
        if (
            not isinstance(raw_wf, list)
            or (gov_mode != "skills_only" and not raw_wf)
            or not isinstance(raw_req, list)
            or not isinstance(raw_sel, list)
            or any(not isinstance(s, dict) for s in raw_sel)
        ):
            raise ValueError("Invalid workflow or skill reference lists.")
        tid = raw.get("task_id")
        if not isinstance(tid, str) or not tid.strip():
            raise ValueError("Field 'task_id' must be a non-empty string.")
        dom_raw = [] if raw.get("domains") is None else raw.get("domains")
        task_raw: dict[str, Any] = {
            "task_id": tid.strip(),
            "work_class": raw.get("work_class"),
            "domains": _validate_str_list(dom_raw, "domains", lowercase=True),
            "harness": _validate_opt_str(raw, "harness"),
            "workspace": _validate_opt_str(raw, "workspace"),
            "selected_skills": [str(s.get("name", "")) for s in raw_sel],
        }
        cls_field = raw.get("classification_field")
        if isinstance(cls_field, str) and cls_field.strip():
            task_raw[cls_field.strip()] = raw.get("classification_value")
        return raw, task_raw
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        raise AgcBlockedError("CORRUPT_STATE_FILE", detail=str(exc)) from exc


def _verify_saved_policy_docs(roots: dict[str, Path], raw_docs: Any) -> tuple[list[dict[str, Any]], int]:
    """Revalidate saved policy_docs entries against trusted source roots without trusting saved paths."""
    if raw_docs is None:
        return [], 0
    if not isinstance(raw_docs, list):
        raise AgcBlockedError("CORRUPT_STATE_FILE", detail="Field 'policy_docs' in state must be a list.")
    seen_ids: set[str] = set()
    cleaned: list[dict[str, Any]] = []
    rebound_total = 0
    for doc in raw_docs:
        if not isinstance(doc, dict) or not all(
            isinstance(doc.get(k), str) and doc[k].strip() for k in ("id", "source_root", "rel_path")
        ):
            raise AgcBlockedError("CORRUPT_STATE_FILE", detail="Malformed policy_docs entry in state.")
        doc_id = doc["id"].strip()
        if doc_id in seen_ids:
            raise AgcBlockedError("CORRUPT_STATE_FILE", detail=f"Duplicate policy_docs id in state: {doc_id}")
        seen_ids.add(doc_id)
        src = doc["source_root"].strip()
        if src not in roots:
            raise AgcBlockedError("UNKNOWN_SOURCE_ROOT", source_root=src)
        rel_path = doc["rel_path"].strip()
        target = _resolve_safe_path(roots[src], rel_path)
        exists = _path_is_file(target, doc_id=doc_id, source_root=src, rel_path=rel_path)
        canonical_path = str(target) if exists else None
        saved_path = doc.get("path")
        if saved_path is not None and saved_path != canonical_path:
            rebound_total += 1
        raw_label = doc.get("label")
        label = raw_label.strip() if isinstance(raw_label, str) and raw_label.strip() else doc_id
        required = doc.get("required") if isinstance(doc.get("required"), bool) else True
        sha = doc.get("sha256") if isinstance(doc.get("sha256"), str) else None
        cleaned.append({
            "id": doc_id,
            "label": label,
            "source_root": src,
            "rel_path": rel_path,
            "required": required,
            "exists": exists,
            "path": canonical_path,
            "sha256": sha,
        })
    return cleaned, rebound_total


def _build_clean_state(
    raw: dict[str, Any],
    task_raw: dict[str, Any],
    roots: dict[str, Path],
) -> tuple[dict[str, Any], int, list[dict[str, str]]]:
    wf_refs, rb1, dr1 = _verify_ref_list(roots, raw["workflows"])
    req_refs, rb2, dr2 = _verify_ref_list(roots, raw["required_skills"])
    sel_refs, rb3, dr3 = _verify_ref_list(roots, raw.get("selected_skills", []))
    gov_mode = str(raw.get("governance_mode") or "legacy_v1")
    has_profile_meta = gov_mode != "legacy_v1" or "catalog_schema" in raw or "profile_id" in raw
    doc_refs, rb4 = _verify_saved_policy_docs(roots, raw.get("policy_docs")) if has_profile_meta else ([], 0)
    clean_state: dict[str, Any] = {
        "schema": STATE_SCHEMA,
        "task_id": task_raw["task_id"],
        **({"work_class": task_raw["work_class"]} if task_raw.get("work_class") is not None else {}),
        "domains": task_raw["domains"],
        **({"harness": task_raw["harness"]} if task_raw.get("harness") else {}),
        **({"workspace": task_raw["workspace"]} if task_raw.get("workspace") else {}),
        **(
            {
                "catalog_schema": str(raw.get("catalog_schema") or "agc-catalog/v1"),
                "governance_mode": gov_mode,
                "profile_id": raw.get("profile_id"),
                "profile_sha256": raw.get("profile_sha256"),
                "classification_field": raw.get("classification_field"),
                "classification_value": raw.get("classification_value"),
                "policy_docs": doc_refs,
            }
            if has_profile_meta
            else {}
        ),
        "workflows": wf_refs,
        "required_skills": req_refs,
        "selected_skills": sel_refs,
        **({"saved_utc": str(raw["saved_utc"])} if isinstance(raw.get("saved_utc"), str) else {}),
        "note": ADVISORY_NOTE,
    }
    return clean_state, rb1 + rb2 + rb3 + rb4, dr1 + dr2 + dr3


def _compare_profile_and_docs(
    raw: dict[str, Any], bundle: dict[str, Any]
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    saved_cat = str(raw.get("catalog_schema") or "agc-catalog/v1")
    saved_mode = str(raw.get("governance_mode") or "legacy_v1")
    saved_pid = raw.get("profile_id")
    saved_psha = raw.get("profile_sha256")
    profile_drift: dict[str, Any] = {}
    if saved_cat != bundle["catalog_schema"]:
        profile_drift["catalog_schema"] = {"saved": saved_cat, "current": bundle["catalog_schema"]}
    if saved_mode != bundle["governance_mode"]:
        profile_drift["governance_mode"] = {"saved": saved_mode, "current": bundle["governance_mode"]}
    if saved_pid != bundle["profile_id"]:
        profile_drift["profile_id"] = {"saved": saved_pid, "current": bundle["profile_id"]}
    if saved_psha != bundle["profile_sha256"]:
        profile_drift["profile_sha256"] = {"saved": saved_psha, "current": bundle["profile_sha256"]}

    raw_docs = raw.get("policy_docs") if isinstance(raw.get("policy_docs"), list) else []
    saved_map = {
        (str(d.get("id")), str(d.get("source_root")), str(d.get("rel_path"))): d.get("sha256")
        for d in raw_docs
        if isinstance(d, dict)
    }
    cur_map = {
        (d["id"], d["source_root"], d["rel_path"]): d.get("sha256")
        for d in bundle.get("policy_docs", [])
    }
    docs_drifted: list[dict[str, Any]] = []
    for key in sorted(set(saved_map) | set(cur_map)):
        if saved_map.get(key) != cur_map.get(key):
            docs_drifted.append({
                "id": key[0],
                "source_root": key[1],
                "rel_path": key[2],
                "saved_sha256": saved_map.get(key),
                "current_sha256": cur_map.get(key),
            })
    return (profile_drift or None), docs_drifted


def load_state(
    lib_dir: Path,
    roots: dict[str, Path],
    state_path: Path,
    expected_task_id: str | None = None,
    expected_workspace: str | None = None,
    profile_path: Path | None = None,
    expected_harness: str | None = None,
) -> tuple[int, dict[str, Any]]:
    """Load and validate an advisory snapshot against disk integrity AND current catalog/profile rules."""
    load_lockfile(lib_dir)
    if not _path_exists(state_path):
        return 1, {"status": "BLOCKED", "reason": "MISSING_STATE_FILE", "is_authorization_or_pass": False}
    bundle = load_governance_bundle(lib_dir, roots, profile_path=profile_path)
    raw, task_raw = _parse_saved_state(state_path)
    if expected_task_id and task_raw["task_id"] != expected_task_id.strip():
        return 1, {"status": "BLOCKED", "reason": "TASK_MISMATCH", "is_authorization_or_pass": False, "expected": expected_task_id.strip(), "actual": task_raw["task_id"]}
    if expected_workspace and task_raw["workspace"] != expected_workspace.strip():
        return 1, {"status": "BLOCKED", "reason": "WORKSPACE_MISMATCH", "is_authorization_or_pass": False, "expected": expected_workspace.strip(), "actual": task_raw["workspace"]}

    norm_expected_harness = normalize_harness(expected_harness)
    saved_harness_raw = task_raw.get("harness")
    saved_harness_norm = normalize_harness(saved_harness_raw)
    harness_meta = {
        "saved_harness": saved_harness_raw,
        "current_harness": norm_expected_harness,
        "harness_changed": bool(norm_expected_harness and saved_harness_norm != norm_expected_harness),
        "harness_compatibility_reverified": bool(norm_expected_harness),
    }

    clean_state, rebound, drifted = _build_clean_state(raw, task_raw, roots)
    saved_skill_names = list(dict.fromkeys(
        ref["name"]
        for ref in (clean_state["required_skills"] + clean_state["selected_skills"])
        if ref["name"] in bundle["skills"]
    ))
    if norm_expected_harness:
        _check_harness_compat(saved_skill_names, bundle["skills"], norm_expected_harness)

    profile_drift, docs_drifted = _compare_profile_and_docs(raw, bundle)
    if profile_drift or docs_drifted:
        return 3, {
            "status": "DRIFTED",
            "integrity_ok": not drifted,
            "governance_current": False,
            "drifted": drifted,
            **({"profile_drifted": profile_drift} if profile_drift else {}),
            **({"policy_docs_drifted": docs_drifted} if docs_drifted else {}),
            "untrusted_paths_rebound": rebound,
            "is_authorization_or_pass": False,
            "catalog_schema": bundle["catalog_schema"],
            "governance_mode": bundle["governance_mode"],
            "profile_id": bundle["profile_id"],
            **harness_meta,
            "note": ADVISORY_NOTE,
            "state": clean_state,
        }

    try:
        task = _validate_task(task_raw, bundle=bundle)
    except ValueError as exc:
        raise AgcBlockedError("CORRUPT_STATE_FILE", detail=str(exc)) from exc

    workflows, skills = bundle["workflows"], bundle["skills"]
    for wf_ref in clean_state["workflows"]:
        if wf_ref["name"] not in workflows:
            raise AgcBlockedError("UNAPPROVED_WORKFLOW_IN_STATE", name=wf_ref["name"])

    recomputed = _compute_resolution(workflows, skills, task, enforce_managed_integrity=False, bundle=bundle)
    if norm_expected_harness:
        recomp_skill_names = [
            ref["name"]
            for ref in (recomputed.get("required_skills", []) + recomputed.get("selected_skills", []))
            if ref["name"] in skills
        ]
        _check_harness_compat(
            list(dict.fromkeys([*saved_skill_names, *recomp_skill_names])),
            skills,
            norm_expected_harness,
        )

    seen_drifted = {d.get("name") for d in drifted if isinstance(d, dict)}
    for sk_key in ("required_skills", "selected_skills"):
        for sk_ref in recomputed.get(sk_key, []):
            sk_name = sk_ref["name"]
            sk_item = skills.get(sk_name)
            if sk_item and sk_item.get("ownership") == "managed" and not sk_item.get("integrity_ok", True):
                if sk_name not in seen_drifted:
                    seen_drifted.add(sk_name)
                    drifted.append({
                        "kind": "skill",
                        "name": sk_name,
                        "reason": "MANAGED_SKILL_DRIFTED",
                        "expected_package_sha256": sk_item.get("expected_package_sha256"),
                        "actual_package_sha256": sk_item.get("package_sha256"),
                    })
    diff = _compare_catalog_state(clean_state, workflows, skills, recomputed)
    stale = bool(drifted or any(diff.values()))
    return (3 if stale else 0), {
        "status": "DRIFTED" if stale else "LOADED",
        "integrity_ok": not drifted,
        "governance_current": not any(diff.values()),
        "drifted": drifted,
        **diff,
        "untrusted_paths_rebound": rebound,
        "is_authorization_or_pass": False,
        "catalog_schema": bundle["catalog_schema"],
        "governance_mode": bundle["governance_mode"],
        "profile_id": bundle["profile_id"],
        "classification_field": task.get("classification_field"),
        "classification_value": task.get("classification_value"),
        "policy_docs": _policy_doc_refs(bundle),
        "workflows": clean_state["workflows"],
        **harness_meta,
        "note": ADVISORY_NOTE,
        "state": clean_state,
    }


def _compact_asset_ref(ref: dict[str, Any]) -> dict[str, Any]:
    return {"name": ref["name"], "path": ref["path"]}


def _compact_policy_doc(doc: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": doc["id"],
        "required": doc["required"],
        "exists": doc["exists"],
        "path": doc["path"],
    }
    if doc.get("label") and doc["label"] != doc["id"]:
        out["label"] = doc["label"]
    return out


def _compact_optional_skill(item: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"name": item["name"], "path": item["path"]}
    for key in ("description", "domains", "tags", "requires"):
        if item.get(key):
            out[key] = item[key]
    compat = item.get("harness_compatibility")
    if compat and compat != "undeclared":
        out["harness_compatibility"] = compat
    if item.get("integrity_ok") is False:
        out["integrity_ok"] = False
    return out


def _compact_classification_fields(
    field: Any,
    value: Any,
    gov_mode: Any,
    work_class: Any,
) -> dict[str, Any]:
    if gov_mode == "legacy_v1" and field == "work_class" and work_class is not None:
        return {}
    out: dict[str, Any] = {}
    if field is not None:
        out["classification_field"] = field
    if value is not None:
        out["classification_value"] = value
    return out


def compact_resolve_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Return a minimal governance-preserving projection of a RESOLVED payload."""
    if payload.get("status") != "RESOLVED":
        return payload
    gov_mode = payload.get("governance_mode")
    work_class = payload.get("work_class")
    out: dict[str, Any] = {
        "status": "RESOLVED",
        "compact": True,
        "task_id": payload["task_id"],
        **({"work_class": work_class} if work_class is not None else {}),
        **_compact_classification_fields(
            payload.get("classification_field"),
            payload.get("classification_value"),
            gov_mode,
            work_class,
        ),
        **({"domains": payload["domains"]} if payload.get("domains") else {}),
        **({"harness": payload["harness"]} if payload.get("harness") else {}),
        **({"workspace": payload["workspace"]} if payload.get("workspace") else {}),
        "catalog_schema": payload.get("catalog_schema"),
        "governance_mode": gov_mode,
        **({"profile_id": payload["profile_id"]} if payload.get("profile_id") is not None else {}),
        **({"profile_sha256": payload["profile_sha256"]} if payload.get("profile_sha256") is not None else {}),
        "fallback_used": payload.get("fallback_used", False),
        "is_authorization_or_pass": False,
        "policy_docs": [_compact_policy_doc(d) for d in payload.get("policy_docs", [])],
        "workflows": [_compact_asset_ref(x) for x in payload.get("workflows", [])],
        "required_skills": [_compact_asset_ref(x) for x in payload.get("required_skills", [])],
        "selected_skills": [_compact_asset_ref(x) for x in payload.get("selected_skills", [])],
        "optional_skills": [_compact_optional_skill(x) for x in payload.get("optional_skills", [])],
        "available_skills_count": payload.get("available_skills_count", 0),
    }
    if payload.get("unresolved_optional_skills"):
        out["unresolved_optional_skills"] = payload["unresolved_optional_skills"]
    return out


_COMPACT_LOAD_DRIFT_KEYS = (
    "drifted",
    "profile_drifted",
    "policy_docs_drifted",
    "missing_workflows",
    "extra_workflows",
    "missing_required_skills",
    "extra_required_skills",
    "missing_selected_skills",
    "extra_selected_skills",
    "path_drifted",
    "version_drifted",
)


def compact_load_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Return a flattened, minimal governance-preserving projection of a LOADED or DRIFTED payload."""
    if payload.get("status") not in {"LOADED", "DRIFTED"}:
        return payload
    state = payload.get("state") if isinstance(payload.get("state"), dict) else {}
    gov_mode = payload.get("governance_mode")
    work_class = state.get("work_class")
    c_field = payload.get("classification_field") or state.get("classification_field")
    c_val = payload.get("classification_value") or state.get("classification_value")
    prof_sha = state.get("profile_sha256") if state.get("profile_sha256") is not None else payload.get("profile_sha256")
    saved_harness = payload.get("saved_harness") or state.get("harness")
    current_harness = payload.get("current_harness")

    out: dict[str, Any] = {
        "status": payload["status"],
        "compact": True,
        "task_id": state.get("task_id"),
        **({"work_class": work_class} if work_class is not None else {}),
        **_compact_classification_fields(c_field, c_val, gov_mode, work_class),
        **({"domains": state["domains"]} if state.get("domains") else {}),
        **({"workspace": state["workspace"]} if state.get("workspace") else {}),
        "catalog_schema": payload.get("catalog_schema"),
        "governance_mode": gov_mode,
        **({"profile_id": payload["profile_id"]} if payload.get("profile_id") is not None else {}),
        **({"profile_sha256": prof_sha} if prof_sha is not None else {}),
        "integrity_ok": payload["integrity_ok"],
        "governance_current": payload["governance_current"],
        "is_authorization_or_pass": False,
        **({"policy_docs": [_compact_policy_doc(d) for d in payload["policy_docs"]]} if "policy_docs" in payload else {}),
        "workflows": [_compact_asset_ref(x) for x in state.get("workflows", [])],
        "required_skills": [_compact_asset_ref(x) for x in state.get("required_skills", [])],
        "selected_skills": [_compact_asset_ref(x) for x in state.get("selected_skills", [])],
        **({"saved_harness": saved_harness} if saved_harness is not None else {}),
        **({"current_harness": current_harness} if current_harness is not None else {}),
    }
    if current_harness is not None or payload.get("harness_changed"):
        out["harness_changed"] = bool(payload.get("harness_changed"))
        out["harness_compatibility_reverified"] = bool(payload.get("harness_compatibility_reverified"))
    if payload.get("untrusted_paths_rebound"):
        out["untrusted_paths_rebound"] = True
    for key in _COMPACT_LOAD_DRIFT_KEYS:
        if payload.get(key):
            out[key] = payload[key]
    return out
