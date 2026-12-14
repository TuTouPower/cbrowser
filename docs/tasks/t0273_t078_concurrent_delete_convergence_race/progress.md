---
tid: "t0273"
slug: "t078_concurrent_delete_convergence_race"
title: "t078 并发删除收敛竞态：两并发请求偶发生成 2 个 intent"
kind: "bug"
created_at: "2026-11-19T04:57:53+08:00"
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
note: "t085 修复并发删除收敛竞态：per-profile 锁原子化收敛判定、IntegrityError 重试回退、accepted 守卫 sibling 标 done（原 fix_ref: t0085）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：t085；resolution=resolved；reason=t085 修复并发删除收敛竞态：per-profile 锁原子化收敛判定、IntegrityError 重试回退、accepted 守卫 sibling 标 done；压力测试与 3 轮 -n 4 复跑全绿
- 迁移来源：原 p139

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：t085 修复并发删除收敛竞态：per-profile 锁原子化收敛判定、IntegrityError 重试回退、accepted 守卫 sibling 标 done（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p139` 已闭环（resolved）：t085 修复并发删除收敛竞态：per-profile 锁原子化收敛判定、IntegrityError 重试回退、accepted 守卫 sibling 标 done（原 fix_ref: t0085）

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p139 迁移
