"""Command-line interface for AGC Core v0.1."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
from typing import Any

from .config_adapter import (
    default_backup_root,
    deploy_adapter,
    detect_adapter,
    locate_adapter,
    preview_adapter,
    public_preview_payload,
    render_adapter,
    restore_adapter,
    verify_adapter,
)
from .resolver import AgcBlockedError, discover_skills, load_state, normalize_harness, parse_source_roots, resolve_task
from .skills_manager import (
    adopt_skill,
    inspect_skill,
    install_skill,
    list_skills,
    rollback_skill,
    search_skills,
    uninstall_skill,
    update_skill,
    verify_skills,
)


def _emit(payload: dict[str, Any], code: int) -> int:
    print(json.dumps(payload, indent=2))
    return code


def _read_task_raw(args: argparse.Namespace) -> str:
    if args.task_json is not None:
        return args.task_json
    if args.task_file is not None:
        try:
            return args.task_file.read_text(encoding="utf-8")
        except (OSError, ValueError) as exc:
            raise AgcBlockedError("IO_ERROR", detail=str(exc)) from exc
    return sys.stdin.read()


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="agc", description="AGC Core — Lightweight Governance Resolver CLI.")
    p.add_argument("--library", type=Path, default=None, help="Path to the central governance library directory.")
    p.add_argument("--source-root", action="append", default=[], help="Trusted external root mapping as alias=/abs/path.")
    p.add_argument("--profile", type=Path, default=None, help="Optional agc-profile/v1 JSON path.")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_res = sub.add_parser("resolve", help="Resolve workflows and skills for a structured task proposal.")
    p_res.add_argument("--task-json", help="Inline task JSON object.")
    p_res.add_argument("--task-file", type=Path, help="Path to task JSON file.")
    p_res.add_argument("--save", type=Path, help="Optional per-task advisory state output path.")
    p_res.add_argument("--harness", help="Optional target harness token applied when task JSON omits 'harness'.")

    p_load = sub.add_parser("load", help="Restore and validate an advisory task snapshot against current catalog rules.")
    p_load.add_argument("--state", type=Path, required=True, help="Path to saved task snapshot JSON.")
    p_load.add_argument("--task-id", help="Expected task_id for scope verification.")
    p_load.add_argument("--workspace", help="Expected workspace identifier for scope verification.")
    p_load.add_argument("--harness", help="Receiving agent harness token to re-verify compatibility against.")

    p_disc = sub.add_parser("discover", help="List metadata for available open-ended professional skills.")
    p_disc.add_argument("--domain", help="Filter by domain or tag.")
    p_disc.add_argument("--harness", help="Annotate and filter out skills incompatible with this harness.")
    p_disc.add_argument("--query", help="Case-insensitive keyword filter across name, description, domains, and tags.")

    p_sk = sub.add_parser("skill", help="Manage centrally owned third-party skills in the central library.")
    sk_sub = p_sk.add_subparsers(dest="skill_cmd", required=True)
    sk_sub.add_parser("list", help="List centrally discoverable skills with ownership state.")

    p_srch = sk_sub.add_parser("search", help="Search central skills or an external repository.")
    p_srch.add_argument("--query", help="Case-insensitive keyword filter.")
    p_srch.add_argument("--domain", help="Filter by domain or tag.")
    p_srch.add_argument("--source", help="External git URL, owner/repo, or local directory.")

    p_insp = sk_sub.add_parser("inspect", help="Inspect an external skill without installing or running scripts.")
    p_insp.add_argument("--source", required=True, help="External git URL, owner/repo, or local directory.")
    p_insp.add_argument("--skill", help="Target skill name inside a multi-skill repository.")
    p_insp.add_argument("--ref", help="Git branch, tag, or commit SHA.")
    p_insp.add_argument("--subpath", help="Relative skill directory inside source.")

    p_inst = sk_sub.add_parser("install", help="Install a skill once into the central library.")
    p_inst.add_argument("--source", required=True, help="External git URL, owner/repo, or local directory.")
    p_inst.add_argument("--skill", help="Target skill name inside a multi-skill repository.")
    p_inst.add_argument("--ref", help="Git branch, tag, or commit SHA.")
    p_inst.add_argument("--subpath", help="Relative skill directory inside source.")
    p_inst.add_argument("--allow-unlicensed", action="store_true", help="Explicitly permit skills with unknown license.")

    p_adp = sk_sub.add_parser("adopt", help="Adopt an existing unmanaged_library skill into skills-lock.json.")
    p_adp.add_argument("skill", help="Existing library skill name.")
    p_adp.add_argument("--allow-unlicensed", action="store_true", help="Explicitly permit adopting an unlicensed skill.")

    p_upd = sk_sub.add_parser("update", help="Update a managed skill and keep a rollback backup.")
    p_upd.add_argument("skill", help="Managed skill name.")
    p_upd.add_argument("--ref", help="Optional updated git branch, tag, or commit SHA.")
    p_upd.add_argument("--source", help="Optional updated source git URL or local directory.")
    p_upd.add_argument("--allow-unlicensed", action="store_true", default=None, help="Explicitly permit updated skill with unknown license.")

    p_rb = sk_sub.add_parser("rollback", help="Roll back a managed skill to a recorded backup revision.")
    p_rb.add_argument("skill", help="Managed skill name.")
    p_rb.add_argument("--rev", "--to-rev", dest="rev", help="Specific revision ID from previous_revisions (defaults to latest).")

    p_un = sk_sub.add_parser("uninstall", help="Uninstall a managed central skill.")
    p_un.add_argument("skill", help="Managed skill name.")
    p_un.add_argument("--keep-backup", action="store_true", help="Keep snapshot in .agc-backups after uninstall.")

    p_ver = sk_sub.add_parser("verify", help="Verify managed skill package hashes against skills-lock.json.")
    p_ver.add_argument("skill", nargs="?", help="Optional single skill name to verify.")

    p_ad = sub.add_parser("adapter", help="Inspect, render, preview, deploy, verify, and restore agent config adapters.")
    ad_sub = p_ad.add_subparsers(dest="adapter_cmd", required=True)

    def _add_common_adapter_flags(sp: argparse.ArgumentParser, include_scope: bool = True) -> None:
        sp.add_argument("--agent", required=True, help="Target adapter agent (antigravity|codex).")
        if include_scope:
            sp.add_argument("--scope", choices=("project", "global"), default="project", help="Target entry scope.")
            sp.add_argument("--project-dir", type=Path, default=None, help="Project directory for project-scoped entries.")
        sp.add_argument("--home-dir", type=Path, default=None, help="Override user home directory.")

    _add_common_adapter_flags(ad_sub.add_parser("detect", help="Detect agent CLI binary, version, and native config."), include_scope=False)
    _add_common_adapter_flags(ad_sub.add_parser("locate", help="Locate target entry file, precedence chain, and conflicts."))

    p_ad_ren = ad_sub.add_parser("render", help="Render minimal deterministic AGC managed Markdown block.")
    p_ad_ren.add_argument("--agent", required=True, help="Target adapter agent (antigravity|codex).")
    p_ad_ren.add_argument("--scope", choices=("project", "global"), default="project", help="Target entry scope.")
    p_ad_ren.add_argument("--home-dir", type=Path, default=None, help="Override user home directory.")
    p_ad_ren.add_argument("--skill-path", type=Path, default=None, help="Override canonical integration skill path.")
    p_ad_ren.add_argument("--cli-path", type=Path, default=None, help="Override agc CLI wrapper path.")
    p_ad_ren.add_argument("--profile-id", default=None, help="Optional governance profile identifier.")
    p_ad_ren.add_argument("--directive", action="append", default=[], help="Optional harness directive to check portability.")

    for name_cmd, help_txt in (
        ("preview", "Preview diff and conflicts without writing disk."),
        ("deploy", "Atomically deploy managed block after --confirm and backup."),
    ):
        sp_pd = ad_sub.add_parser(name_cmd, help=help_txt)
        _add_common_adapter_flags(sp_pd)
        sp_pd.add_argument("--skill-path", type=Path, default=None, help="Override canonical integration skill path.")
        sp_pd.add_argument("--cli-path", type=Path, default=None, help="Override agc CLI wrapper path.")
        sp_pd.add_argument("--profile-id", default=None, help="Optional governance profile identifier.")
        sp_pd.add_argument("--directive", action="append", default=[], help="Optional harness directive to check portability.")
        if name_cmd == "deploy":
            sp_pd.add_argument("--confirm", action="store_true", help="Explicit confirmation required to modify target file.")
            sp_pd.add_argument("--backup-dir", type=Path, default=None, help="Override adapter backup root directory.")

    p_ad_ver = ad_sub.add_parser(
        "verify",
        help="Evaluate honest 7-state adapter verification (returns 0 normal, 3 drifted, 1 incompatible/blocked).",
    )
    p_ad_ver.add_argument("--agent", required=True, help="Target adapter agent (antigravity|codex).")
    p_ad_ver.add_argument("--scope", choices=("project", "global"), default=None, help="Scope (defaults to project if --project-dir is set).")
    p_ad_ver.add_argument("--project-dir", type=Path, default=None, help="Project directory for project-scoped entries.")
    p_ad_ver.add_argument("--home-dir", type=Path, default=None, help="Override user home directory.")
    p_ad_ver.add_argument("--skill-path", type=Path, default=None, help="Override canonical integration skill path.")
    p_ad_ver.add_argument("--cli-path", type=Path, default=None, help="Override agc CLI wrapper path.")
    p_ad_ver.add_argument("--manifest", type=Path, default=None, help="Optional INSTALL_MANIFEST.json path.")
    p_ad_ver.add_argument("--verification-file", type=Path, default=None, help="Override agent-verifications.json path.")
    p_ad_ver.add_argument("--record", action="store_true", help="Record verification attestation in agent-verifications.json.")
    p_ad_ver.add_argument("--confirm", action="store_true", help="Explicit confirmation required when using --record.")
    p_ad_ver.add_argument(
        "--verification-level",
        choices=("static_wiring", "live_execution"),
        default="static_wiring",
        help="Verification level when recording attestation (defaults to static_wiring).",
    )
    p_ad_ver.add_argument(
        "--evidence-ref",
        default=None,
        help="Execution evidence report/artifact reference required with --verification-level live_execution.",
    )

    p_ad_res = ad_sub.add_parser("restore", help="Restore target instruction file from an atomic adapter backup.")
    p_ad_res.add_argument("--backup-id", required=True, help="Backup identifier from deploy output.")
    p_ad_res.add_argument("--backup-dir", type=Path, default=None, help="Adapter backup root directory.")
    p_ad_res.add_argument("--scope", choices=("project", "global"), default="project", help="Fallback backup scope when --backup-dir is omitted.")
    p_ad_res.add_argument("--project-dir", type=Path, default=None, help="Fallback project dir when --backup-dir is omitted.")
    p_ad_res.add_argument("--home-dir", type=Path, default=None, help="Override user home directory.")
    p_ad_res.add_argument("--force", action="store_true", help="Allow restore even if target changed after deploy.")
    return p


def _run_skill_cmd(
    args: argparse.Namespace, lib_res: Path, roots: dict[str, Path], profile_path: Path | None = None
) -> tuple[int, dict[str, Any]]:
    sc = args.skill_cmd
    if sc == "list":
        return 0, list_skills(lib_res, roots)
    if sc == "search":
        return 0, search_skills(lib_res, roots, args.query, args.source, args.domain)
    if sc == "inspect":
        return 0, inspect_skill(lib_res, roots, args.source, args.skill, args.ref, args.subpath)
    if sc == "install":
        return 0, install_skill(lib_res, roots, args.source, args.skill, args.ref, args.subpath, args.allow_unlicensed)
    if sc == "adopt":
        return 0, adopt_skill(lib_res, roots, args.skill, args.allow_unlicensed)
    if sc == "update":
        return 0, update_skill(lib_res, roots, args.skill, args.ref, args.source, args.allow_unlicensed)
    if sc == "rollback":
        return 0, rollback_skill(lib_res, roots, args.skill, args.rev)
    if sc == "uninstall":
        return 0, uninstall_skill(lib_res, roots, args.skill, args.keep_backup, profile_path=profile_path)
    return verify_skills(lib_res, roots, args.skill)


def _run_adapter_cmd(
    args: argparse.Namespace, lib_res: Path | None, profile_path: Path | None = None
) -> tuple[int, dict[str, Any]]:
    ac = args.adapter_cmd
    if ac == "detect":
        return 0, detect_adapter(args.agent, home_dir=args.home_dir)
    if ac == "locate":
        return 0, locate_adapter(args.agent, scope=args.scope, project_dir=args.project_dir, home_dir=args.home_dir)
    if ac == "render":
        return 0, render_adapter(
            args.agent,
            scope=args.scope,
            home_dir=args.home_dir,
            lib_dir=lib_res,
            skill_path=args.skill_path,
            cli_path=args.cli_path,
            profile_id=args.profile_id,
            profile_path=profile_path,
            directives=args.directive,
        )
    if ac == "preview":
        raw = preview_adapter(
            args.agent,
            scope=args.scope,
            project_dir=args.project_dir,
            home_dir=args.home_dir,
            lib_dir=lib_res,
            skill_path=args.skill_path,
            cli_path=args.cli_path,
            profile_id=args.profile_id,
            profile_path=profile_path,
            directives=args.directive,
        )
        return 0, public_preview_payload(raw)
    if ac == "deploy":
        return 0, deploy_adapter(
            args.agent,
            scope=args.scope,
            project_dir=args.project_dir,
            home_dir=args.home_dir,
            lib_dir=lib_res,
            skill_path=args.skill_path,
            cli_path=args.cli_path,
            profile_id=args.profile_id,
            profile_path=profile_path,
            directives=args.directive,
            confirm=args.confirm,
            backup_dir=args.backup_dir,
        )
    if ac == "verify":
        payload = verify_adapter(
            args.agent,
            scope=args.scope,
            project_dir=args.project_dir,
            home_dir=args.home_dir,
            lib_dir=lib_res,
            manifest_path=args.manifest,
            verification_file=args.verification_file,
            cli_path=args.cli_path,
            skill_path=args.skill_path,
            record=args.record,
            confirm=args.confirm,
            verification_level=args.verification_level,
            evidence_ref=args.evidence_ref,
        )
        st = payload["status"]
        code = 3 if st == "drifted" else (1 if st == "incompatible_or_unknown" else 0)
        return code, payload
    b_dir = args.backup_dir or default_backup_root(
        args.scope, args.project_dir, args.home_dir or Path.home(), dict(os.environ)
    )
    return 0, restore_adapter(args.backup_id, backup_dir=b_dir, force=args.force)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.cmd != "adapter" and args.library is None:
        parser.error("the following arguments are required: --library")
    try:
        roots = parse_source_roots(args.library, args.source_root) if args.library is not None else {}
        lib_res = roots.get("library")
        if args.cmd == "adapter":
            code, payload = _run_adapter_cmd(args, lib_res, profile_path=args.profile)
            return _emit(payload, code)
        assert lib_res is not None
        if args.cmd == "resolve":
            raw_task = _read_task_raw(args)
            if args.harness:
                try:
                    parsed_task = json.loads(raw_task)
                except ValueError:
                    parsed_task = None
                if isinstance(parsed_task, dict):
                    h_cli = normalize_harness(args.harness)
                    if not parsed_task.get("harness"):
                        parsed_task["harness"] = h_cli
                        raw_task = json.dumps(parsed_task)
                    else:
                        h_json = normalize_harness(str(parsed_task["harness"]))
                        if h_json != h_cli:
                            raise AgcBlockedError(
                                "HARNESS_MISMATCH",
                                cli_harness=args.harness,
                                task_harness=parsed_task["harness"],
                            )
            code, payload = resolve_task(lib_res, roots, raw_task, args.save, profile_path=args.profile)
            return _emit(payload, code)
        if args.cmd == "load":
            code, payload = load_state(
                lib_res,
                roots,
                args.state,
                args.task_id,
                args.workspace,
                profile_path=args.profile,
                expected_harness=args.harness,
            )
            return _emit(payload, code)
        if args.cmd == "skill":
            code, payload = _run_skill_cmd(args, lib_res, roots, profile_path=args.profile)
            return _emit(payload, code)
        return _emit(discover_skills(lib_res, roots, args.domain, args.harness, args.query), 0)
    except AgcBlockedError as exc:
        return _emit({"status": "BLOCKED", "reason": exc.reason, "is_authorization_or_pass": False, **exc.extra}, exc.code)
