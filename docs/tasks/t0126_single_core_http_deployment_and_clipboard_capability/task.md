# Task spec

## 背景

单核架构（`next_core`）已采用原生 Canvas + 同源 WebSocket（`CBSF/CBAU`）承载远程画面与音频，不再依赖浏览器 WebRTC / Web Locks 对全站强制自签名 HTTPS 的硬限制。此前默认启用自签名 HTTPS 导致本地首次访问必现浏览器证书安全拦截页；同时若切换为明文 HTTP 部署，现有登录会话标记仅按静态配置字符串前缀粗判，且前端「点击复制」在局域网非安全上下文下缺少基于真实剪贴板能力的无感开关机制。

## 契约区

### 范围

- 单核服务与容器编排默认切换明文 HTTP（保留可选 TLS 与外层反代 HTTPS）：
    - 更新 `config/docker/single_core/Dockerfile.core`、`compose.clean_slate.yaml`、`src/backend/cbrowser/next_core/cli.py`、`src/backend/cbrowser/next_core/asgi_app.py` 及 `src/backend/cbrowser/network_config.py`：默认采用明文 HTTP 监听，默认允许来源（`CBROWSER_ALLOWED_ORIGIN`）与编排端口映射切至明文 HTTP 回环默认端口（`56661`），不再在未指定 TLS 时强制生成自签名证书。
    - 保留可选 TLS 能力：当显式传入 `--tls-dir` 时仍启用 HTTPS 监听；保留兼容多允许源（逗号分隔）及外层反向代理 HTTPS 接入。
- 认证会话与 CSRF Cookie 的安全传输属性按请求实际协议动态判定：
    - 登录与登出响应下发认证 Cookie 时，按当前请求真实来源协议动态决定是否附带安全传输标记（综合判定请求 `Origin` 协议、`X-Forwarded-Proto` 反代头或 ASGI `scope["scheme"]`：实际为 HTTPS 时附带，实际为明文 HTTP 时不附带），确保本机明文 HTTP、局域网明文 HTTP 与外层反代 HTTPS 均能正常建立和清除会话。
- 前端按浏览器安全上下文与剪贴板写入能力自动静默开关「一键复制」：
    - 提炼统一剪贴板写入能力判定函数（严格以 `window.isSecureContext === true` 且系统剪贴板写入接口可用为唯一条件）。
    - 在安全上下文（本机回环 HTTP 及任意 HTTPS）且剪贴板写入可用时：会话右侧详情栏（`SessionDetailsPanel`）参数值点击复制、自动化面板（`ProfileAutomationTab`）端点与新签发令牌一键复制按钮及复制反馈均完整开启。
    - 在非安全上下文（如局域网内网地址明文 HTTP）或剪贴板写入不可用时：直接关闭参数点击复制交互并隐藏所有「复制」按钮、可点击态样式与复制提示；同时**不渲染**任何关于非安全上下文或剪贴板不可用的警告横幅/提示，确保界面干净零干扰；画布内手动快捷键粘贴继续保持可用。
- 同步更新相关单测、集成/契约测试及部署与安全规格文档。

### 非范围

- 不修改 CDP 自动化令牌鉴权模型、Origin 白名单校验强约束（未授权 Origin 仍返回 403）或会话持久化存储结构。
- 不为非安全上下文引入老旧复制降级方案或弹窗手动复制提示。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：`cli.py serve`、`asgi_app.py` 默认源、`Dockerfile.core` 与 `compose.clean_slate.yaml` 默认均以明文 HTTP 启动并将默认 `CBROWSER_ALLOWED_ORIGIN` 设为回环明文 HTTP 地址，未显式启用 TLS 时不生成或要求自签名证书；显式指定 `--tls-dir` 时仍可按 HTTPS 启动。
- [x] AC-0002：登录与登出接口下发的认证 Cookie 按当前请求实际协议动态设置 `Secure` 属性：通过明文 HTTP（含本机与局域网 HTTP，即使配置中同时允许 HTTPS 源）请求时不附带 `Secure`；通过直接 HTTPS 或反代 HTTPS（`X-Forwarded-Proto: https` 或 `https://` Origin）请求时严格附带 `Secure`。
- [x] AC-0003：在安全上下文（`window.isSecureContext === true` 且剪贴板写入方法可用，含本机回环 HTTP 与 HTTPS）下，`SessionDetailsPanel` 点击参数值复制与 `ProfileAutomationTab` 端点/新令牌复制按钮及复制成功反馈均正常生效。
- [x] AC-0004：在非安全上下文（`window.isSecureContext === false`，如局域网明文 HTTP）或剪贴板写入方法不可用时，`SessionDetailsPanel` 参数值渲染为纯静态文本（无 button 角色、无悬浮手型或复制提示、点击不触发剪贴板调用），`ProfileAutomationTab` 隐藏端点与令牌的复制按钮（明文文本本身仍完整展示供人工选中），且页面不出现任何剪贴板不可用或非安全上下文警告提示。
- [x] AC-0005：相关后端单测/集成测试、前端单测、设计门禁（`design:lint` / `design:check`）与部署/访问控制规格文档（`docs/specs/release_deployment.md`、`docs/specs/access_control.md`、`docs/blueprint/security.md`）全部同步并通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

全部 AC 可自动测试。CLI/Compose/Dockerfile 默认 HTTP 配置、ASGI HTTP/HTTPS/反代协议头下登录登出 Cookie 安全属性动态判定、以及前端 `isSecureContext` 真假两态下的复制交互显隐与零警告契约均可通过 pytest 与 Vitest 自动化测试独立验证。

## 上下文区

- 关联 spec：docs/specs/access_control.md
- 来源：p200（2026-12-05 用户提出：单核默认切换 HTTP 部署并在局域网非安全上下文自动静默关闭一键复制）

### 有意不测

- 外部云负载均衡器真实公网证书续签：通过 ASGI `scope["scheme"]` 与反代协议头契约单测覆盖反代场景。

### 测试策略

- 后端测试（先红后绿）：新增/更新单测验证 `cli.py serve` 默认明文 HTTP 启动（不生成证书）与显式 `--tls-dir` HTTPS 分支、`Dockerfile.core` 与 `compose.clean_slate.yaml` 默认 HTTP 配置，以及 `create_asgi_app` 在本机 HTTP、局域网 HTTP、混合允许源、反代 HTTPS 与原生 HTTPS 下登录/登出 Cookie 属性精确行为。
- 前端测试（先红后绿）：在 `SessionDetailsPanel.test.tsx`、`ProfileAutomationTab.test.tsx` 与新增剪贴板能力单测中分别覆盖 `isSecureContext: true`（正常显示复制并写入剪贴板）与 `isSecureContext: false`（局域网 HTTP 下无复制按钮/button 角色、零警告提示、文本仍可见）。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无

### 风险与回退

- 风险：现有部分测试硬编码默认允许源为 HTTPS 或断言所有登录 Cookie 必含 `Secure`；修改默认协议时须逐一核查全仓单测/契约测试，对测试旧默认 HTTPS 的断言显式说明契约变更或补充 HTTP/HTTPS 双模态覆盖。
- 回退：若特定部署环境仍需容器内置自签名 HTTPS，可通过传入 `--tls-dir` 与 HTTPS 允许源即刻切回 HTTPS 监听，或回滚 `t126` 合并提交。

### 依赖与约束

- 排在 `t125` 之后合入，避免文档与前端会话组件改动交叉冲突。
- 严格遵守 `DESIGN.md` 语义 token 与零多余横幅干扰约束。

### Finalization 时更新的 blueprint

- `docs/blueprint/security.md`：更新单核默认 HTTP 部署、可选 TLS/反代 HTTPS 及认证 Cookie 安全属性动态判定说明。
- `docs/blueprint/architecture.md`：更新单核容器默认监听协议与部署拓扑说明。
