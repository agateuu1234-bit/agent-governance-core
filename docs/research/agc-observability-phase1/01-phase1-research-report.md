# Phase 1 完整研究报告：AGC Workflow 执行监控现状调研与离线验证

## 一、核心问题结论

### 问题 1：AGC 当时实现、合并、部署了什么？现在本机能运行什么？近期有没有实际生成过分析报告？

1. **当时实现、合并与部署：**
   - `PR #15`（`WP-E2-1`，`feat(e2-mvp): Antigravity offline trace adapter & governance analytics`，合入 `main @ e6fa2600`，`2026-12-14T13:50:55Z`）：交付了 `agc_core/trace_adapter.py`（`agy_transcript` 与 `agy_stream_json`）、`agc_core/analytics.py`（Layer A 通用协议检查、Layer B 可选检查包 `agc-analytics-checks/v1`、报告 `agc-analytics-report/v1`、历史相关性守卫）、`agc_core/cli.py` 与 wrapper 透传、`examples/analytics/example-dev-checks.json`、`docs/ANALYTICS_E2_MVP.md`、`docs/VERIFICATION_WP_E2_1.md`。
   - `PR #16`（`WP-E2-2`，`feat(e2-mvp): Codex CLI offline adapter & cross-harness analytics`，合入 `main @ d4a8d47d`，`2026-12-14T15:34:22Z`）：扩展支持 `codex_rollout` 与 `codex_exec_json`、跨工具交接 `agc load` 重验、Seatbelt `.git`/`SQLITE_READONLY` 分离、条件 Shell 命令降级、`token_usage_by_session` 非汇总聚合，以及 `docs/VERIFICATION_WP_E2_2.md`。
   - **本机部署状态：** `v0.6-d4a8d47`（`installed_version: 0.6.0-e2-mvp-analytics`，`pinned_merge_commit: d4a8d47d9303542eac60880e547342b82e4d2def`）于 `2026-12-14T16:03:27Z`（北京时间 `2026-12-15 00:01–00:03`）完成本地部署，`~/.local/share/agc/current` 指向 `releases/v0.6-d4a8d47`，`~/.local/bin/agc` 包装器可用。
   - **未合并候选分支：** `PR #17`（`docs/wp-eff-01b-minimal-validation`）与 `PR #18`（`feat/wp-eff-02a-minimal-overhead`）处于 `OPEN` 状态，未合入亦未部署；其中未合入的 `WP-EFF-02A` 仅修改了 `resolve/load --compact` 与 `skills/agc-integration/SKILL.md`，并未改动 `trace_adapter.py` 或 `analytics.py`。
2. **本机当前仍可运行什么：**
   - 已部署 `~/.local/bin/agc` 在 Python `3.14.7` 下可正常运行 `trace`、`analyze`（JSON / Markdown / 多 `--input` 聚合 / `--checks` / `--redact-paths`）；仓库内 `tests/test_trace_adapter.py` + `tests/test_analytics.py` 共 `29/29` 单元测试全部通过（见 [03-verification-and-repro.md](03-verification-and-repro.md)）。
   - 但实测对当前运行环境（`agy 1.6.0`、`codex-cli 0.178.0`、`omp 19.1.1`、纯原生 MD+Skill 治理）存在明显兼容性与语义缺口。
3. **近期是否实际生成过分析报告：**
   - **在所检本地目录范围内未发现近期正式报告。** `.agc/evidence/wp-e2-1/` 与 `.agc/evidence/wp-e2-2/` 中最后一次生成分析报告的时间是 `2026-12-14 20:44`–`23:11`（`E2-MVP` 验收时），`~/.local/share/agc/` 内亦无后续分析报告产物。另需区分：`Prj_Review` `cf9c38b` 的 Git 合并、本机配置激活与各业务会话实际加载为三个独立事件；仅从已检查目录未见近期报告只能证明检查范围内无调用产物，不等于全局全时段未在其他临时目录执行。

---

### 问题 2：在不改变现有开发流程的情况下，能否从历史证据判断每个工作包应走哪些步骤、实际走了哪些、由谁执行，以及是否通过？

- **结论：不能由 AGC 单工具自动完成；若人工/脚本综合闭环日志 + GitHub PR/CI/提交历史，可准确判断「应走步骤」及「开发/测试/CI/合并」事实，但对「跨角色独立审查执行细节与 CEO 内部决策」仍存在结构性证据盲区。**
- 针对本次抽取的 4 个 `agateuu1234-bit/kline-trainer` 历史样本（严格区分并保留旧方案失败记录）：
  1. **应走哪些步骤：** 可通过当时生效的 `Prj_Review` 提交（`cf9c38b` / `a9d0e7a` / `4d15acf`）与各工作包状态文件/PR 范围准确判定。特别地，**WP-A8 原方案**执行于 `2026-12-17 05:05–10:26Z`（早于 `4d15acf` `2026-12-17 15:25Z` 合并的 V3 强制 UI 审查规则），故其 UI Product Experience Review 为 `NA`；而 **WP-A8 替代方案（PR #301）**、**WP-A9（PR #302）** 与 **WP-A10 不可变缓存（PR #303）** 均发生在 `4d15acf` 生效后，UI Review 均为 `MUST (UI)`。
  2. **实际走了哪些 & 是否通过：**
     - **WP-A8 原方案（未合入，8/8 阻断）：** 因为由 Antigravity（`46752c8b`）担任协调者且已闭环，可以从闭环日志直接核验其执行了 Plan Review（3 轮 `omp`）、实现/Debug（7 个 Antigravity 子代理 + 4 个核心 Worker 会话）、测试命令，以及 8 轮 Pre-PR Review（`r1`–`r6` 经 GLM→Kimi→Codex 回退后，于 `r7`–`r8` 升级至 `gpt-6.2-astra max` 并按规停在 `BLOCKED` 8/8，未建 PR、未合并）。
     - **WP-A8 替代方案（PR #301）、WP-A9（PR #302）、WP-A10 不可变缓存（PR #303）：** 均为 `DEC-011`（`a9d0e7a`）后的「Codex CEO + Antigravity Worker」架构。其代码实现、测试命令、Git 提交、PR 创建、CI 全绿（7/7 或 13/13）和最终合并均有 **独立强证据（`E`）**；但在已闭环的 22 个 Worker 日志中未见直接审查命令，而主 Codex CEO 会话 `01a2856d` 仍在活跃运行中（被严格非干扰规则跳过），且 `omp` 会话与临时视觉审查流未与 AGC 索引关联，因此**不能从这 22 个 Worker 日志反向证实全部独立审查都由 CEO 发起**，独立审查执行在严格非自述口径下只能记为 **`U`（证据不足，仅见 PR 正文与 `wp-a*-state.md` 协调者自述）**。另需注意：`#303` 视觉审查指向 `b8f1cd25` 而最终 HEAD 为 `bd6077d0`（其间有 4 个提交、14 个文件变化），版本漂移既不能自动判旧审查失效，也不能自动沿用覆盖，须评估变化是否影响被审行为。

---

### 问题 3：现有 AGC 能自动判断到哪一步？哪些需要人工核对，哪些无法判断？最小改进建议是什么？

- **现有 AGC 能自动判断：** 单会话内的 `read_file`/`write_file`/`edit_file`/`run_command` 基础事件、`agy_transcript` 与 `codex_rollout` 的基础会话级 Token 元数据、`--checks` 规则匹配到的本地测试命令退出码（需自定义规则去掉 `requires_resolved_workflow` 并适配 `swift test`/`xcodebuild`）。
- **需要人工/外部脚本核对：** 按工作包聚合分散的 CEO/Worker/Subagent 会话、对照 GitHub PR/CI/Commit SHA 与时间窗口确定适用步骤与治理版本、核验工作包跨天长会话中不同阶段的归属、识别被 `01a2856d` 复用的父线程前缀 Token 防止重复统计、核对重定向到 `/tmp/*.jsonl` 的 `omp` 审查真实输出与轮次。
- **当前无法可靠判断：** 服务端真实推理强度（`effort` 仅能观测请求参数）、模型是否被服务端静默路由/降级、活跃长会话未落盘收据前的行为、工具被用户拒绝审批（`rejected by user`）与命令执行失败的差异、纯靠 `SKILL.md` 读取推断的“规则遵循程度”。
- **最小改进建议：** 保持 AGC 为被动、零日常 AI 成本的独立观测器，优先在**不修改治理文件**的前提下修复解析与统计口径漏洞（适配 `agy 1.6.0`/`codex 0.178.0`、去除 `example-dev-checks` 对 `agc resolve` 的硬耦合、修复 `S9` 复审首轮短路 bug、区分 `approval_denied`、增加 `fork` Token 去重与 `omp` 基础解析器、引入 `gh pr/ci` 只读关联器），并建议仅在日志清理前留存极简脱敏结构化凭证（详见 [05-phase2-minimal-recommendations.md](05-phase2-minimal-recommendations.md)）。

---

## 二、AGC 已有能力复核与三态分类

### 2.1 三态核对结果（历史实现 / 本机当前可用 / 近期实际调用）

| 能力项 | 1. 历史上已实现并验收 | 2. 本机当前仍可使用 | 3. 近期（12-15 后）实际调用产出 | 实测备注 |
| --- | --- | --- | --- | --- |
| `agc trace` | 是（`PR #15/#16`） | **是** | **否** | `v0.6-d4a8d47` 实测可解析 `agy 1.6.0` 与 `codex 0.178.0` 日志 |
| `agc analyze`（JSON / Markdown） | 是（`PR #15/#16`） | **是** | **否** | 脱敏与基础报告格式正常；Verified Mode 需有效 `--source-root` |
| Antigravity CLI 日志解析 | 是（`agy 1.5.30`） | **部分兼容** | **否** | `agy 1.6.0` 新增 `update_steps`/`send_message`/`manage_task` 落入 `other` |
| Codex CLI 日志解析 | 是（`codex 0.171.0`） | **部分兼容** | **否** | `codex 0.178.0` 新增 `ContextCompaction`/`ImageView`/`McpToolCall`/`request_user_input_async` 未建模，存在多轮误判 `incomplete` 与 fork Token 重算风险 |
| OMP CLI 日志解析 | 否（明确列为未支持） | **按设计阻断** | **否** | 返回 `BLOCKED / UNSUPPORTED_TRACE_FORMAT` |
| 多输入日志聚合（`--input` 多次） | 是（`PR #15/#16`） | **是** | **否** | 实测 3 份 WP-A10 Worker 日志正常聚合为 39 机会项 |
| 自定义检查规则（`--checks`） | 是（`PR #15`） | **是（含缺陷）** | **否** | 默认 `example-dev-checks.json` 对原生 MD+Skill 全跳过或误判；且存在 R1 短路与审批拒批混淆缺陷 |
| Workflow 执行率计算（Layer A+B） | 是（`PR #15`） | **仅适配旧 AGC 流** | **否** | 纯 MD+Skill 流传 `--library` 会误报 `WRITES_WITHOUT_AGC_RESOLUTION` |

### 2.2 旧版 `agc resolve` 协议误判实证

1. **Raw Offline Mode（不传 `--library`）：** 对纯 MD+Skill 日志，`integration_skill_read` 与 `governance_resolution_or_recovery` 报 `U (NO_AGC_TRIGGER_OBSERVED_ON_WRITES)`，`cross_harness_reverification` 报 `AU (SAVED_HARNESS_UNAVAILABLE)`；而自带模板 `example-dev-checks.json` 中 `manifest_read_before_reviewer` 配置了 `requires_resolved_workflow: true`，直接返回 `NA (NO_RESOLVED_WORKFLOW)`，完全漏检原生流程的独立审查步骤。
2. **Verified Mode（传入 `--library`）：**
   - 传入生产 `INSTALL_MANIFEST.json` 的 `gov-pinned-b6657dc/skills` 时，因内部软链指向 `<PRJ_REVIEW>/skills`，触发 `BLOCKED / PATH_TRAVERSAL_BLOCKED`（`rel_path: engineering-quality/SKILL.md`）。
   - 传入仓库内 `examples/library`（`S10` 合成测试）时，`_check_governance_resolution` 对存在写操作且传入 `--library` 的原生 MD+Skill 会话直接判定 **`M (WRITES_WITHOUT_AGC_RESOLUTION)`**——实证确认了旧版协议对当前工作流的明确误判。

---

## 三、历史样本选取与治理版本基线

本次选取 4 个不重合样本（严格依据执行当期 `Prj_Review` 提交确定适用步骤，绝不用后续新规则追溯判定历史违规）：

| 样本编号 | PR / 工作包 | 执行时间（UTC） | 生效治理基线（`Prj_Review`） | 级别与适用性判定（判据） |
| --- | --- | --- | --- | --- |
| **样本 0（阻断对照组）** | **WP-A8 原方案**（未建 PR，8/8 阻断） | `2026-12-17 05:05Z–10:26Z` | `cf9c38b`（Git 合并时间；需与本机激活及会话实际加载时间分别核对）+ `a9d0e7a`（`DEC-011`，`04:07Z`） | W2/W3 级别未持久化记录（`AU`）；**早于 `4d15acf`（`15:25Z`），故 UI Review 为 `NA`**（若用 `4d15acf` 模拟则为 `MUST (UI)`） |
| **样本 1** | **PR #301 · WP-A8 替代方案**（筹码峰） | `2026-12-17 19:23Z–21:29Z` | `4d15acf`（`15:25Z` 起生效 V3 UI 审查与共享 `AGENTS.md`/`GEMINI.md`） | 涉及可见范围数值引擎与四套皮肤 UI；L3 Spec/Plan/Pre-PR + `MUST (UI)` |
| **样本 2** | **PR #302 · WP-A9**（自定义仓位） | `2026-12-17 21:30Z–23:25Z` | 同上（`4d15acf`） | `wp-a9-position-presets-state.md` 明确记录 `W2 / L2`；Brainstorming 与 Spec 为 `OPTIONAL (NA)`，Plan + 交互/UI `MUST (UI)` + Pre-PR `MUST` |
| **样本 3** | **PR #303 · WP-A10 不可变缓存基础**（仅该子任务） | `2026-12-18 07:09Z–14:38Z` | 同上（`4d15acf`） | `wp-a10-immutable-cache-state.md` 与 PR 明确记录 `W3 / L3`；含本地 `app.sqlite` 迁移与 M0.1 契约 `1.25` 升级，11 项步骤全适用（含 CODEOWNERS 门禁） |

---

## 四、Workflow 11 项流程与五级证据状态监控评估

基于实际回放结果，将 11 项步骤的当前自动识别能力与跨源核对结果归类如下（逐项证据见 [02-redacted-evidence-table.md](02-redacted-evidence-table.md)）：

1. **任务复杂度分级：** 当前治理允许仅在任务上下文口头声明（`workflow-routing §2`），不强制写固定结构字段。仅当写入 `wp-a*-state.md`（如 WP-A9 `W2 / L2`、WP-A10 `W3 / L3`）时可被脚本提取；否则落入日志正文语义（AGC `U`）。
2. **Brainstorming 与需求澄清：** `read_file("brainstorming/SKILL.md")` 仅证明**加载 Skill（第 2 级）**，无法区分真正澄清还是直接起草；是否完成用户澄清需结合对话输入/审批记录（WP-A8 替代的规格变更获批有状态文件记录，但 `01a2856d` 日志跳过故为 `U`）。
3. **Spec 编写及独立 Review / 4. Plan 编写及独立 Review：** 文档编写可通过 Git 提交与 `write_file("docs/superpowers/{specs,plans}/...")` 可靠判定（第 4 级）；**但在已闭环的 22 个 Worker 日志未见 `omp` 调用的条件下，因活跃主 CEO 会话 `01a2856d` 被跳过且无独立保存的审查输出流，样本 1–3 的独立审查环节无法与 PR 自述交叉核验（`U`）**。注意在原表将“编写”与“审查”合并为一格时，已存在的 Spec/Plan 编写证据会因审查未验证而被总体记为 `U`（见 `02` 报告拆分辅表）。而在 Antigravity 自协调的 WP-A8 原方案（`46752c8b`）中，则直接观察到 `omp-plan-r1..r3` 完整调用序列。
5. **实现与 Debug：** 在 Worker 闭环日志与 GitHub 提交中可高度可靠识别（`edit_file`/`write_file`、Commit SHAs、作者）。
6. **测试及 Verification Before Completion：** 临时规则适配 `swift test|xcodebuild|pytest` 后，可在 Worker/Subagent 日志中识别 `run_command` 退出码与 `last_write_seq` 时序；但需注意**跨会话测试**（Worker A 改代码、Codex 子会话 B 或 GitHub CI 跑最终全量测试）在单会话视角下会被误判为缺少 `after_last_write` 测试。
7. **UI Product Experience Review：** 在 `review-models.yaml` v1.8.3 下通过 `codex exec ... -m gpt-6.3-astra` 与 `-i`/媒体工具调用识别。**当前实测缺陷：** `example-dev-checks.json` 的 `disallow_command_regex: "codex\\s+exec\\s+-s\\s+read-only"` 与 `review-models.yaml` 中 `codex_visual_review` 使用 `--sandbox read-only` 存在潜在匹配冲突（视写 `-s` 还是 `--sandbox` 而定）；同时 `codex 0.178.0` 的 `ImageView` item 未被 `trace_adapter.py` 提取，且审查后原始媒体与流文件会依规删除，**视觉证据存在性与时间序列完整性目前无法由 AGC 事后校验**。
8. **Pre-PR 独立 Review：** 存在两重障碍：（1）`omp` 命令常通过重定向 `> /tmp/...jsonl` 输出，AGC `command_output_preview` 看不到 `PASS` 只能给 `U`；（2）`01a2856d` 活跃跳过与 `omp` 会话日志（`~/.omp/agent/sessions/*.jsonl`）未被 AGC 解析，使 `PR #301–#303` 只能停留在 PR 正文辅证（低/中可信度）。
9. **PR 创建 / 10. CI / 11. 满足条件后的合并：** **通过 GitHub 只读 API（`gh pr view`）可 100% 确定性核验**（PR 编号、时间、Reviewed HEAD SHA vs Merge Commit SHA、`statusCheckRollup` 全量结论），而 AGC 本身完全没有接入 GitHub API。

---

## 五、CEO 与 Worker 职责监控能力评估（10 项指标与目标架构）

结合 4 样本的闭环日志分析，对 10 项职责指标的可观测性评估如下：

| 指标 | 能否可靠自动识别 | 实证发现与当前边界 |
| --- | --- | --- |
| 1. Codex CEO 直接写业务代码次数 | **部分可识别（受活跃日志限制）** | 已闭环早期 CEO 会话 `01a28341` 可检出 `apply_patch` `.swift`/`.py` 次数（实测 `patch=0`）；当前活跃 CEO `01a2856d` 被跳过无法直接计数，但通过 Git 提交时间线与全部 Antigravity Worker 日志可间接观察业务写集中于 Worker 会话（样本 1–3） |
| 2. CEO 直接实现 / Debug / 测试情况 | **部分可识别** | 闭环子会话与早期 `01a28341` 可统计 `exec` 中的 `xcodebuild`/`swift test`；`01a2856d` 跳过故样本 1–3 内部执行次数未知（仅通过派生验证子会话 `01a28575-*` 可见 CEO 委派 Codex 子代理做验证/复现） |
| 3. Codex 原生 Subagent 创建及追加派工 | **仅在闭环时可识别，当前 AGC 存在漏计** | 在已闭环 `01a28575-4b4b/ca2f`、`01a2858c`、`01a28655-*` 的 `session_meta.source.subagent.thread_spawn` 中可直接看到 `Boole`/`Rawls`/`Euler`/`Darwin`/`Bacon` 等角色；但 `trace_adapter.py` 会把同 `agent_thread_id` 的多次 `SubAgentActivity` 去重为 1 次，且忽略 `send_message` / `followup_task` / `wait_agent`，导致**追加派工次数完全丢失** |
| 4. Antigravity Worker 派发与实际完成 | **可从 Orca 消息痕迹间接统计，缺权威派工账本** | 样本 2（`9dff6523`、`63e0803b`、`bb058d51`、`669f2efb`、`0e30ad9c`）与样本 3（13 个 Worker 会话）均可见 `orca orchestration send` 与 `[Orca]` 提示；但无 Orca 只读派工 ID 映射时，只能按时间戳与 `docs/superpowers/*` 路径聚类，无法证明“每次派发 100% 对应完成” |
| 5. Antigravity Worker 自身调用原生 Subagent | **已实现且实测通过** | `trace_adapter.py` 直接解析 `invoke_subagent`：`46752c8b`（旧协调者）检出 `7` 次（`research`×4、`swift-implementer`×2、`swift-verifier`×1），样本 1–3 的 22 个 Antigravity Worker 会话检出 **`0` 次** |
| 6. Spec/Plan/代码/测试/验证实际编写者 | **需跨日志 + Git 核对，当前 AGC 单日志不可见** | 通过 `write_file`/`edit_file` 与 `git log` 作者/时间戳可高可信归因（样本 1–3 的 Spec/Plan/业务代码均在 Antigravity Worker 日志内写出） |
| 7. 独立 Reviewer 由 CEO 还是 Worker 发起 | **闭环日志可识别，样本 1–3 待证** | 样本 0（`46752c8b`）由 Antigravity 协调者发起 62 次 `omp` 命令；样本 1–3 已闭环的 22 个 Antigravity Worker 会话中未命中 `omp`/`codex exec`/`agy` 调用（唯一 `86abd14a` 为另一并行支线会话），但因主 CEO 会话 `01a2856d` 被跳过，只能确认上述 22 份 Worker 日志未命中，**不能直接证实“全部审查均由 CEO 发起”** |
| 8. 技术阻塞由谁解决 | **当前主要靠状态文档自述，无法自动判定** | 日志可见返修与重测，但是由 CEO 裁决方案（如 WP-A8 改用有限精度）还是 Worker 自主定位，需要跨对话语义与用户交互关联，确定性规则无法可靠判断 |
| 9. CEO 是否将本可自主裁决问题提交用户 | **无法自动判断** | `codex 0.178.0` 的 `request_user_input_async` 工具可计数（如 `01a28341` 有 `9` 次），但“是否本可自主裁决”属于治理语义判断，确定性程序无法裁定 |
| 10. 用户实际介入次数及原因 | **部分可观测（须区分真实人类介入与 Orca 注入）** | **重大陷阱：** 在 Antigravity Worker 日志中，Orca 转发的调度指令也记录为 `USER_INPUT`（如 WP-A9 `669f2efb` 显示 `U=15` 但实为 `15/15` Orca 派发；WP-A10 `fd5ffbff` `U=6` 为 `6/6` Orca 派发）。直接统计 `USER_INPUT` 会将 Orca 协调消息误报为人类介入！ |

**目标架构识别评估：** 在当前已闭环子集中，可以观察到部分「Codex 验证子会话（`01a28575-*`/`01a2858c`）+ Antigravity Worker 集群写 Spec/Plan/代码并跑本地测试 + 22 个 Worker 日志未命中直接审查命令」的分工形态；但由于主 CEO 会话 `01a2856d` 活跃跳过、不能确认 CEO 是否零编写或是否由其发起全部审查，且 Orca 派工账本未只读对接，目前仍无法在闭环日志内自动闭合“CEO → Worker → Reviewer → Astra 6.3 UI Review”的完整因果链。

---

## 六、Reviewer 监控能力评估（10 项维度）

1. **实际 Review 等级（L1–L3 / UI）：** PR 正文与状态文件显式声明，但 CLI 命令参数本身不携带 `L1/L2/L3` 标签，需结合模型档位（`review-models.yaml`）或状态记录推断。
2. **模型与推理强度：** 客户端请求参数（如 `--model kimi-code/k3.1-pro --thinking max`、`gpt-6.2-sol medium`、`gpt-6.3-astra`）可在发起命令中观测；**服务端实际执行的推理强度目前无法从客户端遥测独立证明**（`PR #301–#303` 均如实标注“服务端型号和推理档位未独立回显”）。
3. **独立性要求：** 需依据实质作者的**模型家族**（如 `gemini`/`anthropic`/`openai`/`moonshot`/`zhipu`）进行跨家族排除，**不能仅凭 CLI/平台名称（如 `antigravity` 也托管 `claude-opus-5-5-high`）直接一刀切排除整个平台**；目前 AGC 尚无“实质作者模型家族 → Reviewer 模型家族”校验表。
4. **模型替换、降级或资源池切换：** 在已闭环协调者日志（如 `46752c8b`）中可清晰观测 `glm-5.3`（exit 1）→ `k3.1-pro`（exit 1）→ `gpt-6.2-sol`（exit 0）→ `gpt-6.2-astra` 升级序列；`01a2856d` 活跃跳过导致样本 1–3 该序列暂时不可观测。
5. **审查轮次、Critical/Major/Minor 数量与关闭情况、返修与复审完整性：** 仅当解析 `omp` 输出 JSONL 或读取结构化 Review 账本时才可提取；若 `omp` 重定向至 `/tmp/*.jsonl` 且事后清理，则离线状态仅剩 PR 正文汇总。
6. **Review 超限、停滞与恢复：** 样本 0（`46752c8b`）直接可观测到第 7–8 轮升级 `astra max` 后停机；样本 1–3 未触发超限。
7. **UI 审查是否实际调用 Astra 6.3 及视觉证据完整性：** 仅凭客户端命令可见 `-m gpt-6.3-astra` 与 `-i`/读帧行为（若 CEO 日志已闭环），**但视觉帧数量、时间序列覆盖率及是否真为运行态截图，因临时截图与流事件依规清理，事后无法通过 AGC 复验**。
8. **命令发起后审批被拒 vs 真正执行（关键测试结论）：**
   - 样本 3（`PR #303`）明确记录“两次早期外发安全审批拒绝均在实际模型调用前发生”。
   - 实测当前 AGC（`S7_reviewer_approval_denied_agy` / `_codex`）**无法区分二者**：`_is_native_sandbox_text` 未包含 `"rejected by user"` / `"approval denied"` 模式，导致被拒审批被归为普通 `command_failed` 进而判定 **`M (COMMAND_FAILED_OR_STALE)`**，与 Reviewer 真正执行并失败混淆！

---

## 七、Token 与资源消耗监控能力评估

1. **各角色当前可观测性：**
   - **Antigravity Worker / 协调者（`agy_transcript`）：** 原生记录每轮 `input_tokens`、`output_tokens`、`cache_read_tokens`（排除 `CHECKPOINT`），可稳定提取（如样本 0 协调者 `46752c8b`：`3.99M` 输入 / `455K` 输出 / `96.68M` 缓存读取；样本 3 13 个闭环 Worker 合计：`5.64M` 输入 / `1.36M` 输出 / `216.50M` 缓存读取）。**不支持**独立 `reasoning_tokens` 拆分与按阶段归因。
   - **Antigravity 原生 Subagent：** 未见独立可检索 Token 流，仅能在主会话统计 `invoke_subagent` 调用次数，子会话内部消耗对当前 AGC **不可见（未知）**。
   - **Codex CEO / Subagent（`codex_rollout 0.178.0`）：** 原生日志实际记录了 `input_tokens`（含 `cached_input_tokens`）、`cached_input_tokens`、`output_tokens`（含 `reasoning_output_tokens`）、`reasoning_output_tokens`、`total_tokens`、上下文峰值（单轮 `last_token_usage.input_tokens`）与 `ContextCompaction` 次数。**但 AGC 当前只提取了前 3 项，丢弃了 `reasoning_output_tokens`、上下文峰值与 `0.178.0` 的 `compacted`/`ContextCompaction` 压缩计数。**
   - **Kimi / Codex / Astra 独立 Reviewer：** 依 `review-routing` 运行于临时非持久化模式（`--no-session` / `--ephemeral`）且事后删除原始流文件，除非协调者将脱敏用量写入记录，否则事后 **不可观测（未知）**（注：`codex-auto-review` 实为 Codex 内部 `guardian` 边车进程，非独立外部 Reviewer）。
2. **重复统计与口径陷阱（已实测证实）：**
   - **Codex Fork 继承陷阱：** `01a28575-4b4b`（`87.17M`）、`01a28575-ca2f`（`105.42M`）、`01a2858c`（`24.83M`）及 `01a286a3`（`153.30M`）均在其 rollout 中嵌入了父会话 `01a2856d` 的历史 `token_count` 快照，直接求和会**构成严重的重复统计风险**（具体重复倍数须在逐会话增量提取与上下文重置边界核实后再确定，不在无增量基线时直接断言固定倍数）。而 `01a28655-2aee`（`754K`）与 `01a28655-56c2`（`1.73M`）未嵌入父快照，仅反映子线程增量。
   - **跨厂商口径不可混加：** Antigravity `input_tokens` 不含 `cache_read_tokens`；Codex `input_tokens` 包含 `cached_input_tokens`，`output_tokens` 包含 `reasoning_output_tokens`。二者及订阅额度变化均必须分列保留，绝不能从 Token 推算套餐百分比。
   - **执行耗时 vs 等待耗时：** 仅可通过时间戳间隔近似估算，遇到并发 Worker、后台命令或人工等待时，无法从日志精确拆分纯执行耗时与等待耗时。

---

## 八、统计口径验证与指标 A / B（样本范围 `n=4`）

经 10 场景合成正反测试（见 [03-verification-and-repro.md](03-verification-and-repro.md)）与 4 个真实样本严格口径核算（不含无证据推测，不外推全项目成功率）：

- **A. Workflow 合规情况（4 个样本，每样本 11 步骤，合计 `Total = 44` 项）：**
  - `E = 21`，`M = 0`，`U = 15`（其中样本 0 含 `1` 项，样本 1–3 共含 `14` 项：`6 + 3 + 5`），`A = E + M + U = 36`；`NA = 6`，`AU = 2`。
  - **流程执行率（`E / A`）：** `21 / 36 = 58.33%`（若仅计三个已合并样本 `PR #301–#303`，则为 `17 / 31 = 54.84%`，其中 `E=17, U=14, NA=2`；不同治理版本评估**不得使用不同分母**直接比较。低值主因是 `01a2856d` 活跃跳过与 OMP 日志未解析导致 `U` 占比高，且原表将 Spec/Plan 编写与审查合在一格进一步遮蔽了已完成的 L4 编写证据，见 `02` 拆分辅表）。
  - **确认遗漏率（`M / A`）：** `0 / 36 = 0.00%`
  - **证据不足率（`U / A`）：** `15 / 36 = 41.67%`
  - **证据覆盖率（`(E + M) / A`）：** `21 / 36 = 58.33%`
  - **全部必要步骤均有独立执行证据的工作包比例：** `0 / 4 = 0.00%`
  - *(注：全样本 `15` 个 `U` 中，样本 0 阶段 1 与样本 3 阶段 2 无 PASS/批准自述；其余集中在样本 1–3 的 `13` 项存在协调者自述或部分声明——其中 12 项为 Spec/Plan/UI/Pre-PR/Clarification 的明确 PASS/批准自述，1 项为样本 1 阶段 1 的部分 L3 声明，逐格对应见 `02-redacted-evidence-table.md`。自述不与实证 `E` 混同。)*

- **B. 自主交付情况（样本范围 `n = 4` 次选定历史工作包尝试 / `3` 个独立工作包）：**
  - **选定尝试的合入比例（交付尝试比）：** `3 / 4 = 75.00%`（样本 0 WP-A8 原方案按规 8/8 `BLOCKED` 停机，属**合规阻断**，不计为违规且不与 PR #301 重复统计；另 `#303` 正文提及两份未纳入本次样本的 `8/8` 封存旧规格，故 `3/4` 仅指本次选定 4 次尝试中的合入比例，不代表项目全量交付率）
  - **按去重工作包的最终交付率（选定 3 个工作包）：** `3 / 3 = 100.00%`（WP-A8 经 PR #301 交付、WP-A9 经 PR #302、WP-A10 缓存基础经 PR #303）
  - **无需额外人工介入的自主交付率 & 技术阻塞自主解决率：** **当前部分未知（`Unknown`）**——样本 0 可观测 `U=4` 轮次输入；`#303` 正文明确记录了 2 次在模型实际调用前被拒的外发安全请求（后取得项目范围具体授权，不应把 2 次拒批当成 2 次用户批准），以及在协调会话中作出的 M0.1 CODEOWNERS 确认（`reviews: []`，并非 GitHub `APPROVED` 审查事件）；样本 1–3 期间在 `01a2856d` 内发生的其余 `request_user_input_async` 次数因活跃日志跳过不可得。
  - **Review 轮次与阻断：** 样本 0 实证观测 Plan 3 轮 + Pre-PR 8 轮（1 次 gate 阻断）；样本 1–3 由 PR/状态文档报告每门禁 2–5 轮、阻断门禁 0 次（有待 `01a2856d` 闭环后核验）。

---

## 九、能力现状六级总表

| 能力状态等级 | 涵盖项 |
| --- | --- |
| **1. 已实现且当前实测通过** | `agc trace` / `agc analyze` 离线单/多输入解析与聚合、`--redact-paths`、JSON/Markdown 输出、Layer A 协议检查、`agy_transcript` 基础事件与每轮 Token、`codex_rollout` 现代 `CommandExecution`/`FileChange` 与去重累积 Token、OMP fail-closed 拒识 |
| **2. 已实现但当前存在兼容性问题** | `agy 1.6.0` 新增工具归类（落入 `other`）、`codex 0.178.0` 新增记录与压缩/推理字段、单轮 `turn_aborted` 误判多轮会话 `incomplete`、fork 嵌父 `token_count` 重复统计风险、`--library` Verified Mode 外部软链报 `PATH_TRAVERSAL_BLOCKED`（保留安全边界）、Layer B `command_match`/`reviewer_audit_match` **5 项判决/轮次/否定前缀/审批拒批缺陷**（`R1` 短路、`R1 PASS` 掩盖后续 `R2 CHANGES_REQUIRED`、末次改后未复审仍沿用旧 `PASS`、否定前缀 `"Not a PASS. Verdict: CHANGES_REQUIRED"` 误判 `E`、启动审批被拒误判 `M`）、压缩日志（`transcript.jsonl`）导致 `M→U` 降级 |
| **3. 可通过现有自定义规则实现** | 脱离 `agc resolve` 硬依赖、适配 `swift test`/`xcodebuild`/`pytest`、检验 `docs/superpowers/{specs,plans}/` 产物生成、对 `SKILL.md` 读取强制 `epistemic_cap: "U"` |
| **4. 必须修改 AGC 才能实现** | `omp` 会话解析器、审批被拒（`rejected by user`）识别与独立分类、Reviewer 多轮终轮复审与 `require_after_last_write`、Codex fork 增量 Token 去重与 `guardian` 过滤、后台命令/重定向输出关联、跨会话/跨工具/GitHub PR-CI-SHA 工作包级关联、Antigravity `[Orca]` 注入消息与真实人类输入分离 |
| **5. 必须补充上游证据才能实现** | 活跃长会话及临时审查流清理前的最小化脱敏结构化凭证（收据）、任务显式 `work_package_id` 与 `W1/W2/W3` 归属标签、Astra 6.3 视觉覆盖轻量校验凭证、Orca 派工→完成只读导出清单 |
| **6. 当前无法可靠判断** | 服务端实际推理强度、服务端隐性路由/降级、读取规则后的主观认知遵从度、未落盘/仍活跃会话内部实况 |
