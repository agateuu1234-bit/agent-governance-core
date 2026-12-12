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
import plistlib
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


def _check_not_protected_target(path: Path, protected_roots: tuple[Path, ...]) -> None:
    resolved = Path(os.path.realpath(path))
    for protected in protected_roots:
        if _is_within(resolved, protected):
            raise ReleaseError(
                "PROTECTED_PATH_VIOLATION",
                f"Refusing path resolving inside protected directory {protected}: {path}",
            )
    if path.is_symlink():
        raw_target = Path(os.readlink(path))
        joined = (path.parent / raw_target) if not raw_target.is_absolute() else raw_target
        resolved_target = Path(os.path.realpath(joined))
        for protected in protected_roots:
            if _is_within(resolved_target, protected):
                raise ReleaseError(
                    "PROTECTED_PATH_VIOLATION",
                    f"Refusing symlink targeting protected directory {protected}: {path}",
                )


def _validate_launcher_file_path(path: Path, protected_roots: tuple[Path, ...]) -> None:
    _ensure_not_symlink(path)
    _check_not_protected_target(path, protected_roots)
    if path.exists() and not path.is_file():
        raise ReleaseError(
            "PROTECTED_PATH_VIOLATION",
            f"Expected regular file (or absent) at launcher path, found non-file: {path}",
        )


def _validate_app_bundle_paths(app_bundle: Path, protected_roots: tuple[Path, ...]) -> None:
    """Validate AGC Studio.app bundle structure, symlinks, and exact CFBundleIdentifier."""
    contents = app_bundle / "Contents"
    macos = contents / "MacOS"
    plist = contents / "Info.plist"
    launcher = macos / "agc-studio-launcher"
    for comp in (app_bundle, contents, macos, plist, launcher):
        _ensure_not_symlink(comp, "UNRECOGNIZED_APP_BUNDLE")
        _check_not_protected_target(comp, protected_roots)

    if app_bundle.exists():
        if not app_bundle.is_dir():
            raise ReleaseError("UNRECOGNIZED_APP_BUNDLE", f"App bundle path is not a directory: {app_bundle}")
        if contents.exists() and not contents.is_dir():
            raise ReleaseError("UNRECOGNIZED_APP_BUNDLE", f"Bundle Contents is not a directory: {contents}")
        if macos.exists() and not macos.is_dir():
            raise ReleaseError("UNRECOGNIZED_APP_BUNDLE", f"Bundle MacOS is not a directory: {macos}")
        if launcher.exists() and not launcher.is_file():
            raise ReleaseError("UNRECOGNIZED_APP_BUNDLE", f"Bundle launcher is not a file: {launcher}")
        if not plist.is_file():
            raise ReleaseError("UNRECOGNIZED_APP_BUNDLE", f"Existing bundle lacks Contents/Info.plist: {app_bundle}")
        try:
            parsed = plistlib.loads(plist.read_bytes())
        except Exception as exc:
            raise ReleaseError("UNRECOGNIZED_APP_BUNDLE", f"Failed parsing {plist}: {exc}") from exc
        if not isinstance(parsed, dict) or parsed.get("CFBundleIdentifier") != STUDIO_BUNDLE_ID:
            raise ReleaseError(
                "UNRECOGNIZED_APP_BUNDLE",
                f"Existing bundle CFBundleIdentifier does not equal {STUDIO_BUNDLE_ID!r}: {app_bundle}",
            )


def _validate_confined_paths(
    agc_home: Path,
    release: str,
    bin_dir: Path | None = None,
    app_dir: Path | None = None,
) -> tuple[Path, Path]:
    _validate_release_id(release)
    _ensure_not_symlink(agc_home)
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
    _validate_launcher_file_path(agc_home / "AGC Studio.command", protected_roots)
    if bin_dir is not None:
        _ensure_not_symlink(bin_dir)
        _check_not_protected_target(bin_dir, protected_roots)
        _validate_launcher_file_path(bin_dir / "agc", protected_roots)
        _validate_launcher_file_path(bin_dir / "agc-studio", protected_roots)
    if app_dir is not None:
        _ensure_not_symlink(app_dir)
        _check_not_protected_target(app_dir, protected_roots)
        _validate_app_bundle_paths(app_dir / "AGC Studio.app", protected_roots)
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


def _unlink_regular_file(path: Path) -> None:
    if path.is_file() and not path.is_symlink():
        path.unlink()
    elif path.is_symlink() or path.exists():
        raise ReleaseError("PROTECTED_PATH_VIOLATION", f"Refusing removal of non-regular path: {path}")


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
        if path.is_symlink() or path.is_file():
            path.unlink()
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
    tx_dir = agc_home / f".release-tx-{uuid.uuid4().hex[:8]}"
    tx_dir.mkdir(parents=True, exist_ok=True)
    app_bundle = app_dir / "AGC Studio.app"
    backup_bundle = tx_dir / "AGC Studio.app"
    had_bundle = app_bundle.is_dir() and not app_bundle.is_symlink()
    if had_bundle:
        shutil.copytree(app_bundle, backup_bundle, symlinks=True)
    return {
        "tx_dir": tx_dir,
        "backup_bundle": backup_bundle if had_bundle else None,
        "current": _snapshot_file_state(agc_home / "current"),
        "manifest": _snapshot_file_state(agc_home / "INSTALL_MANIFEST.json"),
        "snapshot": _snapshot_file_state(snap_path) if snap_path is not None else None,
        "agc": _snapshot_file_state(bin_dir / "agc"),
        "agc_studio": _snapshot_file_state(bin_dir / "agc-studio"),
        "command": _snapshot_file_state(agc_home / "AGC Studio.command"),
        "snap_path": snap_path,
        "agc_home": agc_home,
        "bin_dir": bin_dir,
        "app_bundle": app_bundle,
    }


def _cleanup_tx_state(tx: dict[str, Any]) -> None:
    tx_dir: Path = tx["tx_dir"]
    if tx_dir.exists():
        shutil.rmtree(tx_dir, ignore_errors=True)


def _restore_tx_state(tx: dict[str, Any]) -> list[str]:
    agc_home: Path = tx["agc_home"]
    bin_dir: Path = tx["bin_dir"]
    app_bundle: Path = tx["app_bundle"]
    errors: list[str] = []
    for path, key in (
        (agc_home / "current", "current"),
        (agc_home / "INSTALL_MANIFEST.json", "manifest"),
        (bin_dir / "agc", "agc"),
        (bin_dir / "agc-studio", "agc_studio"),
        (agc_home / "AGC Studio.command", "command"),
    ):
        try:
            _restore_file_state(path, tx[key])
        except OSError as exc:
            errors.append(f"{path}: {exc}")
    if tx.get("snap_path") is not None and tx.get("snapshot") is not None:
        try:
            _restore_file_state(tx["snap_path"], tx["snapshot"])
        except OSError as exc:
            errors.append(f"{tx['snap_path']}: {exc}")
    backup_bundle: Path | None = tx.get("backup_bundle")
    try:
        if backup_bundle is None:
            if app_bundle.is_dir() and not app_bundle.is_symlink():
                plist = app_bundle / "Contents" / "Info.plist"
                if plist.is_file():
                    try:
                        parsed = plistlib.loads(plist.read_bytes())
                    except Exception:
                        parsed = None
                    if isinstance(parsed, dict) and parsed.get("CFBundleIdentifier") == STUDIO_BUNDLE_ID:
                        shutil.rmtree(app_bundle)
        else:
            if app_bundle.is_dir() and not app_bundle.is_symlink():
                shutil.rmtree(app_bundle)
            shutil.copytree(backup_bundle, app_bundle, symlinks=True)
    except OSError as exc:
        errors.append(f"{app_bundle}: {exc}")
    return errors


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
        _unlink_regular_file(cli_studio)
        _unlink_regular_file(command_file)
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
    app_dir: Path,
    expected_version: str,
    expected_commit: str,
) -> dict[str, Any]:
    manifest_path = agc_home / "INSTALL_MANIFEST.json"
    if not manifest_path.is_file():
        raise ReleaseError("RELEASE_VERIFY_FAILED", f"Missing persisted manifest at {manifest_path}")
    manifest = _read_json_dict(manifest_path)

    cur_link = agc_home / "current"
    if not cur_link.is_symlink() or not cur_link.exists():
        raise ReleaseError("RELEASE_VERIFY_FAILED", f"Missing or non-symlink current at {cur_link}")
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
    if installed_ver != expected_version:
        raise ReleaseError(
            "RELEASE_VERIFY_FAILED",
            f"INSTALL_MANIFEST.json installed_version {installed_ver!r} != {expected_version!r}.",
        )
    ver_py = _read_release_version(rel_resolved, "")
    if ver_py and ver_py != installed_ver:
        raise ReleaseError(
            "RELEASE_VERIFY_FAILED",
            f"Persisted installed_version {installed_ver!r} != release version.py {ver_py!r}.",
        )
    if (
        manifest.get("pinned_merge_commit") != expected_commit
        or manifest.get("pinned_commit") != expected_commit
    ):
        raise ReleaseError(
            "RELEASE_VERIFY_FAILED",
            "INSTALL_MANIFEST.json pinned commits do not match expected target commit.",
        )
    if (rel_resolved / "examples" / "integrations" / "agc-wrapper.py").is_file() and not (bin_dir / "agc").is_file():
        raise ReleaseError("RELEASE_VERIFY_FAILED", f"Missing CLI wrapper at {bin_dir / 'agc'}")

    has_studio = _release_supports_studio(rel_resolved)
    studio_bin = bin_dir / "agc-studio"
    command_file = agc_home / "AGC Studio.command"
    app_bundle = app_dir / "AGC Studio.app"
    if has_studio:
        if not (
            studio_bin.is_file()
            and command_file.is_file()
            and (app_bundle / "Contents" / "Info.plist").is_file()
            and (app_bundle / "Contents" / "MacOS" / "agc-studio-launcher").is_file()
        ):
            raise ReleaseError("RELEASE_VERIFY_FAILED", "Incomplete AGC Studio launcher set after activation.")
    else:
        if studio_bin.exists() or command_file.exists() or app_bundle.exists():
            raise ReleaseError("RELEASE_VERIFY_FAILED", "Stale AGC Studio launcher survived pre-GUI rollback.")

    return {
        "current_target": str(cur_resolved),
        "release": rel_resolved.name,
        "installed_version": installed_ver,
        "pinned_commit": expected_commit,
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
    version = version.strip() if isinstance(version, str) and version.strip() else None
    commit = commit.strip() if isinstance(commit, str) and commit.strip() else None
    with _acquire_release_lock(agc_home):
        release_dir, snap_path = _validate_confined_paths(agc_home, release)
        if not release_dir.is_dir():
            raise ReleaseError("RELEASE_NOT_FOUND", f"Release directory does not exist: {release_dir}")
        src = manifest_src if manifest_src is not None else (agc_home / "INSTALL_MANIFEST.json")
        if not src.is_file():
            raise ReleaseError("MISSING_MANIFEST", f"Source manifest not found: {src}")
        data = dict(_read_json_dict(src))

        resolved_dir = release_dir.resolve()
        explicit_seed = bool(version and commit)
        ver_py = _read_release_version(resolved_dir, "")
        if ver_py and version and version != ver_py:
            raise ReleaseError(
                "RELEASE_IDENTITY_MISMATCH",
                f"Explicit --version {version!r} disagrees with release version.py {ver_py!r}.",
            )

        sym = data.get("stable_release_symlink")
        sym_target = sym.get("target") if isinstance(sym, dict) else None
        target_matches_release = False
        if sym_target:
            try:
                target_matches_release = Path(str(sym_target)).resolve() == resolved_dir
            except OSError:
                target_matches_release = False

        if not explicit_seed:
            if not target_matches_release:
                raise ReleaseError(
                    "RELEASE_IDENTITY_MISMATCH",
                    f"Source manifest targets {sym_target!r}, not {resolved_dir}; pass --version and --commit to seed a non-active snapshot.",
                )
            if ver_py and data.get("installed_version") and str(data.get("installed_version")) != ver_py:
                raise ReleaseError(
                    "RELEASE_IDENTITY_MISMATCH",
                    f"Source manifest installed_version {data.get('installed_version')!r} != release version.py {ver_py!r}.",
                )

        if explicit_seed and not target_matches_release:
            data.pop("agent_verification_records", None)

        snap_commit = (
            commit.strip()
            if isinstance(commit, str) and commit.strip()
            else (data.get("pinned_merge_commit") or data.get("pinned_commit"))
        )
        if not isinstance(snap_commit, str) or not snap_commit.strip():
            raise ReleaseError(
                "RELEASE_COMMIT_REQUIRED",
                f"Snapshot for {release} requires a valid pinned commit SHA (pass --commit <sha>).",
            )
        snap_commit = snap_commit.strip()
        if not explicit_seed:
            mc, pc = data.get("pinned_merge_commit"), data.get("pinned_commit")
            if mc and pc and str(mc).strip() != str(pc).strip():
                raise ReleaseError(
                    "RELEASE_IDENTITY_MISMATCH",
                    f"Source manifest has conflicting commits ({mc!r} vs {pc!r}).",
                )

        snap_version = version or ver_py or (str(data.get("installed_version") or "").strip())
        if not snap_version:
            raise ReleaseError("RELEASE_IDENTITY_MISMATCH", f"Snapshot for {release} requires an installed_version.")

        data["stable_release_symlink"] = {
            "link": str(agc_home / "current"),
            "target": str(resolved_dir),
        }
        data["installed_version"] = snap_version
        data["pinned_merge_commit"] = snap_commit
        data["pinned_commit"] = snap_commit
        if not _release_supports_studio(resolved_dir):
            data["studio_launchers"] = {}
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
    version = version.strip() if isinstance(version, str) and version.strip() else None
    commit = commit.strip() if isinstance(commit, str) and commit.strip() else None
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
        ver_py = _read_release_version(resolved_dir, "")
        if ver_py and version and version != ver_py:
            raise ReleaseError(
                "RELEASE_IDENTITY_MISMATCH",
                f"Explicit --version {version!r} disagrees with release version.py {ver_py!r}.",
            )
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

        resolved_ver = version or ver_py or str(target_snap.get("installed_version") or release)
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
            verified = _verify_release_state(agc_home, resolved_dir, bin_dir, app_dir, resolved_ver, target_commit)
        except Exception as exc:
            rec_errs = _restore_tx_state(tx)
            if rec_errs:
                raise ReleaseError(
                    "RELEASE_RECOVERY_INCOMPLETE",
                    f"Activation failed ({exc}) and recovery hit errors (backup kept at {tx['tx_dir']}): {rec_errs}",
                ) from exc
            _cleanup_tx_state(tx)
            raise
        _cleanup_tx_state(tx)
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

        resolved_dir = release_dir.resolve()
        sym = snap.get("stable_release_symlink")
        sym_target = sym.get("target") if isinstance(sym, dict) else None
        if not sym_target:
            raise ReleaseError(
                "RELEASE_IDENTITY_MISMATCH",
                f"Snapshot {snap_source} missing stable_release_symlink.target.",
            )
        try:
            if Path(str(sym_target)).resolve() != resolved_dir:
                raise ReleaseError(
                    "RELEASE_IDENTITY_MISMATCH",
                    f"Snapshot {snap_source} targets {sym_target!r}, expected {resolved_dir}.",
                )
        except OSError as exc:
            raise ReleaseError("RELEASE_IDENTITY_MISMATCH", f"Invalid snapshot target: {exc}") from exc

        snap_ver = snap.get("installed_version")
        if not isinstance(snap_ver, str) or not snap_ver.strip():
            raise ReleaseError("RELEASE_IDENTITY_MISMATCH", f"Snapshot {snap_source} missing installed_version.")
        snap_ver = snap_ver.strip()
        ver_py = _read_release_version(resolved_dir, "")
        if ver_py and snap_ver != ver_py:
            raise ReleaseError(
                "RELEASE_IDENTITY_MISMATCH",
                f"Snapshot version {snap_ver!r} != release version.py {ver_py!r}.",
            )

        mc, pc = snap.get("pinned_merge_commit"), snap.get("pinned_commit")
        if mc and pc and str(mc).strip() != str(pc).strip():
            raise ReleaseError(
                "RELEASE_IDENTITY_MISMATCH",
                f"Snapshot {snap_source} has conflicting commits ({mc!r} vs {pc!r}).",
            )
        snap_commit = (str(mc or pc)).strip() if (mc or pc) else ""
        if not snap_commit:
            raise ReleaseError("RELEASE_COMMIT_REQUIRED", f"Snapshot {snap_source} missing pinned commit SHA.")

        manifest_path = agc_home / "INSTALL_MANIFEST.json"
        live_base = _read_json_dict(manifest_path) if manifest_path.is_file() else {}

        restored = dict(snap)
        for preserve_key in _ROLLBACK_PRESERVED_KEYS:
            if preserve_key in live_base:
                restored[preserve_key] = live_base[preserve_key]
        restored["installed_version"] = snap_ver
        restored["pinned_merge_commit"] = snap_commit
        restored["pinned_commit"] = snap_commit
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
            verified = _verify_release_state(agc_home, resolved_dir, bin_dir, app_dir, snap_ver, snap_commit)
        except Exception as exc:
            rec_errs = _restore_tx_state(tx)
            if rec_errs:
                raise ReleaseError(
                    "RELEASE_RECOVERY_INCOMPLETE",
                    f"Rollback failed ({exc}) and recovery hit errors (backup kept at {tx['tx_dir']}): {rec_errs}",
                ) from exc
            _cleanup_tx_state(tx)
            raise
        _cleanup_tx_state(tx)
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
