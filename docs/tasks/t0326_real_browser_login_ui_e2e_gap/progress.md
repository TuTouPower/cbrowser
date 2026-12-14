---
tid: "t0326"
slug: "real_browser_login_ui_e2e_gap"
title: "真实浏览器登录与UI端到端测试缺失"
kind: "bug"
created_at: "2026-12-04T14:42:44+08:00"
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
note: "已为生产 ApiClient/ProfileEventsClient 强制绑定 globalThis.fetch 宿主并补齐单测（100 files/814 passed），修复 DiagnosticsOverlay 重新打开时原生画布遥测滞后缺陷，并补齐加载生产 dist 产物的真实 Chromium 全链路 UI E2E（tests/e2e/test_p192_real_browser_ui_e2e.py 实跑通过）（原 fix_ref: 346b945）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：346b945；resolution=resolved；reason=已为生产 ApiClient/ProfileEventsClient 强制绑定 globalThis.fetch 宿主并补齐单测（100 files/814 passed），修复 DiagnosticsOverlay 重新打开时原生画布遥测滞后缺陷，并补齐加载生产 dist 产物的真实 Chromium 全链路 UI E2E（tests/e2e/test_p192_real_browser_ui_e2e.py 实跑通过）
- 迁移来源：原 p192

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：已为生产 ApiClient/ProfileEventsClient 强制绑定 globalThis.fetch 宿主并补齐单测（100 files/814 passed），修复 DiagnosticsOverlay 重新打开时原生画布遥测滞后缺陷，并补齐加载生产 dist 产物的真实 Chromium 全链路 UI E2E（tests/e2e/test_p192_real_browser_ui_e2e.py 实跑通过）（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p192` 已闭环（resolved）：已为生产 ApiClient/ProfileEventsClient 强制绑定 globalThis.fetch 宿主并补齐单测（100 files/814 passed），修复 DiagnosticsOverlay 重新打开时原生画布遥测滞后缺陷，并补齐加载生产 dist 产物的真实 Chromium 全链路 UI E2E（tests/e2e/test_p192_real_browser_ui_e2e.py 实跑通过）（原 fix_ref: 346b945）

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p192 迁移
