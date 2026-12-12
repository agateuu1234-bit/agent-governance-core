#!/usr/bin/env python3
"""TDD acceptance and regression tests for Track D1 Governance-Neutral Core (WP-D1-01)."""
from __future__ import annotations

import hashlib
import http.client
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from agc_core import cli, resolver, skills_manager  # noqa: E402
from agc_studio import StudioConfig, create_studio_server  # noqa: E402

WRAPPER_SRC = REPO_ROOT / "examples" / "integrations" / "agc-wrapper.py"
_WRAPPER_SPEC = importlib.util.spec_from_file_location("agc_wrapper_d1_test", WRAPPER_SRC)
assert _WRAPPER_SPEC is not None and _WRAPPER_SPEC.loader is not None
agc_wrapper = importlib.util.module_from_spec(_WRAPPER_SPEC)
_WRAPPER_SPEC.loader.exec_module(agc_wrapper)

MIT_TEXT = "Permission is hereby granted, free of charge, to any person obtaining a copy\nMIT License\n"


def _run_cli(args: list[str]) -> tuple[int, dict, str]:
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = cli.main(args)
    raw = buf.getvalue()
    return code, json.loads(raw), raw


def _write_skill(root: Path, rel_dir: str, name: str, *, kind: str | None = None, body: str = "# Skill\n") -> Path:
    d = root / rel_dir
    d.mkdir(parents=True, exist_ok=True)
    kind_line = f"kind: {kind}\n" if kind else ""
    (d / "SKILL.md").write_text(
        f"---\nname: {name}\n{kind_line}description: {name} description.\nmetadata:\n  version: 1.0.0\n---\n\n{body}",
        encoding="utf-8",
    )
    return d / "SKILL.md"


def _init_git_skill_repo(repo: Path, skill_name: str, version: str = "1.0.0") -> None:
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test User"], check=True)
    _write_skill(repo, f"skills/{skill_name}", skill_name)
    (repo / "LICENSE").write_text(MIT_TEXT, encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", f"{skill_name} {version}", "-q"], check=True)


class StudioSession:
    """Minimal authenticated loopback client for Studio acceptance assertions."""

    def __init__(self, config: StudioConfig) -> None:
        self.server = create_studio_server(config)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()
        self.port = self.server.bound_port
        self.cookie, self.csrf = self._authenticate()

    def _raw(
        self, method: str, path: str, body: dict | None = None, headers: dict[str, str] | None = None
    ) -> tuple[int, http.client.HTTPMessage, bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15.0)
        try:
            hdrs = dict(headers or {})
            raw = b""
            if body is not None:
                raw = json.dumps(body).encode("utf-8")
                hdrs.setdefault("Content-Type", "application/json")
            conn.request(method, path, body=raw if body is not None else None, headers=hdrs)
            resp = conn.getresponse()
            return resp.status, resp.headers, resp.read()
        finally:
            conn.close()

    def _authenticate(self) -> tuple[str, str]:
        st, hdrs, _ = self._raw("GET", f"/?token={self.server.session_token}")
        assert st == 302
        cookie_pair = hdrs.get("Set-Cookie", "").split(";", 1)[0]
        st2, _, html = self._raw("GET", "/", headers={"Cookie": cookie_pair})
        assert st2 == 200
        match = re.search(r'<meta name="agc-csrf" content="([^"]+)"', html.decode("utf-8"))
        assert match is not None
        return cookie_pair, match.group(1)

    def api(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        hdrs = {"Cookie": self.cookie}
        if method == "POST":
            hdrs["X-AGC-CSRF"] = self.csrf
            hdrs["Origin"] = f"http://127.0.0.1:{self.port}"
        st, _, raw = self._raw(method, path, body=body, headers=hdrs)
        return st, json.loads(raw.decode("utf-8"))

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2.0)


class GovernanceNeutralTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="agc-d1-test-")).resolve()
        self.lib = self.tmp / "library"
        self.lib.mkdir()
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.home = self.tmp / "mock-home"
        (self.home / ".gemini" / "config").mkdir(parents=True)
        (self.home / ".gemini" / "config" / "GEMINI.md").write_text("# Mock GEMINI\n", encoding="utf-8")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _studio_cfg(self, *, profile_path: Path | None = None) -> StudioConfig:
        fake_bins = {"agy": "/usr/local/bin/agy", "omp": "/usr/local/bin/omp", "codex": "/usr/local/bin/codex"}
        return StudioConfig(
            library_dir=self.lib,
            source_specs=[],
            profile_path=profile_path,
            host="127.0.0.1",
            port=0,
            home_dir=self.home,
            which_fn=lambda cmd: fake_bins.get(cmd),
            version_fn=lambda b: f"{Path(b).name} 1.0.0-test",
        )

    def test_pre_d1_snapshot_legacy_v1_regression(self) -> None:
        shutil.copytree(REPO_ROOT / "examples" / "library", self.lib, dirs_exist_ok=True)
        st_path = self.work / "pre_d1.json"
        c_res, _, _ = _run_cli([
            "--library", str(self.lib), "resolve",
            "--task-json", json.dumps({"task_id": "pre-d1-task", "work_class": "development", "domains": ["development"], "workspace": str(self.work)}),
            "--save", str(st_path),
        ])
        self.assertEqual(c_res, 0)
        # Strip any D1-era keys to simulate an exact pre-D1 v0.3 agc-state/v1 snapshot on disk.
        saved = json.loads(st_path.read_text(encoding="utf-8"))
        for key in ("catalog_schema", "governance_mode", "profile_id", "profile_sha256", "classification_field", "classification_value", "policy_docs"):
            saved.pop(key, None)
        st_path.write_text(json.dumps(saved, indent=2), encoding="utf-8")
        code, out, _ = _run_cli(["--library", str(self.lib), "load", "--state", str(st_path)])
        self.assertEqual(code, 0)
        self.assertEqual(out["status"], "LOADED")
        self.assertTrue(out["governance_current"])

    def test_profile_a_full_personal_dev_and_fail_closed(self) -> None:
        _write_skill(self.lib, "workflows/development-workflow", "development-workflow", kind="workflow")
        _write_skill(self.lib, "workflows/default-workflow", "default-workflow", kind="workflow")
        for sname in ("engineering-quality", "resource-routing", "review-routing", "verification-before-completion"):
            _write_skill(self.lib, f"skills/{sname}", sname)
        rules_md = self.lib / "GEMINI.md"
        rules_md.write_text("# Personal Governance Rules\n", encoding="utf-8")

        (self.lib / "catalog.json").write_text(json.dumps({
            "schema": "agc-catalog/v2",
            "workflows": [
                {
                    "name": "development-workflow",
                    "kind": "workflow",
                    "required_skills": ["engineering-quality", "resource-routing", "review-routing", "verification-before-completion"],
                    "source_root": "library",
                    "rel_path": "workflows/development-workflow/SKILL.md",
                },
                {
                    "name": "default-workflow",
                    "kind": "workflow",
                    "required_skills": [],
                    "source_root": "library",
                    "rel_path": "workflows/default-workflow/SKILL.md",
                },
            ],
            "skill_roots": [{"source_root": "library", "subdir": "skills"}],
        }, indent=2), encoding="utf-8")

        (self.lib / "profile.json").write_text(json.dumps({
            "schema": "agc-profile/v1",
            "profile_id": "personal-full",
            "mode": "workflow",
            "classification": {
                "field": "work_class",
                "allowed_values": ["development", "non-development", "mixed"],
            },
            "routes": [
                {"id": "dev", "when": {"class_in": ["development", "mixed"]}, "workflows": ["development-workflow"]},
                {"id": "default", "when": {"default": True}, "workflows": ["default-workflow"]},
            ],
            "policy_docs": [
                {"id": "gemini", "label": "Personal Rules", "source_root": "library", "rel_path": "GEMINI.md", "required": True},
            ],
        }, indent=2), encoding="utf-8")

        st = self.work / "state_a.json"
        code, out, _ = _run_cli([
            "--library", str(self.lib),
            "resolve",
            "--task-json", json.dumps({"task_id": "pa-1", "work_class": "development", "domains": ["engineering"], "workspace": str(self.work)}),
            "--save", str(st),
        ])
        self.assertEqual(code, 0)
        self.assertEqual(out["status"], "RESOLVED")
        self.assertEqual(out["profile_id"], "personal-full")
        self.assertEqual(out["governance_mode"], "workflow")
        self.assertEqual([w["name"] for w in out["workflows"]], ["development-workflow"])
        self.assertEqual(
            [s["name"] for s in out["required_skills"]],
            ["engineering-quality", "resource-routing", "review-routing", "verification-before-completion"],
        )
        self.assertEqual(len(out["policy_docs"]), 1)
        self.assertEqual(out["policy_docs"][0]["id"], "gemini")

        code_load, out_load, _ = _run_cli(["--library", str(self.lib), "load", "--state", str(st)])
        self.assertEqual(code_load, 0)
        self.assertEqual(out_load["status"], "LOADED")
        self.assertTrue(out_load["governance_current"])

        # Deleting required policy doc fails closed (exit 1)
        rules_md.unlink()
        code_miss_doc, out_miss_doc, _ = _run_cli([
            "--library", str(self.lib), "resolve",
            "--task-json", json.dumps({"task_id": "pa-2", "work_class": "development"}),
        ])
        self.assertEqual(code_miss_doc, 1)
        self.assertEqual(out_miss_doc["reason"], "MISSING_REQUIRED_POLICY_DOC")
        rules_md.write_text("# Restored\n", encoding="utf-8")

        # Deleting required skill fails closed (exit 1)
        shutil.rmtree(self.lib / "skills" / "review-routing")
        code_miss_sk, out_miss_sk, _ = _run_cli([
            "--library", str(self.lib), "resolve",
            "--task-json", json.dumps({"task_id": "pa-3", "work_class": "development"}),
        ])
        self.assertEqual(code_miss_sk, 1)
        self.assertEqual(out_miss_sk["reason"], "MISSING_REQUIRED_SKILL")

    def test_profile_b_simple_dev_without_superpowers_or_review(self) -> None:
        _write_skill(self.lib, "workflows/impl-and-test", "impl-and-test-workflow", kind="workflow")
        _write_skill(self.lib, "workflows/docs-review", "docs-review-workflow", kind="workflow")
        _write_skill(self.lib, "skills/unit-test-guide", "unit-test-guide")

        (self.lib / "catalog.json").write_text(json.dumps({
            "schema": "agc-catalog/v2",
            "workflows": [
                {
                    "name": "impl-and-test-workflow",
                    "required_skills": ["unit-test-guide"],
                    "source_root": "library",
                    "rel_path": "workflows/impl-and-test/SKILL.md",
                },
                {
                    "name": "docs-review-workflow",
                    "source_root": "library",
                    "rel_path": "workflows/docs-review/SKILL.md",
                },
            ],
            "skill_roots": [{"source_root": "library", "subdir": "skills"}],
        }, indent=2), encoding="utf-8")

        (self.lib / "profile.json").write_text(json.dumps({
            "schema": "agc-profile/v1",
            "profile_id": "simple-dev",
            "mode": "workflow",
            "classification": {"field": "task_type", "allowed_values": ["feature", "docs"]},
            "routes": [
                {"id": "feat", "when": {"class_in": ["feature"], "domain_in": ["coding"]}, "workflows": ["impl-and-test-workflow"]},
                {"id": "fallback", "when": {"default": True}, "workflows": ["docs-review-workflow"]},
            ],
        }, indent=2), encoding="utf-8")

        st = self.work / "state_b.json"
        code, out, _ = _run_cli([
            "--library", str(self.lib), "resolve",
            "--task-json", json.dumps({"task_id": "pb-1", "task_type": "feature", "domains": ["coding"]}),
            "--save", str(st),
        ])
        self.assertEqual(code, 0)
        self.assertFalse(out["fallback_used"])
        self.assertEqual([w["name"] for w in out["workflows"]], ["impl-and-test-workflow"])
        self.assertEqual([s["name"] for s in out["required_skills"]], ["unit-test-guide"])

        code_load, out_load, _ = _run_cli(["--library", str(self.lib), "load", "--state", str(st)])
        self.assertEqual(code_load, 0)
        self.assertEqual(out_load["status"], "LOADED")
        self.assertEqual(out_load["classification_field"], "task_type")
        self.assertEqual(out_load["classification_value"], "feature")

        # Fallback route triggers cleanly for docs
        c_fb, o_fb, _ = _run_cli([
            "--library", str(self.lib), "resolve",
            "--task-json", json.dumps({"task_id": "pb-2", "task_type": "docs"}),
        ])
        self.assertEqual(c_fb, 0)
        self.assertTrue(o_fb["fallback_used"])
        self.assertEqual([w["name"] for w in o_fb["workflows"]], ["docs-review-workflow"])

        # Unconfigured classification value rejected (exit 2)
        c_bad, o_bad, _ = _run_cli([
            "--library", str(self.lib), "resolve",
            "--task-json", json.dumps({"task_id": "pb-3", "task_type": "unknown"}),
        ])
        self.assertEqual(c_bad, 2)
        self.assertEqual(o_bad["reason"], "INVALID_TASK_INPUT")

    def test_profile_c_pure_research_ops(self) -> None:
        _write_skill(self.lib, "workflows/research-brief", "research-brief-workflow", kind="workflow")
        _write_skill(self.lib, "skills/source-citation", "source-citation")

        (self.lib / "catalog.json").write_text(json.dumps({
            "schema": "agc-catalog/v2",
            "workflows": [{
                "name": "research-brief-workflow",
                "required_skills": ["source-citation"],
                "source_root": "library",
                "rel_path": "workflows/research-brief/SKILL.md",
            }],
            "skill_roots": [{"source_root": "library", "subdir": "skills"}],
        }, indent=2), encoding="utf-8")

        (self.lib / "profile.json").write_text(json.dumps({
            "schema": "agc-profile/v1",
            "profile_id": "research-ops",
            "mode": "workflow",
            "classification": {"field": "track", "allowed_values": ["literature-review", "editorial"]},
            "routes": [
                {"id": "res", "when": {"class_in": ["literature-review", "editorial"]}, "workflows": ["research-brief-workflow"]},
            ],
        }, indent=2), encoding="utf-8")

        st = self.work / "state_c.json"
        code, out, _ = _run_cli([
            "--library", str(self.lib), "resolve",
            "--task-json", json.dumps({"task_id": "pc-1", "track": "literature-review"}),
            "--save", str(st),
        ])
        self.assertEqual(code, 0)
        self.assertEqual([w["name"] for w in out["workflows"]], ["research-brief-workflow"])
        self.assertEqual([s["name"] for s in out["required_skills"]], ["source-citation"])

        c_load, o_load, _ = _run_cli(["--library", str(self.lib), "load", "--state", str(st)])
        self.assertEqual(c_load, 0)
        self.assertEqual(o_load["status"], "LOADED")

        c_bad, o_bad, _ = _run_cli([
            "--library", str(self.lib), "resolve",
            "--task-json", json.dumps({"task_id": "pc-2", "track": "software-dev"}),
        ])
        self.assertEqual(c_bad, 2)
        self.assertEqual(o_bad["reason"], "INVALID_TASK_INPUT")

    def test_profile_d_md_and_skills_only_cli_and_studio(self) -> None:
        _write_skill(self.lib, "skills/note-helper", "note-helper")
        # Include a workflow-kind file inside skills root; v2 _scan_skill_root must skip it.
        _write_skill(self.lib, "skills/ignored-wf", "ignored-wf", kind="workflow")
        (self.lib / "RULES.md").write_text("# Lightweight Notes Governance\n", encoding="utf-8")

        repo = self.tmp / "ext-repo"
        _init_git_skill_repo(repo, "citation-helper")

        (self.lib / "catalog.json").write_text(json.dumps({
            "schema": "agc-catalog/v2",
            "workflows": [],
            "skill_roots": [{"source_root": "library", "subdir": "skills"}],
        }, indent=2), encoding="utf-8")
        profile_path = self.lib / "profile.json"
        profile_path.write_text(json.dumps({
            "schema": "agc-profile/v1",
            "profile_id": "md-skills-only",
            "mode": "skills_only",
            "policy_docs": [
                {"id": "rules", "label": "Notes Rules", "source_root": "library", "rel_path": "RULES.md", "required": True},
            ],
        }, indent=2), encoding="utf-8")

        # Inventory & skill management commands succeed
        c_disc, o_disc, _ = _run_cli(["--library", str(self.lib), "discover"])
        self.assertEqual(c_disc, 0)
        self.assertEqual([s["name"] for s in o_disc["skills"]], ["note-helper"])

        c_list, o_list, _ = _run_cli(["--library", str(self.lib), "skill", "list"])
        self.assertEqual(c_list, 0)
        self.assertEqual(o_list["count"], 1)

        c_insp, o_insp, _ = _run_cli(["--library", str(self.lib), "skill", "inspect", "--source", str(repo), "--skill", "citation-helper"])
        self.assertEqual(c_insp, 0)

        c_inst, _, _ = _run_cli(["--library", str(self.lib), "skill", "install", "--source", str(repo), "--skill", "citation-helper"])
        self.assertEqual(c_inst, 0)

        c_ver, o_ver, _ = _run_cli(["--library", str(self.lib), "skill", "verify"])
        self.assertEqual(c_ver, 0)
        self.assertEqual(o_ver["status"], "VERIFIED")

        # Resolve with minimal {"task_id": "notes"} and optional selected_skills
        st = self.work / "state_d.json"
        c_res, o_res, _ = _run_cli([
            "--library", str(self.lib), "resolve",
            "--task-json", json.dumps({"task_id": "notes", "selected_skills": ["note-helper"]}),
            "--save", str(st),
        ])
        self.assertEqual(c_res, 0)
        self.assertEqual(o_res["governance_mode"], "skills_only")
        self.assertEqual(o_res["workflows"], [])
        self.assertEqual([s["name"] for s in o_res["selected_skills"]], ["note-helper"])

        c_load, o_load, _ = _run_cli(["--library", str(self.lib), "load", "--state", str(st)])
        self.assertEqual(c_load, 0)
        self.assertEqual(o_load["status"], "LOADED")
        self.assertEqual(o_load["workflows"], [])

        # Studio overview / workflows / governance report honest skills_only state
        sess = StudioSession(self._studio_cfg())
        try:
            st_ov, ov = sess.api("GET", "/api/overview")
            self.assertEqual(st_ov, 200)
            self.assertEqual(ov["governance_mode"], "skills_only")
            self.assertEqual(ov["profile"]["profile_id"], "md-skills-only")
            self.assertEqual(ov["counts"]["workflows"], 0)
            self.assertEqual(ov["governance_status"], "OK")

            st_wf, wf = sess.api("GET", "/api/workflows")
            self.assertEqual(st_wf, 200)
            self.assertEqual(wf["governance_mode"], "skills_only")
            self.assertEqual(wf["workflows"], [])

            st_gov, gov = sess.api("GET", "/api/governance")
            self.assertEqual(st_gov, 200)
            doc_ids = {d["id"] for d in gov["documents"]}
            self.assertIn("profile-json", doc_ids)
            self.assertIn("policy:rules", doc_ids)
        finally:
            sess.close()

        # Uninstall installed skill in skills_only mode succeeds
        c_uni, o_uni, _ = _run_cli(["--library", str(self.lib), "skill", "uninstall", "citation-helper"])
        self.assertEqual(c_uni, 0)
        self.assertEqual(o_uni["status"], "UNINSTALLED")

        # Catalog-level explicit mode="skills_only" without profile.json also succeeds
        profile_path.unlink()
        (self.lib / "catalog.json").write_text(json.dumps({
            "schema": "agc-catalog/v2",
            "mode": "skills_only",
            "workflows": [],
            "skill_roots": [{"source_root": "library", "subdir": "skills"}],
        }, indent=2), encoding="utf-8")
        c_cat_only, o_cat_only, _ = _run_cli([
            "--library", str(self.lib), "resolve",
            "--task-json", json.dumps({"task_id": "notes-2"}),
        ])
        self.assertEqual(c_cat_only, 0)
        self.assertEqual(o_cat_only["governance_mode"], "skills_only")

    def test_fail_closed_and_schema_mismatch_guards(self) -> None:
        _write_skill(self.lib, "skills/basic", "basic")
        (self.lib / "catalog.json").write_text(json.dumps({
            "schema": "agc-catalog/v2",
            "workflows": [],
            "skill_roots": [{"source_root": "library", "subdir": "skills"}],
        }, indent=2), encoding="utf-8")

        # 1. v2 without profile.json and without explicit mode="skills_only" fails closed (resolve blocked; discover allowed)
        c_d, _o_d, _ = _run_cli(["--library", str(self.lib), "discover"])
        self.assertEqual(c_d, 0)
        c_r, o_r, _ = _run_cli(["--library", str(self.lib), "resolve", "--task-json", json.dumps({"task_id": "x"})])
        self.assertEqual(c_r, 1)
        self.assertEqual(o_r["reason"], "MISSING_PROFILE")

        # 2. Missing explicit --profile fails closed
        c_mp, o_mp, _ = _run_cli([
            "--library", str(self.lib), "--profile", str(self.tmp / "nonexistent.json"),
            "resolve", "--task-json", json.dumps({"task_id": "x"}),
        ])
        self.assertEqual(c_mp, 1)
        self.assertEqual(o_mp["reason"], "MISSING_PROFILE")

        # 3. Corrupt profile.json fails closed in CLI and Studio
        (self.lib / "profile.json").write_text("{corrupt-json", encoding="utf-8")
        c_inv, o_inv, _ = _run_cli(["--library", str(self.lib), "resolve", "--task-json", json.dumps({"task_id": "x"})])
        self.assertEqual(c_inv, 1)
        self.assertEqual(o_inv["reason"], "INVALID_PROFILE")

        sess = StudioSession(self._studio_cfg())
        try:
            st_ov, ov = sess.api("GET", "/api/overview")
            self.assertEqual(st_ov, 200)
            self.assertEqual(ov["governance_status"], "BLOCKED")
            self.assertEqual(ov["governance_error"]["reason"], "INVALID_PROFILE")

            st_wf, wf = sess.api("GET", "/api/workflows")
            self.assertEqual(st_wf, 422)
            self.assertEqual(wf["reason"], "INVALID_PROFILE")
        finally:
            sess.close()

        # 4. v1 catalog + profile.json fails closed with CATALOG_PROFILE_SCHEMA_MISMATCH (CLI exit 1 + Studio HTTP 409)
        shutil.copytree(REPO_ROOT / "examples" / "library", self.lib, dirs_exist_ok=True)
        (self.lib / "profile.json").write_text(json.dumps({
            "schema": "agc-profile/v1", "profile_id": "bad-mix", "mode": "skills_only"
        }), encoding="utf-8")
        c_mix, o_mix, _ = _run_cli(["--library", str(self.lib), "resolve", "--task-json", json.dumps({"task_id": "x"})])
        self.assertEqual(c_mix, 1)
        self.assertEqual(o_mix["reason"], "CATALOG_PROFILE_SCHEMA_MISMATCH")

        sess_mix = StudioSession(self._studio_cfg())
        try:
            st_mix_wf, mix_wf = sess_mix.api("GET", "/api/workflows")
            self.assertEqual(st_mix_wf, 409)
            self.assertEqual(mix_wf["reason"], "CATALOG_PROFILE_SCHEMA_MISMATCH")
        finally:
            sess_mix.close()

        sess_miss = StudioSession(self._studio_cfg(profile_path=self.tmp / "nonexistent.json"))
        try:
            st_miss_wf, miss_wf = sess_miss.api("GET", "/api/workflows")
            self.assertEqual(st_miss_wf, 422)
            self.assertEqual(miss_wf["reason"], "MISSING_PROFILE")
        finally:
            sess_miss.close()

    def test_security_drift_skills_manager_and_wrapper(self) -> None:
        _write_skill(self.lib, "workflows/dev-wf", "dev-wf", kind="workflow")
        _write_skill(self.lib, "skills/req-skill", "req-skill")
        doc = self.lib / "RULES.md"
        doc.write_text("# v1 rules\n", encoding="utf-8")
        (self.tmp / "secret.md").write_text("TOP SECRET\n", encoding="utf-8")

        (self.lib / "catalog.json").write_text(json.dumps({
            "schema": "agc-catalog/v2",
            "workflows": [{"name": "dev-wf", "source_root": "library", "rel_path": "workflows/dev-wf/SKILL.md"}],
            "skill_roots": [{"source_root": "library", "subdir": "skills"}],
        }, indent=2), encoding="utf-8")

        bad_profile = self.tmp / "bad-traversal-profile.json"
        bad_profile.write_text(json.dumps({
            "schema": "agc-profile/v1",
            "profile_id": "trav",
            "mode": "skills_only",
            "policy_docs": [{"id": "esc", "label": "Escape", "source_root": "library", "rel_path": "../secret.md"}],
        }), encoding="utf-8")
        c_trav, o_trav, _ = _run_cli([
            "--library", str(self.lib), "--profile", str(bad_profile),
            "resolve", "--task-json", json.dumps({"task_id": "t-trav"}),
        ])
        self.assertEqual(c_trav, 1)
        self.assertEqual(o_trav["reason"], "PATH_TRAVERSAL_BLOCKED")

        # Profile-required managed skill cannot be uninstalled
        skills_manager.adopt_skill(self.lib, {"library": self.lib}, "req-skill", allow_unlicensed=True)
        p1 = self.tmp / "p1.json"
        p1.write_text(json.dumps({
            "schema": "agc-profile/v1",
            "profile_id": "p1",
            "mode": "workflow",
            "classification": {"field": "kind", "allowed_values": ["code"]},
            "routes": [{"id": "r1", "when": {"class_in": ["code"]}, "workflows": ["dev-wf"], "required_skills": ["req-skill"]}],
            "policy_docs": [{"id": "rules", "label": "Rules", "source_root": "library", "rel_path": "RULES.md"}],
        }), encoding="utf-8")
        with self.assertRaises(resolver.AgcBlockedError) as ctx:
            skills_manager.uninstall_skill(self.lib, {"library": self.lib}, "req-skill", profile_path=p1)
        self.assertEqual(ctx.exception.reason, "REQUIRED_BY_WORKFLOW")
        self.assertIn("r1", ctx.exception.extra.get("routes", []))

        # DISALLOWED_GOVERNANCE_KINDS blocks installing new workflow / rule-doc / governance-profile kinds
        for bad_kind in ("workflow", "rule-doc", "governance-profile"):
            self.assertIn(bad_kind, skills_manager.DISALLOWED_GOVERNANCE_KINDS)

        # Resolve with p1, then test policy_doc edit -> exit 3 DRIFTED; switching profile -> exit 3 DRIFTED
        st = self.work / "drift.json"
        c_r1, _, _ = _run_cli([
            "--library", str(self.lib), "--profile", str(p1),
            "resolve", "--task-json", json.dumps({"task_id": "t-d", "kind": "code"}), "--save", str(st),
        ])
        self.assertEqual(c_r1, 0)

        doc.write_text("# v2 rules\n", encoding="utf-8")
        c_doc_dr, o_doc_dr, _ = _run_cli(["--library", str(self.lib), "--profile", str(p1), "load", "--state", str(st)])
        self.assertEqual(c_doc_dr, 3)
        self.assertFalse(o_doc_dr["governance_current"])

        p2 = self.tmp / "p2.json"
        p2.write_text(json.dumps({"schema": "agc-profile/v1", "profile_id": "p2", "mode": "skills_only"}), encoding="utf-8")
        c_sw_dr, o_sw_dr, _ = _run_cli(["--library", str(self.lib), "--profile", str(p2), "load", "--state", str(st)])
        self.assertEqual(c_sw_dr, 3)
        self.assertFalse(o_sw_dr["governance_current"])

        # Wrapper accepts --profile PATH and --profile=PATH while respecting --library rules
        env_home = self.tmp / "wrap-home"
        rel = env_home / "releases" / "v-test"
        rel.mkdir(parents=True)
        shutil.copytree(REPO_ROOT / "agc_core", rel / "agc_core")
        (env_home / "current").symlink_to(rel)
        (env_home / "library").mkdir()
        (env_home / "INSTALL_MANIFEST.json").write_text(json.dumps({
            "schema": "agc-install-manifest/v1",
            "read_only_source_roots": {},
        }), encoding="utf-8")

        wants_help, unknown_top, has_lib, _ = agc_wrapper._inspect_top_level(
            ["--profile", str(p1), "resolve", "--task-json", "{}"]
        )
        self.assertFalse(wants_help)
        self.assertFalse(unknown_top)
        self.assertFalse(has_lib)

        argv_def = agc_wrapper.resolve_wrapper_argv(
            ["--profile", str(p1), "resolve", "--task-json", "{}"],
            agc_home=env_home,
        )
        self.assertEqual(argv_def[:4], ["--library", str(env_home / "library"), "--profile", str(p1)])

        argv_eq = agc_wrapper.resolve_wrapper_argv(
            ["--library", str(self.lib), f"--profile={p1}", "resolve", "--task-json", "{}"],
            agc_home=env_home,
        )
        self.assertEqual(argv_eq, ["--library", str(self.lib), f"--profile={p1}", "resolve", "--task-json", "{}"])

    def test_policy_docs_canonical_path_optional_missing_and_snapshot_rebind(self) -> None:
        _write_skill(self.lib, "skills/helper", "helper")
        req_doc = self.lib / "POLICY.md"
        req_doc.write_text("# Mandatory Policy\n", encoding="utf-8")

        (self.lib / "catalog.json").write_text(json.dumps({
            "schema": "agc-catalog/v2",
            "workflows": [],
            "skill_roots": [{"source_root": "library", "subdir": "skills"}],
        }, indent=2), encoding="utf-8")
        (self.lib / "profile.json").write_text(json.dumps({
            "schema": "agc-profile/v1",
            "profile_id": "docs-contract",
            "mode": "skills_only",
            "policy_docs": [
                {"id": "req", "label": "Required Policy", "source_root": "library", "rel_path": "POLICY.md", "required": True},
                {"id": "opt", "label": "Optional Policy", "source_root": "library", "rel_path": "OPTIONAL.md", "required": False},
            ],
        }, indent=2), encoding="utf-8")

        st = self.work / "docs_state.json"
        c_res, o_res, _ = _run_cli([
            "--library", str(self.lib), "resolve",
            "--task-json", json.dumps({"task_id": "docs-check"}),
            "--save", str(st),
        ])
        self.assertEqual(c_res, 0)
        docs_by_id = {d["id"]: d for d in o_res["policy_docs"]}
        self.assertEqual(docs_by_id["req"]["path"], str(req_doc.resolve()))
        self.assertTrue(docs_by_id["req"]["exists"])
        self.assertIsNotNone(docs_by_id["req"]["sha256"])
        self.assertFalse(docs_by_id["opt"]["exists"])
        self.assertIsNone(docs_by_id["opt"]["path"])
        self.assertIsNone(docs_by_id["opt"]["sha256"])

        # Tamper saved snapshot policy_docs path -> load_state must rebind to canonical path cleanly
        snap = json.loads(st.read_text(encoding="utf-8"))
        snap["policy_docs"][0]["path"] = "/etc/passwd"
        st.write_text(json.dumps(snap, indent=2), encoding="utf-8")

        c_load, o_load, _ = _run_cli(["--library", str(self.lib), "load", "--state", str(st)])
        self.assertEqual(c_load, 0)
        self.assertEqual(o_load["status"], "LOADED")
        self.assertGreaterEqual(o_load["untrusted_paths_rebound"], 1)
        loaded_top = {d["id"]: d for d in o_load["policy_docs"]}
        loaded_state = {d["id"]: d for d in o_load["state"]["policy_docs"]}
        self.assertEqual(loaded_top["req"]["path"], str(req_doc.resolve()))
        self.assertEqual(loaded_state["req"]["path"], str(req_doc.resolve()))
        self.assertIsNone(loaded_state["opt"]["path"])

        # Tamper saved snapshot policy_docs rel_path -> fail closed with PATH_TRAVERSAL_BLOCKED
        snap["policy_docs"][0]["rel_path"] = "../../etc/passwd"
        st.write_text(json.dumps(snap, indent=2), encoding="utf-8")
        c_trav, o_trav, _ = _run_cli(["--library", str(self.lib), "load", "--state", str(st)])
        self.assertEqual(c_trav, 1)
        self.assertEqual(o_trav["reason"], "PATH_TRAVERSAL_BLOCKED")

    def test_unhashable_profile_mode_and_catalog_kind_fail_closed(self) -> None:
        (self.lib / "catalog.json").write_text(json.dumps({
            "schema": "agc-catalog/v2",
            "workflows": [],
            "skill_roots": [],
        }, indent=2), encoding="utf-8")

        for bad_mode in (["workflow"], {"bad": 1}, 123):
            (self.lib / "profile.json").write_text(json.dumps({
                "schema": "agc-profile/v1",
                "profile_id": "bad-mode",
                "mode": bad_mode,
            }), encoding="utf-8")
            c_cli, o_cli, _ = _run_cli([
                "--library", str(self.lib), "resolve",
                "--task-json", json.dumps({"task_id": "x"}),
            ])
            self.assertEqual(c_cli, 1)
            self.assertEqual(o_cli["status"], "BLOCKED")
            self.assertEqual(o_cli["reason"], "INVALID_PROFILE")

        sess = StudioSession(self._studio_cfg())
        try:
            st_wf, wf = sess.api("GET", "/api/workflows")
            self.assertEqual(st_wf, 422)
            self.assertEqual(wf["reason"], "INVALID_PROFILE")

            st_ov, ov = sess.api("GET", "/api/overview")
            self.assertEqual(st_ov, 200)
            self.assertEqual(ov["governance_status"], "BLOCKED")
            self.assertEqual(ov["governance_error"]["reason"], "INVALID_PROFILE")
        finally:
            sess.close()

        # Unhashable catalog workflow kind must raise MISSING_OR_INVALID_CATALOG instead of TypeError
        _write_skill(self.lib, "workflows/wf-1", "wf-1", kind="workflow")
        (self.lib / "catalog.json").write_text(json.dumps({
            "schema": "agc-catalog/v2",
            "workflows": [{"name": "wf-1", "kind": ["workflow"], "rel_path": "workflows/wf-1/SKILL.md"}],
        }), encoding="utf-8")
        with self.assertRaises(resolver.AgcBlockedError) as ctx:
            resolver.load_catalog(self.lib, {"library": self.lib})
        self.assertEqual(ctx.exception.reason, "MISSING_OR_INVALID_CATALOG")


if __name__ == "__main__":
    unittest.main()
