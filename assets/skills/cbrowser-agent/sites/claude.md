# Claude Web (`claude` / `claude_ai` / `anthropic_claude`) 站内操作手册

> 站内命令统一走 `cbrowser-agent site claude <action> --profile "<selector>"`。网络策略为 **`overseas_proxy`**（Profile 必须绑定有效代理，无代理 Profile 会被拦截并返回 `network_policy_mismatch`）。涉及发送消息、上传图片/文件、停止生成、重命名/置顶/删除对话的写操作必须显式携带 `--confirm`。

## 1. 核心子命令总览

|子命令|级别|说明|关键参数|
|---|---|---|---|
|`status`|`read`|检查 Claude 登录态、账号与套餐级别、当前模型、当前思考强度（Effort）与活跃对话|`--target`|
|`models`|`read`|打开模型菜单（含 `More models` 与 `Effort` 子菜单），枚举可用/锁定模型与思考强度档位|`--target`|
|`tabs`|`read`|列出当前浏览器全部标签页及其 Claude 会话运行态（用于多标签并发追踪）|`--inspect`|
|`close-tab`|`read`|安全关闭一个由 agent 创建的标签页（保护用户原标签与最后一个标签）|`--target` / `--chat`|
|`new-chat`|`read`|新建空白对话并可选切换模型/思考强度、独立标签页或开启无痕对话|`--model` `--effort` `--mode` `--incognito` `--new-tab` `--target`|
|`chats`|`read`|列出历史与置顶会话（支持 `--query` 过滤、`--limit` 与 `--include-all`）|`--query` `--limit` `--include-all`|
|`select-chat`|`read`|按 `chat_id`、`/chat/<uuid>` URL 或唯一标题聚焦/打开已有对话并返回轮次摘要|`--chat`（必填） `--new-tab` `--target`|
|`rename-chat`|`write`|重命名当前或 `--chat` 指定会话并校验标题同步（需 `--confirm`）|`--title`（必填） `--chat` `--target`|
|`pin-chat`|`write`|置顶或取消置顶当前或 `--chat` 指定会话（需 `--confirm`）|`--chat` `--unpin` `--target`|
|`delete-chat`|`write`|删除当前或 `--chat` 指定会话并确认移除（需 `--confirm`）|`--chat` `--target` `--wait-timeout`|
|`chat-status`|`read`|实时诊断对话四态：`idle` / `generating` / `completed` / `error`|`--chat` `--new-tab` `--target`|
|`send`|`write`|发送文本消息（可选附带 `--image`/`--file`、切换模型/Effort、`--no-wait`；需 `--confirm`）|`--prompt` `--image` `--file` `--chat` `--model` `--effort` `--mode` `--new-chat` `--incognito` `--new-tab` `--target` `--no-wait` `--wait-timeout`|
|`stop`|`write`|中止当前或 `--chat` 对话正在进行中的流式生成（需 `--confirm`）|`--chat` `--target` `--wait-timeout`|
|`reply`|`read`|读取当前或指定对话/标签页的答复正文、思考摘要、附件与产物列表（可选 `--wait`）|`--chat` `--target` `--turn` / `--turn-index` `--all` / `--all-turns` `--wait`|
|`send-image`|`write`|上传 1 张或多张本地图片随可选 `--prompt` 发送，等缩略图与进度就绪后提交（需 `--confirm`）|`--image`（可重复） `--prompt` `--chat` `--model` `--effort` `--new-chat` `--incognito` `--new-tab` `--target` `--no-wait`|
|`send-file`|`write`|上传 1 个或多个任意类型本地文件（文档/代码/压缩包/图片等）随可选 `--prompt` 发送（需 `--confirm`）|`--file`（可重复） `--prompt` `--chat` `--model` `--effort` `--new-chat` `--incognito` `--new-tab` `--target` `--no-wait`|
|`files`|`read`|列出当前或 `--chat` 会话的 `Files` 面板与 Artifacts 文件清单|`--chat` `--new-tab` `--target`|
|`download-file`|`read`|将当前或 `--chat` 会话中的产出文件或 Artifact 拉取保存至 `--out`|`--out`（必填） `--file` / `--name` `--index` `--chat` `--target` `--wait-timeout`|

## 2. 推荐工作流

### 2.1 状态检查、模型与思考强度（`Effort`）选择

```bash
cbrowser-agent site claude status --profile "<selector>"
cbrowser-agent site claude models --profile "<selector>"
# 独立传 --model 与 --effort（如 Low / Medium / High / Extra / Max）
cbrowser-agent site claude new-chat --profile "<selector>" --model "Haiku 5.5" --effort Low
# 也兼容 --mode 复合写法（如 "Sonnet 5.5 High"），或开启无痕会话 --incognito
cbrowser-agent site claude new-chat --profile "<selector>" --incognito --mode "Sonnet 5.5 High"
```

- 需升级解锁的付费模型（如带 `Upgrade` 标记的 `Opus` / `Fable`）会直接返回可诊断错误 `mode_locked`，不会误点升级跳转页。

### 2.2 多标签并发与会话生命周期管理

- `claude` 适配器声明 `concurrent_sessions: true`，支持多标签并发问答与状态轮询：以 `--new-chat --new-tab --no-wait` 并行派发多个请求，通过返回的 `target_id` 结合 `tabs` / `reply --target <tid> --wait` 并行回收结果，完成后用 `close-tab --target <tid>` 释放新建标签页。

```bash
cbrowser-agent site claude chats --profile "<selector>" --limit 20
cbrowser-agent site claude select-chat --profile "<selector>" --chat "<uuid-or-unique-title>"
cbrowser-agent site claude rename-chat --profile "<selector>" --confirm --title "API Review"
cbrowser-agent site claude pin-chat --profile "<selector>" --confirm
cbrowser-agent site claude pin-chat --profile "<selector>" --confirm --unpin
cbrowser-agent site claude delete-chat --profile "<selector>" --confirm --chat "<uuid>"
```

### 2.3 发消息、非阻塞轮询、停止生成与读回复

```bash
# 非阻塞发送 -> 观察 generating -> 等待完成或按需 stop
cbrowser-agent site claude send --profile "<selector>" --confirm --prompt "Draft an RFC..." --no-wait
cbrowser-agent site claude chat-status --profile "<selector>"
cbrowser-agent site claude stop --profile "<selector>" --confirm
cbrowser-agent site claude reply --profile "<selector>" --wait --wait-timeout 120
```

- `send` 提交后若因 `--wait-timeout` 过短超时，明确返回 `submitted_outcome_unknown` 且**绝不自动重试**；改用 `chat-status` / `reply --wait` 续接。
- `reply` 将最终答复（`reply`）与工具/思考过程摘要（`thinking`、`turn_statuses`）分离返回，避免状态条混入正文。

### 2.4 发图片、传文件与 `Files` 面板产物下载

```bash
# 上传图片并提问
cbrowser-agent site claude send-image --profile "<selector>" --confirm \
  --image ./diagram.png --prompt "Summarize this diagram."

# 上传任意本地文件（代码/日志/压缩包/PDF 等）并提问
cbrowser-agent site claude send-file --profile "<selector>" --confirm \
  --file ./notes.txt --file ./archive.zip --prompt "Inspect both attachments."

# 列出会话 Files 与 Artifacts，并下载指定产物到本地
cbrowser-agent site claude files --profile "<selector>" --chat "<uuid>"
cbrowser-agent site claude download-file --profile "<selector>" --chat "<uuid>" --file "report.md" --out ./artifacts/report.md
```

## 3. 错误码与诊断契约

|错误码|含义|建议动作|
|---|---|---|
|`risk_blocked`|未登录 Claude 或命中 Cloudflare/人机墙|经 `collaboration_url` 完成人工登录/验证后重跑|
|`mode_locked`|所选模型或档位需更高订阅计划|改用 `models` 列出的 `available: true` 模型|
|`ambiguous_chat`|标题命中多条历史会话|改用 `details.matches` 中的准确 `chat_id`|
|`submitted_outcome_unknown`|提交已送达但等待响应超时|切勿自动重发；改用 `chat-status` 与 `reply --wait` 续接|
|`upload_failed`|图片或文件上传就绪超时/失败|检查文件非空、体积上限与图片格式|
|`quota_exceeded` / `safety_rejected`|命中 Claude 消息配额上限或使用政策拒答|检查账号额度或调整提示词|
|`generation_failed`|流式生成异常中断或返回错误横幅|用 `chat-status` / `reply` 查看详情后决定是否重开对话|
|`tab_protected`|`close-tab` 命中受保护的用户原标签或末标签|仅关闭由 agent 新建的额外标签页（先用 `tabs` 核对）|
|`download_failed`|文件或 Artifact 下载未落地或为空|先用 `files` 核对文件名/索引与路径后再重试 `download-file`|
