"""Pure leaf deterministic Markdown renderer for structured agc-workflow-graph/v1 definitions."""
from __future__ import annotations

from typing import Any

from .resolver import AgcBlockedError
from .workflow_graph import canonical_graph_sha256, normalize_workflow_graph


def _yaml_list(items: list[str], field: str = "frontmatter list") -> str:
    clean: list[str] = []
    for raw in items:
        s = str(raw).strip()
        if any(ch in s for ch in (",", "[", "]", "\n", "\r", "\x00")) or (len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"')):
            raise AgcBlockedError("INVALID_WORKFLOW_GRAPH", code=2, detail=f"Unsupported list value in '{field}': {s!r}")
        if s:
            clean.append(s)
    return "[" + ", ".join(clean) + "]"


def _yaml_scalar(value: str) -> str:
    clean = value.replace("\r", " ").replace("\n", " ").replace("\x00", "").strip()
    if clean in {">", "|", ">-", "|-"} or any(ch in clean for ch in (":", "#", "[", "]", "{", "}", ",")):
        return '"' + clean.replace('"', '\\"') + '"'
    return clean


def _render_frontmatter(graph: dict[str, Any]) -> list[str]:
    req_skills = list(dict.fromkeys(n["ref_id"] for n in graph["nodes"] if n["type"] == "skill_ref" and n.get("ref_id")))
    lines = [
        "---",
        f"name: {_yaml_scalar(graph['workflow_id'])}",
        f"version: {_yaml_scalar(graph['version'])}",
        f"kind: {_yaml_scalar(graph['kind'])}",
        f"domains: {_yaml_list(graph.get('domains') or ['general'], 'domains')}",
        f"work_classes: {_yaml_list(graph.get('work_classes') or ['development', 'mixed'], 'work_classes')}",
        f"required_skills: {_yaml_list(req_skills, 'required_skills')}",
    ]
    if graph.get("description"):
        lines.append(f"description: {_yaml_scalar(graph['description'])}")
    lines.append("---")
    return lines


def _render_section_stages(nodes: list[dict[str, Any]]) -> list[str]:
    stages = [n for n in nodes if n["type"] == "stage"]
    if not stages:
        return []
    out = ["## Stages"]
    for idx, node in enumerate(stages, start=1):
        suffix = " (non-overridable)" if node.get("non_overridable") else ""
        out.append(f"{idx}. {node['label']}{suffix}")
    return out


def _render_section_decisions(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> list[str]:
    decisions = [n for n in nodes if n["type"] == "decision"]
    if not decisions:
        return []
    out = ["## Decisions & Branches"]
    for node in decisions:
        out.append(f"- **{node['id']}**: {node['label']}")
        for edge in [e for e in edges if e["from"] == node["id"]]:
            cond = edge.get("condition") or edge["kind"]
            out.append(f"  - On `{cond}` -> `{edge['to']}` ({edge['kind']})")
    return out


def _render_section_gates(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> list[str]:
    gates = [n for n in nodes if n["type"] == "review_gate"]
    if not gates:
        return []
    out = ["## Review Gates"]
    for node in gates:
        flags: list[str] = []
        if node.get("non_overridable"):
            flags.append("non-overridable")
        if node.get("max_rounds") is not None:
            flags.append(f"max {node['max_rounds']} rounds")
        if node.get("exit_condition"):
            flags.append(f"exit: {node['exit_condition']}")
        meta = f" ({', '.join(flags)})" if flags else ""
        out.append(f"- **{node['id']}**: {node['label']}{meta}")
        for edge in [e for e in edges if e["from"] == node["id"]]:
            cond = edge.get("condition") or edge["kind"]
            out.append(f"  - On `{cond}` -> `{edge['to']}` ({edge['kind']})")
    return out


def _render_section_loops(edges: list[dict[str, Any]]) -> list[str]:
    loops = [e for e in edges if e["kind"] in {"loop_back", "return"}]
    if not loops:
        return []
    out = ["## Loops & Return Paths"]
    for edge in loops:
        bounds: list[str] = []
        if edge.get("max_rounds") is not None:
            bounds.append(f"max {edge['max_rounds']} rounds")
        if edge.get("exit_condition"):
            bounds.append(f"exit: {edge['exit_condition']}")
        meta = f" [{', '.join(bounds)}]" if bounds else ""
        out.append(f"- `{edge['from']}` -> `{edge['to']}` ({edge['kind']}){meta}")
    return out


def _render_section_refs(nodes: list[dict[str, Any]]) -> list[str]:
    refs = [n for n in nodes if n["type"] in {"skill_ref", "sub_workflow"}]
    if not refs:
        return []
    out = ["## Referenced Skills & Sub-Workflows"]
    for node in refs:
        target = node.get("ref_id") or node["label"]
        out.append(f"- `{node['type']}`: `{target}` ({node['role']})")
    return out


def _render_section_termination(nodes: list[dict[str, Any]]) -> list[str]:
    ends = [n for n in nodes if n["type"] == "end"]
    if not ends:
        return []
    out = ["## Termination"]
    for node in ends:
        outcome = f" ({node['outcome']})" if node.get("outcome") else ""
        out.append(f"- `{node['id']}`: {node['label']}{outcome}")
    return out


def render_workflow_markdown(graph: dict[str, Any]) -> str:
    """Deterministically compile an agc-workflow-graph/v1 object to Agent-readable SKILL.md."""
    norm = normalize_workflow_graph(graph)
    norm["authority_mode"] = "structured_ssot"
    norm["lossless_editable"] = True
    graph_sha = canonical_graph_sha256(norm)
    parts: list[str] = [
        "\n".join(_render_frontmatter(norm)),
        f"<!-- AGC:GENERATED_FROM workflow.graph.json sha256={graph_sha} -->",
        f"# {norm['name']}",
    ]
    if norm.get("description"):
        parts.append(norm["description"])
    for sec in (
        _render_section_stages(norm["nodes"]),
        _render_section_decisions(norm["nodes"], norm["edges"]),
        _render_section_gates(norm["nodes"], norm["edges"]),
        _render_section_loops(norm["edges"]),
        _render_section_refs(norm["nodes"]),
        _render_section_termination(norm["nodes"]),
    ):
        if sec:
            parts.append("\n".join(sec))
    parts.append(f"---\n_Generated deterministically from `workflow.graph.json` (`sha256={graph_sha}`)._")
    return "\n\n".join(parts) + "\n"
