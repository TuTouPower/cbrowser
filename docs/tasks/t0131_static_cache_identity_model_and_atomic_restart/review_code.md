# Task review t131（reviewer_focus: 代码）

- task：`t131_static_cache_identity_model_and_atomic_restart`
- spec：`docs/tasks/t131_static_cache_identity_model_and_atomic_restart/task.md`
- diff_anchor：`023a836dc457f1d0192e795636c8e80064d51e50`
- target：`git diff 023a836dc457f1d0192e795636c8e80064d51e50`
- round：1
- reviewed_at：2026-12-06T01:48:22+08:00

reviewed_scope: 75feb82577d52d68

## Findings

### t0131_code_f0001 - `ZygoteSandboxCoordinator` 生命周期互斥锁仅包裹 `apply_config_and_restart`，与在途 `start_profile` / `stop_profile` 并发竞态破坏原子重启并泄漏沙箱

- 严重度：important
- 锚点：AC-0005
- 位置：`src/backend/cbrowser/next_core/sandbox_zygote.py:131`，`src/backend/cbrowser/next_core/sandbox_zygote.py:256-385`
- 问题：`apply_config_and_restart`（`:378-385`）新增了按环境粒度的 `self._lifecycle_locks[profile_id]`，但 `start_profile`（`:256`）与 `stop_profile`（`:332`）并未获取同一把锁，导致两条可复现竞态路径破坏服务端原子重启不变量：
    1. **环境处于 `starting` 态点击「保存并重启」**（AC-0005 明确要求 `starting` 状态展示「保存并重启」并调用 `POST /api/v1/profiles/{id}/restart`）：首个 `start_profile` 在 `:295` 写入 `self.active_sandboxes[pid] = spec` 后挂起于 `:313` `await self.backend.spawn(...)`，此时 `self.active_handles.get(pid)` 仍为 `None`。并发到达的 `apply_config_and_restart` 无阻塞穿过 `_lifecycle_locks[pid]`，调用 `stop_profile` 时因 `handle is None`（`:349, :361`）直接跳过 `backend.stop`，随即再次调用 `start_profile` 并发拉起第二个容器；两个 `spawn` 完成后不仅泄漏孤儿沙箱容器句柄，若首个 `start_profile` 后返回，还会在 `:314-329` 用保存前的旧 `prof.current_config_version` 与旧 `instance_id` 覆写最新运行态。
    2. **环境在途停止（`POST /stop` 或 `evaluate_idle_sleep`）期间触发 `POST /restart`**：前序 `stop_profile` 挂起于写静默轮询（`:358`）或 `await self.backend.stop(...)`（`:362`）时，`apply_config_and_restart` 无锁进入并拉起新实例写入 `active_handles[pid]` / `active_sandboxes[pid]`；前序 `stop_profile` 恢复执行至 `:363-376` 时会将新实例从 `active_handles` 与 `active_sandboxes` 中弹出，并将运行中环境状态改回 `"stopped"` / `"sleeping"`。
- 建议：在 `ZygoteSandboxCoordinator` 中抽出内部无锁辅助方法 `_start_profile_unlocked` 与 `_stop_profile_unlocked`（两者内部互不递归调用），让 `start_profile`、`stop_profile` 与 `apply_config_and_restart` 统一持有 `self._lifecycle_locks.setdefault(profile_id, asyncio.Lock())` 串行化同一环境的生命周期变更。

### t0131_code_f0002 - `SingleCoreControlHub` 在 `POST /api/v1/profiles` 与 `PATCH /api/v1/profiles/{id}` 静默忽略已退役及未定义字段，未按公开契约与规范拒绝

- 严重度：important
- 锚点：行为缺陷（违反关联规范 `docs/specs/profile_management.md:30`「写入边界对未定义字段直接拒绝」及 `schemas/openapi/cbrowser_v1.json:9452, 10624` `additionalProperties: false` 契约，请求携带已退役字段时返回假成功）
- 位置：`src/backend/cbrowser/next_core/control_server.py:763-789`，`src/backend/cbrowser/next_core/control_server.py:1012-1041`
- 问题：`schemas/openapi/cbrowser_v1.json` 中 `ProfileCreateRequest`（`:9452`）与 `ProfileUpdateRequest`（`:10624`）均声明 `"additionalProperties": false`，`src/backend/cbrowser/domain/models.py:561, 619` 声明 `ConfigDict(extra="forbid")`，`state_store.py:637-639` 亦实现了 `unknown` 字段拦截；但本变更从 `_normalize_profile_patch`（`:779-786`）和 `POST /api/v1/profiles`（`:1012-1041`）移除 `geoip` 与 `include_cjk_fonts` 时，`_normalize_profile_patch` 对未命中白名单的键无 `else` 分支而直接静默丢弃（导致 `state_store.update_profile` 的未知字段校验不可达），`POST /api/v1/profiles` 也未检查额外请求键。当外部客户端或旧自动化脚本发送 `{"include_cjk_fonts": false}` 或 `{"geoip": false}` 时，服务端返回 `200` / `201` 假成功而非 `422 validation_error`。
- 建议：在 `control_server.py` 定义允许写入字段集 `METADATA_FIELDS | INSTANT_FIELDS | RUNTIME_CONFIG_FIELDS | {"clipboard_sync"}`，在 `POST /api/v1/profiles` 与 `_normalize_profile_patch` 遇到集合外字段时抛出 `ValueError(f"unsupported profile fields: {sorted(unknown)}")`，交由 `handle_request` 既有异常分支（`:1547`）统一返回 `422 validation_error`。

### t0131_code_f0003 - 静态托管层在静态文件未命中时漏返回 `404` 而落入 API 鉴权分支，且内联分支继续堆高 `asgi_app.app` 圈复杂度

- 严重度：minor
- 锚点：行为缺陷（静态路径如 `GET/HEAD /assets/nonexistent.js` 或 `/favicon.ico` 未命中文件时未返回 `404`，而落入后续 API 鉴权返回 `401` / `403`）
- 位置：`src/backend/cbrowser/next_core/asgi_app.py:573-634`（所在闭包函数 `app` 位于 `src/backend/cbrowser/next_core/asgi_app.py:324-991`）
- 问题：当 `resolved_static is not None` 且非 `/api/`、非 `/stream/` 的 `GET` / `HEAD` 请求未命中磁盘文件（`_resolve_static_file` 返回 `None`，例如容器升级后旧页面请求不存在的 `/assets/old-chunk.js`，或浏览器自动探测 `public/` 中不存在的 `/favicon.ico`）时，代码未在静态托管分支内返回 `404`，而是向下穿透到 `hub.handle_request`：未登录时返回 `401 unauthorized`，已登录发送 `HEAD`（无 `X-CSRF-Token`）时返回 `403 csrf_failed` 且 `_send_json` 在 ASGI 层向 `HEAD` 写入非空响应体。同时，60 余行静态缓存与 `ETag` 分支直接内联在圈复杂度已远超 15 的 `app` 主函数内，继续增加了单函数分支层级。
- 建议：将静态托管逻辑提取为独立异步辅助函数（如 `_serve_static_http(...)`），在 `resolved_static is not None` 且非 `/api/`、非 `/stream/` 的 `GET` / `HEAD` 分支内对 `target_file is None` 直接返回 `404`（`HEAD` 返回空响应体 `b""`）。

### t0131_code_f0004 - `TimezoneCombobox` 按 `Escape` 收起后按方向键重开未清空 `displayValue` 过滤词，且 `task.md` 范围描述与未测速代理空占位实现存在文案偏差

- 严重度：minor
- 锚点：行为缺陷（绑定代理跟随模式下在时区框按 `Escape` 后直接按 `ArrowDown` 重开下拉框时，候选列表被代理 `displayValue` 过滤为单一项）
- 位置：`src/frontend/src/features/profiles/TimezoneCombobox.tsx:114-129`，`src/frontend/src/features/profiles/ProfileNetworkSection.tsx:101-107`，`docs/tasks/t131_static_cache_identity_model_and_atomic_restart/task.md:27`
- 问题：
    1. `TimezoneCombobox` 在 `onFocus`（`:166`）中将 `query` 置为 `value ?? ""`，使用户在 `value === null`、`displayValue === "Asia/Tokyo"` 时点击输入框能浏览完整时区列表；但按 `Escape` 关闭弹层时 `query` 被设为 `closedDisplay`（`"Asia/Tokyo"`，`:136`）且焦点仍留在 `<input>`，此时按 `ArrowDown` / `ArrowUp`（`:117-127`）仅执行 `setOpen(true)` 而未重置 `query`，重开的候选列表只剩 `Asia/Tokyo` 一项。
    2. `task.md:27` 范围条写有「无推导值时展示生效回退时区」，而 `ProfileNetworkSection.tsx:101-107` 与长期规范 `docs/specs/profile_management.md:33` 实际在未测速代理 `inferred_timezone === null` 时保持空值与自动占位提示（避免在勾选「跟随代理时区」时误把本机时区显示成代理时区，实现本身更合理）。
- 建议：`TimezoneCombobox.tsx:117-127` 在 `!open` 分支打开弹层时同步调用 `setQuery(value ?? "")`；对未测速代理占位行为按「实现合理、同步 task 说明或保留 `docs/specs/profile_management.md` 口径」处置。

### t0131_code_f0005 - 身份模型纯净化后残留零引用常量与退役横幅组件，且新增 `AuthoritativeStateStore.resolve_proxy_inferred_timezone` 未被调用

- 严重度：minor
- 锚点：代码卫生与 DRY（零引用死代码与同形调用重复）
- 位置：`src/backend/cbrowser/next_core/state_store.py:774-782`，`src/backend/cbrowser/next_core/control_server.py:230-236`，`src/backend/cbrowser/domain/profile_locale.py:17-29`，`src/backend/cbrowser/next_core/identity_guard.py:22-34`，`src/frontend/src/next_workbench/EnvironmentsAndProxiesView.tsx:12-40`
- 问题：
    1. `state_store.py:774-782` 新增了 `resolve_proxy_inferred_timezone` 方法但全仓零调用，而 `control_server.py:230-236`（`_serialize_proxy`）又内联重复编写了相同的 `infer_proxy_timezone(...)` 参数组装。
    2. 删除 `locale_for_timezone`、`align_identity_to_egress` 与 `check_identity_consistency` 后，`domain/profile_locale.py:17-29` 的 `CHINESE_REGION_TIMEZONES` 以及 `next_core/identity_guard.py:22-34` 的 `CHINESE_SPEAKING_COUNTRIES`、`CHINESE_TIMEZONES` 在全仓已无任何引用。
    3. 从 `CleanSlateApp.tsx` 移除 `IdentityGuardBanner` 后，`EnvironmentsAndProxiesView.tsx:12-40` 导出的 `IdentityGuardIssueItem` 与 `IdentityGuardBanner` 已无任何生产代码消费。
- 建议：在 `_serialize_proxy` 中直接复用 `store.resolve_proxy_inferred_timezone(proxy.proxy_id)`（或删除未使用的封装），并清理上述零引用常量与已退役的 `IdentityGuardBanner` 组件及其对应旧单测断言。

## 结论

- 本轮新发现：5 条（2 条 important，3 条 minor）
- 未进表的提示：
    - 文件过大（按门禁规则不进 finding 表，仅列本轮触及且净增行数的超阈值文件；自动生成契约产物 `schemas/openapi/cbrowser_v1.json` 11839 行、`src/frontend/src/shared/api/generated/cbrowser_v1.d.ts` 7830 行、`src/frontend/src/shared/api/generated/profile_field_classification.ts` 13 行予以排除）：
        - 实现源码：`src/backend/cbrowser/next_core/asgi_app.py`（997 行，+69/-3）、`src/backend/cbrowser/next_core/state_store.py`（835 行，+62/-47）、`src/frontend/src/shared/api/client.ts`（801 行，+10/-0）、`src/backend/cbrowser/next_core/docker_backend.py`（646 行，+4/-1）、`src/backend/cbrowser/next_core/sandbox_zygote.py`（514 行，+6/-2）。
        - 测试源码：`src/frontend/src/features/profiles/EnvironmentListPage.test.tsx`（1715 行，+16/-14）、`src/frontend/src/features/browser-session/SessionPage.test.tsx`（778 行，+48/-11）。
    - 范围外观察：仓库中仍存留单核迁移前的历史文件 `schemas/openapi/cbrowser_internal.json`（仍含旧 `include_cjk_fonts` schema）与 `scripts/export_openapi.py`（导入已移除的 `cbrowser.api.app`），非本 task 引入或触及范围。
- 总体判断：静态前端缓存协商、身份配置模型纯净化与历史检查点/WAL 无损加载、代理权威推导时区及前端双按钮交互均已落地并通过门禁，但 `ZygoteSandboxCoordinator` 生命周期互斥锁未覆盖 `start_profile` / `stop_profile` 导致 `starting` / `stopping` 在途并发竞态破坏 AC-0005 原子重启语义，且 Profile 写入边界未按契约拒绝已退役/未定义字段，本轮判 FAIL。
- 系统性 follow-up：建议新建非阻断清理任务「清理单核架构下已废弃的 `cbrowser_internal.json` 与 `scripts/export_openapi.py` 遗留脚本」（建议 slug：`retire_legacy_internal_openapi_artifact`；已只读核查 `task.py list` 无等价项）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核查 `src/backend/cbrowser/next_core/asgi_app.py:109-121`、`573-633` 并独立重跑 `test_ac001_static_hosting_cache_control_head_and_etag_304` 通过，确认静态托管同时支持 `GET`/`HEAD`、`/assets/*` 返回 `public, max-age=31536000, immutable`、`/` 与 `index.html` 及 SPA 回退路由返回 `no-cache, must-revalidate` + `ETag` 且命中 `If-None-Match` 返回 `304`。
- AC-0002：TICK-VALID，re_verified。核查 `domain/models.py`、`schemas/openapi/cbrowser_v1.json`、`state_store.py:188-208`、`289-376`、`docker_backend.py:450-456` 并独立重跑 `test_ac002_legacy_checkpoint_and_wal_lossless_migration_and_api_purity` 通过，确认公开契约与生成字段分类及新检查点不含 `geoip`/`include_cjk_fonts`/`identity_guard`、`align-identity` 已移除、历史检查点与 WAL 帧无损恢复，且沙箱仅在 `locale == "zh-CN"` 时启用中文字体。
- AC-0003：TICK-VALID，re_verified。核查 `control_server.py:230-255`、`ProfileNetworkSection.tsx:133-206` 与 `profile_locale.ts` 并独立重跑前后端测试通过，确认代理列表/集合/详情统一输出后端权威推导的 `inferred_timezone: string | null`，且切换代理、勾选/取消跟随或手选时区均不改动 `locale`、切换 `locale` 亦不改动时区。
- AC-0004：TICK-VALID，re_verified。核查 `ProfileNetworkSection.tsx:101-110`、`153-191`、`TimezoneCombobox.tsx` 与 `i18n.tsx` 并独立重跑 `t131_identity_and_timezone_form.test.tsx`（7 passed）通过，确认绑定代理且勾选跟随代理时区时直接显示代理时区并提交 `null`、手选或取消勾选提交显式时区、重勾恢复代理时区并提交 `null`，且底部对齐横条与时区附加小字已彻底移除。
- AC-0005：TICK-VOID，re_verified。核查 `control_server.py:1138-1140`、`ProfileEditDialog.tsx:75-142`、`ProfileForm.tsx:630-655` 与 `sandbox_zygote.py:256-385` 发现前端双按钮与鉴权端点虽已就位，但 `ZygoteSandboxCoordinator._lifecycle_locks` 仅包裹 `apply_config_and_restart` 而未包裹 `start_profile` / `stop_profile`，在 `starting` 或 `stopping` 在途期间触发 `POST /api/v1/profiles/{id}/restart` 会漏停旧实例或误删新实例句柄，不满足服务端单次原子停旧启新要求（见 `t0131_code_f0001`）。
- AC-0006：TICK-VALID，re_verified。独立重跑 `check:api`、`export_profile_field_classification.py` 一致性校验、`design:lint`（0 error / 0 warning）、`design:check`、`test:types`、`verify:dist`、仓库卫生检查、后端 pytest（57 passed）与前端 Vitest（47 passed）全部通过。

coverage = 6 / 6

verdict: FAIL

## Round 2 (2026-12-06T02:47:23+08:00)

- round：2
- reviewed_at：2026-12-06T02:47:23+08:00

reviewed_scope: 4118f67614466e32

### Findings

无。

### 结论

- 前轮 finding 复核：
    - `t0131_code_f0001`：已消除。`src/backend/cbrowser/next_core/sandbox_zygote.py:256-403` 抽出了无锁内部辅助方法 `_start_profile_unlocked` 与 `_stop_profile_unlocked`（内部无递归自调用），由 `_profile_lock(profile_id)` 统一串行化 `start_profile`、`stop_profile` 与 `apply_config_and_restart`，彻底消除 `starting` / `stopping` 在途期间触发原子重启的并发竞态与容器句柄泄漏。
    - `t0131_code_f0002`：已消除。`src/backend/cbrowser/next_core/control_server.py:53-55` 定义 `_ALLOWED_PROFILE_WRITE_FIELDS`，并在 `_normalize_profile_patch`（`:772-775`）与 `POST /api/v1/profiles`（`:1018-1021`）对 `geoip`、`include_cjk_fonts`、`identity_guard` 及任意未定义字段抛出 `ValueError` 返回 `422 validation_error`，与 `schemas/openapi/cbrowser_v1.json`（`additionalProperties: false`）及 `docs/specs/profile_management.md:30` 完全一致。
    - `t0131_code_f0003`：已消除。`src/backend/cbrowser/next_core/asgi_app.py:139-212` 将静态托管独立提取为 `_serve_static_http`（圈复杂度 < 10，`app` 内 `:648-662` 仅单支分发返回），静态路径未命中文件时直接返回 `404`（`HEAD` 返回空响应体 `b""`，`Cache-Control: no-store`），不再落入后续 API 鉴权分支。
    - `t0131_code_f0004`：已消除。`src/frontend/src/features/profiles/TimezoneCombobox.tsx:117-129` 在 `!open` 状态下按 `ArrowDown` / `ArrowUp` 重开弹层时同步调用 `setQuery(value ?? "")` 清空 `displayValue` 过滤词；`docs/tasks/t131_static_cache_identity_model_and_atomic_restart/task.md:27` 范围条已同步对齐未测速代理保持空值与自动占位的合理表述（6 条行为 AC 原文未变）。
    - `t0131_code_f0005`：已消除。`src/backend/cbrowser/next_core/control_server.py:247` 已直接复用 `store.resolve_proxy_inferred_timezone(proxy.proxy_id)`，并清理了 `src/backend/cbrowser/domain/profile_locale.py`、`src/backend/cbrowser/next_core/identity_guard.py` 中的零引用常量及 `src/frontend/src/next_workbench/EnvironmentsAndProxiesView.tsx` 中已退役的 `IdentityGuardBanner` 组件。
- 本轮新发现：0 条
- 未进表的提示：
    - 文件过大（按门禁规则不进 finding 表，仅列本 task 触及且净增行数的超阈值文件；自动生成产物 `schemas/openapi/cbrowser_v1.json` 11839 行、`src/frontend/src/shared/api/generated/cbrowser_v1.d.ts` 7830 行、`src/frontend/src/shared/api/generated/profile_field_classification.ts` 13 行予以排除）：
        - 实现源码：`src/backend/cbrowser/next_core/asgi_app.py`（1026 行，+109/-14）、`src/backend/cbrowser/next_core/state_store.py`（835 行，+62/-47）、`src/frontend/src/shared/api/client.ts`（801 行，+10/-0）、`src/backend/cbrowser/next_core/docker_backend.py`（646 行，+4/-1）、`src/backend/cbrowser/next_core/sandbox_zygote.py`（532 行，+24/-2）。
        - 测试源码：`src/frontend/src/features/profiles/EnvironmentListPage.test.tsx`（1715 行，+16/-14）、`src/frontend/src/features/browser-session/SessionPage.test.tsx`（778 行，+48/-11）。
- 总体判断：Round 1 检出的 2 条 important 与 3 条 minor 问题均已在根因层面彻底修复且未引入新问题，安全、并发、契约、性能与代码卫生 7 视角复核及全部 AC 独立验证通过，本轮判 PASS。
- 系统性 follow-up：已登记待办 `p209`（`docs/pending/p209_retire_legacy_internal_openapi_artifact.md`，非阻断）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核查 `src/backend/cbrowser/next_core/asgi_app.py:109-212`、`648-662` 并独立重跑 `test_ac001_static_hosting_cache_control_head_and_etag_304` 通过，确认静态托管同时支持 `GET`/`HEAD`（含未命中路径直接 `404` 不入 `401`）、`/assets/*` 返回 `public, max-age=31536000, immutable`、`/` 与 `index.html` 及 SPA 回退路由返回 `no-cache, must-revalidate` + `ETag` 且命中 `If-None-Match` 返回 `304`。
- AC-0002：TICK-VALID，re_verified。核查 `domain/models.py`、`schemas/openapi/cbrowser_v1.json`、`control_server.py:53-55`、`772-775`、`1018-1021`、`state_store.py:188-208`、`docker_backend.py:450-456` 并独立重跑 `test_t131_static_cache_identity_and_restart.py` 与 `test_t131_lifecycle_lock_and_validation.py` 通过，确认公开契约与新检查点无 `geoip`/`include_cjk_fonts`/`identity_guard` 且写入边界严格返回 `422`、`align-identity` 已移除、旧检查点与 WAL 无损恢复、沙箱严格按 `locale == "zh-CN"` 唯一派生中文字体。
- AC-0003：TICK-VALID，re_verified。核查 `control_server.py:247`、`state_store.py:774-782`、`ProfileNetworkSection.tsx:133-206` 与 `profile_locale.ts` 并独立重跑前后端测试通过，确认代理列表、分页集合与详情响应统一输出后端权威 `inferred_timezone: string | null`，且新建/编辑表单中代理、时区与 `locale` 完全正交独立互不改动。
- AC-0004：TICK-VALID，re_verified。核查 `ProfileNetworkSection.tsx:101-110`、`153-191`、`TimezoneCombobox.tsx:114-147` 与 `i18n.tsx` 并独立重跑 `t131_identity_and_timezone_form.test.tsx`（8 passed）通过，确认绑定代理勾选跟随时直接回显代理时区并提交 `null`、手选或取消勾选提交显式时区、重勾恢复回显代理时区并提交 `null`，且底部对齐汇总横条与生效小字已彻底移除。
- AC-0005：TICK-VALID，re_verified。核查 `sandbox_zygote.py:256-403`、`control_server.py:1144-1146`、`ProfileEditDialog.tsx:75-142`、`ProfileForm.tsx:630-655` 并独立重跑 `test_t131_lifecycle_lock_and_validation.py`、`test_ac005_atomic_profile_restart_endpoint_guards_and_transitions` 与 `t131_atomic_restart_dialog.test.tsx`（6 passed）通过，确认 `POST /api/v1/profiles/{id}/restart` 含完整会话/CSRF/Origin 校验并以环境级互斥锁单次原子停旧启新（含 `starting`/`stopping` 串行保护），编辑弹窗在全状态常驻对称双按钮并严格执行按需先 `PATCH` 后重启/启动及失败阻断。
- AC-0006：TICK-VALID，re_verified。独立重跑 `check:api`、`export_profile_field_classification.py` 一致性校验、`design:lint`（0 error / 0 warning）、`design:check`、`test:types`、`verify:dist`、仓库与代际卫生检查、后端 pytest（60 passed）与前端 Vitest（55 passed）全部通过。

coverage = 6 / 6

verdict: PASS
