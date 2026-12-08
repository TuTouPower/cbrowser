# Task spec

## 背景

- 来源：t0175（原 p041）拆解切片 1；2026-12-08 用户要求立项并拆分为单一实现提交粒度的可执行任务。
- 现状：仓库当前仅支持 Linux Docker 容器沙箱（`DockerSandboxBackend`），`engine_artifacts.py` 仅登记并校验 `linux-arm64`/`linux-x64`（ELF `chrome`），`linux_sandbox_driver.py` 固定注入 `--no-sandbox` 与 Linux `FONTCONFIG_FILE`，`ZygoteSandboxCoordinator.evaluate_idle_sleep` 仅依据 `/stream/{id}/surface` 的 `viewer_count` 判断交互保活。
- 实查约束：`.scratch/gate_venv` 中 `cloakbrowser==0.6.4` 的 macOS 分发版为 `145.0.7632.109.2`（`Chromium.app/Contents/MacOS/Chromium`），且 `HTTP_PROXY_INLINE_AUTH_MIN_VERSION` 标注其不支持 `--proxy-server=http://user:pass@host` 内联认证。
- 影响：建立不依赖 Docker 的 macOS 本机浏览器运行时后端与制品校验底座，为后续桌面打包安装（`t0349`）与容器数据迁移（`t0350`）提供运行时契约。

## 契约区

### 范围

- 扩展 `src/backend/cbrowser/engine_artifacts.py` 支持 `darwin-arm64` 与 `darwin-x64` 的 CloakBrowser `145.0.7632.109.2`（`Chromium.app`）制品哈希固定、Ed25519 签名校验链对接、Mach-O 校验与防自动更新/绕过检查。
- 新增实现 `SandboxBackend` 协议的 macOS 本机浏览器运行时后端：以开启 Chromium 沙箱（严禁注入 `--no-sandbox`）启动独立 `user_data_dir` 进程，支持原生窗口激活/置前、停止退出、原生窗口实时预览采集、本地下载目录对账以及代理配置层防泄露参数（`--disable-quic`、`--force-webrtc-ip-handling-policy=disable_non_proxied_udp`）。
- 为 macOS CloakBrowser 145 实现本机回环认证代理桥，使带账号密码的 HTTP/HTTPS/SOCKS5 代理可经 `--proxy-server` 正常工作且凭据不落盘/不进命令行与日志。
- 适配 `ZygoteSandboxCoordinator` 与 `SingleCoreControlHub` 桌面宿主模式（`container_mode=False`）：macOS 直接使用系统字体（不依赖 Linux `FONTCONFIG_FILE`）、识别交互式原生窗口活跃状态避免误触发 15 分钟空闲休眠、限制仅允许启动 `macos` 平台环境（`windows` 环境标记为不可在本机运行并拒绝启动，不修改 seed/平台）、向前端暴露运行时能力标识。

### 非范围

- macOS `.app` 打包、桌面壳安装与前端界面裁撤重构（由 `t0349` 交付）。
- Docker 容器六卷数据迁移与回退指南（由 `t0350` 交付）。
- OMS 真实桌面 GUI 端到端验收（由 `t0351` 交付）。
- 系统级透明代理网络扩展（Network Extension）、`windows` 平台在 macOS 运行或自动转换平台。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-0001：`engine_artifacts` 支持 `darwin-arm64` 与 `darwin-x64` 已批准 CloakBrowser 制品校验；未批准版本、缺失/篡改文件、残留 `latest_version*` 标记或绕过环境变量时失败封闭。
- [ ] AC-0002：宿主运行时启动 `macos` 环境时，无需 Docker daemon 或 Docker socket 即拉起独立 CloakBrowser 原生进程（不注入 `--no-sandbox`），窗口可见可输入，再次启动保留同一 `user_data_dir` 的 Cookie 与存储；停止后浏览器与辅助子进程退出。
- [ ] AC-0003：宿主运行时支持原生窗口激活置前、下载目录产物对账与实时 PNG 预览抓取；进程存活且未处于人工停止时，桌面模式下的 `evaluate_idle_sleep` 不因无远程画面 `viewer_count==0` 而误杀活跃原生窗口。
- [ ] AC-0004：配置带认证凭据的 HTTP/HTTPS/SOCKS5 代理启动 `macos` 环境时，请求经指定代理出站且启用 `--disable-quic` 与 `--force-webrtc-ip-handling-policy=disable_non_proxied_udp`；代理密码不出现在子进程命令行、日志或状态快照；停止后本地代理桥清理退出。
- [ ] AC-0005：宿主模式下尝试启动 `windows` 平台环境返回明确的平台不支持错误（不静默降级或修改 seed/平台）；运行时能力接口准确上报 `remote_display_supported=false`、`runnable_platforms=["macos"]` 与当前 IP 保护等级为 `browser_args_only`。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- AC-0002 与 AC-0003 的真实 macOS 图形窗口可见性、前置激活及真实窗口截图在无图形会话 CI 下需在真实 macOS 桌面会话验证；协议、进程生命周期、状态投影与代理桥路由可全自动单测/集成测试覆盖。

## 上下文区

- 关联 spec：docs/specs/standalone_desktop_app.md
- 来源：t0175（原 p041）拆解切片 1

### 有意不测

- `windows` 平台在 macOS 宿主运行：明确不支持，只验证拒绝启动与能力声明。
- 系统级透明代理网络扩展：本期不做，只验证浏览器参数层与局部代理认证桥。

### 测试策略

- 单元：`engine_artifacts` macOS 清单与 Mach-O/篡改拒绝分支、宿主运行时参数构造（不含 `--no-sandbox`、含防泄露参数）、平台支持校验、`evaluate_idle_sleep` 桌面模式保活、能力接口契约。
- 集成：桩后端与真实本地子进程/回环代理桥测试认证代理出站、凭据脱敏与启停/重启状态同步；全量运行 `scripts/run_gates.sh` 后端与协议检查。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- macOS `cloakbrowser==0.6.4`（`145.0.7632.109.2` `Chromium.app`）原生启动、开启 Chromium 沙箱（移除 `--no-sandbox`）、文件 hashes 与 `--fingerprint-platform=macos` 行为：已在 `s0031` / [d0057](docs/findings/d0057_macos_desktop_engine_and_proxy_bridge.md) 核实。实测去掉 `--no-sandbox` 可无头/有头启动并跨重启持久化 Cookie，`--fingerprint-platform=macos` + `--fingerprint-hardware-concurrency=12` 生效；`darwin-arm64` / `darwin-x64` 均存在 `SHA256SUMS` 且测得关键二进制 SHA-256（含主程序、`Chromium Framework`、`icudtl.dat`、`v8_context_snapshot.arm64.bin`、`Chromium Helper`，注 `darwin-x64` 归档仅核验清单未在本机运行）。
- macOS CloakBrowser 145 下 `--proxy-server` 内联凭据失败行为与本机回环认证代理桥可信度（含 WebRTC/QUIC 阻断）：已在 `s0031` / [d0057](docs/findings/d0057_macos_desktop_engine_and_proxy_bridge.md) 核实。实测直传内联凭据报 `ERR_NO_SUPPORTED_PROXIES`，改用不依赖环境 `NO_PROXY` 的本地直连无认证 HTTP/CONNECT 代理桥可稳定打通 HTTP GET 与 TLS CONNECT；同时须配合 `--disable-quic --force-webrtc-ip-handling-policy=disable_non_proxied_udp` 且确保控制面 UI 流量不绕经外部代理。
- macOS 原生窗口置前切换与后台/非遮挡截图能力（无屏幕录制权限回退或 TCC 依赖）：已在 [s0031](docs/spikes/s0031_macos_desktop_runtime_and_packaging/report.md) 与 [d0057](docs/findings/d0057_macos_desktop_engine_and_proxy_bridge.md) 核实。实测 `CGWindowListCopyWindowInfo` + `/usr/sbin/screencapture -x -l <wid>` 在授予屏幕录制权限下捕获有头窗口 1,341,296 B；若无 Screen Recording TCC 权限应明确降级并给出 CDP `Page.captureScreenshot` 回退，`/usr/bin/caffeinate -i -w <pid>` 经 `pmset -g assertions` 验证可保持 `PreventUserIdleSystemSleep`。

### 风险与回退

- 风险：macOS 免费内核 145 落后于最新 Chromium 且缺少容器级隔离；关闭 `--no-sandbox` 在 `.app` 沙箱权限下可能遇到 Helper 路径/权限问题。
- 回退：运行时 backend 通过 `SandboxBackend` 协议解耦，Docker 版 `DockerSandboxBackend` 完全不受影响；若代理认证桥异常，启动前失败封闭拒绝直连回退。

### 依赖与约束

- 依赖：现行 `next_core`（`ZygoteSandboxCoordinator`、`AuthoritativeStateStore`、`SingleCoreControlHub`）。
- 约束：严禁在宿主机运行态注入 `--no-sandbox`（须同步修订 ADR 011）；代理密码不得进入浏览器命令行参数与日志；不修改 Docker 版运行时路径。

### Finalization 时更新的 blueprint

- `docs/blueprint/architecture.md`：记录桌面本机运行时与 Docker 容器运行时的 `SandboxBackend` 双实现边界。
- `docs/blueprint/decisions/20261101_chrome_no_sandbox.md`：补充宿主运行态开启 Chromium 沙箱（禁止 `--no-sandbox`）的适用边界。
- `docs/specs/standalone_desktop_app.md`：回填运行时阶段性实现范围与 `tasks` 清单。
