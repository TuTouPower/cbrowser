---
tid: "t0136"
slug: "policy_failure_test_conditional_asserts"
title: "去除 policy failure E2E 中被 if 包裹的断言"
kind: "entry"
created_at: "2026-10-30T10:07:19+08:00"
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
note: "t005 Round2 前改为无条件断言，真实 policy failure E2E 复跑 1 passed（.scratch/t005_final/round1/policy_failure_p002.log）（原 fix_ref: t0005）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：t005；resolution=resolved；reason=t005 Round2 前改为无条件断言，真实 policy failure E2E 复跑 1 passed（.scratch/t005_final/round1/policy_failure_p002.log）
- 迁移来源：原 p002

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：t005 Round2 前改为无条件断言，真实 policy failure E2E 复跑 1 passed（.scratch/t005_final/round1/policy_failure_p002.log）（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p002` 已闭环（resolved）：t005 Round2 前改为无条件断言，真实 policy failure E2E 复跑 1 passed（.scratch/t005_final/round1/policy_failure_p002.log）（原 fix_ref: t0005）

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p002 迁移
