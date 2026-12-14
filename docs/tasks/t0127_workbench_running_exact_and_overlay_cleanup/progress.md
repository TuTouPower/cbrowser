---
tid: "t0127"
slug: "workbench_running_exact_and_overlay_cleanup"
title: "修复工作台入口页 running_exact 过滤失效并移除遗留剪贴板权限常驻浮层"
kind: "entry"
created_at: "2026-12-05T04:33:24+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0127_workbench_running_exact_and_overlay_cleanup"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "4853770d27622a7753f1f51b744b6af11482e76f"
spec_source_sha: "4853770d27622a7753f1f51b744b6af11482e76f"
depends_on: ""
conflicts_with: ""
spec: "profile_management,webrtc_remote_display"
note: "来源 p205 + p206：修复单核后端 /api/v1/profiles/collection 漏实现 status=running_exact 导致工作台入口误报无运行环境，并彻底移除遗留 Selkies 剪贴板权限常驻浮层"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 按 TDD 先红后绿先行编写 `tests/unit/test_t127_running_exact_collection.py` 与 `src/frontend/src/features/browser-session/t127_workbench_entry_and_no_clipboard_overlay.test.tsx`，确认后端 `status=running_exact` 返回 `0` 条及前端已连接画布渲染 `sess-clipboard-hint` 红灯失败。
- 在 `src/backend/cbrowser/next_core/control_server.py`（`_filter_and_sort_profiles`）显式实现 `status == "running_exact"`（仅匹配归一化 `obs == "running"`，排除 `starting`），保持 `status == "running"` 包含 `running` + `starting` 的桶语义不变。
- 从 `session_pane.tsx` 移除 `<ClipboardPermissionHint />` 挂载，整体删除已随原生 `NativeSurfaceCanvas` `onPaste` 架构退役的 `ClipboardPermissionHint.tsx`、`clipboard_bridge.ts` 及旧 WebRTC 测试 `ClipboardPermissionHint.test.tsx`，同步清理 `i18n.tsx` 中英文遗留词条并更新 `docs/blueprint/frontend.md` 与 `docs/specs/profile_management.md`。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-12-05T04:41:00+08:00)

Round 1 零 finding

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`pytest tests/unit/test_t127_running_exact_collection.py tests/unit/test_next_core_subsystems.py tests/integration/test_next_core_asgi_lifecycle.py`（10 passed）、`npm run design:lint`、`npm run design:check`、`npm run test:types`、Vitest `browser-session/` 与 `i18n.test.tsx`（24 files / 203 passed）及 Vite 生产构建（含 `verify:dist`）全部通过
- 黑盒：通过 `SingleCoreControlHub` 协议级请求验证多态环境下 `status=running_exact` 与 `status=running` 精确返回集，并通过组件集成测试验证 `SessionEntryPage` + `WindowPicker` 运行中环境展示及单窗/分屏已连接画布零剪贴板权限常驻浮层
- review：`review_code.md` PASS，`review_test.md` PASS（Round 1）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 修复单核后端 `/api/v1/profiles/collection?status=running_exact` 过滤断层，恢复工作台入口页运行中环境列表与右上角窗口选择器；彻底移除遗留 Selkies 剪贴板权限常驻提示浮层，消除已连接会话左下角遮挡。

### 长期文档闭环

- specs_index: `docs/specs/profile_management.md` front matter `tasks` 已登记 `t127`，并同步更新 `docs/blueprint/frontend.md`。
