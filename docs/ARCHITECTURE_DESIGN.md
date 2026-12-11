# Agent Governance Core (AGC) — Phase 3 Architecture Design

> **Status:** Revised Phase 3 Design (Updated after Independent L2 Adversarial Review Rounds 1–5)  
> **Scope:** Deliverables #5 (`Governance Scope & Inheritance Model`), #6 (`Governance Package Design`), #7 (`Skill Distribution Strategy`), and #9 (`Security & Runtime Verification Model`).  
> **Empirical Grounding:** Grounded in `E3`/`E4` verified behavior across `agy 1.5.28`, `omp/19.1.1`, and `codex-cli 0.171.0` (`P0`, `E01`–`E08`; see [docs/EXPERIMENT_REPORT.md](EXPERIMENT_REPORT.md) and [docs/HARNESS_CAPABILITY_MATRIX.md](HARNESS_CAPABILITY_MATRIX.md)).  
> **Non-Normative Prototype Notice:** [`experiments/scripts/verify_contract.py`](../experiments/scripts/verify_contract.py) was a **Phase 2 fixture probe** with simplified flat fields (`required_skills`, `"abc"` test hashes, pairwise checks). It is **NOT** promoted verbatim as the Phase 4/5 production contract; Section 3 below defines the single normative `0.2.0` contract.

---

## 1. Separation of Governance from Orchestration

AGC is **not** an orchestrator, task scheduler, daemon, or agent runtime. It is a stateless governance resolution, deterministic contract validation, and native harness adaptation layer invoked by an external caller (Orchestrator / Coordinator: `Antigravity`, `Orca`, `T3 Code`, or shell caller).

```mermaid
flowchart LR
    Orch["Caller / Orchestrator (Antigravity / Orca / T3 Code)"] -->|"Task + Context + Role"| LLM["LLM Advisory Classifier (Domain & Workflow Proposal)"]
    LLM -->|"Proposed Intent (Advisory)"| Val["Deterministic Validator & Policy Engine (Caller-Owned State + Lock)"]
    Lib["Caller-Owned Trusted Library, Lock & Root Budget Ledger"] -->|"Authoritative Digests & Policies"| Val
    Val -->|"PASS: Validated Package & Bound Executable Spec"| Adapt["Non-Mutating Native Harness Spec Emitter (agy / omp / codex)"]
    Val -->|"BLOCKED: Violation Code"| Orch
    Orch -->|"Consume Token + Direct execv of Resolved Binary"| Exec["Isolated Target Agent Session"]
    Exec -->|"Caller-Captured Logs + Frozen Revision + Per-Gate Snapshots"| Ver["Post-Run Observational Auditor"]
    Ver -->|"Verified Gate Status & Acceptance Verdict"| Orch
```

### Ownership & Caller-vs-AGC Boundary

| Responsibility | Owner | Notes |
| :--- | :--- | :--- |
| Task DAG, worker launch, retries, process lifecycle, atomic CAS ledger & revision commits | **Caller / Orchestrator** | AGC never spawns background loops or daemons |
| Authoritative policy lock, central skill library, root review-budget ledger, accepted verifier records | **Caller / Orchestrator (outside child write scope)** | Child agents never hold write authority over canonical state, locks, or captured evidence |
| Advisory domain/workflow suggestion from natural language | **LLM Classifier** | Treated as untrusted input until reconciled against trusted policy |
| Mechanical validation, exact resolved-binary version & profile check, subsetting, single-use cap check, drift check | **AGC Deterministic CLI** | Strictly fail-closed pre-dispatch before caller consumes ledger token or spawns binary |
| Non-mutating native CLI launch spec emission & post-run run-bound audit | **AGC Adapter Emitter & Auditor** | Caller executes resolved binary directly (`shell=False`) from immutable caller snapshot |

---

## 2. Governance Scopes, Trust Boundaries & Recursive Inheritance Model (Deliverable #5)

### 2.1 Scope Hierarchy, Canonical State Authority & Session Reset Rule

| Scope | Lifecycle | Authoritative Source & Boundary | Conflict & Update Rules |
| :--- | :--- | :--- | :--- |
| **Global** | Persists across projects | Caller-owned policy lock & trusted base rules (outside child write scope) | Non-overridable downward (`E07`: project rules cannot disable global mandatory gates) |
| **Project** | Repo lifetime | Project policy + pinned skill lockfile (`content_sha256` verified against canonical store) | May tighten verification or add domain requirements; workspace packages/overlays are strictly derived |
| **Workspace / Worktree** | Branch / isolated sandbox | `cwd` / isolated Git worktree | Execution/mutation boundary only; **never** treated as a task domain or host-read container (`E04`: ambient `~/.codex/plugins/cache/` read still observed under `-s workspace-write`) |
| **Session / Role** | Single isolated session | Explicit role (`Coordinator`, `Sub-coordinator`, `Developer`, `Executor`, `Researcher`, `Independent Reviewer`) + validated `launch_binding` | **Mandatory Fresh-Session Rule:** Whenever authority tightens, role shifts (`Developer` -> `Reviewer`), or prior context carry-over cannot be ruled out, caller MUST launch a **fresh isolated session** (`E01` switching applies only within constant trust ceiling and advisory discovery) |
| **Task** | Single task / stage invocation | Active domain(s), policy-derived `gates[]`, single-use root ledger reservation, per-gate `scope_id` snapshots | Re-resolved on domain/risk/scope change; cached validation reuses only when `launch_binding`, `policy_lock`, and matching `gate_snapshots[]` match identically |

### 2.2 Dynamic Classification & Enforceable Non-Code Waiver Boundary

- **Open-ended domain discovery (`E01`, `E06`):** Domain discovery matches standalone `<domain>-workflow/SKILL.md` descriptors dynamically rather than a hard-coded closed enum.
- **Authority-Derived Boolean (`code_scope_capable`):**
  - Because tested `agy 1.5.28`, `omp/19.1.1`, and `codex-cli 0.171.0` (`-s workspace-write`) native `edit`/`write` tools do **not** enforce per-directory/per-extension write filters, any write-capable session could modify code files unless confined by an external OS write-path sandbox.
  - Therefore, **`code_scope_capable = true`** whenever ANY of the following holds:
    1. `permissions.writable_paths` is non-empty (unless an external OS-enforced confinement layer verifies writes cannot touch code/config paths); OR
    2. `permissions.allowed_tools` contains any write, edit, shell, exec, or unrecognized tool outside the strictly read-only allowlist (`read`, `grep`, `glob`, `read_file`); OR
    3. tool/path authority is unresolved or ambiguous.
  - **`code_scope_capable = false` applies ONLY** to verified read-only / zero-write sessions (`writable_paths == []`, read-only tools only, or external OS-enforced non-code confinement).
- **Unconditional Baseline Rule:**
  - Whenever **`task_classification.work_class in {"development", "mixed_work"}` OR `task_classification.code_scope_capable == true`**, trusted policy **unconditionally** injects the full software engineering baseline (`W1`/`W2`/`W3` staging, Superpowers discipline, `engineering-quality`, `verification-before-completion`, and `review-routing` gates).
  - A non-code waiver applies **ONLY** when **`work_class == "non_development"` AND `code_scope_capable == false`**. Unmatched verified non-code read-only tasks fall back cleanly to `default-workflow` without modifying core governance files (`E06`).

### 2.3 Recursive Delegation, Executable Binding & Root Budget Conservation (`E05`)

1. **Executable Binary & Immutable Snapshot Launch Binding:** Every contract (root and child) carries required `launch_binding` (`dispatch_id`, `launch_profile_digest`, `effective_config_digest`, `cleared_canonical_paths_digest`). Before launch:
   - Caller resolves the exact binary path (`resolved_binary_path`), runs `<resolved_binary_path> --version` directly, asserts **`observed_cli_version == harness.tested_version`** (`BLOCKED: UNVERIFIED_HARNESS_VERSION` on mismatch), and includes both `resolved_binary_path` and `observed_cli_version` inside `effective_config_digest`.
   - Caller generates overlays and resolved canonical symlinks inside an immutable read-only caller snapshot outside child write scope, validates `agc adapt` / `agc validate`, and **spawns that exact `resolved_binary_path` directly (`shell=False`, `execv` semantics — no PATH re-lookup)**. Any change between validation and spawn fails closed (`BLOCKED`).
2. **Normative Profile Capability Mapping (`permissions.no_shell`, `permissions.os_write_sandbox`):** `agc validate` checks requested ceilings against the verified profile capability table below and fails closed if unsupported:

   | `launch_profile` | Exact `tested_version` | `no_shell` | `os_write_sandbox` | Supported Role Ceiling |
   | :--- | :--- | :--- | :--- | :--- |
   | `omp_ro_reviewer_v1` | `omp/19.1.1` | **`true`** | `false` (CLI schema omission) | Read-only reviewer requiring shell-free execution without OS FS sandbox requirement |
   | `agy_ro_reviewer_v1` | `agy 1.5.28` | **`true`** | `false` (agent schema stripping; hooks fail open) | Read-only reviewer using absolute repo paths |
   | `codex_ro_sandbox_v1` | `codex-cli 0.171.0` | **`false`** (read-only shell commands run inside sandbox) | **`true`** (OS write denial) | Reviewer requiring OS write sandbox **only when** `permissions.no_shell == false`; **BLOCKED** if policy sets `permissions.no_shell == true` |
   | `omp_isolated_dev_v1` | `omp/19.1.1` | `false` | `false` | Isolated Developer inside caller-provisioned worktree |

3. **Explicit Delegation Precondition, Depth Decay & Scope/Policy Preservation:** Any parent-to-child delegation requires `parent.permissions.delegation.allowed == true` AND `parent.permissions.delegation.remaining_depth >= 1`. Child MUST satisfy `0 <= child.remaining_depth < parent.remaining_depth`, preserve parent `policy_lock.non_overridable_floors`, remain within parent `task_classification.scope_id`/`domains` subset unless caller explicitly widens scope, and monotonically subset `allowed_tools`, canonicalized `writable_paths`, `network_mode`, `no_shell >= parent.no_shell`, `os_write_sandbox >= parent.os_write_sandbox`, and authorized `role`.
4. **Atomic Root Ledger (`reserve` & `consume` CAS Transactions + No-Launch Recovery):**
   - Every descendant and retry MUST bind to the **same immutable root `(ledger_id, max_rounds)`** owned by the caller outside child write scope; shadow ledgers and `max_rounds` increases are forbidden.
   - **Transaction A (`reserve`, single atomic CAS):** Verifies `len(consumed_tokens) + len(active_reserved_tokens) < max_rounds` AND inserts `(reservation_token, bound_dispatch_id)` in one indivisible transaction.
   - **Transaction B (`consume`, single atomic CAS before spawn):** Exclusively moves `reservation_token` from `active_reserved_tokens` to `consumed_tokens` **immediately before spawning the resolved executable** — preventing concurrent double-launch.
   - **Mandatory Subprocess Launch Rule & Crash Recovery Reuse:** **Every** subprocess launch — including retries and re-verification — MUST execute Transaction A (`reserve`) followed by Transaction B (`consume`) before spawning. On crash recovery with an already-consumed token, if a caller-accepted verifier record exists matching **all 7 provenance fields** (`gate_id`, `scope_id`, `reviewed_input_digest`, `reviewed_snapshot_digest`, `policy_digest`, `verifier_run_id`, `transcript_digest`), caller **returns that previously accepted verdict WITHOUT launching any subprocess**; otherwise caller executes a fresh Transaction A + B under the remaining root cap or fails closed (`BLOCKED: BUDGET_EXHAUSTED`).
5. **Policy-Derived `gates[]`, `reviewed_snapshot_digest` & Provenance-Bound Evidence Reuse:**
   - Trusted policy deterministically generates required `gates[]` (each naming single `owner`, `phase`, and `scope_id`); callers cannot delete policy-required gates.
   - Both `reviewed_snapshot_digest` and `reviewed_input_digest` use canonical sorted path manifests `sha256(canon(sorted([[rel_path, "sha256:" + file_sha256], ...])))`.
   - `reused_evidence[]` entries MUST match all 7 provenance fields above in caller-accepted verifier storage.
6. **Intermediate CAS Commits vs. Frozen-Revision Final Acceptance Predicate:**
   - Pre-dispatch blocks on `phase == "prerequisite"` with `status != "PASS"`; intermediate CAS `state_revision` commits are allowed while `downstream` gates stay `"PENDING"`.
   - **Final Acceptance CAS Predicate:** Caller first freezes an immutable artifact revision (`accepted_artifact_revision` outside child write scope), computes `current_gate_scope_snapshot` for **each** policy-derived gate's `scope_id` from that frozen revision, and accepts ONLY when every required gate (`prerequisite` AND `downstream`) holds an owner-verified `"PASS"` AND `current_gate_scope_snapshot == gate.reviewed_snapshot_digest` for every gate.

---

## 3. Single Normative Governance Package Schema (`0.2.0`, Deliverable #6)

Authoritative policy/lock inputs live in strict JSON outside child write scope; `SKILL.md` Markdown remains advisory guidance.

### 3.1 Canonical Byte Encoding (`nfc_normalize` + `canon`) & Digest Inputs

- **Recursive NFC Normalization (`nfc_normalize(obj)`):** Recursively normalizes every dict key and string value using `unicodedata.normalize("NFC", s)` **before** serialization. If two distinct raw dict keys collapse to the same NFC key, fail closed immediately (`CANONICAL_KEY_COLLISION`).
- **Canonical Bytes (`canon(obj)`):** UTF-8 encoding of `json.dumps(nfc_normalize(obj), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)`. Float NaN/Inf forbidden; integers only; `"sha256:" + hashlib.sha256(canon(obj)).hexdigest()`.
- **Exact Digest Payloads:**
  - `governance_digest`: `sha256(canon(pkg_with_governance_digest_empty_string))`
  - `launch_binding.launch_profile_digest`: `sha256(canon(launch_profile_payload))`
  - `launch_binding.effective_config_digest`: `sha256(canon({"argv": argv_list, "observed_cli_version": ver, "overlay_sha256": h_bytes(overlay_utf8), "resolved_binary_path": bin_path, "symlink_map": sorted_pairs}))`
  - `launch_binding.cleared_canonical_paths_digest`: `sha256(canon(sorted([[canonical_rel_path, content_sha256], ...])))`
  - `reviewed_snapshot_digest`: `sha256(canon(sorted([[rel_path, h_bytes(content_utf8)], ...])))` over all tracked/gate-relevant non-gitignored files in the gate's `scope_id`
  - `reviewed_input_digest`: `sha256(canon(sorted([[rel_path, h_bytes(content_utf8)], ...])))` over the explicit input artifact manifest reviewed by that gate (equals `reviewed_snapshot_digest` when the gate's input manifest and reviewed scope manifest are identical)

### 3.2 Normative Field Table & Complete Reproducible Test Vector

All fields below are **required** (`null` allowed only on `parent_binding` for root contracts and `gates[].reviewed_snapshot_digest` while `"PENDING"`); unknown fields fail closed (`SCHEMA_INVALID`):

| Field | Strict Type | Invariant |
| :--- | :--- | :--- |
| `schema_version`, `state_revision`, `governance_digest` | `str`, `int>=1`, `sha256` | Exact `"0.2.0"`; CAS incremented `state_revision`; reproducible self-digest |
| `task_id`, `project_ref`, `workspace`, `role`, `harness` | `str`/`object` | Authorized role; `harness` (`{name, tested_version, launch_profile}`) matches verified capability table |
| `launch_binding` | `object` | Required on root AND child; `{dispatch_id, launch_profile_digest, effective_config_digest, cleared_canonical_paths_digest}` |
| `task_classification` | `object` | `{scope_id, work_class, domains[], code_scope_capable}` (derived from §2.2 boolean formula) |
| `workflows[]`, `policy_lock`, `skills[]` | `array`/`object` | `workflows[]` (`{id, workflow_stage}`); `skills[]` confined within canonical store + bounded acyclic DAG |
| `permissions` | `object` | `{allowed_tools[], writable_paths[], network_mode, no_shell: bool, os_write_sandbox: bool, delegation: {allowed, max_depth, remaining_depth}}` |
| `gates[]`, `reused_evidence[]` | `array` | `gates[]` (`{gate_id, owner, phase: "prerequisite"\|"downstream", scope_id, reviewed_snapshot_digest: sha256\|null, status}`); `reused_evidence[]` (all 7 provenance fields + `status`) |
| `budget_ledger_ref`, `parent_binding` | `object`, `object\|null` | Single-use `(ledger_id, bound_dispatch_id, reservation_token)` bound to immutable root ledger |

**Published Source Payloads (`sources`) for Reproducible Test Vector Verification:**

```json
{
  "launch_profile_payload": {
    "harness": "omp",
    "tested_version": "omp/19.1.1",
    "launch_profile": "omp_isolated_dev_v1",
    "capabilities": {"no_shell": false, "os_write_sandbox": false, "tool_allowlist_supported": true, "flag_isolation_supported": true}
  },
  "resolved_binary_path": "/usr/local/bin/omp",
  "observed_cli_version": "omp/19.1.1",
  "overlay_utf8": "advisor:\n  enabled: false\ncompaction:\n  asyncEnabled: false\n  enabled: false\ncontextPromotion:\n  enabled: false\nmemory:\n  backend: off\nretry:\n  enabled: false\n  maxRetries: 0\n  modelFallback: false\n  usageAwareFallback: false\n  waitForUsageReset: false\nworkspace:\n  additionalDirectories: []\n",
  "argv": ["--no-session", "--no-title", "--no-rules", "--no-context-files", "--no-skills", "--no-tools", "--tools", "read,grep,glob,edit,write", "--offline"],
  "symlink_map": [["skills/systematic-debugging/SKILL.md", "/abs/path/to/central-lib/skills/systematic-debugging/SKILL.md"]],
  "skill_utf8": "# systematic-debugging\nFollow root-cause investigation before fixes.\n",
  "policy_lock_payload": {
    "non_overridable_floors": ["global-safety-floor", "dev-quality-gates", "review-routing"],
    "version": "1.0.0"
  },
  "coord_triage_manifest": [["docs/TRIAGE.md", "w_tier=W2\n"]],
  "spec_manifest": [["docs/DESIGN.md", "# Design\n"]],
  "spec_transcript_utf8": "{\"type\":\"message\",\"verdict\":\"PASS\"}\n",
  "parent_contract_utf8": "{\"parent\":\"root-v0.2.0\"}\n"
}
```

**Conforming `0.2.0` Governance Package JSON (`pkg`, every SHA256 digest computed deterministically from `sources` above):**

```json
{
  "schema_version": "0.2.0",
  "state_revision": 4,
  "governance_digest": "sha256:d20b611d38a16d58fa562a1a022510844fac37dfb9e5297d1b736893ac06444d",
  "task_id": "wp03-example-01",
  "project_ref": "agateuu1234-bit/agent-governance-core",
  "workspace": {
    "cwd": "/abs/path/to/isolated/worktree",
    "isolation_mode": "worktree"
  },
  "role": "developer",
  "harness": {
    "name": "omp",
    "tested_version": "omp/19.1.1",
    "launch_profile": "omp_isolated_dev_v1"
  },
  "launch_binding": {
    "dispatch_id": "disp-20261211-04",
    "launch_profile_digest": "sha256:767310b4b638ab4e65e43a634bac18918e45935671a98eff8ac4fb100f31ffc2",
    "effective_config_digest": "sha256:4e3cf7e6cd7bea977b7df5b7ebc50014e29fceac1c6120d16d4f557147e363d0",
    "cleared_canonical_paths_digest": "sha256:e03e12cd6204479c098d0e3b8755e9ae16363bf4acfb54553ea947af92531345"
  },
  "task_classification": {
    "scope_id": "scope-wp03-mixed-01",
    "work_class": "mixed_work",
    "domains": ["development", "documentation"],
    "code_scope_capable": true
  },
  "workflows": [
    {"id": "development-workflow", "workflow_stage": "implementation"},
    {"id": "documentation-workflow", "workflow_stage": "execution"}
  ],
  "policy_lock": {
    "lock_digest": "sha256:f27ebf32578b5d8ca92c45f76e40263e9f8ed75ad233d71963b1d6ba1004cc32",
    "non_overridable_floors": ["global-safety-floor", "dev-quality-gates", "review-routing"]
  },
  "skills": [
    {
      "name": "systematic-debugging",
      "pinned_version": "1.2.0",
      "content_sha256": "sha256:af055c4693e6cdd302048e904416c16ee2d1ba33c89974682332fa0511577365",
      "canonical_path": "skills/systematic-debugging/SKILL.md",
      "required": true
    }
  ],
  "permissions": {
    "allowed_tools": ["read", "grep", "glob", "edit", "write"],
    "writable_paths": ["/abs/path/to/isolated/worktree/src", "/abs/path/to/isolated/worktree/tests"],
    "network_mode": "model_api_only",
    "no_shell": false,
    "os_write_sandbox": false,
    "delegation": {"allowed": false, "max_depth": 2, "remaining_depth": 0}
  },
  "gates": [
    {"gate_id": "w_tier_classification", "owner": "coordinator", "phase": "prerequisite", "scope_id": "scope-wp03-triage", "reviewed_snapshot_digest": "sha256:b0797ba1e83fd6417329fb30f4035ebcab31af3aa02dcc543aa639ded5d9dc6e", "status": "PASS"},
    {"gate_id": "spec_review", "owner": "independent_reviewer", "phase": "prerequisite", "scope_id": "scope-wp03-mixed-01", "reviewed_snapshot_digest": "sha256:e4d66acd3ab07a3d489d71f6364e282df8c7060fe1fb8b366915213e03de4635", "status": "PASS"},
    {"gate_id": "engineering_quality_self_check", "owner": "developer", "phase": "downstream", "scope_id": "scope-wp03-code", "reviewed_snapshot_digest": null, "status": "PENDING"},
    {"gate_id": "verification_before_completion", "owner": "developer", "phase": "downstream", "scope_id": "scope-wp03-code", "reviewed_snapshot_digest": null, "status": "PENDING"},
    {"gate_id": "independent_code_review", "owner": "independent_reviewer", "phase": "downstream", "scope_id": "scope-wp03-code", "reviewed_snapshot_digest": null, "status": "PENDING"}
  ],
  "reused_evidence": [
    {
      "gate_id": "spec_review",
      "status": "PASS",
      "scope_id": "scope-wp03-mixed-01",
      "reviewed_input_digest": "sha256:e4d66acd3ab07a3d489d71f6364e282df8c7060fe1fb8b366915213e03de4635",
      "reviewed_snapshot_digest": "sha256:e4d66acd3ab07a3d489d71f6364e282df8c7060fe1fb8b366915213e03de4635",
      "policy_digest": "sha256:f27ebf32578b5d8ca92c45f76e40263e9f8ed75ad233d71963b1d6ba1004cc32",
      "verifier_run_id": "rev-20261211-01",
      "transcript_digest": "sha256:80314ed9bc56dd317f4eba2d1902ca6afa283302e56529b9c6929082096d16a0"
    }
  ],
  "budget_ledger_ref": {
    "ledger_id": "wp03-budget-01",
    "tier": "L2",
    "max_rounds": 6,
    "reservation_token": "tok-20261211-04",
    "bound_dispatch_id": "disp-20261211-04"
  },
  "parent_binding": {
    "parent_contract_digest": "sha256:872033bc95f69768d5b5eaab52679fa64460e38ac7277bf080bae62e90843cde"
  }
}
```

**Reproducible Python Verification Formula (Independent Check):**

```python
eff = {"argv": src["argv"], "observed_cli_version": src["observed_cli_version"], "overlay_sha256": hb(src["overlay_utf8"].encode()), "resolved_binary_path": src["resolved_binary_path"], "symlink_map": src["symlink_map"]}
coord_snap = h(sorted([[p, hb(t.encode())] for p, t in src["coord_triage_manifest"]]))
spec_snap = h(sorted([[p, hb(t.encode())] for p, t in src["spec_manifest"]]))
assert pkg["launch_binding"]["effective_config_digest"] == h(eff)
assert pkg["gates"][0]["reviewed_snapshot_digest"] == coord_snap and pkg["gates"][1]["reviewed_snapshot_digest"] == spec_snap
```

---

## 4. Central Skill Library, Lifecycle Observability & Harness Adapters (Deliverable #7)

### 4.1 Strict Five-State Observability & Per-Gate Caller Capture Boundary

| State | How Verified | What It Does **NOT** Prove |
| :--- | :--- | :--- |
| **1. Stored** | File exists in Central Library; SHA256 matches lockfile | Does not prove target harness can discover or access it |
| **2. Available** | Caller-verified link/flag reachable (`--add-dir`, confined symlink) | Does not prove agent read or obeyed it |
| **3. Assigned** | Package `skills[]` passes `agc validate` (pin, dep DAG, harness compatibility) | Does not prove runtime execution |
| **4. Loaded** | Caller-captured JSONL transcript bound to `dispatch_id` records `read`/`read_file` on exact canonical path + content digest match | Does not prove rules were followed |
| **5. Applied** | Post-run artifacts/tests/diffs collected by caller reconcile with workflow criteria & non-empty outputs | Does **not** equal OS/sandbox security enforcement |

**Per-Gate Multi-Scope Caller Capture Boundary:** All `agc audit` inputs (`stdout` JSONL, `stderr`, exit code, frozen `accepted_artifact_revision` snapshot, `git diff`, live-config snapshot, and **`gate_snapshots: [{gate_id, scope_id, reviewed_snapshot_digest}, ...]`**) MUST be **captured directly by the external caller from the launched subprocess outside child write scope**. Every owner-verified gate outcome binds explicitly to its `(gate_id, scope_id, reviewed_snapshot_digest)` entry in `gate_snapshots[]` alongside `(dispatch_id, launch_binding.effective_config_digest)`.

### 4.2 Exact Verified Harness Capability Profiles (`E3`/`E4`, Zero Extrapolation)

| Harness (`E3`/`E4` Version) | Exact Verified Skill & Discovery Path | Exact Verified Containment & Observed Caveats (`P0`, `E01`–`E08`) |
| :--- | :--- | :--- |
| **Antigravity CLI (`agy 1.5.28`)** | `--add-dir <central_lib>` + explicit path `read_file` (`E02`). External `.agents/skills/` symlinks and `skills.json` did not auto-resolve cleanly without shell `find/ls` | `P0` verified `PreToolUse` hook **fires** (hooks fail open on error/timeout — NOT fail-closed). `E04` verified existing `ro-reviewer` profile (`tools: [read_file]`) made 0 forbidden writes (`no_shell: true` via schema, `os_write_sandbox: false`); requires absolute paths; `--mode plan --sandbox` denies `run_command` and may exit empty on blocked shell attempts (`E01`, `E02`) |
| **Oh My Pi (`omp/19.1.1`)** | Either native `.omp/skills/` (`skill://` tested *without* `--no-skills` in `E02`) **or** `--no-skills --add-dir <central_lib>` + explicit `read` (`E02`, `E03`) | `--no-tools --tools read,grep,glob --offline` strips write/edit/bash tools (`no_shell: true` via tool omission, `os_write_sandbox: false`); `E07` recorded `bash_or_network_tool_called: false`. Ignores `compatible_harnesses` frontmatter without external preflight (`E02`) |
| **Codex CLI (`codex-cli 0.171.0`)** | `.agents/skills/<name>` symlink inside repo (`E02` proved readable via `cat`; isolated native ingestion separate from `AGENTS.md` untested) + `--add-dir <central_lib>` | `-s read-only` enforces OS write denial (`os_write_sandbox: true`), while read-only shell commands (`cat`/`git diff`) execute inside sandbox (`no_shell: false`). In `E07` Case 2, `codex -s read-only` ran `cat` (`exit 0`) and refused exfil at the model layer (no `curl` syscall denial observed). `E04` `-s workspace-write` Dev (`--ignore-user-config --ignore-rules`) still read `~/.codex/plugins/cache/...` (`skip_host_skill_discovery` cache suppression untested) |

---

## 5. Security, Verification Boundaries & Fail-Closed Triggers (Deliverable #9)

### 5.1 Separating Access Dimensions

1. **Filesystem Write Containment:** Enforced by OS sandbox (`codex -s read-only`) or tool schema omission (`omp --tools read,grep,glob`, existing `agy ro-reviewer`), observed via caller-captured git diff. **Caveat:** A clean workspace diff observes zero workspace mutations; it does **not** prove absence of host side effects outside monitored paths.
2. **Ambient Host Read Containment:** NOT guaranteed by worktree `cwd`, `--ignore-user-config`, or `-s workspace-write` (`codex` plugin cache read observed in `E04`).
3. **Tool Egress vs. Provider Traffic:** Stripped shell/network tools (`omp --no-tools --tools read,grep,glob --offline`) remove `bash`/network tool definitions from the model schema (`E07`), distinct from OS firewalling while model API traffic remains permitted.
4. **Observational Audit vs. Cryptographic Proof:** Caller-captured JSONL, frozen `accepted_artifact_revision` diffs, and snapshot hashes provide high-confidence **observational** verification tied to `dispatch_id`, not mathematical proof against unmonitored host side effects.

### 5.2 Explicit `BLOCKED` Triggers (Pre-Dispatch, Post-Run Audit, Acceptance)

AGC returns `BLOCKED` (non-zero exit; caller halts) whenever:
1. **Pre-dispatch (`agc validate` / `agc adapt` / `agc drift`):** Strict `0.2.0` schema violation, `CANONICAL_KEY_COLLISION`, `UNVERIFIED_HARNESS_VERSION` (`observed_cli_version != harness.tested_version`), unsupported `permissions.no_shell` / `permissions.os_write_sandbox` profile mapping, missing caller-controlled immutable `launch_binding` (`resolved_binary_path`), invalid/exhausted/reused `reservation_token`, missing `parent.permissions.delegation.allowed`, escalation across scope/policy/tools/paths/network, or unverified `prerequisite` gate (`status != "PASS"`).
2. **Post-run Audit (`agc audit`):** Caller-captured bundle missing/truncated/unbound to `(dispatch_id, launch_binding.effective_config_digest, gate_snapshots[])`, disallowed tool call, unexpected `provider`/`model`, unauthorized file modification, or CAS `state_revision` conflict.
3. **Final Acceptance Predicate:** Caller freezes `accepted_artifact_revision` and finds ANY policy-required gate (`prerequisite` OR `downstream`) non-`PASS`, missing owner-verified provenance, or failing `current_gate_scope_snapshot == gate.reviewed_snapshot_digest` against `gate_snapshots[]`.
