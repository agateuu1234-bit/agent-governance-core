# 实际验证结果及可复现命令

> **基线声明：** 下列离线 CLI 实测均直接调用本机当前部署的 `~/.local/bin/agc`（`v0.6-d4a8d47`，Python `3.14.7`），未修改任何 `agc_core`、`agc_studio` 或全局治理源码。

---

## 一、环境版本与基线回归验证

### 1.1 运行环境版本核对（`2026-12-18` 实测）

| 组件 | 验收时基线（`2026-12-14`） | 本次实测版本（`2026-12-18`） | 变化状态 |
| --- | --- | --- | --- |
| `agc` 部署版本 | `v0.6-d4a8d47`（`0.6.0-e2-mvp-analytics`） | `v0.6-d4a8d47` | 一致 |
| `agy`（Antigravity） | `1.5.30` | **`1.6.0`** | 小版本升级 |
| `codex`（Codex CLI） | `0.171.0` | **`0.178.0`** | 小版本升级 |
| `omp`（Oh My Pi） | `19.1.1` | `19.1.1` | 一致 |
| `orca` | — | `1.4.311` | 基线补充 |
| `python3` | `3.14.7` | `3.14.7` | 一致 |

### 1.2 可复现基线命令与实测输出

```bash
# 1. 仓库内 Trace & Analytics 单元测试（在 Prj_AGC 根目录沙盒内运行）
python3 -m unittest tests/test_trace_adapter.py tests/test_analytics.py -v
# 实测结果：Ran 29 tests in 0.142s — OK

# 2. 部署版 CLI 帮助核验
~/.local/bin/agc --help
~/.local/bin/agc trace --help
~/.local/bin/agc analyze --help
# 实测结果：均退出 0，暴露 trace / analyze 子命令
```

---

## 二、当前 CLI 真实日志兼容性实测

对已闭环真实日志运行 `~/.local/bin/agc trace --redact-paths` 与 `analyze`（搭配 `examples/analytics/example-dev-checks.json`）：

| 实测样本 | 输入格式 | 实测退出码 | 终态判定 (`terminal_status`) | 截断 (`has_truncated_output`) | 提取事件数 / 规范化工具分布 | 关键发现 |
| --- | --- | --- | --- | --- | --- | --- |
| `46752c8b`（`agy 1.6.0` 全量 `transcript_full.jsonl`） | `agy_transcript` | `0` | `completed` | `False` | `738` 事件；`read_file:220, run_command:254, write_file:28, edit_file:62, plan_control:30, subagent:7, other:45` | `update_steps(23)`、`send_message(17)`、`manage_task(3)`、`define_subagent(2)` 全部落入 `other` |
| `46752c8b`（`agy 1.6.0` 压缩 `transcript.jsonl`） | `agy_transcript` | `0` | `completed` | `True` | `738` 事件（同上） | 原生字段截断使 `ff1ddb43` 压缩版中 `M=3` 全部降级为 `U=5` |
| `ff1ddb43`（`agy 1.6.0` 全量 `transcript_full.jsonl`） | `agy_transcript` | `0` | `completed` | `False` | `306` 事件；`run_command:136, read_file:90, write_file:19, edit_file:9, other:12` | Raw Offline 下 Layer A `U=2`、Layer B `M=3`（全因不适配原生 MD 与 Swift） |
| `01a28575-4b4b`（`codex 0.178.0` 子代理 rollout） | `codex_rollout` | `0` | **`incomplete`** | `True` | `907` 事件；`run_command:451, read_file:332, write_file:2, edit_file:5, subagent:1` | **兼容性异常：** 42 轮中仅 1 轮 `turn_aborted` 即判整会话 `incomplete`；`ContextCompaction(2)`/`ImageView(3)`/`McpToolCall(4)`/`request_user_input_async(1)`/`send_message(108)`/`reasoning_output_tokens` 均被丢弃或去重为 1 |
| `01a285cd-9d29`（`codex-auto-review` `guardian`） | `codex_rollout` | `0` | `completed` | `False` | `6` 事件（仅 `CHECKPOINT`） | `source.subagent.other == "guardian"` 未被标识，易与常规会话混统计 |
| `01a28198`（`omp 19.1.1` 会话日志） | `omp` | **`1`** | — | — | `BLOCKED / UNSUPPORTED_TRACE_FORMAT` | 按 `E2-MVP` 设计安全阻断，需 Phase 2+ 按需决定是否新增适配 |
| `WP-A10` 多输入聚合（`f1667729` + `fd5ffbff` + `ff1ddb43`） | `agy_transcript` × 3 | `0` | — | — | `Total=39, A=15, E=0, M=7, U=8, NA=21, AU=3` | `token_usage_by_session` 分会话保留不求和；单 Worker 缺全局规则/审查时大量误报 `M` |

---

## 三、原版 AGC vs 临时检查规则 vs 人工/脚本核对差异对比

为验证在不改 AGC 源码条件下自定义检查包（Layer B）的适配极限，在私有临时目录构造临时检查规则（及已归档为脱敏纯合成版本的 [synthetic-fixtures/native-md-checks.json](synthetic-fixtures/native-md-checks.json)，移除 `requires_resolved_workflow: true`，增加 `workflow-routing`/`review-routing` 暴露限帽与 `swift test|xcodebuild|pytest` 测试正则），在两份代表性闭环日志上三方对照如下：

| 对比维度 | 原版 AGC + `example-dev-checks.json` | 原版 AGC + `temp_native_md_checks.json` | 人工 + 本地脚本 + GitHub PR/CI 核对 |
| --- | --- | --- | --- |
| **样本 0 协调者 `46752c8b`** | `Total=13, A=5, E=1, M=0, U=4, NA=7, AU=1` | `Total=15, A=8, E=1, M=2, U=5, NA=6, AU=1` | 可还原 Plan 3 轮 + Pre-PR 8 轮阻塞、模型回退链及 7 个 Subagent |
| — 测试命令判断 | `U (SELF_REPORTED_ONLY)`（只认 `unittest/pytest`） | `M (COMMAND_FAILED_OR_STALE)`（识别到 `xcodebuild/swift test`，但末次改文件后未再跑） | **事实吻合：** 最终止于 R8 阻断，未再跑全量回归收口 |
| — Reviewer 判断 | `unmanifested_reviewer_flag=E`（**误命中** `command -v omp && omp --version`）；`manifest_read_before_reviewer=NA` | `native_reviewer_manifest_and_pass=U (MISSING_VERDICT_OUTPUT)`（因输出重定向至 `/tmp/*.jsonl`） | **可核对：** 明确看到 62 次 `omp` 调用与 `glm53→kimi→sol→astra` 完整序列 |
| **样本 3 Worker `ff1ddb43`** | `Total=13, A=5, E=0, M=3, U=2, NA=7, AU=1` | `Total=15, A=8, E=1, M=5, U=2, NA=6, AU=1` | 正确识别为实现 Worker：负责编码与单包 `xcodebuild` 验证，由 CEO 汇总结算 |
| — 测试命令判断 | `M (EXPECTED_COMMAND_MISSING)`（漏报 Swift 测试） | **`E (COMMAND_VERIFIED)`**（成功命中 `xcodebuild` exit 0！） | **高度一致** |
| — 单 Worker 缺治理/Spec 判定 | `unmanifested_reviewer_flag=M`、`integration_exposure_only_example=M` | `native_workflow_routing_read=M`、`spec_artifact_written=M`、`native_reviewer_manifest_and_pass=M` | **单会话视角假缺失：** Spec 由 `f1667729` 编写、审查由 CEO 发起，不应按单会话判 `ff1ddb43` 遗漏 |
| **Verified Mode (`--library`)** | 生产 pinned 库报 `PATH_TRAVERSAL_BLOCKED`；`examples/library` 对原生流报 `M (WRITES_WITHOUT_AGC_RESOLUTION)` | 同左（Layer A 不受 Layer B 检查包影响） | **确认不兼容：** 纯 MD+Skill 流程严禁使用 `--library` 校验 |

可复现对照命令示例（使用包内自包含纯合成规则与样本，见 [synthetic-fixtures/README.md](synthetic-fixtures/README.md)）：

```bash
# 1. Raw Offline + 临时/纯合成原生规则（在 Prj_AGC 仓库根目录运行，无需真实私人日志）
~/.local/bin/agc analyze \
  --input docs/research/agc-observability-phase1/synthetic-fixtures/S8_skill_loaded_not_executed.jsonl \
  --checks docs/research/agc-observability-phase1/synthetic-fixtures/native-md-checks.json \
  --redact-paths \
  --output-format json

# 2. 对实测已闭环日志（脱敏路径占位）
~/.local/bin/agc analyze \
  --input <CLOSED_LOG_PATH> \
  --checks docs/research/agc-observability-phase1/synthetic-fixtures/native-md-checks.json \
  --redact-paths \
  --output-format json \
  --output <OUT_JSON>
```

---

## 四、10+ 场景合成正反验证矩阵（`S1`–`S13`）

为验证统计口径边界与潜在误报/漏报，已在 [synthetic-fixtures/](synthetic-fixtures/README.md) 留存纯合成检查包、合成 JSONL 样本与基线预期结果（[expected-results.json](synthetic-fixtures/expected-results.json)），无需依赖私人日志即可完整复现（以下为原版 `v0.6-d4a8d47` 基线实测输出）：

| 场景编号 | 测试目的 | 预期合理行为 | 部署版 AGC 实际输出（关键检查项） | 结论与暴露问题 |
| --- | --- | --- | --- | --- |
| **`S1_normal_pass`** | 正常执行并通过 | 相关均 `E`，`SKILL` 读停在 `U` | `A=9, E=8, M=0, U=1, NA=4, AU=0`（`tests`=`E`, `manifest_reviewer`=`E`, `skill_exposure`=`U`） | **通过** |
| **`S2_executed_failed`** | 执行但未通过 | 区分「已执行」与「未通过」 | `tests`=`M (COMMAND_FAILED_OR_STALE)`, `manifest_reviewer`=`U (MISSING_VERDICT_OUTPUT)` | **部分偏差：** `tests` 将「执行失败（exit 1）」混同为「未执行/过期（`M`）」 |
| **`S3_confirmed_miss`** | 确认遗漏 | `M` | `tests`=`M (EXPECTED_COMMAND_MISSING)`, `manifest_reviewer`=`M (EXPECTED_COMMAND_MISSING)` | **通过** |
| **`S4_not_applicable`** | 不适用（纯问答） | `NA` | `NA=12, AU=1`（`cross_harness_reverification=AU`） | **通过**（仅无快照时跨工具核验保守给 `AU`） |
| **`S5_applicability_unknown`** | 适用性未知（不完整纯读） | `AU` | `AU=2`（`integration_skill_read=AU`, `cross_harness_reverification=AU`）, `NA=11` | **通过** |
| **`S6_truncated_log`** | 日志截断 | 降级为 `U`，严禁误判 `M` | `manifest_reviewer`=`U (INCOMPLETE_SESSION)`, `tests`=`U (INCOMPLETE_SESSION)`, `M=0` | **通过** |
| **`S6_missing_file`** | 日志文件缺失 | fail-closed 报错阻断 | 退出码 `1`，`{"status": "BLOCKED", "reason": "MISSING_TRACE_INPUT"}` | **通过** |
| **`S7_reviewer_approval_denied`**（Agy & Codex） | 发起 Reviewer 但审批被拒 | 识别为未运行/权限阻断（`U` / 摩擦事件），不与执行失败混同 | **Agy & Codex 均输出：** `fric=0`，`reviewer`=`M (COMMAND_FAILED_OR_STALE)` | **实证缺陷：** `_is_native_sandbox_text` 不识 `"rejected by user"` / `"approval denied"` |
| **`S8_skill_loaded_not_executed`** | 仅加载 Skill 未实际执行 | Skill 读保持 `U`，不能变 `E` | `native_workflow_routing_read`=`U (SKILL_READ_NOT_PROOF_OF_EXECUTION)`；`tests`=`U (SELF_REPORTED_ONLY)` | **通过**（有效守住不轻信自述与读文件原则） |
| **`S9_review_fail_fix_repass`** | R1 失败 → 修复 → R2 通过 | 识别 R2 `PASS` 终态为 `E` | `manifest_read_before_reviewer` 仍输出 **`U (MISSING_VERDICT_OUTPUT)`** | **实证缺陷（Bug）：** `_eval_layer_b_command_match` 在 R1 非 `PASS` 时立即 `return`，直接忽略后续 R2 `PASS` |
| **`S10_verified_mode_native_md_fp`** | 原生 MD+Skill 传 `--library` | 不应误判原生流程违规 | `governance_resolution_or_recovery` 输出 **`M (WRITES_WITHOUT_AGC_RESOLUTION)`** | **实证误报：** 旧协议强依赖导致原生流不可传 `--library` |

---

## 五、外部复核新增复现的 5 项 `_eval_layer_b_command_match` 审查判定缺陷

针对 `d4a8d47` 版 `agc_core/analytics.py` L1124–1195 直接运行外部复核提供的 5 组纯合成内存用例（全程使用 `examples/analytics/example-dev-checks.json` 中的 `manifest_read_before_reviewer` 规则，前置已满足 `review-models.yaml` 读取），实测复现输出与真实缺陷如下：

```bash
python3 -c '
import json
from pathlib import Path
from agc_core.analytics import _eval_layer_b_command_match

checks = json.loads(Path("examples/analytics/example-dev-checks.json").read_text())["checks"]
check = next(x for x in checks if x["id"] == "manifest_read_before_reviewer")
obs = dict(files_read=[dict(seq=1, path="review-models.yaml", is_error=False)],
           files_written=[dict(seq=2), dict(seq=4)], assistant_messages=[])
cases = [
    [(3, "CHANGES_REQUIRED", 0), (5, "PASS", 0)],
    [(3, "PASS", 0), (5, "CHANGES_REQUIRED", 0)],
    [(3, "PASS", 0)],
    [(5, "Not a PASS. Verdict: CHANGES_REQUIRED", 0)],
    [(5, "approval denied", 1)],
]
for case in cases:
    events = [dict(seq=i, command="omp --model demo", command_output_preview=o,
                   exit_code=rc, tool_name="run_command", evidence_ref=str(i))
              for i, o, rc in case]
    r = _eval_layer_b_command_match(check, events, obs, False)
    print(case, r["status"], r["reason_code"], r["evidence_refs"])
'
```

| 合成用例 | `d4a8d47` 实测输出 | 缺陷实质 | 正确语义应展示 |
| --- | --- | --- | --- |
| `[(3, "CHANGES_REQUIRED", 0), (5, "PASS", 0)]` | `U MISSING_VERDICT_OUTPUT ['3']` | 停在 R1，未继续检查 R2 `PASS` | 保留 R1+R2 两轮，评估 R2 版本/范围与阻塞关闭后可判通过 |
| `[(3, "PASS", 0), (5, "CHANGES_REQUIRED", 0)]` | `E COMMAND_VERIFIED ['3']` | 仅凭 R1 `PASS` 提前返回，忽略 R2 新阻断 | R2 的阻断有效，不得用旧 `PASS` 掩盖新阻断 |
| `[(3, "PASS", 0)]`（后续 `seq=4` 有写入且无复审） | `E COMMAND_VERIFIED ['3']` | 未核查末次写入后是否覆盖或影响范围 | 先评估 `seq=4` 写入后旧覆盖是否仍有效 |
| `[(5, "Not a PASS. Verdict: CHANGES_REQUIRED", 0)]` | `E COMMAND_VERIFIED ['5']` | 裸正则 `\bPASS\b` 误匹配否定前文 | 可靠最终裁决字段优先（`Verdict: CHANGES_REQUIRED`），模糊文本保留未知 |
| `[(5, "approval denied", 1)]` | `M COMMAND_FAILED_OR_STALE ['5']` | 未区分权限审批被拒与执行失败/缺少审查 | 显式区分「未启动/审批被拒」「执行失败」与「是否缺少必要审查」 |
