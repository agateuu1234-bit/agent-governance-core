"""Harness specifications and native layout helpers for AGC Config Adapters.

Pure Python stdlib module. Reads only non-secret native metadata and NEVER
mutates native settings, permissions, credentials, `agent.yml`, `config.toml`,
or `settings.json`.
"""
from __future__ import annotations

from pathlib import Path
import tomllib
from typing import Any, Callable, Iterable

from agc_core.resolver import AgcBlockedError

SUPPORTED_ADAPTERS: frozenset[str] = frozenset({"antigravity", "codex", "omp", "claude"})
HARNESS_TOKENS: dict[str, str] = {"antigravity": "agy", "codex": "codex", "omp": "omp", "claude": "claude"}
AGENT_ALIASES: dict[str, str] = {
    "agy": "antigravity",
    "antigravity": "antigravity",
    "codex": "codex",
    "omp": "omp",
    "claude": "claude",
    "claude-code": "claude",
    "claude_code": "claude",
}
ANTIGRAVITY_RULE_MAX_BYTES = 24 * 1024
CODEX_DEFAULT_DOC_MAX_BYTES = 32 * 1024
OMP_DEFAULT_DOC_MAX_BYTES = 32 * 1024
CLAUDE_DEFAULT_DOC_MAX_BYTES = 32 * 1024

_UNSUPPORTED_DIRECTIVES: dict[str, frozenset[str]] = {
    "codex": frozenset({"hydrogen_subagent_tiers", "antigravity_builtin_tools", "antigravity_brain_dir"}),
    "antigravity": frozenset({"codex_agents_override_md", "codex_project_doc_fallback", "claude_local_md"}),
    "omp": frozenset({"hydrogen_subagent_tiers", "antigravity_builtin_tools", "antigravity_brain_dir", "claude_local_md"}),
    "claude": frozenset({
        "hydrogen_subagent_tiers", "antigravity_builtin_tools", "antigravity_brain_dir",
        "codex_agents_override_md", "codex_project_doc_fallback",
    }),
}


def normalize_agent_name(agent: str) -> str:
    """Normalize supported adapter name or alias, failing closed otherwise."""
    canonical = AGENT_ALIASES.get((agent or "").strip().lower())
    if canonical is None:
        raise AgcBlockedError("UNSUPPORTED_ADAPTER", agent=agent, supported=sorted(SUPPORTED_ADAPTERS))
    return canonical


def resolve_codex_home(home: Path, env_map: dict[str, str]) -> Path:
    raw = (env_map.get("CODEX_HOME") or "").strip()
    return Path(raw).expanduser() if raw else home / ".codex"


def resolve_omp_agent_dir(home: Path, env_map: dict[str, str]) -> tuple[Path, str]:
    raw_agent = (env_map.get("OMP_AGENT_DIR") or "").strip()
    if raw_agent:
        return Path(raw_agent).expanduser(), "OMP_AGENT_DIR"
    raw_home = (env_map.get("OMP_HOME") or "").strip()
    if raw_home:
        return Path(raw_home).expanduser() / "agent", "OMP_HOME"
    return home / ".omp" / "agent", "default_home"


def resolve_claude_dir(home: Path, env_map: dict[str, str]) -> tuple[Path, str]:
    raw = (env_map.get("CLAUDE_CONFIG_DIR") or "").strip()
    if raw:
        return Path(raw).expanduser(), "CLAUDE_CONFIG_DIR"
    return home / ".claude", "default_home"


def read_codex_nonsecret_config(codex_home: Path) -> dict[str, Any]:
    """Read non-secret doc-limit keys from Codex config.toml without mutating it."""
    cfg_path = codex_home / "config.toml"
    result: dict[str, Any] = {
        "config_toml_path": str(cfg_path),
        "config_toml_exists": cfg_path.is_file(),
        "project_doc_max_bytes": CODEX_DEFAULT_DOC_MAX_BYTES,
        "project_doc_fallback_filenames": [],
    }
    if not cfg_path.is_file():
        return result
    try:
        parsed = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        result["config_toml_error"] = str(exc)
        return result
    max_bytes = parsed.get("project_doc_max_bytes")
    if isinstance(max_bytes, int) and not isinstance(max_bytes, bool) and max_bytes > 0:
        result["project_doc_max_bytes"] = max_bytes
    fallbacks = parsed.get("project_doc_fallback_filenames")
    if isinstance(fallbacks, list):
        result["project_doc_fallback_filenames"] = [str(x) for x in fallbacks if isinstance(x, str) and x.strip()]
    return result


def inspect_native_config(agent: str, home: Path, env_map: dict[str, str]) -> dict[str, Any]:
    """Return read-only non-secret native configuration layout metadata."""
    if agent == "antigravity":
        cfg_root, cli_root = home / ".gemini" / "config", home / ".gemini" / "antigravity-cli"
        settings_path = cli_root / "settings.json"
        return {
            "config_root": str(cfg_root), "config_root_exists": cfg_root.is_dir(),
            "settings_json_path": str(settings_path), "settings_json_exists": settings_path.is_file(),
            "rule_max_bytes": ANTIGRAVITY_RULE_MAX_BYTES, "rule_dir_name": ".agents/rules",
        }
    if agent == "codex":
        codex_home = resolve_codex_home(home, env_map)
        src = "CODEX_HOME" if (env_map.get("CODEX_HOME") or "").strip() else "default_home"
        return {"codex_home": str(codex_home), "codex_home_exists": codex_home.is_dir(), "codex_home_source": src, **read_codex_nonsecret_config(codex_home)}
    if agent == "omp":
        agent_dir, src = resolve_omp_agent_dir(home, env_map)
        agents_md, agent_yml = agent_dir / "AGENTS.md", agent_dir / "agent.yml"
        return {
            "omp_agent_dir": str(agent_dir), "omp_agent_dir_exists": agent_dir.is_dir(), "omp_agent_dir_source": src,
            "agents_md_path": str(agents_md), "agents_md_exists": agents_md.is_file(),
            "agent_yml_path": str(agent_yml), "agent_yml_exists": agent_yml.is_file(),
            "project_doc_max_bytes": OMP_DEFAULT_DOC_MAX_BYTES,
        }
    claude_dir, src = resolve_claude_dir(home, env_map)
    claude_md, settings_path = claude_dir / "CLAUDE.md", claude_dir / "settings.json"
    return {
        "claude_dir": str(claude_dir), "claude_dir_exists": claude_dir.is_dir(), "claude_dir_source": src,
        "claude_md_path": str(claude_md), "claude_md_exists": claude_md.is_file(),
        "settings_json_path": str(settings_path), "settings_json_exists": settings_path.is_file(),
        "project_doc_max_bytes": CLAUDE_DEFAULT_DOC_MAX_BYTES,
    }


def _override_conflict(label: str, override_path: Path, target_path: Path, scope: str) -> dict[str, Any]:
    prefix = "Global" if scope == "global" else "Sibling"
    return {
        "code": "NATIVE_OVERRIDE_SHADOWS_ENTRY", "severity": "blocking",
        "path": str(override_path), "target_path": str(target_path),
        "detail": f"{prefix} AGENTS.override.md takes precedence over {target_path.name} in {label} and shadows AGC entry.",
        "remediation": f"Inspect {override_path}; merge required instructions or manually retire the override before deploying.",
    }


def _collect_project_agents_md(
    label: str, target_path: Path, project_dir: Path, fallbacks: list[str],
    inspect_lstat_fn: Callable[[Path], dict[str, Any]], walk_ancestors_fn: Callable[[Path], list[Path]],
) -> tuple[int, list[dict[str, Any]], list[dict[str, Any]]]:
    total, chain, conflicts = 0, [], []
    resolved_dir = target_path.parent.resolve() if target_path.parent.exists() else target_path.parent
    cand_names = ["AGENTS.override.md", "AGENTS.md", *fallbacks]
    for ancestor in walk_ancestors_fn(project_dir):
        for idx, fname in enumerate(cand_names):
            cand = ancestor / fname
            if not cand.exists() and not cand.is_symlink():
                continue
            st = inspect_lstat_fn(cand)
            total += int(st.get("size_bytes") or 0)
            kind = "override" if idx == 0 else ("agents_md" if idx == 1 else "fallback")
            chain.append({"scope": "project", "kind": kind, "path": str(cand), **st})
            if idx == 0 and ancestor == resolved_dir:
                conflicts.append(_override_conflict(label, cand, target_path, "project"))
            break
    return total, chain, conflicts


def _collect_agents_md_precedence(
    *, label: str, target_path: Path, scope: str, project_dir: Path | None, global_dir: Path,
    fallbacks: list[str], limit: int,
    inspect_lstat_fn: Callable[[Path], dict[str, Any]], walk_ancestors_fn: Callable[[Path], list[Path]],
) -> tuple[list[dict[str, Any]], int, list[dict[str, Any]]]:
    chain: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    total_bytes = 0
    g_ovr, g_md = global_dir / "AGENTS.override.md", global_dir / "AGENTS.md"
    if g_ovr.exists():
        st = inspect_lstat_fn(g_ovr)
        total_bytes += int(st.get("size_bytes") or 0)
        chain.append({"scope": "global", "kind": "override", "path": str(g_ovr), **st})
        if scope == "global":
            conflicts.append(_override_conflict(label, g_ovr, target_path, "global"))
    elif g_md.exists():
        st = inspect_lstat_fn(g_md)
        total_bytes += int(st.get("size_bytes") or 0)
        chain.append({"scope": "global", "kind": "agents_md", "path": str(g_md), **st})
    if scope == "project" and project_dir is not None:
        pb, pc, pconf = _collect_project_agents_md(label, target_path, project_dir, fallbacks, inspect_lstat_fn, walk_ancestors_fn)
        total_bytes += pb
        chain.extend(pc)
        conflicts.extend(pconf)
    if total_bytes > limit:
        conflicts.append({
            "code": "EFFECTIVE_DOC_CAP_WARNING" if scope == "project" else "SIZE_LIMIT_EXCEEDED",
            "severity": "warning", "effective_bytes": total_bytes, "byte_limit": limit,
            "detail": f"Combined {label} instruction docs ({total_bytes} bytes) exceed limit ({limit}).",
            "remediation": "Trim instruction files manually if needed.",
        })
    return chain, total_bytes, conflicts


def _locate_claude_target(
    scope: str, project_dir: Path | None, home: Path, env_map: dict[str, str],
    inspect_lstat_fn: Callable[[Path], dict[str, Any]],
) -> tuple[Path, int, int, list[dict[str, Any]], dict[str, Any], list[dict[str, Any]], Path]:
    claude_dir, source = resolve_claude_dir(home, env_map)
    cfg_meta = {"claude_dir": str(claude_dir), "claude_dir_source": source, "project_doc_max_bytes": CLAUDE_DEFAULT_DOC_MAX_BYTES}
    global_md = claude_dir / "CLAUDE.md"
    conflicts: list[dict[str, Any]] = []
    chain: list[dict[str, Any]] = []
    total = 0
    if global_md.exists() or global_md.is_symlink():
        st_g = inspect_lstat_fn(global_md)
        total += int(st_g.get("size_bytes") or 0)
        chain.append({"scope": "global", "kind": "claude_md", "path": str(global_md), **st_g})
    if scope == "project":
        assert project_dir is not None
        target = project_dir / "CLAUDE.md"
        st_p = inspect_lstat_fn(target)
        total += int(st_p.get("size_bytes") or 0)
        chain.append({"scope": "project", "kind": "claude_md", "path": str(target), **st_p})
        local_md = project_dir / "CLAUDE.local.md"
        if local_md.exists() or local_md.is_symlink():
            st_l = inspect_lstat_fn(local_md)
            total += int(st_l.get("size_bytes") or 0)
            chain.append({"scope": "project", "kind": "claude_local_md", "path": str(local_md), **st_l})
            conflicts.append({
                "code": "CLAUDE_LOCAL_MD_PRESENT", "severity": "info", "path": str(local_md), "target_path": str(target),
                "detail": "CLAUDE.local.md exists and takes local override precedence in Claude Code (non-blocking notice).",
            })
        return target, CLAUDE_DEFAULT_DOC_MAX_BYTES, total, chain, cfg_meta, conflicts, project_dir
    return global_md, CLAUDE_DEFAULT_DOC_MAX_BYTES, total, chain, cfg_meta, conflicts, claude_dir


def locate_adapter_target(
    agent: str, scope: str, project_dir: Path | None, home: Path, env_map: dict[str, str],
    inspect_lstat_fn: Callable[[Path], dict[str, Any]], walk_ancestors_fn: Callable[[Path], list[Path]],
) -> tuple[Path, int, int, list[dict[str, Any]], dict[str, Any], list[dict[str, Any]], Path]:
    """Resolve target entry file, byte cap, precedence chain, metadata, conflicts, and symlink root."""
    if agent == "antigravity":
        global_md = home / ".gemini" / "config" / "GEMINI.md"
        if scope == "project":
            assert project_dir is not None
            target = project_dir / ".agents" / "rules" / "agc-entry.md"
            prec = [{"scope": "global", "path": str(global_md), **inspect_lstat_fn(global_md)}, {"scope": "project", "path": str(target), **inspect_lstat_fn(target)}]
            sym_root = project_dir
        else:
            target, prec, sym_root = global_md, [{"scope": "global", "path": str(global_md), **inspect_lstat_fn(global_md)}], home
        return target, ANTIGRAVITY_RULE_MAX_BYTES, int(inspect_lstat_fn(target).get("size_bytes") or 0), prec, {"rule_max_bytes": ANTIGRAVITY_RULE_MAX_BYTES}, [], sym_root
    if agent == "claude":
        return _locate_claude_target(scope, project_dir, home, env_map, inspect_lstat_fn)
    if agent == "omp":
        global_dir, source = resolve_omp_agent_dir(home, env_map)
        cfg_meta: dict[str, Any] = {"omp_agent_dir": str(global_dir), "omp_agent_dir_source": source, "project_doc_max_bytes": OMP_DEFAULT_DOC_MAX_BYTES}
        fallbacks, label, limit, extra_conflicts = [], "OMP", OMP_DEFAULT_DOC_MAX_BYTES, []
    else:
        global_dir = resolve_codex_home(home, env_map)
        cfg_meta = read_codex_nonsecret_config(global_dir)
        fallbacks, label, limit = cfg_meta.get("project_doc_fallback_filenames") or [], "Codex CLI", int(cfg_meta["project_doc_max_bytes"])
        extra_conflicts = (
            [{"code": "CONFIG_TOML_PARSE_ERROR", "severity": "warning", "path": cfg_meta["config_toml_path"], "detail": cfg_meta["config_toml_error"]}]
            if cfg_meta.get("config_toml_error") else []
        )
    target = (project_dir / "AGENTS.md") if scope == "project" else (global_dir / "AGENTS.md")  # type: ignore[operator]
    sym_root = project_dir if scope == "project" else global_dir  # type: ignore[assignment]
    chain, eff, pconf = _collect_agents_md_precedence(
        label=label, target_path=target, scope=scope, project_dir=project_dir, global_dir=global_dir,
        fallbacks=fallbacks, limit=limit, inspect_lstat_fn=inspect_lstat_fn, walk_ancestors_fn=walk_ancestors_fn,
    )
    return target, limit, eff, chain, cfg_meta, [*extra_conflicts, *pconf], sym_root


def unsupported_directives_for(agent: str, directives: Iterable[str] | None) -> list[str]:
    """Return directives not portable to `agent`."""
    blocked = _UNSUPPORTED_DIRECTIVES.get(agent, frozenset())
    return [d for item in (directives or ()) if (d := str(item).strip()) and d in blocked]


def extra_render_notes_for(agent: str) -> list[str]:
    """Return harness-specific safety/isolation notes embedded in rendered managed blocks."""
    if agent == "omp":
        return [
            "OMP read-only reviewer isolation remains strictly preserved "
            "(`--no-tools --tools read,grep,glob`, `--no-context-files --no-rules --no-skills`); "
            "never mutate `~/.omp/agent/agent.yml`, provider/auth files, or reviewer tool permissions."
        ]
    if agent == "claude":
        return [
            "`~/.claude/settings.json` and Claude credentials remain untouched by AGC; "
            "project `CLAUDE.local.md` overrides stay user-owned."
        ]
    return []
