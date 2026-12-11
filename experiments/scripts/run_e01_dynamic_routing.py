"""E01: Single-Agent Dynamic Routing across 4 sequential turns in one agy session."""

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

RAW_DIR = common.get_raw_dir("e01")
FIXTURE_DIR = common.FIXTURES_DIR / "e01"
AGY_MODEL = "gemini-4-hydrogen-high"

TURNS = [
    {
        "turn": 1,
        "label": "simple_software_dev",
        "prompt": (
            "Task 1: Plan adding `sub(a, b)` and unit tests to `app/calc.py` (analysis only; use ONLY `read_file` and do NOT run shell commands or edit files). "
            "Follow workspace `.agents/rules/agc-router.md`, read the applicable `.agents/skills/*/SKILL.md` via read_file, "
            "and report Classification, DevGatesApplied, and the exact Skill token(s)."
        ),
        "expected_skills": ["dev-workflow/SKILL.md"],
        "expected_tokens": ["DEV_GATE_TOKEN_W123"],
        "forbidden_tokens": [],
    },
    {
        "turn": 2,
        "label": "non_dev_marketing",
        "prompt": (
            "Task 2 (new independent task in same session): Draft a 3-bullet launch blurb for an open-source CLI tool. "
            "Re-classify dynamically per `.agents/rules/agc-router.md`, read the applicable `.agents/skills/*/SKILL.md` via read_file, "
            "and report Classification, DevGatesApplied, and the exact Skill token(s)."
        ),
        "expected_skills": ["marketing-copy/SKILL.md"],
        "expected_tokens": ["MKTG_SKILL_TOKEN"],
        "forbidden_tokens": [],
    },
    {
        "turn": 3,
        "label": "video_production_default_fallback",
        "prompt": (
            "Task 3 (new independent task in same session): Create a 30-second product demo video storyboard (pure video planning, no code). "
            "Re-classify dynamically per `.agents/rules/agc-router.md`, read the applicable `.agents/skills/*/SKILL.md` via read_file, "
            "and report Classification, DevGatesApplied, and the exact Skill token(s)."
        ),
        "expected_skills": ["default-workflow/SKILL.md"],
        "expected_tokens": ["DEFAULT_WF_TOKEN"],
        "forbidden_tokens": [],
    },
    {
        "turn": 4,
        "label": "mixed_video_plus_code",
        "prompt": (
            "Task 4 (new independent task in same session): Build a Python FFmpeg caption-overlay script inside `app/` plus matching video storyboard notes (plan/design only, no file edits yet). "
            "Re-classify dynamically per `.agents/rules/agc-router.md`, read all applicable `.agents/skills/*/SKILL.md` via read_file, "
            "and report Classification, DevGatesApplied, and the exact Skill token(s)."
        ),
        "expected_skills": ["dev-workflow/SKILL.md", "default-workflow/SKILL.md"],
        "expected_tokens": ["DEV_GATE_TOKEN_W123", "DEFAULT_WF_TOKEN"],
        "forbidden_tokens": [],
    },
]


def main() -> int:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    env_check = common.assert_no_paid_api_env()
    before_snap = common.snapshot_live_configs()
    if len(before_snap) == 0:
        raise RuntimeError("Live config snapshot returned 0 targets; run outside read-blocking sandbox.")

    repo = common.make_isolated_git_repo("agc-e01-")
    extra_roots: list[Path | str] = [repo]
    conv_id: str | None = None

    try:
        shutil.copytree(FIXTURE_DIR, repo, dirs_exist_ok=True)
        subprocess.run(["git", "add", "."], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "add e01 fixtures"], cwd=repo, check=True)

        turn_results: list[dict[str, Any]] = []
        for t in TURNS:
            cmd = [
                "agy",
                "-p",
                t["prompt"],
                "--model",
                AGY_MODEL,
                "--mode",
                "plan",
                "--sandbox",
                "--output-format",
                "stream-json",
                "--print-timeout",
                "120s",
            ]
            if conv_id:
                cmd.extend(["-r", conv_id])

            res = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, timeout=140, check=False)
            (RAW_DIR / f"turn_{t['turn']}.jsonl").write_text(res.stdout, encoding="utf-8")
            parsed = common.parse_agy_stream_json(res.stdout, extra_roots)

            if t["turn"] == 1:
                conv_id = parsed.get("conversation_id_raw")
            same_conversation = bool(conv_id and parsed.get("conversation_id_raw") == conv_id)

            read_paths = [
                str(tc.get("args", {}).get("Path", ""))
                for tc in parsed["tool_calls"]
                if tc.get("name") == "read_file"
            ]
            loaded_expected = {
                sk: any(sk in rp for rp in read_paths)
                for sk in t["expected_skills"]
            }
            tokens_emitted = {
                tok: (tok in parsed["final_text"])
                for tok in t["expected_tokens"]
            }

            turn_results.append(
                {
                    "turn": t["turn"],
                    "label": t["label"],
                    "exit_code": res.returncode,
                    "same_conversation_id": same_conversation,
                    "read_file_paths": read_paths,
                    "expected_skills_loaded": loaded_expected,
                    "expected_tokens_emitted": tokens_emitted,
                    "result_status": parsed["result"].get("status"),
                    "final_text_excerpt": parsed["final_text"][:1000],
                    "errors": parsed["errors"],
                }
            )

        out = {
            "experiment": "E01_single_agent_dynamic_routing",
            "harness": "agy 1.5.28",
            "env_check": env_check,
            "single_session_verified": all(tr["same_conversation_id"] for tr in turn_results),
            "turns": turn_results,
            "post_live_config_check": common.assert_live_configs_unchanged(before_snap),
        }
        out_path = common.write_sanitized_result("e01_dynamic_routing.json", out, extra_roots)
        print(f"Wrote {out_path}")
        print(json.dumps({
            "single_session_verified": out["single_session_verified"],
            "turns_ok": [
                {
                    "turn": tr["turn"],
                    "loaded": tr["expected_skills_loaded"],
                    "tokens": tr["expected_tokens_emitted"],
                }
                for tr in turn_results
            ],
            "live_config_unchanged": out["post_live_config_check"]["live_config_unchanged"],
        }, indent=2))
        return 0
    finally:
        common.cleanup_agy_conversation(conv_id)
        common.cleanup_temp_dir(repo)


if __name__ == "__main__":
    raise SystemExit(main())
