"""Comprehensive tests for P2B-ARCH-02 single-path token metering and windowed projection."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

from agc_core.analytics import (
    aggregate_reports,
    analyze_trace,
    analyze_work_package,
    render_markdown_report,
)
from agc_core.canonical_ir import normalize_trace_ir
from agc_core.emit_redactor import redact_trace_payload
from agc_core.resolver import AgcBlockedError
from agc_core.token_metering import (
    aggregate_terminal_statuses,
    detect_report_window_overlaps,
    meter_trace,
    meter_work_package,
    parse_window_bounds,
    project_workflow_window,
)
from agc_core.trace_adapter import load_trace

REPO_ROOT = Path(__file__).resolve().parent.parent


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


def _make_ir_trace(
    *,
    sid: str = "s1",
    harness: str = "codex",
    fmt: str = "codex_rollout",
    sha: str | None = None,
    terminal_status: str = "completed",
    events: list[dict[str, Any]] | None = None,
    token_records: list[dict[str, Any]] | None = None,
    turn_lifecycle: list[dict[str, Any]] | None = None,
    session_extra: dict[str, Any] | None = None,
    source_extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    src: dict[str, Any] = {"format": fmt, "path": f"/tmp/{sid}.jsonl", **(source_extra or {})}
    if sha is not None:
        src["sha256"] = sha
    sess: dict[str, Any] = {
        "session_id": sid,
        "raw_session_id": sid,
        "harness": harness,
        "terminal_status": terminal_status,
        **(session_extra or {}),
    }
    tr: dict[str, Any] = {"schema": "agc-trace/v1", "source": src, "session": sess, "events": events or []}
    if token_records is not None:
        tr["token_records"] = token_records
    if turn_lifecycle is not None:
        tr["turn_lifecycle"] = turn_lifecycle
    return tr


def _pc_rec(
    inp: int,
    out: int,
    *,
    cache: int | None = None,
    reasoning: int | None = None,
    ts: str | None = "2026-12-18T10:01:00Z",
    rid: str | None = None,
    tid: str | None = None,
    tidx: int | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    rec: dict[str, Any] = {
        "record_kind": "per_call_usage",
        "source_type": "token_usage_record.usage",
        "input_tokens": inp,
        "output_tokens": out,
        "timestamp_utc": ts,
        "response_id": rid,
        "turn_id": tid,
        "turn_index": tidx,
        **(extra or {}),
    }
    if cache is not None:
        rec["cache_read_tokens"] = cache
    if reasoning is not None:
        rec["reasoning_output_tokens"] = reasoning
    return rec


def _cum_rec(
    inp: int,
    out: int,
    *,
    cache: int | None = None,
    reasoning: int | None = None,
    ts: str | None = "2026-12-18T10:01:00Z",
    rid: str | None = None,
    tid: str | None = None,
    reset_proven: Any = False,
    kind: str = "cumulative_thread",
    source_type: str = "token_usage_record.thread_token_usage",
) -> dict[str, Any]:
    rec: dict[str, Any] = {
        "record_kind": kind,
        "source_type": source_type,
        "input_tokens": inp,
        "output_tokens": out,
        "timestamp_utc": ts,
        "response_id": rid,
        "turn_id": tid,
        "reset_proven": reset_proven,
    }
    if cache is not None:
        rec["cache_read_tokens"] = cache
    if reasoning is not None:
        rec["reasoning_output_tokens"] = reasoning
    return rec


def _ts_rec(
    inp: int,
    out: int,
    *,
    cache: int | None = None,
    ts: str | None = "2026-12-18T10:05:00Z",
    tidx: int | None = None,
    tid: str | None = None,
) -> dict[str, Any]:
    rec: dict[str, Any] = {
        "record_kind": "terminal_summary",
        "source_type": "result.usage",
        "input_tokens": inp,
        "output_tokens": out,
        "timestamp_utc": ts,
        "turn_index": tidx,
        "turn_id": tid,
    }
    if cache is not None:
        rec["cache_read_tokens"] = cache
    return rec


def _lc(kind: str, *, ts: str | None = "2026-12-18T10:01:00Z", tid: str | None = None, tidx: int | None = None, status: str | None = None) -> dict[str, Any]:
    return {"kind": kind, "timestamp_utc": ts, "turn_id": tid, "turn_index": tidx, "status": status}


def _build_cutoff_rollout(path: Path, *, sid: str = "codex-cut-1", with_late_trunc_at_1009: bool = False) -> None:
    """PR20 §2 10:05/10:07/10:08 reproducer: verified read at 10:02, command started 10:06 finished 10:08."""
    rows: list[dict[str, Any]] = [
        {"timestamp": "2026-12-18T10:00:00Z", "type": "session_meta", "payload": {"id": sid, "cwd": "/tmp/ws"}},
        {"timestamp": "2026-12-18T10:00:01Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
        {
            "timestamp": "2026-12-18T10:02:00Z",
            "type": "response_item",
            "payload": {"type": "function_call", "name": "exec_command", "call_id": "c-read", "arguments": json.dumps({"cmd": "cat docs/SPEC.md", "workdir": "/tmp/ws"})},
        },
        {
            "timestamp": "2026-12-18T10:02:05Z",
            "type": "response_item",
            "payload": {"type": "function_call_output", "call_id": "c-read", "output": "Process exited with code 0\nOutput:\n# Spec\n"},
        },
        {"timestamp": "2026-12-18T10:03:00Z", "type": "token_usage_record", "payload": {"turn_id": "t1", "response_id": "r1", "usage": {"input_tokens": 100, "output_tokens": 20}}},
        {"timestamp": "2026-12-18T10:04:00Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1"}},
        {"timestamp": "2026-12-18T10:05:30Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "t2"}},
        {
            "timestamp": "2026-12-18T10:06:00Z",
            "type": "response_item",
            "payload": {"type": "function_call", "name": "exec_command", "call_id": "c-test", "arguments": json.dumps({"cmd": "pytest -q", "workdir": "/tmp/ws"})},
        },
        {
            "timestamp": "2026-12-18T10:08:00Z",
            "type": "response_item",
            "payload": {"type": "function_call_output", "call_id": "c-test", "output": "Process exited with code 0\nOutput:\n1 passed\n"},
        },
        {"timestamp": "2026-12-18T10:08:10Z", "type": "token_usage_record", "payload": {"turn_id": "t2", "response_id": "r2", "usage": {"input_tokens": 200, "output_tokens": 40}}},
        {"timestamp": "2026-12-18T10:08:30Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t2"}},
    ]
    if with_late_trunc_at_1009:
        rows.extend([
            {"timestamp": "2026-12-18T10:09:00Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "t3"}},
            {
                "timestamp": "2026-12-18T10:09:05Z",
                "type": "response_item",
                "payload": {"type": "function_call", "name": "exec_command", "call_id": "c-late", "arguments": json.dumps({"cmd": "echo hi", "workdir": "/tmp/ws"})},
            },
            {
                "timestamp": "2026-12-18T10:09:10Z",
                "type": "response_item",
                "payload": {"type": "function_call_output", "call_id": "c-late", "output": "Process exited with code 0\nOutput:\n... [output truncated] ...\n"},
            },
            {"timestamp": "2026-12-18T10:09:30Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t3"}},
        ])
    _write_jsonl(path, rows)


class TokenMeteringTests(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)

    def tearDown(self) -> None:
        self._td.cleanup()

    # --- 1. Window validation, one-sided, non-UTC offsets, 5-window additivity ---

    def test_window_validation_one_sided_and_non_utc_offsets(self) -> None:
        for ws, we in [
            ("2026-12-18T10:00:00", None),  # naive
            (None, "not-a-timestamp"),
            ("2026-12-18T10:05:00Z", "2026-12-18T10:05:00Z"),  # start == end
            ("2026-12-18T10:06:00Z", "2026-12-18T10:05:00Z"),  # start > end
            ("", "2026-12-18T10:05:00Z"),
            (12345, None),  # type: ignore[arg-type]
        ]:
            with self.assertRaises(AgcBlockedError) as ctx:
                parse_window_bounds(ws, we)
            self.assertEqual(ctx.exception.reason, "INVALID_WINDOW_BOUNDARY")

        # One-sided & non-UTC (+08:00 == UTC-8h: 18:00+08:00 == 10:00Z)
        tr = _make_ir_trace(
            token_records=[
                _pc_rec(100, 10, ts="2026-12-18T09:59:59Z", rid="r0", tid="t0"),
                _pc_rec(200, 20, ts="2026-12-18T10:00:00Z", rid="r1", tid="t1"),
                _pc_rec(300, 30, ts="2026-12-18T10:05:00Z", rid="r2", tid="t2"),
            ],
            turn_lifecycle=[
                _lc("turn_completed", ts="2026-12-18T09:59:59Z", tid="t0"),
                _lc("turn_completed", ts="2026-12-18T10:00:00Z", tid="t1"),
                _lc("turn_completed", ts="2026-12-18T10:05:00Z", tid="t2"),
            ],
        )
        start_only = meter_trace(tr, window_start="2026-12-18T18:00:00+08:00")
        self.assertEqual(start_only["status"], "observed")
        self.assertEqual(start_only["input_tokens"], 500)
        end_only = meter_trace(tr, window_end="2026-12-18T18:05:00+08:00")
        self.assertEqual(end_only["input_tokens"], 300)
        exact_half_open = meter_trace(tr, window_start="2026-12-18T18:00:00+08:00", window_end="2026-12-18T18:05:00+08:00")
        self.assertEqual(exact_half_open["input_tokens"], 200)
        self.assertEqual(exact_half_open["turns_with_usage"], 1)
        self.assertEqual(exact_half_open["turns_total"], 1)

    def test_five_contiguous_windows_additivity_with_straddling_duplicate(self) -> None:
        # Duplicate rid "r2" straddles 10:01 & 10:02 -> attributed strictly to earliest 10:01!
        tr = _make_ir_trace(
            token_records=[
                _pc_rec(100, 10, cache=40, reasoning=5, ts="2026-12-18T10:00:00Z", rid="r1", tid="t1"),
                _pc_rec(200, 20, cache=80, reasoning=8, ts="2026-12-18T10:01:00Z", rid="r2", tid="t2"),
                _pc_rec(200, 20, cache=80, reasoning=8, ts="2026-12-18T10:02:00Z", rid="r2", tid="t2"),
                _pc_rec(300, 30, cache=120, reasoning=12, ts="2026-12-18T10:03:00Z", rid="r3", tid="t3"),
                _pc_rec(400, 40, cache=160, reasoning=16, ts="2026-12-18T10:04:00Z", rid="r4", tid="t4"),
            ],
            turn_lifecycle=[
                _lc("turn_completed", ts="2026-12-18T10:00:00Z", tid="t1"),
                _lc("turn_completed", ts="2026-12-18T10:01:00Z", tid="t2"),
                _lc("turn_completed", ts="2026-12-18T10:03:00Z", tid="t3"),
                _lc("turn_completed", ts="2026-12-18T10:04:00Z", tid="t4"),
            ],
        )
        cuts = [f"2026-12-18T10:0{i}:00Z" for i in range(6)]
        slices = [meter_trace(tr, window_start=cuts[i], window_end=cuts[i + 1]) for i in range(5)]
        full = meter_trace(tr, window_start=cuts[0], window_end=cuts[5])

        # Slice [10:02, 10:03) contains ONLY the deduplicated replay of r2 -> unknown
        self.assertEqual(slices[2]["status"], "unknown")
        self.assertIsNone(slices[2]["input_tokens"])
        self.assertIn("no_in_window_token_records", slices[2]["reasons"])

        for field in ("input_tokens", "output_tokens", "cache_read_tokens", "reasoning_output_tokens"):
            total_slices = sum(s[field] for s in slices if s[field] is not None)
            self.assertEqual(total_slices, full[field])
        self.assertEqual(full["input_tokens"], 1000)

    # --- 2. End-to-end coherent workflow cutoff (PR20 §2, R8 M3) ---

    def test_end_to_end_coherent_cutoff_1005_1007_1008_and_scoped_truncation(self) -> None:
        p = self.tmp / "rollout-cutoff.jsonl"
        _build_cutoff_rollout(p, with_late_trunc_at_1009=True)
        raw_tr = load_trace(p)
        checks = {
            "schema": "agc-analytics-checks/v1",
            "checks_id": "cutoff-test",
            "governance_mode": "native_md",
            "checks": [
                {
                    "id": "SPEC_READ",
                    "title": "Read docs/SPEC.md",
                    "stage": "planning",
                    "applies_when": {"requires_session_complete": True},
                    "evidence_rule": {"kind": "file_read_match", "path_regex": "docs/SPEC\\.md$"},
                },
                {
                    "id": "TESTS_RUN",
                    "title": "Run pytest",
                    "stage": "verification",
                    "applies_when": {"requires_session_complete": True},
                    "evidence_rule": {"kind": "command_match", "command_regex": "\\bpytest\\b", "require_exit_zero": True},
                },
            ],
        }

        # Window [10:00, 10:05): t1 complete, SPEC read verified, post-window truncated event at 10:09 does NOT poison!
        r_1005 = analyze_trace(raw_tr, checks=checks, governance_mode="native_md",
                               window_start="2026-12-18T10:00:00Z", window_end="2026-12-18T10:05:00Z")
        self.assertEqual(r_1005["workflow_event_window"]["windowed_terminal_status"], "completed")
        self.assertFalse(r_1005["observed"]["truncation_and_completeness"]["has_truncated_output"])
        opps_1005 = {o["id"]: o["status"] for o in r_1005["opportunities"]}
        self.assertEqual(opps_1005["SPEC_READ"], "E")
        self.assertEqual(opps_1005["TESTS_RUN"], "M")  # completed cleanly without running pytest by 10:05

        # Window [10:00, 10:07): pytest started at 10:06, result at 10:08 scrubbed -> incomplete + U!
        r_1007 = analyze_trace(raw_tr, checks=checks, governance_mode="native_md",
                               window_start="2026-12-18T10:00:00Z", window_end="2026-12-18T10:07:00Z")
        self.assertEqual(r_1007["workflow_event_window"]["windowed_terminal_status"], "incomplete")
        self.assertEqual(r_1007["workflow_event_window"]["late_results_scrubbed"], 1)
        self.assertTrue(r_1007["observed"]["truncation_and_completeness"]["has_truncated_output"])
        opps_1007 = {o["id"]: o["status"] for o in r_1007["opportunities"]}
        self.assertEqual(opps_1007["TESTS_RUN"], "U")

        # Window [10:00, 10:08:40Z): pytest finished at 10:08, t2 complete, 10:09 trunc still outside -> E!
        r_1008 = analyze_trace(raw_tr, checks=checks, governance_mode="native_md",
                               window_start="2026-12-18T10:00:00Z", window_end="2026-12-18T10:08:40Z")
        self.assertEqual(r_1008["workflow_event_window"]["windowed_terminal_status"], "completed")
        self.assertFalse(r_1008["observed"]["truncation_and_completeness"]["has_truncated_output"])
        opps_1008 = {o["id"]: o["status"] for o in r_1008["opportunities"]}
        self.assertEqual(opps_1008["TESTS_RUN"], "E")

        # WP parity for [10:00, 10:07) vs [10:00, 10:08:40Z)
        wp_1007 = analyze_work_package([raw_tr], work_package_id="wp-cut", checks=checks, governance_mode="native_md",
                                       window_start="2026-12-18T10:00:00Z", window_end="2026-12-18T10:07:00Z")
        self.assertEqual(wp_1007["workflow_event_window"]["windowed_terminal_status"], "incomplete")
        self.assertEqual({o["id"]: o["status"] for o in wp_1007["opportunities"]}["TESTS_RUN"], "U")

        # Unattributable malformed_lines stays fail-closed even in clean [10:00, 10:05)
        corrupt_tr = {**raw_tr, "source": {**raw_tr["source"], "malformed_lines": 1}}
        proj_c, _ = project_workflow_window(corrupt_tr, parse_window_bounds("2026-12-18T10:00:00Z", "2026-12-18T10:05:00Z"))
        self.assertTrue(proj_c["session"]["has_truncated_output"])

    def test_late_fallback_apply_patch_derived_read_missing_result_ts_and_out_of_order_lc(self) -> None:
        # Fallback custom_tool_call apply_patch + derived read_file with late result_timestamp_utc
        p = self.tmp / "rollout-late-tools.jsonl"
        _write_jsonl(p, [
            {"timestamp": "2026-12-18T10:00:00Z", "type": "session_meta", "payload": {"id": "codex-late-1", "cwd": "/tmp/ws"}},
            {"timestamp": "2026-12-18T10:00:05Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
            {
                "timestamp": "2026-12-18T10:01:00Z",
                "type": "response_item",
                "payload": {"type": "custom_tool_call", "name": "apply_patch", "call_id": "c-patch",
                            "input": "*** Begin Patch\n*** Update File: app.py\n@@\n-a\n+b\n*** End Patch\n"},
            },
            {
                "timestamp": "2026-12-18T10:06:00Z",
                "type": "response_item",
                "payload": {"type": "custom_tool_call_output", "call_id": "c-patch", "output": "Success. Updated app.py"},
            },
            {
                "timestamp": "2026-12-18T10:02:00Z",
                "type": "response_item",
                "payload": {"type": "function_call", "name": "exec_command", "call_id": "c-sed",
                            "arguments": json.dumps({"cmd": "sed -n '1,10p' README.md", "workdir": "/tmp/ws"})},
            },
            {
                "timestamp": "2026-12-18T10:07:00Z",
                "type": "response_item",
                "payload": {"type": "function_call_output", "call_id": "c-sed", "output": "Process exited with code 0\nOutput:\n# hi\n"},
            },
            {"timestamp": "2026-12-18T10:08:00Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1"}},
        ])
        tr = load_trace(p, window_start="2026-12-18T10:00:00Z", window_end="2026-12-18T10:05:00Z", slice_workflow=True)
        self.assertEqual(tr["session"]["terminal_status"], "incomplete")
        self.assertTrue(all(not e["result_observed"] and e["truncated"] and e["exit_code"] is None for e in tr["events"]))

        # Missing result_timestamp_utc under active window_end fails closed
        tr_miss_rts = _make_ir_trace(
            events=[{"event_type": "tool_call", "tool_name": "run_command", "timestamp_utc": "2026-12-18T10:01:00Z",
                     "result_observed": True, "result_timestamp_utc": None, "exit_code": 0}],
            turn_lifecycle=[_lc("turn_completed", ts="2026-12-18T10:02:00Z", tid="t1")],
        )
        proj_m, meta_m = project_workflow_window(tr_miss_rts, parse_window_bounds(window_end="2026-12-18T10:05:00Z"))
        self.assertEqual(meta_m["late_results_scrubbed"], 1)
        self.assertEqual(proj_m["session"]["terminal_status"], "incomplete")
        self.assertFalse(proj_m["events"][0]["result_observed"])

        # Out-of-file-order turn_lifecycle evaluated in UTC order (later turn_started at 10:04 appears BEFORE earlier turn_completed at 10:02)
        tr_ooo = _make_ir_trace(
            turn_lifecycle=[
                _lc("turn_started", ts="2026-12-18T10:04:00Z", tid="t2"),
                _lc("turn_completed", ts="2026-12-18T10:02:00Z", tid="t1"),
                _lc("turn_started", ts="2026-12-18T10:01:00Z", tid="t1"),
            ],
        )
        _, meta_ooo = project_workflow_window(tr_ooo, parse_window_bounds("2026-12-18T10:00:00Z", "2026-12-18T10:05:00Z"))
        self.assertEqual(meta_ooo["windowed_terminal_status"], "incomplete")

    def test_r8_m3_agy_transcript_trailing_generic_and_precedence(self) -> None:
        # 1. Trailing GENERIC(DONE) alone -> incomplete
        p1 = self.tmp / "tr-generic-only.jsonl"
        _write_jsonl(p1, [
            {"type": "PLANNER_RESPONSE", "step_index": 1, "created_at": "2026-12-18T10:00:00Z",
             "tool_calls": [{"name": "read_file", "args": {"Path": "/tmp/a.md"}}]},
            {"type": "GENERIC", "step_index": 2, "created_at": "2026-12-18T10:01:00Z", "status": "DONE", "content": "ok"},
        ])
        tr1 = load_trace(p1)
        self.assertEqual(tr1["session"]["terminal_status"], "incomplete")
        _, m1 = project_workflow_window(tr1, parse_window_bounds("2026-12-18T09:59:00Z", "2026-12-18T10:05:00Z"))
        self.assertEqual(m1["windowed_terminal_status"], "incomplete")

        # 2. Earlier PLANNER_RESPONSE(DONE) followed by trailing GENERIC(DONE) -> still incomplete!
        p2 = self.tmp / "tr-done-then-generic.jsonl"
        _write_jsonl(p2, [
            {"type": "PLANNER_RESPONSE", "step_index": 1, "created_at": "2026-12-18T10:00:00Z", "status": "DONE", "content": "First answer"},
            {"type": "GENERIC", "step_index": 2, "created_at": "2026-12-18T10:01:00Z", "status": "DONE", "content": "trailing tool"},
        ])
        tr2 = load_trace(p2)
        self.assertEqual(tr2["session"]["terminal_status"], "incomplete")
        _, m2 = project_workflow_window(tr2, parse_window_bounds("2026-12-18T09:59:00Z", "2026-12-18T10:05:00Z"))
        self.assertEqual(m2["windowed_terminal_status"], "incomplete")

        # Precedence: failed > incomplete > unknown > completed
        self.assertEqual(aggregate_terminal_statuses(["completed", "unknown"]), "unknown")
        self.assertEqual(aggregate_terminal_statuses(["completed", "unknown", "incomplete"]), "incomplete")
        self.assertEqual(aggregate_terminal_statuses(["completed", "incomplete", "failed"]), "failed")
        self.assertEqual(aggregate_terminal_statuses(["completed", "completed"]), "completed")

        # WP precedence
        wp_tr_ok = _make_ir_trace(sid="w1", sha="a" * 64, terminal_status="completed", turn_lifecycle=[_lc("turn_completed", ts="2026-12-18T10:01:00Z", tid="t1")])
        wp_tr_unk = _make_ir_trace(sid="w2", sha="b" * 64, terminal_status="unknown", turn_lifecycle=[])
        wp_tr_fail = _make_ir_trace(sid="w3", sha="c" * 64, terminal_status="failed", turn_lifecycle=[_lc("turn_failed", ts="2026-12-18T10:01:00Z", tid="t1")])
        r_unk = analyze_work_package([wp_tr_ok, wp_tr_unk], work_package_id="wp-prec1", governance_mode="native_md")
        self.assertEqual(r_unk["observed"]["truncation_and_completeness"]["terminal_status"], "unknown")
        r_fail = analyze_work_package([wp_tr_ok, wp_tr_unk, wp_tr_fail], work_package_id="wp-prec2", governance_mode="native_md")
        self.assertEqual(r_fail["observed"]["truncation_and_completeness"]["terminal_status"], "failed")

    # --- 3. Native terminal_summary, Codex tid/idx alias parity & legacy IR idempotence ---

    def test_native_terminal_summary_and_legacy_turn_key_invariants(self) -> None:
        # Native agy_stream_json num_turns=2 -> 2/2 (1.0); omitted num_turns -> 1/1 (1.0)
        p2 = self.tmp / "stream2.jsonl"
        _write_jsonl(p2, [
            {"type": "init", "cwd": "/tmp/ws"},
            {"type": "result", "status": "SUCCESS", "num_turns": 2, "usage": {"input_tokens": 200, "output_tokens": 50}},
        ])
        m2 = load_trace(p2)["session"]["token_usage"]
        self.assertEqual((m2["status"], m2["turns_with_usage"], m2["turns_total"], m2["coverage_ratio"]), ("observed", 2, 2, 1.0))

        p1 = self.tmp / "stream1.jsonl"
        _write_jsonl(p1, [
            {"type": "init", "cwd": "/tmp/ws"},
            {"type": "result", "status": "SUCCESS", "usage": {"input_tokens": 100, "output_tokens": 25}},
        ])
        m1 = load_trace(p1)["session"]["token_usage"]
        self.assertEqual((m1["status"], m1["turns_with_usage"], m1["turns_total"], m1["coverage_ratio"]), ("observed", 1, 1, 1.0))

        # Single-turn legacy terminal_summary bound to explicit lifecycle [idx:2] -> 1/1 (NOT 2/2!)
        leg_ts = {
            "schema": "agc-trace/v1",
            "source": {"format": "agy_stream_json", "path": "/tmp/leg_ts.jsonl"},
            "session": {
                "session_id": "leg-ts",
                "harness": "antigravity",
                "terminal_status": "completed",
                "token_usage": {
                    "status": "observed", "accounting": "terminal_result_summary",
                    "input_tokens": 300, "output_tokens": 30, "turns_with_usage": 1, "turns_total": 1,
                },
            },
            "events": [],
            "turn_lifecycle": [{"kind": "turn_completed", "turn_index": 2, "status": "completed"}],
        }
        norm_ts = normalize_trace_ir(leg_ts)
        self.assertEqual(normalize_trace_ir(norm_ts), norm_ts)
        mts = meter_trace(norm_ts)
        self.assertEqual((mts["status"], mts["turns_with_usage"], mts["turns_total"]), ("observed", 1, 1))

        # Padding with norm_lc_keys=["tid:t1"] (idx_to_tid[1]="t1") and turns_with_usage=2 -> ["tid:t1", "idx:2"] (2/2, NOT 1/1!)
        leg_pad = {
            "schema": "agc-trace/v1",
            "source": {"format": "codex_rollout", "path": "/tmp/leg_pad.jsonl"},
            "session": {
                "session_id": "leg-pad",
                "harness": "codex",
                "terminal_status": "completed",
                "token_usage": {
                    "status": "observed", "accounting": "sum_of_per_turn_usage",
                    "input_tokens": 400, "output_tokens": 40, "turns_with_usage": 2, "turns_total": 2,
                },
            },
            "events": [],
            "turn_lifecycle": [{"kind": "turn_completed", "turn_index": 1, "turn_id": "t1", "status": "completed"}],
        }
        norm_pad = normalize_trace_ir(leg_pad)
        self.assertEqual(norm_pad["token_records"][0]["covered_turn_keys"], ["tid:t1", "idx:2"])
        self.assertEqual(normalize_trace_ir(norm_pad), norm_pad)
        mpad = meter_trace(norm_pad)
        self.assertEqual((mpad["status"], mpad["turns_with_usage"], mpad["turns_total"]), ("observed", 2, 2))

        # Multi-event 1-turn legacy fixture (omitted turns_total, turns_total=1, and L > T clamp)
        leg_multi_ev = {
            "schema": "agc-trace/v1",
            "source": {"format": "agy_transcript", "path": "/tmp/leg_me.jsonl"},
            "session": {
                "session_id": "leg-me",
                "harness": "antigravity",
                "terminal_status": "completed",
                "token_usage": {"status": "observed", "accounting": "sum_of_per_turn_usage", "input_tokens": 100, "output_tokens": 10},
            },
            "events": [
                {"event_type": "tool_call", "tool_name": "read_file", "result_observed": True},
                {"event_type": "assistant_message", "text": "done"},
            ],
        }
        m_omit = meter_trace(leg_multi_ev)
        self.assertEqual((m_omit["status"], m_omit["turns_with_usage"], m_omit["turns_total"]), ("observed", 1, 1))
        leg_clamp = {
            **leg_multi_ev,
            "session": {**leg_multi_ev["session"], "token_usage": {**leg_multi_ev["session"]["token_usage"], "turns_total": 1, "turns_with_usage": 1}},
            "events": [
                {"event_type": "assistant_message", "text": "turn 1"},
                {"event_type": "assistant_message", "text": "turn 2"},
            ],
        }
        m_clamp = meter_trace(leg_clamp)
        self.assertEqual((m_clamp["status"], m_clamp["turns_with_usage"], m_clamp["turns_total"]), ("observed", 1, 1))

    def test_tool_bearing_codex_rollout_alias_parity_and_legacy_idempotence(self) -> None:
        # Complete multi-turn tool-bearing Codex rollout (2 turns) + pre-existing IR row lacking turn_id on planner_tool_call
        p = self.tmp / "rollout-2turn.jsonl"
        _build_cutoff_rollout(p, sid="codex-2t")
        modern = load_trace(p)
        self.assertEqual((modern["session"]["token_usage"]["status"], modern["session"]["token_usage"]["turns_with_usage"], modern["session"]["token_usage"]["turns_total"]), ("observed", 2, 2))

        # Pre-existing IR row where planner_tool_call lacks turn_id but shares turn_index=1 with turn_started(t1)
        pre_ir = {
            **modern,
            "turn_lifecycle": [
                {**lc, "turn_id": None} if lc["kind"] == "planner_tool_call" else lc
                for lc in modern["turn_lifecycle"]
            ],
        }
        m_pre = meter_trace(pre_ir)
        self.assertEqual((m_pre["status"], m_pre["turns_with_usage"], m_pre["turns_total"], m_pre["coverage_ratio"]), ("observed", 2, 2, 1.0))

        # Stripped-token_records shallow copy (per_call AND cumulative_session_total)
        stripped_pc = {k: v for k, v in modern.items() if k != "token_records"}
        n_pc = normalize_trace_ir(stripped_pc)
        self.assertEqual(normalize_trace_ir(n_pc), n_pc)
        m_spc = meter_trace(n_pc)
        self.assertEqual((m_spc["status"], m_spc["turns_with_usage"], m_spc["turns_total"]), ("observed", 2, 2))

        stripped_cum = {
            **stripped_pc,
            "session": {
                **stripped_pc["session"],
                "token_usage": {
                    "status": "observed", "accounting": "cumulative_session_total",
                    "input_tokens": 300, "output_tokens": 60, "turns_with_usage": 2, "turns_total": 2,
                },
            },
        }
        n_cum = normalize_trace_ir(stripped_cum)
        self.assertEqual(normalize_trace_ir(n_cum), n_cum)
        m_scum = meter_trace(n_cum)
        self.assertEqual((m_scum["status"], m_scum["accounting"], m_scum["turns_with_usage"], m_scum["turns_total"]), ("observed", "cumulative_session_total", 2, 2))

        # Legacy observed, partial, unknown with checkpoint_turns_excluded -> idempotence & exact metering
        for st, twu, tt, cp in [("observed", 2, 2, 1), ("partial", 1, 2, 1), ("unknown", 0, 2, 2)]:
            leg = {
                "schema": "agc-trace/v1",
                "source": {"format": "agy_transcript", "path": f"/tmp/{st}.jsonl"},
                "session": {
                    "session_id": f"leg-{st}", "harness": "antigravity", "terminal_status": "completed",
                    "token_usage": {
                        "status": st, "accounting": "sum_of_per_turn_usage" if st != "unknown" else None,
                        "input_tokens": 100 if st != "unknown" else None,
                        "output_tokens": 10 if st != "unknown" else None,
                        "turns_with_usage": twu, "turns_total": tt, "checkpoint_turns_excluded": cp,
                    },
                },
                "events": [],
            }
            n1 = normalize_trace_ir(leg)
            self.assertEqual(normalize_trace_ir(n1), n1)
            m = meter_trace(n1)
            self.assertEqual((m["status"], m["turns_with_usage"], m["turns_total"], m["checkpoint_turns_excluded"]), (st, twu, tt, cp))

    # --- 4. Pre-slice dedup, conflict, reset provenance & parent/child (PR20 §3, P0-2) ---

    def test_pre_slice_dedup_conflicts_unkeyed_and_cross_provider_isolation(self) -> None:
        # Exact SHA dedup in WP
        t_dup1 = _make_ir_trace(sid="s1", sha="1" * 64, token_records=[_pc_rec(100, 10, rid="r1", tid="t1")], turn_lifecycle=[_lc("turn_completed", tid="t1")])
        t_dup2 = _make_ir_trace(sid="s1", sha="1" * 64, token_records=[_pc_rec(100, 10, rid="r1", tid="t1")], turn_lifecycle=[_lc("turn_completed", tid="t1")])
        wp_dup = meter_work_package([t_dup1, t_dup2])
        self.assertEqual(wp_dup["observed_token_usage"]["input_tokens"], 100)
        self.assertTrue(any("duplicate_source_sha256_deduplicated" in w for w in wp_dup["observed_token_usage"]["overlap_warnings"]))

        # Keyed usage mismatch -> exclude all + warning
        t_mm = _make_ir_trace(token_records=[
            _pc_rec(100, 10, rid="r1", tid="t1"),
            _pc_rec(150, 10, rid="r1", tid="t1"),
        ], turn_lifecycle=[_lc("turn_completed", tid="t1")])
        m_mm = meter_trace(t_mm)
        self.assertEqual(m_mm["status"], "unknown")
        self.assertIn("conflicting_response_id_usage", m_mm["reasons"])
        self.assertTrue(m_mm["overlap_warnings"])

        # Keyed invalid occurrence blocks valid occurrence with same rid
        t_inv = _make_ir_trace(token_records=[
            _pc_rec(100, 10, rid="r1", tid="t1"),
            _pc_rec(100, 10, cache=999, rid="r1", tid="t1"),
        ], turn_lifecycle=[_lc("turn_completed", tid="t1")])
        m_inv = meter_trace(t_inv)
        self.assertEqual(m_inv["status"], "unknown")
        self.assertIn("invalid_usage_payload", m_inv["reasons"])

        # Keyed valid + missing timestamp under active window -> conflict
        t_ts_conf = _make_ir_trace(token_records=[
            _pc_rec(100, 10, ts="2026-12-18T10:01:00Z", rid="r1", tid="t1"),
            _pc_rec(100, 10, ts=None, rid="r1", tid="t1"),
        ], turn_lifecycle=[_lc("turn_completed", ts="2026-12-18T10:01:00Z", tid="t1")])
        m_tsc = meter_trace(t_ts_conf, window_start="2026-12-18T10:00:00Z", window_end="2026-12-18T10:05:00Z")
        self.assertEqual(m_tsc["status"], "unknown")
        self.assertIn("conflicting_or_missing_duplicate_timestamp", m_tsc["reasons"])

        # Cross-provider isolation when two harnesses share raw_session_id
        t_codex = _make_ir_trace(sid="shared-sid", harness="codex", sha="a" * 64, token_records=[_pc_rec(100, 10, rid="r1", tid="t1")], turn_lifecycle=[_lc("turn_completed", tid="t1")])
        t_agy = _make_ir_trace(sid="shared-sid", harness="antigravity", sha="b" * 64, token_records=[_pc_rec(200, 20, rid="r1", tid="t1")], turn_lifecycle=[_lc("turn_completed", tid="t1")])
        wp_iso = meter_work_package([t_codex, t_agy])
        self.assertEqual(wp_iso["token_usage_deduplicated_by_provider"]["codex"]["input_tokens"], 100)
        self.assertEqual(wp_iso["token_usage_deduplicated_by_provider"]["antigravity"]["input_tokens"], 200)
        self.assertEqual(wp_iso["observed_token_usage"]["status"], "unknown")
        self.assertIn("multiple_providers_not_summed", wp_iso["observed_token_usage"]["reasons"])

        # Unkeyed single-trace NOT collapsed onto None vs cross-trace same-session excluded
        t_uk_single = _make_ir_trace(token_records=[
            _pc_rec(100, 10, rid=None, tid="t1"),
            _pc_rec(100, 10, rid=None, tid="t2"),
        ], turn_lifecycle=[_lc("turn_completed", tid="t1"), _lc("turn_completed", tid="t2")])
        self.assertEqual(meter_trace(t_uk_single)["input_tokens"], 200)

        t_uk_a = _make_ir_trace(sid="s-uk", sha="c" * 64, token_records=[_pc_rec(100, 10, rid=None, tid="t1")], turn_lifecycle=[_lc("turn_completed", tid="t1")])
        t_uk_b = _make_ir_trace(sid="s-uk", sha="d" * 64, token_records=[_pc_rec(150, 15, rid=None, tid="t2")], turn_lifecycle=[_lc("turn_completed", tid="t2")])
        wp_uk = meter_work_package([t_uk_a, t_uk_b])
        self.assertEqual(wp_uk["observed_token_usage"]["status"], "unknown")
        self.assertIn("unkeyed_cross_trace_same_session_overlap", wp_uk["observed_token_usage"]["reasons"])

    def test_cumulative_reset_provenance_window_guard_and_strict_subset_algebra(self) -> None:
        # Non-boolean reset_proven="false" must NOT be treated as True
        t_str_reset = _make_ir_trace(token_records=[
            _cum_rec(2000, 200, tid="t1"),
            _cum_rec(400, 40, tid="t2", reset_proven="false"),
        ], turn_lifecycle=[_lc("turn_completed", tid="t1"), _lc("turn_completed", tid="t2")])
        m_sr = meter_trace(t_str_reset)
        self.assertEqual(m_sr["status"], "unknown")
        self.assertIn("unproven_counter_reset", m_sr["reasons"])

        # Proven reset: 2000 -> 400 (reset_proven=True) stitches to 2400; keyed duplicate post-reset still 2400
        t_ok_reset = _make_ir_trace(token_records=[
            _cum_rec(2000, 200, rid="c1", tid="t1"),
            _cum_rec(400, 40, rid="c2", tid="t2", reset_proven=True),
            _cum_rec(400, 40, rid="c2", tid="t2", reset_proven=True),
        ], turn_lifecycle=[_lc("turn_completed", tid="t1"), _lc("turn_completed", tid="t2")])
        m_or = meter_trace(t_ok_reset)
        self.assertEqual((m_or["status"], m_or["input_tokens"], m_or["output_tokens"]), ("observed", 2400, 240))

        # Unkeyed equal-count repeat with reset_proven=True -> fail closed ambiguous_cumulative_reset_repeat
        t_amb = _make_ir_trace(token_records=[
            _cum_rec(2000, 200, rid=None, tid="t1"),
            _cum_rec(2000, 200, rid=None, tid="t2", reset_proven=True),
        ], turn_lifecycle=[_lc("turn_completed", tid="t1"), _lc("turn_completed", tid="t2")])
        m_amb = meter_trace(t_amb)
        self.assertEqual(m_amb["status"], "unknown")
        self.assertIn("ambiguous_cumulative_reset_repeat", m_amb["reasons"])

        # Cross-trace cumulative chronological ordering vs missing timestamp fail-closed
        tc1 = _make_ir_trace(sid="sc", sha="1" * 64, token_records=[_cum_rec(400, 40, ts="2026-12-18T10:02:00Z", tid="t2", reset_proven=True)], turn_lifecycle=[_lc("turn_completed", tid="t2")])
        tc2 = _make_ir_trace(sid="sc", sha="2" * 64, token_records=[_cum_rec(2000, 200, ts="2026-12-18T10:01:00Z", tid="t1")], turn_lifecycle=[_lc("turn_completed", tid="t1")])
        self.assertEqual(meter_work_package([tc1, tc2])["observed_token_usage"]["input_tokens"], 2400)
        tc_nots = _make_ir_trace(sid="sc", sha="3" * 64, token_records=[_cum_rec(2000, 200, ts=None, tid="t1")], turn_lifecycle=[_lc("turn_completed", tid="t1")])
        wp_nots = meter_work_package([tc1, tc_nots])
        self.assertEqual(wp_nots["observed_token_usage"]["status"], "unknown")
        self.assertIn("unorderable_cross_trace_cumulative_snapshots", wp_nots["observed_token_usage"]["reasons"])

        # Cumulative-only & terminal_summary under ANY active window -> unknown
        m_cw = meter_trace(t_ok_reset, window_start="2026-12-18T10:00:00Z")
        self.assertEqual(m_cw["status"], "unknown")
        self.assertIn("cumulative_only_unsliceable_under_window", m_cw["reasons"])
        t_ts = _make_ir_trace(token_records=[_ts_rec(100, 10)], turn_lifecycle=[_lc("stream_result", status="SUCCESS")])
        m_tsw = meter_trace(t_ts, window_end="2026-12-18T10:10:00Z")
        self.assertEqual(m_tsw["status"], "unknown")
        self.assertIn("terminal_summary_unsliceable_under_window", m_tsw["reasons"])

        # Strict subset (cache_read > input, reasoning > output) & all-or-None optional algebra
        t_bad_sub = _make_ir_trace(token_records=[
            _pc_rec(100, 50, cache=101, rid="b1", tid="t1"),
            _pc_rec(100, 50, reasoning=51, rid="b2", tid="t2"),
        ], turn_lifecycle=[_lc("turn_completed", tid="t1"), _lc("turn_completed", tid="t2")])
        m_bs = meter_trace(t_bad_sub)
        self.assertEqual(m_bs["status"], "unknown")
        self.assertIn("invalid_usage_payload:cache_read_exceeds_input", m_bs["reasons"])
        self.assertIn("invalid_usage_payload:reasoning_exceeds_output", m_bs["reasons"])

        t_opt = _make_ir_trace(token_records=[
            _pc_rec(100, 50, cache=40, reasoning=10, rid="o1", tid="t1"),
            _pc_rec(200, 60, cache=80, reasoning=None, rid="o2", tid="t2"),
        ], turn_lifecycle=[_lc("turn_completed", tid="t1"), _lc("turn_completed", tid="t2")])
        m_opt = meter_trace(t_opt)
        self.assertEqual((m_opt["input_tokens"], m_opt["output_tokens"], m_opt["cache_read_tokens"], m_opt["reasoning_output_tokens"]), (300, 110, 120, None))

    def test_parent_child_inheritance_proven_vs_unproven_and_invalid_child(self) -> None:
        parent = _make_ir_trace(sid="p1", sha="a" * 64, token_records=[_pc_rec(100, 10, rid="shared-r", tid="t1")], turn_lifecycle=[_lc("turn_completed", tid="t1")])
        # 1. Proven via session.parent_session_id
        child_sess = _make_ir_trace(
            sid="c1", sha="b" * 64, session_extra={"parent_session_id": "p1"},
            token_records=[_pc_rec(100, 10, rid="shared-r", tid="t1"), _pc_rec(50, 5, rid="child-r", tid="t2")],
            turn_lifecycle=[_lc("turn_completed", tid="t1"), _lc("turn_completed", tid="t2")],
        )
        wp_p1 = meter_work_package([parent, child_sess])
        self.assertEqual((wp_p1["observed_token_usage"]["status"], wp_p1["observed_token_usage"]["input_tokens"]), ("observed", 150))

        # 2. Proven via record-only inherited_from_session_id
        child_rec = _make_ir_trace(
            sid="c2", sha="c" * 64,
            token_records=[_pc_rec(100, 10, rid="shared-r", tid="t1", extra={"inherited_from_session_id": "p1"})],
            turn_lifecycle=[_lc("turn_completed", tid="t1")],
        )
        wp_p2 = meter_work_package([parent, child_rec])
        self.assertEqual((wp_p2["observed_token_usage"]["status"], wp_p2["observed_token_usage"]["input_tokens"]), ("observed", 100))

        # 3. Unproven cross-session duplicate rid -> excluded from WP meter + warning
        stranger = _make_ir_trace(sid="x1", sha="d" * 64, token_records=[_pc_rec(100, 10, rid="shared-r", tid="t1")], turn_lifecycle=[_lc("turn_completed", tid="t1")])
        wp_unp = meter_work_package([parent, stranger])
        self.assertEqual(wp_unp["observed_token_usage"]["status"], "unknown")
        self.assertIn("unproven_cross_session_response_id_overlap", wp_unp["observed_token_usage"]["reasons"])

        # 4. Child has invalid usage on parent's rid -> blocks parent too!
        bad_child = _make_ir_trace(
            sid="c3", sha="e" * 64, session_extra={"parent_session_id": "p1"},
            token_records=[{"record_kind": "per_call_usage", "source_type": "x", "usage_valid": False, "usage_invalid_reasons": ["usage_not_a_dict"], "response_id": "shared-r", "timestamp_utc": "2026-12-18T10:01:00Z", "turn_id": "t1"}],
            turn_lifecycle=[_lc("turn_completed", tid="t1")],
        )
        wp_badc = meter_work_package([parent, bad_child])
        self.assertEqual(wp_badc["observed_token_usage"]["status"], "unknown")
        self.assertIn("unproven_cross_session_response_id_overlap", wp_badc["observed_token_usage"]["reasons"])

    # --- 5. Unified turn coverage & full 5-row mixed-accounting WP matrix ---

    def test_unified_turn_coverage_and_all_five_wp_matrix_rows(self) -> None:
        # Started/unfinished in-window turn_started(t2) + multi-call Turn 1 cannot mask uninstrumented Turn 2
        tr_cov = _make_ir_trace(
            token_records=[
                _pc_rec(100, 10, ts="2026-12-18T10:01:00Z", rid="r1", tid="t1"),
                _pc_rec(150, 15, ts="2026-12-18T10:01:30Z", rid="r2", tid="t1"),
            ],
            turn_lifecycle=[
                _lc("turn_started", ts="2026-12-18T10:00:30Z", tid="t1"),
                _lc("turn_completed", ts="2026-12-18T10:02:00Z", tid="t1"),
                _lc("turn_started", ts="2026-12-18T10:03:00Z", tid="t2"),
            ],
        )
        m_full = meter_trace(tr_cov)
        self.assertEqual((m_full["status"], m_full["turns_with_usage"], m_full["turns_total"], m_full["coverage_ratio"]), ("partial", 1, 2, 0.5))
        # Valid 1-turn window subset [10:00, 10:02:30) stays observed (1/1, 1.0)!
        m_sub = meter_trace(tr_cov, window_start="2026-12-18T10:00:00Z", window_end="2026-12-18T10:02:30Z")
        self.assertEqual((m_sub["status"], m_sub["turns_with_usage"], m_sub["turns_total"], m_sub["coverage_ratio"]), ("observed", 1, 1, 1.0))

        # Shared-session distinct-SHA WP turn dedup
        sh1 = _make_ir_trace(sid="sh", sha="1" * 64, token_records=[_pc_rec(100, 10, rid="r1", tid="t1")], turn_lifecycle=[_lc("turn_completed", tid="t1")])
        sh2 = _make_ir_trace(sid="sh", sha="2" * 64, token_records=[_pc_rec(100, 10, rid="r1", tid="t1")], turn_lifecycle=[_lc("turn_completed", tid="t1")])
        wp_sh = meter_work_package([sh1, sh2])
        self.assertEqual((wp_sh["observed_token_usage"]["turns_with_usage"], wp_sh["observed_token_usage"]["turns_total"]), (1, 1))

        # Build reusable provider-group session fixtures (codex) for all 5 matrix rows
        s_pc = _make_ir_trace(sid="s-pc", sha="a" * 64, token_records=[_pc_rec(100, 10, rid="rp1", tid="t1")], turn_lifecycle=[_lc("turn_completed", tid="t1")])
        s_ts = _make_ir_trace(sid="s-ts", sha="b" * 64, token_records=[_ts_rec(500, 50, tidx=2)], turn_lifecycle=[_lc("stream_result", tidx=2, status="SUCCESS")])
        s_cum = _make_ir_trace(sid="s-cum", sha="c" * 64, token_records=[_cum_rec(800, 80, tid="t1")], turn_lifecycle=[_lc("turn_completed", tid="t1")])
        s_unk = _make_ir_trace(sid="s-unk", sha="d" * 64, token_records=[], turn_lifecycle=[_lc("turn_completed", tid="t1")])

        # Row 1a: per_call + terminal_summary -> ONLY per_call summed (100, never 600), partial, 1/3 turns!
        r1a = meter_work_package([s_pc, s_ts])["observed_token_usage"]
        self.assertEqual((r1a["status"], r1a["accounting"], r1a["input_tokens"], r1a["turns_with_usage"], r1a["turns_total"]),
                         ("partial", "deduplicated_wp_per_call_usage", 100, 1, 3))
        self.assertIn("mixed_accounting_sources_in_provider_group", r1a["reasons"])

        # Row 1b: per_call + cumulative_only -> ONLY per_call summed (100), partial, 1/2 turns
        r1b = meter_work_package([s_pc, s_cum])["observed_token_usage"]
        self.assertEqual((r1b["status"], r1b["input_tokens"], r1b["turns_with_usage"], r1b["turns_total"]), ("partial", 100, 1, 2))

        # Row 1c: per_call + unknown -> ONLY per_call summed (100), partial, 1/2 turns
        r1c = meter_work_package([s_pc, s_unk])["observed_token_usage"]
        self.assertEqual((r1c["status"], r1c["input_tokens"], r1c["turns_with_usage"], r1c["turns_total"]), ("partial", 100, 1, 2))
        self.assertIn("uninstrumented_sessions_in_provider_group", r1c["reasons"])

        # Row 2: terminal_summary + unknown -> unwindowed partial (500, 2/3), windowed unknown
        r2 = meter_work_package([s_ts, s_unk])["observed_token_usage"]
        self.assertEqual((r2["status"], r2["accounting"], r2["input_tokens"], r2["turns_with_usage"], r2["turns_total"]),
                         ("partial", "sum_of_terminal_result_summaries", 500, 2, 3))
        r2w = meter_work_package([s_ts, s_unk], window_start="2026-12-18T10:00:00Z")["observed_token_usage"]
        self.assertEqual(r2w["status"], "unknown")
        self.assertIn("terminal_summary_unsliceable_under_window", r2w["reasons"])

        # Row 3: cumulative_only + unknown -> unwindowed partial (800, 1/2), windowed unknown
        r3 = meter_work_package([s_cum, s_unk])["observed_token_usage"]
        self.assertEqual((r3["status"], r3["accounting"], r3["input_tokens"], r3["turns_with_usage"], r3["turns_total"]),
                         ("partial", "sum_of_cumulative_session_totals", 800, 1, 2))
        r3w = meter_work_package([s_cum, s_unk], window_start="2026-12-18T10:00:00Z")["observed_token_usage"]
        self.assertEqual(r3w["status"], "unknown")
        self.assertIn("cumulative_only_unsliceable_under_window", r3w["reasons"])

        # Row 4: terminal_summary + cumulative_only (zero per_call) -> unknown (never mix!)
        r4 = meter_work_package([s_ts, s_cum])["observed_token_usage"]
        self.assertEqual((r4["status"], r4["input_tokens"], r4["turns_with_usage"], r4["turns_total"]), ("unknown", None, 0, 3))
        self.assertIn("incompatible_non_per_call_accounting_sources", r4["reasons"])

        # Row 5: all unknown
        r5 = meter_work_package([s_unk])["observed_token_usage"]
        self.assertEqual((r5["status"], r5["input_tokens"], r5["turns_with_usage"], r5["turns_total"]), ("unknown", None, 0, 1))

        # Legacy shallow copy parity for Row 1a
        leg_pc = {k: v for k, v in s_pc.items() if k != "token_records"}
        leg_pc["session"] = {**s_pc["session"], "token_usage": {"status": "observed", "accounting": "sum_of_per_turn_usage", "input_tokens": 100, "output_tokens": 10, "turns_with_usage": 1, "turns_total": 1}}
        leg_ts = {k: v for k, v in s_ts.items() if k != "token_records"}
        leg_ts["session"] = {**s_ts["session"], "token_usage": {"status": "observed", "accounting": "terminal_result_summary", "input_tokens": 500, "output_tokens": 50, "turns_with_usage": 2, "turns_total": 2}}
        r1a_leg = meter_work_package([leg_pc, leg_ts])["observed_token_usage"]
        self.assertEqual((r1a_leg["status"], r1a_leg["input_tokens"], r1a_leg["turns_with_usage"], r1a_leg["turns_total"]), ("partial", 100, 1, 3))

    # --- 6. Sidecar isolation, cumulative_reference, aggregate_reports, CLI & --redact-paths ---

    def test_sidecar_isolation_and_single_primary_cumulative_reference_parity(self) -> None:
        primary = _make_ir_trace(
            sid="prim-1", sha="a" * 64,
            token_records=[
                _pc_rec(100, 10, ts="2026-12-18T10:01:00Z", rid="r1", tid="t1"),
                _cum_rec(100, 10, ts="2026-12-18T10:01:00Z", rid="r1", tid="t1"),
            ],
            turn_lifecycle=[_lc("turn_completed", ts="2026-12-18T10:01:00Z", tid="t1")],
        )
        sidecar = _make_ir_trace(
            sid="side-1", sha="b" * 64, session_extra={"session_role_hint": "auto_review_sidecar"},
            token_records=[_pc_rec(999, 99, ts="2026-12-18T10:02:00Z", rid="rs1", tid="t1")],
            turn_lifecycle=[_lc("turn_completed", ts="2026-12-18T10:02:00Z", tid="t1")],
        )

        # Standalone sidecar is metered normally
        standalone_sc = analyze_trace(sidecar, governance_mode="native_md")
        self.assertEqual(standalone_sc["observed"]["token_usage"]["input_tokens"], 999)

        # WP excludes sidecar from primary provider meter & propagates cumulative_reference (unwindowed & windowed)
        wp_unw = analyze_work_package([primary, sidecar], work_package_id="wp-sc", governance_mode="native_md")
        self.assertEqual(wp_unw["excluded_sidecar_sessions"], ["side-1"])
        prov_m = wp_unw["observed"]["token_usage_deduplicated_by_provider"]["codex"]
        self.assertEqual(prov_m["input_tokens"], 100)
        self.assertEqual(prov_m["cumulative_reference"]["input_tokens"], 100)
        self.assertEqual(wp_unw["observed"]["token_usage"], prov_m)
        md_unw = render_markdown_report(wp_unw)
        self.assertIn("cumulative_ref=(input=100", md_unw)
        self.assertIn("side-1", md_unw)

        wp_win = analyze_work_package([primary, sidecar], work_package_id="wp-sc", governance_mode="native_md",
                                      window_start="2026-12-18T10:00:00Z", window_end="2026-12-18T10:05:00Z")
        self.assertEqual(wp_win["observed"]["token_usage"]["cumulative_reference"]["status"], "unknown")
        self.assertIn("cumulative_ref=UNKNOWN(cumulative_only_unsliceable_under_window)", render_markdown_report(wp_win))

    def test_aggregate_reports_wp_preservation_uniform_window_and_overlap_matrix(self) -> None:
        t1 = _make_ir_trace(sid="s1", sha="1" * 64, token_records=[_pc_rec(100, 10, ts="2026-12-18T10:01:00Z", rid="r1", tid="t1")],
                            turn_lifecycle=[_lc("turn_completed", ts="2026-12-18T10:01:00Z", tid="t1")])
        t2 = _make_ir_trace(sid="s2", sha="2" * 64, harness="antigravity", fmt="agy_transcript",
                            token_records=[_pc_rec(200, 20, ts="2026-12-18T10:02:00Z", rid="r2", tid="t1")],
                            turn_lifecycle=[_lc("planner_done", ts="2026-12-18T10:02:00Z", tid="t1", status="DONE")])

        # 1. Distinct unwindowed -> 0 overlap warnings
        rep_a = analyze_trace(t1, governance_mode="native_md")
        rep_b = analyze_trace(t2, governance_mode="native_md")
        agg_distinct = aggregate_reports([rep_a, rep_b])
        self.assertEqual(agg_distinct["overlap_warnings"], [])
        self.assertEqual(len(agg_distinct["token_usage_by_session"]), 2)

        # 2. Same-session unwindowed -> warns
        self.assertTrue(detect_report_window_overlaps([rep_a, rep_a]))

        # 3. Active + inactive same-session -> warns
        rep_a_w1 = analyze_trace(t1, governance_mode="native_md", window_start="2026-12-18T10:00:00Z", window_end="2026-12-18T10:02:00Z")
        self.assertTrue(detect_report_window_overlaps([rep_a, rep_a_w1]))

        # 4. Contiguous half-open [10:00, 10:02) + [10:02, 10:04) -> 0 warnings!
        rep_a_w2 = analyze_trace(t1, governance_mode="native_md", window_start="2026-12-18T10:02:00Z", window_end="2026-12-18T10:04:00Z")
        self.assertEqual(detect_report_window_overlaps([rep_a_w1, rep_a_w2]), [])

        # 5. Overlapping & one-sided active -> warns
        rep_a_ov = analyze_trace(t1, governance_mode="native_md", window_start="2026-12-18T10:01:00Z", window_end="2026-12-18T10:03:00Z")
        rep_a_open = analyze_trace(t1, governance_mode="native_md", window_start="2026-12-18T10:01:00Z")
        self.assertTrue(detect_report_window_overlaps([rep_a_w1, rep_a_ov]))
        self.assertTrue(detect_report_window_overlaps([rep_a_w1, rep_a_open]))

        # 6. WP preservation + uniform workflow_event_window + Markdown parity
        wp1 = analyze_work_package([t1], work_package_id="wp-1", governance_mode="native_md",
                                   window_start="2026-12-18T10:00:00Z", window_end="2026-12-18T10:05:00Z")
        wp2 = analyze_work_package([t2], work_package_id="wp-2", governance_mode="native_md",
                                   window_start="2026-12-18T10:00:00Z", window_end="2026-12-18T10:05:00Z")
        agg_wp = aggregate_reports([wp1, wp2])
        self.assertEqual(len(agg_wp["wp_token_meters"]), 2)
        self.assertEqual(agg_wp["workflow_event_window"]["windowed_terminal_status"], "completed")
        md = render_markdown_report(agg_wp)
        self.assertIn("Preserved WP Provider Meters (`wp-1`)", md)
        self.assertIn("windowed_terminal_status=completed", md)

    def test_cli_analyze_window_and_redact_paths_parity_and_preredacted_fail_closed(self) -> None:
        fake_home = self.tmp / "fake_home_secret_user"
        fake_home.mkdir()
        rollout = fake_home / "rollout-cli.jsonl"
        _build_cutoff_rollout(rollout, sid="codex-cli-1")
        # Inject home path into trace cwd/command to verify --redact-paths scrubs it
        txt = rollout.read_text(encoding="utf-8").replace("/tmp/ws", str(fake_home / "repo"))
        rollout.write_text(txt, encoding="utf-8")

        env = {**os.environ, "HOME": str(fake_home)}
        env.pop("AGC_HOME", None)
        env.pop("CODEX_HOME", None)

        cmd_json = [
            sys.executable, "-m", "agc_core", "analyze",
            "--input", str(rollout), "--governance-mode", "native_md",
            "--window-start", "2026-12-18T10:00:00Z", "--window-end", "2026-12-18T10:05:00Z",
            "--redact-paths", "--output-format", "json",
        ]
        res_j = subprocess.run(cmd_json, cwd=REPO_ROOT, env=env, capture_output=True, text=True, check=False)
        self.assertEqual(res_j.returncode, 0, msg=res_j.stderr)
        self.assertNotIn(str(fake_home), res_j.stdout)
        rep = json.loads(res_j.stdout)
        self.assertIn("<HOME>", res_j.stdout)
        self.assertEqual(rep["observed"]["token_usage"]["input_tokens"], 100)
        self.assertEqual(rep["workflow_event_window"]["windowed_terminal_status"], "completed")

        cmd_md = [*cmd_json[:-2], "--output-format", "markdown"]
        res_m = subprocess.run(cmd_md, cwd=REPO_ROOT, env=env, capture_output=True, text=True, check=False)
        self.assertEqual(res_m.returncode, 0, msg=res_m.stderr)
        self.assertNotIn(str(fake_home), res_m.stdout)
        self.assertIn("windowed_terminal_status=completed", res_m.stdout)
        self.assertIn("input=100", res_m.stdout)

        # Pre-redacted trace fails closed
        redacted_tr = redact_trace_payload(load_trace(rollout))
        redacted_path = self.tmp / "redacted_trace.json"
        redacted_path.write_text(json.dumps(redacted_tr), encoding="utf-8")
        res_red = subprocess.run(
            [sys.executable, "-m", "agc_core", "analyze", "--input", str(redacted_path), "--output-format", "json"],
            cwd=REPO_ROOT, env=env, capture_output=True, text=True, check=False,
        )
        self.assertNotEqual(res_red.returncode, 0)
        self.assertIn("PRE_REDACTED_INPUT", res_red.stdout + res_red.stderr)

    def test_prepr_r1_regressions_fallback_sha_terminal_summary_sticky_error_and_utc_norm(self) -> None:
        # 1. No-explicit-SHA in-memory WP inputs with identical session/events but conflicting token_records must NOT falsely dedup!
        no_sha_a = _make_ir_trace(
            sid="s-nosha", sha=None,
            token_records=[_pc_rec(100, 10, rid="r-conf", tid="t1")],
            turn_lifecycle=[_lc("turn_completed", tid="t1")],
        )
        no_sha_b = _make_ir_trace(
            sid="s-nosha", sha=None,
            token_records=[_pc_rec(999, 10, rid="r-conf", tid="t1")],
            turn_lifecycle=[_lc("turn_completed", tid="t1")],
        )
        self.assertNotEqual(normalize_trace_ir(no_sha_a)["source"]["sha256"], normalize_trace_ir(no_sha_b)["source"]["sha256"])
        wp_nosha = meter_work_package([no_sha_a, no_sha_b])
        self.assertEqual(wp_nosha["observed_token_usage"]["status"], "unknown")
        self.assertIn("conflicting_response_id_usage", wp_nosha["observed_token_usage"]["reasons"])
        self.assertTrue(wp_nosha["observed_token_usage"]["overlap_warnings"])

        # 2. Shared-session distinct-SHA terminal_summary captures must NOT double-count (100+100 != 200); fail closed!
        ts_cap1 = _make_ir_trace(sid="s-ts-dup", sha="a" * 64, harness="antigravity", fmt="agy_stream_json",
                                 token_records=[_ts_rec(100, 10, tidx=1)], turn_lifecycle=[_lc("stream_result", tidx=1, status="SUCCESS")])
        ts_cap2 = _make_ir_trace(sid="s-ts-dup", sha="b" * 64, harness="antigravity", fmt="agy_stream_json",
                                 token_records=[_ts_rec(100, 10, tidx=1)], turn_lifecycle=[_lc("stream_result", tidx=1, status="SUCCESS")])
        wp_ts_amb = meter_work_package([ts_cap1, ts_cap2])["observed_token_usage"]
        self.assertEqual(wp_ts_amb["status"], "unknown")
        self.assertIsNone(wp_ts_amb["input_tokens"])
        self.assertIn("ambiguous_multi_capture_terminal_summary", wp_ts_amb["reasons"])
        self.assertTrue(any("ambiguous_terminal_summary:s-ts-dup" in w for w in wp_ts_amb["overlap_warnings"]))

        # Conflicting shared-session terminal_summary captures (100 vs 150) + another valid session -> partial (200 only!)
        ts_cap_conf = _make_ir_trace(sid="s-ts-dup", sha="c" * 64, harness="antigravity", fmt="agy_stream_json",
                                     token_records=[_ts_rec(150, 15, tidx=1)], turn_lifecycle=[_lc("stream_result", tidx=1, status="SUCCESS")])
        ts_other = _make_ir_trace(sid="s-ts-ok", sha="d" * 64, harness="antigravity", fmt="agy_stream_json",
                                  token_records=[_ts_rec(200, 20, tidx=1)], turn_lifecycle=[_lc("stream_result", tidx=1, status="SUCCESS")])
        wp_ts_part = meter_work_package([ts_cap1, ts_cap_conf, ts_other])["observed_token_usage"]
        self.assertEqual((wp_ts_part["status"], wp_ts_part["input_tokens"], wp_ts_part["turns_with_usage"], wp_ts_part["turns_total"]),
                         ("partial", 200, 1, 2))
        self.assertIn("conflicting_terminal_summary_for_session", wp_ts_part["reasons"])

        # Two distinct raw_session_ids with valid terminal_summary sum cleanly -> 300, observed!
        wp_ts_two = meter_work_package([ts_cap1, ts_other])["observed_token_usage"]
        self.assertEqual((wp_ts_two["status"], wp_ts_two["accounting"], wp_ts_two["input_tokens"], wp_ts_two["turns_with_usage"], wp_ts_two["turns_total"]),
                         ("observed", "sum_of_terminal_result_summaries", 300, 2, 2))

        # 3. Earlier agy_transcript planner ERROR followed by later DONE -> BOTH unwindowed & windowed report failed!
        p_err = self.tmp / "tr-err-then-done.jsonl"
        _write_jsonl(p_err, [
            {"type": "PLANNER_RESPONSE", "step_index": 1, "created_at": "2026-12-18T10:00:00Z", "status": "ERROR", "content": "boom"},
            {"type": "PLANNER_RESPONSE", "step_index": 2, "created_at": "2026-12-18T10:01:00Z", "status": "DONE", "content": "recovered"},
        ])
        tr_err = load_trace(p_err)
        self.assertEqual(tr_err["session"]["terminal_status"], "failed")
        _, meta_err = project_workflow_window(tr_err, parse_window_bounds("2026-12-18T09:59:00Z", "2026-12-18T10:05:00Z"))
        self.assertEqual(meta_err["windowed_terminal_status"], "failed")

        # 4. Semantically equivalent UTC windows (Z vs +08:00) emit canonical UTC ISO strings & build uniform aggregate window!
        t_z = _make_ir_trace(sid="s-z", sha="1" * 64, token_records=[_pc_rec(100, 10, ts="2026-12-18T10:01:00Z", rid="rz", tid="t1")],
                             turn_lifecycle=[_lc("turn_completed", ts="2026-12-18T10:01:00Z", tid="t1")])
        t_off = _make_ir_trace(sid="s-off", sha="2" * 64, token_records=[_pc_rec(200, 20, ts="2026-12-18T10:02:00Z", rid="ro", tid="t1")],
                               turn_lifecycle=[_lc("turn_completed", ts="2026-12-18T10:02:00Z", tid="t1")])
        rep_z = analyze_trace(t_z, governance_mode="native_md", window_start="2026-12-18T10:00:00Z", window_end="2026-12-18T10:05:00Z")
        rep_off = analyze_trace(t_off, governance_mode="native_md", window_start="2026-12-18T18:00:00+08:00", window_end="2026-12-18T18:05:00+08:00")
        self.assertEqual(rep_off["workflow_event_window"]["window_start"], "2026-12-18T10:00:00Z")
        self.assertEqual(rep_off["workflow_event_window"]["window_end"], "2026-12-18T10:05:00Z")
        agg_eq = aggregate_reports([rep_z, rep_off])
        self.assertIsNotNone(agg_eq["workflow_event_window"])
        self.assertEqual(agg_eq["workflow_event_window"]["window_start"], "2026-12-18T10:00:00Z")
        self.assertEqual(agg_eq["workflow_event_window"]["window_end"], "2026-12-18T10:05:00Z")
        self.assertEqual(agg_eq["workflow_event_window"]["windowed_terminal_status"], "completed")

    def test_carried_forward_cyclic_lineage_self_loop_external_cycle_and_deep_chain(self) -> None:
        # 1. Self-loop (B -> {A, B}) must be excluded as unproven
        t_a = _make_ir_trace(
            sid="s-root", sha="1" * 64,
            token_records=[_pc_rec(100, 10, rid="rid-self", tid="t1")],
            turn_lifecycle=[_lc("turn_completed", tid="t1")],
        )
        t_b = _make_ir_trace(
            sid="s-self", sha="2" * 64,
            session_extra={"parent_session_id": "s-root", "forked_from_id": "s-self"},
            token_records=[_pc_rec(100, 10, rid="rid-self", tid="t1")],
            turn_lifecycle=[_lc("turn_completed", tid="t1")],
        )
        wp_self = meter_work_package([t_a, t_b])["observed_token_usage"]
        self.assertEqual(wp_self["status"], "unknown")
        self.assertIn("unproven_cross_session_response_id_overlap", wp_self["reasons"])
        self.assertTrue(any("rid-self" in w for w in wp_self["overlap_warnings"]))

        # 2. External cycle (B -> {A, C}, C -> {B}) where C is not in rid-ext group must be excluded as unproven
        t_ext_a = _make_ir_trace(
            sid="s-ext-a", sha="3" * 64,
            token_records=[_pc_rec(120, 12, rid="rid-ext", tid="t1")],
            turn_lifecycle=[_lc("turn_completed", tid="t1")],
        )
        t_ext_b = _make_ir_trace(
            sid="s-ext-b", sha="4" * 64,
            session_extra={"parent_session_id": "s-ext-a"},
            token_records=[_pc_rec(120, 12, rid="rid-ext", tid="t1", extra={"inherited_from_session_id": "s-ext-c"})],
            turn_lifecycle=[_lc("turn_completed", tid="t1")],
        )
        t_ext_c = _make_ir_trace(
            sid="s-ext-c", sha="5" * 64,
            session_extra={"parent_session_id": "s-ext-b"},
            token_records=[_pc_rec(50, 5, rid="rid-other", tid="t1")],
            turn_lifecycle=[_lc("turn_completed", tid="t1")],
        )
        wp_ext = meter_work_package([t_ext_a, t_ext_b, t_ext_c])["observed_token_usage"]
        self.assertEqual(wp_ext["status"], "partial")
        self.assertEqual(wp_ext["input_tokens"], 50)
        self.assertIn("unproven_cross_session_response_id_overlap", wp_ext["reasons"])
        self.assertTrue(any("rid-ext" in w for w in wp_ext["overlap_warnings"]))

        # 3. Deep acyclic chain (>= 1500 nodes) succeeds without RecursionError; deep cycle at end is rejected
        from agc_core.token_metering import _is_lineage_proven
        depth = 1600
        deep_edges: dict[str, set[str]] = {f"n{i}": {f"n{i - 1}"} for i in range(1, depth)}
        deep_edges["child"] = {f"n{depth - 1}"}
        self.assertEqual(_is_lineage_proven({f"n{depth - 1}", "child"}, deep_edges), f"n{depth - 1}")

        # Full end-to-end meter_work_package with 1550-node acyclic parent chain
        chain_traces = [
            _make_ir_trace(
                sid=f"c{i}", sha=f"{i:064x}",
                session_extra=({"parent_session_id": f"c{i - 1}"} if i > 0 else {}),
                token_records=[
                    _pc_rec(100, 10, rid="rid-deep", tid="t1")
                    if i in {1548, 1549}
                    else _pc_rec(1, 0, rid=f"rid-chain-{i}", tid="t1")
                ],
                turn_lifecycle=[_lc("turn_completed", tid="t1")],
            )
            for i in range(1550)
        ]
        wp_deep_ok = meter_work_package(chain_traces)["observed_token_usage"]
        self.assertEqual(wp_deep_ok["status"], "observed")
        self.assertEqual(wp_deep_ok["input_tokens"], 1548 + 100)
        self.assertNotIn("unproven_cross_session_response_id_overlap", wp_deep_ok["reasons"])

        # Adding a cycle at the deep end (c0 -> c1) must be detected iteratively without RecursionError
        chain_traces[0]["session"]["parent_session_id"] = "c1"
        wp_deep_cyc = meter_work_package(chain_traces)["observed_token_usage"]
        self.assertEqual(wp_deep_cyc["status"], "partial")
        self.assertEqual(wp_deep_cyc["input_tokens"], 1548)
        self.assertIn("unproven_cross_session_response_id_overlap", wp_deep_cyc["reasons"])

    def test_carried_forward_year_0001_utc_overflow_fails_closed(self) -> None:
        from agc_core.canonical_ir import classify_timestamp
        from agc_core.review_eval import parse_iso_utc
        from agc_core.token_metering import parse_utc_timestamp

        extreme_low = "0001-01-01T00:00:00+08:00"
        extreme_high = "9999-12-31T23:59:59-08:00"
        for ts in (extreme_low, extreme_high):
            self.assertIsNone(parse_utc_timestamp(ts))
            self.assertEqual(classify_timestamp(ts), (None, "invalid"))
            self.assertIsNone(parse_iso_utc(ts))
            with self.assertRaises(AgcBlockedError) as cm:
                parse_window_bounds(window_start=ts)
            self.assertEqual(cm.exception.reason, "INVALID_WINDOW_BOUNDARY")

        tr_overflow = _make_ir_trace(
            sid="s-ovf", sha="6" * 64,
            token_records=[_pc_rec(100, 10, ts=extreme_low, rid="r-ovf", tid="t1")],
            turn_lifecycle=[_lc("turn_completed", ts="2026-12-18T10:01:00Z", tid="t1")],
        )
        norm = normalize_trace_ir(tr_overflow)
        self.assertEqual(norm["token_records"][0]["timestamp_status"], "invalid")
        self.assertIsNone(norm["token_records"][0]["timestamp_utc"])
        rep = analyze_trace(
            tr_overflow, governance_mode="native_md",
            window_start="2026-12-18T10:00:00Z", window_end="2026-12-18T10:05:00Z",
        )
        self.assertEqual(rep["observed"]["token_usage"]["status"], "unknown")
        self.assertIn("missing_or_invalid_token_timestamp", rep["observed"]["token_usage"]["reasons"])

    def test_carried_forward_windowed_governance_version_and_unknown_file_change(self) -> None:
        # 1. Native agy_transcript: SKILL.md read happens AFTER window_end -> earlier window yields "unknown"
        skill_content = "---\nname: agc-integration\nversion: 0.3.1\n---\n"
        tr_path = self.tmp / "late_gov_read.jsonl"
        _write_jsonl(tr_path, [
            {
                "type": "PLANNER_RESPONSE", "step_index": 1, "created_at": "2026-12-18T10:01:00Z", "status": "DONE",
                "tool_calls": [{"id": "c1", "name": "read_file", "args": {"Path": "/tmp/ws/README.md"}}],
            },
            {"type": "GENERIC", "step_index": 2, "created_at": "2026-12-18T10:01:05Z", "status": "DONE", "content": "hello"},
            {
                "type": "PLANNER_RESPONSE", "step_index": 3, "created_at": "2026-12-18T10:04:00Z", "status": "DONE",
                "tool_calls": [{"id": "c2", "name": "read_file", "args": {"Path": "/tmp/ws/agc-integration/SKILL.md"}}],
            },
            {"type": "GENERIC", "step_index": 4, "created_at": "2026-12-18T10:06:00Z", "status": "DONE", "content": skill_content},
        ])
        tr = load_trace(tr_path)
        self.assertEqual(tr["session"]["governance_version"], "0.3.1")
        # Window before SKILL.md call
        proj_early, _ = project_workflow_window(tr, parse_window_bounds("2026-12-18T10:00:00Z", "2026-12-18T10:03:00Z"))
        self.assertEqual(proj_early["session"]["governance_version"], "unknown")
        # Window including SKILL.md call start (10:04) but BEFORE result completes (10:06) -> result scrubbed, still "unknown"
        proj_mid, meta_mid = project_workflow_window(tr, parse_window_bounds("2026-12-18T10:00:00Z", "2026-12-18T10:05:00Z"))
        self.assertEqual(meta_mid["late_results_scrubbed"], 1)
        self.assertEqual(proj_mid["session"]["governance_version"], "unknown")
        # Window including completed SKILL.md read (10:06) -> "0.3.1"
        proj_full, _ = project_workflow_window(tr, parse_window_bounds("2026-12-18T10:00:00Z", "2026-12-18T10:10:00Z"))
        self.assertEqual(proj_full["session"]["governance_version"], "0.3.1")

        # 2. Legacy canonical agc-trace/v1 with session.governance_version="9.9.9" & no observed_governance_version -> "unknown" in window
        legacy_gov = _make_ir_trace(
            sid="s-leg-gov", sha="7" * 64,
            events=[
                {
                    "event_id": "e1", "seq": 1, "session_id": "s-leg-gov", "harness": "codex",
                    "timestamp_utc": "2026-12-18T10:01:00Z", "event_type": "tool_call",
                    "tool_name": "read_file", "target_path": "/repo/a.py", "result_observed": True,
                },
                {
                    "event_id": "e2", "seq": 2, "session_id": "s-leg-gov", "harness": "codex",
                    "timestamp_utc": "2026-12-18T10:08:00Z", "event_type": "tool_call",
                    "tool_name": "write_file", "target_path": None, "result_observed": True,
                },
            ],
            turn_lifecycle=[_lc("turn_completed", ts="2026-12-18T10:02:00Z", tid="t1")],
        )
        legacy_gov["session"]["governance_version"] = "9.9.9"
        proj_leg, _ = project_workflow_window(legacy_gov, parse_window_bounds("2026-12-18T10:00:00Z", "2026-12-18T10:05:00Z"))
        self.assertEqual(proj_leg["session"]["governance_version"], "unknown")
        self.assertFalse(proj_leg["session"]["has_unknown_file_change"])
        proj_leg_late, _ = project_workflow_window(legacy_gov, parse_window_bounds("2026-12-18T10:00:00Z", "2026-12-18T10:10:00Z"))
        self.assertTrue(proj_leg_late["session"]["has_unknown_file_change"])


if __name__ == "__main__":
    unittest.main()
