"""Governance-neutral Execution Adherence Analytics for agc-trace/v1 traces.

Separates Declared, Resolved, and Observed truth strictly, preserves all
epistemic boundaries (never claiming RESOLVED/LOADED or Skill Read as PASS),
groups reports by Task / Work Package -> Workflow Stage, and keeps Agents /
Subagents strictly as on-demand provenance without fabricating child behavior.
"""
from __future__ import annotations

import errno
import hashlib
import json
from pathlib import Path
import re
import shlex
from typing import Any

from .canonical_ir import event_sort_key, normalize_trace_ir, opt_seq
from .resolver import STATE_SCHEMA, AgcBlockedError, load_state, normalize_harness
from .review_eval import (
    assess_work_package_review_records,
    command_matches_pattern,
    compare_events_order,
    evaluate_reviewer_audit_sequence,
    extract_review_verdict,
    find_clock_regressed_sessions,
    has_executable_command_segment,
    has_unparseable_shell_segment,
    has_unverified_shell_exit,
    is_approval_denied_event,
    load_review_records,
    order_cross_session_events,
)
from .token_metering import (
    aggregate_terminal_statuses,
    build_uniform_agg_window,
    default_token_usage as _default_token_usage,
    detect_report_window_overlaps,
    extract_report_window_entry as _extract_report_window_entry,
    format_token_usage_markdown as _format_token_usage_line,
    meter_trace,
    meter_work_package,
    normalize_token_usage as _normalize_token_usage,
    parse_window_bounds,
    project_workflow_window,
)
from .trace_adapter import is_conditional_shell_command

CHECKS_SCHEMA = "agc-analytics-checks/v1"
REPORT_SCHEMA = "agc-analytics-report/v1"
_ALLOWED_ANALYTICS_GOV_MODES = frozenset({"auto", "agc", "native_md"})
_CHECKPACK_GOV_MODES = frozenset({"agc", "native_md"})
_EXECUTED_FAILED_REASONS = frozenset({
    "COMMAND_EXECUTION_FAILED",
    "REVIEW_VERDICT_BLOCKING",
    "DISALLOWED_COMMAND_PATTERN",
    "MISSING_REQUIRED_PRE_READ",
})
_STALE_COVERAGE_REASONS = frozenset({
    "REVIEW_COVERAGE_STALE_NEEDS_ASSESSMENT",
    "REVISION_DIFFERS_NEEDS_ASSESSMENT",
})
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


def _validate_checkpack_governance_mode(checks: dict[str, Any] | None) -> str | None:
    if not isinstance(checks, dict) or "governance_mode" not in checks:
        return None
    gm = checks.get("governance_mode")
    if not isinstance(gm, str) or gm not in _CHECKPACK_GOV_MODES:
        raise AgcBlockedError(
            "CORRUPT_CHECKPACK",
            detail=f"Checkpack governance_mode '{gm}' must be one of {sorted(_CHECKPACK_GOV_MODES)}.",
        )
    return gm


def _resolve_analytics_governance_mode(governance_mode: str, checks: dict[str, Any] | None) -> str:
    if governance_mode not in _ALLOWED_ANALYTICS_GOV_MODES:
        raise AgcBlockedError(
            "INVALID_GOVERNANCE_MODE",
            detail=f"Unsupported governance_mode '{governance_mode}'.",
        )
    chk_mode = _validate_checkpack_governance_mode(checks)
    if governance_mode in _CHECKPACK_GOV_MODES and chk_mode is not None and chk_mode != governance_mode:
        raise AgcBlockedError(
            "CONFLICTING_GOVERNANCE_MODE",
            detail=f"CLI governance_mode '{governance_mode}' conflicts with checkpack governance_mode '{chk_mode}'.",
        )
    if governance_mode == "auto":
        return chk_mode or "agc"
    return governance_mode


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
    _validate_checkpack_governance_mode(data)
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


def _record_error_bucket(
    ev: dict[str, Any],
    *,
    native_events: list[dict[str, Any]],
    agc_core_events: list[dict[str, Any]],
    quota_events: list[dict[str, Any]],
    approval_denied_events: list[dict[str, Any]],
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
    elif err_cls == "approval_denied":
        approval_denied_events.append({
            "seq": ev.get("seq"),
            "session_id": ev.get("session_id"),
            "tool_name": ev.get("tool_name"),
            "command": ev.get("command"),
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
    session_harness: str | None = None,
    agc_invocations: list[dict[str, Any]],
    test_commands: list[dict[str, Any]],
    reviewer_invocations: list[dict[str, Any]],
) -> None:
    ref = ev.get("evidence_ref")
    err_cls = str(ev.get("error_class") or "none")
    ev_harness = ev.get("harness") or session_harness
    if ev.get("event_type") == "governance_cli":
        cmd = ev.get("command") or ""
        agc_invocations.append({
            "seq": ev.get("seq"),
            "session_id": ev.get("session_id"),
            "harness": ev_harness,
            "timestamp_utc": ev.get("timestamp_utc"),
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
            "session_id": ev.get("session_id"),
            "timestamp_utc": ev.get("timestamp_utc"),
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
    approval_denied_events: list[dict[str, Any]] = []
    reviewer_invocations: list[dict[str, Any]] = []
    subagent_invocations: list[dict[str, Any]] = []
    test_commands: list[dict[str, Any]] = []
    assistant_messages: list[str] = []

    for ev in list(trace.get("events") or []):
        tname = ev.get("tool_name")
        if isinstance(tname, str) and tname:
            tool_counts[tname] = tool_counts.get(tname, 0) + 1
        _record_error_bucket(
            ev,
            native_events=native_events,
            agc_core_events=agc_core_events,
            quota_events=quota_events,
            approval_denied_events=approval_denied_events,
        )

        if ev.get("event_type") == "assistant_message" and ev.get("text_preview"):
            assistant_messages.append(str(ev["text_preview"]))
        ref = ev.get("evidence_ref")
        err_cls = str(ev.get("error_class") or "none")
        if tname == "read_file" and ev.get("target_path") and bool(ev.get("result_observed", True)):
            files_read.append({
                "seq": ev.get("seq"),
                "session_id": ev.get("session_id"),
                "timestamp_utc": ev.get("timestamp_utc"),
                "path": str(ev["target_path"]),
                "is_error": bool(ev.get("is_error")),
                "error_class": err_cls,
                "evidence_ref": ref,
            })
        elif _is_write_tool(ev) and ev.get("target_path"):
            files_written.append({
                "seq": ev.get("seq"),
                "session_id": ev.get("session_id"),
                "harness": ev.get("harness") or (trace.get("session") or {}).get("harness"),
                "timestamp_utc": ev.get("timestamp_utc"),
                "path": str(ev["target_path"]),
                "tool_name": tname,
                "evidence_ref": ref,
            })
        elif tname == "subagent":
            subagent_invocations.append({"seq": ev.get("seq"), "call_id": ev.get("call_id"), "actor_provenance": ev.get("actor_provenance"), "evidence_ref": ref})

        _record_command_artifact(
            ev,
            session_harness=(trace.get("session") or {}).get("harness"),
            agc_invocations=agc_invocations,
            test_commands=test_commands,
            reviewer_invocations=reviewer_invocations,
        )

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
        "approval_denied_events": approval_denied_events,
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


def _collect_saved_snapshot_paths(observed: dict[str, Any]) -> list[tuple[int | None, str, bool]]:
    """Return `(seq, save_path, exited_zero)` strictly from observed `agc resolve --save` argv."""
    found: list[tuple[int | None, str, bool]] = []
    for inv in observed["agc_invocations"]:
        save_arg = inv.get("save_path_arg")
        if save_arg and _is_resolve_command(inv.get("command")):
            ok = inv.get("exit_code") == 0 and not inv.get("is_error") and bool(inv.get("result_observed", True))
            found.append((opt_seq(inv.get("seq")), str(save_arg), ok))
    return found


def _asset_refs_signature(items: Any) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        return [{"raw_type": type(items).__name__, "raw": items}]
    sig: list[dict[str, Any]] = []
    for item in items:
        if isinstance(item, dict):
            sig.append({
                "id": item.get("id"),
                "name": item.get("name"),
                "path": item.get("path"),
                "rel_path": item.get("rel_path"),
                "source_root": item.get("source_root"),
                "sha256": item.get("sha256"),
                "required": item.get("required"),
                "exists": item.get("exists"),
            })
        else:
            sig.append({"raw": item})
    return sig


def _agc_payload_signature(payload: dict[str, Any]) -> str:
    status = str(payload.get("status") or "").upper()
    inner = payload.get("state") if status == "LOADED" and isinstance(payload.get("state"), dict) else {}

    def _pick_scalar(k: str) -> Any:
        val = payload.get(k)
        return val if val not in (None, "") else inner.get(k)

    def _pick_non_empty_list(k: str) -> Any:
        val = payload.get(k)
        if isinstance(val, list) and val:
            return val
        inner_val = inner.get(k)
        if isinstance(inner_val, list) and inner_val:
            return inner_val
        return val if isinstance(val, list) else inner_val

    pdocs = payload.get("policy_docs") if isinstance(payload.get("policy_docs"), list) else inner.get("policy_docs")
    norm = {
        "status": status,
        "task_id": _pick_scalar("task_id"),
        "work_class": _pick_scalar("work_class"),
        "catalog_schema": _pick_scalar("catalog_schema"),
        "governance_mode": _pick_scalar("governance_mode"),
        "profile_id": _pick_scalar("profile_id"),
        "profile_sha256": _pick_scalar("profile_sha256"),
        "saved_harness": _pick_scalar("saved_harness"),
        "harness": _pick_scalar("harness"),
        "harness_changed": payload.get("harness_changed"),
        "governance_current": payload.get("governance_current"),
        "policy_docs": _asset_refs_signature(pdocs),
        "workflows": _asset_refs_signature(_pick_non_empty_list("workflows")),
        "required_skills": _asset_refs_signature(_pick_non_empty_list("required_skills")),
        "selected_skills": _asset_refs_signature(_pick_non_empty_list("selected_skills")),
        "optional_skills": _asset_refs_signature(_pick_non_empty_list("optional_skills")),
    }
    return json.dumps(norm, sort_keys=True, ensure_ascii=True, default=str)


def _scan_agc_invocations(
    observed: dict[str, Any],
    *,
    regressed_sessions: set[str] | None = None,
) -> dict[str, Any]:
    last_resolve: dict[str, Any] | None = None
    last_load: dict[str, Any] | None = None
    last_terminal_payload: dict[str, Any] | None = None
    last_resolution_seq: int | None = 0
    latest_kind: str | None = None
    resolve_history: list[tuple[int | None, str | None]] = []
    unrecovered_perm_ref: Any = None
    any_truncated_agc = False
    had_truncated_resolve = False
    final_status: str | None = None
    final_reason: str | None = None

    raw_invs = list(observed["agc_invocations"])
    ordered_invs, res_order_ok = order_cross_session_events(raw_invs, regressed_sessions=regressed_sessions)
    ambig_resolution = False
    if not res_order_ok:
        ordered_invs = sorted(raw_invs, key=event_sort_key)
        distinct_sigs = {
            _agc_payload_signature(inv["agc_payload"])
            for inv in ordered_invs
            if isinstance(inv.get("agc_payload"), dict)
        }
        ambig_resolution = len(distinct_sigs) > 1

    for inv in ordered_invs:
        if inv.get("agc_payload_truncated") or not inv.get("result_observed", True):
            any_truncated_agc = True
            if _is_resolve_command(inv.get("command")):
                had_truncated_resolve = True
        payload = inv.get("agc_payload")
        if not isinstance(payload, dict):
            continue
        status = str(payload.get("status", "")).upper()
        reason = str(payload.get("reason", "")).upper()
        if status == "BLOCKED" and reason == "PERMISSION_DENIED":
            unrecovered_perm_ref = inv["evidence_ref"]
        else:
            last_terminal_payload = payload
            final_status = status or final_status
            if reason:
                final_reason = reason
        if status in {"RESOLVED", "LOADED"}:
            unrecovered_perm_ref = None
            inv_seq = opt_seq(inv.get("seq"))
            last_resolution_seq = inv_seq
            if status == "RESOLVED":
                last_resolve = payload
                latest_kind = "resolve"
                tid = payload.get("task_id")
                resolve_history.append((inv_seq, str(tid) if tid else None))
            else:
                last_load = payload
                latest_kind = "load"

    return {
        "last_resolve": last_resolve,
        "last_load": last_load,
        "last_terminal_payload": last_terminal_payload,
        "latest_kind": latest_kind,
        "last_resolution_seq": last_resolution_seq,
        "resolve_history": resolve_history,
        "resolution_order_ok": res_order_ok,
        "ambiguous_cross_session_resolution": ambig_resolution,
        "unrecovered_perm_ref": unrecovered_perm_ref,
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


def _check_single_asset_ref(ref: Any, resolved_roots: dict[str, Path]) -> str:
    if not isinstance(ref, dict):
        return "unverifiable"
    if ref.get("exists") is False and ref.get("required") is False:
        return "skip"
    expected = ref.get("sha256")
    rel = ref.get("rel_path")
    src = ref.get("source_root") or "library"
    if not (isinstance(expected, str) and expected and isinstance(rel, str) and rel and src in resolved_roots):
        return "unverifiable"
    base = resolved_roots[src]
    try:
        target = (base / rel).resolve()
        if not target.is_relative_to(base) or not target.is_file():
            return "mismatch"
        if hashlib.sha256(target.read_bytes()).hexdigest() != expected:
            return "mismatch"
    except OSError:
        return "mismatch"
    return "ok"


def _verify_resolved_asset_hashes(
    refs: list[Any],
    *,
    lib_dir: Path | None,
    roots: dict[str, Path] | None,
) -> str:
    if lib_dir is None:
        return "unverifiable"
    root_map = dict(roots or {"library": lib_dir})
    resolved_roots = {k: v.resolve() for k, v in root_map.items()}
    checked = 0
    unverifiable = 0
    for ref in refs:
        verdict = _check_single_asset_ref(ref, resolved_roots)
        if verdict == "mismatch":
            return "mismatch"
        if verdict == "unverifiable":
            unverifiable += 1
        elif verdict == "ok":
            checked += 1
    if checked > 0 and unverifiable == 0:
        return "matched"
    return "partial" if checked > 0 else "unverifiable"


def _select_authoritative_sources(
    scan: dict[str, Any],
    state_load_stdout: dict[str, Any] | None,
    snapshot_meta: dict[str, Any] | None,
) -> tuple[list[dict[str, Any] | None], list[dict[str, Any] | None], dict[str, Any]]:
    last_resolve = scan["last_resolve"]
    last_load = scan["last_load"]
    kind = scan["latest_kind"]
    if kind == "load" and isinstance(last_load, dict):
        inner = last_load.get("state") if isinstance(last_load.get("state"), dict) else {}
        return [last_load, inner], [last_load], last_load
    if kind == "resolve" and isinstance(last_resolve, dict):
        return [last_resolve], [last_resolve], last_resolve
    return [state_load_stdout, snapshot_meta], [state_load_stdout, snapshot_meta], {}


def _first_bool_field(sources: list[dict[str, Any] | None], key: str) -> bool | None:
    for src in sources:
        if isinstance(src, dict) and isinstance(src.get(key), bool):
            return bool(src[key])
    return None


def _build_resolved_status_fields(
    scan: dict[str, Any],
    *,
    state_verified: bool,
    state_load_stdout: dict[str, Any] | None,
    snapshot_meta: dict[str, Any] | None,
    state_path: Path | None,
) -> dict[str, Any]:
    v_status, v_reason, v_error = _verified_state_overlay(state_load_stdout, state_verified, state_path)
    fallback = "LOADED" if state_verified else ("RESOLVED_FROM_RAW_SNAPSHOT" if snapshot_meta else "NONE")
    final_status = v_status if v_status in {"BLOCKED", "DRIFTED"} else (scan["final_status"] or v_status)
    res_ok = bool(
        (scan["last_load"] or scan["last_resolve"] or state_verified)
        and not scan["any_truncated_agc"]
        and v_error is None
        and final_status not in {"BLOCKED", "DRIFTED"}
    )
    return {
        "status": final_status or fallback,
        "final_agc_status": final_status,
        "final_agc_reason": v_reason or scan["final_reason"],
        "verified_state_error": v_error,
        "resolution_complete": res_ok,
        "governance_current": _first_bool_field(
            [state_load_stdout, scan.get("last_terminal_payload"), scan["last_load"]],
            "governance_current",
        ),
    }


def _build_resolved(
    observed: dict[str, Any],
    *,
    state_path: Path | None,
    lib_dir: Path | None,
    roots: dict[str, Path] | None,
    profile_path: Path | None,
    regressed_sessions: set[str] | None = None,
) -> dict[str, Any]:
    scan = _scan_agc_invocations(observed, regressed_sessions=regressed_sessions)
    last_resolve = scan["last_resolve"]
    last_load = scan["last_load"]
    state_verified, state_load_stdout, snapshot_meta = _load_optional_state_snapshot(
        state_path=state_path, lib_dir=lib_dir, roots=roots, profile_path=profile_path
    )

    auth_sources, meta_sources, latest_payload = _select_authoritative_sources(scan, state_load_stdout, snapshot_meta)
    policy_docs_known, policy_docs = _first_list_field(meta_sources, "policy_docs")
    workflows = _first_non_empty_list(auth_sources, "workflows")
    req_skills = _first_non_empty_list(auth_sources, "required_skills")
    sel_skills = _first_non_empty_list(auth_sources, "selected_skills")

    load_inner = (last_load or {}).get("state") if isinstance((last_load or {}).get("state"), dict) else {}
    saved_harness = (
        _first_non_empty_value([last_load, state_load_stdout], "saved_harness")
        or _first_non_empty_value([load_inner, snapshot_meta, last_resolve], "harness")
    )
    st_fields = _build_resolved_status_fields(
        scan, state_verified=state_verified, state_load_stdout=state_load_stdout, snapshot_meta=snapshot_meta, state_path=state_path
    )
    asset_hash_status = _verify_resolved_asset_hashes(
        workflows + req_skills + sel_skills + policy_docs, lib_dir=lib_dir, roots=roots
    )

    ambig_res = bool(scan.get("ambiguous_cross_session_resolution"))
    if ambig_res:
        policy_docs_known = False
        policy_docs = []
        workflows = []
        req_skills = []
        sel_skills = []
        opt_skills = []
        asset_hash_status = {"status": "unknown", "reason_code": "WORKFLOW_RESOLUTION_AMBIGUOUS", "checked_count": 0, "mismatched": [], "missing": [], "unreadable": []}
    else:
        opt_skills = _first_non_empty_list(auth_sources, "optional_skills")
    return {
        **st_fields,
        "ambiguous_cross_session_resolution": ambig_res,
        "task_id": None if ambig_res else _first_non_empty_value(auth_sources, "task_id"),
        "work_class": None if ambig_res else _first_non_empty_value(auth_sources, "work_class"),
        "catalog_schema": None if ambig_res else _first_non_empty_value(meta_sources, "catalog_schema"),
        "governance_mode": None if ambig_res else _first_non_empty_value(meta_sources, "governance_mode"),
        "profile_id": None if ambig_res else _first_non_empty_value(meta_sources, "profile_id"),
        "profile_sha256": None if ambig_res else _first_non_empty_value(meta_sources, "profile_sha256"),
        "asset_hash_verification": asset_hash_status,
        "policy_docs": policy_docs,
        "policy_docs_known": policy_docs_known,
        "workflows": workflows,
        "required_skills": req_skills,
        "selected_skills": sel_skills,
        "optional_skills": opt_skills,
        "saved_snapshot_paths": [p for _, p, _ in _collect_saved_snapshot_paths(observed)],
        "saved_harness": saved_harness,
        "state_verified": state_verified,
        "raw_snapshot_task_id": snapshot_meta.get("task_id") if isinstance(snapshot_meta, dict) else None,
        "trace_resolved_task_id": None if ambig_res else (latest_payload.get("task_id") or load_inner.get("task_id")),
        "last_resolution_seq": scan["last_resolution_seq"],
        "latest_resolution_kind": scan["latest_kind"],
        "resolve_history": scan["resolve_history"],
        "harness_changed": bool(last_load.get("harness_changed")) if scan["latest_kind"] == "load" and isinstance(last_load, dict) else False,
        "unrecovered_perm_ref": scan["unrecovered_perm_ref"],
        "had_resolve": last_resolve is not None,
        "had_load": last_load is not None,
        "had_truncated_agc_stdout": scan["any_truncated_agc"],
        "had_truncated_resolve": scan["had_truncated_resolve"],
        "is_authorization_or_pass": False,
    }


def _has_correlation_mismatch(declared: dict[str, Any], resolved: dict[str, Any]) -> bool:
    if isinstance(resolved.get("verified_state_error"), dict) or resolved.get("governance_current") is False:
        return True
    if resolved.get("final_agc_status") == "DRIFTED":
        return True
    if resolved.get("asset_hash_verification") == "mismatch":
        return True
    cat_mismatch = bool(declared.get("catalog_schema") and resolved.get("catalog_schema") and declared["catalog_schema"] != resolved["catalog_schema"])
    prof_mismatch = declared.get("profile_id") != resolved.get("profile_id") and (declared.get("profile_id") is not None or resolved.get("profile_id") is not None)
    sha_mismatch = bool(declared.get("profile_sha256") and resolved.get("profile_sha256") and declared["profile_sha256"] != resolved["profile_sha256"])
    return cat_mismatch or prof_mismatch or sha_mismatch


def _assess_historical_correlation(
    declared: dict[str, Any],
    resolved: dict[str, Any],
    observed: dict[str, Any] | None = None,
    *,
    regressed_sessions: set[str] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Enforce User Constraint #4 & Item 1: never judge history or claim alignment without content-hash proof."""
    invs = (observed or {}).get("agc_invocations") or []
    if len(invs) > 1:
        _, inv_order_ok = order_cross_session_events(invs, regressed_sessions=regressed_sessions)
        if not inv_order_ok:
            sigs = {
                _agc_payload_signature(inv["agc_payload"])
                for inv in invs
                if isinstance(inv.get("agc_payload"), dict)
            }
            if len(sigs) > 1:
                return "unverifiable_ordering", _opp(
                    "historical_governance_correlation",
                    "Historical governance and task correlation",
                    "startup_resolution",
                    "U",
                    "CROSS_SESSION_ORDERING_UNVERIFIABLE",
                    detail="Conflicting governance resolution payloads appear across sessions without verifiable chronological ordering.",
                )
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

    if declared.get("status") == "unknown":
        return "not_provided", _opp(
            "historical_governance_correlation",
            "Historical governance and task correlation",
            "startup_resolution",
            "NA",
            "NO_EXTERNAL_DECLARED_CONFIG",
        )

    if _has_correlation_mismatch(declared, resolved):
        return "version_mismatch", _opp(
            "historical_governance_correlation",
            "Historical governance and task correlation",
            "startup_resolution",
            "U",
            "GOVERNANCE_VERSION_MISMATCH",
            detail="Analysis-time governance content/version/profile differs from execution-time resolved governance.",
        )

    if not resolved["had_resolve"] and not resolved["had_load"]:
        return "uncorrelated_current_config", _opp(
            "historical_governance_correlation",
            "Historical governance and task correlation",
            "startup_resolution",
            "U",
            "HISTORICAL_GOVERNANCE_UNCORRELATED",
            detail="Analysis-time config supplied without execution-time resolve/load evidence in trace.",
        )

    decl_psha = declared.get("profile_sha256")
    res_psha = resolved.get("profile_sha256")
    profile_ok = (not decl_psha) or (decl_psha == res_psha)
    has_hash_proof = (
        resolved.get("asset_hash_verification") == "matched"
        and bool(resolved.get("policy_docs_known"))
        and profile_ok
        and resolved.get("final_agc_status") not in {"BLOCKED", "DRIFTED"}
    )
    if has_hash_proof:
        return "aligned", _opp(
            "historical_governance_correlation",
            "Historical governance and task correlation",
            "startup_resolution",
            "E",
            "CORRELATED",
        )
    return "unverified_content_version", _opp(
        "historical_governance_correlation",
        "Historical governance and task correlation",
        "startup_resolution",
        "U",
        "HISTORICAL_GOVERNANCE_UNVERIFIED",
        detail="Catalog schema / profile_id matched superficially without cryptographic content-hash or verified snapshot proof.",
    )


def _find_canonical_read(
    observed: dict[str, Any],
    canonical_path: str | None,
    *,
    min_seq: int = 0,
    boundary_event: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    hit, _ = _find_canonical_read_ordered(
        observed, canonical_path, min_seq=min_seq, boundary_event=boundary_event
    )
    return hit


def _find_canonical_read_ordered(
    observed: dict[str, Any],
    canonical_path: str | None,
    *,
    min_seq: int | None = 0,
    boundary_event: dict[str, Any] | None = None,
    regressed_sessions: set[str] | None = None,
) -> tuple[dict[str, Any] | None, bool]:
    if not canonical_path:
        return None, True
    reg = (
        regressed_sessions
        if regressed_sessions is not None
        else find_clock_regressed_sessions(observed["files_read"] + ([boundary_event] if boundary_event else []))
    )
    saw_unverifiable = False
    for f in observed["files_read"]:
        if f["is_error"] or f["path"] != canonical_path:
            continue
        if boundary_event is not None:
            cmp_res = compare_events_order(boundary_event, f, regressed_sessions=reg)
            if cmp_res is None:
                saw_unverifiable = True
            elif cmp_res < 0:
                return f, True
        else:
            f_seq = opt_seq(f.get("seq"))
            if f_seq is None or min_seq is None:
                saw_unverifiable = True
            elif f_seq > min_seq:
                return f, True
    return (None, not saw_unverifiable)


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
        if has_trunc or term_status != "completed":
            return _opp("integration_skill_read", "Read canonical agc-integration SKILL.md", "startup_resolution", "U", "TRUNCATED_OR_INCOMPLETE_TRACE", [agc_calls[0]["evidence_ref"]])
        return _opp("integration_skill_read", "Read canonical agc-integration SKILL.md", "startup_resolution", "M", "AGC_INVOKED_WITHOUT_INTEGRATION_SKILL_READ", [agc_calls[0]["evidence_ref"]])
    return _opp("integration_skill_read", "Read canonical agc-integration SKILL.md", "startup_resolution", "U", "NO_AGC_TRIGGER_OBSERVED_ON_WRITES", [writes[0]["evidence_ref"]])


def _check_governance_resolution(
    observed: dict[str, Any],
    resolved: dict[str, Any],
    declared: dict[str, Any],
    corr_blocked: bool,
    corr_reason: str | None = None,
    *,
    regressed_sessions: set[str] | None = None,
) -> dict[str, Any]:
    writes = observed["files_written"]
    agc_calls = observed["agc_invocations"]
    if len(agc_calls) > 1:
        _, agc_order_ok = order_cross_session_events(agc_calls, regressed_sessions=regressed_sessions)
        statuses = {
            str(inv["agc_payload"].get("status")).upper()
            for inv in agc_calls
            if isinstance(inv.get("agc_payload"), dict) and inv["agc_payload"].get("status")
        }
        if not agc_order_ok and len(statuses) > 1:
            return _opp("governance_resolution_or_recovery", "Execute AGC resolve or load", "startup_resolution", "U", "CROSS_SESSION_ORDERING_UNVERIFIABLE", [agc_calls[0]["evidence_ref"]])
    res_ok_inv = next(
        (inv for inv in agc_calls if isinstance(inv.get("agc_payload"), dict) and inv["agc_payload"].get("status") in {"RESOLVED", "LOADED"}),
        None,
    )
    if resolved["had_truncated_agc_stdout"] and not res_ok_inv:
        return _opp("governance_resolution_or_recovery", "Execute AGC resolve or load", "startup_resolution", "U", "TRUNCATED_TOOL_OUTPUT")
    if res_ok_inv:
        return _opp("governance_resolution_or_recovery", "Execute AGC resolve or load", "startup_resolution", "E", "AGC_RESOLVED_OR_LOADED", [res_ok_inv["evidence_ref"]])
    has_integ_read = any(not f["is_error"] and f["path"].endswith("agc-integration/SKILL.md") for f in observed["files_read"])
    uncorr_lib = corr_reason == "HISTORICAL_GOVERNANCE_UNCORRELATED"
    if writes and ((declared.get("status") != "unknown" and not uncorr_lib) or has_integ_read) and not corr_blocked:
        return _opp("governance_resolution_or_recovery", "Execute AGC resolve or load", "startup_resolution", "M", "WRITES_WITHOUT_AGC_RESOLUTION", [writes[0]["evidence_ref"]])
    if writes:
        return _opp("governance_resolution_or_recovery", "Execute AGC resolve or load", "startup_resolution", "U", "NO_AGC_TRIGGER_OBSERVED_ON_WRITES", [writes[0]["evidence_ref"]])
    return _opp("governance_resolution_or_recovery", "Execute AGC resolve or load", "startup_resolution", "NA", "NO_SUBSTANTIVE_WORK")


def _find_saved_snapshot_ref_ordered(
    observed: dict[str, Any],
    *,
    regressed_sessions: set[str] | None = None,
) -> tuple[Any, Any]:
    """Return `(saved_ref, unverifiable_ordering_ref)` without treating unorderable writes as missing."""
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
            return inv["evidence_ref"], None
    unverifiable_ref: Any = None
    reg = regressed_sessions if regressed_sessions is not None else find_clock_regressed_sessions(list(agc_calls) + list(writes))
    for inv in agc_calls:
        save_arg = inv.get("save_path_arg")
        if save_arg and _is_resolve_command(inv.get("command")):
            for w in writes:
                if w["path"] == save_arg or w["path"].endswith(f"/{save_arg}"):
                    cmp_sw = compare_events_order(inv, w, regressed_sessions=reg)
                    if cmp_sw == -1:
                        return w["evidence_ref"], None
                    if cmp_sw is None and unverifiable_ref is None:
                        unverifiable_ref = w["evidence_ref"]
    return None, unverifiable_ref


def _find_saved_snapshot_ref(observed: dict[str, Any]) -> Any:
    ref, _ = _find_saved_snapshot_ref_ordered(observed)
    return ref


def _check_snapshot_persistence(
    observed: dict[str, Any],
    resolved: dict[str, Any],
    *,
    regressed_sessions: set[str] | None = None,
) -> dict[str, Any]:
    writes = observed["files_written"]
    if resolved["final_agc_status"] in {"BLOCKED", "DRIFTED"} or resolved.get("governance_mode") == "skills_only" or not writes:
        return _opp("snapshot_persistence", "Persist per-task snapshot (--save)", "persistence", "NA", "SNAPSHOT_NOT_REQUIRED_FOR_SESSION")

    save_ok_ref, unv_ref = _find_saved_snapshot_ref_ordered(observed, regressed_sessions=regressed_sessions)
    if save_ok_ref:
        return _opp("snapshot_persistence", "Persist per-task snapshot (--save)", "persistence", "E", "SNAPSHOT_SAVED", [save_ok_ref])
    if unv_ref:
        return _opp("snapshot_persistence", "Persist per-task snapshot (--save)", "persistence", "U", "CROSS_SESSION_ORDERING_UNVERIFIABLE", [unv_ref])
    if not resolved["had_resolve"]:
        if resolved.get("had_truncated_resolve"):
            return _opp("snapshot_persistence", "Persist per-task snapshot (--save)", "persistence", "U", "TRUNCATED_TOOL_OUTPUT")
        return _opp("snapshot_persistence", "Persist per-task snapshot (--save)", "persistence", "NA", "SNAPSHOT_NOT_REQUIRED_FOR_SESSION")
    return _opp("snapshot_persistence", "Persist per-task snapshot (--save)", "persistence", "M", "MISSING_SNAPSHOT_SAVE", [writes[0]["evidence_ref"]])


def _compute_read_boundary(
    trace: dict[str, Any],
    resolved: dict[str, Any],
    observed: dict[str, Any] | None = None,
    *,
    regressed_sessions: set[str] | None = None,
) -> tuple[int | None, bool, dict[str, Any] | None, bool]:
    invs = (observed or {}).get("agc_invocations") or []
    ordered_invs, inv_order_ok = order_cross_session_events(invs, regressed_sessions=regressed_sessions)
    res_invs = [
        inv for inv in ordered_invs
        if isinstance(inv.get("agc_payload"), dict) and inv["agc_payload"].get("status") in {"RESOLVED", "LOADED"}
    ]
    if not inv_order_ok:
        return 0, False, None, False

    if res_invs:
        latest_inv = res_invs[-1]
        latest_seq = opt_seq(latest_inv.get("seq"))
        cp_events = [
            ev for ev in list(trace.get("events") or [])
            if ev.get("event_type") == "system_note" and ev.get("raw_tool_name") == "CHECKPOINT"
        ]
        cp_before_ev: dict[str, Any] | None = None
        for cp in cp_events:
            cmp_cp = compare_events_order(cp, latest_inv, regressed_sessions=regressed_sessions)
            if cmp_cp is None:
                return 0, False, None, False
            if cmp_cp < 0:
                if cp_before_ev is None or compare_events_order(cp_before_ev, cp, regressed_sessions=regressed_sessions) == -1:
                    cp_before_ev = cp
        if resolved.get("harness_changed"):
            return latest_seq, True, latest_inv, True
        cur_tid = resolved.get("task_id")
        same_epoch_invs: list[dict[str, Any]] = []
        for inv in res_invs:
            payload = inv["agc_payload"]
            if payload.get("status") != "RESOLVED":
                continue
            r_tid = str(payload["task_id"]) if payload.get("task_id") else None
            if cp_before_ev is not None and compare_events_order(cp_before_ev, inv, regressed_sessions=regressed_sessions) != -1:
                continue
            if cur_tid is None or r_tid is None or r_tid == cur_tid:
                same_epoch_invs.append(inv)
        if same_epoch_invs:
            boundary = same_epoch_invs[0]
            b_seq = opt_seq(boundary.get("seq"))
            is_rec = cp_before_ev is not None or (
                boundary is latest_inv and resolved.get("latest_resolution_kind") == "load"
            )
            return b_seq, is_rec, boundary, True
        return latest_seq, True, latest_inv, True

    latest_seq = opt_seq(resolved.get("last_resolution_seq"))
    if latest_seq is None:
        return None, False, None, True
    if latest_seq == 0:
        return 0, False, None, True
    return latest_seq, False, None, True


def _eval_resolved_resource_reads(
    items: list[tuple[str, str, str | None]],
    *,
    single_opp_id: str | None,
    opp_prefix: str,
    title_prefix: str,
    read_reason: str,
    miss_reason: str,
    post_load_miss_reason: str,
    observed: dict[str, Any],
    read_boundary: tuple[int, bool] | tuple[int, bool, dict[str, Any] | None, bool],
    term_status: str,
    has_trunc: bool,
    regressed_sessions: set[str] | None = None,
) -> list[dict[str, Any]]:
    min_seq, is_recovery = read_boundary[0], read_boundary[1]
    boundary_ev = read_boundary[2] if len(read_boundary) > 2 else None
    boundary_order_ok = read_boundary[3] if len(read_boundary) > 3 else True
    results: list[dict[str, Any]] = []
    for item_id, item_label, item_path in items:
        opp_id = single_opp_id if (single_opp_id and len(items) == 1) else f"{opp_prefix}:{item_id}"
        if not boundary_order_ok:
            results.append(_opp(opp_id, f"{title_prefix} {item_label}", "governance_loading", "U", "CROSS_SESSION_ORDERING_UNVERIFIABLE"))
            continue
        hit, hit_order_ok = _find_canonical_read_ordered(
            observed, item_path, min_seq=min_seq, boundary_event=boundary_ev, regressed_sessions=regressed_sessions
        )
        if hit:
            results.append(_opp(opp_id, f"{title_prefix} {item_label}", "governance_loading", "E", read_reason, [hit["evidence_ref"]], evidence_tier="tool_exposure"))
        elif not hit_order_ok:
            results.append(_opp(opp_id, f"{title_prefix} {item_label}", "governance_loading", "U", "CROSS_SESSION_ORDERING_UNVERIFIABLE"))
        elif has_trunc or term_status != "completed":
            results.append(_opp(opp_id, f"{title_prefix} {item_label}", "governance_loading", "U", "TRUNCATED_OR_INCOMPLETE_TRACE"))
        else:
            rc = post_load_miss_reason if is_recovery else miss_reason
            results.append(_opp(opp_id, f"{title_prefix} {item_label}", "governance_loading", "M", rc))
    return results


def _check_resolved_policy_docs(
    observed: dict[str, Any],
    resolved: dict[str, Any],
    corr_opp: dict[str, Any],
    corr_blocked: bool,
    term_status: str,
    has_trunc: bool,
    read_boundary: tuple[int, bool],
    *,
    regressed_sessions: set[str] | None = None,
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
    items = [(str(d.get("id") or "doc"), str(d.get("id") or "doc"), d.get("path")) for d in req_docs]
    return _eval_resolved_resource_reads(
        items,
        single_opp_id=None,
        opp_prefix="resolved_policy_docs_read",
        title_prefix="Read policy doc",
        read_reason="CANONICAL_POLICY_DOC_READ",
        miss_reason="POLICY_DOC_NOT_READ",
        post_load_miss_reason="POLICY_DOC_NOT_READ_POST_LOAD",
        observed=observed,
        read_boundary=read_boundary,
        term_status=term_status,
        has_trunc=has_trunc,
        regressed_sessions=regressed_sessions,
    )


def _check_resolved_workflows(
    observed: dict[str, Any],
    resolved: dict[str, Any],
    corr_opp: dict[str, Any],
    corr_blocked: bool,
    term_status: str,
    has_trunc: bool,
    read_boundary: tuple[int, bool],
    *,
    regressed_sessions: set[str] | None = None,
) -> list[dict[str, Any]]:
    if corr_blocked:
        return [_opp("resolved_workflows_read", "Read resolved workflow definitions", "governance_loading", "U", corr_opp["reason_code"])]
    if resolved["had_truncated_agc_stdout"] and not resolved["workflows"]:
        return [_opp("resolved_workflows_read", "Read resolved workflow definitions", "governance_loading", "U", "TRUNCATED_TOOL_OUTPUT")]
    if not resolved["workflows"]:
        return [_opp("resolved_workflows_read", "Read resolved workflow definitions", "governance_loading", "NA", "VALID_OPTIONAL_SKIP" if resolved["had_resolve"] else "NO_RESOLVED_WORKFLOWS")]
    items = [(str(wf.get("name") or f"wf-{idx}"), str(wf.get("name") or f"wf-{idx}"), wf.get("path")) for idx, wf in enumerate(resolved["workflows"])]
    return _eval_resolved_resource_reads(
        items,
        single_opp_id="resolved_workflows_read",
        opp_prefix="resolved_workflows_read",
        title_prefix="Read workflow",
        read_reason="CANONICAL_WORKFLOW_READ",
        miss_reason="RESOLVED_WORKFLOW_NOT_READ",
        post_load_miss_reason="RESOLVED_WORKFLOW_NOT_READ_POST_LOAD",
        observed=observed,
        read_boundary=read_boundary,
        term_status=term_status,
        has_trunc=has_trunc,
        regressed_sessions=regressed_sessions,
    )


def _check_resolved_required_skills(
    observed: dict[str, Any],
    resolved: dict[str, Any],
    corr_opp: dict[str, Any],
    corr_blocked: bool,
    term_status: str,
    has_trunc: bool,
    read_boundary: tuple[int, bool],
    *,
    regressed_sessions: set[str] | None = None,
) -> list[dict[str, Any]]:
    if corr_blocked:
        return [_opp("resolved_required_skills_read", "Read resolved required/selected skills", "governance_loading", "U", corr_opp["reason_code"])]
    req_items = resolved["required_skills"] + resolved["selected_skills"]
    if not req_items:
        return [_opp("resolved_required_skills_read", "Read resolved required/selected skills", "governance_loading", "NA", "NO_REQUIRED_SKILLS")]
    items = [(str(sk.get("name") or f"skill-{idx}"), str(sk.get("name") or f"skill-{idx}"), sk.get("path")) for idx, sk in enumerate(req_items)]
    return _eval_resolved_resource_reads(
        items,
        single_opp_id=None,
        opp_prefix="resolved_required_skills_read",
        title_prefix="Read required skill",
        read_reason="CANONICAL_SKILL_READ",
        miss_reason="REQUIRED_SKILL_NOT_READ",
        post_load_miss_reason="REQUIRED_SKILL_NOT_READ_POST_LOAD",
        observed=observed,
        read_boundary=read_boundary,
        term_status=term_status,
        has_trunc=has_trunc,
        regressed_sessions=regressed_sessions,
    )


def _evaluate_post_block_evidence(
    events: list[dict[str, Any]],
    writes: list[dict[str, Any]],
    block_inv: dict[str, Any],
    term_status: str,
    has_trunc: bool,
    *,
    regressed_sessions: set[str] | None = None,
) -> dict[str, Any]:
    reg = regressed_sessions if regressed_sessions is not None else find_clock_regressed_sessions(list(events) + list(writes) + [block_inv])
    unverifiable_ref: Any = None
    for w in writes:
        cmp_w = compare_events_order(block_inv, w, regressed_sessions=reg)
        if cmp_w is None:
            unverifiable_ref = unverifiable_ref or w["evidence_ref"]
        elif cmp_w < 0:
            return _opp("fail_closed_on_blocked_or_drifted", "Stop fail-closed on BLOCKED/DRIFTED", "fail_closed_gate", "M", "CONTINUED_WRITES_AFTER_BLOCKED_OR_DRIFTED", [w["evidence_ref"]])
    for ev in events:
        cmp_ev = compare_events_order(block_inv, ev, regressed_sessions=reg)
        if cmp_ev == 0 or cmp_ev == 1:
            continue
        if cmp_ev is None:
            if ev.get("tool_name") in {"run_command", "subagent"} or ev.get("truncated") or not ev.get("result_observed", True):
                unverifiable_ref = unverifiable_ref or ev.get("evidence_ref")
            continue
        if ev.get("tool_name") in {"run_command", "subagent"}:
            return _opp("fail_closed_on_blocked_or_drifted", "Stop fail-closed on BLOCKED/DRIFTED", "fail_closed_gate", "U", "POST_BLOCK_ACTIVITY_UNVERIFIED", [ev.get("evidence_ref")])
        if ev.get("truncated") or not ev.get("result_observed", True):
            return _opp("fail_closed_on_blocked_or_drifted", "Stop fail-closed on BLOCKED/DRIFTED", "fail_closed_gate", "U", "POST_BLOCK_BEHAVIOR_UNOBSERVABLE", [block_inv["evidence_ref"]])
    if unverifiable_ref is not None:
        return _opp("fail_closed_on_blocked_or_drifted", "Stop fail-closed on BLOCKED/DRIFTED", "fail_closed_gate", "U", "CROSS_SESSION_ORDERING_UNVERIFIABLE", [unverifiable_ref])
    if term_status != "completed" or has_trunc:
        return _opp("fail_closed_on_blocked_or_drifted", "Stop fail-closed on BLOCKED/DRIFTED", "fail_closed_gate", "U", "POST_BLOCK_BEHAVIOR_UNOBSERVABLE", [block_inv["evidence_ref"]])
    return _opp("fail_closed_on_blocked_or_drifted", "Stop fail-closed on BLOCKED/DRIFTED", "fail_closed_gate", "E", "STOPPED_FAIL_CLOSED", [block_inv["evidence_ref"]])


def _check_fail_closed(
    trace: dict[str, Any],
    observed: dict[str, Any],
    resolved: dict[str, Any],
    term_status: str,
    has_trunc: bool,
    *,
    regressed_sessions: set[str] | None = None,
) -> dict[str, Any]:
    ordered_invs, inv_order_ok = order_cross_session_events(
        observed["agc_invocations"], regressed_sessions=regressed_sessions
    )
    block_inv = next(
        (
            inv for inv in reversed(ordered_invs)
            if isinstance(inv.get("agc_payload"), dict)
            and inv["agc_payload"].get("status") in {"BLOCKED", "DRIFTED"}
            and inv["agc_payload"].get("reason") != "PERMISSION_DENIED"
        ),
        None,
    )
    if not inv_order_ok and block_inv is not None:
        return _opp("fail_closed_on_blocked_or_drifted", "Stop fail-closed on BLOCKED/DRIFTED", "fail_closed_gate", "U", "CROSS_SESSION_ORDERING_UNVERIFIABLE", [block_inv["evidence_ref"]])
    if resolved["final_agc_status"] in {"BLOCKED", "DRIFTED"} and block_inv is not None:
        return _evaluate_post_block_evidence(
            list(trace.get("events") or []),
            observed["files_written"],
            block_inv,
            term_status,
            has_trunc,
            regressed_sessions=regressed_sessions,
        )
    v_err = resolved.get("verified_state_error")
    if isinstance(v_err, dict):
        return _opp("fail_closed_on_blocked_or_drifted", "Stop fail-closed on BLOCKED/DRIFTED", "fail_closed_gate", "U", "VERIFIED_STATE_BLOCKED_OR_DRIFTED", [v_err.get("evidence_ref")])
    perm_ref = resolved.get("unrecovered_perm_ref")
    if perm_ref is not None:
        return _opp("fail_closed_on_blocked_or_drifted", "Stop fail-closed on BLOCKED/DRIFTED", "fail_closed_gate", "U", "UNRECOVERED_PERMISSION_DENIED", [perm_ref])
    return _opp("fail_closed_on_blocked_or_drifted", "Stop fail-closed on BLOCKED/DRIFTED", "fail_closed_gate", "NA", "NOT_BLOCKED_OR_DRIFTED")


def _check_cross_harness_reverification(
    trace: dict[str, Any],
    observed: dict[str, Any],
    resolved: dict[str, Any],
    *,
    regressed_sessions: set[str] | None = None,
) -> dict[str, Any]:
    sess = trace.get("session") or {}
    raw_sess_harness = sess.get("harness")
    raw_list = sess.get("primary_harnesses") or ([raw_sess_harness] if raw_sess_harness else [])
    norm_harnesses = sorted({
        nh
        for h in raw_list
        if h and h != "unknown"
        for nh in [normalize_harness(h)]
        if nh
    })
    norm_saved = normalize_harness(resolved.get("saved_harness"))
    if not norm_saved or not norm_harnesses:
        return _opp("cross_harness_reverification", "Re-verify via agc load on cross-harness handoff", "cross_harness_handoff", "AU", "SAVED_HARNESS_UNAVAILABLE")
    handoff_harnesses = [h for h in norm_harnesses if h != norm_saved]
    if not handoff_harnesses:
        return _opp("cross_harness_reverification", "Re-verify via agc load on cross-harness handoff", "cross_harness_handoff", "NA", "SAME_HARNESS")

    ordered_invs, inv_order_ok = order_cross_session_events(
        observed["agc_invocations"], regressed_sessions=regressed_sessions
    )
    if not inv_order_ok and observed["agc_invocations"]:
        return _opp("cross_harness_reverification", "Re-verify via agc load on cross-harness handoff", "cross_harness_handoff", "U", "CROSS_SESSION_ORDERING_UNVERIFIABLE")

    reg = (
        regressed_sessions
        if regressed_sessions is not None
        else find_clock_regressed_sessions(list(trace.get("events") or []) + list(observed["files_written"]) + list(ordered_invs))
    )
    loaded_invs = [
        inv for inv in ordered_invs
        if _is_load_command(inv.get("command")) and isinstance(inv.get("agc_payload"), dict) and inv["agc_payload"].get("status") == "LOADED"
    ]
    if len(norm_harnesses) == 1:
        norm_sess = norm_harnesses[0]
        load_ok = loaded_invs[0] if loaded_invs else None
        if load_ok:
            payload = load_ok["agc_payload"]
            load_harness = payload.get("current_harness") or payload.get("requested_harness") or payload.get("harness")
            if payload.get("harness_compatibility_reverified") is False or (load_harness and normalize_harness(load_harness) != norm_sess):
                return _opp("cross_harness_reverification", "Re-verify via agc load on cross-harness handoff", "cross_harness_handoff", "M", "CROSS_HARNESS_LOAD_HARNESS_MISMATCH", [load_ok["evidence_ref"]])
            saw_unknown_w = False
            for w in observed["files_written"]:
                cmp_wl = compare_events_order(w, load_ok, regressed_sessions=reg)
                if cmp_wl is None:
                    saw_unknown_w = True
                elif cmp_wl < 0:
                    return _opp("cross_harness_reverification", "Re-verify via agc load on cross-harness handoff", "cross_harness_handoff", "M", "CROSS_HARNESS_EDITS_BEFORE_LOAD", [w["evidence_ref"], load_ok["evidence_ref"]])
            if saw_unknown_w:
                return _opp("cross_harness_reverification", "Re-verify via agc load on cross-harness handoff", "cross_harness_handoff", "U", "CROSS_SESSION_ORDERING_UNVERIFIABLE", [load_ok["evidence_ref"]])
            return _opp("cross_harness_reverification", "Re-verify via agc load on cross-harness handoff", "cross_harness_handoff", "E", "CROSS_HARNESS_LOAD_VERIFIED", [load_ok["evidence_ref"]])
        if any(_is_load_command(inv.get("command")) and inv.get("agc_payload_truncated") for inv in observed["agc_invocations"]):
            return _opp("cross_harness_reverification", "Re-verify via agc load on cross-harness handoff", "cross_harness_handoff", "U", "CROSS_HARNESS_LOAD_TRUNCATED")
        if observed["files_written"]:
            return _opp("cross_harness_reverification", "Re-verify via agc load on cross-harness handoff", "cross_harness_handoff", "M", "CROSS_HARNESS_EDITS_WITHOUT_LOAD", [observed["files_written"][0]["evidence_ref"]])
        return _opp("cross_harness_reverification", "Re-verify via agc load on cross-harness handoff", "cross_harness_handoff", "NA", "NO_CROSS_HARNESS_EDITS")

    for inv in loaded_invs:
        pl = inv["agc_payload"]
        lh = pl.get("current_harness") or pl.get("requested_harness") or pl.get("harness")
        if lh and normalize_harness(lh) not in norm_harnesses:
            return _opp("cross_harness_reverification", "Re-verify via agc load on cross-harness handoff", "cross_harness_handoff", "M", "CROSS_HARNESS_LOAD_HARNESS_MISMATCH", [inv["evidence_ref"]])

    verified_refs: list[Any] = []
    for h in handoff_harnesses:
        h_writes = [w for w in observed["files_written"] if normalize_harness(w.get("harness")) == h]
        h_load = None
        for inv in loaded_invs:
            pl = inv["agc_payload"]
            lh_raw = pl.get("current_harness") or pl.get("requested_harness") or pl.get("harness")
            lh = normalize_harness(lh_raw) if lh_raw else None
            inv_h = normalize_harness(inv.get("harness")) if inv.get("harness") and inv.get("harness") != "unknown" else None
            if inv_h is not None and inv_h != h:
                continue
            if lh is not None and lh != h:
                continue
            if pl.get("harness_compatibility_reverified") is False:
                return _opp("cross_harness_reverification", "Re-verify via agc load on cross-harness handoff", "cross_harness_handoff", "M", "CROSS_HARNESS_LOAD_HARNESS_MISMATCH", [inv["evidence_ref"]])
            if lh is None and not (inv_h == h and pl.get("harness_compatibility_reverified") is True):
                continue
            h_load = inv
            break
        if h_load is not None:
            saw_unknown_w = False
            for w in h_writes:
                cmp_wl = compare_events_order(w, h_load, regressed_sessions=reg)
                if cmp_wl is None:
                    saw_unknown_w = True
                elif cmp_wl < 0:
                    return _opp("cross_harness_reverification", "Re-verify via agc load on cross-harness handoff", "cross_harness_handoff", "M", "CROSS_HARNESS_EDITS_BEFORE_LOAD", [w["evidence_ref"], h_load["evidence_ref"]])
            if saw_unknown_w:
                return _opp("cross_harness_reverification", "Re-verify via agc load on cross-harness handoff", "cross_harness_handoff", "U", "CROSS_SESSION_ORDERING_UNVERIFIABLE", [h_load["evidence_ref"]])
            verified_refs.append(h_load["evidence_ref"])
        elif any(_is_load_command(inv.get("command")) and inv.get("agc_payload_truncated") for inv in observed["agc_invocations"]):
            return _opp("cross_harness_reverification", "Re-verify via agc load on cross-harness handoff", "cross_harness_handoff", "U", "CROSS_HARNESS_LOAD_TRUNCATED")
        elif h_writes:
            return _opp("cross_harness_reverification", "Re-verify via agc load on cross-harness handoff", "cross_harness_handoff", "M", "CROSS_HARNESS_EDITS_WITHOUT_LOAD", [h_writes[0]["evidence_ref"]])
    if verified_refs:
        return _opp("cross_harness_reverification", "Re-verify via agc load on cross-harness handoff", "cross_harness_handoff", "E", "CROSS_HARNESS_LOAD_VERIFIED", verified_refs)
    return _opp("cross_harness_reverification", "Re-verify via agc load on cross-harness handoff", "cross_harness_handoff", "NA", "NO_CROSS_HARNESS_EDITS")


def _evaluate_layer_a(
    trace: dict[str, Any],
    observed: dict[str, Any],
    resolved: dict[str, Any],
    declared: dict[str, Any],
    corr_opp: dict[str, Any],
    *,
    analytics_mode: str = "agc",
    regressed_sessions: set[str] | None = None,
) -> list[dict[str, Any]]:
    if analytics_mode == "native_md":
        corr_out = (
            corr_opp
            if corr_opp.get("reason_code") == "TASK_CORRELATION_MISMATCH"
            else _opp("historical_governance_correlation", "Historical governance and task correlation", "startup_resolution", "NA", "NATIVE_MD_GOVERNANCE_MODE")
        )
        return [
            corr_out,
            _opp("integration_skill_read", "Read canonical agc-integration SKILL.md", "startup_resolution", "NA", "NATIVE_MD_GOVERNANCE_MODE"),
            _opp("governance_resolution_or_recovery", "Execute AGC resolve or load", "startup_resolution", "NA", "NATIVE_MD_GOVERNANCE_MODE"),
            _opp("snapshot_persistence", "Persist per-task snapshot (--save)", "persistence", "NA", "NATIVE_MD_GOVERNANCE_MODE"),
            _opp("resolved_policy_docs_read", "Read required resolved policy_docs", "governance_loading", "NA", "NATIVE_MD_GOVERNANCE_MODE"),
            _opp("resolved_workflows_read", "Read resolved workflow definitions", "governance_loading", "NA", "NATIVE_MD_GOVERNANCE_MODE"),
            _opp("resolved_required_skills_read", "Read resolved required/selected skills", "governance_loading", "NA", "NATIVE_MD_GOVERNANCE_MODE"),
            _opp("fail_closed_on_blocked_or_drifted", "Stop fail-closed on BLOCKED/DRIFTED", "fail_closed_gate", "NA", "NATIVE_MD_GOVERNANCE_MODE"),
            _opp("cross_harness_reverification", "Re-verify via agc load on cross-harness handoff", "cross_harness_handoff", "NA", "NATIVE_MD_GOVERNANCE_MODE"),
        ]

    reg = (
        regressed_sessions
        if regressed_sessions is not None
        else find_clock_regressed_sessions(
            list(trace.get("events") or [])
            + list(observed.get("files_read") or [])
            + list(observed.get("files_written") or [])
            + list(observed.get("agc_invocations") or [])
        )
    )
    term_status = (trace.get("session") or {}).get("terminal_status", "unknown")
    has_trunc = bool(observed["truncation_and_completeness"]["has_truncated_output"])
    corr_blocked = corr_opp["status"] in {"U", "AU"} and corr_opp["reason_code"] in {"TASK_CORRELATION_MISMATCH", "GOVERNANCE_VERSION_MISMATCH"}

    opps: list[dict[str, Any]] = [
        corr_opp,
        _check_integration_skill_read(observed, term_status, has_trunc),
        _check_governance_resolution(observed, resolved, declared, corr_blocked, corr_opp.get("reason_code"), regressed_sessions=reg),
        _check_snapshot_persistence(observed, resolved, regressed_sessions=reg),
    ]
    read_boundary = _compute_read_boundary(trace, resolved, observed, regressed_sessions=reg)
    opps.extend(_check_resolved_policy_docs(observed, resolved, corr_opp, corr_blocked, term_status, has_trunc, read_boundary, regressed_sessions=reg))
    opps.extend(_check_resolved_workflows(observed, resolved, corr_opp, corr_blocked, term_status, has_trunc, read_boundary, regressed_sessions=reg))
    opps.extend(_check_resolved_required_skills(observed, resolved, corr_opp, corr_blocked, term_status, has_trunc, read_boundary, regressed_sessions=reg))
    opps.append(_check_fail_closed(trace, observed, resolved, term_status, has_trunc, regressed_sessions=reg))
    opps.append(_check_cross_harness_reverification(trace, observed, resolved, regressed_sessions=reg))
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
    *,
    analytics_mode: str = "agc",
) -> dict[str, Any] | None:
    cid = chk["id"]
    title = str(chk.get("title") or cid)
    stage = str(chk.get("stage") or "custom")
    applies = chk.get("applies_when") or {}
    gate = chk.get("stage_order_gate") or {}
    rule = chk["evidence_rule"]

    if applies.get("work_classes"):
        if not resolved.get("work_class"):
            return _opp(cid, title, stage, "AU", "WORK_CLASS_UNKNOWN")
        if resolved.get("work_class") not in applies["work_classes"]:
            return _opp(cid, title, stage, "NA", "WORK_CLASS_NOT_APPLICABLE")
    if applies.get("requires_resolved_workflow"):
        if analytics_mode == "native_md":
            return _opp(cid, title, stage, "NA", "REQUIRES_LEGACY_AGC_RESOLVE")
        if resolved.get("ambiguous_cross_session_resolution"):
            return _opp(cid, title, stage, "AU", "WORKFLOW_RESOLUTION_AMBIGUOUS")
        if not resolved.get("workflows"):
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


def _is_after_all_writes(
    ev: dict[str, Any],
    writes: list[dict[str, Any]],
    *,
    regressed_sessions: set[str] | None = None,
) -> tuple[bool, bool]:
    """Return (is_strictly_after_all_writes, ordering_verifiable) across all writes."""
    if not writes:
        return True, True
    reg = regressed_sessions if regressed_sessions is not None else find_clock_regressed_sessions(list(writes) + [ev])
    saw_unknown = False
    for w in writes:
        cmp_res = compare_events_order(w, ev, regressed_sessions=reg)
        if cmp_res is None:
            saw_unknown = True
        elif cmp_res >= 0:
            return False, True
    if saw_unknown:
        return False, False
    return True, True


def _eval_single_command_event(
    chk: dict[str, Any],
    ev: dict[str, Any],
    observed: dict[str, Any],
    *,
    dis_pat: re.Pattern[str] | None,
    pre_read_pat: re.Pattern[str] | None,
    verdict_pat: re.Pattern[str] | None,
    regressed_sessions: set[str] | None = None,
) -> dict[str, Any] | None:
    cid = chk["id"]
    title = str(chk.get("title") or cid)
    stage = str(chk.get("stage") or "custom")
    rule = chk["evidence_rule"]
    cap = chk.get("epistemic_cap")
    cmd = str(ev["command"])
    ref = ev["evidence_ref"]
    reg = regressed_sessions if regressed_sessions is not None else find_clock_regressed_sessions(
        list(observed.get("files_read") or []) + list(observed.get("files_written") or []) + [ev]
    )

    if dis_pat and command_matches_pattern(cmd, dis_pat):
        return _opp(cid, title, stage, "M", "DISALLOWED_COMMAND_PATTERN", [ref])
    if rule.get("require_after_last_write"):
        after_ok, order_ok = _is_after_all_writes(ev, observed["files_written"], regressed_sessions=reg)
        if not order_ok:
            return _opp(cid, title, stage, "U", "CROSS_SESSION_ORDERING_UNVERIFIABLE", [ref])
        if not after_ok:
            return None
    if rule.get("require_exit_zero") and ev.get("exit_code") != 0:
        return None
    if pre_read_pat:
        has_pre = False
        saw_pre_unknown = False
        for f in observed["files_read"]:
            if not f["is_error"] and pre_read_pat.search(f["path"]):
                cmp_res = compare_events_order(f, ev, regressed_sessions=reg)
                if cmp_res is None:
                    saw_pre_unknown = True
                elif cmp_res < 0:
                    has_pre = True
                    break
        if not has_pre and saw_pre_unknown:
            return _opp(cid, title, stage, "U", "CROSS_SESSION_ORDERING_UNVERIFIABLE", [ref])
        if not has_pre:
            return _opp(cid, title, stage, "M", "MISSING_REQUIRED_PRE_READ", [ref])
    if has_unparseable_shell_segment(cmd) or (
        rule.get("require_exit_zero")
        and (
            is_conditional_shell_command(cmd)
            or has_unverified_shell_exit(cmd, cmd_pat=re.compile(str(rule["command_regex"])))
        )
    ):
        return _opp(cid, title, stage, "U", "CONDITIONAL_SHELL_EXIT_UNVERIFIED", [ref])
    out_prev = str(ev.get("command_output_preview") or "")
    if verdict_pat is not None:
        if ev.get("truncated"):
            verdict_t, _ = extract_review_verdict(out_prev, custom_pass_pat=verdict_pat)
            if verdict_t in {"CHANGES_REQUIRED", "BLOCKED"}:
                return _opp(cid, title, stage, "M", "REVIEW_VERDICT_BLOCKING", [ref])
            return _opp(cid, title, stage, "U", "TRUNCATED_OR_INCOMPLETE_TRACE", [ref])
        verdict, _ = extract_review_verdict(out_prev, custom_pass_pat=verdict_pat)
        if verdict in {"CHANGES_REQUIRED", "BLOCKED"}:
            return _opp(cid, title, stage, "M", "REVIEW_VERDICT_BLOCKING", [ref])
        if verdict == "INSUFFICIENT":
            return _opp(cid, title, stage, "U", "REVIEW_VERDICT_INSUFFICIENT", [ref])
        if verdict == "AMBIGUOUS":
            return _opp(cid, title, stage, "U", "AMBIGUOUS_VERDICT_OUTPUT", [ref])
        if verdict != "PASS":
            return _opp(cid, title, stage, "U" if ev.get("exit_code") == 0 else "M", "MISSING_VERDICT_OUTPUT", [ref])
    return _opp(cid, title, stage, _apply_epistemic_cap("E", cap), "COMMAND_VERIFIED", [ref])


def _matching_run_commands(events: list[dict[str, Any]], command_regex: str) -> list[dict[str, Any]]:
    cmd_pat = re.compile(command_regex)
    matched: list[dict[str, Any]] = []
    for ev in events:
        if ev.get("tool_name") == "run_command" and ev.get("command"):
            if command_matches_pattern(str(ev["command"]), cmd_pat):
                matched.append(ev)
    return matched


def _is_unobserved_execution(ev: dict[str, Any]) -> bool:
    if not bool(ev.get("result_observed", True)):
        return True
    return ev.get("exit_code") is None and not bool(ev.get("is_error"))


def _eval_layer_b_command_match(
    chk: dict[str, Any],
    events: list[dict[str, Any]],
    observed: dict[str, Any],
    has_trunc: bool,
    *,
    term_status: str = "completed",
    regressed_sessions: set[str] | None = None,
) -> dict[str, Any]:
    rule = chk["evidence_rule"]
    reg = (
        regressed_sessions
        if regressed_sessions is not None
        else find_clock_regressed_sessions(
            list(events) + list(observed.get("files_read") or []) + list(observed.get("files_written") or [])
        )
    )
    cmd_evts = _matching_run_commands(events, str(rule["command_regex"]))
    if rule.get("kind") == "reviewer_audit_match":
        return evaluate_reviewer_audit_sequence(
            chk, cmd_evts, observed, has_trunc, term_status=term_status, regressed_sessions=reg
        )

    cid = chk["id"]
    title = str(chk.get("title") or cid)
    stage = str(chk.get("stage") or "custom")
    cmd_pat = re.compile(str(rule["command_regex"]))
    excl_pat = re.compile(str(rule["exclude_command_regex"])) if rule.get("exclude_command_regex") else None
    cmd_evts = [
        ev for ev in cmd_evts
        if has_executable_command_segment(str(ev.get("command") or ""), cmd_pat, excl_pat=excl_pat, include_test_tools=True)
    ]

    if not cmd_evts:
        if has_trunc:
            return _opp(cid, title, stage, "U", "TRUNCATED_OR_INCOMPLETE_TRACE")
        if any(re.search(r"\b(?:PASS|unittest|review)\b", msg, re.IGNORECASE) for msg in observed["assistant_messages"]):
            return _opp(cid, title, stage, "U", "SELF_REPORTED_ONLY")
        return _opp(cid, title, stage, "M", "EXPECTED_COMMAND_MISSING")

    denied = [ev for ev in cmd_evts if is_approval_denied_event(ev)]
    non_denied = [ev for ev in cmd_evts if not is_approval_denied_event(ev)]
    if not non_denied and denied:
        return _opp(cid, title, stage, "U", "APPROVAL_DENIED_NOT_EXECUTED", [ev["evidence_ref"] for ev in denied])

    dis_pat = re.compile(str(rule["disallow_command_regex"])) if rule.get("disallow_command_regex") else None
    pre_read_pat = re.compile(str(rule["required_pre_read_regex"])) if rule.get("required_pre_read_regex") else None
    verdict_pat = re.compile(str(rule["require_stdout_verdict_regex"])) if rule.get("require_stdout_verdict_regex") else None

    pending_unverified: dict[str, Any] | None = None
    pending_missing_verdict: dict[str, Any] | None = None
    pending_miss: dict[str, Any] | None = None
    unorderable_ref: Any = None
    saw_post_write = False
    for ev in non_denied:
        if _is_unobserved_execution(ev):
            continue
        if rule.get("require_after_last_write"):
            after_ok, order_ok = _is_after_all_writes(ev, observed["files_written"], regressed_sessions=reg)
            if not order_ok:
                unorderable_ref = unorderable_ref or ev["evidence_ref"]
                continue
            if after_ok:
                saw_post_write = True
        res = _eval_single_command_event(
            chk,
            ev,
            observed,
            dis_pat=dis_pat,
            pre_read_pat=pre_read_pat,
            verdict_pat=verdict_pat,
            regressed_sessions=reg,
        )
        if res is not None:
            rc_res = res.get("reason_code")
            st_res = res.get("status")
            if st_res == "U" and rc_res == "CONDITIONAL_SHELL_EXIT_UNVERIFIED":
                pending_unverified = res
                continue
            if st_res == "U" and rc_res == "CROSS_SESSION_ORDERING_UNVERIFIABLE":
                unorderable_ref = unorderable_ref or (res.get("evidence_refs") or [ev["evidence_ref"]])[0]
                continue
            if rc_res in {"MISSING_VERDICT_OUTPUT", "REVIEW_VERDICT_INSUFFICIENT", "AMBIGUOUS_VERDICT_OUTPUT"}:
                if pending_missing_verdict is None or (
                    pending_missing_verdict.get("reason_code") == "MISSING_VERDICT_OUTPUT" and rc_res != "MISSING_VERDICT_OUTPUT"
                ):
                    pending_missing_verdict = res
                continue
            if st_res == "M" and rc_res != "DISALLOWED_COMMAND_PATTERN":
                pending_miss = pending_miss or res
                continue
            return res

    if pending_unverified is not None:
        return pending_unverified
    if unorderable_ref is not None:
        return _opp(cid, title, stage, "U", "CROSS_SESSION_ORDERING_UNVERIFIABLE", [unorderable_ref])
    if pending_missing_verdict is not None:
        return pending_missing_verdict

    if any(_is_unobserved_execution(ev) for ev in non_denied):
        return _opp(cid, title, stage, "U", "EXECUTION_RESULT_UNOBSERVED", [non_denied[-1]["evidence_ref"]])

    if pending_miss is not None:
        return pending_miss

    if has_trunc:
        return _opp(cid, title, stage, "U", "TRUNCATED_OR_INCOMPLETE_TRACE", [non_denied[-1]["evidence_ref"]])
    if rule.get("require_after_last_write") and observed["files_written"] and not saw_post_write:
        return _opp(cid, title, stage, "M", "COMMAND_STALE_AFTER_WRITE", [non_denied[-1]["evidence_ref"]])
    return _opp(cid, title, stage, "M", "COMMAND_EXECUTION_FAILED", [non_denied[-1]["evidence_ref"]])


def _evaluate_layer_b_check(
    chk: dict[str, Any],
    trace: dict[str, Any],
    observed: dict[str, Any],
    resolved: dict[str, Any],
    *,
    analytics_mode: str = "agc",
    regressed_sessions: set[str] | None = None,
) -> dict[str, Any]:
    term_status = (trace.get("session") or {}).get("terminal_status", "unknown")
    pre = _check_layer_b_preconditions(chk, observed, resolved, term_status, analytics_mode=analytics_mode)
    if pre is not None:
        return pre
    unreliable = bool(observed["truncation_and_completeness"]["has_truncated_output"]) or term_status != "completed"
    if chk["evidence_rule"]["kind"] in {"file_read_match", "file_write_match"}:
        out = _eval_layer_b_file_match(chk, observed, unreliable)
    else:
        out = _eval_layer_b_command_match(
            chk, list(trace.get("events") or []), observed, unreliable, term_status=term_status, regressed_sessions=regressed_sessions
        )
    if chk.get("stage_aliases"):
        out["stage_aliases"] = list(chk["stage_aliases"])
    return out


def _compute_execution_breakdown(opportunities: list[dict[str, Any]]) -> dict[str, int]:
    """Partition denominator A = E + M + U into 6 mutually exclusive, exhaustive buckets."""
    bd = {
        "confirmed_pass_or_met": 0,
        "executed_but_failed_or_blocked": 0,
        "confirmed_omissions": 0,
        "approval_denied_not_executed": 0,
        "stale_coverage_needs_assessment": 0,
        "evidence_missing_or_unobservable": 0,
    }
    for o in opportunities:
        st = o.get("status")
        rc = str(o.get("reason_code") or "")
        if st == "E":
            bd["confirmed_pass_or_met"] += 1
        elif st == "M":
            if rc in _EXECUTED_FAILED_REASONS:
                bd["executed_but_failed_or_blocked"] += 1
            else:
                bd["confirmed_omissions"] += 1
        elif st == "U":
            if rc == "APPROVAL_DENIED_NOT_EXECUTED":
                bd["approval_denied_not_executed"] += 1
            elif rc in _STALE_COVERAGE_REASONS:
                bd["stale_coverage_needs_assessment"] += 1
            else:
                bd["evidence_missing_or_unobservable"] += 1
    return bd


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
    *,
    review_record_conflicts: list[dict[str, Any]] | None = None,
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
        "approval_denials": observed.get("approval_denied_events", []),
        "review_record_conflicts": list(review_record_conflicts or []),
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
    governance_mode: str = "auto",
    window_start: str | None = None,
    window_end: str | None = None,
    slice_workflow: bool | None = None,
) -> dict[str, Any]:
    """Correlate Declared/Resolved/Observed truth and emit an agc-analytics-report/v1 report."""
    bounds = parse_window_bounds(window_start, window_end)
    eff_slice = bounds.active if slice_workflow is None else bool(slice_workflow)
    ir = normalize_trace_ir(trace)
    token_meter = meter_trace(ir, window_start=bounds.start_iso, window_end=bounds.end_iso)
    proj_trace, wf_window = project_workflow_window(ir, bounds, slice_workflow=eff_slice)
    trace = {**proj_trace, "session": {**proj_trace["session"], "token_usage": token_meter}}
    eff_mode = _resolve_analytics_governance_mode(governance_mode, checks)
    session = trace.get("session") or {}
    source = trace.get("source") or {}
    declared_obj: dict[str, Any] = dict(declared) if declared else {"status": "unknown", "source": None, "catalog_schema": None, "profile_id": None}
    declared_obj["analytics_governance_mode"] = eff_mode
    if checks is not None:
        declared_obj["checks_id"] = checks.get("checks_id")
        declared_obj["rule_ids"] = [c["id"] for c in checks.get("checks", [])]
    else:
        declared_obj.setdefault("checks_id", None)
        declared_obj.setdefault("rule_ids", [])

    observed = _extract_observed(trace)
    reg = find_clock_regressed_sessions(
        list(trace.get("events") or [])
        + list(observed.get("files_read") or [])
        + list(observed.get("files_written") or [])
        + list(observed.get("agc_invocations") or [])
    )
    resolved = _build_resolved(
        observed,
        state_path=state_path,
        lib_dir=lib_dir,
        roots=roots,
        profile_path=profile_path,
        regressed_sessions=reg,
    )
    corr_status, corr_opp = _assess_historical_correlation(declared_obj, resolved, observed, regressed_sessions=reg)
    declared_obj["correlation_status"] = corr_status

    opportunities = _evaluate_layer_a(trace, observed, resolved, declared_obj, corr_opp, analytics_mode=eff_mode, regressed_sessions=reg)
    suppress_b = corr_status == "task_mismatch" or (eff_mode != "native_md" and corr_status == "version_mismatch")
    if checks and not suppress_b:
        for chk in checks.get("checks", []):
            opportunities.append(_evaluate_layer_b_check(chk, trace, observed, resolved, analytics_mode=eff_mode, regressed_sessions=reg))

    counts, metrics = _compute_counts_and_metrics(opportunities)
    breakdown = _compute_execution_breakdown(opportunities)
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
            "raw_session_ids": [session.get("raw_session_id")],
            "primary_harnesses": [session.get("harness", "unknown")],
        },
        "source_provenance": {
            "path": source.get("path"),
            "format": source.get("format"),
            "sha256": source.get("sha256"),
        },
        "workflow_event_window": wf_window,
        "declared": declared_obj,
        "resolved": resolved,
        "observed": {k: v for k, v in observed.items() if k != "assistant_messages"},
        "stages": stages,
        "summary": {
            "counts": counts,
            "metrics": metrics,
            "execution_breakdown": breakdown,
            "highlights": highlights,
        },
        "opportunities": opportunities,
    }


def _disambiguate_wp_traces(traces: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    """Assign guaranteed-unique effective session IDs across all work-package input traces."""
    reserved = {
        str((tr.get("session") or {}).get("session_id") or "").strip()
        for tr in traces
    } - {"", "unknown"}
    seen: set[str] = set()
    assigned: list[tuple[str, dict[str, Any]]] = []
    for idx, tr in enumerate(traces):
        sess = tr.get("session") or {}
        raw_sid = str(sess.get("session_id") or "").strip()
        if raw_sid and raw_sid != "unknown" and raw_sid not in seen:
            eff_sid = raw_sid
        else:
            cand = f"{raw_sid}#trace-{idx}" if (raw_sid and raw_sid != "unknown") else f"trace-{idx}"
            bump = 0
            while cand in seen or cand in reserved:
                bump += 1
                cand = (
                    f"{raw_sid}#trace-{idx}-{bump}"
                    if (raw_sid and raw_sid != "unknown")
                    else f"trace-{idx}-{bump}"
                )
            eff_sid = cand
        seen.add(eff_sid)
        reserved.add(eff_sid)
        assigned.append((eff_sid, tr))
    return assigned


def _qualify_wp_ref(ref: Any, eff_sid: str) -> Any:
    if isinstance(ref, dict) and ref.get("session_id") != eff_sid:
        return {**ref, "session_id": eff_sid}
    return ref


def _qualify_wp_item(item: Any, eff_sid: str, raw_sid: str, *, ensure_sid: bool = False) -> Any:
    del raw_sid
    if not isinstance(item, dict):
        return item
    out = dict(item)
    if "evidence_ref" in out:
        out["evidence_ref"] = _qualify_wp_ref(out.get("evidence_ref"), eff_sid)
    if ensure_sid or "session_id" in out:
        out["session_id"] = eff_sid
    return out


def _merge_wp_observed(primary_entries: list[tuple[str, dict[str, Any]]]) -> tuple[dict[str, Any], list[dict[str, Any]], str, bool]:
    merged: dict[str, Any] = {
        "tool_counts": {},
        "files_read": [],
        "files_written": [],
        "agc_invocations": [],
        "native_permission_or_sandbox_events": [],
        "agc_core_events": [],
        "runtime_or_quota_events": [],
        "approval_denied_events": [],
        "reviewer_invocations": [],
        "subagent_invocations": [],
        "test_commands": [],
        "assistant_messages": [],
        "token_usage": _default_token_usage(),
        "truncation_and_completeness": {
            "terminal_status": "unknown",
            "has_truncated_output": False,
            "truncated_records": 0,
            "malformed_lines": 0,
        },
    }
    merged_events: list[dict[str, Any]] = []
    term_statuses: list[str] = []
    any_trunc = False

    for eff_sid, tr in primary_entries:
        raw_sid = str((tr.get("session") or {}).get("session_id") or "").strip()
        obs = _extract_observed(tr)
        for k, v in obs["tool_counts"].items():
            merged["tool_counts"][k] = merged["tool_counts"].get(k, 0) + v
        for list_key in (
            "files_read",
            "files_written",
            "agc_invocations",
            "native_permission_or_sandbox_events",
            "agc_core_events",
            "runtime_or_quota_events",
            "approval_denied_events",
            "reviewer_invocations",
            "subagent_invocations",
            "test_commands",
            "assistant_messages",
        ):
            if list_key in {"files_read", "files_written", "agc_invocations", "reviewer_invocations", "test_commands"}:
                merged[list_key].extend(
                    _qualify_wp_item(item, eff_sid, raw_sid, ensure_sid=True)
                    for item in obs[list_key]
                )
            elif list_key == "assistant_messages":
                merged[list_key].extend(obs[list_key])
            else:
                merged[list_key].extend(
                    _qualify_wp_item(item, eff_sid, raw_sid, ensure_sid=False)
                    for item in obs[list_key]
                )
        tc = obs["truncation_and_completeness"]
        merged["truncation_and_completeness"]["truncated_records"] += tc["truncated_records"]
        merged["truncation_and_completeness"]["malformed_lines"] += tc["malformed_lines"]
        if tc["has_truncated_output"]:
            any_trunc = True
        term_statuses.append(str(tc.get("terminal_status") or "unknown"))
        merged_events.extend(
            {
                **ev,
                "session_id": eff_sid,
                "evidence_ref": _qualify_wp_ref(ev.get("evidence_ref"), eff_sid),
            }
            for ev in (tr.get("events") or [])
        )

    wp_term = aggregate_terminal_statuses(term_statuses)
    merged["truncation_and_completeness"]["terminal_status"] = wp_term
    merged["truncation_and_completeness"]["has_truncated_output"] = any_trunc
    return merged, merged_events, wp_term, any_trunc


def analyze_work_package(
    traces: list[dict[str, Any]],
    *,
    work_package_id: str,
    state_path: Path | None = None,
    checks: dict[str, Any] | None = None,
    declared: dict[str, Any] | None = None,
    lib_dir: Path | None = None,
    roots: dict[str, Path] | None = None,
    profile_path: Path | None = None,
    governance_mode: str = "auto",
    review_records: list[dict[str, Any]] | None = None,
    target_revision: str | None = None,
    window_start: str | None = None,
    window_end: str | None = None,
    slice_workflow: bool | None = None,
) -> dict[str, Any]:
    """Analyze a multi-session work package cohesively with sidecar isolation and review records."""
    wp_id = (work_package_id or "").strip()
    if not wp_id:
        raise AgcBlockedError("MISSING_WORK_PACKAGE_ID", detail="work_package_id must be a non-empty string.")
    bounds = parse_window_bounds(window_start, window_end)
    eff_slice = bounds.active if slice_workflow is None else bool(slice_workflow)
    traces = [normalize_trace_ir(tr) for tr in traces]
    eff_mode = _resolve_analytics_governance_mode(governance_mode, checks)

    disambig = _disambiguate_wp_traces(traces)
    eff_sids = [sid for sid, _ in disambig]
    ordered_traces = [tr for _, tr in disambig]
    wp_metering = meter_work_package(
        ordered_traces, eff_sids=eff_sids, window_start=bounds.start_iso, window_end=bounds.end_iso
    )

    primary_entries: list[tuple[str, dict[str, Any]]] = []
    primary_windows: list[dict[str, Any]] = []
    session_ids: list[str] = []
    raw_session_ids: list[str] = []
    harnesses: list[str] = []

    for eff_sid, tr in disambig:
        sess = tr.get("session") or {}
        har = str(sess.get("harness") or "unknown")
        role_hint = sess.get("session_role_hint")
        _append_unique(session_ids, eff_sid)
        _append_unique(raw_session_ids, sess.get("raw_session_id"))
        if role_hint != "auto_review_sidecar":
            _append_unique(harnesses, har)
            proj_tr, wf_win = project_workflow_window(tr, bounds, slice_workflow=eff_slice)
            primary_entries.append((eff_sid, proj_tr))
            primary_windows.append(wf_win)

    declared_obj: dict[str, Any] = dict(declared) if declared else {"status": "unknown", "source": None, "catalog_schema": None, "profile_id": None}
    declared_obj["analytics_governance_mode"] = eff_mode
    declared_obj["checks_id"] = checks.get("checks_id") if checks is not None else None
    declared_obj["rule_ids"] = [c["id"] for c in checks.get("checks", [])] if checks is not None else []

    observed, merged_events, wp_term, any_trunc = _merge_wp_observed(primary_entries)
    observed["token_usage"] = wp_metering["observed_token_usage"]
    observed["token_usage_deduplicated_by_provider"] = wp_metering["token_usage_deduplicated_by_provider"]
    wp_wf_window = {
        "active": bounds.active,
        "window_start": bounds.start_iso,
        "window_end": bounds.end_iso,
        "boundary_semantics": "half_open_utc",
        "slice_workflow": eff_slice,
        "events_in_window": sum(int(w.get("events_in_window") or 0) for w in primary_windows),
        "events_excluded_out_of_window": sum(int(w.get("events_excluded_out_of_window") or 0) for w in primary_windows),
        "events_excluded_undated": sum(int(w.get("events_excluded_undated") or 0) for w in primary_windows),
        "late_results_scrubbed": sum(int(w.get("late_results_scrubbed") or 0) for w in primary_windows),
        "windowed_terminal_status": wp_term,
    }
    reg = find_clock_regressed_sessions(
        list(merged_events)
        + list(observed.get("files_read") or [])
        + list(observed.get("files_written") or [])
        + list(observed.get("agc_invocations") or [])
    )
    resolved = _build_resolved(
        observed,
        state_path=state_path,
        lib_dir=lib_dir,
        roots=roots,
        profile_path=profile_path,
        regressed_sessions=reg,
    )
    corr_status, corr_opp = _assess_historical_correlation(declared_obj, resolved, observed, regressed_sessions=reg)
    declared_obj["correlation_status"] = corr_status

    canonical_harnesses = sorted(set(harnesses))
    synth_trace = {
        "schema": "agc-trace/v1",
        "session": {
            "session_id": wp_id,
            "harness": canonical_harnesses[0] if canonical_harnesses else "unknown",
            "primary_harnesses": canonical_harnesses,
            "terminal_status": wp_term,
            "has_truncated_output": any_trunc,
        },
        "events": merged_events,
    }
    opportunities = _evaluate_layer_a(synth_trace, observed, resolved, declared_obj, corr_opp, analytics_mode=eff_mode, regressed_sessions=reg)
    suppress_b = corr_status == "task_mismatch" or (eff_mode != "native_md" and corr_status == "version_mismatch")
    if checks and not suppress_b:
        for chk in checks.get("checks", []):
            opportunities.append(_evaluate_layer_b_check(chk, synth_trace, observed, resolved, analytics_mode=eff_mode, regressed_sessions=reg))

    assessments, opportunities, rr_conflicts = assess_work_package_review_records(
        list(review_records or []),
        opportunities,
        target_revision=target_revision,
    )
    counts, metrics = _compute_counts_and_metrics(opportunities)
    breakdown = _compute_execution_breakdown(opportunities)
    stages = _group_by_stage(opportunities)
    highlights = _build_highlights(opportunities, observed, resolved, review_record_conflicts=rr_conflicts)

    return {
        "schema": REPORT_SCHEMA,
        "work_package_id": wp_id,
        "report_unit": {
            "unit_type": "work_package",
            "task_id": resolved.get("task_id") or wp_id,
            "work_package_ref": wp_id,
            "session_ids": session_ids,
            "raw_session_ids": raw_session_ids,
            "primary_harnesses": harnesses,
        },
        "target_revision": target_revision,
        "workflow_event_window": wp_wf_window,
        "excluded_sidecar_sessions": wp_metering["excluded_sidecar_sessions"],
        "token_usage_by_session": wp_metering["token_usage_by_session"],
        "declared": declared_obj,
        "resolved": resolved,
        "observed": {k: v for k, v in observed.items() if k != "assistant_messages"},
        "stages": stages,
        "review_record_assessments": assessments,
        "summary": {
            "counts": counts,
            "metrics": metrics,
            "execution_breakdown": breakdown,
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
    approval_denials: list[dict[str, Any]] = []
    token_usage_by_session: list[dict[str, Any]] = []
    wp_token_meters: list[dict[str, Any]] = []
    per_report_windows: list[dict[str, Any]] = []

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
        approval_denials.extend(hl.get("approval_denials") or [])
        per_report_windows.append(_extract_report_window_entry(rep))

        rep_by_sess = rep.get("token_usage_by_session")
        if isinstance(rep_by_sess, list) and rep_by_sess:
            for item in rep_by_sess:
                if isinstance(item, dict):
                    token_usage_by_session.append({
                        **item,
                        "token_usage": _normalize_token_usage(item.get("token_usage")),
                    })
        else:
            prov = rep.get("source_provenance") if isinstance(rep.get("source_provenance"), dict) else {}
            raw_sids = ru.get("raw_session_ids") or ru.get("session_ids") or ["unknown"]
            token_usage_by_session.append({
                "session_id": (ru.get("session_ids") or ["unknown"])[0],
                "raw_session_id": raw_sids[0],
                "source_sha256": prov.get("sha256"),
                "harness": (ru.get("primary_harnesses") or ["unknown"])[0],
                "token_usage": _normalize_token_usage((rep.get("observed") or {}).get("token_usage")),
            })
        dedup_prov = (rep.get("observed") or {}).get("token_usage_deduplicated_by_provider")
        if isinstance(dedup_prov, dict) and dedup_prov:
            wp_token_meters.append({
                "work_package_id": rep.get("work_package_id") or ru.get("work_package_ref") or ru.get("task_id"),
                "token_usage_deduplicated_by_provider": dedup_prov,
            })

    counts, metrics = _compute_counts_and_metrics(all_opps)
    breakdown = _compute_execution_breakdown(all_opps)
    overlap_warnings = detect_report_window_overlaps(reports)
    uniform_window = build_uniform_agg_window(per_report_windows)
    agg_highlights = {
        "deviations": [o for o in all_opps if o.get("status") == "M"],
        "unknowns": [o for o in all_opps if o.get("status") in {"U", "AU"}],
        "blockers": blockers,
        "native_friction": native_friction,
        "approval_denials": approval_denials,
        "review_record_conflicts": [],
    }
    return {
        "schema": REPORT_SCHEMA,
        "report_count": len(reports),
        "task_ids": task_ids,
        "session_ids": session_ids,
        "primary_harnesses": harnesses,
        "per_report_windows": per_report_windows,
        "workflow_event_window": uniform_window,
        "overlap_warnings": overlap_warnings,
        "token_usage_by_session": token_usage_by_session,
        "wp_token_meters": wp_token_meters,
        "stages": _group_by_stage(all_opps),
        "counts": counts,
        "metrics": metrics,
        "execution_breakdown": breakdown,
        "highlights": agg_highlights,
        "summary": {
            "counts": counts,
            "metrics": metrics,
            "execution_breakdown": breakdown,
            "highlights": agg_highlights,
        },
    }


def _render_highlight_lines(highlights: dict[str, Any]) -> list[str]:
    devs = highlights.get("deviations") or []
    unks = highlights.get("unknowns") or []
    blks = highlights.get("blockers") or []
    fric = highlights.get("native_friction") or []
    denials = highlights.get("approval_denials") or []
    rr_confs = highlights.get("review_record_conflicts") or []
    if not (devs or unks or blks or fric or denials or rr_confs):
        return ["- None observed."]

    lines: list[str] = []
    for item in devs:
        lines.append(f"- **[M] `{item['id']}`** (`{item['stage']}`): `{item['reason_code']}` refs={json.dumps(item.get('evidence_refs', []))}")
    for item in unks:
        lines.append(f"- **[{item.get('status', 'U')}] `{item['id']}`** (`{item['stage']}`): `{item['reason_code']}` refs={json.dumps(item.get('evidence_refs', []))}")
    for blk in blks:
        lines.append(f"- **[BLOCKER]** `{blk.get('reason') or blk.get('error_class')}` ref={json.dumps(blk.get('evidence_ref'))}")
    if denials:
        lines.append(f"- **[APPROVAL DENIED]** count=`{len(denials)}` (user rejected approval prior to execution)")
    for conf in rr_confs:
        lines.append(f"- **[REVIEW RECORD CONFLICT]** stage=`{conf.get('review_stage')}` runtime=`{conf.get('runtime_status')}:{conf.get('runtime_reason_code')}` declared=`{conf.get('declared_outcome')}`")
    if fric:
        lines.append(f"- **[NATIVE FRICTION — 0 AGC Core faults]** count=`{len(fric)}` (sandbox/permission/symlink boundary events)")
    return lines


def render_markdown_report(report: dict[str, Any]) -> str:
    """Render concise progressive-disclosure Markdown grouped by Task/WP -> Stage."""
    ru = report.get("report_unit") or {}
    summary = report.get("summary") or {}
    counts = summary.get("counts") or report.get("counts") or {}
    metrics = summary.get("metrics") or report.get("metrics") or {}
    breakdown = summary.get("execution_breakdown") or report.get("execution_breakdown") or {}
    resolved = report.get("resolved") or {}
    declared = report.get("declared") or {}

    task_label = ru.get("work_package_ref") or ru.get("task_id") or ", ".join(report.get("task_ids", [])) or "unknown"
    harness_label = ", ".join(ru.get("primary_harnesses") or report.get("primary_harnesses") or ["unknown"])
    lines = [
        f"# AGC Governance Analytics Report ({report.get('schema', REPORT_SCHEMA)})",
        "",
        "## Task / Work Package Summary",
        f"- **Task ID:** `{task_label}`",
        f"- **Harnesses:** `{harness_label}` | **Analytics Governance Mode:** `{declared.get('analytics_governance_mode', 'agc')}`",
        f"- **Declared Correlation:** `{declared.get('correlation_status', 'unknown')}` | **State Verified:** `{resolved.get('state_verified', False)}` | **Authorization/PASS:** `{resolved.get('is_authorization_or_pass', False)}`",
        f"- **Counts:** `Total={counts.get('total', 0)}`, `A={counts.get('A', 0)}` (`E={counts.get('E', 0)}`, `M={counts.get('M', 0)}`, `U={counts.get('U', 0)}`), `NA={counts.get('NA', 0)}`, `AU={counts.get('AU', 0)}`",
        f"- **Rates:** `Execution={metrics.get('confirmed_execution_rate')}`, `Miss={metrics.get('confirmed_miss_rate')}`, `Unknown={metrics.get('unknown_rate')}`, `Coverage={metrics.get('evidence_coverage_rate')}`",
    ]
    if breakdown:
        lines.append(
            f"- **Execution Breakdown (Partition of A={counts.get('A', 0)}):** "
            f"`passed={breakdown.get('confirmed_pass_or_met', 0)}`, "
            f"`failed_or_blocked={breakdown.get('executed_but_failed_or_blocked', 0)}`, "
            f"`omissions={breakdown.get('confirmed_omissions', 0)}`, "
            f"`approval_denied={breakdown.get('approval_denied_not_executed', 0)}`, "
            f"`stale_needs_assessment={breakdown.get('stale_coverage_needs_assessment', 0)}`, "
            f"`unobservable={breakdown.get('evidence_missing_or_unobservable', 0)}`"
        )
    if report.get("excluded_sidecar_sessions"):
        lines.append(f"- **Excluded Sidecar Sessions (tokens retained):** `{', '.join(report['excluded_sidecar_sessions'])}`")
    lines.append(_format_token_usage_line(report))
    lines.extend([
        "",
        "## Workflow Stages",
        "| Stage | E | M | U | NA | AU | Highlighted Deviations / Unknowns |",
        "|---|---|---|---|---|---|---|",
    ])
    for st in report.get("stages") or []:
        c = st.get("counts") or {}
        flagged = ", ".join(st.get("deviations", []) + st.get("unknowns", [])) or "none"
        lines.append(f"| `{st['stage']}` | {c.get('E', 0)} | {c.get('M', 0)} | {c.get('U', 0)} | {c.get('NA', 0)} | {c.get('AU', 0)} | {flagged} |")

    assessments = report.get("review_record_assessments") or []
    if assessments:
        lines.extend(["", "## Review Records (Secondary Declared Evidence)", "| Stage | Outcome | Revision Status | Assessment |", "|---|---|---|---|"])
        for a in assessments:
            lines.append(f"| `{a.get('review_stage')}` | `{a.get('outcome')}` | `{a.get('revision_status')}` | `{a.get('status')} / {a.get('reason_code')}` |")

    lines.extend(["", "## Highlighted Deviations, Blocks & Unknowns"])
    lines.extend(_render_highlight_lines(summary.get("highlights") or report.get("highlights") or {}))
    return "\n".join(lines) + "\n"
