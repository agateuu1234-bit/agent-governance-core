#!/usr/bin/env python3
"""Atomic release snapshot, activation, and rollback helper for AGC.

Manages ``<AGC_HOME>/current`` symlink, ``<AGC_HOME>/INSTALL_MANIFEST.json``,
per-release manifest snapshots under ``<AGC_HOME>/manifests/<release>.json``,
and optional AGC Studio launchers without ever modifying
``<AGC_HOME>/library/`` or ``skills-lock.json``.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import sys
from typing import Any
import uuid


_VERSION_ATTR_RE = re.compile(r'__version__\s*=\s*["\']([^"\']+)["\']')


class ReleaseError(RuntimeError):
    """Fail-closed release management error."""

    def __init__(self, reason: str, detail: str, code: int = 1) -> None:
        super().__init__(detail)
        self.reason = reason
        self.detail = detail
        self.code = code


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _atomic_write_text(path: Path, content: str, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        tmp.write_text(content, encoding="utf-8")
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, path)
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    _atomic_write_text(path, json.dumps(data, indent=2) + "\n")


def _atomic_symlink(target: Path, link_path: Path) -> None:
    link_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = link_path.parent / f".{link_path.name}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        os.symlink(str(target), tmp)
        os.replace(tmp, link_path)
    except Exception:
        try:
            if tmp.is_symlink() or tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


def _read_json_dict(path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ReleaseError("INVALID_MANIFEST_JSON", f"Failed reading {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ReleaseError("INVALID_MANIFEST_JSON", f"Manifest must be a JSON object: {path}")
    return raw


def _read_release_version(release_dir: Path, fallback: str) -> str:
    ver_file = release_dir / "agc_core" / "version.py"
    if ver_file.is_file():
        m = _VERSION_ATTR_RE.search(ver_file.read_text(encoding="utf-8", errors="replace"))
        if m:
            return m.group(1).strip()
    return fallback


def _read_managed_skills_readonly(lib_dir: Path, fallback: list[str] | None = None) -> list[str]:
    lock_path = lib_dir / "skills-lock.json"
    if not lock_path.is_file():
        return list(fallback or [])
    try:
        raw = json.loads(lock_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return list(fallback or [])
    skills = raw.get("skills") if isinstance(raw, dict) else None
    if not isinstance(skills, dict):
        return list(fallback or [])
    return sorted(str(k) for k in skills.keys())


def _release_supports_studio(release_dir: Path) -> bool:
    return (release_dir / "agc_studio" / "__main__.py").is_file()


def _remove_path(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def _sync_launchers(
    release_dir: Path,
    agc_home: Path,
    bin_dir: Path,
    app_dir: Path,
) -> dict[str, str]:
    """Sync CLI and optional AGC Studio launchers to match target release capability."""
    wrapper_src = release_dir / "examples" / "integrations" / "agc-wrapper.py"
    if wrapper_src.is_file():
        _atomic_write_text(bin_dir / "agc", wrapper_src.read_text(encoding="utf-8"), mode=0o755)

    cli_studio = bin_dir / "agc-studio"
    command_file = agc_home / "AGC Studio.command"
    app_bundle = app_dir / "AGC Studio.app"

    if not _release_supports_studio(release_dir):
        for p in (cli_studio, command_file, app_bundle):
            _remove_path(p)
        return {}

    default_home = Path.home() / ".local" / "share" / "agc"
    home_expr = '"${AGC_HOME:-$HOME/.local/share/agc}"' if agc_home == default_home else f'"{agc_home.resolve()}"'
    studio_cli_script = (
        "#!/bin/zsh\n"
        "set -euo pipefail\n"
        f"AGC_ROOT={home_expr}\n"
        'if [[ "$*" == *"--library"* || "$*" == *"--version"* || "$*" == *"--help"* || "$*" == *"-h"* ]]; then\n'
        '  exec env PYTHONPATH="$AGC_ROOT/current" python3 -P -m agc_studio "$@"\n'
        "fi\n"
        'exec env PYTHONPATH="$AGC_ROOT/current" python3 -P -m agc_studio '
        '--library "$AGC_ROOT/library" --manifest "$AGC_ROOT/INSTALL_MANIFEST.json" "$@"\n'
    )
    _atomic_write_text(cli_studio, studio_cli_script, mode=0o755)

    default_bin = Path.home() / ".local" / "bin"
    studio_cmd_ref = '"$HOME/.local/bin/agc-studio"' if bin_dir == default_bin else f'"{(bin_dir / "agc-studio").resolve()}"'
    command_script = (
        "#!/bin/zsh\n"
        "set -euo pipefail\n"
        f"exec {studio_cmd_ref} --window \"$@\"\n"
    )
    _atomic_write_text(command_file, command_script, mode=0o755)

    plist_body = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        '<plist version="1.0">\n'
        "<dict>\n"
        "  <key>CFBundleExecutable</key>\n"
        "  <string>agc-studio-launcher</string>\n"
        "  <key>CFBundleIdentifier</key>\n"
        "  <string>io.github.agateuu1234-bit.agc-studio</string>\n"
        "  <key>CFBundleName</key>\n"
        "  <string>AGC Studio</string>\n"
        "  <key>CFBundlePackageType</key>\n"
        "  <string>APPL</string>\n"
        "</dict>\n"
        "</plist>\n"
    )
    launcher_script = (
        "#!/bin/zsh\n"
        "set -euo pipefail\n"
        f"exec {studio_cmd_ref} --window\n"
    )
    _atomic_write_text(app_bundle / "Contents" / "Info.plist", plist_body)
    _atomic_write_text(
        app_bundle / "Contents" / "MacOS" / "agc-studio-launcher",
        launcher_script,
        mode=0o755,
    )
    return {
        "cli": str(cli_studio),
        "command_file": str(command_file),
        "macos_app": str(app_bundle),
    }


def _verify_release_state(
    agc_home: Path,
    release_dir: Path,
    bin_dir: Path,
    manifest: dict[str, Any],
) -> dict[str, Any]:
    cur_link = agc_home / "current"
    if not cur_link.is_symlink() and not cur_link.exists():
        raise ReleaseError("RELEASE_VERIFY_FAILED", f"Missing current symlink at {cur_link}")
    cur_resolved = cur_link.resolve()
    rel_resolved = release_dir.resolve()
    if cur_resolved != rel_resolved:
        raise ReleaseError(
            "RELEASE_VERIFY_FAILED",
            f"current resolves to {cur_resolved}, expected {rel_resolved}",
        )
    sym = manifest.get("stable_release_symlink")
    target_str = sym.get("target") if isinstance(sym, dict) else None
    if not target_str or Path(str(target_str)).resolve() != rel_resolved:
        raise ReleaseError(
            "RELEASE_VERIFY_FAILED",
            "INSTALL_MANIFEST.json stable_release_symlink.target does not match current.",
        )
    has_studio = _release_supports_studio(rel_resolved)
    studio_bin_exists = (bin_dir / "agc-studio").exists()
    if has_studio != studio_bin_exists:
        raise ReleaseError(
            "RELEASE_VERIFY_FAILED",
            f"agc-studio presence ({studio_bin_exists}) inconsistent with release GUI capability ({has_studio}).",
        )
    return {
        "current_target": str(cur_resolved),
        "release": rel_resolved.name,
        "installed_version": manifest.get("installed_version"),
        "studio_enabled": has_studio,
    }


def _record_previous_release(
    prev_list: Any,
    prev_target: str | None,
    prev_version: Any,
    prev_commit: Any,
    new_release_dir: Path,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = [dict(x) for x in prev_list if isinstance(x, dict)] if isinstance(prev_list, list) else []
    if not prev_target:
        return items
    try:
        if Path(prev_target).resolve() == new_release_dir.resolve():
            return items
    except OSError:
        return items
    entry = {
        "version": str(prev_version or Path(prev_target).name),
        "commit": str(prev_commit) if prev_commit else None,
        "path": prev_target,
    }
    filtered = [x for x in items if x.get("path") != prev_target]
    return [entry] + filtered


def snapshot_release(
    agc_home: Path,
    release: str,
    manifest_src: Path | None = None,
) -> dict[str, Any]:
    """Save a release manifest snapshot to ``<AGC_HOME>/manifests/<release>.json``."""
    release_dir = agc_home / "releases" / release
    if not release_dir.is_dir():
        raise ReleaseError("RELEASE_NOT_FOUND", f"Release directory does not exist: {release_dir}")
    src = manifest_src if manifest_src is not None else (agc_home / "INSTALL_MANIFEST.json")
    if not src.is_file():
        raise ReleaseError("MISSING_MANIFEST", f"Source manifest not found: {src}")
    data = _read_json_dict(src)
    data = dict(data)
    data["stable_release_symlink"] = {
        "link": str(agc_home / "current"),
        "target": str(release_dir.resolve()),
    }
    data["installed_version"] = _read_release_version(release_dir, str(data.get("installed_version") or release))
    data["snapshot_recorded_utc"] = _now_iso()
    snap_path = agc_home / "manifests" / f"{release}.json"
    _atomic_write_json(snap_path, data)
    return {"status": "SNAPSHOTTED", "release": release, "snapshot_path": str(snap_path)}


def activate_release(
    agc_home: Path,
    bin_dir: Path,
    app_dir: Path,
    release: str,
    version: str | None = None,
    commit: str | None = None,
) -> dict[str, Any]:
    """Activate ``<AGC_HOME>/releases/<release>`` atomically and save its snapshot."""
    release_dir = agc_home / "releases" / release
    if not (release_dir / "agc_core").is_dir():
        raise ReleaseError("RELEASE_NOT_FOUND", f"Valid AGC release missing under {release_dir}")

    manifest_path = agc_home / "INSTALL_MANIFEST.json"
    base = _read_json_dict(manifest_path) if manifest_path.is_file() else {}
    cur_link = agc_home / "current"
    prev_target = str(cur_link.resolve()) if cur_link.exists() else None
    prev_version = base.get("installed_version")
    prev_commit = base.get("pinned_merge_commit") or base.get("pinned_commit")

    resolved_ver = version or _read_release_version(release_dir, str(prev_version or release))
    resolved_dir = release_dir.resolve()
    launchers = _sync_launchers(resolved_dir, agc_home, bin_dir, app_dir)
    _atomic_symlink(resolved_dir, cur_link)

    updated = dict(base)
    updated["installed_version"] = resolved_ver
    if commit:
        updated["pinned_merge_commit"] = commit
        updated["pinned_commit"] = commit
    updated["stable_release_symlink"] = {
        "link": str(cur_link),
        "target": str(resolved_dir),
    }
    updated["studio_launchers"] = launchers
    updated["managed_central_skills"] = _read_managed_skills_readonly(
        agc_home / "library", updated.get("managed_central_skills")
    )
    updated["previous_releases"] = _record_previous_release(
        base.get("previous_releases"), prev_target, prev_version, prev_commit, resolved_dir
    )
    updated["activated_utc"] = _now_iso()

    snap_path = agc_home / "manifests" / f"{release}.json"
    _atomic_write_json(snap_path, updated)
    _atomic_write_json(manifest_path, updated)
    verified = _verify_release_state(agc_home, resolved_dir, bin_dir, updated)
    return {
        "status": "ACTIVATED",
        "snapshot_path": str(snap_path),
        "manifest_path": str(manifest_path),
        **verified,
    }


def rollback_release(
    agc_home: Path,
    bin_dir: Path,
    app_dir: Path,
    target_release: str,
) -> dict[str, Any]:
    """Roll back atomically to ``target_release`` using its manifest snapshot."""
    release_dir = agc_home / "releases" / target_release
    if not (release_dir / "agc_core").is_dir():
        raise ReleaseError("RELEASE_NOT_FOUND", f"Rollback target release missing: {release_dir}")

    snap_cand = agc_home / "manifests" / f"{target_release}.json"
    rel_manifest_cand = release_dir / "INSTALL_MANIFEST.json"
    if snap_cand.is_file():
        snap = _read_json_dict(snap_cand)
        snap_source = str(snap_cand)
    elif rel_manifest_cand.is_file():
        snap = _read_json_dict(rel_manifest_cand)
        snap_source = str(rel_manifest_cand)
    else:
        raise ReleaseError(
            "MISSING_MANIFEST_SNAPSHOT",
            f"No manifest snapshot found at {snap_cand} or {rel_manifest_cand}.",
        )

    manifest_path = agc_home / "INSTALL_MANIFEST.json"
    live_base = _read_json_dict(manifest_path) if manifest_path.is_file() else {}
    resolved_dir = release_dir.resolve()
    launchers = _sync_launchers(resolved_dir, agc_home, bin_dir, app_dir)
    _atomic_symlink(resolved_dir, agc_home / "current")

    restored = dict(live_base)
    restored.update(snap)
    for preserve_key in ("read_only_source_roots", "native_integrations", "central_library"):
        if preserve_key in live_base:
            restored[preserve_key] = live_base[preserve_key]
    restored["stable_release_symlink"] = {
        "link": str(agc_home / "current"),
        "target": str(resolved_dir),
    }
    restored["studio_launchers"] = launchers
    restored["managed_central_skills"] = _read_managed_skills_readonly(
        agc_home / "library", restored.get("managed_central_skills")
    )
    restored["rolled_back_utc"] = _now_iso()

    _atomic_write_json(manifest_path, restored)
    verified = _verify_release_state(agc_home, resolved_dir, bin_dir, restored)
    return {
        "status": "ROLLED_BACK",
        "snapshot_source": snap_source,
        "manifest_path": str(manifest_path),
        **verified,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agc-release", description="AGC atomic release & rollback manager.")
    parser.add_argument("--agc-home", type=Path, default=Path.home() / ".local" / "share" / "agc")
    parser.add_argument("--bin-dir", type=Path, default=Path.home() / ".local" / "bin")
    parser.add_argument("--app-dir", type=Path, default=Path.home() / "Applications")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_snap = sub.add_parser("snapshot", help="Record per-release manifest snapshot.")
    p_snap.add_argument("--release", required=True)
    p_snap.add_argument("--manifest", type=Path)

    p_act = sub.add_parser("activate", help="Atomically activate release and launchers.")
    p_act.add_argument("--release", required=True)
    p_act.add_argument("--version")
    p_act.add_argument("--commit")

    p_rb = sub.add_parser("rollback", help="Atomically roll back to a snapshotted release.")
    p_rb.add_argument("--to", required=True)

    args = parser.parse_args(argv)
    agc_home = args.agc_home.expanduser()
    bin_dir = args.bin_dir.expanduser()
    app_dir = args.app_dir.expanduser()

    try:
        if args.cmd == "snapshot":
            out = snapshot_release(agc_home, args.release, args.manifest.expanduser() if args.manifest else None)
        elif args.cmd == "activate":
            out = activate_release(agc_home, bin_dir, app_dir, args.release, args.version, args.commit)
        else:
            out = rollback_release(agc_home, bin_dir, app_dir, args.to)
        print(json.dumps(out, indent=2))
        return 0
    except ReleaseError as exc:
        print(
            json.dumps(
                {
                    "status": "BLOCKED",
                    "reason": exc.reason,
                    "detail": exc.detail,
                    "is_authorization_or_pass": False,
                },
                indent=2,
            ),
            file=sys.stderr,
        )
        return exc.code


if __name__ == "__main__":
    raise SystemExit(main())
