---
pid: "p172"
slug: "coordinator_start_timeout_false_error"
status: "closed"
resolution: "transferred"
reason: "已核实双收敛引擎与 RPC 假错误仍在，按铁律移除命令式路径，转交 t112"
fix_ref: "t112"
---
# p172 双收敛引擎与命令式生命周期 RPC 导致冷启动误报协调错误

- 现象：从 US-zkc（`e2d42b01-1ad2-407e-a603-f906c4e573dc`）复制新建 US-ads（`0ce87315-7296-4eea-9c87-6ef10143b004`）并启动后，UI 顶部出现全局警告横幅「运行时协调错误：Supervisor unreachable: ReadTimeout」，随后自动消失（用户感知约两秒，日志实测约 5s）。启动本身成功：`profile_runtimes.failure_count=0`、`observed_state=running`、supervisor `POST /supervisor/v1/profiles/start` 返回 200（17:30:29.464Z）。SSE 历史 event 75 记录错误、event 76/77 清除。
- 影响：任何需要新建 browser/stream 容器的冷启动都会在启动中展示假协调错误横幅，误导用户以为启动失败，且 UI 错误与真实运行状态撕裂。同类位点：①`_reconcile_running` 的 start RPC（`runtime_coordinator.py:1304`，本次事故）；②`_reconcile_stopped` 的 stop RPC（`:1381`），同一客户端与同构的同步阻塞 handler（`control_server.py:279-299`，含 `container.stop(timeout=8)` 与清理），同一架构缺陷；③`flush_pending_preview_policy`→`_post_preview_policy`（`:1142`）的超时异常被 `_reconcile_profile_loop` 兜底为 `Coordinator error: ReadTimeout`（`:1449`），同类误报路径。单列：`_notify_supervisor_state`（`:1072`）同为 10s 但仅记录 warning、不进 UI，影响不同。
- 根因：产品缺陷（架构设计，非超时常数问题）。分层如下：
    1. **同一意图两套控制协议，声明式与命令式并存**：`desired_state` 是声明式意图（API `PATCH /profiles/{id}/runtime/desired-state`），Supervisor 收敛循环读它自主启停（`supervisor/core.py:1497-1500`）；`/profiles/start` 是命令式意图，Coordinator 再发一次（`api/runtime_coordinator.py:1246-1327`）。日志证明后者冗余：17:30:14.302Z API 发 state-change notice 后 Supervisor 自主完成整个启动；17:30:29.463Z Coordinator 的 start 返回 `Profile already active`。两个收敛引擎追同一目标，API 那份还用 RPC 结果判断自己「那份」收敛的成败。
    2. **判断信号与事实来源错位**：「启动是否成功」的事实由 `observed_state` / gateway visibility / container 状态表达；Coordinator 用 start RPC 的 HTTP 结果表达。`httpx.ReadTimeout` 的含义是「10s 内没收到响应」，不是「启动失败」，却被直接提升为 `last_coordinator_error`（`runtime_coordinator.py:1305-1309`），而 Supervisor 侧照常完成，产生 UI 横幅与真实状态撕裂。
    3. **长时异步工作流被建模成同步阻塞 RPC**：Supervisor `start_profile` handler 阻塞到冷启动全链路完成（`control_server.py:218-252`，含容器创建、浏览器就绪、stream 注册、visibility 就绪），实测 17:30:14.3Z→17:30:29.46Z ≈15.2s。耗时因镜像缓存、网络、负载而变，任何常数超时都可能假失败；调大超时只是换一个任意常数，属临时补丁，禁止采用。
    4. 传导链：`ReadTimeout` → `set_last_error("Supervisor unreachable: ReadTimeout")` → SSE `last_coordinator_error` → `AppLayout.tsx:306-310` 全局 Banner（`i18n.tsx:643`）→ 下一轮 reconcile（backoff 0.5s）读到 running 后 `clear_last_error`（`:1288`），横幅消失。注：gateway visibility 503「Agent has not reported yet」的 12 次重试（17:30:28.233–17:30:29.425Z）是设计内重试，非本次用户可见错误。
- 修复方向（架构，拒绝补丁）：
    - **单一收敛责任主体**：`desired_state` 是唯一意图表达，Supervisor 是唯一收敛引擎；Coordinator 不再调用 `/profiles/start` / `/profiles/stop` 判断成败，删掉 reconcile 决策与重试状态机。
    - **生命周期 RPC 改异步意图**：start/stop 返回 202 Accepted（携带 operation_id）立即受理，实际操作后台执行；控制面客户端统一短超时，长时等待交给状态观察循环，而非 HTTP 超时。
    - **错误只来自领域事实**：`last_coordinator_error` 仅记录权威状态上报的失败事件（进程退出、启动失败 observation）或业务级收敛超时（远大于基础设施抖动）；`httpx.TransportError` 只触发重试，不写用户可见错误。
    - **Coordinator 退化为观察/投影组件**：负责订阅权威状态、刷新 transport/search-defaults、投影 SSE；「进行中」由 `observed_state=starting/stopping` 表达，错误横幅只剩真实失败语义。
    - **破坏性清理**：移除 start/stop 同步语义、协调器重试循环、前端把 TransportError 当协调错误的路径；不留兼容层。涉及 supervisor control protocol、state protocol、SSE 契约与前端 banner 逻辑，属跨模块重构。
- 测试缺口：`tests/unit/test_api_runtime_coordinator.py::test_coordinator_unreachable_sets_error_and_recovers` 用瞬时 `ConnectError`、`test_coordinator_start_rpc_success` 立即返回 200，均未覆盖「Supervisor 处理慢于客户端超时但最终成功」；`tests/e2e/test_runtime_coordinator_e2e.py:74` 只在收敛后断言 `last_coordinator_error is None`，热缓存使冷启动耗时 \<10s，掩盖竞态，且无「启动过程中横幅从未出现」断言。应补：①单元层断言 Coordinator 不再发起 start/stop 命令、权威失败事件才写 `last_coordinator_error`、TransportError 仅重试不写错误；②慢成功服务桩（handler sleep > client timeout 后返回 200）断言全程无 `Supervisor unreachable: ReadTimeout`；③E2E 层在冷启动窗口订阅 SSE/轮询，断言全局错误横幅从未出现，并区分「进行中」状态与错误；④覆盖 start、stop、preview-policy 三条同类路径。
- 线索：`.scratch/us_ads_bug/repro_timeout.py`（慢成功服务桩 + 0.1s 客户端超时，稳定复现先 `Supervisor unreachable: ReadTimeout`、下一轮 reconcile 清除）；`.scratch/us_ads_bug/sse_history.txt`（event 75 错误，76/77 清除）；`.scratch/us_ads_bug/sse_probe.txt`；docker logs `cbrowser-api` / `cbrowser-supervisor` / `cbrowser-0091-*` 17:30:14–17:30:30Z。
- 处理：t112；resolution=transferred；reason=已核实双收敛引擎与 RPC 假错误仍在，按铁律移除命令式路径，转交 t112
