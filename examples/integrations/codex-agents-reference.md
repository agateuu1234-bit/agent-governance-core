# AGC Governance Entry (Codex Reference — Limited Verified Scope)

> **Support Notice:** Codex (`codex-cli`) is provided as a **reference integration** based on Phase 2 empirical testing (`codex -s read-only` write sandbox and `AGENTS.md` loading). Note that Phase 2 observed `--ignore-user-config` still reads `~/.codex/plugins/cache/`, and full end-to-end live AGC v0.1 Codex automation is not claimed beyond Phase 2 bounds.

When working on a substantive task in this repository:
1. Read `<AGC_INTEGRATION_SKILL_PATH>` before modifying files or choosing workflows.
2. If operating with shell access, invoke:
   `python3 -m agc_core --library <CENTRAL_LIBRARY_PATH> resolve --task-json '{"task_id":"<slug>","work_class":"<development|non-development|mixed>","domains":["<domain>"],"harness":"codex"}'`
3. Read every returned canonical `path` in `workflows`, `required_skills`, and `selected_skills` before execution.
4. For read-only Codex review runs (`codex -s read-only`), rely on the parent coordinator's pre-resolved governance brief and file paths instead of running write/state commands inside the read-only sandbox.
