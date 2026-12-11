#!/usr/bin/env python3
"""Normative specification test probe for the AGC 0.3.0 Governance Resolution contract.

NOTE: This file is a standalone deterministic specification test probe (not a production AGC CLI).
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import tempfile
import unicodedata
from pathlib import Path
from typing import Any

SHA256_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
REQUIRED_GATE_STATE_FIELDS = frozenset(
    {"owner", "rounds_used", "soft_limit", "hard_limit", "in_flight", "user_extension_authorized"}
)


def _is_strict_bool(value: Any) -> bool:
    """Return True strictly for Python bool (never int/str)."""
    return type(value) is bool


def _is_strict_int(value: Any) -> bool:
    """Return True strictly for Python int, explicitly excluding bool/float/str."""
    return type(value) is int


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


def measure_workspace_artifact_digest(workspace_root: Path, rel_paths: list[str]) -> str | None:
    """Measure live workspace file SHA256 manifest cleanly; return None if missing or unreadable."""
    if not rel_paths or not workspace_root.is_dir():
        return None
    root_resolved = workspace_root.resolve()
    manifest: list[list[str]] = []
    for rel_path in rel_paths:
        if not isinstance(rel_path, str) or not rel_path or rel_path.startswith("/"):
            return None
        candidate = (root_resolved / rel_path).resolve()
        try:
            candidate.relative_to(root_resolved)
        except ValueError:
            return None
        if not candidate.is_file():
            return None
        try:
            content = candidate.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None
        manifest.append([rel_path, content])
    return compute_artifact_digest(manifest)


def check_pre_dispatch_freshness(
    evidence_item: dict[str, Any],
    authoritative_gate_state: dict[str, dict[str, Any]],
    required_scope_by_gate: dict[str, str],
    measured_artifact_digest: str | None,
    expected_task_id: str,
) -> tuple[bool, str]:
    """Fail-closed coordinator pre-dispatch check against authoritative state and live measured digest."""
    if not isinstance(evidence_item, dict) or not isinstance(authoritative_gate_state, dict):
        return False, "EVIDENCE_UNTRUSTED_GATE"

    gate_id = evidence_item.get("gate_id")
    if not isinstance(gate_id, str) or not gate_id or gate_id not in authoritative_gate_state:
        return False, "EVIDENCE_UNTRUSTED_GATE"

    auth = authoritative_gate_state[gate_id]
    if not isinstance(auth, dict):
        return False, "EVIDENCE_UNTRUSTED_GATE"
    if not isinstance(auth.get("owner"), str) or not auth["owner"].strip():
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
    if not isinstance(recorded_digest, str) or not SHA256_RE.match(recorded_digest):
        return False, "EVIDENCE_DIGEST_INVALID"
    if not isinstance(measured_artifact_digest, str) or not SHA256_RE.match(measured_artifact_digest):
        return False, "EVIDENCE_UNREADABLE"
    if measured_artifact_digest != recorded_digest or auth.get("artifact_digest") != recorded_digest:
        return False, "EVIDENCE_STALE"

    return True, "FRESH"


def can_dispatch_review_round(
    gate_id: str,
    authoritative_gate_state: dict[str, dict[str, Any]],
    gate_exists_in_project: bool = True,
    trusted_new_gate_authorized: bool = False,
) -> tuple[bool, str]:
    """Coordinator-owned sequential single-owner dispatch authorization with strict typing."""
    if not _is_strict_bool(gate_exists_in_project) or not _is_strict_bool(trusted_new_gate_authorized):
        return False, "INVALID_BUDGET_STATE"
    if not isinstance(gate_id, str) or not gate_id.strip() or not isinstance(authoritative_gate_state, dict):
        return False, "INVALID_BUDGET_STATE"

    if gate_id not in authoritative_gate_state:
        if gate_exists_in_project:
            return False, "GATE_STATE_MISSING"
        if not trusted_new_gate_authorized:
            return False, "UNTRUSTED_NEW_GATE_DECLARATION"
        return True, "AUTHORIZED_NEW_GATE"

    state = authoritative_gate_state[gate_id]
    if not isinstance(state, dict):
        return False, "INVALID_BUDGET_STATE"

    missing = sorted(REQUIRED_GATE_STATE_FIELDS - set(state.keys()))
    if missing:
        return False, "GATE_STATE_INCOMPLETE"

    owner = state["owner"]
    if not isinstance(owner, str) or not owner.strip():
        return False, "OWNER_CONFLICT_OR_UNSUPPORTED"

    if "concurrent_writers" in state:
        cw = state["concurrent_writers"]
        if not _is_strict_bool(cw):
            return False, "INVALID_BUDGET_STATE"
        if cw:
            return False, "OWNER_CONFLICT_OR_UNSUPPORTED"

    in_flight = state["in_flight"]
    if not _is_strict_bool(in_flight):
        return False, "INVALID_BUDGET_STATE"
    if in_flight:
        return False, "REVIEW_IN_FLIGHT"

    user_ext = state["user_extension_authorized"]
    if not _is_strict_bool(user_ext):
        return False, "INVALID_BUDGET_STATE"

    rounds_used = state["rounds_used"]
    soft_limit = state["soft_limit"]
    hard_limit = state["hard_limit"]
    if not (_is_strict_int(rounds_used) and _is_strict_int(soft_limit) and _is_strict_int(hard_limit)):
        return False, "INVALID_BUDGET_STATE"
    if rounds_used < 0 or soft_limit < 1 or hard_limit < 1 or soft_limit > hard_limit:
        return False, "INVALID_BUDGET_STATE"

    extensions_used = state.get("extensions_used", 0 if hard_limit <= 6 else 1)
    if not _is_strict_int(extensions_used) or extensions_used < 0:
        return False, "INVALID_BUDGET_STATE"
    if extensions_used > 1:
        return False, "EXTENSION_LIMIT_EXCEEDED"

    if hard_limit > 8:
        return False, "UNVERIFIED_BUDGET_EXTENSION"
    if hard_limit > 6 and (user_ext is not True or extensions_used == 0):
        return False, "UNVERIFIED_BUDGET_EXTENSION"

    effective_limit = hard_limit
    if "project_max_rounds" in state:
        pmr = state["project_max_rounds"]
        if not _is_strict_int(pmr) or pmr < 1:
            return False, "INVALID_BUDGET_STATE"
        effective_limit = min(effective_limit, pmr)

    if rounds_used >= effective_limit:
        return False, "BLOCKED_AT_REVIEW_CAP"

    return True, "AUTHORIZED"


def validate_work_class_routing(
    work_class: str,
    modifies_governed_code: Any,
    domains: list[str],
    stage: str = "execution",
    has_write_or_shell_tools: bool = False,
) -> tuple[bool, str]:
    """Fail-closed 3-dimensional routing check rejecting int/string booleans and contradictory scope."""
    if (
        not isinstance(work_class, str)
        or not isinstance(stage, str)
        or not stage.strip()
        or not _is_strict_bool(has_write_or_shell_tools)
        or not isinstance(domains, list)
        or not all(isinstance(d, str) and d.strip() for d in domains)
    ):
        return False, "INVALID_ROUTING_INPUT"

    if work_class == "non_development":
        if "development" in domains or modifies_governed_code is True:
            return False, "CONTRADICTORY_WORK_CLASS"
        if modifies_governed_code is None:
            if stage == "provisional":
                return True, "PROVISIONAL_UNRESOLVED"
            return False, "BLOCKED_AMBIGUOUS_CODE_SCOPE"
        if not _is_strict_bool(modifies_governed_code):
            return False, "INVALID_CODE_SCOPE_TYPE"
        # Literal False: Write/Shell capability alone never reclassifies non-dev work as dev
        return True, "ALLOW_NON_DEV_OR_DEFAULT_FALLBACK"

    if work_class in ("development", "mixed_work"):
        if modifies_governed_code is not None and not _is_strict_bool(modifies_governed_code):
            return False, "INVALID_CODE_SCOPE_TYPE"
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


def verify_doc_vector_sync(arch_path: Path) -> None:
    """Assert docs/ARCHITECTURE_DESIGN.md exists and its §4.2 request/response JSON blocks match exactly."""
    if not arch_path.is_file():
        raise FileNotFoundError(f"DOC_SYNC_MISSING_FILE: {arch_path}")

    text = arch_path.read_text(encoding="utf-8")
    sec_match = re.search(
        r"^### 4\.2\b[^\n]*\n(.*?)(?=^#{2,3}\s|\Z)",
        text,
        flags=re.MULTILINE | re.DOTALL,
    )
    if not sec_match:
        raise ValueError("DOC_SYNC_MISSING_SECTION_4_2")

    section = sec_match.group(1)
    req_match = re.search(r"TEST_VECTOR_REQUEST[^\n]*\n+\s*```json\n(.*?)\n```", section, flags=re.S)
    resp_match = re.search(r"TEST_VECTOR_RESPONSE[^\n]*\n+\s*```json\n(.*?)\n```", section, flags=re.S)
    if not req_match or not resp_match:
        raise ValueError("DOC_SYNC_MISSING_LABELED_VECTORS_IN_4_2")

    doc_req = json.loads(req_match.group(1))
    doc_resp = json.loads(resp_match.group(1))
    if doc_req != TEST_VECTOR_REQUEST:
        raise AssertionError("ARCHITECTURE_DESIGN.md §4.2 TEST_VECTOR_REQUEST drifted from verifier")
    if doc_resp != TEST_VECTOR_RESPONSE:
        raise AssertionError("ARCHITECTURE_DESIGN.md §4.2 TEST_VECTOR_RESPONSE drifted from verifier")


def verify_vector(arch_path: Path | None = None) -> dict[str, Any]:
    """Verify pinned digests, live workspace freshness traps, strict budget/routing guards, and §4.2 sync."""
    # 1. NFC collision detection fails closed
    try:
        nfc_normalize({"e\u0301": 1, "\u00e9": 2})
    except ValueError as exc:
        if "CANONICAL_KEY_COLLISION" not in str(exc):
            raise
    else:
        raise AssertionError("Expected CANONICAL_KEY_COLLISION on NFD/NFC duplicate keys")

    # 2. Validate resource_refs SHA256 formats, complete coverage, and ALL pinned literals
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
    assert SPEC_ARTIFACT_SHA == PINNED_LITERALS["spec_artifact_sha256"]
    assert TEST_VECTOR_REQUEST["reused_evidence"][0]["artifact_digest"] == PINNED_LITERALS["spec_artifact_sha256"]
    assert (
        TEST_VECTOR_REQUEST["gate_review_state"]["spec_review"]["artifact_digest"]
        == PINNED_LITERALS["spec_artifact_sha256"]
    )

    # 3. Exercise check_pre_dispatch_freshness via live temporary workspace file measurement
    ev = TEST_VECTOR_REQUEST["reused_evidence"][0]
    auth_states = TEST_VECTOR_REQUEST["gate_review_state"]
    req_scopes = {"spec_review": "docs/DESIGN_SPEC.md"}

    with tempfile.TemporaryDirectory(prefix="agc-v03-freshness-") as tmp:
        ws = Path(tmp)
        spec_file = ws / "docs" / "DESIGN_SPEC.md"
        spec_file.parent.mkdir(parents=True, exist_ok=True)
        spec_file.write_text(SOURCES["spec_artifact_manifest"][0][1], encoding="utf-8")

        measured_fresh = measure_workspace_artifact_digest(ws, ["docs/DESIGN_SPEC.md"])
        ok, reason = check_pre_dispatch_freshness(ev, auth_states, req_scopes, measured_fresh, "wp03-v03-vector-01")
        assert ok and reason == "FRESH", (ok, reason)

        spec_file.write_text(SOURCES["spec_artifact_modified_manifest"][0][1], encoding="utf-8")
        measured_drifted = measure_workspace_artifact_digest(ws, ["docs/DESIGN_SPEC.md"])
        stale_ok, stale_reason = check_pre_dispatch_freshness(
            ev, auth_states, req_scopes, measured_drifted, "wp03-v03-vector-01"
        )
        assert (not stale_ok) and stale_reason == "EVIDENCE_STALE", (stale_ok, stale_reason)

        spec_file.unlink()
        measured_missing = measure_workspace_artifact_digest(ws, ["docs/DESIGN_SPEC.md"])
        unreadable_ok, unreadable_reason = check_pre_dispatch_freshness(
            ev, auth_states, req_scopes, measured_missing, "wp03-v03-vector-01"
        )
        assert (not unreadable_ok) and unreadable_reason == "EVIDENCE_UNREADABLE", (unreadable_ok, unreadable_reason)

    wrong_scope_ev = dict(ev, reviewed_artifact_scope="README.md")
    scope_ok, scope_reason = check_pre_dispatch_freshness(
        wrong_scope_ev, auth_states, req_scopes, SPEC_ARTIFACT_SHA, "wp03-v03-vector-01"
    )
    assert (not scope_ok) and scope_reason == "EVIDENCE_SCOPE_MISMATCH", (scope_ok, scope_reason)

    wrong_task_ok, wrong_task_reason = check_pre_dispatch_freshness(
        ev, auth_states, req_scopes, SPEC_ARTIFACT_SHA, "other-task"
    )
    assert (not wrong_task_ok) and wrong_task_reason == "EVIDENCE_TASK_MISMATCH", (wrong_task_ok, wrong_task_reason)

    # 4. Exercise strict coordinator-owned review dispatch authorization predicate
    disp_ok, disp_reason = can_dispatch_review_round("pre_pr_review", auth_states)
    assert disp_ok and disp_reason == "AUTHORIZED", (disp_ok, disp_reason)

    base_state = {
        "owner": "coordinator",
        "rounds_used": 0,
        "soft_limit": 3,
        "hard_limit": 6,
        "in_flight": False,
        "user_extension_authorized": False,
    }
    assert can_dispatch_review_round("pre_pr_review", {"pre_pr_review": {"owner": "coordinator"}}) == (
        False,
        "GATE_STATE_INCOMPLETE",
    )
    assert can_dispatch_review_round(
        "pre_pr_review", {"pre_pr_review": dict(base_state, rounds_used=6)}
    ) == (False, "BLOCKED_AT_REVIEW_CAP")
    assert can_dispatch_review_round(
        "pre_pr_review", {"pre_pr_review": dict(base_state, rounds_used=6, hard_limit=8, user_extension_authorized=False)}
    ) == (False, "UNVERIFIED_BUDGET_EXTENSION")
    assert can_dispatch_review_round(
        "pre_pr_review", {"pre_pr_review": dict(base_state, rounds_used=6, hard_limit=8, user_extension_authorized="false")}
    ) == (False, "INVALID_BUDGET_STATE")
    assert can_dispatch_review_round(
        "pre_pr_review", {"pre_pr_review": dict(base_state, rounds_used=True)}
    ) == (False, "INVALID_BUDGET_STATE")
    assert can_dispatch_review_round(
        "pre_pr_review", {"pre_pr_review": dict(base_state, rounds_used=1, in_flight=True)}
    ) == (False, "REVIEW_IN_FLIGHT")
    assert can_dispatch_review_round("pre_pr_review", {}, gate_exists_in_project=True) == (False, "GATE_STATE_MISSING")
    assert can_dispatch_review_round(
        "brand_new_gate", {}, gate_exists_in_project=False, trusted_new_gate_authorized=False
    ) == (False, "UNTRUSTED_NEW_GATE_DECLARATION")
    assert can_dispatch_review_round(
        "brand_new_gate", {}, gate_exists_in_project=False, trusted_new_gate_authorized=True
    ) == (True, "AUTHORIZED_NEW_GATE")
    assert can_dispatch_review_round(
        "pre_pr_review", {"pre_pr_review": dict(base_state, rounds_used=7, hard_limit=8, user_extension_authorized=True)}
    ) == (True, "AUTHORIZED")
    assert can_dispatch_review_round(
        "pre_pr_review", {"pre_pr_review": dict(base_state, rounds_used=8, hard_limit=8, user_extension_authorized=True)}
    ) == (False, "BLOCKED_AT_REVIEW_CAP")

    # 4b. Exercise strict boolean and work_class routing traps
    assert validate_work_class_routing("non_development", True, ["marketing"]) == (False, "CONTRADICTORY_WORK_CLASS")
    assert validate_work_class_routing("non_development", None, ["marketing"], "execution") == (
        False,
        "BLOCKED_AMBIGUOUS_CODE_SCOPE",
    )
    assert validate_work_class_routing("non_development", None, ["marketing"], "provisional") == (
        True,
        "PROVISIONAL_UNRESOLVED",
    )
    for bad_val in (0, 1, "false", "true", 1.0, [], {}):
        assert validate_work_class_routing("non_development", bad_val, ["marketing"], "execution") == (
            False,
            "INVALID_CODE_SCOPE_TYPE",
        ), bad_val
    assert validate_work_class_routing(
        "non_development", False, ["marketing"], "execution", has_write_or_shell_tools=True
    ) == (True, "ALLOW_NON_DEV_OR_DEFAULT_FALLBACK")
    assert validate_work_class_routing("mixed_work", True, ["development", "marketing"]) == (
        True,
        "RETAIN_DEV_BASELINE",
    )

    # 5. Recompute contract_digest cleanly, assert pinned literal equality, and enforce §4.2 doc sync
    check_copy = dict(TEST_VECTOR_RESPONSE)
    recorded = check_copy["contract_digest"]
    check_copy["contract_digest"] = ""
    recomputed = sha256_json(check_copy)
    assert SHA256_RE.match(recorded) and recorded == recomputed == PINNED_LITERALS["contract_digest"], (
        f"contract_digest mismatch: {recorded} vs {recomputed} vs {PINNED_LITERALS['contract_digest']}"
    )

    resolved_arch = arch_path or (Path(__file__).resolve().parents[2] / "docs" / "ARCHITECTURE_DESIGN.md")
    verify_doc_vector_sync(resolved_arch)

    return {
        "spec_vector_v03": "PASS",
        "probe_notice": "normative_spec_test_probe_only_not_production_cli",
        "dev_workflow_sha256": DEV_WF_SHA,
        "default_workflow_sha256": DEFAULT_WF_SHA,
        "verification_skill_sha256": VERIF_SKILL_SHA,
        "engineering_quality_sha256": ENG_QUALITY_SHA,
        "spec_artifact_sha256": SPEC_ARTIFACT_SHA,
        "contract_digest": recorded,
        "freshness_traps_verified": [
            "FRESH_LIVE_WORKSPACE",
            "EVIDENCE_STALE_LIVE_WORKSPACE",
            "EVIDENCE_UNREADABLE_LIVE_WORKSPACE",
            "EVIDENCE_SCOPE_MISMATCH",
            "EVIDENCE_TASK_MISMATCH",
        ],
        "budget_guards_verified": [
            "AUTHORIZED",
            "GATE_STATE_INCOMPLETE",
            "BLOCKED_AT_REVIEW_CAP",
            "UNVERIFIED_BUDGET_EXTENSION",
            "INVALID_BUDGET_STATE",
            "REVIEW_IN_FLIGHT",
            "GATE_STATE_MISSING",
            "UNTRUSTED_NEW_GATE_DECLARATION",
            "AUTHORIZED_NEW_GATE",
            "AUTHORIZED_EXT_7_OF_8",
            "BLOCKED_EXT_8_OF_8",
        ],
        "routing_guards_verified": [
            "CONTRADICTORY_WORK_CLASS",
            "BLOCKED_AMBIGUOUS_CODE_SCOPE",
            "PROVISIONAL_UNRESOLVED",
            "INVALID_CODE_SCOPE_TYPE",
            "ALLOW_NON_DEV_OR_DEFAULT_FALLBACK",
            "RETAIN_DEV_BASELINE",
        ],
    }


def main() -> int:
    result = verify_vector()
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
