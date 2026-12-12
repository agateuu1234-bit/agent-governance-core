"""Loopback HTTP server and security middleware for AGC Studio GUI."""
from __future__ import annotations

import ast
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import json
import os
from pathlib import Path
import secrets
import selectors
import sys
import threading
import time
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlparse

from agc_core.resolver import (
    ADVISORY_NOTE,
    AgcBlockedError,
    load_catalog,
    load_lockfile,
    parse_source_roots,
    resolve_catalog_skill_dir_with_prefix,
    resolve_catalog_workflow_path,
    resolve_safe_path,
)
from agc_core.skills_manager import (
    adopt_skill,
    inspect_skill,
    install_skill,
    list_skills,
    rollback_skill,
    search_skills,
    uninstall_skill,
    update_skill,
    verify_skills,
)
from agc_core.version import __version__

from .diagnostics import (
    build_workflow_graph,
    collect_agent_diagnostics,
    collect_governance_overview,
    collect_history,
    inspect_manifest_summary,
    list_safe_bundle_files,
    read_bounded_text_preview_with_hash,
    read_safe_bundle_file,
    read_whitelisted_gov_file,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_BODY_BYTES = 64 * 1024
ALLOWED_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost"})
MUTATION_ENDPOINTS = frozenset({
    "/api/skills/install",
    "/api/skills/adopt",
    "/api/skills/update",
    "/api/skills/rollback",
    "/api/skills/uninstall",
})
CSP_HEADER = (
    "default-src 'self'; script-src 'self'; style-src 'self'; "
    "img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
)

STATUS_MAP: dict[str, int] = {
    "SOURCE_REQUIRED": 400,
    "INVALID_REQUEST_BODY": 400,
    "INVALID_EXPECTED_HASH": 400,
    "INVALID_EXPECTED_COMMIT": 400,
    "LIBRARY_LOCK_BUSY": 409,
    "DUPLICATE_RESOURCE_NAME": 409,
    "REQUIRED_BY_WORKFLOW": 409,
    "ALREADY_MANAGED_SKILL": 409,
    "NO_ROLLBACK_REVISION": 409,
    "INSPECTED_PACKAGE_MISMATCH": 409,
    "INSPECTED_COMMIT_MISMATCH": 409,
    "OPERATION_CANCELLED": 503,
    "SERVER_SHUTTING_DOWN": 503,
    "EXTERNAL_RESOURCE_PROTECTED": 403,
    "UNMANAGED_LIBRARY_SKILL": 403,
    "RESTRICTED_LICENSE": 403,
    "UNVERIFIED_LICENSE": 403,
    "SECURITY_CHECK_FAILED": 403,
    "UNAPPROVED_GOVERNANCE_KIND": 403,
    "UNAPPROVED_WORKFLOW_IN_SKILLS": 403,
    "PATH_TRAVERSAL_BLOCKED": 403,
    "UNSAFE_SYMLINK": 403,
    "SKILL_NOT_FOUND": 404,
    "NOT_MANAGED_SKILL": 404,
    "UNKNOWN_SKILL": 404,
    "ROLLBACK_REVISION_NOT_FOUND": 404,
    "WORKFLOW_NOT_FOUND": 404,
    "DOC_NOT_FOUND": 404,
    "PACKAGE_DRIFT_DETECTED": 422,
    "MANAGED_SKILL_DRIFTED": 422,
    "CIRCULAR_SKILL_DEPENDENCY": 422,
    "INCOMPATIBLE_HARNESS": 422,
    "ADOPTED_SKILL_NO_UPSTREAM": 422,
    "SOURCE_FETCH_FAILED": 422,
    "SOURCE_NOT_FOUND": 422,
    "GIT_EXECUTION_FAILED": 422,
    "REF_REQUIRES_GIT_SOURCE": 422,
    "DUPLICATE_SOURCE_SKILL": 422,
    "SKILL_NOT_FOUND_IN_SOURCE": 422,
    "NO_SKILLS_FOUND_IN_SOURCE": 422,
    "SKILL_SELECTION_REQUIRED": 422,
    "UNSUPPORTED_FRONTMATTER": 422,
    "INVALID_FRONTMATTER": 422,
    "INVALID_SKILL_NAME": 422,
    "INVALID_SOURCE": 422,
    "INVALID_SOURCE_ROOT": 422,
    "IO_ERROR": 500,
    "STATE_IO_ERROR": 500,
    "UNINSTALL_IO_ERROR": 500,
    "CORRUPT_LOCKFILE": 500,
    "CORRUPT_BACKUP_SNAPSHOT": 500,
    "MISSING_BACKUP_SNAPSHOT": 500,
    "MISSING_INSTALLED_SKILL": 500,
    "BACKUP_VERIFICATION_FAILED": 500,
    "MISSING_CATALOG_ASSET": 500,
    "MISSING_OR_INVALID_CATALOG": 500,
    "MISSING_SKILL_ROOT": 500,
    "MISSING_REQUIRED_WORKFLOW": 500,
    "UNKNOWN_SOURCE_ROOT": 500,
}


@dataclass(slots=True)
class StudioConfig:
    """Runtime configuration for an isolated AGC Studio server instance."""

    library_dir: Path
    source_specs: list[str] = field(default_factory=list)
    manifest_path: Path | None = None
    host: str = "127.0.0.1"
    port: int = 0
    home_dir: Path | None = None
    which_fn: Callable[[str], str | None] | None = None
    version_fn: Callable[[str], str | None] | None = None


def _http_status_for_reason(reason: str) -> int:
    if reason in STATUS_MAP:
        return STATUS_MAP[reason]
    if reason.startswith("INVALID_"):
        return 422
    return 500


def resolve_runtime_roots(config: StudioConfig) -> tuple[Path, dict[str, Path]]:
    """Resolve central library and trusted source roots via agc_core.parse_source_roots."""
    roots = parse_source_roots(config.library_dir, config.source_specs)
    return roots["library"], roots


def _enriched_skills(lib_dir: Path, roots: dict[str, Path]) -> list[dict[str, Any]]:
    lock = load_lockfile(lib_dir)
    items = list_skills(lib_dir, roots)["skills"]
    out: list[dict[str, Any]] = []
    for sk in items:
        item = dict(sk)
        lk = lock.get(sk["name"]) if sk.get("ownership") == "managed" else None
        if lk:
            revs = list(lk.get("previous_revisions", []))
            item["source_type"] = lk.get("source_type")
            item["source"] = lk.get("source")
            item["subpath"] = lk.get("subpath")
            item["ref"] = lk.get("ref")
            item["license_source"] = lk.get("license_source", "none")
            item["allow_unlicensed"] = bool(lk.get("allow_unlicensed", False))
            item["file_count"] = lk.get("file_count")
            item["installed_utc"] = lk.get("installed_utc")
            item["updated_utc"] = lk.get("updated_utc")
            item["revision_count"] = len(revs)
            item["previous_revisions"] = revs
        else:
            item.setdefault("license", None)
            item.setdefault("has_scripts", False)
            item.setdefault("script_files", [])
            item.setdefault("commit", None)
            item["revision_count"] = 0
            item["previous_revisions"] = []
        out.append(item)
    return out


def _filter_and_sort_skills(items: list[dict[str, Any]], query: dict[str, list[str]]) -> list[dict[str, Any]]:
    q_text = (query.get("q", [""])[0] or "").strip().lower()
    ownership_f = (query.get("ownership", [""])[0] or "").strip()
    root_f = (query.get("source_root", [""])[0] or "").strip()
    sort_by = (query.get("sort", ["name"])[0] or "name").strip()

    filtered = []
    for sk in items:
        if ownership_f and sk.get("ownership") != ownership_f:
            continue
        if root_f and sk.get("source_root") != root_f:
            continue
        if q_text:
            hay = " ".join([
                str(sk.get("name", "")),
                str(sk.get("description", "")),
                " ".join(sk.get("domains", [])),
                " ".join(sk.get("tags", [])),
            ]).lower()
            if q_text not in hay:
                continue
        filtered.append(sk)

    if sort_by == "ownership":
        filtered.sort(key=lambda s: (str(s.get("ownership", "")), str(s.get("name", ""))))
    elif sort_by == "version":
        filtered.sort(key=lambda s: (str(s.get("version", "")), str(s.get("name", ""))))
    elif sort_by == "updated":
        filtered.sort(key=lambda s: str(s.get("updated_utc") or ""), reverse=True)
    else:
        filtered.sort(key=lambda s: str(s.get("name", "")))
    return filtered


class StudioHTTPServer(ThreadingHTTPServer):
    """Threading loopback HTTP server holding studio configuration and ephemeral tokens."""

    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, server_address: tuple[str, int], config: StudioConfig) -> None:
        self.config = config
        self.session_token = secrets.token_urlsafe(32)
        self.csrf_token = secrets.token_urlsafe(24)
        self.cancel_event = threading.Event()
        self._inflight_lock = threading.Lock()
        self._inflight_cond = threading.Condition(self._inflight_lock)
        self._inflight_mutations = 0
        self._shutting_down = False
        self._commit_closed = False
        self._in_commit = 0
        super().__init__(server_address, StudioRequestHandler)
        self.bound_port = self.server_address[1]

    @contextmanager
    def commit_guard(self) -> Iterator[None]:
        """Synchronize the short atomic commit window with shutdown drain."""
        with self._inflight_lock:
            if self._commit_closed or self.cancel_event.is_set():
                raise AgcBlockedError("OPERATION_CANCELLED", detail="Server shutdown closed library commit window.")
            self._in_commit += 1
        try:
            yield
        finally:
            with self._inflight_cond:
                if self._in_commit > 0:
                    self._in_commit -= 1
                if self._in_commit == 0:
                    self._inflight_cond.notify_all()

    @property
    def inflight_mutations(self) -> int:
        """Return count of currently active mutation slots."""
        with self._inflight_lock:
            return self._inflight_mutations

    def auth_url(self) -> str:
        """Return initial authenticated loopback URL preferring 127.0.0.1."""
        return f"http://127.0.0.1:{self.bound_port}/?token={self.session_token}"

    def begin_mutation(self) -> bool:
        """Reserve an active-mutation slot unless shutdown has already started."""
        with self._inflight_lock:
            if self._shutting_down:
                return False
            self._inflight_mutations += 1
            return True

    def end_mutation(self) -> None:
        """Release an active-mutation slot and notify any draining shutdown waiter."""
        with self._inflight_cond:
            if self._inflight_mutations > 0:
                self._inflight_mutations -= 1
            if self._inflight_mutations == 0:
                self._inflight_cond.notify_all()

    def request_shutdown(self) -> None:
        """Trigger idempotent accept-loop shutdown without killing active mutations."""
        with self._inflight_lock:
            already = self._shutting_down
            self._shutting_down = True
        if not already:
            threading.Thread(target=self.shutdown, daemon=True).start()

    def drain_mutations(
        self,
        timeout: float = 30.0,
        commit_grace: float = 2.0,
        on_commit_wait_timeout: Callable[[int], None] | None = None,
    ) -> bool:
        """Wait for active library mutations; on timeout, block new commits and finish any active commit."""
        with self._inflight_cond:
            self._shutting_down = True
            if self._inflight_cond.wait_for(lambda: self._inflight_mutations == 0, timeout=timeout):
                return True
            self._commit_closed = True
        self.cancel_event.set()
        deadline = time.monotonic() + max(0.0, commit_grace)
        timed_out_in_commit = 0
        with self._inflight_cond:
            if self._in_commit > 0:
                rem = max(0.0, deadline - time.monotonic())
                finished = self._inflight_cond.wait_for(lambda: self._in_commit == 0, timeout=rem)
                if not finished and self._in_commit > 0:
                    timed_out_in_commit = self._in_commit
        if timed_out_in_commit > 0 and on_commit_wait_timeout is not None:
            try:
                on_commit_wait_timeout(timed_out_in_commit)
            except Exception:
                pass
        with self._inflight_cond:
            if self._in_commit > 0:
                self._inflight_cond.wait_for(lambda: self._in_commit == 0)
            rem_mut = max(0.0, deadline - time.monotonic())
            if rem_mut > 0:
                self._inflight_cond.wait_for(lambda: self._inflight_mutations == 0, timeout=rem_mut)
        return False


def create_studio_server(config: StudioConfig) -> StudioHTTPServer:
    """Validate loopback binding and instantiate a configured StudioHTTPServer."""
    if config.host not in ALLOWED_LOOPBACK_HOSTS:
        raise ValueError(f"Refusing non-loopback host '{config.host}'. Only 127.0.0.1 or localhost is permitted.")
    resolve_runtime_roots(config)
    return StudioHTTPServer(("127.0.0.1", config.port), config)


def _read_release_package_version(release_dir: Path) -> str | None:
    """Safely extract __version__ from a release snapshot without importing or executing it."""
    max_ast_bytes = 64 * 1024
    try:
        root_resolved = release_dir.resolve()
    except OSError:
        return None
    for rel in ("agc_core/version.py", "agc_core/__init__.py", "agc_core/cli.py"):
        cand = release_dir / rel
        try:
            if not cand.is_file():
                continue
            cand_resolved = cand.resolve()
            cand_resolved.relative_to(root_resolved)
            with cand_resolved.open("rb") as fh:
                raw = fh.read(max_ast_bytes + 1)
            if len(raw) > max_ast_bytes:
                continue
            tree = ast.parse(raw.decode("utf-8"), filename=str(cand_resolved))
        except (OSError, ValueError, UnicodeDecodeError, SyntaxError):
            continue
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if (
                        isinstance(target, ast.Name)
                        and target.id == "__version__"
                        and isinstance(node.value, ast.Constant)
                        and isinstance(node.value.value, str)
                        and node.value.value.strip()
                    ):
                        return node.value.value.strip()
            elif (
                isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name)
                and node.target.id == "__version__"
                and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)
                and node.value.value.strip()
            ):
                return node.value.value.strip()
    return None


def _emit_stderr_best_effort(payload: dict[str, Any]) -> None:
    """Emit compact JSON shutdown telemetry to stderr without blocking shutdown."""
    stream = sys.stderr
    if stream is None or getattr(stream, "closed", False):
        return
    raw_text = json.dumps(payload, separators=(",", ":")) + "\n"
    try:
        fd = stream.fileno()
    except Exception:
        fd = None
    if isinstance(fd, int) and fd >= 0:
        sel: selectors.BaseSelector | None = None
        writable = True
        try:
            sel = selectors.DefaultSelector()
            sel.register(fd, selectors.EVENT_WRITE)
            writable = bool(sel.select(timeout=0.0))
        except Exception:
            writable = True
        finally:
            if sel is not None:
                try:
                    sel.close()
                except Exception:
                    pass
        if not writable:
            return
        raw_bytes = raw_text.encode("utf-8")

        def _write_fd() -> None:
            try:
                os.write(fd, raw_bytes)
            except Exception:
                pass

        t = threading.Thread(target=_write_fd, name="agc-stderr-telemetry", daemon=True)
        t.start()
        t.join(timeout=0.05)
        return

    def _write() -> None:
        try:
            stream.write(raw_text)
            stream.flush()
        except Exception:
            pass

    t = threading.Thread(target=_write, name="agc-stderr-telemetry", daemon=True)
    t.start()
    t.join(timeout=0.05)


def run_studio(server: StudioHTTPServer, drain_timeout: float = 30.0, commit_grace: float = 2.0) -> bool:
    """Serve requests until interrupted, draining/cancelling active mutations cleanly before exit."""
    drained = True

    def _emit_commit_wait_timeout(in_commit_count: int) -> None:
        _emit_stderr_best_effort({
            "status": "SHUTDOWN_COMMIT_WAIT_TIMEOUT",
            "in_commit": in_commit_count,
            "drain_timeout_seconds": drain_timeout,
            "commit_grace_seconds": commit_grace,
            "is_authorization_or_pass": False,
        })

    try:
        server.serve_forever(poll_interval=0.25)
    finally:
        try:
            drained = server.drain_mutations(
                timeout=drain_timeout,
                commit_grace=commit_grace,
                on_commit_wait_timeout=_emit_commit_wait_timeout,
            )
        finally:
            server.server_close()
        if not drained:
            _emit_stderr_best_effort({
                "status": "SHUTDOWN_DRAIN_TIMEOUT",
                "inflight_mutations": server.inflight_mutations,
                "drain_timeout_seconds": drain_timeout,
                "commit_grace_seconds": commit_grace,
                "is_authorization_or_pass": False,
            })
    return drained


class StudioRequestHandler(BaseHTTPRequestHandler):
    """Fail-closed loopback HTTP request handler wrapping agc_core in-process."""

    server: StudioHTTPServer

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _allowed_hosts(self) -> set[str]:
        p = self.server.bound_port
        return {f"127.0.0.1:{p}", f"localhost:{p}"}

    def _check_host(self) -> bool:
        hosts = self.headers.get_all("Host") or []
        if len(hosts) != 1 or hosts[0].strip() not in self._allowed_hosts():
            self._send_json(403, {"status": "BLOCKED", "reason": "FORBIDDEN_HOST", "is_authorization_or_pass": False})
            return False
        return True

    def _cookie_token(self) -> str:
        raw_cookies = self.headers.get_all("Cookie") or []
        if len(raw_cookies) != 1:
            return ""
        raw = raw_cookies[0]
        if not raw:
            return ""
        jar: cookies.SimpleCookie = cookies.SimpleCookie()
        try:
            jar.load(raw)
        except cookies.CookieError:
            return ""
        morsel = jar.get("agc_studio_session")
        return morsel.value if morsel is not None else ""

    @staticmethod
    def _safe_digest_eq(candidate: str | None, expected: str) -> bool:
        return bool(candidate) and candidate.isascii() and hmac.compare_digest(candidate, expected)

    def _authenticate_request(self, allow_header: bool = True) -> str | None:
        raw_cookies = self.headers.get_all("Cookie") or []
        if len(raw_cookies) > 1:
            return None
        hdrs = (self.headers.get_all("X-AGC-Token") or []) if allow_header else []
        if len(hdrs) > 1:
            return None
        tok = self._cookie_token()
        if self._safe_digest_eq(tok, self.server.session_token):
            return "cookie"
        if allow_header and len(hdrs) == 1:
            hdr = hdrs[0].strip()
            if self._safe_digest_eq(hdr, self.server.session_token):
                return "token_header"
        return None

    def _check_post_csrf_and_origin(self, auth_mode: str) -> bool:
        origins = self.headers.get_all("Origin") or []
        if len(origins) > 1:
            self._send_json(403, {"status": "BLOCKED", "reason": "FORBIDDEN_ORIGIN", "is_authorization_or_pass": False})
            return False
        host_hdr = (self.headers.get("Host") or "").strip()
        expected_origin = f"http://{host_hdr}"
        origin = origins[0].strip() if origins else None
        if auth_mode == "cookie":
            if origin != expected_origin:
                self._send_json(403, {"status": "BLOCKED", "reason": "FORBIDDEN_ORIGIN", "is_authorization_or_pass": False})
                return False
        else:
            if origins and origin != expected_origin:
                self._send_json(403, {"status": "BLOCKED", "reason": "FORBIDDEN_ORIGIN", "is_authorization_or_pass": False})
                return False
        csrf_hdrs = self.headers.get_all("X-AGC-CSRF") or []
        csrf = csrf_hdrs[0].strip() if len(csrf_hdrs) == 1 else ""
        if not self._safe_digest_eq(csrf, self.server.csrf_token):
            self._send_json(403, {"status": "BLOCKED", "reason": "CSRF_TOKEN_INVALID", "is_authorization_or_pass": False})
            return False
        return True

    def _send_bytes(self, status: int, content_type: str, body: bytes, extra_headers: dict[str, str] | None = None) -> None:
        self._response_started = True
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        raw = (json.dumps(payload, indent=2) + "\n").encode("utf-8")
        self._send_bytes(status, "application/json; charset=utf-8", raw)

    def _send_blocked(self, exc: AgcBlockedError) -> None:
        payload = {"status": "BLOCKED", "reason": exc.reason, "exit_code": exc.code, "is_authorization_or_pass": False, **exc.extra}
        self._send_json(_http_status_for_reason(exc.reason), payload)

    def _read_json_body(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError as exc:
            raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail="Invalid Content-Length.") from exc
        if length < 0 or length > MAX_BODY_BYTES:
            raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail="Request body too large.")
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail=f"Malformed JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail="JSON body must be an object.")
        return data

    def _serve_index_or_auth(self, query: dict[str, list[str]]) -> None:
        tok_q = (query.get("token", [""])[0] or "").strip()
        if tok_q:
            if not hmac.compare_digest(tok_q, self.server.session_token):
                self._send_json(401, {"status": "BLOCKED", "reason": "UNAUTHORIZED", "is_authorization_or_pass": False})
                return
            self._response_started = True
            self.send_response(302)
            self.send_header("Location", "/")
            self.send_header("Set-Cookie", f"agc_studio_session={self.server.session_token}; HttpOnly; SameSite=Strict; Path=/")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        if self._authenticate_request(allow_header=False) is None:
            self._send_json(401, {"status": "BLOCKED", "reason": "UNAUTHORIZED", "is_authorization_or_pass": False})
            return
        html_text = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        rendered = html_text.replace("__AGC_CSRF__", self.server.csrf_token).encode("utf-8")
        self._send_bytes(200, "text/html; charset=utf-8", rendered, {"Content-Security-Policy": CSP_HEADER})

    def _serve_static(self, filename: str, content_type: str) -> None:
        if self._authenticate_request(allow_header=False) is None:
            self._send_json(401, {"status": "BLOCKED", "reason": "UNAUTHORIZED", "is_authorization_or_pass": False})
            return
        target = resolve_safe_path(STATIC_DIR, filename)
        if not target.is_file():
            self._send_json(404, {"status": "BLOCKED", "reason": "DOC_NOT_FOUND", "is_authorization_or_pass": False})
            return
        self._send_bytes(200, content_type, target.read_bytes(), {"Content-Security-Policy": CSP_HEADER})

    def _skill_dir_for_name_with_prefix(
        self, lib_dir: Path, roots: dict[str, Path], name: str
    ) -> tuple[Path, Path, tuple[Path, bytes, bool] | None]:
        return resolve_catalog_skill_dir_with_prefix(lib_dir, roots, name)

    def _workflow_target_for_name(self, lib_dir: Path, roots: dict[str, Path], name: str) -> Path:
        return resolve_catalog_workflow_path(lib_dir, roots, name)

    def _handle_get_api(self, path: str, query: dict[str, list[str]]) -> None:
        cfg = self.server.config
        lib_dir, roots = resolve_runtime_roots(cfg)

        if path == "/api/overview":
            manifest, manifest_error = inspect_manifest_summary(cfg.manifest_path)
            cur_link = lib_dir.parent / "current"
            active_release = None
            mismatches: list[str] = []
            if manifest_error:
                mismatches.append(manifest_error)
            if cur_link.is_symlink():
                if not cur_link.exists():
                    mismatches.append("Active current symlink is broken/dangling.")
                elif not cur_link.is_dir():
                    mismatches.append("Active current symlink does not point to a directory.")
                else:
                    try:
                        active_release = str(cur_link.resolve())
                    except OSError:
                        active_release = None
            elif cur_link.exists():
                mismatches.append("Active current path is not a symlink.")
            elif cfg.manifest_path is not None:
                mismatches.append("Active current symlink is missing.")
            if active_release:
                target_ver = _read_release_package_version(Path(active_release))
                if not target_ver:
                    mismatches.append(f"Active current release missing package version ({active_release}).")
                elif target_ver != __version__:
                    mismatches.append(
                        f"Running package version ({__version__}) != active current release version ({target_ver})."
                    )
            if manifest is not None:
                m_ver = manifest.get("installed_version")
                if not m_ver:
                    mismatches.append("Manifest missing installed_version.")
                elif str(m_ver) != __version__:
                    mismatches.append(f"Package version ({__version__}) != manifest installed_version ({m_ver}).")
                sym = manifest.get("stable_release_symlink")
                target_val = sym.get("target") if isinstance(sym, dict) else None
                if not target_val:
                    mismatches.append("Manifest missing stable_release_symlink.target.")
                elif active_release:
                    try:
                        if str(Path(str(target_val)).resolve()) != active_release:
                            mismatches.append(
                                f"Active current symlink ({active_release}) != manifest target ({target_val})."
                            )
                    except OSError:
                        mismatches.append("Failed to resolve manifest stable_release_symlink.target.")

            catalog_error: dict[str, str] | None = None
            try:
                workflows, _ = load_catalog(lib_dir, roots)
                skills = _enriched_skills(lib_dir, roots)
                ver_code, ver_payload = verify_skills(lib_dir, roots, None)
                counts = {
                    "total": len(skills),
                    "managed": sum(1 for s in skills if s.get("ownership") == "managed"),
                    "unmanaged_library": sum(1 for s in skills if s.get("ownership") == "unmanaged_library"),
                    "external": sum(1 for s in skills if s.get("ownership") == "external"),
                    "workflows": len(workflows),
                }
            except AgcBlockedError as exc:
                err_detail = str(exc.extra.get("detail") or (json.dumps(exc.extra) if exc.extra else exc.reason))
                catalog_error = {"reason": exc.reason, "detail": err_detail}
                ver_code = exc.code
                ver_payload = {
                    "status": "BLOCKED",
                    "reason": exc.reason,
                    "detail": err_detail,
                    **exc.extra,
                    "is_authorization_or_pass": False,
                }
                counts = {
                    "total": 0,
                    "managed": 0,
                    "unmanaged_library": 0,
                    "external": 0,
                    "workflows": 0,
                }
            self._send_json(200, {
                "status": "OK",
                "is_authorization_or_pass": False,
                "advisory_note": ADVISORY_NOTE,
                "library_path": str(lib_dir),
                "source_roots": {k: str(v) for k, v in roots.items()},
                "package_version": __version__,
                "installed_version": manifest.get("installed_version") if manifest else None,
                "pinned_commit": (manifest.get("pinned_merge_commit") or manifest.get("pinned_commit")) if manifest else None,
                "active_release": active_release,
                "manifest_error": manifest_error,
                "catalog_error": catalog_error,
                "release_consistency": {"consistent": len(mismatches) == 0, "mismatches": mismatches},
                "counts": counts,
                "verify_exit_code": ver_code,
                "verify": ver_payload,
                "platform_note": "POSIX fcntl.flock write locking verified on macOS/Linux; Windows full locking support is not claimed.",
            })
            return

        if path == "/api/skills":
            skills = _filter_and_sort_skills(_enriched_skills(lib_dir, roots), query)
            self._send_json(200, {"status": "OK", "is_authorization_or_pass": False, "count": len(skills), "skills": skills})
            return

        if path.startswith("/api/skills/") and path.endswith("/files"):
            name = unquote(path[len("/api/skills/"):-len("/files")]).strip("/")
            sk_dir, limit, _ = self._skill_dir_for_name_with_prefix(lib_dir, roots, name)
            self._send_json(200, {"status": "OK", "skill": name, "files": list_safe_bundle_files(sk_dir, limit)})
            return

        if path.startswith("/api/skills/") and path.endswith("/file"):
            name = unquote(path[len("/api/skills/"):-len("/file")]).strip("/")
            rel = (query.get("path", [""])[0] or "").strip()
            sk_dir, limit, prefetched = self._skill_dir_for_name_with_prefix(lib_dir, roots, name)
            self._send_json(200, read_safe_bundle_file(sk_dir, limit, rel, prefetched=prefetched))
            return

        if path == "/api/workflows":
            workflows, skills_map = load_catalog(lib_dir, roots)
            wf_list = [workflows[k] for k in sorted(workflows)]
            self._send_json(200, {
                "status": "OK",
                "is_authorization_or_pass": False,
                "workflows": wf_list,
                "graph": build_workflow_graph(workflows, skills_map),
            })
            return

        if path.startswith("/api/workflows/") and path.endswith("/doc"):
            name = unquote(path[len("/api/workflows/"):-len("/doc")]).strip("/")
            target = self._workflow_target_for_name(lib_dir, roots, name)
            text, truncated, digest = read_bounded_text_preview_with_hash(target)
            self._send_json(
                200,
                {
                    "status": "OK",
                    "workflow": name,
                    "path": str(target),
                    "sha256": digest,
                    "truncated": truncated,
                    "content": text,
                },
            )
            return

        if path == "/api/governance":
            self._send_json(200, collect_governance_overview(lib_dir, roots, cfg.manifest_path, cfg.home_dir))
            return

        if path == "/api/governance/doc":
            doc_id = (query.get("id", [""])[0] or "").strip()
            self._send_json(200, read_whitelisted_gov_file(doc_id, lib_dir, roots, cfg.manifest_path, cfg.home_dir))
            return

        if path == "/api/agents":
            self._send_json(
                200,
                collect_agent_diagnostics(lib_dir, roots, cfg.manifest_path, cfg.home_dir, cfg.which_fn, cfg.version_fn),
            )
            return

        if path == "/api/history":
            self._send_json(200, collect_history(lib_dir))
            return

        self._send_json(404, {"status": "BLOCKED", "reason": "UNKNOWN_ENDPOINT", "is_authorization_or_pass": False})

    def _opt_raw_str(self, body: dict[str, Any], key: str) -> str | None:
        if key not in body or body[key] is None:
            return None
        val = body[key]
        if not isinstance(val, str):
            raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail=f"Field '{key}' must be a string.")
        return val

    def _opt_str(self, body: dict[str, Any], key: str) -> str | None:
        val = self._opt_raw_str(body, key)
        if val is None:
            return None
        s = val.strip()
        return s or None

    def _req_str(self, body: dict[str, Any], key: str, reason: str = "INVALID_REQUEST_BODY") -> str:
        val = self._opt_str(body, key)
        if not val:
            raise AgcBlockedError(reason, code=2, detail=f"Field '{key}' is required.")
        return val

    def _opt_bool(self, body: dict[str, Any], key: str, default: bool | None = False) -> bool | None:
        if key not in body:
            return default
        val = body[key]
        if not isinstance(val, bool):
            raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail=f"Field '{key}' must be a boolean.")
        return val

    def _dispatch_post_mutation(self, path: str, lib_dir: Path, roots: dict[str, Path], body: dict[str, Any]) -> None:
        if path == "/api/skills/install":
            source = self._req_str(body, "source", reason="SOURCE_REQUIRED")
            payload = install_skill(
                lib_dir,
                roots,
                source,
                self._opt_str(body, "skill"),
                self._opt_str(body, "ref"),
                self._opt_str(body, "subpath"),
                bool(self._opt_bool(body, "allow_unlicensed", False)),
                expected_package_sha256=self._opt_raw_str(body, "expected_package_sha256"),
                expected_payload_sha256=self._opt_raw_str(body, "expected_payload_sha256"),
                expected_license_sha256=self._opt_raw_str(body, "expected_license_sha256"),
                expected_commit=self._opt_raw_str(body, "expected_commit"),
                cancel_event=self.server.cancel_event,
                commit_context=self.server.commit_guard,
            )
            self._send_json(200, payload)
            return

        if path == "/api/skills/adopt":
            skill = self._req_str(body, "skill")
            self._send_json(
                200,
                adopt_skill(
                    lib_dir,
                    roots,
                    skill,
                    bool(self._opt_bool(body, "allow_unlicensed", False)),
                    commit_context=self.server.commit_guard,
                ),
            )
            return

        if path == "/api/skills/update":
            skill = self._req_str(body, "skill")
            allow_unlic = self._opt_bool(body, "allow_unlicensed", None)
            payload = update_skill(
                lib_dir,
                roots,
                skill,
                self._opt_str(body, "ref"),
                self._opt_str(body, "source_override"),
                allow_unlic,
                cancel_event=self.server.cancel_event,
                commit_context=self.server.commit_guard,
            )
            self._send_json(200, payload)
            return

        if path == "/api/skills/rollback":
            skill = self._req_str(body, "skill")
            self._send_json(
                200,
                rollback_skill(
                    lib_dir,
                    roots,
                    skill,
                    self._opt_str(body, "rev_id"),
                    cancel_event=self.server.cancel_event,
                    commit_context=self.server.commit_guard,
                ),
            )
            return

        if path == "/api/skills/uninstall":
            skill = self._req_str(body, "skill")
            self._send_json(
                200,
                uninstall_skill(
                    lib_dir,
                    roots,
                    skill,
                    bool(self._opt_bool(body, "keep_backup", False)),
                    cancel_event=self.server.cancel_event,
                    commit_context=self.server.commit_guard,
                ),
            )
            return

    def _handle_post_api(self, path: str) -> None:
        cfg = self.server.config
        lib_dir, roots = resolve_runtime_roots(cfg)
        body = self._read_json_body()

        if path in MUTATION_ENDPOINTS:
            if not self.server.begin_mutation():
                self._send_json(503, {"status": "BLOCKED", "reason": "SERVER_SHUTTING_DOWN", "is_authorization_or_pass": False})
                return
            try:
                self._dispatch_post_mutation(path, lib_dir, roots, body)
            finally:
                self.server.end_mutation()
            return

        if path == "/api/skills/search":
            source = self._req_str(body, "source", reason="SOURCE_REQUIRED")
            payload = search_skills(lib_dir, roots, self._opt_str(body, "query"), source, self._opt_str(body, "domain"))
            self._send_json(200, payload)
            return

        if path == "/api/skills/inspect":
            source = self._req_str(body, "source", reason="SOURCE_REQUIRED")
            payload = inspect_skill(
                lib_dir, roots, source, self._opt_str(body, "skill"), self._opt_str(body, "ref"), self._opt_str(body, "subpath")
            )
            self._send_json(200, payload)
            return

        if path == "/api/skills/verify":
            code, payload = verify_skills(lib_dir, roots, self._opt_str(body, "skill"))
            self._send_json(200, {"exit_code": code, **payload})
            return

        self._send_json(404, {"status": "BLOCKED", "reason": "UNKNOWN_ENDPOINT", "is_authorization_or_pass": False})

    def _send_unexpected_error(self, exc: Exception) -> None:
        if getattr(self, "_response_started", False):
            return
        self._send_json(
            500,
            {
                "status": "BLOCKED",
                "reason": "UNEXPECTED_INTERNAL_ERROR",
                "detail": f"Internal server error ({type(exc).__name__})",
                "is_authorization_or_pass": False,
            },
        )

    def do_GET(self) -> None:  # noqa: N802
        self._response_started = False
        if not self._check_host():
            return
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        try:
            if parsed.path in {"/", "/index.html"}:
                self._serve_index_or_auth(query)
                return
            if parsed.path == "/styles.css":
                self._serve_static("styles.css", "text/css; charset=utf-8")
                return
            if parsed.path == "/app.js":
                self._serve_static("app.js", "application/javascript; charset=utf-8")
                return
            if parsed.path.startswith("/api/"):
                if self._authenticate_request(allow_header=True) is None:
                    self._send_json(401, {"status": "BLOCKED", "reason": "UNAUTHORIZED", "is_authorization_or_pass": False})
                    return
                self._handle_get_api(parsed.path, query)
                return
            self._send_json(404, {"status": "BLOCKED", "reason": "UNKNOWN_ENDPOINT", "is_authorization_or_pass": False})
        except AgcBlockedError as exc:
            self._send_blocked(exc)
        except Exception as exc:  # pragma: no cover - defensive fallback
            self._send_unexpected_error(exc)

    def do_POST(self) -> None:  # noqa: N802
        self._response_started = False
        try:
            if not self._check_host():
                return
            auth_mode = self._authenticate_request(allow_header=True)
            if auth_mode is None:
                self._send_json(401, {"status": "BLOCKED", "reason": "UNAUTHORIZED", "is_authorization_or_pass": False})
                return
            if not self._check_post_csrf_and_origin(auth_mode):
                return
            parsed = urlparse(self.path)
            self._handle_post_api(parsed.path)
        except AgcBlockedError as exc:
            self._send_blocked(exc)
        except Exception as exc:  # pragma: no cover - defensive fallback
            self._send_unexpected_error(exc)
