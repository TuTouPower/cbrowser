---
tid: "t0403"
slug: "fix_chrome_version_gate_and_worktree_frontend_deps"
title: "修复 test_t0352 真机 Chrome 版本断言与 worktree 门禁前端依赖衔接"
kind: "bug"
created_at: "2026-12-15T17:11:35+08:00"
status: "draft"
delivery_mode: ""
resolution: ""
branch: ""
worktree: ""
review_level: ""
review_limit: "5"
verify_limit: "5"
diff_anchor: ""
spec_source_sha: ""
depends_on: ""
conflicts_with: ""
spec: ""
note: "来源 t0402 Round1 test review t0402_test_f0003：tests/integration/test_t0352_chrome_exporter_e2e.py:480 硬编码 startswith(158.)，宿主机 Chrome 已升 159.0.8154.59 致 integration 24/25 且 scripts/run_gates.sh 无法整体绿；worktree src/frontend 缺 node_modules 致前端 5 套件无法在 worktree 复验。须独立立项修复，不得在 t0402 越界改动。"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

无

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round N (YYYY-MM-DDThh:mm:ss+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0000_code_f0000|critical/important/minor|已修/遗留/撤回|一句话|文件:行 / tNNNN|

无 finding 时写“Round N 零 finding”。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足 / 未满足
- 测试：待执行时填写（靶向单测与关联静态检查命令及结果）
- 黑盒：待执行时填写（真实运行载体 + 端到端操作步骤 + 观测结果 + 实景证据目录；纯文档写「无运行时变更（纯文档）」）
- review：待执行时填写
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 待执行时填写；遗留只写引用，不复制正文

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
