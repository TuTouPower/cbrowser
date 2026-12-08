# Task spec

## 背景

2026-11-30 对最近 10 天全部 commit（t094–t116）做合并审阅后确认：t112 已把生命周期意图收敛到 Supervisor，t113 已引入按需媒体与空闲休眠，但剩余实现仍把「消费者需求」「媒体拓扑」「预览策略/订阅」「休眠意图」分散在 API、Gateway、Supervisor、Agent 四个所有者中，形成多条互不等价的路径：

- `supervisor/core.py:2667` 的 `ensure_stream_for_consumer` 直接调用 `_replace_stream_only(rebuild_network=False)`（`:2687`），不经过 `_stream_replacement_allowed`（`:523`），也不检查/重建媒体网；失败时每 5 秒重试（`supervisor/runner.py:595`），失败 3 次后扫描路径因预算耗尽无法再修复，形成重试风暴与不可自愈状态。按需路径、扫描路径、Media 拓扑修复和空闲回收各自决定何时扣预算、何时重试，缺少统一结算规则。
- `supervisor/core.py:2762` 只在 `viewer_handshake` 为真时更新 `handshaking`；Gateway 在最后一个 viewer 断开时发送 `active=False`（`gateway/server.py:227-235`），API 转为 `viewer_handshake=False`（`api/internal_gateway.py:158`），释放信号因此永远不清零。Stream 不存在或 Agent 未注册时 visibility 轮询返回 503，消费者需求永久为真，空闲休眠被阻止并放大上一问题。并且 Gateway 的「零 Viewer」目前没有独立证明：`foreground=false` 不等于无后台 socket，控制通道失败时也没有重投入口，迟到释放/轮询结果可能晚于新连接。
- 预览策略与预览兴趣被混成一个内存态：`api/runtime_coordinator.py:328-329` 的 pending policy/interest 在重启后丢失，`:912-922` 启动只重建 close 投递；`services/pending_delivery.py:22-25` 的 300 秒投递过期没有重建入口；`runtime_agent/preview_capture.py:415-426` 优先使用 Agent 内存中的旧 `_policy`，policy epoch 改变后会拒绝文件中的新策略。投递失败/API 重启后，预览可能长期停留在旧状态，或残留 `preview=True` 永久阻止空闲休眠。策略是持久配置 + 实例绑定文件，兴趣是有限期订阅，二者必须分开表达。
- `supervisor/core.py:2871-2906` 在状态缓存非权威时仍可无 `expected_intent_generation` 地写 idle_sleep；`adapters/database/repository.py:1474-1479` 只在代次非空时校验，缺少对「当前 running 手动意图」的最终拒绝。这里需要区分：**同一权威代次、已满足空闲条件的手动启动 Profile 允许被正常休眠**；缺陷是缺失/陈旧代次和旧决策覆盖新 manual 意图。

根因不是若干超时/清理补丁，而是**状态所有权与收敛边界不完整**：同一资源存在多套观察者、写入者和重试者；副作用只在内存中记录；释放事件没有进入单一消费者模型；休眠意图没有以权威代次作为最后栅栏。按开发铁律，必须删除这些并行路径，让一个权威状态源驱动全部收敛，而不是继续调大超时或增加局部重试。

## 契约区

### 范围

- **消费者需求单一模型**：Viewer、握手、自动化、预览四类需求统一进入一个权威消费者投影；所有释放事件必须可幂等地清除对应信号；未知信号按「有消费者」处理；空闲休眠只消费该投影。Gateway 必须提供「零 Viewer」证明（无 active viewer socket、无 handshaking、无前台/后台观看者），Supervisor 以实例/事件代次栅栏接受该证明；控制通道失败时保留重投入口，迟到释放/轮询不得覆盖新连接。
- **按需 Stream 单一收敛路径**：所有按需拉起、重建、媒体拓扑修复、空闲回收共享同一 singleflight、预算与退避；明确哪些动作扣预算、修网与建 Stream 是否同一次尝试、退避到期如何续跑。启动 Stream 前检查并修复媒体网与 Gateway 固定端点；纯浏览器空闲态也必须持续检测媒体拓扑漂移并在下一次扫描周期内收敛，而不是只在 Stream 存在或 Viewer 到达时才检查。
- **预览策略与订阅分离**：持久策略（DB `capture_preview`/epoch + 实例绑定 policy 文件）与有限期订阅兴趣分别表达；API 重启、投递过期、下游不可达、提交后落盘失败、旧 epoch/旧实例迟到都要按权威状态重新收敛；Agent 必须以当前实例策略为准，不允许旧内存 policy 覆盖新 epoch；预览兴趣按观察者（用户会话）独立持有有限期租约，单个释放/过期不影响其他观察者，最后一个归零才释放 Profile 级兴趣。
- **休眠意图栅栏**：idle_sleep 写入必须携带并校验权威 intent generation；同代次且状态缓存权威、满足空闲阈值时允许休眠（包括手动启动的 Profile）；状态缓存不权威、代次缺失/陈旧时不得休眠；Repository 对缺失或不匹配栅栏的 idle_sleep 必须 no-op；手动启动/停止始终优先。wake 写入路径同样按代次围栏。
- 补充覆盖失败、重启、迟到事件、竞态、代次隔离的单元、集成与真实栈验收测试。

### 非范围

- 不改变按需媒体、空闲休眠、预览的产品默认值或阈值；不以调大超时作为修复。
- 不把「手动启动的 Profile 永远不休眠」作为新语义；同代次合法休眠仍保留。
- 不新增兼容 wrapper、双轨控制路径或 feature flag；不重新引入命令式生命周期 RPC。
- 不处理 t118 的进程级缓存、自动代理探测配额、操作日志保留、测试/部署文案等资源与契约 hygiene；t118 独立交付。
- 不改变 t112 已冻结的 202 + 意图代次模型与 t113 的容器角色拓扑；媒体网形状以现行 Docker 实现（可路由 bridge + 声明式出口 ACL）为准，不以旧 internal 描述作为修复目标。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：最后一个合法 Viewer 断开，并且 Gateway 以实例/事件围栏证明「零 Viewer」（无 active viewer socket、无 handshaking、无前台/后台观看者）后，Supervisor 接受释放并立刻清除 `handshaking` 与媒体需求；即使 Stream 容器不存在或 Agent 未注册也同样生效。visibility 返回 503/timeout、Release 投递失败或 Gateway 重启不得被当作零 Viewer；控制通道恢复后必须重投/重建证明，迟到 Release 或迟到轮询结果不得清除新连接、新握手或新代次的消费者状态。释放被接受且无任何消费者后，Browser 保留到阈值，随后可进入空闲休眠；仅自动化/预览存在时保留 Browser 但不拉起 Stream。
- [x] AC-0002：同一实例的全部按需路径共享一份有界预算与退避：替换既有 Stream 的每次启动尝试（包括拓扑修复后立即启动）扣一次额度，fresh 按需仅启动失败时扣额度；媒体拓扑修复本身和空闲回收不单独扣额度；并发入口共用同一额度。三次失败后进入等待，修复前置条件恢复后无需重启 Supervisor、在约定退避点自动成功；永久冲突只得出稳定失败状态。既有 Gateway 瞬断恢复宽限和协议拒绝分支不得被预算规则破坏；首次带需求启动、always-on 和停机清理的归属必须在实现笔记中明确并测试。
- [x] AC-0003：无 Viewer 的纯浏览器 Profile 在媒体网缺失、配置漂移或 Gateway 固定端点未附着时，Supervisor 在下一次周期性扫描内（不晚于 30 秒）检测并修复拓扑；修复过程不拉起 Stream、不重启 Browser、不改变 Browser PID，网络回到合规固定端点。未知端点、同名外部网络、固定 IP 被占用时保持拒绝/隔离语义，不静默重编号。
- [x] [deploy] AC-0004：在真实 Docker/Chrome 拓扑中注入媒体网缺失、Gateway 未附着与受管媒体网配置漂移，先证明材料故障确实发生，再验证系统自动修复并完成按需 Stream 拉起。每种修复后浏览器请求到首帧的时延 ≤ 20.0 秒；打开 3 个独立 Viewer 取首帧中位数 ≤ 5.0 秒、休眠唤醒全链路中位数 ≤ 20.0 秒沿用 t113 既有 3 次样本口径（2026-12-01 用户确认按本机真实栈基线放宽，p189）。每次需求只创建一个 Stream，固定端点/IPAM 正确，Browser 实例/PID 与 IPC/X11/Pulse 通道不变；失败时保留可观测失败状态，不以无限拉起或桩结果替代。
- [x] AC-0005：预览策略以 DB 中的 `capture_preview`/epoch 与实例绑定 policy 文件为权威；API 重启或投递过期后从权威状态重建/重取策略，Agent 使用当前 epoch，不继续使用旧内存 policy。DB 已提交但 policy 文件落盘失败、投递过期、下游不可达、旧 epoch/旧实例迟到时，系统分别恢复当前策略或明确失败；关闭预览必须停止捕获并清帧，旧事件不得复活。预览兴趣按观察者（用户会话）独立持有有限期租约：单个观察者释放或过期不得取消其他观察者的捕获；只有最后一个观察者归零后才向 Supervisor 释放 Profile 级兴趣。API 重启不假定未过期兴趣仍有效，Supervisor 按绝对租约到期清除；合法新请求重新建立租约并在当前实例恢复捕获。
- [x] AC-0006：同一权威代次、状态缓存权威、无消费者且达到空闲阈值的 idle_sleep 可以把手动启动的 Profile 从 running 转为 idle_sleep/stopped；缺失/陈旧 `expected_intent_generation` 不产生状态变更（内部接口返回 HTTP 200 且状态不变，公开 desired-state 仍保持 202 契约）。新 manual start/stop 代次高于旧休眠决策时旧决策必须 no-op；休眠 RPC 在途时新消费者到达不得写 stopped；旧 wake 在新 manual stop 后不得复活；手动重新启动后的空闲计时从新的启动观测或消费者清零点重算。wake 写入路径同样携带并校验代次。
- [x] AC-0007：Viewer、握手、自动化、预览、Gateway release 的更新与释放都经过同一消费者投影；源码中不存在绕过该投影的独立 `handshaking`/`wants_media` 写入路径；未知信号 fail-safe，释放幂等，后台仍有活动 viewer socket 时不得当作零 Viewer，旧释放/旧轮询不得覆盖新状态。
- [x] AC-0008：既有 t112/t113 运行时、预览、Gateway 与媒体回归通过；新增零 Viewer 证明、迟到/丢失释放、预算冻结时钟、无需求修网、策略/兴趣重启、手动意图竞态与代次隔离断言；真实栈证据归属 AC-0004，其余行为可由单元/集成测试独立验证。已知 t095 时序测试在并行门禁下属于既有测试缺陷，由 t118 AC-0006 修复；`test_supervisor_real_container_retry_e2e` 的宿主容器创建耗时基线缺陷已登记 p188，主仓 main 同样失败，t117 只接受该条外的完整 E2E 失败。t117 若命中既有 flake，必须单跑复核并记录，不能直接判为 t117 行为回归，也不能把其他确定性 E2E 或非 flake 套件失败吞掉。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- AC-0004 标记 `[deploy]`：依赖真实 Docker 媒体网、Gateway 与 Chrome 首帧，使用黑盒 E2E 真实验证；无真实栈时不得用配置或桩结果冒充已验。
- AC-0001、AC-0002、AC-0003、AC-0005、AC-0006、AC-0007、AC-0008 可自动测试：用可控时钟、慢/失败 Stream 桩、媒体网漂移桩、Gateway 零 Viewer 证明/迟到事件、API 重启状态重建、代次竞态状态机与消费者投影单测覆盖；AC-0008 的非 E2E 门禁与 E2E 回归在测试策略中执行。

## 上下文区

- 关联 spec：docs/specs/runtime_lifecycle.md
- 关联 spec：docs/specs/profile_preview.md
- 关联 spec：docs/specs/webrtc_remote_display.md
- 来源：2026-11-30 最近 10 天 commit 合并审阅（t094–t116）的 P1 生命周期问题；代码核对于 2026-11-30 完成，证据见 `supervisor/core.py`、`gateway/server.py`、`api/internal_gateway.py`、`api/runtime_coordinator.py`、`runtime_agent/preview_capture.py`、`adapters/database/repository.py` 的对应行与 `.scratch/review_10d/{on_demand_stream_retry_storm,viewer_release_handshaking_stale,preview_policy_interest_restart_resync_gap,idle_sleep_manual_intent_fence_gap}/repro.py`。
- 来源：2026-11-30 Codex 对 t117/t118 的规格审阅（/tmp/codex_review_t117_t118.txt）；已按审阅项补齐手动休眠成功分支、零 Viewer 证明、预算结算、无需求修网、首帧量纲、策略/兴趣分离与跨 task 边界。

### 有意不测

- 第三方 Selkies/Chrome 内部重连细节：以首帧与 Stream singleflight 行为为边界，不逐个探测浏览器内部状态。
- 生产环境真实冷启动绝对耗时：用可控慢成功桩和冻结时钟验证「无错误、无重复拉起」，不以固定超时放大为修复。
- 真实网络路径上的 DNS/TLS/代理差异：由既有网络与代理套件覆盖，不在本 task 重复。

### 测试策略

- 单元层：消费者投影释放幂等、零 Viewer 证明与迟到事件、未知信号 fail-safe、失败/成功 Stream 桩的预算与退避、媒体网漂移检测、preview policy/interest 重启重建、idle_sleep 代次竞态与同代次合法休眠。
- 集成层：API 重启后的 policy 重建；Gateway active=False 投递失败/恢复与双 Viewer；媒体网重建后 Stream singleflight；非权威状态缓存下的休眠拒绝；同代次手动启动后阈值休眠成功。
- 真实栈：`CBROWSER_RUN_E2E=1 scripts/run_gates.sh`，覆盖 AC-0004 的媒体网缺失、配置漂移、Gateway 重附着、固定端点、Stream 单次创建、Browser PID 与 3 次首帧指标；沿用现有 t113 E2E 的重连上限 20 秒。
- 门禁按 `docs/blueprint/testing.md`：变更完成先跑 `scripts/run_gates.sh`；需要部署证据时跑 `CBROWSER_RUN_E2E=1 scripts/run_gates.sh`。t095 已知 flake 由 t118 AC-0006 修复，命中时按上文单跑复核并留证。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无

### 风险与回退

- 风险：零 Viewer 证明的租约/围栏过严可能延迟休眠；共享预算可能阻塞合法首连；API 重启不恢复兴趣会让预览短暂暂停；休眠栅栏过严会让 Profile 长期不休眠。
- 回退：单实现 commit，失败时整体 `git revert`；不保留双轨路径或兼容开关。

### 依赖与约束

- 以 t112 的意图代次/权威观测和 t113 的纯浏览器就绪态为基线；不重新引入命令式生命周期 RPC。
- t117 与 t118 不在同一 worktree 并行；t118 已在 front matter 登记 `conflicts_with=t117`，该边为对称冲突提示而非硬依赖。t117 的生命周期模型须先稳定；t118 的探测/缓存/日志资源收口在 t117 之后再实施。
- 媒体拓扑以现行 Docker adapter 的固定端点、可路由 bridge 与出口 ACL 实现为准，不以旧 internal 网桥描述作为目标。

### Finalization 时更新的 blueprint

- `docs/specs/runtime_lifecycle.md`：登记本 task，补充消费者零证明与释放、按需媒体预算/拓扑修复、预览策略与订阅分离、休眠意图栅栏。
- `docs/specs/profile_preview.md`：记录持久策略、实例绑定文件与有限期订阅兴趣的权威关系及重启恢复。
- `docs/specs/webrtc_remote_display.md`：同步现行 Docker 媒体网形状与按需 Stream 恢复约定，删除或修订过时的 internal 桥表述。
- `docs/blueprint/architecture.md`：记录单一消费者/资源收敛边界与删除并行重试路径。
- `docs/blueprint/decisions/`：新增 ADR 记录「状态所有权与收敛边界」的取舍。
