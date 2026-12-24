"""Offline Trace Adapter normalizing Antigravity & Codex native logs into agc-trace/v1.

Only user-specified local input paths are read. Hidden chain-of-thought keys
(`thinking`, `reasoning`, `encrypted_content`, `summary_text`, `raw_content`)
are stripped at ingest and never emitted into `agc-trace/v1`.
"""
from __future__ import annotations

from datetime import datetime, timezone
import errno
import hashlib
import json
import os
from pathlib import Path
import posixpath
import re
import shlex
from typing import Any, Callable

from .canonical_ir import (
    RECOGNIZED_USAGE_KEYS,
    _strip_heredoc_bodies,
    build_lifecycle_event,
    build_token_record,
    check_not_pre_redacted,
    is_approval_denied_text,
    is_conditional_shell_command,
    normalize_posix_path_preserving_symlinks,
    normalize_trace_ir,
    opt_seq,
    scrub_unobserved_result,
    strict_resolve_cd_target,
)
from .emit_redactor import redact_blocked_error, redact_trace_payload
from .resolver import AgcBlockedError
from .token_metering import meter_trace, parse_window_bounds, project_workflow_window

TRACE_SCHEMA = "agc-trace/v1"
_PENDING_SESSION_ID = "__agc_pending_session__"
_SHELL_WRAPPER_BINS = frozenset({"zsh", "bash", "sh", "dash", "ksh"})
_ROLLOUT_CMD_NAMES = frozenset({"exec", "exec_command", "shell_command", "shell"})
SUPPORTED_TRACE_FORMATS = ("agy_transcript", "agy_stream_json", "codex_rollout", "codex_exec_json")
_FORMAT_HARNESS_MAP: dict[str, str] = {
    "agy_transcript": "antigravity",
    "agy_stream_json": "antigravity",
    "codex_rollout": "codex",
    "codex_exec_json": "codex",
}
_SUPPORTED_CLI_HARNESSES: dict[str, str] = {
    "agy": "antigravity",
    "antigravity": "antigravity",
    "codex": "codex",
}
_ROLLOUT_RECORD_TYPES = frozenset({
    "session_meta",
    "turn_context",
    "world_state",
    "token_usage_record",
    "response_item",
    "event_msg",
    "compacted",
})
_EXEC_JSON_RECORD_TYPES = frozenset({
    "thread.started",
    "turn.started",
    "turn.completed",
    "turn.failed",
    "item.started",
    "item.updated",
    "item.completed",
})

_HIDDEN_REASONING_KEYS = frozenset({"thinking", "reasoning", "encrypted_content", "summary_text", "raw_content"})
_AGC_INVOCATION_RE = re.compile(
    r"(?:^|&&|\|\||;|\||\n)\s*(?:[^\s;|&]+/)?(?:agc(?:-adapted|-wrapper\.py)?|python3(?:\.\d+)?\s+(?:-P\s+)?-m\s+agc_core)\b"
)
_GOVERNANCE_VER_RE = re.compile(r"(?m)^(?:\d+:\s*)?version:\s*([A-Za-z0-9._-]+)\s*$")
_TOOL_NAME_MAP: dict[str, str] = {
    "read_file": "read_file",
    "write_file": "write_file",
    "edit_file": "edit_file",
    "run_command": "run_command",
    "enter_plan_mode": "plan_control",
    "exit_plan_mode": "plan_control",
    "invoke_subagent": "subagent",
    "subagent": "subagent",
}


def _is_permission_error(exc: BaseException) -> bool:
    return isinstance(exc, PermissionError) or (
        isinstance(exc, OSError) and exc.errno in {errno.EPERM, errno.EACCES}
    )


def _read_trace_bytes(input_path: Path) -> bytes:
    try:
        return input_path.read_bytes()
    except FileNotFoundError as exc:
        raise AgcBlockedError(
            "MISSING_TRACE_INPUT",
            detail=f"Trace input file not found: {input_path}",
            path=str(input_path),
        ) from exc
    except OSError as exc:
        if exc.errno in {errno.ENOENT, errno.ENOTDIR}:
            raise AgcBlockedError(
                "MISSING_TRACE_INPUT",
                detail=f"Trace input file not found: {input_path}",
                path=str(input_path),
            ) from exc
        if _is_permission_error(exc):
            raise AgcBlockedError(
                "PERMISSION_DENIED",
                detail=f"Permission denied reading trace input {input_path}: {exc}",
                path=str(input_path),
            ) from exc
        raise AgcBlockedError(
            "IO_ERROR",
            detail=f"Failed reading trace input {input_path}: {exc}",
            path=str(input_path),
        ) from exc


def _strip_reasoning(obj: Any) -> Any:
    if isinstance(obj, list):
        return [_strip_reasoning(item) for item in obj]
    if isinstance(obj, dict):
        if str(obj.get("type", "")).lower() == "reasoning":
            return {"type": obj["type"]}
        return {
            k: _strip_reasoning(v)
            for k, v in obj.items()
            if k not in _HIDDEN_REASONING_KEYS
        }
    return obj


def _unquote_arg(value: Any) -> Any:
    """Decode Antigravity's JSON-stringified scalar/bool tool arguments cleanly."""
    if not isinstance(value, str):
        return value
    stripped = value.strip()
    if stripped in {"true", "false", "null"} or (
        len(stripped) >= 2 and stripped[0] == '"' and stripped[-1] == '"'
    ) or stripped.isdigit():
        try:
            return json.loads(stripped)
        except ValueError:
            return value
    return value


def _normalize_tool_args(raw_args: Any) -> dict[str, Any]:
    if not isinstance(raw_args, dict):
        return {}
    return {str(k): _unquote_arg(v) for k, v in raw_args.items()}


def _normalize_tool_name(raw_name: str | None) -> str:
    if not raw_name:
        return "other"
    return _TOOL_NAME_MAP.get(raw_name.strip().lower(), "other")


def _extract_target_path(tool_name: str, args: dict[str, Any]) -> str | None:
    if tool_name in {"read_file", "write_file", "edit_file"}:
        for key in ("Path", "path", "TargetFile", "file_path"):
            val = args.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    return None


def _is_agc_command(command: str | None) -> bool:
    return bool(command and _AGC_INVOCATION_RE.search(command))


def _extract_json_payload(content: str, *, truncated: bool) -> tuple[dict[str, Any] | None, bool]:
    """Parse JSON object from tool output, distinguishing truncated JSON from plain text."""
    if not content.strip():
        return None, truncated
    marker = "Command output:"
    search_text = content.split(marker, 1)[1] if marker in content else content
    stripped = search_text.lstrip()
    if not stripped.startswith("{"):
        return None, truncated
    decoder = json.JSONDecoder()
    try:
        obj, _ = decoder.raw_decode(stripped)
    except ValueError:
        return None, True
    if not isinstance(obj, dict):
        return None, truncated
    return obj, truncated


def _is_native_sandbox_text(lowered: str) -> bool:
    tokens = (
        "permission denied",
        "sandbox errors",
        "operation not permitted",
        "sqlite_readonly",
        "readonly database",
        "read-only file system",
    )
    if any(tok in lowered for tok in tokens):
        return True
    return ".git" in lowered and ("cannot lock ref" in lowered or "unable to create directory for .git" in lowered)


def _classify_error(
    *,
    is_error: bool,
    exit_code: int | None,
    content: str,
    agc_payload: dict[str, Any] | None,
) -> tuple[bool, str]:
    lowered = content.lower()
    if agc_payload is not None:
        status = str(agc_payload.get("status", "")).upper()
        reason = str(agc_payload.get("reason", "")).upper()
        if reason == "PERMISSION_DENIED":
            return True, "native_permission_or_sandbox"
        if status == "DRIFTED":
            return True, "agc_drifted"
        if status == "BLOCKED":
            if "CORRUPT" in reason or "IO_ERROR" in reason:
                return True, "agc_io_or_corrupt"
            return True, "agc_blocked"
    if "system protection boundary" in lowered or "path-protection" in lowered:
        return True, "native_protection_boundary"
    if _is_native_sandbox_text(lowered):
        return True, "native_permission_or_sandbox"
    if any(tok in lowered for tok in ("quota exceeded", "rate limit", "usage limit", "http 429", "429 too many")):
        return True, "quota_or_rate_limit"
    if is_approval_denied_text(lowered):
        return True, "approval_denied"
    if exit_code is not None and exit_code != 0:
        return True, "command_failed"
    if is_error:
        return True, "unknown"
    return False, "none"


def _maybe_extract_governance_version(target_path: str | None, content: str) -> str | None:
    if not target_path or not target_path.endswith("agc-integration/SKILL.md"):
        return None
    if "name: agc-integration" not in content:
        return None
    match = _GOVERNANCE_VER_RE.search(content)
    return match.group(1) if match else None


def _truncate_preview(text: str | None, limit: int = 500) -> str | None:
    if not text:
        return None
    clean = text.strip()
    if len(clean) <= limit:
        return clean
    return clean[: limit - 3] + "..."


def _actor_provenance(tool_name: str, call_id: str | None) -> dict[str, Any]:
    if tool_name == "subagent":
        return {"actor_kind": "subagent", "parent_call_id": call_id}
    return {"actor_kind": "primary", "parent_call_id": None}


def _make_event(
    seq: int,
    *,
    source_label: str,
    line_number: int,
    step_index: Any,
    ts: str | None,
    event_type: str,
    harness: str = "antigravity",
    session_id: str | None = None,
    truncated: bool = False,
    tool_name: str | None = None,
    raw_tool_name: str | None = None,
    call_id: str | None = None,
    target_path: str | None = None,
    command: str | None = None,
    direct_argv: list[str] | None = None,
    cwd: str | None = None,
    cwd_invalid: bool = False,
    result_timestamp_utc: str | None = None,
    bypass_sandbox: bool | None = None,
    exit_code: int | None = None,
    is_error: bool = False,
    error_class: str = "none",
    agc_payload: dict[str, Any] | None = None,
    agc_payload_truncated: bool = False,
    result_observed: bool = True,
    command_output_preview: str | None = None,
    text_preview: str | None = None,
    actor_provenance: dict[str, Any] | None = None,
    observed_governance_version: str | None = None,
    start_timestamp_observed: bool | None = None,
    completion_only: bool = False,
) -> dict[str, Any]:
    eff_sid = session_id if session_id is not None else _PENDING_SESSION_ID
    ev: dict[str, Any] = {
        "event_id": f"evt-{seq:04d}",
        "seq": seq,
        "session_id": eff_sid,
        "harness": harness,
        "timestamp_utc": ts,
        "result_timestamp_utc": result_timestamp_utc,
        "cwd": None if cwd_invalid else cwd,
        "event_type": event_type,
        "evidence_ref": {"source_label": source_label, "session_id": eff_sid, "line_number": line_number, "step_index": step_index},
        "truncated": truncated,
        "result_observed": result_observed,
        "tool_name": tool_name,
        "raw_tool_name": raw_tool_name,
        "call_id": call_id,
        "target_path": target_path,
        "command": command,
        "direct_argv": direct_argv,
        "bypass_sandbox": bypass_sandbox,
        "exit_code": exit_code,
        "is_error": is_error,
        "error_class": error_class,
        "agc_payload": agc_payload,
        "agc_payload_truncated": agc_payload_truncated,
        "text_preview": text_preview,
        "actor_provenance": actor_provenance or {"actor_kind": "primary", "parent_call_id": None},
    }
    if command_output_preview is not None or tool_name == "run_command":
        ev["command_output_preview"] = command_output_preview
    if observed_governance_version is not None and result_observed:
        ev["observed_governance_version"] = observed_governance_version
    if start_timestamp_observed is False:
        ev["start_timestamp_observed"] = False
    if completion_only:
        ev["completion_only"] = True
    if cwd_invalid:
        ev["cwd_invalid"] = True
    return ev


def _parse_jsonl_records(raw_bytes: bytes) -> tuple[list[tuple[int, dict[str, Any]]], int, int]:
    """Decode UTF-8 JSONL safely while stripping hidden reasoning at parse time."""
    records: list[tuple[int, dict[str, Any]]] = []
    malformed = 0
    line_count = 0
    for line_no, raw_line in enumerate(raw_bytes.decode("utf-8", errors="replace").splitlines(), 1):
        line_count = line_no
        stripped = raw_line.strip()
        if not stripped:
            continue
        try:
            parsed = json.loads(stripped)
        except ValueError:
            malformed += 1
            continue
        if not isinstance(parsed, dict):
            malformed += 1
            continue
        cleaned = _strip_reasoning(parsed)
        records.append((line_no, cleaned))
    return records, line_count, malformed


def _detect_format(records: list[tuple[int, dict[str, Any]]]) -> str:
    for _, rec in records:
        rtype = str(rec.get("type", ""))
        if rtype in {"USER_INPUT", "PLANNER_RESPONSE", "GENERIC", "SYSTEM_MESSAGE", "CHECKPOINT"}:
            return "agy_transcript"
        if rtype in {"init", "step_update", "result"} or "tool_name" in rec:
            return "agy_stream_json"
        if rtype in _ROLLOUT_RECORD_TYPES:
            return "codex_rollout"
        if rtype in _EXEC_JSON_RECORD_TYPES:
            return "codex_exec_json"
    raise AgcBlockedError(
        "UNSUPPORTED_TRACE_FORMAT",
        detail="Unable to detect a supported Antigravity or Codex trace format from the input JSONL.",
    )


def _pair_transcript_tool_results(
    records: list[tuple[int, dict[str, Any]]],
    start_idx: int,
    count: int,
) -> list[tuple[int, dict[str, Any]]]:
    paired: list[tuple[int, dict[str, Any]]] = []
    j = start_idx + 1
    while j < len(records) and len(paired) < count:
        _, cand = records[j]
        ctype = str(cand.get("type", ""))
        if ctype == "GENERIC":
            paired.append(records[j])
        elif ctype in {"PLANNER_RESPONSE", "USER_INPUT"}:
            break
        j += 1
    return paired


_ITEM_CWD_KEYS = ("cwd", "workdir", "working_directory")
_TOOL_ARG_CWD_KEYS = ("Cwd", "cwd", "workdir", "working_directory")
_ROLLOUT_ARG_CWD_KEYS = ("workdir", "cwd", "working_directory")


def _extract_cwd_field(mapping: dict[str, Any], keys: tuple[str, ...]) -> tuple[str | None, bool, bool]:
    """Extract an optional CWD key without swallowing present-but-invalid values into fallback."""
    found: str | None = None
    for key in keys:
        if key not in mapping or mapping[key] is None:
            continue
        val = mapping[key]
        if isinstance(val, str) and val.strip():
            stripped = val.strip()
            if found is None:
                found = stripped
            elif found != stripped:
                return None, True, True
        else:
            return None, True, True
    return (found, True, False) if found is not None else (None, False, False)


def _resolve_ingested_cwd(
    fallback_cwd: str | None,
    fallback_invalid: bool,
    *sources: tuple[dict[str, Any] | None, tuple[str, ...]],
) -> tuple[str | None, bool]:
    """Resolve effective (cwd, cwd_invalid) across ordered native-record sources without permissive fallback."""
    for mapping, keys in sources:
        if not isinstance(mapping, dict):
            continue
        val, present, invalid = _extract_cwd_field(mapping, keys)
        if present:
            return (None, True) if invalid else (val, False)
    return (None, True) if fallback_invalid else (fallback_cwd, False)


def _resolve_explicit_and_effective_cwd(
    mapping: dict[str, Any],
    keys: tuple[str, ...],
    fallback_cwd: str | None,
    fallback_invalid: bool,
) -> tuple[str | None, bool, str | None, bool]:
    """Return (explicit_cwd, explicit_invalid, eff_cwd, eff_invalid) in one pass."""
    val, present, invalid = _extract_cwd_field(mapping, keys)
    if present:
        return (None, True, None, True) if invalid else (val, False, val, False)
    return (None, False, None, True) if fallback_invalid else (None, False, fallback_cwd, False)


def _resolve_exec_completed_cwd(
    item_obj: dict[str, Any],
    started: dict[str, Any] | None,
    rec: dict[str, Any],
) -> tuple[str | None, bool]:
    val, present, invalid = _extract_cwd_field(item_obj, _ITEM_CWD_KEYS)
    if present:
        return (None, True) if invalid else (val, False)
    if isinstance(started, dict):
        if started.get("cwd_invalid"):
            return None, True
        if started.get("cwd") is not None:
            return str(started["cwd"]), False
    return _resolve_ingested_cwd(None, False, (rec, ("cwd",)))


def _build_tool_event(
    seq: int,
    *,
    source_label: str,
    line_number: int,
    step_index: Any,
    ts: str | None,
    raw_name: str | None,
    raw_args: Any,
    call_id: str,
    content: str,
    error_text: str,
    exit_code: int | None,
    raw_failed: bool,
    ev_truncated: bool,
    session_id: str | None = None,
    cwd: str | None = None,
    cwd_invalid: bool = False,
    result_timestamp_utc: str | None = None,
) -> tuple[dict[str, Any], str | None]:
    tool_name = _normalize_tool_name(raw_name)
    args = _normalize_tool_args(raw_args)
    target_path = _extract_target_path(tool_name, args)
    command = str(args.get("CommandLine") or args.get("command") or "") or None if tool_name == "run_command" else None
    bypass = args.get("BypassSandbox") if isinstance(args.get("BypassSandbox"), bool) else None
    ev_cwd, ev_cwd_inv = _resolve_ingested_cwd(cwd, cwd_invalid, (args, _TOOL_ARG_CWD_KEYS))

    is_agc = tool_name == "run_command" and _is_agc_command(command)
    agc_payload, agc_trunc = _extract_json_payload(content, truncated=ev_truncated) if is_agc else (None, False)
    combined = f"{content}\n{error_text}".strip() if error_text else content
    is_err, err_cls = _classify_error(
        is_error=raw_failed,
        exit_code=exit_code,
        content=combined,
        agc_payload=agc_payload,
    )
    gov_ver = _maybe_extract_governance_version(target_path, content) if (tool_name == "read_file" and not is_err) else None

    ev = _make_event(
        seq,
        source_label=source_label,
        session_id=session_id,
        line_number=line_number,
        step_index=step_index,
        ts=ts,
        result_timestamp_utc=result_timestamp_utc,
        cwd=ev_cwd,
        cwd_invalid=ev_cwd_inv,
        event_type="governance_cli" if is_agc else "tool_call",
        truncated=ev_truncated or agc_trunc,
        tool_name=tool_name,
        raw_tool_name=raw_name,
        call_id=call_id,
        target_path=target_path,
        command=command,
        bypass_sandbox=bypass,
        exit_code=exit_code,
        is_error=is_err,
        error_class=err_cls,
        agc_payload=agc_payload,
        agc_payload_truncated=agc_trunc if is_agc else False,
        command_output_preview=_truncate_preview(content) if tool_name == "run_command" else None,
        actor_provenance=_actor_provenance(tool_name, call_id),
        observed_governance_version=gov_ver,
    )
    return ev, gov_ver


def _build_transcript_tool_event(
    seq: int,
    *,
    source_label: str,
    planner_line: int,
    step_index: Any,
    ts: str | None,
    rec_cwd: str | None,
    rec_cwd_invalid: bool = False,
    rec_truncated: bool,
    k: int,
    raw_tc: dict[str, Any],
    paired_generics: list[tuple[int, dict[str, Any]]],
) -> tuple[dict[str, Any], str | None, int | None]:
    has_pair = k < len(paired_generics)
    gen_line, gen = paired_generics[k] if has_pair else (planner_line, {})
    gen_trunc = isinstance(gen.get("truncated_fields"), list) and len(gen["truncated_fields"]) > 0
    gen_content = str(gen.get("content", "")) if isinstance(gen.get("content"), str) else ""
    exit_code = gen.get("exit_code") if isinstance(gen.get("exit_code"), int) else None
    raw_status = str(gen.get("status", "")).upper()
    res_ts = gen.get("created_at") if has_pair else None
    ev, gov_ver = _build_tool_event(
        seq,
        source_label=source_label,
        line_number=gen_line if has_pair else planner_line,
        step_index=step_index,
        ts=ts,
        result_timestamp_utc=res_ts,
        cwd=rec_cwd,
        cwd_invalid=rec_cwd_invalid,
        raw_name=str(raw_tc.get("name", "")) or None,
        raw_args=raw_tc.get("args"),
        call_id=str(raw_tc.get("id") or f"step-{step_index}-tc-{k}"),
        content=gen_content,
        error_text="",
        exit_code=exit_code,
        raw_failed=raw_status in {"ERROR", "FAILED"},
        ev_truncated=rec_truncated or gen_trunc,
    )
    if not has_pair:
        ev["is_error"] = False
        ev["error_class"] = "none"
        ev["result_observed"] = False
        ev["truncated"] = True
        ev["result_timestamp_utc"] = None
        ev.pop("observed_governance_version", None)
    return ev, gov_ver, (gen_line if has_pair else None)


def _infer_transcript_terminal_status(
    records: list[tuple[int, dict[str, Any]]],
    last_planner_closed_ok: bool,
    saw_planner_error: bool = False,
    has_unpaired_trailing_tool: bool = False,
) -> str:
    if not records:
        return "unknown"
    if saw_planner_error:
        return "failed"
    last_rec = records[-1][1]
    last_type = str(last_rec.get("type", ""))
    if has_unpaired_trailing_tool or (last_type == "PLANNER_RESPONSE" and bool(last_rec.get("tool_calls"))):
        return "incomplete"
    if last_type == "GENERIC":
        return "incomplete"
    if last_planner_closed_ok:
        return "completed"
    return "unknown"


def _extract_transcript_usage_subset(rec: dict[str, Any]) -> tuple[bool, Any]:
    if "usage" in rec:
        return True, rec["usage"]
    subset = {k: rec[k] for k in RECOGNIZED_USAGE_KEYS if k in rec}
    return (len(subset) > 0), subset


def _maybe_record_transcript_usage(
    token_records: list[dict[str, Any]],
    *,
    rec: dict[str, Any],
    line_no: int,
    seq: int | None,
    ts: str | None,
    source_type: str,
    is_checkpoint: bool,
    turn_index: int | None,
) -> None:
    has_u, raw_u = _extract_transcript_usage_subset(rec)
    if not has_u:
        return
    rid = None if is_checkpoint else (_nonempty_str(rec, "response_id") or _nonempty_str(rec, "id"))
    token_records.append(build_token_record(
        record_index=len(token_records), line_number=line_no, seq=seq,
        session_id=_PENDING_SESSION_ID, harness="antigravity",
        record_kind="per_call_usage", source_type=source_type,
        raw_usage=raw_u, is_checkpoint=is_checkpoint, timestamp_utc=ts,
        response_id=rid, turn_index=turn_index,
        inherited_from_session_id=_nonempty_str(rec, "inherited_from_session_id"),
        reset_proven=is_checkpoint,
    ))


def _handle_transcript_planner_turn(
    events: list[dict[str, Any]],
    turn_lifecycle: list[dict[str, Any]],
    paired_generic_call_ids: dict[int, str],
    records: list[tuple[int, dict[str, Any]]],
    *,
    idx: int,
    line_no: int,
    rec: dict[str, Any],
    seq: int,
    source_label: str,
    ts: str | None,
    rec_cwd: str | None,
    rec_cwd_invalid: bool = False,
    rec_truncated: bool,
    planner_turn_idx: int,
) -> tuple[int, str | None, bool, bool, bool]:
    tool_calls = rec.get("tool_calls") if isinstance(rec.get("tool_calls"), list) else []
    step_index = rec.get("step_index")
    if not tool_calls:
        content = str(rec.get("content", "")).strip()
        st_upper = str(rec.get("status", "")).upper()
        is_err = st_upper in {"ERROR", "FAILED"}
        if content or st_upper == "DONE" or is_err:
            turn_lifecycle.append(build_lifecycle_event(
                index=len(turn_lifecycle), line_number=line_no, seq=None,
                session_id=_PENDING_SESSION_ID, harness="antigravity", kind="planner_done",
                timestamp_utc=ts, turn_index=planner_turn_idx, status=_nonempty_str(rec, "status"),
            ))
        if content:
            seq += 1
            events.append(_make_event(
                seq, source_label=source_label, line_number=line_no, step_index=step_index,
                ts=ts, cwd=rec_cwd, cwd_invalid=rec_cwd_invalid, event_type="assistant_message", truncated=rec_truncated,
                is_error=is_err, text_preview=_truncate_preview(content),
            ))
        closed_ok = (not is_err) and (bool(content) or st_upper == "DONE")
        return seq, None, closed_ok, is_err, False

    first_cid = _nonempty_str(tool_calls[0], "id") if isinstance(tool_calls[0], dict) else None
    turn_lifecycle.append(build_lifecycle_event(
        index=len(turn_lifecycle), line_number=line_no, seq=None,
        session_id=_PENDING_SESSION_ID, harness="antigravity", kind="planner_tool_call",
        timestamp_utc=ts, turn_index=planner_turn_idx, call_id=first_cid,
        status=_nonempty_str(rec, "status"),
    ))
    paired_generics = _pair_transcript_tool_results(records, idx, len(tool_calls))
    gov_ver: str | None = None
    for k, raw_tc in enumerate(tool_calls):
        if not isinstance(raw_tc, dict):
            continue
        seq += 1
        ev, found_ver, gen_line = _build_transcript_tool_event(
            seq, source_label=source_label, planner_line=line_no, step_index=step_index,
            ts=ts, rec_cwd=rec_cwd, rec_cwd_invalid=rec_cwd_invalid, rec_truncated=rec_truncated, k=k,
            raw_tc=raw_tc, paired_generics=paired_generics,
        )
        if gen_line is not None and isinstance(ev.get("call_id"), str):
            paired_generic_call_ids[gen_line] = ev["call_id"]
        gov_ver = found_ver or gov_ver
        events.append(ev)
    return seq, gov_ver, False, False, (len(paired_generics) < len(tool_calls))


def _parse_agy_transcript(
    records: list[tuple[int, dict[str, Any]]],
    source_label: str,
) -> dict[str, Any]:
    events: list[dict[str, Any]] = []
    token_records: list[dict[str, Any]] = []
    turn_lifecycle: list[dict[str, Any]] = []
    seq = 0
    truncated_records = 0
    model_name: str | None = None
    gov_version = "unknown"
    last_planner_closed_ok = False
    saw_planner_error = False
    last_planner_unpaired = False
    planner_turn_idx = 0
    paired_generic_call_ids: dict[int, str] = {}

    for idx, (line_no, rec) in enumerate(records):
        rtype = str(rec.get("type", ""))
        step_index = rec.get("step_index")
        ts = rec.get("created_at")
        rec_cwd, rec_cwd_inv = _resolve_ingested_cwd(None, False, (rec, ("cwd",)))
        rec_truncated = isinstance(rec.get("truncated_fields"), list) and len(rec["truncated_fields"]) > 0
        truncated_records += int(rec_truncated)

        if rtype == "USER_INPUT":
            last_planner_unpaired = False
            last_planner_closed_ok = False
            seq += 1
            events.append(_make_event(
                seq, source_label=source_label, line_number=line_no, step_index=step_index,
                ts=ts, cwd=rec_cwd, cwd_invalid=rec_cwd_inv, event_type="user_input", truncated=rec_truncated,
                text_preview=_truncate_preview(str(rec.get("content", ""))),
            ))
        elif rtype == "CHECKPOINT":
            last_planner_unpaired = False
            seq += 1
            events.append(_make_event(
                seq, source_label=source_label, line_number=line_no, step_index=step_index,
                ts=ts, cwd=rec_cwd, cwd_invalid=rec_cwd_inv, event_type="system_note", raw_tool_name="CHECKPOINT",
                truncated=rec_truncated, text_preview="CHECKPOINT",
            ))
            _maybe_record_transcript_usage(
                token_records, rec=rec, line_no=line_no, seq=seq, ts=ts,
                source_type="CHECKPOINT", is_checkpoint=True, turn_index=planner_turn_idx or None,
            )
        elif rtype == "GENERIC":
            last_planner_closed_ok = False
            turn_lifecycle.append(build_lifecycle_event(
                index=len(turn_lifecycle), line_number=line_no, seq=None,
                session_id=_PENDING_SESSION_ID, harness="antigravity", kind="tool_result",
                timestamp_utc=ts, turn_index=planner_turn_idx or None,
                call_id=paired_generic_call_ids.get(line_no), status=_nonempty_str(rec, "status"),
            ))
        elif rtype == "PLANNER_RESPONSE":
            planner_turn_idx += 1
            _maybe_record_transcript_usage(
                token_records, rec=rec, line_no=line_no, seq=None, ts=ts,
                source_type="PLANNER_RESPONSE", is_checkpoint=False, turn_index=planner_turn_idx,
            )
            model_name = _nonempty_str(rec, "model") or model_name
            seq, found_ver, closed_ok, is_err, last_planner_unpaired = _handle_transcript_planner_turn(
                events, turn_lifecycle, paired_generic_call_ids, records,
                idx=idx, line_no=line_no, rec=rec, seq=seq, source_label=source_label,
                ts=ts, rec_cwd=rec_cwd, rec_cwd_invalid=rec_cwd_inv, rec_truncated=rec_truncated, planner_turn_idx=planner_turn_idx,
            )
            gov_version = found_ver or gov_version
            last_planner_closed_ok = closed_ok
            saw_planner_error = saw_planner_error or is_err

    session = {
        "session_id": _PENDING_SESSION_ID,
        "harness": "antigravity",
        "cwd": None,
        "terminal_status": _infer_transcript_terminal_status(
            records, last_planner_closed_ok, saw_planner_error, last_planner_unpaired
        ),
        "model": model_name,
        "governance_version": gov_version,
        "has_truncated_output": truncated_records > 0 or any(e["truncated"] for e in events),
        "token_usage": {"status": "unknown"},
    }
    return {
        "session": session,
        "events": events,
        "truncated_records": truncated_records,
        "token_records": token_records,
        "turn_lifecycle": turn_lifecycle,
        "native_session_id": None,
    }


def _append_stream_result_events(
    events: list[dict[str, Any]],
    seq: int,
    *,
    source_label: str,
    session_id: str | None,
    line_no: int,
    step_index: Any,
    ts: str | None,
    cwd: str | None,
    cwd_invalid: bool = False,
    rec: dict[str, Any],
) -> tuple[int, str]:
    res_status = str(rec.get("status", "")).upper()
    terminal_status = "completed" if res_status == "SUCCESS" else ("failed" if res_status in {"ERROR", "FAILED"} else "unknown")
    is_err = res_status in {"ERROR", "FAILED"}
    response_text = str(rec.get("response", "")).strip()
    if response_text:
        seq += 1
        events.append(_make_event(
            seq, source_label=source_label, session_id=session_id, line_number=line_no,
            step_index=step_index, ts=ts, cwd=cwd, cwd_invalid=cwd_invalid, event_type="assistant_message",
            is_error=is_err, text_preview=_truncate_preview(response_text),
        ))
    seq += 1
    events.append(_make_event(
        seq, source_label=source_label, session_id=session_id, line_number=line_no,
        step_index=step_index, ts=ts, cwd=cwd, cwd_invalid=cwd_invalid, event_type="session_end", is_error=is_err,
    ))
    return seq, terminal_status


def _handle_stream_tool_update(
    events: list[dict[str, Any]],
    token_records: list[dict[str, Any]],
    turn_lifecycle: list[dict[str, Any]],
    *,
    seq: int,
    rec: dict[str, Any],
    line_no: int,
    ts: str | None,
    source_label: str,
    native_session_id: str | None,
    cwd: str | None,
    cwd_invalid: bool = False,
    ev_truncated: bool,
) -> tuple[int, str | None]:
    active_sid = native_session_id or _PENDING_SESSION_ID
    step_index = rec.get("step_index")
    if "usage" in rec:
        token_records.append(build_token_record(
            record_index=len(token_records), line_number=line_no, seq=None,
            session_id=active_sid, harness="antigravity",
            record_kind="per_call_usage", source_type="step_update.usage",
            raw_usage=rec["usage"], is_checkpoint=False, timestamp_utc=ts,
            response_id=_nonempty_str(rec, "call_id"), turn_index=opt_seq(step_index),
            inherited_from_session_id=_nonempty_str(rec, "inherited_from_session_id"),
        ))
    raw_name = rec.get("tool_name") if isinstance(rec.get("tool_name"), str) else None
    if not raw_name:
        return seq, None
    seq += 1
    err_msg = str(rec.get("error") or "")
    cid = str(rec.get("call_id") or f"line-{line_no}")
    step_cwd, step_cwd_inv = _resolve_ingested_cwd(cwd, cwd_invalid, (rec, ("cwd",)))
    ev, found_ver = _build_tool_event(
        seq, source_label=source_label, session_id=native_session_id,
        line_number=line_no, step_index=step_index, ts=ts, result_timestamp_utc=ts,
        cwd=step_cwd, cwd_invalid=step_cwd_inv, raw_name=raw_name, raw_args=rec.get("parameters"),
        call_id=cid, content=str(rec.get("output_preview") or rec.get("content") or ""),
        error_text=err_msg, exit_code=opt_seq(rec.get("exit_code")),
        raw_failed=(str(rec.get("state", "")).upper() in {"ERROR", "FAILED"} or bool(err_msg)),
        ev_truncated=ev_truncated,
    )
    events.append(ev)
    turn_lifecycle.append(build_lifecycle_event(
        index=len(turn_lifecycle), line_number=line_no, seq=seq,
        session_id=active_sid, harness="antigravity", kind="tool_result",
        timestamp_utc=ts, turn_index=opt_seq(step_index), call_id=cid,
        status=_nonempty_str(rec, "state"),
    ))
    return seq, found_ver


def _parse_agy_stream_json(
    records: list[tuple[int, dict[str, Any]]],
    source_label: str,
) -> dict[str, Any]:
    events: list[dict[str, Any]] = []
    token_records: list[dict[str, Any]] = []
    turn_lifecycle: list[dict[str, Any]] = []
    seq = 0
    truncated_records = 0
    cwd: str | None = None
    cwd_invalid = False
    model_name: str | None = None
    native_session_id: str | None = None
    gov_version = "unknown"
    terminal_status = "unknown"

    for line_no, rec in records:
        rtype = str(rec.get("type", ""))
        step_index = rec.get("step_index")
        ts = rec.get("timestamp")
        ev_truncated = isinstance(rec.get("truncated_fields"), list) and len(rec["truncated_fields"]) > 0
        truncated_records += int(ev_truncated)

        if rtype == "init":
            cwd, cwd_invalid = _resolve_ingested_cwd(cwd, cwd_invalid, (rec, ("cwd",)))
            model_name = _nonempty_str(rec, "model") or model_name
            native_session_id = _nonempty_str(rec, "conversation_id") or _nonempty_str(rec, "session_id") or native_session_id
            seq += 1
            events.append(_make_event(
                seq, source_label=source_label, session_id=native_session_id,
                line_number=line_no, step_index=step_index, ts=ts, cwd=cwd, cwd_invalid=cwd_invalid, event_type="session_start",
            ))
            turn_lifecycle.append(build_lifecycle_event(
                index=len(turn_lifecycle), line_number=line_no, seq=seq,
                session_id=native_session_id or _PENDING_SESSION_ID, harness="antigravity",
                kind="session_init", timestamp_utc=ts,
            ))
        elif rtype == "result":
            if "usage" in rec:
                token_records.append(build_token_record(
                    record_index=len(token_records), line_number=line_no, seq=None,
                    session_id=native_session_id or _PENDING_SESSION_ID, harness="antigravity",
                    record_kind="terminal_summary", source_type="result.usage",
                    raw_usage=rec["usage"], timestamp_utc=ts, turn_index=opt_seq(rec.get("num_turns")),
                ))
            res_cwd, res_cwd_inv = _resolve_ingested_cwd(cwd, cwd_invalid, (rec, ("cwd",)))
            seq, terminal_status = _append_stream_result_events(
                events, seq, source_label=source_label, session_id=native_session_id,
                line_no=line_no, step_index=step_index, ts=ts, cwd=res_cwd, cwd_invalid=res_cwd_inv, rec=rec,
            )
            turn_lifecycle.append(build_lifecycle_event(
                index=len(turn_lifecycle), line_number=line_no, seq=seq,
                session_id=native_session_id or _PENDING_SESSION_ID, harness="antigravity",
                kind="stream_result", timestamp_utc=ts, turn_index=opt_seq(rec.get("num_turns")),
                status=_nonempty_str(rec, "status"),
            ))
        elif rtype == "step_update":
            seq, found_ver = _handle_stream_tool_update(
                events, token_records, turn_lifecycle, seq=seq, rec=rec, line_no=line_no,
                ts=ts, source_label=source_label, native_session_id=native_session_id,
                cwd=cwd, cwd_invalid=cwd_invalid, ev_truncated=ev_truncated,
            )
            gov_version = found_ver or gov_version

    session: dict[str, Any] = {
        "session_id": native_session_id or _PENDING_SESSION_ID,
        "harness": "antigravity",
        "cwd": None if cwd_invalid else cwd,
        "terminal_status": terminal_status,
        "model": model_name,
        "governance_version": gov_version,
        "has_truncated_output": truncated_records > 0 or any(e["truncated"] for e in events),
        "token_usage": {"status": "unknown"},
    }
    if cwd_invalid:
        session["cwd_invalid"] = True
    return {
        "session": session,
        "events": events,
        "truncated_records": truncated_records,
        "token_records": token_records,
        "turn_lifecycle": turn_lifecycle,
        "native_session_id": native_session_id,
    }


def _is_codex_login_shell_transport(tokens: list[str]) -> bool:
    return (
        len(tokens) == 3
        and tokens[0].startswith("/")
        and os.path.basename(tokens[0]) in _SHELL_WRAPPER_BINS
        and tokens[1] == "-lc"
    )


def _unwrap_shell_command_with_argv(command: Any) -> tuple[str, list[str] | None]:
    if isinstance(command, list):
        parts = [str(item) for item in command]
        if _is_codex_login_shell_transport(parts):
            return parts[2], None
        return " ".join(parts), (parts if parts else None)
    if not isinstance(command, str):
        return "", None
    stripped = command.strip()
    try:
        tokens = shlex.split(stripped)
    except ValueError:
        return stripped, None
    if _is_codex_login_shell_transport(tokens):
        return tokens[2], None
    return stripped, None


def _unwrap_shell_command(command: Any) -> str:
    return _unwrap_shell_command_with_argv(command)[0]


def _normalize_codex_path(raw_path: str | None, cwd: str | None, *, literal: bool = False) -> str | None:
    if not raw_path or not isinstance(raw_path, str):
        return None
    cleaned = raw_path if literal else raw_path.strip().strip("'\"")
    if not cleaned:
        return None
    if cleaned.startswith("/"):
        return normalize_posix_path_preserving_symlinks(cleaned)
    if not literal and cleaned.startswith("~"):
        return cleaned
    if cwd and cwd.startswith("/"):
        return normalize_posix_path_preserving_symlinks(posixpath.join(cwd, cleaned))
    if ".." in cleaned.split("/"):
        return cleaned
    return posixpath.normpath(cleaned)


def _split_shell_segments(shell_cmd: str) -> list[str]:
    return [seg.strip() for seg in re.split(r"\s*(?:&&|\|\||;|\||\n)\s*", shell_cmd) if seg.strip()]


def _extract_sed_targets(args: list[str], *, honor_dd: bool = False) -> list[str]:
    candidates: list[str] = []
    used_script_flag = False
    skip_next = False
    after_dd = False
    for arg in args:
        if skip_next:
            skip_next = False
            continue
        if honor_dd and not after_dd and arg == "--":
            after_dd = True
            continue
        if not after_dd and arg in {"-e", "-f"}:
            used_script_flag = True
            skip_next = True
            continue
        if not after_dd and (arg.startswith("-e") or arg.startswith("-f")):
            used_script_flag = True
            continue
        if not after_dd and arg.startswith("-"):
            continue
        candidates.append(arg)
    return candidates if used_script_flag else candidates[1:]


def _extract_sed_or_head_targets(prog: str, args: list[str], *, honor_dd: bool = False) -> list[str]:
    if prog == "sed":
        return _extract_sed_targets(args, honor_dd=honor_dd)
    skip_next = False
    after_dd = False
    paths: list[str] = []
    for arg in args:
        if skip_next:
            skip_next = False
            continue
        if honor_dd and not after_dd and arg == "--":
            after_dd = True
            continue
        if not after_dd and arg in {"-n", "-c", "-b"}:
            skip_next = True
            continue
        if not after_dd and arg.startswith("-"):
            continue
        paths.append(arg)
    return paths


def _step_quote_mode(ch: str, mode: str, esc: bool) -> tuple[str, bool, bool]:
    if esc:
        return mode, False, True
    if mode:
        if mode == '"' and ch == "\\":
            return mode, True, True
        return ("" if ch == mode else mode), False, True
    if ch == "\\":
        return "", True, True
    if ch in {"'", '"'}:
        return ch, False, True
    return "", False, False


def _split_shell_segments_with_delims(shell_cmd: str) -> list[tuple[str, str]]:
    """Quote-aware top-level shell segment splitter (ignores delimiters inside quotes/comments)."""
    out: list[tuple[str, str]] = []
    buf: list[str] = []
    mode, esc = "", False
    i, n = 0, len(shell_cmd)
    while i < n:
        ch = shell_cmd[i]
        mode, esc, consumed = _step_quote_mode(ch, mode, esc)
        if consumed:
            buf.append(ch); i += 1
        elif ch == "#" and (i == 0 or shell_cmd[i - 1].isspace() or shell_cmd[i - 1] in ";\n\r|&"):
            nl = shell_cmd.find("\n", i)
            i = n if nl == -1 else nl
        elif ch == "|" and i > 0 and shell_cmd[i - 1] == ">":
            buf.append(ch); i += 1
        else:
            delim = next((d for d in ("&&", "||", ";", "|", "\n") if shell_cmd.startswith(d, i)), None)
            if delim is not None:
                seg = "".join(buf).strip()
                if seg:
                    out.append((seg, delim.strip()))
                buf = []; i += len(delim)
            else:
                buf.append(ch); i += 1
    tail = "".join(buf).strip()
    if tail:
        out.append((tail, ""))
    return out


def _advance_shell_read_cwd(tokens: list[str], cur_cwd: str | None) -> tuple[str | None, bool]:
    return strict_resolve_cd_target(tokens, cur_cwd)


def _extract_shell_read_paths(prog: str, tokens: list[str], eff_cwd: str | None) -> list[str]:
    if prog not in {"cat", "sed", "head", "tail", "nl"}:
        return []
    raw_args: list[str] = []
    for tok in tokens[1:]:
        if any(op in tok for op in (">", "<", "&")):
            break
        raw_args.append(tok)
    targets = [a for a in raw_args if not a.startswith("-")] if prog == "cat" else _extract_sed_or_head_targets(prog, raw_args)
    return [norm for t in targets for norm in [_normalize_codex_path(t, eff_cwd)] if norm]


def _extract_direct_argv_read_paths(prog: str, tokens: list[str], eff_cwd: str | None) -> list[str]:
    """Extract literal file operands from direct_argv without shell-splitting, stripping, or redir stopping."""
    if prog not in {"cat", "sed", "head", "tail", "nl"}:
        return []
    args = tokens[1:]
    if prog == "cat":
        targets: list[str] = []
        after_dd = False
        for tok in args:
            if not after_dd and tok == "--":
                after_dd = True
                continue
            if not after_dd and tok.startswith("-"):
                continue
            targets.append(tok)
    else:
        targets = _extract_sed_or_head_targets(prog, args, honor_dd=True)
    return [norm for t in targets for norm in [_normalize_codex_path(t, eff_cwd, literal=True)] if norm]


def _extract_shell_reads_with_confidence(shell_cmd: str, cwd: str | None) -> tuple[list[tuple[str, str | None]], bool]:
    cleaned_cmd = _strip_heredoc_bodies(shell_cmd)
    reads: list[tuple[str, str | None]] = []
    seen: set[str] = set()
    eff_cwd = cwd
    cond = is_conditional_shell_command(cleaned_cmd)
    pure_and = True
    for seg, delim in _split_shell_segments_with_delims(cleaned_cmd):
        if delim in {"|", "||", ";"}:
            cond = True
        try:
            tokens = shlex.split(seg)
        except ValueError:
            cond = True
            tokens = seg.split()
        while tokens and tokens[0] in {"!", "then", "else", "do"}:
            if tokens[0] == "!":
                cond = True
            tokens = tokens[1:]
        if tokens:
            prog = os.path.basename(tokens[0])
            if prog == "cd":
                if pure_and and delim in {"&&", ""}:
                    eff_cwd, cd_bad = _advance_shell_read_cwd(tokens, eff_cwd)
                    if cd_bad:
                        eff_cwd = None
                    cond = cond or cd_bad
                else:
                    eff_cwd = None
                    cond = True
            else:
                for norm in _extract_shell_read_paths(prog, tokens, eff_cwd):
                    if norm not in seen:
                        seen.add(norm)
                        reads.append((norm, eff_cwd))
        if delim and delim != "&&":
            pure_and = False
    return reads, cond


def _extract_apply_patch_paths_checked(patch_text: str, cwd: str | None) -> tuple[list[tuple[str, str]], bool]:
    if not patch_text or not patch_text.strip():
        return [], True
    changes: list[tuple[str, str]] = []
    has_unknown = False
    prefixes = (
        ("*** Add File:", "write_file"),
        ("*** Update File:", "edit_file"),
        ("*** Delete File:", "edit_file"),
        ("*** Move to:", "edit_file"),
    )
    for line in patch_text.splitlines():
        for prefix, tool in prefixes:
            if line.startswith(prefix):
                norm = _normalize_codex_path(line[len(prefix):].strip(), cwd)
                if norm:
                    changes.append((tool, norm))
                else:
                    has_unknown = True
                break
    if not changes:
        has_unknown = True
    return changes, has_unknown


def _extract_apply_patch_paths(patch_text: str, cwd: str | None) -> list[tuple[str, str]]:
    return _extract_apply_patch_paths_checked(patch_text, cwd)[0]


def _unwrap_direct_argv_shell_inner(direct_argv: list[str]) -> str | None:
    if len(direct_argv) < 3 or os.path.basename(direct_argv[0]).lower() not in _SHELL_WRAPPER_BINS:
        return None
    if len(direct_argv) == 3 and direct_argv[1] in {"-c", "-lc"}:
        return direct_argv[2]
    if len(direct_argv) == 4 and direct_argv[1] == "-l" and direct_argv[2] == "-c":
        return direct_argv[3]
    return None


def _collect_codex_command_reads(
    parsed_cmd: Any,
    cmd_str: str,
    cmd_cwd: str | None,
    *,
    direct_argv: list[str] | None = None,
) -> list[tuple[str, str, str | None]]:
    read_targets: list[tuple[str, str, str | None]] = []
    seen_reads: set[str] = set()
    if isinstance(parsed_cmd, list):
        for entry in parsed_cmd:
            if isinstance(entry, dict) and entry.get("type") == "read" and isinstance(entry.get("path"), str):
                norm = _normalize_codex_path(entry["path"], cmd_cwd)
                if norm and norm not in seen_reads:
                    seen_reads.add(norm)
                    read_targets.append((norm, "parsed_cmd_read", cmd_cwd))
    if not read_targets and direct_argv:
        inner = _unwrap_direct_argv_shell_inner(direct_argv)
        if inner is not None:
            shell_reads, _ = _extract_shell_reads_with_confidence(inner, cmd_cwd)
            for norm, read_cwd in shell_reads:
                if norm not in seen_reads:
                    seen_reads.add(norm)
                    read_targets.append((norm, "shell_read_unverified", read_cwd))
        else:
            prog = os.path.basename(direct_argv[0])
            for norm in _extract_direct_argv_read_paths(prog, direct_argv, cmd_cwd):
                if norm not in seen_reads:
                    seen_reads.add(norm)
                    read_targets.append((norm, "shell_read", cmd_cwd))
    elif not read_targets and cmd_str:
        shell_reads, is_conditional_read = _extract_shell_reads_with_confidence(cmd_str, cmd_cwd)
        read_tag = "shell_read_unverified" if is_conditional_read else "shell_read"
        for norm, read_cwd in shell_reads:
            if norm not in seen_reads:
                seen_reads.add(norm)
                read_targets.append((norm, read_tag, read_cwd))
    return read_targets


def _extract_dedup_full_verdict(output_text: str) -> str:
    from .review_eval import extract_review_verdict

    verdict, _ = extract_review_verdict(output_text)
    return verdict


def _emit_codex_command_events(
    events: list[dict[str, Any]],
    seq: int,
    *,
    source_label: str,
    session_id: str,
    line_no: int,
    ts: str | None,
    result_ts: str | None = None,
    call_id: str,
    raw_tool_name: str,
    raw_command: Any,
    cmd_cwd: str | None,
    cmd_cwd_invalid: bool = False,
    parsed_cmd: Any,
    output_text: str,
    exit_code: int | None,
    raw_failed: bool,
    result_observed: bool,
    ev_truncated: bool,
    start_timestamp_observed: bool | None = None,
    completion_only: bool = False,
) -> tuple[int, str | None]:
    cmd_str, direct_argv = _unwrap_shell_command_with_argv(raw_command)
    is_agc = _is_agc_command(cmd_str)
    agc_payload, agc_trunc = _extract_json_payload(output_text, truncated=ev_truncated) if is_agc else (None, False)
    if not raw_failed and exit_code == 0 and agc_payload is None:
        is_err, err_cls = False, "none"
    else:
        is_err, err_cls = _classify_error(
            is_error=raw_failed,
            exit_code=exit_code,
            content=output_text,
            agc_payload=agc_payload,
        )
    eff_res_ts = result_ts if result_observed else None
    seq += 1
    cmd_ev = _make_event(
        seq,
        source_label=source_label,
        session_id=session_id,
        harness="codex",
        line_number=line_no,
        step_index=None,
        ts=ts,
        result_timestamp_utc=eff_res_ts,
        cwd=cmd_cwd,
        cwd_invalid=cmd_cwd_invalid,
        event_type="governance_cli" if is_agc else "tool_call",
        truncated=ev_truncated or agc_trunc,
        tool_name="run_command",
        raw_tool_name=raw_tool_name,
        call_id=call_id,
        command=cmd_str or None,
        direct_argv=direct_argv,
        exit_code=exit_code,
        is_error=is_err,
        error_class=err_cls,
        agc_payload=agc_payload,
        agc_payload_truncated=agc_trunc,
        result_observed=result_observed,
        command_output_preview=_truncate_preview(output_text) if result_observed else None,
        start_timestamp_observed=start_timestamp_observed,
        completion_only=completion_only,
    )
    if result_observed and output_text:
        cmd_ev["_dedup_full_verdict"] = _extract_dedup_full_verdict(output_text)
    events.append(cmd_ev)

    read_targets = _collect_codex_command_reads(parsed_cmd, cmd_str, cmd_cwd, direct_argv=direct_argv)

    gov_ver: str | None = None
    for idx, (rpath, rsrc, read_cwd) in enumerate(read_targets, 1):
        unverified_shell = rsrc == "shell_read_unverified"
        read_obs = False if unverified_shell else result_observed
        found = _maybe_extract_governance_version(rpath, output_text) if (read_obs and not is_err) else None
        if found:
            gov_ver = found
        seq += 1
        r_ev = _make_event(
            seq,
            source_label=source_label,
            session_id=session_id,
            harness="codex",
            line_number=line_no,
            step_index=None,
            ts=ts,
            result_timestamp_utc=eff_res_ts if read_obs else None,
            cwd=read_cwd,
            cwd_invalid=cmd_cwd_invalid,
            event_type="tool_call",
            truncated=ev_truncated or unverified_shell,
            tool_name="read_file",
            raw_tool_name=rsrc,
            call_id=f"{call_id}:read:{idx}",
            target_path=rpath,
            is_error=is_err,
            error_class=err_cls,
            result_observed=read_obs,
            observed_governance_version=found if read_obs else None,
        )
        if found:
            r_ev["_dedup_gov_ver"] = found
        events.append(r_ev)
    return seq, gov_ver


def _parse_fc_dict(changes: dict[Any, Any], cwd: str | None) -> tuple[list[tuple[str, str]], bool]:
    if not changes:
        return [], True
    entries: list[tuple[str, str]] = []
    has_unknown = False
    for path_key, meta in changes.items():
        kind = str((meta or {}).get("type", "update")).lower() if isinstance(meta, dict) else "update"
        tool = "write_file" if kind in {"add", "create"} else "edit_file"
        norm = _normalize_codex_path(path_key, cwd) if isinstance(path_key, str) else None
        if norm:
            entries.append((tool, norm))
        else:
            has_unknown = True
    return entries, has_unknown


def _parse_fc_list(changes: list[Any], cwd: str | None) -> tuple[list[tuple[str, str]], bool]:
    if not changes:
        return [], True
    entries: list[tuple[str, str]] = []
    has_unknown = False
    for entry in changes:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            has_unknown = True
            continue
        kind = str(entry.get("kind") or entry.get("type") or "update").lower()
        tool = "write_file" if kind in {"add", "create"} else "edit_file"
        norm = _normalize_codex_path(entry["path"], cwd)
        if norm:
            entries.append((tool, norm))
        else:
            has_unknown = True
    return entries, has_unknown


def _parse_codex_file_change_entries(changes: Any, cwd: str | None) -> tuple[list[tuple[str, str]], bool]:
    if isinstance(changes, dict):
        return _parse_fc_dict(changes, cwd)
    if isinstance(changes, list):
        return _parse_fc_list(changes, cwd)
    return [], True


def _emit_codex_file_change_events(
    events: list[dict[str, Any]],
    seq: int,
    *,
    source_label: str,
    session_id: str,
    line_no: int,
    ts: str | None,
    result_ts: str | None = None,
    call_id: str,
    changes: Any,
    cwd: str | None,
    cwd_invalid: bool = False,
    raw_failed: bool,
    result_observed: bool = True,
) -> tuple[int, bool]:
    entries, has_unknown = _parse_codex_file_change_entries(changes, cwd)
    err_cls = "command_failed" if raw_failed else "none"
    eff_res_ts = result_ts if result_observed else None
    for idx, (tool, target) in enumerate(entries, 1):
        seq += 1
        events.append(_make_event(
            seq,
            source_label=source_label,
            session_id=session_id,
            harness="codex",
            line_number=line_no,
            step_index=None,
            ts=ts,
            result_timestamp_utc=eff_res_ts,
            cwd=cwd,
            cwd_invalid=cwd_invalid,
            event_type="tool_call",
            truncated=not result_observed,
            tool_name=tool,
            raw_tool_name="file_change",
            call_id=f"{call_id}:fc:{idx}",
            target_path=target,
            is_error=raw_failed,
            error_class=err_cls,
            result_observed=result_observed,
        ))
    if has_unknown:
        seq += 1
        events.append(_make_event(
            seq,
            source_label=source_label,
            session_id=session_id,
            harness="codex",
            line_number=line_no,
            step_index=None,
            ts=ts,
            result_timestamp_utc=None,
            cwd=cwd,
            cwd_invalid=cwd_invalid,
            event_type="tool_call",
            truncated=True,
            tool_name="edit_file",
            raw_tool_name="file_change_unknown",
            call_id=f"{call_id}:fc:unknown",
            target_path=None,
            is_error=raw_failed,
            error_class=err_cls,
            result_observed=False,
        ))
    return seq, has_unknown


def _extract_codex_message_text(item: dict[str, Any]) -> str:
    content = item.get("content")
    if isinstance(content, list):
        parts = [str(c.get("text", "")) for c in content if isinstance(c, dict) and isinstance(c.get("text"), str)]
        if parts:
            return "\n".join(parts).strip()
    if isinstance(item.get("text"), str):
        return str(item["text"]).strip()
    return ""


def _parse_exit_code_from_output(text: str) -> int | None:
    match = re.search(r"Process exited with code (-?\d+)", text)
    return int(match.group(1)) if match else None


def _tag_rollout_cmd_dedup(
    events: list[dict[str, Any]],
    cmd_idx: int,
    *,
    turn_id: str | None,
    op_key: str | None,
    explicit_cwd: str | None,
    explicit_cwd_invalid: bool = False,
    from_eof_pending: bool,
    concurrent_with_write: bool = False,
) -> None:
    events[cmd_idx]["_dedup_turn_id"] = turn_id
    events[cmd_idx]["_dedup_op_key"] = op_key
    events[cmd_idx]["_dedup_explicit_cwd"] = explicit_cwd
    if explicit_cwd_invalid:
        events[cmd_idx]["_dedup_explicit_cwd_invalid"] = True
    events[cmd_idx]["_from_eof_pending"] = from_eof_pending
    if concurrent_with_write:
        events[cmd_idx]["concurrent_with_write"] = True
    for child_ev in events[cmd_idx + 1:]:
        child_ev["_dedup_parent_op"] = op_key


def _tag_rollout_fc_dedup(
    events: list[dict[str, Any]],
    start_idx: int,
    *,
    kind: str,
    op_key: str | None,
    call_id: str,
    turn_id: str | None,
    explicit_cwd: str | None,
    explicit_cwd_invalid: bool = False,
    from_eof_pending: bool,
) -> None:
    for ev in events[start_idx:]:
        ev["_dedup_fc_kind"] = kind
        ev["_dedup_op_key"] = op_key
        ev["_dedup_fc_call_id"] = call_id
        ev["_dedup_turn_id"] = turn_id
        ev["_dedup_explicit_cwd"] = explicit_cwd
        if explicit_cwd_invalid:
            ev["_dedup_explicit_cwd_invalid"] = True
        ev["_from_eof_pending"] = from_eof_pending


def _emit_rollout_command_item(
    events: list[dict[str, Any]],
    seq: int,
    *,
    item: dict[str, Any],
    source_label: str,
    session_id: str,
    line_no: int,
    ts: str | None,
    cwd: str | None,
    cwd_invalid: bool = False,
    turn_lifecycle: list[dict[str, Any]],
    turn_index: int | None,
    turn_id: str | None,
    op_counter: list[int],
) -> tuple[int, str | None]:
    status_str = str(item.get("status", "")).lower()
    ec = item.get("exit_code") if isinstance(item.get("exit_code"), int) else None
    cid = str(item.get("id") or f"line-{line_no}")
    item_cwd, item_cwd_inv, ev_cwd, ev_cwd_inv = _resolve_explicit_and_effective_cwd(
        item, _ITEM_CWD_KEYS, cwd, cwd_invalid,
    )
    op_counter[0] += 1
    op_key = f"ce-{op_counter[0]}"
    cmd_idx = len(events)
    item_start = _nonempty_str(item, "started_at")
    ce_start_obs = bool(item_start and _parse_rollout_iso_utc(item_start) is not None)
    seq, gov_ver = _emit_codex_command_events(
        events, seq, source_label=source_label, session_id=session_id, line_no=line_no,
        ts=item_start or ts, result_ts=ts, call_id=cid, raw_tool_name="CommandExecution",
        raw_command=item.get("command"), cmd_cwd=ev_cwd, cmd_cwd_invalid=ev_cwd_inv, parsed_cmd=item.get("parsed_cmd"),
        output_text=str(item.get("aggregated_output") or ""), exit_code=ec,
        raw_failed=(status_str == "failed"), result_observed=True, ev_truncated=False,
        start_timestamp_observed=ce_start_obs, completion_only=True,
    )
    _tag_rollout_cmd_dedup(
        events, cmd_idx, turn_id=turn_id, op_key=op_key,
        explicit_cwd=item_cwd, explicit_cwd_invalid=item_cwd_inv, from_eof_pending=False,
    )
    lc_entry = build_lifecycle_event(
        index=len(turn_lifecycle), line_number=line_no, seq=seq, session_id=session_id,
        harness="codex", kind="tool_result", timestamp_utc=ts, turn_index=turn_index,
        turn_id=turn_id, call_id=cid, status=_nonempty_str(item, "status"),
    )
    lc_entry["_dedup_origin"] = ("ce", op_key)
    turn_lifecycle.append(lc_entry)
    return seq, gov_ver


def _cmd_has_potential_write(raw_cmd: Any) -> bool:
    cmd_str, _ = _unwrap_shell_command_with_argv(raw_cmd)
    return bool(cmd_str and (">" in cmd_str or re.search(r"\btee\b", cmd_str)))


def _handle_rollout_item_completed(
    events: list[dict[str, Any]],
    seq: int,
    *,
    item: dict[str, Any],
    source_label: str,
    session_id: str,
    line_no: int,
    ts: str | None,
    cwd: str | None,
    cwd_invalid: bool = False,
    seen_subagents: set[str],
    turn_lifecycle: list[dict[str, Any]],
    turn_index: int | None,
    turn_id: str | None,
    op_counter: list[int],
    write_epoch: list[int],
) -> tuple[int, str | None, bool, bool]:
    itype = str(item.get("type", ""))
    gov_ver: str | None = None
    has_unknown_fc = False
    saw_compaction = False
    if itype == "UserMessage":
        text = _extract_codex_message_text(item)
        if text:
            seq += 1
            events.append(_make_event(seq, source_label=source_label, session_id=session_id, harness="codex", line_number=line_no, step_index=None, ts=ts, cwd=cwd, cwd_invalid=cwd_invalid, event_type="user_input", text_preview=_truncate_preview(text)))
    elif itype == "AgentMessage":
        text = _extract_codex_message_text(item)
        if text:
            seq += 1
            events.append(_make_event(seq, source_label=source_label, session_id=session_id, harness="codex", line_number=line_no, step_index=None, ts=ts, cwd=cwd, cwd_invalid=cwd_invalid, event_type="assistant_message", text_preview=_truncate_preview(text)))
    elif itype == "CommandExecution":
        if _cmd_has_potential_write(item.get("command")):
            write_epoch[0] += 1
        seq, gov_ver = _emit_rollout_command_item(
            events, seq, item=item, source_label=source_label, session_id=session_id,
            line_no=line_no, ts=ts, cwd=cwd, cwd_invalid=cwd_invalid, turn_lifecycle=turn_lifecycle,
            turn_index=turn_index, turn_id=turn_id, op_counter=op_counter,
        )
    elif itype == "FileChange":
        write_epoch[0] += 1
        cid = str(item.get("id") or f"line-{line_no}")
        item_cwd, item_cwd_inv, ev_cwd, ev_cwd_inv = _resolve_explicit_and_effective_cwd(
            item, _ITEM_CWD_KEYS, cwd, cwd_invalid,
        )
        op_counter[0] += 1
        fc_key = f"fc-{op_counter[0]}"
        fc_start = len(events)
        seq, has_unknown_fc = _emit_codex_file_change_events(
            events, seq, source_label=source_label, session_id=session_id, line_no=line_no,
            ts=ts, result_ts=ts, call_id=cid, changes=item.get("changes"), cwd=ev_cwd, cwd_invalid=ev_cwd_inv,
            raw_failed=(str(item.get("status", "")).lower() == "failed"),
        )
        _tag_rollout_fc_dedup(
            events, fc_start, kind="fc", op_key=fc_key, call_id=cid, turn_id=turn_id,
            explicit_cwd=item_cwd, explicit_cwd_invalid=item_cwd_inv, from_eof_pending=False,
        )
        fc_lc = build_lifecycle_event(
            index=len(turn_lifecycle), line_number=line_no, seq=seq, session_id=session_id,
            harness="codex", kind="tool_result", timestamp_utc=ts, turn_index=turn_index,
            turn_id=turn_id, call_id=cid, status=_nonempty_str(item, "status"),
        )
        fc_lc["_dedup_origin"] = ("fc", fc_key)
        turn_lifecycle.append(fc_lc)
    elif itype == "ContextCompaction":
        saw_compaction = True
        seq += 1
        events.append(_make_event(seq, source_label=source_label, session_id=session_id, harness="codex", line_number=line_no, step_index=None, ts=ts, cwd=cwd, cwd_invalid=cwd_invalid, event_type="system_note", raw_tool_name="CHECKPOINT", text_preview="CHECKPOINT"))
    elif itype == "SubAgentActivity":
        sub_key = str(item.get("agent_thread_id") or item.get("id") or f"line-{line_no}")
        call_id = str(item.get("id") or sub_key)
        if sub_key not in seen_subagents:
            seen_subagents.add(sub_key)
            prov = {"actor_kind": "subagent", "parent_call_id": call_id}
            if item.get("agent_thread_id"):
                prov["agent_thread_id"] = str(item["agent_thread_id"])
            seq += 1
            events.append(_make_event(seq, source_label=source_label, session_id=session_id, harness="codex", line_number=line_no, step_index=None, ts=ts, result_timestamp_utc=ts, cwd=cwd, cwd_invalid=cwd_invalid, event_type="tool_call", tool_name="subagent", raw_tool_name="SubAgentActivity", call_id=call_id, actor_provenance=prov))
        turn_lifecycle.append(build_lifecycle_event(
            index=len(turn_lifecycle), line_number=line_no, seq=seq if events else None, session_id=session_id,
            harness="codex", kind="tool_result", timestamp_utc=ts, turn_index=turn_index,
            turn_id=turn_id, call_id=call_id, status=_nonempty_str(item, "status") or _nonempty_str(item, "kind"),
        ))
    return seq, gov_ver, has_unknown_fc, saw_compaction


def _flush_rollout_apply_patch(
    events: list[dict[str, Any]],
    seq: int,
    *,
    call: dict[str, Any],
    output_text: str,
    result_observed: bool,
    eff_res_ts: str | None,
    source_label: str,
    session_id: str,
) -> tuple[int, str | None, bool]:
    line_no, ts, call_id, args, call_cwd = call["line_no"], call["ts"], call["call_id"], call["args"], call.get("cwd")
    call_cwd_inv = bool(call.get("cwd_invalid"))
    ev_truncated = not result_observed
    patch_text = str(args.get("patch") or call.get("raw_input") or "")
    out_obj = None
    if output_text.strip().startswith("{"):
        try:
            out_obj = json.loads(output_text)
        except ValueError:
            out_obj = None
    ec = ((out_obj or {}).get("metadata") or {}).get("exit_code") if isinstance(out_obj, dict) else None
    raw_failed = (isinstance(ec, int) and ec != 0)
    ap_start = len(events)
    changes, has_unknown = _extract_apply_patch_paths_checked(patch_text, call_cwd)
    for tool, target in changes:
        seq += 1
        events.append(_make_event(
            seq, source_label=source_label, session_id=session_id, harness="codex",
            line_number=line_no, step_index=None, ts=ts, result_timestamp_utc=eff_res_ts,
            cwd=call_cwd, cwd_invalid=call_cwd_inv, event_type="tool_call", truncated=ev_truncated,
            result_observed=result_observed, tool_name=tool, raw_tool_name="apply_patch",
            call_id=call_id, target_path=target, is_error=raw_failed,
            error_class="command_failed" if raw_failed else "none",
        ))
    if has_unknown:
        seq += 1
        events.append(_make_event(
            seq, source_label=source_label, session_id=session_id, harness="codex",
            line_number=line_no, step_index=None, ts=ts, result_timestamp_utc=None,
            cwd=call_cwd, cwd_invalid=call_cwd_inv, event_type="tool_call", truncated=True, result_observed=False,
            tool_name="edit_file", raw_tool_name="apply_patch_unknown",
            call_id=f"{call_id}:unknown", target_path=None, is_error=raw_failed,
            error_class="command_failed" if raw_failed else "none",
        ))
    _tag_rollout_fc_dedup(
        events, ap_start, kind="ap", op_key=call.get("op_key"), call_id=call_id,
        turn_id=call.get("turn_id"), explicit_cwd=call.get("explicit_cwd"),
        explicit_cwd_invalid=bool(call.get("explicit_cwd_invalid")),
        from_eof_pending=not result_observed,
    )
    return seq, None, has_unknown


def _flush_rollout_call(
    events: list[dict[str, Any]],
    seq: int,
    *,
    call: dict[str, Any],
    output_text: str,
    result_observed: bool,
    result_ts: str | None,
    source_label: str,
    session_id: str,
    concurrent_with_write: bool = False,
) -> tuple[int, str | None, bool]:
    name = call["name"]
    line_no = call["line_no"]
    ts = call["ts"]
    call_id = call["call_id"]
    args = call["args"]
    call_cwd = call.get("cwd")
    call_cwd_inv = bool(call.get("cwd_invalid"))
    ev_truncated = not result_observed
    eff_res_ts = result_ts if result_observed else None
    if name in _ROLLOUT_CMD_NAMES:
        ec = _parse_exit_code_from_output(output_text) if result_observed else None
        raw_cmd = args.get("cmd") or args.get("command") or ""
        cmd_idx = len(events)
        ec_start_obs = bool(ts is not None and _parse_rollout_iso_utc(ts) is not None)
        seq, gov_ver = _emit_codex_command_events(
            events, seq, source_label=source_label, session_id=session_id, line_no=line_no,
            ts=ts, result_ts=eff_res_ts, call_id=call_id, raw_tool_name=name,
            raw_command=raw_cmd, cmd_cwd=call_cwd, cmd_cwd_invalid=call_cwd_inv, parsed_cmd=None, output_text=output_text,
            exit_code=ec, raw_failed=(ec is not None and ec != 0),
            result_observed=result_observed, ev_truncated=ev_truncated,
            start_timestamp_observed=ec_start_obs,
        )
        _tag_rollout_cmd_dedup(
            events, cmd_idx, turn_id=call.get("turn_id"), op_key=call.get("op_key"),
            explicit_cwd=call.get("explicit_cwd"),
            explicit_cwd_invalid=bool(call.get("explicit_cwd_invalid")),
            from_eof_pending=not result_observed,
            concurrent_with_write=concurrent_with_write,
        )
        return seq, gov_ver, False
    if name == "apply_patch":
        return _flush_rollout_apply_patch(
            events, seq, call=call, output_text=output_text, result_observed=result_observed,
            eff_res_ts=eff_res_ts, source_label=source_label, session_id=session_id,
        )
    if name in {"spawn_agent", "update_plan"}:
        tool = "subagent" if name == "spawn_agent" else "plan_control"
        seq += 1
        events.append(_make_event(
            seq, source_label=source_label, session_id=session_id, harness="codex",
            line_number=line_no, step_index=None, ts=ts, result_timestamp_utc=eff_res_ts,
            cwd=call_cwd, cwd_invalid=call_cwd_inv, event_type="tool_call", truncated=ev_truncated,
            result_observed=result_observed, tool_name=tool, raw_tool_name=name,
            call_id=call_id, actor_provenance=_actor_provenance(tool, call_id),
        ))
    return seq, None, False


def _scan_rollout_item_types(records: list[tuple[int, dict[str, Any]]]) -> set[str]:
    types: set[str] = set()
    for _, rec in records:
        if rec.get("type") != "event_msg":
            continue
        pl = rec.get("payload")
        if isinstance(pl, dict) and pl.get("type") == "item_completed":
            item = pl.get("item")
            if isinstance(item, dict) and isinstance(item.get("type"), str):
                types.add(item["type"])
    return types


def _parse_json_object_or_raw(raw_args: Any) -> Any:
    if isinstance(raw_args, str) and raw_args.strip().startswith("{"):
        try:
            return json.loads(raw_args)
        except ValueError:
            return raw_args
    return raw_args


def _is_rollout_call_write(name: str, args: dict[str, Any]) -> bool:
    return name == "apply_patch" or (name in _ROLLOUT_CMD_NAMES and _cmd_has_potential_write(args.get("cmd") or args.get("command")))


def _handle_rollout_response_item(
    events: list[dict[str, Any]],
    seq: int,
    *,
    pl: dict[str, Any],
    line_no: int,
    ts: str | None,
    source_label: str,
    session_id: str,
    cwd: str | None,
    cwd_invalid: bool = False,
    item_types: set[str],
    pending_calls: dict[str, dict[str, Any]],
    turn_lifecycle: list[dict[str, Any]],
    turn_index: int | None,
    turn_id: str | None,
    op_counter: list[int],
    write_epoch: list[int],
) -> tuple[int, str | None, bool, bool]:
    sub = str(pl.get("type", ""))
    if sub == "compaction":
        seq += 1
        events.append(_make_event(seq, source_label=source_label, session_id=session_id, harness="codex", line_number=line_no, step_index=None, ts=ts, cwd=cwd, cwd_invalid=cwd_invalid, event_type="system_note", raw_tool_name="CHECKPOINT", text_preview="CHECKPOINT"))
        return seq, None, False, True
    if sub in {"function_call", "custom_tool_call"}:
        name = str(pl.get("name", ""))
        if "SubAgentActivity" in item_types and name == "spawn_agent":
            return seq, None, False, False
        cid = str(pl.get("call_id") or f"line-{line_no}")
        parsed_args = _normalize_tool_args(_parse_json_object_or_raw(pl.get("arguments")))
        explicit_cwd, explicit_cwd_inv, call_cwd, call_cwd_inv = _resolve_explicit_and_effective_cwd(
            parsed_args, _ROLLOUT_ARG_CWD_KEYS, cwd, cwd_invalid,
        )
        op_key: str | None = None
        origin_kind: str | None = None
        if name in _ROLLOUT_CMD_NAMES:
            op_counter[0] += 1
            op_key, origin_kind = f"ec-{op_counter[0]}", "ec"
        elif name == "apply_patch":
            op_counter[0] += 1
            op_key, origin_kind = f"ap-{op_counter[0]}", "ap"
        if _is_rollout_call_write(name, parsed_args):
            write_epoch[0] += 1
        pending_calls[cid] = {
            "name": name,
            "call_id": cid,
            "args": parsed_args,
            "raw_input": pl.get("input"),
            "line_no": line_no,
            "ts": ts,
            "cwd": call_cwd,
            "cwd_invalid": call_cwd_inv,
            "explicit_cwd": explicit_cwd,
            "explicit_cwd_invalid": explicit_cwd_inv,
            "turn_id": turn_id,
            "op_key": op_key,
            "origin_kind": origin_kind,
            "start_write_epoch": write_epoch[0],
        }
        lc_call = build_lifecycle_event(
            index=len(turn_lifecycle), line_number=line_no, seq=None, session_id=session_id,
            harness="codex", kind="planner_tool_call", timestamp_utc=ts, turn_index=turn_index,
            turn_id=turn_id, call_id=cid,
        )
        if op_key is not None and origin_kind is not None:
            lc_call["_dedup_origin"] = (origin_kind, op_key)
        turn_lifecycle.append(lc_call)
        return seq, None, False, False
    if sub in {"function_call_output", "custom_tool_call_output"}:
        call = pending_calls.pop(str(pl.get("call_id") or ""), None)
        if call is not None:
            concurrent = call["name"] in _ROLLOUT_CMD_NAMES and write_epoch[0] != call.get("start_write_epoch", write_epoch[0])
            if _is_rollout_call_write(call["name"], call["args"]):
                write_epoch[0] += 1
            seq, found_ver, has_unk = _flush_rollout_call(
                events, seq, call=call, output_text=str(pl.get("output") or ""),
                result_observed=True, result_ts=ts, source_label=source_label, session_id=session_id,
                concurrent_with_write=concurrent,
            )
            lc_res = build_lifecycle_event(
                index=len(turn_lifecycle), line_number=line_no, seq=seq if events else None,
                session_id=session_id, harness="codex", kind="tool_result", timestamp_utc=ts,
                turn_index=turn_index, turn_id=call.get("turn_id") or turn_id, call_id=call["call_id"],
            )
            if call.get("op_key") is not None and call.get("origin_kind") is not None:
                lc_res["_dedup_origin"] = (call["origin_kind"], call["op_key"])
            turn_lifecycle.append(lc_res)
            return seq, found_ver, has_unk, False
    return seq, None, False, False


def _nonempty_str(mapping: dict[str, Any], key: str) -> str | None:
    val = mapping.get(key)
    if isinstance(val, str):
        stripped = val.strip()
        if stripped:
            return stripped
    return None


def _extract_parent_session_id(payload: dict[str, Any]) -> str | None:
    direct = _nonempty_str(payload, "parent_session_id")
    if direct:
        return direct
    src = payload.get("source")
    if isinstance(src, dict):
        sub = src.get("subagent")
        if isinstance(sub, dict):
            ts_obj = sub.get("thread_spawn")
            if isinstance(ts_obj, dict):
                return _nonempty_str(ts_obj, "parent_thread_id")
    return None


def _append_rollout_token_count_records(
    token_records: list[dict[str, Any]],
    *,
    pl: dict[str, Any],
    line_no: int,
    ts: str | None,
    session_id: str,
    turn_index: int | None,
    turn_id: str | None,
    pending_tc_reset: bool,
) -> bool:
    info = pl.get("info")
    if not isinstance(info, dict):
        return pending_tc_reset
    inh = _nonempty_str(pl, "inherited_from_session_id")
    eff_reset = pending_tc_reset or (pl.get("reset_proven") is True)
    if "total_token_usage" in info:
        token_records.append(build_token_record(
            record_index=len(token_records), line_number=line_no, seq=None,
            session_id=session_id, harness="codex", record_kind="cumulative_token_count",
            source_type="token_count.total_token_usage", raw_usage=info["total_token_usage"],
            is_checkpoint=False, timestamp_utc=ts, response_id=None, turn_index=turn_index,
            turn_id=turn_id, inherited_from_session_id=inh, reset_proven=eff_reset,
        ))
        pending_tc_reset = False
    if "last_token_usage" in info:
        token_records.append(build_token_record(
            record_index=len(token_records), line_number=line_no, seq=None,
            session_id=session_id, harness="codex", record_kind="per_call_usage",
            source_type="token_count.last_token_usage", raw_usage=info["last_token_usage"],
            is_checkpoint=False, timestamp_utc=ts, response_id=None, turn_index=turn_index,
            turn_id=turn_id, inherited_from_session_id=inh, reset_proven=False,
        ))
    return pending_tc_reset


def _append_rollout_usage_records(
    token_records: list[dict[str, Any]],
    *,
    pl: dict[str, Any],
    line_no: int,
    ts: str | None,
    session_id: str,
    turn_index: int | None,
    turn_id: str | None,
    pending_thread_reset: bool,
) -> bool:
    rid = _nonempty_str(pl, "response_id")
    eff_tid = _nonempty_str(pl, "turn_id") or turn_id
    inh = _nonempty_str(pl, "inherited_from_session_id")
    eff_reset = pending_thread_reset or (pl.get("reset_proven") is True)
    if "thread_token_usage" in pl:
        token_records.append(build_token_record(
            record_index=len(token_records), line_number=line_no, seq=None,
            session_id=session_id, harness="codex", record_kind="cumulative_thread",
            source_type="token_usage_record.thread_token_usage", raw_usage=pl["thread_token_usage"],
            is_checkpoint=False, timestamp_utc=ts, response_id=rid, turn_index=turn_index,
            turn_id=eff_tid, inherited_from_session_id=inh, reset_proven=eff_reset,
        ))
        pending_thread_reset = False
    if "usage" in pl:
        token_records.append(build_token_record(
            record_index=len(token_records), line_number=line_no, seq=None,
            session_id=session_id, harness="codex", record_kind="per_call_usage",
            source_type="token_usage_record.usage", raw_usage=pl["usage"],
            is_checkpoint=False, timestamp_utc=ts, response_id=rid, turn_index=turn_index,
            turn_id=eff_tid, inherited_from_session_id=inh, reset_proven=False,
        ))
    return pending_thread_reset


def _handle_rollout_event_msg(
    events: list[dict[str, Any]],
    seq: int,
    *,
    pl: dict[str, Any],
    line_no: int,
    ts: str | None,
    source_label: str,
    session_id: str,
    cwd: str | None,
    cwd_invalid: bool = False,
    seen_subagents: set[str],
    token_records: list[dict[str, Any]],
    turn_lifecycle: list[dict[str, Any]],
    turns_started: int,
    current_turn_id: str | None,
    pending_tc_reset: bool,
    op_counter: list[int],
    write_epoch: list[int],
) -> tuple[int, str | None, int, str | None, str | None, bool, bool, bool]:
    sub = str(pl.get("type", ""))
    turn_id = _nonempty_str(pl, "turn_id") or current_turn_id
    if sub == "token_count":
        pending_tc_reset = _append_rollout_token_count_records(
            token_records, pl=pl, line_no=line_no, ts=ts, session_id=session_id,
            turn_index=turns_started or None, turn_id=turn_id, pending_tc_reset=pending_tc_reset,
        )
        return seq, None, 0, None, current_turn_id, False, False, pending_tc_reset
    if sub == "item_completed" and isinstance(pl.get("item"), dict):
        seq, found_ver, has_unk, saw_cp = _handle_rollout_item_completed(
            events, seq, item=pl["item"], source_label=source_label, session_id=session_id,
            line_no=line_no, ts=ts, cwd=cwd, cwd_invalid=cwd_invalid, seen_subagents=seen_subagents,
            turn_lifecycle=turn_lifecycle, turn_index=turns_started or None,
            turn_id=turn_id, op_counter=op_counter, write_epoch=write_epoch,
        )
        return seq, found_ver, 0, None, current_turn_id, has_unk, saw_cp, pending_tc_reset
    turn_map = {
        "task_started": ("started", "turn_started", 1, "started"),
        "task_complete": ("completed", "turn_completed", 0, "completed"),
        "turn_aborted": ("aborted", "turn_aborted", 0, _nonempty_str(pl, "reason") or "aborted"),
    }
    if sub in turn_map:
        t_state, lc_kind, dt, st_val = turn_map[sub]
        eff_ti = (turns_started + dt) or None
        explicit_tid = _nonempty_str(pl, "turn_id")
        eff_tid = explicit_tid if sub == "task_started" else (explicit_tid or current_turn_id)
        next_tid = eff_tid if sub == "task_started" else None
        turn_lifecycle.append(build_lifecycle_event(
            index=len(turn_lifecycle), line_number=line_no, seq=None, session_id=session_id,
            harness="codex", kind=lc_kind, timestamp_utc=ts, turn_index=eff_ti,
            turn_id=eff_tid, status=st_val,
        ))
        return seq, None, dt, t_state, next_tid, False, False, pending_tc_reset
    return seq, None, 0, None, current_turn_id, False, False, pending_tc_reset


def _rollout_terminal_status(
    *,
    has_unpaired: bool,
    last_turn_state: str | None,
    turns_started: int,
) -> str:
    if has_unpaired or last_turn_state in {"started", "aborted"}:
        return "incomplete"
    if last_turn_state == "completed":
        return "completed"
    return "incomplete" if turns_started > 0 else "unknown"


def _extract_codex_role_hint(payload: dict[str, Any]) -> str | None:
    src = payload.get("source")
    if isinstance(src, dict):
        sub = src.get("subagent")
        if isinstance(sub, dict) and sub.get("other") == "guardian":
            return "auto_review_sidecar"
    return None


def _apply_rollout_session_meta(state: dict[str, Any], pl: dict[str, Any], line_no: int, ts: str | None) -> None:
    state["native_session_id"] = _nonempty_str(pl, "id") or state["native_session_id"]
    meta_cwd, meta_pres, meta_inv = _extract_cwd_field(pl, ("cwd",))
    if meta_pres:
        state["current_cwd"], state["current_cwd_invalid"] = (None, True) if meta_inv else (meta_cwd, False)
        if state["session_cwd"] is None and not state["session_cwd_invalid"]:
            state["session_cwd"], state["session_cwd_invalid"] = state["current_cwd"], state["current_cwd_invalid"]
    state["session_role_hint"] = _extract_codex_role_hint(pl) or state["session_role_hint"]
    state["parent_session_id"] = _extract_parent_session_id(pl) or state["parent_session_id"]
    state["forked_from_id"] = _nonempty_str(pl, "forked_from_id") or state["forked_from_id"]
    state["turn_lifecycle"].append(build_lifecycle_event(
        index=len(state["turn_lifecycle"]), line_number=line_no, seq=None,
        session_id=state["native_session_id"] or _PENDING_SESSION_ID,
        harness="codex", kind="session_init", timestamp_utc=ts,
    ))


def _apply_rollout_event_and_resp(
    state: dict[str, Any],
    *,
    rtype: str,
    pl: dict[str, Any],
    line_no: int,
    ts: str | None,
    source_label: str,
    active_sid: str,
    item_types: set[str],
) -> None:
    if rtype == "event_msg":
        seq, found_ver, dt, turn_state, next_tid, ev_unk, saw_cp, state["pending_tc_reset"] = _handle_rollout_event_msg(
            state["events"], state["seq"], pl=pl, line_no=line_no, ts=ts, source_label=source_label,
            session_id=active_sid, cwd=state["current_cwd"], cwd_invalid=state["current_cwd_invalid"], seen_subagents=state["seen_subagents"],
            token_records=state["token_records"], turn_lifecycle=state["turn_lifecycle"],
            turns_started=state["turns_started"], current_turn_id=state["current_turn_id"],
            pending_tc_reset=state["pending_tc_reset"],
            op_counter=state["op_counter"], write_epoch=state["write_epoch"],
        )
        state["seq"] = seq
        state["turns_started"] += dt
        state["current_turn_id"] = next_tid
        state["has_unknown_fc"] = state["has_unknown_fc"] or ev_unk
        if saw_cp:
            state["pending_thread_reset"] = state["pending_tc_reset"] = True
        if turn_state is not None:
            state["last_turn_state"] = turn_state
            state["aborted_turns_count"] += int(turn_state == "aborted")
        state["gov_version"] = found_ver or state["gov_version"]
    elif rtype == "response_item":
        seq, found_ver, resp_unk, saw_cp = _handle_rollout_response_item(
            state["events"], state["seq"], pl=pl, line_no=line_no, ts=ts, source_label=source_label,
            session_id=active_sid, cwd=state["current_cwd"], cwd_invalid=state["current_cwd_invalid"], item_types=item_types,
            pending_calls=state["pending_calls"], turn_lifecycle=state["turn_lifecycle"],
            turn_index=state["turns_started"] or None, turn_id=state["current_turn_id"],
            op_counter=state["op_counter"], write_epoch=state["write_epoch"],
        )
        state["seq"] = seq
        state["has_unknown_fc"] = state["has_unknown_fc"] or resp_unk
        if saw_cp:
            state["pending_thread_reset"] = state["pending_tc_reset"] = True
        state["gov_version"] = found_ver or state["gov_version"]


def _parse_rollout_iso_utc(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    s = raw.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        return dt.astimezone(timezone.utc) if dt.tzinfo is not None else None
    except (ValueError, OverflowError):
        return None


def _pick_rollout_ts(a: Any, b: Any, *, earliest: bool) -> str | None:
    da, db = _parse_rollout_iso_utc(a), _parse_rollout_iso_utc(b)
    if da is not None and db is not None:
        return (str(a) if da <= db else str(b)) if earliest else (str(a) if da >= db else str(b))
    if da is not None:
        return str(a)
    if db is not None:
        return str(b)
    for raw in (a, b):
        if isinstance(raw, str) and raw.strip():
            return raw
    return None


def _norm_rollout_cmd(ev: dict[str, Any]) -> str:
    argv = ev.get("direct_argv")
    if isinstance(argv, list) and argv:
        return " ".join(str(x) for x in argv).strip()
    return str(ev.get("command") or "").strip()


def _norm_explicit_cwd(raw: Any) -> str | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    s = raw.strip()
    return normalize_posix_path_preserving_symlinks(s) if s.startswith("/") else s


def _has_conflicting_rollout_cwd(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if bool(a.get("cwd_invalid")) != bool(b.get("cwd_invalid")):
        return True
    if bool(a.get("_dedup_explicit_cwd_invalid")) != bool(b.get("_dedup_explicit_cwd_invalid")):
        return True
    a_exp, b_exp = _norm_explicit_cwd(a.get("_dedup_explicit_cwd")), _norm_explicit_cwd(b.get("_dedup_explicit_cwd"))
    if a_exp and b_exp and a_exp != b_exp:
        return True
    a_eff, b_eff = _norm_explicit_cwd(a.get("cwd")), _norm_explicit_cwd(b.get("cwd"))
    return bool(a_eff and b_eff and a_eff != b_eff)


def _has_contradictory_cmd_identity(ce: dict[str, Any], ec: dict[str, Any]) -> bool:
    ce_cmd, ec_cmd = _norm_rollout_cmd(ce), _norm_rollout_cmd(ec)
    if ce_cmd and ec_cmd and ce_cmd != ec_cmd:
        return True
    ce_argv, ec_argv = ce.get("direct_argv"), ec.get("direct_argv")
    if isinstance(ce_argv, list) and isinstance(ec_argv, list) and ce_argv != ec_argv:
        return True
    ce_tid, ec_tid = ce.get("_dedup_turn_id"), ec.get("_dedup_turn_id")
    if ce_tid and ec_tid and ce_tid != ec_tid:
        return True
    return _has_conflicting_rollout_cwd(ce, ec)


_EXPLICIT_REVIEW_VERDICTS = frozenset({"PASS", "CHANGES_REQUIRED", "BLOCKED", "INSUFFICIENT", "AMBIGUOUS"})


def _effective_dedup_verdict(ev: dict[str, Any]) -> str:
    obs_v = ev.get("_dedup_full_verdict")
    if isinstance(obs_v, str):
        return obs_v
    prev = str(ev.get("command_output_preview") or "").strip()
    if not prev:
        return "UNKNOWN"
    return _extract_dedup_full_verdict(prev)


def _has_contradictory_review_verdict(ce: dict[str, Any], ec: dict[str, Any]) -> bool:
    ce_v, ec_v = _effective_dedup_verdict(ce), _effective_dedup_verdict(ec)
    return ce_v in _EXPLICIT_REVIEW_VERDICTS and ec_v in _EXPLICIT_REVIEW_VERDICTS and ce_v != ec_v


def _has_inverted_rollout_interval(ev: dict[str, Any]) -> bool:
    if ev.get("interval_inverted") is True:
        return True
    st = _parse_rollout_iso_utc(ev.get("timestamp_utc"))
    rt = _parse_rollout_iso_utc(ev.get("result_timestamp_utc"))
    return bool(st is not None and rt is not None and st > rt)


def _scrub_if_unobserved(ev: dict[str, Any]) -> dict[str, Any]:
    if bool(ev.get("result_observed")):
        return ev
    scrubbed = scrub_unobserved_result(ev)
    scrubbed.pop("_dedup_gov_ver", None)
    scrubbed.pop("_dedup_full_verdict", None)
    return scrubbed


def _has_contradictory_governance_fields(ce: dict[str, Any], ec: dict[str, Any]) -> bool:
    ce_pl, ec_pl = ce.get("agc_payload"), ec.get("agc_payload")
    ce_tr, ec_tr = bool(ce.get("agc_payload_truncated")), bool(ec.get("agc_payload_truncated"))
    if ce_pl is not None and ec_pl is not None:
        if ce_pl != ec_pl or ce_tr != ec_tr:
            return True
    elif (ce_pl is not None) != (ec_pl is not None):
        empty_side = ec if ce_pl is not None else ce
        if str(empty_side.get("command_output_preview") or "").strip() and not bool(empty_side.get("agc_payload_truncated")):
            return True
    ce_cmd, ec_cmd = ce.get("agc_command"), ec.get("agc_command")
    if ce_cmd is not None and ec_cmd is not None and ce_cmd != ec_cmd:
        return True
    ce_gv = ce.get("observed_governance_version") or ce.get("_dedup_gov_ver")
    ec_gv = ec.get("observed_governance_version") or ec.get("_dedup_gov_ver")
    return bool(ce_gv and ec_gv and ce_gv != ec_gv)


def _child_reads_incompatible(raw_r1: dict[str, Any], raw_r2: dict[str, Any]) -> bool:
    r1, r2 = _scrub_if_unobserved(raw_r1), _scrub_if_unobserved(raw_r2)
    if _has_conflicting_rollout_cwd(r1, r2):
        return True
    if not (bool(r1.get("result_observed")) and bool(r2.get("result_observed"))):
        return False
    if bool(r1.get("is_error")) != bool(r2.get("is_error")):
        return True
    e1, e2 = str(r1.get("error_class") or "none"), str(r2.get("error_class") or "none")
    if e1 != "none" and e2 != "none" and e1 != e2:
        return True
    v1 = r1.get("observed_governance_version") or r1.get("_dedup_gov_ver")
    v2 = r2.get("observed_governance_version") or r2.get("_dedup_gov_ver")
    if v1 and v2 and v1 != v2:
        return True
    k1, k2 = r1.get("read_kind"), r2.get("read_kind")
    if k1 is not None and k2 is not None and k1 != k2:
        return True
    p1, p2 = r1.get("agc_payload"), r2.get("agc_payload")
    return bool(p1 is not None and p2 is not None and p1 != p2)


def _has_contradictory_child_reads(
    ce_reads: list[dict[str, Any]], ec_reads: list[dict[str, Any]]
) -> bool:
    if not ce_reads or not ec_reads:
        return False
    ce_by_path: dict[str, list[dict[str, Any]]] = {}
    for r in ce_reads:
        tp = str(r.get("target_path") or "")
        if tp:
            ce_by_path.setdefault(tp, []).append(r)
    for r2 in ec_reads:
        tp = str(r2.get("target_path") or "")
        if tp and any(_child_reads_incompatible(r1, r2) for r1 in ce_by_path.get(tp, ())):
            return True
    return False


def _has_contradictory_observed_cmd_pair(ce: dict[str, Any], ec: dict[str, Any]) -> bool:
    ce_code, ec_code = ce.get("exit_code"), ec.get("exit_code")
    if ce_code is not None and ec_code is not None and ce_code != ec_code:
        return True
    if bool(ce.get("is_error")) != bool(ec.get("is_error")):
        return True
    ce_err, ec_err = str(ce.get("error_class") or "none"), str(ec.get("error_class") or "none")
    if ce_err != "none" and ec_err != "none" and ce_err != ec_err:
        return True
    return _has_contradictory_review_verdict(ce, ec) or _has_contradictory_governance_fields(ce, ec)


def _is_contradictory_rollout_pair(
    ce: dict[str, Any],
    ec: dict[str, Any],
    *,
    ce_reads: list[dict[str, Any]] = [],
    ec_reads: list[dict[str, Any]] = [],
) -> bool:
    if _has_inverted_rollout_interval(ce) or _has_inverted_rollout_interval(ec):
        return True
    if _has_contradictory_cmd_identity(ce, ec) or _item_completed_before_call_start(ce, ec):
        return True
    if _has_contradictory_child_reads(ce_reads, ec_reads):
        return True
    ce_obs, ec_obs = bool(ce.get("result_observed")), bool(ec.get("result_observed"))
    if ce_obs and ec_obs:
        return _has_contradictory_observed_cmd_pair(_scrub_if_unobserved(ce), _scrub_if_unobserved(ec))
    if not ce_obs and not ec_obs:
        ce_err, ec_err = str(ce.get("error_class") or "none"), str(ec.get("error_class") or "none")
        if ce_err != "none" and ec_err != "none" and ce_err != ec_err:
            return True
    return False


def _match_unique_groups(
    ce_idxs: list[int],
    ec_idxs: list[int],
    key_fn: Callable[[int], Any],
) -> list[tuple[int, int]]:
    ce_map: dict[Any, list[int]] = {}
    ec_map: dict[Any, list[int]] = {}
    for idx in ce_idxs:
        k = key_fn(idx)
        if k is not None:
            ce_map.setdefault(k, []).append(idx)
    for idx in ec_idxs:
        k = key_fn(idx)
        if k is not None:
            ec_map.setdefault(k, []).append(idx)
    return [
        (ce_grp[0], ec_map[k][0])
        for k, ce_grp in ce_map.items()
        if len(ce_grp) == 1 and len(ec_map.get(k, ())) == 1
    ]


_WRITE_TOOL_NAMES = frozenset({"write_file", "edit_file"})
_BARRIER_TOOL_NAMES = frozenset({"run_command", "write_file", "edit_file"})


def _tool_prefix_counts(events: list[dict[str, Any]], tool_names: frozenset[str]) -> list[int]:
    pref = [0] * (len(events) + 1)
    for idx, ev in enumerate(events):
        pref[idx + 1] = pref[idx] + int(ev.get("tool_name") in tool_names)
    return pref


def _has_intervening_tool_fast(
    pref: list[int],
    events: list[dict[str, Any]],
    idxs_a: list[int],
    idxs_b: list[int],
    tool_names: frozenset[str],
) -> bool:
    span = set(idxs_a) | set(idxs_b)
    lo, hi = min(span), max(span)
    if hi <= lo + 1:
        return False
    total = pref[hi] - pref[lo + 1]
    if total == 0:
        return False
    own = sum(1 for k in span if lo < k < hi and events[k].get("tool_name") in tool_names)
    return total > own


def _item_completed_before_call_start(completed_ev: dict[str, Any], call_ev: dict[str, Any]) -> bool:
    c_dt = _parse_rollout_iso_utc(completed_ev.get("timestamp_utc"))
    s_dt = _parse_rollout_iso_utc(call_ev.get("timestamp_utc"))
    return bool(c_dt is not None and s_dt is not None and c_dt < s_dt)


def _taint_conflicting_events(events: list[dict[str, Any]], idxs: list[int]) -> None:
    tainted_ops = {str(events[i]["_dedup_op_key"]) for i in idxs if events[i].get("_dedup_op_key")}
    cid_prefixes = tuple(f"{events[i]['call_id']}:read:" for i in idxs if isinstance(events[i].get("call_id"), str) and events[i]["call_id"])
    all_idxs = set(idxs)
    for j, ev in enumerate(events):
        if ev.get("_dedup_parent_op") in tainted_ops:
            all_idxs.add(j)
        elif cid_prefixes and ev.get("tool_name") == "read_file" and str(ev.get("call_id") or "").startswith(cid_prefixes):
            all_idxs.add(j)
    for idx in all_idxs:
        inverted = _has_inverted_rollout_interval(events[idx])
        scrubbed = scrub_unobserved_result(events[idx])
        scrubbed.pop("_dedup_gov_ver", None)
        scrubbed.pop("_dedup_full_verdict", None)
        if inverted:
            scrubbed["interval_inverted"] = True
        events[idx] = scrubbed


def _reads_for_event(
    events: list[dict[str, Any]], idx: int, reads_by_parent: dict[str, list[int]]
) -> list[dict[str, Any]]:
    op = str(events[idx].get("_dedup_op_key") or "")
    return [events[ri] for ri in reads_by_parent.get(op, ())] if op else []


def _find_rollout_dedup_pairs(
    events: list[dict[str, Any]],
    ce_idxs: list[int],
    ec_idxs: list[int],
    write_pref: list[int],
    reads_by_parent: dict[str, list[int]],
) -> list[tuple[int, int]]:
    def _cid_key(idx: int) -> str | None:
        cid = events[idx].get("call_id")
        return str(cid) if isinstance(cid, str) and cid and not cid.startswith("line-") else None

    p1_raw = _match_unique_groups(ce_idxs, ec_idxs, _cid_key)
    valid: list[tuple[int, int]] = []
    used_ce: set[int] = set()
    used_ec: set[int] = set()
    for a, b in p1_raw:
        used_ce.add(a)
        used_ec.add(b)
        has_barrier = _has_intervening_tool_fast(write_pref, events, [a], [b], _WRITE_TOOL_NAMES)
        if has_barrier or _is_contradictory_rollout_pair(
            events[a],
            events[b],
            ce_reads=_reads_for_event(events, a, reads_by_parent),
            ec_reads=_reads_for_event(events, b, reads_by_parent),
        ):
            _taint_conflicting_events(events, [a, b])
        else:
            valid.append((a, b))
    rem_ce = [i for i in ce_idxs if i not in used_ce]
    rem_ec = [i for i in ec_idxs if i not in used_ec]

    def _turn_cmd_key(idx: int) -> tuple[str, str] | None:
        tid = events[idx].get("_dedup_turn_id")
        cmd = _norm_rollout_cmd(events[idx])
        return (str(tid), cmd) if (isinstance(tid, str) and tid and cmd) else None

    for a, b in _match_unique_groups(rem_ce, rem_ec, _turn_cmd_key):
        if events[b].get("_from_eof_pending") or not bool(events[b].get("result_observed")):
            continue
        if _item_completed_before_call_start(events[a], events[b]):
            continue
        if _has_intervening_tool_fast(write_pref, events, [a], [b], _WRITE_TOOL_NAMES):
            continue
        if not _is_contradictory_rollout_pair(
            events[a],
            events[b],
            ce_reads=_reads_for_event(events, a, reads_by_parent),
            ec_reads=_reads_for_event(events, b, reads_by_parent),
        ):
            valid.append((a, b))
    return valid


def _merge_rollout_agc_fields(ce: dict[str, Any], ec: dict[str, Any]) -> tuple[str, Any, bool]:
    etype = "governance_cli" if ("governance_cli" in {ce.get("event_type"), ec.get("event_type")}) else "tool_call"
    ce_pl, ec_pl = ce.get("agc_payload"), ec.get("agc_payload")
    if ce_pl is not None and ec_pl is None:
        return etype, ce_pl, bool(ce.get("agc_payload_truncated"))
    if ec_pl is not None and ce_pl is None:
        return etype, ec_pl, bool(ec.get("agc_payload_truncated"))
    if ce_pl is not None and ec_pl is not None:
        return etype, ce_pl, bool(ce.get("agc_payload_truncated")) or bool(ec.get("agc_payload_truncated"))
    return etype, None, bool(ce.get("agc_payload_truncated")) or bool(ec.get("agc_payload_truncated"))


def _merge_rollout_status_fields(ce: dict[str, Any], ec: dict[str, Any]) -> tuple[bool, int | None, bool, str, bool]:
    ce_obs, ec_obs = bool(ce.get("result_observed")), bool(ec.get("result_observed"))
    if ce_obs and not ec_obs:
        return True, ce.get("exit_code"), bool(ce.get("is_error")), str(ce.get("error_class") or "none"), bool(ce.get("truncated"))
    if ec_obs and not ce_obs:
        return True, ec.get("exit_code"), bool(ec.get("is_error")), str(ec.get("error_class") or "none"), bool(ec.get("truncated"))
    ce_err, ec_err = str(ce.get("error_class") or "none"), str(ec.get("error_class") or "none")
    err_cls = ce_err if ce_err != "none" else ec_err
    if ce_obs and ec_obs:
        exit_code = ce.get("exit_code") if ce.get("exit_code") is not None else ec.get("exit_code")
        is_err = bool(ce.get("is_error"))
        return True, exit_code, is_err, (err_cls if is_err else "none"), bool(ce.get("truncated")) or bool(ec.get("truncated"))
    return False, None, bool(ce.get("is_error")) or bool(ec.get("is_error")), err_cls, True


def _has_observed_start_ts(ev: dict[str, Any]) -> bool:
    return ev.get("start_timestamp_observed") is not False and _parse_rollout_iso_utc(ev.get("timestamp_utc")) is not None


def _pick_merged_start_ts(ce: dict[str, Any], ec: dict[str, Any]) -> tuple[str | None, bool]:
    ce_has, ec_has = _has_observed_start_ts(ce), _has_observed_start_ts(ec)
    if ce_has and ec_has:
        return _pick_rollout_ts(ce.get("timestamp_utc"), ec.get("timestamp_utc"), earliest=True), True
    if ce_has:
        return ce.get("timestamp_utc"), True
    if ec_has:
        return ec.get("timestamp_utc"), True
    return _pick_rollout_ts(ce.get("timestamp_utc"), ec.get("timestamp_utc"), earliest=True), False


def _merge_rollout_command_pair(ce: dict[str, Any], ec: dict[str, Any]) -> dict[str, Any]:
    ce_s, ec_s = _scrub_if_unobserved(ce), _scrub_if_unobserved(ec)
    merged = dict(ce_s)
    res_obs, exit_code, is_err, err_cls, trunc = _merge_rollout_status_fields(ce_s, ec_s)
    etype, agc_pl, agc_trunc = _merge_rollout_agc_fields(ce_s, ec_s)
    ce_exp, ec_exp = ce.get("_dedup_explicit_cwd"), ec.get("_dedup_explicit_cwd")
    merged_cwd_inv = bool(ce.get("cwd_invalid") or ec.get("cwd_invalid"))
    merged_cwd = None if merged_cwd_inv else (ce_exp if ce_exp is not None else (ec_exp if ec_exp is not None else (ce.get("cwd") if ce.get("cwd") is not None else ec.get("cwd"))))
    ce_prev, ec_prev = str(ce_s.get("command_output_preview") or ""), str(ec_s.get("command_output_preview") or "")
    merged_prev = (ce_prev if len(ce_prev) >= len(ec_prev) else ec_prev) if res_obs else ""
    start_ts, start_obs = _pick_merged_start_ts(ce, ec)
    obs_gv = (ce_s.get("observed_governance_version") or ec_s.get("observed_governance_version")) if res_obs else None
    merged.update({
        "event_type": etype,
        "result_observed": res_obs,
        "exit_code": exit_code,
        "is_error": is_err,
        "error_class": err_cls,
        "truncated": trunc,
        "agc_payload": agc_pl,
        "agc_payload_truncated": agc_trunc,
        "command_output_preview": merged_prev,
        "timestamp_utc": start_ts,
        "result_timestamp_utc": _pick_rollout_ts(ce_s.get("result_timestamp_utc"), ec_s.get("result_timestamp_utc"), earliest=False) if res_obs else None,
        "direct_argv": ce.get("direct_argv") if ce.get("direct_argv") is not None else ec.get("direct_argv"),
        "cwd": merged_cwd,
        "_from_eof_pending": False,
    })
    if merged_cwd_inv:
        merged["cwd_invalid"] = True
    if obs_gv is not None:
        merged["observed_governance_version"] = obs_gv
        merged["_dedup_gov_ver"] = obs_gv
    if ce.get("concurrent_with_write") or ec.get("concurrent_with_write"):
        merged["concurrent_with_write"] = True
    if start_obs:
        merged.pop("start_timestamp_observed", None)
        merged.pop("completion_only", None)
    else:
        merged["start_timestamp_observed"] = False
    return merged


def _index_child_reads(events: list[dict[str, Any]]) -> dict[str, list[int]]:
    by_parent: dict[str, list[int]] = {}
    for i, ev in enumerate(events):
        if ev.get("tool_name") == "read_file":
            pop = ev.get("_dedup_parent_op")
            if isinstance(pop, str) and pop:
                by_parent.setdefault(pop, []).append(i)
    return by_parent


def _reconcile_rollout_lifecycle(
    turn_lifecycle: list[dict[str, Any]],
    fallback_origin_to_canon_cid: dict[tuple[str, str], str],
    old_seq_to_new_seq: dict[int, int],
) -> list[dict[str, Any]]:
    rebuilt: list[dict[str, Any]] = []
    for raw in turn_lifecycle:
        entry = dict(raw)
        origin = entry.pop("_dedup_origin", None)
        if isinstance(origin, tuple) and len(origin) == 2 and origin in fallback_origin_to_canon_cid:
            if entry.get("kind") == "tool_result":
                continue
            entry["call_id"] = fallback_origin_to_canon_cid[origin]
        old_s = opt_seq(entry.get("seq"))
        if old_s is not None and old_s in old_seq_to_new_seq:
            entry["seq"] = old_seq_to_new_seq[old_s]
        entry["index"] = len(rebuilt)
        rebuilt.append(entry)
    return rebuilt


def _merge_compatible_child_read(raw_ce_r: dict[str, Any], raw_ec_r: dict[str, Any]) -> dict[str, Any]:
    ce_r, ec_r = _scrub_if_unobserved(raw_ce_r), _scrub_if_unobserved(raw_ec_r)
    ce_obs, ec_obs = bool(ce_r.get("result_observed")), bool(ec_r.get("result_observed"))
    ts_min = _pick_rollout_ts(ce_r.get("timestamp_utc"), ec_r.get("timestamp_utc"), earliest=True)
    if ec_obs and not ce_obs:
        out = dict(ec_r)
        out["call_id"] = ce_r.get("call_id")
        out["timestamp_utc"] = ts_min
        return out
    if ce_obs and not ec_obs:
        out = dict(ce_r)
        out["timestamp_utc"] = ts_min
        return out
    out = dict(ce_r)
    out["timestamp_utc"] = ts_min
    if ce_obs and ec_obs:
        gv = (
            ce_r.get("observed_governance_version") or ce_r.get("_dedup_gov_ver")
            or ec_r.get("observed_governance_version") or ec_r.get("_dedup_gov_ver")
        )
        if gv:
            out["observed_governance_version"] = gv
            out["_dedup_gov_ver"] = gv
        out["truncated"] = bool(ce_r.get("truncated")) or bool(ec_r.get("truncated"))
        out["result_timestamp_utc"] = _pick_rollout_ts(ce_r.get("result_timestamp_utc"), ec_r.get("result_timestamp_utc"), earliest=False)
    return out


def _build_pair_bundle(
    events: list[dict[str, Any]],
    ce_i: int,
    ec_i: int,
    reads_by_parent: dict[str, list[int]],
) -> tuple[list[tuple[dict[str, Any], list[int]]], set[int], str, str | None]:
    ce_ev, ec_ev = events[ce_i], events[ec_i]
    ce_cid = str(ce_ev.get("call_id") or "")
    ce_op = str(ce_ev.get("_dedup_op_key") or "")
    ec_op = str(ec_ev.get("_dedup_op_key") or "")
    ce_reads = reads_by_parent.get(ce_op, []) if ce_op else []
    ec_reads = reads_by_parent.get(ec_op, []) if ec_op else []
    consumed = {ce_i, ec_i, *ce_reads, *ec_reads}
    merged_cmd = _merge_rollout_command_pair(ce_ev, ec_ev)
    cmd_seqs = [s for s in (opt_seq(ce_ev.get("seq")), opt_seq(ec_ev.get("seq"))) if s is not None]
    bundle: list[tuple[dict[str, Any], list[int]]] = [(merged_cmd, cmd_seqs)]
    path_to_idx: dict[str, int] = {}
    for r_i in ce_reads:
        r_ev = dict(_scrub_if_unobserved(events[r_i]))
        tp = str(r_ev.get("target_path") or "")
        if tp:
            path_to_idx[tp] = len(bundle)
        r_seq = opt_seq(r_ev.get("seq"))
        bundle.append((r_ev, [r_seq] if r_seq is not None else []))
    next_r = len(ce_reads) + 1
    for r_i in ec_reads:
        r_ev = dict(_scrub_if_unobserved(events[r_i]))
        r_seq = opt_seq(r_ev.get("seq"))
        tp = str(r_ev.get("target_path") or "")
        if tp and tp in path_to_idx:
            b_idx = path_to_idx[tp]
            merged_read = _merge_compatible_child_read(bundle[b_idx][0], r_ev)
            merged_seqs = bundle[b_idx][1] + ([r_seq] if r_seq is not None else [])
            bundle[b_idx] = (merged_read, merged_seqs)
            continue
        if tp:
            path_to_idx[tp] = len(bundle)
        r_ev["call_id"] = f"{ce_cid}:read:{next_r}"
        next_r += 1
        bundle.append((r_ev, [r_seq] if r_seq is not None else []))
    ec_op_val = str(ec_ev["_dedup_op_key"]) if ec_ev.get("_dedup_op_key") is not None else None
    return bundle, consumed, ce_cid, ec_op_val


_DEDUP_TEMP_KEYS = (
    "_dedup_turn_id",
    "_dedup_op_key",
    "_dedup_parent_op",
    "_dedup_explicit_cwd",
    "_dedup_explicit_cwd_invalid",
    "_dedup_fc_kind",
    "_dedup_fc_call_id",
    "_dedup_full_verdict",
    "_dedup_gov_ver",
    "_from_eof_pending",
)


def _strip_dedup_markers(events: list[dict[str, Any]], turn_lifecycle: list[dict[str, Any]]) -> bool:
    has_unp = any(bool(e.get("_from_eof_pending")) and not bool(e.get("result_observed")) for e in events)
    for ev in events:
        for k in _DEDUP_TEMP_KEYS:
            ev.pop(k, None)
    for lc in turn_lifecycle:
        lc.pop("_dedup_origin", None)
    return has_unp


def _group_fc_ops(events: list[dict[str, Any]], kind: str) -> dict[str, list[int]]:
    groups: dict[str, list[int]] = {}
    for idx, ev in enumerate(events):
        if ev.get("_dedup_fc_kind") == kind and isinstance(ev.get("_dedup_op_key"), str):
            groups.setdefault(ev["_dedup_op_key"], []).append(idx)
    return groups


def _fc_group_paths_sig(events: list[dict[str, Any]], idxs: list[int]) -> tuple[tuple[str, str], ...] | None:
    ops = [
        (str(events[i].get("tool_name") or ""), str(events[i]["target_path"]))
        for i in idxs
        if events[i].get("target_path")
    ]
    if not ops or len(ops) != len(idxs):
        return None
    return tuple(sorted(set(ops)))


def _is_contradictory_fc_pair(
    events: list[dict[str, Any]],
    fc_idxs: list[int],
    ap_idxs: list[int],
    barrier_pref: list[int] | None = None,
) -> bool:
    if any(_has_inverted_rollout_interval(events[i]) for i in fc_idxs + ap_idxs):
        return True
    fc0, ap0 = events[fc_idxs[0]], events[ap_idxs[0]]
    if _item_completed_before_call_start(fc0, ap0):
        return True
    if barrier_pref is not None and max(fc_idxs) < min(ap_idxs):
        if _has_intervening_tool_fast(barrier_pref, events, fc_idxs, ap_idxs, _BARRIER_TOOL_NAMES):
            return True
    fc_tid, ap_tid = fc0.get("_dedup_turn_id"), ap0.get("_dedup_turn_id")
    if fc_tid and ap_tid and fc_tid != ap_tid:
        return True
    if _has_conflicting_rollout_cwd(fc0, ap0):
        return True
    if bool(fc0.get("result_observed")) and bool(ap0.get("result_observed")) and bool(fc0.get("is_error")) != bool(ap0.get("is_error")):
        return True
    fc_sig, ap_sig = _fc_group_paths_sig(events, fc_idxs), _fc_group_paths_sig(events, ap_idxs)
    if (fc_sig is None) != (ap_sig is None):
        return True
    return bool(fc_sig and ap_sig and fc_sig != ap_sig)


def _match_unique_op_keys(
    fc_keys: list[str],
    ap_keys: list[str],
    fc_fn: Callable[[str], Any],
    ap_fn: Callable[[str], Any],
) -> list[tuple[str, str]]:
    f_map: dict[Any, list[str]] = {}
    a_map: dict[Any, list[str]] = {}
    for k in fc_keys:
        v = fc_fn(k)
        if v is not None:
            f_map.setdefault(v, []).append(k)
    for k in ap_keys:
        v = ap_fn(k)
        if v is not None:
            a_map.setdefault(v, []).append(k)
    return [(fg[0], a_map[v][0]) for v, fg in f_map.items() if len(fg) == 1 and len(a_map.get(v, ())) == 1]


def _find_rollout_fc_pairs(
    events: list[dict[str, Any]],
    fc_groups: dict[str, list[int]],
    ap_groups: dict[str, list[int]],
    barrier_pref: list[int],
) -> list[tuple[str, str]]:
    def _cid(grp: dict[str, list[int]], k: str) -> str | None:
        cid = events[grp[k][0]].get("_dedup_fc_call_id")
        return str(cid) if isinstance(cid, str) and cid and not cid.startswith("line-") else None

    p1_raw = _match_unique_op_keys(list(fc_groups), list(ap_groups), lambda k: _cid(fc_groups, k), lambda k: _cid(ap_groups, k))
    valid: list[tuple[str, str]] = []
    used_f: set[str] = set()
    used_a: set[str] = set()
    for fk, ak in p1_raw:
        used_f.add(fk)
        used_a.add(ak)
        if _is_contradictory_fc_pair(events, fc_groups[fk], ap_groups[ak], barrier_pref=barrier_pref):
            _taint_conflicting_events(events, fc_groups[fk] + ap_groups[ak])
        else:
            valid.append((fk, ak))
    rem_f = [k for k in fc_groups if k not in used_f]
    rem_a = [k for k in ap_groups if k not in used_a]

    def _tpaths(grp: dict[str, list[int]], k: str) -> tuple[str, tuple[tuple[str, str], ...]] | None:
        tid = events[grp[k][0]].get("_dedup_turn_id")
        sig = _fc_group_paths_sig(events, grp[k])
        return (str(tid), sig) if (isinstance(tid, str) and tid and sig) else None

    for fk, ak in _match_unique_op_keys(rem_f, rem_a, lambda k: _tpaths(fc_groups, k), lambda k: _tpaths(ap_groups, k)):
        f_idxs, a_idxs = fc_groups[fk], ap_groups[ak]
        if any(events[i].get("_from_eof_pending") or not bool(events[i].get("result_observed")) for i in a_idxs):
            continue
        if _item_completed_before_call_start(events[f_idxs[0]], events[a_idxs[0]]):
            continue
        if _has_intervening_tool_fast(barrier_pref, events, f_idxs, a_idxs, _BARRIER_TOOL_NAMES):
            continue
        if not _is_contradictory_fc_pair(events, f_idxs, a_idxs):
            valid.append((fk, ak))
    return valid


def _build_fc_pair_bundle(
    events: list[dict[str, Any]],
    fc_idxs: list[int],
    ap_idxs: list[int],
) -> tuple[list[tuple[dict[str, Any], list[int]]], set[int], str]:
    fc0, ap0 = events[fc_idxs[0]], events[ap_idxs[0]]
    fc_cid = str(fc0.get("_dedup_fc_call_id") or "")
    ts_min = _pick_rollout_ts(fc0.get("timestamp_utc"), ap0.get("timestamp_utc"), earliest=True)
    res_max = _pick_rollout_ts(fc0.get("result_timestamp_utc"), ap0.get("result_timestamp_utc"), earliest=False)
    ap_seqs = [s for i in ap_idxs for s in (opt_seq(events[i].get("seq")),) if s is not None]
    bundle: list[tuple[dict[str, Any], list[int]]] = []
    for pos, fi in enumerate(fc_idxs):
        item = dict(events[fi])
        item["timestamp_utc"] = ts_min
        if item.get("result_observed"):
            item["result_timestamp_utc"] = res_max
        item["_from_eof_pending"] = False
        fseq = opt_seq(item.get("seq"))
        old_seqs = ([fseq] if fseq is not None else []) + (ap_seqs if pos == len(fc_idxs) - 1 else [])
        bundle.append((item, old_seqs))
    return bundle, set(fc_idxs) | set(ap_idxs), fc_cid


def _rebuild_deduped_events(
    events: list[dict[str, Any]],
    slot_bundles: dict[int, list[tuple[dict[str, Any], list[int]]]],
    consumed: set[int],
) -> tuple[list[dict[str, Any]], dict[int, int]]:
    rebuilt: list[dict[str, Any]] = []
    old_to_new: dict[int, int] = {}
    for idx, ev in enumerate(events):
        if idx in slot_bundles:
            for item, old_seqs in slot_bundles[idx]:
                rebuilt.append(item)
                new_s = len(rebuilt)
                for osq in old_seqs:
                    old_to_new[osq] = new_s
        elif idx not in consumed:
            rebuilt.append(ev)
            osq = opt_seq(ev.get("seq"))
            if osq is not None:
                old_to_new[osq] = len(rebuilt)
    for new_s, ev in enumerate(rebuilt, 1):
        ev["seq"] = new_s
        ev["event_id"] = f"evt-{new_s:04d}"
    return rebuilt, old_to_new


def _collect_rollout_dedup_pairs(
    events: list[dict[str, Any]],
    reads_by_parent: dict[str, list[int]],
) -> tuple[list[tuple[int, int]], dict[str, list[int]], dict[str, list[int]], list[tuple[str, str]]]:
    ce_idxs = [i for i, e in enumerate(events) if e.get("tool_name") == "run_command" and e.get("raw_tool_name") == "CommandExecution"]
    ec_idxs = [i for i, e in enumerate(events) if e.get("tool_name") == "run_command" and e.get("raw_tool_name") in _ROLLOUT_CMD_NAMES]
    cmd_pairs = _find_rollout_dedup_pairs(events, ce_idxs, ec_idxs, _tool_prefix_counts(events, _WRITE_TOOL_NAMES), reads_by_parent) if (ce_idxs and ec_idxs) else []
    fc_groups, ap_groups = _group_fc_ops(events, "fc"), _group_fc_ops(events, "ap")
    fc_pairs = _find_rollout_fc_pairs(events, fc_groups, ap_groups, _tool_prefix_counts(events, _BARRIER_TOOL_NAMES)) if (fc_groups and ap_groups) else []
    return cmd_pairs, fc_groups, ap_groups, fc_pairs


def _extract_surviving_gov_ver(events: list[dict[str, Any]]) -> str:
    return next(
        (
            str(e.get("observed_governance_version") or e.get("_dedup_gov_ver"))
            for e in reversed(events)
            if e.get("result_observed") and (e.get("observed_governance_version") or e.get("_dedup_gov_ver"))
        ),
        "unknown",
    )


def _dedup_rollout_events(
    events: list[dict[str, Any]],
    turn_lifecycle: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool, str]:
    reads_by_parent = _index_child_reads(events)
    cmd_pairs, fc_groups, ap_groups, fc_pairs = _collect_rollout_dedup_pairs(events, reads_by_parent)
    if not cmd_pairs and not fc_pairs:
        gov_ver = _extract_surviving_gov_ver(events)
        return events, turn_lifecycle, _strip_dedup_markers(events, turn_lifecycle), gov_ver

    slot_bundles: dict[int, list[tuple[dict[str, Any], list[int]]]] = {}
    consumed: set[int] = set()
    origin_to_cid: dict[tuple[str, str], str] = {}
    for ce_i, ec_i in cmd_pairs:
        bundle, pair_consumed, ce_cid, ec_op = _build_pair_bundle(events, ce_i, ec_i, reads_by_parent)
        consumed.update(pair_consumed)
        slot_bundles[min(ce_i, ec_i)] = bundle
        if ec_op is not None:
            origin_to_cid[("ec", ec_op)] = ce_cid
    for fk, ak in fc_pairs:
        f_idxs, a_idxs = fc_groups[fk], ap_groups[ak]
        bundle, pair_consumed, fc_cid = _build_fc_pair_bundle(events, f_idxs, a_idxs)
        consumed.update(pair_consumed)
        slot_bundles[min(f_idxs[0], a_idxs[0])] = bundle
        origin_to_cid[("ap", ak)] = fc_cid

    rebuilt_events, old_seq_to_new_seq = _rebuild_deduped_events(events, slot_bundles, consumed)
    gov_ver = _extract_surviving_gov_ver(rebuilt_events)
    has_unp = _strip_dedup_markers(rebuilt_events, turn_lifecycle)
    rebuilt_lc = _reconcile_rollout_lifecycle(turn_lifecycle, origin_to_cid, old_seq_to_new_seq)
    return rebuilt_events, rebuilt_lc, has_unp, gov_ver


def _dispatch_rollout_record(
    state: dict[str, Any],
    *,
    rtype: str,
    pl: dict[str, Any],
    line_no: int,
    ts: str | None,
    source_label: str,
    item_types: set[str],
) -> None:
    active_sid = state["native_session_id"] or _PENDING_SESSION_ID
    if rtype == "session_meta":
        _apply_rollout_session_meta(state, pl, line_no, ts)
    elif rtype == "compacted":
        state["pending_thread_reset"] = state["pending_tc_reset"] = True
        state["seq"] += 1
        state["events"].append(_make_event(
            state["seq"], source_label=source_label, session_id=active_sid, harness="codex",
            line_number=line_no, step_index=None, ts=ts, cwd=state["current_cwd"], cwd_invalid=state["current_cwd_invalid"],
            event_type="system_note", raw_tool_name="CHECKPOINT", text_preview="CHECKPOINT",
        ))
    elif rtype == "turn_context":
        state["model_name"] = _nonempty_str(pl, "model") or state["model_name"]
        tc_tid = _nonempty_str(pl, "turn_id")
        if tc_tid is not None:
            state["current_turn_id"] = tc_tid
        if "cwd" in pl:
            tc_cwd, tc_pres, tc_inv = _extract_cwd_field(pl, ("cwd",))
            if tc_pres:
                state["current_cwd"], state["current_cwd_invalid"] = (None, True) if tc_inv else (tc_cwd, False)
                if state["session_cwd"] is None and not state["session_cwd_invalid"]:
                    state["session_cwd"], state["session_cwd_invalid"] = state["current_cwd"], state["current_cwd_invalid"]
            else:
                state["current_cwd"], state["current_cwd_invalid"] = None, False
    elif rtype == "token_usage_record":
        state["pending_thread_reset"] = _append_rollout_usage_records(
            state["token_records"], pl=pl, line_no=line_no, ts=ts, session_id=active_sid,
            turn_index=state["turns_started"] or None, turn_id=state["current_turn_id"],
            pending_thread_reset=state["pending_thread_reset"],
        )
    else:
        _apply_rollout_event_and_resp(
            state, rtype=rtype, pl=pl, line_no=line_no, ts=ts,
            source_label=source_label, active_sid=active_sid, item_types=item_types,
        )


def _parse_codex_rollout(
    records: list[tuple[int, dict[str, Any]]],
    source_label: str,
) -> dict[str, Any]:
    state: dict[str, Any] = {
        "events": [], "token_records": [], "turn_lifecycle": [], "seq": 0,
        "native_session_id": None, "session_cwd": None, "session_cwd_invalid": False,
        "current_cwd": None, "current_cwd_invalid": False,
        "model_name": None, "gov_version": "unknown", "seen_subagents": set(),
        "pending_calls": {}, "turns_started": 0, "current_turn_id": None,
        "last_turn_state": None, "aborted_turns_count": 0, "session_role_hint": None,
        "parent_session_id": None, "forked_from_id": None,
        "pending_thread_reset": False, "pending_tc_reset": False, "has_unknown_fc": False,
        "op_counter": [0], "write_epoch": [0],
    }
    item_types = _scan_rollout_item_types(records)
    for line_no, rec in records:
        rtype = str(rec.get("type", ""))
        pl = rec.get("payload")
        if rtype == "compacted" or isinstance(pl, dict):
            _dispatch_rollout_record(
                state, rtype=rtype, pl=pl if isinstance(pl, dict) else {}, line_no=line_no,
                ts=rec.get("timestamp"), source_label=source_label, item_types=item_types,
            )

    has_unpaired_other = any(c["name"] not in (_ROLLOUT_CMD_NAMES | {"apply_patch"}) for c in state["pending_calls"].values())
    for call in state["pending_calls"].values():
        concurrent = call["name"] in _ROLLOUT_CMD_NAMES and state["write_epoch"][0] != call.get("start_write_epoch", state["write_epoch"][0])
        state["seq"], _, flush_unk = _flush_rollout_call(
            state["events"], state["seq"], call=call, output_text="", result_observed=False,
            result_ts=None, source_label=source_label,
            session_id=state["native_session_id"] or _PENDING_SESSION_ID,
            concurrent_with_write=concurrent,
        )
        state["has_unknown_fc"] = state["has_unknown_fc"] or flush_unk

    state["events"], state["turn_lifecycle"], has_unpaired_dedup, surviving_gov_ver = _dedup_rollout_events(
        state["events"], state["turn_lifecycle"]
    )
    has_unpaired = has_unpaired_other or has_unpaired_dedup
    has_unknown_fc = any(
        e.get("tool_name") in {"write_file", "edit_file"} and e.get("target_path") is None
        for e in state["events"]
    )

    session: dict[str, Any] = {
        "session_id": state["native_session_id"] or _PENDING_SESSION_ID,
        "harness": "codex",
        "cwd": None if state["session_cwd_invalid"] else state["session_cwd"],
        "terminal_status": _rollout_terminal_status(
            has_unpaired=has_unpaired, last_turn_state=state["last_turn_state"], turns_started=state["turns_started"],
        ),
        "aborted_turns_count": state["aborted_turns_count"],
        "model": state["model_name"],
        "governance_version": surviving_gov_ver,
        "has_truncated_output": has_unknown_fc or any(e["truncated"] for e in state["events"]),
        "has_unknown_file_change": has_unknown_fc,
        "token_usage": {"status": "unknown"},
    }
    if state["session_cwd_invalid"]:
        session["cwd_invalid"] = True
    for opt_k in ("session_role_hint", "parent_session_id", "forked_from_id"):
        if state[opt_k] is not None:
            session[opt_k] = state[opt_k]
    return {
        "session": session, "events": state["events"], "truncated_records": 0,
        "token_records": state["token_records"], "turn_lifecycle": state["turn_lifecycle"],
        "native_session_id": state["native_session_id"],
    }


def _append_exec_tool_result_lc(
    turn_lifecycle: list[dict[str, Any]],
    *,
    result_observed: bool,
    line_no: int,
    seq: int,
    session_id: str,
    ts: str | None,
    turn_index: int | None,
    turn_id: str | None,
    call_id: str,
    status: str | None,
) -> None:
    if not result_observed:
        return
    turn_lifecycle.append(build_lifecycle_event(
        index=len(turn_lifecycle), line_number=line_no, seq=seq, session_id=session_id,
        harness="codex", kind="tool_result", timestamp_utc=ts, turn_index=turn_index,
        turn_id=turn_id, call_id=call_id, status=status,
    ))


def _handle_exec_item_completed(
    events: list[dict[str, Any]],
    seq: int,
    *,
    item: dict[str, Any],
    source_label: str,
    session_id: str,
    line_no: int,
    start_ts: str | None,
    result_ts: str | None,
    ev_cwd: str | None,
    ev_cwd_invalid: bool = False,
    turn_lifecycle: list[dict[str, Any]],
    turn_index: int | None,
    turn_id: str | None,
    result_observed: bool = True,
) -> tuple[int, str | None, bool]:
    itype = str(item.get("type", ""))
    cid = str(item.get("id") or f"line-{line_no}")
    eff_start = start_ts if start_ts is not None else result_ts
    start_obs = bool(start_ts is not None and _parse_rollout_iso_utc(start_ts) is not None)
    eff_res = result_ts if result_observed else None
    ev_trunc = not result_observed
    raw_failed = result_observed and str(item.get("status", "")).lower() == "failed"
    if itype == "command_execution":
        ec = item.get("exit_code") if (result_observed and isinstance(item.get("exit_code"), int)) else None
        seq, found_ver = _emit_codex_command_events(
            events, seq, source_label=source_label, session_id=session_id, line_no=line_no,
            ts=eff_start, result_ts=eff_res, call_id=cid, raw_tool_name="command_execution",
            raw_command=item.get("command"), cmd_cwd=ev_cwd, cmd_cwd_invalid=ev_cwd_invalid, parsed_cmd=item.get("parsed_cmd"),
            output_text=str(item.get("aggregated_output") or "") if result_observed else "", exit_code=ec,
            raw_failed=raw_failed, result_observed=result_observed, ev_truncated=ev_trunc,
            start_timestamp_observed=start_obs,
        )
        _append_exec_tool_result_lc(
            turn_lifecycle, result_observed=result_observed, line_no=line_no, seq=seq,
            session_id=session_id, ts=eff_res, turn_index=turn_index, turn_id=turn_id,
            call_id=cid, status=_nonempty_str(item, "status"),
        )
        return seq, found_ver, False
    if itype == "file_change":
        seq, has_unk = _emit_codex_file_change_events(
            events, seq, source_label=source_label, session_id=session_id, line_no=line_no,
            ts=eff_start, result_ts=eff_res, call_id=cid, changes=item.get("changes"), cwd=ev_cwd, cwd_invalid=ev_cwd_invalid,
            raw_failed=raw_failed, result_observed=result_observed,
        )
        _append_exec_tool_result_lc(
            turn_lifecycle, result_observed=result_observed, line_no=line_no, seq=seq,
            session_id=session_id, ts=eff_res, turn_index=turn_index, turn_id=turn_id,
            call_id=cid, status=_nonempty_str(item, "status"),
        )
        return seq, None, has_unk
    if itype == "agent_message" and result_observed:
        text = _extract_codex_message_text(item)
        if text:
            seq += 1
            events.append(_make_event(seq, source_label=source_label, session_id=session_id, harness="codex", line_number=line_no, step_index=None, ts=eff_start, cwd=ev_cwd, cwd_invalid=ev_cwd_invalid, event_type="assistant_message", text_preview=_truncate_preview(text)))
    elif itype == "collab_tool_call":
        seq += 1
        events.append(_make_event(seq, source_label=source_label, session_id=session_id, harness="codex", line_number=line_no, step_index=None, ts=eff_start, result_timestamp_utc=eff_res, cwd=ev_cwd, cwd_invalid=ev_cwd_invalid, event_type="tool_call", truncated=ev_trunc, result_observed=result_observed, tool_name="subagent", raw_tool_name="collab_tool_call", call_id=cid, actor_provenance=_actor_provenance("subagent", cid)))
        _append_exec_tool_result_lc(
            turn_lifecycle, result_observed=result_observed, line_no=line_no, seq=seq,
            session_id=session_id, ts=eff_res, turn_index=turn_index, turn_id=turn_id,
            call_id=cid, status=_nonempty_str(item, "status"),
        )
    elif itype == "error" and result_observed:
        msg = str(item.get("message") or item.get("text") or "item error")
        is_err, err_cls = _classify_error(is_error=True, exit_code=None, content=msg, agc_payload=None)
        seq += 1
        events.append(_make_event(seq, source_label=source_label, session_id=session_id, harness="codex", line_number=line_no, step_index=None, ts=eff_start, cwd=ev_cwd, cwd_invalid=ev_cwd_invalid, event_type="system_note", is_error=is_err, error_class=err_cls, text_preview=_truncate_preview(msg)))
    return seq, None, False


def _exec_terminal_status(
    last_turn_state: str | None, saw_failed: bool, turns_started: int, *, has_unpaired: bool = False
) -> str:
    if has_unpaired:
        return "incomplete"
    if last_turn_state == "failed" or (saw_failed and last_turn_state != "started"):
        return "failed"
    if last_turn_state == "started":
        return "incomplete"
    if last_turn_state == "completed":
        return "completed"
    return "incomplete" if turns_started > 0 else "unknown"


def _handle_exec_turn_event(
    state: dict[str, Any],
    *,
    rtype: str,
    rec: dict[str, Any],
    line_no: int,
    ts: str | None,
    source_label: str,
) -> None:
    active_sid = state["native_session_id"] or _PENDING_SESSION_ID
    if rtype == "turn.started":
        state["turns_started"] += 1
        state["last_turn_state"] = "started"
        state["current_turn_id"] = _nonempty_str(rec, "turn_id")
        state["turn_lifecycle"].append(build_lifecycle_event(
            index=len(state["turn_lifecycle"]), line_number=line_no, seq=None, session_id=active_sid,
            harness="codex", kind="turn_started", timestamp_utc=ts, turn_index=state["turns_started"],
            turn_id=state["current_turn_id"], status="started",
        ))
    elif rtype == "turn.completed":
        state["last_turn_state"] = "completed"
        eff_tid = _nonempty_str(rec, "turn_id") or state["current_turn_id"]
        state["turn_lifecycle"].append(build_lifecycle_event(
            index=len(state["turn_lifecycle"]), line_number=line_no, seq=None, session_id=active_sid,
            harness="codex", kind="turn_completed", timestamp_utc=ts, turn_index=state["turns_started"] or None,
            turn_id=eff_tid, status="completed",
        ))
        if "usage" in rec:
            state["token_records"].append(build_token_record(
                record_index=len(state["token_records"]), line_number=line_no, seq=None,
                session_id=active_sid, harness="codex", record_kind="per_call_usage",
                source_type="turn.completed", raw_usage=rec["usage"], timestamp_utc=ts,
                response_id=_nonempty_str(rec, "response_id"),
                turn_index=state["turns_started"] or None, turn_id=eff_tid,
                inherited_from_session_id=_nonempty_str(rec, "inherited_from_session_id"),
            ))
        state["current_turn_id"] = None
    elif rtype in {"turn.failed", "error"}:
        state["saw_failed"] = True
        state["last_turn_state"] = "failed"
        eff_tid = _nonempty_str(rec, "turn_id") or state["current_turn_id"]
        err_obj = rec.get("error") if isinstance(rec.get("error"), dict) else {}
        err_msg = str(err_obj.get("message") or rec.get("message") or "turn failed")
        is_err, err_cls = _classify_error(is_error=True, exit_code=None, content=err_msg, agc_payload=None)
        state["seq"] += 1
        err_cwd, err_cwd_inv = _resolve_ingested_cwd(None, False, (rec, ("cwd",)))
        state["events"].append(_make_event(
            state["seq"], source_label=source_label, session_id=active_sid, harness="codex",
            line_number=line_no, step_index=None, ts=ts, cwd=err_cwd, cwd_invalid=err_cwd_inv,
            event_type="system_note", is_error=is_err, error_class=err_cls, text_preview=_truncate_preview(err_msg),
        ))
        state["turn_lifecycle"].append(build_lifecycle_event(
            index=len(state["turn_lifecycle"]), line_number=line_no, seq=state["seq"], session_id=active_sid,
            harness="codex", kind="turn_failed", timestamp_utc=ts, turn_index=state["turns_started"] or None,
            turn_id=eff_tid, status="failed",
        ))
        state["current_turn_id"] = None



def _is_exec_item_write(item_obj: dict[str, Any]) -> bool:
    itype = str(item_obj.get("type", ""))
    return itype == "file_change" or (itype == "command_execution" and _cmd_has_potential_write(item_obj.get("command")))


def _record_exec_item_started(state: dict[str, Any], rec: dict[str, Any], line_no: int, ts: str | None) -> None:
    item_obj = rec["item"]
    if _is_exec_item_write(item_obj):
        state["write_epoch"] += 1
    cid = _nonempty_str(item_obj, "id")
    if cid and cid not in state["started_items"]:
        st_cwd, st_cwd_inv = _resolve_ingested_cwd(None, False, (item_obj, _ITEM_CWD_KEYS), (rec, ("cwd",)))
        state["started_items"][cid] = {
            "ts": ts,
            "cwd": st_cwd,
            "cwd_invalid": st_cwd_inv,
            "item": item_obj,
            "line_no": line_no,
            "turn_index": state["turns_started"] or None,
            "turn_id": _nonempty_str(rec, "turn_id") or state["current_turn_id"],
            "start_write_epoch": state["write_epoch"],
        }


def _apply_exec_item_completed(
    state: dict[str, Any], rec: dict[str, Any], *, source_label: str, line_no: int, ts: str | None
) -> None:
    item_obj = rec["item"]
    cid = _nonempty_str(item_obj, "id")
    started = state["started_items"].pop(cid, None) if cid else None
    concurrent = (
        str(item_obj.get("type", "")) == "command_execution"
        and isinstance(started, dict)
        and state["write_epoch"] != started.get("start_write_epoch", state["write_epoch"])
    )
    if _is_exec_item_write(item_obj):
        state["write_epoch"] += 1
    start_ts = (started.get("ts") if isinstance(started, dict) and started.get("ts") is not None else _nonempty_str(item_obj, "started_at"))
    ev_cwd, ev_cwd_inv = _resolve_exec_completed_cwd(item_obj, started, rec)
    ev_start_idx = len(state["events"])
    state["seq"], found_ver, item_unk = _handle_exec_item_completed(
        state["events"], state["seq"], item=item_obj, source_label=source_label,
        session_id=state["native_session_id"] or _PENDING_SESSION_ID, line_no=line_no,
        start_ts=start_ts, result_ts=ts, ev_cwd=ev_cwd, ev_cwd_invalid=ev_cwd_inv, turn_lifecycle=state["turn_lifecycle"],
        turn_index=state["turns_started"] or None,
        turn_id=_nonempty_str(rec, "turn_id") or state["current_turn_id"],
    )
    if ev_start_idx < len(state["events"]):
        if concurrent:
            state["events"][ev_start_idx]["concurrent_with_write"] = True
        if str(item_obj.get("type", "")) == "command_execution" and started is None:
            state["events"][ev_start_idx]["completion_only"] = True
    state["has_unknown_fc"] = state["has_unknown_fc"] or item_unk
    state["gov_version"] = found_ver or state["gov_version"]


def _flush_exec_started_items(state: dict[str, Any], *, source_label: str) -> bool:
    has_unpaired = False
    for pending in state["started_items"].values():
        p_item = pending["item"]
        if str(p_item.get("type", "")) in {"command_execution", "file_change", "collab_tool_call"}:
            has_unpaired = True
            state["seq"], _, item_unk = _handle_exec_item_completed(
                state["events"], state["seq"], item=p_item, source_label=source_label,
                session_id=state["native_session_id"] or _PENDING_SESSION_ID, line_no=pending["line_no"],
                start_ts=pending["ts"], result_ts=None, ev_cwd=pending["cwd"],
                ev_cwd_invalid=bool(pending.get("cwd_invalid")),
                turn_lifecycle=state["turn_lifecycle"], turn_index=pending["turn_index"],
                turn_id=pending["turn_id"], result_observed=False,
            )
            state["has_unknown_fc"] = state["has_unknown_fc"] or item_unk
    return has_unpaired


def _parse_codex_exec_json(
    records: list[tuple[int, dict[str, Any]]],
    source_label: str,
) -> dict[str, Any]:
    state: dict[str, Any] = {
        "events": [], "token_records": [], "turn_lifecycle": [], "seq": 0,
        "native_session_id": None, "session_cwd": None, "session_cwd_invalid": False, "gov_version": "unknown",
        "turns_started": 0, "current_turn_id": None,
        "last_turn_state": None, "saw_failed": False, "has_unknown_fc": False,
        "started_items": {}, "write_epoch": 0,
    }

    for line_no, rec in records:
        rtype = str(rec.get("type", ""))
        ts = rec.get("timestamp")
        if rtype == "thread.started":
            state["native_session_id"] = _nonempty_str(rec, "thread_id") or state["native_session_id"]
            active_sid = state["native_session_id"] or _PENDING_SESSION_ID
            rec_cwd, rec_pres, rec_inv = _extract_cwd_field(rec, ("cwd",))
            if rec_pres and state["session_cwd"] is None and not state["session_cwd_invalid"]:
                state["session_cwd"], state["session_cwd_invalid"] = (None, True) if rec_inv else (rec_cwd, False)
            state["seq"] += 1
            state["events"].append(_make_event(
                state["seq"], source_label=source_label, session_id=active_sid, harness="codex",
                line_number=line_no, step_index=None, ts=ts, cwd=None if rec_inv else rec_cwd,
                cwd_invalid=rec_inv, event_type="session_start",
            ))
            state["turn_lifecycle"].append(build_lifecycle_event(
                index=len(state["turn_lifecycle"]), line_number=line_no, seq=state["seq"],
                session_id=active_sid, harness="codex", kind="session_init", timestamp_utc=ts,
            ))
        elif rtype == "item.started" and isinstance(rec.get("item"), dict):
            _record_exec_item_started(state, rec, line_no, ts)
        elif rtype == "item.completed" and isinstance(rec.get("item"), dict):
            _apply_exec_item_completed(state, rec, source_label=source_label, line_no=line_no, ts=ts)
        else:
            _handle_exec_turn_event(state, rtype=rtype, rec=rec, line_no=line_no, ts=ts, source_label=source_label)

    has_unpaired = _flush_exec_started_items(state, source_label=source_label)
    _strip_dedup_markers(state["events"], state["turn_lifecycle"])
    session: dict[str, Any] = {
        "session_id": state["native_session_id"] or _PENDING_SESSION_ID,
        "harness": "codex",
        "cwd": None if state["session_cwd_invalid"] else state["session_cwd"],
        "terminal_status": _exec_terminal_status(
            state["last_turn_state"], state["saw_failed"], state["turns_started"], has_unpaired=has_unpaired,
        ),
        "model": None,
        "governance_version": state["gov_version"],
        "has_truncated_output": state["has_unknown_fc"] or any(e["truncated"] for e in state["events"]),
        "has_unknown_file_change": state["has_unknown_fc"],
        "token_usage": {"status": "unknown"},
    }
    if state["session_cwd_invalid"]:
        session["cwd_invalid"] = True
    return {
        "session": session, "events": state["events"], "truncated_records": 0,
        "token_records": state["token_records"], "turn_lifecycle": state["turn_lifecycle"],
        "native_session_id": state["native_session_id"],
    }


_FORMAT_PARSERS: dict[
    str,
    Callable[[list[tuple[int, dict[str, Any]]], str], dict[str, Any]],
] = {
    "agy_transcript": _parse_agy_transcript,
    "agy_stream_json": _parse_agy_stream_json,
    "codex_rollout": _parse_codex_rollout,
    "codex_exec_json": _parse_codex_exec_json,
}


def _backfill_pending_session_id(
    items: list[dict[str, Any]],
    eff_session_id: str,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in items:
        if item.get("session_id") in (None, "", _PENDING_SESSION_ID):
            updated = {**item, "session_id": eff_session_id}
            ref = updated.get("evidence_ref")
            if isinstance(ref, dict) and ref.get("session_id") in (None, "", _PENDING_SESSION_ID):
                updated["evidence_ref"] = {**ref, "session_id": eff_session_id}
            out.append(updated)
        else:
            out.append(item)
    return out


def _validate_loaded_trace_hints(
    cleaned: dict[str, Any], *, input_path: Path, fmt: str, expected_harness: str | None
) -> dict[str, Any]:
    if not isinstance(cleaned.get("session"), dict) or not isinstance(cleaned.get("events"), list):
        raise AgcBlockedError(
            "CORRUPT_TRACE_INPUT",
            detail=f"Malformed {TRACE_SCHEMA} payload in {input_path}: requires object 'session' and list 'events'.",
            path=str(input_path),
        )
    src_obj = dict(cleaned["source"]) if isinstance(cleaned.get("source"), dict) else {}
    src_fmt = str(src_obj.get("format") or "")
    if fmt != "auto" and src_fmt != fmt:
        raise AgcBlockedError(
            "UNSUPPORTED_TRACE_FORMAT",
            detail=f"Trace format '{src_fmt}' does not match requested format '{fmt}'.",
            format=fmt, path=str(input_path),
        )
    sess_h = str(cleaned["session"].get("harness") or "")
    if expected_harness is not None and sess_h != expected_harness:
        raise AgcBlockedError(
            "UNSUPPORTED_TRACE_FORMAT",
            detail=f"Harness '{expected_harness}' is incompatible with trace harness '{sess_h}'.",
            harness=expected_harness, path=str(input_path),
        )
    return src_obj


def _try_load_single_json_trace(
    raw_bytes: bytes,
    *,
    input_path: Path,
    sha256: str,
    fmt: str,
    expected_harness: str | None,
) -> dict[str, Any] | None:
    text = raw_bytes.decode("utf-8", errors="replace").strip()
    if not text.startswith("{"):
        return None
    try:
        obj = json.loads(text)
    except ValueError:
        return None
    if not isinstance(obj, dict):
        return None
    sess = obj.get("session")
    if "redacted" in obj or (isinstance(sess, dict) and "redacted" in sess):
        check_not_pre_redacted(obj, path=str(input_path))
    if obj.get("schema") != TRACE_SCHEMA:
        return None
    cleaned = _strip_reasoning(obj)
    src_obj = _validate_loaded_trace_hints(cleaned, input_path=input_path, fmt=fmt, expected_harness=expected_harness)
    src_obj.setdefault("sha256", sha256)
    cleaned["source"] = src_obj
    return normalize_trace_ir(cleaned)


def _load_trace_canonical(
    input_path: Path,
    *,
    harness: str | None,
    fmt: str,
) -> dict[str, Any]:
    expected_harness: str | None = None
    if harness is not None:
        norm_h = harness.strip().lower()
        if norm_h not in _SUPPORTED_CLI_HARNESSES:
            raise AgcBlockedError(
                "UNSUPPORTED_TRACE_FORMAT",
                detail=f"Unsupported trace harness '{harness}'. Supported: antigravity, codex.",
                harness=harness,
            )
        expected_harness = _SUPPORTED_CLI_HARNESSES[norm_h]
    if fmt != "auto" and fmt not in _FORMAT_PARSERS:
        raise AgcBlockedError(
            "UNSUPPORTED_TRACE_FORMAT",
            detail=f"Unsupported trace format '{fmt}'. Supported: {', '.join(SUPPORTED_TRACE_FORMATS)}.",
            format=fmt,
        )

    raw_bytes = _read_trace_bytes(input_path)
    sha256 = hashlib.sha256(raw_bytes).hexdigest()

    existing_ir = _try_load_single_json_trace(
        raw_bytes, input_path=input_path, sha256=sha256, fmt=fmt, expected_harness=expected_harness,
    )
    if existing_ir is not None:
        return existing_ir

    records, line_count, malformed_lines = _parse_jsonl_records(raw_bytes)
    detected_fmt = _detect_format(records) if fmt == "auto" else fmt

    if detected_fmt not in _FORMAT_PARSERS:
        raise AgcBlockedError(
            "UNSUPPORTED_TRACE_FORMAT",
            detail=f"Unsupported trace format '{detected_fmt}'.",
            format=detected_fmt,
        )
    if expected_harness is not None and _FORMAT_HARNESS_MAP[detected_fmt] != expected_harness:
        raise AgcBlockedError(
            "UNSUPPORTED_TRACE_FORMAT",
            detail=f"Harness '{harness}' is incompatible with trace format '{detected_fmt}'.",
            harness=harness,
            format=detected_fmt,
        )

    source_label = input_path.name
    parsed = _FORMAT_PARSERS[detected_fmt](records, source_label)
    native_sid = parsed["native_session_id"]
    if isinstance(native_sid, str) and native_sid.strip():
        eff_session_id = native_sid.strip()
        identity_quality = "native"
    else:
        eff_session_id = f"unattributed:{sha256[:16]}"
        identity_quality = "fallback"

    session = {
        **parsed["session"],
        "session_id": eff_session_id,
        "raw_session_id": eff_session_id,
        "identity_quality": identity_quality,
    }
    events = _backfill_pending_session_id(parsed["events"], eff_session_id)
    token_records = _backfill_pending_session_id(parsed["token_records"], eff_session_id)
    turn_lifecycle = _backfill_pending_session_id(parsed["turn_lifecycle"], eff_session_id)

    payload: dict[str, Any] = {
        "schema": TRACE_SCHEMA,
        "source": {
            "path": str(input_path),
            "format": detected_fmt,
            "sha256": sha256,
            "line_count": line_count,
            "malformed_lines": malformed_lines,
            "truncated_records": parsed["truncated_records"],
        },
        "session": session,
        "events": events,
        "token_records": token_records,
        "turn_lifecycle": turn_lifecycle,
    }
    return normalize_trace_ir(payload)


def load_trace(
    input_path: Path,
    *,
    harness: str | None = None,
    fmt: str = "auto",
    redact_paths: bool = False,
    window_start: str | None = None,
    window_end: str | None = None,
    slice_workflow: bool = False,
) -> dict[str, Any]:
    """Load an explicitly provided local trace file into normalized agc-trace/v1."""
    redacted_exc: AgcBlockedError | None = None
    payload: dict[str, Any] | None = None
    try:
        bounds = parse_window_bounds(window_start, window_end)
        ir = _load_trace_canonical(input_path, harness=harness, fmt=fmt)
        meter = meter_trace(ir, window_start=bounds.start_iso, window_end=bounds.end_iso)
        if slice_workflow and bounds.active:
            ir, _ = project_workflow_window(ir, bounds, slice_workflow=True)
        payload = {**ir, "session": {**ir["session"], "token_usage": meter}}
    except AgcBlockedError as exc:
        if not redact_paths:
            raise
        redacted_exc = redact_blocked_error(exc)
    if redacted_exc is not None:
        raise redacted_exc from None
    assert payload is not None
    if redact_paths:
        return redact_trace_payload(payload)
    return payload


def write_trace(trace_payload: dict[str, Any], output_path: Path) -> None:
    """Persist an agc-trace/v1 payload cleanly to a local file."""
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(trace_payload, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        if _is_permission_error(exc):
            raise AgcBlockedError(
                "PERMISSION_DENIED",
                detail=f"Permission denied writing trace output {output_path}: {exc}",
                path=str(output_path),
            ) from exc
        raise AgcBlockedError(
            "IO_ERROR",
            detail=f"Failed writing trace output {output_path}: {exc}",
            path=str(output_path),
        ) from exc
