---
slug: browser_isolation
status: active
tasks: [t129, baseline, t003, t041, t051, t075, t080, t097, t102, t104, t113]
---
# 需求规范：浏览器沙箱与数据隔离 (browser_isolation)

## 1. 业务目标与适用范围

本文档规定 cbrowser Profile 容器化沙箱隔离与数据隔离契约。t003 实现 Browser Runtime；Stream、Supervisor 编排及正式部署由后续 task 集成，以下完整双容器拓扑是目标契约。
系统为每个浏览器 Profile 分配独立的沙箱环境（同 Profile 双容器：Browser Runtime 与 Stream Runtime），杜绝不同身份之间的进程、内存、网络、调试端口与存储冲突。

## 2. 行为契约

### 2.1 容器生命周期与双容器拓扑

- 每个 Profile 启动时由 Supervisor 按统一消费者感知模型（t113）编排隔离沙箱：
    - `{prefix}-browser-{profile_id}`（运行期命名 `{prefix}-{NNNN}-browser`）：核心运行沙箱，以 `HostConfig.IpcMode=shareable` 与可配置 `/dev/shm` 配额（不启用 `--disable-dev-shm-usage`）在单进程 `cbrowser.runtime_agent.merged_runtime` 内托管真实 CloakBrowser（原生 Python CDP 启动，无常驻 Playwright Node 驱动）、独立进程组 `Xvfb` / `Openbox`、`PulseAudio`（48000Hz）与受控 UDS Agent。
    - `{prefix}-stream-{profile_id}`（运行期命名 `{prefix}-{NNNN}-stream`）：按需远程显示沙箱（默认仅在存在活跃或待接入 Viewer 时创建，空闲超时销毁后 Browser 保持「纯浏览器就绪」态），以 `IpcMode=container:{browser_container_id}` 加入同 Profile Browser IPC 命名空间并共享其 `/dev/shm` 配额，不宣称独立小配额，通过 MIT-SHM 共享内存捕获画面并进行 WebRTC 编码。
    - `{prefix}-{NNNN}-policy-agent`：Browser 专属极简网络策略容器（t113 起使用精简 `network_policy` 镜像，剥离 FastAPI/Docker/SQLite），三角色容器均由 Supervisor 施加可配置的 `mem_limit`、`memswap_limit`、`pids_limit` 资源硬限。
- `{prefix}` 由 Supervisor 的 `--prefix` / `CBROWSER_PREFIX` 配置提供（默认部署前缀 `cbrowser-t005`；t051 起部署输入的前缀须匹配 `^[a-z0-9][a-z0-9_]*$`，不含连字符），用于隔离不同部署或测试栈的容器、网络与端口所有权。
- 容器标签必须包含：
    - `com.cbrowser.managed-by=supervisor`
    - `com.cbrowser.profile-id={profile_id}`
    - `com.cbrowser.instance-id={instance_id}`（t051：部署身份，归属判定的唯一依据；运行时实例 id 不走标签，写入容器运行时配置——Stream 环境变量、gated entrypoint 与 Browser 命令参数）
    - `com.cbrowser.role=browser` 或 `stream`（Supervisor 的 cache-init / network-policy 辅助容器使用各自角色值）
    - `com.cbrowser.network-policy={policy_version}`（当前 `v1`）
    - `com.cbrowser.config-version={version}`
    - `com.cbrowser.prefix={prefix}`
- Stream Runtime 的 UDP mux 端口当前仅发布到宿主回环 `127.0.0.1`；本机 Chrome 可直连，跨机或公网直连需在部署阶段调整绑定与网络策略。
- 策略执行边界（t097）：常驻 Policy Agent 只服务 Browser（容器名 `{prefix}-{NNNN}-policy-agent`，与沙箱同属 `{prefix}-profiles` 分组、service `{NNNN}-policy-agent`，标签含展示编号）；Stream 不设 Policy Agent，由每 Profile 的可路由媒体网桥和桥级出口 ACL 隔离（见 webrtc_remote_display 的媒体网络条目）。新版本收敛时存量 Stream Agent 一律删除、旧形状 Browser Agent 一次性替换为现行形状，身份仍以 deployment/profile/instance/config version/目标容器标签全等校验，不按名称或分组清理其它对象。
- 容器只能由特权受限的 `cbrowser-supervisor` 创建与管理，外部客户端无法传入自定义镜像、宿主机挂载或容器命令。

### 2.2 宿主机数据目录隔离

宿主机统一数据存储布局为：

```text
/data/
├── cbrowser.db
├── settings/
├── engine-cache/                     # 只读挂载：统一引擎二进制缓存（/data/engine-cache:ro）
├── extensions/                       # 只读按资产精确挂载：受管扩展资产（/run/cbrowser/extensions/{asset_id}:ro）
├── profiles/
│   └── {profile_id}/
│       └── profile/                 # 读写挂载：浏览器真实用户数据（/data/profiles/{id}/profile）
├── runtime-events/
│   └── {profile_id}/                # 读写持久：退出与终态事件（/data/runtime-events/{id}）
├── runtime/
│   └── {profile_id}/                # 瞬态卷：UDS 套接字、Xauthority 与 PulseAudio
├── artifacts/{profile_id}/downloads/ # 读写挂载：下载交换区（/exchange/downloads）
└── backups/
```

- 每个 Browser Runtime 仅挂载自身专属的 `profiles/{profile_id}/profile`、`artifacts/{profile_id}/downloads` 及只读 `engine-cache`。
- Stream Runtime 严格禁止挂载浏览器用户数据目录。
- 严禁任何容器跨 Profile 访问其他 Profile 的数据目录或上级 `/data` 目录。
- 浏览器容器关闭或销毁时，宿主机用户数据必须完整保留。

### 2.3 权限与安全限制

- 容器内运行用户必须为非 root 用户（UID 1000 / GID 1000）。
- 开启 `no-new-privileges`，删除所有 Linux capabilities（`--cap-drop ALL`）。
- 容器根文件系统配置为只读（Read-Only Rootfs），仅对 `/tmp`、`/dev/shm` 以及 Profile 专属数据目录进行写入。
- 严禁挂载 `/var/run/docker.sock`。
- Chromium CDP 调试端口仅监听容器内回环（`127.0.0.1`），不得对公网或容器网络直接暴露。
- 外部自动化必须经由受控 UDS（运行根 `/run/cb/socks`，由 `CBROWSER_SOCKET_ROOT` 配置、`container_agent_socket_path()` 按 Profile/实例派生 `<slot>/agent.sock`）以标准 HTTP/WebSocket 协议受权访问。

### 2.4 指纹平台与平台字体集隔离（t041）

- 每个 Profile 绑定一个指纹平台（`windows` 默认 / `macos`）与同平台不可变字体集（`font_set_id`，t075 起后端托管、恒有绑定）；两者属运行配置，修改任一生成新 `ProfileConfigVersion`。
- 字体可见集合按 Profile 严格隔离：`FONTCONFIG_FILE` 只以 `<dir>` 白名单声明绑定集目录（Supervisor 只读挂到 `/run/cbrowser/fonts/{platform}/{set_id}`，不挂整个字体根目录、不挂给 Stream），不 include `/etc/fonts/fonts.conf`；Liberation / Nimbus / 文泉驿等 Linux 专属字体对两平台都不可见，windows 与 macos 的专有字体互不串扰。t075 起无基础字体回退：未绑定时白名单为空且启动失败封闭，镜像内基础字体目录 `/opt/cbrowser-base-fonts` 永不进入 Profile 可见集合。
- 平台一致性：`navigator.platform`、UA 与 UA-CH `platform` / `platformVersion` 与所选平台一致；CH `architecture=arm` 与 windows UA `x64` 的差异按用户裁决不做半套覆盖（`d032` + `p045`）。
- 失败封闭：绑定字体集缺失或 manifest / 文件不一致时启动失败并报告 `font_set_unavailable`；字体源目录在宿主不存在时 Supervisor 挂载构造即失败，绝不由 daemon 建空目录后零字体启动（t075）。Runner 启动前以真实 `fc-list` 枚举验证有效字体集合，结论不合格不启动。
- 平台字体不进入任何镜像层与 git 仓库；`font_bundle` 已删除（AC-009）。

### 2.5 受管扩展沙箱隔离与 Proxy Passkey 边界（t104）

- **按绑定精确只读挂载**：Supervisor 仅在 Profile 运行快照同时满足 `allow_extensions=True` 与非空 `extension_ids` 时，经 `extension_mount` 把受绑定资产目录只读挂载到 Browser 容器 `/run/cbrowser/extensions/{asset_id}`（逐资产子路径 `:ro`）；`allow_extensions=False` 或自由模式空列表不挂载任何扩展目录，不挂载整个 `/data/extensions` 根目录，**Stream 容器严禁接收任何扩展挂载**。
- **跨 Profile 存储与状态隔离**：每个 Profile 的扩展本地存储（`chrome.storage.local`、Service Worker 状态与 Vault 缓存）落在该 Profile 自有的 `/data/profiles/{id}/profile/Default/Local Extension Settings` 等隔离 `user_data_dir` 内；两 Profile 之间扩展加载状态与存储严格隔离。容器停机前对运行中 Browser 执行优雅停机（`stop(timeout=8)`）再移除容器，确保 `Preferences` 与自由模式加载路径跨重启可靠落盘。
- **受限出站扩展同步**：扩展（含官方 Bitwarden MV3 扩展）运行在所属 Profile 同一套 CloakBrowser 代理 + Policy Agent 双栈 `OUTPUT -j DROP` 防泄露策略内，所有扩展/Vault/WebAuthn RP 网络通信严格经由配置的 Profile 代理转发，禁止直连旁路；开启扩展或导入敏感凭据扩展时的指纹面与本地凭据/Vault 缓存隔离由界面与文档显式警示。

### 2.6 单核沙箱表级 `nftables` 隔离与生效时区注入（t129）

- **仅管理自有 `inet cbrowser_egress` 表、保留 Docker 嵌入式 DNS NAT**：`render_nftables_atomic_ruleset` 严禁执行全局 `flush ruleset`，必须采用 `table inet cbrowser_egress` + `delete table inet cbrowser_egress` + `table inet cbrowser_egress { ... }` 原子幂等替换自有出站表，完整保留容器网络命名空间内 Docker 原生 `table ip nat`（`127.0.0.11:53` `DOCKER_OUTPUT` / `DOCKER_POSTROUTING` DNAT/SNAT 规则）。直连模式显式放行 `oifname "lo" ip daddr 127.0.0.11 meta l4proto { udp, tcp } accept` 与公网出站；代理模式维持 `policy drop` 仅放行受管代理端点并阻断一切本地/外部明文 DNS 旁路。
- **确定性生效时区解析与双通道注入**：当 `timezone` 为 `null`（自动模式）时，控制面与沙箱启动器统一按「显式手动值 (`manual`) -> 代理国家/地区映射 (`proxy`) -> 宿主机系统 IANA 时区 (`host`)」解析出非空 `effective_timezone` 与 `timezone_source`，并在启动沙箱浏览器时强制同时注入 `--timezone=<effective_timezone>` 与子进程环境变量 `TZ=<effective_timezone>`，消除自动模式下裸落容器 `Etc/UTC` 导致的时区指纹失真。

## 3. 验收标准

- [x] AC-001：同时运行 Profile A 与 Profile B 时，Docker 存在两个独立的容器沙箱，Cookie 与存储互不污染。
- [x] AC-002：Profile A 容器内无法通过文件系统访问 Profile B 的数据目录或宿主 `/data/cbrowser.db`。
- [x] AC-003：浏览器运行容器中执行 `docker ps` 或探测 Docker Socket 均失败。
- [x] AC-004：外部网络及宿主网络无法直接连接容器内的 CDP 调试端口。
- [x] AC-005：获授权的同 Profile Stream 客户端才能接入 X11 与音频，未授权连接被严格拒绝。
- [x] AC-006（t041）：windows Profile 检出 Windows 检测字体而检不出 Mac 专有字体，macos 反之；两平台都检不出 Liberation 等 Linux 专属字体，可见字体只来自绑定集（t075 起不再含基础字体）。
- [x] AC-007（t041）：绑定字体集缺失或 manifest / 文件不一致时启动失败封闭 `font_set_unavailable`；`font_set_id` 为 null 正常启动为旧语义，t075 起未绑定同样失败封闭。
- [x] AC-008（t041）：任一镜像层与 git 仓库不含平台字体文件，字体只在运行时只读挂载。
