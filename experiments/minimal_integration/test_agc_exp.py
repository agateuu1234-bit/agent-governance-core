#!/usr/bin/env python3
"""Deterministic unit & security negative tests for experiments/minimal_integration/agc_exp.py."""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

MIN_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(MIN_DIR))

import agc_exp  # noqa: E402

SRC_LIBRARY = MIN_DIR / "library"
PLUGGABLE_VIDEO = MIN_DIR / "pluggable" / "video-workflow" / "SKILL.md"


def _run_cli(args: list[str]) -> tuple[int, dict]:
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = agc_exp.main(args)
    return code, json.loads(buf.getvalue())


class AgcExpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="agc-exp-unit-")).resolve()
        self.lib = self.tmp / "library"
        shutil.copytree(SRC_LIBRARY, self.lib)
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.ext = self.tmp / "ext_root"
        self.ext.mkdir()

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _edit_catalog(self, fn) -> None:
        cat_path = self.lib / "catalog.json"
        cat = json.loads(cat_path.read_text(encoding="utf-8"))
        fn(cat)
        cat_path.write_text(json.dumps(cat, indent=2) + "\n", encoding="utf-8")

    def test_development_and_stateless_default(self) -> None:
        before_files = sorted(self.work.rglob("*"))
        code, out = _run_cli([
            "--library", str(self.lib),
            "resolve",
            "--task-json", json.dumps({"task_id": "t-dev", "work_class": "development", "domains": ["development"]}),
        ])
        self.assertEqual(code, 0)
        self.assertEqual(out["status"], "RESOLVED")
        self.assertFalse(out["fallback_used"])
        self.assertFalse(out["is_authorization_or_pass"])
        self.assertEqual([w["name"] for w in out["workflows"]], ["development-workflow"])
        self.assertEqual([s["name"] for s in out["required_skills"]], ["code-verify"])
        self.assertEqual(before_files, sorted(self.work.rglob("*")))

    def test_marketing_and_unknown_default_fallback(self) -> None:
        code_m, out_m = _run_cli([
            "--library", str(self.lib),
            "resolve",
            "--task-json", json.dumps({"task_id": "t-mkt", "work_class": "non-development", "domains": ["marketing"]}),
        ])
        self.assertEqual(code_m, 0)
        self.assertFalse(out_m["fallback_used"])
        self.assertEqual([w["name"] for w in out_m["workflows"]], ["marketing-workflow"])
        self.assertEqual([s["name"] for s in out_m["required_skills"]], ["copywriting-check"])

        code_u, out_u = _run_cli([
            "--library", str(self.lib),
            "resolve",
            "--task-json", json.dumps({"task_id": "t-unk", "work_class": "non-development", "domains": ["community"]}),
        ])
        self.assertEqual(code_u, 0)
        self.assertTrue(out_u["fallback_used"])
        self.assertEqual([w["name"] for w in out_u["workflows"]], ["default-workflow"])
        self.assertEqual([s["name"] for s in out_u["required_skills"]], ["general-checklist"])

    def test_mixed_work_retains_dev_workflow(self) -> None:
        code, out = _run_cli([
            "--library", str(self.lib),
            "resolve",
            "--task-json", json.dumps({"task_id": "t-mix", "work_class": "mixed", "domains": ["marketing"]}),
        ])
        self.assertEqual(code, 0)
        self.assertEqual([w["name"] for w in out["workflows"]], ["development-workflow", "marketing-workflow"])
        self.assertEqual([s["name"] for s in out["required_skills"]], ["code-verify", "copywriting-check"])

    def test_standard_agent_skill_without_kind_and_external_source_root(self) -> None:
        ext_wf = self.ext / "workflow-routing"
        ext_wf.mkdir(parents=True)
        (ext_wf / "SKILL.md").write_text("---\nname: workflow-routing\ndescription: Real-style workflow without AGC kind.\n---\n# Body\n", encoding="utf-8")

        ext_sk = self.ext / "std-skill"
        ext_sk.mkdir(parents=True)
        (ext_sk / "SKILL.md").write_text("---\nname: std-skill\ndescription: Standard skill [with] brackets (ok).\n---\n# Plain Skill\n", encoding="utf-8")

        def _use_ext(cat: dict) -> None:
            cat["workflows"][0]["source_root"] = "ext"
            cat["workflows"][0]["rel_path"] = "workflow-routing/SKILL.md"
            cat["workflows"][0]["required_skills"] = ["std-skill"]
            cat["skill_roots"].append({"source_root": "ext", "subdir": "."})

        self._edit_catalog(_use_ext)
        code, out = _run_cli([
            "--library", str(self.lib),
            "--source-root", f"ext={self.ext}",
            "resolve",
            "--task-json", json.dumps({"task_id": "t-ext", "work_class": "development", "domains": ["development"]}),
        ])
        self.assertEqual(code, 0)
        self.assertEqual(out["workflows"][0]["source_root"], "ext")
        self.assertEqual(out["workflows"][0]["version"], "unpinned")
        self.assertEqual(out["required_skills"][0]["name"], "std-skill")
        self.assertEqual(out["required_skills"][0]["version"], "unpinned")

    def test_pluggable_workflow_via_catalog_zero_cli_edits(self) -> None:
        cli_before = hashlib.sha256((MIN_DIR / "agc_exp.py").read_bytes()).hexdigest()

        c1, o1 = _run_cli([
            "--library", str(self.lib),
            "resolve",
            "--task-json", json.dumps({"task_id": "t-vid-1", "work_class": "non-development", "domains": ["video"]}),
        ])
        self.assertEqual(c1, 0)
        self.assertTrue(o1["fallback_used"])
        self.assertEqual([w["name"] for w in o1["workflows"]], ["default-workflow"])

        vid_dir = self.lib / "workflows" / "video-workflow"
        vid_dir.mkdir(parents=True)
        shutil.copyfile(PLUGGABLE_VIDEO, vid_dir / "SKILL.md")
        self._edit_catalog(lambda cat: cat["workflows"].append({
            "name": "video-workflow",
            "kind": "domain-workflow",
            "domains": ["video", "media"],
            "work_classes": ["non-development", "mixed"],
            "required_skills": ["media-checklist"],
            "source_root": "library",
            "rel_path": "workflows/video-workflow/SKILL.md",
        }))

        c2, o2 = _run_cli([
            "--library", str(self.lib),
            "resolve",
            "--task-json", json.dumps({"task_id": "t-vid-2", "work_class": "non-development", "domains": ["video"]}),
        ])
        self.assertEqual(c2, 0)
        self.assertFalse(o2["fallback_used"])
        self.assertEqual([w["name"] for w in o2["workflows"]], ["video-workflow"])
        self.assertEqual([s["name"] for s in o2["required_skills"]], ["media-checklist"])

        self._edit_catalog(lambda cat: cat.__setitem__("workflows", [w for w in cat["workflows"] if w["name"] != "video-workflow"]))
        shutil.rmtree(vid_dir)
        c3, o3 = _run_cli([
            "--library", str(self.lib),
            "resolve",
            "--task-json", json.dumps({"task_id": "t-vid-3", "work_class": "non-development", "domains": ["video"]}),
        ])
        self.assertEqual(c3, 0)
        self.assertTrue(o3["fallback_used"])
        self.assertEqual([w["name"] for w in o3["workflows"]], ["default-workflow"])

        cli_after = hashlib.sha256((MIN_DIR / "agc_exp.py").read_bytes()).hexdigest()
        self.assertEqual(cli_before, cli_after)

    def test_unapproved_workflow_and_duplicate_name_blocked(self) -> None:
        # Uncataloged workflow dropped on disk never gains workflow authority
        uncat_wf = self.lib / "workflows" / "video-workflow"
        uncat_wf.mkdir(parents=True)
        shutil.copyfile(PLUGGABLE_VIDEO, uncat_wf / "SKILL.md")
        c0, o0 = _run_cli([
            "--library", str(self.lib),
            "resolve",
            "--task-json", json.dumps({"task_id": "t-uncat", "work_class": "non-development", "domains": ["video"]}),
        ])
        self.assertEqual(c0, 0)
        self.assertTrue(o0["fallback_used"])
        self.assertEqual([w["name"] for w in o0["workflows"]], ["default-workflow"])

        # Rogue workflow claim inside skills/ ignored and fails closed if referenced as skill
        rogue_sk = self.lib / "skills" / "rogue-wf"
        rogue_sk.mkdir(parents=True)
        (rogue_sk / "SKILL.md").write_text("---\nname: rogue-wf\nversion: 1.0.0\nkind: domain-workflow\n---\n", encoding="utf-8")
        c1, o1 = _run_cli([
            "--library", str(self.lib),
            "resolve",
            "--task-json", json.dumps({"task_id": "t-rogue", "work_class": "non-development", "domains": ["video"]}),
        ])
        self.assertEqual(c1, 0)
        self.assertEqual([w["name"] for w in o1["workflows"]], ["default-workflow"])

        # Duplicate skill name fails closed
        dup_sk = self.lib / "skills" / "copywriting-check-dup"
        dup_sk.mkdir(parents=True)
        (dup_sk / "SKILL.md").write_text("---\nname: copywriting-check\nversion: 9.9.9\n---\n", encoding="utf-8")
        c_dup, o_dup = _run_cli([
            "--library", str(self.lib),
            "resolve",
            "--task-json", json.dumps({"task_id": "t-dup", "work_class": "non-development", "domains": ["marketing"]}),
        ])
        self.assertEqual(c_dup, 1)
        self.assertEqual(o_dup["status"], "BLOCKED")
        self.assertEqual(o_dup["reason"], "DUPLICATE_RESOURCE_NAME")

    def test_path_traversal_symlink_escape_and_tampered_state_path(self) -> None:
        # 1. Catalog path traversal blocked on resolve
        self._edit_catalog(lambda cat: cat["workflows"].append({
            "name": "evil-wf",
            "kind": "domain-workflow",
            "domains": ["evil"],
            "work_classes": ["non-development"],
            "required_skills": [],
            "rel_path": "../../etc/passwd",
        }))
        c_trav, o_trav = _run_cli([
            "--library", str(self.lib),
            "resolve",
            "--task-json", json.dumps({"task_id": "t-trav", "work_class": "non-development", "domains": ["evil"]}),
        ])
        self.assertEqual(c_trav, 1)
        self.assertEqual(o_trav["status"], "BLOCKED")
        self.assertEqual(o_trav["reason"], "PATH_TRAVERSAL_BLOCKED")

        # Restore catalog, test escaping symlink inside library on resolve
        shutil.copyfile(SRC_LIBRARY / "catalog.json", self.lib / "catalog.json")
        outside = self.tmp / "outside.md"
        outside.write_text("---\nname: secret-wf\nversion: 1.0.0\n---\n", encoding="utf-8")
        sym_dir = self.lib / "workflows" / "escape-wf"
        sym_dir.mkdir(parents=True)
        os.symlink(outside, sym_dir / "SKILL.md")
        self._edit_catalog(lambda cat: cat["workflows"].append({
            "name": "escape-wf",
            "kind": "domain-workflow",
            "domains": ["escape"],
            "work_classes": ["non-development"],
            "required_skills": [],
            "rel_path": "workflows/escape-wf/SKILL.md",
        }))
        c_sym, o_sym = _run_cli([
            "--library", str(self.lib),
            "resolve",
            "--task-json", json.dumps({"task_id": "t-sym", "work_class": "non-development", "domains": ["escape"]}),
        ])
        self.assertEqual(c_sym, 1)
        self.assertEqual(o_sym["status"], "BLOCKED")
        self.assertEqual(o_sym["reason"], "PATH_TRAVERSAL_BLOCKED")

        # 2. Save clean state, tamper stored path -> load ignores stored path and rebinds canonical path
        shutil.copyfile(SRC_LIBRARY / "catalog.json", self.lib / "catalog.json")
        state_file = self.work / "state.json"
        c_save, _ = _run_cli([
            "--library", str(self.lib),
            "resolve",
            "--task-json", json.dumps({"task_id": "t-tamper", "work_class": "non-development", "domains": ["marketing"]}),
            "--save", str(state_file),
        ])
        self.assertEqual(c_save, 0)
        tampered = json.loads(state_file.read_text(encoding="utf-8"))
        tampered["workflows"][0]["path"] = "/etc/passwd"
        tampered["required_skills"][0]["path"] = "/tmp/attacker/SKILL.md"
        state_file.write_text(json.dumps(tampered), encoding="utf-8")

        c_load, o_load = _run_cli(["--library", str(self.lib), "load", "--state", str(state_file)])
        self.assertEqual(c_load, 0)
        self.assertEqual(o_load["status"], "LOADED")
        self.assertEqual(o_load["untrusted_paths_rebound"], 2)
        expected_wf = str((self.lib / "workflows" / "marketing-workflow" / "SKILL.md").resolve())
        expected_sk = str((self.lib / "skills" / "copywriting-check" / "SKILL.md").resolve())
        self.assertEqual(o_load["state"]["workflows"][0]["path"], expected_wf)
        self.assertEqual(o_load["state"]["required_skills"][0]["path"], expected_sk)

        # 3. Unknown source_root and traversal rel_path on load
        bad_src = json.loads(state_file.read_text(encoding="utf-8"))
        bad_src["workflows"][0]["source_root"] = "rogue_root"
        bad_src_file = self.work / "bad_src.json"
        bad_src_file.write_text(json.dumps(bad_src), encoding="utf-8")
        c_bs, o_bs = _run_cli(["--library", str(self.lib), "load", "--state", str(bad_src_file)])
        self.assertEqual(c_bs, 1)
        self.assertEqual(o_bs["reason"], "UNKNOWN_SOURCE_ROOT")

        evil_rel = json.loads(state_file.read_text(encoding="utf-8"))
        evil_rel["workflows"][0]["rel_path"] = "../../etc/passwd"
        evil_rel_file = self.work / "evil_rel.json"
        evil_rel_file.write_text(json.dumps(evil_rel), encoding="utf-8")
        c_er, o_er = _run_cli(["--library", str(self.lib), "load", "--state", str(evil_rel_file)])
        self.assertEqual(c_er, 1)
        self.assertEqual(o_er["reason"], "PATH_TRAVERSAL_BLOCKED")

    def test_drift_returns_nonzero_exit_3_and_invalid_inputs_exit_2(self) -> None:
        state_file = self.work / "state.json"
        _run_cli([
            "--library", str(self.lib),
            "resolve",
            "--task-json", json.dumps({"task_id": "t-drift", "work_class": "non-development", "domains": ["marketing"]}),
            "--save", str(state_file),
        ])
        mkt_md = self.lib / "workflows" / "marketing-workflow" / "SKILL.md"
        mkt_md.write_text(mkt_md.read_text(encoding="utf-8") + "\n# drifted\n", encoding="utf-8")

        c_drift, o_drift = _run_cli(["--library", str(self.lib), "load", "--state", str(state_file)])
        self.assertEqual(c_drift, 3)
        self.assertEqual(o_drift["status"], "DRIFTED")
        self.assertFalse(o_drift["integrity_ok"])
        self.assertFalse(o_drift["is_authorization_or_pass"])
        self.assertEqual(o_drift["drifted"][0]["name"], "marketing-workflow")

        for raw in ("{bad", json.dumps([]), json.dumps({"task_id": "t", "work_class": "bad", "domains": ["marketing"]}), json.dumps({"task_id": "t", "work_class": "development", "domains": ["Marketing"]})):
            code, out = _run_cli(["--library", str(self.lib), "resolve", "--task-json", raw])
            self.assertEqual(code, 2)
            self.assertEqual(out["status"], "ERROR")


if __name__ == "__main__":
    unittest.main()
