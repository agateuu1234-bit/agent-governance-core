"""Graph-topology deterministic checks (refs, loops/SCC, dep cycles, reachability, branches)."""
from __future__ import annotations

from collections import deque
from pathlib import Path
from typing import Any

from .workflow_graph import resolve_trusted_file

_TYPED_BRANCH_KINDS = frozenset({"branch", "fallback", "loop_back", "return"})


def issue(code: str, message: str, **extra: Any) -> dict[str, Any]:
    """Build a structured validation error entry."""
    return {"code": code, "message": message, **extra}


def build_adj(edges: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Build adjacency list mapping source node id to outgoing edge dicts."""
    adj: dict[str, list[dict[str, Any]]] = {}
    for edge in edges:
        adj.setdefault(edge["from"], []).append(edge)
    return adj


def tarjan_sccs(node_ids: list[str], adj: dict[str, list[dict[str, Any]]]) -> list[list[str]]:
    """Compute strongly connected components using Tarjan's algorithm."""
    counter = [0]
    stack: list[str] = []
    on_stack: set[str] = set()
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    sccs: list[list[str]] = []

    def visit(v: str) -> None:
        index[v] = low[v] = counter[0]
        counter[0] += 1
        stack.append(v)
        on_stack.add(v)
        for edge in adj.get(v, ()):
            w = edge["to"]
            if w not in index:
                visit(w)
                low[v] = min(low[v], low[w])
            elif w in on_stack:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            comp: list[str] = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                comp.append(w)
                if w == v:
                    break
            sccs.append(comp)

    for nid in node_ids:
        if nid not in index:
            visit(nid)
    return sccs


def _term_reachable(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> set[str]:
    rev: dict[str, list[str]] = {}
    goals: set[str] = {n["id"] for n in nodes if n["type"] == "end"}
    for edge in edges:
        rev.setdefault(edge["to"], []).append(edge["from"])
        if edge["kind"] == "return":
            goals.add(edge["from"])
    seen, q = set(goals), deque(goals)
    while q:
        for prev in rev.get(q.popleft(), ()):
            if prev not in seen:
                seen.add(prev)
                q.append(prev)
    return seen


def _check_asset_node(
    node: dict[str, Any], table: dict[str, Any], label: str,
    trusted_roots: dict[str, Path] | None, errors: list[dict[str, Any]],
) -> None:
    ref_id = node.get("ref_id")
    if not ref_id or ref_id not in table:
        errors.append(issue("MISSING_REF", f"Missing {label} '{ref_id}' on '{node['id']}'.", node_id=node["id"], ref_id=ref_id))
        return
    raw_path = table[ref_id].get("path")
    if trusted_roots and raw_path and not resolve_trusted_file(str(raw_path), trusted_roots).is_file():
        errors.append(issue("MISSING_REF", f"Referenced {label} file missing: '{ref_id}'.", node_id=node["id"], ref_id=ref_id))


def _check_policy_refs(
    refs: list[str], pol_ids: set[str], owner: str, errors: list[dict[str, Any]]
) -> None:
    for pid in refs:
        if pid not in pol_ids:
            errors.append(issue("MISSING_REF", f"Unknown policy_ref '{pid}' on {owner}.", policy_ref=pid))


def check_missing_refs(
    graph: dict[str, Any], node_ids: set[str], catalog: dict[str, Any] | None,
    profile: dict[str, Any] | None, trusted_roots: dict[str, Path] | None,
    errors: list[dict[str, Any]], skipped: list[str],
) -> None:
    """Check dangling edges, catalog skill/sub_workflow refs, and profile policy_refs."""
    for edge in graph["edges"]:
        if edge["from"] not in node_ids or edge["to"] not in node_ids:
            errors.append(issue("MISSING_REF", f"Dangling edge '{edge['from']}' -> '{edge['to']}'.", edge=edge))
    if catalog is None:
        skipped.append("MISSING_REF_CATALOG")
        return
    if profile is None:
        skipped.append("MISSING_REF_POLICY")
    pol_ids = {d["id"] for d in (profile or {}).get("policy_docs", []) if isinstance(d, dict) and d.get("id")}
    if profile is not None:
        _check_policy_refs(graph.get("policy_refs", []), pol_ids, f"workflow '{graph['workflow_id']}'", errors)
    for node in graph["nodes"]:
        if profile is not None:
            _check_policy_refs(node.get("policy_refs", []), pol_ids, f"node '{node['id']}'", errors)
        if node["type"] == "skill_ref":
            _check_asset_node(node, catalog.get("skills", {}), "skill", trusted_roots, errors)
        elif node["type"] == "sub_workflow":
            _check_asset_node(node, catalog.get("workflows", {}), "sub_workflow", trusted_roots, errors)


def _loop_conflict(edge: dict[str, Any], src: dict[str, Any] | None) -> str | None:
    if src is None:
        return None
    if edge.get("max_rounds") is not None and src.get("max_rounds") is not None and edge["max_rounds"] != src["max_rounds"]:
        return "conflicting max_rounds"
    e_ex, n_ex = edge.get("exit_condition"), src.get("exit_condition")
    if e_ex and n_ex and e_ex.strip().lower() != n_ex.strip().lower():
        return "conflicting exit_condition"
    return None


def _loop_bounds_ok(edge: dict[str, Any], src: dict[str, Any] | None) -> tuple[bool, str]:
    if conflict := _loop_conflict(edge, src):
        return False, conflict
    eff_max = edge["max_rounds"] if edge.get("max_rounds") is not None else (src.get("max_rounds") if src else None)
    eff_exit = edge["exit_condition"] if edge.get("exit_condition") else (src.get("exit_condition") if src else None)
    if isinstance(eff_max, bool) or not isinstance(eff_max, int) or eff_max <= 0:
        return False, "missing or non-positive max_rounds"
    if not isinstance(eff_exit, str) or not eff_exit.strip():
        return False, "missing exit_condition"
    return True, ""


def _dfs_cycle(start: str, get_deps: Any) -> list[str] | None:
    color: dict[str, int] = {}
    path: list[str] = []

    def visit(cur: str) -> list[str] | None:
        color[cur] = 1
        path.append(cur)
        for nxt in get_deps(cur):
            st = color.get(nxt, 0)
            if st == 1:
                return path[path.index(nxt):] + [nxt]
            if st == 0 and (found := visit(nxt)):
                return found
        path.pop()
        color[cur] = 2
        return None

    return visit(start)


def _check_dep_cycles(graph: dict[str, Any], catalog: dict[str, Any], errors: list[dict[str, Any]]) -> None:
    skills, wfs = catalog.get("skills", {}), catalog.get("workflows", {})
    seen: set[tuple[str, ...]] = set()
    for node in graph["nodes"]:
        ref = node.get("ref_id")
        if node["type"] == "skill_ref" and ref in skills:
            cyc, label = _dfs_cycle(ref, lambda s: skills.get(s, {}).get("requires", [])), "skill"
        elif node["type"] == "sub_workflow" and ref:
            wf_adj: dict[str, list[str]] = {graph["workflow_id"]: [ref]}
            for wid, wd in wfs.items():
                if isinstance(wd.get("sub_workflows"), list):
                    wf_adj.setdefault(wid, []).extend(str(x) for x in wd["sub_workflows"])
            cyc, label = _dfs_cycle(graph["workflow_id"], lambda w: wf_adj.get(w, [])), "sub_workflow"
        else:
            continue
        if cyc and (sig := tuple(sorted(set(cyc)))) not in seen:
            seen.add(sig)
            errors.append(issue("CIRCULAR_SKILL_DEPENDENCY", f"Circular {label} dependency: {' -> '.join(cyc)}.", cycle=cyc))


def _scc_has_escape(scc: set[str], adj: dict[str, list[dict[str, Any]]], can_term: set[str]) -> bool:
    return any(e["to"] not in scc and e["to"] in can_term for u in scc for e in adj.get(u, ()))


def _validate_loop_back(
    idx: int, edge: dict[str, Any], node_map: dict[str, dict[str, Any]],
    sccs: list[list[str]], node_scc: dict[str, int],
    adj: dict[str, list[dict[str, Any]]], can_term: set[str], errors: list[dict[str, Any]],
) -> bool:
    ok, why = _loop_bounds_ok(edge, node_map.get(edge["from"]))
    if not ok:
        errors.append(issue("UNBOUNDED_LOOP", f"Unbounded loop_back '{edge['from']}' -> '{edge['to']}': {why}.", edge=edge))
        return False
    scc = set(sccs[node_scc[edge["from"]]])
    if edge["to"] in scc and not _scc_has_escape(scc, adj, can_term):
        errors.append(issue("UNBOUNDED_LOOP", f"Loop SCC for '{edge['from']}' -> '{edge['to']}' has no terminating escape.", edge=edge))
        return False
    return True


def check_loops(
    graph: dict[str, Any], node_map: dict[str, dict[str, Any]], catalog: dict[str, Any] | None,
    errors: list[dict[str, Any]], skipped: list[str],
) -> None:
    """Validate bounded loop_back edges, remaining graph acyclicity, and dependency cycles."""
    node_ids = list(node_map)
    edges = [e for e in graph["edges"] if e["from"] in node_map and e["to"] in node_map]
    adj = build_adj(edges)
    sccs = tarjan_sccs(node_ids, adj)
    node_scc = {nid: i for i, comp in enumerate(sccs) for nid in comp}
    can_term = _term_reachable(graph["nodes"], edges)
    ok_loops = {
        idx for idx, edge in enumerate(edges)
        if edge["kind"] == "loop_back" and _validate_loop_back(idx, edge, node_map, sccs, node_scc, adj, can_term, errors)
    }
    rem_adj = build_adj([e for i, e in enumerate(edges) if i not in ok_loops])
    for comp in tarjan_sccs(node_ids, rem_adj):
        has_self = len(comp) == 1 and any(e["to"] == comp[0] for e in rem_adj.get(comp[0], ()))
        if len(comp) >= 2 or has_self:
            errors.append(issue("UNBOUNDED_LOOP", f"Unbounded cycle remains in execution graph: {sorted(comp)}.", cycle_nodes=sorted(comp)))
    if catalog is None:
        skipped.append("CIRCULAR_SKILL_DEPENDENCY")
    else:
        _check_dep_cycles(graph, catalog, errors)


def _is_dead_end_exec(node: dict[str, Any], adj: dict[str, list[dict[str, Any]]], can_term: set[str]) -> bool:
    nid = node["id"]
    if node["role"] == "annotation" and node["type"] in {"skill_ref", "sub_workflow"} and not adj.get(nid):
        return False
    return node["role"] == "execution" and node["type"] != "end" and nid not in can_term


def check_reachability(graph: dict[str, Any], node_map: dict[str, dict[str, Any]], errors: list[dict[str, Any]]) -> None:
    """Ensure forward reachability for all nodes and termination for execution nodes."""
    starts = [n["id"] for n in graph["nodes"] if n["type"] == "start"]
    if not starts:
        errors.append(issue("UNREACHABLE_NODE", "Workflow graph is missing a 'start' node."))
        return
    edges = [e for e in graph["edges"] if e["from"] in node_map and e["to"] in node_map]
    adj = build_adj(edges)
    reached, q = {starts[0]}, deque([starts[0]])
    while q:
        for edge in adj.get(q.popleft(), ()):
            if edge["to"] not in reached:
                reached.add(edge["to"])
                q.append(edge["to"])
    can_term = _term_reachable(graph["nodes"], edges)
    for node in graph["nodes"]:
        if node["id"] not in reached:
            errors.append(issue("UNREACHABLE_NODE", f"Node '{node['id']}' is unreachable from start.", node_id=node["id"]))
        if _is_dead_end_exec(node, adj, can_term):
            errors.append(issue("UNREACHABLE_NODE", f"Dead-end execution node '{node['id']}' cannot reach any end or return.", node_id=node["id"]))


def check_branches(graph: dict[str, Any], errors: list[dict[str, Any]]) -> None:
    """Ensure decisions/review_gates declare >= 2 distinct typed outgoing branches."""
    for undef in graph.get("undefined_branches", []):
        nid = undef.get("node_id") if isinstance(undef, dict) else str(undef)
        errors.append(issue("MISSING_BRANCH", f"Undefined branch on '{nid}'.", detail=undef))
    for node in graph["nodes"]:
        if node["type"] not in {"decision", "review_gate"}:
            continue
        outs = [e for e in graph["edges"] if e["from"] == node["id"] and e["kind"] in _TYPED_BRANCH_KINDS]
        keys = {(e.get("condition") or "").strip().lower() or ("__fallback__" if e["kind"] == "fallback" else "") for e in outs}
        if len(outs) < 2 or "" in keys or len(keys) != len(outs):
            errors.append(issue("MISSING_BRANCH", f"{node['type']} '{node['id']}' needs >= 2 distinct typed outgoing branches.", node_id=node["id"]))
