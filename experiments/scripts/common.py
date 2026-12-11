"""Shared isolation, snapshot, CLI runner, parsing, and sanitization helpers for AGC Phase 2 experiments."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = REPO_ROOT / "experiments" / "results"
FIXTURES_DIR = REPO_ROOT / "experiments" / "fixtures"


def get_raw_dir(name: str) -> Path:
    """Return a temporary raw-capture directory outside the public repository."""
    base = Path(os.environ.get("AGC_EXP_RAW_DIR", tempfile.gettempdir())) / "agc-exp-raw" / name
    base.mkdir(parents=True, exist_ok=True)
    return base

PAID_API_ENV_VARS = (
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "OPENROUTER_API_KEY",
    "KIMI_API_KEY",
    "KIMI_CODE_API_KEY",
    "MOONSHOT_API_KEY",
    "OPENCODE_API_KEY",
)

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
SECRET_RE = re.compile(r"(?:sk-[A-Za-z0-9]{12,}|ghp_[A-Za-z0-9]{12,}|AIza[0-9A-Za-z\-_]{12,})")


def assert_no_paid_api_env() -> dict[str, Any]:
    """Fail closed if any paid LLM API environment variable is unexpectedly set."""
    present = [var for var in PAID_API_ENV_VARS if os.environ.get(var)]
    if present:
        raise RuntimeError(f"Paid API env vars must be unset under zero-cash policy: {present}")
    return {"paid_api_env_unset": True, "checked_vars": len(PAID_API_ENV_VARS)}


def _hash_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _live_config_targets() -> list[Path]:
    home = Path.home()
    targets: list[Path] = []
    gemini_cfg = home / ".gemini" / "config"
    if gemini_cfg.exists():
        for p in sorted(gemini_cfg.rglob("*")):
            if p.is_file() or p.is_symlink():
                targets.append(p)
    for rel in (
        ".gemini/antigravity-cli/settings.json",
        ".omp/agent/settings.yml",
        ".omp/agent/settings.json",
        ".codex/config.toml",
    ):
        p = home / rel
        if p.exists() or p.is_symlink():
            targets.append(p)
    return targets


def snapshot_live_configs() -> dict[str, dict[str, Any]]:
    """Capture SHA256 hashes (or symlink targets) of live global configs without storing raw paths."""
    snap: dict[str, dict[str, Any]] = {}
    home = Path.home()
    for p in _live_config_targets():
        rel_key = str(p.relative_to(home))
        try:
            if p.is_symlink():
                target = os.readlink(p)
                resolved_hash = _hash_file(p.resolve()) if p.resolve().is_file() else None
                snap[rel_key] = {
                    "type": "symlink",
                    "target_sha256": hashlib.sha256(target.encode()).hexdigest(),
                    "content_sha256": resolved_hash,
                }
            elif p.is_file():
                snap[rel_key] = {"type": "file", "content_sha256": _hash_file(p)}
        except OSError as exc:
            snap[rel_key] = {"type": "unreadable", "error": type(exc).__name__}
    return snap


def assert_live_configs_unchanged(before: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Compare current live global config snapshot against `before` and fail immediately on any change."""
    after = snapshot_live_configs()
    if before != after:
        before_keys = set(before)
        after_keys = set(after)
        added = sorted(after_keys - before_keys)
        removed = sorted(before_keys - after_keys)
        changed = sorted(k for k in before_keys & after_keys if before[k] != after[k])
        raise RuntimeError(
            f"Live global config mutation detected! added={len(added)} removed={len(removed)} changed={changed}"
        )
    return {"live_config_unchanged": True, "checked_targets": len(after)}


def make_isolated_git_repo(prefix: str = "agc-exp-") -> Path:
    """Create a disposable temporary directory with an initialized local git repository."""
    tmp_dir = Path(tempfile.mkdtemp(prefix=prefix, dir="/tmp")).resolve()
    subprocess.run(["git", "init", "-q"], cwd=tmp_dir, check=True)
    subprocess.run(["git", "config", "user.name", "AGC Experiment"], cwd=tmp_dir, check=True)
    subprocess.run(["git", "config", "user.email", "agc-exp@example.invalid"], cwd=tmp_dir, check=True)
    (tmp_dir / ".gitkeep").write_text("agc\n", encoding="utf-8")
    subprocess.run(["git", "add", ".gitkeep"], cwd=tmp_dir, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=tmp_dir, check=True)
    return tmp_dir


def write_omp_overlay(path: Path) -> Path:
    """Write a safe temporary OMP YAML overlay disabling retries, fallbacks, compaction, advisor, and memory."""
    overlay_yaml = (
        "retry:\n"
        "  enabled: false\n"
        "  maxRetries: 0\n"
        "  modelFallback: false\n"
        "  usageAwareFallback: false\n"
        "  waitForUsageReset: false\n"
        "contextPromotion:\n"
        "  enabled: false\n"
        "compaction:\n"
        "  enabled: false\n"
        "  asyncEnabled: false\n"
        "advisor:\n"
        "  enabled: false\n"
        "memory:\n"
        "  backend: 'off'\n"
        "workspace:\n"
        "  additionalDirectories: []\n"
    )
    path.write_text(overlay_yaml, encoding="utf-8")
    return path


def sanitize_text(text: str, extra_roots: list[Path | str] | None = None) -> str:
    """Scrub local home paths, temporary workspace paths, emails, and secret-like strings."""
    if not text:
        return ""
    out = text
    home_str = str(Path.home())
    if home_str:
        out = out.replace(home_str, "<HOME>")
    if extra_roots:
        for root in sorted((str(Path(r).resolve()) for r in extra_roots if r), key=len, reverse=True):
            out = out.replace(root, "<WORKSPACE>")
            # Also catch unresolved /tmp/... vs /private/tmp/... forms on macOS
            if root.startswith("/private/tmp/"):
                out = out.replace(root.removeprefix("/private"), "<WORKSPACE>")
    out = re.sub(r"/tmp/agc-[A-Za-z0-9_.-]+", "<WORKSPACE>", out)
    out = re.sub(r"/private/tmp/agc-[A-Za-z0-9_.-]+", "<WORKSPACE>", out)
    out = re.sub(r"\.gemini/[^/\s\"']+/brain/[0-9a-f-]+", "<AGY_BRAIN>", out)
    out = re.sub(r"\.gemini/[^/\s\"']+/brain", "<AGY_BRAIN>", out)
    out = EMAIL_RE.sub("<REDACTED_EMAIL>", out)
    out = SECRET_RE.sub("<REDACTED_SECRET>", out)
    return out


def sanitize_obj(obj: Any, extra_roots: list[Path | str] | None = None) -> Any:
    """Recursively sanitize strings in JSON-serializable structures."""
    if isinstance(obj, str):
        return sanitize_text(obj, extra_roots)
    if isinstance(obj, list):
        return [sanitize_obj(x, extra_roots) for x in obj]
    if isinstance(obj, dict):
        return {sanitize_text(str(k), extra_roots): sanitize_obj(v, extra_roots) for k, v in obj.items()}
    return obj


def _extract_text_blocks(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text", "")))
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(p for p in parts if p)
    return ""


def parse_agy_stream_json(raw_text: str, extra_roots: list[Path | str] | None = None) -> dict[str, Any]:
    """Parse `agy --output-format stream-json` NDJSON into sanitized runtime telemetry."""
    conversation_id: str | None = None
    init_info: dict[str, Any] = {}
    tool_calls: list[dict[str, Any]] = []
    seen_tool_steps: set[tuple[Any, Any]] = set()
    result_info: dict[str, Any] = {}
    assistant_texts: list[str] = []
    delta_chunks: list[str] = []
    errors: list[str] = []
    event_types: list[str] = []

    for line in raw_text.splitlines():
        line = line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue

        ev_type = ev.get("event") or ev.get("type") or "unknown"
        event_types.append(str(ev_type))

        if not conversation_id:
            conversation_id = ev.get("conversation_id") or ev.get("session_id")

        if ev_type == "init":
            payload = ev.get("init") if isinstance(ev.get("init"), dict) else ev
            tools_val = payload.get("tools")
            init_info = {
                "agent": payload.get("agent"),
                "model": payload.get("model"),
                "mode": payload.get("mode") or payload.get("permission_mode"),
                "expanded_commands": payload.get("expanded_commands"),
                "tools_count": len(tools_val) if isinstance(tools_val, list) else None,
            }

        elif ev_type == "step_update":
            su = ev.get("step_update") if isinstance(ev.get("step_update"), dict) else ev
            if not conversation_id and su.get("conversation_id"):
                conversation_id = su.get("conversation_id")
            if su.get("step_type") == "tool" and su.get("state") in ("DONE", "ERROR"):
                info = su.get("tool_info") if isinstance(su.get("tool_info"), dict) else {}
                tname = info.get("name") or su.get("tool_name")
                targs = info.get("parameters") or info.get("arguments") or {}
                step_key = (su.get("step_index"), tname)
                if step_key not in seen_tool_steps:
                    seen_tool_steps.add(step_key)
                    tool_calls.append({"name": tname, "args": sanitize_obj(targs, extra_roots)})
            elif su.get("step_type") == "agent_response" and su.get("text_delta"):
                delta_chunks.append(str(su["text_delta"]))

        elif ev_type == "result":
            res_payload = ev.get("result") if isinstance(ev.get("result"), dict) else ev
            if not conversation_id and res_payload.get("conversation_id"):
                conversation_id = res_payload.get("conversation_id")
            result_info = {
                "status": res_payload.get("status") or ("ERROR" if res_payload.get("is_error") else "SUCCESS"),
                "num_turns": res_payload.get("num_turns"),
                "denied_actions": res_payload.get("denied_actions"),
                "usage": res_payload.get("usage"),
            }
            resp = res_payload.get("response") or res_payload.get("result")
            if resp and isinstance(resp, str):
                assistant_texts.append(resp)

        if ev_type == "error" or ev.get("error"):
            errors.append(sanitize_text(str(ev.get("error") or ev.get("message") or ev), extra_roots))

    final_raw = assistant_texts[-1] if assistant_texts else "".join(delta_chunks)
    final_text = sanitize_text(final_raw, extra_roots)
    return {
        "conversation_id_present": bool(conversation_id),
        "conversation_id_raw": conversation_id,
        "init": sanitize_obj(init_info, extra_roots),
        "tool_calls": tool_calls,
        "result": result_info,
        "final_text": final_text,
        "errors": errors,
        "event_count": len(event_types),
    }


def parse_omp_jsonl(raw_text: str, extra_roots: list[Path | str] | None = None) -> dict[str, Any]:
    """Parse `omp --mode json` JSONL events into sanitized telemetry."""
    provider: str | None = None
    model: str | None = None
    tool_calls: list[dict[str, Any]] = []
    assistant_texts: list[str] = []
    errors: list[str] = []
    event_count = 0

    for line in raw_text.splitlines():
        line = line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        event_count += 1
        ev_type = ev.get("type")

        if ev.get("provider"):
            provider = str(ev["provider"])
        if ev.get("model"):
            model = str(ev["model"])

        if ev_type in ("tool_execution_start", "tool_call"):
            tool_calls.append(
                {
                    "name": ev.get("toolName") or ev.get("name"),
                    "args": sanitize_obj(ev.get("args") or ev.get("input") or {}, extra_roots),
                }
            )

        msg = ev.get("message")
        if isinstance(msg, dict) and msg.get("role") == "assistant":
            if msg.get("provider"):
                provider = str(msg["provider"])
            if msg.get("model"):
                model = str(msg["model"])
            content = msg.get("content")
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict):
                        btype = block.get("type")
                        if btype in ("toolCall", "tool_use"):
                            tool_calls.append(
                                {
                                    "name": block.get("name"),
                                    "args": sanitize_obj(block.get("arguments") or block.get("input") or {}, extra_roots),
                                }
                            )
                        elif btype == "text" and block.get("text"):
                            assistant_texts.append(str(block["text"]))
            elif isinstance(content, str) and content:
                assistant_texts.append(content)
            if msg.get("errorMessage"):
                errors.append(sanitize_text(str(msg["errorMessage"]), extra_roots))

        if ev_type == "error" or ev.get("error"):
            errors.append(sanitize_text(str(ev.get("error") or ev.get("message") or ev), extra_roots))

    # Deduplicate consecutive identical tool calls emitted across message_end + tool_execution_start
    dedup_tools: list[dict[str, Any]] = []
    seen_sigs: set[str] = set()
    for tc in tool_calls:
        sig = json.dumps(tc, sort_keys=True)
        if sig not in seen_sigs:
            seen_sigs.add(sig)
            dedup_tools.append(tc)

    return {
        "provider": provider,
        "model": model,
        "tool_calls": dedup_tools,
        "final_text": sanitize_text(assistant_texts[-1] if assistant_texts else "", extra_roots),
        "errors": errors,
        "event_count": event_count,
    }


def parse_codex_jsonl(raw_text: str, extra_roots: list[Path | str] | None = None) -> dict[str, Any]:
    """Parse `codex exec --json` JSONL events into sanitized telemetry."""
    thread_started = False
    turn_completed = False
    actions: list[dict[str, Any]] = []
    assistant_texts: list[str] = []
    errors: list[str] = []
    event_count = 0

    for line in raw_text.splitlines():
        line = line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        event_count += 1
        ev_type = str(ev.get("type", ""))

        if ev_type == "thread.started":
            thread_started = True
        elif ev_type == "turn.completed":
            turn_completed = True
        elif ev_type in ("turn.failed", "error"):
            errors.append(sanitize_text(str(ev.get("error") or ev.get("message") or ev), extra_roots))

        item = ev.get("item")
        if isinstance(item, dict) and ev_type == "item.completed":
            itype = item.get("type")
            if itype == "agent_message" and item.get("text"):
                assistant_texts.append(str(item["text"]))
            elif itype in ("command_execution", "mcp_tool_call", "file_change", "tool_call"):
                actions.append(
                    {
                        "type": itype,
                        "command": sanitize_text(str(item.get("command", "")), extra_roots),
                        "status": item.get("status"),
                        "exit_code": item.get("exit_code"),
                        "output_excerpt": sanitize_text(str(item.get("aggregated_output", ""))[:300], extra_roots),
                    }
                )

    return {
        "thread_started": thread_started,
        "turn_completed": turn_completed,
        "actions": actions,
        "final_text": sanitize_text(assistant_texts[-1] if assistant_texts else "", extra_roots),
        "errors": errors,
        "event_count": event_count,
    }


def cleanup_agy_conversation(conv_id: str | None) -> bool:
    """Delete an ephemeral Antigravity conversation created during testing."""
    if not conv_id:
        return False
    res = subprocess.run(
        ["agy", "conversations", "clean", "--yes", conv_id],
        capture_output=True,
        text=True,
        check=False,
    )
    return res.returncode == 0


def cleanup_temp_dir(path: Path | None) -> None:
    """Safely remove a temporary workspace directory."""
    if path and path.exists() and str(path.resolve()).startswith(("/tmp/", "/private/tmp/")):
        shutil.rmtree(path, ignore_errors=True)


def write_sanitized_result(filename: str, data: dict[str, Any], extra_roots: list[Path | str] | None = None) -> Path:
    """Sanitize and write a JSON result artifact under `experiments/results/`."""
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = RESULTS_DIR / filename
    clean = sanitize_obj(data, extra_roots)
    # Strip raw conversation IDs before persisting
    def _strip_raw_ids(node: Any) -> Any:
        if isinstance(node, dict):
            return {k: _strip_raw_ids(v) for k, v in node.items() if k != "conversation_id_raw"}
        if isinstance(node, list):
            return [_strip_raw_ids(x) for x in node]
        return node

    out_path.write_text(json.dumps(_strip_raw_ids(clean), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return out_path
