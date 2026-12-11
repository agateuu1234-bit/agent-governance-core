#!/usr/bin/env python3
"""Minimal experimental Agent-to-AGC resolution CLI (stdlib only; exploratory)."""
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


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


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
            elif v.startswith("[") and v.endswith("]"):
                meta[k] = [x.strip() for x in v[1:-1].split(",") if x.strip()]
                list_key = None
            else:
                meta[k], list_key = v, None
    return {}


def _as_str_list(val: Any) -> list[str]:
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()]
    return [str(val).strip()] if isinstance(val, str) and val.strip() else []


def _discover(lib_dir: Path, subdir: str, allowed_kinds: set[str] | None = None) -> dict[str, dict[str, Any]]:
    base = lib_dir / subdir
    items: dict[str, dict[str, Any]] = {}
    if not base.is_dir():
        return items
    for md in sorted(base.glob("*/SKILL.md")):
        meta = _parse_frontmatter(md)
        kind = str(meta.get("kind", "")).strip()
        if allowed_kinds and kind not in allowed_kinds:
            continue
        name = str(meta.get("name", md.parent.name)).strip()
        items[name] = {
            "name": name,
            "version": str(meta.get("version", "0.0.0")).strip(),
            "kind": kind,
            "domains": _as_str_list(meta.get("domains")),
            "work_classes": _as_str_list(meta.get("work_classes")),
            "required_skills": _as_str_list(meta.get("required_skills")),
            "rel_path": md.relative_to(lib_dir).as_posix(),
            "path": str(md.resolve()),
            "sha256": _sha256(md),
        }
    return items


def _asset_ref(item: dict[str, Any]) -> dict[str, str]:
    return {k: item[k] for k in ("name", "version", "rel_path", "path", "sha256")}


def _emit(payload: dict[str, Any], code: int) -> int:
    print(json.dumps(payload, indent=2))
    return code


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


def cmd_resolve(lib_dir: Path, raw_json: str, save_path: Path | None) -> int:
    try:
        tid, wc, doms = _validate_task(json.loads(raw_json))
    except (json.JSONDecodeError, ValueError) as exc:
        return _emit({"status": "ERROR", "reason": "INVALID_TASK_INPUT", "detail": str(exc)}, 2)

    workflows = _discover(lib_dir, "workflows", set(WF_KINDS))
    skills = _discover(lib_dir, "skills")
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
        "workflows": [_asset_ref(matched[k]) for k in sorted(matched)],
        "required_skills": [_asset_ref(skills[k]) for k in req_names],
    }
    if save_path:
        snap = {
            "schema": "agc-exp-state/v1",
            **{k: res[k] for k in ("task_id", "work_class", "domains", "workflows", "required_skills")},
            "saved_utc": datetime.now(timezone.utc).isoformat(),
            "note": ADVISORY_NOTE,
        }
        save_path.parent.mkdir(parents=True, exist_ok=True)
        save_path.write_text(json.dumps(snap, indent=2) + "\n", encoding="utf-8")
    return _emit(res, 0)


def cmd_load(lib_dir: Path, state_path: Path) -> int:
    if not state_path.is_file():
        return _emit({"status": "BLOCKED", "reason": "MISSING_STATE_FILE"}, 1)
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if not isinstance(state, dict) or state.get("schema") != "agc-exp-state/v1":
            raise ValueError("Unsupported or missing state schema.")
        _validate_task(state)
        refs = state.get("workflows", []) + state.get("required_skills", [])
        if not isinstance(state.get("workflows"), list) or not state["workflows"] or not isinstance(state.get("required_skills"), list):
            raise ValueError("Invalid asset reference lists.")
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        return _emit({"status": "BLOCKED", "reason": "CORRUPT_STATE_FILE", "detail": str(exc)}, 1)

    lib_root = lib_dir.resolve()
    drifted: list[dict[str, str]] = []
    for ref in refs:
        if not isinstance(ref, dict) or not all(isinstance(ref.get(k), str) and ref[k] for k in ("name", "rel_path", "sha256")):
            return _emit({"status": "BLOCKED", "reason": "CORRUPT_STATE_FILE", "detail": "Malformed asset reference."}, 1)
        target = (lib_root / ref["rel_path"]).resolve()
        if not target.is_relative_to(lib_root) or not target.is_file():
            return _emit({"status": "BLOCKED", "reason": "MISSING_REFERENCED_ASSET", "rel_path": ref["rel_path"]}, 1)
        cur_sha = _sha256(target)
        if cur_sha != ref["sha256"]:
            drifted.append({"name": ref["name"], "rel_path": ref["rel_path"], "expected": ref["sha256"], "actual": cur_sha})
    return _emit({"status": "LOADED", "integrity_ok": not drifted, "drifted": drifted, "is_authorization_or_pass": False, "state": state}, 0)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Minimal experimental AGC resolution CLI.")
    p.add_argument("--library", type=Path, required=True)
    sub = p.add_subparsers(dest="cmd", required=True)
    p_res = sub.add_parser("resolve")
    p_res.add_argument("--task-json")
    p_res.add_argument("--task-file", type=Path)
    p_res.add_argument("--save", type=Path)
    p_load = sub.add_parser("load")
    p_load.add_argument("--state", type=Path, required=True)
    args = p.parse_args(argv)
    if args.cmd == "resolve":
        raw = args.task_json if args.task_json is not None else (args.task_file.read_text(encoding="utf-8") if args.task_file else sys.stdin.read())
        return cmd_resolve(args.library.resolve(), raw, args.save)
    return cmd_load(args.library.resolve(), args.state)


if __name__ == "__main__":
    raise SystemExit(main())
