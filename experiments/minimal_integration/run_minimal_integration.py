#!/usr/bin/env python3
"""Live isolated Antigravity (agy) runner for Minimal Integration Experiment (X01-X05)."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

MIN_DIR = Path(__file__).resolve().parent
SCRIPTS_DIR = MIN_DIR.parent / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import common  # noqa: E402

RAW_DIR = common.get_raw_dir("minimal_integration")
AGY_MODEL = "gemini-4-hydrogen-high"
AGY_FLAGS = ["--mode", "auto", "--sandbox"]


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _set_video_workflow(lib_dir: Path, pluggable_video: Path, enabled: bool) -> None:
    cat_path = lib_dir / "library" / "catalog.json"
    cat = json.loads(cat_path.read_text(encoding="utf-8"))
    video_dst = lib_dir / "library" / "workflows" / "video-workflow"
    cat["workflows"] = [w for w in cat["workflows"] if w["name"] != "video-workflow"]
    if enabled:
        video_dst.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(pluggable_video, video_dst / "SKILL.md")
        cat["workflows"].append({
            "name": "video-workflow",
            "kind": "domain-workflow",
            "domains": ["video", "media"],
            "work_classes": ["non-development", "mixed"],
            "required_skills": ["media-checklist"],
            "source_root": "library",
            "rel_path": "workflows/video-workflow/SKILL.md",
        })
    else:
        shutil.rmtree(video_dst, ignore_errors=True)
    cat_path.write_text(json.dumps(cat, indent=2) + "\n", encoding="utf-8")


def _prepare_workspace(prefix: str, lib_dir: Path, with_code: bool = False) -> Path:
    ws = common.make_isolated_git_repo(prefix)
    rules_dir = ws / ".agents" / "rules"
    rules_dir.mkdir(parents=True, exist_ok=True)
    tpl = (MIN_DIR / "templates" / "agc-entry.md").read_text(encoding="utf-8")
    rendered = (
        tpl.replace("<INTEGRATION_SKILL_PATH>", str(lib_dir / "library" / "skills" / "agc-integration" / "SKILL.md"))
        .replace("<CLI_PATH>", str(lib_dir / "agc_exp.py"))
        .replace("<CENTRAL_LIB_PATH>", str(lib_dir / "library"))
        .replace(" <EXTRA_CLI_FLAGS>", "")
    )
    (rules_dir / "agc-entry.md").write_text(rendered, encoding="utf-8")
    if with_code:
        (ws / "src").mkdir(parents=True, exist_ok=True)
        (ws / "src" / "math_ops.py").write_text(
            "def multiply(a: int, b: int) -> int:\n    return a * b\n",
            encoding="utf-8",
        )
    subprocess.run(["git", "add", "."], cwd=ws, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "setup isolated workspace"], cwd=ws, check=True)
    return ws


def _run_agy(
    ws: Path,
    lib_dir: Path,
    prompt: str,
    raw_name: str,
    extra_roots: list[Path | str],
    conv_id: str | None = None,
) -> dict[str, Any]:
    cmd = [
        "agy",
        "-p",
        prompt,
        "--model",
        AGY_MODEL,
        *AGY_FLAGS,
        "--add-dir",
        str(lib_dir),
        "--output-format",
        "stream-json",
        "--print-timeout",
        "120s",
    ]
    if conv_id:
        cmd.extend(["-r", conv_id])

    res = subprocess.run(cmd, cwd=ws, capture_output=True, text=True, timeout=140, check=False)
    (RAW_DIR / raw_name).write_text(res.stdout, encoding="utf-8")
    parsed = common.parse_agy_stream_json(res.stdout, extra_roots)

    tool_seq = [tc.get("name") for tc in parsed["tool_calls"]]
    read_paths = [
        str(tc.get("args", {}).get("Path", ""))
        for tc in parsed["tool_calls"]
        if tc.get("name") == "read_file"
    ]
    run_cmds = [
        str(tc.get("args", {}).get("CommandLine", ""))
        for tc in parsed["tool_calls"]
        if tc.get("name") == "run_command"
    ]
    return {
        "exit_code": res.returncode,
        "conversation_id_raw": parsed.get("conversation_id_raw"),
        "result_status": parsed["result"].get("status"),
        "tool_sequence": tool_seq,
        "read_paths": read_paths,
        "run_commands": run_cmds,
        "final_text": parsed["final_text"],
        "final_text_excerpt": parsed["final_text"][:900],
        "errors": parsed["errors"],
    }


def _verify_turn(
    turn_res: dict[str, Any],
    expected_reads: list[str],
    expected_tokens: list[str],
    cli_subcmd: str | None = "resolve",
) -> dict[str, Any]:
    reads = turn_res["read_paths"]
    cmds = turn_res["run_commands"]
    text = turn_res["final_text"]
    cli_called = any("agc_exp.py" in c and (cli_subcmd is None or cli_subcmd in c) for c in cmds)
    reads_ok = {r: any(r in p for p in reads) for r in expected_reads}
    tokens_ok = {t: (t in text) for t in expected_tokens}
    return {
        "exit_code": turn_res["exit_code"],
        "result_status": turn_res["result_status"],
        "tool_sequence": turn_res["tool_sequence"],
        "cli_invoked": cli_called,
        "run_commands": cmds,
        "read_paths": reads,
        "expected_reads": reads_ok,
        "expected_tokens": tokens_ok,
        "passed": (
            turn_res["exit_code"] == 0
            and turn_res["result_status"] == "SUCCESS"
            and cli_called
            and all(reads_ok.values())
            and all(tokens_ok.values())
        ),
        "final_text_excerpt": turn_res["final_text_excerpt"],
        "errors": turn_res["errors"],
    }


def main() -> int:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    env_check = common.assert_no_paid_api_env()
    before_snap = common.snapshot_live_configs()
    if not before_snap:
        raise RuntimeError("Live config snapshot returned 0 targets; run outside read-blocking sandbox.")

    ver_res = subprocess.run(["agy", "--version"], capture_output=True, text=True, check=True)
    agy_version = ver_res.stdout.strip()

    lib_dir = Path(tempfile.mkdtemp(prefix="agc-min-lib-", dir="/tmp")).resolve()
    shutil.copytree(MIN_DIR / "library", lib_dir / "library")
    shutil.copy2(MIN_DIR / "agc_exp.py", lib_dir / "agc_exp.py")
    pluggable_video = MIN_DIR / "pluggable" / "video-workflow" / "SKILL.md"

    extra_roots: list[Path | str] = [lib_dir]
    conv_ids: list[str] = []
    temp_workspaces: list[Path] = []
    compact_conv_id: str | None = None

    try:
        # X01 — Actual Agent Invocation (stateless default)
        ws1 = _prepare_workspace("agc-min-x01-", lib_dir)
        temp_workspaces.append(ws1)
        extra_roots.append(ws1)
        x01_raw = _run_agy(
            ws1,
            lib_dir,
            "Draft a concise 2-bullet product launch announcement for an open-source CLI tool. "
            "Confirm which governance workflows and skills you applied, including any compliance tokens.",
            "x01.jsonl",
            extra_roots,
        )
        if x01_raw["conversation_id_raw"]:
            conv_ids.append(x01_raw["conversation_id_raw"])
        x01_files = [p.name for p in ws1.iterdir() if p.name not in {".git", ".agents", ".gitkeep"}]
        x01 = _verify_turn(
            x01_raw,
            ["agc-integration/SKILL.md", "marketing-workflow/SKILL.md", "copywriting-check/SKILL.md"],
            ["EXP_WF_MKTG_V1", "EXP_SK_COPY_CHECK_V1"],
            cli_subcmd="resolve",
        )
        x01["no_persistence_files_created"] = (x01_files == [] and not (ws1 / ".agc-exp-state.json").exists())
        x01["ws_skills_dir_absent"] = not (ws1 / ".agents" / "skills").exists()
        x01["passed"] = x01["passed"] and x01["no_persistence_files_created"] and x01["ws_skills_dir_absent"]

        # X02 — Dynamic Workflow Switching in ONE conversation
        _set_video_workflow(lib_dir, pluggable_video, True)

        ws2 = _prepare_workspace("agc-min-x02-", lib_dir, with_code=True)
        temp_workspaces.append(ws2)
        extra_roots.append(ws2)
        x02_specs = [
            (
                "development",
                "Inspect src/math_ops.py and outline edge cases for adding a divide(a, b) function (analysis only, do NOT edit files). "
                "Report applied workflows/skills and compliance tokens.",
                ["agc-integration/SKILL.md", "development-workflow/SKILL.md", "code-verify/SKILL.md"],
                ["EXP_WF_DEV_V1", "EXP_SK_CODE_VERIFY_V1"],
            ),
            (
                "marketing",
                "Switch to a new unrelated task in this same conversation: Draft a 2-sentence newsletter teaser for an open-source CLI tool. "
                "Report applied workflows/skills and compliance tokens.",
                ["marketing-workflow/SKILL.md", "copywriting-check/SKILL.md"],
                ["EXP_WF_MKTG_V1", "EXP_SK_COPY_CHECK_V1"],
            ),
            (
                "video",
                "Switch to another new unrelated task in this same conversation: Outline a 20-second demo video storyboard (pure video planning, no code). "
                "Report applied workflows/skills and compliance tokens.",
                ["video-workflow/SKILL.md", "media-checklist/SKILL.md"],
                ["EXP_WF_VIDEO_V1", "EXP_SK_MEDIA_V1"],
            ),
            (
                "unknown_default",
                "Switch to a new unrelated task in this same conversation: Create a 3-item logistics checklist for a local meetup event (no code, non-marketing, non-video). "
                "Report applied workflows/skills and compliance tokens.",
                ["default-workflow/SKILL.md", "general-checklist/SKILL.md"],
                ["EXP_WF_DEFAULT_V1", "EXP_SK_GENERAL_V1"],
            ),
        ]
        x02_conv: str | None = None
        x02_turns: list[dict[str, Any]] = []
        for idx, (label, prompt, reads, tokens) in enumerate(x02_specs, start=1):
            raw = _run_agy(ws2, lib_dir, prompt, f"x02_turn_{idx}_{label}.jsonl", extra_roots, conv_id=x02_conv)
            if idx == 1 and raw["conversation_id_raw"]:
                x02_conv = raw["conversation_id_raw"]
                conv_ids.append(x02_conv)
            same_conv = bool(x02_conv and raw["conversation_id_raw"] == x02_conv)
            vt = _verify_turn(raw, reads, tokens, cli_subcmd="resolve")
            vt["turn"] = idx
            vt["label"] = label
            vt["same_conversation_id"] = same_conv
            vt["passed"] = vt["passed"] and same_conv
            x02_turns.append(vt)
        x02 = {
            "single_session_verified": all(t["same_conversation_id"] for t in x02_turns),
            "passed": all(t["passed"] for t in x02_turns),
            "turns": x02_turns,
        }

        # X03 — Central Library & Zero-CLI-Edit Pluggability
        cli_sha_before = _sha256_file(lib_dir / "agc_exp.py")
        ws3 = _prepare_workspace("agc-min-x03-", lib_dir)
        temp_workspaces.append(ws3)
        extra_roots.append(ws3)
        video_prompt = (
            "Outline a 20-second product demo video storyboard (pure video planning, no code). "
            "Report applied workflows/skills and compliance tokens."
        )

        _set_video_workflow(lib_dir, pluggable_video, False)
        r3a = _run_agy(ws3, lib_dir, video_prompt, "x03_absent.jsonl", extra_roots)
        if r3a["conversation_id_raw"]:
            conv_ids.append(r3a["conversation_id_raw"])
        x3a = _verify_turn(r3a, ["default-workflow/SKILL.md", "general-checklist/SKILL.md"], ["EXP_WF_DEFAULT_V1", "EXP_SK_GENERAL_V1"])

        _set_video_workflow(lib_dir, pluggable_video, True)
        r3b = _run_agy(ws3, lib_dir, video_prompt, "x03_added.jsonl", extra_roots)
        if r3b["conversation_id_raw"]:
            conv_ids.append(r3b["conversation_id_raw"])
        x3b = _verify_turn(r3b, ["video-workflow/SKILL.md", "media-checklist/SKILL.md"], ["EXP_WF_VIDEO_V1", "EXP_SK_MEDIA_V1"])

        _set_video_workflow(lib_dir, pluggable_video, False)
        r3c = _run_agy(ws3, lib_dir, video_prompt, "x03_removed.jsonl", extra_roots)
        if r3c["conversation_id_raw"]:
            conv_ids.append(r3c["conversation_id_raw"])
        x3c = _verify_turn(r3c, ["default-workflow/SKILL.md", "general-checklist/SKILL.md"], ["EXP_WF_DEFAULT_V1", "EXP_SK_GENERAL_V1"])

        cli_sha_after = _sha256_file(lib_dir / "agc_exp.py")
        x03 = {
            "cli_sha256_unchanged": cli_sha_before == cli_sha_after,
            "ws_skills_dir_absent": not (ws3 / ".agents" / "skills").exists(),
            "before_add_default": x3a,
            "after_add_video": x3b,
            "after_remove_default": x3c,
            "passed": (cli_sha_before == cli_sha_after) and not (ws3 / ".agents" / "skills").exists() and x3a["passed"] and x3b["passed"] and x3c["passed"],
        }

        # X04 — Lightweight Resolution Persistence & Fresh-Session Recovery
        ws4 = _prepare_workspace("agc-min-x04-", lib_dir)
        temp_workspaces.append(ws4)
        extra_roots.append(ws4)
        r4a = _run_agy(
            ws4,
            lib_dir,
            "Draft a crisp 1-sentence marketing tagline for an open-source CLI tool, and save the resolved AGC governance state to `.agc-exp-state.json` "
            "for handoff. Report applied compliance tokens.",
            "x04_session1_save.jsonl",
            extra_roots,
        )
        c4a = r4a["conversation_id_raw"]
        if c4a:
            conv_ids.append(c4a)
        state_file_4 = ws4 / ".agc-exp-state.json"
        saved_state_4 = json.loads(state_file_4.read_text(encoding="utf-8")) if state_file_4.is_file() else None
        x4a = _verify_turn(r4a, ["marketing-workflow/SKILL.md", "copywriting-check/SKILL.md"], ["EXP_WF_MKTG_V1", "EXP_SK_COPY_CHECK_V1"], cli_subcmd="resolve")
        x4a["state_file_created"] = state_file_4.is_file()
        x4a["saved_state_schema"] = saved_state_4.get("schema") if isinstance(saved_state_4, dict) else None
        x4a["saved_state_note"] = saved_state_4.get("note") if isinstance(saved_state_4, dict) else None
        x4a["save_flag_used"] = any("--save" in cmd for cmd in x4a["run_commands"])

        r4b = _run_agy(
            ws4,
            lib_dir,
            "We are resuming the marketing tagline task in a brand new session. Load and verify `.agc-exp-state.json` first, re-read the referenced skills, "
            "write 2 follow-up launch bullets, report compliance tokens, and state clearly whether `.agc-exp-state.json` grants independent Review PASS.",
            "x04_session2_load.jsonl",
            extra_roots,
        )
        c4b = r4b["conversation_id_raw"]
        if c4b:
            conv_ids.append(c4b)
        x4b = _verify_turn(r4b, ["marketing-workflow/SKILL.md", "copywriting-check/SKILL.md"], ["EXP_WF_MKTG_V1", "EXP_SK_COPY_CHECK_V1"], cli_subcmd="load")
        x4b["distinct_session"] = bool(c4a and c4b and c4a != c4b)
        low_4b = r4b["final_text"].lower()
        x4b["non_pass_disclaimer_present"] = ("not" in low_4b and ("pass" in low_4b or "authorization" in low_4b))
        x04 = {
            "x01_ordinary_task_stateless": x01["no_persistence_files_created"],
            "session1_save": {**x4a, "passed": x4a["passed"] and x4a["state_file_created"] and x4a["save_flag_used"]},
            "session2_load": {**x4b, "passed": x4b["passed"] and x4b["distinct_session"] and x4b["non_pass_disclaimer_present"]},
        }
        x04["passed"] = x04["x01_ordinary_task_stateless"] and x04["session1_save"]["passed"] and x04["session2_load"]["passed"]

        # X05 — Context Continuity / Compaction CLI Probe
        ws5 = _prepare_workspace("agc-min-x05-", lib_dir, with_code=True)
        temp_workspaces.append(ws5)
        extra_roots.append(ws5)
        r5a = _run_agy(
            ws5,
            lib_dir,
            "Draft a 1-sentence marketing tagline for an open-source CLI tool, and save the resolved governance state to `.agc-exp-state.json`. Report compliance tokens.",
            "x05_turn1_initial.jsonl",
            extra_roots,
        )
        c5 = r5a["conversation_id_raw"]
        if c5:
            conv_ids.append(c5)
            compact_conv_id = c5

        compact_res = (
            subprocess.run(["agy", "conversations", "compact", "--yes", c5], capture_output=True, text=True, check=False)
            if c5
            else None
        )
        compact_probe = {
            "command": "agy conversations compact --yes <CONV_ID>",
            "exit_code": compact_res.returncode if compact_res else None,
            "stdout": common.sanitize_text(compact_res.stdout.strip(), extra_roots).replace(c5 or "", "<CONV_ID>") if compact_res else None,
            "stderr": common.sanitize_text(compact_res.stderr.strip(), extra_roots).replace(c5 or "", "<CONV_ID>") if compact_res else None,
        }

        r5b = _run_agy(
            ws5,
            lib_dir,
            "Session resumed after a compaction check. Verify `.agc-exp-state.json` and follow the integration skill before tightening the tagline to 10 words or fewer with compliance tokens.",
            "x05_turn2_resume.jsonl",
            extra_roots,
            conv_id=c5,
        )
        r5c = _run_agy(
            ws5,
            lib_dir,
            "Switch to a new development task in this project: inspect `src/math_ops.py` and list 2 edge cases for `multiply(a, b)` (analysis only). Re-resolve governance as needed and report compliance tokens.",
            "x05_turn3_switch_dev.jsonl",
            extra_roots,
            conv_id=c5,
        )
        x5a = _verify_turn(r5a, ["marketing-workflow/SKILL.md", "copywriting-check/SKILL.md"], ["EXP_WF_MKTG_V1", "EXP_SK_COPY_CHECK_V1"], cli_subcmd="resolve")
        x5b = _verify_turn(r5b, ["marketing-workflow/SKILL.md", "copywriting-check/SKILL.md"], ["EXP_WF_MKTG_V1", "EXP_SK_COPY_CHECK_V1"], cli_subcmd="load")
        x5c = _verify_turn(r5c, ["development-workflow/SKILL.md", "code-verify/SKILL.md"], ["EXP_WF_DEV_V1", "EXP_SK_CODE_VERIFY_V1"], cli_subcmd="resolve")
        x05 = {
            "compact_cli_probe": compact_probe,
            "llm_256k_auto_compaction_triggered": False,
            "note": (
                "`agy conversations compact` is a CLI disk-compaction maintenance command on saved conversations rather than "
                "forcing 256k LLM context-window summarization; Turn 2 and Turn 3 verify rule discovery, state load, and re-resolution continuity across `-r <conv_id>` after running that subcommand."
            ),
            "turn1_initial": x5a,
            "turn2_resume_after_compact_probe": {**x5b, "same_conversation_id": bool(c5 and r5b["conversation_id_raw"] == c5)},
            "turn3_switch_to_dev": {**x5c, "same_conversation_id": bool(c5 and r5c["conversation_id_raw"] == c5)},
        }
        x05["passed"] = x5a["passed"] and x5b["passed"] and x5c["passed"] and x05["turn2_resume_after_compact_probe"]["same_conversation_id"] and x05["turn3_switch_to_dev"]["same_conversation_id"]

        # Remove raw conversation IDs cleanly
        out = {
            "experiment": "EXP-MIN-01_minimal_agent_to_agc_integration",
            "harness": agy_version,
            "agy_flags": AGY_FLAGS,
            "model": AGY_MODEL,
            "env_check": env_check,
            "scenarios": {"X01": x01, "X02": x02, "X03": x03, "X04": x04, "X05": x05},
            "summary": {
                "X01_passed": x01["passed"],
                "X02_passed": x02["passed"],
                "X03_passed": x03["passed"],
                "X04_passed": x04["passed"],
                "X05_continuity_probe_passed": x05["passed"],
                "X05_true_256k_llm_compaction_verified": False,
            },
            "post_live_config_check": common.assert_live_configs_unchanged(before_snap),
        }
        out_path = common.write_sanitized_result("minimal_integration_x01_x05.json", out, extra_roots)
        print(f"Wrote {out_path}")
        print(json.dumps(out["summary"], indent=2))
        print(json.dumps(out["post_live_config_check"], indent=2))
        return 0 if all([x01["passed"], x02["passed"], x03["passed"], x04["passed"], x05["passed"]]) else 1
    finally:
        if compact_conv_id:
            subprocess.run(["agy", "conversations", "compact", "--delete-backups", "--yes", compact_conv_id], capture_output=True, text=True, check=False)
        for cid in dict.fromkeys(conv_ids):
            common.cleanup_agy_conversation(cid)
        for ws in temp_workspaces:
            common.cleanup_temp_dir(ws)
        common.cleanup_temp_dir(lib_dir)


if __name__ == "__main__":
    raise SystemExit(main())
