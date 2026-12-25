"""Studio backend HTTP handlers for AI-min, E1 semantic extraction, and E3 benchmark APIs."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from agc_core.ai_adapter import plan_ai_call
from agc_core.ai_proposal import validate_ai_diff_proposal
from agc_core.optimizer_benchmark import (
    analyze_miss_root_cause,
    build_optimize_docs,
    build_root_cause_docs,
    compare_ab_benchmark,
    propose_prompt_optimization,
)
from agc_core.resolver import AgcBlockedError, resolve_safe_path
from agc_core.semantic_extract import (
    PROMPT_VERSION,
    TASK_SPECS,
    detect_ai_conflict_hints,
    extract_nl_workflow_flowchart,
    load_confined_docs,
    propose_governance_refactor,
)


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


def _str_list(body: dict[str, Any], key: str) -> list[str]:
    val = body.get(key)
    if val is None:
        return []
    if not isinstance(val, list) or not all(isinstance(x, str) and x.strip() for x in val):
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail=f"Field '{key}' must be a list of non-empty strings.")
    return [x.strip() for x in val]


def _resolve_cache_dir(cfg: Any, roots: dict[str, Path], body: dict[str, Any]) -> Path | None:
    raw = _opt_str(body, "cache_dir")
    if raw:
        p = Path(raw)
        if ".." in p.parts:
            raise AgcBlockedError("PATH_TRAVERSAL_BLOCKED", code=1, path=raw)
        if p.is_absolute():
            for root in roots.values():
                root_res = root.resolve()
                if p.is_relative_to(root_res):
                    return resolve_safe_path(root_res, p.relative_to(root_res).as_posix())
            raise AgcBlockedError("PATH_TRAVERSAL_BLOCKED", code=1, detail="cache_dir escapes trusted roots.")
        return resolve_safe_path(next(iter(roots.values())), raw)
    return getattr(cfg, "ai_cache_dir", None)


def _select_backend(cfg: Any, body: dict[str, Any]) -> tuple[str, Any, bool]:
    req_backend = _opt_str(body, "backend")
    injected = getattr(cfg, "ai_backend_fn", None)
    if req_backend == "callable":
        if not callable(injected):
            raise AgcBlockedError("AI_ISOLATION_UNVERIFIED", code=1, detail="callable backend requires server-injected ai_backend_fn.")
        return "callable", injected, True
    if req_backend is None and callable(injected):
        return "callable", injected, True
    return req_backend or "omp", None, False


def _plan_documents(task: str, roots: dict[str, Path], body: dict[str, Any]) -> list[dict[str, str]]:
    if task == "root-cause" and isinstance(body.get("report"), dict):
        docs, _, _, _ = build_root_cause_docs(body["report"], _str_list(body, "docs") or _str_list(body, "inputs"), roots)
        return docs
    if task == "optimize-prompt" and isinstance(body.get("report"), dict) and _opt_str(body, "target"):
        docs, _ = build_optimize_docs(body["report"], str(_opt_str(body, "target")), roots)
        return docs
    inputs = _str_list(body, "inputs") or _str_list(body, "docs")
    if not inputs and task == "extract-workflow" and _opt_str(body, "source"):
        inputs = [str(_opt_str(body, "source"))]
    if not inputs:
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail="Field 'inputs' must be a non-empty list.")
    docs, _ = load_confined_docs(inputs, roots)
    return docs


def handle_post_ai_plan(cfg: Any, lib_dir: Path, roots: dict[str, Path], body: dict[str, Any]) -> dict[str, Any]:
    """Read-only `POST /api/ai/plan` using identical task specs & documents as propose."""
    task = _opt_str(body, "task")
    if task not in TASK_SPECS:
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail=f"Invalid task: {task!r}")
    spec = TASK_SPECS[task]
    backend, _, _ = _select_backend(cfg, body)
    return plan_ai_call(
        backend=backend, model=_opt_str(body, "model") or "default", task_kind=task,
        prompt_version=PROMPT_VERSION, schema_id=spec["schema_id"],
        documents=_plan_documents(task, roots, body), instruction=spec["instruction"],
        isolation_mode=_opt_str(body, "isolation_mode") or "single_doc",
        cache_dir=_resolve_cache_dir(cfg, roots, body), endpoint=_opt_str(body, "endpoint"),
        ai_opt_in=bool(body.get("ai_opt_in") is True),
    )


def handle_post_ai_validate_proposal(cfg: Any, lib_dir: Path, roots: dict[str, Path], body: dict[str, Any]) -> dict[str, Any]:
    """Read-only `POST /api/ai/validate-proposal` deterministic proposal validation."""
    proposal = body.get("proposal")
    if not isinstance(proposal, dict):
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail="Field 'proposal' must be a JSON object.")
    return validate_ai_diff_proposal(proposal, trusted_roots=roots, lib_dir=lib_dir, profile_path=cfg.profile_path)


def handle_post_benchmark_compare(body: dict[str, Any]) -> dict[str, Any]:
    """Pure deterministic `POST /api/benchmark/compare` fixed-case A/B evaluation."""
    baseline = body.get("baseline")
    candidate = body.get("candidate")
    if not isinstance(baseline, dict) or not isinstance(candidate, dict):
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail="Fields 'baseline' and 'candidate' must be JSON objects.")
    cases = body.get("cases")
    if cases is not None and not isinstance(cases, list):
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail="Field 'cases' must be a list if provided.")
    return compare_ab_benchmark(baseline, candidate, cases=cases)


def handle_post_ai_propose(cfg: Any, lib_dir: Path, roots: dict[str, Path], body: dict[str, Any]) -> dict[str, Any]:
    """Opt-in read-only `POST /api/ai/propose` returning advisory diff/structured proposals only."""
    if not _opt_bool(body, "ai_opt_in", False):
        raise AgcBlockedError("AI_OPT_IN_REQUIRED", code=1, detail="Explicit ai_opt_in=true is required.")
    task = _opt_str(body, "task")
    if task not in TASK_SPECS:
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail=f"Invalid task: {task!r}")
    backend, backend_fn, allow_callable = _select_backend(cfg, body)
    common: dict[str, Any] = {
        "ai_opt_in": True, "backend": backend, "backend_fn": backend_fn,
        "allow_test_callable": allow_callable, "model": _opt_str(body, "model") or "default",
        "cache_dir": _resolve_cache_dir(cfg, roots, body), "endpoint": _opt_str(body, "endpoint"),
        "allow_remote_http": _opt_bool(body, "allow_remote_http", False),
        "expected_plan_digest": _opt_str(body, "expected_plan_digest"),
    }
    if task == "extract-workflow":
        src = _opt_str(body, "source")
        if not src:
            raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail="Field 'source' is required.")
        obs = body.get("observed_trace") if isinstance(body.get("observed_trace"), dict) else None
        return extract_nl_workflow_flowchart(lib_dir, src, roots=roots, profile_path=cfg.profile_path, observed_trace=obs, **common)
    if task == "refactor":
        return propose_governance_refactor(lib_dir, _str_list(body, "docs"), roots=roots, profile_path=cfg.profile_path, isolation_mode=_opt_str(body, "isolation_mode") or "single_doc", **common)
    if task == "conflict-hints":
        return detect_ai_conflict_hints(lib_dir, _str_list(body, "docs"), roots=roots, isolation_mode=_opt_str(body, "isolation_mode") or "single_doc", **common)
    report = body.get("report")
    if not isinstance(report, dict):
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail="Field 'report' must be a JSON object.")
    if task == "root-cause":
        return analyze_miss_root_cause(report, _str_list(body, "docs"), trusted_roots=roots, isolation_mode=_opt_str(body, "isolation_mode") or "single_doc", **common)
    target = _opt_str(body, "target")
    if not target:
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail="Field 'target' is required.")
    return propose_prompt_optimization(report, target, trusted_roots=roots, lib_dir=lib_dir, profile_path=cfg.profile_path, **common)
