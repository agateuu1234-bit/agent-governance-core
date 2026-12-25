"""Loopback HTTP server and security middleware for AGC Studio GUI."""
from __future__ import annotations

from dataclasses import dataclass, field
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import json
from pathlib import Path
import secrets
import threading
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlparse

from agc_core.resolver import (
    ADVISORY_NOTE,
    AgcBlockedError,
    load_catalog,
    load_governance_bundle,
    load_lockfile,
    parse_source_roots,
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

from .ai_api import (
    handle_post_ai_plan,
    handle_post_ai_propose,
    handle_post_ai_validate_proposal,
    handle_post_benchmark_compare,
)
from .d3_api import (
    handle_adapter_switch,
    handle_onboard_apply,
    handle_onboard_preview,
    handle_profile_apply,
    handle_profile_get,
    handle_profile_preview,
)
from .diagnostics import (
    build_workflow_graph,
    collect_agent_diagnostics,
    collect_governance_overview,
    collect_history,
    list_safe_bundle_files,
    load_manifest_summary,
    read_safe_bundle_file,
    read_whitelisted_gov_file,
)
from .workflow_api import (
    handle_get_workflow_flowchart,
    handle_post_workflow_render_diff,
    handle_post_workflow_save,
    handle_post_workflow_validate,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"
STATIC_ASSETS: dict[str, tuple[str, str]] = {
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/flowchart.js": ("flowchart.js", "application/javascript; charset=utf-8"),
    "/d3_views.js": ("d3_views.js", "application/javascript; charset=utf-8"),
    "/ai_views.js": ("ai_views.js", "application/javascript; charset=utf-8"),
}
MAX_BODY_BYTES = 64 * 1024
ALLOWED_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost"})
MUTATION_ENDPOINTS = frozenset({
    "/api/skills/install",
    "/api/skills/adopt",
    "/api/skills/update",
    "/api/skills/rollback",
    "/api/skills/uninstall",
    "/api/workflows/save",
    "/api/adapters/switch",
    "/api/onboard/apply",
    "/api/profile/apply",
})
AI_STRICT_ORIGIN_ENDPOINTS = frozenset({
    "/api/ai/plan",
    "/api/ai/validate-proposal",
    "/api/benchmark/compare",
    "/api/ai/propose",
})
CSP_HEADER = (
    "default-src 'self'; script-src 'self'; style-src 'self'; "
    "img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
)

STATUS_MAP: dict[str, int] = {
    "SOURCE_REQUIRED": 400,
    "INVALID_REQUEST_BODY": 400,
    "LIBRARY_LOCK_BUSY": 409,
    "DUPLICATE_RESOURCE_NAME": 409,
    "REQUIRED_BY_WORKFLOW": 409,
    "ALREADY_MANAGED_SKILL": 409,
    "NO_ROLLBACK_REVISION": 409,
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
    "MISSING_PROFILE": 422,
    "INVALID_PROFILE": 422,
    "NO_MATCHING_ROUTE": 422,
    "MISSING_REQUIRED_POLICY_DOC": 422,
    "CATALOG_PROFILE_SCHEMA_MISMATCH": 409,
    "READ_ONLY_DERIVED_WORKFLOW": 409,
    "STALE_GRAPH": 409,
    "WORKFLOW_VALIDATION_FAILED": 422,
    "INVALID_WORKFLOW_GRAPH": 422,
    "INVALID_WORKFLOW_ID": 422,
    "UNVERIFIED_HARNESS": 403,
    "GLOBAL_SCOPE_NOT_PERMITTED": 403,
    "FORBIDDEN_ORIGIN": 403,
    "STALE_ADAPTER_TARGET": 409,
    "STALE_PROFILE": 409,
    "STALE_ONBOARDING_TARGET": 409,
    "NON_OVERRIDABLE_STRIP_CONFIRMATION_REQUIRED": 409,
    "FIRST_TAKEOVER_CONFIRMATION_REQUIRED": 409,
    "EXPECTED_HASH_REQUIRED": 400,
    "CONFIRMATION_REQUIRED": 400,
    "INLINE_PROSE_PROHIBITED": 422,
    "UNKNOWN_PROFILE_KEY": 422,
    "MISSING_CATALOG_WORKFLOW": 422,
    "MISSING_CATALOG_SKILL": 422,
    "PATH_OUTSIDE_TRUSTED_ROOTS": 403,
    "CONFLICTING_LICENSE": 403,
    "FILE_TOO_LARGE": 422,
    "BINARY_FILE_REJECTED": 422,
    "INVALID_UTF8": 422,
    "EMBEDDED_SCRIPT_DETECTED": 403,
    "PROMPT_INJECTION_MARKER": 403,
    "MISSING_BACKUP": 404,
    "POST_DEPLOY_MODIFIED": 409,
    "FOREIGN_ADAPTER_BLOCK": 409,
    "NATIVE_OVERRIDE_SHADOWS_ENTRY": 409,
    "SIZE_LIMIT_EXCEEDED": 422,
    "UNSAFE_TARGET_PATH": 403,
    "UNSUPPORTED_ADAPTER": 400,
    "INVALID_SCOPE": 400,
    "INVALID_ONBOARDING_MODE": 400,
    "PROJECT_DIR_REQUIRED": 400,
    "TARGET_PATH_CONFLICT": 409,
    "AI_OPT_IN_REQUIRED": 403,
    "AI_REMOTE_ENDPOINT_BLOCKED": 403,
    "AI_REMOTE_HTTP_INSECURE": 403,
    "AI_REDIRECT_BLOCKED": 403,
    "AI_ISOLATION_UNVERIFIED": 403,
    "AI_ISOLATION_VIOLATION": 403,
    "FORBIDDEN_TARGET_FILE": 403,
    "PROSE_MUTATION_BLOCKED": 403,
    "AI_VERDICT_OVERRIDE_BLOCKED": 403,
    "CONFIRMATION_DIGEST_REQUIRED": 400,
    "VALIDATION_CONTEXT_REQUIRED": 400,
    "AI_PLAN_MISMATCH": 409,
    "STALE_TARGET": 409,
    "TARGET_ALREADY_EXISTS": 409,
    "CONFIRMATION_DIGEST_MISMATCH": 409,
    "ROLLBACK_CONFLICT": 409,
    "AI_CACHE_TAMPERED": 409,
    "AI_INPUT_TOO_LARGE": 422,
    "AI_OUTPUT_TOO_LARGE": 422,
    "AI_SCHEMA_VIOLATION": 422,
    "INVALID_AI_SOURCE_REF": 422,
    "PARTIAL_WORKFLOW_VALIDATION": 422,
    "TARGET_IS_DIRECTORY": 422,
    "AB_CONTROL_MISMATCH": 422,
    "AB_CASE_SET_MISMATCH": 422,
    "INVALID_BENCHMARK_BUNDLE": 422,
    "AI_BACKEND_FAILED": 502,
}


@dataclass(slots=True)
class StudioConfig:
    """Runtime configuration for an isolated AGC Studio server instance."""

    library_dir: Path
    source_specs: list[str] = field(default_factory=list)
    manifest_path: Path | None = None
    profile_path: Path | None = None
    host: str = "127.0.0.1"
    port: int = 0
    home_dir: Path | None = None
    which_fn: Callable[[str], str | None] | None = None
    version_fn: Callable[[str], str | None] | None = None
    ai_backend_fn: Callable[[dict[str, Any]], Any] | None = None
    ai_cache_dir: Path | None = None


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
        self._inflight_lock = threading.Lock()
        self._inflight_cond = threading.Condition(self._inflight_lock)
        self._inflight_mutations = 0
        self._shutting_down = False
        super().__init__(server_address, StudioRequestHandler)
        self.bound_port = self.server_address[1]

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

    def drain_mutations(self, timeout: float = 30.0) -> bool:
        """Wait for active library mutations to complete before closing the server socket."""
        with self._inflight_cond:
            self._shutting_down = True
            return self._inflight_cond.wait_for(lambda: self._inflight_mutations == 0, timeout=timeout)


def create_studio_server(config: StudioConfig) -> StudioHTTPServer:
    """Validate loopback binding and instantiate a configured StudioHTTPServer."""
    if config.host not in ALLOWED_LOOPBACK_HOSTS:
        raise ValueError(f"Refusing non-loopback host '{config.host}'. Only 127.0.0.1 or localhost is permitted.")
    resolve_runtime_roots(config)
    return StudioHTTPServer(("127.0.0.1", config.port), config)


def run_studio(server: StudioHTTPServer, drain_timeout: float = 30.0) -> None:
    """Serve requests until interrupted, draining in-flight mutations before exit."""
    try:
        server.serve_forever(poll_interval=0.25)
    finally:
        server.drain_mutations(timeout=drain_timeout)
        server.server_close()


class StudioRequestHandler(BaseHTTPRequestHandler):
    """Fail-closed loopback HTTP request handler wrapping agc_core in-process."""

    server: StudioHTTPServer

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _allowed_hosts(self) -> set[str]:
        p = self.server.bound_port
        return {f"127.0.0.1:{p}", f"localhost:{p}"}

    def _allowed_origins(self) -> set[str]:
        p = self.server.bound_port
        return {f"http://127.0.0.1:{p}", f"http://localhost:{p}"}

    def _check_host(self) -> bool:
        host = (self.headers.get("Host") or "").strip()
        if host not in self._allowed_hosts():
            self._send_json(403, {"status": "BLOCKED", "reason": "FORBIDDEN_HOST", "is_authorization_or_pass": False})
            return False
        return True

    def _cookie_token(self) -> str:
        raw = self.headers.get("Cookie") or ""
        if not raw:
            return ""
        jar: cookies.SimpleCookie = cookies.SimpleCookie()
        try:
            jar.load(raw)
        except cookies.CookieError:
            return ""
        morsel = jar.get("agc_studio_session")
        return morsel.value if morsel is not None else ""

    def _is_authenticated(self, allow_header: bool = True) -> bool:
        tok = self._cookie_token()
        if tok and hmac.compare_digest(tok, self.server.session_token):
            return True
        if allow_header:
            hdr = (self.headers.get("X-AGC-Token") or "").strip()
            if hdr and hmac.compare_digest(hdr, self.server.session_token):
                return True
        return False

    def _origin_from_referer(self) -> str:
        referer = (self.headers.get("Referer") or "").strip()
        if not referer:
            return ""
        parsed = urlparse(referer)
        if parsed.scheme != "http" or not parsed.netloc or parsed.username is not None or parsed.password is not None:
            return ""
        return f"{parsed.scheme}://{parsed.netloc}"

    def _check_post_csrf_and_origin(self, path: str = "") -> bool:
        allowed = self._allowed_origins()
        origin = (self.headers.get("Origin") or "").strip()
        if origin and origin not in allowed:
            self._send_json(403, {"status": "BLOCKED", "reason": "FORBIDDEN_ORIGIN", "is_authorization_or_pass": False})
            return False
        if (path in MUTATION_ENDPOINTS or path in AI_STRICT_ORIGIN_ENDPOINTS) and not origin:
            ref_origin = self._origin_from_referer()
            if not ref_origin or ref_origin not in allowed:
                self._send_json(403, {"status": "BLOCKED", "reason": "FORBIDDEN_ORIGIN", "is_authorization_or_pass": False})
                return False
        csrf = (self.headers.get("X-AGC-CSRF") or "").strip()
        if not csrf or not hmac.compare_digest(csrf, self.server.csrf_token):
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
        if not self._is_authenticated(allow_header=False):
            self._send_json(401, {"status": "BLOCKED", "reason": "UNAUTHORIZED", "is_authorization_or_pass": False})
            return
        html_text = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        rendered = html_text.replace("__AGC_CSRF__", self.server.csrf_token).encode("utf-8")
        self._send_bytes(200, "text/html; charset=utf-8", rendered, {"Content-Security-Policy": CSP_HEADER})

    def _serve_static(self, filename: str, content_type: str) -> None:
        if not self._is_authenticated(allow_header=False):
            self._send_json(401, {"status": "BLOCKED", "reason": "UNAUTHORIZED", "is_authorization_or_pass": False})
            return
        target = resolve_safe_path(STATIC_DIR, filename)
        if not target.is_file():
            self._send_json(404, {"status": "BLOCKED", "reason": "DOC_NOT_FOUND", "is_authorization_or_pass": False})
            return
        self._send_bytes(200, content_type, target.read_bytes(), {"Content-Security-Policy": CSP_HEADER})

    def _skill_dir_for_name(self, lib_dir: Path, roots: dict[str, Path], name: str) -> tuple[Path, Path]:
        _, skills_map = load_catalog(lib_dir, roots)
        if name not in skills_map:
            raise AgcBlockedError("SKILL_NOT_FOUND", code=1, skill=name)
        sk = skills_map[name]
        src = sk["source_root"]
        target_md = resolve_safe_path(roots[src], sk["rel_path"])
        sk_dir = target_md.parent
        limit_root = sk_dir if src == "library" else roots[src]
        return sk_dir, limit_root

    def _build_overview_payload(self, cfg: StudioConfig, lib_dir: Path, roots: dict[str, Path]) -> dict[str, Any]:
        manifest = load_manifest_summary(cfg.manifest_path)
        gov_status = "OK"
        gov_error: dict[str, Any] | None = None
        bundle: dict[str, Any] | None = None
        try:
            bundle = load_governance_bundle(lib_dir, roots, profile_path=cfg.profile_path)
            workflows = bundle["workflows"]
        except AgcBlockedError as exc:
            gov_status = "BLOCKED"
            gov_error = {"reason": exc.reason, **exc.extra}
            workflows, _ = load_catalog(lib_dir, roots)
        skills = _enriched_skills(lib_dir, roots)
        ver_code, ver_payload = verify_skills(lib_dir, roots, None)
        counts = {
            "total": len(skills),
            "managed": sum(1 for s in skills if s.get("ownership") == "managed"),
            "unmanaged_library": sum(1 for s in skills if s.get("ownership") == "unmanaged_library"),
            "external": sum(1 for s in skills if s.get("ownership") == "external"),
            "workflows": len(workflows),
            "policy_docs": len(bundle["policy_docs"]) if bundle else 0,
        }
        profile_meta = (
            {
                "profile_id": bundle["profile_id"],
                "mode": bundle["governance_mode"],
                "catalog_schema": bundle["catalog_schema"],
                "policy_docs_count": len(bundle["policy_docs"]),
            }
            if bundle
            else None
        )
        return {
            "status": "OK",
            "is_authorization_or_pass": False,
            "advisory_note": ADVISORY_NOTE,
            "library_path": str(lib_dir),
            "source_roots": {k: str(v) for k, v in roots.items()},
            "installed_version": manifest.get("installed_version") if manifest else None,
            "pinned_commit": (manifest.get("pinned_merge_commit") or manifest.get("pinned_commit")) if manifest else None,
            "catalog_schema": bundle["catalog_schema"] if bundle else None,
            "governance_mode": bundle["governance_mode"] if bundle else "blocked",
            "governance_status": gov_status,
            **({"governance_error": gov_error} if gov_error else {}),
            "profile": profile_meta,
            "counts": counts,
            "verify_exit_code": ver_code,
            "verify": ver_payload,
            "platform_note": "POSIX fcntl.flock write locking verified on macOS/Linux; Windows full locking support is not claimed.",
        }

    def _handle_get_api(self, path: str, query: dict[str, list[str]]) -> None:
        cfg = self.server.config
        lib_dir, roots = resolve_runtime_roots(cfg)

        if path == "/api/overview":
            self._send_json(200, self._build_overview_payload(cfg, lib_dir, roots))
            return

        if path == "/api/skills":
            skills = _filter_and_sort_skills(_enriched_skills(lib_dir, roots), query)
            self._send_json(200, {"status": "OK", "is_authorization_or_pass": False, "count": len(skills), "skills": skills})
            return

        if path.startswith("/api/skills/") and path.endswith("/files"):
            name = unquote(path[len("/api/skills/"):-len("/files")]).strip("/")
            sk_dir, limit = self._skill_dir_for_name(lib_dir, roots, name)
            self._send_json(200, {"status": "OK", "skill": name, "files": list_safe_bundle_files(sk_dir, limit)})
            return

        if path.startswith("/api/skills/") and path.endswith("/file"):
            name = unquote(path[len("/api/skills/"):-len("/file")]).strip("/")
            rel = (query.get("path", [""])[0] or "").strip()
            sk_dir, limit = self._skill_dir_for_name(lib_dir, roots, name)
            self._send_json(200, read_safe_bundle_file(sk_dir, limit, rel))
            return

        if path == "/api/workflows":
            bundle = load_governance_bundle(lib_dir, roots, profile_path=cfg.profile_path)
            workflows, skills_map = bundle["workflows"], bundle["skills"]
            wf_list = [workflows[k] for k in sorted(workflows)]
            mode_note = (
                "MD & Skills mode (skills_only) — workflow routing is intentionally omitted."
                if bundle["governance_mode"] == "skills_only"
                else None
            )
            self._send_json(200, {
                "status": "OK",
                "is_authorization_or_pass": False,
                "catalog_schema": bundle["catalog_schema"],
                "governance_mode": bundle["governance_mode"],
                "profile_id": bundle["profile_id"],
                "routes": bundle["routes"],
                **({"mode_note": mode_note} if mode_note else {}),
                "workflows": wf_list,
                "graph": build_workflow_graph(workflows, skills_map),
            })
            return

        if path.startswith("/api/workflows/") and path.endswith("/flowchart"):
            name = unquote(path[len("/api/workflows/"):-len("/flowchart")]).strip("/")
            self._send_json(
                200,
                handle_get_workflow_flowchart(lib_dir, roots, name, profile_path=cfg.profile_path, query=query),
            )
            return

        if path.startswith("/api/workflows/") and path.endswith("/doc"):
            name = unquote(path[len("/api/workflows/"):-len("/doc")]).strip("/")
            workflows = load_governance_bundle(lib_dir, roots, profile_path=cfg.profile_path)["workflows"]
            if name not in workflows:
                raise AgcBlockedError("WORKFLOW_NOT_FOUND", code=1, workflow=name)
            wf = workflows[name]
            target = resolve_safe_path(roots[wf["source_root"]], wf["rel_path"])
            text = target.read_text(encoding="utf-8", errors="replace")
            self._send_json(200, {"status": "OK", "workflow": name, "path": str(target), "sha256": wf["sha256"], "content": text})
            return

        if path == "/api/governance":
            self._send_json(
                200,
                collect_governance_overview(lib_dir, roots, cfg.manifest_path, cfg.home_dir, profile_path=cfg.profile_path),
            )
            return

        if path == "/api/governance/doc":
            doc_id = (query.get("id", [""])[0] or "").strip()
            self._send_json(
                200,
                read_whitelisted_gov_file(doc_id, lib_dir, roots, cfg.manifest_path, cfg.home_dir, profile_path=cfg.profile_path),
            )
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

        if path == "/api/profile":
            self._send_json(200, handle_profile_get(cfg, lib_dir, roots))
            return

        self._send_json(404, {"status": "BLOCKED", "reason": "UNKNOWN_ENDPOINT", "is_authorization_or_pass": False})

    def _opt_str(self, body: dict[str, Any], key: str) -> str | None:
        val = body.get(key)
        if val is None:
            return None
        if not isinstance(val, str):
            raise AgcBlockedError("INVALID_REQUEST_BODY", code=2, detail=f"Field '{key}' must be a string.")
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
            )
            self._send_json(200, payload)
            return

        if path == "/api/skills/adopt":
            skill = self._req_str(body, "skill")
            self._send_json(200, adopt_skill(lib_dir, roots, skill, bool(self._opt_bool(body, "allow_unlicensed", False))))
            return

        if path == "/api/skills/update":
            skill = self._req_str(body, "skill")
            allow_unlic = self._opt_bool(body, "allow_unlicensed", None)
            payload = update_skill(
                lib_dir, roots, skill, self._opt_str(body, "ref"), self._opt_str(body, "source_override"), allow_unlic
            )
            self._send_json(200, payload)
            return

        if path == "/api/skills/rollback":
            skill = self._req_str(body, "skill")
            self._send_json(200, rollback_skill(lib_dir, roots, skill, self._opt_str(body, "rev_id")))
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
                    profile_path=self.server.config.profile_path,
                ),
            )
            return

        if path == "/api/workflows/save":
            self._send_json(
                200,
                handle_post_workflow_save(lib_dir, roots, body, profile_path=self.server.config.profile_path),
            )
            return

        if path == "/api/adapters/switch":
            self._send_json(200, handle_adapter_switch(self.server.config, lib_dir, body))
            return

        if path == "/api/onboard/apply":
            self._send_json(200, handle_onboard_apply(self.server.config, lib_dir, roots, body))
            return

        if path == "/api/profile/apply":
            self._send_json(200, handle_profile_apply(self.server.config, lib_dir, roots, body))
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

        if path == "/api/workflows/validate":
            self._send_json(
                200,
                handle_post_workflow_validate(lib_dir, roots, body, profile_path=cfg.profile_path),
            )
            return

        if path == "/api/workflows/render-diff":
            self._send_json(
                200,
                handle_post_workflow_render_diff(lib_dir, roots, body, profile_path=cfg.profile_path),
            )
            return

        if path == "/api/onboard/preview":
            self._send_json(200, handle_onboard_preview(cfg, lib_dir, roots, body))
            return

        if path == "/api/profile/preview":
            self._send_json(200, handle_profile_preview(cfg, lib_dir, roots, body))
            return

        if path == "/api/ai/plan":
            self._send_json(200, handle_post_ai_plan(cfg, lib_dir, roots, body))
            return

        if path == "/api/ai/validate-proposal":
            self._send_json(200, handle_post_ai_validate_proposal(cfg, lib_dir, roots, body))
            return

        if path == "/api/benchmark/compare":
            self._send_json(200, handle_post_benchmark_compare(body))
            return

        if path == "/api/ai/propose":
            self._send_json(200, handle_post_ai_propose(cfg, lib_dir, roots, body))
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
            if parsed.path in STATIC_ASSETS:
                fname, ctype = STATIC_ASSETS[parsed.path]
                self._serve_static(fname, ctype)
                return
            if parsed.path.startswith("/api/"):
                if not self._is_authenticated(allow_header=True):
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
        if not self._check_host():
            return
        if not self._is_authenticated(allow_header=True):
            self._send_json(401, {"status": "BLOCKED", "reason": "UNAUTHORIZED", "is_authorization_or_pass": False})
            return
        parsed = urlparse(self.path)
        if not self._check_post_csrf_and_origin(parsed.path):
            return
        try:
            self._handle_post_api(parsed.path)
        except AgcBlockedError as exc:
            self._send_blocked(exc)
        except Exception as exc:  # pragma: no cover - defensive fallback
            self._send_unexpected_error(exc)
