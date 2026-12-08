# Task review t0357（reviewer_focus: 通用）

- task：`t0357_desktop_first_run_engine_and_preview`
- spec：`docs/tasks/t0357_desktop_first_run_engine_and_preview/task.md`
- diff_anchor：`cab2932d8e281b9147163f6199ed8a621228242e`
- target：`git diff cab2932d8e281b9147163f6199ed8a621228242e`
- round：1
- reviewed_at：2026-12-09T03:43:54+08:00
    reviewed_scope: 06bf139011d3f973

## Findings

### t0357_gen_f0001 - `POST /preview` 异步截图返回后未复核环境存活与预览开关状态

- 严重度：minor
- 锚点：行为缺陷（异步采集耗时窗口内并发删除/停机/关闭预览时产生孤儿预览文件或返回 `422`）
- 位置：`src/backend/cbrowser/next_core/control_server.py:1631-1639`
- 问题：`POST /api/v1/profiles/{profile_id}/preview` 在 `await self.coordinator.capture_preview(pid)` 返回后直接执行 `self.snapshots.save_preview_png(pid, preview)` 与 `self.store.transition_runtime(pid, preview_captured_at=utc_now_iso())`。macOS 原生截图通过子进程线程异步执行，若等待期间并发触发了删除环境，会先写回孤儿 `storage/previews/<profile_id>.png` 再因 `store.profiles[pid]` 缺失抛出 `KeyError`（被外层转为 `422 validation_error`）；若等待期间并发停机或关闭了 `capture_preview`，仍会落盘并写入时间戳。
- 建议：在 `await self.coordinator.capture_preview(pid)` 返回后、写盘前重新读取 `self.store.profiles.get(pid)` 并校验仍存在、仍为 `running` 且 `prof.capture_preview` 为真，否则分别返回 `404 not_found` 或 `409` 错误码且不写文件与时间戳。

### t0357_gen_f0002 - `EnvironmentRowActions` 预览按钮判断与其它消费方未统一 fail-closed

- 严重度：minor
- 锚点：行为缺陷（部分 mock 或缺省字段时行操作与卡片/SSE 预览权限判断不一致）
- 位置：`src/frontend/src/features/profiles/EnvironmentTable.tsx:170`
- 问题：`EnvironmentRowActions` 使用 `row.profile.capture_preview !== false` 控制“采集预览”按钮展示，而 `src/frontend/src/features/profiles/EnvironmentCard.tsx:49` 与 `src/frontend/src/features/profiles/useProfilesQuery.ts:1171` 均采用 `capture_preview === true` 的 fail-closed 判断。虽然 OpenAPI `ProfileResponse.capture_preview` 为必填布尔字段，但若上层传入缺省字段对象，行操作区会渲染按钮而卡片与 SSE 均静默不生效。
- 建议：将 `src/frontend/src/features/profiles/EnvironmentTable.tsx:170` 统一为 `row.profile.capture_preview === true`。

## 结论

- 本轮新发现：2 条（0 critical，0 important，2 minor）
- 未进表的提示：
    - `CowSnapshotStore.create_restore_point` / `restore_from_point`（`src/backend/cbrowser/next_core/storage_cow.py:241-299`）仅快照 `profiles/` 与 `state_checkpoint.json` 而未快照 `previews/`；若创建恢复点后删除或重置环境再恢复，`preview_captured_at` 对应的 `.png` 可能已缺失，前端 `<img onError>` 会回落至灰色占位而不崩溃。
    - `GET /api/v1/profiles/{profile_id}/preview`（`src/backend/cbrowser/next_core/asgi_app.py:986`、`src/backend/cbrowser/next_core/control_server.py:1612`）在环境运行中仍先于 `prof.capture_preview` 检查调用实时截图（既有行为，本次仅在磁盘回落分支新增 `prof.capture_preview` 守卫）；OpenAPI 中 `GET /preview` 响应媒体类型仍声明为 `image/jpeg`（既有契约，实际返回 `image/png`）。
- 总体判断：首启引擎缓存自动下载/降级、预览持久化与 GUI 采集动作均已完整落地，OpenAPI/生成类型/设计检查/前后端回归与真实故障降级验证均通过；仅发现 2 条非阻断 `minor` 建议。
- 系统性 follow-up：无（已核对 `.repo_template/scripts/task.py list`，`t0351` 承担桌面真机 OMS GUI 全链路点击验收）。

### AC 复验方式

- AC-0001：TICK-VALID，trust_prior。已直接查证 `src/backend/cbrowser/next_core/cli.py:252-275,306-311`，独立重跑 `tests/unit/test_t0357_desktop_preview_engine.py`、`tests/unit/test_t0175_macos_engine_artifacts.py`、`tests/unit/test_t0349_desktop_runtime.py` 等 45 项后端用例，并实测 `cli serve --desktop` 在带禁用 `latest_version` 标记的临时 `engine-cache` 下仍开放 `/api/v1/health` 200 OK 且记录 `desktop engine cache unavailable (auto_update_marker_present)`；空缓存联网拉取真实 CloakBrowser 并首次启动 `macos` 环境的端到端实测依赖 `docs/tasks/t0357_desktop_first_run_engine_and_preview/evidence/verification.txt` 第 1 节 `AC1_AUTO_DOWNLOAD_OK` 证据。
- AC-0002：TICK-VALID，re_verified。已查证 `src/backend/cbrowser/next_core/control_server.py:1621-1642`、`src/backend/cbrowser/next_core/asgi_app.py:985-1003`、`src/frontend/src/features/profiles/EnvironmentTable.tsx:65-179`、`src/frontend/src/features/profiles/EnvironmentCard.tsx:46-79`、`src/frontend/src/features/profiles/EnvironmentListPage.tsx:342-347` 与 `src/frontend/src/features/profiles/useProfilesQuery.ts:541-553`，并重跑 `tests/unit/test_t0357_desktop_preview_engine.py`（鉴权/CSRF/停止态 `409`/无帧 `404`/禁用 `409`/PNG 返回与 `runtime_state` SSE）及前端 Vitest 82 项、API/SSE 32 项全部通过。
- AC-0003：TICK-VALID，re_verified。已查证 `src/backend/cbrowser/next_core/storage_cow.py:168-239`、`src/backend/cbrowser/next_core/state_store.py:759-769` 与 `src/backend/cbrowser/next_core/asgi_app.py:986-991`，并重跑 `tests/unit/test_t0357_desktop_preview_engine.py` 跨重启持久化/重置清理/删除清理用例及 `src/frontend/src/features/profiles/EnvironmentListPage.test.tsx` 重启后停止态卡片仍按持久化时间戳请求预览用例全部通过。

coverage = 2 / 3
建议合并前人工抽查 trust_prior 项

verdict: PASS

## Round 2 (2026-12-09T03:51:56+08:00)

reviewed_scope: cbebbbb8dd841315

### 前轮 finding 复核

- `t0357_gen_f0001`：已消除。已在 `src/backend/cbrowser/next_core/control_server.py:1622-1645` 通过 `_preview_guard` 在 `await self.coordinator.capture_preview(pid)` 返回前后均复核目标存在、运行态与 `capture_preview` 开关；`tests/unit/test_t0357_desktop_preview_engine.py:449-522` 的 `test_preview_capture_rechecks_state_after_async_capture` 覆盖采集中途停机（`409 profile_not_running`）与中途删除（`404 not_found`），且均不落盘也不写时间戳。
- `t0357_gen_f0002`：已消除。已在 `src/frontend/src/features/profiles/EnvironmentTable.tsx:170` 统一为 `row.profile.capture_preview === true` fail-closed 判断，与 `src/frontend/src/features/profiles/EnvironmentCard.tsx:49` 及 `src/frontend/src/features/profiles/useProfilesQuery.ts:1171` 保持一致。

### Findings

本轮零 finding（已核查 Round 2 增量改动并重跑前后端测试、类型检查与产物校验，未引入新缺陷或回归）。

### 结论

- 前轮 finding 复核：`t0357_gen_f0001` 已消除；`t0357_gen_f0002` 已消除。
- 本轮新发现：0 条
- 未进表的提示：沿用 Round 1 范围外提示（`CowSnapshotStore.create_restore_point` / `restore_from_point` 未快照 `previews/`；既有 `GET /preview` 在运行态未前置检查 `prof.capture_preview` 及 OpenAPI 媒体类型历史声明 `image/jpeg`），无新增提示。
- 总体判断：前轮 2 条 `minor` 已真实修复并补齐并发重检回归测试，本轮零新发现且复跑前后端相关测试、协议防漂移、设计 lint 与前端 dist 校验全部通过。
- 系统性 follow-up：无（已核对 `.repo_template/scripts/task.py list`，`t0351` 承担桌面真机 OMS GUI 全链路点击验收）。

### AC 复验方式

- AC-0001：TICK-VALID，trust_prior。Round 2 已复跑 `tests/unit/test_t0357_desktop_preview_engine.py`、`tests/unit/test_t0175_macos_engine_artifacts.py`、`tests/unit/test_t0349_desktop_runtime.py` 与 `tests/integration/test_t0349_desktop_cold_start.py` 全部通过（`cli.py` 未改动）；空缓存联网拉取真实 CloakBrowser 并首次启动 `macos` 环境的端到端实测仍依赖 `docs/tasks/t0357_desktop_first_run_engine_and_preview/evidence/verification.txt` 第 1 节 `AC1_AUTO_DOWNLOAD_OK` 证据。
- AC-0002：TICK-VALID，re_verified。Round 2 已直接查证 `src/backend/cbrowser/next_core/control_server.py:1621-1655` 与 `src/frontend/src/features/profiles/EnvironmentTable.tsx:170` 修复，重跑 `tests/unit/test_t0357_desktop_preview_engine.py` 与 `tests/unit/test_repo_hygiene.py`（`15 passed`）及 `npm --prefix src/frontend test -- src/features/profiles/EnvironmentListPage.test.tsx src/features/profiles/EnvironmentCard.preview.test.tsx src/features/profiles/useProfilesQuery.test.tsx`（`3 passed files, 80 passed tests` + `tsc` 通过）。
- AC-0003：TICK-VALID，re_verified。Round 2 已重跑 `tests/unit/test_t0357_desktop_preview_engine.py`（跨重启持久化、重置清理、删除清理与异步重检用例）及 `src/frontend/src/features/profiles/EnvironmentListPage.test.tsx`（重启后停止态卡片保留持久化预览地址）全部通过，并校验前端 `dist`、OpenAPI 类型与设计规范通过。

coverage = 2 / 3
建议合并前人工抽查 trust_prior 项

verdict: PASS
