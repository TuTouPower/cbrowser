---
tid: "t0397"
slug: "damage_tick_pixel_assertions"
title: "t0392 评审遗留：handler/竞态用例像素重构断言补强"
kind: "entry"
created_at: "2026-12-14T21:49:27+08:00"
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

- 补强 `tests/unit/test_t0390_damage_capture.py` 的 `test_reset_during_full_tick_never_marks_baseline_valid`（校验在途拍 `pkt` 全覆盖 `W * H` 且 `_apply` 像素逐字节等于参考帧，显式断言下一拍 `next_pkt is None` 且 `_damage_baseline_valid is True`）与 `test_handler_request_keyframe_while_enabled_emits_full_frame`（对 handler 返回帧 `_apply` 后断言逐字节等于参考帧）。
- 2026-12-15T03:06:18+08:00 | finished: draft -> done (delivery_mode=direct; base=5db5c92dae5a)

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
- 测试：`PYTHONPATH=src/backend .scratch/gate_venv/bin/python -m pytest -q tests/unit/test_t0390_damage_capture.py tests/unit/test_t0391_background_rendering.py tests/unit/test_repo_hygiene.py`（见 `.scratch/e2e_t0397/pytest.log`）全部通过，且 `git diff --check` 无告警。
- 黑盒：纯测试代码变更（无运行时源码或界面改动）；以真实 `GuestSandboxDaemon` + `socketpair` + `DockerSandboxBackend` 链路靶向套件实跑校验为据，日志存 `.scratch/e2e_t0397/pytest.log`。
- review：无（`delivery_mode=direct`，跳过独立审阅）
- AC 判定：草稿直修不适用

### 结果摘要

- 补齐 `test_t0390_damage_capture.py` 竞态在途拍与 handler 关键帧回归的像素重构与下拍返回值断言。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
