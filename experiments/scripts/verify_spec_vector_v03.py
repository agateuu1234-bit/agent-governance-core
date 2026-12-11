#!/usr/bin/env python3
"""Standalone deterministic verifier for the normative AGC 0.3.0 Governance Resolution contract."""

from __future__ import annotations

import hashlib
import json
import re
import sys
import unicodedata
from typing import Any

SHA256_RE = re.compile(r"^sha256:[0-9a-f]{64}$")


def nfc_normalize(obj: Any) -> Any:
    """Recursively normalize strings and dict keys to NFC; fail closed on key collisions."""
    if isinstance(obj, str):
        return unicodedata.normalize("NFC", obj)
    if isinstance(obj, list):
        return [nfc_normalize(x) for x in obj]
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            nk = unicodedata.normalize("NFC", str(k))
            if nk in out:
                raise ValueError(f"CANONICAL_KEY_COLLISION: {nk!r}")
            out[nk] = nfc_normalize(v)
        return out
    return obj


def canon(obj: Any) -> bytes:
    """Serialize normalized structure as compact sorted-key UTF-8 canonical JSON."""
    norm = nfc_normalize(obj)
    return json.dumps(
        norm,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def sha256_bytes(data: bytes) -> str:
    """Return sha256 hex digest with explicit prefix."""
    digest = "sha256:" + hashlib.sha256(data).hexdigest()
    assert SHA256_RE.match(digest), f"Invalid SHA256 format: {digest}"
    return digest


def sha256_json(obj: Any) -> str:
    """Compute sha256 digest over canonical JSON serialization."""
    return sha256_bytes(canon(obj))


def compute_artifact_digest(manifest: list[list[str]]) -> str:
    """Compute canonical digest for a gate's sorted [rel_path, utf8_content] manifest."""
    entries = sorted([p, sha256_bytes(content.encode("utf-8"))] for p, content in manifest)
    return sha256_json(entries)


def check_pre_dispatch_freshness(
    evidence_item: dict[str, Any],
    authoritative_gate_state: dict[str, dict[str, Any]],
    required_scope_by_gate: dict[str, str],
    measured_artifact_digest: str | None,
    expected_task_id: str,
) -> tuple[bool, str]:
    """Fail-closed pre-dispatch check against authoritative state and live measured artifact digest."""
    gate_id = evidence_item.get("gate_id")
    if not gate_id or gate_id not in authoritative_gate_state:
        return False, "EVIDENCE_UNTRUSTED_GATE"

    auth = authoritative_gate_state[gate_id]
    if not auth.get("owner"):
        return False, "EVIDENCE_OWNER_MISMATCH"
    if auth.get("status") != "PASS" or evidence_item.get("status") != "PASS":
        return False, "EVIDENCE_NOT_PASS"
    if evidence_item.get("owner") != auth.get("owner"):
        return False, "EVIDENCE_OWNER_MISMATCH"
    if evidence_item.get("task_id") != expected_task_id or auth.get("task_id") != expected_task_id:
        return False, "EVIDENCE_TASK_MISMATCH"

    required_scope = required_scope_by_gate.get(gate_id)
    if (
        not required_scope
        or evidence_item.get("reviewed_artifact_scope") != required_scope
        or auth.get("reviewed_artifact_scope") != required_scope
    ):
        return False, "EVIDENCE_SCOPE_MISMATCH"

    recorded_digest = evidence_item.get("artifact_digest", "")
    if not SHA256_RE.match(recorded_digest):
        return False, "EVIDENCE_DIGEST_INVALID"
    if not measured_artifact_digest or not SHA256_RE.match(measured_artifact_digest):
        return False, "EVIDENCE_UNREADABLE"
    if measured_artifact_digest != recorded_digest or auth.get("artifact_digest") != recorded_digest:
        return False, "EVIDENCE_STALE"

    return True, "FRESH"


def can_dispatch_review_round(
    gate_id: str,
    authoritative_gate_state: dict[str, dict[str, Any]],
    gate_exists_in_project: bool = True,
) -> tuple[bool, str]:
    """Coordinator-owned sequential single-owner dispatch authorization predicate."""
    if gate_id not in authoritative_gate_state:
        if gate_exists_in_project:
            return False, "GATE_STATE_MISSING"
        return True, "AUTHORIZED_NEW_GATE"

    state = authoritative_gate_state[gate_id]
    if not state.get("owner") or state.get("concurrent_writers", False):
        return False, "OWNER_CONFLICT_OR_UNSUPPORTED"
    if state.get("in_flight", False):
        return False, "REVIEW_IN_FLIGHT"

    rounds_used = int(state.get("rounds_used", 0))
    hard_limit = int(state.get("hard_limit", 6))
    if rounds_used < 0 or hard_limit < 1:
        return False, "INVALID_BUDGET_STATE"
    ext = state.get("user_extension_authorized", False)
    if hard_limit > 6 and (not ext or hard_limit > 8):
        return False, "UNVERIFIED_BUDGET_EXTENSION"
    if rounds_used >= hard_limit:
        return False, "BLOCKED_AT_REVIEW_CAP"

    return True, "AUTHORIZED"


def validate_work_class_routing(
    work_class: str,
    modifies_governed_code: bool | str | None,
    domains: list[str],
    stage: str = "execution",
) -> tuple[bool, str]:
    """Fail-closed 3-dimensional routing check on contradictory or ambiguous code scope."""
    if work_class == "non_development":
        if modifies_governed_code is True or "development" in domains:
            return False, "CONTRADICTORY_WORK_CLASS"
        if stage != "provisional" and modifies_governed_code not in (False, True):
            return False, "BLOCKED_AMBIGUOUS_CODE_SCOPE"
        return True, "ALLOW_NON_DEV_OR_DEFAULT_FALLBACK"
    if work_class in ("development", "mixed_work"):
        return True, "RETAIN_DEV_BASELINE"
    return False, "INVALID_WORK_CLASS"


SOURCES: dict[str, Any] = {
    "workflow_development_skill_utf8": "---\nname: development-workflow\ndescription: Standard engineering stages\n---\nFollow W1/W2/W3 stages.\n",
    "workflow_default_skill_utf8": "---\nname: default-workflow\ndescription: Fallback non-development baseline\n---\nUnderstand, assess, execute, verify.\n",
    "skill_verification_utf8": "---\nname: verification-before-completion\ndescription: Evidence before assertions\n---\nRun fresh verification before completion claims.\n",
    "skill_engineering_quality_utf8": "---\nname: engineering-quality\ndescription: Proportional software quality bar\n---\nMaintain modularity, tests, and clarity.\n",
    "spec_artifact_manifest": [
        ["docs/DESIGN_SPEC.md", "# Feature Spec\nAcceptance: tests pass.\n"]
    ],
    "spec_artifact_modified_manifest": [
        ["docs/DESIGN_SPEC.md", "# Feature Spec\nAcceptance: scope changed.\n"]
    ],
}

DEV_WF_SHA = sha256_bytes(SOURCES["workflow_development_skill_utf8"].encode("utf-8"))
DEFAULT_WF_SHA = sha256_bytes(SOURCES["workflow_default_skill_utf8"].encode("utf-8"))
VERIF_SKILL_SHA = sha256_bytes(SOURCES["skill_verification_utf8"].encode("utf-8"))
ENG_QUALITY_SHA = sha256_bytes(SOURCES["skill_engineering_quality_utf8"].encode("utf-8"))
SPEC_ARTIFACT_SHA = compute_artifact_digest(SOURCES["spec_artifact_manifest"])
SPEC_ARTIFACT_DRIFT_SHA = compute_artifact_digest(SOURCES["spec_artifact_modified_manifest"])

TEST_VECTOR_REQUEST: dict[str, Any] = {
    "schema_version": "0.3.0",
    "task_id": "wp03-v03-vector-01",
    "work_class": "mixed_work",
    "domains": ["development", "marketing"],
    "role": "coordinator",
    "harness": "agy",
    "project_ref": "agateuu1234-bit/agent-governance-core",
    "task_scope": {
        "scope_id": "scope-landing-and-widget",
        "modifies_governed_code": True,
        "summary": "Write campaign copy and implement interactive landing-page widget",
    },
    "proposed_workflows": ["development-workflow", "default-workflow"],
    "required_constraints": {
        "require_software_baseline": True,
        "delegation_allowed": True,
        "max_delegation_depth": 1,
    },
    "parent_context": None,
    "reused_evidence": [
        {
            "gate_id": "spec_review",
            "task_id": "wp03-v03-vector-01",
            "owner": "coordinator",
            "status": "PASS",
            "reviewed_artifact_scope": "docs/DESIGN_SPEC.md",
            "artifact_digest": SPEC_ARTIFACT_SHA,
        }
    ],
    "gate_review_state": {
        "spec_review": {
            "task_id": "wp03-v03-vector-01",
            "owner": "coordinator",
            "rounds_used": 1,
            "soft_limit": 3,
            "hard_limit": 6,
            "in_flight": False,
            "user_extension_authorized": False,
            "status": "PASS",
            "reviewed_artifact_scope": "docs/DESIGN_SPEC.md",
            "artifact_digest": SPEC_ARTIFACT_SHA,
        },
        "pre_pr_review": {
            "task_id": "wp03-v03-vector-01",
            "owner": "coordinator",
            "rounds_used": 0,
            "soft_limit": 3,
            "hard_limit": 6,
            "in_flight": False,
            "user_extension_authorized": False,
            "status": "PENDING",
        },
    },
}

TEST_VECTOR_RESPONSE: dict[str, Any] = {
    "schema_version": "0.3.0",
    "resolution_status": "RESOLVED",
    "applicable_workflows": [
        {"id": "development-workflow", "origin": "trusted_library", "stage": "implementation"},
        {"id": "default-workflow", "origin": "trusted_library", "stage": "execution", "domain": "marketing"},
    ],
    "required_skills": ["verification-before-completion", "engineering-quality"],
    "optional_skills": [],
    "applicable_policies": ["global-safety-floor", "workflow-routing", "review-routing"],
    "quality_requirements": ["engineering-quality", "verification-before-completion"],
    "required_gates": [
        {"gate_id": "spec_review", "owner": "coordinator", "status": "PASS", "reused": True},
        {"gate_id": "pre_pr_review", "owner": "coordinator", "status": "PENDING", "reused": False},
    ],
    "resource_refs": [
        {
            "id": "development-workflow",
            "kind": "governance_workflow",
            "version": "1.0.0",
            "canonical_path": "workflows/development-workflow/SKILL.md",
            "content_sha256": DEV_WF_SHA,
            "availability": "Available",
        },
        {
            "id": "default-workflow",
            "kind": "governance_workflow",
            "version": "1.0.0",
            "canonical_path": "workflows/default-workflow/SKILL.md",
            "content_sha256": DEFAULT_WF_SHA,
            "availability": "Available",
        },
        {
            "id": "verification-before-completion",
            "kind": "skill",
            "version": "1.0.0",
            "canonical_path": "skills/verification-before-completion/SKILL.md",
            "content_sha256": VERIF_SKILL_SHA,
            "availability": "Available",
        },
        {
            "id": "engineering-quality",
            "kind": "skill",
            "version": "1.0.0",
            "canonical_path": "skills/engineering-quality/SKILL.md",
            "content_sha256": ENG_QUALITY_SHA,
            "availability": "Available",
        },
    ],
    "inherited_constraints": {
        "delegation_allowed": True,
        "remaining_delegation_depth": 1,
        "single_gate_owner_only": True,
        "never_reset_review_budget": True,
    },
    "resolved_requirements": ["task_classification", "software_dev_baseline", "spec_review_reused"],
    "unresolved_requirements": [],
    "diagnostics": [
        {"code": "NON_CODE_DOMAIN_FALLBACK", "detail": "marketing uses default-workflow while development-workflow retains software gates"}
    ],
    "contract_digest": "",
}
TEST_VECTOR_RESPONSE["contract_digest"] = sha256_json(TEST_VECTOR_RESPONSE)

PINNED_LITERALS: dict[str, str] = {
    "dev_workflow_sha256": "sha256:0bac156b675676251dff72b3b39cd712df7ab09826215fc6a356482de7778c41",
    "default_workflow_sha256": "sha256:9dae38e13066dd141fbc9322ee39b54bf10d3b396948c7f7d24248ead77789a2",
    "verification_skill_sha256": "sha256:98ab3a06684281e54a720281053a28192591a4914924a6c5c12eaca9646939ef",
    "engineering_quality_sha256": "sha256:bece1dfeedfc941b30b4546f98914c483823a8ec8756b831f6d4af67e484f02b",
    "spec_artifact_sha256": "sha256:1a45234f2f14c411a607e8f4d6ee089c82cd05214406c079f02b7a74007928e9",
    "contract_digest": "sha256:f99ab87b582a1b3a11d85693978dea6cf2ff4cd8fd2b477ea7cf1275ead92af6",
}


def verify_vector() -> dict[str, Any]:
    """Verify pinned digests, pre-dispatch freshness traps, budget guards, and NFC collision checks."""
    # 1. NFC collision detection fails closed
    try:
        nfc_normalize({"e\u0301": 1, "\u00e9": 2})
    except ValueError as exc:
        if "CANONICAL_KEY_COLLISION" not in str(exc):
            raise
    else:
        raise AssertionError("Expected CANONICAL_KEY_COLLISION on NFD/NFC duplicate keys")

    # 2. Validate every resource_ref SHA256 format and complete coverage of selected workflows/skills
    ref_map = {r["id"]: r["content_sha256"] for r in TEST_VECTOR_RESPONSE["resource_refs"]}
    for wf in TEST_VECTOR_RESPONSE["applicable_workflows"]:
        assert wf["id"] in ref_map, f"Missing resource_ref for workflow {wf['id']}"
    for sk in TEST_VECTOR_RESPONSE["required_skills"] + TEST_VECTOR_RESPONSE["optional_skills"]:
        assert sk in ref_map, f"Missing resource_ref for skill {sk}"
    for val in ref_map.values():
        assert SHA256_RE.match(val), f"Invalid SHA256 format: {val}"

    assert ref_map["development-workflow"] == PINNED_LITERALS["dev_workflow_sha256"]
    assert ref_map["default-workflow"] == PINNED_LITERALS["default_workflow_sha256"]
    assert ref_map["verification-before-completion"] == PINNED_LITERALS["verification_skill_sha256"]
    assert ref_map["engineering-quality"] == PINNED_LITERALS["engineering_quality_sha256"]

    # 3. Exercise check_pre_dispatch_freshness across PASS and fail-closed rejections
    ev = TEST_VECTOR_REQUEST["reused_evidence"][0]
    auth_states = TEST_VECTOR_REQUEST["gate_review_state"]
    req_scopes = {"spec_review": "docs/DESIGN_SPEC.md"}

    ok, reason = check_pre_dispatch_freshness(ev, auth_states, req_scopes, SPEC_ARTIFACT_SHA, "wp03-v03-vector-01")
    assert ok and reason == "FRESH", (ok, reason)

    stale_ok, stale_reason = check_pre_dispatch_freshness(ev, auth_states, req_scopes, SPEC_ARTIFACT_DRIFT_SHA, "wp03-v03-vector-01")
    assert (not stale_ok) and stale_reason == "EVIDENCE_STALE", (stale_ok, stale_reason)

    wrong_scope_ev = dict(ev, reviewed_artifact_scope="README.md")
    scope_ok, scope_reason = check_pre_dispatch_freshness(wrong_scope_ev, auth_states, req_scopes, SPEC_ARTIFACT_SHA, "wp03-v03-vector-01")
    assert (not scope_ok) and scope_reason == "EVIDENCE_SCOPE_MISMATCH", (scope_ok, scope_reason)

    wrong_task_ok, wrong_task_reason = check_pre_dispatch_freshness(ev, auth_states, req_scopes, SPEC_ARTIFACT_SHA, "other-task")
    assert (not wrong_task_ok) and wrong_task_reason == "EVIDENCE_TASK_MISMATCH", (wrong_task_ok, wrong_task_reason)

    unreadable_ok, unreadable_reason = check_pre_dispatch_freshness(ev, auth_states, req_scopes, None, "wp03-v03-vector-01")
    assert (not unreadable_ok) and unreadable_reason == "EVIDENCE_UNREADABLE", (unreadable_ok, unreadable_reason)

    # 4. Exercise coordinator-owned review dispatch authorization predicate
    disp_ok, disp_reason = can_dispatch_review_round("pre_pr_review", auth_states)
    assert disp_ok and disp_reason == "AUTHORIZED", (disp_ok, disp_reason)

    cap_ok, cap_reason = can_dispatch_review_round(
        "pre_pr_review",
        {"pre_pr_review": {"owner": "coordinator", "rounds_used": 6, "hard_limit": 6, "in_flight": False}},
    )
    assert (not cap_ok) and cap_reason == "BLOCKED_AT_REVIEW_CAP", (cap_ok, cap_reason)

    ext_ok, ext_reason = can_dispatch_review_round(
        "pre_pr_review",
        {"pre_pr_review": {"owner": "coordinator", "rounds_used": 6, "hard_limit": 8, "user_extension_authorized": False}},
    )
    assert (not ext_ok) and ext_reason == "UNVERIFIED_BUDGET_EXTENSION", (ext_ok, ext_reason)

    inflight_ok, inflight_reason = can_dispatch_review_round(
        "pre_pr_review",
        {"pre_pr_review": {"owner": "coordinator", "rounds_used": 1, "hard_limit": 6, "in_flight": True}},
    )
    assert (not inflight_ok) and inflight_reason == "REVIEW_IN_FLIGHT", (inflight_ok, inflight_reason)

    missing_ok, missing_reason = can_dispatch_review_round("pre_pr_review", {}, gate_exists_in_project=True)
    assert (not missing_ok) and missing_reason == "GATE_STATE_MISSING", (missing_ok, missing_reason)

    neg_ok, neg_reason = can_dispatch_review_round(
        "pre_pr_review",
        {"pre_pr_review": {"owner": "coordinator", "rounds_used": -1, "hard_limit": 6}},
    )
    assert (not neg_ok) and neg_reason == "INVALID_BUDGET_STATE", (neg_ok, neg_reason)

    ext7_ok, ext7_reason = can_dispatch_review_round(
        "pre_pr_review",
        {"pre_pr_review": {"owner": "coordinator", "rounds_used": 7, "hard_limit": 8, "user_extension_authorized": True, "in_flight": False}},
    )
    assert ext7_ok and ext7_reason == "AUTHORIZED", (ext7_ok, ext7_reason)

    ext8_ok, ext8_reason = can_dispatch_review_round(
        "pre_pr_review",
        {"pre_pr_review": {"owner": "coordinator", "rounds_used": 8, "hard_limit": 8, "user_extension_authorized": True, "in_flight": False}},
    )
    assert (not ext8_ok) and ext8_reason == "BLOCKED_AT_REVIEW_CAP", (ext8_ok, ext8_reason)

    # 4b. Exercise fail-closed contradictory and ambiguous work_class routing
    c_ok, c_reason = validate_work_class_routing("non_development", True, ["marketing"])
    assert (not c_ok) and c_reason == "CONTRADICTORY_WORK_CLASS", (c_ok, c_reason)

    a_ok, a_reason = validate_work_class_routing("non_development", None, ["marketing"], "execution")
    assert (not a_ok) and a_reason == "BLOCKED_AMBIGUOUS_CODE_SCOPE", (a_ok, a_reason)

    m_ok, m_reason = validate_work_class_routing("mixed_work", True, ["development", "marketing"])
    assert m_ok and m_reason == "RETAIN_DEV_BASELINE", (m_ok, m_reason)

    # 5. Recompute contract_digest cleanly, assert pinned literal equality, and verify docs sync
    check_copy = dict(TEST_VECTOR_RESPONSE)
    recorded = check_copy["contract_digest"]
    check_copy["contract_digest"] = ""
    recomputed = sha256_json(check_copy)
    assert SHA256_RE.match(recorded) and recorded == recomputed == PINNED_LITERALS["contract_digest"], (
        f"contract_digest mismatch: {recorded} vs {recomputed} vs {PINNED_LITERALS['contract_digest']}"
    )

    from pathlib import Path
    arch_path = Path(__file__).resolve().parents[2] / "docs" / "ARCHITECTURE_DESIGN.md"
    if arch_path.exists():
        blocks = re.findall(r"```json\n(.*?)\n```", arch_path.read_text(encoding="utf-8"), flags=re.S)
        assert len(blocks) >= 2, "Expected request and response JSON vectors in ARCHITECTURE_DESIGN.md §4.2"
        doc_req = json.loads(blocks[0])
        doc_resp = json.loads(blocks[1])
        assert doc_req == TEST_VECTOR_REQUEST, "ARCHITECTURE_DESIGN.md §4.2 request vector drifted from verifier"
        assert doc_resp == TEST_VECTOR_RESPONSE, "ARCHITECTURE_DESIGN.md §4.2 response vector drifted from verifier"

    return {
        "spec_vector_v03": "PASS",
        "dev_workflow_sha256": DEV_WF_SHA,
        "default_workflow_sha256": DEFAULT_WF_SHA,
        "verification_skill_sha256": VERIF_SKILL_SHA,
        "engineering_quality_sha256": ENG_QUALITY_SHA,
        "spec_artifact_sha256": SPEC_ARTIFACT_SHA,
        "contract_digest": recorded,
        "freshness_traps_verified": ["FRESH", "EVIDENCE_STALE", "EVIDENCE_SCOPE_MISMATCH", "EVIDENCE_TASK_MISMATCH", "EVIDENCE_UNREADABLE"],
        "budget_guards_verified": ["AUTHORIZED", "BLOCKED_AT_REVIEW_CAP", "UNVERIFIED_BUDGET_EXTENSION", "REVIEW_IN_FLIGHT", "GATE_STATE_MISSING", "INVALID_BUDGET_STATE", "AUTHORIZED_EXT_7_OF_8", "BLOCKED_EXT_8_OF_8"],
        "routing_guards_verified": ["CONTRADICTORY_WORK_CLASS", "BLOCKED_AMBIGUOUS_CODE_SCOPE", "RETAIN_DEV_BASELINE"],
    }


def main() -> int:
    result = verify_vector()
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
