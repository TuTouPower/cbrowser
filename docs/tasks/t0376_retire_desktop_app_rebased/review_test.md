# Task review t0376（reviewer_focus: 测试）

- task：`t0376_retire_desktop_app_rebased`
- spec：`docs/tasks/t0376_retire_desktop_app_rebased/task.md`
- diff_anchor：`7ca6e2df59d6eb67e9dce8db581ea664b3367f12`
- target：`git diff 7ca6e2df59d6eb67e9dce8db581ea664b3367f12`
- round：1
- reviewed_at：2026-12-12T22:55:31+08:00

reviewed_scope: 2f6f20d7cb5c8253

## Findings

### t0376_test_f0001 - 整文件删除桌面测试时遗漏现行非桌面安全脱敏回归用例，无等价替代

- **severity**：important
- **category**：危险模式扫描（删测试）/ 覆盖
- **locations**：
    - `tests/unit/test_t0349_desktop_redaction.py`（已整文件删除）
    - `src/frontend/src/features/desktop/t0349_desktop_ui.test.tsx`（已整文件删除，含 `describe("t0349 frontend log redaction")`）
    - `tests/unit/test_next_core.py:167,362-365`
    - `src/frontend/src/shared/logging.test.ts:60-64`
    - `src/frontend/src/shared/logging.ts:28-43`
- **problem**：
    本轮将纯桌面测试文件整批移除时，虽正确将 `tests/unit/test_t0357_desktop_preview_engine.py` 中的共享预览采集用例迁移保留为 `tests/unit/test_preview_capture.py`，却未同步迁移上述两个被删文件中仍在服役的非桌面安全脱敏断言，且仓库其余测试无等价覆盖：
    1. `test_t0349_desktop_redaction.py::test_login_error_does_not_echo_the_submitted_password` 验证 `create_asgi_app(...).hub.login(wrong_password)` 返回 `401` 时错误消息不回显口令明文；`tests/unit/test_next_core.py:362-365` 仅校验 `bad["error"] == "invalid_credentials"`，未断言 `message` 不包含提交口令。
    2. `test_t0349_desktop_redaction.py::test_clipboard_text_is_never_logged` 验证容器远程表面流控制器 `SurfaceSessionController.explicit_paste_from_host` 在 `DEBUG` 级别下绝不记录剪贴板原文；`tests/unit/test_next_core.py:167` 未检查 `caplog`。
    3. `t0349_desktop_ui.test.tsx` 中 `describe("t0349 frontend log redaction")` 验证 `src/frontend/src/shared/logging.ts` 的 `redactLogText` 对 `cbrowser_session=`、`password=` 与 `Bearer ` 的屏蔽（本轮 `docs/blueprint/frontend.md` §2 仍显式保留该契约）；`src/frontend/src/shared/logging.test.ts:60-64` 仅测 `cimp_`/`cbat_` 前缀，对 `SESSION_COOKIE`、`SENSITIVE_PAIR`、`BEARER` 与 `URL_USERINFO` 均无测试支撑。
- **recommendation**：将登录错误不回显口令与 `SurfaceSessionController.explicit_paste_from_host` 剪贴板零日志断言补入 `tests/unit/test_next_core.py`（或 `tests/unit/test_t051_shared_redaction.py`），并将 `redactLogText` 的 Cookie/`password=`/`Bearer`/URL userinfo 用例补入 `src/frontend/src/shared/logging.test.ts`。

### t0376_test_f0002 - `test_asgi_app_does_not_expose_desktop_mode_and_allows_surface_stream` 仅断言内部属性，未验证健康检查与多平台表面流接口（AC-0001）

- **severity**：important
- **category**：测试可信（断言内部实现而非可观察接口）/ AC-0001 覆盖
- **locations**：
    - `tests/unit/test_t0376_desktop_retirement.py:242-254`
    - `src/backend/cbrowser/next_core/control_server.py:1331-1337`
    - `src/backend/cbrowser/next_core/asgi_app.py:694-728`
- **problem**：
    1. `test_asgi_app_does_not_expose_desktop_mode_and_allows_surface_stream` 名称宣称验证 `allows_surface_stream`，但函数体内只对 `app.hub.coordinator` 与 `app.hub` 执行了 4 条 `assert not hasattr(...)` 内部属性检查，未创建任何环境、未调用 `GET /api/v1/health`，也未发起任何 `/stream/{profile_id}/surface` WebSocket 握手。
    2. 核对 `tests/unit/` 与 `tests/integration/` 全量用例：除 E2E 外没有单元或集成用例针对 `create_asgi_app` 调用 `GET /api/v1/health`；现有测试中连接 `/stream/{profile_id}/surface` 的用例（`test_next_core_asgi_lifecycle.py`、`test_t120_asgi_persistent_sessions.py`、`test_p193_remote_audio_stream.py`、`test_p195_surface_fullscreen_and_input.py`）也全部只创建默认的 `windows` 环境，缺少退役桌面后 `macos` 与 `windows` 双平台均可通过 `/stream/{profile_id}/surface` 的可观察契约回归。
- **recommendation**：在 `test_asgi_app_does_not_expose_desktop_mode_and_allows_surface_stream` 中保留边界断言的同时，对 ASGI `app` 实测 `GET /api/v1/health`（含口令文件启动与允许源契约），并分别创建 `windows` 与 `macos` 环境验证 `/stream/{profile_id}/surface` WebSocket 返回 `websocket.accept` 与 `surface_info`。

### t0376_test_f0003 - `t0376_desktop_retirement.test.tsx` 新建环境平台解锁用例命中「存在即通过」且缺少真实交互断言

- **severity**：important
- **category**：危险模式扫描（存在即通过）/ 测试可信
- **locations**：
    - `src/frontend/src/features/profiles/t0376_desktop_retirement.test.tsx:205-210`
    - `src/frontend/src/features/profiles/t0376_desktop_retirement.test.tsx:164-175`
- **problem**：
    1. `does not lock fingerprint platform on ProfileCreateDialog`（第 205-210 行）仅断言 `env-new-dialog` 在文档中且 `profile-form-platform-locked` 为 `null`，既未检查平台选择器（`combobox`，`en.formPlatform`）未禁用，也未交互选择 `macos` 并提交验证请求载荷中 `fingerprint_platform: "macos"`（全仓 `ProfileCreateDialog.test.tsx` 与 `ProfileForm.test.tsx` 均只使用默认 `windows`）。即便 `ProfileForm.tsx` 删除提示 `<p>` 后仍误留 `disabled`，该用例仍会假绿通过，属于「存在即通过」。
    2. 同文件 `always renders remote sessions nav link in AppLayout without querying capabilities`（第 164-175 行）定义了 `requestSpy` 却从未断言 `expect(requestSpy).not.toHaveBeenCalled()`，也未校验渲染出的导航链接指向 `/session`。
- **recommendation**：在 `t0376_desktop_retirement.test.tsx` 中补齐对平台选择 `combobox` 非禁用及切换选择 `macos` 提交的真实交互断言，并补全 `requestSpy` 未调用及 `/session` 链接 `href` 断言（同时可在 `EnvironmentListPage.test.tsx` 显式验证列表与卡片视图下 `macos` 行/卡片无 `env-platform-unrunnable-*` 且 `open`/`start` 可用）。

### t0376_test_f0004 - 全量门禁证据 `manifest.json` 记录 `frontend_test` 失败（`all_passed: false`），且全量 Vitest 在默认 5000ms 超时下未全绿（AC-0005）

- **severity**：important
- **category**：AC-0005 打勾测试复核 / 门禁稳定性
- **locations**：
    - `.scratch/t0376_gate_evidence/manifest.json`
    - `src/frontend/src/features/profiles/t130_scroll_pagination_and_filters.test.tsx:172`
    - `src/frontend/src/features/profiles/t131_identity_and_timezone_form.test.tsx:160`
- **problem**：
    `AC-0005` 声明已勾完成「仓库全量质量门禁（含按真实活跃用例校准后的门禁计数基线）全部通过」，但：
    1. 留存门禁证据 `.scratch/t0376_gate_evidence/manifest.json` 中 `"frontend_test"` 实际为 `"exit_code": 1, "status": "failed"`（`"all_passed": false`），因 `t130_scroll_pagination_and_filters.test.tsx:172` 在门禁并发下运行 5827ms 触发 Vitest 默认 5000ms 超时；实施侧仅在事后单独挑选 `t130` 与 `t0376_desktop_retirement.test.tsx` 2 个文件复测，未重新产出全绿的全量门禁 `manifest.json`。
    2. 独立全量复跑 `npm test -- --maxWorkers=2`（`src/frontend`）同样以失败退出（`Test Files 4 failed | 105 passed (109)`，`Tests 4 failed | 848 passed (852)`：`ConfigTab.test.tsx` 5181ms、`t130` 5386ms、`t131` 5393ms 均超时于默认 5000ms，另 `EnvironmentListPage.test.tsx:1488` 在高负载下因删除完成自动收起发生 `waitFor` 竞态）；缩减为 `--maxWorkers=1` 复跑这 8 个文件时，`EnvironmentListPage.test.tsx`（44/44）、`ConfigTab.test.tsx`（5/5）等 6 个文件恢复通过，但 `t130`（5577ms）与 `t131`（5619ms）仍超出 5000ms 默认阈值。
    3. 仅当追加 `--testTimeout=15000` 以 `--maxWorkers=1` 单独运行 `t130` 与 `t131` 时，12/12 用例全部通过（证明非产品功能逻辑回归，而是多步骤组件渲染在多任务负载下耗时超过 5000ms 默认阈值）。在获得 `all_passed: true` 的全量门禁与稳定的 `npm test` 通过结果前，`AC-0005` 的打勾声明尚不成立。
- **recommendation**：为已知重交互长耗时组件用例（`t130` 第 172 行、`t131` 第 160 行及 `ConfigTab` 等）比照同仓 `router.test.tsx:220` / `EnvironmentListPage.test.tsx:1447` 显式配置合理用例超时或优化冗余重渲染，并在干净门禁条件下重跑完整 `scripts/run_gates.sh` 取得 `all_passed: true` 证据。

## 结论

- 改测方向复核：
    - `tests/unit/test_t0357_desktop_preview_engine.py` 重命名为 `tests/unit/test_preview_capture.py`：合法移除 3 个已退役桌面首启引擎缓存用例，将 6 个预览采集/持久化/重置/删除/并发竞态用例由 `desktop_mode=True` 重构为容器模式（`container_mode=True` 并在 vault 密封字体资产），断言与行为语义完整保留，未迁就错误实现。
    - `tests/unit/test_t0365_sandbox_compose_grouping.py` 与 `tests/unit/test_t028_run_gates_evidence.py`：仅随 `_build_serve_backend` 签名移除 `macos_backend`/`engine_cache_dir` 参数及随 `check_gate_count.py` 校准存根用例数（`contract: 389 -> 417`、`frontend_test: 814 -> 852`），改测方向合理。
    - `src/frontend/src/features/profiles/ChromeImportDialog.test.tsx`、`ProfileImportBindingSection.test.tsx` 与 `EnvironmentListPage.test.tsx`：移除已废弃 `system.capabilities` stub 与桌面端打开导入弹窗用例，改为验证容器工具栏不渲染 `env-import-chrome`，方向符合 spec，无「就地改预期迁就 bug」。
    - 11 个纯桌面端测试文件与 `src/frontend/src/features/desktop/`、`LanAccessSettingsSection.test.tsx` 删除基本符合桌面退役范围，但整文件删除 `test_t0349_desktop_redaction.py` 与 `t0349_desktop_ui.test.tsx` 时误删了仍在服役的非桌面安全脱敏断言（见 `t0376_test_f0001`）。
- 本轮新发现：4 条（`important` 4 条：f0001–f0004；`critical` 0 条；`minor` 0 条）
- 未进表的提示：
    - 全部后端自动化门禁与构建校验均独立实测通过：`protocol_drift_check`（`export_state_protocol.py --check` + `npm run check:api`）、`requirements_check`、`contract`（416 passed, 1 skipped / 417 cases >= 417）、`unit`（705 parallel + 1 serial = 706 cases >= 700）、`integration`（22 passed / 22 cases >= 22）、`design:lint`（0 error / 0 warning）、`design:check` 与 `frontend_build`（含 `verify_frontend_dist.py --check-freshness`）均 exit 0；`tests/e2e` 可正常收集 12 条（>= 7）。
    - 独立 Python 子进程与 ASGI 探针亦确认 `python -m cbrowser.next_core.cli serve --desktop` / `--macos-backend` 均以退出码 2 拒绝、`GET /api/v1/health` 返回 200、`windows` 与 `macos` 环境均可经 WebSocket `/stream/{id}/surface` 正常建连。
    - 工作区存在 `t0377_fix_rolling_number_shadow_dom_inner_text` 旁支草稿单（`task.md` / `progress.md`），未影响 `contract` 与 `test_repo_hygiene.py` 通过。
- 总体判断：主体退役改动与状态存储 `allow_lan_access` 兼容用例、`t0352`/`t0354`/`t0177` Chrome 导入及 `t0348` 局域网配置回归扎实，但存在共享安全脱敏回归用例随桌面文件误删（`f0001`）、`test_asgi_app_does_not_expose_desktop_mode_and_allows_surface_stream` 仅测内部属性（`f0002`）、`ProfileCreateDialog` 解锁用例存在即通过（`f0003`）以及全量门禁 `manifest.json` 因 `frontend_test` 超时仍为 `all_passed: false`（`f0004`）四项 `important` 阻塞问题，故本轮判 FAIL。
- 系统性 follow-up：
    - 为重交互多步骤 Vitest 用例（`t130`、`t131` 等）补充显式超时或拆分过重单测，防止并发跑 `scripts/run_gates.sh` 时反复因 5000ms 默认阈值误红。
    - 后续清理/退役类任务在整文件删除测试前，需先核对文件内是否混有非退役共享模块的回归断言并迁移至共享测试文件。

### AC 复验方式

- AC-0001：TICK-VOID，re_verified。`tests/unit/test_t0376_desktop_retirement.py` 已覆盖 CLI 拒绝 `--desktop`/`--macos-backend`、`/api/v1/system/capabilities` 与 `/api/v1/profiles/{id}/activate` 返回 404 及 `windows`/`macos` 双平台启动，`test_t126_http_deploy_and_cookie_security.py` 覆盖口令文件与允许源启动，且评审探针实测子进程 CLI 退码 2、`GET /api/v1/health` 返回 200 与双平台 `/stream/{id}/surface` 握手；但新建 `test_asgi_app_does_not_expose_desktop_mode_and_allows_surface_stream` 仅断言内部 `hasattr` 属性，且单元/集成套件未对 `create_asgi_app` 调用 `/api/v1/health` 或验证 `macos` 表面流（见 `t0376_test_f0002`）。
- AC-0002：TICK-VALID，re_verified。`tests/unit/test_t0376_desktop_retirement.py::test_state_store_ignores_and_strips_legacy_allow_lan_access_in_checkpoint_and_wal` 验证在检查点与 CRC32 WAL 均含 `allow_lan_access: False` 时无报错恢复全部环境、分组、代理与设置，并在 `write_checkpoint()` 及 `export_checkpoint_bytes()` 中彻底剥离该字段；已在独立 `tests/unit` 706 用例全绿运行中复验通过。
- AC-0003：TICK-VALID，re_verified。`t0376_desktop_retirement.test.tsx` 与 `EnvironmentListPage.test.tsx`、`ProxyListPage.test.tsx`、`router.test.tsx` 验证了 `ApiClient` 移除 `system`/`profiles.activate`、`AppLayout` 始终渲染会话导航、`SettingsDialog` 仅展示容器部署说明并移除桌面局域网/IP 防护区块、`ProfileDetailPage` 对 `windows` 与 `macos` 均启用启动并直达 `/session/:id`；其中新建弹窗平台解锁用例存在即通过问题另见阻塞项 `t0376_test_f0003`。
- AC-0004：TICK-VALID，re_verified。独立复跑全量 `unit`（含 `test_t0177_*`、`test_t0352_chrome_host_exporter.py`、`test_t0354_chrome_import_failure_injection.py`）与 `integration`（含 `test_t0352_chrome_exporter_e2e.py`）全通过，独立复跑 `ProfileImportBindingSection.test.tsx`（4/4）、`ChromeImportDialog.test.tsx`（9/9）与 `EnvironmentListPage.test.tsx`（44/44）均通过，确认导入监听端口、令牌/作业/绑定与宿主导出 CLI、绑定展示解绑及隐藏工具栏桌面导入按钮完整有效。
- AC-0005：TICK-VOID，re_verified。`test_t0348_lan_bind.py`（通过）、`protocol_drift_check`（`export_state_protocol.py --check` + `npm run check:api` 逐字节一致，exit 0）、`requirements_check`、`contract`（417>=417）、`unit`（706>=700）、`integration`（22>=22）、`design:lint`、`design:check`、`frontend_build` 均已独立复验通过；但 `.scratch/t0376_gate_evidence/manifest.json` 仍为 `all_passed: false`（`frontend_test` exit 1），且全量 Vitest（`--maxWorkers=2`）及默认 5000ms 超时单工位复跑均未通过，需补足通过的门禁实证（见 `t0376_test_f0004`）。

coverage = 3 / 5

verdict: FAIL

## Round 2 (2026-12-13T00:04:09+08:00)

- round：2
- diff_anchor：`7ca6e2df59d6eb67e9dce8db581ea664b3367f12`
- target：`git diff 7ca6e2df59d6eb67e9dce8db581ea664b3367f12`
- reviewed_at：2026-12-13T00:04:09+08:00

reviewed_scope: b53f81450f1dcec5

## Findings

### t0376_test_f0005 - 既有 `t131_identity_and_timezone_form.test.tsx:386` 漏补 `15000ms` 超时且 `EnvironmentListPage.test.tsx:1294` 默认 `waitFor` 与 1000ms 轮询间隔存在高负载偶发竞态

- **severity**：minor
- **anchor**：行为缺陷（并发宿主机负载下多步骤既有 Vitest 用例偶发超时/轮询竞态，但不影响洁净条件及完整门禁全绿）
- **locations**：
    - `src/frontend/src/features/profiles/t131_identity_and_timezone_form.test.tsx:386-450`
    - `src/frontend/src/features/profiles/EnvironmentListPage.test.tsx:1281-1296`
    - `src/frontend/src/features/profiles/useDeletionSessions.ts:179`
- **problem**：
    本轮针对 `t0376_test_f0004` 为 `t130:172`、`t131:160`、`ConfigTab`、`EnvironmentListPage:1018,1449` 与 `workbench_unified_ux:337` 补加了显式 `15000ms` 超时，但同文件 `t131_identity_and_timezone_form.test.tsx:386`（同样在单用例内渲染 create/edit 两次 `ProfileForm` 并执行下拉交互）未同步加注超时；同时 `EnvironmentListPage.test.tsx:1294` 使用 `@testing-library/dom` 默认 `1000ms` `waitFor` 等待 `useDeletionSessions.ts:179` 的 `1000ms` `refetchInterval`。在宿主机外部高并发负载下首次以 `--maxWorkers=2` 复跑 11 个前端单测文件时（总耗时 `107.90s`，worker 启动约 `3.20s`），这两处各发生 1 次失败（`5944ms` 触及 `5000ms` 阈值 / `2064ms` `waitFor` 未等及下一轮轮询）；随后串行重跑该 2 文件（`53/53 passed in 29.07s`）及复跑全部 11 个文件（`--maxWorkers=2`，`100/100 passed in 32.39s`）均全部通过，且主仓门禁证据 `.scratch/t0376_gate_evidence_r5/manifest.json` 全量 109 文件 854 用例也稳定通过（上述两处各自耗时 `2234ms` 与 `636ms`）。
- **recommendation**：后续顺手为 `t131_identity_and_timezone_form.test.tsx:386` 补充 `15000` 超时并为 `EnvironmentListPage.test.tsx:1294` 显式指定大于 `1000ms` 轮询间隔的 `waitFor({ timeout: 5000 })`，进一步消除宿主机并发构建负载下的偶发波动。

## 结论

- 前轮 finding 复核：
    - `t0376_test_f0001`：**已消除**。`tests/unit/test_t051_shared_redaction.py:190-212` 已完整恢复 `test_login_error_does_not_echo_submitted_password`（调真实 `create_asgi_app(...).hub.login("wrong-password-456")`，断言 `401`、`invalid_credentials` 且 `message` 不回显口令原文）与 `test_clipboard_text_is_never_logged`（在 `DEBUG` 日志级别下调真实 `SurfaceSessionController.explicit_paste_from_host`，断言 `caplog.text` 零记录剪贴板原文）；`src/frontend/src/shared/logging.test.ts:66-79` 已补全 `redactLogText` 对 `cbrowser_session=`、`cbrowser_csrf=`、`password=`、`Authorization=`、`Bearer` 与 URL userinfo 的断言，完整覆盖 `src/frontend/src/shared/logging.ts:28-43`。两处均已在独立实跑中通过。
    - `t0376_test_f0002`：**已消除**。`tests/unit/test_t0376_desktop_retirement.py:242-346` 在保留 4 条边界 `hasattr` 断言的同时，使用口令文件与 `allowed_origin` 构造真实 ASGI `app` 实测 `GET /api/v1/health` 返回 `200 {"status": "ok"}`，随后经 `POST /api/v1/auth/login` 鉴权并分别创建 `windows` 与 `macos` 环境，真实连接 WebSocket `/stream/{pid}/surface` 验证返回 `websocket.accept` 与尺寸匹配的 `surface_info`（触达 `src/backend/cbrowser/next_core/asgi_app.py:693-728` 与 `control_server.py:1331-1337`）。已在独立 pytest 实跑中通过。
    - `t0376_test_f0003`：**已消除**。`src/frontend/src/features/profiles/t0376_desktop_retirement.test.tsx:168-182` 已补齐 `href="/session"` 与 `expect(requestSpy).not.toHaveBeenCalled()` 断言；第 212-236 行已补齐 `profile-form-platform` `combobox` 非禁用（`not.toBeDisabled()`）、选择 `en.formPlatformMacos` 并提交校验 `stub.profiles.create` 载荷携带 `fingerprint_platform: "macos"`；`src/frontend/src/features/profiles/EnvironmentListPage.test.tsx:1792-1823` 已新增 `keeps both windows and macos profiles runnable across list and card views`，验证列表与卡片双视图下 `windows`/`macos` 均无 `env-platform-unrunnable-*` 且 `env-action-start-*` 可用。已在独立 Vitest 实跑中通过。
    - `t0376_test_f0004`：**已消除**。`t130_scroll_pagination_and_filters.test.tsx:283`、`t131_identity_and_timezone_form.test.tsx:245`、`ConfigTab.test.tsx:271,290,343,382`、`EnvironmentListPage.test.tsx:1061,1508` 与 `workbench_unified_ux.test.tsx:337` 均仅在既有重交互长耗时 `it` 块末尾补充显式 `15000` 超时，未删减或弱化任何断言；于最终测试改动（`23:46:05`）之后产出的主仓门禁证据 `.scratch/t0376_gate_evidence_r5/manifest.json`（完成于 `23:52:23`）全部 9 个 suite 均为 `exit_code: 0`、`all_passed: true`（`frontend_test` 109 文件 854/854 通过 >= 850）；独立复跑全部目标后端套件（113 passed）、`protocol_drift_check`、`design:lint`、`design:check`、`test:types`、`check_gate_count.py` 与 11 个目标前端单测文件（100/100 passed）均通过。
- 改测方向复核：本轮新增与补强测试均面向可观察接口、用户交互、安全脱敏及既有长耗时用例超时标注，无「迁就实现」改测，危险模式扫描未发现 `.skip`/`.only`/`eslint-disable`/`@ts-ignore` 或新增弱化断言（仅 `test_preview_capture.py` 与 `test_t0365_sandbox_compose_grouping.py` 沿用既有 `# type: ignore[arg-type]` 桩类型标注）。
- 本轮新发现：1 条（`minor` 1 条：`t0376_test_f0005`；`critical` 0 条；`important` 0 条）
- 未进表的提示：
    - `git status --short` 显示工作区仅含 `t0376` 范围改动、评审报告及旁支草稿单 `docs/tasks/t0377_fix_rolling_number_shadow_dom_inner_text/{task,progress}.md`，无未跟踪交付源码/测试漏网。
    - 独立验证实测明细：`pytest` 目标集 113 passed（含 `test_t051_shared_redaction.py` 23、`test_t0376_desktop_retirement.py` 6、`test_preview_capture.py` 6、`test_t028_run_gates_evidence.py` 11、`test_t0365_sandbox_compose_grouping.py` 5、`test_t0348_lan_bind.py` 2、`test_t126_http_deploy_and_cookie_security.py` 4、`test_t0177_*` 38、`test_t0352_*` 11 + integration 2、`test_t0354_*` 5）；`scripts/export_state_protocol.py --check`、`npm --prefix src/frontend run check:api`、`design:lint`、`design:check`、`test:types` 全部 exit 0；`scripts/check_gate_count.py` 对 `r5` JUnit XML 复核 `contract: 417>=417`、`unit: 708>=700`、`integration: 22>=22`；11 个目标前端测试文件 `--maxWorkers=2` 复跑 100/100 passed。
- 总体判断：Round 1 的 4 项 blocking finding（`f0001`–`f0004`）均已真实修复并经独立实测与全量门禁证据复核通过，无未解决 critical / important 问题，本轮判 PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`tests/unit/test_t0376_desktop_retirement.py`（`test_cli_rejects_retired_desktop_flags`、`test_hub_drops_desktop_endpoints_and_profile_unrunnable_fields`、`test_asgi_app_does_not_expose_desktop_mode_and_allows_surface_stream`）、`tests/unit/test_t126_http_deploy_and_cookie_security.py` 与 `tests/unit/test_t051_shared_redaction.py`（登录错误口令零回显与剪贴板零日志）经独立 pytest 实测全部通过，覆盖 `--desktop`/`--macos-backend` 拒绝、真实 ASGI `GET /api/v1/health` 200、`windows`/`macos` 双平台 `/stream/{id}/surface` 建连与 `surface_info`，以及退役接口 404。
- AC-0002：TICK-VALID，re_verified。`tests/unit/test_t0376_desktop_retirement.py::test_state_store_ignores_and_strips_legacy_allow_lan_access_in_checkpoint_and_wal` 经独立 pytest 实测通过，验证包含历史 `allow_lan_access` 的检查点与 CRC32 WAL 可完整恢复环境、分组、代理与设置并在下次 `write_checkpoint()` / `export_checkpoint_bytes()` 中彻底剥离。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/features/profiles/t0376_desktop_retirement.test.tsx`（5/5）、`EnvironmentListPage.test.tsx`（45/45）与 `src/frontend/src/shared/logging.test.ts`（7/7）经独立 Vitest 实测通过，验证移除 `ApiClient.system` 与 `profiles.activate`、`AppLayout` 始终渲染 `/session` 导航且 `requestSpy` 未调用、`SettingsDialog` 仅保留容器说明、`ProfileCreateDialog` 平台 `combobox` 可选 `macos` 并正确提交、`ProfileDetailPage` 与列表/卡片双视图对 `windows`/`macos` 均支持启动，以及 `redactLogText` 全模式脱敏。
- AC-0004：TICK-VALID，re_verified。独立 pytest 实测 `test_t0177_*`（38 passed）、`test_t0352_chrome_host_exporter.py`（11 passed）、`test_t0354_chrome_import_failure_injection.py`（5 passed）与 `integration/test_t0352_chrome_exporter_e2e.py`（2 passed）全部通过，独立 Vitest 实测 `ChromeImportDialog.test.tsx`（9/9）、`ProfileImportBindingSection.test.tsx`（4/4）与 `EnvironmentListPage.test.tsx` 容器工具栏隐藏 `env-import-chrome` 用例全部通过。
- AC-0005：TICK-VALID，re_verified。独立复跑 `test_t0348_lan_bind.py`、`test_t028_run_gates_evidence.py`、`test_t0365_sandbox_compose_grouping.py`、`scripts/export_state_protocol.py --check`、`npm --prefix src/frontend run check:api`、`design:lint`、`design:check`、`test:types` 与 `scripts/check_gate_count.py` 均全绿通过，主仓最新门禁证据 `.scratch/t0376_gate_evidence_r5/manifest.json` 全量 9 个 suite `all_passed: true`（`frontend_test` 854/854 >= 850），独立重跑 11 个目标前端测试文件 100/100 通过。

coverage = 5 / 5

verdict: PASS
