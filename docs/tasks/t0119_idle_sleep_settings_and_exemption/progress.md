---
tid: "t0119"
slug: "idle_sleep_settings_and_exemption"
title: "空闲自动休眠全局开关与单环境免休眠设置"
kind: "entry"
created_at: "2026-12-03T15:11:53+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0119_idle_sleep_settings_and_exemption"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "5641ac3c3e2d1797c5481aeadfa9d7903714e0d2"
spec_source_sha: "5641ac3c3e2d1797c5481aeadfa9d7903714e0d2"
depends_on: ""
conflicts_with: ""
spec: "profile_management,release_deployment,runtime_lifecycle,ui_design_system"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- **全局策略单源接管（API ↔ Supervisor 隔离）**：`settings` 表新增键 `runtime.idle_sleep_enabled`（默认 `true`）、`runtime.idle_sleep_minutes`（默认 `15`，严格整数 `1..1440`）及单调修订 `runtime.idle_sleep_revision`，并由 `UserSettingsResponse` / `UserSettingsUpdateRequest`（`StrictBool` 与严格整数边界，`extra="forbid"` 返回 422 `ErrorResponse`）暴露至 `GET/PATCH /api/v1/settings`。内部协议 `StateSnapshot` 与 `StateChangeNotice` 携带 `idle_sleep: IdleSleepPolicy(enabled, minutes, revision)`，`SupervisorStateCache` 通过 `(api_epoch, revision)` 围栏防止迟到通知覆盖新策略并在跨 epoch 时作废重建，Supervisor 全程不直连 SQLite。
- **单环境免休眠即时生效（`INSTANT_FIELDS`）**：`profiles` 新增非空布尔列 `disable_idle_sleep`（默认 `false`），前向迁移 `0023_idle_sleep_controls.py`（`a11900230001`，`batch_alter_table(..., recreate="always")` 与 `server_default="0"`）保持与 `0016`/`0017` 及既有迁移黄金检查一致。`ProfileRepository` 将 `disable_idle_sleep` 归入 `INSTANT_FIELDS`（不创建 `ProfileConfigVersion`、不触发 `config_pending`），修改时同步递增对应 `ProfileRuntimeModel.state_revision` 并通过 `publish_profile_change` 推送包含最新 `disable_idle_sleep` 的 `StateChangeNotice`。
- **休眠计时重置与推流/降频正交**：`SupervisorCore` 移除对已退役环境变量 `CBROWSER_IDLE_SLEEP` 与 `CBROWSER_IDLE_SLEEP_THRESHOLD` 的读取（默认阈值常量保留 900s 兜底，运行时以缓存 `IdleSleepPolicy` 为准）。全局禁用、单环境 `disable_idle_sleep=True` 或手动停止优先期间清空 `_idle_since` 空闲计时器（恢复受管后从零重新计时），`maybe_idle_sleep` 在发停机请求前再次核查当前策略与 `intent_generation`；同时 `_stream_idle_since`（30s 推流回收）与 `sync_consumer_browser_state`（后台 CPU 降频）保持完全独立路径。
- **部署退役与契约重建**：从 `.env.example`、`compose.yaml`、`scripts/deploy.sh` 与 `cbrowser/shared/runtime_tuning.py` 删除 `CBROWSER_IDLE_SLEEP` 与 `CBROWSER_IDLE_SLEEP_THRESHOLD`，重写对应 `test_t118_deployment_contract.py` / `test_t027_release_controller.py` / `test_t074_settings_api.py` 失效旧断言；重新导出 `schemas/openapi/cbrowser_v1.json`、`cbrowser_internal.json`、`schemas/runtime/state_protocol.json`、`profile_field_classification.ts` 与 `cbrowser_v1.d.ts`。
- **前端界面与共享组件**：新增 `IdleSleepSettingsSection.tsx` 由 `SettingsDialog` 与 `SettingsPage` 共同复用（纯语义 token、中文/英文词典同步、禁用联动保留原值、`SettingsSync` 回写 query 缓存）；`ProfileForm.tsx` 高级折叠区增加「不要自动休眠」复选框及清晰说明，并更新全部受 `ProfileResponse` 新字段约束的前端测试夹具。
- **真容器 E2E 升级**：从 `tests/e2e/test_t113_lifecycle_e2e.py` 移除 `CBROWSER_IDLE_SLEEP*` 覆盖，在 `test_t113_ac005_ac008_idle_sleep_and_automation_wake_e2e` 与 `tests/e2e/test_t117_media_topology_recovery_e2e.py` 中改为通过 `PATCH /api/v1/settings` 设置 `idle_sleep_minutes=1` 并适配 60 秒生产最小阈值轮询超时；新增 `test_t119_idle_sleep_settings_and_profile_exemption_e2e` 验证内置前端设置持久化、在跑环境切换 `disable_idle_sleep=true` 免休眠且仍独立回收推流容器。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-12-03T16:25:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0119_code_f0001|important|已修|为非空布尔更新字段增加 `mode="before"` null 校验并返回 HTTP 422|`src/backend/cbrowser/domain/models.py:674`, `tests/integration/test_t119_idle_sleep_settings_api.py:292`|
|t0119_code_f0002|important|已修|新增 DB `idle_sleep` 事务门禁与 Supervisor stopped-intent 对账机制|`src/backend/cbrowser/adapters/database/repository.py:1482-1575`, `src/backend/cbrowser/supervisor/core.py:2953-3020`, `tests/integration/test_t119_idle_sleep_settings_api.py:326`|
|t0119_code_f0003|minor|已修|拆分 repository 与 supervisor 长函数及嵌套逻辑并补充 `INSTANT_FIELDS` 注释|`src/backend/cbrowser/adapters/database/repository.py:860-935`, `src/backend/cbrowser/supervisor/core.py:3125-3270,4591-4665`|
|t0119_test_f0001|important|已修|重建 Docker 镜像并在 E2E 中使免休眠容器在 Stream 回收后真空闲超 60s 再恢复推流|`tests/e2e/test_t113_lifecycle_e2e.py`, `.scratch/gate_evidence/manifest.json`|
|t0119_test_f0002|important|已修|改用 UDS adapter 边界验证真实后台降频、断流恢复与跨 epoch 并发同步|`tests/unit/test_t119_idle_sleep_behavior_and_contracts.py`|
|t0119_test_f0003|important|已修|补全设置表单重开回显、QueryClient 重载、校验边界与 `SettingsPage` 真实渲染保存测试|`src/frontend/src/features/settings/IdleSleepSettings.test.tsx:59-175`, `src/frontend/src/features/settings/SettingsPage.test.tsx:298`|
|t0119_test_f0004|important|已修|覆盖折叠高级设置展开、创建/编辑/重开回显及运行中无待生效横幅行为|`src/frontend/src/features/profiles/ProfileForm.test.tsx:251`, `src/frontend/src/features/profiles/ProfileCreateDialog.test.tsx:410`, `src/frontend/src/features/profiles/ProfileEditDialog.test.tsx:198`, `src/frontend/src/features/profiles/ConfigTab.test.tsx:347`|
|t0119_test_f0005|minor|已修|补充阈值上调延后与取消免休眠后的精细时钟边界测试|`tests/unit/test_t119_idle_sleep_behavior_and_contracts.py`|
|t0119_test_f0006|minor|已修|补全 GET 回滚一致性、跨源 403、创建勾选及 `SettingsPage` mock 完整覆盖|`tests/integration/test_t119_idle_sleep_settings_api.py`, `src/frontend/src/features/settings/IdleSleepSettings.test.tsx`, `src/frontend/src/features/settings/SettingsPage.test.tsx`, `tests/unit/test_t119_idle_sleep_behavior_and_contracts.py`|

### Round 2 (2026-12-03T17:36:30+08:00)

Round 2 零 finding

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`CBROWSER_RUN_E2E=1 bash scripts/run_gates.sh` 11 个门禁套件全部通过（`run_id: 272a62658d5246d7b8f1cd46b703d93a`）：`protocol_drift_check` / `requirements_check` / `design_lint` / `design_check` / `frontend_build` / `image_packages` 均退出 0；`contract` 393 passed, 1 skipped；`unit` 2576+85 passed, 13 skipped；`integration` 243+4 passed, 18 skipped；`frontend_test` 93 files, 796 passed；`test_t056_migrations.py` + `test_t066_restore_point.py` 31 passed
- 黑盒：`CBROWSER_RUN_E2E=1` 下真容器栈 E2E（含重建后 7 个运行镜像与 `test_t119_idle_sleep_settings_and_profile_exemption_e2e`）：Phase A 45 passed, 2 skipped（`CBROWSER_T029_PROBE_E2E=1` 条件门控用例）；Phase B serial 69 passed（合计 114 passed, 2 skipped）
- review：Round 1 code(2 important, 1 minor)/test(4 important, 2 minor) 均已修复；Round 2 独立代码审查 [`review_code.md`](review_code.md) PASS（0 finding，AC 6/6 `TICK-VALID`），独立测试审查 [`review_test.md`](review_test.md) PASS（0 finding，AC 6/6 `TICK-VALID`）；`reviewed_scope: 97de8a16859c0bb8`
- AC 判定：见 `task.md` 行内打勾（AC-001 ~ AC-006 均已复核）

### 结果摘要

- 完成空闲自动休眠全局开关与阈值持久化配置（`idle_sleep_enabled` 默认开启、`idle_sleep_minutes` 整数 `1..1440` 默认 15）、旧部署环境变量退役及单环境 `disable_idle_sleep` 即时免休眠控制，确保免休眠期间 30 秒 Stream 回收与后台 CPU 降频独立生效且数据库/Supervisor 具备并发唤醒防错睡门禁。注：Round 1 代码审查提及的旧布尔字段 `null` 校验扩展属于超出 `t119` 范围的候选后续改进。

### 长期文档闭环

- `specs_index`: 已在 [`runtime_lifecycle.md`](../../specs/runtime_lifecycle.md)、[`profile_management.md`](../../specs/profile_management.md)、[`release_deployment.md`](../../specs/release_deployment.md)、[`ui_design_system.md`](../../specs/ui_design_system.md) front matter `tasks` 中登记 `t119`，并同步更新 [`architecture.md`](../../blueprint/architecture.md)、[`domain.md`](../../blueprint/domain.md)、[`testing.md`](../../blueprint/testing.md)。
