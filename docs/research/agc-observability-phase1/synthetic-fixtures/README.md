# 纯合成可复现校验样本集（`synthetic-fixtures/`）

本目录仅包含纯合成 JSONL 日志、检查包规则（`native-md-checks.json`）及预期基线结果（`expected-results.json`），不含任何真实会话日志、个人主目录路径或私有业务源码。

## 包含文件

- `native-md-checks.json`：脱敏版原生 MD+Skill 检查包
- `S1_normal_pass.jsonl`：正常执行并通过
- `S2_executed_failed.jsonl`：已执行测试/审查但失败
- `S3_confirmed_miss.jsonl`：写代码后缺少测试与审查（确认遗漏）
- `S4_not_applicable.jsonl`：纯只读问答（不适用）
- `S5_applicability_unknown.jsonl`：未完结只读会话（适用性未知）
- `S6_truncated_log.jsonl`：输出未配对/截断日志
- `S7_reviewer_approval_denied_agy.jsonl`：Antigravity 发起 Reviewer 但被用户拒绝审批
- `S7_reviewer_approval_denied_codex.jsonl`：Codex 发起 Reviewer 但被用户拒绝审批
- `S8_skill_loaded_not_executed.jsonl`：仅加载 Skill 并口头自述 PASS，未实际执行
- `S9_review_fail_fix_repass.jsonl`：R1 `CHANGES_REQUIRED` → 修复 → R2 `PASS`
- `expected-results.json`：在原版 `v0.6-d4a8d47` 下各场景与 5 组审查边界测试用例的实测基线对照

## 离线复现命令（在仓库根目录执行）

```bash
# 1. 验证原版 S8 仅读 Skill + 口头自述不被误判 E（配合 native-md-checks.json）
~/.local/bin/agc analyze \
  --input docs/research/agc-observability-phase1/synthetic-fixtures/S8_skill_loaded_not_executed.jsonl \
  --checks docs/research/agc-observability-phase1/synthetic-fixtures/native-md-checks.json \
  --redact-paths --output-format json

# 2. 验证原版 S9 复审短路的基线行为（配合 example-dev-checks.json）
~/.local/bin/agc analyze \
  --input docs/research/agc-observability-phase1/synthetic-fixtures/S9_review_fail_fix_repass.jsonl \
  --checks examples/analytics/example-dev-checks.json \
  --redact-paths --output-format json
```
