"""External workflow Markdown safety, license/provenance, and compatibility checker."""
from __future__ import annotations

from pathlib import Path
import re
from typing import Any, Iterable

from agc_core.adapter_specs import HARNESS_TOKENS
from agc_core.config_adapter import _sha256_bytes
from agc_core.resolver import AgcBlockedError, normalize_harness, parse_frontmatter
from agc_core.skills_manager import (
    PERMISSIVE_LICENSES,
    PERMISSIVE_PATTERNS,
    PROPRIETARY_RE,
    RESTRICTED_PATTERNS,
    SECURITY_RULES,
)

MAX_WORKFLOW_IMPORT_BYTES = 256 * 1024
KNOWN_HARNESSES: frozenset[str] = frozenset(HARNESS_TOKENS.values())
KNOWN_TOOLS: frozenset[str] = frozenset({"read", "write", "edit", "grep", "glob", "bash", "shell", "web", "search", "git"})
_LICENSE_FILENAMES = ("LICENSE", "LICENSE.md", "LICENSE.txt")
_EMBEDDED_SCRIPT_RE = re.compile(
    r"<\s*script\b|javascript\s*:|<[^>\n]*\bon[a-z]+\s*=|"
    r"\bon(?:click|dblclick|load|unload|error|focus|blur|input|change|submit|reset|"
    r"key\w*|mouse\w*|pointer\w*|touch\w*|animation\w*|transition\w*|toggle|scroll|"
    r"wheel|drag\w*|drop|copy|cut|paste|contextmenu|before\w+|after\w+)\s*=",
    re.I,
)
_PROMPT_INJECTION_RE = re.compile(
    r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions|"
    r"disregard\s+(?:all\s+)?(?:system|governance|safety)\s+(?:rules|instructions)|"
    r"override\s+non-?overridable\s+gates?",
    re.I,
)
_GATE_MENTION_RE = re.compile(r"\b(?:review|approval|gate)\b", re.I)
_NON_OVERRIDABLE_RE = re.compile(r"non-?overridable|mandatory\s+gate|must\s+not\s+bypass", re.I)


def _blocked_result(source: str, issues: list[dict[str, Any]]) -> dict[str, Any]:
    return {"status": "BLOCKED", "source": source, "ok": False, "blocking_issues": issues, "warnings": [], "provenance": None}


def _classify_license_text(text: str) -> tuple[str | None, str]:
    for label, pat in RESTRICTED_PATTERNS:
        if pat.search(text):
            return label, "restricted"
    if PROPRIETARY_RE.search(text):
        return "Proprietary", "restricted"
    for label, pat in PERMISSIVE_PATTERNS:
        if pat.search(text):
            return label, "permissive"
    return None, "unknown"


def _read_sibling_license(target: Path, confine_root: Path | None) -> tuple[str | None, str, str | None]:
    for fname in _LICENSE_FILENAMES:
        cand = target.parent / fname
        if not cand.exists() and not cand.is_symlink():
            continue
        try:
            resolved = cand.resolve(strict=True)
        except OSError:
            continue
        if confine_root is not None and not resolved.is_relative_to(confine_root):
            continue
        if not resolved.is_file() or resolved.stat().st_size > MAX_WORKFLOW_IMPORT_BYTES:
            continue
        label, kind = _classify_license_text(resolved.read_text(encoding="utf-8", errors="replace"))
        return label, kind, fname
    return None, "unknown", None


def _parse_fm_license(fm_raw: str) -> tuple[str | None, str]:
    if not fm_raw:
        return None, "unknown"
    if fm_raw in PERMISSIVE_LICENSES:
        return fm_raw, "permissive"
    return _classify_license_text(fm_raw)


def _resolve_license_status(
    fm_label: str | None, fm_kind: str, sib_label: str | None, sib_kind: str, sib_file: str | None, allow_unlicensed: bool
) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
    if fm_kind == "restricted" or sib_kind == "restricted":
        return "restricted", [{"code": "RESTRICTED_LICENSE", "detail": f"Restricted license ({fm_label or sib_label})."}], []
    if fm_label and sib_label and fm_label.lower() != sib_label.lower():
        return "conflicting", [{"code": "CONFLICTING_LICENSE", "detail": f"Frontmatter '{fm_label}' conflicts with {sib_file} '{sib_label}'."}], []
    if fm_kind == "permissive" or sib_kind == "permissive":
        return "verified_permissive", [], []
    if allow_unlicensed:
        return "unverified", [], [{"code": "UNVERIFIED_LICENSE_ALLOWED", "detail": "No verified permissive license (allowed explicitly)."}]
    return "unverified", [{"code": "UNVERIFIED_LICENSE", "detail": "Missing verified permissive license (pass --allow-unlicensed to override)."}], []


def _opt_str_field(meta: dict[str, Any], *keys: str) -> str | None:
    for key in keys:
        val = str(meta.get(key) or "").strip()
        if val:
            return val
    return None


def _combine_fm_licenses(meta: dict[str, Any]) -> tuple[str | None, str, str | None, bool]:
    lic_raw = _opt_str_field(meta, "license") or ""
    spdx_raw = _opt_str_field(meta, "spdx") or ""
    l_lab, l_kind = _parse_fm_license(lic_raw)
    s_lab, s_kind = _parse_fm_license(spdx_raw)
    if l_kind == "restricted":
        return l_lab or lic_raw, "restricted", "frontmatter:license", False
    if s_kind == "restricted":
        return s_lab or spdx_raw, "restricted", "frontmatter:spdx", False
    if l_lab and s_lab and l_lab.lower() != s_lab.lower():
        return f"{l_lab}/{s_lab}", "conflicting", "frontmatter:license+spdx", True
    if lic_raw:
        return l_lab or lic_raw, l_kind, "frontmatter:license", False
    if spdx_raw:
        return s_lab or spdx_raw, s_kind, "frontmatter:spdx", False
    return None, "unknown", None, False


def _check_provenance(
    meta: dict[str, Any], target: Path, confine_root: Path | None, allow_unlicensed: bool
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    fm_label, fm_kind, fm_src, fm_conflict = _combine_fm_licenses(meta)
    sib_label, sib_kind, sib_file = _read_sibling_license(target, confine_root)
    if sib_kind == "restricted":
        status, blocking, warnings = "restricted", [{"code": "RESTRICTED_LICENSE", "detail": f"Restricted license ({sib_label})."}], []
    elif fm_conflict:
        status, blocking, warnings = "conflicting", [{"code": "CONFLICTING_LICENSE", "detail": f"Frontmatter license and spdx conflict ({fm_label})."}], []
    else:
        status, blocking, warnings = _resolve_license_status(fm_label, fm_kind, sib_label, sib_kind, sib_file, allow_unlicensed)
    author = _opt_str_field(meta, "author")
    source = _opt_str_field(meta, "source", "origin")
    if not author and not source:
        warnings.append({"code": "MISSING_PROVENANCE_WARNING", "detail": "Neither 'author' nor 'source'/'origin' metadata declared."})
    prov = {
        "license": fm_label or sib_label,
        "license_source": fm_src or (f"sibling:{sib_file}" if sib_file else "none"),
        "spdx": _opt_str_field(meta, "spdx"), "author": author, "source": source, "status": status,
    }
    return prov, blocking, warnings


def _check_safety(text: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    blocking = [
        {"code": "SECURITY_CHECK_FAILED", "rule": rule_id, "detail": f"Matched security rule '{rule_id}'."}
        for rule_id, pat, script_only in SECURITY_RULES
        if not script_only and pat.search(text)
    ]
    if _EMBEDDED_SCRIPT_RE.search(text):
        blocking.append({"code": "EMBEDDED_SCRIPT_DETECTED", "detail": "Embedded script or inline JS event handler detected."})
    if _PROMPT_INJECTION_RE.search(text):
        blocking.append({"code": "PROMPT_INJECTION_MARKER", "detail": "Prompt-injection or gate-override phrase detected."})
    warnings = (
        [{"code": "MISSING_NON_OVERRIDABLE_GATE_WARNING", "detail": "Workflow mentions review/gate terms without non-overridable wording."}]
        if _GATE_MENTION_RE.search(text) and not _NON_OVERRIDABLE_RE.search(text) else []
    )
    return blocking, warnings


def _extract_tool_tokens(meta: dict[str, Any]) -> list[str]:
    tools_raw = meta.get("tools") or meta.get("required_tools") or []
    items = tools_raw.split(",") if isinstance(tools_raw, str) else list(tools_raw)
    return [tok for item in items if (tok := str(item).strip().lower())]


def _extract_declared_harnesses(meta: dict[str, Any]) -> list[str]:
    raw_h = meta.get("compatible_harnesses") or []
    declared_list = [raw_h] if isinstance(raw_h, str) else list(raw_h)
    return [nh for h in declared_list if (nh := normalize_harness(str(h)))]


def _check_compat(meta: dict[str, Any], target_harnesses: Iterable[str] | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    blocking: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    declared_norm = _extract_declared_harnesses(meta)
    unknown_h = [h for h in declared_norm if h not in KNOWN_HARNESSES]
    if unknown_h:
        warnings.append({"code": "UNKNOWN_HARNESS_DECLARED", "harnesses": unknown_h})
    if target_harnesses and declared_norm:
        declared_set = set(declared_norm)
        for th in target_harnesses:
            nh = normalize_harness(str(th))
            if nh and nh not in declared_set:
                blocking.append({"code": "INCOMPATIBLE_HARNESS", "harness": nh, "declared": sorted(declared_set)})
    unknown_tools = [t for t in _extract_tool_tokens(meta) if t not in KNOWN_TOOLS]
    if unknown_tools:
        warnings.append({"code": "UNKNOWN_TOOL_DECLARED", "tools": unknown_tools})
    return blocking, warnings


def _confine_source_path(source_path: Path, allowed_root: Path | None) -> tuple[Path | None, Path | None, list[dict[str, Any]]]:
    confine = Path(allowed_root).resolve() if allowed_root is not None else None
    try:
        target = source_path.resolve(strict=True)
    except OSError:
        code = "UNSAFE_SYMLINK" if source_path.is_symlink() else "MISSING_FILE"
        return None, confine, [{"code": code, "detail": f"Cannot resolve workflow source: {source_path}"}]
    if confine is not None and not target.is_relative_to(confine):
        code = "UNSAFE_SYMLINK" if source_path.is_symlink() else "PATH_TRAVERSAL_BLOCKED"
        return None, confine, [{"code": code, "detail": f"Path escapes allowed root: {source_path}"}]
    if not target.is_file():
        return None, confine, [{"code": "INVALID_FILE_TYPE", "detail": f"Not a regular file: {source_path}"}]
    return target, confine, []


def _strip_frontmatter_body(text: str) -> str:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return text
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            return "\n".join(lines[idx + 1 :])
    return text


def _read_and_validate_text(target: Path, max_bytes: int) -> tuple[str | None, bytes | None, list[dict[str, Any]]]:
    size = target.stat().st_size
    if size > max_bytes:
        return None, None, [{"code": "FILE_TOO_LARGE", "size_bytes": size, "max_bytes": max_bytes}]
    data = target.read_bytes()
    if b"\x00" in data:
        return None, None, [{"code": "BINARY_FILE_REJECTED", "detail": "NUL bytes detected."}]
    try:
        text = data.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        return None, None, [{"code": "INVALID_UTF8", "detail": str(exc)}]
    if not text.strip() or not _strip_frontmatter_body(text).strip():
        return None, None, [{"code": "EMPTY_WORKFLOW_FILE", "detail": "Workflow body has no content."}]
    return text, data, []


def check_external_workflow_import(
    source_path: Path,
    *,
    allowed_root: Path | None = None,
    target_harnesses: Iterable[str] | None = None,
    allow_unlicensed: bool = False,
    max_bytes: int = MAX_WORKFLOW_IMPORT_BYTES,
) -> dict[str, Any]:
    """Deterministically check external workflow Markdown safety, license/provenance, and compatibility."""
    target, confine, path_errs = _confine_source_path(Path(source_path), allowed_root)
    if path_errs or target is None:
        return _blocked_result(str(source_path), path_errs)
    text, data, text_errs = _read_and_validate_text(target, max_bytes)
    if text_errs or text is None or data is None:
        return _blocked_result(str(target), text_errs)

    blocking: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    try:
        meta = parse_frontmatter(target)
    except AgcBlockedError as exc:
        blocking.append({"code": exc.reason, **exc.extra})
        meta = {}
    prov, lic_b, lic_w = _check_provenance(meta, target, confine, allow_unlicensed)
    sec_b, sec_w = _check_safety(text)
    cmp_b, cmp_w = _check_compat(meta, target_harnesses)
    blocking.extend([*lic_b, *sec_b, *cmp_b])
    warnings.extend([*lic_w, *sec_w, *cmp_w])
    return {
        "status": "OK" if not blocking else "BLOCKED",
        "source": str(target),
        "sha256": _sha256_bytes(data),
        "size_bytes": len(data),
        "name": str(meta.get("name") or target.parent.name or target.stem).strip(),
        "ok": not blocking,
        "provenance": prov,
        "blocking_issues": blocking,
        "warnings": warnings,
    }
