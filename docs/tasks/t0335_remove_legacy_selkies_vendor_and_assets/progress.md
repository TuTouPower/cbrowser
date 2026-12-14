---
tid: "t0335"
slug: "remove_legacy_selkies_vendor_and_assets"
title: "彻底清理单核架构不再使用的 Selkies 前端资源、jsdb 与构建校验链"
kind: "entry"
created_at: "2026-12-05T01:24:42+08:00"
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
note: "transferred to t0125: 已转入正式任务 t125（remove_legacy_selkies_vendor_and_assets）统一清理遗留 Selkies 前端资源、1994 个 jsdb JSON、vendor/wheel 脚本、未使用依赖与过时测试文档"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：t125；resolution=transferred；reason=已转入正式任务 t125（remove_legacy_selkies_vendor_and_assets）统一清理遗留 Selkies 前端资源、1994 个 jsdb JSON、vendor/wheel 脚本、未使用依赖与过时测试文档
- 迁移来源：原 p201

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
