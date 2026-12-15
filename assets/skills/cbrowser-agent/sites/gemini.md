# Google Gemini (`gemini` / `google_gemini`) 站内操作手册

> 站内命令统一走 `cbrowser-agent site gemini <action> --profile "<selector>"`。网络策略为 **`overseas_proxy`**（Profile 必须绑定有效代理，无代理 Profile 会被拦截并返回 `network_policy_mismatch`）。涉及发送文本、上传图片、AI 生图与删除对话的写操作必须显式携带 `--confirm`。

## 1. 核心子命令总览

|子命令|级别|说明|关键参数|
|---|---|---|---|
|`status`|`read`|检查 Google 登录态、订阅计划（如 Pro）、当前模式与活跃对话|—|
|`models`|`read`|打开模式选择器并枚举当前账号可用/锁定模式列表|—|
|`new-chat`|`read`|新建空白对话并可选切换模型模式或开启临时对话|`--mode` `--temp`|
|`chats`|`read`|列出侧边栏历史对话（支持自动滚动加载、`--query` 过滤与 `--limit`）|`--query` `--limit` `--include-all`|
|`select-chat`|`read`|按 `chat_id`、`/app/<id>` URL 或唯一标题打开已有对话并返回轮次摘要|`--chat`（必填）|
|`chat-status`|`read`|实时诊断对话四态：`idle` / `generating` / `completed` / `error`|`--chat`（可选，省略查当前页）|
|`send`|`write`|向当前/新/指定对话发送文本提示词（需 `--confirm`）|`--prompt` `--chat` `--mode` `--new-chat` `--no-wait` `--wait-timeout`|
|`reply`|`read`|读取当前或指定对话的指定轮次（默认最新一轮）文本、上传图与生图结果|`--chat` `--turn` / `--turn-index` `--all` / `--all-turns` `--wait`|
|`send-image`|`write`|上传 1 张或多张本地图片随消息发送，等缩略图预览就绪后提交（需 `--confirm`）|`--image`（可重复） `--prompt` `--chat` `--no-wait`|
|`create-image`|`write`|打开「+」工具菜单启用 `image_create` 生成图片（支持 `--ref-image` 图生图），并点击官方下载按钮拉取校验原图到 `--out`（需 `--confirm`）|`--prompt` `--out` `--ref-image` `--chat` `--mode` `--new-chat` `--wait-timeout`|
|`download-image`|`read`|对已生成图片单独补拉原图并写入 `--out`（绝不重复提交生图）|`--out` `--chat` `--turn` / `--turn-index` `--image-index`|
|`delete-chat`|`write`|删除当前或 `--chat` 指定的对话并确认清理（需 `--confirm`）|`--chat` `--wait-timeout`|

## 2. 推荐工作流

### 2.1 状态预检与模型选择

```bash
cbrowser-agent site gemini status --profile "<selector>"
cbrowser-agent site gemini models --profile "<selector>"
cbrowser-agent site gemini new-chat --profile "<selector>" --mode "更深入的分析"
```

- 锁定模型（例如需更高订阅等级）会返回可诊断错误 `mode_locked`，不会静默改用其他模式。

### 2.2 文本多轮对话与非阻塞轮询

```bash
# 同步发送并等待完成
cbrowser-agent site gemini send --profile "<selector>" --confirm --prompt "Summarize key points."

# 非阻塞派发 -> 观察 generating -> 等待完成后取回完整正文
cbrowser-agent site gemini send --profile "<selector>" --confirm --prompt "Long task..." --no-wait
cbrowser-agent site gemini chat-status --profile "<selector>"
cbrowser-agent site gemini reply --profile "<selector>" --wait --wait-timeout 120
```

- `send` 若因 `--wait-timeout` 过短超时，会明确返回 `submitted_outcome_unknown` 且**绝不自动重试提交**，避免重复计费或重复写入轮次；此时应使用 `chat-status` / `reply --wait` 检查或续等。

### 2.3 图片上传识别与 AI 生图取回

```bash
# 上传图片并提问（重复 --image 可传多张）
cbrowser-agent site gemini send-image --profile "<selector>" --confirm \
  --image ./chart.png --prompt "Extract all numeric metrics from this chart."

# 生成图片并保存到本地（通过官方下载按钮经 /exchange/downloads 拉取，绕开已 revoke 的 blob: URL）
cbrowser-agent site gemini create-image --profile "<selector>" --confirm \
  --prompt "Minimalist geometric fox icon, flat vector style" \
  --out ./artifacts/fox.jpg

# 若超时或需要补存历史轮次生图，只做只读下载补救：
cbrowser-agent site gemini download-image --profile "<selector>" --out ./artifacts/fox_rescue.jpg
```

## 3. 错误码与诊断契约

|错误码|含义|建议动作|
|---|---|---|
|`risk_blocked`|未登录 Google 或命中登录/同意墙|引导人工经 `collaboration_url` 完成后重跑|
|`mode_locked`|所选模式需更高套餐（带 `lock` 图标）|改用 `models` 列出的 `available: true` 模式|
|`ambiguous_chat`|标题命中多条历史对话|从 `details.matches` 选取准确 `chat_id` 再调用|
|`submitted_outcome_unknown`|提交已成功送达但等待响应超时|切勿重发；改用 `chat-status` 与 `reply --wait` 或 `download-image` 续接|
|`upload_failed`|图片上传预览超时或失败|检查本地图片体积、数量与配额提示|
|`safety_rejected` / `quota_exceeded`|Gemini 返回内容安全拒答或配额上限|调整提示词或检查账号配额|
|`download_failed`|下载产物未落地或非有效 PNG/JPEG/GIF/WebP 字节|查看目标会话生成图状态，必要时再跑 `download-image`|
