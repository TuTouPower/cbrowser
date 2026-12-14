---
tid: "t0211"
slug: "selkies_dual_mode_fallback_and_version_premise"
title: "核验 Selkies 版本前提并启用双模回退"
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
note: "用户裁决：只在 AGENTS.md 与 docs/specs/webrtc_remote_display.md 订正 Selkies 口径（上游默认 WebSocket、WebRTC 为显式开启、无 TURN 是当前同机拓扑结论）。双模回退、TURN/coTURN 按单人同机裁决不做"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：f04293f；resolution=obsolete；reason=用户裁决：只在 AGENTS.md 与 docs/specs/webrtc_remote_display.md 订正 Selkies 口径（上游默认 WebSocket、WebRTC 为显式开启、无 TURN 是当前同机拓扑结论）。双模回退、TURN/coTURN 按单人同机裁决不做；上游 main 版本代际差异不再复核
- 迁移来源：原 p077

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
