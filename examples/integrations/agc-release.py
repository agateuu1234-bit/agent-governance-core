#!/usr/bin/env python3
"""Minimal maintenance-window release activation & rollback helper for AGC.

Manages locked release snapshots under ``<AGC_HOME>/releases/``, the
``<AGC_HOME>/current`` symlink, ``<AGC_HOME>/INSTALL_MANIFEST.json``, and
CLI/Studio launchers without touching ``<AGC_HOME>/library/``.

Single-path updates (JSON files, scripts, ``current`` symlink) use temp-file +
``os.replace`` atomicity per path; switching across ``current``, launchers, and
``INSTALL_MANIFEST.json`` assumes a quiet maintenance window rather than a
cross-file transaction journal.
"""
from __future__ import annotations

import argparse
import ast
import fcntl
import json
import os
from pathlib import Path
import plistlib
import re
import shlex
import shutil
import sys
import tempfile
from typing import Any
from uuid import uuid4

BUNDLE_ID = "io.github.agateuu1234.agc-studio"
KNOWN_BUNDLE_IDS = frozenset({
    "io.github.agateuu1234.agc-studio",
    "io.github.agateuu1234-bit.agc-studio",
})
MAX_PLIST_BYTES = 256 * 1024
_RELEASE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_HEX_COMMIT_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")
_HEX_SUFFIX_RE = re.compile(r"-([0-9a-f]{7,40})$")
_PROTECTED_ROOTS = (
    "/system",
    "/usr",
    "/bin",
    "/sbin",
    "/etc",
    "/library",
    "/applications",
    "/private/etc",
)


class ReleaseError(RuntimeError):
    """Fail-closed release management error."""

    def __init__(self, reason: str, detail: str, code: int = 1) -> None:
        super().__init__(detail)
        self.reason = reason
        self.detail = detail
        self.code = code


class _FileLock:
    """Exclusive non-blocking flock guard on an integer file descriptor."""

    def __init__(self, lock_path: Path, busy_reason: str) -> None:
        self.lock_path = lock_path
        self.busy_reason = busy_reason
        self._fd: int | None = None

    def __enter__(self) -> _FileLock:
        if self.lock_path.is_symlink() or self.lock_path.is_dir():
            raise ReleaseError("UNSAFE_PATH", f"Unsafe lock path: {self.lock_path}")
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(str(self.lock_path), flags, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            os.close(fd)
            raise ReleaseError(
                self.busy_reason,
                f"Another AGC release operation holds {self.lock_path}; stop concurrent work and retry.",
            ) from exc
        except OSError as exc:
            os.close(fd)
            raise ReleaseError("LOCK_ERROR", f"Failed to acquire lock {self.lock_path}: {exc}") from exc
        self._fd = fd
        return self

    def __exit__(self, *_: object) -> None:
        if self._fd is not None:
            try:
                fcntl.flock(self._fd, fcntl.LOCK_UN)
            finally:
                os.close(self._fd)
                self._fd = None


def _ensure_not_symlink(path: Path) -> None:
    if path.is_symlink():
        raise ReleaseError("UNSAFE_PATH", f"Path must not be a symlink: {path}")


def _ensure_regular_file_target(path: Path) -> None:
    _ensure_not_symlink(path)
    if path.exists() and not path.is_file():
        raise ReleaseError("UNSAFE_PATH", f"Expected regular file target (not directory): {path}")


def _ensure_dir_target(path: Path) -> None:
    _ensure_not_symlink(path)
    if path.exists() and not path.is_dir():
        raise ReleaseError("UNSAFE_PATH", f"Expected directory path (not file): {path}")


def _check_protected_root(path: Path, label: str) -> None:
    resolved_lower = str(path.resolve()).rstrip("/").lower()
    if not resolved_lower:
        raise ReleaseError("UNSAFE_PATH", f"{label} cannot be filesystem root: {path}")
    for root in _PROTECTED_ROOTS:
        if resolved_lower == root or resolved_lower.startswith(root + "/"):
            raise ReleaseError("UNSAFE_PATH", f"{label} falls inside protected system path {root}: {path}")


def _validate_release_name(name: str) -> str:
    cleaned = name.strip()
    if not _RELEASE_NAME_RE.match(cleaned) or ".." in cleaned:
        raise ReleaseError("INVALID_RELEASE_NAME", f"Invalid release name: {name!r}")
    return cleaned


def _check_no_active_library_mutation(agc_home: Path) -> None:
    """Block release switches while skills_manager holds <AGC_HOME>/library/.agc-lock."""
    lib_dir = agc_home / "library"
    _ensure_not_symlink(lib_dir)
    lock_path = lib_dir / ".agc-lock"
    _ensure_not_symlink(lock_path)
    if not lock_path.exists():
        return
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(str(lock_path), flags)
    except OSError as exc:
        raise ReleaseError("LIBRARY_LOCK_UNREADABLE", f"Cannot inspect {lock_path}: {exc}") from exc
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        raise ReleaseError(
            "LIBRARY_MUTATION_INPROGRESS",
            f"Central library write lock is active at {lock_path}; finish in-flight skill changes before switching releases.",
        ) from exc
    except OSError as exc:
        raise ReleaseError("LIBRARY_LOCK_UNREADABLE", f"Cannot probe {lock_path}: {exc}") from exc
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def _validate_app_bundle_ownership(app_bundle: Path) -> None:
    """Verify an existing AGC Studio.app belongs to AGC before modifying or removing it."""
    if app_bundle.is_symlink():
        raise ReleaseError("UNRECOGNIZED_APP_BUNDLE", f"Refusing symlinked app bundle: {app_bundle}")
    if not app_bundle.exists():
        return
    if not app_bundle.is_dir():
        raise ReleaseError("UNRECOGNIZED_APP_BUNDLE", f"Expected app bundle directory at {app_bundle}")
    plist_path = app_bundle / "Contents" / "Info.plist"
    if plist_path.is_symlink() or not plist_path.is_file():
        raise ReleaseError("UNRECOGNIZED_APP_BUNDLE", f"Missing Info.plist in existing bundle: {app_bundle}")
    try:
        if plist_path.stat().st_size > MAX_PLIST_BYTES:
            raise ReleaseError("UNRECOGNIZED_APP_BUNDLE", f"Oversized Info.plist at {plist_path}")
        info = plistlib.loads(plist_path.read_bytes())
    except ReleaseError:
        raise
    except Exception as exc:
        raise ReleaseError("UNRECOGNIZED_APP_BUNDLE", f"Unreadable Info.plist at {plist_path}: {exc}") from exc
    if not isinstance(info, dict) or info.get("CFBundleIdentifier") not in KNOWN_BUNDLE_IDS:
        raise ReleaseError(
            "UNRECOGNIZED_APP_BUNDLE",
            f"Existing bundle {app_bundle} has unexpected CFBundleIdentifier; refusing to overwrite.",
        )


def _validate_confined_paths(agc_home: Path, bin_dir: Path, app_dir: Path) -> None:
    for label, path in (("agc_home", agc_home), ("bin_dir", bin_dir), ("app_dir", app_dir)):
        _ensure_dir_target(path)
        _check_protected_root(path, label)
    home_res = agc_home.resolve()
    bin_res = bin_dir.resolve()
    app_res = app_dir.resolve()
    if bin_res == home_res or app_res == home_res or bin_res == app_res:
        raise ReleaseError("UNSAFE_PATH", "agc_home, bin_dir, and app_dir must be distinct directories.")
    for forbidden_sub in (home_res / "library", home_res / "releases"):
        for label, candidate in (("bin_dir", bin_res), ("app_dir", app_res)):
            if candidate == forbidden_sub or candidate.is_relative_to(forbidden_sub):
                raise ReleaseError("UNSAFE_PATH", f"{label} cannot reside inside {forbidden_sub}: {candidate}")
    current_path = agc_home / "current"
    if current_path.exists() and not current_path.is_symlink():
        raise ReleaseError("UNSAFE_PATH", f"{current_path} must be a symlink when present.")
    for sub in ("releases", "manifests"):
        _ensure_dir_target(agc_home / sub)
    for managed in (
        agc_home / ".agc-release.lock",
        agc_home / "INSTALL_MANIFEST.json",
        agc_home / "INSTALL_MANIFEST.json.prev",
        agc_home / "AGC Studio.command",
        bin_dir / "agc",
        bin_dir / "agc-studio",
    ):
        _ensure_regular_file_target(managed)
    _validate_app_bundle_ownership(app_dir / "AGC Studio.app")


def _extract_version_from_file(py_path: Path) -> str | None:
    if not py_path.is_file():
        return None
    try:
        tree = ast.parse(py_path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "__version__":
                    try:
                        val = ast.literal_eval(node.value)
                    except (ValueError, SyntaxError):
                        return None
                    if isinstance(val, str) and val.strip():
                        return val.strip()
    return None


def _read_release_identity(agc_home: Path, release_name: str) -> tuple[Path, str, bool, bool]:
    rel_name = _validate_release_name(release_name)
    releases_root = (agc_home / "releases").resolve()
    release_dir = agc_home / "releases" / rel_name
    _ensure_not_symlink(release_dir)
    if not release_dir.is_dir():
        raise ReleaseError("RELEASE_NOT_FOUND", f"Release directory does not exist: {release_dir}")
    resolved = release_dir.resolve()
    if resolved.parent != releases_root:
        raise ReleaseError("UNSAFE_PATH", f"Release escapes releases root: {release_dir}")
    if not (resolved / "agc_core" / "__init__.py").is_file():
        raise ReleaseError("INVALID_RELEASE", f"Missing agc_core package inside {resolved}")
    if not (resolved / "skills" / "agc-integration" / "SKILL.md").is_file():
        raise ReleaseError("INVALID_RELEASE", f"Missing agc-integration skill inside {resolved}")

    has_version_mod = (resolved / "agc_core" / "version.py").is_file()
    version = (
        _extract_version_from_file(resolved / "agc_core" / "version.py")
        or _extract_version_from_file(resolved / "agc_core" / "__init__.py")
        or _extract_version_from_file(resolved / "agc_core" / "cli.py")
    )
    if not version:
        raise ReleaseError("INVALID_RELEASE", f"Cannot determine __version__ inside {resolved}")
    has_studio = (resolved / "agc_studio" / "__main__.py").is_file()
    return resolved, version, has_studio, has_version_mod


def _validate_commit_identity(release_name: str, commit: str) -> str:
    cleaned = commit.strip()
    if not _HEX_COMMIT_RE.match(cleaned):
        raise ReleaseError(
            "RELEASE_IDENTITY_MISMATCH",
            f"Invalid commit SHA {commit!r}; expected 7-40 hex characters.",
        )
    m = _HEX_SUFFIX_RE.search(release_name)
    if m:
        suffix = m.group(1).lower()
        if not cleaned.lower().startswith(suffix):
            raise ReleaseError(
                "RELEASE_IDENTITY_MISMATCH",
                f"Commit {cleaned!r} does not match release suffix {suffix!r} in {release_name!r}.",
            )
    return cleaned


def _atomic_write_bytes(path: Path, data: bytes, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ensure_regular_file_target(path)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.tmp-", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp_path, mode)
        os.replace(str(tmp_path), str(path))
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _atomic_write_text(path: Path, text: str, mode: int = 0o644) -> None:
    _atomic_write_bytes(path, text.encode("utf-8"), mode=mode)


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    _atomic_write_text(path, json.dumps(payload, indent=2) + "\n", mode=0o644)


def _atomic_symlink(link_path: Path, target: Path) -> None:
    link_path.parent.mkdir(parents=True, exist_ok=True)
    if link_path.exists() and not link_path.is_symlink():
        raise ReleaseError("UNSAFE_PATH", f"Refusing to replace non-symlink path with symlink: {link_path}")
    tmp_link = link_path.parent / f".{link_path.name}.tmp-{uuid4().hex[:8]}"
    try:
        tmp_link.symlink_to(target)
        os.replace(str(tmp_link), str(link_path))
    except BaseException:
        tmp_link.unlink(missing_ok=True)
        raise


def _read_json_dict(path: Path, reason: str) -> dict[str, Any]:
    _ensure_regular_file_target(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ReleaseError(reason, f"Failed to read JSON {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ReleaseError(reason, f"Expected JSON object in {path}")
    return data


def _remove_file_if_present(path: Path) -> None:
    _ensure_regular_file_target(path)
    if path.exists():
        path.unlink()


def _stage_app_bundle(app_dir: Path, studio_bin: Path, version: str) -> Path:
    """Build AGC Studio.app in a staging path BEFORE modifying live release/manifest state."""
    app_dir.mkdir(parents=True, exist_ok=True)
    stage_bundle = app_dir / f".AGC Studio.app.stage-{uuid4().hex[:8]}"
    try:
        macos_dir = stage_bundle / "Contents" / "MacOS"
        macos_dir.mkdir(parents=True, exist_ok=True)
        plist_bytes = plistlib.dumps(
            {
                "CFBundleName": "AGC Studio",
                "CFBundleDisplayName": "AGC Studio",
                "CFBundleIdentifier": BUNDLE_ID,
                "CFBundleExecutable": "agc-studio-launcher",
                "CFBundlePackageType": "APPL",
                "CFBundleShortVersionString": version,
                "CFBundleVersion": version,
                "LSBackgroundOnly": True,
            }
        )
        (stage_bundle / "Contents" / "Info.plist").write_bytes(plist_bytes)
        launcher_text = f'#!/usr/bin/env sh\nexec {shlex.quote(str(studio_bin))} --window "$@"\n'
        launcher_path = macos_dir / "agc-studio-launcher"
        launcher_path.write_text(launcher_text, encoding="utf-8")
        launcher_path.chmod(0o755)
    except BaseException:
        if stage_bundle.exists():
            shutil.rmtree(stage_bundle, ignore_errors=True)
        raise
    return stage_bundle


def _install_staged_app_bundle(app_dir: Path, stage_bundle: Path) -> Path:
    app_bundle = app_dir / "AGC Studio.app"
    _validate_app_bundle_ownership(app_bundle)
    backup_bundle = app_dir / f".AGC Studio.app.prev-{uuid4().hex[:8]}"
    try:
        if app_bundle.exists():
            os.replace(str(app_bundle), str(backup_bundle))
        try:
            os.replace(str(stage_bundle), str(app_bundle))
        except BaseException:
            if backup_bundle.exists() and not app_bundle.exists():
                os.replace(str(backup_bundle), str(app_bundle))
            raise
        if backup_bundle.exists():
            shutil.rmtree(backup_bundle)
    except BaseException:
        if stage_bundle.exists():
            shutil.rmtree(stage_bundle, ignore_errors=True)
        raise
    return app_bundle


def _shell_home_prelude(agc_home: Path) -> str:
    return (
        "#!/usr/bin/env sh\n"
        '_agc_home="${AGC_HOME:-}"\n'
        f'if [ -z "$_agc_home" ]; then _agc_home={shlex.quote(str(agc_home.resolve()))}; fi\n'
        'export AGC_HOME="$_agc_home"\n'
    )


def _sync_launchers(
    agc_home: Path,
    bin_dir: Path,
    app_dir: Path,
    release_dir: Path,
    release_name: str,
    has_studio: bool,
    staged_bundle: Path | None,
) -> dict[str, str]:
    bin_dir.mkdir(parents=True, exist_ok=True)
    prelude = _shell_home_prelude(agc_home)
    py_exe = shlex.quote(sys.executable)
    agc_text = (
        prelude
        + '_wrapper="$_agc_home/current/examples/integrations/agc-wrapper.py"\n'
        + 'if [ -f "$_wrapper" ]; then\n'
        + f'  exec {py_exe} -P "$_wrapper" "$@"\n'
        + 'fi\n'
        + f'PYTHONPATH="$_agc_home/current" exec {py_exe} -P -m agc_core "$@"\n'
    )
    _atomic_write_text(bin_dir / "agc", agc_text, mode=0o755)

    studio_bin = bin_dir / "agc-studio"
    command_file = agc_home / "AGC Studio.command"
    app_bundle = app_dir / "AGC Studio.app"
    if not has_studio:
        _remove_file_if_present(studio_bin)
        _remove_file_if_present(command_file)
        if app_bundle.exists():
            _validate_app_bundle_ownership(app_bundle)
            shutil.rmtree(app_bundle)
        return {}

    assert staged_bundle is not None
    studio_sh = (
        prelude
        + "_has_lib=0\n"
        + 'for _arg in "$@"; do\n'
        + '  case "$_arg" in\n'
        + '    --library|--library=*|--version|-h|--help) _has_lib=1 ;;\n'
        + '  esac\n'
        + 'done\n'
        + 'if [ "$_has_lib" -eq 0 ]; then\n'
        + f'  PYTHONPATH="$_agc_home/current" exec {py_exe} -P -m agc_studio --library "$_agc_home/library" "$@"\n'
        + 'fi\n'
        + f'PYTHONPATH="$_agc_home/current" exec {py_exe} -P -m agc_studio "$@"\n'
    )
    _atomic_write_text(studio_bin, studio_sh, mode=0o755)

    cmd_sh = (
        "#!/usr/bin/env sh\n"
        f'echo {shlex.quote(f"AGC Studio ({release_name}) — Starting local loopback UI...")}\n'
        'echo "Press Ctrl+C or close this Terminal window to stop AGC Studio cleanly."\n'
        f'exec {shlex.quote(str(studio_bin))} --window "$@"\n'
    )
    _atomic_write_text(command_file, cmd_sh, mode=0o755)
    _install_staged_app_bundle(app_dir, staged_bundle)
    return {
        "cli_wrapper": str(studio_bin),
        "command_launcher": str(command_file),
        "app_bundle": str(app_bundle),
        "installed_release": str(release_dir),
    }


def _prior_release_target(current_manifest: dict[str, Any] | None) -> tuple[str | None, str | None]:
    if not current_manifest:
        return None, None
    sym = current_manifest.get("stable_release_symlink")
    if isinstance(sym, dict) and isinstance(sym.get("target"), str) and sym["target"].strip():
        prev_target = sym["target"].strip()
        prev_rel = Path(prev_target).name
        return prev_target, (prev_rel if _RELEASE_NAME_RE.match(prev_rel) else None)
    return None, None


def _backup_prior_manifest(
    agc_home: Path,
    manifests_dir: Path,
    current_manifest: dict[str, Any] | None,
    prev_rel: str | None,
) -> None:
    if not current_manifest:
        return
    _atomic_write_json(agc_home / "INSTALL_MANIFEST.json.prev", current_manifest)
    if prev_rel:
        prev_snap = manifests_dir / f"{prev_rel}.json"
        if not prev_snap.exists():
            _atomic_write_json(prev_snap, current_manifest)


def _build_previous_releases(prior_manifest: dict[str, Any] | None, prev_target: str | None, release_dir: Path) -> list[str]:
    entries: list[str] = []
    if prior_manifest and isinstance(prior_manifest.get("previous_releases"), list):
        for item in prior_manifest["previous_releases"]:
            if isinstance(item, str) and item.strip() and item not in entries:
                entries.append(item)
    target_str = str(release_dir)
    if prev_target and prev_target != target_str and prev_target not in entries:
        entries.append(prev_target)
    return entries[-20:]


def _verify_release_state(
    agc_home: Path,
    bin_dir: Path,
    app_dir: Path,
    release_dir: Path,
    manifest: dict[str, Any],
    has_studio: bool,
) -> None:
    cur_link = agc_home / "current"
    if not cur_link.is_symlink() or cur_link.resolve() != release_dir.resolve():
        raise ReleaseError(
            "RELEASE_VERIFICATION_FAILED",
            f"Symlink {cur_link} does not resolve to {release_dir}; restore INSTALL_MANIFEST.json.prev and re-run activate/rollback.",
        )
    live = _read_json_dict(agc_home / "INSTALL_MANIFEST.json", "RELEASE_VERIFICATION_FAILED")
    for key in ("installed_version", "pinned_merge_commit", "pinned_commit"):
        if live.get(key) != manifest.get(key):
            raise ReleaseError(
                "RELEASE_VERIFICATION_FAILED",
                f"Manifest {key} mismatch ({live.get(key)!r} != {manifest.get(key)!r}); run rollback or inspect INSTALL_MANIFEST.json.prev.",
            )
    agc_cli = bin_dir / "agc"
    if not agc_cli.is_file() or not os.access(agc_cli, os.X_OK):
        raise ReleaseError("RELEASE_VERIFICATION_FAILED", f"Missing executable wrapper: {agc_cli}")
    if has_studio:
        for exe in (
            bin_dir / "agc-studio",
            agc_home / "AGC Studio.command",
            app_dir / "AGC Studio.app" / "Contents" / "MacOS" / "agc-studio-launcher",
        ):
            if not exe.is_file() or not os.access(exe, os.X_OK):
                raise ReleaseError("RELEASE_VERIFICATION_FAILED", f"Missing Studio launcher: {exe}")
        _validate_app_bundle_ownership(app_dir / "AGC Studio.app")
    else:
        for gone in (bin_dir / "agc-studio", agc_home / "AGC Studio.command", app_dir / "AGC Studio.app"):
            if gone.exists():
                raise ReleaseError("RELEASE_VERIFICATION_FAILED", f"Stale Studio launcher remains: {gone}")


def _resolve_rollback_metadata(
    agc_home: Path,
    release_dir: Path,
    rel_name: str,
    pkg_version: str,
    has_version_mod: bool,
    version: str | None,
    commit: str | None,
) -> tuple[str, str]:
    snap_path = agc_home / "manifests" / f"{rel_name}.json"
    saved_ver: str | None = None
    saved_commit: str | None = None
    if snap_path.exists():
        snap = _read_json_dict(snap_path, "INVALID_RELEASE_SNAPSHOT")
        sym = snap.get("stable_release_symlink")
        if isinstance(sym, dict) and sym.get("target") is not None:
            sym_target = str(sym.get("target", "")).strip()
            if not sym_target or Path(sym_target).name != rel_name:
                raise ReleaseError(
                    "RELEASE_IDENTITY_MISMATCH",
                    f"Snapshot {snap_path} target {sym_target!r} does not match release {rel_name!r}.",
                )
            if Path(sym_target).exists() and Path(sym_target).resolve() != release_dir.resolve():
                raise ReleaseError(
                    "RELEASE_IDENTITY_MISMATCH",
                    f"Snapshot {snap_path} target {sym_target!r} does not match {release_dir}.",
                )
        if isinstance(snap.get("installed_version"), str) and snap["installed_version"].strip():
            saved_ver = snap["installed_version"].strip()
        raw_pc = snap.get("pinned_commit")
        raw_pmc = snap.get("pinned_merge_commit")
        pc = raw_pc.strip() if isinstance(raw_pc, str) and raw_pc.strip() else None
        pmc = raw_pmc.strip() if isinstance(raw_pmc, str) and raw_pmc.strip() else None
        if pc and pmc and pc.lower() != pmc.lower():
            raise ReleaseError(
                "RELEASE_IDENTITY_MISMATCH",
                f"Snapshot {snap_path} has conflicting pinned_commit ({pc!r}) and pinned_merge_commit ({pmc!r}).",
            )
        saved_commit = pc or pmc

    if saved_ver is None and saved_commit is None and (version is None or commit is None):
        raise ReleaseError(
            "RELEASE_SNAPSHOT_MISSING",
            f"No saved metadata for {rel_name!r} under {snap_path}; pass --version and --commit explicitly.",
        )

    eff_ver = version.strip() if version is not None else (saved_ver or pkg_version)
    eff_commit = commit.strip() if commit is not None else (saved_commit or "")
    if not eff_ver or (has_version_mod and eff_ver != pkg_version) or (saved_ver and eff_ver != saved_ver):
        raise ReleaseError(
            "RELEASE_IDENTITY_MISMATCH",
            f"Version mismatch for rollback to {rel_name!r}: requested={eff_ver!r}, saved={saved_ver!r}, package={pkg_version!r}.",
        )
    if not eff_commit:
        raise ReleaseError("RELEASE_IDENTITY_MISMATCH", f"Missing commit identity for rollback to {rel_name!r}.")
    eff_commit = _validate_commit_identity(rel_name, eff_commit)
    if saved_commit and eff_commit.lower() != saved_commit.lower():
        raise ReleaseError(
            "RELEASE_IDENTITY_MISMATCH",
            f"Commit mismatch for rollback to {rel_name!r}: requested={eff_commit!r}, saved={saved_commit!r}.",
        )
    return eff_ver, eff_commit


def _apply_release_switch(
    mode: str,
    agc_home: Path,
    bin_dir: Path,
    app_dir: Path,
    release_name: str,
    version: str | None,
    commit: str | None,
) -> dict[str, Any]:
    rel_name = _validate_release_name(release_name)
    _validate_confined_paths(agc_home, bin_dir, app_dir)

    with _FileLock(agc_home / ".agc-release.lock", "RELEASE_LOCK_BUSY"):
        _validate_confined_paths(agc_home, bin_dir, app_dir)
        _check_no_active_library_mutation(agc_home)

        release_dir, pkg_version, has_studio, has_version_mod = _read_release_identity(agc_home, rel_name)
        manifests_dir = agc_home / "manifests"
        _ensure_dir_target(manifests_dir)
        manifest_path = agc_home / "INSTALL_MANIFEST.json"
        prior = _read_json_dict(manifest_path, "INVALID_INSTALL_MANIFEST") if manifest_path.exists() else None
        prev_target, prev_rel = _prior_release_target(prior)
        _ensure_regular_file_target(manifests_dir / f"{rel_name}.json")
        if prev_rel:
            _ensure_regular_file_target(manifests_dir / f"{prev_rel}.json")

        if mode == "activate":
            if not isinstance(commit, str) or not commit.strip():
                raise ReleaseError("RELEASE_COMMIT_REQUIRED", "activate requires a non-empty --commit SHA.")
            eff_commit = _validate_commit_identity(rel_name, commit)
            if version is not None:
                req_ver = version.strip()
                if not req_ver or (has_version_mod and req_ver != pkg_version):
                    raise ReleaseError(
                        "RELEASE_IDENTITY_MISMATCH",
                        f"--version {version!r} disagrees with release package version {pkg_version!r}.",
                    )
                eff_ver = req_ver
            else:
                eff_ver = pkg_version
        else:
            eff_ver, eff_commit = _resolve_rollback_metadata(
                agc_home, release_dir, rel_name, pkg_version, has_version_mod, version, commit
            )

        # Stage AGC Studio.app BEFORE mutating current/launchers/manifest so staging faults leave live state untouched.
        staged_bundle = _stage_app_bundle(app_dir, bin_dir / "agc-studio", eff_ver) if has_studio else None
        try:
            manifests_dir.mkdir(parents=True, exist_ok=True)
            _backup_prior_manifest(agc_home, manifests_dir, prior, prev_rel)

            new_manifest: dict[str, Any] = dict(prior or {})
            new_manifest.pop("agent_verification_records", None)
            new_manifest["installed_version"] = eff_ver
            new_manifest["pinned_merge_commit"] = eff_commit
            new_manifest["pinned_commit"] = eff_commit
            sym = dict(prior["stable_release_symlink"]) if prior and isinstance(prior.get("stable_release_symlink"), dict) else {}
            sym.pop("link", None)
            sym["path"] = str(agc_home / "current")
            sym["target"] = str(release_dir)
            new_manifest["stable_release_symlink"] = sym
            new_manifest["previous_releases"] = _build_previous_releases(prior, prev_target, release_dir)

            _atomic_symlink(agc_home / "current", release_dir)
            launchers = _sync_launchers(agc_home, bin_dir, app_dir, release_dir, rel_name, has_studio, staged_bundle)
            staged_bundle = None
            new_manifest["studio_launchers"] = launchers
            _atomic_write_json(manifest_path, new_manifest)
            snap_path = manifests_dir / f"{rel_name}.json"
            if mode == "activate" or not snap_path.exists():
                _atomic_write_json(snap_path, new_manifest)
            _verify_release_state(agc_home, bin_dir, app_dir, release_dir, new_manifest, has_studio)
        finally:
            if staged_bundle is not None and staged_bundle.exists():
                shutil.rmtree(staged_bundle, ignore_errors=True)

        return {
            "status": "ACTIVATED" if mode == "activate" else "ROLLED_BACK",
            "release": rel_name,
            "installed_version": eff_ver,
            "pinned_commit": eff_commit,
            "current": str(release_dir),
            "studio_launchers": launchers,
        }


def activate_release(
    agc_home: Path,
    bin_dir: Path,
    app_dir: Path,
    release_name: str,
    version: str | None = None,
    commit: str | None = None,
) -> dict[str, Any]:
    """Activate a locked release under <AGC_HOME>/releases/<release_name>."""
    return _apply_release_switch("activate", agc_home, bin_dir, app_dir, release_name, version, commit)


def rollback_release(
    agc_home: Path,
    bin_dir: Path,
    app_dir: Path,
    target_release: str,
    version: str | None = None,
    commit: str | None = None,
) -> dict[str, Any]:
    """Roll back current, launchers, and INSTALL_MANIFEST.json to a prior release."""
    return _apply_release_switch("rollback", agc_home, bin_dir, app_dir, target_release, version, commit)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agc-release", description="AGC maintenance-window release & rollback manager.")
    parser.add_argument("--agc-home", type=Path, default=Path.home() / ".local" / "share" / "agc")
    parser.add_argument("--bin-dir", type=Path, default=Path.home() / ".local" / "bin")
    parser.add_argument("--app-dir", type=Path, default=Path.home() / "Applications")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_act = sub.add_parser("activate", help="Activate release and sync launchers/manifest.")
    p_act.add_argument("--release", required=True)
    p_act.add_argument("--version")
    p_act.add_argument("--commit")

    p_rb = sub.add_parser("rollback", help="Roll back to a prior release.")
    p_rb.add_argument("--to", required=True)
    p_rb.add_argument("--version")
    p_rb.add_argument("--commit")

    args = parser.parse_args(argv)
    agc_home = args.agc_home.expanduser()
    bin_dir = args.bin_dir.expanduser()
    app_dir = args.app_dir.expanduser()

    try:
        if args.cmd == "activate":
            out = activate_release(agc_home, bin_dir, app_dir, args.release, args.version, args.commit)
        else:
            out = rollback_release(agc_home, bin_dir, app_dir, args.to, args.version, args.commit)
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
