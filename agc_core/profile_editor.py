"""Declarative Profile Editor backend for `agc-profile/v1`.

Validates strictly against the `agc-profile/v1` runtime contract with per-object
key allowlists, separates Catalog registration from Profile binding, clarifies
`routes[].workflows` as a matched resource set, and guards removals/weakenings
with `NON_OVERRIDABLE_STRIP_WARNING`.
"""
from __future__ import annotations

from datetime import datetime, timezone
import difflib
import json
import os
from pathlib import Path
from typing import Any

from agc_core.config_adapter import _atomic_write_bytes, _atomic_write_json, _sha256_bytes
from agc_core.resolver import AgcBlockedError, PROFILE_SCHEMA, load_catalog, resolve_safe_path
from agc_core.skills_manager import _library_write_lock

FORBIDDEN_PROSE_KEYS: frozenset[str] = frozenset({"content", "markdown", "body", "rules_text", "instructions", "prompt"})
_TOP_KEYS = frozenset({"schema", "profile_id", "mode", "fail_closed", "classification", "routes", "policy_docs"})
_CLS_KEYS = frozenset({"field", "allowed_values"})
_DOC_KEYS = frozenset({"id", "label", "source_root", "rel_path", "required"})
_ROUTE_KEYS = frozenset({"id", "when", "workflows", "required_skills", "optional_skills"})
_WHEN_KEYS = frozenset({"default", "class_in", "domain_in"})
_MAX_ID_LEN, _MAX_LABEL_LEN = 128, 160
_UNSET: Any = object()
ROUTE_SEMANTICS_NOTE = (
    "routes[].workflows is a matched resource set (multiple non-default routes may match; "
    "default applies only when none match), NOT an ordered workflow execution DAG."
)
SEPARATION_NOTE = (
    "Catalog registration (importing assets into catalog.json) and Profile binding "
    "(enabling routes/policy_docs in profile.json) remain strictly separate steps."
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
def _json_bytes(payload: dict[str, Any]) -> bytes:
    return (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _check_allowlist(obj: dict[str, Any], allowed: frozenset[str], pl: str, errs: list[dict[str, Any]]) -> None:
    for key in sorted(obj):
        if key in allowed:
            continue
        is_prose = key.lower() in FORBIDDEN_PROSE_KEYS
        errs.append({"code": "INLINE_PROSE_PROHIBITED" if is_prose else "UNKNOWN_PROFILE_KEY", "path": f"{pl}.{key}"})


def _check_single_line_str(val: Any, pl: str, max_len: int, errs: list[dict[str, Any]]) -> str | None:
    if not isinstance(val, str) or not val.strip():
        errs.append({"code": "INVALID_PROFILE", "path": pl, "detail": "Must be a non-empty string."})
        return None
    if "\n" in val or "\r" in val:
        errs.append({"code": "INLINE_PROSE_PROHIBITED", "path": pl, "detail": "Multiline prose is prohibited."})
        return None
    if len(val) > max_len:
        errs.append({"code": "INVALID_PROFILE", "path": pl, "detail": f"Exceeds max length ({max_len})."})
        return None
    return val.strip()


def _check_when_list(val: Any, pl: str, *, lowercase: bool, errs: list[dict[str, Any]]) -> None:
    if not isinstance(val, list) or not val:
        errs.append({"code": "INVALID_PROFILE", "path": pl, "detail": "Must be a non-empty list of strings."})
        return
    if any(not isinstance(x, str) or not x.strip() or "\n" in x or "\r" in x or (lowercase and x != x.strip().lower()) for x in val):
        errs.append({"code": "INVALID_PROFILE", "path": pl, "detail": "Invalid string entry."})


def _validate_one_policy_doc(doc: Any, idx: int, seen: set[str], roots: dict[str, Path], errs: list[dict[str, Any]]) -> None:
    pl = f"policy_docs[{idx}]"
    if not isinstance(doc, dict):
        errs.append({"code": "INVALID_PROFILE", "path": pl, "detail": "Must be an object."})
        return
    _check_allowlist(doc, _DOC_KEYS, pl, errs)
    doc_id = _check_single_line_str(doc.get("id"), f"{pl}.id", _MAX_ID_LEN, errs)
    _check_single_line_str(doc.get("label"), f"{pl}.label", _MAX_LABEL_LEN, errs)
    if doc_id and doc_id in seen:
        errs.append({"code": "INVALID_PROFILE", "path": f"{pl}.id", "detail": f"Duplicate id '{doc_id}'."})
    if doc_id:
        seen.add(doc_id)
    rel = _check_single_line_str(doc.get("rel_path"), f"{pl}.rel_path", 512, errs)
    src_raw = doc.get("source_root", "library")
    req = doc.get("required", True)
    if not isinstance(req, bool):
        errs.append({"code": "INVALID_PROFILE", "path": f"{pl}.required", "detail": "Must be a boolean."})
    if not isinstance(src_raw, str) or not src_raw.strip():
        errs.append({"code": "INVALID_PROFILE", "path": f"{pl}.source_root", "detail": "Must be a non-empty string."})
        return
    src = src_raw.strip()
    if src not in roots:
        errs.append({"code": "UNKNOWN_SOURCE_ROOT", "path": f"{pl}.source_root", "source_root": src})
        return
    if not rel:
        return
    try:
        target = resolve_safe_path(roots[src], rel)
    except AgcBlockedError as exc:
        errs.append({"code": exc.reason, "path": f"{pl}.rel_path", **exc.extra})
        return
    if req is True and not target.is_file():
        errs.append({"code": "MISSING_REQUIRED_POLICY_DOC", "path": pl, "doc_id": doc_id, "rel_path": rel})


def _validate_policy_docs_section(raw_docs: Any, roots: dict[str, Path], errs: list[dict[str, Any]]) -> None:
    if raw_docs is None:
        return
    if not isinstance(raw_docs, list):
        errs.append({"code": "INVALID_PROFILE", "path": "policy_docs", "detail": "Must be a list."})
        return
    seen: set[str] = set()
    for idx, doc in enumerate(raw_docs):
        _validate_one_policy_doc(doc, idx, seen, roots, errs)


def _validate_route_when(when: Any, has_cls: bool, pl: str, errs: list[dict[str, Any]]) -> None:
    if not isinstance(when, dict) or not when:
        errs.append({"code": "INVALID_PROFILE", "path": pl, "detail": "Must be a non-empty object."})
        return
    _check_allowlist(when, _WHEN_KEYS, pl, errs)
    is_def = when.get("default", False)
    if not isinstance(is_def, bool):
        errs.append({"code": "INVALID_PROFILE", "path": f"{pl}.default", "detail": "Must be a boolean."})
    if "class_in" in when:
        if not has_cls:
            errs.append({"code": "INVALID_PROFILE", "path": f"{pl}.class_in", "detail": "Requires classification section."})
        _check_when_list(when["class_in"], f"{pl}.class_in", lowercase=False, errs=errs)
    if "domain_in" in when:
        _check_when_list(when["domain_in"], f"{pl}.domain_in", lowercase=True, errs=errs)
    if not is_def and not when.get("class_in") and not when.get("domain_in"):
        errs.append({"code": "INVALID_PROFILE", "path": pl, "detail": "Requires default:true, class_in, or domain_in."})


def _validate_route_refs(raw: Any, valid_ids: set[str], missing_code: str, pl: str, non_empty: bool, errs: list[dict[str, Any]]) -> None:
    if not isinstance(raw, list) or (non_empty and not raw):
        errs.append({"code": "INVALID_PROFILE", "path": pl, "detail": "Must be a list of catalog IDs."})
        return
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            errs.append({"code": "INVALID_PROFILE", "path": pl, "detail": "Entries must be non-empty strings."})
        elif item.strip() not in valid_ids:
            errs.append({"code": missing_code, "path": pl, "missing": item.strip()})


def _validate_routes_section(raw_routes: Any, has_cls: bool, wf_ids: set[str], sk_ids: set[str], errs: list[dict[str, Any]]) -> None:
    if not isinstance(raw_routes, list) or not raw_routes:
        errs.append({"code": "INVALID_PROFILE", "path": "routes", "detail": "Workflow mode requires non-empty routes."})
        return
    for idx, route in enumerate(raw_routes):
        pl = f"routes[{idx}]"
        if not isinstance(route, dict):
            errs.append({"code": "INVALID_PROFILE", "path": pl, "detail": "Must be an object."})
            continue
        _check_allowlist(route, _ROUTE_KEYS, pl, errs)
        if "id" in route:
            _check_single_line_str(route.get("id"), f"{pl}.id", _MAX_ID_LEN, errs)
        _validate_route_when(route.get("when"), has_cls, f"{pl}.when", errs)
        _validate_route_refs(route.get("workflows"), wf_ids, "MISSING_CATALOG_WORKFLOW", f"{pl}.workflows", True, errs)
        _validate_route_refs(route.get("required_skills", []), sk_ids, "MISSING_CATALOG_SKILL", f"{pl}.required_skills", False, errs)
        _validate_route_refs(route.get("optional_skills", []), sk_ids, "MISSING_CATALOG_SKILL", f"{pl}.optional_skills", False, errs)


def _validate_classification(cls: Any, errs: list[dict[str, Any]]) -> bool:
    if cls is None:
        return False
    if not isinstance(cls, dict):
        errs.append({"code": "INVALID_PROFILE", "path": "classification", "detail": "Must be an object."})
        return True
    _check_allowlist(cls, _CLS_KEYS, "classification", errs)
    _check_single_line_str(cls.get("field"), "classification.field", _MAX_ID_LEN, errs)
    _check_when_list(cls.get("allowed_values"), "classification.allowed_values", lowercase=False, errs=errs)
    return True


def _validate_profile_dict(proposed: Any, wf_ids: set[str], sk_ids: set[str], roots: dict[str, Path]) -> list[dict[str, Any]]:
    if not isinstance(proposed, dict):
        return [{"code": "INVALID_PROFILE", "path": "$", "detail": "Profile must be a JSON object."}]
    errs: list[dict[str, Any]] = []
    _check_allowlist(proposed, _TOP_KEYS, "$", errs)
    if proposed.get("schema") != PROFILE_SCHEMA:
        errs.append({"code": "INVALID_PROFILE", "path": "schema", "detail": f"Expected '{PROFILE_SCHEMA}'."})
    _check_single_line_str(proposed.get("profile_id"), "profile_id", _MAX_ID_LEN, errs)
    if proposed.get("fail_closed") not in (None, True):
        errs.append({"code": "INVALID_PROFILE", "path": "fail_closed", "detail": "Must be true when provided."})
    mode = proposed.get("mode")
    if mode not in {"workflow", "skills_only"}:
        errs.append({"code": "INVALID_PROFILE", "path": "mode", "detail": "Must be 'workflow' or 'skills_only'."})
    has_cls = _validate_classification(proposed.get("classification"), errs)
    if mode == "workflow":
        _validate_routes_section(proposed.get("routes"), has_cls, wf_ids, sk_ids, errs)
    elif proposed.get("routes") is not None:
        raw_r = proposed.get("routes")
        if not isinstance(raw_r, list):
            errs.append({"code": "INVALID_PROFILE", "path": "routes", "detail": "Must be a list."})
        elif raw_r:
            _validate_routes_section(raw_r, has_cls, wf_ids, sk_ids, errs)
    _validate_policy_docs_section(proposed.get("policy_docs"), roots, errs)
    return errs


def _check_policy_doc_strip(current: dict[str, Any], proposed: dict[str, Any], warns: list[dict[str, Any]]) -> None:
    cur_docs = {str(d.get("id")): d for d in (current.get("policy_docs") or []) if isinstance(d, dict)}
    new_docs = {str(d.get("id")): d for d in (proposed.get("policy_docs") or []) if isinstance(d, dict)}
    for did, doc in cur_docs.items():
        if doc.get("required", True) is not True:
            continue
        if did not in new_docs:
            warns.append({"code": "NON_OVERRIDABLE_STRIP_WARNING", "kind": "required_policy_doc_removed", "id": did})
        elif new_docs[did].get("required", True) is False:
            warns.append({"code": "NON_OVERRIDABLE_STRIP_WARNING", "kind": "required_policy_doc_weakened", "id": did})
def _collect_route_ids(routes: list[dict[str, Any]], field: str) -> set[str]:
    return {x for r in routes for x in (r.get(field) or []) if isinstance(x, str)}
def _has_default_route(routes: list[dict[str, Any]]) -> bool:
    return any(isinstance(r.get("when"), dict) and r["when"].get("default") is True for r in routes)
def _check_route_strip(current: dict[str, Any], proposed: dict[str, Any], warns: list[dict[str, Any]]) -> None:
    if current.get("mode") == "workflow" and proposed.get("mode") == "skills_only":
        warns.append({"code": "NON_OVERRIDABLE_STRIP_WARNING", "kind": "mode_downgraded_to_skills_only"})
    cur_r = [r for r in (current.get("routes") or []) if isinstance(r, dict)]
    new_r = [r for r in (proposed.get("routes") or []) if isinstance(r, dict)]
    for wf in sorted(_collect_route_ids(cur_r, "workflows") - _collect_route_ids(new_r, "workflows")):
        warns.append({"code": "NON_OVERRIDABLE_STRIP_WARNING", "kind": "bound_workflow_removed", "id": wf})
    for sk in sorted(_collect_route_ids(cur_r, "required_skills") - _collect_route_ids(new_r, "required_skills")):
        warns.append({"code": "NON_OVERRIDABLE_STRIP_WARNING", "kind": "required_skill_removed", "id": sk})
    if _has_default_route(cur_r) and not _has_default_route(new_r):
        warns.append({"code": "NON_OVERRIDABLE_STRIP_WARNING", "kind": "default_route_removed"})


def _check_classification_strip(cur_cls: Any, new_cls: Any, warns: list[dict[str, Any]]) -> None:
    if not isinstance(cur_cls, dict):
        return
    if not isinstance(new_cls, dict) or new_cls.get("field") != cur_cls.get("field"):
        warns.append({"code": "NON_OVERRIDABLE_STRIP_WARNING", "kind": "classification_field_changed", "field": cur_cls.get("field")})
        return
    cur_vals = {v for v in (cur_cls.get("allowed_values") or []) if isinstance(v, str)}
    new_vals = {v for v in (new_cls.get("allowed_values") or []) if isinstance(v, str)}
    for val in sorted(cur_vals - new_vals):
        warns.append({"code": "NON_OVERRIDABLE_STRIP_WARNING", "kind": "classification_value_removed", "value": val})


def _compute_strip_warnings(current: dict[str, Any] | None, proposed: dict[str, Any]) -> list[dict[str, Any]]:
    if not isinstance(current, dict) or not isinstance(proposed, dict):
        return []
    warns: list[dict[str, Any]] = []
    _check_policy_doc_strip(current, proposed, warns)
    _check_route_strip(current, proposed, warns)
    _check_classification_strip(current.get("classification"), proposed.get("classification"), warns)
    return warns


def _resolve_profile_target(lib_dir: Path, profile_path: Path | None) -> Path:
    return Path(profile_path).resolve() if profile_path is not None else (Path(lib_dir).resolve() / "profile.json")
def _read_profile_json(target: Path) -> tuple[bytes | None, dict[str, Any] | None]:
    if not target.is_file():
        return None, None
    try:
        raw_bytes = target.read_bytes()
        parsed = json.loads(raw_bytes.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AgcBlockedError("INVALID_PROFILE", profile_path=str(target), detail=f"Invalid existing profile: {exc}") from exc
    if not isinstance(parsed, dict):
        raise AgcBlockedError("INVALID_PROFILE", profile_path=str(target), detail="Existing profile must be a JSON object.")
    return raw_bytes, parsed


def show_profile(lib_dir: Path, roots: dict[str, Path], *, profile_path: Path | None = None) -> dict[str, Any]:
    """Read current active profile JSON and catalog resource IDs without mutating disk."""
    workflows, skills = load_catalog(lib_dir, roots)
    target = _resolve_profile_target(lib_dir, profile_path)
    raw_bytes, parsed = _read_profile_json(target)
    return {
        "status": "OK", "is_authorization_or_pass": False, "profile_path": str(target),
        "exists": raw_bytes is not None, "sha256": _sha256_bytes(raw_bytes) if raw_bytes is not None else None,
        "profile": parsed, "catalog_workflows": sorted(workflows), "catalog_skills": sorted(skills),
        "route_semantics_note": ROUTE_SEMANTICS_NOTE, "separation_note": SEPARATION_NOTE,
    }


def preview_profile_update(
    lib_dir: Path, proposed_profile: dict[str, Any], *,
    roots: dict[str, Path] | None = None, current_profile_path: Path | None = None,
) -> dict[str, Any]:
    """Validate proposed `agc-profile/v1`, emit strip warnings, and return unified JSON diff."""
    lib_res = Path(lib_dir).resolve()
    eff_roots = roots or {"library": lib_res}
    workflows, skills = load_catalog(lib_res, eff_roots)
    target = _resolve_profile_target(lib_res, current_profile_path)
    before_bytes, current = _read_profile_json(target)
    errs = _validate_profile_dict(proposed_profile, set(workflows), set(skills), eff_roots)
    strip_warnings = _compute_strip_warnings(current, proposed_profile) if not errs else []
    after_bytes = _json_bytes(proposed_profile) if isinstance(proposed_profile, dict) else b""
    diff = "".join(difflib.unified_diff(
        (before_bytes.decode("utf-8", errors="replace") if before_bytes is not None else "").splitlines(keepends=True),
        after_bytes.decode("utf-8", errors="replace").splitlines(keepends=True),
        fromfile=f"a/{target.name}" if before_bytes is not None else "/dev/null", tofile=f"b/{target.name}",
    ))
    return {
        "status": "PREVIEW", "is_authorization_or_pass": False, "profile_path": str(target),
        "existed": before_bytes is not None, "changed": before_bytes != after_bytes,
        "before_sha256": _sha256_bytes(before_bytes) if before_bytes is not None else None,
        "after_sha256": _sha256_bytes(after_bytes), "validation_errors": errs,
        "warnings": strip_warnings, "strip_warnings": strip_warnings,
        "requires_strip_confirmation": bool(strip_warnings), "unified_diff": diff,
        "can_apply": not errs, "route_semantics_note": ROUTE_SEMANTICS_NOTE, "separation_note": SEPARATION_NOTE,
    }


def apply_profile_update(
    lib_dir: Path, proposed_profile: dict[str, Any], *,
    roots: dict[str, Path] | None = None, current_profile_path: Path | None = None,
    expected_before_sha256: Any = _UNSET, confirm: bool = False,
    confirm_strip_warnings: bool = False, backup_dir: Path | None = None,
) -> dict[str, Any]:
    """Atomically apply validated `agc-profile/v1` edit with SHA freshness and strip-warning guards."""
    if not confirm:
        raise AgcBlockedError("CONFIRMATION_REQUIRED", detail="Explicit confirm=True (--confirm) is required to update profile.")
    lib_res = Path(lib_dir).resolve()
    with _library_write_lock(lib_res):
        prev = preview_profile_update(lib_res, proposed_profile, roots=roots, current_profile_path=current_profile_path)
        if prev["validation_errors"]:
            raise AgcBlockedError(str(prev["validation_errors"][0]["code"]), validation_errors=prev["validation_errors"])
        if expected_before_sha256 is not _UNSET and prev["before_sha256"] != expected_before_sha256:
            raise AgcBlockedError("STALE_PROFILE", expected_before_sha256=expected_before_sha256, actual_before_sha256=prev["before_sha256"])
        if prev["strip_warnings"] and not confirm_strip_warnings:
            raise AgcBlockedError("NON_OVERRIDABLE_STRIP_CONFIRMATION_REQUIRED", warnings=prev["strip_warnings"])
        target = Path(prev["profile_path"])
        bid = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{os.urandom(4).hex()}"
        b_dir = (Path(backup_dir) if backup_dir else lib_res / ".agc-backups" / "profile") / bid
        b_dir.mkdir(parents=True, exist_ok=True)
        orig_bytes = target.read_bytes() if target.is_file() else None
        if orig_bytes is not None:
            _atomic_write_bytes(b_dir / "original.json", orig_bytes)
        _atomic_write_json(b_dir / "meta.json", {
            "backup_id": bid, "profile_path": str(target),
            "before_sha256": prev["before_sha256"], "after_sha256": prev["after_sha256"],
            "created_at_utc": _utc_now_iso(), "strip_confirmed": bool(confirm_strip_warnings),
        })
        _atomic_write_json(target, proposed_profile)
        return {
            "status": "APPLIED", "is_authorization_or_pass": False, "profile_path": str(target),
            "before_sha256": prev["before_sha256"], "after_sha256": prev["after_sha256"],
            "backup_id": bid, "backup_path": str(b_dir), "strip_warnings": prev["strip_warnings"],
            "route_semantics_note": ROUTE_SEMANTICS_NOTE,
        }
