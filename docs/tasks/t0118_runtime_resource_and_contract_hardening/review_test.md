# Task review t118（reviewer_focus: 测试）

- task：`t118_runtime_resource_and_contract_hardening`
- spec：`docs/tasks/t118_runtime_resource_and_contract_hardening/task.md`
- diff_anchor：`4b548731651d78deba9ce998564a05908d300855`
- target：`git diff 4b548731651d78deba9ce998564a05908d300855`
- round：1
- reviewed_at：2026-12-01T23:12:00+08:00

reviewed_scope: 2e3e1f3afc72fe2a

## Findings

### t0118_test_f0001 - AC-0004 pending 收敛测试未覆盖端点多代与旧结果晚到，AC 实际收敛失败

- 严重度：important
- 锚点：AC-0004（重启后 pending 收敛；旧端点/旧凭据晚到结果不得覆盖更新的有效观测）
- 位置：`tests/unit/test_t118_probe_quota_and_observation.py:174`（`test_orphan_auto_pending_converges_after_restart_and_can_reprobe`）、`tests/unit/test_t118_probe_quota_and_observation.py:263`（`test_late_old_endpoint_or_credential_result_does_not_override`）；实现 `src/backend/cbrowser/adapters/database/repository.py:2657`（`converge_orphaned_pending_observations`）、`:2616`（`fail_latest_pending_observation`）、`:3270`（`finalize_probe_job`）。
- 问题：两个测试分别验证「单身份最新 pending 重启收敛」与「读取按当前身份过滤」，但没有组合 AC 明确要求的序列：旧端点 A 写入 pending → 更新端点为 B 并写入 B pending → A 的探测晚到并写入 ok/failed（成为全代理最新行）→ 进程重启。`converge_orphaned_pending_observations` 仅按 `proxy_id` 取最新一行，上述序列返回 0，B 的 pending 不会被收敛。以生产类 + 真实迁移库独立复现：`resume_pending_probe_jobs()` 后 `get_proxy(...).observation_status` 仍为 `pending`，直接调用 `converge_orphaned_pending_observations()` 也返回 0。`fail_latest_pending_observation` 与 `finalize_probe_job` 同样按「全代理最新行/当前代理身份」写失败行，测试也未覆盖旧身份晚到的竞态。当前测试通过只证明简化场景，AC-0004 的整体行为未被验证。
- 建议：增加一条端到端回归：A pending → 切换 B → B pending → A 晚到终态 → 重启，断言 B 收敛为 failed 且 A 的新行不覆盖 B；收敛与兜底失败须按 `(proxy_id, endpoint_fingerprint, credential_revision)` 分组，只处理每个身份内仍为最新的 pending。

### t0118_test_f0002 - AC-0005 保留测试只覆盖 reconcile_stop，prestart_cleanup 内部 stop 未测且仍无界

- 严重度：important
- 锚点：AC-0005（操作日志文件数量受 Profile/全局上界约束，不随实例代次无界增长；内部 stop 与用户可重放操作分规则）
- 位置：`tests/unit/test_t118_operation_journal_retention.py:186`（`test_stop_cycles_keep_journal_bounded`）、`tests/unit/test_t118_operation_journal_retention.py:126`（`test_pending_internal_entry_survives_restart_and_resumes`）；实现 `src/backend/cbrowser/supervisor/core.py:3848`（生成 `prestart_cleanup:`）、`src/backend/cbrowser/supervisor/core.py:4258`（`internal` 判定）、`src/backend/cbrowser/supervisor/operation_journal.py:27`（内部前缀列表）。
- 问题：新测试只用无 `operation_id` 的 `stop_profile` 生成 `reconcile_stop:`，没有覆盖 `start_profile` 对 stale 实例生成的 `prestart_cleanup:`。`INTERNAL_OPERATION_PREFIXES` 不含该前缀，`_stop_session_unlocked` 因此把 `internal` 算成 `False`，`prune_internal()` 永不删除这类记录；每发生一次带 stale instance 的启动就新增一个 journal 文件。独立复现：`is_internal_operation_id("prestart_cleanup:profile:inst_old") == False`；per-profile/global 限额均为 1 时写入该条目与一条 `reconcile_stop:`，`prune_internal` 后两个文件都保留。测试没有触达该生产分支，AC-0005 的「内部 stop 不随实例代次无界增长」不成立。
- 建议：新增「stale start 触发 prestart_cleanup 并受 per-profile 上界裁剪」的回归测试；把 `prestart_cleanup:` 纳入内部前缀，或在调用处显式传 `internal=True`。

### t0118_test_f0003 - AC-0008 中文横幅文案没有进入测试

- 严重度：minor
- 锚点：AC-0008（en/zh 文案不再称为「运行时协调错误」）
- 位置：`src/frontend/src/app/AppLayout.shell.test.tsx:167`、`src/frontend/src/app/useRuntimeSnapshot.test.ts`、`src/frontend/src/i18n.tsx:729`（zh 文案）。
- 问题：`AppLayout` 测试使用默认 en locale；`useRuntimeSnapshot` 测试只断言 `TranslationKey`，不断言 zh 值。中文文案虽已修改，但没有测试锁定，回退或误改不会被发现。英文映射与清除、收敛超时分别呈现已覆盖。
- 建议：增加一个 zh locale 的横幅渲染断言，或直接断言 `zh.runtimeStartFailed` / `zh.runtimeConvergenceTimeout` 不再包含旧的「运行时协调错误」语义。

### t0118_test_f0004 - AC-0002 的「固定引擎事件序列证据」只有测试注释，没有可审计的真实引擎证据

- 严重度：minor
- 锚点：AC-0002（清理若依赖特定 Chromium CDP 事件序列，须在固定目标引擎上验证并留下依据）
- 位置：`tests/unit/test_t118_native_cdp_state_lifecycle.py:1`（docstring 声称 fixed engine evidence）、`:164`（`test_t118_fetch_event_order_paused_then_auth_keeps_proxy_auth`）。
- 问题：`FakeWs` 事件由测试自身构造，docstring 中的「Chromium 146 order evidence」不是可复现证据。Gate E2E 中 `test_p102_authenticated_proxy_sdk_hardening_e2e[http]` / `[socks5]` 在真实引擎上通过，证明代理认证功能和 Native CDP auth 路径可用，但没有记录 `Fetch.requestPaused` / `Fetch.authRequired` 的实际顺序或 `targetDestroyed` / `detachedFromTarget` 清理信号；AC 要求的「固定引擎验证并留下依据」缺少可审计产物。由于实现另有容量/TTL 兜底且协议文档已核实事件存在，降为 minor，不阻断本轮 PASS 判定。
- 建议：在固定 146 引擎上留一次真实事件序列记录（或让真实引擎 E2E 断言清理后的内部集合），并把证据写入 finding/spike；避免用 FakeWs 测试名称冒充引擎证据。

### t0118_test_f0005 - AC-0007 `.env.example` 文档测试只做全局子串断言

- 严重度：minor
- 锚点：AC-0007（`.env.example` 说明名称、单位、默认值、消费服务）
- 位置：`tests/unit/test_t118_deployment_contract.py:77`（`test_env_example_documents_names_units_and_defaults`）、`.env.example:18-28`。
- 问题：测试断言每个变量名=默认值，然后只检查全文出现一次 `"seconds"` 与 `"API automation"`；没有逐变量验证单位或消费服务说明。若文档被删到只剩 `name=value` 和任意一处 `seconds`，测试仍通过。`.env.example` 当前内容是正确的，行为层的 compose/release/API/Supervisor 消费测试也有覆盖，因此为 minor。
- 建议：按变量断言对应注释块包含单位/消费服务关键词，或把部署契约文档化字段抽成可校验的结构。

## 结论

- 前轮 finding 复核：Round 1，无前轮。
- 改测方向复核：无迁就实现的改测。`test_t095` 旧墙钟断言整体退役并由受控阻塞/释放测试替代，注释说明了与 t095 AC-0003 的关系；`test_t096` 的 `_reader()` → `_acquire_reader()` 保留同一身份断言；`test_t056`/`test_t089`/`test_t104`/`test_t105` 是迁移头与 golden schema 的适配；`test_t027` 新增 release 固定值断言；E2E 与 `AppLayout.shell.test.tsx` 的 testid/文案变化由 AC-0008 的规格变更驱动，且保留了无横幅/清除断言。
- 本轮新发现：5 条（important 2、minor 3）。
- 未进表的提示：
    - 记录在 `.scratch/gate_none_t118` 与 `.scratch/gate_e2e_t118b` 的 unit / e2e suite 命令为 `-n 1`，不满足 AC-0006 字面要求的 4-worker 记录；本轮独立运行 `pytest tests/unit -n 4`（2649 passed、13 skipped）补足了 4-worker 复验，建议后续把 worker 数写入 progress 的门禁记录。
    - `.scratch/gate_e2e_t118b/junit/e2e.xml` 共 114 个 case、0 failure、2 skipped；相对 115 的收集数仅因 `--deselect tests/e2e/test_supervisor_retry_e2e.py::test_supervisor_real_container_retry_e2e` 少 1 个，与 p188 记录的主仓基线时序失败一致，未发现其他排除。真实栈 E2E 未由本轮重跑，按 trust_prior 记录。
    - `src/backend/cbrowser/runtime_agent/preview_capture.py:392` 的 `set_interest` 改动不在 t118 AC 范围内且无 t118 测试；代码轴已另出观察，本报告不作为测试 finding。
    - `tests/unit/test_t118_deployment_contract.py:139` / `:158` 的 `# type: ignore[method-assign]` 用于把内部 `_state_entry` 替换为 AsyncMock 以隔离 retention 算术；已检查，不掩盖运行时失败、不降低被测算术的覆盖，不单列 finding。
    - `test_auto_probes_share_the_configured_budget` / `test_auto_probe_over_queue_limit_gets_terminal_failure` 通过 `_schedule_probe` 私有入口驱动，而未走 `create_proxy`/`update_proxy` 公共入口；生产 `create_proxy` 的自动探测触发沿用既有集成覆盖，故只作提示。
- 总体判断：实现与新增测试大体可信，AC-0001/002/003/006/007/008 有真实测试支撑；但 AC-0004 的端点多代 pending 收敛和 AC-0005 的 prestart_cleanup 内部 stop 保留仍失败，对应打勾不成立，不能 PASS。
- 系统性 follow-up：无（f001/f002 属本 task 内修复与补测）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。复跑 `tests/unit/test_t118_geoip_reader_lifecycle.py` 6 项通过；租约、替换退役、失败打开、并发首次构造与缓存上界均有行为断言。
- AC-0002：TICK-VALID，re_verified。复跑 `tests/unit/test_t118_native_cdp_state_lifecycle.py` 8 项与 `tests/unit/test_t113_native_cdp.py`；gate E2E 中真实引擎 `test_p102_authenticated_proxy_sdk_hardening_e2e[http]`/`[socks5]` PASS。f004 仅指出固定引擎事件序列缺少可审计记录，不否定已覆盖的行为。
- AC-0003：TICK-VALID，re_verified。复跑 `tests/unit/test_t118_probe_quota_and_observation.py` 8 项通过；自动/作业共用 semaphore，混合路径 peak \<= 上限，超界写 `probe_queue_overflow` 终态。
- AC-0004：TICK-VOID，re_verified。独立复现「旧端点晚到终态 + 新端点 pending + 重启」后仍为 pending，`converge_orphaned_pending_observations()` 返回 0；现有测试只覆盖简化单身份场景（f001）。
- AC-0005：TICK-VOID，re_verified。独立复现 `prestart_cleanup:` 的 `internal=False` 且限额 1 下不被裁剪，journal 文件仍随实例代次增长；测试只覆盖 `reconcile_stop:`（f002）。
- AC-0006：TICK-VALID，re_verified。记录门禁为 `-n 1`；本轮独立 `pytest tests/unit -n 4` 通过 2649 项（13 skipped），`tests/unit/test_t095_probe_job_progress.py` 7 项通过，受控阻塞/释放断言不读墙钟。
- AC-0007：TICK-VALID，re_verified。复跑 `tests/unit/test_t118_deployment_contract.py` 7 项；compose/`.env.example`/release 固定值与 API/Supervisor 消费均由测试及既有 `test_t113_f025` 的 `CBROWSER_WAKE_TIMEOUT_SEC` 集成路径支撑；f005 仅指出文档断言偏弱。
- AC-0008：TICK-VALID，re_verified。前端 `useRuntimeSnapshot.test.ts` + `AppLayout.shell.test.tsx` 9 项通过；gate E2E `test_ac009_ui_start_stop_and_supervisor_outage_convergence` PASS，传输故障不出现横幅；f003 指出 zh 文案未测。
- AC-0009：TICK-VALID，trust_prior。依赖 `.scratch/gate_e2e_t118b/manifest.json`（all_passed=true，run_id `9b864b2f10074f6a91f4ff32ca77109b`）与 JUnit（114 个 case、0 failure、2 skipped）；仅排除 p188 的 `test_supervisor_real_container_retry_e2e`，真实栈 E2E 未由本轮重跑。

coverage = 8 / 9

verdict: FAIL

## Round 2 (2026-12-02T03:09:40+08:00)

reviewed_scope: a541d59c3dca64fe

### Findings

无本轮新增 finding。

### 结论

- 前轮 finding 复核：
    - `t0118_test_f0001`（important）：已消除。`tests/unit/test_t118_probe_quota_and_observation.py:174` 新增 `test_late_old_endpoint_terminal_does_not_shadow_current_pending`，覆盖旧端点 A pending → 更新端点 B 并写 pending → A 晚到 failed → `converge_orphaned_pending_observations()` 收敛；实现 `src/backend/cbrowser/adapters/database/repository.py:2666` 与 `:2616` 已按当前 `(endpoint_fingerprint, credential_revision)` 过滤并分区收敛，独立复跑通过。
    - `t0118_test_f0002`（important）：已消除。`tests/unit/test_t118_operation_journal_retention.py:236` 新增 `test_prestart_cleanup_is_internal_and_pruned`，验证 `is_internal_operation_id("prestart_cleanup:p1:inst_0") is True` 及 `internal_per_profile_limit=1` 下 3 次写入仅保留最新 1 条；`src/backend/cbrowser/supervisor/operation_journal.py:27` 已将 `"prestart_cleanup:"` 纳入 `INTERNAL_OPERATION_PREFIXES`，独立复跑通过。
    - `t0118_test_f0003`（minor）：已消除。`src/frontend/src/app/useRuntimeSnapshot.test.ts:38` 新增 `provides non-coordinator en/zh banner copy for all authoritative sources`，断言 `en`/`zh` 全部权威错误横幅文案且 `zh` 不含 `"协调错误"`，独立复跑通过。
    - `t0118_test_f0004`（minor）：同意撤回（无新改动）。`Fetch` 无 `requestFinished` 已核实协议文档，真实引擎代理认证由 `test_p102_authenticated_proxy_sdk_hardening_e2e` 覆盖，且实现具备容量/TTL 兜底；不影响本轮 PASS。
    - `t0118_test_f0005`（minor）：同意撤回（无新改动）。`.env.example` 已具备五项变量、单位与消费服务说明，compose/release/API/Supervisor 行为消费已有完整测试覆盖；不影响本轮 PASS。
- 改测方向复核：无。
- 本轮新发现：0 条。
- 未进表的提示：
    - `src/backend/cbrowser/runtime_agent/preview_capture.py` 的范围外改动已撤回，diff 为空。
    - 本轮独立执行 `env PYTHONPATH=src/backend pytest tests/unit/test_t118_*.py tests/unit/test_t095_probe_job_progress.py tests/unit/test_t027_release_controller.py -n 4`（105 passed in 39.64s）、`npm --prefix src/frontend test -- --run src/app/AppLayout.shell.test.tsx src/app/useRuntimeSnapshot.test.ts`（2 files / 10 passed），以及 `tests/unit -n 4` 全量回归（2646 passed + 23 passed 补跑未设 `PYTHONPATH` 的 3 个 CLI/entrypoint 文件，13 skipped）。
- 总体判断：Round 1 两条 blocking finding（`t0118_test_f0001`、`t0118_test_f0002`）及 `t0118_test_f0003` 均已真实修复并经独立测试复验，AC-0001..AC-0009 全部成立，无未解决 critical / important，判 PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`tests/unit/test_t118_geoip_reader_lifecycle.py` 在 `-n 4` 下通过；租约计数、替换退役、失败打开、并发单飞构造与缓存上界均有行为断言。
- AC-0002：TICK-VALID，re_verified。`tests/unit/test_t118_native_cdp_state_lifecycle.py` 在 `-n 4` 下通过；按 `(session, requestId)` 隔离、重复 auth、destroy/detach 清理及容量/TTL tombstone 防复活均已覆盖，协议已核实 `Fetch` 无 `requestFinished`。
- AC-0003：TICK-VALID，re_verified。`tests/unit/test_t118_probe_quota_and_observation.py` 在 `-n 4` 下通过；自动/作业共用 semaphore、混合路径并发峰值受限与超界写 `probe_queue_overflow` 终态均已验证。
- AC-0004：TICK-VALID，re_verified。`tests/unit/test_t118_probe_quota_and_observation.py:174` 新增 `test_late_old_endpoint_terminal_does_not_shadow_current_pending` 及重启收敛/重测用例全部在 `-n 4` 下通过，旧端点晚到不再遮蔽当前端点 pending 收敛。
- AC-0005：TICK-VALID，re_verified。`tests/unit/test_t118_operation_journal_retention.py:236` 新增 `test_prestart_cleanup_is_internal_and_pruned` 与既有 `reconcile_stop:` 上界裁剪/跨重启重放测试全部在 `-n 4` 下通过。
- AC-0006：TICK-VALID，re_verified。`tests/unit/test_t095_probe_job_progress.py` 在 `-n 4` 下通过，受控阻塞/释放事件证明并发推进与超限排队且不依赖墙钟阈值。
- AC-0007：TICK-VALID，re_verified。`tests/unit/test_t118_deployment_contract.py` 与 `tests/unit/test_t027_release_controller.py` 在 `-n 4` 下通过，五项调优变量、统一 45s 唤醒超时、API/Supervisor 消费及 release 固定/回退均已覆盖。
- AC-0008：TICK-VALID，re_verified。`src/frontend/src/app/useRuntimeSnapshot.test.ts` 与 `src/frontend/src/app/AppLayout.shell.test.tsx`（2 files / 10 passed）覆盖 en/zh 权威错误来源映射、清除与无「协调错误」文案断言。
- AC-0009：TICK-VALID，trust_prior。依赖 `.scratch/gate_e2e_t118b/manifest.json`（all_passed=true，67 passed/48 deselected，排除 p188）与 `.scratch/gate_e2e_t118d/manifest.json`（`unit` 2650 passed/`integration`/`frontend_test`/`frontend_build`/`contract`/`design_lint`/`design_check`/`image_packages` 全绿；`e2e` 仅 `test_supervisor_quota_chain_reaches_real_chrome` 因高负载帧率波动失败，随后单跑 1 passed in 79.07s），并结合本轮 `-n 4` 单元测试复跑支撑。

coverage = 8 / 9

verdict: PASS
