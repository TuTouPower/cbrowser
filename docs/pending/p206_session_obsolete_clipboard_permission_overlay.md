---
pid: "p206"
slug: "session_obsolete_clipboard_permission_overlay"
status: "closed"
resolution: "transferred"
reason: "已核实范围并转交该 task"
fix_ref: "t127"
---
# p206 会话画面左下角常驻遗留剪贴板权限提示浮层遮挡内容

- 现象：进入运行中环境的会话工作台且画面已连接（`stage === "connected"`）时，画布左下角始终常驻一块无关闭按钮的提示框：「剪贴板访问将按需请求 / 会话页面获得焦点时浏览器会请求剪贴板权限；允许后复制的文本双向自动同步」，持续遮挡远程网页左下角内容且文案与实际行为不符。
- 影响：所有在安全上下文（如本机回环地址或 HTTPS）打开单窗会话或分屏工作台激活窗格的用户；每个已连接画布左下角均被该无效浮层长期遮挡。
- 根因：已退役 Selkies WebRTC 架构遗留组件未随原生 `CBSF` 画布架构清理（产品缺陷）：
    1. `src/frontend/src/features/browser-session/session_pane.tsx:379-381` 在 `stage === "connected" && (!split || active)` 时渲染 `<ClipboardPermissionHint />`（`src/frontend/src/features/browser-session/ClipboardPermissionHint.tsx` + `clipboard_bridge.ts`）。
    2. `watchClipboardPermission` 调用 `navigator.permissions.query({ name: "clipboard-read" })`，只要权限状态为 `"prompt"` 或 `"denied"` 即持续渲染左下角浮层。然而当前原生 `NativeSurfaceCanvas`（`src/frontend/src/next_workbench/NativeSurfaceCanvas.tsx:557-566`）采用浏览器标准 `onPaste` 事件按需读取 `event.clipboardData` 发送 `paste` 帧，**从不在会话获得焦点时调用 `navigator.clipboard.readText()`**，也无所谓聚焦请求权限自动双向同步。
    3. 因为应用从不发起 `clipboard.readText()` 请求，Chromium 中 `clipboard-read` 权限永远停留在初始 `"prompt"` 状态，导致该提示框既不准确、无法通过聚焦消除、无关闭入口，甚至在环境配置为剪贴板隔离（`clipboard_mode === "isolated"`）时依然常驻显示。
    4. 已确认同类遗留位点：
        - 确认一并移除：`src/frontend/src/features/browser-session/ClipboardPermissionHint.tsx`、`src/frontend/src/features/browser-session/clipboard_bridge.ts`（确认无其他生产调用者后一并清理或仅保留纯函数）、`session_pane.tsx:27,379-381` 挂载点、对应过时单元测试及 `src/frontend/src/i18n.tsx` 中遗留的 `clipboardPermissionPrompt*` / `clipboardPermissionDenied*` 词条。
        - 全仓其余悬浮层排查结论（均属用户主动触发或瞬态错误/状态反馈，非无故常驻提示）：`FocusModeToolbar.tsx`（仅进入专注模式且指针移入顶部 8px 热区时显示退出按钮）、`SessionPage.tsx:249` `wb-enlarged-banner`（仅分屏临时放大单窗时显示恢复条）、`SessionStagePanel.tsx`（仅 `stage !== "connected"` 握手/异常阶段显示，连接后即卸载）、`DiagnosticsOverlay`（仅点击顶栏诊断按钮时打开）、`Toast.tsx`（操作反馈 4 秒自动消失）、`BatchActionBar.tsx`（仅勾选列表行时显示，其遮挡分页栏问题已在 `p204` 登记）。
        - 单列观察（不混入本 bug 默认范围）：`src/frontend/src/next_workbench/` 下未挂载至生产路由的早期独立原型壳（`CleanSlateApp.tsx`、`WorkbenchSessionPage.tsx`、`EnvironmentsAndProxiesView.tsx`、`main_clean_slate.tsx`）不再被 `index.html` / `router.tsx` 引用，后续可单独确认是否退役。
- 测试缺口：
    1. 现有 `ClipboardPermissionHint` / `session_pane` 相关单元测试专门断言了 `permissions.query` 返回 `"prompt"` 时显示 `sess-clipboard-hint`，将已废弃的旧 Selkies 交互当成预期行为固化了下来，未能反映原生 `NativeSurfaceCanvas` 不再读取宿主剪贴板权限的架构事实。
    2. 应补测：在 `session_pane` / `SessionPage` 组件测试中断言 `stage === "connected"`（单窗及分屏激活窗格，无论 `navigator.permissions` 返回 `"prompt"` 或 `"denied"`）均不再渲染任何剪贴板权限常驻浮层，画面区域零额外常驻提示遮挡；同时保留 `NativeSurfaceCanvas` 自身的 `onPaste`（`paste_only` / `isolated`）行为测试。
- 线索：`.scratch/repro_bug/repro_frontend_dom.py`（核实 `NativeSurfaceCanvas.tsx` 全文件 `0` 处调用 `navigator.clipboard.readText`，而 `ClipboardPermissionHint.tsx:29` 在 `state === "prompt"` 时恒渲染 `absolute bottom-md left-md` 浮层）。
- 处理：t127；resolution=transferred；reason=已核实范围并转交该 task
