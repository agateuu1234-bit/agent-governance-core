#!/usr/bin/env python3
"""Comprehensive unit tests for WP-D2-01 Config Adapter, harness-change load, 7-state diagnostics, and Reviewer independence."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from agc_core.config_adapter import (  # noqa: E402
    HARNESS_TOKENS,
    SUPPORTED_ADAPTERS,
    deploy_adapter,
    detect_adapter,
    filter_independent_reviewers,
    locate_adapter,
    preview_adapter,
    render_adapter,
    restore_adapter,
    verify_adapter,
)
from agc_core.resolver import AgcBlockedError, load_state, resolve_task  # noqa: E402
from agc_studio.diagnostics import collect_agent_diagnostics  # noqa: E402


def _make_exe(path: Path, version: str = "1.0.0-test") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\necho '{path.name} {version}'\n", encoding="utf-8")
    path.chmod(0o755)
    return path


class ConfigAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="agc-d2-adapter-")).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.proj = self.tmp / "project"
        self.proj.mkdir()
        (self.proj / ".git").mkdir()

        self.cli_bin = _make_exe(self.home / ".local" / "bin" / "agc", "0.4.0-cand")
        self.skill_file = self.home / ".local" / "share" / "agc" / "current" / "skills" / "agc-integration" / "SKILL.md"
        self.skill_file.parent.mkdir(parents=True, exist_ok=True)
        self.skill_file.write_text("---\nname: agc-integration\ndescription: Shared.\n---\n# AGC\n", encoding="utf-8")

        self.agy_bin = _make_exe(self.tmp / "bin" / "agy", "1.5.29")
        self.codex_bin = _make_exe(self.tmp / "bin" / "codex", "0.171.0")
        self.omp_bin = _make_exe(self.tmp / "bin" / "omp", "19.1.1")
        self.claude_bin = _make_exe(self.tmp / "bin" / "claude", "2.1.332")
        self.bins = {
            "agy": str(self.agy_bin),
            "codex": str(self.codex_bin),
            "omp": str(self.omp_bin),
            "claude": str(self.claude_bin),
            "agc": str(self.cli_bin),
        }

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _which(self, cmd: str) -> str | None:
        return self.bins.get(cmd)

    def _version(self, path: str) -> str | None:
        name = Path(path).name
        return {"agy": "1.5.29", "codex": "codex-cli 0.171.0", "omp": "omp 19.1.1", "claude": "claude 2.1.332"}.get(name)

    def test_detect_and_codex_home_toml(self) -> None:
        self.assertEqual(SUPPORTED_ADAPTERS, frozenset({"antigravity", "codex", "omp", "claude"}))
        self.assertEqual(HARNESS_TOKENS, {"antigravity": "agy", "codex": "codex", "omp": "omp", "claude": "claude"})

        custom_codex_home = self.tmp / "custom-codex"
        custom_codex_home.mkdir()
        cfg = custom_codex_home / "config.toml"
        cfg_before = 'model = "gpt-6-astra"\nproject_doc_max_bytes = 16384\nproject_doc_fallback_filenames = ["TEAM_GUIDE.md"]\n'
        cfg.write_text(cfg_before, encoding="utf-8")

        det_codex = detect_adapter(
            "codex",
            home_dir=self.home,
            env={"CODEX_HOME": str(custom_codex_home)},
            which_fn=self._which,
            version_fn=self._version,
        )
        self.assertTrue(det_codex["installed"])
        self.assertEqual(det_codex["version"], "codex-cli 0.171.0")
        self.assertEqual(det_codex["native_config"]["codex_home"], str(custom_codex_home))
        self.assertEqual(det_codex["native_config"]["codex_home_source"], "CODEX_HOME")
        self.assertEqual(det_codex["native_config"]["project_doc_max_bytes"], 16384)
        self.assertEqual(det_codex["native_config"]["project_doc_fallback_filenames"], ["TEAM_GUIDE.md"])
        self.assertEqual(cfg.read_text(encoding="utf-8"), cfg_before)

        # Non-executable file on PATH is rejected cleanly.
        non_exec = self.tmp / "bin" / "codex-noexec"
        non_exec.write_text("echo nope\n", encoding="utf-8")
        non_exec.chmod(0o644)
        bad_det = detect_adapter(
            "codex",
            home_dir=self.home,
            env={},
            which_fn=lambda c: str(non_exec) if c == "codex" else None,
            version_fn=self._version,
        )
        self.assertFalse(bad_det["installed"])
        self.assertTrue(bad_det["binary_present_not_executable"])

    def test_preview_deploy_restore_preserve_unmanaged_bom_crlf(self) -> None:
        target = self.proj / "AGENTS.md"
        original_content = "\ufeff# Team Rules\r\n\r\nKeep formatting exact.\r\n\r\n# Footer\r\nStay concise.\r\n"
        target.write_bytes(original_content.encode("utf-8"))

        # Deploy fails closed without --confirm.
        with self.assertRaises(AgcBlockedError) as ctx_no_conf:
            deploy_adapter("codex", scope="project", project_dir=self.proj, home_dir=self.home, confirm=False)
        self.assertEqual(ctx_no_conf.exception.reason, "CONFIRMATION_REQUIRED")

        prev = preview_adapter(
            "codex",
            scope="project",
            project_dir=self.proj,
            home_dir=self.home,
            cli_path=self.cli_bin,
            skill_path=self.skill_file,
            profile_id="prof-d2",
        )
        self.assertTrue(prev["is_first_takeover"])
        self.assertTrue(prev["changed"])
        self.assertIn("<!-- AGC:BEGIN adapter=codex scope=project rev=v1 -->", prev["unified_diff"])
        self.assertIn("Keep formatting exact.", target.read_text(encoding="utf-8-sig"))

        dep = deploy_adapter(
            "codex",
            scope="project",
            project_dir=self.proj,
            home_dir=self.home,
            cli_path=self.cli_bin,
            skill_path=self.skill_file,
            profile_id="prof-d2",
            confirm=True,
        )
        self.assertEqual(dep["status"], "DEPLOYED")
        deployed_raw = target.read_bytes()
        self.assertTrue(deployed_raw.startswith(b"\xef\xbb\xbf"))
        deployed_txt = deployed_raw.decode("utf-8-sig")
        self.assertIn("\r\n", deployed_txt)
        self.assertIn("# Team Rules", deployed_txt)
        self.assertIn("Stay concise.", deployed_txt)
        self.assertIn("load --state <snapshot> --harness codex", deployed_txt)

        # Second preview is non-first-takeover and idempotent.
        prev2 = preview_adapter(
            "codex",
            scope="project",
            project_dir=self.proj,
            home_dir=self.home,
            cli_path=self.cli_bin,
            skill_path=self.skill_file,
            profile_id="prof-d2",
        )
        self.assertFalse(prev2["is_first_takeover"])
        self.assertFalse(prev2["changed"])

        # Post-deploy user edit blocks restore unless force=True.
        bdir = Path(dep["backup_path"]).parent
        bid = dep["backup_id"]
        target.write_bytes(deployed_raw + b"\r\n# Manual post-deploy note\r\n")
        with self.assertRaises(AgcBlockedError) as ctx_mod:
            restore_adapter(bid, backup_dir=bdir, force=False)
        self.assertEqual(ctx_mod.exception.reason, "POST_DEPLOY_MODIFIED")

        # Unsafe backup_id fails path traversal check.
        with self.assertRaises(AgcBlockedError) as ctx_trav:
            restore_adapter("../evil", backup_dir=bdir)
        self.assertEqual(ctx_trav.exception.reason, "PATH_TRAVERSAL_BLOCKED")

        # Forced restore brings back exact BOM + CRLF bytes.
        res = restore_adapter(bid, backup_dir=bdir, force=True)
        self.assertEqual(res["status"], "RESTORED")
        self.assertEqual(res["action"], "restored_original")
        self.assertEqual(target.read_bytes(), original_content.encode("utf-8"))

    def test_deploy_and_restore_new_antigravity_entry_plus_symlink_and_cap_guards(self) -> None:
        rend = render_adapter(
            "antigravity",
            scope="project",
            home_dir=self.home,
            directives=["codex_agents_override_md", "ok_ignored"],
        )
        self.assertEqual(rend["harness_token"], "agy")
        self.assertEqual(rend["unsupported_directives"], ["codex_agents_override_md"])
        self.assertIn(str(self.cli_bin), rend["block"])
        self.assertIn(str(self.skill_file), rend["block"])

        dep = deploy_adapter(
            "antigravity",
            scope="project",
            project_dir=self.proj,
            home_dir=self.home,
            cli_path=self.cli_bin,
            skill_path=self.skill_file,
            confirm=True,
        )
        entry = self.proj / ".agents" / "rules" / "agc-entry.md"
        self.assertTrue(entry.is_file())
        self.assertIn("--harness agy", entry.read_text(encoding="utf-8"))

        # Clean restore removes newly created file without touching unrelated dir siblings.
        sibling = entry.parent / "user-rule.md"
        sibling.write_text("# User rule\n", encoding="utf-8")
        res = restore_adapter(dep["backup_id"], backup_dir=Path(dep["backup_path"]).parent)
        self.assertEqual(res["action"], "removed_created_entry")
        self.assertFalse(entry.exists())
        self.assertTrue(sibling.exists())

        # Symlink target must be blocked.
        real_outside = self.tmp / "outside.md"
        real_outside.write_text("# Outside\n", encoding="utf-8")
        entry.symlink_to(real_outside)
        with self.assertRaises(AgcBlockedError) as ctx_sym:
            preview_adapter("antigravity", scope="project", project_dir=self.proj, home_dir=self.home)
        self.assertEqual(ctx_sym.exception.reason, "UNSAFE_TARGET_PATH")
        entry.unlink()

        # Exceeding 24 KiB cap fails closed on deploy.
        entry.write_text("# Large user prose\n" + ("x" * 25000) + "\n", encoding="utf-8")
        with self.assertRaises(AgcBlockedError) as ctx_cap:
            deploy_adapter("antigravity", scope="project", project_dir=self.proj, home_dir=self.home, confirm=True)
        self.assertEqual(ctx_cap.exception.reason, "SIZE_LIMIT_EXCEEDED")

    def test_malformed_managed_blocks_fail_closed(self) -> None:
        target = self.proj / "AGENTS.md"
        for bad_txt in (
            "<!-- AGC:BEGIN adapter=codex scope=project rev=v1 -->\nUnclosed\n",
            "<!-- AGC:END -->\nOrphan end\n",
            "<!-- AGC:END -->\n<!-- AGC:BEGIN adapter=codex -->\nReversed\n",
            "<!-- AGC:BEGIN adapter=unknown scope=project rev=v1 -->\nWrong\n<!-- AGC:END -->\n",
            (
                "<!-- AGC:BEGIN adapter=codex -->\nA\n<!-- AGC:END -->\n"
                "<!-- AGC:BEGIN adapter=codex -->\nB\n<!-- AGC:END -->\n"
            ),
        ):
            target.write_text(bad_txt, encoding="utf-8")
            with self.assertRaises(AgcBlockedError) as ctx:
                preview_adapter("codex", scope="project", project_dir=self.proj, home_dir=self.home)
            self.assertEqual(ctx.exception.reason, "MALFORMED_MANAGED_BLOCK")

        # Foreign well-formed adapter block reports distinct FOREIGN_ADAPTER_BLOCK.
        target.write_text(
            "<!-- AGC:BEGIN adapter=antigravity scope=project rev=v1 -->\nForeign\n<!-- AGC:END -->\n",
            encoding="utf-8",
        )
        with self.assertRaises(AgcBlockedError) as ctx_for:
            preview_adapter("codex", scope="project", project_dir=self.proj, home_dir=self.home)
        self.assertEqual(ctx_for.exception.reason, "FOREIGN_ADAPTER_BLOCK")

        # Non-UTF-8 bytes in target entry fail closed with structured MALFORMED_MANAGED_BLOCK.
        target.write_bytes(b"# \xff\xfe legacy\n")
        with self.assertRaises(AgcBlockedError) as ctx_utf8:
            preview_adapter("codex", scope="project", project_dir=self.proj, home_dir=self.home)
        self.assertEqual(ctx_utf8.exception.reason, "MALFORMED_MANAGED_BLOCK")

    def test_codex_override_shadowing_blocks_deploy_without_mutation(self) -> None:
        override = self.proj / "AGENTS.override.md"
        override.write_text("# Override wins\n", encoding="utf-8")
        prev = preview_adapter("codex", scope="project", project_dir=self.proj, home_dir=self.home)
        self.assertTrue(any(c["code"] == "NATIVE_OVERRIDE_SHADOWS_ENTRY" for c in prev["conflicts"]))

        with self.assertRaises(AgcBlockedError) as ctx:
            deploy_adapter("codex", scope="project", project_dir=self.proj, home_dir=self.home, confirm=True)
        self.assertEqual(ctx.exception.reason, "NATIVE_OVERRIDE_SHADOWS_ENTRY")
        self.assertEqual(override.read_text(encoding="utf-8"), "# Override wins\n")
        self.assertFalse((self.proj / "AGENTS.md").exists())

    def test_verify_seven_states_and_record_attestation(self) -> None:
        # 1. not_installed (no binary, no entry)
        v_not = verify_adapter(
            "codex",
            scope="project",
            project_dir=self.proj,
            home_dir=self.home,
            which_fn=lambda _c: None,
        )
        self.assertEqual(v_not["status"], "not_installed")
        self.assertFalse(v_not["installed"])
        self.assertFalse(v_not["entry_present"])
        self.assertNotIn("configured", v_not)
        self.assertNotIn("detected", v_not)

        # 2. detected (binary present, no AGC entry; even if plain AGENTS.md exists)
        (self.proj / "AGENTS.md").write_text("# Plain project notes\n", encoding="utf-8")
        v_det = verify_adapter(
            "codex",
            scope="project",
            project_dir=self.proj,
            home_dir=self.home,
            cli_path=self.cli_bin,
            skill_path=self.skill_file,
            which_fn=self._which,
            version_fn=self._version,
        )
        self.assertEqual(v_det["status"], "detected")
        self.assertTrue(v_det["installed"])
        self.assertTrue(v_det["entry_present"])
        self.assertFalse(v_det["agc_wired"])

        # record fails when unwired.
        with self.assertRaises(AgcBlockedError) as ctx_unmet:
            verify_adapter(
                "codex",
                scope="project",
                project_dir=self.proj,
                home_dir=self.home,
                cli_path=self.cli_bin,
                skill_path=self.skill_file,
                which_fn=self._which,
                version_fn=self._version,
                record=True,
                confirm=True,
            )
        self.assertEqual(ctx_unmet.exception.reason, "VERIFICATION_PREREQUISITES_UNMET")

        # 3. configured (deploy managed block; no verification record yet)
        deploy_adapter(
            "codex",
            scope="project",
            project_dir=self.proj,
            home_dir=self.home,
            cli_path=self.cli_bin,
            skill_path=self.skill_file,
            confirm=True,
        )
        v_conf = verify_adapter(
            "codex",
            scope="project",
            project_dir=self.proj,
            home_dir=self.home,
            cli_path=self.cli_bin,
            skill_path=self.skill_file,
            which_fn=self._which,
            version_fn=self._version,
        )
        self.assertEqual(v_conf["status"], "configured")

        # record fails without confirm.
        with self.assertRaises(AgcBlockedError) as ctx_rec_conf:
            verify_adapter(
                "codex",
                scope="project",
                project_dir=self.proj,
                home_dir=self.home,
                cli_path=self.cli_bin,
                skill_path=self.skill_file,
                which_fn=self._which,
                version_fn=self._version,
                record=True,
                confirm=False,
            )
        self.assertEqual(ctx_rec_conf.exception.reason, "CONFIRMATION_REQUIRED")

        # 4. Default record (static_wiring) produces wiring_verified, never currently_verified.
        manifest_path = self.home / ".local" / "share" / "agc" / "INSTALL_MANIFEST.json"
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        orig_manifest = json.dumps({"schema": "agc-install-manifest/v1", "verified_agents": []})
        manifest_path.write_text(orig_manifest, encoding="utf-8")

        # Non-executable CLI fails check cleanly.
        bad_cli = self.tmp / "bin" / "agc-noexec"
        bad_cli.write_text("#!/bin/sh\necho no\n", encoding="utf-8")
        bad_cli.chmod(0o644)
        v_badcli = verify_adapter(
            "codex",
            scope="project",
            project_dir=self.proj,
            home_dir=self.home,
            cli_path=bad_cli,
            skill_path=self.skill_file,
            which_fn=self._which,
            version_fn=self._version,
        )
        self.assertEqual(v_badcli["status"], "drifted")
        self.assertFalse(v_badcli["cli_executable"])
        self.assertIn("CLI_NOT_EXECUTABLE", v_badcli["drift_reasons"])
        with self.assertRaises(AgcBlockedError) as ctx_badcli:
            verify_adapter(
                "codex",
                scope="project",
                project_dir=self.proj,
                home_dir=self.home,
                cli_path=bad_cli,
                skill_path=self.skill_file,
                which_fn=self._which,
                version_fn=self._version,
                record=True,
                confirm=True,
            )
        self.assertEqual(ctx_badcli.exception.reason, "VERIFICATION_PREREQUISITES_UNMET")

        v_wire = verify_adapter(
            "codex",
            scope="project",
            project_dir=self.proj,
            home_dir=self.home,
            manifest_path=manifest_path,
            cli_path=self.cli_bin,
            skill_path=self.skill_file,
            which_fn=self._which,
            version_fn=self._version,
            record=True,
            confirm=True,
        )
        self.assertEqual(v_wire["status"], "wiring_verified")
        self.assertEqual(v_wire["verification_level"], "static_wiring")
        self.assertFalse(v_wire["live_execution_verified"])
        self.assertIsNone(v_wire["evidence_ref"])
        self.assertTrue((self.proj / ".agc" / "agent-verifications.json").is_file())
        self.assertEqual(manifest_path.read_text(encoding="utf-8"), orig_manifest)

        # live_execution requires explicit non-empty evidence_ref.
        with self.assertRaises(AgcBlockedError) as ctx_ev_req:
            verify_adapter(
                "codex",
                scope="project",
                project_dir=self.proj,
                home_dir=self.home,
                cli_path=self.cli_bin,
                skill_path=self.skill_file,
                which_fn=self._which,
                version_fn=self._version,
                record=True,
                confirm=True,
                verification_level="live_execution",
            )
        self.assertEqual(ctx_ev_req.exception.reason, "EVIDENCE_REF_REQUIRED")

        # live_execution + evidence_ref produces currently_verified (still non-authoritative).
        rel_v1 = self.home / ".local" / "share" / "agc" / "releases" / "v0.5-test1"
        rel_v2 = self.home / ".local" / "share" / "agc" / "releases" / "v0.5-test2"
        rel_v1.mkdir(parents=True)
        rel_v2.mkdir(parents=True)
        cur_link = self.home / ".local" / "share" / "agc" / "current"
        if cur_link.is_symlink() or cur_link.exists():
            pass
        # Use isolated agc_home copy where `current` points to rel_v1.
        lib_bind = self.tmp / "agc-bind-home" / "library"
        lib_bind.mkdir(parents=True)
        (lib_bind.parent / "current").symlink_to(rel_v1)

        v_cur = verify_adapter(
            "codex",
            scope="project",
            project_dir=self.proj,
            home_dir=self.home,
            lib_dir=lib_bind,
            manifest_path=manifest_path,
            cli_path=self.cli_bin,
            skill_path=self.skill_file,
            which_fn=self._which,
            version_fn=self._version,
            record=True,
            confirm=True,
            verification_level="live_execution",
            evidence_ref="docs/VERIFICATION_TRACK_D2.md",
        )
        self.assertEqual(v_cur["status"], "currently_verified")
        self.assertEqual(v_cur["verification_level"], "live_execution")
        self.assertTrue(v_cur["live_execution_verified"])
        self.assertFalse(v_cur["is_authorization_or_pass"])
        self.assertEqual(v_cur["evidence_ref"], "docs/VERIFICATION_TRACK_D2.md")

        # 5. historically_verified when binary version, binary path, CLI hash, or release target changes.
        v_hist = verify_adapter(
            "codex",
            scope="project",
            project_dir=self.proj,
            home_dir=self.home,
            lib_dir=lib_bind,
            cli_path=self.cli_bin,
            skill_path=self.skill_file,
            which_fn=self._which,
            version_fn=lambda _p: "codex-cli 0.172.0",
        )
        self.assertEqual(v_hist["status"], "historically_verified")
        self.assertIn("BINARY_VERSION_CHANGED", v_hist["drift_reasons"])
        self.assertFalse(v_hist["live_execution_verified"])

        alt_codex = _make_exe(self.tmp / "altbin" / "codex", "0.171.0")
        v_hist_bin = verify_adapter(
            "codex",
            scope="project",
            project_dir=self.proj,
            home_dir=self.home,
            lib_dir=lib_bind,
            cli_path=self.cli_bin,
            skill_path=self.skill_file,
            which_fn=lambda c: str(alt_codex) if c == "codex" else self._which(c),
            version_fn=self._version,
        )
        self.assertEqual(v_hist_bin["status"], "historically_verified")
        self.assertIn("BINARY_PATH_CHANGED", v_hist_bin["drift_reasons"])

        (lib_bind.parent / "current").unlink()
        (lib_bind.parent / "current").symlink_to(rel_v2)
        v_hist_rel = verify_adapter(
            "codex",
            scope="project",
            project_dir=self.proj,
            home_dir=self.home,
            lib_dir=lib_bind,
            cli_path=self.cli_bin,
            skill_path=self.skill_file,
            which_fn=self._which,
            version_fn=self._version,
        )
        self.assertEqual(v_hist_rel["status"], "historically_verified")
        self.assertIn("RELEASE_TARGET_CHANGED", v_hist_rel["drift_reasons"])
        (lib_bind.parent / "current").unlink()
        (lib_bind.parent / "current").symlink_to(rel_v1)

        orig_cli_bytes = self.cli_bin.read_bytes()
        self.cli_bin.write_bytes(orig_cli_bytes + b"\n# changed cli\n")
        v_hist_cli = verify_adapter(
            "codex",
            scope="project",
            project_dir=self.proj,
            home_dir=self.home,
            lib_dir=lib_bind,
            cli_path=self.cli_bin,
            skill_path=self.skill_file,
            which_fn=self._which,
            version_fn=self._version,
        )
        self.assertEqual(v_hist_cli["status"], "historically_verified")
        self.assertIn("CLI_SHA256_CHANGED", v_hist_cli["drift_reasons"])
        self.cli_bin.write_bytes(orig_cli_bytes)

        # 6. drifted when target file SHA changes post-record (or AGENTS.override.md appears)
        (self.proj / "AGENTS.md").write_text(
            (self.proj / "AGENTS.md").read_text(encoding="utf-8") + "\n# Edited\n",
            encoding="utf-8",
        )
        v_drift = verify_adapter(
            "codex",
            scope="project",
            project_dir=self.proj,
            home_dir=self.home,
            lib_dir=lib_bind,
            cli_path=self.cli_bin,
            skill_path=self.skill_file,
            which_fn=self._which,
            version_fn=self._version,
        )
        self.assertEqual(v_drift["status"], "drifted")
        self.assertIn("ENTRY_SHA256_MISMATCH", v_drift["drift_reasons"])

        # 7. incompatible_or_unknown on malformed managed block or direct FOREIGN_ADAPTER_BLOCK
        (self.proj / "AGENTS.md").write_text(
            "<!-- AGC:BEGIN adapter=antigravity scope=project rev=v1 -->\nForeign\n<!-- AGC:END -->\n",
            encoding="utf-8",
        )
        v_for = verify_adapter(
            "codex",
            scope="project",
            project_dir=self.proj,
            home_dir=self.home,
            cli_path=self.cli_bin,
            skill_path=self.skill_file,
            which_fn=self._which,
            version_fn=self._version,
        )
        self.assertEqual(v_for["status"], "incompatible_or_unknown")
        self.assertIn("FOREIGN_ADAPTER_BLOCK", v_for["drift_reasons"])

        (self.proj / "AGENTS.md").write_text("<!-- AGC:BEGIN adapter=codex -->\nBroken\n", encoding="utf-8")
        v_unk = verify_adapter(
            "codex",
            scope="project",
            project_dir=self.proj,
            home_dir=self.home,
            cli_path=self.cli_bin,
            skill_path=self.skill_file,
            which_fn=self._which,
            version_fn=self._version,
        )
        self.assertEqual(v_unk["status"], "incompatible_or_unknown")
        self.assertIn("MALFORMED_MANAGED_BLOCK", v_unk["drift_reasons"])

        # Valid symlinked GEMINI.md verifies read-only as configured (not drifted) while mutating deploy stays blocked.
        real_gemini = self.tmp / "personal_repo" / "GEMINI.md"
        real_gemini.parent.mkdir(parents=True)
        real_gemini.write_text("# Personal\nRead " + str(self.skill_file) + "\n", encoding="utf-8")
        sym_gemini = self.home / ".gemini" / "config" / "GEMINI.md"
        sym_gemini.parent.mkdir(parents=True, exist_ok=True)
        sym_gemini.symlink_to(real_gemini)
        v_sym = verify_adapter(
            "antigravity",
            scope="global",
            home_dir=self.home,
            cli_path=self.cli_bin,
            skill_path=self.skill_file,
            which_fn=self._which,
            version_fn=self._version,
        )
        self.assertEqual(v_sym["status"], "configured")
        self.assertTrue(v_sym["agc_wired"])
        sym_conflicts = [c for c in v_sym["conflicts"] if c.get("code") == "SYMLINK_TARGET"]
        self.assertTrue(sym_conflicts and sym_conflicts[0]["severity"] == "info" and sym_conflicts[0]["deploy_blocked"])
        with self.assertRaises(AgcBlockedError) as ctx_sym_dep:
            deploy_adapter("antigravity", scope="global", home_dir=self.home, confirm=True)
        self.assertEqual(ctx_sym_dep.exception.reason, "UNSAFE_TARGET_PATH")

    def test_render_adapter_profile_neutral_and_executable_commands(self) -> None:
        # Without profile/lib context, rendering must stay profile-neutral (no hardcoded work_class/domains).
        rend_neutral = render_adapter(
            "codex",
            scope="project",
            home_dir=self.home,
            cli_path=self.cli_bin,
            skill_path=self.skill_file,
        )
        self.assertEqual(rend_neutral["render_mode"], "profile_neutral")
        self.assertNotIn("work_class", rend_neutral["block"])
        self.assertNotIn("domains", rend_neutral["block"])
        self.assertIn("<task-json-per-active-profile>", rend_neutral["block"])

        # Real execution helper using paths WITH spaces for both CLI wrapper and profile JSON.
        env = dict(os.environ)
        env["PYTHONPATH"] = str(REPO_ROOT)

        def _make_space_wrapper(lib_dir: Path) -> Path:
            cli_wrap = self.tmp / "space bin" / "agc cli.sh"
            cli_wrap.parent.mkdir(parents=True, exist_ok=True)
            cli_wrap.write_text(
                f"#!/bin/sh\nexec {shlex.quote(sys.executable)} -P -m agc_core --library {shlex.quote(str(lib_dir))} \"$@\"\n",
                encoding="utf-8",
            )
            cli_wrap.chmod(0o755)
            return cli_wrap

        def _exec_cmd(cmd: str) -> dict:
            proc = subprocess.run(
                shlex.split(cmd),
                cwd=str(REPO_ROOT),
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, f"cmd failed: {cmd}\nstdout={proc.stdout}\nstderr={proc.stderr}")
            return json.loads(proc.stdout)

        # 1. legacy_v1 library
        v1_lib = self.tmp / "v1 space lib"
        shutil.copytree(REPO_ROOT / "examples" / "library", v1_lib)
        v1_cli = _make_space_wrapper(v1_lib)
        r_v1 = render_adapter("codex", scope="project", home_dir=self.home, lib_dir=v1_lib, cli_path=v1_cli, skill_path=self.skill_file)
        self.assertEqual(r_v1["render_mode"], "legacy_v1")
        self.assertEqual(_exec_cmd(r_v1["commands"]["discover"])["status"], "DISCOVERED")
        self.assertEqual(_exec_cmd(r_v1["commands"]["resolve"])["status"], "RESOLVED")
        snap_v1 = self.tmp / "snap space v1.json"
        _exec_cmd(r_v1["commands"]["resolve"] + f" --save {shlex.quote(str(snap_v1))}")
        load_v1 = r_v1["commands"]["load"].replace("<snapshot>", shlex.quote(str(snap_v1)))
        self.assertEqual(_exec_cmd(load_v1)["status"], "LOADED")

        # 2. v2 custom classification + domain route + profile path with spaces
        v2_lib = self.tmp / "v2 space lib"
        shutil.copytree(REPO_ROOT / "examples" / "library", v2_lib)
        v2_cat = json.loads((v2_lib / "catalog.json").read_text(encoding="utf-8"))
        v2_cat["schema"] = "agc-catalog/v2"
        (v2_lib / "catalog.json").write_text(json.dumps(v2_cat, indent=2), encoding="utf-8")
        v2_prof = self.tmp / "space profiles" / "ops profile.json"
        v2_prof.parent.mkdir(parents=True, exist_ok=True)
        v2_prof.write_text(
            json.dumps({
                "schema": "agc-profile/v1",
                "profile_id": "custom-ops",
                "mode": "workflow",
                "classification": {"field": "track", "allowed_values": ["research", "ops"]},
                "routes": [
                    {"id": "res-route", "when": {"class_in": ["research"], "domain_in": ["development"]}, "workflows": ["development-workflow"]},
                    {"id": "def-route", "when": {"default": True}, "workflows": ["default-workflow"]},
                ],
            }),
            encoding="utf-8",
        )
        v2_cli = _make_space_wrapper(v2_lib)
        r_v2 = render_adapter(
            "antigravity",
            scope="project",
            home_dir=self.home,
            lib_dir=v2_lib,
            cli_path=v2_cli,
            skill_path=self.skill_file,
            profile_path=v2_prof,
        )
        self.assertEqual(r_v2["render_mode"], "profile_v2")
        self.assertNotIn("work_class", r_v2["commands"]["resolve"])
        # Ensure global --profile appears BEFORE subcommands.
        for key in ("discover", "resolve", "load"):
            tokens = shlex.split(r_v2["commands"][key])
            self.assertLess(tokens.index("--profile"), tokens.index(key), msg=f"--profile after {key}: {tokens}")
        self.assertEqual(_exec_cmd(r_v2["commands"]["discover"])["status"], "DISCOVERED")
        res_v2 = _exec_cmd(r_v2["commands"]["resolve"])
        self.assertEqual(res_v2["status"], "RESOLVED")
        self.assertEqual(res_v2["profile_id"], "custom-ops")
        snap_v2 = self.tmp / "snap space v2.json"
        _exec_cmd(r_v2["commands"]["resolve"] + f" --save {shlex.quote(str(snap_v2))}")
        load_v2 = r_v2["commands"]["load"].replace("<snapshot>", shlex.quote(str(snap_v2)))
        self.assertEqual(_exec_cmd(load_v2)["status"], "LOADED")

        # 3. skills_only profile (path with spaces, no workflow/classification)
        so_prof = self.tmp / "space profiles" / "skills only.json"
        so_prof.write_text(json.dumps({"schema": "agc-profile/v1", "profile_id": "md-skills", "mode": "skills_only"}), encoding="utf-8")
        r_so = render_adapter(
            "codex",
            scope="project",
            home_dir=self.home,
            lib_dir=v2_lib,
            cli_path=v2_cli,
            skill_path=self.skill_file,
            profile_path=so_prof,
        )
        self.assertEqual(r_so["render_mode"], "skills_only")
        self.assertEqual(_exec_cmd(r_so["commands"]["discover"])["status"], "DISCOVERED")
        res_so = _exec_cmd(r_so["commands"]["resolve"])
        self.assertEqual(res_so["status"], "RESOLVED")
        self.assertEqual(res_so["governance_mode"], "skills_only")
        snap_so = self.tmp / "snap space so.json"
        _exec_cmd(r_so["commands"]["resolve"] + f" --save {shlex.quote(str(snap_so))}")
        load_so = r_so["commands"]["load"].replace("<snapshot>", shlex.quote(str(snap_so)))
        self.assertEqual(_exec_cmd(load_so)["status"], "LOADED")

    def test_load_state_rechecks_harness_compat_on_handoff(self) -> None:
        lib = self.tmp / "lib"
        shutil.copytree(REPO_ROOT / "examples" / "library", lib)

        # Add both a shared codex/agy skill and an agy-only skill.
        shared_dir = lib / "skills" / "shared-dev"
        shared_dir.mkdir(parents=True)
        (shared_dir / "SKILL.md").write_text(
            "---\nname: shared-dev\ndescription: Cross-harness skill.\ndomains: [software]\ncompatible_harnesses: [agy, codex]\n---\n# Shared\n",
            encoding="utf-8",
        )
        agy_only_dir = lib / "skills" / "agy-only-tool"
        agy_only_dir.mkdir(parents=True)
        (agy_only_dir / "SKILL.md").write_text(
            "---\nname: agy-only-tool\ndescription: Agy only.\ndomains: [software]\ncompatible_harnesses: [agy]\n---\n# AgyOnly\n",
            encoding="utf-8",
        )

        roots = {"library": lib}
        snap_ok = self.tmp / "snap_ok.json"
        code, res_ok = resolve_task(
            lib,
            roots,
            json.dumps({
                "task_id": "handoff-ok",
                "workspace": "/tmp/ws",
                "work_class": "development",
                "domains": ["software"],
                "harness": "agy",
                "selected_skills": ["shared-dev"],
            }),
            save_path=snap_ok,
        )
        self.assertEqual(code, 0)
        self.assertEqual(res_ok["status"], "RESOLVED")

        # Handoff to codex passes and reports harness_changed + reverification metadata.
        lcode, lpay = load_state(lib, roots, snap_ok, expected_harness="codex")
        self.assertEqual(lcode, 0)
        self.assertEqual(lpay["status"], "LOADED")
        self.assertEqual(lpay["saved_harness"], "agy")
        self.assertEqual(lpay["current_harness"], "codex")
        self.assertTrue(lpay["harness_changed"])
        self.assertTrue(lpay["harness_compatibility_reverified"])

        # Same-harness load reports harness_changed=False even when aliased (antigravity -> agy).
        lcode2, lpay2 = load_state(lib, roots, snap_ok, expected_harness="antigravity")
        self.assertEqual(lcode2, 0)
        self.assertFalse(lpay2["harness_changed"])

        # Stale uncataloged skill in snapshot required_skills must not cause KeyError.
        raw_snap = json.loads(snap_ok.read_text(encoding="utf-8"))
        ghost = dict(raw_snap["selected_skills"][0])
        ghost["name"] = "removed-old-req"
        raw_snap["required_skills"].append(ghost)
        snap_ghost = self.tmp / "snap_ghost.json"
        snap_ghost.write_text(json.dumps(raw_snap), encoding="utf-8")
        gcode, gpay = load_state(lib, roots, snap_ghost, expected_harness="codex")
        self.assertEqual(gcode, 3)
        self.assertEqual(gpay["status"], "DRIFTED")
        self.assertTrue(gpay["harness_changed"])

        # Agy-only skill blocks handoff to codex with INCOMPATIBLE_HARNESS.
        snap_blocked = self.tmp / "snap_blocked.json"
        resolve_task(
            lib,
            roots,
            json.dumps({
                "task_id": "handoff-blocked",
                "workspace": "/tmp/ws",
                "work_class": "development",
                "domains": ["software"],
                "harness": "agy",
                "selected_skills": ["agy-only-tool"],
            }),
            save_path=snap_blocked,
        )
        with self.assertRaises(AgcBlockedError) as ctx_blk:
            load_state(lib, roots, snap_blocked, expected_harness="codex")
        self.assertEqual(ctx_blk.exception.reason, "INCOMPATIBLE_HARNESS")

    def test_filter_independent_reviewers_cumulative_authors(self) -> None:
        pool = [
            {"id": "agy_gemini_neon", "family": "google"},
            {"id": "codex_gpt6", "family": "openai"},
            {"id": "agy_opus_55_high", "family": "anthropic"},
            {"id": "go_glm53", "family": "zhipu"},
            {"id": "go_deepseek_v41_flash", "family": "deepseek"},
            {"id": "mystery_model"},
            "bad-non-dict-item",
        ]
        # Antigravity -> Codex -> Antigravity accumulates {google, openai}.
        filtered = filter_independent_reviewers(pool, ["google", "openai", "Google"])
        self.assertFalse(filtered["is_authorization_or_pass"])
        self.assertEqual(filtered["author_families"], ["google", "openai"])
        self.assertEqual(
            [c["id"] for c in filtered["eligible"]],
            ["agy_opus_55_high", "go_glm53", "go_deepseek_v41_flash"],
        )
        self.assertEqual(
            {(c.get("id") or c.get("raw_type")): c["exclusion_reason"] for c in filtered["excluded"]},
            {
                "agy_gemini_neon": "AUTHOR_MODEL_FAMILY_CONFLICT",
                "codex_gpt6": "AUTHOR_MODEL_FAMILY_CONFLICT",
                "mystery_model": "UNKNOWN_MODEL_FAMILY",
                "str": "INVALID_CANDIDATE",
            },
        )

    def test_cli_adapter_end_to_end_without_library_and_studio_no_booleans(self) -> None:
        env = dict(os.environ)
        env["PYTHONPATH"] = str(REPO_ROOT)

        # CLI adapter preview works without --library.
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "agc_core",
                "adapter",
                "preview",
                "--agent",
                "codex",
                "--scope",
                "project",
                "--project-dir",
                str(self.proj),
                "--home-dir",
                str(self.home),
            ],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        prev = json.loads(proc.stdout)
        self.assertEqual(prev["status"], "PREVIEW")

        # deploy without --confirm fails with exit 1 JSON BLOCKED.
        proc_no = subprocess.run(
            [
                sys.executable,
                "-m",
                "agc_core",
                "adapter",
                "deploy",
                "--agent",
                "codex",
                "--scope",
                "project",
                "--project-dir",
                str(self.proj),
                "--home-dir",
                str(self.home),
            ],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc_no.returncode, 1)
        self.assertEqual(json.loads(proc_no.stdout)["reason"], "CONFIRMATION_REQUIRED")

        # Studio collect_agent_diagnostics uses honest 7-state model with clean booleans.
        lib = self.tmp / "lib"
        shutil.copytree(REPO_ROOT / "examples" / "library", lib)
        diag = collect_agent_diagnostics(
            lib,
            {"library": lib},
            home_dir=self.home,
            which_fn=self._which,
            version_fn=self._version,
        )
        for ag in diag["agents"]:
            self.assertEqual(ag["status"], "detected")
            self.assertIn("entry_present", ag)

        # Foreign well-formed block in OMP entry reports FOREIGN_ADAPTER_BLOCK cleanly.
        (self.home / ".omp" / "agent").mkdir(parents=True, exist_ok=True)
        (self.home / ".omp" / "agent" / "AGENTS.md").write_text(
            "<!-- AGC:BEGIN adapter=antigravity scope=global rev=v1 -->\n<!-- AGC:END -->\n",
            encoding="utf-8",
        )
        diag_for = collect_agent_diagnostics(
            lib,
            {"library": lib},
            home_dir=self.home,
            which_fn=self._which,
            version_fn=self._version,
        )
        omp_diag = next(a for a in diag_for["agents"] if a["id"] == "omp")
        self.assertEqual(omp_diag["status"], "incompatible_or_unknown")
        self.assertEqual(omp_diag["drift_reasons"], ["FOREIGN_ADAPTER_BLOCK"])

        # CLI resolve supports optional --harness flag safely.
        proc_res = subprocess.run(
            [
                sys.executable,
                "-m",
                "agc_core",
                "--library",
                str(lib),
                "resolve",
                "--harness",
                "codex",
                "--task-json",
                json.dumps({"task_id": "cli-h", "work_class": "development", "domains": ["development"]}),
            ],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc_res.returncode, 0, proc_res.stderr)
        self.assertEqual(json.loads(proc_res.stdout)["harness"], "codex")


if __name__ == "__main__":
    unittest.main()
