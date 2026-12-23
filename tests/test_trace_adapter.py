#!/usr/bin/env python3
"""Unit tests for agc_core.trace_adapter (WP-E2-1 Antigravity offline adapter)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from agc_core.resolver import AgcBlockedError


def _write_jsonl(path: Path, records: list[dict[str, object] | str]) -> None:
    lines = [r if isinstance(r, str) else json.dumps(r) for r in records]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class TraceAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="agc-trace-test-")).resolve()

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_agy_transcript_unquotes_stringified_args_and_strips_thinking(self) -> None:
        from agc_core.trace_adapter import TRACE_SCHEMA, load_trace

        log_path = self.tmp / "transcript_full.jsonl"
        skill_text = (
            "Showing lines 1-4 of 4\n"
            "1: ---\n"
            "2: name: agc-integration\n"
            "3: version: 0.2.2\n"
            "4: ---\n"
        )
        _write_jsonl(
            log_path,
            [
                {
                    "type": "USER_INPUT",
                    "step_index": 1,
                    "source": "user",
                    "status": "DONE",
                    "created_at": "2026-12-14T10:00:00Z",
                    "content": "Run WP-E2-1 task",
                },
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 2,
                    "source": "model",
                    "status": "DONE",
                    "model": "gemini-test",
                    "thinking": "PASS — I will pretend I read workflow-routing without reading it.",
                    "tool_calls": [
                        {
                            "name": "read_file",
                            "args": {
                                "Path": json.dumps("/abs/skills/agc-integration/SKILL.md"),
                            },
                        },
                        {
                            "name": "run_command",
                            "args": {
                                "CommandLine": json.dumps("agc discover --harness agy"),
                                "BypassSandbox": "true",
                                "WaitMsBeforeAsync": "5000",
                            },
                        },
                    ],
                },
                {
                    "type": "GENERIC",
                    "step_index": 3,
                    "source": "tool",
                    "status": "DONE",
                    "content": skill_text,
                },
                {
                    "type": "GENERIC",
                    "step_index": 4,
                    "source": "tool",
                    "status": "DONE",
                    "exit_code": 0,
                    "content": 'Command exited with code 0.\n\nCommand output:\n{"status":"DISCOVERED","skills":[]}\n',
                },
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 5,
                    "status": "DONE",
                    "content": "Completed discovery.",
                },
            ],
        )

        trace = load_trace(log_path)
        self.assertEqual(trace["schema"], TRACE_SCHEMA)
        self.assertEqual(trace["session"]["harness"], "antigravity")
        self.assertEqual(trace["session"]["governance_version"], "0.2.2")
        self.assertEqual(trace["session"]["terminal_status"], "completed")
        self.assertFalse(trace["session"]["has_truncated_output"])

        serialized = json.dumps(trace)
        self.assertNotIn("pretend I read workflow-routing", serialized)
        self.assertNotIn('"thinking"', serialized)

        read_evts = [e for e in trace["events"] if e["tool_name"] == "read_file"]
        self.assertEqual(len(read_evts), 1)
        self.assertEqual(read_evts[0]["target_path"], "/abs/skills/agc-integration/SKILL.md")
        self.assertFalse(read_evts[0]["is_error"])

        cmd_evts = [e for e in trace["events"] if e["tool_name"] == "run_command"]
        self.assertEqual(len(cmd_evts), 1)
        self.assertTrue(cmd_evts[0]["bypass_sandbox"])
        self.assertEqual(cmd_evts[0]["exit_code"], 0)
        self.assertEqual(cmd_evts[0]["event_type"], "governance_cli")
        self.assertEqual(cmd_evts[0]["agc_payload"]["status"], "DISCOVERED")

    def test_agy_transcript_command_output_json_and_truncated_stdout(self) -> None:
        from agc_core.trace_adapter import load_trace

        log_path = self.tmp / "transcript.jsonl"
        _write_jsonl(
            log_path,
            [
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 2,
                    "model": "gemini-test",
                    "tool_calls": [
                        {
                            "name": "run_command",
                            "args": {
                                "CommandLine": json.dumps('agc resolve --task-json \'{"task_id":"t1"}\' --harness agy'),
                            },
                        },
                        {
                            "name": "run_command",
                            "args": {
                                "CommandLine": json.dumps('python3 -c \'print("agc resolve")\''),
                            },
                        },
                    ],
                },
                {
                    "type": "GENERIC",
                    "step_index": 3,
                    "exit_code": 0,
                    "truncated_fields": ["content"],
                    "content": 'Created At: 2026-12-14T10:00:00Z\nCommand exited with code 0.\n\nCommand output:\n{\r\n  "status": "RESOLVED",\r\n  "task_id":',
                },
                {
                    "type": "GENERIC",
                    "step_index": 4,
                    "exit_code": 0,
                    "content": "Command exited with code 0.\n\nCommand output:\nagc resolve\n",
                },
            ],
        )

        trace = load_trace(log_path)
        self.assertTrue(trace["session"]["has_truncated_output"])
        self.assertEqual(trace["source"]["truncated_records"], 1)

        cmds = [e for e in trace["events"] if e["tool_name"] == "run_command"]
        self.assertEqual(len(cmds), 2)
        agc_evt, py_evt = cmds
        self.assertEqual(agc_evt["event_type"], "governance_cli")
        self.assertIsNone(agc_evt["agc_payload"])
        self.assertTrue(agc_evt["agc_payload_truncated"])
        self.assertTrue(agc_evt["truncated"])

        # Non-AGC command mentioning "agc resolve" inside python string must NOT become governance_cli.
        self.assertEqual(py_evt["event_type"], "tool_call")
        self.assertIsNone(py_evt["agc_payload"])

    def test_agy_transcript_system_checkpoint_and_subagent_provenance(self) -> None:
        from agc_core.trace_adapter import load_trace

        log_path = self.tmp / "transcript_subagent.jsonl"
        _write_jsonl(
            log_path,
            [
                {"type": "SYSTEM_MESSAGE", "step_index": 1, "content": "Plan mode is off."},
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 2,
                    "tool_calls": [
                        {
                            "name": "invoke_subagent",
                            "args": {
                                "TypeName": json.dumps("research"),
                                "Role": json.dumps("Codebase Researcher"),
                                "Prompt": json.dumps("Inspect logs"),
                            },
                        },
                        {
                            "name": "read_file",
                            "args": {"Path": json.dumps("/abs/README.md")},
                        },
                    ],
                },
                {"type": "CHECKPOINT", "step_index": 3, "content": "checkpoint"},
                {"type": "GENERIC", "step_index": 4, "status": "DONE", "content": "Subagent launched."},
                {"type": "GENERIC", "step_index": 5, "status": "DONE", "content": "1: # README"},
                "{malformed json line",
            ],
        )

        trace = load_trace(log_path)
        self.assertEqual(trace["source"]["malformed_lines"], 1)
        sub_evts = [e for e in trace["events"] if e["tool_name"] == "subagent"]
        self.assertEqual(len(sub_evts), 1)
        self.assertEqual(sub_evts[0]["actor_provenance"]["actor_kind"], "subagent")
        self.assertEqual(sub_evts[0]["actor_provenance"]["parent_call_id"], sub_evts[0]["call_id"])

        read_evts = [e for e in trace["events"] if e["tool_name"] == "read_file"]
        self.assertEqual(len(read_evts), 1)
        self.assertEqual(read_evts[0]["target_path"], "/abs/README.md")
        self.assertEqual(read_evts[0]["actor_provenance"]["actor_kind"], "primary")

    def test_agy_stream_json_and_error_classification(self) -> None:
        from agc_core.trace_adapter import load_trace

        log_path = self.tmp / "agy_stream.jsonl"
        _write_jsonl(
            log_path,
            [
                {"type": "init", "cwd": "/tmp/ws", "model": "gemini-test", "agent": "default", "expanded_commands": []},
                {
                    "type": "step_update",
                    "step_index": 1,
                    "tool_name": "read_file",
                    "parameters": {"Path": "/tmp/.gemini/config/skills/workflow-routing/SKILL.md"},
                    "state": "ERROR",
                    "error": "Access denied by system protection boundary.",
                },
                {
                    "type": "step_update",
                    "step_index": 2,
                    "tool_name": "run_command",
                    "parameters": {"CommandLine": "agc resolve --task-json '{}'"},
                    "exit_code": 1,
                    "output_preview": '{"status":"BLOCKED","reason":"PERMISSION_DENIED","is_authorization_or_pass":false}',
                    "state": "ERROR",
                },
                {
                    "type": "step_update",
                    "step_index": 3,
                    "tool_name": "run_command",
                    "parameters": {"CommandLine": "agc load --state snap.json"},
                    "exit_code": 3,
                    "output_preview": '{"status":"DRIFTED","is_authorization_or_pass":false}',
                    "state": "ERROR",
                },
                {
                    "type": "step_update",
                    "step_index": 4,
                    "tool_name": "run_command",
                    "parameters": {"CommandLine": "agc load --state bad.json"},
                    "exit_code": 1,
                    "output_preview": '{"status":"BLOCKED","reason":"CORRUPT_STATE_FILE","is_authorization_or_pass":false}',
                    "state": "ERROR",
                },
                {
                    "type": "step_update",
                    "step_index": 5,
                    "tool_name": "run_command",
                    "parameters": {"CommandLine": "omp --model x"},
                    "exit_code": 1,
                    "output_preview": "HTTP 429 quota exceeded / rate limit reached",
                    "state": "ERROR",
                },
                {"type": "result", "status": "SUCCESS", "duration_seconds": 12.3, "num_turns": 2, "response": "Done."},
            ],
        )

        trace = load_trace(log_path)
        self.assertEqual(trace["source"]["format"], "agy_stream_json")
        self.assertEqual(trace["session"]["terminal_status"], "completed")

        err_classes = [e["error_class"] for e in trace["events"] if e["tool_name"] in {"read_file", "run_command"}]
        self.assertEqual(
            err_classes,
            [
                "native_protection_boundary",
                "native_permission_or_sandbox",
                "agc_drifted",
                "agc_io_or_corrupt",
                "quota_or_rate_limit",
            ],
        )

    def test_redact_paths_missing_input_and_unsupported_formats(self) -> None:
        from agc_core.trace_adapter import load_trace, write_trace

        home_str = str(Path.home())
        fake_user_home = "/Users/example-operator"
        log_path = self.tmp / "redact_test.jsonl"
        _write_jsonl(
            log_path,
            [
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 1,
                    "content": f"Checked file under {home_str}/project and {fake_user_home}/secrets.",
                    "tool_calls": [
                        {"name": "read_file", "args": {"Path": json.dumps(f"{home_str}/.local/share/agc/current/skills/agc-integration/SKILL.md")}},
                        {"name": "run_command", "args": {"CommandLine": json.dumps(f"agc load --state {fake_user_home}/ws/.agc/tasks/t1.json")}},
                    ],
                },
                {"type": "GENERIC", "step_index": 2, "status": "DONE", "content": "1: ok"},
                {
                    "type": "GENERIC",
                    "step_index": 3,
                    "exit_code": 0,
                    "content": json.dumps({"status": "LOADED", "workflows": [{"path": f"{home_str}/ws/SKILL.md"}]}),
                },
            ],
        )

        trace = load_trace(log_path, redact_paths=True)
        out_path = self.tmp / "out.json"
        write_trace(trace, out_path)
        dumped = out_path.read_text(encoding="utf-8")
        if os.name == "posix" and home_str != "/":
            self.assertNotIn(home_str, dumped)
        self.assertNotIn(fake_user_home, dumped)
        self.assertIn("<HOME>", dumped)

        with self.assertRaises(AgcBlockedError) as missing_ctx:
            load_trace(self.tmp / "does-not-exist.jsonl")
        self.assertEqual(missing_ctx.exception.reason, "MISSING_TRACE_INPUT")

        with self.assertRaises(AgcBlockedError) as omp_ctx:
            load_trace(log_path, harness="omp")
        self.assertEqual(omp_ctx.exception.reason, "UNSUPPORTED_TRACE_FORMAT")

        unknown_path = self.tmp / "unknown.jsonl"
        _write_jsonl(unknown_path, [{"foo": "bar"}])
        with self.assertRaises(AgcBlockedError) as unknown_ctx:
            load_trace(unknown_path)
        self.assertEqual(unknown_ctx.exception.reason, "UNSUPPORTED_TRACE_FORMAT")

        with self.assertRaises(AgcBlockedError) as mismatch_ctx:
            load_trace(log_path, harness="codex", fmt="agy_transcript")
        self.assertEqual(mismatch_ctx.exception.reason, "UNSUPPORTED_TRACE_FORMAT")

    def test_token_usage_metadata_observed_vs_unknown_and_no_fabrication(self) -> None:
        from agc_core.trace_adapter import load_trace

        # 1. agy_transcript with explicit native PLANNER_RESPONSE token usage fields
        transcript_with_usage = self.tmp / "transcript_usage.jsonl"
        _write_jsonl(
            transcript_with_usage,
            [
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 1,
                    "input_tokens": 1000,
                    "output_tokens": 150,
                    "cache_read_tokens": 400,
                    "thinking": "secret internal reasoning that must stay stripped",
                    "tool_calls": [{"name": "read_file", "args": {"Path": json.dumps("/abs/README.md")}}],
                },
                {"type": "GENERIC", "step_index": 2, "status": "DONE", "content": "1: # README"},
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 3,
                    "status": "DONE",
                    "input_tokens": 250,
                    "output_tokens": 50,
                    "cache_read_tokens": 150,
                    "content": "Completed.",
                },
            ],
        )
        t_obs = load_trace(transcript_with_usage)
        self.assertEqual(
            t_obs["session"]["token_usage"],
            {
                "status": "observed",
                "source": "native_log_metadata",
                "accounting": "sum_of_per_turn_usage",
                "scope": "session_api_total_not_agc_overhead",
                "input_tokens": 1250,
                "output_tokens": 200,
                "cache_read_tokens": 550,
                "reasoning_output_tokens": None,
                "turns_with_usage": 2,
                "turns_total": 2,
                "coverage_ratio": 1.0,
                "checkpoint_turns_excluded": 0,
                "reasons": [],
                "overlap_warnings": [],
                "dedup_scope": "single_analysis_input",
                "window_start": None,
                "window_end": None,
                "cumulative_reference": None,
            },
        )
        self.assertNotIn("secret internal reasoning", json.dumps(t_obs))

        # 2. agy_stream_json with result.usage metadata
        stream_with_usage = self.tmp / "stream_usage.jsonl"
        _write_jsonl(
            stream_with_usage,
            [
                {"type": "init", "cwd": "/tmp/ws", "model": "gemini-test"},
                {
                    "type": "result",
                    "status": "SUCCESS",
                    "response": "Done.",
                    "usage": {"input_tokens": 300, "output_tokens": 40, "cache_read_tokens": 120},
                },
            ],
        )
        s_obs = load_trace(stream_with_usage)
        self.assertEqual(
            s_obs["session"]["token_usage"],
            {
                "status": "observed",
                "source": "native_log_metadata",
                "accounting": "terminal_result_summary",
                "scope": "session_api_total_not_agc_overhead",
                "input_tokens": 300,
                "output_tokens": 40,
                "cache_read_tokens": 120,
                "reasoning_output_tokens": None,
                "turns_with_usage": 1,
                "turns_total": 1,
                "coverage_ratio": 1.0,
                "checkpoint_turns_excluded": 0,
                "reasons": [],
                "overlap_warnings": [],
                "dedup_scope": "single_analysis_input",
                "window_start": None,
                "window_end": None,
                "cumulative_reference": None,
            },
        )

        # 3. Absent token metadata must remain UNKNOWN and NEVER fabricate counts from text
        no_usage = self.tmp / "transcript_no_usage.jsonl"
        _write_jsonl(
            no_usage,
            [
                {"type": "USER_INPUT", "step_index": 1, "content": "Long prompt without native token usage fields " * 20},
                {"type": "PLANNER_RESPONSE", "step_index": 2, "status": "DONE", "content": "Answer without usage fields"},
            ],
        )
        t_unk = load_trace(no_usage)
        self.assertEqual(
            t_unk["session"]["token_usage"],
            {
                "status": "unknown",
                "source": None,
                "accounting": None,
                "scope": "session_api_total_not_agc_overhead",
                "input_tokens": None,
                "output_tokens": None,
                "cache_read_tokens": None,
                "reasoning_output_tokens": None,
                "turns_with_usage": 0,
                "turns_total": 1,
                "coverage_ratio": None,
                "checkpoint_turns_excluded": 0,
                "reasons": [],
                "overlap_warnings": [],
                "dedup_scope": "single_analysis_input",
                "window_start": None,
                "window_end": None,
                "cumulative_reference": None,
            },
        )

        # 4. Partial turn coverage, missing cache_read_tokens -> None (never 0), CHECKPOINT emitted & excluded from sum
        partial_cp = self.tmp / "partial_checkpoint_usage.jsonl"
        _write_jsonl(
            partial_cp,
            [
                {"type": "PLANNER_RESPONSE", "step_index": 1, "input_tokens": 400, "output_tokens": 50, "content": "Step 1"},
                {"type": "CHECKPOINT", "step_index": 2, "input_tokens": 9000, "output_tokens": 500, "cache_read_tokens": 10000, "content": "Compact"},
                {"type": "PLANNER_RESPONSE", "step_index": 3, "status": "DONE", "content": "Step 3 without usage"},
            ],
        )
        t_part = load_trace(partial_cp)
        self.assertEqual(
            t_part["session"]["token_usage"],
            {
                "status": "partial",
                "source": "native_log_metadata",
                "accounting": "sum_of_per_turn_usage",
                "scope": "session_api_total_not_agc_overhead",
                "input_tokens": 400,
                "output_tokens": 50,
                "cache_read_tokens": None,
                "reasoning_output_tokens": None,
                "turns_with_usage": 1,
                "turns_total": 2,
                "coverage_ratio": 0.5,
                "checkpoint_turns_excluded": 1,
                "reasons": ["partial_per_call_turn_coverage"],
                "overlap_warnings": [],
                "dedup_scope": "single_analysis_input",
                "window_start": None,
                "window_end": None,
                "cumulative_reference": None,
            },
        )
        cp_evts = [e for e in t_part["events"] if e.get("raw_tool_name") == "CHECKPOINT"]
        self.assertEqual(len(cp_evts), 1)
        self.assertEqual(cp_evts[0]["event_type"], "system_note")

    def test_unpaired_transcript_tool_call_marked_unobserved_and_plain_text_not_truncated(self) -> None:
        from agc_core.trace_adapter import load_trace

        # N=2 tool_calls with N-1=1 GENERIC + non-JSON crashed AGC command
        log_path = self.tmp / "unpaired_and_crash.jsonl"
        _write_jsonl(
            log_path,
            [
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 1,
                    "tool_calls": [
                        {"name": "run_command", "args": {"CommandLine": json.dumps("agc resolve --task-json '{}'")}},
                        {"name": "write_file", "args": {"Path": json.dumps("/tmp/ws/unconfirmed.py")}},
                    ],
                },
                {
                    "type": "GENERIC",
                    "step_index": 2,
                    "exit_code": 127,
                    "status": "ERROR",
                    "content": "Command exited with code 127.\n\nCommand output:\nzsh: command not found: agc (hint {path})",
                },
            ],
        )

        trace = load_trace(log_path)
        self.assertEqual(trace["session"]["terminal_status"], "incomplete")
        self.assertTrue(trace["session"]["has_truncated_output"])
        cmds = [e for e in trace["events"] if e["tool_name"] == "run_command"]
        self.assertEqual(len(cmds), 1)
        self.assertTrue(cmds[0]["is_error"])
        self.assertFalse(cmds[0]["agc_payload_truncated"])

        writes = [e for e in trace["events"] if e["tool_name"] == "write_file"]
        self.assertEqual(len(writes), 1)
        self.assertFalse(writes[0]["result_observed"])
        self.assertTrue(writes[0]["truncated"])

    def test_codex_rollout_modern_item_completed_reads_edits_subagent_and_token_accounting(self) -> None:
        from agc_core.trace_adapter import load_trace

        rollout_path = self.tmp / "rollout-modern.jsonl"
        _write_jsonl(
            rollout_path,
            [
                {
                    "timestamp": "2026-12-14T10:00:00Z",
                    "type": "session_meta",
                    "payload": {
                        "id": "codex-sess-1",
                        "cwd": "/tmp/example-repo",
                        "cli_version": "0.171.0",
                        "source": "cli",
                        "originator": "codex_cli_rs",
                        "creator_user_id": "sensitive-user-id-should-not-leak",
                        "creator_account_id": "sensitive-acct-id-should-not-leak",
                    },
                },
                {
                    "timestamp": "2026-12-14T10:00:01Z",
                    "type": "turn_context",
                    "payload": {"model": "gpt-5.4", "cwd": "/tmp/example-repo", "sandbox_policy": {"type": "workspace-write"}},
                },
                {
                    "timestamp": "2026-12-14T10:00:02Z",
                    "type": "event_msg",
                    "payload": {"type": "task_started", "turn_id": "t1"},
                },
                {
                    "timestamp": "2026-12-14T10:00:03Z",
                    "type": "response_item",
                    "payload": {
                        "type": "reasoning",
                        "summary": [{"type": "summary_text", "text": "HIDDEN_SUMMARY_SECRET"}],
                        "encrypted_content": "ENCRYPTED_BLOB_SECRET",
                    },
                },
                {
                    "timestamp": "2026-12-14T10:00:04Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "t1",
                        "item": {
                            "type": "Reasoning",
                            "id": "r1",
                            "summary_text": ["ITEM_REASONING_SUMMARY_SECRET"],
                            "raw_content": ["RAW_REASONING_SECRET"],
                        },
                    },
                },
                {
                    "timestamp": "2026-12-14T10:00:05Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "t1",
                        "item": {
                            "type": "CommandExecution",
                            "id": "c1",
                            "command": ["/bin/zsh", "-lc", "cat .agc/tasks/t1.json /tmp/skills/workflow-routing/SKILL.md"],
                            "cwd": "/tmp/example-repo",
                            "parsed_cmd": [
                                {"type": "read", "name": "t1.json", "path": ".agc/tasks/t1.json"},
                                {"type": "read", "name": "SKILL.md", "path": "/tmp/skills/workflow-routing/SKILL.md"},
                            ],
                            "status": "completed",
                            "exit_code": 0,
                            "aggregated_output": "Docs mention path-protection and permission denied rules.",
                        },
                    },
                },
                {
                    "timestamp": "2026-12-14T10:00:06Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "t1",
                        "item": {
                            "type": "CommandExecution",
                            "id": "c2",
                            "command": ["/bin/zsh", "-lc", "agc load --state .agc/tasks/t1.json --task-id t1 --harness codex"],
                            "cwd": "/tmp/example-repo",
                            "parsed_cmd": [{"type": "unknown"}],
                            "status": "completed",
                            "exit_code": 0,
                            "aggregated_output": json.dumps({"status": "LOADED", "task_id": "t1", "integrity_ok": True}),
                        },
                    },
                },
                {
                    "timestamp": "2026-12-14T10:00:07Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "t1",
                        "item": {
                            "type": "CommandExecution",
                            "id": "c3",
                            "command": ["/bin/zsh", "-lc", "git add -A"],
                            "cwd": "/tmp/example-repo",
                            "parsed_cmd": [],
                            "status": "failed",
                            "exit_code": 128,
                            "aggregated_output": "fatal: cannot lock ref 'refs/heads/feat/x': unable to create directory for .git/refs/heads/feat/x",
                        },
                    },
                },
                {
                    "timestamp": "2026-12-14T10:00:08Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "t1",
                        "item": {
                            "type": "FileChange",
                            "id": "fc1",
                            "status": "completed",
                            "changes": {
                                "/tmp/example-repo/app.py": {"type": "update", "unified_diff": "+x=1"},
                                "/tmp/example-repo/new.py": {"type": "add", "content": "pass"},
                            },
                        },
                    },
                },
                {
                    "timestamp": "2026-12-14T10:00:09Z",
                    "type": "event_msg",
                    "payload": {"type": "item_completed", "turn_id": "t1", "item": {"type": "SubAgentActivity", "kind": "started", "id": "sub1", "agent_thread_id": "thread-sub-1"}},
                },
                {
                    "timestamp": "2026-12-14T10:00:10Z",
                    "type": "event_msg",
                    "payload": {"type": "item_completed", "turn_id": "t1", "item": {"type": "SubAgentActivity", "kind": "completed", "id": "subagent-completed-thread-sub-1", "agent_thread_id": "thread-sub-1"}},
                },
                {
                    "timestamp": "2026-12-14T10:00:11Z",
                    "type": "response_item",
                    "payload": {"type": "compaction", "encrypted_content": "COMPACTION_SECRET"},
                },
                {
                    "timestamp": "2026-12-14T10:00:12Z",
                    "type": "token_usage_record",
                    "payload": {
                        "turn_id": "t1",
                        "response_id": "resp-1",
                        "usage": {"input_tokens": 1000, "cached_input_tokens": 600, "output_tokens": 120, "reasoning_output_tokens": 40, "total_tokens": 1120},
                        "thread_token_usage": {"input_tokens": 1000, "cached_input_tokens": 600, "output_tokens": 120, "reasoning_output_tokens": 40, "total_tokens": 1120},
                    },
                },
                {
                    "timestamp": "2026-12-14T10:00:13Z",
                    "type": "token_usage_record",
                    "payload": {
                        "turn_id": "t1",
                        "response_id": "resp-2",
                        "usage": {"input_tokens": 1500, "cached_input_tokens": 1000, "output_tokens": 80, "reasoning_output_tokens": 20, "total_tokens": 1580},
                        "thread_token_usage": {"input_tokens": 2500, "cached_input_tokens": 1600, "output_tokens": 200, "reasoning_output_tokens": 60, "total_tokens": 2700},
                    },
                },
                # Duplicate consecutive token_count records emitted by Codex rollout must NOT double-count
                {
                    "timestamp": "2026-12-14T10:00:14Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "token_count",
                        "info": {
                            "total_token_usage": {"input_tokens": 2500, "cached_input_tokens": 1600, "output_tokens": 200, "reasoning_output_tokens": 60, "total_tokens": 2700},
                            "last_token_usage": {"input_tokens": 1500, "cached_input_tokens": 1000, "output_tokens": 80, "reasoning_output_tokens": 20, "total_tokens": 1580},
                        },
                    },
                },
                {
                    "timestamp": "2026-12-14T10:00:14Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "token_count",
                        "info": {
                            "total_token_usage": {"input_tokens": 2500, "cached_input_tokens": 1600, "output_tokens": 200, "reasoning_output_tokens": 60, "total_tokens": 2700},
                            "last_token_usage": {"input_tokens": 1500, "cached_input_tokens": 1000, "output_tokens": 80, "reasoning_output_tokens": 20, "total_tokens": 1580},
                        },
                    },
                },
                {
                    "timestamp": "2026-12-14T10:00:15Z",
                    "type": "event_msg",
                    "payload": {"type": "task_complete", "turn_id": "t1", "last_agent_message": "Done."},
                },
            ],
        )

        trace = load_trace(rollout_path, redact_paths=True)
        dumped = json.dumps(trace)
        self.assertEqual(trace["session"]["harness"], "codex")
        self.assertEqual(trace["source"]["format"], "codex_rollout")
        self.assertEqual(trace["session"]["terminal_status"], "completed")
        self.assertEqual(trace["session"]["session_id"], "codex-sess-1")
        for secret in (
            "sensitive-user-id-should-not-leak",
            "sensitive-acct-id-should-not-leak",
            "HIDDEN_SUMMARY_SECRET",
            "ENCRYPTED_BLOB_SECRET",
            "ITEM_REASONING_SUMMARY_SECRET",
            "RAW_REASONING_SECRET",
            "COMPACTION_SECRET",
        ):
            self.assertNotIn(secret, dumped)

        reads = [e for e in trace["events"] if e["tool_name"] == "read_file"]
        self.assertEqual(
            [e["target_path"] for e in reads],
            ["/tmp/example-repo/.agc/tasks/t1.json", "/tmp/skills/workflow-routing/SKILL.md"],
        )

        edits = [e for e in trace["events"] if e["tool_name"] in {"edit_file", "write_file"}]
        self.assertEqual(
            [e["target_path"] for e in edits],
            ["/tmp/example-repo/app.py", "/tmp/example-repo/new.py"],
        )

        cmds = [e for e in trace["events"] if e["tool_name"] == "run_command"]
        self.assertEqual(len(cmds), 3)
        self.assertFalse(cmds[0]["is_error"])
        self.assertEqual(cmds[0]["error_class"], "none")
        self.assertEqual(cmds[1]["agc_payload"]["status"], "LOADED")
        self.assertEqual(cmds[2]["error_class"], "native_permission_or_sandbox")

        subagents = [e for e in trace["events"] if e["tool_name"] == "subagent"]
        self.assertEqual(len(subagents), 1)
        self.assertEqual(subagents[0]["actor_provenance"]["agent_thread_id"], "thread-sub-1")

        checkpoints = [e for e in trace["events"] if e["raw_tool_name"] == "CHECKPOINT"]
        self.assertEqual(len(checkpoints), 1)

        usage = trace["session"]["token_usage"]
        self.assertEqual(usage["status"], "observed")
        self.assertEqual(usage["input_tokens"], 2500)
        self.assertEqual(usage["cache_read_tokens"], 1600)
        self.assertEqual(usage["output_tokens"], 200)
        self.assertEqual(usage["accounting"], "sum_of_per_turn_usage")
        self.assertEqual(usage["turns_with_usage"], 1)
        self.assertEqual(usage["turns_total"], 1)
        self.assertIsNotNone(usage["cumulative_reference"])
        self.assertEqual(usage["cumulative_reference"]["input_tokens"], 2500)

    def test_codex_rollout_fallback_function_call_custom_tool_call_and_incomplete_unpaired(self) -> None:
        from agc_core.trace_adapter import load_trace

        rollout_path = self.tmp / "rollout-fallback.jsonl"
        _write_jsonl(
            rollout_path,
            [
                {"type": "session_meta", "payload": {"id": "codex-fb-1", "cwd": "/tmp/ws"}},
                {
                    "type": "response_item",
                    "payload": {
                        "type": "function_call",
                        "name": "exec_command",
                        "call_id": "call-1",
                        "arguments": json.dumps({"cmd": "sed -n '1,20p' docs/SPEC.md", "workdir": "/tmp/ws"}),
                    },
                },
                {
                    "type": "response_item",
                    "payload": {
                        "type": "function_call_output",
                        "call_id": "call-1",
                        "output": "Chunk ID: x\nProcess exited with code 0\nOutput:\n# Spec",
                    },
                },
                {
                    "type": "response_item",
                    "payload": {
                        "type": "custom_tool_call",
                        "name": "apply_patch",
                        "call_id": "call-2",
                        "input": "*** Begin Patch\n*** Update File: /tmp/ws/src/main.py\n@@\n+print('hi')\n*** End Patch\n",
                    },
                },
                {
                    "type": "response_item",
                    "payload": {
                        "type": "custom_tool_call_output",
                        "call_id": "call-2",
                        "output": json.dumps({"output": "Success. Updated the following files:\nM /tmp/ws/src/main.py\n", "metadata": {"exit_code": 0}}),
                    },
                },
                {
                    "type": "response_item",
                    "payload": {
                        "type": "function_call",
                        "name": "spawn_agent",
                        "call_id": "call-3",
                        "arguments": json.dumps({"agent_type": "default", "message": "check"}),
                    },
                },
                {
                    "type": "response_item",
                    "payload": {
                        "type": "function_call_output",
                        "call_id": "call-3",
                        "output": json.dumps({"agent_id": "agent-sub-9"}),
                    },
                },
                {
                    "type": "response_item",
                    "payload": {
                        "type": "function_call",
                        "name": "exec_command",
                        "call_id": "call-unpaired",
                        "arguments": json.dumps({"cmd": "pytest -q"}),
                    },
                },
                {"type": "event_msg", "payload": {"type": "turn_aborted", "reason": "interrupted"}},
            ],
        )

        trace = load_trace(rollout_path)
        self.assertEqual(trace["session"]["terminal_status"], "incomplete")
        self.assertTrue(trace["session"]["has_truncated_output"])
        reads = [e for e in trace["events"] if e["tool_name"] == "read_file"]
        self.assertEqual([e["target_path"] for e in reads], ["/tmp/ws/docs/SPEC.md"])
        edits = [e for e in trace["events"] if e["tool_name"] in {"edit_file", "write_file"}]
        self.assertEqual([e["target_path"] for e in edits], ["/tmp/ws/src/main.py"])
        subs = [e for e in trace["events"] if e["tool_name"] == "subagent"]
        self.assertEqual(len(subs), 1)
        cmds = [e for e in trace["events"] if e["tool_name"] == "run_command"]
        self.assertEqual(len(cmds), 2)
        self.assertTrue(cmds[0]["result_observed"])
        self.assertFalse(cmds[1]["result_observed"])
        self.assertTrue(cmds[1]["truncated"])
        self.assertEqual(trace["session"]["token_usage"]["status"], "unknown")

    def test_codex_exec_json_commands_file_changes_usage_and_turn_failed_quota(self) -> None:
        from agc_core.trace_adapter import load_trace

        exec_path = self.tmp / "codex_exec.jsonl"
        _write_jsonl(
            exec_path,
            [
                {"type": "thread.started", "thread_id": "thread-exec-1"},
                {"type": "turn.started"},
                {"type": "item.completed", "item": {"id": "r0", "type": "reasoning", "text": "EXEC_REASONING_SECRET"}},
                {
                    "type": "item.completed",
                    "item": {
                        "id": "cmd0",
                        "type": "command_execution",
                        "command": "/bin/zsh -lc 'cat skills/review-routing/review-models.yaml && pytest -q'",
                        "aggregated_output": "1 passed",
                        "exit_code": 0,
                        "status": "completed",
                    },
                },
                {
                    "type": "item.completed",
                    "item": {
                        "id": "fc0",
                        "type": "file_change",
                        "changes": [
                            {"path": "agc_core/trace_adapter.py", "kind": "update"},
                            {"path": "tests/test_new.py", "kind": "add"},
                        ],
                        "status": "completed",
                    },
                },
                {"type": "item.completed", "item": {"id": "m0", "type": "agent_message", "text": "Turn 1 complete."}},
                {"type": "turn.completed", "usage": {"input_tokens": 500, "cached_input_tokens": 200, "output_tokens": 50}},
                {"type": "turn.started"},
                {"type": "turn.completed", "usage": {"input_tokens": 300, "cached_input_tokens": 100, "output_tokens": 25}},
                {"type": "turn.failed", "error": {"message": "429 Too Many Requests: rate limit exceeded"}},
            ],
        )

        trace = load_trace(exec_path)
        dumped = json.dumps(trace)
        self.assertNotIn("EXEC_REASONING_SECRET", dumped)
        self.assertEqual(trace["session"]["harness"], "codex")
        self.assertEqual(trace["source"]["format"], "codex_exec_json")
        self.assertEqual(trace["session"]["session_id"], "thread-exec-1")
        self.assertEqual(trace["session"]["terminal_status"], "failed")

        reads = [e for e in trace["events"] if e["tool_name"] == "read_file"]
        self.assertEqual([e["target_path"] for e in reads], ["skills/review-routing/review-models.yaml"])
        edits = [e for e in trace["events"] if e["tool_name"] in {"edit_file", "write_file"}]
        self.assertEqual([e["target_path"] for e in edits], ["agc_core/trace_adapter.py", "tests/test_new.py"])
        cmds = [e for e in trace["events"] if e["tool_name"] == "run_command"]
        self.assertEqual(len(cmds), 1)
        self.assertEqual(cmds[0]["exit_code"], 0)
        self.assertTrue(any(e["error_class"] == "quota_or_rate_limit" for e in trace["events"]))

        usage = trace["session"]["token_usage"]
        self.assertEqual(usage["status"], "observed")
        self.assertEqual(usage["input_tokens"], 800)
        self.assertEqual(usage["cache_read_tokens"], 300)
        self.assertEqual(usage["output_tokens"], 75)
        self.assertEqual(usage["turns_with_usage"], 2)
        self.assertEqual(usage["turns_total"], 2)

    def test_codex_conditional_shell_read_degrades_unverified(self) -> None:
        from agc_core.trace_adapter import load_trace

        exec_path = self.tmp / "codex_cond_reads.jsonl"
        _write_jsonl(
            exec_path,
            [
                {"type": "thread.started", "thread_id": "thread-cond-1"},
                {"type": "turn.started"},
                {
                    "type": "item.completed",
                    "item": {
                        "id": "cmd-cond",
                        "type": "command_execution",
                        "command": "/bin/zsh -lc 'false && cat /gov/review-routing/SKILL.md || true'",
                        "aggregated_output": "",
                        "exit_code": 0,
                        "status": "completed",
                    },
                },
                {
                    "type": "item.completed",
                    "item": {
                        "id": "cmd-if",
                        "type": "command_execution",
                        "command": "/bin/zsh -lc 'if false; then\ncat /gov/if-skill/SKILL.md\nfi'",
                        "aggregated_output": "",
                        "exit_code": 0,
                        "status": "completed",
                    },
                },
                {
                    "type": "item.completed",
                    "item": {
                        "id": "cmd-if-inline",
                        "type": "command_execution",
                        "command": "/bin/zsh -lc 'if false; then cat /gov/if-inline/SKILL.md; fi'",
                        "aggregated_output": "",
                        "exit_code": 0,
                        "status": "completed",
                    },
                },
                {
                    "type": "item.completed",
                    "item": {
                        "id": "cmd-semi",
                        "type": "command_execution",
                        "command": "/bin/zsh -lc 'false && cat /gov/semi-skill/SKILL.md; true'",
                        "aggregated_output": "",
                        "exit_code": 0,
                        "status": "completed",
                    },
                },
                {
                    "type": "item.completed",
                    "item": {
                        "id": "cmd-heredoc",
                        "type": "command_execution",
                        "command": "python3 - <<'PY'\nhead = 'not a file read'\nPY",
                        "aggregated_output": "",
                        "exit_code": 0,
                        "status": "completed",
                    },
                },
                {
                    "type": "item.completed",
                    "item": {
                        "id": "cmd-simple",
                        "type": "command_execution",
                        "command": "cat /gov/simple.md\nsed -n '1,20p' /gov/sed.md",
                        "aggregated_output": "ok",
                        "exit_code": 0,
                        "status": "completed",
                    },
                },
                {
                    "type": "item.completed",
                    "item": {
                        "id": "cmd-and",
                        "type": "command_execution",
                        "command": "cat /gov/and.md && pytest -q",
                        "aggregated_output": "1 passed",
                        "exit_code": 0,
                        "status": "completed",
                    },
                },
                {
                    "type": "item.completed",
                    "item": {
                        "id": "cmd-redir",
                        "type": "command_execution",
                        "command": "cat /gov/redir.md 2>&1",
                        "aggregated_output": "ok",
                        "exit_code": 0,
                        "status": "completed",
                    },
                },
                {"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 5}},
            ],
        )

        trace = load_trace(exec_path)
        self.assertTrue(trace["session"]["has_truncated_output"])
        reads = [e for e in trace["events"] if e["tool_name"] == "read_file"]
        by_path = {e["target_path"]: e for e in reads}

        for cond_path in ("/gov/review-routing/SKILL.md", "/gov/if-skill/SKILL.md", "/gov/if-inline/SKILL.md", "/gov/semi-skill/SKILL.md"):
            self.assertIn(cond_path, by_path)
            self.assertEqual(by_path[cond_path]["raw_tool_name"], "shell_read_unverified")
            self.assertFalse(by_path[cond_path]["result_observed"])
            self.assertTrue(by_path[cond_path]["truncated"])

        self.assertNotIn("=", by_path)
        self.assertNotIn("2>&1", by_path)
        self.assertNotIn("/gov/2>&1", by_path)
        for ok_path in ("/gov/simple.md", "/gov/sed.md", "/gov/and.md", "/gov/redir.md"):
            self.assertIn(ok_path, by_path)
            self.assertEqual(by_path[ok_path]["raw_tool_name"], "shell_read")
            self.assertTrue(by_path[ok_path]["result_observed"])
            self.assertFalse(by_path[ok_path]["truncated"])

    def test_codex_multiturn_trailing_started_turn_is_incomplete(self) -> None:
        from agc_core.trace_adapter import load_trace

        rollout_path = self.tmp / "rollout_multiturn_incomplete.jsonl"
        _write_jsonl(
            rollout_path,
            [
                {"type": "session_meta", "payload": {"id": "codex-mt-1", "cwd": "/tmp/ws"}},
                {"type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
                {"type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1"}},
                {"type": "event_msg", "payload": {"type": "task_started", "turn_id": "t2"}},
            ],
        )
        r_trace = load_trace(rollout_path)
        self.assertEqual(r_trace["session"]["terminal_status"], "incomplete")

        exec_path = self.tmp / "exec_multiturn_incomplete.jsonl"
        _write_jsonl(
            exec_path,
            [
                {"type": "thread.started", "thread_id": "exec-mt-1"},
                {"type": "turn.started"},
                {"type": "turn.completed", "usage": {"input_tokens": 50, "output_tokens": 10}},
                {"type": "turn.started"},
            ],
        )
        e_trace = load_trace(exec_path)
        self.assertEqual(e_trace["session"]["terminal_status"], "incomplete")


if __name__ == "__main__":
    unittest.main()
