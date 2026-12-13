# V2EX（`v2ex.com`）

> **优先路径**：先用固化站点命令 `cbrowser-agent site v2ex <action> --profile <selector>`（`cbrowser-agent site schema v2ex` 查参数）；下文手工操作仅作兜底与排障参考。

面向主题/节点/回复获取、搜索策略以及依赖一次性 `once` Token 的发帖/回帖/签到的 `cbrowser-agent` 实战指南。

> **网络与风控注意**：需海外代理访问；部分代理 IP（如实测美国节点）打开 `www.v2ex.com` 可能触发需要人工勾选的 **Cloudflare Turnstile**（超过 20 秒仍停留在 `Just a moment...`）。**一旦超时或出现 CF 人机验证，立即熔断交由用户在工作台 `http://127.0.0.1:56661/session/<profile_id>` 手动通过，严禁反复刷新硬撞。**

## 1. Cloudflare 等待与登录态

- **CF 挑战检测**：
    ```json
    {
      "action": "wait_for",
      "expression": "location.hostname.includes('v2ex.com') && document.readyState === 'complete' && !/just a moment|attention required/i.test(document.title)",
      "timeoutMs": 20000
    }
    ```
- **登录态判定**：
    - Cookie 存在 httpOnly 的 `A2`。
    - DOM 核验：存在 `#Top a[href^="/member/"]`（提取当前用户名）；未登录时顶栏仅显示「登录 / 注册」。
- **自动登录（联动 `oms`）**：
    - 登录页：`https://www.v2ex.com/signin`。
    - **重要特征**：V2EX 登录页表单 `name` 为动态随机哈希（防脚本硬编码字段名），且通常附带**图形验证码**（`/_captcha?once=...`）与隐藏 `once` 字段。
    - 使用 `snapshot` 按输入框类型/占位符定位用户名、密码（凭据经 `bitwarden-vault` 条目 `v2ex.com` 管道注入），**遇到图形验证码或 2FA 必须停手交用户在工作台完成验证**（勿尝试自动破解图形码）。

## 2. 信息获取与搜索策略

### 2.1 官方公开 JSON API（无需复杂签名，列表类单次上限 20 条）

在已通过 CF 的 `v2ex.com` 页内同源 `fetch`（若代理未被 CF 拦截，公开 API 响应极快）：

- **热门主题**：`GET /api/topics/hot.json`
- **最新主题**：`GET /api/topics/latest.json`
- **全部节点**：`GET /api/nodes/all.json`
- **主题查询**：`GET /api/topics/show.json`
    - 按节点：`?node_name=<node>`
    - 单主题详情：`?id=<topic_id>`
    - 指定用户发帖：`?username=<username>`
- **主题回复**：`GET /api/replies/show.json?topic_id=<topic_id>`
- **用户信息**：`GET /api/members/show.json?username=<username>`

### 2.2 站内搜索说明（重要边界）

- V2EX **无官方站内全文搜索 JSON API**（页面顶栏搜索框本质重定向至外部搜索引擎）。
- 检索 V2EX 历史帖子优先使用联网检索工具（`search-and-fetch`）配合 `site:v2ex.com/t <关键词>` 获取帖子 URL 与 ID，再用 `cbrowser-agent` 打开 `/t/<id>` 或调 `/api/topics/show.json?id=<id>` 读取完整正文与全部楼层回复。

### 2.3 需登录的 DOM 数据提取

- **首页个人概览（`/`）**：
    - 铜币余额：`a.balance_area` 纯文本子节点
    - 未读提醒：`a[href="/notifications"]`（正则 `(\d+)\s*未读提醒`）
    - 每日签到入口：`a[href^="/mission/daily"]`
- **提醒列表（`/notifications`）**：条目 `#Main .box .cell[id^="n_"]`，时间 `.snow`，内容 `.payload`。

## 3. 写操作与一次性 `once` Token 机制（发帖 / 回帖 / 签到）

V2EX 所有写操作均强依赖页面动态生成的**一次性防 CSRF `once` Token**，每次读取仅有效一次且用后即废：

- **最稳方案**：直接在对应页面通过 `snapshot` + 真实 CDP `input` / `click` 填表提交，浏览器会自动携带最新隐藏域 `input[name="once"]`。
- **关键路由与元素**：
    - **发新主题**：`https://www.v2ex.com/write`（或指定节点 `https://www.v2ex.com/new/<node_name>`）。表单包含标题输入框、正文 Markdown 框、节点选择框与隐藏 `input[name="once"]`。先填草稿态，仅用户明确授权时点击发布。
    - **回复主题**：打开 `https://www.v2ex.com/t/<topic_id>`，定位底部回复框 `textarea#reply_content`（或页面回复文本框），CDP `input` 写入回复，获授权后点击「回复」提交；提交后复检末楼是否出现新回复。
    - **每日签到**：打开 `/mission/daily`，寻找 `value` 含「领取」的 `input.super.normal.button` 点击（或从 `onclick` 提取 `once=(\d+)` 导航 `/mission/daily/redeem?once=<once>`），复核按钮消失即完成。
