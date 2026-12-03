---
slug: runtime_lifecycle
status: active
tasks: [t119, t118, baseline, t075, t076, t078, t082, t083, t091, t097, t098, t107, t112, t113, t114, t115, t117]
---
# 需求规范：Runtime 生命周期协调

本文描述 t005 实现行为，运行意愿协调由 t007 补充。入口鉴权、正式 Gateway、最终 Compose 与用户数据迁移仍由后续 task 交付；生效状态以 specs_index 和最终 task 验收为准。

## 权限与隔离

- API 是唯一 SQLite 写入者。Supervisor 经内部 Bearer RPC 获取不可变配置、绑定实例、上报观测和持久事件，不挂载数据库。只有 Supervisor 持有 Docker Socket。
- 每个 Profile 独立 Browser/Stream 容器、用户数据、Xauthority、Pulse 与网络；Stream 仅共享对应 Browser IPC，不挂用户数据或 Browser Agent Socket。挂载必须规范化并保持所属 Profile，路径穿越、链接逃逸和跨 Profile 别名被拒绝。
- Runtime 保持非 root、只读根、cap-drop ALL、restart policy no。Browser 启动前由其常驻 Policy Agent（t082，ADR 039：仅 NET_ADMIN、只读根、与目标同 netns、UDS 协议）在其网络命名空间安装 IPv4/IPv6 策略，gate 确认实例、角色与 ready 标记后才执行业务入口；失败封闭，不修改宿主网络策略。Stream 自 t097 起没有 Policy Agent、启动 gate 与已安装规则：它直接以镜像自有入口启动，出口隔离由 t102 的 per-Profile 媒体网桥声明式 ACL 保证（见下文媒体网络条目），Supervisor 稳态不巡检、修复或接管任何 Stream 策略。Policy Agent 只为 Browser 保留，容器名 `<prefix>-<NNNN>-policy-agent`、与沙箱同属 `<prefix>-profiles` 分组（service `<NNNN>-policy-agent`），身份仍以 deployment/profile/instance/config version/目标容器标签全等校验。
- Browser 公共目的地址可达，私有/保留地址默认拒绝，代理只按配置地址/端口例外；Stream 不安装地址规则，其可达面由媒体网桥 ACL 决定：只允许到本 Profile Gateway 信令和已建立媒体 UDP 回复，拒绝公网、局域网、宿主其它服务、其它 Profile 与 Browser 的其它网络。独立 bridge 本身不构成隔离证明，出口规则安装失败时不得启动 Stream。

## 运行意愿协调

- 用户只经 `/api/v1` 设置运行意愿；持久化期望状态是唯一意图表达，Supervisor 作为唯一收敛引擎自主启动/停止该 Profile 的 Browser/Stream（t112，原内部认证命令 RPC 已删除）。启动/停止入口返回 202 受理回执并携带意图代次与幂等标识，前端与测试不直调 Supervisor。
- 传输异常不写用户可见错误，运行意愿保留；用户可见错误仅来自权威失败事件（启动失败观测、进程异常退出）或按意图代次计时的业务级收敛超时（默认 300 秒，自意图持久化起算）。意图代次是仅由期望状态写入递增的 `intent_generation`，权威观测/绑定/事件消费不得重置计时；新代次收敛后清除错误，陈旧代次失败被丢弃（t112）。API 重启时未收敛意图由 Supervisor 自主采纳，未完成的附带投递（预览策略、接管关闭确认）由持久化代次重建并带退避与过期，到期失败开放清理持久 pending 标志。
- 未配置 Supervisor 时 API 默认显式禁用协调并报告；`CBROWSER_REQUIRE_SUPERVISOR=1` 时缺失配置拒绝启动，生产部署必须启用。

## 集合运行投影与 SSE 围栏（t076，t098 修订）

- 运行状态随有界集合页交付（t098）：每行自带运行投影（含 `state_revision`），列表、卡片、工作台入口与切换器只读集合行，不再有全库运行摘要，也不再按环境逐个请求 runtime；全局协调器错误读紧凑读模型 `GET /api/v1/profiles/runtime-alerts`。
- SSE `runtime_state` 事件带 `state_revision` 单调围栏（与集合读取、操作结果共用）：旧修订的迟到事件丢弃，重复/重放事件无副作用且不触发列表重取；有效事件原地更新运行缓存与集合行，重连后以服务端快照为准。

## 停止后删除协调（t078）

- 删除目标先收敛运行态再清理数据：删除意图在 Profile 锁内把运行意愿置为 stopped，等待观测状态离开 running/starting/stopping 且无活动写者后，才允许进入数据清理；等待超时或写者无法确认时删除失败、数据不动，不强删运行中实例。
- 清理前记录停止时绑定的 `runtime_instance_id` 并复核：清理时若已有新实例绑定，删除失败而不误删——旧实例的迟到事件同样不能作用于新实例或已删除目标（与 SSE `config_version` 围栏同一口径）。
- 删除意图持久化（`profile_deletions`），API 启动时恢复未终结意图继续推进；客户端关闭、网络重试与服务重启都不丢失已接受的删除结果。

## 生命周期与代际

- API 已记录 running 意愿后，Supervisor 读取指定不可变版本启动实例；配置失败不能猜默认值。Profile 锁串行生命周期请求，相同已运行实例启动返回现有会话。
- UDP mux 端口池为 30000–30991，Profile 独立分配且内外一致。耗尽返回明确错误；已绑定但尚未获得端口的实例通过稳定启动失败事件收敛，不释放其他 Profile 端口。
- Browser 就绪要求 Profile、实例、配置版本、真实 PID 和运行通道均匹配；Stream 必须完成 Gateway 注册后才报告 running。旧就绪文件不能让新实例提前成功。
- 字体就绪是 Browser 就绪的组成部分（t075）：Runner 在启动浏览器前对实际挂载的字体集做一次真实验证（manifest/平台/逐文件哈希 + 以实例 fontconfig 跑 `fc-list` 枚举有效字体），结论写入 `runner_info`；Agent 健康 `ready` 要求字体结论为 verified，结论缺失或失败一律不就绪。Supervisor 在构造挂载时先确认字体源目录真实存在，缺失即启动失败，不允许容器运行时把缺失源建成空目录后零字体运行。普通配置修改只生成新配置版本，不触碰 Cookie 与登录会话存储。
- 停止携带 operation_id 和 runtime_instance_id。相同请求可重放，相同操作 ID 配不同请求冲突；旧代停止不终止新代。依次标记不可用、等待 Viewer 断开确认、停止 Stream、停止 Browser、删除所属网络，确认释放后回收端口。
- 重建 Browser 前先移除旧自有容器，再清理 Chromium singleton 锁链接。只移除已终止实例的临时入口，不跟随链接修改用户文件。
- 原生标签关闭（t114）：关闭普通浏览窗口的唯一标签页时，引擎在同一窗口补一个空白新标签页，Browser Runtime 与 Viewer 会话继续运行。每个窗口独立应用该行为。关闭确认取消时原页保留，已生成的空白页也保留。
- 环境管理与工作台的方形「停止环境」使用同一个停止操作。停止释放目标环境的运行资源，保留已持久化的浏览器数据，供重新启动同一环境时使用。

## 故障与恢复

- Native 事件按所属目录、Profile、实例与配置代际验证，落入持久 spool；API 按 event_id 去重和实例 fence 消费。正常退出清除运行意愿；异常退出保留意愿并累计实际失败数。
- 首次异常后按 2/10/30 秒各重试一次，三次重试均失败后 failure_count=4 并阻断。期限从 API 持久时间计算，Supervisor 重启不重新开始完整等待；失败计数和阻断仅以 API 为权威。
- 手动重试经 API 幂等事务解除阻断；旧手动操作重放不能绕过后来形成的新阻断。手动意愿变化可取消等待中的旧重试，不取消已经进入 Docker 创建的工作。
- API 离线、认证失败或 Docker 扫描失败时保留健康容器。Supervisor SIGKILL 重启后核对意愿、代际、策略 gate、实际端口与注册状态接管，正常停服不终止健康 Runtime。
- 已绑定实例但无对应 Browser 时，使用稳定 missing_runtime 事件收敛并进入正常退避；活跃 Profile 锁期间不合成退出。created/paused/restarting 不视为已退出。
- 已读取的 Native 退出事件即使首次上传失败，也优先于 Docker/missing 合成事件，防止正常退出被误记异常并重启。
- 启动独占锁内回收严格匹配归属的 cache-init/network-policy helper。周期扫描不回收临时 helper；网络清理遇未知端点失败，不强制断开其他对象。

## 停止结果、事件投递与默认搜索（t022）

- 停止命令的结果与观测分离：命令结果为 stopped（实际停止）/already_absent（确认不存在）/superseded_noop（目标已被新实例取代且不触碰新实例），同 operation 重放返回同一结果；消费方只按权威观测记录判定已停止，不把请求成功当作观测停止。生命周期冲突以类型化错误返回 409，端口耗尽 503。
- 诊断事件投递三态：已接受才推进业务状态；永久语义拒绝只入死信一次并持久推进游标；认证/限流/网关类失败为暂不可用，保持待投递重试。
- 默认搜索初始化与浏览器 readiness 分离（D1=B）：有界 best-effort 执行，结果以独立类型化状态呈现（applied/failed/disabled/pending）；失败不写成功 marker、不阻断启动。重试经 API→Supervisor→Agent UDS 的围栏通道（绑定当前实例、request_id 幂等），在 Runner 活 context 上执行，不重启浏览器；只有验证成功才记录成功，正常启动不覆盖用户后续手动选择。

## 基础设施替换后的持续收敛与分层观测（t026）

- 媒体网络固定端点规格：新建网络使用 Supervisor 分配的显式 subnet/ip_range，Gateway 附着在 range 外的固定端点；分配失败（池耗尽/冲突/端点被占/标签不符）显式失败，不退回随机地址。既有不合规网络经 Stream-only 替换重建迁移，Browser 容器、页面、IPC/X11 与 Profile 数据不变。自 t102 起媒体网络为受 ACL 管理的可路由 bridge：Stream 启动前由宿主侧声明式 nftables 规则限制其出口，只允许本 Profile 固定 Gateway 信令与已建立媒体 UDP 回复；Stream IPv6 关闭，UDP mux 只发布宿主回环。拓扑修复或 ACL 安装失败时不得启动 Stream；旧 internal 桥描述不再是当前目标。
- 稳态收敛只修复漂移层：附着漂移只重新附着；可修复的未注册走有界 Stream-only 替换；Browser 策略漂移立即 fail-closed 并报告 error、不自动 teardown；协议级注册拒绝（版本/凭证/身份/载荷/实例未绑定）不替换并报 failed；Gateway 不可达只呈现 recovering。Stream 容器在跑但 Agent 已知未注册时不视为活跃对。Stream 无策略可漂移：策略状态不可确认的 30 秒预算与暂停隔离只适用于 Browser。
- API 失联期间只按标签/实例一致性恢复网络附着，不执行生命周期动作；readiness 在 API 不可用或任一状态未知时不报 ready。
- Supervisor 提供经内部认证的 reconcile_all 与 readiness（宿主机经容器内命令调用，无新增发布端口）；契约经 schema 导出与一致性测试锁定。
- 分层观测：运行响应与 SSE 暴露 browser/stream/transport 三层状态、版本与 build 标识、最近附着/注册/错误；仅内存保存，API 重启后为 unknown；按实例围栏呈现，异实例观测为 null。信令首次连接异常关闭在 transport recovering 时呈现恢复中，明确失败或超恢复窗口才失败。

## 存量沙箱恢复与升级自愈（t049）

- Supervisor 重启后的存量沙箱恢复是确定性单向流程：容器 label 与 API instance fence 校验 → policy_ready 宽限 → 从 Stream 容器端口绑定恢复 UDP mux 端口 → 实例化 session → 同一轮扫描立即收敛。恢复不读取 Gateway 业务可见性（visibility/注册状态），不因 Gateway 重建后返回 503 而中断。
- 媒体网络附着收敛独立于内存 session 与业务可见性：按 label 解析当前 Gateway 容器并附着到 Profile 合规媒体网络的固定端点，由 API 离线恢复路径与稳态收敛共用同一实现；媒体网络缺失或不合规仍走既有 Stream-only 替换预算，不对不合规网络执行挂载。
- Gateway 容器缺失或控制接口不可达时，存量 session 仍建立，transport 呈现 gateway_missing / gateway_unreachable，不拆除容器；无论经由 Supervisor 重启恢复（`recovery_armed=True`）还是运行期已确认注册的活跃会话（`known=True`），在 Gateway 瞬断或重建恢复后首个未注册读数均保留并进入 90 秒恢复宽限，避免在 StreamAgent 退避重连窗口立即替换健康 Stream；仅边界前已失活的未恢复陈旧记录在边界清除（t091）。
- 恢复不预置 running（t055）：Agent 健康未知时 session 为 starting，CDP 代理拒绝连接；Agent 健康确认后升级为 running 并上报。注册宽限自恢复时刻起算 90 秒，Gateway 不可见不重置（恢复专属标记，宽限内到达的新注册立即替换）；宽限到期后未注册 Stream 走 Stream-only 替换。
- 观测收口（t055）：Browser 容器查找失败（Docker API 故障）记日志，与“容器不存在”可区分；实例不匹配时观测报告全部异实例 id。媒体附着的 Gateway 解析失败转为 gateway_missing 状态，收敛继续；离线恢复遇非成功状态限频记日志。

## Profile 显示编号与沙箱身份（t050）

- 每个 Profile 有部署内唯一、永不复用的显示编号（0001、0002…），创建时分配；删除不复用、其余不重排。API 的 Profile/内部 runtime 响应暴露 `display_number`，Runtime Coordinator 启动请求携带 `profile_number`。
- 沙箱容器命名为 `<prefix>-<NNNN>-browser|stream`，带 `com.cbrowser.profile-number`；同一 Profile 停止/重启沿用同一编号与名称。容器发现、停止与清理以标签为准，不再依赖 UUID 命名。
- 全部沙箱显式归入聚合 compose 项目 `<prefix>-profiles`（t051 起 service 为 `<NNNN>-browser` / `<NNNN>-stream`，见下），Docker Desktop 单组呈现；部署 prefix 冲突检查以 instance-id 标签为唯一归属依据：派生项目容器只有 instance-id 标签等于本实例 id（或标签缺失且项目为本实例项目时）才识别为本实例自有资源，标签存在且不符时拒绝。

## 部署身份、沙箱归属与媒体网络超时（t051）

- **部署身份标签**：部署时为实例生成确定性 `instance_id`（`sha256("cbrowser-instance-v1\0<prefix>\0<data_root>")[:32]`），写入 release 状态；compose 服务与 Supervisor 创建的全部沙箱、helper、网络都带 `com.cbrowser.instance-id=<instance_id>`（部署身份键）。运行时实例 id 不走标签，写入容器运行时配置（Stream 环境变量 `CBROWSER_RUNTIME_INSTANCE_ID`、gated entrypoint `--instance-id`、Browser 命令 `--runtime-instance-id`），扫描/查找/回收经 `container_runtime_instance_id` 从配置读取。
- **归属唯一依据**：deploy.sh 的冲突判定与 Supervisor 的扫描都以「instance-id 标签值 == 本实例 instance_id」作为唯一归属依据，删除基于 project 名的豁免。伪造 project 标签但 instance-id 不符时拒绝；本实例沙箱缺少 instance-id 标签时不被认领（不采用、不删除）。
- **沙箱 service 编号**：两个不同编号的 Profile 同时运行时，各自 Browser / Stream 容器的 `com.docker.compose.service` 分别为 `<NNNN>-browser` / `<NNNN>-stream` 且互不相同，`com.docker.compose.project` 仍为 `<prefix>-profiles`。
- **前缀规则**：资源 prefix 须匹配 `^[a-z0-9][a-z0-9_]*$`（小写、数字、下划线，不含连字符），默认 `cbrowser`（deploy.sh 与 compose 的默认值；Supervisor/runner/docker_adapter 的默认前缀为 `cbrowser-t005`）；deploy.sh 与 Supervisor 启动都在执行任何 Docker 操作前校验，含大写、空格、斜杠或连字符时失败并提示。
- **媒体网络超时**：Docker 网络调用以超时为限（默认 30 秒，`CBROWSER_DOCKER_NETWORK_TIMEOUT` 可配）；挂起的调用使该次启动以明确错误失败，不阻塞其它 Profile 的网络创建。分配锁只覆盖 get+分配+预留阶段，不跨 Docker 创建持有；并发分配经预留子网集保证不同子网。创建冲突为错误，不重试。
- **启动独占锁内回收**：回收严格匹配 prefix、managed-by、角色、随机名称与 instance-id 的遗留 cache-init/network-policy helper；异部署或无 instance-id 标签的 helper 不回收。

## 运行错误收敛与控制发布（t056）

- **错误绑定意图代际（t115，取代 A26 的粘性内存语义）**：用户可见错误是 runtime 行上的领域事实，连同 `intent_generation` 与目标 `config_version` 持久化。读取（`get_last_error` / runtime 响应 / SSE 的 `last_coordinator_error`）是纯判定：新意图写入即使错误不可见，没有写路径清除；同一意图内仅目标版本（或更新）实例 running 才消除，旧版本 running 不结算新版本错误；无目标版本的错误在 running 到达时消除。没有独立错误存储，也没有清除路径。
- **重试预算不是错误（t115）**：`failure_count` / `restart_blocked` 只服务自动重试退避，不产生用户可见错误；仅预算耗尽时在权威失败文案上追加 `retry required`。
- **控制续期先提交后发布（A2）**：控制租约续期升级（renew-upgrade）在事务提交成功后才发布控制变更事件；提交失败时不发布、不持久化升级。
- **observed-state 上报单次定论**：422 不再触发去字段降级重发，失败不伪报收敛。

## 资源策略

Supervisor 聚合实际主机与容器 CPU 窗口，按最紧 cgroup/cpuset 预算计算压力，结合真实前台可见性下发 Profile 级 FPS cap。缺失或失败样本不能当低负载，单个 Profile 采样或 RPC 失败不阻断其他 Profile；解除限制后由 Stream 活动策略决定恢复 8/30 FPS。全后台不误触发前台 cap，Viewer 心跳不建立控制租约。

## 跨服务中立模块与镜像边界（t062）

Gateway 与 Supervisor 的双向依赖已删除：端点/Origin、Agent 凭证、原子写、per-profile 锁、投递分类与实例 fence 收敛到中立包 `cbrowser/shared/` 各一份实现，全部消费方（含 REST 视图与协调器的 fence、两个投递转发器、三个锁持有方）改走同一实现；Supervisor 控制端口以 `DEFAULT_SUPERVISOR_PORT` 为唯一权威（8091 分裂消除）。认证返回领域会话对象、egress 探针 I/O 移出 domain。运行镜像按包粒度打包，闭包以 Dockerfile 组装文件树实际导入验证（单元层）；真实镜像构建与 readiness 属部署验证，顺延本地执行（见 task t062 的 AC-005 登记）。

## 控制面严格契约（t069）

- 错误响应只有 `ErrorResponse` 一种合法形状，解析唯一落点 `cbrowser/shared/error_response.py`：Supervisor 的 Gateway 可见性判定与 agent_executor 控制调用经它；旧 `detail` 形状、裸文本与缺字段响应是协议错误，不作业务结果（可见性判未知、控制调用抛 `control_protocol_error`）。t112 删除命令式生命周期 RPC 后，Coordinator 不再有下游错误透传路径。
- observed-state 上报单次定论：422 不再触发去掉 `browser_product`/`browser_user_agent` 的降级重发，失败不伪报收敛。
- 资源归属只认 `com.cbrowser.instance-id` 标签与配置的部署实例 ID 相等；未配置部署身份时不认领任何容器/网络，名称与前缀不再参与归属判定。

## 验证边界

验证分为单元/真实 HTTP、独立 Supervisor 与 API 进程、完整 Docker 容器图、网络内核正负对照、CPU 采样和官方 Chrome 实际帧数。各层证据不互相替代。完整部署和容量/P95/8小时/1000次输入验收仍按架构计划后续阶段执行；公网与原生 Linux x86_64 仅两项记为 USER_WAIVED。

## 代理凭据与直连启动（ADR 037 / ADR 038）

- 有代理的 Profile 启动时，Supervisor 把 `proxy_credentials.json`（0600，secret 目录）以只读挂载进 Browser；Runner 校验绑定快照的 `credential_revision`，不符即失败封闭、Browser 不启动。凭据文件缺失、字段非法或修订漂移都不猜默认值。
- Browser 与 Supervisor 共享同一出站规划 `cbrowser/shared/egress_plan.py`：Browser 将规范化代理 URL 传入 CloakBrowser SDK `proxy=`（支持 `http`/`https`/`socks5` 认证与 `geoip=True` 同路路由，ADR 038 替代 ADR 037 手写 `--proxy-server`）并启用 QUIC/WebRTC 加固参数；Supervisor 对有代理 Browser 强制施加双栈 `OUTPUT -j DROP`（`proxy_enforced=True`），启动顺序为网络 → Browser → Stream，巡检发现策略退化即 `fail_close_container`。无独立凭据容器，停止与 teardown 只清理 Browser/Stream 两个沙箱容器。

## 消费者感知资源生命周期与按需收敛（t113）

- **统一消费者感知模型**：以合法 Viewer 请求/在途握手、活跃 WebRTC consumer、自动化会话（含 UDS 代理与接续中租约）与按 Profile 预览观察者作为唯一消费者信号源，驱动探针、按需媒体、预览抓拍、后台渲染节流与空闲休眠；消费者状态未知时保护性阻止误休眠。
- **休眠与唤醒边界**：空闲自动休眠改由控制面系统设置持久化权威驱动（默认 `idle_sleep_enabled=true`、`idle_sleep_minutes=15`，整数范围 `1..1440` 分钟），连同 `idle_sleep` 策略修订号及单环境「不要自动休眠」开关（`disable_idle_sleep`，默认 `false`）经 `StateSnapshot` / `StateChangeNotice` 实时下发至 Supervisor；原部署环境变量 `CBROWSER_IDLE_SLEEP` 与 `CBROWSER_IDLE_SLEEP_THRESHOLD` 已于 t119 退役删除。全局禁用或单环境豁免仅跳过容器自动停机（并在期间重置 `_idle_since` 空闲计时，恢复受管后从零重新计时），不影响按需推流空闲回收与后台降频。超时无任何消费者时写入 `desired_state="stopped"` 与 `desired_state_source="idle_sleep"`；合法 Viewer 媒体需求（`request_viewer_media`）或自动化连接请求按新代次写入 `desired_state="running"` 与 `desired_state_source="wake"`；用户手动启停置 `desired_state_source="manual"` 且优先于自动休眠，宽限期新需求到达即重置计时。
- **按需媒体与「纯浏览器就绪」**：默认启用按需媒体（`CBROWSER_STREAM_ON_DEMAND=1`、`CBROWSER_STREAM_IDLE_GRACE_SEC=30`）。Browser + Policy Agent 就绪即构成 `observed_state="running"`，零 Viewer 时不常驻 Stream 容器；首个合法请求在 `_stream_lock` 下按实例 singleflight 触发 `_replace_stream_only` 拉起 Stream，空闲断开超宽限期后拆除 Stream 并回收 UDP mux 端口；空闲销毁不触发稳态自愈拉起，Monitor 重启保持无需求态。
- **单进程运行时、极简策略镜像与容器硬限**：Browser 容器移除 Node Playwright 驱动，运行器与 UDS Agent 合并为 `cbrowser.runtime_agent.merged_runtime`，探针存活检查零 fork、深度自检 60s 低频后台化；Policy Agent 改用精简 `network_policy` 镜像并按 browser / stream / policy-agent 三角色施加可配置的 `mem_limit`、`memswap_limit`、`pids_limit` 硬限与控制面/运行面 `MALLOC_ARENA_MAX=2`。

## 消费者感知与按需媒体收敛（t117）

- Gateway 是 Viewer/握手存在性的权威来源：Supervisor 通过认证控制面读取 `active_viewer_sockets`、`handshaking_count`、`has_foreground_viewers` 与 `agent_present`；纯浏览器无 Agent/Stream 时也返回零证明。释放/迟到轮询必须以实例与事件快照为准，503/timeout/投递失败不当作零 Viewer，未知始终 fail-safe 保留消费者。
- 按需 Stream 的全部启动、重建、拓扑修复与空闲回收共享同一 singleflight、替换预算和退避；替换既有 Stream 的每次启动尝试扣预算，fresh 按需仅失败时扣预算；媒体拓扑修复与空闲回收不单独扣。无 Viewer 时也必须在扫描周期内检测并修复媒体网/Gateway 固定端点，不拉起 Stream、不重启 Browser；预算耗尽时保留拓扑修复机会，等待窗口到期后无需重启继续。
- 预览策略与预览订阅分离：DB `capture_preview`/epoch 与实例绑定 policy 文件是持久策略权威，API 重启/投递过期从权威状态重建；订阅兴趣是有限期租约，API 重启不假定未过期兴趣仍有效，Supervisor 自己按租约到期清除，合法新请求重新建立；兴趣按观察者（用户会话）独立持有有限期租约；单个观察者释放/过期不取消其他观察者，最后一个归零才释放 Profile 级兴趣。
- idle_sleep 写入必须携带当前 `intent_generation`；状态缓存不权威、代次缺失/陈旧时不写意图。同一权威代次、无消费者且满足阈值的 Profile（包括手动启动）仍可正常休眠；新 manual start/stop 代次优先，旧 wake/休眠决策不得覆盖新实例。

## 操作日志保留（t118）

- 内部 idle_sleep/reconcile stop 与用户可重放操作分属不同保留规则；内部 stop 按 `CBROWSER_STOP_JOURNAL_PER_PROFILE`（默认 4）与 `CBROWSER_STOP_JOURNAL_GLOBAL`（默认 256）回收，文件数量不随实例代次无界增长。
- 保留期内同 operation ID+请求返回同一结果；保留期外旧请求不得触碰新实例，只返回与权威观测一致的 `already_absent`/`superseded_noop` 或明确过期结果。
