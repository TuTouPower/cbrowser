# 哔哩哔哩（`bilibili.com`）

> **优先路径**：先用固化站点命令 `cbrowser-agent site bilibili <action> --profile <selector>`（`cbrowser-agent site schema bilibili` 查参数）；下文手工操作仅作兜底与排障参考。

面向搜索、热榜、动态、视频/UP主信息、字幕、评论与 AI 总结获取的 `cbrowser-agent` 实战指南。

> **能力范围说明**：仅沉淀**检索与信息获取**能力，不涉及自动发评论/点赞；**视频与音频下载统一交给本机 `yt-dlp`**，不在浏览器内重复造轮子。

## 1. 与 `yt-dlp` 的清晰分工

|能力场景|推荐工具|原因|
|---|---|---|
|下载视频 / 音频 / 番剧 / 分P（`?p=N`）|`yt-dlp`|原生支持多流合并、分P、断点续传与画质选择|
|基础单视频信息 / 弹幕 / 公开字幕下载|`yt-dlp --skip-download -j / --write-subs`|成熟稳定，免开浏览器|
|站内综合搜索（视频/UP主/按时间或播放量排序）|`cbrowser-agent`|`yt-dlp` 仅基础搜索，浏览器态自动过风控与 WBI|
|全站热门、分区排行榜、个人关注动态流、观看历史、收藏夹|`cbrowser-agent`|强依赖登录态与实时信息流，`yt-dlp` 不擅长或不支持|
|官方 AI 视频总结、评论区/楼中楼翻页、付费权益预检、登录态 AI 字幕|`cbrowser-agent`|需沙箱现成登录态与 WBI 签名，免向宿主机导出 Cookie|

## 2. 登录态与 WBI 签名避坑

- **登录态验活（已实测通过）**：
    - 在 `https://www.bilibili.com/` 页面内同源调用 `GET https://api.bilibili.com/x/web-interface/nav`（`credentials: 'include'`）。
    - 返回 `code === 0` 且 `data.isLogin === true` 即有效，同时从 `data.wbi_img.img_url` 与 `sub_url` 去掉路径与扩展名取得 `imgKey`、`subKey`。
- **WBI 签名要点**（字幕、AI 总结、UP 主空间投稿、部分搜索端点需要）：
    1. `raw = imgKey + subKey`，按固定 64 位表 `MIXIN_KEY_ENC_TAB = [46,47,18,2,53,8,23,32,15,50,10,31,58,3,45,35,27,43,5,49,33,9,42,19,29,28,14,39,12,38,41,13,37,48,7,16,24,55,40,61,26,17,0,1,60,51,30,4,22,25,54,21,56,59,6,63,57,62,11,36,20,34,44,52]` 重排后取前 32 位得 `mixinKey`。
    2. 参数附加 `wts = Math.floor(Date.now() / 1000)`，按键名升序排列，参数值剔除 `[!'()*]`。
    3. **必防坑点**：拼接 query 字符串时，必须将 `URLSearchParams` 编码出的 `+` **全部替换为 `%20`**；否则签名失配，B 站会返回缺失 CORS 头的异常响应，导致页面内 `fetch` 直接抛出 `TypeError: Failed to fetch`。
    4. `w_rid = md5(query + mixinKey)` 附加到参数尾部。
- **风控信号**：返回 `code` 为 `-101` / `-111` / `-403` / `-352` 或 HTTP 412（可能返回 HTML 而非 JSON，需先 `res.text()` 再安全 `JSON.parse`）时，立即停手降频或转人工核验。

## 3. 核心只读 API 清单（`https://api.bilibili.com`，均在 `www.bilibili.com` 页内同源 `credentials: 'include'`）

### 3.1 免签或登录态直通接口（均已实测 `code: 0`）

- **站内搜索**：`GET /x/web-interface/search/type?search_type=video&keyword=<kw>&page=1`（`search_type` 可选 `video` / `bili_user`；若遇风控校验则改走带 WBI 的 `/x/web-interface/wbi/search/type`）。
- **全站热门 / 排行榜**：
    - `GET /x/web-interface/popular?ps=20&pn=1`
    - `GET /x/web-interface/ranking/v2?rid=0&type=all`
- **个人关注动态流**：`GET /x/polymer/web-dynamic/v1/feed/all?type=all`（指定 UP 动态 `/x/polymer/web-dynamic/v1/feed/space?host_mid=<mid>`；单条动态 `/x/polymer/web-dynamic/v1/detail?id=<id>`）。
- **个人观看历史**：`GET /x/web-interface/history/cursor?ps=20&type=archive`。
- **视频元数据与权益预检**：`GET /x/web-interface/view?bvid=<bvid>`
    - 提取 `aid`、`cid`、`pages[]`（分P）、`owner.mid`、`stat`（播放/弹幕/评论/收藏/投币/分享/点赞）。
    - 付费预检：`rights.pay`（VIP/OGV）、`rights.ugc_pay` / `arc_pay`、`is_upower_exclusive`（充电专属）、`redirect_url`（番剧）。
- **视频评论区**：
    - 顶层热评：`GET /x/v2/reply?type=1&oid=<aid>&sort=2&ps=20&pn=1`（或 WBI 版 `/x/v2/reply/main?oid=<aid>&type=1&mode=3`）
    - 楼中楼：`GET /x/v2/reply/reply?oid=<aid>&type=1&root=<rpid>&pn=1&ps=20`

### 3.2 需 WBI 签名的高价值接口

- **登录态字幕（含 AI 字幕）**：
    - 先用 `/x/web-interface/view?bvid=<bvid>` 取 `cid`（**勿读页面 `__INITIAL_STATE__.videoData.cid`**，番剧结构不同），再请求 `GET /x/player/wbi/v2?bvid=<bvid>&cid=<cid>`（不签 WBI 会 403）。
    - 取 `data.subtitle.subtitles[].subtitle_url`（补全 `https:` 前缀）再拉取 JSON 正文（`body: [{from, to, content}]`）；若列表为空且 `need_login_subtitle: true` 表示登录态异常。
- **官方 AI 视频总结**：`GET /x/web-interface/view/conclusion/get?bvid=<bvid>&cid=<cid>&up_mid=<mid>`（返回结构化章节大纲与摘要）。
- **UP 主资料与投稿**：
    - 资料：`GET /x/space/wbi/acc/info?mid=<mid>`
    - 投稿列表：`GET /x/space/wbi/arc/search?mid=<mid>&order=pubdate&ps=30&pn=1`（`order`: `pubdate` / `click` / `stow`；注：`vlist[]` 无点赞数，弹幕字段名为 `video_review`）。
- **个人收藏夹**：`/x/v3/fav/folder/created/list-all?up_mid=<mid>` 与 `/x/v3/fav/resource/list?media_id=<fid>&pn=1&ps=20`。
