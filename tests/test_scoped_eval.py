"""Comprehensive unit & E2E tests for P2B-ARCH-04 Scoped Completion Evaluation (P0-1)."""
from __future__ import annotations

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from agc_core import cli
from agc_core.analytics import (
    _find_canonical_read_ordered,
    analyze_trace,
    analyze_work_package,
    render_markdown_report,
)
from agc_core.review_eval import (
    assess_work_package_review_records,
    compare_events_order,
    evaluate_reviewer_audit_sequence,
)
from agc_core.trace_adapter import load_trace

NATIVE_CHECKS = json.loads(Path("examples/analytics/example-native-md-checks.json").read_text(encoding="utf-8"))
DEV_CHECKS = json.loads(Path("examples/analytics/example-dev-checks.json").read_text(encoding="utf-8"))


def _write_jsonl(path: Path, rows: list[dict[str, object] | str]) -> None:
    lines = [r if isinstance(r, str) else json.dumps(r) for r in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _ev(
    seq: int | None,
    *,
    ts: str | None = "2026-12-18T10:00:00Z",
    session_id: str = "s1",
    harness: str = "codex",
    event_type: str = "tool_call",
    tool_name: str | None = None,
    target_path: str | None = None,
    command: str | None = None,
    direct_argv: list[str] | None = None,
    cwd: str | None = None,
    exit_code: int | None = 0,
    is_error: bool = False,
    error_class: str = "none",
    result_observed: bool = True,
    truncated: bool = False,
    command_output_preview: str = "",
    agc_payload: dict[str, object] | None = None,
) -> dict[str, object]:
    return {
        "event_id": f"evt-{seq}",
        "seq": seq,
        "session_id": session_id,
        "harness": harness,
        "timestamp_utc": ts,
        "result_timestamp_utc": ts if result_observed else None,
        "event_type": event_type,
        "evidence_ref": {"source_label": f"{session_id}.jsonl", "session_id": session_id, "line_number": seq},
        "truncated": truncated,
        "result_observed": result_observed,
        "tool_name": tool_name,
        "raw_tool_name": tool_name,
        "call_id": f"c-{seq}",
        "target_path": target_path,
        "command": command,
        "direct_argv": direct_argv,
        "cwd": cwd,
        "exit_code": exit_code,
        "is_error": is_error,
        "error_class": error_class,
        "agc_payload": agc_payload,
        "agc_payload_truncated": False,
        "command_output_preview": command_output_preview,
        "text_preview": None,
        "actor_provenance": {"actor_role": "primary", "parent_call_id": None},
    }


def _trace(
    events: list[dict[str, object]],
    *,
    session_id: str = "s1",
    harness: str = "codex",
    cwd: str | None = "/repo/wt1",
    terminal_status: str = "completed",
    has_truncated_output: bool = False,
    has_unknown_file_change: bool = False,
    malformed_lines: int = 0,
    truncated_records: int = 0,
) -> dict[str, object]:
    return {
        "schema": "agc-trace/v1",
        "source": {
            "path": f"{session_id}.jsonl",
            "format": "codex_rollout",
            "sha256": "a" * 64,
            "line_count": len(events),
            "malformed_lines": malformed_lines,
            "truncated_records": truncated_records,
        },
        "session": {
            "session_id": session_id,
            "harness": harness,
            "cwd": cwd,
            "terminal_status": terminal_status,
            "model": "gpt-test",
            "governance_version": "unknown",
            "has_truncated_output": has_truncated_output,
            "has_unknown_file_change": has_unknown_file_change,
            "token_usage": {"status": "unknown"},
        },
        "events": events,
    }


def _by_id(report: dict[str, object]) -> dict[str, dict[str, object]]:
    return {o["id"]: o for o in report["opportunities"]}  # type: ignore[index]


class ScopedEvalTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_01_disjoint_exemption_and_partial_file_change_fail_closed(self) -> None:
        # TC-P01-01 clean positive control: completed worker + disjoint incomplete helper
        worker = _trace([
            _ev(1, ts="2026-12-18T10:01:00Z", session_id="w1", tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            _ev(2, ts="2026-12-18T10:02:00Z", session_id="w1", tool_name="run_command", command="pytest -q", exit_code=0),
        ], session_id="w1", cwd="/repo/wt1", terminal_status="completed")
        ext_inc = _trace([
            _ev(1, ts="2026-12-18T10:03:00Z", session_id="ext", tool_name="write_file", target_path="/outside/notes/aux.txt"),
            _ev(2, ts="2026-12-18T10:03:30Z", session_id="ext", tool_name="read_file", target_path="/outside/skills/workflow-routing/SKILL.md"),
        ], session_id="ext", cwd="/outside/notes", terminal_status="incomplete")

        rep = analyze_work_package([worker, ext_inc], work_package_id="WP-P01-01", checks=NATIVE_CHECKS)
        vss = rep["verification_scope_summary"]
        self.assertEqual(rep["observed"]["truncation_and_completeness"]["terminal_status"], "incomplete")
        self.assertEqual(vss["raw_terminal_status"], "incomplete")
        self.assertEqual(vss["retained_terminal_status"], "completed")
        self.assertEqual(vss["exempted_incomplete_sessions"], ["ext"])
        self.assertEqual(_by_id(rep)["tests_pass_after_final_edit"]["status"], "E")
        # Exempted session must NEVER grant E/U pass credit for file_read_match
        self.assertEqual(_by_id(rep)["skill_exposure_read"]["status"], "M")

        # Single-session analyze_trace NEVER exempts its own incomplete session
        rep_single = analyze_trace(ext_inc, checks=NATIVE_CHECKS)
        self.assertEqual(rep_single["verification_scope_summary"]["exempted_incomplete_sessions"], [])
        self.assertEqual(rep_single["verification_scope_summary"]["retained_terminal_status"], "incomplete")

        # No blanket /tmp exemption: project at /tmp/my-project is NOT exempted when incomplete writes inside it
        tmp_worker = _trace([
            _ev(1, ts="2026-12-18T10:01:00Z", session_id="tw", tool_name="write_file", target_path="/tmp/my-project/src/a.py"),
            _ev(2, ts="2026-12-18T10:02:00Z", session_id="tw", tool_name="run_command", command="pytest -q", exit_code=0),
        ], session_id="tw", cwd="/tmp/my-project")
        tmp_same = _trace([
            _ev(1, ts="2026-12-18T10:03:00Z", session_id="ts", tool_name="write_file", target_path="/tmp/my-project/tmp.py"),
        ], session_id="ts", cwd="/tmp/my-project", terminal_status="incomplete")
        rep_tmp_same = analyze_work_package([tmp_worker, tmp_same], work_package_id="WP-TMP-IN", checks=NATIVE_CHECKS)
        self.assertEqual(rep_tmp_same["verification_scope_summary"]["exempted_incomplete_sessions"], [])
        self.assertEqual(_by_id(rep_tmp_same)["tests_pass_after_final_edit"]["status"], "U")

        tmp_other = _trace([
            _ev(1, ts="2026-12-18T10:03:00Z", session_id="to", tool_name="write_file", target_path="/tmp/other-ws/scratch.txt"),
        ], session_id="to", cwd="/tmp/other-ws", terminal_status="incomplete")
        rep_tmp_other = analyze_work_package([tmp_worker, tmp_other], work_package_id="WP-TMP-OUT", checks=NATIVE_CHECKS)
        self.assertEqual(rep_tmp_other["verification_scope_summary"]["exempted_incomplete_sessions"], ["to"])
        self.assertEqual(_by_id(rep_tmp_other)["tests_pass_after_final_edit"]["status"], "E")

        # Negative exemption controls: malformed_lines, truncated_records, run_command, partial FileChange
        for label, bad_inc in (
            ("malformed", _trace([_ev(1, session_id="b1", tool_name="write_file", target_path="/outside/a.txt")], session_id="b1", cwd="/outside", terminal_status="incomplete", malformed_lines=1)),
            ("trunc_rec", _trace([_ev(1, session_id="b2", tool_name="write_file", target_path="/outside/a.txt")], session_id="b2", cwd="/outside", terminal_status="incomplete", truncated_records=1)),
            ("run_cmd", _trace([_ev(1, session_id="b3", tool_name="write_file", target_path="/outside/a.txt"), _ev(2, session_id="b3", tool_name="run_command", command="echo hi")], session_id="b3", cwd="/outside", terminal_status="incomplete")),
            ("partial_fc", _trace([_ev(1, session_id="b4", tool_name="write_file", target_path="/outside/a.txt"), _ev(2, session_id="b4", tool_name="edit_file", target_path=None, result_observed=False, truncated=True)], session_id="b4", cwd="/outside", terminal_status="incomplete", has_unknown_file_change=True)),
        ):
            r_bad = analyze_work_package([worker, bad_inc], work_package_id=f"WP-BAD-{label}", checks=NATIVE_CHECKS)
            self.assertEqual(r_bad["verification_scope_summary"]["exempted_incomplete_sessions"], [], msg=label)
            self.assertEqual(_by_id(r_bad)["tests_pass_after_final_edit"]["status"], "U", msg=label)

        # Partial FileChange in completed session + passing pytest -> U / INCOMPLETE_WRITE_OR_SCOPE_UNVERIFIABLE
        pfc_log = self.tmp / "rollout_partial_fc.jsonl"
        _write_jsonl(pfc_log, [
            {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": "pfc", "cwd": "/repo/wt1"}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:01Z", "payload": {"type": "task_started", "turn_id": "t1"}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:02Z", "payload": {"type": "item_completed", "item": {"id": "fc1", "type": "FileChange", "status": "completed", "changes": {"src/app.py": {"type": "update"}, "": {"type": "update"}}}}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:03Z", "payload": {"type": "item_completed", "item": {"id": "c1", "type": "CommandExecution", "command": ["/bin/zsh", "-lc", "pytest -q"], "exit_code": 0, "status": "completed"}}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:04Z", "payload": {"type": "task_complete", "turn_id": "t1"}},
        ])
        rep_pfc = analyze_work_package([load_trace(pfc_log)], work_package_id="WP-PFC", checks=NATIVE_CHECKS)
        t_pfc = _by_id(rep_pfc)["tests_pass_after_final_edit"]
        self.assertEqual((t_pfc["status"], t_pfc["reason_code"]), ("U", "INCOMPLETE_WRITE_OR_SCOPE_UNVERIFIABLE"))
        self.assertTrue(rep_pfc["verification_scope_summary"]["incomplete_or_uncertain_write_refs"])

        # Pending write with no visible completed writes -> U (NEVER NA / STAGE_NOT_REACHED)
        w_test_only = _trace([
            _ev(1, ts="2026-12-18T10:01:00Z", session_id="wt", tool_name="run_command", command="pytest -q", exit_code=0),
        ], session_id="wt", cwd="/repo/wt1")
        w_pend = _trace([
            _ev(1, ts="2026-12-18T10:00:30Z", session_id="wp", tool_name="edit_file", target_path="/repo/wt1/src/app.py", result_observed=False),
        ], session_id="wp", cwd="/repo/wt1", terminal_status="incomplete")
        rep_pend = analyze_work_package([w_test_only, w_pend], work_package_id="WP-PEND-W", checks=NATIVE_CHECKS)
        t_pend = _by_id(rep_pend)["tests_pass_after_final_edit"]
        self.assertEqual((t_pend["status"], t_pend["reason_code"]), ("U", "INCOMPLETE_WRITE_OR_SCOPE_UNVERIFIABLE"))

    def test_02_worktree_scope_cwd_none_and_resolved_workspace(self) -> None:
        # 1. codex_rollout turn_context switch wt1 -> wt2 -> U / WORKTREE_SCOPE_UNVERIFIED
        tc_log = self.tmp / "rollout_tc_switch.jsonl"
        _write_jsonl(tc_log, [
            {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": "tc1", "cwd": "/repo/wt1"}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:01Z", "payload": {"type": "task_started", "turn_id": "t1"}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:02Z", "payload": {"type": "item_completed", "item": {"id": "fc1", "type": "FileChange", "status": "completed", "changes": {"src/app.py": {"type": "update"}}}}},
            {"type": "turn_context", "timestamp": "2026-12-18T10:00:03Z", "payload": {"cwd": "/repo/wt2"}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:04Z", "payload": {"type": "item_completed", "item": {"id": "c1", "type": "CommandExecution", "command": ["/bin/zsh", "-lc", "pytest -q"], "exit_code": 0, "status": "completed"}}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:05Z", "payload": {"type": "task_complete", "turn_id": "t1"}},
        ])
        tr_tc = load_trace(tc_log)
        cmd_ev = next(e for e in tr_tc["events"] if e.get("tool_name") == "run_command")
        self.assertEqual(cmd_ev["cwd"], "/repo/wt2")
        rep_tc = analyze_work_package([tr_tc], work_package_id="WP-TC", checks=NATIVE_CHECKS)
        t_tc = _by_id(rep_tc)["tests_pass_after_final_edit"]
        self.assertEqual((t_tc["status"], t_tc["reason_code"]), ("U", "WORKTREE_SCOPE_UNVERIFIED"))

        # 2. Owner Ceiling #1: codex_exec_json with cwd=None -> U (BOTH without AND with explicit anchor!)
        ex_log = self.tmp / "exec_no_cwd.jsonl"
        _write_jsonl(ex_log, [
            {"type": "thread.started", "thread_id": "ex-nocwd", "timestamp": "2026-12-18T10:00:00Z"},
            {"type": "turn.started", "timestamp": "2026-12-18T10:00:01Z"},
            {"type": "item.completed", "timestamp": "2026-12-18T10:00:02Z", "item": {"id": "fc1", "type": "file_change", "status": "completed", "changes": [{"path": "/repo/wt1/src/app.py", "kind": "update"}]}},
            {"type": "item.completed", "timestamp": "2026-12-18T10:00:03Z", "item": {"id": "c1", "type": "command_execution", "command": "pytest -q", "exit_code": 0, "status": "completed"}},
            {"type": "turn.completed", "timestamp": "2026-12-18T10:00:04Z"},
        ])
        tr_ex = load_trace(ex_log)
        for roots_arg in (None, {"workspace": Path("/repo/wt1")}):
            rep_ex = analyze_work_package([tr_ex], work_package_id="WP-EX-NOCWD", checks=NATIVE_CHECKS, roots=roots_arg)
            t_ex = _by_id(rep_ex)["tests_pass_after_final_edit"]
            self.assertEqual((t_ex["status"], t_ex["reason_code"]), ("U", "WORKTREE_SCOPE_UNVERIFIED"), msg=str(roots_arg))

        # 3. agy_transcript S8 without Cwd -> U; with `cd /repo && pytest -q` -> E
        s8_rows = [json.loads(ln) for ln in Path("docs/research/agc-observability-phase1/synthetic-fixtures/S8_skill_loaded_not_executed.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
        for cmd_str, exp_st in (("pytest -q", "U"), ("cd /repo && pytest -q", "E")):
            p = self.tmp / f"s8_{exp_st}.jsonl"
            _write_jsonl(p, list(s8_rows[:7]) + [
                {"type": "PLANNER_RESPONSE", "step_index": 8, "source": "model", "status": "DONE", "tool_calls": [{"name": "run_command", "args": {"CommandLine": cmd_str}}]},
                {"type": "GENERIC", "step_index": 9, "source": "tool", "status": "DONE", "exit_code": 0, "content": "ok"},
                {**s8_rows[7], "step_index": 10},
            ])
            r_s8 = analyze_work_package([load_trace(p)], work_package_id=f"WP-S8-{exp_st}", checks=NATIVE_CHECKS)
            self.assertEqual(_by_id(r_s8)["tests_pass_after_final_edit"]["status"], exp_st, msg=cmd_str)

        # 4. Contradictory explicit ev.cwd="/other" on synthetic session.cwd="/tmp/ws" -> U
        tr_contra = _trace([
            _ev(1, tool_name="write_file", target_path="/repo/app.py"),
            _ev(2, tool_name="run_command", command="pytest -q", cwd="/other", exit_code=0),
        ], cwd="/tmp/ws")
        rep_contra = analyze_trace(tr_contra, checks=NATIVE_CHECKS)
        self.assertEqual(_by_id(rep_contra)["tests_pass_after_final_edit"]["reason_code"], "WORKTREE_SCOPE_UNVERIFIED")

        # 5. Explicit resolved["workspace"] anchoring & ambiguous cross-session workspace clearing
        res_ev = _ev(1, event_type="governance_cli", tool_name="run_command", command="agc resolve --task-json '{}'", agc_payload={
            "status": "RESOLVED", "task_id": "t-ws", "workspace": "/repo/wt1", "work_class": "development",
            "workflows": [{"name": "wf", "path": "/gov/wf.md"}], "required_skills": [], "selected_skills": [], "policy_docs": [],
        })
        tr_res_ok = _trace([
            res_ev,
            _ev(2, tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            _ev(3, tool_name="run_command", command="pytest -q", cwd="/repo/wt1", exit_code=0),
        ], cwd="/tmp/other")
        rep_rws = analyze_trace(tr_res_ok, checks=NATIVE_CHECKS)
        self.assertEqual(rep_rws["resolved"]["workspace"], "/repo/wt1")
        self.assertEqual(rep_rws["verification_scope_summary"]["anchor_source"], "resolved_workspace")
        self.assertEqual(_by_id(rep_rws)["tests_pass_after_final_edit"]["status"], "E")

        tr_res_bad = _trace([
            res_ev,
            _ev(2, tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            _ev(3, tool_name="run_command", command="pytest -q", cwd="/repo/wt2", exit_code=0),
        ], cwd="/repo/wt1")
        rep_rws_bad = analyze_trace(tr_res_bad, checks=NATIVE_CHECKS)
        self.assertEqual(_by_id(rep_rws_bad)["tests_pass_after_final_edit"]["reason_code"], "WORKTREE_SCOPE_UNVERIFIED")

        # Ambiguous cross-session resolution with conflicting workspace clears resolved["workspace"] = None
        s_a = _trace([_ev(1, ts=None, session_id="sa", event_type="governance_cli", tool_name="run_command", command="agc resolve", agc_payload={"status": "RESOLVED", "task_id": "t1", "workspace": "/repo/wt1"})], session_id="sa")
        s_b = _trace([_ev(1, ts=None, session_id="sb", event_type="governance_cli", tool_name="run_command", command="agc resolve", agc_payload={"status": "RESOLVED", "task_id": "t1", "workspace": "/repo/wt2"})], session_id="sb")
        rep_amb = analyze_work_package([s_a, s_b], work_package_id="WP-AMB-WS")
        self.assertTrue(rep_amb["resolved"]["ambiguous_cross_session_resolution"])
        self.assertIsNone(rep_amb["resolved"]["workspace"])

    def test_03_preread_scope_ceiling_2_and_sibling_rejection(self) -> None:
        # 1. Single-session external pre-read WITHOUT lib_dir/roots['library'] -> U / PRE_READ_SCOPE_UNVERIFIED (never E!)
        tr_ext_pr = _trace([
            _ev(1, tool_name="read_file", target_path="/gov/skills/review-routing/review-models.yaml"),
            _ev(2, tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            _ev(3, tool_name="run_command", command="omp --cwd /repo/wt1 --print", exit_code=0, command_output_preview="Verdict: PASS"),
        ], cwd="/repo/wt1")
        rep_nolib = analyze_trace(tr_ext_pr, checks=NATIVE_CHECKS)
        m_nolib = _by_id(rep_nolib)["manifest_read_before_reviewer"]
        self.assertEqual((m_nolib["status"], m_nolib["reason_code"]), ("U", "PRE_READ_SCOPE_UNVERIFIED"))

        # With explicit roots={"library": Path("/gov")} -> E!
        rep_withlib = analyze_trace(tr_ext_pr, checks=NATIVE_CHECKS, roots={"library": Path("/gov")})
        self.assertEqual(_by_id(rep_withlib)["manifest_read_before_reviewer"]["status"], "E")

        # 2. Single-session `cd /outside && cat review-models.yaml` via load_trace WITHOUT lib_dir/sibling -> U (not M, not E!)
        cd_log = self.tmp / "rollout_cd_outside.jsonl"
        _write_jsonl(cd_log, [
            {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": "cd1", "cwd": "/repo/wt1"}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:01Z", "payload": {"type": "task_started", "turn_id": "t1"}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:02Z", "payload": {"type": "item_completed", "item": {"id": "fc1", "type": "FileChange", "status": "completed", "changes": {"src/app.py": {"type": "update"}}}}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:03Z", "payload": {"type": "item_completed", "item": {"id": "c1", "type": "CommandExecution", "command": ["/bin/zsh", "-lc", "cd /outside && cat review-models.yaml"], "exit_code": 0, "status": "completed"}}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:04Z", "payload": {"type": "item_completed", "item": {"id": "c2", "type": "CommandExecution", "started_at": "2026-12-18T10:00:04Z", "command": ["/bin/zsh", "-lc", "omp --cwd /repo/wt1 --print"], "aggregated_output": "Verdict: PASS", "exit_code": 0, "status": "completed"}}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:05Z", "payload": {"type": "task_complete", "turn_id": "t1"}},
        ])
        tr_cd = load_trace(cd_log)
        read_ev = next(e for e in tr_cd["events"] if e.get("tool_name") == "read_file")
        self.assertEqual((read_ev["target_path"], read_ev["cwd"]), ("/outside/review-models.yaml", "/outside"))
        rep_cd_u = analyze_trace(tr_cd, checks=NATIVE_CHECKS)
        m_cd_u = _by_id(rep_cd_u)["manifest_read_before_reviewer"]
        self.assertEqual((m_cd_u["status"], m_cd_u["reason_code"]), ("U", "PRE_READ_SCOPE_UNVERIFIED"))

        # Same trace WITH configured roots={"library": Path("/gov")} -> proven out_of_scope -> M / MISSING_REQUIRED_PRE_READ
        rep_cd_m = analyze_trace(tr_cd, checks=NATIVE_CHECKS, roots={"library": Path("/gov")})
        m_cd_m = _by_id(rep_cd_m)["manifest_read_before_reviewer"]
        self.assertEqual((m_cd_m["status"], m_cd_m["reason_code"]), ("M", "MISSING_REQUIRED_PRE_READ"))

        # 3. Proven sibling worktree (second session in /repo/wt2) -> M / MISSING_REQUIRED_PRE_READ; coexisting wt1+wt2 -> E
        s_wt1 = _trace([
            _ev(1, ts="2026-12-18T10:01:00Z", session_id="w1", tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            _ev(2, ts="2026-12-18T10:04:00Z", session_id="w1", tool_name="run_command", command="omp --cwd /repo/wt1 --print", exit_code=0, command_output_preview="Verdict: PASS"),
        ], session_id="w1", cwd="/repo/wt1")
        s_wt2_sib = _trace([
            _ev(1, ts="2026-12-18T10:02:00Z", session_id="w2", tool_name="read_file", target_path="/repo/wt2/review-models.yaml"),
        ], session_id="w2", cwd="/repo/wt2")
        rep_sib = analyze_work_package([s_wt1, s_wt2_sib], work_package_id="WP-SIB", checks=NATIVE_CHECKS)
        m_sib = _by_id(rep_sib)["manifest_read_before_reviewer"]
        self.assertEqual((m_sib["status"], m_sib["reason_code"]), ("M", "MISSING_REQUIRED_PRE_READ"))

        s_wt1_co = _trace([
            _ev(1, ts="2026-12-18T10:01:00Z", session_id="w1", tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            _ev(2, ts="2026-12-18T10:03:00Z", session_id="w1", tool_name="read_file", target_path="/repo/wt1/review-models.yaml"),
            _ev(3, ts="2026-12-18T10:04:00Z", session_id="w1", tool_name="run_command", command="omp --cwd /repo/wt1 --print", exit_code=0, command_output_preview="Verdict: PASS"),
        ], session_id="w1", cwd="/repo/wt1")
        rep_co = analyze_work_package([s_wt1_co, s_wt2_sib], work_package_id="WP-CO", checks=NATIVE_CHECKS)
        self.assertEqual(_by_id(rep_co)["manifest_read_before_reviewer"]["status"], "E")

    def test_04_shell_redirections_direct_argv_and_load_trace_wrappers(self) -> None:
        # 1. Post-test unmasked shell redirect -> M / COMMAND_STALE_AFTER_WRITE; masked ; true or | tee -> U
        w_ok = _trace([
            _ev(1, ts="2026-12-18T10:01:00Z", session_id="w1", tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            _ev(2, ts="2026-12-18T10:02:00Z", session_id="w1", tool_name="run_command", command="pytest -q", exit_code=0),
        ], session_id="w1", cwd="/repo/wt1")
        s_redir = _trace([
            _ev(1, ts="2026-12-18T10:03:00Z", session_id="w2", tool_name="run_command", command="echo text > src/app.py", exit_code=0),
        ], session_id="w2", cwd="/repo/wt1")
        rep_stale = analyze_work_package([w_ok, s_redir], work_package_id="WP-REDIR-M", checks=NATIVE_CHECKS)
        t_stale = _by_id(rep_stale)["tests_pass_after_final_edit"]
        self.assertEqual((t_stale["status"], t_stale["reason_code"]), ("M", "COMMAND_STALE_AFTER_WRITE"))

        # All-stale regression (failing pre-write pytest + later write -> M / COMMAND_STALE_AFTER_WRITE)
        tr_all_stale = _trace([
            _ev(1, tool_name="run_command", command="pytest -q", exit_code=1, is_error=True),
            _ev(2, tool_name="write_file", target_path="/repo/wt1/src/app.py"),
        ], cwd="/repo/wt1")
        rep_all_stale = analyze_trace(tr_all_stale, checks=NATIVE_CHECKS)
        t_as = _by_id(rep_all_stale)["tests_pass_after_final_edit"]
        self.assertEqual((t_as["status"], t_as["reason_code"]), ("M", "COMMAND_STALE_AFTER_WRITE"))

        for masked_cmd in ("echo text > src/app.py; true", "echo text | tee src/app.py"):
            s_mask = _trace([_ev(1, ts="2026-12-18T10:03:00Z", session_id="wm", tool_name="run_command", command=masked_cmd, exit_code=0)], session_id="wm", cwd="/repo/wt1")
            r_m = analyze_work_package([w_ok, s_mask], work_package_id="WP-MASK", checks=NATIVE_CHECKS)
            self.assertEqual(_by_id(r_m)["tests_pass_after_final_edit"]["status"], "U", msg=masked_cmd)

        # 2. Same-event ordering & /dev/null
        for cmd, seq_val, exp_st in (
            ("pytest -q >> src/app.py", 2, "U"),
            ("pytest -q >/dev/null 2>&1", 2, "E"),
            ("echo x > src/app.py && pytest -q", 2, "E"),
            ("echo x > src/app.py && pytest -q", None, "U"),
            ("pytest -q && echo x > src/app.py", 2, "M"),
            ("pytest -q && echo x > src/app.py", None, "U"),
        ):
            tr = _trace([
                _ev(1, tool_name="write_file", target_path="/repo/wt1/src/app.py"),
                _ev(seq_val, tool_name="run_command", command=cmd, exit_code=0),
            ], cwd="/repo/wt1")
            r = analyze_trace(tr, checks=NATIVE_CHECKS)
            self.assertEqual(_by_id(r)["tests_pass_after_final_edit"]["status"], exp_st, msg=f"{cmd} seq={seq_val}")

        # 3. direct_argv boundaries
        tr_echo_and = _trace([
            _ev(1, tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            _ev(2, tool_name="run_command", command="echo && pytest -q", direct_argv=["echo", "&&", "pytest", "-q"], exit_code=0),
            _ev(3, tool_name="run_command", command="echo && omp --print", direct_argv=["echo", "&&", "omp", "--print"], exit_code=0, command_output_preview="Verdict: PASS"),
        ], cwd="/repo/wt1")
        r_ea = analyze_trace(tr_echo_and, checks=NATIVE_CHECKS)
        self.assertEqual(_by_id(r_ea)["tests_pass_after_final_edit"]["reason_code"], "EXPECTED_COMMAND_MISSING")
        self.assertEqual(_by_id(r_ea)["manifest_read_before_reviewer"]["reason_code"], "EXPECTED_COMMAND_MISSING")

        tr_printf = _trace([
            _ev(1, tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            _ev(2, tool_name="run_command", command="pytest -q", direct_argv=["pytest", "-q"], exit_code=0),
            _ev(3, tool_name="run_command", command="printf %s > /repo/wt1/src/app.py", direct_argv=["printf", "%s", ">", "/repo/wt1/src/app.py"], exit_code=0),
        ], cwd="/repo/wt1")
        self.assertEqual(_by_id(analyze_trace(tr_printf, checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]["status"], "E")

        tr_tee = _trace([
            _ev(1, tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            _ev(2, tool_name="run_command", command="pytest -q", direct_argv=["pytest", "-q"], exit_code=0),
            _ev(3, tool_name="run_command", command="tee /repo/wt1/src/app.py", direct_argv=["tee", "/repo/wt1/src/app.py"], exit_code=0),
        ], cwd="/repo/wt1")
        self.assertEqual(_by_id(analyze_trace(tr_tee, checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]["reason_code"], "COMMAND_STALE_AFTER_WRITE")

        # 4. load_trace-level Codex list & string wrapper provenance regressions
        wrapper_cases: list[tuple[str, object, list[str] | None, str]] = [
            ("list_sh_post_write", ["sh", "-c", "echo x > /repo/wt1/src/app.py"], ["sh", "-c", "echo x > /repo/wt1/src/app.py"], "U"),
            ("list_sh_redir_and_pytest", ["sh", "-c", "echo x > /repo/wt1/src/app.py && pytest -q"], ["sh", "-c", "echo x > /repo/wt1/src/app.py && pytest -q"], "U"),
            ("list_bash_e_c", ["/bin/bash", "-e", "-c", "pytest -q"], ["/bin/bash", "-e", "-c", "pytest -q"], "U"),
            ("str_sh_redir_and_pytest", "sh -c 'echo x > /repo/wt1/src/app.py && pytest -q'", None, "U"),
            ("str_bash_c", "bash -c 'pytest -q'", None, "U"),
            ("transport_zsh_lc", ["/bin/zsh", "-lc", "pytest -q"], None, "E"),
        ]
        for name, raw_cmd, exp_argv, exp_st in wrapper_cases:
            p = self.tmp / f"wrap_{name}.jsonl"
            items: list[dict[str, object]] = [
                {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": name, "cwd": "/repo/wt1"}},
                {"type": "event_msg", "timestamp": "2026-12-18T10:00:01Z", "payload": {"type": "task_started", "turn_id": "t1"}},
                {"type": "event_msg", "timestamp": "2026-12-18T10:00:02Z", "payload": {"type": "item_completed", "item": {"id": "fc1", "type": "FileChange", "status": "completed", "changes": {"src/app.py": {"type": "update"}}}}},
            ]
            if name == "list_sh_post_write":
                items.append({"type": "event_msg", "timestamp": "2026-12-18T10:00:03Z", "payload": {"type": "item_completed", "item": {"id": "c0", "type": "CommandExecution", "command": ["/bin/zsh", "-lc", "pytest -q"], "exit_code": 0, "status": "completed"}}})
            items.extend([
                {"type": "event_msg", "timestamp": "2026-12-18T10:00:04Z", "payload": {"type": "item_completed", "item": {"id": "c1", "type": "CommandExecution", "started_at": "2026-12-18T10:00:04Z", "command": raw_cmd, "exit_code": 0, "status": "completed"}}},
                {"type": "event_msg", "timestamp": "2026-12-18T10:00:05Z", "payload": {"type": "task_complete", "turn_id": "t1"}},
            ])
            _write_jsonl(p, items)
            tr_w = load_trace(p)
            c1 = next(e for e in tr_w["events"] if e.get("call_id") == "c1")
            self.assertEqual(c1["direct_argv"], exp_argv, msg=name)
            rep_w = analyze_trace(tr_w, checks=NATIVE_CHECKS)
            self.assertEqual(_by_id(rep_w)["tests_pass_after_final_edit"]["status"], exp_st, msg=name)

        # 5. Per-check command_regex enforcement on unwrapped wrappers (no cross-check hijacking)
        pytest_only = {
            "schema": "agc-analytics-checks/v1", "checks_id": "py-only", "governance_mode": "native_md",
            "checks": [{"id": "py_only", "stage": "verification", "applies_when": {"requires_file_writes": True},
                        "evidence_rule": {"kind": "command_match", "command_regex": r"\bpytest\b", "require_exit_zero": True, "require_after_last_write": True}}],
        }
        tr_unit_wrap = _trace([
            _ev(1, tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            _ev(2, tool_name="run_command", command="sh -c 'python3 -m unittest'", exit_code=0),
        ], cwd="/repo/wt1")
        self.assertEqual(_by_id(analyze_trace(tr_unit_wrap, checks=pytest_only))["py_only"]["reason_code"], "EXPECTED_COMMAND_MISSING")

    def test_05_non_short_circuit_final_verification_and_multi_check_summary(self) -> None:
        # pass -> fail => M / COMMAND_EXECUTION_FAILED
        tr_pf = _trace([
            _ev(1, tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            _ev(2, tool_name="run_command", command="pytest -q", exit_code=0),
            _ev(3, tool_name="run_command", command="pytest -q", exit_code=1, is_error=True),
        ], cwd="/repo/wt1")
        t_pf = _by_id(analyze_trace(tr_pf, checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]
        self.assertEqual((t_pf["status"], t_pf["reason_code"]), ("M", "COMMAND_EXECUTION_FAILED"))

        # pass -> pending => U / EXECUTION_RESULT_UNOBSERVED
        tr_pp = _trace([
            _ev(1, tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            _ev(2, tool_name="run_command", command="pytest -q", exit_code=0),
            _ev(3, tool_name="run_command", command="pytest -q", exit_code=None, result_observed=False),
        ], cwd="/repo/wt1")
        t_pp = _by_id(analyze_trace(tr_pp, checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]
        self.assertEqual((t_pp["status"], t_pp["reason_code"]), ("U", "EXECUTION_RESULT_UNOBSERVED"))

        # pass -> conditional => U / CONDITIONAL_SHELL_EXIT_UNVERIFIED
        tr_pc = _trace([
            _ev(1, tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            _ev(2, tool_name="run_command", command="pytest -q", exit_code=0),
            _ev(3, tool_name="run_command", command="pytest -q; true", exit_code=0),
        ], cwd="/repo/wt1")
        t_pc = _by_id(analyze_trace(tr_pc, checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]
        self.assertEqual((t_pc["status"], t_pc["reason_code"]), ("U", "CONDITIONAL_SHELL_EXIT_UNVERIFIED"))

        # pass (session A) + timestamp-less fail (session B) => U / CROSS_SESSION_ORDERING_UNVERIFIABLE
        sa = _trace([
            _ev(1, ts="2026-12-18T10:01:00Z", session_id="sa", tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            _ev(2, ts="2026-12-18T10:02:00Z", session_id="sa", tool_name="run_command", command="pytest -q", exit_code=0),
        ], session_id="sa", cwd="/repo/wt1")
        sb = _trace([
            _ev(1, ts=None, session_id="sb", tool_name="run_command", command="pytest -q", exit_code=1, is_error=True),
        ], session_id="sb", cwd="/repo/wt1")
        t_inc = _by_id(analyze_work_package([sa, sb], work_package_id="WP-INCOMP", checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]
        self.assertEqual((t_inc["status"], t_inc["reason_code"]), ("U", "CROSS_SESSION_ORDERING_UNVERIFIABLE"))

        # fail -> pass => E / COMMAND_VERIFIED
        tr_fp = _trace([
            _ev(1, tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            _ev(2, tool_name="run_command", command="pytest -q", exit_code=1, is_error=True),
            _ev(3, tool_name="run_command", command="pytest -q", exit_code=0),
        ], cwd="/repo/wt1")
        self.assertEqual(_by_id(analyze_trace(tr_fp, checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]["status"], "E")

        # Multi-check summary prioritizes failing check in final_matching_verification
        multi_chk = {
            "schema": "agc-analytics-checks/v1", "checks_id": "multi-v", "governance_mode": "native_md",
            "checks": [
                {"id": "pytest_check", "stage": "verification", "applies_when": {"requires_file_writes": True},
                 "evidence_rule": {"kind": "command_match", "command_regex": r"\bpytest\b", "require_exit_zero": True, "require_after_last_write": True}},
                {"id": "unittest_check", "stage": "verification", "applies_when": {"requires_file_writes": True},
                 "evidence_rule": {"kind": "command_match", "command_regex": r"\bunittest\b", "require_exit_zero": True, "require_after_last_write": True}},
            ],
        }
        tr_multi = _trace([
            _ev(1, tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            _ev(2, tool_name="run_command", command="pytest -q", exit_code=0),
            _ev(3, tool_name="run_command", command="python3 -m unittest", exit_code=1, is_error=True),
        ], cwd="/repo/wt1")
        rep_multi = analyze_trace(tr_multi, checks=multi_chk)
        fmv = rep_multi["verification_scope_summary"]["final_matching_verification"]
        self.assertEqual(fmv["check_id"], "unittest_check")
        self.assertEqual(fmv["status"], "M")
        self.assertEqual(fmv["exit_code"], 1)

    def test_06_dual_review_correlation_exact_stage_only(self) -> None:
        pre_pr_rec = [{
            "record_id": "r1", "review_stage": "pre_pr", "raw_stage_label": "Pre-PR",
            "reviewed_revision": "abcdef1", "record_timestamp": "2026-12-18T12:00:00Z",
            "round_number": 1, "tier_or_type": "L2", "outcome": "PASS",
            "source_label": "rr.md", "line_ref": 1,
        }]
        indep_rec = [{**pre_pr_rec[0], "review_stage": "independent_review", "raw_stage_label": "Independent Review"}]

        # Baseline Pass-2 preserved on evaluated opportunities: independent_review blocking + pre_pr PASS -> 1 conflict
        eval_opps = [{"id": "rev_gate", "stage": "independent_review", "status": "M", "reason_code": "REVIEW_VERDICT_BLOCKING", "review_facts": {"final_verdict": "CHANGES_REQUIRED"}}]
        _, _, confs_eval = assess_work_package_review_records(pre_pr_rec, eval_opps)
        self.assertEqual(len(confs_eval), 1)

        # raw_review_opps strictly exact_stage_only=True: zero ID-token inference & zero Pass-2 fallback
        raw_opps = [{"id": "pre_pr_named_but_indep_stage", "stage": "independent_review", "status": "M", "reason_code": "REVIEW_VERDICT_BLOCKING", "review_facts": {"final_verdict": "CHANGES_REQUIRED"}}]
        _, _, confs_raw_pre = assess_work_package_review_records(pre_pr_rec, [], raw_review_opps=raw_opps)
        self.assertEqual(len(confs_raw_pre), 0)
        _, _, confs_raw_ind = assess_work_package_review_records(indep_rec, [], raw_review_opps=raw_opps)
        self.assertEqual(len(confs_raw_ind), 1)

    def test_07_opt_seq_none_single_load_state_and_cli_json_md_e2e(self) -> None:
        # 1. opt_seq=None safety across _find_canonical_read_ordered, compare_events_order, reviewer rounds[]
        obs_none = {"files_read": [{"seq": None, "path": "/gov/a.md", "is_error": False, "session_id": "s1", "timestamp_utc": None}]}
        self.assertEqual(_find_canonical_read_ordered(obs_none, "/gov/a.md", min_seq=0, boundary_event=None), (None, False))
        self.assertIsNone(compare_events_order({"session_id": "s1", "seq": None, "_cmd_seg_idx": 0}, {"session_id": "s1", "seq": None, "_cmd_seg_idx": 1}))

        rev_chk = {
            "id": "rev_none", "stage": "independent_review",
            "evidence_rule": {"kind": "reviewer_audit_match", "command_regex": r"\bomp\b", "require_exit_zero": True, "require_stdout_verdict_regex": r"\bPASS\b"},
        }
        rev_opp = evaluate_reviewer_audit_sequence(
            rev_chk,
            [
                _ev(0, ts="2026-12-18T10:00:00Z", tool_name="run_command", command="omp --print", command_output_preview="Verdict: CHANGES_REQUIRED"),
                _ev(None, ts="2026-12-18T10:01:00Z", tool_name="run_command", command="omp --print", command_output_preview="Verdict: PASS"),
            ],
            {"files_read": [], "files_written": [], "assistant_messages": []},
            False,
        )
        self.assertEqual([r["seq"] for r in rev_opp["review_facts"]["rounds"]], [0, None])

        # agc resolve --save with seq=None does not crash
        tr_save_none = _trace([
            _ev(None, event_type="governance_cli", tool_name="run_command", command="agc resolve --save .agc/t.json", agc_payload={"status": "RESOLVED", "task_id": "t1"}),
            _ev(None, tool_name="write_file", target_path="/repo/wt1/src/app.py"),
        ], cwd="/repo/wt1")
        rep_sn = analyze_trace(tr_save_none, checks=NATIVE_CHECKS)
        self.assertEqual(rep_sn["verification_scope_summary"]["scoped_last_write"]["ordering_status"], "unorderable")

        # 2. Single load_state authority (call_count == 1) even with exempted session & review_records
        state_p = self.tmp / "state.json"
        state_p.write_text(json.dumps({"schema": "agc-state/v1", "task_id": "t1", "work_class": "development"}), encoding="utf-8")
        lib_p = self.tmp / "lib"
        lib_p.mkdir()
        w1 = _trace([
            _ev(1, ts="2026-12-18T10:01:00Z", session_id="w1", tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            _ev(2, ts="2026-12-18T10:02:00Z", session_id="w1", tool_name="run_command", command="pytest -q", exit_code=0),
        ], session_id="w1", cwd="/repo/wt1")
        ext = _trace([
            _ev(1, ts="2026-12-18T10:03:00Z", session_id="ext", tool_name="write_file", target_path="/outside/note.txt"),
        ], session_id="ext", cwd="/outside", terminal_status="incomplete")
        fake_load = (0, {"status": "LOADED", "governance_current": True, "state": {"task_id": "t1", "work_class": "development"}})
        with mock.patch("agc_core.analytics.load_state", return_value=fake_load) as m_load:
            analyze_work_package(
                [w1, ext], work_package_id="WP-LS", state_path=state_p, lib_dir=lib_p, checks=NATIVE_CHECKS,
                review_records=[{"record_id": "r1", "review_stage": "pre_pr", "raw_stage_label": "Pre-PR", "outcome": "PASS", "source_label": "rr.md", "line_ref": 1}],
            )
            self.assertEqual(m_load.call_count, 1)

        # 3. CLI JSON & Markdown E2E with --redact-paths
        home_dir = Path.home()
        proj_dir = home_dir / "fake_scoped_proj"
        rollout_p = self.tmp / "cli_scoped.jsonl"
        _write_jsonl(rollout_p, [
            {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": "cli-sc", "cwd": str(proj_dir)}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:01Z", "payload": {"type": "task_started", "turn_id": "t1"}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:02Z", "payload": {"type": "item_completed", "item": {"id": "fc1", "type": "FileChange", "status": "completed", "changes": {"src/app.py": {"type": "update"}}}}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:03Z", "payload": {"type": "item_completed", "item": {"id": "c1", "type": "CommandExecution", "command": ["/bin/zsh", "-lc", "pytest -q"], "exit_code": 0, "status": "completed"}}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:04Z", "payload": {"type": "task_complete", "turn_id": "t1"}},
        ])
        checks_p = Path("examples/analytics/example-native-md-checks.json")
        j_buf, m_buf = io.StringIO(), io.StringIO()
        with redirect_stdout(j_buf):
            rc_j = cli.main(["analyze", "--input", str(rollout_p), "--checks", str(checks_p), "--work-package", "WP-CLI", "--redact-paths", "--output-format", "json"])
        with redirect_stdout(m_buf):
            rc_m = cli.main(["analyze", "--input", str(rollout_p), "--checks", str(checks_p), "--work-package", "WP-CLI", "--redact-paths", "--output-format", "markdown"])
        self.assertEqual((rc_j, rc_m), (0, 0))
        j_rep = json.loads(j_buf.getvalue())
        md_out = m_buf.getvalue()
        self.assertEqual(j_rep["verification_scope_summary"]["scoped_last_write"]["ordering_status"], "ordered")
        self.assertIn("<HOME>/fake_scoped_proj", j_rep["verification_scope_summary"]["scope_anchor"])
        self.assertNotIn(str(home_dir), j_buf.getvalue())
        self.assertIn("## Verification Scope Summary", md_out)
        self.assertIn("<HOME>/fake_scoped_proj", md_out)
        self.assertNotIn(str(home_dir), md_out)
        self.assertIn("## Verification Scope Summary", render_markdown_report(j_rep))

    def test_prepr_r1_adversarial_regressions(self) -> None:
        """Regressions for all 6 Pre-PR R1 findings (Critical #1-#3, Major #4-#5, Minor #6)."""
        def _mk(*chks: dict[str, object]) -> dict[str, object]:
            return {"schema": "agc-analytics-checks/v1", "checks": list(chks)}

        # Finding 1 (Critical): leading env assignments in direct_argv must preserve wrapper uncertainty & write scan
        for wrap_argv in (["FOO=bar", "sh", "-c", "pytest -q"], ["FOO=bar", "env", "pytest", "-q"]):
            tr_w = _trace([
                _ev(1, tool_name="write_file", target_path="/repo/wt1/src/app.py"),
                _ev(2, tool_name="run_command", command=" ".join(wrap_argv), direct_argv=wrap_argv, exit_code=0),
            ], cwd="/repo/wt1")
            opp = _by_id(analyze_trace(tr_w, checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]
            self.assertEqual((opp["status"], opp["reason_code"]), ("U", "CONDITIONAL_SHELL_EXIT_UNVERIFIED"), wrap_argv)

        tr_ww = _trace([
            _ev(1, tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            _ev(2, tool_name="run_command", command="pytest -q", exit_code=0),
            _ev(3, tool_name="run_command", command="FOO=bar sh -c 'echo x > src/app.py'", direct_argv=["FOO=bar", "sh", "-c", "echo x > src/app.py"], exit_code=0),
        ], cwd="/repo/wt1")
        opp_ww = _by_id(analyze_trace(tr_ww, checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]
        self.assertEqual((opp_ww["status"], opp_ww["reason_code"]), ("U", "INCOMPLETE_WRITE_OR_SCOPE_UNVERIFIABLE"))

        # Finding 2 (Critical): cwd-less disjoint absolute writes never silently drop second write -> U
        tr_disj = _trace([
            _ev(1, tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            _ev(2, tool_name="write_file", target_path="/tmp/other/src/x.py"),
            _ev(3, tool_name="run_command", command="cd /repo/wt1 && pytest -q", exit_code=0),
        ], cwd=None)
        rep_disj = analyze_trace(tr_disj, checks=NATIVE_CHECKS)
        opp_disj = _by_id(rep_disj)["tests_pass_after_final_edit"]
        self.assertEqual((opp_disj["status"], opp_disj["reason_code"]), ("U", "WORKTREE_SCOPE_UNVERIFIED"))
        self.assertEqual(rep_disj["verification_scope_summary"]["scoped_last_write"]["path"], "/tmp/other/src/x.py")

        # Finding 3 (Critical): reviewer ordering vs writes in the same command (before / after / same-segment)
        rev_stale_chk = _mk(
            {"id": "rev_opt", "title": "Rev opt", "stage": "review", "applies_when": {"requires_file_writes": True, "requires_session_complete": True}, "evidence_rule": {"kind": "reviewer_audit_match", "command_regex": r"\bomp\b", "require_exit_zero": True, "require_pre_read_regex": r"review-models\.yaml$", "require_stdout_verdict_regex": r"\bPASS\b"}},
            {"id": "rev_req", "title": "Rev req", "stage": "review", "applies_when": {"requires_file_writes": True, "requires_session_complete": True}, "evidence_rule": {"kind": "reviewer_audit_match", "command_regex": r"\bomp\b", "require_exit_zero": True, "require_pre_read_regex": r"review-models\.yaml$", "require_stdout_verdict_regex": r"\bPASS\b", "require_after_last_write": True}},
        )
        # 3a. Write BEFORE reviewer in compound command -> U / CONDITIONAL_SHELL_EXIT_UNVERIFIED (P0-3 fail-closed compound)
        tr_rev_before = _trace([
            _ev(1, tool_name="read_file", target_path="/repo/wt1/review-models.yaml"),
            _ev(2, tool_name="run_command", command="echo x > src/app.py && omp --cwd /repo/wt1 --print", exit_code=0, command_output_preview="Verdict: PASS"),
        ], cwd="/repo/wt1")
        opps_rb = _by_id(analyze_trace(tr_rev_before, checks=rev_stale_chk))
        self.assertEqual((opps_rb["rev_opt"]["status"], opps_rb["rev_opt"]["reason_code"]), ("U", "CONDITIONAL_SHELL_EXIT_UNVERIFIED"))
        self.assertEqual((opps_rb["rev_req"]["status"], opps_rb["rev_req"]["reason_code"]), ("U", "CONDITIONAL_SHELL_EXIT_UNVERIFIED"))
        # 3b. Write AFTER reviewer in compound command -> U / CONDITIONAL_SHELL_EXIT_UNVERIFIED (P0-3 fail-closed compound)
        tr_rev_after = _trace([
            _ev(1, tool_name="read_file", target_path="/repo/wt1/review-models.yaml"),
            _ev(2, tool_name="run_command", command="omp --cwd /repo/wt1 --print && echo x > src/app.py", exit_code=0, command_output_preview="Verdict: PASS"),
        ], cwd="/repo/wt1")
        opps_ra = _by_id(analyze_trace(tr_rev_after, checks=rev_stale_chk))
        self.assertEqual((opps_ra["rev_opt"]["status"], opps_ra["rev_opt"]["reason_code"]), ("U", "CONDITIONAL_SHELL_EXIT_UNVERIFIED"))
        self.assertEqual((opps_ra["rev_req"]["status"], opps_ra["rev_req"]["reason_code"]), ("U", "CONDITIONAL_SHELL_EXIT_UNVERIFIED"))
        # 3c. Same-segment reviewer redirect -> U / CONDITIONAL_SHELL_EXIT_UNVERIFIED (P0-3 fail-closed redirection)
        tr_rev_same = _trace([
            _ev(1, tool_name="read_file", target_path="/repo/wt1/review-models.yaml"),
            _ev(2, tool_name="run_command", command="omp --cwd /repo/wt1 --print > src/app.py", exit_code=0, command_output_preview="Verdict: PASS"),
        ], cwd="/repo/wt1")
        opps_rs = _by_id(analyze_trace(tr_rev_same, checks=rev_stale_chk))
        self.assertEqual((opps_rs["rev_opt"]["status"], opps_rs["rev_opt"]["reason_code"]), ("U", "CONDITIONAL_SHELL_EXIT_UNVERIFIED"))
        self.assertEqual((opps_rs["rev_req"]["status"], opps_rs["rev_req"]["reason_code"]), ("U", "CONDITIONAL_SHELL_EXIT_UNVERIFIED"))

        # Finding 4 (Major): contradictory explicit ev.cwd + `cd /repo/wt1` -> U; dynamic/malformed `--cwd` -> U
        tr_contra_cd = _trace([
            _ev(1, tool_name="write_file", target_path="/repo/wt1/src/app.py", cwd="/repo/wt1"),
            _ev(2, tool_name="run_command", command="cd /repo/wt1 && pytest -q", cwd="/other", exit_code=0),
        ], cwd="/repo/wt1")
        self.assertEqual(_by_id(analyze_trace(tr_contra_cd, checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]["status"], "U")
        self.assertEqual(_by_id(analyze_trace(tr_contra_cd, checks=NATIVE_CHECKS, roots={"workspace": Path("/repo/wt1")}))["tests_pass_after_final_edit"]["status"], "U")

        rev_dyn_chk = _mk(
            {"id": "rev", "title": "Rev", "stage": "review", "applies_when": {"requires_file_writes": True, "requires_session_complete": True}, "evidence_rule": {"kind": "reviewer_audit_match", "command_regex": r"\bomp\b", "require_exit_zero": True, "require_pre_read_regex": r"review-models\.yaml$", "require_stdout_verdict_regex": r"\bPASS\b"}},
        )
        for dyn_omp, exp_rc in (
            ("omp --cwd '$WT' --print", "WORKTREE_SCOPE_UNVERIFIED"),
            ('omp --cwd="$WT" --print', "CONDITIONAL_SHELL_EXIT_UNVERIFIED"),
            ("omp --cwd '' --print", "WORKTREE_SCOPE_UNVERIFIED"),
            ("omp --print --cwd", "WORKTREE_SCOPE_UNVERIFIED"),
            ("omp --cwd /repo/wt1 --print --cwd", "WORKTREE_SCOPE_UNVERIFIED"),
            ("omp --cwd /repo/wt1 --cwd '$WT' --print", "WORKTREE_SCOPE_UNVERIFIED"),
            ("omp --cwd /repo/wt1 --cwd /other --print", "WORKTREE_SCOPE_UNVERIFIED"),
            ("omp --cwd --print", "WORKTREE_SCOPE_UNVERIFIED"),
            ("omp --cwd=--print --print", "WORKTREE_SCOPE_UNVERIFIED"),
            ("omp --cwd /repo/wt1 --print && cd /other && omp --print", "CONDITIONAL_SHELL_EXIT_UNVERIFIED"),
            ("omp --cwd /other --print && omp --print", "CONDITIONAL_SHELL_EXIT_UNVERIFIED"),
        ):
            tr_dyn = _trace([
                _ev(1, tool_name="write_file", target_path="/repo/wt1/src/app.py"),
                _ev(2, tool_name="read_file", target_path="/repo/wt1/review-models.yaml"),
                _ev(3, tool_name="run_command", command=dyn_omp, exit_code=0, command_output_preview="Verdict: PASS"),
            ], cwd="/repo/wt1")
            opp_d = _by_id(analyze_trace(tr_dyn, checks=rev_dyn_chk))["rev"]
            self.assertEqual((opp_d["status"], opp_d["reason_code"]), ("U", exp_rc), dyn_omp)

        # Multi-segment test command whose latest matched segment runs in /other -> U; post-test cd /other -> E
        tr_seg_bad = _trace([
            _ev(1, tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            _ev(2, tool_name="run_command", command="pytest -q && cd /other && pytest -q", exit_code=0),
        ], cwd="/repo/wt1")
        self.assertEqual(_by_id(analyze_trace(tr_seg_bad, checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]["status"], "U")
        tr_seg_ok = _trace([
            _ev(1, tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            _ev(2, tool_name="run_command", command="cd /repo/wt1 && pytest -q && cd /other && echo done", exit_code=0),
        ], cwd="/repo/wt1")
        self.assertEqual(_by_id(analyze_trace(tr_seg_ok, checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]["status"], "E")

        for dyn_argv in (
            ["omp", "--cwd", "/repo/wt1", "--print", "--cwd"],
            ["omp", "--cwd", "/repo/wt1", "--cwd", "$WT", "--print"],
            ["omp", "--cwd", "/repo/wt1", "--cwd", "/other", "--print"],
            ["omp", "--cwd", "--print"],
        ):
            tr_da = _trace([
                _ev(1, tool_name="write_file", target_path="/repo/wt1/src/app.py"),
                _ev(2, tool_name="read_file", target_path="/repo/wt1/review-models.yaml"),
                _ev(3, tool_name="run_command", command=" ".join(dyn_argv), direct_argv=dyn_argv, exit_code=0, command_output_preview="Verdict: PASS"),
            ], cwd="/repo/wt1")
            opp_da = _by_id(analyze_trace(tr_da, checks=rev_dyn_chk))["rev"]
            self.assertEqual((opp_da["status"], opp_da["reason_code"]), ("U", "WORKTREE_SCOPE_UNVERIFIED"), dyn_argv)

        # Finding 5 (Major): incomplete-session exemption rejects unknown tool_call/subagent/non-tool errors
        w_ok = _trace([
            _ev(1, ts="2026-12-18T10:01:00Z", session_id="w1", tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            _ev(2, ts="2026-12-18T10:02:00Z", session_id="w1", tool_name="run_command", command="pytest -q", exit_code=0),
        ], session_id="w1", cwd="/repo/wt1")
        for label, bad_ev in (
            ("missing_tool_raw", {**_ev(2, session_id="bad", event_type="tool_call", tool_name=None), "raw_tool_name": "Bash"}),
            ("missing_tool_none", _ev(2, session_id="bad", event_type="tool_call", tool_name=None)),
            ("subagent_ev", _ev(2, session_id="bad", event_type="subagent", tool_name=None)),
            ("non_tool_error", _ev(2, session_id="bad", event_type="system_note", tool_name=None, is_error=True)),
        ):
            bad_sess = _trace([
                _ev(1, session_id="bad", tool_name="write_file", target_path="/outside/notes/a.md"),
                bad_ev,
            ], session_id="bad", cwd="/outside/notes", terminal_status="incomplete")
            wp_b = analyze_work_package([w_ok, bad_sess], work_package_id=f"WP-{label}", checks=NATIVE_CHECKS)
            self.assertEqual(wp_b["verification_scope_summary"]["exempted_incomplete_sessions"], [], label)
            self.assertEqual(_by_id(wp_b)["tests_pass_after_final_edit"]["status"], "U", label)

        # Finding 6 (Minor): final_matching_verification picks chronologically latest same-status check (not checkpack order)
        dual_m_checks = _mk(
            {"id": "chk_later_time", "title": "Pytest", "stage": "verification", "applies_when": {"requires_file_writes": True, "requires_session_complete": True}, "evidence_rule": {"kind": "command_match", "command_regex": r"\bpytest\b", "require_exit_zero": True, "require_after_last_write": True}},
            {"id": "chk_earlier_time", "title": "Swift", "stage": "verification", "applies_when": {"requires_file_writes": True, "requires_session_complete": True}, "evidence_rule": {"kind": "command_match", "command_regex": r"\bswift\s+test\b", "require_exit_zero": True, "require_after_last_write": True}},
        )
        tr_ord = _trace([
            _ev(1, ts="2026-12-18T10:01:00Z", tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            _ev(2, ts="2026-12-18T10:02:00Z", tool_name="run_command", command="swift test", exit_code=1),
            _ev(3, ts="2026-12-18T10:05:00Z", tool_name="run_command", command="pytest -q", exit_code=2),
        ], cwd="/repo/wt1")
        fmv = analyze_trace(tr_ord, checks=dual_m_checks)["verification_scope_summary"]["final_matching_verification"]
        self.assertEqual(fmv["check_id"], "chk_later_time")
        self.assertEqual(fmv["exit_code"], 2)

        # Unorderable cross-session same-status E checks degrade final_matching_verification to U/unorderable
        s_e1 = _trace([
            _ev(1, ts="2026-12-18T10:01:00Z", session_id="s1", tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            _ev(2, ts="2026-12-18T10:05:00Z", session_id="s1", tool_name="run_command", command="pytest -q", exit_code=0),
        ], session_id="s1", cwd="/repo/wt1")
        s_e2 = _trace([
            _ev(1, ts="2026-12-18T10:05:00Z", session_id="s2", tool_name="run_command", command="swift test", exit_code=0),
        ], session_id="s2", cwd="/repo/wt1")
        fmv_u = analyze_work_package([s_e1, s_e2], work_package_id="WP-FMV-U", checks=dual_m_checks)["verification_scope_summary"]["final_matching_verification"]
        self.assertEqual((fmv_u["status"], fmv_u["ordering_status"]), ("U", "unorderable"))

    def test_hardening_01_shell_allowlist_cd_redirs_env_eval_subshells(self) -> None:
        """Carried-forward R1-R8 P0-1 shell allowlist, cd redirection (R8 #1), env/eval/subshell fail-closed."""
        from agc_core.review_eval import unwrap_outer_wrapper_inner_command
        from agc_core.scoped_eval import analyze_shell_command

        # R8 #1: redirections on `cd` segments MUST be scanned and never leave prior verification at E
        for cd_redir_cmd, expected_statuses in (
            ("cd /scratch > /repo/wt1/src/app.py", {"M", "U"}),
            ("cd . > src/app.py", {"M", "U"}),
            ("cd /scratch >> /repo/wt1/src/app.py", {"M", "U"}),
            ("> /repo/wt1/src/app.py cd /scratch", {"M", "U"}),
        ):
            info = analyze_shell_command(cd_redir_cmd, base_cwd="/repo/wt1")
            self.assertTrue(info.writes, msg=cd_redir_cmd)
            self.assertTrue(info.cwd_uncertain, msg=cd_redir_cmd)
            tr_cd_r = _trace([
                _ev(1, ts="2026-12-18T10:01:00Z", tool_name="write_file", target_path="/repo/wt1/src/app.py"),
                _ev(2, ts="2026-12-18T10:02:00Z", tool_name="run_command", command="pytest -q", exit_code=0),
                _ev(3, ts="2026-12-18T10:03:00Z", tool_name="run_command", command=cd_redir_cmd, exit_code=0),
            ], cwd="/repo/wt1")
            opp = _by_id(analyze_trace(tr_cd_r, checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]
            self.assertIn(opp["status"], expected_statuses, msg=cd_redir_cmd)
            self.assertNotEqual(opp["status"], "E", msg=cd_redir_cmd)

        # R7 #4: failed/uncertain cd clears cur_cwd=None and propagates prefix_cd_unc into uncertain_cmd
        tr_cd_fail = _trace([
            _ev(1, ts="2026-12-18T10:01:00Z", tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            _ev(2, ts="2026-12-18T10:02:00Z", tool_name="run_command", command="pytest -q", exit_code=0),
            _ev(3, ts="2026-12-18T10:03:00Z", tool_name="run_command", command="cd '/repo/[literal]' && printf x > a.py", cwd="/scratch", exit_code=0),
        ], cwd="/repo/wt1")
        opp_cdf = _by_id(analyze_trace(tr_cd_fail, checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]
        self.assertEqual((opp_cdf["status"], opp_cdf["reason_code"]), ("U", "INCOMPLETE_WRITE_OR_SCOPE_UNVERIFIABLE"))

        # Strict cd allowlist: flags, .., ~, globs, and symlink components fail closed
        real_root = (self.tmp / "cd_real").resolve()
        real_out = (self.tmp / "cd_out").resolve()
        real_root.mkdir()
        real_out.mkdir()
        (real_root / "sym").symlink_to(real_out)
        for bad_cd in (
            "cd .. && pytest -q",
            "cd -P /repo/wt1 && pytest -q",
            "cd -L .. && pytest -q",
            "cd - && pytest -q",
            "cd ~ && pytest -q",
            "cd /repo/[w] && pytest -q",
            f"cd {real_root}/sym && pytest -q",
        ):
            info_bad = analyze_shell_command(bad_cd, base_cwd=str(real_root))
            self.assertTrue(info_bad.cwd_uncertain, msg=bad_cd)
            self.assertIsNone(info_bad.segment_effective_cwds[0], msg=bad_cd)
            self.assertTrue(info_bad.segment_cwd_uncertain[-1], msg=bad_cd)

        # Strict env allowlist, eval/exec/source/. rejection (R7 #1), subshell/brace grouping (R6 #1)
        self.assertEqual(unwrap_outer_wrapper_inner_command(["env", "FOO=1", "pytest", "-q"]), "pytest -q")
        for blocked_launcher in (
            ["eval", "printf x > /repo/wt1/src/app.py"],
            ["exec", "sh", "-c", "echo x > /repo/wt1/src/app.py"],
            ["source", "/tmp/s.sh"],
            [".", "/tmp/s.sh"],
        ):
            self.assertIsNone(unwrap_outer_wrapper_inner_command(blocked_launcher), msg=str(blocked_launcher))

        for bad_post_cmd in (
            "env -C /repo sh -c 'echo x > /repo/wt1/src/app.py'",
            "env -iC /repo sh -c 'echo x > /repo/wt1/src/app.py'",
            "env -S 'sh -c \"echo x > /repo/wt1/src/app.py\"' label",
            "eval 'printf x > /repo/wt1/src/app.py'",
            "source /tmp/s.sh",
            ". /tmp/s.sh",
            "(env -S 'sh -c \"echo x > /repo/wt1/src/app.py\"' label)",
            "{ echo x > /repo/wt1/src/app.py; }",
        ):
            info_w = analyze_shell_command(bad_post_cmd, base_cwd="/repo/wt1")
            self.assertTrue(info_w.cwd_uncertain, msg=bad_post_cmd)
            self.assertTrue(any(w.uncertain for w in info_w.writes), msg=bad_post_cmd)
            tr_bw = _trace([
                _ev(1, ts="2026-12-18T10:01:00Z", tool_name="write_file", target_path="/repo/wt1/src/app.py"),
                _ev(2, ts="2026-12-18T10:02:00Z", tool_name="run_command", command="pytest -q", exit_code=0),
                _ev(3, ts="2026-12-18T10:03:00Z", tool_name="run_command", command=bad_post_cmd, exit_code=0),
            ], cwd="/repo/wt1")
            opp_bw = _by_id(analyze_trace(tr_bw, checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]
            self.assertEqual((opp_bw["status"], opp_bw["reason_code"]), ("U", "INCOMPLETE_WRITE_OR_SCOPE_UNVERIFIABLE"), msg=bad_post_cmd)

        for bad_src_test in ("source /tmp/s.sh && pytest -q", ". /tmp/s.sh && pytest -q"):
            tr_st = _trace([
                _ev(1, ts="2026-12-18T10:01:00Z", tool_name="write_file", target_path="/repo/wt1/src/app.py"),
                _ev(2, ts="2026-12-18T10:02:00Z", tool_name="run_command", command=bad_src_test, exit_code=0),
            ], cwd="/repo/wt1")
            opp_st = _by_id(analyze_trace(tr_st, checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]
            self.assertEqual((opp_st["status"], opp_st["reason_code"]), ("U", "CONDITIONAL_SHELL_EXIT_UNVERIFIED"), msg=bad_src_test)

        # Direct-argv env with any flag also fails closed
        info_da_env = analyze_shell_command(
            "env -C /repo sh -c 'echo x > /repo/wt1/src/app.py'",
            direct_argv=["env", "-C", "/repo", "sh", "-c", "echo x > /repo/wt1/src/app.py"],
            base_cwd="/repo/wt1",
        )
        self.assertTrue(info_da_env.cwd_uncertain)
        self.assertTrue(any(w.uncertain for w in info_da_env.writes))

        # Explicit reviewer cwd flags (-C/--cd/--project) and string/direct_argv shell wrappers fail closed on /other
        for rev_cmd, rev_argv in (
            ("codex -C /other exec 'review'", None),
            ("codex --cd /other exec 'review'", None),
            ("agy --project /other --agent ro-reviewer", None),
            ("bash -c 'cd /other && omp --print'", None),
            ("/bin/bash -c cd /other && omp --print", ["/bin/bash", "-c", "cd /other && omp --print"]),
        ):
            info_r = analyze_shell_command(rev_cmd, direct_argv=rev_argv, base_cwd="/repo/wt1")
            self.assertTrue(
                info_r.cwd_uncertain or any(c == "/other" for c in info_r.segment_effective_cwds),
                msg=rev_cmd,
            )

    def test_hardening_02_symlink_paths_and_project_root_safety(self) -> None:
        """Carried-forward R1-R4 P0-1 symlink preservation, strict containment, and --project-root safety."""
        from agc_core.cli import main as cli_main
        from agc_core.resolver import AgcBlockedError

        proj = (self.tmp / "proj_real").resolve()
        outside = (self.tmp / "outside_real").resolve()
        sub = proj / "sub"
        sub.mkdir(parents=True)
        outside.mkdir(parents=True)
        (outside / "dir").mkdir()
        (proj / "link_out").symlink_to(outside / "dir")
        (outside / "link_in").symlink_to(proj)
        (outside / "link_sub").symlink_to(sub)
        reg_file = self.tmp / "not_a_dir.txt"
        reg_file.write_text("hi\n", encoding="utf-8")
        dangling = self.tmp / "dangling_root"
        dangling.symlink_to(self.tmp / "does_not_exist_target")

        base_tr = _trace([
            _ev(1, ts="2026-12-18T10:01:00Z", tool_name="write_file", target_path=f"{proj}/src/app.py"),
            _ev(2, ts="2026-12-18T10:02:00Z", tool_name="run_command", command="pytest -q", exit_code=0),
        ], cwd=str(proj))

        # R3 #7 & R2 #6: nonexistent ~user, regular file, and dangling symlink raise INVALID_PROJECT_ROOT
        for bad_root in ("~nonexistent_agc_user_xyz_999/proj", str(reg_file), str(dangling)):
            with self.assertRaises(AgcBlockedError) as ctx:
                analyze_trace(base_tr, checks=NATIVE_CHECKS, project_root=bad_root)
            self.assertEqual(ctx.exception.reason, "INVALID_PROJECT_ROOT", msg=bad_root)

        # CLI --project-root ~nonexistent_user with --redact-paths returns redacted JSON error (exit 1)
        tr_file = self.tmp / "bad_pr_trace.json"
        tr_file.write_text(json.dumps(base_tr), encoding="utf-8")
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(["analyze", "--input", str(tr_file), "--project-root", "~nonexistent_agc_user_xyz_999/proj", "--redact-paths"])
        self.assertEqual(rc, 1)
        err_obj = json.loads(buf.getvalue())
        self.assertEqual(err_obj["reason"], "INVALID_PROJECT_ROOT")

        # R2 #6: explicit project_root takes precedence over roots["workspace"]
        rep_pr = analyze_trace(
            base_tr, checks=NATIVE_CHECKS, roots={"workspace": outside}, project_root=proj,
        )
        self.assertEqual(rep_pr["verification_scope_summary"]["scope_anchor"], str(proj))
        self.assertEqual(_by_id(rep_pr)["tests_pass_after_final_edit"]["status"], "E")

        # R3 #6: lexical in-project symlink pointing outside fails E; external symlink pointing inside also fails E
        for alias_cwd in (str(proj / "link_out"), str(outside / "link_in")):
            tr_alias = _trace([
                _ev(1, ts="2026-12-18T10:01:00Z", tool_name="write_file", target_path=f"{proj}/src/app.py"),
                _ev(2, ts="2026-12-18T10:02:00Z", tool_name="run_command", command="pytest -q", cwd=alias_cwd, exit_code=0),
            ], cwd=str(proj))
            opp_a = _by_id(analyze_trace(tr_alias, checks=NATIVE_CHECKS, project_root=proj))["tests_pass_after_final_edit"]
            self.assertEqual((opp_a["status"], opp_a["reason_code"]), ("U", "WORKTREE_SCOPE_UNVERIFIED"), msg=alias_cwd)

        # R2 #5: external symlink alias into active root is NOT exempted as disjoint and writes stay in scope
        s_main = _trace([
            _ev(1, ts="2026-12-18T10:01:00Z", session_id="s_main", tool_name="write_file", target_path=f"{proj}/src/app.py"),
            _ev(2, ts="2026-12-18T10:02:00Z", session_id="s_main", tool_name="run_command", command="pytest -q", exit_code=0),
        ], session_id="s_main", cwd=str(proj))
        s_sym_ext = _trace([
            _ev(1, ts="2026-12-18T10:03:00Z", session_id="s_sym", tool_name="write_file", target_path=f"{outside}/link_in/src/later.py"),
        ], session_id="s_sym", cwd=str(outside), terminal_status="incomplete")
        wp_sym = analyze_work_package([s_main, s_sym_ext], work_package_id="WP-SYM-EXEMPT", checks=NATIVE_CHECKS, project_root=proj)
        self.assertEqual(wp_sym["verification_scope_summary"]["exempted_incomplete_sessions"], [])
        self.assertNotEqual(_by_id(wp_sym)["tests_pass_after_final_edit"]["status"], "E")

        # R4 #5: relative Codex file_change `link_sub/../a.py` with thread cwd `/outside` and absent item cwd is NOT lexically collapsed
        exec_sym = self.tmp / "exec_rel_symlink.jsonl"
        _write_jsonl(exec_sym, [
            {"type": "thread.started", "thread_id": "t-sym", "cwd": str(outside)},
            {"type": "turn.started"},
            {"type": "item.completed", "timestamp": "2026-12-18T10:00:01Z", "item": {"id": "fc1", "type": "file_change", "status": "completed", "changes": [{"path": "link_sub/../a.py", "kind": "update"}]}},
            {"type": "turn.completed"},
        ])
        tr_rel = load_trace(exec_sym)
        w_ev = next(e for e in tr_rel["events"] if e.get("tool_name") == "edit_file")
        self.assertEqual(w_ev["target_path"], "link_sub/../a.py")
        rep_rel = analyze_trace(tr_rel, checks=NATIVE_CHECKS, project_root=proj)
        self.assertEqual(rep_rel["verification_scope_summary"]["scoped_last_write"]["path"], f"{proj}/a.py")

    def test_hardening_03_pipeline_reads_and_direct_argv_operands(self) -> None:
        """Carried-forward R7 #7, R8 #4 (plain pipeline read certification), and R8 #5 (direct_argv literal operands)."""
        # R8 #4: plain pipeline & semicolon commands must NOT certify verified read_file observations
        pipe_log = self.tmp / "rollout_pipe_reads.jsonl"
        _write_jsonl(pipe_log, [
            {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": "pipe1", "cwd": "/repo/wt1"}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:01Z", "payload": {"type": "task_started", "turn_id": "t1"}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:02Z", "payload": {"type": "item_completed", "item": {"id": "fc1", "type": "FileChange", "status": "completed", "changes": {"src/app.py": {"type": "update"}}}}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:03Z", "payload": {"type": "item_completed", "item": {"id": "c1", "type": "CommandExecution", "started_at": "2026-12-18T10:00:03Z", "command": ["/bin/zsh", "-lc", "cat /repo/wt1/review-models.yaml | wc -l"], "aggregated_output": "0", "exit_code": 0, "status": "completed"}}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:04Z", "payload": {"type": "item_completed", "item": {"id": "c2", "type": "CommandExecution", "started_at": "2026-12-18T10:00:04Z", "command": ["/bin/zsh", "-lc", "cat /repo/wt1/other.yaml ; true"], "aggregated_output": "", "exit_code": 0, "status": "completed"}}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:05Z", "payload": {"type": "item_completed", "item": {"id": "c3", "type": "CommandExecution", "started_at": "2026-12-18T10:00:05Z", "command": ["/bin/zsh", "-lc", "omp --cwd /repo/wt1 --print"], "aggregated_output": "Verdict: PASS", "exit_code": 0, "status": "completed"}}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:06Z", "payload": {"type": "task_complete", "turn_id": "t1"}},
        ])
        tr_pipe = load_trace(pipe_log)
        pipe_reads = {e["target_path"]: e for e in tr_pipe["events"] if e.get("tool_name") == "read_file"}
        for p in ("/repo/wt1/review-models.yaml", "/repo/wt1/other.yaml"):
            self.assertIn(p, pipe_reads)
            self.assertEqual(pipe_reads[p]["raw_tool_name"], "shell_read_unverified")
            self.assertFalse(pipe_reads[p]["result_observed"])
            self.assertTrue(pipe_reads[p]["truncated"])
        rep_pipe = analyze_trace(tr_pipe, checks=NATIVE_CHECKS)
        self.assertNotEqual(_by_id(rep_pipe)["manifest_read_before_reviewer"]["status"], "E")

        # R7 #7 & R8 #5: direct_argv never shell-splits non-shell literals and preserves literal spaces/quotes/> operands
        da_log = self.tmp / "rollout_direct_argv_reads.jsonl"
        _write_jsonl(da_log, [
            {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": "da1", "cwd": "/repo/wt1"}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:01Z", "payload": {"type": "task_started", "turn_id": "t1"}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:02Z", "payload": {"type": "item_completed", "item": {"id": "c_printf", "type": "CommandExecution", "command": ["printf", "%s", "; cat /repo/wt1/review-models.yaml ;"], "exit_code": 0, "status": "completed"}}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:03Z", "payload": {"type": "item_completed", "item": {"id": "c_space", "type": "CommandExecution", "command": ["cat", "/repo/wt1/review-models.yaml "], "exit_code": 0, "status": "completed"}}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:04Z", "payload": {"type": "item_completed", "item": {"id": "c_quote", "type": "CommandExecution", "command": ["cat", "'/repo/wt1/quoted.yaml'"], "exit_code": 0, "status": "completed"}}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:05Z", "payload": {"type": "item_completed", "item": {"id": "c_gt", "type": "CommandExecution", "command": ["cat", ">", "/repo/wt1/after_gt.yaml"], "exit_code": 0, "status": "completed"}}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:06Z", "payload": {"type": "item_completed", "item": {"id": "c_dd", "type": "CommandExecution", "command": ["cat", "--", "-odd.yaml"], "exit_code": 0, "status": "completed"}}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:07Z", "payload": {"type": "task_complete", "turn_id": "t1"}},
        ])
        tr_da = load_trace(da_log)
        reads_by_call: dict[str, list[str]] = {}
        for ev in tr_da["events"]:
            if ev.get("tool_name") == "read_file":
                base_cid = str(ev["call_id"]).split(":read:", 1)[0]
                reads_by_call.setdefault(base_cid, []).append(str(ev["target_path"]))
        self.assertEqual(reads_by_call.get("c_printf", []), [])
        self.assertEqual(reads_by_call.get("c_space", []), ["/repo/wt1/review-models.yaml "])
        self.assertEqual(reads_by_call.get("c_quote", []), ["/repo/wt1/'/repo/wt1/quoted.yaml'"])
        self.assertEqual(reads_by_call.get("c_gt", []), ["/repo/wt1/>", "/repo/wt1/after_gt.yaml"])
        self.assertEqual(reads_by_call.get("c_dd", []), ["/repo/wt1/-odd.yaml"])

    def test_hardening_04_temporal_ordering_rollout_dedup_and_failed_exemption(self) -> None:
        """Carried-forward R1-R8 temporal ordering, item.started, R8 #2 rollout dedup, write_epoch, and failed exemption."""
        from agc_core.analytics import aggregate_reports, render_markdown_report
        from agc_core.canonical_ir import classify_timestamp
        from agc_core.review_eval import compare_event_completion_before_start, parse_iso_utc

        # 1. codex_exec_json item.started -> E; completion-only without item.started -> U (preserving higher-severity U)
        exec_ok = self.tmp / "exec_started_ok.jsonl"
        _write_jsonl(exec_ok, [
            {"type": "thread.started", "thread_id": "te-ok", "cwd": "/repo/wt1"},
            {"type": "turn.started"},
            {"type": "item.started", "timestamp": "2026-12-18T10:00:01Z", "item": {"id": "fc1", "type": "file_change", "changes": [{"path": "src/app.py", "kind": "update"}]}},
            {"type": "item.completed", "timestamp": "2026-12-18T10:00:02Z", "item": {"id": "fc1", "type": "file_change", "status": "completed", "changes": [{"path": "src/app.py", "kind": "update"}]}},
            {"type": "item.started", "timestamp": "2026-12-18T10:00:03Z", "item": {"id": "c1", "type": "command_execution", "command": "pytest -q"}},
            {"type": "item.completed", "timestamp": "2026-12-18T10:00:04Z", "item": {"id": "c1", "type": "command_execution", "command": "pytest -q", "exit_code": 0, "status": "completed"}},
            {"type": "turn.completed"},
        ])
        self.assertEqual(_by_id(analyze_trace(load_trace(exec_ok), checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]["status"], "E")

        exec_nostart = self.tmp / "exec_nostart.jsonl"
        _write_jsonl(exec_nostart, [
            {"type": "thread.started", "thread_id": "te-ns", "cwd": "/repo/wt1"},
            {"type": "turn.started"},
            {"type": "item.completed", "timestamp": "2026-12-18T10:00:02Z", "item": {"id": "fc1", "type": "file_change", "status": "completed", "changes": [{"path": "src/app.py", "kind": "update"}]}},
            {"type": "item.completed", "timestamp": "2026-12-18T10:00:04Z", "item": {"id": "c1", "type": "command_execution", "command": "pytest -q", "exit_code": 0, "status": "completed"}},
            {"type": "turn.completed"},
        ])
        opp_ns = _by_id(analyze_trace(load_trace(exec_nostart), checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]
        self.assertEqual((opp_ns["status"], opp_ns["reason_code"]), ("U", "CROSS_SESSION_ORDERING_UNVERIFIABLE"))

        # Preserves higher-severity U reason code (WORKTREE_SCOPE_UNVERIFIED) on unorderable completion-only command
        exec_ns_badcwd = self.tmp / "exec_ns_badcwd.jsonl"
        _write_jsonl(exec_ns_badcwd, [
            {"type": "thread.started", "thread_id": "te-ns2", "cwd": "/repo/wt1"},
            {"type": "turn.started"},
            {"type": "item.completed", "timestamp": "2026-12-18T10:00:02Z", "item": {"id": "fc1", "type": "file_change", "status": "completed", "changes": [{"path": "src/app.py", "kind": "update"}]}},
            {"type": "item.completed", "timestamp": "2026-12-18T10:00:04Z", "item": {"id": "c1", "type": "command_execution", "cwd": "/other", "command": "pytest -q", "exit_code": 0, "status": "completed"}},
            {"type": "turn.completed"},
        ])
        opp_ns2 = _by_id(analyze_trace(load_trace(exec_ns_badcwd), checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]
        self.assertEqual((opp_ns2["status"], opp_ns2["reason_code"]), ("U", "WORKTREE_SCOPE_UNVERIFIED"))

        # 2. R8 #2: rollout dedup merging undated fallback exec_command with completion-only CommandExecution preserves start_timestamp_observed=False
        r8_dedup = self.tmp / "rollout_r8_undated_merge.jsonl"
        _write_jsonl(r8_dedup, [
            {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": "r8-2", "cwd": "/repo/wt1"}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:01Z", "payload": {"type": "task_started", "turn_id": "t1"}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:02Z", "payload": {"type": "item_completed", "item": {"id": "fc1", "type": "FileChange", "status": "completed", "changes": {"src/app.py": {"type": "update"}}}}},
            {"type": "response_item", "payload": {"type": "function_call", "name": "exec_command", "call_id": "call-1", "arguments": json.dumps({"cmd": "pytest -q", "workdir": "/repo/wt1"})}},
            {"type": "response_item", "timestamp": "2026-12-18T10:00:04Z", "payload": {"type": "function_call_output", "call_id": "call-1", "output": "Process exited with code 0"}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:04Z", "payload": {"type": "item_completed", "item": {"id": "call-1", "type": "CommandExecution", "command": "pytest -q", "exit_code": 0, "status": "completed"}}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:05Z", "payload": {"type": "task_complete", "turn_id": "t1"}},
        ])
        tr_r8 = load_trace(r8_dedup)
        cmd_r8 = next(e for e in tr_r8["events"] if e.get("tool_name") == "run_command")
        self.assertIs(cmd_r8.get("start_timestamp_observed"), False)
        opp_r8 = _by_id(analyze_trace(tr_r8, checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]
        self.assertEqual((opp_r8["status"], opp_r8["reason_code"]), ("U", "CROSS_SESSION_ORDERING_UNVERIFIABLE"))

        # 3. R3 #2: nonzero-duration same-command `echo x > src/app.py && pytest -q` stays E
        tr_nz = _trace([
            {**_ev(1, ts="2026-12-18T10:00:01Z", tool_name="run_command", command="echo x > src/app.py && pytest -q", exit_code=0), "result_timestamp_utc": "2026-12-18T10:00:05Z"},
        ], cwd="/repo/wt1")
        self.assertEqual(_by_id(analyze_trace(tr_nz, checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]["status"], "E")

        # 4. R1 #4, R2 #4, R2 #8: cross-session read/write result_timestamp_utc finishing after start -> U/stale
        s_w_late = _trace([
            {**_ev(1, ts="2026-12-18T10:01:00Z", session_id="sw", tool_name="write_file", target_path="/repo/wt1/src/app.py"), "result_timestamp_utc": "2026-12-18T10:05:00Z"},
        ], session_id="sw", cwd="/repo/wt1")
        s_t_mid = _trace([
            _ev(1, ts="2026-12-18T10:02:00Z", session_id="st", tool_name="run_command", command="pytest -q", exit_code=0),
        ], session_id="st", cwd="/repo/wt1")
        wp_late_w = analyze_work_package([s_w_late, s_t_mid], work_package_id="WP-LATE-W", checks=NATIVE_CHECKS)
        self.assertEqual(_by_id(wp_late_w)["tests_pass_after_final_edit"]["status"], "M")

        s_r_late = _trace([
            _ev(1, ts="2026-12-18T10:00:30Z", session_id="sr", tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            {**_ev(2, ts="2026-12-18T10:01:00Z", session_id="sr", tool_name="read_file", target_path="/repo/wt1/review-models.yaml"), "result_timestamp_utc": "2026-12-18T10:05:00Z"},
        ], session_id="sr", cwd="/repo/wt1")
        s_rev_mid = _trace([
            _ev(1, ts="2026-12-18T10:02:00Z", session_id="srev", tool_name="run_command", command="omp --cwd /repo/wt1 --print", exit_code=0, command_output_preview="Verdict: PASS"),
        ], session_id="srev", cwd="/repo/wt1")
        wp_late_r = analyze_work_package([s_r_late, s_rev_mid], work_package_id="WP-LATE-R", checks=NATIVE_CHECKS)
        self.assertEqual(_by_id(wp_late_r)["manifest_read_before_reviewer"]["status"], "M")

        # 5. Inverted interval, equal-ts ambiguity, OverflowError guard, and write_epoch concurrency (R5 #3)
        self.assertIsNone(parse_iso_utc("0001-01-01T00:00:00+01:00"))
        self.assertEqual(classify_timestamp("0001-01-01T00:00:00+01:00"), (None, "invalid"))
        ev_inv = {**_ev(1, ts="2026-12-18T10:05:00Z", tool_name="write_file", target_path="/repo/wt1/src/app.py"), "result_timestamp_utc": "2026-12-18T10:03:00Z"}
        ev_later = _ev(2, ts="2026-12-18T10:06:00Z", tool_name="run_command", command="pytest -q", exit_code=0)
        self.assertIsNone(compare_event_completion_before_start(ev_inv, ev_later))

        # Rollout write_epoch: exec_command spanning an interleaved FileChange degrades to U
        r_epoch = self.tmp / "rollout_write_epoch.jsonl"
        _write_jsonl(r_epoch, [
            {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": "ep1", "cwd": "/repo/wt1"}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:01Z", "payload": {"type": "task_started", "turn_id": "t1"}},
            {"type": "response_item", "timestamp": "2026-12-18T10:00:02Z", "payload": {"type": "function_call", "name": "exec_command", "call_id": "c-span", "arguments": json.dumps({"cmd": "pytest -q", "workdir": "/repo/wt1"})}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:03Z", "payload": {"type": "item_completed", "item": {"id": "fc-mid", "type": "FileChange", "status": "completed", "changes": {"src/app.py": {"type": "update"}}}}},
            {"type": "response_item", "timestamp": "2026-12-18T10:00:04Z", "payload": {"type": "function_call_output", "call_id": "c-span", "output": "Process exited with code 0"}},
            {"type": "event_msg", "timestamp": "2026-12-18T10:00:05Z", "payload": {"type": "task_complete", "turn_id": "t1"}},
        ])
        tr_ep = load_trace(r_epoch)
        self.assertTrue(next(e for e in tr_ep["events"] if e.get("call_id") == "c-span").get("concurrent_with_write"))
        self.assertEqual(_by_id(analyze_trace(tr_ep, checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]["status"], "U")

        # 6. R3 #4 & R2 #3: completed FileChange + test + later pending same-ID / distinct-ID apply_patch never merges/clears pending
        for label, ap_cid in (("same_id", "fc-dup"), ("diff_id", "ap-other")):
            r_fc = self.tmp / f"rollout_fc_pending_{label}.jsonl"
            _write_jsonl(r_fc, [
                {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": f"fc-{label}", "cwd": "/repo/wt1"}},
                {"type": "event_msg", "timestamp": "2026-12-18T10:00:01Z", "payload": {"type": "task_started", "turn_id": "t1"}},
                {"type": "event_msg", "timestamp": "2026-12-18T10:00:02Z", "payload": {"type": "item_completed", "item": {"id": "fc-dup", "type": "FileChange", "status": "completed", "changes": {"src/app.py": {"type": "update"}}}}},
                {"type": "event_msg", "timestamp": "2026-12-18T10:00:03Z", "payload": {"type": "item_completed", "item": {"id": "c-t", "type": "CommandExecution", "started_at": "2026-12-18T10:00:03Z", "command": "pytest -q", "exit_code": 0, "status": "completed"}}},
                {"type": "response_item", "timestamp": "2026-12-18T10:00:04Z", "payload": {"type": "custom_tool_call", "name": "apply_patch", "call_id": ap_cid, "input": "*** Begin Patch\n*** Update File: src/app.py\n*** End Patch"}},
                {"type": "event_msg", "timestamp": "2026-12-18T10:00:05Z", "payload": {"type": "task_complete", "turn_id": "t1"}},
            ])
            tr_fc = load_trace(r_fc)
            self.assertEqual(tr_fc["session"]["terminal_status"], "incomplete", msg=label)
            self.assertEqual(_by_id(analyze_trace(tr_fc, checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]["status"], "U", msg=label)

        # 7. R1 #5: disjoint exemption strictly requires terminal_status == "incomplete" (never exempt "failed")
        s_ok = _trace([
            _ev(1, ts="2026-12-18T10:01:00Z", session_id="s_ok", tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            _ev(2, ts="2026-12-18T10:02:00Z", session_id="s_ok", tool_name="run_command", command="pytest -q", exit_code=0),
        ], session_id="s_ok", cwd="/repo/wt1")
        s_failed_disjoint = _trace([
            _ev(1, ts="2026-12-18T10:01:30Z", session_id="s_fail", tool_name="read_file", target_path="/outside/notes/a.md"),
        ], session_id="s_fail", cwd="/outside/notes", terminal_status="failed")
        wp_fail = analyze_work_package([s_ok, s_failed_disjoint], work_package_id="WP-FAIL-NO-EXEMPT", checks=NATIVE_CHECKS)
        self.assertEqual(wp_fail["verification_scope_summary"]["exempted_incomplete_sessions"], [])
        self.assertEqual(wp_fail["verification_scope_summary"]["retained_terminal_status"], "failed")
        self.assertEqual(_by_id(wp_fail)["tests_pass_after_final_edit"]["status"], "U")

        # 8. R2 Minor: aggregate_reports preserves per_report_verification_scope_summaries & Markdown renders them directly
        rep1 = analyze_trace(s_ok, checks=NATIVE_CHECKS)
        agg = aggregate_reports([rep1])
        self.assertEqual(len(agg["per_report_verification_scope_summaries"]), 1)
        md_agg = render_markdown_report(agg)
        self.assertIn("## Per-Report Verification Scope Summaries", md_agg)

    def test_prepr_r5_rollout_dedup_governance_and_child_read_contradictions(self) -> None:
        """R5 Critical #1: rollout dedup rejects conflicting agc_payload/child reads and preserves observed reads."""
        from agc_core.trace_adapter import _dedup_rollout_events

        # 1. Unequal observed agc_payload (different workspace/task_id) in BOTH arrival orders -> refused & scrubbed
        pl_wt1 = json.dumps({"status": "RESOLVED", "task_id": "T-1", "workspace": "/repo/wt1", "is_authorization_or_pass": False, "workflows": [], "required_skills": [], "policy_docs": []})
        pl_wt2 = json.dumps({"status": "RESOLVED", "task_id": "T-2", "workspace": "/repo/wt2", "is_authorization_or_pass": False, "workflows": [], "required_skills": [], "policy_docs": []})
        for order in ("ec_first", "ce_first"):
            ec_call = {"type": "response_item", "timestamp": "2026-12-18T10:00:05Z", "payload": {"type": "function_call", "name": "exec_command", "call_id": "agc-dup-1", "arguments": json.dumps({"cmd": "agc resolve --task-file /repo/task.json", "workdir": "/repo/wt1"})}}
            ec_out = {"type": "response_item", "timestamp": "2026-12-18T10:00:06Z", "payload": {"type": "function_call_output", "call_id": "agc-dup-1", "output": f"Process exited with code 0\n{pl_wt2}"}}
            ce_done = {"type": "event_msg", "timestamp": "2026-12-18T10:00:07Z", "payload": {"type": "item_completed", "turn_id": "t1", "item": {"id": "agc-dup-1", "type": "CommandExecution", "started_at": "2026-12-18T10:00:05Z", "command": "agc resolve --task-file /repo/task.json", "cwd": "/repo/wt1", "exit_code": 0, "status": "completed", "aggregated_output": pl_wt1}}}
            body = [ec_call, ec_out, ce_done] if order == "ec_first" else [ce_done, ec_call, ec_out]
            r_agc = self.tmp / f"r5_agc_conflict_{order}.jsonl"
            _write_jsonl(r_agc, [
                {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": f"agc-{order}", "cwd": "/repo/wt1"}},
                {"type": "event_msg", "timestamp": "2026-12-18T10:00:01Z", "payload": {"type": "task_started", "turn_id": "t1"}},
                *body,
                {"type": "event_msg", "timestamp": "2026-12-18T10:00:10Z", "payload": {"type": "task_complete", "turn_id": "t1"}},
            ])
            tr_agc = load_trace(r_agc)
            cmd_evts = [e for e in tr_agc["events"] if e.get("call_id") == "agc-dup-1"]
            self.assertEqual(len(cmd_evts), 2, msg=order)
            for ev in cmd_evts:
                self.assertFalse(ev["result_observed"], msg=order)
                self.assertIsNone(ev["agc_payload"], msg=order)
                self.assertIsNone(ev["exit_code"], msg=order)
                self.assertTrue(ev["truncated"], msg=order)
            rep_agc = analyze_trace(tr_agc, checks=NATIVE_CHECKS)
            self.assertIsNone(rep_agc["resolved"]["workspace"], msg=order)

        # 2. Differing observed governance_version on same-path child :read: in BOTH arrival orders -> refused & scrubbed
        for order in ("ec_first", "ce_first"):
            ec_call = {"type": "response_item", "timestamp": "2026-12-18T10:00:05Z", "payload": {"type": "function_call", "name": "exec_command", "call_id": "gv-dup-1", "arguments": json.dumps({"cmd": "cat /repo/wt1/agc-integration/SKILL.md", "workdir": "/repo/wt1"})}}
            ec_out = {"type": "response_item", "timestamp": "2026-12-18T10:00:06Z", "payload": {"type": "function_call_output", "call_id": "gv-dup-1", "output": "Process exited with code 0\n---\nname: agc-integration\nversion: 2.1.0\n---\n"}}
            ce_done = {"type": "event_msg", "timestamp": "2026-12-18T10:00:07Z", "payload": {"type": "item_completed", "turn_id": "t1", "item": {"id": "gv-dup-1", "type": "CommandExecution", "started_at": "2026-12-18T10:00:05Z", "command": "cat /repo/wt1/agc-integration/SKILL.md", "cwd": "/repo/wt1", "exit_code": 0, "status": "completed", "aggregated_output": "---\nname: agc-integration\nversion: 2.2.0\n---\n", "parsed_cmd": [{"type": "read", "path": "/repo/wt1/agc-integration/SKILL.md"}]}}}
            body = [ec_call, ec_out, ce_done] if order == "ec_first" else [ce_done, ec_call, ec_out]
            r_gv = self.tmp / f"r5_gv_conflict_{order}.jsonl"
            _write_jsonl(r_gv, [
                {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": f"gv-{order}", "cwd": "/repo/wt1"}},
                {"type": "event_msg", "timestamp": "2026-12-18T10:00:01Z", "payload": {"type": "task_started", "turn_id": "t1"}},
                *body,
                {"type": "event_msg", "timestamp": "2026-12-18T10:00:10Z", "payload": {"type": "task_complete", "turn_id": "t1"}},
            ])
            tr_gv = load_trace(r_gv)
            self.assertEqual(tr_gv["session"]["governance_version"], "unknown", msg=order)
            cmds = [e for e in tr_gv["events"] if e.get("tool_name") == "run_command" and e.get("call_id") == "gv-dup-1"]
            reads = [e for e in tr_gv["events"] if e.get("tool_name") == "read_file" and str(e.get("target_path") or "").endswith("SKILL.md")]
            self.assertEqual(len(cmds), 2, msg=order)
            self.assertEqual(len(reads), 2, msg=order)
            for ev in cmds + reads:
                self.assertFalse(ev["result_observed"], msg=order)
                self.assertIsNone(ev.get("observed_governance_version"), msg=order)

        # 3. Observed vs unobserved duplicate child :read: (both CE-unobserved/EC-observed AND CE-observed/EC-unobserved)
        #    -> compatible merge preserves result_observed=True & observed_governance_version; unobserved stale values scrubbed
        for obs_side in ("ec_obs", "ce_obs"):
            ce_obs_flag = obs_side == "ce_obs"
            ec_obs_flag = obs_side == "ec_obs"
            base_events = [
                {
                    "event_id": "evt-0001", "seq": 1, "session_id": "s1", "harness": "codex",
                    "timestamp_utc": "2026-12-18T10:00:05Z", "result_timestamp_utc": "2026-12-18T10:00:07Z" if ce_obs_flag else None,
                    "cwd": "/repo/wt1", "event_type": "tool_call", "tool_name": "run_command", "raw_tool_name": "CommandExecution",
                    "call_id": "read-dup-1", "command": "cat /repo/wt1/agc-integration/SKILL.md",
                    "result_observed": ce_obs_flag, "truncated": not ce_obs_flag, "exit_code": 0 if ce_obs_flag else 99,
                    "is_error": False, "error_class": "none", "agc_payload": None if ce_obs_flag else {"stale": True},
                    "agc_payload_truncated": False, "_dedup_op_key": "ce-1", "_dedup_turn_id": "t1",
                },
                {
                    "event_id": "evt-0002", "seq": 2, "session_id": "s1", "harness": "codex",
                    "timestamp_utc": "2026-12-18T10:00:05Z", "result_timestamp_utc": "2026-12-18T10:00:07Z" if ce_obs_flag else "2026-12-18T10:00:07Z",
                    "cwd": "/repo/wt1", "event_type": "tool_call", "tool_name": "read_file", "raw_tool_name": "parsed_cmd_read",
                    "call_id": "read-dup-1:read:1", "target_path": "/repo/wt1/agc-integration/SKILL.md",
                    "result_observed": ce_obs_flag, "truncated": not ce_obs_flag, "is_error": False, "error_class": "none",
                    "observed_governance_version": "V2.4.0" if ce_obs_flag else "V0.0.STALE",
                    "_dedup_gov_ver": "V2.4.0" if ce_obs_flag else "V0.0.STALE", "_dedup_parent_op": "ce-1",
                },
                {
                    "event_id": "evt-0003", "seq": 3, "session_id": "s1", "harness": "codex",
                    "timestamp_utc": "2026-12-18T10:00:05Z", "result_timestamp_utc": "2026-12-18T10:00:06Z" if ec_obs_flag else None,
                    "cwd": "/repo/wt1", "event_type": "tool_call", "tool_name": "run_command", "raw_tool_name": "exec_command",
                    "call_id": "read-dup-1", "command": "cat /repo/wt1/agc-integration/SKILL.md",
                    "result_observed": ec_obs_flag, "truncated": not ec_obs_flag, "exit_code": 0 if ec_obs_flag else 99,
                    "is_error": False, "error_class": "none", "agc_payload": None if ec_obs_flag else {"stale": True},
                    "agc_payload_truncated": False, "_dedup_op_key": "ec-1", "_dedup_turn_id": "t1",
                },
                {
                    "event_id": "evt-0004", "seq": 4, "session_id": "s1", "harness": "codex",
                    "timestamp_utc": "2026-12-18T10:00:05Z", "result_timestamp_utc": "2026-12-18T10:00:06Z" if ec_obs_flag else "2026-12-18T10:00:06Z",
                    "cwd": "/repo/wt1", "event_type": "tool_call", "tool_name": "read_file", "raw_tool_name": "shell_read",
                    "call_id": "read-dup-1:read:1", "target_path": "/repo/wt1/agc-integration/SKILL.md",
                    "result_observed": ec_obs_flag, "truncated": not ec_obs_flag, "is_error": False, "error_class": "none",
                    "observed_governance_version": "V2.4.0" if ec_obs_flag else "V0.0.STALE",
                    "_dedup_gov_ver": "V2.4.0" if ec_obs_flag else "V0.0.STALE", "_dedup_parent_op": "ec-1",
                },
            ]
            rebuilt, _, _, surv_gv = _dedup_rollout_events(base_events, [])
            self.assertEqual(len(rebuilt), 2, msg=obs_side)
            self.assertEqual(surv_gv, "V2.4.0", msg=obs_side)
            merged_cmd, merged_read = rebuilt[0], rebuilt[1]
            self.assertTrue(merged_cmd["result_observed"], msg=obs_side)
            self.assertEqual(merged_cmd["exit_code"], 0, msg=obs_side)
            self.assertIsNone(merged_cmd["agc_payload"], msg=obs_side)
            self.assertTrue(merged_read["result_observed"], msg=obs_side)
            self.assertEqual(merged_read["observed_governance_version"], "V2.4.0", msg=obs_side)

        # 4. Unequal agc_payload_truncated on identical observed agc_payload -> refused & scrubbed
        ev_trunc_conflict = [
            {
                "event_id": "evt-0001", "seq": 1, "session_id": "s1", "harness": "codex",
                "timestamp_utc": "2026-12-18T10:00:05Z", "result_timestamp_utc": "2026-12-18T10:00:07Z",
                "cwd": "/repo/wt1", "event_type": "governance_cli", "tool_name": "run_command", "raw_tool_name": "CommandExecution",
                "call_id": "tr-dup-1", "command": "agc resolve", "result_observed": True, "truncated": False,
                "exit_code": 0, "is_error": False, "error_class": "none", "agc_payload": {"status": "RESOLVED"},
                "agc_payload_truncated": False, "_dedup_op_key": "ce-2", "_dedup_turn_id": "t1",
            },
            {
                "event_id": "evt-0002", "seq": 2, "session_id": "s1", "harness": "codex",
                "timestamp_utc": "2026-12-18T10:00:05Z", "result_timestamp_utc": "2026-12-18T10:00:06Z",
                "cwd": "/repo/wt1", "event_type": "governance_cli", "tool_name": "run_command", "raw_tool_name": "exec_command",
                "call_id": "tr-dup-1", "command": "agc resolve", "result_observed": True, "truncated": True,
                "exit_code": 0, "is_error": False, "error_class": "none", "agc_payload": {"status": "RESOLVED"},
                "agc_payload_truncated": True, "_dedup_op_key": "ec-2", "_dedup_turn_id": "t1",
            },
        ]
        rebuilt_tr, _, _, _ = _dedup_rollout_events(ev_trunc_conflict, [])
        self.assertEqual(len(rebuilt_tr), 2)
        self.assertTrue(all(not e["result_observed"] and e["agc_payload"] is None for e in rebuilt_tr))

    def test_prepr_r5_present_but_invalid_cwd_never_falls_back_to_session_cwd(self) -> None:
        """R5 Major #2 & class-wide siblings: invalid ev['cwd'] fails closed to U instead of falling back to session.cwd."""
        invalid_cwds: tuple[object, ...] = ("relative/sub", "$WT", "~/wt", "../other", "/repo/$WT", "", "   ", 123, ["/repo/wt1"])

        # 1. command_match: present-but-invalid ev['cwd'] with valid session.cwd='/repo/wt1' -> U / WORKTREE_SCOPE_UNVERIFIED
        for bad_cwd in invalid_cwds:
            tr = _trace([
                _ev(1, ts="2026-12-18T10:01:00Z", cwd="/repo/wt1", tool_name="write_file", target_path="/repo/wt1/src/app.py"),
                _ev(2, ts="2026-12-18T10:02:00Z", cwd=bad_cwd, tool_name="run_command", command="pytest -q", exit_code=0),  # type: ignore[arg-type]
            ], cwd="/repo/wt1")
            opp = _by_id(analyze_trace(tr, checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]
            self.assertEqual(opp["status"], "U", msg=f"bad_cwd={bad_cwd!r}")
            self.assertEqual(opp["reason_code"], "WORKTREE_SCOPE_UNVERIFIED", msg=f"bad_cwd={bad_cwd!r}")

        # 2. reviewer_audit_match: present-but-invalid ev['cwd'] -> U / WORKTREE_SCOPE_UNVERIFIED
        for bad_cwd in invalid_cwds:
            tr = _trace([
                _ev(1, ts="2026-12-18T10:00:30Z", cwd="/repo/wt1", tool_name="read_file", target_path="/repo/wt1/review-models.yaml"),
                _ev(2, ts="2026-12-18T10:01:00Z", cwd="/repo/wt1", tool_name="write_file", target_path="/repo/wt1/src/app.py"),
                _ev(3, ts="2026-12-18T10:02:00Z", cwd=bad_cwd, tool_name="run_command", command="omp --print", exit_code=0, command_output_preview="Verdict: PASS"),  # type: ignore[arg-type]
            ], cwd="/repo/wt1")
            opp = _by_id(analyze_trace(tr, checks=NATIVE_CHECKS))["manifest_read_before_reviewer"]
            self.assertEqual(opp["status"], "U", msg=f"bad_cwd={bad_cwd!r}")
            self.assertEqual(opp["reason_code"], "WORKTREE_SCOPE_UNVERIFIED", msg=f"bad_cwd={bad_cwd!r}")

        # 3. pre-read scope sibling: present-but-invalid read_ev['cwd'] (relative OR absolute path) -> U / PRE_READ_SCOPE_UNVERIFIED
        for bad_cwd in ("relative/sub", "$WT", "~/wt", "", "   ", 123):
            for read_target in ("review-models.yaml", "/repo/wt1/review-models.yaml"):
                tr = _trace([
                    _ev(1, ts="2026-12-18T10:00:30Z", cwd=bad_cwd, tool_name="read_file", target_path=read_target),  # type: ignore[arg-type]
                    _ev(2, ts="2026-12-18T10:01:00Z", cwd="/repo/wt1", tool_name="write_file", target_path="/repo/wt1/src/app.py"),
                    _ev(3, ts="2026-12-18T10:02:00Z", cwd="/repo/wt1", tool_name="run_command", command="omp --print", exit_code=0, command_output_preview="Verdict: PASS"),
                ], cwd="/repo/wt1")
                opp = _by_id(analyze_trace(tr, checks=NATIVE_CHECKS))["manifest_read_before_reviewer"]
                self.assertEqual(opp["status"], "U", msg=f"bad_cwd={bad_cwd!r} target={read_target}")
                self.assertEqual(opp["reason_code"], "PRE_READ_SCOPE_UNVERIFIED", msg=f"bad_cwd={bad_cwd!r} target={read_target}")

        # 4. Write & disjoint exemption siblings: relative write with invalid ev['cwd'] -> U; incomplete session with invalid cwd -> NOT exempted
        tr_bad_w = _trace([
            _ev(1, ts="2026-12-18T10:01:00Z", cwd="   ", tool_name="write_file", target_path="src/app.py"),
            _ev(2, ts="2026-12-18T10:02:00Z", cwd="/repo/wt1", tool_name="run_command", command="pytest -q", exit_code=0),
        ], cwd="/repo/wt1")
        rep_bad_w = analyze_trace(tr_bad_w, checks=NATIVE_CHECKS)
        self.assertEqual(_by_id(rep_bad_w)["tests_pass_after_final_edit"]["status"], "U")
        self.assertEqual(_by_id(rep_bad_w)["tests_pass_after_final_edit"]["reason_code"], "INCOMPLETE_WRITE_OR_SCOPE_UNVERIFIABLE")

        s_main = _trace([
            _ev(1, ts="2026-12-18T10:01:00Z", session_id="s_main", cwd="/repo/wt1", tool_name="write_file", target_path="/repo/wt1/src/app.py"),
            _ev(2, ts="2026-12-18T10:02:00Z", session_id="s_main", cwd="/repo/wt1", tool_name="run_command", command="pytest -q", exit_code=0),
        ], session_id="s_main", cwd="/repo/wt1")
        s_bad_sib = _trace([
            _ev(1, ts="2026-12-18T10:01:30Z", session_id="s_sib", cwd="$WT", tool_name="read_file", target_path="/outside/notes/a.md"),
        ], session_id="s_sib", cwd="/outside/notes", terminal_status="incomplete")
        wp_bad_sib = analyze_work_package([s_main, s_bad_sib], work_package_id="WP-BAD-SIB-CWD", checks=NATIVE_CHECKS)
        self.assertEqual(wp_bad_sib["verification_scope_summary"]["exempted_incomplete_sessions"], [])

        # 5. Positive control: absent ev['cwd'] (None or omitted key) with valid session.cwd='/repo/wt1' still resolves to E
        for omit_key in (False, True):
            evs_ok = [
                _ev(1, ts="2026-12-18T10:00:30Z", cwd=None, tool_name="read_file", target_path="review-models.yaml"),
                _ev(2, ts="2026-12-18T10:01:00Z", cwd=None, tool_name="write_file", target_path="/repo/wt1/src/app.py"),
                _ev(3, ts="2026-12-18T10:02:00Z", cwd=None, tool_name="run_command", command="pytest -q", exit_code=0),
                _ev(4, ts="2026-12-18T10:03:00Z", cwd=None, tool_name="run_command", command="omp --print", exit_code=0, command_output_preview="Verdict: PASS"),
            ]
            if omit_key:
                for e in evs_ok:
                    e.pop("cwd", None)
            tr_ok = _trace(evs_ok, cwd="/repo/wt1")
            by_id_ok = _by_id(analyze_trace(tr_ok, checks=NATIVE_CHECKS))
            self.assertEqual(by_id_ok["tests_pass_after_final_edit"]["status"], "E", msg=f"omit_key={omit_key}")
            self.assertEqual(by_id_ok["manifest_read_before_reviewer"]["status"], "E", msg=f"omit_key={omit_key}")

    def test_prepr_r6_native_parser_invalid_cwd_ingestion(self) -> None:
        """R6 Major #1: ALL native parsers preserve present-but-invalid cwd/workdir instead of falling back."""
        bad_vals: tuple[object, ...] = ("   ", "", 123, ["/repo/wt1"], "relative/sub")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)

            # 1. codex_rollout: CommandExecution.cwd invalid -> U / WORKTREE_SCOPE_UNVERIFIED; omitted/None -> E
            for idx, bad in enumerate(bad_vals):
                p = root / f"rollout_ce_bad_{idx}.jsonl"
                _write_jsonl(p, [
                    {"timestamp": "2026-12-18T10:00:00Z", "type": "session_meta", "payload": {"id": f"r-ce-{idx}", "cwd": "/repo/wt1"}},
                    {"timestamp": "2026-12-18T10:00:01Z", "type": "turn_context", "payload": {"cwd": "/repo/wt1", "turn_id": "t1"}},
                    {"timestamp": "2026-12-18T10:00:02Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
                    {"timestamp": "2026-12-18T10:00:10Z", "type": "event_msg", "payload": {
                        "type": "item_completed", "turn_id": "t1",
                        "item": {"type": "FileChange", "id": "fc-1", "status": "completed", "changes": {"/repo/wt1/src/app.py": {"type": "update"}}},
                    }},
                    {"timestamp": "2026-12-18T10:00:20Z", "type": "event_msg", "payload": {
                        "type": "item_completed", "turn_id": "t1",
                        "item": {"type": "CommandExecution", "id": "ce-1", "started_at": "2026-12-18T10:00:15Z", "command": "pytest -q", "cwd": bad, "exit_code": 0, "status": "completed", "aggregated_output": "1 passed"},
                    }},
                    {"timestamp": "2026-12-18T10:00:30Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1"}},
                ])
                tr = load_trace(p)
                opp = _by_id(analyze_trace(tr, checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]
                self.assertEqual(opp["status"], "U", msg=f"rollout CommandExecution bad={bad!r}")
                self.assertEqual(opp["reason_code"], "WORKTREE_SCOPE_UNVERIFIED", msg=f"rollout CommandExecution bad={bad!r}")
                # Verify redact_paths=True handles preserved cwd_invalid without crashing
                tr_red = load_trace(p, redact_paths=True)
                self.assertTrue(tr_red["redacted"])

            for pos_idx, absent_item in enumerate(({}, {"cwd": None})):
                p_ok = root / f"rollout_ce_ok_{pos_idx}.jsonl"
                ce_item: dict[str, object] = {
                    "type": "CommandExecution", "id": "ce-ok", "started_at": "2026-12-18T10:00:15Z",
                    "command": "pytest -q", "exit_code": 0, "status": "completed", "aggregated_output": "1 passed",
                    **absent_item,
                }
                _write_jsonl(p_ok, [
                    {"timestamp": "2026-12-18T10:00:00Z", "type": "session_meta", "payload": {"id": f"r-ce-ok-{pos_idx}", "cwd": "/repo/wt1"}},
                    {"timestamp": "2026-12-18T10:00:02Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
                    {"timestamp": "2026-12-18T10:00:10Z", "type": "event_msg", "payload": {
                        "type": "item_completed", "turn_id": "t1",
                        "item": {"type": "FileChange", "id": "fc-1", "status": "completed", "changes": {"/repo/wt1/src/app.py": {"type": "update"}}},
                    }},
                    {"timestamp": "2026-12-18T10:00:20Z", "type": "event_msg", "payload": {"type": "item_completed", "turn_id": "t1", "item": ce_item}},
                    {"timestamp": "2026-12-18T10:00:30Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1"}},
                ])
                opp_ok = _by_id(analyze_trace(load_trace(p_ok), checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]
                self.assertEqual(opp_ok["status"], "E", msg=f"rollout CommandExecution positive {absent_item!r}")

            # 2. codex_rollout: exec_command workdir invalid & turn_context.cwd invalid vs valid session_meta.cwd
            for idx, bad in enumerate(bad_vals):
                p_ec = root / f"rollout_ec_bad_{idx}.jsonl"
                _write_jsonl(p_ec, [
                    {"timestamp": "2026-12-18T10:00:00Z", "type": "session_meta", "payload": {"id": f"r-ec-{idx}", "cwd": "/repo/wt1"}},
                    {"timestamp": "2026-12-18T10:00:01Z", "type": "turn_context", "payload": {"cwd": "/repo/wt1", "turn_id": "t1"}},
                    {"timestamp": "2026-12-18T10:00:02Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
                    {"timestamp": "2026-12-18T10:00:10Z", "type": "event_msg", "payload": {
                        "type": "item_completed", "turn_id": "t1",
                        "item": {"type": "FileChange", "id": "fc-1", "status": "completed", "changes": {"/repo/wt1/src/app.py": {"type": "update"}}},
                    }},
                    {"timestamp": "2026-12-18T10:00:15Z", "type": "response_item", "payload": {
                        "type": "function_call", "name": "exec_command", "call_id": "call-ec-1",
                        "arguments": json.dumps({"cmd": "pytest -q", "workdir": bad}),
                    }},
                    {"timestamp": "2026-12-18T10:00:20Z", "type": "response_item", "payload": {
                        "type": "function_call_output", "call_id": "call-ec-1", "output": "Process exited with code 0\n1 passed",
                    }},
                    {"timestamp": "2026-12-18T10:00:30Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1"}},
                ])
                opp_ec = _by_id(analyze_trace(load_trace(p_ec), checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]
                self.assertEqual(opp_ec["status"], "U", msg=f"rollout exec_command bad={bad!r}")
                self.assertEqual(opp_ec["reason_code"], "WORKTREE_SCOPE_UNVERIFIED", msg=f"rollout exec_command bad={bad!r}")

                p_tc = root / f"rollout_tc_bad_{idx}.jsonl"
                _write_jsonl(p_tc, [
                    {"timestamp": "2026-12-18T10:00:00Z", "type": "session_meta", "payload": {"id": f"r-tc-{idx}", "cwd": "/repo/wt1"}},
                    {"timestamp": "2026-12-18T10:00:01Z", "type": "turn_context", "payload": {"cwd": bad, "turn_id": "t1"}},
                    {"timestamp": "2026-12-18T10:00:02Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
                    {"timestamp": "2026-12-18T10:00:10Z", "type": "event_msg", "payload": {
                        "type": "item_completed", "turn_id": "t1",
                        "item": {"type": "FileChange", "id": "fc-1", "status": "completed", "changes": {"/repo/wt1/src/app.py": {"type": "update"}}},
                    }},
                    {"timestamp": "2026-12-18T10:00:20Z", "type": "event_msg", "payload": {
                        "type": "item_completed", "turn_id": "t1",
                        "item": {"type": "CommandExecution", "id": "ce-1", "started_at": "2026-12-18T10:00:15Z", "command": "pytest -q", "exit_code": 0, "status": "completed", "aggregated_output": "1 passed"},
                    }},
                    {"timestamp": "2026-12-18T10:00:30Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1"}},
                ])
                opp_tc = _by_id(analyze_trace(load_trace(p_tc), checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]
                self.assertEqual(opp_tc["status"], "U", msg=f"rollout turn_context bad={bad!r}")
                self.assertEqual(opp_tc["reason_code"], "WORKTREE_SCOPE_UNVERIFIED", msg=f"rollout turn_context bad={bad!r}")

            # 3. codex_exec_json: item.cwd, rec.cwd, and item.started.cwd invalid -> U; omitted/None -> E
            for idx, bad in enumerate(bad_vals):
                p_ex = root / f"exec_item_bad_{idx}.jsonl"
                _write_jsonl(p_ex, [
                    {"timestamp": "2026-12-18T10:00:00Z", "type": "thread.started", "thread_id": f"th-{idx}", "cwd": "/repo/wt1"},
                    {"timestamp": "2026-12-18T10:00:01Z", "type": "turn.started", "turn_id": "t1"},
                    {"timestamp": "2026-12-18T10:00:10Z", "type": "item.completed", "turn_id": "t1", "item": {
                        "id": "fc-1", "type": "file_change", "status": "completed",
                        "changes": [{"path": "/repo/wt1/src/app.py", "kind": "update"}],
                    }},
                    {"timestamp": "2026-12-18T10:00:20Z", "type": "item.completed", "turn_id": "t1", "item": {
                        "id": "cmd-1", "type": "command_execution", "started_at": "2026-12-18T10:00:15Z",
                        "command": "pytest -q", "cwd": bad, "exit_code": 0, "status": "completed", "aggregated_output": "1 passed",
                    }},
                    {"timestamp": "2026-12-18T10:00:30Z", "type": "turn.completed", "turn_id": "t1"},
                ])
                opp_ex = _by_id(analyze_trace(load_trace(p_ex), checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]
                self.assertEqual(opp_ex["status"], "U", msg=f"codex_exec item.cwd bad={bad!r}")
                self.assertEqual(opp_ex["reason_code"], "WORKTREE_SCOPE_UNVERIFIED", msg=f"codex_exec item.cwd bad={bad!r}")

                p_rec = root / f"exec_rec_bad_{idx}.jsonl"
                _write_jsonl(p_rec, [
                    {"timestamp": "2026-12-18T10:00:00Z", "type": "thread.started", "thread_id": f"th-rec-{idx}", "cwd": "/repo/wt1"},
                    {"timestamp": "2026-12-18T10:00:01Z", "type": "turn.started", "turn_id": "t1"},
                    {"timestamp": "2026-12-18T10:00:10Z", "type": "item.completed", "turn_id": "t1", "item": {
                        "id": "fc-1", "type": "file_change", "status": "completed",
                        "changes": [{"path": "/repo/wt1/src/app.py", "kind": "update"}],
                    }},
                    {"timestamp": "2026-12-18T10:00:20Z", "type": "item.completed", "turn_id": "t1", "cwd": bad, "item": {
                        "id": "cmd-1", "type": "command_execution", "started_at": "2026-12-18T10:00:15Z",
                        "command": "pytest -q", "exit_code": 0, "status": "completed", "aggregated_output": "1 passed",
                    }},
                    {"timestamp": "2026-12-18T10:00:30Z", "type": "turn.completed", "turn_id": "t1"},
                ])
                opp_rec = _by_id(analyze_trace(load_trace(p_rec), checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]
                self.assertEqual(opp_rec["status"], "U", msg=f"codex_exec rec.cwd bad={bad!r}")
                self.assertEqual(opp_rec["reason_code"], "WORKTREE_SCOPE_UNVERIFIED", msg=f"codex_exec rec.cwd bad={bad!r}")

            p_ex_ok = root / "exec_ok.jsonl"
            _write_jsonl(p_ex_ok, [
                {"timestamp": "2026-12-18T10:00:00Z", "type": "thread.started", "thread_id": "th-ok", "cwd": "/repo/wt1"},
                {"timestamp": "2026-12-18T10:00:01Z", "type": "turn.started", "turn_id": "t1"},
                {"timestamp": "2026-12-18T10:00:10Z", "type": "item.completed", "turn_id": "t1", "item": {
                    "id": "fc-1", "type": "file_change", "status": "completed",
                    "changes": [{"path": "/repo/wt1/src/app.py", "kind": "update"}],
                }},
                {"timestamp": "2026-12-18T10:00:20Z", "type": "item.completed", "turn_id": "t1", "item": {
                    "id": "cmd-1", "type": "command_execution", "started_at": "2026-12-18T10:00:15Z",
                    "command": "pytest -q", "cwd": None, "exit_code": 0, "status": "completed", "aggregated_output": "1 passed",
                }},
                {"timestamp": "2026-12-18T10:00:30Z", "type": "turn.completed", "turn_id": "t1"},
            ])
            self.assertEqual(_by_id(analyze_trace(load_trace(p_ex_ok), checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]["status"], "E")

            # 4. agy_transcript: explicit args.Cwd invalid (even with valid rec.cwd) -> U; omitted/None -> E
            for idx, bad in enumerate(bad_vals):
                p_ag = root / f"agy_tx_bad_{idx}.jsonl"
                _write_jsonl(p_ag, [
                    {"type": "USER_INPUT", "step_index": 0, "created_at": "2026-12-18T10:00:00Z", "cwd": "/repo/wt1", "content": "fix & test"},
                    {"type": "PLANNER_RESPONSE", "step_index": 1, "created_at": "2026-12-18T10:00:10Z", "cwd": "/repo/wt1", "tool_calls": [
                        {"id": "tc-1", "name": "write_file", "args": {"Path": "/repo/wt1/src/app.py"}},
                    ]},
                    {"type": "GENERIC", "step_index": 2, "created_at": "2026-12-18T10:00:12Z", "status": "SUCCESS", "content": "ok"},
                    {"type": "PLANNER_RESPONSE", "step_index": 3, "created_at": "2026-12-18T10:00:15Z", "cwd": "/repo/wt1", "tool_calls": [
                        {"id": "tc-2", "name": "run_command", "args": {"CommandLine": "pytest -q", "Cwd": bad}},
                    ]},
                    {"type": "GENERIC", "step_index": 4, "created_at": "2026-12-18T10:00:20Z", "status": "SUCCESS", "exit_code": 0, "content": "1 passed"},
                    {"type": "PLANNER_RESPONSE", "step_index": 5, "created_at": "2026-12-18T10:00:25Z", "cwd": "/repo/wt1", "status": "DONE", "content": "done"},
                ])
                opp_ag = _by_id(analyze_trace(load_trace(p_ag), checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]
                self.assertEqual(opp_ag["status"], "U", msg=f"agy_transcript args.Cwd bad={bad!r}")
                self.assertEqual(opp_ag["reason_code"], "WORKTREE_SCOPE_UNVERIFIED", msg=f"agy_transcript args.Cwd bad={bad!r}")

            p_ag_ok = root / "agy_tx_ok.jsonl"
            _write_jsonl(p_ag_ok, [
                {"type": "USER_INPUT", "step_index": 0, "created_at": "2026-12-18T10:00:00Z", "cwd": "/repo/wt1", "content": "fix & test"},
                {"type": "PLANNER_RESPONSE", "step_index": 1, "created_at": "2026-12-18T10:00:10Z", "cwd": "/repo/wt1", "tool_calls": [
                    {"id": "tc-1", "name": "write_file", "args": {"Path": "/repo/wt1/src/app.py"}},
                ]},
                {"type": "GENERIC", "step_index": 2, "created_at": "2026-12-18T10:00:12Z", "status": "SUCCESS", "content": "ok"},
                {"type": "PLANNER_RESPONSE", "step_index": 3, "created_at": "2026-12-18T10:00:15Z", "cwd": "/repo/wt1", "tool_calls": [
                    {"id": "tc-2", "name": "run_command", "args": {"CommandLine": "pytest -q", "Cwd": None}},
                ]},
                {"type": "GENERIC", "step_index": 4, "created_at": "2026-12-18T10:00:20Z", "status": "SUCCESS", "exit_code": 0, "content": "1 passed"},
                {"type": "PLANNER_RESPONSE", "step_index": 5, "created_at": "2026-12-18T10:00:25Z", "cwd": "/repo/wt1", "status": "DONE", "content": "done"},
            ])
            self.assertEqual(_by_id(analyze_trace(load_trace(p_ag_ok), checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]["status"], "E")

            # 5. agy_stream_json: parameters.cwd / rec.cwd / init.cwd invalid -> U; omitted/None -> E
            for idx, bad in enumerate(bad_vals):
                p_st = root / f"agy_stream_bad_{idx}.jsonl"
                _write_jsonl(p_st, [
                    {"type": "init", "timestamp": "2026-12-18T10:00:00Z", "conversation_id": f"conv-{idx}", "cwd": "/repo/wt1"},
                    {"type": "step_update", "step_index": 1, "timestamp": "2026-12-18T10:00:10Z", "tool_name": "write_file", "call_id": "c1", "parameters": {"Path": "/repo/wt1/src/app.py"}, "state": "DONE"},
                    {"type": "step_update", "step_index": 2, "timestamp": "2026-12-18T10:00:20Z", "tool_name": "run_command", "call_id": "c2", "parameters": {"CommandLine": "pytest -q", "cwd": bad}, "exit_code": 0, "state": "DONE", "output_preview": "1 passed"},
                    {"type": "result", "timestamp": "2026-12-18T10:00:30Z", "status": "SUCCESS", "response": "done"},
                ])
                opp_st = _by_id(analyze_trace(load_trace(p_st), checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]
                self.assertEqual(opp_st["status"], "U", msg=f"agy_stream parameters.cwd bad={bad!r}")
                self.assertEqual(opp_st["reason_code"], "WORKTREE_SCOPE_UNVERIFIED", msg=f"agy_stream parameters.cwd bad={bad!r}")

            p_st_init_bad = root / "agy_stream_init_bad.jsonl"
            _write_jsonl(p_st_init_bad, [
                {"type": "init", "timestamp": "2026-12-18T10:00:00Z", "conversation_id": "conv-init-bad", "cwd": "   "},
                {"type": "step_update", "step_index": 1, "timestamp": "2026-12-18T10:00:10Z", "tool_name": "write_file", "call_id": "c1", "parameters": {"Path": "/repo/wt1/src/app.py"}, "state": "DONE"},
                {"type": "step_update", "step_index": 2, "timestamp": "2026-12-18T10:00:20Z", "tool_name": "run_command", "call_id": "c2", "parameters": {"CommandLine": "pytest -q"}, "exit_code": 0, "state": "DONE", "output_preview": "1 passed"},
                {"type": "result", "timestamp": "2026-12-18T10:00:30Z", "status": "SUCCESS", "response": "done"},
            ])
            opp_st_init = _by_id(analyze_trace(load_trace(p_st_init_bad), checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]
            self.assertEqual(opp_st_init["status"], "U")
            self.assertEqual(opp_st_init["reason_code"], "WORKTREE_SCOPE_UNVERIFIED")

            p_st_ok = root / "agy_stream_ok.jsonl"
            _write_jsonl(p_st_ok, [
                {"type": "init", "timestamp": "2026-12-18T10:00:00Z", "conversation_id": "conv-ok", "cwd": "/repo/wt1"},
                {"type": "step_update", "step_index": 1, "timestamp": "2026-12-18T10:00:10Z", "tool_name": "write_file", "call_id": "c1", "parameters": {"Path": "/repo/wt1/src/app.py"}, "state": "DONE"},
                {"type": "step_update", "step_index": 2, "timestamp": "2026-12-18T10:00:20Z", "tool_name": "run_command", "call_id": "c2", "parameters": {"CommandLine": "pytest -q", "cwd": None}, "exit_code": 0, "state": "DONE", "output_preview": "1 passed"},
                {"type": "result", "timestamp": "2026-12-18T10:00:30Z", "status": "SUCCESS", "response": "done"},
            ])
            self.assertEqual(_by_id(analyze_trace(load_trace(p_st_ok), checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]["status"], "E")

    def test_prepr_r7_rollout_dedup_conflicting_effective_cwds(self) -> None:
        """R7 Major #1: rollout dedup rejects/taints differing effective CWDs (both-inherited & mixed) in both orders."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)

            def _build_rollout(
                name: str,
                *,
                ec_first: bool,
                ec_tc_cwd: str | None,
                ce_tc_cwd: str | None,
                ec_workdir: str | None = None,
                ce_item_cwd: str | None = None,
            ) -> Path:
                rows: list[dict[str, object]] = [
                    {"timestamp": "2026-12-18T10:00:00Z", "type": "session_meta", "payload": {"id": f"r7-{name}", "cwd": "/repo/wt1"}},
                    {"timestamp": "2026-12-18T10:00:01Z", "type": "turn_context", "payload": {"cwd": "/repo/wt1", "turn_id": "t1"}},
                    {"timestamp": "2026-12-18T10:00:02Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
                    {"timestamp": "2026-12-18T10:00:10Z", "type": "event_msg", "payload": {
                        "type": "item_completed", "turn_id": "t1",
                        "item": {"type": "FileChange", "id": "fc-1", "status": "completed", "changes": {"/repo/wt1/src/app.py": {"type": "update"}}},
                    }},
                ]
                ec_args: dict[str, object] = {"cmd": "pytest -q"}
                if ec_workdir is not None:
                    ec_args["workdir"] = ec_workdir
                ec_recs: list[dict[str, object]] = []
                if ec_tc_cwd is not None:
                    ec_recs.append({"timestamp": "2026-12-18T10:00:14Z", "type": "turn_context", "payload": {"cwd": ec_tc_cwd, "turn_id": "t1"}})
                ec_recs.extend([
                    {"timestamp": "2026-12-18T10:00:15Z", "type": "response_item", "payload": {
                        "type": "function_call", "name": "exec_command", "call_id": "dup-cwd-1", "arguments": json.dumps(ec_args),
                    }},
                    {"timestamp": "2026-12-18T10:00:20Z", "type": "response_item", "payload": {
                        "type": "function_call_output", "call_id": "dup-cwd-1", "output": "Process exited with code 0\n1 passed",
                    }},
                ])
                ce_item: dict[str, object] = {
                    "type": "CommandExecution", "id": "dup-cwd-1", "started_at": "2026-12-18T10:00:15Z",
                    "command": "pytest -q", "exit_code": 0, "status": "completed", "aggregated_output": "1 passed",
                }
                if ce_item_cwd is not None:
                    ce_item["cwd"] = ce_item_cwd
                ce_recs: list[dict[str, object]] = []
                if ce_tc_cwd is not None:
                    ce_recs.append({"timestamp": "2026-12-18T10:00:21Z", "type": "turn_context", "payload": {"cwd": ce_tc_cwd, "turn_id": "t1"}})
                ce_recs.append({"timestamp": "2026-12-18T10:00:22Z", "type": "event_msg", "payload": {
                    "type": "item_completed", "turn_id": "t1", "item": ce_item,
                }})
                if ec_first:
                    rows.extend(ec_recs)
                    rows.extend(ce_recs)
                else:
                    # Keep timestamps monotonic when CommandExecution appears before exec_command output
                    ce_recs[-1]["timestamp"] = "2026-12-18T10:00:18Z"
                    if ce_tc_cwd is not None:
                        ce_recs[0]["timestamp"] = "2026-12-18T10:00:14Z"
                    if ec_tc_cwd is not None:
                        ec_recs[0]["timestamp"] = "2026-12-18T10:00:19Z"
                    rows.extend(ce_recs)
                    rows.extend(ec_recs)
                rows.append({"timestamp": "2026-12-18T10:00:30Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1"}})
                p = root / f"{name}.jsonl"
                _write_jsonl(p, rows)
                return p

            # 1. Both-inherited differing CWDs from turn_context (in BOTH arrival orders & provenance swaps)
            cases = [
                ("inh_ec_wt2_ce_wt1_ecfirst", True, "/repo/wt2", "/repo/wt1", None, None),
                ("inh_ec_wt2_ce_wt1_cefirst", False, "/repo/wt2", "/repo/wt1", None, None),
                ("inh_ec_wt1_ce_wt2_ecfirst", True, "/repo/wt1", "/repo/wt2", None, None),
                ("inh_ec_wt1_ce_wt2_cefirst", False, "/repo/wt1", "/repo/wt2", None, None),
                # 2. Mixed explicit/inherited differing CWDs (both directions & both arrival orders)
                ("mix_ec_exp_other_ce_inh_wt1_ecfirst", True, "/repo/wt1", "/repo/wt1", "/repo/other", None),
                ("mix_ec_exp_other_ce_inh_wt1_cefirst", False, "/repo/wt1", "/repo/wt1", "/repo/other", None),
                ("mix_ce_exp_other_ec_inh_wt1_ecfirst", True, "/repo/wt1", "/repo/wt1", None, "/repo/other"),
                ("mix_ce_exp_other_ec_inh_wt1_cefirst", False, "/repo/wt1", "/repo/wt1", None, "/repo/other"),
                # 3. Relative vs absolute effective CWD mismatch
                ("mix_rel_vs_abs_ecfirst", True, "/repo/wt1", "/repo/wt1", "relative/sub", None),
            ]
            for label, ec_first, ec_tc, ce_tc, ec_wd, ce_wd in cases:
                p = _build_rollout(
                    label, ec_first=ec_first, ec_tc_cwd=ec_tc, ce_tc_cwd=ce_tc,
                    ec_workdir=ec_wd, ce_item_cwd=ce_wd,
                )
                tr = load_trace(p)
                cmd_evs = [e for e in tr["events"] if e.get("tool_name") == "run_command"]
                self.assertEqual(len(cmd_evs), 2, msg=f"{label}: conflicting pair must NOT merge")
                self.assertTrue(all(not e["result_observed"] for e in cmd_evs), msg=f"{label}: conflicting pair must be tainted")
                opp = _by_id(analyze_trace(tr, checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]
                self.assertEqual(opp["status"], "U", msg=f"{label}: must NOT emit false E")

            # 4. Positive control A: matching normalized effective CWD (trailing slash '/repo/wt1/' vs '/repo/wt1') merges cleanly -> E
            p_norm = _build_rollout(
                "pos_trailing_slash", ec_first=True, ec_tc_cwd="/repo/wt1/", ce_tc_cwd="/repo/wt1",
                ec_workdir="/repo/wt1/", ce_item_cwd=None,
            )
            tr_norm = load_trace(p_norm)
            cmd_norm = [e for e in tr_norm["events"] if e.get("tool_name") == "run_command"]
            self.assertEqual(len(cmd_norm), 1)
            self.assertTrue(cmd_norm[0]["result_observed"])
            self.assertEqual(_by_id(analyze_trace(tr_norm, checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]["status"], "E")

            # 5. Positive control B: one side cwd=None (turn_context cwd=None) and the other '/repo/wt1' merges cleanly -> E
            p_one_none = root / "pos_one_none.jsonl"
            _write_jsonl(p_one_none, [
                {"timestamp": "2026-12-18T10:00:00Z", "type": "session_meta", "payload": {"id": "r7-one-none", "cwd": "/repo/wt1"}},
                {"timestamp": "2026-12-18T10:00:01Z", "type": "turn_context", "payload": {"cwd": None, "turn_id": "t1"}},
                {"timestamp": "2026-12-18T10:00:02Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
                {"timestamp": "2026-12-18T10:00:10Z", "type": "event_msg", "payload": {
                    "type": "item_completed", "turn_id": "t1",
                    "item": {"type": "FileChange", "id": "fc-1", "status": "completed", "changes": {"/repo/wt1/src/app.py": {"type": "update"}}},
                }},
                {"timestamp": "2026-12-18T10:00:15Z", "type": "response_item", "payload": {
                    "type": "function_call", "name": "exec_command", "call_id": "dup-ok-2", "arguments": json.dumps({"cmd": "pytest -q"}),
                }},
                {"timestamp": "2026-12-18T10:00:20Z", "type": "response_item", "payload": {
                    "type": "function_call_output", "call_id": "dup-ok-2", "output": "Process exited with code 0\n1 passed",
                }},
                {"timestamp": "2026-12-18T10:00:22Z", "type": "event_msg", "payload": {
                    "type": "item_completed", "turn_id": "t1",
                    "item": {"type": "CommandExecution", "id": "dup-ok-2", "started_at": "2026-12-18T10:00:15Z", "command": "pytest -q", "cwd": "/repo/wt1", "exit_code": 0, "status": "completed", "aggregated_output": "1 passed"},
                }},
                {"timestamp": "2026-12-18T10:00:30Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1"}},
            ])
            tr_one = load_trace(p_one_none)
            cmd_one = [e for e in tr_one["events"] if e.get("tool_name") == "run_command"]
            self.assertEqual(len(cmd_one), 1)
            self.assertEqual(cmd_one[0]["cwd"], "/repo/wt1")
            self.assertEqual(_by_id(analyze_trace(tr_one, checks=NATIVE_CHECKS))["tests_pass_after_final_edit"]["status"], "E")


if __name__ == "__main__":
    unittest.main()
