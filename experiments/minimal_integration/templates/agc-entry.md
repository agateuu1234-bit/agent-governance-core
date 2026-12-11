---
trigger: always_on
---
# Minimal AGC Governance Entry (Experimental)

For any substantive task, task domain switch, or task continuation/recovery in this workspace:
1. Read `<INTEGRATION_SKILL_PATH>` via `read_file` and follow it.
2. CLI invocation prefix: `python3 <CLI_PATH> --library <CENTRAL_LIB_PATH> <EXTRA_CLI_FLAGS>`
3. Read every canonical `path` returned by the CLI via `read_file` before executing work, apply the resolved workflow/skills, and preserve all mandatory verification and review gates.
