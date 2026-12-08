# Task review t117（reviewer_focus: 代码）

- task：`t117_runtime_convergence_and_idle_lifecycle_root_fix`
- spec：`docs/tasks/t117_runtime_convergence_and_idle_lifecycle_root_fix/task.md`
- diff_anchor：`5432fc9287826d0973f662ada3bad3589d410097`
- target：`git diff 5432fc9287826d0973f662ada3bad3589d410097`
- round：8
- reviewed_at：2026-12-01T20:00:33+08:00

## Round 8 (2026-12-01T20:00:33+08:00)

reviewed_scope: c17f36ba4f508136

前轮报告：`.scratch/review_r7/review_code.md`（Round 7，PASS，0 条新 finding）。本轮相对 Round 7 的交付变化仅为 md_format 排版后的文档：

- `docs/specs/profile_preview.md`、`docs/specs/runtime_lifecycle.md`、`docs/specs/webrtc_remote_display.md`：段落/表格排版调整，t117 段落语义未变。
- `docs/pending/p191_t117_review_test_residual_gaps.md`、`docs/tasks/t117_runtime_convergence_and_idle_lifecycle_root_fix/progress.md`：流程记录排版（指纹排除项）。
- `src/`、`tests/`、`schemas/`、`task.md`、`docs/tasks/t117_runtime_convergence_and_idle_lifecycle_root_fix/e2e_evidence.md` 与 `.scratch/gate_e2e_final16/` 均未变；实现与 final16 证据与 Round 7 一致。

已重算审查范围指纹 `c17f36ba4f508136` 并与派审 prompt 一致；`git status` 无 reviewer 不可见的 `??` 未跟踪交付文件；已按完整 diff（含未跟踪交付文件）重新核对。三份 spec 的 t117 段落与实现/测试/AC 口径一致，排版调整未改变契约含义；契约区相对 diff_anchor 的变更仍为 2026-12-01 用户确认（AC-0004 唤醒 ≤20.0s / p189）与 AC-0002 预算记账明确化，非未确认需求变更。

### 前轮 finding 复核与 disposition

|finding_id|severity|本轮复核|依据|
|---|---|---|---|
|t0117_code_f0023|minor|已消除|`task.md` AC-0002、`docs/specs/runtime_lifecycle.md:132`、`docs/blueprint/architecture.md:291`、ADR 与实现统一为「替换每次尝试扣额度，fresh 仅失败扣额度」；`core.py:1253-1263`、`:1279-1280` 一致。|
|t0117_code_f0024|minor|已消除|`docs/specs/webrtc_remote_display.md:124` 与 `tests/e2e/test_t117_media_topology_recovery_e2e.py:338,380` 为唤醒中位数 ≤20.0 秒并注明 2026-12-01 用户确认/p189；final16 E2E pass。|
|t0117_code_f0025|minor|已消除|续期、过期、释放与 Supervisor 发送均在 `_preview_interest_lock` 内（`runtime_coordinator.py:1294-1405`）；短/长 observer 与续期用例通过。|
|t0117_code_f0026|minor|已消除|`capture_once` 按 epoch 选策略，内存 epoch 新于文件时 fail-closed 等待文件追平（`preview_capture.py:414-456`）；`test_t117_policy_file_newer_enable_overrides_stale_memory_disable` 覆盖。|
|t0117_code_f0027|minor|仍遗留（p190）|`commit_guard` 与 `write_transaction` 提交之间仍有窄窗口（`repository.py:1529-1537`，`docs/pending/p190_idle_sleep_commit_guard_atomicity.md`）；guard 失败已改为抛 `_CommitGuardFailed` 回滚，补偿 wake + 扫描防拆为第二道防线，非本轮新 blocker。|
|t0117_code_f0028|minor|已消除|AC-0002 与三处 finalization 文档、ADR、实现记账口径一致；grep 未再发现过期表述。|

### 本轮复核清单

- 零 Viewer 证明（AC-0001）：Gateway `presence` 不依赖 Agent（`gateway/server.py:372-419`），Supervisor 读取失败/首见 Gateway epoch 均返回 unknown 而非零，release 先查权威快照，旧快照由 `_consumer_revision` 丢弃（`supervisor/core.py:4386-4455`）；integration `viewer_presence` 断言与 final16 pass。
- 预算与 singleflight（AC-0002）：replacement 在 `start_stream_container` 前记账，fresh 仅实际启动失败记账（`core.py:1253-1280`）；`ensure_stream_for_consumer` 与扫描共用 `_stream_lock` 与 300s/3 次窗口；拓扑修复与空闲回收不记账；本轮定向重跑 `test_t117_lifecycle_regressions.py` 通过。
- 无需求拓扑修复（AC-0003）：扫描在 `_stream_lock` 下 `inspect/rebuild/attach`，不启动 Stream（`core.py:1738-1748,2814-2831`）；`docker_adapter.py:2080-2123` 重建后重连同一 Browser；`test_t117_scan_repairs_zero_viewer_media_topology` 通过。
- 预览策略/兴趣（AC-0005）：启动后后台从 DB/实例文件重建（`runtime_coordinator.py:907-946`），投递过期重注册；observer 独立租约聚合最大 deadline，单释放/过期不影响其他 observer（`:1294-1379`）；Supervisor 自持租约并在 `sample_resources` 到期清除（`core.py:2702-2725,4461-4489`）；Agent 按 epoch fail-closed（`preview_capture.py:414-456`）；相关 unit 通过。
- 休眠栅栏（AC-0006）：缺/陈旧 generation 的 idle_sleep 为 200 no-op（`repository.py:1478-1493`）；`commit_guard` 失败抛异常回滚（`:1529-1537`）；`decision_at` 预检 + commit 前 guard（`services/profile_service.py:1501-1555`）；Supervisor 补偿 wake 与 stopped+consumer 取消拆机（`core.py:1951-1963,3036-3164`）；慢仓库/缺代次/t113 手动意图集成用例通过。
- 单一消费者投影（AC-0007）：`_consumer_interest` 仅由 `update_consumer_interest` 写入，`handshaking`/`wants_media` 无旁路（grep 确认）；未知 presence fail-safe、释放幂等、revision 围栏；相关用例通过。
- 定向复跑：`tests/unit/test_t117_lifecycle_regressions.py` + `test_t113_idle_sleep_behavior.py` + `test_runtime_agent_preview.py` 39 passed；`test_gateway_control.py` + `test_t113_lifecycle_integration.py` + `test_t115_intent_bound_error.py` 22 passed。

### Findings

本轮无新增 finding（下一个编号自 `t0117_code_f0029` 起）。0 critical / 0 important / 0 minor。

## 结论

- 前轮 finding 复核：`f023`–`f026`、`f028` 已在当前 diff 消除；`f027` 为已登记 p190 的窄窗口，非本轮 blocker。本轮仅文档排版变化，未引入新问题。
- 本轮新发现：0 条。
- 未进表的提示：
    - 文件过大（本 task 仍净增，按规则不单独出 finding）：`src/backend/cbrowser/supervisor/core.py` 4622 行、`src/backend/cbrowser/api/runtime_coordinator.py` 1604 行、`src/backend/cbrowser/adapters/database/repository.py` 3196 行、`src/backend/cbrowser/services/profile_service.py` 2434 行、`src/backend/cbrowser/gateway/server.py` 1137 行、`src/backend/cbrowser/supervisor/docker_adapter.py` 3234 行、`src/backend/cbrowser/runtime_agent/preview_capture.py` 487 行；`tests/integration/test_t113_lifecycle_integration.py` 1242 行超测试源码 1200 阈值。
    - 圈复杂度（手算近似）：`supervisor/core.py` 的 `sample_resources` ≈20、`maybe_idle_sleep` ≈17、`_viewer_presence_signals` ≈10；本 task 仍有新增分支，建议后续拆分 presence/租约分支，复杂度本身不作为 finding。
    - 性能观察（延续 Round 4-7，不进 finding）：`_preview_interest_lock` 为全局锁，`_renew_preview_interests` 在锁内以并发 4 发送 `active=True`；Supervisor 慢/不可达时单批最长约 10s，会按 Profile 串行阻塞预览兴趣变更与 GET/POST 侧刷新。`sample_resources` 现对每个 running Profile 每轮查询 presence，较旧的「无 Stream 跳过」增加内部 RPC，但换来 AC-0001 的权威零证明，属有意取舍。
    - 真实栈：AC-0004 依赖 final16（run_id `07437c2bf44549139ac9bd5a95de5d95`，`all_passed=true`，未重跑真实栈）；p188（retry E2E 宿主计时）、p189（idle wake 本机基线）、p190（commit-await 原子性）、p191（t117 测试残余）均已登记。
    - 范围：`docs/specs/*`、`docs/blueprint/*`、`docs/pending/p188-p191` 与 `tests/e2e/test_workbench_layout.py` 的 on-demand 适配均属本 task 交付面；未发现范围外模块改动。
- 总体判断：PASS；无未解决 critical / important，AC 实现与 final16 证据成立。
- 系统性 follow-up：p188、p189、p190、p191 均已登记；本轮无新增 follow-up。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。Gateway `presence` 免 Agent 返回 socket/握手/前台/epoch（`gateway/server.py:372-419`）；Supervisor 未知/首见 epoch fail-safe、旧快照由 `_consumer_revision` 丢弃（`supervisor/core.py:4386-4455`）；释放路径先取 presence（`:2932-2945`）；相关 unit/integration 定向重跑通过。
- AC-0002：TICK-VALID，re_verified。replacement 启动前记账、fresh 仅失败记账；singleflight 与 300s/3 次窗口共享；拓扑修复与空闲回收不记账（`core.py:1155-1293,2814-2831`）；`test_t117_lifecycle_regressions.py` 定向重跑通过。
- AC-0003：TICK-VALID，re_verified。零需求扫描在 `_stream_lock` 下 `inspect/rebuild/attach`，不启动 Stream（`core.py:1738-1748,2814-2831`）；`_reconnect_browser_to_media_network` 重建后重连同一 Browser（`docker_adapter.py:2080-2123`）；`test_t117_scan_repairs_zero_viewer_media_topology` 通过。
- AC-0004：TICK-VALID，trust_prior。依赖 `.scratch/gate_e2e_final16/manifest.json`（run_id `07437c2bf44549139ac9bd5a95de5d95`，`all_passed=true`）与 JUnit：`test_t117_zero_viewer_media_network_loss_and_gateway_reattach`、`test_t117_idle_wake_first_frame_three_samples` 均 pass；断言逐故障首帧 ≤20s、3 健康 Viewer 中位数 ≤5s、固定 IPAM/IPRange/Gateway 端点、单 Stream、IPC/X11/Pulse、Browser PID 不变、wake 中位数 ≤20s（p189）；本轮未重跑真实栈。
- AC-0005：TICK-VALID，re_verified。API 按 `session.id` 独立 observer 租约并聚合最大 deadline（`runtime_coordinator.py:1294-1405`），单个释放/过期不影响其他 observer；Supervisor 保存绝对到期并在 `sample_resources` 到期清除（`core.py:2702-2725,4461-4489`）；策略启动重建、投递过期重注册、文件滞后 fail-closed 均有测试并通过。
- AC-0006：TICK-VALID，re_verified。缺/陈旧 generation 的 idle_sleep 为 200 no-op（`repository.py:1478-1493`）；`commit_guard` 未通过抛异常回滚（`:1529-1537`），`decision_at` 预检 + Supervisor 补偿 wake + 扫描防拆；慢仓库、later-consumer 与 t113 手动意图/代次集成用例通过；commit-await 窄窗口按 p190 登记。
- AC-0007：TICK-VALID，re_verified。`_consumer_interest` 仅由 `update_consumer_interest` 写入，`handshaking`/媒体需求无旁路（grep 确认）；未知 presence fail-safe、释放幂等、revision 围栏用例通过。
- AC-0008：TICK-VALID，re_verified。本轮定向重跑 t117/空闲/preview 单元 39 passed、gateway/t113/t115 集成 22 passed；final16 unit 2625 passed、integration 265 passed、E2E 67 passed/48 deselected，唯一 ADDOPTS 排除项为 p188 的主仓基线用例。

coverage = 7 / 8

verdict: PASS
