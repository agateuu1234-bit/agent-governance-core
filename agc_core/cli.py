"""Command-line interface for AGC Core v0.1."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
from typing import Any

from .cli_ai import register_ai_benchmark_subcommands, run_ai_cmd, run_benchmark_cmd
from .analytics import (
    aggregate_reports,
    analyze_trace,
    analyze_work_package,
    load_checkpack,
    load_review_records,
    render_markdown_report,
)
from .config_adapter import (
    _UNSET as _ADAPTER_UNSET,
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
from .emit_redactor import redact_payload, redact_text
from .onboarding import (
    _UNSET as _ONBOARD_UNSET,
    apply_onboarding,
    check_external_workflow_import,
    preview_onboarding,
)
from .profile_editor import (
    _UNSET as _PROFILE_UNSET,
    apply_profile_update,
    preview_profile_update,
    show_profile,
)
from .resolver import (
    AgcBlockedError,
    compact_load_payload,
    compact_resolve_payload,
    discover_skills,
    load_catalog,
    load_state,
    normalize_harness,
    parse_source_roots,
    resolve_task,
)
from .trace_adapter import load_trace, write_trace
from .workflow_checks import validate_workflow_graph
from .workflow_compiler import render_workflow_markdown
from .workflow_graph import load_workflow_context, normalize_workflow_graph, resolve_trusted_file
from .workflow_parser import load_workflow_flowchart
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


def _emit(payload: dict[str, Any], code: int, compact: bool = False) -> int:
    if compact:
        print(json.dumps(payload, separators=(",", ":")))
    else:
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


class _RedactingArgumentParser(argparse.ArgumentParser):
    """ArgumentParser that redacts home paths on error/usage streams when requested."""

    def __init__(self, *args: Any, redact_paths: bool = False, **kwargs: Any) -> None:
        self._redact_paths = redact_paths
        super().__init__(*args, **kwargs)

    def _print_message(self, message: str, file: Any = None) -> None:
        if message and self._redact_paths:
            message = redact_text(message)
        super()._print_message(message, file)


def _build_parser(*, redact_paths: bool = False) -> argparse.ArgumentParser:
    def _subparser_factory(**kwargs: Any) -> _RedactingArgumentParser:
        return _RedactingArgumentParser(redact_paths=redact_paths, **kwargs)

    p = _RedactingArgumentParser(
        prog="agc",
        description="AGC Core — Lightweight Governance Resolver CLI.",
        redact_paths=redact_paths,
    )
    p.add_argument("--library", type=Path, default=None, help="Path to the central governance library directory.")
    p.add_argument("--source-root", action="append", default=[], help="Trusted external root mapping as alias=/abs/path.")
    p.add_argument("--profile", type=Path, default=None, help="Optional agc-profile/v1 JSON path.")
    sub = p.add_subparsers(dest="cmd", required=True, parser_class=_subparser_factory)

    p_res = sub.add_parser("resolve", help="Resolve workflows and skills for a structured task proposal.")
    p_res.add_argument("--task-json", help="Inline task JSON object.")
    p_res.add_argument("--task-file", type=Path, help="Path to task JSON file.")
    p_res.add_argument("--save", type=Path, help="Optional per-task advisory state output path.")
    p_res.add_argument("--harness", help="Optional target harness token applied when task JSON omits 'harness'.")
    p_res.add_argument("--compact", action="store_true", help="Emit minified governance-preserving JSON output.")

    p_load = sub.add_parser("load", help="Restore and validate an advisory task snapshot against current catalog rules.")
    p_load.add_argument("--state", type=Path, required=True, help="Path to saved task snapshot JSON.")
    p_load.add_argument("--task-id", help="Expected task_id for scope verification.")
    p_load.add_argument("--workspace", help="Expected workspace identifier for scope verification.")
    p_load.add_argument("--harness", help="Receiving agent harness token to re-verify compatibility against.")
    p_load.add_argument("--compact", action="store_true", help="Emit minified, flattened governance-preserving JSON output.")

    p_disc = sub.add_parser("discover", help="List metadata for available open-ended professional skills.")
    p_disc.add_argument("--domain", help="Filter by domain or tag.")
    p_disc.add_argument("--harness", help="Annotate and filter out skills incompatible with this harness.")
    p_disc.add_argument("--query", help="Case-insensitive keyword filter across name, description, domains, and tags.")

    p_sk = sub.add_parser("skill", help="Manage centrally owned third-party skills in the central library.")
    sk_sub = p_sk.add_subparsers(dest="skill_cmd", required=True, parser_class=_subparser_factory)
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
    ad_sub = p_ad.add_subparsers(dest="adapter_cmd", required=True, parser_class=_subparser_factory)

    def _add_common_adapter_flags(sp: argparse.ArgumentParser, include_scope: bool = True) -> None:
        sp.add_argument("--agent", required=True, help="Target adapter agent (antigravity|codex|omp|claude).")
        if include_scope:
            sp.add_argument("--scope", choices=("project", "global"), default="project", help="Target entry scope.")
            sp.add_argument("--project-dir", type=Path, default=None, help="Project directory for project-scoped entries.")
        sp.add_argument("--home-dir", type=Path, default=None, help="Override user home directory.")

    _add_common_adapter_flags(ad_sub.add_parser("detect", help="Detect agent CLI binary, version, and native config."), include_scope=False)
    _add_common_adapter_flags(ad_sub.add_parser("locate", help="Locate target entry file, precedence chain, and conflicts."))

    p_ad_ren = ad_sub.add_parser("render", help="Render minimal deterministic AGC managed Markdown block.")
    p_ad_ren.add_argument("--agent", required=True, help="Target adapter agent (antigravity|codex|omp|claude).")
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
            sp_pd.add_argument("--expected-before-sha256", default=None, help="Expected pre-edit SHA-256 (use __ABSENT__ if file should not exist).")

    p_ad_ver = ad_sub.add_parser(
        "verify",
        help="Evaluate honest 7-state adapter verification (returns 0 normal, 3 drifted, 1 incompatible/blocked).",
    )
    p_ad_ver.add_argument("--agent", required=True, help="Target adapter agent (antigravity|codex|omp|claude).")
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

    _trace_fmts = ("auto", "agy_transcript", "agy_stream_json", "codex_rollout", "codex_exec_json")
    p_tr = sub.add_parser("trace", help="Parse an explicitly specified local agent log into agc-trace/v1.")
    p_tr.add_argument("--input", type=Path, required=True, help="Explicit local trace JSONL path.")
    p_tr.add_argument("--harness", default=None, help="Optional harness hint (antigravity|codex).")
    p_tr.add_argument("--format", choices=_trace_fmts, default="auto", help="Explicit log format or auto.")
    p_tr.add_argument("--redact-paths", action="store_true", help="Replace local home directory prefixes with <HOME>.")
    p_tr.add_argument("--output", type=Path, default=None, help="Optional JSON output file path.")

    p_an = sub.add_parser("analyze", help="Run offline governance adherence analytics on local agent trace(s).")
    p_an.add_argument("--input", action="append", type=Path, required=True, help="Explicit local trace JSONL path (repeatable).")
    p_an.add_argument("--harness", default=None, help="Optional uniform harness hint across inputs.")
    p_an.add_argument("--format", choices=_trace_fmts, default="auto", help="Uniform explicit format override or per-file auto.")
    p_an.add_argument("--state", type=Path, default=None, help="Optional advisory agc-state/v1 snapshot path.")
    p_an.add_argument("--checks", type=Path, default=None, help="Optional user agc-analytics-checks/v1 JSON path.")
    p_an.add_argument("--output-format", choices=("json", "markdown"), default="json", help="Report output format.")
    p_an.add_argument(
        "--governance-mode",
        choices=("auto", "agc", "native_md"),
        default="auto",
        help="Analytics governance mode (auto, agc, or native_md).",
    )
    p_an.add_argument("--work-package", default=None, help="Aggregate multiple traces into a work-package report.")
    p_an.add_argument(
        "--review-record",
        action="append",
        type=Path,
        default=[],
        help="Optional normalized review-routing record file (JSON or Markdown, repeatable).",
    )
    p_an.add_argument("--target-revision", default=None, help="Expected target revision SHA for work-package review alignment.")
    p_an.add_argument("--project-root", default=None, help="Optional explicit project root path for scoped worktree verification.")
    p_an.add_argument("--window-start", default=None, help="Optional inclusive UTC ISO-8601 window start boundary.")
    p_an.add_argument("--window-end", default=None, help="Optional exclusive UTC ISO-8601 window end boundary.")
    p_an.add_argument("--redact-paths", action="store_true", help="Replace local home directory prefixes with <HOME>.")
    p_an.add_argument("--output", type=Path, default=None, help="Optional output file path.")
    _add_workflow_subparser(sub, _subparser_factory)
    _register_onboard_parser(sub, _subparser_factory)
    _register_profile_parser(sub, _subparser_factory)
    register_ai_benchmark_subcommands(sub, _subparser_factory)
    return p


def _add_workflow_subparser(sub: Any, factory: Any) -> None:
    p_wf = sub.add_parser("workflow", help="Inspect, validate, and render workflow flowcharts (Zero AI).")
    wf_sub = p_wf.add_subparsers(dest="workflow_cmd", required=True, parser_class=factory)

    p_wg = wf_sub.add_parser("graph", help="Extract or load agc-workflow-graph/v1 flowchart for a workflow.")
    p_wg.add_argument("--workflow", required=True, help="Catalog workflow ID.")
    p_wg.add_argument("--validate", action="store_true", help="Run all 8 deterministic structural checks.")
    p_wg.add_argument("--harness", default=None, help="Optional target harness compatibility check.")
    p_wg.add_argument("--tools", default=None, help="Optional comma-separated available tools list.")
    p_wg.add_argument("--compact", action="store_true", help="Emit compact JSON output.")

    p_wv = wf_sub.add_parser("validate", help="Run deterministic structural checks on a workflow graph.")
    grp = p_wv.add_mutually_exclusive_group(required=True)
    grp.add_argument("--graph", type=Path, default=None, help="Path to agc-workflow-graph/v1 JSON file.")
    grp.add_argument("--workflow", default=None, help="Catalog workflow ID.")
    p_wv.add_argument("--harness", default=None, help="Optional target harness compatibility check.")
    p_wv.add_argument("--tools", default=None, help="Optional comma-separated available tools list.")

    p_wr = wf_sub.add_parser("render-md", help="Deterministically render SKILL.md from agc-workflow-graph/v1 JSON.")
    p_wr.add_argument("--graph", type=Path, required=True, help="Path to agc-workflow-graph/v1 JSON file.")
    p_wr.add_argument("--out", type=Path, default=None, help="Optional destination Markdown file path.")


def _read_graph_file(path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise AgcBlockedError("IO_ERROR", code=1, detail=f"Failed reading graph {path}: {exc}") from exc
    return normalize_workflow_graph(raw)


def _csv_tools(raw: str | None) -> list[str] | None:
    if raw is None:
        return None
    return [item.strip() for item in raw.split(",") if item.strip()]


def _run_workflow_cmd(
    args: argparse.Namespace, lib_res: Path | None, roots: dict[str, Path], profile_path: Path | None
) -> tuple[int, dict[str, Any]]:
    wc = args.workflow_cmd
    if wc == "render-md":
        graph = _read_graph_file(args.graph)
        md = render_workflow_markdown(graph)
        diff = ""
        if args.out is not None:
            import difflib
            import uuid
            old = args.out.read_text(encoding="utf-8") if args.out.is_file() else ""
            diff = "".join(difflib.unified_diff(old.splitlines(keepends=True), md.splitlines(keepends=True), fromfile=f"a/{args.out.name}", tofile=f"b/{args.out.name}"))
            args.out.parent.mkdir(parents=True, exist_ok=True)
            tmp = args.out.parent / f".{args.out.name}.{uuid.uuid4().hex}.tmp"
            tmp.write_text(md, encoding="utf-8")
            os.replace(tmp, args.out)
        return 0, {"status": "OK", "workflow_id": graph["workflow_id"], "out": str(args.out) if args.out else None, "diff": diff, "markdown": md}
    tools = _csv_tools(args.tools)
    if wc == "graph":
        assert lib_res is not None
        graph = load_workflow_flowchart(lib_res, roots, args.workflow, profile_path=profile_path)
        payload: dict[str, Any] = {"status": "OK", "is_authorization_or_pass": False, "flowchart": graph}
        if not args.validate:
            return 0, payload
        ctx = load_workflow_context(lib_res, roots, profile_path=profile_path)
        val = validate_workflow_graph(graph, catalog=ctx["catalog"], profile=ctx["profile"], trusted_roots=roots, source_file=graph.get("source_path"), expected_harness=args.harness, available_tools=tools)
        payload["validation"] = val
        return (0 if val["valid"] else 2), payload
    if args.workflow is not None:
        assert lib_res is not None
        ctx = load_workflow_context(lib_res, roots, profile_path=profile_path)
        graph = load_workflow_flowchart(lib_res, roots, args.workflow, profile_path=profile_path)
        val = validate_workflow_graph(graph, catalog=ctx["catalog"], profile=ctx["profile"], trusted_roots=roots, source_file=graph.get("source_path"), expected_harness=args.harness, available_tools=tools)
        return (0 if val["valid"] else 2), val
    graph = _read_graph_file(args.graph)
    if lib_res is not None:
        ctx = load_workflow_context(lib_res, roots, profile_path=profile_path)
        src_file = resolve_trusted_file(str(graph["source_path"]), roots) if graph.get("source_path") else None
        val = validate_workflow_graph(graph, catalog=ctx["catalog"], profile=ctx["profile"], trusted_roots=roots, source_file=src_file, expected_harness=args.harness, available_tools=tools)
    else:
        val = validate_workflow_graph(graph, expected_harness=args.harness, available_tools=tools)
    return (0 if val["valid"] else 2), val


def _register_onboard_parser(sub: Any, subparser_factory: Any) -> None:
    p_on = sub.add_parser("onboard", help="Zero-AI basic governance onboarding and workflow safety checks.")
    on_sub = p_on.add_subparsers(dest="onboard_cmd", required=True, parser_class=subparser_factory)
    for cmd_name, help_txt in (("preview", "Read-only onboarding diff preview."), ("apply", "Atomically apply onboarding with backup and rollback.")):
        sp = on_sub.add_parser(cmd_name, help=help_txt)
        sp.add_argument("--mode", choices=("preserve", "minimal_adaptation"), required=True)
        sp.add_argument("--doc", action="append", type=Path, default=[])
        sp.add_argument("--workflow", action="append", type=Path, default=[])
        sp.add_argument("--profile-out", type=Path, default=None)
        sp.add_argument("--profile-id", default=None)
        sp.add_argument("--classification-field", default=None)
        sp.add_argument("--allowed", action="append", default=[])
        sp.add_argument("--harness", action="append", default=[])
        sp.add_argument("--project-dir", type=Path, default=None)
        sp.add_argument("--home-dir", type=Path, default=None)
        sp.add_argument("--directive", action="append", default=[])
        sp.add_argument("--allow-unlicensed", action="store_true")
        if cmd_name == "apply":
            sp.add_argument("--confirm", action="store_true")
            sp.add_argument("--expected-hashes-json", default=None, help="JSON map of target -> expected sha256 or null.")
    p_chk = on_sub.add_parser("check-workflow", help="Run deterministic safety/license/provenance check on an external workflow MD.")
    p_chk.add_argument("--source", type=Path, required=True)
    p_chk.add_argument("--allowed-root", type=Path, default=None)
    p_chk.add_argument("--harness", action="append", default=[])
    p_chk.add_argument("--allow-unlicensed", action="store_true")


def _register_profile_parser(sub: Any, subparser_factory: Any) -> None:
    p_pr = sub.add_parser("profile", help="Inspect, preview, and apply declarative agc-profile/v1 updates.")
    pr_sub = p_pr.add_subparsers(dest="profile_cmd", required=True, parser_class=subparser_factory)
    pr_sub.add_parser("show", help="Show active profile JSON and catalog workflow/skill IDs.")
    for cmd_name, help_txt in (("preview", "Validate and preview diff for a proposed profile JSON."), ("apply", "Atomically apply validated profile update.")):
        sp = pr_sub.add_parser(cmd_name, help=help_txt)
        sp.add_argument("--proposed-file", type=Path, required=True)
        sp.add_argument("--profile-out", type=Path, default=None)
        if cmd_name == "apply":
            sp.add_argument("--confirm", action="store_true")
            sp.add_argument("--confirm-strip-warnings", action="store_true")
            sp.add_argument("--expected-sha256", default=None, help="Expected current SHA-256 (use __ABSENT__ if profile does not exist).")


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
        exp_sha: Any = _ADAPTER_UNSET
        if args.expected_before_sha256 is not None:
            exp_sha = None if args.expected_before_sha256 == "__ABSENT__" else args.expected_before_sha256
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
            expected_before_sha256=exp_sha,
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


def _write_text_output(text: str, output_path: Path | None) -> None:
    if output_path is None:
        print(text, end="" if text.endswith("\n") else "\n")
        return
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
    except OSError as exc:
        raise AgcBlockedError("IO_ERROR", detail=f"Failed writing output {output_path}: {exc}", path=str(output_path)) from exc


def _build_declared_context(
    lib_res: Path | None,
    roots: dict[str, Path],
    profile_path: Path | None,
) -> dict[str, Any] | None:
    if lib_res is None:
        return None
    # Validate catalog readability via existing load_catalog and inspect schema cleanly.
    load_catalog(lib_res, roots)
    cat_schema = None
    cat_sha256 = None
    try:
        cat_bytes = (lib_res / "catalog.json").read_bytes()
        cat_sha256 = hashlib.sha256(cat_bytes).hexdigest()
        cat_raw = json.loads(cat_bytes.decode("utf-8"))
        if isinstance(cat_raw, dict):
            cat_schema = cat_raw.get("schema")
    except (OSError, ValueError):
        cat_schema = None
    prof_id = None
    prof_sha256 = None
    if profile_path is not None:
        try:
            prof_bytes = profile_path.read_bytes()
            prof_sha256 = hashlib.sha256(prof_bytes).hexdigest()
            prof_raw = json.loads(prof_bytes.decode("utf-8"))
            if isinstance(prof_raw, dict):
                prof_id = prof_raw.get("profile_id")
        except (OSError, ValueError):
            prof_id = None
    return {
        "status": "provided",
        "source": str(lib_res),
        "catalog_schema": cat_schema,
        "catalog_sha256": cat_sha256,
        "profile_id": prof_id,
        "profile_sha256": prof_sha256,
    }


def _run_trace_cmd(args: argparse.Namespace) -> int:
    payload = load_trace(
        args.input,
        harness=args.harness,
        fmt=args.format,
        redact_paths=bool(args.redact_paths),
    )
    if args.output is not None:
        write_trace(payload, args.output)
    return _emit(payload, 0)


def _run_analyze_cmd(
    args: argparse.Namespace,
    lib_res: Path | None,
    roots: dict[str, Path],
    profile_path: Path | None,
) -> int:
    checks = load_checkpack(args.checks) if args.checks is not None else None
    declared = _build_declared_context(lib_res, roots, profile_path)
    # Canonical-internal analysis: ALWAYS load canonical raw traces unredacted.
    traces = [
        load_trace(inp, harness=args.harness, fmt=args.format, redact_paths=False)
        for inp in args.input
    ]
    if args.work_package:
        review_records: list[dict[str, Any]] | None = None
        if args.review_record:
            review_records = []
            for rec_path in args.review_record:
                review_records.extend(load_review_records(rec_path))
        payload: dict[str, Any] = analyze_work_package(
            traces,
            work_package_id=args.work_package.strip(),
            state_path=args.state,
            checks=checks,
            declared=declared,
            lib_dir=lib_res,
            roots=roots or None,
            profile_path=profile_path,
            governance_mode=args.governance_mode,
            review_records=review_records,
            target_revision=args.target_revision,
            project_root=args.project_root,
            window_start=args.window_start,
            window_end=args.window_end,
        )
    else:
        reports = [
            analyze_trace(
                tr,
                state_path=args.state,
                checks=checks,
                declared=declared,
                lib_dir=lib_res,
                roots=roots or None,
                profile_path=profile_path,
                governance_mode=args.governance_mode,
                project_root=args.project_root,
                window_start=args.window_start,
                window_end=args.window_end,
            )
            for tr in traces
        ]
        payload = reports[0] if len(reports) == 1 else {**aggregate_reports(reports), "reports": reports}
    # Redact-on-emit: redact structured payload ONCE before JSON or Markdown rendering.
    if args.redact_paths:
        payload = redact_payload(payload)
    if args.output_format == "markdown":
        rendered = render_markdown_report(payload)
        if args.redact_paths:
            rendered = redact_text(rendered)
        _write_text_output(rendered, args.output)
        return 0
    _write_text_output(json.dumps(payload, indent=2), args.output)
    return 0


def _has_redact_paths_flag(raw_argv: list[str]) -> bool:
    for tok in raw_argv:
        if tok == "--":
            break
        if len(tok) >= 3 and "--redact-paths".startswith(tok):
            return True
    return False


def _run_onboard_cmd(args: argparse.Namespace, lib_res: Path | None, roots: dict[str, Path]) -> tuple[int, dict[str, Any]]:
    if args.onboard_cmd == "check-workflow":
        res = check_external_workflow_import(
            args.source, allowed_root=args.allowed_root,
            target_harnesses=args.harness or None, allow_unlicensed=bool(args.allow_unlicensed),
        )
        return (0 if res["ok"] else 1), res
    assert lib_res is not None
    kwargs: dict[str, Any] = {
        "mode": args.mode, "docs": args.doc, "workflows": args.workflow,
        "profile_out": args.profile_out, "profile_id": args.profile_id,
        "classification_field": args.classification_field, "allowed_values": args.allowed,
        "target_harnesses": args.harness, "allow_unlicensed": bool(args.allow_unlicensed),
        "project_dir": args.project_dir, "home_dir": args.home_dir, "directives": args.directive,
    }
    if args.onboard_cmd == "preview":
        return 0, preview_onboarding(lib_res, roots, **kwargs)
    exp_hashes: Any = _ONBOARD_UNSET
    if args.expected_hashes_json is not None:
        try:
            exp_hashes = json.loads(args.expected_hashes_json)
        except json.JSONDecodeError as exc:
            raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail=f"Invalid --expected-hashes-json: {exc}") from exc
    return 0, apply_onboarding(lib_res, roots, confirm=bool(args.confirm), expected_before_hashes=exp_hashes, **kwargs)


def _run_profile_cmd(
    args: argparse.Namespace, lib_res: Path, roots: dict[str, Path], profile_path: Path | None
) -> tuple[int, dict[str, Any]]:
    if args.profile_cmd == "show":
        return 0, show_profile(lib_res, roots, profile_path=profile_path)
    try:
        proposed = json.loads(args.proposed_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AgcBlockedError("INVALID_PROFILE", detail=f"Cannot read proposed profile: {exc}") from exc
    target = args.profile_out or profile_path
    if args.profile_cmd == "preview":
        return 0, preview_profile_update(lib_res, proposed, roots=roots, current_profile_path=target)
    exp_sha: Any = _PROFILE_UNSET
    if args.expected_sha256 is not None:
        exp_sha = None if args.expected_sha256 == "__ABSENT__" else args.expected_sha256
    return 0, apply_profile_update(
        lib_res, proposed, roots=roots, current_profile_path=target,
        expected_before_sha256=exp_sha, confirm=bool(args.confirm),
        confirm_strip_warnings=bool(args.confirm_strip_warnings),
    )


def _library_required(args: argparse.Namespace) -> bool:
    if args.cmd in {"adapter", "trace", "analyze", "ai", "benchmark"}:
        return False
    if args.cmd == "workflow":
        return args.workflow_cmd == "graph" or bool(getattr(args, "workflow", None))
    if args.cmd == "onboard" and args.onboard_cmd == "check-workflow":
        return False
    return True


def _dispatch_d3_cmd(args: argparse.Namespace, lib_res: Path | None, roots: dict[str, Path]) -> tuple[int, dict[str, Any]] | None:
    if args.cmd == "onboard":
        return _run_onboard_cmd(args, lib_res, roots)
    if args.cmd == "profile":
        assert lib_res is not None
        return _run_profile_cmd(args, lib_res, roots, args.profile)
    return None


def _validate_analyze_args(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    if args.work_package is not None and not args.work_package.strip():
        parser.error("--work-package must be a non-empty string")
    if args.target_revision is not None and not args.target_revision.strip():
        parser.error("--target-revision must be a non-empty string")
    if not args.work_package and (args.review_record or args.target_revision is not None):
        parser.error("--review-record and --target-revision require --work-package")
def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    redact_requested = _has_redact_paths_flag(raw_argv)
    parser = _build_parser(redact_paths=redact_requested)
    args = parser.parse_args(raw_argv)
    redact_requested = bool(getattr(args, "redact_paths", False))
    if _library_required(args) and args.library is None:
        parser.error("the following arguments are required: --library")
    try:
        roots = parse_source_roots(args.library, args.source_root) if args.library is not None else {}
        lib_res = roots.get("library")
        if args.cmd == "adapter":
            code, payload = _run_adapter_cmd(args, lib_res, profile_path=args.profile)
            return _emit(payload, code)
        if args.cmd == "workflow":
            code, payload = _run_workflow_cmd(args, lib_res, roots, args.profile)
            return _emit(payload, code, compact=bool(getattr(args, "compact", False)))
        if args.cmd == "trace":
            return _run_trace_cmd(args)
        if args.cmd == "analyze":
            _validate_analyze_args(args, parser)
            return _run_analyze_cmd(args, lib_res, roots, args.profile)
        if args.cmd == "ai":
            code, payload = run_ai_cmd(args, lib_res, roots, args.profile)
            return _emit(payload, code)
        if args.cmd == "benchmark":
            code, payload = run_benchmark_cmd(args)
            return _emit(payload, code)
        d3_res = _dispatch_d3_cmd(args, lib_res, roots)
        if d3_res is not None:
            return _emit(d3_res[1], d3_res[0])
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
            if args.compact and code == 0:
                payload = compact_resolve_payload(payload)
            return _emit(payload, code, compact=args.compact)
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
            if args.compact and code in {0, 3}:
                payload = compact_load_payload(payload)
            return _emit(payload, code, compact=args.compact)
        if args.cmd == "skill":
            code, payload = _run_skill_cmd(args, lib_res, roots, profile_path=args.profile)
            return _emit(payload, code)
        return _emit(discover_skills(lib_res, roots, args.domain, args.harness, args.query), 0)
    except AgcBlockedError as exc:
        err_payload: dict[str, Any] = {
            "status": "BLOCKED",
            "reason": exc.reason,
            "is_authorization_or_pass": False,
            **exc.extra,
        }
        if redact_requested:
            err_payload = redact_payload(err_payload)
        return _emit(
            err_payload,
            exc.code,
            compact=bool(getattr(args, "compact", False)),
        )
