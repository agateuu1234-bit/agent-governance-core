# Agent Governance Core (AGC) — v0.1

**An agent-agnostic governance resolution, workflow routing, and skill validation layer for existing AI agents.**

> **Core Principle:** *AGC adds governance capabilities to existing agents rather than building another agent system above them. Reuse proven capabilities; validate only the integration delta.*

---

## What AGC Core v0.1 Does

AGC Core v0.1 is a lightweight, passive, deterministic **Python >= 3.11 standard-library CLI** (`agc` / `python3 -m agc_core`) paired with a shared **Integration Skill** ([`skills/agc-integration/SKILL.md`](skills/agc-integration/SKILL.md)).

When a user interacts normally with a supported agent (such as Antigravity or OMP), the agent's lightweight workspace entry points it to the shared Integration Skill, which lets the agent:

1. **Resolve (`resolve`)** applicable workflows (`development-workflow`, pluggable `domain-workflow`s, or `default-workflow` fallback), required skills, and transitive skill dependencies (`requires`) from a trusted `catalog.json` — while ensuring `development` and `mixed` work always retain software engineering governance.
2. **Discover (`discover`)** open-ended professional skills by domain, harness compatibility, or keyword using compact metadata only (`name`, `description`, `domains`, `tags`, `requires`, `compatible_harnesses`) without flooding agent context with full `SKILL.md` bodies.
4. **Manage Central Skills (`skill ...`):** Search, inspect, install, adopt, update, roll back, uninstall, and verify centrally managed third-party skill packages (`skills-lock.json`, full-package `vercel-labs/skills` v2 `computedHash`, license & static security gates, atomic staging) without creating per-agent copies.

---

## Responsibility Boundaries & Explicit Non-Goals

| Layer | Owner | Responsibility |
|---|---|---|
| **Existing Agent / LLM** | `agy`, `omp`, etc. | Natural-language understanding, domain/risk classification, semantic skill selection, planning, execution, and delegation decisions |
| **AGC Core v0.1 (this repo)** | `agc_core` + `agc-integration` | Deterministic catalog/workflow resolution, metadata-only skill discovery, containment & hash/catalog validation, advisory snapshot persistence |
| **Existing Workflows & Skills** | `workflow-routing`, `review-routing`, `engineering-quality`, `Superpowers`, etc. | Software engineering stages, TDD, code quality checks, independent reviewer selection, and review budgets |
| **Native Harness / OS** | Harness sandboxes, tool allowlists | Runtime filesystem, shell, network, and read-only tool enforcement |

**Explicit Non-Goals (Core CLI):** AGC Core does **not** call LLM APIs, launch agents, replace orchestrators, schedule tasks, reimplement `review-routing` or review budgets, parse full YAML, or require any running background daemon or database. The optional local **AGC Studio** desktop UI (`agc_studio` / `agc-studio`, Track C candidate) reads and writes the exact same central library through `agc_core` directly without altering CLI or agent behavior when closed.

`RESOLVED`, `LOADED`, `DISCOVERED`, and `.agc/tasks/*.json` outputs are advisory resolution and integrity checks (`is_authorization_or_pass: false`) — never user authorization, OS security enforcement, or independent Review `PASS`.

---

## Quickstart

Zero external runtime dependencies (Python >= 3.11 stdlib only):

```bash
# Discover open-ended professional skills (metadata only)
python3 -m agc_core --library examples/library discover --domain video --harness agy

# Resolve a development or non-development task
python3 -m agc_core --library examples/library resolve \
  --task-json '{"task_id":"add-healthcheck","work_class":"development","domains":["development"]}' \
  --save .agc/tasks/add-healthcheck.json

# Validate saved snapshot against both SHA256 hashes and current catalog rules
python3 -m agc_core --library examples/library load \
  --state .agc/tasks/add-healthcheck.json \
  --task-id add-healthcheck
# Manage central third-party skills without per-agent copies
python3 -m agc_core --library examples/library skill list
python3 -m agc_core --library examples/library skill inspect --source <owner/repo> --skill <name>
python3 -m agc_core --library examples/library skill verify

# Optional local desktop GUI sharing the exact same central library (Track C)
python3 -m agc_studio --library examples/library --window
```

CLI exit codes:
- `0`: `RESOLVED` / `LOADED` / `DISCOVERED` / `VERIFIED` / `skill` operation succeeded
- `1`: `BLOCKED` (`AgcBlockedError` — missing catalog/asset, corrupt `skills-lock.json`, traversal/symlink escape, missing `skill_roots`, unapproved workflow/governance kind, failed license/security gate, external/unmanaged uninstall protection, I/O error, task/workspace mismatch, incompatible harness)
- `2`: `ERROR` (`INVALID_TASK_INPUT` JSON/schema error on `resolve`; `argparse` CLI usage errors also exit `2` on stderr)
- `3`: `DRIFTED` (content or full-package SHA256, version, path, or catalog-requirement mismatch on `load` or `skill verify`)

---

## Supported Harnesses (v0.1)

- **Antigravity (`agy`):** Verified via `.agents/rules/agc-entry.md` ([`examples/integrations/antigravity-rule.md`](examples/integrations/antigravity-rule.md)) and shared Integration Skill.
- **OMP (`omp`):** Verified via rules/context entry ([`examples/integrations/omp-entry.md`](examples/integrations/omp-entry.md)) and `bash` tool execution; read-only reviewers keep `--no-tools --tools read,grep,glob`.
- **Codex (`codex-cli`):** Reference-only integration template ([`examples/integrations/codex-agents-reference.md`](examples/integrations/codex-agents-reference.md)) bounded to Phase 2 empirical findings.
- **Untested / Not Yet Supported:** `Claude Code`, `OpenCode`, `Kimi Code` (no verified support claimed in v0.1).

---

## Documentation & Provenance

- **Install, Preview & Rollback Guide:** [`docs/INSTALL_AND_ROLLBACK.md`](docs/INSTALL_AND_ROLLBACK.md)
- **Central Skills Lifecycle Guide (`Track B`):** [`docs/SKILLS_LIFECYCLE.md`](docs/SKILLS_LIFECYCLE.md)
- **AGC Studio Optional Local GUI (`Track C`):** [`docs/AGC_STUDIO.md`](docs/AGC_STUDIO.md)
- **Plans & Verification Reports:** [`docs/V0_1_IMPLEMENTATION_PLAN.md`](docs/V0_1_IMPLEMENTATION_PLAN.md), [`docs/TRACK_B_IMPLEMENTATION_PLAN.md`](docs/TRACK_B_IMPLEMENTATION_PLAN.md), [`docs/VERIFICATION_TRACK_B.md`](docs/VERIFICATION_TRACK_B.md), [`docs/TRACK_C_IMPLEMENTATION_PLAN.md`](docs/TRACK_C_IMPLEMENTATION_PLAN.md), [`docs/VERIFICATION_TRACK_C.md`](docs/VERIFICATION_TRACK_C.md)
- **Roadmap & Future Tracks:** [`ROADMAP.md`](ROADMAP.md)
- **Project Status & Decision Log:** [`PROJECT_STATUS.md`](PROJECT_STATUS.md), [`DECISION_LOG.md`](DECISION_LOG.md)
- **License:** [`Apache-2.0`](LICENSE)

**Preserved Research Provenance:** Early research, prior-art audits, Phase 2 harness experiments, the preserved `WP-03` architecture checkpoint (`BLOCKED_AT_EXTENDED_CAP_8_OF_8`), and `EXP-MIN-01` / `EXP-MIN-02` empirical baselines remain archived intact on branches `phase0/init`, `phase1/prior-art`, `phase2/experiments`, `phase3/architecture`, `research/minimal-integration`, and `research/exp-min-02`.
