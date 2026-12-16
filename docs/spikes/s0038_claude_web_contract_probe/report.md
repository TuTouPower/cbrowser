---
slug: "claude_web_contract_probe"
created_at: "2026-12-17T05:14:22+08:00"
status: "completed"
sid: "s0038"
---

# Spike report: Claude Web 网页交互、上传、流式状态与 Files 下载契约探测

## 问题

在 `US-zkc`（`#84`）核实 Claude 网页（`https://claude.ai/`）模型与思考强度（`Effort`）切换及锁定判定、无痕对话、图片与普通文件统一上传、流式四态与 `stop` 中止、`rename`/`pin`/`delete` 会话管理，以及 `Files` 面板与生成文件/Artifacts 查看下载机制，将 `t0407` 中的 5 项 `UNVERIFIED-SPIKE` 逐条核实为确定结论。

## 成功判据

- 验证模型与 `Effort` 切换后 `model-selector-dropdown` 实际回显，以及锁定模型的区分特征；
- 拿到图片与非图片文件统一上传就绪判据、流式 `generating`/`completed`/`stopped`/`error` 状态机判据；
- 实测跑通 `rename-chat`、`pin-chat`/`unpin`、`delete-chat` 与 `Files` / Artifact 文件经 `/exchange/downloads` 下载拉取并清理临时会话。

## 尝试

- 通过 `ExecutorSession` 受控 CDP 会话与 `cbrowser-agent artifacts push` 在 `US-zkc`（Free 套餐）新建临时对话及无痕会话执行分步探测（实验脚本置于 `.scratch/s0038_probe/`，不动既有历史会话）：
    1. 模型/Effort 切换（`Haiku 5.5` + `Low`，测后还原 `Sonnet 5.5` + `Extra`）与锁定项 DOM 采样；
    2. 推送测试 PNG 与 `.txt` 至 `/exchange/uploads/` 后注入 `input[data-testid="file-upload"]` 并提交对话，按 ~300ms 间隔记录流式状态与 `TurnStatus` 时序；
    3. 对长回复触发 `chat-input-stop` 中止，并依次实测 `pin-session-trigger` / `Unpin`、`rename-session-trigger`、`delete-session-trigger`；
    4. 实测生成 `demo_dl.txt` 与内联卡片、`Files` 抽屉（`[data-chat-files-list]`）、侧边面板 `More options` → `Download as TXT` 及同源 `wiggle/list-files`、`wiggle/download-file`、`artifacts/.../versions` 接口。

## 证据

- **模型与思考强度**：切换 `Haiku 5.5` 后下拉按钮 `aria-label` 更新为 `"Model: Haiku 5.5 Medium"`，切 `Effort → Low` 后更新为 `"Model: Haiku 5.5 Low"`；可用模型为 `role="menuitemradio"`，付费锁定模型（`Opus` / `Fable`）为含 `Upgrade` 文案的 `role="menuitem"`。
- **统一上传**：向 `input[data-testid="file-upload"]` 传入双路径后，composer 渲染两个 `[data-testid="file-thumbnail"]`、`button[aria-label="Remove <filename>"]` 与图像 `img[src^="blob:"]`（`complete=true, naturalWidth=32`），Claude 在回复中准确读出 `.txt` 内容与 PNG 色彩分割。
- **流式与停止**：提交 0.18s 后路由跳转 `/chat/<uuid>`，`[data-testid="assistant-message"]` 置 `data-is-streaming="true"` 且挂载 `[data-testid="chat-input-stop"]`（`aria-label="Stop response"`）；t=5.81s 工具运行末期 Stop 钮短暂消失但 `data-is-streaming="true"` 且 `message-actions` 未挂载；t=6.12s 转 `data-is-streaming="false"` 且挂载 `[data-testid="message-actions"]`。在第二轮生成中点击 `chat-input-stop`，`assistant-message` 收敛为 `data-is-streaming="false"`、末行显示 `"You stopped Claude’s response"`、API `stop_reason` 为 `"user_canceled"`。
- **Pin / Rename / Delete**：Pin 后 API `is_starred` 为 `true` 且 `[data-testid="sidebar-pinned"]` 出现条目，菜单项文本翻转为 `Unpin`；Rename 触发页头 `input[data-testid="name-chat"]`（由于 `ExecutorSession.press_key` 不支持 `"Control+a"`，须 JS `el.focus(); el.select();` 配合 `Backspace` 清空再输入并回车），页面标题与顶栏即时同步；Delete 弹出 `[role="alertdialog"]`，点击 `Delete` 后跳转到 `/new` 且会话列表查询 `stillPresent=false`。
- **`Files` 与下载**：点击 `[data-testid="wiggle-controls-actions-toggle"]` 展开 `[role="region"][aria-label="Files"][data-chat-files-list]`；在侧边面板点击 `More options` → `Download as TXT` 触发 `GET /api/organizations/{org_id}/conversations/{chat_id}/wiggle/download-file?path=%2Fmnt%2Fuser-data%2Foutputs%2Fdemo_dl.txt` 并经 `blob:` `<a download>` 将 `demo_dl.txt` 写入 `/exchange/downloads`；同时确认 `GET /api/organizations/{org_id}/conversations/{chat_id}/wiggle/list-files`（200 JSON 含 `files` 与 `files_metadata`）、`wiggle/download-file`（200 `application/octet-stream` 返回 `PROBE_OK_2026`）与 `GET /api/organizations/{org_id}/artifacts/{chat_id}/versions`（200 JSON）可用。

## 结论

Claude 网页的全部目标能力均已具备确定性的 UI + 同源辅助接口路径，且已总结出关键陷阱（工具阶段 Stop 钮短暂消失须以 `data-is-streaming` 与 `message-actions` 兜底；`press_key` 不支持复合键；`wiggle` 端点路径为 `/conversations/` 而非 `/chat_conversations/`），可全面支撑 `t0407` 实现。

## 是否采纳

- 决定：是
- 理由：5 项未知契约全部在 `US-zkc` 实机实证闭环，可直接进入 `t0407` 编码与单测实施。
- 后续 task：t0407
- 无需后续理由：不适用

## 关联 findings

- d0067
