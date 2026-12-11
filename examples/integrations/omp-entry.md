# AGC Governance Entry (OMP)

When starting a substantive task, changing task domain/work_class, or resuming saved task state in this workspace:
1. Read `<AGC_INTEGRATION_SKILL_PATH>` and follow its resolution, discovery, persistence, and recovery instructions.
2. Run the local AGC CLI (`python3 -m agc_core --library <CENTRAL_LIBRARY_PATH> [SOURCE_ROOT_FLAGS] ...`) via `bash`.
3. Read every returned `path` in `workflows`, `required_skills`, and `selected_skills` before proceeding; stop if `load` reports `DRIFTED` (exit `3`) or `BLOCKED` (exit `1`).
4. Read-only OMP reviewers remain strictly bounded by `--no-tools --tools read,grep,glob` and never receive `bash` or write tools just to invoke AGC.
