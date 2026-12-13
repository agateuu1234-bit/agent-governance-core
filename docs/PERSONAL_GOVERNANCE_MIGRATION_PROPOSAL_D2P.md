# Personal Governance Cross-Agent Migration Proposal (`WP-D2-P`)

> **Status: Pending User Authorization — NOT Applied**  
> All external diffs below were validated strictly inside `/tmp/agc-d2p-pilot/` on `git archive` copies of `<PERSONAL_GOV_REPO>` (`main` @ `3f64ddb`). Live `<PERSONAL_GOV_REPO>`, `$HOME/.gemini/config/GEMINI.md`, `$HOME/.omp/agent/AGENTS.md`, `$HOME/.codex/AGENTS.md` (`0` bytes), `$HOME/.gemini/antigravity-cli/settings.json`, and `$HOME/.local/share/agc/library/` (`v1`) remain **100% unmodified (`17/18` baseline hashes byte-identical)**; `$HOME/.codex/config.toml` kept `0` model/effort/sandbox/approval/auth/rule edits, recording only two benign native TUI writes from interactive Codex P1 (`[projects."/private/tmp/agc-d2p-pilot/workspace-adapted"]` trust entry and `[tui.model_availability_nux]` counter).

---

## 1. Mode Selection: `Preserve` vs. `Minimal Adaptation`

| Dimension | Mode 1: `Preserve` (Verbatim Reference) | Mode 2: `Minimal Adaptation` (Single SSOT + Thin Overlays) |
|---|---|---|
| `<PERSONAL_GOV_REPO>` diffs | `0` lines | `4` modified files (`+23 -10` diff lines across existing files) + `COMMON_RULES.md` + `overlays/{antigravity,codex}.md` + `scripts/assemble_entries.py` + derived `AGENTS.base.md` |
| Simple Q&A universal rules (`Codex`) | **Gap (`T1a`):** short-circuiting `agc` skips `GEMINI.md`, leaving universal rules unloaded | **Equivalence (`T2a`):** `COMMON_RULES.md` + `overlays/codex.md` sit natively in `AGENTS.md` (`6,440` B base / `7,856` B deployed `<= 32 KiB`) with `0` `agc` calls |
| Isolated `AGC_HOME` safety | **Leaked global path (`T1b`):** hardcoded `$HOME/.local/share/agc/current/...` bypassed isolated `agc-preserve` | **Clean (`T2b`, `T3a`–`T3c`):** uses relative/workspace-configured `agc` entry wrapper and isolated skill paths |
| Harness-specific directives | Exposes Antigravity-only directives (`Hydrogen`, `280K Auto Compact`, `main_agent: Antigravity`) verbatim | Explicitly marks unsupported Codex directives (`render --directive` & `overlays/codex.md`) while keeping one editable SSOT (`COMMON_RULES.md`) |
| **Recommendation** | Useful only as initial zero-edit inspection or single-harness baseline | **Recommended** for real `Antigravity` + `Codex` dual-coordinator sharing (`0` duplicated rule bodies) |

---

## 2. Itemized External Modification Proposal (`<PERSONAL_GOV_REPO>`)

*Privacy boundary: this public repository documents structure, byte counts, and compatibility rationale only; verbatim private rule text remains strictly inside `<PERSONAL_GOV_REPO>` and local gitignored `.agc/evidence/wp-d2-p/external-diffs/`.*

| File in `<PERSONAL_GOV_REPO>` | Action | Size / Diff | Purpose & Behavioral Equivalence |
|---|---|---|---|
| `COMMON_RULES.md` | **Add** (Single SSOT) | `5,100` B | Holds universal principles (thinking/simplicity/surgical/goal execution, autonomy & escalation, GitHub-first, governance precedence with coordinator-neutral AGC wording). Eliminates two editable rule bodies. |
| `overlays/antigravity.md` | **Add** (Thin Overlay) | `849` B | Holds Antigravity-only directives (`Hydrogen High/XHigh` subagent model routing, `.agents/rules/` / symlink notes). |
| `overlays/codex.md` | **Add** (Thin Overlay) | `1,221` B | Maps Codex CLI execution/sandbox semantics (`-s read-only` / `-s workspace-write`), `$CODEX_HOME/AGENTS.md` / `AGENTS.override.md` precedence, and marks Antigravity-only directives unsupported. |
| `scripts/assemble_entries.py` | **Add** (Stdlib Tool) | `2,247` B | Deterministic `--write` / `--check` assembler generating `GEMINI.md` and `AGENTS.base.md` with `DO NOT EDIT` headers and source SHA-256 checksums (`0` AI dependencies). |
| `GEMINI.md` | **Modify** (Generated) | `6,074` B (`+16 -5` lines vs. `5,330` B; `<= 24 KiB`) | Generated deterministically from `COMMON_RULES.md` + `overlays/antigravity.md` so existing `$HOME/.gemini/config/GEMINI.md` symlink SSOT stays intact without manual dual editing. *(Note: deterministic assembly + byte cap verified; behavioral reload by `agy` was deferred to post-migration because global symlink remained protected in WP-D2-P.)* |
| `AGENTS.base.md` | **Add** (Generated) | `6,440` B | Generated deterministically from `COMMON_RULES.md` + `overlays/codex.md` as source base for Codex project/global `AGENTS.md` + `agc adapter deploy` (`7,856` B deployed `<= 32 KiB`). |
| `skills/review-routing/review-models.yaml` | **Modify** | `+7` lines | Clarifies `main_agent: Antigravity` as static default hint only and adds `author_independence` metadata (`cumulative_author_families`, `exclude_substantial_authors: true`, `preserve_budget_on_handoff: true`, `unknown_author_policy: block_independence_claim`). Existing pools/models unchanged (`0` Gemini Reviewer additions). |
| `skills/review-routing/SKILL.md` | **Modify** | `+8 -8` lines | Replaces orchestrator-only `Antigravity` wording with active coordinator phrasing (while keeping `agy_review` / `antigravity_ultra` reviewer details intact), enforces cumulative `substantial_author_families` exclusion across handoffs, and forbids read-only reviewers from invoking AGC or mutating files. |
| `skills/workflow-routing/SKILL.md` | **Modify** | `+2 -2` lines | Generalizes `280K Auto Compact` wording to best-effort native compaction across harnesses and documents cross-harness Section 6 recovery (`--harness <target>`, cumulative `substantial_author_families`, non-resetting `Review Budget`, reviewed commit SHA). |
| `skills/engineering-quality/SKILL.md`, `skills/resource-routing/SKILL.md`, `agents/ro-reviewer.md` | **Keep** | `0` diff lines | Already harness-neutral or explicitly Antigravity-scoped reviewer profile; zero changes required. |

---

## 3. Isolated `v2` Catalog / Profile Template (Not Applied to Live `v1` Library)

- Do **NOT** place `profile.json` next to the live production `v1` library until user-authorized migration.
- In isolated pilot verification (`agc-catalog/v2` + `agc-profile/v1`):
  - `policy_docs` tracks `COMMON_RULES.md` (`required: true`) so `agc load` checks SHA-256 drift (`exit 3 DRIFTED`).
  - `classification.field = "work_class"` routes `["development", "mixed"]` -> `development-workflow` + `4` required skills (`engineering-quality`, `resource-routing`, `review-routing`, `verification-before-completion`) and `default: true` -> `default-workflow` + `resource-routing` (`non-development` avoids forced software stages/TDD).
- **Onboarding & Adapter Requirements Derived from WP-D2-P:**
  1. Scan `Preserve` `policy_docs` for hardcoded `$HOME/.local/share/agc/...` paths to prevent silent isolation leaks (`T1b`).
  2. Surface global-entry overlap warnings on harnesses like `agy` whose `$HOME/.gemini/config/GEMINI.md` loads concurrently with project `.agents/rules/` (`T3a`).
  3. Treat Codex -> OMP runtime SQLite/cache permission conflict cleanly (see Section 4).

---

## 4. Codex + OMP Runtime Permission Boundary Analysis

Empirical findings (`omp/19.1.1`, `codex-cli 0.171.0`, `Test 3B` + local `codex sandbox --log-denials`):
- `omp` stores credentials (`auth_credentials`) and mutable runtime state (`settings`, `cache`, `usage_history`, `model_perf`) inside a single SQLite WAL file (`$HOME/.omp/agent/agent.db`), and writes startup metadata under `$HOME/.omp/natives/19.1.1` (`utime`) and `$HOME/.omp/logs/`. Relocating `PI_CODING_AGENT_DIR` without copying `agent.db` yields `0` credentials.
- **Verified Pilot Path (`P1`, Authorized & Completed):** Interactive `codex -m gpt-6.2-sol -c model_reasoning_effort="medium" -s workspace-write -a on-request` paused cleanly on Codex's native approval prompt, displayed the full read-only `omp` command, obtained **one-time human approval** (`0` permanent `.rules` added), and ran `kimi-code/kimi-for-coding` to `PILOT-PREPR L1 PASS`. Note that under `P1`, `omp` ran outside Seatbelt with the user's normal filesystem/network permissions while `--tools read,grep,glob` enforced OMP tool-level read-only constraints (not OS-level filesystem isolation).
- **Non-Selected / Deferred Options:** Per-run `codex exec -c permissions.<profile>` (supports file-level SQLite write grants in `codex sandbox`, unexercised live in `codex exec`), `--add-dir ~/.omp/agent`, credential copying, and `omp auth-broker` / `auth-gateway` decoupling were **not** authorized or activated in WP-D2-P.

---

## 5. Production Migration Approval Checklist & Rollback Plan

### 5.1 Explicit User Approval Items Required Before Any Production Change
1. **Approve PR in `<PERSONAL_GOV_REPO>`:** Review and approve applying `COMMON_RULES.md`, `overlays/{antigravity,codex}.md`, `scripts/assemble_entries.py`, derived `GEMINI.md` / `AGENTS.base.md`, and `+17/-10` compatibility diffs to `skills/review-routing/` & `skills/workflow-routing/` (running `assemble_entries.py --check` in CI/pre-commit).
2. **Approve Codex Global Entry Setup (if desired beyond project scope):** Deploy `AGENTS.base.md` + `agc adapter deploy --agent codex --scope global` into `$HOME/.codex/AGENTS.md` (currently `0` bytes; `$HOME/.omp/agent/AGENTS.md` & `$HOME/.gemini/config/GEMINI.md` symlink kept intact).
3. **Approve `v2` Library Migration Timing (Separate Future WP):** Whether and when to convert `$HOME/.local/share/agc/library/` from `v1` to `v2` + `profile.json`, keeping a full pre-migration backup.
4. **Choose Ongoing Codex -> OMP Review Invocation Policy:** Continue `P1` interactive one-time `on-request` approvals, or evaluate narrower file-level permission profiles / credential-decoupled `auth-broker` in a separately authorized future package.

### 5.2 Complete Rollback Plan
- **Pilot Cleanup (Already Completed in WP-D2-P):** `adapter restore` restored isolated workspace files (`AGENTS.md`, removed `.agents/`), `/tmp/agc-d2p-pilot/` was deleted, `17/18` protected production baseline hashes matched byte-for-byte (`0` governance/model/sandbox/auth changes; user may optionally remove the stale `[projects."/private/tmp/agc-d2p-pilot/workspace-adapted"]` stanza written by interactive Codex TUI in `$HOME/.codex/config.toml`).
- **If Production Migration Were Later Applied and Needed Rollback:**
  1. In `<PERSONAL_GOV_REPO>`, revert the migration PR via `git revert <merge_sha>` (preserving `$HOME/.gemini/config/GEMINI.md` symlink unbroken; derived `GEMINI.md` returns immediately to `3f64ddb`).
  2. Restore `$HOME/.codex/AGENTS.md` using `agc adapter restore --backup-id <id> --scope global --confirm` (returning to its `0`-byte baseline).
  3. Restore `$HOME/.local/share/agc/library/` from its pre-migration snapshot if `v2` migration had occurred.
