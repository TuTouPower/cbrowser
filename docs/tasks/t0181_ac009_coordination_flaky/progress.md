---
tid: "t0181"
slug: "ac009_coordination_flaky"
title: "ac009 协调类 integration 用例反复偶发失败"
kind: "entry"
created_at: "2026-11-07T04:06:38+08:00"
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
note: "t037 从根因修复：Supervisor 恢复后 observed_state=running 由独立事件驱动，与 coordinator clear_last_error 存在竞态导致 last_coordinator_error 残留（原 fix_ref: t0037）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：t037；resolution=resolved；reason=t037 从根因修复：Supervisor 恢复后 observed_state=running 由独立事件驱动，与 coordinator clear_last_error 存在竞态导致 last_coordinator_error 残留；get_last_error 增加收敛感知，GET runtime 与 SSE publish 在权威 runtime 收敛时清空残留。确定性红测 test_runtime_coordinator_error_settle.py 先红后绿，ac009 integration 连续 5 次通过。
- 迁移来源：原 p047

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：t037 从根因修复：Supervisor 恢复后 observed_state=running 由独立事件驱动，与 coordinator clear_last_error 存在竞态导致 last_coordinator_error 残留（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p047` 已闭环（resolved）：t037 从根因修复：Supervisor 恢复后 observed_state=running 由独立事件驱动，与 coordinator clear_last_error 存在竞态导致 last_coordinator_error 残留（原 fix_ref: t0037）

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p047 迁移
