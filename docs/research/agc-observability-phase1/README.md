# AGC Phase 1：Workflow 执行监控现状调研与离线验证

- **研究分支（仅本地，未推送/未建 PR/未合并）：** `research/agc-observability-phase1`（基于 `main @ d4a8d47`）
- **调研时间：** `2026-12-18`
- **增量现金支出：** `$0.00`
- **隐私与非干扰核验：** 全部产出均经脱敏处理（`HOME_PATH_HITS = 0`，无原始会话正文、无私有源码、无凭据或个人信息）；活跃 K-Line Trainer 会话及工作区零接触（采用 2 小时无更新非干扰采样截止线跳过含 `01a2856d` 在内的 5 个活跃 Codex 日志与 18 个 Antigravity 会话——注意 2 小时无更新仅作非干扰隔离线，无终态佐证时不证明会话已结束）；全部受保护治理与部署文件 SHA-256 前后 `100%` 一致。

---

## 一、核心研究结论速览

### 1. AGC 实现了什么、现在能跑什么、近期用过吗？
- **已合并部署：** `PR #15`（`WP-E2-1`）与 `PR #16`（`WP-E2-2`）已合入 `main` 并部署至本机 `~/.local/share/agc/releases/v0.6-d4a8d47`（`0.6.0-e2-mvp-analytics`）；`PR #17` 与 `PR #18`（`WP-EFF-01B`/`02A`）仍处于 `OPEN` 未合并未部署状态。
- **本机仍可运行：** `~/.local/bin/agc trace`、`agc analyze`（JSON / Markdown / 多输入聚合 / `--checks` / `--redact-paths`）及 `tests/test_trace_adapter.py` + `tests/test_analytics.py`（`29/29` 单元测试）在 Python `3.14.7` 下均可正常离线运行；但对 `agy 1.6.0` 与 `codex-cli 0.178.0` 新增工具/字段存在兼容性缺口，对 `omp/19.1.1` 会话日志按设计 fail-closed 返回 `UNSUPPORTED_TRACE_FORMAT`。
- **近期实际使用：** **在所检 `.agc/evidence/` 与 `~/.local/share/agc/` 目录范围内，自 `2026-12-15` 以来未发现正式分析报告。** 唯一一次本地使用记录是 `2026-12-14` `WP-E2-1`/`WP-E2-2` 验收验证产物；`2026-12-15`（`Prj_Review` `cf9c38b` Git 合并、本机激活与会话实际加载分别核对）退回纯原生 MD + Skills 后，AGC 监控处于闲置状态。

### 2. 能否在不改开发流程下判断「应走步骤 / 实际走了 / 谁执行 / 是否通过」？
- **仅靠原版 AGC 自动判断：不能。**
  - 原版默认规则耦合 `agc resolve`/`agc load`（`requires_resolved_workflow: true`），对当前纯 MD+Skill 任务会导致 Layer B 审查与测试检查退化为 `NA`，传 `--library` 更会触发 `WRITES_WITHOUT_AGC_RESOLUTION` 误报，且 `example-dev-checks.json` 硬编码 `unittest|pytest`，完全不识别 `swift test` / `xcodebuild`。
- **结合临时检查规则 + 确定性日志解析 + GitHub PR/CI 离线回放：部分可自动识别，部分需人工/脚本辅助核对，部分因证据隔离或缺失暂时无法判断。**
  - **可客观判断：** 开发实现（Git 提交 + Worker 写文件）、局部测试执行（`swift test`/`xcodebuild`/`pytest`）、PR 创建、CI 检查与合并状态、旧方案（Antigravity Coordinator `46752c8b`）的 `omp` 审查轮次与失败回退/升级链路、Antigravity 与闭环 Codex 子会话的基础 Token 消耗。
  - **不可可靠自动判断（当前样本）：** 在 `DEC-011`（`2026-12-17`）之后采用「Codex CEO + Antigravity Worker」的任务（`PR #301`、`#302`、`#303`）中，已闭环的 22 个 Worker 日志中未见直接审查命令，而长生命周期主 CEO 会话 `01a2856d` 仍处于活跃状态被非干扰规则跳过，且 `omp` 与 Astra 6.3 视觉审查多在临时流后清理，导致 Spec/Plan/UI/Pre-PR 审查执行本身在离线闭环日志中无法独立复核（`U`），不能仅凭 22 份 Worker 日志零命中就证实全部审查由 CEO 发起。另见 [06-external-review-reconciliation.md](06-external-review-reconciliation.md)。

### 3. 能力六分法总览

| 分类 | 代表能力 |
| --- | --- |
| **已实现且当前实测通过** | `agc trace` / `agc analyze` 离线单/多输入解析与聚合、`--redact-paths`、JSON/Markdown 报告、Layer A 协议检查、`agy_transcript` 基础工具与每轮 `input/output/cache_read` 提取、基础 `codex_rollout` 解析、`omp` fail-closed 拒识 |
| **已实现但当前存在兼容性问题** | `agy 1.6.0` 新工具（`update_steps`/`send_message`/`manage_task` 落入 `other`）、`codex 0.178.0`（`compacted`/`ContextCompaction`/`ImageView`/`McpToolCall`/`request_user_input_async` 未建模、单轮 `turn_aborted` 判整会话 `incomplete`、`reasoning_output_tokens` 丢失、fork 子会话嵌父 `token_count` 重复统计风险）、Verified Mode `--library` 对外部软链报 `PATH_TRAVERSAL_BLOCKED`、Layer B 首轮 `MISSING_VERDICT_OUTPUT` 短路忽略复审 `PASS` |
| **可通过现有自定义规则实现** | 脱离 `agc resolve` 依赖（去掉 `requires_resolved_workflow`）、适配 `swift test`/`xcodebuild` 测试命令、校验 `docs/superpowers/{specs,plans}/` 产物写入、检测 `workflow-routing`/`review-routing` 暴露上限（`epistemic_cap: "U"`） |
| **必须修改 AGC 才能实现** | `omp` 会话解析器、审批被拒（`rejected by user`）与执行失败区分、多轮审查终轮通过/返修后复审（`require_after_last_write` on reviewer）、`codex_rollout` fork 前缀去重与 `guardian` 剔除、多会话/多角色（CEO↔Worker↔PR）跨日志关联、后台任务 `exit_code=None` 与重定向产物解析 |
| **必须补充上游证据才能实现** | 活跃长会话结束前/清理前的脱敏结构化执行凭证（或 `omp`/`codex exec` 审查收据保留）、显式任务级工作包 ID/W 分级标记、UI 视觉审查介质覆盖与 Astra 调用轻量收据、Orca 只读派工/交接结构化导出 |
| **当前无法可靠判断** | 服务端真实推理强度（仅能观测客户端请求参数）、模型被静默降级/路由的不可见服务端行为、读 `SKILL.md` 后的主观认知遵循度、纯闭环日志缺失下 `01a2856d` 内部用户介入与阻塞裁决明细 |

---

## 二、研究产物导航

1. [01-phase1-research-report.md](01-phase1-research-report.md) — 完整中文研究报告（回答 3 大核心问题并覆盖第三至第十章全部细项）
2. [02-redacted-evidence-table.md](02-redacted-evidence-table.md) — 脱敏逐项证据表（4 个历史工作包 11 阶段×5 级证据表、PR 自述可信度、CEO/Worker 10 项指标、Reviewer 10 项维度、Token/资源 8 角色统计表）
3. [03-verification-and-repro.md](03-verification-and-repro.md) — 实际验证结果及可复现命令（原版 AGC 基线、CLI 版本兼容性、三方对照差异、10 场景合成正反验证）
4. [04-fp-fn-and-blind-spots.md](04-fp-fn-and-blind-spots.md) — 误报、漏报、重复统计风险与证据盲区清单
5. [05-phase2-minimal-recommendations.md](05-phase2-minimal-recommendations.md) — Phase 2 最小化集成方案与实施边界建议（暂不实施）
6. [06-external-review-reconciliation.md](06-external-review-reconciliation.md) — Phase 1 外部复核意见逐项核实与修正记录
7. [synthetic-fixtures/](synthetic-fixtures/README.md) — 纯合成可复现校验检查包、输入样本与预期输出
