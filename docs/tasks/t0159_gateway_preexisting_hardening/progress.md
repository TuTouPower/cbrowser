---
tid: "t0159"
slug: "gateway_preexisting_hardening"
title: "Gateway 两处存量加固（t022 code review 顺带发现，非 t022 引入）"
kind: "entry"
created_at: "2026-11-03T23:35:50+08:00"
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
note: "当前 AuthorizationThrottle 已在 record_failure 后强制保留最多 1024 项，4096 唯一来源探针验证上限（原 fix_ref: t0022）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：t022；resolution=resolved；reason=当前 AuthorizationThrottle 已在 record_failure 后强制保留最多 1024 项，4096 唯一来源探针验证上限；Agent tunnel/action 均复检 profile/instance/session，tunnel 另检 conn 归属；现有跨 Profile 身份伪造集成测试本轮通过。两项均已有实现，不重复加固。
- 迁移来源：原 p025

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：当前 AuthorizationThrottle 已在 record_failure 后强制保留最多 1024 项，4096 唯一来源探针验证上限（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p025` 已闭环（resolved）：当前 AuthorizationThrottle 已在 record_failure 后强制保留最多 1024 项，4096 唯一来源探针验证上限（原 fix_ref: t0022）

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p025 迁移
