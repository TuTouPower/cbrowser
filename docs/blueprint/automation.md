> 与代码冲突时以代码与生效 spec 为准，并须同步修正本文。

# 受控 CDP 自动化与 Agent 执行器

本文定义单核架构（`next_core/cdp_automation.py`）的自动化令牌管理、受控 CDP WebSocket 围栏，以及宿主侧 `cbrowser-agent` CLI 执行器（`cbrowser/agent_executor/`）的职责边界。

## 1. 自动化令牌与受控 CDP 入口（`AutomationController`）

1. **令牌生命周期与持久化**：
    - 已登录管理员可通过 `POST /api/v1/automation/tokens`（或离线 CLI `python3 -m cbrowser.next_core.cli issue-automation-token --data-root <dir> --admin-password-file <file>`）签发 `cbat_` 前缀的随机 Bearer 令牌。
    - 令牌明文仅在签发响应中返回一次；`AuthoritativeStateStore` 的 `automation_tokens` 字典（随 WAL 与检查点持久化）仅保存令牌的 SHA-256 摘要、`token_prefix_hint`、名称与创建时间。
    - `GET /api/v1/automation/tokens` 列出已签发令牌摘要（不含明文），`DELETE /api/v1/automation/tokens/{tokenId}` 立即吊销令牌。
2. **专用状态披露面**：
    - 普通环境列表与详情响应不暴露自动化端点；管理界面 `/profiles/:profileId/automation` 通过 `GET /api/v1/profiles/{profileId}/automation` 读取授权 WebSocket 路径 `/api/v1/automation/profiles/{profileId}/cdp`、当前运行状态、实例 ID 与 `Authorization: Bearer <cbat_...>` 头格式说明（一键复制按钮受 `window.isSecureContext` 门控）。
3. **CDP WebSocket 鉴权与防重绑定围栏**：
    - 唯一外部自动化连接入口为 `WS /api/v1/automation/profiles/{profileId}/cdp`；沙箱容器内浏览器回环 CDP 端口不映射到宿主机或外部网络。
    - 握手阶段强制校验三项边界，任一不满足即以关闭码 `4403`（目标环境不存在为 `4404`）拒绝升级：
        1. `Authorization: Bearer <cbat_...>` 头存在且匹配未吊销令牌的 SHA-256 摘要（不接受管理员会话 Cookie 充当自动化凭据）。
        2. 请求 `Host` 头属于合法本机回环或受控服务主机（拦截域名重绑定 DNS Rebinding 探测）。
        3. 若客户端携带 `Origin` 头（非浏览器 CLI 可不带 `Origin`），该 `Origin` 必须属于服务的 `allowed_origins` 白名单（拦截跨站网页 WebSocket 劫持）。
    - 自动化会话建立期间，`AutomationController` 在协调器活动信号中登记活跃自动化计数，阻止该环境在自动化执行期间触发空闲自动休眠，连接断开时自动释放计数。

## 2. 宿主 `cbrowser-agent` CLI 执行器边界

仓库提供独立宿主端 CLI 包 `src/backend/cbrowser/agent_executor/`（命令入口 `cbrowser-agent`，薄入口指令位于 `assets/skills/cbrowser-agent/SKILL.md`，协议契约见 [Agent 执行器规约](../specs/agent_executor.md)）：

- **职责定位**：从 `stdin` 读取 `version: 1` 的 JSON 动作程序，通过 `cbat_` Bearer 令牌连接受控 CDP WebSocket，维护跨调用本地状态文件（`0600` 原子写，绑定 `(profile, runtime_instance)`）、页面所有权账本（区分用户原有页与执行器创建页，保留最后一页保护）、DOM/Accessibility 快照 `ref` 存活校验（失配报 `ref_stale`）与 JavaScript Dialog 显式应答。
- **当前服务端对接范围**：
    - `cbrowser-agent` 的 CLI 解析、状态账本、`ref` 校验、弹窗状态机与凭据脱敏逻辑由 `tests/unit/test_agent_executor_*.py` 单元测试覆盖。
    - `next_core/asgi_app.py` 在 `/api/v1/automation/profiles/{profileId}/cdp` 提供鉴权围栏、`cdp_ready` 握手与 `Browser.getVersion` 响应；页面级完整 CDP 会话透传至沙箱浏览器属于待接入范围，在完成对接实测前不宣称页面动作已在单核容器内闭环运行。
