# Task spec

## 背景

- 来源：t0175（原 p041）拆解切片 2（由 `t0349` 承接）。
- 现状：仓库仅有容器构建（`Dockerfile.core` / `Dockerfile.zygote`），无 macOS 桌面应用打包产物、无系统应用目录符号链接安装脚本、无桌面首次启动口令初始化或避开 Docker 默认 `56661` 端口的共存机制；前端仍假设一定存在远程观景 `/session` 页面与 Docker 部署端口说明。
- 影响：交付可独立安装、与 Docker 版共存、通过桌面入口直接管理和拉起原生浏览器的 macOS 桌面应用。

## 契约区

### 范围

- 打包可重复构建的 macOS `.app` 应用包（输出版本标识）：打包控制枢纽、静态前端、启动器与桌面窗口壳，不内置 CloakBrowser 内核（首次启动按 `engine_artifacts` 下载并校验）。
- 首次启动初始化用户级应用数据目录（`~/Library/Application Support/cbrowser`，目录 `0700`、敏感文件 `0600`），提供桌面冷启动管理员口令初始化/本地口令引导（避免缺失 `CBROWSER_ADMIN_PASSWORD_FILE` 闪退），回环监听（避让 Docker `56661` 冲突端口，支持动态端口与对应 `allowed_origins`），保持现有会话鉴权、Origin 与 CSRF 防护。
- 提供符号链接安装与卸载 CLI：在系统应用目录创建指向构建目录 `.app` 的符号链接，同名项已存在时默认拒绝并提供显式替换；经符号链接与直接启动一致；替换构建产物后经链接启动为新版本；移除链接保留应用数据；删除应用数据需显式确认并提供卸载清理指引。
- 前端桌面模式适配（依据后端上报的能力标志）：在桌面模式下移除或隐藏 `/session` 远程观景页与导航入口；「打开」触发激活本机浏览器窗口前置；设置中替换或隐藏仅适用于 Docker 局域网部署的说明，显式标注本机参数层 IP 保护等级；创建环境默认并锁定为 `macos`，对已迁移的 `windows` 环境显示不可运行标志与原因说明。

### 非范围

- 操作系统级网络扩展、代码签名、Apple 公证、自动更新与商店分发。
- 从 Docker 容器或归档迁移数据（由 `t0350` 交付）。
- 本机浏览器内核本身实现（由 `t0175` 交付）。
- Chrome 导入功能（由 `t0177`/`t0352`/`t0353` 交付）。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-0001：构建命令产出可启动的 macOS `.app` 应用包（不内置 CloakBrowser 内核），包含控制面、静态前端、启动器与桌面运行时；启动与运行不依赖 Docker 或 Docker socket；构建输出可追溯版本标识。
- [ ] AC-0002：安装命令在系统应用目录创建指向构建产物的符号链接；目标已有同名项时默认拒绝并支持显式替换；经符号链接启动与直接启动行为一致；替换构建产物后经符号链接启动即为新版本；移除链接不删除应用数据；删除桌面数据需显式确认。
- [ ] AC-0003：首次冷启动在用户级应用数据目录初始化最小权限目录结构（目录 `0700`、凭据/会话 `0600`）并完成管理员凭据冷启动设置；管理接口仅绑定回环且不与正在运行的 Docker 版 `56661` 冲突；未认证请求被拒绝，写请求校验 CSRF 与 Origin。
- [ ] AC-0004：桌面模式下前端完整可用环境列表/筛选/分页、创建/编辑/复制/重置/删除、启停/重启、预览、分组、代理、设置、受管扩展与恢复点；远程观景导航与 `/session` 入口按能力标志隐藏或不可达；对 `windows` 平台环境展示不可运行状态与可读原因；如实标注当前仅具浏览器参数层 IP 防护。
- [ ] AC-0005：Cookie、密码、令牌与剪贴板内容不出现在桌面端日志、错误响应与前端。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- AC-0001 与 AC-0002 中向系统应用目录 `/Applications` 写入符号链接与 Gatekeeper/LaunchServices 行为需真实 macOS 系统验证；打包脚本逻辑、冷启动端口与口令初始化、前端能力适配、符号链接冲突/替换/卸载（在临时目录模拟）均可在自动化测试中验证。

## 上下文区

- 关联 spec：docs/specs/standalone_desktop_app.md
- 来源：t0175（原 p041）拆解切片 2

### 有意不测

- Apple 公证、开发者签名与自动更新通道：本期不做，不设验收。

### 测试策略

- 前端：Vitest 测试桌面能力态（隐藏远程观景入口、激活窗口动作、平台提示、IP 保护提示、设计系统 `design:lint`/`design:check`）。
- 打包与安装集成：临时目录验证冷启动初始化、Docker 默认端口共存（占用 `56661` 时仍可启动）、符号链接创建/拒绝冲突/显式替换/升级替换/移除链接保留数据。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 桌面窗口载体与打包工具链（Python 3.15 + 前端 + 独立窗口壳如 pywebview/Chromium app mode/Tauri）的可行性与构建体积：已在 `s0031` / [d0057](docs/findings/d0057_macos_desktop_engine_and_proxy_bridge.md) 核实。确认采用 `/usr/bin/swiftc` 编译原生 `AppKit+WKWebView` 壳 + 内嵌隔离 Python 3.15 环境与 `src/frontend/dist`（1.24 MiB + Python `.venv` 220.92 MiB），`Chromium.app`（350.26 MiB）按需下载至用户数据目录，零第三方 Electron/pywebview 构建依赖。
- macOS `/Applications` 符号链接指向 `.app` 时 LaunchServices 路径解析、升级替换后版本识别与无签名首次启动行为：已在 `s0031` / [d0057](docs/findings/d0057_macos_desktop_engine_and_proxy_bridge.md) 核实。实测 `os.replace` 原子替换软链后经 `/usr/bin/open -n -W` 可立即切到新版 `2.0.0`（adhoc `codesign` 通过），但 `Bundle.main.bundlePath` 会返回解析后的真实目标路径，因此自检需校验 `/Applications/<App>.app` 的 `realpath` 并在非 `admin` 权限下回退 `~/Applications`。

### 风险与回退

- 风险：`.app` 通过符号链接升级后 LaunchServices 缓存旧版本或路径穿透导致资源定位失败；与 Docker 并发占端口。
- 回退：打包采用相对资源定位不依赖软链外路径；安装冲突默认拒绝；端口采用专用端口或动态回环端口分配并保存至本地运行描述。

### 依赖与约束

- 依赖：`t0175`（本机引擎校验与桌面运行时后端）。
- 约束：遵守 `DESIGN.md` token 规范（`design:lint` 零告警）；只读不改动 Docker 部署配置与密钥目录；不破坏原有 Docker 模式前端测试。

### Finalization 时更新的 blueprint

- `docs/blueprint/frontend.md`：记录能力驱动的桌面模式外壳与会话入口切换契约。
- `docs/blueprint/decisions/20261026_google_chrome.md`：修订 ADR 003 适用范围（Docker 版保留外部 Chrome 载体，桌面版采用独立桌面壳）。
- `docs/blueprint/decisions/20261205_single_core_cbsf_http_architecture.md`：补充桌面运行形态并存说明。
- `docs/guides/desktop_app.md`：安装、符号链接升级、冷启动与卸载清理指引。
- `docs/specs/standalone_desktop_app.md`：登记 `t0349`。
