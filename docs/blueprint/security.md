> 与代码冲突时以代码与生效 spec 为准，并须同步修正本文。

# 安全与凭证边界

本文定义现行单核架构（`next_core`）的秘密管理、管理员会话与动态传输安全、同源防跨站边界、自动化令牌围栏、沙箱容器隔离及仓库隐私规范。详细访问控制契约见 [访问控制与自动化凭证规约](../specs/access_control.md)，沙箱隔离契约见 [浏览器沙箱与数据隔离规约](../specs/browser_isolation.md)。

## 1. 秘密来源与存储边界

- **外部只读口令输入**：管理员口令唯一来源于环境变量 `CBROWSER_ADMIN_PASSWORD_FILE` 指向的外部只读挂载文件（生产默认 `/run/secrets/admin_password`）；文件缺失、不可读或口令少于 8 字符时，`cbrowser-core` 在启动期直接失败退出，严禁回退任何硬编码默认口令。
- **进程内单向摘要**：`SingleCoreControlHub` 在进程启动时使用随机盐值与 `PBKDF2-HMAC-SHA256`（100,000 次迭代）保存口令校验摘要，通过 `hmac.compare_digest` 常量时间比对，明文口令不落入任何状态文件、日志或异常响应。
- **恢复点零密钥原则**：在线写时复制恢复点（`/data/storage/snapshots/`）仅包含业务状态检查点与浏览器用户目录快照，不包含外部口令文件，也不包含 `/data/auth/admin_sessions.json` 会话存储。

## 2. 管理员会话、动态安全传输与同源防跨站边界

1. **独立持久化会话（`AdminSessionStore`）**：
    - `POST /api/v1/auth/login` 验证成功后生成高熵会话令牌与配对 `csrf_token`，在 `/data/auth/admin_sessions.json`（权限强制 `0600`、原子替换落盘）仅存储会话令牌的 SHA-256 单向哈希、CSRF 令牌与创建/到期时间戳。
    - 默认会话有效期为 30 天（`2592000` 秒，支持 `--session-ttl-seconds` / `CBROWSER_SESSION_TTL_SECONDS` 显式覆盖，非法值启动即失败）；`POST /api/v1/auth/logout` 立即从持久化存储永久移除该会话并下发 `Max-Age=0` 清除双 Cookie，重启容器不会复活已注销会话。
2. **HTTP 默认部署与动态 `Secure` 属性**：
    - 单核服务默认支持本机明文 HTTP 部署（默认允许源为本机回环 `56661` 端口的 IP 与 `localhost` 双源），亦支持 `--tls-dir` 内置 TLS 或外层反向代理 HTTPS。
    - 登录与登出下发 `cbrowser_session`（`HttpOnly; SameSite=Strict; Path=/`）与 `cbrowser_csrf`（`SameSite=Strict; Path=/`）时，按当前请求真实协议（优先 `X-Forwarded-Proto`，其次 `Origin` / `Referer`，最后 ASGI `scheme`）动态决定是否附加 `; Secure` 属性。
    - 前端一键复制交互严格以 `window.isSecureContext && navigator.clipboard.writeText` 为开关，在局域网明文 HTTP 等非安全上下文下自动静默隐藏复制入口，不弹常驻权限警告条；会话远端复制写回宿主剪贴板失败按远程画面规约显示 3 秒应用内 Toast。
3. **全入口单点鉴权与写操作 CSRF/Origin 门禁**：
    - 除 `GET /api/v1/health`、`POST /api/v1/auth/login` 与静态前端资源外，全部 `/api/v1/*` 读写路由、`/api/v1/events` SSE、Artifact/扩展图标二进制端点及 `/stream/{profileId}/surface` WebSocket 统一经 `SingleCoreControlHub.verify_session` 单点校验。
    - 所有非 `GET` 写请求额外强制校验请求头 `Origin` 属于 `allowed_origins` 白名单且 `X-CSRF-Token` 与当前会话绑定的 CSRF 令牌常量时间相等，任一失配返回 `403`；`/stream/{profileId}/surface` WebSocket 升级前同时校验有效登录会话与 `Origin` 白名单，未通过时直接以 `4401` 关闭。

## 3. 自动化凭证与防 DNS 重绑定 CDP 围栏

- 自动化访问使用独立的 `cbat_` 前缀 Bearer 令牌（经管理接口 `POST /api/v1/automation/tokens` 或 `cli.py issue-automation-token` 签发），明文仅在创建时返回一次，`AuthoritativeStateStore` 仅持久化令牌的 SHA-256 摘要与前缀提示，支持随时吊销。
- 唯一外部 CDP 入口为 `WS /api/v1/automation/profiles/{profileId}/cdp`（由 `next_core/cdp_automation.py:AutomationController` 守护）：不接受浏览器登录 Cookie，强制校验 `Authorization: Bearer <cbat_...>`，并对 `Host` 与可选 `Origin` 头执行回环/白名单防 DNS 重绑定校验，越权或伪造来源直接以 `4403` 拒绝。沙箱内浏览器 CDP 端口绝不发布到宿主机或外部网络。

## 4. 代理凭据保护、沙箱隔离与扩展资产安全

1. **代理密码只写与探测隔离**：
    - 代理密码仅在创建/更新请求体 `proxy_url`（或补丁字段）中单向传入，所有 API 响应、SSE `view_delta` 帧、日志与端点指纹均自动剥离 `password_secret` 并仅输出脱敏链接与 `has_password` 布尔值。
    - 代理出口测速在 `cbrowser-core` 进程内通过显式代理传输配置执行（不继承宿主环境变量代理，不回退直连），仅请求固定公共 IP 回显端点并结合本地 `GeoLite2-City.mmdb` 解析国家与城市。
2. **沙箱最小权限与表级 `nftables` 出站封闭**：
    - `cbrowser-core` 是唯一挂载 `/var/run/docker.sock` 的容器；每个 `cbrowser-zygote` 沙箱以 `UID/GID 1000`、只读根文件系统、`--cap-drop=ALL` 运行，仅挂载该环境专属用户目录、交换目录及只读封存字体/扩展子路径。
    - 沙箱网络命名空间通过原子替换自有 `table inet cbrowser_egress` 实施出站控制（不执行全局 `flush ruleset`，保留容器内 Docker `127.0.0.11:53` 嵌入式 DNS NAT）：直连环境放行 `127.0.0.11` DNS 与公网访问；绑定代理的环境执行 IPv4/IPv6 双栈 `policy drop`，仅放行目标代理端点（回环代理自动映射至 `host.docker.internal`），阻断一切非代理 UDP/TCP 与明文 DNS 旁路。
3. **受管扩展包与安全图标响应头**：
    - `ManagedExtensionCatalog` 导入 CRX2/CRX3/ZIP 包时严格拦截路径穿越（`..`、绝对路径、反斜杠）、符号链接与超限体积，校验 CRX3 公钥与 `chromium_extension_id` 一致性后封存至只读 `SealedAssetVault`。
    - `GET /api/v1/extensions/{assetId}/icon` 需登录会话鉴权，逐级校验图标路径位于封存扩展目录内且非符号链接，固定下发精确图片 MIME、`X-Content-Type-Options: nosniff`、`Content-Security-Policy: default-src 'none'; sandbox` 与私有缓存头，防止恶意 SVG/脚本执行。

## 5. 引擎制品校验与仓库隐私门禁

- **引擎制品固定**：`cbrowser/engine_artifacts.py` 固定批准的 CloakBrowser 版本（`0.6.4` / Chromium `146.0.7680.177.3`）与运行文件 SHA-256 清单，强制禁用运行时自动更新或校验跳过开关。
- **开发者路径零泄漏**：`tests/unit/test_repo_hygiene.py` 扫描全仓所有受跟踪文件及未忽略新文件，严禁出现开发者本机家目录路径或凭据字面量；文档与测试样例统一使用 `<repo>`、`<data_root>`、`<SECRETS_DIR>` 等语义占位符。
