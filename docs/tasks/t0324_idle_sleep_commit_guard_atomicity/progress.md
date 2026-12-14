---
tid: "t0324"
slug: "idle_sleep_commit_guard_atomicity"
title: "idle_sleep commit_guard 与最终 commit await 之间的窄窗口"
kind: "bug"
created_at: "2026-12-01T20:07:27+08:00"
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
note: "在 ProfileService.set_desired_state 持有 profile 锁期间增加 post-commit 校验：若 idle_sleep 在 session.commit() await 窗口期间被消费者打断则立即补偿恢复 running/wake，并补确定性回归测试（原 fix_ref: main）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：main；resolution=resolved；reason=在 ProfileService.set_desired_state 持有 profile 锁期间增加 post-commit 校验：若 idle_sleep 在 session.commit() await 窗口期间被消费者打断则立即补偿恢复 running/wake，并补确定性回归测试；tests/unit/test_t117_lifecycle_regressions.py 11 passed
- 迁移来源：原 p190

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：在 ProfileService.set_desired_state 持有 profile 锁期间增加 post-commit 校验：若 idle_sleep 在 session.commit() await 窗口期间被消费者打断则立即补偿恢复 running/wake，并补确定性回归测试（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p190` 已闭环（resolved）：在 ProfileService.set_desired_state 持有 profile 锁期间增加 post-commit 校验：若 idle_sleep 在 session.commit() await 窗口期间被消费者打断则立即补偿恢复 running/wake，并补确定性回归测试（原 fix_ref: main）

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p190 迁移
