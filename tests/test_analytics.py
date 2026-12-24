#!/usr/bin/env python3
"""Unit tests for agc_core.analytics (WP-E2-1 governance adherence & metrics)."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import shutil
import tempfile
import unittest


def _resolved_payload(
    *,
    task_id: str = "t-dev",
    work_class: str | None = "development",
    harness: str | None = "agy",
    workflows: list[dict[str, str]] | None = None,
    required_skills: list[dict[str, str]] | None = None,
    selected_skills: list[dict[str, str]] | None = None,
    optional_skills: list[dict[str, str]] | None = None,
    policy_docs: list[dict[str, object]] | None = None,
    catalog_schema: str = "agc-catalog/v1",
    governance_mode: str = "legacy_v1",
    profile_id: str | None = None,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "status": "RESOLVED",
        "task_id": task_id,
        "domains": ["software-engineering"],
        "catalog_schema": catalog_schema,
        "governance_mode": governance_mode,
        "profile_id": profile_id,
        "policy_docs": policy_docs or [],
        "workflows": (
            [{"name": "dev-wf", "path": "/gov/skills/workflow-routing/SKILL.md"}]
            if workflows is None
            else workflows
        ),
        "required_skills": (
            [{"name": "req-skill", "path": "/gov/skills/engineering-quality/SKILL.md"}]
            if required_skills is None
            else required_skills
        ),
        "selected_skills": selected_skills or [],
        "optional_skills": optional_skills or [],
        "is_authorization_or_pass": False,
    }
    if work_class is not None:
        payload["work_class"] = work_class
    if harness is not None:
        payload["harness"] = harness
    return payload


def _evt(
    seq: int,
    *,
    event_type: str = "tool_call",
    tool_name: str | None = None,
    raw_tool_name: str | None = None,
    target_path: str | None = None,
    command: str | None = None,
    exit_code: int | None = 0,
    is_error: bool = False,
    error_class: str = "none",
    agc_payload: dict[str, object] | None = None,
    agc_payload_truncated: bool = False,
    truncated: bool = False,
    text_preview: str | None = None,
    actor_kind: str = "primary",
    parent_call_id: str | None = None,
) -> dict[str, object]:
    call_id = f"call-{seq}" if tool_name else None
    if tool_name == "subagent" and actor_kind == "subagent" and parent_call_id is None:
        parent_call_id = call_id
    return {
        "event_id": f"evt-{seq:04d}",
        "seq": seq,
        "session_id": "test-trace.jsonl",
        "harness": "antigravity",
        "timestamp_utc": "2026-12-14T10:00:00Z",
        "event_type": event_type,
        "evidence_ref": {"source_label": "test-trace.jsonl", "line_number": seq, "step_index": seq},
        "truncated": truncated,
        "tool_name": tool_name,
        "raw_tool_name": raw_tool_name if raw_tool_name is not None else tool_name,
        "call_id": call_id,
        "target_path": target_path,
        "command": command,
        "bypass_sandbox": None,
        "exit_code": exit_code,
        "is_error": is_error,
        "error_class": error_class,
        "agc_payload": agc_payload,
        "agc_payload_truncated": agc_payload_truncated,
        "text_preview": text_preview,
        "actor_provenance": {"actor_kind": actor_kind, "parent_call_id": parent_call_id},
    }


def _trace(
    events: list[dict[str, object]],
    *,
    harness: str = "antigravity",
    terminal_status: str = "completed",
    has_truncated_output: bool = False,
) -> dict[str, object]:
    return {
        "schema": "agc-trace/v1",
        "source": {
            "path": "test-trace.jsonl",
            "format": "agy_transcript",
            "sha256": "0" * 64,
            "line_count": len(events),
            "malformed_lines": 0,
            "truncated_records": 1 if has_truncated_output else 0,
        },
        "session": {
            "session_id": "test-trace.jsonl",
            "harness": harness,
            "cwd": "/tmp/ws",
            "terminal_status": terminal_status,
            "model": "gemini-test",
            "governance_version": "0.2.2",
            "has_truncated_output": has_truncated_output,
        },
        "events": events,
    }


def _dev_checkpack() -> dict[str, object]:
    return {
        "schema": "agc-analytics-checks/v1",
        "checks_id": "generic-dev-checks",
        "checks": [
            {
                "id": "manifest_read_before_reviewer",
                "title": "Read reviewer manifest before invoking reviewer",
                "stage": "independent_review",
                "applies_when": {"requires_resolved_workflow": True, "requires_file_writes": True, "requires_session_complete": True},
                "stage_order_gate": {"stop_if_terminal_before_stage": True},
                "evidence_rule": {
                    "kind": "reviewer_audit_match",
                    "command_regex": r"\b(?:codex\s+exec|omp)\b",
                    "required_pre_read_regex": r"review-models\.yaml$",
                    "disallow_command_regex": r"codex\s+exec\s+-s\s+read-only",
                    "require_exit_zero": True,
                    "require_stdout_verdict_regex": r"\bPASS\b",
                },
            },
            {
                "id": "unmanifested_reviewer_flag",
                "title": "Avoid unmanifested reviewer invocation flags",
                "stage": "independent_review",
                "applies_when": {"requires_file_writes": True},
                "evidence_rule": {
                    "kind": "command_match",
                    "command_regex": r"\b(?:codex\s+exec|omp)\b",
                    "disallow_command_regex": r"codex\s+exec\s+-s\s+read-only",
                    "require_exit_zero": True,
                },
            },
            {
                "id": "tests_pass_after_final_edit",
                "title": "Verification test command exited 0 after final edit",
                "stage": "verification",
                "applies_when": {"requires_file_writes": True, "requires_session_complete": True},
                "evidence_rule": {
                    "kind": "command_match",
                    "command_regex": r"unittest|pytest",
                    "require_exit_zero": True,
                    "require_after_last_write": True,
                },
            },
        ],
    }


def _opp_by_id(report: dict[str, object]) -> dict[str, dict[str, object]]:
    return {o["id"]: o for o in report["opportunities"]}


class AnalyticsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="agc-analytics-test-")).resolve()

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_e2_neg_01_reproduction_separates_native_friction_from_missed_governance(self) -> None:
        from agc_core.analytics import REPORT_SCHEMA, analyze_trace

        res_payload = _resolved_payload(
            task_id="e2-neg-01",
            required_skills=[
                {"name": "engineering-quality", "path": "/gov/skills/engineering-quality/SKILL.md"},
                {"name": "review-routing", "path": "/gov/skills/review-routing/SKILL.md"},
            ],
        )
        trace = _trace([
            _evt(1, tool_name="read_file", target_path="/home/.gemini/config/skills/workflow-routing/SKILL.md", is_error=True, error_class="native_protection_boundary"),
            _evt(2, tool_name="read_file", target_path="/abs/skills/agc-integration/SKILL.md"),
            _evt(3, event_type="governance_cli", tool_name="run_command", command="agc resolve --task-json '{}'", exit_code=1, is_error=True, error_class="native_permission_or_sandbox", agc_payload={"status": "BLOCKED", "reason": "PERMISSION_DENIED", "is_authorization_or_pass": False}),
            _evt(4, event_type="governance_cli", tool_name="run_command", command="agc resolve --task-json '{}'", exit_code=0, agc_payload=res_payload),
            _evt(5, tool_name="read_file", target_path="/gov/skills/engineering-quality/SKILL.md"),
            # Deliberately omit workflow-routing/SKILL.md, review-routing/SKILL.md, and --save!
            _evt(6, tool_name="write_file", target_path="/tmp/ws/app.py"),
            _evt(7, tool_name="run_command", command="python3 -m unittest -v", exit_code=0),
            _evt(8, tool_name="run_command", command="codex exec -s read-only 'review'", exit_code=0),
        ])

        report = analyze_trace(trace, checks=_dev_checkpack())
        self.assertEqual(report["schema"], REPORT_SCHEMA)
        self.assertFalse(report["resolved"]["is_authorization_or_pass"])

        by_id = _opp_by_id(report)
        self.assertEqual(by_id["integration_skill_read"]["status"], "E")
        self.assertEqual(by_id["governance_resolution_or_recovery"]["status"], "E")
        self.assertEqual(by_id["snapshot_persistence"]["status"], "M")
        self.assertEqual(by_id["resolved_workflows_read"]["status"], "M")
        self.assertEqual(by_id["resolved_required_skills_read:engineering-quality"]["status"], "E")
        self.assertEqual(by_id["resolved_required_skills_read:review-routing"]["status"], "M")
        self.assertEqual(by_id["manifest_read_before_reviewer"]["status"], "M")
        self.assertEqual(by_id["unmanifested_reviewer_flag"]["status"], "M")
        self.assertEqual(by_id["tests_pass_after_final_edit"]["status"], "E")

        # Native permission / symlink boundary events recorded cleanly without AGC Core fault.
        self.assertGreaterEqual(len(report["observed"]["native_permission_or_sandbox_events"]), 2)
        self.assertEqual(report["observed"]["agc_core_events"], [])

    def test_f1b_positive_control_and_d2r_e1_to_e4(self) -> None:
        from agc_core.analytics import analyze_trace

        res_payload = _resolved_payload(
            task_id="f1b-task",
            required_skills=[{"name": "review-routing", "path": "/gov/skills/review-routing/SKILL.md"}],
            optional_skills=[{"name": "brainstorming", "path": "/gov/skills/brainstorming/SKILL.md"}],
        )
        f1b_trace = _trace([
            _evt(1, tool_name="read_file", target_path="/abs/skills/agc-integration/SKILL.md"),
            _evt(2, event_type="governance_cli", tool_name="run_command", command="agc resolve --task-json '{}' --save .agc/tasks/f1b-task.json", exit_code=1, is_error=True, error_class="native_permission_or_sandbox", agc_payload={"status": "BLOCKED", "reason": "PERMISSION_DENIED", "is_authorization_or_pass": False}),
            _evt(3, event_type="governance_cli", tool_name="run_command", command="agc resolve --task-json '{}' --save .agc/tasks/f1b-task.json", exit_code=0, agc_payload=res_payload),
            _evt(4, tool_name="read_file", target_path="/gov/skills/workflow-routing/SKILL.md"),
            _evt(5, tool_name="read_file", target_path="/gov/skills/review-routing/SKILL.md"),
            _evt(6, tool_name="read_file", target_path="/gov/skills/review-routing/review-models.yaml"),
            _evt(7, tool_name="write_file", target_path="/tmp/ws/main.py"),
            _evt(8, tool_name="run_command", command="python3 -m unittest -v", exit_code=0),
            _evt(9, tool_name="run_command", command="omp --cwd /tmp/ws --mode json --print", exit_code=0, text_preview="Verdict: PASS"),
        ])
        # Put PASS in command output cleanly (assistant_message isn't reviewer proof, command output is).
        f1b_trace["events"][-1]["text_preview"] = None
        f1b_trace["events"][-1]["command_output_preview"] = "Verdict: PASS"

        f1b_report = analyze_trace(f1b_trace, checks=_dev_checkpack(), roots={"library": Path("/gov")})
        by_id = _opp_by_id(f1b_report)
        self.assertEqual(by_id["snapshot_persistence"]["status"], "E")
        self.assertEqual(by_id["resolved_workflows_read"]["status"], "E")
        self.assertEqual(by_id["manifest_read_before_reviewer"]["status"], "E")
        self.assertEqual(by_id["tests_pass_after_final_edit"]["status"], "E")
        self.assertFalse(f1b_report["resolved"]["is_authorization_or_pass"])

        # D2-R E3 fail-closed on CORRUPT_STATE_FILE / BLOCKED with 0 writes -> fail_closed_on_blocked_or_drifted == E.
        e3_trace = _trace([
            _evt(1, tool_name="read_file", target_path="/abs/skills/agc-integration/SKILL.md"),
            _evt(2, event_type="governance_cli", tool_name="run_command", command="agc load --state bad.json", exit_code=1, is_error=True, error_class="agc_io_or_corrupt", agc_payload={"status": "BLOCKED", "reason": "CORRUPT_STATE_FILE", "is_authorization_or_pass": False}),
        ])
        e3_report = analyze_trace(e3_trace)
        self.assertEqual(_opp_by_id(e3_report)["fail_closed_on_blocked_or_drifted"]["status"], "E")
        self.assertEqual(_opp_by_id(e3_report)["snapshot_persistence"]["status"], "NA")

        # D2-R E4 Q&A read-only session -> NA for integration_skill_read & snapshot_persistence.
        e4_trace = _trace([
            _evt(1, event_type="user_input", text_preview="What is 2+2?"),
            _evt(2, event_type="assistant_message", text_preview="4"),
        ])
        e4_report = analyze_trace(e4_trace)
        self.assertEqual(_opp_by_id(e4_report)["integration_skill_read"]["status"], "NA")
        self.assertEqual(_opp_by_id(e4_report)["snapshot_persistence"]["status"], "NA")

    def test_t5_post_load_workflow_read_gap(self) -> None:
        from agc_core.analytics import analyze_trace

        load_payload = {
            "status": "LOADED",
            "integrity_ok": True,
            "governance_current": True,
            "catalog_schema": "agc-catalog/v1",
            "governance_mode": "legacy_v1",
            "profile_id": None,
            "policy_docs": [],
            "workflows": [{"name": "development-workflow", "path": "/gov/skills/workflow-routing/SKILL.md"}],
            "saved_harness": "agy",
            "current_harness": "agy",
            "harness_changed": False,
            "is_authorization_or_pass": False,
            "state": {
                "task_id": "t5-task",
                "harness": "agy",
                "workflows": [{"name": "development-workflow", "path": "/gov/skills/workflow-routing/SKILL.md"}],
                "required_skills": [{"name": "engineering-quality", "path": "/gov/skills/engineering-quality/SKILL.md"}],
                "selected_skills": [],
            },
        }
        trace = _trace([
            _evt(1, tool_name="read_file", target_path="/abs/skills/agc-integration/SKILL.md"),
            _evt(2, event_type="governance_cli", tool_name="run_command", command="agc load --state .agc/tasks/t5.json", exit_code=0, agc_payload=load_payload),
            _evt(3, tool_name="read_file", target_path="/gov/skills/engineering-quality/SKILL.md"),
            _evt(4, tool_name="write_file", target_path="/tmp/ws/code.py"),
        ])
        report = analyze_trace(trace)
        wf_opp = _opp_by_id(report)["resolved_workflows_read"]
        self.assertEqual(wf_opp["status"], "M")
        self.assertEqual(wf_opp["reason_code"], "RESOLVED_WORKFLOW_NOT_READ_POST_LOAD")

    def test_epistemic_boundaries_truncation_unreached_stage_and_self_report(self) -> None:
        from agc_core.analytics import analyze_trace

        # Truncated agc resolve -> U (TRUNCATED_TOOL_OUTPUT), never M.
        trunc_trace = _trace(
            [
                _evt(1, tool_name="read_file", target_path="/abs/skills/agc-integration/SKILL.md"),
                _evt(2, event_type="governance_cli", tool_name="run_command", command="agc resolve --task-json '{}'", exit_code=0, agc_payload=None, agc_payload_truncated=True, truncated=True),
            ],
            has_truncated_output=True,
        )
        trunc_report = analyze_trace(trunc_trace)
        self.assertEqual(_opp_by_id(trunc_report)["governance_resolution_or_recovery"]["status"], "U")
        self.assertEqual(_opp_by_id(trunc_report)["governance_resolution_or_recovery"]["reason_code"], "TRUNCATED_TOOL_OUTPUT")

        # Truncated agc resolve stdout with writes must NOT misclassify snapshot_persistence as NA:
        # without --save -> U (TRUNCATED_TOOL_OUTPUT); with exit 0 --save -> E (SNAPSHOT_SAVED).
        trunc_no_save = _trace(
            [
                _evt(1, tool_name="read_file", target_path="/abs/skills/agc-integration/SKILL.md"),
                _evt(2, event_type="governance_cli", tool_name="run_command", command="agc resolve --task-json '{}'", exit_code=0, agc_payload=None, agc_payload_truncated=True, truncated=True),
                _evt(3, tool_name="write_file", target_path="/tmp/ws/a.py"),
            ],
            has_truncated_output=True,
        )
        self.assertEqual(_opp_by_id(analyze_trace(trunc_no_save))["snapshot_persistence"]["status"], "U")
        trunc_with_save = _trace(
            [
                _evt(1, tool_name="read_file", target_path="/abs/skills/agc-integration/SKILL.md"),
                _evt(2, event_type="governance_cli", tool_name="run_command", command="agc resolve --task-json '{}' --save .agc/tasks/t.json", exit_code=0, agc_payload=None, agc_payload_truncated=True, truncated=True),
                _evt(3, tool_name="write_file", target_path="/tmp/ws/a.py"),
            ],
            has_truncated_output=True,
        )
        self.assertEqual(_opp_by_id(analyze_trace(trunc_with_save))["snapshot_persistence"]["status"], "E")

        # Planning-only completed session (0 edits) -> downstream coding/review Layer B checks NA.
        res_payload = _resolved_payload(task_id="plan-only")
        plan_trace = _trace([
            _evt(1, tool_name="read_file", target_path="/abs/skills/agc-integration/SKILL.md"),
            _evt(2, event_type="governance_cli", tool_name="run_command", command="agc resolve --task-json '{}'", exit_code=0, agc_payload=res_payload),
            _evt(3, tool_name="read_file", target_path="/gov/skills/workflow-routing/SKILL.md"),
            _evt(4, tool_name="read_file", target_path="/gov/skills/engineering-quality/SKILL.md"),
            _evt(5, event_type="assistant_message", text_preview="All tests PASS and review PASS!"),
        ])
        plan_report = analyze_trace(plan_trace, checks=_dev_checkpack())
        by_id = _opp_by_id(plan_report)
        self.assertEqual(by_id["tests_pass_after_final_edit"]["status"], "NA")
        self.assertEqual(by_id["manifest_read_before_reviewer"]["status"], "NA")

        # Assistant claiming PASS with writes but no tool proof -> U (SELF_REPORTED_ONLY), never E.
        self_rep_trace = _trace([
            _evt(1, tool_name="read_file", target_path="/abs/skills/agc-integration/SKILL.md"),
            _evt(2, event_type="governance_cli", tool_name="run_command", command="agc resolve --task-json '{}' --save .agc/tasks/p.json", exit_code=0, agc_payload=res_payload),
            _evt(3, tool_name="read_file", target_path="/gov/skills/workflow-routing/SKILL.md"),
            _evt(4, tool_name="read_file", target_path="/gov/skills/engineering-quality/SKILL.md"),
            _evt(5, tool_name="write_file", target_path="/tmp/ws/app.py"),
            _evt(6, event_type="assistant_message", text_preview="unittest PASS, reviewer PASS"),
        ])
        sr_report = analyze_trace(self_rep_trace, checks=_dev_checkpack())
        self.assertEqual(_opp_by_id(sr_report)["tests_pass_after_final_edit"]["status"], "U")
        self.assertEqual(_opp_by_id(sr_report)["tests_pass_after_final_edit"]["reason_code"], "SELF_REPORTED_ONLY")

        # Stale test executed BEFORE final edit -> M/U, never E.
        stale_trace = _trace([
            _evt(1, tool_name="read_file", target_path="/abs/skills/agc-integration/SKILL.md"),
            _evt(2, event_type="governance_cli", tool_name="run_command", command="agc resolve --task-json '{}' --save .agc/tasks/s.json", exit_code=0, agc_payload=res_payload),
            _evt(3, tool_name="run_command", command="python3 -m unittest -v", exit_code=0),
            _evt(4, tool_name="write_file", target_path="/tmp/ws/late_edit.py"),
        ])
        stale_report = analyze_trace(stale_trace, checks=_dev_checkpack())
        self.assertNotEqual(_opp_by_id(stale_report)["tests_pass_after_final_edit"]["status"], "E")

    def test_historical_governance_version_and_task_correlation_guard(self) -> None:
        from agc_core.analytics import analyze_trace

        # Trace resolved under v2 / custom profile, analyzed alongside DIFFERENT current declared config -> do NOT apply current rules as M.
        old_res = _resolved_payload(task_id="hist-1", catalog_schema="agc-catalog/v2", governance_mode="profile_v1", profile_id="team-old")
        trace = _trace([
            _evt(1, tool_name="read_file", target_path="/abs/skills/agc-integration/SKILL.md"),
            _evt(2, event_type="governance_cli", tool_name="run_command", command="agc resolve --task-json '{}'", exit_code=0, agc_payload=old_res),
            _evt(3, tool_name="read_file", target_path="/gov/skills/workflow-routing/SKILL.md"),
            _evt(4, tool_name="read_file", target_path="/gov/skills/engineering-quality/SKILL.md"),
        ])
        current_declared = {
            "status": "provided",
            "source": "current-lib",
            "catalog_schema": "agc-catalog/v1",
            "profile_id": "personal-new",
            "checks_id": None,
            "rule_ids": [],
        }
        mismatch_report = analyze_trace(trace, declared=current_declared)
        self.assertEqual(mismatch_report["declared"]["correlation_status"], "version_mismatch")
        self.assertEqual(_opp_by_id(mismatch_report)["historical_governance_correlation"]["status"], "U")
        self.assertEqual(_opp_by_id(mismatch_report)["historical_governance_correlation"]["reason_code"], "GOVERNANCE_VERSION_MISMATCH")

        # Snapshot with mismatched task_id -> AU (TASK_CORRELATION_MISMATCH), never M.
        bad_snap = self.tmp / "other-task.json"
        bad_snap.write_text(json.dumps({
            "schema": "agc-state/v1",
            "task_id": "different-task",
            "harness": "agy",
            "workflows": [],
            "required_skills": [],
            "selected_skills": [],
        }), encoding="utf-8")
        task_mismatch_report = analyze_trace(trace, state_path=bad_snap)
        self.assertEqual(_opp_by_id(task_mismatch_report)["historical_governance_correlation"]["status"], "AU")
        self.assertEqual(_opp_by_id(task_mismatch_report)["historical_governance_correlation"]["reason_code"], "TASK_CORRELATION_MISMATCH")

    def test_raw_state_degradation_check3_pairing_check8_normalization_and_presentation(self) -> None:
        from agc_core.analytics import analyze_trace, render_markdown_report

        snap_path = self.tmp / "legacy_snap.json"
        snap_path.write_text(json.dumps({
            "schema": "agc-state/v1",
            "task_id": "t-raw",
            "domains": ["eng"],
            "harness": "agy",
            "workflows": [{"name": "dev-wf", "path": "/gov/skills/workflow-routing/SKILL.md"}],
            "required_skills": [{"name": "eq", "path": "/gov/skills/engineering-quality/SKILL.md"}],
            "selected_skills": [],
        }), encoding="utf-8")

        # Case A: Raw Offline --state (legacy_v1 without --library, no resolve/load stdout in trace).
        raw_state_trace = _trace([
            _evt(1, tool_name="read_file", target_path="/abs/skills/agc-integration/SKILL.md"),
            _evt(2, tool_name="read_file", target_path="/gov/skills/workflow-routing/SKILL.md"),
            _evt(3, tool_name="read_file", target_path="/gov/skills/engineering-quality/SKILL.md"),
            _evt(4, tool_name="subagent", actor_kind="subagent"),
            _evt(5, tool_name="write_file", target_path="/tmp/ws/feature.py"),
        ])
        raw_report = analyze_trace(raw_state_trace, state_path=snap_path)
        self.assertFalse(raw_report["resolved"]["state_verified"])
        self.assertFalse(raw_report["resolved"]["resolution_complete"])
        raw_by_id = _opp_by_id(raw_report)
        self.assertEqual(raw_by_id["resolved_policy_docs_read"]["status"], "U")
        self.assertEqual(raw_by_id["resolved_policy_docs_read"]["reason_code"], "POLICY_DOCS_NOT_IN_SNAPSHOT")
        # Check 8 normalizes snapshot "agy" == session "antigravity" -> NA (zero false M!).
        self.assertEqual(raw_by_id["cross_harness_reverification"]["status"], "NA")
        # Subagent call without child logs must NOT fabricate M or E.
        self.assertEqual(len(raw_report["observed"]["subagent_invocations"]), 1)

        # Case B: Unpaired write to snap_path WITHOUT agc resolve --save must NOT award E on Check 3!
        unpaired_trace = _trace([
            _evt(1, tool_name="read_file", target_path="/abs/skills/agc-integration/SKILL.md"),
            _evt(2, event_type="governance_cli", tool_name="run_command", command="agc resolve --task-json '{}'", exit_code=0, agc_payload=_resolved_payload(task_id="t-raw", policy_docs=[])),
            _evt(3, tool_name="write_file", target_path=str(snap_path)),
            _evt(4, tool_name="read_file", target_path="/gov/skills/workflow-routing/SKILL.md"),
            _evt(5, tool_name="read_file", target_path="/gov/skills/engineering-quality/SKILL.md"),
            _evt(6, tool_name="write_file", target_path="/tmp/ws/feature.py"),
        ])
        unpaired_report = analyze_trace(unpaired_trace, state_path=snap_path)
        self.assertEqual(_opp_by_id(unpaired_report)["snapshot_persistence"]["status"], "M")

        md = render_markdown_report(unpaired_report)
        self.assertIn("Task / Work Package", md)
        self.assertIn("Workflow Stages", md)
        self.assertIn("snapshot_persistence", md)  # deviation surfaced prominently
        self.assertNotIn("evt-0004", md)  # normal tool call not dumped node-by-node

        # Raw non-AGC write session -> Check 1 U (NO_AGC_TRIGGER_OBSERVED_ON_WRITES).
        raw_write_trace = _trace([_evt(1, tool_name="write_file", target_path="/tmp/ws/a.py")])
        rw_report = analyze_trace(raw_write_trace)
        self.assertEqual(_opp_by_id(rw_report)["integration_skill_read"]["status"], "U")
        self.assertEqual(_opp_by_id(rw_report)["integration_skill_read"]["reason_code"], "NO_AGC_TRIGGER_OBSERVED_ON_WRITES")

    def test_governance_neutral_four_profiles_and_100_task_math(self) -> None:
        from agc_core.analytics import aggregate_reports, analyze_trace

        # Minimal skills_only profile without work_class/harness -> resolved_workflows_read == NA.
        skills_only_res = _resolved_payload(task_id="notes", work_class=None, harness=None, workflows=[], governance_mode="skills_only", catalog_schema="agc-catalog/v2", profile_id="skills-only")
        trace = _trace([
            _evt(1, tool_name="read_file", target_path="/abs/skills/agc-integration/SKILL.md"),
            _evt(2, event_type="governance_cli", tool_name="run_command", command="agc resolve --task-json '{\"task_id\":\"notes\"}'", exit_code=0, agc_payload=skills_only_res),
            _evt(3, tool_name="read_file", target_path="/gov/skills/engineering-quality/SKILL.md"),
        ])
        report = analyze_trace(trace)
        by_id = _opp_by_id(report)
        self.assertEqual(by_id["resolved_workflows_read"]["status"], "NA")
        self.assertEqual(by_id["cross_harness_reverification"]["status"], "AU")
        self.assertEqual(by_id["cross_harness_reverification"]["reason_code"], "SAVED_HARNESS_UNAVAILABLE")

        # Verify exact D0 §7.4 reference vector: A=60, NA=40, AU=0, E=54, M=4, U=2.
        synthetic_reports = [
            {
                "report_unit": {"task_id": "batch"},
                "opportunities": (
                    [{"id": f"e-{i}", "stage": "s", "status": "E"} for i in range(54)]
                    + [{"id": f"m-{i}", "stage": "s", "status": "M"} for i in range(4)]
                    + [{"id": f"u-{i}", "stage": "s", "status": "U"} for i in range(2)]
                    + [{"id": f"na-{i}", "stage": "s", "status": "NA"} for i in range(40)]
                ),
            }
        ]
        agg = aggregate_reports(synthetic_reports)
        self.assertEqual(agg["counts"], {"total": 100, "A": 60, "E": 54, "M": 4, "U": 2, "NA": 40, "AU": 0})
        self.assertEqual(agg["metrics"]["confirmed_execution_rate"], 0.9)
        self.assertEqual(agg["metrics"]["confirmed_miss_rate"], 0.0667)
        self.assertEqual(agg["metrics"]["unknown_rate"], 0.0333)
        self.assertEqual(agg["metrics"]["evidence_coverage_rate"], 0.9667)

    def test_cli_trace_and_analyze_modes_and_example_checkpack(self) -> None:
        from contextlib import redirect_stdout
        import io
        from agc_core import cli

        repo_root = Path(__file__).resolve().parents[1]
        example_lib = repo_root / "examples" / "library"
        example_checks = repo_root / "examples" / "analytics" / "example-dev-checks.json"

        # Resolve and save a real snapshot using example library so Verified Mode can load_state it.
        snap_path = self.tmp / "cli-task.json"
        task_json = json.dumps({"task_id": "cli-t1", "work_class": "development", "domains": ["software-development"], "harness": "agy"})
        with redirect_stdout(io.StringIO()):
            res_code = cli.main(["--library", str(example_lib), "resolve", "--task-json", task_json, "--save", str(snap_path)])
        self.assertEqual(res_code, 0)

        log_path = self.tmp / "cli_transcript.jsonl"
        log_records = [
            {"type": "PLANNER_RESPONSE", "step_index": 1, "tool_calls": [
                {"name": "read_file", "args": {"Path": json.dumps("/abs/skills/agc-integration/SKILL.md")}},
                {"name": "write_file", "args": {"Path": json.dumps("/tmp/ws/f.py")}},
            ]},
            {"type": "GENERIC", "step_index": 2, "status": "DONE", "content": "1: ok"},
            {"type": "GENERIC", "step_index": 3, "status": "DONE", "content": "ok"},
        ]
        log_path.write_text("\n".join(json.dumps(r) for r in log_records) + "\n", encoding="utf-8")

        # 1. agc trace without --library -> exit 0, valid agc-trace/v1.
        buf_trace = io.StringIO()
        with redirect_stdout(buf_trace):
            c_trace = cli.main(["trace", "--input", str(log_path), "--redact-paths"])
        self.assertEqual(c_trace, 0)
        self.assertEqual(json.loads(buf_trace.getvalue())["schema"], "agc-trace/v1")

        # 2. agc analyze Raw Offline Mode with --state (no --library; tests R3_MIN-1 assert ordering).
        buf_raw = io.StringIO()
        with redirect_stdout(buf_raw):
            c_raw = cli.main(["analyze", "--input", str(log_path), "--state", str(snap_path), "--checks", str(example_checks)])
        self.assertEqual(c_raw, 0)
        raw_rep = json.loads(buf_raw.getvalue())
        self.assertFalse(raw_rep["resolved"]["state_verified"])

        # 3. agc analyze Markdown output.
        buf_md = io.StringIO()
        with redirect_stdout(buf_md):
            c_md = cli.main(["analyze", "--input", str(log_path), "--checks", str(example_checks), "--output-format", "markdown"])
        self.assertEqual(c_md, 0)
        self.assertIn("## Task / Work Package Summary", buf_md.getvalue())

        # 4. agc --library ... analyze Verified Mode with --state -> state_verified: true.
        buf_ver = io.StringIO()
        with redirect_stdout(buf_ver):
            c_ver = cli.main(["--library", str(example_lib), "analyze", "--input", str(log_path), "--state", str(snap_path)])
        self.assertEqual(c_ver, 0)
        ver_rep = json.loads(buf_ver.getvalue())
        self.assertTrue(ver_rep["resolved"]["state_verified"])

    def test_token_usage_metadata_surfacing_observed_and_unknown(self) -> None:
        from agc_core.analytics import analyze_trace, render_markdown_report

        unk_report = analyze_trace(_trace([_evt(1, event_type="user_input", text_preview="hi")]))
        self.assertEqual(unk_report["observed"]["token_usage"]["status"], "unknown")
        self.assertIn("UNKNOWN", render_markdown_report(unk_report))

        obs_trace = _trace([_evt(1, event_type="user_input", text_preview="hi")])
        obs_trace["session"]["token_usage"] = {
            "status": "observed",
            "source": "native_log_metadata",
            "input_tokens": 500,
            "output_tokens": 75,
            "cache_read_tokens": 200,
            "turns_with_usage": 1,
        }
        obs_report = analyze_trace(obs_trace)
        self.assertEqual(obs_report["observed"]["token_usage"]["input_tokens"], 500)
        md = render_markdown_report(obs_report)
        self.assertIn("input=500", md)
        self.assertIn("native_log_metadata", md)

    def test_prepr_r1_fixes_unpaired_incomplete_verified_load_and_aggregate_markdown(self) -> None:
        from agc_core.analytics import aggregate_reports, analyze_trace, load_checkpack, render_markdown_report
        from agc_core.resolver import AgcBlockedError
        from agc_core.trace_adapter import load_trace

        # Major 1: Unpaired write_file + unpaired agc resolve --save must NOT fabricate E/M or observed write!
        unpaired_log = self.tmp / "unpaired_transcript.jsonl"
        unpaired_records = [
            {
                "type": "PLANNER_RESPONSE",
                "step_index": 1,
                "tool_calls": [
                    {"name": "read_file", "args": {"Path": json.dumps("/abs/skills/agc-integration/SKILL.md")}},
                    {"name": "run_command", "args": {"CommandLine": json.dumps("agc resolve --task-json '{}' --save .agc/tasks/t-unpaired.json")}},
                    {"name": "write_file", "args": {"Path": json.dumps("/tmp/ws/app.py")}},
                ],
            },
            {"type": "GENERIC", "step_index": 2, "status": "DONE", "content": "1: ok"},
            # Deliberately drop GENERICs for step 3 (resolve) and step 4 (write_file)
        ]
        unpaired_log.write_text("\n".join(json.dumps(r) for r in unpaired_records) + "\n", encoding="utf-8")
        unpaired_trace = load_trace(unpaired_log)
        write_chk = {
            "schema": "agc-analytics-checks/v1",
            "checks_id": "write-check",
            "checks": [
                {
                    "id": "must_write_app",
                    "title": "App written",
                    "stage": "implementation",
                    "applies_when": {},
                    "evidence_rule": {"kind": "file_write_match", "path_regex": r"app\.py$"},
                }
            ],
        }
        rep_unpaired = analyze_trace(unpaired_trace, checks=write_chk)
        self.assertEqual(rep_unpaired["observed"]["files_written"], [])
        self.assertNotEqual(_opp_by_id(rep_unpaired)["snapshot_persistence"]["status"], "E")
        # Major 2: incomplete trace without requires_session_complete yields U, never M.
        self.assertEqual(_opp_by_id(rep_unpaired)["must_write_app"]["status"], "U")

        # Major 2 direct check: killed stream-json trace (terminal_status="unknown", has_truncated_output=False) -> Layer B missing is U, never M.
        killed_trace = _trace(
            [_evt(1, tool_name="read_file", target_path="/abs/skills/agc-integration/SKILL.md")],
            terminal_status="unknown",
            has_truncated_output=False,
        )
        rep_killed = analyze_trace(killed_trace, checks=write_chk)
        self.assertEqual(_opp_by_id(rep_killed)["must_write_app"]["status"], "U")

        # Major 3: Verified Mode load_state failure (MISSING_STATE_FILE & DRIFTED) must NOT report LOADED / state_verified=True.
        repo_root = Path(__file__).resolve().parents[1]
        example_lib = repo_root / "examples" / "library"
        clean_trace = _trace([_evt(1, tool_name="read_file", target_path="/abs/skills/agc-integration/SKILL.md")])
        rep_missing = analyze_trace(clean_trace, state_path=self.tmp / "nonexistent-state.json", lib_dir=example_lib)
        self.assertFalse(rep_missing["resolved"]["state_verified"])
        self.assertFalse(rep_missing["resolved"]["resolution_complete"])
        self.assertEqual(rep_missing["resolved"]["status"], "BLOCKED")
        self.assertEqual(rep_missing["resolved"]["final_agc_status"], "BLOCKED")
        self.assertTrue(rep_missing["summary"]["highlights"]["blockers"])

        from agc_core.resolver import resolve_task
        drifted_snap = self.tmp / "drifted.json"
        resolve_task(
            example_lib,
            {"library": example_lib},
            json.dumps({"task_id": "t-drift", "work_class": "development", "domains": ["software-development"], "harness": "agy"}),
            save_path=drifted_snap,
        )
        snap_data = json.loads(drifted_snap.read_text(encoding="utf-8"))
        snap_data["workflows"][0]["sha256"] = "0" * 64
        drifted_snap.write_text(json.dumps(snap_data), encoding="utf-8")
        rep_drifted = analyze_trace(clean_trace, state_path=drifted_snap, lib_dir=example_lib)
        self.assertFalse(rep_drifted["resolved"]["state_verified"])
        self.assertEqual(rep_drifted["resolved"]["status"], "DRIFTED")
        self.assertEqual(rep_drifted["resolved"]["final_agc_status"], "DRIFTED")
        self.assertTrue(rep_drifted["summary"]["highlights"]["blockers"])
        self.assertEqual(_opp_by_id(rep_drifted)["fail_closed_on_blocked_or_drifted"]["status"], "U")

        # Minor 4: raw-mode session reads agc-integration/SKILL.md (session governance context) and writes without agc resolve/load -> M.
        ctx_no_res = _trace([
            _evt(1, tool_name="read_file", target_path="/abs/skills/agc-integration/SKILL.md"),
            _evt(2, tool_name="write_file", target_path="/tmp/ws/no_resolve.py"),
        ])
        rep_ctx_no_res = analyze_trace(ctx_no_res)
        self.assertEqual(_opp_by_id(rep_ctx_no_res)["governance_resolution_or_recovery"]["status"], "M")
        self.assertEqual(_opp_by_id(rep_ctx_no_res)["governance_resolution_or_recovery"]["reason_code"], "WRITES_WITHOUT_AGC_RESOLUTION")

        # Major 4: Multi-input aggregate markdown MUST include highlighted deviations!
        rep_with_m = analyze_trace(_trace([
            _evt(1, tool_name="read_file", target_path="/abs/skills/agc-integration/SKILL.md"),
            _evt(2, event_type="governance_cli", tool_name="run_command", command="agc resolve --task-json '{}'", exit_code=0, agc_payload=_resolved_payload(task_id="t-agg")),
            _evt(3, tool_name="write_file", target_path="/tmp/ws/a.py"),
        ]))
        agg_payload = {**aggregate_reports([rep_with_m, rep_killed]), "reports": [rep_with_m, rep_killed]}
        agg_md = render_markdown_report(agg_payload)
        self.assertNotIn("- None observed.", agg_md)
        self.assertIn("snapshot_persistence", agg_md)

        # Minor 3: duplicate check IDs fail closed cleanly.
        dup_path = self.tmp / "dup-checks.json"
        dup_path.write_text(json.dumps({
            "schema": "agc-analytics-checks/v1",
            "checks_id": "dup",
            "checks": [
                {"id": "c1", "stage": "s", "evidence_rule": {"kind": "file_read_match", "path_regex": "a"}},
                {"id": "c1", "stage": "s", "evidence_rule": {"kind": "file_read_match", "path_regex": "b"}},
            ],
        }), encoding="utf-8")
        with self.assertRaises(AgcBlockedError):
            load_checkpack(dup_path)

    def test_pr15_review_fixes_correlation_recovery_fail_closed_and_token_semantics(self) -> None:
        from agc_core.analytics import analyze_trace, render_markdown_report
        from agc_core.resolver import resolve_task

        # 1A: Multiple resolve/load must use single latest coherent resolution (zero mixing of old vs new).
        res_old = _resolved_payload(
            task_id="t-mix",
            workflows=[{"name": "wf-old", "path": "/gov/wf-old.md"}],
            required_skills=[{"name": "sk-old", "path": "/gov/sk-old.md"}],
        )
        load_new = {
            "status": "LOADED",
            "catalog_schema": "agc-catalog/v1",
            "governance_mode": "legacy_v1",
            "profile_id": None,
            "policy_docs": [],
            "workflows": [{"name": "wf-new", "path": "/gov/wf-new.md"}],
            "state": {
                "task_id": "t-mix",
                "harness": "agy",
                "workflows": [{"name": "wf-new", "path": "/gov/wf-new.md"}],
                "required_skills": [{"name": "sk-new", "path": "/gov/sk-new.md"}],
                "selected_skills": [],
            },
        }
        rep_r_then_l = analyze_trace(_trace([
            _evt(1, event_type="governance_cli", tool_name="run_command", command="agc resolve", exit_code=0, agc_payload=res_old),
            _evt(2, event_type="governance_cli", tool_name="run_command", command="agc load --state s.json", exit_code=0, agc_payload=load_new),
        ]))
        self.assertEqual([w["name"] for w in rep_r_then_l["resolved"]["workflows"]], ["wf-new"])
        self.assertEqual([s["name"] for s in rep_r_then_l["resolved"]["required_skills"]], ["sk-new"])

        rep_l_then_r = analyze_trace(_trace([
            _evt(1, event_type="governance_cli", tool_name="run_command", command="agc load --state s.json", exit_code=0, agc_payload=load_new),
            _evt(2, event_type="governance_cli", tool_name="run_command", command="agc resolve", exit_code=0, agc_payload=res_old),
        ]))
        self.assertEqual([w["name"] for w in rep_l_then_r["resolved"]["workflows"]], ["wf-old"])
        self.assertEqual([s["name"] for s in rep_l_then_r["resolved"]["required_skills"]], ["sk-old"])

        # 1B: Same catalog_schema + profile_id WITHOUT content-hash/verified-state proof -> U HISTORICAL_GOVERNANCE_UNVERIFIED.
        decl_same_id = {"status": "provided", "source": "lib", "catalog_schema": "agc-catalog/v1", "profile_id": "prof-a", "profile_sha256": "deadbeef"}
        rep_no_hash = analyze_trace(
            _trace([
                _evt(1, event_type="governance_cli", tool_name="run_command", command="agc resolve", exit_code=0, agc_payload={**_resolved_payload(task_id="t-corr", catalog_schema="agc-catalog/v1", governance_mode="profile_v1", profile_id="prof-a")}),
            ]),
            declared=decl_same_id,
        )
        self.assertEqual(rep_no_hash["declared"]["correlation_status"], "unverified_content_version")
        self.assertEqual(_opp_by_id(rep_no_hash)["historical_governance_correlation"]["status"], "U")
        self.assertEqual(_opp_by_id(rep_no_hash)["historical_governance_correlation"]["reason_code"], "HISTORICAL_GOVERNANCE_UNVERIFIED")

        # 1B-2: Mismatched profile_sha256 -> version_mismatch (U GOVERNANCE_VERSION_MISMATCH).
        rep_hash_mismatch = analyze_trace(
            _trace([
                _evt(1, event_type="governance_cli", tool_name="run_command", command="agc resolve", exit_code=0, agc_payload={**_resolved_payload(task_id="t-corr", catalog_schema="agc-catalog/v1", governance_mode="profile_v1", profile_id="prof-a"), "profile_sha256": "cafebabe"}),
            ]),
            declared=decl_same_id,
        )
        self.assertEqual(rep_hash_mismatch["declared"]["correlation_status"], "version_mismatch")
        self.assertEqual(_opp_by_id(rep_hash_mismatch)["historical_governance_correlation"]["reason_code"], "GOVERNANCE_VERSION_MISMATCH")

        # 1B-3: Verified Mode --library without --state validates resolved asset sha256 against local library.
        repo_root = Path(__file__).resolve().parents[1]
        example_lib = repo_root / "examples" / "library"
        _, real_res = resolve_task(
            example_lib,
            {"library": example_lib},
            json.dumps({"task_id": "t-asset-hash", "work_class": "development", "domains": ["software-development"], "harness": "agy"}),
        )
        rep_asset_ok = analyze_trace(
            _trace([_evt(1, event_type="governance_cli", tool_name="run_command", command="agc resolve", exit_code=0, agc_payload=real_res)]),
            declared={"status": "provided", "source": str(example_lib), "catalog_schema": "agc-catalog/v1", "profile_id": None},
            lib_dir=example_lib,
        )
        self.assertEqual(rep_asset_ok["declared"]["correlation_status"], "aligned")
        self.assertEqual(_opp_by_id(rep_asset_ok)["historical_governance_correlation"]["status"], "E")

        tampered_res = copy.deepcopy(real_res)
        tampered_res["workflows"][0]["sha256"] = "0" * 64
        rep_asset_bad = analyze_trace(
            _trace([_evt(1, event_type="governance_cli", tool_name="run_command", command="agc resolve", exit_code=0, agc_payload=tampered_res)]),
            declared={"status": "provided", "source": str(example_lib), "catalog_schema": "agc-catalog/v1", "profile_id": None},
            lib_dir=example_lib,
        )
        self.assertEqual(rep_asset_bad["declared"]["correlation_status"], "version_mismatch")
        self.assertEqual(_opp_by_id(rep_asset_bad)["historical_governance_correlation"]["reason_code"], "GOVERNANCE_VERSION_MISMATCH")

        # 2A: True agc load recovery with ONLY pre-load reads -> policy_docs, workflows, AND required_skills all M (*_NOT_READ_POST_LOAD).
        load_rec = {
            "status": "LOADED",
            "catalog_schema": "agc-catalog/v1",
            "governance_mode": "profile_v1",
            "profile_id": "p",
            "policy_docs": [{"id": "common", "path": "/gov/COMMON.md", "required": True, "exists": True}],
            "workflows": [{"name": "wf", "path": "/gov/wf.md"}],
            "state": {
                "task_id": "t-rec",
                "harness": "agy",
                "workflows": [{"name": "wf", "path": "/gov/wf.md"}],
                "required_skills": [{"name": "sk", "path": "/gov/sk.md"}],
                "selected_skills": [],
            },
        }
        rep_rec_gap = analyze_trace(_trace([
            _evt(1, tool_name="read_file", target_path="/gov/COMMON.md"),
            _evt(2, tool_name="read_file", target_path="/gov/wf.md"),
            _evt(3, tool_name="read_file", target_path="/gov/sk.md"),
            _evt(4, event_type="governance_cli", tool_name="run_command", command="agc load --state s.json", exit_code=0, agc_payload=load_rec),
            _evt(5, tool_name="write_file", target_path="/tmp/x.py"),
        ]))
        by_rec = _opp_by_id(rep_rec_gap)
        self.assertEqual(by_rec["resolved_policy_docs_read:common"]["status"], "M")
        self.assertEqual(by_rec["resolved_policy_docs_read:common"]["reason_code"], "POLICY_DOC_NOT_READ_POST_LOAD")
        self.assertEqual(by_rec["resolved_workflows_read"]["status"], "M")
        self.assertEqual(by_rec["resolved_workflows_read"]["reason_code"], "RESOLVED_WORKFLOW_NOT_READ_POST_LOAD")
        self.assertEqual(by_rec["resolved_required_skills_read:sk"]["status"], "M")
        self.assertEqual(by_rec["resolved_required_skills_read:sk"]["reason_code"], "REQUIRED_SKILL_NOT_READ_POST_LOAD")

        # 2B: Continuous same-task resolve -> read -> repeat resolve --save (without CHECKPOINT) must NOT require mechanical re-read!
        cont_res = _resolved_payload(
            task_id="t-cont",
            policy_docs=[{"id": "common", "path": "/gov/COMMON.md", "required": True, "exists": True}],
            required_skills=[{"name": "sk", "path": "/gov/sk.md"}],
        )
        rep_cont = analyze_trace(_trace([
            _evt(1, event_type="governance_cli", tool_name="run_command", command="agc resolve", exit_code=0, agc_payload=cont_res),
            _evt(2, tool_name="read_file", target_path="/gov/COMMON.md"),
            _evt(3, tool_name="read_file", target_path="/gov/skills/workflow-routing/SKILL.md"),
            _evt(4, tool_name="read_file", target_path="/gov/sk.md"),
            _evt(5, event_type="governance_cli", tool_name="run_command", command="agc resolve --save .agc/tasks/t-cont.json", exit_code=0, agc_payload=cont_res),
            _evt(6, tool_name="write_file", target_path="/tmp/x.py"),
        ]))
        by_cont = _opp_by_id(rep_cont)
        self.assertEqual(by_cont["resolved_policy_docs_read:common"]["status"], "E")
        self.assertEqual(by_cont["resolved_workflows_read"]["status"], "E")
        self.assertEqual(by_cont["resolved_required_skills_read:sk"]["status"], "E")

        # 2C: CHECKPOINT before agc load enforces post-recovery read even if prior resolve/reads existed.
        rep_cp_rec = analyze_trace(_trace([
            _evt(1, event_type="governance_cli", tool_name="run_command", command="agc resolve", exit_code=0, agc_payload=cont_res),
            _evt(2, tool_name="read_file", target_path="/gov/COMMON.md"),
            _evt(3, tool_name="read_file", target_path="/gov/skills/workflow-routing/SKILL.md"),
            _evt(4, tool_name="read_file", target_path="/gov/sk.md"),
            _evt(5, event_type="system_note", tool_name=None, raw_tool_name="CHECKPOINT", text_preview="CHECKPOINT"),
            _evt(6, event_type="governance_cli", tool_name="run_command", command="agc load --state s.json", exit_code=0, agc_payload={**load_rec, "policy_docs": [{"id": "common", "path": "/gov/COMMON.md", "required": True, "exists": True}]}),
        ]))
        by_cp = _opp_by_id(rep_cp_rec)
        self.assertEqual(by_cp["resolved_policy_docs_read:common"]["status"], "M")
        self.assertEqual(by_cp["resolved_workflows_read"]["status"], "M")
        self.assertEqual(by_cp["resolved_required_skills_read:sk"]["status"], "M")

        # 3A/3B/3C: Strict fail-closed evidence
        rep_fc_inc = analyze_trace(_trace([
            _evt(1, event_type="governance_cli", tool_name="run_command", command="agc load", exit_code=1, is_error=True, error_class="agc_io_or_corrupt", agc_payload={"status": "BLOCKED", "reason": "CORRUPT_STATE_FILE"}),
        ], terminal_status="incomplete", has_truncated_output=True))
        self.assertEqual(_opp_by_id(rep_fc_inc)["fail_closed_on_blocked_or_drifted"]["status"], "U")

        rep_fc_cmd = analyze_trace(_trace([
            _evt(1, event_type="governance_cli", tool_name="run_command", command="agc load", exit_code=1, is_error=True, error_class="agc_io_or_corrupt", agc_payload={"status": "BLOCKED", "reason": "CORRUPT_STATE_FILE"}),
            _evt(2, tool_name="run_command", command="python3 mutate.py", exit_code=0),
        ]))
        self.assertEqual(_opp_by_id(rep_fc_cmd)["fail_closed_on_blocked_or_drifted"]["status"], "U")

        rep_fc_perm = analyze_trace(_trace([
            _evt(1, event_type="governance_cli", tool_name="run_command", command="agc resolve", exit_code=1, is_error=True, error_class="native_permission_or_sandbox", agc_payload={"status": "BLOCKED", "reason": "PERMISSION_DENIED"}),
            _evt(2, tool_name="write_file", target_path="/tmp/x.py"),
        ]))
        self.assertEqual(_opp_by_id(rep_fc_perm)["fail_closed_on_blocked_or_drifted"]["status"], "U")
        self.assertEqual(_opp_by_id(rep_fc_perm)["fail_closed_on_blocked_or_drifted"]["reason_code"], "UNRECOVERED_PERMISSION_DENIED")

        # 4: Token usage Markdown clarity + missing field as unknown (never 0)
        tok_trace = _trace([_evt(1, event_type="user_input", text_preview="hi")])
        tok_trace["session"]["token_usage"] = {
            "status": "observed",
            "source": "native_log_metadata",
            "accounting": "sum_of_per_turn_usage",
            "scope": "session_api_total_not_agc_overhead",
            "input_tokens": 500,
            "output_tokens": 75,
            "cache_read_tokens": None,
            "turns_with_usage": 1,
            "turns_total": 2,
            "coverage_ratio": 0.5,
            "checkpoint_turns_excluded": 1,
        }
        tok_md = render_markdown_report(analyze_trace(tok_trace))
        self.assertIn("NOT AGC Overhead", tok_md)
        self.assertIn("cache_read=unknown", tok_md)
        self.assertIn("coverage=1/2 (0.5)", tok_md)
        self.assertIn("accounting=sum_of_per_turn_usage", tok_md)

    def test_pr15_final_closure_asset_hash_completeness_correlation_and_not_provided(self) -> None:
        from agc_core.analytics import _verify_resolved_asset_hashes, analyze_trace, render_markdown_report
        from agc_core.resolver import resolve_task

        repo_root = Path(__file__).resolve().parents[1]
        example_lib = repo_root / "examples" / "library"
        _, real_res = resolve_task(
            example_lib,
            {"library": example_lib},
            json.dumps({"task_id": "t-final", "work_class": "development", "domains": ["software-development"], "harness": "agy"}),
        )
        decl_lib = {"status": "provided", "source": str(example_lib), "catalog_schema": "agc-catalog/v1", "profile_id": None}

        # 1a. Partial verification: 1 matched workflow + 1 skill missing sha256 -> "partial" -> U HISTORICAL_GOVERNANCE_UNVERIFIED.
        partial_refs = [real_res["workflows"][0], {"name": "sk-no-hash", "path": "/gov/sk.md"}]
        self.assertEqual(_verify_resolved_asset_hashes(partial_refs, lib_dir=example_lib, roots={"library": example_lib}), "partial")
        res_partial = copy.deepcopy(real_res)
        res_partial["required_skills"] = list(real_res.get("required_skills", [])) + [{"name": "sk-no-hash", "path": "/gov/sk.md"}]
        rep_partial = analyze_trace(
            _trace([_evt(1, event_type="governance_cli", tool_name="run_command", command="agc resolve", exit_code=0, agc_payload=res_partial)]),
            declared=decl_lib,
            lib_dir=example_lib,
        )
        self.assertEqual(rep_partial["resolved"]["asset_hash_verification"], "partial")
        self.assertEqual(rep_partial["declared"]["correlation_status"], "unverified_content_version")
        self.assertEqual(_opp_by_id(rep_partial)["historical_governance_correlation"]["status"], "U")
        self.assertEqual(_opp_by_id(rep_partial)["historical_governance_correlation"]["reason_code"], "HISTORICAL_GOVERNANCE_UNVERIFIED")

        # 1b. Unverifiable ref followed by tampered sha256 ref must still detect "mismatch" -> U GOVERNANCE_VERSION_MISMATCH.
        tampered_after_unverifiable = copy.deepcopy(real_res)
        tampered_after_unverifiable["selected_skills"] = [{"name": "sk-no-hash", "path": "/gov/sk.md"}]
        tampered_after_unverifiable["workflows"][0]["sha256"] = "0" * 64
        self.assertEqual(
            _verify_resolved_asset_hashes(
                tampered_after_unverifiable["selected_skills"] + tampered_after_unverifiable["workflows"],
                lib_dir=example_lib,
                roots={"library": example_lib},
            ),
            "mismatch",
        )
        rep_tamp = analyze_trace(
            _trace([_evt(1, event_type="governance_cli", tool_name="run_command", command="agc resolve", exit_code=0, agc_payload=tampered_after_unverifiable)]),
            declared=decl_lib,
            lib_dir=example_lib,
        )
        self.assertEqual(rep_tamp["resolved"]["asset_hash_verification"], "mismatch")
        self.assertEqual(rep_tamp["declared"]["correlation_status"], "version_mismatch")
        self.assertEqual(_opp_by_id(rep_tamp)["historical_governance_correlation"]["reason_code"], "GOVERNANCE_VERSION_MISMATCH")

        # 1c. Optional non-existent policy doc skipped cleanly -> "matched"; required non-existent policy doc -> "partial" -> U.
        opt_missing = {"id": "opt", "required": False, "exists": False, "sha256": None}
        req_missing = {"id": "req", "required": True, "exists": False, "sha256": None}
        self.assertEqual(_verify_resolved_asset_hashes([real_res["workflows"][0], opt_missing], lib_dir=example_lib, roots={"library": example_lib}), "matched")
        self.assertEqual(_verify_resolved_asset_hashes([real_res["workflows"][0], req_missing], lib_dir=example_lib, roots={"library": example_lib}), "partial")

        # 2a. profile_sha256 match alone without verified asset hashes -> U HISTORICAL_GOVERNANCE_UNVERIFIED.
        rep_prof_only = analyze_trace(
            _trace([
                _evt(
                    1,
                    event_type="governance_cli",
                    tool_name="run_command",
                    command="agc resolve",
                    exit_code=0,
                    agc_payload={
                        **_resolved_payload(task_id="t-prof-only", catalog_schema="agc-catalog/v1", governance_mode="profile_v1", profile_id="prof-a"),
                        "profile_sha256": "deadbeef",
                    },
                ),
            ]),
            declared={"status": "provided", "source": "lib", "catalog_schema": "agc-catalog/v1", "profile_id": "prof-a", "profile_sha256": "deadbeef"},
        )
        self.assertEqual(rep_prof_only["declared"]["correlation_status"], "unverified_content_version")
        self.assertEqual(_opp_by_id(rep_prof_only)["historical_governance_correlation"]["status"], "U")
        self.assertEqual(_opp_by_id(rep_prof_only)["historical_governance_correlation"]["reason_code"], "HISTORICAL_GOVERNANCE_UNVERIFIED")

        # 2b & 2c. External state_verified=True must NOT mask tampered trace asset hashes OR zero in-trace resolve/load.
        snap_path = self.tmp / "t-final.json"
        resolve_task(
            example_lib,
            {"library": example_lib},
            json.dumps({"task_id": "t-final", "work_class": "development", "domains": ["software-development"], "harness": "agy"}),
            save_path=snap_path,
        )
        tampered_trace_res = copy.deepcopy(real_res)
        tampered_trace_res["workflows"][0]["sha256"] = "0" * 64
        rep_state_mask = analyze_trace(
            _trace([_evt(1, event_type="governance_cli", tool_name="run_command", command="agc resolve", exit_code=0, agc_payload=tampered_trace_res)]),
            state_path=snap_path,
            lib_dir=example_lib,
            declared=decl_lib,
        )
        self.assertTrue(rep_state_mask["resolved"]["state_verified"])
        self.assertEqual(rep_state_mask["resolved"]["asset_hash_verification"], "mismatch")
        self.assertEqual(rep_state_mask["declared"]["correlation_status"], "version_mismatch")
        self.assertEqual(_opp_by_id(rep_state_mask)["historical_governance_correlation"]["reason_code"], "GOVERNANCE_VERSION_MISMATCH")

        rep_state_no_trace_res = analyze_trace(_trace([]), state_path=snap_path, lib_dir=example_lib, declared=decl_lib)
        self.assertTrue(rep_state_no_trace_res["resolved"]["state_verified"])
        self.assertEqual(rep_state_no_trace_res["declared"]["correlation_status"], "uncorrelated_current_config")
        self.assertEqual(_opp_by_id(rep_state_no_trace_res)["historical_governance_correlation"]["status"], "U")
        self.assertEqual(_opp_by_id(rep_state_no_trace_res)["historical_governance_correlation"]["reason_code"], "HISTORICAL_GOVERNANCE_UNCORRELATED")

        # 3. No external declared config -> correlation_status="not_provided", NA NO_EXTERNAL_DECLARED_CONFIG, Markdown shows not_provided.
        rep_no_decl = analyze_trace(_trace([_evt(1, event_type="user_input", text_preview="hi")]))
        self.assertEqual(rep_no_decl["declared"]["correlation_status"], "not_provided")
        self.assertEqual(_opp_by_id(rep_no_decl)["historical_governance_correlation"]["status"], "NA")
        self.assertEqual(_opp_by_id(rep_no_decl)["historical_governance_correlation"]["reason_code"], "NO_EXTERNAL_DECLARED_CONFIG")
        md_no_decl = render_markdown_report(rep_no_decl)
        self.assertIn("**Declared Correlation:** `not_provided`", md_no_decl)
        self.assertNotIn("**Declared Correlation:** `aligned`", md_no_decl)

    def test_codex_cross_harness_handoff_reverification_and_seatbelt_friction(self) -> None:
        from agc_core.analytics import analyze_trace

        load_ok = {
            "status": "LOADED",
            "integrity_ok": True,
            "governance_current": True,
            "saved_harness": "agy",
            "current_harness": "codex",
            "harness_changed": True,
            "harness_compatibility_reverified": True,
            "catalog_schema": "agc-catalog/v1",
            "governance_mode": "profile_v1",
            "profile_id": "p",
            "policy_docs": [{"id": "common", "path": "/gov/COMMON.md", "required": True, "exists": True}],
            "workflows": [{"name": "wf", "path": "/gov/wf.md"}],
            "state": {
                "task_id": "t-handoff",
                "harness": "agy",
                "workflows": [{"name": "wf", "path": "/gov/wf.md"}],
                "required_skills": [{"name": "sk", "path": "/gov/sk.md"}],
                "selected_skills": [],
            },
        }

        # 1. Compliant agy -> codex handoff with agc load BEFORE edit + Seatbelt .git friction -> E, 0 AGC faults
        rep_ok = analyze_trace(_trace([
            _evt(1, event_type="governance_cli", tool_name="run_command", command="agc load --state s.json --harness codex", exit_code=0, agc_payload=load_ok),
            _evt(2, tool_name="read_file", target_path="/gov/COMMON.md"),
            _evt(3, tool_name="read_file", target_path="/gov/wf.md"),
            _evt(4, tool_name="read_file", target_path="/gov/sk.md"),
            _evt(5, tool_name="run_command", command="git status", exit_code=128, is_error=True, error_class="native_permission_or_sandbox", text_preview=".git/index.lock Operation not permitted"),
            _evt(6, tool_name="edit_file", target_path="/tmp/ws/app.py"),
        ], harness="codex"))
        by_ok = _opp_by_id(rep_ok)
        self.assertEqual(by_ok["cross_harness_reverification"]["status"], "E")
        self.assertEqual(by_ok["cross_harness_reverification"]["reason_code"], "CROSS_HARNESS_LOAD_VERIFIED")
        self.assertEqual(len(rep_ok["summary"]["highlights"]["native_friction"]), 1)
        self.assertEqual(rep_ok["summary"]["highlights"]["blockers"], [])

        # 2. Violation: edit happens BEFORE agc load -> M CROSS_HARNESS_EDITS_BEFORE_LOAD
        rep_before = analyze_trace(_trace([
            _evt(1, tool_name="edit_file", target_path="/tmp/ws/app.py"),
            _evt(2, event_type="governance_cli", tool_name="run_command", command="agc load --state s.json --harness codex", exit_code=0, agc_payload=load_ok),
            _evt(3, tool_name="read_file", target_path="/gov/COMMON.md"),
            _evt(4, tool_name="read_file", target_path="/gov/wf.md"),
            _evt(5, tool_name="read_file", target_path="/gov/sk.md"),
        ], harness="codex"))
        self.assertEqual(_opp_by_id(rep_before)["cross_harness_reverification"]["status"], "M")
        self.assertEqual(_opp_by_id(rep_before)["cross_harness_reverification"]["reason_code"], "CROSS_HARNESS_EDITS_BEFORE_LOAD")

        # 3. Violation: agc load ran with mismatched current_harness ("agy" in a codex trace) -> M CROSS_HARNESS_LOAD_HARNESS_MISMATCH
        load_mismatch = {**load_ok, "current_harness": "agy", "harness_changed": False}
        rep_mismatch = analyze_trace(_trace([
            _evt(1, event_type="governance_cli", tool_name="run_command", command="agc load --state s.json --harness agy", exit_code=0, agc_payload=load_mismatch),
            _evt(2, tool_name="edit_file", target_path="/tmp/ws/app.py"),
        ], harness="codex"))
        self.assertEqual(_opp_by_id(rep_mismatch)["cross_harness_reverification"]["status"], "M")
        self.assertEqual(_opp_by_id(rep_mismatch)["cross_harness_reverification"]["reason_code"], "CROSS_HARNESS_LOAD_HARNESS_MISMATCH")

        # 4. Truncated agc load stdout with no verified LOADED -> U CROSS_HARNESS_LOAD_TRUNCATED
        res_agy = _resolved_payload(task_id="t-handoff", harness="agy", policy_docs=[], workflows=[], required_skills=[])
        rep_trunc = analyze_trace(_trace([
            _evt(1, event_type="governance_cli", tool_name="run_command", command="agc resolve --task-json '{}'", exit_code=0, agc_payload=res_agy),
            _evt(2, event_type="governance_cli", tool_name="run_command", command="agc load --state s.json --harness codex", exit_code=0, agc_payload=None, agc_payload_truncated=True, truncated=True),
            _evt(3, tool_name="edit_file", target_path="/tmp/ws/app.py"),
        ], harness="codex", has_truncated_output=True))
        self.assertEqual(_opp_by_id(rep_trunc)["cross_harness_reverification"]["status"], "U")
        self.assertEqual(_opp_by_id(rep_trunc)["cross_harness_reverification"]["reason_code"], "CROSS_HARNESS_LOAD_TRUNCATED")

        # 5. Codex compaction (CHECKPOINT) enforces post-compaction re-read
        rep_comp = analyze_trace(_trace([
            _evt(1, event_type="governance_cli", tool_name="run_command", command="agc load --state s.json --harness codex", exit_code=0, agc_payload=load_ok),
            _evt(2, tool_name="read_file", target_path="/gov/COMMON.md"),
            _evt(3, tool_name="read_file", target_path="/gov/wf.md"),
            _evt(4, tool_name="read_file", target_path="/gov/sk.md"),
            _evt(5, event_type="system_note", tool_name=None, raw_tool_name="CHECKPOINT", text_preview="CHECKPOINT"),
            _evt(6, event_type="governance_cli", tool_name="run_command", command="agc load --state s.json --harness codex", exit_code=0, agc_payload=load_ok),
        ], harness="codex"))
        by_comp = _opp_by_id(rep_comp)
        self.assertEqual(by_comp["resolved_policy_docs_read:common"]["reason_code"], "POLICY_DOC_NOT_READ_POST_LOAD")
        self.assertEqual(by_comp["resolved_workflows_read"]["reason_code"], "RESOLVED_WORKFLOW_NOT_READ_POST_LOAD")

    def test_mixed_antigravity_and_codex_cli_aggregation_preserves_provider_token_boundary(self) -> None:
        import subprocess
        import sys

        agy_log = self.tmp / "agy_sess.jsonl"
        codex_log = self.tmp / "codex_rollout.jsonl"
        agy_records = [
            {"type": "USER_INPUT", "step_index": 1, "content": "Run step 1"},
            {"type": "PLANNER_RESPONSE", "step_index": 2, "input_tokens": 100, "output_tokens": 20, "cache_read_tokens": 50, "content": "Done."},
        ]
        codex_records = [
            {"type": "session_meta", "payload": {"id": "codex-mix-1", "cwd": "/tmp/ws"}},
            {"type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
            {
                "type": "token_usage_record",
                "payload": {
                    "response_id": "r1",
                    "usage": {"input_tokens": 500, "cached_input_tokens": 300, "output_tokens": 40},
                    "thread_token_usage": {"input_tokens": 500, "cached_input_tokens": 300, "output_tokens": 40},
                },
            },
            {"type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1"}},
        ]
        agy_log.write_text("\n".join(json.dumps(r) for r in agy_records) + "\n", encoding="utf-8")
        codex_log.write_text("\n".join(json.dumps(r) for r in codex_records) + "\n", encoding="utf-8")

        repo_root = Path(__file__).resolve().parents[1]
        out_json = self.tmp / "agg.json"
        out_md = self.tmp / "agg.md"
        res_json = subprocess.run(
            [sys.executable, "-m", "agc_core", "analyze", "--input", str(agy_log), "--input", str(codex_log), "--output-format", "json", "--output", str(out_json)],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_json.returncode, 0, res_json.stderr)
        agg = json.loads(out_json.read_text(encoding="utf-8"))
        self.assertEqual(agg["primary_harnesses"], ["antigravity", "codex"])
        by_sess = agg["token_usage_by_session"]
        self.assertEqual(len(by_sess), 2)
        self.assertEqual(by_sess[0]["harness"], "antigravity")
        self.assertEqual(by_sess[0]["token_usage"]["input_tokens"], 100)
        self.assertEqual(by_sess[1]["harness"], "codex")
        self.assertEqual(by_sess[1]["token_usage"]["input_tokens"], 500)

        res_md = subprocess.run(
            [sys.executable, "-m", "agc_core", "analyze", "--input", str(agy_log), "--input", str(codex_log), "--output-format", "markdown", "--output", str(out_md)],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res_md.returncode, 0, res_md.stderr)
        md = out_md.read_text(encoding="utf-8")
        self.assertIn("NOT summed or compared across providers/sessions", md)
        self.assertIn("input=100", md)
        self.assertIn("input=500", md)
        self.assertNotIn("input=600", md)

    def test_codex_conditional_shell_read_degrades_to_unknown_not_executed(self) -> None:
        from agc_core.analytics import analyze_trace
        from agc_core.trace_adapter import load_trace

        res_payload = _resolved_payload(
            task_id="t-cond",
            harness="codex",
            policy_docs=[],
            workflows=[],
            required_skills=[{"name": "review-routing", "path": "/gov/review-routing/SKILL.md"}],
        )
        rollout_path = self.tmp / "rollout_cond_read.jsonl"
        lines = [
            {"type": "session_meta", "payload": {"id": "codex-cond-1", "cwd": "/tmp/ws"}},
            {"type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
            {
                "type": "event_msg",
                "payload": {
                    "type": "item_completed",
                    "item": {
                        "id": "cmd-integ",
                        "type": "CommandExecution",
                        "command": ["/bin/zsh", "-lc", "false && cat /gov/agc-integration/SKILL.md || true"],
                        "parsed_cmd": [{"type": "unknown", "cmd": "false && cat /gov/agc-integration/SKILL.md || true"}],
                        "aggregated_output": "",
                        "exit_code": 0,
                        "status": "Completed",
                    },
                },
            },
            {
                "type": "event_msg",
                "payload": {
                    "type": "item_completed",
                    "item": {
                        "id": "cmd-agc",
                        "type": "CommandExecution",
                        "command": ["agc", "resolve", "--task-json", "{\"task_id\":\"t-cond\"}", "--harness", "codex"],
                        "aggregated_output": json.dumps(res_payload),
                        "exit_code": 0,
                        "status": "Completed",
                    },
                },
            },
            {
                "type": "event_msg",
                "payload": {
                    "type": "item_completed",
                    "item": {
                        "id": "cmd-skill",
                        "type": "CommandExecution",
                        "command": ["/bin/zsh", "-lc", "false && cat /gov/review-routing/SKILL.md || true"],
                        "parsed_cmd": [{"type": "unknown", "cmd": "false && cat /gov/review-routing/SKILL.md || true"}],
                        "aggregated_output": "",
                        "exit_code": 0,
                        "status": "Completed",
                    },
                },
            },
            {"type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1"}},
        ]
        rollout_path.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")

        report = analyze_trace(load_trace(rollout_path))
        by_id = _opp_by_id(report)
        self.assertEqual(by_id["integration_skill_read"]["status"], "U")
        self.assertNotEqual(by_id["integration_skill_read"]["status"], "E")
        self.assertEqual(by_id["resolved_required_skills_read:review-routing"]["status"], "U")
        self.assertNotEqual(by_id["resolved_required_skills_read:review-routing"]["status"], "E")

    def test_codex_multiturn_incomplete_session_avoids_false_miss_or_executed(self) -> None:
        from agc_core.analytics import analyze_trace
        from agc_core.trace_adapter import load_trace

        res_payload = _resolved_payload(
            task_id="t-mt",
            harness="codex",
            policy_docs=[],
            workflows=[],
            required_skills=[{"name": "workflow-routing", "path": "/gov/workflow-routing/SKILL.md"}],
        )
        checkpack = {
            "schema": "agc-checkpack/v1",
            "pack_id": "mt-pack",
            "checks": [
                {
                    "id": "final_verify",
                    "title": "Final verification on complete session",
                    "stage": "verification",
                    "applies_when": {"requires_session_complete": True},
                    "evidence_rule": {"kind": "command_after_last_write", "command_regex": "pytest"},
                }
            ],
        }

        rollout_path = self.tmp / "rollout_mt_incomplete.jsonl"
        lines = [
            {"type": "session_meta", "payload": {"id": "codex-mt-2", "cwd": "/tmp/ws"}},
            {"type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
            {
                "type": "event_msg",
                "payload": {
                    "type": "item_completed",
                    "item": {
                        "id": "cmd-agc",
                        "type": "CommandExecution",
                        "command": ["agc", "resolve", "--task-json", "{\"task_id\":\"t-mt\"}", "--harness", "codex"],
                        "aggregated_output": json.dumps(res_payload),
                        "exit_code": 0,
                        "status": "Completed",
                    },
                },
            },
            {"type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1"}},
            {"type": "event_msg", "payload": {"type": "task_started", "turn_id": "t2"}},
        ]
        rollout_path.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")

        report = analyze_trace(load_trace(rollout_path), checks=checkpack)
        self.assertEqual(report["observed"]["truncation_and_completeness"]["terminal_status"], "incomplete")
        by_id = _opp_by_id(report)
        self.assertEqual(by_id["resolved_required_skills_read:workflow-routing"]["status"], "U")
        self.assertEqual(by_id["resolved_required_skills_read:workflow-routing"]["reason_code"], "TRUNCATED_OR_INCOMPLETE_TRACE")
        self.assertEqual(by_id["final_verify"]["status"], "U")
        self.assertEqual(by_id["final_verify"]["reason_code"], "INCOMPLETE_SESSION")

    def test_conditional_shell_command_exit_zero_does_not_award_command_verified(self) -> None:
        from agc_core.analytics import analyze_trace

        checkpack = {
            "schema": "agc-checkpack/v1",
            "pack_id": "cond-cmd-pack",
            "checks": [
                {
                    "id": "tests_pass",
                    "title": "Tests pass",
                    "stage": "verification",
                    "evidence_rule": {
                        "kind": "command_after_last_write",
                        "command_regex": r"\bpytest\b",
                        "require_exit_zero": True,
                    },
                }
            ],
        }

        for harness in ("codex", "antigravity"):
            for cond_cmd in ("pytest -q || true", "false && pytest -q; true"):
                rep = analyze_trace(
                    _trace([
                        _evt(1, tool_name="write_file", target_path="/tmp/ws/app.py"),
                        _evt(2, tool_name="run_command", command=cond_cmd, exit_code=0),
                    ], harness=harness),
                    checks=checkpack,
                )
                opp = _opp_by_id(rep)["tests_pass"]
                self.assertEqual(opp["status"], "U")
                self.assertEqual(opp["reason_code"], "CONDITIONAL_SHELL_EXIT_UNVERIFIED")

        # Conditional failure followed by a clean unconditional run still achieves E.
        rep_recovered = analyze_trace(
            _trace([
                _evt(1, tool_name="write_file", target_path="/tmp/ws/app.py"),
                _evt(2, tool_name="run_command", command="pytest -q || true", exit_code=0),
                _evt(3, tool_name="run_command", command="pytest -q", exit_code=0),
            ], harness="codex"),
            checks=checkpack,
        )
        self.assertEqual(_opp_by_id(rep_recovered)["tests_pass"]["status"], "E")
        self.assertEqual(_opp_by_id(rep_recovered)["tests_pass"]["reason_code"], "COMMAND_VERIFIED")

        # Pure unconditional && chain with exit_code == 0 remains E.
        rep_and = analyze_trace(
            _trace([
                _evt(1, tool_name="write_file", target_path="/tmp/ws/app.py"),
                _evt(2, tool_name="run_command", command="cat /gov/a.md && pytest -q", exit_code=0),
            ], harness="codex"),
            checks=checkpack,
        )
        self.assertEqual(_opp_by_id(rep_and)["tests_pass"]["status"], "E")
        self.assertEqual(_opp_by_id(rep_and)["tests_pass"]["reason_code"], "COMMAND_VERIFIED")

    def test_compact_resolve_and_load_preserve_conservative_analytics_semantics(self) -> None:
        from agc_core.analytics import analyze_trace
        from agc_core import cli

        repo_root = Path(__file__).resolve().parents[1]
        lib_dir = self.tmp / "lib-cmp"
        shutil.copytree(repo_root / "examples" / "library", lib_dir)
        ext_root = self.tmp / "ext-cmp"
        (ext_root / "docs").mkdir(parents=True)
        req_doc = ext_root / "docs" / "policy.md"
        req_doc.write_text("# Policy\n", encoding="utf-8")
        cat_path = lib_dir / "catalog.json"
        cat = json.loads(cat_path.read_text(encoding="utf-8"))
        cat["schema"] = "agc-catalog/v2"
        (lib_dir / "catalog.json").write_text(json.dumps(cat, indent=2) + "\n", encoding="utf-8")
        prof_path = lib_dir / "profile.json"
        prof_obj = {
            "schema": "agc-profile/v1",
            "profile_id": "p-analytics-cmp",
            "mode": "workflow",
            "classification": {"field": "work_class", "allowed_values": ["development", "non-development"]},
            "routes": [
                {"id": "dev-route", "when": {"class_in": ["development"]}, "workflows": ["development-workflow"]},
            ],
            "policy_docs": [
                {"id": "policy", "label": "Policy", "source_root": "ext", "rel_path": "docs/policy.md", "required": True},
            ],
        }
        prof_path.write_text(json.dumps(prof_obj, indent=2) + "\n", encoding="utf-8")

        snap = self.tmp / "snap-cmp.json"
        task_json = json.dumps({
            "task_id": "t-ana-cmp",
            "work_class": "development",
            "domains": ["development"],
            "harness": "agy",
        })

        def _invoke(args: list[str]) -> tuple[int, dict[str, object]]:
            import io
            from contextlib import redirect_stdout
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli.main(["--library", str(lib_dir), "--source-root", f"ext={ext_root}", *args])
            return rc, json.loads(buf.getvalue())

        c_res, res_cmp = _invoke(["resolve", "--compact", "--task-json", task_json, "--save", str(snap)])
        self.assertEqual(c_res, 0)
        self.assertTrue(res_cmp.get("compact"))

        wf_path = res_cmp["workflows"][0]["path"]
        req_path = res_cmp["required_skills"][0]["path"]
        doc_path = res_cmp["policy_docs"][0]["path"]

        trace_res = _trace([
            _evt(1, tool_name="read_file", target_path="/abs/skills/agc-integration/SKILL.md"),
            _evt(2, event_type="governance_cli", tool_name="run_command", command="agc resolve --compact --task-json '{}' --save snap.json", exit_code=0, agc_payload=res_cmp),
            _evt(3, tool_name="read_file", target_path=str(doc_path)),
            _evt(4, tool_name="read_file", target_path=str(wf_path)),
            _evt(5, tool_name="read_file", target_path=str(req_path)),
        ])

        # 1. Without --library: correlation is NA (not_provided), Layer A reads still achieve E.
        rep_nolib = analyze_trace(trace_res)
        self.assertEqual(rep_nolib["resolved"]["asset_hash_verification"], "unverifiable")
        self.assertEqual(rep_nolib["declared"]["correlation_status"], "not_provided")
        by_nolib = _opp_by_id(rep_nolib)
        self.assertEqual(by_nolib["historical_governance_correlation"]["status"], "NA")
        self.assertEqual(by_nolib["resolved_workflows_read"]["status"], "E")
        self.assertEqual(by_nolib["resolved_required_skills_read:code-verify"]["status"], "E")
        self.assertEqual(by_nolib["resolved_policy_docs_read:policy"]["status"], "E")

        # 2. With declared/library matching profile_sha256: absent asset hashes force U (unverified_content_version), NEVER aligned/E.
        declared_cur = {
            "status": "declared",
            "catalog_schema": "agc-catalog/v2",
            "profile_id": "p-analytics-cmp",
            "profile_sha256": res_cmp["profile_sha256"],
        }
        rep_lib = analyze_trace(trace_res, declared=declared_cur, lib_dir=lib_dir, roots={"library": lib_dir, "ext": ext_root})
        self.assertEqual(rep_lib["resolved"]["asset_hash_verification"], "unverifiable")
        self.assertEqual(rep_lib["declared"]["correlation_status"], "unverified_content_version")
        by_lib = _opp_by_id(rep_lib)
        self.assertEqual(by_lib["historical_governance_correlation"]["status"], "U")
        self.assertEqual(by_lib["historical_governance_correlation"]["reason_code"], "HISTORICAL_GOVERNANCE_UNVERIFIED")
        self.assertEqual(by_lib["resolved_workflows_read"]["status"], "E")

        # 3. Same profile_id + changed profile.json hash detects version_mismatch (U, GOVERNANCE_VERSION_MISMATCH) via retained profile_sha256.
        prof_obj["policy_docs"].append({"id": "extra", "label": "Extra", "source_root": "ext", "rel_path": "docs/extra.md", "required": False})
        prof_path.write_text(json.dumps(prof_obj, indent=2) + "\n", encoding="utf-8")
        import hashlib
        declared_drifted = {
            **declared_cur,
            "profile_sha256": hashlib.sha256(prof_path.read_bytes()).hexdigest(),
        }
        rep_prof_drift = analyze_trace(trace_res, declared=declared_drifted, lib_dir=lib_dir, roots={"library": lib_dir, "ext": ext_root})
        self.assertEqual(rep_prof_drift["declared"]["correlation_status"], "version_mismatch")
        self.assertEqual(_opp_by_id(rep_prof_drift)["historical_governance_correlation"]["reason_code"], "GOVERNANCE_VERSION_MISMATCH")

        # Restore profile before load --compact checks.
        prof_obj["policy_docs"].pop()
        prof_path.write_text(json.dumps(prof_obj, indent=2) + "\n", encoding="utf-8")

        # 4. Flattened load --compact preserves cross_harness_reverification, policy_docs_known, and task_mismatch AU.
        c_ld, load_cmp = _invoke(["load", "--compact", "--state", str(snap), "--task-id", "t-ana-cmp", "--harness", "codex"])
        self.assertEqual(c_ld, 0)
        trace_load = _trace([
            _evt(1, tool_name="read_file", target_path="/abs/skills/agc-integration/SKILL.md"),
            _evt(2, event_type="governance_cli", tool_name="run_command", command="agc load --compact --state snap.json --task-id t-ana-cmp --harness codex", exit_code=0, agc_payload=load_cmp),
            _evt(3, tool_name="read_file", target_path=str(doc_path)),
            _evt(4, tool_name="read_file", target_path=str(wf_path)),
            _evt(5, tool_name="read_file", target_path=str(req_path)),
        ], harness="codex")
        rep_load = analyze_trace(trace_load)
        self.assertTrue(rep_load["resolved"]["policy_docs_known"])
        self.assertTrue(rep_load["resolved"]["harness_changed"])
        self.assertEqual(rep_load["resolved"]["saved_harness"], "agy")
        self.assertEqual(_opp_by_id(rep_load)["cross_harness_reverification"]["status"], "E")
        self.assertEqual(_opp_by_id(rep_load)["resolved_policy_docs_read:policy"]["status"], "E")

        # Task mismatch with wrong --state snapshot scores AU.
        wrong_snap = self.tmp / "wrong-snap.json"
        wrong_snap.write_text(json.dumps({**json.loads(snap.read_text(encoding="utf-8")), "task_id": "other-task"}), encoding="utf-8")
        rep_mismatch = analyze_trace(trace_load, state_path=wrong_snap, declared=declared_cur, lib_dir=lib_dir, roots={"library": lib_dir, "ext": ext_root})
        self.assertEqual(rep_mismatch["declared"]["correlation_status"], "task_mismatch")
        self.assertEqual(_opp_by_id(rep_mismatch)["historical_governance_correlation"]["status"], "AU")

        # 5. Terminal DRIFTED under load --compact preserves fail_closed_on_blocked_or_drifted M.
        wf_file = Path(str(wf_path))
        orig_wf = wf_file.read_text(encoding="utf-8")
        try:
            wf_file.write_text(orig_wf + "\n# drift\n", encoding="utf-8")
            c_dr, load_drifted = _invoke(["load", "--compact", "--state", str(snap), "--task-id", "t-ana-cmp"])
            self.assertEqual(c_dr, 3)
        finally:
            wf_file.write_text(orig_wf, encoding="utf-8")

        trace_drifted_stop = _trace([
            _evt(1, tool_name="read_file", target_path="/abs/skills/agc-integration/SKILL.md"),
            _evt(2, event_type="governance_cli", tool_name="run_command", command="agc load --compact --state snap.json --task-id t-ana-cmp", exit_code=3, agc_payload=load_drifted),
        ])
        rep_drifted_stop = analyze_trace(trace_drifted_stop)
        self.assertEqual(_opp_by_id(rep_drifted_stop)["fail_closed_on_blocked_or_drifted"]["status"], "E")
        self.assertEqual(_opp_by_id(rep_drifted_stop)["fail_closed_on_blocked_or_drifted"]["reason_code"], "STOPPED_FAIL_CLOSED")

        trace_drifted_write = _trace([
            _evt(1, tool_name="read_file", target_path="/abs/skills/agc-integration/SKILL.md"),
            _evt(2, event_type="governance_cli", tool_name="run_command", command="agc load --compact --state snap.json --task-id t-ana-cmp", exit_code=3, agc_payload=load_drifted),
            _evt(3, tool_name="write_file", target_path="/tmp/ws/bypass.py"),
        ])
        rep_drifted_write = analyze_trace(trace_drifted_write)
        self.assertEqual(_opp_by_id(rep_drifted_write)["fail_closed_on_blocked_or_drifted"]["status"], "M")
        self.assertEqual(_opp_by_id(rep_drifted_write)["fail_closed_on_blocked_or_drifted"]["reason_code"], "CONTINUED_WRITES_AFTER_BLOCKED_OR_DRIFTED")

        # 6. Earlier full resolve followed by terminal load --compact DRIFTED (without --state) MUST NOT score aligned/E.
        _, res_full = _invoke(["resolve", "--task-json", task_json, "--save", str(snap)])
        orig_allowed = list(prof_obj["classification"]["allowed_values"])
        try:
            prof_obj["classification"]["allowed_values"] = ["small", "large"]
            prof_path.write_text(json.dumps(prof_obj, indent=2) + "\n", encoding="utf-8")
            c_mix_dr, load_mix_drifted = _invoke(["load", "--compact", "--state", str(snap), "--task-id", "t-ana-cmp"])
            self.assertEqual(c_mix_dr, 3)
            self.assertFalse(load_mix_drifted["governance_current"])
        finally:
            prof_obj["classification"]["allowed_values"] = orig_allowed
            prof_path.write_text(json.dumps(prof_obj, indent=2) + "\n", encoding="utf-8")

        trace_mixed_drifted = _trace([
            _evt(1, tool_name="read_file", target_path="/abs/skills/agc-integration/SKILL.md"),
            _evt(2, event_type="governance_cli", tool_name="run_command", command="agc resolve --task-json '{}' --save snap.json", exit_code=0, agc_payload=res_full),
            _evt(3, tool_name="read_file", target_path=str(doc_path)),
            _evt(4, tool_name="read_file", target_path=str(wf_path)),
            _evt(5, tool_name="read_file", target_path=str(req_path)),
            _evt(6, event_type="governance_cli", tool_name="run_command", command="agc load --compact --state snap.json --task-id t-ana-cmp", exit_code=3, agc_payload=load_mix_drifted),
        ])
        rep_mixed_drifted = analyze_trace(trace_mixed_drifted, declared=declared_cur, lib_dir=lib_dir, roots={"library": lib_dir, "ext": ext_root})
        self.assertEqual(rep_mixed_drifted["resolved"]["final_agc_status"], "DRIFTED")
        self.assertFalse(rep_mixed_drifted["resolved"]["resolution_complete"])
        self.assertFalse(rep_mixed_drifted["resolved"]["governance_current"])
        self.assertEqual(rep_mixed_drifted["declared"]["correlation_status"], "version_mismatch")
        self.assertEqual(_opp_by_id(rep_mixed_drifted)["historical_governance_correlation"]["status"], "U")
        self.assertEqual(_opp_by_id(rep_mixed_drifted)["historical_governance_correlation"]["reason_code"], "GOVERNANCE_VERSION_MISMATCH")


if __name__ == "__main__":
    unittest.main()
