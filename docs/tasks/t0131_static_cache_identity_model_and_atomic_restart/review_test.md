# Task review t131（reviewer_focus: 测试）

- task：`t131_static_cache_identity_model_and_atomic_restart`
- spec：`docs/tasks/t131_static_cache_identity_model_and_atomic_restart/task.md`
- diff_anchor：`023a836dc457f1d0192e795636c8e80064d51e50`
- target：`git diff 023a836dc457f1d0192e795636c8e80064d51e50`
- round：1
- reviewed_at：2026-12-06T01:48:00+08:00

## Findings

### t0131_test_f0001 - `test_t131_real_browser_ui_e2e.py` 使用裸 `pytest.skip` 与非 `serial` 固定宿主端口映射，导致 `tests/unit` 3 条门禁契约单测红灯且绕过 E2E 必跑预检

- 严重度：critical
- 锚点：违反 `AC-0006`（前后端单元与集成测试全部通过），并命中危险模式 `pytest.skip` 绕过 `CBROWSER_E2E_REQUIRED=1` fail-closed 预检
- 位置：`tests/e2e/test_t131_real_browser_ui_e2e.py:47`、`tests/e2e/test_t131_real_browser_ui_e2e.py:212`、`tests/e2e/test_t131_real_browser_ui_e2e.py:241`
- 问题：
    1. `tests/e2e/test_t131_real_browser_ui_e2e.py:47` 将模块标记写为空参数 `pytestmark = pytest.mark.e2e_images()`，并在 `test_t131_real_core_container_static_cache_and_purified_api_e2e`（第 210-212 行）直接调用裸 `pytest.skip("CBROWSER_CORE_IMAGE not set")`，未走 `tests/fixtures/e2e_env.py` 的 `require_e2e_env("CBROWSER_CORE_IMAGE", docker=True)` fail-closed 门禁辅助函数。这不仅使 `CBROWSER_E2E_REQUIRED=1` 在缺失 `CBROWSER_CORE_IMAGE` 时静默跳过伪绿，且直接触发 `tests/unit/test_t044_gate_contract.py::test_e2e_prerequisites_have_no_bare_skip` 断言失败（`AssertionError: bare pytest.skip bypasses required mode: ['test_t131_real_browser_ui_e2e.py:212']`）。
    2. 同文件第 240-241 行通过 `"-p", f"127.0.0.1:{port}:8080"` 绑定显式宿主端口，但模块未标注 `pytest.mark.serial`（也未改用 Docker 守护进程动态分配的 `127.0.0.1::8080` + `docker port` 读取方式），直接触发 `tests/unit/test_t045_e2e_host_port_allocation.py::test_non_serial_e2e_modules_do_not_pin_host_ports` 与 `test_modules_with_pinned_host_ports_are_serial` 两条单测红灯，违反 `AC-0006`。
- 建议：
    1. 将 `test_t131_real_core_container_static_cache_and_purified_api_e2e` 上的镜像前置声明纳入 `@pytest.mark.e2e_images("CBROWSER_CORE_IMAGE")`，并用 `env = require_e2e_env("CBROWSER_CORE_IMAGE", docker=True)` 替代第 210-212 行的裸 `pytest.skip(...)`。
    2. 将容器端口映射改为守护进程动态分配 `"-p", "127.0.0.1::8080"` 后通过 `docker port` 解析实际宿主端口（或按既有容器 E2E 规范为模块声明 `pytest.mark.serial`），并建议补充 `--label com.cbrowser.gate-run=1` 以对齐门禁异常退出回收契约；修复后重跑全量 `tests/unit` 与 `tests/integration` 确认零失败。

### t0131_test_f0002 - 删除旧测试后丢失「自动时区下切换 `locale` 不篡改 `timezone: null`」覆盖，且缺勾选/取消跟随代理时区保 `locale` 与分页集合 `inferred_timezone` 断言

- 严重度：important
- 锚点：违反 `AC-0003`（代理列表、分页集合与详情响应返回 `inferred_timezone`；新建与编辑表单勾选或取消「跟随代理时区」绝不改变 `locale`，切换语言也绝不改变时区配置），并命中删测试降低存活契约覆盖
- 位置：`src/frontend/src/features/profiles/t129_effective_timezone.test.tsx:56`、`src/frontend/src/features/profiles/ProfileForm.test.tsx:304`、`src/frontend/src/features/profiles/t131_identity_and_timezone_form.test.tsx:203-321`、`tests/integration/test_t131_static_cache_identity_and_restart.py:427-475`
- 问题：
    1. `t129_effective_timezone.test.tsx` 与 `ProfileForm.test.tsx` 删除了原守护「未绑定代理自动时区（`timezone: null`）下切换 `locale` 不会把 `timezone` 覆写为手动字符串且提交仍为 `null`」的两条回归测试（注释声称由不存在的文件 `t131_identity_model_and_atomic_restart.test.tsx` 覆盖），而新建的 `t131_identity_and_timezone_form.test.tsx` 全文没有任何切换 `locale` 的用例，存活的 `ProfileForm.test.tsx:323-377` 也仅断言已选代理回显 `"Asia/Tokyo"` 或手动 `"Europe/Berlin"` 输入框值，未覆盖直连自动时区 `timezone: null` 切换语言后的提交载荷。
    2. `t131_identity_and_timezone_form.test.tsx` 在取消勾选（第 312 行）和重新勾选（第 234 行）「跟随代理时区」复选框后，均未断言 `profile-form-locale` 与提交载荷的 `locale` 值保持不变（且新建模式下未覆盖勾选/取消跟随与手选中文区时区保持 `en-US`）。
    3. 后端 `test_ac003_proxy_responses_expose_authoritative_inferred_timezone`（`tests/integration/test_t131_static_cache_identity_and_restart.py:427-475`）仅校验了 `POST /api/v1/proxies`、`GET /api/v1/proxies/{id}` 与 `GET /api/v1/proxies`，漏测 `AC-0003` 点名要求的分页集合端点 `GET /api/v1/proxies/collection`。
- 建议：
    1. 在 `src/frontend/src/features/profiles/t131_identity_and_timezone_form.test.tsx` 补齐新建与编辑双模式下：① 直连 `timezone: null` 及绑定代理跟随态下切换 `locale`（`en-US <-> zh-CN`）后提交载荷 `timezone` 仍为 `null`（手动时区下仍为原显式时区）；② 取消勾选与重新勾选 `profile-form-timezone-follow-proxy` 前后 `locale` 零变化。
    2. 在 `tests/integration/test_t131_static_cache_identity_and_restart.py::test_ac003_proxy_responses_expose_authoritative_inferred_timezone` 增加 `GET /api/v1/proxies/collection` 响应项 `inferred_timezone` 断言。

### t0131_test_f0003 - 删除 `ProfileEditDialog` 旧套件后未补「初始无改动直接点击主按钮零 `PATCH` 重启/启动」用例，且缺 `/restart` 跨源 `Origin` 拦截与 `sleeping` 态验证

- 严重度：important
- 锚点：违反 `AC-0005`（`POST /api/v1/profiles/{id}/restart` 含会话、CSRF 与 Origin 校验；`stopped / sleeping / error` 常驻展示「保存修改 + 保存并启动」；无改动时直接执行重启/启动），并命中删测试丢失无改动分支覆盖
- 位置：`src/frontend/src/features/profiles/ProfileEditDialog.test.tsx:271`、`src/frontend/src/features/profiles/t131_atomic_restart_dialog.test.tsx:154-370`、`tests/integration/test_t131_static_cache_identity_and_restart.py:477-541`
- 问题：
    1. `ProfileEditDialog.test.tsx` 删除了原验证「打开编辑弹窗未改任何字段直接点击 `Save & Restart` 时不发冗余 `PATCH` 直接重启」的测试块，而在 `t131_atomic_restart_dialog.test.tsx` 中，所有点击 `profile-form-submit-restart` 的用例（第 210 行改 `name`、第 282 行改 `notes`）均先修改了表单字段；若初始打开弹窗时 `toFormValues(initial)` 与 `baselineRef` 存在默认字段差异导致误发 `PATCH`，现有测试无法检出。
    2. `t131_atomic_restart_dialog.test.tsx:303` 用例标题声明 `"renders '保存并重启' when runtime is starting and '保存并启动' when runtime is sleeping or error"`，但测试体仅构造了 `starting` 与 `error`，既未验证 `sleeping` 环境下的按钮展示，后端 `test_ac005_atomic_profile_restart_endpoint_guards_and_transitions` 也未验证 `sleeping`（`stop_profile(..., for_idle_sleep=True)`）环境调用 `/restart` 的拉起与状态归一化链路。
    3. `test_ac005_atomic_profile_restart_endpoint_guards_and_transitions`（第 490-497 行）仅验证了未登录 `401` 与缺 `X-CSRF-Token` `403`，未断言携带合法 Cookie + CSRF 但伪造跨源 `Origin: https://evil.example` 时 `POST /api/v1/profiles/{id}/restart` 返回 `403`。
- 建议：
    1. 在 `t131_atomic_restart_dialog.test.tsx` 新增打开 `ProfileEditDialog`（分别覆盖运行态与停止态）不做任何字段改动直接点击 `profile-form-submit-restart` 的测试，断言 `profiles.update` 调用次数为 `0`、`profiles.restart` 调用次数为 `1` 且弹窗关闭。
    2. 在后端 `test_ac005_atomic_profile_restart_endpoint_guards_and_transitions` 增加跨源 `Origin` 返回 `403` 的断言，以及 `stop_profile(..., for_idle_sleep=True)` 进入 `sleeping` 态后序列化状态（供前端弹窗判定「保存并启动」）与 `POST /api/v1/profiles/{id}/restart` 直接拉起新实例的断言；同时修正或补全 `t131_atomic_restart_dialog.test.tsx:303` 中的 `sleeping` 场景测试使其名实相符。

### t0131_test_f0004 - `AC-0002` 状态存储迁移测试已构造存量分组、代理与自动化令牌夹具，但未断言恢复后的实体内容

- 严重度：minor
- 锚点：`AC-0002`（无损恢复全部环境、代理、分组、扩展绑定与令牌数据）断言完整性加固
- 位置：`tests/integration/test_t131_static_cache_identity_and_restart.py:216-335`
- 问题：`test_ac002_legacy_checkpoint_and_wal_lossless_migration_and_api_purity` 在 `legacy_checkpoint` 中构造了 `grp_1`（分组）、`prx_1`（代理）、`tok_1`（自动化令牌）及 `prf_legacy_1` 上的 `group_id` / `proxy_id` 关联，但第 322-334 行仅断言了 `store.profiles` 键集合、`p1.name`、`p1.locale` 与 `p1.extension_ids`，未对 `store.groups["grp_1"]`、`store.proxies["prx_1"]`、`p1.group_id`、`p1.proxy_id` 与 `store.automation_tokens["tok_1"]`（以及 `write_checkpoint()` 落盘文件）做显式等价断言。
- 建议：在该测试 `AuthoritativeStateStore(state_dir)` 加载后补充对 `store.groups`、`store.proxies`、`store.automation_tokens`、`p1.group_id`、`p1.proxy_id` 及 `store.write_checkpoint()` 落盘 JSON 无退役字段的断言。

### t0131_test_f0005 - 重新勾选「跟随代理时区」后未点击提交校验 `timezone: null` 载荷，且多处退役测试注释引用了不存在的新测试文件名

- 严重度：minor
- 锚点：`AC-0004`（重新勾选后恢复显示代理对应时区并提交 `null`）覆盖加固与测试注释准确性
- 位置：`src/frontend/src/features/profiles/t131_identity_and_timezone_form.test.tsx:234-237`、`src/frontend/src/features/profiles/ProfileEditDialog.test.tsx:274`、`src/frontend/src/features/profiles/ProfileForm.t058.test.tsx:182`、`src/frontend/src/features/profiles/ProfileForm.test.tsx:310`、`src/frontend/src/features/profiles/t129_effective_timezone.test.tsx:59`
- 问题：
    1. `t131_identity_and_timezone_form.test.tsx:234-237` 在重新勾选 `followCheckbox` 后仅断言了复选框状态和 `tzInput.value === "Asia/Tokyo"`，未点击提交验证载荷将 `timezone` 置回 `null`（尤其当编辑态初始环境具有显式手动时区如 `timezone: "Europe/London"` 时，重新勾选并提交增量 `diff` 须显式包含 `{ timezone: null }`）。
    2. 上述 4 处旧测试文件的退役说明注释均写为 `t131_identity_model_and_atomic_restart.test.tsx`，而仓库内实际新增文件名为 `t131_identity_and_timezone_form.test.tsx` 与 `t131_atomic_restart_dialog.test.tsx`。
- 建议：在 `t131_identity_and_timezone_form.test.tsx` 增加从显式时区（新建态手选后与编辑态 `initial.timezone = "Europe/London"`）重新勾选 `followCheckbox` 并提交后断言载荷含 `timezone: null` 的用例，并将 4 处退役注释中的文件名修正为真实测试文件名。

## 结论

- 改测方向复核：无就地篡改旧测试预期以迁就错误实现的行为。`ProfileForm.t124.test.tsx`、`useProfilesQuery.apply.test.tsx`、`useProfilesQuery.applyresume.test.tsx`、`useProfilesQuery.wait.test.ts` 因底层模型纯净化与服务端原子 `restart` 替代客户端串行轮询而整体删除；`SessionPage.test.tsx`、`EnvironmentListPage.test.tsx`、`test_next_core_asgi_lifecycle.py`、`test_t053_profile_locale.py`、`test_next_core.py`、`test_a30_build_wiring_suite.py` 均整段退役失效用例并附归因注释与 `t131` 新用例；`ProfileForm.test.tsx:413-417` 将精确名称改为正则 `/Proxy A/`、`/Zebra Node/` 系适配 `t128` 代理选项测速后缀（且对 `.not.toBeInTheDocument()` 消除了原先因后缀不匹配导致的假绿）。但 `t129_effective_timezone.test.tsx`、`ProfileForm.test.tsx` 与 `ProfileEditDialog.test.tsx` 在删除旧测试块时遗漏了部分仍在 `t131` 契约内的存活分支（已记入 `t0131_test_f0002`、`t0131_test_f0003`）。
- 本轮新发现：5 条（1 critical，2 important，2 minor）
- 未进表的提示：`tests/integration/test_t131_static_cache_identity_and_restart.py:56` 在 `setUp` 中创建了非哈希根静态文件 `theme_boot.js`，可顺带在 `test_ac001` 中补一行 `GET /theme_boot.js`（`no-cache, must-revalidate`）与不匹配 `If-None-Match` 返回 `200` 的断言；此外范围外的内部历史契约文件 `schemas/openapi/cbrowser_internal.json` 仍残留旧 `geoip` / `include_cjk_fonts` 字段定义，后续如清理内部 schema 可一并收敛。
- 总体判断：新增的 `tests/e2e/test_t131_real_browser_ui_e2e.py` 因裸 `pytest.skip` 与非 `serial` 固定宿主端口映射直接导致 `tests/unit` 3 条门禁单测红灯（违反 `AC-0006`），且 `AC-0003`、`AC-0005` 存在删测后未补齐的存活契约断言缺口，本轮判定 FAIL。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。独立运行 pytest 验证 `tests/integration/test_t131_static_cache_identity_and_restart.py::T131StaticCacheIdentityAndRestartTest::test_ac001_static_hosting_cache_control_head_and_etag_304` 通过，覆盖 `GET`/`HEAD` `200`、`/assets/*` `immutable` 缓存头及 `/`、`index.html`、SPA 路由回退 `no-cache, must-revalidate` + `ETag` + `If-None-Match` `304` 空响应体。
- AC-0002：TICK-VALID，re_verified。独立运行 pytest、Vitest 与 `check:api` 验证公开 Profile API、`profile_field_classification.ts` 与新导出检查点彻底不含 `geoip`/`include_cjk_fonts`/`identity_guard` 且 `align-identity` 返回 `404`，历史检查点与 WAL 帧零报错加载，且 `DockerSandboxBackend` 严格按 `locale == "zh-CN"` / `"en-US"` 生成 `fonts.conf` 中文字体规则。
- AC-0003：TICK-VOID，re_verified。独立核查发现删除 `t129_effective_timezone.test.tsx` 与 `ProfileForm.test.tsx` 旧测试后丢失「未绑定代理自动时区下切换 `locale` 不篡改 `timezone: null`」覆盖，且缺少勾选/取消跟随代理时区保持 `locale` 不变及 `GET /api/v1/proxies/collection` 返回 `inferred_timezone` 的断言（见 `t0131_test_f0002`）。
- AC-0004：TICK-VALID，re_verified。独立运行 Vitest 验证 `src/frontend/src/features/profiles/t131_identity_and_timezone_form.test.tsx` 7 条用例全部通过，覆盖绑定代理勾选跟随回显 `inferred_timezone` 与提交 `null`、手选/取消勾选提交显式时区、重勾恢复显示代理时区，以及底部对齐汇总横条与附加解释小字零渲染。
- AC-0005：TICK-VOID，re_verified。独立核查发现 `ProfileEditDialog.test.tsx` 旧套件整块删除后未补回「初始无字段改动直接点击主按钮零 `PATCH` 触发重启/启动」用例，`t131_atomic_restart_dialog.test.tsx:303` 标题声明覆盖 `sleeping` 实际未测，且后端 `/restart` 集成测试漏验跨源 `Origin` `403` 拦截（见 `t0131_test_f0003`）。
- AC-0006：TICK-VOID，re_verified。独立运行 `check:api`、`design:lint`、`design:check`、`test:types`、`verify:dist`、`export_state_protocol.py --check`、`generate_requirements.sh --check`、模板 `contract` 测试与前端 Vitest（101 文件 802 用例）通过，但运行 `pytest tests/unit tests/integration` 有 3 条单测失败（`test_t044_gate_contract.py` 与 `test_t045_e2e_host_port_allocation.py` 因 `test_t131_real_browser_ui_e2e.py` 红灯，见 `t0131_test_f0001`）。

coverage = 6 / 6

reviewed_scope: 75feb82577d52d68

verdict: FAIL

## Round 2 (2026-12-06T02:38:00+08:00)

reviewed_scope: 4118f67614466e32

### Findings

无

### 结论

- 前轮 finding 复核：
    - `t0131_test_f0001`（critical）：已消除。`tests/e2e/test_t131_real_browser_ui_e2e.py:48` 已声明 `pytestmark = [pytest.mark.serial]`，第 `210-214` 行改为 `@pytest.mark.e2e_images("CBROWSER_CORE_IMAGE")` + `require_e2e_env("CBROWSER_CORE_IMAGE", docker=True)` 替代裸 `pytest.skip(...)`，第 `238-271` 行改为 `--label com.cbrowser.gate-run=1` 与守护进程动态端口 `127.0.0.1::8080` + `docker port` 读取；独立重跑全量 `pytest tests/unit tests/integration`（608 passed, 34 subtests passed）确认 `test_t044_gate_contract.py` 与 `test_t045_e2e_host_port_allocation.py` 全部绿灯。
    - `t0131_test_f0002`（important）：已消除。`src/frontend/src/features/profiles/t131_identity_and_timezone_form.test.tsx:386-450` 新增新建直连 `timezone: null` 与编辑手动时区下切换 `locale` 不篡改时区配置的用例，第 `234-244` 与 `317-326` 行补齐重新勾选/取消勾选「跟随代理时区」前后 `locale` 零变化断言；`tests/integration/test_t131_static_cache_identity_and_restart.py:498-503` 补齐 `GET /api/v1/proxies/collection` 响应项 `inferred_timezone` 断言。
    - `t0131_test_f0003`（important）：已消除。`src/frontend/src/features/profiles/t131_atomic_restart_dialog.test.tsx:400-442` 新增运行态与停止态打开弹窗零字段改动直接点击主按钮跳过 `PATCH`（`updateSpy` 零调用、`restartSpy` 单次调用并关窗）用例，第 `330-398` 行补全 `sleeping` 态按钮断言；`tests/integration/test_t131_static_cache_identity_and_restart.py:526-532` 与 `576-591` 补齐跨源 `Origin` 返回 `403` 及 `stop_profile(..., for_idle_sleep=True)` 休眠态公开投影与 `/restart` 唤醒新实例断言；同时 `tests/unit/test_t131_lifecycle_lock_and_validation.py:96-155` 新增在途 `start_profile` / `stop_profile` 与 `apply_config_and_restart` 并发串行化单测。
    - `t0131_test_f0004`（minor）：已消除。`tests/integration/test_t131_static_cache_identity_and_restart.py:341-356` 补齐恢复后 `store.groups`、`store.proxies`、`store.automation_tokens`、环境外键关联及 `store.write_checkpoint()` 落盘 `state_checkpoint.json` 无退役字段断言。
    - `t0131_test_f0005`（minor）：已消除。`t131_identity_and_timezone_form.test.tsx:239-244` 与 `440-449` 补齐从显式时区重新勾选「跟随代理时区」并提交后载荷含 `timezone: null` 的断言，且 `ProfileEditDialog.test.tsx`、`ProfileForm.t058.test.tsx`、`ProfileForm.test.tsx`、`t129_effective_timezone.test.tsx` 4 处退役注释均已更正为真实测试文件名。
- 改测方向复核：无。本轮新增 `tests/unit/test_t131_lifecycle_lock_and_validation.py`（验证生命周期互斥锁并发串行化与写入边界 `422` 拒绝已退役/未知字段），清理 `src/frontend/src/next_workbench/next_frontend.test.tsx` 中已随死代码移除的 `IdentityGuardBanner` 旧断言并注明退役原因，`task.md` 范围节对未测速代理空值占位说明的同步系按 `t0131_code_f0004` 对齐长期规范（`AC-0001`..`AC-0006` 条文无改动），全量测试 diff 扫描零危险模式、零迁就实现的断言弱化。
- 本轮新发现：0 条
- 未进表的提示：无
- 总体判断：Round 1 检出的全部 5 项测试问题（1 critical、2 important、2 minor）均已真实修复并补充完备断言，前后端与契约门禁独立复验全绿，满足 PASS 条件。
- 系统性 follow-up：`p209`（已立项跟踪清理历史遗留 `schemas/openapi/cbrowser_internal.json`）

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。独立重跑 `tests/integration/test_t131_static_cache_identity_and_restart.py::T131StaticCacheIdentityAndRestartTest::test_ac001_static_hosting_cache_control_head_and_etag_304` 通过，完整覆盖 `GET`/`HEAD` `200`、`/assets/*` `immutable` 缓存头、根与 SPA 回退路由及 `theme_boot.js` `no-cache, must-revalidate` + `ETag` + `If-None-Match` `304` 空体、不匹配 `ETag` `200` 及缺失静态资源 `GET`/`HEAD` `404`。
- AC-0002：TICK-VALID，re_verified。独立重跑 `test_ac002_legacy_checkpoint_and_wal_lossless_migration_and_api_purity`、`test_t131_lifecycle_lock_and_validation.py::T131LifecycleLockAndWriteValidationTest::test_profile_create_and_patch_reject_retired_and_unknown_fields_with_422`、前端 Vitest 与 `check:api` 全部通过，验证公开 Profile API（含写入 `422` 拒绝）、`profile_field_classification.ts` 与落盘/导出检查点彻底不含 `geoip`/`include_cjk_fonts`/`identity_guard`、`align-identity` `404`，历史检查点与 WAL 无损恢复全部环境/代理/分组/扩展绑定/令牌，且沙箱仅在 `locale == "zh-CN"` 时启用中文字体。
- AC-0003：TICK-VALID，re_verified。独立重跑 `test_ac003_proxy_responses_expose_authoritative_inferred_timezone` 与 `t131_identity_and_timezone_form.test.tsx`（8 passed）全部通过，验证 `GET /api/v1/proxies`、`GET /api/v1/proxies/collection` 与详情响应均输出后端权威推导的 `inferred_timezone: string | null`，且新建与编辑表单切换代理、勾选/取消跟随代理时区、手选时区均不改 `locale`，切换 `locale` 亦绝不篡改自动 `null` 或手动时区。
- AC-0004：TICK-VALID，re_verified。独立重跑 `t131_identity_and_timezone_form.test.tsx`（8 passed）通过，验证绑定代理勾选跟随时直接显示代理时区（未测出时保持空值与自动占位）并提交 `timezone: null`、手选或取消勾选提交显式时区、从显式时区重新勾选恢复显示代理时区并提交 `timezone: null`、`Escape` 后按方向键重开完整候选列表，且底部对齐横条与时区附加小字零渲染。
- AC-0005：TICK-VALID，re_verified。独立重跑 `test_ac005_atomic_profile_restart_endpoint_guards_and_transitions`、`test_t131_lifecycle_lock_and_validation.py` 与 `t131_atomic_restart_dialog.test.tsx`（6 passed）全部通过，验证后端 `POST /api/v1/profiles/{id}/restart` 会话 `401`/CSRF `403`/跨源 `Origin` `403` 校验、运行中/停止/休眠态及在途启停并发下原子停旧启新，以及 `ProfileEditDialog` 在 `running`/`starting`（「保存修改 + 保存并重启」）与 `stopped`/`sleeping`/`error`（「保存修改 + 保存并启动」）常驻双按钮、有改动先 `PATCH` 后重启/启动、零改动跳过 `PATCH` 直连重启/启动、保存失败阻断与在途双按钮禁用。
- AC-0006：TICK-VALID，re_verified。独立重跑 `check:api`、`export_profile_field_classification.py` 同步断言、`design:lint`（0 error / 0 warning）、`design:check`、`test:types`、`verify:dist`、`export_state_protocol.py --check`、`generate_requirements.sh --check`、`.repo_template/tests -m contract`（393 passed, 1 skipped）、后端 `pytest tests/unit tests/integration`（608 passed, 34 subtests passed）与前端 Vitest（101 files, 804 passed）全部通过。

coverage = 6 / 6

verdict: PASS
