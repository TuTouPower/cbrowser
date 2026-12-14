---
tid: "t0373"
slug: "container_data_backup_cutover_and_redeploy"
title: "容器存量数据冷备迁移、双镜像重建切换与本机桌面卸载验收"
kind: "entry"
created_at: "2026-12-12T21:26:44+08:00"
status: "dropped"
delivery_mode: ""
resolution: "obsolete"
branch: ""
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: ""
spec_source_sha: ""
depends_on: "t0370,t0371,t0372,t0376"
conflicts_with: ""
spec: "release_deployment"
note: "一次性全量优化完成后执行命名卷冷备、无损数据接管迁移、新双镜像重建验收及本机桌面残留卸载; rewound: effective=active -> todo（main 记录为 todo）; 合入 t0376-t0372 链及 t0377 修复后重定基至最新 main 重跑容器与 E2E 门禁; dropped(obsolete): run-close blocked 后再 rewind 触发模板 ledger 锁定无法重开 worktree；依用户方案 A 丢弃并等价立项 t0378 基于最新 main 收尾"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-13T03:01:27+08:00 | rewound: effective=active -> todo（main 记录为 todo）; 合入 t0376-t0372 链及 t0377 修复后重定基至最新 main 重跑容器与 E2E 门禁
- 2026-12-13T03:15:00+08:00 | dropped (obsolete): run-close blocked 后再 rewind 触发模板 ledger 锁定无法重开 worktree；依用户方案 A 丢弃并等价立项 t0378 基于最新 main 收尾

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
