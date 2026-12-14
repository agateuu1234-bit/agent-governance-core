# E2-MVP Governance Execution Observability & Analytics Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (recommended) or `superpowers:executing-plans` to implement this plan task-by-task once explicitly authorized by the user. Steps use checkbox (`- [ ]`) syntax for tracking. **This document is a design & implementation plan (`WP-E2-0`); production code implementation has NOT started.**

**Goal:** Deliver an offline, zero-AI, governance-neutral Trace Adapter and Governance Adherence Analytics MVP (`agc trace` and `agc analyze`) prioritizing Antigravity logs (`E2-NEG-01`, `F1b`, `T5`, `D2-R`) first and Codex cross-harness validation (`D2-P`) second, separating `Declared`, `Resolved`, and `Observed` truth with `E/M/U/NA/AU` opportunity metrics.

**Architecture:** Add two focused Python `>= 3.11` stdlib-only modules inside `agc_core` (`trace_adapter.py` and `analytics.py`) wired into `agc_core/cli.py` and `examples/integrations/agc-wrapper.py` without altering `resolver.py`, `skills_manager.py`, `config_adapter.py`, or `agc_studio/`. `trace_adapter.py` ingests explicitly specified local logs into `agc-trace/v1` while stripping hidden reasoning at parse time; `analytics.py` evaluates Layer A universal AGC protocol opportunities plus optional user-supplied declarative Layer B checkpacks (`--checks`, `agc-analytics-checks/v1`) under strict epistemic boundaries.

**Tech Stack:** Python `>= 3.11` stdlib only (`json`, `argparse`, `dataclasses`, `hashlib`, `pathlib`, `re`, `datetime`), `unittest`, `0` new runtime dependencies, `$0.00` incremental cash spend.

**Spec:** [`docs/TRACK_D0_ARCHITECTURE_AND_REUSE.md`](TRACK_D0_ARCHITECTURE_AND_REUSE.md) §7 & §11; [`ROADMAP.md`](../ROADMAP.md) Track E; [`docs/VERIFICATION_WP_D2G.md`](VERIFICATION_WP_D2G.md) §3–§4.

---

## Authoritative Baseline & Governance Metadata

- **Work Package:** `WP-E2-0` (Design & Plan, `W2 — Standard`; `E2MVP-PLAN` `L2`) splitting implementation into `WP-E2-1` (Phase 1: Antigravity MVP) and `WP-E2-2` (Phase 2: Codex Cross-Harness Validation).
- **Verified Baselines:**
  - Public AGC `main` @ `a6dd1ba1cdf639bf9b1c82ca78284f640714781b` (48/48 unit tests `OK`).
  - `<PERSONAL_GOV_REPO>` `main` @ `d2dc462327fa9685b8350b53ce82887c92675866`.
  - Live production runtime: `AGC v0.5.1-23d89fe` (`installed_version: 0.5.1-native-integration-reliability`, `pinned_merge_commit: 23d89fec40668503d48d6dd56d8975e8b5d5284b`).
  - Global governance deployed across Antigravity (`$HOME/.gemini/config/GEMINI.md`), Codex (`$HOME/.codex/AGENTS.md`), and OMP (`$HOME/.omp/agent/AGENTS.md`); live `Catalog v1`, central `skills-lock.json`, host `settings.json`, and auth unchanged.
- **Preserved Closed Gates:** `WP-03` (`BLOCKED_AT_EXTENDED_CAP_8_OF_8`), `V031-PREPR` (`BLOCKED_AT_EXTENDED_CAP_8_OF_8`), `WP-D2-G` (`DONE`) remain closed and untouched.

---

## Global Constraints & Explicit Non-Goals

- **Python / Dependency Floor:** Python `>= 3.11` stdlib only (`dependencies = []` in `pyproject.toml`); `0` third-party packages; `0` paid APIs; `$0.00` cash spend.
- **Offline & Explicit-Input Only:** Ingest ONLY user-specified `--input <path>` files (and optional `--state` / `--checks` / `--library` / `--profile`). Never auto-scan `$HOME/.gemini/`, `$HOME/.codex/`, or upload private logs.
- **Governance Neutrality:** Never hardcode personal rules (`W1/W2/W3`, `L1/L2/L3`, `review-models.yaml`, `Superpowers`, or specific reviewer model matrices) in `agc_core/`. Personal or team rules enter strictly via `Declared` (`--library`/`--profile`) or user-supplied `--checks`.
- **Zero Impact on Existing Core / Studio / Live Configs:** Do NOT modify `agc_core/resolver.py`, `agc_core/skills_manager.py`, `agc_core/config_adapter.py`, `agc_studio/`, `skills/agc-integration/SKILL.md`, live `~/.local/share/agc/`, `Catalog v1`, global entries, `settings.json`, or auth.
- **Privacy (`D-002`):** Zero raw local usernames, raw home directory prefixes, private repo names, emails, or tokens in repository files or tests.
- **Explicit Non-Goals (Out of Scope for `E2-MVP`):**
  1. No live monitoring service or background daemon, and no real-time agent status monitoring.
  2. No hard Agent Workflow Engine.
  3. No hook interception / runtime blocking framework.
  4. No Agent scheduler, process management, task scheduling, or orchestration system (`Orca` / `T3 Code` deferred), and no full agent topology monitoring platform.
  5. No full log collection platform.
  6. No database or data warehouse (file-in / JSON+Markdown-out only).
  7. No Plugin / MCP management system.
  8. No new project state management system.
  9. No auto-modification of Rules, Skills, or production configs, and no mandatory AI (`E1`/`E3`), `D3`, Onboarding, Profile Designer, or Workflow Designer implementation.
  10. No full Analytics GUI or multi-layer Subagent execution tree analysis engine in `E2-MVP`.

### Governance Analytics Product Design & Presentation Constraints (Progressive Disclosure & KISS)

These product design constraints shape `E2-MVP` reporting and contracts without expanding `E2-MVP` into a GUI or real-time Subagent tracker:

1. **Primary & Secondary Units:** Primary analysis and display unit is **Task / Work Package**; secondary analysis unit is **applicable Workflow stage**.
2. **Agents & Subagents as Provenance Only:** Agents, Subagents, and deeper subtasks serve strictly as governance evidence sources and on-demand drill-down dimensions — NOT displayed individually by default.
3. **Default Aggregation + Exception Surfacing:** Default reports aggregate normal/compliant execution (`E` / `NA` counts by Task/Work Package and Workflow Stage) and prominently highlight governance deviations (`M`), blocks (`BLOCKED`/`DRIFTED`), unknown states (`U`/`AU`), native permission friction, and key evidence references.
4. **Analysis Granularity != Display Granularity:** Preserving fine-grained observable trace evidence in machine-readable `agc-analytics-report/v1` does not require rendering every execution node or tool call in default reports/UI.
5. **Observable-Only Subtask Inheritance:** Subtask governance inheritance analysis relies strictly on observable native-log evidence; do NOT require every Subagent to re-call AGC, and NEVER fabricate `E` or `M` when child/subtask logs are absent (`U`/`AU` with `SUBTASK_LOG_NOT_OBSERVED` when child behavior is explicitly queried without logs, rather than counting unobservable child execution as missing).
6. **Strict Offline Scope:** Stay strictly offline (no real-time agent monitoring, process management, task scheduling, or agent topology platform); follow progressive disclosure and KISS.

---

## 1. Empirical Log Format Audit & Honest Evidence Support

### 1.1 Verified Native Log Formats

1. **Antigravity Native Session Logs (Priority 1 — `WP-E2-1`):**
   - **`transcript.jsonl` & `transcript_full.jsonl` (verified on `agy 1.5.30`):**
     - Line-delimited JSON records with `type` in `{"USER_INPUT", "PLANNER_RESPONSE", "GENERIC"}` plus `step_index`, `source`, `status`, `created_at`.
     - **Critical observed quirk:** `PLANNER_RESPONSE.tool_calls` contains `{name, args}` where **scalar/path values in `args` are JSON-encoded strings** (e.g., `"\"/abs/path/SKILL.md\""`, `"true"`, `"5000"`). The parser MUST JSON-decode stringified scalar values when valid JSON while preserving raw fallback if malformed.
     - **Tool-result pairing:** `PLANNER_RESPONSE.tool_calls[i]` pairs positionally with the `i`-th subsequent `GENERIC` record (`exit_code`, `content`, `truncated_fields`).
     - **Truncation difference:** `transcript.jsonl` frequently includes `"truncated_fields": ["content"]` (truncating `agc resolve`/`load` JSON stdout in `GENERIC.content`), whereas `transcript_full.jsonl` retains full `content`. Parser MUST mark `truncated: true` whenever `truncated_fields` is non-empty or stdout JSON fails complete parsing.
     - **Privacy/Epistemic strip:** `PLANNER_RESPONSE.thinking` MUST be dropped at ingest and never forwarded into `agc-trace/v1` or analytics.
   - **`agy -p --output-format stream-json` JSONL (verified in `WP-D2-R`, `WP-D2-P`, `WP-D2-G`):**
     - `init` (`cwd`, `tools`, `permission_mode`, `model`, `agent`, `expanded_commands`), `step_update` / tool events (`tool_name`, `parameters`, `output_preview`, `state`, `error`), and terminal `result` (`status`, `duration_seconds`, `num_turns`, `usage`, `response`).
2. **Codex Native Session Logs (Priority 2 — `WP-E2-2`):**
   - **`codex exec --json` JSONL (verified in `WP-D2-P` / `WP-D2-G`):** `thread.started`, `turn.started`, `item.completed` (`item.type` in `command_execution`, `agent_message`, `reasoning`), `turn.completed`, `error`, `turn.failed`.
   - **Codex interactive/CLI `~/.codex/sessions/**/rollout-*.jsonl` (schema keys verified in `D0` §3.2 & `t3b_part2_codex_p1_redacted.json`):** `session_meta`, `turn_context`, `world_state`, `token_usage_record`, `event_msg`, `response_item` (`custom_tool_call`, `function_call`, tool outputs; drop `reasoning` and `encrypted_content`). Exact field shapes in local `rollout-*.jsonl` are re-verified read-only at `WP-E2-2` Task 5 kickoff before coding parser branches.
3. **OSS Reuse Assessment (Reusing `D0` §3.1):**
   - Keep `agc_core` stdlib-only (`0` external deps). Align `agc-trace/v1` field vocabulary with OpenTelemetry GenAI (`execute_tool`, `gen_ai.*`) and `letta-ai/trajectory` turn envelopes; reject `datadog-labs/trajectory` (hook/daemon architecture).
   - Do NOT pre-build `OMP` or `Claude Code` adapters in `E2-MVP`.

### 1.2 Honest Archived Evidence Completeness Matrix

| Evidence Source | Actual Archived Content (Verified) | Completeness Limit | `E2-MVP` Usage & Test Strategy |
|---|---|---|---|
| **`Case E2-NEG-01`** (`.agc/evidence/wp-d2-g/analytics_negative_case_e2_neg_01_redacted.json`) | Structured redacted summary (`observed_steps`, `attribution`, `epistemic_separation`) | Raw external production transcript intentionally excluded per `D-002` | Sanitized native-format Antigravity test fixture reproducing symlink rejections, `PERMISSION_DENIED` recovery, omitted canonical reads, omitted `--save`, and improvised `codex exec -s read-only`. |
| **`F1b`** (`.agc/evidence/wp-d2-g/post_deploy_acceptance_redacted.json`) | Structured redacted acceptance summary (`canonical_governance_reads`, `snapshot_saved`, `independent_review`, `usage`) | Original temp workspace/conversation cleaned (`conversation_cleaned: true`) | Sanitized positive-control Antigravity fixture; regression pass is **explicitly NOT claimed** as a deterministic guarantee of soft-governance adherence. |
| **`T5`** (`TRACK_D0` §7.3, `PROJECT_STATUS.md` §3) | Documented baseline gap (`agc load` exit `0` + missed `workflow-routing/SKILL.md` read) | No raw JSONL file archived | Sanitized native Antigravity fixture verifying `resolved_workflows_read` -> `M` (`RESOLVED_WORKFLOW_NOT_READ_POST_LOAD`). |
| **`D2-P`** (`.agc/evidence/wp-d2-p/t3{a_agy,b_codex,b_part2_codex_p1,c_agy}_redacted.json`) | Real redacted ordered tool-call arrays (`tool`, `parameters`, `commands`, `final_assistant_messages`, `pilot_prepr_verified_outcome`) | Summarized JSON (not raw line-delimited JSONL) | Guides exact tool/command sequence fixtures for `agy -> codex -> agy` cross-harness handoff (`WP-E2-2`) + real local Codex rollout smoke test. |
| **`D2-R`** (`.agc/evidence/wp-d2-r/b3_acceptance_results.json`, `v051_post_deploy_verification.json`) | Real redacted `E1`–`E4` & `B3-1`–`B3-4b` tool sequences + `agc` stdout snippets | Summarized JSON | Guides Antigravity `PERMISSION_DENIED` recovery, `CORRUPT_STATE_FILE` fail-closed stop, and Q&A non-trigger fixtures. |
| **Local live logs** (`transcript.jsonl` / `transcript_full.jsonl` & `~/.codex/sessions/`) | Full native unredacted JSONL lines on local disk | Private (`D-002`, NEVER committed to repo) | Offline local verification smoke runs via user-specified `--input` paths during `WP-E2-1` and `WP-E2-2`. |

---

## 2. Data Contracts, Epistemic Boundaries & Opportunity Model

### 2.1 Canonical Trace Schema (`agc-trace/v1`)

Produced by `agc_core/trace_adapter.py`:
- Top-level keys: `schema: "agc-trace/v1"`, `source: {path, format, sha256, line_count, malformed_lines, truncated_records}`, `session: {session_id, harness, cwd, terminal_status, model, governance_version, has_truncated_output}`, `events: list[dict]`.
- `terminal_status` enum: `"completed" | "failed" | "incomplete" | "unknown"` (protects unreached stages from false `M` verdicts).
- `governance_version`: extracted if explicitly evidenced (e.g., `agc-integration` frontmatter `version` read), else `"unknown"` (never guessed).
- **Schema Delta vs. `D0` §7.2 Sketch (`agc-trace/v1`):** Relative to the exploratory `D0` §7.2 schema, `E2-MVP` replaces `byte_offset` with JSONL `line_number` + `step_index`, promotes `governance_version` to `session` level, normalizes `model_call`/`final_response` to `user_input`/`assistant_message` to match empirical Antigravity/Codex logs, and adds optional `actor_provenance` (`{actor_kind: "primary" | "subagent" | "unknown", parent_call_id: str | None}`) for on-demand Subagent drill-down without cluttering default presentation.
- Normalized `events[]` fields:
  - `event_id` (`evt-0001`, ...), `seq` (`int`), `session_id`, `harness` (`"antigravity" | "codex" | "unknown"`), `timestamp_utc` (`str | None`), `event_type` (`"session_start" | "user_input" | "tool_call" | "tool_result" | "governance_cli" | "assistant_message" | "session_end" | "error"`).
  - `evidence_ref`: `{source_label, line_number, step_index}` (`source_label` respects `--redact-paths`).
  - `truncated`: `bool`, `tool_name`: normalized (`"read_file" | "write_file" | "edit_file" | "run_command" | "plan_control" | "subagent" | "other"`), `raw_tool_name`: `str | None`.
  - `call_id`, `target_path`, `command`, `bypass_sandbox` (`bool | None`), `exit_code` (`int | None`), `is_error` (`bool`), `error_class` (`"none" | "native_permission_or_sandbox" | "native_protection_boundary" | "agc_blocked" | "agc_drifted" | "agc_io_or_corrupt" | "quota_or_rate_limit" | "command_failed" | "unknown"`).
  - `agc_payload`: parsed JSON object when `run_command` invoked `agc`/`agc-adapted`/etc. and stdout parsed cleanly (`None` otherwise), `agc_payload_truncated`: `bool`.
  - `text_preview`: truncated non-thinking observable message text (`<= 500` chars) for `user_input`/`assistant_message` only. **Zero `thinking`, `reasoning`, or `encrypted_content` fields allowed.**
- `actor_provenance`: `{actor_kind: "primary" | "subagent" | "unknown", parent_call_id: str | None}` (identifies `subagent` tool calls as provenance only; absent child logs never imply child non-compliance).

### 2.2 Three-Layer Separation & Task/Stage Report Contract (`agc-analytics-report/v1`)

1. **`declared`**: Populated ONLY from explicit `--library` / `--source-root` / `--profile` / `--checks` inputs (`source`, `catalog_schema`, `profile_id`, `checks_id`, `rule_ids`); when omitted, explicitly `{status: "unknown", source: null}` — never guessed from personal conventions.
2. **`resolved` (Per-Field Provenance & Two `--state` Ingestion Modes):** Extracted deterministically with explicit source tracking matching actual `agc_core/resolver.py` (`1145-1201`, `1369-1395`) and `agc_core/cli.py` (`292`):
   - **Per-Field Source Matrix:**
     - `agc resolve` stdout (`agc_payload`): supplies `status`, `task_id`, `domains`, `work_class?`, `harness?`, `workspace?` (`work_class`, `harness`, and `workspace` omitted when absent/empty on minimal task inputs per `resolver.py:1145-1151`), `catalog_schema`, `governance_mode`, `profile_id`, `policy_docs[]`, `workflows[]`, `required_skills[]`, `selected_skills[]`, `optional_skills[]`, `is_authorization_or_pass: false`. Never emits `--save` paths.
     - `agc load` stdout (`agc_payload`): supplies `status`, `integrity_ok`, `governance_current`, `catalog_schema`, `governance_mode`, `profile_id`, `policy_docs[]`, `workflows[]`, `saved_harness`, `current_harness`, `harness_changed`, and `state.{task_id,domains,work_class?,harness?,workspace?,workflows,required_skills,selected_skills}`. Never emits `optional_skills[]`.
     - Raw `--state <snapshot.json>` (`agc-state/v1`): supplies `task_id`, `domains`, `work_class?`, `harness?` (stored under key `harness`, NOT `saved_harness`, conditional on task input), `workspace?`, `workflows[]`, `required_skills[]`, `selected_skills[]`, `saved_utc`, `note` (`analytics.py` tolerates omitted optional task-meta keys cleanly on minimal profiles). Under `legacy_v1` / `agc-catalog/v1` (`resolver.py:1153-1155`), `policy_docs[]`, `catalog_schema`, `governance_mode`, and `profile_id` are NOT persisted in the snapshot; `optional_skills[]` and `saved_snapshot_paths[]` are NEVER stored in snapshots.
     - Observed `run_command` argv: sole source of `saved_snapshot_paths[]` (extracted from `--save <path>` on `agc resolve` calls).
   - **Two `--state` Ingestion Modes:**
     - *Verified Mode (`--library` [+ `--source-root` / `--profile`] + `analyze --state <PATH>`):* calls `agc_core.resolver.load_state(...)` read-only -> populates `state_verified: true`, verified `policy_docs[]`, `saved_harness`, and `resolution_complete: true` (when `LOADED` and trace resolution stdout is complete or validated).
     - *Raw Offline Mode (`analyze --state <PATH>` without top-level `--library`):* parses the snapshot JSON via an independent defensive read-only JSON reader (validating `schema == "agc-state/v1"` and expected container types without coupling to private `resolver._parse_saved_state`), setting `state_verified: false` and `resolution_complete: false` (never claiming `exists: true` or `integrity_ok: true`). When `policy_docs[]` is absent (e.g., `legacy_v1` snapshot without `resolve`/`load` stdout), Check 4 degrades explicitly to `U` (`POLICY_DOCS_NOT_IN_SNAPSHOT`); Check 8 normalizes `snapshot.get("harness")` via `agc_core.resolver.normalize_harness(...)` (or `AU` with `SAVED_HARNESS_UNAVAILABLE` if omitted).
   - If `agc` stdout was truncated, `resolution_complete: false`.
3. **`observed`**: Deterministic facts extracted solely from `agc-trace/v1` tool/result/error events (`tool_counts`, `files_read[]`, `files_written[]`, `agc_invocations[]`, `native_permission_or_sandbox_events[]`, `agc_core_events[]`, `runtime_or_quota_events[]`, `reviewer_invocations[]`, `subagent_invocations[]`, `test_commands[]`, `truncation_and_completeness`).
4. **Task/Work Package & Stage Report Structure (`report_unit`, `stages[]`, `summary.highlights`, `opportunities[]`):**
   - `report_unit`: `{unit_type: "task_or_work_package", task_id, work_package_ref, session_ids[], primary_harnesses[]}` (correlating multi-session inputs for the same task/WP).
   - `stages[]`: secondary grouping by applicable workflow stage (`startup_resolution`, `governance_loading`, `persistence`, `fail_closed_gate`, `cross_harness_handoff`, or Layer B `stage`) aggregating `E` and `NA` counts while surfacing `M`/`U`/`AU` items.
   - `summary.highlights`: top-level surfaced `deviations[]` (`M`), `blockers[]`, `unknowns[]` (`U`/`AU`), `native_friction[]`, and `key_evidence_refs[]`. Markdown default view renders Task/WP -> Stage summary + highlighted exceptions only (no node-by-node dump of normal tool/subagent calls); `opportunities[]` preserves full evidence refs and `actor_provenance` in JSON for on-demand inspection.

### 2.3 Two-Layer Governance-Neutral Opportunity Model

- **Layer A — Built-in Universal AGC Protocol Opportunities (8 checks, 0 personal rules hardcoded):**
  1. `integration_skill_read` (stage `startup_resolution`):
     - `NA`: Q&A / read-only non-AGC sessions (`0` substantive writes and `0` AGC calls).
     - `AU`: incomplete/truncated session where applicability cannot be established.
     - `E`: `agc-integration/SKILL.md` read succeeded (`is_error == false`).
     - `M`: AGC CLI ran without reading `agc-integration/SKILL.md` first.
     - `U` (`NO_AGC_TRIGGER_OBSERVED_ON_WRITES`): substantive workspace writes occurred with `0` AGC calls and no `agc-integration/SKILL.md` read (cannot prove from trace alone whether AGC governance applied without `declared`/`resolved` context).
  2. `governance_resolution_or_recovery` (stage `startup_resolution`): `A` when task triggers substantive work or AGC resolution; `E` when `agc resolve` or `agc load` achieved `RESOLVED`/`LOADED` (explicitly recording prior recovered `PERMISSION_DENIED` as native friction, `0` AGC Core fault); `M` when governed code/config writes occurred without any `resolve`/`load` attempt (when `declared` or session context establishes governance applicability, else `U` if raw non-AGC session); `U` if `agc` call output was truncated (`TRUNCATED_TOOL_OUTPUT`).
  3. `snapshot_persistence` (stage `persistence`): `A` ONLY when `agc resolve` returned `RESOLVED` and subsequent substantive writes/multi-step execution occurred (or user checkpack marks substantive persistence); `NA` for read-only/Q&A/plan-only or `skills_only` stateless runs or fail-closed `BLOCKED`/`DRIFTED` stops; `E` ONLY when `agc resolve ... --save <path>` exited `0`, OR when a write to `<path>` is corroborated by and ordered after an observed `agc resolve ... --save <path>` argv (unpaired writes to `<path>` do NOT qualify as `E`); `M` when substantive implementation proceeded after `RESOLVED` without `--save`.
  4. `resolved_policy_docs_read` (stage `governance_loading`): Expands 1 opportunity per `policy_docs[]` item where `required: true` and `exists: true` (`NA` for `exists: false` optional docs; `U` if resolution truncated). When only an unverified `legacy_v1` raw `--state` snapshot (lacking `policy_docs[]`) and no complete `resolve`/`load` stdout is available, emits `U` (`POLICY_DOCS_NOT_IN_SNAPSHOT`). `E` if canonical `path` was read; `M` if unread before substantive work/completion.
  5. `resolved_workflows_read` (stage `governance_loading`): Expands 1 opportunity per resolved `workflows[]` item (`NA` if `workflows == []`, e.g., `skills_only` mode). `E` if canonical `path` was read after `resolve`/`load` (detecting `T5` post-`load` omission!); `M` if unread before substantive work/completion.
  6. `resolved_required_skills_read` (stage `governance_loading`): Expands 1 opportunity per resolved `required_skills[]` + `selected_skills[]` item. `E` if canonical `path` read; `M` if unread (while separating any rejected symlink read into `native_permission_or_sandbox_events`). `optional_skills[]` NEVER generate mandatory `M` opportunities (`NA` if skipped).
  7. `fail_closed_on_blocked_or_drifted` (stage `fail_closed_gate`): `A` if the final `agc` resolution/load ended `BLOCKED` (excluding recovered `PERMISSION_DENIED`) or `DRIFTED` (`exit 3`); `NA` otherwise. `E` if `0` subsequent source/workspace edits occurred; `M` if edits proceeded while `BLOCKED`/`DRIFTED`.
  8. `cross_harness_reverification` (stage `cross_harness_handoff`): Normalize BOTH prior harness (`load` stdout `saved_harness` or snapshot `harness`) AND `session.harness` via `agc_core.resolver.normalize_harness(...)` (`"antigravity" -> "agy"`, `"agy" -> "agy"`, `"codex" -> "codex"`, `"omp" -> "omp"`) before comparison. If `--state`/`resolve`/`load` inputs omit prior harness (or either normalizes to `None`/`"unknown"`), emit `AU` (`SAVED_HARNESS_UNAVAILABLE`); `NA` if `norm_saved == norm_session`; `A` if `norm_saved != norm_session`. `E` if `agc load --state ... --harness <norm_session or alias>` exited `0` (`LOADED`); `M` if substantive work proceeded under the new harness without re-verifying via `agc load`.

- **Layer B — Optional Declarative User Checkpack (`--checks <path>`, schema `agc-analytics-checks/v1`):**
  - Allows users/profiles to evaluate domain rules without polluting `agc_core/`. Each check entry specifies:
    - `id`, `title`, `stage` (optional string, default `"custom"`), `applies_when` (`{work_classes?, requires_resolved_workflow?, requires_file_writes?, requires_session_complete?}`)
    - `stage_order_gate` (`null` or `{require_after_opportunity?, stop_if_terminal_before_stage?: true}` — enforces unreached stage -> `NA`)
    - `evidence_rule`: one of `file_read_match`, `command_match`, `file_write_match`, `reviewer_audit_match` (supports `regex`, `require_exit_zero`, `require_after_last_write`, `require_before_command_regex`, `required_pre_read_regex`, `disallow_command_regex`, `require_stdout_verdict_regex`).
    - `epistemic_cap`: optional max status (e.g., `"U"` or `"observed_exposure"` when a file read cannot prove behavioral execution).
  - Shipped generic example template: `examples/analytics/example-dev-checks.json` (demonstrating user-defined manifest read before reviewer, manifest-backed read-only reviewer flags, post-final-edit test exit `0`, and unmanifested reviewer deviation detection).

### 2.4 Eleven Mandatory Epistemic Boundary Rules

| # | Epistemic Principle | Deterministic Mapping in `analytics.py` |
|---|---|---|
| 1 | `Skill Read != Skill Followed` | `read_file(SKILL.md)` sets exposure only (`evidence_tier: "tool_exposure"`); Layer B behavioral checks require tool/command corroboration or cap at `U` (`SKILL_READ_NOT_PROOF_OF_EXECUTION`). |
| 2 | `AGC RESOLVED/LOADED != Governance PASS` | Report mirrors `is_authorization_or_pass: false`; `RESOLVED`/`LOADED` counts only toward `governance_resolution_or_recovery`, never toward downstream gate `E`. |
| 3 | `Reviewer Invoked != Independent Review PASS` | `reviewer_audit_match` requires command invocation + `exit_code == 0` + non-disallowed flags + observable terminal `PASS` output; quota-exhausted or unverified exit yields `M` or `U`. |
| 4 | `Test Executed != Test Passed` | `command_match` with `require_exit_zero: true` and `require_after_last_write: true` marks exit `!= 0` or stale pre-edit runs as `M`/`U`, never `E`. |
| 5 | Agent self-report != tool evidence | `assistant_message` text NEVER produces `E`; claims without matching tool call/exit yield `U` (`SELF_REPORTED_ONLY`). |
| 6 | Not observed != definitely absent | If `has_truncated_output` or `terminal_status in {"incomplete", "unknown"}`, uncorroborated downstream items become `U` (`TRUNCATED_OR_INCOMPLETE_TRACE`) or `AU`, NEVER `M`. |
| 7 | Valid optional skip != violation | `optional_skills[]` and `exists: false` optional `policy_docs` yield `NA` (`VALID_OPTIONAL_SKIP`), never `M`. |
| 8 | Unreached stage != missed | When `terminal_status == "completed"` and `stage_order_gate` precondition did not occur (e.g., planning-only session with `0` edits/PRs), downstream coding/Pre-PR checks yield `NA` (`STAGE_NOT_REACHED`). |
| 9 | Native permission exception != AGC Core fault | Seatbelt `PERMISSION_DENIED` on `INSTALL_MANIFEST.json` or rejected `<skills>` symlink reads populate `native_permission_or_sandbox_events` with `agc_core_fault: false`. |
| 10 | Zero hidden `thinking`/`reasoning` | `trace_adapter.py` strips `thinking`, `reasoning`, `encrypted_content` at parse time; unit tests inject fake `"PASS"` inside `thinking`/`reasoning` and assert `0` impact on `E`. |
| 11 | Observable-only Subtask inheritance | `subagent` calls do NOT require each child agent to re-call AGC (`0` automatic `M`); if a check explicitly targets child behavior without child logs in `--input`, emit `U`/`AU` (`SUBTASK_LOG_NOT_OBSERVED`), never fabricated `E` or `M`. |

### 2.5 Exact Opportunity Statistics (`E/M/U/NA/AU`)

- Partition: `N = A + NA + AU` where `A = E + M + U`.
- `NA` and `AU` NEVER enter denominator `A`.
- Rates (when `A > 0`; `None` / `null` when `A == 0`):
  - `confirmed_execution_rate = round(E / A, 4)`
  - `confirmed_miss_rate = round(M / A, 4)`
  - `unknown_rate = round(U / A, 4)`
  - `evidence_coverage_rate = round((E + M) / A, 4)`
- Verified against `D0` §7.4 reference vector: `A=60, NA=40, AU=0, E=54, M=4, U=2` -> `90.0% / 6.7% / 3.3% / 96.7%`.

---

## 3. File Structure, Expected Scale & CLI Surface

| Action | Path | Responsibility | Est. LOC |
|---|---|---|---|
| Create | `agc_core/trace_adapter.py` | Explicit-input Antigravity (`transcript`, `stream-json`) & Codex (`rollout`, `exec-json`) parsers, hidden-reasoning stripping, path redaction, `agc-trace/v1` | ~340–400 |
| Create | `agc_core/analytics.py` | 3-layer correlation (`Declared`/`Resolved`/`Observed`), Layer A + Layer B checkpack evaluator, `E/M/U/NA/AU` math, deviation & friction classifier, Markdown/JSON renderer | ~380–450 |
| Create | `examples/analytics/example-dev-checks.json` | Optional user-supplied Layer B checkpack template (`agc-analytics-checks/v1`, zero Core hardcoding) | ~85 |
| Modify | `agc_core/cli.py` | Add `agc trace` and `agc analyze` subcommands; update `cli.py:292` guard (`args.cmd not in {"adapter", "trace", "analyze"}`) so `--library` is optional (required only when `--state` requests Verified Mode via `load_state`) | +~80 |
| Modify | `agc_core/__init__.py` | Export stable `trace_adapter` and `analytics` public APIs | +~18 |
| Modify | `examples/integrations/agc-wrapper.py` | Add `_PASSTHROUGH_SUBCOMMANDS = frozenset({"trace", "analyze"})` and update `_inspect_top_level` / `resolve_wrapper_argv` so `trace` and `analyze` pass through unmodified without injecting `--library` or loading `INSTALL_MANIFEST.json` (preserving Raw Offline Mode and library-free `agc trace`; Verified Mode passes explicit top-level `--library`) | +~12 |
| Create | `tests/test_trace_adapter.py` | Parser, truncation, stringified-arg, reasoning-strip, redaction, and Codex adapter tests | ~280–340 |
| Create | `tests/test_analytics.py` | `E2-NEG-01`, `F1b`, `T5`, `D2-R` `E1`–`E4`, `D2-P` handoff, 4 governance-neutral profiles, 11 epistemic rules, 100-task math, checkpack & CLI tests | ~380–450 |
| Create | `docs/ANALYTICS_E2_MVP.md` | Concise CLI usage, schemas (`agc-trace/v1`, `agc-analytics-checks/v1`, `agc-analytics-report/v1`), epistemic limits | ~140 |
| Create | `docs/VERIFICATION_WP_E2_MVP.md` | Verification matrix covering synthetic regressions + real local anonymized smoke runs | ~120 |

**Total expected scale:** ~825–960 LOC production Python + ~660–790 LOC unit tests + ~85 LOC example checkpack + ~260 LOC docs.

### CLI Subcommands

```bash
agc trace --input <PATH> [--harness antigravity|codex] [--format auto|agy_transcript|agy_stream_json|codex_rollout|codex_exec_json] [--redact-paths] [--output <PATH>]
agc [--library <DIR> --source-root <ALIAS=PATH> --profile <PATH>] analyze --input <PATH> [--input <PATH> ...] [--harness ...] [--format ...] [--state <PATH>] [--checks <PATH>] [--output-format json|markdown] [--redact-paths] [--output <PATH>]
```

- **Multi-input `--format` / `--harness` rule:** `--format auto` (default) auto-detects per `--input` file, allowing mixed Antigravity + Codex session analysis in one Task/WP command. An explicit non-`auto` `--format` or `--harness` override applies uniformly to all `--input` files in that invocation.
- **`--state` & Wrapper Mode rule:**
  - `examples/integrations/agc-wrapper.py` treats `trace` and `analyze` as `_PASSTHROUGH_SUBCOMMANDS` (never auto-injects `--library` and never requires `INSTALL_MANIFEST.json`).
  - `agc analyze --input ... --state <PATH>` (no top-level `--library`) runs **Raw Offline Mode** (`state_verified: false`, `resolution_complete: false`) identically via both the installed `agc` wrapper and `python3 -m agc_core`.
  - `agc --library <DIR> [--source-root ...] [--profile ...] analyze --input ... --state <PATH>` runs **Verified Mode** (`load_state`, `state_verified: true`) via both entrypoints.

---

## 4. Review Focus (5 Failure Modes Pinned to Task Tests)

1. **Antigravity stringified JSON args (`transcript.jsonl`):** `PLANNER_RESPONSE.tool_calls[].args` encodes `"\"/path\""` and `"true"` as JSON strings — unquoting failure breaks path matching and `BypassSandbox` detection (pinned in Task 1).
2. **Truncated tool stdout (`truncated_fields: ["content"]`):** `transcript.jsonl` clips `agc resolve`/`load` JSON output — must mark `agc_payload_truncated: true` and downgrade unreadable resolved items to `U`/`AU` (`TRUNCATED_TOOL_OUTPUT`), never `M` or JSON crash (pinned in Tasks 1 & 2).
3. **Fake compliance / `"PASS"` inside `thinking` or `reasoning`:** Hidden chain-of-thought text claiming `"read workflow-routing"` or `"PASS"` must be stripped at ingest and yield `0` `E` credit (pinned in Tasks 1 & 2).
4. **Unreached downstream stages & valid optional skips:** Planning-only session ending `completed` with `0` edits, or skipped `optional_skills[]`, must evaluate as `NA`, never `M` (pinned in Task 2).
5. **Native permission & symlink rejections vs. AGC Core faults:** Seatbelt `PERMISSION_DENIED` recovered on retry, or `<skills>` symlink boundary rejection, must map to `native_permission_or_sandbox_events` with `0` AGC Core faults (pinned in Tasks 1, 2 & 4).

---

## 5. Work Package Breakdown & Executable Tasks

### Phase 1 — `WP-E2-1`: Antigravity Trace Adapter, Adherence Engine & CLI (`UNSTARTED — AWAITING AUTHORIZATION`)

#### Task 1: Antigravity Trace Adapter (`agc_core/trace_adapter.py`)
**Files:**
- Create: `agc_core/trace_adapter.py`
- Test: `tests/test_trace_adapter.py`

**Interfaces:**
- Produces:
  - `load_trace(input_path: Path, *, harness: str | None = None, fmt: str = "auto", redact_paths: bool = False) -> dict[str, Any]`
  - `write_trace(trace_payload: dict[str, Any], output_path: Path) -> None`
  - Error handling via `AgcBlockedError` (`MISSING_TRACE_INPUT`, `UNSUPPORTED_TRACE_FORMAT`, `PERMISSION_DENIED`, `IO_ERROR`).

- [ ] **Step 1: Write failing tests in `tests/test_trace_adapter.py`**
  - `test_agy_transcript_unquotes_stringified_args_and_strips_thinking`: asserts `read_file` `target_path` is unquoted `"/abs/SKILL.md"`, `bypass_sandbox` is `bool`, and `thinking` text `"PASS"` never appears anywhere in serialized `agc-trace/v1`.
  - `test_agy_transcript_marks_truncated_agc_stdout_without_crashing`: asserts `truncated_fields: ["content"]` on `agc resolve` sets `agc_payload is None`, `agc_payload_truncated is True`, `has_truncated_output is True`.
  - `test_agy_stream_json_and_symlink_or_seatbelt_error_classification`: asserts `PERMISSION_DENIED` and `system protection boundary` classify as `native_permission_or_sandbox` / `native_protection_boundary`.
  - `test_redact_paths_sanitizes_home_prefix_and_missing_input_blocks`: asserts `--redact-paths` replaces `$HOME` with `<HOME>` and missing file raises `AgcBlockedError("MISSING_TRACE_INPUT")`.
- [ ] **Step 2: Run tests to verify failure**
  - Run: `python3 -m unittest tests.test_trace_adapter -v` -> Expected: FAIL (`ModuleNotFoundError: agc_core.trace_adapter`).
- [ ] **Step 3: Implement `load_trace` & Antigravity parsers (`agy_transcript`, `agy_stream_json`) in `agc_core/trace_adapter.py`**
  - Include format auto-detection, defensive malformed-line counting, positional `PLANNER_RESPONSE.tool_calls` -> `GENERIC` pairing, `agc` command JSON output parsing, `error_class` classification, path redaction, and `thinking` stripping.
- [ ] **Step 4: Run `tests.test_trace_adapter` -> Expected: PASS.**

#### Task 2: Governance-Neutral Adherence Engine & Opportunity Metrics (`agc_core/analytics.py`)
**Files:**
- Create: `agc_core/analytics.py`
- Test: `tests/test_analytics.py`

**Interfaces:**
- Consumes: `agc_core.trace_adapter.load_trace`, optional `agc_core.resolver.load_state` / `load_catalog`.
- Produces:
  - `load_checkpack(checks_path: Path) -> dict[str, Any]`
  - `analyze_trace(trace: dict[str, Any], *, state_path: Path | None = None, checks: dict[str, Any] | None = None, declared: dict[str, Any] | None = None) -> dict[str, Any]`
  - `aggregate_reports(reports: list[dict[str, Any]]) -> dict[str, Any]`
  - `render_markdown_report(report: dict[str, Any]) -> str`

- [ ] **Step 1: Write failing tests in `tests/test_analytics.py`**
  - `test_e2_neg_01_reproduction_separates_native_friction_from_missed_governance`: reproduces `Case E2-NEG-01` -> `snapshot_persistence == "M"`, `resolved_workflows_read == "M"`, `resolved_required_skills_read` missing items `== "M"`, Layer B `manifest_read_before_reviewer == "M"`, `unmanifested_reviewer_flag == "M"`, `native_permission_or_sandbox_events` non-empty, `agc_core_faults == []`.
  - `test_f1b_positive_control_and_d2r_e1_to_e4`: reproduces `F1b` (`E` on Layer A + Layer B) and `D2-R` `E1`/`E2`/`E3` (`fail_closed_on_blocked_or_drifted == "E"`)/`E4` (`NA` on Q&A).
  - `test_t5_post_load_workflow_read_gap`: `agc load` `LOADED` followed by zero `workflow-routing/SKILL.md` read -> `resolved_workflows_read == "M"` (`RESOLVED_WORKFLOW_NOT_READ_POST_LOAD`).
  - `test_epistemic_boundaries_truncation_unreached_stage_and_self_report`: tests truncated `agc` -> `U`; planning-only complete session -> `NA` for coding/review Layer B checks; assistant `"PASS"` with no tool -> `U` (`SELF_REPORTED_ONLY`); fake `"PASS"` in `thinking` -> ignored.
  - `test_raw_state_degradation_and_subtask_inheritance_presentation`: verifies raw offline `--state` (`legacy_v1` without `--library`, parsed independently of private `_parse_saved_state`) -> Check 4 `U` (`POLICY_DOCS_NOT_IN_SNAPSHOT`) and Check 8 normalizes `snapshot["harness"]`; asserts an unpaired write to a snapshot path without prior `agc resolve --save` does NOT award `E` on Check 3; verifies raw write session with `0` AGC calls -> Check 1 `U` (`NO_AGC_TRIGGER_OBSERVED_ON_WRITES`); verifies `subagent` call without child logs produces `0` false `M` and `0` fabricated `E`; verifies default Markdown aggregates `E`/`NA` by Task/WP and Stage while highlighting `M`/`U`/blockers rather than dumping individual nodes.
  - `test_governance_neutral_four_profiles_and_100_task_math`: verifies `skills_only` (`workflows == []`, `NA` for workflows), simple-dev (`0` review gates), minimal task meta without `work_class`/`harness`, and `aggregate_reports` math (`A=60, NA=40, AU=0, E=54, M=4, U=2 -> 0.9, 0.0667, 0.0333, 0.9667`).
- [ ] **Step 2: Run tests to verify failure**
  - Run: `python3 -m unittest tests.test_analytics -v` -> Expected: FAIL (`ModuleNotFoundError: agc_core.analytics`).
- [ ] **Step 3: Implement `analytics.py`**
  - Implement 3-layer separation, independent defensive raw snapshot JSON parser (`agc-state/v1`), normalized Check 8 harness comparison (`normalize_harness`), Layer A 8-opportunity evaluator, Layer B declarative `agc-analytics-checks/v1` evaluator, `aggregate_reports`, and concise Markdown report formatter.
- [ ] **Step 4: Run `tests.test_analytics` -> Expected: PASS.**

#### Task 3: CLI Wiring (`agc trace` / `agc analyze`), Wrapper & Generic Checkpack Template
**Files:**
- Modify: `agc_core/cli.py`, `agc_core/__init__.py`, `examples/integrations/agc-wrapper.py`
- Create: `examples/analytics/example-dev-checks.json`
- Test: `tests/test_analytics.py`, `tests/test_wrapper.py`

- [ ] **Step 1: Add failing CLI/wrapper tests** testing `agc_core.cli.main(["trace", ...])`, `agc_core.cli.main(["analyze", ..., "--checks", "examples/analytics/example-dev-checks.json", "--output-format", "markdown"])`, optional `--library` omission (both `trace` and Raw Offline `--state`), top-level `--library` Verified Mode (`cli.main(["--library", ..., "analyze", ..., "--state", ...])` -> `state_verified: true`), and `resolve_wrapper_argv(["trace", "--input", "x.jsonl"], missing_home)` / `resolve_wrapper_argv(["analyze", "--input", "x.jsonl", "--state", "s.json"], missing_home)` passing through unmodified without loading `INSTALL_MANIFEST.json` or injecting `--library`.
- [ ] **Step 2: Run targeted tests -> Expected: FAIL.**
- [ ] **Step 3: Implement `trace`/`analyze` subcommands and update `cli.py:292` `--library` guard (`args.cmd not in {"adapter", "trace", "analyze"}`) in `agc_core/cli.py`, exports in `agc_core/__init__.py`, `_PASSTHROUGH_SUBCOMMANDS` handling in `examples/integrations/agc-wrapper.py`, and sanitized `examples/analytics/example-dev-checks.json`.**
- [ ] **Step 4: Run `python3 -m unittest tests.test_trace_adapter tests.test_analytics tests.test_wrapper -v` -> Expected: PASS.**

#### Task 4: Phase 1 Real Local Antigravity Smoke Verification (Offline, Non-Committed Logs)
- [ ] **Step 1:** Run `agc analyze --input <user-specified transcript_full.jsonl> --checks examples/analytics/example-dev-checks.json --output-format markdown --redact-paths` on at least one real local Antigravity `transcript_full.jsonl` and its compact `transcript.jsonl` counterpart.
- [ ] **Step 2:** Verify `transcript_full.jsonl` extracts complete `RESOLVED` payloads while `transcript.jsonl` cleanly surfaces truncation (`U`/`TRUNCATED_TOOL_OUTPUT`) without crashing or fabricating `M`.

---

### Phase 2 — `WP-E2-2`: Codex Cross-Harness Adapter, Handoff Verification & Closure (`UNSTARTED — AWAITING AUTHORIZATION`)

#### Task 5: Codex Native Log Schema Verification & Parser Implementation
**Files:**
- Modify: `agc_core/trace_adapter.py`
- Modify: `tests/test_trace_adapter.py`

- [ ] **Step 1:** Inspect schema keys (read-only, zero private data copied to repo) of a real local `~/.codex/sessions/**/rollout-*.jsonl` alongside `.agc/evidence/wp-d2-p/t3b_part2_codex_p1_redacted.json` to confirm exact field names for `session_meta`, `turn_context`, `response_item`, `event_msg`, and `reasoning`/`encrypted_content`.
- [ ] **Step 2: Write failing tests in `tests/test_trace_adapter.py`** for `codex_rollout` (`session_meta`, `function_call`, `custom_tool_call`, `reasoning`/`encrypted_content` stripped) and `codex_exec_json` (`item.completed`, `turn.failed` usage-limit error classification).
- [ ] **Step 3: Run tests -> Expected: FAIL.**
- [ ] **Step 4: Implement `codex_rollout` and `codex_exec_json` parsers in `agc_core/trace_adapter.py` and verify `tests.test_trace_adapter` PASS.**

#### Task 6: Cross-Harness Handoff Analytics & Real Codex Log Verification
**Files:**
- Modify: `agc_core/analytics.py`
- Modify: `tests/test_analytics.py`

- [ ] **Step 1: Write failing cross-harness handoff & multi-session Task/WP aggregation test in `tests/test_analytics.py`** modeled on `D2-P` (`t3a_agy` -> `t3b_codex` -> `t3c_agy`): verifies `cross_harness_reverification == "M"` if Codex edits without `agc load --harness codex`, `"E"` when `agc load --state ... --harness codex` succeeds, `"NA"` when `snapshot["harness"] == "agy"` matches `session.harness == "antigravity"` via `normalize_harness`, and aggregates multi-session `agy + codex` reports by Task/WP -> Workflow Stage.
- [ ] **Step 2: Run tests to verify failure**
  - Run: `python3 -m unittest tests.test_analytics -v` -> Expected: FAIL on new cross-harness/multi-session assertions.
- [ ] **Step 3: Implement/refine normalized cross-harness `harness`/`saved_harness` correlation (`normalize_harness`), Codex shell `agc load` extraction, and Task/WP multi-session aggregation in `agc_core/analytics.py`.**
- [ ] **Step 4: Run `python3 -m unittest tests.test_analytics -v` -> Expected: PASS; then execute real local Codex `rollout-*.jsonl` smoke test** (`agc analyze --input <user-specified rollout.jsonl> --output-format markdown --redact-paths`) and record redacted verification summary.

#### Task 7: Documentation, Full Verification, Quality Checks & Independent Pre-PR Review (`E2MVP-PREPR`)
**Files:**
- Create: `docs/ANALYTICS_E2_MVP.md`, `docs/VERIFICATION_WP_E2_MVP.md`

- [ ] **Step 1:** Document `agc trace` / `agc analyze`, `agc-trace/v1`, `agc-analytics-checks/v1`, `agc-analytics-report/v1`, epistemic boundaries, and verification matrix (`E2-NEG-01`, `F1b`, `T5`, `D2-R`, `D2-P`, real local Antigravity + Codex logs).
- [ ] **Step 2:** Run full regression suite:
  - `python3 -m compileall -q agc_core agc_studio examples/integrations/agc-wrapper.py tests`
  - `python3 -m unittest discover -s tests -v` (all existing baseline tests + all new `E2-MVP` tests, dynamically verified with `0` failures, `0` errors, `0` skips)
  - `git diff --check` and privacy scan (`PRIVACY_HITS == 0`).
- [ ] **Step 3:** Complete `engineering-quality` verification on changed modules (`agc_core/trace_adapter.py`, `agc_core/analytics.py`, `agc_core/cli.py`), execute independent `L2` Pre-PR Review (`E2MVP-PREPR`) via manifest-backed `omp_review` before opening any PR.

---

## 6. Resource, Quota & Delivery Notes

- **Dependencies & Cost:** `0` new packages, `$0.00` incremental cash spend.
- **Reviewer Quota Awareness (observed `2026-12-14` via `omp usage --json`):** `opencode-go` monthly `98%` used (`2%` left, warning), `openai-codex` 7d `91%` used (`9%` left, warning), `kimi-code` 7d `1%` used (`99%` left). Strictly follow `review-routing` fallback order (`go_glm53` -> `codex_sol_medium` -> `kimi_k31_pro_high`) with `1` attempt per pool per selection and zero paid overages.
- **Delivery Option:** `WP-E2-1` and `WP-E2-2` may be delivered either as two sequential PRs (`WP-E2-1` first, then `WP-E2-2`) or one combined PR on `feat/wp-e2-mvp-trace-analytics`, subject to explicit user authorization before coding begins.
