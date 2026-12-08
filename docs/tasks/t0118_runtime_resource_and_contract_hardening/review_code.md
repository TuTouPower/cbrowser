# Task review t118（reviewer_focus: 代码）

- task：`t118_runtime_resource_and_contract_hardening`
- spec：`docs/tasks/t118_runtime_resource_and_contract_hardening/task.md`
- diff_anchor：`4b548731651d78deba9ce998564a05908d300855`
- target：`git diff 4b548731651d78deba9ce998564a05908d300855`
- round：1
- reviewed_at：2026-12-01T22:55:21+08:00

reviewed_scope: 2e3e1f3afc72fe2a

## Findings

### t0118_code_f0001 - pending 收敛与回退终态按“全代理最新行”而非端点身份选择，重启后新端点 pending 可永久悬挂

- 严重度：important

- 锚点：AC-0004 违反；重启后 pending 未收敛，且旧端点晚到终态行会遮蔽新端点的 pending。

- 位置：`src/backend/cbrowser/adapters/database/repository.py:2657`（`converge_orphaned_pending_observations`）、`src/backend/cbrowser/adapters/database/repository.py:2616`（`fail_latest_pending_observation`），调用侧 `src/backend/cbrowser/services/profile_service.py:2195`。

- 问题：收敛查询仅按 `proxy_id` 分区取“全代理最新一行”，没有按 `(endpoint_fingerprint, credential_revision)` 分组。可复现序列：

    1. 旧端点 A 的自动探测先写入 pending（T0），随后在信号量上排队；
    2. 更新端点为 B，写入 B pending（T1）并为 B 调度自动探测；
    3. A 的探测在更新后完成，写入 A 的 ok/failed 行（T2，晚于 B pending）；
    4. 进程在 B 自动探测执行前重启。B 自动探测没有持久 job 可恢复；`converge_orphaned_pending_observations` 看到的最新行是 A 的终态行，于是返回 0，不收敛 B pending。`get_proxy` / `list_proxies` 又按当前 B 身份过滤，命中的最新 B 行仍是 pending，UI 永久显示 pending。

    已用真实迁移库复现：依次写入 A pending、更新到 B、写入 B pending、写入 A ok 后调用 `converge_orphaned_pending_observations()`，返回 `0`，随后 `get_proxy`/`list_proxies` 均返回 `observation_status="pending"`。同类问题存在于 `fail_latest_pending_observation`：旧身份探测的兜底失败会对“当前最新 pending”追加失败行；`finalize_probe_job`（`repository.py:3270`）也直接使用当前代理身份写失败行，可能把另一代在途 pending 提前终态化。

- 建议：收敛时按 `(proxy_id, endpoint_fingerprint, credential_revision)` 分区，只收敛每个身份内仍为最新且 pending 的行；`fail_latest_pending_observation` / `finalize_probe_job` 接受并校验探测所属的 fingerprint/revision（或只更新该身份的最新 pending）。补一条“旧端点终态晚到 + 新端点 pending + 重启”的回归测试。

### t0118_code_f0002 - `prestart_cleanup:` 未登记为内部操作，内部 stop 日志仍可无界增长

- 严重度：important
- 锚点：AC-0005 违反；内部 stop（stale start 清理）不遵守 Profile/全局保留上界。
- 位置：`src/backend/cbrowser/supervisor/operation_journal.py:27`（`INTERNAL_OPERATION_PREFIXES`）、`src/backend/cbrowser/supervisor/core.py:3847`（生成 `prestart_cleanup:{profile}:{stale_instance}`）、`src/backend/cbrowser/supervisor/core.py:4258`（`internal` 判定）。
- 问题：`prestart_cleanup:` 是 Supervisor 在 start 路径发现的 stale sandbox 清理操作，属于内部生成 stop；但它不在内部前缀列表中，`_stop_session_unlocked` 计算出 `internal=False`，journal 记录写为 `"internal": false`。`prune_internal()` 永不删除该记录，每发生一次带 stale instance 的启动就永久新增一个 `control/operations/*.json`，文件数随实例代次无界增长。与此同时，旧格式的 `prestart_cleanup` 记录因缺少 `operation_id` 被 `_record_internal` 判为内部并会被裁剪，新旧记录规则相反。已确认 `is_internal_operation_id("prestart_cleanup:p:i") == False`，其余 `reconcile_stop:` / `reconcile_normal_exit:` / `retry_cleanup:` 均为 `True`。
- 建议：把 `prestart_cleanup:` 加入内部前缀（或在 `_stop_session_unlocked` 调用处显式传 `internal=True`），并新增“stale start 清理条目受 per-profile 上界裁剪”的回归测试。

### t0118_code_f0003 - 预览兴趣重复置忙不再唤醒采集循环，属 t118 范围外行为改动

- 严重度：minor
- 锚点：范围外改动（spec 非范围将预览投递生命周期归 t117）；行为轻微变化且无本 task 测试。
- 位置：`src/backend/cbrowser/runtime_agent/preview_capture.py:392`（`set_interest`）。
- 问题：改动前每次 `set_interest(True)` 都会 `self._wake.set()`；现在只有 `False -> True` 变化才唤醒。Supervisor 在每次 preview 兴趣 TTL 续期时都会下发 `active=True`，此前会立即触发一次采集，现在要等 `CAPTURE_INTERVAL_SEC`（15s）轮询。该行为改动既非 t118 AC 要求，也无对应测试，且 spec 明确预览投递主要语义不在本 task 范围。
- 建议：撤回该改动，或将其拆到 t117 并以测试/规格说明其必要性。

### t0118_code_f0004 - `prune_internal` 对语法有效但非对象的 JSON 文件抛未捕获 `AttributeError`，可使 Supervisor 启动失败

- 严重度：minor
- 锚点：健壮性/错误处理缺陷；文档声明不可读文件留给 `lookup` 隔离，实际新代码会中断构造。
- 位置：`src/backend/cbrowser/supervisor/operation_journal.py:171`。
- 问题：`json.loads()` 可以返回 list/null/标量，随后 `record.get("request")` 抛出 `AttributeError`，不在 `except (OSError, ValueError, TypeError, UnicodeError)` 中；`OperationJournal.__init__` 调用 `prune_internal()`，因此一个内容为 `[]` 的 `*.json` 会直接使 Supervisor 启动失败，而 `lookup` 对同类文件会以 `TypeError` 隔离为 corrupt。实测构造 `[ ]` 后 `OperationJournal(dir)` 抛 `AttributeError: 'list' object has no attribute 'get'`。正常原子写只会产生对象，触发概率低，但违背本方法“坏文件留给 lookup 隔离”的契约。
- 建议：解析后先 `isinstance(record, dict)` 校验，非对象则跳过或交给 quarantine；补测试。

### t0118_code_f0005 - `_handle_event` 圈复杂度超阈值且本 task 继续增加分支

- 严重度：minor
- 锚点：维护性（圈复杂度 ≥15，且本 task 增加分支）；非阻断，仅提示拆分。
- 位置：`src/backend/cbrowser/runtime_agent/native_cdp.py:409`（`_handle_event`）。
- 问题：手算近似 McCabe 约 19（基数 1，约 18 个分支点：targetDestroyed/detached、proxy_auth、attachedToTarget、authRequired 的 cancelled/attempted 分支、requestPaused 的 session 门控与 attempted 分支及多重 `isinstance` 短路）。本 task 新增了 session 门控、detached 分支与认证终态分支，使该函数同时承载 CDP 会话簿记和代理认证状态机。另 `_handle_event` 顶部 `Target.targetDestroyed` / `Target.detachedFromTarget` 分支当前仅由 `_recv_loop` 直接处理，属于不可达分支（除非未来改调用图）。
- 建议：拆为 `_handle_target_event` / `_handle_fetch_event`（或至少把 authRequired/requestPaused 状态迁移提取为独立方法），并删除不可达的 target 分支；不阻断本 task。

## 处置

|finding_id|severity|disposition|
|---|---|---|
|t0118_code_f0001|important|待实现方处置，建议修复后重审|
|t0118_code_f0002|important|待实现方处置，建议修复后重审|
|t0118_code_f0003|minor|待实现方处置（建议撤回或转 t117）|
|t0118_code_f0004|minor|待实现方处置（建议补健壮性处理）|
|t0118_code_f0005|minor|待实现方处置（建议拆分）|

## 结论

- 前轮 finding 复核：Round 1，无前轮。
- 本轮新发现：5 条（important 2、minor 3）。
- 未进表的提示：
    - 文件过大（本 task 触及实现源）：`src/backend/cbrowser/supervisor/core.py` 4681 行、`src/backend/cbrowser/adapters/database/repository.py` 3359 行、`src/backend/cbrowser/services/profile_service.py` 2546 行、`src/backend/cbrowser/adapters/database/models.py` 678 行、`src/backend/cbrowser/runtime_agent/native_cdp.py` 638 行、`src/backend/cbrowser/shared/egress.py` 531 行、`src/backend/cbrowser/runtime_agent/preview_capture.py` 489 行；均超过 400/800 阈值，按规则不进 finding 表。未发现这些文件膨胀直接导致的可观测缺陷。
    - 圈复杂度：`native_cdp._handle_event` 已单列 f005；`egress._acquire_reader`、`operation_journal.prune_internal` 手算约 11–13，结论提示拆分，不单独出 finding。
    - 范围外观察：`CBROWSER_STOP_JOURNAL_PER_PROFILE` / `CBROWSER_STOP_JOURNAL_GLOBAL` 与 `CBROWSER_PROBE_QUEUE_LIMIT` 在代码中可读，但未进入 `compose.yaml` / `.env.example`，标准部署路径无法通过 `.env` 调整；此外作业成员探测的排队上界由冻结 job 规模界定，没有独立全局队列上限。两者未被 AC-0003/AC-0005 字面要求判为 blocking，建议 finalization 或后续 task 明确口径。
    - `.scratch/gate_none_t118` 与 `gate_e2e_t118b` 的 unit suite 记录为 `-n 1`；AC-0006 的 4-worker 证据由本轮独立 `pytest ... -n 4` 复跑补足，门禁证据归属请 test reviewer 复核。
    - `_record_pending_observation(endpoint=...)` 的参数实际未使用（内部重新查询当前 endpoint），当前行为一致但容易误读，建议清掉参数或使用它。
- 总体判断：实现大体覆盖 t118 资源与契约目标，但 AC-0004 的 pending 收敛在端点多代场景下仍会永久悬挂，AC-0005 仍存在内部 stop 日志无界增长路径，不可 PASS。
- 系统性 follow-up：无（f001/f002 属本 task 内修复；F003 若保留建议转 t117）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。复跑 `tests/unit/test_t118_geoip_reader_lifecycle.py` 5 项通过；代码确认租约计数、替换退役、失败打开与缓存上界。
- AC-0002：TICK-VALID，re_verified。复跑 `tests/unit/test_t118_native_cdp_state_lifecycle.py` 6 项及 `test_t113_native_cdp.py`；代码确认 (session,request) 有界 auth 状态、target/detach 清理与迟到不复活。
- AC-0003：TICK-VALID，re_verified。复跑 `test_t118_probe_quota_and_observation.py`；自动/作业共享同一 semaphore，自动准入上界 `concurrency+queue_limit`，超界写 `probe_queue_overflow` 且不静默丢任务。
- AC-0004：TICK-VOID，re_verified。独立复现：旧端点终态行晚于新端点 pending 时，启动收敛返回 0，新端点 pending 永久保留（f001），不满足“重启后 pending 收敛且旧结果不覆盖新观测”。
- AC-0005：TICK-VOID，re_verified。`prestart_cleanup:` 未列入内部前缀，`internal=False` 永不裁剪，内部 stop 文件仍随 stale start 实例无界增长（f002），不满足内部操作保留上界。
- AC-0006：TICK-VALID，re_verified。独立以 `-n 4` 重跑 `tests/unit/test_t095_probe_job_progress.py`，7 passed；受控阻塞/释放断言不依赖墙钟。
- AC-0007：TICK-VALID，re_verified。复跑 `test_t118_deployment_contract.py`；五项变量在 compose/.env.example/deploy release 中一致，wake 默认 45s 由 API 与 Supervisor 共用 `runtime_tuning`。
- AC-0008：TICK-VALID，re_verified。前端 `AppLayout.shell.test.tsx` + `useRuntimeSnapshot.test.ts` 9 passed；映射来源为后端权威 `Runtime start failed*` / `Runtime convergence deadline exceeded`，旧“协调错误”键已删除。
- AC-0009：TICK-VALID，trust_prior。依赖 `.scratch/gate_e2e_t118b/manifest.json`（all_passed=true，run_id `9b864b2f10074f6a91f4ff32ca77109b`）与 progress 记录的 67 passed E2E；本轮独立复跑了 t118 单元、t095、t113 native 与前端子集，未重跑真实栈。

coverage = 8 / 9

verdict: FAIL

## Round 2 (2026-12-02T03:06:23+08:00)

- round：2
- reviewed_at：2026-12-02T03:06:23+08:00

reviewed_scope: a541d59c3dca64fe

### Findings

本轮无新发现（0 条）。

### 结论

- 前轮 finding 复核：
    - `t0118_code_f0001`（important）：已消除。`converge_orphaned_pending_observations` 与 `fail_latest_pending_observation`（`src/backend/cbrowser/adapters/database/repository.py:2616-2730`）均已按 `ProxyModel.endpoint_fingerprint` 与 `ProxyModel.credential_revision` 过滤后再取最新行，旧端点晚到终态不再遮蔽当前端点 pending。
    - `t0118_code_f0002`（important）：已消除。`"prestart_cleanup:"` 已加入 `INTERNAL_OPERATION_PREFIXES`（`src/backend/cbrowser/supervisor/operation_journal.py:31`），`is_internal_operation_id("prestart_cleanup:...")` 返回 `True`，受 `prune_internal()` 的 per-profile 与全局上界约束。
    - `t0118_code_f0003`（minor）：已消除。`src/backend/cbrowser/runtime_agent/preview_capture.py` 的范围外改动已撤回，该文件不再出现在 `git diff` 中。
    - `t0118_code_f0004`（minor）：已消除。`OperationJournal.prune_internal()`（`src/backend/cbrowser/supervisor/operation_journal.py:173-174`）在 `json.loads` 后已增加 `if not isinstance(record, dict): continue` 校验，非对象 JSON 不再抛出 `AttributeError`。
    - `t0118_code_f0005`（minor）：仍存在（未修改）。`src/backend/cbrowser/runtime_agent/native_cdp.py` 中 `_handle_event` 圈复杂度与不可达 target 分支维持 Round 1 状态；属 `minor`，不阻断 PASS。
- 本轮新发现：0 条。
- 未进表的提示：沿用 Round 1 对实现文件规模与圈复杂度的观察（`preview_capture.py` 已撤出 diff，其余文件未发现新增可观测缺陷）。
- 总体判断：Round 1 全部 blocking finding（`t0118_code_f0001`、`t0118_code_f0002`）已核实消除，仅余 `t0118_code_f0005`（minor），全部 9 条 AC 复核成立，判定 PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。复跑 `tests/unit/test_t118_geoip_reader_lifecycle.py` 通过（54 passed 子集）；代码确认按文件身份复用、租约计数、替换退役与缓存上界。
- AC-0002：TICK-VALID，re_verified。复跑 `tests/unit/test_t118_native_cdp_state_lifecycle.py` 与 `tests/unit/test_t113_native_cdp.py` 通过；代码确认 `(session, request)` 有界 auth 状态、target/detach 清理与迟到不复活。
- AC-0003：TICK-VALID，re_verified。复跑 `tests/unit/test_t118_probe_quota_and_observation.py` 通过；自动/作业共享同一 semaphore，自动准入受显式上界约束，超界写入 `probe_queue_overflow` 且不静默丢任务。
- AC-0004：TICK-VALID，re_verified。复跑 `tests/unit/test_t118_probe_quota_and_observation.py` 通过；`converge_orphaned_pending_observations` 与 `fail_latest_pending_observation` 已按当前 `(endpoint_fingerprint, credential_revision)` 过滤，旧端点晚到终态不再遮蔽新端点 pending。
- AC-0005：TICK-VALID，re_verified。复跑 `tests/unit/test_t118_operation_journal_retention.py` 通过；`prestart_cleanup:` 已列入 `INTERNAL_OPERATION_PREFIXES`，`prune_internal()` 对非对象 JSON 安全跳过，内部 stop 文件受 per-profile/全局上界约束。
- AC-0006：TICK-VALID，re_verified。以 `-n 4` 独立复跑 `tests/unit/test_t095_probe_job_progress.py` 通过（与 t118/t113 单元子集共 54 passed）；受控阻塞/释放断言不依赖墙钟。
- AC-0007：TICK-VALID，re_verified。复跑 `tests/unit/test_t118_deployment_contract.py` 通过；五项调优变量在 compose、`.env.example` 与 `scripts/deploy.sh` 中一致，wake 默认 45s 由 API 与 Supervisor 共用 `runtime_tuning`。
- AC-0008：TICK-VALID，re_verified。复跑前端 `src/app/AppLayout.shell.test.tsx` 与 `src/app/useRuntimeSnapshot.test.ts` 通过（10 passed）；错误横幅按后端权威语义区分运行时失败与业务收敛超时，旧“协调错误”键已移除。
- AC-0009：TICK-VALID，trust_prior。依赖 `.scratch/gate_e2e_t118b/manifest.json`（all_passed=true，run_id `9b864b2f10074f6a91f4ff32ca77109b`）的真实栈 E2E 证据，结合本轮独立复跑的 54 项后端单元与 10 项前端测试通过。

coverage = 8 / 9

verdict: PASS
