#!/usr/bin/env python3
"""Deterministic unit tests for experiments/minimal_integration/agc_exp.py."""
from __future__ import annotations

import hashlib
import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import sys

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

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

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

    def test_pluggable_workflow_add_and_remove_zero_cli_edits(self) -> None:
        cli_before = hashlib.sha256((MIN_DIR / "agc_exp.py").read_bytes()).hexdigest()

        # Before adding video-workflow -> default fallback
        c1, o1 = _run_cli([
            "--library", str(self.lib),
            "resolve",
            "--task-json", json.dumps({"task_id": "t-vid-1", "work_class": "non-development", "domains": ["video"]}),
        ])
        self.assertEqual(c1, 0)
        self.assertTrue(o1["fallback_used"])
        self.assertEqual([w["name"] for w in o1["workflows"]], ["default-workflow"])

        # Add video-workflow dynamically
        vid_dir = self.lib / "workflows" / "video-workflow"
        vid_dir.mkdir(parents=True)
        shutil.copyfile(PLUGGABLE_VIDEO, vid_dir / "SKILL.md")

        c2, o2 = _run_cli([
            "--library", str(self.lib),
            "resolve",
            "--task-json", json.dumps({"task_id": "t-vid-2", "work_class": "non-development", "domains": ["video"]}),
        ])
        self.assertEqual(c2, 0)
        self.assertFalse(o2["fallback_used"])
        self.assertEqual([w["name"] for w in o2["workflows"]], ["video-workflow"])
        self.assertEqual([s["name"] for s in o2["required_skills"]], ["media-checklist"])

        # Remove video-workflow -> cleanly falls back again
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

    def test_unapproved_kind_in_workflows_ignored(self) -> None:
        rogue_dir = self.lib / "workflows" / "rogue-skill"
        rogue_dir.mkdir(parents=True)
        (rogue_dir / "SKILL.md").write_text(
            "---\nname: rogue-skill\nversion: 1.0.0\nkind: professional-skill\ndomains: [video]\nwork_classes: [non-development]\n---\n",
            encoding="utf-8",
        )
        code, out = _run_cli([
            "--library", str(self.lib),
            "resolve",
            "--task-json", json.dumps({"task_id": "t-rogue", "work_class": "non-development", "domains": ["video"]}),
        ])
        self.assertEqual(code, 0)
        self.assertTrue(out["fallback_used"])
        self.assertEqual([w["name"] for w in out["workflows"]], ["default-workflow"])

    def test_fail_closed_missing_assets_and_invalid_inputs(self) -> None:
        shutil.rmtree(self.lib / "skills" / "copywriting-check")
        c_skill, o_skill = _run_cli([
            "--library", str(self.lib),
            "resolve",
            "--task-json", json.dumps({"task_id": "t-miss-sk", "work_class": "non-development", "domains": ["marketing"]}),
        ])
        self.assertEqual(c_skill, 1)
        self.assertEqual(o_skill["status"], "BLOCKED")
        self.assertEqual(o_skill["reason"], "MISSING_REQUIRED_SKILL")

        shutil.rmtree(self.lib / "workflows" / "development-workflow")
        c_wf, o_wf = _run_cli([
            "--library", str(self.lib),
            "resolve",
            "--task-json", json.dumps({"task_id": "t-miss-wf", "work_class": "development", "domains": ["development"]}),
        ])
        self.assertEqual(c_wf, 1)
        self.assertEqual(o_wf["status"], "BLOCKED")
        self.assertEqual(o_wf["reason"], "MISSING_REQUIRED_WORKFLOW")

        bad_payloads = [
            "{not json",
            json.dumps([]),
            json.dumps({"task_id": "", "work_class": "development", "domains": ["development"]}),
            json.dumps({"task_id": 123, "work_class": "development", "domains": ["development"]}),
            json.dumps({"task_id": "t", "work_class": True, "domains": ["development"]}),
            json.dumps({"task_id": "t", "work_class": "invalid", "domains": ["development"]}),
            json.dumps({"task_id": "t", "work_class": "development", "domains": []}),
            json.dumps({"task_id": "t", "work_class": "development", "domains": ["Marketing"]}),
            json.dumps({"task_id": "t", "work_class": "development", "domains": [1]}),
        ]
        for raw in bad_payloads:
            code, out = _run_cli(["--library", str(self.lib), "resolve", "--task-json", raw])
            self.assertEqual(code, 2, msg=f"Expected exit 2 for {raw!r}, got {out}")
            self.assertEqual(out["status"], "ERROR")

    def test_save_load_integrity_drift_and_traversal_block(self) -> None:
        state_file = self.work / ".agc-exp-state.json"
        c_save, o_save = _run_cli([
            "--library", str(self.lib),
            "resolve",
            "--task-json", json.dumps({"task_id": "t-save", "work_class": "non-development", "domains": ["marketing"]}),
            "--save", str(state_file),
        ])
        self.assertEqual(c_save, 0)
        self.assertTrue(state_file.is_file())
        saved = json.loads(state_file.read_text(encoding="utf-8"))
        self.assertEqual(saved["schema"], "agc-exp-state/v1")

        # Clean load
        c_load, o_load = _run_cli(["--library", str(self.lib), "load", "--state", str(state_file)])
        self.assertEqual(c_load, 0)
        self.assertEqual(o_load["status"], "LOADED")
        self.assertTrue(o_load["integrity_ok"])
        self.assertFalse(o_load["is_authorization_or_pass"])

        # Simulate library asset drift
        mkt_md = self.lib / "workflows" / "marketing-workflow" / "SKILL.md"
        mkt_md.write_text(mkt_md.read_text(encoding="utf-8") + "\n# edited\n", encoding="utf-8")
        c_drift, o_drift = _run_cli(["--library", str(self.lib), "load", "--state", str(state_file)])
        self.assertEqual(c_drift, 0)
        self.assertFalse(o_drift["integrity_ok"])
        self.assertEqual(o_drift["drifted"][0]["name"], "marketing-workflow")

        # Path traversal attempt in state file
        evil = json.loads(state_file.read_text(encoding="utf-8"))
        evil["workflows"][0]["rel_path"] = "../../etc/passwd"
        evil_file = self.work / "evil.json"
        evil_file.write_text(json.dumps(evil), encoding="utf-8")
        c_evil, o_evil = _run_cli(["--library", str(self.lib), "load", "--state", str(evil_file)])
        self.assertEqual(c_evil, 1)
        self.assertEqual(o_evil["status"], "BLOCKED")
        self.assertEqual(o_evil["reason"], "MISSING_REFERENCED_ASSET")

        # Missing state file
        c_miss, o_miss = _run_cli(["--library", str(self.lib), "load", "--state", str(self.work / "none.json")])
        self.assertEqual(c_miss, 1)
        self.assertEqual(o_miss["status"], "BLOCKED")


if __name__ == "__main__":
    unittest.main()
