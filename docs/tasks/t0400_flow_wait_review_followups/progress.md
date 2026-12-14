---
tid: "t0400"
slug: "flow_wait_review_followups"
title: "t0396 Round 2 评审遗留复杂度拆分与测试清理"
kind: "entry"
created_at: "2026-12-15T00:50:30+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0400_flow_wait_review_followups"
worktree: ""
review_level: "single"
review_limit: "5"
verify_limit: "5"
diff_anchor: "bf5cf820fd3c740eb6d2ba4228a89286cf35bfd7"
spec_source_sha: "bf5cf820fd3c740eb6d2ba4228a89286cf35bfd7"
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

- 2026-12-15T01:49:57+08:00 | promoted: draft -> todo (review_level=single)
- 拆分 `src/backend/cbrowser/next_core/guest_daemon.py` 的 `X11FramebufferReader.set_browser_occluded`（CC=6）为 `_collect_matching_windows_locked`（5）、`_find_pid_windows_locked`（4）、`_map_and_activate_locked`（2）、`_await_window_iconify`（6）与 `_restore_and_focus_window`（7），保持既有 `_read_lock` 持锁窗口、重发节拍及 `IsViewable`（`map_state == 2`）后设焦点顺序不变。
- 清理 `tests/unit/test_t0396_wait_error_recovery.py` 未使用 `_image` 导入与占位断言，将 `_WaitCapableSession` 改为跟踪 `exit_attempted` / `evals_after_exit_attempt` 并验证 `restore_failed` 后零等待期复查，修正 `tests/unit/test_t0396_flow_wait_client.py:441` 注释，补齐 `test_download_via_viewer_format_clicked_timeout_exits_wait_and_raises_transient_error`、`test_flow_actions_with_set_render_wait_max_cost_and_single_submit` 及 `test_guest_x11_set_browser_occluded_paths_and_complexity`。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-15T02:02:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0400_gen_f0001|minor|遗留|Round 1 通用复审已 PASS，按收敛规则不改已审文件，基线未用 `SessionError` 导入转由旁支草稿清理|t0401|
|t0400_gen_f0002|minor|遗留|`_make_fake_x11_reader` 锁类型由 `RLock` 对齐非重入 `Lock` 转交旁支草稿加固|t0401|
|t0400_gen_f0003|minor|遗留|`_download_via_viewer` 超时用例确定性时钟加固转交旁支草稿处理|t0401|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`PYTHONPATH=src/backend ../cbrowser/.scratch/gate_venv/bin/python -m pytest -q tests/unit/test_t0391_background_rendering.py tests/unit/test_t0396*.py tests/integration/test_t0396*.py tests/unit/test_t0385_google_flow_generation_cli.py tests/unit/test_repo_hygiene.py tests/unit/test_t0370_legacy_cleanup_and_deps.py`（105 passed in 54.04s），`py_compile`、`git diff --check` 与 AST McCabe 圈复杂度校验（`set_browser_occluded` 及全部新增辅助方法 CC 2–7 < 15）通过。
- 黑盒：在隔离 `cbrowser-zygote:2.0.0` 容器（`cbrowser-e2e-t0400`，只读挂载重构后的 `next_core/` 与只读 `cbrowser-data` 引擎卷）启动真实 `Xvfb :99`、Openbox WM 与 CloakBrowser Chromium 窗口（1280x720），通过重构后的 `X11FramebufferReader.set_browser_occluded` 依次执行遮蔽（`ok_engage=true`、`occluded_frame_map_state=0`）与恢复聚焦（`ok_restore=true`、`restored_client_map_state=2`），捕获还原帧字节完全匹配并呈现在实景截图；客观证据存于 `.scratch/e2e_t0400/report.json` 与 `.scratch/e2e_t0400/restored.png`（探针脚本 `.scratch/e2e_t0400/probe_inside.py`）。
- review：Round 1 通用独立评审通过（[`review_general.md`](review_general.md)，`verdict: PASS`、`coverage = 3 / 3`、0 critical / 0 important，3 条非阻塞 `minor` 已转记旁支草稿 [`t0401`](../t0401_flow_wait_test_polish/task.md)）。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 完成 `X11FramebufferReader.set_browser_occluded` 拆分（全部相关方法 CC 2–7 < 15）与 `t0396` 遗留测试清理、`_download_via_viewer` `transient_error` 超时分支及完整 Flow 动作回归补充；105 项定向单测/集成与真实 Zygote X11 容器遮蔽恢复 E2E 全绿，3 条非阻塞 `minor` 转记 [`t0401`](../t0401_flow_wait_test_polish/task.md)。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
