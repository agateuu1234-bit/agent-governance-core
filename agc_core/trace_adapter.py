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

from .resolver import AgcBlockedError

TRACE_SCHEMA = "agc-trace/v1"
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
_HOME_PREFIX_RE = re.compile(r"(/Users/[^/\s\"']+)|(/home/[^/\s\"']+)")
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


def _redact_string(text: str, active_home: str) -> str:
    if active_home and active_home != "/":
        text = text.replace(active_home, "<HOME>")
    return _HOME_PREFIX_RE.sub("<HOME>", text)


def _redact_value(value: Any, active_home: str) -> Any:
    if isinstance(value, str):
        return _redact_string(value, active_home)
    if isinstance(value, list):
        return [_redact_value(item, active_home) for item in value]
    if isinstance(value, dict):
        return {k: _redact_value(v, active_home) for k, v in value.items()}
    return value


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


def parse_iso_utc_strict(ts: str | None) -> datetime | None:
    """Parse an ISO-8601 timestamp requiring timezone offset/Z and normalize to UTC."""
    if not ts or not isinstance(ts, str):
        return None
    s = ts.strip()
    if not s:
        return None
    if s.endswith(("Z", "z")):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    return dt.astimezone(timezone.utc)


def _resolve_window_bounds(
    window_start: str | None,
    window_end: str | None,
) -> tuple[datetime | None, datetime | None, dict[str, Any] | None]:
    start_dt: datetime | None = None
    end_dt: datetime | None = None
    if window_start is not None:
        start_dt = parse_iso_utc_strict(window_start)
        if start_dt is None:
            raise AgcBlockedError(
                "INVALID_TIME_WINDOW",
                detail=f"Invalid --window-start UTC ISO-8601 timestamp '{window_start}'.",
            )
    if window_end is not None:
        end_dt = parse_iso_utc_strict(window_end)
        if end_dt is None:
            raise AgcBlockedError(
                "INVALID_TIME_WINDOW",
                detail=f"Invalid --window-end UTC ISO-8601 timestamp '{window_end}'.",
            )
    if start_dt is not None and end_dt is not None and start_dt >= end_dt:
        raise AgcBlockedError(
            "INVALID_TIME_WINDOW",
            detail=f"Invalid empty/inverted time window: start '{window_start}' >= end '{window_end}'.",
        )
    if start_dt is None and end_dt is None:
        return None, None, None
    return start_dt, end_dt, {
        "start_utc": start_dt.isoformat().replace("+00:00", "Z") if start_dt else None,
        "end_utc": end_dt.isoformat().replace("+00:00", "Z") if end_dt else None,
        "boundary_semantics": "half_open_left_closed_right_open",
        "applies_to": ["workflow_events", "token_usage"],
    }


def _in_half_open_window(
    ts_dt: datetime | None,
    win_start_dt: datetime | None,
    win_end_dt: datetime | None,
) -> bool | None:
    """Return True if in [start, end), False if outside, None if timestamp unavailable."""
    if win_start_dt is None and win_end_dt is None:
        return True
    if ts_dt is None:
        return None
    if win_start_dt is not None and ts_dt < win_start_dt:
        return False
    if win_end_dt is not None and ts_dt >= win_end_dt:
        return False
    return True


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
    ev: dict[str, Any] = {
        "event_id": f"evt-{seq:04d}",
        "seq": seq,
        "session_id": session_id or source_label,
        "harness": harness,
        "timestamp_utc": ts,
        "event_type": event_type,
        "evidence_ref": {"source_label": source_label, "session_id": session_id or source_label, "line_number": line_number, "step_index": step_index},
        "truncated": truncated,
        "result_observed": result_observed,
        "tool_name": tool_name,
        "raw_tool_name": raw_tool_name,
        "call_id": call_id,
        "target_path": target_path,
        "command": command,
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
) -> tuple[dict[str, Any], str | None]:
    tool_name = _normalize_tool_name(raw_name)
    args = _normalize_tool_args(raw_args)
    target_path = _extract_target_path(tool_name, args)
    command = str(args.get("CommandLine") or args.get("command") or "") or None if tool_name == "run_command" else None
    bypass = args.get("BypassSandbox") if isinstance(args.get("BypassSandbox"), bool) else None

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
        line_number=line_number,
        step_index=step_index,
        ts=ts,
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
    rec_truncated: bool,
    k: int,
    raw_tc: dict[str, Any],
    paired_generics: list[tuple[int, dict[str, Any]]],
) -> tuple[dict[str, Any], str | None]:
    has_pair = k < len(paired_generics)
    gen_line, gen = paired_generics[k] if has_pair else (planner_line, {})
    gen_trunc = isinstance(gen.get("truncated_fields"), list) and len(gen["truncated_fields"]) > 0
    gen_content = str(gen.get("content", "")) if isinstance(gen.get("content"), str) else ""
    exit_code = gen.get("exit_code") if isinstance(gen.get("exit_code"), int) else None
    raw_status = str(gen.get("status", "")).upper()
    ev, gov_ver = _build_tool_event(
        seq,
        source_label=source_label,
        line_number=gen_line if has_pair else planner_line,
        step_index=step_index,
        ts=ts,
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
    return ev, gov_ver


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


def _parse_agy_transcript(
    records: list[tuple[int, dict[str, Any]]],
    source_label: str,
    *,
    win_start_dt: datetime | None = None,
    win_end_dt: datetime | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], int]:
    events: list[dict[str, Any]] = []
    seq = 0
    truncated_records = 0
    model_name: str | None = None
    gov_version = "unknown"
    saw_end_message = False
    usage_acc = _init_token_usage_acc()
    last_planner_unpaired = False
    windowed = win_start_dt is not None or win_end_dt is not None
    untimestamped_usage = False

    for idx, (line_no, rec) in enumerate(records):
        rtype = str(rec.get("type", ""))
        step_index = rec.get("step_index")
        ts = rec.get("created_at") if isinstance(rec.get("created_at"), str) else None
        ts_dt = parse_iso_utc_strict(ts)
        in_win = _in_half_open_window(ts_dt, win_start_dt, win_end_dt) if windowed else True
        trunc_fields = rec.get("truncated_fields")
        rec_truncated = isinstance(trunc_fields, list) and len(trunc_fields) > 0
        if rec_truncated and (in_win is True):
            truncated_records += 1

        if rtype == "USER_INPUT":
            last_planner_unpaired = False
            seq += 1
            events.append(_make_event(
                seq,
                source_label=source_label,
                line_number=line_no,
                step_index=step_index,
                ts=ts,
                event_type="user_input",
                truncated=rec_truncated,
                text_preview=_truncate_preview(str(rec.get("content", ""))),
            ))
            continue

        if rtype == "CHECKPOINT":
            last_planner_unpaired = False
            seq += 1
            events.append(_make_event(
                seq,
                source_label=source_label,
                line_number=line_no,
                step_index=step_index,
                ts=ts,
                event_type="system_note",
                raw_tool_name="CHECKPOINT",
                truncated=rec_truncated,
                text_preview="CHECKPOINT",
            ))
            if in_win is True:
                _accumulate_token_usage(usage_acc, rec, is_checkpoint=True, count_turn=False)
            continue

        if rtype != "PLANNER_RESPONSE":
            continue

        if windowed:
            if in_win is None:
                untimestamped_usage = True
            elif in_win is True:
                _accumulate_token_usage(usage_acc, rec, is_checkpoint=False, count_turn=True)
        else:
            _accumulate_token_usage(usage_acc, rec, is_checkpoint=False, count_turn=True)
        if isinstance(rec.get("model"), str) and rec["model"].strip():
            model_name = rec["model"].strip()
        tool_calls = rec.get("tool_calls") if isinstance(rec.get("tool_calls"), list) else []

        if not tool_calls:
            last_planner_unpaired = False
            content = str(rec.get("content", "")).strip()
            if content:
                saw_end_message = True
                seq += 1
                events.append(_make_event(
                    seq,
                    source_label=source_label,
                    line_number=line_no,
                    step_index=step_index,
                    ts=ts,
                    event_type="assistant_message",
                    truncated=rec_truncated,
                    text_preview=_truncate_preview(content),
                ))
            continue

        paired_generics = _pair_transcript_tool_results(records, idx, len(tool_calls))
        last_planner_unpaired = len(paired_generics) < len(tool_calls)
        for k, raw_tc in enumerate(tool_calls):
            if not isinstance(raw_tc, dict):
                continue
            seq += 1
            ev, found_ver = _build_transcript_tool_event(
                seq,
                source_label=source_label,
                planner_line=line_no,
                step_index=step_index,
                ts=ts,
                rec_truncated=rec_truncated,
                k=k,
                raw_tc=raw_tc,
                paired_generics=paired_generics,
            )
            if found_ver:
                gov_version = found_ver
            events.append(ev)

    tok_usage = _finalize_token_usage(
        usage_acc,
        accounting="windowed_sum_of_per_turn_usage" if windowed else "sum_of_per_turn_usage",
    )
    if windowed:
        tok_usage["source_record_type"] = "agy_planner_response"
        tok_usage["input_includes_cache"] = False
        if untimestamped_usage:
            tok_usage["status"] = "partial"
            tok_usage["reason"] = "UNTIMESTAMPED_USAGE_RECORDS"
            tok_usage["warnings"] = ["One or more PLANNER_RESPONSE records lacked valid UTC timestamps under time window filtering."]
    session = {
        "session_id": source_label,
        "harness": "antigravity",
        "cwd": None,
        "terminal_status": _infer_transcript_terminal_status(records, saw_end_message, last_planner_unpaired),
        "model": model_name,
        "governance_version": gov_version,
        "has_truncated_output": truncated_records > 0 or any(e["truncated"] for e in events),
        "token_usage": tok_usage,
    }
    return session, events, truncated_records


def _append_stream_result_events(
    events: list[dict[str, Any]],
    seq: int,
    *,
    source_label: str,
    line_no: int,
    step_index: Any,
    ts: str | None,
    rec: dict[str, Any],
) -> tuple[int, str]:
    res_status = str(rec.get("status", "")).upper()
    terminal_status = "completed" if res_status == "SUCCESS" else ("failed" if res_status in {"ERROR", "FAILED"} else "unknown")
    is_err = res_status in {"ERROR", "FAILED"}
    response_text = str(rec.get("response", "")).strip()
    if response_text:
        seq += 1
        events.append(_make_event(
            seq,
            source_label=source_label,
            line_number=line_no,
            step_index=step_index,
            ts=ts,
            event_type="assistant_message",
            is_error=is_err,
            text_preview=_truncate_preview(response_text),
        ))
    seq += 1
    events.append(_make_event(
        seq,
        source_label=source_label,
        line_number=line_no,
        step_index=step_index,
        ts=ts,
        event_type="session_end",
        is_error=is_err,
    ))
    return seq, terminal_status


def _parse_agy_stream_json(
    records: list[tuple[int, dict[str, Any]]],
    source_label: str,
    *,
    win_start_dt: datetime | None = None,
    win_end_dt: datetime | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], int]:
    events: list[dict[str, Any]] = []
    seq = 0
    truncated_records = 0
    cwd: str | None = None
    model_name: str | None = None
    gov_version = "unknown"
    terminal_status = "unknown"
    usage_acc = _init_token_usage_acc()
    windowed = win_start_dt is not None or win_end_dt is not None
    untimestamped_usage = False
    saw_out_of_window = False
    window_unattributed_usage = False

    for line_no, rec in records:
        rtype = str(rec.get("type", ""))
        step_index = rec.get("step_index")
        ts = rec.get("timestamp") if isinstance(rec.get("timestamp"), str) else None
        ts_dt = parse_iso_utc_strict(ts)
        in_win = _in_half_open_window(ts_dt, win_start_dt, win_end_dt) if windowed else True
        if windowed and in_win is False:
            saw_out_of_window = True
        trunc_fields = rec.get("truncated_fields")
        ev_truncated = isinstance(trunc_fields, list) and len(trunc_fields) > 0
        if ev_truncated and (in_win is True):
            truncated_records += 1

        if rtype == "init":
            cwd = str(rec.get("cwd")) if rec.get("cwd") else None
            model_name = str(rec.get("model")) if rec.get("model") else None
            seq += 1
            events.append(_make_event(seq, source_label=source_label, line_number=line_no, step_index=step_index, ts=ts, event_type="session_start"))
            continue

        if rtype == "result":
            if windowed:
                if in_win is None and isinstance(rec.get("usage"), dict):
                    untimestamped_usage = True
                elif in_win is True and isinstance(rec.get("usage"), dict):
                    if win_start_dt is not None or saw_out_of_window:
                        window_unattributed_usage = True
                    else:
                        _accumulate_token_usage(usage_acc, rec.get("usage"), is_checkpoint=False, count_turn=True)
            else:
                _accumulate_token_usage(usage_acc, rec.get("usage"), is_checkpoint=False, count_turn=True)
            seq, terminal_status = _append_stream_result_events(
                events, seq, source_label=source_label, line_no=line_no, step_index=step_index, ts=ts, rec=rec
            )
            continue

        raw_name = rec.get("tool_name") if isinstance(rec.get("tool_name"), str) else None
        if not raw_name:
            continue
        seq += 1
        err_msg = str(rec.get("error") or "")
        ev, found_ver = _build_tool_event(
            seq,
            source_label=source_label,
            line_number=line_no,
            step_index=step_index,
            ts=ts,
            raw_name=raw_name,
            raw_args=rec.get("parameters"),
            call_id=str(rec.get("call_id") or f"line-{line_no}"),
            content=str(rec.get("output_preview") or rec.get("content") or ""),
            error_text=err_msg,
            exit_code=rec.get("exit_code") if isinstance(rec.get("exit_code"), int) else None,
            raw_failed=(str(rec.get("state", "")).upper() in {"ERROR", "FAILED"} or bool(err_msg)),
            ev_truncated=ev_truncated,
        )
        if found_ver:
            gov_version = found_ver
        events.append(ev)

    tok_usage = _finalize_token_usage(usage_acc, accounting="terminal_result_summary")
    if windowed and window_unattributed_usage:
        tok_usage["status"] = "partial"
        tok_usage["reason"] = "WINDOW_USAGE_UNATTRIBUTED"
        tok_usage["accounting"] = "session_summary_unattributed_under_window"
        tok_usage["input_tokens"] = None
        tok_usage["output_tokens"] = None
        tok_usage["cache_read_tokens"] = None
        tok_usage["warnings"] = ["Stream terminal_result_summary covers whole session and cannot be attributed to a partial window."]
    elif windowed and untimestamped_usage:
        tok_usage["status"] = "partial"
        tok_usage["reason"] = "WINDOW_TIMESTAMPS_UNAVAILABLE"
        tok_usage["warnings"] = ["Stream result usage lacked timestamps under window filtering."]
    session = {
        "session_id": source_label,
        "harness": "antigravity",
        "cwd": cwd,
        "terminal_status": terminal_status,
        "model": model_name,
        "governance_version": gov_version,
        "has_truncated_output": truncated_records > 0 or any(e["truncated"] for e in events),
        "token_usage": tok_usage,
    }
    return session, events, truncated_records


def _unwrap_shell_command(command: Any) -> str:
    if isinstance(command, list):
        parts = [str(item) for item in command]
        if len(parts) >= 3 and parts[-2] in {"-c", "-lc"}:
            return parts[-1]
        return " ".join(parts)
    if not isinstance(command, str):
        return ""
    stripped = command.strip()
    try:
        tokens = shlex.split(stripped)
    except ValueError:
        return stripped
    if len(tokens) >= 3 and tokens[-2] in {"-c", "-lc"} and os.path.basename(tokens[0]) in {"zsh", "bash", "sh"}:
        return tokens[-1]
    return stripped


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


def _extract_apply_patch_paths(patch_text: str, cwd: str | None) -> list[tuple[str, str]]:
    changes: list[tuple[str, str]] = []
    for line in patch_text.splitlines():
        if line.startswith("*** Add File: "):
            norm = _normalize_codex_path(line[len("*** Add File: "):].strip(), cwd)
            if norm:
                changes.append(("write_file", norm))
        elif line.startswith("*** Update File: "):
            norm = _normalize_codex_path(line[len("*** Update File: "):].strip(), cwd)
            if norm:
                changes.append(("edit_file", norm))
        elif line.startswith("*** Delete File: "):
            norm = _normalize_codex_path(line[len("*** Delete File: "):].strip(), cwd)
            if norm:
                changes.append(("edit_file", norm))
    return changes


def _extract_codex_usage_dict(raw: Any) -> dict[str, int] | None:
    if not isinstance(raw, dict):
        return None
    out: dict[str, int] = {}
    for src_key, dst_key in (
        ("input_tokens", "input_tokens"),
        ("output_tokens", "output_tokens"),
        ("cached_input_tokens", "cache_read_tokens"),
        ("cache_read_tokens", "cache_read_tokens"),
        ("reasoning_output_tokens", "reasoning_output_tokens"),
    ):
        val = raw.get(src_key)
        if isinstance(val, int) and not isinstance(val, bool) and val >= 0:
            out[dst_key] = val
    return out or None


def _finalize_codex_rollout_token_usage(
    usage_records: list[tuple[str | None, dict[str, Any]]],
    token_counts: list[tuple[str | None, dict[str, Any]]],
    turns_total: int,
    *,
    win_start_dt: datetime | None = None,
    win_end_dt: datetime | None = None,
    forked_from_id: str | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[str] | None, list[str]]:
    windowed = win_start_dt is not None or win_end_dt is not None
    acc = _init_token_usage_acc()
    acc["reasoning_output_tokens"] = 0
    acc["turns_total"] = turns_total

    if usage_records:
        untimestamped_ur = 0
        in_win_records: list[tuple[str | None, dict[str, Any]]] = []
        for ts_str, pl in usage_records:
            if windowed:
                ts_dt = parse_iso_utc_strict(ts_str)
                chk = _in_half_open_window(ts_dt, win_start_dt, win_end_dt)
                if chk is None:
                    untimestamped_ur += 1
                    continue
                if chk is False:
                    continue
            in_win_records.append((ts_str, pl))

        seen_by_rid: dict[str, dict[str, int] | None] = {}
        intra_conflicted_rids: set[str] = set()
        deduped_items: list[tuple[str | None, str | None, dict[str, int] | None]] = []
        dups_deduped = 0
        conflicts = 0
        missing_usage_fields = 0
        missing_rids = 0
        all_pls: list[dict[str, Any]] = []
        for ts_str, pl in in_win_records:
            all_pls.append(pl)
            u = _extract_codex_usage_dict(pl.get("usage"))
            if u is None:
                missing_usage_fields += 1
            rid_raw = pl.get("response_id")
            rid = rid_raw.strip() if isinstance(rid_raw, str) and rid_raw.strip() else None
            if rid is not None:
                if rid in seen_by_rid:
                    if seen_by_rid[rid] != u:
                        conflicts += 1
                        intra_conflicted_rids.add(rid)
                    else:
                        dups_deduped += 1
                    continue
                seen_by_rid[rid] = u
                deduped_items.append((rid, ts_str, u))
            else:
                missing_rids += 1
                deduped_items.append((None, ts_str, u))

        valid_items = [(rid, ts_str, u) for rid, ts_str, u in deduped_items if u is not None]
        if not valid_items and missing_usage_fields == 0 and conflicts == 0:
            res = _finalize_token_usage(acc, accounting="")
            res["source_record_type"] = "token_usage_record"
            if untimestamped_ur > 0:
                res["status"] = "partial"
                res["reason"] = "UNTIMESTAMPED_USAGE_RECORDS"
                res["warnings"] = [f"{untimestamped_ur} token_usage_record(s) lacked valid UTC timestamps under window filtering."]
            return res, [], None, []

        for _, _, u in valid_items:
            for k in ("input_tokens", "output_tokens", "cache_read_tokens", "reasoning_output_tokens"):
                if k in u:
                    acc[k] += u[k]
                    acc["seen_fields"].add(k)
        acc["turns_with_usage"] = len(valid_items)
        acc["turns_total"] = max(turns_total, len(deduped_items))

        last_thread = _extract_codex_usage_dict(all_pls[-1].get("thread_token_usage")) if all_pls else None
        base_keys = ("input_tokens", "output_tokens", "cache_read_tokens")
        matches_cum = (
            not windowed
            and not forked_from_id
            and last_thread is not None
            and missing_usage_fields == 0
            and conflicts == 0
            and untimestamped_ur == 0
            and bool(valid_items)
            and all(
                acc[k] == last_thread.get(k)
                for k in base_keys
                if (k in acc["seen_fields"] or k in last_thread)
            )
        )
        acct_label = (
            "cumulative_session_total"
            if matches_cum
            else ("windowed_per_call_usage_sum" if windowed else "per_call_usage_sum")
        )
        res = _finalize_token_usage(acc, accounting=acct_label)
        res["source_record_type"] = "token_usage_record"
        res["input_includes_cache"] = True
        res["output_includes_reasoning"] = True
        if "reasoning_output_tokens" in acc["seen_fields"]:
            res["reasoning_output_tokens"] = acc["reasoning_output_tokens"]
        if dups_deduped:
            res["duplicate_responses_deduped"] = dups_deduped
        warnings: list[str] = []
        if conflicts > 0:
            res["status"] = "partial"
            res["reason"] = "CONFLICTING_RESPONSE_ID_PAYLOAD"
            res["accounting"] = "conflicting_response_id_unattributed"
            res["input_tokens"] = None
            res["output_tokens"] = None
            res["cache_read_tokens"] = None
            if "reasoning_output_tokens" in res:
                res["reasoning_output_tokens"] = None
            warnings.append(f"{conflicts} conflicting payload(s) encountered for duplicate response_id.")
        elif missing_usage_fields > 0:
            res["status"] = "partial"
            res["reason"] = "MISSING_PER_CALL_USAGE_FIELD"
            warnings.append(f"{missing_usage_fields} token_usage_record(s) missing per-call usage dict; thread_token_usage not substituted.")
        elif untimestamped_ur > 0:
            res["status"] = "partial"
            res["reason"] = "UNTIMESTAMPED_USAGE_RECORDS"
            warnings.append(f"{untimestamped_ur} token_usage_record(s) lacked valid UTC timestamps under window filtering.")
        if missing_rids > 0:
            warnings.append(f"{missing_rids} token_usage_record(s) lacked response_id; cross-trace exact dedup limited.")
        if warnings:
            res["warnings"] = warnings
        resp_index = [
            {"rid": rid, "ts": ts_str, "usage": u}
            for rid, ts_str, u in deduped_items
        ]
        return res, resp_index, None, sorted(intra_conflicted_rids)

    if token_counts:
        parsed_tc: list[tuple[datetime | None, str | None, dict[str, int], dict[str, int] | None]] = []
        untimestamped_tc = 0
        for ts_str, pl in token_counts:
            info = pl.get("info") if isinstance(pl.get("info"), dict) else {}
            tot = _extract_codex_usage_dict(info.get("total_token_usage"))
            if not tot:
                continue
            last_u = _extract_codex_usage_dict(info.get("last_token_usage"))
            ts_dt = parse_iso_utc_strict(ts_str)
            if windowed and ts_dt is None:
                untimestamped_tc += 1
                continue
            parsed_tc.append((ts_dt, ts_str, tot, last_u))

        pre_win: list[tuple[datetime | None, str | None, dict[str, int], dict[str, int] | None]] = []
        in_win: list[tuple[datetime | None, str | None, dict[str, int], dict[str, int] | None]] = []
        for item in parsed_tc:
            if not windowed:
                in_win.append(item)
            else:
                ts_dt = item[0]
                if win_start_dt is not None and ts_dt is not None and ts_dt < win_start_dt:
                    pre_win.append(item)
                elif _in_half_open_window(ts_dt, win_start_dt, win_end_dt) is True:
                    in_win.append(item)

        if not in_win:
            res = _finalize_token_usage(acc, accounting="")
            res["source_record_type"] = "token_count"
            if untimestamped_tc > 0:
                res["status"] = "partial"
                res["reason"] = "UNTIMESTAMPED_USAGE_RECORDS"
                res["warnings"] = [f"{untimestamped_tc} token_count record(s) lacked valid UTC timestamps under window filtering."]
            return res, [], None, []

        tc_span: list[str] | None = None
        valid_ts = [it[1] for it in in_win if it[1]]
        if valid_ts:
            tc_span = [valid_ts[0], valid_ts[0], valid_ts[-1]]

        baseline: dict[str, int] | None = None
        baseline_source: str | None = None
        if pre_win:
            baseline = dict(pre_win[-1][2])
            baseline_source = "pre_window_record"
            if tc_span is not None and pre_win[-1][1]:
                tc_span[0] = pre_win[-1][1]
        else:
            first_tot, first_last = in_win[0][2], in_win[0][3]
            if (
                first_last is not None
                and set(first_tot) <= set(first_last)
                and all(first_tot[k] >= first_last[k] for k in first_tot)
            ):
                baseline = {k: first_tot[k] - first_last[k] for k in first_tot}
                baseline_source = "first_turn_delta" if any(v > 0 for v in baseline.values()) else "zero_start"
            elif windowed or forked_from_id:
                res = _finalize_token_usage(acc, accounting="baseline_missing_unattributed")
                res["status"] = "partial"
                res["source_record_type"] = "token_count"
                res["accounting"] = "baseline_missing_unattributed"
                res["reason"] = "MISSING_WINDOW_OR_FORK_BASELINE"
                res["warnings"] = ["Windowed/forked token_count slice lacks pre-window snapshot or initial last_token_usage baseline."]
                return res, [], tc_span, []

        if baseline is None:
            # Standalone non-windowed, non-forked trace without last_token_usage -> check monotonic cumulative
            prev_snap: dict[str, int] | None = None
            last_total: dict[str, int] | None = None
            unique_steps = 0
            for _, _, tot, last_u in in_win:
                if prev_snap is not None:
                    if tot == prev_snap:
                        continue
                    if any(tot.get(k, 0) < prev_snap.get(k, 0) for k in (set(tot) | set(prev_snap))):
                        res = _finalize_token_usage(acc, accounting="partial_before_unverified_reset")
                        res["status"] = "partial"
                        res["source_record_type"] = "token_count"
                        res["accounting"] = "partial_before_unverified_reset"
                        res["reason"] = "UNVERIFIED_COUNTER_REGRESSION"
                        res["warnings"] = ["Counter decreased in token_count stream without provable baseline reset."]
                        return res, [], tc_span, []
                unique_steps += 1
                prev_snap = tot
                last_total = tot
            if last_total and unique_steps > 0:
                acc["turns_with_usage"] = unique_steps
                acc["turns_total"] = max(turns_total, unique_steps)
                for key, val in last_total.items():
                    if key in acc or key in {"input_tokens", "output_tokens", "cache_read_tokens"}:
                        acc[key] = val
                        acc["seen_fields"].add(key)
                res = _finalize_token_usage(acc, accounting="cumulative_session_total")
                res["source_record_type"] = "token_count"
                res["input_includes_cache"] = True
                res["output_includes_reasoning"] = True
                if "reasoning_output_tokens" in acc["seen_fields"]:
                    res["reasoning_output_tokens"] = acc["reasoning_output_tokens"]
                if untimestamped_tc > 0:
                    res["status"] = "partial"
                    res["reason"] = "UNTIMESTAMPED_USAGE_RECORDS"
                return res, [], tc_span, []

        assert baseline is not None
        prev = dict(baseline)
        unique_steps = 0
        resets_detected = 0
        unverified_reset = False
        incomplete_baseline = False
        first_seen_in_win = False
        for _, _, tot, last_u in in_win:
            if (first_seen_in_win or baseline_source == "pre_window_record") and tot == prev:
                continue
            first_seen_in_win = True
            if all(tot.get(k, 0) >= prev.get(k, 0) for k in (set(tot) | set(prev))):
                missing_base_keys = [
                    k for k in tot
                    if k not in prev
                    and (baseline_source == "pre_window_record" or any(val > 0 for val in prev.values()))
                    and not (last_u is not None and k in last_u and tot[k] == last_u[k])
                ]
                if missing_base_keys:
                    incomplete_baseline = True
                    break
                for k, v in tot.items():
                    dv = v - prev.get(k, 0)
                    if k in acc:
                        acc[k] += dv
                        acc["seen_fields"].add(k)
                unique_steps += 1
                prev = dict(tot)
            else:
                if (
                    last_u is not None
                    and set(prev) <= set(tot)
                    and set(tot) == set(last_u)
                    and all(tot[k] == last_u[k] for k in tot)
                ):
                    for k, v in last_u.items():
                        if k in acc:
                            acc[k] += v
                            acc["seen_fields"].add(k)
                    unique_steps += 1
                    resets_detected += 1
                    prev = dict(tot)
                else:
                    unverified_reset = True
                    break

        acc["turns_with_usage"] = unique_steps
        acc["turns_total"] = max(turns_total, unique_steps)
        is_pure_cum = (
            not windowed
            and not forked_from_id
            and baseline_source == "zero_start"
            and resets_detected == 0
            and not unverified_reset
            and not incomplete_baseline
            and untimestamped_tc == 0
        )
        acct_label = (
            "partial_incomplete_baseline"
            if incomplete_baseline
            else (
                "partial_before_unverified_reset"
                if unverified_reset
                else ("cumulative_session_total" if is_pure_cum else ("windowed_token_count_delta" if windowed else "token_count_delta"))
            )
        )
        res = _finalize_token_usage(acc, accounting=acct_label)
        res["source_record_type"] = "token_count"
        res["input_includes_cache"] = True
        res["output_includes_reasoning"] = True
        if "reasoning_output_tokens" in acc["seen_fields"]:
            res["reasoning_output_tokens"] = acc["reasoning_output_tokens"]
        if resets_detected:
            res["counter_resets_detected"] = resets_detected
        if incomplete_baseline:
            res["status"] = "partial"
            res["reason"] = "INCOMPLETE_WINDOW_BASELINE"
            res["warnings"] = ["Pre-window/prior cumulative snapshot lacked newly appearing counter fields; partial delta reported without guessing missing baselines."]
        elif unverified_reset:
            res["status"] = "partial"
            res["reason"] = "UNVERIFIED_COUNTER_REGRESSION"
            res["warnings"] = ["token_count decreased without verifiable zero-reset last_token_usage; partial pre-reset delta reported."]
        elif untimestamped_tc > 0:
            res["status"] = "partial"
            res["reason"] = "UNTIMESTAMPED_USAGE_RECORDS"
            res["warnings"] = [f"{untimestamped_tc} token_count record(s) lacked valid UTC timestamps under window filtering."]
        return res, [], tc_span, []

    res = _finalize_token_usage(acc, accounting="cumulative_session_total")
    return res, [], None, []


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
    cmd_str = _unwrap_shell_command(raw_command)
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
    seq += 1
    cmd_ev: dict[str, Any] = _make_event(
        seq,
        source_label=source_label,
        session_id=session_id,
        harness="codex",
        line_number=line_no,
        step_index=None,
        ts=ts,
        event_type="governance_cli" if is_agc else "tool_call",
        truncated=ev_truncated or agc_trunc,
        tool_name="run_command",
        raw_tool_name=raw_tool_name,
        call_id=call_id,
        command=cmd_str or None,
        exit_code=exit_code,
        is_error=is_err,
        error_class=err_cls,
        agc_payload=agc_payload,
        agc_payload_truncated=agc_trunc,
        result_observed=result_observed,
        command_output_preview=_truncate_preview(output_text),
    )
    if cmd_cwd:
        cmd_ev["cwd"] = cmd_cwd
    events.append(cmd_ev)

    read_targets = _collect_codex_command_reads(parsed_cmd, cmd_str, cmd_cwd)

    gov_ver: str | None = None
    for idx, (rpath, rsrc) in enumerate(read_targets, 1):
        unverified_shell = rsrc == "shell_read_unverified"
        found = _maybe_extract_governance_version(rpath, output_text) if (not is_err and not unverified_shell) else None
        if found:
            gov_ver = found
        seq += 1
        events.append(_make_event(
            seq,
            source_label=source_label,
            session_id=session_id,
            harness="codex",
            line_number=line_no,
            step_index=None,
            ts=ts,
            event_type="tool_call",
            truncated=ev_truncated or unverified_shell,
            tool_name="read_file",
            raw_tool_name=rsrc,
            call_id=f"{call_id}:read:{idx}",
            target_path=rpath,
            is_error=is_err,
            error_class=err_cls,
            result_observed=False if unverified_shell else result_observed,
        ))
    return seq, gov_ver


def _emit_codex_file_change_events(
    events: list[dict[str, Any]],
    seq: int,
    *,
    source_label: str,
    session_id: str,
    line_no: int,
    ts: str | None,
    call_id: str,
    changes: Any,
    cwd: str | None,
    raw_failed: bool,
    result_observed: bool = True,
) -> int:
    entries: list[tuple[str, str]] = []
    if isinstance(changes, dict):
        for path_key, meta in changes.items():
            kind = str((meta or {}).get("type", "update")).lower() if isinstance(meta, dict) else "update"
            tool = "write_file" if kind in {"add", "create"} else "edit_file"
            norm = _normalize_codex_path(str(path_key), cwd)
            if norm:
                entries.append((tool, norm))
    elif isinstance(changes, list):
        for entry in changes:
            if not isinstance(entry, dict) or not entry.get("path"):
                continue
            kind = str(entry.get("kind") or entry.get("type") or "update").lower()
            tool = "write_file" if kind in {"add", "create"} else "edit_file"
            norm = _normalize_codex_path(str(entry["path"]), cwd)
            if norm:
                entries.append((tool, norm))

    err_cls = "command_failed" if raw_failed else "none"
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
            event_type="tool_call",
            tool_name=tool,
            raw_tool_name="file_change",
            call_id=f"{call_id}:fc:{idx}",
            target_path=target,
            is_error=raw_failed,
            error_class=err_cls,
            result_observed=result_observed,
        ))
    return seq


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
) -> tuple[int, str | None]:
    itype = str(item.get("type", ""))
    gov_ver: str | None = None
    if itype == "UserMessage":
        text = _extract_codex_message_text(item)
        if text:
            seq += 1
            events.append(_make_event(seq, source_label=source_label, session_id=session_id, harness="codex", line_number=line_no, step_index=None, ts=ts, event_type="user_input", text_preview=_truncate_preview(text)))
    elif itype == "AgentMessage":
        text = _extract_codex_message_text(item)
        if text:
            seq += 1
            events.append(_make_event(seq, source_label=source_label, session_id=session_id, harness="codex", line_number=line_no, step_index=None, ts=ts, event_type="assistant_message", text_preview=_truncate_preview(text)))
    elif itype == "CommandExecution":
        status_str = str(item.get("status", "")).lower()
        ec = item.get("exit_code") if isinstance(item.get("exit_code"), int) else None
        seq, gov_ver = _emit_codex_command_events(
            events,
            seq,
            source_label=source_label,
            session_id=session_id,
            line_no=line_no,
            ts=ts,
            call_id=str(item.get("id") or f"line-{line_no}"),
            raw_tool_name="CommandExecution",
            raw_command=item.get("command"),
            cmd_cwd=str(item.get("cwd") or cwd or "") or None,
            parsed_cmd=item.get("parsed_cmd"),
            output_text=str(item.get("aggregated_output") or ""),
            exit_code=ec,
            raw_failed=(status_str == "failed"),
            result_observed=True,
            ev_truncated=False,
        )
    elif itype == "FileChange":
        seq = _emit_codex_file_change_events(
            events,
            seq,
            source_label=source_label,
            session_id=session_id,
            line_no=line_no,
            ts=ts,
            call_id=str(item.get("id") or f"line-{line_no}"),
            changes=item.get("changes"),
            cwd=cwd,
            raw_failed=(str(item.get("status", "")).lower() == "failed"),
        )
    elif itype == "ContextCompaction":
        seq += 1
        events.append(_make_event(seq, source_label=source_label, session_id=session_id, harness="codex", line_number=line_no, step_index=None, ts=ts, event_type="system_note", raw_tool_name="CHECKPOINT", text_preview="CHECKPOINT"))
    elif itype == "SubAgentActivity":
        sub_key = str(item.get("agent_thread_id") or item.get("id") or f"line-{line_no}")
        if sub_key not in seen_subagents:
            seen_subagents.add(sub_key)
            call_id = str(item.get("id") or sub_key)
            prov = {"actor_kind": "subagent", "parent_call_id": call_id}
            if item.get("agent_thread_id"):
                prov["agent_thread_id"] = str(item["agent_thread_id"])
            seq += 1
            events.append(_make_event(seq, source_label=source_label, session_id=session_id, harness="codex", line_number=line_no, step_index=None, ts=ts, event_type="tool_call", tool_name="subagent", raw_tool_name="SubAgentActivity", call_id=call_id, actor_provenance=prov))
    return seq, gov_ver


def _flush_rollout_call(
    events: list[dict[str, Any]],
    seq: int,
    *,
    call: dict[str, Any],
    output_text: str,
    result_observed: bool,
    source_label: str,
    session_id: str,
    cwd: str | None,
) -> tuple[int, str | None]:
    name = call["name"]
    line_no = call["line_no"]
    ts = call["ts"]
    call_id = call["call_id"]
    args = call["args"]
    ev_truncated = not result_observed
    if name in {"exec_command", "shell_command", "shell"}:
        ec = _parse_exit_code_from_output(output_text) if result_observed else None
        raw_cmd = args.get("cmd") or args.get("command") or ""
        return _emit_codex_command_events(
            events,
            seq,
            source_label=source_label,
            session_id=session_id,
            line_no=line_no,
            ts=ts,
            call_id=call_id,
            raw_tool_name=name,
            raw_command=raw_cmd,
            cmd_cwd=str(args.get("workdir") or cwd or "") or None,
            parsed_cmd=None,
            output_text=output_text,
            exit_code=ec,
            raw_failed=(ec is not None and ec != 0),
            result_observed=result_observed,
            ev_truncated=ev_truncated,
        )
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
        for tool, target in _extract_apply_patch_paths(patch_text, cwd):
            seq += 1
            events.append(_make_event(
                seq,
                source_label=source_label,
                session_id=session_id,
                harness="codex",
                line_number=line_no,
                step_index=None,
                ts=ts,
                event_type="tool_call",
                truncated=ev_truncated,
                result_observed=result_observed,
                tool_name=tool,
                raw_tool_name="apply_patch",
                call_id=call_id,
                target_path=target,
                is_error=raw_failed,
                error_class="command_failed" if raw_failed else "none",
            ))
        return seq, None
    if name in {"spawn_agent", "update_plan"}:
        tool = "subagent" if name == "spawn_agent" else "plan_control"
        seq += 1
        events.append(_make_event(
            seq,
            source_label=source_label,
            session_id=session_id,
            harness="codex",
            line_number=line_no,
            step_index=None,
            ts=ts,
            event_type="tool_call",
            truncated=ev_truncated,
            result_observed=result_observed,
            tool_name=tool,
            raw_tool_name=name,
            call_id=call_id,
            actor_provenance=_actor_provenance(tool, call_id),
        ))
    return seq, None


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
) -> tuple[int, str | None]:
    sub = str(pl.get("type", ""))
    if sub == "compaction":
        seq += 1
        events.append(_make_event(seq, source_label=source_label, session_id=session_id, harness="codex", line_number=line_no, step_index=None, ts=ts, event_type="system_note", raw_tool_name="CHECKPOINT", text_preview="CHECKPOINT"))
        return seq, None
    if sub in {"function_call", "custom_tool_call"}:
        name = str(pl.get("name", ""))
        skip_cmd = "CommandExecution" in item_types and name in {"exec", "exec_command", "shell_command", "shell"}
        if skip_cmd or ("FileChange" in item_types and name == "apply_patch") or ("SubAgentActivity" in item_types and name == "spawn_agent"):
            return seq, None
        cid = str(pl.get("call_id") or f"line-{line_no}")
        parsed_args = _normalize_tool_args(_parse_json_object_or_raw(pl.get("arguments")))
        pending_calls[cid] = {
            "name": name,
            "call_id": cid,
            "args": parsed_args,
            "raw_input": pl.get("input"),
            "line_no": line_no,
            "ts": ts,
        }
        return seq, None
    if sub in {"function_call_output", "custom_tool_call_output"}:
        call = pending_calls.pop(str(pl.get("call_id") or ""), None)
        if call is not None:
            return _flush_rollout_call(
                events,
                seq,
                call=call,
                output_text=str(pl.get("output") or ""),
                result_observed=True,
                source_label=source_label,
                session_id=session_id,
                cwd=cwd,
            )
    return seq, None


def _nonempty_str(mapping: dict[str, Any], key: str) -> str | None:
    val = mapping.get(key)
    if isinstance(val, str):
        stripped = val.strip()
        if stripped:
            return stripped
    return None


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
    token_counts: list[tuple[str | None, dict[str, Any]]],
) -> tuple[int, str | None, int, str | None]:
    sub = str(pl.get("type", ""))
    if sub == "token_count":
        token_counts.append((ts, pl))
    elif sub == "item_completed" and isinstance(pl.get("item"), dict):
        seq, found_ver = _handle_rollout_item_completed(
            events, seq, item=pl["item"], source_label=source_label, session_id=session_id,
            line_no=line_no, ts=ts, cwd=cwd, seen_subagents=seen_subagents,
        )
        return seq, found_ver, 0, None
    turn_state = {"task_started": "started", "task_complete": "completed", "turn_aborted": "aborted"}.get(sub)
    return seq, None, int(sub == "task_started"), turn_state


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


def _parse_codex_rollout(
    records: list[tuple[int, dict[str, Any]]],
    source_label: str,
    *,
    win_start_dt: datetime | None = None,
    win_end_dt: datetime | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], int]:
    events: list[dict[str, Any]] = []
    seq = 0
    session_id = source_label
    forked_from_id: str | None = None
    cwd: str | None = None
    model_name: str | None = None
    gov_version = "unknown"
    usage_records: list[tuple[str | None, dict[str, Any]]] = []
    token_counts: list[tuple[str | None, dict[str, Any]]] = []
    seen_subagents: set[str] = set()
    pending_calls: dict[str, dict[str, Any]] = {}
    turns_started = 0
    last_turn_state: str | None = None
    aborted_turns_count = 0
    session_role_hint: str | None = None
    item_types = _scan_rollout_item_types(records)

    for line_no, rec in records:
        rtype = str(rec.get("type", ""))
        ts = _nonempty_str(rec, "timestamp")
        pl = rec.get("payload")
        if not isinstance(pl, dict):
            continue
        if rtype == "session_meta":
            session_id = _nonempty_str(pl, "id") or session_id
            forked_from_id = _nonempty_str(pl, "forked_from_id") or forked_from_id
            cwd = _nonempty_str(pl, "cwd") or cwd
            session_role_hint = _extract_codex_role_hint(pl) or session_role_hint
        elif rtype == "compacted":
            seq += 1
            events.append(_make_event(seq, source_label=source_label, session_id=session_id, harness="codex", line_number=line_no, step_index=None, ts=ts, event_type="system_note", raw_tool_name="CHECKPOINT", text_preview="CHECKPOINT"))
        elif rtype == "turn_context":
            model_name = _nonempty_str(pl, "model") or model_name
            cwd = cwd or _nonempty_str(pl, "cwd")
        elif rtype == "token_usage_record":
            usage_records.append((ts, pl))
        elif rtype == "event_msg":
            seq, found_ver, dt, turn_state = _handle_rollout_event_msg(
                events, seq, pl=pl, line_no=line_no, ts=ts, source_label=source_label,
                session_id=session_id, cwd=cwd, seen_subagents=seen_subagents, token_counts=token_counts,
            )
            turns_started += dt
            if turn_state is not None:
                last_turn_state = turn_state
                if turn_state == "aborted":
                    aborted_turns_count += 1
            gov_version = found_ver or gov_version
        elif rtype == "response_item":
            seq, found_ver = _handle_rollout_response_item(
                events, seq, pl=pl, line_no=line_no, ts=ts, source_label=source_label,
                session_id=session_id, cwd=cwd, item_types=item_types, pending_calls=pending_calls,
            )
            gov_version = found_ver or gov_version

    has_unpaired = len(pending_calls) > 0
    for call in pending_calls.values():
        seq, _ = _flush_rollout_call(
            events, seq, call=call, output_text="", result_observed=False,
            source_label=source_label, session_id=session_id, cwd=cwd,
        )

    terminal_status = _rollout_terminal_status(
        has_unpaired=has_unpaired,
        last_turn_state=last_turn_state,
        turns_started=turns_started,
    )
    tok_usage, resp_index, tc_span, intra_conflicted_rids = _finalize_codex_rollout_token_usage(
        usage_records,
        token_counts,
        turns_started,
        win_start_dt=win_start_dt,
        win_end_dt=win_end_dt,
        forked_from_id=forked_from_id,
    )
    session: dict[str, Any] = {
        "session_id": session_id,
        "harness": "codex",
        "cwd": cwd,
        "terminal_status": terminal_status,
        "aborted_turns_count": aborted_turns_count,
        "model": model_name,
        "governance_version": gov_version,
        "has_truncated_output": any(e["truncated"] for e in events),
        "token_usage": tok_usage,
    }
    if forked_from_id is not None:
        session["forked_from_id"] = forked_from_id
    if resp_index:
        session["_codex_response_records"] = resp_index
    if intra_conflicted_rids:
        session["_codex_conflicted_rids"] = intra_conflicted_rids
    if tc_span is not None:
        session["_codex_token_count_span"] = list(tc_span)
    if session_role_hint is not None:
        session["session_role_hint"] = session_role_hint
    return session, events, 0


def _handle_exec_item_completed(
    events: list[dict[str, Any]],
    seq: int,
    *,
    item: dict[str, Any],
    source_label: str,
    session_id: str,
    line_no: int,
    ts: str | None,
) -> tuple[int, str | None]:
    itype = str(item.get("type", ""))
    cid = str(item.get("id") or f"line-{line_no}")
    if itype == "command_execution":
        ec = item.get("exit_code") if isinstance(item.get("exit_code"), int) else None
        return _emit_codex_command_events(
            events, seq, source_label=source_label, session_id=session_id, line_no=line_no, ts=ts,
            call_id=cid, raw_tool_name="command_execution", raw_command=item.get("command"), cmd_cwd=None,
            parsed_cmd=item.get("parsed_cmd"), output_text=str(item.get("aggregated_output") or ""),
            exit_code=ec, raw_failed=(str(item.get("status", "")).lower() == "failed"), result_observed=True, ev_truncated=False,
        )
    if itype == "file_change":
        seq = _emit_codex_file_change_events(
            events, seq, source_label=source_label, session_id=session_id, line_no=line_no, ts=ts,
            call_id=cid, changes=item.get("changes"), cwd=None, raw_failed=(str(item.get("status", "")).lower() == "failed"),
        )
    elif itype == "agent_message":
        text = _extract_codex_message_text(item)
        if text:
            seq += 1
            events.append(_make_event(seq, source_label=source_label, session_id=session_id, harness="codex", line_number=line_no, step_index=None, ts=ts, event_type="assistant_message", text_preview=_truncate_preview(text)))
    elif itype == "collab_tool_call":
        seq += 1
        events.append(_make_event(seq, source_label=source_label, session_id=session_id, harness="codex", line_number=line_no, step_index=None, ts=ts, event_type="tool_call", tool_name="subagent", raw_tool_name="collab_tool_call", call_id=cid, actor_provenance=_actor_provenance("subagent", cid)))
    elif itype == "error":
        msg = str(item.get("message") or item.get("text") or "item error")
        is_err, err_cls = _classify_error(is_error=True, exit_code=None, content=msg, agc_payload=None)
        seq += 1
        events.append(_make_event(seq, source_label=source_label, session_id=session_id, harness="codex", line_number=line_no, step_index=None, ts=ts, event_type="system_note", is_error=is_err, error_class=err_cls, text_preview=_truncate_preview(msg)))
    return seq, None


def _exec_terminal_status(last_turn_state: str | None, saw_failed: bool, turns_started: int) -> str:
    if last_turn_state == "failed" or (saw_failed and last_turn_state != "started"):
        return "failed"
    if last_turn_state == "started":
        return "incomplete"
    if last_turn_state == "completed":
        return "completed"
    return "incomplete" if turns_started > 0 else "unknown"


def _parse_codex_exec_json(
    records: list[tuple[int, dict[str, Any]]],
    source_label: str,
    *,
    win_start_dt: datetime | None = None,
    win_end_dt: datetime | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], int]:
    events: list[dict[str, Any]] = []
    seq = 0
    session_id = source_label
    gov_version = "unknown"
    usage_acc = _init_token_usage_acc()
    turns_started = 0
    last_turn_state: str | None = None
    saw_failed = False
    windowed = win_start_dt is not None or win_end_dt is not None
    untimestamped_usage = False

    for line_no, rec in records:
        rtype = str(rec.get("type", ""))
        ts = rec.get("timestamp") if isinstance(rec.get("timestamp"), str) else None
        ts_dt = parse_iso_utc_strict(ts)
        in_win = _in_half_open_window(ts_dt, win_start_dt, win_end_dt) if windowed else True
        if rtype == "thread.started":
            session_id = rec["thread_id"].strip() if isinstance(rec.get("thread_id"), str) and rec["thread_id"].strip() else session_id
            seq += 1
            events.append(_make_event(seq, source_label=source_label, session_id=session_id, harness="codex", line_number=line_no, step_index=None, ts=ts, event_type="session_start"))
        elif rtype == "turn.started":
            turns_started += 1
            last_turn_state = "started"
        elif rtype == "turn.completed":
            last_turn_state = "completed"
            if windowed:
                if in_win is None:
                    untimestamped_usage = True
                elif in_win is True:
                    _accumulate_token_usage(usage_acc, _extract_codex_usage_dict(rec.get("usage")), is_checkpoint=False, count_turn=True)
            else:
                _accumulate_token_usage(usage_acc, _extract_codex_usage_dict(rec.get("usage")), is_checkpoint=False, count_turn=True)
        elif rtype in {"turn.failed", "error"}:
            saw_failed = True
            last_turn_state = "failed"
            err_obj = rec.get("error") if isinstance(rec.get("error"), dict) else {}
            err_msg = str(err_obj.get("message") or rec.get("message") or "turn failed")
            is_err, err_cls = _classify_error(is_error=True, exit_code=None, content=err_msg, agc_payload=None)
            seq += 1
            events.append(_make_event(seq, source_label=source_label, session_id=session_id, harness="codex", line_number=line_no, step_index=None, ts=ts, event_type="system_note", is_error=is_err, error_class=err_cls, text_preview=_truncate_preview(err_msg)))
        elif rtype == "item.completed" and isinstance(rec.get("item"), dict):
            seq, found_ver = _handle_exec_item_completed(
                events, seq, item=rec["item"], source_label=source_label, session_id=session_id, line_no=line_no, ts=ts,
            )
            gov_version = found_ver or gov_version

    usage_acc["turns_total"] = max(int(usage_acc["turns_total"]), turns_started)
    terminal_status = _exec_terminal_status(last_turn_state, saw_failed, turns_started)
    tok_usage = _finalize_token_usage(usage_acc, accounting="sum_of_per_turn_usage")
    if windowed and untimestamped_usage:
        tok_usage["status"] = "partial"
        tok_usage["reason"] = "WINDOW_TIMESTAMPS_UNAVAILABLE"
        tok_usage["warnings"] = ["codex_exec_json turns lacked UTC timestamps under window filtering."]
    session = {
        "session_id": session_id,
        "harness": "codex",
        "cwd": None,
        "terminal_status": terminal_status,
        "model": None,
        "governance_version": gov_version,
        "has_truncated_output": any(e["truncated"] for e in events),
        "token_usage": tok_usage,
    }
    return session, events, 0


_FORMAT_PARSERS: dict[str, Callable[..., tuple[dict[str, Any], list[dict[str, Any]], int]]] = {
    "agy_transcript": _parse_agy_transcript,
    "agy_stream_json": _parse_agy_stream_json,
    "codex_rollout": _parse_codex_rollout,
    "codex_exec_json": _parse_codex_exec_json,
}


def load_trace(
    input_path: Path,
    *,
    harness: str | None = None,
    fmt: str = "auto",
    redact_paths: bool = False,
    window_start: str | None = None,
    window_end: str | None = None,
) -> dict[str, Any]:
    """Load an explicitly provided local trace file into normalized agc-trace/v1."""
    win_start_dt, win_end_dt, window_meta = _resolve_window_bounds(window_start, window_end)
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

    active_home = os.environ.get("HOME") or str(Path.home())
    raw_source = str(input_path)
    source_label = _redact_string(raw_source, active_home) if redact_paths else input_path.name
    session, events, truncated_records = _FORMAT_PARSERS[detected_fmt](
        records,
        source_label,
        win_start_dt=win_start_dt,
        win_end_dt=win_end_dt,
    )
    if window_meta is not None:
        filtered_events: list[dict[str, Any]] = []
        untimestamped_excluded = 0
        untimestamped_writes_excluded = 0
        for ev in events:
            chk = _in_half_open_window(parse_iso_utc_strict(ev.get("timestamp_utc")), win_start_dt, win_end_dt)
            if chk is True:
                filtered_events.append(ev)
            elif chk is None:
                untimestamped_excluded += 1
                if ev.get("tool_name") in {"write_file", "edit_file", "create_file", "apply_patch", "run_command"}:
                    untimestamped_writes_excluded += 1
        events = filtered_events
        window_applied = {
            **window_meta,
            "untimestamped_events_excluded": untimestamped_excluded,
            "untimestamped_writes_excluded": untimestamped_writes_excluded,
        }
        session = {
            **session,
            "has_truncated_output": truncated_records > 0 or any(bool(e.get("truncated")) for e in events) or untimestamped_excluded > 0,
            "window_applied": window_applied,
        }
        tok_u = dict(session.get("token_usage") or {})
        if tok_u:
            tok_u["window_applied"] = window_applied
            session["token_usage"] = tok_u

    raw_session_id = str(session.get("session_id") or source_label)
    session = {**session, "raw_session_id": raw_session_id}
    if session.get("session_id") == source_label:
        sid_hash = hashlib.sha256(f"{sha256}:{str(input_path.resolve())}".encode("utf-8")).hexdigest()[:12]
        unique_sid = f"{source_label}#{sid_hash}"
        session = {**session, "session_id": unique_sid}
    eff_session_id = str(session.get("session_id") or source_label)
    sess_cwd = session.get("cwd") if isinstance(session.get("cwd"), str) and str(session.get("cwd")).strip() else None
    events = [
        {
            **ev,
            **({"cwd": sess_cwd} if (not ev.get("cwd") and sess_cwd) else {}),
            **(
                {
                    "session_id": eff_session_id,
                    "evidence_ref": (
                        {**ev["evidence_ref"], "session_id": eff_session_id}
                        if isinstance(ev.get("evidence_ref"), dict)
                        else ev.get("evidence_ref")
                    ),
                }
                if ev.get("session_id") in (None, "", source_label)
                else {}
            ),
        }
        for ev in events
    ]

    payload: dict[str, Any] = {
        "schema": TRACE_SCHEMA,
        "source": {
            "path": source_label if redact_paths else raw_source,
            "format": detected_fmt,
            "sha256": sha256,
            "line_count": line_count,
            "malformed_lines": malformed_lines,
            "truncated_records": truncated_records,
        },
        "session": session,
        "events": events,
    }
    if redact_paths:
        payload = _redact_value(payload, active_home)
    return payload


def strip_internal_trace_fields(trace: dict[str, Any]) -> dict[str, Any]:
    """Return a shallow copy of trace with private `_`-prefixed session metadata removed."""
    sess = trace.get("session")
    if not isinstance(sess, dict) or not any(str(k).startswith("_") for k in sess):
        return trace
    return {
        **trace,
        "session": {k: v for k, v in sess.items() if not str(k).startswith("_")},
    }


def write_trace(trace_payload: dict[str, Any], output_path: Path) -> None:
    """Persist an agc-trace/v1 payload cleanly to a local file."""
    clean_payload = strip_internal_trace_fields(trace_payload)
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(clean_payload, indent=2) + "\n", encoding="utf-8")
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
