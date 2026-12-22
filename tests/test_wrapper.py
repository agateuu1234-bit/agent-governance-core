#!/usr/bin/env python3
"""Unit and subprocess tests for examples/integrations/agc-wrapper.py."""
from __future__ import annotations

import errno
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
WRAPPER_SRC = REPO_ROOT / "examples" / "integrations" / "agc-wrapper.py"

_SPEC = importlib.util.spec_from_file_location("agc_wrapper", WRAPPER_SRC)
assert _SPEC is not None and _SPEC.loader is not None
agc_wrapper = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(agc_wrapper)


class AgcWrapperTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="agc-wrapper-test-")).resolve()
        self.home = self.tmp / "agc-home"
        self.lib = self.home / "library"
        shutil.copytree(REPO_ROOT / "examples" / "library", self.lib)

        self.ext_root = self.tmp / "ext-gov"
        (self.ext_root / "custom-skill").mkdir(parents=True)
        (self.ext_root / "custom-skill" / "SKILL.md").write_text(
            "---\nname: custom-skill\ndescription: Custom external skill.\n---\n# Custom\n",
            encoding="utf-8",
        )
        cat = json.loads((self.lib / "catalog.json").read_text(encoding="utf-8"))
        cat["skill_roots"].append({"source_root": "ext", "subdir": "."})
        (self.lib / "catalog.json").write_text(json.dumps(cat, indent=2) + "\n", encoding="utf-8")

        self.release_dir = self.home / "releases" / "v-test"
        self.release_dir.mkdir(parents=True)
        shutil.copytree(REPO_ROOT / "agc_core", self.release_dir / "agc_core")
        (self.home / "current").symlink_to(self.release_dir)

        self.manifest = {
            "installed_version": "test-0.2.2",
            "read_only_source_roots": {"ext": str(self.ext_root)},
        }
        (self.home / "INSTALL_MANIFEST.json").write_text(json.dumps(self.manifest, indent=2), encoding="utf-8")

        # Install executable wrapper using the exact current Python interpreter with -P.
        self.bin_wrap = self.tmp / "agc"
        body = WRAPPER_SRC.read_text(encoding="utf-8").splitlines()[1:]
        self.bin_wrap.write_text(f"#!{sys.executable} -P\n" + "\n".join(body) + "\n", encoding="utf-8")
        self.bin_wrap.chmod(0o755)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run_bin(self, args: list[str], cwd: Path | None = None, agc_home: Path | None = None) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        env["AGC_HOME"] = str(agc_home or self.home)
        env.pop("PYTHONPATH", None)
        return subprocess.run(
            [str(self.bin_wrap), *args],
            cwd=str(cwd or self.tmp),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_bare_cli_matches_explicit_discover_resolve_save_load(self) -> None:
        bare_disc = self._run_bin(["discover", "--harness", "agy"])
        explicit_disc = self._run_bin([
            "--library",
            str(self.lib),
            "--source-root",
            f"ext={self.ext_root}",
            "discover",
            "--harness",
            "agy",
        ])
        self.assertEqual(bare_disc.returncode, 0, bare_disc.stderr)
        self.assertEqual(explicit_disc.returncode, 0, explicit_disc.stderr)
        self.assertEqual(json.loads(bare_disc.stdout), json.loads(explicit_disc.stdout))
        names = {s["name"] for s in json.loads(bare_disc.stdout)["skills"]}
        self.assertIn("custom-skill", names)

        snap = self.tmp / "task.json"
        bare_res = self._run_bin([
            "resolve",
            "--task-json",
            json.dumps({"task_id": "t-wrap", "work_class": "non-development", "domains": ["marketing"]}),
            "--save",
            str(snap),
        ])
        self.assertEqual(bare_res.returncode, 0, bare_res.stderr)
        self.assertEqual(json.loads(bare_res.stdout)["status"], "RESOLVED")

        bare_load = self._run_bin(["load", "--state", str(snap), "--task-id", "t-wrap"])
        self.assertEqual(bare_load.returncode, 0, bare_load.stderr)
        self.assertEqual(json.loads(bare_load.stdout)["status"], "LOADED")

    def test_explicit_library_not_polluted_and_supports_equals_form(self) -> None:
        iso_lib = self.tmp / "iso-lib"
        shutil.copytree(REPO_ROOT / "examples" / "library", iso_lib)

        p1 = self._run_bin(["--library", str(iso_lib), "discover"])
        p2 = self._run_bin([f"--library={iso_lib}", "discover"])
        self.assertEqual(p1.returncode, 0, p1.stderr)
        self.assertEqual(p2.returncode, 0, p2.stderr)
        names1 = {s["name"] for s in json.loads(p1.stdout)["skills"]}
        names2 = {s["name"] for s in json.loads(p2.stdout)["skills"]}
        self.assertEqual(names1, names2)
        self.assertNotIn("custom-skill", names1)

    def test_task_json_containing_library_string_still_uses_defaults(self) -> None:
        # Ensure `--library` inside --task-json payload is never mistaken for a top-level flag.
        eff = agc_wrapper.resolve_wrapper_argv(
            ["resolve", "--task-json", '{"task_id":"--library","work_class":"development","domains":["coding"]}'],
            self.home,
        )
        self.assertEqual(eff[0], "--library")
        self.assertEqual(eff[1], str(self.lib))
        self.assertIn(f"ext={self.ext_root}", eff)

    def test_source_root_override_does_not_duplicate_alias(self) -> None:
        alt_ext = self.tmp / "alt-ext"
        alt_ext.mkdir()
        eff = agc_wrapper.resolve_wrapper_argv(
            ["--source-root", f"ext={alt_ext}", "discover"],
            self.home,
        )
        roots = [eff[i + 1] for i, tok in enumerate(eff) if tok == "--source-root"]
        self.assertEqual(roots, [f"ext={alt_ext}"])

    def test_script_dir_decoy_isolated_by_python_minus_p(self) -> None:
        # Place wrapper inside a directory that also contains a bogus agc_core/ package;
        # without -P Python prepends script_dir to sys.path[0] and raises SHADOWED.
        decoy_dir = self.tmp / "decoy-proj"
        (decoy_dir / "agc_core").mkdir(parents=True)
        (decoy_dir / "agc_core" / "__init__.py").write_text("raise RuntimeError('SHADOWED')\n", encoding="utf-8")
        (decoy_dir / "agc_core" / "cli.py").write_text("raise RuntimeError('SHADOWED')\n", encoding="utf-8")
        decoy_bin = decoy_dir / "agc"
        shutil.copy2(self.bin_wrap, decoy_bin)

        res = subprocess.run(
            [str(decoy_bin), "discover"],
            cwd=str(decoy_dir),
            env={**{k: v for k, v in os.environ.items() if k != "PYTHONPATH"}, "AGC_HOME": str(self.home)},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["status"], "DISCOVERED")

    def test_help_and_fail_closed_error_and_exit_code_passthrough(self) -> None:
        # Missing manifest fails closed with exit 1 on bare invocation.
        broken_home = self.tmp / "broken-home"
        broken_home.mkdir()
        (broken_home / "current" / "agc_core").mkdir(parents=True)
        shutil.copytree(REPO_ROOT / "agc_core", broken_home / "current" / "agc_core", dirs_exist_ok=True)
        bad = self._run_bin(["discover"], agc_home=broken_home)
        self.assertEqual(bad.returncode, 1)
        self.assertEqual(json.loads(bad.stdout)["reason"], "MISSING_INSTALL_MANIFEST")

        # Corrupt JSON manifest, non-dict manifest, bad source_roots, missing library, and missing current release fail closed.
        (broken_home / "INSTALL_MANIFEST.json").write_text("{not json", encoding="utf-8")
        corrupt = self._run_bin(["discover"], agc_home=broken_home)
        self.assertEqual(corrupt.returncode, 1)
        self.assertEqual(json.loads(corrupt.stdout)["reason"], "INVALID_INSTALL_MANIFEST")

        (broken_home / "INSTALL_MANIFEST.json").write_text(json.dumps({"read_only_source_roots": {}}), encoding="utf-8")
        no_lib = self._run_bin(["discover"], agc_home=broken_home)
        self.assertEqual(no_lib.returncode, 1)
        self.assertEqual(json.loads(no_lib.stdout)["reason"], "MISSING_DEFAULT_LIBRARY")

        (broken_home / "library").mkdir()
        (broken_home / "INSTALL_MANIFEST.json").write_text(json.dumps({"read_only_source_roots": ["bad"]}), encoding="utf-8")
        bad_roots = self._run_bin(["discover"], agc_home=broken_home)
        self.assertEqual(bad_roots.returncode, 1)
        self.assertEqual(json.loads(bad_roots.stdout)["reason"], "INVALID_INSTALL_MANIFEST")

        no_cur_home = self.tmp / "no-cur-home"
        no_cur_home.mkdir()
        shutil.copytree(self.lib, no_cur_home / "library")
        (no_cur_home / "INSTALL_MANIFEST.json").write_text(json.dumps(self.manifest), encoding="utf-8")
        no_cur = self._run_bin(["discover"], agc_home=no_cur_home)
        self.assertEqual(no_cur.returncode, 1)
        self.assertEqual(json.loads(no_cur.stdout)["reason"], "MISSING_AGC_CURRENT_RELEASE")

        # Top-level --help still passes through cleanly.
        hlp = self._run_bin(["--help"], agc_home=broken_home)
        self.assertEqual(hlp.returncode, 0)
        self.assertIn("usage:", hlp.stdout.lower())

        # Invalid task JSON still exits 2; missing workflow/drifted state exits 1 / 3.
        inv = self._run_bin(["resolve", "--task-json", "{"])
        self.assertEqual(inv.returncode, 2)
        miss = self._run_bin(["load", "--state", str(self.tmp / "missing.json")])
        self.assertEqual(miss.returncode, 1)

        snap = self.tmp / "drift.json"
        self._run_bin([
            "resolve",
            "--task-json",
            json.dumps({"task_id": "d1", "work_class": "development", "domains": ["development"]}),
            "--save",
            str(snap),
        ])
        wf_md = self.lib / "workflows" / "development-workflow" / "SKILL.md"
        orig_md = wf_md.read_text(encoding="utf-8")
        try:
            wf_md.write_text(orig_md + "\n# drifted\n", encoding="utf-8")
            drifted = self._run_bin(["load", "--state", str(snap), "--task-id", "d1"])
            self.assertEqual(drifted.returncode, 3)
            self.assertEqual(json.loads(drifted.stdout)["status"], "DRIFTED")
        finally:
            wf_md.write_text(orig_md, encoding="utf-8")

        # Wrapper also passes through `adapter` subcommands cleanly with AGC_HOME defaults.
        proj_dir = self.tmp / "proj-wrap"
        proj_dir.mkdir()
        ad_res = self._run_bin(["adapter", "preview", "--agent", "codex", "--scope", "project", "--project-dir", str(proj_dir)])
        self.assertEqual(ad_res.returncode, 0, ad_res.stderr)
        self.assertEqual(json.loads(ad_res.stdout)["status"], "PREVIEW")

    def test_permission_denied_distinguished_from_missing_install_assets(self) -> None:
        manifest_path = os.path.abspath(str(self.home / "INSTALL_MANIFEST.json"))
        lib_dir = os.path.abspath(str(self.home / "library"))
        cur_core = os.path.abspath(str(self.home / "current" / "agc_core"))
        cur_dir = os.path.abspath(str(self.home / "current"))
        orig_stat = os.stat
        orig_read_text = Path.read_text
        orig_resolve = Path.resolve

        cases = (
            (PermissionError, errno.EPERM, "Operation not permitted", "PERMISSION_DENIED"),
            (PermissionError, errno.EACCES, "Permission denied", "PERMISSION_DENIED"),
            (OSError, errno.EIO, "Input/output error", "IO_ERROR"),
        )
        for exc_cls, err_no, msg, expected_reason in cases:
            for blocked_target in (manifest_path, lib_dir, cur_core):
                def _fake_stat(path, *args, _target=blocked_target, _cls=exc_cls, _errno=err_no, _msg=msg, **kwargs):
                    if os.path.abspath(os.fspath(path)) == _target:
                        raise _cls(_errno, _msg, os.fspath(path))
                    return orig_stat(path, *args, **kwargs)

                buf = io.StringIO()
                with mock.patch("os.stat", side_effect=_fake_stat), redirect_stdout(buf):
                    code = agc_wrapper.main(["discover"], agc_home=self.home)
                payload = json.loads(buf.getvalue())
                self.assertEqual(code, 1)
                self.assertEqual(payload["status"], "BLOCKED")
                self.assertEqual(payload["reason"], expected_reason)
                self.assertFalse(payload["is_authorization_or_pass"])
                self.assertIn(os.path.basename(blocked_target), payload["path"])
                if expected_reason == "PERMISSION_DENIED":
                    self.assertTrue(payload.get("hint"))

            # Permission/IO error during INSTALL_MANIFEST.json read_text also surfaces accurately.
            def _fake_read_text(path_obj: Path, *args, _target=manifest_path, _cls=exc_cls, _errno=err_no, _msg=msg, **kwargs):
                if os.path.abspath(os.fspath(path_obj)) == _target:
                    raise _cls(_errno, _msg, str(path_obj))
                return orig_read_text(path_obj, *args, **kwargs)

            buf_rt = io.StringIO()
            with mock.patch.object(Path, "read_text", autospec=True, side_effect=_fake_read_text), redirect_stdout(buf_rt):
                code_rt = agc_wrapper.main(["discover"], agc_home=self.home)
            payload_rt = json.loads(buf_rt.getvalue())
            self.assertEqual(code_rt, 1)
            self.assertEqual(payload_rt["reason"], expected_reason)
            self.assertIn("INSTALL_MANIFEST.json", payload_rt["path"])

        # Non-permission OSError during current_dir.resolve() maps to IO_ERROR with path (not MISSING_AGC_CURRENT_RELEASE).
        def _fake_resolve(path_obj: Path, *args, **kwargs):
            if os.path.abspath(os.fspath(path_obj)) == cur_dir:
                raise OSError(errno.EIO, "Input/output error", str(path_obj))
            return orig_resolve(path_obj, *args, **kwargs)

        buf_res = io.StringIO()
        with mock.patch.object(Path, "resolve", autospec=True, side_effect=_fake_resolve), redirect_stdout(buf_res):
            code_res = agc_wrapper.main(["discover"], agc_home=self.home)
        payload_res = json.loads(buf_res.getvalue())
        self.assertEqual(code_res, 1)
        self.assertEqual(payload_res["reason"], "IO_ERROR")
        self.assertEqual(os.path.basename(payload_res["path"]), "current")

    def test_trace_and_analyze_passthrough_without_manifest_or_library_injection(self) -> None:
        missing_home = self.tmp / "no-install-here"

        self.assertEqual(
            agc_wrapper.resolve_wrapper_argv(["trace", "--input", "x.jsonl"], missing_home),
            ["trace", "--input", "x.jsonl"],
        )
        self.assertEqual(
            agc_wrapper.resolve_wrapper_argv(["analyze", "--input", "x.jsonl", "--state", "s.json"], missing_home),
            ["analyze", "--input", "x.jsonl", "--state", "s.json"],
        )
        self.assertEqual(
            agc_wrapper.resolve_wrapper_argv(["--library", str(self.lib), "analyze", "--input", "x.jsonl"], missing_home),
            ["--library", str(self.lib), "analyze", "--input", "x.jsonl"],
        )

        # Subprocess end-to-end check on installed wrapper binary without INSTALL_MANIFEST.json.
        (self.home / "INSTALL_MANIFEST.json").unlink()
        log_path = self.tmp / "wrap_log.jsonl"
        log_path.write_text(
            json.dumps({"type": "USER_INPUT", "step_index": 1, "content": "hello"}) + "\n",
            encoding="utf-8",
        )
        res_tr = self._run_bin(["trace", "--input", str(log_path)])
        self.assertEqual(res_tr.returncode, 0, res_tr.stdout + res_tr.stderr)
        self.assertEqual(json.loads(res_tr.stdout)["schema"], "agc-trace/v1")

        res_an = self._run_bin(["analyze", "--input", str(log_path), "--output-format", "markdown"])
        self.assertEqual(res_an.returncode, 0, res_an.stdout + res_an.stderr)
        self.assertIn("## Task / Work Package Summary", res_an.stdout)

    def test_wrapper_compact_passthrough_and_bootstrap_permission_unchanged(self) -> None:
        snap = self.tmp / "wrap-compact.json"
        task_json = json.dumps({"task_id": "t-wrap-cmp", "work_class": "development", "domains": ["development"]})
        bare_res = self._run_bin(["resolve", "--compact", "--task-json", task_json, "--save", str(snap)])
        self.assertEqual(bare_res.returncode, 0, bare_res.stderr)
        self.assertEqual(bare_res.stdout.count("\n"), 1)
        res_payload = json.loads(bare_res.stdout)
        self.assertTrue(res_payload["compact"])
        self.assertEqual(res_payload["status"], "RESOLVED")
        # Full snapshot written via wrapper retains asset sha256 hashes.
        saved = json.loads(snap.read_text(encoding="utf-8"))
        self.assertTrue(all("sha256" in x for x in saved["workflows"] + saved["required_skills"]))

        bare_load = self._run_bin(["load", "--compact", "--state", str(snap), "--task-id", "t-wrap-cmp"])
        self.assertEqual(bare_load.returncode, 0, bare_load.stderr)
        self.assertEqual(bare_load.stdout.count("\n"), 1)
        load_payload = json.loads(bare_load.stdout)
        self.assertTrue(load_payload["compact"])
        self.assertEqual(load_payload["status"], "LOADED")
        self.assertNotIn("state", load_payload)

        # Core-originated BLOCKED under --compact emits single-line compact JSON with exit 1.
        core_blk = self._run_bin(["load", "--compact", "--state", str(self.tmp / "missing-snap.json")])
        self.assertEqual(core_blk.returncode, 1)
        self.assertEqual(core_blk.stdout.count("\n"), 1)
        self.assertEqual(json.loads(core_blk.stdout)["reason"], "MISSING_STATE_FILE")

        # Pre-CLI wrapper bootstrap PERMISSION_DENIED keeps indent=2 JSON untouched even if --compact is in argv.
        manifest_path = os.path.abspath(str(self.home / "INSTALL_MANIFEST.json"))
        orig_stat = os.stat

        def _deny_manifest(path, *args, **kwargs):
            if os.path.abspath(os.fspath(path)) == manifest_path:
                raise PermissionError(errno.EACCES, "Permission denied", os.fspath(path))
            return orig_stat(path, *args, **kwargs)

        buf = io.StringIO()
        with mock.patch("os.stat", side_effect=_deny_manifest), redirect_stdout(buf):
            code = agc_wrapper.main(["resolve", "--compact", "--task-json", task_json], agc_home=self.home)
        raw_perm = buf.getvalue()
        self.assertEqual(code, 1)
        self.assertGreater(raw_perm.count("\n"), 1)
        self.assertIn("\n  ", raw_perm)
        perm_payload = json.loads(raw_perm)
        self.assertEqual((perm_payload["status"], perm_payload["reason"]), ("BLOCKED", "PERMISSION_DENIED"))


if __name__ == "__main__":
    unittest.main()
