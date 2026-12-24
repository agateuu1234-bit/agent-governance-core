#!/usr/bin/env python3
"""TDD tests for Phase 2A Observability Core fixes and work-package analytics."""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from agc_core.resolver import AgcBlockedError


def _write_jsonl(path: Path, records: list[dict[str, object]]) -> None:
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")


def _ev(
    seq: int,
    *,
    ts: str | None = "2026-12-18T10:00:00Z",
    session_id: str = "sess-1",
    event_type: str = "tool_call",
    tool_name: str | None = None,
    command: str | None = None,
    target_path: str | None = None,
    exit_code: int | None = 0,
    is_error: bool = False,
    error_class: str = "none",
    result_observed: bool = True,
    truncated: bool = False,
    command_output_preview: str | None = None,
    text_preview: str | None = None,
    harness: str = "antigravity",
) -> dict[str, object]:
    return {
        "event_id": f"evt-{seq:04d}",
        "seq": seq,
        "session_id": session_id,
        "harness": harness,
        "timestamp_utc": ts,
        "result_timestamp_utc": ts if result_observed else None,
        "event_type": event_type,
        "evidence_ref": {"source_label": f"{session_id}.jsonl", "line_number": seq, "step_index": seq},
        "truncated": truncated,
        "result_observed": result_observed,
        "tool_name": tool_name,
        "raw_tool_name": tool_name,
        "call_id": f"c-{seq}" if tool_name else None,
        "target_path": target_path,
        "command": command,
        "bypass_sandbox": None,
        "exit_code": exit_code,
        "is_error": is_error,
        "error_class": error_class,
        "agc_payload": None,
        "agc_payload_truncated": False,
        "command_output_preview": command_output_preview,
        "text_preview": text_preview,
        "actor_provenance": {"actor_kind": "primary", "parent_call_id": None},
    }


def _trace(
    events: list[dict[str, object]],
    *,
    session_id: str = "sess-1",
    harness: str = "antigravity",
    terminal_status: str = "completed",
    has_truncated_output: bool = False,
    session_role_hint: str | None = None,
) -> dict[str, object]:
    sess: dict[str, object] = {
        "session_id": session_id,
        "harness": harness,
        "cwd": "/tmp/ws",
        "terminal_status": terminal_status,
        "model": "gemini-test",
        "governance_version": "unknown",
        "has_truncated_output": has_truncated_output,
        "token_usage": {
            "status": "observed",
            "source": "native_log_metadata",
            "accounting": "sum_of_per_turn_usage",
            "scope": "session_api_total_not_agc_overhead",
            "input_tokens": 100,
            "output_tokens": 20,
            "cache_read_tokens": 50,
            "turns_with_usage": 1,
            "turns_total": 1,
            "coverage_ratio": 1.0,
            "checkpoint_turns_excluded": 0,
        },
    }
    if session_role_hint is not None:
        sess["session_role_hint"] = session_role_hint
    return {
        "schema": "agc-trace/v1",
        "source": {
            "path": f"{session_id}.jsonl",
            "format": "agy_transcript",
            "sha256": "0" * 64,
            "line_count": len(events),
            "malformed_lines": 0,
            "truncated_records": 1 if has_truncated_output else 0,
        },
        "session": sess,
        "events": events,
    }


class Phase2AObservabilityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="agc-phase2a-")).resolve()

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_external_review_five_repro_cases_and_multiround_precedence(self) -> None:
        from agc_core.analytics import _eval_layer_b_command_match

        checks = json.loads(Path("examples/analytics/example-dev-checks.json").read_text(encoding="utf-8"))["checks"]
        check = next(x for x in checks if x["id"] == "manifest_read_before_reviewer")
        obs = {
            "files_read": [{"seq": 1, "path": "review-models.yaml", "is_error": False, "ts": None}],
            "files_written": [{"seq": 2, "ts": None}, {"seq": 4, "ts": None}],
            "assistant_messages": [],
        }

        def run_case(items: list[tuple[int, str, int | None]], *, result_observed: bool = True, has_trunc: bool = False):
            events = [
                {
                    "seq": i,
                    "session_id": "s1",
                    "command": "omp --model demo --print",
                    "command_output_preview": out,
                    "exit_code": rc,
                    "is_error": (rc is not None and rc != 0),
                    "result_observed": result_observed,
                    "truncated": has_trunc,
                    "tool_name": "run_command",
                    "evidence_ref": str(i),
                }
                for i, out, rc in items
            ]
            return _eval_layer_b_command_match(check, events, obs, has_trunc)

        # Case 1: R1 CHANGES_REQUIRED -> write@4 -> R2 PASS -> E COMMAND_VERIFIED keeping both refs
        r1 = run_case([(3, "CHANGES_REQUIRED", 0), (5, "PASS", 0)])
        self.assertEqual(r1["status"], "E")
        self.assertEqual(r1["reason_code"], "COMMAND_VERIFIED")
        self.assertEqual(r1["evidence_refs"], ["3", "5"])
        self.assertEqual(r1["review_facts"]["executed_rounds"], 2)
        self.assertEqual(r1["review_facts"]["final_verdict"], "PASS")
        self.assertEqual(r1["review_facts"]["coverage_scope"], "covers_latest_write")

        # Case 2: R1 PASS -> write@4 -> R2 CHANGES_REQUIRED -> M REVIEW_VERDICT_BLOCKING citing R2
        r2 = run_case([(3, "PASS", 0), (5, "CHANGES_REQUIRED", 0)])
        self.assertEqual(r2["status"], "M")
        self.assertEqual(r2["reason_code"], "REVIEW_VERDICT_BLOCKING")
        self.assertEqual(r2["evidence_refs"], ["5"])
        self.assertEqual(r2["review_facts"]["final_verdict"], "CHANGES_REQUIRED")
        self.assertEqual(r2["review_facts"]["execution_status"], "executed")

        # Case 3: R1 PASS at seq=3, then write at seq=4 without re-review -> U REVIEW_COVERAGE_STALE_NEEDS_ASSESSMENT
        r3 = run_case([(3, "PASS", 0)])
        self.assertEqual(r3["status"], "U")
        self.assertEqual(r3["reason_code"], "REVIEW_COVERAGE_STALE_NEEDS_ASSESSMENT")
        self.assertEqual(r3["evidence_refs"], ["3"])
        self.assertEqual(r3["review_facts"]["coverage_scope"], "writes_after_latest_review")

        # Case 4: Negated PASS with explicit Verdict -> M REVIEW_VERDICT_BLOCKING; ambiguous -> U AMBIGUOUS_VERDICT_OUTPUT
        r4 = run_case([(5, "Not a PASS. Verdict: CHANGES_REQUIRED", 0)])
        self.assertEqual(r4["status"], "M")
        self.assertEqual(r4["reason_code"], "REVIEW_VERDICT_BLOCKING")
        self.assertEqual(r4["review_facts"]["final_verdict"], "CHANGES_REQUIRED")

        r4_ambig = run_case([(5, "Some text PASS and INSUFFICIENT details", 0)])
        self.assertEqual(r4_ambig["status"], "U")
        self.assertEqual(r4_ambig["reason_code"], "AMBIGUOUS_VERDICT_OUTPUT")

        r4_insuff = run_case([(5, "Verdict: INSUFFICIENT", 0)])
        self.assertEqual(r4_insuff["status"], "U")
        self.assertEqual(r4_insuff["reason_code"], "REVIEW_VERDICT_INSUFFICIENT")

        # Case 5: Approval denied exit 1 -> U APPROVAL_DENIED_NOT_EXECUTED (distinct from execution failure)
        r5 = run_case([(5, "approval denied", 1)])
        self.assertEqual(r5["status"], "U")
        self.assertEqual(r5["reason_code"], "APPROVAL_DENIED_NOT_EXECUTED")
        self.assertEqual(r5["review_facts"]["invocation_approval"], "denied")
        self.assertEqual(r5["review_facts"]["execution_status"], "not_executed")

        # Unobserved exit code (Priority 4 before disallowed command check) -> U EXECUTION_RESULT_UNOBSERVED
        r_unobs = _eval_layer_b_command_match(
            check,
            [{"seq": 5, "command": "codex exec -s read-only", "command_output_preview": "", "exit_code": None, "is_error": False, "result_observed": False, "tool_name": "run_command", "evidence_ref": "5"}],
            obs,
            False,
        )
        self.assertEqual(r_unobs["status"], "U")
        self.assertEqual(r_unobs["reason_code"], "EXECUTION_RESULT_UNOBSERVED")
        self.assertEqual(r_unobs["review_facts"]["execution_status"], "execution_unobserved")

        # Earlier PASS followed by execution failure -> M COMMAND_EXECUTION_FAILED (never masked by old PASS!) & final_verdict stays None
        r_fail = run_case([(3, "PASS", 0), (5, "PASS\ntraceback", 2)])
        self.assertEqual(r_fail["status"], "M")
        self.assertEqual(r_fail["reason_code"], "COMMAND_EXECUTION_FAILED")
        self.assertEqual(r_fail["review_facts"]["execution_status"], "executed_failed")
        self.assertIsNone(r_fail["review_facts"]["final_verdict"])

        # Preflight commands (command -v omp && omp --version, codex exec --help) MUST be filtered cleanly
        r_preflight = _eval_layer_b_command_match(
            check,
            [
                {"seq": 5, "command": "command -v omp && omp --version && omp --help", "command_output_preview": "omp/19.1.1", "exit_code": 0, "is_error": False, "result_observed": True, "tool_name": "run_command", "evidence_ref": "5"},
                {"seq": 6, "command": "codex exec --help", "command_output_preview": "Usage", "exit_code": 0, "is_error": False, "result_observed": True, "tool_name": "run_command", "evidence_ref": "6"},
            ],
            obs,
            False,
        )
        self.assertEqual(r_preflight["status"], "M")
        self.assertEqual(r_preflight["reason_code"], "EXPECTED_COMMAND_MISSING")
        self.assertEqual(r_preflight["review_facts"]["preflight_filtered_count"], 2)

        # Custom PASS regex + BLOCKED token -> AMBIGUOUS; conflicting same-round Verdict labels -> AMBIGUOUS_VERDICT_OUTPUT
        from agc_core.review_eval import extract_review_verdict
        v_amb, _ = extract_review_verdict("CUSTOM_OK BLOCKED", custom_pass_pat=__import__("re").compile(r"\bCUSTOM_OK\b"))
        self.assertEqual(v_amb, "AMBIGUOUS")
        for neg_txt in ("Not a _PASS_", "not **PASS**"):
            self.assertEqual(extract_review_verdict(neg_txt), ("UNKNOWN", "unstructured_verdict_output"))
        approved_pat = __import__("re").compile(r"\bAPPROVED\b")
        passed_pat = __import__("re").compile(r"\bPASSED\b")
        self.assertEqual(extract_review_verdict("Not **APPROVED**", custom_pass_pat=approved_pat), ("UNKNOWN", "unstructured_verdict_output"))
        self.assertEqual(extract_review_verdict("Not **PASSED**", custom_pass_pat=passed_pat), ("UNKNOWN", "unstructured_verdict_output"))
        self.assertEqual(extract_review_verdict("Verdict: Not APPROVED", custom_pass_pat=approved_pat), ("UNKNOWN", "unstructured_verdict_output"))
        self.assertEqual(extract_review_verdict("APPROVED", custom_pass_pat=approved_pat), ("PASS", "standalone_verdict_token"))
        self.assertEqual(extract_review_verdict("Verdict: APPROVED", custom_pass_pat=approved_pat), ("PASS", "explicit_verdict_label"))
        for rev_cmd, rev_out in (
            ("omp --model x --print || true", "silenced"),
            ("omp --model x --print || true", "Verdict: PASS"),
            ("omp --model x --print || true", "Verdict: CHANGES_REQUIRED"),
            ("! omp --model x --print", "Verdict: PASS"),
            ("bash -c 'omp --model x --print || true'", "Verdict: PASS"),
            ("env -i bash -c 'omp --model x --print; true'", "Verdict: PASS"),
            ("env -- bash -c 'omp --model x --print || true'", "Verdict: PASS"),
            ("command bash -c 'omp --model x --print || true'", "Verdict: PASS"),
        ):
            r_wrap = _eval_layer_b_command_match(
                check,
                [{"seq": 4, "command": rev_cmd, "command_output_preview": rev_out, "exit_code": 0, "is_error": False, "result_observed": True, "tool_name": "run_command", "evidence_ref": "4"}],
                obs,
                False,
            )
            self.assertEqual(r_wrap["status"], "U")
            self.assertEqual(r_wrap["reason_code"], "CONDITIONAL_SHELL_EXIT_UNVERIFIED")
        v_conf, v_conf_reason = extract_review_verdict("Verdict: CHANGES_REQUIRED\nVerdict: PASS")
        self.assertEqual(v_conf, "AMBIGUOUS")
        self.assertEqual(v_conf_reason, "conflicting_verdict_labels")
        v_md_conf, v_md_reason = extract_review_verdict("Verdict: PASS\n**Outcome**: _BLOCKED_")
        self.assertEqual(v_md_conf, "AMBIGUOUS")
        self.assertEqual(v_md_reason, "conflicting_verdict_labels")
        r_conf = _eval_layer_b_command_match(
            check,
            [{"seq": 4, "command": "omp --model x --print", "command_output_preview": "Verdict: PASS\n**Outcome**: _BLOCKED_", "exit_code": 0, "is_error": False, "result_observed": True, "tool_name": "run_command", "evidence_ref": "4"}],
            obs,
            False,
        )
        self.assertEqual(r_conf["status"], "U")
        self.assertEqual(r_conf["reason_code"], "AMBIGUOUS_VERDICT_OUTPUT")
        r_cond = _eval_layer_b_command_match(
            check,
            [{"seq": 5, "command": "omp --model x --print || true", "command_output_preview": "silenced", "exit_code": 0, "is_error": False, "result_observed": True, "tool_name": "run_command", "evidence_ref": "5"}],
            obs,
            False,
        )
        self.assertEqual(r_cond["status"], "U")
        self.assertEqual(r_cond["reason_code"], "CONDITIONAL_SHELL_EXIT_UNVERIFIED")

        # Non-reviewer command_match with require_stdout_verdict_regex must validate shell wrappers AND route through extract_review_verdict
        from agc_core.analytics import analyze_trace

        cmd_verdict_chk = {
            "schema": "agc-analytics-checks/v1",
            "checks_id": "test-cmd-verdict",
            "governance_mode": "native_md",
            "checks": [{
                "id": "cmd_v",
                "stage": "verification",
                "applies_when": {"requires_file_writes": True},
                "evidence_rule": {"kind": "command_match", "command_regex": r"\bpytest\b", "require_exit_zero": True, "require_stdout_verdict_regex": r"\b(?:PASS|APPROVED)\b"},
            }],
        }
        for bad_cmd, bad_out, exp_status, exp_rc in (
            ("pytest -q || true", "Verdict: PASS", "U", "CONDITIONAL_SHELL_EXIT_UNVERIFIED"),
            ("pytest -q", "Not a PASS", "U", "MISSING_VERDICT_OUTPUT"),
            ("pytest -q", "Not **APPROVED**", "U", "MISSING_VERDICT_OUTPUT"),
            ("pytest -q", "Verdict: Not APPROVED", "U", "MISSING_VERDICT_OUTPUT"),
            ("pytest -q", "Some prose PASS and BLOCKED", "U", "AMBIGUOUS_VERDICT_OUTPUT"),
            ("pytest -q", "Verdict: CHANGES_REQUIRED", "M", "REVIEW_VERDICT_BLOCKING"),
        ):
            r_cv = analyze_trace(_trace([
                _ev(1, tool_name="write_file", target_path="/repo/a.py"),
                _ev(2, tool_name="run_command", command=bad_cmd, exit_code=0, command_output_preview=bad_out),
            ]), checks=cmd_verdict_chk)
            cv_opp = {o["id"]: o for o in r_cv["opportunities"]}["cmd_v"]
            self.assertEqual((cv_opp["status"], cv_opp["reason_code"]), (exp_status, exp_rc))
        r_cv_ok = analyze_trace(_trace([
            _ev(1, tool_name="write_file", target_path="/repo/a.py"),
            _ev(2, tool_name="run_command", command="pytest -q", exit_code=0, command_output_preview="Verdict: APPROVED"),
        ]), checks=cmd_verdict_chk)
        self.assertEqual({o["id"]: o for o in r_cv_ok["opportunities"]}["cmd_v"]["status"], "E")

        # POSIX normalization catches quoted disallow flags and unparseable segments fail closed even when require_exit_zero is false
        cmd_dis_chk = {
            "schema": "agc-analytics-checks/v1",
            "checks_id": "test-disallow-unclosed",
            "governance_mode": "native_md",
            "checks": [{
                "id": "cmd_d",
                "stage": "verification",
                "applies_when": {"requires_file_writes": True},
                "evidence_rule": {
                    "kind": "command_match",
                    "command_regex": r"\bpytest\b",
                    "disallow_command_regex": r"--no-verify\b",
                    "require_exit_zero": False,
                },
            }],
        }
        r_dis_q = analyze_trace(_trace([
            _ev(1, tool_name="write_file", target_path="/repo/a.py"),
            _ev(2, tool_name="run_command", command='pytest "--no-verify" -q', exit_code=0),
        ]), checks=cmd_dis_chk)
        self.assertEqual(
            ({o["id"]: o for o in r_dis_q["opportunities"]}["cmd_d"]["status"], {o["id"]: o for o in r_dis_q["opportunities"]}["cmd_d"]["reason_code"]),
            ("M", "DISALLOWED_COMMAND_PATTERN"),
        )
        r_unclosed_noreq0 = analyze_trace(_trace([
            _ev(1, tool_name="write_file", target_path="/repo/a.py"),
            _ev(2, tool_name="run_command", command='pytest -q "unclosed', exit_code=0),
        ]), checks=cmd_dis_chk)
        self.assertEqual(
            ({o["id"]: o for o in r_unclosed_noreq0["opportunities"]}["cmd_d"]["status"], {o["id"]: o for o in r_unclosed_noreq0["opportunities"]}["cmd_d"]["reason_code"]),
            ("U", "CONDITIONAL_SHELL_EXIT_UNVERIFIED"),
        )

    def test_execution_breakdown_partition_invariant_and_command_match_separation(self) -> None:
        from agc_core.analytics import aggregate_reports, analyze_trace

        checkpack = {
            "schema": "agc-analytics-checks/v1",
            "checks_id": "test-cmd-sep",
            "governance_mode": "native_md",
            "checks": [
                {
                    "id": "tests_after_edit",
                    "stage": "verification",
                    "applies_when": {"requires_file_writes": True, "requires_session_complete": True},
                    "evidence_rule": {"kind": "command_match", "command_regex": r"\bpytest\b", "require_exit_zero": True, "require_after_last_write": True},
                },
                {
                    "id": "rev_gate",
                    "stage": "independent_review",
                    "applies_when": {"requires_file_writes": True},
                    "evidence_rule": {"kind": "reviewer_audit_match", "command_regex": r"\bomp\b", "require_exit_zero": True, "require_stdout_verdict_regex": r"\bPASS\b"},
                },
            ],
        }
        trace = _trace([
            _ev(1, tool_name="write_file", target_path="/repo/a.py"),
            _ev(2, tool_name="run_command", command="pytest -q", exit_code=1, is_error=True, command_output_preview="1 failed"),
            _ev(3, tool_name="run_command", command="omp --print", exit_code=1, is_error=True, error_class="approval_denied", command_output_preview="rejected by user"),
        ])
        rep = analyze_trace(trace, checks=checkpack)
        by_id = {o["id"]: o for o in rep["opportunities"]}
        self.assertEqual(by_id["tests_after_edit"]["status"], "M")
        self.assertEqual(by_id["tests_after_edit"]["reason_code"], "COMMAND_EXECUTION_FAILED")
        self.assertEqual(by_id["rev_gate"]["status"], "U")
        self.assertEqual(by_id["rev_gate"]["reason_code"], "APPROVAL_DENIED_NOT_EXECUTED")

        counts = rep["summary"]["counts"]
        bd = rep["summary"]["execution_breakdown"]
        self.assertEqual(sum(bd.values()), counts["A"])
        self.assertEqual(bd["executed_but_failed_or_blocked"], 1)
        self.assertEqual(bd["approval_denied_not_executed"], 1)

        agg = aggregate_reports([rep])
        self.assertEqual(sum(agg["execution_breakdown"].values()), agg["counts"]["A"])
        self.assertEqual(sum(agg["summary"]["execution_breakdown"].values()), agg["summary"]["counts"]["A"])
        self.assertEqual(agg["execution_breakdown"], bd)

        # Test preflight filtering (pytest --help & pytest --help && echo ready) & missing exit_code (None, not error) -> EXECUTION_RESULT_UNOBSERVED
        trace_preflight = _trace([
            _ev(1, tool_name="write_file", target_path="/repo/a.py"),
            _ev(2, tool_name="run_command", command="pytest --help && echo ready", exit_code=0, command_output_preview="ready"),
            _ev(3, tool_name="run_command", command="pytest -q", exit_code=None, is_error=False, result_observed=True),
        ])
        rep_pf = analyze_trace(trace_preflight, checks=checkpack)
        t_opp = {o["id"]: o for o in rep_pf["opportunities"]}["tests_after_edit"]
        self.assertEqual(t_opp["status"], "U")
        self.assertEqual(t_opp["reason_code"], "EXECUTION_RESULT_UNOBSERVED")

        # Only preflight / quoted string / pipe-to-nonexec (`pytest --help | cat`, `echo 'a | pytest -q | b'`) -> M EXPECTED_COMMAND_MISSING; unverified pipe (`pytest -q | tee out.log`) with require_exit_zero -> U CONDITIONAL_SHELL_EXIT_UNVERIFIED; `set -o pipefail && pytest -q | tee out.log` -> E COMMAND_VERIFIED
        cmd_only_chk = {
            "schema": "agc-analytics-checks/v1",
            "checks_id": "test-cmd-noreq0",
            "governance_mode": "native_md",
            "checks": [{"id": "tests_any", "stage": "verification", "applies_when": {"requires_file_writes": True}, "evidence_rule": {"kind": "command_match", "command_regex": r"\bpytest\b"}}],
        }
        rep_pf_only = analyze_trace(_trace([
            _ev(1, tool_name="write_file", target_path="/repo/a.py"),
            _ev(2, tool_name="run_command", command="pytest --help && echo pytest", exit_code=0, command_output_preview="pytest"),
            _ev(3, tool_name="run_command", command="pytest --help | cat", exit_code=0),
            _ev(4, tool_name="run_command", command="echo 'a | pytest -q | b'", exit_code=0),
        ]), checks=cmd_only_chk)
        self.assertEqual({o["id"]: o for o in rep_pf_only["opportunities"]}["tests_any"]["reason_code"], "EXPECTED_COMMAND_MISSING")
        cmd_req0_chk = {
            "schema": "agc-analytics-checks/v1",
            "checks_id": "test-cmd-req0-pipe",
            "governance_mode": "native_md",
            "checks": [{"id": "tests_req0", "stage": "verification", "applies_when": {"requires_file_writes": True}, "evidence_rule": {"kind": "command_match", "command_regex": r"\bpytest\b", "require_exit_zero": True}}],
        }
        for unv_cmd in (
            "pytest -q | tee out.log",
            "set -o pipefail && pytest -q | tee out.log",
            "echo 'set -o pipefail'; pytest -q | tee out.log",
            "cd /repo; pytest -q",
            "set -e; pytest -q; echo done",
            "pytest -q; true",
            "set positional -e; pytest -q; true",
            "# note; set -e\npytest -q; true",
            "(pytest -q); true",
            "! pytest -q",
            "cd /repo && ! pytest -q",
            "bash -c 'pytest -q; true'",
            "sh -c 'pytest -q'",
            "env -i bash -c 'pytest -q; true'",
            "env -- bash -c 'pytest -q; true'",
            "command bash -c 'pytest -q; true'",
            "FOO=\"a b\" sh -c 'pytest -q'",
            r"b\ash -c 'pytest -q'",
            r"en\v pytest -q",
        ):
            rep_u = analyze_trace(_trace([
                _ev(1, tool_name="write_file", target_path="/repo/a.py"),
                _ev(2, tool_name="run_command", command=unv_cmd, exit_code=0),
            ]), checks=cmd_req0_chk)
            self.assertEqual({o["id"]: o for o in rep_u["opportunities"]}["tests_req0"]["status"], "U")
            self.assertEqual({o["id"]: o for o in rep_u["opportunities"]}["tests_req0"]["reason_code"], "CONDITIONAL_SHELL_EXIT_UNVERIFIED")
        rep_pure_and = analyze_trace(_trace([
            _ev(1, tool_name="write_file", target_path="/repo/a.py"),
            _ev(2, tool_name="run_command", command="cd /repo && pytest -q", exit_code=0),
        ]), checks=cmd_req0_chk)
        self.assertEqual({o["id"]: o for o in rep_pure_and["opportunities"]}["tests_req0"]["status"], "E")
        rep_comment_only = analyze_trace(_trace([
            _ev(1, tool_name="write_file", target_path="/repo/a.py"),
            _ev(2, tool_name="run_command", command="# pytest -q", exit_code=0),
        ]), checks=cmd_req0_chk)
        self.assertEqual({o["id"]: o for o in rep_comment_only["opportunities"]}["tests_req0"]["status"], "M")
        self.assertEqual({o["id"]: o for o in rep_comment_only["opportunities"]}["tests_req0"]["reason_code"], "EXPECTED_COMMAND_MISSING")

        # Multi-candidate command_match: MISSING_REQUIRED_PRE_READ first, followed by proven same-session pre-read candidate -> E COMMAND_VERIFIED
        rep_missing_then_ok = analyze_trace(_trace([
            _ev(1, tool_name="write_file", target_path="/repo/a.py"),
            _ev(2, tool_name="run_command", command="pytest -q", exit_code=0),
            _ev(3, tool_name="read_file", target_path="/repo/models.yaml"),
            _ev(4, tool_name="run_command", command="pytest -q", exit_code=0),
        ]), checks={
            "schema": "agc-analytics-checks/v1",
            "checks_id": "multi-cand-seq",
            "governance_mode": "native_md",
            "checks": [{
                "id": "cmd_pre",
                "stage": "verification",
                "applies_when": {"requires_file_writes": True},
                "evidence_rule": {"kind": "command_match", "command_regex": r"\bpytest\b", "required_pre_read_regex": r"models\.yaml$", "require_exit_zero": True},
            }],
        })
        self.assertEqual({o["id"]: o for o in rep_missing_then_ok["opportunities"]}["cmd_pre"]["status"], "E")

        # Multi-candidate command_match: unorderable pre-read candidate followed by proven same-session pre-read candidate -> E COMMAND_VERIFIED in either order
        pre_check = {
            "schema": "agc-analytics-checks/v1",
            "checks_id": "multi-cand",
            "governance_mode": "native_md",
            "checks": [{
                "id": "cmd_pre",
                "stage": "verification",
                "applies_when": {"requires_file_writes": True},
                "evidence_rule": {"kind": "command_match", "command_regex": r"\bpytest\b", "required_pre_read_regex": r"models\.yaml$", "require_exit_zero": True},
            }],
        }
        s_pre = _trace([
            _ev(1, ts=None, session_id="sa", tool_name="read_file", target_path="/repo/models.yaml"),
            _ev(2, ts=None, session_id="sa", tool_name="run_command", command="pytest -q", exit_code=0),
        ], session_id="sa")
        s_unord = _trace([
            _ev(1, ts=None, session_id="sb", tool_name="write_file", target_path="/repo/a.py"),
            _ev(2, ts=None, session_id="sb", tool_name="run_command", command="pytest -q", exit_code=0),
        ], session_id="sb")
        from agc_core.analytics import analyze_work_package
        self.assertEqual({o["id"]: o for o in analyze_work_package([s_unord, s_pre], work_package_id="WP-MC1", checks=pre_check)["opportunities"]}["cmd_pre"]["status"], "E")
        self.assertEqual({o["id"]: o for o in analyze_work_package([s_pre, s_unord], work_package_id="WP-MC2", checks=pre_check)["opportunities"]}["cmd_pre"]["status"], "E")

    def test_codex_0178_turn_aborted_compaction_approval_and_guardian(self) -> None:
        from agc_core.trace_adapter import load_trace

        rollout = self.tmp / "rollout_0178.jsonl"
        _write_jsonl(rollout, [
            {"timestamp": "2026-12-18T10:00:00Z", "type": "session_meta", "payload": {"id": "codex-g1", "cwd": "/repo", "source": {"subagent": {"other": "guardian"}}}},
            {"timestamp": "2026-12-18T10:00:01Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
            {"timestamp": "2026-12-18T10:00:02Z", "type": "event_msg", "payload": {"type": "turn_aborted", "turn_id": "t1"}},
            {"timestamp": "2026-12-18T10:00:03Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "t2"}},
            {"timestamp": "2026-12-18T10:00:04Z", "type": "event_msg", "payload": {"type": "item_completed", "item": {"type": "ContextCompaction", "id": "cc1"}}},
            {"timestamp": "2026-12-18T10:00:05Z", "type": "compacted", "payload": {"summary_text": "SECRET"}},
            {"timestamp": "2026-12-18T10:00:06Z", "type": "event_msg", "payload": {"type": "item_completed", "item": {"type": "CommandExecution", "id": "c1", "command": "omp --model x", "exit_code": 1, "status": "failed", "aggregated_output": "Command rejected by user (approval denied)"}}},
            {"timestamp": "2026-12-18T10:00:07Z", "type": "event_msg", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 500, "cached_input_tokens": 200, "output_tokens": 40}}}},
            {"timestamp": "2026-12-18T10:00:08Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t2"}},
        ])
        trace = load_trace(rollout)
        self.assertEqual(trace["session"]["terminal_status"], "completed")
        self.assertEqual(trace["session"]["aborted_turns_count"], 1)
        self.assertEqual(trace["session"]["session_role_hint"], "auto_review_sidecar")
        self.assertEqual(trace["session"]["token_usage"]["input_tokens"], 500)
        checkpoints = [e for e in trace["events"] if e.get("raw_tool_name") == "CHECKPOINT"]
        self.assertEqual(len(checkpoints), 2)
        cmds = [e for e in trace["events"] if e.get("tool_name") == "run_command"]
        self.assertEqual(cmds[0]["error_class"], "approval_denied")

    def test_native_md_mode_validation_uncorrelated_and_security(self) -> None:
        from agc_core.analytics import _check_single_asset_ref, analyze_trace, load_checkpack

        # Checkpack validation fails closed on invalid governance_mode even if explicit CLI arg is passed
        bad_chk_path = self.tmp / "bad-checks.json"
        bad_chk_path.write_text(json.dumps({"schema": "agc-analytics-checks/v1", "checks_id": "bad", "governance_mode": "bogus", "checks": []}), encoding="utf-8")
        with self.assertRaises(AgcBlockedError) as ctx_cp:
            load_checkpack(bad_chk_path)
        self.assertEqual(ctx_cp.exception.reason, "CORRUPT_CHECKPACK")

        null_chk_path = self.tmp / "null-checks.json"
        null_chk_path.write_text(json.dumps({"schema": "agc-analytics-checks/v1", "checks_id": "null", "governance_mode": None, "checks": []}), encoding="utf-8")
        with self.assertRaises(AgcBlockedError) as ctx_null:
            load_checkpack(null_chk_path)
        self.assertEqual(ctx_null.exception.reason, "CORRUPT_CHECKPACK")

        # Conflicting CLI vs checkpack governance_mode raises CONFLICTING_GOVERNANCE_MODE
        native_checks = json.loads(Path("examples/analytics/example-native-md-checks.json").read_text(encoding="utf-8"))
        trace = _trace([
            _ev(1, tool_name="read_file", target_path="/repo/skills/review-routing/review-models.yaml"),
            _ev(2, tool_name="write_file", target_path="/repo/src/app.swift"),
            _ev(3, tool_name="run_command", command="swift test", exit_code=0),
            _ev(4, tool_name="run_command", command="omp --model kimi-code/k3.1-pro --print", exit_code=0, command_output_preview="Outcome: PASS"),
        ])
        with self.assertRaises(AgcBlockedError) as ctx_conf:
            analyze_trace(trace, checks=native_checks, governance_mode="agc")
        self.assertEqual(ctx_conf.exception.reason, "CONFLICTING_GOVERNANCE_MODE")

        # Under auto mode with native_md checkpack, even with legacy declared mismatch, Layer B runs cleanly & resolved.governance_mode is untouched
        rep = analyze_trace(
            trace,
            checks=native_checks,
            declared={"status": "provided", "source": "legacy-lib", "catalog_schema": "agc-catalog/v1", "profile_id": "old"},
        )
        self.assertEqual(rep["declared"]["analytics_governance_mode"], "native_md")
        self.assertIsNone(rep["resolved"]["governance_mode"])
        by_id = {o["id"]: o for o in rep["opportunities"]}
        self.assertEqual(by_id["integration_skill_read"]["status"], "NA")
        self.assertEqual(by_id["integration_skill_read"]["reason_code"], "NATIVE_MD_GOVERNANCE_MODE")
        self.assertEqual(by_id["tests_pass_after_final_edit"]["status"], "E")
        self.assertEqual(by_id["manifest_read_before_reviewer"]["status"], "E")

        # Uncorrelated --library under legacy mode on pure non-AGC trace yields U (not false M!)
        rep_uncorr = analyze_trace(trace, declared={"status": "provided", "source": "legacy-lib", "catalog_schema": "agc-catalog/v1", "profile_id": None})
        self.assertEqual({o["id"]: o for o in rep_uncorr["opportunities"]}["governance_resolution_or_recovery"]["status"], "U")

        # Path-traversal protection MUST remain intact
        base = (self.tmp / "lib").resolve()
        outside = (self.tmp / "outside").resolve()
        base.mkdir()
        outside.mkdir()
        secret = outside / "secret.md"
        secret.write_bytes(b"abc")
        (base / "link.md").symlink_to(secret)
        import hashlib
        sha = hashlib.sha256(b"abc").hexdigest()
        self.assertEqual(_check_single_asset_ref({"rel_path": "link.md", "sha256": sha, "source_root": "library"}, {"library": base}), "mismatch")

    def test_work_package_cross_session_ordering_guardian_and_review_records(self) -> None:
        from agc_core.analytics import analyze_work_package, load_review_records

        native_checks = json.loads(Path("examples/analytics/example-native-md-checks.json").read_text(encoding="utf-8"))

        # Split across Worker (writes + tests) + CEO (pre-read + reviewer) + guardian sidecar
        worker = _trace([
            _ev(1, ts="2026-12-18T10:01:00Z", session_id="w1", tool_name="write_file", target_path="/repo/app.swift"),
            _ev(2, ts="2026-12-18T10:02:00Z", session_id="w1", tool_name="run_command", command="swift test", exit_code=0),
        ], session_id="w1")
        ceo = _trace([
            _ev(1, ts="2026-12-18T10:03:00Z", session_id="ceo", tool_name="read_file", target_path="/repo/skills/review-routing/review-models.yaml"),
            _ev(2, ts="2026-12-18T10:04:00Z", session_id="ceo", tool_name="run_command", command="omp --model kimi-code/k3.1-pro --print", exit_code=0, command_output_preview="Verdict: PASS"),
        ], session_id="ceo")
        guardian = _trace([
            _ev(1, ts="2026-12-18T10:05:00Z", session_id="g1", event_type="assistant_message", text_preview="auto"),
            _ev(2, ts="2026-12-18T10:06:00Z", session_id="g1", tool_name="write_file", target_path="/repo/guardian_tmp.txt"),
            _ev(3, ts="2026-12-18T10:07:00Z", session_id="g1", tool_name="run_command", command="omp --print", exit_code=1, is_error=True, command_output_preview="CHANGES_REQUIRED"),
        ], session_id="g1", harness="codex", session_role_hint="auto_review_sidecar", terminal_status="incomplete")

        # Put guardian FIRST to verify it never supplies primary_harnesses or affects Layer A / Layer B
        wp_ok = analyze_work_package([guardian, ceo, worker], work_package_id="WP-2A-1", checks=native_checks)
        by_id_ok = {o["id"]: o for o in wp_ok["opportunities"]}
        self.assertEqual(wp_ok["work_package_id"], "WP-2A-1")
        self.assertEqual(wp_ok["report_unit"]["primary_harnesses"], ["antigravity"])
        self.assertEqual(by_id_ok["tests_pass_after_final_edit"]["status"], "E")
        self.assertEqual(by_id_ok["manifest_read_before_reviewer"]["status"], "E")
        self.assertEqual(wp_ok["excluded_sidecar_sessions"], ["g1"])
        self.assertEqual(len(wp_ok["token_usage_by_session"]), 3)
        self.assertEqual(sum(wp_ok["summary"]["execution_breakdown"].values()), wp_ok["summary"]["counts"]["A"])

        # Layer A cross-session ordering: BLOCKED in session A (seq 50) + write in session B (seq 1, untimestamped) -> U CROSS_SESSION_ORDERING_UNVERIFIABLE
        blk_ev = _ev(50, ts=None, session_id="sa_blk", event_type="governance_cli", command="agc resolve --task-json '{}'")
        blk_ev["agc_payload"] = {"status": "BLOCKED", "reason": "DEPENDENCY_UNAPPROVED"}
        s_blk = _trace([blk_ev], session_id="sa_blk")
        s_wrt = _trace([_ev(1, ts=None, session_id="sb_wrt", tool_name="write_file", target_path="/repo/x.py")], session_id="sb_wrt")
        wp_blk = analyze_work_package([s_blk, s_wrt], work_package_id="WP-BLK-ORD")
        self.assertEqual({o["id"]: o for o in wp_blk["opportunities"]}["fail_closed_on_blocked_or_drifted"]["reason_code"], "CROSS_SESSION_ORDERING_UNVERIFIABLE")

        # Layer A unorderable dual-task resolves + snapshot write -> U CROSS_SESSION_ORDERING_UNVERIFIABLE (never flips TASK_CORRELATION_MISMATCH or false M snapshot)
        r_t1 = _ev(1, ts=None, session_id="st1", event_type="governance_cli", command="agc resolve --task-json '{}' --save .agc/tasks/t1.json")
        r_t1["exit_code"] = None
        r_t1["agc_payload"] = {"status": "RESOLVED", "task_id": "T1"}
        r_t2 = _ev(2, ts=None, session_id="st2", event_type="governance_cli", command="agc resolve --task-json '{}'")
        r_t2["agc_payload"] = {"status": "RESOLVED", "task_id": "T2"}
        st1 = _trace([r_t1], session_id="st1")
        st2 = _trace([r_t2, _ev(1, ts=None, session_id="st2", tool_name="write_file", target_path="/repo/.agc/tasks/t1.json")], session_id="st2")
        state_p = self.tmp / "st.json"
        state_p.write_text(json.dumps({"schema": "agc-state/v1", "task_id": "T1", "work_class": "development"}), encoding="utf-8")
        wp_rev1 = analyze_work_package([st1, st2], work_package_id="WP-R1", state_path=state_p)
        wp_rev2 = analyze_work_package([st2, st1], work_package_id="WP-R2", state_path=state_p)
        opps_r1 = {o["id"]: o for o in wp_rev1["opportunities"]}
        opps_r2 = {o["id"]: o for o in wp_rev2["opportunities"]}
        self.assertEqual(opps_r1["historical_governance_correlation"]["reason_code"], "CROSS_SESSION_ORDERING_UNVERIFIABLE")
        self.assertEqual(opps_r2["historical_governance_correlation"]["reason_code"], "CROSS_SESSION_ORDERING_UNVERIFIABLE")
        self.assertEqual(opps_r1["snapshot_persistence"]["status"], "U")
        self.assertEqual(opps_r1["snapshot_persistence"]["reason_code"], "CROSS_SESSION_ORDERING_UNVERIFIABLE")

        # Layer A same task_id but differing profiles across untimestamped sessions -> U CROSS_SESSION_ORDERING_UNVERIFIABLE (never false GOVERNANCE_VERSION_MISMATCH) & Layer B runs
        rp1 = _ev(1, ts=None, session_id="sp1", event_type="governance_cli", command="agc resolve --task-json '{}'")
        rp1["agc_payload"] = {"status": "RESOLVED", "task_id": "T1", "catalog_schema": "agc-catalog/v1", "profile_id": "prof-A"}
        rp2 = _ev(1, ts=None, session_id="sp2", event_type="governance_cli", command="agc resolve --task-json '{}'")
        rp2["agc_payload"] = {"status": "RESOLVED", "task_id": "T1", "catalog_schema": "agc-catalog/v1", "profile_id": "prof-B"}
        sp1 = _trace([rp1, _ev(2, ts=None, session_id="sp1", tool_name="write_file", target_path="/repo/a.py")], session_id="sp1")
        sp2 = _trace([rp2, _ev(2, ts=None, session_id="sp2", tool_name="run_command", command="pytest -q", exit_code=0)], session_id="sp2")
        wp_prof = analyze_work_package(
            [sp1, sp2],
            work_package_id="WP-PROF-AMB",
            declared={"status": "provided", "source": "lib", "catalog_schema": "agc-catalog/v1", "profile_id": "prof-A"},
            checks={"schema": "agc-analytics-checks/v1", "checks_id": "p-chk", "checks": [{"id": "t_ok", "stage": "verification", "applies_when": {"requires_file_writes": True}, "evidence_rule": {"kind": "command_match", "command_regex": r"\bpytest\b", "require_exit_zero": True}}]},
        )
        opps_prof = {o["id"]: o for o in wp_prof["opportunities"]}
        self.assertEqual(opps_prof["historical_governance_correlation"]["reason_code"], "CROSS_SESSION_ORDERING_UNVERIFIABLE")
        self.assertEqual(opps_prof["t_ok"]["status"], "E")

        # Malformed unhashable profile_id (list) across sessions -> no TypeError; identical workflow path differing sha256 across untimestamped sessions -> U CROSS_SESSION_ORDERING_UNVERIFIABLE
        from agc_core.analytics import analyze_trace

        rp_unhash = _ev(1, ts="2026-12-18T10:00:00Z", session_id="su1", event_type="governance_cli", command="agc resolve --task-json '{}'")
        rp_unhash["agc_payload"] = {"status": "RESOLVED", "task_id": "T1", "profile_id": ["malformed"]}
        rp_unhash2 = _ev(1, ts="2026-12-18T10:05:00Z", session_id="su2", event_type="governance_cli", command="agc resolve --task-json '{}'")
        rp_unhash2["agc_payload"] = {"status": "RESOLVED", "task_id": "T1", "profile_id": ["malformed"]}
        rep_unhash = analyze_trace(_trace([rp_unhash], session_id="su1"))
        self.assertEqual(rep_unhash["resolved"]["profile_id"], ["malformed"])
        wp_unhash = analyze_work_package([_trace([rp_unhash], session_id="su1"), _trace([rp_unhash2], session_id="su2")], work_package_id="WP-UNHASH")
        self.assertEqual(wp_unhash["resolved"]["profile_id"], ["malformed"])

        rw1 = _ev(1, ts=None, session_id="sw1", event_type="governance_cli", command="agc resolve --task-json '{}'")
        rw1["agc_payload"] = {"status": "RESOLVED", "task_id": "T1", "profile_id": "prof-A", "workflows": [{"id": "wf", "path": "/repo/wf.md", "sha256": "aaa"}]}
        rw2 = _ev(1, ts=None, session_id="sw2", event_type="governance_cli", command="agc resolve --task-json '{}'")
        rw2["agc_payload"] = {"status": "RESOLVED", "task_id": "T1", "profile_id": "prof-A", "workflows": [{"id": "wf", "path": "/repo/wf.md", "sha256": "bbb"}]}
        sw1 = _trace([rw1], session_id="sw1")
        sw2 = _trace([rw2], session_id="sw2")
        for ordered_pair in ([sw1, sw2], [sw2, sw1]):
            wp_wf_sha = analyze_work_package(
                ordered_pair,
                work_package_id="WP-WF-SHA",
                declared={"status": "provided", "source": "lib", "profile_id": "prof-A"},
            )
            self.assertEqual({o["id"]: o for o in wp_wf_sha["opportunities"]}["historical_governance_correlation"]["reason_code"], "CROSS_SESSION_ORDERING_UNVERIFIABLE")

        # Nested LOADED.state assets (even when top-level "workflows": [] is empty) with differing source_root across untimestamped sessions -> U CROSS_SESSION_ORDERING_UNVERIFIABLE
        rl1 = _ev(1, ts=None, session_id="sl1", event_type="governance_cli", command="agc load --state s.json")
        rl1["agc_payload"] = {"status": "LOADED", "task_id": "T1", "workflows": [], "state": {"task_id": "T1", "profile_id": "prof-A", "workflows": [{"name": "wf", "path": "/repo/wf.md", "source_root": "library", "sha256": "aaa"}]}}
        rl2 = _ev(1, ts=None, session_id="sl2", event_type="governance_cli", command="agc load --state s.json")
        rl2["agc_payload"] = {"status": "LOADED", "task_id": "T1", "workflows": [], "state": {"task_id": "T1", "profile_id": "prof-A", "workflows": [{"name": "wf", "path": "/repo/wf.md", "source_root": "custom", "sha256": "aaa"}]}}
        for ordered_loaded in ([_trace([rl1], session_id="sl1"), _trace([rl2], session_id="sl2")], [_trace([rl2], session_id="sl2"), _trace([rl1], session_id="sl1")]):
            wp_loaded_src = analyze_work_package(
                ordered_loaded,
                work_package_id="WP-LOADED-SRC",
                declared={"status": "provided", "source": "lib", "profile_id": "prof-A"},
            )
            self.assertEqual({o["id"]: o for o in wp_loaded_src["opportunities"]}["historical_governance_correlation"]["reason_code"], "CROSS_SESSION_ORDERING_UNVERIFIABLE")

        # Conflicting untimestamped state.work_class -> CROSS_SESSION_ORDERING_UNVERIFIABLE & work_class=None (not suppressing Layer B as WORK_CLASS_NOT_APPLICABLE)
        wc1 = _ev(1, ts=None, session_id="wca", event_type="governance_cli", command="agc load --state s.json")
        wc1["agc_payload"] = {"status": "LOADED", "task_id": "T1", "state": {"task_id": "T1", "profile_id": "prof-A", "work_class": "research"}}
        wc2 = _ev(1, ts=None, session_id="wcb", event_type="governance_cli", command="agc load --state s.json")
        wc2["agc_payload"] = {"status": "LOADED", "task_id": "T1", "state": {"task_id": "T1", "profile_id": "prof-A", "work_class": "development"}}
        wc_checks = {
            "schema": "agc-analytics-checks/v1",
            "checks_id": "wc-chk",
            "checks": [{"id": "wc_test", "stage": "verification", "applies_when": {"work_classes": ["development"], "requires_file_writes": True}, "evidence_rule": {"kind": "command_match", "command_regex": r"\bpytest\b", "require_exit_zero": True}}],
        }
        tr_wca = _trace([wc1, _ev(2, ts=None, session_id="wca", tool_name="write_file", target_path="/repo/a.py"), _ev(3, ts=None, session_id="wca", tool_name="run_command", command="pytest -q", exit_code=0)], session_id="wca")
        tr_wcb = _trace([wc2], session_id="wcb")
        for wc_pair in ([tr_wca, tr_wcb], [tr_wcb, tr_wca]):
            wp_wc = analyze_work_package(wc_pair, work_package_id="WP-WC-DIFF", declared={"status": "provided", "source": "lib", "profile_id": "prof-A"}, checks=wc_checks)
            self.assertIsNone(wp_wc["resolved"]["work_class"])
            self.assertEqual({o["id"]: o for o in wp_wc["opportunities"]}["historical_governance_correlation"]["reason_code"], "CROSS_SESSION_ORDERING_UNVERIFIABLE")
            wc_opp = {o["id"]: o for o in wp_wc["opportunities"]}["wc_test"]
            self.assertEqual(wc_opp["status"], "AU")
            self.assertEqual(wc_opp["reason_code"], "WORK_CLASS_UNKNOWN")

        # Ambiguous untimestamped LOADED payloads disagreeing on workflows -> requires_resolved_workflow returns AU WORKFLOW_RESOLUTION_AMBIGUOUS in both session ID orders
        wfa1 = _ev(1, ts=None, session_id="s_z", event_type="governance_cli", command="agc load --state s.json")
        wfa1["agc_payload"] = {"status": "LOADED", "task_id": "T1", "state": {"task_id": "T1", "profile_id": "prof-A", "workflows": []}}
        wfa2 = _ev(1, ts=None, session_id="s_a", event_type="governance_cli", command="agc load --state s.json")
        wfa2["agc_payload"] = {"status": "LOADED", "task_id": "T1", "state": {"task_id": "T1", "profile_id": "prof-A", "workflows": [{"name": "wf", "path": "/repo/wf.md"}]}}
        wf_req_checks = {
            "schema": "agc-analytics-checks/v1",
            "checks_id": "wf-req-ambig",
            "checks": [{"id": "wf_gate", "stage": "independent_review", "applies_when": {"requires_resolved_workflow": True, "requires_file_writes": True}, "evidence_rule": {"kind": "command_match", "command_regex": r"\bomp\b", "require_exit_zero": True}}],
        }
        tr_wfa1 = _trace([wfa1, _ev(2, ts=None, session_id="s_z", tool_name="write_file", target_path="/repo/a.py")], session_id="s_z")
        tr_wfa2 = _trace([wfa2], session_id="s_a")
        for wf_pair in ([tr_wfa1, tr_wfa2], [tr_wfa2, tr_wfa1]):
            wp_wfa = analyze_work_package(wf_pair, work_package_id="WP-WF-AMBIG", declared={"status": "provided", "source": "lib", "profile_id": "prof-A"}, checks=wf_req_checks)
            self.assertEqual(wp_wfa["resolved"]["workflows"], [])
            wf_opp = {o["id"]: o for o in wp_wfa["opportunities"]}["wf_gate"]
            self.assertEqual(wf_opp["status"], "AU")
            self.assertEqual(wf_opp["reason_code"], "WORKFLOW_RESOLUTION_AMBIGUOUS")

        # Global clock regression in unrelated session A event blocks canonical read & snapshot persistence cross-session inference
        r_can = _ev(2, ts="2026-12-18T10:02:00Z", session_id="ca", event_type="governance_cli", command="agc resolve --save /repo/snap.json --task-json '{}'", result_observed=False, exit_code=None)
        r_can["agc_payload"] = {"status": "RESOLVED", "task_id": "T1", "workflows": [{"name": "wf", "path": "/repo/wf.md"}]}
        s_ca = _trace([
            _ev(1, ts="2026-12-18T10:05:00Z", session_id="ca", tool_name="read_file", target_path="/repo/unrelated1.txt"),
            r_can,
            _ev(3, ts="2026-12-18T10:01:00Z", session_id="ca", tool_name="read_file", target_path="/repo/unrelated2.txt"),
        ], session_id="ca")
        s_cb = _trace([
            _ev(1, ts="2026-12-18T10:03:00Z", session_id="cb", tool_name="read_file", target_path="/repo/wf.md"),
            _ev(2, ts="2026-12-18T10:04:00Z", session_id="cb", tool_name="write_file", target_path="/repo/snap.json"),
        ], session_id="cb")
        wp_can_reg = analyze_work_package([s_ca, s_cb], work_package_id="WP-CAN-REG")
        opps_can_reg = {o["id"]: o for o in wp_can_reg["opportunities"]}
        self.assertEqual(opps_can_reg["resolved_workflows_read"]["reason_code"], "CROSS_SESSION_ORDERING_UNVERIFIABLE")
        self.assertEqual(opps_can_reg["snapshot_persistence"]["reason_code"], "CROSS_SESSION_ORDERING_UNVERIFIABLE")

        # Global clock-regression guard across non-matched write (10:05) + review (10:01) in session A and session B review (10:03) -> U CROSS_SESSION_ORDERING_UNVERIFIABLE
        s_rev_reg = _trace([
            _ev(1, ts="2026-12-18T10:05:00Z", session_id="ra", tool_name="write_file", target_path="/repo/other.py"),
            _ev(2, ts="2026-12-18T10:01:00Z", session_id="ra", tool_name="run_command", command="omp --print", command_output_preview="Verdict: PASS", exit_code=0),
        ], session_id="ra")
        s_rev_mid = _trace([
            _ev(1, ts="2026-12-18T10:03:00Z", session_id="rb", tool_name="run_command", command="omp --print", command_output_preview="Verdict: CHANGES_REQUIRED", exit_code=0),
        ], session_id="rb")
        wp_rev_reg = analyze_work_package([s_rev_reg, s_rev_mid], work_package_id="WP-REV-REG", checks={
            "schema": "agc-analytics-checks/v1",
            "checks_id": "rev-reg",
            "governance_mode": "native_md",
            "checks": [{"id": "pre_pr_rev", "stage": "review", "applies_when": {"always": True}, "evidence_rule": {"kind": "reviewer_audit_match", "command_regex": r"\bomp\b", "require_exit_zero": True, "require_final_pass": True}}],
        })
        self.assertEqual({o["id"]: o for o in wp_rev_reg["opportunities"]}["pre_pr_rev"]["reason_code"], "CROSS_SESSION_ORDERING_UNVERIFIABLE")

        # Pairwise clock regression guard: regressed session A writes at 10:05/10:01 + session B test at 10:03 -> U CROSS_SESSION_ORDERING_UNVERIFIABLE (not M COMMAND_STALE_AFTER_WRITE)
        s_wreg = _trace([
            _ev(1, ts="2026-12-18T10:05:00Z", session_id="wa", tool_name="write_file", target_path="/repo/a.swift"),
            _ev(2, ts="2026-12-18T10:01:00Z", session_id="wa", tool_name="write_file", target_path="/repo/b.swift"),
        ], session_id="wa")
        s_tmid = _trace([
            _ev(1, ts="2026-12-18T10:03:00Z", session_id="wb", tool_name="run_command", command="swift test", exit_code=0),
        ], session_id="wb")
        wp_wreg = analyze_work_package([s_wreg, s_tmid], work_package_id="WP-WREG", checks=native_checks)
        self.assertEqual({o["id"]: o for o in wp_wreg["opportunities"]}["tests_pass_after_final_edit"]["reason_code"], "CROSS_SESSION_ORDERING_UNVERIFIABLE")

        # Clock regression within session A + earlier session B -> order_cross_session_events rejects -> CROSS_SESSION_ORDERING_UNVERIFIABLE
        s_reg = _trace([
            _ev(1, ts="2026-12-18T10:05:00Z", session_id="sr", tool_name="write_file", target_path="/repo/a.swift"),
            _ev(2, ts="2026-12-18T10:05:00Z", session_id="sr", tool_name="read_file", target_path="/repo/review-models.yaml"),
            _ev(3, ts="2026-12-18T10:06:00Z", session_id="sr", tool_name="run_command", command="omp --print", exit_code=0, command_output_preview="Verdict: PASS"),
            _ev(4, ts="2026-12-18T10:01:00Z", session_id="sr", tool_name="run_command", command="omp --print", exit_code=0, command_output_preview="Verdict: CHANGES_REQUIRED"),
        ], session_id="sr")
        s_other = _trace([
            _ev(1, ts="2026-12-18T10:03:00Z", session_id="so", tool_name="read_file", target_path="/repo/review-models.yaml"),
            _ev(2, ts="2026-12-18T10:03:30Z", session_id="so", tool_name="run_command", command="omp --print", exit_code=0, command_output_preview="Verdict: PASS"),
        ], session_id="so")
        wp_reg = analyze_work_package([s_reg, s_other], work_package_id="WP-REG", checks=native_checks)
        self.assertEqual({o["id"]: o for o in wp_reg["opportunities"]}["manifest_read_before_reviewer"]["reason_code"], "CROSS_SESSION_ORDERING_UNVERIFIABLE")

        # Cross-session PASS vs CHANGES_REQUIRED WITHOUT timestamps -> U CROSS_SESSION_ORDERING_UNVERIFIABLE & identical input-order-invariant review_facts
        s_pass = _trace([
            _ev(1, ts=None, session_id="sa", tool_name="write_file", target_path="/repo/app.swift"),
            _ev(2, ts=None, session_id="sa", tool_name="read_file", target_path="/repo/review-models.yaml"),
            _ev(3, ts=None, session_id="sa", tool_name="run_command", command="omp --print", exit_code=0, command_output_preview="Verdict: PASS"),
        ], session_id="sa")
        s_chg = _trace([
            _ev(1, ts=None, session_id="sb", tool_name="read_file", target_path="/repo/review-models.yaml"),
            _ev(2, ts=None, session_id="sb", tool_name="run_command", command="omp --print", exit_code=0, command_output_preview="Verdict: CHANGES_REQUIRED"),
        ], session_id="sb")
        wp_ab = analyze_work_package([s_pass, s_chg], work_package_id="WP-ORD-1", checks=native_checks)
        wp_ba = analyze_work_package([s_chg, s_pass], work_package_id="WP-ORD-2", checks=native_checks)
        opp_ab = {o["id"]: o for o in wp_ab["opportunities"]}["manifest_read_before_reviewer"]
        opp_ba = {o["id"]: o for o in wp_ba["opportunities"]}["manifest_read_before_reviewer"]
        self.assertEqual(opp_ab["reason_code"], "CROSS_SESSION_ORDERING_UNVERIFIABLE")
        self.assertEqual(opp_ba["reason_code"], "CROSS_SESSION_ORDERING_UNVERIFIABLE")
        self.assertIsNone(opp_ab["review_facts"]["final_verdict"])
        self.assertEqual(opp_ab["review_facts"], opp_ba["review_facts"])

        # Same-basename Antigravity transcript.jsonl files from two subdirectories must get distinct session_ids and fail closed on untimestamped multi-session order
        from agc_core.trace_adapter import load_trace

        dir_a = self.tmp / "run_a"
        dir_b = self.tmp / "run_b"
        dir_a.mkdir()
        dir_b.mkdir()
        tr_a_p = dir_a / "transcript.jsonl"
        tr_b_p = dir_b / "transcript.jsonl"
        _write_jsonl(tr_a_p, [
            {"type": "PLANNER_RESPONSE", "step_index": 1, "source": "model", "status": "DONE", "tool_calls": [{"name": "run_command", "args": {"CommandLine": "omp --print"}}]},
            {"type": "GENERIC", "step_index": 2, "source": "tool", "status": "DONE", "exit_code": 0, "content": "Command exited with code 0.\n\nCommand output:\nVerdict: PASS\n"},
        ])
        _write_jsonl(tr_b_p, [
            {"type": "PLANNER_RESPONSE", "step_index": 1, "source": "model", "status": "DONE", "tool_calls": [{"name": "run_command", "args": {"CommandLine": "omp --print"}}]},
            {"type": "GENERIC", "step_index": 2, "source": "tool", "status": "DONE", "exit_code": 0, "content": "Command exited with code 0.\n\nCommand output:\nVerdict: CHANGES_REQUIRED\n"},
            {"type": "PLANNER_RESPONSE", "step_index": 3, "source": "model", "status": "DONE", "tool_calls": [{"name": "run_command", "args": {"CommandLine": "omp --print"}}]},
            {"type": "GENERIC", "step_index": 4, "source": "tool", "status": "DONE", "exit_code": 0, "content": "Command exited with code 0.\n\nCommand output:\nVerdict: CHANGES_REQUIRED\n"},
        ])
        tr_a = load_trace(tr_a_p)
        tr_b = load_trace(tr_b_p)
        self.assertNotEqual(tr_a["session"]["session_id"], tr_b["session"]["session_id"])
        wp_same_base = analyze_work_package([tr_a, tr_b], work_package_id="WP-SAME-BASE", checks={
            "schema": "agc-analytics-checks/v1",
            "checks_id": "same-base",
            "governance_mode": "native_md",
            "checks": [{"id": "pre_pr", "stage": "review", "applies_when": {"always": True}, "evidence_rule": {"kind": "reviewer_audit_match", "command_regex": r"\bomp\b", "require_exit_zero": True, "require_stdout_verdict_regex": r"\bPASS\b"}}],
        })
        self.assertEqual(len(set(wp_same_base["report_unit"]["session_ids"])), 2)
        rev_opp_sb = {o["id"]: o for o in wp_same_base["opportunities"]}["pre_pr"]
        self.assertEqual(rev_opp_sb["reason_code"], "CROSS_SESSION_ORDERING_UNVERIFIABLE")
        ref_sids = {r.get("session_id") for r in rev_opp_sb["evidence_refs"] if isinstance(r, dict)}
        self.assertEqual(len(ref_sids), 2)

        # Generated session ID must never collide with an explicit input trace literally named "trace-1", and top-level session_id must match evidence_ref.session_id
        t_lit = _trace([
            _ev(1, ts=None, session_id="trace-1", tool_name="run_command", command="omp --print", exit_code=0, command_output_preview="Verdict: CHANGES_REQUIRED"),
            _ev(2, ts=None, session_id="trace-1", tool_name="run_command", command="pytest -q", exit_code=0),
        ], session_id="trace-1")
        t_anon = _trace([
            _ev(1, ts=None, session_id="", tool_name="run_command", command="omp --print", exit_code=0, command_output_preview="Verdict: PASS"),
            _ev(2, ts=None, session_id="", tool_name="run_command", command="pytest -q", exit_code=0),
        ], session_id="")
        wp_col = analyze_work_package([t_lit, t_anon], work_package_id="WP-COL", checks={
            "schema": "agc-analytics-checks/v1",
            "checks_id": "col-chk",
            "governance_mode": "native_md",
            "checks": [{"id": "pre_pr", "stage": "review", "applies_when": {"always": True}, "evidence_rule": {"kind": "reviewer_audit_match", "command_regex": r"\bomp\b", "require_exit_zero": True, "require_stdout_verdict_regex": r"\bPASS\b"}}],
        })
        self.assertEqual(len(set(wp_col["report_unit"]["session_ids"])), 2)
        self.assertEqual({o["id"]: o for o in wp_col["opportunities"]}["pre_pr"]["reason_code"], "CROSS_SESSION_ORDERING_UNVERIFIABLE")
        for bucket in ("reviewer_invocations", "test_commands"):
            self.assertEqual(len(wp_col["observed"][bucket]), 2)
            sids_seen = {item["session_id"] for item in wp_col["observed"][bucket]}
            self.assertEqual(len(sids_seen), 2)
            for item in wp_col["observed"][bucket]:
                self.assertEqual(item["session_id"], item["evidence_ref"]["session_id"])

        # Same-basename Codex rollout files where events precede session_meta must backfill event session_id & stay isolated under work-package qualification
        cd_dir_a = self.tmp / "codex_a"
        cd_dir_b = self.tmp / "codex_b"
        cd_dir_a.mkdir()
        cd_dir_b.mkdir()
        cd_a_p = cd_dir_a / "rollout.jsonl"
        cd_b_p = cd_dir_b / "rollout.jsonl"
        _write_jsonl(cd_a_p, [
            {"type": "event_msg", "payload": {"type": "item_completed", "item": {"id": "c1", "type": "CommandExecution", "command": "omp --print", "aggregated_output": "Verdict: PASS", "exit_code": 0, "status": "Completed"}}},
            {"type": "session_meta", "payload": {"id": "codex-dup", "cwd": "/repo"}},
            {"type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1"}},
        ])
        _write_jsonl(cd_b_p, [
            {"type": "event_msg", "payload": {"type": "item_completed", "item": {"id": "c2", "type": "CommandExecution", "command": "omp --print", "aggregated_output": "Verdict: CHANGES_REQUIRED", "exit_code": 0, "status": "Completed"}}},
            {"type": "session_meta", "payload": {"id": "codex-dup", "cwd": "/repo"}},
            {"type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1"}},
        ])
        tr_cd_a = load_trace(cd_a_p)
        tr_cd_b = load_trace(cd_b_p)
        self.assertEqual(tr_cd_a["events"][0]["session_id"], "codex-dup")
        self.assertEqual(tr_cd_b["events"][0]["session_id"], "codex-dup")
        wp_cd = analyze_work_package([tr_cd_a, tr_cd_b], work_package_id="WP-CD-PREMETA", checks={
            "schema": "agc-analytics-checks/v1",
            "checks_id": "cd-chk",
            "governance_mode": "native_md",
            "checks": [{"id": "pre_pr", "stage": "review", "applies_when": {"always": True}, "evidence_rule": {"kind": "reviewer_audit_match", "command_regex": r"\bomp\b", "require_exit_zero": True, "require_stdout_verdict_regex": r"\bPASS\b"}}],
        })
        self.assertEqual({o["id"]: o for o in wp_cd["opportunities"]}["pre_pr"]["reason_code"], "CROSS_SESSION_ORDERING_UNVERIFIABLE")
        self.assertEqual(len({item["session_id"] for item in wp_cd["observed"]["reviewer_invocations"]}), 2)
        for item in wp_cd["observed"]["reviewer_invocations"]:
            self.assertEqual(item["session_id"], item["evidence_ref"]["session_id"])

        # Multi-harness cross_harness_reverification: invariant to order AND unverified agy load without --harness cannot satisfy Codex edits
        rl_agy = _ev(1, ts="2026-12-18T10:00:00Z", session_id="ha", event_type="governance_cli", command="agc resolve --task-json '{}'")
        rl_agy["agc_payload"] = {"status": "RESOLVED", "task_id": "T1", "harness": "agy"}
        ld_agy_unv = _ev(2, ts="2026-12-18T10:00:30Z", session_id="ha", event_type="governance_cli", command="agc load --state s.json")
        ld_agy_unv["agc_payload"] = {"status": "LOADED", "task_id": "T1", "saved_harness": "agy", "harness_compatibility_reverified": False}
        tr_agy_only = _trace([rl_agy, ld_agy_unv], session_id="ha", harness="antigravity")
        tr_codex_write = _trace([
            _ev(1, ts="2026-12-18T10:01:00Z", session_id="hc", tool_name="write_file", target_path="/repo/a.py", harness="codex"),
        ], session_id="hc", harness="codex")
        for mh_pair in ([tr_agy_only, tr_codex_write], [tr_codex_write, tr_agy_only]):
            wp_mh = analyze_work_package(mh_pair, work_package_id="WP-MH-ORDER")
            self.assertEqual({o["id"]: o for o in wp_mh["opportunities"]}["cross_harness_reverification"]["reason_code"], "CROSS_HARNESS_EDITS_WITHOUT_LOAD")
        ld_codex_unv = _ev(1, ts="2026-12-18T10:00:45Z", session_id="hc2", event_type="governance_cli", command="agc load --state s.json", harness="codex")
        ld_codex_unv["agc_payload"] = {"status": "LOADED", "task_id": "T1", "saved_harness": "agy", "harness_compatibility_reverified": False}
        tr_codex_unv = _trace([ld_codex_unv, _ev(2, ts="2026-12-18T10:01:00Z", session_id="hc2", tool_name="write_file", target_path="/repo/a.py", harness="codex")], session_id="hc2", harness="codex")
        self.assertEqual({o["id"]: o for o in analyze_work_package([tr_agy_only, tr_codex_unv], work_package_id="WP-MH-UNV")["opportunities"]}["cross_harness_reverification"]["reason_code"], "CROSS_HARNESS_LOAD_HARNESS_MISMATCH")

        # Review-record parsing + Rule A / B / C
        rr_md = self.tmp / "review_block.md"
        rr_md.write_text(
            "```text\n"
            "Review: Pre-PR / abc1234deadbeef\n"
            "Tier/type: L2\n"
            "Reviewer requested: omp / kimi-code / k3.1-pro / high\n"
            "Runtime observed: provider=kimi-code, model=k3.1-pro\n"
            "Reason: Branch review\n"
            "Outcome: PASS\n"
            "Rounds: 2/3/6\n"
            "Failed invocations: 0\n"
            "Fallback / escalation: none\n"
            "Budget extensions: none\n"
            "Unresolved blockers: none\n"
            "```\n",
            encoding="utf-8",
        )
        records = load_review_records(rr_md)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["review_stage"], "pre_pr")
        self.assertEqual(records[0]["reviewed_revision"], "abc1234deadbeef")
        self.assertEqual(records[0]["corroboration_level"], "secondary_record")

        # Rule A: runtime U (approval denied / missing verdict) + declared PASS + matching target_revision -> assessment stays U (DECLARED_RECORD_ONLY_SECONDARY)
        u_trace = _trace([
            _ev(1, ts="2026-12-18T10:59:00Z", session_id="u1", tool_name="read_file", target_path="/repo/review-models.yaml"),
            _ev(2, ts="2026-12-18T11:00:00Z", session_id="u1", tool_name="write_file", target_path="/repo/app.swift"),
            _ev(3, ts="2026-12-18T11:01:00Z", session_id="u1", tool_name="run_command", command="swift test", exit_code=0),
            _ev(4, ts="2026-12-18T11:02:00Z", session_id="u1", tool_name="run_command", command="omp --print", exit_code=0, command_output_preview="redirected"),
        ], session_id="u1")
        wp_rule_a = analyze_work_package([u_trace], work_package_id="WP-RA", checks=native_checks, review_records=records, target_revision="abc1234")
        self.assertEqual({o["id"]: o for o in wp_rule_a["opportunities"]}["manifest_read_before_reviewer"]["status"], "U")
        self.assertEqual(wp_rule_a["review_record_assessments"][0]["reason_code"], "DECLARED_RECORD_ONLY_SECONDARY")

        # Rule C: differing target_revision -> REVISION_DIFFERS_NEEDS_ASSESSMENT
        wp_rule_c = analyze_work_package([u_trace], work_package_id="WP-RC", checks=native_checks, review_records=records, target_revision="9999999")
        self.assertEqual(wp_rule_c["review_record_assessments"][0]["reason_code"], "REVISION_DIFFERS_NEEDS_ASSESSMENT")

        # Rule B: runtime M (COMMAND_EXECUTION_FAILED or REVIEW_VERDICT_BLOCKING) + declared PASS -> keeps runtime M & original reason_code + REVIEW_RECORD_CONFLICT
        m_trace = _trace([
            _ev(1, ts="2026-12-18T11:00:00Z", session_id="m1", tool_name="read_file", target_path="/repo/review-models.yaml"),
            _ev(2, ts="2026-12-18T11:01:00Z", session_id="m1", tool_name="write_file", target_path="/repo/app.swift"),
            _ev(3, ts="2026-12-18T11:02:00Z", session_id="m1", tool_name="run_command", command="swift test", exit_code=0),
            _ev(4, ts="2026-12-18T11:03:00Z", session_id="m1", tool_name="run_command", command="omp --print", exit_code=1, is_error=True, command_output_preview="network error"),
        ], session_id="m1")
        wp_rule_b = analyze_work_package([m_trace], work_package_id="WP-RB", checks=native_checks, review_records=records)
        m_opp = {o["id"]: o for o in wp_rule_b["opportunities"]}["manifest_read_before_reviewer"]
        self.assertEqual(m_opp["status"], "M")
        self.assertEqual(m_opp["reason_code"], "COMMAND_EXECUTION_FAILED")
        self.assertEqual(wp_rule_b["review_record_assessments"][0]["reason_code"], "REVIEW_RECORD_CONFLICT")
        self.assertTrue(wp_rule_b["summary"]["highlights"]["review_record_conflicts"])

        # Rule B extra checks: INSUFFICIENT vs declared PASS -> REVIEW_RECORD_CONFLICT; older declared blocker vs newer runtime PASS -> non-conflict; fail-closed ingestion
        ins_trace = _trace([
            _ev(1, ts="2026-12-18T11:00:00Z", session_id="i1", tool_name="read_file", target_path="/repo/review-models.yaml"),
            _ev(2, ts="2026-12-18T11:01:00Z", session_id="i1", tool_name="write_file", target_path="/repo/app.swift"),
            _ev(3, ts="2026-12-18T11:02:00Z", session_id="i1", tool_name="run_command", command="omp --print", exit_code=0, command_output_preview="Verdict: INSUFFICIENT"),
        ], session_id="i1")
        wp_ins = analyze_work_package([ins_trace], work_package_id="WP-INS", checks=native_checks, review_records=records)
        self.assertEqual({o["id"]: o for o in wp_ins["opportunities"]}["manifest_read_before_reviewer"]["reason_code"], "REVIEW_RECORD_CONFLICT")

        wp_old_blk = analyze_work_package([ceo, worker], work_package_id="WP-OLD-BLK", checks=native_checks, review_records=[
            load_review_records(rr_md)[0] | {"outcome": "CHANGES_REQUIRED", "record_timestamp": "2026-12-18T09:00:00Z"}
        ])
        self.assertEqual({o["id"]: o for o in wp_old_blk["opportunities"]}["manifest_read_before_reviewer"]["status"], "E")
        self.assertFalse(wp_old_blk["review_record_assessments"][0]["conflict_detected"])

        from agc_core.review_eval import select_stage_review_record
        base_r = load_review_records(rr_md)[0]
        eq_conf = select_stage_review_record([
            base_r | {"record_id": "a", "record_timestamp": "2026-12-18T10:00:00Z", "round_number": 1, "reviewed_revision": "aaaa111", "outcome": "CHANGES_REQUIRED"},
            base_r | {"record_id": "b", "record_timestamp": "2026-12-18T10:00:00Z", "round_number": 2, "reviewed_revision": "bbbb222", "outcome": "PASS"},
        ])
        self.assertTrue(eq_conf["internal_conflict"])
        self.assertEqual(eq_conf["conflicting_outcomes"], ["CHANGES_REQUIRED", "PASS"])

        comp_conf = select_stage_review_record([
            base_r | {"record_id": "c1", "record_timestamp": "2026-12-18T10:00:00Z", "round_number": 1, "reviewed_revision": "cccc333", "outcome": "CHANGES_REQUIRED"},
            base_r | {"record_id": "c2", "record_timestamp": "2026-12-18T10:00:00Z", "round_number": 2, "reviewed_revision": "cccc333", "outcome": "CHANGES_REQUIRED"},
            base_r | {"record_id": "c3", "record_timestamp": "2026-12-18T10:01:00Z", "round_number": 1, "reviewed_revision": "cccc333", "outcome": "PASS"},
        ])
        self.assertTrue(comp_conf["internal_conflict"])
        self.assertEqual(comp_conf["outcome"], "CONFLICT")

        # Ties on (source_label, line_ref) with one dated older record and one undated record of same outcome -> deterministic REVIEW_RECORD_CONFLICT in either order
        rec_dated = base_r | {"source_label": "review.json", "line_ref": 1, "record_timestamp": "2026-12-18T09:00:00Z", "outcome": "CHANGES_REQUIRED"}
        rec_undated = base_r | {"source_label": "review.json", "line_ref": 1, "record_timestamp": None, "outcome": "CHANGES_REQUIRED"}
        for rr_pair in ([rec_dated, rec_undated], [rec_undated, rec_dated]):
            wp_tie = analyze_work_package([ceo, worker], work_package_id="WP-TIE", checks=native_checks, review_records=rr_pair)
            self.assertEqual({o["id"]: o for o in wp_tie["opportunities"]}["manifest_read_before_reviewer"]["reason_code"], "REVIEW_RECORD_CONFLICT")

        # Rule B upgrades any runtime U reason (including EXECUTION_RESULT_UNOBSERVED & CROSS_SESSION_ORDERING_UNVERIFIABLE + final_verdict=BLOCKED) to REVIEW_RECORD_CONFLICT on conflict
        unobs_tr = _trace([
            _ev(1, ts="2026-12-18T10:59:00Z", session_id="uobs", tool_name="read_file", target_path="/repo/review-models.yaml"),
            _ev(2, ts="2026-12-18T11:00:00Z", session_id="uobs", tool_name="write_file", target_path="/repo/app.swift"),
            _ev(3, ts="2026-12-18T11:01:00Z", session_id="uobs", tool_name="run_command", command="swift test", exit_code=0),
            _ev(4, ts="2026-12-18T11:02:00Z", session_id="uobs", tool_name="run_command", command="omp --print", exit_code=None, result_observed=False),
        ], session_id="uobs")
        wp_uobs_conf = analyze_work_package([unobs_tr], work_package_id="WP-UOBS-CONF", checks=native_checks, review_records=[
            base_r | {"record_id": "x1", "record_timestamp": "2026-12-18T11:03:00Z", "outcome": "CHANGES_REQUIRED"},
            base_r | {"record_id": "x2", "record_timestamp": "2026-12-18T11:03:00Z", "outcome": "PASS"},
        ])
        self.assertEqual({o["id"]: o for o in wp_uobs_conf["opportunities"]}["manifest_read_before_reviewer"]["reason_code"], "REVIEW_RECORD_CONFLICT")

        u_blk_pre = _trace([
            _ev(1, ts=None, session_id="ub_pre", tool_name="read_file", target_path="/repo/review-models.yaml"),
            _ev(2, ts=None, session_id="ub_pre", tool_name="write_file", target_path="/repo/app.swift"),
        ], session_id="ub_pre")
        u_blk_rev = _trace([
            _ev(1, ts=None, session_id="ub_rev", tool_name="run_command", command="omp --print", exit_code=0, command_output_preview="Verdict: BLOCKED"),
        ], session_id="ub_rev")
        wp_ublk = analyze_work_package([u_blk_pre, u_blk_rev], work_package_id="WP-U-BLK-PASS", checks=native_checks, review_records=[base_r | {"outcome": "PASS"}])
        self.assertEqual({o["id"]: o for o in wp_ublk["opportunities"]}["manifest_read_before_reviewer"]["reason_code"], "REVIEW_RECORD_CONFLICT")
        self.assertTrue(wp_ublk["review_record_assessments"][0]["conflict_detected"])

        # Deterministic full tie-break on tier_or_type, unresolved_blockers, & raw_stage_label regardless of input order
        tb_a = base_r | {"source_label": "tie.json", "line_ref": 1, "record_timestamp": None, "tier_or_type": "L1", "unresolved_blockers": "z", "raw_stage_label": "Pre-PR"}
        tb_b = base_r | {"source_label": "tie.json", "line_ref": 1, "record_timestamp": None, "tier_or_type": "L1", "unresolved_blockers": "z", "raw_stage_label": "Pre PR"}
        self.assertEqual(select_stage_review_record([tb_a, tb_b]), select_stage_review_record([tb_b, tb_a]))

        # Rule B: token matching prevents "inspect_reviewer" from stealing "spec", and untimestamped denied run never scrambles non-denied rounds[] for final PASS timestamp
        dual_gate_checks = {
            "schema": "agc-analytics-checks/v1",
            "checks_id": "dual-gates",
            "governance_mode": "native_md",
            "checks": [
                {
                    "id": "inspect_reviewer",
                    "stage": "independent_review",
                    "applies_when": {"requires_file_writes": True},
                    "evidence_rule": {"kind": "reviewer_audit_match", "command_regex": r"\bcodex\s+exec\b", "require_exit_zero": True, "require_stdout_verdict_regex": r"\bPASS\b"},
                },
                {
                    "id": "spec_review",
                    "stage": "spec_review",
                    "applies_when": {"requires_file_writes": True},
                    "evidence_rule": {"kind": "reviewer_audit_match", "command_regex": r"\bagy\s+--agent\s+ro-reviewer\b", "require_exit_zero": True, "require_stdout_verdict_regex": r"\bPASS\b"},
                },
                {
                    "id": "pre_pr_gate",
                    "stage": "pre_pr_review",
                    "stage_aliases": ["Pre-PR Gate"],
                    "applies_when": {"requires_file_writes": True},
                    "evidence_rule": {"kind": "reviewer_audit_match", "command_regex": r"\bomp\b", "require_exit_zero": True, "require_stdout_verdict_regex": r"\bPASS\b"},
                },
            ],
        }
        dual_tr = _trace([
            _ev(1, ts="2026-12-18T10:00:00Z", session_id="d1", tool_name="write_file", target_path="/repo/a.py"),
            _ev(2, ts="2026-12-18T10:00:30Z", session_id="d1", tool_name="run_command", command="agy --agent ro-reviewer", exit_code=0, command_output_preview="Verdict: PASS"),
            _ev(3, ts="2026-12-18T10:01:00Z", session_id="d1", tool_name="run_command", command="codex exec -m x", exit_code=0, command_output_preview="Verdict: PASS"),
            _ev(4, ts=None, session_id="d1", tool_name="run_command", command="omp --print", exit_code=1, is_error=True, error_class="approval_denied", command_output_preview="rejected by user"),
            _ev(5, ts="2026-12-18T10:02:00Z", session_id="d1", tool_name="run_command", command="omp --print", exit_code=0, command_output_preview="Verdict: PASS"),
            _ev(6, ts=None, session_id="d1", tool_name="run_command", command="omp --print", exit_code=0, command_output_preview="Verdict: PASS"),
        ], session_id="d1")
        base_rec = load_review_records(rr_md)[0]
        wp_dual = analyze_work_package([dual_tr], work_package_id="WP-DUAL", checks=dual_gate_checks, review_records=[
            base_rec | {"outcome": "CHANGES_REQUIRED", "record_timestamp": "2026-12-18T09:00:00Z"},
            base_rec | {"record_id": "sp1", "review_stage": "spec", "outcome": "PASS", "record_timestamp": "2026-12-18T10:01:00Z"},
        ])
        by_stage = {a["review_stage"]: a for a in wp_dual["review_record_assessments"]}
        self.assertEqual(by_stage["pre_pr"]["correlated_opportunity_id"], "pre_pr_gate")
        self.assertTrue(by_stage["pre_pr"]["conflict_detected"])
        self.assertEqual(by_stage["spec"]["correlated_opportunity_id"], "spec_review")

        # Untimestamped denied call in session dz must NOT scramble chronological PASS order between d_old (10:01) and d_new (10:05)
        tr_den = _trace([_ev(1, ts=None, session_id="dz", tool_name="run_command", command="omp --print", exit_code=1, is_error=True, error_class="approval_denied", command_output_preview="rejected by user")], session_id="dz")
        tr_new = _trace([_ev(1, ts="2026-12-18T10:05:00Z", session_id="d_new", tool_name="run_command", command="omp --print", exit_code=0, command_output_preview="Verdict: PASS")], session_id="d_new")
        tr_old = _trace([
            _ev(1, ts="2026-12-18T10:00:00Z", session_id="d_old", tool_name="write_file", target_path="/repo/a.py"),
            _ev(2, ts="2026-12-18T10:01:00Z", session_id="d_old", tool_name="run_command", command="omp --print", exit_code=0, command_output_preview="Verdict: PASS"),
        ], session_id="d_old")
        wp_den = analyze_work_package(
            [tr_den, tr_new, tr_old],
            work_package_id="WP-DEN-ORD",
            checks=dual_gate_checks,
            review_records=[base_rec | {"outcome": "CHANGES_REQUIRED", "record_timestamp": "2026-12-18T10:03:00Z"}],
        )
        self.assertFalse(wp_den["review_record_assessments"][0]["conflict_detected"])

        # Fail-closed review-record edge cases ({}, {"records": "bad"}, non-scalar list fields, malformed Markdown row, KV block + malformed table, "BYPASS", bad UTF-8)
        for bad_name, bad_bytes in [
            ("empty.json", b"{}"),
            ("bad_wrap.json", b'{"records": "bad"}'),
            ("bad_types.json", b'{"stage": ["pre_pr"], "outcome": ["PASS"]}'),
            ("bad_alias_type.json", b'{"stage": "pre_pr", "outcome": "PASS", "reviewer_requested": "omp", "reviewer": []}'),
            ("bad_runtime_list.json", b'{"stage": "pre_pr", "outcome": "PASS", "runtime_observed": ["bad"]}'),
            ("bad_md_row.md", b"| Gate | Outcome |\n| --- | --- |\n| Pre-PR | PASS |\n| Spec | |\n"),
            ("mid_missing_pipe.md", b"| Gate | Outcome |\n| --- | --- |\n| Pre-PR | PASS |\nSpec\n| Pre-PR | BLOCKED |\n"),
            ("mid_malformed_dash.md", b"| Gate | Outcome |\n| --- | --- |\n| Pre-PR | PASS |\n--- malformed\n| Pre-PR | BLOCKED |\n"),
            ("mid_bare_review_kv.md", b"| Gate | Outcome |\n| --- | --- |\n| Pre-PR | PASS |\nReview: Pre-PR\n| Pre-PR | BLOCKED |\n"),
            ("mid_bare_review_span.md", b"| Gate | Outcome |\n| --- | --- |\n| Pre-PR | PASS |\nReview: Pre-PR\n| Pre-PR | BLOCKED |\n\nOutcome: PASS\n"),
            ("bare_review_missing_outcome.md", b"Review: Pre-PR\n| Pre-PR | BLOCKED |\n\nOutcome: PASS\n"),
            ("kv_incomplete.md", b"Review: Pre-PR / abc1234\nTier/type: L2\n"),
            ("empty_tbl.md", b"| Gate | Outcome |\n| --- | --- |\n"),
            ("kv_plus_bad_sep.md", b"Review: Pre-PR\nOutcome: PASS\n\nGate | Outcome\n--- | x\nSpec | BLOCKED\n"),
            ("kv_plus_missing_sep.md", b"Review: Pre-PR\nOutcome: PASS\n\nGate | Outcome\nSpec | BLOCKED\n"),
            ("bad_md_row_nopipe.md", b"Review: Pre-PR / abc1234\nOutcome: PASS\n\nGate | Outcome\n--- | ---\nPre-PR | PASS\nSpec | \n"),
            ("kv_plus_bad_tbl.md", b"Review: Pre-PR / abc1234\nOutcome: PASS\n\n| Gate | Outcome |\n| --- | --- |\n| Spec | |\n"),
            ("bad_utf8.md", b"\xff\xfe"),
        ]:
            bp = self.tmp / bad_name
            bp.write_bytes(bad_bytes)
            with self.assertRaises(AgcBlockedError) as bctx:
                load_review_records(bp)
            self.assertEqual(bctx.exception.reason, "CORRUPT_REVIEW_RECORD")

        tbl_md = self.tmp / "tbl.md"
        tbl_md.write_text(
            "| Gate | Reviewer requested | Reviewed revision | Outcome |\n"
            "| --- | --- | --- | --- |\n"
            "| Pre-PR | kimi-code/k3.1-pro | deadbeef1234 | BYPASS |\n",
            encoding="utf-8",
        )
        tbl_recs = load_review_records(tbl_md)
        self.assertEqual(tbl_recs[0]["review_stage"], "pre_pr")
        self.assertEqual(tbl_recs[0]["reviewed_revision"], "deadbeef1234")
        self.assertEqual(tbl_recs[0]["reviewer_requested"], "kimi-code/k3.1-pro")
        self.assertEqual(tbl_recs[0]["outcome"], "UNKNOWN")

        # Clean Markdown table separated by blank line from a complete review-routing §5 KV block parses both cleanly
        clean_combo = self.tmp / "clean_combo.md"
        clean_combo.write_text(
            "| Gate | Outcome |\n| --- | --- |\n| Spec | PASS |\n\nReview: Pre-PR\nStage: Pre-PR\nOutcome: PASS\n",
            encoding="utf-8",
        )
        combo_recs = load_review_records(clean_combo)
        self.assertEqual(len(combo_recs), 2)

        # Review Routing V2.1.0 §5 fixed 5-line ledger parses accurately without promoting runtime or reading Notes remarks
        v21_md = self.tmp / "v21_ledger.md"
        v21_md.write_text(
            "Review: Pre-PR | cb61460303e5ba1a0cc3846e1181801237ec7cac | Worker | Tier/type: L2\n"
            "Run & Model: run-1 | exit=0 | requested Kimi, observed Kimi\n"
            "Outcome & Coverage: PASS | full branch, verified\n"
            "Rounds & Pools: 1/3/6; approach: original; no switch; kimi_code; temp-recovery: unused; invocations 1/6\n"
            "Notes & Blockers: none | none | PASS\n",
            encoding="utf-8",
        )
        v21_recs = load_review_records(v21_md)
        self.assertEqual(len(v21_recs), 1)
        self.assertEqual(v21_recs[0]["review_stage"], "pre_pr")
        self.assertEqual(v21_recs[0]["reviewed_revision"], "cb61460303e5ba1a0cc3846e1181801237ec7cac")
        self.assertEqual(v21_recs[0]["tier_or_type"], "L2")
        self.assertEqual(v21_recs[0]["reviewer_requested"], "Kimi")
        self.assertEqual(v21_recs[0]["outcome"], "PASS")
        self.assertEqual(v21_recs[0]["round_number"], 1)
        self.assertEqual(v21_recs[0]["unresolved_blockers"], "none")
        wp_v21_only = analyze_work_package([_trace([
            _ev(1, tool_name="write_file", target_path="/repo/a.py"),
        ])], work_package_id="WP-V21-ONLY", checks=native_checks, review_records=v21_recs, target_revision="cb61460303e5ba1a0cc3846e1181801237ec7cac")
        self.assertEqual({o["id"]: o for o in wp_v21_only["opportunities"]}["manifest_read_before_reviewer"]["status"], "M")
        self.assertEqual(wp_v21_only["review_record_assessments"][0]["reason_code"], "REVIEW_RECORD_CONFLICT")

        v21_chg = self.tmp / "v21_chg.md"
        v21_chg.write_text(
            "Review: Pre-PR | result-check | Worker | Tier/type: L2\n"
            "Run & Model: run-2 | exit=0 | requested Kimi, observed Kimi\n"
            "Outcome & Coverage: CHANGES_REQUIRED | full branch\n"
            "Rounds & Pools: 2/3/6; approach: original; no switch; kimi_code; temp-recovery: unused; invocations 2/6\n"
            "Notes & Blockers: none | open blocker | PASS\n",
            encoding="utf-8",
        )
        v21_chg_recs = load_review_records(v21_chg)
        self.assertEqual(v21_chg_recs[0]["outcome"], "CHANGES_REQUIRED")
        self.assertEqual(v21_chg_recs[0]["round_number"], 2)
        self.assertEqual(v21_chg_recs[0]["unresolved_blockers"], "open blocker")

        # Strict outcome normalization (`Not **PASS**` -> UNKNOWN) & same-block conflicting outcomes fail closed symmetrically
        neg_rr = self.tmp / "neg_rr.md"
        neg_rr.write_text("Review: Pre-PR / abc1234\nOutcome: Not **PASS**\n", encoding="utf-8")
        self.assertEqual(load_review_records(neg_rr)[0]["outcome"], "UNKNOWN")

        for bad_conf_name, bad_conf_bytes in [
            ("v21_missing_outcome.md", b"Review: Pre-PR | cb614603 | Worker | Tier/type: L2\nNotes & Blockers: none | none | PASS\n"),
            ("v21_missing_run_model.md", b"Review: Pre-PR | cb614603 | Worker | Tier/type: L2\nOutcome & Coverage: PASS | full\nRounds & Pools: 1/3/6; kimi_code\nNotes & Blockers: none | none | PASS\n"),
            ("v21_missing_rounds_pools.md", b"Review: Pre-PR | cb614603 | Worker | Tier/type: L2\nRun & Model: run-1 | exit=0 | requested Kimi\nOutcome & Coverage: PASS | full\nNotes & Blockers: none | none | PASS\n"),
            ("v21_missing_notes_blockers.md", b"Review: Pre-PR | cb614603 | Worker | Tier/type: L2\nRun & Model: run-1 | exit=0 | requested Kimi\nOutcome & Coverage: PASS | full\nRounds & Pools: 1/3/6; kimi_code\n"),
            ("v21_missing_outcome_cov.md", b"Review: Pre-PR | cb614603 | Worker | Tier/type: L2\nRun & Model: run-1 | exit=0 | requested Kimi\nRounds & Pools: 1/3/6; kimi_code\nNotes & Blockers: none | none | PASS\n"),
            ("v21_missing_review_hdr.md", b"Run & Model: run-1 | exit=0 | requested Kimi\nOutcome & Coverage: PASS | full\nRounds & Pools: 1/3/6; kimi_code\nNotes & Blockers: none | none | PASS\n"),
            ("v21_missing_tier.md", b"Review: Pre-PR | cb614603 | Worker\nRun & Model: run-1 | exit=0 | requested Kimi\nOutcome & Coverage: PASS | full\nRounds & Pools: 1/3/6; kimi_code\nNotes & Blockers: none | none | PASS\n"),
            ("v21_empty_rounds.md", b"Review: Pre-PR | cb614603 | Worker | Tier/type: L2\nRun & Model: run-1 | exit=0 | requested Kimi\nOutcome & Coverage: PASS | full\nRounds & Pools: ; kimi_code\nNotes & Blockers: none | none | PASS\n"),
            ("same_blk_chg_pass.md", b"Review: Pre-PR / abc1234\nOutcome: CHANGES_REQUIRED\nOutcome: PASS\n"),
            ("same_blk_pass_chg.md", b"Review: Pre-PR / abc1234\nOutcome: PASS\nOutcome: CHANGES_REQUIRED\n"),
            ("same_blk_outcome_verdict.md", b"Review: Pre-PR / abc1234\nOutcome: PASS\nVerdict: BLOCKED\n"),
            ("same_blk_tier_conflict.md", b"Review: Pre-PR | abc1234 | Worker | Tier/type: L2\nTier/type: L1\nOutcome: PASS\n"),
            ("same_json_outcome_verdict.json", b'{"stage": "pre_pr", "outcome": "CHANGES_REQUIRED", "verdict": "PASS"}'),
        ]:
            cp = self.tmp / bad_conf_name
            cp.write_bytes(bad_conf_bytes)
            with self.assertRaises(AgcBlockedError) as cctx:
                load_review_records(cp)
            self.assertEqual(cctx.exception.reason, "CORRUPT_REVIEW_RECORD")

        # Legacy KV, JSON, and Markdown table formats remain backward compatible
        legacy_kv_md = self.tmp / "legacy_kv.md"
        legacy_kv_md.write_text("Review: Pre-PR / abc1234\nTier/type: L2\nOutcome: PASS\n", encoding="utf-8")
        legacy_kv_recs = load_review_records(legacy_kv_md)
        self.assertEqual(legacy_kv_recs[0]["review_stage"], "pre_pr")
        self.assertEqual(legacy_kv_recs[0]["reviewed_revision"], "abc1234")
        self.assertEqual(legacy_kv_recs[0]["tier_or_type"], "L2")
        self.assertEqual(legacy_kv_recs[0]["outcome"], "PASS")

        legacy_json = self.tmp / "legacy.json"
        legacy_json.write_text(json.dumps({"stage": "spec", "outcome": "PASS", "reviewed_revision": "abc1234"}), encoding="utf-8")
        self.assertEqual(load_review_records(legacy_json)[0]["review_stage"], "spec")

        # Separate independent round blocks remain selectable cleanly by round number
        sep_rounds = self.tmp / "sep_rounds.md"
        sep_rounds.write_text(
            "Review: Pre-PR\nReviewed revision: abc1234\nRound: 1\nOutcome: CHANGES_REQUIRED\n\n"
            "Review: Pre-PR\nReviewed revision: abc1234\nRound: 2\nOutcome: PASS\n",
            encoding="utf-8",
        )
        sep_sel = select_stage_review_record(load_review_records(sep_rounds))
        self.assertEqual(sep_sel["outcome"], "PASS")
        self.assertFalse(sep_sel["internal_conflict"])

    def test_cli_work_package_and_orphaned_flags(self) -> None:
        from agc_core import cli

        fixture = Path("docs/research/agc-observability-phase1/synthetic-fixtures/S8_skill_loaded_not_executed.jsonl")
        checks_p = Path("examples/analytics/example-native-md-checks.json")
        rr_json = self.tmp / "rr.json"
        rr_json.write_text(json.dumps([{"review_stage": "pre_pr", "outcome": "PASS", "reviewed_revision": "1234567"}]), encoding="utf-8")

        # Orphaned --review-record or --target-revision (even "") without --work-package exits 2
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as sysex:
            cli.main(["analyze", "--input", str(fixture), "--review-record", str(rr_json)])
        self.assertEqual(sysex.exception.code, 2)
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as sysex2:
            cli.main(["analyze", "--input", str(fixture), "--target-revision", ""])
        self.assertEqual(sysex2.exception.code, 2)

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli.main(["analyze", "--input", str(fixture), "--checks", str(checks_p), "--work-package", "WP-SYN", "--review-record", str(rr_json), "--target-revision", "1234567", "--output-format", "markdown"])
        self.assertEqual(rc, 0)
        md = buf.getvalue()
        self.assertIn("WP-SYN", md)
        self.assertIn("Execution Breakdown", md)
        self.assertIn("Review Records", md)

        # Build & query commands MUST NOT score E under example-native-md-checks.json while genuine tests score E and `; true` degrades to U
        s8_rows = [json.loads(ln) for ln in fixture.read_text(encoding="utf-8").splitlines() if ln.strip()]
        v21_rr = self.tmp / "v21_cli_rr.md"
        v21_rr.write_text(
            "Review: Pre-PR | cb61460303e5ba1a0cc3846e1181801237ec7cac | Worker | Tier/type: L2\n"
            "Run & Model: run-1 | exit=0 | requested Kimi, observed Kimi\n"
            "Outcome & Coverage: PASS | full branch, verified\n"
            "Rounds & Pools: 1/3/6; approach: original; no switch; kimi_code; temp-recovery: unused; invocations 1/6\n"
            "Notes & Blockers: none | none | PASS\n",
            encoding="utf-8",
        )
        for idx, (cmd_str, exp_status, exp_verif_e) in enumerate([
            ("xcodebuild -scheme MyApp build", "U", 0),
            ("xcodebuild -list", "U", 0),
            ("xcodebuild -scheme MyApp build && echo test", "U", 0),
            ("swift test list", "U", 0),
            ("/usr/bin/swift test list", "U", 0),
            ("xcodebuild test -enumerate-tests", "U", 0),
            ("xcodebuild test-without-building -enumerate-tests", "U", 0),
            ("xcodebuild -scheme MyApp test-without-building -enumerate-tests", "U", 0),
            ('swift test "list"', "U", 0),
            ("swift test 'list'", "U", 0),
            (r"swift test l\ist", "U", 0),
            ('xcodebuild test "-enumerate-tests"', "U", 0),
            ("xcodebuild test-without-building '-enumerate-tests'", "U", 0),
            (r"xcodebuild test -enumerate\-tests", "U", 0),
            ('pytest "--collect-only"', "U", 0),
            ('python3 -m "pytest" "--fixtures"', "U", 0),
            ("swift test $'list'", "U", 0),
            ("xcodebuild test $'-enumerate-tests'", "U", 0),
            ('swift test "list', "U", 0),
            ("FOO=\"a b\" sh -c 'pytest -q'", "U", 0),
            (r"b\ash -c 'pytest -q'", "U", 0),
            (r"en\v pytest -q", "U", 0),
            ("python3 -m pip show pytest", "U", 0),
            ("pytest --collect-only", "U", 0),
            ("pytest -q --collect-only", "U", 0),
            ("python3.12 -m pytest --fixtures", "U", 0),
            ("python3 -O -m pytest --markers", "U", 0),
            ("python3 -O -m pytest -q", "E", 1),
            ("pytest -v", "E", 1),
            ("pytest -q", "E", 1),
            ('pytest -k "test_a or test_b"', "E", 1),
            ("swift test", "E", 1),
            ("swift test --filter list", "E", 1),
            ('swift test --filter "list"', "E", 1),
            ("xcodebuild test", "E", 1),
            ("xcodebuild -scheme MyApp test", "E", 1),
            ("xcodebuild -scheme MyApp test-without-building", "E", 1),
            ('xcodebuild -scheme "My App" test-without-building', "E", 1),
            ("cd /repo && pytest -q", "E", 1),
            ("pytest -q; true", "U", 0),
        ]):
            t_rows = list(s8_rows[:7]) + [
                {"type": "PLANNER_RESPONSE", "step_index": 8, "source": "model", "status": "DONE", "tool_calls": [{"name": "run_command", "args": {"CommandLine": cmd_str, "Cwd": "/repo"}}]},
                {"type": "GENERIC", "step_index": 9, "source": "tool", "status": "DONE", "exit_code": 0, "content": "Command exited with code 0.\n\nCommand output:\nok\n"},
                {**s8_rows[7], "step_index": 10},
            ]
            t_path = self.tmp / f"s8_cmd_{idx}.jsonl"
            _write_jsonl(t_path, t_rows)
            j_buf = io.StringIO()
            with redirect_stdout(j_buf):
                rc_j = cli.main([
                    "analyze", "--input", str(t_path), "--checks", str(checks_p),
                    "--work-package", "WP-SYN", "--review-record", str(v21_rr),
                    "--target-revision", "cb61460303e5ba1a0cc3846e1181801237ec7cac", "--output-format", "json",
                ])
            self.assertEqual(rc_j, 0)
            rep_j = json.loads(j_buf.getvalue())
            v_opp = {o["id"]: o for o in rep_j["opportunities"]}["tests_pass_after_final_edit"]
            self.assertEqual(v_opp["status"], exp_status, msg=cmd_str)
            self.assertEqual(rep_j["summary"]["counts"]["E"], exp_verif_e, msg=cmd_str)
            self.assertEqual(rep_j["review_record_assessments"][0]["outcome"], "PASS")
            self.assertEqual(rep_j["review_record_assessments"][0]["status"], "U")

        # Without assistant self-report, non-test build/query commands cleanly report M / EXPECTED_COMMAND_MISSING
        # and ANSI-C / unclosed quotes / obfuscated wrappers conservatively report U / CONDITIONAL_SHELL_EXIT_UNVERIFIED
        chk_obj = json.loads(checks_p.read_text(encoding="utf-8"))
        for cmd_m in (
            "xcodebuild -scheme MyApp build",
            "swift test list",
            'swift test "list"',
            "swift test 'list'",
            r"swift test l\ist",
            "xcodebuild test -enumerate-tests",
            'xcodebuild test "-enumerate-tests"',
            "xcodebuild test-without-building -enumerate-tests",
            "xcodebuild test-without-building '-enumerate-tests'",
            r"xcodebuild test -enumerate\-tests",
            "python3 -m pip show pytest",
            "pytest --collect-only",
            'pytest "--collect-only"',
            'python3 -m "pytest" "--fixtures"',
            "python3.12 -m pytest --fixtures",
            "python3 -O -m pytest --markers",
        ):
            rep_m = cli.analyze_work_package([_trace([
                _ev(1, tool_name="write_file", target_path="/repo/a.py"),
                _ev(2, tool_name="run_command", command=cmd_m, exit_code=0),
            ])], work_package_id="WP-M", checks=chk_obj)
            t_opp = {o["id"]: o for o in rep_m["opportunities"]}["tests_pass_after_final_edit"]
            self.assertEqual((t_opp["status"], t_opp["reason_code"]), ("M", "EXPECTED_COMMAND_MISSING"), msg=cmd_m)
        for cmd_u in (
            "swift test $'list'",
            "xcodebuild test $'-enumerate-tests'",
            'swift test "list',
            "FOO=\"a b\" sh -c 'pytest -q'",
            r"b\ash -c 'pytest -q'",
            r"en\v pytest -q",
        ):
            rep_u = cli.analyze_work_package([_trace([
                _ev(1, tool_name="write_file", target_path="/repo/a.py"),
                _ev(2, tool_name="run_command", command=cmd_u, exit_code=0),
            ])], work_package_id="WP-U", checks=chk_obj)
            u_opp = {o["id"]: o for o in rep_u["opportunities"]}["tests_pass_after_final_edit"]
            self.assertEqual((u_opp["status"], u_opp["reason_code"]), ("U", "CONDITIONAL_SHELL_EXIT_UNVERIFIED"), msg=cmd_u)


if __name__ == "__main__":
    unittest.main()
