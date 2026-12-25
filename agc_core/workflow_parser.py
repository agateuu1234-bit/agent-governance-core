"""Deterministic Markdown-to-flowchart parser and library workflow loader."""
from __future__ import annotations

from pathlib import Path
import re
from typing import Any

from .resolver import AgcBlockedError, parse_frontmatter, resolve_safe_path, sha256_file
from .workflow_graph import (
    WORKFLOW_GRAPH_SCHEMA,
    load_workflow_context,
    normalize_workflow_graph,
    read_optional_json,
    validate_workflow_id,
)

_STAGE_RE = re.compile(r"^\s*(\d+)\.\s+(.*)$")
_HEADING_RE = re.compile(r"^\s*(#{2,3})\s+(.+?)\s*$")
_BRANCH_RE = re.compile(r"^\s*(?:[-*]\s*)?(?:on\s+(pass|fail|error|success|reject)|otherwise|else)\s*[:\-]\s*(.+)$", re.I)
_IF_ARROW_RE = re.compile(r"^\s*(?:[-*]\s*)?(?:if|when)\s+(.+?)\s*->\s*(.+)$", re.I)
_DECISION_RE = re.compile(r"^\s*(?:[-*]\s*)?(?:decision|if|when)\s*[:\-]?\s+(.+)$", re.I)
_GATE_RE = re.compile(r"\b(review[\s_-]?gate|independent\s+review|non-?overridable|L[123]\s+(?:plan|pre-?pr|review))\b", re.I)
_LOOP_RE = re.compile(r"\b(loop[\s_-]?back|retry|repeat)\b", re.I)
_MAX_ROUNDS_RE = re.compile(r"\b(?:max(?:_rounds)?\s*[:=]?\s*(\d+)(?:\s*rounds?)?|(\d+)\s*rounds?\s*max)\b", re.I)
_EXIT_COND_RE = re.compile(r"\b(?:exit(?:_condition)?|until)\s*[:=]\s*([^.;\n]+)", re.I)
_BACKTICK_RE = re.compile(r"`([a-zA-Z0-9][a-zA-Z0-9._-]*)`")
_SKILL_DIR_RE = re.compile(r"\bskill\s*:\s*([a-zA-Z0-9][a-zA-Z0-9._-]*)", re.I)
_WF_DIR_RE = re.compile(r"\b(?:sub[-_]?workflow|workflow)\s*:\s*([a-zA-Z0-9][a-zA-Z0-9._-]*)", re.I)
_NON_STAGE_HEADINGS = frozenset({"stages", "steps", "overview", "summary", "notes", "references", "termination"})
_TYPED_BRANCH_KINDS = frozenset({"branch", "fallback", "loop_back", "return"})


def _sref(path_str: str, line: int, sha: str) -> dict[str, Any]:
    return {"file": path_str, "line": line, "end_line": line, "sha256": sha}


def _edge(src: str, dst: str, kind: str, sref: dict[str, Any], **kw: Any) -> dict[str, Any]:
    return {
        "from": src, "to": dst, "kind": kind,
        "condition": kw.get("condition"), "label": kw.get("label"),
        "bounded": bool(kw.get("bounded", False)),
        "max_rounds": kw.get("max_rounds"), "exit_condition": kw.get("exit_condition"),
        "source_ref": sref,
    }


def _node(nid: str, ntype: str, label: str, sref: dict[str, Any], **kw: Any) -> dict[str, Any]:
    return {
        "id": nid, "type": ntype, "role": kw.get("role", "execution"), "label": label,
        "ref_id": kw.get("ref_id"), "max_rounds": kw.get("max_rounds"),
        "exit_condition": kw.get("exit_condition"),
        "non_overridable": bool(kw.get("non_overridable", False)),
        "outcome": kw.get("outcome"), "policy_refs": [], "required_tools": [],
        "required_harnesses": [], "source_ref": sref, "provenance": kw.get("provenance", "explicit"),
    }


def _body_start_line(lines: list[str]) -> int:
    if not lines or lines[0].strip() != "---":
        return 1
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            return idx + 2
    return 1


def _extract_refs(text: str, known_skills: set[str], known_wfs: set[str]) -> tuple[list[str], list[str]]:
    skills = list(dict.fromkeys(m.group(1) for m in _SKILL_DIR_RE.finditer(text)))
    wfs = list(dict.fromkeys(m.group(1) for m in _WF_DIR_RE.finditer(text)))
    for tok in _BACKTICK_RE.findall(text):
        if tok in known_skills and tok not in skills:
            skills.append(tok)
        elif tok in known_wfs and tok not in wfs:
            wfs.append(tok)
    return skills, wfs


def _parse_loop_meta(text: str) -> tuple[int | None, str | None]:
    m_max = _MAX_ROUNDS_RE.search(text)
    max_r = int(m_max.group(1) or m_max.group(2)) if m_max else None
    m_exit = _EXIT_COND_RE.search(text)
    return max_r, (m_exit.group(1).strip() if m_exit else None)


def _is_non_overridable_text(text: str) -> bool:
    low = text.lower()
    return "non-overridable" in low or "non_overridable" in low


def _attach_refs(
    stage_id: str, text: str, sref: dict[str, Any], known_skills: set[str], known_wfs: set[str],
    nodes: list[dict[str, Any]], edges: list[dict[str, Any]], attached_skills: set[str],
) -> None:
    sk_refs, wf_refs = _extract_refs(text, known_skills, known_wfs)
    for sk in sk_refs:
        attached_skills.add(sk)
        nid = f"skill_{sk}"
        if not any(n["id"] == nid for n in nodes):
            nodes.append(_node(nid, "skill_ref", f"Skill: {sk}", sref, role="annotation", ref_id=sk))
        edges.append(_edge(stage_id, nid, "sequence", sref, label="uses"))
    for wf_ref in wf_refs:
        nid = f"subwf_{wf_ref}"
        if not any(n["id"] == nid for n in nodes):
            nodes.append(_node(nid, "sub_workflow", f"Workflow: {wf_ref}", sref, role="annotation", ref_id=wf_ref))
        edges.append(_edge(stage_id, nid, "sequence", sref, label="calls"))


def _add_branch(
    owner_id: str, cond: str, target_text: str, kind: str, sref: dict[str, Any],
    nodes: list[dict[str, Any]], edges: list[dict[str, Any]],
) -> None:
    max_r, exit_c = _parse_loop_meta(target_text)
    if _LOOP_RE.search(target_text):
        edges.append(_edge(owner_id, owner_id, "loop_back", sref, condition=cond, label=target_text[:80], bounded=bool(max_r and exit_c), max_rounds=max_r, exit_condition=exit_c))
        return
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", cond.lower()).strip("_") or "branch"
    nid = f"{owner_id}_{slug}"
    low = target_text.lower()
    ntype = "end" if any(w in low for w in ("end", "stop", "complete")) else "stage"
    nodes.append(_node(nid, ntype, target_text.strip(), sref, outcome="complete" if ntype == "end" else None))
    edges.append(_edge(owner_id, nid, kind, sref, condition=cond, label=cond))


def _parse_stage_line(
    m_st: re.Match[str], sref: dict[str, Any], last_gate: str | None,
    k_skills: set[str], k_wfs: set[str], state: dict[str, Any],
) -> str | None:
    label = m_st.group(2).strip()
    is_gate = bool(_GATE_RE.search(label))
    sid = f"stage_{m_st.group(1)}"
    max_r, exit_c = _parse_loop_meta(label)
    state["nodes"].append(_node(sid, "review_gate" if is_gate else "stage", label, sref, max_rounds=max_r, exit_condition=exit_c, non_overridable=_is_non_overridable_text(label)))
    state["stage_ids"].append(sid)
    _attach_refs(sid, label, sref, k_skills, k_wfs, state["nodes"], state["edges"], state["attached_skills"])
    return sid if is_gate else last_gate


def _parse_line(
    line: str, ln: int, md_str: str, file_sha: str, last_gate: str | None,
    k_skills: set[str], k_wfs: set[str], state: dict[str, Any],
) -> str | None:
    sref = _sref(md_str, ln, file_sha)
    if (m_br := _BRANCH_RE.match(line)) and last_gate:
        raw_cond = m_br.group(1)
        _add_branch(last_gate, raw_cond.upper() if raw_cond else "otherwise", m_br.group(2), "branch" if raw_cond else "fallback", sref, state["nodes"], state["edges"])
        return last_gate
    if (m_if := _IF_ARROW_RE.match(line)) and last_gate:
        _add_branch(last_gate, m_if.group(1).strip(), m_if.group(2), "branch", sref, state["nodes"], state["edges"])
        return last_gate
    if m_st := _STAGE_RE.match(line):
        return _parse_stage_line(m_st, sref, last_gate, k_skills, k_wfs, state)
    if m_hd := _HEADING_RE.match(line):
        label = m_hd.group(2).strip()
        if label.lower() not in _NON_STAGE_HEADINGS and _GATE_RE.search(label):
            gid = f"gate_{ln}"
            state["nodes"].append(_node(gid, "review_gate", label, sref, non_overridable=_is_non_overridable_text(label)))
            return gid
        return last_gate
    if _DECISION_RE.match(line) or _GATE_RE.search(line):
        is_gate = bool(_GATE_RE.search(line))
        nid = f"{'gate' if is_gate else 'decision'}_{ln}"
        state["nodes"].append(_node(nid, "review_gate" if is_gate else "decision", line.strip(), sref))
        return nid
    return last_gate


def _link_stages(stage_ids: list[str], meta: dict[str, Any], md_str: str, file_sha: str, state: dict[str, Any]) -> None:
    nodes, edges = state["nodes"], state["edges"]
    if not stage_ids:
        if not nodes:
            state["parse_warnings"].append({"code": "unstructured_markdown_no_explicit_flow", "detail": "No explicit numbered stages, decisions, or review gates found; no edges fabricated."})
        return
    start_sref = _sref(md_str, 1, file_sha)
    nodes.insert(0, _node("start", "start", "Start", start_sref, provenance="inferred"))
    edges.insert(0, _edge("start", stage_ids[0], "sequence", start_sref))
    node_sref = {n["id"]: n["source_ref"] for n in nodes}
    for prev_id, nxt_id in zip(stage_ids, stage_ids[1:]):
        edges.append(_edge(prev_id, nxt_id, "sequence", node_sref[nxt_id]))
    end_sref = node_sref[stage_ids[-1]]
    nodes.append(_node("end", "end", "End", end_sref, outcome="complete", provenance="inferred"))
    edges.append(_edge(stage_ids[-1], "end", "sequence", end_sref))
    fm_skills = meta.get("required_skills") if isinstance(meta.get("required_skills"), list) else []
    for sk in [str(s).strip() for s in fm_skills if str(s).strip() and str(s).strip() not in state["attached_skills"]]:
        nid = f"skill_{sk}"
        nodes.append(_node(nid, "skill_ref", f"Skill: {sk}", start_sref, role="annotation", ref_id=sk))
        edges.append(_edge("start", nid, "sequence", start_sref, label="required_skill"))


def _flag_undefined_branches(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> list[dict[str, Any]]:
    undef: list[dict[str, Any]] = []
    for node in nodes:
        if node["type"] not in {"decision", "review_gate"}:
            continue
        outs = [e for e in edges if e["from"] == node["id"] and e["kind"] in _TYPED_BRANCH_KINDS]
        conds = {(e["condition"] or e["kind"]).strip().lower() for e in outs}
        if len(outs) < 2 or len(conds) < 2:
            undef.append({"node_id": node["id"], "missing_condition": "else/alternate", "detail": f"{node['type']} '{node['id']}' has fewer than 2 distinct explicit outgoing branches.", "needs_confirmation": True, "source_ref": node["source_ref"]})
    return undef


def parse_markdown_workflow(
    md_path: Path,
    *,
    workflow_id: str | None = None,
    known_skills: set[str] | None = None,
    known_workflows: set[str] | None = None,
    non_overridable: bool = False,
) -> dict[str, Any]:
    """Deterministically parse explicit Markdown workflow syntax without fabricating prose edges."""
    md_str = str(md_path)
    file_sha = sha256_file(md_path)
    meta = parse_frontmatter(md_path)
    wf_id = validate_workflow_id(workflow_id or meta.get("name") or md_path.parent.name)
    lines = md_path.read_text(encoding="utf-8").splitlines()
    state: dict[str, Any] = {"nodes": [], "edges": [], "stage_ids": [], "attached_skills": set(), "parse_warnings": []}
    last_gate: str | None = None
    for ln in range(_body_start_line(lines), len(lines) + 1):
        last_gate = _parse_line(lines[ln - 1], ln, md_str, file_sha, last_gate, set(known_skills or ()), set(known_workflows or ()), state)
    _link_stages(state["stage_ids"], meta, md_str, file_sha, state)
    undef = _flag_undefined_branches(state["nodes"], state["edges"])
    return normalize_workflow_graph({
        "schema": WORKFLOW_GRAPH_SCHEMA, "workflow_id": wf_id,
        "name": str(meta.get("name") or wf_id).strip(), "description": str(meta.get("description") or "").strip(),
        "version": str(meta.get("version") or "0.1.0").strip(), "kind": str(meta.get("kind") or "workflow").strip(),
        "domains": meta.get("domains") if isinstance(meta.get("domains"), list) else [],
        "work_classes": meta.get("work_classes") if isinstance(meta.get("work_classes"), list) else [],
        "authority_mode": "derived_from_markdown", "layer": "declared",
        "source_path": md_str, "source_sha256": file_sha, "lossless_editable": False,
        "non_overridable": non_overridable, "nodes": state["nodes"], "edges": state["edges"],
        "undefined_branches": undef, "parse_warnings": state["parse_warnings"],
    })


def load_workflow_flowchart(
    lib_dir: Path,
    roots: dict[str, Path],
    workflow_id: str,
    *,
    profile_path: Path | None = None,
    expected_source_sha256: str | None = None,
) -> dict[str, Any]:
    """Load structured_ssot graph if present, else deterministically derive from Markdown SSOT."""
    wf_id = validate_workflow_id(workflow_id)
    ctx = load_workflow_context(lib_dir, roots, profile_path=profile_path)
    workflows = ctx["catalog"]["workflows"]
    if wf_id not in workflows:
        raise AgcBlockedError("WORKFLOW_NOT_FOUND", code=1, workflow=wf_id)
    wf = workflows[wf_id]
    wf_root = roots[wf["source_root"]]
    md_path = resolve_safe_path(wf_root, wf["rel_path"])
    graph_path = resolve_safe_path(wf_root, (Path(wf["rel_path"]).parent / "workflow.graph.json").as_posix())
    if graph_path.is_file():
        raw = read_optional_json(graph_path)
        if raw is None:
            raise AgcBlockedError("INVALID_WORKFLOW_GRAPH", code=2, detail=f"Corrupt JSON in {graph_path}")
        graph = normalize_workflow_graph(raw)
        graph["authority_mode"], graph["lossless_editable"] = "structured_ssot", True
        graph["source_path"], graph["source_sha256"] = str(graph_path), sha256_file(graph_path)
        return graph
    graph = parse_markdown_workflow(
        md_path, workflow_id=wf_id, known_skills=set(ctx["catalog"]["skills"]),
        known_workflows=set(workflows), non_overridable=bool(wf.get("non_overridable", False)),
    )
    snap = read_optional_json(resolve_safe_path(lib_dir, f".agc-derived/workflows/{wf_id}.graph.json"))
    snap_sha = snap.get("source_sha256") if snap and isinstance(snap.get("source_sha256"), str) else None
    if (expected_source_sha256 and expected_source_sha256 != graph["source_sha256"]) or (snap_sha and snap_sha != graph["source_sha256"]):
        graph["stale"] = True
        if snap_sha:
            graph["expected_source_sha256"] = snap_sha
    return graph
