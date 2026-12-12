"""Minimal governance-neutral Config Adapter for Antigravity and Codex CLI.

Pure Python stdlib implementation reusing `agc_core.resolver` safety primitives.
Does NOT import from the Studio UI layer, does NOT mutate native settings/permissions
files (`config.toml`, `settings.json`, `auth.json`, `hooks.json`), and treats all
status/verification outputs strictly as non-authoritative diagnostics.
"""
from __future__ import annotations

from datetime import datetime, timezone
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import stat
import subprocess
import tempfile
import tomllib
from typing import Any, Callable, Iterable

from agc_core.resolver import AgcBlockedError, ADVISORY_NOTE, sha256_file

SUPPORTED_ADAPTERS: frozenset[str] = frozenset({"antigravity", "codex"})
HARNESS_TOKENS: dict[str, str] = {"antigravity": "agy", "codex": "codex"}

ANTIGRAVITY_RULE_MAX_BYTES = 24 * 1024
CODEX_DEFAULT_DOC_MAX_BYTES = 32 * 1024
VERIFICATION_SCHEMA = "agc-agent-verifications/v1"
VERIFICATION_LEVELS: frozenset[str] = frozenset({"static_wiring", "live_execution"})
BACKUP_META_SCHEMA = "agc-adapter-backup/v1"

_BEGIN_RE = re.compile(r"<!--\s*AGC:BEGIN(?P<attrs>(?:\s+[^>]*)?)\s*-->")
_END_RE = re.compile(r"<!--\s*AGC:END\s*-->")
_ATTR_RE = re.compile(r"([a-zA-Z_][a-zA-Z0-9_-]*)=([^\s]+)")
_VER_TIMEOUT_S = 3.0


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _validate_agent(agent: str) -> str:
    norm = (agent or "").strip().lower()
    if norm == "agy":
        norm = "antigravity"
    if norm not in SUPPORTED_ADAPTERS:
        raise AgcBlockedError(
            "UNSUPPORTED_ADAPTER",
            agent=agent,
            supported=sorted(SUPPORTED_ADAPTERS),
        )
    return norm


def _validate_scope(scope: str | None, project_dir: Path | None = None) -> str:
    if scope is None:
        return "project" if project_dir is not None else "global"
    norm = scope.strip().lower()
    if norm not in {"project", "global"}:
        raise AgcBlockedError("INVALID_SCOPE", scope=scope, allowed=["project", "global"])
    return norm


def is_executable_file(path_str: str | None) -> bool:
    if not path_str:
        return False
    p = Path(path_str)
    try:
        st = p.stat()
    except OSError:
        return False
    return stat.S_ISREG(st.st_mode) and os.access(p, os.X_OK)


def _default_which(cmd: str) -> str | None:
    return shutil.which(cmd)


def _default_version(binary_path: str) -> str | None:
    try:
        proc = subprocess.run(
            [binary_path, "--version"],
            capture_output=True,
            text=True,
            timeout=_VER_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    out = (proc.stdout or proc.stderr or "").strip()
    if not out:
        return None
    return out.splitlines()[0].strip()


def _inspect_lstat(path: Path) -> dict[str, Any]:
    """Inspect path via os.lstat without mutating or following broken symlinks."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return {"kind": "absent", "exists": False, "path": str(path)}
    except OSError as exc:
        return {"kind": "error", "exists": False, "path": str(path), "detail": str(exc)}

    info: dict[str, Any] = {"path": str(path), "exists": True}
    if stat.S_ISLNK(st.st_mode):
        info["symlink_target"] = os.readlink(path)
        info["kind"] = "symlink_valid" if path.exists() else "symlink_broken"
        if path.exists():
            try:
                resolved = path.resolve()
                info["canonical_path"] = str(resolved)
                if resolved.is_file():
                    info["size_bytes"] = resolved.stat().st_size
                    info["sha256"] = sha256_file(resolved)
            except OSError:
                pass
        return info
    if stat.S_ISDIR(st.st_mode):
        info["kind"] = "dir"
        return info
    if not stat.S_ISREG(st.st_mode):
        info["kind"] = "special"
        return info
    info["kind"] = "file"
    info["size_bytes"] = st.st_size
    try:
        info["sha256"] = sha256_file(path)
    except OSError:
        pass
    return info


def _has_symlink_component(path: Path, stop_at: Path | None = None) -> str | None:
    """Return the first symlink component along `path` inside `stop_at`, if any."""
    if stop_at is None:
        return str(path) if os.path.islink(path) else None
    try:
        rel = path.relative_to(stop_at)
    except ValueError:
        return str(path) if os.path.islink(path) else None
    cur = stop_at
    for part in rel.parts:
        cur = cur / part
        if os.path.islink(cur):
            return str(cur)
    return None


def _atomic_write_bytes(target: Path, data: bytes) -> None:
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    except OSError as exc:
        raise AgcBlockedError("IO_ERROR", target_path=str(target), detail=str(exc)) from exc
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except OSError as exc:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise AgcBlockedError("IO_ERROR", target_path=str(target), detail=str(exc)) from exc
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _atomic_write_json(target: Path, payload: dict[str, Any]) -> None:
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    _atomic_write_bytes(target, text.encode("utf-8"))


def _resolve_codex_home(home: Path, env_map: dict[str, str]) -> Path:
    raw = (env_map.get("CODEX_HOME") or "").strip()
    if raw:
        return Path(raw).expanduser()
    return home / ".codex"


def _read_codex_nonsecret_config(codex_home: Path) -> dict[str, Any]:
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


def _default_cli_and_skill(
    home: Path,
    lib_dir: Path | None = None,
    env_map: dict[str, str] | None = None,
    which_fn: Callable[[str], str | None] | None = None,
) -> tuple[Path, Path]:
    env_src = env_map if env_map is not None else os.environ
    which = which_fn if which_fn is not None else _default_which

    agc_home_env = (env_src.get("AGC_HOME") or "").strip()
    agc_home = Path(agc_home_env).expanduser() if agc_home_env else (lib_dir.parent if lib_dir is not None else home / ".local" / "share" / "agc")

    cli_cand = home / ".local" / "bin" / "agc"
    if not cli_cand.exists():
        found = which("agc")
        if found:
            cli_cand = Path(found)

    skill_cand = agc_home / "current" / "skills" / "agc-integration" / "SKILL.md"
    if not skill_cand.exists():
        repo_skill = Path(__file__).resolve().parent.parent / "skills" / "agc-integration" / "SKILL.md"
        if repo_skill.exists():
            skill_cand = repo_skill
    return cli_cand, skill_cand


def detect_adapter(
    agent: str,
    *,
    home_dir: Path | None = None,
    env: dict[str, str] | None = None,
    which_fn: Callable[[str], str | None] | None = None,
    version_fn: Callable[[str], str | None] | None = None,
    is_executable_fn: Callable[[str], bool] | None = None,
) -> dict[str, Any]:
    """Detect native binary, executable validity, version, and non-secret config layout."""
    ag = _validate_agent(agent)
    home = Path(home_dir) if home_dir is not None else Path.home()
    env_map = dict(env) if env is not None else dict(os.environ)
    which = which_fn if which_fn is not None else _default_which
    get_ver = version_fn if version_fn is not None else _default_version
    is_exec = is_executable_fn if is_executable_fn is not None else is_executable_file

    cmd = HARNESS_TOKENS[ag]
    raw_bin = which(cmd)
    binary_executable = bool(raw_bin and is_exec(raw_bin))
    installed = binary_executable
    version = get_ver(raw_bin) if installed and raw_bin else None

    if ag == "antigravity":
        config_root = home / ".gemini" / "config"
        cli_root = home / ".gemini" / "antigravity-cli"
        native_cfg: dict[str, Any] = {
            "config_root": str(config_root),
            "config_root_exists": config_root.is_dir(),
            "settings_json_path": str(cli_root / "settings.json"),
            "settings_json_exists": (cli_root / "settings.json").is_file(),
            "rule_max_bytes": ANTIGRAVITY_RULE_MAX_BYTES,
            "rule_dir_name": ".agents/rules",
        }
    else:
        codex_home = _resolve_codex_home(home, env_map)
        native_cfg = {
            "codex_home": str(codex_home),
            "codex_home_exists": codex_home.is_dir(),
            "codex_home_source": "CODEX_HOME" if (env_map.get("CODEX_HOME") or "").strip() else "default_home",
            **_read_codex_nonsecret_config(codex_home),
        }

    return {
        "status": "OK",
        "is_authorization_or_pass": False,
        "agent": ag,
        "harness_token": HARNESS_TOKENS[ag],
        "command": cmd,
        "installed": installed,
        "binary_path": raw_bin,
        "binary_executable": binary_executable,
        "binary_present_not_executable": bool(raw_bin and not binary_executable),
        "version": version,
        "native_config": native_cfg,
    }


def _walk_project_ancestors(project_dir: Path) -> list[Path]:
    """Return directories from repo root (or root) down to `project_dir` matching Codex lookup."""
    resolved = project_dir.resolve() if project_dir.exists() else project_dir
    chain: list[Path] = []
    cur = resolved
    while True:
        chain.append(cur)
        if (cur / ".git").exists() or cur.parent == cur:
            break
        cur = cur.parent
    chain.reverse()
    return chain


def _collect_codex_precedence(
    target_path: Path,
    scope: str,
    project_dir: Path | None,
    codex_home: Path,
    cfg: dict[str, Any],
) -> tuple[list[dict[str, Any]], int, list[dict[str, Any]]]:
    """Compute Codex instruction precedence chain, total effective bytes, and override conflicts."""
    chain: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    fallbacks = cfg.get("project_doc_fallback_filenames") or []
    limit = int(cfg.get("project_doc_max_bytes") or CODEX_DEFAULT_DOC_MAX_BYTES)
    total_bytes = 0

    global_override = codex_home / "AGENTS.override.md"
    global_agents = codex_home / "AGENTS.md"
    if global_override.exists():
        st = _inspect_lstat(global_override)
        total_bytes += int(st.get("size_bytes") or 0)
        chain.append({"scope": "global", "kind": "override", "path": str(global_override), **st})
        if scope == "global":
            conflicts.append({
                "code": "NATIVE_OVERRIDE_SHADOWS_ENTRY",
                "severity": "blocking",
                "path": str(global_override),
                "target_path": str(target_path),
                "detail": (
                    "Codex global AGENTS.override.md takes precedence over ~/.codex/AGENTS.md and shadows AGC entry."
                ),
                "remediation": (
                    f"Inspect {global_override}; merge its instructions into {target_path} or manually retire the override before deploying."
                ),
            })
    elif global_agents.exists():
        st = _inspect_lstat(global_agents)
        total_bytes += int(st.get("size_bytes") or 0)
        chain.append({"scope": "global", "kind": "agents_md", "path": str(global_agents), **st})

    if scope == "project" and project_dir is not None:
        resolved_target_dir = target_path.parent.resolve() if target_path.parent.exists() else target_path.parent
        for ancestor in _walk_project_ancestors(project_dir):
            cand_names = ["AGENTS.override.md", "AGENTS.md", *fallbacks]
            for idx, fname in enumerate(cand_names):
                cand = ancestor / fname
                if not cand.exists() and not os.path.islink(cand):
                    continue
                st = _inspect_lstat(cand)
                total_bytes += int(st.get("size_bytes") or 0)
                kind = "override" if idx == 0 else ("agents_md" if idx == 1 else "fallback")
                chain.append({"scope": "project", "kind": kind, "path": str(cand), **st})
                if idx == 0 and ancestor == resolved_target_dir:
                    conflicts.append({
                        "code": "NATIVE_OVERRIDE_SHADOWS_ENTRY",
                        "severity": "blocking",
                        "path": str(cand),
                        "target_path": str(target_path),
                        "detail": (
                            "Sibling AGENTS.override.md takes precedence over AGENTS.md in Codex CLI and shadows AGC entry."
                        ),
                        "remediation": (
                            f"Inspect {cand}; merge required content or manually retire AGENTS.override.md before deploying AGENTS.md."
                        ),
                    })
                break

    if total_bytes > limit:
        conflicts.append({
            "code": "EFFECTIVE_DOC_CAP_WARNING" if scope == "project" else "SIZE_LIMIT_EXCEEDED",
            "severity": "warning",
            "effective_bytes": total_bytes,
            "byte_limit": limit,
            "detail": f"Combined Codex instruction docs ({total_bytes} bytes) exceed project_doc_max_bytes ({limit}).",
            "remediation": "Trim instruction files or raise project_doc_max_bytes manually in config.toml if needed.",
        })
    return chain, total_bytes, conflicts


def locate_adapter(
    agent: str,
    *,
    scope: str = "project",
    project_dir: Path | None = None,
    home_dir: Path | None = None,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Locate target instruction file, precedence chain, byte cap, and native conflicts."""
    ag = _validate_agent(agent)
    sc = _validate_scope(scope, project_dir)
    home = Path(home_dir) if home_dir is not None else Path.home()
    env_map = dict(env) if env is not None else dict(os.environ)
    proj = Path(project_dir) if project_dir is not None else (Path.cwd() if sc == "project" else None)

    conflicts: list[dict[str, Any]] = []
    if ag == "antigravity":
        if sc == "project":
            assert proj is not None
            target = proj / ".agents" / "rules" / "agc-entry.md"
            precedence = [
                {"scope": "global", "path": str(home / ".gemini" / "config" / "GEMINI.md"), **_inspect_lstat(home / ".gemini" / "config" / "GEMINI.md")},
                {"scope": "project", "path": str(target), **_inspect_lstat(target)},
            ]
        else:
            target = home / ".gemini" / "config" / "GEMINI.md"
            precedence = [{"scope": "global", "path": str(target), **_inspect_lstat(target)}]
        byte_limit = ANTIGRAVITY_RULE_MAX_BYTES
        effective_bytes = int(_inspect_lstat(target).get("size_bytes") or 0)
        cfg_meta: dict[str, Any] = {"rule_max_bytes": byte_limit}
    else:
        codex_home = _resolve_codex_home(home, env_map)
        cfg_meta = _read_codex_nonsecret_config(codex_home)
        if cfg_meta.get("config_toml_error"):
            conflicts.append({
                "code": "CONFIG_TOML_PARSE_ERROR",
                "severity": "warning",
                "path": cfg_meta["config_toml_path"],
                "detail": cfg_meta["config_toml_error"],
            })
        if sc == "project":
            assert proj is not None
            target = proj / "AGENTS.md"
        else:
            target = codex_home / "AGENTS.md"
        byte_limit = int(cfg_meta["project_doc_max_bytes"])
        precedence, effective_bytes, codex_conflicts = _collect_codex_precedence(target, sc, proj, codex_home, cfg_meta)
        conflicts.extend(codex_conflicts)

    sym_scope_root: Path = proj if sc == "project" else (codex_home if ag == "codex" else home)
    target_state = _inspect_lstat(target)
    sym_parent = _has_symlink_component(target, stop_at=sym_scope_root)
    if target_state["kind"] in {"symlink_valid", "symlink_broken"} or sym_parent:
        conflicts.append({
            "code": "SYMLINK_TARGET",
            "severity": "blocking",
            "path": sym_parent or str(target),
            "target_path": str(target),
            "detail": "Refusing symlinked governance entry target/ancestor to preserve sandbox & path integrity.",
            "remediation": "Replace symlink with a regular file before deploying AGC managed block.",
        })
    elif target_state["kind"] in {"dir", "special", "error"}:
        conflicts.append({
            "code": "UNSAFE_TARGET_PATH",
            "severity": "blocking",
            "path": str(target),
            "detail": f"Target entry path has unsupported file kind: {target_state['kind']}.",
        })

    return {
        "status": "OK",
        "is_authorization_or_pass": False,
        "agent": ag,
        "harness_token": HARNESS_TOKENS[ag],
        "scope": sc,
        "target_path": str(target),
        "target_state": target_state,
        "byte_limit": byte_limit,
        "effective_doc_bytes": effective_bytes,
        "precedence_chain": precedence,
        "native_config": cfg_meta,
        "conflicts": conflicts,
    }


def _resolve_render_profile_hint(
    profile_path: Path | None,
    lib_dir: Path | None,
    profile_id: str | None,
) -> tuple[str | None, str, str | None]:
    """Read active profile/catalog metadata defensively to pick a profile-neutral task template."""
    prof_file: Path | None = None
    if profile_path is not None and profile_path.is_file() and not os.path.islink(profile_path):
        prof_file = profile_path
    elif lib_dir is not None:
        cand = lib_dir / "profile.json"
        if cand.is_file() and not os.path.islink(cand):
            prof_file = cand

    if prof_file is not None:
        try:
            raw = json.loads(prof_file.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return profile_id, "profile_neutral", None
        if isinstance(raw, dict):
            raw_pid = raw.get("profile_id")
            eff_pid = profile_id or (raw_pid.strip() if isinstance(raw_pid, str) and raw_pid.strip() else None)
            if raw.get("mode") == "skills_only":
                return eff_pid, "skills_only", '{"task_id":"task-slug"}'
            cls_cfg = raw.get("classification")
            if isinstance(cls_cfg, dict):
                cls_field = cls_cfg.get("field")
                allowed = cls_cfg.get("allowed_values")
                if allowed is None:
                    allowed = cls_cfg.get("allowed")
                if isinstance(cls_field, str) and cls_field.strip() and isinstance(allowed, list):
                    valid_vals = [v.strip() for v in allowed if isinstance(v, str) and v.strip()]
                    if valid_vals:
                        first_val = valid_vals[0]
                        sample: dict[str, Any] = {"task_id": "task-slug", cls_field.strip(): first_val}
                        routes = raw.get("routes")
                        if isinstance(routes, list):
                            has_non_domain_route = False
                            first_domain: str | None = None
                            for r in routes:
                                if not isinstance(r, dict):
                                    continue
                                cond = r.get("when") if isinstance(r.get("when"), dict) else r
                                if cond.get("default") is True:
                                    continue
                                c_in = cond.get("class_in")
                                matches_cls = True
                                if isinstance(c_in, list) and c_in:
                                    matches_cls = first_val in c_in
                                if not matches_cls:
                                    continue
                                d_in = cond.get("domain_in")
                                if isinstance(d_in, list) and d_in:
                                    if first_domain is None:
                                        for d in d_in:
                                            if isinstance(d, str) and d.strip():
                                                first_domain = d.strip()
                                                break
                                else:
                                    has_non_domain_route = True
                            if not has_non_domain_route and first_domain is not None:
                                sample["domains"] = [first_domain]
                        return eff_pid, "profile_v2", json.dumps(sample, separators=(",", ":"))
        return profile_id, "profile_neutral", None

    if lib_dir is not None:
        cat_file = lib_dir / "catalog.json"
        if cat_file.is_file() and not os.path.islink(cat_file):
            try:
                cat = json.loads(cat_file.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                return profile_id, "profile_neutral", None
            if isinstance(cat, dict):
                schema = cat.get("schema")
                if schema == "agc-catalog/v2" and cat.get("mode") == "skills_only":
                    return profile_id, "skills_only", '{"task_id":"task-slug"}'
                if schema == "agc-catalog/v1":
                    return profile_id, "legacy_v1", '{"task_id":"task-slug","work_class":"development","domains":["development"]}'

    return profile_id, "profile_neutral", None


def render_adapter(
    agent: str,
    *,
    scope: str = "project",
    home_dir: Path | None = None,
    env: dict[str, str] | None = None,
    lib_dir: Path | None = None,
    skill_path: Path | None = None,
    cli_path: Path | None = None,
    profile_id: str | None = None,
    profile_path: Path | None = None,
    directives: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Render minimal deterministic AGC managed Markdown block without copying governance prose."""
    ag = _validate_agent(agent)
    sc = _validate_scope(scope)
    harness = HARNESS_TOKENS[ag]
    home = Path(home_dir) if home_dir is not None else Path.home()
    env_map = dict(env) if env is not None else None
    def_cli, def_skill = _default_cli_and_skill(home, lib_dir=lib_dir, env_map=env_map)
    cli_str = str(cli_path or def_cli)
    skill_str = str(skill_path or def_skill)

    unsupported: list[str] = []
    if directives:
        for item in directives:
            d = str(item).strip()
            if not d:
                continue
            if ag == "codex" and d in {"hydrogen_subagent_tiers", "antigravity_builtin_tools", "antigravity_brain_dir"}:
                unsupported.append(d)
            elif ag == "antigravity" and d in {"codex_agents_override_md", "codex_project_doc_fallback"}:
                unsupported.append(d)

    eff_profile_id, render_mode, example_task_json = _resolve_render_profile_hint(profile_path, lib_dir, profile_id)
    cli_cmd = shlex.quote(cli_str)
    prof_prefix = f" --profile {shlex.quote(str(profile_path))}" if profile_path is not None else ""
    base_cmd = f"{cli_cmd}{prof_prefix}"
    discover_cmd = f"{base_cmd} discover --harness {harness}"
    load_cmd = f"{base_cmd} load --state <snapshot> --harness {harness}"
    if example_task_json is not None:
        resolve_cmd = f"{base_cmd} resolve --harness {harness} --task-json {shlex.quote(example_task_json)}"
    else:
        resolve_cmd = f"{base_cmd} resolve --harness {harness} --task-json '<task-json-per-active-profile>'"

    lines = [
        f"<!-- AGC:BEGIN adapter={ag} scope={sc} rev=v1 -->",
        "## Agent Governance Core (AGC)",
        "",
        f"- **Harness:** `{harness}` (`{ag}`)",
        f"- **Shared Integration Skill (Read-Only SSOT):** `{skill_str}`",
        f"- **AGC CLI:** `{cli_str}`",
    ]
    if eff_profile_id:
        lines.append(f"- **Governance Profile:** `{eff_profile_id}`")
    if profile_path is not None:
        lines.append(f"- **Profile File:** `{profile_path}`")
    lines.extend([
        "",
        "For substantive tasks, scope/domain shifts, or recovery after context loss:",
        f"1. Read `{skill_str}` first and follow its task-input, on-demand discovery, proportionate `--save`, and recovery rules (preserve SSOT; never duplicate governance rules here).",
        f"2. Invoke `{base_cmd}` with `--harness {harness}` as directed by the Integration Skill:",
        f"   - Resolve: `{resolve_cmd}`",
        f"   - Discover (on demand): `{discover_cmd}`",
        f"   - Recover / handoff: `{load_cmd}`",
        "3. Follow the resolved Profile, Workflow, Skills, and required Policy Docs directly from their canonical paths.",
        "4. Simple Q&A / trivial micro-tasks do not require workflow invocation. Advisory AGC outputs are never authorization or Review PASS; native sandbox/permission settings remain unchanged.",
        "<!-- AGC:END -->",
    ])
    block = "\n".join(lines)
    return {
        "status": "OK",
        "is_authorization_or_pass": False,
        "agent": ag,
        "harness_token": harness,
        "scope": sc,
        "render_mode": render_mode,
        "commands": {
            "resolve": resolve_cmd,
            "discover": discover_cmd,
            "load": load_cmd,
        },
        "block": block,
        "block_sha256": _sha256_text(block),
        "byte_size": len(block.encode("utf-8")),
        "unsupported_directives": unsupported,
    }


def _parse_attrs(attr_str: str) -> dict[str, str]:
    return {k: v for k, v in _ATTR_RE.findall(attr_str or "")}


def _find_managed_span(text: str, expected_agent: str) -> tuple[int, int] | None:
    """Locate single well-formed AGC managed block span `(start, end)` or fail closed."""
    begins = list(_BEGIN_RE.finditer(text))
    ends = list(_END_RE.finditer(text))
    if not begins and not ends:
        return None
    if len(begins) != 1 or len(ends) != 1:
        raise AgcBlockedError(
            "MALFORMED_MANAGED_BLOCK",
            detail=f"Expected single AGC:BEGIN/AGC:END pair, found {len(begins)} BEGIN and {len(ends)} END markers.",
        )
    b, e = begins[0], ends[0]
    if e.start() <= b.end():
        raise AgcBlockedError("MALFORMED_MANAGED_BLOCK", detail="AGC:END precedes AGC:BEGIN.")
    attrs = _parse_attrs(b.group("attrs"))
    block_agent = attrs.get("adapter")
    if block_agent and block_agent != expected_agent:
        if block_agent in SUPPORTED_ADAPTERS:
            raise AgcBlockedError(
                "FOREIGN_ADAPTER_BLOCK",
                expected_agent=expected_agent,
                block_adapter=block_agent,
                detail=f"Managed block belongs to adapter '{block_agent}', expected '{expected_agent}'.",
            )
        raise AgcBlockedError(
            "MALFORMED_MANAGED_BLOCK",
            detail=f"Managed block belongs to adapter '{block_agent}', expected '{expected_agent}'.",
        )
    return b.start(), e.end()


def _splice_managed_block(existing_text: str | None, block: str, expected_agent: str) -> tuple[str, bool]:
    """Splice `block` cleanly while preserving 100% of unmanaged Markdown."""
    if existing_text is None:
        return block + "\n", True

    has_bom = existing_text.startswith("\ufeff")
    body = existing_text[1:] if has_bom else existing_text
    newline = "\r\n" if "\r\n" in body else "\n"
    normalized_body = body.replace("\r\n", "\n")

    span = _find_managed_span(normalized_body, expected_agent)
    if span is None:
        if not normalized_body.strip():
            new_norm = block + "\n"
        else:
            sep = "" if normalized_body.endswith("\n\n") else ("\n" if normalized_body.endswith("\n") else "\n\n")
            new_norm = normalized_body + sep + block + "\n"
        is_first = True
    else:
        start, end = span
        new_norm = normalized_body[:start] + block + normalized_body[end:]
        if not new_norm.endswith("\n"):
            new_norm += "\n"
        is_first = False

    rebuilt = new_norm.replace("\n", newline) if newline == "\r\n" else new_norm
    if has_bom:
        rebuilt = "\ufeff" + rebuilt
    return rebuilt, is_first


def preview_adapter(
    agent: str,
    *,
    scope: str = "project",
    project_dir: Path | None = None,
    home_dir: Path | None = None,
    env: dict[str, str] | None = None,
    lib_dir: Path | None = None,
    skill_path: Path | None = None,
    cli_path: Path | None = None,
    profile_id: str | None = None,
    profile_path: Path | None = None,
    directives: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Preview managed-block diff, conflicts, byte checks, and SHA-256 hashes without mutating disk."""
    loc = locate_adapter(agent, scope=scope, project_dir=project_dir, home_dir=home_dir, env=env)
    ag = loc["agent"]
    sc = loc["scope"]
    target = Path(loc["target_path"])
    tstate = loc["target_state"]
    conflicts = list(loc["conflicts"])

    if any(c.get("code") in {"SYMLINK_TARGET", "UNSAFE_TARGET_PATH"} for c in conflicts):
        raise AgcBlockedError(
            "UNSAFE_TARGET_PATH",
            target_path=str(target),
            conflicts=conflicts,
        )

    rendered = render_adapter(
        ag,
        scope=sc,
        home_dir=home_dir,
        env=env,
        lib_dir=lib_dir,
        skill_path=skill_path,
        cli_path=cli_path,
        profile_id=profile_id,
        profile_path=profile_path,
        directives=directives,
    )

    existed = bool(tstate["exists"])
    if existed:
        try:
            before_bytes = target.read_bytes()
        except OSError as exc:
            raise AgcBlockedError("IO_ERROR", target_path=str(target), detail=str(exc)) from exc
        try:
            before_text = before_bytes.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise AgcBlockedError(
                "MALFORMED_MANAGED_BLOCK",
                target_path=str(target),
                detail=f"Target entry file is not valid UTF-8: {exc}",
            ) from exc
    else:
        before_bytes = b""
        before_text = ""
    before_sha = _sha256_bytes(before_bytes) if existed else None

    after_text, is_first_takeover = _splice_managed_block(before_text if existed else None, rendered["block"], ag)
    after_bytes = after_text.encode("utf-8")
    after_sha = _sha256_bytes(after_bytes)
    projected_bytes = len(after_bytes)
    byte_limit = int(loc["byte_limit"])

    if projected_bytes > byte_limit:
        conflicts = [c for c in conflicts if c.get("code") != "SIZE_LIMIT_EXCEEDED"]
        conflicts.append({
            "code": "SIZE_LIMIT_EXCEEDED",
            "severity": "blocking",
            "projected_bytes": projected_bytes,
            "byte_limit": byte_limit,
            "detail": f"Projected file size ({projected_bytes} bytes) exceeds limit ({byte_limit} bytes).",
        })
    elif ag == "codex":
        projected_effective = int(loc["effective_doc_bytes"]) - int(tstate.get("size_bytes") or 0) + projected_bytes
        if projected_effective > byte_limit and not any(
            c.get("code") == "EFFECTIVE_DOC_CAP_WARNING" for c in conflicts
        ):
            conflicts.append({
                "code": "EFFECTIVE_DOC_CAP_WARNING",
                "severity": "warning",
                "effective_bytes": projected_effective,
                "byte_limit": byte_limit,
                "detail": (
                    f"Projected combined Codex instruction docs ({projected_effective} bytes) "
                    f"exceed project_doc_max_bytes ({byte_limit})."
                ),
                "remediation": "Trim instruction files or raise project_doc_max_bytes manually in config.toml if needed.",
            })

    diff_lines = list(
        difflib.unified_diff(
            before_text.splitlines(keepends=True),
            after_text.splitlines(keepends=True),
            fromfile=f"a/{target.name}" if existed else "/dev/null",
            tofile=f"b/{target.name}",
        )
    )
    return {
        "status": "PREVIEW",
        "is_authorization_or_pass": False,
        "agent": ag,
        "harness_token": HARNESS_TOKENS[ag],
        "scope": sc,
        "target_path": str(target),
        "existed": existed,
        "is_first_takeover": is_first_takeover,
        "changed": before_bytes != after_bytes,
        "before_sha256": before_sha,
        "after_sha256": after_sha,
        "block_sha256": rendered["block_sha256"],
        "projected_bytes": projected_bytes,
        "byte_limit": byte_limit,
        "conflicts": conflicts,
        "unsupported_directives": rendered["unsupported_directives"],
        "unified_diff": "".join(diff_lines),
        "_before_bytes": before_bytes,
        "_after_bytes": after_bytes,
    }


def public_preview_payload(raw: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in raw.items() if not k.startswith("_")}


def default_backup_root(scope: str, project_dir: Path | None, home: Path, env_map: dict[str, str]) -> Path:
    if scope == "project" and project_dir is not None:
        return Path(project_dir) / ".agc" / "adapter-backups"
    agc_home_env = env_map.get("AGC_HOME")
    base = Path(agc_home_env).expanduser() if (agc_home_env and agc_home_env.strip()) else (home / ".local" / "share" / "agc")
    return base / "adapter-backups"


def deploy_adapter(
    agent: str,
    *,
    scope: str = "project",
    project_dir: Path | None = None,
    home_dir: Path | None = None,
    env: dict[str, str] | None = None,
    lib_dir: Path | None = None,
    skill_path: Path | None = None,
    cli_path: Path | None = None,
    profile_id: str | None = None,
    profile_path: Path | None = None,
    directives: Iterable[str] | None = None,
    confirm: bool = False,
    backup_dir: Path | None = None,
) -> dict[str, Any]:
    """Atomically write managed block after explicit confirmation, conflict guard, and backup."""
    if not confirm:
        raise AgcBlockedError(
            "CONFIRMATION_REQUIRED",
            detail="Explicit confirm=True (--confirm) is required before mutating a native agent instruction entry.",
        )

    home = Path(home_dir) if home_dir is not None else Path.home()
    env_map = dict(env) if env is not None else dict(os.environ)
    proj = Path(project_dir) if project_dir is not None else (Path.cwd() if scope == "project" else None)
    prev = preview_adapter(
        agent,
        scope=scope,
        project_dir=proj,
        home_dir=home,
        env=env_map,
        lib_dir=lib_dir,
        skill_path=skill_path,
        cli_path=cli_path,
        profile_id=profile_id,
        profile_path=profile_path,
        directives=directives,
    )

    blocking = [c for c in prev["conflicts"] if c.get("severity") == "blocking"]
    if blocking:
        raise AgcBlockedError(str(blocking[0].get("code", "ADAPTER_CONFLICT")), conflicts=prev["conflicts"])

    target = Path(prev["target_path"])
    b_root = Path(backup_dir) if backup_dir is not None else default_backup_root(prev["scope"], proj, home, env_map)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    suffix = os.urandom(4).hex()
    backup_id = f"{stamp}-{prev['agent']}-{prev['scope']}-{suffix}"
    b_entry = b_root / backup_id
    b_entry.mkdir(parents=True, exist_ok=True)

    if prev["existed"]:
        _atomic_write_bytes(b_entry / "original.md", prev["_before_bytes"])
    meta = {
        "schema": BACKUP_META_SCHEMA,
        "backup_id": backup_id,
        "agent": prev["agent"],
        "scope": prev["scope"],
        "target_path": prev["target_path"],
        "existed": prev["existed"],
        "before_sha256": prev["before_sha256"],
        "after_sha256": prev["after_sha256"],
        "managed_block_sha256": prev["block_sha256"],
        "created_at_utc": _utc_now_iso(),
    }
    _atomic_write_json(b_entry / "meta.json", meta)
    _atomic_write_bytes(target, prev["_after_bytes"])

    pub = public_preview_payload(prev)
    pub.update({
        "status": "DEPLOYED",
        "backup_id": backup_id,
        "backup_path": str(b_entry),
        "native_configs_untouched": True,
    })
    return pub


def restore_adapter(
    backup_id: str,
    *,
    backup_dir: Path,
    force: bool = False,
) -> dict[str, Any]:
    """Restore an instruction entry from an atomic backup snapshot, guarding post-deploy edits."""
    bid = (backup_id or "").strip()
    if not bid or "/" in bid or "\\" in bid or ".." in bid or "\x00" in bid:
        raise AgcBlockedError("PATH_TRAVERSAL_BLOCKED", detail="Unsafe backup_id.")

    root = Path(backup_dir)
    b_entry = root / bid
    meta_path = b_entry / "meta.json"
    if not meta_path.is_file():
        raise AgcBlockedError("MISSING_BACKUP", backup_id=bid, backup_dir=str(root))
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise AgcBlockedError("CORRUPT_BACKUP", backup_id=bid, detail=str(exc)) from exc
    if not isinstance(meta, dict) or meta.get("schema") != BACKUP_META_SCHEMA or not isinstance(meta.get("target_path"), str):
        raise AgcBlockedError("CORRUPT_BACKUP", backup_id=bid, detail="Invalid backup meta.json schema.")

    target = Path(meta["target_path"])
    tstate = _inspect_lstat(target)
    if tstate["kind"] in {"symlink_valid", "symlink_broken", "dir", "special"}:
        raise AgcBlockedError("UNSAFE_TARGET_PATH", target_path=str(target), kind=tstate["kind"])

    expected_after = meta.get("after_sha256")
    current_sha = tstate.get("sha256") if tstate["exists"] else None
    if current_sha != expected_after and not force:
        raise AgcBlockedError(
            "POST_DEPLOY_MODIFIED",
            target_path=str(target),
            expected_after_sha256=expected_after,
            actual_sha256=current_sha,
            detail="Target file changed after deploy; re-run with --force only after inspecting local edits.",
        )

    existed = bool(meta.get("existed"))
    if existed:
        orig_file = b_entry / "original.md"
        if not orig_file.is_file():
            raise AgcBlockedError("CORRUPT_BACKUP", backup_id=bid, detail="Missing original.md payload.")
        orig_bytes = orig_file.read_bytes()
        expected_before = meta.get("before_sha256")
        if expected_before and _sha256_bytes(orig_bytes) != expected_before:
            raise AgcBlockedError("CORRUPT_BACKUP", backup_id=bid, detail="original.md checksum mismatch.")
        _atomic_write_bytes(target, orig_bytes)
        action = "restored_original"
    else:
        if target.exists() and not os.path.islink(target):
            try:
                target.unlink()
            except OSError as exc:
                raise AgcBlockedError("IO_ERROR", target_path=str(target), detail=str(exc)) from exc
        action = "removed_created_entry"

    return {
        "status": "RESTORED",
        "is_authorization_or_pass": False,
        "backup_id": bid,
        "action": action,
        "target_path": str(target),
        "forced": bool(force),
        "restored_at_utc": _utc_now_iso(),
    }


def default_verification_path(
    scope: str,
    project_dir: Path | None,
    lib_dir: Path | None,
    home: Path,
    env_map: dict[str, str],
) -> Path:
    if scope == "project" and project_dir is not None:
        return Path(project_dir) / ".agc" / "agent-verifications.json"
    agc_home_env = (env_map.get("AGC_HOME") or "").strip()
    if agc_home_env:
        return Path(agc_home_env).expanduser() / "agent-verifications.json"
    if lib_dir is not None:
        return lib_dir.parent / "agent-verifications.json"
    return home / ".local" / "share" / "agc" / "agent-verifications.json"


def load_verifications_store(path: Path | None) -> dict[str, Any]:
    if path is None or not path.is_file():
        return {"schema": VERIFICATION_SCHEMA, "is_authorization_or_pass": False, "records": {}}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"schema": VERIFICATION_SCHEMA, "is_authorization_or_pass": False, "records": {}}
    if not isinstance(raw, dict) or not isinstance(raw.get("records"), dict):
        return {"schema": VERIFICATION_SCHEMA, "is_authorization_or_pass": False, "records": {}}
    return raw


def _resolve_release_target(home: Path, lib_dir: Path | None, env_map: dict[str, str]) -> str | None:
    agc_home_env = (env_map.get("AGC_HOME") or "").strip()
    agc_home = (
        Path(agc_home_env).expanduser()
        if agc_home_env
        else (lib_dir.parent if lib_dir is not None else home / ".local" / "share" / "agc")
    )
    current_link = agc_home / "current"
    try:
        if current_link.exists():
            return str(current_link.resolve())
    except OSError:
        return None
    return None


def _entry_mentions_agc(entry_path: Path, *, allow_valid_symlink: bool = False) -> bool:
    if os.path.islink(entry_path):
        if not allow_valid_symlink or not entry_path.exists():
            return False
        try:
            read_target = entry_path.resolve()
        except OSError:
            return False
    else:
        read_target = entry_path
    if not read_target.is_file():
        return False
    try:
        text = read_target.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False
    return ("agc-integration" in text) or ("agc_core" in text) or ("/.local/bin/agc" in text) or ("AGC:BEGIN" in text)


def check_entry_wiring(
    entry_path: Path, expected_agent: str, *, allow_valid_symlink: bool = False
) -> tuple[bool, str | None]:
    """Return `(agc_wired, wiring_error_reason)` for `entry_path`."""
    if os.path.islink(entry_path):
        if not allow_valid_symlink or not entry_path.exists():
            return False, None
        try:
            read_target = entry_path.resolve()
        except OSError:
            return False, "IO_ERROR"
    else:
        read_target = entry_path
    if not read_target.is_file():
        return False, None
    try:
        raw = read_target.read_text(encoding="utf-8", errors="strict")
    except OSError:
        return False, "IO_ERROR"
    except UnicodeDecodeError:
        return False, "MALFORMED_MANAGED_BLOCK"

    body = raw[1:] if raw.startswith("\ufeff") else raw
    norm = body.replace("\r\n", "\n")
    if "AGC:BEGIN" in norm or "AGC:END" in norm:
        try:
            span = _find_managed_span(norm, expected_agent)
        except AgcBlockedError as exc:
            return False, exc.reason
        if span is not None:
            return True, None
    return _entry_mentions_agc(read_target, allow_valid_symlink=allow_valid_symlink), None


def evaluate_agent_status(
    *,
    installed: bool,
    binary_present_not_executable: bool,
    binary_version: str | None,
    entry_state: dict[str, Any],
    agc_wired: bool,
    wiring_error: str | None,
    wired_deps_ok: bool,
    conflicts: list[dict[str, Any]],
    active_record: dict[str, Any] | None,
    historical_verified: bool,
    live_cli_path: Path,
    live_skill_sha256: str | None,
    cli_exists: bool = True,
    cli_executable: bool = True,
    live_binary_path: str | None = None,
    live_target_path: str | None = None,
    live_scope: str | None = None,
    live_cli_sha256: str | None = None,
    live_cli_resolved_path: str | None = None,
    live_skill_path: Path | None = None,
    live_release_target: str | None = None,
) -> tuple[str, list[str]]:
    """Evaluate honest multi-state Agent Diagnostics status and concrete drift reasons."""
    reasons: list[str] = []
    kind = entry_state.get("kind")
    entry_present = bool(entry_state.get("exists"))

    if wiring_error:
        reasons.append(wiring_error)
        return "incompatible_or_unknown", reasons
    if kind in {"symlink_broken", "dir", "special", "error"} or binary_present_not_executable:
        if binary_present_not_executable:
            reasons.append("BINARY_NOT_EXECUTABLE")
        if kind in {"symlink_broken", "dir", "special", "error"}:
            reasons.append(f"ENTRY_{str(kind).upper()}")
        return "incompatible_or_unknown", reasons

    if not installed and not entry_present:
        return "not_installed", reasons
    if not installed and entry_present:
        if agc_wired or active_record is not None:
            reasons.append("BINARY_MISSING")
            return "drifted", reasons
        return "not_installed", reasons

    # `installed` is True from here onward.
    if not entry_present or (entry_present and not agc_wired):
        if active_record is not None:
            reasons.append("AGC_ENTRY_REMOVED_OR_UNWIRED")
            return "drifted", reasons
        return "detected", reasons

    # Both `installed` and `agc_wired` are True.
    if not wired_deps_ok:
        if cli_exists and not cli_executable:
            reasons.append("CLI_NOT_EXECUTABLE")
        if (not cli_exists) or (live_skill_sha256 is None):
            reasons.append("MISSING_CLI_OR_INTEGRATION_SKILL")
        if not reasons:
            reasons.append("MISSING_CLI_OR_INTEGRATION_SKILL")
    for conflict in conflicts:
        code = str(conflict.get("code") or "CONFLICT")
        if conflict.get("severity") == "blocking" or code in {"SIZE_LIMIT_EXCEEDED", "EFFECTIVE_DOC_CAP_WARNING"}:
            reasons.append(code)
    if reasons:
        return "drifted", reasons

    live_entry_sha = entry_state.get("sha256")
    if isinstance(active_record, dict) and active_record:
        if active_record.get("entry_sha256") != live_entry_sha:
            reasons.append("ENTRY_SHA256_MISMATCH")
            return "drifted", reasons
        if live_target_path is not None and active_record.get("target_path") != live_target_path:
            reasons.append("TARGET_PATH_CHANGED")
            return "drifted", reasons
        if live_scope is not None and active_record.get("scope") != live_scope:
            reasons.append("SCOPE_MISMATCH")
            return "drifted", reasons

        stale_reasons: list[str] = []
        for req_k in ("target_path", "binary_path", "cli_sha256", "integration_skill_path"):
            val = active_record.get(req_k)
            if not isinstance(val, str) or not val.strip():
                stale_reasons.append("INCOMPLETE_ATTESTATION_BINDING")
                break
        if live_binary_path is not None and active_record.get("binary_path") != live_binary_path:
            stale_reasons.append("BINARY_PATH_CHANGED")
        if active_record.get("binary_version") != binary_version:
            stale_reasons.append("BINARY_VERSION_CHANGED")
        if active_record.get("cli_path") != str(live_cli_path):
            stale_reasons.append("CLI_PATH_CHANGED")
        if (
            live_cli_resolved_path is not None
            and active_record.get("cli_resolved_path")
            and active_record.get("cli_resolved_path") != live_cli_resolved_path
        ):
            stale_reasons.append("CLI_TARGET_CHANGED")
        if live_cli_sha256 is not None and active_record.get("cli_sha256") != live_cli_sha256:
            stale_reasons.append("CLI_SHA256_CHANGED")
        if live_skill_path is not None and active_record.get("integration_skill_path") != str(live_skill_path):
            stale_reasons.append("INTEGRATION_SKILL_PATH_CHANGED")
        if active_record.get("integration_skill_sha256") != live_skill_sha256:
            stale_reasons.append("INTEGRATION_SKILL_SHA256_CHANGED")
        if (
            live_release_target is not None
            and active_record.get("release_target") is not None
            and active_record.get("release_target") != live_release_target
        ):
            stale_reasons.append("RELEASE_TARGET_CHANGED")
        if stale_reasons:
            return "historically_verified", stale_reasons

        rec_level = active_record.get("verification_level")
        rec_ev = active_record.get("evidence_ref")
        if rec_level == "live_execution" and isinstance(rec_ev, str) and rec_ev.strip():
            return "currently_verified", []
        return "wiring_verified", []

    if historical_verified:
        return "historically_verified", ["MANIFEST_ONLY_HISTORICAL_ATTESTATION"]
    return "configured", []


def verify_adapter(
    agent: str,
    *,
    scope: str | None = None,
    project_dir: Path | None = None,
    home_dir: Path | None = None,
    env: dict[str, str] | None = None,
    lib_dir: Path | None = None,
    manifest: dict[str, Any] | None = None,
    manifest_path: Path | None = None,
    verification_file: Path | None = None,
    cli_path: Path | None = None,
    skill_path: Path | None = None,
    record: bool = False,
    confirm: bool = False,
    verification_level: str = "static_wiring",
    evidence_ref: str | None = None,
    which_fn: Callable[[str], str | None] | None = None,
    version_fn: Callable[[str], str | None] | None = None,
    is_executable_fn: Callable[[str], bool] | None = None,
) -> dict[str, Any]:
    """Verify current wiring & attestation status without conflating static wiring with live runs."""
    ag = _validate_agent(agent)
    home = Path(home_dir) if home_dir is not None else Path.home()
    env_map = dict(env) if env is not None else dict(os.environ)
    proj = Path(project_dir) if project_dir is not None else None
    sc = _validate_scope(scope, proj)

    vlevel = (verification_level or "").strip().lower()
    if vlevel not in VERIFICATION_LEVELS:
        raise AgcBlockedError(
            "INVALID_VERIFICATION_LEVEL",
            verification_level=verification_level,
            allowed=sorted(VERIFICATION_LEVELS),
        )
    if record and not confirm:
        raise AgcBlockedError(
            "CONFIRMATION_REQUIRED",
            detail="Recording agent verification attestation requires confirm=True (--confirm).",
        )
    if record and vlevel == "live_execution" and not (isinstance(evidence_ref, str) and evidence_ref.strip()):
        raise AgcBlockedError(
            "EVIDENCE_REF_REQUIRED",
            detail="Live execution attestation requires --evidence-ref pointing to recorded execution evidence.",
        )

    is_exec = is_executable_fn if is_executable_fn is not None else is_executable_file
    det = detect_adapter(
        ag,
        home_dir=home,
        env=env_map,
        which_fn=which_fn,
        version_fn=version_fn,
        is_executable_fn=is_exec,
    )
    loc = locate_adapter(ag, scope=sc, project_dir=proj, home_dir=home, env=env_map)

    def_cli, def_skill = _default_cli_and_skill(home, lib_dir=lib_dir, env_map=env_map, which_fn=which_fn)
    eff_cli = Path(cli_path) if cli_path is not None else def_cli
    eff_skill = Path(skill_path) if skill_path is not None else def_skill
    cli_exists = eff_cli.exists()
    cli_executable = bool(cli_exists and is_exec(str(eff_cli)))
    live_cli_resolved: str | None = None
    live_cli_sha: str | None = None
    if cli_executable:
        try:
            resolved_cli = eff_cli.resolve()
            live_cli_resolved = str(resolved_cli)
            live_cli_sha = sha256_file(resolved_cli)
        except OSError:
            cli_executable = False
            live_cli_resolved = None
            live_cli_sha = None
    skill_exists = eff_skill.is_file() and not os.path.islink(eff_skill)
    wired_deps_ok = cli_executable and skill_exists
    live_skill_sha = sha256_file(eff_skill) if skill_exists else None
    live_release_target = _resolve_release_target(home, lib_dir, env_map)

    target = Path(loc["target_path"])
    tstate = loc["target_state"]
    agc_wired, wiring_error = check_entry_wiring(target, ag, allow_valid_symlink=True)

    conflicts: list[dict[str, Any]] = []
    for raw_c in loc["conflicts"]:
        c = dict(raw_c)
        if c.get("code") == "SYMLINK_TARGET" and tstate.get("kind") == "symlink_valid" and agc_wired:
            c["severity"] = "info"
            c["deploy_blocked"] = True
        conflicts.append(c)

    size_bytes = int(tstate.get("size_bytes") or 0)
    if tstate.get("exists") and ag == "antigravity" and size_bytes > int(loc["byte_limit"]):
        conflicts.append({
            "code": "SIZE_LIMIT_EXCEEDED",
            "severity": "blocking",
            "size_bytes": size_bytes,
            "byte_limit": loc["byte_limit"],
        })

    if manifest is None and manifest_path is not None and manifest_path.is_file():
        try:
            loaded_m = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(loaded_m, dict):
                manifest = loaded_m
        except (OSError, json.JSONDecodeError):
            manifest = None

    historical_verified = False
    if isinstance(manifest, dict):
        if ag == "antigravity":
            regs = manifest.get("native_skill_registrations")
            if isinstance(regs, dict) and any(
                isinstance(v, dict) and v.get("mode") for v in regs.values()
            ):
                historical_verified = True
        ver_list = manifest.get("verified_agents")
        if isinstance(ver_list, list) and ag in ver_list:
            historical_verified = True

    ver_path = Path(verification_file) if verification_file is not None else default_verification_path(
        sc, proj, lib_dir, home, env_map
    )
    store = load_verifications_store(ver_path)
    rec_key = f"{ag}:{sc}"
    active_rec = store.get("records", {}).get(rec_key)
    if not isinstance(active_rec, dict):
        active_rec = None

    if record:
        prereq_issues: list[str] = []
        if not det["installed"]:
            prereq_issues.append("BINARY_NOT_INSTALLED")
        if wiring_error:
            prereq_issues.append(wiring_error)
        if not agc_wired:
            prereq_issues.append("ENTRY_NOT_AGC_WIRED")
        if cli_exists and not cli_executable:
            prereq_issues.append("CLI_NOT_EXECUTABLE")
        if (not cli_exists) or (not skill_exists):
            prereq_issues.append("MISSING_CLI_OR_INTEGRATION_SKILL")
        if any(c.get("severity") == "blocking" for c in conflicts):
            prereq_issues.extend(str(c.get("code")) for c in conflicts if c.get("severity") == "blocking")
        if prereq_issues:
            raise AgcBlockedError(
                "VERIFICATION_PREREQUISITES_UNMET",
                agent=ag,
                scope=sc,
                reasons=prereq_issues,
            )
        new_rec = {
            "agent": ag,
            "scope": sc,
            "target_path": str(target),
            "binary_path": det["binary_path"],
            "binary_version": det["version"],
            "entry_sha256": tstate.get("sha256"),
            "cli_path": str(eff_cli),
            "cli_resolved_path": live_cli_resolved,
            "cli_sha256": live_cli_sha,
            "integration_skill_path": str(eff_skill),
            "integration_skill_sha256": live_skill_sha,
            "release_target": live_release_target,
            "verification_level": vlevel,
            "evidence_ref": evidence_ref.strip() if isinstance(evidence_ref, str) and evidence_ref.strip() else None,
            "live_execution_verified": vlevel == "live_execution",
            "recorded_at_utc": _utc_now_iso(),
        }
        records = dict(store.get("records") or {})
        records[rec_key] = new_rec
        store["schema"] = VERIFICATION_SCHEMA
        store["is_authorization_or_pass"] = False
        store["records"] = records
        _atomic_write_json(ver_path, store)
        active_rec = new_rec

    status, drift_reasons = evaluate_agent_status(
        installed=det["installed"],
        binary_present_not_executable=det["binary_present_not_executable"],
        binary_version=det["version"],
        entry_state=tstate,
        agc_wired=agc_wired,
        wiring_error=wiring_error,
        wired_deps_ok=wired_deps_ok,
        conflicts=conflicts,
        active_record=active_rec,
        historical_verified=historical_verified,
        live_cli_path=eff_cli,
        live_skill_sha256=live_skill_sha,
        cli_exists=cli_exists,
        cli_executable=cli_executable,
        live_binary_path=det["binary_path"],
        live_target_path=str(target),
        live_scope=sc,
        live_cli_sha256=live_cli_sha,
        live_cli_resolved_path=live_cli_resolved,
        live_skill_path=eff_skill,
        live_release_target=live_release_target,
    )

    out_level = (
        "live_execution"
        if status == "currently_verified"
        else ("static_wiring" if status == "wiring_verified" else ("historical" if status == "historically_verified" else "none"))
    )
    out_evidence_ref = (
        active_rec.get("evidence_ref")
        if isinstance(active_rec, dict) and status == "currently_verified"
        else None
    )

    return {
        "status": status,
        "is_authorization_or_pass": False,
        "agent": ag,
        "harness_token": HARNESS_TOKENS[ag],
        "scope": sc,
        "installed": det["installed"],
        "binary_path": det["binary_path"],
        "version": det["version"],
        "entry_present": bool(tstate.get("exists")),
        "agc_wired": agc_wired,
        "target_path": str(target),
        "target_state": tstate,
        "cli_path": str(eff_cli),
        "cli_exists": cli_exists,
        "cli_executable": cli_executable,
        "cli_sha256": live_cli_sha,
        "release_target": live_release_target,
        "integration_skill_path": str(eff_skill),
        "integration_skill_exists": skill_exists,
        "integration_skill_sha256": live_skill_sha,
        "verification_level": out_level,
        "live_execution_verified": status == "currently_verified",
        "evidence_ref": out_evidence_ref,
        "drift_reasons": drift_reasons,
        "conflicts": conflicts,
        "verification_file": str(ver_path),
        "verification_evidence": {
            "source": "agent-verifications.json" if active_rec else ("manifest" if historical_verified else None),
            "record_key": rec_key,
            "recorded": active_rec,
            "historical_manifest_flag": historical_verified,
        },
        "recorded_now": bool(record),
        "note": ADVISORY_NOTE,
    }


def filter_independent_reviewers(
    candidates: list[dict[str, Any]],
    author_families: Iterable[str],
) -> dict[str, Any]:
    """Filter candidate Reviewers so no substantial author's model family can self-review."""
    excluded_families = sorted({str(f).strip().lower() for f in author_families if str(f).strip()})
    excluded_set = set(excluded_families)

    eligible: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for item in candidates:
        if not isinstance(item, dict):
            rejected.append({
                "raw_type": type(item).__name__,
                "exclusion_reason": "INVALID_CANDIDATE",
            })
            continue
        raw_family = item.get("family") or item.get("model_family") or item.get("provider_family")
        fam = str(raw_family).strip().lower() if isinstance(raw_family, str) and raw_family.strip() else ""
        copy_item = dict(item)
        if not fam:
            copy_item["exclusion_reason"] = "UNKNOWN_MODEL_FAMILY"
            rejected.append(copy_item)
        elif fam in excluded_set:
            copy_item["exclusion_reason"] = "AUTHOR_MODEL_FAMILY_CONFLICT"
            rejected.append(copy_item)
        else:
            eligible.append(copy_item)

    return {
        "status": "OK",
        "is_authorization_or_pass": False,
        "author_families": excluded_families,
        "eligible": eligible,
        "excluded": rejected,
    }
