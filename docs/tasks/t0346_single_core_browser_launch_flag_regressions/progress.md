---
tid: "t0346"
slug: "single_core_browser_launch_flag_regressions"
title: "修复单核切换丢失的浏览器启动参数与 Windows 变量字体命名实例规则"
kind: "bug"
created_at: "2026-12-08T11:40:25+08:00"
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
spec: "engine_upgrade_fingerprint_gate,runtime_lifecycle"
note: "来源：t0135-t0345 兑现度体检；t0278/t0086、t0310/t0114、t0308/t0113 AC-008 启动参数与 t0276/t0087 Windows 字体命名实例规则在单核重写后丢失（t0347 combined）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-08：体检确认单核 `build_cloakbrowser_launch_argv` 缺少三条旧 Runner 显式参数。TDD 先写 `tests/unit/test_t0346_launch_flag_regressions.py`，5 例红（4 failed + 1 空过）。实现：在基础参数区恢复 `--fingerprint-noise=false`、`--close-window-with-last-tab=never`；在恢复会话参数后按 `CBROWSER_RENDERER_PROCESS_LIMIT`（默认 2，0 关闭，非法回落 2）追加 `--renderer-process-limit`。
- 2026-12-08：同根因的 Windows 字体命名实例规则同批处理（t0347 combined 入本条）。TDD 先写 `tests/unit/test_t0346_windows_variable_font_instances.py`，3 例红。实现：新增 `_segoe_variable_scan_rules_xml()` 并在 `platform == "windows"` 时插入 `<match target="scan">` 规则；`render_profile_fontconfig_xml` 增加 `platform` 关键字；`docker_backend.py` 传 `prof.fingerprint_platform`；`guest_daemon.py` 的 `prepare-profile` 增加 `--font-platform` 并透传。
- 验证：定向 8 例过；`tests/unit` + `tests/integration` 621 passed / 34 subtests；模板契约 408 passed, 1 skipped；`git diff --check` 与 `md_format.py --check` 干净。
- 边界：`--fingerprint-screen-width/height` 未恢复。新路径由 Xvfb 屏幕尺寸与窗口几何承载，是否仍需引擎参数须真实引擎对照，不在本条猜测改动。真实字体度量（Text/Display/Small 725/718/752）需 Browser 镜像与真实 Runner，本机未配置。
- 2026-12-08T11:50:25+08:00 | finished: draft -> done (delivery_mode=direct; base=b483c9ca10c5)

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round N (YYYY-MM-DDThh:mm:ss+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0000_code_f0000|critical/important/minor|已修/遗留/撤回|一句话|文件:行 / tNNNN|

无 finding 时写“Round N 零 finding”。

无（delivery_mode=direct，跳过独立审阅）。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`PYTHONPATH=src/backend .venv/bin/python -m pytest tests/unit tests/integration -q` → 621 passed / 34 subtests；定向 `tests/unit/test_t0346_launch_flag_regressions.py` 5 passed 与 `tests/unit/test_t0346_windows_variable_font_instances.py` 3 passed；模板契约 408 passed, 1 skipped
- 黑盒：无（testing.md 黑盒门禁需真实 Docker/Chrome 与镜像，本机未配置，真实引擎对照另记）
- review：无（delivery_mode=direct，跳过独立审阅）
- AC 判定：草稿直修不适用

### 结果摘要

- 恢复三条单核切换丢失的启动参数：关闭引擎指纹噪声、末页替换而非退出、渲染进程上限（默认 2，可用 `CBROWSER_RENDERER_PROCESS_LIMIT` 覆盖）。
- 恢复 Windows 字体集的 Segoe UI Variable Text/Display/Small 光学命名实例扫描规则，按平台传入渲染器，macOS 不暴露。

### 长期文档闭环

- specs_index: 已登记 `docs/specs/engine_upgrade_fingerprint_gate.md`、`docs/specs/runtime_lifecycle.md` 与 `docs/specs/fingerprint_platform.md` 的 `tasks`（t0346）。
