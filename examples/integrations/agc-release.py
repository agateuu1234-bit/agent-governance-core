#!/usr/bin/env python3
"""Atomic release snapshot, activation, and rollback helper for AGC.

Manages ``<AGC_HOME>/current`` symlink, ``<AGC_HOME>/INSTALL_MANIFEST.json``,
per-release manifest snapshots under ``<AGC_HOME>/manifests/<release>.json``,
and optional AGC Studio launchers without ever modifying
``<AGC_HOME>/library/`` or ``skills-lock.json``.
"""
from __future__ import annotations

import argparse
import contextlib
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time
from typing import Any, Iterator
import uuid


_VERSION_ATTR_RE = re.compile(r'__version__\s*=\s*["\']([^"\']+)["\']')
RELEASE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
STUDIO_BUNDLE_ID = "io.github.agateuu1234-bit.agc-studio"
_PRESERVED_INSTALL_KEYS = (
    "read_only_source_roots",
    "native_integrations",
    "central_library",
    "previous_releases",
    "installed_by",
    "install_mode",
)
_ROLLBACK_PRESERVED_KEYS = (
    "read_only_source_roots",
    "native_integrations",
    "central_library",
)


class ReleaseError(RuntimeError):
    """Fail-closed release management error."""

    def __init__(self, reason: str, detail: str, code: int = 1) -> None:
        super().__init__(detail)
        self.reason = reason
        self.detail = detail
        self.code = code


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _is_within(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def _validate_release_id(release: str) -> str:
    if not isinstance(release, str) or not RELEASE_ID_RE.match(release):
        raise ReleaseError(
            "INVALID_RELEASE_ID",
            f"Release identifier {release!r} must match {RELEASE_ID_RE.pattern}.",
        )
    return release


def _ensure_not_symlink(path: Path, reason: str = "PROTECTED_PATH_VIOLATION") -> None:
    if path.is_symlink():
        raise ReleaseError(reason, f"Refusing symlinked management path: {path}")


def _validate_confined_paths(
    agc_home: Path,
    release: str,
    bin_dir: Path | None = None,
    app_dir: Path | None = None,
) -> tuple[Path, Path]:
    _validate_release_id(release)
    releases_root = agc_home / "releases"
    manifests_root = agc_home / "manifests"
    library_root = agc_home / "library"
    _ensure_not_symlink(releases_root)
    _ensure_not_symlink(manifests_root)
    _ensure_not_symlink(library_root)

    release_dir = releases_root / release
    snap_path = manifests_root / f"{release}.json"
    _ensure_not_symlink(release_dir, "INVALID_RELEASE_ID")
    _ensure_not_symlink(snap_path, "PROTECTED_PATH_VIOLATION")

    releases_resolved = releases_root.resolve()
    manifests_resolved = manifests_root.resolve()
    library_resolved = library_root.resolve()
    if release_dir.resolve().parent != releases_resolved:
        raise ReleaseError("INVALID_RELEASE_ID", f"Release directory escaped {releases_root}: {release_dir}")
    if snap_path.resolve().parent != manifests_resolved:
        raise ReleaseError("PROTECTED_PATH_VIOLATION", f"Snapshot path escaped {manifests_root}: {snap_path}")

    protected_roots = (library_resolved, manifests_resolved, releases_resolved)
    launcher_candidates: list[Path] = [agc_home / "AGC Studio.command"]
    if bin_dir is not None:
        launcher_candidates.extend([bin_dir, bin_dir / "agc", bin_dir / "agc-studio"])
    if app_dir is not None:
        launcher_candidates.extend([app_dir, app_dir / "AGC Studio.app"])

    for cand in launcher_candidates:
        resolved_cand = Path(os.path.realpath(cand))
        for protected in protected_roots:
            if _is_within(resolved_cand, protected):
                raise ReleaseError(
                    "PROTECTED_PATH_VIOLATION",
                    f"Refusing launcher/dir path inside protected directory {protected}: {cand}",
                )
        if cand.is_symlink():
            raw_target = Path(os.readlink(cand))
            joined = (cand.parent / raw_target) if not raw_target.is_absolute() else raw_target
            resolved_target = Path(os.path.realpath(joined))
            for protected in protected_roots:
                if _is_within(resolved_target, protected):
                    raise ReleaseError(
                        "PROTECTED_PATH_VIOLATION",
                        f"Refusing symlinked launcher targeting protected directory {protected}: {cand}",
                    )
    return release_dir, snap_path


@contextlib.contextmanager
def _acquire_release_lock(agc_home: Path, timeout_sec: float = 0.2) -> Iterator[None]:
    agc_home.mkdir(parents=True, exist_ok=True)
    lock_path = agc_home / ".agc-release.lock"
    _ensure_not_symlink(lock_path)
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
    locked = False
    try:
        deadline = time.monotonic() + timeout_sec
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except BlockingIOError as exc:
                if time.monotonic() >= deadline:
                    raise ReleaseError(
                        "RELEASE_LOCK_BUSY",
                        f"Another release operation holds {lock_path}.",
                    ) from exc
                time.sleep(0.02)
        yield
    finally:
        if locked:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        os.close(fd)


def _atomic_write_bytes(path: Path, data: bytes, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        tmp.write_bytes(data)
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


def _atomic_write_text(path: Path, content: str, mode: int | None = None) -> None:
    _atomic_write_bytes(path, content.encode("utf-8"), mode=mode)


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


def _verify_app_bundle_ownership(app_bundle: Path) -> None:
    if app_bundle.is_symlink() or app_bundle.is_file():
        raise ReleaseError(
            "UNRECOGNIZED_APP_BUNDLE",
            f"Refusing non-directory app bundle path: {app_bundle}",
        )
    if app_bundle.is_dir():
        plist = app_bundle / "Contents" / "Info.plist"
        if not plist.is_file():
            raise ReleaseError(
                "UNRECOGNIZED_APP_BUNDLE",
                f"Existing directory lacks Contents/Info.plist: {app_bundle}",
            )
        content = plist.read_text(encoding="utf-8", errors="replace")
        if STUDIO_BUNDLE_ID not in content:
            raise ReleaseError(
                "UNRECOGNIZED_APP_BUNDLE",
                f"Existing bundle does not carry {STUDIO_BUNDLE_ID}: {app_bundle}",
            )


def _remove_path(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def _snapshot_file_state(path: Path) -> tuple[str, bytes | str | None, int | None]:
    if path.is_symlink():
        return ("symlink", os.readlink(path), None)
    if path.is_file():
        return ("file", path.read_bytes(), os.stat(path).st_mode & 0o777)
    if path.exists():
        return ("other", None, None)
    return ("absent", None, None)


def _restore_file_state(path: Path, state: tuple[str, bytes | str | None, int | None]) -> None:
    kind, data, mode = state
    if kind == "absent":
        _remove_path(path)
    elif kind == "symlink" and isinstance(data, str):
        _atomic_symlink(Path(data), path)
    elif kind == "file" and isinstance(data, bytes):
        _atomic_write_bytes(path, data, mode=mode)


def _capture_tx_state(
    agc_home: Path,
    bin_dir: Path,
    app_dir: Path,
    snap_path: Path | None = None,
) -> dict[str, Any]:
    app_bundle = app_dir / "AGC Studio.app"
    plist_file = app_bundle / "Contents" / "Info.plist"
    launcher_file = app_bundle / "Contents" / "MacOS" / "agc-studio-launcher"
    app_state: dict[str, Any] = {"exists": app_bundle.exists() and not app_bundle.is_symlink()}
    if app_state["exists"]:
        app_state["plist"] = _snapshot_file_state(plist_file)
        app_state["launcher"] = _snapshot_file_state(launcher_file)
    return {
        "current": _snapshot_file_state(agc_home / "current"),
        "manifest": _snapshot_file_state(agc_home / "INSTALL_MANIFEST.json"),
        "snapshot": _snapshot_file_state(snap_path) if snap_path is not None else None,
        "agc": _snapshot_file_state(bin_dir / "agc"),
        "agc_studio": _snapshot_file_state(bin_dir / "agc-studio"),
        "command": _snapshot_file_state(agc_home / "AGC Studio.command"),
        "app": app_state,
        "snap_path": snap_path,
        "agc_home": agc_home,
        "bin_dir": bin_dir,
        "app_dir": app_dir,
    }


def _restore_tx_state(tx: dict[str, Any]) -> None:
    agc_home: Path = tx["agc_home"]
    bin_dir: Path = tx["bin_dir"]
    app_dir: Path = tx["app_dir"]
    for path, key in (
        (agc_home / "current", "current"),
        (agc_home / "INSTALL_MANIFEST.json", "manifest"),
        (bin_dir / "agc", "agc"),
        (bin_dir / "agc-studio", "agc_studio"),
        (agc_home / "AGC Studio.command", "command"),
    ):
        try:
            _restore_file_state(path, tx[key])
        except OSError:
            pass
    if tx.get("snap_path") is not None and tx.get("snapshot") is not None:
        try:
            _restore_file_state(tx["snap_path"], tx["snapshot"])
        except OSError:
            pass
    app_bundle = app_dir / "AGC Studio.app"
    app_state = tx["app"]
    try:
        if not app_state["exists"]:
            if app_bundle.is_dir() and not app_bundle.is_symlink():
                plist = app_bundle / "Contents" / "Info.plist"
                if plist.is_file() and STUDIO_BUNDLE_ID in plist.read_text(encoding="utf-8", errors="replace"):
                    shutil.rmtree(app_bundle)
        else:
            _restore_file_state(app_bundle / "Contents" / "Info.plist", app_state["plist"])
            _restore_file_state(
                app_bundle / "Contents" / "MacOS" / "agc-studio-launcher",
                app_state["launcher"],
            )
    except OSError:
        pass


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
    _verify_app_bundle_ownership(app_bundle)

    if not _release_supports_studio(release_dir):
        _remove_path(cli_studio)
        _remove_path(command_file)
        if app_bundle.is_dir():
            shutil.rmtree(app_bundle)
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
        f"  <string>{STUDIO_BUNDLE_ID}</string>\n"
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
) -> dict[str, Any]:
    manifest_path = agc_home / "INSTALL_MANIFEST.json"
    if not manifest_path.is_file():
        raise ReleaseError("RELEASE_VERIFY_FAILED", f"Missing persisted manifest at {manifest_path}")
    manifest = _read_json_dict(manifest_path)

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
    installed_ver = manifest.get("installed_version")
    if not isinstance(installed_ver, str) or not installed_ver.strip():
        raise ReleaseError(
            "RELEASE_VERIFY_FAILED",
            "INSTALL_MANIFEST.json missing installed_version.",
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
        "installed_version": installed_ver,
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
    version: str | None = None,
    commit: str | None = None,
) -> dict[str, Any]:
    """Save a release manifest snapshot to ``<AGC_HOME>/manifests/<release>.json``."""
    with _acquire_release_lock(agc_home):
        release_dir, snap_path = _validate_confined_paths(agc_home, release)
        if not release_dir.is_dir():
            raise ReleaseError("RELEASE_NOT_FOUND", f"Release directory does not exist: {release_dir}")
        live_manifest = agc_home / "INSTALL_MANIFEST.json"
        src = manifest_src if manifest_src is not None else live_manifest
        if not src.is_file():
            raise ReleaseError("MISSING_MANIFEST", f"Source manifest not found: {src}")
        data = dict(_read_json_dict(src))

        resolved_dir = release_dir.resolve()
        explicit_seed = bool(version and commit)
        src_is_live = src.resolve() == live_manifest.resolve()
        sym = data.get("stable_release_symlink")
        sym_target = sym.get("target") if isinstance(sym, dict) else None
        target_matches_release = False
        if sym_target:
            try:
                target_matches_release = Path(str(sym_target)).resolve() == resolved_dir
            except OSError:
                target_matches_release = False

        if src_is_live and not target_matches_release and not explicit_seed:
            raise ReleaseError(
                "RELEASE_IDENTITY_MISMATCH",
                f"Live manifest points to {sym_target!r}, not {resolved_dir}; pass --version and --commit to seed a non-active snapshot.",
            )

        if explicit_seed and not target_matches_release:
            data.pop("agent_verification_records", None)
        data["stable_release_symlink"] = {
            "link": str(agc_home / "current"),
            "target": str(resolved_dir),
        }
        ver_fallback = str(version or data.get("installed_version") or release)
        data["installed_version"] = version or _read_release_version(release_dir, ver_fallback)
        if commit:
            data["pinned_merge_commit"] = commit
            data["pinned_commit"] = commit
        data["snapshot_recorded_utc"] = _now_iso()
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
    with _acquire_release_lock(agc_home):
        release_dir, snap_path = _validate_confined_paths(agc_home, release, bin_dir=bin_dir, app_dir=app_dir)
        if not (release_dir / "agc_core").is_dir():
            raise ReleaseError("RELEASE_NOT_FOUND", f"Valid AGC release missing under {release_dir}")

        manifest_path = agc_home / "INSTALL_MANIFEST.json"
        base = _read_json_dict(manifest_path) if manifest_path.is_file() else {}
        cur_link = agc_home / "current"
        prev_target = str(cur_link.resolve()) if cur_link.exists() else None
        prev_version = base.get("installed_version")
        prev_commit = base.get("pinned_merge_commit") or base.get("pinned_commit")

        resolved_dir = release_dir.resolve()
        target_snap = _read_json_dict(snap_path) if snap_path.is_file() else {}
        same_release = prev_target is not None and prev_target == str(resolved_dir)
        target_commit = (
            commit
            or target_snap.get("pinned_merge_commit")
            or target_snap.get("pinned_commit")
            or (prev_commit if same_release else None)
        )
        if not isinstance(target_commit, str) or not target_commit.strip():
            raise ReleaseError(
                "RELEASE_COMMIT_REQUIRED",
                f"Target release {release} requires explicit --commit <sha> when activating a different release.",
            )
        target_commit = target_commit.strip()

        resolved_ver = version or _read_release_version(release_dir, release)
        updated: dict[str, Any] = {}
        for key in _PRESERVED_INSTALL_KEYS:
            if key in base:
                updated[key] = base[key]
        updated["installed_version"] = resolved_ver
        updated["pinned_merge_commit"] = target_commit
        updated["pinned_commit"] = target_commit
        updated["stable_release_symlink"] = {
            "link": str(cur_link),
            "target": str(resolved_dir),
        }
        updated["managed_central_skills"] = _read_managed_skills_readonly(
            agc_home / "library", base.get("managed_central_skills")
        )
        updated["previous_releases"] = _record_previous_release(
            base.get("previous_releases"), prev_target, prev_version, prev_commit, resolved_dir
        )
        updated["activated_utc"] = _now_iso()

        tx = _capture_tx_state(agc_home, bin_dir, app_dir, snap_path=snap_path)
        try:
            launchers = _sync_launchers(resolved_dir, agc_home, bin_dir, app_dir)
            updated["studio_launchers"] = launchers
            _atomic_symlink(resolved_dir, cur_link)
            _atomic_write_json(snap_path, updated)
            _atomic_write_json(manifest_path, updated)
            verified = _verify_release_state(agc_home, resolved_dir, bin_dir)
        except Exception:
            _restore_tx_state(tx)
            raise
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
    with _acquire_release_lock(agc_home):
        release_dir, snap_cand = _validate_confined_paths(agc_home, target_release, bin_dir=bin_dir, app_dir=app_dir)
        if not (release_dir / "agc_core").is_dir():
            raise ReleaseError("RELEASE_NOT_FOUND", f"Rollback target release missing: {release_dir}")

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

        restored = dict(snap)
        for preserve_key in _ROLLBACK_PRESERVED_KEYS:
            if preserve_key in live_base:
                restored[preserve_key] = live_base[preserve_key]
        snap_commit = snap.get("pinned_merge_commit") or snap.get("pinned_commit")
        if snap_commit:
            restored["pinned_merge_commit"] = snap_commit
            restored["pinned_commit"] = snap_commit
        else:
            restored.pop("pinned_merge_commit", None)
            restored.pop("pinned_commit", None)
        if not restored.get("installed_version"):
            restored["installed_version"] = _read_release_version(release_dir, target_release)
        restored["stable_release_symlink"] = {
            "link": str(agc_home / "current"),
            "target": str(resolved_dir),
        }
        restored["managed_central_skills"] = _read_managed_skills_readonly(
            agc_home / "library", restored.get("managed_central_skills")
        )
        restored["rolled_back_utc"] = _now_iso()

        tx = _capture_tx_state(agc_home, bin_dir, app_dir)
        try:
            launchers = _sync_launchers(resolved_dir, agc_home, bin_dir, app_dir)
            restored["studio_launchers"] = launchers
            _atomic_symlink(resolved_dir, agc_home / "current")
            _atomic_write_json(manifest_path, restored)
            verified = _verify_release_state(agc_home, resolved_dir, bin_dir)
        except Exception:
            _restore_tx_state(tx)
            raise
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
    p_snap.add_argument("--version")
    p_snap.add_argument("--commit")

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
            out = snapshot_release(
                agc_home,
                args.release,
                args.manifest.expanduser() if args.manifest else None,
                args.version,
                args.commit,
            )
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
