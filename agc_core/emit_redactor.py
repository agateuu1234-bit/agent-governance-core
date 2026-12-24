"""Pure emit-time path redactor with two-pass collision-free display aliasing.

Applies redaction strictly on emitted payloads, rendered text, and error
boundaries while preserving canonical raw inputs internally for analysis.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
from typing import Any

from .resolver import AgcBlockedError

_HOME_PREFIX_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:/private)?(?:/Users|/home)/[^/\s\"'`,;:\]\)\}>\\]+"
)
_BOUNDARY_LOOKAHEAD = r"(?=$|[/\\:\s\"'`,;\]\)\}>]|[.!?](?=$|[\s\"'`,;:\]\)\}>]))"


def _resolve_active_home(active_home: str | None) -> str:
    if active_home is not None:
        return active_home
    env_home = os.environ.get("HOME")
    if env_home:
        return env_home
    try:
        return str(Path.home())
    except (RuntimeError, OSError):
        return ""


def collect_home_prefixes(active_home: str | None = None) -> tuple[str, ...]:
    """Return deduplicated non-root active home prefixes sorted longest-first."""
    raw = _resolve_active_home(active_home)
    candidates: set[str] = set()
    if isinstance(raw, str):
        cleaned = raw.strip().rstrip("/")
        if cleaned and cleaned != "/":
            candidates.add(cleaned)
            try:
                resolved = str(Path(cleaned).resolve()).rstrip("/")
            except OSError:
                resolved = ""
            if resolved and resolved != "/":
                candidates.add(resolved)
    return tuple(sorted(candidates, key=lambda p: (-len(p), p)))


def _compile_home_patterns(prefixes: tuple[str, ...]) -> tuple[re.Pattern[str], ...]:
    return tuple(re.compile(re.escape(prefix) + _BOUNDARY_LOOKAHEAD) for prefix in prefixes)


def _redact_str(text: str, patterns: tuple[re.Pattern[str], ...]) -> str:
    out = text
    for pat in patterns:
        out = pat.sub("<HOME>", out)
    return _HOME_PREFIX_RE.sub("<HOME>", out)


def redact_text(text: str, *, active_home: str | None = None) -> str:
    """Redact active HOME and POSIX /Users|/home prefixes in a plain string."""
    patterns = _compile_home_patterns(collect_home_prefixes(active_home))
    return _redact_str(text, patterns)


def _collect_string(
    text: str,
    patterns: tuple[re.Pattern[str], ...],
    reserved_literals: set[str],
    base_to_raws: dict[str, set[str]],
) -> None:
    base = _redact_str(text, patterns)
    if base == text:
        reserved_literals.add(text)
    else:
        base_to_raws.setdefault(base, set()).add(text)


def _collect_pass1(
    value: Any,
    patterns: tuple[re.Pattern[str], ...],
    reserved_literals: set[str],
    base_to_raws: dict[str, set[str]],
) -> None:
    if isinstance(value, str):
        _collect_string(value, patterns, reserved_literals, base_to_raws)
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            _collect_pass1(item, patterns, reserved_literals, base_to_raws)
        return
    if isinstance(value, dict):
        for key, val in value.items():
            if isinstance(key, str):
                _collect_string(key, patterns, reserved_literals, base_to_raws)
            _collect_pass1(val, patterns, reserved_literals, base_to_raws)


def _allocate_disambiguated(base: str, raw: str, reserved: set[str]) -> str:
    h8 = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:8]
    cand = f"{base}#{h8}"
    bump = 1
    while cand in reserved:
        bump += 1
        cand = f"{base}#{h8}-{bump}"
    reserved.add(cand)
    return cand


def _build_alias_map(
    reserved_literals: set[str],
    base_to_raws: dict[str, set[str]],
) -> dict[str, str]:
    reserved = set(reserved_literals)
    alias_map: dict[str, str] = {}
    for base in sorted(base_to_raws):
        raws = sorted(base_to_raws[base])
        if len(raws) == 1 and base not in reserved:
            alias_map[raws[0]] = base
            reserved.add(base)
            continue
        for raw in raws:
            alias_map[raw] = _allocate_disambiguated(base, raw, reserved)
    return alias_map


def _rewrite_pass2(value: Any, alias_map: dict[str, str]) -> Any:
    if isinstance(value, str):
        return alias_map.get(value, value)
    if isinstance(value, list):
        return [_rewrite_pass2(item, alias_map) for item in value]
    if isinstance(value, tuple):
        return tuple(_rewrite_pass2(item, alias_map) for item in value)
    if isinstance(value, dict):
        return {
            (alias_map.get(k, k) if isinstance(k, str) else k): _rewrite_pass2(v, alias_map)
            for k, v in value.items()
        }
    return value


def redact_payload(value: Any, *, active_home: str | None = None) -> Any:
    """Two-pass collision-free redaction over nested dicts (keys & values), lists, and strings."""
    patterns = _compile_home_patterns(collect_home_prefixes(active_home))
    reserved_literals: set[str] = set()
    base_to_raws: dict[str, set[str]] = {}
    _collect_pass1(value, patterns, reserved_literals, base_to_raws)
    alias_map = _build_alias_map(reserved_literals, base_to_raws)
    return _rewrite_pass2(value, alias_map)


def redact_trace_payload(
    trace_payload: dict[str, Any],
    *,
    active_home: str | None = None,
) -> dict[str, Any]:
    """Redact an emitted agc-trace/v1 payload and stamp explicit top-level redacted=True."""
    redacted = redact_payload(trace_payload, active_home=active_home)
    return {**redacted, "redacted": True}


def redact_blocked_error(
    exc: AgcBlockedError,
    *,
    active_home: str | None = None,
) -> AgcBlockedError:
    """Return a fresh AgcBlockedError with all extra payload fields redacted."""
    redacted_extra = redact_payload(exc.extra, active_home=active_home)
    return AgcBlockedError(exc.reason, code=exc.code, **redacted_extra)
