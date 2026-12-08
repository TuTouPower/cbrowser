# Task review t127（reviewer_focus: 代码）

- task：`t127_workbench_running_exact_and_overlay_cleanup`
- spec：`docs/tasks/t127_workbench_running_exact_and_overlay_cleanup/task.md`
- diff_anchor：`4853770d27622a7753f1f51b744b6af11482e76f`
- target：`git diff 4853770d27622a7753f1f51b744b6af11482e76f`
- round：1
- reviewed_at：2026-12-05T04:45:00+08:00

## Round 1

### Findings

无

### 结论

- 本轮新发现：0 条
- 未进表的提示：无
- 总体判断：`control_server.py`（`_filter_and_sort_profiles`）显式支持 `status == "running_exact"`（仅匹配归一化 `obs == "running"`，排除 `starting`），与 OpenAPI `cbrowser_v1.json` 及前端 `useProfilesQuery.ts` 桶语义完全一致；`session_pane.tsx` 已移除遗留 `<ClipboardPermissionHint />` 挂载，并同步删除已退役的 `ClipboardPermissionHint.tsx`、`clipboard_bridge.ts` 及未引用 `i18n` 词条，严格满足 `AC-0001`..`AC-0004`。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核验 `src/backend/cbrowser/next_core/control_server.py:738-748`，`status == "running_exact"` 仅保留 `obs == "running"`，`status == "running"` 保持 `running | starting` 并集。
- AC-0002：TICK-VALID，re_verified。核验 `SessionEntryPage.tsx:16-36` 请求 `status: "running_exact"` 并将返回的运行中环境同时供给列表与 `<WindowPicker>`。
- AC-0003：TICK-VALID，re_verified。核验 `session_pane.tsx` 已彻底移除 `<ClipboardPermissionHint />` 渲染，`ClipboardPermissionHint.tsx` 与 `clipboard_bridge.ts` 已移除，已连接单窗与分屏画面零剪贴板权限常驻浮层遮挡。
- AC-0004：TICK-VALID，re_verified。核验 `i18n.tsx` 中英文词典对称移除 4 个遗留词条，`docs/blueprint/frontend.md` 与 `docs/specs/profile_management.md` 已同步更新，`design:lint`、`design:check`、`test:types` 与生产构建全部通过。

coverage = 4 / 4

reviewed_scope: 05c2577d07503835

verdict: PASS
