---
trigger: always_on
---
# AGC Governance Entry (Antigravity)

For any substantive workspace task, domain/risk shift, or task continuation/recovery (skip only casual Q&A, tiny unrelated micro-tasks, or unchanged continuation steps):
1. Read `<AGC_INTEGRATION_SKILL_PATH>` via `read_file` and follow it.
2. CLI invocation prefix:
   `python3 -m agc_core --library <CENTRAL_LIBRARY_PATH> resolve|load|discover ...`
   (Replace `python3 -m agc_core` with `agc` if installed on `PATH`, and add `--source-root <alias>=<path>` if using external skill roots.)
3. On `RESOLVED` or `LOADED`, call `read_file` on every returned canonical `path` before executing work, preserve existing mandatory verification/review gates, and never weaken inherited rules.
