"""Pure single-path token metering and coherent half-open UTC window projection.

Consumes EXCLUSIVELY canonical IR (`agc_core.canonical_ir.normalize_trace_ir`)
and `agc_core.resolver.AgcBlockedError` so all 4 native trace formats and
legacy/in-memory trace dicts follow ONE deterministic metering path.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from .canonical_ir import (
    TURN_LEVEL_LIFECYCLE_KINDS,
    build_turn_alias_map,
    canonical_turn_key,
    canonicalize_turn_key_str,
    normalize_trace_ir,
    opt_seq,
    scrub_unobserved_result,
)
from .resolver import AgcBlockedError

_COUNT_FIELDS = ("input_tokens", "output_tokens", "cache_read_tokens", "reasoning_output_tokens")
_CMP_FIELDS = (*_COUNT_FIELDS, "total_tokens")
_TERMINAL_PRECEDENCE = {"failed": 0, "incomplete": 1, "unknown": 2, "completed": 3}
_SESSION_SCOPE = "session_api_total_not_agc_overhead"
_WP_SCOPE = "wp_provider_deduplicated_api_total_not_agc_overhead"
_DEDUP_SCOPE = "single_analysis_input"


@dataclass(frozen=True)
class WindowBounds:
    """Validated half-open UTC window `[start_dt, end_dt)`."""

    active: bool
    start_iso: str | None
    end_iso: str | None
    start_dt: datetime | None
    end_dt: datetime | None


def parse_utc_timestamp(raw: Any) -> datetime | None:
    """Parse strict tz-aware ISO-8601 timestamp into UTC datetime, else None."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    s = raw.strip()
    try:
        dt = datetime.fromisoformat(s[:-1] + "+00:00" if s.endswith("Z") else s)
        return dt.astimezone(timezone.utc) if dt.tzinfo is not None else None
    except (ValueError, OverflowError):
        return None


def _parse_bound_arg(raw: str | None, name: str) -> tuple[datetime | None, str | None]:
    if raw is None:
        return None, None
    dt = parse_utc_timestamp(raw)
    if dt is None:
        raise AgcBlockedError("INVALID_WINDOW_BOUNDARY", detail=f"{name} must be tz-aware ISO-8601; got {raw!r}.")
    return dt, dt.isoformat().replace("+00:00", "Z")


def parse_window_bounds(window_start: str | None = None, window_end: str | None = None) -> WindowBounds:
    """Validate optional half-open UTC ISO-8601 window bounds."""
    if window_start is None and window_end is None:
        return WindowBounds(False, None, None, None, None)
    start_dt, start_iso = _parse_bound_arg(window_start, "window_start")
    end_dt, end_iso = _parse_bound_arg(window_end, "window_end")
    if start_dt is not None and end_dt is not None and start_dt >= end_dt:
        raise AgcBlockedError(
            "INVALID_WINDOW_BOUNDARY",
            detail=f"window_start ({start_iso}) must be strictly earlier than window_end ({end_iso}).",
        )
    return WindowBounds(True, start_iso, end_iso, start_dt, end_dt)


def in_window(dt: datetime | None, bounds: WindowBounds) -> bool:
    """Half-open `[start_dt, end_dt)` membership predicate."""
    if not bounds.active:
        return True
    if dt is None:
        return False
    after_start = bounds.start_dt is None or dt >= bounds.start_dt
    before_end = bounds.end_dt is None or dt < bounds.end_dt
    return after_start and before_end


def aggregate_terminal_statuses(statuses: list[str]) -> str:
    """Combine terminal statuses under strict failed > incomplete > unknown > completed precedence."""
    if not statuses:
        return "unknown"
    return min(
        (st if st in _TERMINAL_PRECEDENCE else "unknown" for st in statuses),
        key=lambda st: _TERMINAL_PRECEDENCE[st],
    )


def _scrub_late_tool_result(ev: dict[str, Any], bounds: WindowBounds) -> tuple[dict[str, Any], bool]:
    if bounds.end_dt is None or ev.get("event_type") not in {"tool_call", "governance_cli"}:
        return dict(ev), False
    if not bool(ev.get("result_observed", True)):
        return dict(ev), False
    res_dt = parse_utc_timestamp(ev.get("result_timestamp_utc"))
    if res_dt is not None and res_dt < bounds.end_dt:
        return dict(ev), False
    return scrub_unobserved_result(ev), True


def _apply_planner_step(state: dict[str, Any], kind: str, st: str, is_agy_tr: bool) -> None:
    if kind == "planner_tool_call" or (kind == "tool_result" and is_agy_tr):
        state["planner_open"], state["planner_done"], state["completed"] = True, False, False
    elif kind == "planner_done":
        if st in {"ERROR", "FAILED"}:
            state["failed"], state["planner_done"] = True, False
        else:
            state["planner_open"], state["planner_done"] = False, True
            state["completed"] = not state["open"]


def _apply_lifecycle_step(state: dict[str, Any], lc: dict[str, Any], tkey: str, is_agy_tr: bool) -> None:
    kind, st = str(lc.get("kind") or ""), str(lc.get("status") or "").upper()
    if kind == "turn_failed":
        state["failed"], state["planner_open"] = True, False
        state["open"].discard(tkey)
    elif kind == "stream_result":
        state["failed"] = state["failed"] or (st in {"ERROR", "FAILED"})
        state["completed"] = st == "SUCCESS"
        if st == "SUCCESS":
            state["aborted"], state["planner_open"] = False, False
    elif kind == "turn_started":
        state["open"].add(tkey)
        state["completed"], state["aborted"] = False, False
    elif kind == "turn_aborted":
        state["open"].discard(tkey)
        state["aborted"], state["completed"], state["planner_open"] = True, False, False
    elif kind == "turn_completed":
        state["open"].discard(tkey)
        state["aborted"] = False
        if not state["open"]:
            state["completed"], state["planner_open"] = True, False
    else:
        _apply_planner_step(state, kind, st, is_agy_tr)


def _collect_eligible_lifecycle(dated_lc: list[dict[str, Any]], bounds: WindowBounds) -> list[tuple[datetime, int, dict[str, Any]]]:
    eligible: list[tuple[datetime, int, dict[str, Any]]] = []
    for lc in dated_lc:
        dt = parse_utc_timestamp(lc.get("timestamp_utc"))
        if dt is not None and (bounds.end_dt is None or dt < bounds.end_dt):
            eligible.append((dt, int(lc.get("index") or 0), lc))
    eligible.sort(key=lambda item: (item[0], item[1]))
    return eligible


def _eval_chronological_terminal_status(
    dated_lc: list[dict[str, Any]],
    *,
    bounds: WindowBounds,
    idx_to_tid: dict[int, str],
    is_agy_transcript: bool,
    has_unpaired_in_window: bool,
    has_undated_workflow: bool,
) -> str:
    state: dict[str, Any] = {"open": set(), "failed": False, "completed": False, "aborted": False, "planner_open": False, "planner_done": False}
    for _, idx, lc in _collect_eligible_lifecycle(dated_lc, bounds):
        _apply_lifecycle_step(state, lc, canonical_turn_key(lc, idx_to_tid) or f"lc:{idx}", is_agy_transcript)
    if state["failed"]:
        return "failed"
    if has_unpaired_in_window or state["open"] or state["aborted"] or state["planner_open"]:
        return "incomplete"
    if has_undated_workflow or not (state["completed"] or state["planner_done"]):
        return "unknown"
    return "completed"


def _is_targetless_write_event(ev: dict[str, Any]) -> bool:
    return ev.get("tool_name") in {"write_file", "edit_file"} and ev.get("target_path") is None


def _compute_projected_unknown_file_change(
    ir: dict[str, Any],
    raw_events: list[dict[str, Any]],
    undated_events: list[dict[str, Any]],
    projected_events: list[dict[str, Any]],
) -> bool:
    orig = bool(ir["session"].get("has_unknown_file_change"))
    any_raw = any(_is_targetless_write_event(ev) for ev in raw_events)
    unattributed = (orig and not any_raw) or (orig and bool(undated_events))
    return bool(unattributed or any(_is_targetless_write_event(ev) for ev in projected_events))


def _compute_projected_truncation(
    ir: dict[str, Any],
    raw_events: list[dict[str, Any]],
    undated_events: list[dict[str, Any]],
    projected_events: list[dict[str, Any]],
    late_scrubbed: int,
) -> bool:
    orig = bool(ir["session"].get("has_truncated_output"))
    any_raw = any(bool(ev.get("truncated")) for ev in raw_events)
    unattributed = (orig and not any_raw) or (int(ir["source"].get("malformed_lines") or 0) > 0) or (orig and bool(undated_events))
    return bool(unattributed or late_scrubbed > 0 or any(bool(ev.get("truncated")) for ev in projected_events))


def _project_window_events(dated_ev: list[dict[str, Any]], bounds: WindowBounds) -> tuple[list[dict[str, Any]], int, bool]:
    projected: list[dict[str, Any]] = []
    late_scrubbed = 0
    for ev in dated_ev:
        if in_window(parse_utc_timestamp(ev.get("timestamp_utc")), bounds):
            ev_out, scrubbed = _scrub_late_tool_result(ev, bounds)
            late_scrubbed += int(scrubbed)
            projected.append(ev_out)
    has_unpaired = any(
        e.get("event_type") in {"tool_call", "governance_cli"} and not bool(e.get("result_observed", True))
        for e in projected
    )
    return projected, late_scrubbed, has_unpaired


def _compute_projected_governance_version(projected_events: list[dict[str, Any]]) -> str:
    """Derive windowed governance_version strictly from in-window observed reads."""
    for ev in reversed(projected_events):
        if bool(ev.get("result_observed", True)) and ev.get("observed_governance_version"):
            return str(ev["observed_governance_version"])
    return "unknown"


def _count_windowed_aborted_turns(dated_lc: list[dict[str, Any]], bounds: WindowBounds) -> int:
    return sum(
        1 for lc in dated_lc
        if lc.get("kind") == "turn_aborted" and in_window(parse_utc_timestamp(lc.get("timestamp_utc")), bounds)
    )


def _build_projected_session(
    ir: dict[str, Any],
    *,
    raw_events: list[dict[str, Any]],
    undated_ev: list[dict[str, Any]],
    dated_lc: list[dict[str, Any]],
    projected_events: list[dict[str, Any]],
    bounds: WindowBounds,
    win_term: str,
    late_scrubbed: int,
) -> dict[str, Any]:
    proj_sess: dict[str, Any] = {
        **ir["session"],
        "terminal_status": win_term,
        "has_truncated_output": _compute_projected_truncation(ir, raw_events, undated_ev, projected_events, late_scrubbed),
        "has_unknown_file_change": _compute_projected_unknown_file_change(ir, raw_events, undated_ev, projected_events),
        "governance_version": _compute_projected_governance_version(projected_events),
    }
    if "aborted_turns_count" in proj_sess:
        proj_sess["aborted_turns_count"] = _count_windowed_aborted_turns(dated_lc, bounds)
    return proj_sess


def project_workflow_window(
    trace: dict[str, Any],
    bounds: WindowBounds,
    *,
    slice_workflow: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Project events, terminal_status, and scoped truncation onto a half-open UTC window."""
    ir = normalize_trace_ir(trace)
    raw_events, raw_lc = list(ir.get("events") or []), list(ir.get("turn_lifecycle") or [])
    orig_term = str(ir["session"].get("terminal_status") or "unknown")
    if not bounds.active or not slice_workflow:
        return ir, {
            "active": bounds.active, "window_start": bounds.start_iso, "window_end": bounds.end_iso,
            "boundary_semantics": "half_open_utc", "slice_workflow": False,
            "events_in_window": len(raw_events), "events_excluded_out_of_window": 0,
            "events_excluded_undated": 0, "late_results_scrubbed": 0, "windowed_terminal_status": orig_term,
        }
    dated_ev = [e for e in raw_events if e.get("timestamp_status") == "observed"]
    undated_ev = [e for e in raw_events if e.get("timestamp_status") != "observed"]
    dated_lc = [lc for lc in raw_lc if lc.get("timestamp_status") == "observed"]
    undated_lc = [lc for lc in raw_lc if lc.get("timestamp_status") != "observed"]
    projected_events, late_scrubbed, has_unpaired = _project_window_events(dated_ev, bounds)
    src_fmt = str(ir["source"].get("format") or "")
    is_agy_tr = src_fmt == "agy_transcript" or (ir["session"].get("harness") == "antigravity" and src_fmt != "agy_stream_json")
    win_term = _eval_chronological_terminal_status(
        dated_lc, bounds=bounds, idx_to_tid=build_turn_alias_map(raw_lc, ir.get("token_records") or []),
        is_agy_transcript=is_agy_tr, has_unpaired_in_window=has_unpaired,
        has_undated_workflow=bool(undated_ev or undated_lc),
    )
    proj_sess = _build_projected_session(
        ir,
        raw_events=raw_events,
        undated_ev=undated_ev,
        dated_lc=dated_lc,
        projected_events=projected_events,
        bounds=bounds,
        win_term=win_term,
        late_scrubbed=late_scrubbed,
    )
    projected_trace = {
        **ir,
        "session": proj_sess,
        "events": projected_events,
    }
    meta = {
        "active": True, "window_start": bounds.start_iso, "window_end": bounds.end_iso,
        "boundary_semantics": "half_open_utc", "slice_workflow": True,
        "events_in_window": len(projected_events), "events_excluded_out_of_window": len(dated_ev) - len(projected_events),
        "events_excluded_undated": len(undated_ev), "late_results_scrubbed": late_scrubbed,
        "windowed_terminal_status": win_term,
    }
    return projected_trace, meta


def _usage_tuple(rec: dict[str, Any]) -> tuple[int | None, ...]:
    return tuple(rec.get(k) for k in _CMP_FIELDS)


def _is_nonneg_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool) and val >= 0


def _sum_all_or_none(items: list[dict[str, Any]]) -> dict[str, int | None]:
    if not items:
        return {k: None for k in _COUNT_FIELDS}
    return {
        f: (sum(it[f] for it in items) if all(_is_nonneg_int(it.get(f)) for it in items) else None)
        for f in _COUNT_FIELDS
    }


def _invalid_reasons(rec: dict[str, Any]) -> set[str]:
    return {f"invalid_usage_payload:{r}" for r in (rec.get("usage_invalid_reasons") or [])}


def default_token_usage(scope: str = _SESSION_SCOPE) -> dict[str, Any]:
    """Return the canonical empty/unknown token meter shape."""
    return {
        "status": "unknown", "source": None, "accounting": None, "scope": scope,
        "dedup_scope": _DEDUP_SCOPE, "window_start": None, "window_end": None,
        "input_tokens": None, "output_tokens": None, "cache_read_tokens": None,
        "reasoning_output_tokens": None, "turns_with_usage": 0, "turns_total": 0,
        "coverage_ratio": None, "checkpoint_turns_excluded": 0,
        "reasons": [], "overlap_warnings": [], "cumulative_reference": None,
    }


def _clean_str_list(raw: Any) -> list[str]:
    return [str(x) for x in (raw or []) if isinstance(x, str) and x]


def normalize_token_usage(raw_usage: Any) -> dict[str, Any]:
    """Normalize any raw/persisted token usage dict preserving partial/unknown/reference fields."""
    base = default_token_usage()
    if not isinstance(raw_usage, dict):
        return base
    st = str(raw_usage.get("status") or "unknown")
    status = st if st in {"observed", "partial", "unknown"} else "unknown"
    cum_raw = raw_usage.get("cumulative_reference")
    common = {
        "scope": raw_usage.get("scope") or base["scope"],
        "dedup_scope": raw_usage.get("dedup_scope") or base["dedup_scope"],
        "window_start": raw_usage.get("window_start"),
        "window_end": raw_usage.get("window_end"),
        "turns_total": int(raw_usage.get("turns_total") or 0),
        "checkpoint_turns_excluded": int(raw_usage.get("checkpoint_turns_excluded") or 0),
        "reasons": _clean_str_list(raw_usage.get("reasons")),
        "overlap_warnings": _clean_str_list(raw_usage.get("overlap_warnings")),
        "cumulative_reference": dict(cum_raw) if isinstance(cum_raw, dict) else None,
    }
    if status == "unknown":
        return {**base, **common}
    return {
        **base, **common, "status": status,
        "source": raw_usage.get("source") or "native_log_metadata",
        "accounting": raw_usage.get("accounting"),
        "input_tokens": raw_usage.get("input_tokens"),
        "output_tokens": raw_usage.get("output_tokens"),
        "cache_read_tokens": raw_usage.get("cache_read_tokens"),
        "reasoning_output_tokens": raw_usage.get("reasoning_output_tokens"),
        "turns_with_usage": int(raw_usage.get("turns_with_usage") or 0),
        "coverage_ratio": raw_usage.get("coverage_ratio"),
    }


def format_token_meter(
    *,
    status: str,
    accounting: str | None,
    scope: str,
    bounds: WindowBounds,
    counts: dict[str, int | None] | None,
    turns_with_usage: int,
    turns_total: int,
    checkpoint_turns_excluded: int,
    reasons: set[str] | list[str],
    overlap_warnings: set[str] | list[str],
    cumulative_reference: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the uniform canonical token meter dictionary."""
    valid_st = status in {"observed", "partial"}
    eff = counts if (valid_st and isinstance(counts, dict)) else {k: None for k in _COUNT_FIELDS}
    cov = round(turns_with_usage / turns_total, 4) if (turns_total > 0 and turns_with_usage > 0) else None
    return {
        "status": status, "source": "native_log_metadata" if valid_st else None,
        "accounting": accounting if valid_st else None, "scope": scope, "dedup_scope": _DEDUP_SCOPE,
        "window_start": bounds.start_iso, "window_end": bounds.end_iso,
        "input_tokens": eff.get("input_tokens"), "output_tokens": eff.get("output_tokens"),
        "cache_read_tokens": eff.get("cache_read_tokens"), "reasoning_output_tokens": eff.get("reasoning_output_tokens"),
        "turns_with_usage": turns_with_usage, "turns_total": turns_total, "coverage_ratio": cov,
        "checkpoint_turns_excluded": checkpoint_turns_excluded,
        "reasons": sorted({str(r) for r in reasons if r}),
        "overlap_warnings": sorted({str(w) for w in overlap_warnings if w}),
        "cumulative_reference": cumulative_reference,
    }


def _has_counter_drop(prev: dict[str, Any], curr: dict[str, Any]) -> bool:
    return any(isinstance(prev.get(f), int) and isinstance(curr.get(f), int) and curr[f] < prev[f] for f in _CMP_FIELDS)


def _cum_fail(source_type: str | None, reasons: list[str]) -> dict[str, Any]:
    return {"status": "unknown", "source_type": source_type, "counts": None, "unique_snaps": [], "reasons": sorted(set(reasons))}


def _step_cumulative_transition(
    prev: dict[str, Any], curr: dict[str, Any]
) -> tuple[str, str | None]:
    p_rid, c_rid = prev.get("response_id"), curr.get("response_id")
    same = _usage_tuple(prev) == _usage_tuple(curr)
    if c_rid is not None and p_rid is not None and c_rid == p_rid:
        return ("skip", None) if same else ("fail", "conflicting_cumulative_response_id")
    is_reset = curr.get("reset_proven") is True
    if _has_counter_drop(prev, curr):
        return ("new_epoch", None) if is_reset else ("fail", "unproven_counter_reset")
    if same:
        if not is_reset:
            return "skip", None
        return ("fail", "ambiguous_cumulative_reset_repeat") if (c_rid is None or p_rid is None) else ("new_epoch", None)
    return "advance", None


def _reconcile_cumulative_stream(entries: list[tuple[int, dict[str, Any]]], *, distinct_trace_count: int) -> dict[str, Any]:
    if not entries:
        return _cum_fail(None, [])
    src_type = str(entries[0][1].get("source_type") or "cumulative")
    inv_reasons: set[str] = set()
    for _, rec in entries:
        if not rec.get("usage_valid"):
            inv_reasons.add("invalid_cumulative_usage_payload")
            inv_reasons |= _invalid_reasons(rec)
    if inv_reasons:
        return _cum_fail(src_type, sorted(inv_reasons))
    ordered = list(entries)
    if distinct_trace_count > 1:
        if any(rec.get("timestamp_status") != "observed" for _, rec in ordered):
            return _cum_fail(src_type, ["unorderable_cross_trace_cumulative_snapshots"])
        ordered.sort(key=lambda p: (parse_utc_timestamp(p[1]["timestamp_utc"]), p[0], int(p[1].get("record_index") or 0)))

    epoch_finals: list[dict[str, Any]] = []
    prev_tidx, prev = ordered[0]
    unique_snaps: list[tuple[int, dict[str, Any]]] = [(prev_tidx, prev)]
    for tidx, curr in ordered[1:]:
        action, err = _step_cumulative_transition(prev, curr)
        if action == "fail":
            return _cum_fail(src_type, [err or "invalid_cumulative_usage_payload"])
        if action == "skip":
            continue
        if action == "new_epoch":
            epoch_finals.append(prev)
        prev_tidx, prev = tidx, curr
        unique_snaps.append((tidx, curr))
    epoch_finals.append(prev)
    return {"status": "observed", "source_type": src_type, "counts": _sum_all_or_none(epoch_finals), "unique_snaps": unique_snaps, "reasons": []}


def _select_cumulative_entries(trace_entries: list[tuple[int, dict[str, Any]]]) -> tuple[list[tuple[int, dict[str, Any]]], int]:
    thread_e = [(t, r) for t, tr in trace_entries for r in (tr.get("token_records") or []) if not r.get("is_checkpoint") and r.get("record_kind") == "cumulative_thread"]
    chosen = thread_e or [(t, r) for t, tr in trace_entries for r in (tr.get("token_records") or []) if not r.get("is_checkpoint") and r.get("record_kind") == "cumulative_token_count"]
    return chosen, len({t for t, _ in chosen})


def _format_cum_ref(reconciled: dict[str, Any], bounds: WindowBounds) -> dict[str, Any] | None:
    if reconciled["source_type"] is None:
        return None
    if bounds.active:
        return {
            "status": "unknown", "source_type": reconciled["source_type"],
            **{k: None for k in _COUNT_FIELDS},
            "reasons": sorted({"cumulative_only_unsliceable_under_window"} | set(reconciled["reasons"])),
        }
    counts = reconciled["counts"] or {k: None for k in _COUNT_FIELDS}
    return {
        "status": reconciled["status"], "source_type": reconciled["source_type"],
        **{k: counts.get(k) for k in _COUNT_FIELDS}, "reasons": list(reconciled["reasons"]),
    }


def _expand_turn_span(span: int, idx_map: dict[int, str]) -> set[str]:
    return {canonical_turn_key({"turn_index": i}, idx_map) or f"idx:{i}" for i in range(1, max(1, span) + 1)}


def _collect_expected_turns(
    trace_entries: list[tuple[int, dict[str, Any]]],
    bounds: WindowBounds,
    idx_to_tid_by_sid: dict[str, dict[int, str]],
) -> tuple[set[tuple[str, str]], bool]:
    expected: set[tuple[str, str]] = set()
    undated_lc = False
    for tidx, tr in trace_entries:
        raw_sid = tr["session"]["raw_session_id"]
        idx_map = idx_to_tid_by_sid.get(raw_sid, {})
        for lc in tr.get("turn_lifecycle") or []:
            kind = lc.get("kind")
            if kind not in TURN_LEVEL_LIFECYCLE_KINDS:
                continue
            if bounds.active:
                if lc.get("timestamp_status") != "observed":
                    undated_lc = True
                    continue
                if not in_window(parse_utc_timestamp(lc.get("timestamp_utc")), bounds):
                    continue
            keys = _expand_turn_span(opt_seq(lc.get("turn_index")) or 1, idx_map) if kind == "stream_result" else {canonical_turn_key(lc, idx_map) or f"lc:{tidx}:{lc.get('index', 0)}"}
            expected.update((raw_sid, k) for k in keys)
    return expected, undated_lc


def _record_turn_keys(rec: dict[str, Any], idx_map: dict[int, str], tidx: int) -> set[str]:
    ctk = rec.get("covered_turn_keys")
    if isinstance(ctk, list) and ctk:
        return {canonicalize_turn_key_str(str(k), idx_map) for k in ctk if isinstance(k, str) and k}
    if rec.get("record_kind") == "terminal_summary":
        tid = rec.get("turn_id")
        if isinstance(tid, str) and tid.strip():
            return {f"tid:{tid.strip()}"}
        return _expand_turn_span(opt_seq(rec.get("turn_index")) or 1, idx_map)
    return {canonical_turn_key(rec, idx_map) or f"rec:{tidx}:{rec.get('record_index', 0)}"}


def _count_checkpoints(trace_entries: list[tuple[int, dict[str, Any]]], bounds: WindowBounds) -> int:
    total = 0
    for _, tr in trace_entries:
        for rec in tr.get("token_records") or []:
            if not rec.get("is_checkpoint"):
                continue
            if not bounds.active or (rec.get("timestamp_status") == "observed" and in_window(parse_utc_timestamp(rec.get("timestamp_utc")), bounds)):
                total += 1
    return total


def _dedup_keyed_within_session(
    occ_list: list[tuple[int, dict[str, Any]]], *, raw_sid: str, rid: str, bounds: WindowBounds
) -> tuple[tuple[int, dict[str, Any]] | None, set[str], set[str]]:
    reasons, warnings = set(), set()
    if any(not r.get("usage_valid") for _, r in occ_list):
        reasons.add("invalid_usage_payload")
        for _, r in occ_list:
            reasons |= _invalid_reasons(r)
        if len(occ_list) > 1:
            warnings.add(f"conflicting_or_invalid_response_id:{raw_sid}:{rid}")
        return None, reasons, warnings
    if len({_usage_tuple(r) for _, r in occ_list}) > 1:
        return None, {"conflicting_response_id_usage"}, {f"conflicting_response_id_usage:{raw_sid}:{rid}"}
    if bounds.active and any(r.get("timestamp_status") != "observed" for _, r in occ_list):
        rc = "conflicting_or_missing_duplicate_timestamp" if len(occ_list) > 1 else "missing_or_invalid_token_timestamp"
        w = {f"missing_or_invalid_timestamp_for_response_id:{raw_sid}:{rid}"} if len(occ_list) > 1 else set()
        return None, {rc}, w
    dated = [(parse_utc_timestamp(r.get("timestamp_utc")), tidx, r) for tidx, r in occ_list if r.get("timestamp_status") == "observed"]
    if dated:
        dated.sort(key=lambda x: (x[0], x[1], int(x[2].get("record_index") or 0)))
        return (dated[0][1], dated[0][2]), reasons, warnings
    return occ_list[0], reasons, warnings


def _has_cycle_in_subgraph(start_nodes: set[str], edges: dict[str, set[str]]) -> bool:
    """Iterative 3-color DFS detecting any cycle (including self-loops) across the full reachable parent subgraph."""
    color: dict[str, int] = {}
    for root in sorted(start_nodes):
        if color.get(root, 0) != 0:
            continue
        stack: list[tuple[str, Any]] = [(root, iter(sorted(edges.get(root, ()))))]
        color[root] = 1
        while stack:
            u, it = stack[-1]
            nxt = next(it, None)
            if nxt is None:
                color[u] = 2
                stack.pop()
                continue
            st = color.get(nxt, 0)
            if st == 1:
                return True
            if st == 0:
                color[nxt] = 1
                stack.append((nxt, iter(sorted(edges.get(nxt, ())))))
    return False


def _reaches_root_in_sids(sid: str, root: str, sids: set[str], edges: dict[str, set[str]]) -> bool:
    seen = {sid}
    stack = [sid]
    while stack:
        cur = stack.pop()
        if cur == root:
            return True
        for nxt in edges.get(cur, ()):
            if nxt in sids and nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return False


def _is_lineage_proven(sids: set[str], parent_edges: dict[str, set[str]]) -> str | None:
    if _has_cycle_in_subgraph(sids, parent_edges):
        return None
    roots = [sid for sid in sorted(sids) if not (parent_edges.get(sid, set()) & sids)]
    if len(roots) != 1:
        return None
    root = roots[0]
    return root if all(_reaches_root_in_sids(sid, root, sids, parent_edges) for sid in sids) else None


def _cross_session_matches(sid_map: dict[str, list[tuple[int, dict[str, Any]]]], bounds: WindowBounds) -> bool:
    all_occ = [r for occs in sid_map.values() for _, r in occs]
    if not all(r.get("usage_valid") for r in all_occ) or len({_usage_tuple(r) for r in all_occ}) != 1:
        return False
    if all(r.get("timestamp_status") == "observed" for r in all_occ):
        return len({parse_utc_timestamp(r["timestamp_utc"]) for r in all_occ}) == 1
    return (not bounds.active) and all(r.get("timestamp_status") == "missing" for r in all_occ)


def _resolve_cross_session_rids(
    all_keyed_raw: dict[str, dict[str, list[tuple[int, dict[str, Any]]]]],
    within_clean: dict[tuple[str, str], tuple[int, dict[str, Any]]],
    within_conflicted: set[tuple[str, str]],
    session_parents: dict[str, set[str]],
    bounds: WindowBounds,
) -> tuple[set[tuple[str, str]], set[tuple[str, str]], set[str], set[str]]:
    drop_inh, excl_unp, reasons, warnings = set(), set(), set(), set()
    for rid, sid_map in all_keyed_raw.items():
        if len(sid_map) < 2:
            continue
        sids = set(sid_map)
        edges: dict[str, set[str]] = {k: set(v) for k, v in session_parents.items()}
        for sid, occs in sid_map.items():
            pset = edges.setdefault(sid, set())
            pset.update(
                r["inherited_from_session_id"]
                for _, r in occs
                if isinstance(r.get("inherited_from_session_id"), str) and r["inherited_from_session_id"]
            )
        clean = (not any((sid, rid) in within_conflicted for sid in sids)) and _cross_session_matches(sid_map, bounds)
        root = _is_lineage_proven(sids, edges) if clean else None
        if root is not None and (root, rid) in within_clean:
            drop_inh.update((sid, rid) for sid in sids if sid != root)
        else:
            excl_unp.update((sid, rid) for sid in sids)
            reasons.add("unproven_cross_session_response_id_overlap")
            warnings.add(f"unproven_cross_session_response_id:{rid}")
    return drop_inh, excl_unp, reasons, warnings


def _classify_session_kind(tr_entries: list[tuple[int, dict[str, Any]]]) -> str:
    kinds = {
        "per_call" if (r.get("record_kind") == "per_call_usage" and r.get("source_type") != "token_count.last_token_usage")
        else ("terminal_summary" if r.get("record_kind") == "terminal_summary" else ("cumulative" if r.get("record_kind") in {"cumulative_thread", "cumulative_token_count"} else ""))
        for _, tr in tr_entries for r in (tr.get("token_records") or []) if not r.get("is_checkpoint")
    }
    if "per_call" in kinds:
        return "per_call"
    if "terminal_summary" in kinds and "cumulative" in kinds:
        return "mixed_non_per_call"
    return "terminal_summary" if "terminal_summary" in kinds else ("cumulative_only" if "cumulative" in kinds else "unknown")


def _partition_per_call_records(unique_entries: list[tuple[int, dict[str, Any]]]) -> tuple[dict[Any, Any], dict[Any, Any], dict[Any, Any], dict[str, set[str]]]:
    keyed_sid: dict[tuple[str, str], list[tuple[int, dict[str, Any]]]] = {}
    keyed_rid: dict[str, dict[str, list[tuple[int, dict[str, Any]]]]] = {}
    unkeyed_sid: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    parents: dict[str, set[str]] = {}
    for tidx, tr in unique_entries:
        sess = tr["session"]
        rsid = sess["raw_session_id"]
        pset = parents.setdefault(rsid, set())
        pset.update(sess[k] for k in ("parent_session_id", "forked_from_id") if isinstance(sess.get(k), str) and sess[k])
        for rec in tr.get("token_records") or []:
            if rec.get("is_checkpoint") or rec.get("record_kind") != "per_call_usage" or rec.get("source_type") == "token_count.last_token_usage":
                continue
            rid = rec.get("response_id")
            if rid is not None:
                keyed_sid.setdefault((rsid, rid), []).append((tidx, rec))
                keyed_rid.setdefault(rid, {}).setdefault(rsid, []).append((tidx, rec))
            else:
                unkeyed_sid.setdefault(rsid, []).append((tidx, rec))
    return keyed_sid, keyed_rid, unkeyed_sid, parents


def _scan_unkeyed_pool(
    unkeyed_sid: dict[str, list[tuple[int, dict[str, Any]]]], bounds: WindowBounds
) -> tuple[list[tuple[int, str, dict[str, Any]]], set[str], set[str]]:
    kept: list[tuple[int, str, dict[str, Any]]] = []
    reasons, warnings = set(), set()
    for rsid, occs in unkeyed_sid.items():
        if len({tidx for tidx, _ in occs}) > 1:
            reasons.add("unkeyed_cross_trace_same_session_overlap")
            warnings.add(f"unkeyed_cross_trace_overlap:{rsid}")
            continue
        for tidx, rec in occs:
            if not rec.get("usage_valid"):
                reasons.add("invalid_usage_payload")
                reasons |= _invalid_reasons(rec)
            elif bounds.active and rec.get("timestamp_status") != "observed":
                reasons.add("missing_or_invalid_token_timestamp")
            elif not bounds.active or in_window(parse_utc_timestamp(rec.get("timestamp_utc")), bounds):
                kept.append((tidx, rsid, rec))
    return kept, reasons, warnings


def _scan_per_call_pool(unique_entries: list[tuple[int, dict[str, Any]]], bounds: WindowBounds, *, cross_session_dedup: bool) -> dict[str, Any]:
    keyed_sid, keyed_rid, unkeyed_sid, parents = _partition_per_call_records(unique_entries)
    reasons, warnings = set(), set()
    within_clean: dict[tuple[str, str], tuple[int, dict[str, Any]]] = {}
    within_conf: set[tuple[str, str]] = set()
    for (rsid, rid), occs in keyed_sid.items():
        winner, r_set, w_set = _dedup_keyed_within_session(occs, raw_sid=rsid, rid=rid, bounds=bounds)
        reasons |= r_set
        warnings |= w_set
        if winner is not None:
            within_clean[(rsid, rid)] = winner
        else:
            within_conf.add((rsid, rid))
    drop_inh, excl_unp = set(), set()
    if cross_session_dedup:
        drop_inh, excl_unp, r_cs, w_cs = _resolve_cross_session_rids(keyed_rid, within_clean, within_conf, parents, bounds)
        reasons |= r_cs
        warnings |= w_cs
    kept = [
        (tidx, rsid, rec)
        for (rsid, rid), (tidx, rec) in within_clean.items()
        if (rsid, rid) not in drop_inh and (rsid, rid) not in excl_unp
        and (not bounds.active or in_window(parse_utc_timestamp(rec.get("timestamp_utc")), bounds))
    ]
    dropped_inh = [
        (tidx, rsid, rec)
        for (rsid, rid), (tidx, rec) in within_clean.items()
        if (rsid, rid) in drop_inh
        and (not bounds.active or in_window(parse_utc_timestamp(rec.get("timestamp_utc")), bounds))
    ]
    u_kept, u_reasons, u_warns = _scan_unkeyed_pool(unkeyed_sid, bounds)
    kept.extend(u_kept)
    reasons |= u_reasons
    warnings |= u_warns
    return {
        "kept_in_window": kept, "dropped_inherited": dropped_inh,
        "reasons": reasons, "warnings": warnings, "had_exclusions": bool(within_conf or excl_unp or reasons),
    }


def _collect_non_per_call_reasons(
    by_sid: dict[str, list[tuple[int, dict[str, Any]]]], classes: dict[str, str], bounds: WindowBounds
) -> set[str]:
    reasons: set[str] = set()
    for sid, cls_s in classes.items():
        if cls_s in {"terminal_summary", "mixed_non_per_call"}:
            if bounds.active:
                reasons.add("terminal_summary_unsliceable_under_window")
            for _, tr in by_sid[sid]:
                for r in tr.get("token_records") or []:
                    if r.get("record_kind") == "terminal_summary" and not r.get("usage_valid"):
                        reasons.add("invalid_usage_payload")
                        reasons |= _invalid_reasons(r)
        if cls_s in {"cumulative_only", "mixed_non_per_call"}:
            if bounds.active:
                reasons.add("cumulative_only_unsliceable_under_window")
            chosen_c, cnt_c = _select_cumulative_entries(by_sid[sid])
            if chosen_c:
                reasons.update(_reconcile_cumulative_stream(chosen_c, distinct_trace_count=cnt_c)["reasons"])
    return reasons


def _invalid_reasons_for_recs(recs: list[tuple[int, dict[str, Any]]]) -> set[str]:
    bad: set[str] = set()
    for _, r in recs:
        if not r.get("usage_valid"):
            bad.add("invalid_usage_payload")
            bad |= _invalid_reasons(r)
    return bad


def _reconcile_session_terminal_summary(
    rsid: str,
    entries: list[tuple[int, dict[str, Any]]],
    idx_map: dict[int, str],
) -> tuple[tuple[int, str, dict[str, Any]] | None, set[str], set[str]]:
    ts_recs = [
        (t, r) for t, tr in entries for r in (tr.get("token_records") or [])
        if not r.get("is_checkpoint") and r.get("record_kind") == "terminal_summary"
    ]
    if not ts_recs:
        return None, {"uninstrumented_sessions_in_provider_group"}, set()
    bad = _invalid_reasons_for_recs(ts_recs)
    if bad:
        return None, bad, set()
    if len(ts_recs) == 1:
        return (ts_recs[0][0], rsid, ts_recs[0][1]), set(), set()
    usages = {_usage_tuple(r) for _, r in ts_recs}
    turn_sets = {frozenset(_record_turn_keys(r, idx_map, t)) for t, r in ts_recs}
    if len(usages) > 1 or len(turn_sets) > 1:
        return None, {"conflicting_terminal_summary_for_session"}, {f"conflicting_terminal_summary:{rsid}"}
    if len({t for t, _ in ts_recs}) > 1:
        return None, {"ambiguous_multi_capture_terminal_summary"}, {f"ambiguous_terminal_summary:{rsid}"}
    return (ts_recs[0][0], rsid, ts_recs[0][1]), set(), set()


def _collect_terminal_summary_records(
    by_sid: dict[str, list[tuple[int, dict[str, Any]]]],
    idx_to_tid_by_sid: dict[str, dict[int, str]],
) -> tuple[list[tuple[int, str, dict[str, Any]]], set[str], set[str], bool]:
    valid_recs: list[tuple[int, str, dict[str, Any]]] = []
    reasons: set[str] = set()
    warnings: set[str] = set()
    degraded = False
    for rsid, entries in by_sid.items():
        winner, r_set, w_set = _reconcile_session_terminal_summary(rsid, entries, idx_to_tid_by_sid.get(rsid, {}))
        reasons |= r_set
        warnings |= w_set
        if winner is not None:
            valid_recs.append(winner)
        else:
            degraded = True
    return valid_recs, reasons, warnings, degraded


def _meter_terminal_summary_group(
    by_sid: dict[str, list[tuple[int, dict[str, Any]]]],
    *,
    bounds: WindowBounds,
    expected_turns: set[tuple[str, str]],
    idx_to_tid_by_sid: dict[str, dict[int, str]],
    cp_excl: int,
    scope: str,
    base_warnings: set[str],
    single_session: bool,
) -> dict[str, Any]:
    valid_recs, reasons, ts_warns, degraded = _collect_terminal_summary_records(by_sid, idx_to_tid_by_sid)
    warnings = set(base_warnings) | ts_warns
    if bounds.active or not valid_recs:
        if bounds.active:
            reasons.add("terminal_summary_unsliceable_under_window")
        return format_token_meter(
            status="unknown", accounting=None, scope=scope, bounds=bounds, counts=None,
            turns_with_usage=0, turns_total=len(expected_turns), checkpoint_turns_excluded=cp_excl,
            reasons=reasons, overlap_warnings=warnings,
        )
    covered = {(rsid, k) for tidx, rsid, rec in valid_recs for k in _record_turn_keys(rec, idx_to_tid_by_sid.get(rsid, {}), tidx)}
    exp = set(expected_turns) | covered
    if len(covered) < len(exp):
        reasons.add("partial_turn_coverage")
    acct = "terminal_result_summary" if (single_session or len(by_sid) == 1) else "sum_of_terminal_result_summaries"
    return format_token_meter(
        status="partial" if (degraded or len(covered) < len(exp)) else "observed",
        accounting=acct, scope=scope, bounds=bounds, counts=_sum_all_or_none([r for _, _, r in valid_recs]),
        turns_with_usage=len(covered), turns_total=len(exp), checkpoint_turns_excluded=cp_excl,
        reasons=reasons, overlap_warnings=warnings,
    )


def _cumulative_snap_keys(snaps: list[tuple[int, dict[str, Any]]], idx_map: dict[int, str]) -> set[str]:
    keys: set[str] = set()
    for _, snap in snaps:
        ctk = snap.get("covered_turn_keys")
        if isinstance(ctk, list) and ctk:
            keys.update(canonicalize_turn_key_str(str(k), idx_map) for k in ctk if isinstance(k, str) and k)
        else:
            k = canonical_turn_key(snap, idx_map)
            if k is not None:
                keys.add(k)
    return keys or _expand_turn_span(len(snaps), idx_map)


def _meter_cumulative_only_group(
    by_sid: dict[str, list[tuple[int, dict[str, Any]]]],
    *,
    bounds: WindowBounds,
    expected_turns: set[tuple[str, str]],
    idx_to_tid_by_sid: dict[str, dict[int, str]],
    cp_excl: int,
    scope: str,
    base_warnings: set[str],
    single_session: bool,
) -> dict[str, Any]:
    reasons: set[str] = set()
    valid_counts: list[dict[str, int | None]] = []
    covered: set[tuple[str, str]] = set()
    degraded = False
    for rsid, entries in by_sid.items():
        chosen, tr_cnt = _select_cumulative_entries(entries)
        if not chosen:
            degraded = True
            reasons.add("uninstrumented_sessions_in_provider_group")
            continue
        res = _reconcile_cumulative_stream(chosen, distinct_trace_count=tr_cnt)
        if res["status"] != "observed":
            degraded = True
            reasons.update(res["reasons"])
            continue
        valid_counts.append(res["counts"])
        covered.update((rsid, k) for k in _cumulative_snap_keys(res["unique_snaps"], idx_to_tid_by_sid.get(rsid, {})))
    if bounds.active or not valid_counts:
        if bounds.active:
            reasons.add("cumulative_only_unsliceable_under_window")
        return format_token_meter(
            status="unknown", accounting=None, scope=scope, bounds=bounds, counts=None,
            turns_with_usage=0, turns_total=len(expected_turns), checkpoint_turns_excluded=cp_excl,
            reasons=reasons, overlap_warnings=base_warnings,
        )
    exp = set(expected_turns) | covered
    if len(covered) < len(exp):
        reasons.add("partial_turn_coverage")
    acct = "cumulative_session_total" if (single_session or len(by_sid) == 1) else "sum_of_cumulative_session_totals"
    return format_token_meter(
        status="partial" if (degraded or len(covered) < len(exp)) else "observed",
        accounting=acct, scope=scope, bounds=bounds, counts=_sum_all_or_none(valid_counts),
        turns_with_usage=len(covered), turns_total=len(exp), checkpoint_turns_excluded=cp_excl,
        reasons=reasons, overlap_warnings=base_warnings,
    )


def _single_sid_cum_ref(by_sid: dict[str, list[tuple[int, dict[str, Any]]]], bounds: WindowBounds) -> dict[str, Any] | None:
    if len(by_sid) != 1:
        return None
    chosen, tr_cnt = _select_cumulative_entries(next(iter(by_sid.values())))
    return _format_cum_ref(_reconcile_cumulative_stream(chosen, distinct_trace_count=tr_cnt), bounds) if chosen else None


def _collect_per_call_group_reasons(
    by_sid: dict[str, list[tuple[int, dict[str, Any]]]],
    classes: dict[str, str],
    bounds: WindowBounds,
    undated_lc: bool,
) -> tuple[set[str], bool]:
    reasons: set[str] = set()
    has_mixed = any(c in {"terminal_summary", "cumulative_only", "mixed_non_per_call"} for c in classes.values())
    has_unk = any(c == "unknown" for c in classes.values())
    if has_mixed:
        reasons.add("mixed_accounting_sources_in_provider_group")
        reasons |= _collect_non_per_call_reasons(by_sid, classes, bounds)
    if has_unk:
        reasons.add("uninstrumented_sessions_in_provider_group")
    if bounds.active and undated_lc:
        reasons.add("undated_turn_lifecycle_under_window")
    return reasons, (has_mixed or has_unk or (bounds.active and undated_lc))


def _meter_per_call_group(
    unique_entries: list[tuple[int, dict[str, Any]]],
    by_sid: dict[str, list[tuple[int, dict[str, Any]]]],
    classes: dict[str, str],
    *,
    bounds: WindowBounds,
    expected_turns: set[tuple[str, str]],
    undated_lc: bool,
    idx_to_tid_by_sid: dict[str, dict[int, str]],
    cp_excl: int,
    scope: str,
    base_warnings: set[str],
    single_session: bool,
) -> dict[str, Any]:
    scan = _scan_per_call_pool(unique_entries, bounds, cross_session_dedup=(not single_session))
    grp_reasons, grp_degraded = _collect_per_call_group_reasons(by_sid, classes, bounds, undated_lc)
    reasons = set(scan["reasons"]) | grp_reasons
    warnings = set(base_warnings) | set(scan["warnings"])
    cum_ref = _single_sid_cum_ref(by_sid, bounds)
    kept = scan["kept_in_window"]
    if not kept:
        if bounds.active:
            reasons.add("no_in_window_token_records")
        return format_token_meter(
            status="unknown", accounting=None, scope=scope, bounds=bounds, counts=None,
            turns_with_usage=0, turns_total=len(expected_turns), checkpoint_turns_excluded=cp_excl,
            reasons=reasons, overlap_warnings=warnings, cumulative_reference=cum_ref,
        )
    covered = {(rsid, k) for tidx, rsid, rec in kept for k in _record_turn_keys(rec, idx_to_tid_by_sid.get(rsid, {}), tidx)}
    inh_turns = {(rsid, k) for tidx, rsid, rec in scan["dropped_inherited"] for k in _record_turn_keys(rec, idx_to_tid_by_sid.get(rsid, {}), tidx)}
    exp = (set(expected_turns) - inh_turns) | covered
    if len(covered) < len(exp):
        reasons.add("partial_per_call_turn_coverage")
    degraded = grp_degraded or scan["had_exclusions"] or (len(covered) < len(exp))
    return format_token_meter(
        status="partial" if degraded else "observed",
        accounting="sum_of_per_turn_usage" if single_session else "deduplicated_wp_per_call_usage",
        scope=scope, bounds=bounds, counts=_sum_all_or_none([r for _, _, r in kept]),
        turns_with_usage=len(covered), turns_total=len(exp), checkpoint_turns_excluded=cp_excl,
        reasons=reasons, overlap_warnings=warnings, cumulative_reference=cum_ref,
    )


def _dedup_exact_sha_entries(
    traces: list[dict[str, Any]], single_session: bool
) -> tuple[list[tuple[int, dict[str, Any]]], set[str]]:
    unique_entries: list[tuple[int, dict[str, Any]]] = []
    seen_sha: set[tuple[str, str]] = set()
    warnings: set[str] = set()
    for idx, tr in enumerate(traces):
        rsid, sha = tr["session"]["raw_session_id"], str(tr["source"].get("sha256") or "")
        if not single_session and sha and (rsid, sha) in seen_sha:
            warnings.add(f"duplicate_source_sha256_deduplicated:{sha[:16]}")
            continue
        if sha:
            seen_sha.add((rsid, sha))
        unique_entries.append((idx, tr))
    return unique_entries, warnings


def _build_session_groups_and_maps(
    unique_entries: list[tuple[int, dict[str, Any]]]
) -> tuple[dict[str, list[tuple[int, dict[str, Any]]]], dict[str, dict[int, str]], dict[str, str]]:
    by_sid: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    for entry in unique_entries:
        by_sid.setdefault(entry[1]["session"]["raw_session_id"], []).append(entry)
    idx_maps = {
        rsid: build_turn_alias_map([lc for _, t in ent for lc in (t.get("turn_lifecycle") or [])], [r for _, t in ent for r in (t.get("token_records") or [])])
        for rsid, ent in by_sid.items()
    }
    classes = {sid: _classify_session_kind(ent) for sid, ent in by_sid.items()}
    return by_sid, idx_maps, classes


def _meter_provider_traces(traces: list[dict[str, Any]], bounds: WindowBounds, *, scope: str, single_session: bool) -> dict[str, Any]:
    unique_entries, base_warnings = _dedup_exact_sha_entries(traces, single_session)
    by_sid, idx_maps, classes = _build_session_groups_and_maps(unique_entries)
    expected_turns, undated_lc = _collect_expected_turns(unique_entries, bounds, idx_maps)
    cp_excl = _count_checkpoints(unique_entries, bounds)
    if any(c == "per_call" for c in classes.values()):
        return _meter_per_call_group(
            unique_entries, by_sid, classes, bounds=bounds, expected_turns=expected_turns, undated_lc=undated_lc,
            idx_to_tid_by_sid=idx_maps, cp_excl=cp_excl, scope=scope, base_warnings=base_warnings, single_session=single_session,
        )
    has_ts = any(c in {"terminal_summary", "mixed_non_per_call"} for c in classes.values())
    has_cum = any(c in {"cumulative_only", "mixed_non_per_call"} for c in classes.values())
    if has_ts and has_cum:
        reasons = {"incompatible_non_per_call_accounting_sources"} | _collect_non_per_call_reasons(by_sid, classes, bounds)
        return format_token_meter(
            status="unknown", accounting=None, scope=scope, bounds=bounds, counts=None,
            turns_with_usage=0, turns_total=len(expected_turns), checkpoint_turns_excluded=cp_excl,
            reasons=reasons, overlap_warnings=base_warnings,
        )
    if has_ts:
        return _meter_terminal_summary_group(
            by_sid, bounds=bounds, expected_turns=expected_turns, idx_to_tid_by_sid=idx_maps,
            cp_excl=cp_excl, scope=scope, base_warnings=base_warnings, single_session=single_session,
        )
    if has_cum:
        return _meter_cumulative_only_group(
            by_sid, bounds=bounds, expected_turns=expected_turns, idx_to_tid_by_sid=idx_maps,
            cp_excl=cp_excl, scope=scope, base_warnings=base_warnings, single_session=single_session,
        )
    return format_token_meter(
        status="unknown", accounting=None, scope=scope, bounds=bounds, counts=None,
        turns_with_usage=0, turns_total=len(expected_turns), checkpoint_turns_excluded=cp_excl,
        reasons=set(), overlap_warnings=base_warnings,
    )


def meter_trace(trace: dict[str, Any], *, window_start: str | None = None, window_end: str | None = None) -> dict[str, Any]:
    """Meter one normalized trace (including standalone auto_review_sidecar traces)."""
    bounds = parse_window_bounds(window_start, window_end)
    return _meter_provider_traces([normalize_trace_ir(trace)], bounds, scope=_SESSION_SCOPE, single_session=True)


def meter_work_package(
    traces: list[dict[str, Any]],
    *,
    eff_sids: list[str] | None = None,
    window_start: str | None = None,
    window_end: str | None = None,
) -> dict[str, Any]:
    """Meter a multi-session work package with strict sidecar isolation & provider scoping."""
    bounds = parse_window_bounds(window_start, window_end)
    norm_traces = [normalize_trace_ir(tr) for tr in traces]
    display_sids = list(eff_sids) if (eff_sids is not None and len(eff_sids) == len(norm_traces)) else [t["session"]["session_id"] for t in norm_traces]

    token_usage_by_session: list[dict[str, Any]] = []
    excluded_sidecars: list[str] = []
    primary_by_provider: dict[str, list[dict[str, Any]]] = {}
    for eff_sid, tr in zip(display_sids, norm_traces):
        sess = tr["session"]
        provider, role_hint = str(sess.get("harness") or "unknown"), sess.get("session_role_hint")
        local_meter = _meter_provider_traces([tr], bounds, scope=_SESSION_SCOPE, single_session=True)
        token_usage_by_session.append({
            "session_id": eff_sid, "raw_session_id": sess["raw_session_id"],
            "source_sha256": tr["source"].get("sha256"), "harness": provider,
            "session_role_hint": role_hint, "token_usage": local_meter,
        })
        if role_hint == "auto_review_sidecar":
            excluded_sidecars.append(eff_sid)
        else:
            primary_by_provider.setdefault(provider, []).append(tr)

    by_provider = {
        prov: _meter_provider_traces(primary_by_provider[prov], bounds, scope=_WP_SCOPE, single_session=False)
        for prov in sorted(primary_by_provider)
    }
    if len(by_provider) == 1:
        observed_token_usage = dict(next(iter(by_provider.values())))
    else:
        reason = "multiple_providers_not_summed" if len(by_provider) > 1 else "no_primary_sessions"
        observed_token_usage = format_token_meter(
            status="unknown", accounting=None, scope=_WP_SCOPE, bounds=bounds, counts=None,
            turns_with_usage=0, turns_total=0, checkpoint_turns_excluded=0,
            reasons={reason}, overlap_warnings=set(),
        )
    return {
        "token_usage_by_session": token_usage_by_session,
        "token_usage_deduplicated_by_provider": by_provider,
        "observed_token_usage": observed_token_usage,
        "excluded_sidecar_sessions": excluded_sidecars,
    }


def _identities_from_sessions(by_sess: list[Any]) -> tuple[set[tuple[str, str]], set[str]]:
    sids, shas = set(), set()
    for row in by_sess:
        if not isinstance(row, dict):
            continue
        har, rsid = str(row.get("harness") or "unknown"), row.get("raw_session_id") or row.get("session_id")
        if isinstance(rsid, str) and rsid:
            sids.add((har, rsid))
        if isinstance(row.get("source_sha256"), str) and row["source_sha256"]:
            shas.add(row["source_sha256"])
    return sids, shas


def _report_identities(report: dict[str, Any]) -> tuple[set[tuple[str, str]], set[str]]:
    by_sess = report.get("token_usage_by_session")
    if isinstance(by_sess, list) and by_sess:
        return _identities_from_sessions(by_sess)
    ru = report.get("report_unit") or {}
    har = str((ru.get("primary_harnesses") or ["unknown"])[0])
    sids = {(har, sid) for sid in (ru.get("raw_session_ids") or ru.get("session_ids") or []) if isinstance(sid, str) and sid}
    prov = report.get("source_provenance") if isinstance(report.get("source_provenance"), dict) else {}
    shas = {prov["sha256"]} if isinstance(prov.get("sha256"), str) and prov["sha256"] else set()
    return sids, shas


def _report_window_tuple(report: dict[str, Any]) -> tuple[bool, datetime | None, datetime | None]:
    wew = report.get("workflow_event_window")
    if isinstance(wew, dict) and wew.get("active"):
        return True, parse_utc_timestamp(wew.get("window_start")), parse_utc_timestamp(wew.get("window_end"))
    tu = (report.get("observed") or {}).get("token_usage") or {}
    if tu.get("window_start") is not None or tu.get("window_end") is not None:
        return True, parse_utc_timestamp(tu.get("window_start")), parse_utc_timestamp(tu.get("window_end"))
    return False, None, None


def _intervals_overlap(w1: tuple[bool, datetime | None, datetime | None], w2: tuple[bool, datetime | None, datetime | None]) -> bool:
    act1, s1, e1 = w1
    act2, s2, e2 = w2
    if not act1 or not act2:
        return True
    return (e1 is None or s2 is None or s2 < e1) and (e2 is None or s1 is None or s1 < e2)


def detect_report_window_overlaps(reports: list[dict[str, Any]]) -> list[str]:
    """Detect overlapping same-session or same-SHA reports using half-open interval semantics."""
    warnings: list[str] = []
    meta = [(_report_identities(rep), _report_window_tuple(rep)) for rep in reports]
    for i in range(len(meta)):
        (sids_i, shas_i), win_i = meta[i]
        for j in range(i + 1, len(meta)):
            (sids_j, shas_j), win_j = meta[j]
            shared_sids, shared_shas = sorted(sids_i & sids_j), sorted(shas_i & shas_j)
            if (shared_sids or shared_shas) and _intervals_overlap(win_i, win_j):
                tag = f"session={shared_sids[0][0]}:{shared_sids[0][1]}" if shared_sids else f"sha256={shared_shas[0][:16]}"
                warnings.append(f"overlapping_reports[{i},{j}]:{tag}")
    return warnings


def extract_report_window_entry(rep: dict[str, Any]) -> dict[str, Any]:
    """Extract per-report window summary for aggregate_reports."""
    ru, wew = rep.get("report_unit") or {}, rep.get("workflow_event_window")
    term = (rep.get("observed") or {}).get("truncation_and_completeness", {}).get("terminal_status") or "unknown"
    tid = ru.get("work_package_ref") or ru.get("task_id") or "unknown"
    if isinstance(wew, dict):
        return {"task_id": tid, "active": bool(wew.get("active")), "window_start": wew.get("window_start"),
                "window_end": wew.get("window_end"), "windowed_terminal_status": wew.get("windowed_terminal_status") or term}
    return {"task_id": tid, "active": False, "window_start": None, "window_end": None, "windowed_terminal_status": term}


def build_uniform_agg_window(per_report_windows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Return uniform workflow_event_window when all aggregated reports share the exact active window."""
    if not per_report_windows or not all(w["active"] for w in per_report_windows):
        return None
    pairs = {(w["window_start"], w["window_end"]) for w in per_report_windows}
    if len(pairs) != 1:
        return None
    ws, we = next(iter(pairs))
    statuses = [str(w.get("windowed_terminal_status") or "unknown") for w in per_report_windows]
    return {"active": True, "window_start": ws, "window_end": we, "boundary_semantics": "half_open_utc",
            "windowed_terminal_status": aggregate_terminal_statuses(statuses)}


def _tok_val(val: Any) -> str:
    return str(val) if _is_nonneg_int(val) else "unknown"


def _format_cum_ref_inline(cum_ref: Any) -> str:
    if not isinstance(cum_ref, dict):
        return ""
    if cum_ref.get("status") == "observed":
        return (
            f", `cumulative_ref=(input={_tok_val(cum_ref.get('input_tokens'))}, "
            f"output={_tok_val(cum_ref.get('output_tokens'))}, "
            f"cache_read={_tok_val(cum_ref.get('cache_read_tokens'))}, "
            f"reasoning={_tok_val(cum_ref.get('reasoning_output_tokens'))})`"
        )
    return f", `cumulative_ref=UNKNOWN({','.join(cum_ref.get('reasons') or []) or 'unknown'})`"


def _format_meter_inline(usage: dict[str, Any]) -> str:
    st, reasons, warns = str(usage.get("status") or "unknown"), list(usage.get("reasons") or []), list(usage.get("overlap_warnings") or [])
    cum_str = _format_cum_ref_inline(usage.get("cumulative_reference"))
    extra = (f", `reasons={','.join(reasons)}`" if reasons else "") + (f", `overlap_warnings={','.join(warns)}`" if warns else "")
    if st in {"observed", "partial"}:
        tw, tt, cov = usage.get("turns_with_usage") or 0, usage.get("turns_total") or 0, usage.get("coverage_ratio")
        cov_str = f"{tw}/{tt} ({cov})" if tt else f"{tw} turns"
        cp_note = f", excludes {usage['checkpoint_turns_excluded']} checkpoint turns" if usage.get("checkpoint_turns_excluded") else ""
        prefix = "[PARTIAL] " if st == "partial" else ""
        return (
            f"{prefix}`input={_tok_val(usage.get('input_tokens'))}`, `output={_tok_val(usage.get('output_tokens'))}`, "
            f"`cache_read={_tok_val(usage.get('cache_read_tokens'))}`, `reasoning={_tok_val(usage.get('reasoning_output_tokens'))}`, "
            f"`coverage={cov_str}` (`accounting={usage.get('accounting') or 'native_log_metadata'}`, `source={usage.get('source')}`{cp_note}){cum_str}{extra}"
        )
    detail = f" ({', '.join(reasons)})" if reasons else " (not present in trace)"
    return f"`UNKNOWN`{detail}{cum_str}" + (f", `overlap_warnings={','.join(warns)}`" if warns else "")


def _append_provider_meter_lines(lines: list[str], report: dict[str, Any]) -> None:
    dedup_prov = (report.get("observed") or {}).get("token_usage_deduplicated_by_provider")
    if isinstance(dedup_prov, dict) and dedup_prov:
        lines.append("- **WP Provider Deduplicated Token Usage (NOT summed across providers):**")
        lines.extend(f"  - `{p}`: {_format_meter_inline(m)}" for p, m in dedup_prov.items())
    for wm in report.get("wp_token_meters") or []:
        if isinstance(wm, dict) and isinstance(wm.get("token_usage_deduplicated_by_provider"), dict):
            lines.append(f"- **Preserved WP Provider Meters (`{wm.get('work_package_id')}`):**")
            lines.extend(f"  - `{p}`: {_format_meter_inline(m)}" for p, m in wm["token_usage_deduplicated_by_provider"].items())


def format_token_usage_markdown(report: dict[str, Any]) -> str:
    """Render token metering, window bounds, WP provider meters, and overlap warnings as Markdown."""
    lines: list[str] = []
    wew = report.get("workflow_event_window")
    if isinstance(wew, dict) and wew.get("active"):
        lines.append(
            f"- **Window (`half_open_utc`):** `[{wew.get('window_start') or '-inf'}, {wew.get('window_end') or '+inf'})` "
            f"| `windowed_terminal_status={wew.get('windowed_terminal_status') or 'unknown'}`"
        )
    _append_provider_meter_lines(lines, report)
    by_sess = report.get("token_usage_by_session")
    if isinstance(by_sess, list) and by_sess:
        lines.append("- **Token Usage (Session API Total, NOT AGC Overhead; NOT summed or compared across providers/sessions):**")
        lines.extend(f"  - `{i.get('session_id') or 'unknown'}` (`{i.get('harness') or 'unknown'}`): {_format_meter_inline(i.get('token_usage') or {})}" for i in by_sess)
    else:
        lines.append(f"- **Token Usage (Session API Total, NOT AGC Overhead):** {_format_meter_inline((report.get('observed') or {}).get('token_usage') or {})}")
    if report.get("overlap_warnings"):
        lines.append(f"- **Report Overlap Warnings:** `{', '.join(report['overlap_warnings'])}`")
    return "\n".join(lines)
