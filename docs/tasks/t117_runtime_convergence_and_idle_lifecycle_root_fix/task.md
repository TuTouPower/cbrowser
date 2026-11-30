# Task spec

## 背景

2026-11-30 对最近 10 天全部 commit（t094–t116）做合并审阅后确认：t112 已把生命周期意图收敛到 Supervisor，t113 已引入按需媒体与空闲休眠，但剩余实现仍把「消费者需求」「媒体拓扑」「预览投递」「休眠意图」分散在 API、Gateway、Supervisor、Agent 四个所有者中，形成多条互不等价的路径：

- `supervisor/core.py:2667` 的 `ensure_stream_for_consumer` 直接调用 `_replace_stream_only(rebuild_network=False)`（`:2687`），不经过 `_stream_replacement_allowed`（`:523`），也不检查/重建媒体网；失败时每 5 秒重试（`supervisor/runner.py:595`），失败 3 次后扫描路径因预算耗尽无法再修复，形成重试风暴与不可自愈状态。
- `supervisor/core.py:2762` 只在 `viewer_handshake` 为真时更新 `handshaking`；Gateway 在最后一个 viewer 断开时发送 `active=False`（`gateway/server.py:227-235`），API 转为 `viewer_handshake=False`（`api/internal_gateway.py:158`），释放信号因此永远不清零。Stream 不存在或 Agent 未注册时 visibility 轮询返回 503，消费者需求永久为真，空闲休眠被阻止并放大上一问题。
- 预览策略与预览兴趣仍是 API 内存态：`api/runtime_coordinator.py:328-329` 的 pending policy/interest 在重启后丢失，`:912-922` 启动只重建 close 投递；`services/pending_delivery.py:22-25` 的 300 秒投递过期没有重建入口；`runtime_agent/preview_capture.py:415-426` 优先使用 Agent 内存中的旧 `_policy`，policy epoch 改变后会拒绝文件中的新策略。投递失败/API 重启后，预览可能长期停留在旧状态，或残留 `preview=True` 永久阻止空闲休眠。
- `supervisor/core.py:2871-2906` 在状态缓存非权威时仍可无 `expected_intent_generation` 地写 idle_sleep；`adapters/database/repository.py:1474-1479` 只在代次非空时校验，缺少对「当前 running 手动意图」的最终拒绝。手动启停优先语义存在竞态缺口。

根因不是若干超时/清理补丁，而是**状态所有权与收敛边界不完整**：同一资源存在多套观察者、写入者和重试者；副作用只在内存中记录；释放事件没有进入单一消费者模型；休眠意图没有以权威代次作为最后栅栏。按开发铁律，必须删除这些并行路径，让一个权威状态源驱动全部收敛，而不是继续调大超时或增加局部重试。

## 契约区

### 范围

- **消费者需求单一模型**：Viewer、握手、自动化、预览四类需求统一进入一个权威消费者投影；所有释放事件必须可幂等地清除对应信号；未知信号按「有消费者」处理；空闲休眠只消费该投影。
- **按需 Stream 单一收敛路径**：所有拉起、重建、销毁、媒体拓扑修复共享同一 singleflight/预算/退避；在启动 Stream 前检查并修复媒体网与 Gateway 固定端点；纯浏览器空闲态也必须持续可检测媒体拓扑漂移并收敛，而不是只在 Stream 存在时才检查。
- **预览副作用统一投递**：预览策略与预览兴趣以持久状态/权威文件为源；API 重启或投递过期后自动重建/重取，不依赖内存 pending；Agent 以当前权威策略为准，不允许旧内存 policy 覆盖新 epoch。
- **休眠意图栅栏**：idle_sleep 写入必须携带并校验权威 intent generation；状态缓存不权威时不得休眠；Repository 对缺失/过期栅栏的 idle_sleep 必须拒绝，手动启动/停止始终优先。
- 补充覆盖失败、重启、竞态、代次隔离的单元、集成与真实栈验收测试。

### 非范围

- 不改变按需媒体、空闲休眠、预览的产品默认值或阈值，不调整超时常数作为修复手段。
- 不新增兼容 wrapper、双轨控制路径或 feature flag。
- 不处理 t118 的进程级缓存、自动代理探测配额、操作日志保留、测试/部署文案等资源与契约 hygiene；t118 独立交付。
- 不改变 t112 已冻结的 202 + 意图代次模型与 t113 的容器角色拓扑。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNN`。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-001：最后一个合法 Viewer 断开且不存在其它握手/自动化/预览消费者时，即使 Stream 容器不存在或 Agent 未注册，Supervisor 的 `handshaking` 与媒体需求也立即清零；该 Profile 随后满足空闲休眠条件，不会被残留需求永久阻止。
- [ ] AC-002：按需 Stream 拉起失败时只存在一条受全局替换预算与退避约束的重试路径；同一实例在 300 秒窗口内的失败尝试不超过既定上限，不再每 5 秒无条件重试；任意失败尝试不会先耗尽预算而使后续扫描无法执行一次媒体拓扑修复。
- [ ] AC-003：媒体网缺失、配置漂移或 Gateway 固定端点未附着时，按需 Stream 在启动前先收敛拓扑；拓扑修复成功后只拉起一次 Stream，Viewer 在约定时限内收到首帧；失败时保持明确的可观测失败状态并在下一次有界重试中恢复，不出现无限拉起循环。
- [ ] AC-004：[deploy] 在真实 Docker/Chrome 拓扑中，闲置 Stream 被销毁、媒体网被删除或重建、随后首个合法 Viewer 到达时，系统自动修复媒体拓扑并完成一次按需 Stream 拉起，首帧在约定时限内出现；重复接入不会并行拉起多个 Stream。
- [ ] AC-005：API 重启或预览策略投递过期后，预览策略与预览兴趣从权威持久状态重新收敛；Agent 应用当前 epoch 的策略，不继续使用旧内存 policy；过期/丢失的 preview interest 不再永久阻止空闲休眠，重新产生合法预览请求时能恢复捕获。
- [ ] AC-006：状态缓存不权威、缓存代次陈旧或用户刚写入 manual running/stopped 时，idle_sleep 意图不会覆盖更新的手动意图；Repository 对缺失或不匹配的 `expected_intent_generation` 拒绝 idle_sleep；手动启动/停止始终优先，且 source/generation 在 API 与 Supervisor 间保持一致。
- [ ] AC-007：Viewer、自动化、预览、握手四类需求的更新与释放都经过同一消费者投影；源码中不存在绕过该投影的独立 `handshaking`/`wants_media` 写入路径，单元测试覆盖未知信号、释放幂等和并发到达。
- [ ] AC-008：既有 t112/t113 运行时、预览、Gateway 集成与 E2E 回归通过；新增成功、失败、重启、竞态与代次隔离断言；项目门禁 `scripts/run_gates.sh` 与 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- AC-004 标记 `[deploy]`：依赖真实 Docker 媒体网、Gateway 与 Chrome 首帧，使用黑盒 E2E 真实验证；无真实栈时不得用配置或桩结果冒充已验。
- AC-001、AC-002、AC-003、AC-005、AC-006、AC-007 可自动测试：用可控时钟、慢/失败 Stream 桩、媒体网漂移桩、API 重启状态重建、代次竞态状态机与消费者投影单测覆盖；AC-008 由项目门禁与 E2E 回归覆盖。

## 上下文区

- 关联 spec：docs/specs/runtime_lifecycle.md
- 关联 spec：docs/specs/profile_preview.md
- 关联 spec：docs/specs/webrtc_remote_display.md
- 来源：2026-11-30 最近 10 天 commit 合并审阅（t094–t116）的 P1 生命周期问题；代码核对于 2026-11-30 完成，证据见 `supervisor/core.py`、`gateway/server.py`、`api/internal_gateway.py`、`api/runtime_coordinator.py`、`runtime_agent/preview_capture.py`、`adapters/database/repository.py` 的对应行。

### 有意不测

- 第三方 Selkies/Chrome 内部重连细节：以首帧与 Stream singleflight 行为为边界，不逐个探测浏览器内部状态。
- 生产环境真实冷启动绝对耗时：用可控慢成功桩和冻结时钟验证「无错误、无重复拉起」，不以固定超时放大为修复。

### 测试策略

- 单元层：消费者投影释放幂等、未知信号 fail-safe、失败/成功 Stream 桩的预算与退避、媒体网漂移检测、preview policy/interest 重启重建、idle_sleep 代次竞态。
- 集成层：API 重启后的投递重建；Gateway active=False 释放；媒体网重建后 Stream singleflight；非权威状态缓存下的休眠拒绝。
- 真实栈：`CBROWSER_RUN_E2E=1 scripts/run_gates.sh`，覆盖 AC-004 的媒体网修复与首帧，以及 t112/t113 既有 E2E。
- 门禁按 `docs/blueprint/testing.md`：`scripts/run_gates.sh` 与 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh`。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无

### 风险与回退

- 风险：消费者释放与 Stream 收敛共享锁/预算后可能阻塞已有 Viewer；API 重启重建策略可能覆盖更新的 epoch；休眠栅栏过严会让 Profile 长期不休眠。
- 回退：单实现 commit，失败时整体 `git revert`；不保留双轨路径或兼容开关。

### 依赖与约束

- 以 t112 的意图代次/权威观测和 t113 的纯浏览器就绪态为基线；不重新引入命令式生命周期 RPC。
- 与 t118 不并行修改 `supervisor/core.py`、`services/profile_service.py` 之外的共同运行时文件；t118 负责进程级资源与契约 hygiene。
- 任何状态变更必须以单一代次为栅栏；不新增持久化列，除非现有权威状态无法表达。

### Finalization 时更新的 blueprint

- `docs/specs/runtime_lifecycle.md`：登记本 task，补充消费者释放、按需媒体拓扑修复、预览投递重建与休眠意图栅栏。
- `docs/specs/profile_preview.md`：记录 preview policy/interest 重启与过期后的权威来源。
- `docs/blueprint/architecture.md`：记录单一消费者/资源收敛边界与删除并行重试路径。
- `docs/blueprint/decisions/`：新增 ADR 记录「状态所有权与收敛边界」的取舍。
