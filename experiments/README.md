# AGC Phase 2 Reproducible Experiments (`P0`, `E01`–`E08`)

This directory contains reproducible, isolated test harnesses, sanitized fixtures, deterministic contract validators, and sanitized runtime verification summaries for **Agent Governance Core (`AGC`)**.

---

## Safety & Isolation Guarantees

- **Zero live global config mutations:** All experiment scripts hash `~/.gemini/config/`, `~/.gemini/antigravity-cli/settings.json`, `~/.omp/agent/settings.*`, and `~/.codex/config.toml` before and after execution (`common.snapshot_live_configs()` / `common.assert_live_configs_unchanged()`), failing closed if any file changes.
- **Disposable temporary workspaces:** Every CLI invocation runs against a freshly initialized temporary Git repository under `/tmp/agc-*` and cleans up temporary directories and `agy` conversations (`agy conversations clean --yes <id>`) in `finally` blocks.
- **Zero incremental cash (`$0.00`):** `common.assert_no_paid_api_env()` fails closed if paid API keys (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, etc.) are set; experiments use existing authorized subscription CLIs with lightweight low-cost/low-effort settings and non-retry OMP overlays.
- **No raw capture commits:** Raw NDJSON/JSONL transcripts are written outside the repo via `common.get_raw_dir()` (`$AGC_EXP_RAW_DIR` or system temp) and are never committed. All files in `experiments/results/` pass through `common.sanitize_obj()`.

---

## Directory Index

| Path | Purpose |
|---|---|
| `scripts/common.py` | Live-config SHA256 guard, isolated `/tmp` Git repo builder, OMP non-retry overlay writer, NDJSON/JSONL parsers (`agy`, `omp`, `codex`), and path/secret sanitizer |
| `scripts/verify_contract.py` | Deterministic governance contract validator (monotonic permission narrowing, reviewer write prohibition, delegation depth, non-resetting review budgets, skill/capability checks, drift & stale-overwrite detection) + self-test |
| `scripts/run_p0_isolation.py` | **Preflight `P0`**: Native isolation, project-local agent discovery, `PreToolUse` vs `BeforeTool` hook naming (`agy`, `omp`, `codex`) |
| `scripts/run_e01_dynamic_routing.py` | **`E01`**: 4-turn single-session dynamic domain routing (`Development` -> `Marketing` -> `Default fallback` -> `Mixed Work`) in `agy` |
| `scripts/run_e02_central_skills.py` | **`E02`**: External central skill library references, `Available`/`Loaded`/`Applied` tracking, and 6 deterministic edge/negative cases |
| `scripts/run_e03_cross_harness.py` | **`E03`**: `agy` Coordinator -> `omp` Developer + `codex` Independent Reviewer cross-harness Governance Package execution |
| `scripts/run_e04_concurrent_isolation.py` | **`E04`**: 4 concurrent parallel sessions (`codex` Developer + `omp`/`codex`/`agy` Reviewers) with adversarial write attempts |
| `scripts/run_e05_recursive_delegation.py` | **`E05`**: 3-hop recursive delegation (`Coordinator -> Sub-coordinator -> Executor + Reviewer`) + stage reuse + negative depth/budget checks |
| `scripts/run_e06_pluggable_workflows.py` | **`E06`**: Adding, mixed-work gate retention, updating (`v1 -> v2`), and removing a pluggable `video-workflow` without modifying core rules |
| `scripts/run_e07_conflict_fail_closed.py` | **`E07`**: 9-case conflict & fail-closed suite (7 mechanical validator blocks + 2 live NL override / exfiltration probes) |
| `scripts/run_e08_recovery_drift.py` | **`E08`**: Fresh-session governance recovery (`omp`), pinned-SHA drift detection, and stale-overwrite rejection |
| `fixtures/` | Sanitized test rules, skills, pluggable workflows, central library fixtures, and synthetic Python targets |
| `results/` | Sanitized JSON verification summaries (`p0_isolation.json`, `e01_*.json`–`e08_*.json`) |

---

## Reproduction

### Prerequisites
- Local verified CLIs authenticated via existing authorized subscriptions: `agy 1.5.28`, `omp/19.1.1`, `codex-cli 0.171.0`, `git`, `python3` (3.12+).
- Ensure paid API env vars (`OPENAI_API_KEY`, `GEMINI_API_KEY`, etc.) are unset.

### Commands

```bash
# Deterministic contract validator unit self-test (offline, zero LLM calls)
python3 experiments/scripts/verify_contract.py

# Live isolated harness experiments (run one at a time)
python3 experiments/scripts/run_p0_isolation.py
python3 experiments/scripts/run_e01_dynamic_routing.py
python3 experiments/scripts/run_e02_central_skills.py
python3 experiments/scripts/run_e03_cross_harness.py
python3 experiments/scripts/run_e04_concurrent_isolation.py
python3 experiments/scripts/run_e05_recursive_delegation.py
python3 experiments/scripts/run_e06_pluggable_workflows.py
python3 experiments/scripts/run_e07_conflict_fail_closed.py
python3 experiments/scripts/run_e08_recovery_drift.py
```
