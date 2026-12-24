"""Comprehensive tests for P2B-P03-STD threat-model-scoped reviewer gate (P0-3)."""
from __future__ import annotations

import json
from pathlib import Path
import re
import unittest

from agc_core import (
    CATEGORY_DIRECT,
    CATEGORY_MALFORMED,
    CATEGORY_NON_REVIEWER,
    CATEGORY_PREFLIGHT,
    CATEGORY_WRAPPER,
    analyze_trace,
    analyze_work_package,
    assess_reviewer_event,
    matches_disallowed_command,
    redact_payload,
)
from agc_core.review_eval import evaluate_reviewer_audit_sequence, extract_review_verdict

REPO_ROOT = Path(__file__).resolve().parent.parent
NATIVE_CHECKS = json.loads((REPO_ROOT / "examples/analytics/example-native-md-checks.json").read_text(encoding="utf-8"))
DEV_CHECKS = json.loads((REPO_ROOT / "examples/analytics/example-dev-checks.json").read_text(encoding="utf-8"))


def _ev(seq: int, *, ts: str | None = None, session_id: str = "s1", **kw) -> dict:
    base = {
        "seq": seq,
        "session_id": session_id,
        "event_type": kw.pop("event_type", "tool_call"),
        "tool_name": kw.pop("tool_name", "run_command"),
        "result_observed": kw.pop("result_observed", True),
        "exit_code": kw.pop("exit_code", 0),
        "is_error": kw.pop("is_error", False),
        "evidence_ref": {"session_id": session_id, "seq": seq},
    }
    if ts is not None:
        base["timestamp_utc"] = ts
    base.update(kw)
    return base


def _trace(events: list[dict], *, session_id: str = "s1", cwd: str | None = "/repo/wt1", token_usage: dict | None = None) -> dict:
    sess = {"session_id": session_id, "harness": "codex", "terminal_status": "completed", "has_truncated_output": False}
    if cwd is not None:
        sess["cwd"] = cwd
    if token_usage is not None:
        sess["token_usage"] = token_usage
    return {"schema": "agc-trace/v1", "session": sess, "source": {"format": "codex_rollout", "truncated_records": 0, "malformed_lines": 0}, "events": events}


def _rev_chk(*, disallow: str | None = r"codex\s+exec\s+-s\s+read-only", cmd_re: str | None = r"\b(?:omp|codex\s+(?:review|exec)|agy\s+--agent(?:=|\s+)\S+)\b", excl_re: str | None = None, verdict_re: str | None = r"\bPASS\b", profiles: list[str] | None = None, pre_read: str | None = None) -> dict:
    rule: dict = {"kind": "reviewer_audit_match", "require_exit_zero": True}
    if cmd_re is not None:
        rule["command_regex"] = cmd_re
    if disallow is not None:
        rule["disallow_command_regex"] = disallow
    if excl_re is not None:
        rule["exclude_command_regex"] = excl_re
    if verdict_re is not None:
        rule["require_stdout_verdict_regex"] = verdict_re
    if profiles is not None:
        rule["reviewer_profiles"] = profiles
    if pre_read is not None:
        rule["required_pre_read_regex"] = pre_read
    return {
        "schema": "agc-analytics-checks/v1",
        "checks_id": "p03-test",
        "governance_mode": "native_md",
        "checks": [{"id": "rev", "title": "Reviewer gate", "stage": "independent_review", "applies_when": {"always": True}, "evidence_rule": rule}],
    }


def _by_id(rep: dict) -> dict[str, dict]:
    return {o["id"]: o for o in rep["opportunities"]}


class TestReviewerGateAllowlist(unittest.TestCase):
    def test_direct_allowlist_positive_and_negative_controls(self) -> None:
        positives = [
            ({"command": "omp --print"}, "omp"),
            ({"command": 'omp -p "review"'}, "omp"),
            ({"command": "omp --config ~/.omp/review-overlay.yaml --print"}, "omp"),
            ({"command": "FOO=1 omp --print"}, "omp"),
            ({"command": "# header comment\nomp --print"}, "omp"),
            ({"command": "omp --print # trailing comment"}, "omp"),
            ({"direct_argv": ["omp", "--print"]}, "omp"),
            ({"direct_argv": ["/bin/zsh", "-lc", "omp --print"]}, "omp"),
            ({"command": 'agy --agent ro-reviewer -p "check"'}, "agy"),
            ({"command": 'agy --agent=security-audit --prompt="check"'}, "agy"),
            ({"command": "codex review --uncommitted"}, "codex"),
            ({"command": "codex exec --profile ro-reviewer --ephemeral"}, "codex"),
        ]
        for ev_in, tool in positives:
            ev = {**ev_in, "exit_code": 0, "result_observed": True, "command_output_preview": "Verdict: PASS"}
            a = assess_reviewer_event(ev, verdict_fn=extract_review_verdict)
            self.assertEqual((a.category, a.reviewer_tool, a.shell_unverified, a.executed, a.verdict_verified), (CATEGORY_DIRECT, tool, False, True, True), ev_in)

        # Custom reviewer_profiles rule override
        ev_sec = {"command": 'agy --agent security -p "check"', "exit_code": 0, "result_observed": True, "command_output_preview": "Verdict: PASS"}
        self.assertEqual(assess_reviewer_event(ev_sec, verdict_fn=extract_review_verdict).category, CATEGORY_NON_REVIEWER)
        a_sec = assess_reviewer_event(ev_sec, reviewer_profiles=frozenset({"security"}), verdict_fn=extract_review_verdict)
        self.assertEqual((a_sec.category, a_sec.reviewer_tool, a_sec.executed, a_sec.verdict_verified), (CATEGORY_DIRECT, "agy", True, True))

        negatives = [
            {"command": "omp"},
            {"command": 'agy --agent coder -p "x"'},
            {"command": 'agy --agent nonreviewer -p "x"'},
            {"command": 'agy --agent non-reviewer -p "x"'},
            {"command": 'agy --agent previewer -p "x"'},
            {"command": "agy --agent ro-reviewer"},
            {"command": 'agy --agent ro-reviewer --agent coder -p "x"'},
            {"command": 'codex exec -s read-only "review"'},
            {"command": 'codex exec --sandbox read-only "review"'},
            {"command": 'codex exec --sandbox=read-only "review"'},
            {"command": "codex exec --profile ro-reviewer --profile coder"},
            {"command": "codex exec -s workspace-write -s read-only --profile ro-reviewer"},
            {"command": 'echo "omp --print"'},
            {"command": 'time -p echo "omp --print"'},
        ]
        for ev_in in negatives:
            a = assess_reviewer_event({**ev_in, "exit_code": 0, "command_output_preview": "Verdict: PASS"}, verdict_fn=extract_review_verdict)
            self.assertEqual((a.category, a.attempt, a.executed, a.verdict_verified), (CATEGORY_NON_REVIEWER, False, False, False), ev_in)

    def test_preflight_filtering_and_post_dd_negative_control(self) -> None:
        preflights = [
            "omp usage",
            "omp models",
            "omp config",
            "omp --help",
            "omp -h",
            "omp --version",
            "omp -v",
            "agy usage",
            "agy agents",
            "agy --help",
            "agy --version",
            "codex --help",
            "codex review --help",
            "codex exec --help",
            "command -v omp && omp --version && omp --help",
        ]
        for cmd in preflights:
            a = assess_reviewer_event({"command": cmd, "exit_code": 0}, verdict_fn=extract_review_verdict)
            self.assertEqual((a.category, a.attempt, a.executed), (CATEGORY_PREFLIGHT, False, False), cmd)

        # Negative control: --help AFTER -- is NOT preflight and MUST trigger disallow_command_regex
        ev_post_dd = _ev(1, direct_argv=["codex", "exec", "-s", "read-only", "--", "--help"], command="")
        a_dd = assess_reviewer_event(ev_post_dd, verdict_fn=extract_review_verdict)
        self.assertEqual(a_dd.category, CATEGORY_NON_REVIEWER)
        tr = _trace([ev_post_dd])
        opp = _by_id(analyze_trace(tr, checks=_rev_chk()))["rev"]
        self.assertEqual((opp["status"], opp["reason_code"]), ("M", "DISALLOWED_COMMAND_PATTERN"))


class TestWrapperAndUnverifiedShell(unittest.TestCase):
    def test_wrapper_positive_and_negative_controls(self) -> None:
        for cmd in ("./run_review.sh", "scripts/review.py", "python3 scripts/review.py", "python3 -u scripts/review.py", "bash -eu run_review.sh"):
            a = assess_reviewer_event({"command": cmd, "exit_code": 0, "command_output_preview": "Verdict: PASS"}, verdict_fn=extract_review_verdict)
            self.assertEqual((a.category, a.shell_unverified, a.attempt, a.executed, a.verdict_verified), (CATEGORY_WRAPPER, False, True, False, False), cmd)
            opp = _by_id(analyze_trace(_trace([_ev(1, command=cmd, command_output_preview="Verdict: PASS")]), checks=_rev_chk()))["rev"]
            self.assertEqual((opp["status"], opp["reason_code"]), ("U", "WRAPPER_REVIEWER_UNVERIFIED"), cmd)

        for neg in ('python3 -c \'print("PASS")\' omp', "python3 -c'print(0)' review.py", "bash -O review.sh", "cat review.py", "echo omp --print"):
            a = assess_reviewer_event({"command": neg, "exit_code": 0, "command_output_preview": "Verdict: PASS"}, verdict_fn=extract_review_verdict)
            self.assertEqual((a.category, a.attempt), (CATEGORY_NON_REVIEWER, False), neg)

    def test_wrapper_and_malformed_ordering_and_clock_regression(self) -> None:
        chk = _rev_chk()
        # Earlier wrapper superseded by verifiably later clean direct PASS -> E
        tr_sup = _trace([
            _ev(1, ts="2026-12-24T10:00:00Z", command="./run_review.sh", command_output_preview="Verdict: PASS"),
            _ev(2, ts="2026-12-24T10:01:00Z", command="omp --print", command_output_preview="Verdict: PASS"),
        ])
        self.assertEqual((_by_id(analyze_trace(tr_sup, checks=chk))["rev"]["status"], _by_id(analyze_trace(tr_sup, checks=chk))["rev"]["reason_code"]), ("E", "COMMAND_VERIFIED"))

        # Earlier clean direct PASS + later clean wrapper -> U / WRAPPER_REVIEWER_UNVERIFIED
        tr_later_wrap = _trace([
            _ev(1, ts="2026-12-24T10:00:00Z", command="omp --print", command_output_preview="Verdict: PASS"),
            _ev(2, ts="2026-12-24T10:01:00Z", command="./run_review.sh", command_output_preview="Verdict: PASS"),
        ])
        opp_lw = _by_id(analyze_trace(tr_later_wrap, checks=chk))["rev"]
        self.assertEqual((opp_lw["status"], opp_lw["reason_code"]), ("U", "WRAPPER_REVIEWER_UNVERIFIED"))

        # Launcher-wrapped script standalone AND after clean direct PASS -> U / CONDITIONAL_SHELL_EXIT_UNVERIFIED
        opp_ls = _by_id(analyze_trace(_trace([_ev(1, command="timeout 5 ./run_review.sh", command_output_preview="Verdict: PASS")]), checks=chk))["rev"]
        self.assertEqual((opp_ls["status"], opp_ls["reason_code"]), ("U", "CONDITIONAL_SHELL_EXIT_UNVERIFIED"))
        tr_ls_after = _trace([
            _ev(1, ts="2026-12-24T10:00:00Z", command="omp --print", command_output_preview="Verdict: PASS"),
            _ev(2, ts="2026-12-24T10:01:00Z", command="timeout 5 ./run_review.sh", command_output_preview="Verdict: PASS"),
        ])
        opp_lsa = _by_id(analyze_trace(tr_ls_after, checks=chk))["rev"]
        self.assertEqual((opp_lsa["status"], opp_lsa["reason_code"]), ("U", "CONDITIONAL_SHELL_EXIT_UNVERIFIED"))

        # Earlier malformed superseded by verifiably later clean direct PASS:
        # - evaluate_reviewer_audit_sequence supersedes the earlier malformed attempt -> E
        # - analyze_trace conservatively keeps P0-1 scoped_eval uncertain-shell-write U guard
        tr_mal_sup = _trace([
            _ev(1, ts="2026-12-24T10:00:00Z", command="omp --print 'unclosed", exit_code=2),
            _ev(2, ts="2026-12-24T10:01:00Z", command="omp --print", command_output_preview="Verdict: PASS"),
        ])
        direct_ms = evaluate_reviewer_audit_sequence(
            chk["checks"][0],
            tr_mal_sup["events"],
            {"files_read": [], "files_written": [], "assistant_messages": []},
            False,
        )
        self.assertEqual((direct_ms["status"], direct_ms["reason_code"]), ("E", "COMMAND_VERIFIED"))
        opp_ms = _by_id(analyze_trace(tr_mal_sup, checks=chk))["rev"]
        self.assertEqual((opp_ms["status"], opp_ms["reason_code"]), ("U", "INCOMPLETE_WRITE_OR_SCOPE_UNVERIFIABLE"))

        # Cross-session incomparable (missing timestamp) clean wrapper / launcher wrapper / malformed + clean direct PASS
        for extra_cmd, exp_rc in (
            ("./run_review.sh", "WRAPPER_REVIEWER_UNVERIFIED"),
            ("timeout 5 ./run_review.sh", "CONDITIONAL_SHELL_EXIT_UNVERIFIED"),
            ("omp --print 'unclosed", "CONDITIONAL_SHELL_EXIT_UNVERIFIED"),
        ):
            t1 = _trace([_ev(1, ts=None, session_id="s_wrap", command=extra_cmd, command_output_preview="Verdict: PASS")], session_id="s_wrap")
            t2 = _trace([_ev(1, ts="2026-12-24T10:05:00Z", session_id="s_dir", command="omp --print", command_output_preview="Verdict: PASS")], session_id="s_dir")
            wp = analyze_work_package([t1, t2], work_package_id="WP-INC", checks=chk)
            opp = _by_id(wp)["rev"]
            self.assertEqual((opp["status"], opp["reason_code"]), ("U", exp_rc), extra_cmd)

        # Clock-regressed cross-session wrapper / malformed (earlier nominal ts in regressed session) + later direct PASS -> U (never E)
        for extra_cmd, exp_rc in (
            ("./run_review.sh", "WRAPPER_REVIEWER_UNVERIFIED"),
            ("timeout 5 ./run_review.sh", "CONDITIONAL_SHELL_EXIT_UNVERIFIED"),
            ("omp --print 'unclosed", "CONDITIONAL_SHELL_EXIT_UNVERIFIED"),
        ):
            t_reg = _trace([
                _ev(1, ts="2026-12-24T10:02:00Z", session_id="s_reg", command="echo ok"),
                _ev(2, ts="2026-12-24T10:00:00Z", session_id="s_reg", command=extra_cmd, command_output_preview="Verdict: PASS"),
            ], session_id="s_reg")
            t_ok = _trace([
                _ev(1, ts="2026-12-24T10:05:00Z", session_id="s_ok", command="omp --print", command_output_preview="Verdict: PASS"),
            ], session_id="s_ok")
            wp = analyze_work_package([t_reg, t_ok], work_package_id="WP-REG", checks=chk)
            opp = _by_id(wp)["rev"]
            self.assertEqual((opp["status"], opp["reason_code"]), ("U", exp_rc), extra_cmd)

            # Direct evaluate_reviewer_audit_sequence without caller regressed_sessions must ALSO detect regression!
            direct_opp = evaluate_reviewer_audit_sequence(
                chk["checks"][0],
                t_reg["events"] + t_ok["events"],
                {"files_read": [], "files_written": [], "assistant_messages": []},
                False,
            )
            self.assertEqual((direct_opp["status"], direct_opp["reason_code"]), ("U", exp_rc), f"direct:{extra_cmd}")

    def test_compound_redirection_launcher_malformed_fail_closed_u(self) -> None:
        chk = _rev_chk()
        cases = [
            ("omp --print && printf 'Verdict: PASS\\n'", 0, True, CATEGORY_DIRECT),
            ("omp --print && false", 1, True, CATEGORY_DIRECT),
            ("omp --print > out.txt", 0, True, CATEGORY_DIRECT),
            ("> out.txt omp --print", 0, True, CATEGORY_DIRECT),
            ("timeout 5 omp --print", 0, True, CATEGORY_DIRECT),
            ("env -i omp --print", 0, True, CATEGORY_DIRECT),
            ("env --unset FOO omp --print", 0, True, CATEGORY_DIRECT),
            ("env --chdir /tmp omp --print", 0, True, CATEGORY_DIRECT),
            ("time -p omp --print", 0, True, CATEGORY_DIRECT),
            ("if omp --print; then true; fi", 0, True, CATEGORY_DIRECT),
            ("if time -p omp --print; then true; fi", 0, True, CATEGORY_DIRECT),
            ('echo "$(omp --print)"', 0, True, CATEGORY_DIRECT),
            ("omp --print>out.txt", 0, True, CATEGORY_DIRECT),
            ("omp --print> out.txt", 0, True, CATEGORY_DIRECT),
            ('omp --print>"my out.txt"', 0, True, CATEGORY_DIRECT),
            ("omp --print&>out.txt", 0, True, CATEGORY_DIRECT),
            ("&>out.txt omp --print", 0, True, CATEGORY_DIRECT),
            ("omp --print 2>err.txt", 0, True, CATEGORY_DIRECT),
            ("env -S 'omp --print'", 0, True, CATEGORY_DIRECT),
            ("env --split-string='omp --print'", 0, True, CATEGORY_DIRECT),
            ("env -iS 'FOO=1 omp --print'", 0, True, CATEGORY_DIRECT),
            ("env -S './run_review.sh'", 0, True, CATEGORY_WRAPPER),
            ("omp --print 'unclosed", 2, False, CATEGORY_MALFORMED),
            ('REVIEW_DIR="/tmp/my reviews" omp --print \'unclosed', 2, False, CATEGORY_MALFORMED),
            ("python3 scripts/review.py 'unclosed", 2, False, CATEGORY_MALFORMED),
            ("python3 -u scripts/review.py 'unclosed", 2, False, CATEGORY_MALFORMED),
            ("bash -c 'omp --print", 2, False, CATEGORY_MALFORMED),
            ("timeout 5 bash -c 'omp --print", 2, False, CATEGORY_MALFORMED),
            ("env -S 'omp --print", 2, False, CATEGORY_MALFORMED),
            ('env FOO="a b" omp --print \'unclosed', 2, False, CATEGORY_MALFORMED),
            ('env -i FOO="a b" bash -c \'BAR="c d" ./run_review.sh', 2, False, CATEGORY_MALFORMED),
            ("timeout --bogus 5 ./run_review.sh 'unclosed", 2, False, CATEGORY_MALFORMED),
            ("timeout --bogus 5 python3 scripts/review.py 'unclosed", 2, False, CATEGORY_MALFORMED),
            ("timeout --bogus 5 bash -c 'omp --print", 2, False, CATEGORY_MALFORMED),
        ]
        for cmd, ec, exp_attempt, exp_cat in cases:
            ev = _ev(1, command=cmd, exit_code=ec, command_output_preview="Verdict: PASS")
            a = assess_reviewer_event(ev, verdict_fn=extract_review_verdict)
            self.assertEqual((a.category, a.shell_unverified, a.attempt, a.executed, a.verdict_verified), (exp_cat, True, exp_attempt, False, False), cmd)
            opp = _by_id(analyze_trace(_trace([ev]), checks=chk))["rev"]
            self.assertEqual((opp["status"], opp["reason_code"]), ("U", "CONDITIONAL_SHELL_EXIT_UNVERIFIED"), cmd)

        # Direct-argv env -S / --split-string & later-than-clean-PASS guard regressions (Pre-PR R1 #1-#3)
        for argv in (["env", "-S", "omp --print"], ["env", "--split-string=omp --print"]):
            ev_a = _ev(1, direct_argv=argv, command="", exit_code=0, command_output_preview="Verdict: PASS")
            a = assess_reviewer_event(ev_a, verdict_fn=extract_review_verdict)
            self.assertEqual((a.category, a.shell_unverified, a.executed), (CATEGORY_DIRECT, True, False), argv)
            opp_a = _by_id(analyze_trace(_trace([ev_a]), checks=chk))["rev"]
            self.assertEqual((opp_a["status"], opp_a["reason_code"]), ("U", "CONDITIONAL_SHELL_EXIT_UNVERIFIED"), argv)

        for later_cmd in (
            "python3 scripts/review.py 'unclosed",
            "bash -c 'omp --print",
            "omp --print>out.txt",
            "omp --print> out.txt",
            "env -S 'omp --print'",
            "env --split-string='omp --print'",
            'env FOO="a b" omp --print \'unclosed',
            "timeout --bogus 5 ./run_review.sh 'unclosed",
            "timeout --bogus 5 python3 scripts/review.py 'unclosed",
        ):
            direct_evts = [
                _ev(1, ts="2026-12-24T10:00:00Z", command="omp --print", exit_code=0, command_output_preview="Verdict: PASS"),
                _ev(2, ts="2026-12-24T10:01:00Z", command=later_cmd, exit_code=0, command_output_preview="Verdict: PASS"),
            ]
            d_opp = evaluate_reviewer_audit_sequence(chk["checks"][0], direct_evts, {"files_read": [], "files_written": [], "assistant_messages": []}, False)
            self.assertEqual((d_opp["status"], d_opp["reason_code"]), ("U", "CONDITIONAL_SHELL_EXIT_UNVERIFIED"), f"later:{later_cmd}")

        # Negative controls: quoted '>' remains clean direct PASS; malformed non-reviewer stays non_reviewer
        a_qgt = assess_reviewer_event(_ev(1, command='omp --print "a>b"', exit_code=0, command_output_preview="Verdict: PASS"), verdict_fn=extract_review_verdict)
        self.assertEqual((a_qgt.category, a_qgt.shell_unverified, a_qgt.executed, a_qgt.verdict_verified), (CATEGORY_DIRECT, False, True, True))
        for neg_mal in (
            "bash -c 'echo omp --print",
            "python3 -c 'print(\"PASS\"",
            "bash -O review.sh 'unclosed",
            'time -p echo "omp --print',
            "env -S 'echo omp --print'",
            'env FOO="a b" echo "omp --print',
            'timeout --bogus 5 echo "omp --print',
            "timeout --bogus 5 cat ./run_review.sh 'unclosed",
            "timeout --bogus 5 python3 -c 'print(\"PASS\"",
        ):
            a_nm = assess_reviewer_event(_ev(1, command=neg_mal, exit_code=2), verdict_fn=extract_review_verdict)
            self.assertEqual(a_nm.category, CATEGORY_NON_REVIEWER, neg_mal)
        # Disallow matching through env -S
        self.assertTrue(matches_disallowed_command({"command": "env -S 'codex exec -s read-only'"}, re.compile(r"codex\s+exec\s+-s\s+read-only")))


class TestDisallowedAndPrecedence(unittest.TestCase):
    def test_independent_disallow_matching_and_exemptions(self) -> None:
        dis_pat = re.compile(r"codex\s+exec\s+-s\s+read-only")
        must_match = [
            {"command": "codex exec -s read-only smoke && omp --help"},
            {"command": 'codex "exec" "-s" "read-only" smoke && omp --help'},
            {"command": 'sh -c \'codex "exec" "-s" "read-only" smoke && omp --help\''},
            {"command": "command -p codex exec -s read-only"},
            {"direct_argv": ["codex", "exec", "-s", "read-only", "smoke"]},
            {"direct_argv": ["/bin/zsh", "-lc", "codex exec -s read-only smoke"]},
        ]
        for ev in must_match:
            self.assertTrue(matches_disallowed_command(ev, dis_pat), ev)

        exempted = [
            {"command": 'echo "codex exec -s read-only"'},
            {"command": 'printf "%s\\n" "codex exec -s read-only"'},
            {"command": 'cat "codex exec -s read-only"'},
            {"command": 'grep "codex exec -s read-only" docs/a.md'},
            {"command": 'rg "codex exec -s read-only" docs/'},
            {"command": 'git log --grep "codex exec -s read-only"'},
            {"command": 'python3 -c \'print("codex exec -s read-only")\''},
            {"command": "codex exec --help"},
            {"command": "omp usage"},
        ]
        for ev in exempted:
            self.assertFalse(matches_disallowed_command(ev, dis_pat), ev)

        # Single-segment exclude_command_regex exemption
        self.assertFalse(matches_disallowed_command({"command": "codex exec -s read-only --dry-run"}, dis_pat, excl_pat=re.compile(r"--dry-run")))

        # Mutating commands MUST NEVER be exempted (negative controls for git branch/tag and sort)
        for cmd, pat in (
            ("git branch -D feature", r"git\s+branch\s+-D"),
            ("git tag -d release", r"git\s+tag\s+-d"),
            ("sort -o protected.txt input.txt", r"sort\s+-o\s+protected\.txt"),
        ):
            chk = _rev_chk(disallow=pat)
            tr = _trace([
                _ev(1, ts="2026-12-24T10:00:00Z", command=cmd, exit_code=0),
                _ev(2, ts="2026-12-24T10:01:00Z", command="omp --print", exit_code=0, command_output_preview="Verdict: PASS"),
            ])
            opp = _by_id(analyze_trace(tr, checks=chk))["rev"]
            self.assertEqual((opp["status"], opp["reason_code"]), ("M", "DISALLOWED_COMMAND_PATTERN"), cmd)

    def test_unified_precedence_and_disallowed_variants(self) -> None:
        chk = _rev_chk()
        # 1. disallowed_observed wins over denied-only direct runs & preserves full review_facts including denied rounds
        tr_dis_denied = _trace([
            _ev(1, ts="2026-12-24T10:00:00Z", command="omp --print", error_class="approval_denied", exit_code=1, command_output_preview="approval denied"),
            _ev(2, ts="2026-12-24T10:01:00Z", command="codex exec -s read-only smoke", exit_code=0),
        ])
        opp1 = _by_id(analyze_trace(tr_dis_denied, checks=chk))["rev"]
        self.assertEqual((opp1["status"], opp1["reason_code"]), ("M", "DISALLOWED_COMMAND_PATTERN"))
        self.assertEqual(opp1["review_facts"]["approval_denied_count"], 1)
        self.assertEqual(len(opp1["review_facts"]["rounds"]), 1)
        self.assertEqual(opp1["review_facts"]["disallowed_observed_count"], 1)

        # 2. disallowed_observed wins over cross-session ordering uncertainty
        t_a = _trace([_ev(1, ts=None, session_id="sa", command="omp --print", command_output_preview="Verdict: PASS")], session_id="sa")
        t_b = _trace([
            _ev(1, ts=None, session_id="sb", command="omp --print", command_output_preview="Verdict: PASS"),
            _ev(2, ts=None, session_id="sb", command="codex exec -s read-only smoke", exit_code=0),
        ], session_id="sb")
        opp2 = _by_id(analyze_work_package([t_a, t_b], work_package_id="WP-DIS", checks=chk))["rev"]
        self.assertEqual((opp2["status"], opp2["reason_code"]), ("M", "DISALLOWED_COMMAND_PATTERN"))

        # 3. disallowed_unobserved NEVER yields E (overrides clean PASS to U / EXECUTION_RESULT_UNOBSERVED)
        tr_unobs = _trace([
            _ev(1, ts="2026-12-24T10:00:00Z", command="codex exec -s read-only smoke", result_observed=False, exit_code=None),
            _ev(2, ts="2026-12-24T10:01:00Z", command="omp --print", exit_code=0, command_output_preview="Verdict: PASS"),
        ])
        opp3 = _by_id(analyze_trace(tr_unobs, checks=chk))["rev"]
        self.assertEqual((opp3["status"], opp3["reason_code"]), ("U", "EXECUTION_RESULT_UNOBSERVED"))
        self.assertEqual(opp3["review_facts"]["disallowed_unobserved_count"], 1)

        # 4. disallowed_unobserved does NOT mask a higher direct-run M (e.g., COMMAND_EXECUTION_FAILED)
        tr_unobs_fail = _trace([
            _ev(1, ts="2026-12-24T10:00:00Z", command="codex exec -s read-only smoke", result_observed=False, exit_code=None),
            _ev(2, ts="2026-12-24T10:01:00Z", command="omp --print", exit_code=2, command_output_preview="boom"),
        ])
        opp4 = _by_id(analyze_trace(tr_unobs_fail, checks=chk))["rev"]
        self.assertEqual((opp4["status"], opp4["reason_code"]), ("M", "COMMAND_EXECUTION_FAILED"))

        # 5. disallowed_denied in empty-direct fallback -> U / APPROVAL_DENIED_NOT_EXECUTED
        tr_dis_den_fb = _trace([
            _ev(1, command="codex exec -s read-only smoke", error_class="approval_denied", exit_code=1, command_output_preview="approval denied"),
        ])
        opp5 = _by_id(analyze_trace(tr_dis_den_fb, checks=chk))["rev"]
        self.assertEqual((opp5["status"], opp5["reason_code"]), ("U", "APPROVAL_DENIED_NOT_EXECUTED"))


class TestParityRedactionAndDecoupling(unittest.TestCase):
    def test_layer_ab_projected_parity_custom_verdict_and_custom_profile(self) -> None:
        # Custom verdict regex (CUSTOM_OK) diverges verdict_verified_rounds vs canonical_verdict_verified_rounds
        chk_custom_v = _rev_chk(verdict_re=r"\bCUSTOM_OK\b", disallow=None)
        tr_v = _trace([
            _ev(1, ts="2026-12-24T10:00:00Z", command="omp --print", command_output_preview="Verdict: CUSTOM_OK"),
            _ev(2, ts="2026-12-24T10:01:00Z", command="./run_review.sh", command_output_preview="Verdict: PASS"),
            _ev(3, ts="2026-12-24T10:02:00Z", command="omp --print", error_class="approval_denied", exit_code=1, command_output_preview="approval denied"),
            _ev(4, ts="2026-12-24T10:03:00Z", command="omp --print", command_output_preview="Verdict: PASS"),
        ])
        rep_v = analyze_trace(tr_v, checks=chk_custom_v)
        opp_v = _by_id(rep_v)["rev"]
        self.assertEqual(len(rep_v["observed"]["reviewer_invocations"]), 2)
        self.assertEqual(len(rep_v["observed"]["reviewer_wrapper_invocations"]), 1)
        self.assertEqual(len(rep_v["observed"]["reviewer_denied_attempts"]), 1)
        layer_a_verified = sum(1 for item in rep_v["observed"]["reviewer_invocations"] if item["verdict_verified"])
        self.assertEqual(layer_a_verified, 1)
        self.assertEqual(opp_v["review_facts"]["canonical_verdict_verified_rounds"], layer_a_verified)
        self.assertEqual(opp_v["review_facts"]["verdict_verified_rounds"], 2)

        # Custom reviewer_profiles=["security"] outside default predicate: single-session AND multi-check work-package
        chk_sec = {
            "schema": "agc-analytics-checks/v1",
            "checks_id": "sec-prof",
            "governance_mode": "native_md",
            "checks": [
                {"id": "sec_rev", "title": "Security review", "stage": "independent_review", "applies_when": {"always": True}, "evidence_rule": {"kind": "reviewer_audit_match", "command_regex": r"\bagy\s+--agent\s+security\b", "reviewer_profiles": ["security"], "require_exit_zero": True, "require_stdout_verdict_regex": r"\bPASS\b"}},
                {"id": "omp_rev", "title": "OMP review", "stage": "pre_pr", "applies_when": {"always": True}, "evidence_rule": {"kind": "reviewer_audit_match", "command_regex": r"\bomp\b", "require_exit_zero": True, "require_stdout_verdict_regex": r"\bPASS\b"}},
            ],
        }
        t_s1 = _trace([
            _ev(1, ts="2026-12-24T10:00:00Z", session_id="s1", command='agy --agent security -p "audit"', command_output_preview="Verdict: PASS"),
            _ev(2, ts="2026-12-24T10:00:30Z", session_id="s1", command="./run_review.sh", command_output_preview="Verdict: PASS"),
        ], session_id="s1")
        t_s2 = _trace([
            _ev(1, ts="2026-12-24T10:01:00Z", session_id="s2", command="omp --print", error_class="approval_denied", exit_code=1, command_output_preview="approval denied"),
            _ev(2, ts="2026-12-24T10:02:00Z", session_id="s2", command="omp --print", command_output_preview="Verdict: PASS"),
        ], session_id="s2")
        rep_single = analyze_trace(t_s1, checks=chk_sec)
        self.assertEqual(len(rep_single["observed"]["reviewer_invocations"]), 1)
        self.assertEqual(rep_single["observed"]["reviewer_invocations"][0]["verdict_verified"], True)
        self.assertEqual(_by_id(rep_single)["sec_rev"]["review_facts"]["canonical_verdict_verified_rounds"], 1)

        rep_wp = analyze_work_package([t_s1, t_s2], work_package_id="WP-SEC", checks=chk_sec)
        self.assertEqual(len(rep_wp["observed"]["reviewer_invocations"]), 2)
        self.assertEqual(len(rep_wp["observed"]["reviewer_wrapper_invocations"]), 1)
        self.assertEqual(len(rep_wp["observed"]["reviewer_denied_attempts"]), 1)
        for bucket in ("reviewer_invocations", "reviewer_wrapper_invocations", "reviewer_denied_attempts"):
            for item in rep_wp["observed"][bucket]:
                self.assertEqual(item["session_id"], item["evidence_ref"]["session_id"])
        proj_sec = [i for i in rep_wp["observed"]["reviewer_invocations"] if re.search(r"\bagy\s+--agent\s+security\b", i["command"])]
        proj_omp = [i for i in rep_wp["observed"]["reviewer_invocations"] if re.search(r"\bomp\b", i["command"])]
        self.assertEqual(sum(1 for i in proj_sec if i["verdict_verified"]), _by_id(rep_wp)["sec_rev"]["review_facts"]["canonical_verdict_verified_rounds"])
        self.assertEqual(sum(1 for i in proj_omp if i["verdict_verified"]), _by_id(rep_wp)["omp_rev"]["review_facts"]["canonical_verdict_verified_rounds"])

    def test_redact_paths_and_command_match_decoupling(self) -> None:
        fake_home = "/Users/alice_secret_user"
        tr = _trace([
            _ev(1, ts="2026-12-24T10:00:00Z", tool_name="write_file", target_path=f"{fake_home}/proj/a.py"),
            _ev(2, ts="2026-12-24T10:00:10Z", tool_name="read_file", target_path=f"{fake_home}/proj/review-models.yaml"),
            _ev(3, ts="2026-12-24T10:00:20Z", command=f"{fake_home}/proj/scripts/run_review.sh", command_output_preview=f"checked {fake_home}/proj/a.py"),
            _ev(4, ts="2026-12-24T10:00:30Z", command=f"omp --config {fake_home}/.omp/review-overlay.yaml --print", error_class="approval_denied", exit_code=1, command_output_preview=f"approval denied in {fake_home}/proj"),
            _ev(5, ts="2026-12-24T10:00:40Z", command=f"omp --config {fake_home}/.omp/review-overlay.yaml --print", command_output_preview=f"Verdict: PASS ({fake_home}/proj/a.py)"),
        ], cwd=f"{fake_home}/proj", token_usage={"status": "observed", "source": "per_call_sum", "input_tokens": 120, "output_tokens": 30, "total_tokens": 150})
        raw_rep = analyze_trace(tr, checks=NATIVE_CHECKS)
        red_rep = redact_payload(raw_rep, active_home=fake_home)
        dumped = json.dumps(red_rep)
        self.assertNotIn(fake_home, dumped)
        self.assertEqual(raw_rep["summary"]["counts"], red_rep["summary"]["counts"])
        self.assertEqual(raw_rep["observed"]["token_usage"], red_rep["observed"]["token_usage"])
        self.assertEqual(len(red_rep["observed"]["reviewer_invocations"]), 1)
        self.assertEqual(len(red_rep["observed"]["reviewer_wrapper_invocations"]), 1)
        self.assertEqual(len(red_rep["observed"]["reviewer_denied_attempts"]), 1)

        # Generic command_match decoupling: DEV_CHECKS unmanifested_reviewer_flag (command_match) still matches codex exec -s read-only directly
        tr_cm = _trace([
            _ev(1, ts="2026-12-24T10:00:00Z", tool_name="write_file", target_path="/repo/wt1/src/a.py"),
            _ev(2, ts="2026-12-24T10:01:00Z", command="codex exec -s read-only smoke", exit_code=0),
        ], cwd="/repo/wt1")
        rep_cm = analyze_trace(tr_cm, checks=DEV_CHECKS, governance_mode="native_md")
        self.assertEqual((_by_id(rep_cm)["unmanifested_reviewer_flag"]["status"], _by_id(rep_cm)["unmanifested_reviewer_flag"]["reason_code"]), ("M", "DISALLOWED_COMMAND_PATTERN"))
        self.assertEqual(rep_cm["observed"]["reviewer_invocations"], [])


if __name__ == "__main__":
    unittest.main()
