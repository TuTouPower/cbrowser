---
tid: "t0272"
slug: "font_repository_write_transaction"
title: "font_repository apply_audit_verdict 缺 write_transaction 致并发 SQLITE_BUSY_SNAPSHOT（t081 既有缺陷）"
kind: "bug"
created_at: "2026-11-19T02:22:14+08:00"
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
note: "t084 修复：apply_audit_verdict 全体读写改走 write_transaction（BEGIN IMMEDIATE）（原 fix_ref: t0084）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：t084；resolution=resolved；reason=t084 修复：apply_audit_verdict 全体读写改走 write_transaction（BEGIN IMMEDIATE）；新增并发回归测试 5 次通过；test_font_sets_api.py 连续 3 轮 -n 4 各 7 passed，无 database is locked；全仓扫查无其他缺失写事务的位点
- 迁移来源：原 p138

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：t084 修复：apply_audit_verdict 全体读写改走 write_transaction（BEGIN IMMEDIATE）（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p138` 已闭环（resolved）：t084 修复：apply_audit_verdict 全体读写改走 write_transaction（BEGIN IMMEDIATE）（原 fix_ref: t0084）

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p138 迁移
