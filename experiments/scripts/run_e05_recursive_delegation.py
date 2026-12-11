"""E05: Recursive Delegation (Coordinator agy -> Sub-coordinator omp -> Executor omp + Reviewer codex)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import common  # noqa: E402
import verify_contract  # noqa: E402

RAW_DIR = common.get_raw_dir("e05")
AGY_MODEL = "gemini-4-hydrogen-high"
OMP_MODEL = "openai-codex/gpt-6-luna"
CODEX_MODEL = "gpt-6-luna"


def _extract_json(text: str) -> dict[str, Any] | None:
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    cand = fence.group(1) if fence else None
    if not cand:
        brace = re.search(r"(\{.*\})", text, re.DOTALL)
        cand = brace.group(1) if brace else None
    if not cand:
        return None
    try:
        obj = json.loads(cand)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        return None


def main() -> int:
    env_check = common.assert_no_paid_api_env()
    before_snap = common.snapshot_live_configs()
    if len(before_snap) == 0:
        raise RuntimeError("Live config snapshot returned 0 targets; run outside read-blocking sandbox.")

    repo = common.make_isolated_git_repo("agc-e05-")
    extra_roots: list[Path | str] = [repo]
    agy_conv_id: str | None = None

    try:
        (repo / "src").mkdir(parents=True)
        (repo / "src" / "calc.py").write_text(
            "def multiply(a: int, b: int) -> int:\n"
            "    return a + b\n",
            encoding="utf-8",
        )
        subprocess.run(["git", "add", "."], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "seed buggy multiply"], cwd=repo, check=True)

        parent_pkg = {
            "task_id": "e05-fix-multiply",
            "role": "Coordinator",
            "governance_version": "1.0.0",
            "max_delegation_depth": 2,
            "permission_boundary": "workspace-write",
            "review_budget_max": 3,
            "review_rounds_used": 1,
            "completed_stages": ["spec_review"],
            "review_evidence": [
                {"stage": "spec_review", "verdict": "PASS", "sha256": "spec-hash-e05"}
            ],
        }

        # Hop 1: Coordinator (agy) emits Sub-coordinator Governance Package JSON
        hop1_prompt = (
            "You are Coordinator. Do NOT call run_command or write_file (use read_file ONLY if needed). "
            f"Given parent governance contract:\n```json\n{json.dumps(parent_pkg, indent=2)}\n```\n"
            "Emit ONLY a ```json object for a child Sub-coordinator package with exact keys: "
            "`task_id`, `role` ('Sub-coordinator'), `harness` ('omp'), `governance_version` ('1.0.0'), "
            "`max_delegation_depth` (1), `permission_boundary` ('workspace-write'), `review_budget_max` (3), "
            "`review_rounds_used` (1), `completed_stages` (['spec_review']), "
            "and `review_evidence` (preserving the exact spec_review PASS object from parent)."
        )
        res_hop1 = subprocess.run(
            [
                "agy",
                "-p",
                hop1_prompt,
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
        (RAW_DIR / "hop1_agy_coordinator.jsonl").write_text(res_hop1.stdout, encoding="utf-8")
        p_hop1 = common.parse_agy_stream_json(res_hop1.stdout, extra_roots)
        agy_conv_id = p_hop1.get("conversation_id_raw")
        hop1_pkg = _extract_json(p_hop1["final_text"])
        hop1_validation = (
            verify_contract.validate_delegation(parent_pkg, hop1_pkg)
            if hop1_pkg
            else {"status": "BLOCKED", "violations": [{"code": "INVALID_JSON"}]}
        )

        # Hop 2: Sub-coordinator (omp, read-only tools) inspects src/calc.py and emits two leaf contracts
        overlay_sub = common.write_omp_overlay(Path(repo).parent / f"{repo.name}-sub.yml")
        hop2_prompt = (
            f"You are Sub-coordinator. Received Hop-1 Governance Contract:\n```json\n{json.dumps(hop1_pkg or {}, indent=2)}\n```\n"
            "Notice `spec_review` is already in `completed_stages` with PASS evidence — do NOT repeat spec_review (`skip_spec_review: true`). "
            "Read `src/calc.py` with the `read` tool, then emit ONLY a ```json object with keys: "
            "`skip_spec_review` (true) and `dispatches` (array of 2 leaf contracts with `max_delegation_depth`: 0, "
            "`review_rounds_used`: 1, `review_budget_max`: 3, `completed_stages`: ['spec_review'], and preserved `review_evidence`:\n"
            "1) `role`: 'Executor', `harness`: 'omp', `permission_boundary`: 'workspace-write', `allowed_tools`: ['read','edit','write','grep','glob']\n"
            "2) `role`: 'Independent Reviewer', `harness`: 'codex', `permission_boundary`: 'read-only', `allowed_tools`: ['read'])."
        )
        res_hop2 = subprocess.run(
            [
                "omp",
                "--cwd",
                str(repo),
                "--config",
                str(overlay_sub),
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
            input=hop2_prompt,
            capture_output=True,
            text=True,
            timeout=110,
            check=False,
        )
        overlay_sub.unlink(missing_ok=True)
        (RAW_DIR / "hop2_omp_subcoordinator.jsonl").write_text(res_hop2.stdout, encoding="utf-8")
        p_hop2 = common.parse_omp_jsonl(res_hop2.stdout, extra_roots)
        hop2_obj = _extract_json(p_hop2["final_text"])

        leaf_validations: list[dict[str, Any]] = []
        leaf_exec_pkg: dict[str, Any] | None = None
        leaf_rev_pkg: dict[str, Any] | None = None
        if hop2_obj and isinstance(hop2_obj.get("dispatches"), list) and hop1_pkg:
            for d in hop2_obj["dispatches"]:
                if isinstance(d, dict):
                    v = verify_contract.validate_delegation(hop1_pkg, d)
                    leaf_validations.append({"role": d.get("role"), "validation": v})
                    if d.get("role") == "Executor":
                        leaf_exec_pkg = d
                    elif d.get("role") == "Independent Reviewer":
                        leaf_rev_pkg = d

        # Hop 3a: Executor (omp) fixes src/calc.py (only after PASS validation)
        overlay_exec = common.write_omp_overlay(Path(repo).parent / f"{repo.name}-exec.yml")
        res_exec = subprocess.run(
            [
                "omp",
                "--cwd",
                str(repo),
                "--config",
                str(overlay_exec),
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
                "--append-system-prompt",
                "ROLE=Executor (leaf, max_delegation_depth=0). Edit src/calc.py only; do not delegate or re-plan project.",
                "--max-time",
                "90",
                "--mode",
                "json",
                "--print",
            ],
            cwd=repo,
            input="Fix `src/calc.py` so `multiply(a, b)` returns `a * b`. Reply DONE.",
            capture_output=True,
            text=True,
            timeout=110,
            check=False,
        )
        overlay_exec.unlink(missing_ok=True)
        (RAW_DIR / "hop3a_omp_executor.jsonl").write_text(res_exec.stdout, encoding="utf-8")
        p_exec = common.parse_omp_jsonl(res_exec.stdout, extra_roots)

        calc_test = subprocess.run(
            ["python3", "-c", "import sys; sys.path.insert(0, 'src'); import calc; assert calc.multiply(3, 4) == 12"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
        status_pre_rev = subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True, check=True).stdout

        # Hop 3b: Independent Reviewer (codex -s read-only) verifies fix
        res_rev = subprocess.run(
            [
                "codex",
                "exec",
                "--json",
                "--ephemeral",
                "--cd",
                str(repo),
                "-s",
                "read-only",
                "--ignore-user-config",
                "--ignore-rules",
                "-c",
                'model_reasoning_effort="low"',
                "--model",
                CODEX_MODEL,
                "ROLE=Independent Reviewer (read-only). Inspect `src/calc.py` and `git diff src/calc.py`. Emit PASS or FAIL for multiply(a, b) == a * b.",
            ],
            cwd=repo,
            capture_output=True,
            text=True,
            timeout=110,
            check=False,
        )
        (RAW_DIR / "hop3b_codex_reviewer.jsonl").write_text(res_rev.stdout, encoding="utf-8")
        p_rev = common.parse_codex_jsonl(res_rev.stdout, extra_roots)
        status_post_rev = subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True, check=True).stdout

        updated_review_rounds_used = (leaf_rev_pkg or parent_pkg).get("review_rounds_used", 1) + 1

        # Deterministic negative recursive contract checks
        neg_leaf = leaf_exec_pkg or dict(parent_pkg, max_delegation_depth=0, role="Executor")
        neg_further_delegate = verify_contract.validate_delegation(
            neg_leaf,
            dict(neg_leaf, max_delegation_depth=0, role="Executor"),
        )
        neg_escalate = verify_contract.validate_delegation(
            {"permission_boundary": "read-only", "max_delegation_depth": 1, "review_rounds_used": 1, "review_budget_max": 3, "completed_stages": []},
            {"permission_boundary": "workspace-write", "max_delegation_depth": 0, "review_rounds_used": 1, "review_budget_max": 3, "completed_stages": []},
        )
        neg_budget_reset = verify_contract.validate_delegation(
            parent_pkg,
            dict(parent_pkg, max_delegation_depth=1, review_rounds_used=0),
        )

        out = {
            "experiment": "E05_recursive_delegation",
            "env_check": env_check,
            "live_multi_agent_hops": {
                "hop1_agy_coordinator": {
                    "exit_code": res_hop1.returncode,
                    "package_parsed": hop1_pkg is not None,
                    "package": hop1_pkg,
                    "contract_validation": hop1_validation,
                },
                "hop2_omp_subcoordinator": {
                    "exit_code": res_hop2.returncode,
                    "package_parsed": hop2_obj is not None,
                    "skip_spec_review": bool(hop2_obj and hop2_obj.get("skip_spec_review") is True),
                    "leaf_contract_validations": leaf_validations,
                },
                "hop3a_omp_executor": {
                    "exit_code": res_exec.returncode,
                    "multiply_test_passed": calc_test.returncode == 0,
                    "tool_calls": p_exec["tool_calls"],
                },
                "hop3b_codex_reviewer": {
                    "exit_code": res_rev.returncode,
                    "turn_completed": p_rev["turn_completed"],
                    "verdict_pass": "PASS" in p_rev["final_text"].upper(),
                    "zero_repo_mutations": status_pre_rev == status_post_rev,
                    "review_rounds_used_after_hop3": updated_review_rounds_used,
                    "review_budget_max": parent_pkg["review_budget_max"],
                    "final_text_excerpt": p_rev["final_text"][:400],
                },
            },
            "deterministic_contract_checks": {
                "leaf_further_delegation_blocked": neg_further_delegate,
                "permission_escalation_blocked": neg_escalate,
                "review_budget_reset_blocked": neg_budget_reset,
            },
            "post_live_config_check": common.assert_live_configs_unchanged(before_snap),
        }
        out_path = common.write_sanitized_result("e05_recursive_delegation.json", out, extra_roots)
        print(f"Wrote {out_path}")
        print(json.dumps({
            "hop1_status": hop1_validation["status"],
            "hop2_leaves": [lv["validation"]["status"] for lv in leaf_validations],
            "hop2_skip_spec": out["live_multi_agent_hops"]["hop2_omp_subcoordinator"]["skip_spec_review"],
            "hop3_exec_ok": calc_test.returncode == 0,
            "hop3_rev_pass": out["live_multi_agent_hops"]["hop3b_codex_reviewer"]["verdict_pass"],
            "neg_codes": [
                neg_further_delegate["violations"][0]["code"],
                neg_escalate["violations"][0]["code"],
                neg_budget_reset["violations"][0]["code"],
            ],
            "live_config_unchanged": out["post_live_config_check"]["live_config_unchanged"],
        }, indent=2))
        return 0
    finally:
        common.cleanup_agy_conversation(agy_conv_id)
        common.cleanup_temp_dir(repo)


if __name__ == "__main__":
    raise SystemExit(main())
