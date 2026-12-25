"""Track E1 shared semantic extraction engine (refactor, NL workflow, conflict hints)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from .ai_adapter import invoke_ai_min
from .ai_proposal import validate_ai_diff_proposal
from .analytics import analyze_trace
from .resolver import AgcBlockedError, sha256_file
from .workflow_checks import validate_workflow_graph
from .workflow_graph import load_workflow_context, normalize_workflow_graph, resolve_trusted_file

PROMPT_VERSION = "agc-e1-v1"
_HEX64 = frozenset("0123456789abcdefABCDEF")
_REFACTOR_KEYS = frozenset({"catalog_proposal", "profile_proposal", "split_proposals", "merge_proposals", "findings", "unknowns", "summary"})
_WORKFLOW_KEYS = frozenset({"workflow_id", "name", "description", "nodes", "edges", "undefined_branches", "parse_warnings"})
_CONFLICT_KEYS = frozenset({"hints", "summary"})
TASK_SPECS: dict[str, dict[str, Any]] = {
    "refactor": {"schema_id": "agc-ai-refactor-proposal/v1", "instruction": "Propose catalog/profile bindings, new-file split proposals (never overwrite existing MD), cited findings, unknowns, and advisory merge_proposals.", "allowed_keys": _REFACTOR_KEYS},
    "extract-workflow": {"schema_id": "agc-ai-workflow-extract/v1", "instruction": "Extract workflow nodes, edges, and unstated undefined_branches with complete 1-indexed source_ref {file, line, end_line, sha256}. Never invent missing branches.", "allowed_keys": _WORKFLOW_KEYS},
    "conflict-hints": {"schema_id": "agc-ai-conflict-hints/v1", "instruction": "Identify rule precedence or contradiction hints with verified evidence_refs {file, line, end_line, sha256}.", "allowed_keys": _CONFLICT_KEYS},
    "root-cause": {"schema_id": "agc-ai-root-cause/v1", "instruction": "Provide advisory root-cause hypotheses for each M/U check. Never reclassify M/U or emit PASS.", "allowed_keys": frozenset({"hypotheses", "summary", "overrides_deterministic_verdict", "is_authorization_or_pass", "verdict"})},
    "optimize-prompt": {"schema_id": "agc-ai-prompt-optimization/v1", "instruction": "Propose minimal improved text for the target doc addressing specific M/U checks. Never override deterministic verdicts or emit PASS.", "allowed_keys": frozenset({"proposed_content", "rationale", "addressed_checks", "overrides_deterministic_verdict", "is_authorization_or_pass", "verdict"})},
}


def load_confined_docs(doc_paths: list[Path | str], trusted_roots: dict[str, Path]) -> tuple[list[dict[str, str]], dict[str, dict[str, Any]]]:
    """Read trusted-root documents and build metadata map for line/SHA citation validation."""
    docs: list[dict[str, str]] = []
    meta: dict[str, dict[str, Any]] = {}
    for raw_p in doc_paths:
        target = resolve_trusted_file(str(raw_p), trusted_roots)
        if not target.is_file():
            raise AgcBlockedError("DOC_NOT_FOUND", code=1, path=str(raw_p))
        text = target.read_text(encoding="utf-8")
        sha = sha256_file(target)
        lines = max(1, len(text.splitlines()))
        rel = next((str(target.relative_to(r.resolve())) for r in trusted_roots.values() if target.is_relative_to(r.resolve())), target.name)
        docs.append({"rel_path": rel, "content": text, "sha256": sha})
        info = {"canonical": str(target), "rel_path": rel, "line_count": lines, "sha256": sha}
        meta[str(target)] = info
        meta[rel] = info
        meta[str(raw_p)] = info
    return docs, meta


def _is_hex64(val: Any) -> bool:
    return isinstance(val, str) and len(val) == 64 and all(ch in _HEX64 for ch in val)


def _check_source_lines(ref: dict[str, Any], info: dict[str, Any]) -> tuple[int, int]:
    line, end_line = ref.get("line"), ref.get("end_line")
    if isinstance(line, bool) or not isinstance(line, int) or isinstance(end_line, bool) or not isinstance(end_line, int):
        raise AgcBlockedError("INVALID_AI_SOURCE_REF", code=2, detail="source_ref requires integer 'line' and 'end_line'.")
    if line < 1 or end_line < line or end_line > info["line_count"]:
        raise AgcBlockedError("INVALID_AI_SOURCE_REF", code=2, detail=f"Line range {line}-{end_line} out of bounds (1-{info['line_count']}).")
    return line, end_line


def verify_source_ref(ref: Any, meta_map: dict[str, dict[str, Any]], *, single_source: dict[str, Any] | None = None) -> dict[str, Any]:
    """Strictly require and validate complete file:line:end_line:sha256 source_ref."""
    if not isinstance(ref, dict):
        raise AgcBlockedError("INVALID_AI_SOURCE_REF", code=2, detail="source_ref must be an object.")
    f_val = ref.get("file")
    if not isinstance(f_val, str) or not f_val.strip():
        raise AgcBlockedError("INVALID_AI_SOURCE_REF", code=2, detail="source_ref requires non-empty 'file'.")
    info = single_source if (single_source and f_val in {single_source["canonical"], single_source["rel_path"]}) else meta_map.get(f_val)
    if info is None:
        raise AgcBlockedError("INVALID_AI_SOURCE_REF", code=2, detail=f"Cited file not in input scope: {f_val!r}")
    line, end_line = _check_source_lines(ref, info)
    sha = ref.get("sha256")
    if not _is_hex64(sha) or sha.lower() != info["sha256"].lower():
        raise AgcBlockedError("INVALID_AI_SOURCE_REF", code=2, detail="source_ref requires 64-hex sha256 matching live file.")
    return {"file": info["canonical"], "line": line, "end_line": end_line, "sha256": info["sha256"]}


def run_semantic_extraction(
    *, task_kind: str, schema_id: str, allowed_keys: frozenset[str], instruction: str,
    documents: list[dict[str, str]], trusted_roots: dict[str, Path], ai_opt_in: bool = False,
    backend: str = "omp", model: str = "default", cache_dir: Path | None = None,
    cache_hmac_key: bytes | str | None = None, endpoint: str | None = None,
    allow_remote_http: bool = False, backend_fn: Callable[[dict[str, Any]], Any] | None = None,
    isolation_mode: str = "single_doc", expected_plan_digest: str | None = None,
    prompt_version: str = PROMPT_VERSION, allow_test_callable: bool = True,
) -> dict[str, Any]:
    """Shared E1/E3 semantic extraction gateway wrapping invoke_ai_min."""
    return invoke_ai_min(
        ai_opt_in=ai_opt_in, backend=backend, model=model, task_kind=task_kind,
        prompt_version=prompt_version, schema_id=schema_id, allowed_keys=allowed_keys,
        documents=documents, instruction=instruction, isolation_mode=isolation_mode,
        cache_dir=cache_dir, cache_hmac_key=cache_hmac_key, endpoint=endpoint,
        allow_remote_http=allow_remote_http, backend_fn=backend_fn,
        expected_plan_digest=expected_plan_digest, allow_test_callable=allow_test_callable,
        trusted_roots=trusted_roots,
    )


def _validate_cited_items(items: Any, meta_map: dict[str, dict[str, Any]], label: str) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        return []
    out: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            raise AgcBlockedError("AI_SCHEMA_VIOLATION", code=2, detail=f"{label} entries must be objects.")
        refs = item.get("evidence_refs")
        if not isinstance(refs, list) or not refs:
            raise AgcBlockedError("INVALID_AI_SOURCE_REF", code=2, detail=f"{label} entry missing evidence_refs.")
        v_refs = [verify_source_ref(r, meta_map) for r in refs]
        out.append({**item, "evidence_refs": v_refs, "provenance": "ai_inferred", "advisory_only": True, "is_authorization_or_pass": False})
    return out


def _build_refactor_proposals(
    data: dict[str, Any], lib_res: Path, profile_path: Path | None, trusted_roots: dict[str, Path],
) -> list[dict[str, Any]]:
    proposals: list[dict[str, Any]] = []
    cat_prop = data.get("catalog_proposal")
    if isinstance(cat_prop, dict):
        cp = lib_res / "catalog.json"
        raw_prop = {
            "target_path": str(cp), "target_policy": "refactor_binding",
            "expected_before_sha256": sha256_file(cp) if cp.is_file() else None,
            "proposed_content": json.dumps(cat_prop, indent=2, ensure_ascii=False) + "\n",
        }
        proposals.append({"proposal": raw_prop, "validation": validate_ai_diff_proposal(raw_prop, trusted_roots=trusted_roots, lib_dir=lib_res, profile_path=profile_path)})
    prof_prop = data.get("profile_proposal")
    if isinstance(prof_prop, dict):
        pp = Path(profile_path) if profile_path else (lib_res / "profile.json")
        raw_prop = {
            "target_path": str(pp), "target_policy": "refactor_binding",
            "expected_before_sha256": sha256_file(pp) if pp.is_file() else None,
            "proposed_content": json.dumps(prof_prop, indent=2, ensure_ascii=False) + "\n",
        }
        proposals.append({"proposal": raw_prop, "validation": validate_ai_diff_proposal(raw_prop, trusted_roots=trusted_roots, lib_dir=lib_res, profile_path=pp)})
    for sp in (data.get("split_proposals") or []):
        if not isinstance(sp, dict) or not isinstance(sp.get("target_path"), str) or not isinstance(sp.get("proposed_content"), str):
            raise AgcBlockedError("AI_SCHEMA_VIOLATION", code=2, detail="Invalid split_proposal entry.")
        target = resolve_trusted_file(sp["target_path"], trusted_roots)
        if target.exists():
            raise AgcBlockedError("PROSE_MUTATION_BLOCKED", code=1, path=str(target), detail="Refactor cannot overwrite existing Markdown prose.")
        raw_prop = {"target_path": str(target), "target_policy": "refactor_binding", "create_only": True, "expected_before_sha256": None, "proposed_content": sp["proposed_content"]}
        proposals.append({"proposal": raw_prop, "validation": validate_ai_diff_proposal(raw_prop, trusted_roots=trusted_roots, lib_dir=lib_res, profile_path=profile_path)})
    return proposals


def _run_task(
    task_kind: str, documents: list[dict[str, str]], trusted_roots: dict[str, Path], **kw: Any,
) -> dict[str, Any]:
    spec = TASK_SPECS[task_kind]
    return run_semantic_extraction(
        task_kind=task_kind, schema_id=spec["schema_id"], allowed_keys=spec["allowed_keys"],
        instruction=spec["instruction"], documents=documents, trusted_roots=trusted_roots, **kw,
    )


def propose_governance_refactor(
    lib_dir: Path, doc_paths: list[Path | str], *, roots: dict[str, Path] | None = None,
    profile_path: Path | None = None, ai_opt_in: bool = False, backend: str = "omp",
    model: str = "default", cache_dir: Path | None = None, cache_hmac_key: bytes | str | None = None,
    backend_fn: Callable[[dict[str, Any]], Any] | None = None, endpoint: str | None = None,
    allow_remote_http: bool = False, isolation_mode: str = "single_doc",
    expected_plan_digest: str | None = None, allow_test_callable: bool = True,
) -> dict[str, Any]:
    """Generate diff-only onboarding/refactor proposals without mutating user Markdown prose."""
    lib_res, t_roots = Path(lib_dir).resolve(), roots or {"library": Path(lib_dir).resolve()}
    docs, meta_map = load_confined_docs(doc_paths, t_roots)
    res = _run_task(
        "refactor", docs, t_roots, ai_opt_in=ai_opt_in, backend=backend, model=model,
        cache_dir=cache_dir, cache_hmac_key=cache_hmac_key, endpoint=endpoint,
        allow_remote_http=allow_remote_http, backend_fn=backend_fn, isolation_mode=isolation_mode,
        expected_plan_digest=expected_plan_digest, allow_test_callable=allow_test_callable,
    )
    data = res["data"]
    findings = _validate_cited_items(data.get("findings") or [], meta_map, "findings")
    merges = [{**m, "provenance": "ai_inferred", "advisory_only": True} for m in (data.get("merge_proposals") or []) if isinstance(m, dict)]
    proposals = _build_refactor_proposals(data, lib_res, profile_path, t_roots)
    return {
        "schema": "agc-ai-refactor-proposal/v1", "provenance": "ai_inferred", "advisory_only": True,
        "is_authorization_or_pass": False, "cache_hit": res["cache_hit"], "cache_authenticated": res["cache_authenticated"],
        "ai_calls_made": res["ai_calls_made"], "summary": str(data.get("summary") or ""),
        "findings": findings, "unknowns": list(data.get("unknowns") or []), "merge_proposals": merges,
        "proposals": proposals, "all_valid": all(p["validation"]["valid"] for p in proposals),
    }


def _observed_layer(observed_trace: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(observed_trace, dict):
        return {"status": "not_provided", "is_authorization_or_pass": False}
    schema = observed_trace.get("schema")
    if schema == "agc-analytics-report/v1":
        rep, ev_count = observed_trace, len(observed_trace.get("opportunities") or [])
    elif schema == "agc-trace/v1":
        rep, ev_count = analyze_trace(observed_trace), len(observed_trace.get("events") or [])
    else:
        return {"status": "unknown_format", "is_authorization_or_pass": False}
    return {
        "status": "available", "event_count": ev_count,
        "matched_stages": [s.get("stage") for s in (rep.get("stages") or []) if isinstance(s, dict)],
        "counts": (rep.get("summary") or {}).get("counts") or {}, "is_authorization_or_pass": False,
    }


def _build_layers(
    graph: dict[str, Any], lib_res: Path, t_roots: dict[str, Path], profile_path: Path | None,
    resolved_state: dict[str, Any] | None, observed_trace: dict[str, Any] | None,
) -> dict[str, Any]:
    if resolved_state is not None:
        if not isinstance(resolved_state, dict) or resolved_state.get("schema") != "agc-state/v1":
            raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail="resolved_state must be an agc-state/v1 object.")
    has_cat = (lib_res / "catalog.json").is_file()
    if resolved_state is not None or has_cat:
        ctx = load_workflow_context(lib_res, t_roots, profile_path=profile_path) if has_cat else {"catalog": {"workflows": {}}, "profile": {}}
        resolved_layer = {
            "status": "available", "catalog_matched": graph["workflow_id"] in ctx["catalog"]["workflows"],
            "profile_id": ctx["profile"].get("profile_id"),
            "resolved_state_present": resolved_state is not None,
            "is_authorization_or_pass": False,
        }
    else:
        resolved_layer = {"status": "not_provided", "is_authorization_or_pass": False}
    return {"declared": graph, "resolved": resolved_layer, "observed": _observed_layer(observed_trace)}


def _stamp_workflow_elements(data: dict[str, Any], wf_info: dict[str, Any], meta_map: dict[str, dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    nodes: list[dict[str, Any]] = []
    for n in (data.get("nodes") or []):
        if not isinstance(n, dict):
            raise AgcBlockedError("AI_SCHEMA_VIOLATION", code=2, detail="Workflow node must be an object.")
        nodes.append({**n, "provenance": "ai_inferred", "source_ref": verify_source_ref(n.get("source_ref"), meta_map, single_source=wf_info)})
    edges: list[dict[str, Any]] = []
    for e in (data.get("edges") or []):
        if not isinstance(e, dict):
            raise AgcBlockedError("AI_SCHEMA_VIOLATION", code=2, detail="Workflow edge must be an object.")
        edges.append({**e, "provenance": "ai_inferred", "source_ref": verify_source_ref(e.get("source_ref"), meta_map, single_source=wf_info)})
    undef: list[dict[str, Any]] = []
    for ub in (data.get("undefined_branches") or []):
        if not isinstance(ub, dict):
            raise AgcBlockedError("AI_SCHEMA_VIOLATION", code=2, detail="undefined_branches entry must be an object.")
        undef.append({**ub, "needs_confirmation": True, "provenance": "ai_inferred", "source_ref": verify_source_ref(ub.get("source_ref"), meta_map, single_source=wf_info)})
    return nodes, edges, undef


def extract_nl_workflow_flowchart(
    lib_dir: Path, workflow_path: Path | str, *, roots: dict[str, Path] | None = None,
    profile_path: Path | None = None, observed_trace: dict[str, Any] | None = None,
    resolved_state: dict[str, Any] | None = None, expected_source_sha256: str | None = None,
    ai_opt_in: bool = False, backend: str = "omp", model: str = "default",
    cache_dir: Path | None = None, cache_hmac_key: bytes | str | None = None,
    backend_fn: Callable[[dict[str, Any]], Any] | None = None, endpoint: str | None = None,
    allow_remote_http: bool = False, expected_plan_digest: str | None = None,
    allow_test_callable: bool = True,
) -> dict[str, Any]:
    """Extract an ai_inferred agc-workflow-graph/v1 with 3 layers and deterministic 8-check validation."""
    lib_res = Path(lib_dir).resolve()
    t_roots = roots or {"library": lib_res}
    docs, meta_map = load_confined_docs([workflow_path], t_roots)
    wf_info = meta_map[docs[0]["rel_path"]]
    res = _run_task(
        "extract-workflow", docs, t_roots, ai_opt_in=ai_opt_in, backend=backend, model=model,
        cache_dir=cache_dir, cache_hmac_key=cache_hmac_key, endpoint=endpoint,
        allow_remote_http=allow_remote_http, backend_fn=backend_fn, isolation_mode="single_doc",
        expected_plan_digest=expected_plan_digest, allow_test_callable=allow_test_callable,
    )
    data = res["data"]
    nodes, edges, undef = _stamp_workflow_elements(data, wf_info, meta_map)
    raw_graph = {
        "schema": "agc-workflow-graph/v1", "workflow_id": str(data.get("workflow_id") or Path(wf_info["canonical"]).stem),
        "name": str(data.get("name") or Path(wf_info["canonical"]).stem), "description": str(data.get("description") or ""),
        "authority_mode": "derived_from_markdown", "lossless_editable": False,
        "source_path": wf_info["canonical"], "source_sha256": wf_info["sha256"],
        "nodes": nodes, "edges": edges, "undefined_branches": undef, "parse_warnings": list(data.get("parse_warnings") or []),
    }
    norm = normalize_workflow_graph(raw_graph)
    has_cat = (lib_res / "catalog.json").is_file()
    ctx = load_workflow_context(lib_res, t_roots, profile_path=profile_path) if has_cat else {"catalog": None, "profile": None}
    validation = validate_workflow_graph(
        norm, catalog=ctx["catalog"], profile=ctx["profile"], trusted_roots=t_roots,
        source_file=wf_info["canonical"], expected_source_sha256=expected_source_sha256, check_compiled_md=False,
    )
    stale = any(e["code"] == "STALE_GRAPH" for e in validation["errors"])
    return {
        "schema": "agc-ai-workflow-extract/v1", "provenance": "ai_inferred", "advisory_only": True,
        "is_authorization_or_pass": False, "cache_hit": res["cache_hit"], "cache_authenticated": res["cache_authenticated"],
        "ai_calls_made": res["ai_calls_made"], "stale": stale, "full_validation": not validation["checks_skipped"],
        "layers": _build_layers(norm, lib_res, t_roots, profile_path, resolved_state, observed_trace),
        "graph": norm, "validation": validation,
    }


def reload_derived_workflow_extract(
    persisted_extract: dict[str, Any], *, trusted_roots: dict[str, Path],
    lib_dir: Path | None = None, profile_path: Path | None = None,
) -> dict[str, Any]:
    """Zero-AI reload recomputing STALE_GRAPH staleness against live disk SHA-256."""
    graph = normalize_workflow_graph(persisted_extract.get("graph"))
    src = resolve_trusted_file(str(graph.get("source_path") or ""), trusted_roots)
    has_cat = bool(lib_dir and (Path(lib_dir) / "catalog.json").is_file())
    ctx = load_workflow_context(Path(lib_dir).resolve(), trusted_roots, profile_path=profile_path) if has_cat else {"catalog": None, "profile": None}
    validation = validate_workflow_graph(
        graph, catalog=ctx["catalog"], profile=ctx["profile"], trusted_roots=trusted_roots,
        source_file=src, check_compiled_md=False,
    )
    stale = any(e["code"] == "STALE_GRAPH" for e in validation["errors"])
    if stale:
        graph["stale"] = True
    layers = dict(persisted_extract.get("layers") or {})
    layers["declared"] = graph
    return {
        **persisted_extract, "stale": stale, "full_validation": not validation["checks_skipped"],
        "layers": layers, "graph": graph, "validation": validation, "ai_calls_made": 0, "is_authorization_or_pass": False,
    }


def detect_ai_conflict_hints(
    lib_dir: Path, doc_paths: list[Path | str], *, roots: dict[str, Path] | None = None,
    ai_opt_in: bool = False, backend: str = "omp", model: str = "default",
    cache_dir: Path | None = None, cache_hmac_key: bytes | str | None = None,
    backend_fn: Callable[[dict[str, Any]], Any] | None = None, endpoint: str | None = None,
    allow_remote_http: bool = False, isolation_mode: str = "single_doc",
    expected_plan_digest: str | None = None, allow_test_callable: bool = True,
) -> dict[str, Any]:
    """Surface advisory ai_inferred rule/precedence conflict hints with verified citations."""
    lib_res = Path(lib_dir).resolve()
    t_roots = roots or {"library": lib_res}
    docs, meta_map = load_confined_docs(doc_paths, t_roots)
    res = _run_task(
        "conflict-hints", docs, t_roots, ai_opt_in=ai_opt_in, backend=backend, model=model,
        cache_dir=cache_dir, cache_hmac_key=cache_hmac_key, endpoint=endpoint,
        allow_remote_http=allow_remote_http, backend_fn=backend_fn, isolation_mode=isolation_mode,
        expected_plan_digest=expected_plan_digest, allow_test_callable=allow_test_callable,
    )
    hints = _validate_cited_items(res["data"].get("hints") or [], meta_map, "hints")
    return {
        "schema": "agc-ai-conflict-hints/v1", "provenance": "ai_inferred", "advisory_only": True,
        "is_authorization_or_pass": False, "cache_hit": res["cache_hit"], "cache_authenticated": res["cache_authenticated"],
        "ai_calls_made": res["ai_calls_made"], "hints": hints, "summary": str(res["data"].get("summary") or ""),
    }
