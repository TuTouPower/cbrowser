# Task spec

## 背景

p172 来自 2026-11-27 生产事故：从 US-zkc 复制新建 US-ads 并启动后，UI 顶部出现全局警告「运行时协调错误：Supervisor unreachable: ReadTimeout」约 5s 后自动消失，而启动本身成功（`failure_count=0`、`observed_state=running`、Supervisor start RPC 返回 200）。2026-11-28 核实代码：`runtime_coordinator.py:1300` 仍向 `/profiles/start` 发命令式 RPC，`1305-1309` 把 `httpx.ReadTimeout` 直接提升为 `last_coordinator_error`；`control_server.py:218` 的 `start_profile` handler 阻塞到冷启动全链路完成（实测约 15.2s）。

根因是架构缺陷，非超时常数问题：①同一意图两套控制协议——声明式 `desired_state`（Supervisor 收敛循环自主启停）与命令式 `/profiles/start`（Coordinator 再发一次）并存，两个收敛引擎追同一目标；②判断信号与事实来源错位——「启动是否成功」的事实由 `observed_state`/gateway visibility/容器状态表达，Coordinator 却用 start RPC 的 HTTP 结果表达，`ReadTimeout` 含义是「10s 没收到响应」而非「启动失败」；③长时异步工作流被建模成同步阻塞 RPC，耗时随镜像缓存、网络、负载而变，任何常数超时都可能假失败。调大超时属临时补丁，按铁律禁止。用户要求从开发铁律角度从根因修复。

## 契约区

### 范围

- Supervisor 成为唯一收敛引擎，`desired_state` 为唯一意图表达；Coordinator 不再调用 `/profiles/start`、`/profiles/stop` 判断收敛成败，删除 reconcile 决策与重试状态机。
- Supervisor 生命周期 RPC 改为返回 202 Accepted（携带 `operation_id`）立即受理，实际操作后台执行；控制面客户端统一短超时，长时等待交给状态观察循环，不再用 HTTP 超时判断成败。
- `last_coordinator_error` 仅记录权威状态上报的失败事件（进程退出、启动失败 observation）或业务级收敛超时（远大于基础设施抖动）；`httpx.TransportError`/`ReadTimeout` 只触发重试，不写用户可见错误、不进 SSE、不触发前端 banner。
- Coordinator 退化为观察/投影组件：订阅权威状态、刷新 transport/search-defaults、投影 SSE；「进行中」由 `observed_state=starting/stopping` 表达，错误横幅只剩真实失败语义。
- 破坏性清理：移除 start/stop 同步语义、协调器重试循环、前端把 TransportError 当协调错误的路径；涉及 supervisor control protocol、state protocol、SSE 契约与前端 banner 逻辑，不留兼容层。
- 覆盖三条同类路径：`_reconcile_running` 的 start RPC、`_reconcile_stopped` 的 stop RPC、`flush_pending_preview_policy`→`_post_preview_policy` 的超时提升路径。

### 非范围

- 不调大任何超时常数作为修复手段。
- `_notify_supervisor_state`（同 10s 但仅记录 warning、不进 UI）保持现状，影响面不同。
- 不改 `PATCH /profiles/{id}/runtime/desired-state` 的对外声明式语义。
- 不新增兼容 wrapper、双轨控制路径或 feature flag。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNN`。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-001：慢成功服务桩下（handler sleep 大于客户端超时后返回 200），从发起启动到 `observed_state=running` 全程，前端「运行时协调错误」横幅从未出现；启动最终成功且 `failure_count=0`。
- [ ] AC-002：Coordinator 的 reconcile 循环不再发起 `/profiles/start`、`/profiles/stop` 命令 RPC；单元断言整个收敛过程中无对应 HTTP 调用，命令式路径及重试状态机已删除。
- [ ] AC-003：`httpx.TransportError`/`ReadTimeout` 仅触发重试，不写入 `last_coordinator_error`、不进入 SSE、不触发前端 banner；仅权威失败事件（启动失败 observation、进程退出）或业务级收敛超时才写 `last_coordinator_error`。
- [ ] AC-004：Supervisor start/stop 生命周期 RPC 返回 202 + `operation_id` 立即受理，handler 不再阻塞到容器创建/浏览器就绪/stream 注册完成；控制面客户端使用短超时且不以该超时判断收敛成败。
- [ ] AC-005：「进行中」由 `observed_state=starting/stopping` 表达；前端区分进行中状态与错误，启动/停止过程中展示进行中而非错误横幅，终态后横幅语义与真实状态一致。
- [ ] AC-006：start、stop、preview-policy 三条同类路径均无 TransportError 提升为协调错误的通道；慢成功桩下三条路径全程无假错误横幅。
- [ ] AC-007：既有 runtime coordinator 单元与 E2E 回归通过；新增慢成功时序断言、权威失败事件写错误、TransportError 仅重试三类覆盖。
- [ ] AC-008：破坏性清理后无残留的命令式 start/stop 调用路径与兼容 wrapper；supervisor control protocol、state protocol、SSE 契约与前端 banner 逻辑的变更已同步到 `schemas/` 契约与前端。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 真实生产冷启动耗时不可控，AC-001/006 用可控慢成功服务桩在单元与 E2E 层断言「全程无横幅」，不依赖真实 15s 窗口；其余 AC 全部可自动测试：用 mock/ spy 断言 RPC 调用缺失、错误写入分流、202 立即返回、`observed_state` 投影与契约同步。

## 上下文区

- 关联 spec：docs/specs/runtime_lifecycle.md
- 来源：p172（2026-11-28 核实：Coordinator start RPC、`ReadTimeout` 提升为 `last_coordinator_error`、Supervisor 同步阻塞 handler 均在代码存在；根因为双收敛引擎与信号/事实错位，调超时属禁止的临时补丁）

### 有意不测

- `_notify_supervisor_state` 的 warning 路径：仅日志、不进 UI，影响面与本 bug 不同，保持现状不测。
- 真实生产容器的冷启动绝对耗时（依赖镜像缓存、网络、负载）：用慢成功服务桩控制时序替代，不作为 AC。

### 测试策略

- 单元层：断言 Coordinator 不再发起 start/stop 命令；权威失败事件才写 `last_coordinator_error`；TransportError 仅重试不写错误；覆盖 start/stop/preview-policy 三条路径。
- 集成/E2E 层：慢成功服务桩（handler sleep > client timeout 后返回 200）断言全程无 `Supervisor unreachable: ReadTimeout`；冷启动窗口订阅 SSE/轮询，断言全局错误横幅从未出现，区分进行中状态与错误。
- 门禁按 `docs/blueprint/testing.md`：`scripts/run_gates.sh` 与 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh`。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无

### 风险与回退

- 风险：删去命令式 RPC 后若 Supervisor 收敛循环未覆盖全部启动/停止触发场景，会导致实例不收敛；202 异步受理后 `operation_id` 的失败回传若未投影，真实失败可能无人可见。
- 回退：单实现 commit，失败时 `git revert`；不保留命令式路径或兼容开关。

### 依赖与约束

- `desired_state` 为唯一意图表达，Supervisor 为唯一收敛引擎；破坏性移除命令式路径，不留兼容层。
- 本 task 与 t113 同改 Supervisor 观察/SSE 面，不可在同一 worktree 并行；t113 的消费者感知模型应复用本 task 收敛后的观察/投影结果。
- 协议变更须同步 `schemas/` 与前端，不允许只改后端。

### Finalization 时更新的 blueprint

- `docs/specs/runtime_lifecycle.md`：front matter `tasks` 登记 t112。
- `docs/blueprint/architecture.md`：记录单一收敛责任主体、生命周期 RPC 异步意图化、错误只来自领域事实。
- `docs/blueprint/decisions/`：新增 ADR 记录「移除命令式生命周期 RPC、拒绝调超时常数」的决定与理由。
