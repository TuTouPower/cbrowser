# Task review t0371（reviewer_focus: 通用）

- task：`t0371_prune_frontend_dead_workbench_and_settings`
- spec：`docs/tasks/t0371_prune_frontend_dead_workbench_and_settings/task.md`
- diff_anchor：`24006e619a88a0ff69d29462131392f65a921d0e`
- target：`git diff 24006e619a88a0ff69d29462131392f65a921d0e`
- round：1
- reviewed_at：2026-12-13T01:18:36+08:00

reviewed_scope: eaf4f54e3c1ea448

## Findings

### t0371_gen_f0001 - `i18n.tsx` 仍残留仅旧 `SettingsPage` 消费的两条字体元数据词条

- 严重度：minor
- 锚点：结构清理与可维护性（范围内死代码与死词条清理一致性）
- 位置：`src/frontend/src/i18n.tsx:308-309`、`src/frontend/src/i18n.tsx:992-993`
- 问题：`t0371` 删除了 `src/frontend/src/features/settings/SettingsPage.tsx` 并同步清理了 `i18n.tsx` 中已零引用的 `placeholder*` 与 26 个导入弹窗独占词条，但旧 `SettingsPage.tsx` 字体卡片独有的 `fontSetSource`（`"Source"` / `"来源"`）与 `fontSetVersion`（`"Source version"` / `"来源版本"`）在 `en`/`zh` 词典中仍被保留。`SettingsDialog.tsx` 与 `SessionDetailsPanel.tsx` 均不渲染这两个字段，全仓 `src/` 与 `tests/` 检索已无任何引用。
- 建议：从 `src/frontend/src/i18n.tsx` 的 `en` 与 `zh` 词典对称移除 `fontSetSource` 与 `fontSetVersion`，避免残留无人使用的翻译键。

### t0371_gen_f0002 - `t0371_orphan_cleanup.test.ts` 路由守卫用例未校验 `/settings` 路由元素与占位组件排除

- 严重度：minor
- 锚点：测试可信与覆盖（AC-0001 / AC-0002 守卫测试精确性）
- 位置：`src/frontend/src/app/t0371_orphan_cleanup.test.ts:118-125`
- 问题：该测试用例标题声明“excludes /settings standalone page and PlaceholderPage routes while keeping core navigation routes”，但断言体仅检查 `rootChildren` 的路径字符串集合包含 `""`、`"proxies"`、`"session/:profileId?"` 与 `"settings"`，既未校验 `"settings"` 子路由的 `element` 是否为重定向而非独立设置页组件，也未核对 `routes` 全树不存在占位路由。目前真实重定向行为虽已由 `src/frontend/src/app/router.test.tsx:214-219` 覆盖且死文件已由第 83–88、113–115 行静态依赖检查拦截，但该测试自身的断言弱于其标题语义。
- 建议：在 `src/frontend/src/app/t0371_orphan_cleanup.test.ts:118-125` 补充检查 `"settings"` 路由元素的重定向属性（如挂载或断言 `Navigate` 类型与 `to="/"`），使其测试名称与断言契约一致。

## 结论

- 本轮新发现：2 条（0 critical / 0 important / 2 minor）
- 未进表的提示：
    - 承接 `t0376` 移交项复核：`t0376_code_f0001` 移除的 `ChromeImportDialog.tsx`、`chrome_import_command.ts`、`ChromeImportDialog.test.tsx`、`useIssueImportTokenMutation`（`src/frontend/src/features/profiles/useProfilesQuery.ts`）与 26 个弹窗 i18n 键未破坏任何现役路由、`ProfileImportBindingSection`、`client.chromeImport`（`src/frontend/src/shared/api/client.ts:815-844`）、OpenAPI 契约（`npm run check:api` 通过）或后端实现；`t0376_test_f0005` 对 `t131_identity_and_timezone_form.test.tsx:450`（`15000`ms）与 `EnvironmentListPage.test.tsx:1299`（`{ timeout: 5000 }` 匹配 `useDeletionSessions.ts:81,179` 的 `1000`ms 轮询周期）的超时加固合理，且未放宽任何功能断言。
    - `src/frontend/src/features/settings/fontSetDisplayName.ts:27-33` 末尾 `t("fontSetCustomPack", ...)` 中对 `windows` / `macos` 的三元分支因前序 `if` 提前返回而不可达，系按 `AC-0002` 原样抽取 `SettingsPage.tsx` 纯函数所致，行为等价，无缺陷。
    - `vite build` 既有的 `> 500 kB` 单 chunk 体积提示为基线存量现象，非本次删减死代码引入。
- 总体判断：交付完整清理了未挂载平行原型、`SettingsPage` 寄生设置页与 `t0376` 移交孤儿弹窗，原样抽离 `formatFontSetDisplayName` 并在保留 `NativeSurfaceCanvas` 全部能力的前提下校准门禁计数，前端设计令牌、严格类型、841 条单元测试、离线生产构建及门禁脚手架单测全部独立复验通过，无阻断问题。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核对 `git diff 24006e619a88a0ff69d29462131392f65a921d0e` 与 worktree 目录确认 `clean_slate.html`、`vite.clean_slate.config.ts`、`build:clean-slate`、`PlaceholderPage.tsx`、`features/browser-session/index.ts`、`SettingsPage.tsx`、6 个 `next_workbench` 平行原型文件及 `ChromeImportDialog` 孤儿文件已全量移除；独立静态扫描 `src/frontend/src` 非测试 `.ts`/`.tsx` 模块从 `src/main.tsx` 的可达闭包仅排除 `src/test_setup.ts`，且 `src/frontend/src/app/t0371_orphan_cleanup.test.ts` 与 `scripts/verify_frontend_dist.py --check-freshness` 复验通过。
- AC-0002：TICK-VALID，re_verified。核对 `src/frontend/src/features/settings/fontSetDisplayName.ts` 与原 `SettingsPage.tsx:40-61` 完全一致且被 `SettingsDialog.tsx:30,312` 与 `SessionDetailsPanel.tsx:22,257` 共用；复跑 `vitest` 验证 `fontSetDisplayName.test.ts`（4 用例）、迁移后的 `a21_settings_contract.test.tsx`（5 用例）、`IdleSleepSettings.test.tsx`（3 用例）、`SessionDetailsPanel.test.tsx`（14 用例）及 `router.test.tsx:214-219`（`/settings` 重定向 `/` 且无 `settings-page`）全部通过。
- AC-0003：TICK-VALID，re_verified。`NativeSurfaceCanvas.tsx` 与 `surface_canvas_decoder.ts` 完整保留且非零容器偏移 `mapClientPointToRemote` 断言已迁入 `src/frontend/src/next_workbench/p195_surface_fullscreen_and_input.test.tsx:46-54`；复跑 `npx vitest run` 确认 `p193_remote_audio.test.tsx`、`p195_surface_fullscreen_and_input.test.tsx`、`surface_canvas_decoder.test.ts`、`SessionPage.test.tsx`、`workbench_unified_ux.test.tsx`、`t134_audio_toggle_sync.test.tsx`、`session_audio_control.test.tsx`、`FocusModeToolbar.test.tsx` 与 `SessionStagePanel.test.tsx` 全部通过。
- AC-0004：TICK-VALID，re_verified。在 worktree 实跑 `npm --prefix src/frontend run design:lint`（0 error / 0 warning，117 source + 7 public files clean）、`design:check`、`test:types`（0 errors）、`check:api`、`npx vitest run`（106 文件 841/841 用例通过，`scripts/check_gate_count.py --suite frontend_test` 校验 `841 >= 835`）、`npm --prefix src/frontend run build`（含 `tsc -b`、`vite build` 与 `verify_frontend_dist.py --check-freshness`）及 `pytest -q tests/unit/test_frontend_build_wiring.py tests/unit/test_t060_gate_wiring.py tests/unit/test_t028_run_gates_evidence.py`（35 passed）全部通过，并与 `.scratch/t0371_gate_evidence_r2/manifest.json`（`all_passed: true`）一致。

coverage = 4 / 4

verdict: PASS

## Round 2

- round：2
- reviewed_at：2026-12-13T01:26:09+08:00

reviewed_scope: 5fbe5828809ec482

## Findings

本轮零 finding。

## 结论

- 前轮 finding 复核：
    - `t0371_gen_f0001`（minor）：已消除。`src/frontend/src/i18n.tsx:306-310`（`en`）与 `src/frontend/src/i18n.tsx:988-994`（`zh`）已对称删除无引用的 `fontSetSource` 与 `fontSetVersion`；独立检索全仓 `src/frontend` 与 `t0371` 删减集确认 `en`/`zh` 词典严格对称（各 `651` 键），且已无任何因 `t0371` 删除文件而残留的孤儿词条。
    - `t0371_gen_f0002`（minor）：已消除。`src/frontend/src/app/t0371_orphan_cleanup.test.ts:120-161` 新增 `collectElementTypes` 元素树遍历，明确验证 `"settings"` 子路由解析包含 `Navigate` 且 `to === "/"`、`replace === true`，并遍历 `routes` 全树确认不存在 `SettingsPage` 或 `PlaceholderPage` 组件，且实测通过。
- 本轮新发现：0 条（0 critical / 0 important / 0 minor）
- 未进表的提示：
    - 承接 `t0376` 移交项复核：`t0376_code_f0001`（`ChromeImportDialog.tsx`、`chrome_import_command.ts`、`ChromeImportDialog.test.tsx`、`useIssueImportTokenMutation` 及 26 个弹窗独占 i18n 键已清理，`ProfileImportBindingSection`、`src/frontend/src/shared/api/client.ts:815-844` 与 OpenAPI 契约完整保留）与 `t0376_test_f0005`（`t131_identity_and_timezone_form.test.tsx:450` 与 `EnvironmentListPage.test.tsx:1299` 超时加固，未放宽任何功能断言）均与 Round 1 一致保持完好。
    - 已对照 `.scratch/t0371_gate_evidence_r3/manifest.json`（`all_passed: true`，9 个门禁套件全过）及 `docs/tasks/t0376_retire_desktop_app_rebased/progress.md` 完成最终状态核对。
- 总体判断：Round 1 两项 minor 均已在当前交付中彻底修复，7 视角全量 diff 复查无新缺陷且 4 条 AC 全部独立复验成立，准予 PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核对 `git diff 24006e619a88a0ff69d29462131392f65a921d0e` 与 worktree 目录确认 `clean_slate.html`、`vite.clean_slate.config.ts`、`build:clean-slate`、`PlaceholderPage.tsx`、`features/browser-session/index.ts`、`SettingsPage.tsx`、6 个 `next_workbench` 平行原型文件及 `ChromeImportDialog` 孤儿文件已全量移除；独立静态扫描 `src/frontend/src` 非测试 `.ts`/`.tsx` 模块从 `src/main.tsx` 的可达闭包仅排除 `src/test_setup.ts` 与 `src/vite-env.d.ts`，且更新后的 `src/frontend/src/app/t0371_orphan_cleanup.test.ts` 与 `scripts/verify_frontend_dist.py --check-freshness` 实测通过。
- AC-0002：TICK-VALID，re_verified。核对 `src/frontend/src/features/settings/fontSetDisplayName.ts:4-35` 与原 `SettingsPage.tsx:40-61` 完全等价且由 `SettingsDialog.tsx:30,312` 与 `SessionDetailsPanel.tsx:22,257` 共用；复跑 `vitest` 验证 `fontSetDisplayName.test.ts`（4 用例）、`a21_settings_contract.test.tsx`（5 用例）、`IdleSleepSettings.test.tsx`、`SessionDetailsPanel.test.tsx`、`router.test.tsx:214-219` 及 `t0371_orphan_cleanup.test.ts:120-161`（`/settings` 重定向 `<Navigate to="/" replace />` 且全树无 `SettingsPage`/`PlaceholderPage`）全部通过。
- AC-0003：TICK-VALID，re_verified。确认 `NativeSurfaceCanvas.tsx` 与 `surface_canvas_decoder.ts` 完整保留且非零容器偏移 `mapClientPointToRemote` 断言保留于 `src/frontend/src/next_workbench/p195_surface_fullscreen_and_input.test.tsx:46-54`；独立复跑全量 `npx vitest run`（106 文件 841/841 用例）确认原生画布、音频解码、键鼠/IME 输入、全屏专注及统一工作台全部测试通过。
- AC-0004：TICK-VALID，re_verified。在 worktree 独立实跑 `design:lint`（0 error / 0 warning，117 source files + 7 public files clean）、`design:check`、`test:types`（`tsc -p tsconfig.test.json` 0 errors）、`check:api`、`npx vitest run`（106 文件 841/841 用例通过，`scripts/check_gate_count.py --suite frontend_test` 核验 `841 >= 835`）、`npm run build`（含 `tsc -b`、`vite build` 与 `verify_frontend_dist.py --check-freshness`）及 `pytest -q tests/unit/test_frontend_build_wiring.py tests/unit/test_t060_gate_wiring.py tests/unit/test_t028_run_gates_evidence.py`（35 passed）均通过，并与 `.scratch/t0371_gate_evidence_r3/manifest.json`（`all_passed: true`）一致。

coverage = 4 / 4

verdict: PASS
