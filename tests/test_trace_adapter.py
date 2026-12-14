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

    def test_redact_paths_missing_input_and_codex_deferred(self) -> None:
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

        codex_path = self.tmp / "rollout.jsonl"
        _write_jsonl(codex_path, [{"type": "session_meta", "payload": {"id": "c1"}}])
        with self.assertRaises(AgcBlockedError) as codex_ctx:
            load_trace(codex_path)
        self.assertEqual(codex_ctx.exception.reason, "UNSUPPORTED_TRACE_FORMAT")
        self.assertIn("WP-E2-2", str(codex_ctx.exception.extra.get("detail", "")))

        with self.assertRaises(AgcBlockedError) as explicit_codex_ctx:
            load_trace(log_path, fmt="codex_rollout")
        self.assertEqual(explicit_codex_ctx.exception.reason, "UNSUPPORTED_TRACE_FORMAT")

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
                    "cache_read_tokens": 900,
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
                "cache_read_tokens": 1300,
                "turns_with_usage": 2,
                "turns_total": 2,
                "coverage_ratio": 1.0,
                "checkpoint_turns_excluded": 0,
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
                "turns_with_usage": 1,
                "turns_total": 1,
                "coverage_ratio": 1.0,
                "checkpoint_turns_excluded": 0,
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
                "turns_with_usage": 0,
                "turns_total": 1,
                "coverage_ratio": None,
                "checkpoint_turns_excluded": 0,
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
                "status": "observed",
                "source": "native_log_metadata",
                "accounting": "sum_of_per_turn_usage",
                "scope": "session_api_total_not_agc_overhead",
                "input_tokens": 400,
                "output_tokens": 50,
                "cache_read_tokens": None,
                "turns_with_usage": 1,
                "turns_total": 2,
                "coverage_ratio": 0.5,
                "checkpoint_turns_excluded": 1,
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


if __name__ == "__main__":
    unittest.main()
