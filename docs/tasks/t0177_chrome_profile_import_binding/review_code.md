# Task review t0177（reviewer_focus: 代码）

- task：`t0177_chrome_profile_import_binding`
- spec：`docs/specs/chrome_data_import.md`
- diff_anchor：`274b3bc108f619edba1c3cd21e6074b61542346d`
- target：`git diff 274b3bc108f619edba1c3cd21e6074b61542346d`
- round：1
- reviewed_at：2026-12-08T17:26:51+08:00

## Findings

### t0177_code_f0001 - 导入作业持有 Profile 生命周期锁，注入器再取同一把锁导致死锁

- 严重度：critical
- 锚点：AC-0003 / AC-0004（`existing` 目标的 Cookie、localStorage、IndexedDB 全类型导入永久挂起；围栏锁与作业永不释放）
- 位置：`src/backend/cbrowser/next_core/chrome_import.py:1185-1212`（`async with lock` 包住 `_spool_and_apply`）、`chrome_import.py:847-857`、`chrome_import.py:939-949`、`src/backend/cbrowser/next_core/sandbox_zygote.py:340-347`、`sandbox_zygote.py:455-457`
- 问题：`create_job` 先取 `coordinator.profile_lifecycle_lock(pid)`，在锁内 `await self._spool_and_apply(...)`；`_spool_and_apply` 又调用 `CoordinatorCdpInjector.apply` → `coordinator.start_profile(pid)`，而 `start_profile` 内部再次 `async with self._profile_lock(profile_id)`。`profile_lifecycle_lock` 与 `_profile_lock` 返回同一 `asyncio.Lock` 实例（`sandbox_zygote.py:340-345`），`asyncio.Lock` 不可重入，事件循环内同任务二次 acquire 永久挂起。`_close_browser` 里的 `stop_profile` 同理。已复现：用默认注入器（`CoordinatorCdpInjector`）对 `existing` 目标导入含 `cookies`/`local_storage` 的包，`create_job` 4 秒内不返回。后果是 ASGI 请求永不响应、该环境的 start/stop/delete/reset 全部阻塞，且因为没有任何超时，进程侧线程/任务永久泄漏。
- 建议：不要在注入期间持有生命周期锁；用「加锁切换 staging + 释放锁 → 注入 → 重新加锁收尾」的两段式，或改成让注入器走 `_start_profile_unlocked`/显式的注入专用入口并单独用作业级围栏位（`_fences`）与启停互斥，避免同锁重入。

### t0177_code_f0002 - CDP 桥消息信封未解包，注入命令永远等不到回复

- 严重度：critical
- 锚点：AC-0003 / AC-0006（localStorage、IndexedDB、existing 目标 Cookie 全部注入失败并被计为超时/失败；报告与实际数据不符）
- 位置：`src/backend/cbrowser/next_core/chrome_import.py:887-900`
- 问题：`_send` 从 `bridge.incoming` 取到的元素是后端统一信封 `{"event": "cdp_message", "data": "<原始 CDP JSON>"}` / `{"event": "cdp_closed"}`（见 `sandbox_zygote.py:38` 的 `CdpBackendBridge`、`docker_backend.py:614-647`、`host_macos_backend.py:587-600`、`guest_daemon.py:1124`，ASGI 侧的消费者 `asgi_app.py:615-620` 也是先判 `event == "cdp_message"` 再 `json.loads(data)`）。`_send` 直接 `event.get("id")`，信封里没有 `id`，因此永远不匹配，只能等到 `asyncio.wait_for` 超时抛 `TimeoutError`（非 `ImportAbort`，逐条 `except ImportAbort` 也接不住）。已复现：把后端信封原样放入 `incoming`，`_send` 必然 `TimeoutError`。
- 建议：`_send` 先按信封协议取 `event["data"]` 再 `json.loads`，`event == "cdp_closed"` 映射为 `ImportAbort`；同时给 `_send` 补一条自动化测试，喂真实信封形状而不是裸 `{"id": ...}`。

### t0177_code_f0003 - `existing` 回滚恢复全量状态与整棵 profiles 树，抹掉无关并发改动

- 严重度：important
- 锚点：AC-0004（「`existing` 回滚到导入前完整状态」被扩大成回滚整个集群；并发的新建/启动/停止/代理/设置改动被静默回退）
- 位置：`src/backend/cbrowser/next_core/chrome_import.py:1669-1672`、`src/backend/cbrowser/next_core/storage_cow.py:227-241`、`src/backend/cbrowser/next_core/state_store.py:277-338`
- 问题：`_rollback` 调 `snapshots.restore_from_point(...)`，其实现把 `profiles_dir` 整体替换成快照里的整棵 `profiles`（所有环境，不只是本次目标），随后 `store.load_checkpoint_bytes(...)` 用快照 checkpoint 覆盖 `settings/groups/proxies/profiles/automation_tokens/import_bindings` 全量内存状态并 `write_checkpoint()` 清空 WAL。围栏只按 `pid` 粒度（`chrome_import.py:1180-1183`），导入窗口内其他环境的新建/删除/启停、代理与设置变更、新签发的自动化令牌都会在失败回滚时被吞掉；被其他任务启动的容器仍在运行而状态回到 `stopped`，状态与运行态不一致。另外 `_require_existing_target` 在取锁前校验，若期间目标被 delete，回滚会把已删除环境「复活」。测试 `test_failure_injection_rolls_back_existing_profile` 只有单环境、无并发，覆盖不到该语义。
- 建议：回滚只作用于目标环境（保留 `_swap_into_place` 的 `previous_profile` 树并以它做恢复，或由 `CowSnapshotStore` 提供按 profile 粒度的 `restore_profile_state(snapshot_id, pid)`），状态侧只回滚该 profile 记录/绑定，不要 `load_checkpoint_bytes` 全量覆盖。

### t0177_code_f0004 - 非 APFS（容器/Linux）下 staging 与恢复点共享硬链接 inode，`existing` 回滚取不回导入前数据

- 严重度：important
- 锚点：AC-0004（`existing` 任一阶段失败必须完整还原；容器模式是主要部署形态）
- 位置：`src/backend/cbrowser/next_core/chrome_import.py:1529-1538`、`src/backend/cbrowser/next_core/storage_cow.py:94-117`
- 问题：`_prepare_stage` 用 `cow_clone_tree(target_dir, stage)` 复制目标；`cow_clone_tree` 在无 `clonefile` 的平台（Linux 容器）回退到 `os.link` 硬链接。于是 `profiles/<pid>`、恢复点快照里的 `profiles/<pid>`、`stage/` 三处是同一批 inode；`write_cookies_offline`/`write_history_offline`/`write_passwords_offline`/`write_preferences_offline` 对 `stage` 内 SQLite/JSON 的原地写会同时改到恢复点快照与线上目录。结果：恢复点在创建后即被污染，失败回滚还原的是「导入后」数据；崩溃在 apply 与 swap 之间时线上目录已被部分写入。`os.replace(stage, target_dir)` 在硬链接模式下属名义上的原子切换，磁盘内容并未隔离。
- 建议：staging 使用真正的物理拷贝/独立目录（`shutil.copy2` 或先 `cp --reflink` 失败即降级真拷贝），或对 SQLite 先拷贝到新建 inode 再写；补一个强制非 clonefile 分支（monkeypatch `_DARWIN_CLONEFILE=None`）的回滚测试。

### t0177_code_f0005 - 回环 peer-IP 判定在 `ports:` 发布的容器部署下恒为假，导入端点不可达

- 严重度：important
- 锚点：AC-0001/AC-0007 组合（功能在默认容器部署无法使用；AC-0007 只要求拦截非回环，不要求连本机也拦死）
- 位置：`src/backend/cbrowser/next_core/asgi_app.py:1065-1075`、`src/backend/cbrowser/next_core/control_server.py:1042-1046`、`compose.core.yaml:37-41`
- 问题：端点强制 `scope["client"][0]` is loopback。`cbrowser-core` 以 `ports: "${CBROWSER_BIND_ADDR:-0.0.0.0}:${CBROWSER_HTTPS_PORT}:56661→8080"` 发布，宿主机（即使是 `127.0.0.1:56661`）经 docker-proxy/DNAT 进容器后源地址是网桥网关（如 `172.17.0.1`），不是 `127.0.0.1`；局域网来源同理。因此容器模式下所有 `/api/v1/import-*` 一律 403，而集成测试把 `client=("127.0.0.1", 54321)` 直接塞进 scope（`tests/integration/test_t0177_chrome_import_api.py:74`），无法暴露该问题。项目既有回环围栏（`cdp_automation.is_loopback_host_header`）只校验 Host，不校验 peer。
- 建议：与 `t0348` 的监听契约对齐——默认用 Host 头回环围栏 + 管理员会话/一次性令牌，peer 校验仅在 `CBROWSER_BIND_ADDR` 为回环时启用；并在容器拓扑下补一条黑盒验证（或明确写入 spec 的「仅 macOS 桌面模式可导入」限制）。

### t0177_code_f0006 - 注入结果未校验 `success`/`exceptionDetails`，报告 `imported` 虚高、整体态可能假 `complete`

- 严重度：important
- 锚点：AC-0006（逐类型 `imported`/`skipped`/`failed` 与 `complete`/`partial`/`failed` 必须准确）
- 位置：`src/backend/cbrowser/next_core/chrome_import.py:881-900`、`chrome_import.py:927-935`
- 问题：CDP 的失败不一定体现为 `error`：`Network.setCookie` 被拒时返回 `{"success": false}`，`Runtime.evaluate({awaitPromise: true})` 中 Promise reject 时结果里是 `exceptionDetails`。`_send` 只在 `"error" in event` 时抛，`_inject_cookies`/`_inject_indexed_db` 拿到结果即 `outcome.ok()`，于是「没写进去」被记为 `imported`，整体态仍可为 `complete`。IndexedDB 脚本在没有 `id` 字段/`keyPath` 不匹配时必然 reject（`chrome_import.py:959-974` 固定 `keyPath: 'id'`），也会被计成功。
- 建议：`_send` 返回结果后按方法断言（`setCookie` 检查 `success`；`Runtime.evaluate` 检查 `exceptionDetails`，非空即 `RecordError`/计数 `failed`），并把脚本的 `keyPath` 改为与来源记录一致或显式报 `unsupported_type`。

### t0177_code_f0007 - 幂等键仅存内存，重启后重试会重复创建环境；同键不校验请求一致性

- 严重度：important
- 锚点：AC-0004（「同一幂等键重试不重复创建/应用并返回同一结果」）
- 位置：`src/backend/cbrowser/next_core/chrome_import.py:1107`、`chrome_import.py:1131-1156`
- 问题：`self._idempotency: dict[str, str]` 是进程内字典，不落 checkpoint/WAL。控制面重启（或作业期间崩溃）后，携带同一 `idempotency_key` 的重试会新建第二个环境并新建第二份绑定，直接违反 AC 的重复创建约束；且命中缓存时不比对 `target/profile_id/bundle` 指纹，同键换目标会静默返回旧作业。该字典也无上界，长期运行会无界增长。
- 建议：幂等键与作业结果（job_id、目标、bundle 摘要）进 `AuthoritativeStateStore`（随 checkpoint/WAL 持久化，按时间淘汰），命中时校验请求指纹一致，不一致返回 `idempotency_key_conflict`。

### t0177_code_f0008 - 导入作业在事件循环内同步执行，整包阻塞单核控制面

- 严重度：important
- 锚点：`行为缺陷`：大包导入期间表面流、启停、健康检查全部停摆；与 AC-0007「大体积导入包不整包阻塞」相悖
- 位置：`src/backend/cbrowser/next_core/chrome_import.py:1428-1461`、`chrome_import.py:1490-1493`、`chrome_import.py:1555-1570`、`src/backend/cbrowser/next_core/asgi_app.py:1104-1122`
- 问题：ASGI 侧做了流式落盘（这一点是对的），但 `create_job` 全程 `await` 在请求协程内，内部全是同步 IO：逐行 `json.loads`、每写一条记录 `with (spool/...).open("ab")` 开关文件（`chrome_import.py:1459`）、SQLite 逐条 INSERT、`subprocess.run` 加密。这些都在事件循环线程上执行，2 GB/数十万条记录时单核事件循环被长时间占满，CBSF/CBAU 表面流与其它 API 一起卡死。作业也没有进度/异步提交语义（POST 直到导入结束才返回）。
- 建议：解析与离线写入 `await asyncio.to_thread(...)`（或独立 worker），spool 以单次打开的句柄追加，接口改为「202 + job 轮询」或至少分块让出事件循环。

### t0177_code_f0009 - 离线 `History`/`Login Data` 为手写精简 schema 却写入目标 `meta.version`，Chrome 会跳过迁移

- 严重度：important
- 锚点：AC-0003（`new` 目标的环境启动后历史与密码应在目标引擎可读可用）
- 位置：`src/backend/cbrowser/next_core/chrome_import.py:409-423`、`chrome_import.py:425-456`、`chrome_import.py:645`、`chrome_import.py:721`
- 问题：`new` 目标的 profile 目录由 staging 直接生成，`HISTORY_SCHEMA` 只建了 `meta` + `urls`（没有 `visits`、`visit_source` 等 v70 必备表），`LOGIN_DATA_SCHEMA` 的 `logins` 只有 24 列（`docs/findings/d0058_chrome158_export_and_cross_version_import.md` 记录目标 `Login Data` v43 为 32 列），但两者都用 `INSERT OR REPLACE INTO meta ... '70'/'43'` 声明为最新版本。Chrome 侧 `EnsureCurrentVersion` 只在版本落后时建表/加列，版本已是最新则不会补齐，随后针对缺失表/列的查询会失败，`AC-0003` 的「引擎可读可用」无法成立（`existing` 目标因为克隆的是真实库不受影响）。测试只校验了自己写进去的字节（`tests/unit/test_t0177_chrome_import.py:160-171`、`610-626`），没有任何引擎侧读取断言。
- 建议：`new` 目标改为「先由引擎生成一次干净 profile，再离线注入」或补齐 v70/v43 全套表与列；否则把 `meta.version` 置 0 让 Chrome 自行迁移。并在 `t0353` 之前补一条目标引擎读取断言。

### t0177_code_f0010 - 单条记录字段类型异常直接中止整包，与按类型计数语义不一致

- 严重度：minor
- 锚点：AC-0006（单类型/单条失败不应阻断其他类型）
- 位置：`src/backend/cbrowser/next_core/chrome_import.py:484-499`、`chrome_import.py:635-642`、`chrome_import.py:1489-1493`、`chrome_import.py:1244-1251`
- 问题：`_cookie_row` 的 `int(exp)`、`write_history_offline` 的 `int(raw.get("visit_count"))` 等对来源字段直接 `int()`，非数值就抛 `ValueError`；`_apply_offline_type` 只捕获 `OSError`，于是 `ValueError` 冒泡到 `create_job` 的泛捕获，整包失败并回滚，其它类型已写好的数据一并丢弃，报告里也没有该条记录的 `failed` 计数。来源包由宿主导出器生成，字段类型不受信。
- 建议：在记录级做类型收敛（异常转 `RecordError(REASON_INVALID_SOURCE)` 计数），离线写入循环内 `except (ValueError, TypeError)`。

### t0177_code_f0011 - 一次性令牌在作业结束才消费，并发重放可双开作业且令牌可读取/取消任意作业

- 严重度：minor
- 锚点：AC-0007（「一次性受限导入令牌」）
- 位置：`src/backend/cbrowser/next_core/control_server.py:1052-1085`、`src/backend/cbrowser/next_core/control_server.py:1098-1108`、`src/backend/cbrowser/next_core/chrome_import.py:996-1012`
- 问题：`is_valid` 只校验不消费，`consume` 在 `await create_job(...)` 全流程结束之后才执行（`control_server.py:1083`）。两个并发 POST 携带同一令牌时都能通过前置校验并各自建作业，一次性语义被打破；`GET /api/v1/import-jobs`（列表）与 `cancel` 也接受同一令牌，作用域大于「仅提交」。
- 建议：进 `create_job` 前原子 `consume`（失败即 403，作业失败不退还），令牌只授予提交端点，或把 job_id 绑进令牌。

### t0177_code_f0012 - `_handle_import_routes` 单函数承担全部导入路由与鉴权分支，圈复杂度过高

- 严重度：minor
- 锚点：圈复杂度（新建函数一次性 CC ≈ 22，含 6 组路由 × 鉴权/长度判定）
- 位置：`src/backend/cbrowser/next_core/control_server.py:1017-1129`
- 问题：路由匹配、回环围栏、令牌/会话/CSRF 判定、参数解析与业务调用全部堆在一个函数里，其中 `if not token_ok and admin_mutation is not None: return admin_mutation` 之后的 `if import_token and not token_ok and admin_mutation is not None` 分支不可达（前面已返回），说明分支已开始互相遮蔽。
- 建议：按资源拆成 `_import_token_routes` / `_import_job_routes` / `_import_binding_routes`，回环+鉴权做成统一前置装饰/守卫，删除不可达分支。

## 结论

- 本轮新发现：12 条（critical 2、important 6、minor 4）
- 未进表的提示：
    - 文件过大（本 task 净增且超阈值）：`src/backend/cbrowser/next_core/chrome_import.py` 1681 行（新建即 ≥800）、`src/backend/cbrowser/next_core/control_server.py` 1789 行（+198）、`src/backend/cbrowser/next_core/asgi_app.py` 1351 行（+193）、`src/backend/cbrowser/next_core/state_store.py` 904 行（+69）、`tests/unit/test_t0177_chrome_import.py` 626 行（测试阈值 600）。`chrome_import.py` 建议按「bundle 解析 / 离线写入 / CDP 注入 / 作业引擎」拆包。
    - 高复杂度提示：`ChromeImportEngine.create_job`（`chrome_import.py:1131-1257`）嵌套 try/except/finally + 多阶段状态判断，可读性差，建议拆 phase 方法。
    - 范围外/重复观察：`asgi_app.py:122` 的 `_is_loopback_host` 与 `control_server.py:512` 的 `_is_loopback_address` 实现重复（应合并到同一 helper）；`__init__.py` 的 `__all__` 里 `is_loopback_host_header` 重复出现两次且新增位置破坏原有字母序；`_validate_new_binding` 与 `_validate_bindings` 的 new 分支逻辑重复；`pre_failures` 命中的类型会被整类跳过，同类型里未出错的记录被静默丢弃且不计数；`_finalize_overall` 把「全部 skipped」判为 `complete`；`_jobs`/`_idempotency` 无界增长。
- 总体判断：控制面骨架、绑定持久化、报告结构与流式上传基本到位，但两条 core 链路（生命周期锁重入、CDP 桥信封协议）在真实默认配置下必然失效，回滚语义与容器部署可达性也不成立，AC-0003/0004/0006 的打勾不真实，判 FAIL。
- 系统性 follow-up：建议新开 `t0177` 修复轮，或单独立项「CDP 注入通道统一封装（信封协议 + 结果断言）」，避免后续 `t0353` 直接踩同一坑。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`chrome_import.py:1131-1178` 区分 `new`/`existing`，`_require_existing_target`（1261-1272）按 `running/starting/stopping`+`runtime_instance_id` 拒绝，`existing` 全程不改 profile 记录（仅成功路径写绑定）；`read_bundle_header`（342-352）在任何副作用前校验格式与版本，`test_bundle_header_rejects_unsupported_version_without_side_effects` 断言无 profile/绑定/快照残留。
- AC-0002：TICK-VALID，re_verified。`chrome_import.py:1169` 用 `random.SystemRandom().randint(100000,999999)` 且与包内容无关；`_validate_new_target`（1274-1299）默认 `header.source.platform`、不在 `TARGET_PLATFORMS`/`coordinator.supported_platforms` 即 `unsupported_platform`，容器模式 `_resolve_font_set`（1301-1320）缺字体集即 `font_set_unavailable` 不降级；缺代理且未 `direct_egress_confirmed` 即 `egress_choice_required`；`_append_risk`（1392-1408）附带出口/指纹风险；新环境创建后未主动 `start_profile`（仅注入时临时启动并回 `stopped`）——但注入链路本身因 f0001/f0002 不可用。
- AC-0003：TICK-VOID，trust_prior。CDP 注入（existing 目标 Cookie、localStorage、IndexedDB）因生命周期锁重入死锁（f0001）与桥信封未解包（f0002）在真实配置下永不成功，被死锁/超时替代；`new` 目标历史与密码使用手写精简 schema 却写 `meta.version`（f0009）无法保证引擎可读，测试只自证写入字节。
- AC-0004：TICK-VOID，trust_prior。`existing` 回滚经 `restore_from_point` + `load_checkpoint_bytes` 覆盖全量状态与整棵 profiles 树（f0003），会抹掉无关并发改动；非 APFS 下 staging 与恢复点共享硬链接 inode（f0004），回滚拿不到导入前数据；幂等键仅存内存（f0007），重启后重试会重复创建。
- AC-0005：TICK-VALID，re_verified。`state_store.py:479-517` 新增 `ImportSourceBinding` 的 upsert/delete/get/find/checkpoint 往返，`chrome_import.py:1621-1649` 写入浏览器、profile 标识、`last_imported_at` 与逐类型计数，`_validate_bindings`（1322-1345）默认 `reject`、`create`/`rebind` 显式放行，DELETE 绑定保留 profile 与数据（`control_server.py:1117-1126` 及集成测试断言）。
- AC-0006：TICK-VOID，trust_prior。计数与原因码结构存在（`TypeOutcome`/`ImportReport`），但注入结果不校验 `success`/`exceptionDetails`（f0006）导致 `imported` 虚高、整体可假 `complete`；记录级 `ValueError` 直接中止整包（f0010）；`pre_failures` 命中类型整类跳过且不计数。
- AC-0007：TICK-VALID，re_verified。`control_server.py:1042-1046` 与 `asgi_app.py:1065-1075` 双重回环（peer+Host）围栏，`authorize_mutation`（会话+Origin+CSRF）或一次性令牌二选一，非回环/未认证均 403（集成测试覆盖）；明文 Cookie/密码/localStorage 值只落 0700 作业 workspace 与 0600 临时文件，报告/绑定/checkpoint/WAL 仅含计数（`test_redaction_keeps_secrets_out_of_state_wal_and_reports`），上传 `_stream_request_to_tempfile` 分块落盘并 `unlink` 清理，未整包入内存——注意其可达性受 f0005 影响，令牌一次性受 f0011 影响。

coverage = 4 / 7
reviewed_scope: 5c055624d6acd293
verdict: FAIL

## Round 2（2026-12-08T17:57:43+08:00）

- task：`t0177_chrome_profile_import_binding`
- spec：`docs/specs/chrome_data_import.md`
- diff_anchor：`274b3bc108f619edba1c3cd21e6074b61542346d`
- target：`git diff 274b3bc108f619edba1c3cd21e6074b61542346d`（全量重审，含拆出的 `chrome_import_bundle.py` / `chrome_import_offline.py` / `chrome_import_cdp.py`）
- round：2
- reviewed_scope: `0b9e8a3c0b3a75ba`

### Round 1 finding 复核

|finding|status|证据|
|---|---|---|
|t0177_code_f0001|已修|`chrome_import.py:229-230` 只在 `_swap_into_place` 外持锁，注入在 `chrome_import.py:236-250` 锁外执行；注入器改走 `start_profile_for_import`/`stop_profile_for_import`（`chrome_import_cdp.py:70-75, 216-232`、`sandbox_zygote.py:371-374, 486-489`），绕开围栏而不重入锁。`tests/unit/test_t0177_chrome_import_injector.py:23-49` 用真实协调器 + 真实注入器跑通（6s 超时内 complete）；Round 1 的死锁复现已不再复现。围栏时序残留见 f0016。|
|t0177_code_f0002|已修|`chrome_import_cdp.py:99-122` 解包 `{"event":"cdp_message","data":...}`、`cdp_closed`→`ImportAbort`、超时→`ImportAbort`；实测把真实 Chrome 回复经该信封喂入后可正确匹配 id（`t0177_chrome_import_injector.py:89-106`）。命令路由问题见 f0013。|
|t0177_code_f0003|已修|`_rollback_existing`（`chrome_import.py:742-760`）只用 `previous_profile` 目录换回，回滚路径已无 `restore_from_point`/`load_checkpoint_bytes`（全文件 grep 无引用）；`tests/unit/test_t0177_chrome_import_rollback.py:28-88` 断言目标目录逐字节还原、无关环境/设置改动保留、bundle 写入的 History/Preferences/Login Data 均不存在。|
|t0177_code_f0004|已修|`storage_cow.py:120-134` 新增 `physical_copy_tree`（`copytree(copy2)` 全新 inode），`chrome_import.py:494-503` staging 改用它；`test_staging_uses_fresh_inodes_even_without_clonefile` 在 `_DARWIN_CLONEFILE=None` 下断言 inode 不同且原目录未被写。性能/磁盘预算残留见 f0019。|
|t0177_code_f0005|修不彻底|可达性与 Host 围栏已改（`asgi_app.py:1053-1057`、`control_server.py:1025-1037`），但 peer 回环门在默认部署永不启用，只剩可伪造的 Host——见 f0015。|
|t0177_code_f0006|已修|`chrome_import_cdp.py:152-155` 校验 `Network.setCookie.success`，`209-212` 校验 `Runtime.evaluate.exceptionDetails`，`235-244` 解析 `key_path` 否则 `unsupported_type`；`test_cdp_result_failures_are_counted_not_reported_complete` 覆盖三者。|
|t0177_code_f0007|已修|`state_store.py:549-570` 持久化 `ImportIdempotencyRecord`（WAL/checkpoint，`retention=200` 按 `updated_at` 淘汰），`chrome_import.py:143-150, 285-341` 用请求指纹 + bundle sha256 比对，指纹不符抛 `idempotency_key_conflict`；`test_idempotency_survives_store_restart_and_rejects_fingerprint_mismatch` 覆盖重启重放与冲突。崩溃残留见 f0018。|
|t0177_code_f0008|已修|spool、离线写入、staging 复制、恢复点快照全部下沉 `asyncio.to_thread`（`chrome_import.py:215-230, 707-720`），spool 每类型单句柄（`chrome_import.py:481-489`）；`test_event_loop_ticks_while_large_import_runs` 以 12000 条历史断言事件循环仍在推进。|
|t0177_code_f0009|修不彻底|`chrome_import_offline.py:78-92, 94-125` 改为 `meta.version=0` 交引擎迁移，实测（Chrome 158，同 worktree 探针）`Login Data` 0→43 且导入行存活；但 `History` 0→70 后 `urls` 表被清空、导入行全丢——见 f0014。测试只断言 version=0 与 `integrity_check`，没有引擎读取断言（`test_t0177_chrome_import_rollback.py:192-241`）。|
|t0177_code_f0010|已修|`chrome_import_offline.py:143-151` 统一 `_as_int`，各类 writer 逐条捕获 `RecordError/ValueError/TypeError` 并计数（`207-219, 294-300, 328-342, 400-421, 502-509`）；`test_type_coercion_failure_is_counted_not_whole_job_abort` 断言 cookies/history 各 1 条 failed、bookmarks 仍导入。|
|t0177_code_f0011|已修|`control_server.py:1107-1122` 先 `_import_guard(allow_token=True)` 再 `tokens.consume()`（消费点前移到 `create_job` 之前），令牌只用于 submit；`test_csrf_negative_and_token_scope` 覆盖并发重放（201+403）、读取端点拒绝令牌、失败上传烧毁令牌。|
|t0177_code_f0012|已修|`control_server.py:1013-1090`（`_import_guard`）、`1091-1173`（job 路由）、`1174-1229`（binding 路由）、`1230-1270`（分发）拆分完成，不可达的二次令牌分支已删。|

### 新发现

#### t0177_code_f0013 - CDP 注入命令发到 browser 级隧道却按 page 级使用，Cookie 与 localStorage 永远写不进去

- 严重度：critical
- 锚点：AC-0003（existing 目标 Cookie、全部 localStorage 永不导入；只含 cookies 的 existing 包整体 `failed` 并回滚，含 localStorage 的 new 包整体回滚）
- 位置：`src/backend/cbrowser/next_core/chrome_import_cdp.py:59`、`chrome_import_cdp.py:148`、`chrome_import_cdp.py:167-175`、`src/backend/cbrowser/next_core/sandbox_zygote.py:289-294`、`src/backend/cbrowser/next_core/guest_daemon.py:907-926, 1103-1110`、`src/backend/cbrowser/next_core/host_macos_backend.py:580-584`
- 问题：两条后端的 `open_cdp_tunnel` 都固定连 `/json/version` 的 `webSocketDebuggerUrl`，即 **browser 级**端点；注入器却在没有 `sessionId` 的情况下直接发 page 级命令。用 Chrome 158 + 真实 `CoordinatorCdpInjector` 实测：
    - `Network.setCookie`（browser 端点、无 session）→ `{"error":{"code":-32601,"message":"'Network.setCookie' wasn't found"}}`；同一命令加 page session 后返回 `{"success":true}`。真实注入器跑 Chrome 158 得 `cookies -> {'failed': 1, 'reasons': {'invalid_source': 1}}`。
    - `DOMStorage.setDOMStorageItem`（browser 端点、无 session）→ `-32601 ...'DOMStorage.setDOMStorageItem' wasn't found`；加 page session 后需页面已在该 origin，否则 `-32000 Frame not found for the given storage id`。d0058 验证过的路径是 page 上下文 `Runtime.evaluate` 里的 `localStorage.setItem`。
    - browser 级可用替代：`Storage.setCookies`（实测写入成功，`Storage.getCookies` 可读回）。
        单测用 `tests/unit/t0177_helpers.py:57-86` 的自造 bridge 对任意命令都返回成功，因此永远发现不了路由错误。
- 建议：cookie 用 browser 级 `Storage.setCookies(id=..., cookies=[...])`，或 `Target.attachToTarget`+`sessionId` 后发 `Network.setCookie`；localStorage 改走 page session 的 `Runtime.evaluate`（先 `Page.navigate` 到 origin 并等 `Page.frameNavigated`）；补一条对真实引擎（固定 Chrome 镜像）的注入回归。

#### t0177_code_f0014 - 新 profile 的 History 离线库在引擎首启迁移时被清空

- 严重度：important
- 锚点：AC-0003（`new` 目标「历史…在目标引擎可读可用」；导入报告却计为 `imported`）
- 位置：`src/backend/cbrowser/next_core/chrome_import_offline.py:78-92`、`chrome_import_offline.py:325-371`
- 问题：用本模块的 `HISTORY_SCHEMA` 建库（version 0，含一条 url 行）后启动 Chrome 158（`--headless=new --user-data-dir=<该库所在 profile>`）：首启后 `meta.version` 0→70、补齐 `visits/visit_source/...` 全套表，但 `urls` 表被清空（`urls=[]`、`visits=0`），导入的历史行丢失。同一实验下 `Login Data` 0→43 且 `logins` 行保留（已修好的部分是密码）。因此 `new` 目标历史仍不可用，只把版本号改 0 并未让手写 schema 迁移安全。
- 建议：`new` 目标先用引擎生成一次真实 profile（启动→停止）再写离线库，或改由引擎侧迁移/导入；验收断言改成「引擎首启后行仍在」，并纳入固定镜像黑盒。

#### t0177_code_f0015 - 回环不变量在默认容器拓扑不成立，只剩可伪造的 Host

- 严重度：important
- 锚点：AC-0007（「仅回环可达」「拒绝非回环请求」）
- 位置：`src/backend/cbrowser/next_core/cdp_automation.py:257-276`、`src/backend/cbrowser/next_core/asgi_app.py:1053-1057`、`src/backend/cbrowser/next_core/control_server.py:1025-1037`、`compose.core.yaml:20-41`
- 问题：`peer_loopback_required()` 读环境变量 `CBROWSER_BIND_ADDR`，但该变量只用于宿主侧 compose 端口映射插值（`${CBROWSER_BIND_ADDR:-0.0.0.0}:${...}:8080`），从未出现在容器 `environment:` 中，容器内恒为空 → peer 校验恒不启用；桌面模式绑定走 `cli.py:111 --host`，同样不读该变量。于是围栏退化为「Host 是回环」，而 Host 由客户端自带：局域网客户端发 `Host: 127.0.0.1:56661` 即可通过（`tests/integration/test_t0177_chrome_import_api.py:190-205` 正是把 `172.17.0.1` + 回环 Host + 管理员会话断言为 201），HTTP/1.0 省略 Host 时 `host_header is None` 直接放行（`control_server.py:1025`）。结论：默认部署下「仅回环可达」不成立，只剩鉴权保护。
- 建议：二选一并写入 spec：容器内用 nftables/反向代理把 `/api/v1/import-*` 限定为宿主来源，或把导入端点拆到只绑容器回环的独立监听；若接受「局域网可达但需管理员授权」，必须显式修订 AC-0007 并删除不可执行的 peer 分支；至少把 `host_header is None` 判为拒绝。

#### t0177_code_f0016 - fence 注册与目标状态复验不在锁内，启停/删除仍可与导入并发写同一数据目录

- 严重度：important
- 锚点：AC-0004（「与启停/删除/reset/重复导入并发时不并发写同一数据目录」）
- 位置：`src/backend/cbrowser/next_core/chrome_import.py:154-160`、`chrome_import.py:192-201`、`chrome_import.py:229-230`、`src/backend/cbrowser/next_core/sandbox_zygote.py:351-356`、`sandbox_zygote.py:357-373`、`sandbox_zygote.py:475-486`、`src/backend/cbrowser/next_core/control_server.py:998-1009`、`control_server.py:1409-1415`、`control_server.py:1497-1499`、`control_server.py:1546-1551`
- 问题：`_require_existing_target`（154-160）与 `_fences[pid] = job_id`（200）之间无锁；外部 `start_profile`/`stop_profile` 的围栏判定（`sandbox_zygote.py:351-356`）也在 `async with self._profile_lock` 之前。已复现：让目标在「状态校验之后、fence 之前」转为 `running`，导入仍继续到 swap，记录到 `observed_state_at_swap=running`、job 结果 `complete` —— 对运行中的目录做了原子切换。删除侧更直接：单删/批删（`control_server.py:1409-1415, 1497-1499`）只在校验请求时查 `is_fenced`，intent worker `_execute_profile_deletion`（998-1009）不再复查，先受理后执行即可在导入期间 `purge_profile_state`；随后 `_finalize_bindings` 抛 `ValueError`、`_rollback_existing` 把 `previous` 还原进已删除环境，留下孤儿目录。
- 建议：在 `profile_lifecycle_lock(pid)` 内完成「注册 fence + 复验 `observed_state`/`runtime_instance_id` + 建恢复点」，注入阶段只保留 fence 不持锁；所有外部写路径（start/stop/reset/delete worker）在**锁内**复查 fence；delete worker 遇 fence 置 postponed 而非继续清理。

#### t0177_code_f0017 - `existing` 目标原本无目录时失败回滚留残留

- 严重度：minor
- 锚点：AC-0004（回滚到导入前完整状态）
- 位置：`src/backend/cbrowser/next_core/chrome_import.py:742-760`
- 问题：`previous is None`（导入前 `profiles/<pid>/` 不存在，即环境从未启动过）时不做任何清理，失败后目录留着已写入的 Bookmarks/History/Preferences 等部分数据。
- 建议：`previous is None` 时 `shutil.rmtree(target_dir, ignore_errors=True)`。

#### t0177_code_f0018 - 崩溃残留的 RUNNING 幂等记录会永久返回幽灵作业

- 严重度：minor
- 锚点：AC-0004（同一幂等键重试返回同一结果）
- 位置：`src/backend/cbrowser/next_core/chrome_import.py:279-281`、`chrome_import.py:285-313`、`chrome_import.py:168-171`
- 问题：幂等记录先写 `running`（`result_json=""`），作业进程被强杀后同键重试只得到 `status=running` 的占位作业且永不推进；`_replay_idempotent` 的 `self._jobs.setdefault(...)` 回填绕过 `_jobs` 200 条上限。
- 建议：记录写者进程/启动纪元，重放时若记录 `running` 且本进程无对应在飞作业则返回 `job_interrupted`；回填也走同一裁剪。

#### t0177_code_f0019 - 全量物理复制 staging 无磁盘预算预检

- 严重度：minor
- 锚点：AC-0004（失败注入含「磁盘满」；大 profile 导入可能写满磁盘）
- 位置：`src/backend/cbrowser/next_core/chrome_import.py:494-503`、`src/backend/cbrowser/next_core/storage_cow.py:120-134`
- 问题：改真拷贝后每次 `existing` 导入都把整个 profile（含 `Cache/`、`GPUCache/` 等可再生目录）物理复制一份，且未调用 `preflight_disk_headroom`；只在 `OSError` 后映射 `disk_full` 回滚，此时磁盘已被占满。
- 建议：复制前按 `directory_logical_bytes(target_dir)` 做 headroom 预检，或排除可再生缓存目录。

## 结论（Round 2）

- 前轮 finding 复核：f0001/f0002/f0003/f0004/f0006/f0007/f0008/f0010/f0011/f0012 已修并复核通过（死锁与信封缺陷均已用真实注入器路径验证）；f0005 修不彻底（见 f0015）；f0009 修不彻底（Login Data 迁移可用，History 迁移丢行，见 f0014）。
- 本轮新发现：7 条（critical 1、important 3、minor 3）
- 未进表的提示：
    - 文件过大：`control_server.py` 1948 行（+159）、`state_store.py` 968 行（+64）、`asgi_app.py` 1340 行（+159）均超实现源码 800 行阈值且本轮仍净增，建议把导入/绑定/幂等路由与存储搬进 `chrome_import_*`；`chrome_import.py` 787 行已拆到 800 以下，Round 1 的文件膨胀问题已解决。
    - 其它观察：`_import_token_route`（`control_server.py:1062-1090`）不校验 method，任意方法只要管理员会话+CSRF 即签发令牌；`int(body.get("ttl_seconds") or 300)` 非法值会 500；`chrome_import.py:787` 的 `__all__ = ["encode_bundle"]` 与实际再导出面不一致；IndexedDB 注入没有 `Page.frameNavigated` 等待（实测目标 origin 不可达时页面停留 `about:blank`、`indexedDB` 抛 SecurityError，被计为 failed，属报告正确但可靠性不足）。
- 总体判断：Round 1 的两处 critical 缺陷确已按建议修复，回滚范围、真拷贝 staging、持久幂等与事件循环阻塞也都真实解决；但 CDP 注入仍把 page 级命令发到 browser 级隧道，Cookie/localStorage 在真实引擎下永不写入，且 history 迁移丢行、回环不变量与围栏时序仍不成立，AC-0003/0004/0007 的打勾不真实，判 FAIL。
- 系统性 follow-up：建议单独立项「导入注入通道 + 目标引擎兼容性黑盒」（固定 Chrome 145/146/158 镜像，覆盖 cookie/localStorage/IndexedDB/history/password 首启可读），避免 `t0353` 端到端再撞同一批问题。

### AC 复验方式（Round 2）

- AC-0001：TICK-VALID，re_verified。`chrome_import.py:183-208` 区分 `new`/`existing`，`existing` 全程不改 profile 记录（仅成功路径 `_finalize_bindings` 写绑定）；`_require_existing_target`（345-354）按 `running/starting/stopping`+`runtime_instance_id` 拒绝；`read_bundle_header`（152，`chrome_import_bundle.py:287-350`）在副作用前校验格式/版本，`test_bundle_header_rejects_unsupported_version_without_side_effects` 断言无 profile/绑定/快照残留；并发竞态记 f0016。
- AC-0002：TICK-VALID，re_verified。`chrome_import.py:185` 用 `SystemRandom().randint(100000,999999)` 且与包内容无关；`_validate_new_target`（356-381）默认源平台、不在 `TARGET_PLATFORMS`/`supported_platforms` 即 `unsupported_platform`，容器模式 `_resolve_font_set`（383-403）缺字体集即 `font_set_unavailable` 不降级；缺代理且未确认直连即 `egress_choice_required`；`_append_risk`（618-634）给出出口/指纹风险；只在注入阶段临时启动并在 `_inject` 末尾 `stop_profile_for_import`（611-612），默认回到 `stopped`。
- AC-0003：TICK-VOID，trust_prior。existing 目标 Cookie 与全部 localStorage 因 browser 级隧道执行 page 级命令而永不写入（f0013，真实 Chrome 158 复现）；`new` 目标 History 行被引擎首启迁移清空（f0014）；IndexedDB 无导航等待、不可达 origin 直接失败。
- AC-0004：TICK-VOID，trust_prior。回滚范围（仅目标目录）、真拷贝 staging、持久幂等已修复，但 fence 注册与 `observed_state` 复验不在锁内（f0016），可对运行中目录做切换、删除可在导入中清目录；目标原本无目录时回滚留残留（f0017）。
- AC-0005：TICK-VALID，re_verified。`state_store.py:511-548` 持久化 `ImportSourceBinding`（含 `last_imported_at`/`type_counts`，checkpoint/WAL 往返），`chrome_import.py:677-705` 成功路径写绑定，`_validate_bindings`（418-435）默认 reject、`create`/`rebind` 显式放行，同源重复导入更新同一环境，DELETE 绑定保留环境与数据（`control_server.py:1174-1229` 与集成测试断言）。
- AC-0006：TICK-VALID，re_verified。逐类型 `imported`/`skipped`/`failed` 与稳定原因码（`chrome_import_bundle.py:126-183`），`_finalize_overall`（650-665）区分 `complete`/`partial`/`failed`，单类型失败不阻断其它类型；CDP 失败现按 `inject_failed` 计入 failed 而非 imported（`chrome_import_cdp.py:152-155, 209-212`）；注意 history 的 `imported` 仍高于引擎实际可读（f0014）。
- AC-0007：TICK-VOID，trust_prior。鉴权（会话+Origin+CSRF 或一次性令牌，令牌在 `create_job` 前原子消费）与脱敏、分块落盘均满足；但「仅回环可达」在默认容器拓扑不成立（f0015）：peer 门永不启用，只剩可伪造、可省略的 Host。

coverage = 4 / 7
reviewed_scope: 0b9e8a3c0b3a75ba
verdict: FAIL

## Round 3（2026-12-08T18:47:50+08:00）

- task：`t0177_chrome_profile_import_binding`
- spec：`docs/specs/chrome_data_import.md`
- diff_anchor：`274b3bc108f619edba1c3cd21e6074b61542346d`
- target：`git diff 274b3bc108f619edba1c3cd21e6074b61542346d`（全量重审；含 `cli.py` 双听众、`compose.core.yaml` 端口发布、`chrome_import_offline.py` v70 schema）
- round：3
- reviewed_scope: `669e8e03ab947e1e`

本轮用真实 Chrome `158.0.8127.108` 对三条关键路径做了独立实测（临时 user-data-dir + 真实 `CoordinatorCdpInjector`，见各 finding 证据），并复跑全量 `tests/unit`（668 passed / 34 subtests）与 `tests/integration`（19 passed）。

### Round 2 finding 复核

|finding|status|证据|
|---|---|---|
|t0177_code_f0013|已修|Cookie 改 `Storage.setCookies`（`chrome_import_cdp.py:137`，browser 级命令）；localStorage/IndexedDB 走 `Target.createTarget`+`attachToTarget(flatten)` 取 page session、`Page.enable`+`Page.navigate`+轮询 \`location.origin|
|t0177_code_f0014|已修|`chrome_import_offline.py:88-133` 为完整 v70 schema（`urls/visits/visit_source/keyword_search_terms/segments/downloads*/journeys*`）且 `meta.version=70`，`write_history_offline` 同步写 `urls`+`visits`+`visit_source`。实测：写 2 条 URL 后用 Chrome 158 启动该 profile，`urls=2 / visits=2 / meta.version=70` 全部保留（Round 2 的 0→70 迁移清空不再发生）。|
|t0177_code_f0015|已修|新增专用导入监听端口（`cli.py:236-258` 双 uvicorn 听众共享 lifespan/信号；`cdp_automation.py:304-315` 端口判定），导入路由强制 `scope["server"]` 本地端口（`asgi_app.py:1068-1075`、`control_server.py:1050-1056`）、缺失 Host 直接拒绝（`control_server.py:1059-1064`）；`compose.core.yaml:50` 只把导入端口发布到宿主 `127.0.0.1`，局域网在 Docker 层不可达。残留配置陷阱见 f0021。|
|t0177_code_f0016|已修|围栏注册与 `_require_existing_target` 复验移入 `profile_lifecycle_lock`（`chrome_import.py:225-231`）；`start_profile`/`stop_profile`/`apply_config_and_restart` 在锁内判定围栏（`sandbox_zygote.py:357-373, 475-490, 536-540`）；批量删除 worker 与 `DELETE_PROFILE`/reset 同样在锁内复查（`control_server.py:1002-1028, 1605-1615`，`sandbox_zygote.py:665-680`）。`test_start_landing_between_check_and_swap_aborts_import` 复现旧竞态后断言 `target_not_stopped` 且目标目录字节不变。|
|t0177_code_f0017|已修|`chrome_import.py:742-745` 在 `previous is None` 时 rmtree 目标目录；`test_failed_import_without_prior_dir_leaves_no_residue` 断言无残留。|
|t0177_code_f0018|已修|`ImportIdempotencyRecord.writer_epoch`（`state_store.py:196-207`）+ `_replay_idempotent` 的 `job_interrupted` 终态（`chrome_import.py:331-352`）+ `_remember_job` 上限裁剪且保护在飞作业（`chrome_import.py:134-144`）。`test_crashed_running_idempotency_record_returns_job_interrupted` 覆盖。|
|t0177_code_f0019|已修|`chrome_import.py:244-248` 在 `physical_copy_tree` 前调 `preflight_disk_headroom(directory_logical_bytes(target_dir))`，`InsufficientDiskHeadroomError` 映射 `disk_full`；`test_disk_headroom_preflight_fails_before_staging` 覆盖。|

### 新发现

#### t0177_code_f0020 - 专用导入端口无法被浏览器前端接入（无 CORS 预检，反代路径因端口校验 403）

- 严重度：important
- 锚点：AC-0007 / 需求缺口（task 背景要求「供…前端（t0353）安全接入」；交付的端点只能被原生客户端使用）
- 位置：`src/backend/cbrowser/next_core/asgi_app.py:1068-1075`、`src/backend/cbrowser/next_core/control_server.py:1050-1056`、`src/backend/cbrowser/next_core/cdp_automation.py:307-315`、`compose.core.yaml:50`
- 问题：导入面被整体迁到独立端口（默认 56662），但仓库内没有任何 `OPTIONS`/`Access-Control-*` 处理（全仓 grep `OPTIONS|access-control` 为空）。前端页面由主端口 56661 提供，调用 56662 属跨源；请求需带 `x-csrf-token`/`x-import-token`、`content-type` 等自定义头，浏览器必然先发预检，未实现预检即无法发出请求、也读不到响应。HTTPS/外层反代部署同理：反代把流量转到核心容器 `8080`（`scope["server"]` 端口 8080），`is_import_local_port` 直接 403，而浏览器直连 `http://127.0.0.1:56662` 在 HTTPS 页面下又属混合内容被拦。当前唯一可用的调用方只有原生/CLI 客户端（t0352 导出器）。
- 建议：给导入路由补最小预检应答（Origin 命中 `allowed_origins` 时回 `Allow-Origin`/`Allow-Methods: POST,GET,DELETE`/`Allow-Headers: content-type,x-csrf-token,x-import-token`），或让反代/主端口以受信代理方式转发并改用「代理 peer 已校验 + Host 回环」判定端口；若决定由 `t0353` 承担，必须在 task/progress 里登记为显式依赖，不能留成隐性阻塞。

#### t0177_code_f0021 - `CBROWSER_BIND_ADDR=127.0.0.1`（文档推荐的本机锁定）会让导入接口在容器里恒 403

- 严重度：important
- 锚点：行为缺陷（文档支持的本机锁定配置下导入功能完全不可用）
- 位置：`compose.core.yaml:33`、`src/backend/cbrowser/next_core/cdp_automation.py:270-276`、`src/backend/cbrowser/next_core/control_server.py:1059-1069`、`asgi_app.py:1068-1075`
- 问题：本轮把 `CBROWSER_BIND_ADDR` 传入容器，`peer_loopback_required()` 据此启用 peer 回环校验。容器走桥接网络，宿主访问已发布端口时容器看到的对端是网桥网关（如 `172.17.0.1`），永远不会是 `127.0.0.1`；`DOCKER_DEPLOYMENT.md:86` 建议「只想本机使用时设 `CBROWSER_BIND_ADDR=127.0.0.1`」，而该配置下所有导入请求都被判为非回环并 403（`tests/integration/test_t0177_chrome_import_api.py:293-303` 正是把这一组合断言为 403）。默认 `0.0.0.0` 下该分支不启用，所以是「文档化配置一开就废」的陷阱。
- 建议：导入听众已由 compose 只发布到宿主回环，peer 分支对导入端点没有增量价值——删除它，或改由**导入听众自身**的绑定地址推导（而不是主端口 bind）；若保留，至少在容器模式下禁用并同步修订 `DOCKER_DEPLOYMENT.md` 与架构文档。

#### t0177_code_f0022 - 无过期时间的会话 Cookie 计为 `imported`，但会被 Chrome 下次启动丢弃

- 严重度：minor
- 锚点：AC-0006（计数精度）/ AC-0003 措辞（「Cookie…可读可用」）
- 位置：`src/backend/cbrowser/next_core/chrome_import_cdp.py:137-144`、`src/backend/cbrowser/next_core/chrome_import_offline.py:208-221`
- 问题：实测（Chrome 158）：经真实注入器写入一条带过期 + 一条无过期 Cookie，`outcome.imported=2`，`Browser.close` 重启后只剩带过期那条。同一实验用离线写入（`write_cookies_offline` 写 `is_persistent=0`）也一致——Chrome 默认不恢复 session cookie，属引擎语义而非实现选择，但报告把注定失效的 Cookie 计为成功，且导入结束必然 `Browser.close`。多数登录态 Cookie 是无过期的会话 Cookie，影响面不小。
- 建议：导入报告把无过期 Cookie 单独计数（如 `skipped: session_cookie_not_restorable` 或与安全风险并列提示），或在架构/规格里明确「会话 Cookie 不跨重启保留」；如需可用，可与产品确认是否允许改写为持久 Cookie（语义变更，需显式声明）。

#### t0177_code_f0023 - CDP 写入丢失 host-only 语义，且被 Chrome 静默拒收的 Cookie 仍计 `imported`

- 严重度：minor
- 锚点：AC-0003（「Cookie 同 (domain,name,path) 以源为准」）/ AC-0006（计数精度）
- 位置：`src/backend/cbrowser/next_core/chrome_import_cdp.py:311-324`、`chrome_import_cdp.py:141-144`
- 问题：`_cookie_param` 只传 `domain`+`path`，未按 `host_key` 是否带前导点区分 host-only 与域 Cookie，导致 `new` 路径（`cookies` 表保留原 `host_key`，host-only 语义不变）与 `existing` 路径语义不一致：host-only Cookie 被写成域 Cookie，作用域扩大到该主机的子域。另外 `Storage.setCookies` 对非法 Cookie（实测 `domain=127.0.0.1` 的 IP 域 Cookie）返回 `{}` 不报错、也不写入，代码以 `success is False` 判定，于是计为 `imported`（实测：报告 imported=2，重启后 `Storage.getCookies` 为空）。
- 建议：host-only Cookie 传 `url`（`scheme://host+path`）而非 `domain`；写入后抽样 `Storage.getCookies` 或按 `host_key` 回读校验，把静默丢弃计为 `failed`。

#### t0177_code_f0024 - `_serve_dual` 吞掉任一听众的启动失败，进程以 0 退出

- 严重度：minor
- 锚点：行为缺陷（导入端口被占用时整个控制面静默停机）
- 位置：`src/backend/cbrowser/next_core/cli.py:127-146`
- 问题：`asyncio.wait(..., FIRST_COMPLETED)` 后立刻把两个 server 都置 `should_exit`，`gather(..., return_exceptions=True)` 再把失败吞掉；导入端口 bind 失败（端口占用、权限）会连带停掉主听众，`main` 仍返回 0，只留下一条 uvicorn 日志。容器 `restart: unless-stopped` 会反复重启。
- 建议：把听众启动失败当作致命错误返回非 0（或至少记录并在主听众可用时降级运行），并区分「导入端口不可用」与「主端口不可用」。

#### t0177_code_f0025 - 部署文档未登记导入端口，与 compose 不一致

- 严重度：minor
- 锚点：文档与实现不一致
- 位置：`DOCKER_DEPLOYMENT.md:77-86`、`compose.core.yaml:33-34, 50`
- 问题：部署文档的端口/环境变量表仍只有 `CBROWSER_HTTPS_PORT`、`CBROWSER_ALLOWED_ORIGIN`、`CBROWSER_BIND_ADDR`，没有 `CBROWSER_IMPORT_PORT`（默认 56662）与「只发布到宿主回环」的说明；运维按文档改端口/排查时缺少依据。
- 建议：补 `CBROWSER_IMPORT_PORT` 行与导入端点的接入说明（含前端需走该端口）。

## 结论（Round 3）

- 前轮 finding 复核：f0013–f0019 全部已修并复核通过；其中 f0013（CDP 路由）、f0014（History 迁移）、f0016（围栏时序）、f0019（磁盘预检）用真实 Chrome 158 或确定性复现独立验证，不是测试自证。
- 本轮新发现：6 条（important 2、minor 4）
- 未进表的提示：
    - 文件过大：`control_server.py` 2008 行（本轮 +60，远超实现源码 800 行阈值，建议把导入/绑定/幂等路由彻底搬出到 `chrome_import_api.py`）；`state_store.py` 969 行、`asgi_app.py` 1362 行同样超阈值且本轮仍有净增。`chrome_import.py` 781 行、拆分后的三个模块均低于阈值，维持 Round 2 的结论。
    - 其它观察：`chrome_import_cdp.py` 对每个 Cookie 发一次 `Storage.setCookies`、每类型重建一次浏览器，千级 Cookie/多 origin 时导入耗时可观（可批量）；`_navigate_and_wait` 以 `readyState == complete` 为就绪条件，重资源站点会持续等到 15s 超时并整 origin 计失败；`tests/unit/test_t0177_chrome_import_injector.py` 的 `{"success": false}` 用例模拟的是 `Storage.setCookies` 不会返回的形状，真实静默丢弃未被覆盖；`HISTORY_SCHEMA` 取自 Chrome 158，目标 145/146 的 schema 兼容仍需固定镜像黑盒（progress 已列为遗留）。
- 总体判断：Round 2 的四类硬缺陷（CDP 路由、History 迁移、回环端口、围栏时序）已真实修复并实测通过，控制面作业语义、回滚、幂等、报告均成立；但导入面迁到专用端口后与唯一前端接入路径不兼容（f0020），且文档推荐的本机锁定配置会让导入恒 403（f0021），这两条属交付可用性缺陷，判 FAIL。
- 系统性 follow-up：建议新开「导入面接入与部署契约」切片（CORS/预检 + 反代/端口策略 + 部署文档），或并入 `t0353` 并在其 task 中显式登记对 f0020/f0021 的依赖。

### AC 复验方式（Round 3）

- AC-0001：TICK-VALID，re_verified。`chrome_import.py:194-236` 区分 `new`/`existing`，`existing` 只在成功路径写绑定、不改 profile 记录；`_require_existing_target`（394-403）按 `running/starting/stopping`+`runtime_instance_id` 拒绝，并在锁内复验（225-226）；`read_bundle_header`（167，`chrome_import_bundle.py:287-350`）在副作用前校验格式/版本，`test_bundle_header_rejects_unsupported_version_without_side_effects` 断言无 profile/绑定/快照残留。
- AC-0002：TICK-VALID，re_verified。`chrome_import.py:197` 用 `SystemRandom().randint(100000,999999)` 且与包内容无关；`_validate_new_target`（405-430）默认源平台、不受支持即 `unsupported_platform`，容器模式缺字体集即 `font_set_unavailable`，缺代理且未确认直连即 `egress_choice_required`；`_append_risk`（599-615）给出出口/指纹风险；仅注入阶段临时启动并在 `_inject` 末尾 `stop_profile_for_import`（592-593）。
- AC-0003：TICK-VALID，re_verified。真实 Chrome 158 实测：持久 Cookie 跨 `Browser.close` 保留、localStorage 落 leveldb、IndexedDB 事务提交落盘、新库 History 的 `urls/visits` 跨引擎启动保留；书签合并去重、历史追加、偏好白名单、Linux `v10` 密码回环均有用例。残余：会话 Cookie 不跨重启（f0022）、host-only 语义丢失（f0023），均为已记录的窄口径缺口。
- AC-0004：TICK-VALID，re_verified。`existing` 在锁内建恢复点（`chrome_import.py:225-231`），回滚只还原目标目录（742-745）且 `previous is None` 时无残留（测试覆盖）；幂等键持久化 + 指纹校验 + `writer_epoch`/`job_interrupted`（`state_store.py:196-207`、`chrome_import.py:311-352`）；围栏在锁内注册并与 start/stop/delete/reset 的锁内判定互斥（`sandbox_zygote.py:357-373, 665-680`、`control_server.py:1002-1028, 1605-1615`）；取消释放围栏与 staging（`test_cancel_during_injection_rolls_back_and_releases_fence`）。
- AC-0005：TICK-VALID，re_verified。`state_store.py` 持久化 `ImportSourceBinding`（含 `last_imported_at`/`type_counts`，checkpoint/WAL 往返），`chrome_import.py:658-686` 成功路径写绑定，`_validate_bindings`（467-484）默认 reject、`create`/`rebind` 显式放行，同源重复导入更新同一环境，DELETE 解绑保留环境（`control_server.py` 绑定路由与集成测试断言）。
- AC-0006：TICK-VALID，re_verified。逐类型 `imported`/`skipped`/`failed` 与稳定原因码（`chrome_import_bundle.py:126-183`），`_finalize_overall`（631-646）区分 `complete`/`partial`/`failed`，单类型失败不阻断其它类型；CDP 失败按 `inject_failed` 计数（`chrome_import_cdp.py:183-186, 231-234`）。精度残余记 f0022/f0023（会话 Cookie 与静默丢弃 Cookie）。
- AC-0007：TICK-VALID，re_verified。导入路由只接受专用导入端口（`cdp_automation.py:307-315` + `asgi_app.py:1068-1075` + `control_server.py:1050-1056`），缺失或非回环 Host 拒绝，专用端口在 compose 只发布到宿主 `127.0.0.1`（`compose.core.yaml:50`）；鉴权为管理员会话+Origin+CSRF 或一次性令牌（令牌在 `create_job` 前原子消费）；明文 Cookie/密码只落 0700 workspace 与 0600 临时文件，报告/绑定/checkpoint/WAL 仅含计数；上传分块落盘后清理。接入可达性缺陷记 f0020/f0021。

coverage = 7 / 7
reviewed_scope: 669e8e03ab947e1e
verdict: FAIL

## Round 4 (2026-12-08T19:31:23+08:00)

- task：`t0177_chrome_profile_import_binding`
- spec：`docs/specs/chrome_data_import.md`
- diff_anchor：`274b3bc108f619edba1c3cd21e6074b61542346d`
- target：`git diff 274b3bc108f619edba1c3cd21e6074b61542346d`（全量重审；范围排除 `t0354` 草稿）
- round：4
- reviewed_scope: `d56697e89740a6ca`

本轮独立实测：真实 Chrome `158.0.8127.108` 跑新 `_cookie_param` 的四种形态（host-only `url`、`domain`、`sourcePort=-1`、`SameSite=None`+insecure），并复跑全量门禁（`tests/unit` 670 passed / 34 subtests、`tests/integration` 21 passed）。

### Round 3 finding 复核

|finding|status|证据|
|---|---|---|
|t0177_code_f0020|已修|接入面按调用方拆分：仅 `POST /api/v1/import-jobs` 包提交走专用导入端口 + 回环 Host（`asgi_app.py:1064-1080`、`control_server.py:1051-1101`），令牌签发/作业列表与详情/取消/绑定列表与详情/解绑改为主管理同源 API，只要求管理员会话 + 写操作 CSRF/Origin（`control_server.py:1031-1048` 及 `1104-1250` 各路由），浏览器调用为同源、不再需要 CORS。绑定列表路由长度判定修正为 `len(parts) == 3`（`control_server.py:1251-1280`），`GET /api/v1/import-bindings` 实际可达。`test_admin_import_control_plane_lives_on_main_origin` 覆盖主源签令牌/读作业/读绑定与令牌不可读；spec 4.1、`DOCKER_DEPLOYMENT.md:101-105`、architecture 4.5 明确「原生导出器提交包、浏览器只签令牌与查看」，并登记 `t0353` 依赖。|
|t0177_code_f0021|已修|`peer_loopback_required()` 与 `client_host` 全链路删除（全仓无残留引用），可达性只剩「仅发布宿主 `127.0.0.1` 的专用端口 + 强制回环 Host」；`compose.core.yaml:29-34, 44-50` 不再注入 `CBROWSER_BIND_ADDR`、导入端口固定 `127.0.0.1:${CBROWSER_IMPORT_PORT}`；原「回环 bind → 非回环 peer 403」用例删除，改为「导入端口 + 回环 Host 即 201」，并新增 `test_compose_publishes_import_port_on_host_loopback_only`。主入口收回 `127.0.0.1` 不再影响导入。|
|t0177_code_f0022|已修|`docs/specs/chrome_data_import.md:26` 数据矩阵与 `chrome_import_offline.py:208-209` 注释明确：无过期 Cookie 仅当前会话可用、Chrome 重启丢弃、报告按导入计数；契约已显式化，不再是隐性高估。|
|t0177_code_f0023|修不彻底|host-key 前缀分支已修并实测（`chrome_import_cdp.py:311-341`）：无前导点改传 `url`（`Storage.getCookies` 回读 domain 为 `a.example.test`，host-only 保持，未扩展到子域），带点仍传 `domain`；`sourceScheme`/`sourcePort` 被 Chrome 接受（含 `sourcePort=-1`）。但「被 Chrome 静默拒收的 Cookie 仍计 `imported`」未修，见 f0026。|
|t0177_code_f0024|已修|`cli.py:127-175` 每个听众包一层 `_run_listener`（捕获 uvicorn 的 `SystemExit`/异常 → 返回 False），`_serve_dual` 返回 1、`main` 透传；`test_serve_dual_returns_nonzero_when_a_listener_fails` 断言失败 1 / 正常 0。|
|t0177_code_f0025|已修|`DOCKER_DEPLOYMENT.md:79` 环境变量表补 `CBROWSER_IMPORT_PORT`（默认 56662，始终只发布 `127.0.0.1`，与 `CBROWSER_BIND_ADDR` 无关），并新增 3.5 导入接入说明（提交方/浏览器职责/端口变更）。|

### 新发现

#### t0177_code_f0026 - 被 Chrome 静默拒收的 Cookie 仍计 `imported`（f0023 的 b 部分未修）

- 严重度：minor
- 锚点：AC-0006（`imported` 计数精度）
- 位置：`src/backend/cbrowser/next_core/chrome_import_cdp.py:124-144`、`chrome_import_cdp.py:311-341`
- 问题：`_inject_cookies` 仍以 `result.get("success") is False` 判失败，而 `Storage.setCookies` 正常返回 `{}`、对非法 Cookie 只是不写入。实测 Chrome 158：`sameSite=None` + `secure=False` 的 Cookie（`_cookie_param` 会产出这种组合）`setCookies` 返回 `{}`，随后 `Storage.getCookies` 中不存在该 Cookie，但注入器把它计入 `imported`。同类还有导出端给出的其它引擎侧不合法组合。
- 建议：按 host 做一次 `Storage.getCookies` 回读校验（或对 `{}` 响应逐条回读），把未落库的 Cookie 计 `failed`/`inject_rejected`；这是 Round 3 f0023 建议的剩余一半。

## 结论（Round 4）

- 前轮 finding 复核：f0020、f0021、f0022、f0024、f0025 已修并复核通过（f0021 的 peer 门删除、f0020 的同源控制面拆分均有集成测试与文档闭环）；f0023 修不彻底（host-only 已修、静默丢弃计数未修，转 f0026 minor）。
- 本轮新发现：1 条（minor）
- 未进表的提示：
    - 文件过大：`control_server.py` 1977 行（较 Round 3 的 2008 略降，仍远超实现源码 800 行阈值，导入路由已可在后续切片整体搬到 `chrome_import_api.py`）；`asgi_app.py`、`state_store.py` 仍超阈值但本轮无净增。`chrome_import.py` 781 行与拆分后的三个模块均在阈值内。
    - 死代码/细节：`cdp_automation.is_loopback_address` 已无生产引用（仅 `__init__.py` 导出），peer 门删除后可一并移除；`_import_submit_guard` 的 `allow_token=False` 分支无调用方（死分支）；`config/docker/single_core/Dockerfile.core` 的 `EXPOSE 8080 56662` 硬编码默认导入端口，改 `CBROWSER_IMPORT_PORT` 后声明会陈旧（EXPOSE 仅文档性，无功能影响）。
    - 其它观察：`test_compose_publishes_import_port_on_host_loopback_only` 用 `assertNotIn('CBROWSER_BIND_ADDR: "..."')` 精确匹配字符串，若以其它默认值重新注入则漏检（测试加固属 `t0354` 方向）；`test_serve_dual...` 用 FakeServer 覆盖退出码，未覆盖「主听众正常退出、导入听众仍在跑」的收尾路径。
- 总体判断：Round 3 的两条 important（浏览器接入、peer 门误杀）已按 spec 契约彻底解决——提交面收窄为「原生导出器 + 回环专用端口 + 回环 Host + 管理员/令牌」，管理面回到同源主 API 无需 CORS，配置陷阱删除；回滚/围栏/幂等/报告与真实引擎写入路径未回归。仅余 f0026（Cookie 计数精度）一条 minor，判 PASS。
- 系统性 follow-up：已存在 `t0354`（导入失败注入测试加固），可再纳入「Cookie 落库回读校验」一项；`t0353` 需消费令牌签发与绑定查询契约。

### AC 复验方式（Round 4）

- AC-0001：TICK-VALID，re_verified。`chrome_import.py:194-236` 区分 `new`/`existing`，`existing` 只写绑定不改记录；`_require_existing_target`（394-403）按 `running/starting/stopping`+`runtime_instance_id` 拒绝并在锁内复验（225-226）；`read_bundle_header`（167）先校验后副作用（`test_bundle_header_rejects_unsupported_version_without_side_effects`）。本轮接入面拆分未触及作业语义。
- AC-0002：TICK-VALID，re_verified。seed 空间与数据无关（`chrome_import.py:197`）、平台/字体集/出口选择三条拒绝路径（405-430）、风险提示（599-615）、默认不自动启动（592-593）。拆分后提交仍走同一 `create_job`。
- AC-0003：TICK-VALID，re_verified。真实 Chrome 158 复验：持久 Cookie 跨 `Browser.close` 保留、host-only 经 `url` 保持主机级（`chrome_import_cdp.py:311-341`）、localStorage/IndexedDB 落盘、新库 History 完整 v70 保留；书签去重、历史追加、偏好白名单、Linux `v10` 密码用例在册。会话 Cookie 语义已按 spec 显式声明（f0022），静默拒收计数记 f0026。
- AC-0004：TICK-VALID，re_verified。锁内建恢复点与复验（`chrome_import.py:225-231`）、目标级回滚且无旧目录时无残留（742-745）、持久幂等 + `writer_epoch`/`job_interrupted`（`state_store.py:196-207`、`chrome_import.py:311-352`）、围栏与 start/stop/delete/reset 锁内互斥（`sandbox_zygote.py:357-373, 665-680`、`control_server.py:1002-1028, 1605-1615`）、取消释放围栏与 staging。
- AC-0005：TICK-VALID，re_verified。绑定持久化（`ImportSourceBinding` + checkpoint/WAL）、成功路径写 `last_imported_at`/`type_counts`（`chrome_import.py:658-686`）、默认 reject 与显式 `create`/`rebind`（467-484）、同源重复导入更新同一环境；解绑改到主管理同源 API（`control_server.py:1211-1250`，DELETE 需会话+CSRF）后仍「保留环境与数据」，`test_admin_import_control_plane_lives_on_main_origin` 覆盖读路径。
- AC-0006：TICK-VALID，re_verified。逐类型 `imported`/`skipped`/`failed` 与稳定原因码（`chrome_import_bundle.py:128-183`）、`_finalize_overall`（631-646）区分 `complete`/`partial`/`failed`、单类型失败不阻断；CDP 失败按 `inject_failed` 计数。残余精度问题仅 f0026（引擎静默拒收）。
- AC-0007：TICK-VALID，re_verified。提交端点只接受专用导入端口（`asgi_app.py:1064-1080`、`control_server.py:1051-1101` + `cdp_automation.py:289-315`）与回环 Host（缺失即 403），端口在 compose 仅发布到宿主 `127.0.0.1`；鉴权为管理员会话+Origin+CSRF 或一次性令牌（提交前原子消费）；明文 Cookie/密码仅落 0700 workspace 与 0600 临时文件，报告/绑定/checkpoint/WAL 仅计数；上传分块落盘后清理。管理端点同源、无跨源暴露。

coverage = 7 / 7
reviewed_scope: d56697e89740a6ca
verdict: PASS
