"""Track D3 backend HTTP endpoint handlers for AGC Studio (zero UI code)."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from agc_core.adapter_specs import normalize_agent_name
from agc_core.config_adapter import (
    default_backup_root,
    deploy_adapter,
    locate_adapter,
    preview_adapter,
    public_preview_payload,
    restore_adapter,
    verify_adapter,
)
from agc_core.onboarding import apply_onboarding, preview_onboarding
from agc_core.profile_editor import apply_profile_update, preview_profile_update, show_profile
from agc_core.resolver import AgcBlockedError

from .diagnostics import _resolve_cli_and_skill, load_manifest_summary


def _opt_str(body: dict[str, Any], key: str) -> str | None:
    val = body.get(key)
    if val is None:
        return None
    if not isinstance(val, str):
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail=f"Field '{key}' must be a string.")
    s = val.strip()
    return s or None


def _opt_bool(body: dict[str, Any], key: str, default: bool = False) -> bool:
    if key not in body:
        return default
    val = body[key]
    if not isinstance(val, bool):
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail=f"Field '{key}' must be a boolean.")
    return val


def _str_list(body: dict[str, Any], key: str) -> list[str]:
    val = body.get(key)
    if val is None:
        return []
    if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail=f"Field '{key}' must be a list of strings.")
    return [x.strip() for x in val if x.strip()]


def _path_list(body: dict[str, Any], key: str) -> list[Path]:
    return [Path(p) for p in _str_list(body, key)]


def _is_verified_and_switchable(ver: dict[str, Any]) -> bool:
    return bool(
        ver["status"] == "currently_verified"
        and ver["installed"]
        and not any(c.get("severity") == "blocking" or c.get("deploy_blocked") for c in ver["conflicts"])
    )


def _check_global_scope_guard(agent: str, home: Path, env_map: dict[str, str], allow_global: bool) -> None:
    if not allow_global:
        raise AgcBlockedError("GLOBAL_SCOPE_NOT_PERMITTED", detail="Explicit allow_global_scope=true is required for global scope mutations.")
    loc = locate_adapter(agent, scope="global", home_dir=home, env=env_map)
    target_res = Path(loc["target_path"]).resolve(strict=False)
    if not target_res.is_relative_to(home.resolve(strict=False)):
        raise AgcBlockedError("GLOBAL_SCOPE_NOT_PERMITTED", target_path=str(target_res), detail="Global target escapes configured home_dir.")


def _require_project_dir(body: dict[str, Any]) -> Path:
    raw = _opt_str(body, "project_dir")
    if not raw:
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail="Field 'project_dir' is required for project scope.")
    p = Path(raw)
    if not p.is_dir():
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail=f"project_dir does not exist: {raw}")
    return p


def _handle_switch_deploy(
    cfg: Any, lib_dir: Path, ag: str, scope: str, proj: Path | None,
    home: Path, env_map: dict[str, str], body: dict[str, Any],
) -> dict[str, Any]:
    if "expected_before_sha256" not in body:
        raise AgcBlockedError("EXPECTED_HASH_REQUIRED", code=2, detail="Field 'expected_before_sha256' is required for deploy (use null if absent).")
    exp_sha = body["expected_before_sha256"]
    if exp_sha is not None and not isinstance(exp_sha, str):
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail="Field 'expected_before_sha256' must be a string or null.")
    manifest = load_manifest_summary(cfg.manifest_path)
    which_fn = cfg.which_fn
    def_cli, def_skill = _resolve_cli_and_skill(lib_dir, home, manifest, which_fn or (lambda _c: None))
    ver = verify_adapter(
        ag, scope=scope, project_dir=proj, home_dir=home, env=env_map, lib_dir=lib_dir,
        manifest=manifest, cli_path=def_cli, skill_path=def_skill,
        which_fn=which_fn, version_fn=cfg.version_fn,
    )
    if not _is_verified_and_switchable(ver):
        raise AgcBlockedError("UNVERIFIED_HARNESS", agent=ag, scope=scope, status=ver["status"], verification_state="unverified", drift_reasons=ver["drift_reasons"])
    if scope == "global":
        _check_global_scope_guard(ag, home, env_map, _opt_bool(body, "allow_global_scope", False))
    prev = preview_adapter(
        ag, scope=scope, project_dir=proj, home_dir=home, env=env_map, lib_dir=lib_dir,
        cli_path=def_cli, skill_path=def_skill, profile_path=cfg.profile_path,
    )
    if prev["before_sha256"] != exp_sha:
        raise AgcBlockedError("STALE_ADAPTER_TARGET", target_path=prev["target_path"], expected_before_sha256=exp_sha, actual_before_sha256=prev["before_sha256"])
    if prev["is_first_takeover"] and not _opt_bool(body, "confirm_first_takeover", False):
        raise AgcBlockedError("FIRST_TAKEOVER_CONFIRMATION_REQUIRED", target_path=prev["target_path"])
    b_root = default_backup_root(scope, proj, home, env_map)
    return deploy_adapter(
        ag, scope=scope, project_dir=proj, home_dir=home, env=env_map, lib_dir=lib_dir,
        cli_path=def_cli, skill_path=def_skill, profile_path=cfg.profile_path,
        confirm=True, backup_dir=b_root, expected_before_sha256=exp_sha,
    )


def handle_adapter_switch(cfg: Any, lib_dir: Path, body: dict[str, Any]) -> dict[str, Any]:
    """Handle `POST /api/adapters/switch` (`preview`, `deploy`, `restore`) with verified-only deploy gate."""
    ag = normalize_agent_name(_opt_str(body, "agent") or "")
    action = (_opt_str(body, "action") or "").lower()
    if action not in {"preview", "deploy", "restore"}:
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail="Field 'action' must be preview, deploy, or restore.")
    scope = (_opt_str(body, "scope") or "project").lower()
    if scope not in {"project", "global"}:
        raise AgcBlockedError("INVALID_SCOPE", scope=scope, allowed=["project", "global"])
    home = cfg.home_dir if cfg.home_dir is not None else Path.home()
    env_map = dict(os.environ)
    proj = _require_project_dir(body) if scope == "project" else None

    if action == "preview":
        manifest = load_manifest_summary(cfg.manifest_path)
        def_cli, def_skill = _resolve_cli_and_skill(lib_dir, home, manifest, cfg.which_fn or (lambda _c: None))
        ver = verify_adapter(
            ag, scope=scope, project_dir=proj, home_dir=home, env=env_map, lib_dir=lib_dir,
            manifest=manifest, cli_path=def_cli, skill_path=def_skill,
            which_fn=cfg.which_fn, version_fn=cfg.version_fn,
        )
        pub = public_preview_payload(preview_adapter(
            ag, scope=scope, project_dir=proj, home_dir=home, env=env_map, lib_dir=lib_dir,
            cli_path=def_cli, skill_path=def_skill, profile_path=cfg.profile_path,
        ))
        pub["precedence_chain"] = locate_adapter(
            ag, scope=scope, project_dir=proj, home_dir=home, env=env_map
        )["precedence_chain"]
        pub["verification_state"] = "verified" if ver["status"] == "currently_verified" else "unverified"
        pub["one_click_switch_allowed"] = _is_verified_and_switchable(ver)
        return pub
    if action == "deploy":
        return _handle_switch_deploy(cfg, lib_dir, ag, scope, proj, home, env_map, body)

    backup_id = _opt_str(body, "backup_id")
    if not backup_id:
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail="Field 'backup_id' is required for restore.")
    if scope == "global":
        _check_global_scope_guard(ag, home, env_map, _opt_bool(body, "allow_global_scope", False))
    b_root = default_backup_root(scope, proj, home, env_map)
    return restore_adapter(backup_id, backup_dir=b_root, force=_opt_bool(body, "force", False))


def _confined_profile_out(lib_dir: Path, body: dict[str, Any]) -> Path | None:
    raw = _opt_str(body, "profile_out")
    if not raw:
        return None
    lib_res = lib_dir.resolve()
    cand = Path(raw).resolve() if Path(raw).is_absolute() else (lib_res / raw).resolve()
    if not cand.is_relative_to(lib_res):
        raise AgcBlockedError("PATH_OUTSIDE_TRUSTED_ROOTS", path=raw, detail="profile_out must stay inside library_dir.")
    return cand


def _onboard_kwargs(lib_dir: Path, body: dict[str, Any]) -> dict[str, Any]:
    proj_raw = _opt_str(body, "project_dir")
    return {
        "mode": _opt_str(body, "mode") or "",
        "docs": _path_list(body, "docs"),
        "workflows": _path_list(body, "workflows"),
        "profile_out": _confined_profile_out(lib_dir, body),
        "profile_id": _opt_str(body, "profile_id"),
        "classification_field": _opt_str(body, "classification_field"),
        "allowed_values": _str_list(body, "allowed_values"),
        "target_harnesses": _str_list(body, "target_harnesses"),
        "allow_unlicensed": _opt_bool(body, "allow_unlicensed", False),
        "project_dir": Path(proj_raw) if proj_raw else None,
        "directives": _str_list(body, "directives"),
    }


def _verify_onboarding_harnesses(
    cfg: Any, lib_dir: Path, kw: dict[str, Any]
) -> dict[str, dict[str, Any]]:
    if kw["mode"].strip().lower() != "minimal_adaptation" or not kw["target_harnesses"] or kw["project_dir"] is None:
        return {}
    home = cfg.home_dir if cfg.home_dir is not None else Path.home()
    env_map = dict(os.environ)
    manifest = load_manifest_summary(cfg.manifest_path)
    def_cli, def_skill = _resolve_cli_and_skill(lib_dir, home, manifest, cfg.which_fn or (lambda _c: None))
    out: dict[str, dict[str, Any]] = {}
    for th in kw["target_harnesses"]:
        ag = normalize_agent_name(th)
        out[ag] = verify_adapter(
            ag, scope="project", project_dir=kw["project_dir"], home_dir=home, env=env_map, lib_dir=lib_dir,
            manifest=manifest, cli_path=def_cli, skill_path=def_skill,
            which_fn=cfg.which_fn, version_fn=cfg.version_fn,
        )
    return out


def handle_onboard_preview(cfg: Any, lib_dir: Path, roots: dict[str, Path], body: dict[str, Any]) -> dict[str, Any]:
    """Handle read-only `POST /api/onboard/preview`, surfacing verified-only harness gating."""
    kw = _onboard_kwargs(lib_dir, body)
    res = preview_onboarding(lib_dir, roots, home_dir=cfg.home_dir, **kw)
    vers = _verify_onboarding_harnesses(cfg, lib_dir, kw)
    if vers:
        blocking = list(res.get("blocking_issues") or [])
        for plan in res.get("adapter_plans") or []:
            ver = vers.get(plan["agent"])
            if ver is not None:
                allowed = _is_verified_and_switchable(ver)
                plan["verification_state"] = "verified" if ver["status"] == "currently_verified" else "unverified"
                plan["one_click_switch_allowed"] = allowed
                if not allowed:
                    blocking.append({
                        "code": "UNVERIFIED_HARNESS", "agent": plan["agent"], "scope": "project",
                        "status": ver["status"], "verification_state": "unverified",
                        "detail": f"Adapter '{plan['agent']}' is not live_execution verified for one-click onboarding deployment.",
                    })
        res["blocking_issues"] = blocking
        res["can_apply"] = not blocking
    return res


def handle_onboard_apply(cfg: Any, lib_dir: Path, roots: dict[str, Path], body: dict[str, Any]) -> dict[str, Any]:
    """Handle mutating `POST /api/onboard/apply` enforcing expected_before_hashes and verified-only harnesses."""
    if "expected_before_hashes" not in body or not isinstance(body["expected_before_hashes"], dict):
        raise AgcBlockedError("EXPECTED_HASH_REQUIRED", code=2, detail="Field 'expected_before_hashes' object is required.")
    kw = _onboard_kwargs(lib_dir, body)
    vers = _verify_onboarding_harnesses(cfg, lib_dir, kw)
    for ag, ver in vers.items():
        if not _is_verified_and_switchable(ver):
            raise AgcBlockedError(
                "UNVERIFIED_HARNESS", agent=ag, scope="project", status=ver["status"],
                verification_state="unverified", drift_reasons=ver["drift_reasons"],
            )
    return apply_onboarding(
        lib_dir, roots, home_dir=cfg.home_dir, confirm=True,
        expected_before_hashes=body["expected_before_hashes"], **kw,
    )


def handle_profile_get(cfg: Any, lib_dir: Path, roots: dict[str, Path]) -> dict[str, Any]:
    """Handle read-only `GET /api/profile`."""
    return show_profile(lib_dir, roots, profile_path=cfg.profile_path)


def handle_profile_preview(cfg: Any, lib_dir: Path, roots: dict[str, Path], body: dict[str, Any]) -> dict[str, Any]:
    """Handle read-only `POST /api/profile/preview`."""
    proposed = body.get("profile")
    target = _confined_profile_out(lib_dir, body) or cfg.profile_path
    return preview_profile_update(lib_dir, proposed, roots=roots, current_profile_path=target)


def handle_profile_apply(cfg: Any, lib_dir: Path, roots: dict[str, Path], body: dict[str, Any]) -> dict[str, Any]:
    """Handle mutating `POST /api/profile/apply` enforcing expected_before_sha256 and strip confirmation."""
    if "expected_before_sha256" not in body:
        raise AgcBlockedError("EXPECTED_HASH_REQUIRED", code=2, detail="Field 'expected_before_sha256' is required (use null if absent).")
    exp_sha = body["expected_before_sha256"]
    if exp_sha is not None and not isinstance(exp_sha, str):
        raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail="Field 'expected_before_sha256' must be a string or null.")
    target = _confined_profile_out(lib_dir, body) or cfg.profile_path
    return apply_profile_update(
        lib_dir, body.get("profile"), roots=roots, current_profile_path=target,
        expected_before_sha256=exp_sha, confirm=True,
        confirm_strip_warnings=_opt_bool(body, "confirm_strip_warnings", False),
    )
