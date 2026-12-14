---
slug: "gemini_web_contract_probe"
created_at: "2026-12-15T07:08:17+08:00"
status: "completed"
sid: "s0037"
---

# Spike report: Gemini Web 网页结构、对话管理、图文交互与生图契约探测

## 问题

在 `US-fae`（`#88`，`c9a0f33a-941a-44a6-9c62-5bbc807c275e`）环境核实 Google Gemini 网页（`https://gemini.google.com/`）登录态、页面路由、侧边栏对话列表与分页滚动、输入框与发送/停止状态机、错误与配额选择器、本地图片上传通道以及 AI 生图与原图下载机制，为 `t0402` 确定语言无关、可诊断的 CLI 适配器方案。

## 成功判据

- 确认 `US-fae` 对 `gemini.google.com` 的登录态与代理连通性；
- 拿到新建对话、列举/切换已有对话、发送消息、流式生成/完成/出错三态判据、图片上传与生图下载的可实操 DOM 选择器与图标契约；
- 完成真实图片上传识别与真实生图原图取回验证。

## 尝试

- 通过 `cbrowser-agent status`、`profiles get "#88"` 与 `run` / `.scratch/gemini_probe/` 探针脚本在 `US-fae` 实时操作 `https://gemini.google.com/`，采样登录首页、模式菜单、工具菜单、已有对话页、新建对话提交过程（250ms 轮询）、样式表错误选择器、图片上传与 `image_create` 生图下载全链路。

## 证据

- **环境与登录态**：`US-fae`（`#88`、`c9a0f33a-941a-44a6-9c62-5bbc807c275e`）绑定海外专线代理，登录 `gemini.google.com/app` 成功，页脚含 Google 账号链接与 `Pro` 方案标识。
- **侧边栏与路由**：`conversations-list[data-test-id="all-conversations"] a[href*="/app/"]` 初始含 32 条，`infinite-scroller` 置底滚动后加载至 52 条；置顶项含 `push_pin` 图标；新建对话 `/app` 提交后自动跳转 `/app/<chat_id>`；顶栏 `more_vert` 菜单含 `pin-button`、`rename-button`、`delete-button`。
- **发送与状态机**：`div.ql-editor[role="textbox"]` 输入后显示 `arrow_upward` 发送按钮；生成中切换为 `stop` 图标按钮且 `model-response [aria-busy="true"]`；完成后恢复发送/语音钮并出现 `copy-button`/`message-actions`；`chat-loading-animation` 空闲时仍以 `opacity: 0` 常驻 DOM。样式表存在 `.response-footer.has-inline-failure-notice`、`.load-turn-error`、`.placeholder.error`、`.stopped-draft-message`、`.stopped-task-message`、`image-generation-quota-disclaimer`、`freemium-file-upload-quota-exceeded-disclaimer`、`gemini-quota-banner`、`.jfk-butterBar-error` 等错误/限制选择器。
- **图片上传**：`input[type="file"][accept*="image/*"]` 唯一命中；推入 `/exchange/uploads/test_upload.png` 后 `input-area-v2` 立即显示 128×128 预览图，Gemini 准确识别红蓝分割底与居中黄方块。
- **AI 生图与下载**：点击工具栏 `plus` -> `gem-menu-item`（含 `image_create` 图标）激活生图工具；提示词生成 2048×2048 图像；`fetch(blob:)` 因地址已被撤销而失败，点击 `download-generated-image-button`（需先等 `img.complete && img.naturalWidth > 0`）将 1,116,699 字节 JPEG 写入 `/exchange/downloads/` 并成功拉回宿主机。

## 结论

- 决定：是
- 理由：Gemini 网页具备稳定语义图标（`plus`、`arrow_upward`、`stop`、`image_create`、`download`、`push_pin`、`delete`）与自定义元素/属性，可实现零硬编码、跨页面语言（中/英）的确定性 `cbrowser-agent site gemini` 适配器；全部 7 项核心能力均具备实测可行的 UI 驱动路径。
- 后续 task：t0402
- 无需后续理由：不适用

## 关联 findings

- d0066
