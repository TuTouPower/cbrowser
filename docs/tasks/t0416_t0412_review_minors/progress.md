---
tid: "t0416"
slug: "t0412_review_minors"
title: "收尾 t0412 评审遗留：CLI 重领凭据、SSE 续期/回收契约与续期测试时钟注入"
kind: "bug"
created_at: "2026-12-21T10:40:52+08:00"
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
spec: "storage_and_artifacts"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-21：修复 CLI `_ack_pending_download` 409 重领后回写新 claim token，后续瞬时失败沿用新凭据重试；后台巡检 SSE 对单条新增/移除/超时回收补充 `change` 与 `download_id`，文档明确 `renew` 仅续期不推送 SSE；`create_asgi_app` 增加 `pending_download_clock` 公开注入，续期测试改用响应 `claim_expires_at` 断言并移除私有字段读写。
- 2026-12-21T12:01:04+08:00 | finished: draft -> done (delivery_mode=direct; base=b23b09683ae4)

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
- 测试：`PYTHONPATH=src/backend:tests/fixtures .../gate_venv/bin/python -m pytest tests/unit/test_t0412_pending_download_delivery.py tests/unit/test_t0412_control_client_pending.py tests/unit/test_t0395_download_watch_and_sleep_guard.py tests/unit/test_next_core_subsystems.py tests/unit/test_t0372_core_decouple_and_unified_cli.py -q -n 0` 通过（34 passed）；`md_format.py --changed` 无改动；`git diff --check` 通过。
- 黑盒：真实 uvicorn ASGI 服务进程 + 真实 `ControlPlaneClient` HTTP 拉取与 SSE 订阅：验证后台领取超时回收推送带 `change=released`/`download_id` 的 `pending_downloads_changed` 帧、`renew` 返回新过期时间、content/ack 清理临时文件、CLI `pull_artifact` 完整拉取并删除待投递项；未重启现有部署容器。证据：`.scratch/e2e_t0416/live_check.log`、`.scratch/e2e_t0416/targeted_tests.log`。
- review：无（delivery_mode=direct，跳过独立审阅）
- AC 判定：草稿直修不适用

### 结果摘要

- 修复 CLI 重领凭据回写、统一后台回收 SSE 字段与续期契约、移除续期测试对私有字段依赖。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
