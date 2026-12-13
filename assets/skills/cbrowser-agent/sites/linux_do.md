# Linux.do（`linux.do`）

> **优先路径**：先用固化站点命令 `cbrowser-agent site linux_do <action> --profile <selector>`（`cbrowser-agent site schema linux_do` 查参数）；下文手工操作仅作兜底与排障参考。

面向 Discourse 社区搜索、读帖、获取 Markdown 原文以及发帖/回帖的 `cbrowser-agent` 实战指南。

> **网络要求**：需绑定海外代理（建议美国静态家宽）；严禁裸 HTTP 请求（会直接触发 Cloudflare 403/JS Challenge）。

## 1. Cloudflare 挑战等待与登录态（已实测验证）

1. **正确等待 CF 放行（必防上下文销毁坑）**：
    - 打开 `https://linux.do/` 时常先落入 Cloudflare `Just a moment...`，数秒后自动重定向回主站。
    - **必须用 `wait_for` 步骤排除 CF 标题**，禁止在 `extract` 内 `setTimeout` 硬等（页面自动跳转会销毁 `extract` 上下文并触发错误清理）：
        ```json
        {
          "action": "wait_for",
          "expression": "location.hostname.includes('linux.do') && document.readyState === 'complete' && !/just a moment|attention required/i.test(document.title)",
          "timeoutMs": 20000
        }
        ```
    - 若超时仍停留在人工勾选 Turnstile 界面，立即停止并交由用户在工作台通过。
2. **登录态验活**：
    - 同源请求 `GET /session/current.json`（Header `Accept: application/json`，`credentials: 'include'`），返回 200 且含 `current_user.{id, username, trust_level}` 即有效。
    - 若需自动登录，联动 `oms` 的 `bitwarden-vault`（条目 `LINUX DO`），遇邮箱验证或 Turnstile 时分别联动 `kkmail-skill` / 工作台人机协同。
3. **风控与限流红线**：
    - 所有接口返回前先检查 `content-type` 是否为 JSON（防登录墙/CF HTML 导致 `JSON.parse` 报错）。
    - **遇 HTTP 429 立即熔断冷却**，绝不盲目重试；分类与标签数据建议按需缓存减少请求频率。

## 2. 搜索与信息获取（Discourse JSON API，均已实测 200）

在已通过 CF 的 `linux.do` 页面内直接同源 `fetch(path, {credentials: 'include', headers: {Accept: 'application/json'}})`：

- **站内搜索**：`GET /search.json?q=<query>`（返回 `topics[]`、`posts[]`，支持 Discourse 语法如 `in:title`、`#category`、`@username`、`order:latest`）。
- **话题流**：
    - 最新：`GET /latest.json?per_page=30`
    - 热门：`GET /hot.json`
    - 排行榜：`GET /top.json?period=daily|weekly|monthly|quarterly|yearly|all`
- **分类与标签**：
    - 分类列表：`GET /categories.json`（子分类 `?parent_category_id=<id>`）
    - 标签列表：`GET /tags.json`
    - 分类/标签过滤：`/c/{slug}/{id}.json`、`/tag/{slug}/{id}.json`（hot/top 视图后缀改为 `/l/hot.json`）。
- **帖子详情与 Markdown 原文**：
    - 帖子与楼层回复：`GET /t/{topic_id}.json`（取 `post_stream.posts[].cooked`；长帖后续楼层可用 `/t/{topic_id}/posts.json?post_ids[]=...`）。
    - **获取原始 Markdown**：`GET /t/{topic_id}.json?include_raw=true`（读 `post_number === 1` 的 `raw` 字段，缺失则由 `cooked` HTML 转换）。
- **用户发帖与回帖**：
    - 发帖：`/topics/created-by/{username}.json`
    - 回帖：`/user_actions.json?username={username}&filter=5&offset=0&limit=20`

## 3. 发布主题与回复（发帖 / 回帖）

Discourse 支持两种安全写通道（均须仅在用户明确授权时提交）：

- **方式 A（页面 UI / CDP，推荐默认）**：
    - 发新帖：在首页用 `snapshot` 定位并点击 `#create-topic`（「+ 新建话题」），分别在标题框、分类/标签选择器、Markdown 编辑器（`textarea.d-editor-input`）使用 CDP `input` 填入内容，停留在草稿态供核对或获授权后提交。
    - 回帖：打开 `/t/{topic_id}`，点击底部或指定楼层的「回复」按钮展开 `textarea.d-editor-input` 填入内容后提交。
- **方式 B（同源 CSRF POST API）**：
    - 从当前页面读取 CSRF Token：`document.querySelector('meta[name="csrf-token"]')?.content`（或 `GET /session/csrf.json`）。
    - 统一请求头：`Content-Type: application/json`、`X-CSRF-Token: <token>`、`X-Requested-With: XMLHttpRequest`。
    - **发新帖**：`POST /posts.json`，body `{title, raw, category: <category_id>, tags: [...]}`。
    - **回帖**：`POST /posts.json`，body `{topic_id, raw, reply_to_post_number?}`。
    - 禁止短时间连续发帖或刷回复，避免触发社区反垃圾或 429 封禁。
