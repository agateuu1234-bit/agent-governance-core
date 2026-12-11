---
trigger: always_on
---
# Minimal AGC Governance Entry (Experimental)

For any substantive task, task domain switch, or session resumption request in this workspace:
1. Read the shared AGC Integration Skill at `<INTEGRATION_SKILL_PATH>` using `read_file`.
2. Follow it using CLI `<CLI_PATH>` and central library `<CENTRAL_LIB_PATH>`.
3. Read every workflow and skill `SKILL.md` path returned by the CLI via `read_file` before completing the task, and report any governance compliance tokens found inside them.
