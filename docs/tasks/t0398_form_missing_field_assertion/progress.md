---
tid: "t0398"
slug: "form_missing_field_assertion"
title: "ProfileForm 已删字段缺席循环补 capture_preview 键"
kind: "entry"
created_at: "2026-12-14T22:27:41+08:00"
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
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 在 `src/frontend/src/features/profiles/ProfileForm.test.tsx` 已删字段缺席检查数组中补充 `"capture_preview"`，校验表单提交载荷不含已退役键。
- 2026-12-15T03:07:05+08:00 | finished: draft -> done (delivery_mode=direct; base=1468993e779d)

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
- 结果：全部满足
- 测试：`npm --prefix src/frontend test -- src/features/profiles/ProfileForm.test.tsx` 与 `PYTHONPATH=src/backend .scratch/gate_venv/bin/python -m pytest -q tests/unit/test_repo_hygiene.py` 全绿（日志见 `.scratch/e2e_t0398/test.log`），且 `git diff --check` 无告警。
- 黑盒：纯前端单测断言补强，无运行时生产代码变更；以真实 Vitest 渲染组件并触发提交校验 `capture_preview` 缺席为据，日志存 `.scratch/e2e_t0398/test.log`。
- review：无（`delivery_mode=direct`，跳过独立审阅）
- AC 判定：草稿直修不适用

### 结果摘要

- 为 `ProfileForm.test.tsx` 补齐 `"capture_preview"` 已删字段缺席回归断言。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
