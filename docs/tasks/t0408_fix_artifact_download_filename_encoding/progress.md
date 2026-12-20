---
tid: "t0408"
slug: "fix_artifact_download_filename_encoding"
title: "修复 Artifact 下载中文文件名变为下划线"
kind: "bug"
created_at: "2026-12-21T07:17:32+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0408_fix_artifact_download_filename_encoding"
worktree: ""
review_level: "single"
review_limit: "5"
verify_limit: "5"
diff_anchor: "8db1e819e4141c3227ac8198932ef4e8de7bd6bd"
spec_source_sha: "8db1e819e4141c3227ac8198932ef4e8de7bd6bd"
depends_on: ""
conflicts_with: ""
spec: "storage_and_artifacts"
note: "用户 2026-12-21 反馈：环境文件列表中文名正常，点击下载后中文全部变为下划线"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-21：根因核实为 `asgi_media_routes.py` 下载响应头将含中文的文件名以 `latin1` 替换编码（中文变 `?`），Chrome 保存时替换为 `_`；改为 ASCII 安全回退 `filename` + RFC 5987 UTF-8 `filename*`，并保留原附件响应类型。
- 2026-12-21：新增 `tests/unit/test_t0408_artifact_download_filename.py` 覆盖两个下载路径、中文/空格/纯 ASCII 文件名与头注入清洗；扩展真实浏览器 E2E 校验点击下载后的保存文件名。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-21T07:28:33+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0408_gen_f0001|minor|遗留|头注入用例经由上传清洗路径，未直接覆盖响应头构造器的引号、控制字符与空白回退分支，转旁支草稿补充直接单测|t0409|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`PYTHONPATH=src/backend:tests/fixtures .../gate_venv/bin/python -m pytest tests/unit/test_t0408_artifact_download_filename.py tests/unit/test_t0395_download_watch_and_sleep_guard.py tests/unit/test_p194_download_auto_sync.py tests/integration/test_next_core_asgi_lifecycle.py tests/integration/test_t120_asgi_persistent_sessions.py -q -n 0` 通过（18 passed）；`pytest tests/e2e/test_p192_real_browser_ui_e2e.py -q -n 0` 通过（1 passed）；`uvx ruff check src/backend/cbrowser/next_core/asgi_media_routes.py tests/unit/test_t0408_artifact_download_filename.py` 通过；`npm --prefix src/frontend run build` 通过并验证 dist 新鲜度。
- 黑盒：真实 ASGI 服务进程（`create_asgi_app` + uvicorn，加载生产前端 dist）与真实 Chrome 159.0.8154.112 无头浏览器；登录进入 `/profiles/{id}/files`，确认列表展示 `WorkBuddy入门与Harness_15阶段.md`，点击下载按钮并保存，刷新页面后重复下载；观测 `suggested_filename` 与落盘文件名均为 `WorkBuddy入门与Harness_15阶段.md`，内容 24 字节一致。证据：`.scratch/e2e_t0408/files_page_real_chrome.png`、`.scratch/e2e_t0408/real_chrome_result.json`、`.scratch/e2e_t0408/real_chrome_run.log`、`.scratch/e2e_t0408/p192_real_browser.log`。
- review：Round 1 PASS（single），无 critical/important；1 条 minor 遗留至 t0409。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 修复 Artifact 下载响应 `Content-Disposition` 中文文件名编码，两个下载入口保留原始文件名；新增单测与真实 Chrome E2E 回归，长期 spec 与 blueprint 已同步。minor 遗留见 t0409。

### 长期文档闭环

- 已更新 `docs/specs/storage_and_artifacts.md` 与 `docs/blueprint/artifacts.md`：下载响应头 ASCII 回退与 UTF-8 `filename*` 契约，下载时保留原始中文文件名。
