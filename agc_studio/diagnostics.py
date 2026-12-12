"""Read-only Agent Integration diagnostics, whitelisted governance doc viewer, and history collector."""
from __future__ import annotations

from collections.abc import Mapping
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import shutil
import signal
import stat
import subprocess
import time
from typing import Any, Callable

from agc_core.resolver import AgcBlockedError, load_catalog, load_lockfile, resolve_safe_path

MAX_READ_BYTES = 256 * 1024
MAX_HASH_BYTES = 2 * 1024 * 1024
GIT_TIMEOUT_S = 2.0
VER_TIMEOUT_S = 2.0
_SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def _sha256_streaming(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def inspect_path_state(path: Path, *, compute_sha256: bool = True) -> dict[str, Any]:
    """Inspect a path via os.lstat without mutating or following broken symlinks."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return {"kind": "absent", "exists": False, "path": str(path)}
    except OSError as exc:
        return {"kind": "error", "exists": False, "path": str(path), "detail": str(exc)}

    info: dict[str, Any] = {"path": str(path), "exists": True}
    if stat.S_ISLNK(st.st_mode):
        raw_target = os.readlink(path)
        info["symlink_target"] = raw_target
        if not path.exists():
            info["kind"] = "symlink_broken"
            return info
        info["kind"] = "symlink_valid"
        try:
            resolved = path.resolve()
            info["canonical_path"] = str(resolved)
            target_st = resolved.stat()
            if resolved.is_file():
                info["size_bytes"] = target_st.st_size
                if compute_sha256 and target_st.st_size <= MAX_HASH_BYTES:
                    info["sha256"] = _sha256_streaming(resolved)
        except OSError:
            pass
        return info

    if stat.S_ISDIR(st.st_mode):
        info["kind"] = "dir"
        return info

    info["kind"] = "file"
    info["size_bytes"] = st.st_size
    if compute_sha256 and st.st_size <= MAX_HASH_BYTES:
        try:
            info["sha256"] = _sha256_streaming(path)
        except OSError:
            pass
    return info


def _default_which(cmd: str) -> str | None:
    return shutil.which(cmd)


def _default_version(binary_path: str) -> str | None:
    try:
        res = subprocess.run(
            [binary_path, "--version"],
            capture_output=True,
            text=True,
            timeout=VER_TIMEOUT_S,
            check=False,
        )
        out = (res.stdout or res.stderr or "").strip().splitlines()
        return out[0][:120] if res.returncode == 0 and out else None
    except (OSError, subprocess.SubprocessError):
        return None


def _read_bounded_bytes_with_hash(
    path: Path,
    max_bytes: int = MAX_READ_BYTES,
    *,
    prefetched: tuple[Path, bytes, bool] | None = None,
) -> tuple[bytes, bool, str | None]:
    """Read at most max_bytes + 1 bytes and hash complete payloads without extra disk reads."""
    if prefetched is not None and prefetched[0] == path.resolve():
        pre_bytes, pre_eof = prefetched[1], prefetched[2]
        if pre_eof or len(pre_bytes) > max_bytes:
            data = pre_bytes[: max_bytes + 1]
        else:
            rem = (max_bytes + 1) - len(pre_bytes)
            if rem > 0:
                with path.open("rb") as fh:
                    fh.seek(len(pre_bytes))
                    tail = fh.read(rem)
                data = pre_bytes + tail
            else:
                data = pre_bytes
    else:
        with path.open("rb") as fh:
            data = fh.read(max_bytes + 1)
    truncated = len(data) > max_bytes
    chunk = data[:max_bytes]
    digest = None if truncated else hashlib.sha256(chunk).hexdigest()
    return chunk, truncated, digest


def read_bounded_text_preview_with_hash(
    path: Path,
    max_bytes: int = MAX_READ_BYTES,
    *,
    prefetched: tuple[Path, bytes, bool] | None = None,
) -> tuple[str, bool, str | None]:
    """Decode a bounded text preview while returning its completion hash."""
    chunk, truncated, digest = _read_bounded_bytes_with_hash(path, max_bytes=max_bytes, prefetched=prefetched)
    if b"\x00" in chunk:
        return "[Binary file preview omitted]", truncated, digest
    return chunk.decode("utf-8", errors="replace"), truncated, digest


def _read_text_snippet(
    path: Path,
    max_bytes: int = MAX_READ_BYTES,
    *,
    prefetched: tuple[Path, bytes, bool] | None = None,
) -> tuple[str, bool]:
    text, truncated, _ = read_bounded_text_preview_with_hash(path, max_bytes=max_bytes, prefetched=prefetched)
    return text, truncated


def read_bounded_text_preview(path: Path, max_bytes: int = MAX_READ_BYTES) -> tuple[str, bool]:
    """Read at most max_bytes + 1 bytes from path to return a safe preview and truncation flag."""
    return _read_text_snippet(path, max_bytes=max_bytes)


def _git_ro_env() -> dict[str, str]:
    env = dict(os.environ)
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env["GIT_NO_LAZY_FETCH"] = "1"
    return env


def _git_cmd(git_bin: str, repo_or_dir: Path, *args: str) -> list[str]:
    return [git_bin, "--no-lazy-fetch", "-C", str(repo_or_dir), "-c", "core.fsmonitor=false", *args]


def _resolve_git_context(path: Path) -> tuple[str, Path, str, str, str] | str | None:
    """Return (git_bin, repo_root, rel_posix, branch, commit_short), 'GIT_DIFF_SIZE_PROBE_FAILED', or None."""
    if not path.exists():
        return None
    target_dir = path if path.is_dir() else path.parent
    git_bin = "/usr/bin/git" if Path("/usr/bin/git").is_file() else "git"
    env = _git_ro_env()
    try:
        top = subprocess.run(
            _git_cmd(git_bin, target_dir, "rev-parse", "--show-toplevel"),
            capture_output=True, text=True, timeout=GIT_TIMEOUT_S, env=env, check=False,
        )
        if top.returncode != 0 or not top.stdout.strip():
            return None
        repo_root = Path(top.stdout.strip())
        branch = subprocess.run(
            _git_cmd(git_bin, repo_root, "rev-parse", "--abbrev-ref", "HEAD"),
            capture_output=True, text=True, timeout=GIT_TIMEOUT_S, env=env, check=False,
        ).stdout.strip()
        commit = subprocess.run(
            _git_cmd(git_bin, repo_root, "rev-parse", "--short", "HEAD"),
            capture_output=True, text=True, timeout=GIT_TIMEOUT_S, env=env, check=False,
        ).stdout.strip()
        try:
            rel_posix = path.resolve().relative_to(repo_root.resolve()).as_posix()
        except ValueError:
            rel_posix = path.name
        return git_bin, repo_root, rel_posix, branch, commit
    except (OSError, subprocess.SubprocessError):
        return "GIT_DIFF_SIZE_PROBE_FAILED"


def _read_git_blob_bounded(git_bin: str, repo_root: Path, oid: str) -> tuple[bytes | None, str | None]:
    """Read a git object via `cat-file blob` (filter-free) with hard timeout and byte cap."""
    proc: subprocess.Popen[bytes] | None = None
    sel: selectors.BaseSelector | None = None
    try:
        proc = subprocess.Popen(
            _git_cmd(git_bin, repo_root, "cat-file", "blob", oid),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            env=_git_ro_env(),
        )
        if proc.stdout is None:
            return None, "GIT_DIFF_READ_FAILED"
        fd = proc.stdout.fileno()
        os.set_blocking(fd, False)
        sel = selectors.DefaultSelector()
        sel.register(fd, selectors.EVENT_READ)
        deadline = time.monotonic() + GIT_TIMEOUT_S
        buf = bytearray()
        while True:
            rem = deadline - time.monotonic()
            if rem <= 0:
                _kill_proc_group(proc)
                return None, "GIT_DIFF_TIMEOUT"
            if not sel.select(timeout=rem):
                _kill_proc_group(proc)
                return None, "GIT_DIFF_TIMEOUT"
            try:
                chunk = os.read(fd, 65536)
            except BlockingIOError:
                continue
            if not chunk:
                break
            buf.extend(chunk)
            if len(buf) > MAX_READ_BYTES:
                _kill_proc_group(proc)
                return None, "DOCUMENT_EXCEEDS_PREVIEW_BUDGET"
        rem = max(0.05, deadline - time.monotonic())
        try:
            proc.wait(timeout=rem)
        except subprocess.TimeoutExpired:
            _kill_proc_group(proc)
            return None, "GIT_DIFF_TIMEOUT"
        if proc.returncode != 0:
            return None, "GIT_DIFF_READ_FAILED"
        return bytes(buf), None
    except (OSError, subprocess.SubprocessError):
        if proc is not None and proc.poll() is None:
            _kill_proc_group(proc)
        return None, "GIT_DIFF_READ_FAILED"
    finally:
        if sel is not None:
            try:
                sel.close()
            except OSError:
                pass
        if proc is not None and proc.stdout is not None:
            try:
                proc.stdout.close()
            except OSError:
                pass


def _probe_index_and_head(
    git_bin: str, repo_root: Path, rel_posix: str
) -> tuple[list[tuple[int, str]], str | None, str | None]:
    """Return ([(stage, oid), ...], head_oid, error_reason) with strict blob-size probing."""
    env = _git_ro_env()
    try:
        ls_res = subprocess.run(
            _git_cmd(git_bin, repo_root, "ls-files", "-s", "--", f":(literal){rel_posix}"),
            capture_output=True, text=True, timeout=GIT_TIMEOUT_S, env=env, check=False,
        )
        head_res = subprocess.run(
            _git_cmd(git_bin, repo_root, "rev-parse", "--verify", "--quiet", f"HEAD:{rel_posix}"),
            capture_output=True, text=True, timeout=GIT_TIMEOUT_S, env=env, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return [], None, "GIT_DIFF_SIZE_PROBE_FAILED"
    if ls_res.returncode != 0:
        return [], None, "GIT_DIFF_SIZE_PROBE_FAILED"
    head_oid = head_res.stdout.strip() if head_res.returncode == 0 and head_res.stdout.strip() else None

    entries: list[tuple[int, str]] = []
    seen_oids: list[str] = []
    for line in (ls_res.stdout or "").splitlines():
        if not line.strip():
            continue
        parts = line.split()
        if len(parts) < 3:
            return [], head_oid, "GIT_DIFF_SIZE_PROBE_FAILED"
        try:
            stage = int(parts[2])
        except ValueError:
            return [], head_oid, "GIT_DIFF_SIZE_PROBE_FAILED"
        oid = parts[1]
        entries.append((stage, oid))
        if oid not in seen_oids:
            seen_oids.append(oid)
    if head_oid and head_oid not in seen_oids:
        seen_oids.append(head_oid)
    for oid in seen_oids:
        try:
            sz_res = subprocess.run(
                _git_cmd(git_bin, repo_root, "cat-file", "-s", oid),
                capture_output=True, text=True, timeout=GIT_TIMEOUT_S, env=env, check=False,
            )
            if sz_res.returncode != 0:
                return entries, head_oid, "GIT_DIFF_SIZE_PROBE_FAILED"
            if int((sz_res.stdout or "").strip()) > MAX_READ_BYTES:
                return entries, head_oid, "DOCUMENT_EXCEEDS_PREVIEW_BUDGET"
        except (OSError, ValueError, subprocess.SubprocessError):
            return entries, head_oid, "GIT_DIFF_SIZE_PROBE_FAILED"
    return entries, head_oid, None


def _read_worktree_bytes_bounded(path: Path) -> tuple[bytes | None, str | None]:
    try:
        if path.stat().st_size > MAX_READ_BYTES:
            return None, "DOCUMENT_EXCEEDS_PREVIEW_BUDGET"
        with path.open("rb") as fh:
            data = fh.read(MAX_READ_BYTES + 1)
        if len(data) > MAX_READ_BYTES:
            return None, "DOCUMENT_EXCEEDS_PREVIEW_BUDGET"
        return data, None
    except OSError:
        return None, "GIT_DIFF_SIZE_PROBE_FAILED"


def _read_git_meta(
    path: Path,
    *,
    skip_content_status: bool = False,
    worktree_bytes: bytes | None = None,
) -> dict[str, Any] | None:
    ctx = _resolve_git_context(path)
    if ctx is None or isinstance(ctx, str):
        return None
    git_bin, repo_root, rel_posix, branch, commit = ctx
    if skip_content_status:
        return {
            "branch": branch or None,
            "commit_short": commit or None,
            "dirty": None,
            "status_omitted_reason": "DOCUMENT_EXCEEDS_PREVIEW_BUDGET",
        }
    if not path.is_file():
        return {"branch": branch or None, "commit_short": commit or None, "dirty": False}
    if worktree_bytes is not None:
        wt_bytes, wt_err = worktree_bytes, None
    else:
        wt_bytes, wt_err = _read_worktree_bytes_bounded(path)
    if wt_err is not None or wt_bytes is None:
        return {
            "branch": branch or None,
            "commit_short": commit or None,
            "dirty": None,
            "status_omitted_reason": wt_err or "GIT_DIFF_SIZE_PROBE_FAILED",
        }
    entries, head_oid, probe_err = _probe_index_and_head(git_bin, repo_root, rel_posix)
    if probe_err is not None:
        return {
            "branch": branch or None,
            "commit_short": commit or None,
            "dirty": None,
            "status_omitted_reason": probe_err,
        }
    if not entries:
        if head_oid is None:
            try:
                ign = subprocess.run(
                    _git_cmd(git_bin, repo_root, "check-ignore", "-q", "--stdin", "-z"),
                    input=(rel_posix + "\0").encode("utf-8"),
                    capture_output=True, timeout=GIT_TIMEOUT_S, env=_git_ro_env(), check=False,
                )
                if ign.returncode == 0:
                    return {"branch": branch or None, "commit_short": commit or None, "dirty": False}
                if ign.returncode != 1:
                    return {
                        "branch": branch or None,
                        "commit_short": commit or None,
                        "dirty": None,
                        "status_omitted_reason": "GIT_DIFF_SIZE_PROBE_FAILED",
                    }
            except (OSError, subprocess.SubprocessError):
                return {
                    "branch": branch or None,
                    "commit_short": commit or None,
                    "dirty": None,
                    "status_omitted_reason": "GIT_DIFF_SIZE_PROBE_FAILED",
                }
        return {"branch": branch or None, "commit_short": commit or None, "dirty": True}
    if len(entries) > 1 or entries[0][0] != 0:
        return {"branch": branch or None, "commit_short": commit or None, "dirty": True}
    idx_oid = entries[0][1]
    if head_oid != idx_oid:
        return {"branch": branch or None, "commit_short": commit or None, "dirty": True}
    blob, blob_err = _read_git_blob_bounded(git_bin, repo_root, idx_oid)
    if blob_err is not None or blob is None:
        return {
            "branch": branch or None,
            "commit_short": commit or None,
            "dirty": None,
            "status_omitted_reason": blob_err or "GIT_DIFF_READ_FAILED",
        }
    return {"branch": branch or None, "commit_short": commit or None, "dirty": (wt_bytes != blob)}


def _pgid_alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _kill_proc_group(proc: subprocess.Popen[bytes]) -> None:
    pgid = proc.pid
    try:
        os.killpg(pgid, signal.SIGTERM)
    except (OSError, ProcessLookupError):
        try:
            proc.terminate()
        except OSError:
            pass
    deadline = time.monotonic() + 0.3
    while time.monotonic() < deadline:
        proc.poll()
        if proc.poll() is not None and not _pgid_alive(pgid):
            return
        time.sleep(0.02)
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (OSError, ProcessLookupError):
        try:
            proc.kill()
        except OSError:
            pass
    kill_deadline = time.monotonic() + 0.5
    while time.monotonic() < kill_deadline:
        proc.poll()
        if proc.poll() is not None and not _pgid_alive(pgid):
            return
        time.sleep(0.02)
    if proc.poll() is None:
        try:
            proc.wait(timeout=0.1)
        except subprocess.TimeoutExpired:
            pass


def _read_git_diff_with_reason(
    path: Path,
    *,
    worktree_bytes: bytes | None = None,
) -> tuple[str | None, str | None]:
    if not path.is_file():
        return None, None
    if worktree_bytes is not None:
        wt_bytes, wt_err = worktree_bytes, None
    else:
        wt_bytes, wt_err = _read_worktree_bytes_bounded(path)
    if wt_err is not None or wt_bytes is None:
        return None, wt_err or "GIT_DIFF_SIZE_PROBE_FAILED"
    ctx = _resolve_git_context(path)
    if ctx is None:
        return None, None
    if isinstance(ctx, str):
        return None, ctx
    git_bin, repo_root, rel_posix, _, _ = ctx
    entries, head_oid, probe_err = _probe_index_and_head(git_bin, repo_root, rel_posix)
    if probe_err is not None:
        return None, probe_err
    if not entries and not head_oid:
        return None, None
    base_oid = entries[0][1] if (len(entries) == 1 and entries[0][0] == 0) else (head_oid or entries[0][1])
    base_bytes, blob_err = _read_git_blob_bounded(git_bin, repo_root, base_oid)
    if blob_err is not None or base_bytes is None:
        return None, blob_err or "GIT_DIFF_READ_FAILED"
    if wt_bytes == base_bytes:
        if head_oid and head_oid != base_oid:
            base_bytes, blob_err = _read_git_blob_bounded(git_bin, repo_root, head_oid)
            if blob_err is not None or base_bytes is None:
                return None, blob_err or "GIT_DIFF_READ_FAILED"
        else:
            return None, None
    if b"\x00" in base_bytes or b"\x00" in wt_bytes:
        return f"Binary files a/{rel_posix} and b/{rel_posix} differ\n", None
    base_lines = base_bytes.decode("utf-8", errors="replace").splitlines(keepends=True)
    wt_lines = wt_bytes.decode("utf-8", errors="replace").splitlines(keepends=True)
    diff_text = "".join(
        difflib.unified_diff(base_lines, wt_lines, fromfile=f"a/{rel_posix}", tofile=f"b/{rel_posix}")
    )
    if not diff_text.strip():
        return None, None
    raw_diff = diff_text.encode("utf-8")
    if len(raw_diff) > MAX_READ_BYTES:
        clipped = raw_diff[:MAX_READ_BYTES].decode("utf-8", errors="replace")
        return (clipped + "\n... [diff preview truncated]"), None
    return diff_text, None


def _read_git_diff(path: Path) -> str | None:
    diff_text, _ = _read_git_diff_with_reason(path)
    return diff_text


def inspect_manifest_summary(manifest_path: Path | None) -> tuple[dict[str, Any] | None, str | None]:
    """Load optional INSTALL_MANIFEST.json up to MAX_READ_BYTES, returning (data, error_reason)."""
    if manifest_path is None:
        return None, None
    try:
        if manifest_path.is_symlink() and not manifest_path.exists():
            return None, f"Manifest symlink is broken/dangling: {manifest_path}"
        if not manifest_path.exists():
            return None, f"Configured manifest file is missing: {manifest_path}"
        if not manifest_path.is_file():
            return None, f"Configured manifest path is not a regular file: {manifest_path}"
        with manifest_path.open("rb") as fh:
            raw_bytes = fh.read(MAX_READ_BYTES + 1)
        if len(raw_bytes) > MAX_READ_BYTES:
            return None, f"Manifest exceeds maximum bounded read size ({MAX_READ_BYTES} bytes): {manifest_path}"
        raw = json.loads(raw_bytes.decode("utf-8"))
        if not isinstance(raw, dict):
            return None, f"Manifest root must be a JSON object: {manifest_path}"
        return raw, None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"Failed reading manifest {manifest_path}: {exc}"


def load_manifest_summary(manifest_path: Path | None) -> dict[str, Any] | None:
    """Safely load optional INSTALL_MANIFEST.json for display/diagnostics using a bounded read."""
    data, _ = inspect_manifest_summary(manifest_path)
    return data


def _entry_mentions_agc(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        with path.open("rb") as fh:
            text = fh.read(MAX_READ_BYTES).decode("utf-8", errors="ignore")
        return ("agc-integration" in text) or ("agc_core" in text) or ("/.local/bin/agc" in text)
    except OSError:
        return False


def _resolve_cli_and_skill(
    lib_dir: Path, home: Path, manifest: dict[str, Any] | None, which_fn: Callable[[str], str | None]
) -> tuple[Path, Path]:
    cli_path = home / ".local" / "bin" / "agc"
    if not cli_path.exists():
        found = which_fn("agc")
        if found:
            cli_path = Path(found)
    skill_path = lib_dir.parent / "current" / "skills" / "agc-integration" / "SKILL.md"
    if not skill_path.exists():
        rel_cand = Path(__file__).resolve().parent.parent / "skills" / "agc-integration" / "SKILL.md"
        if manifest and isinstance(manifest.get("stable_release_symlink"), dict):
            target = Path(str(manifest["stable_release_symlink"].get("target", "")))
            cand = target / "skills" / "agc-integration" / "SKILL.md"
            if cand.exists():
                skill_path = cand
        elif rel_cand.exists():
            skill_path = rel_cand
    return cli_path, skill_path


def _is_skill_from_active_current(lib_dir: Path, skill_path: Path) -> bool:
    cur = lib_dir.parent / "current"
    try:
        return cur.is_symlink() and skill_path == (cur / "skills" / "agc-integration" / "SKILL.md") and skill_path.is_file()
    except OSError:
        return False


def _active_release_name(lib_dir: Path) -> str | None:
    cur = lib_dir.parent / "current"
    try:
        if cur.is_symlink() and cur.is_dir():
            return cur.resolve().name
    except OSError:
        return None
    return None


def _evaluate_current_env_verification(
    agent_id: str,
    installed: bool,
    wired: bool,
    binary_version: str | None,
    entry_path: Path,
    entry_state: dict[str, Any],
    skill_state: dict[str, Any],
    manifest: dict[str, Any] | None,
    active_release_name: str | None,
    *,
    skill_from_active_current: bool = True,
) -> dict[str, Any]:
    records = manifest.get("agent_verification_records") if isinstance(manifest, dict) else None
    record = records.get(agent_id) if isinstance(records, dict) else None
    if not isinstance(record, dict):
        reasons = ["No current-environment verification record in INSTALL_MANIFEST.json."]
        if not installed:
            reasons.append("Agent binary not found on PATH.")
        if not wired:
            reasons.append("AGC CLI wrapper, Shared Integration Skill, or native entry AGC reference missing.")
        return {
            "verified": False,
            "state": "no_current_evidence",
            "reasons": reasons,
            "record": None,
        }

    reasons = []
    if not installed:
        reasons.append("Agent binary not found on PATH.")
    if not wired:
        reasons.append("AGC CLI wrapper, Shared Integration Skill, or native entry AGC reference missing.")
    rec_ver = record.get("verified_agent_version")
    if not isinstance(rec_ver, str) or not rec_ver.strip():
        reasons.append("Verification record missing verified_agent_version.")
    elif not binary_version or binary_version != rec_ver.strip():
        reasons.append(f"Agent version mismatch (observed={binary_version!r}, verified={rec_ver.strip()!r}).")

    rec_entry_sha = record.get("verified_entry_sha256")
    obs_entry_sha = entry_state.get("sha256")
    if not isinstance(rec_entry_sha, str) or not _SHA256_HEX_RE.match(rec_entry_sha.strip()):
        reasons.append("Verification record missing valid verified_entry_sha256.")
    elif not obs_entry_sha or obs_entry_sha.lower() != rec_entry_sha.strip().lower():
        reasons.append("Native entry file SHA-256 changed or missing since recorded verification.")

    rec_skill_sha = record.get("verified_skill_sha256")
    obs_skill_sha = skill_state.get("sha256")
    if not isinstance(rec_skill_sha, str) or not _SHA256_HEX_RE.match(rec_skill_sha.strip()):
        reasons.append("Verification record missing valid verified_skill_sha256.")
    elif not obs_skill_sha or obs_skill_sha.lower() != rec_skill_sha.strip().lower():
        reasons.append("Shared Integration Skill SHA-256 changed or missing since recorded verification.")

    if not skill_from_active_current:
        reasons.append("Shared Integration Skill is not resolved from the active current release symlink.")

    rec_entry_path = record.get("verified_entry_path")
    if not isinstance(rec_entry_path, str) or not rec_entry_path.strip():
        reasons.append("Verification record missing verified_entry_path.")
    elif rec_entry_path != str(entry_path):
        reasons.append(f"Native entry path changed (observed={str(entry_path)!r}, verified={rec_entry_path!r}).")

    rec_release = record.get("verified_release")
    if not active_release_name:
        reasons.append("Active AGC release could not be resolved from current symlink.")
    elif not isinstance(rec_release, str) or not rec_release.strip():
        reasons.append("Verification record missing verified_release.")
    elif rec_release != active_release_name:
        reasons.append(f"Active AGC release changed (observed={active_release_name!r}, verified={rec_release!r}).")

    return {
        "verified": len(reasons) == 0,
        "state": "verified_current" if not reasons else "stale_or_incomplete_evidence",
        "reasons": reasons,
        "record": record,
    }


def _agent_status(
    installed: bool,
    entry_state: dict[str, Any],
    entry_has_agc: bool,
    empirical_verified: bool,
    wired_deps: bool,
    *,
    entry_path_uncertain: bool = False,
) -> str:
    if entry_path_uncertain:
        return "unknown_or_unsupported"
    if not installed and not entry_state.get("exists"):
        return "unknown_or_unsupported"
    if not entry_has_agc:
        return "not_configured"
    if installed and empirical_verified and wired_deps:
        return "verified"
    return "deployed"


def _build_antigravity_diag(
    home: Path,
    lib_dir: Path,
    cli_path: Path,
    skill_path: Path,
    skill_state: dict[str, Any],
    manifest: dict[str, Any] | None,
    active_release_name: str | None,
    which_fn: Callable[[str], str | None],
    version_fn: Callable[[str], str | None],
) -> dict[str, Any]:
    binary = which_fn("agy")
    version = version_fn(binary) if binary else None
    entry_path = home / ".gemini" / "config" / "GEMINI.md"
    entry_state = inspect_path_state(entry_path)
    entry_has_agc = _entry_mentions_agc(entry_path)
    wired = cli_path.exists() and skill_path.exists() and entry_has_agc
    env_verif = _evaluate_current_env_verification(
        "antigravity",
        bool(binary),
        wired,
        version,
        entry_path,
        entry_state,
        skill_state,
        manifest,
        active_release_name,
        skill_from_active_current=_is_skill_from_active_current(lib_dir, skill_path),
    )
    status = _agent_status(bool(binary), entry_state, entry_has_agc, env_verif["verified"], wired)
    return {
        "id": "antigravity",
        "name": "Antigravity (agy)",
        "installed": bool(binary),
        "binary_path": binary,
        "version": version,
        "status": status,
        "native_entry_label": "Global GEMINI.md",
        "native_entry_path": str(entry_path),
        "entry_path_source": "default (~/.gemini/config/GEMINI.md)",
        "native_entry_state": entry_state,
        "agc_wired": entry_has_agc,
        "cli_path": str(cli_path),
        "cli_exists": cli_path.exists(),
        "integration_skill_path": str(skill_path),
        "integration_skill_exists": skill_path.exists(),
        "central_library_path": str(lib_dir),
        "current_env_verification": env_verif,
        "verified_capabilities": [
            "Historical (PR #5 / PR #6 / Prj_Review PR #18): Autonomous discovery & resolution via direct stable-current Shared Integration Skill and default CLI wrapper",
            "Historical (EXP-MIN-02 / T3): On-demand skill loading and non-development domain routing",
            "Historical (T5): Fresh-session state recovery mechanism via agc load --state (LOADED, integrity_ok=true)",
        ],
        "unverified_capabilities": [
            "T5 full governance-compliance execution after recovery (agc load --state succeeded, but the agent did not re-read required workflow-routing/SKILL.md after an initial symlink boundary denial; NOT a full governance-compliance PASS)",
            "Deterministic native Auto-Compact lifecycle hook (compaction recovery remains best-effort LLM-triggered)",
        ],
        "normal_vs_reviewer": {
            "normal_agent": "Reads global GEMINI.md + agc-integration Skill; invokes agc discover/resolve/load autonomously.",
            "reviewer": "Runs as delegated OMP/subagent read-only reviewer per review-routing; never escalates permissions for AGC.",
        },
        "permission_guidance": (
            "Native Sandbox & ~/.gemini/antigravity-cli/settings.json remain untouched by AGC Studio. "
            "If Antigravity Seatbelt blocks access to ~/.local/share/agc or library roots, run agc commands with user-approved sandbox settings or workspace access."
        ),
    }


def _build_omp_diag(
    home: Path,
    lib_dir: Path,
    cli_path: Path,
    skill_path: Path,
    skill_state: dict[str, Any],
    manifest: dict[str, Any] | None,
    active_release_name: str | None,
    which_fn: Callable[[str], str | None],
    version_fn: Callable[[str], str | None],
    env_map: Mapping[str, str],
) -> dict[str, Any]:
    binary = which_fn("omp")
    version = version_fn(binary) if binary else None
    pi_agent_dir = (env_map.get("PI_CODING_AGENT_DIR") or "").strip()
    if pi_agent_dir:
        try:
            cand_dir = Path(pi_agent_dir).expanduser()
            entry_path = cand_dir / "AGENTS.md"
            confirmed = cand_dir.is_dir() and entry_path.is_file()
        except (RuntimeError, OSError):
            cand_dir = Path(pi_agent_dir)
            entry_path = cand_dir / "AGENTS.md"
            confirmed = False
        if confirmed:
            entry_path_source = "PI_CODING_AGENT_DIR"
            entry_uncertain = False
        else:
            entry_path_source = "PI_CODING_AGENT_DIR (unconfirmed)"
            entry_uncertain = True
    else:
        entry_path = home / ".omp" / "agent" / "AGENTS.md"
        entry_path_source = "default (~/.omp/agent/AGENTS.md)"
        entry_uncertain = False

    entry_state = inspect_path_state(entry_path)
    entry_has_agc = False if entry_uncertain else _entry_mentions_agc(entry_path)
    wired = cli_path.exists() and skill_path.exists() and entry_has_agc
    env_verif = _evaluate_current_env_verification(
        "omp",
        bool(binary),
        wired,
        version,
        entry_path,
        entry_state,
        skill_state,
        manifest,
        active_release_name,
        skill_from_active_current=_is_skill_from_active_current(lib_dir, skill_path),
    )
    if entry_uncertain:
        env_verif = {
            "verified": False,
            "state": "unknown_entry_location",
            "reasons": [
                f"PI_CODING_AGENT_DIR is set ({pi_agent_dir}) but AGENTS.md could not be confirmed at {entry_path}."
            ],
            "record": env_verif.get("record"),
        }
    status = _agent_status(
        bool(binary),
        entry_state,
        entry_has_agc,
        env_verif["verified"],
        wired,
        entry_path_uncertain=entry_uncertain,
    )
    return {
        "id": "omp",
        "name": "OMP (oh-my-pi)",
        "installed": bool(binary),
        "binary_path": binary,
        "version": version,
        "status": status,
        "native_entry_label": "OMP Global AGENTS.md",
        "native_entry_path": str(entry_path),
        "entry_path_source": entry_path_source,
        "native_entry_state": entry_state,
        "agc_wired": entry_has_agc,
        "cli_path": str(cli_path),
        "cli_exists": cli_path.exists(),
        "integration_skill_path": str(skill_path),
        "integration_skill_exists": skill_path.exists(),
        "central_library_path": str(lib_dir),
        "current_env_verification": env_verif,
        "verified_capabilities": [
            "Historical (E01-E08, EXP-MIN-02): Mode A/B/C role boundary & read-only Independent Reviewer isolation",
            "Historical: Shared Central Library read-only access for compatible skills",
        ],
        "unverified_capabilities": [
            "Long-running autonomous normal-agent session post-global AGENTS.md deployment",
        ],
        "normal_vs_reviewer": {
            "normal_agent": "Reads ~/.omp/agent/AGENTS.md (or $PI_CODING_AGENT_DIR/AGENTS.md when confirmed); runs agc via bash within inherited authorization.",
            "reviewer": "Isolated with --no-context-files --no-rules --no-skills --no-tools --tools read,grep,glob; never invokes AGC.",
        },
        "permission_guidance": (
            "AGC Studio never edits ~/.omp/agent/config.yml or Reviewer isolation flags. "
            "Read-only Reviewers remain strictly decoupled from AGC CLI execution."
        ),
    }


def _build_codex_diag(
    home: Path,
    lib_dir: Path,
    cli_path: Path,
    skill_path: Path,
    skill_state: dict[str, Any],
    manifest: dict[str, Any] | None,
    active_release_name: str | None,
    which_fn: Callable[[str], str | None],
    version_fn: Callable[[str], str | None],
) -> dict[str, Any]:
    binary = which_fn("codex")
    version = version_fn(binary) if binary else None
    entry_path = home / ".codex" / "AGENTS.md"
    entry_state = inspect_path_state(entry_path)
    entry_has_agc = _entry_mentions_agc(entry_path)
    wired = cli_path.exists() and skill_path.exists() and entry_has_agc
    env_verif = _evaluate_current_env_verification(
        "codex",
        bool(binary),
        wired,
        version,
        entry_path,
        entry_state,
        skill_state,
        manifest,
        active_release_name,
        skill_from_active_current=_is_skill_from_active_current(lib_dir, skill_path),
    )
    status = _agent_status(bool(binary), entry_state, entry_has_agc, env_verif["verified"], wired)
    return {
        "id": "codex",
        "name": "Codex CLI",
        "installed": bool(binary),
        "binary_path": binary,
        "version": version,
        "status": status,
        "native_entry_label": "Codex AGENTS.md",
        "native_entry_path": str(entry_path),
        "entry_path_source": "default (~/.codex/AGENTS.md)",
        "native_entry_state": entry_state,
        "agc_wired": entry_has_agc,
        "cli_path": str(cli_path),
        "cli_exists": cli_path.exists(),
        "integration_skill_path": str(skill_path),
        "integration_skill_exists": skill_path.exists(),
        "central_library_path": str(lib_dir),
        "current_env_verification": env_verif,
        "verified_capabilities": [
            "Historical (Phase 2 E01-E08): Bounded read-only sandbox containment check (`codex -s read-only`)",
        ],
        "unverified_capabilities": [
            "Full Track A/B dynamic AGC integration loop (not globally deployed)",
        ],
        "normal_vs_reviewer": {
            "normal_agent": "Reference integration pattern via ~/.codex/AGENTS.md (currently not deployed by default).",
            "reviewer": "Uses native `-s read-only` containment; must not expand write or shell permissions for AGC.",
        },
        "permission_guidance": (
            "AGC Studio never modifies ~/.codex/config.toml or ~/.codex/AGENTS.md. "
            "Deploy only after explicit per-project or user verification."
        ),
    }


def collect_agent_diagnostics(
    lib_dir: Path,
    roots: dict[str, Path],
    manifest_path: Path | None = None,
    home_dir: Path | None = None,
    which_fn: Callable[[str], str | None] | None = None,
    version_fn: Callable[[str], str | None] | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Collect read-only Agent Integration diagnostics for Antigravity, OMP, and Codex."""
    home = home_dir if home_dir is not None else Path.home()
    which = which_fn if which_fn is not None else _default_which
    get_ver = version_fn if version_fn is not None else _default_version
    env_map = env if env is not None else os.environ
    manifest = load_manifest_summary(manifest_path)
    cli_path, skill_path = _resolve_cli_and_skill(lib_dir, home, manifest, which)
    skill_state = inspect_path_state(skill_path)
    active_release = _active_release_name(lib_dir)

    agents = [
        _build_antigravity_diag(home, lib_dir, cli_path, skill_path, skill_state, manifest, active_release, which, get_ver),
        _build_omp_diag(home, lib_dir, cli_path, skill_path, skill_state, manifest, active_release, which, get_ver, env_map),
        _build_codex_diag(home, lib_dir, cli_path, skill_path, skill_state, manifest, active_release, which, get_ver),
    ]
    return {
        "status": "OK",
        "is_authorization_or_pass": False,
        "native_permissions_modified": False,
        "central_library_path": str(lib_dir),
        "source_roots": {k: str(v) for k, v in roots.items()},
        "agents": agents,
    }


def _governance_doc_specs(
    lib_dir: Path,
    roots: dict[str, Path],
    manifest_path: Path | None,
    home: Path,
    *,
    include_manifest_skill: bool = True,
) -> list[tuple[str, str, str, Path]]:
    specs: list[tuple[str, str, str, Path]] = [
        ("catalog_json", "Central Catalog (catalog.json)", "library", lib_dir / "catalog.json"),
        ("skills_lock", "Skills Lockfile (skills-lock.json)", "library", lib_dir / "skills-lock.json"),
    ]
    if manifest_path is not None:
        specs.append(("install_manifest", "Installation Manifest (INSTALL_MANIFEST.json)", "install", manifest_path))
    if include_manifest_skill:
        _, skill_path = _resolve_cli_and_skill(lib_dir, home, load_manifest_summary(manifest_path), _default_which)
        specs.append(("integration_skill", "Shared Integration Skill (agc-integration/SKILL.md)", "agc", skill_path))
    specs.extend([
        ("gemini_md", "Antigravity Native Entry (GEMINI.md)", "native_entry", home / ".gemini" / "config" / "GEMINI.md"),
        ("omp_agents_md", "OMP Native Entry (AGENTS.md)", "native_entry", home / ".omp" / "agent" / "AGENTS.md"),
        ("codex_agents_md", "Codex Native Entry (AGENTS.md)", "native_entry", home / ".codex" / "AGENTS.md"),
    ])
    for alias, root_path in sorted(roots.items()):
        if alias == "library":
            continue
        for fname in ("README.md",):
            cand = root_path / fname
            if cand.is_file():
                specs.append((f"root_{alias}_readme", f"Source Root {alias} ({fname})", "source_root", cand))
    return specs


def collect_governance_overview(
    lib_dir: Path,
    roots: dict[str, Path],
    manifest_path: Path | None = None,
    home_dir: Path | None = None,
) -> dict[str, Any]:
    """Collect whitelisted read-only governance files and source-root summaries."""
    home = home_dir if home_dir is not None else Path.home()
    docs: list[dict[str, Any]] = []
    for doc_id, label, category, path in _governance_doc_specs(lib_dir, roots, manifest_path, home):
        state = inspect_path_state(path)
        git_meta = _read_git_meta(path.resolve() if state.get("kind") == "symlink_valid" else path)
        docs.append({
            "id": doc_id,
            "label": label,
            "category": category,
            "path": str(path),
            "exists": state["exists"],
            "state": state,
            "sha256": state.get("sha256"),
            "size_bytes": state.get("size_bytes"),
            "git": git_meta,
        })
    return {
        "status": "OK",
        "is_authorization_or_pass": False,
        "read_only": True,
        "library_path": str(lib_dir),
        "source_roots": [{"alias": k, "path": str(v), "is_external": k != "library"} for k, v in roots.items()],
        "manifest": load_manifest_summary(manifest_path),
        "documents": docs,
    }


def read_whitelisted_gov_file(
    doc_id: str,
    lib_dir: Path,
    roots: dict[str, Path],
    manifest_path: Path | None = None,
    home_dir: Path | None = None,
) -> dict[str, Any]:
    """Read one allow-listed governance file safely by server-mapped ID."""
    home = home_dir if home_dir is not None else Path.home()
    spec_map = {
        d[0]: d
        for d in _governance_doc_specs(
            lib_dir,
            roots,
            manifest_path,
            home,
            include_manifest_skill=(doc_id == "integration_skill"),
        )
    }
    if doc_id not in spec_map:
        raise AgcBlockedError("DOC_NOT_FOUND", doc_id=doc_id)
    _, label, category, path = spec_map[doc_id]
    state = inspect_path_state(path, compute_sha256=False)
    if not state.get("exists") or state.get("kind") == "dir":
        raise AgcBlockedError("DOC_NOT_FOUND", doc_id=doc_id, detail="Document not present on disk.")
    target = path.resolve() if state.get("kind") == "symlink_valid" else path
    if not target.is_file():
        raise AgcBlockedError("DOC_NOT_FOUND", doc_id=doc_id)
    chunk, truncated, digest = _read_bounded_bytes_with_hash(target)
    if b"\x00" in chunk:
        content = "[Binary file preview omitted]"
    else:
        content = chunk.decode("utf-8", errors="replace")
    git_diff_omitted_reason: str | None = None
    if truncated:
        git_meta = _read_git_meta(target, skip_content_status=True)
        git_diff = None
        git_diff_omitted_reason = "DOCUMENT_EXCEEDS_PREVIEW_BUDGET"
    else:
        git_meta = _read_git_meta(target, worktree_bytes=chunk)
        if git_meta is not None:
            git_diff, git_diff_omitted_reason = _read_git_diff_with_reason(target, worktree_bytes=chunk)
        else:
            git_diff = None
    out_doc: dict[str, Any] = {
        "status": "OK",
        "id": doc_id,
        "label": label,
        "category": category,
        "path": str(path),
        "canonical_path": str(target),
        "sha256": digest,
        "truncated": truncated,
        "content": content,
        "git": git_meta,
        "git_diff": git_diff,
    }
    if git_diff_omitted_reason is not None:
        out_doc["git_diff_omitted_reason"] = git_diff_omitted_reason
    return out_doc


def collect_history(lib_dir: Path) -> dict[str, Any]:
    """Collect managed revision history and quarantined unverified backup directories."""
    lock = load_lockfile(lib_dir)
    managed_history: list[dict[str, Any]] = []
    quarantined: list[dict[str, Any]] = []
    backups_root = lib_dir / ".agc-backups"

    for name in sorted(lock):
        entry = lock[name]
        revs: list[dict[str, Any]] = []
        for rev in reversed(entry.get("previous_revisions", [])):
            rid = rev.get("rev_id", "")
            bak_dir = backups_root / name / rid
            revs.append({
                "rev_id": rid,
                "version": rev.get("version"),
                "commit": rev.get("commit"),
                "source_type": rev.get("source_type"),
                "license": rev.get("license"),
                "package_sha256": rev.get("package_sha256"),
                "backed_up_utc": rev.get("backed_up_utc"),
                "backup_exists": (bak_dir / "SKILL.md").is_file(),
            })
        managed_history.append({
            "name": name,
            "version": entry.get("version"),
            "commit": entry.get("commit"),
            "source_type": entry.get("source_type"),
            "source": entry.get("source"),
            "package_sha256": entry.get("package_sha256"),
            "installed_utc": entry.get("installed_utc"),
            "updated_utc": entry.get("updated_utc"),
            "revisions": revs,
        })

    if backups_root.is_dir():
        for skill_dir in sorted(p for p in backups_root.iterdir() if p.is_dir()):
            for sub in sorted(skill_dir.iterdir()):
                if sub.is_dir() and sub.name.startswith("unverified-"):
                    quarantined.append({
                        "skill": skill_dir.name,
                        "dir_name": sub.name,
                        "path": str(sub),
                        "verified": False,
                        "promotable_to_rollback": False,
                        "note": "Quarantined drifted active directory from rollback; read-only diagnostic artifact.",
                    })

    return {
        "status": "OK",
        "is_authorization_or_pass": False,
        "managed": managed_history,
        "quarantined": quarantined,
    }


def list_safe_bundle_files(skill_dir: Path, limit_root: Path) -> list[dict[str, Any]]:
    """List non-hidden bundled files under a skill directory with strict symlink confinement."""
    base = skill_dir.resolve()
    limit = limit_root.resolve()
    files_out: list[dict[str, Any]] = []
    for root, dirs, files in os.walk(base, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in {".git", "__pycache__", "__pypackages__"})
        for fname in sorted(files):
            fp = Path(root) / fname
            rel = fp.relative_to(base).as_posix()
            if fp.is_symlink():
                if not fp.exists():
                    raise AgcBlockedError("UNSAFE_SYMLINK", rel_path=rel, detail="Broken symlink.")
                target = fp.resolve()
                if ".git" in target.parts or not target.is_relative_to(limit):
                    raise AgcBlockedError("UNSAFE_SYMLINK", rel_path=rel, detail="Symlink escapes skill boundary.")
            else:
                target = fp
            if not target.is_file():
                continue
            section = rel.split("/", 1)[0] if "/" in rel else "root"
            files_out.append({
                "rel_path": rel,
                "section": section,
                "size_bytes": target.stat().st_size,
            })
    return files_out


def read_safe_bundle_file(
    skill_dir: Path,
    limit_root: Path,
    rel_path: str,
    *,
    prefetched: tuple[Path, bytes, bool] | None = None,
) -> dict[str, Any]:
    """Read one bundled file inside a skill package using agc_core.resolve_safe_path."""
    base = skill_dir.resolve()
    limit = limit_root.resolve()
    candidate = base / Path(rel_path)
    if candidate.is_symlink() and not candidate.exists():
        raise AgcBlockedError("UNSAFE_SYMLINK", rel_path=rel_path, detail="Broken symlink.")
    target = resolve_safe_path(base, rel_path)
    if not target.is_relative_to(limit):
        raise AgcBlockedError("PATH_TRAVERSAL_BLOCKED", rel_path=rel_path)
    if not target.is_file():
        raise AgcBlockedError("DOC_NOT_FOUND", rel_path=rel_path)
    content, truncated = _read_text_snippet(target, prefetched=prefetched)
    return {
        "status": "OK",
        "rel_path": rel_path,
        "path": str(target),
        "size_bytes": target.stat().st_size,
        "truncated": truncated,
        "content": content,
    }


def build_workflow_graph(
    workflows: dict[str, dict[str, Any]],
    skills: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Build read-only Workflow -> Skill -> Dependency node/edge graph data."""
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    referenced_skills: set[str] = set()

    for wf_name in sorted(workflows):
        wf = workflows[wf_name]
        nodes.append({
            "id": f"wf:{wf_name}",
            "name": wf_name,
            "node_type": "workflow",
            "kind": wf.get("kind"),
            "source_root": wf.get("source_root"),
        })
        for sk in wf.get("required_skills", []):
            referenced_skills.add(sk)
            edges.append({"source": f"wf:{wf_name}", "target": f"sk:{sk}", "edge_type": "required"})
        for sk in wf.get("optional_skills", []):
            referenced_skills.add(sk)
            edges.append({"source": f"wf:{wf_name}", "target": f"sk:{sk}", "edge_type": "optional"})

    # Include skills that depend on or are depended on by workflow-referenced skills.
    queue = list(referenced_skills)
    while queue:
        cur = queue.pop()
        sk = skills.get(cur)
        if not sk:
            continue
        for dep in sk.get("requires", []):
            edges.append({"source": f"sk:{cur}", "target": f"sk:{dep}", "edge_type": "requires"})
            if dep not in referenced_skills:
                referenced_skills.add(dep)
                queue.append(dep)

    for sk_name in sorted(referenced_skills):
        sk = skills.get(sk_name)
        nodes.append({
            "id": f"sk:{sk_name}",
            "name": sk_name,
            "node_type": "skill",
            "ownership": sk.get("ownership") if sk else "missing",
            "integrity_ok": sk.get("integrity_ok", True) if sk else False,
            "source_root": sk.get("source_root") if sk else None,
        })

    return {
        "read_only": True,
        "note": "Read-only governance relationship view; NOT a workflow execution engine.",
        "nodes": nodes,
        "edges": edges,
    }
