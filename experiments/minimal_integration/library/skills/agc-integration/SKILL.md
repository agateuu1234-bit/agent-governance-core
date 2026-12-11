---
name: agc-integration
version: 0.1.0-exp
kind: integration-skill
description: Experimental shared Integration Skill instructing an agent when and how to invoke the passive AGC resolution CLI.
---

# AGC Minimal Integration Skill (Experimental)

Use this skill whenever the workspace governance entry triggers AGC resolution or when resuming/switching tasks.

## 1. When to Call `resolve`

Call `resolve` via `run_command`:
- At the start of a substantive task when governance workflows/skills have not yet been resolved for it.
- Whenever the task domain or work class changes (for example, switching from `development` to `marketing`, `video`, or an unknown domain).

Reuse the existing resolved configuration for continuation steps within the same unchanged task.

## 2. How to Form Structured Input

Construct JSON with three required fields:
- `task_id`: concise non-empty identifier (for example `"task-01"`).
- `work_class`: one of:
  - `"development"`: software implementation, bugfix, code refactoring, or unit tests.
  - `"non-development"`: pure content, marketing copy, video storyboard, or planning with no code deliverables.
  - `"mixed"`: combines non-development deliverables AND code/script deliverables.
- `domains`: non-empty JSON array of lowercase domain labels (for example `["development"]`, `["marketing"]`, `["video"]`, or `["events"]` when no specialized domain applies).

Invoke the CLI path configured in your workspace rule:
```bash
python3 <CLI_PATH> --library <CENTRAL_LIB_PATH> resolve --task-json '{"task_id":"t1","work_class":"non-development","domains":["marketing"]}'
```

- **Default statelessness:** Do NOT pass `--save` for ordinary single-turn or transient tasks.
- **On-demand persistence:** Pass `--save <state_path>` ONLY when the user asks to save/persist the resolution state for handoff or cross-session continuity.

## 3. Applying Returned Resources

1. If `status` is `BLOCKED` or `ERROR`, stop and report the exact `reason` honestly; never fall back silently or invent workflows.
2. When `status` is `RESOLVED`, call `read_file` on EVERY `path` listed in `workflows` and `required_skills`.
3. Follow the loaded workflow and skill instructions, and complete the user's task in the **same session**.

## 4. Resuming Saved Resolution State

When the user asks to resume from a saved state file (such as `.agc-exp-state.json`):
1. Run `python3 <CLI_PATH> --library <CENTRAL_LIB_PATH> load --state <state_path>`.
2. If `status` is `BLOCKED` or `integrity_ok` is `false`, report the issue honestly instead of proceeding on stale assumptions.
3. If `status` is `LOADED` and `integrity_ok` is `true`, call `read_file` on the referenced `workflows` and `required_skills` paths inside `state` before continuing work.

## 5. Strict Governance Boundaries

- This experimental CLI returns advisory resolution references only; a `RESOLVED` or `LOADED` response is NEVER independent authorization or a Review `PASS`.
- Synthetic workflows in this test library are experimental fixtures and NEVER replace applicable real repository development workflows or independent review gates.
