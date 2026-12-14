---
tid: "t0233"
slug: "cdp_host_origin_handler"
title: "CDP 回环端口缺 host-origin 校验，域名 Host / 跨 Origin WS 返 500 应 403"
kind: "bug"
created_at: "2026-11-14T19:12:50+08:00"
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
note: "新增 cdp_guard.py 与 36 例单测/集成，重建 browser 镜像后 t064 边界 E2E 1 passed、gate5 全绿，原断言未改"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：683aa10；resolution=resolved；reason=新增 cdp_guard.py 与 36 例单测/集成，重建 browser 镜像后 t064 边界 E2E 1 passed、gate5 全绿，原断言未改
- 迁移来源：原 p099

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：新增 cdp_guard.py 与 36 例单测/集成，重建 browser 镜像后 t064 边界 E2E 1 passed、gate5 全绿，原断言未改（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p099` 已闭环（resolved）：新增 cdp_guard.py 与 36 例单测/集成，重建 browser 镜像后 t064 边界 E2E 1 passed、gate5 全绿，原断言未改

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p099 迁移
