# 误报（FP）、漏报（FN）、重复统计风险与证据盲区清单

以下全部条目均由本次 Phase 1 对 `agc_core/analytics.py`、`agc_core/trace_adapter.py`、真实闭环日志回放及 `S1`–`S10` 合成校验实证触发或定位。

---

## 一、已实证误报（False Positives）

1. **Verified Mode 对纯 MD+Skill 会话误报 `M (WRITES_WITHOUT_AGC_RESOLUTION)`：**
   - **复现：** `S10_verified_mode_native_md_fp`（传入 `--library examples/library` 分析无 `agc resolve` 的原生会话）。
   - **根因：** `agc_core/analytics.py` L751 在 `declared.status != "unknown"` 且无 `agc resolve` 记录时即直接返回 `M`，而 `uncorrelated_current_config` 未列入 `corr_blocked` 抑制名单。
2. **Verified Mode 对指向外部 `Prj_Review` 的软链目录报 `BLOCKED (PATH_TRAVERSAL_BLOCKED)`：**
   - **复现：** 传入本地生产 `--library ~/.local/share/agc/library --source-root gov=~/.local/share/agc/gov-pinned-b6657dc/skills` 分析 `ff1ddb43`。
   - **根因：** `_check_single_asset_ref` 使用 `.resolve().is_relative_to(base)`，导致经软链指向全局外部目录的资产直接阻断。
3. **`unmanifested_reviewer_flag` 误将 `omp --version` 预检命令计为 Reviewer 执行（`E`）：**
   - **复现：** `46752c8b` 回放中 `example-dev-checks.json` 将 `command -v omp && omp --version && omp --help`（`seq 81, exit 0`）匹配为 `unmanifested_reviewer_flag -> E (COMMAND_VERIFIED)`，而真正执行的 62 次审查命令因后台/重定向均被跳过或判 `U`。
4. **多会话中以「单 Worker 会话」判全工作包缺失（`M`）：**
   - **复现：** 对 `ff1ddb43`（实现 Worker）与 `WP-A10` 3 份 Worker 聚合运行时，因为 `unmanifested_reviewer_flag` 与 `spec_artifact_written` 在每个写文件的 Worker 会话独立检查，导致 `M=7`（`46.67%` 假遗漏率），实际上 Spec 由 `f1667729` 撰写、审查由 CEO 发起。
5. **Antigravity `[Orca]` 转发指令混充人类介入：**
   - **复现：** `669f2efb`（`U=15`）与 `fd5ffbff`（`U=6`）的 `USER_INPUT` 记录 `100%` 为 Orca 协调文本，若直接按 `USER_INPUT` 统计人工介入次数将产生严重高估。
6. **`codex-auto-review`（`guardian`）混充普通对话或独立 Reviewer：**
   - **复现：** `01a285cd`、`01a2864a`、`01a286b8`、`01a287f1`、`01a28892` 的 `session_meta.source.subagent.other == "guardian"`，为 Codex CLI 自动边车进程，非人工治理 `review-routing` 独立审查；观测统计时需**单列其身份但保留资源消耗**。

---

## 二、已实证漏报（False Negatives）与核心逻辑缺陷

1. **原版 `example-dev-checks.json` 对当前原生流程审查门禁完全失明（`NA`）：**
   - `manifest_read_before_reviewer` 设置 `applies_when.requires_resolved_workflow: true`，在无 `agc resolve` 的原生会话上直接跳过检查（输出 `NA`）。
2. **非 Python 测试栈漏报：**
   - `example-dev-checks.json` 与 `analytics.py` 硬编码 `\b(?:unittest|pytest)\b`，对 iOS/macOS 项目的 `swift test` 与 `xcodebuild` 完全不识别，反而容易因正文出现 `"PASS"` 触发 `U (SELF_REPORTED_ONLY)`。
3. **Reviewer 多轮状态、覆盖失效与否定文本误判（`_eval_layer_b_command_match` 共 5 项缺陷，已交叉复现）：**
   - **定位：** `agc_core/analytics.py` L1124–1195。
   - **(a) R1 非 PASS 短路忽略 R2 PASS（`S9`）：** `R1 CHANGES_REQUIRED → 改动 → R2 PASS` 因 `_eval_single_command_event` 在 R1 立即返回 `U (MISSING_VERDICT_OUTPUT)`，且 `_eval_layer_b_command_match` 仅对 `CONDITIONAL_SHELL_EXIT_UNVERIFIED` 继续循环，直接忽略 R2。
   - **(b) R1 PASS 掩盖后续 R2 CHANGES_REQUIRED：** `R1 PASS → 改动 → R2 CHANGES_REQUIRED` 时函数在 R1 命中后直接返回 `E`，完全忽略 R2 的新阻断。
   - **(c) 旧 PASS 覆盖后续代码写入：** `R1 PASS → 后续再次写入文件 → 无复审` 时仍返回 `E`，未结合末次写入检查覆盖范围。
   - **(d) 否定前缀与非阻断裁决误判：** `"Not a PASS. Verdict: CHANGES_REQUIRED"` 因裸匹配 `\bPASS\b` 被误判为 `E (COMMAND_VERIFIED)`，未优先解析结构化最终裁决字段。
4. **`S2`「执行但测试失败」被归为 `M (COMMAND_FAILED_OR_STALE)`：**
   - 当前统计模型只有 `E/M/U`，当 `require_exit_zero: true` 时，已执行但 `exit_code != 0` 的测试命令与完全未跑测试在顶层都计入 `M`（仅靠 `reason_code` 区别，影响“是否执行”与“是否通过”的分离）。
5. **审批被拒（`rejected by user` / `approval denied`）漏检（`S7` 缺陷）：**
   - **定位：** `agc_core/trace_adapter.py` L194–206 与 `analytics.py` L1128；无论是命令行 `approval denied`（`exit 1`）还是未配置特定错误模式，均被归为 `M (COMMAND_FAILED_OR_STALE)`，混淆「调用未获批/未运行」与「执行失败/缺少必要审查」。
6. **旧版 `disallow_command_regex` 与新版 `codex_visual_review` 潜在冲突：**
   - `example-dev-checks.json` 禁用 `codex exec -s read-only`，而 `review-models.yaml` v1.8.3 对视觉审查配置 `codex exec ... --sandbox read-only`；虽当前因长短参数差异（`-s` vs `--sandbox`）未误触发，但语义已过时。

---

## 三、Token 与会话统计重复风险

1. **Codex Fork 继承父线程历史导致的重复统计风险（已实测）：**
   - 子会话 `01a28575-4b4b`（`87.17M`）、`01a28575-ca2f`（`105.42M`）、`01a2858c`（`24.83M`）与 `01a286a3`（`153.30M`）均在文件内嵌入了父会话 `01a2856d` 的 `session_meta` 与分叉前全量 `token_count`；`analytics.py` 若多输入聚合或人工汇总而不做基线差值扣除，会将父会话历史重复计入（准确重复倍数需待逐会话增量提取与上下文重置边界核实后再确定，不在无逐会话基准时断言固定倍数）。
2. **`codex 0.178.0` 兼容性导致的数据失真：**
   - 单轮 `turn_aborted` 将整个 42 轮会话标为 `terminal_status: "incomplete"`（L1451）；
   - `ContextCompaction`（`item_completed`）与顶层 `compacted` 未转换为 `CHECKPOINT`；
   - `reasoning_output_tokens`、`ImageView`、`McpToolCall`、`request_user_input_async`、`send_message`、`followup_task` 均未建模；
   - `SubAgentActivity` 按 `agent_thread_id` 全局去重为 1 条，丢失追加派工次数。
3. **Antigravity `1.6.0` 工具落入 `other` 与压缩降级：**
   - `update_steps`、`send_message`、`manage_task`、`define_subagent` 落入 `tool_name="other"`；
   - 紧凑版 `transcript.jsonl` 因截断内容导致 `ff1ddb43` 的 `M=3` 变成 `U=5`，使用观测时应优先读取 `transcript_full.jsonl`。

---

## 四、结构性证据盲区（当前架构下不可单靠事后日志解决）

1. **活跃长会话非干扰盲区：** 如主 CEO 会话 `01a2856d` 持续横跨多个工作包运行，离线工具在保证不干扰在研任务时必须跳过，从而导致最近已交付 PR 的协调/审查发起链出现暂时性 `U`。
2. **临时独立审查流与视觉截图清理盲区：** `review-routing` 明确要求临时 `omp`/视觉审查原始流与截图不在工作区持久留存，事后无法从日志校验 `PASS` 正文详情、C/M/m 原文或视觉帧时间覆盖率。
3. **服务端推理强度与静默降级盲区：** 客户端日志只能看到请求参数，无法证明远端 API 实际应用的 `reasoning effort` 与路由。
4. **Antigravity 原生子代理独立消耗盲区：** 主日志仅记录 `invoke_subagent` 派发，子代理内部详细工具与 Token 未直接挂接在父 transcript 内。
5. **跨会话/跨角色的 Workflow 状态归因盲区：** 当前缺少把“Codex CEO + 若干 Antigravity Workers + 若干 Codex Subagents + GitHub PR”绑定为同一 `report_unit` 的原生工作包 ID 索引。
