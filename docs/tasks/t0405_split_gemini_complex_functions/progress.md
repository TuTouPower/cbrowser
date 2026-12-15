---
tid: "t0405"
slug: "split_gemini_complex_functions"
title: "拆分 Gemini 高复杂度函数并递减复杂度存量豁免"
kind: "entry"
created_at: "2026-12-15T18:35:25+08:00"
status: "draft"
delivery_mode: ""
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
note: "来源 t0404 范围外拆分（用户确认另立）：t0402 Round2 code_f0013 按近似 McCabe（含 or/三元）口径仍有 9 函数 CC>=15（download_generated_image/_reply/_create_image/_ensure_gemini_ready/delete_conversation_flow/_select_chat/_scroll_for_more_chats/_send/_send_image），ruff C901 口径已 <=10 达标。t0404 已落 pyproject C901 基线与 39 文件存量豁免清单；本任务按状态机职责继续拆分高复杂度函数并逐文件递减豁免，行为须由现有 38 项靶向测试与实机链路锁定。"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

无

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round N (YYYY-MM-DDThh:mm:ss+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0000_code_f0000|critical/important/minor|已修/遗留/撤回|一句话|文件:行 / tNNNN|

无 finding 时写“Round N 零 finding”。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足 / 未满足
- 测试：待执行时填写（靶向单测与关联静态检查命令及结果）
- 黑盒：待执行时填写（真实运行载体 + 端到端操作步骤 + 观测结果 + 实景证据目录；纯文档写「无运行时变更（纯文档）」）
- review：待执行时填写
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 待执行时填写；遗留只写引用，不复制正文

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
