#!/usr/bin/env python3
"""Minimal experimental Agent-to-AGC resolution CLI (stdlib only; hardened EXP-MIN-02).

Frontmatter subset limitation: parses ONLY `---`-fenced top-level `key: value`,
exact single-line `[a, b]` lists (without inner brackets), and 2-space `  - item`
lists attached to an empty-value key. This is intentionally NOT a full YAML parser.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from typing import Any

WORK_CLASSES = frozenset({"development", "non-development", "mixed"})
WF_KINDS = frozenset({"domain-workflow", "default-workflow"})
ADVISORY_NOTE = "Advisory resolution snapshot only; NOT independent authorization or Review PASS."
STATE_SCHEMA = "agc-exp-state/v2"


class AgcBlockedError(Exception):
    """Fail-closed operational block with structured reason and exit code."""

    def __init__(self, reason: str, code: int = 1, **extra: Any) -> None:
        super().__init__(reason)
        self.reason = reason
        self.code = code
        self.extra = extra


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _emit(payload: dict[str, Any], code: int) -> int:
    print(json.dumps(payload, indent=2))
    return code


def _parse_frontmatter(path: Path) -> dict[str, Any]:
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    meta: dict[str, Any] = {}
    list_key: str | None = None
    for line in lines[1:]:
        if line.strip() == "---":
            return meta
        if line.startswith("  - ") and list_key:
            meta.setdefault(list_key, []).append(line[4:].strip())
        elif ":" in line and not line.startswith(" "):
            k, v = (s.strip() for s in line.split(":", 1))
            if v == "":
                meta[k], list_key = [], k
            elif v.startswith("[") and v.endswith("]") and "[" not in v[1:-1] and "]" not in v[1:-1]:
                meta[k], list_key = [x.strip() for x in v[1:-1].split(",") if x.strip()], None
            else:
                meta[k], list_key = v, None
    return {}


def _as_str_list(val: Any) -> list[str]:
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()]
    return [str(val).strip()] if isinstance(val, str) and val.strip() else []


def _resolve_safe_path(root: Path, rel_path: str) -> Path:
    if not isinstance(rel_path, str) or not rel_path.strip() or rel_path != rel_path.strip():
        raise AgcBlockedError("PATH_TRAVERSAL_BLOCKED", detail="Empty or whitespace-padded relative path.")
    rel = Path(rel_path)
    if rel.is_absolute() or ".." in rel.parts:
        raise AgcBlockedError("PATH_TRAVERSAL_BLOCKED", rel_path=rel_path)
    root_res = root.resolve()
    target = (root_res / rel).resolve()
    if not target.is_relative_to(root_res):
        raise AgcBlockedError("PATH_TRAVERSAL_BLOCKED", rel_path=rel_path)
    return target


def _load_asset_ref(roots: dict[str, Path], source_root: str, rel_path: str) -> Path:
    if source_root not in roots:
        raise AgcBlockedError("UNKNOWN_SOURCE_ROOT", source_root=source_root)
    target = _resolve_safe_path(roots[source_root], rel_path)
    if not target.is_file():
        raise AgcBlockedError("MISSING_CATALOG_ASSET", source_root=source_root, rel_path=rel_path)
    return target


def _register_unique(store: dict[str, dict[str, Any]], entry: dict[str, Any]) -> None:
    if entry["name"] in store:
        raise AgcBlockedError("DUPLICATE_RESOURCE_NAME", name=entry["name"])
    store[entry["name"]] = entry


def _scan_skill_root(roots: dict[str, Path], sr: Any, skills: dict[str, dict[str, Any]]) -> None:
    if not isinstance(sr, dict) or not sr.get("subdir"):
        raise AgcBlockedError("MISSING_OR_INVALID_CATALOG", detail="Invalid skill_roots entry.")
    src = str(sr.get("source_root", "library"))
    if src not in roots:
        raise AgcBlockedError("UNKNOWN_SOURCE_ROOT", source_root=src)
    base = _resolve_safe_path(roots[src], str(sr["subdir"]))
    if not base.is_dir():
        return
    root_res = roots[src].resolve()
    for md in sorted(base.glob("*/SKILL.md")):
        target = _resolve_safe_path(root_res, (Path(str(sr["subdir"])) / md.parent.name / "SKILL.md").as_posix())
        meta = _parse_frontmatter(target)
        if meta.get("kind") in WF_KINDS:
            continue  # Ignore unapproved workflow claims inside skill directories.
        _register_unique(skills, {
            "name": str(meta.get("name") or md.parent.name).strip(),
            "version": str(meta.get("version") or "unpinned").strip(),
            "source_root": src,
            "rel_path": target.relative_to(root_res).as_posix(),
            "path": str(target),
            "sha256": _sha256(target),
        })


def _load_catalog(lib_dir: Path, roots: dict[str, Path]) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    cat_path = _resolve_safe_path(lib_dir, "catalog.json")
    if not cat_path.is_file():
        raise AgcBlockedError("MISSING_OR_INVALID_CATALOG", detail="catalog.json not found.")
    try:
        cat = json.loads(cat_path.read_text(encoding="utf-8"))
        if not isinstance(cat, dict) or not isinstance(cat.get("workflows"), list):
            raise ValueError("catalog.json must be an object with a workflows list.")
    except (json.JSONDecodeError, ValueError) as exc:
        raise AgcBlockedError("MISSING_OR_INVALID_CATALOG", detail=str(exc)) from exc

    workflows: dict[str, dict[str, Any]] = {}
    for wf in cat["workflows"]:
        if not isinstance(wf, dict) or not wf.get("name") or not wf.get("rel_path") or wf.get("kind") not in WF_KINDS:
            raise AgcBlockedError("MISSING_OR_INVALID_CATALOG", detail="Invalid workflow catalog entry.")
        src = str(wf.get("source_root", "library"))
        target = _load_asset_ref(roots, src, str(wf["rel_path"]))
        meta = _parse_frontmatter(target)
        _register_unique(workflows, {
            "name": str(wf["name"]).strip(),
            "version": str(wf.get("version") or meta.get("version") or "unpinned").strip(),
            "kind": str(wf["kind"]),
            "domains": _as_str_list(wf.get("domains")),
            "work_classes": _as_str_list(wf.get("work_classes")),
            "required_skills": _as_str_list(wf.get("required_skills")),
            "source_root": src,
            "rel_path": str(wf["rel_path"]),
            "path": str(target),
            "sha256": _sha256(target),
        })

    skills: dict[str, dict[str, Any]] = {}
    for sk in cat.get("skills", []) or []:
        if not isinstance(sk, dict) or not sk.get("name") or not sk.get("rel_path"):
            raise AgcBlockedError("MISSING_OR_INVALID_CATALOG", detail="Invalid skill catalog entry.")
        src = str(sk.get("source_root", "library"))
        target = _load_asset_ref(roots, src, str(sk["rel_path"]))
        meta = _parse_frontmatter(target)
        if sk.get("kind") in WF_KINDS or meta.get("kind") in WF_KINDS:
            raise AgcBlockedError("UNAPPROVED_WORKFLOW_IN_SKILLS", name=str(sk["name"]))
        _register_unique(skills, {
            "name": str(sk["name"]).strip(),
            "version": str(sk.get("version") or meta.get("version") or "unpinned").strip(),
            "source_root": src,
            "rel_path": str(sk["rel_path"]),
            "path": str(target),
            "sha256": _sha256(target),
        })

    for sr in cat.get("skill_roots", []) or []:
        _scan_skill_root(roots, sr, skills)
    return workflows, skills


def _asset_ref(item: dict[str, Any]) -> dict[str, str]:
    return {k: item[k] for k in ("name", "version", "source_root", "rel_path", "path", "sha256")}


def _validate_task(raw: Any) -> tuple[str, str, list[str]]:
    if not isinstance(raw, dict):
        raise ValueError("Task input must be a JSON object.")
    tid, wc, doms = raw.get("task_id"), raw.get("work_class"), raw.get("domains")
    if not isinstance(tid, str) or not tid.strip():
        raise ValueError("Field 'task_id' must be a non-empty string.")
    if not isinstance(wc, str) or wc not in WORK_CLASSES:
        raise ValueError(f"Field 'work_class' must be one of {sorted(WORK_CLASSES)}.")
    if not isinstance(doms, list) or not doms or any(
        not isinstance(d, str) or not d.strip() or d != d.strip().lower() for d in doms
    ):
        raise ValueError("Field 'domains' must be a non-empty list of lowercase strings.")
    return tid.strip(), wc, list(dict.fromkeys(doms))


def cmd_resolve(lib_dir: Path, roots: dict[str, Path], raw_json: str, save_path: Path | None) -> int:
    try:
        tid, wc, doms = _validate_task(json.loads(raw_json))
    except (json.JSONDecodeError, ValueError) as exc:
        return _emit({"status": "ERROR", "reason": "INVALID_TASK_INPUT", "detail": str(exc)}, 2)

    workflows, skills = _load_catalog(lib_dir, roots)
    matched: dict[str, dict[str, Any]] = {}
    fallback_used = False

    if wc in {"development", "mixed"}:
        dev_wf = workflows.get("development-workflow")
        if not dev_wf or wc not in dev_wf["work_classes"]:
            return _emit({"status": "BLOCKED", "reason": "MISSING_REQUIRED_WORKFLOW", "missing": "development-workflow"}, 1)
        matched["development-workflow"] = dev_wf

    for wf in workflows.values():
        if wf["kind"] == "domain-workflow" and wc in wf["work_classes"] and set(doms) & set(wf["domains"]):
            matched[wf["name"]] = wf

    if wc == "non-development" and not matched:
        default_wf = workflows.get("default-workflow")
        if not default_wf or "non-development" not in default_wf["work_classes"]:
            return _emit({"status": "BLOCKED", "reason": "MISSING_REQUIRED_WORKFLOW", "missing": "default-workflow"}, 1)
        matched["default-workflow"] = default_wf
        fallback_used = True

    req_names = sorted({sk for wf in matched.values() for sk in wf["required_skills"]})
    missing_skills = [sk for sk in req_names if sk not in skills]
    if missing_skills:
        return _emit({"status": "BLOCKED", "reason": "MISSING_REQUIRED_SKILL", "missing": missing_skills}, 1)

    res = {
        "status": "RESOLVED",
        "task_id": tid,
        "work_class": wc,
        "domains": doms,
        "fallback_used": fallback_used,
        "is_authorization_or_pass": False,
        "workflows": [_asset_ref(matched[k]) for k in sorted(matched)],
        "required_skills": [_asset_ref(skills[k]) for k in req_names],
    }
    if save_path:
        snap = {
            "schema": STATE_SCHEMA,
            **{k: res[k] for k in ("task_id", "work_class", "domains", "workflows", "required_skills")},
            "saved_utc": datetime.now(timezone.utc).isoformat(),
            "note": ADVISORY_NOTE,
        }
        save_path.parent.mkdir(parents=True, exist_ok=True)
        save_path.write_text(json.dumps(snap, indent=2) + "\n", encoding="utf-8")
    return _emit(res, 0)


def _verify_saved_ref(roots: dict[str, Path], ref: Any) -> tuple[bool, dict[str, str] | None]:
    if not isinstance(ref, dict) or not all(isinstance(ref.get(k), str) and ref[k] for k in ("name", "source_root", "rel_path", "sha256")):
        raise AgcBlockedError("CORRUPT_STATE_FILE", detail="Malformed asset reference.")
    src = ref["source_root"]
    if src not in roots:
        raise AgcBlockedError("UNKNOWN_SOURCE_ROOT", source_root=src)
    target = _resolve_safe_path(roots[src], ref["rel_path"])
    if not target.is_file():
        raise AgcBlockedError("MISSING_REFERENCED_ASSET", rel_path=ref["rel_path"])
    canonical_path = str(target)
    rebound = ref.get("path") != canonical_path
    ref["path"] = canonical_path  # Never trust or echo stored state paths.
    cur_sha = _sha256(target)
    if cur_sha != ref["sha256"]:
        return rebound, {"name": ref["name"], "source_root": src, "rel_path": ref["rel_path"], "expected": ref["sha256"], "actual": cur_sha}
    return rebound, None


def cmd_load(roots: dict[str, Path], state_path: Path) -> int:
    if not state_path.is_file():
        return _emit({"status": "BLOCKED", "reason": "MISSING_STATE_FILE"}, 1)
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if not isinstance(state, dict) or state.get("schema") != STATE_SCHEMA:
            raise ValueError(f"Unsupported or missing state schema (expected {STATE_SCHEMA}).")
        _validate_task(state)
        if not isinstance(state.get("workflows"), list) or not state["workflows"] or not isinstance(state.get("required_skills"), list):
            raise ValueError("Invalid asset reference lists.")
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        return _emit({"status": "BLOCKED", "reason": "CORRUPT_STATE_FILE", "detail": str(exc)}, 1)

    drifted, rebound = [], 0
    for ref in state["workflows"] + state["required_skills"]:
        was_rebound, drift = _verify_saved_ref(roots, ref)
        rebound += int(was_rebound)
        if drift:
            drifted.append(drift)

    return _emit({
        "status": "DRIFTED" if drifted else "LOADED",
        "integrity_ok": not drifted,
        "drifted": drifted,
        "untrusted_paths_rebound": rebound,
        "is_authorization_or_pass": False,
        "state": state,
    }, 3 if drifted else 0)


def _parse_source_roots(lib_dir: Path, root_specs: list[str]) -> dict[str, Path]:
    roots: dict[str, Path] = {"library": lib_dir.resolve()}
    for spec in root_specs:
        alias, sep, raw_path = spec.partition("=")
        alias, raw_path = alias.strip(), raw_path.strip()
        if not sep or not alias or not raw_path or alias == "library":
            raise AgcBlockedError("INVALID_SOURCE_ROOT", spec=spec)
        root_path = Path(raw_path).resolve()
        if not root_path.is_dir():
            raise AgcBlockedError("UNKNOWN_SOURCE_ROOT", source_root=alias)
        roots[alias] = root_path
    return roots


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Minimal hardened AGC resolution CLI.")
    p.add_argument("--library", type=Path, required=True)
    p.add_argument("--source-root", action="append", default=[])
    sub = p.add_subparsers(dest="cmd", required=True)
    p_res = sub.add_parser("resolve")
    p_res.add_argument("--task-json")
    p_res.add_argument("--task-file", type=Path)
    p_res.add_argument("--save", type=Path)
    p_load = sub.add_parser("load")
    p_load.add_argument("--state", type=Path, required=True)
    args = p.parse_args(argv)
    try:
        roots = _parse_source_roots(args.library, args.source_root)
        if args.cmd == "resolve":
            raw = args.task_json if args.task_json is not None else (args.task_file.read_text(encoding="utf-8") if args.task_file else sys.stdin.read())
            return cmd_resolve(args.library.resolve(), roots, raw, args.save)
        return cmd_load(roots, args.state)
    except AgcBlockedError as exc:
        return _emit({"status": "BLOCKED", "reason": exc.reason, **exc.extra}, exc.code)


if __name__ == "__main__":
    raise SystemExit(main())
