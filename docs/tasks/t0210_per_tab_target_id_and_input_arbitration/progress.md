---
tid: "t0210"
slug: "per_tab_target_id_and_input_arbitration"
title: "per-tab targetId 映射与 viewer 输入单点仲裁"
kind: "entry"
created_at: "2026-11-13T19:21:59+08:00"
created_at_source: "git-backfill"
status: "dropped"
delivery_mode: ""
resolution: "obsolete"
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
note: "用户裁决：本产品是单人单机使用的隐私浏览器，切换环境即切换一个完整的浏览器，浏览器内部页面由用户自己操控"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：f04293f；resolution=obsolete；reason=用户裁决：本产品是单人单机使用的隐私浏览器，切换环境即切换一个完整的浏览器，浏览器内部页面由用户自己操控；标签页绑定、多 viewer 输入仲裁、control token、踢 viewer 属多人协作产品形态，与本产品不符，不做。p076 与 ADR 007 并发输入契约冲突一并消失，无需裁决
- 迁移来源：原 p076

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
