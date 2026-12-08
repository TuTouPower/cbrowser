---
slug: access_control
status: active
tasks: [t0126, t0120, baseline, t0348]
---
# 需求规范：访问控制、动态传输安全与自动化凭证

本规约定义现行单核架构（`next_core`）与前端界面的管理员鉴权、持久化会话、明文 HTTP / HTTPS 动态传输安全、同源防跨站门禁、表面流授权及受控 CDP 自动化凭证行为。安全架构总览见 [安全与凭证边界](../blueprint/security.md)。

## 1. 管理员口令与持久化会话（`AdminSessionStore`）

1. **外部口令强制校验**：
    - `cbrowser-core` 启动时强制从 `CBROWSER_ADMIN_PASSWORD_FILE` 读取管理员口令（最少 8 字符），缺失、不可读或长度不足时直接拒绝启动，不存在硬编码或自动生成的默认口令。
    - 内存仅保存随机盐与 `PBKDF2-HMAC-SHA256` 摘要，登录采用常量时间比较，错误口令返回 `401 invalid_credentials`。
2. **独立原子持久化与 30 天有效期**：
    - 登录会话独立存储于 `<data_root>/auth/admin_sessions.json`（权限强制 `0600`，临时文件 + `fsync` + `os.replace` 原子替换），仅落盘会话令牌的 SHA-256 单向摘要、配对 `csrf_token`、创建与到期时间，磁盘与 SSE 事件流均不出现明文令牌。
    - 默认会话有效期为 30 天（`2592000` 秒），支持启动参数 `--session-ttl-seconds` 或环境变量 `CBROWSER_SESSION_TTL_SECONDS` 显式覆盖（非整数或 `<= 0` 在启动期直接失败退出）。
    - `POST /api/v1/auth/logout` 立即从持久化存储永久移除对应会话并下发 `Max-Age=0` 清除双 Cookie，容器重建或服务重启后已注销会话不会复活，且不影响其他独立登录会话；会话存储与业务状态检查点及写时复制恢复点物理隔离。

## 2. 默认明文 HTTP 部署、动态安全 Cookie 与剪贴板能力门控

1. **默认局域网 HTTP 与可选 TLS**：
    - 单核服务与 `compose.core.yaml` 默认在容器 `8080` 端口监听明文 HTTP 并绑定宿主 `0.0.0.0:56661`，可用 `CBROWSER_BIND_ADDR=127.0.0.1` 收回本机；默认允许源仍为本机回环双源，开放局域网时须把实际访问源加入 `CBROWSER_ALLOWED_ORIGIN`；显式传入 `--tls-dir` 或经外层反向代理接入时完整支持 HTTPS。
2. **按真实请求协议动态设置 `Secure`**：
    - 登录与登出下发 `cbrowser_session`（`Path=/; HttpOnly; SameSite=Strict`）与 `cbrowser_csrf`（`Path=/; SameSite=Strict`）时，按当前请求真实协议动态决定是否附加 `; Secure`（优先取 `X-Forwarded-Proto`，其次取请求 `Origin` / `Referer` 协议，最后回退 ASGI `scope["scheme"]`）：HTTPS 请求附加 `Secure`，本机或局域网明文 HTTP 请求不附加。
3. **前端安全上下文一键复制开关**：
    - 前端所有一键复制入口（如 `SessionDetailsPanel` 参数值复制、`ProfileAutomationTab` 端点复制）统一以 `window.isSecureContext && Boolean(navigator.clipboard?.writeText)` 为唯一开关：本机回环 HTTP 与 HTTPS 下完整启用；局域网明文 HTTP 等非安全上下文下直接静默隐藏复制交互，不展示任何剪贴板权限或非安全上下文警告条。

## 3. 全链路单点鉴权、CSRF/Origin 防护与前端同源边界

1. **单点会话校验**：
    - 除 `GET /api/v1/health`、`POST /api/v1/auth/login` 与静态前端资源外，全部 `/api/v1/*` 路由、`/api/v1/events` SSE、预览/Artifact/扩展图标二进制端点及 `/stream/{profileId}/surface` WebSocket 均统一调用 `SingleCoreControlHub.verify_session` 校验会话并自动清理过期记录；未登录统一返回 `401 unauthorized`（WebSocket 以 `4401` 关闭）。
2. **写操作 CSRF 与允许源门禁**：
    - 所有非 `GET` 写请求必须同时满足 `Origin` 头属于 `allowed_origins` 白名单且 `X-CSRF-Token` 与该会话配对的 `csrf_token` 一致，任一不符返回 `403`（`origin_forbidden` 或 `csrf_invalid`）。
    - 打开 `/stream/{profileId}/surface` 表面流 WebSocket 前同时校验有效 `cbrowser_session`、`Origin` 白名单与目标环境存在性（不存在以 `4404` 关闭）。
3. **前端同源路由回跳与注销收敛**：
    - 未登录访问受保护页面跳转 `/login` 并保留站内相对路径 `next`（拒绝协议相对、反斜杠、跨源绝对 URL 及指向 `/login` 自身的变体防循环跳转）。
    - 前端 API 客户端、SSE 客户端与下载链接生成统一按最终解析 URL 执行同源校验，跨源地址在发送前直接拒绝；登出请求无论远端成功或网络失败均立即清空本地认证态、内存 CSRF 令牌并停止 SSE 重连。

## 4. 自动化凭证与受控 CDP 入口

1. **`cbat_` 令牌签发与吊销**：
    - 已登录管理员通过 `POST /api/v1/automation/tokens` 创建 `cbat_` 前缀令牌（明文仅在创建响应返回一次，状态库仅存 SHA-256 摘要与前缀提示），`GET /api/v1/automation/tokens` 列出摘要，`DELETE /api/v1/automation/tokens/{tokenId}` 立即吊销。
    - 普通环境列表与详情不返回自动化路径；仅专用 `GET /api/v1/profiles/{profileId}/automation` 返回 `cdp_ws_path`、运行状态与请求头示例。
2. **CDP WebSocket 鉴权与防重绑定围栏**：
    - 唯一外部入口为 `WS /api/v1/automation/profiles/{profileId}/cdp`：要求携带有效 `Authorization: Bearer <cbat_...>`（拒绝管理员 Cookie），允许无 `Origin` 的非浏览器客户端，同时强制校验 `Host` 头合法回环/服务主机及（若存在）`Origin` 白名单，越权或伪造来源一律以 `4403` 关闭。

## 5. 验收判据摘要

- [x] AC-001：缺少管理员口令文件启动失败封闭；正确口令登录签发双 Cookie，错误口令返回 `401`。
- [x] AC-002：管理员会话 `0600` 原子持久化默认保留 30 天，容器重建后原 Cookie 免密直通，登出后重启仍返回 `401`，恢复点回滚不影响当前登录会话。
- [x] AC-003：明文 HTTP 下 Cookie 不带 `Secure`、HTTPS/反代 `X-Forwarded-Proto: https` 下带 `Secure`；非安全上下文静默关闭一键复制。
- [x] AC-004：写请求缺/错 CSRF 或非法 `Origin` 返回 `403`；前端三出站通道跨源拒绝，`next` 开放重定向变体拒绝。
- [x] AC-005：受控 CDP WebSocket 对无令牌、已吊销令牌、非法 `Host` 或跨源 `Origin` 以 `4403` 拒绝。
