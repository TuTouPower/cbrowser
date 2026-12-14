---
tid: "t0264"
slug: "t078_concurrent_confirm_batch_visibility"
title: "t078 并发双确认时先确认者批次轮询留空"
kind: "bug"
created_at: "2026-11-18T09:34:33+08:00"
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
note: "已在 main 完成根因修复（0012_deletion_batch_members 关联表分离批次成员关系与删除意图、\\_join_deletion 新增成员而不改写既有 batch_id），补双批次并发确认测试并通过全量 unit/migration/hygiene 门禁（原 fix_ref: main）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：main；resolution=resolved；reason=已在 main 完成根因修复（0012_deletion_batch_members 关联表分离批次成员关系与删除意图、\_join_deletion 新增成员而不改写既有 batch_id），补双批次并发确认测试并通过全量 unit/migration/hygiene 门禁
- 迁移来源：原 p130

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：已在 main 完成根因修复（0012_deletion_batch_members 关联表分离批次成员关系与删除意图、\_join_deletion 新增成员而不改写既有 batch_id），补双批次并发确认测试并通过全量 unit/migration/hygiene 门禁（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p130` 已闭环（resolved）：已在 main 完成根因修复（0012_deletion_batch_members 关联表分离批次成员关系与删除意图、\_join_deletion 新增成员而不改写既有 batch_id），补双批次并发确认测试并通过全量 unit/migration/hygiene 门禁（原 fix_ref: main）

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p130 迁移
