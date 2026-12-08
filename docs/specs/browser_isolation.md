---
slug: browser_isolation
status: active
tasks: [t0131, t0129, baseline, t0003, t0041, t0051, t0075, t0080, t0097, t0102, t0104, t0113]
---
# 需求规范：浏览器沙箱与数据隔离 (browser_isolation)

## 1. 业务目标与适用范围

本规约定义现行单核架构下每个浏览器环境（Profile）的独立 Docker 容器沙箱（`cbrowser-zygote`）、命名卷子路径挂载、平台字体与受管扩展隔离、表级 `nftables` 出站防火墙及确定性生效时区注入契约，杜绝跨身份的存储、网络、字体与调试端口串扰。运行时架构细节见 [浏览器沙箱运行时](../blueprint/browser_runtime.md)。

## 2. 行为契约

### 2.1 容器安全边界与进程隔离

- 每个运行态环境由 `cbrowser-core`（系统中唯一挂载 `/var/run/docker.sock` 的服务）通过 `DockerSandboxBackend` 创建独立沙箱容器（镜像默认 `cbrowser-zygote:2.0.0`），接入受管网桥 `cbrowser-core-net`。
- 沙箱容器强制以非 root 用户 `cbrowser`（`UID/GID 1000`）、只读根文件系统（`--read-only`）与最小权限（`--cap-drop=ALL`）运行，仅对 `/tmp`、本环境专属用户目录与文件交换目录开放写权限。
- 严禁向任何沙箱容器挂载 `/var/run/docker.sock`、宿主机 X11 套接字、控制面状态目录（`/data/state`、`/data/auth`）或其他环境的数据目录；外部客户端无法通过 API 注入自定义镜像、宿主机挂载路径或任意容器命令。
- 沙箱内 Chromium CDP 端口仅监听容器回环地址，不发布宿主机端口，外部自动化必须经控制面受控入口（`WS /api/v1/automation/profiles/{profileId}/cdp`）鉴权接入。

### 2.2 存储卷与资产只读挂载隔离

- **用户数据独占**：每个沙箱仅将 `<prefix>-storage` 命名卷下本环境专属目录挂载至容器 `/data/profile`；沙箱停止或销毁时用户数据完整保留，跨环境文件系统不可互访。
- **交换文件隔离**：每个沙箱仅将 `<prefix>-artifacts` 下本环境的 `uploads/` 与 `downloads/` 子目录挂载至 `/exchange/uploads` 与 `/exchange/downloads`。
- **封存字体白名单隔离**：每个环境绑定 `windows`（默认）或 `macos` 指纹平台及 `SealedAssetVault` 中同平台的只读字体集，挂载至 `/mnt/fonts:ro`。沙箱生成的专属 `FONTCONFIG_FILE` 仅声明该白名单目录，不加载 `/etc/fonts/fonts.conf` 系统配置，确保 Linux 特征字体零暴露且 Windows 与 macOS 专有字体互不串扰；当 `locale != "zh-CN"` 时通过 `<rejectfont>` 排除中文覆盖字体。绑定字体集缺失或校验异常时启动失败封闭。
- **受管扩展精确挂载**：`allow_extensions=False`（默认）或自由模式（`extension_ids=[]`）下不挂载任何扩展资产目录；仅当 `allow_extensions=True` 且绑定非空有序 `extension_ids` 时，按资产精确只读挂载对应封存扩展子目录，各环境的扩展本地存储（`Local Extension Settings`、Vault 缓存）严格限制在各自 `/data/profile` 内。

### 2.3 表级 `nftables` 出站防火墙与嵌入式 DNS 保护

- **仅管理自有 `inet cbrowser_egress` 表**：`linux_sandbox_driver.py:render_nftables_atomic_ruleset` 严禁执行全局 `flush ruleset`，固定采用 `table inet cbrowser_egress` + `delete table inet cbrowser_egress` + 重建 `table inet cbrowser_egress { ... }` 原子幂等替换自有出站表，完整保留容器网络命名空间内 Docker 原生 `table ip nat`（`127.0.0.11:53` `DOCKER_OUTPUT` / `DOCKER_POSTROUTING` 嵌入式 DNS DNAT/SNAT 规则）。
- **直连模式（`proxy_enforced=False`）**：显式放行 `oifname "lo" ip daddr 127.0.0.11 meta l4proto { udp, tcp } accept` DNS 转发与公网出站，阻断未授权私有网段横向连接。
- **强制代理模式（`proxy_enforced=True`）**：输出链执行 IPv4/IPv6 双栈 `policy drop`，仅精确放行目标代理端点（容器模式下回环代理自动经 `host.docker.internal:host-gateway` 映射放行）并注入 `--disable-quic` 与 `--force-webrtc-ip-handling-policy=disable_non_proxied_udp`，阻断一切直连公网、WebRTC UDP 及本地/公网明文 DNS 旁路（含已加载受管扩展的全部出站流量）。

### 2.4 确定性生效时区双通道注入

- 当环境 `timezone` 设为 `null`（自动模式）时，控制面与沙箱启动器统一按「显式手动值（`manual`）-> 代理国家/地区映射（`proxy`）-> 宿主机系统 IANA 时区（`host`）」解析出非空 `effective_timezone` 与 `timezone_source`。
- 启动沙箱浏览器时同时注入命令行参数 `--timezone=<effective_timezone>` 与子进程环境变量 `TZ=<effective_timezone>`，消除自动模式下回退容器 `Etc/UTC` 造成的时区指纹失真。

## 3. 验收判据摘要

- [x] AC-001：同时运行多个环境时，各自拥有独立沙箱容器与 `/data/profile` 目录，Cookie、本地存储与扩展状态互不污染。
- [x] AC-002：沙箱容器内无法访问其他环境目录、控制面状态目录或 `/var/run/docker.sock`，宿主机无裸露浏览器 CDP 端口。
- [x] AC-003：`windows` 与 `macos` 环境仅暴露绑定平台字体集，Linux 特征字体命中为 `0`，`locale != "zh-CN"` 时不暴露中文字体。
- [x] AC-004：沙箱 `nftables` 加载后完整保留 Docker `127.0.0.11` NAT 规则，直连环境正常解析外部域名，代理环境双栈阻断非代理直连与明文 DNS 旁路。
- [x] AC-005：自动与手动时区均解析为确定性非空 IANA 时区并同步注入 `--timezone` 与 `TZ`。
