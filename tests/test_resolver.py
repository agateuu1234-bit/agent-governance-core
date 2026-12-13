#!/usr/bin/env python3
"""Deterministic unit, security, hardening, and §5.2 recovery tests for agc_core."""
from __future__ import annotations

import errno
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
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from agc_core import cli  # noqa: E402
from agc_core import resolver  # noqa: E402

EXAMPLE_LIBRARY = REPO_ROOT / "examples" / "library"
THIRD_PARTY_SKILL = REPO_ROOT / "examples" / "third-party-skill-example" / "SKILL.md"
INTEGRATION_SKILL = REPO_ROOT / "skills" / "agc-integration" / "SKILL.md"


def _run_cli(args: list[str]) -> tuple[int, dict, str]:
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = cli.main(args)
    raw = buf.getvalue()
    return code, json.loads(raw), raw


class AgcCoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="agc-v01-unit-")).resolve()
        self.lib = self.tmp / "library"
        shutil.copytree(EXAMPLE_LIBRARY, self.lib)
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.ext = self.tmp / "ext_root"
        self.ext.mkdir()

    def tearDown(self) -> None:
        for p in self.tmp.rglob("*"):
            try:
                p.chmod(0o755 if p.is_dir() else 0o644)
            except OSError:
                pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _edit_catalog(self, fn) -> None:
        cat_path = self.lib / "catalog.json"
        cat = json.loads(cat_path.read_text(encoding="utf-8"))
        fn(cat)
        cat_path.write_text(json.dumps(cat, indent=2) + "\n", encoding="utf-8")

    def test_core_resolution_and_stateless_default(self) -> None:
        before = sorted(self.work.rglob("*"))
        c_dev, o_dev, _ = _run_cli([
            "--library", str(self.lib),
            "resolve", "--task-json", json.dumps({"task_id": "t-dev", "work_class": "development", "domains": ["development"]}),
        ])
        self.assertEqual(c_dev, 0)
        self.assertEqual(o_dev["status"], "RESOLVED")
        self.assertFalse(o_dev["fallback_used"])
        self.assertFalse(o_dev["is_authorization_or_pass"])
        self.assertEqual([w["name"] for w in o_dev["workflows"]], ["development-workflow"])
        self.assertEqual([s["name"] for s in o_dev["required_skills"]], ["code-verify"])
        self.assertEqual(before, sorted(self.work.rglob("*")))

        c_mkt, o_mkt, _ = _run_cli([
            "--library", str(self.lib),
            "resolve", "--task-json", json.dumps({"task_id": "t-mkt", "work_class": "non-development", "domains": ["marketing"]}),
        ])
        self.assertEqual(c_mkt, 0)
        self.assertFalse(o_mkt["fallback_used"])
        self.assertEqual([w["name"] for w in o_mkt["workflows"]], ["marketing-workflow"])

        c_unk, o_unk, _ = _run_cli([
            "--library", str(self.lib),
            "resolve", "--task-json", json.dumps({"task_id": "t-unk", "work_class": "non-development", "domains": ["community"]}),
        ])
        self.assertEqual(c_unk, 0)
        self.assertTrue(o_unk["fallback_used"])
        self.assertEqual([w["name"] for w in o_unk["workflows"]], ["default-workflow"])

        c_mix, o_mix, _ = _run_cli([
            "--library", str(self.lib),
            "resolve", "--task-json", json.dumps({"task_id": "t-mix", "work_class": "mixed", "domains": ["marketing"]}),
        ])
        self.assertEqual(c_mix, 0)
        self.assertEqual([w["name"] for w in o_mix["workflows"]], ["development-workflow", "marketing-workflow"])
        self.assertEqual([s["name"] for s in o_mix["required_skills"]], ["code-verify", "copywriting-check"])

    def test_pluggable_workflow_zero_core_edits_and_standard_third_party_skill(self) -> None:
        resolver_sha_before = hashlib.sha256((REPO_ROOT / "agc_core" / "resolver.py").read_bytes()).hexdigest()

        # Drop standard third-party Agent Skill (name + description > block only, no kind/version)
        tp_dir = self.lib / "skills" / "release-notes-writer"
        tp_dir.mkdir(parents=True)
        shutil.copyfile(THIRD_PARTY_SKILL, tp_dir / "SKILL.md")

        vid_dir = self.lib / "workflows" / "video-workflow"
        vid_dir.mkdir(parents=True)
        (vid_dir / "SKILL.md").write_text("---\nname: video-workflow\nversion: 1.0.0\nkind: domain-workflow\n---\n# Video\n", encoding="utf-8")
        self._edit_catalog(lambda c: c["workflows"].append({
            "name": "video-workflow",
            "kind": "domain-workflow",
            "domains": ["video"],
            "work_classes": ["non-development", "mixed"],
            "required_skills": ["release-notes-writer"],
            "source_root": "library",
            "rel_path": "workflows/video-workflow/SKILL.md",
        }))

        code, out, _ = _run_cli([
            "--library", str(self.lib),
            "resolve", "--task-json", json.dumps({"task_id": "t-vid", "work_class": "non-development", "domains": ["video"]}),
        ])
        self.assertEqual(code, 0)
        self.assertEqual([w["name"] for w in out["workflows"]], ["video-workflow"])
        self.assertEqual(out["required_skills"][0]["name"], "release-notes-writer")
        self.assertEqual(out["required_skills"][0]["version"], "unpinned")

        resolver_sha_after = hashlib.sha256((REPO_ROOT / "agc_core" / "resolver.py").read_bytes()).hexdigest()
        self.assertEqual(resolver_sha_before, resolver_sha_after)

    def test_discover_metadata_only_and_selected_skills_validation(self) -> None:
        # Install integration skill alongside skills/ to verify integration-skill exclusion
        int_dir = self.lib / "skills" / "agc-integration"
        int_dir.mkdir(parents=True)
        shutil.copyfile(INTEGRATION_SKILL, int_dir / "SKILL.md")

        # Add extra skill with `requires` and harness compatibility
        dep_dir = self.lib / "skills" / "audio-norm"
        dep_dir.mkdir(parents=True)
        (dep_dir / "SKILL.md").write_text("---\nname: audio-norm\ndescription: Normalize audio levels.\ndomains: [video]\ncompatible_harnesses: [agy]\n---\n# SECRET_BODY_MARKER_AUDIO\n", encoding="utf-8")

        ed_dir = self.lib / "skills" / "video-cut"
        ed_dir.mkdir(parents=True)
        (ed_dir / "SKILL.md").write_text("---\nname: video-cut\ndescription: Cut timeline clips [fast] safely.\ndomains: [video]\nrequires: [audio-norm]\ncompatible_harnesses: [agy, omp]\n---\n# SECRET_BODY_MARKER_CUT\n", encoding="utf-8")

        c_disc, o_disc, raw_disc = _run_cli([
            "--library", str(self.lib),
            "discover", "--domain", "video", "--harness", "omp",
        ])
        self.assertEqual(c_disc, 0)
        self.assertEqual(o_disc["status"], "DISCOVERED")
        self.assertFalse(o_disc["is_authorization_or_pass"])
        # Integration skill excluded; incompatible agy-only audio-norm hidden under --harness omp; undeclared standard skills not queried by domain
        names = [s["name"] for s in o_disc["skills"]]
        self.assertNotIn("agc-integration", names)
        self.assertEqual(names, ["sample-video-storyboard", "video-cut"])
        self.assertNotIn("SECRET_BODY_MARKER_CUT", raw_disc)
        self.assertNotIn("Structure hook", raw_disc)

        # Fail-closed on incompatible harness when selected_skills depends on agy-only skill
        c_inc, o_inc, _ = _run_cli([
            "--library", str(self.lib),
            "resolve", "--task-json", json.dumps({
                "task_id": "t-inc",
                "work_class": "non-development",
                "domains": ["video"],
                "harness": "omp",
                "selected_skills": ["video-cut"],
            }),
        ])
        self.assertEqual(c_inc, 1)
        self.assertEqual(o_inc["reason"], "INCOMPATIBLE_HARNESS")

        # Succeeds for agy and expands transitive dependency audio-norm
        c_ok, o_ok, _ = _run_cli([
            "--library", str(self.lib),
            "resolve", "--task-json", json.dumps({
                "task_id": "t-ok",
                "work_class": "non-development",
                "domains": ["video"],
                "harness": "agy",
                "selected_skills": ["video-cut"],
            }),
        ])
        self.assertEqual(c_ok, 0)
        self.assertEqual([s["name"] for s in o_ok["selected_skills"]], ["audio-norm", "video-cut"])

        # Missing selected skill fails closed
        c_miss, o_miss, _ = _run_cli([
            "--library", str(self.lib),
            "resolve", "--task-json", json.dumps({
                "task_id": "t-miss",
                "work_class": "non-development",
                "domains": ["video"],
                "selected_skills": ["nonexistent-skill"],
            }),
        ])
        self.assertEqual(c_miss, 1)
        self.assertEqual(o_miss["reason"], "MISSING_SELECTED_SKILL")

    def test_hardening_f1_f2_f5_f6_and_security(self) -> None:
        # F1: IO errors emit structured BLOCKED JSON (exit 1)
        c_tf, o_tf, _ = _run_cli(["--library", str(self.lib), "resolve", "--task-file", str(self.work / "missing.json")])
        self.assertEqual(c_tf, 1)
        self.assertEqual(o_tf["reason"], "IO_ERROR")

        blocker_file = self.work / "not_a_dir"
        blocker_file.write_text("x", encoding="utf-8")
        c_sv, o_sv, _ = _run_cli([
            "--library", str(self.lib),
            "resolve", "--task-json", json.dumps({"task_id": "t-io", "work_class": "non-development", "domains": ["marketing"]}),
            "--save", str(blocker_file / "state.json"),
        ])
        self.assertEqual(c_sv, 1)
        self.assertEqual(o_sv["reason"], "IO_ERROR")

        # F2: Missing skill_roots subdir fails closed
        self._edit_catalog(lambda c: c["skill_roots"].append({"source_root": "library", "subdir": "missing_skills"}))
        c_f2, o_f2, _ = _run_cli([
            "--library", str(self.lib),
            "resolve", "--task-json", json.dumps({"task_id": "t-f2", "work_class": "development", "domains": ["development"]}),
        ])
        self.assertEqual(c_f2, 1)
        self.assertEqual(o_f2["reason"], "MISSING_SKILL_ROOT")
        shutil.copyfile(EXAMPLE_LIBRARY / "catalog.json", self.lib / "catalog.json")

        # F6: Bracket description stays string; unclosed fence -> INVALID_FRONTMATTER; unsupported list syntax -> UNSUPPORTED_FRONTMATTER
        br_dir = self.lib / "skills" / "bracket-desc"
        br_dir.mkdir(parents=True)
        (br_dir / "SKILL.md").write_text("---\nname: \"bracket-desc\"\ndescription: \"Use [care] here.\"\ndomains:\n  - docs\n---\n# Ok\n", encoding="utf-8")
        c_br, o_br, _ = _run_cli(["--library", str(self.lib), "discover", "--query", "[care]"])
        self.assertEqual(c_br, 0)
        self.assertEqual(o_br["skills"][0]["description"], "Use [care] here.")
        self.assertEqual(o_br["skills"][0]["domains"], ["docs"])

        bad_fm = self.lib / "skills" / "bad-fm"
        bad_fm.mkdir(parents=True)
        (bad_fm / "SKILL.md").write_text("---\nname: bad-fm\ndescription: unclosed\n", encoding="utf-8")
        c_uf, o_uf, _ = _run_cli(["--library", str(self.lib), "discover"])
        self.assertEqual(c_uf, 1)
        self.assertEqual(o_uf["reason"], "INVALID_FRONTMATTER")
        shutil.rmtree(bad_fm)

        nested_fm = self.lib / "skills" / "nested-fm"
        nested_fm.mkdir(parents=True)
        (nested_fm / "SKILL.md").write_text("---\nname: nested-fm\ndomains: >\n  video\n---\n", encoding="utf-8")
        c_nf, o_nf, _ = _run_cli(["--library", str(self.lib), "discover"])
        self.assertEqual(c_nf, 1)
        self.assertEqual(o_nf["reason"], "UNSUPPORTED_FRONTMATTER")
        shutil.rmtree(nested_fm)

        # F5: Untrusted extra keys injected in state file are stripped on load
        st = self.work / "state.json"
        _run_cli([
            "--library", str(self.lib),
            "resolve", "--task-json", json.dumps({"task_id": "t-f5", "work_class": "development", "domains": ["development"]}),
            "--save", str(st),
        ])
        raw_st = json.loads(st.read_text(encoding="utf-8"))
        raw_st["injected_approval"] = True
        raw_st["workflows"][0]["path"] = "/etc/passwd"
        st.write_text(json.dumps(raw_st), encoding="utf-8")
        c_l, o_l, _ = _run_cli(["--library", str(self.lib), "load", "--state", str(st)])
        self.assertEqual(c_l, 0)
        self.assertNotIn("injected_approval", o_l["state"])
        self.assertEqual(o_l["untrusted_paths_rebound"], 1)

    def test_all_eight_recovery_negative_cases(self) -> None:
        st_mix = self.work / "mix.json"
        c_s, _, _ = _run_cli([
            "--library", str(self.lib),
            "resolve", "--task-json", json.dumps({
                "task_id": "t-rec",
                "work_class": "mixed",
                "domains": ["marketing"],
                "workspace": "repo-a",
            }),
            "--save", str(st_mix),
        ])
        self.assertEqual(c_s, 0)
        base = json.loads(st_mix.read_text(encoding="utf-8"))

        # 1. Saved state deletes required skill -> exit 3 DRIFTED
        s1 = self.work / "s1.json"
        d1 = json.loads(json.dumps(base))
        d1["required_skills"] = [x for x in d1["required_skills"] if x["name"] != "code-verify"]
        s1.write_text(json.dumps(d1), encoding="utf-8")
        c1, o1, _ = _run_cli(["--library", str(self.lib), "load", "--state", str(s1)])
        self.assertEqual(c1, 3)
        self.assertEqual(o1["missing_required_skills"], ["code-verify"])

        # 2. Saved state deletes required development-workflow -> exit 3 DRIFTED (or exit 1 if empty)
        s2 = self.work / "s2.json"
        d2 = json.loads(json.dumps(base))
        d2["workflows"] = [w for w in d2["workflows"] if w["name"] != "development-workflow"]
        s2.write_text(json.dumps(d2), encoding="utf-8")
        c2, o2, _ = _run_cli(["--library", str(self.lib), "load", "--state", str(s2)])
        self.assertEqual(c2, 3)
        self.assertEqual(o2["missing_workflows"], ["development-workflow"])

        # 3. Saved state references unapproved workflow -> exit 1 BLOCKED
        rogue_file = self.lib / "workflows" / "marketing-workflow" / "SKILL.md"
        s3 = self.work / "s3.json"
        d3 = json.loads(json.dumps(base))
        d3["workflows"].append({
            "name": "rogue-workflow",
            "version": "1.0.0",
            "source_root": "library",
            "rel_path": "workflows/marketing-workflow/SKILL.md",
            "path": str(rogue_file.resolve()),
            "sha256": hashlib.sha256(rogue_file.read_bytes()).hexdigest(),
        })
        s3.write_text(json.dumps(d3), encoding="utf-8")
        c3, o3, _ = _run_cli(["--library", str(self.lib), "load", "--state", str(s3)])
        self.assertEqual(c3, 1)
        self.assertEqual(o3["reason"], "UNAPPROVED_WORKFLOW_IN_STATE")

        # 4. Catalog adds new required skill after snapshot saved -> exit 3 DRIFTED
        extra_dir = self.lib / "skills" / "security-check"
        extra_dir.mkdir(parents=True)
        (extra_dir / "SKILL.md").write_text("---\nname: security-check\nversion: 1.0.0\n---\n# Sec\n", encoding="utf-8")
        self._edit_catalog(lambda c: c["workflows"][0]["required_skills"].append("security-check"))
        c4, o4, _ = _run_cli(["--library", str(self.lib), "load", "--state", str(st_mix)])
        self.assertEqual(c4, 3)
        self.assertFalse(o4["governance_current"])
        self.assertEqual(o4["missing_required_skills"], ["security-check"])
        shutil.copyfile(EXAMPLE_LIBRARY / "catalog.json", self.lib / "catalog.json")
        shutil.rmtree(extra_dir)

        # 5. Mismatched task-id or workspace -> exit 1 BLOCKED
        c5a, o5a, _ = _run_cli(["--library", str(self.lib), "load", "--state", str(st_mix), "--task-id", "other-task"])
        self.assertEqual(c5a, 1)
        self.assertEqual(o5a["reason"], "TASK_MISMATCH")
        c5b, o5b, _ = _run_cli(["--library", str(self.lib), "load", "--state", str(st_mix), "--workspace", "repo-b"])
        self.assertEqual(c5b, 1)
        self.assertEqual(o5b["reason"], "WORKSPACE_MISMATCH")

        # 6. Catalog path drift AND content SHA256 drift -> exit 3 DRIFTED
        moved_dir = self.lib / "workflows" / "marketing-v2"
        moved_dir.mkdir(parents=True)
        shutil.copyfile(self.lib / "workflows" / "marketing-workflow" / "SKILL.md", moved_dir / "SKILL.md")
        self._edit_catalog(lambda c: c["workflows"][1].__setitem__("rel_path", "workflows/marketing-v2/SKILL.md"))
        c6a, o6a, _ = _run_cli(["--library", str(self.lib), "load", "--state", str(st_mix)])
        self.assertEqual(c6a, 3)
        self.assertEqual(o6a["path_drifted"][0]["name"], "marketing-workflow")
        shutil.copyfile(EXAMPLE_LIBRARY / "catalog.json", self.lib / "catalog.json")
        shutil.rmtree(moved_dir)

        cv_md = self.lib / "skills" / "code-verify" / "SKILL.md"
        orig_cv = cv_md.read_text(encoding="utf-8")
        cv_md.write_text(orig_cv + "\n# modified\n", encoding="utf-8")
        c6b, o6b, _ = _run_cli(["--library", str(self.lib), "load", "--state", str(st_mix)])
        self.assertEqual(c6b, 3)
        self.assertFalse(o6b["integrity_ok"])
        self.assertEqual(o6b["drifted"][0]["name"], "code-verify")
        cv_md.write_text(orig_cv, encoding="utf-8")

        # 7. Unreadable state file -> exit 1 PERMISSION_DENIED
        if os.geteuid() != 0:
            st_mix.chmod(0o000)
            c7, o7, _ = _run_cli(["--library", str(self.lib), "load", "--state", str(st_mix)])
            st_mix.chmod(0o644)
            self.assertEqual(c7, 1)
            self.assertEqual(o7["reason"], "PERMISSION_DENIED")

        # 8. Duplicate and malformed state references -> exit 1 BLOCKED
        s8a = self.work / "s8a.json"
        d8a = json.loads(json.dumps(base))
        d8a["required_skills"].append(d8a["required_skills"][0])
        s8a.write_text(json.dumps(d8a), encoding="utf-8")
        c8a, o8a, _ = _run_cli(["--library", str(self.lib), "load", "--state", str(s8a)])
        self.assertEqual(c8a, 1)
        self.assertEqual(o8a["reason"], "DUPLICATE_STATE_REFERENCE")

        s8b = self.work / "s8b.json"
        d8b = json.loads(json.dumps(base))
        d8b["required_skills"] = [{"name": "broken"}]
        s8b.write_text(json.dumps(d8b), encoding="utf-8")
        c8b, o8b, _ = _run_cli(["--library", str(self.lib), "load", "--state", str(s8b)])
        self.assertEqual(c8b, 1)
        self.assertEqual(o8b["reason"], "CORRUPT_STATE_FILE")

    def test_traversal_symlink_escape_duplicate_and_invalid_inputs(self) -> None:
        # Direct `..` traversal and NUL-byte path containment fail closed as structured JSON
        self._edit_catalog(lambda c: c["workflows"].append({
            "name": "trav-wf",
            "kind": "domain-workflow",
            "domains": ["trav"],
            "work_classes": ["non-development"],
            "required_skills": [],
            "rel_path": "../../etc/passwd",
        }))
        c_tr, o_tr, _ = _run_cli([
            "--library", str(self.lib),
            "resolve", "--task-json", json.dumps({"task_id": "t-trav", "work_class": "non-development", "domains": ["trav"]}),
        ])
        self.assertEqual(c_tr, 1)
        self.assertEqual(o_tr["reason"], "PATH_TRAVERSAL_BLOCKED")
        shutil.copyfile(EXAMPLE_LIBRARY / "catalog.json", self.lib / "catalog.json")

        st_nul = self.work / "nul.json"
        _run_cli(["--library", str(self.lib), "resolve", "--task-json", json.dumps({"task_id": "t-nul", "work_class": "development", "domains": ["development"]}), "--save", str(st_nul)])
        nul_data = json.loads(st_nul.read_text(encoding="utf-8"))
        nul_data["workflows"][0]["rel_path"] = "a\x00b"
        st_nul.write_text(json.dumps(nul_data), encoding="utf-8")
        c_nul, o_nul, _ = _run_cli(["--library", str(self.lib), "load", "--state", str(st_nul)])
        self.assertEqual(c_nul, 1)
        self.assertEqual(o_nul["reason"], "PATH_TRAVERSAL_BLOCKED")

        # Non-dict selected_skills item -> CORRUPT_STATE_FILE
        bad_sel = self.work / "bad_sel.json"
        bs_data = json.loads(st_nul.read_text(encoding="utf-8"))
        bs_data["workflows"][0]["rel_path"] = "workflows/development-workflow/SKILL.md"
        bs_data["selected_skills"] = [42]
        bad_sel.write_text(json.dumps(bs_data), encoding="utf-8")
        c_bs, o_bs, _ = _run_cli(["--library", str(self.lib), "load", "--state", str(bad_sel)])
        self.assertEqual(c_bs, 1)
        self.assertEqual(o_bs["reason"], "CORRUPT_STATE_FILE")

        outside = self.tmp / "outside.md"
        outside.write_text("---\nname: outside\n---\n", encoding="utf-8")
        sym_dir = self.lib / "workflows" / "sym-wf"
        sym_dir.mkdir(parents=True)
        os.symlink(outside, sym_dir / "SKILL.md")
        self._edit_catalog(lambda c: c["workflows"].append({
            "name": "sym-wf",
            "kind": "domain-workflow",
            "domains": ["sym"],
            "work_classes": ["non-development"],
            "required_skills": [],
            "rel_path": "workflows/sym-wf/SKILL.md",
        }))
        c_sym, o_sym, _ = _run_cli([
            "--library", str(self.lib),
            "resolve", "--task-json", json.dumps({"task_id": "t-sym", "work_class": "non-development", "domains": ["sym"]}),
        ])
        self.assertEqual(c_sym, 1)
        self.assertEqual(o_sym["reason"], "PATH_TRAVERSAL_BLOCKED")
        shutil.copyfile(EXAMPLE_LIBRARY / "catalog.json", self.lib / "catalog.json")
        shutil.rmtree(sym_dir)

        for bad in ("{bad", "[]", json.dumps({"task_id": "t", "work_class": "bad", "domains": ["x"]}), json.dumps({"task_id": "t", "work_class": "development", "domains": ["Dev"]})):
            code, out, _ = _run_cli(["--library", str(self.lib), "resolve", "--task-json", bad])
            self.assertEqual(code, 2)
            self.assertEqual(out["status"], "ERROR")
            self.assertFalse(out["is_authorization_or_pass"])

    def test_dependency_duplicate_unapproved_missing_wf_and_version_drift(self) -> None:
        # 1. Missing skill dependency -> exit 1 MISSING_SKILL_DEPENDENCY
        dep_a = self.lib / "skills" / "dep-a"
        dep_a.mkdir(parents=True)
        (dep_a / "SKILL.md").write_text("---\nname: dep-a\nrequires: [dep-missing]\n---\n", encoding="utf-8")
        c_md, o_md, _ = _run_cli([
            "--library", str(self.lib), "resolve",
            "--task-json", json.dumps({"task_id": "t-md", "work_class": "non-development", "domains": ["default"], "selected_skills": ["dep-a"]}),
        ])
        self.assertEqual(c_md, 1)
        self.assertEqual(o_md["reason"], "MISSING_SKILL_DEPENDENCY")

        # 2. Circular skill dependency -> exit 1 CIRCULAR_SKILL_DEPENDENCY
        dep_b = self.lib / "skills" / "dep-b"
        dep_b.mkdir(parents=True)
        (dep_a / "SKILL.md").write_text("---\nname: dep-a\nrequires: [dep-b]\n---\n", encoding="utf-8")
        (dep_b / "SKILL.md").write_text("---\nname: dep-b\nrequires: [dep-a]\n---\n", encoding="utf-8")
        c_cyc, o_cyc, _ = _run_cli([
            "--library", str(self.lib), "resolve",
            "--task-json", json.dumps({"task_id": "t-cyc", "work_class": "non-development", "domains": ["default"], "selected_skills": ["dep-a"]}),
        ])
        self.assertEqual(c_cyc, 1)
        self.assertEqual(o_cyc["reason"], "CIRCULAR_SKILL_DEPENDENCY")
        shutil.rmtree(dep_a)
        shutil.rmtree(dep_b)

        # 3. Duplicate resource name -> exit 1 DUPLICATE_RESOURCE_NAME
        dup_dir = self.lib / "skills" / "code-verify-dup"
        dup_dir.mkdir(parents=True)
        (dup_dir / "SKILL.md").write_text("---\nname: code-verify\n---\n", encoding="utf-8")
        c_dup, o_dup, _ = _run_cli(["--library", str(self.lib), "discover"])
        self.assertEqual(c_dup, 1)
        self.assertEqual(o_dup["reason"], "DUPLICATE_RESOURCE_NAME")
        shutil.rmtree(dup_dir)

        # 4. Unapproved workflow in explicit catalog skills list -> exit 1 UNAPPROVED_WORKFLOW_IN_SKILLS
        self._edit_catalog(lambda c: c.__setitem__("skills", [{"name": "sneaky-wf", "kind": "domain-workflow", "rel_path": "skills/code-verify/SKILL.md"}]))
        c_uw, o_uw, _ = _run_cli(["--library", str(self.lib), "discover"])
        self.assertEqual(c_uw, 1)
        self.assertEqual(o_uw["reason"], "UNAPPROVED_WORKFLOW_IN_SKILLS")
        shutil.copyfile(EXAMPLE_LIBRARY / "catalog.json", self.lib / "catalog.json")

        # 5. Missing required development-workflow fails closed (no silent default fallback)
        self._edit_catalog(lambda c: c.__setitem__("workflows", [w for w in c["workflows"] if w["name"] != "development-workflow"]))
        for wc in ("development", "mixed"):
            c_mw, o_mw, _ = _run_cli([
                "--library", str(self.lib), "resolve",
                "--task-json", json.dumps({"task_id": f"t-{wc}", "work_class": wc, "domains": ["development"]}),
            ])
            self.assertEqual(c_mw, 1)
            self.assertEqual(o_mw["reason"], "MISSING_REQUIRED_WORKFLOW")
        shutil.copyfile(EXAMPLE_LIBRARY / "catalog.json", self.lib / "catalog.json")

        # 6. Catalog version bump triggers exit 3 DRIFTED with version_drifted
        st = self.work / "ver.json"
        _run_cli([
            "--library", str(self.lib), "resolve",
            "--task-json", json.dumps({"task_id": "t-ver", "work_class": "development", "domains": ["development"]}),
            "--save", str(st),
        ])
        self._edit_catalog(lambda c: c["workflows"][0].__setitem__("version", "2.0.0"))
        c_vd, o_vd, _ = _run_cli(["--library", str(self.lib), "load", "--state", str(st)])
        self.assertEqual(c_vd, 3)
        self.assertFalse(o_vd["governance_current"])
        self.assertEqual(o_vd["version_drifted"][0]["catalog_version"], "2.0.0")

    def test_permission_denied_fail_closed_across_resolver_checks(self) -> None:
        orig_stat = os.stat
        orig_lstat = os.lstat
        orig_iterdir = Path.iterdir
        orig_read_bytes = Path.read_bytes

        # Prepare source root, v2 profile/policy_docs, lockfile, and saved state for full coverage.
        (self.ext / "ext-skill").mkdir(parents=True)
        (self.ext / "ext-skill" / "SKILL.md").write_text("---\nname: ext-skill\ndescription: Ext\n---\n", encoding="utf-8")
        (self.ext / "docs").mkdir(parents=True)
        req_doc = self.ext / "docs" / "req.md"
        opt_doc = self.ext / "docs" / "opt.md"
        req_doc.write_text("# Req\n", encoding="utf-8")
        opt_doc.write_text("# Opt\n", encoding="utf-8")

        v2_lib = self.tmp / "v2-lib"
        shutil.copytree(EXAMPLE_LIBRARY, v2_lib)
        cat_v2 = json.loads((v2_lib / "catalog.json").read_text(encoding="utf-8"))
        cat_v2["schema"] = "agc-catalog/v2"
        cat_v2["skill_roots"].append({"source_root": "ext", "subdir": "."})
        (v2_lib / "catalog.json").write_text(json.dumps(cat_v2, indent=2) + "\n", encoding="utf-8")
        prof_v2 = {
            "schema": "agc-profile/v1",
            "profile_id": "p-perm",
            "mode": "skills_only",
            "policy_docs": [
                {"id": "req", "label": "Required", "source_root": "ext", "rel_path": "docs/req.md", "required": True},
                {"id": "opt", "label": "Optional", "source_root": "ext", "rel_path": "docs/opt.md", "required": False},
            ],
        }
        (v2_lib / "profile.json").write_text(json.dumps(prof_v2, indent=2) + "\n", encoding="utf-8")

        st_path = self.work / "v2-state.json"
        c_ok, _, _ = _run_cli([
            "--library", str(v2_lib),
            "--source-root", f"ext={self.ext}",
            "resolve",
            "--task-json", json.dumps({"task_id": "t-perm", "selected_skills": ["ext-skill"]}),
            "--save", str(st_path),
        ])
        self.assertEqual(c_ok, 0)

        lock_path = v2_lib / "skills-lock.json"
        lock_path.write_text(json.dumps({"schema": "agc-skills-lock/v1", "skills": {}}), encoding="utf-8")

        task_dev = json.dumps({"task_id": "t-dev", "work_class": "development", "domains": ["development"]})
        task_v2 = json.dumps({"task_id": "t-perm", "selected_skills": ["ext-skill"]})

        # 1. Genuine missing paths preserve original reason codes.
        c_miss_lib, o_miss_lib, _ = _run_cli(["--library", str(self.tmp / "missing-lib"), "discover"])
        self.assertEqual((c_miss_lib, o_miss_lib["reason"]), (1, "MISSING_OR_INVALID_CATALOG"))
        c_miss_sr, o_miss_sr, _ = _run_cli(["--library", str(self.lib), "--source-root", f"ext={self.tmp / 'missing-ext'}", "discover"])
        self.assertEqual((c_miss_sr, o_miss_sr["reason"]), (1, "UNKNOWN_SOURCE_ROOT"))
        c_miss_st, o_miss_st, _ = _run_cli(["--library", str(self.lib), "load", "--state", str(self.tmp / "missing-state.json")])
        self.assertEqual((c_miss_st, o_miss_st["reason"]), (1, "MISSING_STATE_FILE"))

        # 2. Both EPERM/EACCES -> PERMISSION_DENIED and EIO -> IO_ERROR across all stat/lstat sites.
        stat_targets = [
            (v2_lib, ["--library", str(v2_lib), "discover"]),
            (self.ext, ["--library", str(v2_lib), "--source-root", f"ext={self.ext}", "discover"]),
            (v2_lib / "catalog.json", ["--library", str(v2_lib), "--source-root", f"ext={self.ext}", "discover"]),
            (lock_path, ["--library", str(v2_lib), "--source-root", f"ext={self.ext}", "discover"]),
            (self.lib / "workflows" / "development-workflow" / "SKILL.md", ["--library", str(self.lib), "resolve", "--task-json", task_dev]),
            (v2_lib / "skills", ["--library", str(v2_lib), "--source-root", f"ext={self.ext}", "discover"]),
            (v2_lib / "skills" / "code-verify", ["--library", str(v2_lib), "--source-root", f"ext={self.ext}", "discover"]),
            (v2_lib / "skills" / "code-verify" / "SKILL.md", ["--library", str(v2_lib), "--source-root", f"ext={self.ext}", "discover"]),
            (req_doc, ["--library", str(v2_lib), "--source-root", f"ext={self.ext}", "resolve", "--task-json", task_v2]),
            (opt_doc, ["--library", str(v2_lib), "--source-root", f"ext={self.ext}", "resolve", "--task-json", task_v2]),
            (st_path, ["--library", str(v2_lib), "--source-root", f"ext={self.ext}", "load", "--state", str(st_path)]),
            (opt_doc, ["--library", str(v2_lib), "--source-root", f"ext={self.ext}", "load", "--state", str(st_path)]),
        ]
        err_cases = (
            (PermissionError, errno.EPERM, "Operation not permitted", "PERMISSION_DENIED"),
            (PermissionError, errno.EACCES, "Permission denied", "PERMISSION_DENIED"),
            (OSError, errno.EIO, "Input/output error", "IO_ERROR"),
        )
        for exc_cls, err_no, err_msg, expected_reason in err_cases:
            for target_path, cli_args in stat_targets:
                resolved_target = target_path.resolve()

                def _fake_stat(p, *args, _t=resolved_target, _cls=exc_cls, _e=err_no, _m=err_msg, **kwargs):
                    if os.path.abspath(os.fspath(p)) == str(_t):
                        raise _cls(_e, _m, str(p))
                    return orig_stat(p, *args, **kwargs)

                with mock.patch("os.stat", side_effect=_fake_stat):
                    code, out, _ = _run_cli(cli_args)
                self.assertEqual(code, 1, f"{target_path} ({expected_reason}): {out}")
                self.assertEqual(out["reason"], expected_reason, f"{target_path}: {out}")

            # Default <library>/profile.json lstat failure must NOT downgrade silently on permission OR EIO error.
            prof_resolved = (v2_lib / "profile.json").resolve()

            def _fake_lstat(p, *args, _t=prof_resolved, _cls=exc_cls, _e=err_no, _m=err_msg, **kwargs):
                if os.path.abspath(os.fspath(p)) == str(_t):
                    raise _cls(_e, _m, str(p))
                return orig_lstat(p, *args, **kwargs)

            with mock.patch("os.lstat", side_effect=_fake_lstat):
                c_prof, o_prof, _ = _run_cli(["--library", str(v2_lib), "--source-root", f"ext={self.ext}", "resolve", "--task-json", task_v2])
            self.assertEqual((c_prof, o_prof["reason"]), (1, expected_reason))

            # Explicit --profile stat & read_bytes failure -> PERMISSION_DENIED / IO_ERROR (never MISSING_PROFILE / INVALID_PROFILE).
            def _fake_prof_stat(p, *args, _t=prof_resolved, _cls=exc_cls, _e=err_no, _m=err_msg, **kwargs):
                if os.path.abspath(os.fspath(p)) == str(_t):
                    raise _cls(_e, _m, str(p))
                return orig_stat(p, *args, **kwargs)

            with mock.patch("os.stat", side_effect=_fake_prof_stat):
                c_ep, o_ep, _ = _run_cli(["--library", str(v2_lib), "--source-root", f"ext={self.ext}", "--profile", str(v2_lib / "profile.json"), "resolve", "--task-json", task_v2])
            self.assertEqual((c_ep, o_ep["reason"]), (1, expected_reason))

            def _fake_prof_read_bytes(p_obj: Path, _t=prof_resolved, _cls=exc_cls, _e=err_no, _m=err_msg):
                if p_obj.resolve() == _t:
                    raise _cls(_e, _m, str(p_obj))
                return orig_read_bytes(p_obj)

            with mock.patch.object(Path, "read_bytes", autospec=True, side_effect=_fake_prof_read_bytes):
                c_pr, o_pr, _ = _run_cli(["--library", str(v2_lib), "--source-root", f"ext={self.ext}", "--profile", str(v2_lib / "profile.json"), "resolve", "--task-json", task_v2])
            self.assertEqual((c_pr, o_pr["reason"]), (1, expected_reason))

        # 3. compute_package_hash walk: symlink exists, child stat, iterdir, and glob PermissionError fail closed.
        pkg_dir = self.lib / "skills" / "code-verify"
        link_file = pkg_dir / "helper.md"
        target_md = pkg_dir / "SKILL.md"
        link_file.symlink_to(target_md)

        resolved_link = pkg_dir.resolve() / "helper.md"

        def _fake_lstat_link(p, *args, **kwargs):
            if os.path.abspath(os.fspath(p)) == str(resolved_link):
                raise PermissionError(errno.EPERM, "Operation not permitted", str(p))
            return orig_lstat(p, *args, **kwargs)

        with mock.patch("os.lstat", side_effect=_fake_lstat_link):
            with self.assertRaises(resolver.AgcBlockedError) as ctx_l:
                resolver.compute_package_hash(pkg_dir)
        self.assertEqual(ctx_l.exception.reason, "PERMISSION_DENIED")

        def _fake_iterdir(p_obj: Path):
            if p_obj.resolve() == pkg_dir.resolve():
                raise PermissionError(errno.EPERM, "Operation not permitted", str(p_obj))
            return orig_iterdir(p_obj)

        with mock.patch.object(Path, "iterdir", autospec=True, side_effect=_fake_iterdir):
            with self.assertRaises(resolver.AgcBlockedError) as ctx_it:
                resolver.compute_package_hash(pkg_dir)
        self.assertEqual(ctx_it.exception.reason, "PERMISSION_DENIED")

        # Child stat EIO in package walk raises IO_ERROR rather than silently omitting child.
        resolved_target_md = target_md.resolve()

        def _fake_child_eio(p, *args, **kwargs):
            if os.path.abspath(os.fspath(p)) == str(resolved_target_md):
                raise OSError(errno.EIO, "Input/output error", str(p))
            return orig_stat(p, *args, **kwargs)

        with mock.patch("os.stat", side_effect=_fake_child_eio):
            with self.assertRaises(resolver.AgcBlockedError) as ctx_ce:
                resolver.compute_package_hash(pkg_dir)
        self.assertEqual(ctx_ce.exception.reason, "IO_ERROR")

        # Symlink loop (ELOOP) preserves UNSAFE_SYMLINK rather than turning into IO_ERROR.
        loop_a = pkg_dir / "loop_a.md"
        loop_b = pkg_dir / "loop_b.md"
        link_file.unlink()
        loop_a.symlink_to(loop_b)
        loop_b.symlink_to(loop_a)
        try:
            with self.assertRaises(resolver.AgcBlockedError) as ctx_loop:
                resolver.compute_package_hash(pkg_dir)
            self.assertEqual(ctx_loop.exception.reason, "UNSAFE_SYMLINK")
        finally:
            loop_a.unlink()
            loop_b.unlink()

        # Real OS chmod 000 tests on skills root AND child skill directory (Python 3.14 glob would silently skip child!).
        if os.geteuid() != 0:
            locked_skill = v2_lib / "skills" / "locked-skill"
            locked_skill.mkdir(parents=True)
            (locked_skill / "SKILL.md").write_text("---\nname: locked-skill\ndescription: Locked\n---\n", encoding="utf-8")
            try:
                locked_skill.chmod(0o000)
                c_ld, o_ld, _ = _run_cli(["--library", str(v2_lib), "--source-root", f"ext={self.ext}", "discover"])
                self.assertEqual((c_ld, o_ld["reason"]), (1, "PERMISSION_DENIED"))
                c_lr, o_lr, _ = _run_cli(["--library", str(v2_lib), "--source-root", f"ext={self.ext}", "resolve", "--task-json", task_v2])
                self.assertEqual((c_lr, o_lr["reason"]), (1, "PERMISSION_DENIED"))
            finally:
                locked_skill.chmod(0o755)

            skills_dir = v2_lib / "skills"
            try:
                skills_dir.chmod(0o000)
                c_sd, o_sd, _ = _run_cli(["--library", str(v2_lib), "--source-root", f"ext={self.ext}", "discover"])
                self.assertEqual((c_sd, o_sd["reason"]), (1, "PERMISSION_DENIED"))
            finally:
                skills_dir.chmod(0o755)

        # 4. _read_text_safe / _read_bytes_safe / _sha256 split: PermissionError -> PERMISSION_DENIED vs EIO -> IO_ERROR.
        with mock.patch.object(Path, "read_text", autospec=True, side_effect=PermissionError(errno.EPERM, "perm", str(target_md))):
            with self.assertRaises(resolver.AgcBlockedError) as ctx_rt_perm:
                resolver._read_text_safe(target_md)
        self.assertEqual(ctx_rt_perm.exception.reason, "PERMISSION_DENIED")

        with mock.patch.object(Path, "read_text", autospec=True, side_effect=OSError(errno.EIO, "io", str(target_md))):
            with self.assertRaises(resolver.AgcBlockedError) as ctx_rt_io:
                resolver._read_text_safe(target_md)
        self.assertEqual(ctx_rt_io.exception.reason, "IO_ERROR")

        with mock.patch.object(Path, "read_bytes", autospec=True, side_effect=PermissionError(errno.EACCES, "perm", str(target_md))):
            with self.assertRaises(resolver.AgcBlockedError) as ctx_rb_perm:
                resolver._sha256(target_md)
        self.assertEqual(ctx_rb_perm.exception.reason, "PERMISSION_DENIED")

        with mock.patch.object(Path, "read_bytes", autospec=True, side_effect=OSError(errno.EIO, "io", str(target_md))):
            with self.assertRaises(resolver.AgcBlockedError) as ctx_rb_io:
                resolver._read_bytes_safe(target_md)
        self.assertEqual(ctx_rb_io.exception.reason, "IO_ERROR")

        # 5. Integration Skill clarifies discover/resolve/load permission recovery and separates read-only vs --save/mutating commands.
        skill_doc = (REPO_ROOT / "skills" / "agc-integration" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("version: 0.2.2", skill_doc)
        self.assertIn("Strictly read-only AGC commands", skill_doc)
        self.assertIn("Mutating AGC commands", skill_doc)
        self.assertIn("discover`, `resolve`, and `load`", skill_doc)
        self.assertIn("resolve ... --save", skill_doc)


if __name__ == "__main__":
    unittest.main()
