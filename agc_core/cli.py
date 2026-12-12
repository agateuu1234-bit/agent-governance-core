"""Command-line interface for AGC Core."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

from .resolver import AgcBlockedError, discover_skills, load_state, parse_source_roots, resolve_task
from .version import __version__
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
    p = argparse.ArgumentParser(prog="agc", description=f"AGC Core v{__version__} — Lightweight Governance Resolver CLI.")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("--library", type=Path, required=True, help="Path to the central governance library directory.")
    p.add_argument("--source-root", action="append", default=[], help="Trusted external root mapping as alias=/abs/path.")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_res = sub.add_parser("resolve", help="Resolve workflows and skills for a structured task proposal.")
    p_res.add_argument("--task-json", help="Inline task JSON object.")
    p_res.add_argument("--task-file", type=Path, help="Path to task JSON file.")
    p_res.add_argument("--save", type=Path, help="Optional per-task advisory state output path.")

    p_load = sub.add_parser("load", help="Restore and validate an advisory task snapshot against current catalog rules.")
    p_load.add_argument("--state", type=Path, required=True, help="Path to saved task snapshot JSON.")
    p_load.add_argument("--task-id", help="Expected task_id for scope verification.")
    p_load.add_argument("--workspace", help="Expected workspace identifier for scope verification.")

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
    p_inst.add_argument(
        "--expected-commit",
        help="Optional one-time inspected Git commit SHA without setting a persistent update ref.",
    )
    p_inst.add_argument(
        "--expected-package-sha256",
        help="Optional inspected 64-hex package SHA-256 to enforce inspect-to-install consistency.",
    )
    p_inst.add_argument(
        "--expected-payload-sha256",
        help="Optional inspected 64-hex raw payload + mode SHA-256 to enforce exact install binding.",
    )
    p_inst.add_argument(
        "--expected-license-sha256",
        help="Optional inspected 64-hex license evidence SHA-256 to bind resolved root/skill license.",
    )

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
    return p


def _run_skill_cmd(args: argparse.Namespace, lib_res: Path, roots: dict[str, Path]) -> tuple[int, dict[str, Any]]:
    sc = args.skill_cmd
    if sc == "list":
        return 0, list_skills(lib_res, roots)
    if sc == "search":
        return 0, search_skills(lib_res, roots, args.query, args.source, args.domain)
    if sc == "inspect":
        return 0, inspect_skill(lib_res, roots, args.source, args.skill, args.ref, args.subpath)
    if sc == "install":
        return 0, install_skill(
            lib_res,
            roots,
            args.source,
            args.skill,
            args.ref,
            args.subpath,
            args.allow_unlicensed,
            expected_package_sha256=args.expected_package_sha256,
            expected_payload_sha256=args.expected_payload_sha256,
            expected_license_sha256=args.expected_license_sha256,
            expected_commit=args.expected_commit,
        )
    if sc == "adopt":
        return 0, adopt_skill(lib_res, roots, args.skill, args.allow_unlicensed)
    if sc == "update":
        return 0, update_skill(lib_res, roots, args.skill, args.ref, args.source, args.allow_unlicensed)
    if sc == "rollback":
        return 0, rollback_skill(lib_res, roots, args.skill, args.rev)
    if sc == "uninstall":
        return 0, uninstall_skill(lib_res, roots, args.skill, args.keep_backup)
    return verify_skills(lib_res, roots, args.skill)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    args = _build_parser().parse_args(argv)
    try:
        roots = parse_source_roots(args.library, args.source_root)
        lib_res = roots["library"]
        if args.cmd == "resolve":
            code, payload = resolve_task(lib_res, roots, _read_task_raw(args), args.save)
            return _emit(payload, code)
        if args.cmd == "load":
            code, payload = load_state(lib_res, roots, args.state, args.task_id, args.workspace)
            return _emit(payload, code)
        if args.cmd == "skill":
            code, payload = _run_skill_cmd(args, lib_res, roots)
            return _emit(payload, code)
        return _emit(discover_skills(lib_res, roots, args.domain, args.harness, args.query), 0)
    except AgcBlockedError as exc:
        return _emit({"status": "BLOCKED", "reason": exc.reason, "is_authorization_or_pass": False, **exc.extra}, exc.code)
