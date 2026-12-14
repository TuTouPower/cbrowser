---
tid: "t0401"
slug: "flow_wait_test_polish"
title: "t0400 评审遗留测试导入清理与锁/预算确定性加固"
kind: "entry"
created_at: "2026-12-15T02:07:37+08:00"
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

- 清理 `tests/unit/test_t0396_wait_error_recovery.py:14` 未使用导入 `SessionError` 与 `tests/unit/test_t0396_flow_wait_client.py:13` 未使用导入 `flow_mod`。
- 将 `tests/unit/test_t0396_render_wait_arbitration.py:485` `_make_fake_x11_reader._read_lock` 从 `threading.RLock()` 对齐为与生产一致的非重入 `threading.Lock()`，并随已合入的 `t0393` 退役移除该文件第 399–406 行已失效的 `capture_preview` 动作断言。
- 为 `tests/unit/test_t0396_wait_error_recovery.py` 的 `_download_via_viewer` 超时用例补充按轮次推进的确定性 `time.monotonic` 桩函数与 `0.5s` 预算，消除 2ms 墙钟抖动。
- 2026-12-15T03:07:57+08:00 | finished: draft -> done (delivery_mode=direct; base=716b16bc6f40)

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
- 测试：`PYTHONPATH=src/backend .scratch/gate_venv/bin/python -m pytest -q tests/unit/test_t0396*.py tests/integration/test_t0396*.py tests/unit/test_t0391_background_rendering.py tests/unit/test_t0390_damage_capture.py tests/unit/test_repo_hygiene.py` 全通过（日志存 `.scratch/e2e_t0401/pytest.log`），且 `git diff --check` 无告警。
- 黑盒：纯测试代码清理与确定性加固（无运行时源码或界面改动）；以非重入锁实跑与真实 ASGI/UDS 集成测试及 pytest 全绿日志为据，证据见 `.scratch/e2e_t0401/pytest.log`。
- review：无（`delivery_mode=direct`，跳过独立审阅）
- AC 判定：草稿直修不适用

### 结果摘要

- 清理测试未使用导入、对齐非重入 `_read_lock`、消除墙钟预算抖动并同步移除已合入 `t0393` 退役的 `capture_preview` 遗留测试调用。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
