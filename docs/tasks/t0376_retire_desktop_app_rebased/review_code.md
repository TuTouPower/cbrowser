# Task review t0376（reviewer_focus: 代码）

- task：`t0376_retire_desktop_app_rebased`
- spec：`docs/tasks/t0376_retire_desktop_app_rebased/task.md`
- diff_anchor：`7ca6e2df59d6eb67e9dce8db581ea664b3367f12`
- target：`git diff 7ca6e2df59d6eb67e9dce8db581ea664b3367f12`
- round：1
- reviewed_at：2026-12-12T23:17:48+08:00

reviewed_scope: 2f6f20d7cb5c8253

## Findings

### t0376_code_f0001 - ChromeImportDialog 及其命令构造/令牌 hook 在移除调用入口后成为生产死代码

- 严重度：minor
- 位置：`src/frontend/src/features/profiles/ChromeImportDialog.tsx:1-336`、`src/frontend/src/features/profiles/chrome_import_command.ts:1-66`、`src/frontend/src/features/profiles/useProfilesQuery.ts:1601-1607`、`src/frontend/src/i18n.tsx`（`importDialogTitle` 等 26 个仅该弹窗使用的词条键）
- 问题：`t0376` 按 spec 范围移除了 `src/frontend/src/features/profiles/EnvironmentListPage.tsx` 与 `src/frontend/src/features/profiles/ProfileImportBindingSection.tsx` 中触发 `<ChromeImportDialog />` 的桌面入口后，当前生产路由可达闭包内已没有任何位置引用 `ChromeImportDialog`、`buildChromeImportCommand`、`useIssueImportTokenMutation` 及上述 26 个 i18n 键（仅 `src/frontend/src/features/profiles/ChromeImportDialog.test.tsx` 仍导入它们）。
- 建议：因本 task 范围明确仅移除列表与详情页触发入口并保留相关共享契约，此项不阻断 PASS；建议交由后续前端原型/孤儿清理单（`t0371`）连同 `SettingsPage.tsx` / `CleanSlateApp` 一并裁决删除或收口。

### t0376_code_f0002 - 被触及的既有大文件物理行数仍超过建议拆分上限（本 task 均净缩减未继续堆大）

- 严重度：minor
- 位置：实现源码超过 400 / 800 行但本 diff 行数均净缩减的文件：`src/backend/cbrowser/next_core/control_server.py`（1990 行，-76）、`src/frontend/src/features/profiles/useProfilesQuery.ts`（1626 行，-10）、`src/frontend/src/i18n.tsx`（1528 行，-36）、`src/backend/cbrowser/next_core/asgi_app.py`（1349 行，-7）、`src/backend/cbrowser/next_core/state_store.py`（981 行，-5）、`src/frontend/src/shared/api/client.ts`（847 行，-17）、`src/backend/cbrowser/next_core/chrome_import.py`（781 行，-5）、`src/frontend/src/features/profiles/ProfileForm.tsx`（718 行，-50）、`src/frontend/src/features/profiles/EnvironmentListPage.tsx`（679 行，-28）、`src/backend/cbrowser/next_core/sandbox_zygote.py`（618 行，-66）、`src/frontend/src/features/profiles/EnvironmentTable.tsx`（518 行，-25）、`src/frontend/src/app/AppLayout.tsx`（464 行，-6）；测试源码超过 600 行但净缩减的文件：`src/frontend/src/features/profiles/EnvironmentListPage.test.tsx`（1798 行，-34）。
- 问题：上述被触及文件的当前物理行数高于标准阈值（实现源码 ≥ 400 / 800 行、测试源码 ≥ 600 行）。鉴于本 task 对这些文件全部执行代码删减（`delta < 0`），并未继续堆大，按标准仅作 minor 拆分建议（不判 important）。此外，OpenAPI Schema（`schemas/openapi/cbrowser_v1.json`，12705 行）与自动生成类型文件（`src/frontend/src/shared/api/generated/cbrowser_v1.d.ts`，8414 行）属生成物/大块契约文件，按规则排除统计。
- 建议：在后续架构简化中按职责拆分 `control_server.py`、`asgi_app.py`、`useProfilesQuery.ts` 与 `i18n.tsx`。

### t0376_code_f0003 - 历史 ADR 20261101 仍保留 `HostMacosSandboxBackend` 补充句未同步加注退役

- 严重度：minor
- 位置：`docs/blueprint/decisions/20261101_chrome_no_sandbox.md:9`
- 问题：`t0376` 已将 `docs/blueprint/decisions/20261026_google_chrome.md`、`docs/blueprint/decisions/20261205_single_core_cbsf_http_architecture.md` 与 `docs/blueprint/decisions/20261209_desktop_bundle_naming.md` 同步加注桌面形态已退役，但 `docs/blueprint/decisions/20261101_chrome_no_sandbox.md` 第 9 行仍留有「严禁在 macOS 桌面宿主机（`HostMacosSandboxBackend`）或任何容器外场景注入 `--no-sandbox`」的现时态表述。
- 建议：补充一行括号说明 `HostMacosSandboxBackend` 已于 `t0376` 退役移除，保持长期 ADR 语境完全自洽。

## 结论

- 本轮新发现：3 条（0 critical / 0 important / 3 minor）
- 未进表的提示：
    - 圈复杂度 `CC ≥ 10` 的被触及函数全部为既有代码，且 `t0376` 在这些函数中均仅做条件分支删减、未新增任何分支或嵌套（未触发 `CC ≥ 15` minor）：`src/backend/cbrowser/next_core/control_server.py`（`handle_request` CC=293、`_filter_and_sort_profiles` CC=40、`_filter_serialized_proxies` CC=28、`_import_job_routes` CC=20、`_serialize_proxy` CC=14、`_normalize_profile_patch` CC=13、`__init__` CC=12、`_serialize_profile_runtime` CC=12）、`src/backend/cbrowser/next_core/asgi_app.py`（`create_asgi_app` CC=284、`app` CC=240、`_serialize_extension_v1` CC=15、`_client_to_browser` CC=11、`_serve_static_http` CC=10、`_is_tls_request` CC=10）、`src/backend/cbrowser/next_core/chrome_import.py`（`create_job` CC=31、`_inject` CC=12、`_finalize_overall` CC=10、`_resolve_font_set` CC=10、`_replay_idempotent` CC=10）、`src/backend/cbrowser/next_core/state_store.py`（`query_profiles` CC=22、`upsert_proxy` CC=21、`_apply_mutation_frame` CC=17、`update_profile` CC=15、`create_profile` CC=13、`load_checkpoint_bytes_in_memory` CC=10）、`src/backend/cbrowser/next_core/sandbox_zygote.py`（`_execute` CC=16、`make_intent_executor` CC=16、`evaluate_idle_sleep` CC=13、`_stop_profile_unlocked` CC=13、`publish_audio_frame` CC=10）、`src/backend/cbrowser/next_core/cli.py`（`main` CC=15）。
    - 工作区内的 `docs/tasks/t0377_fix_rolling_number_shadow_dom_inner_text/{task.md,progress.md}` 为实施期定位主干既有 `RollingNumber` Shadow DOM 缺陷后依 `.repo_template/docs/usage.md` 规范新建的纯旁支 `draft`（`git add -N` 未暂存，零生产代码改动），符合模板托管约束，未混入本单交付。
    - 实施侧在 `scripts/run_gates.sh` 证据模式并发执行（`backend_group &` + `frontend_group &`）及审阅侧并行运行 `pytest -n 4` 与 Vitest 期间，既有测试 `src/frontend/src/features/profiles/t130_scroll_pagination_and_filters.test.tsx:172`（未受 `t0376` 修改）在 CPU 争抢下超时（5827ms / 5400ms > 5000ms 默认阈值）；在无后端并行争抢时该用例实测 4158ms 通过。该既有并发敏感超时非 `t0376` 引入，完整前端套件结论以 `review_test.md` 为准。
- 总体判断：代码层面完整、干净地退役了 `src/desktop/`、桌面构建/安装/跨栈迁移脚本、`next_core` 桌面专属后端与接口、以及前端桌面能力适配与禁用分支；`AuthoritativeStateStore` 经 `_pick_fields` 对存量检查点与 WAL 中的历史 `allow_lan_access` 实现前向容错与写入剥离；容器工作台、局域网部署契约、专用 `56662` Chrome 导入后端及 `ProfileImportBindingSection` 来源展示/解绑均保持完整可用；全量 `cbrowser.*` 现役包导入及跨仓残留符号扫描均无断链。不存在阻断级缺陷。
- 系统性 follow-up：
    - `t0371`：清理孤儿页面 `SettingsPage.tsx`、`CleanSlateApp` 时同步评估移除或收口已无生产入口引用的 `ChromeImportDialog.tsx`、`chrome_import_command.ts`、`useIssueImportTokenMutation` 及 26 个独占 i18n 键。
    - 后续门禁稳定性优化：放宽或拆分 `src/frontend/src/features/profiles/t130_scroll_pagination_and_filters.test.tsx:172`（无争抢即耗时 ~4.16s、接近 5s 默认阈值），避免在 `scripts/run_gates.sh` 证据模式并发负载下触发间歇性超时。
    - 后续架构拆分：将 `control_server.py`、`asgi_app.py`、`useProfilesQuery.ts` 与 `i18n.tsx` 等历史超大文件按领域拆分。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。审查 `src/backend/cbrowser/next_core/cli.py`（已移除 `--desktop`/`--macos-backend`/`--engine-cache-dir`/`ensure_desktop_engine_cache` 并保留 `--data-root`/`--admin-password-file`/`--allowed-origin`/`CBROWSER_ALLOWED_ORIGIN`）、`src/backend/cbrowser/next_core/asgi_app.py`（移除 `desktop_mode` 及 `/stream/{profile_id}/surface` 的 `remote_display_supported` 拒绝分支）、`src/backend/cbrowser/next_core/sandbox_zygote.py`（移除 `UnsupportedPlatformError`/`desktop_mode`/`supported_platforms`/`activate_profile_window`/`reconcile_exited_sandboxes`）与 `src/backend/cbrowser/next_core/control_server.py`（移除 `/api/v1/profiles/{profile_id}/activate`、`/api/v1/system/capabilities`、`runtime_capabilities`、`unrunnable_on_host`/`unrunnable_reason`）；实测 `python3 -m cbrowser.next_core.cli serve --data-root /tmp --admin-password-file /tmp/x --desktop` 返回退出码 2（`unrecognized arguments: --desktop`），`tests/unit/test_t0376_desktop_retirement.py`、`tests/unit/test_preview_capture.py` 全部通过。
- AC-0002：TICK-VALID，re_verified。审查 `src/backend/cbrowser/next_core/state_store.py:170-177,225-233,279-330,420-421,890-898`：`UserSettingsRecord` 与 `update_settings` 已移除 `allow_lan_access`，`load_checkpoint_bytes_in_memory` 与 `_apply_mutation_frame` 均经 `_pick_fields(..., _SETTINGS_FIELD_NAMES)` 静默忽略检查点与 WAL 中的历史 `allow_lan_access` 并完整恢复环境/分组/代理/设置，`write_checkpoint()` / `export_checkpoint_bytes()` 不再写出该键；`tests/unit/test_t0376_desktop_retirement.py::test_state_store_ignores_and_strips_legacy_allow_lan_access_in_checkpoint_and_wal` 实测通过。
- AC-0003：TICK-VALID，re_verified。审查确认 `src/frontend/src/features/desktop/`、`src/frontend/src/features/settings/LanAccessSettingsSection.tsx` 已删除；`src/frontend/src/app/AppLayout.tsx:160-179` 与 `router.tsx:41-48` 直接渲染工作台导航与 `<SessionPage />`；`SettingsDialog.tsx` 与 `SettingsPage.tsx` 移除桌面网络/IP 防护说明及局域网开关；`EnvironmentListPage.tsx`、`EnvironmentTable.tsx`、`EnvironmentCardGrid.tsx`、`EnvironmentCard.tsx`、`ProfileDetailPage.tsx`、`ProfileCreateDialog.tsx`、`ProfileForm.tsx`、`client.ts`、`types.ts`、`i18n.tsx` 移除 `system.capabilities`、`profiles.activate`、`unrunnable_on_host` 禁用及单平台锁定分支；`tsc -p tsconfig.test.json`（含 `--noUnusedLocals --noUnusedParameters`）0 报错。
- AC-0004：TICK-VALID，re_verified。审查 `src/backend/cbrowser/next_core/cli.py:236-272`、`asgi_app.py:345-350,1060-1064`、`control_server.py:1062-1071,1259-1287`、`chrome_import.py:410-453` 与 `src/backend/cbrowser/chrome_exporter.py`，确认 `56662` 专用回环监听、单次 `cimp_` 令牌、`/api/v1/import-jobs*`、`/api/v1/import-bindings*`、`/api/v1/profiles/{id}/import-binding` 与 `cbrowser-agent chrome-import export` 完整可用；`ProfileImportBindingSection.tsx` 保留来源绑定展示与解绑，`EnvironmentListToolbar.tsx` 与 `EnvironmentListPage.tsx` 已移除 `env-import-chrome`；实测 `tests/unit/test_t0177_chrome_import.py`、`tests/unit/test_t0352_chrome_host_exporter.py` 与全量 `tests/integration`（22 passed，含 `test_t0177_chrome_import_api.py`、`test_t0352_chrome_exporter_e2e.py`）全通过。
- AC-0005：TICK-VALID，re_verified。审查 `compose.core.yaml:26,47`、`scripts/check_gate_count.py`、`docs/blueprint/testing.md`、`tests/unit/test_t028_run_gates_evidence.py`、`schemas/openapi/cbrowser_v1.json` 与 `src/frontend/src/shared/api/generated/cbrowser_v1.d.ts`；独立实测 `npm run check:api --prefix src/frontend`、`scripts/export_state_protocol.py --check`、`bash scripts/generate_requirements.sh --check`、`npm run test:types --prefix src/frontend`、`npm run design:lint --prefix src/frontend`、`npm run design:check --prefix src/frontend`、`scripts/verify_frontend_dist.py --check-freshness` 均 exit 0；`contract`（416 passed, 1 skipped / 417 cases >= 417）、`unit`（705 passed + 1 serial passed / 706 cases >= 700）、`integration`（22 passed / 22 cases >= 22）及 `tests/unit/test_t0348_lan_bind.py`、`test_repo_hygiene.py`、`test_t051_generation_hygiene.py` 全部通过，`e2e` 可收集 12 用例（>= 7）。另据实记录：`t130_scroll_pagination_and_filters.test.tsx:172`（未由本单改动）在并发负载下偶发超过 5000ms 超时、无争抢下 4158ms 通过，完整前端 Vitest 复核以 `review_test.md` 为准。

coverage = 5 / 5

verdict: PASS

## Round 2 (2026-12-13T00:03:13+08:00)

- round：2
- reviewed_at：2026-12-13T00:03:13+08:00

reviewed_scope: b53f81450f1dcec5

### Findings

本轮无新增 finding（0 critical / 0 important / 0 minor）。

## 结论

- 前轮 finding 复核：
    - `t0376_code_f0001`（minor，遗留不阻断）：经复查 `src/frontend/src/`，`ChromeImportDialog.tsx`、`chrome_import_command.ts`、`useProfilesQuery.ts:1601`（`useIssueImportTokenMutation`）及 `i18n.tsx` 中 `importDialogTitle` 等 26 个弹窗独占键仍仅被 `ChromeImportDialog.test.tsx` 引用，生产路由无调用方；维持原裁决作为 minor 遗留，建议在 `t0371` 清理前端死页面时一并收口。
    - `t0376_code_f0002`（minor，仍存在不阻断）：相对 `7ca6e2df59d6eb67e9dce8db581ea664b3367f12`，被触及大文件物理行数均未净增：`control_server.py`（1990 行，-76）、`useProfilesQuery.ts`（1626 行，-10）、`i18n.tsx`（1528 行，-36）、`asgi_app.py`（1349 行，-7）、`state_store.py`（981 行，-5）、`client.ts`（847 行，-17）、`chrome_import.py`（781 行，-5）、`ProfileForm.tsx`（718 行，-50）、`EnvironmentListPage.tsx`（679 行，-28）、`sandbox_zygote.py`（618 行，-66）、`EnvironmentTable.tsx`（518 行，-25）、`AppLayout.tsx`（464 行，-6）；测试源码中 `EnvironmentListPage.test.tsx` 本轮补回双平台可运行断言后现为 1824 行（相对基准仍 -8），`workbench_unified_ux.test.tsx` 为 604 行（+1/-1，净增 0）；`t130_scroll_pagination_and_filters.test.tsx`（454 行）、`t131_identity_and_timezone_form.test.tsx`（533 行）、`ConfigTab.test.tsx`（398 行）、`test_t0376_desktop_retirement.py`（346 行）与 `t0376_desktop_retirement.test.tsx`（237 行）均低于 600 行阈值。
    - `t0376_code_f0003`（minor，已消除）：`docs/blueprint/decisions/20261101_chrome_no_sandbox.md:9` 已补齐「`HostMacosSandboxBackend`，已于 `t0376` 随独立桌面应用退役移除」及「桌面宿主运行时必须开启 Chromium 原生沙箱（已退役）」说明，长期 ADR 语境已完整自洽。
- 本轮新发现：0 条
- 未进表的提示：
    - Round 2 对既有前端多步交互单测显式追加 15000ms 用例超时（`src/frontend/src/features/profiles/t130_scroll_pagination_and_filters.test.tsx:283`、`t131_identity_and_timezone_form.test.tsx:245`、`ConfigTab.test.tsx:271,290,343,382`、`EnvironmentListPage.test.tsx:1061,1508`、`src/frontend/src/features/browser-session/workbench_unified_ux.test.tsx:337`），未放宽内部 `waitFor` 或 `expect` 断言；测试层结论以 `review_test.md` 为准。
    - `tests/unit/test_t051_shared_redaction.py:190-212`、`tests/unit/test_t0376_desktop_retirement.py:242-346`、`src/frontend/src/shared/logging.test.ts:66-80` 与 `src/frontend/src/features/profiles/t0376_desktop_retirement.test.tsx:168-237` 的 Round 2 增补代码均无资源泄漏（`finally: store.close()`）、无 `any`/类型抑制，且真实触达 `create_asgi_app`、`SurfaceSessionController`、`redactLogText` 与 `ProfileCreateDialog` 交互逻辑。
    - 跨仓符号扫描（`src/`、`scripts/`、`compose.core.yaml`、`config/`）未发现任何 `host_macos_backend`、`desktop_runtime`、`local_proxy_bridge`、`UnsupportedPlatformError`、`allow_lan_access`、`unrunnable_on_host`、`/system/capabilities`、`/activate`、`DesktopSessionGuard`、`useDesktopCapabilities`、`LanAccessSettingsSection`、`--desktop`、`--macos-backend` 等已退役符号残留；`docs/tasks/t0377_fix_rolling_number_shadow_dom_inner_text/{task.md,progress.md}` 仍为干净旁支 `draft`，零生产代码混入。
- 总体判断：Round 2 补齐了 `20261101_chrome_no_sandbox.md` 退役加注（消除 `t0376_code_f0003`）及脱敏/ASGI 探针/前端交互测试增补，未引入任何新的代码质量、契约、安全或并发/资源泄漏问题，原有桌面退役实现与 `AuthoritativeStateStore` 前向兼容逻辑持续稳健，判 PASS。
- 系统性 follow-up：同 Round 1（`t0371` 清理前端孤儿页面时同步评估移除已无生产调用方的 `ChromeImportDialog.tsx`、`chrome_import_command.ts`、`useIssueImportTokenMutation` 及 26 个独占 i18n 键）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。复核 `src/backend/cbrowser/next_core/cli.py:173-193,225-274`、`asgi_app.py:314-358,704-710`、`sandbox_zygote.py:113-135,361-365`、`control_server.py:389-415,1621-1625,1913-1935` 及 `tests/unit/test_t0376_desktop_retirement.py:242-346`；独立实测 `cbrowser.next_core` 全部 21 个模块导入成功，`cli serve --desktop` 与 `--macos-backend` 均返回退出码 2（unrecognized arguments），`test_t0376_desktop_retirement.py` 与 `test_preview_capture.py` 全通过（含 ASGI `GET /api/v1/health` 返回 200 及 `windows`/`macos` 双平台 `/stream/{id}/surface` 握手）。
- AC-0002：TICK-VALID，re_verified。复核 `src/backend/cbrowser/next_core/state_store.py:170-177,225-233,279-330,420-421,890-898` 确认 `UserSettingsRecord` 与 `update_settings` 已移除 `allow_lan_access`，`load_checkpoint_bytes_in_memory` 与 `_apply_mutation_frame` 经 `_pick_fields(..., _SETTINGS_FIELD_NAMES)` 静默忽略检查点及 WAL 历史 `allow_lan_access` 并在写出检查点时剥离；独立复跑 `tests/unit/test_t0376_desktop_retirement.py::test_state_store_ignores_and_strips_legacy_allow_lan_access_in_checkpoint_and_wal` 通过。
- AC-0003：TICK-VALID，re_verified。复核确认 `src/frontend/src/features/desktop/` 与 `LanAccessSettingsSection.tsx` 已删除，`AppLayout.tsx:160-179`、`router.tsx:41-48`、`SettingsDialog.tsx`、`SettingsPage.tsx`、`EnvironmentListPage.tsx`、`EnvironmentTable.tsx`、`EnvironmentCardGrid.tsx`、`EnvironmentCard.tsx`、`ProfileDetailPage.tsx`、`ProfileCreateDialog.tsx`、`ProfileForm.tsx`、`client.ts`、`types.ts`、`i18n.tsx` 均已移除桌面能力查询、LAN 开关与 `unrunnable_on_host`/单平台禁用分支；独立实测 `npm --prefix src/frontend run test:types`（`tsc -p tsconfig.test.json`）0 报错，且定向复跑 `t0376_desktop_retirement.test.tsx`、`EnvironmentListPage.test.tsx`、`ConfigTab.test.tsx`、`t130_scroll_pagination_and_filters.test.tsx`、`t131_identity_and_timezone_form.test.tsx`、`workbench_unified_ux.test.tsx` 与 `logging.test.ts` 等 9 个前端测试文件（92/92 用例）全通过。
- AC-0004：TICK-VALID，re_verified。复核 `src/backend/cbrowser/next_core/cli.py:236-272`、`asgi_app.py:345-350,1060-1064`、`control_server.py:1062-1071,1259-1287`、`chrome_import.py:410-453`、`ProfileImportBindingSection.tsx` 与 `EnvironmentListToolbar.tsx`；独立实测 `python -m cbrowser.chrome_exporter --help` 正常、定向复跑 `test_t0177_chrome_import.py`、`test_t0352_chrome_host_exporter.py`、`test_t0354_chrome_import_failure_injection.py` 与前端 `ProfileImportBindingSection.test.tsx`、`ChromeImportDialog.test.tsx`、`EnvironmentListPage.test.tsx` 全部通过。
- AC-0005：TICK-VALID，re_verified。复核 `compose.core.yaml:26,47`、`scripts/check_gate_count.py:12-18`、`docs/blueprint/testing.md:62-68`、`schemas/openapi/cbrowser_v1.json` 与 `src/frontend/src/shared/api/generated/cbrowser_v1.d.ts`；独立实测 `scripts/export_state_protocol.py --check`、`npm --prefix src/frontend run check:api`（OpenAPI 类型逐字节一致）、`bash scripts/generate_requirements.sh --check`、`npm --prefix src/frontend run test:types`、`npm --prefix src/frontend run design:lint`、`npm --prefix src/frontend run design:check`、`scripts/verify_frontend_dist.py --check-freshness` 均 exit 0，定向 `pytest`（`test_t0348_lan_bind.py`、`test_t028_run_gates_evidence.py`、`test_t0365_sandbox_compose_grouping.py`、`test_repo_hygiene.py`、`test_t051_generation_hygiene.py`、`test_t0376_desktop_retirement.py`、`test_t051_shared_redaction.py`、`test_preview_capture.py` 与导入相关单测共 95 用例）全通过（全量门禁套跑实证交由 `review_test.md` 覆盖）。

coverage = 5 / 5

verdict: PASS
