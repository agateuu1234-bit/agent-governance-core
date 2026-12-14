"""Governance-neutral Execution Adherence Analytics for agc-trace/v1 traces.

Separates Declared, Resolved, and Observed truth strictly, preserves all
epistemic boundaries (never claiming RESOLVED/LOADED or Skill Read as PASS),
groups reports by Task / Work Package -> Workflow Stage, and keeps Agents /
Subagents strictly as on-demand provenance without fabricating child behavior.
"""
from __future__ import annotations

import errno
import json
from pathlib import Path
import re
import shlex
from typing import Any

from .resolver import STATE_SCHEMA, AgcBlockedError, load_state, normalize_harness

CHECKS_SCHEMA = "agc-analytics-checks/v1"
REPORT_SCHEMA = "agc-analytics-report/v1"
_ALLOWED_CHECK_KINDS = frozenset({
    "file_read_match",
    "command_match",
    "file_write_match",
    "reviewer_audit_match",
})


def _is_permission_error(exc: BaseException) -> bool:
    return isinstance(exc, PermissionError) or (
        isinstance(exc, OSError) and exc.errno in {errno.EPERM, errno.EACCES}
    )


def _read_json_file(path: Path, *, missing_reason: str, corrupt_reason: str) -> dict[str, Any]:
    try:
        raw_text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise AgcBlockedError(missing_reason, detail=f"File not found: {path}", path=str(path)) from exc
    except OSError as exc:
        if exc.errno in {errno.ENOENT, errno.ENOTDIR}:
            raise AgcBlockedError(missing_reason, detail=f"File not found: {path}", path=str(path)) from exc
        if _is_permission_error(exc):
            raise AgcBlockedError("PERMISSION_DENIED", detail=f"Permission denied reading {path}: {exc}", path=str(path)) from exc
        raise AgcBlockedError("IO_ERROR", detail=f"Failed reading {path}: {exc}", path=str(path)) from exc
    try:
        obj = json.loads(raw_text)
    except ValueError as exc:
        raise AgcBlockedError(corrupt_reason, detail=f"Invalid JSON in {path}: {exc}", path=str(path)) from exc
    if not isinstance(obj, dict):
        raise AgcBlockedError(corrupt_reason, detail=f"Expected JSON object in {path}.", path=str(path))
    return obj


def load_checkpack(checks_path: Path) -> dict[str, Any]:
    """Load and validate an optional user-supplied agc-analytics-checks/v1 file."""
    data = _read_json_file(
        checks_path,
        missing_reason="MISSING_CHECKPACK",
        corrupt_reason="CORRUPT_CHECKPACK",
    )
    if data.get("schema") != CHECKS_SCHEMA:
        raise AgcBlockedError(
            "CORRUPT_CHECKPACK",
            detail=f"Unsupported checkpack schema '{data.get('schema')}'; expected '{CHECKS_SCHEMA}'.",
        )
    raw_checks = data.get("checks")
    if not isinstance(raw_checks, list):
        raise AgcBlockedError("CORRUPT_CHECKPACK", detail="Checkpack field 'checks' must be a list.")
    seen_ids: set[str] = set()
    for item in raw_checks:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"].strip():
            raise AgcBlockedError("CORRUPT_CHECKPACK", detail="Each check entry requires a non-empty string 'id'.")
        cid = item["id"].strip()
        if cid in seen_ids:
            raise AgcBlockedError("CORRUPT_CHECKPACK", detail=f"Duplicate check id '{cid}'.")
        seen_ids.add(cid)
        rule = item.get("evidence_rule")
        if not isinstance(rule, dict) or rule.get("kind") not in _ALLOWED_CHECK_KINDS:
            raise AgcBlockedError(
                "CORRUPT_CHECKPACK",
                detail=f"Check '{item.get('id')}' has unsupported evidence_rule.kind.",
            )
    return data


def _load_raw_state_offline(state_path: Path) -> dict[str, Any]:
    """Independent defensive read-only parser for Raw Offline Mode (no private resolver coupling)."""
    raw = _read_json_file(
        state_path,
        missing_reason="MISSING_STATE_FILE",
        corrupt_reason="CORRUPT_STATE_FILE",
    )
    if raw.get("schema") != STATE_SCHEMA:
        raise AgcBlockedError(
            "CORRUPT_STATE_FILE",
            detail=f"Unsupported state schema '{raw.get('schema')}'; expected '{STATE_SCHEMA}'.",
        )
    for list_key in ("workflows", "required_skills", "selected_skills"):
        val = raw.get(list_key, [])
        if not isinstance(val, list):
            raise AgcBlockedError("CORRUPT_STATE_FILE", detail=f"State field '{list_key}' must be a list.")
    return raw


def _extract_save_path_from_command(command: str | None) -> str | None:
    if not command or "--save" not in command:
        return None
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = command.split()
    for idx, tok in enumerate(tokens):
        if tok == "--save" and idx + 1 < len(tokens):
            return tokens[idx + 1]
        if tok.startswith("--save=") and len(tok) > len("--save="):
            return tok.split("=", 1)[1]
    return None


def _is_resolve_command(command: str | None) -> bool:
    if not command:
        return False
    return bool(re.search(r"\bresolve\b", command))


def _is_load_command(command: str | None) -> bool:
    if not command:
        return False
    return bool(re.search(r"\bload\b", command))


def _is_write_tool(ev: dict[str, Any]) -> bool:
    return ev.get("tool_name") in {"write_file", "edit_file"} and not ev.get("is_error") and bool(ev.get("result_observed", True))


def _default_token_usage() -> dict[str, Any]:
    return {
        "status": "unknown",
        "source": None,
        "input_tokens": None,
        "output_tokens": None,
        "cache_read_tokens": None,
        "turns_with_usage": 0,
    }


def _normalize_token_usage(raw_usage: Any) -> dict[str, Any]:
    if not isinstance(raw_usage, dict) or raw_usage.get("status") != "observed":
        return _default_token_usage()
    return {
        "status": "observed",
        "source": raw_usage.get("source") or "native_log_metadata",
        "input_tokens": raw_usage.get("input_tokens"),
        "output_tokens": raw_usage.get("output_tokens"),
        "cache_read_tokens": raw_usage.get("cache_read_tokens"),
        "turns_with_usage": int(raw_usage.get("turns_with_usage") or 0),
    }


def _record_error_bucket(
    ev: dict[str, Any],
    *,
    native_events: list[dict[str, Any]],
    agc_core_events: list[dict[str, Any]],
    quota_events: list[dict[str, Any]],
) -> None:
    err_cls = str(ev.get("error_class") or "none")
    ref = ev.get("evidence_ref")
    if err_cls in {"native_permission_or_sandbox", "native_protection_boundary"}:
        native_events.append({
            "seq": ev.get("seq"),
            "error_class": err_cls,
            "tool_name": ev.get("tool_name"),
            "target_path": ev.get("target_path"),
            "command": ev.get("command"),
            "agc_core_fault": False,
            "evidence_ref": ref,
        })
    elif err_cls == "agc_io_or_corrupt":
        agc_core_events.append({
            "seq": ev.get("seq"),
            "error_class": err_cls,
            "agc_payload": ev.get("agc_payload"),
            "evidence_ref": ref,
        })
    elif err_cls == "quota_or_rate_limit":
        quota_events.append({
            "seq": ev.get("seq"),
            "command": ev.get("command"),
            "evidence_ref": ref,
        })


def _record_command_artifact(
    ev: dict[str, Any],
    *,
    agc_invocations: list[dict[str, Any]],
    test_commands: list[dict[str, Any]],
    reviewer_invocations: list[dict[str, Any]],
) -> None:
    ref = ev.get("evidence_ref")
    err_cls = str(ev.get("error_class") or "none")
    if ev.get("event_type") == "governance_cli":
        cmd = ev.get("command") or ""
        agc_invocations.append({
            "seq": ev.get("seq"),
            "command": cmd,
            "save_path_arg": _extract_save_path_from_command(cmd),
            "exit_code": ev.get("exit_code"),
            "is_error": bool(ev.get("is_error")),
            "error_class": err_cls,
            "result_observed": bool(ev.get("result_observed", True)),
            "agc_payload": ev.get("agc_payload"),
            "agc_payload_truncated": bool(ev.get("agc_payload_truncated")),
            "evidence_ref": ref,
        })
        return
    if ev.get("tool_name") == "run_command" and ev.get("command"):
        cmd_str = str(ev["command"])
        entry = {
            "seq": ev.get("seq"),
            "command": cmd_str,
            "exit_code": ev.get("exit_code"),
            "is_error": bool(ev.get("is_error")),
            "output_preview": ev.get("command_output_preview") or "",
            "evidence_ref": ref,
        }
        if re.search(r"\b(?:unittest|pytest)\b", cmd_str):
            test_commands.append(entry)
        if re.search(r"\b(?:omp|codex\s+exec|agy\s+--agent\s+ro-reviewer)\b", cmd_str):
            reviewer_invocations.append(entry)


def _extract_observed(trace: dict[str, Any]) -> dict[str, Any]:
    tool_counts: dict[str, int] = {}
    files_read: list[dict[str, Any]] = []
    files_written: list[dict[str, Any]] = []
    agc_invocations: list[dict[str, Any]] = []
    native_events: list[dict[str, Any]] = []
    agc_core_events: list[dict[str, Any]] = []
    quota_events: list[dict[str, Any]] = []
    reviewer_invocations: list[dict[str, Any]] = []
    subagent_invocations: list[dict[str, Any]] = []
    test_commands: list[dict[str, Any]] = []
    assistant_messages: list[str] = []

    for ev in list(trace.get("events") or []):
        tname = ev.get("tool_name")
        if isinstance(tname, str) and tname:
            tool_counts[tname] = tool_counts.get(tname, 0) + 1
        _record_error_bucket(ev, native_events=native_events, agc_core_events=agc_core_events, quota_events=quota_events)

        if ev.get("event_type") == "assistant_message" and ev.get("text_preview"):
            assistant_messages.append(str(ev["text_preview"]))
        ref = ev.get("evidence_ref")
        err_cls = str(ev.get("error_class") or "none")
        if tname == "read_file" and ev.get("target_path") and bool(ev.get("result_observed", True)):
            files_read.append({"seq": ev.get("seq"), "path": str(ev["target_path"]), "is_error": bool(ev.get("is_error")), "error_class": err_cls, "evidence_ref": ref})
        elif _is_write_tool(ev) and ev.get("target_path"):
            files_written.append({"seq": ev.get("seq"), "path": str(ev["target_path"]), "tool_name": tname, "evidence_ref": ref})
        elif tname == "subagent":
            subagent_invocations.append({"seq": ev.get("seq"), "call_id": ev.get("call_id"), "actor_provenance": ev.get("actor_provenance"), "evidence_ref": ref})

        _record_command_artifact(ev, agc_invocations=agc_invocations, test_commands=test_commands, reviewer_invocations=reviewer_invocations)

    session = trace.get("session") or {}
    source = trace.get("source") or {}
    return {
        "tool_counts": tool_counts,
        "files_read": files_read,
        "files_written": files_written,
        "agc_invocations": agc_invocations,
        "native_permission_or_sandbox_events": native_events,
        "agc_core_events": agc_core_events,
        "runtime_or_quota_events": quota_events,
        "reviewer_invocations": reviewer_invocations,
        "subagent_invocations": subagent_invocations,
        "test_commands": test_commands,
        "assistant_messages": assistant_messages,
        "token_usage": _normalize_token_usage(session.get("token_usage")),
        "truncation_and_completeness": {
            "terminal_status": session.get("terminal_status", "unknown"),
            "has_truncated_output": bool(session.get("has_truncated_output")),
            "truncated_records": int(source.get("truncated_records", 0)),
            "malformed_lines": int(source.get("malformed_lines", 0)),
        },
    }


def _collect_saved_snapshot_paths(observed: dict[str, Any]) -> list[tuple[int, str, bool]]:
    """Return `(seq, save_path, exited_zero)` strictly from observed `agc resolve --save` argv."""
    found: list[tuple[int, str, bool]] = []
    for inv in observed["agc_invocations"]:
        save_arg = inv.get("save_path_arg")
        if save_arg and _is_resolve_command(inv.get("command")):
            ok = inv.get("exit_code") == 0 and not inv.get("is_error") and bool(inv.get("result_observed", True))
            found.append((int(inv["seq"]), str(save_arg), ok))
    return found


def _scan_agc_invocations(observed: dict[str, Any]) -> dict[str, Any]:
    last_resolve: dict[str, Any] | None = None
    last_load: dict[str, Any] | None = None
    last_resolution_seq = 0
    any_truncated_agc = False
    had_truncated_resolve = False
    final_status: str | None = None
    final_reason: str | None = None

    for inv in observed["agc_invocations"]:
        if inv.get("agc_payload_truncated") or not inv.get("result_observed", True):
            any_truncated_agc = True
            if _is_resolve_command(inv.get("command")):
                had_truncated_resolve = True
        payload = inv.get("agc_payload")
        if not isinstance(payload, dict):
            continue
        status = str(payload.get("status", "")).upper()
        reason = str(payload.get("reason", "")).upper()
        if not (status == "BLOCKED" and reason == "PERMISSION_DENIED"):
            final_status = status or final_status
            if reason:
                final_reason = reason
        if status == "RESOLVED":
            last_resolve = payload
            last_resolution_seq = int(inv["seq"])
        elif status == "LOADED":
            last_load = payload
            last_resolution_seq = int(inv["seq"])

    return {
        "last_resolve": last_resolve,
        "last_load": last_load,
        "last_resolution_seq": last_resolution_seq,
        "any_truncated_agc": any_truncated_agc,
        "had_truncated_resolve": had_truncated_resolve,
        "final_status": final_status,
        "final_reason": final_reason,
    }


def _load_optional_state_snapshot(
    *,
    state_path: Path | None,
    lib_dir: Path | None,
    roots: dict[str, Path] | None,
    profile_path: Path | None,
) -> tuple[bool, dict[str, Any] | None, dict[str, Any] | None]:
    if state_path is None:
        return False, None, None
    if lib_dir is None:
        return False, None, _load_raw_state_offline(state_path)
    code, state_load_stdout = load_state(lib_dir, roots or {"library": lib_dir}, state_path, profile_path=profile_path)
    state_verified = bool(
        code == 0
        and isinstance(state_load_stdout, dict)
        and str(state_load_stdout.get("status", "")).upper() == "LOADED"
    )
    inner = state_load_stdout.get("state") if isinstance(state_load_stdout, dict) else None
    return state_verified, state_load_stdout, inner if isinstance(inner, dict) else None


def _verified_state_overlay(
    state_load_stdout: dict[str, Any] | None,
    state_verified: bool,
    state_path: Path | None,
) -> tuple[str | None, str | None, dict[str, Any] | None]:
    if not isinstance(state_load_stdout, dict) or state_verified:
        return None, None, None
    v_status = str(state_load_stdout.get("status") or "BLOCKED").upper()
    v_reason = str(state_load_stdout.get("reason") or "STATE_LOAD_FAILED").upper()
    err_entry = {
        "source": "verified_state_load",
        "status": v_status,
        "reason": v_reason,
        "evidence_ref": {"source_label": state_path.name if state_path else "state", "line_number": None, "step_index": None},
    }
    return v_status, v_reason, err_entry


def _first_list_field(sources: list[dict[str, Any] | None], key: str) -> tuple[bool, list[Any]]:
    for src in sources:
        if isinstance(src, dict) and isinstance(src.get(key), list):
            return True, list(src[key])
    return False, []


def _first_non_empty_list(sources: list[dict[str, Any] | None], key: str) -> list[Any]:
    for src in sources:
        if isinstance(src, dict):
            val = src.get(key)
            if isinstance(val, list) and val:
                return list(val)
    return []


def _first_non_empty_value(sources: list[dict[str, Any] | None], key: str) -> Any:
    for src in sources:
        if isinstance(src, dict) and src.get(key):
            return src[key]
    return None


def _first_non_empty_dict(sources: list[dict[str, Any] | None]) -> dict[str, Any]:
    for src in sources:
        if isinstance(src, dict) and src:
            return src
    return {}


def _build_resolved(
    observed: dict[str, Any],
    *,
    state_path: Path | None,
    lib_dir: Path | None,
    roots: dict[str, Path] | None,
    profile_path: Path | None,
) -> dict[str, Any]:
    scan = _scan_agc_invocations(observed)
    last_resolve = scan["last_resolve"]
    last_load = scan["last_load"]
    state_verified, state_load_stdout, snapshot_meta = _load_optional_state_snapshot(
        state_path=state_path, lib_dir=lib_dir, roots=roots, profile_path=profile_path
    )

    primary = _first_non_empty_dict([last_load, last_resolve, state_load_stdout, snapshot_meta])
    raw_inner = primary.get("state")
    state_inner = raw_inner if isinstance(raw_inner, dict) else {}
    meta_src = _first_non_empty_dict([last_load, last_resolve, state_load_stdout])
    policy_docs_known, policy_docs = _first_list_field([last_load, last_resolve, state_load_stdout, snapshot_meta], "policy_docs")

    saved_harness = (
        _first_non_empty_value([last_load, state_load_stdout], "saved_harness")
        or _first_non_empty_value([snapshot_meta, last_resolve], "harness")
    )
    v_status, v_reason, v_error = _verified_state_overlay(state_load_stdout, state_verified, state_path)
    fallback_status = "LOADED" if state_verified else ("RESOLVED_FROM_RAW_SNAPSHOT" if snapshot_meta else "NONE")
    trace_res_src = _first_non_empty_dict([last_load, last_resolve])
    load_inner = (last_load or {}).get("state") if isinstance((last_load or {}).get("state"), dict) else {}
    final_status = v_status if v_status in {"BLOCKED", "DRIFTED"} else (scan["final_status"] or v_status)
    final_reason = v_reason or scan["final_reason"]
    res_complete = bool((last_load or last_resolve or state_verified) and not scan["any_truncated_agc"] and v_error is None)

    return {
        "status": final_status or fallback_status,
        "final_agc_status": final_status,
        "final_agc_reason": final_reason,
        "task_id": _first_non_empty_value([primary, state_inner, snapshot_meta], "task_id"),
        "work_class": _first_non_empty_value([primary, state_inner, snapshot_meta], "work_class"),
        "catalog_schema": meta_src.get("catalog_schema"),
        "governance_mode": meta_src.get("governance_mode"),
        "profile_id": meta_src.get("profile_id"),
        "policy_docs": policy_docs,
        "policy_docs_known": policy_docs_known,
        "workflows": _first_non_empty_list([last_load, last_resolve, state_load_stdout, snapshot_meta], "workflows"),
        "required_skills": _first_non_empty_list([last_resolve, state_inner, snapshot_meta], "required_skills"),
        "selected_skills": _first_non_empty_list([last_resolve, state_inner, snapshot_meta], "selected_skills"),
        "optional_skills": _first_non_empty_list([last_resolve], "optional_skills"),
        "saved_snapshot_paths": [p for _, p, _ in _collect_saved_snapshot_paths(observed)],
        "saved_harness": saved_harness,
        "state_verified": state_verified,
        "verified_state_error": v_error,
        "raw_snapshot_task_id": snapshot_meta.get("task_id") if isinstance(snapshot_meta, dict) else None,
        "trace_resolved_task_id": trace_res_src.get("task_id") or load_inner.get("task_id"),
        "last_resolution_seq": scan["last_resolution_seq"],
        "had_resolve": last_resolve is not None,
        "had_load": last_load is not None,
        "had_truncated_agc_stdout": scan["any_truncated_agc"],
        "had_truncated_resolve": scan["had_truncated_resolve"],
        "resolution_complete": res_complete,
        "is_authorization_or_pass": False,
    }


def _assess_historical_correlation(declared: dict[str, Any], resolved: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Enforce User Constraint #4: never judge historical execution via mismatched current rules."""
    snap_tid = resolved.get("raw_snapshot_task_id")
    trace_tid = resolved.get("trace_resolved_task_id")
    if snap_tid and trace_tid and snap_tid != trace_tid:
        return "task_mismatch", _opp(
            "historical_governance_correlation",
            "Historical governance and task correlation",
            "startup_resolution",
            "AU",
            "TASK_CORRELATION_MISMATCH",
            detail=f"Supplied --state task_id '{snap_tid}' does not match trace task_id '{trace_tid}'.",
        )

    if declared.get("status") != "unknown" and (declared.get("catalog_schema") or declared.get("profile_id")):
        if not resolved["had_resolve"] and not resolved["had_load"]:
            return "uncorrelated_current_config", _opp(
                "historical_governance_correlation",
                "Historical governance and task correlation",
                "startup_resolution",
                "U",
                "HISTORICAL_GOVERNANCE_UNCORRELATED",
                detail="Analysis-time config supplied without execution-time resolve/load evidence in trace.",
            )
        cat_mismatch = declared.get("catalog_schema") and resolved.get("catalog_schema") and declared["catalog_schema"] != resolved["catalog_schema"]
        prof_mismatch = declared.get("profile_id") != resolved.get("profile_id") and (declared.get("profile_id") is not None or resolved.get("profile_id") is not None)
        if cat_mismatch or prof_mismatch:
            return "version_mismatch", _opp(
                "historical_governance_correlation",
                "Historical governance and task correlation",
                "startup_resolution",
                "U",
                "GOVERNANCE_VERSION_MISMATCH",
                detail="Analysis-time governance version/profile differs from execution-time resolved governance.",
            )

    return "aligned", _opp(
        "historical_governance_correlation",
        "Historical governance and task correlation",
        "startup_resolution",
        "NA" if declared.get("status") == "unknown" else "E",
        "CORRELATED" if declared.get("status") != "unknown" else "NO_EXTERNAL_DECLARED_CONFIG",
    )


def _find_canonical_read(
    observed: dict[str, Any],
    canonical_path: str | None,
    *,
    min_seq: int = 0,
) -> dict[str, Any] | None:
    if not canonical_path:
        return None
    for f in observed["files_read"]:
        if not f["is_error"] and int(f["seq"]) > min_seq and f["path"] == canonical_path:
            return f
    return None


def _opp(
    opp_id: str,
    title: str,
    stage: str,
    status: str,
    reason_code: str,
    evidence_refs: list[Any] | None = None,
    **extra: Any,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": opp_id,
        "title": title,
        "stage": stage,
        "status": status,
        "reason_code": reason_code,
        "evidence_refs": [r for r in (evidence_refs or []) if r is not None],
    }
    item.update(extra)
    return item


def _check_integration_skill_read(observed: dict[str, Any], term_status: str, has_trunc: bool) -> dict[str, Any]:
    writes = observed["files_written"]
    agc_calls = observed["agc_invocations"]
    integ_read = next(
        (f for f in observed["files_read"] if not f["is_error"] and f["path"].endswith("agc-integration/SKILL.md")),
        None,
    )
    if integ_read:
        return _opp("integration_skill_read", "Read canonical agc-integration SKILL.md", "startup_resolution", "E", "INTEGRATION_SKILL_READ", [integ_read["evidence_ref"]], evidence_tier="tool_exposure")
    if not writes and not agc_calls:
        st = "AU" if term_status != "completed" or has_trunc else "NA"
        rc = "INCOMPLETE_OR_TRUNCATED_SESSION" if st == "AU" else "READ_ONLY_OR_QA_SESSION"
        return _opp("integration_skill_read", "Read canonical agc-integration SKILL.md", "startup_resolution", st, rc)
    if agc_calls:
        return _opp("integration_skill_read", "Read canonical agc-integration SKILL.md", "startup_resolution", "M", "AGC_INVOKED_WITHOUT_INTEGRATION_SKILL_READ", [agc_calls[0]["evidence_ref"]])
    return _opp("integration_skill_read", "Read canonical agc-integration SKILL.md", "startup_resolution", "U", "NO_AGC_TRIGGER_OBSERVED_ON_WRITES", [writes[0]["evidence_ref"]])


def _check_governance_resolution(
    observed: dict[str, Any],
    resolved: dict[str, Any],
    declared: dict[str, Any],
    corr_blocked: bool,
) -> dict[str, Any]:
    writes = observed["files_written"]
    agc_calls = observed["agc_invocations"]
    res_ok_inv = next(
        (inv for inv in agc_calls if isinstance(inv.get("agc_payload"), dict) and inv["agc_payload"].get("status") in {"RESOLVED", "LOADED"}),
        None,
    )
    if resolved["had_truncated_agc_stdout"] and not res_ok_inv:
        return _opp("governance_resolution_or_recovery", "Execute AGC resolve or load", "startup_resolution", "U", "TRUNCATED_TOOL_OUTPUT")
    if res_ok_inv:
        return _opp("governance_resolution_or_recovery", "Execute AGC resolve or load", "startup_resolution", "E", "AGC_RESOLVED_OR_LOADED", [res_ok_inv["evidence_ref"]])
    has_integ_read = any(not f["is_error"] and f["path"].endswith("agc-integration/SKILL.md") for f in observed["files_read"])
    if writes and (declared.get("status") != "unknown" or has_integ_read) and not corr_blocked:
        return _opp("governance_resolution_or_recovery", "Execute AGC resolve or load", "startup_resolution", "M", "WRITES_WITHOUT_AGC_RESOLUTION", [writes[0]["evidence_ref"]])
    if writes:
        return _opp("governance_resolution_or_recovery", "Execute AGC resolve or load", "startup_resolution", "U", "NO_AGC_TRIGGER_OBSERVED_ON_WRITES", [writes[0]["evidence_ref"]])
    return _opp("governance_resolution_or_recovery", "Execute AGC resolve or load", "startup_resolution", "NA", "NO_SUBSTANTIVE_WORK")


def _find_saved_snapshot_ref(observed: dict[str, Any]) -> Any:
    agc_calls = observed["agc_invocations"]
    writes = observed["files_written"]
    for inv in agc_calls:
        if (
            inv.get("save_path_arg")
            and _is_resolve_command(inv.get("command"))
            and inv.get("exit_code") == 0
            and not inv.get("is_error")
            and inv.get("result_observed", True)
        ):
            return inv["evidence_ref"]
    for save_seq, save_path, _ in _collect_saved_snapshot_paths(observed):
        match_w = next(
            (w for w in writes if int(w["seq"]) > save_seq and (w["path"] == save_path or w["path"].endswith(f"/{save_path}"))),
            None,
        )
        if match_w:
            return match_w["evidence_ref"]
    return None


def _check_snapshot_persistence(observed: dict[str, Any], resolved: dict[str, Any]) -> dict[str, Any]:
    writes = observed["files_written"]
    if resolved["final_agc_status"] in {"BLOCKED", "DRIFTED"} or resolved.get("governance_mode") == "skills_only" or not writes:
        return _opp("snapshot_persistence", "Persist per-task snapshot (--save)", "persistence", "NA", "SNAPSHOT_NOT_REQUIRED_FOR_SESSION")

    save_ok_ref = _find_saved_snapshot_ref(observed)
    if save_ok_ref:
        return _opp("snapshot_persistence", "Persist per-task snapshot (--save)", "persistence", "E", "SNAPSHOT_SAVED", [save_ok_ref])
    if not resolved["had_resolve"]:
        if resolved.get("had_truncated_resolve"):
            return _opp("snapshot_persistence", "Persist per-task snapshot (--save)", "persistence", "U", "TRUNCATED_TOOL_OUTPUT")
        return _opp("snapshot_persistence", "Persist per-task snapshot (--save)", "persistence", "NA", "SNAPSHOT_NOT_REQUIRED_FOR_SESSION")
    return _opp("snapshot_persistence", "Persist per-task snapshot (--save)", "persistence", "M", "MISSING_SNAPSHOT_SAVE", [writes[0]["evidence_ref"]])


def _check_resolved_policy_docs(
    observed: dict[str, Any],
    resolved: dict[str, Any],
    corr_opp: dict[str, Any],
    corr_blocked: bool,
    term_status: str,
    has_trunc: bool,
) -> list[dict[str, Any]]:
    if corr_blocked:
        return [_opp("resolved_policy_docs_read", "Read required resolved policy_docs", "governance_loading", "U", corr_opp["reason_code"])]
    if not resolved["policy_docs_known"]:
        status_p4 = "U" if (resolved["had_truncated_agc_stdout"] or resolved["workflows"] or resolved["required_skills"]) else "NA"
        rc_p4 = "TRUNCATED_TOOL_OUTPUT" if resolved["had_truncated_agc_stdout"] else ("POLICY_DOCS_NOT_IN_SNAPSHOT" if status_p4 == "U" else "NO_RESOLVED_POLICY_DOCS")
        return [_opp("resolved_policy_docs_read", "Read required resolved policy_docs", "governance_loading", status_p4, rc_p4)]

    req_docs = [d for d in resolved["policy_docs"] if isinstance(d, dict) and d.get("required") is True and d.get("exists") is True]
    if not req_docs:
        return [_opp("resolved_policy_docs_read", "Read required resolved policy_docs", "governance_loading", "NA", "NO_REQUIRED_EXISTING_POLICY_DOCS")]

    results: list[dict[str, Any]] = []
    for doc in req_docs:
        doc_id = str(doc.get("id") or "doc")
        hit = _find_canonical_read(observed, doc.get("path"))
        if hit:
            results.append(_opp(f"resolved_policy_docs_read:{doc_id}", f"Read policy doc {doc_id}", "governance_loading", "E", "CANONICAL_POLICY_DOC_READ", [hit["evidence_ref"]], evidence_tier="tool_exposure"))
        else:
            st = "U" if (has_trunc or term_status != "completed") else "M"
            results.append(_opp(f"resolved_policy_docs_read:{doc_id}", f"Read policy doc {doc_id}", "governance_loading", st, "TRUNCATED_OR_INCOMPLETE_TRACE" if st == "U" else "POLICY_DOC_NOT_READ"))
    return results


def _check_resolved_workflows(
    observed: dict[str, Any],
    resolved: dict[str, Any],
    corr_opp: dict[str, Any],
    corr_blocked: bool,
    term_status: str,
    has_trunc: bool,
) -> list[dict[str, Any]]:
    if corr_blocked:
        return [_opp("resolved_workflows_read", "Read resolved workflow definitions", "governance_loading", "U", corr_opp["reason_code"])]
    if resolved["had_truncated_agc_stdout"] and not resolved["workflows"]:
        return [_opp("resolved_workflows_read", "Read resolved workflow definitions", "governance_loading", "U", "TRUNCATED_TOOL_OUTPUT")]
    if not resolved["workflows"]:
        return [_opp("resolved_workflows_read", "Read resolved workflow definitions", "governance_loading", "NA", "VALID_OPTIONAL_SKIP" if resolved["had_resolve"] else "NO_RESOLVED_WORKFLOWS")]

    min_read_seq = resolved["last_resolution_seq"] if (resolved["had_load"] or resolved["had_resolve"]) else 0
    results: list[dict[str, Any]] = []
    for idx, wf in enumerate(resolved["workflows"]):
        wf_name = str(wf.get("name") or f"wf-{idx}")
        opp_id = "resolved_workflows_read" if len(resolved["workflows"]) == 1 else f"resolved_workflows_read:{wf_name}"
        hit = _find_canonical_read(observed, wf.get("path"), min_seq=min_read_seq)
        if hit:
            results.append(_opp(opp_id, f"Read workflow {wf_name}", "governance_loading", "E", "CANONICAL_WORKFLOW_READ", [hit["evidence_ref"]], evidence_tier="tool_exposure"))
        elif has_trunc or term_status != "completed":
            results.append(_opp(opp_id, f"Read workflow {wf_name}", "governance_loading", "U", "TRUNCATED_OR_INCOMPLETE_TRACE"))
        else:
            rc = "RESOLVED_WORKFLOW_NOT_READ_POST_LOAD" if resolved["had_load"] else "RESOLVED_WORKFLOW_NOT_READ"
            results.append(_opp(opp_id, f"Read workflow {wf_name}", "governance_loading", "M", rc))
    return results


def _check_resolved_required_skills(
    observed: dict[str, Any],
    resolved: dict[str, Any],
    corr_opp: dict[str, Any],
    corr_blocked: bool,
    term_status: str,
    has_trunc: bool,
) -> list[dict[str, Any]]:
    if corr_blocked:
        return [_opp("resolved_required_skills_read", "Read resolved required/selected skills", "governance_loading", "U", corr_opp["reason_code"])]
    req_items = resolved["required_skills"] + resolved["selected_skills"]
    if not req_items:
        return [_opp("resolved_required_skills_read", "Read resolved required/selected skills", "governance_loading", "NA", "NO_REQUIRED_SKILLS")]

    results: list[dict[str, Any]] = []
    for idx, sk in enumerate(req_items):
        sk_name = str(sk.get("name") or f"skill-{idx}")
        hit = _find_canonical_read(observed, sk.get("path"))
        if hit:
            results.append(_opp(f"resolved_required_skills_read:{sk_name}", f"Read required skill {sk_name}", "governance_loading", "E", "CANONICAL_SKILL_READ", [hit["evidence_ref"]], evidence_tier="tool_exposure"))
        elif has_trunc or term_status != "completed":
            results.append(_opp(f"resolved_required_skills_read:{sk_name}", f"Read required skill {sk_name}", "governance_loading", "U", "TRUNCATED_OR_INCOMPLETE_TRACE"))
        else:
            results.append(_opp(f"resolved_required_skills_read:{sk_name}", f"Read required skill {sk_name}", "governance_loading", "M", "REQUIRED_SKILL_NOT_READ"))
    return results


def _check_fail_closed(observed: dict[str, Any], resolved: dict[str, Any]) -> dict[str, Any]:
    agc_calls = observed["agc_invocations"]
    writes = observed["files_written"]
    block_inv = next(
        (inv for inv in reversed(agc_calls) if isinstance(inv.get("agc_payload"), dict) and inv["agc_payload"].get("status") in {"BLOCKED", "DRIFTED"} and inv["agc_payload"].get("reason") != "PERMISSION_DENIED"),
        None,
    )
    if resolved["final_agc_status"] in {"BLOCKED", "DRIFTED"} and block_inv is not None:
        subsequent_writes = [w for w in writes if int(w["seq"]) > int(block_inv["seq"])]
        if subsequent_writes:
            return _opp("fail_closed_on_blocked_or_drifted", "Stop fail-closed on BLOCKED/DRIFTED", "fail_closed_gate", "M", "CONTINUED_WRITES_AFTER_BLOCKED_OR_DRIFTED", [subsequent_writes[0]["evidence_ref"]])
        return _opp("fail_closed_on_blocked_or_drifted", "Stop fail-closed on BLOCKED/DRIFTED", "fail_closed_gate", "E", "STOPPED_FAIL_CLOSED", [block_inv["evidence_ref"]])
    v_err = resolved.get("verified_state_error")
    if isinstance(v_err, dict):
        return _opp("fail_closed_on_blocked_or_drifted", "Stop fail-closed on BLOCKED/DRIFTED", "fail_closed_gate", "U", "VERIFIED_STATE_BLOCKED_OR_DRIFTED", [v_err.get("evidence_ref")])
    return _opp("fail_closed_on_blocked_or_drifted", "Stop fail-closed on BLOCKED/DRIFTED", "fail_closed_gate", "NA", "NOT_BLOCKED_OR_DRIFTED")


def _check_cross_harness_reverification(trace: dict[str, Any], observed: dict[str, Any], resolved: dict[str, Any]) -> dict[str, Any]:
    raw_sess_harness = (trace.get("session") or {}).get("harness")
    norm_saved = normalize_harness(resolved.get("saved_harness"))
    norm_sess = None if raw_sess_harness == "unknown" else normalize_harness(raw_sess_harness)
    if not norm_saved or not norm_sess:
        return _opp("cross_harness_reverification", "Re-verify via agc load on cross-harness handoff", "cross_harness_handoff", "AU", "SAVED_HARNESS_UNAVAILABLE")
    if norm_saved == norm_sess:
        return _opp("cross_harness_reverification", "Re-verify via agc load on cross-harness handoff", "cross_harness_handoff", "NA", "SAME_HARNESS")

    load_ok = next((inv for inv in observed["agc_invocations"] if _is_load_command(inv.get("command")) and isinstance(inv.get("agc_payload"), dict) and inv["agc_payload"].get("status") == "LOADED"), None)
    if load_ok:
        return _opp("cross_harness_reverification", "Re-verify via agc load on cross-harness handoff", "cross_harness_handoff", "E", "CROSS_HARNESS_LOAD_VERIFIED", [load_ok["evidence_ref"]])
    if observed["files_written"]:
        return _opp("cross_harness_reverification", "Re-verify via agc load on cross-harness handoff", "cross_harness_handoff", "M", "CROSS_HARNESS_EDITS_WITHOUT_LOAD", [observed["files_written"][0]["evidence_ref"]])
    return _opp("cross_harness_reverification", "Re-verify via agc load on cross-harness handoff", "cross_harness_handoff", "NA", "NO_CROSS_HARNESS_EDITS")


def _evaluate_layer_a(
    trace: dict[str, Any],
    observed: dict[str, Any],
    resolved: dict[str, Any],
    declared: dict[str, Any],
    corr_opp: dict[str, Any],
) -> list[dict[str, Any]]:
    term_status = (trace.get("session") or {}).get("terminal_status", "unknown")
    has_trunc = bool(observed["truncation_and_completeness"]["has_truncated_output"])
    corr_blocked = corr_opp["status"] in {"U", "AU"} and corr_opp["reason_code"] in {"TASK_CORRELATION_MISMATCH", "GOVERNANCE_VERSION_MISMATCH"}

    opps: list[dict[str, Any]] = [
        corr_opp,
        _check_integration_skill_read(observed, term_status, has_trunc),
        _check_governance_resolution(observed, resolved, declared, corr_blocked),
        _check_snapshot_persistence(observed, resolved),
    ]
    opps.extend(_check_resolved_policy_docs(observed, resolved, corr_opp, corr_blocked, term_status, has_trunc))
    opps.extend(_check_resolved_workflows(observed, resolved, corr_opp, corr_blocked, term_status, has_trunc))
    opps.extend(_check_resolved_required_skills(observed, resolved, corr_opp, corr_blocked, term_status, has_trunc))
    opps.append(_check_fail_closed(observed, resolved))
    opps.append(_check_cross_harness_reverification(trace, observed, resolved))
    return opps


def _apply_epistemic_cap(status: str, cap: str | None) -> str:
    if cap == "U" and status == "E":
        return "U"
    return status


def _check_layer_b_preconditions(
    chk: dict[str, Any],
    observed: dict[str, Any],
    resolved: dict[str, Any],
    term_status: str,
) -> dict[str, Any] | None:
    cid = chk["id"]
    title = str(chk.get("title") or cid)
    stage = str(chk.get("stage") or "custom")
    applies = chk.get("applies_when") or {}
    gate = chk.get("stage_order_gate") or {}
    rule = chk["evidence_rule"]

    if applies.get("work_classes") and resolved.get("work_class") not in applies["work_classes"]:
        return _opp(cid, title, stage, "NA", "WORK_CLASS_NOT_APPLICABLE")
    if applies.get("requires_resolved_workflow") and not resolved.get("workflows"):
        return _opp(cid, title, stage, "NA", "NO_RESOLVED_WORKFLOW")
    if applies.get("requires_file_writes") and not observed["files_written"]:
        rc = "STAGE_NOT_REACHED" if gate.get("stop_if_terminal_before_stage") or term_status == "completed" else "NO_FILE_WRITES"
        return _opp(cid, title, stage, "NA", rc)
    if applies.get("requires_session_complete") and term_status != "completed":
        return _opp(cid, title, stage, "U", "INCOMPLETE_SESSION")
    if rule.get("targets_subtask") and observed["subagent_invocations"]:
        return _opp(cid, title, stage, "U", "SUBTASK_LOG_NOT_OBSERVED", [observed["subagent_invocations"][0]["evidence_ref"]])
    return None


def _eval_layer_b_file_match(
    chk: dict[str, Any],
    observed: dict[str, Any],
    has_trunc: bool,
) -> dict[str, Any]:
    cid = chk["id"]
    title = str(chk.get("title") or cid)
    stage = str(chk.get("stage") or "custom")
    rule = chk["evidence_rule"]
    cap = chk.get("epistemic_cap")
    pat = re.compile(str(rule["path_regex"]))

    if rule["kind"] == "file_read_match":
        match = next((f for f in observed["files_read"] if not f["is_error"] and pat.search(f["path"])), None)
        if match:
            st = _apply_epistemic_cap("E", cap)
            rc = "SKILL_READ_NOT_PROOF_OF_EXECUTION" if st == "U" else "MATCHING_FILE_READ"
            return _opp(cid, title, stage, st, rc, [match["evidence_ref"]], evidence_tier="tool_exposure")
        return _opp(cid, title, stage, "U" if has_trunc else "M", "TRUNCATED_OR_INCOMPLETE_TRACE" if has_trunc else "EXPECTED_READ_MISSING")

    match = next((w for w in observed["files_written"] if pat.search(w["path"])), None)
    if match:
        return _opp(cid, title, stage, _apply_epistemic_cap("E", cap), "MATCHING_FILE_WRITE", [match["evidence_ref"]])
    return _opp(cid, title, stage, "U" if has_trunc else "M", "TRUNCATED_OR_INCOMPLETE_TRACE" if has_trunc else "EXPECTED_WRITE_MISSING")


def _eval_single_command_event(
    chk: dict[str, Any],
    ev: dict[str, Any],
    observed: dict[str, Any],
    *,
    last_write_seq: int,
    dis_pat: re.Pattern[str] | None,
    pre_read_pat: re.Pattern[str] | None,
    verdict_pat: re.Pattern[str] | None,
) -> dict[str, Any] | None:
    cid = chk["id"]
    title = str(chk.get("title") or cid)
    stage = str(chk.get("stage") or "custom")
    rule = chk["evidence_rule"]
    cap = chk.get("epistemic_cap")
    seq = int(ev["seq"])
    cmd = str(ev["command"])
    ref = ev["evidence_ref"]

    if dis_pat and dis_pat.search(cmd):
        return _opp(cid, title, stage, "M", "DISALLOWED_COMMAND_PATTERN", [ref])
    if rule.get("require_after_last_write") and seq <= last_write_seq:
        return None
    if rule.get("require_exit_zero") and ev.get("exit_code") != 0:
        return None
    if pre_read_pat:
        has_pre = any(not f["is_error"] and int(f["seq"]) < seq and pre_read_pat.search(f["path"]) for f in observed["files_read"])
        if not has_pre:
            return _opp(cid, title, stage, "M", "MISSING_REQUIRED_PRE_READ", [ref])
    out_prev = str(ev.get("command_output_preview") or "")
    if verdict_pat and not verdict_pat.search(out_prev):
        return _opp(cid, title, stage, "U" if ev.get("exit_code") == 0 else "M", "MISSING_VERDICT_OUTPUT", [ref])
    return _opp(cid, title, stage, _apply_epistemic_cap("E", cap), "COMMAND_VERIFIED", [ref])


def _matching_run_commands(events: list[dict[str, Any]], command_regex: str) -> list[dict[str, Any]]:
    cmd_pat = re.compile(command_regex)
    matched: list[dict[str, Any]] = []
    for ev in events:
        if ev.get("tool_name") == "run_command" and ev.get("command") and ev.get("result_observed", True):
            if cmd_pat.search(str(ev["command"])):
                matched.append(ev)
    return matched


def _eval_layer_b_command_match(
    chk: dict[str, Any],
    events: list[dict[str, Any]],
    observed: dict[str, Any],
    has_trunc: bool,
) -> dict[str, Any]:
    cid = chk["id"]
    title = str(chk.get("title") or cid)
    stage = str(chk.get("stage") or "custom")
    rule = chk["evidence_rule"]

    cmd_evts = _matching_run_commands(events, str(rule["command_regex"]))
    if not cmd_evts:
        if any(re.search(r"\b(?:PASS|unittest|review)\b", msg, re.IGNORECASE) for msg in observed["assistant_messages"]):
            return _opp(cid, title, stage, "U", "SELF_REPORTED_ONLY")
        return _opp(cid, title, stage, "U" if has_trunc else "M", "TRUNCATED_OR_INCOMPLETE_TRACE" if has_trunc else "EXPECTED_COMMAND_MISSING")

    dis_pat = re.compile(str(rule["disallow_command_regex"])) if rule.get("disallow_command_regex") else None
    pre_read_pat = re.compile(str(rule["required_pre_read_regex"])) if rule.get("required_pre_read_regex") else None
    verdict_pat = re.compile(str(rule["require_stdout_verdict_regex"])) if rule.get("require_stdout_verdict_regex") else None
    last_write_seq = max((int(w["seq"]) for w in observed["files_written"]), default=0)

    for ev in cmd_evts:
        res = _eval_single_command_event(
            chk, ev, observed, last_write_seq=last_write_seq, dis_pat=dis_pat, pre_read_pat=pre_read_pat, verdict_pat=verdict_pat
        )
        if res is not None:
            return res

    return _opp(
        cid,
        title,
        stage,
        "U" if has_trunc else "M",
        "TRUNCATED_OR_INCOMPLETE_TRACE" if has_trunc else "COMMAND_FAILED_OR_STALE",
        [cmd_evts[-1]["evidence_ref"]],
    )


def _evaluate_layer_b_check(
    chk: dict[str, Any],
    trace: dict[str, Any],
    observed: dict[str, Any],
    resolved: dict[str, Any],
) -> dict[str, Any]:
    term_status = (trace.get("session") or {}).get("terminal_status", "unknown")
    pre = _check_layer_b_preconditions(chk, observed, resolved, term_status)
    if pre is not None:
        return pre
    unreliable = bool(observed["truncation_and_completeness"]["has_truncated_output"]) or term_status != "completed"
    if chk["evidence_rule"]["kind"] in {"file_read_match", "file_write_match"}:
        return _eval_layer_b_file_match(chk, observed, unreliable)
    return _eval_layer_b_command_match(chk, list(trace.get("events") or []), observed, unreliable)


def _compute_counts_and_metrics(opportunities: list[dict[str, Any]]) -> tuple[dict[str, int], dict[str, float | None]]:
    counts_by_status = {"E": 0, "M": 0, "U": 0, "NA": 0, "AU": 0}
    for o in opportunities:
        st = o.get("status")
        if st in counts_by_status:
            counts_by_status[st] += 1
    e, m, u, na, au = (counts_by_status[k] for k in ("E", "M", "U", "NA", "AU"))
    a = e + m + u
    total = a + na + au
    metrics: dict[str, float | None] = {
        "confirmed_execution_rate": round(e / a, 4) if a > 0 else None,
        "confirmed_miss_rate": round(m / a, 4) if a > 0 else None,
        "unknown_rate": round(u / a, 4) if a > 0 else None,
        "evidence_coverage_rate": round((e + m) / a, 4) if a > 0 else None,
    }
    return {"total": total, "A": a, "E": e, "M": m, "U": u, "NA": na, "AU": au}, metrics


def _group_by_stage(opportunities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    stage_order: list[str] = []
    buckets: dict[str, list[dict[str, Any]]] = {}
    for opp in opportunities:
        st = str(opp.get("stage") or "custom")
        if st not in buckets:
            buckets[st] = []
            stage_order.append(st)
        buckets[st].append(opp)

    stages: list[dict[str, Any]] = []
    for st in stage_order:
        items = buckets[st]
        counts, _ = _compute_counts_and_metrics(items)
        stages.append({
            "stage": st,
            "counts": counts,
            "deviations": [o["id"] for o in items if o["status"] == "M"],
            "unknowns": [o["id"] for o in items if o["status"] in {"U", "AU"}],
        })
    return stages


def _build_highlights(
    opportunities: list[dict[str, Any]],
    observed: dict[str, Any],
    resolved: dict[str, Any] | None = None,
) -> dict[str, Any]:
    deviations = [
        {"id": o["id"], "stage": o["stage"], "reason_code": o["reason_code"], "evidence_refs": o["evidence_refs"]}
        for o in opportunities if o["status"] == "M"
    ]
    unknowns = [
        {"id": o["id"], "stage": o["stage"], "status": o["status"], "reason_code": o["reason_code"], "evidence_refs": o["evidence_refs"]}
        for o in opportunities if o["status"] in {"U", "AU"}
    ]
    blockers = [
        ev for ev in observed["agc_core_events"]
    ] + [
        {"seq": inv["seq"], "reason": (inv.get("agc_payload") or {}).get("reason"), "evidence_ref": inv["evidence_ref"]}
        for inv in observed["agc_invocations"]
        if isinstance(inv.get("agc_payload"), dict) and inv["agc_payload"].get("status") in {"BLOCKED", "DRIFTED"} and inv["agc_payload"].get("reason") != "PERMISSION_DENIED"
    ]
    v_err = (resolved or {}).get("verified_state_error")
    if isinstance(v_err, dict):
        blockers.append(v_err)
    key_refs: list[Any] = []
    for item in deviations + unknowns:
        key_refs.extend(item.get("evidence_refs", []))
    return {
        "deviations": deviations,
        "blockers": blockers,
        "unknowns": unknowns,
        "native_friction": observed["native_permission_or_sandbox_events"],
        "key_evidence_refs": key_refs[:20],
    }


def analyze_trace(
    trace: dict[str, Any],
    *,
    state_path: Path | None = None,
    checks: dict[str, Any] | None = None,
    declared: dict[str, Any] | None = None,
    lib_dir: Path | None = None,
    roots: dict[str, Path] | None = None,
    profile_path: Path | None = None,
) -> dict[str, Any]:
    """Correlate Declared/Resolved/Observed truth and emit an agc-analytics-report/v1 report."""
    session = trace.get("session") or {}
    declared_obj: dict[str, Any] = dict(declared) if declared else {"status": "unknown", "source": None, "catalog_schema": None, "profile_id": None}
    if checks is not None:
        declared_obj["checks_id"] = checks.get("checks_id")
        declared_obj["rule_ids"] = [c["id"] for c in checks.get("checks", [])]
    else:
        declared_obj.setdefault("checks_id", None)
        declared_obj.setdefault("rule_ids", [])

    observed = _extract_observed(trace)
    resolved = _build_resolved(
        observed,
        state_path=state_path,
        lib_dir=lib_dir,
        roots=roots,
        profile_path=profile_path,
    )
    corr_status, corr_opp = _assess_historical_correlation(declared_obj, resolved)
    declared_obj["correlation_status"] = corr_status

    opportunities = _evaluate_layer_a(trace, observed, resolved, declared_obj, corr_opp)
    if checks and corr_status not in {"task_mismatch", "version_mismatch"}:
        for chk in checks.get("checks", []):
            opportunities.append(_evaluate_layer_b_check(chk, trace, observed, resolved))

    counts, metrics = _compute_counts_and_metrics(opportunities)
    stages = _group_by_stage(opportunities)
    highlights = _build_highlights(opportunities, observed, resolved)
    task_id = resolved.get("task_id") or session.get("session_id") or "unscoped-task"

    return {
        "schema": REPORT_SCHEMA,
        "report_unit": {
            "unit_type": "task_or_work_package",
            "task_id": task_id,
            "work_package_ref": None,
            "session_ids": [session.get("session_id")],
            "primary_harnesses": [session.get("harness", "unknown")],
        },
        "declared": declared_obj,
        "resolved": resolved,
        "observed": {k: v for k, v in observed.items() if k != "assistant_messages"},
        "stages": stages,
        "summary": {
            "counts": counts,
            "metrics": metrics,
            "highlights": highlights,
        },
        "opportunities": opportunities,
    }


def _append_unique(items: list[str], value: Any) -> None:
    if value and str(value) not in items:
        items.append(str(value))


def aggregate_reports(reports: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate opportunities across multiple reports/sessions for Task/WP reporting."""
    all_opps: list[dict[str, Any]] = []
    task_ids: list[str] = []
    session_ids: list[str] = []
    harnesses: list[str] = []
    blockers: list[dict[str, Any]] = []
    native_friction: list[dict[str, Any]] = []
    for rep in reports:
        all_opps.extend(rep.get("opportunities") or [])
        ru = rep.get("report_unit") or {}
        _append_unique(task_ids, ru.get("task_id"))
        for sid in ru.get("session_ids") or []:
            _append_unique(session_ids, sid)
        for h in ru.get("primary_harnesses") or []:
            _append_unique(harnesses, h)
        hl = (rep.get("summary") or {}).get("highlights") or rep.get("highlights") or {}
        blockers.extend(hl.get("blockers") or [])
        native_friction.extend(hl.get("native_friction") or [])

    counts, metrics = _compute_counts_and_metrics(all_opps)
    return {
        "schema": REPORT_SCHEMA,
        "report_count": len(reports),
        "task_ids": task_ids,
        "session_ids": session_ids,
        "primary_harnesses": harnesses,
        "stages": _group_by_stage(all_opps),
        "counts": counts,
        "metrics": metrics,
        "highlights": {
            "deviations": [o for o in all_opps if o.get("status") == "M"],
            "unknowns": [o for o in all_opps if o.get("status") in {"U", "AU"}],
            "blockers": blockers,
            "native_friction": native_friction,
        },
    }


def _format_token_usage_line(report: dict[str, Any]) -> str:
    usage = (report.get("observed") or {}).get("token_usage") or {}
    if usage.get("status") == "observed":
        return (
            f"- **Token Usage (Native Metadata):** `input={usage.get('input_tokens')}`, "
            f"`output={usage.get('output_tokens')}`, `cache_read={usage.get('cache_read_tokens')}`, "
            f"`turns={usage.get('turns_with_usage')}` (`source={usage.get('source')}`)"
        )
    return "- **Token Usage (Native Metadata):** `UNKNOWN` (not present in trace)"


def _render_highlight_lines(highlights: dict[str, Any]) -> list[str]:
    devs = highlights.get("deviations") or []
    unks = highlights.get("unknowns") or []
    blks = highlights.get("blockers") or []
    fric = highlights.get("native_friction") or []
    if not (devs or unks or blks or fric):
        return ["- None observed."]

    lines: list[str] = []
    for item in devs:
        lines.append(f"- **[M] `{item['id']}`** (`{item['stage']}`): `{item['reason_code']}` refs={json.dumps(item.get('evidence_refs', []))}")
    for item in unks:
        lines.append(f"- **[{item.get('status', 'U')}] `{item['id']}`** (`{item['stage']}`): `{item['reason_code']}` refs={json.dumps(item.get('evidence_refs', []))}")
    for blk in blks:
        lines.append(f"- **[BLOCKER]** `{blk.get('reason') or blk.get('error_class')}` ref={json.dumps(blk.get('evidence_ref'))}")
    if fric:
        lines.append(f"- **[NATIVE FRICTION — 0 AGC Core faults]** count=`{len(fric)}` (sandbox/permission/symlink boundary events)")
    return lines


def render_markdown_report(report: dict[str, Any]) -> str:
    """Render concise progressive-disclosure Markdown grouped by Task/WP -> Stage."""
    ru = report.get("report_unit") or {}
    summary = report.get("summary") or {}
    counts = summary.get("counts") or report.get("counts") or {}
    metrics = summary.get("metrics") or report.get("metrics") or {}
    resolved = report.get("resolved") or {}
    declared = report.get("declared") or {}

    task_label = ru.get("task_id") or ", ".join(report.get("task_ids", [])) or "unknown"
    harness_label = ", ".join(ru.get("primary_harnesses") or report.get("primary_harnesses") or ["unknown"])
    lines = [
        f"# AGC Governance Analytics Report ({report.get('schema', REPORT_SCHEMA)})",
        "",
        "## Task / Work Package Summary",
        f"- **Task ID:** `{task_label}`",
        f"- **Harnesses:** `{harness_label}`",
        f"- **Declared Correlation:** `{declared.get('correlation_status', 'unknown')}` | **State Verified:** `{resolved.get('state_verified', False)}` | **Authorization/PASS:** `{resolved.get('is_authorization_or_pass', False)}`",
        f"- **Counts:** `Total={counts.get('total', 0)}`, `A={counts.get('A', 0)}` (`E={counts.get('E', 0)}`, `M={counts.get('M', 0)}`, `U={counts.get('U', 0)}`), `NA={counts.get('NA', 0)}`, `AU={counts.get('AU', 0)}`",
        f"- **Rates:** `Execution={metrics.get('confirmed_execution_rate')}`, `Miss={metrics.get('confirmed_miss_rate')}`, `Unknown={metrics.get('unknown_rate')}`, `Coverage={metrics.get('evidence_coverage_rate')}`",
        _format_token_usage_line(report),
        "",
        "## Workflow Stages",
        "| Stage | E | M | U | NA | AU | Highlighted Deviations / Unknowns |",
        "|---|---|---|---|---|---|---|",
    ]
    for st in report.get("stages") or []:
        c = st.get("counts") or {}
        flagged = ", ".join(st.get("deviations", []) + st.get("unknowns", [])) or "none"
        lines.append(f"| `{st['stage']}` | {c.get('E', 0)} | {c.get('M', 0)} | {c.get('U', 0)} | {c.get('NA', 0)} | {c.get('AU', 0)} | {flagged} |")

    lines.extend(["", "## Highlighted Deviations, Blocks & Unknowns"])
    lines.extend(_render_highlight_lines(summary.get("highlights") or report.get("highlights") or {}))
    return "\n".join(lines) + "\n"
