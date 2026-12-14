---
did: "d0066"
slug: "gemini_web_ui_contract"
created_at: "2026-12-15T07:08:17+08:00"
---
# d0066 Google Gemini 网页走 Angular 自定义组件与语义图标 DOM（可语言无关 UI 驱动，生成图须点击下载按钮经 `/exchange/downloads` 取回）

- 来源：s0037 spike（`US-fae` `#88` 实机探测）
- 结论：Gemini 网页（`https://gemini.google.com/app`）为 Angular SPA，控件广泛携带语义 `mat-icon`（`data-mat-icon-name` / `fonticon`）与稳定 `data-test-id` / 自定义标签；上传图片可直接对唯一 `input[type="file"][accept*="image/*"]` 设沙箱路径；生成图 `blob:` URL 在渲染后会被撤销导致 `fetch(blob:)` 失败，须等待 `generated-image img` 加载完毕（`complete && naturalWidth > 0`）后点击 `download-generated-image-button` 经浏览器下载与 `/exchange/downloads` 拉取原图。
- 证据：`docs/spikes/s0037_gemini_web_contract_probe/report.md` 实测记录：
    - **账号与模式菜单**：登录态可通过页脚账号链接（`a.mavatar-footer-left` / `a[href*="accounts.google.com/SignOutOptions"]`）与输入框 `div.ql-editor[role="textbox"]` 判别，账号级别标有 `Pro` 等方案标识；模式切换按钮 `button[data-test-id="bard-mode-menu-button"]` 展开 `gem-menu[data-test-id="gem-mode-menu"]`，选项为 `gem-menu-item[role="menuitemradio"]`（`data-test-id="bard-mode-option-*"`），未解锁项含 `lock` 图标。
    - **对话列表与切换**：左侧边栏 `conversations-list[data-test-id="all-conversations"]` 承载 `a[href*="/app/"]` 对话链接（置顶项带 `push_pin` 图标，选中项带 `is-active` 类）；外层 `infinite-scroller` 初始仅渲染 32 条，置底滚动可增量加载至 52+ 条；打开对话路径为 `/app/<chat_id>`；顶栏 `top-bar-actions` 菜单含 `pin-button`、`rename-button`、`delete-button` 等。
    - **发送、状态与回复读取**：`div.ql-editor[role="textbox"]` 输入文本后出现发送按钮（`mat-icon[data-mat-icon-name="arrow_upward"]`）；生成期发送钮切换为停止钮（`mat-icon[data-mat-icon-name="stop"]`）且响应体内 `div.markdown.markdown-main-panel` 携带 `aria-busy="true"`；完成后恢复 `arrow_upward`/`mic`、`aria-busy="false"`，且 `model-response` 末尾出现 `copy-button` / `message-actions`；注意 `chat-loading-animation` 空闲时仍以 `opacity: 0` 常驻 DOM，不能单凭其存在判定生成中；出错态信号包括 `.response-footer.has-inline-failure-notice`、`.load-turn-error`、`.placeholder.error`、`.stopped-draft-message`、`.stopped-task-message`、`image-generation-quota-disclaimer`、`freemium-file-upload-quota-exceeded-disclaimer`、`gemini-quota-banner`、`.jfk-butterBar-error` 与 `.menu-error-message`。每轮 `user-query` 正文取 `.query-text-line`（避开 `.cdk-visually-hidden` 前缀），`model-response` 正文取 `message-content` 并剥离 `source-inline-chip`、`source-footnote` 与 `.cdk-visually-hidden`。
    - **图片上传与生图下载**：`input[type="file"][accept*="image/*"]` 在 `UPLOADER` 内唯一命中，设入 `/exchange/uploads/<file>` 后 `input-area-v2` 立即渲染预览 `img`（需等 `naturalWidth > 0` 且 `input-area-v2` 内无进度条再发送）；点击 `plus` 图标按钮打开工具菜单，`gem-menu-item` 内含 `mat-icon[data-mat-icon-name="image_create"]` 即可语言无关激活生图工具并挂载取消选择芯片；生图完成后 `generated-image` 内 `img` 先以 `src=""` 与 `LUMA-VEIL-LOADER` 占位，须等待 `img.complete && img.naturalWidth > 0` 再点击 `gem-icon-button[data-test-id="download-generated-image-button"] button`，经 `/exchange/downloads` 拉取全分辨率原图（实测 2048×2048 JPEG、1,116,699 字节），`fetch(blob:)` 会报 `TypeError: Failed to fetch`。
- 影响：`t0402` `gemini` 站点适配器的实现契约、状态机判据与测试夹具口径。
- 现状：有效
