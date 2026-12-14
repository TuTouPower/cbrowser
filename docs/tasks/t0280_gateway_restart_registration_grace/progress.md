---
tid: "t0280"
slug: "gateway_restart_registration_grace"
title: "Gateway 重启期间清除活跃会话注册状态导致健康 Stream 容器被误替换"
kind: "bug"
created_at: "2026-11-19T18:55:26+08:00"
created_at_source: "git-backfill"
status: "dropped"
delivery_mode: ""
resolution: "combined"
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
note: "transferred to t0091: 已核实 Gateway 瞬断/重启边界误清 known=True 会话恢复宽限的根因（gateway_missing 与 gateway_unreachable 两处同类位点），立项 t091 处理"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：t091；resolution=transferred；reason=已核实 Gateway 瞬断/重启边界误清 known=True 会话恢复宽限的根因（gateway_missing 与 gateway_unreachable 两处同类位点），立项 t091 处理
- 迁移来源：原 p146

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足 / 未满足
- 测试：待执行时填写
- 黑盒：待执行时填写
- review：待执行时填写
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 待执行时填写；遗留只写引用，不复制正文

### 长期文档闭环

在 active spec 的 front matter `tasks` 清单中登记当前 tid（`task.py specs --json`）；无长期 spec 变更时写 `- specs_index: not_applicable: 具体原因`。
