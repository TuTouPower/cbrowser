---
slug: "macos_desktop_runtime_and_packaging"
created_at: "2026-12-08T13:57:26+08:00"
status: "completed"
sid: "s0031"
---

# Spike report: macOS 独立桌面应用引擎、代理认证桥、打包软链与操控技能可行性验证

## 问题

1. macOS 原生运行环境（无 Docker / Linux Xvfb）下，`cloakbrowser==0.6.4` 的 `145.0.7632.109.2`（`Chromium.app`）能否在开启 Chromium 沙箱（移除 `--no-sandbox`）且配置 `--fingerprint-platform=macos` 时正常启动并持久化站点数据？
2. `145.0.7632.109.2` 不支持内联 HTTP 代理认证时，本机回环无认证 HTTP/CONNECT 代理桥能否稳定衔接上游带账号密码的 HTTP 代理？
3. 使用 `/usr/bin/swiftc` 编译 `AppKit+WKWebView` `.app` 外壳并经 `/Applications`（或回退目录）符号链接分发、`os.replace` 原子替换目标包后，LaunchServices 路径解析、升级切换与无签名首次启动表现如何？
4. macOS 下前后台窗口置前、原生截图、防休眠与 `KimiCU` OMS GUI 操控及无障碍树是否可用？
5. 本机真实运行的 Docker 单核命名卷（`cbrowser-core-*`）目录布局、硬链/软链现状及向 APFS 流式导出的真实开销是多少？

## 成功判据

- 实测下载验证过 Ed25519 签名的 macOS `145.0.7632.109.2` 包并获取二进制路径、签名与 SHA-256；在不传 `--no-sandbox` 时完成无头/有头启动、Cookie 跨重启持久化及指纹注入验证。
- 复现内联代理认证 `ERR_NO_SUPPORTED_PROXIES` 失败并测通经本机代理桥的 HTTP GET 与 TLS CONNECT 隧道，观测上游代理收到正确的 `Proxy-Authorization: Basic` 请求。
- 编译并经 `open -n -W` 启动通过符号链接指向 `v1`/`v2` 的 Swift `WKWebView` `.app`，验证原子软链升级可立即切换版本且观测 `Bundle.main` 行为。
- 实测 macOS 窗口截图、`caffeinate` 电源断言、Chromium 145 无障碍树及 `KimiCU` `doctor` 状态。
- 只读遍历本机 `cbrowser-core-{state,auth,storage,vault,artifacts}` 命名卷结构并完成一次真实 APFS 流式 `tar` 导出计时。

## 尝试

- [probe_macos_engine.py](docs/spikes/s0031_macos_desktop_runtime_and_packaging/code/probe_macos_engine.py)：拉取 Ed25519 校验后的 `darwin-arm64` `145.0.7632.109.2` 至 `.scratch/s0031/engine-cache`，对比有无 `--no-sandbox`、Cookie 跨进程持久化、内联代理凭据失败与本地 `HTTPConnection` / `socket` 双工代理桥（规避 `NO_PROXY=127.0.0.1` 对 `urllib.request.ProxyHandler` 的绕过）。
- [probe_shell_symlink_and_docker_vault.py](docs/spikes/s0031_macos_desktop_runtime_and_packaging/code/probe_shell_symlink_and_packaging.py)：使用 `/usr/bin/swiftc` 构建 `v1`/`v2` 两个 `AppKit+WKWebView` `.app`（adhoc `codesign`），建立符号链接并通过 `/usr/bin/open -n -W` 启动与原子升级验证；同步验证 TLS `CONNECT` 过认证代理桥、`--fingerprint=42424 --fingerprint-platform=macos --fingerprint-hardware-concurrency=12`、`CGWindowListCopyWindowInfo` + `/usr/sbin/screencapture -x -l` 抓图、`/Applications` 权限及 145 包内关键文件 SHA-256。
- [probe_docker_volume_bench_and_ax.py](docs/spikes/s0031_macos_desktop_runtime_and_packaging/code/probe_docker_volume_bench_and_ax.py)：只读统计 `cbrowser-core-{state,auth,storage,vault,artifacts}` 文件数、字节数与软/硬链数量并执行流式 `tar` 至 APFS 计时；验证 APFS `os.link` 与 `cp -c`；使用 Swift `AXUIElement` 探测器读取 macOS Chromium 145 无障碍树；统计 `frontend/dist` 与 `.venv` 体积。
- 补充只读命令：`cloakbrowser.dev/chromium-v145.0.7632.109.2/SHA256SUMS` 拉取、`caffeinate -i` + `pmset -g assertions`、`kimi-cu doctor --json` 及 `docker run ... python3` 读取 `state_checkpoint.json` / `state_wal.jsonl` / `sealed_index.json` Schema。

## 证据

- **引擎二进制与校验**：`cloakbrowser==0.6.4` 为 `darwin-arm64` 与 `darwin-x64` 均提供 `145.0.7632.109.2`（`SHA256SUMS` 分别为 `505582aa...9120c1c` 与 `a0a061b1...73daac`）。解压后 `Chromium.app` 体积 `350.26 MiB`；`Contents/MacOS/Chromium` `Mach-O 64-bit executable arm64`（70,192 B，sha256 `79ddf7e7a7be8087319390ed79266387f6499b8a2e45ccfbaa724d7e7fff6b79`）；`Chromium Framework` 237,840,144 B（sha256 `99bd238d0b3666016b5bde244829adaed372a636a8a8adbc18352d639ac438ad`）；`icudtl.dat` 10,822,192 B；`v8_context_snapshot.arm64.bin` 714,384 B；`Chromium Helper` 87,808 B；`codesign -dvv` 返回 0（`Signature=adhoc`，`Identifier=org.chromium.Chromium`，`Sealed Resources version=2 rules=13 files=88`）。
- **沙箱与持久化**：移除 `--no-sandbox` 后无头/有头均可正常启动，`document.cookie` 与 HTTP `Cookie` 请求头跨重启均保留 `cb_test=hello145`；传入 `--fingerprint=42424 --fingerprint-platform=macos --fingerprint-hardware-concurrency=12` 后 JS 返回 `navigator.hardwareConcurrency: 12`、`navigator.platform: "MacIntel"`、`Chrome/145.0.0.0`。
- **代理认证桥**：直传 `--proxy-server=http://testuser:testpass@127.0.0.1:<port>` 访问页面返回 `ERR_NO_SUPPORTED_PROXIES`。经本地直连转发的无认证 HTTP/CONNECT 代理桥测试，HTTP GET 与自签名 HTTPS `CONNECT` 均成功返回上游 JSON 且 `auth_proxy_observed` 记录全部为 `auth=ok`（测试时若代理位于回环地址须传 `--proxy-bypass-list=<-loopback>`，同时注意桥实现不得走受 `NO_PROXY` 影响的 `urllib`）。
- **Swift `.app` 与软链升级**：`swift_symlink_v1` 经 `open -n -W <work>/apps/TestCB.app` 启动并返回 `WKWebView` 探针 `nav_ok: true`；将软链原子 `os.replace` 至 `v2` 后再次 `open -n -W` 立即启动 `app_version: "2.0.0"`，无 LaunchServices 缓存错配。实测 `Bundle.main.bundlePath` 为解析后的实际 `.app` 路径，因此程序自检安装软链时需核对 `/Applications/<App>.app` `realpath` 而非仅读 `Bundle.main.bundlePath`。`/Applications` 权限 `0o775`，当前 `admin` 成员可直接写入；`frontend/dist` 占 `1.24 MiB`，Python 3.15 `.venv` 占 `220.92 MiB`。
- **窗口操控、防休眠与 OMS**：`CGWindowListCopyWindowInfo` 获取主窗口 `CGWindowID` 后 `/usr/sbin/screencapture -x -l` 返回 rc=0（截图 1,341,296 B）；`caffeinate -i` 经 `pmset -g assertions` 验证持有 `PreventUserIdleSystemSleep`；`AXUIElement` 在默认启动下即识别 Chromium `AXWebArea`（301 节点）与 `AXButton`；`kimi-cu doctor --json` 报告后台 launchd 服务 Accessibility / Screen Recording / Runtime control channel 全部就绪。
- **Docker 命名卷盘点**：5 卷总计 31,483 个文件、约 3.37 GB：`state` 5 文件 / 548,041 B（`authoritative_state.sqlite3` 为 0 B，权威数据在 `state_checkpoint.json` 与 472 条 `state_wal.jsonl`）；`auth` 1 文件 / 2,828 B；`storage` 30,743 文件 / 2,003,317,870 B（含 21 个 Linux 容器 `SingletonLock`/`SingletonSocket`/`SingletonCookie` 失效软链）；`vault` 731 文件 / 1,370,693,326 B（`extension/`、`extensions/`、`font_set/`、`sealed_index.json`）；`artifacts` 3 文件 / 32,997 B。`docker run tar` 流式导出至 APFS 耗时 `61,290.7 ms`；APFS `os.link` 同 inode 与 `/bin/cp -c` 均可用。

## 结论

方案整体可行，但必须在相关任务中落地以下关键约束：

1. `HostMacosSandboxBackend` 必须去掉 `--no-sandbox`、钉扎 `145.0.7632.109.2`（`darwin-arm64` / `darwin-x64`）多文件清单、强制使用 `--fingerprint-platform=macos`，并内置不读 `NO_PROXY` 的本地无认证 HTTP/CONNECT 代理桥处理带凭据代理（绕开 `145` 内联认证缺陷），同时禁止把控制面 UI 请求经外部代理转发，并配 `--disable-quic --force-webrtc-ip-handling-policy=disable_non_proxied_udp` 与 `caffeinate -i -w` 防休眠。
2. 桌面壳采用轻量 Swift `AppKit+WKWebView` 启动宿主（内置隔离 Python + 预编译 `src/frontend/dist`），首次按需下载/校验 `Chromium.app` 至用户数据目录避免膨胀安装包；`/Applications` 软链支持原子升级且需在非 `admin` 环境下回退 `~/Applications`；窗口置前与截屏依赖原生 `CGWindowListCopyWindowInfo`/`screencapture`（若无屏幕录制权限应降级提示或走 CDP `Page.captureScreenshot`），`KimiCU` 可通过 AX 与截图双通道驱动浏览器及壳界面。
3. Docker 迁移（`t0350`）必须同时读取 `state_checkpoint.json` + `state_wal.jsonl`（不仅看空 `authoritative_state.sqlite3`），导出或落地时清理容器遗留 `Singleton*` 失效软链并拦截越界符号链接，且迁移必须做成异步流式作业（~3.37 GB 导出已耗时 ~61 s，不能阻塞单次 HTTP 请求）。

限制：当前 host 仅实测 `darwin-arm64` 真机运行，`darwin-x64` 仅核实存在 `SHA256SUMS` 归档条；完整 Electron 替代体 Electron/pywebview 未启用因现有环境已验证 Swift `AppKit+WKWebView` + `/usr/bin/swiftc` 零额外依赖且体积最小。

## 是否采纳

- 决定：是
- 理由：已全面验证 macOS 145 沙箱可用、代理认证桥可通 HTTP+TLS、Swift `WKWebView` + `/Applications` 软链升级路径顺畅、OMS `KimiCU` 就绪及 Docker 5 卷结构与 APFS 迁移动线清晰，消除实施阻塞。
- 后续 task：t0175, t0349, t0350, t0351
- 无需后续理由：不适用

## 关联 findings

- [d0057](docs/findings/d0057_macos_desktop_engine_and_proxy_bridge.md)
