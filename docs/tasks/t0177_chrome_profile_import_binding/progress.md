---
tid: "t0177"
slug: "chrome_profile_import_binding"
title: "控制面 Chrome 导入作业引擎、来源绑定与回滚隔离"
kind: "entry"
created_at: "2026-11-05T16:02:37+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0177_chrome_profile_import_binding"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "274b3bc108f619edba1c3cd21e6074b61542346d"
spec_source_sha: "54c01c8846bc1d45421914bffe27d9276835fa85"
depends_on: ""
conflicts_with: "t0175"
spec: "chrome_data_import"
note: "拆解后切片 1：控制面导入包校验、staging 原子切换与回滚、运行态围栏、来源绑定与一次性导入令牌"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：不办

- 暂搁：用户明确指定暂搁（pending parked），暂不实施；立项时再评估

- 迁移来源：原 p043

- 2026-12-08T13:44:06+08:00 | revived: parked -> draft; note=用户 2026-12-08 要求立项：导入 Chrome 数据，支持新建环境或写入指定环境

- 2026-12-08T13:45:32+08:00 | promoted: draft -> todo (review_level=full)

- 2026-12-08 | 实施：新增 `next_core/chrome_import.py`（版本化 NDJSON ImportBundle 校验、`ImportJob` 状态机、幂等、按环境围栏、staging 原子切换与恢复点回滚、逐类型报告、一次性导入令牌、离线 Cookie/Bookmarks/History/Login Data/Preferences 写入、受控 CDP 注入器）。

- 2026-12-08 | 实施：`state_store.py` 增加 `ImportSourceBinding` 持久记录与 WAL/checkpoint 兼容（`data.get(...)`）；`control_server.py` 接入导入/令牌/绑定端点并在导入提交前强制回环 + 管理员/令牌鉴权；`asgi_app.py` 增加分块直写临时文件的流式上传；`sandbox_zygote.py` 暴露生命周期锁供导入与启停/删除/reset 共用。

- 2026-12-08 | 决策：`existing` 目标先取全局写时复制恢复点，离线数据写入目标目录的 staging 克隆后原子换入，任一阶段/注入失败经 `restore_from_point` + checkpoint 回滚；`new` 失败删除记录与目录。CDP 注入默认实现走受控 `start_profile` + `open_cdp_tunnel`，结束 `Browser.close` 后 `stop_profile` 回 `stopped`。

- 2026-12-08 | 决策：Linux 目标 `Login Data` 用 `openssl` CLI 以 `peanuts`/1 轮 PBKDF2 + AES-128-CBC 生成 `v10`，不新增 Python 加密依赖；macOS Keychain 绑定目标对该类型报 `unsupported_type`，不伪造密文。

- 2026-12-08 | 决策：未修改 `schemas/openapi/cbrowser_v1.json` 与前端生成类型。本 worktree 无 `node_modules`，无法执行 `generate:api`/`check:api`；导入 API 作为控制面内部契约先落地，前端入口与类型由 `t0353` 接入。

- 2026-12-08 | Round 1 修复：`chrome_import.py` 拆分为 bundle / offline / cdp / engine 四模块；导入期间不再持有 Profile 生命周期锁，改用持久围栏位 + `start_profile_for_import`/`stop_profile_for_import` 绕过外部启停拒绝；CDP `_send` 解包 `{"event":"cdp_message","data":...}` 并校验 `success`/`exceptionDetails`；`existing` 回滚只还原目标目录（`previous_profile`），不再全量恢复 profiles/状态；staging 改用 `physical_copy_tree` 真拷贝；容器可达性改为 Host 回环 + 鉴权，peer 校验仅在 `CBROWSER_BIND_ADDR` 回环时启用；幂等键与结果持久化到 `AuthoritativeStateStore`；spool/离线写入/快照下沉 `asyncio.to_thread`；新库 `History`/`Login Data` 写 `meta.version=0` 交引擎迁移；令牌提交前原子消费且仅提交端点可用；路由拆分。

- 2026-12-08 | Round 2 修复：CDP 注入改为 Cookie 走 browser 级 `Storage.setCookies`、localStorage/IndexedDB 先 `Target.attachToTarget` 取 page session 并导航到 origin 后用 `Runtime.evaluate`；`History` 新库直接写完整 v70 schema 并标记 `meta.version=70`（本地 Chrome 实测行保留）；导入面拆出专用监听端口 `CBROWSER_IMPORT_PORT`（默认 56662，仅发布宿主回环），导入路由校验 `scope["server"]` 本地端口、缺失/非回环 Host 一律拒绝，`CBROWSER_BIND_ADDR` 传入容器；fence 注册与目标复验移入 profile 生命周期锁，删除/reset worker 在锁内复查 fence；`previous is None` 回滚删除残留目录；幂等记录加 writer epoch，崩溃残留返回 `job_interrupted`；staging 前做磁盘余量预检。

## Review 处置

### Round 1

|finding_id|status|处理|
|---|---|---|
|t0177_code_f0001|已修|移除跨注入的生命周期锁持有；新增持久围栏位与 `start_profile_for_import`/`stop_profile_for_import`；外部 start/stop/delete/reset 在导入期间被拒绝。新增 `test_real_injector_existing_import_completes_without_lock_deadlock`、`test_external_start_and_stop_are_rejected_while_import_fenced`、`test_delete_and_reset_rejected_while_import_fenced`。|
|t0177_code_f0002|已修|`_send` 解包 `cdp_message` 信封并解析 `data`，`cdp_closed` 映射 `ImportAbort`。新增 `test_cdp_send_unwraps_genuine_envelope_and_maps_closed` 与真实注入器路径测试。|
|t0177_code_f0003|已修|`existing` 回滚仅用 `previous_profile` 还原目标目录，不再 `restore_from_point`/`load_checkpoint_bytes`。新增 `test_rollback_restores_only_target_and_preserves_unrelated_changes`。|
|t0177_code_f0004|已修|staging 改用 `storage_cow.physical_copy_tree` 真拷贝。新增 `test_staging_uses_fresh_inodes_even_without_clonefile`。|
|t0177_code_f0005|已修|回环围栏改为 Host/Origin + 鉴权；peer 校验仅在 `CBROWSER_BIND_ADDR` 为回环时启用。新增容器拓扑集成测试 `test_container_topology_host_guard_and_peer_modes`。|
|t0177_code_f0006|已修|校验 `Network.setCookie.success` 与 `Runtime.evaluate.exceptionDetails`；IndexedDB keyPath 取自记录或 `id`，否则 `unsupported_type`。新增 `test_cdp_result_failures_are_counted_not_reported_complete`。|
|t0177_code_f0007|已修|幂等键/请求指纹/结果持久化到 `AuthoritativeStateStore`（WAL/checkpoint，保留上限 200），指纹不符返回 `idempotency_key_conflict`。新增 `test_idempotency_survives_store_restart_and_rejects_fingerprint_mismatch`。|
|t0177_code_f0008|已修|spool、离线写入、快照复制下沉 `asyncio.to_thread`，spool 每类型单句柄。新增 `test_event_loop_ticks_while_large_import_runs`。|
|t0177_code_f0009|已修|新库 `History`/`Login Data` 声明 `meta.version=0` 交引擎迁移；已存在库只按现有表写入，缺表按 `unsupported_type` 跳过，不再伪造当前版本。新增 `test_fresh_history_and_login_db_are_migration_ready`。|
|t0177_code_f0010|已修|离线写入逐条捕获 `RecordError/ValueError/TypeError` 并计数。新增 `test_type_coercion_failure_is_counted_not_whole_job_abort`。|
|t0177_code_f0011|已修|令牌在 `create_job` 前原子消费，且仅提交端点接受令牌。新增 `test_csrf_negative_and_token_scope`（含并发重放）。|
|t0177_code_f0012|已修|`_handle_import_routes` 拆为 token/job/binding 路由与 `_import_guard`，删除不可达分支。|
|t0177_test_f0001|已修|新增回滚隔离测试，断言目标目录字节一致、bundle 写入的 History/Preferences/Login Data 不存在、无关环境与设置保留。|
|t0177_test_f0002|已修|新增 `CoordinatorCdpInjector` 假 bridge 测试（信封、setCookie/evaluate 失败、keyPath）。|
|t0177_test_f0003|已修|新增导入期间 start/stop/delete/reset 拒绝测试。|
|t0177_test_f0004|已修|新增 `binding_policy=create` 与导入后 `type_counts`/`last_imported_at` 断言。|
|t0177_test_f0005|已修|existing 用例预置历史行并断言追加、Login Data 行存在。|
|t0177_test_f0006|已修|脱敏测试加入 `caplog`；集成测试断言 Artifact catalog 为空；报告/checkpoint/WAL 扫描保留。|
|t0177_test_f0007|已修|新增有效会话缺 CSRF 的 403 用例。|

### Round 2

|finding_id|status|处理|
|---|---|---|
|t0177_code_f0013|已修|Cookie 改用 browser 级 `Storage.setCookies`；localStorage/IndexedDB 先 `Target.createTarget`/`Target.attachToTarget` 取 page session，`Page.navigate` 到 origin 并轮询 `document.readyState` 后 `Runtime.evaluate`；无可用 page target 时按失败/`unsupported_type` 计数。新增 `test_cdp_page_session_routing_uses_storage_set_cookies`、`test_cookies_only_existing_import_completes_with_strict_bridge`（严格 bridge 对无 session 的 page 级命令返回 -32601）。|
|t0177_code_f0014|已修|`History` 新库写完整 v70 schema（`urls`/`visits`/`visit_source`/`keyword_search_terms`/`segments`/`downloads*` 等）并标记 `meta.version=70`，同时写入 `urls`+`visits`+`visit_source`。新增环境门控 `test_generated_history_survives_real_chrome_startup`（本地 Chrome 实测 `urls`/`visits` 保留；无二进制时显式 skip）。|
|t0177_code_f0015|已修|新增专用导入监听端口（`CBROWSER_IMPORT_PORT`，默认 56662）；`compose.core.yaml` 只以 `127.0.0.1:${CBROWSER_IMPORT_PORT}:${CBROWSER_IMPORT_PORT}` 发布，并把 `CBROWSER_BIND_ADDR` 传入容器；导入路由校验本地端口、缺失/非回环 Host 拒绝，回环 bind 时额外校验 peer。新增 `test_import_listener_port_and_missing_host_rejected`（主端口 403、缺 Host 403、LAN Host 403、回环 bind + 非回环 peer 403）。|
|t0177_code_f0016|已修|fence 注册与 `_require_existing_target` 复验移入 `profile_lifecycle_lock`，`start_profile`/`stop_profile`/`apply_config_and_restart` 在锁内判定 fence；批量删除 worker 在锁内复查 fence 并置 `postponed`，`DELETE_PROFILE` intent 与 reset 同样在锁内复查。新增 `test_start_landing_between_check_and_swap_aborts_import`。|
|t0177_code_f0017|已修|`_rollback_existing` 在 `previous is None` 时删除本次 swap 产生的目标目录。新增 `test_failed_import_without_prior_dir_leaves_no_residue`。|
|t0177_code_f0018|已修|`ImportIdempotencyRecord` 增加 `writer_epoch`；重放时 RUNNING 记录若 writer epoch 不符或本进程无在飞作业则返回并持久化 `job_interrupted`，回填统一走 `_remember_job` 上限裁剪。新增 `test_crashed_running_idempotency_record_returns_job_interrupted`。|
|t0177_code_f0019|已修|`_prepare_stage` 在物理复制前按 `directory_logical_bytes(target_dir)` 调 `preflight_disk_headroom`，不足映射 `disk_full`。新增 `test_disk_headroom_preflight_fails_before_staging`。|

### Round 3

|finding_id|status|fix_ref|处理|
|---|---|---|---|
|t0177_test_f0010|已修||重写 `test_generated_history_survives_real_chrome_startup`：固定端口 `--headless=new` 启动真实 Chrome，轮询 `/json/version` DevTools 握手证明引擎启动，断言引擎生成 `Local State`/`Default/Preferences`，再读回 `meta.version=70`/`urls`/`visits` 保留；`_find_chrome_binary` 替换为 `/usr/bin/true` 时无 DevTools 端点、测试失败（已实测），不再是自证。macOS Chrome 158 收尾看门狗可能 rc=2，故以 DevTools 握手 + 副作用而非返回码判定；无 Chrome 时显式 skip，且注明不作为 CloakBrowser 145/146 证据（归 `t0353`）。|
|t0177_code_f0020|已修||导入控制面拆分：仅 `POST /api/v1/import-jobs` 包提交走专用导入端口 + 回环 Host + 管理员/令牌；`POST /api/v1/import-tokens`、作业列表/详情、取消、绑定列表/详情/解绑改为主管理同源 API（管理员会话 + 写操作 CSRF/Origin），无需 CORS。修复绑定列表路由长度判定（`/api/v1/import-bindings` 可达）。新增集成测试 `test_admin_import_control_plane_lives_on_main_origin`；spec 4.1、architecture 4.5、`DOCKER_DEPLOYMENT.md` 3.5 明确“宿主原生导出器（`t0352`）提交包、浏览器前端（`t0353`）只签发令牌/查看作业与绑定、浏览器直接 POST 包不在范围”，并登记 `t0353` 依赖。|
|t0177_code_f0021|已修||删除导入端点的 peer IP 回环校验与 `peer_loopback_required()`；可达性改由仅发布宿主 `127.0.0.1` 的导入端口 + 强制回环 Host 保证。`compose.core.yaml` 不再向容器注入 `CBROWSER_BIND_ADDR`，主入口收回 `127.0.0.1` 不再使导入 403。原“回环 bind + 非回环 peer 403”用例改为断言非回环 peer + 回环 Host + 导入端口返回 201，并新增 compose 仅回环发布断言。|
|t0177_code_f0022|已修||在 `docs/specs/chrome_data_import.md` 数据矩阵与代码注释明确：无过期时间的会话 Cookie 仅当前会话可用，Chrome 重启后按引擎语义丢弃；报告按导入计数，不承诺跨重启保留。|
|t0177_code_f0023|已修||`_cookie_param` 区分 host-key 前缀：无前导点写 `url`（host-only，不扩展到子域），有前导点写 `domain`；并带 `sourceScheme`/`sourcePort`。新增 `test_cookie_param_preserves_host_only_scope`。|
|t0177_code_f0024|已修||`_serve_dual` 为每个听众包装运行器，捕获 uvicorn 的 `SystemExit`/异常，任一听众启动失败时停止对端并返回非 0；`main` 透传退出码。新增 `test_serve_dual_returns_nonzero_when_a_listener_fails`（失败返回 1、正常返回 0）。|
|t0177_code_f0025|已修||`DOCKER_DEPLOYMENT.md` 环境变量表补 `CBROWSER_IMPORT_PORT`（默认 56662，仅发布 `127.0.0.1`），并新增 3.5 导入接入说明。|
|t0177_test_f0008|遗留|t0354|旧回滚测试 `test_failure_injection_rolls_back_existing_profile` / `test_cancel_during_injection...` 仍弱（minor，不阻断）；AC-0004 由有区分力的新回滚测试覆盖；加固转入 `t0354`。|
|t0177_test_f0009|遗留|t0354|写入中断、损坏快照、malformed NDJSON 的失败注入仍缺用例（minor）；磁盘满与无旧目录残留已覆盖；补齐转入 `t0354`。|

### Round 4

|finding_id|status|fix_ref|处理|
|---|---|---|---|
|t0177_code_f0026|遗留|t0354|`Storage.setCookies` 返回 `{}` 的静默拒绝 Cookie 仍计 `imported`（Chrome 158 实测 `SameSite=None` + 非安全上下文等；minor，不阻断）。按 host 读回核对与计数修正转入 `t0354`。|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：AC-0001..AC-0007 控制面行为已实现并由单元/集成测试覆盖；真实引擎跨重启可读性由 `t0353` 端到端覆盖
- 测试：`pytest tests/unit -q -k t0177` => 38 passed；`pytest tests/integration -q -k t0177` => 10 passed；全量 `tests/unit` 670 passed / 34 subtests，`tests/integration` 21 passed，contract 408 passed / 1 skipped
- 黑盒：未执行 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh`（需 Docker + 真实引擎，本 worktree 无引擎二进制）；容器拓扑回环、流式大包、鉴权、回滚、取消与真实注入器链路已由集成/单元测试覆盖；本机真实 Chrome 158 启动验证了 History v70 迁移保留行，真实 CloakBrowser 145/146 端到端仍归 `t0353`
- review：Round 1/2/3 均 FAIL 并逐条修复；Round 4 代码与测试复审均 PASS（coverage 7/7，`reviewed_scope: d56697e89740a6ca`）；minor 遗留 f0026/f0008/f0009 转 `t0354`
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 已交付控制面 Chrome 导入作业引擎、来源绑定与一次性回环导入令牌；实现 staging 真拷贝原子切换、profile 级回滚、持久幂等、运行态围栏、逐类型报告与稳定原因码；Round 1 的锁重入/CDP 信封与 Round 2 的 CDP 路由/History 迁移/回环端口/fence 时序缺陷已修复。
- 遗留：真实 CloakBrowser 145/146 引擎跨重启 Cookie/localStorage/IndexedDB/Login Data 可读性未在本 worktree 验证（由 `t0353` 覆盖）；History 已按 Chrome 158 v70 schema 实测，目标 145/146 的 schema 版本仍需固定镜像黑盒确认；OpenAPI/前端类型未更新（无 `node_modules`，前端入口归 `t0353`）；macOS Keychain 目标密码导入按类型 `unsupported_type` 跳过。

### 长期文档闭环

- specs_index: `docs/specs/chrome_data_import.md` front matter 已含 `t0177`，无需修改。
- blueprint：`docs/blueprint/domain.md` 增加 `ImportSourceBinding`/`ImportJob`/`ImportBundle`；`docs/blueprint/architecture.md` 增加导入信任边界与回环围栏。
