"""Eight deterministic Zero-AI structural checks for agc-workflow-graph/v1."""
from __future__ import annotations

from collections import deque
import hashlib
from pathlib import Path
from typing import Any

from .resolver import normalize_harness, sha256_file
from .workflow_checks_graph import (
    build_adj,
    check_branches,
    check_loops,
    check_missing_refs,
    check_reachability,
    issue,
)
from .workflow_graph import GENERATED_MARKER_RE, canonical_graph_sha256, normalize_workflow_graph, resolve_trusted_file
from .workflow_render import render_workflow_markdown

VALIDATION_SCHEMA = "agc-workflow-validation/v1"
ALL_CHECK_CODES = (
    "MISSING_REF", "UNBOUNDED_LOOP", "CIRCULAR_SKILL_DEPENDENCY", "UNREACHABLE_NODE",
    "MISSING_BRANCH", "DUPLICATE_NAME", "NON_OVERRIDABLE_CONFLICT", "CAPABILITY_MISMATCH", "STALE_GRAPH",
)
_ABORT_OUTCOMES = frozenset({"abort", "blocked"})


def _check_duplicates(
    graph: dict[str, Any], catalog: dict[str, Any] | None, errors: list[dict[str, Any]], skipped: list[str]
) -> None:
    seen: set[str] = set()
    for node in graph["nodes"]:
        if node["id"] in seen:
            errors.append(issue("DUPLICATE_NAME", f"Duplicate node id '{node['id']}'.", node_id=node["id"]))
        seen.add(node["id"])
    starts = [n["id"] for n in graph["nodes"] if n["type"] == "start"]
    if len(starts) > 1:
        errors.append(issue("DUPLICATE_NAME", f"Multiple start nodes declared: {starts}.", start_nodes=starts))
    if catalog is None:
        skipped.append("DUPLICATE_NAME_CATALOG")
        return
    _check_catalog_collisions(graph, catalog.get("workflows", {}), errors)


def _check_catalog_collisions(graph: dict[str, Any], wfs: dict[str, Any], errors: list[dict[str, Any]]) -> None:
    wid = graph["workflow_id"]
    if graph.get("is_new") and wid in wfs:
        errors.append(issue("DUPLICATE_NAME", f"Workflow id '{wid}' already exists in catalog.", workflow_id=wid))
    elif wid in wfs and graph.get("source_path") and wfs[wid].get("path"):
        if Path(graph["source_path"]).resolve().parent != Path(str(wfs[wid]["path"])).resolve().parent:
            errors.append(issue("DUPLICATE_NAME", f"Workflow id '{wid}' collides with another catalog workflow path.", workflow_id=wid))
    for other_id, other in wfs.items():
        if other_id != wid and str(other.get("name", "")).strip().lower() == graph["name"].strip().lower():
            errors.append(issue("DUPLICATE_NAME", f"Workflow name '{graph['name']}' collides with '{other_id}'.", colliding_id=other_id))


def _can_bypass_gate(
    start_id: str, gate_id: str, normal_ends: set[str], adj: dict[str, list[dict[str, Any]]]
) -> bool:
    if gate_id == start_id:
        return False
    seen, q = {start_id}, deque([start_id])
    while q:
        for edge in adj.get(q.popleft(), ()):
            nxt = edge["to"]
            if nxt != gate_id and nxt not in seen:
                seen.add(nxt)
                q.append(nxt)
    return bool(seen & normal_ends)


def _required_gates(
    graph: dict[str, Any], cat_wf: dict[str, Any], prof: dict[str, Any], baseline: dict[str, Any] | None
) -> set[str]:
    gates = (
        set(graph.get("required_gates", []))
        | set(cat_wf.get("required_gates", []))
        | set(prof.get("required_gates", []))
        | set(prof.get("non_overridable_gates", []))
    )
    if baseline:
        gates |= {n["id"] for n in baseline["nodes"] if n["type"] == "review_gate" and n.get("non_overridable")}
    return gates


def _check_required_gate_integrity(
    node_map: dict[str, dict[str, Any]], req_gates: set[str], baseline: dict[str, Any] | None,
    errors: list[dict[str, Any]],
) -> None:
    base_protected = {
        n["id"] for n in (baseline["nodes"] if baseline else [])
        if n["type"] == "review_gate" and n.get("non_overridable")
    }
    for gid in sorted(req_gates):
        node = node_map.get(gid)
        if node is None:
            errors.append(issue("NON_OVERRIDABLE_CONFLICT", f"Required non_overridable gate '{gid}' is missing.", gate_id=gid))
        elif node["type"] != "review_gate":
            errors.append(issue("NON_OVERRIDABLE_CONFLICT", f"Protected gate '{gid}' downgraded from review_gate to '{node['type']}'.", gate_id=gid))
        elif gid in base_protected and not node.get("non_overridable"):
            errors.append(issue("NON_OVERRIDABLE_CONFLICT", f"Cannot clear non_overridable flag on protected gate '{gid}'.", gate_id=gid))


def _check_gate_bypasses(graph: dict[str, Any], req_gates: set[str], errors: list[dict[str, Any]]) -> None:
    starts = [n["id"] for n in graph["nodes"] if n["type"] == "start"]
    normal_ends = {n["id"] for n in graph["nodes"] if n["type"] == "end" and (n.get("outcome") or "").lower() not in _ABORT_OUTCOMES}
    if not starts or not normal_ends:
        return
    adj = build_adj(graph["edges"])
    for node in graph["nodes"]:
        if node["type"] == "review_gate" and (node.get("non_overridable") or node["id"] in req_gates):
            if _can_bypass_gate(starts[0], node["id"], normal_ends, adj):
                errors.append(issue("NON_OVERRIDABLE_CONFLICT", f"Normal end reachable bypassing non_overridable gate '{node['id']}'.", gate_id=node["id"]))


def _is_protected_workflow(cat_wf: dict[str, Any], prof: dict[str, Any], baseline: dict[str, Any] | None) -> bool:
    return bool(cat_wf.get("non_overridable") or prof.get("non_overridable") or (baseline and baseline.get("non_overridable")))


def _check_non_overridable(
    graph: dict[str, Any], catalog: dict[str, Any] | None, profile: dict[str, Any] | None,
    baseline: dict[str, Any] | None, errors: list[dict[str, Any]], skipped: list[str],
) -> None:
    if catalog is None and profile is None and baseline is None:
        skipped.append("NON_OVERRIDABLE_CONFLICT_POLICY")
    cat_wf = (catalog or {}).get("workflows", {}).get(graph["workflow_id"], {})
    prof = profile or {}
    if _is_protected_workflow(cat_wf, prof, baseline) and not graph.get("non_overridable"):
        errors.append(issue("NON_OVERRIDABLE_CONFLICT", "Cannot disable non_overridable on a protected workflow."))
    node_map = {n["id"]: n for n in graph["nodes"]}
    ref_skills = {n["ref_id"] for n in graph["nodes"] if n["type"] == "skill_ref" and n.get("ref_id")}
    req_gates = _required_gates(graph, cat_wf, prof, baseline)
    _check_required_gate_integrity(node_map, req_gates, baseline, errors)
    for sk in sorted(set(prof.get("required_skills", [])) - ref_skills):
        errors.append(issue("NON_OVERRIDABLE_CONFLICT", f"Profile-required skill '{sk}' is missing.", skill=sk))
    _check_gate_bypasses(graph, req_gates, errors)


def _harness_set(items: list[str]) -> set[str]:
    return {h for raw in items if (h := normalize_harness(raw))}


def _missing_tools(req: list[str], tools_set: set[str] | None) -> list[str]:
    return [] if tools_set is None else [t for t in req if t not in tools_set]


def _harness_conflict(allowed: set[str], norm_h: str | None, wf_h: set[str]) -> bool:
    return bool(allowed) and (bool(norm_h and norm_h not in allowed) or bool(wf_h and not (wf_h & allowed)))


def _check_node_caps(
    node: dict[str, Any], norm_h: str | None, wf_h: set[str],
    tools_set: set[str] | None, skills: dict[str, Any], errors: list[dict[str, Any]],
) -> None:
    if _harness_conflict(_harness_set(node.get("required_harnesses", [])), norm_h, wf_h):
        errors.append(issue("CAPABILITY_MISMATCH", f"Node '{node['id']}' harness mismatch.", node_id=node["id"]))
    if miss := _missing_tools(node.get("required_tools", []), tools_set):
        errors.append(issue("CAPABILITY_MISMATCH", f"Node '{node['id']}' missing tools: {miss}.", node_id=node["id"], missing_tools=miss))
    ref = node.get("ref_id")
    if node["type"] == "skill_ref" and ref in skills:
        if _harness_conflict(_harness_set(skills[ref].get("compatible_harnesses", [])), norm_h, wf_h):
            errors.append(issue("CAPABILITY_MISMATCH", f"Skill '{ref}' harness incompatibility.", node_id=node["id"], skill=ref))


def _check_capabilities(
    graph: dict[str, Any], catalog: dict[str, Any] | None,
    expected_harness: str | None, available_tools: list[str] | set[str] | None, errors: list[dict[str, Any]],
) -> None:
    norm_h = normalize_harness(expected_harness)
    wf_h = _harness_set(graph.get("required_harnesses", []))
    tools_set = set(available_tools) if available_tools is not None else None
    if norm_h and wf_h and norm_h not in wf_h:
        errors.append(issue("CAPABILITY_MISMATCH", f"Workflow incompatible with harness '{norm_h}'."))
    if miss := _missing_tools(graph.get("required_tools", []), tools_set):
        errors.append(issue("CAPABILITY_MISMATCH", f"Workflow missing required tools: {miss}.", missing_tools=miss))
    skills = (catalog or {}).get("skills", {})
    for node in graph["nodes"]:
        _check_node_caps(node, norm_h, wf_h, tools_set, skills, errors)


def _check_compiled_md(
    graph: dict[str, Any], src_path: Path, trusted_roots: dict[str, Path] | None, errors: list[dict[str, Any]]
) -> None:
    raw_md = src_path.parent / "SKILL.md"
    md_path = resolve_trusted_file(str(raw_md), trusted_roots) if trusted_roots else raw_md
    if not md_path.is_file():
        return
    md_bytes = md_path.read_bytes()
    match = GENERATED_MARKER_RE.search(md_bytes.decode("utf-8", errors="replace"))
    if not match or match.group("sha").lower() != canonical_graph_sha256(graph):
        errors.append(issue("STALE_GRAPH", "Compiled SKILL.md provenance marker is missing or mismatched."))
    expected_md_sha = hashlib.sha256(render_workflow_markdown(graph).encode("utf-8")).hexdigest()
    if hashlib.sha256(md_bytes).hexdigest() != expected_md_sha:
        errors.append(issue("STALE_GRAPH", "Compiled SKILL.md content differs from deterministic render."))


def _check_source_refs(graph: dict[str, Any], src_path: Path, live_sha: str, errors: list[dict[str, Any]]) -> None:
    src_str = str(src_path)
    for node in graph["nodes"]:
        sref = node.get("source_ref")
        if sref and sref.get("sha256") and sref.get("file") == src_str and sref["sha256"] != live_sha:
            errors.append(issue("STALE_GRAPH", f"Node '{node['id']}' source_ref SHA-256 is stale.", node_id=node["id"]))
    for edge in graph["edges"]:
        sref = edge.get("source_ref")
        if sref and sref.get("sha256") and sref.get("file") == src_str and sref["sha256"] != live_sha:
            errors.append(issue("STALE_GRAPH", f"Edge '{edge['from']}' -> '{edge['to']}' source_ref SHA-256 is stale."))


def _resolve_stale_source(
    graph: dict[str, Any], source_file: Path | str | None, trusted_roots: dict[str, Path] | None
) -> Path | None:
    if source_file is None and not graph.get("is_new") and graph.get("source_path") and trusted_roots:
        source_file = resolve_trusted_file(str(graph["source_path"]), trusted_roots)
    if source_file is None:
        return None
    return resolve_trusted_file(str(source_file), trusted_roots) if trusted_roots else Path(source_file)


def _check_staleness(
    graph: dict[str, Any], source_file: Path | str | None, expected_sha: str | None,
    trusted_roots: dict[str, Path] | None, check_compiled_md: bool,
    errors: list[dict[str, Any]], skipped: list[str],
) -> None:
    if graph.get("stale") or graph.get("compiled_markdown_stale"):
        errors.append(issue("STALE_GRAPH", "Workflow graph is marked stale relative to its source artifact."))
    src_path = _resolve_stale_source(graph, source_file, trusted_roots)
    if src_path is None:
        skipped.append("STALE_GRAPH_SOURCE")
        return
    if not src_path.is_file():
        errors.append(issue("STALE_GRAPH", f"Authoritative source file missing: {src_path}."))
        return
    live_sha = sha256_file(src_path)
    if expected_sha and expected_sha != live_sha:
        errors.append(issue("STALE_GRAPH", "Source SHA-256 differs from expected_source_sha256.", expected_sha256=expected_sha, actual_sha256=live_sha))
    if graph.get("source_sha256") and graph["source_sha256"] != live_sha:
        errors.append(issue("STALE_GRAPH", "Recorded source_sha256 differs from on-disk source file.", recorded_sha256=graph["source_sha256"], actual_sha256=live_sha))
    _check_source_refs(graph, src_path, live_sha, errors)
    if check_compiled_md and graph["authority_mode"] == "structured_ssot" and src_path.name == "workflow.graph.json":
        _check_compiled_md(graph, src_path, trusted_roots, errors)


def validate_workflow_graph(
    graph: dict[str, Any], *, catalog: dict[str, Any] | None = None, profile: dict[str, Any] | None = None,
    baseline_graph: dict[str, Any] | None = None, trusted_roots: dict[str, Path] | None = None,
    source_file: Path | str | None = None, expected_source_sha256: str | None = None,
    expected_harness: str | None = None, available_tools: list[str] | set[str] | None = None,
    check_compiled_md: bool = True,
) -> dict[str, Any]:
    """Run all 8 deterministic structural checks (plus CIRCULAR_SKILL_DEPENDENCY) with zero AI."""
    norm = normalize_workflow_graph(graph)
    node_map = {n["id"]: n for n in norm["nodes"]}
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = list(norm.get("parse_warnings", []))
    skipped: list[str] = []
    check_missing_refs(norm, set(node_map), catalog, profile, trusted_roots, errors, skipped)
    check_loops(norm, node_map, catalog, errors, skipped)
    check_reachability(norm, node_map, errors)
    check_branches(norm, errors)
    _check_duplicates(norm, catalog, errors, skipped)
    _check_non_overridable(norm, catalog, profile, baseline_graph, errors, skipped)
    _check_capabilities(norm, catalog, expected_harness, available_tools, errors)
    _check_staleness(norm, source_file, expected_source_sha256, trusted_roots, check_compiled_md, errors, skipped)
    by_code: dict[str, int] = {}
    for err in errors:
        by_code[err["code"]] = by_code.get(err["code"], 0) + 1
    valid, partial = not errors, bool(skipped)
    return {
        "schema": VALIDATION_SCHEMA, "status": "INVALID" if not valid else ("VALID_PARTIAL" if partial else "VALID"),
        "valid": valid, "partial": partial, "is_authorization_or_pass": False, "workflow_id": norm["workflow_id"],
        "checks_run": list(ALL_CHECK_CODES), "checks_skipped": skipped, "errors": errors, "warnings": warnings,
        "summary": {"error_count": len(errors), "warning_count": len(warnings), "by_code": by_code},
    }
