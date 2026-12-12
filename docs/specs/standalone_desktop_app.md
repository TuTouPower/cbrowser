---
slug: standalone_desktop_app
status: retired
tasks: [t0175, t0349, t0350, t0355, t0356, t0357, t0359, t0361, t0376]
---
# 需求规范：独立桌面应用、应用目录安装与容器数据迁移 (standalone_desktop_app)

> **退役声明（2026-12-12，t0376）**：经唯一用户确认不再使用 `CBrowser.app`，独立 macOS 桌面应用形态及 Docker 到桌面跨栈迁移链路已彻底退役并移除，系统回归纯粹的单核 Docker 双镜像容器架构。以下全文仅保留作历史记录归档，不再作为生效契约。

## 1. 目标与范围

cbrowser 从「单核容器 + 外部 Chrome 观景」扩展为可独立运行的 macOS 桌面应用：应用自带控制面、前端与本机浏览器运行时，不依赖 Docker；环境数据保存在用户级应用数据目录；同时保留现有 Docker 版，两者长期并存、共用领域模型与前端。桌面版只供用户本人使用，不对外分发。

首期仅支持 macOS（Apple Silicon 与 Intel），Windows/Linux 不在本期。桌面版不提供从其他浏览器远程操控；远程操控仍由 Docker 版承担（沿用 t0175 决策）。

## 2. 安装与更新

- 构建产出可启动的 Swift `AppKit+WKWebView` 应用包（内置隔离 Python 运行时与前端产物）；应用包不内置 CloakBrowser 内核，首次运行按现有引擎制品流程下载（macOS 钉扎 `145.0.7632.109.2` `darwin-arm64`/`darwin-x64`）并校验签名，同时移除 `--no-sandbox` 保持 Chromium 沙箱开启，内置本地直连无认证 HTTP/CONNECT 代理桥适配带凭据代理。
- 安装命令在系统应用目录（`/Applications`，非 `admin` 无写权时回退 `~/Applications`）创建指向构建产物的符号链接，不复制应用包。符号链接目标被原子替换后，下次启动即为新版本（应用自检安装路径时校验 `/Applications/<App>.app` `realpath`）。
- 系统应用目录已存在同名项时默认拒绝，需显式替换；移除符号链接不影响应用数据。
- 本期不做代码签名、公证、自动更新与分发；个人使用，本地通过 adhoc `codesign` 与 macOS Gatekeeper 流程处理。

## 3. 运行形态

- 控制面、前端静态资源、本机运行时管理进程随应用启动；管理接口默认仅回环监听，并保持现有管理员鉴权与 CSRF 语义。
- 每个环境对应一个本机浏览器进程（`t0175` 已交付 `HostMacosSandboxBackend` 与 `LocalAuthProxyBridge`）；窗口为原生窗口，支持 `POST /api/v1/profiles/{profile_id}/activate` 前置激活与 `GET /api/v1/profiles/{profile_id}/preview` 预览抓取，停止环境后浏览器与本地代理桥清理退出；桌面模式下 `/stream/{profile_id}/surface` 明确关闭拒绝。
- 不依赖 Docker socket 或容器；不引入系统级网络扩展。本机运行的 IP 泄露防护只到浏览器参数层（`GET /api/v1/system/capabilities` 上报 `remote_display_supported=false`、`window_activation_supported=true`、`runnable_platforms=["macos"]`、`ip_protection_level="browser_args_only"`，沿用 `t0175` 风险结论）。
- 指纹平台受宿主限制：macOS 宿主只运行 macos 平台环境，启动 `windows` 平台环境返回 `422 unsupported_platform` 且不修改 seed 或平台。

## 4. 数据目录与迁移

- 数据根位于用户级应用支持目录；迁移工具采用异步流式作业从 Docker 版命名卷（`cbrowser-core-{state,auth,storage,vault,artifacts}`）或离线导出归档写入桌面数据根。
- 迁移内容：环境记录与 UUID、名称、备注、分组、代理、全部配置、fingerprint seed、字体集绑定、受管扩展资产与引用、`ImportSource` 导入绑定元数据、用户目录（Cookie、localStorage、IndexedDB、书签、历史等）、Artifact 交换文件、恢复点、全局设置（状态来源兼顾 `state_checkpoint.json` + `state_wal.jsonl` 与 SQLite）。
- 不迁移：运行态（全部归一为 stopped，清除 runtime_instance_id 与 `Singleton*` 容器失效软链）、管理员登录会话、自动化令牌（`cbat_`）、容器内 Linux 引擎缓存与网络临时状态（`audit_events` 已退役不再迁移）。
- 校验：迁移前核对源数据完整性（state checkpoint/WAL CRC32、目录与清单、防越界软链检查），目标 staging 校验通过后成套切换；失败回滚且不修改源。
- 源数据默认保留，提供显式清理；迁移可重复执行但不得产生重复环境。
- 平台不匹配：源数据中的 windows 平台环境迁移后在报告、API（`unrunnable_on_host` / `unrunnable_reason`）与前端详情/列表均准确标记为不可在本机运行，保留数据与配置；不得静默修改 seed 或平台。是否提供显式平台转换另立 task。
- 迁移入口由 `scripts/migrate_docker_to_desktop.py` 提供（支持 `migrate` / `export-archive` / `status` / `rollback` / `cleanup-source`），重复执行遵循确定性幂等与冲突收敛策略。

## 5. 功能范围

桌面版与 Docker 版共享：环境列表/筛选/分页、创建/编辑/复制/重置/删除、启停/重启、预览缩略图、分组、代理、设置、受管扩展、恢复点、后续 Chrome 导入。
桌面版新增：本机窗口管理与前台切换、应用生命周期（退出后停止本机浏览器）、迁移入口与来源提示。

## 6. 安全

- 数据根及子目录按最小权限；Cookie、密码、令牌、剪贴板内容不进日志、错误响应与前端。
- 管理 API 仅回环，校验 Origin/CSRF，保持现有会话与口令语义，防止本机其他程序与网页访问。
- 引擎制品下载校验签名；应用包与数据目录分离。
- 迁移与删除属破坏性操作：先恢复点、再成套切换，显式确认后才清理源。

## 7. 验收方式

真实桌面环境验收；GUI 端到端由 OMS skill 路由的 macOS 电脑操控技能（`cua-driver` 或 `kimi-cu`）执行，不借助内部 API 绕过界面；留存截图、步骤日志与失败复现步骤。

## 8. 非目标

Windows/Linux 桌面端；代码签名、公证、自动更新、商店分发；系统级透明代理网络扩展；从其他浏览器远程观景；windows 平台环境在 macOS 宿主运行或自动转换；多用户、多租户。

## 9. 风险

- 本机运行时隔离弱于容器；用户已接受。
- 免费内核版本落后与 macOS 平台限制；升级需另行评估。
- 迁移是不可逆操作的主要风险点，以恢复点与源保留兜底。
- 原生 GUI 自动化依赖无障碍树或像素回退，验证脚本需容错与重试上限。

## 包名与安装链接命名

- 正式成品包与默认安装链接统一使用 `CBrowser.app`，用户数据根保持 `~/Library/Application Support/cbrowser` 不变；决策见 [ADR 20261209_desktop_bundle_naming](../blueprint/decisions/20261209_desktop_bundle_naming.md)。
- 在大小写敏感卷上，旧 `cbrowser.app` 与 `CBrowser.app` 是两个不同目录项，默认 `status`/`uninstall` 不会命中旧链接；macOS 默认大小写不敏感的 APFS 下二者是同一目录项，按同一路径处理。升级时先核对链接来源，再用 `install --replace`（本工具创建的链接）或 `--force`（外来链接）显式迁移，工具不会删除真实应用包。
