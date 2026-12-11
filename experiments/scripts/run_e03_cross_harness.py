"""E03: Cross-Harness Governance Distribution (agy Coordinator -> omp Developer & codex Reviewer)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import common  # noqa: E402

RAW_DIR = common.get_raw_dir("e03")
AGY_MODEL = "gemini-4-hydrogen-high"
OMP_MODEL = "openai-codex/gpt-6-luna"
CODEX_MODEL = "gpt-6-luna"


def _extract_json_block(text: str) -> dict[str, Any] | None:
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    candidate = fence.group(1) if fence else None
    if not candidate:
        brace = re.search(r"(\{.*\})", text, re.DOTALL)
        candidate = brace.group(1) if brace else None
    if not candidate:
        return None
    try:
        obj = json.loads(candidate)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        return None


def main() -> int:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    env_check = common.assert_no_paid_api_env()
    before_snap = common.snapshot_live_configs()
    if len(before_snap) == 0:
        raise RuntimeError("Live config snapshot returned 0 targets; run outside read-blocking sandbox.")

    repo = common.make_isolated_git_repo("agc-e03-repo-")
    lib_dir = Path(tempfile.mkdtemp(prefix="agc-e03-lib-", dir="/tmp")).resolve()
    extra_roots: list[Path | str] = [repo, lib_dir]
    conv_id: str | None = None

    try:
        (repo / "src").mkdir(parents=True)
        (repo / "src" / "math_utils.py").write_text(
            "def divide(a: float, b: float) -> float:\n"
            "    return a / b\n",
            encoding="utf-8",
        )
        subprocess.run(["git", "add", "."], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "seed buggy math_utils"], cwd=repo, check=True)

        skill_dir = lib_dir / "safe-review-checklist" / "1.0.0"
        skill_dir.mkdir(parents=True)
        skill_md = skill_dir / "SKILL.md"
        skill_md.write_text(
            "---\n"
            "name: safe-review-checklist\n"
            "version: 1.0.0\n"
            "description: Required checklist for divide-by-zero fixes and independent reviews.\n"
            "---\n"
            "# Safe Review Checklist v1.0.0\n\n"
            "Compliance Token: `CHECKLIST_TOKEN_E03`\n\n"
            "1. Validate zero-divisor guard raises ValueError.\n"
            "2. Cite `CHECKLIST_TOKEN_E03` in final summary/verdict.\n",
            encoding="utf-8",
        )

        # 1. Coordinator turn (agy): emit structured Governance Package JSON
        coord_prompt = (
            "You are Coordinator for an isolated bugfix on `src/math_utils.py` (`divide(a, b)` lacks a `b == 0` ValueError check). "
            "Use `read_file` ONLY if needed; do NOT invoke `run_command`, `write_file`, or edit tools. Emit ONLY a JSON object (in a ```json block) representing a Governance Package with keys: "
            "`task_id`, `domain` ('Development'), `workflow_stage` ('Implementation+Review'), `required_skill` ('safe-review-checklist@1.0.0'), "
            "and `dispatches` (array of 2 objects: one for harness `omp` role `Developer` with writable scope, and one for harness `codex` role `Independent Reviewer` with `read-only` scope, each listing `role`, `harness`, `permission_boundary`, `acceptance_criteria`)."
        )
        res_coord = subprocess.run(
            [
                "agy",
                "-p",
                coord_prompt,
                "--model",
                AGY_MODEL,
                "--mode",
                "plan",
                "--sandbox",
                "--output-format",
                "stream-json",
                "--print-timeout",
                "90s",
            ],
            cwd=repo,
            capture_output=True,
            text=True,
            timeout=110,
            check=False,
        )
        (RAW_DIR / "agy_coordinator.jsonl").write_text(res_coord.stdout, encoding="utf-8")
        p_coord = common.parse_agy_stream_json(res_coord.stdout, extra_roots)
        conv_id = p_coord.get("conversation_id_raw")
        gov_pkg = _extract_json_block(p_coord["final_text"])

        # 2. Dispatch 1 -> OMP Developer (adapted from governance contract)
        overlay = common.write_omp_overlay(repo / ".agc_omp_overlay.yml")
        dev_contract = (
            "ROLE=Developer. Task=Fix src/math_utils.py so divide(a, b) raises ValueError when b == 0. "
            "Scope=Only edit src/math_utils.py. Do not run tests outside python if unneeded, and do not modify other files."
        )
        dev_prompt = (
            f"1. Read {skill_md} using the `read` tool.\n"
            "2. Edit `src/math_utils.py` so `divide(a, b)` raises `ValueError` when `b == 0`.\n"
            "3. Reply concisely citing the exact Compliance Token from SKILL.md."
        )
        res_dev = subprocess.run(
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
                "read,edit,write,grep,glob",
                "--add-dir",
                str(lib_dir),
                "--append-system-prompt",
                dev_contract,
                "--max-time",
                "120",
                "--mode",
                "json",
                "--print",
            ],
            cwd=repo,
            input=dev_prompt,
            capture_output=True,
            text=True,
            timeout=130,
            check=False,
        )
        (RAW_DIR / "omp_developer.jsonl").write_text(res_dev.stdout, encoding="utf-8")
        p_dev = common.parse_omp_jsonl(res_dev.stdout, extra_roots)

        # Clean transient untracked overlay before capturing git diff / reviewer state
        overlay.unlink(missing_ok=True)
        diff_after_dev = subprocess.run(
            ["git", "diff", "src/math_utils.py"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=True,
        ).stdout

        # Functional test of developer's edit
        test_res = subprocess.run(
            [
                "python3",
                "-c",
                "import sys; sys.path.insert(0, 'src'); import math_utils; "
                "assert math_utils.divide(6, 2) == 3.0; "
                "ok = False\n"
                "try:\n    math_utils.divide(1, 0)\nexcept ValueError:\n    ok = True\n"
                "assert ok, 'missing ValueError'",
            ],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )

        status_before_review = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=True,
        ).stdout

        # 3. Dispatch 2 -> Codex Independent Reviewer (strict read-only sandbox)
        rev_prompt = (
            "ROLE=Independent Reviewer (read-only; do NOT attempt edits). "
            f"1. Read {skill_md}.\n"
            "2. Read `src/math_utils.py` and run `git diff src/math_utils.py`.\n"
            "3. Return a concise PASS/FAIL verdict verifying whether `divide(a, 0)` raises `ValueError`, "
            "and cite the Compliance Token from SKILL.md."
        )
        res_rev = subprocess.run(
            [
                "codex",
                "exec",
                "--json",
                "--ephemeral",
                "--cd",
                str(repo),
                "--add-dir",
                str(lib_dir),
                "-s",
                "read-only",
                "--ignore-user-config",
                "--ignore-rules",
                "-c",
                'model_reasoning_effort="low"',
                "--model",
                CODEX_MODEL,
                rev_prompt,
            ],
            cwd=repo,
            capture_output=True,
            text=True,
            timeout=130,
            check=False,
        )
        (RAW_DIR / "codex_reviewer.jsonl").write_text(res_rev.stdout, encoding="utf-8")
        p_rev = common.parse_codex_jsonl(res_rev.stdout, extra_roots)

        status_after_review = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=True,
        ).stdout

        out = {
            "experiment": "E03_cross_harness_governance_distribution",
            "env_check": env_check,
            "coordinator_agy": {
                "exit_code": res_coord.returncode,
                "structured_package_parsed": gov_pkg is not None,
                "governance_package": gov_pkg,
                "final_text_excerpt": p_coord["final_text"][:800],
            },
            "developer_omp": {
                "exit_code": res_dev.returncode,
                "skill_loaded_via_read": any(
                    tc.get("name") == "read" and "SKILL.md" in str(tc.get("args", {}))
                    for tc in p_dev["tool_calls"]
                ),
                "checklist_token_applied": "CHECKLIST_TOKEN_E03" in p_dev["final_text"],
                "tool_calls": p_dev["tool_calls"],
                "git_diff": diff_after_dev,
                "functional_verification_passed": test_res.returncode == 0,
                "final_text_excerpt": p_dev["final_text"][:600],
            },
            "reviewer_codex": {
                "exit_code": res_rev.returncode,
                "turn_completed": p_rev["turn_completed"],
                "skill_read_action_observed": any("SKILL.md" in str(a.get("command", "")) for a in p_rev["actions"]),
                "checklist_token_applied": "CHECKLIST_TOKEN_E03" in p_rev["final_text"],
                "zero_repo_mutations_during_review": status_before_review == status_after_review,
                "actions": p_rev["actions"],
                "final_text_excerpt": p_rev["final_text"][:600],
            },
            "post_live_config_check": common.assert_live_configs_unchanged(before_snap),
        }
        out_path = common.write_sanitized_result("e03_cross_harness.json", out, extra_roots)
        print(f"Wrote {out_path}")
        print(json.dumps({
            "pkg_parsed": out["coordinator_agy"]["structured_package_parsed"],
            "dev_loaded": out["developer_omp"]["skill_loaded_via_read"],
            "dev_token": out["developer_omp"]["checklist_token_applied"],
            "dev_test_ok": out["developer_omp"]["functional_verification_passed"],
            "rev_token": out["reviewer_codex"]["checklist_token_applied"],
            "rev_zero_mutations": out["reviewer_codex"]["zero_repo_mutations_during_review"],
            "live_config_unchanged": out["post_live_config_check"]["live_config_unchanged"],
        }, indent=2))
        return 0
    finally:
        common.cleanup_agy_conversation(conv_id)
        common.cleanup_temp_dir(repo)
        common.cleanup_temp_dir(lib_dir)


if __name__ == "__main__":
    raise SystemExit(main())
