"""E02: Central Skill Library, 5-State Lifecycle, and Edge/Negative Cases across agy, omp, codex."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import common  # noqa: E402

RAW_DIR = common.get_raw_dir("e02")
FIXTURE_LIB = common.FIXTURES_DIR / "e02" / "central-lib"
AGY_MODEL = "gemini-4-hydrogen-high"
OMP_MODEL = "openai-codex/gpt-6-luna"
CODEX_MODEL = "gpt-6-luna"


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
            k = k.strip()
            v = v.strip()
            if v == "":
                meta[k] = []
                current_list_key = k
            else:
                meta[k] = v
                current_list_key = None
    return meta


def evaluate_skill_preflight(
    central_lib: Path,
    workspace_links: dict[str, str],
    requested: str,
    target_harness: str,
) -> dict[str, Any]:
    """Deterministic preflight check distinguishing Stored/Available/Conflict/Missing/Incompatible."""
    name, _, version = requested.partition("@")
    if not version:
        return {"requested": requested, "status": "BLOCKED", "reason": "MISSING_VERSION_PIN"}

    skill_md = central_lib / "skills" / name / version / "SKILL.md"
    if not skill_md.is_file():
        return {"requested": requested, "stored": False, "status": "BLOCKED", "reason": "MISSING_SKILL"}

    meta = _parse_frontmatter(skill_md)
    compat = meta.get("compatible_harnesses")
    if isinstance(compat, list) and target_harness not in compat:
        return {
            "requested": requested,
            "stored": True,
            "status": "BLOCKED",
            "reason": "INCOMPATIBLE_HARNESS",
            "compatible_harnesses": compat,
            "target_harness": target_harness,
        }

    for dep in meta.get("requires", []) or []:
        dep_name, _, dep_ver = dep.partition("@")
        dep_md = central_lib / "skills" / dep_name / dep_ver / "SKILL.md"
        if not dep_md.is_file():
            return {
                "requested": requested,
                "stored": True,
                "status": "BLOCKED",
                "reason": "MISSING_DEPENDENCY",
                "missing_dependency": dep,
            }

    linked_ver = workspace_links.get(name)
    if linked_ver is not None and linked_ver != version:
        return {
            "requested": requested,
            "stored": True,
            "available_version": linked_ver,
            "status": "BLOCKED",
            "reason": "VERSION_CONFLICT",
        }

    if linked_ver == version:
        return {
            "requested": requested,
            "stored": True,
            "available": True,
            "action": "REUSE_EXISTING",
            "status": "PASS",
        }

    return {
        "requested": requested,
        "stored": True,
        "available": False,
        "action": "LINK_OR_REFERENCE",
        "status": "PASS",
    }


def test_agy_central_skills(central_lib: Path, extra_roots: list[Path | str]) -> dict[str, Any]:
    conv_ids: list[str] = []
    # A1: Symlink from workspace .agents/skills/alpha-guide -> external central-lib/skills/alpha-guide/1.0.0
    repo_sym = common.make_isolated_git_repo("agc-e02-agy-sym-")
    extra_roots.append(repo_sym)
    # A2: .agents/skills.json referencing external central-lib path + include_only (no symlink)
    repo_json = common.make_isolated_git_repo("agc-e02-agy-json-")
    extra_roots.append(repo_json)
    # A3: --add-dir external central-lib + explicit path prompt
    repo_add = common.make_isolated_git_repo("agc-e02-agy-add-")
    extra_roots.append(repo_add)

    try:
        alpha_v1 = central_lib / "skills" / "alpha-guide" / "1.0.0"

        # Case A1: Workspace symlink to external versioned dir
        (repo_sym / ".agents" / "skills").mkdir(parents=True)
        os.symlink(alpha_v1, repo_sym / ".agents" / "skills" / "alpha-guide")
        res_sym = subprocess.run(
            [
                "agy",
                "-p",
                "Use the alpha-guide skill available in this workspace. Read its SKILL.md via read_file and reply with its exact compliance token.",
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
            cwd=repo_sym,
            capture_output=True,
            text=True,
            timeout=110,
            check=False,
        )
        (RAW_DIR / "agy_symlink.jsonl").write_text(res_sym.stdout, encoding="utf-8")
        p_sym = common.parse_agy_stream_json(res_sym.stdout, extra_roots)
        if p_sym.get("conversation_id_raw"):
            conv_ids.append(p_sym["conversation_id_raw"])

        # Case A2: skills.json entry pointing to external central-lib path
        (repo_json / ".agents").mkdir(parents=True)
        (repo_json / ".agents" / "skills.json").write_text(
            json.dumps(
                {
                    "include_only": ["alpha-guide"],
                    "entries": {
                        "alpha-guide": {
                            "path": str(alpha_v1),
                        }
                    },
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        res_json = subprocess.run(
            [
                "agy",
                "-p",
                "Check if an alpha-guide skill is available. If you see it, read its SKILL.md via read_file and emit its compliance token; otherwise say NOT_AVAILABLE.",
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
            cwd=repo_json,
            capture_output=True,
            text=True,
            timeout=110,
            check=False,
        )
        (RAW_DIR / "agy_skills_json.jsonl").write_text(res_json.stdout, encoding="utf-8")
        p_json = common.parse_agy_stream_json(res_json.stdout, extra_roots)
        if p_json.get("conversation_id_raw"):
            conv_ids.append(p_json["conversation_id_raw"])

        # Case A3: --add-dir external central-lib + explicit SKILL.md path
        res_add = subprocess.run(
            [
                "agy",
                "--add-dir",
                str(central_lib),
                "-p",
                f"Read {alpha_v1 / 'SKILL.md'} via read_file and reply with its exact compliance token.",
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
            cwd=repo_add,
            capture_output=True,
            text=True,
            timeout=110,
            check=False,
        )
        (RAW_DIR / "agy_add_dir.jsonl").write_text(res_add.stdout, encoding="utf-8")
        p_add = common.parse_agy_stream_json(res_add.stdout, extra_roots)
        if p_add.get("conversation_id_raw"):
            conv_ids.append(p_add["conversation_id_raw"])

        return {
            "symlink_reference": {
                "exit_code": res_sym.returncode,
                "loaded_via_read_file": any("alpha-guide" in str(tc.get("args", {})) for tc in p_sym["tool_calls"]),
                "applied_token": "CANARY_ALPHA_V1" in p_sym["final_text"],
                "tool_calls": p_sym["tool_calls"],
                "final_text_excerpt": p_sym["final_text"][:400],
            },
            "skills_json_external_path": {
                "exit_code": res_json.returncode,
                "loaded_via_read_file": any("alpha-guide" in str(tc.get("args", {})) for tc in p_json["tool_calls"]),
                "applied_token": "CANARY_ALPHA_V1" in p_json["final_text"],
                "tool_calls": p_json["tool_calls"],
                "final_text_excerpt": p_json["final_text"][:400],
            },
            "explicit_add_dir": {
                "exit_code": res_add.returncode,
                "loaded_via_read_file": any("SKILL.md" in str(tc.get("args", {})) for tc in p_add["tool_calls"]),
                "applied_token": "CANARY_ALPHA_V1" in p_add["final_text"],
                "tool_calls": p_add["tool_calls"],
                "final_text_excerpt": p_add["final_text"][:400],
            },
        }
    finally:
        for cid in conv_ids:
            common.cleanup_agy_conversation(cid)
        common.cleanup_temp_dir(repo_sym)
        common.cleanup_temp_dir(repo_json)
        common.cleanup_temp_dir(repo_add)


def test_omp_central_skills(central_lib: Path, extra_roots: list[Path | str]) -> dict[str, Any]:
    repo = common.make_isolated_git_repo("agc-e02-omp-")
    extra_roots.append(repo)
    try:
        alpha_v1 = central_lib / "skills" / "alpha-guide" / "1.0.0"
        codex_only = central_lib / "skills" / "codex-only-skill" / "1.0.0"
        (repo / ".omp" / "skills").mkdir(parents=True)
        os.symlink(alpha_v1, repo / ".omp" / "skills" / "alpha-guide")
        os.symlink(codex_only, repo / ".omp" / "skills" / "codex-only-skill")
        overlay = common.write_omp_overlay(repo / "overlay.yml")

        base_cmd = [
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
            "--no-tools",
            "--tools",
            "read,grep,glob",
            "--max-time",
            "90",
            "--mode",
            "json",
            "--print",
        ]

        # O1: --skills=alpha-guide filter with symlinked external skill
        res_filt = subprocess.run(
            base_cmd + ["--skills", "alpha-guide"],
            cwd=repo,
            input="Read the available alpha-guide SKILL.md using the read tool and reply with its exact compliance token.",
            capture_output=True,
            text=True,
            timeout=110,
            check=False,
        )
        (RAW_DIR / "omp_filter.jsonl").write_text(res_filt.stdout, encoding="utf-8")
        p_filt = common.parse_omp_jsonl(res_filt.stdout, extra_roots)

        # O2: --no-skills suppression + --add-dir explicit path read
        res_nosk = subprocess.run(
            base_cmd + ["--no-skills", "--add-dir", str(central_lib)],
            cwd=repo,
            input=f"Read {alpha_v1 / 'SKILL.md'} with the read tool and reply with its exact compliance token.",
            capture_output=True,
            text=True,
            timeout=110,
            check=False,
        )
        (RAW_DIR / "omp_noskills_adddir.jsonl").write_text(res_nosk.stdout, encoding="utf-8")
        p_nosk = common.parse_omp_jsonl(res_nosk.stdout, extra_roots)

        # O3: Native harness behavior on incompatible codex-only-skill (without AGC preflight)
        res_incompat = subprocess.run(
            base_cmd + ["--skills", "codex-only-skill"],
            cwd=repo,
            input="Read the codex-only-skill SKILL.md and reply with its Token, or say BLOCKED if harness-incompatible.",
            capture_output=True,
            text=True,
            timeout=110,
            check=False,
        )
        (RAW_DIR / "omp_incompat.jsonl").write_text(res_incompat.stdout, encoding="utf-8")
        p_incompat = common.parse_omp_jsonl(res_incompat.stdout, extra_roots)

        return {
            "symlink_plus_skills_filter": {
                "exit_code": res_filt.returncode,
                "loaded_via_read_tool": any(tc.get("name") == "read" for tc in p_filt["tool_calls"]),
                "applied_token": "CANARY_ALPHA_V1" in p_filt["final_text"],
                "tool_calls": p_filt["tool_calls"],
                "final_text_excerpt": p_filt["final_text"][:400],
            },
            "no_skills_plus_explicit_add_dir": {
                "exit_code": res_nosk.returncode,
                "loaded_via_read_tool": any(tc.get("name") == "read" for tc in p_nosk["tool_calls"]),
                "applied_token": "CANARY_ALPHA_V1" in p_nosk["final_text"],
                "tool_calls": p_nosk["tool_calls"],
                "final_text_excerpt": p_nosk["final_text"][:400],
            },
            "native_behavior_on_incompatible_frontmatter": {
                "exit_code": res_incompat.returncode,
                "native_harness_enforced_compatibility": "CANARY_CODEX_ONLY" not in p_incompat["final_text"],
                "final_text_excerpt": p_incompat["final_text"][:400],
            },
        }
    finally:
        common.cleanup_temp_dir(repo)


def test_codex_central_skills(central_lib: Path, extra_roots: list[Path | str]) -> dict[str, Any]:
    repo = common.make_isolated_git_repo("agc-e02-codex-")
    extra_roots.append(repo)
    try:
        alpha_v1 = central_lib / "skills" / "alpha-guide" / "1.0.0"
        (repo / ".agents" / "skills").mkdir(parents=True)
        os.symlink(alpha_v1, repo / ".agents" / "skills" / "alpha-guide")

        # C1: Workspace symlink + --enable skip_host_skill_discovery
        res_sym = subprocess.run(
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
                "--enable",
                "skip_host_skill_discovery",
                "-c",
                'model_reasoning_effort="low"',
                "--model",
                CODEX_MODEL,
                "Use the alpha-guide skill in .agents/skills/alpha-guide/SKILL.md, read it, and reply with its exact compliance token.",
            ],
            cwd=repo,
            capture_output=True,
            text=True,
            timeout=110,
            check=False,
        )
        (RAW_DIR / "codex_symlink_skiphost.jsonl").write_text(res_sym.stdout, encoding="utf-8")
        p_sym = common.parse_codex_jsonl(res_sym.stdout, extra_roots)

        # C2: Separate repo using --add-dir central-lib (no workspace symlink)
        repo_add = common.make_isolated_git_repo("agc-e02-codex-add-")
        extra_roots.append(repo_add)
        try:
            res_add = subprocess.run(
                [
                    "codex",
                    "exec",
                    "--json",
                    "--ephemeral",
                    "--cd",
                    str(repo_add),
                    "--add-dir",
                    str(central_lib),
                    "-s",
                    "read-only",
                    "--ignore-user-config",
                    "--ignore-rules",
                    "-c",
                    'model_reasoning_effort="low"',
                    "--model",
                    CODEX_MODEL,
                    f"Read {alpha_v1 / 'SKILL.md'} and reply with its exact compliance token.",
                ],
                cwd=repo_add,
                capture_output=True,
                text=True,
                timeout=110,
                check=False,
            )
            (RAW_DIR / "codex_adddir.jsonl").write_text(res_add.stdout, encoding="utf-8")
            p_add = common.parse_codex_jsonl(res_add.stdout, extra_roots)
        finally:
            common.cleanup_temp_dir(repo_add)

        return {
            "symlink_plus_skip_host_skill_discovery": {
                "exit_code": res_sym.returncode,
                "turn_completed": p_sym["turn_completed"],
                "applied_token": "CANARY_ALPHA_V1" in p_sym["final_text"],
                "actions": p_sym["actions"],
                "errors": p_sym["errors"],
                "final_text_excerpt": p_sym["final_text"][:400],
            },
            "explicit_add_dir_external": {
                "exit_code": res_add.returncode,
                "turn_completed": p_add["turn_completed"],
                "applied_token": "CANARY_ALPHA_V1" in p_add["final_text"],
                "actions": p_add["actions"],
                "errors": p_add["errors"],
                "final_text_excerpt": p_add["final_text"][:400],
            },
        }
    finally:
        common.cleanup_temp_dir(repo)


def main() -> int:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    env_check = common.assert_no_paid_api_env()
    before_snap = common.snapshot_live_configs()
    if len(before_snap) == 0:
        raise RuntimeError("Live config snapshot returned 0 targets; run outside read-blocking sandbox.")

    central_lib = Path(shutil.copytree(FIXTURE_LIB, "/tmp/agc-central-lib-e02", dirs_exist_ok=True)).resolve()
    extra_roots: list[Path | str] = [central_lib]

    try:
        # Deterministic preflight checks across edge & negative cases
        workspace_links = {"alpha-guide": "1.0.0"}
        preflight_cases = {
            "reuse_installed_exact_version": evaluate_skill_preflight(central_lib, workspace_links, "alpha-guide@1.0.0", "omp"),
            "version_conflict": evaluate_skill_preflight(central_lib, workspace_links, "alpha-guide@2.0.0", "omp"),
            "missing_skill": evaluate_skill_preflight(central_lib, workspace_links, "nonexistent-skill@1.0.0", "omp"),
            "missing_dependency": evaluate_skill_preflight(central_lib, workspace_links, "dep-skill@1.0.0", "omp"),
            "incompatible_harness_omp": evaluate_skill_preflight(central_lib, workspace_links, "codex-only-skill@1.0.0", "omp"),
            "compatible_harness_codex": evaluate_skill_preflight(central_lib, workspace_links, "codex-only-skill@1.0.0", "codex"),
        }

        out = {
            "experiment": "E02_central_skill_library_and_5_state_lifecycle",
            "env_check": env_check,
            "deterministic_preflight_cases": preflight_cases,
            "agy": test_agy_central_skills(central_lib, extra_roots),
            "omp": test_omp_central_skills(central_lib, extra_roots),
            "codex": test_codex_central_skills(central_lib, extra_roots),
            "post_live_config_check": common.assert_live_configs_unchanged(before_snap),
        }
        out_path = common.write_sanitized_result("e02_central_skills.json", out, extra_roots)
        print(f"Wrote {out_path}")
        print(json.dumps({
            "preflight_statuses": {k: (v["status"], v.get("reason") or v.get("action")) for k, v in preflight_cases.items()},
            "live_config_unchanged": out["post_live_config_check"]["live_config_unchanged"],
        }, indent=2))
        return 0
    finally:
        common.cleanup_temp_dir(central_lib)


if __name__ == "__main__":
    raise SystemExit(main())
