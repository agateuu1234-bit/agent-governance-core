"""Command-line interface for AGC Core v0.1."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

from .resolver import AgcBlockedError, discover_skills, load_state, parse_source_roots, resolve_task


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
    p = argparse.ArgumentParser(prog="agc", description="AGC Core v0.1 — Lightweight Governance Resolver CLI.")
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
    return p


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
        return _emit(discover_skills(lib_res, roots, args.domain, args.harness, args.query), 0)
    except AgcBlockedError as exc:
        return _emit({"status": "BLOCKED", "reason": exc.reason, "is_authorization_or_pass": False, **exc.extra}, exc.code)
