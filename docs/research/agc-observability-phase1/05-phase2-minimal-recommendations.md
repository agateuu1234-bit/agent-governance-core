# Phase 2 最小化集成建议（暂不实施）

> **原则边界：** 本方案仅作为调研输出供评审，**本轮不修改任何源码或治理规则**。核心设计坚持：**Prj_Review 继续唯一负责治理规则定义（SSOT），AGC 退位并聚焦为独立、被动的本地确定性可观测性验证器**；不引入新管理层级、不新增日常审批门禁、不增加日常 AI 模型调用，绝不把 AGC 设为 Agent 执行任务的强制前置依赖。

---

## 一、八项研究方向评估

| 方向 | 可行性 | 最小化落地评估 |
| --- | --- | --- |
| **1. AGC 作为独立、被动可观测性工具** | **高（推荐）** | 保持 `agc trace` / `agc analyze` 零常驻、纯本地读取闭环日志与交付产物；彻底解耦 `agc resolve` 运行时侵入 |
| **2. Prj_Review 管规则、AGC 管执行验证** | **高（推荐）** | 明确双方职责边界：AGC 不定义 W1/W2/W3 或审查矩阵，仅按外部轻量规则包与 GitHub 客观交付件做确定性核验 |
| **3. 仅用本地确定性程序，零日常模型成本** | **高（推荐）** | 继续坚持 100% Python 标准库规则引擎 + 外部 CLI 只读查询（`gh`），`$0.00` 增量模型消耗 |
| **4. 复用现有日志、审查账本与 PR/CI 信息** | **高（推荐）** | 复用 `transcript_full.jsonl`、`codex_rollout`、`~/.omp/agent/sessions`、`docs/superpowers/state/*.md` 及 `gh pr view` JSON，不要求 Agent 额外填表 |
| **5. 原始日志清理前保留脱敏结构化执行凭证** | **高（重要缺口缓解）** | 当前 `review-routing §5` 已有标准化审查记录格式，V4.1 治理亦规划留存审查记录；**应优先复用已有/V4.1 拟保留的结构化审查记录而不额外造账**。在原始流清理前保留最小脱敏凭证可显著提升覆盖度，但仍不能保证消除全部盲区（如未回显的服务端档位与未留存媒体内容） |
| **6. 按工作包完成 / 每日 / 每周出报告** | **高** | 以「PR 合并/关闭事件」或「每日/周定时批处理（严格跳过 `<2h` 活跃日志）」聚合生成脱敏 Markdown/JSON 报告 |
| **7. 跨项目复用，不针对 K-Line 写死** | **高** | 测试命令、产物目录等项目特性均保留在可插拔 `--checks` checkpack 中（如 `swift`/`xcodebuild` 仅作 iOS 示例模板，不硬编码进 `agc_core`） |
| **8. 对比不同治理版本前后效果变化** | **高** | 按时间窗口绑定 `Prj_Review` Git Commit SHA（如 `cf9c38b` vs `a9d0e7a` vs `4d15acf`），输出多期 `exec_rate`/`miss_rate`/介入次数与分厂商 Token 趋势对比 |

---

## 二、分层建议：不改治理 vs 需补充上游证据

### 2.1 完全不改现有治理文件的改进项（AGC 侧自身修复与增强，零治理侵入）

以下 7 项可在完全不触碰 `Prj_Review`、`GEMINI.md`、`AGENTS.md`、`SKILL.md`、`review-models.yaml` 的前提下直接修复本次实测发现的故障：

1. **解除 Layer A 对 `agc resolve` 的强制耦合（保留旧协议与路径安全边界）：** 为纯原生 `MD + Skill` 治理提供**单独的适用性判定模式（`native_md`）**，而旧版 AGC 协议工作流仍保留原有的 Layer A 校验逻辑；禁止 `--library` 在纯原生会话无关联时产生 `WRITES_WITHOUT_AGC_RESOLUTION` 误报。同时，**必须完整保留 `_check_single_asset_ref` 的 `.is_relative_to(base)` 路径越界保护**，不得通过削弱路径越界检查解决软链阻塞。
2. **修复 `analytics.py` 已知统计逻辑 Bug：**
   - 修复 `_eval_layer_b_command_match` 在首轮非 `PASS` 时立即 `return` 导致忽略后续复审 `PASS` 的 Bug（`S9`），并支持 `reviewer_audit_match` 的 `require_after_last_write`（或审查覆盖最新代码写入）。
   - 分离「已执行但失败（`Executed_Failed`）」与「未执行（`M`）」。
   - 避免将 `command -v omp` / `--help` / `--version` 预检命令匹配为真实 Reviewer 调用。
3. **适配 `codex 0.178.0` 与 `agy 1.6.0` 最新日志格式：**
   - Codex：`turn_aborted` 仅作用于当轮而非将已完成的后续多轮会话强标为 `incomplete`；识别 `compacted` 与 `ContextCompaction`；提取 `reasoning_output_tokens` 与单轮上下文峰值；**将 `codex-auto-review`（`guardian`）边车在工作流校验中单列区分但保留其资源消耗统计**；对含 `forked_from_id` 的子会话按分叉时间点增量扣除父会话前缀 Token，防止重复统计；解析 `request_user_input_async`、`ImageView`、`McpToolCall`、`send_message`/`followup_task`。
   - Antigravity：映射 `update_steps`、`send_message`、`manage_task`、`define_subagent`；过滤 `[Orca]` 注入型 `USER_INPUT`，避免虚增人类介入统计；优先索引 `transcript_full.jsonl` 避免 `transcript.jsonl` 截断降级。
4. **增加审批拒批识别（`S7`）：** 在 `_is_native_sandbox_text` 或独立 `approval_denied` 类中识别 `"rejected by user"` / `"approval denied"`，明确区分「发起但审批被拒（未实际执行）」与「实际执行并失败」。
5. **增加只读 GitHub PR/CI 关联器（可选模块）：** 通过只读 `gh pr view` 输出的 JSON 将 `headRefName`、Commits、CI `statusCheckRollup`、`mergeCommit` 与对应工作包窗口的闭环本地日志关联，自动核验阶段 9–11。
6. **引入「工作包聚合视图」替换单会话误判：** 在多输入分析中区分「协调者会话 / Worker 会话 / 验证子会话」，不再对单个编码 Worker 误报“未写 Spec”或“未调用 Reviewer”。
7. **提供轻量 `omp` 只读 JSONL 解析器（可选）：** 解析 `~/.omp/agent/sessions/*.jsonl`（`model_change`、`model_usage`、`message`），消除本地已落盘 OMP 会话完全黑盒的状态。

### 2.2 若要补齐剩余盲区，确需上游补充的最小证据（仅记录缺口，不擅改治理）

即使 AGC 侧全部修完，**以下 3 项关键信息在现有运行模式中根本未稳定落盘**，若未来希望实现端到端高覆盖自动化统计，需由上游做极轻量补充（依然不设新审批、不写长篇表单）：

1. **临时审查与视觉审查的最小结构化收据（解决最大盲区）：**
   - **缺口：** `omp` 非持久化审查流（`--no-session`）及 Astra 6.3 视觉审查截图/事件在审查后被依规删除，且长寿命 CEO 会话（如 `01a2856d`）在未结束前无法被非干扰工具读取。
   - **最小建议（优先复用，不额外造账）：** 直接消费 `review-routing §5` 既有文本块与 Governance V4.1 拟保留的结构化审查记录；仅在调用方确无持久记录时，可选由调用脚本在清理前导出 `<2 KB` 脱敏收据（阶段、Reviewed SHA、请求 vs 观测模型、退出码、轮次、结论、`C/M/m` 计数）。仍无法覆盖服务端未回显档位。
2. **工作包 ID 与 W 分级的轻量可机读锚点：**
   - **缺口：** 当前仅部分 `wp-a*-state.md` 写了 `W2/W3`，其余靠散落文本或文件名猜；跨包长会话难以按工作包切片。
   - **最小建议：** 仅在现有状态文件头部或分支名/PR 模板保留 1 行机器可读标头（如 `WP: WP-A10 | Level: W3 | Tier: L3`），无需新建文档。
3. **Orca 派工→完成只读汇总导出：**
   - **缺口：** 目前只能从 Worker 日志里的 `[Orca]` 文本和 `orca orchestration send` 反推派工关系，无法可靠核对“派发总数 vs 完成总数”。
   - **最小建议：** 由 Orca CLI 提供只读 `--json` 历史任务列表导出（仅针对已结束工作树，不唤醒活跃 Worker）。

---

## 三、建议的 Phase 2 最小实施范围

建议将 Phase 2 严格收敛为 **1 个轻量级 W2 工作包（纯 Python 本地离线工具增强，不改动治理文件与现网配置）**：

1. **P2-1（核心必做）：** 升级 `trace_adapter.py` 支持 `agy 1.6.0` + `codex 0.178.0`（含 `turn_aborted` 轮次修复、`ContextCompaction`、`reasoning_output_tokens`、上下文峰值、审批拒批识别、Fork Token 去重、`guardian` 剔除、`[Orca]` 用户消息区分）。
2. **P2-2（核心必做）：** 修复 `analytics.py` 首轮短路（`S9`）、去除 `--library` 对纯 MD+Skill 的 `M` 误报、支持工作包级多会话聚合角色区分（Coordinator / Worker / Subagent）、提供通用开发检查包模板（支持 `swift test`/`xcodebuild`/`pytest`/`npm test`）。
3. **P2-3（低成本高收益增强）：** 新增独立只读模块 `agc bundle` / `agc report-wp`，支持以「`gh pr view --json` + 闭环本地日志目录（严格跳过 `<2h` 活跃文件）」为输入，一键输出脱敏的工作包级 A/B 指标表与能力覆盖报告。
4. **明确不纳入 Phase 2（Non-Goals）：** 不改 `Prj_Review` 治理文档、不强制 Agent 调用 `agc resolve`、不构建常驻守护进程/数据库/Web 仪表盘、不强推自定义 Hook 拦截开发流、不对未授权业务项目进行在线侵入监控。
