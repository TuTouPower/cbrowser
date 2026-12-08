# Task review t119（reviewer_focus: 代码）

- task：`t119_idle_sleep_settings_and_exemption`
- spec：`docs/tasks/t119_idle_sleep_settings_and_exemption/task.md`
- diff_anchor：`5641ac3c3e2d1797c5481aeadfa9d7903714e0d2`
- target：`git diff 5641ac3c3e2d1797c5481aeadfa9d7903714e0d2`
- round：1
- reviewed_at：2026-12-03T16:25:00+08:00

reviewed_scope: 90fae63adbde7d91

## Findings

### t0119_code_f0001 - PATCH /api/v1/profiles/{profile_id} 传入 disable_idle_sleep=null 触发未捕获 ValidationError 返回 HTTP 500

- 严重度：important
- 锚点：行为缺陷——按 OpenAPI 允许可空字段传入 `{"disable_idle_sleep": null}` 时未返回 HTTP 422 标准 `ErrorResponse`，而是抛出未捕获 `ValidationError` 返回 HTTP 500 `internal_server_error`
- 位置：`src/backend/cbrowser/domain/models.py:644`、`src/backend/cbrowser/adapters/database/repository.py:883`
- 问题：`t119` 在 `ProfileUpdateRequest`（`src/backend/cbrowser/domain/models.py:644`）新增 `disable_idle_sleep: bool | None = None`，但未像同模型 `allow_extensions`（第 671–676 行 `reject_null_allow_extensions`）那样在 `mode="before"` 校验阶段拒绝显式 `null`。请求体解析通过后，`ProfileRepository.update_profile`（`src/backend/cbrowser/adapters/database/repository.py:880-883`）将 `patch_dict` 合并进已有配置并重建非空布尔字段 `disable_idle_sleep: bool = False` 的 `ProfileConfig(**current_dict)`（`src/backend/cbrowser/domain/models.py:344`），触发 `pydantic_core.ValidationError`；由于全局异常处理仅将 FastAPI `RequestValidationError` 映射为 422，该异常落入通用兜底返回 HTTP 500。实测 `TestClient` 发送 `PATCH /api/v1/profiles/{pid}` `{"disable_idle_sleep": null}` 复现：`ERROR [cbrowser.api] Unhandled API error: ValidationError`，响应 `500 {"error": "internal_server_error", "message": "An internal server error occurred", "retryable": false}`。
- 建议：在 `ProfileUpdateRequest` 为 `disable_idle_sleep` 增加 `@field_validator("disable_idle_sleep", mode="before")` 拒绝 `None`（与 `reject_null_allow_extensions` 保持一致），确保显式 `null` 在请求边界以 HTTP 422 标准 `ValidationErrorResponse` 拒绝。

### t0119_code_f0002 - 空闲休眠 intent 写路径与协调重检缺失策略围栏，并发禁用或豁免下仍触发停机

- 严重度：important
- 锚点：违反 `AC-0005`（全局关闭或单环境勾选「不要自动休眠」时，长期无消费者永不触发容器停机）
- 位置：`src/backend/cbrowser/adapters/database/repository.py:1517-1529`、`src/backend/cbrowser/adapters/database/repository.py:902-907`、`src/backend/cbrowser/adapters/database/repository.py:2835-2891`、`src/backend/cbrowser/supervisor/core.py:2001-2029`
- 问题：`SupervisorCore.maybe_idle_sleep`（`src/backend/cbrowser/supervisor/core.py:3103-3170`）仅在本地 `state_cache` 读取阶段检查 `global_enabled` 与 `profile_exempt` 后再发起内部 RPC 写入 `idle_sleep` 停机意图。然而：(1) `ProfileRepository.update_profile` 修改 `disable_idle_sleep=True` 时仅更新 `rt_model.updated_at` 递增 `state_revision`（第 902–907 行），不递增 `intent_generation`；(2) `ProfileRepository.update_settings_with_policy` 关闭 `idle_sleep_enabled=False` 时仅更新 `settings` 行并递增 `idle_sleep_revision`（第 2835–2891 行），不递增运行态 `intent_generation`；(3) `ProfileRepository.set_desired_state(..., source="idle_sleep")` 在写事务内（第 1517–1529 行）仅核对 `expected_intent_generation` 与 `desired_state == "stopped" and desired_state_source == "manual"`，**未校验当前事务内持久化的 `ProfileModel.disable_idle_sleep` 与 `runtime.idle_sleep_enabled`**。实测通过 `TestClient` 复现两类并发时序——在 Supervisor 已获知运行态 `intent_generation` 后、其 `idle_sleep` PATCH 到达前开启单环境 `disable_idle_sleep=true`（Case A）或全局关闭 `idle_sleep_enabled=false`（Case B）——内部 `PATCH /api/v1/internal/supervisor/profiles/{pid}/runtime/desired-state`（`X-Cbrowser-Intent-Source: idle_sleep`，携带先前的 `expected_intent_generation`）均返回 HTTP `200`，并将数据库写入 `desired_state="stopped"`、`desired_state_source="idle_sleep"` 且递增 `intent_generation`。同时在 `SupervisorCore._reconcile_profile`（`src/backend/cbrowser/supervisor/core.py:2001-2029`）中，见到 `desired == "stopped"` 与 `desired_source == "idle_sleep"` 时仅对 `has_consumer` 取消停机，未结合 `_resolved_idle_sleep_policy(pid)` 拦截已全局禁用或已豁免环境的 `stop_profile(pid)` 调用，导致已免休眠的运行中环境仍可被停机。
- 建议：在 `ProfileRepository.set_desired_state` 的 `write_transaction` 内针对 `source == "idle_sleep"` 强制读取同一事务中的 `ProfileModel.disable_idle_sleep` 与 `runtime.idle_sleep_enabled`，若单环境豁免为真或全局休眠关闭则直接拒绝写入并返回当前运行态；同时在 `SupervisorCore._reconcile_profile` 处理 `desired == "stopped" and desired_source == "idle_sleep"` 时额外核查 `_resolved_idle_sleep_policy(pid)`，若当前全局关闭或单环境豁免则阻止 `stop_profile(pid)` 并通过 `wake` 恢复路径收敛运行态。

### t0119_code_f0003 - 三个高圈复杂度函数在本 task 中继续新增分支与嵌套

- 严重度：minor
- 锚点：代码可维护性——函数圈复杂度 `CC >= 15` 且本 task 继续新增分支与嵌套
- 位置：`src/backend/cbrowser/adapters/database/repository.py:846`、`src/backend/cbrowser/supervisor/core.py:3103`、`src/backend/cbrowser/supervisor/core.py:4543`
- 问题：`t119` 在三个既已超过 `CC=15` 阈值的核心函数中继续追加条件分支/布尔分支：`ProfileRepository.update_profile`（第 846 行，`CC=15`、87 行，新增 `if old_cfg.disable_idle_sleep != ...` 与嵌套 `if rt_model is not None`）、`SupervisorCore.maybe_idle_sleep`（第 3103 行，`CC=26`、139 行，移除单分支旧开关检查并新增两段组合 `if not ... or ...:` 策略与发布前重检分支）、`SupervisorCore.sample_resources`（第 4543 行，`CC=26`、85 行，将 `_idle_since` 条件扩展为三元复合布尔表达式），增加了控制流守卫遗漏风险（与 `t0119_code_f0002` 相关联）。
- 建议：将 `update_profile` 的即时运行态通知修订刷新抽为独立私有辅助方法，并将 `maybe_idle_sleep` / `sample_resources` 中的策略判定与计时维护抽为聚焦的小辅助函数以降低主流程嵌套与分支数。

## 结论

- 本轮新发现：3 条（0 critical、2 important、1 minor）
- 未进表的提示：
    - 文件过大（已达 `400`/`800` 源码阈值或 `600` 测试阈值且本 task 净增行数，不进 finding 表；排除 `schemas/` 与 `src/frontend/src/shared/api/generated/` 生成产物及净减行数的 `scripts/deploy.sh` 1416 行）：
        - `src/backend/cbrowser/adapters/database/models.py`：681 行（净增 +3）
        - `src/backend/cbrowser/adapters/database/repository.py`：3485 行（净增 +110）
        - `src/backend/cbrowser/api/runtime_coordinator.py`：1605 行（净增 +1）
        - `src/backend/cbrowser/api/v1/router.py`：1275 行（净增 +6）
        - `src/backend/cbrowser/domain/models.py`：1311 行（净增 +11）
        - `src/backend/cbrowser/services/profile_service.py`：2572 行（净增 +9）
        - `src/backend/cbrowser/supervisor/core.py`：4712 行（净增 +31）
        - `src/frontend/src/features/profiles/ProfileForm.tsx`：888 行（净增 +6）
        - `src/frontend/src/i18n.tsx`：1363 行（净增 +24；中英文文案字典）
        - `tests/e2e/test_t113_lifecycle_e2e.py`：686 行（净增 +109）
    - 圈复杂度 `10 <= CC < 15` 提示（本 task 新增或触及分支，建议后续简化，不进 finding 表）：
        - `src/backend/cbrowser/adapters/database/repository.py:2835` `update_settings_with_policy`（CC=13，57 行）
        - `src/backend/cbrowser/supervisor/state_cache.py:131` `apply_notice`（CC=12，32 行）
        - `src/backend/cbrowser/supervisor/state_cache.py:193` `_sync`（CC=13，48 行）
    - 范围外存量提示：`ProfileUpdateRequest`（`src/backend/cbrowser/domain/models.py:624-649`）中既有的 7 个非空布尔字段（`geoip`、`clipboard_sync`、`include_cjk_fonts`、`set_google_default`、`capture_preview`、`restore_session`、`mute_audio`）同样缺 `mode="before"` 显式 `null` 拒绝校验；另 `ProfileRepository.update_profile` 注释（`src/backend/cbrowser/adapters/database/repository.py:857-858`）仍仅提及 `capture_preview`。
- 总体判断：FAIL——存在 2 条未解决 `important` finding（`disable_idle_sleep=null` 导致 PATCH 返回 HTTP 500、`idle_sleep` intent 写入与协调重检缺策略围栏导致 `AC-0005` 并发窗口可触发停机）。
- 系统性 follow-up：建议新建非阻断 follow-up 任务「ProfileUpdateRequest 非空字段显式 null 校验统一收口（`profile_patch_reject_null_fields`）」，统一整治所有历史非空 PATCH 字段在 `mode="before"` 边界的 `null` 拒绝行为以免回退到 HTTP 500（`task.py list` 当前无等价待办）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。已核对 `UserSettingsResponse`/`UserSettingsUpdateRequest`、`settings_router.py` 鉴权与 CSRF/Origin 依赖、`ProfileRepository` 事务读写与历史默认值，并用 `TestClient` 实测合法更新、持久化及未知键/布尔字符串/非整数/越界值 422 拒绝。
- AC-0002：TICK-VALID，re_verified。已核对 `IdleSleepSettingsSection.tsx`、`SettingsDialog.tsx`、`SettingsPage.tsx`、`SettingsSync.tsx` 与 `i18n.tsx`，确认禁用保留草稿及 `1..1440` 校验，并实测 `design:lint`（0 error / 0 warning）、`design:check`、`tsc -b --noEmit` 与前端 `npm test`（791 passed）。
- AC-0003：TICK-VALID，re_verified。已核对 `ProfileModel.disable_idle_sleep`、`INSTANT_FIELDS`、`update_profile` 跳过配置快照与递增 `state_revision` 逻辑及双通道同步与修订围栏（`null` 载荷返回 500 见 `t0119_code_f0001`，布尔更新主语义及即时无重启生效成立）。
- AC-0004：TICK-VALID，re_verified。已核对 `ProfileForm.tsx`、`DEFAULT_PROFILE_CREATE_VALUES`、`profile_field_diff.ts` 与新建/编辑/详情页复用路径，确认高级区「不要自动休眠」开关与中英文说明完整、仅增量提交变更字段且无重启提示，前端测试全绿。
- AC-0005：TICK-VOID，re_verified。已核实 `_resolved_idle_sleep_policy`、`sample_resources` 清理 `_idle_since` 与 30 秒推流回收/后台降频正交性，但实测复现 `t0119_code_f0002` 表明 `set_desired_state(..., source="idle_sleep")` 与 `_reconcile_profile` 在并发开启豁免或关闭全局休眠窗口仍会写入 `idle_sleep` 停机意图并执行 `stop_profile`，违背「永不触发容器停机」不变量。
- AC-0006：TICK-VALID，re_verified。已检索确认 `CBROWSER_IDLE_SLEEP*` 从编排、`.env.example`、`deploy.sh` 与 `runtime_tuning.py` 完全删除，核实 `0023_idle_sleep_controls.py` 前向迁移、全部 Schema/OpenAPI/字段分类/`check:api` 零漂移、`generate_requirements.sh --check`、`tsc -b --noEmit` 及后端 138 条相关单测/集成测试与前端 791 条测试通过（只读审阅未执行写构建产物的 `npm run build` 与 `CBROWSER_RUN_E2E=1` 实容器栈）。

coverage = 6 / 6

verdict: FAIL

## Round 2 (2026-12-03T17:35:43+08:00)

- round：2
- reviewed_at：2026-12-03T17:35:43+08:00
- diff_anchor：5641ac3c3e2d1797c5481aeadfa9d7903714e0d2
- target：git diff 5641ac3c3e2d1797c5481aeadfa9d7903714e0d2

reviewed_scope: 97de8a16859c0bb8

### Findings

无新增 finding（0 条）。

### 结论

- 前轮 finding 复核：
    - `t0119_code_f0001`（important）：**已消除**。`ProfileUpdateRequest`（`src/backend/cbrowser/domain/models.py:672-679`）新增 `reject_null_non_nullable_booleans`（`@field_validator("allow_extensions", "disable_idle_sleep", mode="before")`），以 `TestClient` 实测 `PATCH /api/v1/profiles/{pid}` 传入 `{"disable_idle_sleep": null}` 返回 HTTP 422 `validation_error`（且 `tests/integration/test_t119_idle_sleep_settings_api.py:290-297` 证实持久值未被破坏），不再抛出未捕获 `ValidationError` 返回 HTTP 500。
    - `t0119_code_f0002`（important）：**已消除**。实核代码与 diff：(1) `ProfileRepository.set_desired_state` 在同一 `write_transaction`（SQLite `BEGIN IMMEDIATE`）内调用 `_allow_idle_sleep_in_tx`（`src/backend/cbrowser/adapters/database/repository.py:1482-1510`），强制校验同事务中的 `ProfileModel.disable_idle_sleep` 与 `runtime.idle_sleep_enabled`，单环境豁免或全局休眠关闭时直接拒绝写入 `idle_sleep` 停机意图并返回原运行态；(2) `SupervisorCore._reconcile_stopped_intent`（`src/backend/cbrowser/supervisor/core.py:2980-3021`）处理 `desired == "stopped"` 且 `desired_source == "idle_sleep"` 时二次核查 `_resolved_idle_sleep_policy(pid, rt)`，一旦发现全局关闭或单环境豁免即跳过 `stop_profile(pid)` 并通过 `_send_wake_intent`（`src/backend/cbrowser/supervisor/core.py:2953-2978`）将 `desired_state` 恢复为 `running`；(3) `_eligible_idle_sleep_generation`（`src/backend/cbrowser/supervisor/core.py:3165-3171`）在发 RPC 前再次核对最新缓存策略。`tests/integration/test_t119_idle_sleep_settings_api.py:323-409` 与 `tests/unit/test_t119_idle_sleep_behavior_and_contracts.py:500-518` 实测验证并发竞态均被阻断。
    - `t0119_code_f0003`（minor）：**已消除**。三处前轮超阈值且新增分支的函数均已拆分降复杂度（AST McCabe 实测）：`ProfileRepository.update_profile`（`src/backend/cbrowser/adapters/database/repository.py:876`）降至 CC=8（拆出 `_maybe_assert_verified_extensions_in_tx` CC=4 与 `_refresh_runtime_revision_if_needed` CC=3）；`SupervisorCore.maybe_idle_sleep`（`src/backend/cbrowser/supervisor/core.py:3229`）降至 CC=3（拆出 `_eligible_idle_sleep_generation` CC=13、`_extract_response_generation` CC=8、`_compensate_idle_sleep_if_consumer_arrived` CC=4）；`SupervisorCore.sample_resources`（`src/backend/cbrowser/supervisor/core.py:4658`）降至 CC=6（拆出 `_expire_preview_interest_if_due`、`_reap_expired_automation_demand`、`_update_idle_sleep_timer` CC=4 与 `_sample_running_session` CC=12）。此外 `set_desired_state`（CC 26→22）、`_reconcile_profile`（CC 105→101）与 `handle_consumer_demand`（CC 29→26）亦因抽取辅助函数而净减分支。
- 本轮新发现：0 条
- 未进表的提示：
    - 文件过大（已达 `400`/`800` 源码阈值或 `600` 测试阈值且本 task 净增行数，不进 finding 表；排除 `schemas/` 与 `src/frontend/src/shared/api/generated/` 生成产物及净减行数的 `scripts/deploy.sh`）：
        - `src/backend/cbrowser/adapters/database/models.py`：681 行（净增 +3）
        - `src/backend/cbrowser/adapters/database/repository.py`：3541 行（净增 +166）
        - `src/backend/cbrowser/api/runtime_coordinator.py`：1605 行（净增 +1）
        - `src/backend/cbrowser/api/v1/router.py`：1275 行（净增 +6）
        - `src/backend/cbrowser/domain/models.py`：1314 行（净增 +14）
        - `src/backend/cbrowser/services/profile_service.py`：2572 行（净增 +9）
        - `src/backend/cbrowser/supervisor/core.py`：4753 行（净增 +72）
        - `src/frontend/src/features/profiles/ProfileForm.tsx`：888 行（净增 +6）
        - `src/frontend/src/i18n.tsx`：1363 行（净增 +24；中英文文案字典）
        - `tests/e2e/test_t113_lifecycle_e2e.py`：729 行（净增 +152）
        - `tests/unit/test_t056_migrations.py`：600 行（净增 +1）
        - `tests/unit/test_t089_wrapped_snapshot_migration.py`：681 行（净增 +1）
    - 圈复杂度 `10 <= CC < 15` 提示（本 task 新增或较锚点增加分支，建议后续简化，不进 finding 表；排除 CC 净减少的 `set_desired_state` / `_reconcile_profile` / `handle_consumer_demand`）：
        - `src/backend/cbrowser/supervisor/core.py:278` `__init__`（CC=13，原 CC=12）
        - `src/backend/cbrowser/supervisor/core.py:3125` `_eligible_idle_sleep_generation`（CC=13，新增，48 行）
        - `src/backend/cbrowser/supervisor/core.py:4606` `_sample_running_session`（CC=12，新增，51 行）
        - `src/backend/cbrowser/supervisor/state_cache.py:131` `apply_notice`（CC=12，原 CC=9，32 行）
        - `src/backend/cbrowser/supervisor/state_cache.py:193` `_sync`（CC=13，原 CC=7，48 行）
    - 范围外/非阻断提示：
        - 沿用 Round 1 范围外提示：`ProfileUpdateRequest`（`src/backend/cbrowser/domain/models.py:636-647`）其余 7 个历史非空布尔字段（`geoip`、`clipboard_sync`、`include_cjk_fonts`、`set_google_default`、`capture_preview`、`restore_session`、`mute_audio`）仍缺 `mode="before"` 显式 `null` 拒绝校验。
        - 可观测细节提示：`SupervisorCore.maybe_idle_sleep`（`src/backend/cbrowser/supervisor/core.py:3257-3273`）在 API `_allow_idle_sleep_in_tx` 事务围栏拒绝写入并返回未停机状态（HTTP 200，`desired_state="running"`）时仍打印 `"Idle sleep intent written"` 并返回 `True`；因随后立即执行 `note_local_write()` 重同步且 `_sample_running_session` 忽略返回值，不造成行为错误。
- 总体判断：PASS——前轮全部 3 条 finding（含 `t0119_code_f0001` 与 `t0119_code_f0002` 两项阻断级及 `t0119_code_f0003`）均已彻底消除，本轮无新增 finding，AC-0001 ~ AC-0006 实现层复核全部成立。
- 系统性 follow-up：沿用 Round 1 建议，新建非阻断 follow-up 任务「ProfileUpdateRequest 非空字段显式 null 校验统一收口（`profile_patch_reject_null_fields`）」，统一收口历史非空 PATCH 布尔字段的 `mode="before"` 拒绝边界（`task.py list` 当前无等价待办）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。已核对 `UserSettingsResponse`/`UserSettingsUpdateRequest`、`settings_router.py` 与 `ProfileRepository` 设置持久化键值（含同一时间戳下 `before_update` 语义及历史缺省回退），并以 `TestClient` 实测 `GET`/`PATCH /api/v1/settings` 默认值、持久化及 `StrictBool`/严格整数边界（含字符串布尔、小数、布尔伪装整数、越界值与未知键）均返回 422 `ErrorResponse`。
- AC-0002：TICK-VALID，re_verified。已核对 `IdleSleepSettingsSection.tsx`、`SettingsDialog.tsx`、`SettingsPage.tsx`、`SettingsSync.tsx` 与 `i18n.tsx`，确认开关禁用输入联动保留草稿与整数校验拦截，并重跑 `design:lint`（0 error / 0 warning）、`design:check`、`tsc -b --noEmit` 与前端全量 `npm test`（93 files, 796 passed）。
- AC-0003：TICK-VALID，re_verified。已核对 `ProfileModel.disable_idle_sleep`、`INSTANT_FIELDS`、`_refresh_runtime_revision_if_needed`、`StateSnapshot`/`StateChangeNotice`、`SupervisorStateCache` 跨 epoch/revision 围栏及 `ProfileUpdateRequest.reject_null_non_nullable_booleans` 修复，并以 `TestClient` 实测 `disable_idle_sleep=null` 返回 HTTP 422 且正常切换不生成配置快照或 `config_pending`。
- AC-0004：TICK-VALID，re_verified。已核对 `ProfileForm.tsx`、`DEFAULT_PROFILE_CREATE_VALUES`、`profile_field_diff.ts` 及 `ProfileCreateDialog`/`ProfileEditDialog`/`ConfigTab`/`SharedProfileBanners` 复用链路，确认高级设置折叠区选项与中英文说明完整、仅增量提交变更字段且无待应用重启提示。
- AC-0005：TICK-VALID，re_verified。已核对 `ProfileRepository._allow_idle_sleep_in_tx` 事务级策略围栏、`SupervisorCore._reconcile_stopped_intent`/`_send_wake_intent`、`SupervisorCore._resolved_idle_sleep_policy`、`_update_idle_sleep_timer` 重置逻辑及 `_maybe_teardown_idle_stream`/`sync_consumer_browser_state` 正交路径，并重跑 `tests/unit/test_t119_idle_sleep_behavior_and_contracts.py`、`tests/integration/test_t119_idle_sleep_settings_api.py` 等 14 个后端测试集（128 passed）。
- AC-0006：TICK-VALID，re_verified。已全局检索确认 `CBROWSER_IDLE_SLEEP*` 从编排、`.env.example`、`deploy.sh` 与 `runtime_tuning.py` 完全移除，核实 `0023_idle_sleep_controls.py` 前向迁移与规格/蓝图更新，并重跑全部协议/OpenAPI/字段分类/`check:api`/`generate_requirements.sh --check` 零漂移门禁与 128 条相关后端测试、796 条前端测试（`npm run build` 与 `CBROWSER_RUN_E2E=1` 真容器 E2E 已通过核查 `.scratch/gate_evidence/manifest.json` 及 `frontend_build.log`/`e2e.log` `run_id: 272a62658d5246d7b8f1cd46b703d93a` 确认通过）。

coverage = 6 / 6

verdict: PASS
