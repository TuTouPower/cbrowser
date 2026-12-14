---
tid: "t0191"
slug: "supervisor_event_feedback_loop"
title: "Supervisor 容器事件自激导致扫描空转"
kind: "bug"
created_at: "2026-11-10T15:20:54+08:00"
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
note: "runner 容器事件改为拓扑谓词触发（仅 browser/stream/gateway 的 create/start/restart/die/destroy/kill/stop/oom/pause/unpause/rename），剔除 healthcheck exec\\_\\* 与 supervisor 自身 policy/x11/cache-init helper 事件，补 11 条纯谓词单测（原 fix_ref: main）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：main；resolution=resolved；reason=runner 容器事件改为拓扑谓词触发（仅 browser/stream/gateway 的 create/start/restart/die/destroy/kill/stop/oom/pause/unpause/rename），剔除 healthcheck exec\_\* 与 supervisor 自身 policy/x11/cache-init helper 事件，补 11 条纯谓词单测
- 迁移来源：原 p057

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：runner 容器事件改为拓扑谓词触发（仅 browser/stream/gateway 的 create/start/restart/die/destroy/kill/stop/oom/pause/unpause/rename），剔除 healthcheck exec\_\* 与 supervisor 自身 policy/x11/cache-init helper 事件，补 11 条纯谓词单测（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p057` 已闭环（resolved）：runner 容器事件改为拓扑谓词触发（仅 browser/stream/gateway 的 create/start/restart/die/destroy/kill/stop/oom/pause/unpause/rename），剔除 healthcheck exec\_\* 与 supervisor 自身 policy/x11/cache-init helper 事件，补 11 条纯谓词单测（原 fix_ref: main）

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p057 迁移
