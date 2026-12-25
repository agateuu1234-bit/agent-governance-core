"""Bounded subprocess, pinned loopback/SNI HTTPS HTTP, JSONL tool audit, and cache IO for AI-min."""
from __future__ import annotations

import hashlib
import hmac
import http.client
import ipaddress
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import threading
import time
from typing import Any
from urllib.parse import urlparse

from .resolver import AgcBlockedError

MAX_AI_OUTPUT_BYTES = 128 * 1024
MAX_SUBPROCESS_OUTPUT_BYTES = 2 * 1024 * 1024
DIR_FLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | os.O_NOFOLLOW


def canon_json(obj: Any) -> bytes:
    """Serialize object deterministically as UTF-8 JSON bytes."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sha256_bytes(data: bytes) -> str:
    """Return hex SHA-256 digest of bytes."""
    return hashlib.sha256(data).hexdigest()


def normalize_endpoint(endpoint: str | None) -> str | None:
    """Validate and normalize HTTP/HTTPS endpoint URL (with query, without credentials)."""
    if not endpoint:
        return None
    p = urlparse(endpoint.strip())
    if p.scheme not in {"http", "https"} or not p.hostname or p.username is not None or p.password is not None:
        raise AgcBlockedError("AI_REMOTE_ENDPOINT_BLOCKED", code=1, detail="Invalid endpoint URL or embedded credentials.")
    port = f":{p.port}" if p.port is not None else ""
    host = f"[{p.hostname}]" if ":" in p.hostname else p.hostname.lower()
    query = f"?{p.query}" if p.query else ""
    return f"{p.scheme}://{host}{port}{p.path or '/'}{query}"


def effective_hmac_key(cache_hmac_key: bytes | str | None) -> bytes | None:
    """Resolve optional cache HMAC key from argument or AGC_AI_CACHE_KEY."""
    raw = cache_hmac_key if cache_hmac_key is not None else os.environ.get("AGC_AI_CACHE_KEY")
    if raw is None or raw == "" or raw == b"":
        return None
    return raw.encode("utf-8") if isinstance(raw, str) else bytes(raw)


def _cache_mac(key: bytes, cache_key: str, raw_response: str, data: dict[str, Any]) -> str:
    return hmac.new(key, canon_json({"cache_key": cache_key, "raw_response": raw_response, "data": data}), hashlib.sha256).hexdigest()


def read_cache_entry(
    cache_dir: Path | None, cache_key: str, allowed_keys: frozenset[str],
    hmac_key: bytes | None, parser_fn: Any,
) -> tuple[dict[str, Any], bool] | None:
    """Read and validate cached entry via dir_fd + O_NOFOLLOW, digest, and optional HMAC."""
    if cache_dir is None:
        return None
    root_fd = -1
    try:
        root_fd = os.open(str(cache_dir.resolve()), DIR_FLAGS)
        lfd = os.open(f"{cache_key}.json", os.O_RDONLY | os.O_NOFOLLOW, dir_fd=root_fd)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise AgcBlockedError("AI_CACHE_TAMPERED", code=1, detail=f"Unsafe cache file: {exc}") from exc
    finally:
        if root_fd >= 0:
            os.close(root_fd)
    with os.fdopen(lfd, "rb") as fh:
        raw = fh.read(MAX_AI_OUTPUT_BYTES * 2 + 1)
    if len(raw) > MAX_AI_OUTPUT_BYTES * 2:
        raise AgcBlockedError("AI_CACHE_TAMPERED", code=1, detail="Cache entry exceeds size limit.")
    try:
        entry = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AgcBlockedError("AI_CACHE_TAMPERED", code=1, detail=f"Corrupt cache entry: {exc}") from exc
    if not isinstance(entry, dict) or entry.get("cache_key") != cache_key:
        raise AgcBlockedError("AI_CACHE_TAMPERED", code=1, detail="Cache key mismatch.")
    raw_resp = entry.get("raw_response")
    parsed = parser_fn(raw_resp, allowed_keys=allowed_keys)
    if entry.get("payload_sha256") != sha256_bytes(canon_json(parsed)):
        raise AgcBlockedError("AI_CACHE_TAMPERED", code=1, detail="Cache payload_sha256 mismatch.")
    if hmac_key is None:
        return parsed, False
    mac = entry.get("payload_mac")
    if not isinstance(mac, str) or not hmac.compare_digest(mac, _cache_mac(hmac_key, cache_key, raw_resp, parsed)):
        raise AgcBlockedError("AI_CACHE_TAMPERED", code=1, detail="Cache HMAC verification failed.")
    return parsed, True


def write_cache_entry(cache_dir: Path | None, cache_key: str, raw_resp: str, data: dict[str, Any], hmac_key: bytes | None) -> None:
    """Atomically write cache entry with O_NOFOLLOW inside resolved cache_dir."""
    if cache_dir is None:
        return
    cache_dir.mkdir(parents=True, exist_ok=True)
    entry: dict[str, Any] = {
        "cache_key": cache_key, "payload_sha256": sha256_bytes(canon_json(data)),
        "raw_response": raw_resp, "data": data,
    }
    if hmac_key is not None:
        entry["payload_mac"] = _cache_mac(hmac_key, cache_key, raw_resp, data)
    pfd = os.open(str(cache_dir.resolve()), DIR_FLAGS)
    tmp_name = f".agc-cache-{os.getpid()}-{os.urandom(5).hex()}"
    try:
        tfd = os.open(tmp_name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=pfd)
        with os.fdopen(tfd, "wb") as fh:
            fh.write(canon_json(entry))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, f"{cache_key}.json", src_dir_fd=pfd, dst_dir_fd=pfd)
    finally:
        try:
            os.unlink(tmp_name, dir_fd=pfd)
        except OSError:
            pass
        os.close(pfd)


def _check_single_tool_event(ev: dict[str, Any], allowed_tools: frozenset[str], roots: list[Path]) -> None:
    tname = str(ev.get("toolName") or "")
    if tname not in allowed_tools:
        raise AgcBlockedError("AI_ISOLATION_VIOLATION", code=1, detail=f"Unexpected tool call: {tname!r}")
    args = ev.get("args")
    if not isinstance(args, dict):
        return
    p_val = args.get("path") or args.get("Path")
    if isinstance(p_val, str) and p_val.strip():
        cand = Path(p_val).resolve()
        if not any(cand.is_relative_to(r) for r in roots):
            raise AgcBlockedError("AI_ISOLATION_VIOLATION", code=1, detail=f"Tool read escaped trusted roots: {p_val}")


def audit_jsonl_tool_events(stdout_text: str, *, allowed_tools: frozenset[str], trusted_roots: dict[str, Path]) -> None:
    """Defense-in-depth audit rejecting unexpected tool calls or out-of-root paths in JSONL."""
    roots = [r.resolve() for r in trusted_roots.values()]
    for line in stdout_text.splitlines():
        if not line.strip():
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(ev, dict) and ev.get("type") == "tool_execution_start":
            _check_single_tool_event(ev, allowed_tools, roots)


def _cleanup_proc(proc: subprocess.Popen[bytes], threads: list[threading.Thread], *, drain_first: bool = False) -> None:
    if drain_first:
        # On normal exit, join drain threads through EOF before closing pipes so unread bytes are never dropped.
        for thr in threads:
            thr.join(timeout=2)
    if proc.poll() is None:
        proc.kill()
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        pass
    for pipe in (proc.stdin, proc.stdout, proc.stderr):
        if pipe is not None:
            try:
                pipe.close()
            except OSError:
                pass
    if not drain_first:
        for thr in threads:
            thr.join(timeout=2)


def run_subprocess_bounded(argv: list[str], prompt: str, timeout_seconds: float) -> str:
    """Run subprocess with shell=False, whole-call monotonic deadline, and 2 MiB output cap."""
    proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, shell=False)
    out_buf: list[bytes] = []
    err_buf: list[bytes] = []
    overflow = threading.Event()
    deadline = time.monotonic() + min(max(float(timeout_seconds), 0.1), 300.0)

    def _writer() -> None:
        assert proc.stdin is not None
        try:
            proc.stdin.write(prompt.encode("utf-8"))
            proc.stdin.close()
        except (BrokenPipeError, OSError, ValueError):
            pass

    def _drain(stream: Any, target: list[bytes]) -> None:
        total = 0
        try:
            while True:
                chunk = stream.read(16384)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_SUBPROCESS_OUTPUT_BYTES:
                    overflow.set()
                    proc.kill()
                    break
                target.append(chunk)
        except (OSError, ValueError):
            pass

    threads = [
        threading.Thread(target=_writer, daemon=True),
        threading.Thread(target=_drain, args=(proc.stdout, out_buf), daemon=True),
        threading.Thread(target=_drain, args=(proc.stderr, err_buf), daemon=True),
    ]
    for thr in threads:
        thr.start()
    try:
        remaining = max(0.01, deadline - time.monotonic())
        rc = proc.wait(timeout=remaining)
    except subprocess.TimeoutExpired as exc:
        _cleanup_proc(proc, threads)
        raise AgcBlockedError("AI_OUTPUT_TOO_LARGE", code=1, detail="AI subprocess timed out.") from exc
    _cleanup_proc(proc, threads, drain_first=not overflow.is_set())
    if overflow.is_set():
        raise AgcBlockedError("AI_OUTPUT_TOO_LARGE", code=1, detail="AI subprocess output exceeded 2 MiB cap.")
    if rc != 0:
        raise AgcBlockedError("AI_BACKEND_FAILED", code=1, detail=f"Backend exited {rc}")
    return b"".join(out_buf).decode("utf-8", errors="replace")


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """Connect to a verified pinned IP while verifying TLS cert/SNI against original hostname."""

    def __init__(self, pinned_ip: str, port: int, *, sni_host: str, timeout: float, context: ssl.SSLContext) -> None:
        super().__init__(pinned_ip, port, timeout=timeout, context=context)
        self._pinned_ip = pinned_ip
        self._sni_host = sni_host

    def connect(self) -> None:
        raw_sock = socket.create_connection((self._pinned_ip, self.port), self.timeout, self.source_address)
        self.sock = self._context.wrap_socket(raw_sock, server_hostname=self._sni_host)


def _resolve_pinned_endpoint(endpoint: str, allow_remote_http: bool) -> tuple[str, str, str, int, str, str]:
    norm = normalize_endpoint(endpoint)
    assert norm is not None
    p = urlparse(norm)
    host = p.hostname or ""
    port = p.port or (443 if p.scheme == "https" else 80)
    path = f"{p.path or '/'}" + (f"?{p.query}" if p.query else "")
    ips = [info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
    if not ips:
        raise AgcBlockedError("AI_REMOTE_ENDPOINT_BLOCKED", code=1, detail="Endpoint failed DNS resolution.")
    if not all(ipaddress.ip_address(ip).is_loopback for ip in ips):
        if not allow_remote_http:
            raise AgcBlockedError("AI_REMOTE_ENDPOINT_BLOCKED", code=1, detail="Non-loopback endpoint blocked.")
        if p.scheme != "https":
            raise AgcBlockedError("AI_REMOTE_HTTP_INSECURE", code=1, detail="Remote endpoint requires HTTPS.")
    host_hdr = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
    return p.scheme, host, ips[0], port, path, host_hdr


def _extract_http_text(raw_body: bytes) -> str:
    try:
        obj = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AgcBlockedError("AI_SCHEMA_VIOLATION", code=2, detail=f"Invalid HTTP JSON response: {exc}") from exc
    if isinstance(obj, dict):
        choices = obj.get("choices")
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            msg = choices[0].get("message")
            if isinstance(msg, dict) and isinstance(msg.get("content"), str):
                return msg["content"]
        if isinstance(obj.get("response"), str):
            return obj["response"]
        msg = obj.get("message")
        if isinstance(msg, dict) and isinstance(msg.get("content"), str):
            return msg["content"]
    raise AgcBlockedError("AI_SCHEMA_VIOLATION", code=2, detail="Unrecognized local_http response format.")


def call_local_http(endpoint: str, model: str, prompt: str, *, allow_remote_http: bool, timeout_seconds: float) -> str:
    """POST to pinned loopback (or SNI-verified HTTPS remote) endpoint bypassing environment proxies."""
    scheme, host, ip, port, path, host_hdr = _resolve_pinned_endpoint(endpoint, allow_remote_http)
    payload = json.dumps({"model": model, "prompt": prompt, "messages": [{"role": "user", "content": prompt}], "stream": False}).encode("utf-8")
    timeout = min(max(float(timeout_seconds), 0.1), 300.0)
    conn: http.client.HTTPConnection = (
        _PinnedHTTPSConnection(ip, port, sni_host=host, timeout=timeout, context=ssl.create_default_context())
        if scheme == "https" else http.client.HTTPConnection(ip, port, timeout=timeout)
    )
    try:
        conn.request("POST", path, body=payload, headers={"Host": host_hdr, "Content-Type": "application/json", "Content-Length": str(len(payload))})
        resp = conn.getresponse()
        if 300 <= resp.status < 400:
            raise AgcBlockedError("AI_REDIRECT_BLOCKED", code=1, detail=f"Blocked HTTP redirect {resp.status}.")
        if resp.status >= 400:
            raise AgcBlockedError("AI_BACKEND_FAILED", code=1, detail=f"HTTP endpoint returned {resp.status}.")
        data = resp.read(MAX_AI_OUTPUT_BYTES + 1)
        if len(data) > MAX_AI_OUTPUT_BYTES:
            raise AgcBlockedError("AI_OUTPUT_TOO_LARGE", code=2, detail="HTTP response exceeded size cap.")
        return _extract_http_text(data)
    finally:
        conn.close()
