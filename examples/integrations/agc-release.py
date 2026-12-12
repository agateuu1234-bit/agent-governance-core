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
import ctypes
from datetime import datetime, timezone
import errno
import fcntl
import json
import os
from pathlib import Path
import plistlib
import re
import shlex
import shutil
import sys
import time
from typing import Any, Iterator
import uuid


_VERSION_ATTR_RE = re.compile(r'__version__\s*=\s*["\']([^"\']+)["\']')
RELEASE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_TX_ID_RE = re.compile(r"^[0-9a-f]{8}$")
_VALID_ITEM_KINDS = frozenset({"file", "symlink", "absent"})
_COMMIT_SHA_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")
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


def _stat_id(path: Path) -> tuple[int, int] | None:
    try:
        st = os.stat(path)
        return (st.st_dev, st.st_ino)
    except OSError:
        return None


def _lstat_id(path: Path) -> tuple[int, int] | None:
    try:
        st = os.lstat(path)
        return (st.st_dev, st.st_ino)
    except OSError:
        return None


def _is_case_insensitive_dir(directory: Path) -> bool:
    if not directory.is_dir():
        return False
    swapped_name = directory.name.swapcase()
    if swapped_name == directory.name:
        return False
    try:
        return os.path.samefile(directory, directory.parent / swapped_name)
    except OSError:
        return False


def _same_existing_dir(a: Path, b: Path) -> bool:
    try:
        return a.exists() and b.exists() and os.path.samefile(a, b)
    except OSError:
        return False


def _is_within(path: Path, parent: Path, *, case_insensitive: bool = False) -> bool:
    prot_id = _stat_id(parent)
    if prot_id is not None:
        for anc in (path, *path.parents):
            if _lstat_id(anc) == prot_id or _stat_id(anc) == prot_id:
                return True
    try:
        if case_insensitive:
            p_parts = tuple(part.lower() for part in path.parts)
            par_parts = tuple(part.lower() for part in parent.parts)
            return len(p_parts) >= len(par_parts) and p_parts[: len(par_parts)] == par_parts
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


def _check_not_protected_target(
    path: Path,
    protected_roots: tuple[Path, ...],
    *,
    case_insensitive: bool = False,
    check_encloses: bool = False,
    enclose_roots: tuple[Path, ...] | None = None,
) -> None:
    resolved = Path(os.path.realpath(path))
    encl_set = enclose_roots if enclose_roots is not None else protected_roots
    for cand in (path, resolved):
        for protected in protected_roots:
            if _is_within(cand, protected, case_insensitive=case_insensitive):
                raise ReleaseError(
                    "PROTECTED_PATH_VIOLATION",
                    f"Refusing path resolving inside protected directory {protected}: {path}",
                )
        if check_encloses:
            for protected in encl_set:
                if _is_within(protected, cand, case_insensitive=case_insensitive):
                    raise ReleaseError(
                        "PROTECTED_PATH_VIOLATION",
                        f"Refusing path enclosing protected directory {protected}: {path}",
                    )
    if path.is_symlink():
        raw_target = Path(os.readlink(path))
        joined = (path.parent / raw_target) if not raw_target.is_absolute() else raw_target
        resolved_target = Path(os.path.realpath(joined))
        for cand in (joined, resolved_target):
            for protected in protected_roots:
                if _is_within(cand, protected, case_insensitive=case_insensitive):
                    raise ReleaseError(
                        "PROTECTED_PATH_VIOLATION",
                        f"Refusing symlink targeting protected directory {protected}: {path}",
                    )
            if check_encloses:
                for protected in encl_set:
                    if _is_within(protected, cand, case_insensitive=case_insensitive):
                        raise ReleaseError(
                            "PROTECTED_PATH_VIOLATION",
                            f"Refusing symlink enclosing protected directory {protected}: {path}",
                        )


def _validate_launcher_file_path(
    path: Path, protected_roots: tuple[Path, ...], *, case_insensitive: bool = False
) -> None:
    _ensure_not_symlink(path)
    _check_not_protected_target(path, protected_roots, case_insensitive=case_insensitive)
    if path.exists() and not path.is_file():
        raise ReleaseError(
            "PROTECTED_PATH_VIOLATION",
            f"Expected regular file (or absent) at launcher path, found non-file: {path}",
        )


def _validate_app_bundle_paths(
    app_bundle: Path,
    protected_roots: tuple[Path, ...],
    *,
    case_insensitive: bool = False,
    enclose_roots: tuple[Path, ...] | None = None,
) -> None:
    """Validate AGC Studio.app bundle structure, symlinks, and exact CFBundleIdentifier."""
    contents = app_bundle / "Contents"
    macos = contents / "MacOS"
    plist = contents / "Info.plist"
    launcher = macos / "agc-studio-launcher"
    for idx, comp in enumerate((app_bundle, contents, macos, plist, launcher)):
        _ensure_not_symlink(comp, "UNRECOGNIZED_APP_BUNDLE")
        _check_not_protected_target(
            comp,
            protected_roots,
            case_insensitive=case_insensitive,
            check_encloses=(idx == 0),
            enclose_roots=enclose_roots,
        )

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

    case_ins = _is_case_insensitive_dir(agc_home) or _is_case_insensitive_dir(agc_home.parent)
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

    protected_roots = (library_resolved, manifests_resolved, releases_resolved, library_root, manifests_root, releases_root)
    enclose_roots = protected_roots + (agc_home.resolve(), agc_home)
    _validate_launcher_file_path(agc_home / "AGC Studio.command", protected_roots, case_insensitive=case_ins)
    if bin_dir is not None:
        _ensure_not_symlink(bin_dir)
        _check_not_protected_target(bin_dir, protected_roots, case_insensitive=case_ins, check_encloses=True)
        _validate_launcher_file_path(bin_dir / "agc", protected_roots, case_insensitive=case_ins)
        _validate_launcher_file_path(bin_dir / "agc-studio", protected_roots, case_insensitive=case_ins)
    if app_dir is not None:
        _ensure_not_symlink(app_dir)
        _check_not_protected_target(app_dir, protected_roots, case_insensitive=case_ins, check_encloses=True)
        _validate_app_bundle_paths(
            app_dir / "AGC Studio.app",
            protected_roots,
            case_insensitive=case_ins,
            enclose_roots=enclose_roots,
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


def _atomic_symlink(target: Path | str, link_path: Path) -> None:
    link_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = link_path.parent / f".{link_path.name}.{uuid.uuid4().hex[:8]}.tmp"
    raw_target = target if isinstance(target, str) else str(target)
    try:
        os.symlink(raw_target, tmp)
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


def _protected_and_enclose_roots(agc_home: Path) -> tuple[tuple[Path, ...], tuple[Path, ...], bool]:
    releases_root = agc_home / "releases"
    manifests_root = agc_home / "manifests"
    library_root = agc_home / "library"
    protected_roots = (
        library_root.resolve(),
        manifests_root.resolve(),
        releases_root.resolve(),
        library_root,
        manifests_root,
        releases_root,
    )
    enclose_roots = protected_roots + (agc_home.resolve(), agc_home)
    case_ins = _is_case_insensitive_dir(agc_home) or _is_case_insensitive_dir(agc_home.parent)
    return protected_roots, enclose_roots, case_ins


def _safe_rmtree(path: Path, agc_home: Path, *, ignore_errors: bool = False) -> None:
    if not path.is_symlink() and not path.exists():
        return
    _ensure_not_symlink(path, "PROTECTED_PATH_VIOLATION")
    protected_roots, enclose_roots, case_ins = _protected_and_enclose_roots(agc_home)
    _check_not_protected_target(
        path,
        protected_roots,
        case_insensitive=case_ins,
        check_encloses=True,
        enclose_roots=enclose_roots,
    )
    shutil.rmtree(path, ignore_errors=ignore_errors)


def _atomic_swap_dirs(src: Path, dst: Path) -> None:
    """Atomically exchange two existing directories using native OS kernel exchange."""
    if sys.platform == "darwin":
        libc = ctypes.CDLL(None, use_errno=True)
        renamex_np = getattr(libc, "renamex_np", None)
        if renamex_np is None:
            raise ReleaseError("ATOMIC_EXCHANGE_UNSUPPORTED", f"Kernel atomic directory exchange unavailable for {src} <-> {dst}")
        renamex_np.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
        renamex_np.restype = ctypes.c_int
        rc = renamex_np(os.fsencode(src), os.fsencode(dst), 0x00000002)
        if rc != 0:
            err = ctypes.get_errno()
            if err in (errno.ENOSYS, errno.ENOTSUP):
                raise ReleaseError("ATOMIC_EXCHANGE_UNSUPPORTED", f"Kernel atomic directory exchange unsupported ({os.strerror(err)}) for {src} <-> {dst}")
            raise OSError(err, os.strerror(err), str(src), None, str(dst))
        return
    if sys.platform.startswith("linux"):
        libc = ctypes.CDLL(None, use_errno=True)
        renameat2 = getattr(libc, "renameat2", None)
        if renameat2 is None:
            raise ReleaseError("ATOMIC_EXCHANGE_UNSUPPORTED", f"Kernel atomic directory exchange unavailable for {src} <-> {dst}")
        renameat2.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        renameat2.restype = ctypes.c_int
        rc = renameat2(-100, os.fsencode(src), -100, os.fsencode(dst), 2)
        if rc != 0:
            err = ctypes.get_errno()
            if err in (errno.ENOSYS, errno.ENOTSUP):
                raise ReleaseError("ATOMIC_EXCHANGE_UNSUPPORTED", f"Kernel atomic directory exchange unsupported ({os.strerror(err)}) for {src} <-> {dst}")
            raise OSError(err, os.strerror(err), str(src), None, str(dst))
        return
    raise ReleaseError(
        "ATOMIC_EXCHANGE_UNSUPPORTED",
        f"Kernel atomic directory exchange unsupported on platform {sys.platform!r} for {src} <-> {dst}",
    )


def _collect_tree_inventory(root: Path) -> dict[str, tuple[Any, ...]]:
    inv: dict[str, tuple[Any, ...]] = {".": ("dir", os.lstat(root).st_mode & 0o777)}

    def _walk(cur: Path, prefix: str) -> None:
        for entry in sorted(cur.iterdir(), key=lambda p: p.name):
            rel = f"{prefix}/{entry.name}" if prefix else entry.name
            if entry.is_symlink():
                inv[rel] = ("symlink", os.readlink(entry))
            elif entry.is_dir():
                inv[rel] = ("dir", os.lstat(entry).st_mode & 0o777)
                _walk(entry, rel)
            else:
                inv[rel] = ("file", os.lstat(entry).st_mode & 0o777, entry.read_bytes())

    _walk(root, "")
    return inv


def _verify_tree_parity(expected_dir: Path, actual_dir: Path) -> list[str]:
    if not actual_dir.is_dir() or actual_dir.is_symlink():
        return [f"{actual_dir}: restored bundle is not a directory"]
    exp_inv = _collect_tree_inventory(expected_dir)
    act_inv = _collect_tree_inventory(actual_dir)
    errs: list[str] = []
    for rel in sorted(set(exp_inv) | set(act_inv)):
        if rel not in act_inv:
            errs.append(f"{actual_dir}/{rel}: missing from restored bundle")
        elif rel not in exp_inv:
            errs.append(f"{actual_dir}/{rel}: unexpected extra entry in restored bundle")
        elif exp_inv[rel] != act_inv[rel]:
            errs.append(f"{actual_dir}/{rel}: parity mismatch ({exp_inv[rel][0]} vs {act_inv[rel][0]})")
    return errs


def _snapshot_file_state(path: Path, backup_path: Path | None = None) -> dict[str, Any]:
    if path.is_symlink():
        return {"kind": "symlink", "symlink_target": os.readlink(path), "mode": None, "backup_file": None, "path": str(path)}
    if path.is_file():
        data = path.read_bytes()
        mode = os.stat(path).st_mode & 0o777
        bkp_str: str | None = None
        if backup_path is not None:
            _atomic_write_bytes(backup_path, data, mode=mode)
            bkp_str = str(backup_path)
        return {"kind": "file", "symlink_target": None, "mode": mode, "backup_file": bkp_str, "data": data, "path": str(path)}
    if path.exists():
        return {"kind": "other", "symlink_target": None, "mode": None, "backup_file": None, "path": str(path)}
    return {"kind": "absent", "symlink_target": None, "mode": None, "backup_file": None, "path": str(path)}


def _restore_file_state(path: Path, state: dict[str, Any]) -> None:
    kind = state.get("kind")
    if kind == "absent":
        if path.is_symlink() or path.is_file():
            path.unlink()
        elif path.is_dir():
            raise OSError(f"Refusing recursive deletion of unexpected directory at file destination: {path}")
        if path.is_symlink() or path.exists():
            raise OSError(f"Failed restoring absent path: {path}")
    elif kind == "symlink":
        target = state.get("symlink_target")
        if not isinstance(target, str) or not target:
            raise OSError(f"Invalid symlink target in restore state for {path}: {target!r}")
        _atomic_symlink(target, path)
        if not path.is_symlink() or os.readlink(path) != target:
            raise OSError(f"Failed verifying restored symlink target at {path}")
    elif kind == "file":
        bkp_file = state.get("backup_file")
        if bkp_file:
            bkp_path = Path(str(bkp_file))
            if not bkp_path.is_file() or bkp_path.is_symlink():
                raise OSError(f"Missing recoverable backup file for {path}: {bkp_path}")
            data = bkp_path.read_bytes()
        else:
            data = state.get("data")
        if not isinstance(data, bytes):
            raise OSError(f"Missing recoverable backup data for {path}")
        expected_mode = state.get("mode")
        _atomic_write_bytes(path, data, mode=int(expected_mode) if expected_mode is not None else None)
        if not path.is_file() or path.is_symlink() or path.read_bytes() != data:
            raise OSError(f"Failed verifying restored file content at {path}")
        if expected_mode is not None and (os.stat(path).st_mode & 0o777) != int(expected_mode):
            raise OSError(
                f"Failed verifying restored file mode at {path}: {oct(os.stat(path).st_mode & 0o777)} != {oct(int(expected_mode))}"
            )
    else:
        raise OSError(f"Unsupported restore item kind: {kind!r}")


def _allowed_temp_prefixes(tx_id: str) -> tuple[str, ...]:
    return (
        f".AGC Studio.app.stage-{tx_id}-",
        f".AGC Studio.app.removed-{tx_id}-",
        f".AGC Studio.app.stage-restore-{tx_id}-",
        f".AGC Studio.app.restore-trash-{tx_id}-",
    )


def _persist_tx_meta(tx: dict[str, Any]) -> None:
    tx_dir: Path = tx["tx_dir"]
    items = {
        k: ({sk: sv for sk, sv in tx[k].items() if sk != "data"} if isinstance(tx.get(k), dict) else None)
        for k in ("current", "manifest", "agc", "agc_studio", "command", "snapshot")
    }
    serializable_meta = {
        "schema_version": 1,
        "state": str(tx.get("state") or "pending"),
        "tx_id": tx["tx_id"],
        "agc_home": str(tx["agc_home"]),
        "bin_dir": str(tx["bin_dir"]),
        "app_dir": str(tx["app_dir"]),
        "app_bundle": str(tx["app_bundle"]),
        "snap_path": str(tx["snap_path"]) if tx.get("snap_path") is not None else None,
        "had_bundle": bool(tx.get("had_bundle")),
        "backup_bundle": str(tx["backup_bundle"]) if tx.get("backup_bundle") is not None else None,
        "owned_temp_paths": [str(p) for p in tx.get("owned_temp_paths", [])],
        "items": items,
    }
    _atomic_write_json(tx_dir / "tx_meta.json", serializable_meta)


def _mark_tx_committed(tx: dict[str, Any]) -> None:
    tx["state"] = "committed"
    _persist_tx_meta(tx)


def _add_owned_temp_path(tx: dict[str, Any], temp_path: Path) -> None:
    owned: list[str] = tx.setdefault("owned_temp_paths", [])
    s = str(temp_path)
    if s not in owned:
        owned.append(s)
        _persist_tx_meta(tx)


def _capture_tx_state(
    agc_home: Path,
    bin_dir: Path,
    app_dir: Path,
    snap_path: Path | None = None,
) -> dict[str, Any]:
    agc_home_abs = agc_home.resolve()
    bin_dir_abs = bin_dir.resolve()
    app_dir_abs = app_dir.resolve()
    snap_abs = snap_path.resolve() if snap_path is not None else None
    tx_id = uuid.uuid4().hex[:8]
    tx_dir = agc_home_abs / f".release-tx-{tx_id}"
    files_dir = tx_dir / "files"
    files_dir.mkdir(parents=True, exist_ok=True)
    app_bundle = app_dir_abs / "AGC Studio.app"
    backup_bundle = tx_dir / "AGC Studio.app"
    had_bundle = app_bundle.is_dir() and not app_bundle.is_symlink()
    if had_bundle:
        shutil.copytree(app_bundle, backup_bundle, symlinks=True)
        os.chmod(backup_bundle, os.lstat(app_bundle).st_mode & 0o777)

    states = {
        "current": _snapshot_file_state(agc_home_abs / "current"),
        "manifest": _snapshot_file_state(agc_home_abs / "INSTALL_MANIFEST.json", files_dir / "INSTALL_MANIFEST.json"),
        "agc": _snapshot_file_state(bin_dir_abs / "agc", files_dir / "agc"),
        "agc_studio": _snapshot_file_state(bin_dir_abs / "agc-studio", files_dir / "agc-studio"),
        "command": _snapshot_file_state(agc_home_abs / "AGC Studio.command", files_dir / "AGC Studio.command"),
    }
    if snap_abs is not None:
        states["snapshot"] = _snapshot_file_state(snap_abs, files_dir / "snapshot.json")
    else:
        states["snapshot"] = None

    tx = {
        "tx_id": tx_id,
        "state": "pending",
        "tx_dir": tx_dir,
        "had_bundle": had_bundle,
        "backup_bundle": backup_bundle if had_bundle else None,
        "owned_temp_paths": [],
        **states,
        "snap_path": snap_abs,
        "agc_home": agc_home_abs,
        "bin_dir": bin_dir_abs,
        "app_dir": app_dir_abs,
        "app_bundle": app_bundle,
    }
    _persist_tx_meta(tx)
    return tx


def _cleanup_tx_state(tx: dict[str, Any]) -> None:
    agc_home: Path = tx["agc_home"]
    for raw_temp in list(tx.get("owned_temp_paths", [])):
        try:
            _safe_rmtree(Path(str(raw_temp)), agc_home, ignore_errors=True)
        except ReleaseError:
            pass
    tx_dir: Path = tx["tx_dir"]
    if tx_dir.exists() or tx_dir.is_symlink():
        _safe_rmtree(tx_dir, agc_home, ignore_errors=True)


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

    had_bundle = bool(tx.get("had_bundle"))
    backup_bundle: Path | None = tx.get("backup_bundle")
    try:
        if not had_bundle:
            if app_bundle.is_symlink() or (app_bundle.exists() and not app_bundle.is_dir()):
                app_bundle.unlink()
            elif app_bundle.is_dir():
                trash = app_bundle.parent / f".AGC Studio.app.restore-trash-{tx['tx_id']}-{uuid.uuid4().hex[:6]}"
                _add_owned_temp_path(tx, trash)
                os.replace(app_bundle, trash)
                _safe_rmtree(trash, agc_home, ignore_errors=True)
            if app_bundle.is_symlink() or app_bundle.exists():
                errors.append(f"{app_bundle}: partial app bundle remained after absence restore")
        else:
            if backup_bundle is None or not backup_bundle.is_dir() or backup_bundle.is_symlink():
                errors.append(f"{app_bundle}: missing backup bundle {backup_bundle}")
            else:
                stage_res = app_bundle.parent / f".AGC Studio.app.stage-restore-{tx['tx_id']}-{uuid.uuid4().hex[:6]}"
                _add_owned_temp_path(tx, stage_res)
                app_bundle.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(backup_bundle, stage_res, symlinks=True)
                os.chmod(stage_res, os.lstat(backup_bundle).st_mode & 0o777)
                if app_bundle.is_dir() and not app_bundle.is_symlink():
                    _atomic_swap_dirs(stage_res, app_bundle)
                    _safe_rmtree(stage_res, agc_home, ignore_errors=True)
                else:
                    if app_bundle.is_symlink() or app_bundle.exists():
                        app_bundle.unlink()
                    os.replace(stage_res, app_bundle)
                errors.extend(_verify_tree_parity(backup_bundle, app_bundle))
    except (OSError, ReleaseError) as exc:
        errors.append(f"{app_bundle}: {exc}")
    return errors


def _sync_launchers(
    release_dir: Path,
    agc_home: Path,
    bin_dir: Path,
    app_dir: Path,
    tx: dict[str, Any],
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
        if app_bundle.is_dir() and not app_bundle.is_symlink():
            removed_bundle = app_bundle.parent / f".AGC Studio.app.removed-{tx['tx_id']}-{uuid.uuid4().hex[:6]}"
            _add_owned_temp_path(tx, removed_bundle)
            os.replace(app_bundle, removed_bundle)
        elif app_bundle.is_symlink() or app_bundle.exists():
            raise ReleaseError("UNRECOGNIZED_APP_BUNDLE", f"Unexpected non-directory at {app_bundle}")
        return {}

    default_home = Path.home() / ".local" / "share" / "agc"
    home_expr = (
        '"${AGC_HOME:-$HOME/.local/share/agc}"'
        if agc_home == default_home
        else shlex.quote(str(agc_home.resolve()))
    )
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
    studio_cmd_ref = (
        '"$HOME/.local/bin/agc-studio"'
        if bin_dir == default_bin
        else shlex.quote(str((bin_dir / "agc-studio").resolve()))
    )
    command_script = (
        "#!/bin/zsh\n"
        "set -euo pipefail\n"
        f'exec {studio_cmd_ref} --window "$@"\n'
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
        f'exec {studio_cmd_ref} --window "$@"\n'
    )
    stage_bundle = app_bundle.parent / f".AGC Studio.app.stage-{tx['tx_id']}-{uuid.uuid4().hex[:6]}"
    app_bundle.parent.mkdir(parents=True, exist_ok=True)
    _add_owned_temp_path(tx, stage_bundle)
    _atomic_write_text(stage_bundle / "Contents" / "Info.plist", plist_body)
    _atomic_write_text(
        stage_bundle / "Contents" / "MacOS" / "agc-studio-launcher",
        launcher_script,
        mode=0o755,
    )
    if app_bundle.is_dir() and not app_bundle.is_symlink():
        _atomic_swap_dirs(stage_bundle, app_bundle)
    else:
        os.replace(stage_bundle, app_bundle)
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
        not isinstance(manifest.get("pinned_merge_commit"), str)
        or manifest.get("pinned_merge_commit") != expected_commit
        or manifest.get("pinned_commit") != expected_commit
        or not _COMMIT_SHA_RE.match(expected_commit)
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


def _validate_commit_sha(val: Any, label: str, required_reason: str = "RELEASE_COMMIT_REQUIRED") -> str:
    if val is None or (isinstance(val, str) and not val.strip()):
        raise ReleaseError(required_reason, f"{label} missing pinned commit SHA.")
    if not isinstance(val, str) or not _COMMIT_SHA_RE.match(val.strip()):
        raise ReleaseError(
            "RELEASE_IDENTITY_MISMATCH",
            f"{label} has invalid commit SHA {val!r} (expected 7-40 hex chars).",
        )
    return val.strip()


def _validate_release_identity(
    data: dict[str, Any],
    source_label: str,
    release_dir: Path,
    *,
    allow_missing_commit: bool = False,
) -> tuple[str, str | None]:
    resolved_dir = release_dir.resolve()
    sym = data.get("stable_release_symlink")
    sym_target = sym.get("target") if isinstance(sym, dict) else None
    if not isinstance(sym_target, str) or not sym_target.strip():
        raise ReleaseError(
            "RELEASE_IDENTITY_MISMATCH",
            f"{source_label} missing stable_release_symlink.target.",
        )
    try:
        if not (_same_existing_dir(Path(sym_target), resolved_dir) or Path(sym_target).resolve() == resolved_dir):
            raise ReleaseError(
                "RELEASE_IDENTITY_MISMATCH",
                f"{source_label} targets {sym_target!r}, expected {resolved_dir}.",
            )
    except OSError as exc:
        raise ReleaseError("RELEASE_IDENTITY_MISMATCH", f"Invalid symlink target in {source_label}: {exc}") from exc

    ver_val = data.get("installed_version")
    if not isinstance(ver_val, str) or not ver_val.strip():
        raise ReleaseError("RELEASE_IDENTITY_MISMATCH", f"{source_label} missing installed_version.")
    ver_str = ver_val.strip()
    ver_py = _read_release_version(resolved_dir, "")
    if ver_py and ver_str != ver_py:
        raise ReleaseError(
            "RELEASE_IDENTITY_MISMATCH",
            f"{source_label} installed_version {ver_str!r} != release version.py {ver_py!r}.",
        )

    mc_present = "pinned_merge_commit" in data and data.get("pinned_merge_commit") is not None
    pc_present = "pinned_commit" in data and data.get("pinned_commit") is not None
    if not mc_present and not pc_present:
        if allow_missing_commit:
            return ver_str, None
        raise ReleaseError("RELEASE_COMMIT_REQUIRED", f"{source_label} missing pinned commit SHA.")
    mc_str = _validate_commit_sha(data.get("pinned_merge_commit"), f"{source_label}.pinned_merge_commit") if mc_present else None
    pc_str = _validate_commit_sha(data.get("pinned_commit"), f"{source_label}.pinned_commit") if pc_present else None
    if mc_str and pc_str and mc_str.lower() != pc_str.lower():
        raise ReleaseError(
            "RELEASE_IDENTITY_MISMATCH",
            f"{source_label} has conflicting commits ({mc_str!r} vs {pc_str!r}).",
        )
    chosen = mc_str or pc_str
    assert chosen is not None
    return ver_str, chosen


def _manifest_targets_release(data: dict[str, Any], resolved_dir: Path) -> bool:
    sym = data.get("stable_release_symlink")
    sym_target = sym.get("target") if isinstance(sym, dict) else None
    if not isinstance(sym_target, str) or not sym_target.strip():
        return False
    try:
        return _same_existing_dir(Path(sym_target), resolved_dir) or Path(sym_target).resolve() == resolved_dir
    except OSError:
        return False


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
        validated_arg_commit = (
            _validate_commit_sha(commit, "explicit --commit", required_reason="RELEASE_IDENTITY_MISMATCH")
            if commit is not None
            else None
        )

        existing_ver: str | None = None
        existing_commit: str | None = None
        if snap_path.is_file():
            existing_snap = _read_json_dict(snap_path)
            existing_ver, existing_commit = _validate_release_identity(existing_snap, str(snap_path), resolved_dir)

        live_ver: str | None = None
        live_commit: str | None = None
        live_manifest = agc_home / "INSTALL_MANIFEST.json"
        if live_manifest.is_file() and live_manifest.resolve() != src.resolve():
            live_data = _read_json_dict(live_manifest)
            if _manifest_targets_release(live_data, resolved_dir):
                live_ver, live_commit = _validate_release_identity(
                    live_data, str(live_manifest), resolved_dir, allow_missing_commit=True
                )

        data_ver: str | None = None
        data_commit: str | None = None
        target_matches_release = _manifest_targets_release(data, resolved_dir)
        if target_matches_release or not explicit_seed:
            data_ver, data_commit = _validate_release_identity(
                data, str(src), resolved_dir, allow_missing_commit=(validated_arg_commit is not None)
            )
        else:
            data.pop("agent_verification_records", None)

        ver_candidates = [v for v in (ver_py or None, version, data_ver, existing_ver, live_ver) if v]
        if len(set(ver_candidates)) > 1:
            raise ReleaseError(
                "RELEASE_IDENTITY_MISMATCH",
                f"Conflicting same-target versions for {release}: {sorted(set(ver_candidates))}.",
            )
        commit_candidates = [c for c in (validated_arg_commit, data_commit, existing_commit, live_commit) if c]
        if len({c.lower() for c in commit_candidates}) > 1:
            raise ReleaseError(
                "RELEASE_IDENTITY_MISMATCH",
                f"Conflicting same-target commits for {release}: {commit_candidates}.",
            )

        snap_version = version or data_ver or existing_ver or live_ver or ver_py or release
        snap_commit = validated_arg_commit or data_commit or existing_commit or live_commit
        assert snap_commit is not None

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
        _resolve_or_block_pending_transactions(agc_home)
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
        arg_commit = _validate_commit_sha(commit, "explicit --commit") if commit is not None else None

        snap_ver: str | None = None
        snap_commit: str | None = None
        if snap_path.is_file():
            target_snap = _read_json_dict(snap_path)
            snap_ver, snap_commit = _validate_release_identity(target_snap, str(snap_path), resolved_dir)

        same_release = bool(base) and _manifest_targets_release(base, resolved_dir)
        base_ver: str | None = None
        base_commit: str | None = None
        if same_release:
            base_ver, base_commit = _validate_release_identity(
                base, str(manifest_path), resolved_dir, allow_missing_commit=(arg_commit is not None or snap_commit is not None)
            )

        ver_candidates = [v for v in (ver_py or None, version, snap_ver, base_ver) if v]
        if len(set(ver_candidates)) > 1:
            raise ReleaseError(
                "RELEASE_IDENTITY_MISMATCH",
                f"Conflicting same-target versions for {release}: {sorted(set(ver_candidates))}.",
            )
        commit_candidates = [c for c in (arg_commit, snap_commit, base_commit) if c]
        if len({c.lower() for c in commit_candidates}) > 1:
            raise ReleaseError(
                "RELEASE_IDENTITY_MISMATCH",
                f"Conflicting same-target commits for {release}: {commit_candidates}.",
            )

        target_commit = arg_commit or snap_commit or base_commit
        if not target_commit:
            raise ReleaseError(
                "RELEASE_COMMIT_REQUIRED",
                f"Target release {release} requires explicit --commit <sha> when activating a different release.",
            )
        target_commit = _validate_commit_sha(target_commit, f"target release {release}")
        resolved_ver = version or snap_ver or ver_py or base_ver or release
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
            launchers = _sync_launchers(resolved_dir, agc_home, bin_dir, app_dir, tx)
            updated["studio_launchers"] = launchers
            _atomic_symlink(resolved_dir, cur_link)
            _atomic_write_json(snap_path, updated)
            _atomic_write_json(manifest_path, updated)
            verified = _verify_release_state(agc_home, resolved_dir, bin_dir, app_dir, resolved_ver, target_commit)
            _mark_tx_committed(tx)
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
        _resolve_or_block_pending_transactions(agc_home)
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
        snap_ver, snap_commit = _validate_release_identity(snap, snap_source, resolved_dir)
        assert snap_commit is not None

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
            launchers = _sync_launchers(resolved_dir, agc_home, bin_dir, app_dir, tx)
            restored["studio_launchers"] = launchers
            _atomic_symlink(resolved_dir, agc_home / "current")
            _atomic_write_json(manifest_path, restored)
            verified = _verify_release_state(agc_home, resolved_dir, bin_dir, app_dir, snap_ver, snap_commit)
            _mark_tx_committed(tx)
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


def _require_abs_path(raw: Any, label: str) -> Path:
    if not isinstance(raw, str) or not raw.strip():
        raise ReleaseError("INVALID_RECOVERY_TX", f"Missing {label} in tx_meta.json")
    p = Path(raw)
    if not p.is_absolute():
        raise ReleaseError("INVALID_RECOVERY_TX", f"{label} in tx_meta.json must be absolute: {raw!r}")
    return p


def _load_and_validate_tx_dir(agc_home: Path, chosen_tx_dir: Path) -> tuple[str, dict[str, Any]]:
    _ensure_not_symlink(agc_home)
    home_res = agc_home.resolve()
    _ensure_not_symlink(chosen_tx_dir, "INVALID_RECOVERY_TX")
    if (
        not chosen_tx_dir.is_dir()
        or chosen_tx_dir.parent.resolve() != home_res
        or not chosen_tx_dir.name.startswith(".release-tx-")
    ):
        raise ReleaseError("INVALID_RECOVERY_TX", f"Invalid recovery transaction dir: {chosen_tx_dir}")
    dir_tx_id = chosen_tx_dir.name.removeprefix(".release-tx-")
    if not _TX_ID_RE.match(dir_tx_id):
        raise ReleaseError("INVALID_RECOVERY_TX", f"Invalid transaction id in dir name: {chosen_tx_dir.name!r}")

    meta_path = chosen_tx_dir / "tx_meta.json"
    if not meta_path.is_file() or meta_path.is_symlink():
        raise ReleaseError("INVALID_RECOVERY_TX", f"Missing tx_meta.json under {chosen_tx_dir}")
    meta = _read_json_dict(meta_path)
    if meta.get("schema_version") != 1:
        raise ReleaseError("INVALID_RECOVERY_TX", f"Unsupported tx_meta.json schema in {meta_path}")
    if meta.get("tx_id") != dir_tx_id:
        raise ReleaseError("INVALID_RECOVERY_TX", f"tx_meta.json tx_id {meta.get('tx_id')!r} != {dir_tx_id!r}")
    tx_state = meta.get("state")
    if tx_state not in ("pending", "committed"):
        raise ReleaseError("INVALID_RECOVERY_TX", f"Invalid transaction state in {meta_path}: {tx_state!r}")

    meta_home = _require_abs_path(meta.get("agc_home"), "agc_home")
    _ensure_not_symlink(meta_home)
    if meta_home.resolve() != home_res and not _same_existing_dir(meta_home, agc_home):
        raise ReleaseError("INVALID_RECOVERY_TX", f"Transaction agc_home {meta_home} != {agc_home}")

    bin_dir = _require_abs_path(meta.get("bin_dir"), "bin_dir")
    app_dir = _require_abs_path(meta.get("app_dir"), "app_dir")
    app_bundle = _require_abs_path(meta.get("app_bundle"), "app_bundle")
    protected_roots, enclose_roots, case_ins = _protected_and_enclose_roots(home_res)
    for p in (bin_dir, app_dir):
        _ensure_not_symlink(p)
        _check_not_protected_target(p, protected_roots, case_insensitive=case_ins, check_encloses=True)
    if app_bundle != app_dir / "AGC Studio.app":
        raise ReleaseError("INVALID_RECOVERY_TX", f"Unexpected app_bundle in tx_meta.json: {app_bundle}")
    _ensure_not_symlink(app_bundle, "UNRECOGNIZED_APP_BUNDLE")
    _check_not_protected_target(
        app_bundle, protected_roots, case_insensitive=case_ins, check_encloses=True, enclose_roots=enclose_roots
    )

    tx_res = chosen_tx_dir.resolve()
    raw_snap = meta.get("snap_path")
    snap_path: Path | None = None
    if raw_snap is not None:
        snap_path = _require_abs_path(raw_snap, "snap_path")
        _ensure_not_symlink(snap_path, "PROTECTED_PATH_VIOLATION")
        if snap_path.resolve().parent != (home_res / "manifests").resolve():
            raise ReleaseError("INVALID_RECOVERY_TX", f"Invalid snapshot path in tx_meta.json: {snap_path}")

    raw_owned = meta.get("owned_temp_paths", [])
    if not isinstance(raw_owned, list):
        raise ReleaseError("INVALID_RECOVERY_TX", "owned_temp_paths in tx_meta.json must be a list.")
    allowed_prefixes = _allowed_temp_prefixes(dir_tx_id)
    owned_temps: list[str] = []
    app_dir_res = app_dir.resolve()
    for raw_t in raw_owned:
        tp = _require_abs_path(raw_t, "owned_temp_path")
        _ensure_not_symlink(tp, "INVALID_RECOVERY_TX")
        if tp.parent.resolve() != app_dir_res or not any(tp.name.startswith(pref) for pref in allowed_prefixes):
            raise ReleaseError("INVALID_RECOVERY_TX", f"Invalid temp path in tx_meta.json: {tp}")
        _check_not_protected_target(
            tp, protected_roots, case_insensitive=case_ins, check_encloses=True, enclose_roots=enclose_roots
        )
        owned_temps.append(str(tp))

    raw_had_bundle = meta.get("had_bundle")
    if not isinstance(raw_had_bundle, bool):
        raise ReleaseError("INVALID_RECOVERY_TX", "had_bundle in tx_meta.json must be a boolean.")
    had_bundle = raw_had_bundle
    raw_bkp_bundle = meta.get("backup_bundle")
    backup_bundle: Path | None = None
    if raw_bkp_bundle is not None:
        backup_bundle = _require_abs_path(raw_bkp_bundle, "backup_bundle")
        _ensure_not_symlink(backup_bundle, "INVALID_RECOVERY_TX")
        if not _is_within(backup_bundle.resolve(), tx_res, case_insensitive=case_ins):
            raise ReleaseError("INVALID_RECOVERY_TX", f"Backup bundle escaped tx_dir: {backup_bundle}")

    reconstructed_items: dict[str, Any] = {}
    if tx_state == "pending":
        if app_bundle.is_symlink() or app_bundle.exists():
            _validate_app_bundle_paths(
                app_bundle, protected_roots, case_insensitive=case_ins, enclose_roots=enclose_roots
            )
        if had_bundle:
            if backup_bundle is None or not backup_bundle.is_dir() or backup_bundle.is_symlink():
                raise ReleaseError("INVALID_RECOVERY_TX", f"Missing backup bundle in tx_meta.json: {backup_bundle}")
            _validate_app_bundle_paths(
                backup_bundle, protected_roots, case_insensitive=case_ins, enclose_roots=enclose_roots
            )

        items = meta.get("items")
        if not isinstance(items, dict):
            raise ReleaseError("INVALID_RECOVERY_TX", "tx_meta.json missing items mapping.")
        expected_targets = {
            "current": home_res / "current",
            "manifest": home_res / "INSTALL_MANIFEST.json",
            "agc": bin_dir.resolve() / "agc",
            "agc_studio": bin_dir.resolve() / "agc-studio",
            "command": home_res / "AGC Studio.command",
        }
        if snap_path is not None:
            expected_targets["snapshot"] = snap_path
        else:
            if items.get("snapshot") is not None:
                raise ReleaseError("INVALID_RECOVERY_TX", "Unexpected snapshot item when snap_path is null.")

        files_res = (tx_res / "files").resolve()
        for k in ("current", "manifest", "agc", "agc_studio", "command", "snapshot"):
            st = items.get(k)
            if st is None:
                if k in expected_targets:
                    raise ReleaseError("INVALID_RECOVERY_TX", f"Missing item state for {k} in tx_meta.json")
                reconstructed_items[k] = None
                continue
            if not isinstance(st, dict):
                raise ReleaseError("INVALID_RECOVERY_TX", f"Invalid item state for {k} in tx_meta.json")
            kind = st.get("kind")
            if kind not in _VALID_ITEM_KINDS:
                raise ReleaseError("INVALID_RECOVERY_TX", f"Unsupported item kind for {k}: {kind!r}")
            item_path = _require_abs_path(st.get("path"), f"items.{k}.path")
            if item_path != expected_targets[k]:
                raise ReleaseError("INVALID_RECOVERY_TX", f"Item {k} path mismatch in tx_meta.json")
            if k != "current" and item_path.is_dir() and not item_path.is_symlink():
                raise ReleaseError("INVALID_RECOVERY_TX", f"Refusing recovery over unexpected directory at {item_path}")
            if k == "current":
                if kind == "file" or (item_path.is_dir() and not item_path.is_symlink()):
                    raise ReleaseError("INVALID_RECOVERY_TX", f"Invalid current state/destination at {item_path}")
            bkp_f = st.get("backup_file")
            sym_t = st.get("symlink_target")
            mode_val = st.get("mode")
            if kind == "file":
                bkp_p = _require_abs_path(bkp_f, f"items.{k}.backup_file")
                _ensure_not_symlink(bkp_p, "INVALID_RECOVERY_TX")
                if bkp_p.parent.resolve() != files_res or not bkp_p.is_file():
                    raise ReleaseError("INVALID_RECOVERY_TX", f"Missing or invalid backup file for {k}: {bkp_p}")
                if mode_val is not None and (isinstance(mode_val, bool) or not isinstance(mode_val, int) or not (0 <= mode_val <= 0o777)):
                    raise ReleaseError("INVALID_RECOVERY_TX", f"Invalid file mode for {k}: {mode_val!r}")
            elif kind == "symlink":
                if not isinstance(sym_t, str) or not sym_t:
                    raise ReleaseError("INVALID_RECOVERY_TX", f"Invalid symlink_target for {k}: {sym_t!r}")
            else:  # absent
                if bkp_f is not None or sym_t is not None:
                    raise ReleaseError("INVALID_RECOVERY_TX", f"Absent item {k} must not include backup_file or symlink_target")
            reconstructed_items[k] = dict(st)

    tx: dict[str, Any] = {
        "tx_id": dir_tx_id,
        "state": tx_state,
        "tx_dir": chosen_tx_dir,
        "had_bundle": had_bundle,
        "backup_bundle": backup_bundle,
        "owned_temp_paths": owned_temps,
        "snap_path": snap_path,
        "agc_home": home_res,
        "bin_dir": bin_dir.resolve(),
        "app_dir": app_dir_res,
        "app_bundle": app_bundle,
        **reconstructed_items,
    }
    return str(tx_state), tx


def _resolve_or_block_pending_transactions(agc_home: Path) -> None:
    if not agc_home.exists():
        return
    _ensure_not_symlink(agc_home)
    for cand in sorted(agc_home.iterdir()):
        if not cand.name.startswith(".release-tx-"):
            continue
        if cand.is_symlink() or not cand.is_dir():
            raise ReleaseError(
                "PENDING_TRANSACTION_EXISTS",
                f"Invalid pending release transaction artifact at {cand}; inspect and clean before continuing.",
            )
        try:
            tx_state, tx = _load_and_validate_tx_dir(agc_home, cand)
        except ReleaseError as exc:
            raise ReleaseError(
                "PENDING_TRANSACTION_EXISTS",
                f"Unresolved transaction journal at {cand} ({exc.reason}: {exc.detail}); run 'agc-release.py recover' first.",
            ) from exc
        if tx_state == "committed":
            _cleanup_tx_state(tx)
        else:
            raise ReleaseError(
                "PENDING_TRANSACTION_EXISTS",
                f"Pending incomplete transaction journal at {cand}; run 'agc-release.py recover' before mutating releases.",
            )


def recover_tx(agc_home: Path, tx_dir: Path | None = None) -> dict[str, Any]:
    """Recover an incomplete release transaction strictly from persisted disk metadata."""
    with _acquire_release_lock(agc_home):
        _ensure_not_symlink(agc_home)
        home_res = agc_home.resolve()
        if tx_dir is not None:
            chosen_tx_dir = tx_dir
        else:
            cands = sorted(p for p in agc_home.iterdir() if p.name.startswith(".release-tx-"))
            if not cands:
                raise ReleaseError("NO_PENDING_TRANSACTION", f"No pending .release-tx-* directory under {agc_home}")
            if len(cands) > 1:
                raise ReleaseError(
                    "AMBIGUOUS_PENDING_TRANSACTIONS",
                    f"Multiple pending transactions under {agc_home}; pass --tx-dir explicitly.",
                )
            chosen_tx_dir = cands[0]

        tx_state, tx = _load_and_validate_tx_dir(agc_home, chosen_tx_dir)
        if tx_state == "committed":
            _cleanup_tx_state(tx)
            return {
                "status": "CLEANED_COMMITTED_TX",
                "tx_dir": str(chosen_tx_dir),
                "agc_home": str(home_res),
                "app_dir": str(tx["app_dir"]),
            }

        rec_errs = _restore_tx_state(tx)
        if rec_errs:
            raise ReleaseError(
                "RELEASE_RECOVERY_INCOMPLETE",
                f"Disk recovery hit errors (backup kept at {chosen_tx_dir}): {rec_errs}",
            )
        _cleanup_tx_state(tx)
        return {
            "status": "RECOVERED",
            "tx_dir": str(chosen_tx_dir),
            "agc_home": str(home_res),
            "app_dir": str(tx["app_dir"]),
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

    p_rec = sub.add_parser("recover", help="Recover an incomplete release transaction from disk backups.")
    p_rec.add_argument("--tx-dir", type=Path)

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
        elif args.cmd == "rollback":
            out = rollback_release(agc_home, bin_dir, app_dir, args.to)
        else:
            out = recover_tx(agc_home, args.tx_dir.expanduser() if args.tx_dir else None)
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
