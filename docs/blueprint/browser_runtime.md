> 与代码冲突时以代码与生效 spec 为准，并须同步修正本文。

# 浏览器沙箱运行时（`cbrowser-zygote`）

本文定义单核架构下隔离浏览器沙箱容器（`config/docker/single_core/Dockerfile.zygote`）、宿主机侧协调器（`ZygoteSandboxCoordinator` + `DockerSandboxBackend`）与容器内守护进程（`guest_daemon.py` + `linux_sandbox_driver.py`）的运行边界与生命周期契约。

## 1. 容器安全基线与挂载边界

每个运行态 Profile 由 `cbrowser-core` 创建独立沙箱容器，接入受管桥接网络 `cbrowser-core-net`，严格执行最小权限隔离：

- **进程与权限**：容器内以非 root 账号 `cbrowser`（`UID/GID 1000`）运行，PID 1 为 `/usr/bin/tini`，根文件系统只读（`--read-only`），剥离全部默认 Linux capabilities（仅在加载自有命名空间防火墙阶段受控执行网络规则初始化），严禁挂载 `/var/run/docker.sock`、宿主机 X11 或其他 Profile 目录。
- **卷与子路径隔离**：

|挂载目标（容器内）|来源卷 / 子路径|权限|用途说明|
|---|---|---|---|
|`/data/engine-cache`|`cbrowser-data` 卷 `engine-cache`|只读 `:ro`|已校验的 CloakBrowser Linux 二进制与 GeoIP 数据库|
|`/data/profile`|`<prefix>-storage` 卷该环境专属子目录|读写 `:rw`|该环境独占的 Chromium `user_data_dir`（Cookie、IndexedDB、扩展本地存储）|
|`/mnt/fonts`|`<prefix>-vault` 卷绑定字体集子目录|只读 `:ro`|该环境绑定的 Windows 或 macOS 不可变平台字体集|
|`/data/vault/extensions/<id>`|`<prefix>-vault` 卷受管扩展子目录|只读 `:ro`|仅当 `allow_extensions=True` 且绑定非空 `extension_ids` 时按资产精确挂载|
|`/exchange/uploads` & `/exchange/downloads`|`<prefix>-artifacts` 卷该环境专属子目录|读写 `:rw`|文件上传书签源目录与浏览器默认下载落盘目录|
|`/run/cbrowser`|`<prefix>-runtime` 卷该环境专属槽位|读写 `:rw`|`cbrowser-core` 与容器内 `guest_daemon` 通信的 `guest.sock` 控制套接字|

- **GTK3 上传书签与输入法防干扰**：镜像内置 `libgtk-3-0` 以支持网页 `<input type="file">` 弹出原生文件选择器，启动时在临时配置目录 `$XDG_CONFIG_HOME/gtk-3.0/bookmarks` 写入 `file:///exchange/uploads Uploads` 快捷书签，并固定禁用容器内 GTK IME 重映射，由外部客户端完成输入法组合后直接经 `TEXT_COMMIT` 提交 Unicode 文本。

## 2. 容器内守护（`guest_daemon.py`）与表面流采集

1. **子系统编排**：`guest_daemon` 在独立显示 `:99` 启动对应环境 `screen_width × screen_height`（24 位色深）的 `Xvfb`、`Openbox` 窗口管理器、`PulseAudio`（`cbrowser_sink.monitor` 音频监视源）与 CloakBrowser 进程。
2. **脏矩形画面与 PCM 音频采集**：
    - 通过 `libX11` 采集虚拟屏幕像素并计算块级脏区差量：无画面变化时零帧传输（`STATIC_ZERO_FRAME`），局部文本/UI 更新发送 zlib 压缩脏块（`LOSSLESS_DIRTY_TILES`），大面积连续变化切换区域运动模式（`REGIONAL_MOTION`）；新查看器接入时支持按需请求完整关键帧（`request_keyframe`）。
    - 音频流从 PulseAudio 监视源读取 16-bit PCM 切片并上报可听峰值标记，供单核枢纽封装为二进制 `CBAU` 帧及判断音频活跃度（`mute_audio=True` 时注入 `--mute-audio` 并抑制下发）。
3. **实时缩略图抓取**：当环境开启 `capture_preview=True` 时，协调器经 `guest_daemon` 按需采集当前虚拟屏幕并编码为 PNG 图像字节（纯进程内生成与校验，不依赖外部截图命令或 `jpeginfo` 二进制），由 `GET /api/v1/profiles/{id}/preview` 以 `Cache-Control: no-store` 返回。

## 3. 指纹平台、字体白名单、时区与扩展启动契约

1. **平台与字体白名单隔离**：
    - 按环境 `fingerprint_platform`（`windows` / `macos`）与 `fingerprint_seed` 启动 CloakBrowser，关闭 Canvas / WebGL / Audio 额外随机噪声以保持同种子确定性信号。
    - 为每个沙箱独立生成 `FONTCONFIG_FILE`：仅以 `<dir>` 白名单声明该环境挂载的平台字体目录，不引用 `/etc/fonts/fonts.conf` 系统配置，使 Linux 特征字体零暴露；当 `include_cjk_fonts=False` 时追加中文 `lang` 覆盖裁剪规则（`zh` / `zh-cn` / `zh-tw` / `zh-hk` / `zh-mo` / `zh-sg`）。
2. **生效时区双通道注入与配色同步**：
    - 沙箱启动前使用 `resolve_effective_timezone` 解析出的非空 IANA 时区，同时传入浏览器启动参数 `--timezone=<effective_timezone>` 与子进程环境变量 `TZ=<effective_timezone>`。
    - 将环境 `color_scheme`（`light` / `dark`）同步写入 Chromium `Preferences`（`browser.theme.color_scheme2` 与 `extensions.theme.system_theme=0`），保持浏览器原生外壳与网页 `prefers-color-scheme` 一致。
3. **受管扩展四态启动**：
    - `allow_extensions=False`（默认）：注入 `--disable-extensions`，不挂载任何扩展目录。
    - `allow_extensions=True` 且 `extension_ids=[]`（自由模式）：移除 `--disable-extensions`，支持在开发者模式下从持久交换目录加载已解压扩展。
    - `allow_extensions=True` 且非空有序 `extension_ids`（受管模式）：只读挂载选定封存扩展目录，并注入 `--load-extension=<ordered>` 与 `--disable-extensions-except=<ordered>`。

## 4. 表级 `nftables` 出站防火墙与回环代理支持

`linux_sandbox_driver.py:render_nftables_atomic_ruleset` 为沙箱网络命名空间生成原子加载的 `nft -f` 规则集：

- **禁止全局 `flush ruleset`**：规则集固定使用 `table inet cbrowser_egress` + `delete table inet cbrowser_egress` + 重建 `table inet cbrowser_egress` 的表级幂等替换方式，完整保留容器网络命名空间内 Docker 原生 `table ip nat`（`127.0.0.11:53` `DOCKER_OUTPUT` / `DOCKER_POSTROUTING` 嵌入式 DNS DNAT/SNAT 规则）。
- **直连模式（`proxy_enforced=False`）**：显式放行回环 `127.0.0.11` UDP/TCP 53 端口转发与公网出站，默认阻断未授权的私网横向探测。
- **强制代理模式（`proxy_enforced=True`）**：输出链默认 `policy drop`（IPv4/IPv6 双栈封闭），仅精确放行目标代理端点（宿主回环代理自动经 `extra_hosts` `host.docker.internal:host-gateway` 映射放行）并启用 `--disable-quic` 与 `--force-webrtc-ip-handling-policy=disable_non_proxied_udp`，杜绝直连公网、WebRTC UDP 或外部明文 DNS 旁路泄露。

详细隔离验收标准见 [浏览器沙箱与数据隔离规约](../specs/browser_isolation.md)。
