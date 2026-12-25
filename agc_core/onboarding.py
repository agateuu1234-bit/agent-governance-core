"""Zero-AI deterministic Basic Governance Onboarding (`preserve` & `minimal_adaptation`)."""
from __future__ import annotations

from datetime import datetime, timezone
import difflib
import json
import os
from pathlib import Path
from typing import Any, Iterable

from agc_core.adapter_specs import normalize_agent_name
from agc_core.config_adapter import (
    _atomic_write_bytes,
    _atomic_write_json,
    _default_cli_and_skill,
    _sha256_bytes,
    default_backup_root,
    deploy_adapter,
    locate_adapter,
    preview_adapter,
    public_preview_payload,
    restore_adapter,
)
from agc_core.resolver import AgcBlockedError, PROFILE_SCHEMA, load_governance_bundle
from agc_core.skills_manager import _library_write_lock
from agc_core.workflow_check import MAX_WORKFLOW_IMPORT_BYTES, check_external_workflow_import

ONBOARDING_MODES: frozenset[str] = frozenset({"preserve", "minimal_adaptation"})
_UNSET: Any = object()

__all__ = [
    "MAX_WORKFLOW_IMPORT_BYTES",
    "ONBOARDING_MODES",
    "apply_onboarding",
    "check_external_workflow_import",
    "preview_onboarding",
]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _json_bytes(payload: dict[str, Any]) -> bytes:
    return (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _map_to_trusted_root(path_val: Path, roots: dict[str, Path]) -> tuple[str, str, Path]:
    raw = Path(path_val)
    try:
        resolved = raw.resolve(strict=True) if raw.is_symlink() else raw.resolve()
    except OSError as exc:
        raise AgcBlockedError("UNSAFE_SYMLINK", path=str(raw), detail=str(exc)) from exc
    for alias, root_path in sorted(roots.items(), key=lambda kv: len(str(kv[1])), reverse=True):
        root_res = root_path.resolve()
        if resolved.is_relative_to(root_res):
            if raw.is_symlink() and not raw.parent.resolve().is_relative_to(root_res):
                raise AgcBlockedError("UNSAFE_SYMLINK", path=str(raw))
            return alias, resolved.relative_to(root_res).as_posix(), resolved
    raise AgcBlockedError("PATH_OUTSIDE_TRUSTED_ROOTS", path=str(raw), trusted_roots=sorted(roots.keys()))


def _load_existing_catalog(lib_dir: Path) -> tuple[dict[str, Any], bytes | None, list[dict[str, Any]]]:
    cat_path = lib_dir / "catalog.json"
    if not cat_path.exists():
        return {"schema": "agc-catalog/v2", "workflows": [], "skills": [], "skill_roots": []}, None, []
    try:
        before_bytes = cat_path.read_bytes()
        cat = json.loads(before_bytes.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AgcBlockedError("MISSING_OR_INVALID_CATALOG", detail=f"Invalid catalog.json: {exc}") from exc
    if not isinstance(cat, dict):
        raise AgcBlockedError("MISSING_OR_INVALID_CATALOG", detail="catalog.json must be a JSON object.")
    warns = (
        [{"code": "CATALOG_SCHEMA_UPGRADE_V1_TO_V2", "detail": "Existing agc-catalog/v1 will upgrade to agc-catalog/v2 on apply (backup created first)."}]
        if cat.get("schema", "agc-catalog/v1") == "agc-catalog/v1" else []
    )
    return cat, before_bytes, warns


def _build_profile_draft(
    *, mode: str, profile_id: str, doc_entries: list[dict[str, Any]],
    wf_names: list[str], cls_field: str | None, allowed_values: list[str],
) -> dict[str, Any]:
    prof: dict[str, Any] = {
        "schema": PROFILE_SCHEMA,
        "profile_id": profile_id,
        "mode": "workflow" if wf_names else "skills_only",
        "policy_docs": doc_entries,
    }
    if cls_field and allowed_values:
        prof["classification"] = {"field": cls_field, "allowed_values": allowed_values}
    if wf_names:
        routes: list[dict[str, Any]] = []
        if mode == "minimal_adaptation" and cls_field and allowed_values:
            routes.extend(
                {"id": f"route-{val.lower()}", "when": {"class_in": [val]}, "workflows": list(wf_names), "required_skills": [], "optional_skills": []}
                for val in allowed_values
            )
        routes.append({"id": "default", "when": {"default": True}, "workflows": list(wf_names), "required_skills": [], "optional_skills": []})
        prof["routes"] = routes
    return prof


def _diff_json(name: str, before_bytes: bytes | None, after_bytes: bytes) -> str:
    before_txt = before_bytes.decode("utf-8", errors="replace") if before_bytes is not None else ""
    after_txt = after_bytes.decode("utf-8", errors="replace")
    return "".join(difflib.unified_diff(
        before_txt.splitlines(keepends=True), after_txt.splitlines(keepends=True),
        fromfile=f"a/{name}" if before_bytes is not None else "/dev/null", tofile=f"b/{name}",
    ))


def _collect_workflows(
    workflows: Iterable[Path], roots: dict[str, Path], existing_wfs: list[Any],
    t_harnesses: list[str], allow_unlicensed: bool,
) -> tuple[list[dict[str, Any]], list[str], list[dict[str, Any]], list[dict[str, Any]]]:
    names_seen = {str(w.get("name")) for w in existing_wfs if isinstance(w, dict)}
    checks, added, warns, blocking = [], [], [], []
    for wf_p in workflows:
        src, rel, wf_res = _map_to_trusted_root(Path(wf_p), roots)
        chk = check_external_workflow_import(wf_res, allowed_root=roots[src], target_harnesses=t_harnesses, allow_unlicensed=allow_unlicensed)
        checks.append(chk)
        warns.extend(chk["warnings"])
        blocking.extend(chk["blocking_issues"])
        wf_name = chk.get("name") or Path(wf_p).stem
        if wf_name not in names_seen:
            existing_wfs.append({"name": wf_name, "kind": "workflow", "source_root": src, "rel_path": rel})
            names_seen.add(wf_name)
        added.append(wf_name)
    return checks, added, warns, blocking


def _build_adapter_plans(
    mode: str, t_harnesses: list[str], project_dir: Path | None, home_dir: Path | None,
    lib_res: Path, profile_id: str, directives: Iterable[str],
) -> tuple[list[dict[str, Any]], dict[str, str | None], list[dict[str, Any]]]:
    if mode != "minimal_adaptation" or not t_harnesses:
        return [], {}, []
    if project_dir is None:
        return [], {}, [{"code": "PROJECT_DIR_REQUIRED", "detail": "minimal_adaptation with target_harnesses requires project_dir."}]
    def_cli, def_skill = _default_cli_and_skill(home_dir or Path.home(), lib_dir=lib_res)
    plans, hashes, blocking = [], {}, []
    seen_targets: dict[str, str] = {}
    for th in t_harnesses:
        ag = normalize_agent_name(th)
        tgt = locate_adapter(ag, scope="project", project_dir=project_dir, home_dir=home_dir)["target_path"]
        if tgt in seen_targets:
            blocking.append({
                "code": "TARGET_PATH_CONFLICT", "target_path": tgt, "agents": [seen_targets[tgt], ag],
                "detail": f"Multiple adapters ({seen_targets[tgt]}, {ag}) target the same file: {tgt}.",
            })
            continue
        seen_targets[tgt] = ag
        pub = public_preview_payload(preview_adapter(
            ag, scope="project", project_dir=project_dir, home_dir=home_dir,
            lib_dir=None, profile_path=None, profile_id=profile_id,
            cli_path=def_cli, skill_path=def_skill, directives=directives,
        ))
        plans.append(pub)
        hashes[tgt] = pub["before_sha256"]
        blocking.extend(c for c in pub["conflicts"] if c.get("severity") == "blocking")
    return plans, hashes, blocking


def _collect_doc_entries(docs: Iterable[Path], roots: dict[str, Path]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for idx, doc_p in enumerate(docs, start=1):
        src, rel, _ = _map_to_trusted_root(Path(doc_p), roots)
        entries.append({"id": f"doc-{idx}-{Path(doc_p).stem}"[:128], "label": Path(doc_p).name[:160], "source_root": src, "rel_path": rel, "required": True})
    return entries


def _clean_str_list(values: Iterable[str]) -> list[str]:
    return [s for v in values if (s := str(v).strip())]


def preview_onboarding(
    lib_dir: Path, roots: dict[str, Path], *, mode: str,
    docs: Iterable[Path] = (), workflows: Iterable[Path] = (),
    profile_out: Path | None = None, profile_id: str | None = None,
    classification_field: str | None = None, allowed_values: Iterable[str] = (),
    target_harnesses: Iterable[str] = (), allow_unlicensed: bool = False,
    project_dir: Path | None = None, home_dir: Path | None = None,
    directives: Iterable[str] = (),
) -> dict[str, Any]:
    """Read-only onboarding preview producing whole-file catalog/profile diffs and adapter plans."""
    norm_mode = (mode or "").strip().lower()
    if norm_mode not in ONBOARDING_MODES:
        raise AgcBlockedError("INVALID_ONBOARDING_MODE", mode=mode, allowed=sorted(ONBOARDING_MODES))
    lib_res = Path(lib_dir).resolve()
    cat, cat_before, warnings = _load_existing_catalog(lib_res)
    doc_entries = _collect_doc_entries(docs, roots)
    t_harnesses = _clean_str_list(target_harnesses)
    proposed_cat = dict(cat)
    proposed_cat["schema"] = "agc-catalog/v2"
    existing_wfs = list(proposed_cat.get("workflows") or [])
    wf_checks, added_wfs, wf_warns, blocking = _collect_workflows(workflows, roots, existing_wfs, t_harnesses, allow_unlicensed)
    warnings.extend(wf_warns)
    proposed_cat["workflows"] = existing_wfs
    if not added_wfs and not (profile_out or doc_entries or classification_field):
        proposed_cat["mode"] = "skills_only"

    prof_path = Path(profile_out).resolve() if profile_out is not None else (lib_res / "profile.json")
    cls_field = (classification_field or "").strip() or None
    proposed_prof = _build_profile_draft(
        mode=norm_mode, profile_id=(profile_id or f"onboarded-{norm_mode}")[:128],
        doc_entries=doc_entries, wf_names=added_wfs, cls_field=cls_field, allowed_values=_clean_str_list(allowed_values),
    )
    prof_before = prof_path.read_bytes() if prof_path.is_file() else None
    adapter_plans, ad_hashes, ad_blocking = _build_adapter_plans(
        norm_mode, t_harnesses, project_dir, home_dir, lib_res, proposed_prof["profile_id"], directives
    )
    blocking.extend(ad_blocking)
    before_hashes: dict[str, str | None] = {
        "catalog.json": _sha256_bytes(cat_before) if cat_before is not None else None,
        str(prof_path): _sha256_bytes(prof_before) if prof_before is not None else None,
        **ad_hashes,
    }
    return {
        "status": "PREVIEW", "is_authorization_or_pass": False, "mode": norm_mode,
        "catalog_path": str(lib_res / "catalog.json"), "profile_path": str(prof_path),
        "proposed_catalog": proposed_cat, "proposed_profile": proposed_prof,
        "catalog_diff": _diff_json("catalog.json", cat_before, _json_bytes(proposed_cat)),
        "profile_diff": _diff_json(prof_path.name, prof_before, _json_bytes(proposed_prof)),
        "adapter_plans": adapter_plans, "workflow_checks": wf_checks,
        "before_hashes": before_hashes, "warnings": warnings, "blocking_issues": blocking, "can_apply": not blocking,
    }


def _restore_file_state(path: Path, orig: bytes | None) -> None:
    if orig is not None:
        _atomic_write_bytes(path, orig)
    else:
        path.unlink(missing_ok=True)


def _rollback_onboarding(
    cat_path: Path, orig_cat: bytes | None, cat_written: bool,
    prof_path: Path, orig_prof: bytes | None, prof_written: bool,
    adapter_backups: list[tuple[str, Path]],
) -> None:
    if prof_written:
        _restore_file_state(prof_path, orig_prof)
    if cat_written:
        _restore_file_state(cat_path, orig_cat)
    for ab_id, ab_root in reversed(adapter_backups):
        restore_adapter(ab_id, backup_dir=ab_root, force=True)


def _backup_onboarding_files(
    cat_path: Path, prof_path: Path, prev: dict[str, Any], backup_dir: Path | None, lib_res: Path
) -> tuple[str, Path, bytes | None, bytes | None]:
    bid = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{os.urandom(4).hex()}"
    b_dir = (Path(backup_dir) if backup_dir else lib_res / ".agc-backups" / "onboarding") / bid
    b_dir.mkdir(parents=True, exist_ok=True)
    orig_cat = cat_path.read_bytes() if cat_path.is_file() else None
    orig_prof = prof_path.read_bytes() if prof_path.is_file() else None
    if orig_cat is not None:
        _atomic_write_bytes(b_dir / "catalog.json.bak", orig_cat)
    if orig_prof is not None:
        _atomic_write_bytes(b_dir / "profile.json.bak", orig_prof)
    _atomic_write_json(b_dir / "meta.json", {"backup_id": bid, "mode": prev["mode"], "created_at_utc": _utc_now_iso(), "before_hashes": prev["before_hashes"]})
    return bid, b_dir, orig_cat, orig_prof


def apply_onboarding(
    lib_dir: Path, roots: dict[str, Path], *, mode: str,
    docs: Iterable[Path] = (), workflows: Iterable[Path] = (),
    profile_out: Path | None = None, profile_id: str | None = None,
    classification_field: str | None = None, allowed_values: Iterable[str] = (),
    target_harnesses: Iterable[str] = (), allow_unlicensed: bool = False,
    project_dir: Path | None = None, home_dir: Path | None = None,
    directives: Iterable[str] = (), confirm: bool = False,
    expected_before_hashes: Any = _UNSET, backup_dir: Path | None = None,
) -> dict[str, Any]:
    """Atomically apply onboarding with backup-first multi-file rollback on any failure."""
    if not confirm:
        raise AgcBlockedError("CONFIRMATION_REQUIRED", detail="Explicit confirm=True (--confirm) is required for onboarding apply.")
    lib_res = Path(lib_dir).resolve()
    with _library_write_lock(lib_res):
        prev = preview_onboarding(
            lib_res, roots, mode=mode, docs=docs, workflows=workflows, profile_out=profile_out,
            profile_id=profile_id, classification_field=classification_field, allowed_values=allowed_values,
            target_harnesses=target_harnesses, allow_unlicensed=allow_unlicensed,
            project_dir=project_dir, home_dir=home_dir, directives=directives,
        )
        if not prev["can_apply"]:
            raise AgcBlockedError(str(prev["blocking_issues"][0].get("code", "ONBOARDING_BLOCKED")), blocking_issues=prev["blocking_issues"])
        if expected_before_hashes is not _UNSET and (not isinstance(expected_before_hashes, dict) or expected_before_hashes != prev["before_hashes"]):
            raise AgcBlockedError("STALE_ONBOARDING_TARGET", expected=expected_before_hashes, actual=prev["before_hashes"])
        cat_path, prof_path = Path(prev["catalog_path"]), Path(prev["profile_path"])
        bid, b_dir, orig_cat, orig_prof = _backup_onboarding_files(cat_path, prof_path, prev, backup_dir, lib_res)
        cat_written = prof_written = False
        adapter_backups: list[tuple[str, Path]] = []
        deployed: list[dict[str, Any]] = []
        try:
            _atomic_write_json(cat_path, prev["proposed_catalog"])
            cat_written = True
            _atomic_write_json(prof_path, prev["proposed_profile"])
            prof_written = True
            load_governance_bundle(lib_res, roots, profile_path=prof_path)
            ab_root = default_backup_root("project", project_dir, home_dir or Path.home(), dict(os.environ))
            def_cli, def_skill = _default_cli_and_skill(home_dir or Path.home(), lib_dir=lib_res)
            for plan in prev["adapter_plans"]:
                res = deploy_adapter(
                    plan["agent"], scope="project", project_dir=project_dir, home_dir=home_dir,
                    lib_dir=None, profile_path=None, profile_id=prev["proposed_profile"]["profile_id"],
                    cli_path=def_cli, skill_path=def_skill, directives=directives,
                    confirm=True, backup_dir=ab_root, expected_before_sha256=plan["before_sha256"],
                )
                adapter_backups.append((res["backup_id"], ab_root))
                deployed.append(res)
        except Exception:
            _rollback_onboarding(cat_path, orig_cat, cat_written, prof_path, orig_prof, prof_written, adapter_backups)
            raise
        return {
            "status": "APPLIED", "is_authorization_or_pass": False, "mode": prev["mode"],
            "catalog_path": str(cat_path), "profile_path": str(prof_path), "backup_id": bid,
            "backup_path": str(b_dir), "deployed_adapters": deployed, "warnings": prev["warnings"],
        }
