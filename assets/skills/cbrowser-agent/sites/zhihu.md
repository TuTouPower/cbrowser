# 知乎（`zhihu.com` / `zhuanlan.zhihu.com`）

> **优先路径**：先用固化站点命令 `cbrowser-agent site zhihu <action> --profile <selector>`（`cbrowser-agent site schema zhihu` 查参数）；下文手工操作仅作兜底与排障参考。

面向搜索、热榜/问题/回答/文章/评论抓取，以及发布回答、评论与专栏文章的 `cbrowser-agent` 实战指南。

## 1. 登录态与核心踩坑红线

- **登录态判定**：
    - Cookie 含 `z_c0` 与 `_xsrf`。
    - 同源验活：`GET https://www.zhihu.com/api/v4/me?include=url_token` 返回 HTTP 200 且含有效 `id` / `url_token`（已实测验证）。
- **三大关键坑点（必防）**：
    1. **64 位长整数 ID 精度丢失（实测必踩坑）**：知乎新问题 ID 与回答 ID 均为 19 位长整数（超出 JS `Number.MAX_SAFE_INTEGER` 16 位上限），直接 `res.json()` 会把末尾数位四舍五入截断，导致后续按 ID 查回答/评论报 404。**必须在 `JSON.parse` 前先用正则把 16 位以上整数 ID 转为字符串**：
        ```js
        const text = await res.text();
        const safeData = JSON.parse(text.replace(/("id"\s*:\s*)(\d{16,})/g, '$1"$2"'));
        ```
    2. **分页 `paging.next` 跨域 CORS 坑**：接口返回的 `paging.next` 常指向 `https://api.zhihu.com/...`，在 `www.zhihu.com` 页面内直接 `fetch` 会跨域失败，必须把前缀替换为 `https://www.zhihu.com/api/v4/...`。
    3. **风控码与签名端点**：
        - 错误码 `40362` 为知乎异常请求风控，遇到立即停止并交真人处理；`40353` / `need_login: true` 为登录失效。
        - 裸调 `GET /api/v4/questions/{qid}` 在无 `x-zse-96` 签名时会返回 403（实测复现），读取问题元信息请改用 `/api/v4/questions/{qid}/feeds`（返回 200）或打开问题页读 DOM / `#js-initialData`。

## 2. 搜索与信息获取（均已实测 200 通过）

所有读接口均先打开 `https://www.zhihu.com/` 建立同源上下文后，在 `extract` 内 `fetch(..., {credentials: 'include'})`：

- **站内搜索**：
    - `GET /api/v4/search_v3?t=general&q=<keyword>&offset=0&limit=20`
    - 过滤 `item.type === "search_result"`（自动跳过 `ai_zhida` 等穿插卡片），支持 `object.type`：`answer` / `article` / `question`。
- **热榜与首页推荐**：
    - 热榜：`GET /api/v3/feed/topstory/hot-lists/total?limit=50`
    - 推荐流：`GET /api/v3/feed/topstory/recommend?limit=10&desktop=true`
- **问题下的回答列表**：
    - `GET /api/v4/questions/{qid}/feeds?limit=20&offset=0&order=default&include=data[*].content,voteup_count,comment_count`（实测 200，`qid` 务必为未截断字符串）。
- **回答评论与楼中楼（Comment v5）**：
    - 根评论：`GET /api/v4/comment_v5/answers/{aid}/root_comment?order_by=score&limit=20&offset=`（`order_by` 可选 `score` / `ts`）
    - 楼中楼：`GET /api/v4/comment_v5/comment/{rootId}/child_comment?limit=20&offset=0`（仅 `child_comment_count > 0` 时调用）
- **单回答与专栏文章**：
    - 单回答：先导航 `https://www.zhihu.com/answer/{aid}` 预热上下文，再调 `/api/v4/answers/{aid}?include=content,voteup_count,comment_count,author,question`。
    - 专栏文章（`https://zhuanlan.zhihu.com/p/{id}`）：直接读 DOM（标题 `.Post-Title, h1.ContentItem-title`、作者 `.AuthorInfo-name`、正文 `.Post-RichTextContainer, .RichText`）；图片懒加载属性优先级 `data-original > data-actualsrc > data-src > src`，下载图片需带 `Referer: https://zhuanlan.zhihu.com/`。
- **用户主页内容**：`/api/v4/members/{slug}`、`/api/v4/members/{slug}/{answers|articles|pins}`。

## 3. 发布信息（写文章 / 写回答 / 发评论 / 发想法）

写操作遵循**先预热目标页 -> 填草稿 -> 经用户确认再提交**原则：

- **写专栏文章（已实测编辑页）**：
    - 导航至 `https://zhuanlan.zhihu.com/write`。
    - 标题输入框：`textarea[placeholder*="标题"], .WriteIndex-titleInput textarea`。
    - 正文富文本编辑器：`.public-DraftEditor-content, [contenteditable="true"]`。
    - 均通过 `snapshot` + CDP `click` + `input` 填入内容（系统自动存草稿），仅获明确授权时点击「发布」按钮。
- **写回答**：
    - **推荐 UI/CDP**：打开目标问题页 `https://www.zhihu.com/question/{qid}` -> 点击「写回答」展开编辑器 -> CDP `input` 填入正文 -> 确认后发布。
    - **同源 API 参考**：在目标问题页上下文 `POST /api/v4/questions/{qid}/answers`（`Content-Type: application/json`，body `{content, reshipment_settings: "disallowed"}`）。
- **发评论**：
    - 在对应回答/文章页同源 `POST /api/v4/{answers|articles}/{id}/comments`（body `{content}`），或直接在评论输入框用 CDP `input` + 提交。
- **发想法**：在首页右侧创作入口点击「发想法」弹窗，通过 CDP `input` 填文案（如需配图先 `artifacts push` 再 `set_input_files`），确认后再提交。
