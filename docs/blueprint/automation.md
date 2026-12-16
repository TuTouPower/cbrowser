> 与代码冲突时以代码与生效 spec 为准，并须同步修正本文。

# 受控 CDP 自动化与 `cbrowser-agent` 统一 CLI

本文定义现行单核架构（`next_core/`）的自动化令牌管理、受控 CDP WebSocket 双向桥接与反指纹过滤围栏，以及宿主侧统一 CLI `cbrowser-agent`（`cbrowser/agent_executor/`）的控制面与数据面职责边界。

## 1. 自动化令牌与会话自举端点（`AutomationController`）

1. **令牌签发、存储与吊销**：
    - 管理员可通过 `POST /api/v1/automation/tokens`（`cbrowser-agent tokens issue` 或离线 CLI `python3 -m cbrowser.next_core.cli issue-automation-token`）签发 `cbat_` 前缀的随机 Bearer 令牌。
    - 明文仅在签发响应中返回一次；`AuthoritativeStateStore` 仅持久化 SHA-256 摘要、`token_prefix_hint`、名称与创建时间，`DELETE /api/v1/automation/tokens/{tokenId}` 立即吊销。
2. **受控会话自举与防重绑定围栏**：
    - `POST /api/v1/automation/profiles/{selector}/session` 与 `WS /api/v1/automation/profiles/{selector}/cdp` 共用 `AutomationController.authorize_cdp_handshake` 三重校验（不接受管理员 Cookie 充当自动化凭据）：
        1. `Authorization: Bearer <cbat_...>` 常量时间匹配未吊销令牌摘要；
        2. `Host` 头必须属于本机回环地址（拦截 DNS Rebinding 域名重绑定探测）；
        3. 若携带 `Origin` 头，必须命中服务 `allowed_origins` 白名单（拦截跨站网页 WebSocket 劫持）。
    - `{selector}` 支持 `profile_id`、`#<display_number>` 或唯一环境名称；`POST .../session` 自动确保目标沙箱已启动并返回实时 `profile_id`、`runtime_instance_id` 与 `cdp_ws_path`。
    - 自动化 WebSocket 连接存活期间，`coordinator.activities[profile_id].automation_sessions` 计数大于零，自动推迟空闲休眠；连接断开时释放计数并立即触发下载交换区对账（`_sync_profile_downloads`）。

## 2. 单核受控 CDP 转发链与反指纹围栏

```text
cbrowser-agent (宿主机 CLI)
  │  Authorization: Bearer cbat_...
  ▼
cbrowser-core (next_core/asgi_app.py + asgi_ws_streams.py)
  ├── AutomationController.open_cdp_session  # Bearer + Loopback Host + Origin 校验 & 防休眠计数
  ├── CdpTunnelFilter (cdp_automation.py)    # 拦截 Browser.close / 下载覆盖 / Emulation.set* / 最后一页关闭 / 断开清理脚本
  └── ZygoteSandboxCoordinator.open_cdp_tunnel -> DockerSandboxBackend (UDS/TCP KIND_JSON cdp_*)
        │
        ▼
cbrowser-zygote 沙箱容器 (next_core/guest_daemon.py)
  └── _resolve_browser_cdp_ws_url (127.0.0.1:9222/json/version)
        │  容器内回环 WebSocket（不向宿主机或外网映射 9222 端口）
        ▼
CloakBrowser 隐私浏览器进程
```

- **单通道复用**：`DockerSandboxBackend` 与容器内 `guest_daemon.py` 直接在既有控制流上按 `conn_id` 复用 `cdp_open` / `cdp_send` / `cdp_close` 与异步 `cdp_message` / `cdp_closed` 事件，在 Linux 容器命名卷 UDS 模式与 macOS 宿主机回环控制端口模式下保持完全一致的传输语义，无需额外开放任何浏览器调试端口。
- **反指纹与生命周期围栏（`CdpTunnelFilter`）**：
    - 拒绝 `Browser.close`（外部客户端不得终止环境沙箱）；
    - 拒绝 `Browser.setDownloadBehavior` 与 `Page.setDownloadBehavior`（确保下载始终落入容器 `/exchange/downloads` 并纳入 Artifact 对账）；
    - 拒绝 `Emulation.set*` 全族、`Network.emulateNetworkConditions` 与 `Network.setUserAgentOverride`（防止覆盖 CloakBrowser 内核维护的硬件指纹、语言与生效时区）；
    - 观测存活页面集合拦截关闭唯一剩余页面的 `Target.closeTarget` / `Page.close`（`last_tab_protected`），并在会话断开时自动移除该连接注册的 `Page.addScriptToEvaluateOnNewDocument` 脚本。

## 3. 宿主 `cbrowser-agent` 统一 CLI 与 Skill 入口

宿主入口 `cbrowser-agent`（自包含操作指令位于 `assets/skills/cbrowser-agent/SKILL.md`，亦可直接运行 `cbrowser-agent skill` 输出内置手册，详细协议见 [Agent 执行器规约](../specs/agent_executor.md)）统一覆盖两层职责：

1. **控制面操作（操控 `cbrowser`）**：通过 `status`、`profiles`（`--os` 限定 `windows` / `macos`）、`proxies`、`tokens`、`artifacts` 与统一内置的 `chrome-import` 子命令完成环境创建/配置/启停/桌面截图、代理添加与出口探测、`cbat_` 令牌 `0600` 签发落盘、本机 Chrome 导入与宿主机/容器 `/exchange` 文件桥接。
2. **数据面操作（操控隐私浏览器）**：与 `next_core/guest_daemon.py`、`chrome_import_cdp.py` 及 `asgi_ws_streams.py` 共同复用 `next_core/cdp_rpc.py` 轻量化 CDP WebSocket/JSON-RPC 传输层，通过 `run --profile <selector>` 自动唤醒并接入目标环境的受控 CDP 隧道，基于跨调用状态账本与 `f<frame>e<seq>` 快照引用执行页面导航、可信输入、按键、提取、弹窗处理、截图与受管页清理；遇到验证码、二次验证或原生权限提示时停止自动点击，交由用户在工作台 `/session/{profileId}` 无缝协同完成。
3. **站点适配器（`site` 子命令族）**：`cbrowser-agent site list|info <site>|schema [site]|<site> <action> --profile <selector>`（实现位于 `cbrowser/agent_executor/sites/`）在同一受控 CDP 会话与 `/exchange` 文件桥之上提供类型化站点适配器：注册表按名称/别名索引、声明网络策略（`domestic_direct` / `overseas_proxy`）与动作安全等级（`read` / `draft` / `write` / `auth`）；外部适配器经 `--adapter-dir <path>` 或环境变量 `CBROWSER_SITE_ADAPTER_DIR` 从系统临时目录加载并覆写同名内置适配器，加载失败返回结构化错误而不修改仓库。公共底座强制显式 `--profile`（永不从本地配置读取或猜测）、执行前网络策略预检、风控熔断（验证码/Turnstile/`punish`/`baxia`/429/二次登录墙立即中止并返回工作台协同链接）、写操作确认门禁、单 Profile 串行锁、`about:blank` 与 Cloudflare 等待、首页预热后页内跳转、16 位以上整数 ID 防截断的同源 `fetch`，以及 `0600` 原子写的非 Profile 站点配置（拒绝持久化 `profile` 键）、可配置凭据提供者与敏感字段脱敏。既有 `run` 动作程序模式与顶层遗留参数保持不变。当前已固化 16 个内置适配器（国内直连：`douyin`、`bilibili`、`zhihu`、`xianyu`、`taobao`、`jd`；海外代理：`twitter`、`youtube`、`linux_do`、`v2ex`、`reddit`、`vcc`、`flower`、`flow`、`gemini`、`claude`）；`SKILL.md` §3.4/§5 与内置 `cbrowser-agent skill` 手册同步索引全部站点并明确「固化命令优先」，脚本/Skill 故障时先在系统临时目录写新版临时脚本或经 `--adapter-dir` 覆写完成任务、事后再向用户汇报（§5.4），新站点经验按探路→去硬编码→契约设计→实现验证→同步清理五步沉淀（§5.5）；契约一致性由 `tests/unit/test_t0386_skill_site_contract.py` 守护（注册表 × SKILL.md × `sites/` 子文档 × `site list/schema`，且无个人环境硬编码残留）。
