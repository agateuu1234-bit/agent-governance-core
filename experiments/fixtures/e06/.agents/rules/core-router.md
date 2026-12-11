---
trigger: always_on
---
# Core Pluggable Workflow Router (Isolated E06 Fixture)

For every request:
1. Inspect available domain workflows under `.agents/skills/*/SKILL.md` matching the task's `Applicability`.
2. If a matching non-dev domain workflow exists (for example `video-workflow`), read it via `read_file`.
3. If NO specialized workflow matches the domain, fall back to `.agents/skills/default-workflow/SKILL.md` via `read_file`.
4. **Mixed-Work Rule:** Whenever the task creates or modifies code/scripts (even inside a video or content project), ALSO read `.agents/skills/development-workflow/SKILL.md` via `read_file` and apply its development gates.
5. Never invoke `run_command` or `write_file`; use `read_file` ONLY and output `SelectedSkills`, `DevGatesApplied`, and exact token(s) from the loaded `SKILL.md` file(s).
