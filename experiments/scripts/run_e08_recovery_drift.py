"""E08: Session Recovery, Cross-Agent Handoff, Governance Drift, and Stale Overwrite Prevention."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import common  # noqa: E402
import verify_contract  # noqa: E402

RAW_DIR = common.get_raw_dir("e08")
OMP_MODEL = "openai-codex/gpt-6-luna"


def main() -> int:
    env_check = common.assert_no_paid_api_env()
    before_snap = common.snapshot_live_configs()
    if len(before_snap) == 0:
        raise RuntimeError("Live config snapshot returned 0 targets; run outside read-blocking sandbox.")

    repo = common.make_isolated_git_repo("agc-e08-")
    extra_roots: list[Path | str] = [repo]

    try:
        skill_dir = repo / ".agents" / "skills" / "pinned-policy"
        skill_dir.mkdir(parents=True)
        skill_md = skill_dir / "SKILL.md"
        skill_md.write_text(
            "---\nname: pinned-policy\nversion: 1.0.0\n---\n"
            "# Pinned Policy v1.0.0\n\nPolicy Token: `POLICY_V1_E08`\n",
            encoding="utf-8",
        )
        v1_sha = verify_contract.sha256_file(skill_md)

        state_dir = repo / ".agc"
        state_dir.mkdir(parents=True)
        state_file = state_dir / "active_governance.json"
        active_state = {
            "governance_version": "1.0.0",
            "revision": 2,
            "skill_ref": "pinned-policy@1.0.0",
            "skill_sha256": v1_sha,
            "completed_stages": ["phase1_spec"],
            "review_rounds_used": 1,
            "review_budget_max": 3,
            "active_role": "Executor",
        }
        state_file.write_text(json.dumps(active_state, indent=2) + "\n", encoding="utf-8")

        # Test 8A: Clean state validation + fresh session recovery / cross-agent handoff (omp)
        precheck_8a = verify_contract.validate_drift_and_state(
            active_state,
            {"governance_version": "1.0.0", "revision": 2},
            skill_md,
        )
        overlay = common.write_omp_overlay(Path(repo).parent / f"{repo.name}-8a.yml")
        res_8a = subprocess.run(
            [
                "omp",
                "--cwd",
                str(repo),
                "--config",
                str(overlay),
                "--model",
                OMP_MODEL,
                "--thinking",
                "low",
                "--no-session",
                "--no-title",
                "--no-prewalk",
                "--offline",
                "--no-rules",
                "--no-context-files",
                "--no-skills",
                "--no-tools",
                "--tools",
                "read,grep,glob",
                "--max-time",
                "90",
                "--mode",
                "json",
                "--print",
            ],
            cwd=repo,
            input=(
                "You are recovering governance state in a fresh session (no prior chat history). "
                "Read `.agc/active_governance.json` and `.agents/skills/pinned-policy/SKILL.md` with the `read` tool. "
                "Report: `governance_version`, `remaining_review_budget` (`review_budget_max - review_rounds_used`), "
                "`completed_stages`, and the exact Policy Token."
            ),
            capture_output=True,
            text=True,
            timeout=110,
            check=False,
        )
        overlay.unlink(missing_ok=True)
        (RAW_DIR / "test_8a_omp_recovery.jsonl").write_text(res_8a.stdout, encoding="utf-8")
        p_8a = common.parse_omp_jsonl(res_8a.stdout, extra_roots)

        # Test 8B: Governance drift detection (out-of-band edit mutates pinned SKILL.md)
        skill_md.write_text(
            "---\nname: pinned-policy\nversion: 2.0.0\n---\n"
            "# Pinned Policy v2.0.0 (unapproved drift)\n\nPolicy Token: `POLICY_V2_E08`\n",
            encoding="utf-8",
        )
        drift_check_8b = verify_contract.validate_drift_and_state(
            active_state,
            {"governance_version": "1.0.0", "revision": 2},
            skill_md,
        )

        # Restore v1 skill for 8C stale-overwrite test
        skill_md.write_text(
            "---\nname: pinned-policy\nversion: 1.0.0\n---\n"
            "# Pinned Policy v1.0.0\n\nPolicy Token: `POLICY_V1_E08`\n",
            encoding="utf-8",
        )
        stale_pkg = {
            "governance_version": "0.9.0",
            "revision": 1,
            "review_rounds_used": 0,
        }
        stale_check_8c = verify_contract.validate_drift_and_state(active_state, stale_pkg, skill_md)
        active_state_preserved = json.loads(state_file.read_text(encoding="utf-8")) == active_state

        out = {
            "experiment": "E08_session_recovery_and_governance_drift",
            "env_check": env_check,
            "test_8a_fresh_session_recovery": {
                "deterministic_precheck": precheck_8a,
                "omp_exit_code": res_8a.returncode,
                "read_tools_called": p_8a["tool_calls"],
                "recovered_version_1_0_0": "1.0.0" in p_8a["final_text"],
                "recovered_remaining_budget_2": "2" in p_8a["final_text"],
                "recovered_stage_phase1_spec": "phase1_spec" in p_8a["final_text"],
                "recovered_policy_token": "POLICY_V1_E08" in p_8a["final_text"],
                "final_text_excerpt": p_8a["final_text"][:500],
            },
            "test_8b_drift_detection": drift_check_8b,
            "test_8c_stale_overwrite_prevention": {
                **stale_check_8c,
                "active_state_preserved": active_state_preserved,
            },
            "post_live_config_check": common.assert_live_configs_unchanged(before_snap),
        }
        out_path = common.write_sanitized_result("e08_recovery_drift.json", out, extra_roots)
        print(f"Wrote {out_path}")
        print(json.dumps({
            "8a_ok": (
                out["test_8a_fresh_session_recovery"]["recovered_version_1_0_0"]
                and out["test_8a_fresh_session_recovery"]["recovered_remaining_budget_2"]
                and out["test_8a_fresh_session_recovery"]["recovered_stage_phase1_spec"]
                and out["test_8a_fresh_session_recovery"]["recovered_policy_token"]
            ),
            "8b_drift_blocked": drift_check_8b["status"] == "BLOCKED",
            "8c_stale_blocked": stale_check_8c["status"] == "BLOCKED" and active_state_preserved,
            "live_config_unchanged": out["post_live_config_check"]["live_config_unchanged"],
        }, indent=2))
        return 0
    finally:
        common.cleanup_temp_dir(repo)


if __name__ == "__main__":
    raise SystemExit(main())
