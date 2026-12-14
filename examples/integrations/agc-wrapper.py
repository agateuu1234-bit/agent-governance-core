#!/usr/bin/env -S python3 -P
"""Default-configured CLI wrapper for installed AGC releases.

Resolves default ``--library`` and ``--source-root`` values from
``$AGC_HOME/INSTALL_MANIFEST.json`` (defaulting ``AGC_HOME`` to
``~/.local/share/agc``) when the caller omits ``--library``. Explicit
``--library`` invocations pass through unmodified so custom/isolated test
libraries and explicit callers retain identical behavior.

The ``-P`` flag prevents Python from prepending the script/CWD directory to
``sys.path`` so CWD/sibling packages never shadow ``agc_core``.
"""
from __future__ import annotations

import errno
import json
import os
from pathlib import Path
import stat
import sys
from typing import Any

_SUBCOMMANDS = frozenset({"resolve", "load", "discover", "skill", "adapter"})
_PASSTHROUGH_SUBCOMMANDS = frozenset({"trace", "analyze"})
_MISSING_PATH_ERRNOS = frozenset({errno.ENOENT, errno.ENOTDIR})
PERMISSION_DENIED_HINT = (
    "Access blocked by OS/sandbox permissions (not missing installation files). "
    "Either add read-only read_file(<abs_path>) rules for AGC_HOME and declared "
    "read_only_source_roots in your agent sandbox settings, or retry this single "
    "read-only AGC command once with native user/sandbox approval."
)


class WrapperConfigError(RuntimeError):
    """Fail-closed installation/manifest configuration error."""

    def __init__(
        self,
        reason: str,
        detail: str,
        *,
        path: str | None = None,
        hint: str | None = None,
    ) -> None:
        super().__init__(detail)
        self.reason = reason
        self.detail = detail
        self.path = path
        self.hint = hint


def _is_permission_error(exc: BaseException) -> bool:
    return isinstance(exc, PermissionError) or (
        isinstance(exc, OSError) and exc.errno in {errno.EPERM, errno.EACCES}
    )


def _permission_denied_error(path: Path, exc: BaseException) -> WrapperConfigError:
    return WrapperConfigError(
        "PERMISSION_DENIED",
        f"Permission denied accessing {path}: {exc}",
        path=str(path),
        hint=PERMISSION_DENIED_HINT,
    )


def _io_error(path: Path, exc: BaseException) -> WrapperConfigError:
    return WrapperConfigError(
        "IO_ERROR",
        f"I/O error accessing {path}: {exc}",
        path=str(path),
    )


def _stat_path(path: Path) -> os.stat_result | None:
    try:
        return os.stat(path)
    except OSError as exc:
        if _is_permission_error(exc):
            raise _permission_denied_error(path, exc) from exc
        if exc.errno in _MISSING_PATH_ERRNOS:
            return None
        raise _io_error(path, exc) from exc


def _ensure_readable_file(path: Path, missing_reason: str, missing_detail: str) -> None:
    st = _stat_path(path)
    if st is None or not stat.S_ISREG(st.st_mode):
        raise WrapperConfigError(missing_reason, missing_detail, path=str(path))


def _ensure_readable_dir(path: Path, missing_reason: str, missing_detail: str) -> None:
    st = _stat_path(path)
    if st is None or not stat.S_ISDIR(st.st_mode):
        raise WrapperConfigError(missing_reason, missing_detail, path=str(path))


def default_agc_home() -> Path:
    env_home = os.environ.get("AGC_HOME")
    if env_home:
        return Path(env_home).expanduser()
    return Path.home() / ".local" / "share" / "agc"


def _inspect_top_level(argv: list[str]) -> tuple[bool, bool, bool, set[str]]:
    """Inspect flags before the first subcommand.

    Returns ``(skip_default_lib_injection, unknown_top_level, has_explicit_library, explicit_aliases)``.
    """
    if not argv:
        return True, False, False, set()
    has_explicit_library = False
    explicit_aliases: set[str] = set()
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok in {"-h", "--help"} or tok in _PASSTHROUGH_SUBCOMMANDS:
            return True, False, has_explicit_library, explicit_aliases
        if tok in _SUBCOMMANDS:
            return False, False, has_explicit_library, explicit_aliases
        if tok == "--library":
            has_explicit_library = True
            if i + 1 >= len(argv):
                return False, False, True, explicit_aliases
            i += 2
            continue
        if tok.startswith("--library="):
            has_explicit_library = True
            i += 1
            continue
        if tok == "--source-root":
            if i + 1 >= len(argv):
                return False, True, has_explicit_library, explicit_aliases
            val = argv[i + 1]
            if "=" in val:
                explicit_aliases.add(val.split("=", 1)[0])
            i += 2
            continue
        if tok.startswith("--source-root="):
            val = tok[len("--source-root="):]
            if "=" in val:
                explicit_aliases.add(val.split("=", 1)[0])
            i += 1
            continue
        if tok == "--profile":
            if i + 1 >= len(argv):
                return False, True, has_explicit_library, explicit_aliases
            i += 2
            continue
        if tok.startswith("--profile="):
            i += 1
            continue
        return False, True, has_explicit_library, explicit_aliases
    return False, False, has_explicit_library, explicit_aliases


def _load_install_defaults(agc_home: Path) -> tuple[Path, dict[str, str]]:
    manifest_path = agc_home / "INSTALL_MANIFEST.json"
    _ensure_readable_file(
        manifest_path,
        "MISSING_INSTALL_MANIFEST",
        f"AGC install manifest not found: {manifest_path}",
    )
    try:
        raw: Any = json.loads(manifest_path.read_text(encoding="utf-8"))
    except PermissionError as exc:
        raise _permission_denied_error(manifest_path, exc) from exc
    except OSError as exc:
        if _is_permission_error(exc):
            raise _permission_denied_error(manifest_path, exc) from exc
        raise _io_error(manifest_path, exc) from exc
    except ValueError as exc:
        raise WrapperConfigError(
            "INVALID_INSTALL_MANIFEST",
            f"Failed to parse {manifest_path}: {exc}",
        ) from exc
    if not isinstance(raw, dict):
        raise WrapperConfigError(
            "INVALID_INSTALL_MANIFEST",
            f"Expected JSON object in {manifest_path}.",
        )

    lib_dir = agc_home / "library"
    _ensure_readable_dir(
        lib_dir,
        "MISSING_DEFAULT_LIBRARY",
        f"Central library directory missing: {lib_dir}",
    )

    raw_roots = raw.get("read_only_source_roots", {})
    if not isinstance(raw_roots, dict):
        raise WrapperConfigError(
            "INVALID_INSTALL_MANIFEST",
            "Manifest field 'read_only_source_roots' must be a mapping.",
        )
    roots: dict[str, str] = {}
    for alias, root_path in raw_roots.items():
        if not isinstance(alias, str) or not alias.strip() or not isinstance(root_path, str) or not root_path.strip():
            raise WrapperConfigError(
                "INVALID_INSTALL_MANIFEST",
                "Manifest 'read_only_source_roots' entries must be non-empty strings.",
            )
        roots[alias] = root_path
    return lib_dir, roots


def resolve_wrapper_argv(argv: list[str], agc_home: Path) -> list[str]:
    """Return effective CLI argv with install defaults prepended when ``--library`` is omitted."""
    wants_help, unknown_top, has_explicit_lib, explicit_aliases = _inspect_top_level(argv)
    if wants_help or unknown_top or has_explicit_lib:
        return list(argv)

    lib_dir, roots = _load_install_defaults(agc_home)
    injected: list[str] = ["--library", str(lib_dir)]
    for alias, root_path in sorted(roots.items()):
        if alias not in explicit_aliases:
            injected.extend(["--source-root", f"{alias}={root_path}"])
    injected.extend(argv)
    return injected


def _emit_blocked(reason: str, detail: str, **extra: Any) -> int:
    payload: dict[str, Any] = {
        "status": "BLOCKED",
        "reason": reason,
        "detail": detail,
        "is_authorization_or_pass": False,
    }
    for key, value in extra.items():
        if value is not None:
            payload[key] = value
    print(json.dumps(payload, indent=2))
    return 1


def main(argv: list[str] | None = None, agc_home: Path | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    home = (agc_home or default_agc_home()).expanduser()
    try:
        effective = resolve_wrapper_argv(args, home)
    except WrapperConfigError as exc:
        return _emit_blocked(exc.reason, exc.detail, path=exc.path, hint=exc.hint)

    current_dir = home / "current"
    cur_core = current_dir / "agc_core"
    try:
        _ensure_readable_dir(
            cur_core,
            "MISSING_AGC_CURRENT_RELEASE",
            f"Active AGC release missing under {current_dir}",
        )
        release_str = str(current_dir.resolve())
    except WrapperConfigError as exc:
        return _emit_blocked(exc.reason, exc.detail, path=exc.path, hint=exc.hint)
    except OSError as exc:
        if _is_permission_error(exc):
            err = _permission_denied_error(current_dir, exc)
            return _emit_blocked(err.reason, err.detail, path=err.path, hint=err.hint)
        if exc.errno in _MISSING_PATH_ERRNOS:
            return _emit_blocked("MISSING_AGC_CURRENT_RELEASE", f"Active AGC release missing under {current_dir}")
        err = _io_error(current_dir, exc)
        return _emit_blocked(err.reason, err.detail, path=err.path)

    if release_str not in sys.path:
        sys.path.insert(0, release_str)

    try:
        from agc_core import cli  # noqa: WPS433
    except OSError as exc:
        if _is_permission_error(exc):
            err = _permission_denied_error(cur_core, exc)
            return _emit_blocked(err.reason, err.detail, path=err.path, hint=err.hint)
        err = _io_error(cur_core, exc)
        return _emit_blocked(err.reason, err.detail, path=err.path)

    return cli.main(effective)


if __name__ == "__main__":
    raise SystemExit(main())
