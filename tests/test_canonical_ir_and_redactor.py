#!/usr/bin/env python3
"""Unit tests for P2B-ARCH-01: Single-Path Canonical IR & Unified Emit Redactor."""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from agc_core import (
    IR_VERSION,
    AgcBlockedError,
    analyze_trace,
    analyze_work_package,
    cli,
    event_sort_key,
    load_trace,
    normalize_trace_ir,
    opt_seq,
    redact_blocked_error,
    redact_payload,
    redact_text,
    redact_trace_payload,
    write_trace,
)
from agc_core.canonical_ir import classify_timestamp, validate_usage_fields
from agc_core.review_eval import order_cross_session_events


def _write_jsonl(path: Path, records: list[dict[str, object] | str]) -> None:
    lines = [r if isinstance(r, str) else json.dumps(r) for r in records]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class CanonicalIRAndRedactorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="agc-p2b-arch01-")).resolve()

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_pr20_sec4_canonical_parity_json_and_markdown_single_and_wp(self) -> None:
        fake_home = self.tmp / "fake_home"
        demo_dir = fake_home / "demo"
        demo_dir.mkdir(parents=True)
        repo_root = Path(__file__).resolve().parents[1]
        example_lib = repo_root / "examples" / "library"
        local_lib = demo_dir / "lib"
        shutil.copytree(example_lib, local_lib)

        snap_path = demo_dir / "task-state.json"
        checks_path = demo_dir / "checks.json"
        reviews_path = demo_dir / "reviews.md"
        trace_path = demo_dir / "trace.jsonl"

        task_json = json.dumps({
            "task_id": "demo-t1",
            "work_class": "development",
            "domains": ["software-development"],
            "harness": "agy",
        })
        with redirect_stdout(io.StringIO()):
            rc_res = cli.main(["--library", str(local_lib), "resolve", "--task-json", task_json, "--save", str(snap_path)])
        self.assertEqual(rc_res, 0)

        checks_path.write_text(json.dumps({
            "schema": "agc-analytics-checks/v1",
            "checks_id": "demo-checks",
            "governance_mode": "agc",
            "checks": [
                {
                    "id": "demo_write",
                    "title": "Demo code edit",
                    "stage": "implementation",
                    "applies_when": {"always": True},
                    "evidence_rule": {"kind": "file_write_match", "path_regex": r"/demo/src/app\.py$"},
                },
                {
                    "id": "demo_tests",
                    "title": "Run pytest",
                    "stage": "verification",
                    "applies_when": {"requires_file_writes": True},
                    "evidence_rule": {"kind": "command_match", "command_regex": r"\bpytest\b", "require_exit_zero": True, "require_after_last_write": True},
                },
            ],
        }), encoding="utf-8")
        reviews_path.write_text(
            "Review: Pre-PR | abc1234 | Worker | Tier/type: L3\n"
            "Run & Model: run-1 | exit 0 | requested kimi-code/k3.1-pro vs observed kimi-code/k3.1-pro\n"
            "Outcome & Coverage: PASS | full diff inspected\n"
            "Rounds & Pools: 1/3/8; approach: original (R1); current-round attempted pools: [kimi_code]\n"
            f"Notes & Blockers: none | 0 blockers | checked {demo_dir}/src/app.py\n",
            encoding="utf-8",
        )
        _write_jsonl(trace_path, [
            {
                "type": "PLANNER_RESPONSE",
                "step_index": 1,
                "created_at": "2026-12-20T10:00:00Z",
                "input_tokens": 1000,
                "output_tokens": 120,
                "cache_read_tokens": 400,
                "tool_calls": [
                    {"name": "read_file", "args": {"Path": json.dumps(f"{demo_dir}/skills/agc-integration/SKILL.md")}},
                    {"name": "write_file", "args": {"Path": json.dumps(f"{demo_dir}/src/app.py")}},
                    {"name": "run_command", "args": {"CommandLine": json.dumps(f"pytest -q {demo_dir}/tests")}},
                ],
            },
            {"type": "GENERIC", "step_index": 2, "created_at": "2026-12-20T10:00:01Z", "status": "DONE", "content": "ok"},
            {"type": "GENERIC", "step_index": 3, "created_at": "2026-12-20T10:00:02Z", "status": "DONE", "content": "wrote"},
            {"type": "GENERIC", "step_index": 4, "created_at": "2026-12-20T10:00:03Z", "status": "DONE", "exit_code": 0, "content": "1 passed"},
            {"type": "PLANNER_RESPONSE", "step_index": 5, "created_at": "2026-12-20T10:00:04Z", "status": "DONE", "content": f"Edited {demo_dir}/src/app.py cleanly."},
        ])

        def _run_cli(argv: list[str]) -> tuple[int, str, str]:
            out_buf, err_buf = io.StringIO(), io.StringIO()
            with patch.dict(os.environ, {"HOME": str(fake_home)}):
                with redirect_stdout(out_buf), redirect_stderr(err_buf):
                    code = cli.main(argv)
            return code, out_buf.getvalue(), err_buf.getvalue()

        base_args = [
            "--library", str(local_lib),
            "analyze",
            "--input", str(trace_path),
            "--state", str(snap_path),
            "--checks", str(checks_path),
        ]
        c_raw, out_raw, err_raw = _run_cli(base_args)
        c_red, out_red, err_red = _run_cli(base_args + ["--redact-paths"])
        self.assertEqual(c_raw, 0)
        self.assertEqual(c_red, 0)
        self.assertEqual(err_raw, "")
        self.assertEqual(err_red, "")

        rep_raw = json.loads(out_raw)
        rep_red = json.loads(out_red)
        # Exact PR20 §4 parity on E/M/U statuses, reason codes, counts, metrics, and token counts!
        self.assertEqual(
            [(o["id"], o["stage"], o["status"], o["reason_code"]) for o in rep_raw["opportunities"]],
            [(o["id"], o["stage"], o["status"], o["reason_code"]) for o in rep_red["opportunities"]],
        )
        self.assertEqual(rep_raw["summary"]["counts"], rep_red["summary"]["counts"])
        self.assertEqual(rep_raw["summary"]["metrics"], rep_red["summary"]["metrics"])
        self.assertEqual(rep_raw["summary"]["execution_breakdown"], rep_red["summary"]["execution_breakdown"])
        self.assertEqual(rep_raw["observed"]["token_usage"], rep_red["observed"]["token_usage"])
        # Zero raw HOME leakage!
        self.assertNotIn(str(fake_home), out_red)
        self.assertNotIn(str(fake_home.resolve()), out_red)
        self.assertIn("<HOME>/demo", out_red)

        # Work-package JSON + Markdown + --output parity & zero leakage
        wp_base = base_args + ["--work-package", "WP-DEMO", "--review-record", str(reviews_path), "--target-revision", "abc1234"]
        c_wp_raw, wp_out_raw, _ = _run_cli(wp_base)
        wp_file = demo_dir / "wp_redacted.json"
        c_wp_red, wp_out_red, wp_err_red = _run_cli(wp_base + ["--redact-paths", "--output", str(wp_file)])
        self.assertEqual(c_wp_raw, 0)
        self.assertEqual(c_wp_red, 0)
        self.assertEqual(wp_out_red, "")
        self.assertEqual(wp_err_red, "")
        wp_file_text = wp_file.read_text(encoding="utf-8")
        self.assertNotIn(str(fake_home), wp_file_text)
        self.assertNotIn(str(fake_home.resolve()), wp_file_text)
        wp_rep_raw = json.loads(wp_out_raw)
        wp_rep_red = json.loads(wp_file_text)
        self.assertEqual(
            [(o["id"], o["status"], o["reason_code"]) for o in wp_rep_raw["opportunities"]],
            [(o["id"], o["status"], o["reason_code"]) for o in wp_rep_red["opportunities"]],
        )
        self.assertEqual(wp_rep_raw["token_usage_by_session"], wp_rep_red["token_usage_by_session"])

        # Markdown emit parity & zero leakage
        c_md, md_out, md_err = _run_cli(wp_base + ["--output-format", "markdown", "--redact-paths"])
        self.assertEqual(c_md, 0)
        self.assertEqual(md_err, "")
        self.assertNotIn(str(fake_home), md_out)
        self.assertNotIn(str(fake_home.resolve()), md_out)
        self.assertIn("input=1000", md_out)

    def test_markdown_and_json_collision_free_hash8_alias_parity(self) -> None:
        # Two colliding user paths in task/session references must receive distinct #hash8 aliases in BOTH JSON and Markdown.
        t_a = self.tmp / "a.jsonl"
        t_b = self.tmp / "b.jsonl"
        _write_jsonl(t_a, [
            {"type": "session_meta", "timestamp": "2026-12-20T10:00:00Z", "payload": {"id": "/Users/alice/report", "cwd": "/Users/alice/report"}},
            {"type": "event_msg", "timestamp": "2026-12-20T10:00:01Z", "payload": {"type": "task_complete", "turn_id": "t1"}},
        ])
        _write_jsonl(t_b, [
            {"type": "session_meta", "timestamp": "2026-12-20T10:00:02Z", "payload": {"id": "/Users/bob/report", "cwd": "/Users/bob/report"}},
            {"type": "event_msg", "timestamp": "2026-12-20T10:00:03Z", "payload": {"type": "task_complete", "turn_id": "t1"}},
        ])
        h_alice = hashlib.sha256(b"/Users/alice/report").hexdigest()[:8]
        h_bob = hashlib.sha256(b"/Users/bob/report").hexdigest()[:8]
        exp_alice = f"<HOME>/report#{h_alice}"
        exp_bob = f"<HOME>/report#{h_bob}"

        j_buf = io.StringIO()
        with redirect_stdout(j_buf):
            rc_j = cli.main(["analyze", "--input", str(t_a), "--input", str(t_b), "--work-package", "WP-ALIAS", "--redact-paths"])
        self.assertEqual(rc_j, 0)
        j_text = j_buf.getvalue()
        self.assertNotIn("/Users/alice", j_text)
        self.assertNotIn("/Users/bob", j_text)
        self.assertIn(exp_alice, j_text)
        self.assertIn(exp_bob, j_text)

        m_buf = io.StringIO()
        with redirect_stdout(m_buf):
            rc_m = cli.main(["analyze", "--input", str(t_a), "--input", str(t_b), "--work-package", "WP-ALIAS", "--output-format", "markdown", "--redact-paths"])
        self.assertEqual(rc_m, 0)
        m_text = m_buf.getvalue()
        self.assertNotIn("/Users/alice", m_text)
        self.assertNotIn("/Users/bob", m_text)
        self.assertIn(exp_alice, m_text)
        self.assertIn(exp_bob, m_text)

    def test_pre_redacted_ingress_fail_closed_and_unredacted_roundtrip(self) -> None:
        raw_log = self.tmp / "raw.jsonl"
        _write_jsonl(raw_log, [
            {"type": "session_meta", "timestamp": "2026-12-20T10:00:00Z", "payload": {"id": "sess-rt", "cwd": "/Users/alice/ws"}},
            {"type": "event_msg", "timestamp": "2026-12-20T10:00:01Z", "payload": {"type": "task_started", "turn_id": "t1"}},
            {"type": "event_msg", "timestamp": "2026-12-20T10:00:02Z", "payload": {"type": "task_complete", "turn_id": "t1"}},
        ])

        redacted_file = self.tmp / "redacted_trace.json"
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli.main(["trace", "--input", str(raw_log), "--redact-paths", "--output", str(redacted_file)])
        self.assertEqual(rc, 0)
        emitted = json.loads(buf.getvalue())
        self.assertTrue(emitted["redacted"])
        self.assertEqual(emitted["ir_version"], IR_VERSION)
        self.assertNotIn("/Users/alice", redacted_file.read_text(encoding="utf-8"))

        # Piping redacted trace into agc analyze fails closed with PRE_REDACTED_INPUT_UNSUPPORTED.
        an_buf = io.StringIO()
        with redirect_stdout(an_buf):
            rc_an = cli.main(["analyze", "--input", str(redacted_file)])
        self.assertEqual(rc_an, 1)
        self.assertEqual(json.loads(an_buf.getvalue())["reason"], "PRE_REDACTED_INPUT_UNSUPPORTED")

        # Single-line redacted JSON also fails closed in load_trace.
        single_line = self.tmp / "redacted_one_line.json"
        single_line.write_text(json.dumps(emitted) + "\n", encoding="utf-8")
        with self.assertRaises(AgcBlockedError) as ctx_sl:
            load_trace(single_line)
        self.assertEqual(ctx_sl.exception.reason, "PRE_REDACTED_INPUT_UNSUPPORTED")

        # Direct Python API calls fail closed for both top-level and session.redacted.
        with self.assertRaises(AgcBlockedError) as ctx_at:
            analyze_trace(emitted)
        self.assertEqual(ctx_at.exception.reason, "PRE_REDACTED_INPUT_UNSUPPORTED")
        with self.assertRaises(AgcBlockedError) as ctx_wp:
            analyze_work_package([{"schema": "agc-trace/v1", "session": {"redacted": True}, "events": []}], work_package_id="WP-R")
        self.assertEqual(ctx_wp.exception.reason, "PRE_REDACTED_INPUT_UNSUPPORTED")

        # Non-boolean redacted field fails closed as CORRUPT_TRACE_INPUT.
        for bad_val in ("true", 1, None):
            with self.assertRaises(AgcBlockedError) as ctx_bad:
                normalize_trace_ir({"schema": "agc-trace/v1", "redacted": bad_val, "session": {}, "events": []})
            self.assertEqual(ctx_bad.exception.reason, "CORRUPT_TRACE_INPUT")

        # Unredacted canonical agc-trace/v1 write_trace -> load_trace round-trip succeeds cleanly.
        canonical = load_trace(raw_log, redact_paths=False)
        self.assertNotIn("redacted", canonical)
        canon_file = self.tmp / "canonical_trace.json"
        write_trace(canonical, canon_file)
        reloaded = load_trace(canon_file, redact_paths=False)
        self.assertEqual(reloaded, canonical)
        self.assertEqual(analyze_trace(reloaded), analyze_trace(canonical))

    def test_two_pass_collision_free_redactor_keys_values_and_boundary(self) -> None:
        h_alice = hashlib.sha256(b"/Users/alice/app.py").hexdigest()[:8]
        h_bob = hashlib.sha256(b"/Users/bob/app.py").hexdigest()[:8]
        preexisting_alice_hash = f"<HOME>/app.py#{h_alice}"
        payload = {
            "<HOME>/app.py": "literal-base",
            preexisting_alice_hash: "literal-preexisting-hash",
            "/Users/alice/app.py": ["/Users/alice/app.py", "nested"],
            "/Users/bob/app.py": {"ref": "/Users/bob/app.py"},
        }
        red = redact_payload(payload, active_home="/Users/alice")
        self.assertEqual(len(red), 4)
        self.assertEqual(red["<HOME>/app.py"], "literal-base")
        self.assertEqual(red[preexisting_alice_hash], "literal-preexisting-hash")
        expected_alice_key = f"<HOME>/app.py#{h_alice}-2"
        expected_bob_key = f"<HOME>/app.py#{h_bob}"
        self.assertIn(expected_alice_key, red)
        self.assertIn(expected_bob_key, red)
        self.assertEqual(red[expected_alice_key][0], expected_alice_key)
        self.assertEqual(red[expected_bob_key]["ref"], expected_bob_key)
        dumped = json.dumps(red)
        self.assertNotIn("/Users/alice", dumped)
        self.assertNotIn("/Users/bob", dumped)

        # Insertion-order independence
        rev_payload = dict(reversed(list(payload.items())))
        self.assertEqual(redact_payload(rev_payload, active_home="/Users/alice"), red)

        # Boundary safety: active_home="/tmp/h" must NOT corrupt "/tmp/helper".
        self.assertEqual(redact_text("/tmp/h /tmp/h/demo /tmp/helper `/tmp/h`", active_home="/tmp/h"), "<HOME> <HOME>/demo /tmp/helper `<HOME>`")

        # redact_trace_payload stamps top-level redacted=True
        stamped = redact_trace_payload({"schema": "agc-trace/v1", "path": "/home/bob/x"})
        self.assertTrue(stamped["redacted"])
        self.assertEqual(stamped["path"], "<HOME>/x")

    def test_complete_error_boundary_from_none_and_cli_argparse(self) -> None:
        fake_home = self.tmp / "err_home"
        fake_home.mkdir()
        missing = fake_home / "secret" / "missing.jsonl"

        with patch.dict(os.environ, {"HOME": str(fake_home)}):
            with self.assertRaises(AgcBlockedError) as ctx:
                load_trace(missing, redact_paths=True)
        exc = ctx.exception
        self.assertEqual(exc.reason, "MISSING_TRACE_INPUT")
        self.assertIsNone(exc.__cause__)
        self.assertIsNone(exc.__context__)
        self.assertNotIn(str(fake_home), json.dumps(exc.extra))
        self.assertIn("<HOME>/secret/missing.jsonl", exc.extra["path"])

        # Direct redact_blocked_error helper
        raw_err = AgcBlockedError("IO_ERROR", detail=f"Failed at {fake_home}/x", path=f"{fake_home}/x")
        red_err = redact_blocked_error(raw_err, active_home=str(fake_home))
        self.assertEqual(red_err.reason, "IO_ERROR")
        self.assertNotIn(str(fake_home), json.dumps(red_err.extra))

        # CLI AgcBlockedError JSON error redaction
        out_buf, err_buf = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, {"HOME": str(fake_home)}):
            with redirect_stdout(out_buf), redirect_stderr(err_buf):
                rc = cli.main(["analyze", "--input", str(missing), "--redact-paths"])
        self.assertEqual(rc, 1)
        self.assertNotIn(str(fake_home), out_buf.getvalue())
        self.assertNotIn(str(fake_home), err_buf.getvalue())
        self.assertEqual(json.loads(out_buf.getvalue())["reason"], "MISSING_TRACE_INPUT")

        # CLI argparse error redaction (missing --work-package with --review-record under fake_home)
        arg_out, arg_err = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, {"HOME": str(fake_home)}):
            with redirect_stdout(arg_out), redirect_stderr(arg_err):
                with self.assertRaises(SystemExit) as sys_ctx:
                    cli.main(["analyze", "--input", f"{fake_home}/tr.jsonl", "--format", f"{fake_home}/badfmt", "--redact-paths"])
        self.assertEqual(sys_ctx.exception.code, 2)
        self.assertNotIn(str(fake_home), arg_err.getvalue())
        self.assertIn("<HOME>/badfmt", arg_err.getvalue())

    def test_canonical_identity_native_equals_filename_fallback_and_lineage(self) -> None:
        # Native ID literally equal to input filename must stay native and verbatim!
        rollout_same = self.tmp / "rollout.jsonl"
        _write_jsonl(rollout_same, [
            {"type": "event_msg", "timestamp": "2026-12-20T10:00:00Z", "payload": {"type": "item_completed", "item": {"id": "c1", "type": "CommandExecution", "command": "echo hi", "exit_code": 0, "status": "completed"}}},
            {
                "type": "session_meta",
                "timestamp": "2026-12-20T10:00:01Z",
                "payload": {
                    "id": "rollout.jsonl",
                    "cwd": "/repo",
                    "forked_from_id": "fork-root-1",
                    "source": {"subagent": {"thread_spawn": {"parent_thread_id": "parent-thread-9"}}},
                },
            },
        ])
        tr_same = load_trace(rollout_same)
        self.assertEqual(tr_same["session"]["raw_session_id"], "rollout.jsonl")
        self.assertEqual(tr_same["session"]["session_id"], "rollout.jsonl")
        self.assertEqual(tr_same["session"]["identity_quality"], "native")
        self.assertEqual(tr_same["session"]["parent_session_id"], "parent-thread-9")
        self.assertEqual(tr_same["session"]["forked_from_id"], "fork-root-1")
        self.assertEqual(tr_same["events"][0]["session_id"], "rollout.jsonl")

        # Absent native ID produces opaque path-free fallback unattributed:<sha256[:16]>
        secret_dir = self.tmp / "very_secret_folder"
        secret_dir.mkdir()
        agy_log = secret_dir / "my_private_name.jsonl"
        _write_jsonl(agy_log, [
            {"type": "USER_INPUT", "step_index": 1, "created_at": "2026-12-20T10:00:00Z", "content": "hi"},
            {"type": "PLANNER_RESPONSE", "step_index": 2, "created_at": "2026-12-20T10:00:01Z", "status": "DONE", "content": "ok"},
        ])
        raw_sha = hashlib.sha256(agy_log.read_bytes()).hexdigest()
        tr_fb = load_trace(agy_log)
        expected_fb = f"unattributed:{raw_sha[:16]}"
        self.assertEqual(tr_fb["session"]["raw_session_id"], expected_fb)
        self.assertEqual(tr_fb["session"]["session_id"], expected_fb)
        self.assertEqual(tr_fb["session"]["identity_quality"], "fallback")
        self.assertNotIn("very_secret_folder", tr_fb["session"]["session_id"])
        self.assertNotIn("my_private_name", tr_fb["session"]["session_id"])

    def test_opt_seq_and_end_to_end_seq_none_safety(self) -> None:
        self.assertIsNone(opt_seq(None))
        self.assertIsNone(opt_seq(True))
        self.assertIsNone(opt_seq(False))
        self.assertIsNone(opt_seq("5"))
        self.assertEqual(opt_seq(0), 0)
        self.assertEqual(opt_seq(-1), -1)

        unsorted = [
            {"session_id": "s1", "seq": None, "event_id": "e-none"},
            {"session_id": "s1", "seq": 2, "event_id": "e-2"},
            {"session_id": "s1", "seq": 0, "event_id": "e-0"},
            {"session_id": "s1", "seq": -1, "event_id": "e-neg"},
        ]
        ordered = [e["event_id"] for e in sorted(unsorted, key=event_sort_key)]
        self.assertEqual(ordered, ["e-neg", "e-0", "e-2", "e-none"])

        # End-to-end analyze_trace with seq=None on RESOLVED governance_cli + read_file + write_file (no TypeError, fail-closed U!)
        trace_none_seq = {
            "schema": "agc-trace/v1",
            "session": {"session_id": "s-none", "harness": "antigravity", "terminal_status": "completed"},
            "events": [
                {
                    "event_id": "e1", "seq": None, "session_id": "s-none", "harness": "antigravity",
                    "timestamp_utc": None, "event_type": "governance_cli", "tool_name": "run_command",
                    "command": "agc resolve --task-json '{}' --save .agc/t.json", "exit_code": 0,
                    "is_error": False, "error_class": "none", "result_observed": True, "truncated": False,
                    "agc_payload": {
                        "status": "RESOLVED", "task_id": "t-none", "work_class": "development",
                        "workflows": [{"name": "wf1", "path": "/gov/wf.md"}],
                        "required_skills": [], "selected_skills": [], "policy_docs": [],
                    },
                    "evidence_ref": {"source_label": "s-none", "line_number": 1},
                },
                {
                    "event_id": "e2", "seq": None, "session_id": "s-none", "harness": "antigravity",
                    "timestamp_utc": None, "event_type": "tool_call", "tool_name": "read_file",
                    "target_path": "/gov/wf.md", "is_error": False, "error_class": "none",
                    "result_observed": True, "truncated": False,
                    "evidence_ref": {"source_label": "s-none", "line_number": 2},
                },
                {
                    "event_id": "e3", "seq": 3, "session_id": "s-none", "harness": "antigravity",
                    "timestamp_utc": None, "event_type": "tool_call", "tool_name": "write_file",
                    "target_path": "/repo/app.py", "is_error": False, "error_class": "none",
                    "result_observed": True, "truncated": False,
                    "evidence_ref": {"source_label": "s-none", "line_number": 3},
                },
            ],
        }
        rep = analyze_trace(trace_none_seq)
        by_id = {o["id"]: o for o in rep["opportunities"]}
        self.assertEqual(by_id["resolved_workflows_read"]["status"], "U")
        self.assertEqual(by_id["resolved_workflows_read"]["reason_code"], "CROSS_SESSION_ORDERING_UNVERIFIABLE")
        self.assertIsNone(rep["resolved"]["last_resolution_seq"])

        # End-to-end analyze_work_package with seq=None on cross-session reviewer events
        tr_w = {
            "schema": "agc-trace/v1",
            "session": {"session_id": "w1", "harness": "codex", "terminal_status": "completed"},
            "events": [{
                "event_id": "w1", "seq": None, "session_id": "w1", "harness": "codex",
                "timestamp_utc": "2026-12-20T10:00:00Z", "event_type": "tool_call",
                "tool_name": "run_command", "command": "omp --print", "exit_code": 0,
                "command_output_preview": "Verdict: PASS", "result_observed": True,
                "evidence_ref": {"source_label": "w1", "line_number": 1},
            }],
        }
        tr_r = {
            "schema": "agc-trace/v1",
            "session": {"session_id": "w2", "harness": "codex", "terminal_status": "completed"},
            "events": [{
                "event_id": "w2", "seq": 1, "session_id": "w2", "harness": "codex",
                "timestamp_utc": "2026-12-20T10:01:00Z", "event_type": "tool_call",
                "tool_name": "run_command", "command": "omp --print", "exit_code": 0,
                "command_output_preview": "Verdict: CHANGES_REQUIRED", "result_observed": True,
                "evidence_ref": {"source_label": "w2", "line_number": 1},
            }],
        }
        wp = analyze_work_package(
            [tr_w, tr_r],
            work_package_id="WP-NONE-SEQ",
            checks={
                "schema": "agc-analytics-checks/v1",
                "checks_id": "chk-none",
                "governance_mode": "native_md",
                "checks": [{
                    "id": "rev", "stage": "review", "applies_when": {"always": True},
                    "evidence_rule": {"kind": "reviewer_audit_match", "command_regex": r"\bomp\b", "require_exit_zero": True, "require_stdout_verdict_regex": r"\bPASS\b"},
                }],
            },
        )
        wp_opps = {o["id"]: o for o in wp["opportunities"]}
        self.assertEqual(wp_opps["rev"]["status"], "U")
        self.assertEqual(wp_opps["rev"]["reason_code"], "CROSS_SESSION_ORDERING_UNVERIFIABLE")

    def test_lossless_event_provenance_cwd_argv_unknown_fc_and_result_ts(self) -> None:
        # 1. codex_rollout: non-sticky turn_context.cwd + call-start cwd on paired & EOF flush + result_timestamp_utc + mixed apply_patch unknown
        rollout_fb = self.tmp / "rollout_provenance.jsonl"
        _write_jsonl(rollout_fb, [
            {"type": "session_meta", "timestamp": "2026-12-20T10:00:00Z", "payload": {"id": "codex-prov-1", "cwd": "/repo/a"}},
            {"type": "turn_context", "timestamp": "2026-12-20T10:00:01Z", "payload": {"model": "gpt-6", "cwd": "/repo/b"}},
            {
                "type": "response_item", "timestamp": "2026-12-20T10:00:02Z",
                "payload": {"type": "function_call", "name": "exec_command", "call_id": "c-exec", "arguments": json.dumps({"cmd": "cat notes.md"})},
            },
            # Turn switches cwd BEFORE output arrives — paired flush must keep call-start cwd "/repo/b"!
            {"type": "turn_context", "timestamp": "2026-12-20T10:00:03Z", "payload": {"cwd": "/repo/c"}},
            {
                "type": "response_item", "timestamp": "2026-12-20T10:00:04Z",
                "payload": {"type": "function_call_output", "call_id": "c-exec", "output": "Process exited with code 0\nhello"},
            },
            # Mixed apply_patch: one valid file + one pathless header -> emits valid + targetless pending write!
            {
                "type": "response_item", "timestamp": "2026-12-20T10:00:05Z",
                "payload": {"type": "custom_tool_call", "name": "apply_patch", "call_id": "c-patch", "input": "*** Begin Patch\n*** Update File: ok.py\n*** Add File:   \n*** End Patch\n"},
            },
            {
                "type": "response_item", "timestamp": "2026-12-20T10:00:06Z",
                "payload": {"type": "custom_tool_call_output", "call_id": "c-patch", "output": json.dumps({"metadata": {"exit_code": 0}})},
            },
            # Pending EOF call started in /repo/c, then turn_context changes cwd to /repo/z -> EOF flush keeps /repo/c!
            {
                "type": "response_item", "timestamp": "2026-12-20T10:00:07Z",
                "payload": {"type": "function_call", "name": "exec_command", "call_id": "c-eof", "arguments": json.dumps({"cmd": "pytest -q"})},
            },
            {"type": "turn_context", "timestamp": "2026-12-20T10:00:08Z", "payload": {"cwd": "/repo/z"}},
        ])
        tr_fb = load_trace(rollout_fb)
        self.assertTrue(tr_fb["session"]["has_unknown_file_change"])
        by_cid = {e["call_id"]: e for e in tr_fb["events"]}
        self.assertEqual(by_cid["c-exec"]["cwd"], "/repo/b")
        self.assertEqual(by_cid["c-exec"]["result_timestamp_utc"], "2026-12-20T10:00:04Z")
        self.assertEqual(by_cid["c-exec:read:1"]["target_path"], "/repo/b/notes.md")
        self.assertEqual(by_cid["c-exec:read:1"]["cwd"], "/repo/b")
        self.assertEqual(by_cid["c-exec:read:1"]["result_timestamp_utc"], "2026-12-20T10:00:04Z")
        self.assertEqual(by_cid["c-patch"]["target_path"], "/repo/c/ok.py")
        self.assertEqual(by_cid["c-patch"]["result_timestamp_utc"], "2026-12-20T10:00:06Z")
        unk_patch = by_cid["c-patch:unknown"]
        self.assertIsNone(unk_patch["target_path"])
        self.assertFalse(unk_patch["result_observed"])
        self.assertTrue(unk_patch["truncated"])
        self.assertEqual(by_cid["c-eof"]["cwd"], "/repo/c")
        self.assertIsNone(by_cid["c-eof"]["result_timestamp_utc"])

        # 2. codex_rollout direct_argv & partial FileChange batch
        rollout_mod = self.tmp / "rollout_argv_fc.jsonl"
        _write_jsonl(rollout_mod, [
            {"type": "session_meta", "timestamp": "2026-12-20T10:00:00Z", "payload": {"id": "codex-argv", "cwd": "/repo"}},
            {
                "type": "event_msg", "timestamp": "2026-12-20T10:00:01Z",
                "payload": {"type": "item_completed", "turn_id": "t1", "item": {"type": "CommandExecution", "id": "cmd-direct", "command": ["python3", "-c", "print('ok')"], "exit_code": 0, "status": "completed"}},
            },
            {
                "type": "event_msg", "timestamp": "2026-12-20T10:00:02Z",
                "payload": {"type": "item_completed", "turn_id": "t1", "item": {"type": "CommandExecution", "id": "cmd-shell", "command": ["/bin/zsh", "-lc", "pytest -q"], "exit_code": 0, "status": "completed"}},
            },
            {
                "type": "event_msg", "timestamp": "2026-12-20T10:00:03Z",
                "payload": {"type": "item_completed", "turn_id": "t1", "item": {"type": "FileChange", "id": "fc-mix", "status": "completed", "changes": {"good.py": {"type": "update"}, "": {"type": "update"}}}},
            },
        ])
        tr_mod = load_trace(rollout_mod)
        mod_by_cid = {e["call_id"]: e for e in tr_mod["events"]}
        self.assertEqual(mod_by_cid["cmd-direct"]["direct_argv"], ["python3", "-c", "print('ok')"])
        self.assertIsNone(mod_by_cid["cmd-shell"]["direct_argv"])
        self.assertEqual(mod_by_cid["cmd-shell"]["command"], "pytest -q")
        self.assertTrue(tr_mod["session"]["has_unknown_file_change"])
        self.assertEqual(mod_by_cid["fc-mix:fc:1"]["target_path"], "/repo/good.py")
        self.assertIsNone(mod_by_cid["fc-mix:fc:unknown"]["target_path"])
        self.assertFalse(mod_by_cid["fc-mix:fc:unknown"]["result_observed"])
        self.assertTrue(mod_by_cid["fc-mix:fc:unknown"]["truncated"])

        # 3. codex_exec_json: non-sticky cwd (missing explicitly None) + partial list FileChange
        exec_log = self.tmp / "exec_prov.jsonl"
        _write_jsonl(exec_log, [
            {"type": "thread.started", "thread_id": "exec-p1", "timestamp": "2026-12-20T10:00:00Z"},
            {"type": "item.completed", "timestamp": "2026-12-20T10:00:01Z", "cwd": "/repo/x", "item": {"id": "e1", "type": "command_execution", "command": ["pytest", "-q", "a b.py"], "exit_code": 0, "status": "completed"}},
            {"type": "item.completed", "timestamp": "2026-12-20T10:00:02Z", "item": {"id": "e2", "type": "command_execution", "command": "echo hi", "exit_code": 0, "status": "completed"}},
            {"type": "item.completed", "timestamp": "2026-12-20T10:00:03Z", "item": {"id": "fc1", "type": "file_change", "changes": [{"path": "x.py", "kind": "add"}, {"kind": "update"}], "status": "completed"}},
        ])
        tr_ex = load_trace(exec_log)
        ex_by_cid = {e["call_id"]: e for e in tr_ex["events"] if e.get("call_id")}
        self.assertEqual(ex_by_cid["e1"]["cwd"], "/repo/x")
        self.assertEqual(ex_by_cid["e1"]["direct_argv"], ["pytest", "-q", "a b.py"])
        self.assertEqual(ex_by_cid["e1"]["result_timestamp_utc"], "2026-12-20T10:00:01Z")
        self.assertIsNone(ex_by_cid["e2"]["cwd"])
        self.assertIsNone(ex_by_cid["e2"]["direct_argv"])
        self.assertTrue(tr_ex["session"]["has_unknown_file_change"])
        self.assertIsNone(ex_by_cid["fc1:fc:unknown"]["target_path"])

    def test_unified_token_records_lifecycle_validation_and_idempotence(self) -> None:
        # Strict usage validation cases
        _, v_ok, r_ok = validate_usage_fields({"input_tokens": 100, "output_tokens": 40, "cached_input_tokens": 60, "reasoning_output_tokens": 10})
        self.assertTrue(v_ok)
        self.assertEqual(r_ok, [])

        c_null, v_null, r_null = validate_usage_fields({"input_tokens": 100, "cache_read_tokens": None})
        self.assertFalse(v_null)
        self.assertIsNone(c_null["cache_read_tokens"])
        self.assertEqual(r_null, ["explicit_null:cache_read_tokens"])

        c_bool, v_bool, r_bool = validate_usage_fields({"input_tokens": True, "output_tokens": -1})
        self.assertFalse(v_bool)
        self.assertIsNone(c_bool["input_tokens"])
        self.assertIsNone(c_bool["output_tokens"])
        self.assertEqual(r_bool, ["no_valid_token_counts", "non_int_or_negative:input_tokens", "non_int_or_negative:output_tokens"])

        _, v_bounds, r_bounds = validate_usage_fields({"input_tokens": 10, "cache_read_tokens": 20, "output_tokens": 5, "reasoning_output_tokens": 8})
        self.assertFalse(v_bounds)
        self.assertEqual(r_bounds, ["cache_read_exceeds_input", "reasoning_exceeds_output"])

        _, v_conf, r_conf = validate_usage_fields({"input_tokens": 100, "cache_read_tokens": 10, "cached_input_tokens": 20})
        self.assertFalse(v_conf)
        self.assertEqual(r_conf, ["conflicting_cache_read_aliases"])

        _, v_nd, r_nd = validate_usage_fields("bad-usage")
        self.assertFalse(v_nd)
        self.assertEqual(r_nd, ["usage_not_a_dict"])

        # Timestamp status classification
        self.assertEqual(classify_timestamp("2026-12-20T10:00:00Z"), ("2026-12-20T10:00:00Z", "observed"))
        self.assertEqual(classify_timestamp(None), (None, "missing"))
        self.assertEqual(classify_timestamp("2026-12-20T10:00:00"), (None, "invalid"))  # naive tz
        self.assertEqual(classify_timestamp("not-a-date"), (None, "invalid"))

        # Codex rollout compaction reset state machine + null token_count heartbeat + idempotence
        rollout_path = self.tmp / "rollout_tokens.jsonl"
        _write_jsonl(rollout_path, [
            {"type": "session_meta", "timestamp": "2026-12-20T10:00:00Z", "payload": {"id": "codex-tok"}},
            {"type": "event_msg", "timestamp": "2026-12-20T10:00:01Z", "payload": {"type": "task_started", "turn_id": "t1"}},
            {"type": "event_msg", "timestamp": "2026-12-20T10:00:02Z", "payload": {"type": "token_count", "info": None}},
            {"type": "compacted", "timestamp": "2026-12-20T10:00:03Z", "payload": {}},
            {
                "type": "token_usage_record", "timestamp": "2026-12-20T10:00:04Z",
                "payload": {"response_id": "r1", "usage": {"input_tokens": 50, "output_tokens": 10}, "thread_token_usage": {"input_tokens": 50, "output_tokens": 10}},
            },
            {
                "type": "token_usage_record", "timestamp": "2026-12-20T10:00:05Z",
                "payload": {"response_id": "r2", "thread_token_usage": {"input_tokens": 90, "output_tokens": 20}},
            },
            {
                "type": "event_msg", "timestamp": "2026-12-20T10:00:06Z",
                "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 90, "output_tokens": 20}, "last_token_usage": "bad-dict"}},
            },
            {
                "type": "event_msg", "timestamp": "not-a-timestamp",
                "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 120, "output_tokens": 30}}},
            },
            {"type": "event_msg", "timestamp": "2026-12-20T10:00:08Z", "payload": {"type": "task_complete", "turn_id": "t1"}},
        ])
        tr_tok = load_trace(rollout_path)
        t_recs = tr_tok["token_records"]
        self.assertEqual([r["record_kind"] for r in t_recs], [
            "cumulative_thread", "per_call_usage", "cumulative_thread", "cumulative_token_count", "per_call_usage", "cumulative_token_count",
        ])
        # Independent consumption of pending_thread_reset & pending_tc_reset!
        self.assertTrue(t_recs[0]["reset_proven"])
        self.assertFalse(t_recs[2]["reset_proven"])
        self.assertTrue(t_recs[3]["reset_proven"])
        self.assertFalse(t_recs[5]["reset_proven"])
        self.assertFalse(t_recs[4]["usage_valid"])
        self.assertEqual(t_recs[4]["usage_invalid_reasons"], ["usage_not_a_dict"])
        self.assertEqual(t_recs[5]["timestamp_status"], "invalid")
        self.assertEqual([lc["kind"] for lc in tr_tok["turn_lifecycle"]], ["session_init", "turn_started", "turn_completed"])
        # Strict idempotence even with invalid usage and invalid timestamp!
        self.assertEqual(normalize_trace_ir(normalize_trace_ir(tr_tok)), tr_tok)

        # Legacy in-memory adaptation without mutating caller input
        legacy_raw = {
            "schema": "agc-trace/v1",
            "session": {
                "session_id": "legacy-s1",
                "harness": "antigravity",
                "terminal_status": "completed",
                "token_usage": {
                    "status": "observed",
                    "accounting": "terminal_result_summary",
                    "input_tokens": 400,
                    "output_tokens": 50,
                    "cache_read_tokens": None,
                },
            },
            "events": [
                {"event_id": "e1", "seq": 1, "event_type": "tool_call", "tool_name": "read_file", "call_id": "c1", "target_path": "/a.md", "result_observed": True},
                {"event_id": "e2", "seq": 2, "event_type": "assistant_message", "text_preview": "done"},
            ],
        }
        snapshot = copy.deepcopy(legacy_raw)
        norm_leg = normalize_trace_ir(legacy_raw)
        self.assertEqual(legacy_raw, snapshot)  # pure, non-mutating
        self.assertEqual(norm_leg["ir_version"], IR_VERSION)
        self.assertEqual(len(norm_leg["token_records"]), 1)
        self.assertEqual(norm_leg["token_records"][0]["record_kind"], "terminal_summary")
        self.assertEqual(norm_leg["token_records"][0]["source_type"], "legacy_session_token_usage")
        self.assertTrue(norm_leg["token_records"][0]["usage_valid"])
        self.assertIsNone(norm_leg["token_records"][0]["cache_read_tokens"])
        self.assertEqual([lc["kind"] for lc in norm_leg["turn_lifecycle"]], ["planner_tool_call", "tool_result", "planner_done", "turn_completed"])
        self.assertEqual(normalize_trace_ir(norm_leg), norm_leg)

    def test_agy_transcript_and_stream_json_ir_lifecycle_tokens_and_idempotence(self) -> None:
        # agy_transcript: PLANNER_RESPONSE + CHECKPOINT + paired/unpaired GENERIC result_timestamp_utc
        tr_path = self.tmp / "agy_full_ir.jsonl"
        _write_jsonl(tr_path, [
            {
                "type": "PLANNER_RESPONSE", "step_index": 1, "created_at": "2026-12-20T10:00:00Z",
                "input_tokens": 500, "output_tokens": 80, "cache_read_tokens": 200, "response_id": "resp-t1",
                "tool_calls": [
                    {"id": "tc-1", "name": "read_file", "args": {"Path": json.dumps("/repo/README.md")}},
                    {"id": "tc-2", "name": "write_file", "args": {"Path": json.dumps("/repo/a.py")}},
                ],
            },
            {"type": "GENERIC", "step_index": 2, "created_at": "2026-12-20T10:00:02Z", "status": "DONE", "content": "ok"},
            {"type": "CHECKPOINT", "step_index": 3, "created_at": "2026-12-20T10:00:03Z", "input_tokens": 100, "output_tokens": 10},
            {"type": "PLANNER_RESPONSE", "step_index": 4, "created_at": "2026-12-20T10:00:04Z", "status": "DONE", "content": "finished"},
        ])
        tr = load_trace(tr_path)
        self.assertEqual([r["source_type"] for r in tr["token_records"]], ["PLANNER_RESPONSE", "CHECKPOINT"])
        self.assertEqual(tr["token_records"][0]["response_id"], "resp-t1")
        self.assertTrue(tr["token_records"][0]["usage_valid"])
        self.assertTrue(tr["token_records"][1]["is_checkpoint"])
        self.assertTrue(tr["token_records"][1]["reset_proven"])
        self.assertEqual([lc["kind"] for lc in tr["turn_lifecycle"]], ["planner_tool_call", "tool_result", "planner_done"])
        self.assertEqual(tr["turn_lifecycle"][1]["call_id"], "tc-1")
        ev_by_cid = {e["call_id"]: e for e in tr["events"] if e.get("call_id")}
        self.assertEqual(ev_by_cid["tc-1"]["result_timestamp_utc"], "2026-12-20T10:00:02Z")
        self.assertIsNone(ev_by_cid["tc-2"]["result_timestamp_utc"])
        self.assertEqual(normalize_trace_ir(tr), tr)

        # agy_stream_json: native conversation_id, step_update.usage, result.usage, turn_lifecycle
        st_path = self.tmp / "agy_stream_ir.jsonl"
        _write_jsonl(st_path, [
            {"type": "init", "conversation_id": "conv-stream-1", "cwd": "/repo/s", "model": "gemini-test", "timestamp": "2026-12-20T11:00:00Z"},
            {
                "type": "step_update", "step_index": 1, "timestamp": "2026-12-20T11:00:01Z",
                "tool_name": "read_file", "call_id": "su-1", "parameters": {"Path": "/repo/s/f.py"},
                "state": "DONE", "content": "ok", "usage": {"input_tokens": 200, "output_tokens": 30},
            },
            {
                "type": "result", "timestamp": "2026-12-20T11:00:05Z", "status": "SUCCESS",
                "num_turns": 1, "response": "done", "usage": {"input_tokens": 200, "output_tokens": 30, "cache_read_tokens": 50},
            },
        ])
        st = load_trace(st_path)
        self.assertEqual(st["session"]["raw_session_id"], "conv-stream-1")
        self.assertEqual(st["session"]["identity_quality"], "native")
        self.assertEqual([r["record_kind"] for r in st["token_records"]], ["per_call_usage", "terminal_summary"])
        self.assertEqual([r["source_type"] for r in st["token_records"]], ["step_update.usage", "result.usage"])
        self.assertEqual([lc["kind"] for lc in st["turn_lifecycle"]], ["session_init", "tool_result", "stream_result"])
        read_ev = next(e for e in st["events"] if e["tool_name"] == "read_file")
        self.assertEqual(read_ev["cwd"], "/repo/s")
        self.assertEqual(read_ev["result_timestamp_utc"], "2026-12-20T11:00:01Z")
        self.assertEqual(normalize_trace_ir(st), st)

    def test_single_event_seq_none_fail_closed_in_review_and_analytics(self) -> None:
        _, ok_none = order_cross_session_events([{"session_id": "s1", "seq": None}])
        self.assertFalse(ok_none)
        _, ok_zero = order_cross_session_events([{"session_id": "s1", "seq": 0}])
        self.assertTrue(ok_zero)

        # Lone single-session reviewer event with seq=None + PASS must fail closed as U (never E)
        tr_lone_rev = {
            "schema": "agc-trace/v1",
            "session": {"session_id": "s-rev", "harness": "codex", "terminal_status": "completed"},
            "events": [{
                "event_id": "r1", "seq": None, "session_id": "s-rev", "harness": "codex",
                "timestamp_utc": "2026-12-20T10:00:00Z", "event_type": "tool_call",
                "tool_name": "run_command", "command": "omp --print", "exit_code": 0,
                "command_output_preview": "Verdict: PASS", "result_observed": True,
                "evidence_ref": {"source_label": "s-rev", "line_number": 1},
            }],
        }
        rep_rev = analyze_trace(
            tr_lone_rev,
            checks={
                "schema": "agc-analytics-checks/v1",
                "checks_id": "chk-lone-rev",
                "governance_mode": "native_md",
                "checks": [{
                    "id": "rev", "stage": "review", "applies_when": {"always": True},
                    "evidence_rule": {"kind": "reviewer_audit_match", "command_regex": r"\bomp\b", "require_exit_zero": True, "require_stdout_verdict_regex": r"\bPASS\b"},
                }],
            },
        )
        rev_opp = {o["id"]: o for o in rep_rev["opportunities"]}["rev"]
        self.assertEqual(rev_opp["status"], "U")
        self.assertEqual(rev_opp["reason_code"], "CROSS_SESSION_ORDERING_UNVERIFIABLE")

        # Lone BLOCKED governance_cli invocation with seq=None must fail closed as U (not E/M)
        tr_lone_blk = {
            "schema": "agc-trace/v1",
            "session": {"session_id": "s-blk", "harness": "codex", "terminal_status": "completed"},
            "events": [{
                "event_id": "b1", "seq": None, "session_id": "s-blk", "harness": "codex",
                "timestamp_utc": "2026-12-20T10:00:00Z", "event_type": "governance_cli",
                "tool_name": "run_command", "command": "agc resolve --task-json '{}' --save .agc/t.json",
                "exit_code": 2, "is_error": True, "error_class": "nonzero_exit", "result_observed": True,
                "agc_payload": {"status": "BLOCKED", "reason": "DRIFT_DETECTED"},
                "evidence_ref": {"source_label": "s-blk", "line_number": 1},
            }],
        }
        rep_blk = analyze_trace(tr_lone_blk)
        blk_opp = {o["id"]: o for o in rep_blk["opportunities"]}["fail_closed_on_blocked_or_drifted"]
        self.assertEqual(blk_opp["status"], "U")
        self.assertEqual(blk_opp["reason_code"], "CROSS_SESSION_ORDERING_UNVERIFIABLE")

        # Lone LOADED cross-harness invocation with seq=None must fail closed as U
        snap = self.tmp / "cross_harness_snap.json"
        snap.write_text(json.dumps({
            "schema": "agc-state/v1", "status": "RESOLVED", "task_id": "t-xh",
            "harness": "antigravity", "work_class": "development",
        }), encoding="utf-8")
        tr_lone_xh = {
            "schema": "agc-trace/v1",
            "session": {"session_id": "s-xh", "harness": "codex", "terminal_status": "completed"},
            "events": [{
                "event_id": "x1", "seq": None, "session_id": "s-xh", "harness": "codex",
                "timestamp_utc": "2026-12-20T10:00:00Z", "event_type": "governance_cli",
                "tool_name": "run_command", "command": "agc load --file .agc/t.json",
                "exit_code": 0, "is_error": False, "error_class": "none", "result_observed": True,
                "agc_payload": {"status": "LOADED", "task_id": "t-xh", "harness": "codex"},
                "evidence_ref": {"source_label": "s-xh", "line_number": 1},
            }],
        }
        rep_xh = analyze_trace(tr_lone_xh, state_path=snap)
        xh_opp = {o["id"]: o for o in rep_xh["opportunities"]}["cross_harness_reverification"]
        self.assertEqual(xh_opp["status"], "U")
        self.assertEqual(xh_opp["reason_code"], "CROSS_SESSION_ORDERING_UNVERIFIABLE")

    def test_bare_compacted_records_without_dict_payload_trigger_reset_proven(self) -> None:
        rollout_path = self.tmp / "rollout_bare_compacted.jsonl"
        _write_jsonl(rollout_path, [
            {"type": "session_meta", "timestamp": "2026-12-20T10:00:00Z", "payload": {"id": "codex-bare-cmp"}},
            {"type": "compacted", "timestamp": "2026-12-20T10:00:01Z"},
            {
                "type": "token_usage_record", "timestamp": "2026-12-20T10:00:02Z",
                "payload": {"response_id": "r1", "thread_token_usage": {"input_tokens": 50, "output_tokens": 10}},
            },
            {
                "type": "event_msg", "timestamp": "2026-12-20T10:00:03Z",
                "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 50, "output_tokens": 10}}},
            },
            {"type": "compacted", "timestamp": "2026-12-20T10:00:04Z", "payload": None},
            {
                "type": "token_usage_record", "timestamp": "2026-12-20T10:00:05Z",
                "payload": {"response_id": "r2", "thread_token_usage": {"input_tokens": 30, "output_tokens": 5}},
            },
            {
                "type": "event_msg", "timestamp": "2026-12-20T10:00:06Z",
                "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 30, "output_tokens": 5}}},
            },
        ])
        tr = load_trace(rollout_path)
        checkpoints = [e for e in tr["events"] if e.get("raw_tool_name") == "CHECKPOINT"]
        self.assertEqual(len(checkpoints), 2)
        t_recs = tr["token_records"]
        self.assertEqual(len(t_recs), 4)
        self.assertTrue(all(r["reset_proven"] for r in t_recs))

    def test_non_string_timestamps_marked_invalid_across_native_parsers(self) -> None:
        # 1. agy_transcript
        tr_path = self.tmp / "agy_int_ts.jsonl"
        _write_jsonl(tr_path, [
            {
                "type": "PLANNER_RESPONSE", "step_index": 1, "created_at": 1734688800,
                "input_tokens": 100, "output_tokens": 20,
                "tool_calls": [{"id": "c1", "name": "read_file", "args": {"Path": json.dumps("/repo/a.py")}}],
            },
            {"type": "GENERIC", "step_index": 2, "created_at": True, "status": "DONE", "content": "ok"},
        ])
        tr = load_trace(tr_path)
        self.assertEqual(tr["events"][0]["timestamp_status"], "invalid")
        self.assertIsNone(tr["events"][0]["timestamp_utc"])
        self.assertIsNone(tr["events"][0]["result_timestamp_utc"])
        self.assertEqual(tr["token_records"][0]["timestamp_status"], "invalid")
        self.assertEqual(tr["turn_lifecycle"][0]["timestamp_status"], "invalid")
        self.assertEqual(tr["turn_lifecycle"][1]["timestamp_status"], "invalid")
        self.assertEqual(normalize_trace_ir(tr), tr)

        # 2. agy_stream_json
        st_path = self.tmp / "agy_stream_int_ts.jsonl"
        _write_jsonl(st_path, [
            {"type": "init", "conversation_id": "st-int", "timestamp": 1734688800},
            {"type": "step_update", "step_index": 1, "timestamp": 1734688801, "tool_name": "read_file", "call_id": "s1", "parameters": {"Path": "/x"}, "state": "DONE", "usage": {"input_tokens": 10, "output_tokens": 5}},
            {"type": "result", "timestamp": 1734688802, "status": "SUCCESS", "num_turns": 1, "usage": {"input_tokens": 10, "output_tokens": 5}},
        ])
        st = load_trace(st_path)
        self.assertTrue(all(e["timestamp_status"] == "invalid" and e["timestamp_utc"] is None for e in st["events"]))
        self.assertTrue(all(r["timestamp_status"] == "invalid" for r in st["token_records"]))
        self.assertTrue(all(lc["timestamp_status"] == "invalid" for lc in st["turn_lifecycle"]))
        self.assertEqual(normalize_trace_ir(st), st)

        # 3. codex_rollout
        rl_path = self.tmp / "codex_rollout_int_ts.jsonl"
        _write_jsonl(rl_path, [
            {"type": "session_meta", "timestamp": 1734688800, "payload": {"id": "rl-int"}},
            {"type": "token_usage_record", "timestamp": 1734688801, "payload": {"response_id": "r1", "usage": {"input_tokens": 10, "output_tokens": 5}}},
        ])
        rl = load_trace(rl_path)
        self.assertEqual(rl["token_records"][0]["timestamp_status"], "invalid")
        self.assertEqual(rl["turn_lifecycle"][0]["timestamp_status"], "invalid")
        self.assertEqual(normalize_trace_ir(rl), rl)

        # 4. codex_exec_json
        ex_path = self.tmp / "codex_exec_int_ts.jsonl"
        _write_jsonl(ex_path, [
            {"type": "thread.started", "thread_id": "ex-int", "timestamp": 1734688800},
            {"type": "turn.completed", "timestamp": 1734688801, "usage": {"input_tokens": 20, "output_tokens": 5}},
        ])
        ex = load_trace(ex_path)
        self.assertEqual(ex["events"][0]["timestamp_status"], "invalid")
        self.assertEqual(ex["token_records"][0]["timestamp_status"], "invalid")
        self.assertTrue(all(lc["timestamp_status"] == "invalid" for lc in ex["turn_lifecycle"]))
        self.assertEqual(normalize_trace_ir(ex), ex)

    def test_canonical_ir_enforces_envelope_session_id_and_ignores_unknown_stream_records_and_strict_hints(self) -> None:
        # 1. Contradictory child session_ids overwritten to canonical envelope raw_session_id
        mixed_sid = {
            "schema": "agc-trace/v1",
            "session": {"session_id": "env-sid", "harness": "codex", "terminal_status": "completed"},
            "events": [{
                "event_id": "e1", "seq": 1, "session_id": "rogue-ev", "harness": "codex",
                "event_type": "tool_call", "tool_name": "read_file", "target_path": "/a",
                "evidence_ref": {"source_label": "x", "line_number": 1, "session_id": "rogue-ref"},
            }],
            "token_records": [{
                "record_index": 0, "seq": 1, "session_id": "rogue-tok", "harness": "codex",
                "record_kind": "per_call_usage", "source_type": "test", "input_tokens": 10, "output_tokens": 2,
            }],
            "turn_lifecycle": [{
                "index": 0, "seq": 1, "session_id": "rogue-lc", "harness": "codex", "kind": "turn_started",
            }],
        }
        norm = normalize_trace_ir(mixed_sid)
        self.assertEqual(norm["events"][0]["session_id"], "env-sid")
        self.assertEqual(norm["events"][0]["evidence_ref"]["session_id"], "env-sid")
        self.assertEqual(norm["token_records"][0]["session_id"], "env-sid")
        self.assertEqual(norm["turn_lifecycle"][0]["session_id"], "env-sid")
        self.assertEqual(normalize_trace_ir(norm), norm)

        # 2. agy_stream_json ignores unknown/non-step_update record types
        st_unk = self.tmp / "agy_stream_unknown_rec.jsonl"
        _write_jsonl(st_unk, [
            {"type": "init", "conversation_id": "conv-unk", "timestamp": "2026-12-20T11:00:00Z"},
            {
                "type": "heartbeat", "step_index": 1, "timestamp": "2026-12-20T11:00:01Z",
                "tool_name": "read_file", "call_id": "hb-1", "parameters": {"Path": "/should/ignore"},
                "state": "DONE", "usage": {"input_tokens": 999, "output_tokens": 99},
            },
            {"type": "result", "timestamp": "2026-12-20T11:00:02Z", "status": "SUCCESS", "num_turns": 1},
        ])
        tr_unk = load_trace(st_unk)
        self.assertFalse(any(e.get("call_id") == "hb-1" for e in tr_unk["events"]))
        self.assertEqual(tr_unk["token_records"], [])
        self.assertEqual([lc["kind"] for lc in tr_unk["turn_lifecycle"]], ["session_init", "stream_result"])

        # 3. Loaded canonical trace with empty/missing format or harness fails closed when caller pins fmt/harness
        missing_meta = self.tmp / "canonical_missing_meta.json"
        missing_meta.write_text(json.dumps({
            "schema": "agc-trace/v1",
            "source": {},
            "session": {"session_id": "s-meta", "terminal_status": "completed"},
            "events": [],
        }), encoding="utf-8")
        with self.assertRaises(AgcBlockedError) as cm_fmt:
            load_trace(missing_meta, fmt="codex_rollout")
        self.assertEqual(cm_fmt.exception.reason, "UNSUPPORTED_TRACE_FORMAT")
        with self.assertRaises(AgcBlockedError) as cm_har:
            load_trace(missing_meta, harness="codex")
        self.assertEqual(cm_har.exception.reason, "UNSUPPORTED_TRACE_FORMAT")
        # Auto mode still accepts it cleanly
        loaded_auto = load_trace(missing_meta, fmt="auto", harness=None)
        self.assertEqual(loaded_auto["session"]["raw_session_id"], "s-meta")

    def test_redactor_trailing_punctuation_and_abbreviated_cli_flag_error_paths(self) -> None:
        import subprocess
        import sys
        from agc_core.emit_redactor import collect_home_prefixes

        repo_root = Path(__file__).resolve().parent.parent
        fake_home = str(self.tmp / "custom_home")
        # 1. Trailing sentence punctuation after HOME is redacted without over-redacting sibling dot-suffixes
        self.assertEqual(redact_text(f"Error inside {fake_home}.", active_home=fake_home), "Error inside <HOME>.")
        self.assertEqual(redact_text(f"Check {fake_home}!", active_home=fake_home), "Check <HOME>!")
        self.assertEqual(redact_text(f"Found {fake_home}? Done.", active_home=fake_home), "Found <HOME>? Done.")
        self.assertEqual(redact_text(f"Sibling {fake_home}.bak stays", active_home=fake_home), f"Sibling {fake_home}.bak stays")

        # 2. Abbreviated --redact-paths flags (--red, --reda, --redac, --redact, --redact-p) redact argparse errors
        env = {**os.environ, "HOME": fake_home}
        env.pop("AGC_HOME", None)
        env.pop("CODEX_HOME", None)
        for abbrev in ("--red", "--reda", "--redac", "--redact", "--redact-p"):
            proc = subprocess.run(
                [sys.executable, "-m", "agc_core", "analyze", abbrev, "--input", f"{fake_home}/trace.jsonl", "--output-format", "bogus"],
                cwd=str(repo_root), env=env, capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertNotIn(fake_home, proc.stdout + proc.stderr, msg=f"Leaked HOME for {abbrev}: {proc.stderr}")

        # 3. collect_home_prefixes degrades cleanly if HOME is unset and Path.home() raises RuntimeError
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HOME", None)
            with patch("agc_core.emit_redactor.Path.home", side_effect=RuntimeError("no home")):
                self.assertEqual(collect_home_prefixes(), ())


if __name__ == "__main__":
    unittest.main()
