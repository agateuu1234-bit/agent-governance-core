from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from typing import Any

from agc_core.analytics import analyze_trace, analyze_work_package, render_markdown_report
from agc_core.cli import main as cli_main
from agc_core.resolver import AgcBlockedError
from agc_core.review_eval import classify_reviewer_segment, has_unverified_shell_exit, is_reviewer_execution_command
from agc_core.trace_adapter import load_trace, strip_internal_trace_fields, write_trace


def _opp_by_id(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {o["id"]: o for o in report["opportunities"]}


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> Path:
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    return path


def _trace(
    events: list[dict[str, Any]],
    *,
    session_id: str = "s1",
    harness: str = "codex",
    terminal_status: str = "completed",
    has_truncated_output: bool = False,
    truncated_records: int = 0,
    malformed_lines: int = 0,
    cwd: str | None = "/repo",
    token_usage: dict[str, Any] | None = None,
    raw_session_id: str | None = None,
    forked_from_id: str | None = None,
) -> dict[str, Any]:
    sess: dict[str, Any] = {
        "session_id": session_id,
        "raw_session_id": raw_session_id or session_id,
        "harness": harness,
        "terminal_status": terminal_status,
        "cwd": cwd,
        "model": "gpt-test",
        "governance_version": None,
        "has_truncated_output": has_truncated_output,
        "token_usage": token_usage or {"status": "unknown", "turns_with_usage": 0, "turns_total": 0},
    }
    if forked_from_id:
        sess["forked_from_id"] = forked_from_id
    return {
        "schema": "agc-trace/v1",
        "source": {
            "log_format": "codex_rollout" if harness == "codex" else "agy_transcript",
            "source_file": f"{session_id}.jsonl",
            "sha256": f"hash-{session_id}",
            "redacted": False,
            "malformed_lines": malformed_lines,
            "truncated_records": truncated_records,
        },
        "session": sess,
        "events": events,
    }


def _ev(
    seq: int,
    *,
    ts: str | None,
    session_id: str = "s1",
    event_type: str = "tool_result",
    tool_name: str | None = None,
    command: str | None = None,
    target_path: str | None = None,
    cwd: str | None = None,
    exit_code: int | None = 0,
    is_error: bool = False,
    result_observed: bool = True,
    error_class: str = "none",
    command_output_preview: str = "",
    truncated: bool = False,
    text_preview: str = "",
) -> dict[str, Any]:
    return {
        "seq": seq,
        "session_id": session_id,
        "timestamp_utc": ts,
        "event_type": event_type,
        "actor": {"actor_kind": "primary", "parent_call_id": None},
        "tool_name": tool_name,
        "command": command,
        "target_path": target_path,
        "cwd": cwd,
        "exit_code": exit_code,
        "is_error": is_error,
        "result_observed": result_observed,
        "error_class": error_class,
        "command_output_preview": command_output_preview,
        "text_preview": text_preview,
        "truncated": truncated,
        "evidence_ref": {"source_file": f"{session_id}.jsonl", "line_no": seq, "session_id": session_id, "seq": seq},
    }


def _base_wp_checks(*, write_regex: str | None = None, exclude_regex: str | None = None) -> dict[str, Any]:
    applies_writes: dict[str, Any] = {"requires_file_writes": True, "requires_session_complete": True}
    if write_regex:
        applies_writes["write_path_regex"] = write_regex
    if exclude_regex:
        applies_writes["exclude_write_path_regex"] = exclude_regex
    return {
        "schema": "agc-analytics-checks/v1",
        "checks_id": "p0-test-checks",
        "governance_mode": "native_md",
        "checks": [
            {
                "id": "skill_read",
                "title": "Read engineering skill",
                "stage": "implementation",
                "evidence_rule": {"kind": "file_read_match", "path_regex": r"skills/engineering-quality/SKILL\.md$"},
            },
            {
                "id": "code_written",
                "title": "Implementation written",
                "stage": "implementation",
                "applies_when": {"requires_session_complete": True},
                "evidence_rule": {"kind": "file_write_match", "path_regex": r"/Sources/.*\.swift$"},
            },
            {
                "id": "tests_after_write",
                "title": "Tests pass after final write",
                "stage": "verification",
                "applies_when": applies_writes,
                "evidence_rule": {
                    "kind": "command_match",
                    "command_regex": r"\b(?:pytest|swift\s+test)\b",
                    "require_after_last_write": True,
                    "require_exit_zero": True,
                },
            },
            {
                "id": "pre_pr_review",
                "title": "Independent reviewer passes",
                "stage": "independent_review",
                "applies_when": applies_writes,
                "evidence_rule": {
                    "kind": "reviewer_audit_match",
                    "command_regex": r"\b(?:omp|codex\s+exec|agy)\b",
                    "require_exit_zero": True,
                    "required_pre_read_regex": r"review-routing/SKILL\.md$",
                    "require_stdout_verdict_regex": r"PASS",
                },
            },
        ],
    }


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = cli_main(argv)
    return rc, out.getvalue(), err.getvalue()


class Phase2BP01ObservabilityTests(unittest.TestCase):
    def test_wp_exempts_clean_out_of_scope_incomplete_session_preserving_top_level_and_single_session(self) -> None:
        checks = _base_wp_checks()
        tr_done = _trace(
            [
                _ev(1, ts="2026-12-18T10:00:00Z", session_id="s_done", tool_name="read_file", target_path="/repo/wt-a/skills/engineering-quality/SKILL.md"),
                _ev(2, ts="2026-12-18T10:01:00Z", session_id="s_done", tool_name="write_file", target_path="/repo/wt-a/Sources/Feature.swift"),
                _ev(3, ts="2026-12-18T10:02:00Z", session_id="s_done", tool_name="run_command", command="swift test", cwd="/repo/wt-a", exit_code=0),
                _ev(4, ts="2026-12-18T10:03:00Z", session_id="s_done", tool_name="read_file", target_path="/skills/review-routing/SKILL.md"),
                _ev(5, ts="2026-12-18T10:04:00Z", session_id="s_done", tool_name="run_command", command="omp -m kimi-code/k2 --print", cwd="/repo/wt-a", exit_code=0, command_output_preview="Verdict: PASS"),
            ],
            session_id="s_done",
            terminal_status="completed",
            cwd="/repo/wt-a",
        )
        tr_unrelated = _trace(
            [
                _ev(1, ts="2026-12-18T10:05:00Z", session_id="s_other", tool_name="write_file", target_path="/repo/wt-other/Docs/Unrelated.md", cwd="/repo/wt-other"),
                _ev(2, ts="2026-12-18T10:05:30Z", session_id="s_other", tool_name="run_command", command="echo large", cwd="/repo/wt-other", truncated=True),
            ],
            session_id="s_other",
            terminal_status="incomplete",
            has_truncated_output=True,
            truncated_records=1,
            cwd="/repo/wt-other",
        )
        rep = analyze_work_package([tr_done, tr_unrelated], work_package_id="WP-P01-A", checks=checks, governance_mode="native_md")
        # Top-level terminal_status stays incomplete honestly
        self.assertEqual(rep["observed"]["truncation_and_completeness"]["terminal_status"], "incomplete")
        by_id = _opp_by_id(rep)
        for cid in ("skill_read", "code_written", "tests_after_write", "pre_pr_review"):
            self.assertEqual(by_id[cid]["status"], "E", f"{cid}: {by_id[cid]}")
            self.assertEqual(by_id[cid].get("exempted_incomplete_sessions"), ["s_other"])

        # Single-session behavior remains unchanged (not exempted)
        rep_single = analyze_trace(tr_unrelated, checks=checks, governance_mode="native_md")
        self.assertEqual(rep_single["observed"]["truncation_and_completeness"]["terminal_status"], "incomplete")
        self.assertEqual(_opp_by_id(rep_single)["tests_after_write"]["status"], "U")

    def test_no_blanket_tmp_exemption_blocks_in_same_tmp_proj_and_exempts_disjoint_tmp_ws(self) -> None:
        checks = _base_wp_checks()
        tr_done = _trace(
            [
                _ev(1, ts="2026-12-18T10:01:00Z", session_id="s1", tool_name="write_file", target_path="/tmp/ws/proj/Sources/A.swift", cwd="/tmp/ws/proj"),
                _ev(2, ts="2026-12-18T10:02:00Z", session_id="s1", tool_name="run_command", command="swift test", cwd="/tmp/ws/proj", exit_code=0),
            ],
            session_id="s1",
            terminal_status="completed",
            cwd="/tmp/ws/proj",
        )
        # Counterexample 1: incomplete writer inside SAME /tmp/ws/proj MUST block (NO /tmp blanket exemption)
        tr_inc_same = _trace(
            [_ev(1, ts="2026-12-18T10:03:00Z", session_id="s_same", tool_name="write_file", target_path="/tmp/ws/proj/Sources/B.swift", cwd="/tmp/ws/proj")],
            session_id="s_same",
            terminal_status="incomplete",
            cwd="/tmp/ws/proj",
        )
        rep_same = analyze_work_package([tr_done, tr_inc_same], work_package_id="WP-TMP-SAME", checks=checks, governance_mode="native_md")
        opp_same = _opp_by_id(rep_same)["tests_after_write"]
        self.assertEqual(opp_same["status"], "U")
        self.assertEqual(opp_same["reason_code"], "INCOMPLETE_WRITER_SESSION")

        # Counterexample 2: incomplete writer in DISJOINT /tmp/other_ws is cleanly exempted
        tr_inc_disjoint = _trace(
            [_ev(1, ts="2026-12-18T10:03:00Z", session_id="s_other_tmp", tool_name="write_file", target_path="/tmp/other_ws/Sources/Other.swift", cwd="/tmp/other_ws")],
            session_id="s_other_tmp",
            terminal_status="incomplete",
            cwd="/tmp/other_ws",
        )
        rep_disjoint = analyze_work_package([tr_done, tr_inc_disjoint], work_package_id="WP-TMP-DISJOINT", checks=checks, governance_mode="native_md")
        opp_disjoint = _opp_by_id(rep_disjoint)["tests_after_write"]
        self.assertEqual(opp_disjoint["status"], "E")
        self.assertEqual(opp_disjoint.get("exempted_incomplete_sessions"), ["s_other_tmp"])

    def test_shell_redirection_writes_uncertain_writes_and_unobserved_write_tools(self) -> None:
        checks = _base_wp_checks()

        # 1. Literal shell redirect write AFTER test makes test stale (M / COMMAND_STALE_AFTER_WRITE)
        tr_redir = _trace(
            [
                _ev(1, ts="2026-12-18T10:00:00Z", tool_name="write_file", target_path="/repo/Sources/A.swift"),
                _ev(2, ts="2026-12-18T10:01:00Z", tool_name="run_command", command="swift test", cwd="/repo", exit_code=0),
                _ev(3, ts="2026-12-18T10:02:00Z", tool_name="run_command", command="echo '// patch' >> Sources/A.swift", cwd="/repo", exit_code=0),
            ],
            cwd="/repo",
        )
        rep_redir = analyze_trace(tr_redir, checks=checks, governance_mode="native_md")
        self.assertTrue(rep_redir["observed"]["shell_write_events"])
        self.assertEqual(_opp_by_id(rep_redir)["tests_after_write"]["status"], "M")
        self.assertEqual(_opp_by_id(rep_redir)["tests_after_write"]["reason_code"], "COMMAND_STALE_AFTER_WRITE")

        # 2. Uncertain shell redirect (`> $OUT`) without confirmed write prevents false NA / STAGE_NOT_REACHED
        tr_uncertain_only = _trace(
            [
                _ev(1, ts="2026-12-18T10:00:00Z", tool_name="run_command", command="echo hi > $OUT_FILE", cwd="/repo", exit_code=0),
                _ev(2, ts="2026-12-18T10:01:00Z", tool_name="run_command", command="swift test", cwd="/repo", exit_code=0),
            ],
            cwd="/repo",
        )
        rep_unc = analyze_trace(tr_uncertain_only, checks=checks, governance_mode="native_md")
        self.assertEqual(_opp_by_id(rep_unc)["tests_after_write"]["status"], "U")
        self.assertEqual(_opp_by_id(rep_unc)["tests_after_write"]["reason_code"], "INCOMPLETE_WRITE_EVIDENCE")

        # 3. Unobserved write_file/edit_file prevents false NA / STAGE_NOT_REACHED and blocks E
        tr_unobs = _trace(
            [
                _ev(1, ts="2026-12-18T10:00:00Z", tool_name="write_file", target_path=None, result_observed=False, exit_code=None),
                _ev(2, ts="2026-12-18T10:01:00Z", tool_name="run_command", command="swift test", cwd="/repo", exit_code=0),
            ],
            cwd="/repo",
        )
        rep_unobs = analyze_trace(tr_unobs, checks=checks, governance_mode="native_md")
        self.assertEqual(_opp_by_id(rep_unobs)["tests_after_write"]["status"], "U")
        self.assertEqual(_opp_by_id(rep_unobs)["tests_after_write"]["reason_code"], "INCOMPLETE_WRITE_EVIDENCE")

    def test_exempted_session_non_substitution_and_non_masking_and_worktree_mismatch(self) -> None:
        checks = _base_wp_checks()
        # Case A: completed session misses test & pre-read, exempted session DOES run them -> MUST NOT grant E!
        tr_done_missing = _trace(
            [
                _ev(1, ts="2026-12-18T10:01:00Z", session_id="s_done", tool_name="write_file", target_path="/repo/wt-a/Sources/A.swift", cwd="/repo/wt-a"),
            ],
            session_id="s_done",
            terminal_status="completed",
            cwd="/repo/wt-a",
        )
        tr_inc_has_pass = _trace(
            [
                _ev(1, ts="2026-12-18T10:02:00Z", session_id="s_inc", tool_name="write_file", target_path="/repo/wt-b/Docs/B.md", cwd="/repo/wt-b"),
                _ev(2, ts="2026-12-18T10:03:00Z", session_id="s_inc", tool_name="read_file", target_path="/repo/wt-b/skills/engineering-quality/SKILL.md", cwd="/repo/wt-b"),
                _ev(3, ts="2026-12-18T10:04:00Z", session_id="s_inc", tool_name="run_command", command="swift test", cwd="/repo/wt-b", exit_code=0),
            ],
            session_id="s_inc",
            terminal_status="incomplete",
            cwd="/repo/wt-b",
        )
        rep_nosub = analyze_work_package([tr_done_missing, tr_inc_has_pass], work_package_id="WP-NOSUB", checks=checks, governance_mode="native_md")
        by_nosub = _opp_by_id(rep_nosub)
        self.assertEqual(by_nosub["skill_read"]["status"], "M")
        self.assertEqual(by_nosub["tests_after_write"]["status"], "M")

        # Case B: exempted session emitted BLOCKED review verdict -> MUST NOT be masked!
        tr_done_ok = _trace(
            [
                _ev(1, ts="2026-12-18T10:01:00Z", session_id="s_done", tool_name="write_file", target_path="/repo/wt-a/Sources/A.swift", cwd="/repo/wt-a"),
                _ev(2, ts="2026-12-18T10:02:00Z", session_id="s_done", tool_name="read_file", target_path="/skills/review-routing/SKILL.md"),
                _ev(3, ts="2026-12-18T10:05:00Z", session_id="s_done", tool_name="run_command", command="omp -m x --print", cwd="/repo/wt-a", exit_code=0, command_output_preview="Verdict: PASS"),
            ],
            session_id="s_done",
            terminal_status="completed",
            cwd="/repo/wt-a",
        )
        tr_inc_blocked = _trace(
            [
                _ev(1, ts="2026-12-18T10:02:00Z", session_id="s_blk", tool_name="write_file", target_path="/repo/wt-b/Docs/B.md", cwd="/repo/wt-b"),
                _ev(2, ts="2026-12-18T10:06:00Z", session_id="s_blk", tool_name="run_command", command="omp -m x --print", cwd="/repo/wt-b", exit_code=0, command_output_preview="Verdict: BLOCKED"),
            ],
            session_id="s_blk",
            terminal_status="incomplete",
            cwd="/repo/wt-b",
        )
        rep_mask = analyze_work_package([tr_done_ok, tr_inc_blocked], work_package_id="WP-NOMASK", checks=checks, governance_mode="native_md")
        self.assertEqual(_opp_by_id(rep_mask)["pre_pr_review"]["status"], "M")
        self.assertEqual(_opp_by_id(rep_mask)["pre_pr_review"]["reason_code"], "REVIEW_VERDICT_BLOCKING")

        # Case C: completed test run executes in disjoint worktree from writer -> U / WORKTREE_SCOPE_MISMATCH
        tr_wt_mismatch = _trace(
            [
                _ev(1, ts="2026-12-18T10:01:00Z", tool_name="write_file", target_path="/repo/wt-a/Sources/A.swift", cwd="/repo/wt-a"),
                _ev(2, ts="2026-12-18T10:02:00Z", tool_name="run_command", command="swift test", cwd="/repo/wt-other", exit_code=0),
                _ev(3, ts="2026-12-18T10:02:30Z", tool_name="read_file", target_path="/skills/review-routing/SKILL.md"),
                _ev(4, ts="2026-12-18T10:03:00Z", tool_name="run_command", command="omp -m x --print", cwd="/repo/wt-other", exit_code=0, command_output_preview="Verdict: PASS"),
            ],
            cwd="/repo/wt-a",
        )
        rep_wt = analyze_trace(tr_wt_mismatch, checks=checks, governance_mode="native_md")
        self.assertEqual(_opp_by_id(rep_wt)["tests_after_write"]["status"], "U")
        self.assertEqual(_opp_by_id(rep_wt)["tests_after_write"]["reason_code"], "WORKTREE_SCOPE_MISMATCH")
        self.assertEqual(_opp_by_id(rep_wt)["pre_pr_review"]["status"], "U")
        self.assertEqual(_opp_by_id(rep_wt)["pre_pr_review"]["reason_code"], "WORKTREE_SCOPE_MISMATCH")

    def test_project_root_cli_and_write_path_regex_scoping(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            s_main = _write_jsonl(
                td / "s_main.jsonl",
                [
                    {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": "sm", "cwd": "/proj/app"}},
                    {"type": "event_msg", "timestamp": "2026-12-18T10:00:01Z", "payload": {"type": "task_started", "turn_id": "t1"}},
                    {"type": "response_item", "timestamp": "2026-12-18T10:01:00Z", "payload": {"type": "function_call", "name": "apply_patch", "call_id": "p1", "arguments": json.dumps({"patch": "*** Begin Patch\n*** Update File: /proj/app/Sources/Main.swift\n@@\n+x\n*** End Patch"})}},
                    {"type": "response_item", "timestamp": "2026-12-18T10:01:01Z", "payload": {"type": "function_call_output", "call_id": "p1", "output": "Done."}},
                    {"type": "event_msg", "timestamp": "2026-12-18T10:02:00Z", "payload": {"type": "item_completed", "item": {"type": "CommandExecution", "id": "c1", "command": "swift test", "exit_code": 0, "status": "Completed"}}},
                    {"type": "response_item", "timestamp": "2026-12-18T10:03:00Z", "payload": {"type": "function_call", "name": "apply_patch", "call_id": "p2", "arguments": json.dumps({"patch": "*** Begin Patch\n*** Update File: /proj/app/Docs/notes.md\n@@\n+doc\n*** End Patch"})}},
                    {"type": "response_item", "timestamp": "2026-12-18T10:03:01Z", "payload": {"type": "function_call_output", "call_id": "p2", "output": "Done."}},
                    {"type": "event_msg", "timestamp": "2026-12-18T10:04:00Z", "payload": {"type": "task_complete", "turn_id": "t1"}},
                ],
            )
            s_other = _write_jsonl(
                td / "s_other.jsonl",
                [
                    {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": "so", "cwd": "/other/repo"}},
                    {"type": "event_msg", "timestamp": "2026-12-18T10:00:01Z", "payload": {"type": "task_started", "turn_id": "t1"}},
                ],
            )
            chk_path = td / "checks.json"
            chk_path.write_text(json.dumps(_base_wp_checks(write_regex=r"/Sources/.*\.swift$", exclude_regex=r"/Docs/")), encoding="utf-8")
            rc, stdout, stderr = _run_cli([
                "analyze",
                "--work-package", "WP-SCOPE-CLI",
                "--checks", str(chk_path),
                "--governance-mode", "native_md",
                "--project-root", "/proj/app",
                "--output-format", "json",
                "--input", str(s_main),
                "--input", str(s_other),
            ])
            self.assertEqual(rc, 0, f"stdout={stdout}\nstderr={stderr}")
            rep = json.loads(stdout)
            opp = _opp_by_id(rep)["tests_after_write"]
            # Docs/notes.md excluded by exclude_write_path_regex; s_other outside /proj/app exempted -> E!
            self.assertEqual(opp["status"], "E")
            self.assertEqual(opp.get("exempted_incomplete_sessions"), ["so"])


class Phase2BP02TokenAccountingTests(unittest.TestCase):
    def test_window_half_open_boundaries_and_invalid_window_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            rollout = _write_jsonl(
                td / "r.jsonl",
                [
                    {"type": "session_meta", "timestamp": "2026-12-18T09:59:59Z", "payload": {"id": "w1", "cwd": "/repo"}},
                    {"type": "token_usage_record", "timestamp": "2026-12-18T10:00:00Z", "payload": {"response_id": "r1", "usage": {"input_tokens": 100, "output_tokens": 10, "cached_input_tokens": 40, "reasoning_output_tokens": 3}, "thread_token_usage": {"input_tokens": 100, "output_tokens": 10, "cached_input_tokens": 40}}},
                    {"type": "token_usage_record", "timestamp": "2026-12-18T11:00:00Z", "payload": {"response_id": "r2", "usage": {"input_tokens": 200, "output_tokens": 20, "cached_input_tokens": 80, "reasoning_output_tokens": 6}, "thread_token_usage": {"input_tokens": 300, "output_tokens": 30, "cached_input_tokens": 120}}},
                ],
            )
            tr = load_trace(rollout, window_start="2026-12-18T10:00:00Z", window_end="2026-12-18T11:00:00Z")
            tu = tr["session"]["token_usage"]
            self.assertEqual(tu["status"], "observed")
            # Left boundary 10:00:00Z included, right boundary 11:00:00Z excluded
            self.assertEqual(tu["input_tokens"], 100)
            self.assertEqual(tu["output_tokens"], 10)
            self.assertEqual(tu["cache_read_tokens"], 40)
            self.assertEqual(tu["reasoning_output_tokens"], 3)
            self.assertTrue(tu["input_includes_cache"])
            self.assertTrue(tu["output_includes_reasoning"])

            with self.assertRaises(AgcBlockedError) as ctx_inv:
                load_trace(rollout, window_start="2026-12-18T11:00:00Z", window_end="2026-12-18T10:00:00Z")
            self.assertEqual(ctx_inv.exception.reason, "INVALID_TIME_WINDOW")

            with self.assertRaises(AgcBlockedError) as ctx_naive:
                load_trace(rollout, window_start="2026-12-18T10:00:00")
            self.assertEqual(ctx_naive.exception.reason, "INVALID_TIME_WINDOW")

    def test_track_a_dedup_cross_session_conflict_missing_usage_and_untimestamped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            p1 = _write_jsonl(
                td / "parent.jsonl",
                [
                    {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": "sess-parent", "cwd": "/repo"}},
                    {"type": "token_usage_record", "timestamp": "2026-12-18T10:01:00Z", "payload": {"response_id": "resp-shared", "usage": {"input_tokens": 500, "output_tokens": 50, "cached_input_tokens": 200, "reasoning_output_tokens": 10}}},
                    {"type": "token_usage_record", "timestamp": "2026-12-18T10:02:00Z", "payload": {"response_id": "resp-shared", "usage": {"input_tokens": 500, "output_tokens": 50, "cached_input_tokens": 200, "reasoning_output_tokens": 10}}},
                ],
            )
            p2 = _write_jsonl(
                td / "child.jsonl",
                [
                    {"type": "session_meta", "timestamp": "2026-12-18T10:03:00Z", "payload": {"id": "sess-child", "cwd": "/repo", "forked_from_id": "sess-parent"}},
                    {"type": "token_usage_record", "timestamp": "2026-12-18T10:03:10Z", "payload": {"response_id": "resp-shared", "usage": {"input_tokens": 500, "output_tokens": 50, "cached_input_tokens": 200, "reasoning_output_tokens": 10}}},
                    {"type": "token_usage_record", "timestamp": "2026-12-18T10:04:00Z", "payload": {"response_id": "resp-child", "usage": {"input_tokens": 120, "output_tokens": 20, "cached_input_tokens": 30, "reasoning_output_tokens": 5}}},
                ],
            )
            rep = analyze_work_package([load_trace(p1), load_trace(p2)], work_package_id="WP-TOK-DEDUP")
            by_s = {x["session_id"]: x for x in rep["token_usage_by_session"]}
            self.assertEqual(by_s["sess-parent"]["token_usage"]["input_tokens"], 500)
            self.assertEqual(by_s["sess-child"]["token_usage"]["input_tokens"], 120)
            self.assertEqual(by_s["sess-child"]["forked_from_id"], "sess-parent")
            self.assertEqual(by_s["sess-child"]["token_usage"]["duplicate_responses_deduped"], 1)

            # Conflict payload on same response_id marks BOTH traces partial
            p3 = _write_jsonl(
                td / "conflict.jsonl",
                [
                    {"type": "session_meta", "timestamp": "2026-12-18T10:05:00Z", "payload": {"id": "sess-conflict", "cwd": "/repo"}},
                    {"type": "token_usage_record", "timestamp": "2026-12-18T10:05:10Z", "payload": {"response_id": "resp-shared", "usage": {"input_tokens": 999, "output_tokens": 1, "cached_input_tokens": 0, "reasoning_output_tokens": 0}}},
                ],
            )
            rep_c = analyze_work_package([load_trace(p1), load_trace(p3)], work_package_id="WP-TOK-CONFLICT")
            for entry in rep_c["token_usage_by_session"]:
                self.assertEqual(entry["token_usage"]["status"], "partial")
                self.assertEqual(entry["token_usage"]["reason"], "CONFLICTING_RESPONSE_ID_PAYLOAD")
                self.assertIsNone(entry["token_usage"]["input_tokens"])

            # Missing per-call usage refuses thread_token_usage fallback
            p_miss = _write_jsonl(
                td / "miss_usage.jsonl",
                [
                    {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": "sess-miss", "cwd": "/repo"}},
                    {"type": "token_usage_record", "timestamp": "2026-12-18T10:01:00Z", "payload": {"response_id": "rm1", "usage": {"input_tokens": 50, "output_tokens": 5, "cached_input_tokens": 0}}},
                    {"type": "token_usage_record", "timestamp": "2026-12-18T10:02:00Z", "payload": {"response_id": "rm2", "thread_token_usage": {"input_tokens": 99999, "output_tokens": 9999, "cached_input_tokens": 0}}},
                ],
            )
            u_miss = load_trace(p_miss)["session"]["token_usage"]
            self.assertEqual(u_miss["status"], "partial")
            self.assertEqual(u_miss["reason"], "MISSING_PER_CALL_USAGE_FIELD")
            self.assertEqual(u_miss["input_tokens"], 50)

            # Untimestamped usage under window -> partial
            p_unts = _write_jsonl(
                td / "unts.jsonl",
                [
                    {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": "sess-unts", "cwd": "/repo"}},
                    {"type": "token_usage_record", "payload": {"response_id": "ru1", "usage": {"input_tokens": 70, "output_tokens": 7, "cached_input_tokens": 0}}},
                ],
            )
            u_unts = load_trace(p_unts, window_start="2026-12-18T10:00:00Z")["session"]["token_usage"]
            self.assertEqual(u_unts["status"], "partial")
            self.assertEqual(u_unts["reason"], "UNTIMESTAMPED_USAGE_RECORDS")

    def test_track_b_token_count_baselines_resets_missing_baseline_and_overlaps(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            # 1. pre_window baseline + duplicate emission + provable zero-reset
            tc_path = _write_jsonl(
                td / "tc.jsonl",
                [
                    {"type": "session_meta", "timestamp": "2026-12-18T09:50:00Z", "payload": {"id": "tc-sess", "cwd": "/repo"}},
                    {"type": "event_msg", "timestamp": "2026-12-18T09:55:00Z", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 1000, "output_tokens": 100, "cached_input_tokens": 500}, "last_token_usage": {"input_tokens": 1000, "output_tokens": 100, "cached_input_tokens": 500}}}},
                    # Re-emitted identical total inside window -> must NOT count as extra turn!
                    {"type": "event_msg", "timestamp": "2026-12-18T10:00:10Z", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 1000, "output_tokens": 100, "cached_input_tokens": 500}, "last_token_usage": {"input_tokens": 1000, "output_tokens": 100, "cached_input_tokens": 500}}}},
                    {"type": "event_msg", "timestamp": "2026-12-18T10:01:00Z", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 1300, "output_tokens": 130, "cached_input_tokens": 600}, "last_token_usage": {"input_tokens": 300, "output_tokens": 30, "cached_input_tokens": 100}}}},
                    # Provable counter reset where total == last_token_usage
                    {"type": "event_msg", "timestamp": "2026-12-18T10:02:00Z", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 200, "output_tokens": 20, "cached_input_tokens": 50}, "last_token_usage": {"input_tokens": 200, "output_tokens": 20, "cached_input_tokens": 50}}}},
                ],
            )
            u_tc = load_trace(tc_path, window_start="2026-12-18T10:00:00Z", window_end="2026-12-18T10:05:00Z")["session"]["token_usage"]
            self.assertEqual(u_tc["status"], "observed")
            self.assertEqual(u_tc["input_tokens"], 500)
            self.assertEqual(u_tc["output_tokens"], 50)
            self.assertEqual(u_tc["cache_read_tokens"], 150)
            self.assertEqual(u_tc["turns_with_usage"], 2)
            self.assertEqual(u_tc["counter_resets_detected"], 1)

            # 2. Forked session with inherited baseline via first_turn_delta
            fork_path = _write_jsonl(
                td / "fork.jsonl",
                [
                    {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": "fork-child", "cwd": "/repo", "forked_from_id": "parent-0"}},
                    {"type": "event_msg", "timestamp": "2026-12-18T10:01:00Z", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 50400, "output_tokens": 520, "cached_input_tokens": 40000}, "last_token_usage": {"input_tokens": 400, "output_tokens": 20, "cached_input_tokens": 0}}}},
                ],
            )
            u_fork = load_trace(fork_path)["session"]["token_usage"]
            self.assertEqual(u_fork["status"], "observed")
            self.assertEqual(u_fork["input_tokens"], 400)
            self.assertEqual(u_fork["output_tokens"], 20)

            # 3. Missing baseline on forked/windowed token_count -> partial + MISSING_WINDOW_OR_FORK_BASELINE
            no_base_path = _write_jsonl(
                td / "nobase.jsonl",
                [
                    {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": "fork-nobase", "cwd": "/repo", "forked_from_id": "parent-0"}},
                    {"type": "event_msg", "timestamp": "2026-12-18T10:01:00Z", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 5000, "output_tokens": 50, "cached_input_tokens": 0}}}},
                ],
            )
            u_nb = load_trace(no_base_path)["session"]["token_usage"]
            self.assertEqual(u_nb["status"], "partial")
            self.assertEqual(u_nb["reason"], "MISSING_WINDOW_OR_FORK_BASELINE")

            # 4. Unverified counter regression (including dropped key) -> partial + UNVERIFIED_COUNTER_REGRESSION
            unver_reset = _write_jsonl(
                td / "unver_reset.jsonl",
                [
                    {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": "bad-reset", "cwd": "/repo"}},
                    {"type": "event_msg", "timestamp": "2026-12-18T10:01:00Z", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 1000, "output_tokens": 100, "cached_input_tokens": 500}, "last_token_usage": {"input_tokens": 1000, "output_tokens": 100, "cached_input_tokens": 500}}}},
                    {"type": "event_msg", "timestamp": "2026-12-18T10:02:00Z", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 300, "output_tokens": 30, "cached_input_tokens": 100}, "last_token_usage": {"input_tokens": 50, "output_tokens": 5, "cached_input_tokens": 0}}}},
                ],
            )
            u_ur = load_trace(unver_reset)["session"]["token_usage"]
            self.assertEqual(u_ur["status"], "partial")
            self.assertEqual(u_ur["reason"], "UNVERIFIED_COUNTER_REGRESSION")

            # 4b. Dropped-key counter regression check -> partial + UNVERIFIED_COUNTER_REGRESSION
            drop_key_reset = _write_jsonl(
                td / "drop_key_reset.jsonl",
                [
                    {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": "bad-drop", "cwd": "/repo"}},
                    {"type": "event_msg", "timestamp": "2026-12-18T10:01:00Z", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 1000, "output_tokens": 100, "cached_input_tokens": 500, "reasoning_output_tokens": 40}}}},
                    {"type": "event_msg", "timestamp": "2026-12-18T10:02:00Z", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 1100, "output_tokens": 110, "cached_input_tokens": 500}}}},
                ],
            )
            u_dk = load_trace(drop_key_reset)["session"]["token_usage"]
            self.assertEqual(u_dk["status"], "partial")
            self.assertEqual(u_dk["reason"], "UNVERIFIED_COUNTER_REGRESSION")

            # 5. Overlapping same raw_session_id windows without response_id -> overlap_detected + CLI JSON/Markdown visibility
            t_win1 = load_trace(tc_path, window_start="2026-12-18T10:00:00Z", window_end="2026-12-18T10:02:00Z")
            t_win2 = load_trace(tc_path, window_start="2026-12-18T10:01:00Z", window_end="2026-12-18T10:03:00Z")
            rep_ov = analyze_work_package([t_win1, t_win2], work_package_id="WP-OVERLAP")
            for entry in rep_ov["token_usage_by_session"]:
                tu_e = entry["token_usage"]
                self.assertTrue(tu_e["overlap_detected"])
                self.assertEqual(tu_e["status"], "partial")
                self.assertEqual(tu_e["reason"], "OVERLAPPING_WINDOWS_WITHOUT_RESPONSE_ID")
                self.assertIsNone(tu_e["input_tokens"])
            md = render_markdown_report(rep_ov)
            self.assertIn("OVERLAPPING_WINDOWS_WITHOUT_RESPONSE_ID", md)
            self.assertIn("overlap_detected=true", md)

            # End-to-end CLI JSON & Markdown on single windowed trace
            rc_j, out_j, _ = _run_cli(["analyze", "--output-format", "json", "--window-start", "2026-12-18T10:00:00Z", "--window-end", "2026-12-18T10:05:00Z", "--input", str(tc_path)])
            self.assertEqual(rc_j, 0)
            rep_cli = json.loads(out_j)
            self.assertEqual(rep_cli["declared"]["window_applied"]["boundary_semantics"], "half_open_left_closed_right_open")
            self.assertEqual(rep_cli["observed"]["token_usage"]["input_tokens"], 500)
            rc_m, out_m, _ = _run_cli(["analyze", "--output-format", "markdown", "--window-start", "2026-12-18T10:00:00Z", "--window-end", "2026-12-18T10:05:00Z", "--input", str(tc_path)])
            self.assertEqual(rc_m, 0)
            self.assertIn("half_open_left_closed_right_open", out_m)
            self.assertIn("500", out_m)


class Phase2BP03AndNativeModeTests(unittest.TestCase):
    def test_reviewer_classifier_separates_queries_non_reviewer_cli_wrappers_and_direct_calls(self) -> None:
        self.assertEqual(classify_reviewer_segment("omp usage -j -p kimi-code -r"), "query_preflight")
        self.assertEqual(classify_reviewer_segment("omp models"), "query_preflight")
        self.assertEqual(classify_reviewer_segment("omp config show"), "query_preflight")
        self.assertEqual(classify_reviewer_segment("codex --version"), "query_preflight")
        self.assertEqual(classify_reviewer_segment("codex exec --help"), "query_preflight")
        self.assertEqual(classify_reviewer_segment("codex login status"), "query_preflight")
        self.assertEqual(classify_reviewer_segment("agy conversations list"), "query_preflight")
        self.assertEqual(classify_reviewer_segment("agy --agent worker -p 'build'"), "non_reviewer_cli")
        self.assertEqual(classify_reviewer_segment("codex exec --full-auto 'implement'"), "non_reviewer_cli")
        self.assertEqual(classify_reviewer_segment("codex exec -s workspace-write 'implement'"), "non_reviewer_cli")
        self.assertEqual(classify_reviewer_segment("python3 scripts/review.py --phase pre-pr"), "wrapper_script")
        self.assertEqual(classify_reviewer_segment("omp -m kimi-code/k2 --print"), "direct_reviewer_exec")
        self.assertEqual(classify_reviewer_segment("codex exec -s read-only 'review diff'"), "direct_reviewer_exec")
        self.assertEqual(classify_reviewer_segment("agy --agent ro-reviewer 'review'"), "direct_reviewer_exec")
        self.assertEqual(is_reviewer_execution_command("which omp && rg PASS out.txt && jq ."), (False, "none"))

    def test_queries_with_pass_stdout_and_ordinary_codex_exec_and_wrappers_never_award_e(self) -> None:
        checks = _base_wp_checks()
        # 1. omp usage with "Verdict: PASS" in stdout MUST still be filtered as query, NOT E
        tr_query_pass = _trace(
            [
                _ev(1, ts="2026-12-18T10:00:00Z", tool_name="write_file", target_path="/repo/Sources/A.swift"),
                _ev(2, ts="2026-12-18T10:01:00Z", tool_name="read_file", target_path="/skills/review-routing/SKILL.md"),
                _ev(3, ts="2026-12-18T10:02:00Z", tool_name="run_command", command="omp usage -j -p kimi-code -r", exit_code=0, command_output_preview="Verdict: PASS"),
                _ev(4, ts="2026-12-18T10:03:00Z", tool_name="run_command", command="agy --agent worker -p 'run checks'", exit_code=0, command_output_preview="Verdict: PASS"),
                _ev(5, ts="2026-12-18T10:04:00Z", tool_name="run_command", command="codex login status && codex exec --help", exit_code=0),
            ],
        )
        rep_q = analyze_trace(tr_query_pass, checks=checks, governance_mode="native_md")
        self.assertEqual(rep_q["observed"]["reviewer_invocations"], [])
        self.assertGreaterEqual(rep_q["observed"]["reviewer_query_commands_filtered"], 2)
        opp_q = _opp_by_id(rep_q)["pre_pr_review"]
        self.assertEqual(opp_q["status"], "M")
        self.assertEqual(opp_q["reason_code"], "EXPECTED_COMMAND_MISSING")
        self.assertEqual(opp_q["review_facts"]["direct_command_count"], 0)

        # 2. Wrapper script review.py alone yields U / WRAPPER_EXECUTION_UNVERIFIED, never E
        tr_wrap = _trace(
            [
                _ev(1, ts="2026-12-18T10:00:00Z", tool_name="write_file", target_path="/repo/Sources/A.swift"),
                _ev(2, ts="2026-12-18T10:01:00Z", tool_name="read_file", target_path="/skills/review-routing/SKILL.md"),
                _ev(3, ts="2026-12-18T10:02:00Z", tool_name="run_command", command="python3 scripts/review.py --phase pre-pr", exit_code=0, command_output_preview="Verdict: PASS"),
            ],
        )
        rep_w = analyze_trace(tr_wrap, checks=checks, governance_mode="native_md")
        self.assertEqual(len(rep_w["observed"]["reviewer_wrapper_invocations"]), 1)
        opp_w = _opp_by_id(rep_w)["pre_pr_review"]
        self.assertEqual(opp_w["status"], "U")
        self.assertEqual(opp_w["reason_code"], "WRAPPER_EXECUTION_UNVERIFIED")
        self.assertEqual(opp_w["review_facts"]["wrapper_command_count"], 1)
        self.assertEqual(opp_w["review_facts"]["direct_command_count"], 0)

        # 3. Ordinary codex exec without verdict or pre-read never yields E
        tr_ord = _trace(
            [
                _ev(1, ts="2026-12-18T10:00:00Z", tool_name="write_file", target_path="/repo/Sources/A.swift"),
                _ev(2, ts="2026-12-18T10:01:00Z", tool_name="run_command", command="codex exec 'do ordinary work'", exit_code=0, command_output_preview="done"),
            ],
        )
        rep_ord = analyze_trace(tr_ord, checks=checks, governance_mode="native_md")
        self.assertNotEqual(_opp_by_id(rep_ord)["pre_pr_review"]["status"], "E")

    def test_tc_p03_05_approval_denied_and_tc_nm_governance_mode_auto_fallback(self) -> None:
        checks_native = _base_wp_checks()
        checks_no_mode = {k: v for k, v in checks_native.items() if k != "governance_mode"}

        # TC-P03-05: approval-denied direct reviewer invocation
        tr_den = _trace(
            [
                _ev(1, ts="2026-12-18T10:00:00Z", tool_name="write_file", target_path="/repo/Sources/A.swift"),
                _ev(2, ts="2026-12-18T10:01:00Z", tool_name="read_file", target_path="/skills/review-routing/SKILL.md"),
                _ev(3, ts="2026-12-18T10:02:00Z", tool_name="run_command", command="omp -m x --print", exit_code=1, is_error=True, error_class="approval_denied", command_output_preview="rejected by user"),
            ],
        )
        rep_den = analyze_trace(tr_den, checks=checks_native, governance_mode="native_md")
        opp_den = _opp_by_id(rep_den)["pre_pr_review"]
        self.assertEqual(opp_den["status"], "U")
        self.assertEqual(opp_den["reason_code"], "APPROVAL_DENIED_NOT_EXECUTED")
        self.assertEqual(opp_den["review_facts"]["approval_denied_count"], 1)
        self.assertEqual(opp_den["review_facts"]["executed_rounds"], 0)

        # TC-NM-01 / TC-NM-02: auto falls back to agc (never auto-switches to native_md)
        rep_auto = analyze_trace(tr_den, checks=checks_no_mode, governance_mode="auto")
        self.assertEqual(rep_auto["declared"]["analytics_governance_mode"], "agc")
        rep_chk_nm = analyze_trace(tr_den, checks=checks_native, governance_mode="auto")
        self.assertEqual(rep_chk_nm["declared"]["analytics_governance_mode"], "native_md")
        rep_cli_nm = analyze_trace(tr_den, checks=checks_no_mode, governance_mode="native_md")
        self.assertEqual(rep_cli_nm["declared"]["analytics_governance_mode"], "native_md")


class Phase2BCodexReviewCounterexampleTests(unittest.TestCase):
    def test_p01_redirections_uncertain_writes_multi_worktree_and_disallow_non_masking(self) -> None:
        checks = _base_wp_checks()

        # Finding #1: no-space redirect (echo hi>Sources/A.swift) and stderr redirect (2>Sources/B.swift)
        tr_nospace = _trace(
            [
                _ev(1, ts="2026-12-18T10:00:00Z", tool_name="write_file", target_path="/repo/Sources/A.swift"),
                _ev(2, ts="2026-12-18T10:01:00Z", tool_name="run_command", command="swift test", cwd="/repo", exit_code=0),
                _ev(3, ts="2026-12-18T10:02:00Z", tool_name="run_command", command="echo hi>Sources/A.swift && cmd 2>Sources/B.swift", cwd="/repo", exit_code=0),
            ],
            cwd="/repo",
        )
        rep_ns = analyze_trace(tr_nospace, checks=checks, governance_mode="native_md")
        sw_paths = sorted(w["path"] for w in rep_ns["observed"]["shell_write_events"])
        self.assertEqual(sw_paths, ["/repo/Sources/A.swift", "/repo/Sources/B.swift"])
        self.assertEqual(_opp_by_id(rep_ns)["tests_after_write"]["reason_code"], "COMMAND_STALE_AFTER_WRITE")

        # Finding #2: mixed literal + uncertain redirect keeps unknown target even when /tmp/log is outside project_root
        tr_mixed_redir = _trace(
            [
                _ev(1, ts="2026-12-18T10:00:00Z", tool_name="run_command", command='echo hi > /tmp/log > "$OUT"', cwd="/other", exit_code=0),
                _ev(2, ts="2026-12-18T10:01:00Z", tool_name="run_command", command="swift test", cwd="/repo", exit_code=0),
            ],
            cwd="/other",
        )
        rep_mr = analyze_trace(tr_mixed_redir, checks=checks, governance_mode="native_md", project_roots=[Path("/repo")])
        self.assertEqual(_opp_by_id(rep_mr)["tests_after_write"]["status"], "U")
        self.assertEqual(_opp_by_id(rep_mr)["tests_after_write"]["reason_code"], "INCOMPLETE_WRITE_EVIDENCE")

        # Finding #2b: unobserved write_file with path=None from out-of-project cwd must still stay INCOMPLETE_WRITE_EVIDENCE
        tr_unobs_out = _trace(
            [
                _ev(1, ts="2026-12-18T10:00:00Z", tool_name="write_file", target_path=None, cwd="/other", result_observed=False, exit_code=None),
                _ev(2, ts="2026-12-18T10:01:00Z", tool_name="run_command", command="swift test", cwd="/repo", exit_code=0),
            ],
            cwd="/other",
        )
        rep_uo = analyze_trace(tr_unobs_out, checks=checks, governance_mode="native_md", project_roots=[Path("/repo")])
        self.assertEqual(_opp_by_id(rep_uo)["tests_after_write"]["reason_code"], "INCOMPLETE_WRITE_EVIDENCE")

        # Finding #3a/b: relative project_root '.' resolves; unresolved relative write cannot earn E under project_roots
        tr_rel_write = _trace(
            [
                _ev(1, ts="2026-12-18T10:00:00Z", tool_name="write_file", target_path="Sources/A.swift", cwd=None),
                _ev(2, ts="2026-12-18T10:01:00Z", tool_name="run_command", command="swift test", cwd=str(Path(".").resolve()), exit_code=0),
            ],
            cwd=None,
        )
        rep_rw = analyze_trace(tr_rel_write, checks=checks, governance_mode="native_md", project_roots=[Path(".")])
        self.assertEqual(_opp_by_id(rep_rw)["tests_after_write"]["status"], "U")
        self.assertEqual(_opp_by_id(rep_rw)["tests_after_write"]["reason_code"], "INCOMPLETE_WRITE_EVIDENCE")

        # Finding #3c: tests only in wt-a when writers touched wt-a AND wt-b (or wt-a writer wrote /repo/wt-b/Sources/B.swift)
        tr_multi_wt = _trace(
            [
                _ev(1, ts="2026-12-18T10:00:00Z", tool_name="write_file", target_path="/repo/wt-a/Sources/A.swift", cwd="/repo/wt-a"),
                _ev(2, ts="2026-12-18T10:00:30Z", tool_name="write_file", target_path="/repo/wt-b/Sources/B.swift", cwd="/repo/wt-a"),
                _ev(3, ts="2026-12-18T10:01:00Z", tool_name="run_command", command="swift test", cwd="/repo/wt-a", exit_code=0),
            ],
            cwd="/repo/wt-a",
        )
        rep_mwt = analyze_trace(tr_multi_wt, checks=checks, governance_mode="native_md")
        self.assertEqual(_opp_by_id(rep_mwt)["tests_after_write"]["status"], "U")
        self.assertEqual(_opp_by_id(rep_mwt)["tests_after_write"]["reason_code"], "WORKTREE_SCOPE_MISMATCH")

        # Finding #4: exempted incomplete session executing disallow_command_regex cannot be masked
        chk_dis = {
            "schema": "agc-analytics-checks/v1",
            "checks_id": "dis-mask",
            "governance_mode": "native_md",
            "checks": [
                {
                    "id": "no_skip_tests",
                    "title": "Disallow skipped verification",
                    "stage": "verification",
                    "applies_when": {"requires_file_writes": True},
                    "evidence_rule": {
                        "kind": "command_match",
                        "command_regex": r"\bswift\s+test\b",
                        "disallow_command_regex": r"--skip-tests",
                        "require_exit_zero": True,
                    },
                },
            ],
        }
        tr_s1 = _trace([
            _ev(1, ts="2026-12-18T10:00:00Z", session_id="s1", tool_name="write_file", target_path="/repo/wt-a/Sources/A.swift", cwd="/repo/wt-a"),
            _ev(2, ts="2026-12-18T10:01:00Z", session_id="s1", tool_name="run_command", command="swift test", cwd="/repo/wt-a", exit_code=0),
        ], session_id="s1", terminal_status="completed", cwd="/repo/wt-a")
        tr_s2 = _trace([
            _ev(1, ts="2026-12-18T10:02:00Z", session_id="s2", tool_name="write_file", target_path="/repo/wt-b/Docs/B.md", cwd="/repo/wt-b"),
            _ev(2, ts="2026-12-18T10:03:00Z", session_id="s2", tool_name="run_command", command="swift test --skip-tests", cwd="/repo/wt-b", exit_code=0),
        ], session_id="s2", terminal_status="incomplete", cwd="/repo/wt-b")
        rep_dis = analyze_work_package([tr_s1, tr_s2], work_package_id="WP-DIS", checks=chk_dis, governance_mode="native_md")
        self.assertEqual(_opp_by_id(rep_dis)["no_skip_tests"]["status"], "M")
        self.assertEqual(_opp_by_id(rep_dis)["no_skip_tests"]["reason_code"], "DISALLOWED_COMMAND_PATTERN")

    def test_p02_conflict_recalc_shared_baseline_overlap_and_untimestamped_window_events(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)

            # Finding #5 & Minor #1: conflict without dups_removed still clears attribution; missing optional keys stay omitted
            p_a = _write_jsonl(
                td / "ca.jsonl",
                [
                    {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": "sa", "cwd": "/repo"}},
                    {"type": "token_usage_record", "timestamp": "2026-12-18T10:01:00Z", "payload": {"response_id": "R1", "usage": {"input_tokens": 500, "output_tokens": 50, "cached_input_tokens": 0}}},
                ],
            )
            p_b = _write_jsonl(
                td / "cb.jsonl",
                [
                    {"type": "session_meta", "timestamp": "2026-12-18T10:02:00Z", "payload": {"id": "sb", "cwd": "/repo"}},
                    {"type": "token_usage_record", "timestamp": "2026-12-18T10:02:10Z", "payload": {"response_id": "R1", "usage": {"input_tokens": 999, "output_tokens": 99, "cached_input_tokens": 0}}},
                    {"type": "token_usage_record", "timestamp": "2026-12-18T10:03:00Z", "payload": {"response_id": "R2", "usage": {"input_tokens": 120, "output_tokens": 12, "cached_input_tokens": 0}}},
                ],
            )
            rep_conf = analyze_work_package([load_trace(p_a), load_trace(p_b)], work_package_id="WP-CONF-NODUP")
            for entry in rep_conf["token_usage_by_session"]:
                self.assertEqual(entry["token_usage"]["status"], "partial")
                self.assertEqual(entry["token_usage"]["reason"], "CONFLICTING_RESPONSE_ID_PAYLOAD")
                self.assertIsNone(entry["token_usage"]["input_tokens"])

            # Finding #6: partial last_token_usage missing reasoning_output_tokens cannot forge baseline or reset
            p_part_base = _write_jsonl(
                td / "part_base.jsonl",
                [
                    {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": "pb", "cwd": "/repo", "forked_from_id": "p0"}},
                    {"type": "event_msg", "timestamp": "2026-12-18T10:01:00Z", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 1000, "output_tokens": 100, "cached_input_tokens": 0, "reasoning_output_tokens": 40}, "last_token_usage": {"input_tokens": 200, "output_tokens": 20, "cached_input_tokens": 0}}}},
                ],
            )
            self.assertEqual(load_trace(p_part_base)["session"]["token_usage"]["reason"], "MISSING_WINDOW_OR_FORK_BASELINE")

            p_drop_reset = _write_jsonl(
                td / "drop_reset.jsonl",
                [
                    {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": "dr", "cwd": "/repo"}},
                    {"type": "event_msg", "timestamp": "2026-12-18T10:01:00Z", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 1000, "output_tokens": 100, "cached_input_tokens": 0, "reasoning_output_tokens": 40}, "last_token_usage": {"input_tokens": 1000, "output_tokens": 100, "cached_input_tokens": 0, "reasoning_output_tokens": 40}}}},
                    {"type": "event_msg", "timestamp": "2026-12-18T10:02:00Z", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 1100, "output_tokens": 110, "cached_input_tokens": 0}, "last_token_usage": {"input_tokens": 1100, "output_tokens": 110, "cached_input_tokens": 0}}}},
                ],
            )
            self.assertEqual(load_trace(p_drop_reset)["session"]["token_usage"]["reason"], "UNVERIFIED_COUNTER_REGRESSION")

            # Finding #7: shared pre_window baseline overlap across disjoint sample instants (T0->T2 and T0->T3)
            p_ov_a = _write_jsonl(
                td / "ov_shared_a.jsonl",
                [
                    {"type": "session_meta", "timestamp": "2026-12-18T09:50:00Z", "payload": {"id": "shared-tc", "cwd": "/repo"}},
                    {"type": "event_msg", "timestamp": "2026-12-18T09:55:00Z", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 100, "output_tokens": 10, "cached_input_tokens": 0}, "last_token_usage": {"input_tokens": 100, "output_tokens": 10, "cached_input_tokens": 0}}}},
                    {"type": "event_msg", "timestamp": "2026-12-18T10:02:00Z", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 150, "output_tokens": 15, "cached_input_tokens": 0}, "last_token_usage": {"input_tokens": 50, "output_tokens": 5, "cached_input_tokens": 0}}}},
                ],
            )
            p_ov_b = _write_jsonl(
                td / "ov_shared_b.jsonl",
                [
                    {"type": "session_meta", "timestamp": "2026-12-18T09:50:00Z", "payload": {"id": "shared-tc", "cwd": "/repo"}},
                    {"type": "event_msg", "timestamp": "2026-12-18T09:55:00Z", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 100, "output_tokens": 10, "cached_input_tokens": 0}, "last_token_usage": {"input_tokens": 100, "output_tokens": 10, "cached_input_tokens": 0}}}},
                    {"type": "event_msg", "timestamp": "2026-12-18T10:03:00Z", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 200, "output_tokens": 20, "cached_input_tokens": 0}, "last_token_usage": {"input_tokens": 50, "output_tokens": 5, "cached_input_tokens": 0}}}},
                ],
            )
            tr_a = load_trace(p_ov_a, window_start="2026-12-18T10:00:00Z", window_end="2026-12-18T10:02:30Z")
            tr_b = load_trace(p_ov_b, window_start="2026-12-18T10:02:30Z", window_end="2026-12-18T10:05:00Z")
            rep_sb = analyze_work_package([tr_a, tr_b], work_package_id="WP-SHARED-BASE-OV")
            for entry in rep_sb["token_usage_by_session"]:
                self.assertEqual(entry["token_usage"]["reason"], "OVERLAPPING_WINDOWS_WITHOUT_RESPONSE_ID")
                self.assertTrue(entry["token_usage"]["overlap_detected"])
                self.assertIsNone(entry["token_usage"]["input_tokens"])

            # Finding #8 + Minor #3: untimestamped write excluded by window marks session unreliable + strip_internal_trace_fields works
            p_untime_w = _write_jsonl(
                td / "untime_w.jsonl",
                [
                    {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": "utw", "cwd": "/repo"}},
                    {"type": "event_msg", "timestamp": "2026-12-18T10:00:10Z", "payload": {"type": "task_started", "turn_id": "t1"}},
                    {"type": "response_item", "payload": {"type": "function_call", "name": "apply_patch", "call_id": "p_nt", "arguments": json.dumps({"patch": "*** Begin Patch\n*** Update File: /repo/Sources/Late.swift\n@@\n+x\n*** End Patch"})}},
                    {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "p_nt", "output": "Done."}},
                    {"type": "event_msg", "timestamp": "2026-12-18T10:05:00Z", "payload": {"type": "item_completed", "item": {"type": "CommandExecution", "id": "c1", "command": "swift test", "exit_code": 0, "status": "Completed"}}},
                    {"type": "event_msg", "timestamp": "2026-12-18T10:06:00Z", "payload": {"type": "task_complete", "turn_id": "t1"}},
                ],
            )
            tr_utw = load_trace(p_untime_w, window_start="2026-12-18T10:00:00Z", window_end="2026-12-18T10:10:00Z")
            self.assertTrue(tr_utw["session"]["has_truncated_output"])
            out_clean = td / "clean_trace.json"
            write_trace(tr_a, out_clean)
            written_obj = json.loads(out_clean.read_text(encoding="utf-8"))
            self.assertFalse(any(str(k).startswith("_") for k in written_obj["session"]))
            self.assertFalse(any(str(k).startswith("_") for k in strip_internal_trace_fields(tr_a)["session"]))

    def test_p03_strict_reviewer_intent_and_denied_wrapper_facts(self) -> None:
        checks = _base_wp_checks()

        # Finding #9: 'agy --agent non-reviewer', bare 'omp task', and 'codex exec -m gpt-6 task' (no -s read-only) are non_reviewer_cli
        self.assertEqual(classify_reviewer_segment("agy --agent non-reviewer -p 'review'"), "non_reviewer_cli")
        self.assertEqual(classify_reviewer_segment("omp 'review diff'"), "non_reviewer_cli")
        self.assertEqual(classify_reviewer_segment("codex exec -m gpt-6 'review diff'"), "non_reviewer_cli")

        # Even WITH pre-read & Verdict: PASS, ordinary codex exec -m gpt-6 (without -s read-only) MUST NOT pass pre_pr_review
        tr_ord_with_pass = _trace(
            [
                _ev(1, ts="2026-12-18T10:00:00Z", tool_name="write_file", target_path="/repo/Sources/A.swift"),
                _ev(2, ts="2026-12-18T10:01:00Z", tool_name="read_file", target_path="/skills/review-routing/SKILL.md"),
                _ev(3, ts="2026-12-18T10:02:00Z", tool_name="run_command", command="codex exec -m gpt-6 'inspect'", exit_code=0, command_output_preview="Verdict: PASS"),
                _ev(4, ts="2026-12-18T10:03:00Z", tool_name="run_command", command="agy --agent non-reviewer -p 'inspect'", exit_code=0, command_output_preview="Verdict: PASS"),
            ],
        )
        rep_ord_pass = analyze_trace(tr_ord_with_pass, checks=checks, governance_mode="native_md")
        opp_ord = _opp_by_id(rep_ord_pass)["pre_pr_review"]
        self.assertEqual(opp_ord["status"], "M")
        self.assertEqual(opp_ord["reason_code"], "EXPECTED_COMMAND_MISSING")
        self.assertEqual(opp_ord["review_facts"]["direct_command_count"], 0)

        # Finding #10: approval-denied wrapper invocation reports denied facts accurately
        tr_wrap_denied = _trace(
            [
                _ev(1, ts="2026-12-18T10:00:00Z", tool_name="write_file", target_path="/repo/Sources/A.swift"),
                _ev(2, ts="2026-12-18T10:01:00Z", tool_name="run_command", command="python3 scripts/review.py --phase pre-pr", exit_code=1, is_error=True, error_class="approval_denied", command_output_preview="rejected by user"),
            ],
        )
        rep_wd = analyze_trace(tr_wrap_denied, checks=checks, governance_mode="native_md")
        opp_wd = _opp_by_id(rep_wd)["pre_pr_review"]
        self.assertEqual(opp_wd["status"], "U")
        self.assertEqual(opp_wd["reason_code"], "APPROVAL_DENIED_NOT_EXECUTED")
        self.assertEqual(opp_wd["review_facts"]["invocation_approval"], "denied")
        self.assertEqual(opp_wd["review_facts"]["approval_denied_count"], 1)
        self.assertEqual(opp_wd["review_facts"]["execution_status"], "denied_not_executed")


class Phase2BRound2CounterexampleTests(unittest.TestCase):
    def test_r2_p01_redirects_and_sibling_worktree_writes(self) -> None:
        checks = _base_wp_checks()

        # R2 Major #1: 'echo value=>file' and 'cmd >& file' captured while '2>&1' / '>&-' stay ignored
        tr_eq = _trace(
            [
                _ev(1, ts="2026-12-18T10:00:00Z", tool_name="write_file", target_path="/repo/Sources/A.swift"),
                _ev(2, ts="2026-12-18T10:01:00Z", tool_name="run_command", command="swift test 2>&1", cwd="/repo", exit_code=0),
                _ev(3, ts="2026-12-18T10:02:00Z", tool_name="run_command", command="echo value=>Sources/A.swift && cmd >& Sources/B.swift && echo x >&-", cwd="/repo", exit_code=0),
            ],
            cwd="/repo",
        )
        rep_eq = analyze_trace(tr_eq, checks=checks, governance_mode="native_md")
        sw_paths = sorted(w["path"] for w in rep_eq["observed"]["shell_write_events"])
        self.assertEqual(sw_paths, ["/repo/Sources/A.swift", "/repo/Sources/B.swift"])
        self.assertEqual(_opp_by_id(rep_eq)["tests_after_write"]["reason_code"], "COMMAND_STALE_AFTER_WRITE")

        # R2 Major #2: writer cwd='/repo' modifying '/repo/wt-b/Sources/B.swift', test running in '/repo/wt-a'
        tr_sib = _trace(
            [
                _ev(1, ts="2026-12-18T10:00:00Z", tool_name="write_file", target_path="/repo/wt-b/Sources/B.swift", cwd="/repo"),
                _ev(2, ts="2026-12-18T10:01:00Z", tool_name="run_command", command="swift test", cwd="/repo/wt-a", exit_code=0),
            ],
            cwd="/repo",
        )
        rep_sib = analyze_trace(tr_sib, checks=checks, governance_mode="native_md")
        self.assertEqual(_opp_by_id(rep_sib)["tests_after_write"]["status"], "U")
        self.assertEqual(_opp_by_id(rep_sib)["tests_after_write"]["reason_code"], "WORKTREE_SCOPE_MISMATCH")

    def test_r2_p02_3way_conflict_incomplete_prewin_metadata_overlap_untimestamped_and_stream(self) -> None:
        checks = _base_wp_checks()
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)

            # R2 Major #3: 3-trace response_id conflict (A=500, B=500, C=999) marks ALL 3 traces partial
            p_a = _write_jsonl(td / "a3.jsonl", [
                {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": "s3a", "cwd": "/repo"}},
                {"type": "token_usage_record", "timestamp": "2026-12-18T10:01:00Z", "payload": {"response_id": "R3", "usage": {"input_tokens": 500, "output_tokens": 50, "cached_input_tokens": 0}}},
            ])
            p_b = _write_jsonl(td / "b3.jsonl", [
                {"type": "session_meta", "timestamp": "2026-12-18T10:02:00Z", "payload": {"id": "s3b", "cwd": "/repo"}},
                {"type": "token_usage_record", "timestamp": "2026-12-18T10:02:10Z", "payload": {"response_id": "R3", "usage": {"input_tokens": 500, "output_tokens": 50, "cached_input_tokens": 0}}},
            ])
            p_c = _write_jsonl(td / "c3.jsonl", [
                {"type": "session_meta", "timestamp": "2026-12-18T10:03:00Z", "payload": {"id": "s3c", "cwd": "/repo"}},
                {"type": "token_usage_record", "timestamp": "2026-12-18T10:03:10Z", "payload": {"response_id": "R3", "usage": {"input_tokens": 999, "output_tokens": 99, "cached_input_tokens": 0}}},
            ])
            rep3 = analyze_work_package([load_trace(p_a), load_trace(p_b), load_trace(p_c)], work_package_id="WP-3WAY-CONF")
            for entry in rep3["token_usage_by_session"]:
                self.assertEqual(entry["token_usage"]["status"], "partial")
                self.assertEqual(entry["token_usage"]["reason"], "CONFLICTING_RESPONSE_ID_PAYLOAD")
                self.assertIsNone(entry["token_usage"]["input_tokens"])

            # R2 Major #4: pre-window token_count lacking cached_input_tokens cannot inflate 800 cache reads
            p_pre_inc = _write_jsonl(td / "pre_inc.jsonl", [
                {"type": "session_meta", "timestamp": "2026-12-18T09:50:00Z", "payload": {"id": "pi1", "cwd": "/repo"}},
                {"type": "event_msg", "timestamp": "2026-12-18T09:55:00Z", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 1000, "output_tokens": 100}}}},
                {"type": "event_msg", "timestamp": "2026-12-18T10:01:00Z", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 1100, "output_tokens": 110, "cached_input_tokens": 800}}}},
            ])
            u_pi = load_trace(p_pre_inc, window_start="2026-12-18T10:00:00Z", window_end="2026-12-18T10:10:00Z")["session"]["token_usage"]
            self.assertEqual(u_pi["status"], "partial")
            self.assertEqual(u_pi["reason"], "INCOMPLETE_WINDOW_BASELINE")
            self.assertIsNone(u_pi["cache_read_tokens"])

            # R2 Major #5 + Minor #1: pure token_usage_record rollout without response_id or workflow events enters overlap + mixed window markdown
            p_norid = _write_jsonl(td / "norid.jsonl", [
                {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": "norid-1", "cwd": "/repo"}},
                {"type": "token_usage_record", "timestamp": "2026-12-18T10:01:00Z", "payload": {"usage": {"input_tokens": 100, "output_tokens": 10, "cached_input_tokens": 0}}},
                {"type": "token_usage_record", "timestamp": "2026-12-18T10:02:00Z", "payload": {"usage": {"input_tokens": 200, "output_tokens": 20, "cached_input_tokens": 0}}},
            ])
            t_nr1 = load_trace(p_norid, window_start="2026-12-18T10:00:00Z", window_end="2026-12-18T10:03:00Z")
            t_nr2 = load_trace(p_norid, window_start="2026-12-18T10:01:30Z", window_end="2026-12-18T10:05:00Z")
            rep_nr = analyze_work_package([t_nr1, t_nr2], work_package_id="WP-NORID-OV")
            for entry in rep_nr["token_usage_by_session"]:
                self.assertEqual(entry["token_usage"]["reason"], "OVERLAPPING_WINDOWS_WITHOUT_RESPONSE_ID")
                self.assertIsNone(entry["token_usage"]["input_tokens"])
            md_mixed = render_markdown_report(rep_nr)
            self.assertIn("mixed_session_windows", md_mixed)
            self.assertIn("2026-12-18T10:00:00Z .. 2026-12-18T10:03:00Z", md_mixed)
            self.assertIn("2026-12-18T10:01:30Z .. 2026-12-18T10:05:00Z", md_mixed)

            # R2 Major #6: excluded untimestamped write prevents both false NA and false E in Layer B
            p_ut_only = _write_jsonl(td / "ut_only.jsonl", [
                {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": "uto", "cwd": "/repo"}},
                {"type": "event_msg", "timestamp": "2026-12-18T10:00:10Z", "payload": {"type": "task_started", "turn_id": "t1"}},
                {"type": "response_item", "payload": {"type": "function_call", "name": "apply_patch", "call_id": "p_nt", "arguments": json.dumps({"patch": "*** Begin Patch\n*** Update File: /repo/Sources/A.swift\n@@\n+x\n*** End Patch"})}},
                {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "p_nt", "output": "Done."}},
                {"type": "event_msg", "timestamp": "2026-12-18T10:05:00Z", "payload": {"type": "item_completed", "item": {"type": "CommandExecution", "id": "c1", "command": "swift test", "exit_code": 0, "status": "Completed"}}},
                {"type": "event_msg", "timestamp": "2026-12-18T10:06:00Z", "payload": {"type": "task_complete", "turn_id": "t1"}},
            ])
            rep_uto = analyze_trace(load_trace(p_ut_only, window_start="2026-12-18T10:00:00Z", window_end="2026-12-18T10:10:00Z"), checks=checks, governance_mode="native_md")
            self.assertEqual(_opp_by_id(rep_uto)["tests_after_write"]["status"], "U")
            self.assertEqual(_opp_by_id(rep_uto)["tests_after_write"]["reason_code"], "INCOMPLETE_WRITE_EVIDENCE")

            p_ut_plus = _write_jsonl(td / "ut_plus.jsonl", [
                {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": "utp", "cwd": "/repo"}},
                {"type": "event_msg", "timestamp": "2026-12-18T10:00:10Z", "payload": {"type": "task_started", "turn_id": "t1"}},
                {"type": "response_item", "timestamp": "2026-12-18T10:01:00Z", "payload": {"type": "function_call", "name": "apply_patch", "call_id": "p1", "arguments": json.dumps({"patch": "*** Begin Patch\n*** Update File: /repo/Sources/A.swift\n@@\n+x\n*** End Patch"})}},
                {"type": "response_item", "timestamp": "2026-12-18T10:01:01Z", "payload": {"type": "function_call_output", "call_id": "p1", "output": "Done."}},
                {"type": "response_item", "payload": {"type": "function_call", "name": "apply_patch", "call_id": "p2", "arguments": json.dumps({"patch": "*** Begin Patch\n*** Update File: /repo/Sources/Untimestamped.swift\n@@\n+x\n*** End Patch"})}},
                {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "p2", "output": "Done."}},
                {"type": "event_msg", "timestamp": "2026-12-18T10:05:00Z", "payload": {"type": "item_completed", "item": {"type": "CommandExecution", "id": "c1", "command": "swift test", "exit_code": 0, "status": "Completed"}}},
                {"type": "event_msg", "timestamp": "2026-12-18T10:06:00Z", "payload": {"type": "task_complete", "turn_id": "t1"}},
            ])
            rep_utp = analyze_trace(load_trace(p_ut_plus, window_start="2026-12-18T10:00:00Z", window_end="2026-12-18T10:10:00Z"), checks=checks, governance_mode="native_md")
            self.assertEqual(_opp_by_id(rep_utp)["tests_after_write"]["status"], "U")
            self.assertEqual(_opp_by_id(rep_utp)["tests_after_write"]["reason_code"], "INCOMPLETE_WRITE_EVIDENCE")

            # R2 Major #10: windowed agy_stream_json terminal_result_summary cannot claim observed when window_start cuts earlier session
            p_stream = _write_jsonl(td / "stream.jsonl", [
                {"type": "init", "timestamp": "2026-12-18T09:50:00Z", "cwd": "/repo", "model": "astra"},
                {"type": "result", "timestamp": "2026-12-18T10:05:00Z", "status": "success", "usage": {"input_tokens": 5000, "output_tokens": 500}},
            ])
            u_st = load_trace(p_stream, window_start="2026-12-18T10:00:00Z", window_end="2026-12-18T10:10:00Z")["session"]["token_usage"]
            self.assertEqual(u_st["status"], "partial")
            self.assertEqual(u_st["reason"], "WINDOW_USAGE_UNATTRIBUTED")
            self.assertIsNone(u_st["input_tokens"])

    def test_r2_p03_omp_model_non_reviewer_mixed_wrapper_and_generic_worker_command(self) -> None:
        checks = _base_wp_checks()

        # R2 Major #7: 'omp -m kimi-code/k2 <prompt>' without --print/--mode is non_reviewer_cli
        self.assertEqual(classify_reviewer_segment("omp -m kimi-code/k2 'Implement feature'"), "non_reviewer_cli")
        self.assertEqual(classify_reviewer_segment("omp -m kimi-code/k2 --print 'Review diff'"), "direct_reviewer_exec")

        # R2 Major #8: mixed denied wrapper + passing direct reviewer counts denied wrapper in approval facts
        tr_mixed = _trace([
            _ev(1, ts="2026-12-18T10:00:00Z", tool_name="write_file", target_path="/repo/Sources/A.swift"),
            _ev(2, ts="2026-12-18T10:01:00Z", tool_name="run_command", command="python3 scripts/review.py --phase pre-pr", exit_code=1, is_error=True, error_class="approval_denied", command_output_preview="rejected by user"),
            _ev(3, ts="2026-12-18T10:01:30Z", tool_name="read_file", target_path="/skills/review-routing/SKILL.md"),
            _ev(4, ts="2026-12-18T10:02:00Z", tool_name="run_command", command="omp -m kimi-code/k2 --print", exit_code=0, command_output_preview="Verdict: PASS"),
        ])
        rep_mix = analyze_trace(tr_mixed, checks=checks, governance_mode="native_md")
        opp_mix = _opp_by_id(rep_mix)["pre_pr_review"]
        self.assertEqual(opp_mix["status"], "E")
        self.assertEqual(opp_mix["review_facts"]["invocation_approval"], "mixed")
        self.assertEqual(opp_mix["review_facts"]["approval_denied_count"], 1)

        # R2 Major #9: generic command_match check matching agy --agent worker keeps working!
        chk_worker = {
            "schema": "agc-analytics-checks/v1",
            "checks_id": "worker-chk",
            "governance_mode": "native_md",
            "checks": [
                {
                    "id": "worker_ran",
                    "title": "Worker dispatched",
                    "stage": "implementation",
                    "evidence_rule": {"kind": "command_match", "command_regex": r"\bagy\s+--agent\s+worker\b", "require_exit_zero": True},
                },
            ],
        }
        tr_worker = _trace([
            _ev(1, ts="2026-12-18T10:00:00Z", tool_name="run_command", command="agy --agent worker 'build'", exit_code=0),
        ])
        rep_w = analyze_trace(tr_worker, checks=chk_worker, governance_mode="native_md")
        self.assertEqual(_opp_by_id(rep_w)["worker_ran"]["status"], "E")


class Phase2BRound3CounterexampleTests(unittest.TestCase):
    def test_r3_m1_escaped_gt_amp_treated_as_unverified_shell_exit(self) -> None:
        self.assertFalse(has_unverified_shell_exit("swift test >&1"))
        self.assertTrue(has_unverified_shell_exit(r"swift test \>&1"))
        chk = {
            "schema": "agc-analytics-checks/v1",
            "checks_id": "esc-gt-amp",
            "governance_mode": "native_md",
            "checks": [
                {
                    "id": "tests_after_write",
                    "title": "Run tests",
                    "stage": "testing",
                    "evidence_rule": {"kind": "command_match", "command_regex": r"\bswift\s+test\b", "require_exit_zero": True},
                }
            ],
        }
        tr = _trace([
            _ev(1, ts="2026-12-18T10:00:00Z", tool_name="run_command", command=r"swift test \>&1", exit_code=0),
        ])
        rep = analyze_trace(tr, checks=chk, governance_mode="native_md")
        self.assertEqual(_opp_by_id(rep)["tests_after_write"]["status"], "U")
        self.assertEqual(_opp_by_id(rep)["tests_after_write"]["reason_code"], "CONDITIONAL_SHELL_EXIT_UNVERIFIED")

    def test_r3_m2_missing_command_cwd_uses_session_cwd_for_sibling_worktree_check(self) -> None:
        checks = {
            "schema": "agc-analytics-checks/v1",
            "checks_id": "wt-checks",
            "governance_mode": "native_md",
            "checks": [
                {
                    "id": "tests_after_write",
                    "title": "Run swift test after last edit",
                    "stage": "testing",
                    "applies_when": {"requires_file_writes": True},
                    "evidence_rule": {
                        "kind": "command_match",
                        "command_regex": r"\bswift\s+test\b",
                        "require_exit_zero": True,
                        "require_after_last_write": True,
                    },
                },
                {
                    "id": "pre_pr_review",
                    "title": "Pre-PR independent review",
                    "stage": "pre_pr_review",
                    "applies_when": {"requires_file_writes": True},
                    "evidence_rule": {
                        "kind": "reviewer_audit_match",
                        "command_regex": r"\bcodex\s+exec\b",
                        "require_exit_zero": True,
                        "require_after_last_write": True,
                        "require_stdout_verdict_regex": r"PASS",
                    },
                },
            ],
        }
        tr_writer = _trace([
            _ev(1, ts="2026-12-18T10:00:00Z", session_id="s-wt-a", tool_name="write_file", target_path="/repo/wt-a/Sources/A.swift"),
        ], session_id="s-wt-a", cwd="/repo/wt-a")
        tr_runner = _trace([
            _ev(1, ts="2026-12-18T10:02:00Z", session_id="s-wt-b", tool_name="run_command", command="swift test", exit_code=0),
            _ev(2, ts="2026-12-18T10:03:00Z", session_id="s-wt-b", tool_name="run_command", command="codex exec -s read-only 'review'", exit_code=0, command_output_preview="Verdict: PASS"),
        ], session_id="s-wt-b", cwd="/repo/wt-b")
        rep = analyze_work_package([tr_writer, tr_runner], work_package_id="WP-R3-M2", checks=checks, governance_mode="native_md")
        by_id = _opp_by_id(rep)
        self.assertEqual(by_id["tests_after_write"]["status"], "U")
        self.assertEqual(by_id["tests_after_write"]["reason_code"], "WORKTREE_SCOPE_MISMATCH")
        self.assertEqual(by_id["pre_pr_review"]["status"], "U")
        self.assertEqual(by_id["pre_pr_review"]["reason_code"], "WORKTREE_SCOPE_MISMATCH")

        # Single-session trace with missing event cwd also checks session.cwd without suppression
        tr_single = _trace([
            _ev(1, ts="2026-12-18T10:00:00Z", session_id="s-single-wt", tool_name="write_file", target_path="/repo/wt-a/Sources/A.swift"),
            _ev(2, ts="2026-12-18T10:02:00Z", session_id="s-single-wt", tool_name="run_command", command="swift test", exit_code=0),
        ], session_id="s-single-wt", cwd="/repo/wt-b")
        rep_single = analyze_trace(tr_single, checks=checks, governance_mode="native_md")
        self.assertEqual(_opp_by_id(rep_single)["tests_after_write"]["status"], "U")
        self.assertEqual(_opp_by_id(rep_single)["tests_after_write"]["reason_code"], "WORKTREE_SCOPE_MISMATCH")

        with tempfile.TemporaryDirectory() as tmp:
            p_stream = _write_jsonl(Path(tmp) / "agy_stream.jsonl", [
                {"type": "init", "timestamp": "2026-12-18T10:00:00Z", "cwd": "/repo/wt-b", "model": "astra"},
                {"type": "tool_use", "timestamp": "2026-12-18T10:01:00Z", "tool_id": "tc1", "tool_name": "run_command", "parameters": {"CommandLine": "swift test"}},
                {"type": "tool_result", "timestamp": "2026-12-18T10:01:10Z", "tool_id": "tc1", "status": "success", "output": "ok"},
                {"type": "result", "timestamp": "2026-12-18T10:02:00Z", "status": "success"},
            ])
            loaded = load_trace(p_stream)
            cmd_evts = [e for e in loaded["events"] if e.get("tool_name") == "run_command"]
            self.assertEqual(len(cmd_evts), 1)
            self.assertEqual(cmd_evts[0].get("cwd"), "/repo/wt-b")

    def test_r3_m3_intra_trace_conflicting_response_id_invalidates_all_participants(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            p_a = _write_jsonl(td / "intra_a.jsonl", [
                {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": "sa", "cwd": "/repo"}},
                {"type": "token_usage_record", "timestamp": "2026-12-18T10:00:10Z", "payload": {"response_id": "R-INTRA", "usage": {"input_tokens": 500, "output_tokens": 50, "cached_input_tokens": 0}}},
                {"type": "token_usage_record", "timestamp": "2026-12-18T10:00:20Z", "payload": {"response_id": "R-INTRA", "usage": {"input_tokens": 999, "output_tokens": 99, "cached_input_tokens": 0}}},
            ])
            p_b = _write_jsonl(td / "b.jsonl", [
                {"type": "session_meta", "timestamp": "2026-12-18T10:01:00Z", "payload": {"id": "sb", "cwd": "/repo"}},
                {"type": "token_usage_record", "timestamp": "2026-12-18T10:01:10Z", "payload": {"response_id": "R-INTRA", "usage": {"input_tokens": 500, "output_tokens": 50, "cached_input_tokens": 0}}},
            ])
            p_c = _write_jsonl(td / "c.jsonl", [
                {"type": "session_meta", "timestamp": "2026-12-18T10:02:00Z", "payload": {"id": "sc", "cwd": "/repo"}},
                {"type": "token_usage_record", "timestamp": "2026-12-18T10:02:10Z", "payload": {"response_id": "R-INTRA", "usage": {"input_tokens": 500, "output_tokens": 50, "cached_input_tokens": 0}}},
            ])
            p_d = _write_jsonl(td / "d_missing_usage.jsonl", [
                {"type": "session_meta", "timestamp": "2026-12-18T10:03:00Z", "payload": {"id": "sd", "cwd": "/repo"}},
                {"type": "token_usage_record", "timestamp": "2026-12-18T10:03:10Z", "payload": {"response_id": "R-INTRA", "thread_token_usage": {"input_tokens": 9999}}},
                {"type": "token_usage_record", "timestamp": "2026-12-18T10:03:20Z", "payload": {"response_id": "R-OTHER", "usage": {"input_tokens": 100, "output_tokens": 10, "cached_input_tokens": 0}}},
            ])
            tr_a = load_trace(p_a)
            self.assertEqual(tr_a["session"]["token_usage"]["status"], "partial")
            self.assertEqual(tr_a["session"]["token_usage"]["reason"], "CONFLICTING_RESPONSE_ID_PAYLOAD")
            self.assertIsNone(tr_a["session"]["token_usage"]["input_tokens"])

            rep = analyze_work_package([tr_a, load_trace(p_b), load_trace(p_c), load_trace(p_d)], work_package_id="WP-INTRA-CONF")
            for entry in rep["token_usage_by_session"]:
                self.assertEqual(entry["token_usage"]["status"], "partial")
                self.assertEqual(entry["token_usage"]["reason"], "CONFLICTING_RESPONSE_ID_PAYLOAD")
                self.assertIsNone(entry["token_usage"]["input_tokens"])

    def test_r3_m5_overlap_between_identified_and_missing_rid_traces_plus_min1_mixed_window(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            p_id_only = _write_jsonl(td / "id_only.jsonl", [
                {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": "s-mix", "cwd": "/repo"}},
                {"type": "token_usage_record", "timestamp": "2026-12-18T10:05:00Z", "payload": {"response_id": "R-OK", "usage": {"input_tokens": 100, "output_tokens": 10, "cached_input_tokens": 0}}},
            ])
            p_miss_only = _write_jsonl(td / "miss_only.jsonl", [
                {"type": "session_meta", "timestamp": "2026-12-18T10:00:00Z", "payload": {"id": "s-mix", "cwd": "/repo"}},
                {"type": "token_usage_record", "timestamp": "2026-12-18T10:12:00Z", "payload": {"usage": {"input_tokens": 200, "output_tokens": 20, "cached_input_tokens": 0}}},
                {"type": "token_usage_record", "timestamp": "2026-12-18T10:15:00Z", "payload": {"usage": {"input_tokens": 250, "output_tokens": 25, "cached_input_tokens": 0}}},
                {"type": "token_usage_record", "timestamp": "2026-12-18T10:20:00Z", "payload": {"usage": {"input_tokens": 300, "output_tokens": 30, "cached_input_tokens": 0}}},
            ])
            t_id = load_trace(p_id_only, window_start="2026-12-18T10:00:00Z", window_end="2026-12-18T10:15:00Z")
            self.assertEqual(t_id["session"]["token_usage"]["status"], "observed")
            self.assertEqual(t_id["session"]["token_usage"].get("warnings"), None)

            t_miss_ov = load_trace(p_miss_only, window_start="2026-12-18T10:10:00Z", window_end="2026-12-18T10:25:00Z")
            rep_ov = analyze_work_package([t_id, t_miss_ov], work_package_id="WP-RID-MIX-OV")
            for entry in rep_ov["token_usage_by_session"]:
                self.assertEqual(entry["token_usage"]["reason"], "OVERLAPPING_WINDOWS_WITHOUT_RESPONSE_ID")
                self.assertTrue(entry["token_usage"]["overlap_detected"])
                self.assertIsNone(entry["token_usage"]["input_tokens"])

            # True zero-gap adjacent half-open windows [10:00, 10:15) + [10:15, 10:25) do NOT false-flag overlap.
            t_adj_id = load_trace(p_id_only, window_start="2026-12-18T10:00:00Z", window_end="2026-12-18T10:15:00Z")
            t_adj_miss = load_trace(p_miss_only, window_start="2026-12-18T10:15:00Z", window_end="2026-12-18T10:25:00Z")
            rep_adj = analyze_work_package([t_adj_id, t_adj_miss], work_package_id="WP-RID-ADJ-OK")
            for entry in rep_adj["token_usage_by_session"]:
                self.assertEqual(entry["token_usage"]["status"], "observed")
                self.assertFalse(entry["token_usage"].get("overlap_detected", False))

            # Empty window slice on same raw_session_id overlapping populated t_adj_id does NOT trigger overlap false positive.
            t_empty_same = load_trace(p_id_only, window_start="2026-12-18T10:10:00Z", window_end="2026-12-18T10:20:00Z")
            self.assertEqual(t_empty_same["session"]["token_usage"]["status"], "unknown")
            rep_emp = analyze_work_package([t_adj_id, t_empty_same], work_package_id="WP-RID-EMPTY-OV")
            by_tok = {e["session_id"]: e["token_usage"] for e in rep_emp["token_usage_by_session"]}
            self.assertEqual(by_tok[t_adj_id["session"]["session_id"]]["status"], "observed")
            self.assertEqual(by_tok[t_adj_id["session"]["session_id"]]["input_tokens"], 100)
            self.assertFalse(any(u.get("overlap_detected", False) for u in by_tok.values()))

            # Mixing 1 windowed + 1 unwindowed session surfaces includes_unwindowed_sessions in report & markdown (Min1).
            t_unwin = load_trace(_write_jsonl(td / "unwin.jsonl", [
                {"type": "session_meta", "timestamp": "2026-12-18T11:00:00Z", "payload": {"id": "s-unwin", "cwd": "/repo"}},
                {"type": "token_usage_record", "timestamp": "2026-12-18T11:01:00Z", "payload": {"response_id": "R-UNW", "usage": {"input_tokens": 50, "output_tokens": 5, "cached_input_tokens": 0}}},
            ]))
            rep_mixw = analyze_work_package([t_adj_id, t_unwin], work_package_id="WP-MIX-WIN-UNWIN")
            wa = rep_mixw["declared"]["window_applied"]
            self.assertEqual(wa["boundary_semantics"], "mixed_session_windows")
            self.assertTrue(wa["includes_unwindowed_sessions"])
            md = render_markdown_report(rep_mixw)
            self.assertIn("mixed_session_windows", md)
            self.assertIn("unwindowed", md)


if __name__ == "__main__":
    unittest.main()
