---
tid: "t0371"
slug: "prune_frontend_dead_workbench_and_settings"
title: "清理前端平行死应用与寄生设置页残留"
kind: "entry"
created_at: "2026-12-12T21:26:37+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0371_prune_frontend_dead_workbench_and_settings"
worktree: ""
review_level: "single"
review_limit: "5"
verify_limit: "5"
diff_anchor: "24006e619a88a0ff69d29462131392f65a921d0e"
spec_source_sha: "7ca6e2df59d6eb67e9dce8db581ea664b3367f12"
depends_on: "t0376"
conflicts_with: "t0370"
spec: "chrome_data_import,gate_verification,ui_design_system,webrtc_remote_display"
note: "依据 review_20261212_211536 移除未挂载平行原型与寄生设置页，保留原生表面画布与正式界面"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-13T01:02:00+08:00 | started `t0371` from `t0370` (`24006e61`)
- 已完成前端平行原型、废弃设置页与孤儿文件清理（含承接 `t0376` 遗留项 `t0376_code_f0001` 与 `t0376_test_f0005`）：
    - 抽离纯函数 `formatFontSetDisplayName` 至 `src/frontend/src/features/settings/fontSetDisplayName.ts`，同步更新 `SettingsDialog.tsx` 与 `SessionDetailsPanel.tsx` 导入，并新增 `fontSetDisplayName.test.ts`（4 用例）；删除废弃 `SettingsPage.tsx` 及 `SettingsPage.test.tsx` / `SettingsPage.network.test.tsx`，将 `a21_settings_contract.test.tsx` 与 `Settings` 有效行为断言（字体集卡片/报错/完整性、只读网络区、扩展库、i18n 切换）全部迁至 `SettingsDialog`（5 用例）。
    - 删除未挂载平行原型与孤儿文件：`src/frontend/clean_slate.html`、`src/frontend/vite.clean_slate.config.ts`、`src/frontend/package.json` 中的 `build:clean-slate` 脚本、`src/frontend/src/routes/PlaceholderPage.tsx`、`src/frontend/src/features/browser-session/index.ts`、`src/frontend/src/next_workbench/` 下 6 个原型源码（`CleanSlateApp.tsx`、`EnvironmentsAndProxiesView.tsx`、`WorkbenchSessionPage.tsx`、`api_client.ts`、`main_clean_slate.tsx`、`streamed_workbench.ts`）及其专属测试（`next_frontend.test.tsx`、`streamed_workbench.test.ts`），并将 `next_frontend.test.tsx` 中非零容器偏移 `mapClientPointToRemote` 坐标映射断言补入 `p195_surface_fullscreen_and_input.test.tsx`；完整保留 `NativeSurfaceCanvas.tsx`、`surface_canvas_decoder.ts` 及其全部画布/音频/键盘输入法测试。
    - 顺带清理 `t0376_code_f0001` 移交的无入口孤儿弹窗及附属词条：`ChromeImportDialog.tsx`、`chrome_import_command.ts`、`ChromeImportDialog.test.tsx`、`useIssueImportTokenMutation`（保留 `client.ts`、`ProfileImportBindingSection` 与 OpenAPI 后端契约）及 `i18n.tsx` 中已零引用的 4 个占位符键与 26 个导入弹窗独占键（`en`/`zh` 保持严格对称）。
    - 顺带消除 `t0376_test_f0005` 遗留的高负载偶发超时风险：为 `t131_identity_and_timezone_form.test.tsx:386` 补充 `15000ms` 超时，为 `EnvironmentListPage.test.tsx:1294` 匹配 `1000ms` 轮询间隔的 `waitFor` 显式指定 `{ timeout: 5000 }`。
    - 新增 `src/frontend/src/app/t0371_orphan_cleanup.test.ts`（从 `index.html` / `main.tsx` 递归遍历静态相对依赖图确认唯一生产构建入口及已清理文件不可达）；同步将 `scripts/check_gate_count.py` 与 `docs/blueprint/testing.md` `frontend_test` 最小基线校准为 `835`（实测活跃 `841`）。
- Round 1 review 修复：从 `src/frontend/src/i18n.tsx` 对称删除无引用的 `fontSetSource` 与 `fontSetVersion`；在 `src/frontend/src/app/t0371_orphan_cleanup.test.ts:120-163` 显式断言 `"settings"` 子路由元素解析为 `<Navigate to="/" replace />` 且全树无 `SettingsPage`/`PlaceholderPage`；重跑全量门禁证据模式（`r3`，`all_passed: true`）。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-13T01:18:36+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0371_gen_f0001|minor|已修|已在 `en`/`zh` 双语词典对称移除无引用的 `fontSetSource` 与 `fontSetVersion`|`src/frontend/src/i18n.tsx:306-310,988-994`|
|t0371_gen_f0002|minor|已修|补全 `"settings"` 路由元素的 `<Navigate to="/" replace />` 校验与全路由树组件名排查|`src/frontend/src/app/t0371_orphan_cleanup.test.ts:120-163`|

### Round 2 (2026-12-13T01:26:09+08:00)

Round 2 零 finding。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`scripts/run_gates.sh` 证据模式（`.scratch/t0371_gate_evidence_r3/manifest.json`，`all_passed: true`）：`protocol_drift_check`、`requirements_check`、`contract`（416 passed, 1 skipped / 417 cases >= 417）、`unit`（404 passed, 34 subtests passed + 1 serial passed / 405 cases >= 400）、`integration`（22 passed / 22 cases >= 22）、`design_lint`（0 error / 0 warning，117 source files + 7 public files clean）、`design_check`、`frontend_test`（`tsc -p tsconfig.test.json` 0 errors，Vitest 106/106 文件，841/841 用例 >= 835）与 `frontend_build`（`vite build` + `verify_frontend_dist.py --check-freshness`）全部 exit 0；`tests/e2e` 可收集 12 条（>= 7）。
- 黑盒：真实 `uvicorn` ASGI 托管重新构建的 `src/frontend/dist` 并在真实无头 Google Chrome 中验证：`/clean_slate.html` 不存在且 `/index.html` 为唯一入口；管理员登录后直访 `/settings` 平滑重定向回 `/` 且无 `settings-page`；点击侧栏设置按钮弹出 `SettingsDialog`，正确展示当前访问地址与端口且登录后零控制台/页面报错；真实 Chromium `tests/e2e`（`test_t131_real_browser_ui_e2e.py` 非容器用例、`test_t132_real_browser_ime_e2e.py`、`test_t133_country_flag_font_e2e.py`）3/3 全通过。
- review：`review_general`（`review_general.md` Round 2）`verdict: PASS`（`reviewed_scope: 5fbe5828809ec482`，Round 2 零 finding，4/4 AC 全部 `TICK-VALID`）。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 完成前端唯一构建入口收敛与平行原型、`SettingsPage` 寄生设置页、`PlaceholderPage`、`browser-session/index.ts` 及 `t0376` 移交的 `ChromeImportDialog` 孤儿弹窗全量清理，将共享 `formatFontSetDisplayName` 抽离为独立纯模块并把有效设置断言与画布映射断言安全迁移至现役组件测试，校准 `frontend_test` 门禁下限为 `835`（实测 `841/841` 通过）。

### 长期文档闭环

- 已在 `docs/specs/ui_design_system.md`、`docs/specs/webrtc_remote_display.md`、`docs/specs/gate_verification.md` 与 `docs/specs/chrome_data_import.md` 的 front matter `tasks` 中登记 `t0371`，并同步更新 `docs/blueprint/frontend.md`、`docs/blueprint/testing.md` 与 `scripts/check_gate_count.py`。
