"""Offline Trace Adapter normalizing Antigravity & Codex native logs into agc-trace/v1.

Only user-specified local input paths are read. Hidden chain-of-thought keys
(`thinking`, `reasoning`, `encrypted_content`, `summary_text`, `raw_content`)
are stripped at ingest and never emitted into `agc-trace/v1`.
"""
from __future__ import annotations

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
    build_lifecycle_event,
    build_token_record,
    check_not_pre_redacted,
    normalize_trace_ir,
    opt_seq,
)
from .emit_redactor import redact_blocked_error, redact_trace_payload
from .resolver import AgcBlockedError

TRACE_SCHEMA = "agc-trace/v1"
_PENDING_SESSION_ID = "__agc_pending_session__"
_SHELL_WRAPPER_BINS = frozenset({"zsh", "bash", "sh", "dash", "ksh"})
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


_APPROVAL_DENIED_TOKENS = (
    "rejected by user",
    "approval denied",
    "user denied",
    "user rejected",
    "declined by user",
    "command rejected",
    "not approved by user",
)


def is_approval_denied_text(lowered: str) -> bool:
    """Return True when tool output/error text indicates interactive user approval denial."""
    return any(tok in lowered for tok in _APPROVAL_DENIED_TOKENS)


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


def _init_token_usage_acc() -> dict[str, Any]:
    return {
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_tokens": 0,
        "seen_fields": set(),
        "turns_with_usage": 0,
        "turns_total": 0,
        "checkpoint_turns_excluded": 0,
    }


def _accumulate_token_usage(
    acc: dict[str, Any],
    source: Any,
    *,
    is_checkpoint: bool = False,
    count_turn: bool = True,
) -> None:
    keys = ("input_tokens", "output_tokens", "cache_read_tokens")
    if is_checkpoint:
        if isinstance(source, dict) and any(
            isinstance(source.get(k), int) and not isinstance(source.get(k), bool) and source[k] >= 0
            for k in keys
        ):
            acc["checkpoint_turns_excluded"] += 1
        return
    if count_turn:
        acc["turns_total"] += 1
    if not isinstance(source, dict):
        return
    found = False
    for key in keys:
        val = source.get(key)
        if isinstance(val, int) and not isinstance(val, bool) and val >= 0:
            acc[key] += val
            acc["seen_fields"].add(key)
            found = True
    if found:
        acc["turns_with_usage"] += 1


def _finalize_token_usage(acc: dict[str, Any], *, accounting: str = "sum_of_per_turn_usage") -> dict[str, Any]:
    turns_total = int(acc["turns_total"])
    turns_with = int(acc["turns_with_usage"])
    cp_excl = int(acc["checkpoint_turns_excluded"])
    seen = acc["seen_fields"]
    cov = round(turns_with / turns_total, 4) if (turns_total > 0 and turns_with > 0) else None
    if turns_with > 0:
        return {
            "status": "observed",
            "source": "native_log_metadata",
            "accounting": accounting,
            "scope": "session_api_total_not_agc_overhead",
            "input_tokens": acc["input_tokens"] if "input_tokens" in seen else None,
            "output_tokens": acc["output_tokens"] if "output_tokens" in seen else None,
            "cache_read_tokens": acc["cache_read_tokens"] if "cache_read_tokens" in seen else None,
            "turns_with_usage": turns_with,
            "turns_total": turns_total,
            "coverage_ratio": cov,
            "checkpoint_turns_excluded": cp_excl,
        }
    return {
        "status": "unknown",
        "source": None,
        "accounting": None,
        "scope": "session_api_total_not_agc_overhead",
        "input_tokens": None,
        "output_tokens": None,
        "cache_read_tokens": None,
        "turns_with_usage": 0,
        "turns_total": turns_total,
        "coverage_ratio": None,
        "checkpoint_turns_excluded": cp_excl,
    }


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
) -> dict[str, Any]:
    eff_sid = session_id if session_id is not None else _PENDING_SESSION_ID
    ev: dict[str, Any] = {
        "event_id": f"evt-{seq:04d}",
        "seq": seq,
        "session_id": eff_sid,
        "harness": harness,
        "timestamp_utc": ts,
        "result_timestamp_utc": result_timestamp_utc,
        "cwd": cwd,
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
    result_timestamp_utc: str | None = None,
) -> tuple[dict[str, Any], str | None]:
    tool_name = _normalize_tool_name(raw_name)
    args = _normalize_tool_args(raw_args)
    target_path = _extract_target_path(tool_name, args)
    command = str(args.get("CommandLine") or args.get("command") or "") or None if tool_name == "run_command" else None
    bypass = args.get("BypassSandbox") if isinstance(args.get("BypassSandbox"), bool) else None
    ev_cwd = cwd or _nonempty_str(args, "Cwd") or _nonempty_str(args, "cwd")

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
    res_ts = gen.get("created_at") if (has_pair and isinstance(gen.get("created_at"), str)) else None
    ev, gov_ver = _build_tool_event(
        seq,
        source_label=source_label,
        line_number=gen_line if has_pair else planner_line,
        step_index=step_index,
        ts=ts,
        result_timestamp_utc=res_ts,
        cwd=rec_cwd,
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
    return ev, gov_ver, (gen_line if has_pair else None)


def _infer_transcript_terminal_status(
    records: list[tuple[int, dict[str, Any]]],
    saw_end_message: bool,
    has_unpaired_trailing_tool: bool = False,
) -> str:
    if not records:
        return "unknown"
    last_rec = records[-1][1]
    if has_unpaired_trailing_tool or (str(last_rec.get("type", "")) == "PLANNER_RESPONSE" and bool(last_rec.get("tool_calls"))):
        return "incomplete"
    if saw_end_message or str(last_rec.get("status", "")).upper() == "DONE":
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
        response_id=rid, turn_index=turn_index, reset_proven=is_checkpoint,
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
    rec_truncated: bool,
    planner_turn_idx: int,
) -> tuple[int, str | None, bool, bool]:
    tool_calls = rec.get("tool_calls") if isinstance(rec.get("tool_calls"), list) else []
    step_index = rec.get("step_index")
    if not tool_calls:
        content = str(rec.get("content", "")).strip()
        if content or str(rec.get("status", "")).upper() == "DONE":
            turn_lifecycle.append(build_lifecycle_event(
                index=len(turn_lifecycle), line_number=line_no, seq=None,
                session_id=_PENDING_SESSION_ID, harness="antigravity", kind="planner_done",
                timestamp_utc=ts, turn_index=planner_turn_idx, status=_nonempty_str(rec, "status"),
            ))
        if content:
            seq += 1
            events.append(_make_event(
                seq, source_label=source_label, line_number=line_no, step_index=step_index,
                ts=ts, cwd=rec_cwd, event_type="assistant_message", truncated=rec_truncated,
                text_preview=_truncate_preview(content),
            ))
        return seq, None, bool(content), False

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
            ts=ts, rec_cwd=rec_cwd, rec_truncated=rec_truncated, k=k,
            raw_tc=raw_tc, paired_generics=paired_generics,
        )
        if gen_line is not None and isinstance(ev.get("call_id"), str):
            paired_generic_call_ids[gen_line] = ev["call_id"]
        gov_ver = found_ver or gov_ver
        events.append(ev)
    return seq, gov_ver, False, (len(paired_generics) < len(tool_calls))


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
    saw_end_message = False
    usage_acc = _init_token_usage_acc()
    last_planner_unpaired = False
    planner_turn_idx = 0
    paired_generic_call_ids: dict[int, str] = {}

    for idx, (line_no, rec) in enumerate(records):
        rtype = str(rec.get("type", ""))
        step_index = rec.get("step_index")
        ts = rec.get("created_at") if isinstance(rec.get("created_at"), str) else None
        rec_cwd = _nonempty_str(rec, "cwd")
        rec_truncated = isinstance(rec.get("truncated_fields"), list) and len(rec["truncated_fields"]) > 0
        truncated_records += int(rec_truncated)

        if rtype == "USER_INPUT":
            last_planner_unpaired = False
            seq += 1
            events.append(_make_event(
                seq, source_label=source_label, line_number=line_no, step_index=step_index,
                ts=ts, cwd=rec_cwd, event_type="user_input", truncated=rec_truncated,
                text_preview=_truncate_preview(str(rec.get("content", ""))),
            ))
        elif rtype == "CHECKPOINT":
            last_planner_unpaired = False
            seq += 1
            events.append(_make_event(
                seq, source_label=source_label, line_number=line_no, step_index=step_index,
                ts=ts, cwd=rec_cwd, event_type="system_note", raw_tool_name="CHECKPOINT",
                truncated=rec_truncated, text_preview="CHECKPOINT",
            ))
            _accumulate_token_usage(usage_acc, rec, is_checkpoint=True, count_turn=False)
            _maybe_record_transcript_usage(
                token_records, rec=rec, line_no=line_no, seq=seq, ts=ts,
                source_type="CHECKPOINT", is_checkpoint=True, turn_index=planner_turn_idx or None,
            )
        elif rtype == "GENERIC":
            turn_lifecycle.append(build_lifecycle_event(
                index=len(turn_lifecycle), line_number=line_no, seq=None,
                session_id=_PENDING_SESSION_ID, harness="antigravity", kind="tool_result",
                timestamp_utc=ts, turn_index=planner_turn_idx or None,
                call_id=paired_generic_call_ids.get(line_no), status=_nonempty_str(rec, "status"),
            ))
        elif rtype == "PLANNER_RESPONSE":
            planner_turn_idx += 1
            _accumulate_token_usage(usage_acc, rec, is_checkpoint=False, count_turn=True)
            _maybe_record_transcript_usage(
                token_records, rec=rec, line_no=line_no, seq=None, ts=ts,
                source_type="PLANNER_RESPONSE", is_checkpoint=False, turn_index=planner_turn_idx,
            )
            model_name = _nonempty_str(rec, "model") or model_name
            seq, found_ver, ended, last_planner_unpaired = _handle_transcript_planner_turn(
                events, turn_lifecycle, paired_generic_call_ids, records,
                idx=idx, line_no=line_no, rec=rec, seq=seq, source_label=source_label,
                ts=ts, rec_cwd=rec_cwd, rec_truncated=rec_truncated, planner_turn_idx=planner_turn_idx,
            )
            gov_version = found_ver or gov_version
            saw_end_message = saw_end_message or ended

    session = {
        "session_id": _PENDING_SESSION_ID,
        "harness": "antigravity",
        "cwd": None,
        "terminal_status": _infer_transcript_terminal_status(records, saw_end_message, last_planner_unpaired),
        "model": model_name,
        "governance_version": gov_version,
        "has_truncated_output": truncated_records > 0 or any(e["truncated"] for e in events),
        "token_usage": _finalize_token_usage(usage_acc, accounting="sum_of_per_turn_usage"),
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
            step_index=step_index, ts=ts, cwd=cwd, event_type="assistant_message",
            is_error=is_err, text_preview=_truncate_preview(response_text),
        ))
    seq += 1
    events.append(_make_event(
        seq, source_label=source_label, session_id=session_id, line_number=line_no,
        step_index=step_index, ts=ts, cwd=cwd, event_type="session_end", is_error=is_err,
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
        ))
    raw_name = rec.get("tool_name") if isinstance(rec.get("tool_name"), str) else None
    if not raw_name:
        return seq, None
    seq += 1
    err_msg = str(rec.get("error") or "")
    cid = str(rec.get("call_id") or f"line-{line_no}")
    ev, found_ver = _build_tool_event(
        seq, source_label=source_label, session_id=native_session_id,
        line_number=line_no, step_index=step_index, ts=ts, result_timestamp_utc=ts,
        cwd=_nonempty_str(rec, "cwd") or cwd, raw_name=raw_name, raw_args=rec.get("parameters"),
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
    model_name: str | None = None
    native_session_id: str | None = None
    gov_version = "unknown"
    terminal_status = "unknown"
    usage_acc = _init_token_usage_acc()

    for line_no, rec in records:
        rtype = str(rec.get("type", ""))
        step_index = rec.get("step_index")
        ts = rec.get("timestamp") if isinstance(rec.get("timestamp"), str) else None
        ev_truncated = isinstance(rec.get("truncated_fields"), list) and len(rec["truncated_fields"]) > 0
        truncated_records += int(ev_truncated)

        if rtype == "init":
            cwd = _nonempty_str(rec, "cwd") or cwd
            model_name = _nonempty_str(rec, "model") or model_name
            native_session_id = _nonempty_str(rec, "conversation_id") or _nonempty_str(rec, "session_id") or native_session_id
            seq += 1
            events.append(_make_event(
                seq, source_label=source_label, session_id=native_session_id,
                line_number=line_no, step_index=step_index, ts=ts, cwd=cwd, event_type="session_start",
            ))
            turn_lifecycle.append(build_lifecycle_event(
                index=len(turn_lifecycle), line_number=line_no, seq=seq,
                session_id=native_session_id or _PENDING_SESSION_ID, harness="antigravity",
                kind="session_init", timestamp_utc=ts,
            ))
        elif rtype == "result":
            _accumulate_token_usage(usage_acc, rec.get("usage"), is_checkpoint=False, count_turn=True)
            if "usage" in rec:
                token_records.append(build_token_record(
                    record_index=len(token_records), line_number=line_no, seq=None,
                    session_id=native_session_id or _PENDING_SESSION_ID, harness="antigravity",
                    record_kind="terminal_summary", source_type="result.usage",
                    raw_usage=rec["usage"], timestamp_utc=ts, turn_index=opt_seq(rec.get("num_turns")),
                ))
            seq, terminal_status = _append_stream_result_events(
                events, seq, source_label=source_label, session_id=native_session_id,
                line_no=line_no, step_index=step_index, ts=ts, cwd=_nonempty_str(rec, "cwd") or cwd, rec=rec,
            )
            turn_lifecycle.append(build_lifecycle_event(
                index=len(turn_lifecycle), line_number=line_no, seq=seq,
                session_id=native_session_id or _PENDING_SESSION_ID, harness="antigravity",
                kind="stream_result", timestamp_utc=ts, turn_index=opt_seq(rec.get("num_turns")),
                status=_nonempty_str(rec, "status"),
            ))
        else:
            seq, found_ver = _handle_stream_tool_update(
                events, token_records, turn_lifecycle, seq=seq, rec=rec, line_no=line_no,
                ts=ts, source_label=source_label, native_session_id=native_session_id,
                cwd=cwd, ev_truncated=ev_truncated,
            )
            gov_version = found_ver or gov_version

    session = {
        "session_id": native_session_id or _PENDING_SESSION_ID,
        "harness": "antigravity",
        "cwd": cwd,
        "terminal_status": terminal_status,
        "model": model_name,
        "governance_version": gov_version,
        "has_truncated_output": truncated_records > 0 or any(e["truncated"] for e in events),
        "token_usage": _finalize_token_usage(usage_acc, accounting="terminal_result_summary"),
    }
    return {
        "session": session,
        "events": events,
        "truncated_records": truncated_records,
        "token_records": token_records,
        "turn_lifecycle": turn_lifecycle,
        "native_session_id": native_session_id,
    }


def _unwrap_shell_command_with_argv(command: Any) -> tuple[str, list[str] | None]:
    if isinstance(command, list):
        parts = [str(item) for item in command]
        if len(parts) >= 3 and os.path.basename(parts[0]) in _SHELL_WRAPPER_BINS and parts[-2] in {"-c", "-lc"}:
            return parts[-1], None
        return " ".join(parts), (parts if parts else None)
    if not isinstance(command, str):
        return "", None
    stripped = command.strip()
    try:
        tokens = shlex.split(stripped)
    except ValueError:
        return stripped, None
    if len(tokens) >= 3 and tokens[-2] in {"-c", "-lc"} and os.path.basename(tokens[0]) in _SHELL_WRAPPER_BINS:
        return tokens[-1], None
    return stripped, None


def _unwrap_shell_command(command: Any) -> str:
    return _unwrap_shell_command_with_argv(command)[0]


def _normalize_codex_path(raw_path: str | None, cwd: str | None) -> str | None:
    if not raw_path or not isinstance(raw_path, str):
        return None
    cleaned = raw_path.strip().strip("'\"")
    if not cleaned:
        return None
    if cleaned.startswith("/") or cleaned.startswith("~"):
        return posixpath.normpath(cleaned) if cleaned.startswith("/") else cleaned
    if cwd and cwd.startswith("/"):
        return posixpath.normpath(posixpath.join(cwd, cleaned))
    return posixpath.normpath(cleaned)


def _strip_heredoc_bodies(shell_cmd: str) -> str:
    kept: list[str] = []
    for line in shell_cmd.splitlines():
        kept.append(line)
        masked_line = re.sub(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", '""', line)
        if "<<" in masked_line:
            break
    return "\n".join(kept)


def is_conditional_shell_command(shell_cmd: str) -> bool:
    cleaned = _strip_heredoc_bodies(shell_cmd)
    masked = re.sub(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", '""', cleaned)
    if "||" in masked or any(ch in masked for ch in ("(", ")", "{", "}", "`")):
        return True
    if "&&" in masked and (";" in masked or "\n" in masked):
        return True
    return bool(re.search(r"\b(?:if|then|elif|else|fi|case|esac|for|while|until|return|exit)\b", masked))


def _split_shell_segments(shell_cmd: str) -> list[str]:
    return [seg.strip() for seg in re.split(r"\s*(?:&&|\|\||;|\||\n)\s*", shell_cmd) if seg.strip()]


def _extract_sed_or_head_targets(prog: str, args: list[str]) -> list[str]:
    if prog == "sed":
        candidates: list[str] = []
        used_script_flag = False
        skip_next = False
        for arg in args:
            if skip_next:
                skip_next = False
                continue
            if arg in {"-e", "-f"}:
                used_script_flag = True
                skip_next = True
                continue
            if arg.startswith("-"):
                continue
            candidates.append(arg)
        return candidates if used_script_flag else candidates[1:]
    skip_next = False
    paths: list[str] = []
    for arg in args:
        if skip_next:
            skip_next = False
            continue
        if arg in {"-n", "-c", "-b"}:
            skip_next = True
            continue
        if arg.startswith("-"):
            continue
        paths.append(arg)
    return paths


def _extract_shell_reads_with_confidence(shell_cmd: str, cwd: str | None) -> tuple[list[str], bool]:
    cleaned_cmd = _strip_heredoc_bodies(shell_cmd)
    reads: list[str] = []
    seen: set[str] = set()
    for seg in _split_shell_segments(cleaned_cmd):
        try:
            tokens = shlex.split(seg)
        except ValueError:
            tokens = seg.split()
        while tokens and tokens[0] in {"then", "else", "do"}:
            tokens = tokens[1:]
        if not tokens:
            continue
        prog = os.path.basename(tokens[0])
        if prog not in {"cat", "sed", "head", "tail", "nl"}:
            continue
        raw_args: list[str] = []
        for tok in tokens[1:]:
            if any(op in tok for op in (">", "<", "&")):
                break
            raw_args.append(tok)
        targets = [a for a in raw_args if not a.startswith("-")] if prog == "cat" else _extract_sed_or_head_targets(prog, raw_args)
        for target in targets:
            norm = _normalize_codex_path(target, cwd)
            if norm and norm not in seen:
                seen.add(norm)
                reads.append(norm)
    return reads, is_conditional_shell_command(cleaned_cmd)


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


def _extract_codex_usage_dict(raw: Any) -> dict[str, int] | None:
    if not isinstance(raw, dict):
        return None
    out: dict[str, int] = {}
    for src_key, dst_key in (
        ("input_tokens", "input_tokens"),
        ("output_tokens", "output_tokens"),
        ("cached_input_tokens", "cache_read_tokens"),
        ("cache_read_tokens", "cache_read_tokens"),
    ):
        val = raw.get(src_key)
        if isinstance(val, int) and not isinstance(val, bool) and val >= 0:
            out[dst_key] = val
    return out or None


def _finalize_codex_rollout_token_usage(
    usage_records: list[dict[str, Any]],
    token_counts: list[dict[str, Any]],
    turns_total: int,
) -> dict[str, Any]:
    acc = _init_token_usage_acc()
    acc["turns_total"] = turns_total
    if usage_records:
        deduped: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for pl in usage_records:
            rid = pl.get("response_id")
            if isinstance(rid, str) and rid:
                if rid in seen_ids:
                    continue
                seen_ids.add(rid)
            deduped.append(pl)
        last_thread = _extract_codex_usage_dict(deduped[-1].get("thread_token_usage"))
        if last_thread:
            acc["turns_with_usage"] = len(deduped)
            for key, val in last_thread.items():
                acc[key] = val
                acc["seen_fields"].add(key)
        else:
            for pl in deduped:
                _accumulate_token_usage(acc, _extract_codex_usage_dict(pl.get("usage")), count_turn=False)
        acc["turns_total"] = max(turns_total, acc["turns_with_usage"])
        return _finalize_token_usage(acc, accounting="cumulative_session_total")

    if token_counts:
        prev_snap: tuple[int | None, int | None, int | None] | None = None
        last_total: dict[str, int] | None = None
        unique_steps = 0
        for pl in token_counts:
            info = pl.get("info") if isinstance(pl.get("info"), dict) else {}
            tot = _extract_codex_usage_dict(info.get("total_token_usage"))
            if not tot:
                continue
            snap = (tot.get("input_tokens"), tot.get("output_tokens"), tot.get("cache_read_tokens"))
            if snap != prev_snap:
                unique_steps += 1
                prev_snap = snap
            last_total = tot
        if last_total and unique_steps > 0:
            acc["turns_with_usage"] = unique_steps
            acc["turns_total"] = max(turns_total, unique_steps)
            for key, val in last_total.items():
                acc[key] = val
                acc["seen_fields"].add(key)
            return _finalize_token_usage(acc, accounting="cumulative_session_total")
    return _finalize_token_usage(acc, accounting="cumulative_session_total")


def _collect_codex_command_reads(parsed_cmd: Any, cmd_str: str, cmd_cwd: str | None) -> list[tuple[str, str]]:
    read_targets: list[tuple[str, str]] = []
    seen_reads: set[str] = set()
    if isinstance(parsed_cmd, list):
        for entry in parsed_cmd:
            if isinstance(entry, dict) and entry.get("type") == "read" and isinstance(entry.get("path"), str):
                norm = _normalize_codex_path(entry["path"], cmd_cwd)
                if norm and norm not in seen_reads:
                    seen_reads.add(norm)
                    read_targets.append((norm, "parsed_cmd_read"))
    if not read_targets and cmd_str:
        shell_reads, is_conditional_read = _extract_shell_reads_with_confidence(cmd_str, cmd_cwd)
        read_tag = "shell_read_unverified" if is_conditional_read else "shell_read"
        for norm in shell_reads:
            if norm not in seen_reads:
                seen_reads.add(norm)
                read_targets.append((norm, read_tag))
    return read_targets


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
    parsed_cmd: Any,
    output_text: str,
    exit_code: int | None,
    raw_failed: bool,
    result_observed: bool,
    ev_truncated: bool,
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
    events.append(_make_event(
        seq,
        source_label=source_label,
        session_id=session_id,
        harness="codex",
        line_number=line_no,
        step_index=None,
        ts=ts,
        result_timestamp_utc=eff_res_ts,
        cwd=cmd_cwd,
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
        command_output_preview=_truncate_preview(output_text),
    ))

    read_targets = _collect_codex_command_reads(parsed_cmd, cmd_str, cmd_cwd)

    gov_ver: str | None = None
    for idx, (rpath, rsrc) in enumerate(read_targets, 1):
        unverified_shell = rsrc == "shell_read_unverified"
        found = _maybe_extract_governance_version(rpath, output_text) if (not is_err and not unverified_shell) else None
        if found:
            gov_ver = found
        read_obs = False if unverified_shell else result_observed
        seq += 1
        events.append(_make_event(
            seq,
            source_label=source_label,
            session_id=session_id,
            harness="codex",
            line_number=line_no,
            step_index=None,
            ts=ts,
            result_timestamp_utc=eff_res_ts if read_obs else None,
            cwd=cmd_cwd,
            event_type="tool_call",
            truncated=ev_truncated or unverified_shell,
            tool_name="read_file",
            raw_tool_name=rsrc,
            call_id=f"{call_id}:read:{idx}",
            target_path=rpath,
            is_error=is_err,
            error_class=err_cls,
            result_observed=read_obs,
        ))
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
            event_type="tool_call",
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
    seen_subagents: set[str],
    turn_lifecycle: list[dict[str, Any]],
    turn_index: int | None,
    turn_id: str | None,
) -> tuple[int, str | None, bool, bool]:
    itype = str(item.get("type", ""))
    gov_ver: str | None = None
    has_unknown_fc = False
    saw_compaction = False
    if itype == "UserMessage":
        text = _extract_codex_message_text(item)
        if text:
            seq += 1
            events.append(_make_event(seq, source_label=source_label, session_id=session_id, harness="codex", line_number=line_no, step_index=None, ts=ts, cwd=cwd, event_type="user_input", text_preview=_truncate_preview(text)))
    elif itype == "AgentMessage":
        text = _extract_codex_message_text(item)
        if text:
            seq += 1
            events.append(_make_event(seq, source_label=source_label, session_id=session_id, harness="codex", line_number=line_no, step_index=None, ts=ts, cwd=cwd, event_type="assistant_message", text_preview=_truncate_preview(text)))
    elif itype == "CommandExecution":
        status_str = str(item.get("status", "")).lower()
        ec = item.get("exit_code") if isinstance(item.get("exit_code"), int) else None
        cid = str(item.get("id") or f"line-{line_no}")
        ev_cwd = _nonempty_str(item, "cwd") or cwd
        seq, gov_ver = _emit_codex_command_events(
            events, seq, source_label=source_label, session_id=session_id, line_no=line_no,
            ts=ts, result_ts=ts, call_id=cid, raw_tool_name="CommandExecution",
            raw_command=item.get("command"), cmd_cwd=ev_cwd, parsed_cmd=item.get("parsed_cmd"),
            output_text=str(item.get("aggregated_output") or ""), exit_code=ec,
            raw_failed=(status_str == "failed"), result_observed=True, ev_truncated=False,
        )
        turn_lifecycle.append(build_lifecycle_event(
            index=len(turn_lifecycle), line_number=line_no, seq=seq, session_id=session_id,
            harness="codex", kind="tool_result", timestamp_utc=ts, turn_index=turn_index,
            turn_id=turn_id, call_id=cid, status=_nonempty_str(item, "status"),
        ))
    elif itype == "FileChange":
        cid = str(item.get("id") or f"line-{line_no}")
        ev_cwd = _nonempty_str(item, "cwd") or cwd
        seq, has_unknown_fc = _emit_codex_file_change_events(
            events, seq, source_label=source_label, session_id=session_id, line_no=line_no,
            ts=ts, result_ts=ts, call_id=cid, changes=item.get("changes"), cwd=ev_cwd,
            raw_failed=(str(item.get("status", "")).lower() == "failed"),
        )
        turn_lifecycle.append(build_lifecycle_event(
            index=len(turn_lifecycle), line_number=line_no, seq=seq, session_id=session_id,
            harness="codex", kind="tool_result", timestamp_utc=ts, turn_index=turn_index,
            turn_id=turn_id, call_id=cid, status=_nonempty_str(item, "status"),
        ))
    elif itype == "ContextCompaction":
        saw_compaction = True
        seq += 1
        events.append(_make_event(seq, source_label=source_label, session_id=session_id, harness="codex", line_number=line_no, step_index=None, ts=ts, cwd=cwd, event_type="system_note", raw_tool_name="CHECKPOINT", text_preview="CHECKPOINT"))
    elif itype == "SubAgentActivity":
        sub_key = str(item.get("agent_thread_id") or item.get("id") or f"line-{line_no}")
        call_id = str(item.get("id") or sub_key)
        if sub_key not in seen_subagents:
            seen_subagents.add(sub_key)
            prov = {"actor_kind": "subagent", "parent_call_id": call_id}
            if item.get("agent_thread_id"):
                prov["agent_thread_id"] = str(item["agent_thread_id"])
            seq += 1
            events.append(_make_event(seq, source_label=source_label, session_id=session_id, harness="codex", line_number=line_no, step_index=None, ts=ts, result_timestamp_utc=ts, cwd=cwd, event_type="tool_call", tool_name="subagent", raw_tool_name="SubAgentActivity", call_id=call_id, actor_provenance=prov))
        turn_lifecycle.append(build_lifecycle_event(
            index=len(turn_lifecycle), line_number=line_no, seq=seq if events else None, session_id=session_id,
            harness="codex", kind="tool_result", timestamp_utc=ts, turn_index=turn_index,
            turn_id=turn_id, call_id=call_id, status=_nonempty_str(item, "status") or _nonempty_str(item, "kind"),
        ))
    return seq, gov_ver, has_unknown_fc, saw_compaction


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
) -> tuple[int, str | None, bool]:
    name = call["name"]
    line_no = call["line_no"]
    ts = call["ts"]
    call_id = call["call_id"]
    args = call["args"]
    call_cwd = call.get("cwd")
    ev_truncated = not result_observed
    eff_res_ts = result_ts if result_observed else None
    if name in {"exec_command", "shell_command", "shell"}:
        ec = _parse_exit_code_from_output(output_text) if result_observed else None
        raw_cmd = args.get("cmd") or args.get("command") or ""
        seq, gov_ver = _emit_codex_command_events(
            events, seq, source_label=source_label, session_id=session_id, line_no=line_no,
            ts=ts, result_ts=eff_res_ts, call_id=call_id, raw_tool_name=name,
            raw_command=raw_cmd, cmd_cwd=call_cwd, parsed_cmd=None, output_text=output_text,
            exit_code=ec, raw_failed=(ec is not None and ec != 0),
            result_observed=result_observed, ev_truncated=ev_truncated,
        )
        return seq, gov_ver, False
    if name == "apply_patch":
        patch_text = str(args.get("patch") or call.get("raw_input") or "")
        out_obj = None
        if output_text.strip().startswith("{"):
            try:
                out_obj = json.loads(output_text)
            except ValueError:
                out_obj = None
        ec = ((out_obj or {}).get("metadata") or {}).get("exit_code") if isinstance(out_obj, dict) else None
        raw_failed = (isinstance(ec, int) and ec != 0)
        changes, has_unknown = _extract_apply_patch_paths_checked(patch_text, call_cwd)
        for tool, target in changes:
            seq += 1
            events.append(_make_event(
                seq, source_label=source_label, session_id=session_id, harness="codex",
                line_number=line_no, step_index=None, ts=ts, result_timestamp_utc=eff_res_ts,
                cwd=call_cwd, event_type="tool_call", truncated=ev_truncated,
                result_observed=result_observed, tool_name=tool, raw_tool_name="apply_patch",
                call_id=call_id, target_path=target, is_error=raw_failed,
                error_class="command_failed" if raw_failed else "none",
            ))
        if has_unknown:
            seq += 1
            events.append(_make_event(
                seq, source_label=source_label, session_id=session_id, harness="codex",
                line_number=line_no, step_index=None, ts=ts, result_timestamp_utc=None,
                cwd=call_cwd, event_type="tool_call", truncated=True, result_observed=False,
                tool_name="edit_file", raw_tool_name="apply_patch_unknown",
                call_id=f"{call_id}:unknown", target_path=None, is_error=raw_failed,
                error_class="command_failed" if raw_failed else "none",
            ))
        return seq, None, has_unknown
    if name in {"spawn_agent", "update_plan"}:
        tool = "subagent" if name == "spawn_agent" else "plan_control"
        seq += 1
        events.append(_make_event(
            seq, source_label=source_label, session_id=session_id, harness="codex",
            line_number=line_no, step_index=None, ts=ts, result_timestamp_utc=eff_res_ts,
            cwd=call_cwd, event_type="tool_call", truncated=ev_truncated,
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
    item_types: set[str],
    pending_calls: dict[str, dict[str, Any]],
    turn_lifecycle: list[dict[str, Any]],
    turn_index: int | None,
) -> tuple[int, str | None, bool, bool]:
    sub = str(pl.get("type", ""))
    if sub == "compaction":
        seq += 1
        events.append(_make_event(seq, source_label=source_label, session_id=session_id, harness="codex", line_number=line_no, step_index=None, ts=ts, cwd=cwd, event_type="system_note", raw_tool_name="CHECKPOINT", text_preview="CHECKPOINT"))
        return seq, None, False, True
    if sub in {"function_call", "custom_tool_call"}:
        name = str(pl.get("name", ""))
        skip_cmd = "CommandExecution" in item_types and name in {"exec", "exec_command", "shell_command", "shell"}
        if skip_cmd or ("FileChange" in item_types and name == "apply_patch") or ("SubAgentActivity" in item_types and name == "spawn_agent"):
            return seq, None, False, False
        cid = str(pl.get("call_id") or f"line-{line_no}")
        parsed_args = _normalize_tool_args(_parse_json_object_or_raw(pl.get("arguments")))
        call_cwd = _nonempty_str(parsed_args, "workdir") or cwd
        pending_calls[cid] = {
            "name": name,
            "call_id": cid,
            "args": parsed_args,
            "raw_input": pl.get("input"),
            "line_no": line_no,
            "ts": ts,
            "cwd": call_cwd,
        }
        turn_lifecycle.append(build_lifecycle_event(
            index=len(turn_lifecycle), line_number=line_no, seq=None, session_id=session_id,
            harness="codex", kind="planner_tool_call", timestamp_utc=ts, turn_index=turn_index,
            call_id=cid,
        ))
        return seq, None, False, False
    if sub in {"function_call_output", "custom_tool_call_output"}:
        call = pending_calls.pop(str(pl.get("call_id") or ""), None)
        if call is not None:
            seq, found_ver, has_unk = _flush_rollout_call(
                events, seq, call=call, output_text=str(pl.get("output") or ""),
                result_observed=True, result_ts=ts, source_label=source_label, session_id=session_id,
            )
            turn_lifecycle.append(build_lifecycle_event(
                index=len(turn_lifecycle), line_number=line_no, seq=seq if events else None,
                session_id=session_id, harness="codex", kind="tool_result", timestamp_utc=ts,
                turn_index=turn_index, call_id=call["call_id"],
            ))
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
    pending_tc_reset: bool,
) -> bool:
    info = pl.get("info")
    if not isinstance(info, dict):
        return pending_tc_reset
    if "total_token_usage" in info:
        token_records.append(build_token_record(
            record_index=len(token_records), line_number=line_no, seq=None,
            session_id=session_id, harness="codex", record_kind="cumulative_token_count",
            source_type="token_count.total_token_usage", raw_usage=info["total_token_usage"],
            is_checkpoint=False, timestamp_utc=ts, response_id=None, turn_index=turn_index,
            reset_proven=pending_tc_reset,
        ))
        pending_tc_reset = False
    if "last_token_usage" in info:
        token_records.append(build_token_record(
            record_index=len(token_records), line_number=line_no, seq=None,
            session_id=session_id, harness="codex", record_kind="per_call_usage",
            source_type="token_count.last_token_usage", raw_usage=info["last_token_usage"],
            is_checkpoint=False, timestamp_utc=ts, response_id=None, turn_index=turn_index,
            reset_proven=False,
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
    pending_thread_reset: bool,
) -> bool:
    rid = _nonempty_str(pl, "response_id")
    if "thread_token_usage" in pl:
        token_records.append(build_token_record(
            record_index=len(token_records), line_number=line_no, seq=None,
            session_id=session_id, harness="codex", record_kind="cumulative_thread",
            source_type="token_usage_record.thread_token_usage", raw_usage=pl["thread_token_usage"],
            is_checkpoint=False, timestamp_utc=ts, response_id=rid, turn_index=turn_index,
            reset_proven=pending_thread_reset,
        ))
        pending_thread_reset = False
    if "usage" in pl:
        token_records.append(build_token_record(
            record_index=len(token_records), line_number=line_no, seq=None,
            session_id=session_id, harness="codex", record_kind="per_call_usage",
            source_type="token_usage_record.usage", raw_usage=pl["usage"],
            is_checkpoint=False, timestamp_utc=ts, response_id=rid, turn_index=turn_index,
            reset_proven=False,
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
    seen_subagents: set[str],
    token_counts: list[dict[str, Any]],
    token_records: list[dict[str, Any]],
    turn_lifecycle: list[dict[str, Any]],
    turns_started: int,
    pending_tc_reset: bool,
) -> tuple[int, str | None, int, str | None, bool, bool, bool]:
    sub = str(pl.get("type", ""))
    turn_id = _nonempty_str(pl, "turn_id")
    if sub == "token_count":
        token_counts.append(pl)
        pending_tc_reset = _append_rollout_token_count_records(
            token_records, pl=pl, line_no=line_no, ts=ts, session_id=session_id,
            turn_index=turns_started or None, pending_tc_reset=pending_tc_reset,
        )
        return seq, None, 0, None, False, False, pending_tc_reset
    if sub == "item_completed" and isinstance(pl.get("item"), dict):
        seq, found_ver, has_unk, saw_cp = _handle_rollout_item_completed(
            events, seq, item=pl["item"], source_label=source_label, session_id=session_id,
            line_no=line_no, ts=ts, cwd=cwd, seen_subagents=seen_subagents,
            turn_lifecycle=turn_lifecycle, turn_index=turns_started or None, turn_id=turn_id,
        )
        return seq, found_ver, 0, None, has_unk, saw_cp, pending_tc_reset
    turn_map = {
        "task_started": ("started", "turn_started", 1, "started"),
        "task_complete": ("completed", "turn_completed", 0, "completed"),
        "turn_aborted": ("aborted", "turn_aborted", 0, _nonempty_str(pl, "reason") or "aborted"),
    }
    if sub in turn_map:
        t_state, lc_kind, dt, st_val = turn_map[sub]
        eff_ti = (turns_started + dt) or None
        turn_lifecycle.append(build_lifecycle_event(
            index=len(turn_lifecycle), line_number=line_no, seq=None, session_id=session_id,
            harness="codex", kind=lc_kind, timestamp_utc=ts, turn_index=eff_ti,
            turn_id=turn_id, status=st_val,
        ))
        return seq, None, dt, t_state, False, False, pending_tc_reset
    return seq, None, 0, None, False, False, pending_tc_reset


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
    meta_cwd = _nonempty_str(pl, "cwd")
    if meta_cwd is not None:
        state["current_cwd"] = meta_cwd
        state["session_cwd"] = state["session_cwd"] or meta_cwd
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
        seq, found_ver, dt, turn_state, ev_unk, saw_cp, state["pending_tc_reset"] = _handle_rollout_event_msg(
            state["events"], state["seq"], pl=pl, line_no=line_no, ts=ts, source_label=source_label,
            session_id=active_sid, cwd=state["current_cwd"], seen_subagents=state["seen_subagents"],
            token_counts=state["token_counts"], token_records=state["token_records"],
            turn_lifecycle=state["turn_lifecycle"], turns_started=state["turns_started"],
            pending_tc_reset=state["pending_tc_reset"],
        )
        state["seq"] = seq
        state["turns_started"] += dt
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
            session_id=active_sid, cwd=state["current_cwd"], item_types=item_types,
            pending_calls=state["pending_calls"], turn_lifecycle=state["turn_lifecycle"],
            turn_index=state["turns_started"] or None,
        )
        state["seq"] = seq
        state["has_unknown_fc"] = state["has_unknown_fc"] or resp_unk
        if saw_cp:
            state["pending_thread_reset"] = state["pending_tc_reset"] = True
        state["gov_version"] = found_ver or state["gov_version"]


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
            line_number=line_no, step_index=None, ts=ts, cwd=state["current_cwd"],
            event_type="system_note", raw_tool_name="CHECKPOINT", text_preview="CHECKPOINT",
        ))
    elif rtype == "turn_context":
        state["model_name"] = _nonempty_str(pl, "model") or state["model_name"]
        if "cwd" in pl:
            tc_cwd = _nonempty_str(pl, "cwd")
            state["current_cwd"] = tc_cwd
            state["session_cwd"] = state["session_cwd"] or tc_cwd
    elif rtype == "token_usage_record":
        state["usage_records"].append(pl)
        state["pending_thread_reset"] = _append_rollout_usage_records(
            state["token_records"], pl=pl, line_no=line_no, ts=ts, session_id=active_sid,
            turn_index=state["turns_started"] or None, pending_thread_reset=state["pending_thread_reset"],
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
        "native_session_id": None, "session_cwd": None, "current_cwd": None,
        "model_name": None, "gov_version": "unknown", "usage_records": [],
        "token_counts": [], "seen_subagents": set(), "pending_calls": {},
        "turns_started": 0, "last_turn_state": None, "aborted_turns_count": 0,
        "session_role_hint": None, "parent_session_id": None, "forked_from_id": None,
        "pending_thread_reset": False, "pending_tc_reset": False, "has_unknown_fc": False,
    }
    item_types = _scan_rollout_item_types(records)
    for line_no, rec in records:
        pl = rec.get("payload")
        if isinstance(pl, dict):
            _dispatch_rollout_record(
                state, rtype=str(rec.get("type", "")), pl=pl, line_no=line_no,
                ts=_nonempty_str(rec, "timestamp"), source_label=source_label, item_types=item_types,
            )

    has_unpaired = len(state["pending_calls"]) > 0
    for call in state["pending_calls"].values():
        state["seq"], _, flush_unk = _flush_rollout_call(
            state["events"], state["seq"], call=call, output_text="", result_observed=False,
            result_ts=None, source_label=source_label,
            session_id=state["native_session_id"] or _PENDING_SESSION_ID,
        )
        state["has_unknown_fc"] = state["has_unknown_fc"] or flush_unk

    session: dict[str, Any] = {
        "session_id": state["native_session_id"] or _PENDING_SESSION_ID,
        "harness": "codex",
        "cwd": state["session_cwd"],
        "terminal_status": _rollout_terminal_status(
            has_unpaired=has_unpaired, last_turn_state=state["last_turn_state"], turns_started=state["turns_started"],
        ),
        "aborted_turns_count": state["aborted_turns_count"],
        "model": state["model_name"],
        "governance_version": state["gov_version"],
        "has_truncated_output": state["has_unknown_fc"] or any(e["truncated"] for e in state["events"]),
        "has_unknown_file_change": state["has_unknown_fc"],
        "token_usage": _finalize_codex_rollout_token_usage(
            state["usage_records"], state["token_counts"], state["turns_started"]
        ),
    }
    for opt_k in ("session_role_hint", "parent_session_id", "forked_from_id"):
        if state[opt_k] is not None:
            session[opt_k] = state[opt_k]
    return {
        "session": session, "events": state["events"], "truncated_records": 0,
        "token_records": state["token_records"], "turn_lifecycle": state["turn_lifecycle"],
        "native_session_id": state["native_session_id"],
    }


def _handle_exec_item_completed(
    events: list[dict[str, Any]],
    seq: int,
    *,
    item: dict[str, Any],
    source_label: str,
    session_id: str,
    line_no: int,
    ts: str | None,
    ev_cwd: str | None,
    turn_lifecycle: list[dict[str, Any]],
    turn_index: int | None,
) -> tuple[int, str | None, bool]:
    itype = str(item.get("type", ""))
    cid = str(item.get("id") or f"line-{line_no}")
    if itype == "command_execution":
        ec = item.get("exit_code") if isinstance(item.get("exit_code"), int) else None
        seq, found_ver = _emit_codex_command_events(
            events, seq, source_label=source_label, session_id=session_id, line_no=line_no,
            ts=ts, result_ts=ts, call_id=cid, raw_tool_name="command_execution",
            raw_command=item.get("command"), cmd_cwd=ev_cwd, parsed_cmd=item.get("parsed_cmd"),
            output_text=str(item.get("aggregated_output") or ""), exit_code=ec,
            raw_failed=(str(item.get("status", "")).lower() == "failed"), result_observed=True, ev_truncated=False,
        )
        turn_lifecycle.append(build_lifecycle_event(
            index=len(turn_lifecycle), line_number=line_no, seq=seq, session_id=session_id,
            harness="codex", kind="tool_result", timestamp_utc=ts, turn_index=turn_index,
            call_id=cid, status=_nonempty_str(item, "status"),
        ))
        return seq, found_ver, False
    if itype == "file_change":
        seq, has_unk = _emit_codex_file_change_events(
            events, seq, source_label=source_label, session_id=session_id, line_no=line_no,
            ts=ts, result_ts=ts, call_id=cid, changes=item.get("changes"), cwd=ev_cwd,
            raw_failed=(str(item.get("status", "")).lower() == "failed"),
        )
        turn_lifecycle.append(build_lifecycle_event(
            index=len(turn_lifecycle), line_number=line_no, seq=seq, session_id=session_id,
            harness="codex", kind="tool_result", timestamp_utc=ts, turn_index=turn_index,
            call_id=cid, status=_nonempty_str(item, "status"),
        ))
        return seq, None, has_unk
    if itype == "agent_message":
        text = _extract_codex_message_text(item)
        if text:
            seq += 1
            events.append(_make_event(seq, source_label=source_label, session_id=session_id, harness="codex", line_number=line_no, step_index=None, ts=ts, cwd=ev_cwd, event_type="assistant_message", text_preview=_truncate_preview(text)))
    elif itype == "collab_tool_call":
        seq += 1
        events.append(_make_event(seq, source_label=source_label, session_id=session_id, harness="codex", line_number=line_no, step_index=None, ts=ts, result_timestamp_utc=ts, cwd=ev_cwd, event_type="tool_call", tool_name="subagent", raw_tool_name="collab_tool_call", call_id=cid, actor_provenance=_actor_provenance("subagent", cid)))
        turn_lifecycle.append(build_lifecycle_event(
            index=len(turn_lifecycle), line_number=line_no, seq=seq, session_id=session_id,
            harness="codex", kind="tool_result", timestamp_utc=ts, turn_index=turn_index,
            call_id=cid, status=_nonempty_str(item, "status"),
        ))
    elif itype == "error":
        msg = str(item.get("message") or item.get("text") or "item error")
        is_err, err_cls = _classify_error(is_error=True, exit_code=None, content=msg, agc_payload=None)
        seq += 1
        events.append(_make_event(seq, source_label=source_label, session_id=session_id, harness="codex", line_number=line_no, step_index=None, ts=ts, cwd=ev_cwd, event_type="system_note", is_error=is_err, error_class=err_cls, text_preview=_truncate_preview(msg)))
    return seq, None, False


def _exec_terminal_status(last_turn_state: str | None, saw_failed: bool, turns_started: int) -> str:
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
        state["turn_lifecycle"].append(build_lifecycle_event(
            index=len(state["turn_lifecycle"]), line_number=line_no, seq=None, session_id=active_sid,
            harness="codex", kind="turn_started", timestamp_utc=ts, turn_index=state["turns_started"],
            turn_id=_nonempty_str(rec, "turn_id"), status="started",
        ))
    elif rtype == "turn.completed":
        state["last_turn_state"] = "completed"
        _accumulate_token_usage(state["usage_acc"], _extract_codex_usage_dict(rec.get("usage")), is_checkpoint=False, count_turn=True)
        state["turn_lifecycle"].append(build_lifecycle_event(
            index=len(state["turn_lifecycle"]), line_number=line_no, seq=None, session_id=active_sid,
            harness="codex", kind="turn_completed", timestamp_utc=ts, turn_index=state["turns_started"] or None,
            turn_id=_nonempty_str(rec, "turn_id"), status="completed",
        ))
        if "usage" in rec:
            state["token_records"].append(build_token_record(
                record_index=len(state["token_records"]), line_number=line_no, seq=None,
                session_id=active_sid, harness="codex", record_kind="per_call_usage",
                source_type="turn.completed", raw_usage=rec["usage"], timestamp_utc=ts,
                turn_index=state["turns_started"] or None,
            ))
    elif rtype in {"turn.failed", "error"}:
        state["saw_failed"] = True
        state["last_turn_state"] = "failed"
        err_obj = rec.get("error") if isinstance(rec.get("error"), dict) else {}
        err_msg = str(err_obj.get("message") or rec.get("message") or "turn failed")
        is_err, err_cls = _classify_error(is_error=True, exit_code=None, content=err_msg, agc_payload=None)
        state["seq"] += 1
        state["events"].append(_make_event(
            state["seq"], source_label=source_label, session_id=active_sid, harness="codex",
            line_number=line_no, step_index=None, ts=ts, cwd=_nonempty_str(rec, "cwd"),
            event_type="system_note", is_error=is_err, error_class=err_cls, text_preview=_truncate_preview(err_msg),
        ))
        state["turn_lifecycle"].append(build_lifecycle_event(
            index=len(state["turn_lifecycle"]), line_number=line_no, seq=state["seq"], session_id=active_sid,
            harness="codex", kind="turn_failed", timestamp_utc=ts, turn_index=state["turns_started"] or None,
            turn_id=_nonempty_str(rec, "turn_id"), status="failed",
        ))


def _parse_codex_exec_json(
    records: list[tuple[int, dict[str, Any]]],
    source_label: str,
) -> dict[str, Any]:
    state: dict[str, Any] = {
        "events": [], "token_records": [], "turn_lifecycle": [], "seq": 0,
        "native_session_id": None, "session_cwd": None, "gov_version": "unknown",
        "usage_acc": _init_token_usage_acc(), "turns_started": 0,
        "last_turn_state": None, "saw_failed": False, "has_unknown_fc": False,
    }

    for line_no, rec in records:
        rtype = str(rec.get("type", ""))
        ts = rec.get("timestamp") if isinstance(rec.get("timestamp"), str) else None
        if rtype == "thread.started":
            state["native_session_id"] = _nonempty_str(rec, "thread_id") or state["native_session_id"]
            active_sid = state["native_session_id"] or _PENDING_SESSION_ID
            state["session_cwd"] = _nonempty_str(rec, "cwd") or state["session_cwd"]
            state["seq"] += 1
            state["events"].append(_make_event(
                state["seq"], source_label=source_label, session_id=active_sid, harness="codex",
                line_number=line_no, step_index=None, ts=ts, cwd=_nonempty_str(rec, "cwd"), event_type="session_start",
            ))
            state["turn_lifecycle"].append(build_lifecycle_event(
                index=len(state["turn_lifecycle"]), line_number=line_no, seq=state["seq"],
                session_id=active_sid, harness="codex", kind="session_init", timestamp_utc=ts,
            ))
        elif rtype == "item.completed" and isinstance(rec.get("item"), dict):
            ev_cwd = _nonempty_str(rec["item"], "cwd") or _nonempty_str(rec, "cwd")
            state["seq"], found_ver, item_unk = _handle_exec_item_completed(
                state["events"], state["seq"], item=rec["item"], source_label=source_label,
                session_id=state["native_session_id"] or _PENDING_SESSION_ID, line_no=line_no,
                ts=ts, ev_cwd=ev_cwd, turn_lifecycle=state["turn_lifecycle"],
                turn_index=state["turns_started"] or None,
            )
            state["has_unknown_fc"] = state["has_unknown_fc"] or item_unk
            state["gov_version"] = found_ver or state["gov_version"]
        else:
            _handle_exec_turn_event(state, rtype=rtype, rec=rec, line_no=line_no, ts=ts, source_label=source_label)

    state["usage_acc"]["turns_total"] = max(int(state["usage_acc"]["turns_total"]), state["turns_started"])
    session = {
        "session_id": state["native_session_id"] or _PENDING_SESSION_ID,
        "harness": "codex",
        "cwd": state["session_cwd"],
        "terminal_status": _exec_terminal_status(state["last_turn_state"], state["saw_failed"], state["turns_started"]),
        "model": None,
        "governance_version": state["gov_version"],
        "has_truncated_output": state["has_unknown_fc"] or any(e["truncated"] for e in state["events"]),
        "has_unknown_file_change": state["has_unknown_fc"],
        "token_usage": _finalize_token_usage(state["usage_acc"], accounting="sum_of_per_turn_usage"),
    }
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
    if fmt != "auto" and src_fmt and src_fmt != fmt:
        raise AgcBlockedError(
            "UNSUPPORTED_TRACE_FORMAT",
            detail=f"Trace format '{src_fmt}' does not match requested format '{fmt}'.",
            format=fmt, path=str(input_path),
        )
    sess_h = str(cleaned["session"].get("harness") or "")
    if expected_harness is not None and sess_h and sess_h != expected_harness:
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
) -> dict[str, Any]:
    """Load an explicitly provided local trace file into normalized agc-trace/v1."""
    redacted_exc: AgcBlockedError | None = None
    payload: dict[str, Any] | None = None
    try:
        payload = _load_trace_canonical(input_path, harness=harness, fmt=fmt)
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
