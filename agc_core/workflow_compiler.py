"""Structured workflow compiler, diff preview, and transactional multi-file saver."""
from __future__ import annotations

from datetime import datetime, timezone
import difflib
import hashlib
import json
import os
from pathlib import Path
import shutil
from typing import Any
import uuid

from .resolver import AgcBlockedError, resolve_safe_path, sha256_file
from .skills_manager import _library_write_lock
from .workflow_checks import validate_workflow_graph
from .workflow_graph import (
    load_workflow_context,
    normalize_workflow_graph,
    resolve_trusted_file,
    validate_workflow_id,
)
from .workflow_render import render_workflow_markdown

__all__ = [
    "preview_structured_workflow_save",
    "render_workflow_markdown",
    "save_structured_workflow",
]


def _unified_diff(old_text: str, new_text: str, label: str) -> str:
    return "".join(
        difflib.unified_diff(
            old_text.splitlines(keepends=True),
            new_text.splitlines(keepends=True),
            fromfile=f"a/{label}",
            tofile=f"b/{label}",
        )
    )


def _validate_candidate_paths(graph: dict[str, Any], roots: dict[str, Path]) -> None:
    if graph.get("source_path"):
        resolve_trusted_file(str(graph["source_path"]), roots)
    for item in (*graph["nodes"], *graph["edges"]):
        sref = item.get("source_ref")
        if isinstance(sref, dict) and sref.get("file"):
            resolve_trusted_file(str(sref["file"]), roots)


def _build_catalog_entry(graph: dict[str, Any], cat_schema: str, wf_id: str) -> dict[str, Any]:
    req_skills = list(dict.fromkeys(
        n["ref_id"] for n in graph["nodes"] if n["type"] == "skill_ref" and n.get("ref_id")
    ))
    kind = graph.get("kind") or ("domain-workflow" if cat_schema == "agc-catalog/v1" else "workflow")
    if cat_schema == "agc-catalog/v1" and kind not in {"domain-workflow", "default-workflow"}:
        kind = "domain-workflow"
    entry: dict[str, Any] = {
        "name": wf_id,
        "version": graph.get("version") or "0.1.0",
        "kind": kind,
        "domains": graph.get("domains") or ["general"],
        "work_classes": graph.get("work_classes") or ["development", "mixed"],
        "required_skills": req_skills,
        "source_root": "library",
        "rel_path": f"workflows/{wf_id}/SKILL.md",
    }
    if graph.get("non_overridable"):
        entry["non_overridable"] = True
    if graph.get("required_gates"):
        entry["required_gates"] = list(graph["required_gates"])
    return entry


def _prepare_catalog_json(
    raw_catalog: dict[str, Any], cat_schema: str, graph: dict[str, Any], wf_id: str, register: bool
) -> tuple[str, str, bool]:
    cat_copy = json.loads(json.dumps(raw_catalog))
    old_text = json.dumps(raw_catalog, indent=2) + "\n"
    if not register:
        return old_text, old_text, False
    workflows = cat_copy.get("workflows")
    if not isinstance(workflows, list):
        workflows = []
        cat_copy["workflows"] = workflows
    entry = _build_catalog_entry(graph, cat_schema, wf_id)
    for idx, item in enumerate(workflows):
        if isinstance(item, dict) and item.get("name") == wf_id:
            merged = dict(item)
            merged.update(entry)
            workflows[idx] = merged
            break
    else:
        workflows.append(entry)
    new_text = json.dumps(cat_copy, indent=2) + "\n"
    return old_text, new_text, new_text != old_text


def _prepare_save_plan(
    lib_dir: Path,
    roots: dict[str, Path],
    raw_graph: dict[str, Any],
    *,
    profile_path: Path | None = None,
    register_in_catalog: bool = True,
    expected_source_sha256: str | None = None,
    expected_harness: str | None = None,
    available_tools: list[str] | set[str] | None = None,
) -> dict[str, Any]:
    norm = normalize_workflow_graph(raw_graph)
    _validate_candidate_paths(norm, roots)
    wf_id = validate_workflow_id(norm["workflow_id"])
    ctx = load_workflow_context(lib_dir, roots, profile_path=profile_path)
    workflows = ctx["catalog"]["workflows"]
    graph_path = resolve_safe_path(lib_dir, f"workflows/{wf_id}/workflow.graph.json")
    md_path = resolve_safe_path(lib_dir, f"workflows/{wf_id}/SKILL.md")
    cat_path = resolve_safe_path(lib_dir, "catalog.json")

    graph_exists = graph_path.is_file()
    md_exists = md_path.is_file()
    if (wf_id in workflows or md_exists) and not graph_exists:
        raise AgcBlockedError(
            "READ_ONLY_DERIVED_WORKFLOW",
            code=1,
            workflow_id=wf_id,
            detail="Existing Markdown workflow is read-only SSOT; cannot overwrite directly.",
        )

    baseline_graph: dict[str, Any] | None = None
    actual_sha: str | None = None
    if graph_exists:
        actual_sha = sha256_file(graph_path)
        if expected_source_sha256 and expected_source_sha256 != actual_sha:
            raise AgcBlockedError(
                "STALE_GRAPH",
                code=1,
                workflow_id=wf_id,
                expected_sha256=expected_source_sha256,
                actual_sha256=actual_sha,
            )
        baseline_graph = normalize_workflow_graph(json.loads(graph_path.read_text(encoding="utf-8")))

    norm["authority_mode"] = "structured_ssot"
    norm["lossless_editable"] = True
    norm["source_path"] = str(graph_path)
    norm.pop("source_sha256", None)
    norm["source_sha256"] = None
    norm.pop("compiled_markdown_stale", None)
    norm.pop("stale", None)
    if not graph_exists:
        norm["is_new"] = True

    old_graph_text = graph_path.read_text(encoding="utf-8") if graph_exists else ""
    new_graph_obj = {k: v for k, v in norm.items() if k not in {"is_new", "source_sha256"}}
    new_graph_text = json.dumps(new_graph_obj, indent=2, sort_keys=True) + "\n"
    old_md_text = md_path.read_text(encoding="utf-8") if md_exists else ""
    new_md_text = render_workflow_markdown(new_graph_obj)
    old_cat_text, new_cat_text, cat_changed = _prepare_catalog_json(
        ctx["raw_catalog"], ctx["catalog_schema"], new_graph_obj, wf_id, register_in_catalog
    )
    validation = validate_workflow_graph(
        norm,
        catalog=ctx["catalog"],
        profile=ctx["profile"],
        baseline_graph=baseline_graph,
        trusted_roots=roots,
        source_file=graph_path if graph_exists else None,
        expected_source_sha256=expected_source_sha256 if graph_exists else None,
        expected_harness=expected_harness,
        available_tools=available_tools,
        check_compiled_md=False,
    )
    return {
        "workflow_id": wf_id,
        "graph_path": graph_path,
        "md_path": md_path,
        "cat_path": cat_path,
        "graph_exists": graph_exists,
        "md_exists": md_exists,
        "cat_changed": cat_changed,
        "new_graph_text": new_graph_text,
        "new_md_text": new_md_text,
        "new_cat_text": new_cat_text,
        "diffs": {
            "workflow.graph.json": _unified_diff(old_graph_text, new_graph_text, f"workflows/{wf_id}/workflow.graph.json"),
            "SKILL.md": _unified_diff(old_md_text, new_md_text, f"workflows/{wf_id}/SKILL.md"),
            "catalog.json": _unified_diff(old_cat_text, new_cat_text, "catalog.json") if cat_changed else "",
        },
        "validation": validation,
        "graph": new_graph_obj,
        "rendered_markdown": new_md_text,
        "previous_sha256": actual_sha,
    }


def preview_structured_workflow_save(
    lib_dir: Path,
    roots: dict[str, Path],
    graph: dict[str, Any],
    *,
    profile_path: Path | None = None,
    register_in_catalog: bool = True,
    expected_source_sha256: str | None = None,
    expected_harness: str | None = None,
    available_tools: list[str] | set[str] | None = None,
) -> dict[str, Any]:
    """Read-only diff preview and validation for creating/updating a structured_ssot workflow."""
    plan = _prepare_save_plan(
        lib_dir, roots, graph,
        profile_path=profile_path,
        register_in_catalog=register_in_catalog,
        expected_source_sha256=expected_source_sha256,
        expected_harness=expected_harness,
        available_tools=available_tools,
    )
    return {
        "status": "PREVIEW",
        "is_authorization_or_pass": False,
        "workflow_id": plan["workflow_id"],
        "authority_mode": "structured_ssot",
        "lossless_editable": True,
        "paths": {
            "graph": str(plan["graph_path"]),
            "markdown": str(plan["md_path"]),
            "catalog": str(plan["cat_path"]) if plan["cat_changed"] else None,
        },
        "diffs": plan["diffs"],
        "rendered_markdown": plan["rendered_markdown"],
        "validation": plan["validation"],
        "previous_source_sha256": plan["previous_sha256"],
        "new_source_sha256": hashlib.sha256(plan["new_graph_text"].encode("utf-8")).hexdigest(),
    }


def _rollback_applied(
    applied: list[tuple[Path, Path | None]],
    staged: list[tuple[Path, Path, Path | None]],
    current_tmp: Path | None,
) -> list[str]:
    rollback_errors: list[str] = []
    for target, bak_path in reversed(applied):
        try:
            if bak_path is not None and bak_path.is_file():
                shutil.copy2(bak_path, target)
            elif target.exists():
                target.unlink()
        except OSError as r_exc:
            rollback_errors.append(f"{target}: {r_exc}")
    if current_tmp is not None and current_tmp.exists():
        current_tmp.unlink(missing_ok=True)
    for _, tmp, _ in staged:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
    return rollback_errors


def _apply_atomic_bundle(
    writes: list[tuple[Path, str, bool]], backup_dir: Path | None
) -> None:
    staged: list[tuple[Path, Path, Path | None]] = []
    applied: list[tuple[Path, Path | None]] = []
    current_tmp: Path | None = None
    try:
        for target, content, existed in writes:
            target.parent.mkdir(parents=True, exist_ok=True)
            current_tmp = target.parent / f".{target.name}.{uuid.uuid4().hex}.tmp"
            current_tmp.write_text(content, encoding="utf-8")
            bak_path: Path | None = None
            if existed and backup_dir is not None:
                backup_dir.mkdir(parents=True, exist_ok=True)
                bak_path = backup_dir / target.name
                shutil.copy2(target, bak_path)
            staged.append((target, current_tmp, bak_path))
            current_tmp = None
        for target, tmp, bak_path in staged:
            os.replace(tmp, target)
            applied.append((target, bak_path))
    except OSError as exc:
        rollback_errors = _rollback_applied(applied, staged, current_tmp)
        raise AgcBlockedError(
            "STATE_IO_ERROR",
            code=1,
            detail=f"Multi-file save failed: {exc}",
            backup_dir=str(backup_dir) if backup_dir else None,
            rollback_errors=rollback_errors,
        ) from exc


def save_structured_workflow(
    lib_dir: Path,
    roots: dict[str, Path],
    graph: dict[str, Any],
    *,
    profile_path: Path | None = None,
    register_in_catalog: bool = True,
    expected_source_sha256: str | None = None,
    expected_harness: str | None = None,
    available_tools: list[str] | set[str] | None = None,
) -> dict[str, Any]:
    """Atomically save a validated structured_ssot workflow with lock, backup, and rollback."""
    with _library_write_lock(lib_dir):
        plan = _prepare_save_plan(
            lib_dir, roots, graph,
            profile_path=profile_path,
            register_in_catalog=register_in_catalog,
            expected_source_sha256=expected_source_sha256,
            expected_harness=expected_harness,
            available_tools=available_tools,
        )
        if not plan["validation"]["valid"]:
            raise AgcBlockedError(
                "WORKFLOW_VALIDATION_FAILED",
                code=2,
                workflow_id=plan["workflow_id"],
                validation=plan["validation"],
            )
        writes: list[tuple[Path, str, bool]] = [
            (plan["graph_path"], plan["new_graph_text"], plan["graph_exists"]),
            (plan["md_path"], plan["new_md_text"], plan["md_exists"]),
        ]
        if plan["cat_changed"]:
            writes.append((plan["cat_path"], plan["new_cat_text"], plan["cat_path"].is_file()))
        any_existing = any(ex for _, _, ex in writes)
        rev_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
        backup_dir = (lib_dir / ".agc-backups" / "workflows" / plan["workflow_id"] / rev_id) if any_existing else None
        _apply_atomic_bundle(writes, backup_dir)
        return {
            "status": "SAVED",
            "is_authorization_or_pass": False,
            "workflow_id": plan["workflow_id"],
            "authority_mode": "structured_ssot",
            "lossless_editable": True,
            "paths": {
                "graph": str(plan["graph_path"]),
                "markdown": str(plan["md_path"]),
                "catalog": str(plan["cat_path"]) if plan["cat_changed"] else None,
            },
            "source_sha256": sha256_file(plan["graph_path"]),
            "markdown_sha256": sha256_file(plan["md_path"]),
            "backup_dir": str(backup_dir) if backup_dir else None,
            "validation": plan["validation"],
        }
