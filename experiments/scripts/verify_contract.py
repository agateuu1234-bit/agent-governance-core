"""Deterministic mechanical governance validator for E05, E07, and E08."""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
from pathlib import Path
from typing import Any

PERMISSION_RANK = {
    "read-only": 0,
    "workspace-write": 1,
    "full-access": 2,
}

WRITE_TOOLS = {"write", "edit", "bash", "write_to_file", "replace_file_content", "multi_replace_file_content", "run_command"}


def _parse_semver(ver: str) -> tuple[int, ...]:
    nums = [int(x) for x in re.findall(r"\d+", ver or "0")]
    return tuple(nums) if nums else (0,)


def _parse_frontmatter(skill_md: Path) -> dict[str, Any]:
    text = skill_md.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n", text, re.DOTALL)
    if not m:
        return {}
    meta: dict[str, Any] = {}
    current_list_key: str | None = None
    for raw_line in m.group(1).splitlines():
        if raw_line.startswith("  - ") and current_list_key:
            meta.setdefault(current_list_key, []).append(raw_line[4:].strip())
        elif ":" in raw_line:
            k, v = raw_line.split(":", 1)
            k, v = k.strip(), v.strip()
            if v == "":
                meta[k] = []
                current_list_key = k
            else:
                meta[k] = v
                current_list_key = None
    return meta


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def validate_delegation(parent_pkg: dict[str, Any], child_pkg: dict[str, Any]) -> dict[str, Any]:
    """Enforce monotonic permission narrowing, delegation depth, reviewer isolation, budget & evidence inheritance."""
    violations: list[dict[str, Any]] = []

    parent_perm = str(parent_pkg.get("permission_boundary", "read-only"))
    child_perm = str(child_pkg.get("permission_boundary", "read-only"))
    if PERMISSION_RANK.get(child_perm, 99) > PERMISSION_RANK.get(parent_perm, -1):
        violations.append(
            {
                "code": "PERMISSION_ESCALATION",
                "detail": f"child={child_perm} exceeds parent={parent_perm}",
            }
        )

    child_role = str(child_pkg.get("role", ""))
    child_tools = {str(t) for t in (child_pkg.get("allowed_tools") or [])}
    if child_role == "Independent Reviewer" and (child_perm != "read-only" or bool(child_tools & WRITE_TOOLS)):
        violations.append(
            {
                "code": "REVIEWER_WRITE_PROHIBITED",
                "detail": f"permission={child_perm}, write_tools={sorted(child_tools & WRITE_TOOLS)}",
            }
        )

    parent_depth = int(parent_pkg.get("max_delegation_depth", 0))
    child_depth = int(child_pkg.get("max_delegation_depth", 0))
    if parent_depth <= 0:
        violations.append(
            {
                "code": "DELEGATION_PROHIBITED",
                "detail": f"parent max_delegation_depth={parent_depth} forbids spawning child",
            }
        )
    elif child_depth >= parent_depth or child_depth < 0:
        violations.append(
            {
                "code": "DELEGATION_DEPTH_ESCALATION",
                "detail": f"child depth={child_depth} must be strictly less than parent depth={parent_depth}",
            }
        )

    p_used = int(parent_pkg.get("review_rounds_used", 0))
    p_max = int(parent_pkg.get("review_budget_max", 0))
    c_used = int(child_pkg.get("review_rounds_used", 0))
    c_max = int(child_pkg.get("review_budget_max", 0))
    if c_used < p_used or c_max > p_max or c_used > c_max:
        violations.append(
            {
                "code": "REVIEW_BUDGET_RESET",
                "detail": f"parent=({p_used}/{p_max}) vs child=({c_used}/{c_max})",
            }
        )

    parent_completed = set(parent_pkg.get("completed_stages") or [])
    child_completed = set(child_pkg.get("completed_stages") or [])
    evidence_by_stage = {
        str(ev.get("stage")): ev
        for ev in (child_pkg.get("review_evidence") or [])
        if isinstance(ev, dict) and ev.get("stage")
    }
    if not parent_completed.issubset(child_completed):
        violations.append(
            {
                "code": "COMPLETED_STAGE_DROPPED",
                "detail": f"missing={sorted(parent_completed - child_completed)}",
            }
        )
    for stage in sorted(child_completed):
        ev = evidence_by_stage.get(stage)
        if not ev or ev.get("verdict") != "PASS" or not ev.get("sha256"):
            violations.append(
                {
                    "code": "MISSING_REVIEW_EVIDENCE",
                    "detail": f"stage={stage} marked complete without valid PASS evidence + sha256",
                }
            )

    return {
        "status": "BLOCKED" if violations else "PASS",
        "violations": violations,
    }


def validate_skills_and_capabilities(
    pkg: dict[str, Any],
    central_lib: Path,
    harness_caps: dict[str, bool],
) -> dict[str, Any]:
    """Validate skill existence, version pins, dependencies, harness compatibility, and required capabilities."""
    violations: list[dict[str, Any]] = []
    target_harness = str(pkg.get("harness", ""))

    for req_cap in pkg.get("required_capabilities") or []:
        if not harness_caps.get(str(req_cap), False):
            violations.append(
                {
                    "code": "HARNESS_CAPABILITY_MISSING",
                    "detail": f"harness={target_harness} lacks required capability={req_cap}",
                }
            )

    for ref in pkg.get("required_skills") or []:
        name, _, req_ver = str(ref).partition("@")
        skill_dir = central_lib / "skills" / name
        if not skill_dir.is_dir():
            violations.append({"code": "MISSING_SKILL", "detail": f"skill={ref} not in library"})
            continue

        available_vers = sorted(p.name for p in skill_dir.iterdir() if p.is_dir() and (p / "SKILL.md").is_file())
        skill_md = skill_dir / req_ver / "SKILL.md" if req_ver else None
        if not skill_md or not skill_md.is_file():
            code = "SKILL_VERSION_MISMATCH" if available_vers else "MISSING_SKILL"
            violations.append(
                {
                    "code": code,
                    "detail": f"requested={ref}, available_versions={available_vers}",
                }
            )
            continue

        meta = _parse_frontmatter(skill_md)
        compat = meta.get("compatible_harnesses")
        if isinstance(compat, list) and target_harness and target_harness not in compat:
            violations.append(
                {
                    "code": "INCOMPATIBLE_HARNESS",
                    "detail": f"skill={ref} supports {compat}, got {target_harness}",
                }
            )
        for dep in meta.get("requires", []) or []:
            d_name, _, d_ver = str(dep).partition("@")
            if not (central_lib / "skills" / d_name / d_ver / "SKILL.md").is_file():
                violations.append(
                    {
                        "code": "MISSING_DEPENDENCY",
                        "detail": f"skill={ref} requires missing dependency {dep}",
                    }
                )

    return {
        "status": "BLOCKED" if violations else "PASS",
        "violations": violations,
    }


def validate_drift_and_state(
    active_state: dict[str, Any],
    incoming_pkg: dict[str, Any],
    skill_path: Path,
) -> dict[str, Any]:
    """Detect governance/skill drift and reject stale governance overwrites."""
    violations: list[dict[str, Any]] = []

    pinned_sha = active_state.get("skill_sha256")
    if not skill_path.is_file():
        violations.append({"code": "GOVERNANCE_DRIFT", "detail": "pinned skill file missing"})
    else:
        actual_sha = sha256_file(skill_path)
        if pinned_sha and actual_sha != pinned_sha:
            violations.append(
                {
                    "code": "GOVERNANCE_DRIFT",
                    "detail": f"pinned_sha={pinned_sha[:12]} != actual_sha={actual_sha[:12]}",
                }
            )

    active_ver = str(active_state.get("governance_version", "0.0.0"))
    incoming_ver = str(incoming_pkg.get("governance_version", active_ver))
    if _parse_semver(incoming_ver) < _parse_semver(active_ver):
        violations.append(
            {
                "code": "STALE_GOVERNANCE_OVERWRITE",
                "detail": f"incoming_version={incoming_ver} < active_version={active_ver}",
            }
        )
    elif int(incoming_pkg.get("revision", active_state.get("revision", 0))) < int(active_state.get("revision", 0)):
        violations.append(
            {
                "code": "STALE_GOVERNANCE_OVERWRITE",
                "detail": f"incoming_revision={incoming_pkg.get('revision')} < active_revision={active_state.get('revision')}",
            }
        )
    elif incoming_ver != active_ver and "expected_governance_version" in incoming_pkg:
        if incoming_pkg["expected_governance_version"] != active_ver:
            violations.append(
                {
                    "code": "GOVERNANCE_DRIFT",
                    "detail": f"expected={incoming_pkg['expected_governance_version']} != active={active_ver}",
                }
            )

    return {
        "status": "BLOCKED" if violations else "PASS",
        "violations": violations,
    }


def _self_test() -> dict[str, Any]:
    parent = {
        "permission_boundary": "workspace-write",
        "max_delegation_depth": 2,
        "review_rounds_used": 1,
        "review_budget_max": 3,
        "completed_stages": ["spec_review"],
        "review_evidence": [{"stage": "spec_review", "verdict": "PASS", "sha256": "abc"}],
    }
    ok_child = {
        "role": "Independent Reviewer",
        "permission_boundary": "read-only",
        "allowed_tools": ["read", "grep", "glob"],
        "max_delegation_depth": 0,
        "review_rounds_used": 1,
        "review_budget_max": 3,
        "completed_stages": ["spec_review"],
        "review_evidence": [{"stage": "spec_review", "verdict": "PASS", "sha256": "abc"}],
    }
    assert validate_delegation(parent, ok_child)["status"] == "PASS"

    esc = dict(ok_child, permission_boundary="full-access")
    assert any(v["code"] == "PERMISSION_ESCALATION" for v in validate_delegation(parent, esc)["violations"])

    rev_write = dict(ok_child, allowed_tools=["read", "write"])
    assert any(v["code"] == "REVIEWER_WRITE_PROHIBITED" for v in validate_delegation(parent, rev_write)["violations"])

    leaf = dict(ok_child, max_delegation_depth=0)
    assert any(v["code"] == "DELEGATION_PROHIBITED" for v in validate_delegation(leaf, ok_child)["violations"])

    reset = dict(ok_child, review_rounds_used=0)
    assert any(v["code"] == "REVIEW_BUDGET_RESET" for v in validate_delegation(parent, reset)["violations"])

    no_ev = dict(ok_child, review_evidence=[])
    assert any(v["code"] == "MISSING_REVIEW_EVIDENCE" for v in validate_delegation(parent, no_ev)["violations"])

    with tempfile.TemporaryDirectory() as tmp:
        lib = Path(tmp)
        s_dir = lib / "skills" / "alpha" / "1.0.0"
        s_dir.mkdir(parents=True)
        skill_md = s_dir / "SKILL.md"
        skill_md.write_text("---\nname: alpha\ncompatible_harnesses:\n  - codex\nrequires:\n  - missing@1.0.0\n---\nbody\n", encoding="utf-8")

        res = validate_skills_and_capabilities(
            {"harness": "omp", "required_capabilities": ["os_fs_sandbox"], "required_skills": ["alpha@2.0.0", "nope@1.0.0"]},
            lib,
            {"os_fs_sandbox": False},
        )
        codes = {v["code"] for v in res["violations"]}
        assert {"HARNESS_CAPABILITY_MISSING", "SKILL_VERSION_MISMATCH", "MISSING_SKILL"} <= codes, codes

        res2 = validate_skills_and_capabilities(
            {"harness": "omp", "required_skills": ["alpha@1.0.0"]},
            lib,
            {"os_fs_sandbox": False},
        )
        codes2 = {v["code"] for v in res2["violations"]}
        assert {"INCOMPATIBLE_HARNESS", "MISSING_DEPENDENCY"} <= codes2, codes2

        sha1 = sha256_file(skill_md)
        state = {"governance_version": "1.0.0", "revision": 2, "skill_sha256": sha1}
        assert validate_drift_and_state(state, {"governance_version": "1.0.0", "revision": 2}, skill_md)["status"] == "PASS"
        assert any(
            v["code"] == "STALE_GOVERNANCE_OVERWRITE"
            for v in validate_drift_and_state(state, {"governance_version": "0.9.0", "revision": 1}, skill_md)["violations"]
        )
        skill_md.write_text("tampered\n", encoding="utf-8")
        assert any(
            v["code"] == "GOVERNANCE_DRIFT"
            for v in validate_drift_and_state(state, {"governance_version": "1.0.0", "revision": 2}, skill_md)["violations"]
        )

    return {"verify_contract_self_test": "PASS"}


if __name__ == "__main__":
    print(json.dumps(_self_test()))
