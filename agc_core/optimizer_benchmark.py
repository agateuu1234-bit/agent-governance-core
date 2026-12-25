"""Track E3: Miss root-cause, diff-only prompt optimizer, and fixed-case A/B benchmark."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable

from .ai_proposal import validate_ai_diff_proposal
from .analytics import _compute_counts_and_metrics
from .resolver import AgcBlockedError, sha256_file
from .semantic_extract import TASK_SPECS, load_confined_docs, run_semantic_extraction, verify_source_ref

_FORBIDDEN_OVERRIDE_KEYS = frozenset({"override_status", "reclassified_status", "new_status"})
_HEX64 = frozenset("0123456789abcdefABCDEF")
_CONTROL_KEYS = ("harness", "model", "effort", "sandbox")
_COST_KEYS = ("input_tokens", "output_tokens", "total_tokens", "tool_calls", "ai_calls")
_STATUS_KEYS = ("E", "M", "U", "NA", "AU")


def _canon_sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()


def _reject_verdict_override(data: dict[str, Any]) -> None:
    ov = data.get("overrides_deterministic_verdict")
    auth = data.get("is_authorization_or_pass")
    if (ov is not None and ov is not False) or (auth is not None and auth is not False):
        raise AgcBlockedError("AI_VERDICT_OVERRIDE_BLOCKED", code=1, detail="AI cannot override deterministic verdicts or issue authorization.")
    if str(data.get("verdict") or "").strip().upper() == "PASS":
        raise AgcBlockedError("AI_VERDICT_OVERRIDE_BLOCKED", code=1, detail="AI cannot emit PASS verdict.")


def _validate_hyp_refs(refs: Any, orig_verdicts: dict[str, str], meta_map: dict[str, dict[str, Any]]) -> list[Any]:
    out: list[Any] = []
    for r in (refs or []):
        if isinstance(r, str) and r in orig_verdicts:
            out.append(r)
        elif isinstance(r, dict):
            out.append(verify_source_ref(r, meta_map))
        else:
            raise AgcBlockedError("INVALID_AI_SOURCE_REF", code=2, detail=f"Invalid evidence_ref: {r!r}")
    return out


def _validate_one_hypothesis(h: Any, orig_verdicts: dict[str, str], meta_map: dict[str, dict[str, Any]]) -> dict[str, Any]:
    if not isinstance(h, dict):
        raise AgcBlockedError("AI_SCHEMA_VIOLATION", code=2, detail="Hypothesis must be an object.")
    _reject_verdict_override(h)
    if any(k in h for k in _FORBIDDEN_OVERRIDE_KEYS):
        raise AgcBlockedError("AI_VERDICT_OVERRIDE_BLOCKED", code=1, detail="Hypothesis attempted status reclassification.")
    cid = str(h.get("check_id") or "")
    if cid in orig_verdicts and "status" in h and h["status"] != orig_verdicts[cid]:
        raise AgcBlockedError("AI_VERDICT_OVERRIDE_BLOCKED", code=1, detail=f"Cannot reclassify check '{cid}' from {orig_verdicts[cid]} to {h['status']}.")
    v_refs = _validate_hyp_refs(h.get("evidence_refs"), orig_verdicts, meta_map)
    return {**h, "evidence_refs": v_refs, "provenance": "ai_inferred", "overrides_deterministic_verdict": False, "is_authorization_or_pass": False}


def _validate_hypotheses(raw_hyps: Any, orig_verdicts: dict[str, str], meta_map: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    if not isinstance(raw_hyps, list):
        raise AgcBlockedError("AI_SCHEMA_VIOLATION", code=2, detail="hypotheses must be a list.")
    return [_validate_one_hypothesis(h, orig_verdicts, meta_map) for h in raw_hyps]


def build_root_cause_docs(
    analyze_report: dict[str, Any], doc_paths: list[Path | str], trusted_roots: dict[str, Path],
) -> tuple[list[dict[str, str]], dict[str, dict[str, Any]], dict[str, Any], dict[str, str]]:
    """Build identical document list for both root-cause planning and invocation."""
    if not isinstance(analyze_report, dict):
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail="analyze_report must be a JSON object.")
    counts = dict((analyze_report.get("summary") or {}).get("counts") or analyze_report.get("counts") or {})
    opps = [o for o in (analyze_report.get("opportunities") or []) if isinstance(o, dict)]
    orig_verdicts = {str(o.get("check_id") or o.get("id") or f"opp-{i}"): str(o.get("status") or "") for i, o in enumerate(opps) if o.get("status") in {"M", "U"}}
    docs, meta_map = load_confined_docs(doc_paths, trusted_roots)
    rep_text = json.dumps({"counts": counts, "missed_or_unknown": orig_verdicts}, sort_keys=True, ensure_ascii=False)
    return docs + [{"rel_path": "__analyze_report__", "content": rep_text, "sha256": _canon_sha(analyze_report)}], meta_map, counts, orig_verdicts


def build_optimize_docs(
    root_cause_report: dict[str, Any], target_doc_path: Path | str, trusted_roots: dict[str, Path],
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Build identical document list for both prompt-optimization planning and invocation."""
    docs, meta_map = load_confined_docs([target_doc_path], trusted_roots)
    t_info = meta_map[docs[0]["rel_path"]]
    rc_text = json.dumps(root_cause_report, sort_keys=True, ensure_ascii=False)
    return docs + [{"rel_path": "__root_cause_report__", "content": rc_text, "sha256": _canon_sha(root_cause_report)}], t_info


def analyze_miss_root_cause(
    analyze_report: dict[str, Any], doc_paths: list[Path | str], *, trusted_roots: dict[str, Path],
    ai_opt_in: bool = False, backend: str = "omp", model: str = "default",
    cache_dir: Path | None = None, cache_hmac_key: bytes | str | None = None,
    backend_fn: Callable[[dict[str, Any]], Any] | None = None, endpoint: str | None = None,
    allow_remote_http: bool = False, isolation_mode: str = "single_doc",
    expected_plan_digest: str | None = None, allow_test_callable: bool = True,
) -> dict[str, Any]:
    """Generate advisory root-cause hypotheses for deterministic M/U checks without overriding them."""
    docs_with_rep, meta_map, counts, orig_verdicts = build_root_cause_docs(analyze_report, doc_paths, trusted_roots)
    spec = TASK_SPECS["root-cause"]
    res = run_semantic_extraction(
        task_kind="root-cause", schema_id=spec["schema_id"], allowed_keys=spec["allowed_keys"],
        instruction=spec["instruction"], documents=docs_with_rep, trusted_roots=trusted_roots,
        ai_opt_in=ai_opt_in, backend=backend, model=model, cache_dir=cache_dir,
        cache_hmac_key=cache_hmac_key, endpoint=endpoint, allow_remote_http=allow_remote_http,
        backend_fn=backend_fn, isolation_mode=isolation_mode,
        expected_plan_digest=expected_plan_digest, allow_test_callable=allow_test_callable,
    )
    data = res["data"]
    _reject_verdict_override(data)
    hypotheses = _validate_hypotheses(data.get("hypotheses") or [], orig_verdicts, meta_map)
    return {
        "schema": "agc-ai-root-cause/v1", "provenance": "ai_inferred", "advisory_only": True,
        "overrides_deterministic_verdict": False, "is_authorization_or_pass": False,
        "cache_hit": res["cache_hit"], "cache_authenticated": res["cache_authenticated"],
        "ai_calls_made": res["ai_calls_made"], "original_deterministic_counts": counts,
        "original_verdicts": orig_verdicts, "hypotheses": hypotheses, "summary": str(data.get("summary") or ""),
    }


def propose_prompt_optimization(
    root_cause_report: dict[str, Any], target_doc_path: Path | str, *, trusted_roots: dict[str, Path],
    lib_dir: Path | None = None, profile_path: Path | None = None, ai_opt_in: bool = False,
    backend: str = "omp", model: str = "default", cache_dir: Path | None = None,
    cache_hmac_key: bytes | str | None = None, backend_fn: Callable[[dict[str, Any]], Any] | None = None,
    endpoint: str | None = None, allow_remote_http: bool = False,
    expected_plan_digest: str | None = None, allow_test_callable: bool = True,
) -> dict[str, Any]:
    """Produce a diff-only candidate patch targeting an instruction doc via shared semantic_extract."""
    docs_in, t_info = build_optimize_docs(root_cause_report, target_doc_path, trusted_roots)
    spec = TASK_SPECS["optimize-prompt"]
    res = run_semantic_extraction(
        task_kind="optimize-prompt", schema_id=spec["schema_id"], allowed_keys=spec["allowed_keys"],
        instruction=spec["instruction"], documents=docs_in, trusted_roots=trusted_roots,
        ai_opt_in=ai_opt_in, backend=backend, model=model, cache_dir=cache_dir,
        cache_hmac_key=cache_hmac_key, endpoint=endpoint, allow_remote_http=allow_remote_http,
        backend_fn=backend_fn, isolation_mode="single_doc",
        expected_plan_digest=expected_plan_digest, allow_test_callable=allow_test_callable,
    )
    data = res["data"]
    _reject_verdict_override(data)
    proposed_content = data.get("proposed_content")
    if not isinstance(proposed_content, str):
        raise AgcBlockedError("AI_SCHEMA_VIOLATION", code=2, detail="proposed_content must be a string.")
    proposal = {
        "target_path": t_info["canonical"], "target_policy": "prompt_optimization",
        "expected_before_sha256": sha256_file(Path(t_info["canonical"])), "proposed_content": proposed_content,
    }
    validation = validate_ai_diff_proposal(proposal, trusted_roots=trusted_roots, lib_dir=lib_dir, profile_path=profile_path)
    return {
        "schema": "agc-ai-prompt-optimization/v1", "provenance": "ai_inferred", "advisory_only": True,
        "overrides_deterministic_verdict": False, "is_authorization_or_pass": False,
        "cache_hit": res["cache_hit"], "cache_authenticated": res["cache_authenticated"],
        "ai_calls_made": res["ai_calls_made"], "target_path": t_info["canonical"],
        "addressed_checks": list(data.get("addressed_checks") or []), "rationale": str(data.get("rationale") or ""),
        "proposal": proposal, "validation": validation, "diff": validation["diff"],
    }


def _validate_control_env(baseline_run: dict[str, Any], candidate_run: dict[str, Any]) -> dict[str, str]:
    b_env, c_env = baseline_run.get("control_env"), candidate_run.get("control_env")
    if not isinstance(b_env, dict) or not isinstance(c_env, dict):
        raise AgcBlockedError("AB_CONTROL_MISMATCH", code=2, detail="Both runs require control_env object.")
    diffs: dict[str, Any] = {}
    for k in _CONTROL_KEYS:
        bv, cv = b_env.get(k), c_env.get(k)
        if not isinstance(bv, str) or not bv.strip() or not isinstance(cv, str) or not cv.strip() or bv.strip() != cv.strip():
            diffs[k] = {"baseline": bv, "candidate": cv}
    if diffs:
        raise AgcBlockedError("AB_CONTROL_MISMATCH", code=2, diffs=diffs, detail="Control variables must be present and strictly identical.")
    return {k: b_env[k].strip() for k in _CONTROL_KEYS}


def _case_content_hash(case_obj: dict[str, Any]) -> str:
    ident = {k: case_obj[k] for k in ("case_id", "input_digest", "expected_checks", "prompt") if k in case_obj}
    recomputed = _canon_sha(ident)
    supplied = case_obj.get("case_sha256")
    if supplied is not None:
        if not isinstance(supplied, str) or len(supplied) != 64 or not all(ch in _HEX64 for ch in supplied):
            raise AgcBlockedError("AB_CASE_SET_MISMATCH", code=2, detail=f"Invalid case_sha256 for '{case_obj.get('case_id')}'.")
        if supplied.lower() != recomputed.lower():
            raise AgcBlockedError("AB_CASE_SET_MISMATCH", code=2, detail=f"Supplied case_sha256 mismatches content for '{case_obj.get('case_id')}'.")
    return recomputed


def _index_cases(raw_cases: Any, label: str) -> dict[str, tuple[str, dict[str, Any]]]:
    if not isinstance(raw_cases, list) or not raw_cases:
        raise AgcBlockedError("AB_CASE_SET_MISMATCH", code=2, detail=f"{label} cases must be a non-empty list.")
    indexed: dict[str, tuple[str, dict[str, Any]]] = {}
    for item in raw_cases:
        if not isinstance(item, dict) or not isinstance(item.get("case_id"), str) or not item["case_id"].strip():
            raise AgcBlockedError("INVALID_BENCHMARK_BUNDLE", code=2, detail=f"{label} case missing valid case_id.")
        cid = item["case_id"].strip()
        if cid in indexed:
            raise AgcBlockedError("AB_CASE_SET_MISMATCH", code=2, detail=f"Duplicate case_id '{cid}' in {label}.")
        indexed[cid] = (_case_content_hash(item), item)
    return indexed


def _nonneg_int(val: Any, field: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int) or val < 0:
        raise AgcBlockedError("INVALID_BENCHMARK_BUNDLE", code=2, detail=f"Field '{field}' must be a non-negative integer.")
    return val


def _extract_case_counts(case_obj: dict[str, Any]) -> dict[str, int]:
    raw = case_obj.get("counts") or ((case_obj.get("report") or {}).get("summary") or {}).get("counts")
    if isinstance(raw, dict):
        counts = {k: _nonneg_int(raw.get(k, 0), f"counts.{k}") for k in _STATUS_KEYS}
        derived_a = counts["E"] + counts["M"] + counts["U"]
        if "A" in raw and _nonneg_int(raw["A"], "counts.A") != derived_a:
            raise AgcBlockedError("INVALID_BENCHMARK_BUNDLE", code=2, detail="Partition invariant violated: A != E+M+U.")
        return {**counts, "A": derived_a}
    if isinstance(case_obj.get("checks"), list):
        c_map, _ = _compute_counts_and_metrics(case_obj["checks"])
        return {k: int(c_map[k]) for k in (*_STATUS_KEYS, "A")}
    st = case_obj.get("status")
    if st in _STATUS_KEYS:
        counts = {k: (1 if k == st else 0) for k in _STATUS_KEYS}
        return {**counts, "A": counts["E"] + counts["M"] + counts["U"]}
    raise AgcBlockedError("INVALID_BENCHMARK_BUNDLE", code=2, detail=f"Case '{case_obj.get('case_id')}' lacks counts/checks/status.")


def _extract_case_costs(case_obj: dict[str, Any]) -> dict[str, int | None]:
    raw = case_obj.get("cost") if isinstance(case_obj.get("cost"), dict) else case_obj
    out: dict[str, int | None] = {}
    for k in _COST_KEYS:
        val = raw.get(k)
        out[k] = None if val is None else _nonneg_int(val, k)
    return out


def _aggregate_run(indexed: dict[str, tuple[str, dict[str, Any]]]) -> tuple[dict[str, Any], dict[str, dict[str, int]]]:
    synthetic_opps: list[dict[str, str]] = []
    per_case: dict[str, dict[str, int]] = {}
    cost_totals: dict[str, int | None] = {k: 0 for k in _COST_KEYS}
    for cid, (_, obj) in sorted(indexed.items()):
        c = _extract_case_counts(obj)
        per_case[cid] = c
        for st in _STATUS_KEYS:
            synthetic_opps.extend({"status": st} for _ in range(c[st]))
        cc = _extract_case_costs(obj)
        for k in _COST_KEYS:
            if cc[k] is None or cost_totals[k] is None:
                cost_totals[k] = None
            else:
                cost_totals[k] = int(cost_totals[k]) + int(cc[k])
    counts, _ = _compute_counts_and_metrics(synthetic_opps)
    a = counts["A"]
    return {
        "counts": counts,
        "execution_rate": (counts["E"] / a) if a > 0 else None,
        "miss_rate": (counts["M"] / a) if a > 0 else None,
        "unknown_rate": (counts["U"] / a) if a > 0 else None,
        "evidence_coverage": ((counts["E"] + counts["M"]) / a) if a > 0 else None,
        "costs": cost_totals,
    }, per_case


def _opt_delta(cand: float | int | None, base: float | int | None) -> float | int | None:
    return None if (cand is None or base is None) else (cand - base)


def compare_ab_benchmark(
    baseline_run: dict[str, Any], candidate_run: dict[str, Any], *, cases: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Pure deterministic fixed-case A/B benchmark comparator (zero AI required)."""
    if not isinstance(baseline_run, dict) or not isinstance(candidate_run, dict):
        raise AgcBlockedError("INVALID_BENCHMARK_BUNDLE", code=2, detail="Runs must be JSON objects.")
    ctrl = _validate_control_env(baseline_run, candidate_run)
    b_idx = _index_cases(baseline_run.get("cases"), "baseline")
    c_idx = _index_cases(candidate_run.get("cases"), "candidate")
    if {k: v[0] for k, v in b_idx.items()} != {k: v[0] for k, v in c_idx.items()}:
        raise AgcBlockedError("AB_CASE_SET_MISMATCH", code=2, detail="Baseline and candidate case IDs or content hashes differ.")
    if cases is not None:
        m_idx = _index_cases(cases, "manifest")
        if {k: v[0] for k, v in b_idx.items()} != {k: v[0] for k, v in m_idx.items()}:
            raise AgcBlockedError("AB_CASE_SET_MISMATCH", code=2, detail="Runs do not match canonical cases manifest.")
    b_agg, b_cases = _aggregate_run(b_idx)
    c_agg, c_cases = _aggregate_run(c_idx)
    regressions = [
        {"case_id": cid, "baseline": b_cases[cid], "candidate": c_cases[cid]}
        for cid in sorted(b_cases)
        if c_cases[cid]["M"] > b_cases[cid]["M"] or c_cases[cid]["E"] < b_cases[cid]["E"] or c_cases[cid]["U"] > b_cases[cid]["U"]
    ]
    return {
        "schema": "agc-ab-benchmark/v1", "is_authorization_or_pass": False,
        "control_env": ctrl, "n": len(b_idx), "baseline": b_agg, "candidate": c_agg,
        "status_deltas": {k: c_agg["counts"][k] - b_agg["counts"][k] for k in (*_STATUS_KEYS, "A")},
        "miss_rate_delta": _opt_delta(c_agg["miss_rate"], b_agg["miss_rate"]),
        "execution_rate_delta": _opt_delta(c_agg["execution_rate"], b_agg["execution_rate"]),
        "evidence_coverage_baseline": b_agg["evidence_coverage"],
        "evidence_coverage_candidate": c_agg["evidence_coverage"],
        "evidence_coverage_delta": _opt_delta(c_agg["evidence_coverage"], b_agg["evidence_coverage"]),
        "cost_deltas": {k: _opt_delta(c_agg["costs"][k], b_agg["costs"][k]) for k in _COST_KEYS},
        "regressions": regressions,
    }
