# Task review t112（reviewer_focus: 代码）

- task：`t112_single_reconciliation_owner_no_command_rpc`
- spec：`docs/tasks/t112_single_reconciliation_owner_no_command_rpc/task.md`
- diff_anchor：`effb2c8a64293b36f880ad299c6db007fafe5633`
- target：`git diff effb2c8a64293b36f880ad299c6db007fafe5633`
- round：1
- reviewed_at：2026-11-28T06:20:23+08:00

reviewed_scope: 129e100061e5ffb6

## Findings

### t0112_code_f0001 - 业务级收敛超时未实现，长期无失败事件时永不写可见错误

- 严重度：important
- 锚点：AC-0003 / AC-0007「业务级收敛超时写可见错误」「长期失联后在约定的业务级收敛时限产生可见错误」
- 位置：`src/backend/cbrowser/api/runtime_coordinator.py:1224`
- 问题：唯一可见错误写入条件是 `runtime.restart_blocked or runtime.failure_count > 0`。当权威观测长期不上报（既无 running 也无失败事件）时 `failure_count` 恒为 0，无论多久都不会写 `last_coordinator_error`，SSE 与前端横幅始终不出现。全仓 diff 与源码无任何 convergence timeout / deadline 计时，`docs/specs/runtime_lifecycle.md` 也未定义该时限。结果从 p172 的「假错误」变成「无错误」，用户看不到长期不收敛。
- 建议：在唯一收敛主体按意图代次记录计时起点，到约定业务级时限后以权威事实写一次可见错误并开关联清除；时限与围栏规则同步进运行契约 spec。

### t0112_code_f0002 - 接管后会话关闭重试失去调用方，附带重试责任迁移未完成

- 严重度：important
- 锚点：AC-0006「控制权接管后会话关闭...由唯一收敛主体按代次驱动；首次传输失败后实际重发并生效」
- 位置：`src/backend/cbrowser/services/control_service.py:337-338`、`:473`；`src/backend/cbrowser/api/runtime_coordinator.py:1214`
- 问题：diff 删除了协调器 `await self.control_service.retry_pending_supervisor_close(...)` 调用，但没有任何生产路径补回；全 `src` grep 仅剩定义与单元测试。`control_service.py:337-338` 的注释仍称「pending flag lets the coordinator retry the close」，与现状矛盾。场景：Supervisor 不可达时 handoff 置 `pending_supervisor_close=True`，此后永不重发，新 control generation 在 Supervisor 侧不生效、旧隧道滞留。预览策略重试仍留在协调器收敛循环（`runtime_coordinator.py:1214`），只有 epoch 替换没有退避与过期规则，不符合「从协调器循环迁出、按代次驱动」的范围要求。
- 建议：把两个重试统一挂到权威收敛引擎，按 generation/epoch 注册待办、定义退避与过期，并删除陈旧注释。

### t0112_code_f0003 - 冷启动采纳使用过期 config_version，启动旧配置

- 严重度：important
- 锚点：行为缺陷（启动配置版本错误，破坏 AC-0001 / AC-0007 冷启动成功语义）
- 位置：`src/backend/cbrowser/supervisor/recovery_coordinator.py:552-554`
- 问题：新采纳路径取 `current_rt.get("config_version")`（绑定版本，新建默认 1，`src/backend/cbrowser/adapters/database/repository.py:332`），仅当其为 None 才回退 `profile_info.current_config_version`。`set_desired_state` 不改 config_version（`repository.py:1370-1425`），配置编辑只生成新版本（`repository.py:832-845`）。场景：停止态 Profile 绑定 v1、编辑配置到 v2、点启动 → Supervisor 启动 v1；旧协调器显式用 `max(config versions)` 启动 v2，被删除的 t103 集成用例正是断言此语义。用户期望的新配置不会生效。
- 建议：采纳时以当前配置版本（或意图显式携带的目标版本）启动，并补回对应版本选择的回归用例。

### t0112_code_f0004 - 运行契约 spec 未同步，契约目录仍描述旧命令式协议

- 严重度：important
- 锚点：AC-0009「Supervisor 控制协议、状态协议、SSE 契约与前端横幅逻辑的变更已同步到契约目录与前端，不留半套协议」
- 位置：`docs/specs/runtime_lifecycle.md:19-20`
- 问题：diff 仅改 front matter 的 tasks 列表，正文仍写「API 持久化后经内部认证 RPC 驱动 Supervisor 真实启动/停止」与「Supervisor 不可达时错误经 API 响应与 SSE 显式报告」，和实现（无命令 RPC、传输异常不写可见错误）直接冲突。Finalization 要求同步单一意图、代次化错误归属、失联可见与附带重试责任，均未落地；新增 ADR `docs/blueprint/decisions/20261128_single_lifecycle_intent.md` 声称决策已定，契约目录却保留旧协议，构成半套协议。
- 建议：按 t112 语义改写「运行意愿协调」两节，补代次、可见错误来源与业务级时限定义。

### t0112_code_f0005 - 新增意图响应头未进入 OpenAPI 与生成类型

- 严重度：minor
- 锚点：AC-0004 / AC-0009 契约同步
- 位置：`src/backend/cbrowser/api/v1/router.py:1023-1026`、`schemas/openapi/cbrowser_v1.json`、`src/frontend/src/shared/api/generated/cbrowser_v1.d.ts`
- 问题：`X-Cbrowser-Intent-Generation` / `X-Cbrowser-Operation-Id` 在两入口写入，但 schema diff 只把 200 改为 202，生成类型也只改状态码，全仓 schema 无这两个 header 声明，生成的客户端无法类型化读取。另 `src/backend/cbrowser/api/v1/runtime_views.py:140-145` 的 `resolve_operation_id` 在无幂等键时返回 None，响应头为空串，「意图标识」非必现。
- 建议：在 OpenAPI 响应定义声明两个 header 并重新导出前端类型；无幂等键时生成默认意图 id 或在契约中明确可空语义。

## 结论

- 前轮 finding 复核：无（Round 1）。
- 本轮新发现：5 条（4 important、1 minor）。
- 未进表的提示：
    - 文件过大：`src/backend/cbrowser/api/runtime_coordinator.py` 1330 行（≥800 阈值），但本 task 净减约 172 行，按降级规则不进表；`src/backend/cbrowser/api/v1/router.py` 1196 行，本 task 净增少量，不进表。
    - 圈复杂度：未发现本 task 净增分支且 CC≥15 的函数。
    - 范围外观察：实施侧 `progress.md` 处置表残留 `待填`，`task.py review-status` 因此报 `finding_id 非法：'待填'`；非代码缺陷，交实施侧修正后再派审。
- 总体判断：4 条 important 未解决且 5 条 AC 打勾作废，FAIL。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`runtime_coordinator.py:1224` 仅在权威失败事实时写错误，慢成功路径返回 RETRYABLE 且错误为 None；`test_t112_slow_success_never_surfaces_error` 复验通过。
- AC-0002：TICK-VALID，re_verified。`control_server.py` 已删除 start/stop 端点，`runtime_coordinator.py` 无 `/profiles/start|stop` 调用；`test_t112_coordinator_never_commands_start_or_stop` 断言无命令 RPC。
- AC-0003：TICK-VOID，re_verified。传输异常已不再写可见错误，但契约要求的「业务级收敛超时写可见错误」无实现（f001）。
- AC-0004：TICK-VALID，re_verified。两入口 202 + 代次/操作 id 回执，`repository.py:1387-1393` 幂等重放不产生新意图，无第二套命令端点；header 声明缺失另记 f005。
- AC-0005：TICK-VALID，re_verified。进行中由 observed_state 表达，`StatusBadge.tsx:6` 含 transition 态，后端不再对传输异常写 `last_coordinator_error`，横幅语义单一。
- AC-0006：TICK-VOID，re_verified。会话关闭重试无生产调用方，预览重试仍在协调器循环且无退避/过期（f002）。
- AC-0007：TICK-VOID，re_verified。业务级收敛超时未实现（f001）；新增用例未覆盖冷启动成功/丢通知快照补齐/长期失联可见并清除/陈旧失败四类场景。
- AC-0008：TICK-VOID，trust_prior。依赖实施侧 `progress.md` 自述；目标单测已独立跑通（22 passed），但 E2E 门禁自述 exit 77 未运行，且未找到「失联状态机」新增断言，测试层交 test reviewer 复核。
- AC-0009：TICK-VOID，re_verified。契约正文仍描述已删除的命令式协议（f004），响应头未声明（f005）。

coverage = 8/9

verdict: FAIL

## Round 2 (2026-11-28T06:45:48+08:00)

reviewed_scope: aeaae0fc80789592

### 前轮 finding 复核

- t0112_code_f0001（业务级超时缺失）：修不彻底。已新增 `CONVERGENCE_DEADLINE_SECONDS` 与超时写错误（`src/backend/cbrowser/api/runtime_coordinator.py:1250-1262`），但计时器按 profile_id 存于协调器内存、起点是首次观察而非意图持久化时刻，未按代次重置（详见 f007）。
- t0112_code_f0002（关闭重试无调用方）：修不彻底。生产调用已补回（`src/backend/cbrowser/api/runtime_coordinator.py:1224`），但触发点仍在协调器收敛循环，`control_service.py` 未新增退避/过期规则，与「从协调器循环迁出、由唯一收敛主体按代次驱动」不符（详见 f008）。
- t0112_code_f0003（冷启动用过期配置版本）：修不彻底。`src/backend/cbrowser/supervisor/recovery_coordinator.py:560` 读取 `profile_info["current_config_version"]`，但生产状态快照 `SupervisorProfileState` 无该字段（`src/backend/cbrowser/shared/state_protocol.py:41-58`，`extra="forbid"`），生产路径仍回退到过期绑定版本；单测用含该字段的 mock 掩盖（详见 f006）。
- t0112_code_f0004（spec 未同步）：已消除。`docs/specs/runtime_lifecycle.md:19-20` 已改写为单一意图、202 回执、权威失败或业务级超时写错误并按代次隔离；`docs/blueprint/architecture.md` 措辞仍只提权威失败事件，属结论段提示。
- t0112_code_f0005（响应头未声明）：已消除。两入口 `responses` 声明 header，`schemas/openapi/cbrowser_v1.json` 与生成类型同步；无幂等键时补了默认 id，但引入 f009。

### Findings

### t0112_code_f0006 - 冷启动配置版本修复在生产路径不生效，仍启动旧版本

- 严重度：important
- 锚点：行为缺陷（AC-0007 冷启动成功语义；启动版本错误）
- 位置：`src/backend/cbrowser/supervisor/recovery_coordinator.py:559-564`；`src/backend/cbrowser/shared/state_protocol.py:41-58`；`src/backend/cbrowser/api/state_projection.py:20-31`
- 问题：`_execute_retry` 在 brand-new 场景优先取 `profile_info.get("current_config_version")`。但 `profile_info` 来自 Supervisor 状态缓存，`SupervisorProfileState` 只有 `config_version`（绑定版本）且 `extra="forbid"`，投影函数也未写入 `current_config_version`，因此生产环境该键永远缺失，回退到 `current_rt["config_version"]`——正是前轮 f003 指出的过期版本。场景：停止态 Profile 绑定 v1、编辑配置到 v2、启动 → Supervisor 仍启动 v1。单测 `tests/unit/test_supervisor_recovery_coordinator.py:150-156` 的 `_profile()` 手动塞入该字段，使缺陷在测试里不可见。
- 建议：在 `SupervisorProfileState` 与 `profile_state_from_runtime` 中补充当前配置版本字段，或从权威配置版本端点读取；并让测试改用生产快照结构。

### t0112_code_f0007 - 收敛超时计时未按意图代次、未持久化，产生陈旧超时误报

- 严重度：important
- 锚点：AC-0003 / AC-0007「按意图代次计时的业务级收敛超时」「陈旧代次失败丢弃、新代次收敛清除」
- 位置：`src/backend/cbrowser/api/runtime_coordinator.py:314`、`:363`、`:1250-1262`
- 问题：`_intent_since` 是以 profile_id 为键的协调器内存字典，用 `setdefault` 在首次观察时启动 `time.monotonic()`，与 `state_revision` 代次无关、也不随意图持久化。后果：① API 重启后计时归零，跨越重启的长期失联永不超时；② 旧代次已超时后再写入新意图（stop/start 重试），定时器不重置，新代次首次观察即满足 300s 条件，立即写出「Runtime convergence deadline exceeded」假错误并进入 SSE，违反「新代次意图覆盖旧代次、陈旧失败被丢弃」。契约 spec 明确写「自意图持久化起算」，实现不符。
- 建议：以持久化的 `state_revision` / 期望状态写入时间为键与起点，新代次重置计时并清除旧代次错误；提供可注入时钟以便验证。

### t0112_code_f0008 - 附带重试责任迁移未完成，仍由协调器循环触发且无过期规则

- 严重度：important
- 锚点：AC-0006「从协调器循环迁出，由唯一收敛主体按代次驱动；定义触发时机、退避与过期规则」
- 位置：`src/backend/cbrowser/api/runtime_coordinator.py:1224`、`:1233`；`src/backend/cbrowser/services/control_service.py:473-497`
- 问题：前轮缺失的调用虽补回，但 `retry_pending_supervisor_close` 与 `flush_pending_preview_policy` 仍在 `reconcile_profile_now` 内每次观察触发，即协调器收敛循环；`control_service.py` 本轮未改动，无退避与过期规则。代码注释声称「retried by the control domain service on each authoritative observation tick」，恰说明责任主体仍是观察循环，不是唯一收敛主体。
- 建议：把两个重试的调度移出协调器循环，按 control generation / 预览 epoch 注册待办并显式定义退避与过期；协调器只投影状态。

### t0112_code_f0009 - 无幂等键时生成的操作 id 未持久化，响应头语义失真

- 严重度：minor
- 锚点：AC-0004 / AC-0009 契约一致性
- 位置：`src/backend/cbrowser/api/v1/router.py:1029`、`:1039`、`:1090`、`:1098`
- 问题：调用 `service.set_desired_state(..., operation_id=op_id)` 时 op_id 可能为 None，而响应头写 `op_id or f"intent_{...}"`。该随机 id 从未进入幂等审计表，schema 却描述为「Idempotency key of the accepted intent」；客户端重放该 id 会产生新意图。另 header schema 声明 integer，服务端发送 `str(state_revision)`，生成类型标注为 number，与实际 HTTP 字符串值不一致。
- 建议：无幂等键时把生成 id 一并写入 service 的 operation_id，或把 header 描述改为非幂等的操作标识并对齐类型。

### 结论

- 前轮 finding 复核：f001 修不彻底（f007）；f002 修不彻底（f008）；f003 修不彻底（f006）；f004 已消除；f005 已消除。
- 本轮新发现：4 条（3 important、1 minor）。
- 未进表的提示：
    - 文件过大：`src/backend/cbrowser/api/runtime_coordinator.py` 1374 行（≥800 阈值），本 task 净减约 130 行，按降级规则不进表；`src/backend/cbrowser/api/v1/router.py` 1221 行，本 task 净增少量，不进表。`src/backend/cbrowser/supervisor/recovery_coordinator.py` 630 行未达阈值，不进表。
    - 圈复杂度：未发现本 task 净增分支且 CC≥15 的函数。
    - 范围外观察：`docs/blueprint/architecture.md` 仍写「用户可见错误只来自权威失败事件」，未含本轮新增的业务级收敛超时，措辞滞后于已更新的运行契约 spec；非行为缺陷。
- 总体判断：3 条 important 未解决、AC-0003/006/007/008 打勾仍不成立，FAIL。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_t112_slow_success_never_surfaces_error` 断言注入延迟确实发生、failure_count=0 且全程无可见错误，目标单测复跑通过。
- AC-0002：TICK-VALID，re_verified。`control_server.py` start/stop 端点已删除，`reconcile_profile_now` 无命令 RPC，`test_t112_coordinator_never_commands_start_or_stop` 通过。
- AC-0003：TICK-VOID，re_verified。传输异常已不写可见错误，但新增收敛超时未代次化/未持久化，陈旧超时会污染新代次（f007）。
- AC-0004：TICK-VALID，re_verified。两入口 202、代次与操作 id 回执已声明进 schema 与生成类型，带幂等键重放不产生新意图；f009 仅为无键时的语义瑕疵。
- AC-0005：TICK-VALID，re_verified。进行中仍由 observed_state 表达，传输异常不入 `last_coordinator_error`，前端横幅语义未回退。
- AC-0006：TICK-VOID，re_verified。关闭重试调用虽补回，但仍由协调器观察循环触发且无退避/过期规则（f008）。
- AC-0007：TICK-VOID，re_verified。冷启动在生产路径仍用过期配置版本（f006），超时计时按代次缺失（f007）；新增用例未覆盖四类场景。
- AC-0008：TICK-VOID，trust_prior。依赖实施侧 `progress.md` 自述；目标单测 20 项独立跑通，但 E2E 门禁自述 exit 77 未运行，且无收敛超时相关断言。
- AC-0009：TICK-VALID，re_verified。运行契约 spec 已改写旧命令式协议，ADR 在库，header 已同步到 schema 与生成类型，无命令式端点残留。

coverage = 8/9

verdict: FAIL

## Round 3 (2026-11-28T12:07:52+08:00)

reviewed_scope: 7fa5f56f450e988e

### 前轮 finding 复核

- t0112_code_f0006（冷启动配置版本生产路径）：已消除。`src/backend/cbrowser/supervisor/recovery_coordinator.py:557-570` 在 brand-new 场景读取 `/api/v1/internal/supervisor/profiles/{profile_id}` 的 `current_config_version`；该路由存在（`src/backend/cbrowser/api/internal_supervisor.py:106` 委托 `runtime_api.get_profile`），`ProfileResponse.current_config_version` 有定义（`src/backend/cbrowser/domain/models.py:708`），测试 mock 也提供该字段。
- t0112_code_f0007（代次化持久超时）：修不彻底。新增按代次重置与可注入时钟（`runtime_coordinator.py:1304-1316`），但代次取 `runtime.state_revision`，而该字段在每次 runtime 行更新时递增（含观测上报），导致长期失联期间计时被反复重置；且计时仍只在内存，跨 API 重启归零（详见 f010）。
- t0112_code_f0008（重试责任迁移）：已消除（责任主体部分）。新增 `src/backend/cbrowser/services/pending_delivery.py` 的 fenced/backoff/expiry 驱动器，预览与关闭重试登记到该驱动器，由观察 sweep 驱动；但修复引入持久标志失去重试路径的新问题（详见 f011）。
- t0112_code_f0009（操作 id 持久化）：修不彻底。PATCH 入口已生成并持久化 op_id（`router.py:1027-1029`），POST `/stop` 入口仍用 `op_id or f"intent_..."` 生成未持久化的响应值（`router.py:1100`），详见 f012。

### Findings

### t0112_code_f0010 - 收敛超时用 state_revision 当代次，观测上报即可无限重置计时

- 严重度：important
- 锚点：AC-0003 / AC-0007「业务级收敛时限产生可见错误」「每代意图定义计时起点（期望状态持久化时刻）」
- 位置：`src/backend/cbrowser/api/runtime_coordinator.py:1304`、`:1310-1316`；`src/backend/cbrowser/adapters/database/models.py:351-360`
- 问题：`generation = runtime.state_revision` 把「意图代次」等同于 runtime 行修订号。`_increment_runtime_state_revision` 挂在 `before_update` 上，bind、observed 上报、事件消费、期望状态写入都会 +1。场景：长期不收敛但权威端周期性上报 starting/unknown，每次上报都改变 state_revision，下一次 reconcile 命中 `current[0] != generation` 分支，重置计时并清掉「deadline」错误，300 秒业务级超时永远到不了，前端横幅始终不出现——正是 AC-0007 要求覆盖的长期失联场景。计时器也仅存内存，API 重启后归零，未实现 spec 要求的「自意图持久化起算」。
- 建议：用期望状态写入专有的意图代次（或持久化的意图时间戳 `updated_at`）做围栏，观测类更新不得重置；把起点持久化并在重启后重新采纳。

### t0112_code_f0011 - 交付重试到期后丢弃条目，持久 pending 标志永久失去重试路径

- 严重度：important
- 锚点：AC-0006「控制权接管后会话关闭确认...首次传输失败后实际重发并生效」
- 位置：`src/backend/cbrowser/services/pending_delivery.py:109-112`、`:126-129`；`src/backend/cbrowser/api/runtime_coordinator.py:380`
- 问题：`PendingDeliveryDriver` 在 300 秒到期或 8 次尝试耗尽后从内存 `_entries` 删除条目，但 `ProfileControl.pending_supervisor_close` 数据库标志仍为 True，且全仓没有任何启动/恢复路径重新登记该交付（grep 仅见 `runtime_coordinator.py:380` 初始化与运行时 register）。场景：接管时 Supervisor 不可达 → 关闭失败登记交付； outage 超过 300 秒或重试耗尽 → 条目被丢弃、pending 仍真、无后续重试、无用户可见提示，旧控制代次的隧道永久滞留；API 重启后驱动为空同样不会重登记。Round 2 的逐轮调用虽粗糙，却不会留下这种永久挂起状态。
- 建议：条目到期/耗尽时同步清理或上报持久 pending 标志；API 启动时扫描 pending 标志并重建交付条目；给用户可见的失败终态。

### t0112_code_f0012 - POST /stop 入口的操作 id 仍未持久化（f009 修不彻底）

- 严重度：minor
- 锚点：AC-0004 / AC-0009 契约一致性
- 位置：`src/backend/cbrowser/api/v1/router.py:1090`、`:1100`（对照 `:1027-1029`）
- 问题：PATCH 入口已在调用 service 前生成 op_id 并写入幂等审计，但 POST `/stop` 仍以 `operation_id=op_id`（可能为 None）调用 service，响应头却写 `op_id or f"intent_{...}"`。schema 描述该头为「Idempotency key of the accepted intent」，实际这个随机 id 不在审计表中，客户端重放会产生新意图；且这是 spec 要求覆盖的非 PATCH 入口。
- 建议：在 `stop_profile` 中按 PATCH 同样先生成再传给 service，统一两入口语义。

### 结论

- 前轮 finding 复核：f006 已消除；f007 修不彻底（f010）；f008 已消除（责任主体），但引入 f011；f009 修不彻底（f012）。
- 本轮新发现：3 条（2 important、1 minor）。
- 未进表的提示：
    - 文件过大：`src/backend/cbrowser/api/runtime_coordinator.py` 约 1430 行（≥800 阈值），本 task 净减，按降级规则不进表；`src/backend/cbrowser/api/v1/router.py` 约 1220 行，本 task 净增少量，不进表。新增 `src/backend/cbrowser/services/pending_delivery.py` 142 行，未达阈值。
    - 圈复杂度：未发现本 task 净增分支且 CC≥15 的函数。
    - 范围外观察：`runtime_coordinator.py:940-942` 直接读取 `PendingDeliveryDriver._entries` 私有属性，封装边界粗糙；未产生可观测缺陷，不进表。另有未跟踪交付文件 `src/backend/cbrowser/services/pending_delivery.py`（已读并纳入审查），派审未 `git add -N`，故不出现在 `git diff` 中。
    - 关键流程缺口：`task.md` 契约区 9 条 AC 全部为未打勾（`- [ ]`），按共享规则一律判 `TICK-VOID`，verdict 机械判 FAIL；本轮已同时给出实现层独立复核结论。
- 总体判断：2 条 important 未解决，且全部 AC 未打勾，FAIL。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VOID，re_verified。task.md 该 AC 未打勾；实现层复核慢成功仍不写可见错误，目标单测通过。
- AC-0002：TICK-VOID，re_verified。task.md 该 AC 未打勾；Supervisor start/stop 端点与协调器命令 RPC 仍不存在。
- AC-0003：TICK-VOID，re_verified。task.md 该 AC 未打勾；且超时计时被观测上报推进的 state_revision 反复重置（f010）。
- AC-0004：TICK-VOID，re_verified。task.md 该 AC 未打勾；POST /stop 操作 id 未持久化（f012）。
- AC-0005：TICK-VOID，re_verified。task.md 该 AC 未打勾；进行中仍由 observed_state 表达，传输异常不写错误。
- AC-0006：TICK-VOID，re_verified。task.md 该 AC 未打勾；交付到期后持久 pending 标志无重试路径（f011）。
- AC-0007：TICK-VOID，re_verified。task.md 该 AC 未打勾；业务级超时代次取错字段且未持久化（f010）。
- AC-0008：TICK-VOID，trust_prior。task.md 该 AC 未打勾；目标单测 22 项独立跑通，E2E 门禁按实施侧自述 exit 77 未运行。
- AC-0009：TICK-VOID，re_verified。task.md 该 AC 未打勾；契约同步与破坏性清理复核无回退。

coverage = 8/9

verdict: FAIL

## Round 4 (2026-11-28T12:23:47+08:00)

reviewed_scope: 8cd1aeff479ee5dc

### 前轮 finding 复核

- t0112_code_f0010（state_revision 当代次）：已消除。新增 `intent_generation`（`src/backend/cbrowser/adapters/database/models.py:341-346`），仅当 `desired_state` 实际变化时递增（`repository.py:1412-1413`），迁移 `0019_runtime_intent_generation.py` 回填，领域模型/状态协议/快照 schema 同步，`runtime_coordinator.py:1344-1346` 改用该字段做超时围栏；观测上报推进 `state_revision` 不再重置计时。计时未持久化的残余另记 f014。
- t0112_code_f0011（持久 pending 失去重试路径）：已消除。`PendingDeliveryDriver` 在到期与尝试耗尽两条路径都调用 `on_expired`（`src/backend/cbrowser/services/pending_delivery.py:111-118`、`:133-140`），协调器 `_on_delivery_expired` 清理持久标志（`runtime_coordinator.py:700-714`，`control_service.py:483-495`），并在 `start()` 中从 `list_pending_supervisor_close()` 重建交付（`runtime_coordinator.py:1009-1021`）；app 在 `start()` 前注入 control_service（`app.py:407,414`），重建可见。
- t0112_code_f0012（stop 操作 id 未持久化）：已消除。`stop_profile` 在调用 service 前生成 op_id（`router.py:1091-1094`），响应头使用同一 op_id（`router.py:1101`），与 PATCH 入口一致。

### Findings

### t0112_code_f0013 - 意图代次响应头仍发送 state_revision，与新增的 intent_generation 语义不一致

- 严重度：minor
- 锚点：AC-0004「返回 202 + 意图标识与代次」契约一致性
- 位置：`src/backend/cbrowser/api/v1/router.py:1038-1040`、`:1099-1101`
- 问题：本轮引入的 `intent_generation` 才是「仅用户意图写入推进」的稳定代次，但两个入口的 `X-Cbrowser-Intent-Generation` 仍写 `rt.state_revision`，而后者在观测上报、实例绑定和事件消费时都会递增。header 描述为「Monotonic intent generation」，客户端据此判断代次变化会把纯观测更新误认作新意图。
- 建议：header 改发 `rt.intent_generation`（或明确改名为 state revision 并同步 schema 描述），并补一条断言把两类代次区分开。

### t0112_code_f0014 - 收敛超时起点未持久化，API 重启后从首次观察重新计时

- 严重度：minor
- 锚点：AC-0007「计时起点（期望状态持久化时刻）」
- 位置：`src/backend/cbrowser/api/runtime_coordinator.py:368`、`:1348-1356`
- 问题：`_intent_since` 仍是以 profile_id 为键的内存字典，重启后为空；首次观察用 `(intent_generation, now)` 重新起算，而意图持久化时刻未落库（`ProfileRuntime` 只有随每次更新变化的 `updated_at`，无 intent_at）。场景：长期失联期间 API 重启，300 秒业务级时限从重启后重新计数，跨重启的失联不会产生可见错误，与契约「自意图持久化起算」有偏差。
- 建议：持久化意图写入时间或把计时起点交给权威侧，重启后按持久起点恢复。

### 结论

- 前轮 finding 复核：f010 已消除；f011 已消除；f012 已消除。
- 本轮新发现：2 条（均 minor）。
- 未进表的提示：
    - 文件过大：`src/backend/cbrowser/api/runtime_coordinator.py` 约 1470 行（≥800 阈值），本 task 净减，按降级规则不进表；`src/backend/cbrowser/api/v1/router.py` 约 1225 行，本 task 净增少量，不进表。`src/backend/cbrowser/services/pending_delivery.py` 154 行、迁移文件 43 行，均未达阈值。
    - 圈复杂度：未发现本 task 净增分支且 CC≥15 的函数。
    - 范围外观察：`runtime_coordinator.py:951-953` 直接读取 `PendingDeliveryDriver._entries` 私有属性，封装边界粗糙；未产生可观测缺陷，不进表。新增交付文件 `src/backend/cbrowser/services/pending_delivery.py` 与 `src/backend/migrations/versions/0019_runtime_intent_generation.py` 仍为未跟踪状态（已读并纳入审查），派审未 `git add -N`，故不出现在 `git diff` 中。
    - AC-0008 的 E2E 门禁按实施侧 `progress.md` 自述在收集期 exit 77 未运行，代码层复核无回退，按 trust_prior 披露。
- 总体判断：前轮 blocking 全部消除，仅剩 2 条 minor，PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。慢成功仍不写可见错误，`test_t112_slow_success_never_surfaces_error` 与目标单测复跑通过。
- AC-0002：TICK-VALID，re_verified。Supervisor start/stop 端点与协调器命令 RPC 均不存在，`test_t112_coordinator_never_commands_start_or_stop` 通过。
- AC-0003：TICK-VALID，re_verified。传输异常不写 `last_coordinator_error`；超时以 `intent_generation` 围栏，观测上报不再重置。
- AC-0004：TICK-VALID，re_verified。两入口 202、op_id 预生成并持久化、幂等重放不产生新意图；header 值语义偏差另记 f013（minor）。
- AC-0005：TICK-VALID，re_verified。进行中由 observed_state 表达，传输异常不入可见错误横幅。
- AC-0006：TICK-VALID，re_verified。交付驱动器具备代次围栏、退避、过期回调与重启重建，持久 pending 不再悬空。
- AC-0007：TICK-VALID，re_verified。`intent_generation` 仅随用户意图递增，迁移与契约同步；计时持久化偏差另记 f014（minor）。
- AC-0008：TICK-VALID，trust_prior。代码层与目标单测（36 项）独立复核通过；E2E 门禁未运行，依赖实施侧门禁记录。
- AC-0009：TICK-VALID，re_verified。命令式路径已清除，运行契约 spec / ADR / OpenAPI / 生成类型 / 状态协议 schema 同步，无半套协议。

coverage = 8/9

verdict: PASS

## Round 5 (2026-11-28T12:41:19+08:00)

reviewed_scope: bc3cb02ab1f16b07

### 前轮 finding 复核

- t0112_code_f0013（代次响应头语义）：仍存在（minor）。`router.py:1038-1040`、`:1099-1101` 仍发送 `rt.state_revision`，未改为 `intent_generation`；沿用 Round 4 判定，不重复编号，非阻塞。
- t0112_code_f0014（超时起点未持久化）：仍存在（minor）。`runtime_coordinator.py:368` 的 `_intent_since` 仍为内存字典，无持久化意图时间；沿用 Round 4 判定，不重复编号，非阻塞。
- Round 4 的实现层修复在 test 修复后仍成立：Supervisor 命令端点与协调器命令 RPC 仍不存在；`intent_generation` 仍由 `repository.py:1413` 仅在期望状态变化时递增并用于超时围栏（`runtime_coordinator.py:1341-1357`）；交付驱动器的 `on_expired` 回调与重启重建（`runtime_coordinator.py:381,701,1015`）未回退；两入口 op_id 仍在调用 service 前生成（`router.py:1027-1028,1090-1091`）。

### Findings

本轮无新发现。交付变化集中在测试断言（E2E 入口 200→202、失联期不出现协调错误横幅等），未触及生产代码；目标单测 36 项独立复跑通过。

### 结论

- 前轮 finding 复核：f013 / f014 仍存在但均为 minor，不构成阻塞；Round 4 的全部实现层修复复核仍成立。
- 本轮新发现：0 条。
- 未进表的提示：
    - 文件过大：`src/backend/cbrowser/api/runtime_coordinator.py` 约 1470 行（≥800 阈值），本 task 净减，按降级规则不进表；`src/backend/cbrowser/api/v1/router.py` 约 1225 行，本 task 净增少量，不进表。`src/backend/cbrowser/services/pending_delivery.py` 154 行、迁移文件 43 行，未达阈值。
    - 圈复杂度：未发现本 task 净增分支且 CC≥15 的函数。
    - 范围外观察：`runtime_coordinator.py:951-953` 读取 `PendingDeliveryDriver._entries` 私有属性，封装边界粗糙，未产生可观测缺陷，不进表。新增交付 `src/backend/cbrowser/services/pending_delivery.py`、`src/backend/migrations/versions/0019_runtime_intent_generation.py` 仍为未跟踪状态（已读并纳入审查），派审未 `git add -N`。
    - 关键流程缺口：`task.md` 契约区 9 条 AC 本轮全部为未打勾（`- [ ]`），按共享规则一律判 `TICK-VOID`，verdict 机械判 FAIL；实现层已独立复核全部 AC 仍成立。
- 总体判断：实现层无未解决 critical/important，但全部 AC 未打勾，FAIL。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VOID，re_verified。task.md 该 AC 未打勾；实现层复核慢成功路径仍不写可见错误，单测通过。
- AC-0002：TICK-VOID，re_verified。task.md 该 AC 未打勾；start/stop 端点与命令 RPC 仍不存在。
- AC-0003：TICK-VOID，re_verified。task.md 该 AC 未打勾；传输异常不写错误、超时由 `intent_generation` 围栏的实现仍成立。
- AC-0004：TICK-VOID，re_verified。task.md 该 AC 未打勾；202、op_id 持久化与幂等重放实现仍成立（f013 minor 除外）。
- AC-0005：TICK-VOID，re_verified。task.md 该 AC 未打勾；进行中仍由 observed_state 表达。
- AC-0006：TICK-VOID，re_verified。task.md 该 AC 未打勾；交付驱动器围栏、退避、过期回调与重启重建仍成立。
- AC-0007：TICK-VOID，re_verified。task.md 该 AC 未打勾；`intent_generation` 仅随意图递增，超时围栏仍成立（f014 minor 除外）。
- AC-0008：TICK-VOID，trust_prior。task.md 该 AC 未打勾；目标单测 36 项独立通过，E2E 门禁未运行。
- AC-0009：TICK-VOID，re_verified。task.md 该 AC 未打勾；契约同步与命令式路径清理仍成立。

coverage = 8/9

verdict: FAIL

## Round 6 (2026-11-28T12:52:56+08:00)

reviewed_scope: 15519e2e842d5a78

### 前轮 finding 复核

- Round 5 的 FAIL 根因（实施侧撤回勾选后未重勾）已消除：live `task.md` 契约区 9 条 AC 全部恢复为 `- [x]`，注入契约区亦为 `[x]`；本轮交付代码内容未变，Round 4/5 已独立复核的实现层结论继续成立。
- t0112_code_f0013（代次响应头语义）：仍存在（minor）。`router.py:1039`、`:1100` 仍发送 `rt.state_revision`，未改为 `intent_generation`；沿用 Round 4/5 判定，不重复编号，非阻塞。
- t0112_code_f0014（超时起点未持久化）：仍存在（minor）。`runtime_coordinator.py:368` 的 `_intent_since` 仍为内存字典；沿用 Round 4/5 判定，不重复编号，非阻塞。
- 实现不变量复核：无 start/stop 命令 RPC；`repository.py:1413` 仅在期望状态变化时递增 `intent_generation`，`runtime_coordinator.py:1341-1357` 据此围栏超时；`runtime_coordinator.py:381,701,1015` 的交付过期回调与重启重建保留；`router.py:1027-1028,1090-1091` 的 op_id 预生成保留。

### Findings

本轮无新发现。与 Round 5 相比仅 task.md 勾选状态与流程记录变化，生产代码未变；目标单测 36 项独立复跑通过。

### 结论

- 前轮 finding 复核：Round 5 的机械 FAIL 根因已消除；f013 / f014 仍为 minor，非阻塞。
- 本轮新发现：0 条。
- 未进表的提示：
    - 文件过大：`src/backend/cbrowser/api/runtime_coordinator.py` 约 1470 行（≥800 阈值），本 task 净减，按降级规则不进表；`src/backend/cbrowser/api/v1/router.py` 约 1225 行，本 task 净增少量，不进表。`src/backend/cbrowser/services/pending_delivery.py` 154 行、迁移文件 43 行，未达阈值。
    - 圈复杂度：未发现本 task 净增分支且 CC≥15 的函数。
    - 范围外观察：`runtime_coordinator.py` 观察 sweep 读取 `PendingDeliveryDriver._entries` 私有属性，封装边界粗糙，未产生可观测缺陷，不进表。新增交付 `src/backend/cbrowser/services/pending_delivery.py`、`src/backend/migrations/versions/0019_runtime_intent_generation.py` 仍为未跟踪状态（已读并纳入审查），派审未 `git add -N`。
    - AC-0008 的 E2E 门禁按实施侧 `progress.md` 自述在收集期 exit 77 未运行，代码层复核无回退，按 trust_prior 披露。
- 总体判断：9 条 AC 重新打勾且实现层均成立，无未解决 critical/important，PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。慢成功路径仍不写可见错误，注入延迟与失败计数断言在目标单测中通过。
- AC-0002：TICK-VALID，re_verified。Supervisor start/stop 端点与协调器命令 RPC 均不存在，无命令式路径残留。
- AC-0003：TICK-VALID，re_verified。传输异常不写 `last_coordinator_error`，超时以 `intent_generation` 稳定围栏。
- AC-0004：TICK-VALID，re_verified。两入口 202、op_id 预生成并持久化、幂等重放不产生新意图；f013 为 minor 语义偏差。
- AC-0005：TICK-VALID，re_verified。进行中由 observed_state 表达，传输异常不入可见错误横幅。
- AC-0006：TICK-VALID，re_verified。交付驱动器具备围栏、退避、过期回调与重启重建，持久 pending 不再悬空。
- AC-0007：TICK-VALID，re_verified。`intent_generation` 仅随用户意图递增，业务级超时与权威失败分流成立；f014 为 minor 持久化偏差。
- AC-0008：TICK-VALID，trust_prior。目标单测 36 项独立通过；E2E 门禁未运行，依赖实施侧门禁记录。
- AC-0009：TICK-VALID，re_verified。命令式路径已清除，运行契约 spec / ADR / OpenAPI / 生成类型 / 状态协议 schema 同步。

coverage = 8/9

verdict: PASS
