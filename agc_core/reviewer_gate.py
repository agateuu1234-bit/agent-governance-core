"""Threat-model-scoped passive reviewer command gate (P2B-P03-STD / P0-3).
Owner-Approved Passive Threat Model (2026-12-24): In Scope: honest non-obfuscated agent
commands (direct allowlist omp/agy/codex, preflight, wrapper separation, fail-closed U for
compound/redirection/expansion/launcher/malformed commands, independent disallow_command_regex).
Out of Scope: adversarial shell obfuscation (ANSI-C/octal/hex/unicode/backslash splicing,
dynamic command-head/variable/glob/brace/Zsh-EQUALS/IFS/alias/indirect-eval/nested multi-shell)."""
from __future__ import annotations
from dataclasses import dataclass; from pathlib import Path; import re, shlex; from typing import Any, Callable
CATEGORY_DIRECT, CATEGORY_WRAPPER, CATEGORY_PREFLIGHT, CATEGORY_MALFORMED, CATEGORY_NON_REVIEWER = "direct", "wrapper", "preflight", "malformed", "non_reviewer"
_ENV_RE, _PY_RE, _SCRIPT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*$", re.DOTALL), re.compile(r"^python(?:3(?:\.\d+)?)?$"), re.compile(r"(?:^|[/_-])(?:review|reviewer|audit|auditor)(?:[._-]|$)", re.IGNORECASE)
_R_TGT = r"""(?:&\d+|&-|\s*(?:"(?:\\.|[^"\\])*"|'[^']*'|[^\s><|&;()])+)"""
_OP_REDIR_RE, _FD_REDIR_RE = re.compile(r"(?:&>>?|>>|>\|?|<>|<<?)" + _R_TGT), re.compile(r"(?:\{[A-Za-z_][A-Za-z0-9_]*\}|\d+)(?:>>|>\|?|<>|<<?)" + _R_TGT)
_SCRIPT_EXTS, _PRE_FLAGS = frozenset(".sh .bash .zsh .py .mjs .js .ts .rb .pl".split()), frozenset("--help -h --version -v".split())
_SHELLS, _DIRECT_SHELLS, _SHELL_KW = frozenset("sh bash zsh dash ksh".split()), frozenset("sh bash zsh".split()), frozenset("if then elif else fi do done while until for case esac !".split())
_POS_PROFS, _NEG_PROFS = frozenset("review reviewer audit auditor".split()), frozenset("non no coder builder writer".split())
_NONEXEC, _GIT_RO, _GIT_EXEC = frozenset("echo printf cat head tail grep wc cut uniq tr true false : which type".split()), frozenset("log status rev-parse".split()), frozenset("-c --config --exec-path --pager --ext-diff".split())
_PY_NOARG, _SH_NOARG = frozenset("-B -E -I -O -OO -P -S -s -u -v -q -b -bb -d -i -x".split()), frozenset("-e -u -x -v -f -n -l --login --noprofile --norc --posix".split())
_DENIED_TOKS = ("rejected by user", "approval denied", "user denied", "user rejected", "declined by user", "command rejected", "not approved by user")
_LAUNCHERS = {k: (frozenset(a.split()), frozenset(n.split())) for k, a, n in (
    ("env", "-u --unset -C --chdir -S --split-string", "-i -0 -v --ignore-environment --null --debug"), ("timeout", "-k --kill-after -s --signal", "-f -v -p --foreground --preserve-status --verbose"), ("time", "-o --output -f --format", "-p -l -v -a --portability --verbose --append"),
    ("sudo", "-u -g -C -h -p -r -t -U", "-A -b -E -H -i -k -K -l -n -P -S -s -v"), ("nice", "-n --adjustment", ""), ("ionice", "-c -n -p -P -u", "-t"), ("stdbuf", "-i --input -o --output -e --error", ""), ("nohup", "", ""), ("command", "", "-p"), ("exec", "-a", "-c -l"), ("builtin", "", ""),
)}
_INLINE_HAZARDS, _RANK = frozenset("><$`(){}!"), {CATEGORY_NON_REVIEWER: 0, CATEGORY_PREFLIGHT: 1, CATEGORY_WRAPPER: 2, CATEGORY_MALFORMED: 3, CATEGORY_DIRECT: 4}
_UNEXEC_MAP = {CATEGORY_MALFORMED: "malformed_unverified", CATEGORY_WRAPPER: "wrapper_unverified", CATEGORY_PREFLIGHT: "preflight_filtered", CATEGORY_NON_REVIEWER: "non_reviewer"}
@dataclass(frozen=True)
class ReviewerAssessment:
    category: str; reviewer_tool: str | None; shell_unverified: bool; attempt: bool; approval_denied: bool; executed: bool
    canonical_verdict: str | None; canonical_verdict_source: str; canonical_verdict_verified: bool
    verdict: str | None; verdict_source: str; verdict_verified: bool
def _prog(raw: str) -> str: return "." if raw == "." else Path(raw).name.lower()
def _strip_env(toks: list[str]) -> list[str]: return toks[next((i for i, t in enumerate(toks) if not _ENV_RE.match(t)), len(toks)):]
def _before_dd(args: list[str]) -> list[str]: return args[:args.index("--")] if "--" in args else args
def _has_flag(args: list[str], names: frozenset[str], *, eq: bool = False) -> bool:
    return any(t in names or (eq and any(t.startswith(f + "=") for f in names)) for t in _before_dd(args))
def _step_quote(ch: str, sq: bool, dq: bool, esc: bool) -> tuple[bool, bool, bool, bool]:
    if esc or sq: return ((sq, dq, False, True) if esc else (ch != "'", False, False, True))
    if dq: return False, (ch != '"'), (ch == "\\"), True
    return ((ch == "'"), (ch == '"'), (ch == "\\"), True) if ch in "\\'\"" else (False, False, False, False)
def _is_profile(name: str, allowed: frozenset[str] | None, extra: frozenset[str] | None) -> bool:
    if not (low := name.strip().lower()): return False
    if allowed is not None or (extra and low in extra): return (low in allowed) if allowed is not None else True
    toks = {t for t in re.split(r"[^a-z0-9]+", low) if t}; return bool(toks & _POS_PROFS) and not bool(toks & _NEG_PROFS)
def _opt_vals(args: list[str], names: frozenset[str]) -> tuple[list[str], bool]:
    vals, head, i = [], _before_dd(args), 0
    while i < len(head):
        if (tok := head[i]) in names:
            if i + 1 >= len(head): return vals, True
            vals.append(head[i + 1]); i += 2; continue
        if (eq := next((tok.split("=", 1)[1] for f in names if tok.startswith(f + "=")), None)) is not None: vals.append(eq)
        i += 1
    return vals, False
def _is_script(tok: str) -> bool: return bool((n := Path(tok).name) and _SCRIPT_RE.search(n) and (Path(n).suffix.lower() in _SCRIPT_EXTS or "/" in tok))
def _ok_iflag(t: str, flags: frozenset[str]) -> bool: return t in flags or (len(t) >= 3 and t[0] == "-" and t[1] != "-" and all(f"-{c}" in flags for c in t[1:]))
def _is_wrapper(tokens: list[str]) -> bool:
    if not tokens: return False
    if "/" in tokens[0] and _is_script(tokens[0]): return True
    p = _prog(tokens[0]); i = 1
    if (flags := _PY_NOARG if _PY_RE.match(p) else (_SH_NOARG if p in _SHELLS else (frozenset() if p in {"node", "ruby", "perl"} else None))) is None: return False
    while i < len(tokens) and tokens[i] not in {"--", "-"} and tokens[i].startswith(("-", "+")):
        if not _ok_iflag(tokens[i], flags): return False
        i += 1
    i += int(i < len(tokens) and tokens[i] == "--"); return i < len(tokens) and tokens[i] != "-" and _is_script(tokens[i])
def _classify_codex(args: list[str], allowed: frozenset[str] | None, extra: frozenset[str] | None) -> tuple[str, str | None]:
    if not args: return CATEGORY_NON_REVIEWER, None
    if _has_flag(args, _PRE_FLAGS): return CATEGORY_PREFLIGHT, "codex"
    if args[0] == "review": return CATEGORY_DIRECT, "codex"
    if args[0] != "exec": return CATEGORY_NON_REVIEWER, None
    profs, p_err = _opt_vals(args[1:], frozenset({"--profile", "-p"})); sbs, s_err = _opt_vals(args[1:], frozenset({"--sandbox", "-s"}))
    ok_p = not p_err and bool(profs) and len({v.lower() for v in profs}) == 1 and _is_profile(profs[0], allowed, extra)
    ok_s = not s_err and len({v.lower() for v in sbs}) <= 1 and all(v.lower() == "read-only" for v in sbs)
    return (CATEGORY_DIRECT, "codex") if (ok_p and ok_s) else (CATEGORY_NON_REVIEWER, None)
def _classify_agy(args: list[str], allowed: frozenset[str] | None, extra: frozenset[str] | None) -> tuple[str, str | None]:
    if _has_flag(args, _PRE_FLAGS) or (args and args[0].lower() in {"usage", "agents", "models", "config"}): return CATEGORY_PREFLIGHT, "agy"
    agents, a_err = _opt_vals(args, frozenset({"--agent"})); ok = not a_err and bool(agents) and len({v.lower() for v in agents}) == 1 and _has_flag(args, frozenset({"-p", "--prompt"}), eq=True)
    return (CATEGORY_DIRECT, "agy") if (ok and _is_profile(agents[0], allowed, extra)) else (CATEGORY_NON_REVIEWER, None)
def _classify_clean(tokens: list[str], allowed: frozenset[str] | None, extra: frozenset[str] | None) -> tuple[str, str | None]:
    if not tokens: return CATEGORY_NON_REVIEWER, None
    p, args = _prog(tokens[0]), tokens[1:]
    if p == "omp":
        if _has_flag(args, _PRE_FLAGS) or (args and args[0].lower() in {"usage", "models", "config"}): return CATEGORY_PREFLIGHT, "omp"
        return (CATEGORY_DIRECT, "omp") if _has_flag(args, frozenset({"--print", "-p"})) else (CATEGORY_NON_REVIEWER, None)
    if p in {"agy", "codex"}: return (_classify_agy if p == "agy" else _classify_codex)(args, allowed, extra)
    return (CATEGORY_WRAPPER, "wrapper") if _is_wrapper(tokens) else (CATEGORY_NON_REVIEWER, None)
def _comment_or_delim(cmd: str, i: int) -> tuple[str | None, int]:
    if cmd[i] == "#" and (i == 0 or cmd[i - 1].isspace() or cmd[i - 1] in ";\n\r|&"): return "#", (len(cmd) if (nl := cmd.find("\n", i)) == -1 else nl)
    for op in ("&&", "||", "|", ";", "&", "\n", "\r"):
        if cmd.startswith(op, i) and not (op == "&" and ((i > 0 and cmd[i - 1] == ">") or cmd[i + 1:i + 2] == ">")): return op, i + len(op)
    return None, i
def _split_shell(cmd: str) -> tuple[list[tuple[str, str]], bool, bool]:
    parts, buf, sq, dq, esc, haz, i = [], [], False, False, False, False, 0
    while i < len(cmd):
        ch = cmd[i]; haz = haz or (dq and not esc and ch in "$`"); sq, dq, esc, q = _step_quote(ch, sq, dq, esc)
        if q: buf.append(ch); i += 1; continue
        tok, nxt = _comment_or_delim(cmd, i)
        if tok == "#": i = nxt; continue
        if tok is not None:
            if (seg := "".join(buf).strip()): parts.append((seg, tok))
            haz, buf, i = (haz or tok not in {"\n", "\r"}), [], nxt; continue
        haz = haz or (ch in _INLINE_HAZARDS); buf.append(ch); i += 1
    if (tail := "".join(buf).strip()): parts.append((tail, ""))
    return parts, (sq or dq or esc), (haz or len(parts) > 1)
def _consume_lopt(tok: str, arg_opts: frozenset[str], noarg_opts: frozenset[str]) -> int | None:
    if tok in arg_opts or tok in noarg_opts: return 2 if tok in arg_opts else 1
    if tok.startswith("--"): return 1 if any(tok.startswith(f + "=") for f in arg_opts if f.startswith("--")) else None
    if len(tok) >= 3 and tok[0] == "-" and tok[1] != "-":
        for idx, c in enumerate(tok[1:]):
            if f"-{c}" in arg_opts: return 2 if idx == len(tok) - 2 else 1
            if f"-{c}" not in noarg_opts: return None
        return 1
    return None
def _unwrap_launcher(tokens: list[str]) -> tuple[list[str] | None, bool]:
    if (p := _prog(tokens[0])) not in _LAUNCHERS: return None, False
    arg_opts, noarg_opts, i = _LAUNCHERS[p][0], _LAUNCHERS[p][1], 1
    while i < len(tokens):
        if p == "command" and (tok := tokens[i]) in {"-v", "-V"}: return None, False
        if (tok := tokens[i]) == "--": i += 1; break
        if tok.startswith("-") and tok != "-":
            if (step := _consume_lopt(tok, arg_opts, noarg_opts)) is None or i + step > len(tokens): return tokens[i:], True
            i += step
        elif p == "env" and _ENV_RE.match(tok): i += 1
        else: break
    return (tokens[i + int(p == "timeout" and i < len(tokens)):] or None), False
def _env_s_payload(tok: str, tokens: list[str], i: int) -> str | None:
    if tok in {"-S", "--split-string"}: val, nxt = (tokens[i + 1], i + 2) if i + 1 < len(tokens) else (None, i)
    elif tok.startswith("--split-string="): val, nxt = tok.split("=", 1)[1], i + 1
    elif tok.startswith("-") and not tok.startswith("--") and "S" in tok[1:]:
        val, nxt = (tail, i + 1) if (tail := tok.split("S", 1)[1]) else ((tokens[i + 1], i + 2) if i + 1 < len(tokens) else (None, i))
    else: return None
    return ("env " + val + (" " + shlex.join(tokens[nxt:]) if nxt < len(tokens) else "")) if val is not None else None
def _env_split_str(tokens: list[str]) -> str | None:
    if not tokens or _prog(tokens[0]) != "env": return None
    arg_opts, noarg_opts, i = _LAUNCHERS["env"][0], _LAUNCHERS["env"][1], 1
    while i < len(tokens) and (tok := tokens[i]) != "--":
        if (pay := _env_s_payload(tok, tokens, i)) is not None: return pay
        if tok.startswith("-") and tok != "-":
            if (step := _consume_lopt(tok, arg_opts, noarg_opts)) is None: return None
            i += step
        elif _ENV_RE.match(tok): i += 1
        else: break
    return None
def _shell_c(tokens: list[str]) -> str | None:
    if not tokens or _prog(tokens[0]) not in _SHELLS: return None
    head, i = _before_dd(tokens[1:]), 0
    while i < len(head):
        if (t := head[i]) in {"-o", "+o", "-O", "+O"}: i += 2
        elif t.startswith("-") and len(t) >= 2 and "c" in t[1:] and t[1:].isalpha(): return head[i + 1] if i + 1 < len(head) else None
        elif t.startswith("-"): i += 1
        else: break
    return None
def _malformed_tokens(raw: str) -> list[str]:
    toks, buf, sq, dq, esc = [], [], False, False, False
    for ch in raw:
        sq, dq, esc, q = _step_quote(ch, sq, dq, esc)
        if not q and ch.isspace():
            if buf: toks.append("".join(buf)); buf = []
        else: buf.append(ch)
    return toks + (["".join(buf)] if buf else [])
def _malformed_launcher(parts: list[str], depth: int) -> tuple[str, str | None, bool]:
    if (env_s := _env_split_str(parts)) is not None: return _classify_malformed(env_s[4:].lstrip("'\""), depth + 1)
    unw, opaque = _unwrap_launcher(parts)
    for sub in ([unw[k:] for k in range(len(unw))] if (unw and opaque) else ([unw] if unw else [])):
        if opaque and _prog(sub[0]) in _NONEXEC: break
        c, t, u = _classify_malformed_toks(sub, depth + 1)
        if c == CATEGORY_MALFORMED or not opaque: return c, t, u
    return CATEGORY_NON_REVIEWER, None, False
def _classify_malformed_toks(tokens: list[str], depth: int) -> tuple[str, str | None, bool]:
    if depth > 4 or not (parts := _strip_env(tokens)): return CATEGORY_NON_REVIEWER, None, False
    if (h := _prog(parts[0])) in {"omp", "agy", "codex"}: return CATEGORY_MALFORMED, h, True
    if _is_wrapper(parts): return CATEGORY_MALFORMED, "wrapper", True
    if (tail := _shell_c(parts)) is not None: return _classify_malformed(tail.lstrip("'\""), depth + 1)
    return _malformed_launcher(parts, depth) if h in _LAUNCHERS else (CATEGORY_NON_REVIEWER, None, False)
def _classify_malformed(raw: str, depth: int = 0) -> tuple[str, str | None, bool]: return _classify_malformed_toks(_malformed_tokens(raw.lstrip("({! \t")), depth)
def _strip_redirs(seg: str) -> str:
    out, sq, dq, esc, i = [], False, False, False, 0
    while i < len(seg):
        sq, dq, esc, q = _step_quote(seg[i], sq, dq, esc)
        if not q and (m := _OP_REDIR_RE.match(seg, i) or (_FD_REDIR_RE.match(seg, i) if (i == 0 or seg[i - 1].isspace() or seg[i - 1] in "({") else None)): out.append(" "); i = m.end(); continue
        out.append(seg[i]); i += 1
    return "".join(out).lstrip("({ \t").rstrip(")} \t")
def _cmd_substs(cmd: str) -> list[str]:
    found, sq, dq, esc, i = [], False, False, False, 0
    while i < len(cmd):
        if not sq and not esc and (cmd.startswith("$(", i) or cmd[i] == "`"):
            close, st = (")", i + 2) if cmd[i] == "$" else ("`", i + 1)
            if (end := cmd.find(close, st)) != -1:
                if (inner := cmd[st:end].strip()): found.append(inner)
                i = end + 1; continue
        sq, dq, esc, _ = _step_quote(cmd[i], sq, dq, esc); i += 1
    return found
def _classify_tree(tokens: list[str], allowed: frozenset[str] | None, extra: frozenset[str] | None, *, depth: int, unv: bool) -> tuple[str, str | None, bool]:
    if not (toks := _strip_env(tokens)): return CATEGORY_NON_REVIEWER, None, False
    if depth < 4 and (inner_c := _shell_c(toks) or _env_split_str(toks)) is not None:
        c, t, _ = _classify_shell(inner_c, allowed, extra, depth=depth + 1); return c, t, c in {CATEGORY_DIRECT, CATEGORY_WRAPPER, CATEGORY_MALFORMED}
    if depth < 4 and (unw_res := _unwrap_launcher(toks))[0] is not None:
        unw, opaque = unw_res
        for sub in ([unw[k:] for k in range(len(unw))] if opaque else [unw]):
            if opaque and _prog(sub[0]) in _NONEXEC: break
            c, t, _ = _classify_tree(sub, allowed, extra, depth=depth + 1, unv=True)
            if c in {CATEGORY_DIRECT, CATEGORY_WRAPPER, CATEGORY_MALFORMED} or not opaque: return c, t, c in {CATEGORY_DIRECT, CATEGORY_WRAPPER, CATEGORY_MALFORMED}
        return CATEGORY_NON_REVIEWER, None, False
    c, t = _classify_clean(toks, allowed, extra); return c, t, (unv and c in {CATEGORY_DIRECT, CATEGORY_WRAPPER})
def _eval_seg(raw_seg: str, allowed: frozenset[str] | None, extra: frozenset[str] | None, depth: int) -> tuple[tuple[str, str | None, bool], bool]:
    try: toks = shlex.split((cleaned := _strip_redirs(raw_seg)), posix=True, comments=False)
    except ValueError: return _classify_malformed(cleaned), False
    while toks and toks[0] in _SHELL_KW: toks = toks[1:]
    toks = _strip_env(toks); cand = _classify_tree(toks, allowed, extra, depth=depth, unv=True) if toks else (CATEGORY_NON_REVIEWER, None, False)
    return cand, (cand[0] == CATEGORY_PREFLIGHT or (bool(toks) and (_prog(toks[0]) in _NONEXEC or (_prog(toks[0]) == "command" and len(toks) >= 2 and toks[1] in {"-v", "-V"}))))
def _classify_compound(cmd: str, segs: list[tuple[str, str]], allowed: frozenset[str] | None, extra: frozenset[str] | None, depth: int) -> tuple[str, str | None, bool]:
    best, all_and, all_safe, saw_pre = (CATEGORY_NON_REVIEWER, None, False), all(d in {"&&", ""} for _, d in segs), True, False
    for raw_seg, _ in segs:
        cand, ok = _eval_seg(raw_seg, allowed, extra, depth); saw_pre, all_safe = (saw_pre or cand[0] == CATEGORY_PREFLIGHT), (all_safe and ok)
        if _RANK[cand[0]] > _RANK[best[0]]: best = cand
    for sub in (_cmd_substs(cmd) if depth < 2 else ()):
        if _RANK[(cand := _classify_shell(sub, allowed, extra, depth=depth + 1))[0]] > _RANK[best[0]]: best = cand
    return (CATEGORY_PREFLIGHT, best[1], False) if (best[0] == CATEGORY_PREFLIGHT and all_and and all_safe and saw_pre) else (best[0], best[1], best[0] in {CATEGORY_DIRECT, CATEGORY_WRAPPER, CATEGORY_MALFORMED})
def _classify_shell(cmd: str, allowed: frozenset[str] | None, extra: frozenset[str] | None, *, depth: int = 0) -> tuple[str, str | None, bool]:
    if not cmd or not cmd.strip(): return CATEGORY_NON_REVIEWER, None, False
    segs, mal, haz = _split_shell(cmd)
    if mal: return _classify_malformed(cmd)
    if not segs or haz: return _classify_compound(cmd, segs, allowed, extra, depth) if segs else (CATEGORY_NON_REVIEWER, None, False)
    try: return _classify_tree(shlex.split(segs[0][0], posix=True, comments=False), allowed, extra, depth=depth, unv=False)
    except ValueError: return _classify_malformed(cmd)
def _is_direct_shell(items: list[str]) -> bool: return len(items) == 3 and _prog(items[0]) in _DIRECT_SHELLS and items[1] in {"-c", "-lc"}
def _classify_ev(ev: dict[str, Any], allowed: frozenset[str] | None, extra: frozenset[str] | None) -> tuple[str, str | None, bool]:
    if isinstance(ev.get("direct_argv"), list) and ev["direct_argv"]:
        items = [str(x) for x in ev["direct_argv"]]; return _classify_shell(items[2], allowed, extra) if _is_direct_shell(items) else _classify_tree(items, allowed, extra, depth=0, unv=bool(_ENV_RE.match(items[0])))
    return _classify_shell(str(ev.get("command") or ""), allowed, extra)
def _unexec_src(cat: str, denied: bool, unv: bool, res_obs: bool, ec: Any, is_err: bool) -> str:
    if denied or (unv and cat in {CATEGORY_DIRECT, CATEGORY_WRAPPER}): return "approval_denied" if denied else "shell_unverified"
    return _UNEXEC_MAP.get(cat) or ("execution_unobserved" if (not res_obs or (ec is None and not is_err)) else "executed_failed")
def _is_denied(ev: dict[str, Any], prev: str) -> bool: return str(ev.get("error_class") or "") == "approval_denied" or any(t in prev.lower() for t in _DENIED_TOKS)
def assess_reviewer_event(ev: dict[str, Any], *, reviewer_profiles: frozenset[str] | None = None, extra_reviewer_profiles: frozenset[str] | None = None, verdict_fn: Callable[[str], tuple[str, str]] | None = None, custom_verdict_fn: Callable[[str], tuple[str, str]] | None = None) -> ReviewerAssessment:
    """Classify one non-governance run_command event under the passive honest-agent threat model."""
    cat, tool, unv = _classify_ev(ev, reviewer_profiles, extra_reviewer_profiles); attempt, prev = (cat in {CATEGORY_DIRECT, CATEGORY_WRAPPER}), str(ev.get("command_output_preview") or "")
    denied, res_obs, ec, is_err, trunc = (attempt and _is_denied(ev, prev)), bool(ev.get("result_observed", True)), ev.get("exit_code"), bool(ev.get("is_error")), bool(ev.get("truncated"))
    if not (cat == CATEGORY_DIRECT and not denied and not unv and res_obs and ec == 0 and not is_err):
        src = _unexec_src(cat, denied, unv, res_obs, ec, is_err); return ReviewerAssessment(cat, tool, unv, attempt, denied, False, None, src, False, None, src, False)
    cv, cs = verdict_fn(prev) if verdict_fn else ("UNKNOWN", "no_verdict_fn"); vv, vs = custom_verdict_fn(prev) if custom_verdict_fn else (cv, cs)
    return ReviewerAssessment(cat, tool, False, True, False, True, cv, cs, (not trunc and cv == "PASS"), vv, vs, (not trunc and vv == "PASS"))
def _is_git_ro(args: list[str]) -> bool:
    if _has_flag(args, _GIT_EXEC, eq=True): return False
    i = 0
    while i < len(args) and args[i].startswith("-"): i += 2 if args[i] in {"-C", "--git-dir", "--work-tree"} else 1
    return i < len(args) and args[i] in _GIT_RO
def _is_nonexec(toks: list[str]) -> bool:
    p, args = _prog(toks[0]), toks[1:]
    if p in _NONEXEC or (p == "command" and bool(args) and args[0] in {"-v", "-V"}): return True
    if p in {"rg", "git"}: return (not _has_flag(args, frozenset({"--pre"}), eq=True)) if p == "rg" else _is_git_ro(args)
    return bool(_PY_RE.match(p)) and next((a.startswith("-c") for a in args if a == "--" or not a.startswith("-") or a.startswith("-c")), False)
def _plain_argv(items: list[str]) -> tuple[list[str], str] | None:
    p = _prog(items[0]); return None if (_ENV_RE.match(items[0]) or (p in (_SHELLS | set(_LAUNCHERS)) and not (p == "command" and len(items) >= 2 and items[1] in {"-v", "-V"}))) else (items, " ".join(items))
def _single_tokens(ev: dict[str, Any]) -> tuple[list[str], str] | None:
    if isinstance(ev.get("direct_argv"), list) and ev["direct_argv"]:
        if not _is_direct_shell((items := [str(x) for x in ev["direct_argv"]])): return _plain_argv(items)
        raw = items[2]
    else: raw = str(ev.get("command") or "")
    segs, mal, haz = _split_shell(raw)
    if mal or haz or len(segs) != 1: return None
    try: toks = _strip_env(shlex.split(segs[0][0], posix=True, comments=False))
    except ValueError: return None
    return (toks, raw) if (toks and _plain_argv(toks) is not None) else None
def _expand_toks(toks: list[str], out: list[str], depth: int) -> None:
    out.append(" ".join(toks)); st = _strip_env(toks)
    if (inner := _shell_c(st) or _env_split_str(st)): _expand_dis(inner, out, depth=depth + 1)
    elif (unw := _unwrap_launcher(st)[0]): _expand_dis(" ".join(unw), out, depth=depth + 1)
def _expand_dis(cmd: str, out: list[str], *, depth: int) -> None:
    if not cmd or depth > 2: return
    out.append(cmd)
    for seg, _ in _split_shell(cmd)[0]:
        try:
            if (toks := shlex.split(seg, posix=True, comments=False)): _expand_toks(toks, out, depth)
        except ValueError: continue
def matches_disallowed_command(ev: dict[str, Any], dis_pat: re.Pattern[str] | None, *, excl_pat: re.Pattern[str] | None = None, reviewer_profiles: frozenset[str] | None = None) -> bool:
    """Independently match disallow_command_regex across command & direct_argv with single-segment exemptions."""
    if dis_pat is None or ev.get("event_type") == "governance_cli": return False
    if (single := _single_tokens(ev)) is not None and (_is_nonexec(single[0]) or _classify_clean(single[0], reviewer_profiles, None)[0] == CATEGORY_PREFLIGHT or (excl_pat and (excl_pat.search(single[1]) or excl_pat.search(" ".join(single[0]))))): return False
    cands: list[str] = []
    if (raw_cmd := str(ev.get("command") or "")): _expand_dis(raw_cmd, cands, depth=0)
    if isinstance(ev.get("direct_argv"), list) and ev["direct_argv"]: _expand_toks([str(x) for x in ev["direct_argv"]], cands, 0)
    return any(dis_pat.search(c) for c in cands)
