"""Deterministic AI diff proposal validator and locked confirmed applier."""
from __future__ import annotations

from datetime import datetime, timezone
import difflib
import hashlib
import json
import os
from pathlib import Path
import tempfile
from typing import Any

from .ai_proposal_io import (
    backup_dir_ready,
    match_trusted_root,
    open_parent_dirfd,
    read_leaf_nofollow,
    rollback_proposal_write,
    write_backup,
    write_dirfd_atomic,
)
from .config_adapter import _sha256_bytes
from .profile_editor import preview_profile_update
from .resolver import AgcBlockedError, load_catalog, parse_frontmatter
from .skills_manager import _library_write_lock
from .workflow_checks import validate_workflow_graph
from .workflow_graph import load_workflow_context, normalize_workflow_graph

__all__ = [
    "ALLOWED_JSON_FILENAMES",
    "FORBIDDEN_PATH_SEGMENTS",
    "FORBIDDEN_TARGET_NAMES",
    "MAX_PROPOSAL_BYTES",
    "PROPOSAL_POLICY_VERSION",
    "PROPOSAL_VALIDATION_SCHEMA",
    "TARGET_POLICIES",
    "apply_validated_proposal",
    "rollback_proposal_write",
    "validate_ai_diff_proposal",
]

PROPOSAL_VALIDATION_SCHEMA = "agc-ai-proposal-validation/v1"
PROPOSAL_POLICY_VERSION = "agc-proposal-policy/v1"
MAX_PROPOSAL_BYTES = 256 * 1024
TARGET_POLICIES = frozenset({"refactor_binding", "prompt_optimization", "workflow_graph", "governance_doc"})
FORBIDDEN_TARGET_NAMES = frozenset({
    "settings.json", "settings.local.json", "config.toml", "auth.json",
    "hooks.json", "agent.yml", "agent.yaml", "credentials.json", ".env",
    "skills-lock.json", "install_manifest.json", "review-models.yaml",
})
# Block AGC's own runtime package directories from AI proposal writes.
FORBIDDEN_PATH_SEGMENTS = frozenset({".git", ".agc-backups", ".agc-staging"}) | frozenset(
    f"agc_{pkg}" for pkg in ("core", "studio")
)
ALLOWED_JSON_FILENAMES = frozenset({"catalog.json", "profile.json", "workflow.graph.json"})
_HEX64 = frozenset("0123456789abcdefABCDEF")


def _is_hex64(val: Any) -> bool:
    return isinstance(val, str) and len(val) == 64 and all(ch in _HEX64 for ch in val)


def _canonical_sha(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _err(code: str, detail: str, **extra: Any) -> dict[str, Any]:
    return {"code": code, "detail": detail, **extra}


def _is_allowed_json_name(name: str) -> bool:
    low = name.lower()
    return low in ALLOWED_JSON_FILENAMES or low.endswith(".profile.json") or low.endswith(".graph.json")


def _is_workflow_json(name: str) -> bool:
    low = name.lower()
    return low == "workflow.graph.json" or low.endswith(".graph.json")


def _is_refactor_json(name: str) -> bool:
    low = name.lower()
    return low in {"catalog.json", "profile.json"} or low.endswith(".profile.json")


def _check_policy_rule(rel: Path, suffix: str, policy: str, exists: bool, create_only: bool) -> list[dict[str, Any]]:
    if policy == "refactor_binding":
        if suffix == ".md":
            if exists:
                return [_err("PROSE_MUTATION_BLOCKED", "Governance refactor cannot mutate existing Markdown prose.")]
            if not create_only:
                return [_err("FORBIDDEN_TARGET_FILE", "New Markdown split proposals must set create_only=true.")]
            return []
        if not _is_refactor_json(rel.name):
            return [_err("FORBIDDEN_TARGET_FILE", "refactor_binding allows catalog.json, profile.json/*.profile.json, and create_only .md only.")]
        return []
    if policy == "prompt_optimization" and suffix != ".md":
        return [_err("FORBIDDEN_TARGET_FILE", "Prompt optimization may target Markdown instruction docs only.")]
    if policy == "workflow_graph" and not _is_workflow_json(rel.name):
        return [_err("FORBIDDEN_TARGET_FILE", "workflow_graph policy allows workflow.graph.json/*.graph.json only.")]
    return []


def _check_target_policy(rel: Path, target_policy: str, exists: bool, create_only: bool) -> list[dict[str, Any]]:
    if not rel.parts:
        return [_err("TARGET_IS_DIRECTORY", "Target path resolves to root directory.")]
    low_name = rel.name.lower()
    if low_name in FORBIDDEN_TARGET_NAMES or any(seg.lower() in FORBIDDEN_PATH_SEGMENTS for seg in rel.parts):
        return [_err("FORBIDDEN_TARGET_FILE", f"Target '{rel.as_posix()}' is forbidden.")]
    suffix = rel.suffix.lower()
    if suffix not in {".md", ".json"}:
        return [_err("FORBIDDEN_TARGET_FILE", f"Suffix '{suffix}' is not writable (only .md and allowlisted .json).")]
    if suffix == ".json" and not _is_allowed_json_name(low_name):
        return [_err("FORBIDDEN_TARGET_FILE", f"JSON file '{rel.name}' is not allowlisted.")]
    errs = [_err("TARGET_ALREADY_EXISTS", f"Target already exists: {rel.as_posix()}.")] if (create_only and exists) else []
    errs.extend(_check_policy_rule(rel, suffix, target_policy, exists, create_only))
    return errs


def _validate_catalog_json(parsed: dict[str, Any], roots: dict[str, Path]) -> list[dict[str, Any]]:
    with tempfile.TemporaryDirectory(prefix="agc-cat-val-") as tmp:
        stage_dir = Path(tmp)
        (stage_dir / "catalog.json").write_text(json.dumps(parsed), encoding="utf-8")
        try:
            load_catalog(stage_dir, roots)
            return []
        except AgcBlockedError as exc:
            return [_err(exc.reason, f"Catalog validation failed: {exc.extra or exc.reason}")]


def _validate_workflow_target(
    parsed: dict[str, Any], before_bytes: bytes | None, lib_dir: Path | None, roots: dict[str, Path], profile_path: Path | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if lib_dir is None:
        return [_err("VALIDATION_CONTEXT_REQUIRED", "lib_dir is required for full workflow_graph validation.")], []
    baseline = None
    if before_bytes is not None:
        try:
            baseline = normalize_workflow_graph(json.loads(before_bytes.decode("utf-8")))
        except (UnicodeDecodeError, json.JSONDecodeError, AgcBlockedError) as exc:
            return [_err("INVALID_WORKFLOW_GRAPH", f"Existing baseline workflow graph is unreadable: {exc}")], []
    ctx = load_workflow_context(Path(lib_dir).resolve(), roots, profile_path=profile_path)
    vres = validate_workflow_graph(
        parsed, catalog=ctx["catalog"], profile=ctx["profile"], baseline_graph=baseline,
        trusted_roots=roots, check_compiled_md=False,
    )
    errs = list(vres["errors"])
    if vres["checks_skipped"]:
        errs.append(_err("PARTIAL_WORKFLOW_VALIDATION", f"Skipped checks: {vres['checks_skipped']}"))
    return errs, list(vres["warnings"])


def _validate_content_format(
    target: Path, content: str, before_bytes: bytes | None, lib_dir: Path | None, roots: dict[str, Path], profile_path: Path | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool]:
    low = target.name.lower()
    if low.endswith(".md"):
        if content.startswith("---\n") or content.startswith("---\r\n"):
            try:
                parse_frontmatter(content)
            except AgcBlockedError as exc:
                return [_err(exc.reason, f"Invalid Markdown frontmatter: {exc.extra or exc.reason}")], [], False
        return [], [], False
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as exc:
        return [_err("AI_SCHEMA_VIOLATION", f"Invalid JSON target content: {exc}")], [], False
    if not isinstance(parsed, dict):
        return [_err("AI_SCHEMA_VIOLATION", "JSON target content must be an object.")], [], False
    if low == "profile.json" or low.endswith(".profile.json"):
        if lib_dir is None:
            return [_err("VALIDATION_CONTEXT_REQUIRED", "lib_dir is required for full profile validation.")], [], False
        prev = preview_profile_update(Path(lib_dir).resolve(), parsed, roots=roots, current_profile_path=target)
        return list(prev["validation_errors"]), list(prev["strip_warnings"]), bool(prev["requires_strip_confirmation"])
    if low == "catalog.json":
        return _validate_catalog_json(parsed, roots), [], False
    if _is_workflow_json(low):
        errs, warns = _validate_workflow_target(parsed, before_bytes, lib_dir, roots, profile_path)
        return errs, warns, False
    return [_err("FORBIDDEN_TARGET_FILE", f"Unsupported JSON target: {target.name}")], [], False


def _validate_proposal_shape(proposal: Any) -> tuple[str, str, str | None, str, bool]:
    if not isinstance(proposal, dict):
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail="Proposal must be a JSON object.")
    target_path, content = proposal.get("target_path"), proposal.get("proposed_content")
    if not isinstance(target_path, str) or not target_path.strip() or not isinstance(content, str):
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail="Proposal requires target_path and proposed_content strings.")
    if "expected_before_sha256" not in proposal:
        raise AgcBlockedError("EXPECTED_HASH_REQUIRED", code=2, detail="Proposal requires explicit expected_before_sha256 (or null).")
    exp = proposal["expected_before_sha256"]
    if exp is not None and not _is_hex64(exp):
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail="expected_before_sha256 must be 64-hex string or null.")
    policy = str(proposal.get("target_policy") or "governance_doc")
    if policy not in TARGET_POLICIES:
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail=f"Invalid target_policy: {policy!r}")
    create_only = proposal.get("create_only", False)
    if not isinstance(create_only, bool):
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail="create_only must be boolean.")
    return target_path, content, exp, policy, create_only


def _validate_against_live(
    proposal: dict[str, Any], root_res: Path, rel: Path, before_bytes: bytes | None,
    *, trusted_roots: dict[str, Path], lib_dir: Path | None, profile_path: Path | None, backup_dir: Path | None,
) -> dict[str, Any]:
    _, content, exp_sha, policy, create_only = _validate_proposal_shape(proposal)
    target = root_res / rel
    after_bytes = content.encode("utf-8")
    errs: list[dict[str, Any]] = [_err("AI_OUTPUT_TOO_LARGE", f"Proposal exceeds {MAX_PROPOSAL_BYTES} bytes.")] if len(after_bytes) > MAX_PROPOSAL_BYTES else []
    warns: list[dict[str, Any]] = []
    req_strip = False
    errs.extend(_check_target_policy(rel, policy, before_bytes is not None, create_only))
    actual_sha = _sha256_bytes(before_bytes) if before_bytes is not None else None
    if exp_sha != actual_sha:
        errs.append(_err("STALE_TARGET", "On-disk SHA-256 differs from expected_before_sha256.", expected=exp_sha, actual=actual_sha))
    if not errs:
        f_errs, f_warns, req_strip = _validate_content_format(target, content, before_bytes, lib_dir, trusted_roots, profile_path)
        errs.extend(f_errs)
        warns.extend(f_warns)
    diff = "".join(difflib.unified_diff(
        (before_bytes.decode("utf-8", errors="replace") if before_bytes is not None else "").splitlines(keepends=True),
        content.splitlines(keepends=True),
        fromfile=f"a/{rel.as_posix()}" if before_bytes is not None else "/dev/null",
        tofile=f"b/{rel.as_posix()}",
    ))
    after_sha = _sha256_bytes(after_bytes)
    conf_digest = _canonical_sha({
        "policy_version": PROPOSAL_POLICY_VERSION, "target_policy": policy, "target_path": str(target),
        "before_sha256": actual_sha, "after_sha256": after_sha, "diff": diff,
        "warnings": warns, "requires_strip_confirmation": req_strip,
    })
    return {
        "schema": PROPOSAL_VALIDATION_SCHEMA, "valid": not errs, "target_policy": policy,
        "target_path": str(target), "before_sha256": actual_sha, "after_sha256": after_sha,
        "changed": before_bytes != after_bytes, "errors": errs, "warnings": warns,
        "requires_strip_confirmation": req_strip, "confirmation_digest": conf_digest,
        "diff": diff, "backup_ready": backup_dir_ready(lib_dir, backup_dir),
        "is_authorization_or_pass": False,
    }


def validate_ai_diff_proposal(
    proposal: dict[str, Any], *, trusted_roots: dict[str, Path],
    lib_dir: Path | None = None, profile_path: Path | None = None, backup_dir: Path | None = None,
) -> dict[str, Any]:
    """Deterministically validate an AI proposal before any user-confirmed write."""
    target_path, *_ = _validate_proposal_shape(proposal)
    root_res, rel = match_trusted_root(target_path, trusted_roots)
    pfd = open_parent_dirfd(root_res, rel, create=False)
    try:
        before_bytes, _ = read_leaf_nofollow(pfd, rel.name)
    finally:
        if pfd >= 0:
            os.close(pfd)
    return _validate_against_live(
        proposal, root_res, rel, before_bytes,
        trusted_roots=trusted_roots, lib_dir=lib_dir, profile_path=profile_path, backup_dir=backup_dir,
    )


def apply_validated_proposal(
    proposal: dict[str, Any], *, trusted_roots: dict[str, Path], lib_dir: Path,
    confirmed: bool = False, confirmation_digest: str | None = None,
    confirm_strip_warnings: bool = False, profile_path: Path | None = None, backup_dir: Path | None = None,
) -> dict[str, Any]:
    """Re-validate under lock with dir-fd O_NOFOLLOW, verify confirmation_digest, backup, and write."""
    if confirmed is not True:
        raise AgcBlockedError("CONFIRMATION_REQUIRED", code=1, detail="Explicit confirmed=True is required.")
    if not isinstance(confirmation_digest, str) or not _is_hex64(confirmation_digest):
        raise AgcBlockedError("CONFIRMATION_DIGEST_REQUIRED", code=1, detail="Exact confirmation_digest is required.")
    target_path, content, _, _, _ = _validate_proposal_shape(proposal)
    lib_res = Path(lib_dir).resolve()
    root_res, rel = match_trusted_root(target_path, trusted_roots)
    with _library_write_lock(lib_res):
        pfd = open_parent_dirfd(root_res, rel, create=True)
        try:
            before_bytes, _ = read_leaf_nofollow(pfd, rel.name)
            res = _validate_against_live(
                proposal, root_res, rel, before_bytes,
                trusted_roots=trusted_roots, lib_dir=lib_res, profile_path=profile_path, backup_dir=backup_dir,
            )
            if not res["valid"]:
                raise AgcBlockedError(str(res["errors"][0]["code"]), code=1, errors=res["errors"])
            if res["confirmation_digest"] != confirmation_digest:
                raise AgcBlockedError("CONFIRMATION_DIGEST_MISMATCH", code=1, expected=confirmation_digest, actual=res["confirmation_digest"])
            if res["requires_strip_confirmation"] and confirm_strip_warnings is not True:
                raise AgcBlockedError("NON_OVERRIDABLE_STRIP_CONFIRMATION_REQUIRED", code=1, warnings=res["warnings"])
            bid = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{os.urandom(4).hex()}"
            b_dir = (Path(backup_dir) if backup_dir else lib_res / ".agc-backups" / "ai-proposals") / bid
            write_backup(b_dir, before_bytes, res, bid)
            written_id = write_dirfd_atomic(pfd, rel.name, content.encode("utf-8"), before_bytes, res["before_sha256"])
            try:
                live_after, _ = read_leaf_nofollow(pfd, rel.name)
                if (_sha256_bytes(live_after) if live_after is not None else None) != res["after_sha256"]:
                    raise AgcBlockedError("IO_ERROR", code=1, detail="Post-write SHA-256 verification failed.")
            except Exception:
                rollback_proposal_write(
                    pfd, rel.name, existed=before_bytes is not None, written_id=written_id,
                    after_sha=res["after_sha256"], before_bytes=before_bytes, backup_dir=b_dir,
                )
                raise
        finally:
            os.close(pfd)
    return {
        "status": "APPLIED", "target_path": res["target_path"], "before_sha256": res["before_sha256"],
        "after_sha256": res["after_sha256"], "backup_id": bid, "backup_path": str(b_dir),
        "diff": res["diff"], "is_authorization_or_pass": False,
    }
