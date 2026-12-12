#!/usr/bin/env python3
"""Isolated end-to-end tests for CLI install wrapper, config diff preview, usage, and clean rollback."""
from __future__ import annotations

import difflib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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

    def test_release_activate_and_rollback_preserves_library_and_syncs_launchers(self) -> None:
        from agc_core.version import __version__

        rel_script = REPO_ROOT / "examples" / "integrations" / "agc-release.py"
        root = self.tmp / "release_root"
        agc_home = root / "agc_home"
        bin_dir = root / "bin"
        app_dir = root / "Applications"
        lib_dir = agc_home / "library"
        shutil.copytree(REPO_ROOT / "examples" / "library", lib_dir)
        ext_dir = root / "ext"
        (ext_dir / "ext-demo").mkdir(parents=True)
        (ext_dir / "ext-demo" / "SKILL.md").write_text("---\nname: ext-demo\ndescription: Ext.\n---\n# Ext\n", encoding="utf-8")

        def _make_release(name: str, ver: str, with_studio: bool, git_rev: str | None = None) -> Path:
            rdir = agc_home / "releases" / name
            rdir.mkdir(parents=True, exist_ok=True)
            if git_rev and (REPO_ROOT / ".git").exists():
                arch = subprocess.run(
                    ["git", "-C", str(REPO_ROOT), "archive", "--format=tar", git_rev],
                    capture_output=True, check=True,
                )
                with tarfile.open(fileobj=io.BytesIO(arch.stdout), mode="r:") as tf:
                    for member in tf.getmembers():
                        if not member.name or member.name.startswith("/") or ".." in Path(member.name).parts:
                            continue
                        if member.issym() or member.islnk():
                            continue
                        dest = rdir / member.name
                        if member.isdir():
                            dest.mkdir(parents=True, exist_ok=True)
                        elif member.isfile():
                            dest.parent.mkdir(parents=True, exist_ok=True)
                            src_f = tf.extractfile(member)
                            if src_f is not None:
                                dest.write_bytes(src_f.read())
                                if member.mode & 0o111:
                                    dest.chmod(0o755)
                return rdir
            shutil.copytree(REPO_ROOT / "agc_core", rdir / "agc_core")
            if git_rev:
                (rdir / "agc_core" / "version.py").unlink()
                for mod_rel in ("__init__.py", "cli.py"):
                    mod_p = rdir / "agc_core" / mod_rel
                    mod_p.write_text(
                        mod_p.read_text(encoding="utf-8").replace(
                            "from .version import __version__", f'__version__ = "{ver}"'
                        ),
                        encoding="utf-8",
                    )
            else:
                (rdir / "agc_core" / "version.py").write_text(f'__version__ = "{ver}"\n', encoding="utf-8")
            shutil.copytree(REPO_ROOT / "examples", rdir / "examples")
            shutil.copytree(REPO_ROOT / "skills", rdir / "skills")
            if with_studio:
                shutil.copytree(REPO_ROOT / "agc_studio", rdir / "agc_studio")
                if git_rev:
                    st_main = rdir / "agc_studio" / "__main__.py"
                    st_main.write_text(
                        st_main.read_text(encoding="utf-8").replace(
                            "from agc_core.version import __version__", f'__version__ = "{ver}"'
                        ),
                        encoding="utf-8",
                    )
            return rdir

        r022 = _make_release("v0.2.2-9c97910", "0.2.2", with_studio=False, git_rev="9c97910")
        r030 = _make_release("v0.3-649cb90", "0.3.0-studio-gui", with_studio=True, git_rev="649cb90")
        r031 = _make_release("v0.3.1-testsha", __version__, with_studio=True, git_rev=None)
        # Missing-snapshot test release
        _make_release("v0.0.0-nosnap", "0.0.0", with_studio=False, git_rev="9c97910")
        # Invoke helper from the v0.3.1 release path (historical 9c97910/649cb90 lack agc-release.py)
        rel_script = r031 / "examples" / "integrations" / "agc-release.py"

        # Seed active v0.3-649cb90 state with historical bundle plist, launchers, and verification records
        import plistlib

        (agc_home / "current").symlink_to(r030)
        bin_dir.mkdir(parents=True, exist_ok=True)
        app_dir.mkdir(parents=True, exist_ok=True)
        (bin_dir / "agc").write_text("#!/bin/zsh\necho v0.3\n", encoding="utf-8")
        (bin_dir / "agc").chmod(0o755)
        (bin_dir / "agc-studio").write_text("#!/bin/zsh\necho v0.3-studio\n", encoding="utf-8")
        (bin_dir / "agc-studio").chmod(0o755)
        (agc_home / "AGC Studio.command").write_text("#!/bin/zsh\necho v0.3-cmd\n", encoding="utf-8")
        (agc_home / "AGC Studio.command").chmod(0o755)
        hist_bundle = app_dir / "AGC Studio.app" / "Contents"
        (hist_bundle / "MacOS").mkdir(parents=True)
        (hist_bundle / "Info.plist").write_bytes(
            plistlib.dumps(
                {
                    "CFBundleExecutable": "agc-studio-launcher",
                    "CFBundleIdentifier": "io.github.agateuu1234-bit.agc-studio",
                    "CFBundleName": "AGC Studio",
                    "CFBundlePackageType": "APPL",
                }
            )
        )
        (hist_bundle / "MacOS" / "agc-studio-launcher").write_text("#!/bin/zsh\necho launcher\n", encoding="utf-8")
        (hist_bundle / "MacOS" / "agc-studio-launcher").chmod(0o755)

        base_manifest = {
            "installed_version": "0.3.0-studio-gui",
            "pinned_merge_commit": "649cb90",
            "pinned_commit": "649cb90",
            "read_only_source_roots": {"ext": str(ext_dir)},
            "stable_release_symlink": {"link": str(agc_home / "current"), "target": str(r030)},
            "agent_verification_records": {"antigravity": {"verified_release": "v0.3-649cb90"}},
            "studio_launchers": {
                "cli": str(bin_dir / "agc-studio"),
                "command_file": str(agc_home / "AGC Studio.command"),
                "macos_app": str(app_dir / "AGC Studio.app"),
            },
        }
        (agc_home / "INSTALL_MANIFEST.json").write_text(json.dumps(base_manifest, indent=2) + "\n", encoding="utf-8")
        v022_bad_src = root / "v022_bad_manifest.json"
        v022_bad_src.write_text(
            json.dumps(
                dict(base_manifest, installed_version="0.2.2", pinned_merge_commit="9c97910", pinned_commit="9c97910"),
                indent=2,
            ) + "\n",
            encoding="utf-8",
        )

        common = ["--agc-home", str(agc_home), "--bin-dir", str(bin_dir), "--app-dir", str(app_dir)]

        # Reject snapshot without --version/--commit (or with mismatched --manifest) when target disagrees with release
        snap_bad_id = subprocess.run(
            [sys.executable, str(rel_script), *common, "snapshot", "--release", "v0.2.2-9c97910", "--manifest", str(v022_bad_src)],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(snap_bad_id.returncode, 1)
        self.assertIn("RELEASE_IDENTITY_MISMATCH", snap_bad_id.stderr)
        snap_blank = subprocess.run(
            [sys.executable, str(rel_script), *common, "snapshot", "--release", "v0.2.2-9c97910", "--version", "   ", "--commit", "   "],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(snap_blank.returncode, 1)
        self.assertIn("RELEASE_IDENTITY_MISMATCH", snap_blank.stderr)

        snap_030 = subprocess.run([sys.executable, str(rel_script), *common, "snapshot", "--release", "v0.3-649cb90"], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(snap_030.stdout)["status"], "SNAPSHOTTED")
        # Documented explicit historical seed against live manifest clears Studio launchers & agent verification records
        snap_022 = subprocess.run(
            [sys.executable, str(rel_script), *common, "snapshot", "--release", "v0.2.2-9c97910", "--version", "0.2.2", "--commit", "9c97910"],
            capture_output=True, text=True, check=True,
        )
        self.assertEqual(json.loads(snap_022.stdout)["status"], "SNAPSHOTTED")
        snap_022_data = json.loads((agc_home / "manifests" / "v0.2.2-9c97910.json").read_text(encoding="utf-8"))
        self.assertEqual(snap_022_data["studio_launchers"], {})
        self.assertNotIn("agent_verification_records", snap_022_data)

        # Activate new release without --commit -> RELEASE_COMMIT_REQUIRED
        act_nocommit = subprocess.run(
            [sys.executable, str(rel_script), *common, "activate", "--release", "v0.3.1-testsha"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(act_nocommit.returncode, 1)
        self.assertIn("RELEASE_COMMIT_REQUIRED", act_nocommit.stderr)

        # Activate v0.3.1 -> drops stale agent_verification_records and binds commit cleanly
        act = subprocess.run(
            [sys.executable, str(rel_script), *common, "activate", "--release", "v0.3.1-testsha", "--commit", "deadbeef"],
            capture_output=True, text=True, check=True,
        )
        act_pay = json.loads(act.stdout)
        self.assertEqual(act_pay["status"], "ACTIVATED")
        self.assertEqual(act_pay["installed_version"], __version__)
        live_after_act = json.loads((agc_home / "INSTALL_MANIFEST.json").read_text(encoding="utf-8"))
        self.assertEqual(live_after_act["pinned_merge_commit"], "deadbeef")
        self.assertEqual(live_after_act["pinned_commit"], "deadbeef")
        self.assertNotIn("agent_verification_records", live_after_act)
        self.assertTrue((bin_dir / "agc-studio").is_file())
        self.assertTrue((agc_home / "AGC Studio.command").is_file())
        self.assertTrue((app_dir / "AGC Studio.app" / "Contents" / "MacOS" / "agc-studio-launcher").is_file())

        env = dict(os.environ, AGC_HOME=str(agc_home))
        cli_ver = subprocess.run([str(bin_dir / "agc"), "--version"], capture_output=True, text=True, env=env, check=True)
        self.assertIn(__version__, cli_ver.stdout)
        studio_ver = subprocess.run([str(bin_dir / "agc-studio"), "--version"], capture_output=True, text=True, env=env, check=True)
        self.assertIn(__version__, studio_ver.stdout)

        # Install a skill into central library while on v0.3.1
        sk_src = root / "skill_src" / "kept-skill"
        sk_src.mkdir(parents=True)
        (sk_src / "LICENSE").write_text("MIT License\n", encoding="utf-8")
        (sk_src / "SKILL.md").write_text("---\nname: kept-skill\ndescription: Kept.\nversion: 1.0.0\n---\n# Kept\n", encoding="utf-8")
        inst = subprocess.run(
            [str(bin_dir / "agc"), "skill", "install", "--source", str(sk_src.parent), "--skill", "kept-skill"],
            capture_output=True, text=True, env=env, check=True,
        )
        self.assertEqual(json.loads(inst.stdout)["status"], "INSTALLED")

        # Roll back to v0.3-649cb90 -> manifest/current match real historical v0.3, Studio stays present, kept-skill remains VERIFIED
        rb_030 = subprocess.run([sys.executable, str(rel_script), *common, "rollback", "--to", "v0.3-649cb90"], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(rb_030.stdout)["installed_version"], "0.3.0-studio-gui")
        self.assertEqual((agc_home / "current").resolve(), r030.resolve())
        self.assertTrue((bin_dir / "agc-studio").is_file())
        disc_030 = subprocess.run([str(bin_dir / "agc"), "discover"], capture_output=True, text=True, env=env, check=True)
        self.assertIn("kept-skill", disc_030.stdout)
        ver_after_030 = subprocess.run([str(bin_dir / "agc"), "skill", "verify"], capture_output=True, text=True, env=env, check=True)
        self.assertEqual(json.loads(ver_after_030.stdout)["status"], "VERIFIED")
        self.assertIn("kept-skill", json.loads((lib_dir / "skills-lock.json").read_text(encoding="utf-8"))["skills"])

        # Failed GUI -> pre-GUI rollback preserves entire prior AGC Studio.app bundle including extra files
        import importlib.util
        spec = importlib.util.spec_from_file_location("agc_release_mod", str(rel_script))
        rel_mod = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        spec.loader.exec_module(rel_mod)
        extra_res_dir = app_dir / "AGC Studio.app" / "Contents" / "Resources"
        extra_res_dir.mkdir(parents=True, exist_ok=True)
        extra_file = extra_res_dir / "custom.txt"
        extra_file.write_text("keep-bundle\n", encoding="utf-8")
        os.chmod(extra_file, 0o640)
        extra_link = extra_res_dir / "link_info"
        extra_link.symlink_to("../Info.plist")

        # Unrelated prefix-matching siblings must never be deleted by transaction cleanup or restore
        sib_stage = app_dir / ".AGC Studio.app.stage-other"
        sib_stage.mkdir(parents=True)
        (sib_stage / "keep.txt").write_text("sib-stage\n", encoding="utf-8")
        sib_old = app_dir / ".AGC Studio.app.old-other"
        sib_old.mkdir(parents=True)
        (sib_old / "keep.txt").write_text("sib-old\n", encoding="utf-8")

        # Existing bundle publication failure leaves prior bundle, modes, symlinks, and unrelated siblings intact
        real_swap = rel_mod._atomic_swap_dirs

        def _fail_publish_swap(src, dst):
            if ".AGC Studio.app.stage-restore-" not in str(src):
                raise OSError("swap boom")
            return real_swap(src, dst)

        with mock.patch.object(rel_mod, "_atomic_swap_dirs", side_effect=_fail_publish_swap):
            with self.assertRaises(OSError):
                rel_mod.activate_release(agc_home, bin_dir, app_dir, "v0.3.1-testsha", commit="deadbeef")
        self.assertEqual(extra_file.read_text(encoding="utf-8"), "keep-bundle\n")
        self.assertEqual(os.stat(extra_file).st_mode & 0o777, 0o640)
        self.assertTrue(extra_link.is_symlink() and os.readlink(extra_link) == "../Info.plist")
        self.assertEqual((sib_stage / "keep.txt").read_text(encoding="utf-8"), "sib-stage\n")
        self.assertEqual((sib_old / "keep.txt").read_text(encoding="utf-8"), "sib-old\n")

        prev_030_manifest = (agc_home / "INSTALL_MANIFEST.json").read_bytes()
        with mock.patch.object(rel_mod, "_verify_release_state", side_effect=rel_mod.ReleaseError("RELEASE_VERIFY_FAILED", "injected gui->pregui fault")):
            with self.assertRaises(rel_mod.ReleaseError) as ctx_gui_fail:
                rel_mod.rollback_release(agc_home, bin_dir, app_dir, "v0.2.2-9c97910")
            self.assertEqual(ctx_gui_fail.exception.reason, "RELEASE_VERIFY_FAILED")
        self.assertEqual((agc_home / "current").resolve(), r030.resolve())
        self.assertEqual((agc_home / "INSTALL_MANIFEST.json").read_bytes(), prev_030_manifest)
        self.assertEqual(extra_file.read_text(encoding="utf-8"), "keep-bundle\n")
        self.assertTrue((app_dir / "AGC Studio.app" / "Contents" / "Info.plist").is_file())
        self.assertTrue((bin_dir / "agc-studio").is_file())

        # Incomplete recovery from real restore write fault (without mocking _restore_tx_state) raises
        # RELEASE_RECOVERY_INCOMPLETE and preserves .release-tx-*; fresh-process `recover` (with no --app-dir)
        # restores the custom --app-dir bundle with exact file bytes, modes, and symlinks and cleans tx artifacts.
        real_atomic_bytes = rel_mod._atomic_write_bytes
        manifest_file = agc_home / "INSTALL_MANIFEST.json"

        def _fault_manifest_restore(p: Path, data: bytes, mode: int | None = None) -> None:
            if p == manifest_file and b'"0.3.0-studio-gui"' in data:
                raise OSError("injected manifest restore IO error")
            real_atomic_bytes(p, data, mode=mode)

        with mock.patch.object(rel_mod, "_verify_release_state", side_effect=rel_mod.ReleaseError("RELEASE_VERIFY_FAILED", "fault1")), \
             mock.patch.object(rel_mod, "_atomic_write_bytes", side_effect=_fault_manifest_restore):
            with self.assertRaises(rel_mod.ReleaseError) as ctx_inc:
                rel_mod.rollback_release(agc_home, bin_dir, app_dir, "v0.2.2-9c97910")
            self.assertEqual(ctx_inc.exception.reason, "RELEASE_RECOVERY_INCOMPLETE")
        tx_leftovers = list(agc_home.glob(".release-tx-*"))
        self.assertTrue(tx_leftovers)
        tx0 = tx_leftovers[0]
        self.assertTrue((tx0 / "tx_meta.json").is_file())
        self.assertTrue((tx0 / "files" / "INSTALL_MANIFEST.json").is_file())
        self.assertTrue((tx0 / "AGC Studio.app" / "Contents" / "Info.plist").is_file())

        rec_cmd = subprocess.run(
            [sys.executable, str(rel_script), "--agc-home", str(agc_home), "recover"],
            capture_output=True, text=True, check=True,
        )
        self.assertEqual(json.loads(rec_cmd.stdout)["status"], "RECOVERED")
        self.assertEqual(list(agc_home.glob(".release-tx-*")), [])
        self.assertEqual((agc_home / "current").resolve(), r030.resolve())
        self.assertEqual((agc_home / "INSTALL_MANIFEST.json").read_bytes(), prev_030_manifest)
        self.assertEqual(extra_file.read_text(encoding="utf-8"), "keep-bundle\n")
        self.assertEqual(os.stat(extra_file).st_mode & 0o777, 0o640)
        self.assertTrue(extra_link.is_symlink() and os.readlink(extra_link) == "../Info.plist")
        self.assertEqual((sib_stage / "keep.txt").read_text(encoding="utf-8"), "sib-stage\n")
        self.assertEqual((sib_old / "keep.txt").read_text(encoding="utf-8"), "sib-old\n")

        # Unexpected directory at bin_dir/agc-studio is refused without deletion on pre-GUI rollback or activate
        saved_studio_cli = (bin_dir / "agc-studio").read_text(encoding="utf-8")
        (bin_dir / "agc-studio").unlink()
        (bin_dir / "agc-studio").mkdir()
        (bin_dir / "agc-studio" / "marker.txt").write_text("keep-dir\n", encoding="utf-8")
        bad_dir_rb = subprocess.run(
            [sys.executable, str(rel_script), *common, "rollback", "--to", "v0.2.2-9c97910"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(bad_dir_rb.returncode, 1)
        self.assertIn("PROTECTED_PATH_VIOLATION", bad_dir_rb.stderr)
        self.assertEqual((bin_dir / "agc-studio" / "marker.txt").read_text(encoding="utf-8"), "keep-dir\n")
        shutil.rmtree(bin_dir / "agc-studio")
        (bin_dir / "agc-studio").write_text(saved_studio_cli, encoding="utf-8")
        (bin_dir / "agc-studio").chmod(0o755)

        # Roll back to pre-GUI v0.2.2 -> agc-studio & macOS launchers cleanly removed, library kept-skill STILL VERIFIED,
        # and unrelated sibling dirs are preserved
        rb_022 = subprocess.run([sys.executable, str(rel_script), *common, "rollback", "--to", "v0.2.2-9c97910"], capture_output=True, text=True, check=True)
        rb_022_pay = json.loads(rb_022.stdout)
        self.assertFalse(rb_022_pay["studio_enabled"])
        self.assertEqual((agc_home / "current").resolve(), r022.resolve())
        self.assertFalse((bin_dir / "agc-studio").exists())
        self.assertFalse((agc_home / "AGC Studio.command").exists())
        self.assertFalse((app_dir / "AGC Studio.app").exists())
        self.assertEqual((sib_stage / "keep.txt").read_text(encoding="utf-8"), "sib-stage\n")
        self.assertEqual((sib_old / "keep.txt").read_text(encoding="utf-8"), "sib-old\n")
        disc_022 = subprocess.run([str(bin_dir / "agc"), "discover"], capture_output=True, text=True, env=env, check=True)
        self.assertIn("kept-skill", disc_022.stdout)
        ver_after_022 = subprocess.run([str(bin_dir / "agc"), "skill", "verify"], capture_output=True, text=True, env=env, check=True)
        self.assertEqual(json.loads(ver_after_022.stdout)["status"], "VERIFIED")

        # Rollback & activate reject snapshots lacking commit, non-hex/conflicting commits, or mismatched target
        snap_030_path = agc_home / "manifests" / "v0.3-649cb90.json"
        orig_030_snap = snap_030_path.read_text(encoding="utf-8")
        bad_snap_nocommit = json.loads(orig_030_snap)
        bad_snap_nocommit.pop("pinned_merge_commit", None)
        bad_snap_nocommit.pop("pinned_commit", None)
        snap_030_path.write_text(json.dumps(bad_snap_nocommit), encoding="utf-8")
        rb_nocommit = subprocess.run([sys.executable, str(rel_script), *common, "rollback", "--to", "v0.3-649cb90"], capture_output=True, text=True, check=False)
        self.assertEqual(rb_nocommit.returncode, 1)
        self.assertIn("RELEASE_COMMIT_REQUIRED", rb_nocommit.stderr)

        bad_snap_nonhex = json.loads(orig_030_snap)
        bad_snap_nonhex["pinned_merge_commit"] = 1234567
        bad_snap_nonhex["pinned_commit"] = "not-a-hex-sha"
        snap_030_path.write_text(json.dumps(bad_snap_nonhex), encoding="utf-8")
        act_badhex = subprocess.run(
            [sys.executable, str(rel_script), *common, "activate", "--release", "v0.3-649cb90"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(act_badhex.returncode, 1)
        self.assertIn("RELEASE_IDENTITY_MISMATCH", act_badhex.stderr)

        bad_snap_target = json.loads(orig_030_snap)
        bad_snap_target["stable_release_symlink"] = {"link": str(agc_home / "current"), "target": str(r022)}
        snap_030_path.write_text(json.dumps(bad_snap_target), encoding="utf-8")
        rb_badtarget = subprocess.run([sys.executable, str(rel_script), *common, "rollback", "--to", "v0.3-649cb90"], capture_output=True, text=True, check=False)
        self.assertEqual(rb_badtarget.returncode, 1)
        self.assertIn("RELEASE_IDENTITY_MISMATCH", rb_badtarget.stderr)
        act_badtarget = subprocess.run(
            [sys.executable, str(rel_script), *common, "activate", "--release", "v0.3-649cb90", "--commit", "649cb90"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(act_badtarget.returncode, 1)
        self.assertIn("RELEASE_IDENTITY_MISMATCH", act_badtarget.stderr)
        self.assertEqual((agc_home / "current").resolve(), r022.resolve())
        snap_030_path.write_text(orig_030_snap, encoding="utf-8")

        # Verify rollback to v0.2.2 reconstructed manifest commits cleanly without inheriting v0.3/v0.3.1
        live_after_022 = json.loads((agc_home / "INSTALL_MANIFEST.json").read_text(encoding="utf-8"))
        self.assertEqual(live_after_022["pinned_merge_commit"], "9c97910")
        self.assertEqual(live_after_022["pinned_commit"], "9c97910")
        self.assertNotIn("agent_verification_records", live_after_022)

        # Fail closed when target release lacks a manifest snapshot
        rb_miss = subprocess.run([sys.executable, str(rel_script), *common, "rollback", "--to", "v0.0.0-nosnap"], capture_output=True, text=True, check=False)
        self.assertEqual(rb_miss.returncode, 1)
        self.assertIn("MISSING_MANIFEST_SNAPSHOT", rb_miss.stderr)
        self.assertEqual((agc_home / "current").resolve(), r022.resolve())

        # Path/ID confinement: traversal ID and protected launcher symlink fail closed
        bad_id = subprocess.run(
            [sys.executable, str(rel_script), *common, "activate", "--release", "../escape", "--commit", "deadbeef"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(bad_id.returncode, 1)
        self.assertIn("INVALID_RELEASE_ID", bad_id.stderr)

        prot_bin = self.tmp / "prot_bin"
        prot_bin.mkdir(parents=True)
        (prot_bin / "agc").symlink_to(lib_dir / "catalog.json")
        bad_prot = subprocess.run(
            [
                sys.executable, str(rel_script),
                "--agc-home", str(agc_home), "--bin-dir", str(prot_bin), "--app-dir", str(app_dir),
                "activate", "--release", "v0.3-649cb90", "--commit", "649cb90",
            ],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(bad_prot.returncode, 1)
        self.assertIn("PROTECTED_PATH_VIOLATION", bad_prot.stderr)

        # Case-insensitive APFS alias paths into protected directories (LIBRARY, MANIFESTS, RELEASES) fail closed
        if rel_mod._is_case_insensitive_dir(agc_home):
            for alias_dir in (agc_home / "LIBRARY", agc_home / "MANIFESTS", agc_home / "RELEASES"):
                bad_ci = subprocess.run(
                    [
                        sys.executable, str(rel_script),
                        "--agc-home", str(agc_home), "--bin-dir", str(alias_dir), "--app-dir", str(app_dir),
                        "activate", "--release", "v0.3-649cb90", "--commit", "649cb90",
                    ],
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(bad_ci.returncode, 1)
                self.assertIn("PROTECTED_PATH_VIOLATION", bad_ci.stderr)
            self.assertFalse((lib_dir / "agc").exists())
            self.assertFalse((lib_dir / "agc-studio").exists())

        # UNRECOGNIZED_APP_BUNDLE refuses symlinked Contents/MacOS pointing into library & XML-comment-spoofed Info.plist
        sym_bundle = app_dir / "AGC Studio.app"
        sym_bundle.mkdir(parents=True)
        (sym_bundle / "Contents").symlink_to(lib_dir)
        bad_sym_bundle = subprocess.run(
            [sys.executable, str(rel_script), *common, "activate", "--release", "v0.3-649cb90", "--commit", "649cb90"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(bad_sym_bundle.returncode, 1)
        self.assertIn("UNRECOGNIZED_APP_BUNDLE", bad_sym_bundle.stderr)
        self.assertFalse((lib_dir / "MacOS").exists())
        shutil.rmtree(sym_bundle)

        foreign_app = app_dir / "AGC Studio.app" / "Contents"
        foreign_app.mkdir(parents=True)
        (foreign_app / "Info.plist").write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!-- io.github.agateuu1234-bit.agc-studio -->\n'
            '<plist version="1.0"><dict><key>CFBundleIdentifier</key><string>com.unrelated.app</string></dict></plist>\n',
            encoding="utf-8",
        )
        bad_app = subprocess.run(
            [sys.executable, str(rel_script), *common, "activate", "--release", "v0.3-649cb90", "--commit", "649cb90"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(bad_app.returncode, 1)
        self.assertIn("UNRECOGNIZED_APP_BUNDLE", bad_app.stderr)
        self.assertTrue((foreign_app / "Info.plist").is_file())
        self.assertEqual((agc_home / "current").resolve(), r022.resolve())
        shutil.rmtree(app_dir / "AGC Studio.app")

        # Activation failure BEFORE Info.plist publication when AGC Studio.app was absent leaves NO partial bundle
        # and does not block subsequent activation.
        real_write_text = rel_mod._atomic_write_text

        def _fail_before_plist(path: Path, content: str, mode: int | None = None) -> None:
            if path.name == "Info.plist" and ".AGC Studio.app.stage-" in str(path):
                raise OSError("injected plist write fault")
            real_write_text(path, content, mode=mode)

        with mock.patch.object(rel_mod, "_atomic_write_text", side_effect=_fail_before_plist):
            with self.assertRaises(OSError):
                rel_mod.activate_release(agc_home, bin_dir, app_dir, "v0.3-649cb90", commit="649cb90")
        self.assertFalse((app_dir / "AGC Studio.app").exists())
        self.assertEqual({p.name for p in app_dir.glob(".AGC Studio.app.*")}, {sib_stage.name, sib_old.name})
        self.assertEqual((agc_home / "current").resolve(), r022.resolve())
        act_recover_ok = rel_mod.activate_release(agc_home, bin_dir, app_dir, "v0.3-649cb90", commit="649cb90")
        self.assertEqual(act_recover_ok["status"], "ACTIVATED")
        rel_mod.rollback_release(agc_home, bin_dir, app_dir, "v0.2.2-9c97910")

        # Publish-failure rollback recovery restores prior current symlink and manifest
        prev_manifest_bytes = (agc_home / "INSTALL_MANIFEST.json").read_bytes()
        with mock.patch.object(rel_mod, "_verify_release_state", side_effect=rel_mod.ReleaseError("RELEASE_VERIFY_FAILED", "injected fault")):
            with self.assertRaises(rel_mod.ReleaseError):
                rel_mod.activate_release(agc_home, bin_dir, app_dir, "v0.3-649cb90", commit="649cb90")
        self.assertEqual((agc_home / "current").resolve(), r022.resolve())
        self.assertEqual((agc_home / "INSTALL_MANIFEST.json").read_bytes(), prev_manifest_bytes)
        self.assertFalse((bin_dir / "agc-studio").exists())

        # RELEASE_LOCK_BUSY when another process holds .agc-release.lock
        import fcntl
        lock_fd = os.open(str(agc_home / ".agc-release.lock"), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            busy = subprocess.run(
                [sys.executable, str(rel_script), *common, "rollback", "--to", "v0.3-649cb90"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(busy.returncode, 1)
            self.assertIn("RELEASE_LOCK_BUSY", busy.stderr)
        finally:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)

        # Interrupted activate split-brain (current already points to v0.3.1, live manifest still targets v0.3-649cb90):
        # retrying activate recovers cleanly without rejecting old manifest against new release.
        rel_mod.rollback_release(agc_home, bin_dir, app_dir, "v0.3-649cb90")
        rel_mod._atomic_symlink(agc_home / "releases" / "v0.3.1-testsha", agc_home / "current")
        retry_act = subprocess.run(
            [sys.executable, str(rel_script), *common, "activate", "--release", "v0.3.1-testsha", "--commit", "deadbeef"],
            capture_output=True, text=True, check=True,
        )
        self.assertEqual(json.loads(retry_act.stdout)["status"], "ACTIVATED")

        # Same-target conflicting valid 40-char SHAs fail closed; different-target historical seed still works
        sha_a = "a" * 40
        sha_b = "b" * 40
        sha_c = "c" * 40
        snap_conflict = subprocess.run(
            [
                sys.executable, str(rel_script), *common,
                "snapshot", "--release", "v0.3.1-testsha", "--version", __version__, "--commit", sha_a,
            ],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(snap_conflict.returncode, 1)
        self.assertIn("RELEASE_IDENTITY_MISMATCH", snap_conflict.stderr)

        live_031 = json.loads(manifest_file.read_text(encoding="utf-8"))
        snap_031_path = agc_home / "manifests" / "v0.3.1-testsha.json"
        snap_031_orig = snap_031_path.read_text(encoding="utf-8")
        live_031_orig = manifest_file.read_text(encoding="utf-8")
        try:
            snap_diff = dict(live_031, pinned_merge_commit=sha_b, pinned_commit=sha_b)
            live_diff = dict(live_031, pinned_merge_commit=sha_a, pinned_commit=sha_a)
            snap_031_path.write_text(json.dumps(snap_diff, indent=2) + "\n", encoding="utf-8")
            manifest_file.write_text(json.dumps(live_diff, indent=2) + "\n", encoding="utf-8")
            act_snap_conflict = subprocess.run(
                [sys.executable, str(rel_script), *common, "activate", "--release", "v0.3.1-testsha"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(act_snap_conflict.returncode, 1)
            self.assertIn("RELEASE_IDENTITY_MISMATCH", act_snap_conflict.stderr)

            snap_031_path.write_text(json.dumps(live_diff, indent=2) + "\n", encoding="utf-8")
            act_arg_conflict = subprocess.run(
                [sys.executable, str(rel_script), *common, "activate", "--release", "v0.3.1-testsha", "--commit", sha_c],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(act_arg_conflict.returncode, 1)
            self.assertIn("RELEASE_IDENTITY_MISMATCH", act_arg_conflict.stderr)
        finally:
            snap_031_path.write_text(snap_031_orig, encoding="utf-8")
            manifest_file.write_text(live_031_orig, encoding="utf-8")

        reseed_022 = subprocess.run(
            [sys.executable, str(rel_script), *common, "snapshot", "--release", "v0.2.2-9c97910", "--version", "0.2.2", "--commit", "9c97910"],
            capture_output=True, text=True, check=True,
        )
        self.assertEqual(json.loads(reseed_022.stdout)["status"], "SNAPSHOTTED")

        # Custom paths with spaces, quotes, and $HOME/$VAR are shell-quoted cleanly across all launchers
        weird_root = root / "weird 'dir' \"q\" $HOME $AGC_VAR"
        w_home = weird_root / "agc home"
        w_bin = weird_root / "bin dir"
        w_app = weird_root / "app dir"
        shutil.copytree(agc_home / "releases" / "v0.3.1-testsha", w_home / "releases" / "v0.3.1-testsha")
        shutil.copytree(lib_dir, w_home / "library")
        subprocess.run(
            [
                sys.executable, str(rel_script),
                "--agc-home", str(w_home), "--bin-dir", str(w_bin), "--app-dir", str(w_app),
                "activate", "--release", "v0.3.1-testsha", "--commit", "deadbeef",
            ],
            capture_output=True, text=True, check=True,
        )
        w_env = dict(os.environ, AGC_HOME=str(w_home), AGC_VAR="BROKEN")
        for launcher_path in (
            w_bin / "agc",
            w_bin / "agc-studio",
            w_home / "AGC Studio.command",
            w_app / "AGC Studio.app" / "Contents" / "MacOS" / "agc-studio-launcher",
        ):
            out_v = subprocess.run([str(launcher_path), "--version", "--extra-ignored"], capture_output=True, text=True, env=w_env, check=True)
            self.assertIn(__version__, out_v.stdout, launcher_path)

        # R5 Majors 1-3 & Minor 1:
        # 1) Relative paths passed from cwd A persist as absolute paths -> recover works from a DIFFERENT cwd B
        #    AND preserves exact root dir mode (0o750) + raw symlink spelling (e.g. "./../Info.plist")
        r5_root = root / "r5_cases"
        cwd_a = r5_root / "cwd_a"
        cwd_b = r5_root / "cwd_b"
        cwd_a.mkdir(parents=True)
        cwd_b.mkdir(parents=True)
        rel_agc_home = Path("rel_home")
        rel_bin_dir = Path("rel_bin")
        rel_app_dir = Path("rel_app")
        r5_home = cwd_a / rel_agc_home
        r5_bin = cwd_a / rel_bin_dir
        r5_app = cwd_a / rel_app_dir
        shutil.copytree(agc_home / "releases" / "v0.3-649cb90", r5_home / "releases" / "v0.3-649cb90")
        shutil.copytree(agc_home / "releases" / "v0.3.1-testsha", r5_home / "releases" / "v0.3.1-testsha")
        shutil.copytree(lib_dir, r5_home / "library")
        r5_common = ["--agc-home", str(rel_agc_home), "--bin-dir", str(rel_bin_dir), "--app-dir", str(rel_app_dir)]
        subprocess.run(
            [sys.executable, str(rel_script), *r5_common, "activate", "--release", "v0.3-649cb90", "--commit", "649cb90"],
            cwd=cwd_a, capture_output=True, text=True, check=True,
        )
        r5_bundle = r5_app / "AGC Studio.app"
        (r5_bundle / "Contents" / "Resources").mkdir(parents=True, exist_ok=True)
        raw_link = r5_bundle / "Contents" / "Resources" / "raw_link"
        raw_link.symlink_to("./../Info.plist")
        os.chmod(r5_bundle, 0o750)
        os.chmod(r5_bin / "agc", 0o750)
        pre_r5_manifest = (r5_home / "INSTALL_MANIFEST.json").read_bytes()

        # Interrupted activation before manifest publication (tx remains "state": "pending")
        real_r5_atomic_bytes = rel_mod._atomic_write_bytes

        def _fault_r5_manifest(p: Path, data: bytes, mode: int | None = None) -> None:
            if p == (r5_home / "INSTALL_MANIFEST.json") and b"v0.3.1-testsha" in data:
                raise OSError("injected manifest write fault")
            real_r5_atomic_bytes(p, data, mode=mode)

        with mock.patch.object(rel_mod, "_atomic_write_bytes", side_effect=_fault_r5_manifest):
            with mock.patch.object(rel_mod, "_cleanup_tx_state"):  # simulate SIGKILL / incomplete restore leaving pending journal
                with mock.patch.object(rel_mod, "_restore_tx_state", return_value=["simulated restore interruption"]):
                    with self.assertRaises(rel_mod.ReleaseError) as pend_ctx:
                        rel_mod.activate_release(r5_home, r5_bin, r5_app, "v0.3.1-testsha", commit="deadbeef")
                    self.assertEqual(pend_ctx.exception.reason, "RELEASE_RECOVERY_INCOMPLETE")

        # While pending journal exists, subsequent activate/rollback must fail closed with PENDING_TRANSACTION_EXISTS
        blocked_act = subprocess.run(
            [sys.executable, str(rel_script), "--agc-home", str(r5_home), "--bin-dir", str(r5_bin), "--app-dir", str(r5_app),
             "activate", "--release", "v0.3.1-testsha", "--commit", "deadbeef"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(blocked_act.returncode, 1)
        self.assertIn("PENDING_TRANSACTION_EXISTS", blocked_act.stderr)

        # Fresh-process recover from DIFFERENT cwd_b using relative journal paths recorded from cwd_a -> recovers & preserves root mode + raw symlink!
        # Also test cwd_a relative _capture_tx_state journal directly:
        r5_pending_tx = list(r5_home.glob(".release-tx-*"))[0]
        rec_diff_cwd = subprocess.run(
            [sys.executable, str(rel_script), "--agc-home", str(r5_home), "recover", "--tx-dir", str(r5_pending_tx)],
            cwd=cwd_b, capture_output=True, text=True, check=True,
        )
        self.assertEqual(json.loads(rec_diff_cwd.stdout)["status"], "RECOVERED")
        self.assertEqual((r5_home / "INSTALL_MANIFEST.json").read_bytes(), pre_r5_manifest)
        self.assertEqual(os.lstat(r5_bundle).st_mode & 0o777, 0o750)
        self.assertEqual(os.readlink(raw_link), "./../Info.plist")

        # Capture a pending tx using RELATIVE Path objects from cwd_a, then run recover from cwd_b
        old_cwd = os.getcwd()
        try:
            os.chdir(cwd_a)
            rel_tx = rel_mod._capture_tx_state(rel_agc_home, rel_bin_dir, rel_app_dir)
            rel_tx_meta = json.loads((rel_tx["tx_dir"] / "tx_meta.json").read_text(encoding="utf-8"))
            self.assertTrue(Path(rel_tx_meta["bin_dir"]).is_absolute())
            self.assertTrue(Path(rel_tx_meta["app_dir"]).is_absolute())
            self.assertEqual(rel_tx_meta["state"], "pending")
        finally:
            os.chdir(old_cwd)
        rec_rel_cwd_b = subprocess.run(
            [sys.executable, str(rel_script), "--agc-home", str(r5_home), "recover"],
            cwd=cwd_b, capture_output=True, text=True, check=True,
        )
        self.assertEqual(json.loads(rec_rel_cwd_b.stdout)["status"], "RECOVERED")

        # Malformed journals rejected BEFORE any writes, leaving live state & siblings intact:
        r5_sib = r5_app / ".AGC Studio.app.stage-other"
        r5_sib.mkdir(parents=True)
        (r5_sib / "keep.txt").write_text("intact\n", encoding="utf-8")
        os.chmod(r5_home / "INSTALL_MANIFEST.json", 0o600)
        valid_base_tx = rel_mod._capture_tx_state(r5_home, r5_bin, r5_app)
        valid_meta_bytes = (valid_base_tx["tx_dir"] / "tx_meta.json").read_bytes()
        valid_meta = json.loads(valid_meta_bytes)
        bad_tx_cases: list[tuple[str, dict]] = []
        # 1) relative destination
        m1 = json.loads(valid_meta_bytes)
        m1["bin_dir"] = "rel_bin"
        bad_tx_cases.append(("relative_bin_dir", m1))
        # 2) invalid kind
        m2 = json.loads(valid_meta_bytes)
        m2["items"]["agc"] = {"kind": "bogus", "path": str((r5_bin / "agc").resolve())}
        bad_tx_cases.append(("bad_kind", m2))
        # 3) temp path not owned by tx_id
        m3 = json.loads(valid_meta_bytes)
        m3["owned_temp_paths"] = [str(r5_sib.resolve())]
        bad_tx_cases.append(("foreign_temp", m3))
        # 4) absent state pointing at an existing directory (simulated at bin_dir/agc-studio)
        unexp_studio_dir = r5_bin / "agc-studio"
        shutil.copy2(unexp_studio_dir, r5_home / "saved_studio_bin")
        unexp_studio_dir.unlink()
        unexp_studio_dir.mkdir()
        m4 = json.loads(valid_meta_bytes)
        m4["items"]["agc_studio"] = {"kind": "absent", "path": str(unexp_studio_dir.resolve()), "symlink_target": None, "mode": None, "backup_file": None}
        bad_tx_cases.append(("absent_dir", m4))
        for label, bad_meta in bad_tx_cases:
            (valid_base_tx["tx_dir"] / "tx_meta.json").write_text(json.dumps(bad_meta), encoding="utf-8")
            bad_rec = subprocess.run(
                [sys.executable, str(rel_script), "--agc-home", str(r5_home), "recover"],
                cwd=cwd_b, capture_output=True, text=True, check=False,
            )
            self.assertEqual(bad_rec.returncode, 1, label)
            self.assertIn("INVALID_RECOVERY_TX", bad_rec.stderr, label)
            self.assertEqual((r5_sib / "keep.txt").read_text(encoding="utf-8"), "intact\n", label)
            self.assertEqual((r5_home / "INSTALL_MANIFEST.json").read_bytes(), pre_r5_manifest, label)
        unexp_studio_dir.rmdir()
        shutil.move(str(r5_home / "saved_studio_bin"), str(unexp_studio_dir))
        (valid_base_tx["tx_dir"] / "tx_meta.json").write_bytes(valid_meta_bytes)
        subprocess.run(
            [sys.executable, str(rel_script), "--agc-home", str(r5_home), "recover"],
            cwd=cwd_b, capture_output=True, text=True, check=True,
        )

        # Interruption AFTER successful verification (journal committed) -> recover cleans journal WITHOUT reverting v0.3.1,
        # and a committed journal left on disk is cleaned cleanly by subsequent rollback/activate!
        with mock.patch.object(rel_mod, "_cleanup_tx_state", side_effect=RuntimeError("cleanup crash")):
            with self.assertRaises(RuntimeError):
                rel_mod.activate_release(r5_home, r5_bin, r5_app, "v0.3.1-testsha", commit="deadbeef")
        committed_rec = subprocess.run(
            [sys.executable, str(rel_script), "--agc-home", str(r5_home), "recover"],
            cwd=cwd_b, capture_output=True, text=True, check=True,
        )
        self.assertEqual(json.loads(committed_rec.stdout)["status"], "CLEANED_COMMITTED_TX")
        self.assertEqual((r5_home / "current").resolve(), (r5_home / "releases" / "v0.3.1-testsha").resolve())
        self.assertEqual(list(r5_home.glob(".release-tx-*")), [])

        with mock.patch.object(rel_mod, "_cleanup_tx_state", side_effect=RuntimeError("cleanup crash 2")):
            with self.assertRaises(RuntimeError):
                rel_mod.rollback_release(r5_home, r5_bin, r5_app, "v0.3-649cb90")
        # Next activate sweeps the committed journal automatically and succeeds!
        post_comm = subprocess.run(
            [sys.executable, str(rel_script), "--agc-home", str(r5_home), "--bin-dir", str(r5_bin), "--app-dir", str(r5_app),
             "activate", "--release", "v0.3.1-testsha", "--commit", "deadbeef"],
            capture_output=True, text=True, check=True,
        )
        self.assertEqual(json.loads(post_comm.stdout)["status"], "ACTIVATED")
        self.assertEqual(list(r5_home.glob(".release-tx-*")), [])

        # R5 Major 2: native exchange unavailable fails closed with ATOMIC_EXCHANGE_UNSUPPORTED
        with mock.patch.object(rel_mod.sys, "platform", "unknown"):
            with self.assertRaises(rel_mod.ReleaseError) as swap_unsup:
                rel_mod._atomic_swap_dirs(r5_bundle, r5_bundle)
            self.assertEqual(swap_unsup.exception.reason, "ATOMIC_EXCHANGE_UNSUPPORTED")

        # R5 Major 3: conflicting historical reseed via snapshot fails closed with RELEASE_IDENTITY_MISMATCH
        snap_022_file = agc_home / "manifests" / "v0.2.2-9c97910.json"
        snap_022_before = snap_022_file.read_bytes()
        reseed_conflict = subprocess.run(
            [sys.executable, str(rel_script), *common, "snapshot", "--release", "v0.2.2-9c97910", "--version", "0.2.2", "--commit", "deadbeef"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(reseed_conflict.returncode, 1)
        self.assertIn("RELEASE_IDENTITY_MISMATCH", reseed_conflict.stderr)
        self.assertEqual(snap_022_file.read_bytes(), snap_022_before)


if __name__ == "__main__":
    unittest.main()
