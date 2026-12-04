---
pid: "p200"
slug: "single_core_http_deployment_and_clipboard_capability"
status: "closed"
resolution: "transferred"
reason: "已转入正式任务 t126（single_core_http_deployment_and_clipboard_capability）实施单核默认 HTTP 部署、动态认证 Cookie 安全属性与前端安全上下文剪贴板复制开关"
fix_ref: "t126"
---
# p200 单核默认切换 HTTP 部署并在非安全上下文自动关闭一键复制

- 来源：用户提出（2026-12-05 单核原生 Canvas + `CBSF/CBAU` 架构不再依赖 WebRTC/HTTPS，要求切为默认 HTTP 部署并妥善处理局域网 HTTP 下的剪贴板复制降级）
- 内容：
    1. **单核服务与容器编排默认切换 HTTP**：
        - 移除强制自签名 HTTPS 默认配置（`Dockerfile.core`、`compose.clean_slate.yaml`、`cli.py` 与相关启动文档默认采用明文 HTTP 监听，保留可选 TLS 或外层反代 HTTPS 能力），默认 `CBROWSER_ALLOWED_ORIGIN` 与访问入口切至 `http://`，消除本地自签名证书拦截页。
        - 后端登录/登出 Cookie 的 `Secure` 属性改为按当前请求实际来源协议（或反代协议）动态判定，而非仅凭配置首项字符串粗判，确保本机 HTTP、局域网 HTTP 以及外层反代 HTTPS 均能正确保持会话。
    2. **按浏览器安全上下文自动开关「一键复制」功能（零误导、零多余提示）**：
        - 前端以浏览器真实能力（`window.isSecureContext` 且系统剪贴板写入接口可用）作为唯一开关：
            - **本地 HTTP（`127.0.0.1` / `localhost`）与 HTTPS**：属于安全上下文，「详情栏点击参数值复制」「自动化端点/令牌一键复制」等功能与交互提示（悬浮可复制态、点击后已复制反馈）全部正常开启。
            - **局域网明文 HTTP（如 `http://192.168.x.x`）**：属于非安全上下文，直接关闭所有一键复制交互并隐藏“点击复制”相关按钮、可点击样式与提示，同时**不展示**局域网复制不可用或非安全上下文警告提示，避免用户误解或界面干扰；手动在远程画布内按 `Cmd+V` / `Ctrl+V` 粘贴仍保持可用。
    3. 同步更新相关配置、单测、集成测试、E2E 与部署文档。
- 处理：t126；resolution=transferred；reason=已转入正式任务 t126（single_core_http_deployment_and_clipboard_capability）实施单核默认 HTTP 部署、动态认证 Cookie 安全属性与前端安全上下文剪贴板复制开关
