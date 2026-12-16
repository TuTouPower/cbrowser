# Task spec

## 背景

- 来源：用户提出（对齐 `t0402` `gemini` 站点适配器的能力与 CLI 体验）
- 内容：新增面向 Claude 网页（`https://claude.ai/`）的内置站点适配器（`claude`，别名 `claude_ai` / `anthropic_claude`，`network_policy="overseas_proxy"`），将 Claude 网页常用操作沉淀为 `cbrowser-agent site claude` 结构化子命令与站点使用手册，与 `gemini` 适配器基本对齐。
    - **对齐与范围**：
        - **状态与模型/思考强度**：`status`（登录态、套餐级别、当前模型、思考强度 Effort、活跃对话 URL/`chat_id` 与状态）、`models`（枚举全部模型及可用/锁定状态，以及 `Effort` 思考强度档位 `Low`/`Medium`/`High`/`Extra`/`Max`）。对 Free 等套餐下需升级解锁的付费模型（如 `Opus` / `Fable`），识别锁定状态并返回可诊断错误（如 `mode_locked`）即可。
        - **会话管理与多标签并发**：支持 `concurrent_sessions` 多标签并发控制（`tabs`、`close-tab`、`--target`、`--new-tab`）；`new-chat`（支持切换 `--model` / `--effort` 或兼容 `--mode`，并支持 `--incognito` 无痕对话对应 Gemini `--temp`）、`chats`（枚举历史/置顶会话，支持 `--query` / `--limit`）、`select-chat`（按 `chat_id`、URL 或唯一标题定位聚焦并复用已开标签，未命中报 `target_not_found`、重名报 `ambiguous_chat`）、`rename-chat`（重命名会话，需 `--confirm`）、`pin-chat`（置顶/取消置顶会话，需 `--confirm`）、`delete-chat`（删除会话并核验移除，需 `--confirm`）。
        - **消息发送、停止与读取**：`chat-status`（四态诊断 `idle` / `generating` / `completed` / `error`）、`send`（支持纯文本或附带文件/图片、切换模型与 Effort、`--no-wait` 非阻塞提交及超时报 `submitted_outcome_unknown` 不重试，需 `--confirm`）、`stop`（停止正在生成的回复，需 `--confirm`）、`reply`（获取最新或指定轮次 / 全轮次对话回复、附件摘要与思考过程内容，返回结构按最佳实践自定）。
        - **发图片与传文件**：对齐 Gemini 的 `send-image` 并补齐通用文件上传 `send-file`（支持图片及文档、代码、压缩包等任意文件），均经 `cbrowser-agent` 现有 `/exchange` 文件桥（`artifacts push` → 容器内 `/exchange/uploads/...` → `set_input_files`）注入页面统一文件输入控件 `input[data-testid="file-upload"]`，确认附件上传/预览就绪后再发送，具体 CLI 参数形态在立项设计时统一梳理。
        - **会话 `Files`（生成文件 / Artifacts）查看与下载**：支持 `Files` 面板与 `Your artifacts` 能力——列出当前/指定会话中的关联与生成文件/Artifacts（如 `files` / `artifacts`），并支持将产出文件或 Artifact 拉取保存至宿主机本地（经 `/exchange/downloads` 取回，参数设计与错误校验参考 `t0402`）。
    - **明确不做（非范围）**：
        - 不实现 AI 生图能力（Claude 网页无文生图工具）。
        - 不实现 `Project` 管理或会话绑定项目功能。
        - 不修改或暴露 `Web search` / `Memory` 开关参数（维持网站默认配置即可）。
    - **实测环境与 `US-zkc` 只读初探基线（2026-12-17）**：
        - 后续进入立项实施阶段时，使用指定测试环境 `US-zkc`（`#84`，Free 套餐，已登录 `claude.ai`）完成端到端写操作实测（允许用无痕或新建测试会话执行发消息/传图传文件/停止/重命名/置顶/文件下载/删会话，测完清理测试会话，不改动既有历史对话）；付费模型仅验证锁定报错诊断。
        - 只读初探已核实的页面结构（供立项前 spike 进一步补全发送/上传/停止/下载细节）：
            - 路由：`/new`、`/new?incognito=true`、`/chat/<uuid>`、`/chats`。
            - 关键选择器：`[data-testid="model-selector-dropdown"]`（可用模型为 `role="menuitemradio"`，锁定模型为带 `Upgrade` 文案的 `role="menuitem"`；`Effort` 为其子菜单，含 `Low`/`Medium`/`High`/`Extra`/`Max`）、`input[data-testid="file-upload"]`（`multiple=true` 统一接收图片与文件）、`[data-testid="chat-input"]`、`[data-testid="chat-input-send"]`、`[data-testid="chat-title-menu"]`（含 `pin-session-trigger` / `rename-session-trigger` / `delete-session-trigger`）、`[data-testid="wiggle-controls-actions-toggle"]`（`Files` 面板开关）、`[data-testid="transcript-row"]` / `[data-testid="user-message"]` / `[data-testid="assistant-message"]`（含 `data-is-streaming` 属性）/ `[data-testid="TurnStatus"]` / `[data-testid="message-actions"]` / `[data-testid="failed-send-status-region"]`。
            - 同源只读辅助接口：`/api/organizations`、`/api/organizations/{org_id}/chat_conversations`、`/api/organizations/{org_id}/chat_conversations/{chat_id}?tree=True&rendering_mode=messages`、`/api/organizations/{org_id}/usage`、`/api/account`。
        - 文档与代码约束：生产源码、单元测试与 Skill 文档内严禁硬编码测试环境名称、个人账号或个人对话标题。
