# YouTube / 油管（`youtube.com`）

> **优先路径**：先用固化站点命令 `cbrowser-agent site youtube <action> --profile <selector>`（`cbrowser-agent site schema youtube` 查参数）；下文手工操作仅作兜底与排障参考。

面向登录态个性化信息流、条件搜索、频道/播放列表浏览与字幕读取的 `cbrowser-agent` 实战指南。

> **网络与能力范围说明**：需绑定海外代理访问；仅沉淀**检索与信息获取**能力，不涉及自动发评论/点赞；**音视频下载、常规元数据与公开字幕统一交给本机 `yt-dlp`**。

## 1. 与 `yt-dlp` 的清晰分工

|能力场景|推荐工具|原因|
|---|---|---|
|下载视频 / 音频 / 播放列表 / 常规公开字幕 / 基础元数据|`yt-dlp`|成熟可靠，支持格式选择、合并与 `-j --skip-download`|
|沙箱登录态个性化首页推荐、订阅列表、观看历史、稍后再看|`cbrowser-agent`|免导出宿主机 Cookie，直接在已登录隐私容器内读取|
|带筛选条件（时间/时长/排序/Shorts）实时搜索与页面浏览|`cbrowser-agent`|页面 `ytInitialData` 秒出，免去 `yt-dlp` 频繁触发人机/PO Token 校验|
|播放器带 `pot=`（PO Token）的实时字幕拦截|`cbrowser-agent`|部分视频直接请求 `timedtext` 无 `pot` 返回空，浏览器播放器自动签发|

## 2. 登录态与 InnerTube 鉴权（已实测验证）

- **登录态判定**：
    - 在 `https://www.youtube.com/` 页内检查 `window.ytcfg?.get?.('LOGGED_IN') === true`（辅以 Cookie `__Secure-3PAPISID` / `SAPISID` 或 DOM `#avatar-btn`）。
- **InnerTube 公共参数**：
    - `apiKey = window.ytcfg.data_.INNERTUBE_API_KEY`
    - `context = window.ytcfg.data_.INNERTUBE_CONTEXT`
    - 同源端点：`POST /youtubei/v1/<endpoint>?key=${apiKey}&prettyPrint=false`
- **SAPISIDHASH 请求头**（读取观看历史 `FEhistory`、登录态搜索翻页必需）：
    - 取 Cookie `__Secure-3PAPISID`（回退 `SAPISID`）；取当前秒级时间戳 `unixSec`。
    - `Authorization: SAPISIDHASH ${unixSec}_${sha1(`${unixSec} ${sapisid} https://www.youtube.com`)}`
    - `X-Origin: https://www.youtube.com`

## 3. 核心信息获取方式

### 3.1 首页推荐、订阅流、历史与稍后再看

- **首页推荐流**：打开 `https://www.youtube.com/`，读取 `window.ytInitialData`（兼容新版 `lockupViewModel` 与旧版 `videoRenderer`）或直接提取 `#video-title, a#video-title-link, h3 a[href*="/watch?v="]`；翻页走 `POST /youtubei/v1/browse`（`{context, continuation}`）。
- **订阅频道列表**：导航至 `https://www.youtube.com/feed/channels`，解析 `window.ytInitialData` 中的 `channelRenderer`（`handle` 可能分布在 `channelHandleText`、`canonicalBaseUrl` 或 `subscriberCountText`）。
- **观看历史**：同源 `POST /youtubei/v1/browse`（带 `SAPISIDHASH`，body `{context, browseId: "FEhistory"}`）。
- **稍后再看 / 播放列表**：打开 `/playlist?list=WL` 读取 `ytInitialData`；任意歌单可调 `browse` 传 `browseId: "VL" + playlistId`。

### 3.2 条件搜索与频道查询

- **搜索路由**：`https://www.youtube.com/results?search_query=<query>&sp=<sp>`
    - 常用 `sp` 过滤码：仅视频 `EgIQAQ%3D%3D`、Shorts `EgIQCQ%3D%3D`、频道 `EgIQAg%3D%3D`、播放列表 `EgIQAw%3D%3D`；按上传时间排序 `CAI%3D`、按播放量排序 `CAM%3D`。
    - 首屏直接读 `window.ytInitialData`，续页走 `POST /youtubei/v1/search`（登录态须带 `SAPISIDHASH`）。
- **频道主页**：`@handle` 可先调 `POST /youtubei/v1/navigation/resolve_url` 换取 `UC...` `browseId`，再调 `browse` 拉取频道视频列表。

### 3.3 视频元数据、评论与带 `pot=` 字幕

- **轻量视频元数据（不触发自动播放）**：在 `youtube.com` 同源页内 `fetch('/watch?v=<id>', {credentials: 'include'})`，从 HTML 文本中通过括号平衡解析 `ytInitialPlayerResponse` 与 `ytInitialData`。会员专属判定：`playabilityStatus.status !== "OK"` 且 HTML 包含 `BADGE_STYLE_TYPE_MEMBERS_ONLY`。
- **只读评论**：`POST /youtubei/v1/next`（`{context, videoId}`）提取 `targetId === "comments-section"` 的 continuation token -> 再调 `next` -> 从 `frameworkUpdates.entityBatchUpdate.mutations[].payload.commentEntityPayload` 读取评论。
- **字幕（应对 PO Token 空响应坑点）**：
    - 常规视频优先直接用宿主机 `yt-dlp --write-subs --write-auto-subs --skip-download <url>`。
    - 若 `captionTracks[].baseUrl` 因缺少 `pot=` 返回空，在真实 `/watch?v=<id>` 页面通过 `#movie_player` 触发字幕模块加载（`loadModule('captions')` + `setOption('captions', 'track', track)`），从 `performance.getEntriesByType('resource')` 找到带 `pot=` 的 `/api/timedtext` URL（务必校验 `url.searchParams.get('v') === videoId` 防 SPA 切视频串台）并加 `&fmt=json3` 拉取。
