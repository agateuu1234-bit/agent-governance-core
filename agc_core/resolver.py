"""Deterministic governance catalog loading, skill discovery, resolution, and state recovery.

Frontmatter subset: parses `---`-fenced top-level `key: value`, single-line `[a, b]`
lists, and 2-space `- item` lists for structured list keys (`domains`, `tags`,
`requires`, `compatible_harnesses`, `work_classes`, `required_skills`,
`optional_skills`), plus indented folded/literal continuation (`>` / `|`) for scalar
keys such as `description`. Intentionally NOT a full YAML parser.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any

WORK_CLASSES = frozenset({"development", "non-development", "mixed"})
WF_KINDS = frozenset({"domain-workflow", "default-workflow"})
LOCKFILE_SCHEMA = "agc-skills-lock/v1"
LOCK_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$")
MAX_FRONTMATTER_BYTES = 256 * 1024
_FM_CHUNK_BYTES = 64 * 1024
_FM_CLOSE_RE = re.compile(rb"\r?\n[ \t]*---[ \t]*\r?\n")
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


class AgcBlockedError(Exception):
    """Fail-closed operational block with structured reason and exit code."""

    def __init__(self, reason: str, code: int = 1, **extra: Any) -> None:
        super().__init__(reason)
        self.reason = reason
        self.code = code
        self.extra = extra


def _read_text_safe(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise AgcBlockedError("IO_ERROR", detail=str(exc)) from exc
    except UnicodeDecodeError as exc:
        raise AgcBlockedError("INVALID_FRONTMATTER", rel_path=path.name, detail=str(exc)) from exc


def _read_bytes_safe(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as exc:
        raise AgcBlockedError("IO_ERROR", detail=str(exc)) from exc


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    try:
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
    except OSError as exc:
        raise AgcBlockedError("IO_ERROR", detail=str(exc)) from exc
    return h.hexdigest()


def _collect_package_files(
    current: Path,
    base: Path,
    limit: Path,
    seen_dirs: set[tuple[int, int]],
    entries: list[tuple[str, bytes, bytes]],
    *,
    normalize_crlf: bool = True,
) -> None:
    try:
        children = sorted(current.iterdir(), key=lambda p: p.name.encode("utf-8"))
    except OSError as exc:
        raise AgcBlockedError("IO_ERROR", detail=str(exc)) from exc

    for child in children:
        if child.is_symlink():
            if not child.exists():
                raise AgcBlockedError("UNSAFE_SYMLINK", rel_path=child.relative_to(base).as_posix(), detail="Broken symlink.")
            try:
                resolved = child.resolve()
            except (OSError, RuntimeError) as exc:
                raise AgcBlockedError("UNSAFE_SYMLINK", detail=str(exc)) from exc
            if ".git" in resolved.parts or not resolved.is_relative_to(limit):
                raise AgcBlockedError("UNSAFE_SYMLINK", rel_path=child.relative_to(base).as_posix(), detail="Symlink escapes allowed root.")
        else:
            resolved = child

        if resolved.is_dir():
            if child.name in PACKAGE_EXCLUDED_DIRS:
                continue
            st = os.stat(resolved)
            dir_id = (st.st_dev, st.st_ino)
            if dir_id in seen_dirs:
                raise AgcBlockedError("UNSAFE_SYMLINK", rel_path=child.relative_to(base).as_posix(), detail="Symlink cycle detected.")
            seen_dirs.add(dir_id)
            _collect_package_files(child, base, limit, seen_dirs, entries, normalize_crlf=normalize_crlf)
            seen_dirs.remove(dir_id)
        elif resolved.is_file():
            if child.name in PACKAGE_EXCLUDED_FILES:
                continue
            raw_data = _read_bytes_safe(resolved)
            data = raw_data.replace(b"\r\n", b"\n") if (normalize_crlf and b"\x00" not in raw_data) else raw_data
            mode_val = os.stat(resolved).st_mode & 0o777
            mode_bytes = (f"{mode_val:04o}" if not normalize_crlf else ("1" if (mode_val & 0o111) else "0")).encode("ascii")
            entries.append((child.relative_to(base).as_posix(), data, mode_bytes))


def compute_package_hash(skill_dir: Path, limit_root: Path | None = None) -> tuple[str, int]:
    """Compute deterministic vercel-labs/skills v2 computedHash over a skill directory."""
    try:
        base = skill_dir.resolve()
        limit = (limit_root or base).resolve()
        st = os.stat(base)
    except OSError as exc:
        raise AgcBlockedError("IO_ERROR", detail=str(exc)) from exc
    if not base.is_dir():
        raise AgcBlockedError("MISSING_CATALOG_ASSET", detail=f"Skill directory not found: {skill_dir}")

    entries: list[tuple[str, bytes, bytes]] = []
    _collect_package_files(base, base, limit, {(st.st_dev, st.st_ino)}, entries, normalize_crlf=True)
    entries.sort(key=lambda item: item[0].encode("utf-8"))

    digest = hashlib.sha256()
    for rel_posix, data, _ in entries:
        digest.update(rel_posix.encode("utf-8"))
        digest.update(b"\x00")
        digest.update(str(len(data)).encode("ascii"))
        digest.update(b"\x00")
        digest.update(data)
    return digest.hexdigest(), len(entries)


def compute_payload_digest(skill_dir: Path, limit_root: Path | None = None) -> str:
    """Compute strict raw-bytes + full 0o777 permission-mode digest over promoted package files."""
    try:
        base = skill_dir.resolve()
        limit = (limit_root or base).resolve()
        st = os.stat(base)
    except OSError as exc:
        raise AgcBlockedError("IO_ERROR", detail=str(exc)) from exc
    if not base.is_dir():
        raise AgcBlockedError("MISSING_CATALOG_ASSET", detail=f"Skill directory not found: {skill_dir}")

    entries: list[tuple[str, bytes, bytes]] = []
    _collect_package_files(base, base, limit, {(st.st_dev, st.st_ino)}, entries, normalize_crlf=False)
    entries.sort(key=lambda item: item[0].encode("utf-8"))

    digest = hashlib.sha256()
    for rel_posix, data, mode_bytes in entries:
        digest.update(rel_posix.encode("utf-8"))
        digest.update(b"\x00")
        digest.update(mode_bytes)
        digest.update(b"\x00")
        digest.update(str(len(data)).encode("ascii"))
        digest.update(b"\x00")
        digest.update(data)
    return digest.hexdigest()


def load_lockfile(lib_dir: Path) -> dict[str, dict[str, Any]]:
    """Load and strictly validate `<library>/skills-lock.json` if present."""
    lock_path = _resolve_safe_path(lib_dir, "skills-lock.json")
    if not lock_path.exists():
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


def _parse_frontmatter_lines(lines: list[str], rel_name: str) -> dict[str, Any]:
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
                    raise AgcBlockedError("UNSUPPORTED_FRONTMATTER", rel_path=rel_name, detail=f"Unsupported nested metadata syntax: {stripped}")
                meta[map_key][sk] = _strip_quotes(sv)
                continue
            raise AgcBlockedError("UNSUPPORTED_FRONTMATTER", rel_path=rel_name, detail=f"Unsupported indentation: {line.strip()}")
        list_key, block_key, map_key = _handle_fm_kv(meta, line, rel_name)
    raise AgcBlockedError("INVALID_FRONTMATTER", rel_path=rel_name, detail="Unclosed YAML frontmatter fence.")


def parse_frontmatter_bounded_with_bytes(
    path: Path, max_bytes: int = MAX_FRONTMATTER_BYTES
) -> tuple[dict[str, Any], bytes, bool]:
    """Parse YAML frontmatter stopping once closed (or at ``max_bytes``) and return raw bytes read."""
    buf = bytearray()
    eof = False
    try:
        with path.open("rb") as fh:
            while len(buf) < max_bytes:
                to_read = min(_FM_CHUNK_BYTES, max_bytes - len(buf))
                chunk = fh.read(to_read)
                if not chunk:
                    eof = True
                    break
                buf.extend(chunk)
                if len(chunk) < to_read:
                    eof = True
                    break
                first_nl = buf.find(b"\n")
                if first_nl != -1:
                    if buf[:first_nl].strip() != b"---":
                        break
                    if _FM_CLOSE_RE.search(buf, first_nl):
                        break
    except OSError as exc:
        raise AgcBlockedError("IO_ERROR", detail=str(exc)) from exc
    raw = bytes(buf)
    first_nl = raw.find(b"\n")
    first_line = raw if first_nl == -1 else raw[:first_nl]
    if first_line.strip() != b"---":
        return {}, raw, eof
    close_match = _FM_CLOSE_RE.search(raw, first_nl) if first_nl != -1 else None
    if close_match is None:
        raise AgcBlockedError("INVALID_FRONTMATTER", rel_path=path.name, detail="Unclosed YAML frontmatter fence.")
    fm_raw = raw[: close_match.end()]
    try:
        text = fm_raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AgcBlockedError(
            "INVALID_FRONTMATTER",
            rel_path=path.name,
            detail=f"Frontmatter in {path.name} is not valid UTF-8: {exc}.",
        ) from exc
    return _parse_frontmatter_lines(text.splitlines(), path.name), raw, eof


def parse_frontmatter_bounded(path: Path, max_bytes: int = MAX_FRONTMATTER_BYTES) -> dict[str, Any]:
    """Parse YAML frontmatter reading at most ``max_bytes`` from disk."""
    meta, _, _ = parse_frontmatter_bounded_with_bytes(path, max_bytes=max_bytes)
    return meta


def _parse_frontmatter(path: Path) -> dict[str, Any]:
    return parse_frontmatter_bounded(path, max_bytes=MAX_FRONTMATTER_BYTES)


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
    except (OSError, ValueError) as exc:
        raise AgcBlockedError("IO_ERROR", detail=str(exc)) from exc
    if not target.is_relative_to(root_res):
        raise AgcBlockedError("PATH_TRAVERSAL_BLOCKED", rel_path=rel_path)
    return target


resolve_safe_path = _resolve_safe_path


def parse_source_roots(lib_dir: Path, root_specs: list[str]) -> dict[str, Path]:
    """Validate and resolve `--library` and `--source-root alias=path` declarations."""
    try:
        lib_res = lib_dir.resolve()
    except (OSError, ValueError) as exc:
        raise AgcBlockedError("IO_ERROR", detail=str(exc)) from exc
    if not lib_res.is_dir():
        raise AgcBlockedError("MISSING_OR_INVALID_CATALOG", detail="Library directory not found.")
    roots: dict[str, Path] = {"library": lib_res}
    for spec in root_specs:
        alias, sep, raw_path = spec.partition("=")
        alias, raw_path = alias.strip(), raw_path.strip()
        if not sep or not alias or not raw_path or alias == "library":
            raise AgcBlockedError("INVALID_SOURCE_ROOT", spec=spec)
        try:
            root_path = Path(raw_path).resolve()
        except (OSError, ValueError) as exc:
            raise AgcBlockedError("IO_ERROR", detail=str(exc)) from exc
        if not root_path.is_dir():
            raise AgcBlockedError("UNKNOWN_SOURCE_ROOT", source_root=alias)
        roots[alias] = root_path
    return roots


def _load_asset_ref(roots: dict[str, Path], source_root: str, rel_path: str) -> Path:
    if source_root not in roots:
        raise AgcBlockedError("UNKNOWN_SOURCE_ROOT", source_root=source_root)
    target = _resolve_safe_path(roots[source_root], rel_path)
    if not target.is_file():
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
    limit = roots[src].resolve() if (roots and src in roots and src != "library") else target.parent.resolve()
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


def _is_wf_kind(val: Any) -> bool:
    return isinstance(val, str) and val in WF_KINDS


def _require_catalog_str(entry: dict[str, Any], key: str, label: str, *, default: str | None = None) -> str:
    if key not in entry and default is not None:
        return default
    val = entry.get(key)
    if not isinstance(val, str) or not val.strip():
        raise AgcBlockedError("MISSING_OR_INVALID_CATALOG", detail=f"Invalid {label} '{key}'.")
    return val if key == "rel_path" else val.strip()


def _validate_workflow_catalog_entry(wf: Any) -> tuple[str, str, str, str]:
    if not isinstance(wf, dict):
        raise AgcBlockedError("MISSING_OR_INVALID_CATALOG", detail="Invalid workflow catalog entry.")
    name = _require_catalog_str(wf, "name", "workflow")
    rel_path = _require_catalog_str(wf, "rel_path", "workflow")
    kind = _require_catalog_str(wf, "kind", "workflow")
    if not _is_wf_kind(kind):
        raise AgcBlockedError("MISSING_OR_INVALID_CATALOG", detail="Invalid workflow catalog entry.")
    src = _require_catalog_str(wf, "source_root", "workflow", default="library")
    return name, rel_path, kind, src


def _validate_skill_catalog_entry(sk: Any) -> tuple[str, str, str, str | None]:
    if not isinstance(sk, dict):
        raise AgcBlockedError("MISSING_OR_INVALID_CATALOG", detail="Invalid skill catalog entry.")
    name = _require_catalog_str(sk, "name", "skill")
    rel_path = _require_catalog_str(sk, "rel_path", "skill")
    src = _require_catalog_str(sk, "source_root", "skill", default="library")
    raw_kind = sk.get("kind")
    if raw_kind is not None:
        if not isinstance(raw_kind, str) or not raw_kind.strip():
            raise AgcBlockedError("MISSING_OR_INVALID_CATALOG", detail="Invalid skill 'kind'.")
        raw_kind = raw_kind.strip()
    return name, rel_path, src, raw_kind


def _scan_skill_root(
    roots: dict[str, Path],
    sr: Any,
    skills: dict[str, dict[str, Any]],
    lock_skills: dict[str, dict[str, Any]],
) -> None:
    if not isinstance(sr, dict) or not isinstance(sr.get("subdir"), str) or not sr["subdir"].strip():
        raise AgcBlockedError("MISSING_OR_INVALID_CATALOG", detail="Invalid skill_roots entry.")
    src = _require_catalog_str(sr, "source_root", "skill_roots", default="library")
    if src not in roots:
        raise AgcBlockedError("UNKNOWN_SOURCE_ROOT", source_root=src)
    base = _resolve_safe_path(roots[src], sr["subdir"])
    if not base.is_dir():
        raise AgcBlockedError("MISSING_SKILL_ROOT", source_root=src, subdir=sr["subdir"])
    root_res = roots[src].resolve()
    try:
        candidates = sorted(base.glob("*/SKILL.md"))
    except OSError as exc:
        raise AgcBlockedError("IO_ERROR", detail=str(exc)) from exc
    for md in candidates:
        if md.parent.name.startswith("."):
            continue
        target = _resolve_safe_path(root_res, (Path(sr["subdir"]) / md.parent.name / "SKILL.md").as_posix())
        meta = _parse_frontmatter(target)
        if _is_wf_kind(meta.get("kind")):
            continue  # Ignore unapproved workflow claims inside skill directories.
        name = str(meta.get("name") or md.parent.name).strip()
        _register_unique(
            skills,
            _build_skill_entry(name, src, target.relative_to(root_res).as_posix(), target, meta, None, roots, lock_skills),
        )


def _load_catalog_workflows(raw_workflows: list[Any], roots: dict[str, Path]) -> dict[str, dict[str, Any]]:
    workflows: dict[str, dict[str, Any]] = {}
    for wf in raw_workflows:
        wf_name, wf_rel, wf_kind, src = _validate_workflow_catalog_entry(wf)
        target = _load_asset_ref(roots, src, wf_rel)
        meta = _parse_frontmatter(target)
        _register_unique(workflows, {
            "name": wf_name,
            "version": str(wf.get("version") or meta.get("version") or "unpinned").strip(),
            "kind": wf_kind,
            "domains": _as_str_list(wf.get("domains")),
            "work_classes": _as_str_list(wf.get("work_classes")),
            "required_skills": _as_str_list(wf.get("required_skills")),
            "optional_skills": _as_str_list(wf.get("optional_skills")),
            "source_root": src,
            "rel_path": wf_rel,
            "path": str(target),
            "sha256": _sha256(target),
        })
    return workflows


def _load_catalog_skills(
    cat: dict[str, Any],
    roots: dict[str, Path],
    lock_skills: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    skills: dict[str, dict[str, Any]] = {}
    for sk in cat.get("skills", []) or []:
        sk_name, sk_rel, src, sk_kind = _validate_skill_catalog_entry(sk)
        target = _load_asset_ref(roots, src, sk_rel)
        meta = _parse_frontmatter(target)
        if _is_wf_kind(sk_kind) or _is_wf_kind(meta.get("kind")):
            raise AgcBlockedError("UNAPPROVED_WORKFLOW_IN_SKILLS", name=sk_name)
        _register_unique(
            skills,
            _build_skill_entry(sk_name, src, sk_rel, target, meta, sk, roots, lock_skills),
        )
    for sr in cat.get("skill_roots", []) or []:
        _scan_skill_root(roots, sr, skills, lock_skills)
    return skills


def _read_catalog_json(lib_dir: Path) -> dict[str, Any]:
    cat_path = _resolve_safe_path(lib_dir, "catalog.json")
    if not cat_path.is_file():
        raise AgcBlockedError("MISSING_OR_INVALID_CATALOG", detail="catalog.json not found.")
    try:
        cat = json.loads(_read_text_safe(cat_path))
        if not isinstance(cat, dict) or not isinstance(cat.get("workflows"), list):
            raise ValueError("catalog.json must be an object with a workflows list.")
        for list_key in ("skills", "skill_roots"):
            if cat.get(list_key) is not None and not isinstance(cat.get(list_key), list):
                raise ValueError(f"catalog.json field '{list_key}' must be a list when present.")
        return cat
    except (json.JSONDecodeError, ValueError) as exc:
        raise AgcBlockedError("MISSING_OR_INVALID_CATALOG", detail=str(exc)) from exc


def load_catalog(lib_dir: Path, roots: dict[str, Path]) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Load trusted catalog workflows and discoverable skills."""
    lock_skills = load_lockfile(lib_dir)
    cat = _read_catalog_json(lib_dir)
    return _load_catalog_workflows(cat["workflows"], roots), _load_catalog_skills(cat, roots, lock_skills)


def resolve_catalog_workflow_path(lib_dir: Path, roots: dict[str, Path], name: str) -> Path:
    """Resolve one catalog workflow file honoring trust & root confinement without hashing."""
    cat = _read_catalog_json(lib_dir)
    seen: set[str] = set()
    matched: Path | None = None
    for wf in cat["workflows"]:
        wf_name, wf_rel, _, src = _validate_workflow_catalog_entry(wf)
        if wf_name in seen:
            raise AgcBlockedError("DUPLICATE_CATALOG_ASSET", name=wf_name)
        seen.add(wf_name)
        target = _load_asset_ref(roots, src, wf_rel)
        if wf_name == name:
            matched = target
    if matched is None:
        raise AgcBlockedError("WORKFLOW_NOT_FOUND", code=1, workflow=name)
    return matched


def resolve_catalog_skill_dir_with_prefix(
    lib_dir: Path, roots: dict[str, Path], name: str
) -> tuple[Path, Path, tuple[Path, bytes, bool] | None]:
    """Resolve one catalog skill directory preserving prefetched SKILL.md bytes without full-file hashing."""
    cat = _read_catalog_json(lib_dir)
    seen: set[str] = set()
    matched: tuple[Path, Path, tuple[Path, bytes, bool]] | None = None
    prefix_cache: dict[Path, tuple[dict[str, Any], bytes, bool]] = {}

    def _read_fm_cached(target: Path) -> tuple[dict[str, Any], bytes, bool]:
        resolved = target.resolve()
        cached = prefix_cache.get(resolved)
        if cached is not None:
            return cached
        res = parse_frontmatter_bounded_with_bytes(target)
        prefix_cache[resolved] = res
        return res

    for sk in cat.get("skills", []) or []:
        sk_name, sk_rel, src, sk_kind = _validate_skill_catalog_entry(sk)
        target = _load_asset_ref(roots, src, sk_rel)
        meta, raw, eof = _read_fm_cached(target)
        if _is_wf_kind(sk_kind) or _is_wf_kind(meta.get("kind")):
            raise AgcBlockedError("UNAPPROVED_WORKFLOW_IN_SKILLS", name=sk_name)
        if sk_name in seen:
            raise AgcBlockedError("DUPLICATE_CATALOG_ASSET", name=sk_name)
        seen.add(sk_name)
        if sk_name == name:
            matched = (
                target.parent,
                target.parent if src == "library" else roots[src].resolve(),
                (target.resolve(), raw, eof),
            )

    for sr in cat.get("skill_roots", []) or []:
        if not isinstance(sr, dict) or not isinstance(sr.get("subdir"), str) or not sr["subdir"].strip():
            raise AgcBlockedError("MISSING_OR_INVALID_CATALOG", detail="Invalid skill_roots entry.")
        src = _require_catalog_str(sr, "source_root", "skill_roots", default="library")
        if src not in roots:
            raise AgcBlockedError("UNKNOWN_SOURCE_ROOT", source_root=src)
        base = _resolve_safe_path(roots[src], sr["subdir"])
        if not base.is_dir():
            raise AgcBlockedError("MISSING_SKILL_ROOT", source_root=src, subdir=sr["subdir"])
        root_res = roots[src].resolve()
        try:
            candidates = sorted(base.glob("*/SKILL.md"))
        except OSError as exc:
            raise AgcBlockedError("IO_ERROR", detail=str(exc)) from exc
        for md in candidates:
            if md.parent.name.startswith("."):
                continue
            target = _resolve_safe_path(root_res, (Path(sr["subdir"]) / md.parent.name / "SKILL.md").as_posix())
            meta, raw, eof = _read_fm_cached(target)
            if _is_wf_kind(meta.get("kind")):
                continue
            sk_name = str(meta.get("name") or md.parent.name).strip()
            if sk_name in seen:
                raise AgcBlockedError("DUPLICATE_CATALOG_ASSET", name=sk_name)
            seen.add(sk_name)
            if sk_name == name:
                matched = (
                    target.parent,
                    target.parent if src == "library" else root_res,
                    (target.resolve(), raw, eof),
                )

    if matched is None:
        raise AgcBlockedError("SKILL_NOT_FOUND", code=1, skill=name)
    return matched


def resolve_catalog_skill_dir(lib_dir: Path, roots: dict[str, Path], name: str) -> tuple[Path, Path]:
    """Resolve one catalog skill directory honoring catalog identity, skill_roots, and root confinement."""
    sk_dir, limit_root, _ = resolve_catalog_skill_dir_with_prefix(lib_dir, roots, name)
    return sk_dir, limit_root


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


def _validate_task(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("Task input must be a JSON object.")
    tid, wc = raw.get("task_id"), raw.get("work_class")
    if not isinstance(tid, str) or not tid.strip():
        raise ValueError("Field 'task_id' must be a non-empty string.")
    if not isinstance(wc, str) or wc not in WORK_CLASSES:
        raise ValueError(f"Field 'work_class' must be one of {sorted(WORK_CLASSES)}.")
    sel = [] if raw.get("selected_skills") is None else raw.get("selected_skills")
    return {
        "task_id": tid.strip(),
        "work_class": wc,
        "domains": _validate_str_list(raw.get("domains"), "domains", non_empty=True, lowercase=True),
        "selected_skills": _validate_str_list(sel, "selected_skills"),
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


def _check_harness_compat(skill_names: list[str], skills: dict[str, dict[str, Any]], harness: str | None) -> None:
    if not harness:
        return
    h_low = harness.lower()
    for name in skill_names:
        compat = {h.lower() for h in skills[name]["compatible_harnesses"]}
        if compat and h_low not in compat:
            raise AgcBlockedError("INCOMPATIBLE_HARNESS", skill=name, harness=harness, compatible_harnesses=skills[name]["compatible_harnesses"])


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


def _compute_resolution(
    workflows: dict[str, dict[str, Any]],
    skills: dict[str, dict[str, Any]],
    task: dict[str, Any],
    enforce_managed_integrity: bool = True,
) -> dict[str, Any]:
    matched, fallback_used = _match_workflows(workflows, task["work_class"], task["domains"])
    req_roots = [sk for wf in matched.values() for sk in wf["required_skills"]]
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

    opt_names = sorted({sk for wf in matched.values() for sk in wf["optional_skills"]} - set(req_names))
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


def resolve_task(lib_dir: Path, roots: dict[str, Path], raw_json: str, save_path: Path | None = None) -> tuple[int, dict[str, Any]]:
    """Resolve governance workflows and skills for a validated task description."""
    try:
        task = _validate_task(json.loads(raw_json))
    except (json.JSONDecodeError, ValueError) as exc:
        return 2, {"status": "ERROR", "reason": "INVALID_TASK_INPUT", "is_authorization_or_pass": False, "detail": str(exc)}

    workflows, skills = load_catalog(lib_dir, roots)
    computed = _compute_resolution(workflows, skills, task)
    base_meta = {
        "task_id": task["task_id"],
        "work_class": task["work_class"],
        "domains": task["domains"],
        **({"harness": task["harness"]} if task["harness"] else {}),
        **({"workspace": task["workspace"]} if task["workspace"] else {}),
    }
    res: dict[str, Any] = {
        "status": "RESOLVED",
        **base_meta,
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
            raise AgcBlockedError("IO_ERROR", detail=str(exc)) from exc
    return 0, res


def _verify_saved_ref(roots: dict[str, Path], ref: Any) -> tuple[dict[str, str], bool, dict[str, str] | None]:
    if not isinstance(ref, dict) or not all(isinstance(ref.get(k), str) and ref[k] for k in ("name", "source_root", "rel_path", "sha256")):
        raise AgcBlockedError("CORRUPT_STATE_FILE", detail="Malformed asset reference.")
    src = ref["source_root"]
    if src not in roots:
        raise AgcBlockedError("UNKNOWN_SOURCE_ROOT", source_root=src)
    target = _resolve_safe_path(roots[src], ref["rel_path"])
    if not target.is_file():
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
        limit = roots[src].resolve() if src != "library" else target.parent.resolve()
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
        raw_sel = raw.get("selected_skills", [])
        if not isinstance(raw.get("workflows"), list) or not raw["workflows"] or not isinstance(raw.get("required_skills"), list) or not isinstance(raw_sel, list) or any(not isinstance(s, dict) for s in raw_sel):
            raise ValueError("Invalid workflow or skill reference lists.")
        task = _validate_task({
            "task_id": raw.get("task_id"),
            "work_class": raw.get("work_class"),
            "domains": raw.get("domains"),
            "harness": raw.get("harness"),
            "workspace": raw.get("workspace"),
            "selected_skills": [s.get("name", "") for s in raw_sel],
        })
        return raw, task
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        raise AgcBlockedError("CORRUPT_STATE_FILE", detail=str(exc)) from exc


def _build_clean_state(
    raw: dict[str, Any],
    task: dict[str, Any],
    roots: dict[str, Path],
) -> tuple[dict[str, Any], int, list[dict[str, str]]]:
    wf_refs, rb1, dr1 = _verify_ref_list(roots, raw["workflows"])
    req_refs, rb2, dr2 = _verify_ref_list(roots, raw["required_skills"])
    sel_refs, rb3, dr3 = _verify_ref_list(roots, raw.get("selected_skills", []))
    clean_state: dict[str, Any] = {
        "schema": STATE_SCHEMA,
        "task_id": task["task_id"],
        "work_class": task["work_class"],
        "domains": task["domains"],
        **({"harness": task["harness"]} if task["harness"] else {}),
        **({"workspace": task["workspace"]} if task["workspace"] else {}),
        "workflows": wf_refs,
        "required_skills": req_refs,
        "selected_skills": sel_refs,
        **({"saved_utc": str(raw["saved_utc"])} if isinstance(raw.get("saved_utc"), str) else {}),
        "note": ADVISORY_NOTE,
    }
    return clean_state, rb1 + rb2 + rb3, dr1 + dr2 + dr3


def load_state(
    lib_dir: Path,
    roots: dict[str, Path],
    state_path: Path,
    expected_task_id: str | None = None,
    expected_workspace: str | None = None,
) -> tuple[int, dict[str, Any]]:
    """Load and validate an advisory snapshot against disk integrity AND current catalog rules."""
    load_lockfile(lib_dir)
    if not state_path.exists():
        return 1, {"status": "BLOCKED", "reason": "MISSING_STATE_FILE", "is_authorization_or_pass": False}
    raw, task = _parse_saved_state(state_path)
    if expected_task_id and task["task_id"] != expected_task_id.strip():
        return 1, {"status": "BLOCKED", "reason": "TASK_MISMATCH", "is_authorization_or_pass": False, "expected": expected_task_id.strip(), "actual": task["task_id"]}
    if expected_workspace and task["workspace"] != expected_workspace.strip():
        return 1, {"status": "BLOCKED", "reason": "WORKSPACE_MISMATCH", "is_authorization_or_pass": False, "expected": expected_workspace.strip(), "actual": task["workspace"]}

    clean_state, rebound, drifted = _build_clean_state(raw, task, roots)
    workflows, skills = load_catalog(lib_dir, roots)
    for wf_ref in clean_state["workflows"]:
        if wf_ref["name"] not in workflows:
            raise AgcBlockedError("UNAPPROVED_WORKFLOW_IN_STATE", name=wf_ref["name"])

    recomputed = _compute_resolution(workflows, skills, task, enforce_managed_integrity=False)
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
        "note": ADVISORY_NOTE,
        "state": clean_state,
    }
