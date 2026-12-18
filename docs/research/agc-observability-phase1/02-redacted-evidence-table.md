# 脱敏逐项证据表（Phase 1 离线回放）

> **说明：** 本表全部记录源自本地只读脱敏脚本扫描的已结束会话日志（采用 `2026-12-18T13:59:38Z` 2 小时无更新非干扰采样截止线——注意：**无终态佐证时，2 小时无更新仅用于避免接触可能活跃的会话，不证明会话已经结束**）及 `agateuu1234-bit/kline-trainer` GitHub PR/CI/状态文件元数据。所有主目录已脱敏为 `<HOME>`，未包含任何原始消息文本或业务源码。

---

## 一、四个历史样本「应走步骤 vs 实际证据」11 阶段逐项表

五级状态定义：`L1` 读治理文件 / `L2` 加载 Skill / `L3` 发起命令 / `L4` 实际执行 / `L5` 完成并通过验收。  
合规状态：`E` 独立证据确认已执行 / `M` 确认遗漏 / `U` 证据不足（含仅自述或活跃日志跳过） / `NA` 不适用 / `AU` 适用性未知。

| 阶段 | WP-A8 原方案（8/8 阻断，未建 PR） | WP-A8 替代方案（PR #301） | WP-A9 自定义仓位（PR #302） | WP-A10 不可变缓存（PR #303） |
| --- | --- | --- | --- | --- |
| **1. 任务复杂度分级** | **U**（L1–L2 有；日志含 W1/W2/W3 词元，状态文档未固化级别） | **U**（PR/状态仅记 L3，未固化 W 级；CEO 会话 `01a2856d` 跳过） | **E**（`wp-a9-position-presets-state.md` 明确记录 `W2 / L2`；`9dff6523` 读 `workflow-routing`） | **E**（`wp-a10-immutable-cache-state.md` 与 PR 明确记录 `W3 / L3`） |
| **2. Brainstorming 与需求澄清** | **AU**（依赖 W2 vs W3 级别；未见独立 spec/brainstorm 产出） | **U**（`01e7ef00` 读 `brainstorming/SKILL.md` 属 L2；状态文档述获准改有限精度方案，CEO 日志跳过） | **NA**（W2 下为 `OPTIONAL`，未选用） | **U**（W3 下为 `MUST`；`f1667729` 直接起草设计规格，前期澄清若在 `01a2856d` 发生则当前跳过） |
| **3. Spec 编写及独立 Review** | **AU**（依赖 W2 vs W3；`temp_native_md_checks` 检出无 `specs/*.md` 写入） | **U**（Spec 提交入 Git 属 L4；PR 自述 Spec L3 第 3 轮 PASS，因 CEO 日志跳过无独立 L3/L4 佐证） | **NA**（W2 下 `OPTIONAL`，直接起草 Plan） | **U**（Spec 3 次提交 + `f1667729` L4 编写；PR 自述 Spec L3 3/3/6 PASS，因 CEO 日志跳过仅作辅证） |
| **4. Plan 编写及独立 Review** | **E**（L1–L4 全具备：`46752c8b` 写 `2026-12-17-wp-a8-vpvr.md` 并执行 `omp-plan-r1..r3`） | **U**（Plan 提交入 Git 属 L4；PR 自述 Plan L3 5/3/6 PASS，CEO 日志跳过） | **U**（`9dff6523` L2+L4 写 Plan；PR/状态自述 Plan L2 3/3/6 PASS，CEO 日志跳过） | **U**（Plan 4 次提交 + `fd5ffbff` L2+L4 写 Plan；PR 自述 Plan L3 4/4/6 PASS，CEO 日志跳过） |
| **5. 实现与 Debug** | **E**（L4：`46752c8b` + 7 子代理 + 4 Worker 写 `.swift` 与修复） | **E**（L4–L5：`82cf07d5`/`c3bb435c`/`55da2af1` 写代码 + PR #301 3 次提交） | **E**（L4–L5：`63e0803b`/`bb058d51`/`669f2efb`/`0e30ad9c` + PR #302 15 次提交） | **E**（L4–L5：10 个闭环 Agy Worker 写代码 + PR #303 19 次提交） |
| **6. 测试及 Verification Before Completion** | **E**（L4：`46752c8b` + Workers 运行数十次 `swift test`/`xcodebuild`，含部分失败重试） | **E**（L4–L5：Codex 子代理 `01a28575-*` / `01a2858c` 跑验证 + CI 7/7 绿） | **E**（L4–L5：Codex 子代理 `kline-a9-verify`/`evidence` + CI 7/7 绿） | **E**（L4–L5：Agy Workers 运行 `xcodebuild`/`swift test`/`pytest` + CI 13/13 绿） |
| **7. UI Product Experience Review** | **NA**（`05:05–10:26Z` 早于 `4d15acf` `15:25Z` V3 UI 审查规则；新规则模拟为 `MUST (UI)`） | **U**（`MUST (UI)`；PR 自述 Astra 6.3 R1–R3 共 53 帧 PASS，CEO 日志及临时媒体已不可回放） | **U**（`MUST (UI)`；PR 自述 Astra 6.3 R1+R2 共 75 帧 PASS，CEO 日志跳过） | **U**（`MUST (UI)`；PR 自述 Astra 6.3 指向 `b8f1cd25` R1→R2 PASS，但最终 HEAD 为 `bd6077d0`，中间有 4 次提交/14 文件变更，须评估变更是否影响被审行为；CEO 日志跳过） |
| **8. Pre-PR 独立 Review** | **E**（L3–L4：`46752c8b` 实测执行 `omp-prepr-r1..r8` 8 轮，合规停机未通过） | **U**（PR 自述 `omp / gpt-6.2-sol` R1→R2 PASS `2/3/6`，CEO 日志跳过且 OMP 日志未解析） | **U**（PR 自述 `omp / gpt-6.2-sol medium` R1→R2 PASS `2/3/6`，CEO 日志跳过） | **U**（PR 自述 `omp / k3.1-pro max` R1–R3 PASS `3/3/6` + 2 次模型调用前外发审批被拒，CEO 日志跳过） |
| **9. PR 创建** | **NA**（因 Stage 8 `BLOCKED` 正确未创建） | **E**（L5：GitHub PR `#301`，`2026-12-17T20:59:40Z`） | **E**（L5：GitHub PR `#302`，`2026-12-17T23:15:58Z`） | **E**（L5：GitHub PR `#303`，`2026-12-18T13:33:47Z`） |
| **10. CI** | **NA**（未达） | **E**（L5：GitHub `statusCheckRollup` 7/7 `SUCCESS`） | **E**（L5：GitHub `statusCheckRollup` 7/7 `SUCCESS`） | **E**（L5：GitHub `statusCheckRollup` 13/13 `SUCCESS`，含重跑记录） |
| **11. 满足条件后的合并** | **NA**（未合入，零绕过） | **E**（L5：`MERGED @ 3a1143e9`，`2026-12-17T21:29:14Z`） | **E**（L5：`MERGED @ 7e097f1e`，`2026-12-17T23:25:39Z`） | **E**（L5：`MERGED @ 9c49be08`，`2026-12-18T14:38:56Z`；PR 正文自述在协调会话完成 M0.1 CODEOWNER 确认，GitHub `reviews` 为空列表 `[]`，不等于 GitHub `APPROVED` 审查事件） |

### 1.1 Spec/Plan 编写 vs 独立审查拆分辅表（避免审查缺失掩盖已有的 L4 编写证据）

原 11 阶段汇总表将阶段 3、4 中的「编写」与「独立审查」合并为一格，导致已有客观 Git 提交和 Worker `write_file` 证据的编写步骤被未验证的审查环节整体遮蔽为 `U`。下表将两者拆分展示（仅供结构分析，不改变原表 `44` 格口径）：

| 拆分项 | WP-A8 原方案 | WP-A8 替代（PR #301） | WP-A9（PR #302） | WP-A10 缓存（PR #303） |
| --- | --- | --- | --- | --- |
| **3a. Spec 编写（L4）** | `AU`（未见 `specs/*.md`） | **`E`**（Git 提交 + Worker 写入） | `NA`（W2 可选未选） | **`E`**（3 次 Git 提交 + `f1667729` 写入） |
| **3b. Spec 独立审查** | `AU` | `U`（仅 PR/状态自述 `3/3/6 PASS`） | `NA` | `U`（仅 PR/状态自述 `3/3/6 PASS`） |
| **4a. Plan 编写（L4）** | **`E`**（`46752c8b` 写入并提交） | **`E`**（Git 提交 + Worker 写入） | **`E`**（`9dff6523` 写入并提交） | **`E`**（4 次 Git 提交 + `fd5ffbff` 写入） |
| **4b. Plan 独立审查** | **`E`**（`46752c8b` `omp-plan-r1..r3`） | `U`（仅 PR/状态自述 `5/3/6 PASS`） | `U`（仅 PR/状态自述 `3/3/6 PASS`） | `U`（仅 PR/状态自述 `4/4/6 PASS`） |

### 1.2 全部 15 个 `U`（证据不足）单元格逐格对照与自述映射表

合计 `U = 15` 分布为：样本 0 含 `1` 格，样本 1–3 共含 `14` 格（`6 + 3 + 5`）。其中样本 1–3 内有 `13` 格带协调者自述（`12` 格为明确 PASS/批准自述 + `1` 格为仅声明 L 级省略 W 级），`2` 格无自述 PASS/批准：

| 序号 | 样本 | 阶段 | 已有客观 L1–L4 局部证据 | 协调者自述 / 辅助声明对应关系（PR 正文 / `state.md`） | 是否计入「13 项自述」 | 仍保持严格 `U` 的原因 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 样本 0（A8 原） | 1. 任务复杂度分级 | `46752c8b` L1–L2 读规则 | 无（状态文档未持久化 W/L 分级，未建 PR） | 否（无自述） | 日志仅见词元未固化分级 |
| 2 | 样本 1（#301） | 1. 任务复杂度分级 | 无（CEO 日志跳过） | PR/状态文档声明 `L3`（未明确固化 `W` 级） | 是（部分分级声明 #1） | 缺完整 `W` 级持久化记录与 CEO 上下文 |
| 3 | 样本 1（#301） | 2. Brainstorming 与澄清 | `01e7ef00` 读 `brainstorming/SKILL.md`（L2） | `wp-a8-vpvr-state.md` 自述 `2026-12-18` 获准切换有限精度方案 | 是（#2） | L2 暴露不等于 L4 执行；CEO 澄清记录跳过 |
| 4 | 样本 1（#301） | 3. Spec 编写及 Review | Spec 写入与 Git 提交（**L4 编写已有 `E`**） | PR/#301 与 `state.md` 自述 Spec L3 第 3 轮 PASS | 是（#3） | 独立 Spec 审查原始调用与流未观测（CEO 跳过） |
| 5 | 样本 1（#301） | 4. Plan 编写及 Review | Plan 写入与 Git 提交（**L4 编写已有 `E`**） | PR/#301 与 `state.md` 自述 Plan L3 第 5 轮 PASS | 是（#4） | 独立 Plan 审查原始调用与流未观测（CEO 跳过） |
| 6 | 样本 1（#301） | 7. UI Product Experience | 无（媒体及流已清理） | PR/#301 自述 `gpt-6.3-astra` R1–R3 共 53 帧 PASS (`3/3/6`) | 是（#5） | CEO 日志跳过，临时截图/媒体流未留存 |
| 7 | 样本 1（#301） | 8. Pre-PR 独立 Review | 无（22 Worker 未命中） | PR/#301 自述 `omp / gpt-6.2-sol high` R1→R2 PASS (`2/3/6`) | 是（#6） | CEO 日志跳过，OMP 会话未关联解析 |
| 8 | 样本 2（#302） | 4. Plan 编写及 Review | `9dff6523` 写 Plan + 提交（**L4 编写已有 `E`**） | PR/#302 自述 Plan W2/L2 第 3 轮 PASS (`3/3/6`) | 是（#7） | 独立 Plan 审查原始调用与流未观测 |
| 9 | 样本 2（#302） | 7. UI Product Experience | 无（媒体及流已清理） | PR/#302 自述 `gpt-6.3-astra` R1(`5f3682c6`)→R2(`ef0de145`) 75 帧 PASS | 是（#8） | CEO 日志跳过，临时截图/媒体流未留存 |
| 10 | 样本 2（#302） | 8. Pre-PR 独立 Review | 无 | PR/#302 自述 `omp / gpt-6.2-sol medium` R1→R2 PASS (`2/3/6`) | 是（#9） | CEO 日志跳过，OMP 会话未关联解析 |
| 11 | 样本 3（#303） | 2. Brainstorming 与澄清 | `f1667729` 直接起草设计规格（L4 写 Spec） | 无单独 Brainstorming 通过/澄清自述（仅承接架构方案） | 否（无自述） | W3 必选；前期讨论若在 `01a2856d` 内则当前不可见 |
| 12 | 样本 3（#303） | 3. Spec 编写及 Review | `f1667729` 写 Spec + 3 次提交（**L4 编写已有 `E`**） | PR/#303 自述 Spec `35b3b103` L3 `k3.1-pro max` 3/3/6 PASS | 是（#10） | 独立 Spec 审查原始调用与流未观测 |
| 13 | 样本 3（#303） | 4. Plan 编写及 Review | `fd5ffbff` 写 Plan + 4 次提交（**L4 编写已有 `E`**） | PR/#303 自述 Plan `aa7abb7b` L3 `k3.1-pro max` 4/4/6 PASS | 是（#11） | 独立 Plan 审查原始调用与流未观测 |
| 14 | 样本 3（#303） | 7. UI Product Experience | 无（媒体及流已清理） | PR/#303 自述 `gpt-6.3-astra` 2/3/6 PASS（指向 `b8f1cd25`） | 是（#12） | CEO 日志跳过且 `b8f1cd25..bd6077d0` 存在 4 提交差异需评估影响 |
| 15 | 样本 3（#303） | 8. Pre-PR 独立 Review | 无 | PR/#303 自述 `omp / k3.1-pro max` 3/3/6 PASS + 2 次调用前拒批记录 | 是（#13） | CEO 日志跳过，OMP 会话未关联解析 |

### PR 正文 / 状态文档自述可信度单独标注

| 信息源 | 可信度分级 | 理由 |
| --- | --- | --- |
| GitHub API (`state`、`mergeCommit`、`statusCheckRollup`、`commits`) | **高（独立客观证据）** | 由 GitHub 服务端记录，不依赖 Agent 口头声明 |
| 闭环本地 Worker / 协调者原始工具事件 (`trace_adapter` 提取) | **高（独立客观证据）** | 除未配对/截断条目外，反映真实本地调用与退出码 |
| `docs/superpowers/state/wp-a*-state.md` 与 PR 正文审查表 | **低–中（协调者辅助自述）** | 内容详实且含 SHA 与失败/重跑明细，但在跳过活跃 CEO 会话 `01a2856d` 且缺 OMP/视觉原始流条件下，不可单独替代执行证据 |

---

## 二、CEO 与 Worker 职责归因证据表（10 项指标）

| 指标 | WP-A8 原方案（Agy 自协调） | 样本 1–3（Codex CEO + Agy Worker 体系） |
| --- | --- | --- |
| **1. Codex CEO 直接写业务代码次数** | `0`（无 Codex 参与） | **CEO 活跃会话跳过（未知）**；对照同体制已闭环早期 CEO 会话 `01a28341` 实测 `apply_patch=0` |
| **2. CEO 直接实现/Debug/测试** | `0` | 样本 1–2 可见 Codex 派生验证子代理（`01a28575-4b4b`/`ca2f`、`01a2858c`）执行 `xcodebuild`/`swift test`；`01a2856d` 本体跳过 |
| **3. Codex 原生 Subagent 创建/追派** | `0` | `01a2856d` 至少派生 5 个可见闭环子会话（`Boole`/`Rawls`/`Euler`/`Darwin`/`Bacon`）及 1 个分叉会话 `01a286a3`；追派次数受限于 `01a2856d` 跳过与 `trace_adapter` 去重 |
| **4. Antigravity Worker 派发与完成** | `7` 个相关 Agy 会话（含 `879aa21b`/`89fdc9b7`/`e2a8cafc`/`2a5a9dfd`） | 样本 1：`4` 个（`01e7ef00`/`82cf07d5`/`c3bb435c`/`55da2af1`）；样本 2：`5` 个（`9dff6523`–`0e30ad9c`）；样本 3：`13` 个（`b898677f`、`f1667729`、`fd5ffbff`、`1879ecce`–`6eeaa7fc`）；均有明确输出结束，缺 Orca 派工 ID 硬关联 |
| **5. Agy Worker 自身调原生 Subagent** | `46752c8b` 调 `7` 次（`research`×4、`swift-implementer`×2、`swift-verifier`×1）；其余 Worker `0` 次 | 样本 1–3 全部 `22` 个闭环 Agy Worker 会话均为 **`0` 次** |
| **6. Spec/Plan/代码/测试实际编写者** | 均由 `46752c8b` 协调并写计划/子代理写代码 | Spec/Plan/业务代码由 Agy Workers 写出（`.swift`/`docs/superpowers/`）；校验测试由 Agy Workers（样本 3）与 Codex 子代理（样本 1–2）共同完成 |
| **7. 独立 Reviewer 发起方** | `46752c8b` 协调者（`62` 条 `omp` 命令） | 样本 1–3 的 22 个已闭环 Agy Worker 日志中**未命中** `omp`/`codex exec`/`agy` 直接调用；因 CEO `01a2856d` 活跃跳过，只能确认该 22 份记录未命中，不能证明全部审查均由 CEO 发起 |
| **8. 技术阻塞解决方** | `46752c8b`（未能收敛于 8/8；后经用户批准换有限精度方案） | 样本 1–3 技术修复均落地于 Agy Workers 与 Codex 验证子代理；高层架构取舍记录由 CEO/状态文档协调 |
| **9. 可自主裁决技术问题是否上交用户** | **无法自动判断** | **无法自动判断**（`01a2856d` 跳过，且无确定性规则可判定“本可自主裁决”） |
| **10. 用户实际介入次数及原因** | `46752c8b` 含 `U=4`（其中 `orca_like=2`），以及后续批准切换有限精度规则 | **部分未知（不可确认总次数）：** 注意样本 2 `669f2efb` `U=15` 全为 `[Orca]` 注入（`15/15`）、样本 3 `fd5ffbff` `U=6` 全为 `[Orca]` 注入（`6/6`）；`#303` 正文显式记录 2 次模型调用前安全审批被拒（随后取得项目范围授权，非两次用户批准）及协调会话内 M0.1 CODEOWNER 确认（非 GitHub `APPROVED` 审查事件） |

---

## 三、Reviewer 监控 10 项维度证据表

| 维度 | WP-A8 原方案（`46752c8b` 闭环可验） | 样本 1（PR #301） | 样本 2（PR #302） | 样本 3（PR #303） |
| --- | --- | --- | --- | --- |
| **1. 实际 Review 等级** | Plan + Pre-PR（L2/L3 混合，最终升级至 L3 `astra max`） | L3（Spec/Plan/Pre-PR）+ UI | L2（Plan/Pre-PR）+ UI | L3（Spec/Plan/Pre-PR）+ UI |
| **2. 模型与请求/实测推理档位** | 请求：`glm-5.3 high` / `k3.1-pro high` / `gpt-6.2-sol medium` / `gpt-6.2-astra max`；服务端真实档位不可直证 | PR 自述：`gpt-6.2-sol high` + `gpt-6.3-astra high`（均注明服务端档位未独立回显） | PR 自述：`gpt-6.2-sol medium` + `gpt-6.3-astra high`（服务端未独立回显） | PR 自述：`k3.1-pro max` + `gpt-6.3-astra high` |
| **3. 独立性满足情况** | **满足**（按**模型家族**排除：Gemini 实现，选用 Zhipu/Moonshot/OpenAI；不以平台名称排除） | 仅基于 PR 自述（需按实质作者模型家族校验，非平台名） | 仅基于 PR 自述 | 仅基于 PR 自述 |
| **4. 替换/降级/资源池切换** | **直接观测到完整序列：** Plan `glm53`→`kimi`；Pre-PR `glm-5.3`（exit 1）→`k3.1-pro`（exit 1）→`gpt-6.2-sol`（R1–R6）→升级 `gpt-6.2-astra max`（R7–R8） | PR 自述首选不可测、第二不可用，回退至 `gpt-6.2-sol`（无本地调用流佐证） | PR 自述前两候选池不可用，回退至 `gpt-6.2-sol` | PR 自述无降级，固定 Kimi `k3.1-pro max` |
| **5. 门禁轮次** | 闭环实测：Plan `3` 轮，Pre-PR `8` 轮 | 自述：Spec `3` / Plan `5` / UI `3` / Pre-PR `2` | 自述：Plan `3` / UI `2` / Pre-PR `2` | 自述：Spec `3` / Plan `4` / UI `2` / Pre-PR `3` |
| **6. C/M/m 数量与关闭** | 闭环日志 `/tmp/omp-*.jsonl` 事后未保留，仅知 R8 未关闭 | PR 摘要含阻塞关闭描述，无逐条 JSONL 留存 | 同左 | 同左 |
| **7. 返修与复审完整性** | 每轮均有修复/复测后复审，最终 R8 未收敛 | 仅 PR 提交范围（`38a0760f..8dbd1458`）+ 自述 | PR 提交范围（`5f3682c6..ef0de145`）+ 自述 | PR 提交范围（`f29ee311..bd6077d0`）+ 自述 |
| **8. 超限、停滞与恢复** | **实测发生：** `8/8` 硬上限合规阻断，保留停滞记录 | 未发生超限 | 未发生超限 | 自述早期 2 次审批被拒后恢复新选择（无超时重置） |
| **9. UI 审查调用 Astra 6.3** | `NA`（规则未上线） | 自述调用 `gpt-6.3-astra` 3 轮，53 帧 | 自述调用 `gpt-6.3-astra` 2 轮，75 帧 | 自述调用 `gpt-6.3-astra` 2 轮 |
| **10. 视觉证据存在性与完整性** | `NA` | **事后不可核验**（临时媒体未留存，仅见 PR 帧数自述） | **事后不可核验** | **事后不可核验** |

---

## 四、Token 与资源消耗分角色统计表（严守厂商分列口径）

> **口径声明：**
> - **Antigravity (`agy_transcript`)：** `input_tokens` 为**非缓存输入**，`cache_read_tokens` 为缓存读取，`output_tokens` 为输出；已排除 `CHECKPOINT` 摘要轮次；未记录独立 `reasoning_tokens`。
> - **Codex (`codex_rollout 0.178.0`)：** `input_tokens` **包含** `cached_input_tokens`（非缓存输入 = `input - cached_input`）；`output_tokens` **包含** `reasoning_output_tokens`。
> - **严禁混加不同厂商数字，严禁从 Token 推算订阅额度扣量。**

| 角色 / 归属组 | 日志来源状态 | 会话数 / 轮次 | 非缓存输入 Token | 缓存读取 Token | 总输入 Token | 输出 Token | 推理 Token | 上下文峰值 / 压缩次数 | 重复统计风险标注 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **Antigravity 协调者（样本 0 `46752c8b`）** | 已闭环可测 | 1 会话 / 442 轮 | `3,989,943` | `96,675,957` | — | `455,048` | 未单独日志化 | 压缩 `3` 次 | 无跨会话重复 |
| **Antigravity Workers（样本 0）** | 已闭环可测 | 7 会话 / 290 轮 | `2,005,431` | `40,196,297` | — | `425,785` | 未单独日志化 | 压缩 `0` 次 | 部分并行但会话独立 |
| **Antigravity Workers（样本 1 WP-A8 替）** | 已闭环可测 | 4 会话 / 118 轮 | `1,422,021` | `19,148,483` | — | `318,643` | 未单独日志化 | 压缩 `1` 次 | 会话独立 |
| **Antigravity Workers（样本 2 WP-A9）** | 已闭环可测 | 5 会话 / 144 轮 | `1,821,823` | `26,754,651` | — | `402,477` | 未单独日志化 | 压缩 `0` 次 | 会话独立 |
| **Antigravity Workers（样本 3 WP-A10 缓存）** | 已闭环可测 | 13 会话 / 1,067 轮 | `5,641,941` | `216,498,237` | — | `1,362,293` | 未单独日志化 | 压缩 `6` 次 | 注意多 Worker 并行，但各会话独立计费 |
| **Antigravity 原生 Subagent（`46752c8b` 内调 7 次）** | **子流不可观测** | 7 次调用 | **未知** | **未知** | — | **未知** | **未知** | **未知** | 仅主会话计数，子流未落盘至独立可读 transcript |
| **Codex 主 CEO（`01a2856d`）** | **活跃跳过（非干扰）** | 未知 | **未知** | **未知** | **未知** | **未知** | **未知** | **未知** | 跳过读取，不可归属 |
| **Codex 早期闭环 CEO 对照（`01a28341`）** | 已闭环可测 | 1 会话 / 28 轮 | `1,186,974` *(推算差值)* | `119,333,113` | `120,520,087` | `265,331` | `38,640` *(含于输出)* | 峰值 `244,627` / 压缩 `3` | 无（`trace_adapter` 丢弃 `reasoning` 与峰值） |
| **Codex Fork 子会话（`01a28575-*`/`01a2858c`/`01a286a3`）** | 已闭环但**含父前缀** | 4 会话 | ⚠️ 含继承前缀 | ⚠️ 含继承前缀 | `24.83M`–`153.30M` | ⚠️ 含前缀 | ⚠️ 含前缀 | 峰值 ~`244K` / 压缩 `0–2` | **严重重复统计风险：** 嵌入了 `01a2856d` 历史 `token_count`，严禁直接累加 |
| **Codex 独立子增量会话（`01a28655-2aee` / `56c2`）** | 已闭环可测 | 2 会话 | `48,041` / `74,747` | `700,685` / `1,644,050` | `748,726` / `1,718,797` | `5,749` / `7,186` | `236` / `239` | 峰值 `58,039` / `87,470` | 未嵌入父快照，可单独计量 |
| **Codex `guardian` 自动审查（`codex-auto-review`）** | 已闭环（独立单列边车，保留消耗） | 5 会话（1 空） | `29K`–`362K` | `44K`–`12.52M` | `94K`–`12.78M` | `325`–`9,226` | `146`–`2,291` | 峰值 `49K`–`209K` | **单列归类、保留资源消耗：** 实为 Codex 内置边车而非人工治理 `review-routing` 独立审查，消耗单列不丢弃 |
| **Kimi / Codex / Astra 独立 Reviewer** | **临时会话已清理** | 未知 | **未知** | **未知** | **未知** | **未知** | **未知** | **未知** | `--no-session` / `--ephemeral` 且原始事件按规清理 |
