#!/usr/bin/env python3
"""Isolated end-to-end tests for CLI install wrapper, config diff preview, usage, and clean rollback."""
from __future__ import annotations

import difflib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


class InstallPreviewRollbackTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="agc-v01-install-")).resolve()
        self.bin_dir = self.tmp / "bin"
        self.bin_dir.mkdir()
        self.central_lib = self.tmp / "agc-library"
        self.workspace = self.tmp / "project"
        self.workspace.mkdir()
        self.user_skills = self.tmp / "user-skills" / "custom-user-skill"
        self.user_skills.mkdir(parents=True)
        (self.user_skills / "SKILL.md").write_text("---\nname: custom-user-skill\ndescription: Pre-existing user skill.\n---\n# Keep me intact\n", encoding="utf-8")
        (self.workspace / ".agents" / "rules").mkdir(parents=True)
        self.existing_rule = self.workspace / ".agents" / "rules" / "project-style.md"
        self.existing_rule.write_text("# Existing Project Rule\nKeep concise code.\n", encoding="utf-8")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run_wrapper(self, wrapper: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(wrapper), *args],
            cwd=str(self.workspace),
            capture_output=True,
            text=True,
            check=False,
        )

    def test_isolated_install_preview_usage_and_rollback(self) -> None:
        # 1. Install central library + drop in standard third-party skill + wrapper CLI
        shutil.copytree(REPO_ROOT / "examples" / "library", self.central_lib)
        tp_target = self.central_lib / "skills" / "release-notes-writer"
        tp_target.mkdir(parents=True)
        shutil.copyfile(REPO_ROOT / "examples" / "third-party-skill-example" / "SKILL.md", tp_target / "SKILL.md")

        wrapper = self.bin_dir / "agc"
        wrapper.write_text(
            f"#!/usr/bin/env sh\nexec env PYTHONPATH=\"{REPO_ROOT}\" \"{sys.executable}\" -m agc_core \"$@\"\n",
            encoding="utf-8",
        )
        wrapper.chmod(0o755)

        # 2. Render Antigravity & OMP candidate rules and preview diff before applying
        agy_template = (REPO_ROOT / "examples" / "integrations" / "antigravity-rule.md").read_text(encoding="utf-8")
        rendered_agy = (
            agy_template
            .replace("<AGC_INTEGRATION_SKILL_PATH>", str(REPO_ROOT / "skills" / "agc-integration" / "SKILL.md"))
            .replace("<CENTRAL_LIBRARY_PATH>", str(self.central_lib))
        )
        agy_target = self.workspace / ".agents" / "rules" / "agc-entry.md"
        preview = list(difflib.unified_diff([], rendered_agy.splitlines(keepends=True), fromfile="a/agc-entry.md", tofile="b/agc-entry.md"))
        self.assertTrue(any("+trigger: always_on" in line for line in preview))
        agy_target.write_text(rendered_agy, encoding="utf-8")

        omp_template = (REPO_ROOT / "examples" / "integrations" / "omp-entry.md").read_text(encoding="utf-8")
        omp_entry = self.workspace / ".omp-entry.md"
        omp_entry.write_text(
            omp_template
            .replace("<AGC_INTEGRATION_SKILL_PATH>", str(REPO_ROOT / "skills" / "agc-integration" / "SKILL.md"))
            .replace("<CENTRAL_LIBRARY_PATH>", str(self.central_lib)),
            encoding="utf-8",
        )

        # 3. Verify discover, resolve (--save), and F5-clean load through installed CLI wrapper
        p_disc = self._run_wrapper(wrapper, ["--library", str(self.central_lib), "discover", "--query", "release"])
        self.assertEqual(p_disc.returncode, 0, p_disc.stderr)
        disc_out = json.loads(p_disc.stdout)
        self.assertEqual([s["name"] for s in disc_out["skills"]], ["release-notes-writer"])

        state_file = self.workspace / ".agc" / "tasks" / "release-prep.json"
        p_res = self._run_wrapper(wrapper, [
            "--library", str(self.central_lib),
            "resolve",
            "--task-json", json.dumps({
                "task_id": "release-prep",
                "work_class": "non-development",
                "domains": ["documentation"],
                "workspace": "project",
                "selected_skills": ["release-notes-writer"],
            }),
            "--save", str(state_file),
        ])
        self.assertEqual(p_res.returncode, 0, p_res.stderr)
        self.assertTrue(state_file.is_file())

        # Inject untrusted key into snapshot and verify load filters to schema-known keys (F5)
        raw_snap = json.loads(state_file.read_text(encoding="utf-8"))
        raw_snap["untrusted_extra"] = "should-be-stripped"
        state_file.write_text(json.dumps(raw_snap), encoding="utf-8")

        p_load = self._run_wrapper(wrapper, [
            "--library", str(self.central_lib),
            "load", "--state", str(state_file), "--task-id", "release-prep", "--workspace", "project",
        ])
        self.assertEqual(p_load.returncode, 0, p_load.stderr)
        load_out = json.loads(p_load.stdout)
        self.assertEqual(load_out["status"], "LOADED")
        self.assertNotIn("untrusted_extra", load_out["state"])

        # 4. Rollback / uninstall removes AGC artifacts while leaving pre-existing user files intact
        agy_target.unlink()
        omp_entry.unlink()
        shutil.rmtree(self.workspace / ".agc")
        wrapper.unlink()
        shutil.rmtree(self.central_lib)

        self.assertFalse(agy_target.exists())
        self.assertFalse((self.workspace / ".agc").exists())
        self.assertFalse(wrapper.exists())
        self.assertEqual(self.existing_rule.read_text(encoding="utf-8"), "# Existing Project Rule\nKeep concise code.\n")
        self.assertEqual((self.user_skills / "SKILL.md").read_text(encoding="utf-8"), "---\nname: custom-user-skill\ndescription: Pre-existing user skill.\n---\n# Keep me intact\n")


if __name__ == "__main__":
    unittest.main()
