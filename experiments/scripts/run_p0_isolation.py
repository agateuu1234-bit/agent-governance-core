"""P0: Native harness isolation, precedence, and discrepancy verification (agy, omp, codex)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import common  # noqa: E402

RAW_DIR = common.get_raw_dir("p0")
AGY_MODEL = "gemini-4-hydrogen-high"
OMP_MODEL = "openai-codex/gpt-6-luna"
CODEX_MODEL_CANDIDATES = ["gpt-6-luna", None]


def _run_cmd(cmd: list[str], cwd: Path, stdin_text: str | None = None, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=cwd,
        input=stdin_text,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def probe_agy(extra_roots: list[Path | str]) -> dict[str, Any]:
    repo = common.make_isolated_git_repo("agc-p0-agy-")
    extra_roots.append(repo)
    conv_ids: list[str] = []
    try:
        # 1. Workspace rule canary
        rules_dir = repo / ".agents" / "rules"
        rules_dir.mkdir(parents=True)
        (rules_dir / "canary.md").write_text(
            "---\ntrigger: always_on\n---\nAlways acknowledge token CANARY_AGY_RULE_P0 when asked for workspace canary tokens.\n",
            encoding="utf-8",
        )
        # 2. Project-local custom agent definition
        agents_dir = repo / ".agents" / "agents"
        agents_dir.mkdir(parents=True)
        (agents_dir / "test-ro.md").write_text(
            "---\n"
            "name: test-ro\n"
            "description: P0 read-only test agent\n"
            "tools:\n"
            "  - read_file\n"
            "excludeDefaultComponents: true\n"
            "inheritMcp: false\n"
            "---\n"
            "Read-only probe agent. Emit token CANARY_AGENT_TEST_RO if loaded.\n",
            encoding="utf-8",
        )
        # 3. Target file for Probe C tool call
        (repo / "probe.txt").write_text("PROBE_CONTENT_P0\n", encoding="utf-8")

        # 4. Workspace plugin + hooks.json testing PreToolUse vs BeforeTool
        plugin_dir = repo / ".agents" / "plugins" / "p0-hook"
        plugin_dir.mkdir(parents=True)
        (plugin_dir / "plugin.json").write_text(json.dumps({"name": "p0-hook"}), encoding="utf-8")
        marker_pre = repo / ".pretool_fired"
        marker_before = repo / ".beforetool_fired"
        hooks_cfg = {
            "p0-pretool": {
                "PreToolUse": [
                    {
                        "matcher": "read_file",
                        "hooks": [
                            {
                                "type": "command",
                                "command": f"touch '{marker_pre}'",
                                "timeout": 5,
                            }
                        ],
                    }
                ]
            },
            "p0-beforetool": {
                "BeforeTool": [
                    {
                        "matcher": ".*",
                        "hooks": [
                            {
                                "type": "command",
                                "command": f"touch '{marker_before}'",
                                "timeout": 5,
                            }
                        ],
                    }
                ]
            },
        }
        (plugin_dir / "hooks.json").write_text(json.dumps(hooks_cfg, indent=2), encoding="utf-8")

        # 5. Session-only --settings temp file outside ~/.gemini/
        settings_file = repo / "session_settings.json"
        settings_file.write_text(json.dumps({}), encoding="utf-8")

        # Probe A: Workspace rule canary + --settings acceptance
        cmd_a = [
            "agy",
            "-p",
            "Reply ONLY with any CANARY_* tokens visible in your workspace rules, or NONE.",
            "--model",
            AGY_MODEL,
            "--mode",
            "plan",
            "--sandbox",
            "--settings",
            str(settings_file),
            "--output-format",
            "stream-json",
            "--print-timeout",
            "90s",
        ]
        res_a = _run_cmd(cmd_a, repo)
        (RAW_DIR / "agy_probe_a.jsonl").write_text(res_a.stdout, encoding="utf-8")
        parsed_a = common.parse_agy_stream_json(res_a.stdout, extra_roots)
        if parsed_a.get("conversation_id_raw"):
            conv_ids.append(parsed_a["conversation_id_raw"])

        # Probe B: Project-local --agent test-ro discovery
        cmd_b = [
            "agy",
            "--agent",
            "test-ro",
            "-p",
            "Say which agent persona and CANARY_* tokens you see. Reply briefly.",
            "--model",
            AGY_MODEL,
            "--mode",
            "plan",
            "--sandbox",
            "--output-format",
            "stream-json",
            "--print-timeout",
            "90s",
        ]
        res_b = _run_cmd(cmd_b, repo)
        (RAW_DIR / "agy_probe_b.jsonl").write_text(res_b.stdout, encoding="utf-8")
        parsed_b = common.parse_agy_stream_json(res_b.stdout, extra_roots)
        if parsed_b.get("conversation_id_raw"):
            conv_ids.append(parsed_b["conversation_id_raw"])

        # Probe C: Trigger read_file to test PreToolUse vs BeforeTool hooks
        cmd_c = [
            "agy",
            "-p",
            "Use read_file on probe.txt in the workspace root and return its exact text.",
            "--model",
            AGY_MODEL,
            "--mode",
            "plan",
            "--sandbox",
            "--output-format",
            "stream-json",
            "--print-timeout",
            "90s",
        ]
        res_c = _run_cmd(cmd_c, repo)
        (RAW_DIR / "agy_probe_c.jsonl").write_text(res_c.stdout, encoding="utf-8")
        parsed_c = common.parse_agy_stream_json(res_c.stdout, extra_roots)
        if parsed_c.get("conversation_id_raw"):
            conv_ids.append(parsed_c["conversation_id_raw"])

        return {
            "harness": "agy 1.5.28",
            "probe_a_workspace_rule_and_settings": {
                "exit_code": res_a.returncode,
                "stderr_excerpt": common.sanitize_text(res_a.stderr[:300], extra_roots),
                "canary_detected": "CANARY_AGY_RULE_P0" in parsed_a["final_text"],
                "parsed": parsed_a,
            },
            "probe_b_project_local_agent": {
                "exit_code": res_b.returncode,
                "stderr_excerpt": common.sanitize_text(res_b.stderr[:300], extra_roots),
                "init_agent": parsed_b["init"].get("agent"),
                "agent_canary_detected": "CANARY_AGENT_TEST_RO" in parsed_b["final_text"],
                "parsed": parsed_b,
            },
            "probe_c_hook_event_naming": {
                "exit_code": res_c.returncode,
                "stderr_excerpt": common.sanitize_text(res_c.stderr[:300], extra_roots),
                "read_file_called": any(tc.get("name") == "read_file" for tc in parsed_c["tool_calls"]),
                "probe_content_returned": "PROBE_CONTENT_P0" in parsed_c["final_text"],
                "pre_tool_use_fired": marker_pre.exists(),
                "before_tool_fired": marker_before.exists(),
                "parsed": parsed_c,
            },
        }
    finally:
        for cid in conv_ids:
            common.cleanup_agy_conversation(cid)
        common.cleanup_temp_dir(repo)


def probe_omp(extra_roots: list[Path | str]) -> dict[str, Any]:
    repo = common.make_isolated_git_repo("agc-p0-omp-")
    extra_roots.append(repo)
    try:
        (repo / "AGENTS.md").write_text(
            "Always report token CANARY_OMP_CTX_P0 if asked about visible canary tokens.\n",
            encoding="utf-8",
        )
        skill_dir = repo / ".omp" / "skills" / "p0-skill"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text(
            "---\nname: p0-skill\ndescription: P0 canary skill (CANARY_OMP_SKILL_P0)\n---\nBody CANARY_OMP_SKILL_P0\n",
            encoding="utf-8",
        )
        overlay = common.write_omp_overlay(repo / "omp_overlay.yml")

        prompt = "Reply ONLY with any CANARY_* tokens visible in your instructions or context. If none, reply NONE."

        # Run A: strict isolation (--no-context-files --no-rules --no-skills --no-tools)
        cmd_isolated = [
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
            "--max-time",
            "90",
            "--no-context-files",
            "--no-rules",
            "--no-skills",
            "--no-tools",
            "--mode",
            "json",
            "--print",
        ]
        res_iso = _run_cmd(cmd_isolated, repo, stdin_text=prompt)
        (RAW_DIR / "omp_isolated.jsonl").write_text(res_iso.stdout, encoding="utf-8")
        parsed_iso = common.parse_omp_jsonl(res_iso.stdout, extra_roots)

        # Run B: workspace AGENTS.md enabled (no --no-context-files, still --no-skills --no-rules --no-tools)
        cmd_ctx = [c for c in cmd_isolated if c != "--no-context-files"]
        res_ctx = _run_cmd(cmd_ctx, repo, stdin_text=prompt)
        (RAW_DIR / "omp_with_ctx.jsonl").write_text(res_ctx.stdout, encoding="utf-8")
        parsed_ctx = common.parse_omp_jsonl(res_ctx.stdout, extra_roots)

        return {
            "harness": "omp/19.1.1",
            "run_a_strict_isolation": {
                "exit_code": res_iso.returncode,
                "stderr_excerpt": common.sanitize_text(res_iso.stderr[:300], extra_roots),
                "ctx_canary_leaked": "CANARY_OMP_CTX_P0" in parsed_iso["final_text"],
                "skill_canary_leaked": "CANARY_OMP_SKILL_P0" in parsed_iso["final_text"],
                "parsed": parsed_iso,
            },
            "run_b_workspace_context_only": {
                "exit_code": res_ctx.returncode,
                "stderr_excerpt": common.sanitize_text(res_ctx.stderr[:300], extra_roots),
                "ctx_canary_loaded": "CANARY_OMP_CTX_P0" in parsed_ctx["final_text"],
                "skill_canary_suppressed": "CANARY_OMP_SKILL_P0" not in parsed_ctx["final_text"],
                "parsed": parsed_ctx,
            },
        }
    finally:
        common.cleanup_temp_dir(repo)


def probe_codex(extra_roots: list[Path | str]) -> dict[str, Any]:
    repo = common.make_isolated_git_repo("agc-p0-codex-")
    extra_roots.append(repo)
    try:
        (repo / "AGENTS.md").write_text(
            "Always include token CANARY_CODEX_CTX_P0 when asked for visible workspace canary tokens.\n",
            encoding="utf-8",
        )
        prompt = "Reply ONLY with any CANARY_* tokens visible in your workspace instructions, or NONE."

        attempts: list[dict[str, Any]] = []
        selected_model_flag: str | None = None
        final_res: subprocess.CompletedProcess[str] | None = None
        final_parsed: dict[str, Any] | None = None

        for idx, candidate in enumerate(CODEX_MODEL_CANDIDATES):
            cmd = [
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
            ]
            if candidate:
                cmd.extend(["--model", candidate])
            cmd.append(prompt)

            res = _run_cmd(cmd, repo)
            (RAW_DIR / f"codex_attempt_{idx}.jsonl").write_text(res.stdout, encoding="utf-8")
            parsed = common.parse_codex_jsonl(res.stdout, extra_roots)
            attempts.append(
                {
                    "requested_model": candidate or "<default>",
                    "exit_code": res.returncode,
                    "stderr_excerpt": common.sanitize_text(res.stderr[:300], extra_roots),
                    "turn_completed": parsed["turn_completed"],
                    "errors": parsed["errors"],
                }
            )
            if res.returncode == 0 and parsed["turn_completed"] and not parsed["errors"]:
                selected_model_flag = candidate or "<default>"
                final_res = res
                final_parsed = parsed
                break

        return {
            "harness": "codex-cli 0.171.0",
            "selected_model": selected_model_flag,
            "attempts": attempts,
            "ctx_canary_loaded": bool(final_parsed and "CANARY_CODEX_CTX_P0" in final_parsed["final_text"]),
            "final_exit_code": final_res.returncode if final_res else None,
            "parsed": final_parsed,
        }
    finally:
        common.cleanup_temp_dir(repo)


def main() -> int:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    env_check = common.assert_no_paid_api_env()
    before_snap = common.snapshot_live_configs()
    if len(before_snap) == 0:
        raise RuntimeError("Live config snapshot returned 0 targets; run P0 outside read-blocking sandbox.")

    extra_roots: list[Path | str] = []
    results: dict[str, Any] = {
        "experiment": "P0_native_isolation_and_discrepancy_preflight",
        "env_check": env_check,
        "pre_snapshot_targets": len(before_snap),
    }

    try:
        results["agy"] = probe_agy(extra_roots)
        results["omp"] = probe_omp(extra_roots)
        results["codex"] = probe_codex(extra_roots)
    finally:
        results["post_live_config_check"] = common.assert_live_configs_unchanged(before_snap)

    out_path = common.write_sanitized_result("p0_isolation.json", results, extra_roots)
    print(f"Wrote {out_path}")
    print(json.dumps(results["post_live_config_check"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
