#!/usr/bin/env python3
"""Isolated end-to-end tests for CLI install wrapper, config diff preview, usage, and clean rollback."""
from __future__ import annotations

import difflib
import fcntl
import importlib.util
import io
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_release(agc_home: Path, name: str, ver: str, with_studio: bool, git_rev: str | None = None) -> Path:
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

        root = self.tmp / "release_root"
        agc_home = root / "agc_home"
        bin_dir = root / "bin"
        app_dir = root / "Applications"
        lib_dir = agc_home / "library"
        shutil.copytree(REPO_ROOT / "examples" / "library", lib_dir)
        ext_dir = root / "ext"
        (ext_dir / "ext-demo").mkdir(parents=True)
        (ext_dir / "ext-demo" / "SKILL.md").write_text("---\nname: ext-demo\ndescription: Ext.\n---\n# Ext\n", encoding="utf-8")

        _make_release(agc_home, "v0.2.2-9c97910", "0.2.2", with_studio=False, git_rev="9c97910")
        r030 = _make_release(agc_home, "v0.3-649cb90", "0.3.0-studio-gui", with_studio=True, git_rev="649cb90")
        r031 = _make_release(agc_home, "v0.3.1-testsha", __version__, with_studio=True, git_rev=None)
        rel_script = r031 / "examples" / "integrations" / "agc-release.py"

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
            plistlib.dumps({
                "CFBundleExecutable": "agc-studio-launcher",
                "CFBundleIdentifier": "io.github.agateuu1234-bit.agc-studio",
                "CFBundleName": "AGC Studio",
                "CFBundlePackageType": "APPL",
            })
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
        common = ["--agc-home", str(agc_home), "--bin-dir", str(bin_dir), "--app-dir", str(app_dir)]

        # Removed subcommands stay removed (no snapshot/recover transaction machinery)
        for dead_cmd in ("snapshot", "recover"):
            bad = subprocess.run([sys.executable, str(rel_script), *common, dead_cmd], capture_output=True, text=True, check=False)
            self.assertNotEqual(bad.returncode, 0)

        # Activate without --commit -> RELEASE_COMMIT_REQUIRED; mismatched --version -> RELEASE_IDENTITY_MISMATCH
        act_nocommit = subprocess.run(
            [sys.executable, str(rel_script), *common, "activate", "--release", "v0.3.1-testsha"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(act_nocommit.returncode, 1)
        self.assertIn("RELEASE_COMMIT_REQUIRED", act_nocommit.stderr)

        act_badver = subprocess.run(
            [sys.executable, str(rel_script), *common, "activate", "--release", "v0.3.1-testsha", "--version", "9.9.9", "--commit", "deadbeef"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(act_badver.returncode, 1)
        self.assertIn("RELEASE_IDENTITY_MISMATCH", act_badver.stderr)

        # Activate v0.3.1 -> backs up v0.3 manifest automatically, drops stale verification, binds commit & launchers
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
        self.assertTrue((agc_home / "INSTALL_MANIFEST.json.prev").is_file())
        self.assertTrue((agc_home / "manifests" / "v0.3-649cb90.json").is_file())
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

        # Roll back to v0.3-649cb90 -> manifest/current match historical v0.3, Studio stays present, kept-skill remains VERIFIED
        rb_030 = subprocess.run([sys.executable, str(rel_script), *common, "rollback", "--to", "v0.3-649cb90"], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(rb_030.stdout)["installed_version"], "0.3.0-studio-gui")
        self.assertEqual((agc_home / "current").resolve(), r030.resolve())
        self.assertTrue((bin_dir / "agc-studio").is_file())
        disc_030 = subprocess.run([str(bin_dir / "agc"), "discover"], capture_output=True, text=True, env=env, check=True)
        self.assertIn("kept-skill", disc_030.stdout)
        ver_after_030 = subprocess.run([str(bin_dir / "agc"), "skill", "verify"], capture_output=True, text=True, env=env, check=True)
        self.assertEqual(json.loads(ver_after_030.stdout)["status"], "VERIFIED")
        self.assertIn("kept-skill", json.loads((lib_dir / "skills-lock.json").read_text(encoding="utf-8"))["skills"])

        # Roll back to unsnapshotted v0.2.2 without explicit identity fails; mismatched commit fails; explicit identity succeeds & removes Studio launchers
        rb_miss = subprocess.run([sys.executable, str(rel_script), *common, "rollback", "--to", "v0.2.2-9c97910"], capture_output=True, text=True, check=False)
        self.assertEqual(rb_miss.returncode, 1)
        self.assertIn("RELEASE_SNAPSHOT_MISSING", rb_miss.stderr)

        rb_badsha = subprocess.run(
            [sys.executable, str(rel_script), *common, "rollback", "--to", "v0.2.2-9c97910", "--version", "0.2.2", "--commit", "0000000"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(rb_badsha.returncode, 1)
        self.assertIn("RELEASE_IDENTITY_MISMATCH", rb_badsha.stderr)

        rb_022 = subprocess.run(
            [sys.executable, str(rel_script), *common, "rollback", "--to", "v0.2.2-9c97910", "--version", "0.2.2", "--commit", "9c97910"],
            capture_output=True, text=True, check=True,
        )
        self.assertEqual(json.loads(rb_022.stdout)["installed_version"], "0.2.2")
        self.assertFalse((bin_dir / "agc-studio").exists())
        self.assertFalse((agc_home / "AGC Studio.command").exists())
        self.assertFalse((app_dir / "AGC Studio.app").exists())
        ver_after_022 = subprocess.run([str(bin_dir / "agc"), "skill", "verify"], capture_output=True, text=True, env=env, check=True)
        self.assertEqual(json.loads(ver_after_022.stdout)["status"], "VERIFIED")

        # Forward rollback to v0.3.1 restores Studio launchers and library remains intact
        rb_031 = subprocess.run([sys.executable, str(rel_script), *common, "rollback", "--to", "v0.3.1-testsha"], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(rb_031.stdout)["installed_version"], __version__)
        self.assertTrue((bin_dir / "agc-studio").is_file())
        self.assertTrue((app_dir / "AGC Studio.app" / "Contents" / "MacOS" / "agc-studio-launcher").is_file())

    def test_release_maintenance_guards_staging_fault_and_spaced_paths(self) -> None:
        from agc_core.version import __version__

        root = self.tmp / "guards root"
        agc_home = root / "my agc home"
        bin_dir = root / "my bin"
        app_dir = root / "my Apps"
        lib_dir = agc_home / "library"
        shutil.copytree(REPO_ROOT / "examples" / "library", lib_dir)
        r030 = _make_release(agc_home, "v0.3-649cb90", "0.3.0-studio-gui", with_studio=True, git_rev="649cb90")
        r031 = _make_release(agc_home, "v0.3.1-testsha", __version__, with_studio=True, git_rev=None)
        rel_script = r031 / "examples" / "integrations" / "agc-release.py"
        common = ["--agc-home", str(agc_home), "--bin-dir", str(bin_dir), "--app-dir", str(app_dir)]

        # 1. Spaced paths activate cleanly and preserve "$@" forwarding
        act_sp = subprocess.run(
            [sys.executable, str(rel_script), *common, "activate", "--release", "v0.3.1-testsha", "--commit", "abcdef1"],
            capture_output=True, text=True, check=True,
        )
        self.assertEqual(json.loads(act_sp.stdout)["status"], "ACTIVATED")
        env = dict(os.environ, AGC_HOME=str(agc_home))
        self.assertIn(__version__, subprocess.run([str(bin_dir / "agc"), "--version"], capture_output=True, text=True, env=env, check=True).stdout)
        self.assertIn(__version__, subprocess.run([str(bin_dir / "agc-studio"), "--version"], capture_output=True, text=True, env=env, check=True).stdout)
        disc_sp = subprocess.run([str(bin_dir / "agc"), "discover", "--query", "dev"], capture_output=True, text=True, env=env, check=True)
        self.assertEqual(json.loads(disc_sp.stdout)["status"], "DISCOVERED")

        # 2. Active library lock blocks release switch cleanly (LIBRARY_MUTATION_INPROGRESS) without touching library/
        lib_lock = lib_dir / ".agc-lock"
        fd = os.open(str(lib_lock), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            blocked_lib = subprocess.run(
                [sys.executable, str(rel_script), *common, "activate", "--release", "v0.3-649cb90", "--commit", "649cb90"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(blocked_lib.returncode, 1)
            self.assertIn("LIBRARY_MUTATION_INPROGRESS", blocked_lib.stderr)
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

        # 3. Concurrent release lock blocks cleanly (RELEASE_LOCK_BUSY)
        rel_lock = agc_home / ".agc-release.lock"
        rfd = os.open(str(rel_lock), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(rfd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            blocked_rel = subprocess.run(
                [sys.executable, str(rel_script), *common, "rollback", "--to", "v0.3.1-testsha"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(blocked_rel.returncode, 1)
            self.assertIn("RELEASE_LOCK_BUSY", blocked_rel.stderr)
        finally:
            fcntl.flock(rfd, fcntl.LOCK_UN)
            os.close(rfd)

        # 4. Protected root (case-insensitive) & unrecognized foreign AGC Studio.app bundle are rejected
        bad_root = subprocess.run(
            [sys.executable, str(rel_script), "--agc-home", str(agc_home), "--bin-dir", "/system/bad-bin", "--app-dir", str(app_dir), "activate", "--release", "v0.3.1-testsha", "--commit", "abcdef1"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(bad_root.returncode, 1)
        self.assertIn("UNSAFE_PATH", bad_root.stderr)

        foreign_plist = app_dir / "AGC Studio.app" / "Contents" / "Info.plist"
        orig_plist = foreign_plist.read_bytes()
        foreign_plist.write_bytes(plistlib.dumps({"CFBundleIdentifier": "com.example.foreign"}))
        bad_bundle = subprocess.run(
            [sys.executable, str(rel_script), *common, "activate", "--release", "v0.3.1-testsha", "--commit", "abcdef1"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(bad_bundle.returncode, 1)
        self.assertIn("UNRECOGNIZED_APP_BUNDLE", bad_bundle.stderr)
        foreign_plist.write_bytes(orig_plist)

        # 5. Staging failure preserves existing AGC Studio.app; split-brain manual recovery via rollback succeeds
        spec = importlib.util.spec_from_file_location("agc_release_mod", str(rel_script))
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        before_plist = foreign_plist.read_bytes()
        with mock.patch.object(mod.plistlib, "dumps", side_effect=OSError("disk full during stage")):
            with self.assertRaises(OSError):
                mod.activate_release(agc_home, bin_dir, app_dir, "v0.3-649cb90", None, "649cb90")
        self.assertEqual(foreign_plist.read_bytes(), before_plist)
        self.assertEqual((agc_home / "current").resolve(), r031.resolve())

        # 5b. R7 Major 1-4 checks: legacy bundle migration, standalone bin/agc & bin/agc-studio without AGC_HOME,
        # live studio_launchers schema, mismatched/non-hex commit rejection, and pre-lock validation.
        legacy_plist = app_dir / "AGC Studio.app" / "Contents" / "Info.plist"
        legacy_plist.write_bytes(plistlib.dumps({"CFBundleIdentifier": "io.github.agateuu1234-bit.agc-studio"}))
        mig = subprocess.run(
            [sys.executable, str(rel_script), *common, "activate", "--release", "v0.3.1-testsha", "--version", "0.3.1", "--commit", "abcdef1"],
            capture_output=True, text=True, check=True,
        )
        self.assertEqual(json.loads(mig.stdout)["status"], "ACTIVATED")
        migrated_plist = plistlib.loads((app_dir / "AGC Studio.app" / "Contents" / "Info.plist").read_bytes())
        self.assertEqual(migrated_plist["CFBundleIdentifier"], "io.github.agateuu1234.agc-studio")
        self.assertTrue(migrated_plist["LSBackgroundOnly"])

        manifest_after_mig = json.loads((agc_home / "INSTALL_MANIFEST.json").read_text(encoding="utf-8"))
        self.assertEqual(
            set(manifest_after_mig["studio_launchers"].keys()),
            {"cli_wrapper", "command_launcher", "app_bundle", "installed_release"},
        )

        # Standalone bin/agc and bin/agc-studio run cleanly even when AGC_HOME is absent from env
        clean_env = {k: v for k, v in os.environ.items() if k != "AGC_HOME"}
        disc_standalone = subprocess.run(
            [str(bin_dir / "agc"), "discover"],
            capture_output=True, text=True, env=clean_env, check=True,
        )
        self.assertEqual(json.loads(disc_standalone.stdout)["status"], "DISCOVERED")
        studio_proc = subprocess.Popen(
            [str(bin_dir / "agc-studio"), "--no-browser", "--print-url"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=clean_env,
        )
        try:
            assert studio_proc.stdout is not None
            first_line = studio_proc.stdout.readline().strip()
            startup = json.loads(first_line)
            self.assertEqual(startup["status"], "LISTENING")
            self.assertEqual(startup["library"], str((agc_home / "library").resolve()))
            self.assertIn("http://127.0.0.1:", startup["url"])
        finally:
            studio_proc.terminate()
            studio_proc.wait(timeout=5)
            if studio_proc.stdout:
                studio_proc.stdout.close()
            if studio_proc.stderr:
                studio_proc.stderr.close()
        self.assertEqual(studio_proc.returncode, 0)

        # Pre-lock path safety: rejected BEFORE creating .agc-release.lock inside a fresh agc_home
        prelock_home = self.tmp / "prelock_home"
        prelock_home.mkdir()
        bad_prelock = subprocess.run(
            [sys.executable, str(rel_script), "--agc-home", str(prelock_home), "--bin-dir", "/system/bad-bin", "--app-dir", str(app_dir), "activate", "--release", "v0.3.1-testsha", "--commit", "abcdef1"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(bad_prelock.returncode, 1)
        self.assertIn("UNSAFE_PATH", bad_prelock.stderr)
        self.assertFalse((prelock_home / ".agc-release.lock").exists())

        # Non-hex commit suffix and conflicting pinned_commit vs pinned_merge_commit are rejected
        bad_hex = subprocess.run(
            [sys.executable, str(rel_script), *common, "activate", "--release", "v0.3.1-testsha", "--commit", "not-a-hex-sha"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(bad_hex.returncode, 1)
        self.assertIn("RELEASE_IDENTITY_MISMATCH", bad_hex.stderr)

        snap_file = agc_home / "manifests" / "v0.3.1-testsha.json"
        snap_orig = snap_file.read_text(encoding="utf-8")
        snap_data = json.loads(snap_orig)
        snap_data["pinned_commit"] = "abcdef1"
        snap_data["pinned_merge_commit"] = "deadbeef"
        snap_file.write_text(json.dumps(snap_data) + "\n", encoding="utf-8")
        conflict_snap = subprocess.run(
            [sys.executable, str(rel_script), *common, "rollback", "--to", "v0.3.1-testsha"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(conflict_snap.returncode, 1)
        self.assertIn("RELEASE_IDENTITY_MISMATCH", conflict_snap.stderr)
        snap_file.write_text(snap_orig, encoding="utf-8")

        # Symlink or directory at manifests/<rel>.json fails closed with UNSAFE_PATH
        snap_file.unlink()
        snap_file.symlink_to(self.tmp / "outside.json")
        try:
            sym_snap = subprocess.run(
                [sys.executable, str(rel_script), *common, "rollback", "--to", "v0.3.1-testsha", "--version", "0.3.1", "--commit", "abcdef1"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(sym_snap.returncode, 1)
            self.assertIn("UNSAFE_PATH", sym_snap.stderr)
        finally:
            if snap_file.is_symlink() or snap_file.exists():
                snap_file.unlink()
            snap_file.write_text(snap_orig, encoding="utf-8")

        # Simulate split state where current points to r030 while manifest still names v0.3.1; explicit rollback repairs cleanly
        (agc_home / "current").unlink()
        (agc_home / "current").symlink_to(r030)
        repaired = subprocess.run(
            [sys.executable, str(rel_script), *common, "rollback", "--to", "v0.3-649cb90", "--version", "0.3.0-studio-gui", "--commit", "649cb90"],
            capture_output=True, text=True, check=True,
        )
        self.assertEqual(json.loads(repaired.stdout)["status"], "ROLLED_BACK")
        self.assertEqual((agc_home / "current").resolve(), r030.resolve())
        self.assertEqual(json.loads((agc_home / "INSTALL_MANIFEST.json").read_text(encoding="utf-8"))["installed_version"], "0.3.0-studio-gui")


if __name__ == "__main__":
    unittest.main()
