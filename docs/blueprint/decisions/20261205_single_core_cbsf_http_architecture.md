# ADR 053：净室单核控制枢纽、原生 `CBSF/CBAU` 表面流与默认明文 HTTP 架构（2026-12-05）

> **状态**：`Accepted`（现行架构定案，落地于 `src/backend/cbrowser/next_core/`、`src/frontend/src/next_workbench/` 与 `compose.core.yaml`）
> **日期**：2026-12-05
> **关联任务**：`t120`、`t121`、`t122`、`t123`、`t124`、`t125`、`t126`、`t127`、`t129`、`t130`

## 背景

早期多容器架构采用 4 个常驻守护容器（`cbrowser-caddy`、`cbrowser-api`、`cbrowser-gateway`、`cbrowser-supervisor`）配合每环境 2–3 个沙箱容器（`browser-runtime`、`stream-runtime`、`policy-agent`）、SQLite WAL + SQLAlchemy/Alembic 持久层以及受控补丁构建的 Selkies 2.2.1 WebRTC 媒体栈。在长期运行与本地单机维护中暴露出以下结构性复杂度：

1. **跨进程状态协调开销高**：API、Supervisor、Gateway 与 Policy Agent 之间需维护多套 Bearer/HMAC 密钥、批量状态轮询缓存、边缘 `forward_auth` 子请求与多容器网络附着收敛逻辑。
2. **第三方 WebRTC 媒体栈耦合重**：Selkies 2.2.1 WebRTC 需要维护私有 wheel 构建补丁、UDP mux 端口池（`30000–30991`）、iframe 跨窗口消息桥接及本机自签名 HTTPS 证书（仅用于满足 WebRTC/剪贴板安全上下文，导致首次本地访问触发证书拦截）。
3. **沙箱全局 `flush ruleset` 破坏容器 DNS**：早期沙箱初始化执行全局 `nftables` 清空会连带抹除容器网络命名空间内 Docker 原生 `table ip nat`（`127.0.0.11:53` 嵌入式 DNS DNAT/SNAT），导致直连环境域名解析失效。

## 考虑选项

1. **继续维护六镜像多守护进程 + Selkies WebRTC + SQLite ORM 架构**，仅在局部修补协调与证书问题。
2. **净室重构为「单核控制枢纽（`cbrowser-core`）+ 预热浏览器沙箱母体（`cbrowser-zygote`）」双镜像架构**，以同源二进制 `CBSF/CBAU` WebSocket 表面流与内存权威状态图 + CRC32 追加写日志替代多服务 RPC、Selkies WebRTC 与 SQLite ORM。

## 决策结论

采用选项 2，确立以下现行架构契约：

1. **双镜像容器拓扑（`compose.core.yaml`）**：
    - `cbrowser-core`（单进程 ASGI 3.0 服务，`stop_grace_period: 60s`）：统一承载静态前端托管、`/api/v1/*` 控制接口、`/api/v1/events` SSE 广播、`/stream/{profileId}/surface` 二进制表面流与 `/api/v1/automation/profiles/{profileId}/cdp` 受控自动化围栏，是唯一持有 `/var/run/docker.sock` 的服务。
    - `cbrowser-zygote`（按活跃环境拉起的非 root 只读沙箱）：内置 `guest_daemon`、Xvfb/Openbox、PulseAudio、CloakBrowser 与表级 `nftables`，接入单一受管网桥 `cbrowser-core-net`。
2. **内存权威状态图、独立会话存储与写时复制恢复点**：
    - 业务状态由 `AuthoritativeStateStore`（`state_checkpoint.json` + 逐行 CRC32 `state_wal.jsonl`）持久化，彻底退役 SQLAlchemy ORM 与 Alembic 迁移链；存量 SQLite 数据经 `scripts/cutover_clean_slate.py`（`seal-legacy` -> `migrate-seal`）无损校验迁入。
    - 管理员登录会话由 `AdminSessionStore` 独立原子持久化于 `/data/auth/admin_sessions.json`（`0600`，SHA-256 摘要，默认 30 天 TTL），与业务恢复点（`CowSnapshotStore`）物理正交；平台字体集与受管扩展封存于只读 `SealedAssetVault`（`/data/vault`）。
3. **原生二进制 `CBSF/CBAU` 表面流与零第三方前端画布**：
    - 退役 Selkies 2.2.1 服务端包、Web 客户端静态资源与 UDP mux 端口池；远程画面按脏矩形增量编码为二进制 `CBSF` 帧（静止零帧 / 无损脏块 / 区域运动），音频编码为压缩 PCM `CBAU` 帧，前端由 `NativeSurfaceCanvas` 与 `UnifiedWorkbench`（1–6 窗）直接解码交互，剪贴板通过标准 `onPaste` 按需受控发送。macOS 的 Ctrl+V 不触发原生粘贴事件，仅在可信按键时通过安全上下文读取一次宿主剪贴板，检查焦点、连接与同步模式后发送，拒绝授权时跳过。2026-12-14 补充（t0388）：网页与地址栏共用 X11 选区和 Ctrl+V，避免重复注入。XFixes 监听外部选区所有者变化，忽略自身写入。双向模式下经现有表面连接向聚焦端回传纯文本，不写日志或检查点。
4. **默认明文 HTTP 监听与动态传输安全适配**：
    - `cbrowser-core` 默认在容器 `8080` 端口提供明文 HTTP 服务并映射宿主回环 `56661` 端口（默认允许本机回环双源，亦支持 `--tls-dir` 内置 TLS 或外层反向代理 `X-Forwarded-Proto: https`）；Cookie `Secure` 标记按当前请求真实协议动态设置，前端一键复制按 `window.isSecureContext` 自动开闭。
5. **表级 `nftables` 出站隔离与确定性生效时区**：
    - 沙箱防火墙仅原子替换自有 `table inet cbrowser_egress`，完整保留容器内 Docker `127.0.0.11:53` 嵌入式 DNS NAT；自动时区按「手动 -> 代理地区 -> 宿主机时区」确定性解析并双通道注入 `--timezone` 与 `TZ`。

## 并存形态补充：macOS 独立桌面运行时（2026-12-08，t0349 —— 已于 2026-12-12 经 `t0376` 退役移除）

> **补充节状态**：`Retired`（已由 `t0376` 移除 `src/desktop/`、`HostMacosSandboxBackend`、`desktop_runtime` 与跨栈迁移管线，系统回归纯粹单核双镜像容器架构；下文保留作历史背景）

本 ADR 的双镜像容器拓扑仍为唯一运行形态；曾短暂并存的独立 macOS 桌面应用形态记录如下：

1. **同一控制面、不同宿主**：桌面 `.app` 内置可重定位 Python 运行时、`cbrowser` 包与 `src/frontend/dist`，由 `AppKit+WKWebView` 窗口壳启动 `cbrowser.next_core.cli serve --desktop`；不加载 Docker 模块、不访问 Docker socket，也不需要 `cbrowser-zygote`。
2. **沙箱后端切换**：桌面形态固定使用 `HostMacosSandboxBackend`，直接在宿主机启动受 Chromium 沙箱保护的 `darwin-arm64`/`darwin-x64` CloakBrowser，`runnable_platforms=["macos"]`、`remote_display_supported=false`、`ip_protection_level="browser_args_only"`；容器形态保留 `DockerSandboxBackend` 与 `CBSF/CBAU` 远程表面流。
3. **数据与鉴权隔离**：桌面临界数据位于 `~/Library/Application Support/cbrowser`（目录 `0700`、凭据/会话 `0600`），与 Docker 命名卷互不共享；管理接口只绑定 `127.0.0.1`，默认端口被 Docker 占用时动态回退并同步 `allowed_origins`，鉴权、Origin 与 CSRF 语义不变。
4. **前端同源契约不变**：两种形态共享同一 React 前端、同一 `/api/v1/*` 契约与能力标志；桌面模式按 `GET /api/v1/system/capabilities` 隐藏远程观景入口并切换「打开」为本机窗口前置。

## 替代关系（Supersedes）

本 ADR 正式替代以下面向多容器 RPC、Selkies WebRTC、Caddy 强制 HTTPS 及 SQLite/Alembic 的历史决策（原文件保留历史决策背景与证据）：

- Selkies WebRTC 与流媒体拓扑类：`002`（`20261026_selkies_2_1_0_webrtc_vnc_rfb.md`）、`005`（`20261026_python_api.md`）、`007` 中双容器 WebRTC 部分（`20261027_webrtc.md`）、`012`（`20261102_selkies_seamless.md`）、`013` 中 WebRTC UDP 直连部分（`20261103_entry.md`）、`022`（`20261105_selkies_2_2_1.md`）、`034`（`20261114_selkies_abi.md`）、`041`（`20261121_stream_topology_isolation.md`）。
- SQLite/Alembic、Caddy 与多守护进程协调类：`004`（`20261026_sqlite_wal_alembic.md`）、`009` 中临时 helper 形式（`20261030_runtime.md`）、`017`（`20261104_release.md`）、`028` 中 SQLite named volume 部分（`20261111_db_named_volume.md`）、`031` 中强制 Caddy HTTPS 部分（`20261111_entry.md`）、`039`（`20261118_namespace_policy_agent.md`）、`040` 状态协调协议（`20261118_supervisor_state_reconciliation.md`）。
