#!/usr/bin/env python3
"""Deterministic unit & negative tests for the normative AGC 0.3.0 spec probe.

NOTE: These tests cover `experiments/scripts/verify_spec_vector_v03.py` (a normative
specification test probe, NOT an implemented production `agc` CLI).
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify_spec_vector_v03 as probe


def _valid_gate_state(**overrides: object) -> dict[str, object]:
    state: dict[str, object] = {
        "owner": "coordinator",
        "rounds_used": 0,
        "soft_limit": 3,
        "hard_limit": 6,
        "in_flight": False,
        "user_extension_authorized": False,
    }
    state.update(overrides)
    return state


class TestPreDispatchFreshness(unittest.TestCase):
    """R8-P1-01: Live workspace artifact measurement and coordinator pre-handoff freshness."""

    def setUp(self) -> None:
        self.ev = dict(probe.TEST_VECTOR_REQUEST["reused_evidence"][0])
        self.auth = json.loads(json.dumps(probe.TEST_VECTOR_REQUEST["gate_review_state"]))
        self.scopes = {"spec_review": "docs/DESIGN_SPEC.md"}

    def test_live_workspace_fresh_modified_and_missing(self) -> None:
        with tempfile.TemporaryDirectory(prefix="agc-ut-ws-") as tmp:
            ws = Path(tmp)
            spec = ws / "docs" / "DESIGN_SPEC.md"
            spec.parent.mkdir(parents=True, exist_ok=True)
            spec.write_text(probe.SOURCES["spec_artifact_manifest"][0][1], encoding="utf-8")

            digest = probe.measure_workspace_artifact_digest(ws, ["docs/DESIGN_SPEC.md"])
            self.assertEqual(digest, probe.PINNED_LITERALS["spec_artifact_sha256"])
            self.assertEqual(
                probe.check_pre_dispatch_freshness(self.ev, self.auth, self.scopes, digest, "wp03-v03-vector-01"),
                (True, "FRESH"),
            )

            # Path traversal and absolute paths fail cleanly
            self.assertIsNone(probe.measure_workspace_artifact_digest(ws, ["../etc/passwd"]))
            self.assertIsNone(probe.measure_workspace_artifact_digest(ws, ["/tmp/abs.md"]))

            # Drift fails closed with EVIDENCE_STALE
            spec.write_text("# Altered spec\n", encoding="utf-8")
            drifted = probe.measure_workspace_artifact_digest(ws, ["docs/DESIGN_SPEC.md"])
            self.assertEqual(
                probe.check_pre_dispatch_freshness(self.ev, self.auth, self.scopes, drifted, "wp03-v03-vector-01"),
                (False, "EVIDENCE_STALE"),
            )

            # Missing artifact fails closed with EVIDENCE_UNREADABLE
            spec.unlink()
            missing = probe.measure_workspace_artifact_digest(ws, ["docs/DESIGN_SPEC.md"])
            self.assertIsNone(missing)
            self.assertEqual(
                probe.check_pre_dispatch_freshness(self.ev, self.auth, self.scopes, missing, "wp03-v03-vector-01"),
                (False, "EVIDENCE_UNREADABLE"),
            )

    def test_owner_task_scope_and_status_mismatches(self) -> None:
        bad_owner = json.loads(json.dumps(self.auth))
        bad_owner["spec_review"]["owner"] = "child-agent"
        self.assertEqual(
            probe.check_pre_dispatch_freshness(
                self.ev, bad_owner, self.scopes, probe.SPEC_ARTIFACT_SHA, "wp03-v03-vector-01"
            ),
            (False, "EVIDENCE_OWNER_MISMATCH"),
        )

        bad_status = json.loads(json.dumps(self.auth))
        bad_status["spec_review"]["status"] = "CHANGES_REQUIRED"
        self.assertEqual(
            probe.check_pre_dispatch_freshness(
                self.ev, bad_status, self.scopes, probe.SPEC_ARTIFACT_SHA, "wp03-v03-vector-01"
            ),
            (False, "EVIDENCE_NOT_PASS"),
        )

        bad_auth_scope = json.loads(json.dumps(self.auth))
        bad_auth_scope["spec_review"]["reviewed_artifact_scope"] = "README.md"
        self.assertEqual(
            probe.check_pre_dispatch_freshness(
                self.ev, bad_auth_scope, self.scopes, probe.SPEC_ARTIFACT_SHA, "wp03-v03-vector-01"
            ),
            (False, "EVIDENCE_SCOPE_MISMATCH"),
        )


class TestStrictReviewStateValidation(unittest.TestCase):
    """R8-P1-02: Strict completeness, exact bool/int types, cap rules, and trusted new gates."""

    def test_rejects_incomplete_gate_state(self) -> None:
        self.assertEqual(
            probe.can_dispatch_review_round("pre_pr_review", {"pre_pr_review": {"owner": "coordinator"}}),
            (False, "GATE_STATE_INCOMPLETE"),
        )
        for key in ("owner", "rounds_used", "soft_limit", "hard_limit", "in_flight", "user_extension_authorized"):
            partial = _valid_gate_state()
            del partial[key]
            self.assertEqual(
                probe.can_dispatch_review_round("pre_pr_review", {"pre_pr_review": partial}),
                (False, "GATE_STATE_INCOMPLETE"),
                f"Expected GATE_STATE_INCOMPLETE when missing {key!r}",
            )

    def test_rejects_non_bool_extension_and_inflight(self) -> None:
        for bad_bool in ("false", "true", 1, 0, None, []):
            st_ext = _valid_gate_state(rounds_used=6, hard_limit=8, user_extension_authorized=bad_bool)
            self.assertEqual(
                probe.can_dispatch_review_round("pre_pr_review", {"pre_pr_review": st_ext}),
                (False, "INVALID_BUDGET_STATE"),
                f"Rejected non-bool user_extension_authorized={bad_bool!r}",
            )
            st_flight = _valid_gate_state(in_flight=bad_bool)
            self.assertEqual(
                probe.can_dispatch_review_round("pre_pr_review", {"pre_pr_review": st_flight}),
                (False, "INVALID_BUDGET_STATE"),
                f"Rejected non-bool in_flight={bad_bool!r}",
            )

    def test_rejects_non_int_counters_including_bool_float_str(self) -> None:
        for field in ("rounds_used", "soft_limit", "hard_limit"):
            for bad_int in (True, False, 1.5, "1", None):
                st = _valid_gate_state(**{field: bad_int})
                self.assertEqual(
                    probe.can_dispatch_review_round("pre_pr_review", {"pre_pr_review": st}),
                    (False, "INVALID_BUDGET_STATE"),
                    f"Expected INVALID_BUDGET_STATE for {field}={bad_int!r}",
                )

    def test_extensions_project_limits_and_trusted_new_gate(self) -> None:
        # More than 1 extension per gate denied
        self.assertEqual(
            probe.can_dispatch_review_round(
                "pre_pr_review",
                {
                    "pre_pr_review": _valid_gate_state(
                        rounds_used=7, hard_limit=8, user_extension_authorized=True, extensions_used=2
                    )
                },
            ),
            (False, "EXTENSION_LIMIT_EXCEEDED"),
        )
        # Stricter project_max_rounds enforced over hard_limit=6
        self.assertEqual(
            probe.can_dispatch_review_round(
                "pre_pr_review",
                {"pre_pr_review": _valid_gate_state(rounds_used=4, project_max_rounds=4)},
            ),
            (False, "BLOCKED_AT_REVIEW_CAP"),
        )
        # Hard limit > 8 denied even with user_extension_authorized=True
        self.assertEqual(
            probe.can_dispatch_review_round(
                "pre_pr_review",
                {"pre_pr_review": _valid_gate_state(rounds_used=7, hard_limit=9, user_extension_authorized=True)},
            ),
            (False, "UNVERIFIED_BUDGET_EXTENSION"),
        )
        # Untrusted child self-declared new gate blocked; coordinator-trusted new gate allowed
        self.assertEqual(
            probe.can_dispatch_review_round(
                "custom_gate", {}, gate_exists_in_project=False, trusted_new_gate_authorized=False
            ),
            (False, "UNTRUSTED_NEW_GATE_DECLARATION"),
        )
        self.assertEqual(
            probe.can_dispatch_review_round(
                "custom_gate", {}, gate_exists_in_project=False, trusted_new_gate_authorized=True
            ),
            (True, "AUTHORIZED_NEW_GATE"),
        )


class TestStrictBooleanAndClassificationRouting(unittest.TestCase):
    """R8-P1-03: Strict bool for modifies_governed_code and provisional vs substantive separation."""

    def test_rejects_int_string_and_invalid_booleans(self) -> None:
        for bad_val in (0, 1, "false", "true", "0", 1.0, [], {}):
            self.assertEqual(
                probe.validate_work_class_routing("non_development", bad_val, ["marketing"], stage="execution"),
                (False, "INVALID_CODE_SCOPE_TYPE"),
                f"Expected rejection for modifies_governed_code={bad_val!r}",
            )
            self.assertEqual(
                probe.validate_work_class_routing("development", bad_val, ["development"], stage="execution"),
                (False, "INVALID_CODE_SCOPE_TYPE"),
            )

    def test_provisional_vs_substantive_and_write_shell_separation(self) -> None:
        self.assertEqual(
            probe.validate_work_class_routing("non_development", None, ["marketing"], stage="provisional"),
            (True, "PROVISIONAL_UNRESOLVED"),
        )
        self.assertEqual(
            probe.validate_work_class_routing("non_development", None, ["marketing"], stage="execution"),
            (False, "BLOCKED_AMBIGUOUS_CODE_SCOPE"),
        )
        self.assertEqual(
            probe.validate_work_class_routing("non_development", True, ["marketing"], stage="execution"),
            (False, "CONTRADICTORY_WORK_CLASS"),
        )
        self.assertEqual(
            probe.validate_work_class_routing(
                "non_development", False, ["marketing"], stage="execution", has_write_or_shell_tools=True
            ),
            (True, "ALLOW_NON_DEV_OR_DEFAULT_FALLBACK"),
        )
        self.assertEqual(
            probe.validate_work_class_routing(
                "mixed_work", True, ["development", "marketing"], stage="execution", has_write_or_shell_tools=True
            ),
            (True, "RETAIN_DEV_BASELINE"),
        )


class TestDocSyncAndVectorPins(unittest.TestCase):
    """R8-P1-04: Section-4.2-scoped doc sync, missing file failure, and spec_artifact_sha256 pin."""

    def test_verify_doc_vector_sync_rejects_missing_file_and_unscoped_fences(self) -> None:
        with tempfile.TemporaryDirectory(prefix="agc-ut-doc-") as tmp:
            tdir = Path(tmp)
            missing = tdir / "NO_SUCH_DOC.md"
            with self.assertRaises(FileNotFoundError):
                probe.verify_doc_vector_sync(missing)

            # Even if global doc starts with valid JSON fences, missing ### 4.2 MUST fail
            wrong_sec = tdir / "WRONG_SECTION.md"
            req_json = json.dumps(probe.TEST_VECTOR_REQUEST, indent=2)
            resp_json = json.dumps(probe.TEST_VECTOR_RESPONSE, indent=2)
            wrong_sec.write_text(
                f"## 1. Intro\n\nTEST_VECTOR_REQUEST\n```json\n{req_json}\n```\n"
                f"TEST_VECTOR_RESPONSE\n```json\n{resp_json}\n```\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "DOC_SYNC_MISSING_SECTION_4_2"):
                probe.verify_doc_vector_sync(wrong_sec)

            # Drifted response inside ### 4.2 MUST fail
            drifted_sec = tdir / "DRIFTED_4_2.md"
            bad_resp = json.loads(resp_json)
            bad_resp["contract_digest"] = "sha256:" + ("0" * 64)
            drifted_sec.write_text(
                f"### 4.2 Minimal Vector\n\n**TEST_VECTOR_REQUEST:**\n```json\n{req_json}\n```\n\n"
                f"**TEST_VECTOR_RESPONSE:**\n```json\n{json.dumps(bad_resp, indent=2)}\n```\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(AssertionError, "TEST_VECTOR_RESPONSE drifted"):
                probe.verify_doc_vector_sync(drifted_sec)

    def test_real_spec_vector_passes(self) -> None:
        out = probe.verify_vector()
        self.assertEqual(out["spec_vector_v03"], "PASS")
        self.assertEqual(out["spec_artifact_sha256"], probe.PINNED_LITERALS["spec_artifact_sha256"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
