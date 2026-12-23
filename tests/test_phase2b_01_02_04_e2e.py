"""Combined Phase 2B cross-module E2E tests (P2B-ARCH-01 + P2B-ARCH-02 + P2B-ARCH-04).

Exercises PR20 §2 (single-path token metering & half-open UTC windowing),
PR20 §3 (scoped completion evaluation, sibling-worktree isolation & conservative
U ceilings), and PR20 §4 (redact-on-emit parity across scoped+token outputs &
fail-closed top-level redacted=true ingress rejection) together end-to-end.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from agc_core import (
    AgcBlockedError,
    analyze_trace,
    analyze_work_package,
    load_trace,
    parse_window_bounds,
    project_workflow_window,
    render_markdown_report,
)
from agc_core import cli as agc_cli


def _write_jsonl(path: Path, rows: list[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    return path


def _e2e_checkpack() -> dict:
    return {
        "schema": "agc-analytics-checks/v1",
        "checks_id": "phase2b-combined-e2e",
        "governance_mode": "native_md",
        "checks": [
            {
                "id": "tests_pass_after_final_edit",
                "title": "Tests pass after final in-scope write",
                "stage": "verification",
                "applies_when": {"requires_file_writes": True, "requires_session_complete": True},
                "stage_order_gate": {"stop_if_terminal_before_stage": True},
                "evidence_rule": {
                    "kind": "command_match",
                    "command_regex": r"\bpytest\b",
                    "exclude_command_regex": r"--collect-only",
                    "require_after_last_write": True,
                    "require_exit_zero": True,
                },
            },
            {
                "id": "independent_review_pass",
                "title": "Independent reviewer PASS with valid pre-read",
                "stage": "pre_pr",
                "applies_when": {"requires_file_writes": True, "requires_session_complete": True},
                "stage_order_gate": {"stop_if_terminal_before_stage": True},
                "evidence_rule": {
                    "kind": "reviewer_audit_match",
                    "command_regex": r"\bomp\b.*--print",
                    "required_pre_read_regex": r"review-models\.yaml$",
                    "require_after_last_write": True,
                    "require_exit_zero": True,
                },
            },
        ],
    }


def _opp_by_id(report: dict) -> dict[str, dict]:
    return {o["id"]: o for o in report.get("opportunities") or []}


def _run_cli(argv: list[str], *, env_home: str) -> tuple[int, str, str]:
    out_buf, err_buf = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ, {"HOME": env_home}, clear=False):
        with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
            code = agc_cli.main(argv)
    return code, out_buf.getvalue(), err_buf.getvalue()


class Phase2BCombinedE2ETests(unittest.TestCase):
    def test_combined_wp_windowing_scoped_eval_redaction_parity_and_preredacted_reject(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root_td = Path(td).resolve()
            home_dir = root_td / "home_operator"
            wt1 = home_dir / "proj" / "wt1"
            wt2 = home_dir / "proj" / "wt2"
            lib_dir = home_dir / "gov_lib"
            wt1.mkdir(parents=True)
            wt2.mkdir(parents=True)
            lib_dir.mkdir(parents=True)
            checks_path = root_td / "checks.json"
            checks_path.write_text(json.dumps(_e2e_checkpack()), encoding="utf-8")

            # Primary Worker rollout in wt1:
            # - Turn 1 (10:00..10:05): reads AGENTS.md (V2.2.0) + lib review-models.yaml, edits wt1/app.py, runs pytest & omp PASS
            # - Turn 2 (10:20..10:25, AFTER window_end 10:10): writes wt1/app.py + targetless file change (must NOT leak into [10:00, 10:10))
            w1_path = _write_jsonl(root_td / "w1.jsonl", [
                {"timestamp": "2026-12-18T10:00:00Z", "type": "session_meta", "payload": {"id": "sess-w1", "cwd": str(wt1)}},
                {"timestamp": "2026-12-18T10:00:01Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
                {
                    "timestamp": "2026-12-18T10:00:05Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "t1",
                        "item": {
                            "type": "CommandExecution",
                            "id": "cmd-resolve",
                            "command": f"agc resolve --task-file {wt1}/task.json",
                            "cwd": str(wt1),
                            "status": "completed",
                            "exit_code": 0,
                            "aggregated_output": json.dumps({
                                "status": "RESOLVED",
                                "task_id": "T-E2E-1",
                                "workspace": str(wt1),
                                "work_class": "coding",
                                "is_authorization_or_pass": False,
                                "workflows": [],
                                "required_skills": [],
                                "policy_docs": [],
                            }),
                        },
                    },
                },
                {
                    "timestamp": "2026-12-18T10:00:10Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "t1",
                        "item": {
                            "type": "CommandExecution",
                            "id": "cmd-read-gov",
                            "command": f"cat {lib_dir}/review-models.yaml && cat {wt1}/AGENTS.md",
                            "cwd": str(wt1),
                            "status": "completed",
                            "exit_code": 0,
                            "aggregated_output": "Review Routing V2.2.0\n",
                            "parsed_cmd": [
                                {"type": "read", "path": str(lib_dir / "review-models.yaml")},
                                {"type": "read", "path": str(wt1 / "AGENTS.md")},
                            ],
                        },
                    },
                },
                {
                    "timestamp": "2026-12-18T10:01:00Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "t1",
                        "item": {
                            "type": "FileChange",
                            "id": "fc-1",
                            "cwd": str(wt1),
                            "status": "completed",
                            "changes": [{"path": str(wt1 / "app.py"), "kind": "update"}],
                        },
                    },
                },
                {
                    "timestamp": "2026-12-18T10:02:00Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "t1",
                        "item": {
                            "type": "CommandExecution",
                            "id": "cmd-test-1",
                            "started_at": "2026-12-18T10:01:30Z",
                            "command": f"cd {wt1} && pytest -q",
                            "cwd": str(wt1),
                            "status": "completed",
                            "exit_code": 0,
                            "aggregated_output": "1 passed\n",
                        },
                    },
                },
                {
                    "timestamp": "2026-12-18T10:03:00Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "t1",
                        "item": {
                            "type": "CommandExecution",
                            "id": "cmd-rev-1",
                            "started_at": "2026-12-18T10:02:30Z",
                            "command": f"omp --cwd {wt1} --print",
                            "cwd": str(wt1),
                            "status": "completed",
                            "exit_code": 0,
                            "aggregated_output": "Verdict: PASS\n",
                        },
                    },
                },
                {
                    "timestamp": "2026-12-18T10:04:00Z",
                    "type": "token_usage_record",
                    "payload": {
                        "turn_id": "t1",
                        "response_id": "resp-1",
                        "usage": {"input_tokens": 1000, "output_tokens": 200, "cached_input_tokens": 300},
                    },
                },
                {"timestamp": "2026-12-18T10:05:00Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1"}},
                # Turn 2 strictly AFTER window_end (10:10:00Z)
                {"timestamp": "2026-12-18T10:20:00Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "t2"}},
                {
                    "timestamp": "2026-12-18T10:21:00Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "t2",
                        "item": {
                            "type": "FileChange",
                            "id": "fc-post",
                            "cwd": str(wt1),
                            "status": "completed",
                            "changes": [{"path": str(wt1 / "app.py"), "kind": "update"}, {"kind": "update"}],
                        },
                    },
                },
                {
                    "timestamp": "2026-12-18T10:22:00Z",
                    "type": "token_usage_record",
                    "payload": {
                        "turn_id": "t2",
                        "response_id": "resp-2",
                        "usage": {"input_tokens": 5000, "output_tokens": 900, "cached_input_tokens": 1000},
                    },
                },
                {"timestamp": "2026-12-18T10:25:00Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t2"}},
            ])

            # Disjoint incomplete sibling session in wt2 (strictly structured file edit only -> positively exemptible)
            sib_path = _write_jsonl(root_td / "sib_wt2.jsonl", [
                {"timestamp": "2026-12-18T10:00:05Z", "type": "session_meta", "payload": {"id": "sess-wt2", "cwd": str(wt2)}},
                {"timestamp": "2026-12-18T10:00:06Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "s1"}},
                {
                    "timestamp": "2026-12-18T10:01:30Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "s1",
                        "item": {
                            "type": "FileChange",
                            "id": "fc-sib",
                            "cwd": str(wt2),
                            "status": "completed",
                            "changes": [{"path": str(wt2 / "other.py"), "kind": "update"}],
                        },
                    },
                },
                {
                    "timestamp": "2026-12-18T10:02:30Z",
                    "type": "token_usage_record",
                    "payload": {
                        "turn_id": "s1",
                        "response_id": "resp-sib",
                        "usage": {"input_tokens": 400, "output_tokens": 50},
                    },
                },
            ])

            # Guardian auto-review sidecar (excluded from primary sessions & tracked in excluded_sidecar_sessions)
            sidecar_path = _write_jsonl(root_td / "guardian.jsonl", [
                {
                    "timestamp": "2026-12-18T10:01:10Z",
                    "type": "session_meta",
                    "payload": {"id": "sess-guard", "cwd": str(wt1), "source": {"subagent": {"other": "guardian"}}},
                },
                {"timestamp": "2026-12-18T10:01:11Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "g1"}},
                {
                    "timestamp": "2026-12-18T10:01:20Z",
                    "type": "token_usage_record",
                    "payload": {"turn_id": "g1", "response_id": "resp-g1", "usage": {"input_tokens": 999, "output_tokens": 11}},
                },
                {"timestamp": "2026-12-18T10:01:30Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "g1"}},
            ])

            (lib_dir / "catalog.json").write_text(json.dumps({
                "schema": "agc-catalog/v1",
                "library_version": "1.0.0",
                "policies": [],
                "workflows": [],
                "skills": [],
            }), encoding="utf-8")
            cli_argv = [
                "--library", str(lib_dir),
                "analyze",
                "--work-package", "WP-E2E-01",
                "--input", str(w1_path),
                "--input", str(sib_path),
                "--input", str(sidecar_path),
                "--checks", str(checks_path),
                "--project-root", str(wt1),
                "--window-start", "2026-12-18T10:00:00Z",
                "--window-end", "2026-12-18T10:10:00Z",
            ]

            rc_raw, out_raw, _ = _run_cli(cli_argv, env_home=str(home_dir))
            rc_red, out_red, _ = _run_cli(cli_argv + ["--redact-paths"], env_home=str(home_dir))
            rc_md, out_md, _ = _run_cli(cli_argv + ["--output-format", "markdown", "--redact-paths"], env_home=str(home_dir))
            self.assertEqual(rc_raw, 0)
            self.assertEqual(rc_red, 0)
            self.assertEqual(rc_md, 0)

            rep_raw = json.loads(out_raw)
            rep_red = json.loads(out_red)

            # PR20 §2: Windowed token totals include only in-window w1 (1000/200/300) + sib (400/50) = 1400/250,
            # excluding post-window resp-2 (5000/900) and excluding guardian sidecar (999/11).
            self.assertEqual(rep_raw["observed"]["token_usage"]["input_tokens"], 1400)
            self.assertEqual(rep_raw["observed"]["token_usage"]["output_tokens"], 250)
            self.assertEqual(rep_raw["excluded_sidecar_sessions"], ["sess-guard"])
            self.assertEqual(rep_raw["workflow_event_window"]["active"], True)

            # PR20 §3: Post-window write & targetless FileChange did NOT leak into scoped_eval;
            # disjoint incomplete sibling session sess-wt2 was cleanly exempted.
            scope_raw = rep_raw["verification_scope_summary"]
            self.assertEqual(scope_raw["raw_terminal_status"], "incomplete")
            self.assertEqual(scope_raw["retained_terminal_status"], "completed")
            self.assertEqual(scope_raw["exempted_incomplete_sessions"], ["sess-wt2"])
            self.assertEqual(scope_raw["incomplete_or_uncertain_write_refs"], [])
            self.assertEqual(scope_raw["scoped_last_write"]["path"], str(wt1.resolve() / "app.py") if wt1.resolve() == wt1 else str(wt1 / "app.py"))
            by_id_raw = _opp_by_id(rep_raw)
            self.assertEqual(by_id_raw["tests_pass_after_final_edit"]["status"], "E")
            self.assertEqual(by_id_raw["independent_review_pass"]["status"], "E")

            # PR20 §4: Exact E/M/U + token parity under --redact-paths AND zero real HOME leaks in JSON & Markdown.
            self.assertEqual(rep_red["summary"]["counts"], rep_raw["summary"]["counts"])
            self.assertEqual(
                {o["id"]: (o["status"], o["reason_code"]) for o in rep_red["opportunities"]},
                {o["id"]: (o["status"], o["reason_code"]) for o in rep_raw["opportunities"]},
            )
            self.assertEqual(rep_red["observed"]["token_usage"], rep_raw["observed"]["token_usage"])
            self.assertNotIn(str(home_dir), out_red)
            self.assertNotIn(str(home_dir.resolve()), out_red)
            self.assertNotIn(str(home_dir), out_md)
            self.assertNotIn(str(home_dir.resolve()), out_md)
            self.assertIn("<HOME>/proj/wt1", rep_red["resolved"]["workspace"])
            self.assertIn("<HOME>/proj/wt1", rep_red["verification_scope_summary"]["scope_anchor"])
            self.assertIn("<HOME>/proj/wt1/app.py", rep_red["verification_scope_summary"]["scoped_last_write"]["path"])
            self.assertIn("<HOME>/proj/wt1", rep_red["verification_scope_summary"]["final_matching_verification"]["effective_cwd"])
            self.assertIn("## Verification Scope Summary", out_md)
            self.assertIn("<HOME>/proj/wt1", out_md)

            # PR20 §4: Emit redacted agc-trace/v1 via `agc trace --redact-paths` -> top-level redacted=True
            # -> fail-closed PRE_REDACTED_INPUT_UNSUPPORTED on analyze ingress.
            red_trace_path = root_td / "w1_redacted.json"
            rc_tr, out_tr, _ = _run_cli(
                ["trace", "--input", str(w1_path), "--redact-paths", "--output", str(red_trace_path)],
                env_home=str(home_dir),
            )
            self.assertEqual(rc_tr, 0)
            tr_obj = json.loads(out_tr)
            self.assertIs(tr_obj.get("redacted"), True)
            self.assertNotIn(str(home_dir), out_tr)
            with self.assertRaises(AgcBlockedError) as ctx_s:
                analyze_trace(tr_obj, checks=_e2e_checkpack())
            self.assertEqual(ctx_s.exception.reason, "PRE_REDACTED_INPUT_UNSUPPORTED")
            with self.assertRaises(AgcBlockedError) as ctx_wp:
                analyze_work_package([tr_obj], work_package_id="WP-RED", checks=_e2e_checkpack())
            self.assertEqual(ctx_wp.exception.reason, "PRE_REDACTED_INPUT_UNSUPPORTED")

    def test_window_end_scrubs_late_write_and_test_results_and_governance_version(self) -> None:
        """Single-authority scrub_unobserved_result under window_end feeds scoped_eval conservatively."""
        with tempfile.TemporaryDirectory() as td:
            wt1 = Path(td) / "wt1"
            wt1.mkdir()
            # Event started at 10:01, result observed at 10:15 (AFTER window_end 10:05).
            # Both write_file and pytest finish after window_end -> scrubbed fail-closed -> U (never E or NA).
            tr = {
                "schema": "agc-trace/v1",
                "source": {"path": str(Path(td) / "t.jsonl"), "format": "codex_rollout", "line_count": 4, "malformed_lines": 0, "truncated_records": 0},
                "session": {"session_id": "s-win", "harness": "codex", "cwd": str(wt1), "terminal_status": "completed", "has_truncated_output": False, "has_unknown_file_change": False},
                "events": [
                    {
                        "event_id": "evt-0001", "seq": 1, "session_id": "s-win", "harness": "codex",
                        "timestamp_utc": "2026-12-18T10:00:10Z", "result_timestamp_utc": "2026-12-18T10:12:00Z",
                        "cwd": str(wt1), "event_type": "tool_call", "tool_name": "read_file",
                        "target_path": str(wt1 / "AGENTS.md"), "result_observed": True, "truncated": False,
                        "is_error": False, "error_class": "none", "observed_governance_version": "V2.4.0",
                        "evidence_ref": {"source_label": "t.jsonl", "line_number": 1},
                    },
                    {
                        "event_id": "evt-0002", "seq": 2, "session_id": "s-win", "harness": "codex",
                        "timestamp_utc": "2026-12-18T10:01:00Z", "result_timestamp_utc": "2026-12-18T10:15:00Z",
                        "cwd": str(wt1), "event_type": "tool_call", "tool_name": "write_file",
                        "target_path": str(wt1 / "app.py"), "result_observed": True, "truncated": False,
                        "is_error": False, "error_class": "none",
                        "evidence_ref": {"source_label": "t.jsonl", "line_number": 2},
                    },
                    {
                        "event_id": "evt-0003", "seq": 3, "session_id": "s-win", "harness": "codex",
                        "timestamp_utc": "2026-12-18T10:02:00Z", "result_timestamp_utc": "2026-12-18T10:16:00Z",
                        "cwd": str(wt1), "event_type": "tool_call", "tool_name": "run_command",
                        "command": "pytest -q", "exit_code": 0, "result_observed": True, "truncated": False,
                        "is_error": False, "error_class": "none", "command_output_preview": "1 passed",
                        "evidence_ref": {"source_label": "t.jsonl", "line_number": 3},
                    },
                ],
                "turn_lifecycle": [
                    {"index": 0, "session_id": "s-win", "harness": "codex", "kind": "turn_started", "timestamp_utc": "2026-12-18T10:00:00Z", "turn_id": "t1"},
                    {"index": 1, "session_id": "s-win", "harness": "codex", "kind": "turn_completed", "timestamp_utc": "2026-12-18T10:17:00Z", "turn_id": "t1"},
                ],
                "token_records": [],
            }
            proj_tr, _ = project_workflow_window(tr, parse_window_bounds(None, "2026-12-18T10:05:00Z"), slice_workflow=True)
            self.assertEqual(proj_tr["session"]["governance_version"], "unknown")
            rep = analyze_trace(tr, checks=_e2e_checkpack(), window_end="2026-12-18T10:05:00Z")
            self.assertEqual(rep["workflow_event_window"]["late_results_scrubbed"], 3)
            scope = rep["verification_scope_summary"]
            self.assertEqual(scope["retained_terminal_status"], "incomplete")
            self.assertEqual(len(scope["incomplete_or_uncertain_write_refs"]), 1)
            by_id = _opp_by_id(rep)
            # Pending scrubbed write must NOT short-circuit to NA; yields conservative U.
            self.assertEqual(by_id["tests_pass_after_final_edit"]["status"], "U")
            self.assertEqual(by_id["tests_pass_after_final_edit"]["reason_code"], "INCOMPLETE_WRITE_OR_SCOPE_UNVERIFIABLE")
            # Redacting a report containing incomplete_or_uncertain_write_refs redacts paths inside refs cleanly.
            from agc_core import redact_payload
            red_rep = redact_payload(rep, active_home=str(Path(td)))
            self.assertNotIn(str(Path(td)), json.dumps(red_rep))
            self.assertNotIn(str(Path(td).resolve()), json.dumps(red_rep))
            self.assertIn("<HOME>/wt1", red_rep["verification_scope_summary"]["scope_anchor"])

    def test_conservative_u_ceilings_and_rollout_conflict_scrub_governance_version(self) -> None:
        """Verify conservative U ceilings (missing cwd, external pre-read without lib_dir, strict cd/env) + rollout conflict scrub."""
        with tempfile.TemporaryDirectory() as td:
            wt1 = Path(td) / "wt1"
            ext = Path(td) / "ext"
            wt1.mkdir()
            ext.mkdir()

            # 1. Missing cwd + external pre-read without lib_dir -> conservative U
            tr_missing_cwd = {
                "schema": "agc-trace/v1",
                "source": {"path": "m.jsonl", "format": "codex_exec_json", "line_count": 3, "malformed_lines": 0, "truncated_records": 0},
                "session": {"session_id": "s-nocwd", "harness": "codex", "cwd": None, "terminal_status": "completed", "has_truncated_output": False, "has_unknown_file_change": False},
                "events": [
                    {"event_id": "e1", "seq": 1, "session_id": "s-nocwd", "harness": "codex", "timestamp_utc": "2026-12-18T10:00:00Z", "cwd": None, "event_type": "tool_call", "tool_name": "read_file", "target_path": str(ext / "review-models.yaml"), "result_observed": True, "truncated": False, "is_error": False, "error_class": "none", "evidence_ref": {"line_number": 1}},
                    {"event_id": "e2", "seq": 2, "session_id": "s-nocwd", "harness": "codex", "timestamp_utc": "2026-12-18T10:01:00Z", "cwd": None, "event_type": "tool_call", "tool_name": "write_file", "target_path": str(wt1 / "app.py"), "result_observed": True, "truncated": False, "is_error": False, "error_class": "none", "evidence_ref": {"line_number": 2}},
                    {"event_id": "e3", "seq": 3, "session_id": "s-nocwd", "harness": "codex", "timestamp_utc": "2026-12-18T10:02:00Z", "cwd": None, "event_type": "tool_call", "tool_name": "run_command", "command": "pytest -q", "exit_code": 0, "result_observed": True, "truncated": False, "is_error": False, "error_class": "none", "command_output_preview": "1 passed", "evidence_ref": {"line_number": 3}},
                    {"event_id": "e4", "seq": 4, "session_id": "s-nocwd", "harness": "codex", "timestamp_utc": "2026-12-18T10:03:00Z", "cwd": str(wt1), "event_type": "tool_call", "tool_name": "run_command", "command": "omp --print", "exit_code": 0, "result_observed": True, "truncated": False, "is_error": False, "error_class": "none", "command_output_preview": "Verdict: PASS", "evidence_ref": {"line_number": 4}},
                ],
                "turn_lifecycle": [{"index": 0, "session_id": "s-nocwd", "harness": "codex", "kind": "turn_completed", "timestamp_utc": "2026-12-18T10:04:00Z", "turn_index": 1}],
                "token_records": [],
            }
            rep_ceil = analyze_trace(tr_missing_cwd, checks=_e2e_checkpack())
            by_id = _opp_by_id(rep_ceil)
            self.assertEqual(by_id["tests_pass_after_final_edit"]["status"], "U")
            self.assertEqual(by_id["tests_pass_after_final_edit"]["reason_code"], "WORKTREE_SCOPE_UNVERIFIED")
            self.assertEqual(by_id["independent_review_pass"]["status"], "U")
            self.assertEqual(by_id["independent_review_pass"]["reason_code"], "PRE_READ_SCOPE_UNVERIFIED")

            # 2. Strict cd flags / `..` / env flags -> conservative U (no permissive flag emulation)
            for cmd in (
                f"cd -P {wt1} && pytest -q",
                "cd ../wt1 && pytest -q",
                "env -u FOO pytest -q",
                "(pytest -q)",
            ):
                tr_strict = {
                    **tr_missing_cwd,
                    "session": {**tr_missing_cwd["session"], "cwd": str(wt1)},
                    "events": [
                        {**tr_missing_cwd["events"][1], "cwd": str(wt1)},
                        {**tr_missing_cwd["events"][2], "cwd": str(wt1), "command": cmd},
                    ],
                }
                rep_s = analyze_trace(tr_strict, checks=_e2e_checkpack())
                self.assertEqual(_opp_by_id(rep_s)["tests_pass_after_final_edit"]["status"], "U", msg=cmd)

            # 3. Conflicting Codex rollout CommandExecution + exec_command pair with same call_id
            # gets scrubbed via canonical_ir.scrub_unobserved_result (including observed_governance_version).
            conflict_rollout = _write_jsonl(Path(td) / "conflict.jsonl", [
                {"timestamp": "2026-12-18T10:00:00Z", "type": "session_meta", "payload": {"id": "sess-conf", "cwd": str(wt1)}},
                {"timestamp": "2026-12-18T10:00:01Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
                {
                    "timestamp": "2026-12-18T10:00:10Z",
                    "type": "response_item",
                    "payload": {
                        "type": "function_call",
                        "name": "exec_command",
                        "call_id": "dup-cid-1",
                        "arguments": json.dumps({"cmd": f"cat {wt1}/AGENTS.md", "workdir": str(wt1)}),
                    },
                },
                {
                    "timestamp": "2026-12-18T10:00:15Z",
                    "type": "response_item",
                    "payload": {
                        "type": "function_call_output",
                        "call_id": "dup-cid-1",
                        "output": "Process exited with code 0\nReview Routing V2.3.0\n",
                    },
                },
                {
                    "timestamp": "2026-12-18T10:00:20Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "t1",
                        "item": {
                            "type": "CommandExecution",
                            "id": "dup-cid-1",
                            "command": f"cat {wt1}/AGENTS.md",
                            "cwd": str(wt1),
                            "status": "failed",
                            "exit_code": 1,
                            "aggregated_output": "contradictory failure",
                        },
                    },
                },
                {"timestamp": "2026-12-18T10:01:00Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1"}},
            ])
            loaded = load_trace(conflict_rollout)
            self.assertEqual(loaded["session"]["governance_version"], "unknown")
            for ev in loaded["events"]:
                if ev.get("call_id", "").startswith("dup-cid-1"):
                    self.assertFalse(ev["result_observed"])
                    self.assertIsNone(ev.get("observed_governance_version"))


if __name__ == "__main__":
    unittest.main()
