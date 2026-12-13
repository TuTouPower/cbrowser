# 推特 / X（`x.com`）

> **优先路径**：先用固化站点命令 `cbrowser-agent site twitter <action> --profile <selector>`（`cbrowser-agent site schema twitter` 查参数）；下文手工操作仅作兜底与排障参考。

面向搜索用户、搜索推文、发布/回复推文以及**下载推文内最高画质视频与原图**的 `cbrowser-agent` 实战指南。

> **网络要求**：需绑定海外（建议美国静态家宽）代理的 Profile 访问。

## 1. 登录态、GraphQL 鉴权与风控红线

- **登录态判定**：
    - `x.com` 同源 Cookie 存在 `ct0`（CSRF token）与 `twid`（URL 解码后匹配 `^u=(\d{1,20})$`）；httpOnly 的 `auth_token` 随浏览器自动携带。
    - 若需精确确认当前登录账号，优先用 `twid` 调 `UserByRestId`，避免信任可能滞后的侧边栏链接。
- **风控熔断信号**：
    - URL 或标题命中 `account/access`、`arkose`、`challenge`、`suspicious`、`locked`、`suspended`，或接口返回 HTTP 429 限流。
    - 命中后立即暂停操作并通知用户在工作台人工处理；分页拉取建议间隔 >= 2 秒。
- **同源 GraphQL 通用请求头**（在已打开 `x.com` 的页内 `fetch(..., {credentials: 'include'})`）：
    - `Authorization: Bearer AAAAAAAAAAAAAAAAAAAAANRILgAAAAAAnNwIzUejRCOuH5E6I8xnZz4puTs=1Zv7ttfk8LF81IUq16cHjhLTvJu4FA33AGWWjCpTnA`
    - `x-csrf-token: <document.cookie 中的 ct0>`
    - `x-twitter-auth-type: OAuth2Session`
    - `x-twitter-active-user: yes`
- **动态提取永不过期的 `queryId`（已实测验证）**：
    - X 会定期轮换 GraphQL `queryId`，严禁硬编码写死。
    - 在 `x.com` 页面内扫描已加载的 `<script src>` 中匹配 `client-web/main.` 或 `abs.twimg.com` 的主 bundle，用紧邻正则实时抽取目标操作的 `queryId`：
        ```js
        const m = bundleText.match(/queryId:"([A-Za-z0-9_-]+)"[^}]{0,300}operationName:"TweetDetail"/);
        const queryId = m?.[1];
        ```
    - 同一套方法适用于 `TweetDetail`、`UserByScreenName`、`UserByRestId`、`SearchTimeline`、`UserTweets`、`UserMedia`。

## 2. 搜索用户与搜索推文（已实测验证）

### 2.1 搜索用户

- **网页直达搜索（推荐，已实测直接出 20+ 结果）**：
    - 导航至 `https://x.com/search?q=<keyword>&src=typed_query&f=user`。
    - 选取 `[data-testid="UserCell"]` 提取昵称、`@handle`、简介、关注状态与主页链接。
- **按精确 Handle 查用户详情（GraphQL）**：
    - `GET /i/api/graphql/{qid}/UserByScreenName?variables={"screen_name":"<handle>","withSafetyModeUserFields":true}&features=...`
    - 兼容新旧双 Schema：`user.core.{screen_name,name}` + `user.avatar.image_url` 与 `user.legacy.*` 并存；头像高清化可将 `_normal` 替换为 `_400x400`。

### 2.2 搜索推文与读取对话

- **网页搜索路由**：
    - 综合热门：`https://x.com/search?q=<query>&src=typed_query`
    - 最新推文：`https://x.com/search?q=<query>&src=typed_query&f=live`
    - 仅图片 / 视频：`&f=image` / `&f=video`
    - 支持高级内联运算符：`from:<handle>`、`filter:images`、`filter:videos`、`filter:media`、`-filter:replies`、`-filter:retweets`、`min_faves:100`、`since:YYYY-MM-DD`。
    - DOM 提取：`article[data-testid="tweet"]` 内 `[data-testid="tweetText"]`（正文）、`a[href*="/status/"]`（精确匹配 `/^\/(?:[^/]+|i)\/status\/(\d+)\/?$/` 防前缀误判）。
- **GraphQL 搜索与用户推文**：
    - `POST /i/api/graphql/{qid}/SearchTimeline`（`product: "Top" | "Latest" | "Photos" | "Videos"`）
    - `GET /i/api/graphql/{qid}/UserTweets`（过滤 `TimelinePinEntry`，记录游标 `cursorType: "Bottom"` 防循环）
    - 响应解包注意：遇到 `TweetWithVisibilityResults` 须取 `r.tweet || r`；长推正文优先取 `note_tweet.note_tweet_results.result.text || legacy.full_text`。

## 3. 下载推文内的视频与图片（已实测验证）

### 3.1 提取最高画质视频 MP4 与无损原图 URL（推荐 GraphQL `TweetDetail`）

1. 在 `x.com` 页面内按第 1 节方法动态抠取 `TweetDetail` 的 `queryId`。
2. 请求 `GET /i/api/graphql/{qid}/TweetDetail?variables={"focalTweetId":"<tweetId>",...}&features={...}`（`features` 须包含 `view_counts_everywhere_api_enabled: true` 等必备开关，缺失会导致 400）。
3. 从响应的 `legacy.extended_entities.media || legacy.entities.media`（转发推文则顺查 `legacy.retweeted_status_result`）提取媒体：
    - **视频 / GIF（重要坑点）**：`video_info.variants` **按码率升序排列**，第一条往往只是低分辨率（如 `320x482`）。必须过滤 `content_type === "video/mp4"` 后遍历取 `Number(v.bitrate)` **最大值**（或最高分辨率，如 `720x1088` / `1080p` 的 `https://video.twimg.com/...mp4` 直链）。
    - **图片原图**：读取 `media_url_https`（如 `https://pbs.twimg.com/media/XXXX.jpg`），拼接 `?name=orig`（或把 URL 查询参数 `name=small|medium|large` 替换为 `name=orig`）即获得无压缩原图。

### 3.2 DOM 兜底与落地下载方式

- **DOM 兜底**：
    - 图片：定位目标 `<article>` 内 `img[src*="pbs.twimg.com/media"]`，将 `name=\w+` 替换为 `name=orig`。
    - 视频：若页面 `<video>` 仅返回 `blob:` 且 GraphQL 暂不可用，可交由宿主机 `yt-dlp` 兜底。
- **落地到宿主机（两种通道）**：
    - **通道 A（推荐，直链免 Cookies）**：`video.twimg.com/*.mp4` 与 `pbs.twimg.com/media/*?name=orig` 均为公开 CDN 直链，在宿主机直接 `curl -fSL`（经本机代理）保存至目标目录，速度最快且不打扰沙箱。
    - **通道 B（沙箱内触发下载 + `artifacts pull`）**：在页面 `extract` 内 `fetch(url)` 转 `Blob` 后用临时 `<a download="tweet_media.mp4">` 触发浏览器下载至 `/exchange/downloads/`，再用 `cbrowser-agent artifacts pull <profile> <filename> --out <host_path>` 拉回宿主机。

## 4. 发布推文与回复（受控 UI / CDP 流程）

写操作严禁手拼 GraphQL 写接口，统一走官方页面 + 真实 CDP 原语：

- **路由**：发新推 `https://x.com/compose/post`；回复指定推文 `https://x.com/compose/post?in_reply_to=<tweetId>`（若卡在加载态，改打开原推文页点 `[data-testid="reply"]`）。
- **步骤与关键避坑**：
    1. **带图/视频必须先上传附件再填文案**（否则 Draft.js 重渲染会清空已填正文）：先 `cbrowser-agent artifacts push <profile> <file>`，再对 `input[type="file"][data-testid="fileInput"]` 执行 `set_input_files`（图片最多 4 张），轮询等待 `[data-testid="attachments"] img, video` 预览就绪。
    2. **填文案**：`snapshot` 定位 `[data-testid="tweetTextarea_0"]`，使用 CDP `click` + `input` 填入正文，并核对 `innerText` 与预期一致。
    3. **提交与防重复（仅在用户明确授权时点击）**：等待 `[data-testid="tweetButton"], [data-testid="tweetButtonInline"]` 可用（`!disabled && aria-disabled !== "true"`）后单次 CDP `click`。
    4. **后置核验**：不要仅凭输入框消失判定成功；点击前记录已有 `[role="alert"], [data-testid="toast"]`，点击后轮询新 toast（先检错误文案，再提取 toast 中新 `/status/<id>` 链接）。超时**绝不自动重试**以防重复发推。
