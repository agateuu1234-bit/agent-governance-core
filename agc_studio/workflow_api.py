"""Studio backend HTTP handlers for Workflow Designer Manual Foundation (no UI edits)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from agc_core.resolver import AgcBlockedError
from agc_core.workflow_checks import validate_workflow_graph
from agc_core.workflow_compiler import preview_structured_workflow_save, save_structured_workflow
from agc_core.workflow_graph import load_workflow_context, normalize_workflow_graph, resolve_trusted_file
from agc_core.workflow_parser import load_workflow_flowchart


def _opt_str(body: dict[str, Any], key: str) -> str | None:
    val = body.get(key)
    if val is None:
        return None
    if not isinstance(val, str):
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail=f"Field '{key}' must be a string.")
    return val.strip() or None


def _opt_bool(body: dict[str, Any], key: str, default: bool = False) -> bool:
    if key not in body:
        return default
    val = body[key]
    if not isinstance(val, bool):
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail=f"Field '{key}' must be a boolean.")
    return val


def _opt_str_list(body: dict[str, Any], key: str) -> list[str] | None:
    if key not in body or body[key] is None:
        return None
    val = body[key]
    if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail=f"Field '{key}' must be a list of strings.")
    return [x.strip() for x in val if x.strip()]


def _req_graph(body: dict[str, Any]) -> dict[str, Any]:
    raw = body.get("graph")
    if not isinstance(raw, dict):
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail="Field 'graph' must be a JSON object.")
    return raw


def _confine_candidate_paths(graph: dict[str, Any], roots: dict[str, Path]) -> None:
    if graph.get("source_path"):
        resolve_trusted_file(str(graph["source_path"]), roots)
    for item in (*graph["nodes"], *graph["edges"]):
        sref = item.get("source_ref")
        if isinstance(sref, dict) and sref.get("file"):
            resolve_trusted_file(str(sref["file"]), roots)


def handle_get_workflow_flowchart(
    lib_dir: Path,
    roots: dict[str, Path],
    workflow_id: str,
    *,
    profile_path: Path | None = None,
    query: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    """Return a workflow's agc-workflow-graph/v1 flowchart plus live 8-check validation."""
    q = query or {}
    expected_sha = (q.get("expected_source_sha256", [""])[0] or "").strip() or None
    expected_harness = (q.get("harness", [""])[0] or "").strip() or None
    tools_csv = (q.get("tools", [""])[0] or "").strip()
    available_tools = [t.strip() for t in tools_csv.split(",") if t.strip()] if tools_csv else None

    ctx = load_workflow_context(lib_dir, roots, profile_path=profile_path)
    graph = load_workflow_flowchart(
        lib_dir, roots, workflow_id, profile_path=profile_path, expected_source_sha256=expected_sha
    )
    validation = validate_workflow_graph(
        graph,
        catalog=ctx["catalog"],
        profile=ctx["profile"],
        trusted_roots=roots,
        source_file=graph.get("source_path"),
        expected_source_sha256=expected_sha,
        expected_harness=expected_harness,
        available_tools=available_tools,
    )
    stale = bool(graph.get("stale")) or any(e["code"] == "STALE_GRAPH" for e in validation["errors"])
    return {
        "status": "OK",
        "is_authorization_or_pass": False,
        "workflow_id": graph["workflow_id"],
        "authority_mode": graph["authority_mode"],
        "lossless_editable": graph["lossless_editable"],
        "stale": stale,
        "flowchart": graph,
        "validation": validation,
    }


def handle_post_workflow_validate(
    lib_dir: Path, roots: dict[str, Path], body: dict[str, Any], *, profile_path: Path | None = None
) -> dict[str, Any]:
    """Read-only validation of a candidate agc-workflow-graph/v1 payload against live catalog/profile."""
    norm = normalize_workflow_graph(_req_graph(body))
    _confine_candidate_paths(norm, roots)
    ctx = load_workflow_context(lib_dir, roots, profile_path=profile_path)
    src_file = resolve_trusted_file(str(norm["source_path"]), roots) if norm.get("source_path") else None
    validation = validate_workflow_graph(
        norm,
        catalog=ctx["catalog"],
        profile=ctx["profile"],
        trusted_roots=roots,
        source_file=src_file,
        expected_source_sha256=_opt_str(body, "expected_source_sha256"),
        expected_harness=_opt_str(body, "harness"),
        available_tools=_opt_str_list(body, "available_tools"),
    )
    return {
        "status": "OK",
        "is_authorization_or_pass": False,
        "validation": validation,
    }


def handle_post_workflow_render_diff(
    lib_dir: Path, roots: dict[str, Path], body: dict[str, Any], *, profile_path: Path | None = None
) -> dict[str, Any]:
    """Read-only diff preview and validation for creating/updating a structured_ssot workflow."""
    register = _opt_bool(body, "register_in_catalog", True)
    return preview_structured_workflow_save(
        lib_dir,
        roots,
        _req_graph(body),
        profile_path=profile_path,
        register_in_catalog=register,
        expected_source_sha256=_opt_str(body, "expected_source_sha256"),
        expected_harness=_opt_str(body, "harness"),
        available_tools=_opt_str_list(body, "available_tools"),
    )


def handle_post_workflow_save(
    lib_dir: Path, roots: dict[str, Path], body: dict[str, Any], *, profile_path: Path | None = None
) -> dict[str, Any]:
    """Atomically save a validated structured_ssot workflow and register it in catalog.json."""
    register = _opt_bool(body, "register_in_catalog", True)
    if not register:
        raise AgcBlockedError(
            "INVALID_REQUEST_BODY",
            code=2,
            detail="Studio workflow saves must register in catalog.json (register_in_catalog=true).",
        )
    return save_structured_workflow(
        lib_dir,
        roots,
        _req_graph(body),
        profile_path=profile_path,
        register_in_catalog=True,
        expected_source_sha256=_opt_str(body, "expected_source_sha256"),
        expected_harness=_opt_str(body, "harness"),
        available_tools=_opt_str_list(body, "available_tools"),
    )
