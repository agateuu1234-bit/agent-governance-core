"""Offline Trace Adapter normalizing Antigravity native logs into agc-trace/v1.

Only user-specified local input paths are read. Hidden chain-of-thought keys
(`thinking`, `reasoning`, `encrypted_content`) are stripped at ingest and never
emitted into `agc-trace/v1`. Codex formats remain deferred to WP-E2-2.
"""
from __future__ import annotations

import errno
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any, Callable

from .resolver import AgcBlockedError

TRACE_SCHEMA = "agc-trace/v1"
SUPPORTED_TRACE_FORMATS = ("agy_transcript", "agy_stream_json")
DEFERRED_CODEX_FORMATS = frozenset({"codex_rollout", "codex_exec_json"})

_HIDDEN_REASONING_KEYS = frozenset({"thinking", "reasoning", "encrypted_content"})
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
    if "permission denied" in lowered or "sandbox errors" in lowered or "operation not permitted" in lowered:
        return True, "native_permission_or_sandbox"
    if any(tok in lowered for tok in ("quota exceeded", "rate limit", "usage limit", "http 429", "429 too many")):
        return True, "quota_or_rate_limit"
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
        "session_id": source_label,
        "harness": "antigravity",
        "timestamp_utc": ts,
        "event_type": event_type,
        "evidence_ref": {"source_label": source_label, "line_number": line_number, "step_index": step_index},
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
        if rtype in {"session_meta", "turn_context", "world_state", "response_item", "event_msg", "thread.started", "item.completed"}:
            return "codex_rollout" if rtype in {"session_meta", "turn_context", "response_item", "event_msg"} else "codex_exec_json"
    raise AgcBlockedError(
        "UNSUPPORTED_TRACE_FORMAT",
        detail="Unable to detect a supported Antigravity trace format from the input JSONL.",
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
) -> tuple[dict[str, Any], list[dict[str, Any]], int]:
    events: list[dict[str, Any]] = []
    seq = 0
    truncated_records = 0
    model_name: str | None = None
    gov_version = "unknown"
    saw_end_message = False
    usage_acc = _init_token_usage_acc()
    last_planner_unpaired = False

    for idx, (line_no, rec) in enumerate(records):
        rtype = str(rec.get("type", ""))
        step_index = rec.get("step_index")
        ts = rec.get("created_at") if isinstance(rec.get("created_at"), str) else None
        trunc_fields = rec.get("truncated_fields")
        rec_truncated = isinstance(trunc_fields, list) and len(trunc_fields) > 0
        if rec_truncated:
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
            _accumulate_token_usage(usage_acc, rec, is_checkpoint=True, count_turn=False)
            continue

        if rtype != "PLANNER_RESPONSE":
            continue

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

    session = {
        "session_id": source_label,
        "harness": "antigravity",
        "cwd": None,
        "terminal_status": _infer_transcript_terminal_status(records, saw_end_message, last_planner_unpaired),
        "model": model_name,
        "governance_version": gov_version,
        "has_truncated_output": truncated_records > 0 or any(e["truncated"] for e in events),
        "token_usage": _finalize_token_usage(usage_acc, accounting="sum_of_per_turn_usage"),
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
) -> tuple[dict[str, Any], list[dict[str, Any]], int]:
    events: list[dict[str, Any]] = []
    seq = 0
    truncated_records = 0
    cwd: str | None = None
    model_name: str | None = None
    gov_version = "unknown"
    terminal_status = "unknown"
    usage_acc = _init_token_usage_acc()

    for line_no, rec in records:
        rtype = str(rec.get("type", ""))
        step_index = rec.get("step_index")
        ts = rec.get("timestamp") if isinstance(rec.get("timestamp"), str) else None
        trunc_fields = rec.get("truncated_fields")
        ev_truncated = isinstance(trunc_fields, list) and len(trunc_fields) > 0
        if ev_truncated:
            truncated_records += 1

        if rtype == "init":
            cwd = str(rec.get("cwd")) if rec.get("cwd") else None
            model_name = str(rec.get("model")) if rec.get("model") else None
            seq += 1
            events.append(_make_event(seq, source_label=source_label, line_number=line_no, step_index=step_index, ts=ts, event_type="session_start"))
            continue

        if rtype == "result":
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

    session = {
        "session_id": source_label,
        "harness": "antigravity",
        "cwd": cwd,
        "terminal_status": terminal_status,
        "model": model_name,
        "governance_version": gov_version,
        "has_truncated_output": truncated_records > 0 or any(e["truncated"] for e in events),
        "token_usage": _finalize_token_usage(usage_acc, accounting="terminal_result_summary"),
    }
    return session, events, truncated_records


_FORMAT_PARSERS: dict[
    str,
    Callable[[list[tuple[int, dict[str, Any]]], str], tuple[dict[str, Any], list[dict[str, Any]], int]],
] = {
    "agy_transcript": _parse_agy_transcript,
    "agy_stream_json": _parse_agy_stream_json,
}


def load_trace(
    input_path: Path,
    *,
    harness: str | None = None,
    fmt: str = "auto",
    redact_paths: bool = False,
) -> dict[str, Any]:
    """Load an explicitly provided local trace file into normalized agc-trace/v1."""
    if harness and harness.strip().lower() in {"codex"}:
        raise AgcBlockedError(
            "UNSUPPORTED_TRACE_FORMAT",
            detail="Codex trace ingestion is deferred to WP-E2-2; WP-E2-1 supports Antigravity traces only.",
            harness=harness,
        )
    if fmt != "auto" and fmt in DEFERRED_CODEX_FORMATS:
        raise AgcBlockedError(
            "UNSUPPORTED_TRACE_FORMAT",
            detail=f"Trace format '{fmt}' is deferred to WP-E2-2; WP-E2-1 supports Antigravity traces only.",
            format=fmt,
        )
    if fmt != "auto" and fmt not in _FORMAT_PARSERS:
        raise AgcBlockedError(
            "UNSUPPORTED_TRACE_FORMAT",
            detail=f"Unsupported trace format '{fmt}'. Supported in WP-E2-1: {', '.join(SUPPORTED_TRACE_FORMATS)}.",
            format=fmt,
        )

    raw_bytes = _read_trace_bytes(input_path)
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    records, line_count, malformed_lines = _parse_jsonl_records(raw_bytes)
    detected_fmt = _detect_format(records) if fmt == "auto" else fmt

    if detected_fmt in DEFERRED_CODEX_FORMATS:
        raise AgcBlockedError(
            "UNSUPPORTED_TRACE_FORMAT",
            detail=f"Detected Codex trace format '{detected_fmt}', which is deferred to WP-E2-2.",
            format=detected_fmt,
        )
    if detected_fmt not in _FORMAT_PARSERS:
        raise AgcBlockedError(
            "UNSUPPORTED_TRACE_FORMAT",
            detail=f"Unsupported trace format '{detected_fmt}'.",
            format=detected_fmt,
        )

    active_home = os.environ.get("HOME") or str(Path.home())
    raw_source = str(input_path)
    source_label = _redact_string(raw_source, active_home) if redact_paths else input_path.name
    session, events, truncated_records = _FORMAT_PARSERS[detected_fmt](records, source_label)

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
