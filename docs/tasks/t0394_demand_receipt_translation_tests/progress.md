---
tid: "t0394"
slug: "demand_receipt_translation_tests"
title: "capture_demand/keyframe 回执翻译层失败模式测试补强"
kind: "entry"
created_at: "2026-12-14T21:13:52+08:00"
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

- 直修补强：新增 `test_backend_demand_translation_failure_returns_false`，经真实 `DockerSandboxBackend` wrapper 断言 guest 恢复失败时 `set_capture_demand`/`request_keyframe` 均返回 False 且不重置基线代次、成功路径返回 True。此前仅 guest 原始回执与 core fake 两端有测，wrapper 翻译层恒 True 回归将无测试拦截。
- 2026-12-14T21:40:11+08:00 | finished: draft -> done (delivery_mode=direct; base=0634e0ca1333)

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
- 测试：`pytest tests/unit/test_t0391_background_rendering.py` 18 passed（含新增翻译层失败模式用例）；关联回归 test_t0389/test_t0390/test_preview_capture/test_next_core/integration 全绿（合计 63 passed 本轮附加运行）。日志：`.scratch/e2e_t0394/pytest.log`。
- 黑盒：纯测试新增，无运行时代码变更；以靶向套件实跑为据（经真实 DockerSandboxBackend.\_send_cmd 与 socketpair guest 链路），证据见 `.scratch/e2e_t0394/pytest.log`。
- review：无（delivery_mode=direct，跳过独立审阅）
- AC 判定：草稿直修不适用

### 结果摘要

- 补齐 capture_demand/keyframe 回执翻译层失败模式断言，关闭恒 True 回归盲区。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
