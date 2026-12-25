"""CLI subcommands for optional AI-min (`agc ai ...`) and deterministic A/B (`agc benchmark ...`)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .ai_adapter import plan_ai_call
from .optimizer_benchmark import (
    analyze_miss_root_cause,
    build_optimize_docs,
    build_root_cause_docs,
    compare_ab_benchmark,
    propose_prompt_optimization,
)
from .resolver import AgcBlockedError
from .semantic_extract import (
    PROMPT_VERSION,
    TASK_SPECS,
    detect_ai_conflict_hints,
    extract_nl_workflow_flowchart,
    load_confined_docs,
    propose_governance_refactor,
)

_TASK_CHOICES = tuple(TASK_SPECS.keys())
_BACKEND_CHOICES = ("omp", "codex", "local_http")
_ISO_CHOICES = ("single_doc", "multi_file")


def _flatten_paths(raw: list[list[Path]] | None) -> list[Path]:
    out: list[Path] = []
    for grp in (raw or []):
        out.extend(grp)
    return out


def _read_json_obj(path: Path, label: str) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AgcBlockedError("IO_ERROR", code=1, detail=f"Failed reading {label} JSON {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail=f"{label} must be a JSON object.")
    return data


def _add_common_ai_flags(sp: argparse.ArgumentParser, *, include_opt_in: bool = True) -> None:
    if include_opt_in:
        sp.add_argument("--ai", action="store_true", help="Explicit opt-in required to invoke AI backend.")
    sp.add_argument("--backend", choices=_BACKEND_CHOICES, default="omp")
    sp.add_argument("--model", default="default")
    sp.add_argument("--cache-dir", type=Path, default=None)
    sp.add_argument("--endpoint", default=None)
    sp.add_argument("--allow-remote-http", action="store_true")
    sp.add_argument("--isolation-mode", choices=_ISO_CHOICES, default="single_doc")
    if include_opt_in:
        sp.add_argument("--expected-plan-digest", default=None)


def register_ai_benchmark_subcommands(sub: Any, subparser_factory: Any) -> None:
    """Register `agc ai ...` and `agc benchmark ...` subcommand trees."""
    p_ai = sub.add_parser("ai", help="Optional AI-min governance intelligence commands (default OFF).")
    ai_sub = p_ai.add_subparsers(dest="ai_cmd", required=True, parser_class=subparser_factory)

    p_plan = ai_sub.add_parser("plan", help="Read-only pre-call scope, cache, and quota summary.")
    p_plan.add_argument("--task", choices=_TASK_CHOICES, required=True)
    p_plan.add_argument("--input", dest="inputs", action="append", nargs="+", type=Path, default=[])
    p_plan.add_argument("--report", type=Path, default=None)
    p_plan.add_argument("--target", type=Path, default=None)
    _add_common_ai_flags(p_plan, include_opt_in=False)

    p_wf = ai_sub.add_parser("extract-workflow", help="Extract NL workflow flowchart (ai_inferred, single_doc).")
    p_wf.add_argument("--source", type=Path, required=True)
    p_wf.add_argument("--trace", type=Path, default=None)
    _add_common_ai_flags(p_wf)

    for cmd_name, help_txt in (("refactor", "Propose diff-only onboarding/refactor bindings."), ("conflict-hints", "Surface advisory ai_inferred rule conflict hints.")):
        sp = ai_sub.add_parser(cmd_name, help=help_txt)
        sp.add_argument("--doc", dest="docs", action="append", nargs="+", type=Path, required=True)
        _add_common_ai_flags(sp)

    p_rc = ai_sub.add_parser("root-cause", help="Advisory miss/unknown root-cause hypotheses.")
    p_rc.add_argument("--report", type=Path, required=True)
    p_rc.add_argument("--doc", dest="docs", action="append", nargs="+", type=Path, default=[])
    _add_common_ai_flags(p_rc)

    p_opt = ai_sub.add_parser("optimize-prompt", help="Diff-only prompt optimization proposal.")
    p_opt.add_argument("--report", type=Path, required=True)
    p_opt.add_argument("--target", type=Path, required=True)
    _add_common_ai_flags(p_opt)

    p_bm = sub.add_parser("benchmark", help="Pure deterministic fixed-case A/B benchmark commands.")
    bm_sub = p_bm.add_subparsers(dest="benchmark_cmd", required=True, parser_class=subparser_factory)
    p_cmp = bm_sub.add_parser("compare", help="Compare baseline vs candidate fixed-case benchmark bundles.")
    p_cmp.add_argument("--baseline", type=Path, required=True)
    p_cmp.add_argument("--candidate", type=Path, required=True)
    p_cmp.add_argument("--cases", type=Path, default=None)
    p_cmp.add_argument("--out", type=Path, default=None)


def _trusted_roots(lib_res: Path | None, roots: dict[str, Path]) -> tuple[Path, dict[str, Path]]:
    if roots:
        return lib_res or next(iter(roots.values())), roots
    cwd = Path.cwd().resolve()
    return cwd, {"workspace": cwd}


def _plan_documents(args: argparse.Namespace, t_roots: dict[str, Path]) -> list[dict[str, str]]:
    inputs = _flatten_paths(args.inputs)
    if args.task == "root-cause" and args.report is not None:
        docs, _, _, _ = build_root_cause_docs(_read_json_obj(args.report, "analyze report"), inputs, t_roots)
        return docs
    if args.task == "optimize-prompt" and args.report is not None and args.target is not None:
        docs, _ = build_optimize_docs(_read_json_obj(args.report, "root-cause report"), args.target, t_roots)
        return docs
    if not inputs:
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail="Provide --input paths (or --report/--target for E3 tasks).")
    docs, _ = load_confined_docs(inputs, t_roots)
    return docs


def run_ai_cmd(args: argparse.Namespace, lib_res: Path | None, roots: dict[str, Path], profile_path: Path | None) -> tuple[int, dict[str, Any]]:
    """Dispatch `agc ai ...` subcommands with fail-closed AI_OPT_IN_REQUIRED gating."""
    eff_lib, t_roots = _trusted_roots(lib_res, roots)
    ac = args.ai_cmd
    if ac == "plan":
        spec = TASK_SPECS[args.task]
        return 0, plan_ai_call(
            backend=args.backend, model=args.model, task_kind=args.task, prompt_version=PROMPT_VERSION,
            schema_id=spec["schema_id"], documents=_plan_documents(args, t_roots), instruction=spec["instruction"],
            isolation_mode=args.isolation_mode, cache_dir=args.cache_dir, endpoint=args.endpoint, ai_opt_in=False,
        )
    if not bool(args.ai):
        raise AgcBlockedError("AI_OPT_IN_REQUIRED", code=1, detail="Pass --ai to explicitly opt in to AI invocation.")
    common: dict[str, Any] = {
        "ai_opt_in": True, "backend": args.backend, "model": args.model, "cache_dir": args.cache_dir,
        "endpoint": args.endpoint, "allow_remote_http": bool(args.allow_remote_http),
        "expected_plan_digest": args.expected_plan_digest, "allow_test_callable": False,
    }
    if ac == "extract-workflow":
        obs = _read_json_obj(args.trace, "trace") if args.trace else None
        return 0, extract_nl_workflow_flowchart(eff_lib, args.source, roots=t_roots, profile_path=profile_path, observed_trace=obs, **common)
    if ac == "refactor":
        return 0, propose_governance_refactor(eff_lib, _flatten_paths(args.docs), roots=t_roots, profile_path=profile_path, isolation_mode=args.isolation_mode, **common)
    if ac == "conflict-hints":
        return 0, detect_ai_conflict_hints(eff_lib, _flatten_paths(args.docs), roots=t_roots, isolation_mode=args.isolation_mode, **common)
    rep = _read_json_obj(args.report, "analyze report")
    if ac == "root-cause":
        return 0, analyze_miss_root_cause(rep, _flatten_paths(args.docs), trusted_roots=t_roots, isolation_mode=args.isolation_mode, **common)
    return 0, propose_prompt_optimization(rep, args.target, trusted_roots=t_roots, lib_dir=lib_res, profile_path=profile_path, **common)


def run_benchmark_cmd(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    """Dispatch `agc benchmark compare` without requiring --library."""
    baseline = _read_json_obj(args.baseline, "baseline")
    candidate = _read_json_obj(args.candidate, "candidate")
    manifest: list[dict[str, Any]] | None = None
    if args.cases is not None:
        raw = json.loads(args.cases.read_text(encoding="utf-8"))
        manifest = raw.get("cases") if isinstance(raw, dict) else raw
    res = compare_ab_benchmark(baseline, candidate, cases=manifest)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(res, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0, res
