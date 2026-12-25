#!/usr/bin/env python3
"""Empirical coexistence verification suite (TRACK_D0 §11.4, WP-COEXIST-VERIFY).

Exercises existing `agc_core` APIs and CLI end-to-end inside isolated temp dirs
and real `git worktree` sandboxes across all 5 coexistence pillars:
  1. Mode 1 — AGC Workflow-Led (structured workflow, bounded non-overridable gate,
     compact resolve/load across antigravity/codex/omp, bypass rejection).
  2. Mode 2 — External Workflow-Led (passive discover, 4-harness adapter
     deploy/verify/restore without mutating native config/permissions, offline
     work-package analytics confirming external completion != Review PASS and
     accurate E/M/U/NA/AU + review budget ledger audit).
  3. Mode 3 — skills_only (minimal zero-workflow profile resolve/load/discover).
  4. Parallel Git Worktrees & Multi-Worker Scope Isolation (real git worktrees
     sharing one central library, fail-closed TASK_MISMATCH/WORKSPACE_MISMATCH,
     and concurrent multi-worktree scoped trace analysis).
  5. Cross-Agent Handoff & Drift Detection (antigravity -> codex/omp compatible
     handoff, INCOMPATIBLE_HARNESS + CAPABILITY_MISMATCH rejection, DRIFTED on
     policy_doc or SKILL.md mutation).
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from agc_core import (  # noqa: E402
    WORKFLOW_GRAPH_SCHEMA,
    cli,
    load_workflow_context,
    load_workflow_flowchart,
    save_structured_workflow,
    validate_workflow_graph,
)
from agc_core.config_adapter import (  # noqa: E402
    deploy_adapter,
    detect_adapter,
    locate_adapter,
    restore_adapter,
    verify_adapter,
)
from agc_core.onboarding import check_external_workflow_import  # noqa: E402
from agc_core.resolver import AgcBlockedError  # noqa: E402


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _write_skill(
    root: Path,
    rel_dir: str,
    name: str,
    *,
    domains: list[str] | None = None,
    compatible_harnesses: list[str] | None = None,
    body: str = "# Skill\nFollow these concise guidelines.\n",
) -> Path:
    d = root / rel_dir
    d.mkdir(parents=True, exist_ok=True)
    dom_line = f"domains: [{', '.join(domains)}]\n" if domains else ""
    har_line = (
        f"compatible_harnesses: [{', '.join(compatible_harnesses)}]\n"
        if compatible_harnesses is not None
        else ""
    )
    path = d / "SKILL.md"
    path.write_text(
        f"---\nname: {name}\ndescription: {name} skill.\n{dom_line}{har_line}"
        f"metadata:\n  version: 1.0.0\n---\n\n{body}",
        encoding="utf-8",
    )
    return path


def _make_exe(path: Path, version: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\necho '{path.name} {version}'\n", encoding="utf-8")
    path.chmod(0o755)
    return path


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


def _write_jsonl(path: Path, rows: list[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    return path


def _run_git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(cwd), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip()


def _error_codes(validation: dict) -> set[str]:
    return {e["code"] for e in validation.get("errors", [])}


class CoexistenceModesTests(unittest.TestCase):
    """End-to-end empirical verification of AGC coexistence modes."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="agc-coexist-")).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir(parents=True)
        self.lib = self.tmp / "library"
        self.lib.mkdir(parents=True)
        self.work = self.tmp / "workspace"
        self.work.mkdir(parents=True)
        self.roots = {"library": self.lib}

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run_cli(self, argv: list[str], *, env_extra: dict[str, str] | None = None) -> tuple[int, dict, str]:
        env_patch = {"HOME": str(self.home), "TMPDIR": str(self.tmp)}
        if env_extra:
            env_patch.update(env_extra)
        stdout_buf = io.StringIO()
        stderr_buf = io.StringIO()
        with mock.patch.dict(os.environ, env_patch, clear=False):
            with contextlib.redirect_stdout(stdout_buf), contextlib.redirect_stderr(stderr_buf):
                code = cli.main(argv)
        raw = stdout_buf.getvalue()
        return code, json.loads(raw), raw

    def _setup_workflow_library(self, *, policy_text: str = "# Coexistence Rules\n") -> dict:
        _write_skill(
            self.lib,
            "skills/code-verify",
            "code-verify",
            domains=["development"],
            compatible_harnesses=["agy", "codex", "omp"],
        )
        _write_skill(
            self.lib,
            "skills/review-policy",
            "review-policy",
            domains=["development"],
            compatible_harnesses=["agy", "codex", "omp"],
        )
        (self.lib / "RULES.md").write_text(policy_text, encoding="utf-8")
        (self.lib / "catalog.json").write_text(
            json.dumps(
                {
                    "schema": "agc-catalog/v2",
                    "workflows": [],
                    "skill_roots": [{"source_root": "library", "subdir": "skills"}],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        (self.lib / "profile.json").write_text(
            json.dumps(
                {
                    "schema": "agc-profile/v1",
                    "profile_id": "coexist-workflow-led",
                    "mode": "skills_only",
                    "classification": None,
                    "routes": [],
                    "policy_docs": [
                        {
                            "id": "rules",
                            "label": "Governance Rules",
                            "source_root": "library",
                            "rel_path": "RULES.md",
                            "required": True,
                        }
                    ],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        graph = {
            "schema": WORKFLOW_GRAPH_SCHEMA,
            "workflow_id": "governed-dev",
            "name": "governed-dev",
            "description": "Bounded governed development workflow.",
            "version": "1.0.0",
            "kind": "domain-workflow",
            "domains": ["development"],
            "work_classes": ["development"],
            "authority_mode": "structured_ssot",
            "layer": "declared",
            "lossless_editable": True,
            "non_overridable": True,
            "required_harnesses": ["agy", "codex", "omp"],
            "required_tools": [],
            "required_gates": ["review_gate_1"],
            "policy_refs": ["rules"],
            "nodes": [
                _node("start", "start"),
                _node("implement", "stage", "Implement & Test"),
                _node("sk_verify", "skill_ref", "Code Verify", role="annotation", ref_id="code-verify"),
                _node("sk_review", "skill_ref", "Review Policy", role="annotation", ref_id="review-policy"),
                _node(
                    "review_gate_1",
                    "review_gate",
                    "Independent Review Gate",
                    max_rounds=8,
                    exit_condition="PASS or 8 rounds",
                    non_overridable=True,
                ),
                _node("end_ok", "end", "Accepted", outcome="complete"),
                _node("end_blocked", "end", "Blocked", outcome="blocked"),
            ],
            "edges": [
                _edge("start", "implement"),
                _edge("implement", "sk_verify", label="uses"),
                _edge("implement", "sk_review", label="uses"),
                _edge("implement", "review_gate_1"),
                _edge("review_gate_1", "end_ok", "branch", condition="PASS"),
                _edge(
                    "review_gate_1",
                    "implement",
                    "loop_back",
                    condition="CHANGES_REQUIRED",
                    bounded=True,
                    max_rounds=8,
                    exit_condition="PASS or 8 rounds",
                ),
                _edge("review_gate_1", "end_blocked", "fallback", condition="BLOCKED"),
            ],
            "undefined_branches": [],
            "parse_warnings": [],
        }
        save_structured_workflow(self.lib, self.roots, graph, register_in_catalog=True)
        (self.lib / "profile.json").write_text(
            json.dumps(
                {
                    "schema": "agc-profile/v1",
                    "profile_id": "coexist-workflow-led",
                    "mode": "workflow",
                    "classification": {
                        "field": "work_class",
                        "allowed_values": ["development", "docs"],
                    },
                    "routes": [
                        {
                            "id": "dev-route",
                            "when": {"class_in": ["development"]},
                            "workflows": ["governed-dev"],
                        }
                    ],
                    "policy_docs": [
                        {
                            "id": "rules",
                            "label": "Governance Rules",
                            "source_root": "library",
                            "rel_path": "RULES.md",
                            "required": True,
                        }
                    ],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        return graph

    def _setup_handoff_library(self, *, include_agy_only: bool = False) -> Path:
        _write_skill(
            self.lib,
            "skills/shared-verify",
            "shared-verify",
            domains=["development"],
            compatible_harnesses=["agy", "codex", "omp"],
        )
        req_skills = ["shared-verify"]
        if include_agy_only:
            _write_skill(
                self.lib,
                "skills/agy-only-tool",
                "agy-only-tool",
                domains=["development"],
                compatible_harnesses=["agy"],
            )
            req_skills.append("agy-only-tool")
        _write_skill(
            self.lib,
            "workflows/dev-wf",
            "dev-wf",
            domains=["development"],
            body="# Dev Workflow\n1. Execute task.\n2. Verify.\n",
        )
        rules_path = self.lib / "RULES.md"
        rules_path.write_text("# Shared Governance Rules v1\n", encoding="utf-8")
        (self.lib / "catalog.json").write_text(
            json.dumps(
                {
                    "schema": "agc-catalog/v2",
                    "workflows": [
                        {
                            "name": "dev-wf",
                            "kind": "domain-workflow",
                            "domains": ["development"],
                            "work_classes": ["development"],
                            "required_skills": req_skills,
                            "source_root": "library",
                            "rel_path": "workflows/dev-wf/SKILL.md",
                        }
                    ],
                    "skill_roots": [{"source_root": "library", "subdir": "skills"}],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        (self.lib / "profile.json").write_text(
            json.dumps(
                {
                    "schema": "agc-profile/v1",
                    "profile_id": "handoff-profile",
                    "mode": "workflow",
                    "classification": {
                        "field": "work_class",
                        "allowed_values": ["development"],
                    },
                    "routes": [
                        {
                            "id": "dev",
                            "when": {"class_in": ["development"]},
                            "workflows": ["dev-wf"],
                        }
                    ],
                    "policy_docs": [
                        {
                            "id": "rules",
                            "label": "Rules",
                            "source_root": "library",
                            "rel_path": "RULES.md",
                            "required": True,
                        }
                    ],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        return rules_path

    # ------------------------------------------------------------------
    # Pillar 1: Mode 1 — AGC Workflow-Led
    # ------------------------------------------------------------------
    def test_01_mode1_agc_workflow_led_and_non_overridable_gates(self) -> None:
        base_graph = self._setup_workflow_library()
        ctx = load_workflow_context(self.lib, self.roots)
        loaded_graph = load_workflow_flowchart(self.lib, self.roots, "governed-dev")
        val = validate_workflow_graph(
            loaded_graph,
            catalog=ctx["catalog"],
            profile=ctx["profile"],
            trusted_roots=self.roots,
            source_file=loaded_graph["source_path"],
        )
        self.assertEqual(val["status"], "VALID", val["errors"])
        self.assertTrue(val["valid"])
        self.assertEqual(val["summary"]["error_count"], 0)

        code_wv, out_wv, _ = self._run_cli(
            [
                "--library", str(self.lib),
                "workflow", "validate",
                "--workflow", "governed-dev",
                "--harness", "codex",
            ]
        )
        self.assertEqual(code_wv, 0)
        self.assertEqual(out_wv["status"], "VALID")
        self.assertEqual(out_wv["summary"]["error_count"], 0)

        # (a) Dropping the non_overridable gate MUST fail NON_OVERRIDABLE_CONFLICT.
        dropped = json.loads(json.dumps(loaded_graph))
        dropped["nodes"] = [n for n in dropped["nodes"] if n["id"] != "review_gate_1"]
        dropped["edges"] = [
            e for e in dropped["edges"] if e["from"] != "review_gate_1" and e["to"] != "review_gate_1"
        ]
        dropped["edges"].append(_edge("implement", "end_ok"))
        val_dropped = validate_workflow_graph(
            dropped,
            catalog=ctx["catalog"],
            profile=ctx["profile"],
            baseline_graph=base_graph,
            check_compiled_md=False,
        )
        self.assertFalse(val_dropped["valid"])
        self.assertIn("NON_OVERRIDABLE_CONFLICT", _error_codes(val_dropped))

        # (b) Clearing non_overridable on baseline-protected gate MUST fail NON_OVERRIDABLE_CONFLICT.
        cleared = json.loads(json.dumps(loaded_graph))
        for node in cleared["nodes"]:
            if node["id"] == "review_gate_1":
                node["non_overridable"] = False
        val_cleared = validate_workflow_graph(
            cleared,
            catalog=ctx["catalog"],
            profile=ctx["profile"],
            baseline_graph=base_graph,
            check_compiled_md=False,
        )
        self.assertFalse(val_cleared["valid"])
        self.assertIn("NON_OVERRIDABLE_CONFLICT", _error_codes(val_cleared))

        # (c) Adding a bypass edge around review_gate_1 to normal end MUST fail NON_OVERRIDABLE_CONFLICT.
        bypassed = json.loads(json.dumps(loaded_graph))
        bypassed["edges"].append(_edge("implement", "end_ok", "branch", condition="SKIP"))
        val_bypassed = validate_workflow_graph(
            bypassed,
            catalog=ctx["catalog"],
            profile=ctx["profile"],
            baseline_graph=base_graph,
            check_compiled_md=False,
        )
        self.assertFalse(val_bypassed["valid"])
        self.assertIn("NON_OVERRIDABLE_CONFLICT", _error_codes(val_bypassed))

        # Compact resolve -> compact load across antigravity, codex, and omp.
        for harness in ("antigravity", "codex", "omp"):
            state_path = self.work / f"mode1-{harness}.json"
            task = {
                "task_id": f"m1-{harness}",
                "work_class": "development",
                "domains": ["development"],
                "workspace": str(self.work),
                "harness": harness,
            }
            c_res, out_res, raw_res = self._run_cli(
                [
                    "--library", str(self.lib),
                    "resolve",
                    "--task-json", json.dumps(task),
                    "--compact",
                    "--save", str(state_path),
                ]
            )
            self.assertEqual(c_res, 0)
            self.assertEqual(out_res["status"], "RESOLVED")
            self.assertFalse(out_res["is_authorization_or_pass"])
            self.assertEqual(len(raw_res.strip().splitlines()), 1)

            c_load, out_load, raw_load = self._run_cli(
                [
                    "--library", str(self.lib),
                    "load",
                    "--state", str(state_path),
                    "--task-id", f"m1-{harness}",
                    "--workspace", str(self.work),
                    "--harness", harness,
                    "--compact",
                ]
            )
            self.assertEqual(c_load, 0)
            self.assertEqual(out_load["status"], "LOADED")
            self.assertTrue(out_load["governance_current"])
            self.assertFalse(out_load["is_authorization_or_pass"])
            self.assertEqual(len(raw_load.strip().splitlines()), 1)

    # ------------------------------------------------------------------
    # Pillar 2: Mode 2 — External Workflow-Led
    # ------------------------------------------------------------------
    def test_02_mode2_external_workflow_led_adapters_and_passive_discover(self) -> None:
        self._setup_workflow_library()
        c_disc, out_disc, _ = self._run_cli(
            [
                "--library", str(self.lib),
                "discover",
                "--domain", "development",
                "--harness", "codex",
            ]
        )
        self.assertEqual(c_disc, 0)
        names = {s["name"] for s in out_disc["skills"]}
        self.assertIn("code-verify", names)
        self.assertIn("review-policy", names)

        # Fake CLI binaries + isolated native config/permission files that must never be mutated.
        cli_bin = _make_exe(self.home / ".local" / "bin" / "agc", "0.6.0-coexist")
        skill_file = (
            self.home / ".local" / "share" / "agc" / "current" / "skills" / "agc-integration" / "SKILL.md"
        )
        skill_file.parent.mkdir(parents=True, exist_ok=True)
        skill_file.write_text("---\nname: agc-integration\ndescription: Shared.\n---\n# AGC\n", encoding="utf-8")
        bins = {
            "agy": str(_make_exe(self.tmp / "bin" / "agy", "1.5.29")),
            "codex": str(_make_exe(self.tmp / "bin" / "codex", "0.171.0")),
            "omp": str(_make_exe(self.tmp / "bin" / "omp", "19.1.1")),
            "claude": str(_make_exe(self.tmp / "bin" / "claude", "2.1.332")),
        }
        versions = {"agy": "1.5.29", "codex": "0.171.0", "omp": "19.1.1", "claude": "2.1.332"}

        protected_configs = {
            self.home / ".gemini" / "antigravity-cli" / "settings.json": b'{"permissions":{"allow":["read_file"]}}\n',
            self.home / ".codex" / "config.toml": b'sandbox_mode = "read-only"\n',
            self.home / ".omp" / "agent" / "agent.yml": b"provider: readonly\n",
            self.home / ".claude" / "settings.json": b'{"permissions":{"deny":["Bash"]}}\n',
        }
        protected_hashes = {}
        for cfg_path, cfg_bytes in protected_configs.items():
            cfg_path.parent.mkdir(parents=True, exist_ok=True)
            cfg_path.write_bytes(cfg_bytes)
            protected_hashes[cfg_path] = _sha256_bytes(cfg_bytes)

        det_agy = detect_adapter(
            "antigravity",
            home_dir=self.home,
            which_fn=lambda cmd: bins.get(cmd),
            version_fn=lambda p: versions.get(Path(p).name),
        )
        self.assertTrue(det_agy["native_config"]["settings_json_exists"])
        self.assertEqual(
            det_agy["native_config"]["settings_json_path"],
            str(self.home / ".gemini" / "antigravity-cli" / "settings.json"),
        )

        entry_specs = {
            "antigravity": self.home / ".gemini" / "config" / "GEMINI.md",
            "codex": self.home / ".codex" / "AGENTS.md",
            "omp": self.home / ".omp" / "agent" / "AGENTS.md",
            "claude": self.home / ".claude" / "CLAUDE.md",
        }
        backup_root = self.tmp / "adapter-backups"

        for agent, entry_path in entry_specs.items():
            entry_path.parent.mkdir(parents=True, exist_ok=True)
            original_text = f"# Existing {agent} Rules\nOwner unmanaged instruction.\n"
            entry_path.write_text(original_text, encoding="utf-8")
            before_bytes = entry_path.read_bytes()

            dep = deploy_adapter(
                agent,
                scope="global",
                home_dir=self.home,
                cli_path=cli_bin,
                skill_path=skill_file,
                profile_id="external-orch-mode2",
                confirm=True,
                backup_dir=backup_root,
            )
            self.assertEqual(dep["status"], "DEPLOYED")
            deployed_text = entry_path.read_text(encoding="utf-8")
            self.assertIn("Owner unmanaged instruction.", deployed_text)
            self.assertIn("AGC:BEGIN", deployed_text)
            self.assertIn("AGC:END", deployed_text)

            ver = verify_adapter(
                agent,
                scope="global",
                home_dir=self.home,
                cli_path=cli_bin,
                skill_path=skill_file,
                which_fn=lambda cmd: bins.get(cmd),
                version_fn=lambda p: versions.get(Path(p).name),
            )
            self.assertEqual(ver["status"], "configured", ver)
            self.assertEqual(ver["verification_state"], "unverified", ver)

            ver_file = self.tmp / f"verify-{agent}.json"
            ver_rec = verify_adapter(
                agent,
                scope="global",
                home_dir=self.home,
                cli_path=cli_bin,
                skill_path=skill_file,
                record=True,
                confirm=True,
                verification_level="static_wiring",
                verification_file=ver_file,
                evidence_ref=f"test_02:{agent}",
                which_fn=lambda cmd: bins.get(cmd),
                version_fn=lambda p: versions.get(Path(p).name),
            )
            self.assertEqual(ver_rec["status"], "wiring_verified", ver_rec)
            self.assertEqual(ver_rec["verification_level"], "static_wiring", ver_rec)
            self.assertEqual(ver_rec["verification_state"], "unverified", ver_rec)
            self.assertFalse(ver_rec["live_execution_verified"])

            for cfg_path, expected_sha in protected_hashes.items():
                self.assertEqual(_sha256_file(cfg_path), expected_sha, f"{cfg_path} mutated during {agent} deploy")

            res = restore_adapter(dep["backup_id"], backup_dir=backup_root)
            self.assertEqual(res["status"], "RESTORED")
            self.assertEqual(entry_path.read_bytes(), before_bytes)

            for cfg_path, expected_sha in protected_hashes.items():
                self.assertEqual(_sha256_file(cfg_path), expected_sha, f"{cfg_path} mutated during {agent} restore")

        # Precedence-shadowing conflict check: Codex AGENTS.override.md shadows AGENTS.md and blocks deploy.
        proj_ovr = self.tmp / "proj-override"
        (proj_ovr / ".git").mkdir(parents=True)
        (proj_ovr / "AGENTS.md").write_text("# Base AGENTS\n", encoding="utf-8")
        (proj_ovr / "AGENTS.override.md").write_text("# Shadow Override\n", encoding="utf-8")
        loc_ovr = locate_adapter("codex", scope="project", project_dir=proj_ovr, home_dir=self.home)
        self.assertTrue(
            any(c["code"] == "NATIVE_OVERRIDE_SHADOWS_ENTRY" and c["severity"] == "blocking" for c in loc_ovr["conflicts"]),
            loc_ovr["conflicts"],
        )
        with self.assertRaises(AgcBlockedError) as ovr_ctx:
            deploy_adapter(
                "codex",
                scope="project",
                project_dir=proj_ovr,
                home_dir=self.home,
                cli_path=cli_bin,
                skill_path=skill_file,
                confirm=True,
                backup_dir=backup_root,
            )
        self.assertEqual(ovr_ctx.exception.reason, "NATIVE_OVERRIDE_SHADOWS_ENTRY")

        # External-led governance protections verifiable in passive core:
        # (a) Attempting to disable fail-closed enforcement in profile.json fails BLOCKED (INVALID_PROFILE).
        bad_lib = self.tmp / "lib-fail-open"
        bad_lib.mkdir(parents=True)
        (bad_lib / "catalog.json").write_text(
            json.dumps({"schema": "agc-catalog/v2", "workflows": [], "skill_roots": []}),
            encoding="utf-8",
        )
        (bad_lib / "profile.json").write_text(
            json.dumps(
                {
                    "schema": "agc-profile/v1",
                    "profile_id": "attempt-fail-open",
                    "mode": "skills_only",
                    "fail_closed": False,
                    "classification": None,
                    "routes": [],
                    "policy_docs": [],
                }
            ),
            encoding="utf-8",
        )
        rc_fo, out_fo, _ = self._run_cli(
            [
                "--library", str(bad_lib),
                "resolve",
                "--task-json", json.dumps({"task_id": "fo-1", "workspace": str(self.work)}),
            ]
        )
        self.assertEqual(rc_fo, 1)
        self.assertEqual(out_fo["status"], "BLOCKED")
        self.assertEqual(out_fo["reason"], "INVALID_PROFILE")

        # (b) External workflow mentioning review without a non_overridable gate triggers explicit warning.
        ext_wf_dir = self.tmp / "ext-wf"
        ext_wf_dir.mkdir(parents=True)
        ext_wf = ext_wf_dir / "external-flow.md"
        ext_wf.write_text(
            "---\nname: external-flow\nlicense: MIT\nauthor: external-orch\n---\n"
            "# External Flow\n1. Implement.\n2. Review step.\n",
            encoding="utf-8",
        )
        imp = check_external_workflow_import(ext_wf, allowed_root=ext_wf_dir)
        self.assertTrue(imp["ok"])
        self.assertIn("MISSING_NON_OVERRIDABLE_GATE_WARNING", {w["code"] for w in imp["warnings"]})

    def test_03_mode2_external_orchestrator_offline_audit_and_budget_invariants(self) -> None:
        checks_path = REPO_ROOT / "examples" / "analytics" / "example-native-md-checks.json"
        repo_dir = self.tmp / "ext-orch-repo"
        repo_dir.mkdir(parents=True)

        # (a) External completion WITHOUT independent reviewer -> review gate MUST be M (never auto-PASS).
        no_review_trace = _write_jsonl(
            self.tmp / "ext_no_review.jsonl",
            [
                {"timestamp": "2026-12-25T10:00:00Z", "type": "session_meta", "payload": {"id": "ext-w1", "cwd": str(repo_dir)}},
                {"timestamp": "2026-12-25T10:00:01Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
                {
                    "timestamp": "2026-12-25T10:00:05Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "t1",
                        "item": {
                            "type": "FileChange",
                            "id": "fc-1",
                            "cwd": str(repo_dir),
                            "status": "completed",
                            "changes": [{"path": str(repo_dir / "feature.py"), "kind": "update"}],
                        },
                    },
                },
                {
                    "timestamp": "2026-12-25T10:00:10Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "t1",
                        "item": {
                            "type": "CommandExecution",
                            "id": "cmd-test",
                            "started_at": "2026-12-25T10:00:06Z",
                            "command": "pytest -q",
                            "cwd": str(repo_dir),
                            "status": "completed",
                            "exit_code": 0,
                            "aggregated_output": "3 passed\n",
                        },
                    },
                },
                {"timestamp": "2026-12-25T10:00:15Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1"}},
            ],
        )
        rc_nr, rep_nr, _ = self._run_cli(
            [
                "analyze",
                "--input", str(no_review_trace),
                "--checks", str(checks_path),
                "--work-package", "WP-EXT-NO-REV",
                "--project-root", str(repo_dir),
                "--output-format", "json",
            ]
        )
        self.assertEqual(rc_nr, 0)
        opps_nr = {o["id"]: o for o in rep_nr["opportunities"]}
        self.assertEqual(opps_nr["tests_pass_after_final_edit"]["status"], "E")
        self.assertEqual(opps_nr["manifest_read_before_reviewer"]["status"], "M")
        counts_nr = rep_nr["summary"]["counts"]
        self.assertEqual(counts_nr["E"] + counts_nr["M"] + counts_nr["U"], counts_nr["A"])

        # (b) Full external-orchestrated WP with R1 CHANGES_REQUIRED -> fix -> test -> R2 PASS
        #     and V2.1+ 5-line cumulative review-budget ledger (2/3/8).
        worker_trace = _write_jsonl(
            self.tmp / "ext_worker.jsonl",
            [
                {"timestamp": "2026-12-25T11:00:00Z", "type": "session_meta", "payload": {"id": "ext-worker", "cwd": str(repo_dir)}},
                {"timestamp": "2026-12-25T11:00:01Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
                {
                    "timestamp": "2026-12-25T11:00:10Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "t1",
                        "item": {
                            "type": "FileChange",
                            "id": "fc-fix",
                            "cwd": str(repo_dir),
                            "status": "completed",
                            "changes": [{"path": str(repo_dir / "feature.py"), "kind": "update"}],
                        },
                    },
                },
                {
                    "timestamp": "2026-12-25T11:00:20Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "t1",
                        "item": {
                            "type": "CommandExecution",
                            "id": "cmd-test-2",
                            "started_at": "2026-12-25T11:00:12Z",
                            "command": "pytest -q",
                            "cwd": str(repo_dir),
                            "status": "completed",
                            "exit_code": 0,
                            "aggregated_output": "5 passed\n",
                        },
                    },
                },
                {"timestamp": "2026-12-25T11:00:25Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1"}},
            ],
        )
        reviewer_trace = _write_jsonl(
            self.tmp / "ext_reviewer.jsonl",
            [
                {"timestamp": "2026-12-25T11:01:00Z", "type": "session_meta", "payload": {"id": "ext-reviewer", "cwd": str(repo_dir)}},
                {"timestamp": "2026-12-25T11:01:01Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
                {
                    "timestamp": "2026-12-25T11:01:05Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "t1",
                        "item": {
                            "type": "CommandExecution",
                            "id": "cmd-read-manifest",
                            "command": f"cat {repo_dir}/skills/review-routing/review-models.yaml",
                            "cwd": str(repo_dir),
                            "status": "completed",
                            "exit_code": 0,
                            "aggregated_output": "version: 1.9.1\n",
                            "parsed_cmd": [{"type": "read", "path": f"{repo_dir}/skills/review-routing/review-models.yaml"}],
                        },
                    },
                },
                {
                    "timestamp": "2026-12-25T11:01:15Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "t1",
                        "item": {
                            "type": "CommandExecution",
                            "id": "cmd-rev-r2",
                            "started_at": "2026-12-25T11:01:06Z",
                            "command": "omp --model kimi-code/k3.1-pro --thinking high --print",
                            "cwd": str(repo_dir),
                            "status": "completed",
                            "exit_code": 0,
                            "aggregated_output": "Verdict: PASS\n",
                        },
                    },
                },
                {"timestamp": "2026-12-25T11:01:20Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1"}},
            ],
        )
        target_sha = "1111111111111111111111111111111111111111"
        review_ledger = self.tmp / "ext_review_ledger.md"
        review_ledger.write_text(
            f"Review: Pre-PR | {target_sha} | Worker | Tier/type: L2\n"
            "Run & Model: sess-r2 | exit=0 | requested kimi-code/k3.1-pro/high, observed kimi-code/k3.1-pro/high\n"
            "Outcome & Coverage: PASS | full diff & tests verified, no truncation\n"
            "Rounds & Pools: 2/3/8; approach: original; kimi_code; temp-recovery: unused; invalid-retry: unused; invocations 2/8\n"
            "Notes & Blockers: R1 CHANGES_REQUIRED resolved | none | PASS\n",
            encoding="utf-8",
        )
        rc_ok, rep_ok, _ = self._run_cli(
            [
                "analyze",
                "--input", str(worker_trace),
                "--input", str(reviewer_trace),
                "--checks", str(checks_path),
                "--work-package", "WP-EXT-OK",
                "--project-root", str(repo_dir),
                "--review-record", str(review_ledger),
                "--target-revision", target_sha,
                "--output-format", "json",
            ]
        )
        self.assertEqual(rc_ok, 0)
        opps_ok = {o["id"]: o for o in rep_ok["opportunities"]}
        self.assertEqual(opps_ok["tests_pass_after_final_edit"]["status"], "E")
        self.assertEqual(opps_ok["manifest_read_before_reviewer"]["status"], "E")
        counts_ok = rep_ok["summary"]["counts"]
        self.assertEqual(counts_ok["E"] + counts_ok["M"] + counts_ok["U"], counts_ok["A"])
        assessments = rep_ok["review_record_assessments"]
        self.assertEqual(len(assessments), 1)
        self.assertEqual(assessments[0]["outcome"], "PASS")
        self.assertEqual(assessments[0]["revision_status"], "matched")

        # (b2) Declared review-record with mismatched revision MUST downgrade to U
        #      (REVISION_DIFFERS_NEEDS_ASSESSMENT) rather than certifying target_revision.
        rc_mis, rep_mis, _ = self._run_cli(
            [
                "analyze",
                "--input", str(worker_trace),
                "--input", str(reviewer_trace),
                "--checks", str(checks_path),
                "--work-package", "WP-EXT-REV-MISMATCH",
                "--project-root", str(repo_dir),
                "--review-record", str(review_ledger),
                "--target-revision", "2222222222222222222222222222222222222222",
                "--output-format", "json",
            ]
        )
        self.assertEqual(rc_mis, 0)
        mis_assess = rep_mis["review_record_assessments"]
        self.assertEqual(len(mis_assess), 1)
        self.assertEqual(mis_assess[0]["status"], "U")
        self.assertEqual(mis_assess[0]["revision_status"], "revision_differs_needs_assessment")
        self.assertEqual(mis_assess[0]["reason_code"], "REVISION_DIFFERS_NEEDS_ASSESSMENT")

        # (b3) Guardian / auto-review sidecar subagent trace is excluded from primary_harnesses
        #      and cannot grant E PASS credit to the parent work package.
        sidecar_trace = _write_jsonl(
            self.tmp / "ext_sidecar.jsonl",
            [
                {
                    "timestamp": "2026-12-25T11:02:00Z",
                    "type": "session_meta",
                    "payload": {
                        "id": "ext-guardian",
                        "cwd": str(repo_dir),
                        "source": {"subagent": {"other": "guardian"}},
                    },
                },
                {"timestamp": "2026-12-25T11:02:01Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
                {
                    "timestamp": "2026-12-25T11:02:05Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "t1",
                        "item": {
                            "type": "CommandExecution",
                            "id": "cmd-sidecar-rev",
                            "command": "omp --model kimi-code/k3.1-pro --print",
                            "cwd": str(repo_dir),
                            "status": "completed",
                            "exit_code": 0,
                            "aggregated_output": "Verdict: PASS\n",
                        },
                    },
                },
                {"timestamp": "2026-12-25T11:02:10Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1"}},
            ],
        )
        rc_sc, rep_sc, _ = self._run_cli(
            [
                "analyze",
                "--input", str(sidecar_trace),
                "--input", str(no_review_trace),
                "--checks", str(checks_path),
                "--work-package", "WP-EXT-SIDECAR",
                "--project-root", str(repo_dir),
                "--output-format", "json",
            ]
        )
        self.assertEqual(rc_sc, 0)
        self.assertIn("ext-guardian", rep_sc["excluded_sidecar_sessions"])
        opps_sc = {o["id"]: o for o in rep_sc["opportunities"]}
        self.assertEqual(opps_sc["manifest_read_before_reviewer"]["status"], "M")

        # (c) Denominator hygiene: read-only session -> write-gated checks are NA (excluded from A).
        ro_trace = _write_jsonl(
            self.tmp / "ext_readonly.jsonl",
            [
                {"timestamp": "2026-12-25T12:00:00Z", "type": "session_meta", "payload": {"id": "ext-ro", "cwd": str(repo_dir)}},
                {"timestamp": "2026-12-25T12:00:01Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
                {
                    "timestamp": "2026-12-25T12:00:05Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "t1",
                        "item": {
                            "type": "CommandExecution",
                            "id": "cmd-read-only",
                            "command": f"cat {repo_dir}/README.md",
                            "cwd": str(repo_dir),
                            "status": "completed",
                            "exit_code": 0,
                            "aggregated_output": "# Readme\n",
                            "parsed_cmd": [{"type": "read", "path": f"{repo_dir}/README.md"}],
                        },
                    },
                },
                {"timestamp": "2026-12-25T12:00:10Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1"}},
            ],
        )
        rc_ro, rep_ro, _ = self._run_cli(
            [
                "analyze",
                "--input", str(ro_trace),
                "--checks", str(checks_path),
                "--work-package", "WP-EXT-RO",
                "--project-root", str(repo_dir),
                "--output-format", "json",
            ]
        )
        self.assertEqual(rc_ro, 0)
        opps_ro = {o["id"]: o for o in rep_ro["opportunities"]}
        self.assertEqual(opps_ro["tests_pass_after_final_edit"]["status"], "NA")
        self.assertEqual(opps_ro["manifest_read_before_reviewer"]["status"], "NA")
        self.assertGreaterEqual(rep_ro["summary"]["counts"]["NA"], 2)

        # (d) Incomplete session -> write-gated checks conservatively AU/U (never E).
        inc_trace = _write_jsonl(
            self.tmp / "ext_incomplete.jsonl",
            [
                {"timestamp": "2026-12-25T12:30:00Z", "type": "session_meta", "payload": {"id": "ext-inc", "cwd": str(repo_dir)}},
                {"timestamp": "2026-12-25T12:30:01Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
                {
                    "timestamp": "2026-12-25T12:30:05Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "t1",
                        "item": {
                            "type": "FileChange",
                            "id": "fc-inc",
                            "cwd": str(repo_dir),
                            "status": "completed",
                            "changes": [{"path": str(repo_dir / "wip.py"), "kind": "update"}],
                        },
                    },
                },
            ],
        )
        rc_inc, rep_inc, _ = self._run_cli(
            [
                "analyze",
                "--input", str(inc_trace),
                "--checks", str(checks_path),
                "--work-package", "WP-EXT-INC",
                "--project-root", str(repo_dir),
                "--output-format", "json",
            ]
        )
        self.assertEqual(rc_inc, 0)
        opps_inc = {o["id"]: o for o in rep_inc["opportunities"]}
        self.assertIn(opps_inc["tests_pass_after_final_edit"]["status"], {"AU", "U"})
        self.assertIn(opps_inc["manifest_read_before_reviewer"]["status"], {"AU", "U"})
        self.assertEqual(rep_inc["summary"]["counts"]["E"], 0)

    # ------------------------------------------------------------------
    # Pillar 3: Mode 3 — skills_only
    # ------------------------------------------------------------------
    def test_04_mode3_skills_only_zero_workflow_coupling(self) -> None:
        _write_skill(
            self.lib,
            "skills/concise-notes",
            "concise-notes",
            domains=["writing"],
            compatible_harnesses=["agy", "codex", "omp"],
        )
        (self.lib / "catalog.json").write_text(
            json.dumps(
                {
                    "schema": "agc-catalog/v2",
                    "workflows": [],
                    "skill_roots": [{"source_root": "library", "subdir": "skills"}],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        (self.lib / "profile.json").write_text(
            json.dumps(
                {
                    "schema": "agc-profile/v1",
                    "profile_id": "minimal-skills-only",
                    "mode": "skills_only",
                    "classification": None,
                    "routes": [],
                    "policy_docs": [],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        c_disc, out_disc, _ = self._run_cli(["--library", str(self.lib), "discover", "--domain", "writing"])
        self.assertEqual(c_disc, 0)
        self.assertEqual([s["name"] for s in out_disc["skills"]], ["concise-notes"])

        state_path = self.work / "skills-only.json"
        c_res, out_res, _ = self._run_cli(
            [
                "--library", str(self.lib),
                "resolve",
                "--task-json", json.dumps(
                    {
                        "task_id": "so-1",
                        "workspace": str(self.work),
                        "selected_skills": ["concise-notes"],
                    }
                ),
                "--save", str(state_path),
            ]
        )
        self.assertEqual(c_res, 0)
        self.assertEqual(out_res["status"], "RESOLVED")
        self.assertEqual(out_res["governance_mode"], "skills_only")
        self.assertEqual(out_res["workflows"], [])
        self.assertEqual([s["name"] for s in out_res["selected_skills"]], ["concise-notes"])
        self.assertTrue(out_res["selected_skills"][0]["sha256"])

        c_load, out_load, _ = self._run_cli(
            [
                "--library", str(self.lib),
                "load",
                "--state", str(state_path),
                "--task-id", "so-1",
                "--workspace", str(self.work),
            ]
        )
        self.assertEqual(c_load, 0)
        self.assertEqual(out_load["status"], "LOADED")
        self.assertEqual(out_load["governance_mode"], "skills_only")
        self.assertEqual(out_load["state"]["workflows"], [])
        self.assertTrue(out_load["integrity_ok"])

    # ------------------------------------------------------------------
    # Pillar 4: Parallel Git Worktrees & Multi-Worker Scope Isolation
    # ------------------------------------------------------------------
    def test_05_parallel_git_worktrees_and_multi_worker_scope_isolation(self) -> None:
        self._setup_handoff_library()
        repo = self.tmp / "multi-wt-repo"
        repo.mkdir(parents=True)
        _run_git(repo, "init", "-q")
        _run_git(repo, "config", "user.email", "test@example.com")
        _run_git(repo, "config", "user.name", "Test User")
        (repo / "README.md").write_text("# Multi-worktree test repo\n", encoding="utf-8")
        _run_git(repo, "add", "README.md")
        _run_git(repo, "commit", "-q", "-m", "initial")

        wt_a = (self.tmp / "wt-a").resolve()
        wt_b = (self.tmp / "wt-b").resolve()
        _run_git(repo, "worktree", "add", "-q", "-b", "feat/wt-a", str(wt_a))
        _run_git(repo, "worktree", "add", "-q", "-b", "feat/wt-b", str(wt_b))

        snap_a = wt_a / ".agc" / "tasks" / "task-a.json"
        snap_b = wt_b / ".agc" / "tasks" / "task-b.json"

        for tid, wt, snap, harness in (
            ("task-a", wt_a, snap_a, "antigravity"),
            ("task-b", wt_b, snap_b, "codex"),
        ):
            rc, out, _ = self._run_cli(
                [
                    "--library", str(self.lib),
                    "resolve",
                    "--task-json", json.dumps(
                        {
                            "task_id": tid,
                            "work_class": "development",
                            "domains": ["development"],
                            "workspace": str(wt),
                            "harness": harness,
                        }
                    ),
                    "--save", str(snap),
                ]
            )
            self.assertEqual(rc, 0)
            self.assertEqual(out["status"], "RESOLVED")

        # Each snapshot loads cleanly in its own worktree & task_id.
        rc_a, out_a, _ = self._run_cli(
            ["--library", str(self.lib), "load", "--state", str(snap_a), "--task-id", "task-a", "--workspace", str(wt_a)]
        )
        self.assertEqual(rc_a, 0)
        self.assertEqual(out_a["status"], "LOADED")
        rc_b, out_b, _ = self._run_cli(
            ["--library", str(self.lib), "load", "--state", str(snap_b), "--task-id", "task-b", "--workspace", str(wt_b)]
        )
        self.assertEqual(rc_b, 0)
        self.assertEqual(out_b["status"], "LOADED")

        # Cross-worktree & cross-task loads MUST fail closed (exit 1, BLOCKED).
        rc_ws_ab, out_ws_ab, _ = self._run_cli(
            ["--library", str(self.lib), "load", "--state", str(snap_a), "--task-id", "task-a", "--workspace", str(wt_b)]
        )
        self.assertEqual(rc_ws_ab, 1)
        self.assertEqual(out_ws_ab["status"], "BLOCKED")
        self.assertEqual(out_ws_ab["reason"], "WORKSPACE_MISMATCH")

        rc_tid_ab, out_tid_ab, _ = self._run_cli(
            ["--library", str(self.lib), "load", "--state", str(snap_a), "--task-id", "task-b", "--workspace", str(wt_a)]
        )
        self.assertEqual(rc_tid_ab, 1)
        self.assertEqual(out_tid_ab["status"], "BLOCKED")
        self.assertEqual(out_tid_ab["reason"], "TASK_MISMATCH")

        rc_ws_ba, out_ws_ba, _ = self._run_cli(
            ["--library", str(self.lib), "load", "--state", str(snap_b), "--task-id", "task-b", "--workspace", str(wt_a)]
        )
        self.assertEqual(rc_ws_ba, 1)
        self.assertEqual(out_ws_ba["status"], "BLOCKED")
        self.assertEqual(out_ws_ba["reason"], "WORKSPACE_MISMATCH")

        # Concurrent multi-worktree trace analysis isolation.
        checks_path = REPO_ROOT / "examples" / "analytics" / "example-native-md-checks.json"
        trace_a = _write_jsonl(
            self.tmp / "wt_a.jsonl",
            [
                {"timestamp": "2026-12-25T13:00:00Z", "type": "session_meta", "payload": {"id": "sess-wt-a", "cwd": str(wt_a)}},
                {"timestamp": "2026-12-25T13:00:01Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
                {
                    "timestamp": "2026-12-25T13:00:05Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "t1",
                        "item": {
                            "type": "FileChange",
                            "id": "fc-a",
                            "cwd": str(wt_a),
                            "status": "completed",
                            "changes": [{"path": str(wt_a / "app.py"), "kind": "update"}],
                        },
                    },
                },
                {
                    "timestamp": "2026-12-25T13:00:10Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "t1",
                        "item": {
                            "type": "CommandExecution",
                            "id": "cmd-a-test",
                            "started_at": "2026-12-25T13:00:06Z",
                            "command": f"cd {wt_a} && pytest -q",
                            "cwd": str(wt_a),
                            "status": "completed",
                            "exit_code": 0,
                            "aggregated_output": "2 passed\n",
                        },
                    },
                },
                {
                    "timestamp": "2026-12-25T13:00:15Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "t1",
                        "item": {
                            "type": "CommandExecution",
                            "id": "cmd-a-read",
                            "command": f"cat {wt_a}/skills/review-routing/review-models.yaml",
                            "cwd": str(wt_a),
                            "status": "completed",
                            "exit_code": 0,
                            "aggregated_output": "version: 1.9.1\n",
                            "parsed_cmd": [{"type": "read", "path": f"{wt_a}/skills/review-routing/review-models.yaml"}],
                        },
                    },
                },
                {
                    "timestamp": "2026-12-25T13:00:25Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "t1",
                        "item": {
                            "type": "CommandExecution",
                            "id": "cmd-a-rev",
                            "started_at": "2026-12-25T13:00:16Z",
                            "command": f"omp --cwd {wt_a} --print",
                            "cwd": str(wt_a),
                            "status": "completed",
                            "exit_code": 0,
                            "aggregated_output": "Verdict: PASS\n",
                        },
                    },
                },
                {"timestamp": "2026-12-25T13:00:30Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1"}},
            ],
        )
        # Concurrent disjoint incomplete session in wt-b (structured FileChange only -> eligible for exemption).
        trace_b_inc = _write_jsonl(
            self.tmp / "wt_b_inc.jsonl",
            [
                {"timestamp": "2026-12-25T13:00:02Z", "type": "session_meta", "payload": {"id": "sess-wt-b-inc", "cwd": str(wt_b)}},
                {"timestamp": "2026-12-25T13:00:03Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
                {
                    "timestamp": "2026-12-25T13:00:08Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "t1",
                        "item": {
                            "type": "FileChange",
                            "id": "fc-b-inc",
                            "cwd": str(wt_b),
                            "status": "completed",
                            "changes": [{"path": str(wt_b / "wip.py"), "kind": "update"}],
                        },
                    },
                },
            ],
        )
        # Concurrent completed session in wt-b with failing test and no reviewer.
        trace_b = _write_jsonl(
            self.tmp / "wt_b.jsonl",
            [
                {"timestamp": "2026-12-25T13:00:02Z", "type": "session_meta", "payload": {"id": "sess-wt-b", "cwd": str(wt_b)}},
                {"timestamp": "2026-12-25T13:00:03Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "t1"}},
                {
                    "timestamp": "2026-12-25T13:00:08Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "t1",
                        "item": {
                            "type": "FileChange",
                            "id": "fc-b",
                            "cwd": str(wt_b),
                            "status": "completed",
                            "changes": [{"path": str(wt_b / "other.py"), "kind": "update"}],
                        },
                    },
                },
                {
                    "timestamp": "2026-12-25T13:00:12Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "item_completed",
                        "turn_id": "t1",
                        "item": {
                            "type": "CommandExecution",
                            "id": "cmd-b-fail",
                            "started_at": "2026-12-25T13:00:09Z",
                            "command": f"cd {wt_b} && pytest -q",
                            "cwd": str(wt_b),
                            "status": "failed",
                            "exit_code": 1,
                            "aggregated_output": "1 failed\n",
                        },
                    },
                },
                {"timestamp": "2026-12-25T13:00:20Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1"}},
            ],
        )

        # (1) Incomplete structured-write-only wt-b session is exempted when scoping to wt-a.
        rc_ana_a, rep_ana_a, _ = self._run_cli(
            [
                "analyze",
                "--input", str(trace_a),
                "--input", str(trace_b_inc),
                "--checks", str(checks_path),
                "--work-package", "WP-WT-A",
                "--project-root", str(wt_a),
                "--output-format", "json",
            ]
        )
        self.assertEqual(rc_ana_a, 0)
        scope_a = rep_ana_a["verification_scope_summary"]
        self.assertIn("sess-wt-b-inc", scope_a["exempted_incomplete_sessions"])
        self.assertEqual(scope_a["scoped_last_write"]["path"], str(wt_a / "app.py"))
        opps_a = {o["id"]: o for o in rep_ana_a["opportunities"]}
        self.assertEqual(opps_a["tests_pass_after_final_edit"]["status"], "E")
        self.assertEqual(opps_a["manifest_read_before_reviewer"]["status"], "E")

        # (2) Mixed completed sessions: scoped_last_write stays isolated to --project-root,
        #     while a later completed failing command in the bundled stream conservatively
        #     prevents false E (callers must analyze unrelated completed WPs separately).
        rc_ana_mixed, rep_ana_mixed, _ = self._run_cli(
            [
                "analyze",
                "--input", str(trace_a),
                "--input", str(trace_b),
                "--checks", str(checks_path),
                "--work-package", "WP-WT-MIXED",
                "--project-root", str(wt_a),
                "--output-format", "json",
            ]
        )
        self.assertEqual(rc_ana_mixed, 0)
        self.assertEqual(rep_ana_mixed["verification_scope_summary"]["scoped_last_write"]["path"], str(wt_a / "app.py"))
        opps_mixed = {o["id"]: o for o in rep_ana_mixed["opportunities"]}
        self.assertEqual(opps_mixed["tests_pass_after_final_edit"]["status"], "M")
        self.assertEqual(opps_mixed["tests_pass_after_final_edit"]["reason_code"], "COMMAND_EXECUTION_FAILED")

        # (3) Separate per-worktree invocations isolate verdicts completely (wt-a E/E, wt-b M/M).
        rc_sep_a, rep_sep_a, _ = self._run_cli(
            [
                "analyze",
                "--input", str(trace_a),
                "--checks", str(checks_path),
                "--work-package", "WP-WT-A-SEP",
                "--project-root", str(wt_a),
                "--output-format", "json",
            ]
        )
        self.assertEqual(rc_sep_a, 0)
        self.assertEqual(rep_sep_a["verification_scope_summary"]["scoped_last_write"]["path"], str(wt_a / "app.py"))
        opps_sep_a = {o["id"]: o for o in rep_sep_a["opportunities"]}
        self.assertEqual(opps_sep_a["tests_pass_after_final_edit"]["status"], "E")
        self.assertEqual(opps_sep_a["manifest_read_before_reviewer"]["status"], "E")

        rc_ana_b, rep_ana_b, _ = self._run_cli(
            [
                "analyze",
                "--input", str(trace_b),
                "--checks", str(checks_path),
                "--work-package", "WP-WT-B",
                "--project-root", str(wt_b),
                "--output-format", "json",
            ]
        )
        self.assertEqual(rc_ana_b, 0)
        self.assertEqual(rep_ana_b["verification_scope_summary"]["scoped_last_write"]["path"], str(wt_b / "other.py"))
        opps_b = {o["id"]: o for o in rep_ana_b["opportunities"]}
        self.assertEqual(opps_b["tests_pass_after_final_edit"]["status"], "M")
        self.assertEqual(opps_b["manifest_read_before_reviewer"]["status"], "M")

        # (4) Even when trace_a is bundled with wt-b as --project-root, wt-b does NOT inherit wt-a's E PASS
        #     for either tests or independent review pre-read.
        rc_ana_b_mix, rep_ana_b_mix, _ = self._run_cli(
            [
                "analyze",
                "--input", str(trace_a),
                "--input", str(trace_b),
                "--checks", str(checks_path),
                "--work-package", "WP-WT-B-MIX",
                "--project-root", str(wt_b),
                "--output-format", "json",
            ]
        )
        self.assertEqual(rc_ana_b_mix, 0)
        self.assertEqual(rep_ana_b_mix["verification_scope_summary"]["scoped_last_write"]["path"], str(wt_b / "other.py"))
        opps_b_mix = {o["id"]: o for o in rep_ana_b_mix["opportunities"]}
        self.assertNotEqual(opps_b_mix["tests_pass_after_final_edit"]["status"], "E")
        self.assertNotEqual(opps_b_mix["manifest_read_before_reviewer"]["status"], "E")
        self.assertEqual(opps_b_mix["manifest_read_before_reviewer"]["reason_code"], "PRE_READ_SCOPE_UNVERIFIED")

    # ------------------------------------------------------------------
    # Pillar 5: Cross-Agent Handoff & Drift Detection
    # ------------------------------------------------------------------
    def test_06_cross_agent_handoff_compat_incompat_and_drift(self) -> None:
        # (a) Compatible handoff: antigravity -> codex & omp succeed.
        rules_path = self._setup_handoff_library(include_agy_only=False)
        snap = self.work / "handoff-compat.json"
        rc_res, _, _ = self._run_cli(
            [
                "--library", str(self.lib),
                "resolve",
                "--task-json", json.dumps(
                    {
                        "task_id": "ho-1",
                        "work_class": "development",
                        "domains": ["development"],
                        "workspace": str(self.work),
                        "harness": "antigravity",
                    }
                ),
                "--save", str(snap),
            ]
        )
        self.assertEqual(rc_res, 0)

        for target_h in ("codex", "omp"):
            rc_h, out_h, _ = self._run_cli(
                [
                    "--library", str(self.lib),
                    "load",
                    "--state", str(snap),
                    "--task-id", "ho-1",
                    "--workspace", str(self.work),
                    "--harness", target_h,
                ]
            )
            self.assertEqual(rc_h, 0)
            self.assertEqual(out_h["status"], "LOADED")
            self.assertTrue(out_h["harness_changed"])
            self.assertTrue(out_h["harness_compatibility_reverified"])
            self.assertEqual(out_h["current_harness"], target_h)

        # (b) Modifying a referenced policy_doc triggers DRIFTED (exit 3) on handoff.
        rules_path.write_text("# Shared Governance Rules v2 (DRIFTED)\n", encoding="utf-8")
        rc_dr, out_dr, _ = self._run_cli(
            [
                "--library", str(self.lib),
                "load",
                "--state", str(snap),
                "--task-id", "ho-1",
                "--workspace", str(self.work),
                "--harness", "codex",
            ]
        )
        self.assertEqual(rc_dr, 3)
        self.assertEqual(out_dr["status"], "DRIFTED")
        self.assertFalse(out_dr["governance_current"])
        self.assertTrue(out_dr.get("policy_docs_drifted"))

        # Restore rules, then modify a resolved skill SKILL.md -> DRIFTED (exit 3, integrity_ok=False).
        rules_path.write_text("# Shared Governance Rules v1\n", encoding="utf-8")
        skill_md = self.lib / "skills" / "shared-verify" / "SKILL.md"
        orig_skill_md = skill_md.read_text(encoding="utf-8")
        skill_md.write_text(orig_skill_md + "\n# Tampered line\n", encoding="utf-8")
        rc_sd, out_sd, _ = self._run_cli(
            [
                "--library", str(self.lib),
                "load",
                "--state", str(snap),
                "--task-id", "ho-1",
                "--workspace", str(self.work),
                "--harness", "omp",
            ]
        )
        self.assertEqual(rc_sd, 3)
        self.assertEqual(out_sd["status"], "DRIFTED")
        self.assertFalse(out_sd["integrity_ok"])

        # (c) Harness-incompatible skill fails closed (INCOMPATIBLE_HARNESS / BLOCKED).
        lib2 = self.tmp / "library-incompat"
        lib2.mkdir(parents=True)
        self.lib = lib2
        self.roots = {"library": lib2}
        self._setup_handoff_library(include_agy_only=True)
        snap_incompat = self.work / "handoff-agy-only.json"
        rc_agy, _, _ = self._run_cli(
            [
                "--library", str(lib2),
                "resolve",
                "--task-json", json.dumps(
                    {
                        "task_id": "ho-agy",
                        "work_class": "development",
                        "domains": ["development"],
                        "workspace": str(self.work),
                        "harness": "antigravity",
                    }
                ),
                "--save", str(snap_incompat),
            ]
        )
        self.assertEqual(rc_agy, 0)

        for target_h in ("codex", "omp"):
            rc_inc, out_inc, _ = self._run_cli(
                [
                    "--library", str(lib2),
                    "load",
                    "--state", str(snap_incompat),
                    "--task-id", "ho-agy",
                    "--workspace", str(self.work),
                    "--harness", target_h,
                ]
            )
            self.assertEqual(rc_inc, 1)
            self.assertEqual(out_inc["status"], "BLOCKED")
            self.assertEqual(out_inc["reason"], "INCOMPATIBLE_HARNESS")

        # Also verify workflow graph capability check rejects agy-only workflow for codex.
        agy_wf_graph = {
            "schema": WORKFLOW_GRAPH_SCHEMA,
            "workflow_id": "agy-only-wf",
            "name": "agy-only-wf",
            "description": "AGY-only workflow.",
            "version": "1.0.0",
            "kind": "domain-workflow",
            "domains": ["development"],
            "work_classes": ["development"],
            "authority_mode": "structured_ssot",
            "layer": "declared",
            "lossless_editable": True,
            "non_overridable": False,
            "required_harnesses": ["agy"],
            "required_tools": [],
            "required_gates": [],
            "policy_refs": [],
            "nodes": [
                _node("start", "start"),
                _node("sk_agy", "skill_ref", "AGY Tool", role="annotation", ref_id="agy-only-tool"),
                _node("end", "end", "Done", outcome="complete"),
            ],
            "edges": [
                _edge("start", "sk_agy"),
                _edge("start", "end"),
            ],
            "undefined_branches": [],
            "parse_warnings": [],
        }
        ctx2 = load_workflow_context(lib2, self.roots)
        val_cap = validate_workflow_graph(
            agy_wf_graph,
            catalog=ctx2["catalog"],
            profile=ctx2["profile"],
            expected_harness="codex",
            check_compiled_md=False,
        )
        self.assertFalse(val_cap["valid"])
        self.assertIn("CAPABILITY_MISMATCH", _error_codes(val_cap))


if __name__ == "__main__":
    unittest.main()
