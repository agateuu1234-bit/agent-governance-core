"""Structured workflow flowchart schema (agc-workflow-graph/v1), normalizer, and context loader."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat
from typing import Any

from .resolver import ALL_WF_KINDS, AgcBlockedError, load_governance_bundle, resolve_safe_path

WORKFLOW_GRAPH_SCHEMA = "agc-workflow-graph/v1"
AUTHORITY_MODES = frozenset({"derived_from_markdown", "structured_ssot"})
NODE_TYPES = frozenset({"start", "stage", "decision", "skill_ref", "sub_workflow", "review_gate", "end"})
NODE_ROLES = frozenset({"execution", "annotation"})
EDGE_KINDS = frozenset({"sequence", "branch", "loop_back", "return", "fallback"})
PROVENANCE_VALUES = frozenset({"explicit", "inferred", "ai_inferred"})
WORKFLOW_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$")
GENERATED_MARKER_RE = re.compile(
    r"<!--\s*AGC:GENERATED_FROM\s+(?P<src>\S+)\s+sha256=(?P<sha>[0-9a-fA-F]{64})\s*-->"
)
_VOLATILE_HASH_KEYS = frozenset({
    "source_path", "source_sha256", "compiled_markdown_sha256",
    "compiled_markdown_stale", "stale", "is_new", "parse_warnings", "source_ref",
})


def validate_workflow_id(workflow_id: Any) -> str:
    """Validate a safe workflow identifier (no separators or traversal segments)."""
    if not isinstance(workflow_id, str) or not WORKFLOW_ID_RE.match(workflow_id) or ".." in workflow_id:
        raise AgcBlockedError("INVALID_WORKFLOW_ID", code=2, detail=f"Invalid workflow_id: {workflow_id!r}")
    return workflow_id


def _clean_for_hash(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _clean_for_hash(v) for k, v in obj.items() if k not in _VOLATILE_HASH_KEYS}
    if isinstance(obj, list):
        return [_clean_for_hash(v) for v in obj]
    return obj


def canonical_graph_sha256(graph: dict[str, Any]) -> str:
    """Return SHA-256 over canonical graph JSON including authority_mode & lossless_editable."""
    raw = json.dumps(_clean_for_hash(graph), sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _str_list(val: Any, field: str) -> list[str]:
    if val is None:
        return []
    if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
        raise AgcBlockedError("INVALID_WORKFLOW_GRAPH", code=2, detail=f"Field '{field}' must be a list of strings.")
    return [x.strip() for x in val if x.strip()]


def _opt_int(val: Any, field: str) -> int | None:
    if val is None:
        return None
    if isinstance(val, bool) or not isinstance(val, int):
        raise AgcBlockedError("INVALID_WORKFLOW_GRAPH", code=2, detail=f"Field '{field}' must be an integer.")
    return val


def _opt_str(val: Any) -> str | None:
    if val is None:
        return None
    if not isinstance(val, str):
        raise AgcBlockedError("INVALID_WORKFLOW_GRAPH", code=2, detail="Expected string or null field.")
    return val.strip() or None


def _require_bool(val: Any, field: str) -> bool:
    if not isinstance(val, bool):
        raise AgcBlockedError("INVALID_WORKFLOW_GRAPH", code=2, detail=f"Field '{field}' must be a boolean.")
    return val


def _require_enum(val: Any, allowed: frozenset[str], field: str) -> str:
    if val not in allowed:
        raise AgcBlockedError("INVALID_WORKFLOW_GRAPH", code=2, detail=f"Invalid {field}: {val!r}")
    return str(val)


def _normalize_source_ref(ref: Any) -> dict[str, Any] | None:
    if ref is None:
        return None
    if not isinstance(ref, dict):
        raise AgcBlockedError("INVALID_WORKFLOW_GRAPH", code=2, detail="source_ref must be an object.")
    return {
        "file": _opt_str(ref.get("file")),
        "line": _opt_int(ref.get("line"), "source_ref.line"),
        "end_line": _opt_int(ref.get("end_line"), "source_ref.end_line"),
        "sha256": _opt_str(ref.get("sha256")),
    }


def _normalize_node(raw: Any, idx: int) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise AgcBlockedError("INVALID_WORKFLOW_GRAPH", code=2, detail=f"nodes[{idx}] must be an object.")
    nid = raw.get("id")
    if not isinstance(nid, str) or not nid.strip():
        raise AgcBlockedError("INVALID_WORKFLOW_GRAPH", code=2, detail=f"nodes[{idx}].id must be a non-empty string.")
    return {
        "id": nid.strip(),
        "type": _require_enum(raw.get("type"), NODE_TYPES, "node type"),
        "role": _require_enum(raw.get("role", "execution"), NODE_ROLES, "node role"),
        "label": str(raw.get("label") or nid).strip(),
        "ref_id": _opt_str(raw.get("ref_id")),
        "max_rounds": _opt_int(raw.get("max_rounds"), f"nodes[{idx}].max_rounds"),
        "exit_condition": _opt_str(raw.get("exit_condition")),
        "non_overridable": _require_bool(raw.get("non_overridable", False), f"nodes[{idx}].non_overridable"),
        "outcome": _opt_str(raw.get("outcome")),
        "policy_refs": _str_list(raw.get("policy_refs"), f"nodes[{idx}].policy_refs"),
        "required_tools": _str_list(raw.get("required_tools"), f"nodes[{idx}].required_tools"),
        "required_harnesses": _str_list(raw.get("required_harnesses"), f"nodes[{idx}].required_harnesses"),
        "source_ref": _normalize_source_ref(raw.get("source_ref")),
        "provenance": _require_enum(raw.get("provenance", "explicit"), PROVENANCE_VALUES, "provenance"),
    }


def _normalize_edge(raw: Any, idx: int) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise AgcBlockedError("INVALID_WORKFLOW_GRAPH", code=2, detail=f"edges[{idx}] must be an object.")
    src, dst = raw.get("from"), raw.get("to")
    if not isinstance(src, str) or not src.strip() or not isinstance(dst, str) or not dst.strip():
        raise AgcBlockedError("INVALID_WORKFLOW_GRAPH", code=2, detail=f"edges[{idx}] requires 'from' and 'to'.")
    out = {
        "from": src.strip(),
        "to": dst.strip(),
        "kind": _require_enum(raw.get("kind", "sequence"), EDGE_KINDS, "edge kind"),
        "condition": _opt_str(raw.get("condition")),
        "label": _opt_str(raw.get("label")),
        "bounded": _require_bool(raw.get("bounded", False), f"edges[{idx}].bounded"),
        "max_rounds": _opt_int(raw.get("max_rounds"), f"edges[{idx}].max_rounds"),
        "exit_condition": _opt_str(raw.get("exit_condition")),
        "source_ref": _normalize_source_ref(raw.get("source_ref")),
    }
    if "provenance" in raw and raw["provenance"] is not None:
        out["provenance"] = _require_enum(raw["provenance"], PROVENANCE_VALUES, "edge provenance")
    return out


def _require_list(raw: dict[str, Any], key: str, default: list[Any] | None = None) -> list[Any]:
    val = raw.get(key, default)
    if not isinstance(val, list):
        raise AgcBlockedError("INVALID_WORKFLOW_GRAPH", code=2, detail=f"Field '{key}' must be a list.")
    return val


def normalize_workflow_graph(raw: Any) -> dict[str, Any]:
    """Validate schema/types while preserving duplicate node IDs & dangling edges for checks."""
    if not isinstance(raw, dict) or raw.get("schema") != WORKFLOW_GRAPH_SCHEMA:
        raise AgcBlockedError("INVALID_WORKFLOW_GRAPH", code=2, detail=f"Expected object with schema '{WORKFLOW_GRAPH_SCHEMA}'.")
    wf_id = validate_workflow_id(raw.get("workflow_id"))
    auth = _require_enum(raw.get("authority_mode", "structured_ssot"), AUTHORITY_MODES, "authority_mode")
    out: dict[str, Any] = {
        "schema": WORKFLOW_GRAPH_SCHEMA,
        "workflow_id": wf_id,
        "name": str(raw.get("name") or wf_id).strip(),
        "description": str(raw.get("description") or "").strip(),
        "version": str(raw.get("version") or "0.1.0").strip(),
        "kind": _require_enum(str(raw.get("kind") or "workflow").strip(), ALL_WF_KINDS, "workflow kind"),
        "domains": _str_list(raw.get("domains"), "domains"),
        "work_classes": _str_list(raw.get("work_classes"), "work_classes"),
        "authority_mode": auth,
        "layer": "declared",
        "source_path": _opt_str(raw.get("source_path")),
        "source_sha256": _opt_str(raw.get("source_sha256")),
        "lossless_editable": _require_bool(raw.get("lossless_editable", auth == "structured_ssot"), "lossless_editable"),
        "non_overridable": _require_bool(raw.get("non_overridable", False), "non_overridable"),
        "required_harnesses": _str_list(raw.get("required_harnesses"), "required_harnesses"),
        "required_tools": _str_list(raw.get("required_tools"), "required_tools"),
        "required_gates": _str_list(raw.get("required_gates"), "required_gates"),
        "policy_refs": _str_list(raw.get("policy_refs"), "policy_refs"),
        "nodes": [_normalize_node(n, i) for i, n in enumerate(_require_list(raw, "nodes"))],
        "edges": [_normalize_edge(e, i) for i, e in enumerate(_require_list(raw, "edges"))],
        "undefined_branches": list(_require_list(raw, "undefined_branches", [])),
        "parse_warnings": list(_require_list(raw, "parse_warnings", [])),
    }
    for flag in ("compiled_markdown_stale", "stale", "is_new"):
        if raw.get(flag) is True:
            out[flag] = True
    return out


def _check_confined_regular(root_res: Path, rel: Path, orig: str) -> Path:
    target = resolve_safe_path(root_res, rel.as_posix())
    raw_cand = root_res / rel
    if os.path.islink(raw_cand) and not raw_cand.exists():
        raise AgcBlockedError("UNSAFE_SYMLINK", code=1, rel_path=orig)
    if os.path.lexists(target) and not stat.S_ISREG(os.stat(target).st_mode):
        raise AgcBlockedError("PATH_TRAVERSAL_BLOCKED", code=1, detail="Not a regular file.")
    return target


def resolve_trusted_file(path_str: str, trusted_roots: dict[str, Path]) -> Path:
    """Resolve a candidate-supplied path strictly within trusted_roots (never arbitrary FS paths)."""
    if not isinstance(path_str, str) or not path_str.strip() or "\x00" in path_str:
        raise AgcBlockedError("PATH_TRAVERSAL_BLOCKED", code=1, detail="Invalid path.")
    cand = Path(path_str.strip())
    if ".." in cand.parts:
        raise AgcBlockedError("PATH_TRAVERSAL_BLOCKED", code=1, rel_path=path_str)
    if cand.is_absolute():
        for root in trusted_roots.values():
            root_res = root.resolve()
            if cand.is_relative_to(root_res):
                return _check_confined_regular(root_res, cand.relative_to(root_res), path_str)
        raise AgcBlockedError("PATH_TRAVERSAL_BLOCKED", code=1, detail=f"Path escapes trusted roots: {path_str}")
    for root in trusted_roots.values():
        target = resolve_safe_path(root, path_str.strip())
        if target.exists():
            return _check_confined_regular(root.resolve(), cand, path_str)
    return resolve_safe_path(next(iter(trusted_roots.values())), path_str.strip())


def read_optional_json(path: Path) -> dict[str, Any] | None:
    """Read a JSON object if the file exists and parses cleanly; else return None."""
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _opt_str_list_raw(data: dict[str, Any], key: str) -> list[str]:
    val = data.get(key)
    return [str(x) for x in val if isinstance(x, str)] if isinstance(val, list) else []


def load_workflow_context(
    lib_dir: Path, roots: dict[str, Path], *, profile_path: Path | None = None
) -> dict[str, Any]:
    """Load governance bundle plus raw optional non_overridable/gate metadata without changing resolver.py."""
    bundle = load_governance_bundle(lib_dir, roots, profile_path=profile_path)
    raw_cat = read_optional_json(lib_dir / "catalog.json") or {}
    raw_wf_meta = {
        e["name"].strip(): e
        for e in (raw_cat.get("workflows") or [])
        if isinstance(e, dict) and isinstance(e.get("name"), str)
    }
    workflows = {
        wid: {
            **wf,
            "non_overridable": bool(raw_wf_meta.get(wid, {}).get("non_overridable", False)),
            "required_gates": _opt_str_list_raw(raw_wf_meta.get(wid, {}), "required_gates"),
        }
        for wid, wf in bundle["workflows"].items()
    }
    raw_prof = read_optional_json(Path(bundle["profile_path"])) if bundle.get("profile_path") else None
    raw_prof = raw_prof or {}
    profile_ctx = {
        "profile_id": bundle.get("profile_id"),
        "policy_docs": bundle.get("policy_docs", []),
        "non_overridable": bool(raw_prof.get("non_overridable", False)),
        "non_overridable_gates": _opt_str_list_raw(raw_prof, "non_overridable_gates"),
        "required_gates": _opt_str_list_raw(raw_prof, "required_gates"),
        "required_skills": _opt_str_list_raw(raw_prof, "required_skills"),
    }
    return {
        "bundle": bundle,
        "catalog_schema": bundle["catalog_schema"],
        "catalog": {"workflows": workflows, "skills": bundle["skills"]},
        "profile": profile_ctx,
        "raw_catalog": raw_cat,
    }
