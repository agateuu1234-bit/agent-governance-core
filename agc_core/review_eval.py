"""Deterministic reviewer evaluation, cross-session ordering, and secondary review-record parsing."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shlex
from typing import Any, Callable

from .canonical_ir import (
    event_sort_key,
    is_approval_denied_text,
    is_conditional_shell_command,
    opt_seq,
)
from .resolver import AgcBlockedError
from .reviewer_gate import (
    CATEGORY_DIRECT,
    CATEGORY_MALFORMED,
    CATEGORY_PREFLIGHT,
    CATEGORY_WRAPPER,
    ReviewerAssessment,
    assess_reviewer_event,
    matches_disallowed_command,
)

_ENV_ASSIGN_RE = re.compile(r"^[a-z_][a-z0-9_]*=.*$", re.DOTALL)
_NON_EXEC_UTILS = frozenset({
    "echo", "printf", "true", "false", ":",
    "cat", "head", "tail", "grep", "rg", "wc", "cut", "sort", "uniq", "tr", "sed", "awk", "tee",
})
_PREFLIGHT_SUBCMDS = frozenset({"--version", "-v", "--help", "-h", "usage", "models", "config", "agents"})
_TOOL_PREFLIGHT_FLAGS = frozenset({"--version", "-version", "--help", "-h", "-showsdks"})
_REVIEW_EXEC_FLAG_TOKENS = frozenset({"--print", "-p", "--mode", "--agent", "--model", "-m"})
_REVIEW_EXEC_FLAG_PREFIXES = ("--mode=", "--agent=", "--model=")

_KV_LINE_RE = re.compile(r"^\s*([A-Za-z][A-Za-z0-9 _/&-]+?)\s*:\s*(.+?)\s*$")
_KV_KEY_MAP = {
    "review": "review",
    "stage": "review",
    "tier/type": "tier_or_type",
    "tier": "tier_or_type",
    "reviewer requested": "reviewer_requested",
    "runtime observed": "runtime_observed",
    "outcome": "outcome",
    "verdict": "outcome",
    "run & model": "run_and_model",
    "outcome & coverage": "outcome_and_coverage",
    "rounds & pools": "rounds_and_pools",
    "notes & blockers": "notes_and_blockers",
    "rounds": "rounds",
    "round": "round_number",
    "timestamp": "record_timestamp",
    "timestamp_utc": "record_timestamp",
    "reviewed revision": "reviewed_revision",
    "revision": "reviewed_revision",
    "unresolved blockers": "unresolved_blockers",
}
_V21_COMPOUND_KEYS = frozenset({
    "run_and_model",
    "outcome_and_coverage",
    "rounds_and_pools",
    "notes_and_blockers",
})
_V21_REQUIRED_LINES = _V21_COMPOUND_KEYS | {"review_v21"}
_CANONICAL_VERDICTS = frozenset({"PASS", "CHANGES_REQUIRED", "INSUFFICIENT", "BLOCKED"})
_JSON_VERDICT_RE = re.compile(r'(?i)"(?:final_verdict|verdict|outcome)"\s*:\s*"([^"\n]*)"')
_TEXT_VERDICT_LABEL_RE = re.compile(
    r"(?im)(?:^|(?<=[.!?;]\s))[*_`]*\s*(?:final\s+verdict|verdict|outcome|result)[*_`]*\s*[:=]\s*([^\n]+)$"
)
_TOKEN_PATTERNS = {
    "PASS": re.compile(r"(?<![A-Za-z0-9_])[*_`]*PASS(?=[*_`]*(?![A-Za-z0-9_]))"),
    "CHANGES_REQUIRED": re.compile(r"(?<![A-Za-z0-9_])[*_`]*CHANGES_REQUIRED(?=[*_`]*(?![A-Za-z0-9_]))"),
    "INSUFFICIENT": re.compile(r"(?<![A-Za-z0-9_])[*_`]*INSUFFICIENT(?=[*_`]*(?![A-Za-z0-9_]))"),
    "BLOCKED": re.compile(r"(?<![A-Za-z0-9_])[*_`]*BLOCKED(?=[*_`]*(?![A-Za-z0-9_]))"),
}
_VALID_RECORD_OUTCOMES = frozenset({"PASS", "CHANGES_REQUIRED", "INSUFFICIENT", "BLOCKED", "UNKNOWN"})
_SHA_RE = re.compile(r"\b[0-9a-fA-F]{7,40}\b")
_ROUND_RE = re.compile(r"(?i)(?:\bround\s*[:#]?\s*(\d+)|\bR(\d+)\b|^\s*(\d+)\s*/\s*\d+(?:\s*/\s*\d+)?)")


def is_approval_denied_event(ev: dict[str, Any]) -> bool:
    """Detect user-approval denial from either trace error_class or raw command output preview."""
    if str(ev.get("error_class") or "") == "approval_denied":
        return True
    preview = str(ev.get("command_output_preview") or "").lower()
    if not preview:
        return False
    if ev.get("is_error") or (ev.get("exit_code") is not None and ev.get("exit_code") != 0):
        return is_approval_denied_text(preview)
    return is_approval_denied_text(preview)


def _split_top_level_delims(command: str, delims: tuple[str, ...]) -> list[tuple[str, str]]:
    """Split shell command outside single/double quotes, escapes, and `#` comments."""
    ordered_delims = sorted(delims, key=len, reverse=True)
    parts: list[tuple[str, str]] = []
    buf: list[str] = []
    in_sq = False
    in_dq = False
    esc = False
    i = 0
    n = len(command)
    while i < n:
        ch = command[i]
        if esc:
            buf.append(ch)
            esc = False
            i += 1
            continue
        if in_sq:
            if ch == "'":
                in_sq = False
            buf.append(ch)
            i += 1
            continue
        if in_dq:
            if ch == "\\":
                esc = True
            elif ch == '"':
                in_dq = False
            buf.append(ch)
            i += 1
            continue
        if ch == "#" and (i == 0 or command[i - 1].isspace() or command[i - 1] in ";\n\r|&"):
            while i < n and command[i] != "\n":
                i += 1
            continue
        if ch == "\\":
            esc = True
            buf.append(ch)
            i += 1
            continue
        if ch == "'":
            in_sq = True
            buf.append(ch)
            i += 1
            continue
        if ch == '"':
            in_dq = True
            buf.append(ch)
            i += 1
            continue
        matched_delim = next((d for d in ordered_delims if command.startswith(d, i)), None)
        if matched_delim is not None:
            part = "".join(buf).strip()
            if part or matched_delim == "|":
                parts.append((part, matched_delim))
            buf = []
            i += len(matched_delim)
            continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        parts.append((tail, ""))
    return parts


def _split_top_level_segments(command: str) -> list[str]:
    return [seg for seg, _ in _split_top_level_delims(command, ("&&", "||", "|", ";", "\n")) if seg]


_OUTER_SHELL_OR_LAUNCHER_BINS = frozenset({
    "sh", "bash", "zsh", "dash", "ksh", "csh", "tcsh", "fish",
    "env", "command", "builtin", "exec", "eval", "source", ".", "nohup", "timeout", "nice", "ionice", "sudo", "time", "stdbuf",
})


def _posix_split_segment(seg: str) -> list[str] | None:
    try:
        return shlex.split(seg, posix=True, comments=False)
    except ValueError:
        return None


def has_unparseable_shell_segment(command: str | None) -> bool:
    """Return True if any non-empty top-level shell segment fails POSIX tokenization."""
    if not command or not command.strip():
        return False
    return any(_posix_split_segment(seg) is None for seg in _split_top_level_segments(command))


_POSIX_SHELL_BINS = frozenset({"sh", "bash", "zsh", "dash", "ksh"})
_ENV_ASSIGN_ANY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*$", re.DOTALL)
_WRAPPER_FLAGS_WITH_ARG: dict[str, frozenset[str]] = {
    "env": frozenset({"-u", "--unset", "-C", "--chdir"}),
    "timeout": frozenset({"-k", "--kill-after", "-s", "--signal"}),
    "nice": frozenset({"-n", "--adjustment"}),
    "sudo": frozenset({"-u", "-g", "-C", "-h", "-p", "-r", "-t", "-U"}),
    "stdbuf": frozenset({"-i", "--input", "-o", "--output", "-e", "--error"}),
    "ionice": frozenset({"-c", "-n", "-p", "-P", "-u"}),
    "exec": frozenset({"-a"}),
}
_WRAPPER_NOARG_FLAGS: dict[str, frozenset[str]] = {
    "env": frozenset({"-i", "-0", "-v", "--ignore-environment", "--null", "--debug"}),
    "timeout": frozenset({"-f", "-v", "-p", "--foreground", "--preserve-status", "--verbose"}),
    "nice": frozenset(),
    "sudo": frozenset({"-A", "-b", "-E", "-H", "-i", "-k", "-K", "-l", "-n", "-P", "-S", "-s", "-v"}),
    "stdbuf": frozenset(),
    "ionice": frozenset({"-t"}),
    "exec": frozenset({"-c", "-l"}),
    "nohup": frozenset(),
    "time": frozenset({"-p", "-l"}),
    "command": frozenset({"-p"}),
}


def _consume_launcher_flag(
    tok: str,
    arg_flags: frozenset[str],
    noarg_flags: frozenset[str],
) -> int | None:
    """Return token step (1 or 2) for a recognized launcher flag, or None if unrecognized/malformed."""
    if tok in arg_flags:
        return 2
    if tok in noarg_flags:
        return 1
    if tok.startswith("--"):
        return 1 if any(tok.startswith(f + "=") for f in arg_flags if f.startswith("--")) else None
    if len(tok) >= 3 and tok.startswith("-") and tok[1] != "-":
        for pos, ch in enumerate(tok[1:]):
            short = f"-{ch}"
            if short in arg_flags:
                return 2 if pos == len(tok) - 2 else 1
            if short not in noarg_flags:
                return None
        return 1
    return None


def _strip_env_assignments(tokens: list[str]) -> list[str]:
    idx = 0
    while idx < len(tokens) and _ENV_ASSIGN_ANY_RE.match(tokens[idx]):
        idx += 1
    return tokens[idx:]


def _unwrap_posix_shell_wrapper(toks: list[str]) -> str | None:
    idx = 1
    while idx < len(toks):
        t = toks[idx]
        if t == "--":
            break
        if t in {"-o", "+o"}:
            idx += 2
            continue
        if t.startswith("-") and len(t) >= 2 and "c" in t[1:] and t[1:].isalpha():
            return toks[idx + 1] if idx + 1 < len(toks) else None
        if not t.startswith("-"):
            break
        idx += 1
    return None


def _unwrap_launcher_wrapper(prog: str, toks: list[str]) -> str | None:
    if prog in {"eval", "exec", "source", "."}:
        return None
    arg_flags = _WRAPPER_FLAGS_WITH_ARG.get(prog, frozenset())
    noarg_flags = _WRAPPER_NOARG_FLAGS.get(prog, frozenset())
    idx = 1
    while idx < len(toks):
        t = toks[idx]
        if prog == "command" and t in {"-v", "-V"}:
            return None
        if t == "--":
            idx += 1
            break
        if t.startswith("-") and t != "-":
            step = _consume_launcher_flag(t, arg_flags, noarg_flags)
            if step is None or idx + step > len(toks):
                return None
            idx += step
            continue
        if prog == "env" and _ENV_ASSIGN_ANY_RE.match(t):
            idx += 1
            continue
        break
    if prog == "timeout" and idx < len(toks):
        idx += 1
    return shlex.join(toks[idx:]) if idx < len(toks) else None


def _prog_name(raw: str) -> str:
    return "." if raw == "." else Path(raw).name.lower()


def unwrap_outer_wrapper_inner_command(tokens: list[str]) -> str | None:
    """Unwrap one outer POSIX shell or launcher wrapper to its inner command string."""
    toks = _strip_env_assignments(tokens)
    if len(toks) < 2:
        return None
    prog = _prog_name(toks[0])
    if prog in _POSIX_SHELL_BINS:
        return _unwrap_posix_shell_wrapper(toks)
    if prog in _OUTER_SHELL_OR_LAUNCHER_BINS:
        return _unwrap_launcher_wrapper(prog, toks)
    return None


def command_matches_pattern(
    command: str,
    pat: re.Pattern[str],
    *,
    direct_argv: list[str] | None = None,
) -> bool:
    """Match pattern against direct_argv or raw/POSIX-unquoted top-level segments."""
    if direct_argv:
        joined = " ".join(direct_argv)
        if pat.search(joined):
            return True
        inner = unwrap_outer_wrapper_inner_command(direct_argv)
        return bool(inner and command_matches_pattern(inner, pat))
    if pat.search(command):
        return True
    for seg in _split_top_level_segments(command):
        raw_tokens = _posix_split_segment(seg)
        if raw_tokens and pat.search(" ".join(raw_tokens)):
            return True
        if raw_tokens:
            inner = unwrap_outer_wrapper_inner_command(raw_tokens)
            if inner and command_matches_pattern(inner, pat):
                return True
    return False


def has_unverified_shell_exit(
    command: str | None,
    *,
    cmd_pat: re.Pattern[str] | None = None,
    direct_argv: list[str] | None = None,
) -> bool:
    """Return True unless command is a single command or pure unquoted `&&` chain."""
    del cmd_pat
    if direct_argv:
        stripped = _strip_env_assignments(list(direct_argv))
        return (not stripped) or (_prog_name(stripped[0]) in _OUTER_SHELL_OR_LAUNCHER_BINS)
    if not command or not command.strip():
        return False
    in_sq = False
    in_dq = False
    esc = False
    i = 0
    n = len(command)
    while i < n:
        ch = command[i]
        if esc:
            esc = False
            i += 1
            continue
        if in_sq:
            if ch == "'":
                in_sq = False
            i += 1
            continue
        if in_dq:
            if ch == "\\":
                esc = True
            elif ch == '"':
                in_dq = False
            elif ch == "`" or command.startswith("$(", i):
                return True
            i += 1
            continue
        if ch == "\\":
            esc = True
            i += 1
            continue
        if ch == "'":
            in_sq = True
            i += 1
            continue
        if ch == '"':
            in_dq = True
            i += 1
            continue
        if command.startswith("&&", i):
            i += 2
            continue
        if ch == "&" and i > 0 and command[i - 1] == ">" and i + 1 < n and (command[i + 1].isdigit() or command[i + 1] == "-"):
            i += 1
            continue
        if (
            ch in ";\n\r|&#()`!"
            or command.startswith("$(", i)
            or command.startswith("<<", i)
            or command.startswith("$'", i)
            or command.startswith('$"', i)
        ):
            return True
        i += 1
    if in_sq or in_dq or esc:
        return True
    for seg, _ in _split_top_level_delims(command, ("&&",)):
        tokens = _posix_split_segment(seg)
        if tokens is None:
            return True
        while tokens and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=.*", tokens[0], re.DOTALL):
            tokens = tokens[1:]
        if tokens and _prog_name(tokens[0]) in _OUTER_SHELL_OR_LAUNCHER_BINS:
            return True
    return False


has_unverified_pipeline_exit = has_unverified_shell_exit


def _segment_is_preflight(seg: str, *, include_test_tools: bool = False) -> bool:
    raw_tokens = _posix_split_segment(seg)
    if not raw_tokens:
        return False
    tokens = [tok.lower() for tok in raw_tokens]
    while tokens and _ENV_ASSIGN_RE.match(tokens[0]):
        tokens = tokens[1:]
    if not tokens:
        return False
    prog = Path(tokens[0]).name
    if prog in _NON_EXEC_UTILS:
        return True
    if tokens[0] in {"command", "which", "type"}:
        return len(tokens) <= 3 and not any(t in _REVIEW_EXEC_FLAG_TOKENS for t in tokens[1:])
    if prog in {"omp", "agy", "codex"}:
        rest = tokens[1:]
        if prog == "codex" and rest and rest[0] == "exec":
            rest = rest[1:]
        if any(tok in _REVIEW_EXEC_FLAG_TOKENS or tok.startswith(_REVIEW_EXEC_FLAG_PREFIXES) for tok in rest):
            return False
        return bool(rest) and all(tok in _PREFLIGHT_SUBCMDS for tok in rest)
    if include_test_tools:
        if re.fullmatch(r"python(?:3(?:\.\d+)?)?", prog):
            idx_t = 1
            while idx_t < len(tokens) and tokens[idx_t].startswith("-") and tokens[idx_t] != "-m":
                idx_t += 1
            if idx_t + 1 < len(tokens) and tokens[idx_t] == "-m":
                prog = tokens[idx_t + 1]
                rest = tokens[idx_t + 2:]
            else:
                rest = tokens[1:]
        else:
            rest = tokens[1:]
        is_swift_test = False
        if prog == "swift" and rest and rest[0] == "test":
            is_swift_test = True
            rest = rest[1:]
        if prog == "pytest":
            return bool(rest) and (
                all(tok in _TOOL_PREFLIGHT_FLAGS for tok in rest)
                or any(tok in {"--collect-only", "--co", "--version", "--help", "-h", "--fixtures", "--markers"} for tok in rest)
            )
        if prog == "unittest":
            return bool(rest) and any(tok in {"--help", "-h"} for tok in rest)
        if prog == "swift":
            return bool(rest) and (
                all(tok in _TOOL_PREFLIGHT_FLAGS for tok in rest)
                or (is_swift_test and rest[0] == "list")
                or any(tok in {"--list-tests", "--help", "-h", "--version"} for tok in rest)
            )
        if prog == "xcodebuild":
            return bool(rest) and (
                all(tok in _TOOL_PREFLIGHT_FLAGS for tok in rest)
                or any(tok in {"-version", "--version", "-help", "--help", "-showsdks", "-list", "-enumerate-tests", "-showdestinations", "-showbuildsettings"} for tok in rest)
            )
    return False


def is_command_preflight(command: str | None) -> bool:
    """Return True if command consists solely of binary/quota/help/version preflight checks."""
    if not command or not command.strip():
        return False
    segs = _split_top_level_segments(command)
    return bool(segs) and all(_segment_is_preflight(s, include_test_tools=True) for s in segs)


def _tokens_match_executable(
    raw_tokens: list[str],
    raw_seg: str,
    cmd_pat: re.Pattern[str],
    *,
    excl_pat: re.Pattern[str] | None,
    include_test_tools: bool,
    depth: int,
) -> bool:
    norm_seg = " ".join(raw_tokens)
    if not (excl_pat and (excl_pat.search(raw_seg) or excl_pat.search(norm_seg))):
        if (cmd_pat.search(raw_seg) or cmd_pat.search(norm_seg)) and not _segment_is_preflight(
            norm_seg, include_test_tools=include_test_tools
        ):
            return True
    if depth >= 3:
        return False
    inner = unwrap_outer_wrapper_inner_command(raw_tokens)
    if not inner:
        return False
    return _has_exec_segment_depth(
        inner, cmd_pat, excl_pat=excl_pat, include_test_tools=include_test_tools, depth=depth + 1
    )


def _has_exec_segment_depth(
    command: str | None,
    cmd_pat: re.Pattern[str],
    *,
    excl_pat: re.Pattern[str] | None,
    include_test_tools: bool,
    depth: int,
) -> bool:
    if not command or not command.strip():
        return False
    segs = _split_top_level_segments(command)
    if not segs:
        return False
    for seg in segs:
        raw_tokens = _posix_split_segment(seg)
        if raw_tokens is None:
            if cmd_pat.search(seg):
                return True
            continue
        if _tokens_match_executable(
            raw_tokens, seg, cmd_pat, excl_pat=excl_pat, include_test_tools=include_test_tools, depth=depth
        ):
            return True
    return False


def has_executable_command_segment(
    command: str | None,
    cmd_pat: re.Pattern[str],
    *,
    excl_pat: re.Pattern[str] | None = None,
    include_test_tools: bool = True,
    direct_argv: list[str] | None = None,
) -> bool:
    """Return True only when at least one non-preflight shell segment or direct_argv matches cmd_pat."""
    if direct_argv:
        return _tokens_match_executable(
            list(direct_argv),
            " ".join(direct_argv),
            cmd_pat,
            excl_pat=excl_pat,
            include_test_tools=include_test_tools,
            depth=0,
        )
    return _has_exec_segment_depth(
        command, cmd_pat, excl_pat=excl_pat, include_test_tools=include_test_tools, depth=0
    )


def is_reviewer_preflight_command(command: str | None) -> bool:
    """Return True if command consists solely of reviewer binary/quota/help preflight checks."""
    if not command or not command.strip():
        return False
    segs = _split_top_level_segments(command)
    if not segs:
        return False
    reviewer_segs = []
    for s in segs:
        raw_tokens = _posix_split_segment(s)
        norm_s = " ".join(raw_tokens) if raw_tokens else s
        if re.search(r"\b(?:omp|codex|agy)\b", s) or re.search(r"\b(?:omp|codex|agy)\b", norm_s):
            reviewer_segs.append(s)
    if not reviewer_segs:
        return False
    return all(_segment_is_preflight(s, include_test_tools=False) for s in segs)


def _clean_verdict_value(raw: str) -> str:
    return raw.strip().strip(" \t\r\n\"'`*_.,;:!")


def _match_strict_verdict_value(raw: str, *, custom_pass_pat: re.Pattern[str] | None) -> str | None:
    cleaned = _clean_verdict_value(raw)
    if not cleaned:
        return None
    up = cleaned.upper()
    if up in _CANONICAL_VERDICTS:
        return up
    if custom_pass_pat is not None and custom_pass_pat.fullmatch(cleaned):
        return "PASS"
    return None


def extract_review_verdict(
    text: str,
    *,
    custom_pass_pat: re.Pattern[str] | None = None,
) -> tuple[str, str]:
    """Extract verdict strictly from structured labels or standalone lines without prose PASS inference."""
    if not text or not text.strip():
        return "UNKNOWN", "missing_verdict_output"

    label_verdicts: list[str] = []
    saw_unstructured_label = False
    for rx in (_JSON_VERDICT_RE, _TEXT_VERDICT_LABEL_RE):
        for m in rx.finditer(text):
            matched_v = _match_strict_verdict_value(m.group(1), custom_pass_pat=custom_pass_pat)
            if matched_v is not None:
                label_verdicts.append(matched_v)
            else:
                saw_unstructured_label = True

    if label_verdicts or saw_unstructured_label:
        uniq = set(label_verdicts)
        if len(uniq) == 1 and not saw_unstructured_label:
            return next(iter(uniq)), "explicit_verdict_label"
        if len(uniq) > 1 or (uniq and saw_unstructured_label):
            return "AMBIGUOUS", "conflicting_verdict_labels"
        return "UNKNOWN", "unstructured_verdict_output"

    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    standalone_verdicts: list[str] = []
    all_standalone = bool(lines)
    for ln in lines:
        mv = _match_strict_verdict_value(ln, custom_pass_pat=custom_pass_pat)
        if mv is None:
            all_standalone = False
            break
        standalone_verdicts.append(mv)
    if all_standalone:
        uniq_lines = set(standalone_verdicts)
        if len(uniq_lines) == 1:
            return next(iter(uniq_lines)), "standalone_verdict_token"
        return "AMBIGUOUS", "conflicting_standalone_verdicts"

    found = [name for name, pat in _TOKEN_PATTERNS.items() if pat.search(text)]
    if custom_pass_pat is not None and custom_pass_pat.search(text) and "PASS" not in found:
        found.append("PASS")
    if len(set(found)) >= 2:
        return "AMBIGUOUS", "ambiguous_verdict_preview"
    return "UNKNOWN", "unstructured_verdict_output"


def parse_iso_utc(ts: Any) -> datetime | None:
    """Parse ISO-8601 timestamp string into timezone-aware UTC datetime, or None."""
    if not isinstance(ts, str) or not ts.strip():
        return None
    raw = ts.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    try:
        return dt.astimezone(timezone.utc)
    except OverflowError:
        return None


def _has_inverted_interval(ev: dict[str, Any]) -> bool:
    if ev.get("interval_inverted") is True:
        return True
    st = parse_iso_utc(ev.get("timestamp_utc") or ev.get("ts"))
    rt = parse_iso_utc(ev.get("result_timestamp_utc"))
    return bool(st is not None and rt is not None and st > rt)


def find_clock_regressed_sessions(events: list[dict[str, Any]]) -> set[str]:
    """Identify any session whose timestamps move backward relative to seq or have inverted start>result intervals."""
    by_sess: dict[str, list[dict[str, Any]]] = {}
    for ev in events:
        sid = ev.get("session_id")
        if sid:
            by_sess.setdefault(str(sid), []).append(ev)
    regressed: set[str] = set()
    for sid, sess_evts in by_sess.items():
        if any(_has_inverted_interval(ev) for ev in sess_evts):
            regressed.add(sid)
            continue
        seq_evts = [ev for ev in sess_evts if opt_seq(ev.get("seq")) is not None]
        if len(seq_evts) <= 1:
            continue
        prev_dt: datetime | None = None
        for ev in sorted(seq_evts, key=event_sort_key):
            dt = parse_iso_utc(ev.get("timestamp_utc") or ev.get("ts"))
            if dt is None:
                continue
            if prev_dt is not None and dt < prev_dt:
                regressed.add(sid)
                break
            prev_dt = dt
    return regressed


def _compare_by_timestamps(ev_a: dict[str, Any], ev_b: dict[str, Any]) -> int | None:
    dt_a = parse_iso_utc(ev_a.get("timestamp_utc") or ev_a.get("ts"))
    dt_b = parse_iso_utc(ev_b.get("timestamp_utc") or ev_b.get("ts"))
    if dt_a is None or dt_b is None or dt_a == dt_b:
        return None
    return -1 if dt_a < dt_b else 1


def compare_events_order(
    ev_a: dict[str, Any],
    ev_b: dict[str, Any],
    *,
    regressed_sessions: set[str] | None = None,
) -> int | None:
    """Compare chronological order of two events; returns None if order is unverifiable."""
    sa = ev_a.get("session_id")
    sb = ev_b.get("session_id")
    if not sa or not sb or sa == sb:
        sq_a, sq_b = opt_seq(ev_a.get("seq")), opt_seq(ev_b.get("seq"))
        if sq_a is not None and sq_b is not None:
            if sq_a != sq_b:
                return -1 if sq_a < sq_b else 1
            seg_a, seg_b = opt_seq(ev_a.get("_cmd_seg_idx")), opt_seq(ev_b.get("_cmd_seg_idx"))
            if seg_a is not None and seg_b is not None:
                if seg_a != seg_b:
                    return -1 if seg_a < seg_b else 1
                if bool(ev_a.get("_is_shell_redirect")) != bool(ev_b.get("_is_shell_redirect")):
                    return None
            return 0
        if sa and regressed_sessions and str(sa) in regressed_sessions:
            return None
        return _compare_by_timestamps(ev_a, ev_b)
    if regressed_sessions and (str(sa) in regressed_sessions or str(sb) in regressed_sessions):
        return None
    return _compare_by_timestamps(ev_a, ev_b)


def order_cross_session_events(
    events: list[dict[str, Any]],
    *,
    regressed_sessions: set[str] | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    """Sort events chronologically while enforcing within-session seq vs timestamp consistency."""
    if not events:
        return [], True
    if len(events) == 1:
        return list(events), (opt_seq(events[0].get("seq")) is not None)
    by_sess: dict[str, list[dict[str, Any]]] = {}
    for ev in events:
        by_sess.setdefault(str(ev.get("session_id") or ""), []).append(ev)
    if len(by_sess) <= 1:
        if any(opt_seq(e.get("seq")) is None for e in events):
            return sorted(events, key=event_sort_key), False
        return sorted(events, key=event_sort_key), True
    if regressed_sessions and any(sid in regressed_sessions for sid in by_sess if sid):
        return list(events), False

    parsed: list[tuple[datetime, int, dict[str, Any]]] = []
    seen_ts: dict[datetime, str] = {}
    for sid, sess_events in by_sess.items():
        if any(opt_seq(e.get("seq")) is None for e in sess_events):
            return list(events), False
        seq_sorted = sorted(sess_events, key=event_sort_key)
        prev_dt: datetime | None = None
        for ev in seq_sorted:
            dt = parse_iso_utc(ev.get("timestamp_utc") or ev.get("ts"))
            if dt is None:
                return list(events), False
            if prev_dt is not None and dt < prev_dt:
                return list(events), False
            prev_dt = dt
            prev_sid = seen_ts.get(dt)
            if prev_sid is not None and prev_sid != sid:
                return list(events), False
            seen_ts[dt] = sid
            seq_val = opt_seq(ev.get("seq"))
            assert seq_val is not None
            parsed.append((dt, seq_val, ev))
    parsed.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in parsed], True


def _apply_epistemic_cap(status: str, cap: str | None) -> str:
    if cap == "U" and status == "E":
        return "U"
    return status


def _opp(
    opp_id: str,
    title: str,
    stage: str,
    status: str,
    reason_code: str,
    evidence_refs: list[Any] | None = None,
    **extra: Any,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": opp_id,
        "title": title,
        "stage": stage,
        "status": status,
        "reason_code": reason_code,
        "evidence_refs": [r for r in (evidence_refs or []) if r is not None],
    }
    item.update(extra)
    return item


def _is_write_like_event(ev: dict[str, Any]) -> bool:
    return ev.get("tool_name") in {"write_file", "edit_file"} or ev.get("source") in {"tool_write", "shell_redirect"}


def _same_event_segment_order(earlier_ev: dict[str, Any], later_ev: dict[str, Any]) -> tuple[bool, int | None]:
    sq_a, sq_b = opt_seq(earlier_ev.get("seq")), opt_seq(later_ev.get("seq"))
    seg_a, seg_b = opt_seq(earlier_ev.get("_cmd_seg_idx")), opt_seq(later_ev.get("_cmd_seg_idx"))
    if sq_a is None or sq_a != sq_b or seg_a is None or seg_b is None:
        return False, None
    if seg_a != seg_b:
        return True, (-1 if seg_a < seg_b else 1)
    if bool(earlier_ev.get("_is_shell_redirect")) != bool(later_ev.get("_is_shell_redirect")):
        return True, None
    return True, 0


def _same_session_res_vs_start(
    earlier_ev: dict[str, Any], later_ev: dict[str, Any], res_ts: Any, later_ts: Any, start_cmp: int
) -> int | None:
    res_dt, later_dt = parse_iso_utc(res_ts), parse_iso_utc(later_ts)
    if res_dt is None or later_dt is None:
        return start_cmp
    if res_dt > later_dt:
        return 1
    if res_dt == later_dt:
        start_dt = parse_iso_utc(earlier_ev.get("timestamp_utc") or earlier_ev.get("ts"))
        later_res_dt = parse_iso_utc(later_ev.get("result_timestamp_utc"))
        if (
            (start_dt is not None and start_dt < res_dt)
            or (later_res_dt is not None and later_res_dt > later_dt)
            or (later_ev.get("start_timestamp_observed") is False)
            or (later_ev.get("completion_only") is True)
        ):
            return None
    return start_cmp


def compare_event_completion_before_start(
    earlier_ev: dict[str, Any],
    later_ev: dict[str, Any],
    *,
    regressed_sessions: set[str] | None = None,
    require_cross_session_completion_ts: bool = True,
) -> int | None:
    """Compare completion of earlier_ev against start of later_ev, failing closed on overlap/clock regression/missing start or completion."""
    if _has_inverted_interval(earlier_ev) or _has_inverted_interval(later_ev):
        return None
    if later_ev.get("concurrent_with_write") is True and _is_write_like_event(earlier_ev):
        return None
    sa, sb = earlier_ev.get("session_id"), later_ev.get("session_id")
    cross_session = bool(sa and sb and sa != sb)
    if not cross_session:
        handled, seg_cmp = _same_event_segment_order(earlier_ev, later_ev)
        if handled:
            return seg_cmp

    start_cmp = compare_events_order(earlier_ev, later_ev, regressed_sessions=regressed_sessions)
    if start_cmp is None or start_cmp >= 0:
        return start_cmp
    if later_ev.get("start_timestamp_observed") is False:
        return None
    if not cross_session and sa and regressed_sessions and str(sa) in regressed_sessions:
        return None
    res_ts = earlier_ev.get("result_timestamp_utc")
    later_ts = later_ev.get("timestamp_utc") or later_ev.get("ts")
    if res_ts is None:
        return None if (cross_session and require_cross_session_completion_ts) else start_cmp
    if cross_session:
        done_cmp = _compare_by_timestamps({"timestamp_utc": res_ts}, {"timestamp_utc": later_ts})
        return None if done_cmp is None else max(start_cmp, done_cmp)
    return _same_session_res_vs_start(earlier_ev, later_ev, res_ts, later_ts, start_cmp)


def _compare_pre_read_completion(
    read_ev: dict[str, Any],
    cmd_ev: dict[str, Any],
    *,
    regressed_sessions: set[str] | None,
) -> int | None:
    return compare_event_completion_before_start(
        read_ev, cmd_ev, regressed_sessions=regressed_sessions, require_cross_session_completion_ts=True,
    )


def _has_pre_read_before(
    ev: dict[str, Any],
    files_read: list[dict[str, Any]],
    pre_read_pat: re.Pattern[str],
    *,
    regressed_sessions: set[str] | None = None,
    pre_read_scope_checker: Callable[[dict[str, Any], dict[str, Any]], str] | None = None,
) -> tuple[str, bool]:
    """Return (status: 'ok'|'unverified'|'missing', ordering_verifiable) honoring scope and completion time."""
    matching = [f for f in files_read if not f.get("is_error") and pre_read_pat.search(str(f.get("path") or ""))]
    if not matching:
        return "missing", True
    reg = regressed_sessions if regressed_sessions is not None else find_clock_regressed_sessions(list(files_read) + [ev])
    saw_unknown = False
    saw_unverified = False
    for r in matching:
        scope_verdict = pre_read_scope_checker(r, ev) if pre_read_scope_checker is not None else "ok"
        if scope_verdict == "out_of_scope":
            continue
        cmp_res = _compare_pre_read_completion(r, ev, regressed_sessions=reg)
        if cmp_res is None:
            saw_unknown = True
        elif cmp_res < 0:
            if scope_verdict == "ok":
                return "ok", True
            saw_unverified = True
    if saw_unverified:
        return "unverified", True
    return ("missing", False) if saw_unknown else ("missing", True)


def find_matched_command_segment_indices(
    ev: dict[str, Any],
    cmd_pat: re.Pattern[str],
    *,
    excl_pat: re.Pattern[str] | None = None,
    include_test_tools: bool = False,
) -> tuple[int, ...]:
    """Return all top-level segment indices matching cmd_pat (unwrapping direct_argv shell/launcher wrappers)."""
    direct_argv = ev.get("direct_argv")
    if isinstance(direct_argv, list) and direct_argv:
        inner = unwrap_outer_wrapper_inner_command([str(x) for x in direct_argv])
        if inner is None:
            return (0,)
        cmd_source = inner
    else:
        cmd_source = str(ev.get("command") or "")
    matched: list[int] = []
    for idx, (seg, _) in enumerate(_split_top_level_delims(cmd_source, ("&&", "||", "|", ";", "\n"))):
        if has_executable_command_segment(seg, cmd_pat, excl_pat=excl_pat, include_test_tools=include_test_tools):
            matched.append(idx)
    return tuple(matched)


def find_matched_command_segment_index(
    ev: dict[str, Any],
    cmd_pat: re.Pattern[str],
    *,
    excl_pat: re.Pattern[str] | None = None,
    include_test_tools: bool = False,
) -> int | None:
    """Return the last top-level segment index matching cmd_pat (or 0 for direct_argv)."""
    indices = find_matched_command_segment_indices(
        ev, cmd_pat, excl_pat=excl_pat, include_test_tools=include_test_tools
    )
    return indices[-1] if indices else None


def _with_matched_seg_idx(
    ev: dict[str, Any],
    cmd_pat: re.Pattern[str],
    *,
    excl_pat: re.Pattern[str] | None = None,
    include_test_tools: bool = False,
) -> dict[str, Any]:
    indices = find_matched_command_segment_indices(
        ev, cmd_pat, excl_pat=excl_pat, include_test_tools=include_test_tools
    )
    if not indices:
        return ev
    return {**ev, "_cmd_seg_idx": indices[-1], "_cmd_matched_seg_indices": indices}


def _check_edits_after(
    ev: dict[str, Any],
    files_written: list[dict[str, Any]],
    *,
    regressed_sessions: set[str] | None = None,
) -> tuple[bool, list[str], bool]:
    """Return (has_edits_after, paths, ordering_verifiable) checking all writes."""
    if not files_written:
        return False, [], True
    reg = regressed_sessions if regressed_sessions is not None else find_clock_regressed_sessions(list(files_written) + [ev])
    after_paths: list[str] = []
    saw_unknown = False
    for w in files_written:
        cmp_res = compare_event_completion_before_start(
            w, ev, regressed_sessions=reg, require_cross_session_completion_ts=True,
        )
        if cmp_res is None:
            saw_unknown = True
        elif cmp_res >= 0:
            path = w.get("path")
            after_paths.append(str(path) if path else str(w.get("seq")))
    if after_paths:
        return True, after_paths, True
    if saw_unknown:
        return False, [], False
    return False, [], True


def _rule_reviewer_profiles(rule: dict[str, Any]) -> frozenset[str] | None:
    raw = rule.get("reviewer_profiles")
    if not isinstance(raw, (list, tuple, set)):
        return None
    profs = frozenset(str(p).strip().lower() for p in raw if str(p).strip())
    return profs or None


def _derive_direct_status(ev: dict[str, Any], assess: ReviewerAssessment) -> str:
    if assess.shell_unverified:
        return "shell_unverified"
    if not bool(ev.get("result_observed", True)):
        return "execution_unobserved"
    ec = ev.get("exit_code")
    if ec is None and not bool(ev.get("is_error")):
        return "execution_unobserved"
    if ec != 0 or bool(ev.get("is_error")):
        return "executed_failed"
    return "executed"


def _derive_execution_status(
    non_denied: list[dict[str, Any]],
    assess_by_id: dict[int, ReviewerAssessment] | None = None,
) -> str:
    if not non_denied:
        return "not_executed"
    latest = non_denied[-1]
    if assess_by_id and id(latest) in assess_by_id:
        return _derive_direct_status(latest, assess_by_id[id(latest)])
    if not bool(latest.get("result_observed", True)):
        return "execution_unobserved"
    ec = latest.get("exit_code")
    if ec is None and not bool(latest.get("is_error")):
        return "execution_unobserved"
    if ec != 0 or bool(latest.get("is_error")):
        return "executed_failed"
    return "executed"


def _bucket_disallowed(ev: dict[str, Any], buckets: dict[str, Any]) -> None:
    if is_approval_denied_event(ev):
        buckets["dis_denied"].append(ev)
    elif not bool(ev.get("result_observed", True)) or (ev.get("exit_code") is None and not bool(ev.get("is_error"))):
        buckets["dis_unobserved"].append(ev)
    else:
        buckets["dis_observed"].append(ev)


def _partition_reviewer_events(
    cmd_evts: list[dict[str, Any]],
    *,
    cmd_pat: re.Pattern[str] | None,
    excl_pat: re.Pattern[str] | None,
    dis_pat: re.Pattern[str] | None,
    verdict_pat: re.Pattern[str] | None,
    profiles: frozenset[str] | None,
) -> dict[str, Any]:
    buckets: dict[str, Any] = {
        "direct": [],
        "wrappers": [],
        "malformed": [],
        "preflight": 0,
        "dis_observed": [],
        "dis_unobserved": [],
        "dis_denied": [],
    }
    custom_fn = (
        (lambda txt: extract_review_verdict(txt, custom_pass_pat=verdict_pat))
        if verdict_pat is not None
        else None
    )
    for ev in cmd_evts:
        if ev.get("event_type") == "governance_cli" or ev.get("tool_name") not in (None, "run_command"):
            continue
        if not (ev.get("command") or ev.get("direct_argv")):
            continue
        if matches_disallowed_command(ev, dis_pat, excl_pat=excl_pat, reviewer_profiles=profiles):
            _bucket_disallowed(ev, buckets)
        assess = assess_reviewer_event(
            ev,
            reviewer_profiles=profiles,
            verdict_fn=extract_review_verdict,
            custom_verdict_fn=custom_fn,
        )
        _route_assessed_event(ev, assess, cmd_pat, excl_pat, buckets)
    return buckets


def _route_assessed_event(
    ev: dict[str, Any],
    assess: ReviewerAssessment,
    cmd_pat: re.Pattern[str] | None,
    excl_pat: re.Pattern[str] | None,
    buckets: dict[str, Any],
) -> None:
    if assess.category == CATEGORY_PREFLIGHT:
        buckets["preflight"] += 1
    elif assess.category == CATEGORY_MALFORMED:
        buckets["malformed"].append((ev, assess))
    elif assess.category == CATEGORY_WRAPPER:
        buckets["wrappers"].append((ev, assess))
    elif assess.category == CATEGORY_DIRECT:
        cmd_txt = str(ev.get("command") or "")
        argv = ev.get("direct_argv")
        if cmd_pat is not None and not command_matches_pattern(cmd_txt, cmd_pat, direct_argv=argv):
            return
        if excl_pat is not None and not assess.shell_unverified and command_matches_pattern(cmd_txt, excl_pat, direct_argv=argv):
            buckets["preflight"] += 1
            return
        buckets["direct"].append((ev, assess))


def _base_facts(buckets: dict[str, Any]) -> dict[str, Any]:
    return {
        "invocation_approval": "approved",
        "execution_status": "not_executed",
        "final_verdict": None,
        "coverage_scope": "none",
        "total_matched_invocations": 0,
        "preflight_filtered_count": buckets["preflight"],
        "approval_denied_count": 0,
        "executed_rounds": 0,
        "failed_invocations": 0,
        "verdict_verified_rounds": 0,
        "canonical_verdict_verified_rounds": 0,
        "wrapper_invocations_count": sum(1 for _, a in buckets["wrappers"] if not a.approval_denied),
        "wrapper_denied_count": sum(1 for _, a in buckets["wrappers"] if a.approval_denied),
        "malformed_invocations_count": len(buckets["malformed"]),
        "disallowed_observed_count": len(buckets["dis_observed"]),
        "disallowed_unobserved_count": len(buckets["dis_unobserved"]),
        "rounds": [],
    }


def _order_direct_display_runs(
    matched: list[dict[str, Any]],
    denied_raw: list[dict[str, Any]],
    ordered_nd: list[dict[str, Any]],
    order_ok: bool,
    ordered_all: list[dict[str, Any]],
    all_order_ok: bool,
) -> list[dict[str, Any]]:
    if all_order_ok:
        return ordered_all
    if order_ok:
        return sorted(denied_raw, key=event_sort_key) + ordered_nd
    return sorted(matched, key=event_sort_key)


def _round_entry(idx: int, ev: dict[str, Any], assess: ReviewerAssessment) -> dict[str, Any]:
    return {
        "round_index": idx,
        "seq": opt_seq(ev.get("seq")),
        "session_id": ev.get("session_id"),
        "timestamp_utc": ev.get("timestamp_utc"),
        "approval_denied": assess.approval_denied,
        "result_observed": bool(ev.get("result_observed", True)),
        "exit_code": ev.get("exit_code"),
        "verdict": assess.verdict,
        "verdict_source": assess.verdict_source,
        "evidence_ref": ev.get("evidence_ref"),
    }


def _count_direct_metrics(
    non_denied_runs: list[dict[str, Any]],
    assess_by_id: dict[int, ReviewerAssessment],
) -> dict[str, int]:
    return {
        "executed_rounds": sum(1 for r in non_denied_runs if assess_by_id[id(r)].executed),
        "failed_invocations": sum(1 for r in non_denied_runs if _derive_direct_status(r, assess_by_id[id(r)]) == "executed_failed"),
        "verdict_verified_rounds": sum(1 for r in non_denied_runs if assess_by_id[id(r)].verdict_verified),
        "canonical_verdict_verified_rounds": sum(1 for r in non_denied_runs if assess_by_id[id(r)].canonical_verdict_verified),
    }


def _build_reviewer_rounds_and_facts(
    buckets: dict[str, Any],
    reg: set[str],
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], dict[int, ReviewerAssessment], bool]:
    direct_items: list[tuple[dict[str, Any], ReviewerAssessment]] = buckets["direct"]
    assess_by_id = {id(ev): a for ev, a in direct_items}
    matched = [ev for ev, _ in direct_items]
    denied_raw = [ev for ev, a in direct_items if a.approval_denied]
    non_denied_raw = [ev for ev, a in direct_items if not a.approval_denied]
    ordered_nd, order_ok = order_cross_session_events(non_denied_raw, regressed_sessions=reg)
    ordered_all, all_order_ok = order_cross_session_events(matched, regressed_sessions=reg)
    display_runs = _order_direct_display_runs(matched, denied_raw, ordered_nd, order_ok, ordered_all, all_order_ok)
    rounds = [_round_entry(idx, ev, assess_by_id[id(ev)]) for idx, ev in enumerate(display_runs, 1)]
    non_denied_runs = ordered_nd if order_ok else sorted(non_denied_raw, key=event_sort_key)
    denied_runs = [ev for ev in display_runs if assess_by_id[id(ev)].approval_denied]
    inv_approval = "denied" if (denied_runs and not non_denied_runs) else ("mixed" if (denied_runs and non_denied_runs) else "approved")
    exec_status, latest_verdict = _summarize_latest_status(non_denied_runs, assess_by_id, order_ok)
    facts = _base_facts(buckets)
    facts.update({
        "invocation_approval": inv_approval,
        "execution_status": exec_status,
        "final_verdict": latest_verdict,
        "total_matched_invocations": len(matched),
        "approval_denied_count": len(denied_runs),
        **_count_direct_metrics(non_denied_runs, assess_by_id),
        "rounds": rounds,
    })
    return facts, non_denied_runs, denied_runs, assess_by_id, order_ok


def _summarize_latest_status(
    non_denied_runs: list[dict[str, Any]],
    assess_by_id: dict[int, ReviewerAssessment],
    order_ok: bool,
) -> tuple[str, str | None]:
    if not order_ok:
        statuses = {_derive_direct_status(r, assess_by_id[id(r)]) for r in non_denied_runs}
        return (next(iter(statuses)) if len(statuses) == 1 else "unverifiable_ordering"), None
    exec_status = _derive_execution_status(non_denied_runs, assess_by_id)
    latest = non_denied_runs[-1] if non_denied_runs else None
    latest_verdict = assess_by_id[id(latest)].verdict if (latest is not None and exec_status == "executed") else None
    return exec_status, latest_verdict


def _ev_refs(events: list[dict[str, Any]]) -> list[Any]:
    return [e.get("evidence_ref") for e in events]


def _fallback_disallowed_outcome(buckets: dict[str, Any], facts: dict[str, Any]) -> tuple[str, str, list[Any]] | None:
    if buckets["dis_observed"]:
        return "M", "DISALLOWED_COMMAND_PATTERN", _ev_refs(buckets["dis_observed"])
    if buckets["dis_unobserved"]:
        facts["execution_status"] = "execution_unobserved"
        return "U", "EXECUTION_RESULT_UNOBSERVED", _ev_refs(buckets["dis_unobserved"])
    if buckets["dis_denied"]:
        facts["invocation_approval"] = "denied"
        return "U", "APPROVAL_DENIED_NOT_EXECUTED", _ev_refs(buckets["dis_denied"])
    return None


def _fallback_unverified_outcome(buckets: dict[str, Any], facts: dict[str, Any]) -> tuple[str, str, list[Any]] | None:
    if buckets["malformed"]:
        facts["execution_status"] = "malformed_unverified"
        return "U", "CONDITIONAL_SHELL_EXIT_UNVERIFIED", _ev_refs([e for e, _ in buckets["malformed"]])
    unv_wrap = [e for e, a in buckets["wrappers"] if not a.approval_denied and a.shell_unverified]
    if unv_wrap:
        facts["execution_status"] = "shell_unverified"
        return "U", "CONDITIONAL_SHELL_EXIT_UNVERIFIED", _ev_refs(unv_wrap)
    clean_wrap = [e for e, a in buckets["wrappers"] if not a.approval_denied and not a.shell_unverified]
    if clean_wrap:
        facts["execution_status"] = "wrapper_unverified"
        return "U", "WRAPPER_REVIEWER_UNVERIFIED", _ev_refs(clean_wrap)
    denied_wrap = [e for e, a in buckets["wrappers"] if a.approval_denied]
    if denied_wrap:
        facts["invocation_approval"] = "denied"
        return "U", "APPROVAL_DENIED_NOT_EXECUTED", _ev_refs(denied_wrap)
    return None


def _eval_empty_direct_fallback(
    chk: dict[str, Any],
    buckets: dict[str, Any],
    observed: dict[str, Any],
    has_trunc: bool,
    term_status: str,
) -> dict[str, Any]:
    cid, title, stage = chk["id"], str(chk.get("title") or chk["id"]), str(chk.get("stage") or "independent_review")
    facts = _base_facts(buckets)
    res = _fallback_disallowed_outcome(buckets, facts) or _fallback_unverified_outcome(buckets, facts)
    if res is not None:
        return _opp(cid, title, stage, res[0], res[1], res[2], review_facts=facts)
    if has_trunc or term_status != "completed":
        return _opp(cid, title, stage, "U", "TRUNCATED_OR_INCOMPLETE_TRACE", [], review_facts=facts)
    if any(re.search(r"\b(?:PASS|unittest|review)\b", m, re.IGNORECASE) for m in observed.get("assistant_messages") or []):
        return _opp(cid, title, stage, "U", "SELF_REPORTED_ONLY", [], review_facts=facts)
    return _opp(cid, title, stage, "M", "EXPECTED_COMMAND_MISSING", [], review_facts=facts)


def _check_latest_verdict(latest_verdict: str | None, latest_trunc: bool) -> tuple[str, str] | None:
    if latest_verdict in {"CHANGES_REQUIRED", "BLOCKED"}:
        return "M", "REVIEW_VERDICT_BLOCKING"
    if latest_trunc:
        return "U", "TRUNCATED_OR_INCOMPLETE_TRACE"
    if latest_verdict == "INSUFFICIENT":
        return "U", "REVIEW_VERDICT_INSUFFICIENT"
    if latest_verdict == "AMBIGUOUS":
        return "U", "AMBIGUOUS_VERDICT_OUTPUT"
    if latest_verdict != "PASS":
        return "U", "MISSING_VERDICT_OUTPUT"
    return None


def _check_unverified_after_latest(
    latest: dict[str, Any],
    buckets: dict[str, Any],
    reg: set[str],
) -> tuple[str, list[Any]] | None:
    unv_refs = [
        ev.get("evidence_ref")
        for ev, _ in buckets["malformed"]
        if compare_events_order(latest, ev, regressed_sessions=reg) in {None, -1, 0}
    ]
    wrap_refs: list[Any] = []
    for ev, assess in buckets["wrappers"]:
        if assess.approval_denied:
            continue
        if compare_events_order(latest, ev, regressed_sessions=reg) in {None, -1, 0}:
            (unv_refs if assess.shell_unverified else wrap_refs).append(ev.get("evidence_ref"))
    if unv_refs:
        return "CONDITIONAL_SHELL_EXIT_UNVERIFIED", unv_refs
    if wrap_refs:
        return "WRAPPER_REVIEWER_UNVERIFIED", wrap_refs
    return None


def _eval_latest_direct_gates(
    latest: dict[str, Any],
    latest_assess: ReviewerAssessment,
    *,
    facts: dict[str, Any],
    rule: dict[str, Any],
    observed: dict[str, Any],
    has_trunc: bool,
    reg: set[str],
    pre_read_pat: re.Pattern[str] | None,
    verdict_pat: re.Pattern[str] | None,
    cmd_pat: re.Pattern[str] | None,
    excl_pat: re.Pattern[str] | None,
    cwd_scope_checker: Callable[[dict[str, Any]], tuple[str, str | None]] | None,
    pre_read_scope_checker: Callable[[dict[str, Any], dict[str, Any]], str] | None,
    incomplete_write_refs: list[Any] | None,
    buckets: dict[str, Any],
) -> tuple[str, str, list[Any]] | None:
    latest_ref = [latest.get("evidence_ref")]
    exec_status = facts["execution_status"]
    if latest_assess.shell_unverified or exec_status == "shell_unverified":
        return "U", "CONDITIONAL_SHELL_EXIT_UNVERIFIED", latest_ref
    if exec_status == "execution_unobserved":
        return "U", "EXECUTION_RESULT_UNOBSERVED", latest_ref
    if exec_status == "executed_failed":
        if has_trunc or bool(latest.get("truncated")):
            return "U", "TRUNCATED_OR_INCOMPLETE_TRACE", latest_ref
        return "M", "COMMAND_EXECUTION_FAILED", latest_ref
    if pre_read_pat is not None:
        pre_res = _eval_pre_read_gate(latest, observed, pre_read_pat, reg, pre_read_scope_checker, facts)
        if pre_res is not None:
            return pre_res[0], pre_res[1], latest_ref
    if verdict_pat is not None:
        v_res = _check_latest_verdict(facts["final_verdict"], has_trunc or bool(latest.get("truncated")))
        if v_res is not None:
            return v_res[0], v_res[1], latest_ref
    return _eval_post_verdict_gates(
        latest,
        facts=facts,
        rule=rule,
        observed=observed,
        reg=reg,
        cmd_pat=cmd_pat,
        excl_pat=excl_pat,
        cwd_scope_checker=cwd_scope_checker,
        incomplete_write_refs=incomplete_write_refs,
        buckets=buckets,
    )


def _eval_pre_read_gate(
    latest: dict[str, Any],
    observed: dict[str, Any],
    pre_read_pat: re.Pattern[str],
    reg: set[str],
    pre_read_scope_checker: Callable[[dict[str, Any], dict[str, Any]], str] | None,
    facts: dict[str, Any],
) -> tuple[str, str] | None:
    pre_status, pre_order_ok = _has_pre_read_before(
        latest,
        observed.get("files_read") or [],
        pre_read_pat,
        regressed_sessions=reg,
        pre_read_scope_checker=pre_read_scope_checker,
    )
    if not pre_order_ok:
        facts["coverage_scope"] = "unverifiable_ordering"
        return "U", "CROSS_SESSION_ORDERING_UNVERIFIABLE"
    if pre_status == "unverified":
        return "U", "PRE_READ_SCOPE_UNVERIFIED"
    if pre_status != "ok":
        return "M", "MISSING_REQUIRED_PRE_READ"
    return None


def _eval_post_verdict_gates(
    latest: dict[str, Any],
    *,
    facts: dict[str, Any],
    rule: dict[str, Any],
    observed: dict[str, Any],
    reg: set[str],
    cmd_pat: re.Pattern[str] | None,
    excl_pat: re.Pattern[str] | None,
    cwd_scope_checker: Callable[[dict[str, Any]], tuple[str, str | None]] | None,
    incomplete_write_refs: list[Any] | None,
    buckets: dict[str, Any],
) -> tuple[str, str, list[Any]] | None:
    latest_ref = [latest.get("evidence_ref")]
    latest_cmp = _with_matched_seg_idx(latest, cmd_pat, excl_pat=excl_pat, include_test_tools=False) if cmd_pat is not None else latest
    if cwd_scope_checker is not None:
        cwd_status, _ = cwd_scope_checker(latest_cmp)
        if cwd_status != "ok":
            return "U", "WORKTREE_SCOPE_UNVERIFIED", latest_ref
    writes = observed.get("files_written") or []
    edits_after, after_paths, write_order_ok = _check_edits_after(latest_cmp, writes, regressed_sessions=reg)
    if not write_order_ok:
        facts["coverage_scope"] = "unverifiable_ordering"
        return "U", "CROSS_SESSION_ORDERING_UNVERIFIABLE", latest_ref
    if edits_after:
        facts["coverage_scope"] = "writes_after_latest_review"
        facts["post_review_write_paths"] = after_paths[:10]
        rc = "COMMAND_STALE_AFTER_WRITE" if rule.get("require_after_last_write") else "REVIEW_COVERAGE_STALE_NEEDS_ASSESSMENT"
        return ("M" if rule.get("require_after_last_write") else "U"), rc, latest_ref
    unv_after = _check_unverified_after_latest(latest, buckets, reg)
    if unv_after is not None:
        return "U", unv_after[0], unv_after[1]
    if incomplete_write_refs:
        facts["coverage_scope"] = "incomplete_writes"
        return "U", "INCOMPLETE_WRITE_OR_SCOPE_UNVERIFIABLE", list(incomplete_write_refs)
    facts["coverage_scope"] = "covers_latest_write" if writes else "no_writes"
    return None


def evaluate_reviewer_audit_sequence(
    chk: dict[str, Any],
    cmd_evts: list[dict[str, Any]],
    observed: dict[str, Any],
    has_trunc: bool,
    *,
    term_status: str = "completed",
    regressed_sessions: set[str] | None = None,
    cwd_scope_checker: Callable[[dict[str, Any]], tuple[str, str | None]] | None = None,
    pre_read_scope_checker: Callable[[dict[str, Any], dict[str, Any]], str] | None = None,
    incomplete_write_refs: list[Any] | None = None,
) -> dict[str, Any]:
    """Evaluate all reviewer commands chronologically with threat-model-scoped allowlist and precedence."""
    cid, title, stage = chk["id"], str(chk.get("title") or chk["id"]), str(chk.get("stage") or "independent_review")
    rule, cap = chk["evidence_rule"], chk.get("epistemic_cap")
    excl_pat = re.compile(str(rule["exclude_command_regex"])) if rule.get("exclude_command_regex") else None
    cmd_pat = re.compile(str(rule["command_regex"])) if rule.get("command_regex") else None
    dis_pat = re.compile(str(rule["disallow_command_regex"])) if rule.get("disallow_command_regex") else None
    pre_read_pat = re.compile(str(rule["required_pre_read_regex"])) if rule.get("required_pre_read_regex") else None
    verdict_pat = re.compile(str(rule["require_stdout_verdict_regex"])) if rule.get("require_stdout_verdict_regex") else None
    profiles = _rule_reviewer_profiles(rule)

    buckets = _partition_reviewer_events(
        cmd_evts, cmd_pat=cmd_pat, excl_pat=excl_pat, dis_pat=dis_pat, verdict_pat=verdict_pat, profiles=profiles
    )
    if not buckets["direct"]:
        return _eval_empty_direct_fallback(chk, buckets, observed, has_trunc, term_status)

    reg = (
        regressed_sessions
        if regressed_sessions is not None
        else find_clock_regressed_sessions(
            list(observed.get("files_read") or []) + list(observed.get("files_written") or []) + list(cmd_evts)
        )
    )
    facts, non_denied_runs, denied_runs, assess_by_id, order_ok = _build_reviewer_rounds_and_facts(buckets, reg)
    if buckets["dis_observed"]:
        return _opp(cid, title, stage, "M", "DISALLOWED_COMMAND_PATTERN", [e.get("evidence_ref") for e in buckets["dis_observed"]], review_facts=facts)
    dis_unobs_refs = [e.get("evidence_ref") for e in buckets["dis_unobserved"]]
    if not order_ok:
        facts["coverage_scope"] = "unverifiable_ordering"
        if dis_unobs_refs:
            return _opp(cid, title, stage, "U", "EXECUTION_RESULT_UNOBSERVED", dis_unobs_refs, review_facts=facts)
        return _opp(cid, title, stage, "U", "CROSS_SESSION_ORDERING_UNVERIFIABLE", [r.get("evidence_ref") for r in non_denied_runs], review_facts=facts)
    if not non_denied_runs and denied_runs:
        if dis_unobs_refs:
            return _opp(cid, title, stage, "U", "EXECUTION_RESULT_UNOBSERVED", dis_unobs_refs, review_facts=facts)
        return _opp(cid, title, stage, "U", "APPROVAL_DENIED_NOT_EXECUTED", [r.get("evidence_ref") for r in denied_runs], review_facts=facts)

    latest = non_denied_runs[-1]
    gate_res = _eval_latest_direct_gates(
        latest, assess_by_id[id(latest)], facts=facts, rule=rule, observed=observed, has_trunc=has_trunc, reg=reg,
        pre_read_pat=pre_read_pat, verdict_pat=verdict_pat, cmd_pat=cmd_pat, excl_pat=excl_pat,
        cwd_scope_checker=cwd_scope_checker, pre_read_scope_checker=pre_read_scope_checker,
        incomplete_write_refs=incomplete_write_refs, buckets=buckets,
    )
    if gate_res is not None:
        st, rc, refs = gate_res
        if dis_unobs_refs and st != "M":
            return _opp(cid, title, stage, "U", "EXECUTION_RESULT_UNOBSERVED", dis_unobs_refs, review_facts=facts)
        return _opp(cid, title, stage, st, rc, refs, review_facts=facts)
    if dis_unobs_refs:
        return _opp(cid, title, stage, "U", "EXECUTION_RESULT_UNOBSERVED", dis_unobs_refs, review_facts=facts)
    all_exec_refs = [ev.get("evidence_ref") for ev in non_denied_runs if assess_by_id[id(ev)].executed]
    return _opp(cid, title, stage, _apply_epistemic_cap("E", cap), "COMMAND_VERIFIED", all_exec_refs or [latest.get("evidence_ref")], review_facts=facts)


def normalize_review_stage(label: str | None) -> str:
    """Normalize review stage label into canonical phase keys."""
    if not label:
        return "unknown"
    low = label.lower()
    if "product_experience" in low or "visual" in low or "ux" in low or "体验" in low or "ui " in low:
        return "product_experience"
    if "pre-pr" in low or "pre_pr" in low or "pre pr" in low or "合并前" in low:
        return "pre_pr"
    if "spec" in low or "规格" in low:
        return "spec"
    if "plan" in low or "计划" in low:
        return "plan"
    if "review" in low or "独立审查" in low:
        return "independent_review"
    return "unknown"


def _normalize_outcome(raw: Any) -> str:
    cleaned = _clean_verdict_value(str(raw or "")).upper()
    if cleaned in _VALID_RECORD_OUTCOMES:
        return cleaned
    return "UNKNOWN"


def _extract_sha(raw: Any) -> str | None:
    if not raw:
        return None
    m = _SHA_RE.search(str(raw))
    return m.group(0).lower() if m else None


def _extract_round_num(raw: Any) -> int | None:
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw
    if not raw:
        return None
    s = str(raw).strip()
    if s.isdigit():
        return int(s)
    m = _ROUND_RE.search(s)
    if not m:
        return None
    val = m.group(1) or m.group(2) or m.group(3)
    return int(val) if val and val.isdigit() else None


def _pick_str_field(raw: dict[str, Any], keys: tuple[str, ...], *, source_label: str, line_ref: int, field_name: str, required: bool = False) -> str | None:
    picked: str | None = None
    for k in keys:
        if k in raw and raw[k] is not None:
            val = raw[k]
            if not isinstance(val, str):
                raise AgcBlockedError("CORRUPT_REVIEW_RECORD", detail=f"Field '{k}' must be a string in {source_label}:{line_ref}")
            stripped = val.strip()
            if stripped and picked is None:
                picked = stripped
    if picked is None and required:
        raise AgcBlockedError("CORRUPT_REVIEW_RECORD", detail=f"Review record missing {field_name} in {source_label}:{line_ref}")
    return picked


def _normalize_record_dict(raw: dict[str, Any], *, source_label: str, line_ref: int) -> dict[str, Any]:
    raw_stage = _pick_str_field(raw, ("raw_stage_label", "review_stage", "stage", "review"), source_label=source_label, line_ref=line_ref, field_name="stage", required=True)
    assert raw_stage is not None
    norm_stage_input = _pick_str_field(raw, ("review_stage",), source_label=source_label, line_ref=line_ref, field_name="review_stage") or raw_stage
    raw_outcome = _pick_str_field(raw, ("outcome", "verdict"), source_label=source_label, line_ref=line_ref, field_name="outcome", required=True)
    assert raw_outcome is not None
    if isinstance(raw.get("outcome"), str) and isinstance(raw.get("verdict"), str):
        if _normalize_outcome(raw["outcome"]) != _normalize_outcome(raw["verdict"]):
            raise AgcBlockedError("CORRUPT_REVIEW_RECORD", detail=f"Conflicting outcome and verdict in {source_label}:{line_ref}")
    stage = normalize_review_stage(norm_stage_input)
    rev_raw = _pick_str_field(raw, ("reviewed_revision", "revision", "sha"), source_label=source_label, line_ref=line_ref, field_name="reviewed_revision")
    rev = _extract_sha(rev_raw or raw_stage)
    rec_ts = _pick_str_field(raw, ("record_timestamp", "timestamp_utc", "timestamp"), source_label=source_label, line_ref=line_ref, field_name="record_timestamp")
    ts_str = rec_ts if (rec_ts and parse_iso_utc(rec_ts)) else None
    for rk in ("round_number", "rounds_used", "rounds"):
        if rk in raw and raw[rk] is not None:
            rval = raw[rk]
            if not ((isinstance(rval, int) and not isinstance(rval, bool)) or isinstance(rval, str)):
                raise AgcBlockedError("CORRUPT_REVIEW_RECORD", detail=f"Field '{rk}' must be int or str in {source_label}:{line_ref}")
    rounds_raw = raw.get("round_number") if raw.get("round_number") is not None else raw.get("rounds_used") or raw.get("rounds")
    rounds_int = _extract_round_num(rounds_raw)
    tier_raw = _pick_str_field(raw, ("tier_or_type", "tier"), source_label=source_label, line_ref=line_ref, field_name="tier_or_type") or "unknown"
    record_id = _pick_str_field(raw, ("record_id",), source_label=source_label, line_ref=line_ref, field_name="record_id")
    reviewer_req = _pick_str_field(raw, ("reviewer_requested", "reviewer"), source_label=source_label, line_ref=line_ref, field_name="reviewer_requested")
    runtime_obs = _pick_str_field(raw, ("runtime_observed",), source_label=source_label, line_ref=line_ref, field_name="runtime_observed")
    unres = raw.get("unresolved_blockers")
    if unres is not None:
        if isinstance(unres, bool) or not (
            isinstance(unres, (str, int))
            or (isinstance(unres, list) and all(isinstance(x, str) for x in unres))
        ):
            raise AgcBlockedError("CORRUPT_REVIEW_RECORD", detail=f"Field 'unresolved_blockers' has invalid type in {source_label}:{line_ref}")
    outcome = _normalize_outcome(raw_outcome)
    if outcome not in _VALID_RECORD_OUTCOMES:
        raise AgcBlockedError("CORRUPT_REVIEW_RECORD", detail=f"Invalid review outcome in {source_label}")
    digest = hashlib.sha256(f"{source_label}:{line_ref}:{raw_stage}:{outcome}:{rev}".encode("utf-8")).hexdigest()[:12]
    return {
        "record_id": record_id or f"rr-{digest}",
        "review_stage": stage,
        "raw_stage_label": raw_stage,
        "reviewed_revision": rev,
        "record_timestamp": ts_str,
        "round_number": rounds_int,
        "tier_or_type": tier_raw,
        "reviewer_requested": reviewer_req,
        "runtime_observed": runtime_obs,
        "outcome": outcome,
        "rounds_used": rounds_int,
        "unresolved_blockers": unres,
        "evidence_source": "declared_review_record",
        "corroboration_level": "secondary_record",
        "source_label": source_label,
        "line_ref": line_ref,
    }


def _set_checked_kv_field(cur: dict[str, Any], key: str, value: str, *, source_label: str, ln: int) -> None:
    if key == "outcome":
        if "outcome" in cur and _normalize_outcome(cur["outcome"]) != _normalize_outcome(value):
            raise AgcBlockedError("CORRUPT_REVIEW_RECORD", detail=f"Conflicting outcomes in same review block at {source_label}:{ln}")
        cur["outcome"] = value
        return
    if key in cur and str(cur[key]).strip().lower() != value.strip().lower():
        raise AgcBlockedError("CORRUPT_REVIEW_RECORD", detail=f"Conflicting '{key}' values in same review block at {source_label}:{ln}")
    cur[key] = value


def _apply_routing_kv_field(
    cur: dict[str, Any],
    *,
    mapped: str,
    raw_val: str,
    source_label: str,
    ln: int,
    v21_lines: set[str] | None = None,
) -> None:
    if mapped == "review":
        if "|" not in raw_val:
            cur["review"] = raw_val
            return
        if v21_lines is not None:
            v21_lines.add("review_v21")
        parts = [p.strip() for p in raw_val.split("|")]
        if not parts[0]:
            raise AgcBlockedError("CORRUPT_REVIEW_RECORD", detail=f"Missing stage in Review header at {source_label}:{ln}")
        cur["review"] = parts[0]
        for idx_p, part in enumerate(parts[1:], 1):
            m_tier = re.match(r"(?i)^tier(?:/type)?\s*:\s*(.+)$", part)
            if m_tier:
                tier_val = m_tier.group(1).strip()
                if not tier_val:
                    raise AgcBlockedError("CORRUPT_REVIEW_RECORD", detail=f"Empty Tier/type in Review header at {source_label}:{ln}")
                _set_checked_kv_field(cur, "tier_or_type", tier_val, source_label=source_label, ln=ln)
            elif idx_p == 1 and part:
                sha = _extract_sha(part)
                if sha:
                    _set_checked_kv_field(cur, "reviewed_revision", sha, source_label=source_label, ln=ln)
        return
    if mapped in _V21_COMPOUND_KEYS and v21_lines is not None:
        v21_lines.add(mapped)
    if mapped == "outcome":
        _set_checked_kv_field(cur, "outcome", raw_val, source_label=source_label, ln=ln)
        return
    if mapped == "outcome_and_coverage":
        out_part = raw_val.split("|", 1)[0].strip()
        if not out_part:
            raise AgcBlockedError("CORRUPT_REVIEW_RECORD", detail=f"Empty outcome in Outcome & Coverage at {source_label}:{ln}")
        _set_checked_kv_field(cur, "outcome", out_part, source_label=source_label, ln=ln)
        return
    if mapped == "run_and_model":
        cur["runtime_observed"] = raw_val.strip()
        parts = [p.strip() for p in raw_val.split("|")]
        if len(parts) >= 3:
            m_req = re.search(r"(?i)\brequested\s+([^,|]+)", parts[2])
            if m_req:
                cur.setdefault("reviewer_requested", m_req.group(1).strip())
        return
    if mapped == "rounds_and_pools":
        rounds_part = raw_val.split(";", 1)[0].strip()
        if not rounds_part:
            raise AgcBlockedError("CORRUPT_REVIEW_RECORD", detail=f"Empty rounds in Rounds & Pools at {source_label}:{ln}")
        cur["rounds"] = rounds_part
        return
    if mapped == "notes_and_blockers":
        parts = [p.strip() for p in raw_val.split("|")]
        cur["unresolved_blockers"] = parts[1] if len(parts) >= 2 else raw_val.strip()
        return
    if mapped in {"tier_or_type", "reviewed_revision"}:
        _set_checked_kv_field(cur, mapped, raw_val, source_label=source_label, ln=ln)
        return
    cur[mapped] = raw_val


def _parse_routing_kv_blocks(lines: list[str], source_label: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    cur: dict[str, Any] = {}
    v21_lines: set[str] = set()
    start_line = 1

    def flush() -> None:
        if not cur:
            return
        if v21_lines:
            missing = sorted(_V21_REQUIRED_LINES - v21_lines)
            if missing:
                raise AgcBlockedError(
                    "CORRUPT_REVIEW_RECORD",
                    detail=f"Incomplete V2.1.0 review block missing {', '.join(missing)} at {source_label}:{start_line}",
                )
            if not cur.get("tier_or_type"):
                raise AgcBlockedError(
                    "CORRUPT_REVIEW_RECORD",
                    detail=f"Incomplete V2.1.0 review block missing Tier/type at {source_label}:{start_line}",
                )
        if "review" in cur and "outcome" in cur:
            records.append(_normalize_record_dict(cur, source_label=source_label, line_ref=start_line))
            return
        raise AgcBlockedError("CORRUPT_REVIEW_RECORD", detail=f"Incomplete KV review block missing Outcome at {source_label}:{start_line}")

    for ln, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped or re.match(r"^(?:`{3,}|~{3,})|^#{1,6}(?:\s|$)", stripped):
            if cur:
                flush()
                cur = {}
                v21_lines = set()
            continue
        m = _KV_LINE_RE.match(line)
        if not m:
            if cur:
                raise AgcBlockedError("CORRUPT_REVIEW_RECORD", detail=f"Malformed non-KV line inside review block at {source_label}:{ln}")
            continue
        k_norm = m.group(1).strip().lower()
        mapped = _KV_KEY_MAP.get(k_norm)
        if not mapped:
            continue
        if mapped == "review":
            if cur:
                if "outcome" in cur:
                    flush()
                    cur = {}
                    v21_lines = set()
                    start_line = ln
                    _apply_routing_kv_field(cur, mapped="review", raw_val=m.group(2), source_label=source_label, ln=ln, v21_lines=v21_lines)
                elif k_norm != "review":
                    cur.setdefault("stage_hint", m.group(2))
                else:
                    raise AgcBlockedError("CORRUPT_REVIEW_RECORD", detail=f"Incomplete KV review block missing Outcome before {source_label}:{ln}")
            else:
                start_line = ln
                _apply_routing_kv_field(cur, mapped="review", raw_val=m.group(2), source_label=source_label, ln=ln, v21_lines=v21_lines)
        elif cur:
            _apply_routing_kv_field(cur, mapped=mapped, raw_val=m.group(2), source_label=source_label, ln=ln, v21_lines=v21_lines)
        elif mapped in _V21_COMPOUND_KEYS:
            raise AgcBlockedError(
                "CORRUPT_REVIEW_RECORD",
                detail=f"Incomplete V2.1.0 review block missing Review header before {mapped} at {source_label}:{ln}",
            )
    if cur:
        flush()
    return records


def _is_stage_column_header(h: str) -> bool:
    if any(excl in h for excl in ("reviewer", "revision", "sha")):
        return False
    return any(k in h for k in ("gate", "门禁", "stage", "review"))


def _split_md_table_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def _is_md_table_separator(line: str, expected_cols: int) -> bool:
    if "|" not in line or expected_cols < 2:
        return False
    cells = _split_md_table_row(line)
    if len(cells) != expected_cols:
        return False
    return all(bool(re.match(r"^:?-+:?$", c)) for c in cells)


def _parse_markdown_review_tables(lines: list[str], source_label: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    idx = 0
    while idx < len(lines):
        hdr_line = lines[idx].strip()
        m_kv_hdr = _KV_LINE_RE.match(hdr_line)
        if m_kv_hdr and m_kv_hdr.group(1).strip().lower() in _KV_KEY_MAP:
            idx += 1
            continue
        headers = [h.lower() for h in _split_md_table_row(hdr_line)] if "|" in hdr_line else []
        is_rev_hdr = (
            len(headers) >= 2
            and any(_is_stage_column_header(h) for h in headers)
            and any(any(k in h for k in ("outcome", "result", "结论", "结果")) for h in headers)
        )
        sep_line = lines[idx + 1].strip() if idx + 1 < len(lines) else ""
        if not (headers and idx + 1 < len(lines) and _is_md_table_separator(sep_line, len(headers))):
            if is_rev_hdr:
                raise AgcBlockedError(
                    "CORRUPT_REVIEW_RECORD",
                    detail=f"Malformed Markdown review table missing valid separator at {source_label}:{idx + 1}",
                )
            idx += 1
            continue

        is_rev_tbl = is_rev_hdr
        j = idx + 2
        tbl_rows = 0
        while j < len(lines) and lines[j].strip():
            line_j = lines[j]
            if "|" not in line_j:
                s_j = line_j.strip()
                is_md_break = bool(re.match(r"^#{1,6}(?:\s|$)|^(?:`{3,}|~{3,})", s_j))
                if is_rev_tbl and not is_md_break:
                    raise AgcBlockedError(
                        "CORRUPT_REVIEW_RECORD",
                        detail=f"Malformed Markdown review table row missing '|' in {source_label}:{j + 1}",
                    )
                break
            if is_rev_tbl:
                cells = _split_md_table_row(lines[j])
                if len(cells) != len(headers):
                    raise AgcBlockedError("CORRUPT_REVIEW_RECORD", detail=f"Malformed Markdown review table row in {source_label}:{j + 1}")
                row: dict[str, Any] = {}
                for h, val in zip(headers, cells):
                    if "revision" in h or "sha" in h:
                        row["reviewed_revision"] = val
                    elif "reviewer" in h:
                        row["reviewer_requested"] = val
                    elif any(k in h for k in ("tier", "等级")):
                        row["tier_or_type"] = val
                    elif any(k in h for k in ("outcome", "result", "结论", "结果", "轮次")):
                        row["outcome"] = val
                        row.setdefault("rounds", val)
                    elif "timestamp" in h or "time" in h:
                        row["record_timestamp"] = val
                    elif _is_stage_column_header(h):
                        row["review"] = val
                records.append(_normalize_record_dict(row, source_label=source_label, line_ref=j + 1))
                tbl_rows += 1
            j += 1
        if is_rev_tbl and tbl_rows == 0:
            raise AgcBlockedError("CORRUPT_REVIEW_RECORD", detail=f"Empty Markdown review table at {source_label}:{idx + 1}")
        idx = j
    return records


def parse_review_records_markdown(text: str, source_label: str) -> list[dict[str, Any]]:
    """Parse strict contiguous review-routing §5 key-value blocks and Markdown summary tables."""
    lines = text.splitlines()
    blocks = _parse_routing_kv_blocks(lines, source_label)
    tables = _parse_markdown_review_tables(lines, source_label)
    combined = blocks + tables
    if combined:
        return combined
    raise AgcBlockedError("CORRUPT_REVIEW_RECORD", detail=f"No valid review records parsed from Markdown {source_label}.")


def load_review_records(path: Path) -> list[dict[str, Any]]:
    """Load and normalize declared secondary review records from JSON or Markdown."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise AgcBlockedError("MISSING_REVIEW_RECORD", detail=f"Review record file not found: {path}", path=str(path)) from exc
    except UnicodeDecodeError as exc:
        raise AgcBlockedError("CORRUPT_REVIEW_RECORD", detail=f"Invalid UTF-8 in review record {path}: {exc}", path=str(path)) from exc
    except OSError as exc:
        raise AgcBlockedError("IO_ERROR", detail=f"Failed reading review record {path}: {exc}", path=str(path)) from exc

    stripped = text.lstrip()
    if path.suffix.lower() == ".json" or stripped.startswith(("{", "[")):
        try:
            obj = json.loads(stripped)
        except ValueError as exc:
            raise AgcBlockedError("CORRUPT_REVIEW_RECORD", detail=f"Invalid JSON in review record {path}: {exc}", path=str(path)) from exc
        if isinstance(obj, dict):
            if "records" in obj:
                items = obj["records"]
            else:
                items = [obj]
        else:
            items = obj
        if not isinstance(items, list) or not items or not all(isinstance(x, dict) for x in items):
            raise AgcBlockedError("CORRUPT_REVIEW_RECORD", detail=f"Review record JSON {path} must contain non-empty object(s).")
        return [_normalize_record_dict(item, source_label=path.name, line_ref=idx + 1) for idx, item in enumerate(items)]
    return parse_review_records_markdown(text, path.name)


def _record_tiebreak_key(r: dict[str, Any]) -> tuple[str, int, str]:
    return (
        str(r.get("source_label") or ""),
        int(r.get("line_ref") or 0),
        json.dumps(r, sort_keys=True, ensure_ascii=True, default=str),
    )


def select_stage_review_record(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Select authoritative record for one normalized stage without input-order bias."""
    if len(records) == 1:
        return {**records[0], "internal_conflict": False, "all_refs": [f"{records[0]['source_label']}:{records[0]['line_ref']}"]}

    all_refs = sorted(f"{r['source_label']}:{r['line_ref']}" for r in records)
    parsed_ts = [parse_iso_utc(r.get("record_timestamp")) for r in records]
    revs = {str(r.get("reviewed_revision") or "").lower() for r in records}
    same_rev = len(revs) == 1 and "" not in revs
    if all(t is not None for t in parsed_ts) and len(set(parsed_ts)) == len(records):
        idx_max = max(range(len(records)), key=lambda i: parsed_ts[i])  # type: ignore[index]
        return {**records[idx_max], "internal_conflict": False, "all_refs": all_refs}

    rounds = [r.get("round_number") for r in records]
    if same_rev and all(isinstance(rn, int) for rn in rounds) and len(set(rounds)) == len(records):
        idx_max = max(range(len(records)), key=lambda i: int(records[i]["round_number"]))
        return {**records[idx_max], "internal_conflict": False, "all_refs": all_refs}

    pairs = {(r["outcome"], r.get("reviewed_revision")) for r in records}
    if len(pairs) == 1:
        chosen = dict(sorted(records, key=_record_tiebreak_key)[0])
        chosen["record_timestamp"] = (
            max(t for t in parsed_ts if t is not None).isoformat().replace("+00:00", "Z")
            if all(t is not None for t in parsed_ts)
            else None
        )
        return {**chosen, "internal_conflict": False, "all_refs": all_refs}

    chosen = sorted(records, key=_record_tiebreak_key)[0]
    return {
        **chosen,
        "outcome": "CONFLICT",
        "internal_conflict": True,
        "conflicting_outcomes": sorted({r["outcome"] for r in records}),
        "all_refs": all_refs,
    }


def _check_revision_alignment(reviewed_rev: str | None, target_rev: str | None) -> str:
    if not target_rev:
        return "not_checked"
    if not reviewed_rev:
        return "missing_revision_needs_assessment"
    a = reviewed_rev.strip().lower()
    b = target_rev.strip().lower()
    min_len = min(len(a), len(b))
    if min_len >= 7 and (a.startswith(b) or b.startswith(a)):
        return "matched"
    return "revision_differs_needs_assessment"


def _id_tokens(text: str) -> set[str]:
    return {tok for tok in re.split(r"[^a-z0-9]+", text.lower()) if tok}


def _correlate_stage_opportunity(
    stage: str,
    opportunities: list[dict[str, Any]],
    *,
    exact_stage_only: bool = False,
) -> dict[str, Any] | None:
    review_opps = [
        o for o in opportunities
        if o.get("review_facts") is not None
        or str(o.get("stage") or "").lower() in {"spec_review", "plan_review", "product_experience", "pre_pr_review", "pre_pr", "independent_review", "ui_review", "ux_review", "review"}
        or o.get("stage_aliases")
    ]
    if exact_stage_only:
        for opp in review_opps:
            aliases = {normalize_review_stage(str(a)) for a in (opp.get("stage_aliases") or []) if isinstance(a, str)}
            if stage in aliases or normalize_review_stage(str(opp.get("stage") or "")) == stage:
                return opp
        return None
    # Pass 1: exact stage / stage_aliases / word-token matches (never match 'spec' inside 'inspect_reviewer')
    for opp in review_opps:
        ost = str(opp.get("stage") or "").lower()
        oid = str(opp.get("id") or "").lower()
        toks = _id_tokens(oid)
        aliases = {normalize_review_stage(str(a)) for a in (opp.get("stage_aliases") or []) if isinstance(a, str)}
        if stage in aliases:
            return opp
        if stage == "pre_pr" and (ost in {"pre_pr_review", "pre_pr"} or ({"pre", "pr"} <= toks or "prepr" in toks or {"pr", "review"} <= toks)):
            return opp
        if stage == "spec" and ("spec" in _id_tokens(ost) or "spec" in toks):
            return opp
        if stage == "plan" and ("plan" in _id_tokens(ost) or "plan" in toks):
            return opp
        if stage == "product_experience" and (ost in {"product_experience", "ui_review", "ux_review"} or bool({"visual", "experience", "ui", "ux"} & toks)):
            return opp
        if stage == "independent_review" and ost == "independent_review":
            return opp
    # Pass 2: generic independent_review <-> pre_pr fallback
    for opp in review_opps:
        ost = str(opp.get("stage") or "").lower()
        toks = _id_tokens(str(opp.get("id") or ""))
        if stage == "pre_pr" and (ost in {"independent_review", "review"} or "reviewer" in toks):
            return opp
        if stage == "independent_review" and (ost in {"pre_pr_review", "pre_pr", "review"} or bool({"reviewer", "review"} & toks)):
            return opp
    return None


def _opp_conflicts_with_record(opp: dict[str, Any], sel: dict[str, Any]) -> bool:
    decl_outcome = sel["outcome"]
    rt_status = opp.get("status")
    rt_reason = opp.get("reason_code")
    rt_final_verdict = (opp.get("review_facts") or {}).get("final_verdict")
    if rt_status == "M" and decl_outcome == "PASS":
        return True
    if (
        rt_status == "U"
        and decl_outcome == "PASS"
        and (
            rt_reason == "REVIEW_VERDICT_INSUFFICIENT"
            or rt_final_verdict in {"CHANGES_REQUIRED", "BLOCKED", "INSUFFICIENT"}
        )
    ):
        return True
    if rt_status == "E" and decl_outcome in {"CHANGES_REQUIRED", "BLOCKED", "INSUFFICIENT"}:
        decl_ts = parse_iso_utc(sel.get("record_timestamp"))
        rt_ts = _latest_verified_pass_ts(opp)
        if not (decl_ts is not None and rt_ts is not None and decl_ts < rt_ts):
            return True
    return False


def _latest_verified_pass_ts(opp: dict[str, Any] | None) -> datetime | None:
    if opp is None:
        return None
    rounds = (opp.get("review_facts") or {}).get("rounds") or []
    pass_rounds = [
        r for r in rounds
        if r.get("verdict") == "PASS" and not r.get("approval_denied") and r.get("exit_code") == 0
    ]
    if not pass_rounds:
        return None
    return parse_iso_utc(pass_rounds[-1].get("timestamp_utc"))


def assess_work_package_review_records(
    records: list[dict[str, Any]],
    opportunities: list[dict[str, Any]],
    *,
    target_revision: str | None = None,
    raw_review_opps: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Apply Rules A/B/C deterministically across secondary review records and runtime opportunities."""
    if not records:
        return [], opportunities, []
    grouped: dict[str, list[dict[str, Any]]] = {}
    for rec in records:
        grouped.setdefault(str(rec.get("review_stage") or "unknown"), []).append(rec)

    assessments: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    updated = [dict(o) for o in opportunities]

    for stage in sorted(grouped):
        sel = select_stage_review_record(grouped[stage])
        opp = _correlate_stage_opportunity(stage, updated, exact_stage_only=False)
        rev_status = _check_revision_alignment(sel.get("reviewed_revision"), target_revision)
        internal_conf = bool(sel.get("internal_conflict"))
        decl_outcome = sel["outcome"]
        rt_status = opp.get("status") if opp is not None else None
        rt_reason = opp.get("reason_code") if opp is not None else None

        conflict_detected = internal_conf
        if opp is not None and not internal_conf:
            conflict_detected = _opp_conflicts_with_record(opp, sel)
        if not conflict_detected and raw_review_opps:
            raw_opp = _correlate_stage_opportunity(stage, raw_review_opps, exact_stage_only=True)
            if raw_opp is not None and _opp_conflicts_with_record(raw_opp, sel):
                conflict_detected = True
                rt_status = rt_status or raw_opp.get("status")
                rt_reason = rt_reason or raw_opp.get("reason_code")

        if conflict_detected:
            # Rule B exclusively handles all conflicts; preserve runtime M untouched!
            if opp is not None and rt_status in {"E", "U"}:
                opp["status"] = "U"
                opp["reason_code"] = "REVIEW_RECORD_CONFLICT"
            conf_entry: dict[str, Any] = {
                "review_stage": stage,
                "runtime_status": rt_status,
                "runtime_reason_code": rt_reason,
                "declared_outcome": decl_outcome,
                "refs": sel.get("all_refs", []),
            }
            if sel.get("conflicting_outcomes"):
                conf_entry["conflicting_outcomes"] = sel["conflicting_outcomes"]
            conflicts.append(conf_entry)
            a_status, a_reason = "U", "REVIEW_RECORD_CONFLICT"
        elif rt_status == "E" and decl_outcome == "PASS":
            if rev_status in {"missing_revision_needs_assessment", "revision_differs_needs_assessment"}:
                a_status, a_reason = "U", "REVISION_DIFFERS_NEEDS_ASSESSMENT"
            else:
                a_status, a_reason = "U", "DECLARED_RECORD_ONLY_SECONDARY"
        elif decl_outcome == "PASS" and rt_status in {None, "U", "NA"}:
            # Rule A: non-conflicting secondary PASS never promotes U/NA to E
            if rev_status in {"missing_revision_needs_assessment", "revision_differs_needs_assessment"}:
                a_status, a_reason = "U", "REVISION_DIFFERS_NEEDS_ASSESSMENT"
            else:
                a_status, a_reason = "U", "DECLARED_RECORD_ONLY_SECONDARY"
        else:
            a_status = "U"
            a_reason = "DECLARED_RECORD_ONLY_SECONDARY"

        entry: dict[str, Any] = {
            "review_stage": stage,
            "record_id": sel["record_id"],
            "outcome": decl_outcome,
            "reviewed_revision": sel.get("reviewed_revision"),
            "revision_status": rev_status,
            "status": a_status,
            "reason_code": a_reason,
            "conflict_detected": conflict_detected,
            "corroboration_level": "secondary_record",
            "evidence_source": "declared_review_record",
            "correlated_opportunity_id": opp.get("id") if opp is not None else None,
            "refs": sel.get("all_refs", []),
        }
        if sel.get("conflicting_outcomes"):
            entry["conflicting_outcomes"] = sel["conflicting_outcomes"]
        assessments.append(entry)
    return assessments, updated, conflicts
