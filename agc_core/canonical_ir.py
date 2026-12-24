"""Single-authority Canonical Trace/Event IR normalizer and shared IR primitives.

Normalizes all 4 native harness trace dicts and legacy/in-memory trace dicts
into one unified internal representation (`agc-ir/v1`) while rejecting
pre-redacted trace inputs fail-closed (`PRE_REDACTED_INPUT_UNSUPPORTED`).
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
import posixpath
import re
from typing import Any

from .resolver import AgcBlockedError

IR_VERSION = "agc-ir/v1"
TRACE_SCHEMA = "agc-trace/v1"
IDENTITY_QUALITIES = frozenset({"native", "fallback"})
TOKEN_RECORD_KINDS = frozenset({
    "per_call_usage",
    "cumulative_thread",
    "cumulative_token_count",
    "terminal_summary",
})
TURN_LIFECYCLE_KINDS = frozenset({
    "turn_started",
    "turn_completed",
    "turn_aborted",
    "turn_failed",
    "planner_tool_call",
    "tool_result",
    "planner_done",
    "session_init",
    "stream_result",
})
TURN_LEVEL_LIFECYCLE_KINDS = frozenset({
    "turn_started",
    "turn_completed",
    "turn_aborted",
    "turn_failed",
    "planner_tool_call",
    "planner_done",
    "stream_result",
})
RECOGNIZED_USAGE_KEYS = (
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cached_input_tokens",
    "reasoning_output_tokens",
    "total_tokens",
)
_CANONICAL_USAGE_FIELDS = (
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "reasoning_output_tokens",
    "total_tokens",
)
_DIRECT_USAGE_FIELDS = ("input_tokens", "output_tokens", "reasoning_output_tokens", "total_tokens")
_SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_SAFE_CD_PATH_RE = re.compile(r"^[A-Za-z0-9_./:@+-]+$")
_APPROVAL_DENIED_TOKENS = (
    "rejected by user",
    "approval denied",
    "user denied",
    "user rejected",
    "declined by user",
    "command rejected",
    "not approved by user",
)
_PRE_REDACTED_DETAIL = (
    "Pre-redacted agc-trace/v1 inputs are unsupported for analysis; "
    "pass canonical raw inputs and apply --redact-paths on emit."
)


def is_approval_denied_text(lowered: str) -> bool:
    """Return True when tool output/error text indicates interactive user approval denial."""
    return any(tok in lowered for tok in _APPROVAL_DENIED_TOKENS)


def _strip_heredoc_bodies(shell_cmd: str) -> str:
    kept: list[str] = []
    for line in shell_cmd.splitlines():
        kept.append(line)
        masked_line = re.sub(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", '""', line)
        if "<<" in masked_line:
            break
    return "\n".join(kept)


def is_conditional_shell_command(shell_cmd: str) -> bool:
    """Return True when shell_cmd uses conditional/pipeline/subshell/control-flow syntax."""
    cleaned = _strip_heredoc_bodies(shell_cmd)
    masked = re.sub(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", '""', cleaned)
    if "||" in masked or re.search(r"(?<!>)\|", masked) or any(ch in masked for ch in ("(", ")", "{", "}", "`")):
        return True
    if "&&" in masked and (";" in masked or "\n" in masked):
        return True
    return bool(re.search(r"\b(?:if|then|elif|else|fi|case|esac|for|while|until|return|exit)\b", masked))


def normalize_posix_path_preserving_symlinks(joined: str) -> str:
    """Normalize an absolute POSIX path without lexically collapsing symlink/.. traversals."""
    lex = posixpath.normpath(joined)
    if ".." in joined.split("/"):
        try:
            real_joined = posixpath.normpath(os.path.realpath(joined))
            real_lex = posixpath.normpath(os.path.realpath(lex))
            if real_joined != real_lex:
                return real_joined
        except OSError:
            pass
    return lex


def opt_seq(value: Any) -> int | None:
    """Return integer sequence number or None; never coerce None or bool to int."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def strict_resolve_cd_target(tokens: list[str], cur_cwd: str | None) -> tuple[str | None, bool]:
    """Strict positive allowlist for cd: only `cd <plain_safe_path>`, no flags, no `..`, no globs/metachars, no symlinks."""
    if len(tokens) != 2:
        return cur_cwd, True
    raw_target = tokens[1]
    if not raw_target or raw_target.startswith("-") or not _SAFE_CD_PATH_RE.fullmatch(raw_target):
        return cur_cwd, True
    if ".." in raw_target.split("/"):
        return cur_cwd, True
    if raw_target.startswith("/"):
        joined = raw_target
    elif isinstance(cur_cwd, str) and cur_cwd.strip().startswith("/"):
        joined = posixpath.join(cur_cwd.strip(), raw_target)
    else:
        return cur_cwd, True
    if ".." in joined.split("/"):
        return cur_cwd, True
    lex = posixpath.normpath(joined)
    try:
        if posixpath.normpath(os.path.realpath(lex)) != lex:
            return cur_cwd, True
    except OSError:
        return cur_cwd, True
    return lex, False


def scrub_unobserved_result(ev: dict[str, Any]) -> dict[str, Any]:
    """Return a clean copy of ev with all result/output fields scrubbed fail-closed."""
    return {
        **ev,
        "result_observed": False,
        "truncated": True,
        "result_timestamp_utc": None,
        "exit_code": None,
        "is_error": False,
        "error_class": "none",
        "agc_payload": None,
        "agc_payload_truncated": False,
        "command_output_preview": None,
        "observed_governance_version": None,
    }


def event_sort_key(ev: dict[str, Any]) -> tuple[str, int, int, str]:
    """Deterministic event sort key ordering integer seqs ascending before None."""
    seq = opt_seq(ev.get("seq"))
    tie = str(ev.get("event_id") or ev.get("evidence_ref") or "")
    return (str(ev.get("session_id") or ""), 0 if seq is not None else 1, seq or 0, tie)


def is_non_bool_nonneg_int(value: Any) -> bool:
    """Return True strictly for non-bool integers >= 0."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def build_turn_alias_map(
    turn_lifecycle: list[dict[str, Any]],
    token_records: list[dict[str, Any]],
) -> dict[int, str]:
    """Map each unambiguous turn_index -> turn_id observed across lifecycle & token records."""
    idx_to_tids: dict[int, set[str]] = {}
    for item in list(turn_lifecycle) + list(token_records):
        if not isinstance(item, dict):
            continue
        tid = _nonempty_str(item.get("turn_id"))
        tidx = opt_seq(item.get("turn_index"))
        if tid is not None and tidx is not None:
            idx_to_tids.setdefault(tidx, set()).add(tid)
    return {idx: next(iter(tids)) for idx, tids in idx_to_tids.items() if len(tids) == 1}


def canonical_turn_key(item: dict[str, Any], idx_to_tid: dict[int, str]) -> str | None:
    """Resolve one logical turn key, collapsing unambiguous turn_index aliases onto tid:."""
    tid = _nonempty_str(item.get("turn_id"))
    if tid is not None:
        return f"tid:{tid}"
    tidx = opt_seq(item.get("turn_index"))
    if tidx is not None:
        mapped = idx_to_tid.get(tidx)
        return f"tid:{mapped}" if mapped is not None else f"idx:{tidx}"
    return None


def canonicalize_turn_key_str(raw_key: str, idx_to_tid: dict[int, str]) -> str:
    """Canonicalize a stored 'idx:<n>' key string through idx_to_tid when mapped."""
    if raw_key.startswith("idx:"):
        try:
            tidx = int(raw_key[4:])
        except ValueError:
            return raw_key
        mapped = idx_to_tid.get(tidx)
        if mapped is not None:
            return f"tid:{mapped}"
    return raw_key


def _nonempty_str(value: Any) -> str | None:
    if isinstance(value, str):
        stripped = value.strip()
        if stripped:
            return stripped
    return None


def classify_timestamp(raw: Any, *, prior_status: str | None = None) -> tuple[str | None, str]:
    """Validate ISO-8601 tz-aware timestamp and classify as observed|missing|invalid."""
    if raw is None:
        return (None, "invalid") if prior_status == "invalid" else (None, "missing")
    if not isinstance(raw, str):
        return None, "invalid"
    stripped = raw.strip()
    if not stripped:
        return (None, "invalid") if prior_status == "invalid" else (None, "missing")
    parse_str = stripped[:-1] + "+00:00" if stripped.endswith("Z") else stripped
    try:
        dt = datetime.fromisoformat(parse_str)
        if dt.tzinfo is None:
            return None, "invalid"
        dt.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None, "invalid"
    return stripped, "observed"


def _check_redacted_flag(mapping: dict[str, Any], label: str, extra: dict[str, Any]) -> None:
    if "redacted" not in mapping:
        return
    val = mapping["redacted"]
    if not isinstance(val, bool):
        raise AgcBlockedError("CORRUPT_TRACE_INPUT", detail=f"Trace field '{label}' must be a boolean.", **extra)
    if val is True:
        raise AgcBlockedError("PRE_REDACTED_INPUT_UNSUPPORTED", detail=_PRE_REDACTED_DETAIL, **extra)


def check_not_pre_redacted(raw_trace: Any, *, path: str | None = None) -> None:
    """Fail closed if trace input is malformed or explicitly marked redacted=True."""
    extra = {"path": path} if path else {}
    if not isinstance(raw_trace, dict):
        raise AgcBlockedError("CORRUPT_TRACE_INPUT", detail="Trace input must be a JSON object.", **extra)
    _check_redacted_flag(raw_trace, "redacted", extra)
    sess = raw_trace.get("session")
    if isinstance(sess, dict):
        _check_redacted_flag(sess, "session.redacted", extra)


def _validate_cache_read_aliases(raw_usage: dict[str, Any], reasons: set[str]) -> int | None:
    vals: list[int] = []
    had_err = False
    for key in ("cache_read_tokens", "cached_input_tokens"):
        if key not in raw_usage:
            continue
        val = raw_usage[key]
        if val is None:
            reasons.add(f"explicit_null:{key}")
            had_err = True
        elif not is_non_bool_nonneg_int(val):
            reasons.add(f"non_int_or_negative:{key}")
            had_err = True
        else:
            vals.append(val)
    if had_err:
        return None
    if len(vals) == 2 and vals[0] != vals[1]:
        reasons.add("conflicting_cache_read_aliases")
        return None
    return vals[0] if vals else None


def _validate_usage_bounds(counts: dict[str, int | None], reasons: set[str]) -> None:
    cr, inp = counts["cache_read_tokens"], counts["input_tokens"]
    if cr is not None:
        if inp is None:
            reasons.add("cache_read_without_input")
        elif cr > inp:
            reasons.add("cache_read_exceeds_input")
    rs, out = counts["reasoning_output_tokens"], counts["output_tokens"]
    if rs is not None:
        if out is None:
            reasons.add("reasoning_without_output")
        elif rs > out:
            reasons.add("reasoning_exceeds_output")
    if inp is None and out is None and counts["total_tokens"] is None:
        reasons.add("no_valid_token_counts")


def validate_usage_fields(raw_usage: Any) -> tuple[dict[str, int | None], bool, list[str]]:
    """Strictly validate token counts; normalize invalid values to None with stable reasons."""
    counts: dict[str, int | None] = {k: None for k in _CANONICAL_USAGE_FIELDS}
    if not isinstance(raw_usage, dict):
        return counts, False, ["usage_not_a_dict"]
    reasons: set[str] = set()
    for field in _DIRECT_USAGE_FIELDS:
        if field not in raw_usage:
            continue
        val = raw_usage[field]
        if val is None:
            reasons.add(f"explicit_null:{field}")
        elif not is_non_bool_nonneg_int(val):
            reasons.add(f"non_int_or_negative:{field}")
        else:
            counts[field] = val
    counts["cache_read_tokens"] = _validate_cache_read_aliases(raw_usage, reasons)
    _validate_usage_bounds(counts, reasons)
    sorted_reasons = sorted(reasons)
    return counts, (len(sorted_reasons) == 0), sorted_reasons


def build_token_record(
    *,
    record_index: int,
    line_number: int | None,
    seq: int | None,
    session_id: str,
    harness: str,
    record_kind: str,
    source_type: str,
    raw_usage: Any,
    is_checkpoint: bool = False,
    timestamp_utc: Any = None,
    prior_timestamp_status: str | None = None,
    response_id: str | None = None,
    turn_index: int | None = None,
    turn_id: str | None = None,
    inherited_from_session_id: str | None = None,
    covered_turn_keys: list[str] | None = None,
    reset_proven: Any = False,
    prior_invalid_reasons: list[str] | None = None,
) -> dict[str, Any]:
    """Construct one canonical token_records[] entry using strict usage validation."""
    kind = record_kind if record_kind in TOKEN_RECORD_KINDS else "per_call_usage"
    ts_val, ts_status = classify_timestamp(timestamp_utc, prior_status=prior_timestamp_status)
    counts, valid, reasons = validate_usage_fields(raw_usage)
    if prior_invalid_reasons:
        reasons = sorted(set(reasons) | {str(r) for r in prior_invalid_reasons if isinstance(r, str) and r})
        valid = len(reasons) == 0
    rid = _nonempty_str(response_id)
    ctk = [str(k) for k in covered_turn_keys if isinstance(k, str) and k] if isinstance(covered_turn_keys, list) else []
    return {
        "record_index": record_index,
        "line_number": opt_seq(line_number),
        "seq": opt_seq(seq),
        "session_id": session_id,
        "harness": harness,
        "record_kind": kind,
        "source_type": source_type,
        "is_checkpoint": bool(is_checkpoint),
        "timestamp_utc": ts_val,
        "timestamp_status": ts_status,
        "response_id": rid,
        "missing_response_id": rid is None,
        "turn_index": opt_seq(turn_index),
        "turn_id": _nonempty_str(turn_id),
        "inherited_from_session_id": _nonempty_str(inherited_from_session_id),
        "covered_turn_keys": ctk or None,
        "reset_proven": (reset_proven is True),
        **counts,
        "usage_valid": valid,
        "usage_invalid_reasons": reasons,
    }


def build_lifecycle_event(
    *,
    index: int,
    line_number: int | None,
    seq: int | None,
    session_id: str,
    harness: str,
    kind: str,
    timestamp_utc: Any = None,
    prior_timestamp_status: str | None = None,
    turn_index: int | None = None,
    turn_id: str | None = None,
    call_id: str | None = None,
    status: str | None = None,
    reset_proven: Any = False,
) -> dict[str, Any]:
    """Construct one canonical turn_lifecycle[] entry."""
    norm_kind = kind if kind in TURN_LIFECYCLE_KINDS else "tool_result"
    ts_val, ts_status = classify_timestamp(timestamp_utc, prior_status=prior_timestamp_status)
    return {
        "index": index,
        "line_number": opt_seq(line_number),
        "seq": opt_seq(seq),
        "session_id": session_id,
        "harness": harness,
        "kind": norm_kind,
        "timestamp_utc": ts_val,
        "timestamp_status": ts_status,
        "turn_index": opt_seq(turn_index),
        "turn_id": _nonempty_str(turn_id),
        "call_id": _nonempty_str(call_id),
        "status": _nonempty_str(status),
        "reset_proven": (reset_proven is True),
    }


def _compute_fallback_sha256(
    source: dict[str, Any],
    session: dict[str, Any],
    events: list[Any],
    token_records: Any = None,
    turn_lifecycle: Any = None,
) -> str:
    raw_sha = source.get("sha256")
    if isinstance(raw_sha, str) and _SHA256_HEX_RE.match(raw_sha.strip()):
        return raw_sha.strip().lower()
    clean_sess = {k: v for k, v in session.items() if k not in {"path", "cwd"}}
    payload: dict[str, Any] = {"session": clean_sess, "events": events}
    if token_records is not None:
        payload["token_records"] = token_records
    if turn_lifecycle is not None:
        payload["turn_lifecycle"] = turn_lifecycle
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=True, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _resolve_identity(
    source: dict[str, Any],
    session: dict[str, Any],
    events: list[Any],
    token_records: Any = None,
    turn_lifecycle: Any = None,
) -> tuple[str, str]:
    raw_sid = _nonempty_str(session.get("raw_session_id"))
    if raw_sid and session.get("identity_quality") in IDENTITY_QUALITIES:
        return raw_sid, str(session["identity_quality"])
    sess_sid = _nonempty_str(session.get("session_id"))
    if sess_sid and sess_sid != "unknown":
        return sess_sid, ("fallback" if sess_sid.startswith("unattributed:") else "native")
    sha = _compute_fallback_sha256(source, session, events, token_records, turn_lifecycle)
    return f"unattributed:{sha[:16]}", "fallback"


def _normalize_event(ev: dict[str, Any], eff_sid: str, harness: str) -> dict[str, Any]:
    out = dict(ev)
    out["seq"] = opt_seq(ev.get("seq"))
    out["session_id"] = eff_sid
    out["harness"] = _nonempty_str(ev.get("harness")) or harness
    out["timestamp_utc"], out["timestamp_status"] = classify_timestamp(
        ev.get("timestamp_utc"), prior_status=ev.get("timestamp_status")
    )
    out["result_timestamp_utc"], _ = classify_timestamp(ev.get("result_timestamp_utc"))
    raw_cwd = ev.get("cwd")
    out["cwd"] = None if bool(ev.get("cwd_invalid")) else _nonempty_str(raw_cwd)
    if raw_cwd is not None and out["cwd"] is None:
        out["cwd_invalid"] = True
    raw_argv = ev.get("direct_argv")
    out["direct_argv"] = [str(x) for x in raw_argv] if isinstance(raw_argv, list) and raw_argv else None
    ref = ev.get("evidence_ref")
    if isinstance(ref, dict):
        out["evidence_ref"] = {**ref, "session_id": eff_sid}
    if not bool(out.get("result_observed", True)) and "observed_governance_version" in out:
        out["observed_governance_version"] = None
    return out


def _collect_ordered_lifecycle_keys(
    norm_lc: list[dict[str, Any]], idx_to_tid: dict[int, str]
) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()
    for lc in norm_lc:
        kind = lc.get("kind")
        if kind not in TURN_LEVEL_LIFECYCLE_KINDS:
            continue
        if kind == "stream_result":
            span = max(1, opt_seq(lc.get("turn_index")) or 1)
            cands = [canonical_turn_key({"turn_index": i}, idx_to_tid) for i in range(1, span + 1)]
        else:
            cands = [canonical_turn_key(lc, idx_to_tid)]
        for key in cands:
            if key and key not in seen:
                seen.add(key)
                ordered.append(key)
    return ordered


def _select_legacy_turn_keys(
    norm_lc: list[dict[str, Any]], eff_twu: int
) -> list[str]:
    idx_to_tid = build_turn_alias_map(norm_lc, [])
    ordered = _collect_ordered_lifecycle_keys(norm_lc, idx_to_tid)
    selected = list(ordered[:eff_twu])
    seen = set(selected)
    k = 1
    while len(selected) < eff_twu:
        cand = canonical_turn_key({"turn_index": k}, idx_to_tid)
        if cand and cand not in seen:
            seen.add(cand)
            selected.append(cand)
        k += 1
    return selected


def _resolve_legacy_binding(
    selected: list[str], eff_twu: int, kind: str
) -> tuple[str | None, int | None]:
    if eff_twu == 1 and selected:
        first = selected[0]
        if first.startswith("tid:"):
            return first[4:], None
        if first.startswith("idx:"):
            return None, int(first[4:])
    if kind == "terminal_summary":
        return None, eff_twu
    return None, None


def _adapt_legacy_token_records(
    session: dict[str, Any], norm_lc: list[dict[str, Any]], eff_sid: str, harness: str
) -> list[dict[str, Any]]:
    tu = session.get("token_usage")
    if not isinstance(tu, dict):
        return []
    records: list[dict[str, Any]] = []
    if tu.get("status") in {"observed", "partial"}:
        acct_map = {"terminal_result_summary": "terminal_summary", "cumulative_session_total": "cumulative_thread"}
        kind = acct_map.get(str(tu.get("accounting") or ""), "per_call_usage")
        usage_subset = {k: tu[k] for k in RECOGNIZED_USAGE_KEYS if k in tu and tu[k] is not None}
        twu = opt_seq(tu.get("turns_with_usage"))
        eff_twu = twu if (twu is not None and twu > 0) else 1
        selected = _select_legacy_turn_keys(norm_lc, eff_twu)
        bound_tid, bound_tidx = _resolve_legacy_binding(selected, eff_twu, kind)
        records.append(build_token_record(
            record_index=0, line_number=None, seq=None, session_id=eff_sid, harness=harness,
            record_kind=kind, source_type="legacy_session_token_usage", raw_usage=usage_subset,
            turn_index=bound_tidx, turn_id=bound_tid, covered_turn_keys=list(selected),
        ))
    cp_cnt = opt_seq(tu.get("checkpoint_turns_excluded")) or 0
    for _ in range(max(0, cp_cnt)):
        records.append(build_token_record(
            record_index=len(records), line_number=None, seq=None, session_id=eff_sid,
            harness=harness, record_kind="per_call_usage", source_type="legacy_checkpoint",
            raw_usage={"input_tokens": 0}, is_checkpoint=True, reset_proven=True,
        ))
    return records


def _extract_token_record_usage(rec: dict[str, Any]) -> tuple[Any, list[str] | None]:
    already = isinstance(rec.get("usage_valid"), bool) and isinstance(rec.get("usage_invalid_reasons"), list)
    if not already:
        return {k: rec[k] for k in RECOGNIZED_USAGE_KEYS if k in rec}, None
    prior_reasons = [str(r) for r in rec["usage_invalid_reasons"] if isinstance(r, str) and r]
    subset = {k: rec[k] for k in _CANONICAL_USAGE_FIELDS if k in rec and rec[k] is not None}
    usage_src: Any = None if (not subset and "usage_not_a_dict" in prior_reasons) else subset
    return usage_src, prior_reasons


def _normalize_single_token_record(idx: int, rec: Any, eff_sid: str, harness: str) -> dict[str, Any]:
    if not isinstance(rec, dict):
        raise AgcBlockedError("CORRUPT_TRACE_INPUT", detail="Each token_records entry must be an object.")
    usage_src, prior_reasons = _extract_token_record_usage(rec)
    return build_token_record(
        record_index=idx, line_number=rec.get("line_number"), seq=rec.get("seq"),
        session_id=eff_sid,
        harness=_nonempty_str(rec.get("harness")) or harness,
        record_kind=str(rec.get("record_kind") or "per_call_usage"),
        source_type=str(rec.get("source_type") or "unknown"),
        raw_usage=usage_src, is_checkpoint=bool(rec.get("is_checkpoint")),
        timestamp_utc=rec.get("timestamp_utc"), prior_timestamp_status=rec.get("timestamp_status"),
        response_id=rec.get("response_id"), turn_index=rec.get("turn_index"),
        turn_id=rec.get("turn_id"), inherited_from_session_id=rec.get("inherited_from_session_id"),
        covered_turn_keys=rec.get("covered_turn_keys"),
        reset_proven=(rec.get("reset_proven") is True), prior_invalid_reasons=prior_reasons,
    )


def _normalize_token_records(
    raw_trace: dict[str, Any], session: dict[str, Any], norm_lc: list[dict[str, Any]], eff_sid: str, harness: str
) -> list[dict[str, Any]]:
    raw_records = raw_trace.get("token_records")
    if raw_records is None:
        return _adapt_legacy_token_records(session, norm_lc, eff_sid, harness)
    if not isinstance(raw_records, list):
        raise AgcBlockedError("CORRUPT_TRACE_INPUT", detail="Trace field 'token_records' must be a list.")
    return [_normalize_single_token_record(idx, rec, eff_sid, harness) for idx, rec in enumerate(raw_records)]


def _derive_event_lifecycle(ev: dict[str, Any], start_idx: int, eff_sid: str, harness: str) -> tuple[list[dict[str, Any]], bool]:
    et = str(ev.get("event_type") or "")
    ref = ev.get("evidence_ref")
    line_no = ref.get("line_number") if isinstance(ref, dict) else None
    sid = eff_sid
    har = str(ev.get("harness") or harness)
    base = {"line_number": line_no, "seq": ev.get("seq"), "session_id": sid, "harness": har,
            "timestamp_utc": ev.get("timestamp_utc"), "prior_timestamp_status": ev.get("timestamp_status")}
    if et == "session_start":
        return [build_lifecycle_event(index=start_idx, kind="session_init", **base)], False
    if et in {"tool_call", "governance_cli"}:
        out = [build_lifecycle_event(index=start_idx, kind="planner_tool_call", call_id=ev.get("call_id"), **base)]
        if bool(ev.get("result_observed", True)):
            out.append(build_lifecycle_event(
                index=start_idx + 1, line_number=line_no, seq=ev.get("seq"), session_id=sid, harness=har,
                kind="tool_result", timestamp_utc=ev.get("result_timestamp_utc") or ev.get("timestamp_utc"),
                call_id=ev.get("call_id"), status="ERROR" if ev.get("is_error") else "DONE",
            ))
        return out, False
    if et == "assistant_message":
        return [build_lifecycle_event(index=start_idx, kind="planner_done", status="DONE", **base)], False
    if et == "session_end":
        st = "FAILED" if ev.get("is_error") else "SUCCESS"
        return [build_lifecycle_event(index=start_idx, kind="stream_result", status=st, **base)], True
    return [], False


def _assign_legacy_turn_indices(
    lifecycle: list[dict[str, Any]], has_trailing_fallback: bool
) -> int:
    cur_turn = 0
    prev_closed = False
    last_idx = len(lifecycle) - 1
    for i, lc in enumerate(lifecycle):
        kind = lc["kind"]
        if kind == "session_init":
            lc["turn_index"] = None
            continue
        if has_trailing_fallback and i == last_idx:
            cur_turn = cur_turn or 1
            lc["turn_index"] = cur_turn
            continue
        if kind in {"planner_tool_call", "planner_done", "stream_result"}:
            if cur_turn == 0 or prev_closed:
                cur_turn += 1
            prev_closed = kind in {"planner_done", "stream_result"}
        else:
            cur_turn = cur_turn or 1
        lc["turn_index"] = cur_turn
    return cur_turn


def _reconcile_legacy_lifecycle_turns(
    lifecycle: list[dict[str, Any]],
    *,
    has_trailing_fallback: bool,
    session: dict[str, Any],
    eff_sid: str,
    harness: str,
) -> list[dict[str, Any]]:
    cur_turn = _assign_legacy_turn_indices(lifecycle, has_trailing_fallback)
    tu = session.get("token_usage")
    declared_t = opt_seq(tu.get("turns_total")) if isinstance(tu, dict) else None
    if declared_t is None or declared_t <= 0:
        return lifecycle
    if cur_turn < declared_t:
        term = str(session.get("terminal_status") or "unknown")
        pad_map = {"completed": "turn_completed", "failed": "turn_failed"}
        pad_kind = pad_map.get(term, "turn_started")
        for tidx in range(cur_turn + 1, declared_t + 1):
            lifecycle.append(build_lifecycle_event(
                index=len(lifecycle), line_number=None, seq=None,
                session_id=eff_sid, harness=harness, kind=pad_kind, turn_index=tidx, status=term,
            ))
    elif cur_turn > declared_t:
        for lc in lifecycle:
            ti = opt_seq(lc.get("turn_index"))
            if ti is not None and ti > declared_t:
                lc["turn_index"] = declared_t
    return lifecycle


def _derive_legacy_lifecycle(
    events: list[dict[str, Any]], session: dict[str, Any], eff_sid: str, harness: str
) -> list[dict[str, Any]]:
    lifecycle: list[dict[str, Any]] = []
    saw_terminal = False
    for ev in events:
        items, is_term = _derive_event_lifecycle(ev, len(lifecycle), eff_sid, harness)
        lifecycle.extend(items)
        saw_terminal = saw_terminal or is_term
    term = str(session.get("terminal_status") or "unknown")
    appended_fallback = False
    if not saw_terminal and term in {"completed", "failed"}:
        kind = "turn_completed" if term == "completed" else "turn_failed"
        lifecycle.append(build_lifecycle_event(
            index=len(lifecycle), line_number=None, seq=None,
            session_id=eff_sid, harness=harness, kind=kind, status=term,
        ))
        appended_fallback = True
    return _reconcile_legacy_lifecycle_turns(
        lifecycle, has_trailing_fallback=appended_fallback, session=session, eff_sid=eff_sid, harness=harness
    )


def _normalize_turn_lifecycle(
    raw_trace: dict[str, Any], events: list[dict[str, Any]], session: dict[str, Any], eff_sid: str, harness: str
) -> list[dict[str, Any]]:
    raw_lc = raw_trace.get("turn_lifecycle")
    if raw_lc is None:
        return _derive_legacy_lifecycle(events, session, eff_sid, harness)
    if not isinstance(raw_lc, list):
        raise AgcBlockedError("CORRUPT_TRACE_INPUT", detail="Trace field 'turn_lifecycle' must be a list.")
    out: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_lc):
        if not isinstance(item, dict):
            raise AgcBlockedError("CORRUPT_TRACE_INPUT", detail="Each turn_lifecycle entry must be an object.")
        out.append(build_lifecycle_event(
            index=idx, line_number=item.get("line_number"), seq=item.get("seq"),
            session_id=eff_sid,
            harness=_nonempty_str(item.get("harness")) or harness,
            kind=str(item.get("kind") or "tool_result"),
            timestamp_utc=item.get("timestamp_utc"), prior_timestamp_status=item.get("timestamp_status"),
            turn_index=item.get("turn_index"), turn_id=item.get("turn_id"),
            call_id=item.get("call_id"), status=item.get("status"),
            reset_proven=(item.get("reset_proven") is True),
        ))
    return out


def _validate_trace_envelope(raw_trace: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    raw_source, raw_session, raw_events = raw_trace.get("source"), raw_trace.get("session"), raw_trace.get("events")
    if raw_source is not None and not isinstance(raw_source, dict):
        raise AgcBlockedError("CORRUPT_TRACE_INPUT", detail="Trace field 'source' must be an object.")
    if raw_session is not None and not isinstance(raw_session, dict):
        raise AgcBlockedError("CORRUPT_TRACE_INPUT", detail="Trace field 'session' must be an object.")
    if raw_events is not None and not isinstance(raw_events, list):
        raise AgcBlockedError("CORRUPT_TRACE_INPUT", detail="Trace field 'events' must be a list.")
    events_in = list(raw_events or [])
    if any(not isinstance(ev, dict) for ev in events_in):
        raise AgcBlockedError("CORRUPT_TRACE_INPUT", detail="Each trace event must be an object.")
    return dict(raw_source or {}), dict(raw_session or {}), events_in


def _nonneg_or(raw_val: Any, default: int) -> int:
    parsed = opt_seq(raw_val)
    return parsed if (parsed is not None and parsed >= 0) else default


def _build_norm_session(
    session_in: dict[str, Any], raw_sid: str, identity_quality: str, harness: str, norm_events: list[dict[str, Any]]
) -> dict[str, Any]:
    has_unknown_fc = bool(session_in.get("has_unknown_file_change")) or any(
        ev.get("tool_name") in {"write_file", "edit_file"} and ev.get("target_path") is None for ev in norm_events
    )
    has_trunc = bool(session_in.get("has_truncated_output")) or has_unknown_fc or any(bool(ev.get("truncated")) for ev in norm_events)
    out: dict[str, Any] = {
        **session_in,
        "session_id": raw_sid,
        "raw_session_id": raw_sid,
        "identity_quality": identity_quality,
        "harness": harness,
        "has_truncated_output": has_trunc,
        "has_unknown_file_change": has_unknown_fc,
    }
    for key in ("parent_session_id", "forked_from_id"):
        if key in session_in:
            cleaned = _nonempty_str(session_in.get(key))
            if cleaned is not None:
                out[key] = cleaned
            else:
                out.pop(key, None)
    raw_scwd = session_in.get("cwd")
    out["cwd"] = None if bool(session_in.get("cwd_invalid")) else _nonempty_str(raw_scwd)
    if raw_scwd is not None and out["cwd"] is None:
        out["cwd_invalid"] = True
    return out


def normalize_trace_ir(raw_trace: dict[str, Any]) -> dict[str, Any]:
    """Normalize any agc-trace/v1 or legacy trace dict into the single canonical IR."""
    check_not_pre_redacted(raw_trace)
    source_in, session_in, events_in = _validate_trace_envelope(raw_trace)
    raw_toks_in, raw_lc_in = raw_trace.get("token_records"), raw_trace.get("turn_lifecycle")
    raw_sid, identity_quality = _resolve_identity(source_in, session_in, events_in, raw_toks_in, raw_lc_in)
    harness = _nonempty_str(session_in.get("harness")) or "unknown"
    norm_events = [_normalize_event(ev, raw_sid, harness) for ev in events_in]
    norm_source: dict[str, Any] = {
        **source_in,
        "sha256": _compute_fallback_sha256(source_in, session_in, events_in, raw_toks_in, raw_lc_in),
        "line_count": _nonneg_or(source_in.get("line_count"), len(norm_events)),
        "malformed_lines": _nonneg_or(source_in.get("malformed_lines"), 0),
        "truncated_records": _nonneg_or(source_in.get("truncated_records"), 0),
    }
    norm_session = _build_norm_session(session_in, raw_sid, identity_quality, harness, norm_events)
    norm_lc = _normalize_turn_lifecycle(raw_trace, norm_events, norm_session, raw_sid, harness)
    norm_toks = _normalize_token_records(raw_trace, norm_session, norm_lc, raw_sid, harness)
    return {
        "schema": str(raw_trace.get("schema") or TRACE_SCHEMA),
        "ir_version": IR_VERSION,
        "source": norm_source,
        "session": norm_session,
        "events": norm_events,
        "token_records": norm_toks,
        "turn_lifecycle": norm_lc,
    }
