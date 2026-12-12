"""CLI launcher for AGC Studio optional local desktop GUI."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import webbrowser

from agc_core.resolver import AgcBlockedError
from agc_core.version import __version__

from .diagnostics import inspect_manifest_summary
from .server import ALLOWED_LOOPBACK_HOSTS, StudioConfig, create_studio_server, run_studio

CHROME_APP_BIN = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


def _default_library_path() -> Path:
    env_home = (os.environ.get("AGC_HOME") or "").strip()
    if env_home:
        return Path(env_home).expanduser() / "library"
    return Path.home() / ".local" / "share" / "agc" / "library"


def _detect_manifest_and_roots(
    lib_dir: Path, manifest_arg: Path | None, source_roots: list[str]
) -> tuple[Path | None, list[str], str | None]:
    manifest_path = manifest_arg
    if manifest_path is None:
        cand = lib_dir.parent / "INSTALL_MANIFEST.json"
        if (cand.exists() or cand.is_symlink()) and lib_dir.resolve() == (cand.parent / "library").resolve():
            manifest_path = cand

    merged_roots = list(source_roots)
    manifest_warning: str | None = None
    if manifest_path is not None:
        data, err = inspect_manifest_summary(manifest_path)
        if err:
            manifest_warning = err
        elif not merged_roots:
            raw_roots = data.get("read_only_source_roots") if isinstance(data, dict) else None
            if isinstance(raw_roots, dict):
                for alias, path_str in sorted(raw_roots.items()):
                    if isinstance(alias, str) and isinstance(path_str, str) and Path(path_str).is_dir():
                        merged_roots.append(f"{alias}={path_str}")
    return manifest_path, merged_roots, manifest_warning


def _open_window_or_browser(url: str, window_mode: bool) -> None:
    if window_mode and CHROME_APP_BIN.is_file():
        try:
            subprocess.Popen(
                [str(CHROME_APP_BIN), f"--app={url}"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return
        except OSError:
            pass
    webbrowser.open(url)


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="agc-studio", description=f"AGC Studio v{__version__} — Optional local desktop governance management UI.")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("--library", type=Path, default=_default_library_path(), help="Path to central governance library.")
    p.add_argument("--source-root", action="append", default=[], help="Trusted external root mapping as alias=/abs/path.")
    p.add_argument("--manifest", type=Path, help="Optional INSTALL_MANIFEST.json path.")
    p.add_argument("--host", default="127.0.0.1", help="Loopback bind host (127.0.0.1 or localhost only).")
    p.add_argument("--port", type=int, default=0, help="Loopback port (default 0 for ephemeral OS-assigned port).")
    p.add_argument("--window", action="store_true", help="Open standalone Chrome --app desktop window when available.")
    p.add_argument("--no-browser", action="store_true", help="Do not launch browser automatically.")
    p.add_argument("--print-url", action="store_true", help="Include authenticated 127.0.0.1 launch URL in stdout JSON.")
    return p


def main(argv: list[str] | None = None) -> int:
    """Entrypoint for `python3 -m agc_studio` / `agc-studio`."""
    args = _build_parser().parse_args(argv)
    if args.host not in ALLOWED_LOOPBACK_HOSTS:
        print(json.dumps({"status": "BLOCKED", "reason": "NON_LOOPBACK_HOST_REFUSED", "host": args.host}), file=sys.stderr)
        return 2

    manifest_path, source_roots, manifest_warning = _detect_manifest_and_roots(args.library, args.manifest, args.source_root)
    if manifest_warning:
        print(json.dumps({"status": "WARNING", "reason": "MANIFEST_UNREADABLE", "detail": manifest_warning}), file=sys.stderr, flush=True)
    config = StudioConfig(
        library_dir=args.library,
        source_specs=source_roots,
        manifest_path=manifest_path,
        host=args.host,
        port=args.port,
    )
    try:
        server = create_studio_server(config)
    except (AgcBlockedError, OSError, ValueError) as exc:
        reason = exc.reason if isinstance(exc, AgcBlockedError) else "STUDIO_INIT_FAILED"
        print(json.dumps({"status": "BLOCKED", "reason": reason, "detail": str(exc)}), file=sys.stderr)
        return 1

    url = server.auth_url()
    startup_info: dict[str, object] = {
        "status": "LISTENING",
        "host": "127.0.0.1",
        "port": server.bound_port,
        "token_required": True,
        "library": str(args.library.resolve()),
    }
    if manifest_warning:
        startup_info["manifest_warning"] = manifest_warning
    if args.print_url:
        startup_info["url"] = url
    print(json.dumps(startup_info), flush=True)

    def _handle_sig(_signum: int, _frame: object) -> None:
        server.request_shutdown()

    signals = [signal.SIGINT, signal.SIGTERM]
    if hasattr(signal, "SIGHUP"):
        signals.append(signal.SIGHUP)
    for sig in signals:
        signal.signal(sig, _handle_sig)

    if not args.no_browser:
        threading.Timer(0.15, _open_window_or_browser, args=(url, args.window)).start()

    drained = run_studio(server)
    return 0 if drained else 1


if __name__ == "__main__":
    raise SystemExit(main())
