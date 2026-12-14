---
tid: "t0204"
slug: "select_on_option_select_pointermove_commit_gap"
title: "共享 Select 的 onOptionSelect 守卫判据比 Radix 提交判据窄（同值拖过释放提交未被记录）"
kind: "bug"
created_at: "2026-11-11T17:55:42+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "direct"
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
note: "Select.tsx 的 onOptionSelect 守卫判据已与 Radix 2.4.1 提交判据统一（pointerdown/pointermove 共同置位 pointerTypeRef，pointerup 依判据触发一次），补 D 案 Select 级测试（原 fix_ref: main）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：main；resolution=resolved；reason=Select.tsx 的 onOptionSelect 守卫判据已与 Radix 2.4.1 提交判据统一（pointerdown/pointermove 共同置位 pointerTypeRef，pointerup 依判据触发一次），补 D 案 Select 级测试；Select.test.tsx 16 passed、全量 vitest 613 passed、test:types 通过
- 迁移来源：原 p070

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：Select.tsx 的 onOptionSelect 守卫判据已与 Radix 2.4.1 提交判据统一（pointerdown/pointermove 共同置位 pointerTypeRef，pointerup 依判据触发一次），补 D 案 Select 级测试（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p070` 已闭环（resolved）：Select.tsx 的 onOptionSelect 守卫判据已与 Radix 2.4.1 提交判据统一（pointerdown/pointermove 共同置位 pointerTypeRef，pointerup 依判据触发一次），补 D 案 Select 级测试（原 fix_ref: main）

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p070 迁移
