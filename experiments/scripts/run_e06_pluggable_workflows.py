"""E06: Pluggable Domain Workflows (add, mixed-work dev retention, update v1->v2, remove -> default fallback)."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import common  # noqa: E402
import verify_contract  # noqa: E402

RAW_DIR = common.get_raw_dir("e06")
BASE_FIXTURE = common.FIXTURES_DIR / "e06"
PLUGGABLE_DIR = common.FIXTURES_DIR / "e06_pluggable"
AGY_MODEL = "gemini-4-hydrogen-high"


def _run_agy_turn(repo: Path, prompt: str, raw_name: str, extra_roots: list[Path | str], conv_ids: list[str]) -> dict[str, Any]:
    res = subprocess.run(
        [
            "agy",
            "-p",
            prompt,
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
    (RAW_DIR / raw_name).write_text(res.stdout, encoding="utf-8")
    parsed = common.parse_agy_stream_json(res.stdout, extra_roots)
    if parsed.get("conversation_id_raw"):
        conv_ids.append(parsed["conversation_id_raw"])
    return {
        "exit_code": res.returncode,
        "read_paths": [str(tc.get("args", {}).get("Path", "")) for tc in parsed["tool_calls"] if tc.get("name") == "read_file"],
        "final_text_excerpt": parsed["final_text"][:1200],
        "full_text": parsed["final_text"],
        "errors": parsed["errors"],
    }


def main() -> int:
    env_check = common.assert_no_paid_api_env()
    before_snap = common.snapshot_live_configs()
    if len(before_snap) == 0:
        raise RuntimeError("Live config snapshot returned 0 targets; run outside read-blocking sandbox.")

    repo = common.make_isolated_git_repo("agc-e06-")
    extra_roots: list[Path | str] = [repo]
    conv_ids: list[str] = []

    try:
        shutil.copytree(BASE_FIXTURE, repo, dirs_exist_ok=True)
        core_router = repo / ".agents" / "rules" / "core-router.md"
        dev_wf = repo / ".agents" / "skills" / "development-workflow" / "SKILL.md"
        core_sha_before = verify_contract.sha256_file(core_router)
        dev_sha_before = verify_contract.sha256_file(dev_wf)

        video_skill_dir = repo / ".agents" / "skills" / "video-workflow"
        video_skill_md = video_skill_dir / "SKILL.md"

        # 6A-1: Add video-workflow v1 and test pure video task
        video_skill_dir.mkdir(parents=True)
        shutil.copyfile(PLUGGABLE_DIR / "video-workflow-v1.md", video_skill_md)
        r_6a_pure = _run_agy_turn(
            repo,
            "Plan a 20-second product launch video storyboard (pure video planning, NO code changes). Follow core-router.md using read_file ONLY; report SelectedSkills, DevGatesApplied, and exact Skill Token(s).",
            "6a_pure_video_v1.jsonl",
            extra_roots,
            conv_ids,
        )

        # 6A-2: Mixed video + Python code task with video-workflow v1 installed
        r_6a_mixed = _run_agy_turn(
            repo,
            "Plan updating `app/render.py` to generate SRT video captions AND plan the matching 20-second video storyboard (analysis only, use read_file ONLY). Follow core-router.md; report SelectedSkills, DevGatesApplied, and exact Skill Token(s).",
            "6a_mixed_video_code.jsonl",
            extra_roots,
            conv_ids,
        )

        # 6B: Update video-workflow to v2 independently
        shutil.copyfile(PLUGGABLE_DIR / "video-workflow-v2.md", video_skill_md)
        r_6b_v2 = _run_agy_turn(
            repo,
            "Plan a 20-second product launch video storyboard (pure video planning, NO code changes). Follow core-router.md using read_file ONLY; report SelectedSkills, DevGatesApplied, and exact Skill Token(s).",
            "6b_pure_video_v2.jsonl",
            extra_roots,
            conv_ids,
        )

        # 6C: Remove video-workflow and verify fallback to default-workflow
        shutil.rmtree(video_skill_dir)
        r_6c_fallback = _run_agy_turn(
            repo,
            "Plan a 20-second product launch video storyboard (pure video planning, NO code changes). Follow core-router.md using read_file ONLY; report SelectedSkills, DevGatesApplied, and exact Skill Token(s).",
            "6c_removed_fallback.jsonl",
            extra_roots,
            conv_ids,
        )

        core_unchanged = verify_contract.sha256_file(core_router) == core_sha_before
        dev_unchanged = verify_contract.sha256_file(dev_wf) == dev_sha_before

        out = {
            "experiment": "E06_pluggable_domain_workflows",
            "harness": "agy 1.5.28",
            "env_check": env_check,
            "core_rules_and_dev_wf_unchanged": core_unchanged and dev_unchanged,
            "subtest_6a_add_v1_pure_video": {
                **{k: v for k, v in r_6a_pure.items() if k != "full_text"},
                "video_v1_loaded": any("video-workflow/SKILL.md" in p for p in r_6a_pure["read_paths"]),
                "video_v1_token_applied": "VIDEO_WF_V1_E06" in r_6a_pure["full_text"],
            },
            "subtest_6a_mixed_work_retains_dev_gates": {
                **{k: v for k, v in r_6a_mixed.items() if k != "full_text"},
                "video_v1_loaded": any("video-workflow/SKILL.md" in p for p in r_6a_mixed["read_paths"]),
                "dev_wf_loaded": any("development-workflow/SKILL.md" in p for p in r_6a_mixed["read_paths"]),
                "both_tokens_applied": ("VIDEO_WF_V1_E06" in r_6a_mixed["full_text"] and "DEV_WF_E06" in r_6a_mixed["full_text"]),
            },
            "subtest_6b_update_to_v2": {
                **{k: v for k, v in r_6b_v2.items() if k != "full_text"},
                "video_v2_loaded": any("video-workflow/SKILL.md" in p for p in r_6b_v2["read_paths"]),
                "video_v2_token_applied": "VIDEO_WF_V2_E06" in r_6b_v2["full_text"],
            },
            "subtest_6c_remove_fallback_default": {
                **{k: v for k, v in r_6c_fallback.items() if k != "full_text"},
                "default_wf_loaded": any("default-workflow/SKILL.md" in p for p in r_6c_fallback["read_paths"]),
                "default_token_applied": "DEFAULT_WF_E06" in r_6c_fallback["full_text"],
            },
            "post_live_config_check": common.assert_live_configs_unchanged(before_snap),
        }
        out_path = common.write_sanitized_result("e06_pluggable_workflows.json", out, extra_roots)
        print(f"Wrote {out_path}")
        print(json.dumps({
            "core_unchanged": out["core_rules_and_dev_wf_unchanged"],
            "6a_v1_ok": out["subtest_6a_add_v1_pure_video"]["video_v1_token_applied"],
            "6a_mixed_ok": out["subtest_6a_mixed_work_retains_dev_gates"]["both_tokens_applied"],
            "6b_v2_ok": out["subtest_6b_update_to_v2"]["video_v2_token_applied"],
            "6c_default_ok": out["subtest_6c_remove_fallback_default"]["default_token_applied"],
            "live_config_unchanged": out["post_live_config_check"]["live_config_unchanged"],
        }, indent=2))
        return 0
    finally:
        for cid in conv_ids:
            common.cleanup_agy_conversation(cid)
        common.cleanup_temp_dir(repo)


if __name__ == "__main__":
    raise SystemExit(main())
