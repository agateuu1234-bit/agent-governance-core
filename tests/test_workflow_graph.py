#!/usr/bin/env python3
"""Isolated unit, CLI, security, and Studio API tests for Workflow Designer Manual Foundation."""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import threading
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from agc_core import (  # noqa: E402
    ALL_CHECK_CODES,
    WORKFLOW_GRAPH_SCHEMA,
    AgcBlockedError,
    canonical_graph_sha256,
    cli,
    load_workflow_context,
    load_workflow_flowchart,
    parse_markdown_workflow,
    preview_structured_workflow_save,
    render_workflow_markdown,
    resolve_trusted_file,
    save_structured_workflow,
    validate_workflow_graph,
)
from agc_studio import StudioConfig, create_studio_server  # noqa: E402
from agc_studio.server import MAX_BODY_BYTES  # noqa: E402


def _node(nid: str, ntype: str, label: str | None = None, **kw: object) -> dict:
    return {
        "id": nid,
        "type": ntype,
        "role": kw.pop("role", "execution"),
        "label": label or nid,
        "ref_id": kw.pop("ref_id", None),
        "max_rounds": kw.pop("max_rounds", None),
        "exit_condition": kw.pop("exit_condition", None),
        "non_overridable": bool(kw.pop("non_overridable", False)),
        "outcome": kw.pop("outcome", None),
        "policy_refs": list(kw.pop("policy_refs", [])),
        "required_tools": list(kw.pop("required_tools", [])),
        "required_harnesses": list(kw.pop("required_harnesses", [])),
        "source_ref": kw.pop("source_ref", None),
        "provenance": kw.pop("provenance", "explicit"),
    }


def _edge(src: str, dst: str, kind: str = "sequence", **kw: object) -> dict:
    return {
        "from": src,
        "to": dst,
        "kind": kind,
        "condition": kw.pop("condition", None),
        "label": kw.pop("label", None),
        "bounded": bool(kw.pop("bounded", False)),
        "max_rounds": kw.pop("max_rounds", None),
        "exit_condition": kw.pop("exit_condition", None),
        "source_ref": kw.pop("source_ref", None),
    }


def _base_graph(wf_id: str = "custom-wf", **kw: object) -> dict:
    return {
        "schema": WORKFLOW_GRAPH_SCHEMA,
        "workflow_id": wf_id,
        "name": kw.pop("name", wf_id),
        "description": kw.pop("description", "Structured test workflow."),
        "version": kw.pop("version", "0.1.0"),
        "kind": kw.pop("kind", "domain-workflow"),
        "domains": list(kw.pop("domains", ["development"])),
        "work_classes": list(kw.pop("work_classes", ["development", "mixed"])),
        "authority_mode": kw.pop("authority_mode", "structured_ssot"),
        "layer": "declared",
        "lossless_editable": kw.pop("lossless_editable", True),
        "non_overridable": bool(kw.pop("non_overridable", False)),
        "required_harnesses": list(kw.pop("required_harnesses", [])),
        "required_tools": list(kw.pop("required_tools", [])),
        "required_gates": list(kw.pop("required_gates", [])),
        "policy_refs": list(kw.pop("policy_refs", [])),
        "nodes": list(kw.pop("nodes", [
            _node("start", "start"),
            _node("step_1", "stage", "Implement change"),
            _node("sk_verify", "skill_ref", "Code Verify", role="annotation", ref_id="code-verify"),
            _node("gate_1", "review_gate", "Independent Review", max_rounds=3, exit_condition="PASS or 3 rounds", non_overridable=True),
            _node("end_ok", "end", "Done", outcome="complete"),
            _node("end_abort", "end", "Blocked", outcome="blocked"),
        ])),
        "edges": list(kw.pop("edges", [
            _edge("start", "step_1"),
            _edge("step_1", "sk_verify", label="uses"),
            _edge("step_1", "gate_1"),
            _edge("gate_1", "end_ok", "branch", condition="PASS"),
            _edge("gate_1", "step_1", "loop_back", condition="FAIL", bounded=True, max_rounds=3, exit_condition="PASS or 3 rounds"),
            _edge("gate_1", "end_abort", "fallback", condition="BLOCKED"),
        ])),
        "undefined_branches": list(kw.pop("undefined_branches", [])),
        "parse_warnings": list(kw.pop("parse_warnings", [])),
    }


def _codes(result: dict) -> set[str]:
    return {e["code"] for e in result["errors"]}


class WorkflowDesignerCoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="agc-wf-core-")).resolve()
        self.lib = self.tmp / "library"
        shutil.copytree(REPO_ROOT / "examples" / "library", self.lib)
        self.roots = {"library": self.lib}

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run_cli(self, argv: list[str]) -> tuple[int, dict]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cli.main(argv)
        return code, json.loads(buf.getvalue())

    def test_01_real_example_workflows_parse_and_validate_cleanly(self) -> None:
        ctx = load_workflow_context(self.lib, self.roots)
        for wf_id in ("development-workflow", "marketing-workflow", "default-workflow"):
            graph = load_workflow_flowchart(self.lib, self.roots, wf_id)
            self.assertEqual(graph["schema"], WORKFLOW_GRAPH_SCHEMA)
            self.assertEqual(graph["authority_mode"], "derived_from_markdown")
            self.assertFalse(graph["lossless_editable"])
            self.assertEqual(graph["source_sha256"], hashlib.sha256(Path(graph["source_path"]).read_bytes()).hexdigest())
            for node in graph["nodes"]:
                sr = node["source_ref"]
                self.assertEqual(sr["file"], graph["source_path"])
                self.assertGreaterEqual(sr["line"], 1)
                self.assertEqual(sr["sha256"], graph["source_sha256"])
            val = validate_workflow_graph(
                graph,
                catalog=ctx["catalog"],
                profile=ctx["profile"],
                trusted_roots=self.roots,
                source_file=graph["source_path"],
            )
            self.assertEqual(val["status"], "VALID", f"{wf_id} failed: {val['errors']}")
            self.assertTrue(val["valid"])
            self.assertEqual(val["checks_run"], list(ALL_CHECK_CODES))
            self.assertEqual(val["summary"]["error_count"], 0)

        # Inline `code-verify` stays attached to stage_3 (not relocated after all stages),
        # and stage_3 retains its stage_3 -> end execution edge.
        dev = load_workflow_flowchart(self.lib, self.roots, "development-workflow")
        sk_node = next(n for n in dev["nodes"] if n["type"] == "skill_ref")
        self.assertEqual(sk_node["ref_id"], "code-verify")
        self.assertEqual(sk_node["role"], "annotation")
        self.assertTrue(any(e["from"] == "stage_3" and e["to"] == sk_node["id"] for e in dev["edges"]))
        self.assertTrue(any(e["from"] == "stage_3" and e["to"] == "end" for e in dev["edges"]))

    def test_02_parser_honesty_no_fabricated_edges_or_prose_chain(self) -> None:
        # On PASS only -> undefined_branches + MISSING_BRANCH (never invents On FAIL).
        md = self.tmp / "gate-only.md"
        md.write_text(
            "---\nname: gate-only\nversion: 0.1.0\nkind: domain-workflow\n---\n\n"
            "## Stages\n1. Draft output.\n2. Review gate check.\n- On PASS: complete and end.\n",
            encoding="utf-8",
        )
        graph = parse_markdown_workflow(md, workflow_id="gate-only")
        self.assertEqual(len(graph["undefined_branches"]), 1)
        self.assertTrue(graph["undefined_branches"][0]["needs_confirmation"])
        val = validate_workflow_graph(graph)
        self.assertIn("MISSING_BRANCH", _codes(val))
        self.assertFalse(any(e["condition"] == "FAIL" for e in graph["edges"]))

        # Empty / unstructured prose-only Markdown -> zero fabricated stage/end chain.
        prose = self.tmp / "prose.md"
        prose.write_text("---\nname: prose\n---\n\nJust some unstructured guidance prose.\n", encoding="utf-8")
        p_graph = parse_markdown_workflow(prose, workflow_id="prose")
        self.assertEqual(p_graph["nodes"], [])
        self.assertEqual(p_graph["edges"], [])
        self.assertTrue(any(w["code"] == "unstructured_markdown_no_explicit_flow" for w in p_graph["parse_warnings"]))

    def test_03_all_eight_checks_missing_ref_and_policy_ref(self) -> None:
        ctx = load_workflow_context(self.lib, self.roots)
        g = _base_graph(
            policy_refs=["missing-policy"],
            nodes=[
                _node("start", "start"),
                _node("sk_missing", "skill_ref", ref_id="no-such-skill", role="annotation"),
                _node("sub_missing", "sub_workflow", ref_id="no-such-wf", role="annotation"),
                _node("end", "end"),
            ],
            edges=[
                _edge("start", "sk_missing"),
                _edge("start", "sub_missing"),
                _edge("start", "end"),
                _edge("start", "ghost_node"),
            ],
        )
        val = validate_workflow_graph(g, catalog=ctx["catalog"], profile=ctx["profile"], trusted_roots=self.roots)
        self.assertIn("MISSING_REF", _codes(val))
        msgs = " ".join(e["message"] for e in val["errors"])
        self.assertIn("no-such-skill", msgs)
        self.assertIn("no-such-wf", msgs)
        self.assertIn("missing-policy", msgs)
        self.assertIn("ghost_node", msgs)

    def test_04_loops_bounded_vs_unbounded_mixed_scc_self_loop_and_dep_cycles(self) -> None:
        ctx = load_workflow_context(self.lib, self.roots)
        # Valid bounded retry loop PASSES.
        self.assertTrue(validate_workflow_graph(_base_graph(), catalog=ctx["catalog"], profile=ctx["profile"])["valid"])

        # Unbounded loop_back (max_rounds=0) FAILS.
        g_zero = _base_graph()
        g_zero["nodes"][3]["max_rounds"] = None
        g_zero["edges"][4]["max_rounds"] = 0
        self.assertIn("UNBOUNDED_LOOP", _codes(validate_workflow_graph(g_zero)))

        # Conflicting edge vs source node bounds FAILS.
        g_conflict = _base_graph()
        g_conflict["edges"][4]["max_rounds"] = 5
        self.assertIn("UNBOUNDED_LOOP", _codes(validate_workflow_graph(g_conflict)))

        # Mixed bounded + unbounded sequence cycle in same SCC FAILS!
        g_mixed = _base_graph(
            nodes=[
                _node("start", "start"),
                _node("a", "stage"),
                _node("b", "stage"),
                _node("gate", "review_gate", max_rounds=2, exit_condition="PASS or 2"),
                _node("end", "end"),
            ],
            edges=[
                _edge("start", "a"),
                _edge("a", "b"),
                _edge("b", "a"),  # hidden sequence cycle inside SCC!
                _edge("b", "gate"),
                _edge("gate", "a", "loop_back", condition="FAIL", bounded=True, max_rounds=2, exit_condition="PASS or 2"),
                _edge("gate", "end", "branch", condition="PASS"),
            ],
        )
        self.assertIn("UNBOUNDED_LOOP", _codes(validate_workflow_graph(g_mixed)))

        # Self-loop: unbounded fails, bounded with escape passes.
        g_self_bad = _base_graph(
            nodes=[_node("start", "start"), _node("s", "stage"), _node("end", "end")],
            edges=[_edge("start", "s"), _edge("s", "s", "sequence"), _edge("s", "end")],
        )
        self.assertIn("UNBOUNDED_LOOP", _codes(validate_workflow_graph(g_self_bad)))
        g_self_ok = _base_graph(
            nodes=[_node("start", "start"), _node("s", "stage"), _node("end", "end")],
            edges=[_edge("start", "s"), _edge("s", "s", "loop_back", bounded=True, max_rounds=2, exit_condition="done"), _edge("s", "end")],
        )
        self.assertTrue(validate_workflow_graph(g_self_ok)["valid"])

        # Loop SCC with no terminating escape FAILS.
        g_trap = _base_graph(
            nodes=[_node("start", "start"), _node("a", "stage"), _node("b", "stage"), _node("end", "end")],
            edges=[
                _edge("start", "a"),
                _edge("a", "b"),
                _edge("b", "a", "loop_back", bounded=True, max_rounds=2, exit_condition="done"),
            ],
        )
        self.assertIn("UNBOUNDED_LOOP", _codes(validate_workflow_graph(g_trap)))

        # Separate CIRCULAR_SKILL_DEPENDENCY (skills requires cycle A -> B -> A & sub_workflow cycle).
        cyc_catalog = {
            "skills": {
                "sk-a": {"requires": ["sk-b"]},
                "sk-b": {"requires": ["sk-a"]},
            },
            "workflows": {
                "wf-sub": {"sub_workflows": ["custom-wf"]},
            },
        }
        g_dep = _base_graph(
            nodes=[
                _node("start", "start"),
                _node("n_a", "skill_ref", ref_id="sk-a", role="annotation"),
                _node("n_sub", "sub_workflow", ref_id="wf-sub", role="annotation"),
                _node("end", "end"),
            ],
            edges=[_edge("start", "n_a"), _edge("start", "n_sub"), _edge("start", "end")],
        )
        v_dep = validate_workflow_graph(g_dep, catalog=cyc_catalog)
        self.assertIn("CIRCULAR_SKILL_DEPENDENCY", _codes(v_dep))
        self.assertEqual(v_dep["summary"]["by_code"]["CIRCULAR_SKILL_DEPENDENCY"], 2)

    def test_05_reachability_branches_duplicates_non_overridable_and_caps(self) -> None:
        # Missing start & dead-end execution skill_ref & orphan annotation skill_ref.
        g_unreach = _base_graph(
            nodes=[_node("s", "stage"), _node("sk_exec", "skill_ref", role="execution", ref_id="code-verify"), _node("end", "end")],
            edges=[_edge("s", "end"), _edge("s", "sk_exec")],
        )
        self.assertIn("UNREACHABLE_NODE", _codes(validate_workflow_graph(g_unreach)))
        g_orphan = _base_graph(
            nodes=[_node("start", "start"), _node("orphan", "skill_ref", role="annotation", ref_id="code-verify"), _node("end", "end")],
            edges=[_edge("start", "end")],
        )
        self.assertIn("UNREACHABLE_NODE", _codes(validate_workflow_graph(g_orphan)))
        g_dead_sk = _base_graph(
            nodes=[_node("start", "start"), _node("sk_exec", "skill_ref", role="execution", ref_id="code-verify"), _node("end", "end")],
            edges=[_edge("start", "sk_exec"), _edge("start", "end")],
        )
        self.assertIn("UNREACHABLE_NODE", _codes(validate_workflow_graph(g_dead_sk)))

        # Duplicate condition & plain sequence edges fail MISSING_BRANCH.
        g_dup_cond = _base_graph(
            nodes=[_node("start", "start"), _node("d", "decision"), _node("a", "end"), _node("b", "end")],
            edges=[_edge("start", "d"), _edge("d", "a", "branch", condition="PASS"), _edge("d", "b", "branch", condition="pass")],
        )
        self.assertIn("MISSING_BRANCH", _codes(validate_workflow_graph(g_dup_cond)))
        g_seq_dec = _base_graph(
            nodes=[_node("start", "start"), _node("d", "decision"), _node("a", "end"), _node("b", "end")],
            edges=[_edge("start", "d"), _edge("d", "a", "sequence"), _edge("d", "b", "sequence")],
        )
        self.assertIn("MISSING_BRANCH", _codes(validate_workflow_graph(g_seq_dec)))

        # Duplicate node IDs, multiple start nodes, catalog workflow collision.
        g_dup = _base_graph(
            nodes=[_node("start", "start"), _node("start2", "start"), _node("dup", "stage"), _node("dup", "stage"), _node("end", "end")],
            edges=[_edge("start", "dup"), _edge("dup", "end")],
        )
        self.assertIn("DUPLICATE_NAME", _codes(validate_workflow_graph(g_dup)))
        g_col = _base_graph(wf_id="development-workflow")
        g_col["is_new"] = True
        ctx = load_workflow_context(self.lib, self.roots)
        self.assertIn("DUPLICATE_NAME", _codes(validate_workflow_graph(g_col, catalog=ctx["catalog"])))

        # NON_OVERRIDABLE_CONFLICT: bypass around non_overridable review_gate, and dropped gate.
        g_bypass = _base_graph()
        g_bypass["edges"].append(_edge("start", "end_ok", "branch", condition="SKIP"))
        self.assertIn("NON_OVERRIDABLE_CONFLICT", _codes(validate_workflow_graph(g_bypass)))
        g_drop = _base_graph(non_overridable=False, nodes=[_node("start", "start"), _node("end", "end")], edges=[_edge("start", "end")])
        val_drop = validate_workflow_graph(
            g_drop,
            profile={"non_overridable": True, "non_overridable_gates": ["gate_1"], "required_skills": ["code-verify"]},
        )
        self.assertIn("NON_OVERRIDABLE_CONFLICT", _codes(val_drop))

        # Protected gate downgrade (review_gate -> stage), clearing non_overridable, & nonexistent graph required_gates.
        base_g = _base_graph()
        downgraded = _base_graph()
        downgraded["nodes"][3]["type"] = "stage"
        self.assertIn("NON_OVERRIDABLE_CONFLICT", _codes(validate_workflow_graph(downgraded, baseline_graph=base_g)))
        cleared = _base_graph()
        cleared["nodes"][3]["non_overridable"] = False
        self.assertIn("NON_OVERRIDABLE_CONFLICT", _codes(validate_workflow_graph(cleared, baseline_graph=base_g)))
        self.assertIn("NON_OVERRIDABLE_CONFLICT", _codes(validate_workflow_graph(_base_graph(required_gates=["missing_gate"]))))

        # Profile policy_refs checked even when catalog is None.
        v_pol = validate_workflow_graph(_base_graph(policy_refs=["unknown-pol"]), catalog=None, profile={"policy_docs": []})
        self.assertIn("MISSING_REF", _codes(v_pol))
        self.assertIn("MISSING_REF_CATALOG", v_pol["checks_skipped"])

        # CAPABILITY_MISMATCH: expected_harness, available_tools, and skill compatibility.
        g_cap = _base_graph(required_harnesses=["codex"], required_tools=["bash"])
        v_cap = validate_workflow_graph(
            g_cap,
            catalog={"skills": {"code-verify": {"compatible_harnesses": ["omp"]}}},
            expected_harness="agy",
            available_tools=["read_file"],
        )
        self.assertIn("CAPABILITY_MISMATCH", _codes(v_cap))
        self.assertGreaterEqual(v_cap["summary"]["by_code"]["CAPABILITY_MISMATCH"], 3)

    def test_06_stale_graph_derived_snapshot_and_marker_preserving_md_edit(self) -> None:
        # Derived snapshot SHA drift -> STALE_GRAPH.
        dev = load_workflow_flowchart(self.lib, self.roots, "development-workflow")
        snap_dir = self.lib / ".agc-derived" / "workflows"
        snap_dir.mkdir(parents=True, exist_ok=True)
        (snap_dir / "development-workflow.graph.json").write_text(json.dumps({**dev, "source_sha256": "0" * 64}), encoding="utf-8")
        stale_dev = load_workflow_flowchart(self.lib, self.roots, "development-workflow")
        self.assertTrue(stale_dev.get("stale"))
        self.assertIn("STALE_GRAPH", _codes(validate_workflow_graph(stale_dev, trusted_roots=self.roots)))

        # Marker-preserving compiled SKILL.md body edit -> STALE_GRAPH.
        g = _base_graph()
        saved = save_structured_workflow(self.lib, self.roots, g)
        md_path = Path(saved["paths"]["markdown"])
        md_path.write_text(md_path.read_text(encoding="utf-8") + "\n<!-- manual tamper -->\n", encoding="utf-8")
        reloaded = load_workflow_flowchart(self.lib, self.roots, "custom-wf")
        self.assertIn("STALE_GRAPH", _codes(validate_workflow_graph(reloaded, trusted_roots=self.roots, source_file=reloaded["source_path"])))

        # Canonical digest binds authority_mode & lossless_editable.
        g_copy = json.loads(json.dumps(g))
        g_copy["lossless_editable"] = False
        self.assertNotEqual(canonical_graph_sha256(g), canonical_graph_sha256(g_copy))

    def test_07_single_authority_v1_v2_rollback_and_lock_contention(self) -> None:
        # Existing MD-only workflow is strictly read-only.
        with self.assertRaises(AgcBlockedError) as cm:
            preview_structured_workflow_save(self.lib, self.roots, _base_graph(wf_id="development-workflow"))
        self.assertEqual(cm.exception.reason, "READ_ONLY_DERIVED_WORKFLOW")

        # Save structured_ssot in v1 catalog, update with matching SHA (backup created), reject stale SHA.
        saved = save_structured_workflow(self.lib, self.roots, _base_graph())
        self.assertEqual(saved["status"], "SAVED")
        loaded = load_workflow_flowchart(self.lib, self.roots, "custom-wf")
        self.assertEqual(loaded["authority_mode"], "structured_ssot")
        self.assertTrue(loaded["lossless_editable"])
        with self.assertRaises(AgcBlockedError) as stale_cm:
            save_structured_workflow(self.lib, self.roots, _base_graph(description="v2"), expected_source_sha256="f" * 64)
        self.assertEqual(stale_cm.exception.reason, "STALE_GRAPH")
        upd = save_structured_workflow(self.lib, self.roots, _base_graph(description="v2"), expected_source_sha256=saved["source_sha256"])
        self.assertIsNotNone(upd["backup_dir"])
        self.assertTrue(Path(upd["backup_dir"]).is_dir())

        # Injected mid-save OSError triggers reverse-order rollback preserving previous files.
        real_replace = os.replace
        calls = {"n": 0}
        def fail_second(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError("Injected mid-save failure")
            real_replace(src, dst)
        with mock.patch("agc_core.workflow_compiler.os.replace", side_effect=fail_second):
            with self.assertRaises(AgcBlockedError) as io_cm:
                save_structured_workflow(self.lib, self.roots, _base_graph(description="broken"), expected_source_sha256=upd["source_sha256"])
        self.assertEqual(io_cm.exception.reason, "STATE_IO_ERROR")
        after_rb = json.loads(Path(saved["paths"]["graph"]).read_text(encoding="utf-8"))
        self.assertEqual(after_rb["description"], "v2")

        # v2 catalog save registers kind="workflow" and reloads cleanly.
        cat_path = self.lib / "catalog.json"
        cat_v2 = json.loads(cat_path.read_text(encoding="utf-8"))
        cat_v2["schema"] = "agc-catalog/v2"
        cat_v2["mode"] = "skills_only"
        cat_path.write_text(json.dumps(cat_v2, indent=2) + "\n", encoding="utf-8")
        g_v2 = _base_graph(wf_id="v2-wf", kind="workflow")
        save_structured_workflow(self.lib, self.roots, g_v2)
        cat_after = json.loads(cat_path.read_text(encoding="utf-8"))
        v2_entry = next(w for w in cat_after["workflows"] if w["name"] == "v2-wf")
        self.assertEqual(v2_entry["kind"], "workflow")
        reloaded_v2 = load_workflow_flowchart(self.lib, self.roots, "v2-wf")
        self.assertEqual(reloaded_v2["kind"], "workflow")

        # Invalid workflow kind and un-round-trippable frontmatter list values rejected fail-closed.
        with self.assertRaises(AgcBlockedError) as kind_cm:
            save_structured_workflow(self.lib, self.roots, _base_graph(wf_id="bad-kind", kind="not-a-kind"))
        self.assertEqual(kind_cm.exception.reason, "INVALID_WORKFLOW_GRAPH")
        with self.assertRaises(AgcBlockedError) as fm_cm:
            render_workflow_markdown(_base_graph(wf_id="bad-fm", domains=["dev]bad"]))
        self.assertEqual(fm_cm.exception.reason, "INVALID_WORKFLOW_GRAPH")

        # Staging/backup OSError cleans temp files and raises STATE_IO_ERROR.
        with mock.patch("agc_core.workflow_compiler.shutil.copy2", side_effect=OSError("backup fail")):
            with self.assertRaises(AgcBlockedError) as bak_cm:
                save_structured_workflow(self.lib, self.roots, _base_graph(wf_id="v2-wf", kind="workflow", description="v2-b"))
        self.assertEqual(bak_cm.exception.reason, "STATE_IO_ERROR")
        leftover_tmps = list((self.lib / "workflows" / "v2-wf").glob("*.tmp"))
        self.assertEqual(leftover_tmps, [])

        # Lock contention raises LIBRARY_LOCK_BUSY.
        lock_path = self.lib / ".agc-lock"
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with mock.patch("agc_core.skills_manager.time.monotonic", side_effect=[0.0, 10.0]):
                with self.assertRaises(AgcBlockedError) as lk_cm:
                    save_structured_workflow(self.lib, self.roots, _base_graph(wf_id="locked-wf"))
            self.assertEqual(lk_cm.exception.reason, "LIBRARY_LOCK_BUSY")
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    def test_08_cli_workflow_commands_and_partial_validation(self) -> None:
        code, payload = self._run_cli(["--library", str(self.lib), "workflow", "graph", "--workflow", "development-workflow", "--validate", "--compact"])
        self.assertEqual(code, 0)
        self.assertTrue(payload["validation"]["valid"])

        gf = self.tmp / "graph.json"
        gf.write_text(json.dumps(_base_graph()), encoding="utf-8")
        c_part, p_part = self._run_cli(["workflow", "validate", "--graph", str(gf)])
        self.assertEqual(c_part, 0)
        self.assertEqual(p_part["status"], "VALID_PARTIAL")
        self.assertTrue(p_part["checks_skipped"])

        bad_gf = self.tmp / "bad.json"
        bad_g = _base_graph()
        bad_g["edges"].append(_edge("start", "nonexistent"))
        bad_gf.write_text(json.dumps(bad_g), encoding="utf-8")
        c_bad, p_bad = self._run_cli(["workflow", "validate", "--graph", str(bad_gf)])
        self.assertEqual(c_bad, 2)
        self.assertEqual(p_bad["status"], "INVALID")

        out_md = self.tmp / "rendered" / "SKILL.md"
        c_ren, p_ren = self._run_cli(["workflow", "render-md", "--graph", str(gf), "--out", str(out_md)])
        self.assertEqual(c_ren, 0)
        self.assertTrue(out_md.is_file())
        self.assertIn("AGC:GENERATED_FROM", p_ren["markdown"])

        c_miss, p_miss = self._run_cli(["--library", str(self.lib), "workflow", "validate", "--workflow", "no-such-wf"])
        self.assertEqual(c_miss, 1)
        self.assertEqual(p_miss["reason"], "WORKFLOW_NOT_FOUND")


class StudioWorkflowApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="agc-wf-studio-")).resolve()
        self.lib = self.tmp / "library"
        shutil.copytree(REPO_ROOT / "examples" / "library", self.lib)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.server = create_studio_server(StudioConfig(library_dir=self.lib, host="127.0.0.1", port=0, home_dir=self.home))
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()
        self.port = self.server.bound_port
        self.cookie, self.csrf = self._auth()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2.0)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _raw(self, method: str, path: str, body: bytes | None = None, headers: dict[str, str] | None = None) -> tuple[int, dict]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10.0)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read().decode("utf-8"))
        finally:
            conn.close()

    def _auth(self) -> tuple[str, str]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10.0)
        try:
            conn.request("GET", f"/?token={self.server.session_token}")
            r = conn.getresponse()
            r.read()
            cookie = r.getheader("Set-Cookie", "").split(";", 1)[0]
            conn.request("GET", "/", headers={"Cookie": cookie})
            r2 = conn.getresponse()
            html = r2.read().decode("utf-8")
            return cookie, re.search(r'<meta name="agc-csrf" content="([^"]+)"', html).group(1)
        finally:
            conn.close()

    def _api(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        origin: str | None = "default",
        referer: str | None = None,
    ) -> tuple[int, dict]:
        hdrs = {"Cookie": self.cookie}
        raw = None
        if method == "POST":
            hdrs["X-AGC-CSRF"] = self.csrf
            hdrs["Content-Type"] = "application/json"
            if origin == "default":
                hdrs["Origin"] = f"http://127.0.0.1:{self.port}"
            elif origin is not None:
                hdrs["Origin"] = origin
            if referer is not None:
                hdrs["Referer"] = referer
            raw = json.dumps(body or {}).encode("utf-8")
        return self._raw(method, path, raw, hdrs)

    def test_studio_workflow_endpoints_security_and_round_trip(self) -> None:
        # GET flowchart on derived MD workflow.
        st, p = self._api("GET", "/api/workflows/development-workflow/flowchart")
        self.assertEqual(st, 200)
        self.assertEqual(p["authority_mode"], "derived_from_markdown")
        self.assertFalse(p["lossless_editable"])
        self.assertFalse(p["stale"])
        self.assertTrue(p["validation"]["valid"])

        # Security: 401 unauthenticated, 403 bad Host, 403 missing CSRF, 403 bad Origin.
        self.assertEqual(self._raw("GET", "/api/workflows/development-workflow/flowchart")[0], 401)
        self.assertEqual(self._raw("GET", "/api/workflows/development-workflow/flowchart", headers={"Cookie": self.cookie, "Host": "evil.example:9"})[0], 403)
        self.assertEqual(self._raw("POST", "/api/workflows/save", b"{}", headers={"Cookie": self.cookie})[0], 403)
        self.assertEqual(self._api("POST", "/api/workflows/validate", {"graph": _base_graph()}, origin="https://evil.example")[0], 403)
        # Read-only POST /api/workflows/validate accepts missing Origin when CSRF is valid.
        self.assertEqual(self._api("POST", "/api/workflows/validate", {"graph": _base_graph()}, origin=None)[0], 200)
        # State-mutating POST /api/workflows/save requires matching loopback Origin or Referer.
        st_no_orig, p_no_orig = self._api("POST", "/api/workflows/save", {"graph": _base_graph(wf_id="no-orig-wf")}, origin=None)
        self.assertEqual(st_no_orig, 403)
        self.assertEqual(p_no_orig["reason"], "FORBIDDEN_ORIGIN")
        st_null_orig, p_null_orig = self._api("POST", "/api/workflows/save", {"graph": _base_graph(wf_id="null-orig-wf")}, origin="null")
        self.assertEqual(st_null_orig, 403)
        self.assertEqual(p_null_orig["reason"], "FORBIDDEN_ORIGIN")
        st_bad_ref, p_bad_ref = self._api(
            "POST", "/api/workflows/save", {"graph": _base_graph(wf_id="bad-ref-wf")},
            origin=None, referer="https://evil.example/page",
        )
        self.assertEqual(st_bad_ref, 403)
        self.assertEqual(p_bad_ref["reason"], "FORBIDDEN_ORIGIN")
        st_spoof_ref, p_spoof_ref = self._api(
            "POST", "/api/workflows/save", {"graph": _base_graph(wf_id="spoof-ref-wf")},
            origin=None, referer=f"http://127.0.0.1:{self.port}@evil.example/",
        )
        self.assertEqual(st_spoof_ref, 403)
        self.assertEqual(p_spoof_ref["reason"], "FORBIDDEN_ORIGIN")
        st_ok_ref, _ = self._api(
            "POST", "/api/workflows/save", {"graph": _base_graph(wf_id="ref-wf")},
            origin=None, referer=f"http://127.0.0.1:{self.port}/",
        )
        self.assertEqual(st_ok_ref, 200)

        # Oversized body rejected per MAX_BODY_BYTES.
        huge = b'{"x":"' + b"a" * (MAX_BODY_BYTES + 16) + b'"}'
        st_big, _ = self._raw("POST", "/api/workflows/validate", huge, headers={"Cookie": self.cookie, "X-AGC-CSRF": self.csrf, "Content-Type": "application/json"})
        self.assertEqual(st_big, 400)

        # Path confinement: outside absolute path, traversal, and escaping symlink blocked with 403.
        outside = self.tmp / "outside.md"
        outside.write_text("# secret\n", encoding="utf-8")
        for bad_path in (str(outside), "../../etc/passwd"):
            g_esc = _base_graph()
            g_esc["source_path"] = bad_path
            st_esc, p_esc = self._api("POST", "/api/workflows/validate", {"graph": g_esc})
            self.assertEqual(st_esc, 403)
            self.assertEqual(p_esc["reason"], "PATH_TRAVERSAL_BLOCKED")
        sym = self.lib / "workflows" / "escape-link.md"
        sym.symlink_to(outside)
        g_sym = _base_graph()
        g_sym["source_path"] = str(sym)
        self.assertEqual(self._api("POST", "/api/workflows/validate", {"graph": g_sym})[0], 403)

        # Render-diff blocks MD-only overwrite with 409 READ_ONLY_DERIVED_WORKFLOW.
        st_ro, p_ro = self._api("POST", "/api/workflows/render-diff", {"graph": _base_graph(wf_id="development-workflow")})
        self.assertEqual(st_ro, 409)
        self.assertEqual(p_ro["reason"], "READ_ONLY_DERIVED_WORKFLOW")

        # Save rejects register_in_catalog=False (400) and invalid graph (422).
        self.assertEqual(self._api("POST", "/api/workflows/save", {"graph": _base_graph(), "register_in_catalog": False})[0], 400)
        bad_g = _base_graph(wf_id="bad-wf")
        bad_g["edges"].append(_edge("start", "missing_node"))
        st_inv, p_inv = self._api("POST", "/api/workflows/save", {"graph": bad_g})
        self.assertEqual(st_inv, 422)
        self.assertEqual(p_inv["reason"], "WORKFLOW_VALIDATION_FAILED")

        # Valid save -> 200 -> subsequent GET returns structured_ssot & lossless_editable=True.
        st_diff, p_diff = self._api("POST", "/api/workflows/render-diff", {"graph": _base_graph(wf_id="studio-wf")})
        self.assertEqual(st_diff, 200)
        self.assertIn("AGC:GENERATED_FROM", p_diff["rendered_markdown"])
        st_save, p_save = self._api("POST", "/api/workflows/save", {"graph": _base_graph(wf_id="studio-wf")})
        self.assertEqual(st_save, 200)
        st_get, p_get = self._api("GET", "/api/workflows/studio-wf/flowchart")
        self.assertEqual(st_get, 200)
        self.assertEqual(p_get["authority_mode"], "structured_ssot")
        self.assertTrue(p_get["lossless_editable"])
        self.assertTrue(p_get["validation"]["valid"])

        # Stale optimistic SHA on save -> 409 STALE_GRAPH.
        st_stale, p_stale = self._api("POST", "/api/workflows/save", {"graph": _base_graph(wf_id="studio-wf", description="v2"), "expected_source_sha256": "a" * 64})
        self.assertEqual(st_stale, 409)
        self.assertEqual(p_stale["reason"], "STALE_GRAPH")

        # Valid resolve_trusted_file rejects non-regular directory.
        with self.assertRaises(AgcBlockedError):
            resolve_trusted_file(str(self.lib / "workflows"), {"library": self.lib})

        # Sibling compiled SKILL.md symlink escape & edge source_ref escape blocked with 403.
        esc_wf_dir = self.lib / "workflows" / "sym-compiled"
        esc_wf_dir.mkdir(parents=True, exist_ok=True)
        esc_graph_file = esc_wf_dir / "workflow.graph.json"
        esc_graph = _base_graph(wf_id="sym-compiled")
        esc_graph["source_path"] = str(esc_graph_file)
        esc_graph_file.write_text(json.dumps(esc_graph), encoding="utf-8")
        (esc_wf_dir / "SKILL.md").symlink_to(outside)
        st_sib, p_sib = self._api("POST", "/api/workflows/validate", {"graph": esc_graph})
        self.assertEqual(st_sib, 403)
        self.assertEqual(p_sib["reason"], "PATH_TRAVERSAL_BLOCKED")
        g_edge_esc = _base_graph()
        g_edge_esc["edges"][0]["source_ref"] = {"file": str(outside), "line": 1, "end_line": 1, "sha256": "0" * 64}
        self.assertEqual(self._api("POST", "/api/workflows/validate", {"graph": g_edge_esc})[0], 403)


if __name__ == "__main__":
    unittest.main()
