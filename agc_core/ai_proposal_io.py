"""Dir-fd O_NOFOLLOW filesystem IO, backup, atomic write, and safe rollback helpers for AI proposals."""
from __future__ import annotations

from datetime import datetime, timezone
import errno
import os
from pathlib import Path
import stat
from typing import Any

from .config_adapter import _atomic_write_json, _sha256_bytes
from .resolver import AgcBlockedError

DIR_FLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | os.O_NOFOLLOW


def check_no_symlink_components(root_res: Path, rel: Path) -> None:
    """Reject any symlink component inside a trusted root path."""
    cur = root_res
    for part in rel.parts:
        cur = cur / part
        if os.path.islink(cur):
            raise AgcBlockedError("UNSAFE_SYMLINK", code=1, path=str(cur))


def match_trusted_root(path_str: str, trusted_roots: dict[str, Path]) -> tuple[Path, Path]:
    """Map target_path strictly into a trusted root without symlinks or traversal."""
    if not isinstance(path_str, str) or not path_str.strip() or "\x00" in path_str:
        raise AgcBlockedError("PATH_TRAVERSAL_BLOCKED", code=1, detail="Invalid target_path.")
    if not trusted_roots:
        raise AgcBlockedError("PATH_TRAVERSAL_BLOCKED", code=1, detail="No trusted roots configured.")
    cand = Path(path_str.strip())
    if ".." in cand.parts:
        raise AgcBlockedError("PATH_TRAVERSAL_BLOCKED", code=1, path=path_str)
    if cand.is_absolute():
        for root in trusted_roots.values():
            root_res = root.resolve()
            if cand.is_relative_to(root_res):
                rel = cand.relative_to(root_res)
                check_no_symlink_components(root_res, rel)
                return root_res, rel
        raise AgcBlockedError("PATH_TRAVERSAL_BLOCKED", code=1, detail="Path escapes trusted roots.")
    for root in trusted_roots.values():
        root_res = root.resolve()
        if (root_res / cand).exists() or (root_res / cand).is_symlink():
            check_no_symlink_components(root_res, cand)
            return root_res, cand
    root_res = next(iter(trusted_roots.values())).resolve()
    check_no_symlink_components(root_res, cand)
    return root_res, cand


def open_parent_dirfd(root_res: Path, rel: Path, *, create: bool) -> int:
    """Walk/create parent directories strictly via dir_fd + O_NOFOLLOW."""
    fd = os.open(str(root_res), DIR_FLAGS)
    try:
        for part in rel.parent.parts:
            try:
                nxt = os.open(part, DIR_FLAGS, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    os.close(fd)
                    return -1
                os.mkdir(part, 0o755, dir_fd=fd)
                nxt = os.open(part, DIR_FLAGS, dir_fd=fd)
            except OSError as exc:
                code = "UNSAFE_SYMLINK" if exc.errno in {errno.ELOOP, errno.ENOTDIR} else "IO_ERROR"
                raise AgcBlockedError(code, code=1, detail=str(exc)) from exc
            os.close(fd)
            fd = nxt
        return fd
    except Exception:
        os.close(fd)
        raise


def read_leaf_nofollow(parent_fd: int, leaf: str) -> tuple[bytes | None, os.stat_result | None]:
    """Read a regular file leaf via parent_fd + O_NOFOLLOW (None if absent)."""
    if parent_fd < 0:
        return None, None
    try:
        lfd = os.open(leaf, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent_fd)
    except FileNotFoundError:
        return None, None
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise AgcBlockedError("UNSAFE_SYMLINK", code=1, path=leaf) from exc
        raise AgcBlockedError("IO_ERROR", code=1, detail=str(exc)) from exc
    try:
        st = os.fstat(lfd)
        if stat.S_ISDIR(st.st_mode):
            raise AgcBlockedError("TARGET_IS_DIRECTORY", code=2, path=leaf)
        if not stat.S_ISREG(st.st_mode):
            raise AgcBlockedError("FORBIDDEN_TARGET_FILE", code=1, path=leaf)
        with os.fdopen(lfd, "rb") as fh:
            return fh.read(), st
    except Exception:
        try:
            os.close(lfd)
        except OSError:
            pass
        raise


def backup_dir_ready(lib_dir: Path | None, backup_dir: Path | None) -> bool:
    """Return True when backup directory root (or closest existing ancestor) is non-symlink dir."""
    base = Path(backup_dir) if backup_dir else (Path(lib_dir) / ".agc-backups" / "ai-proposals" if lib_dir else None)
    if base is None:
        return False
    cur = base
    while cur != cur.parent:
        if os.path.islink(cur):
            return False
        if cur.exists():
            return cur.is_dir()
        cur = cur.parent
    return True


def write_backup(b_dir: Path, before_bytes: bytes | None, res: dict[str, Any], bid: str) -> None:
    """Write atomic backup snapshot (original.bak if existed + meta.json)."""
    b_dir.mkdir(parents=True, exist_ok=True)
    if before_bytes is not None:
        bf = b_dir / "original.bak"
        fd = os.open(str(bf), os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(before_bytes)
            fh.flush()
            os.fsync(fh.fileno())
    _atomic_write_json(b_dir / "meta.json", {
        "backup_id": bid, "existed": before_bytes is not None, "target_path": res["target_path"],
        "before_sha256": res["before_sha256"], "after_sha256": res["after_sha256"],
        "created_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
    })


def _unlink_if_same_inode(pfd: int, leaf: str, expected_id: tuple[int, int]) -> None:
    try:
        st = os.stat(leaf, dir_fd=pfd, follow_symlinks=False)
    except FileNotFoundError:
        return
    except OSError:
        return
    if (st.st_dev, st.st_ino) != expected_id:
        raise AgcBlockedError("ROLLBACK_CONFLICT", code=1, detail="Absent target replaced during write cleanup.")
    os.unlink(leaf, dir_fd=pfd)


def write_dirfd_atomic(
    pfd: int, leaf: str, after_bytes: bytes, before_bytes: bytes | None, before_sha: str | None,
) -> tuple[int, int]:
    """Atomic O_EXCL create (absent target with partial cleanup) or temp+SHA-recheck+replace."""
    if before_bytes is None:
        try:
            fd = os.open(leaf, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o644, dir_fd=pfd)
        except FileExistsError as exc:
            raise AgcBlockedError("TARGET_ALREADY_EXISTS", code=1, detail="Absent target was created concurrently.") from exc
        st = os.fstat(fd)
        created_id = (st.st_dev, st.st_ino)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(after_bytes)
                fh.flush()
                os.fsync(fh.fileno())
            return created_id
        except Exception:
            _unlink_if_same_inode(pfd, leaf, created_id)
            raise
    tmp_name = f".agc-tmp-{os.getpid()}-{os.urandom(6).hex()}"
    tfd = os.open(tmp_name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o644, dir_fd=pfd)
    try:
        with os.fdopen(tfd, "wb") as fh:
            fh.write(after_bytes)
            fh.flush()
            os.fsync(fh.fileno())
            st = os.fstat(fh.fileno())
        live_now, _ = read_leaf_nofollow(pfd, leaf)
        if (_sha256_bytes(live_now) if live_now is not None else None) != before_sha:
            raise AgcBlockedError("STALE_TARGET", code=1, detail="Target changed concurrently before replace.")
        os.replace(tmp_name, leaf, src_dir_fd=pfd, dst_dir_fd=pfd)
        return st.st_dev, st.st_ino
    except Exception:
        try:
            os.unlink(tmp_name, dir_fd=pfd)
        except OSError:
            pass
        raise


def rollback_proposal_write(
    pfd: int, leaf: str, *, existed: bool, written_id: tuple[int, int],
    after_sha: str, before_bytes: bytes | None, backup_dir: Path,
) -> None:
    """Safely roll back a written proposal without clobbering concurrent external writes."""
    live, st = read_leaf_nofollow(pfd, leaf)
    if live is None or st is None:
        return
    if not existed:
        if (st.st_dev, st.st_ino) != written_id:
            raise AgcBlockedError("ROLLBACK_CONFLICT", code=1, backup_path=str(backup_dir))
        os.unlink(leaf, dir_fd=pfd)
        return
    if _sha256_bytes(live) != after_sha or before_bytes is None:
        raise AgcBlockedError("ROLLBACK_CONFLICT", code=1, backup_path=str(backup_dir))
    write_dirfd_atomic(pfd, leaf, before_bytes, live, after_sha)
