"""Pure per-check scoped completion evaluation (P0-1) over Canonical IR."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import posixpath
import re
import stat
from typing import Any, Callable, Iterator

from .canonical_ir import (
    is_conditional_shell_command,
    normalize_posix_path_preserving_symlinks,
    opt_seq,
    strict_resolve_cd_target,
)
from .resolver import AgcBlockedError
from .review_eval import (
    _ENV_ASSIGN_ANY_RE,
    _OUTER_SHELL_OR_LAUNCHER_BINS,
    _POSIX_SHELL_BINS,
    _has_pre_read_before,
    _posix_split_segment,
    _split_top_level_delims,
    _strip_env_assignments,
    command_matches_pattern,
    compare_event_completion_before_start,
    compare_events_order,
    evaluate_reviewer_audit_sequence,
    extract_review_verdict,
    find_matched_command_segment_index,
    has_executable_command_segment,
    has_unparseable_shell_segment,
    has_unverified_shell_exit,
    is_approval_denied_event,
    order_cross_session_events,
    unwrap_outer_wrapper_inner_command,
)

_UNSAFE_BROAD_ROOTS = frozenset({
    "/", "/tmp", "/private", "/private/tmp", "/var", "/var/tmp", "/Users", "/home",
})
_REPO_SUBDIRS = frozenset({"src", "lib", "app", "pkg", "tests", "test", "docs", "scripts"})
_STRUCTURED_FILE_TOOLS = frozenset({"read_file", "write_file", "edit_file"})
_WRITE_TOOLS = frozenset({"write_file", "edit_file"})
_BENIGN_NON_TOOL_EVENT_TYPES = frozenset({
    "session_start", "session_end", "user_input", "assistant_message", "system_note",
})
_REDIR_OPS = ("1>>", "2>>", "&>>", "1>", "2>", "&>", ">>", ">|", "<>", ">")
_TEE_SKIP_FLAGS = frozenset({"-a", "-i", "-p", "--append", "--ignore-interrupts"})
_DYN_SHELL_CHARS = frozenset("$`*?~[]{}()!")
_TERMINAL_PRECEDENCE: dict[str, int] = {"failed": 0, "incomplete": 1, "unknown": 2, "completed": 3}


def _aggregate_terminal_statuses(statuses: list[str]) -> str:
    """Combine terminal statuses under strict failed > incomplete > unknown > completed precedence."""
    if not statuses:
        return "unknown"
    return min(
        (st if st in _TERMINAL_PRECEDENCE else "unknown" for st in statuses),
        key=lambda st: _TERMINAL_PRECEDENCE[st],
    )


@dataclass(frozen=True)
class ShellWriteFact:
    seg_idx: int
    raw_target: str | None
    canonical_path: str | None
    uncertain: bool


@dataclass(frozen=True)
class ShellCommandAnalysis:
    segments: list[tuple[str, str]]
    is_pure_and_chain: bool
    leading_cd: str | None
    explicit_flag_cwd: str | None
    cwd_uncertain: bool
    writes: list[ShellWriteFact]
    segment_effective_cwds: tuple[str | None, ...] = ()
    segment_cwd_uncertain: tuple[bool, ...] = ()


@dataclass(frozen=True)
class ScopeContext:
    anchor: str | None
    anchor_source: str
    anchor_is_explicit: bool
    anchor_owns_writes: bool
    anchor_ambiguous: bool
    active_write_roots: tuple[str, ...]
    library_roots: tuple[str, ...]
    disjoint_session_roots: tuple[str, ...]
    session_cwds: dict[str, str | None]
    anchor_aliases: tuple[str, ...] = ()
    invalid_session_cwds: frozenset[str] = frozenset()


def _resolve_optional_abs_cwd(raw: Any, *, invalid_flag: bool = False) -> tuple[str | None, bool]:
    """Parse an optional absolute CWD; distinguish absent (None) from present-but-invalid."""
    if invalid_flag:
        return None, True
    if raw is None:
        return None, False
    if not isinstance(raw, str):
        return None, True
    stripped = raw.strip()
    if not stripped or not stripped.startswith("/") or any(ch in stripped for ch in ("$", "`", "\x00", "\n", "\r")):
        return None, True
    canon = norm_abs_path(stripped)
    return (canon, False) if canon is not None else (None, True)


def _resolve_event_cwd(ev: dict[str, Any], sess_cwd: str | None) -> tuple[str | None, str | None, bool]:
    """Resolve (ev_cwd, effective_base_cwd, ev_cwd_invalid) without falling back on invalid ev.cwd."""
    ev_cwd, invalid = _resolve_optional_abs_cwd(ev.get("cwd"), invalid_flag=bool(ev.get("cwd_invalid")))
    if invalid:
        return None, None, True
    return ev_cwd, (ev_cwd if ev_cwd is not None else sess_cwd), False


def norm_abs_path(raw: str | None, *, base_cwd: str | None = None) -> str | None:
    """Normalize a literal path into canonical POSIX absolute form without collapsing symlink/.. lexically."""
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip().strip("'\"")
    if not cleaned or cleaned.startswith("~"):
        return None
    if cleaned.startswith("/"):
        return normalize_posix_path_preserving_symlinks(cleaned)
    if isinstance(base_cwd, str) and base_cwd.strip().startswith("/"):
        return normalize_posix_path_preserving_symlinks(posixpath.join(base_cwd.strip(), cleaned))
    return None


def is_valid_scope_root(path: str | None) -> bool:
    if not path or not path.startswith("/"):
        return False
    if posixpath.normpath(path) in _UNSAFE_BROAD_ROOTS:
        return False
    try:
        real = posixpath.normpath(os.path.realpath(path))
    except OSError:
        return False
    return real not in _UNSAFE_BROAD_ROOTS


def path_within_root(path: str | None, root: str | None) -> bool:
    if not path or not root:
        return False
    p, r = posixpath.normpath(path), posixpath.normpath(root)
    return p == r or (r != "/" and p.startswith(r + "/"))


def paths_disjoint(path: str | None, root: str | None) -> bool:
    return bool(path and root and not path_within_root(path, root) and not path_within_root(root, path))


def _lift_repo_subdir(root: str) -> str:
    cur = root
    while posixpath.basename(cur) in _REPO_SUBDIRS:
        parent = posixpath.dirname(cur)
        if not is_valid_scope_root(parent):
            break
        cur = parent
    return cur


def _common_valid_root(paths: list[str]) -> str | None:
    parents = [posixpath.dirname(p) for p in paths if p and p.startswith("/")]
    if not parents:
        return None
    common = posixpath.commonpath(parents)
    return _lift_repo_subdir(common) if is_valid_scope_root(common) else None


def _collect_write_roots(paths: list[str]) -> tuple[str, ...]:
    common = _common_valid_root(paths)
    if common is not None:
        return (common,)
    parents = [posixpath.dirname(p) for p in paths if p and p.startswith("/")]
    if not parents or any(not is_valid_scope_root(p) for p in parents):
        return ()
    return tuple(dict.fromkeys(_lift_repo_subdir(p) for p in parents))


def _iter_unquoted_positions(seg: str) -> Iterator[int]:
    """Yield indices outside single/double quotes, backslash escapes, and `#` comments."""
    in_sq = in_dq = esc = False
    for i, ch in enumerate(seg):
        if esc:
            esc = False
        elif in_sq:
            in_sq = ch != "'"
        elif in_dq:
            if ch == "\\":
                esc = True
            elif ch == '"':
                in_dq = False
        elif ch == "#" and (i == 0 or seg[i - 1].isspace()):
            return
        elif ch == "\\":
            esc = True
        elif ch == "'":
            in_sq = True
        elif ch == '"':
            in_dq = True
        else:
            yield i


def _read_quoted_span(seg: str, i: int, quote: str) -> tuple[str, int, bool]:
    buf: list[str] = []
    esc = dyn = False
    i += 1
    while i < len(seg):
        ch = seg[i]
        if esc:
            buf.append(ch)
            esc = False
        elif quote == '"' and ch == "\\":
            esc = True
        elif ch == quote:
            return "".join(buf), i + 1, dyn
        else:
            dyn = dyn or (quote == '"' and ch in "$`")
            buf.append(ch)
        i += 1
    return "".join(buf), i, True


def _read_redir_target(seg: str, start: int) -> tuple[str, int, bool]:
    i = start
    while i < len(seg) and seg[i].isspace():
        i += 1
    if i >= len(seg):
        return "", i, True
    buf: list[str] = []
    dyn_or_bad = False
    while i < len(seg):
        ch = seg[i]
        if ch.isspace() or ch in "><|&;":
            break
        if ch in {"'", '"'}:
            part, i, bad = _read_quoted_span(seg, i, ch)
            buf.append(part)
            dyn_or_bad = dyn_or_bad or bad
            continue
        if ch == "\\" and i + 1 < len(seg):
            buf.append(seg[i + 1])
            i += 2
            continue
        dyn_or_bad = dyn_or_bad or (ch == "\\" or ch in _DYN_SHELL_CHARS)
        buf.append(ch)
        i += 1
    return "".join(buf), i, dyn_or_bad


def _match_redir_op(seg: str, idx: int) -> str | None:
    for op in _REDIR_OPS:
        if seg.startswith(op, idx):
            if op[0].isdigit() and idx > 0 and not (seg[idx - 1].isspace() or seg[idx - 1] in ";|&"):
                continue
            return op
    return None


def _is_fd_dup(seg: str, op: str, after_op: int) -> int | None:
    if not (op.endswith(">") and not op.endswith(">>") and after_op < len(seg) and seg[after_op] == "&"):
        return None
    j = after_op + 1
    while j < len(seg) and (seg[j].isdigit() or seg[j] == "-"):
        j += 1
    return j if j > after_op + 1 else None


def _scan_segment_redirs(
    seg: str, seg_idx: int, base_cwd: str | None, *, uncertain_cmd: bool
) -> list[ShellWriteFact]:
    writes: list[ShellWriteFact] = []
    skip_until = -1
    for i in _iter_unquoted_positions(seg):
        if i < skip_until:
            continue
        op = _match_redir_op(seg, i)
        if op is None:
            continue
        after_op = i + len(op)
        fd_end = _is_fd_dup(seg, op, after_op)
        if fd_end is not None:
            skip_until = fd_end
            continue
        raw_t, skip_until, bad = _read_redir_target(seg, after_op)
        if raw_t == "/dev/null":
            continue
        if not raw_t or bad:
            writes.append(ShellWriteFact(seg_idx, raw_t or None, None, uncertain=True))
            continue
        canon = norm_abs_path(raw_t, base_cwd=base_cwd)
        writes.append(ShellWriteFact(seg_idx, raw_t, canon, uncertain=uncertain_cmd or canon is None))
    return writes


def _is_tee_skip_arg(tok: str, after_dd: bool) -> bool:
    if after_dd:
        return False
    return tok in _TEE_SKIP_FLAGS or tok.startswith("--output-error") or (tok.startswith("-") and tok != "-")


def _scan_tee_writes(
    tokens: list[str], seg_idx: int, base_cwd: str | None, *, uncertain_cmd: bool
) -> list[ShellWriteFact]:
    toks = _strip_env_assignments(tokens)
    if not toks or Path(toks[0]).name.lower() != "tee":
        return []
    writes: list[ShellWriteFact] = []
    after_dd = False
    for tok in toks[1:]:
        if not after_dd and tok == "--":
            after_dd = True
            continue
        if _is_tee_skip_arg(tok, after_dd) or tok in {"/dev/null", "-"}:
            continue
        is_dyn = any(ch in _DYN_SHELL_CHARS for ch in tok)
        canon = None if is_dyn else norm_abs_path(tok, base_cwd=base_cwd)
        writes.append(ShellWriteFact(seg_idx, tok, canon, uncertain=uncertain_cmd or is_dyn or canon is None))
    return writes


def _extract_cd_target(tokens: list[str], cur_cwd: str | None) -> tuple[str | None, bool]:
    """Strict positive allowlist for cd delegated to canonical_ir.strict_resolve_cd_target."""
    return strict_resolve_cd_target(tokens, cur_cwd)


def _parse_cwd_flag_value(raw_val: str, cur_cwd: str | None) -> str | None:
    if not raw_val or raw_val.startswith("-") or any(ch in _DYN_SHELL_CHARS for ch in raw_val):
        return None
    return norm_abs_path(raw_val, base_cwd=cur_cwd)


_EXPLICIT_CWD_FLAGS: dict[str, frozenset[str]] = {
    "omp": frozenset({"--cwd"}),
    "codex": frozenset({"-C", "--cd"}),
    "agy": frozenset({"--project"}),
}


def _extract_explicit_cwd_flag(tokens: list[str], cur_cwd: str | None) -> tuple[str | None, bool]:
    toks = _strip_env_assignments(tokens)
    if not toks:
        return None, False
    flags = _EXPLICIT_CWD_FLAGS.get(Path(toks[0]).name.lower())
    if not flags:
        return None, False
    found: str | None = None
    idx = 1
    while idx < len(toks):
        tok = toks[idx]
        if tok == "--":
            break
        if tok in flags:
            if idx + 1 >= len(toks):
                return None, True
            raw_val = toks[idx + 1]
            idx += 2
        else:
            eq_match = next((tok.split("=", 1)[1] for f in flags if tok.startswith(f + "=")), None)
            if eq_match is None:
                idx += 1
                continue
            raw_val = eq_match
            idx += 1
        canon = _parse_cwd_flag_value(raw_val, cur_cwd)
        if canon is None or (found is not None and canon != found):
            return None, True
        found = canon
    return found, False


def _env_has_any_flag(tokens: list[str]) -> bool:
    """Strict minimal env allowlist: reject ANY `-*` flag before the first command token."""
    for tok in tokens[1:]:
        if tok.startswith("-"):
            return True
        if not _ENV_ASSIGN_ANY_RE.match(tok):
            break
    return False


def _step_dq_subst(seg: str, i: int, ch: str) -> tuple[bool, bool, bool]:
    """Advance double-quote state; return (still_in_dq, next_esc, hit_subst)."""
    if ch == "\\":
        return True, True, False
    if ch == '"':
        return False, False, False
    return True, False, (ch == "`" or seg.startswith("$(", i))


def _has_shell_grouping_or_subst(seg: str) -> bool:
    """Return True if segment contains unquoted subshell/brace grouping, cmd/process substitution, or unclosed quotes."""
    in_sq = in_dq = esc = False
    for i, ch in enumerate(seg):
        if esc:
            esc = False
        elif in_sq:
            in_sq = ch != "'"
        elif in_dq:
            in_dq, esc, hit = _step_dq_subst(seg, i, ch)
            if hit:
                return True
        elif ch == "#" and (i == 0 or seg[i - 1].isspace()):
            return False
        elif ch == "\\":
            esc = True
        elif ch in {"'", '"'}:
            in_sq, in_dq = (ch == "'"), (ch == '"')
        elif ch in "(){}`" or seg.startswith(("$(", "<(", ">(", "<<"), i):
            return True
    return in_sq or in_dq or esc


def _fallback_unwrapped_writes(prog: str, tokens: list[str], seg_idx: int, raw_text: str) -> list[ShellWriteFact]:
    if prog == "command" and len(tokens) >= 2 and tokens[1] in {"-v", "-V"}:
        return []
    has_unrecognized_flag = any(t.startswith("-") for t in tokens[1:])
    if prog in {"eval", "exec", "source", "."} or has_unrecognized_flag or ">" in raw_text or re.search(r"\btee\b", raw_text):
        return [ShellWriteFact(seg_idx, raw_text, None, uncertain=True)]
    return []


def _unwrap_wrapper_scope(
    prog: str,
    tokens: list[str],
    seg_idx: int,
    cur_cwd: str | None,
    *,
    depth: int,
) -> tuple[str | None, str | None, bool, bool, list[ShellWriteFact]]:
    raw_text = " ".join(tokens)
    if prog == "env" and _env_has_any_flag(tokens):
        return cur_cwd, None, False, True, [ShellWriteFact(seg_idx, raw_text, None, uncertain=True)]
    inner = unwrap_outer_wrapper_inner_command(tokens) if depth < 4 else None
    if not inner:
        mutates_cwd = prog in {"eval", "source", "."}
        return (None if mutates_cwd else cur_cwd), None, mutates_cwd, True, _fallback_unwrapped_writes(prog, tokens, seg_idx, raw_text)
    sub = _analyze_shell_command_impl(
        inner, direct_argv=None, base_cwd=cur_cwd, uncertain_base=False, depth=depth + 1,
    )
    writes = [ShellWriteFact(seg_idx, w.raw_target, w.canonical_path, uncertain=True) for w in sub.writes]
    sub_cwds = tuple(dict.fromkeys(c for c in sub.segment_effective_cwds if c is not None))
    sub_unc = sub.cwd_uncertain or any(sub.segment_cwd_uncertain) or len(sub_cwds) != 1
    return cur_cwd, (sub_cwds[0] if not sub_unc else None), False, sub_unc, writes


def _prog_name(raw: str) -> str:
    return "." if raw == "." else Path(raw).name.lower()


def _analyze_direct_argv(argv: list[str], base_cwd: str | None, *, uncertain_base: bool, depth: int = 0) -> ShellCommandAnalysis:
    stripped = _strip_env_assignments(argv)
    prog = _prog_name(stripped[0]) if stripped else ""
    writes: list[ShellWriteFact] = []
    if prog == "tee":
        writes = _scan_tee_writes(stripped, 0, base_cwd, uncertain_cmd=uncertain_base)
    elif prog in _OUTER_SHELL_OR_LAUNCHER_BINS:
        joined = " ".join(argv)
        if prog == "env" and _env_has_any_flag(stripped):
            return ShellCommandAnalysis(
                [(joined, "")], False, None, None, True,
                [ShellWriteFact(0, joined, None, uncertain=True)],
                (norm_abs_path(base_cwd),), (True,),
            )
        inner = unwrap_outer_wrapper_inner_command(argv) if depth < 4 else None
        if inner:
            sub = _analyze_shell_command_impl(
                inner, direct_argv=None, base_cwd=base_cwd,
                uncertain_base=uncertain_base, depth=depth + 1,
            )
            sub_writes = [ShellWriteFact(w.seg_idx, w.raw_target, w.canonical_path, uncertain=True) for w in sub.writes]
            return ShellCommandAnalysis(
                sub.segments, False, sub.leading_cd, sub.explicit_flag_cwd, sub.cwd_uncertain,
                sub_writes, sub.segment_effective_cwds, sub.segment_cwd_uncertain,
            )
        return ShellCommandAnalysis(
            [(joined, "")], False, None, None, True,
            _fallback_unwrapped_writes(prog, stripped, 0, joined), (norm_abs_path(base_cwd),), (True,),
        )
    flag_cwd, flag_unc = _extract_explicit_cwd_flag(argv, base_cwd)
    eff = flag_cwd if flag_cwd is not None else norm_abs_path(base_cwd)
    return ShellCommandAnalysis(
        [(" ".join(argv), "")], bool(prog) and prog not in _OUTER_SHELL_OR_LAUNCHER_BINS,
        None, flag_cwd, flag_unc, writes, (eff,), (flag_unc,),
    )


_SHELL_CTRL_PREFIX = frozenset({"!", "then", "do", "else", "elif", "if", "while", "until"})


def _strip_leading_ctrl_words(tokens: list[str]) -> tuple[list[str], bool]:
    negated = False
    while tokens and tokens[0] in _SHELL_CTRL_PREFIX:
        negated, tokens = True, tokens[1:]
    return tokens, negated


def _analyze_cd_segment(
    stripped: list[str],
    cur_cwd: str | None,
    *,
    in_pure_prefix: bool,
    negated: bool,
    delim: str,
    writes: list[ShellWriteFact],
) -> tuple[str | None, str | None, str | None, bool, bool, list[ShellWriteFact]]:
    if in_pure_prefix and not negated and delim in {"&&", ""}:
        new_cwd, bad = _extract_cd_target(stripped, cur_cwd)
        eff = None if bad else new_cwd
        return eff, eff, None, bad, bad, writes
    return None, None, None, True, True, writes


def _analyze_shell_segment(
    seg_idx: int,
    seg: str,
    delim: str,
    *,
    cur_cwd: str | None,
    in_pure_prefix: bool,
    uncertain_cmd: bool,
    depth: int = 0,
) -> tuple[str | None, str | None, str | None, bool, bool, list[ShellWriteFact]]:
    if _has_shell_grouping_or_subst(seg):
        writes = _scan_segment_redirs(seg, seg_idx, cur_cwd, uncertain_cmd=True) or [ShellWriteFact(seg_idx, seg, None, uncertain=True)]
        return None, None, None, True, True, writes
    tokens = _posix_split_segment(seg)
    if tokens is None:
        writes = _scan_segment_redirs(seg, seg_idx, cur_cwd, uncertain_cmd=True) or [ShellWriteFact(seg_idx, seg, None, uncertain=True)]
        return None, None, None, True, True, writes
    tokens, negated = _strip_leading_ctrl_words(tokens)
    stripped = _strip_env_assignments(tokens)
    prog = _prog_name(stripped[0]) if stripped else ""
    seg_unc = uncertain_cmd or negated or (not in_pure_prefix) or (delim == "|")
    writes = _scan_segment_redirs(seg, seg_idx, cur_cwd, uncertain_cmd=seg_unc)
    if prog == "cd":
        return _analyze_cd_segment(stripped, cur_cwd, in_pure_prefix=in_pure_prefix, negated=negated, delim=delim, writes=writes)
    if stripped and (">" in stripped[0] or "<" in stripped[0]):
        return None, None, None, True, True, writes
    writes.extend(_scan_tee_writes(tokens, seg_idx, cur_cwd, uncertain_cmd=seg_unc))
    if prog in _OUTER_SHELL_OR_LAUNCHER_BINS:
        next_cwd, sub_eff, bad_cd, sub_unc, sub_writes = _unwrap_wrapper_scope(prog, stripped, seg_idx, cur_cwd, depth=depth)
        writes.extend(sub_writes)
        return next_cwd, None, sub_eff, bad_cd, (sub_unc or negated), writes
    flag_cwd, flag_unc = _extract_explicit_cwd_flag(tokens, cur_cwd)
    return cur_cwd, None, flag_cwd, False, (flag_unc or negated), writes


def _analyze_shell_command_impl(
    command: str | None,
    *,
    direct_argv: list[str] | None,
    base_cwd: str | None,
    uncertain_base: bool,
    depth: int,
) -> ShellCommandAnalysis:
    if direct_argv:
        return _analyze_direct_argv(list(direct_argv), base_cwd, uncertain_base=uncertain_base, depth=depth)
    if not command or not command.strip():
        return ShellCommandAnalysis([], True, None, None, False, [], (), ())

    segs = _split_top_level_delims(command, ("&&", "||", "|", ";", "\n"))
    is_pure = not (has_unparseable_shell_segment(command) or is_conditional_shell_command(command) or has_unverified_shell_exit(command))
    cur_cwd = norm_abs_path(base_cwd)
    leading_cd = flag_cwd = None
    cwd_unc = prefix_cd_unc = False
    in_pure = True
    writes: list[ShellWriteFact] = []
    seg_eff_cwds: list[str | None] = []
    seg_unc_flags: list[bool] = []
    for idx, (seg, delim) in enumerate(segs):
        cur_cwd, lcd, fcwd, bad_cd, seg_bad, seg_w = _analyze_shell_segment(
            idx, seg, delim, cur_cwd=cur_cwd, in_pure_prefix=in_pure,
            uncertain_cmd=uncertain_base or not is_pure or prefix_cd_unc, depth=depth,
        )
        prefix_cd_unc = prefix_cd_unc or bad_cd
        leading_cd = lcd or leading_cd
        if fcwd is not None:
            if flag_cwd is not None and flag_cwd != fcwd:
                cwd_unc = True
            flag_cwd = fcwd
        cwd_unc = cwd_unc or seg_bad
        seg_eff_cwds.append(fcwd if fcwd is not None else cur_cwd)
        seg_unc_flags.append(prefix_cd_unc or seg_bad)
        writes.extend(seg_w)
        if delim and delim != "&&":
            in_pure = False
    return ShellCommandAnalysis(
        segs, is_pure, leading_cd, flag_cwd, cwd_unc, writes,
        tuple(seg_eff_cwds), tuple(seg_unc_flags),
    )


def analyze_shell_command(
    command: str | None,
    *,
    direct_argv: list[str] | None = None,
    base_cwd: str | None = None,
    exit_code: int | None = 0,
    is_error: bool = False,
    result_observed: bool = True,
) -> ShellCommandAnalysis:
    """Analyze one run_command for literal writes, leading cd, and wrapper boundaries."""
    uncertain_base = (not result_observed) or is_error or (exit_code != 0)
    return _analyze_shell_command_impl(
        command, direct_argv=direct_argv, base_cwd=base_cwd, uncertain_base=uncertain_base, depth=0,
    )


def _extract_library_roots(lib_dir: Path | None, roots: dict[str, Path] | None) -> tuple[str, ...]:
    found = [norm_abs_path(str(c)) for c in (lib_dir, (roots or {}).get("library")) if c is not None]
    return tuple(dict.fromkeys(r for r in found if r))


def _validate_explicit_root_fs(p: Path, raw_s: str, key: str) -> None:
    cur = Path(p.anchor) if p.anchor else Path("/")
    parts = p.parts[1:] if p.anchor else p.parts
    for part in parts:
        if part in {"", "."}:
            continue
        if part == "..":
            cur = Path(os.path.realpath(str(cur))).parent
            continue
        cur = cur / part
        if cur.is_symlink() and not cur.exists():
            raise AgcBlockedError(
                "INVALID_PROJECT_ROOT",
                path=raw_s,
                detail=f"Explicit {key} root '{raw_s}' traverses a dangling symlink.",
            )
    try:
        st = os.stat(str(p))
    except FileNotFoundError:
        st = None
    except OSError as exc:
        raise AgcBlockedError(
            "INVALID_PROJECT_ROOT",
            path=raw_s,
            detail=f"Explicit {key} root '{raw_s}' is not a valid directory: {exc}",
        ) from exc
    if st is not None and not stat.S_ISDIR(st.st_mode):
        raise AgcBlockedError(
            "INVALID_PROJECT_ROOT",
            path=raw_s,
            detail=f"Explicit {key} root '{raw_s}' must be a directory, not a file.",
        )


def _resolve_explicit_root_aliases(raw_val: Any, *, key: str) -> tuple[str, tuple[str, ...]]:
    raw_s = str(raw_val).strip() if raw_val is not None else ""
    if not raw_s:
        raise AgcBlockedError("INVALID_PROJECT_ROOT", path=raw_s, detail=f"Explicit {key} root must be a non-empty directory path.")
    try:
        p = Path(raw_s).expanduser()
        if not p.is_absolute():
            p = Path.cwd() / p
    except (RuntimeError, OSError, ValueError) as exc:
        raise AgcBlockedError(
            "INVALID_PROJECT_ROOT",
            path=raw_s,
            detail=f"Explicit {key} root '{raw_s}' could not be expanded: {exc}",
        ) from exc
    _validate_explicit_root_fs(p, raw_s, key)
    real = posixpath.normpath(os.path.realpath(str(p)))
    lex = posixpath.normpath(str(p))
    if not is_valid_scope_root(real):
        raise AgcBlockedError(
            "INVALID_PROJECT_ROOT",
            path=raw_s,
            detail=f"Explicit {key} root '{raw_s}' resolves to an invalid or overly broad scope root.",
        )
    lex_matches_real = (".." not in p.parts) and posixpath.normpath(os.path.realpath(lex)) == real
    if lex_matches_real and is_valid_scope_root(lex):
        return lex, tuple(dict.fromkeys((lex, real)))
    return real, (real,)


def _extract_explicit_anchor(resolved: dict[str, Any], roots: dict[str, Path] | None) -> tuple[str | None, str, tuple[str, ...]]:
    if roots is not None:
        for key in ("project", "workspace"):
            if key in roots and roots[key] is not None:
                anchor, aliases = _resolve_explicit_root_aliases(roots[key], key=key)
                return anchor, "explicit_root", aliases
    res_ws = norm_abs_path(resolved.get("workspace"))
    if is_valid_scope_root(res_ws):
        assert res_ws is not None
        real = posixpath.normpath(os.path.realpath(res_ws))
        aliases = tuple(dict.fromkeys((res_ws, real))) if is_valid_scope_root(real) else (res_ws,)
        return res_ws, "resolved_workspace", aliases
    return None, "none", ()


def _infer_anchor(
    write_owning_cwds: list[str], basis_cwds: list[str], all_write_paths: list[str]
) -> tuple[str | None, str, bool, bool]:
    if len(write_owning_cwds) == 1:
        return write_owning_cwds[0], "session_cwd", True, False
    if len(write_owning_cwds) > 1:
        common = posixpath.commonpath(write_owning_cwds)
        return (common, "session_cwd", True, False) if common in write_owning_cwds else (None, "ambiguous", False, True)
    if len(basis_cwds) == 1:
        return basis_cwds[0], "session_cwd", False, False
    if len(basis_cwds) > 1 and not all_write_paths:
        return None, "ambiguous", False, True
    if all_write_paths:
        if _common_valid_root(all_write_paths) is not None:
            return None, "write_root", False, False
        return None, "ambiguous", False, True
    return None, "none", False, False


def _collect_basis_stats(
    basis: list[tuple[str, dict[str, Any]]], sess_cwds: dict[str, str | None]
) -> tuple[list[str], list[str], list[str]]:
    all_writes: list[str] = []
    write_cwds: list[str] = []
    basis_cwds: list[str] = []
    for sid, tr in basis:
        scwd = sess_cwds.get(sid)
        if is_valid_scope_root(scwd) and scwd not in basis_cwds:
            basis_cwds.append(scwd)  # type: ignore[arg-type]
        wpaths: list[str] = []
        for ev in tr.get("events") or []:
            if ev.get("tool_name") in _WRITE_TOOLS and not ev.get("is_error") and bool(ev.get("result_observed", True)):
                _, base_cwd, cwd_inv = _resolve_event_cwd(ev, scwd)
                p = norm_abs_path(ev.get("target_path"), base_cwd=None if cwd_inv else base_cwd)
                if p:
                    wpaths.append(p)
        all_writes.extend(wpaths)
        if wpaths and is_valid_scope_root(scwd) and any(_path_strictly_within_any(wp, (scwd,)) for wp in wpaths) and scwd not in write_cwds:
            write_cwds.append(scwd)  # type: ignore[arg-type]
    return all_writes, write_cwds, basis_cwds


def select_scope_context(
    primary_entries: list[tuple[str, dict[str, Any]]],
    *,
    resolved: dict[str, Any],
    lib_dir: Path | None,
    roots: dict[str, Path] | None,
) -> ScopeContext:
    """Select active worktree scope anchor, library roots, and disjoint sibling roots."""
    sess_cwds: dict[str, str | None] = {}
    invalid_sess_cwds: set[str] = set()
    for sid, tr in primary_entries:
        sess = tr.get("session") or {}
        scwd, scwd_inv = _resolve_optional_abs_cwd(sess.get("cwd"), invalid_flag=bool(sess.get("cwd_invalid")))
        sess_cwds[sid] = scwd
        if scwd_inv:
            invalid_sess_cwds.add(sid)
    completed = [(sid, tr) for sid, tr in primary_entries if (tr.get("session") or {}).get("terminal_status") == "completed"]
    all_writes, write_cwds, basis_cwds = _collect_basis_stats(completed or primary_entries, sess_cwds)

    exp_anchor, exp_src, exp_aliases = _extract_explicit_anchor(resolved, roots)
    if exp_anchor is not None:
        anchor, anchor_src, anchor_explicit, anchor_ambig = exp_anchor, exp_src, True, False
        anchor_aliases = exp_aliases or (exp_anchor,)
        anchor_owns = bool(all_writes and any(_path_within_any(p, anchor_aliases) for p in all_writes))
    else:
        anchor, anchor_src, anchor_owns, anchor_ambig = _infer_anchor(write_cwds, basis_cwds, all_writes)
        anchor_explicit = False
        anchor_aliases = (anchor,) if anchor else ()

    active_write_roots = _collect_write_roots(all_writes)
    check_roots = {r for r in (*anchor_aliases, *active_write_roots) if r}
    disjoint = tuple(sorted({
        scwd for scwd in sess_cwds.values()
        if is_valid_scope_root(scwd) and check_roots and all(_paths_disjoint_resolved(scwd, ar) for ar in check_roots)
    }))
    return ScopeContext(
        anchor, anchor_src, anchor_explicit, anchor_owns, anchor_ambig,
        active_write_roots, _extract_library_roots(lib_dir, roots), disjoint, sess_cwds,
        anchor_aliases, frozenset(invalid_sess_cwds),
    )


def _active_scope_roots(scope_ctx: ScopeContext) -> tuple[str, ...]:
    if scope_ctx.anchor_is_explicit or scope_ctx.anchor_owns_writes:
        return scope_ctx.anchor_aliases or ((scope_ctx.anchor,) if scope_ctx.anchor else ())
    return tuple(dict.fromkeys(r for r in (*scope_ctx.anchor_aliases, *scope_ctx.active_write_roots) if r))


def _is_benign_non_tool_event(ev: dict[str, Any]) -> bool:
    et = str(ev.get("event_type") or "")
    raw_tool = ev.get("raw_tool_name")
    if et not in _BENIGN_NON_TOOL_EVENT_TYPES:
        return False
    return (not raw_tool) or (et == "system_note" and raw_tool == "CHECKPOINT")


def _paths_disjoint_resolved(path: str, root: str) -> bool:
    if not paths_disjoint(path, root):
        return False
    real_p = posixpath.normpath(os.path.realpath(path))
    real_r = posixpath.normpath(os.path.realpath(root))
    return paths_disjoint(real_p, root) and paths_disjoint(path, real_r) and paths_disjoint(real_p, real_r)


def _event_allows_disjoint_exemption(
    ev: dict[str, Any], active_roots: tuple[str, ...], sess_cwd: str | None
) -> tuple[bool, bool]:
    if (
        ev.get("truncated")
        or not bool(ev.get("result_observed", True))
        or bool(ev.get("is_error"))
        or str(ev.get("error_class") or "none") != "none"
    ):
        return False, False
    tname = ev.get("tool_name")
    if tname is None:
        return _is_benign_non_tool_event(ev), False
    if ev.get("event_type") == "governance_cli" or tname not in _STRUCTURED_FILE_TOOLS or (tname in _WRITE_TOOLS and ev.get("target_path") is None):
        return False, False
    _, base_cwd, cwd_inv = _resolve_event_cwd(ev, sess_cwd)
    if cwd_inv:
        return False, True
    canon = norm_abs_path(ev.get("target_path"), base_cwd=base_cwd)
    return bool(canon and all(_paths_disjoint_resolved(canon, ar) for ar in active_roots)), True


def _is_session_positively_disjoint(
    tr: dict[str, Any], active_roots: tuple[str, ...], sess_cwd: str | None
) -> bool:
    source, session = tr.get("source") or {}, tr.get("session") or {}
    if not active_roots or session.get("terminal_status") != "incomplete":
        return False
    if int(source.get("malformed_lines") or 0) > 0 or int(source.get("truncated_records") or 0) > 0:
        return False
    if session.get("has_truncated_output") or session.get("has_unknown_file_change"):
        return False
    file_evts = 0
    for ev in tr.get("events") or []:
        ok, is_file = _event_allows_disjoint_exemption(ev, active_roots, sess_cwd)
        if not ok:
            return False
        file_evts += int(is_file)
    return file_evts > 0


def partition_exempted_sessions(
    primary_entries: list[tuple[str, dict[str, Any]]],
    scope_ctx: ScopeContext,
) -> tuple[list[tuple[str, dict[str, Any]]], list[str], str]:
    """Exempt only positively proven disjoint incomplete sessions in multi-session WPs."""
    active_roots = _active_scope_roots(scope_ctx)
    can_exempt = len(primary_entries) > 1 and bool(active_roots) and not scope_ctx.anchor_ambiguous
    retained: list[tuple[str, dict[str, Any]]] = []
    exempted: list[str] = []
    for sid, tr in primary_entries:
        if can_exempt and sid not in scope_ctx.invalid_session_cwds and _is_session_positively_disjoint(tr, active_roots, scope_ctx.session_cwds.get(sid)):
            exempted.append(sid)
        else:
            retained.append((sid, tr))
    if not retained:
        retained, exempted = list(primary_entries), []
    statuses = [str((tr.get("session") or {}).get("terminal_status") or "unknown") for _, tr in retained]
    ret_term = _aggregate_terminal_statuses(statuses)
    return retained, exempted, ret_term


def _path_strictly_within_any(path: str | None, roots: tuple[str, ...]) -> bool:
    """Positive containment: requires BOTH lexical path and resolved realpath to stay inside resolved root."""
    if not path or not roots:
        return False
    real_p = posixpath.normpath(os.path.realpath(path))
    for r in roots:
        real_r = posixpath.normpath(os.path.realpath(r))
        if (path_within_root(path, r) or path_within_root(path, real_r)) and path_within_root(real_p, real_r):
            return True
    return False


def _path_within_any(path: str | None, roots: tuple[str, ...]) -> bool:
    """Conservative overlap check (lexical or resolved) used for write inclusion."""
    if not path or not roots:
        return False
    real_p = posixpath.normpath(os.path.realpath(path))
    p_forms = (path, real_p) if real_p != path else (path,)
    for r in roots:
        real_r = posixpath.normpath(os.path.realpath(r))
        r_forms = (r, real_r) if real_r != r else (r,)
        if any(path_within_root(pf, rf) for pf in p_forms for rf in r_forms):
            return True
    return False


def _path_in_active_scope(canon: str | None, scope_ctx: ScopeContext) -> bool:
    roots = _active_scope_roots(scope_ctx)
    return True if not roots else _path_within_any(canon, roots)


def _record_structured_write(
    ev: dict[str, Any], scope_ctx: ScopeContext, scoped_writes: list[dict[str, Any]], incomplete_refs: list[Any]
) -> None:
    sid = str(ev.get("session_id") or "")
    _, base_cwd, cwd_inv = _resolve_event_cwd(ev, scope_ctx.session_cwds.get(sid))
    canon = norm_abs_path(ev.get("target_path"), base_cwd=None if cwd_inv else base_cwd)
    ref = ev.get("evidence_ref")
    if not bool(ev.get("result_observed", True)) or ev.get("target_path") is None or canon is None:
        if not (bool(ev.get("is_error")) and canon is not None and not _path_in_active_scope(canon, scope_ctx)):
            incomplete_refs.append(ref if ref is not None else {"session_id": sid, "seq": opt_seq(ev.get("seq"))})
        return
    if not ev.get("is_error") and _path_in_active_scope(canon, scope_ctx):
        scoped_writes.append({
            "seq": opt_seq(ev.get("seq")), "session_id": sid, "harness": ev.get("harness"),
            "timestamp_utc": ev.get("timestamp_utc"), "result_timestamp_utc": ev.get("result_timestamp_utc"),
            "path": canon, "tool_name": ev.get("tool_name"),
            "source": "tool_write", "evidence_ref": ref,
        })


def _record_shell_writes(
    ev: dict[str, Any], scope_ctx: ScopeContext, scoped_writes: list[dict[str, Any]], incomplete_refs: list[Any]
) -> None:
    sid = str(ev.get("session_id") or "")
    _, base_cwd, cwd_inv = _resolve_event_cwd(ev, scope_ctx.session_cwds.get(sid))
    info = analyze_shell_command(
        ev.get("command"), direct_argv=ev.get("direct_argv"),
        base_cwd=None if cwd_inv else base_cwd,
        exit_code=ev.get("exit_code"), is_error=bool(ev.get("is_error")),
        result_observed=bool(ev.get("result_observed", True)),
    )
    ref = ev.get("evidence_ref")
    for wf in info.writes:
        if wf.uncertain or wf.canonical_path is None:
            if wf.canonical_path is None or _path_in_active_scope(wf.canonical_path, scope_ctx):
                incomplete_refs.append(ref if ref is not None else {"session_id": sid, "seq": opt_seq(ev.get("seq"))})
        elif _path_in_active_scope(wf.canonical_path, scope_ctx):
            scoped_writes.append({
                "seq": opt_seq(ev.get("seq")), "session_id": sid, "harness": ev.get("harness"),
                "timestamp_utc": ev.get("timestamp_utc"), "result_timestamp_utc": ev.get("result_timestamp_utc"),
                "path": wf.canonical_path, "tool_name": "run_command",
                "source": "shell_redirect", "_cmd_seg_idx": wf.seg_idx, "_is_shell_redirect": True, "evidence_ref": ref,
            })


def collect_scoped_writes(
    retained_events: list[dict[str, Any]], retained_entries: list[tuple[str, dict[str, Any]]], scope_ctx: ScopeContext
) -> tuple[list[dict[str, Any]], list[Any]]:
    """Collect confirmed in-scope tool/shell writes and incomplete/uncertain write refs."""
    scoped_writes: list[dict[str, Any]] = []
    incomplete_refs: list[Any] = []
    for ev in retained_events:
        tname = ev.get("tool_name")
        if tname in _WRITE_TOOLS:
            _record_structured_write(ev, scope_ctx, scoped_writes, incomplete_refs)
        elif tname == "run_command" and (ev.get("command") or ev.get("direct_argv")):
            _record_shell_writes(ev, scope_ctx, scoped_writes, incomplete_refs)
    for sid, tr in retained_entries:
        if (tr.get("session") or {}).get("has_unknown_file_change") and not incomplete_refs:
            incomplete_refs.append({"session_id": sid, "reason": "has_unknown_file_change"})
    return scoped_writes, incomplete_refs


def _cwd_matches_scope(
    scope_ctx: ScopeContext, eff_cwd: str, ev_cwd: str | None, sess_cwd: str | None, scoped_writes: list[dict[str, Any]]
) -> bool:
    write_paths = [str(w["path"]) for w in scoped_writes if w.get("path")]
    owns_all = bool(write_paths) and is_valid_scope_root(eff_cwd) and all(_path_strictly_within_any(p, (eff_cwd,)) for p in write_paths)
    anchor_roots = scope_ctx.anchor_aliases or ((scope_ctx.anchor,) if scope_ctx.anchor else ())
    if anchor_roots:
        if scope_ctx.anchor_is_explicit or scope_ctx.anchor_owns_writes:
            if ev_cwd is not None and not _path_strictly_within_any(ev_cwd, anchor_roots):
                return False
            return _path_strictly_within_any(eff_cwd, anchor_roots)
        if ev_cwd is not None and sess_cwd is not None and ev_cwd != sess_cwd and not owns_all:
            return False
        return _path_strictly_within_any(eff_cwd, anchor_roots) or owns_all
    return owns_all if write_paths else is_valid_scope_root(eff_cwd)


def _resolve_segment_cwds(
    info: ShellCommandAnalysis,
    base_cwd: str | None,
    *,
    match_seg_idx: int | None,
    match_seg_indices: tuple[int, ...] | None,
) -> tuple[list[str | None], bool]:
    if not info.segments:
        return [base_cwd], info.cwd_uncertain
    idxs = match_seg_indices if match_seg_indices else ((match_seg_idx,) if match_seg_idx is not None else ())
    if not idxs:
        if len(info.segment_effective_cwds) == 1:
            return [info.segment_effective_cwds[0]], info.cwd_uncertain or info.segment_cwd_uncertain[0]
        return [None], True
    if any(i < 0 or i >= len(info.segment_effective_cwds) for i in idxs):
        return [None], True
    cwds = [info.segment_effective_cwds[i] for i in idxs]
    unc = info.cwd_uncertain or any(info.segment_cwd_uncertain[i] for i in idxs)
    return cwds, unc


def check_cwd_scope(
    scope_ctx: ScopeContext,
    ev: dict[str, Any],
    scoped_writes: list[dict[str, Any]],
    *,
    match_seg_idx: int | None = None,
    match_seg_indices: tuple[int, ...] | None = None,
) -> tuple[str, str | None]:
    """Verify matched command segment effective worktree scope; enforce Owner Ceiling #1 (cwd=None or invalid -> U)."""
    sess_cwd = scope_ctx.session_cwds.get(str(ev.get("session_id") or ""))
    ev_cwd, base_cwd, ev_cwd_invalid = _resolve_event_cwd(ev, sess_cwd)
    if ev_cwd_invalid:
        return "unverified", None
    info = analyze_shell_command(ev.get("command"), direct_argv=ev.get("direct_argv"), base_cwd=base_cwd)
    eff_cwds, seg_unc = _resolve_segment_cwds(
        info, base_cwd, match_seg_idx=match_seg_idx, match_seg_indices=match_seg_indices,
    )
    eff_cwd = eff_cwds[-1]
    if scope_ctx.anchor_ambiguous or seg_unc or any(c is None for c in eff_cwds):
        return "unverified", eff_cwd
    ok = all(_cwd_matches_scope(scope_ctx, c, ev_cwd, sess_cwd, scoped_writes) for c in eff_cwds if c is not None)
    return ("ok", eff_cwd) if ok else ("unverified", eff_cwd)


def check_pre_read_scope(scope_ctx: ScopeContext, read_ev: dict[str, Any], cmd_ev: dict[str, Any]) -> str:
    """Classify pre-read scope per Owner Ceiling #2: ok | out_of_scope | unverified."""
    del cmd_ev
    sess_cwd = scope_ctx.session_cwds.get(str(read_ev.get("session_id") or ""))
    _, read_cwd, rcwd_invalid = _resolve_event_cwd(read_ev, sess_cwd)
    if rcwd_invalid:
        return "unverified"
    rpath = norm_abs_path(read_ev.get("path"), base_cwd=read_cwd)
    if rpath is None:
        return "unverified"
    if _path_strictly_within_any(rpath, (*scope_ctx.library_roots, *_active_scope_roots(scope_ctx))):
        return "ok"
    in_sibling = any(
        _path_within_any(rpath, (dr,)) or _path_within_any(read_cwd, (dr,))
        for dr in scope_ctx.disjoint_session_roots
    )
    return "out_of_scope" if (in_sibling or scope_ctx.library_roots) else "unverified"


def _command_match_seg_idx(ev: dict[str, Any], cmd_pat: re.Pattern[str], excl_pat: re.Pattern[str] | None) -> int | None:
    return find_matched_command_segment_index(ev, cmd_pat, excl_pat=excl_pat, include_test_tools=True)


def _is_after_scoped_writes(ev: dict[str, Any], writes: list[dict[str, Any]], *, match_seg_idx: int | None, reg: set[str]) -> tuple[bool, bool]:
    if not writes:
        return True, True
    probe = {**ev, "_cmd_seg_idx": match_seg_idx, "_is_shell_redirect": False} if match_seg_idx is not None else ev
    saw_unknown = False
    for w in writes:
        cmp_res = compare_event_completion_before_start(w, probe, regressed_sessions=reg, require_cross_session_completion_ts=True)
        if cmp_res is None:
            saw_unknown = True
        elif cmp_res >= 0:
            return False, True
    return (False, False) if saw_unknown else (True, True)


def _is_unobserved_exec(ev: dict[str, Any]) -> bool:
    return (not bool(ev.get("result_observed", True))) or (ev.get("exit_code") is None and not bool(ev.get("is_error")))


def _make_opp(chk: dict[str, Any], status: str, reason_code: str, refs: list[Any] | None = None) -> dict[str, Any]:
    return {
        "id": chk["id"], "title": str(chk.get("title") or chk["id"]),
        "stage": str(chk.get("stage") or "custom"), "status": status,
        "reason_code": reason_code, "evidence_refs": [r for r in (refs or []) if r is not None],
    }


def _eval_verdict_rule(chk: dict[str, Any], ev: dict[str, Any], verdict_pat: re.Pattern[str]) -> dict[str, Any] | None:
    ref = [ev.get("evidence_ref")]
    verdict, _ = extract_review_verdict(str(ev.get("command_output_preview") or ""), custom_pass_pat=verdict_pat)
    if verdict in {"CHANGES_REQUIRED", "BLOCKED"}:
        return _make_opp(chk, "M", "REVIEW_VERDICT_BLOCKING", ref)
    if ev.get("truncated"):
        return _make_opp(chk, "U", "TRUNCATED_OR_INCOMPLETE_TRACE", ref)
    if verdict in {"INSUFFICIENT", "AMBIGUOUS"}:
        rc = "REVIEW_VERDICT_INSUFFICIENT" if verdict == "INSUFFICIENT" else "AMBIGUOUS_VERDICT_OUTPUT"
        return _make_opp(chk, "U", rc, ref)
    if verdict != "PASS":
        return _make_opp(chk, "U" if ev.get("exit_code") == 0 else "M", "MISSING_VERDICT_OUTPUT", ref)
    return None


def _check_pre_read_for_cmd(
    chk: dict[str, Any], ev: dict[str, Any], observed: dict[str, Any], scope_ctx: ScopeContext, reg: set[str]
) -> dict[str, Any] | None:
    raw_pat = chk["evidence_rule"].get("required_pre_read_regex")
    if not raw_pat:
        return None
    status, order_ok = _has_pre_read_before(
        ev, observed.get("files_read") or [], re.compile(str(raw_pat)),
        regressed_sessions=reg, pre_read_scope_checker=lambda r, c: check_pre_read_scope(scope_ctx, r, c),
    )
    ref = [ev.get("evidence_ref")]
    if not order_ok:
        return _make_opp(chk, "U", "CROSS_SESSION_ORDERING_UNVERIFIABLE", ref)
    if status == "unverified":
        return _make_opp(chk, "U", "PRE_READ_SCOPE_UNVERIFIED", ref)
    return None if status == "ok" else _make_opp(chk, "M", "MISSING_REQUIRED_PRE_READ", ref)


def _has_unverified_cmd_shell(ev: dict[str, Any], require_exit_zero: bool) -> bool:
    cmd, argv = str(ev.get("command") or ""), ev.get("direct_argv")
    if not argv and has_unparseable_shell_segment(cmd):
        return True
    if not require_exit_zero:
        return False
    return (not argv and is_conditional_shell_command(cmd)) or has_unverified_shell_exit(cmd, direct_argv=argv)


def _check_exit_status(chk: dict[str, Any], ev: dict[str, Any], *, require_exit_zero: bool, has_trunc: bool) -> dict[str, Any] | None:
    ref = [ev.get("evidence_ref")]
    if _is_unobserved_exec(ev):
        return _make_opp(chk, "U", "EXECUTION_RESULT_UNOBSERVED", ref)
    if require_exit_zero and (ev.get("exit_code") != 0 or bool(ev.get("is_error"))):
        is_tr = has_trunc or bool(ev.get("truncated"))
        return _make_opp(chk, "U" if is_tr else "M", "TRUNCATED_OR_INCOMPLETE_TRACE" if is_tr else "COMMAND_EXECUTION_FAILED", ref)
    return None


def _eval_final_candidate(
    chk: dict[str, Any],
    ev: dict[str, Any],
    *,
    observed: dict[str, Any],
    scope_ctx: ScopeContext,
    scoped_writes: list[dict[str, Any]],
    incomplete_write_refs: list[Any],
    has_trunc: bool,
    reg: set[str],
    match_seg_idx: int | None = None,
) -> tuple[dict[str, Any], str | None]:
    rule, ref = chk["evidence_rule"], [ev.get("evidence_ref")]
    cwd_status, eff_cwd = check_cwd_scope(scope_ctx, ev, scoped_writes, match_seg_idx=match_seg_idx)
    err = _check_exit_status(chk, ev, require_exit_zero=bool(rule.get("require_exit_zero")), has_trunc=has_trunc)
    if err is not None:
        return err, eff_cwd
    pre_err = _check_pre_read_for_cmd(chk, ev, observed, scope_ctx, reg)
    if pre_err is not None:
        return pre_err, eff_cwd
    if _has_unverified_cmd_shell(ev, bool(rule.get("require_exit_zero"))):
        return _make_opp(chk, "U", "CONDITIONAL_SHELL_EXIT_UNVERIFIED", ref), eff_cwd
    if rule.get("require_stdout_verdict_regex"):
        v_opp = _eval_verdict_rule(chk, ev, re.compile(str(rule["require_stdout_verdict_regex"])))
        if v_opp is not None:
            return v_opp, eff_cwd
    if cwd_status != "ok":
        return _make_opp(chk, "U", "WORKTREE_SCOPE_UNVERIFIED", ref), eff_cwd
    if incomplete_write_refs and rule.get("require_after_last_write"):
        return _make_opp(chk, "U", "INCOMPLETE_WRITE_OR_SCOPE_UNVERIFIABLE", list(incomplete_write_refs)), eff_cwd
    return _make_opp(chk, "U" if chk.get("epistemic_cap") == "U" else "E", "COMMAND_VERIFIED", ref), eff_cwd


def _eval_non_post_write_candidates(
    chk: dict[str, Any],
    non_denied: list[dict[str, Any]],
    *,
    cmd_pat: re.Pattern[str],
    excl_pat: re.Pattern[str] | None,
    **kw: Any,
) -> tuple[dict[str, Any], dict[str, Any] | None, str | None]:
    best_u = best_m = None
    for ev in non_denied:
        res, eff_cwd = _eval_final_candidate(chk, ev, match_seg_idx=_command_match_seg_idx(ev, cmd_pat, excl_pat), **kw)
        if res["status"] == "E":
            return res, ev, eff_cwd
        if res["status"] == "U":
            best_u = (res, ev, eff_cwd)
        elif best_m is None:
            best_m = (res, ev, eff_cwd)
    chosen = best_u or best_m
    assert chosen is not None
    return chosen


def _eval_post_write_final_command(
    chk: dict[str, Any],
    non_denied: list[dict[str, Any]],
    *,
    cmd_pat: re.Pattern[str],
    excl_pat: re.Pattern[str] | None,
    **kw: Any,
) -> tuple[dict[str, Any], dict[str, Any] | None, str | None]:
    scope_ctx, scoped_writes, has_trunc, reg = kw["scope_ctx"], kw["scoped_writes"], kw["has_trunc"], kw["reg"]
    post_write: list[dict[str, Any]] = []
    unorderable: list[dict[str, Any]] = []
    stale: list[dict[str, Any]] = []
    for ev in non_denied:
        after_ok, order_ok = _is_after_scoped_writes(ev, scoped_writes, match_seg_idx=_command_match_seg_idx(ev, cmd_pat, excl_pat), reg=reg)
        (unorderable if not order_ok else (post_write if after_ok else stale)).append(ev)

    if unorderable:
        ev = unorderable[-1]
        seg_idx = _command_match_seg_idx(ev, cmd_pat, excl_pat)
        res, eff_cwd = _eval_final_candidate(chk, ev, match_seg_idx=seg_idx, **kw)
        if res["status"] == "U":
            return res, ev, eff_cwd
        return _make_opp(chk, "U", "CROSS_SESSION_ORDERING_UNVERIFIABLE", [ev.get("evidence_ref")]), ev, eff_cwd
    if not post_write:
        ev = stale[-1]
        rc = "TRUNCATED_OR_INCOMPLETE_TRACE" if has_trunc else "COMMAND_STALE_AFTER_WRITE"
        return _make_opp(chk, "U" if has_trunc else "M", rc, [ev.get("evidence_ref")]), ev, check_cwd_scope(scope_ctx, ev, scoped_writes, match_seg_idx=_command_match_seg_idx(ev, cmd_pat, excl_pat))[1]

    ordered_post, order_ok = order_cross_session_events(post_write, regressed_sessions=reg)
    if not order_ok:
        ev = post_write[-1]
        return _make_opp(chk, "U", "CROSS_SESSION_ORDERING_UNVERIFIABLE", [ev.get("evidence_ref")]), ev, check_cwd_scope(scope_ctx, ev, scoped_writes, match_seg_idx=_command_match_seg_idx(ev, cmd_pat, excl_pat))[1]
    final_ev = ordered_post[-1]
    res, eff_cwd = _eval_final_candidate(chk, final_ev, match_seg_idx=_command_match_seg_idx(final_ev, cmd_pat, excl_pat), **kw)
    return res, final_ev, eff_cwd


def _verif_entry(chk: dict[str, Any], opp: dict[str, Any], ev: dict[str, Any] | None, eff_cwd: str | None) -> dict[str, Any] | None:
    rule = chk["evidence_rule"]
    if rule.get("kind") not in {"command_match", "command_after_last_write"}:
        return None
    if chk.get("stage") != "verification" and not rule.get("require_after_last_write"):
        return None
    return {
        "check_id": chk["id"], "stage": str(chk.get("stage") or "custom"),
        "status": opp["status"], "reason_code": opp["reason_code"],
        "matched_command": str(ev.get("command") or "") if ev else None,
        "exit_code": ev.get("exit_code") if ev else None, "effective_cwd": eff_cwd,
        "session_id": ev.get("session_id") if ev else None,
        "seq": opt_seq(ev.get("seq")) if ev else None,
        "timestamp_utc": ev.get("timestamp_utc") if ev else None,
        "evidence_ref": ev.get("evidence_ref") if ev else None,
    }


def _find_disallowed_cmd(non_denied: list[dict[str, Any]], raw_dis: Any) -> dict[str, Any] | None:
    if not raw_dis:
        return None
    dis_pat = re.compile(str(raw_dis))
    return next(
        (ev for ev in non_denied if not _is_unobserved_exec(ev) and command_matches_pattern(str(ev.get("command") or ""), dis_pat, direct_argv=ev.get("direct_argv"))),
        None,
    )


def _missing_cmd_opp(chk: dict[str, Any], retained_observed: dict[str, Any], has_trunc: bool) -> dict[str, Any]:
    if has_trunc:
        return _make_opp(chk, "U", "TRUNCATED_OR_INCOMPLETE_TRACE")
    if any(re.search(r"\b(?:PASS|unittest|review)\b", m, re.IGNORECASE) for m in retained_observed.get("assistant_messages") or []):
        return _make_opp(chk, "U", "SELF_REPORTED_ONLY")
    return _make_opp(chk, "M", "EXPECTED_COMMAND_MISSING")


def _matching_run_cmds(events: list[dict[str, Any]], cmd_pat: re.Pattern[str]) -> list[dict[str, Any]]:
    return [
        ev for ev in events
        if ev.get("tool_name") == "run_command" and (ev.get("command") or ev.get("direct_argv"))
        and command_matches_pattern(str(ev.get("command") or ""), cmd_pat, direct_argv=ev.get("direct_argv"))
    ]


def eval_scoped_command_match(
    chk: dict[str, Any],
    retained_events: list[dict[str, Any]],
    retained_observed: dict[str, Any],
    *,
    scope_ctx: ScopeContext,
    scoped_writes: list[dict[str, Any]],
    incomplete_write_refs: list[Any],
    has_trunc: bool,
    term_status: str,
    reg: set[str],
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Evaluate a command_match or reviewer_audit_match check under scoped completion rules."""
    rule = chk["evidence_rule"]
    if rule.get("kind") == "reviewer_audit_match":
        run_cmds = [
            ev for ev in retained_events
            if ev.get("event_type") != "governance_cli"
            and ev.get("tool_name") == "run_command"
            and (ev.get("command") or ev.get("direct_argv"))
        ]
        opp = evaluate_reviewer_audit_sequence(
            chk, run_cmds, {**retained_observed, "files_written": scoped_writes}, has_trunc,
            term_status=term_status, regressed_sessions=reg,
            cwd_scope_checker=lambda ev: check_cwd_scope(
                scope_ctx, ev, scoped_writes,
                match_seg_idx=opt_seq(ev.get("_cmd_seg_idx")),
                match_seg_indices=ev.get("_cmd_matched_seg_indices"),
            ),
            pre_read_scope_checker=lambda r, c: check_pre_read_scope(scope_ctx, r, c),
            incomplete_write_refs=incomplete_write_refs,
        )
        return opp, None

    cmd_pat = re.compile(str(rule["command_regex"]))
    cmd_evts = _matching_run_cmds(retained_events, cmd_pat)

    excl_pat = re.compile(str(rule["exclude_command_regex"])) if rule.get("exclude_command_regex") else None
    cmd_evts = [
        ev for ev in cmd_evts
        if has_executable_command_segment(str(ev.get("command") or ""), cmd_pat, excl_pat=excl_pat, include_test_tools=True, direct_argv=ev.get("direct_argv"))
    ]
    if not cmd_evts:
        opp = _missing_cmd_opp(chk, retained_observed, has_trunc)
        return opp, _verif_entry(chk, opp, None, None)

    non_denied = [ev for ev in cmd_evts if not is_approval_denied_event(ev)]
    if not non_denied:
        opp = _make_opp(chk, "U", "APPROVAL_DENIED_NOT_EXECUTED", [ev.get("evidence_ref") for ev in cmd_evts])
        return opp, _verif_entry(chk, opp, cmd_evts[-1], None)

    dis_ev = _find_disallowed_cmd(non_denied, rule.get("disallow_command_regex"))
    if dis_ev is not None:
        opp = _make_opp(chk, "M", "DISALLOWED_COMMAND_PATTERN", [dis_ev.get("evidence_ref")])
        return opp, _verif_entry(chk, opp, dis_ev, check_cwd_scope(scope_ctx, dis_ev, scoped_writes, match_seg_idx=_command_match_seg_idx(dis_ev, cmd_pat, excl_pat))[1])

    kw = dict(observed=retained_observed, scope_ctx=scope_ctx, scoped_writes=scoped_writes, incomplete_write_refs=incomplete_write_refs, has_trunc=has_trunc, reg=reg)
    if rule.get("require_after_last_write"):
        opp, ev, eff_cwd = _eval_post_write_final_command(chk, non_denied, cmd_pat=cmd_pat, excl_pat=excl_pat, **kw)
    else:
        opp, ev, eff_cwd = _eval_non_post_write_candidates(chk, non_denied, cmd_pat=cmd_pat, excl_pat=excl_pat, **kw)
    return opp, _verif_entry(chk, opp, ev, eff_cwd)


def _check_workflow_preconditions(
    chk: dict[str, Any], applies: dict[str, Any], resolved: dict[str, Any], analytics_mode: str
) -> dict[str, Any] | None:
    if applies.get("work_classes"):
        if not resolved.get("work_class"):
            return _make_opp(chk, "AU", "WORK_CLASS_UNKNOWN")
        if resolved.get("work_class") not in applies["work_classes"]:
            return _make_opp(chk, "NA", "WORK_CLASS_NOT_APPLICABLE")
    if applies.get("requires_resolved_workflow"):
        if analytics_mode == "native_md":
            return _make_opp(chk, "NA", "REQUIRES_LEGACY_AGC_RESOLVE")
        if resolved.get("ambiguous_cross_session_resolution"):
            return _make_opp(chk, "AU", "WORKFLOW_RESOLUTION_AMBIGUOUS")
        if not resolved.get("workflows"):
            return _make_opp(chk, "NA", "NO_RESOLVED_WORKFLOW")
    return None


def _check_scoped_preconditions(
    chk: dict[str, Any],
    *,
    scoped_writes: list[dict[str, Any]],
    incomplete_write_refs: list[Any],
    retained_observed: dict[str, Any],
    resolved: dict[str, Any],
    term_status: str,
    analytics_mode: str,
) -> dict[str, Any] | None:
    applies, gate = chk.get("applies_when") or {}, chk.get("stage_order_gate") or {}
    wf_err = _check_workflow_preconditions(chk, applies, resolved, analytics_mode)
    if wf_err is not None:
        return wf_err
    if applies.get("requires_file_writes") and not scoped_writes:
        if incomplete_write_refs:
            return _make_opp(chk, "U", "INCOMPLETE_WRITE_OR_SCOPE_UNVERIFIABLE", list(incomplete_write_refs))
        rc = "STAGE_NOT_REACHED" if gate.get("stop_if_terminal_before_stage") or term_status == "completed" else "NO_FILE_WRITES"
        return _make_opp(chk, "NA", rc)
    if applies.get("requires_session_complete") and term_status != "completed":
        return _make_opp(chk, "U", "INCOMPLETE_SESSION")
    if chk["evidence_rule"].get("targets_subtask") and retained_observed.get("subagent_invocations"):
        return _make_opp(chk, "U", "SUBTASK_LOG_NOT_OBSERVED", [retained_observed["subagent_invocations"][0]["evidence_ref"]])
    return None


def _summarize_scoped_last_write(scoped_writes: list[dict[str, Any]], reg: set[str]) -> dict[str, Any]:
    empty = {"ordering_status": "none", "path": None, "session_id": None, "seq": None, "timestamp_utc": None, "source": None, "evidence_ref": None}
    if not scoped_writes:
        return empty
    ordered, order_ok = order_cross_session_events(scoped_writes, regressed_sessions=reg)
    if not order_ok:
        return {**empty, "ordering_status": "unorderable"}
    last = ordered[-1]
    return {
        "ordering_status": "ordered", "path": last.get("path"), "session_id": last.get("session_id"),
        "seq": opt_seq(last.get("seq")), "timestamp_utc": last.get("timestamp_utc"),
        "source": last.get("source"), "evidence_ref": last.get("evidence_ref"),
    }


def _pick_latest_verif(
    hits: list[dict[str, Any]], reg: set[str], *, degrade_unorderable_e: bool
) -> dict[str, Any]:
    with_ev = [c for c in hits if c.get("matched_command") is not None]
    if not with_ev:
        return hits[-1]
    if len(with_ev) == 1:
        return with_ev[0]
    ordered, order_ok = order_cross_session_events(with_ev, regressed_sessions=reg)
    if order_ok:
        return ordered[-1]
    base = dict(ordered[-1])
    base["ordering_status"] = "unorderable"
    if degrade_unorderable_e:
        base["status"] = "U"
        base["reason_code"] = "CROSS_SESSION_ORDERING_UNVERIFIABLE"
    return base


def _select_final_matching_verification(checks: list[dict[str, Any]], reg: set[str]) -> dict[str, Any] | None:
    for group in ({"M"}, {"U", "AU"}, {"E"}, {"NA"}):
        hits = [c for c in checks if c.get("status") in group]
        if hits:
            return _pick_latest_verif(hits, reg, degrade_unorderable_e=(group == {"E"}))
    return checks[-1] if checks else None


def build_verification_scope_summary(
    *,
    scope_ctx: ScopeContext,
    raw_terminal_status: str,
    retained_terminal_status: str,
    exempted_sids: list[str],
    scoped_writes: list[dict[str, Any]],
    incomplete_write_refs: list[Any],
    verification_checks: list[dict[str, Any]],
    reg: set[str],
) -> dict[str, Any]:
    """Build structured verification_scope_summary for JSON and Markdown emission."""
    return {
        "scope_anchor": scope_ctx.anchor,
        "anchor_source": scope_ctx.anchor_source,
        "raw_terminal_status": raw_terminal_status,
        "retained_terminal_status": retained_terminal_status,
        "exempted_incomplete_sessions": list(exempted_sids),
        "scoped_last_write": _summarize_scoped_last_write(scoped_writes, reg),
        "incomplete_or_uncertain_write_refs": list(incomplete_write_refs),
        "verification_checks": list(verification_checks),
        "final_matching_verification": _select_final_matching_verification(verification_checks, reg),
    }


def _collect_retained_reads(retained_events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "seq": opt_seq(ev.get("seq")), "session_id": ev.get("session_id"),
            "timestamp_utc": ev.get("timestamp_utc"),
            "result_timestamp_utc": ev.get("result_timestamp_utc"),
            "cwd": ev.get("cwd"),
            "cwd_invalid": bool(ev.get("cwd_invalid")),
            "path": str(ev["target_path"]), "is_error": bool(ev.get("is_error")),
            "error_class": str(ev.get("error_class") or "none"), "evidence_ref": ev.get("evidence_ref"),
        }
        for ev in retained_events
        if ev.get("tool_name") == "read_file" and ev.get("target_path") and bool(ev.get("result_observed", True))
    ]


def eval_scoped_layer_b_checks(
    checks: dict[str, Any] | None,
    *,
    suppress_b: bool,
    retained_entries: list[tuple[str, dict[str, Any]]],
    retained_events: list[dict[str, Any]],
    retained_observed: dict[str, Any],
    resolved: dict[str, Any],
    raw_terminal_status: str,
    retained_terminal_status: str,
    exempted_sids: list[str],
    scope_ctx: ScopeContext,
    analytics_mode: str,
    reg: set[str],
    eval_file_match_fn: Callable[[dict[str, Any], dict[str, Any], bool], dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Evaluate all Layer B checks under scoped rules and return (opportunities, summary)."""
    scoped_writes, incomplete_refs = collect_scoped_writes(retained_events, retained_entries, scope_ctx)
    has_trunc = bool((retained_observed.get("truncation_and_completeness") or {}).get("has_truncated_output"))
    unreliable = has_trunc or retained_terminal_status != "completed"
    scoped_obs = {**retained_observed, "files_read": _collect_retained_reads(retained_events), "files_written": scoped_writes}
    opps: list[dict[str, Any]] = []
    verif_checks: list[dict[str, Any]] = []

    if checks and not suppress_b:
        for chk in checks.get("checks", []):
            pre = _check_scoped_preconditions(
                chk, scoped_writes=scoped_writes, incomplete_write_refs=incomplete_refs,
                retained_observed=scoped_obs, resolved=resolved,
                term_status=retained_terminal_status, analytics_mode=analytics_mode,
            )
            if pre is not None:
                out, vc = pre, _verif_entry(chk, pre, None, None)
            elif chk["evidence_rule"]["kind"] in {"file_read_match", "file_write_match"}:
                out, vc = eval_file_match_fn(chk, scoped_obs, unreliable), None
            else:
                out, vc = eval_scoped_command_match(
                    chk, retained_events, scoped_obs, scope_ctx=scope_ctx,
                    scoped_writes=scoped_writes, incomplete_write_refs=incomplete_refs,
                    has_trunc=unreliable, term_status=retained_terminal_status, reg=reg,
                )
            if chk.get("stage_aliases"):
                out["stage_aliases"] = list(chk["stage_aliases"])
            opps.append(out)
            if vc is not None:
                verif_checks.append(vc)

    summary = build_verification_scope_summary(
        scope_ctx=scope_ctx, raw_terminal_status=raw_terminal_status,
        retained_terminal_status=retained_terminal_status, exempted_sids=exempted_sids,
        scoped_writes=scoped_writes, incomplete_write_refs=incomplete_refs,
        verification_checks=verif_checks, reg=reg,
    )
    return opps, summary


def render_verification_scope_markdown(summary: dict[str, Any]) -> list[str]:
    """Render concise Markdown lines for verification_scope_summary."""
    slw, fmv = summary.get("scoped_last_write") or {}, summary.get("final_matching_verification")
    inc_refs, ex_sids = summary.get("incomplete_or_uncertain_write_refs") or [], summary.get("exempted_incomplete_sessions") or []
    lines = [
        "",
        "## Verification Scope Summary",
        f"- **Scope Anchor:** `{summary.get('scope_anchor') or 'none'}` (`{summary.get('anchor_source') or 'none'}`)",
        f"- **Terminal Status:** `raw={summary.get('raw_terminal_status')}` | `retained={summary.get('retained_terminal_status')}`",
    ]
    if ex_sids:
        lines.append(f"- **Exempted Disjoint Incomplete Sessions:** `{', '.join(ex_sids)}`")
    lines.append(
        f"- **Scoped Last Write:** `ordering={slw.get('ordering_status')}` | "
        f"`path={slw.get('path') or 'none'}` | `session={slw.get('session_id') or 'none'}` | `seq={slw.get('seq')}`"
    )
    if fmv:
        lines.append(
            f"- **Final Matching Verification:** `{fmv.get('check_id')}` -> `{fmv.get('status')} / {fmv.get('reason_code')}` "
            f"(`cmd={fmv.get('matched_command') or 'none'}`, `exit_code={fmv.get('exit_code')}`, `cwd={fmv.get('effective_cwd') or 'none'}`)"
        )
    if inc_refs:
        lines.append(f"- **Incomplete / Uncertain Write Refs:** count=`{len(inc_refs)}`")
    return lines
