---
tid: "t0351"
slug: "desktop_app_oms_gui_e2e"
title: "桌面应用 OMS 真机 GUI 端到端功能与回退验收"
kind: "entry"
created_at: "2026-12-08T13:55:38+08:00"
status: "dropped"
delivery_mode: ""
resolution: "combined"
branch: ""
worktree: ""
review_level: "single"
review_limit: "5"
verify_limit: "5"
diff_anchor: ""
spec_source_sha: ""
depends_on: "t0350"
conflicts_with: ""
spec: "standalone_desktop_app"
note: "从 t0175 拆出：OMS 操控技能端到端桌面 GUI 验收与并存/回退实测; rewound: effective=active -> todo（main 记录为 todo）; Round 1 review t0351_gen_f0001：基座 b39910c7 不含已合入 main 的 t0356/t0357，需按当前 main 重建 task 现场后重跑真机验收; dropped(combined): 基座 b39910c7 缺 t0356/t0357，无法满足 AC-0001/0002；由 t0358 在含前序修复的 main 上承接"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-09T06:34:23+08:00 | rewound: effective=active -> todo（main 记录为 todo）; Round 1 review t0351_gen_f0001：基座 b39910c7 不含已合入 main 的 t0356/t0357，需按当前 main 重建 task 现场后重跑真机验收
- 2026-12-09T06:35:21+08:00 | dropped (combined): 基座 b39910c7 缺 t0356/t0357，无法满足 AC-0001/0002；由 t0358 在含前序修复的 main 上承接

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
- 测试：待执行时填写
- 黑盒：待执行时填写
- review：待执行时填写
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 待执行时填写；遗留只写引用，不复制正文

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
