---
tid: "t0357"
slug: "desktop_first_run_engine_and_preview"
title: "桌面首启引擎下载与预览采集链路缺失"
kind: "bug"
created_at: "2026-12-09T01:30:13+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0357_desktop_first_run_engine_and_preview"
worktree: ""
review_level: "single"
review_limit: "5"
verify_limit: "5"
diff_anchor: "cab2932d8e281b9147163f6199ed8a621228242e"
spec_source_sha: "6a68ae5c4a8de726a7de934af82c4130136d7f62"
depends_on: "t0356"
conflicts_with: ""
spec: "standalone_desktop_app"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-09T01:57:57+08:00 | promoted: draft -> todo (review_level=single)
- 2026-12-09 | desktop `serve --desktop` 首启自动调用 `ensure_desktop_engine_cache`（失败时提取稳定 `code` 记日志并保持控制面可访问）；`CowSnapshotStore` 新增 `storage/previews/<profile_id>.png` 原子持久化与重置/删除清理；新增 `POST /api/v1/profiles/{profile_id}/preview`、`GET /preview` 磁盘回退、`ProfileRuntimeStatusEvent.preview_captured_at` SSE 投影及前端 `Camera` 采集预览动作与状态同步；OpenAPI 契约与 `docs/blueprint/testing.md` 已同步更新。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-09T03:43:54+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0357_gen_f0001|minor|已修|`capture_preview` await 返回后复用 `_preview_guard` 复核存在/运行态/预览开关并发竞争并补回归用例|`src/backend/cbrowser/next_core/control_server.py:1622-1645`|
|t0357_gen_f0002|minor|已修|将 `EnvironmentRowActions` 统一为 `row.profile.capture_preview === true` fail-closed 判断|`src/frontend/src/features/profiles/EnvironmentTable.tsx:170`|

### Round 2 (2026-12-09T03:51:56+08:00)

Round 2 零 finding

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`scripts/run_gates.sh` 全量通过（`contract` 408 passed / 1 skipped，`unit` 760 cases，`integration` 28 passed，`frontend_test` 107 files / 833 passed，`design_lint` 0 error / 0 warning，`protocol_drift_check` 与 `frontend_build` 均通过）
- 黑盒：见 [`evidence/verification.txt`](evidence/verification.txt)（真实 `serve --desktop` 空缓存自动下载并启动 macOS 环境、运行态 `POST /preview` 返回 51927B PNG 且 `preview_captured_at` 持久化、停止态 `409` 拒绝、重启后回落磁盘一致 PNG、失败容错控制面仍 `200 OK` 并记录稳定原因码）
- review：PASS（single Round 1 两项 minor 已修并经 Round 2 复核消除，Round 2 零 finding，review_scope=cbebbbb8dd841315，见 [`review_general.md`](review_general.md)）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 完成桌面端首启钉扎引擎自动下载与失败降级日志、预览图持久化存储、手动预览采集 API/SSE/OpenAPI 契约与前端界面动作及全量自动化与真实进程黑盒验证。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。

- specs_index: docs/specs/standalone_desktop_app.md
