# 抖音（`douyin.com` / `creator.douyin.com`）

> **优先路径**：先用固化站点命令 `cbrowser-agent site douyin <action> --profile <selector>`（`cbrowser-agent site schema douyin` 查参数）；下文手工操作仅作兜底与排障参考。

面向自媒体运营的 `cbrowser-agent` 实战指南，覆盖搜索、数据查询、评论与私信互动、点赞、草稿箱及作品发布。

## 1. 域名分工与登录态

- **消费端 `www.douyin.com`**（`aid=6383`）：搜索视频/用户、查看作品详情与评论、点赞/回复评论、接收与回复网页私信。
- **创作者中心 `creator.douyin.com`**（`aid=1128` / `2906`）：个人账号资料、自己作品列表与 26 项深层指标、草稿箱、话题/POI/合集查询、上传发布与删改作品。
- **登录态判定**：
    - `www.douyin.com`：页面无独立「登录」按钮，且 Cookie 存在 `passport_csrf_token` / `s_v_web_id` / `login_time`。
    - `creator.douyin.com`：同源 `GET https://creator.douyin.com/web/api/media/user/info/?aid=1128` 返回 `user_info` 或 `user`。
- **风控熔断红线**：
    - 创作者中心偶发「页面暂时无法打开：为保护账号安全，请刷新重试 / 重新登录」安全拦截提示；或接口 `status_code !== 0` 且命中 `login|cookie|auth|captcha|verify|verify_check|安全校验`。
    - **一旦出现上述任一信号，立即停止自动刷新或重试**，通过工作台 `http://127.0.0.1:56661/session/<profile_id>` 交由真人核验或重新扫码。
    - **同源签名原则**：严禁在容器外或裸 HTTP 请求抖音 API；所有接口必须在已加载对应域名的页面内通过 `extract` 调用 `fetch(..., {credentials: 'include'})`，由页面前端 SDK 自动注入 `a_bogus` 与 `msToken`。接口若返回 HTTP 200 但空 body，代表签名缺失或接口下线，勿直接 `JSON.parse`。

## 2. 搜索与信息查询

### 2.1 搜索视频与用户（`www.douyin.com`）

- **搜视频**：打开 `https://www.douyin.com/search/<keyword>?type=video`。
    - **关键坑点**：直接手动调 `/aweme/v1/web/general/search/single/` 常返回空数组与 `search_nil_type: "verify_check"`；结果已渲染在 SSR DOM 中，优先走 DOM 提取。
    - **稳定选择器**：列表容器 `[data-e2e="scroll-list"] li`，视频链接 `a[href*="/video/"]`。因 class 名混淆变化快，通过叶子节点文本形态解析：`\d{1,2}:\d{2}(:\d{2})?`（时长）、`\d+(\.\d+)?[万亿]?`（点赞）、`@` 紧邻节点（作者）、剩余最长正文（文案）。卡片无播放/评论/分享数，需二次查详情。
- **搜用户**：打开 `https://www.douyin.com/search/<keyword>?type=user`，从结果卡片提取 `a[href*="/user/MS4wLjABAAAA"]` 中的 `sec_uid` 与昵称、粉丝数。

### 2.2 作品详情、指定用户作品与评论（`www.douyin.com`）

- **短链解析**：`v.douyin.com` 短链重定向后从路径 `/video/<aweme_id>` 或 `?modal_id=<aweme_id>` 抽取 16~20 位作品 ID。
- **作品详情**：先导航至 `https://www.douyin.com/video/<aweme_id>` 等页面稳定（~2.5s），再同源请求：
    - `GET /aweme/v1/web/aweme/detail/?aweme_id=<aweme_id>&aid=6383`
    - 提取 `aweme_detail`（含文案、无水印 `video.play_addr.url_list[0]`、图文 `images[].url_list[0]`、`author.sec_uid`、`statistics` 播放/点赞/评论/收藏/分享）。
- **他人作品列表**：先校验 `sec_uid` 严格匹配 `^MS4wLjABAAAA[A-Za-z0-9_-]{8,}$`（传昵称或数字 UID 会静默返回错误数据）；导航至 `https://www.douyin.com/user/<sec_uid>` 稳定后，同源请求：
    - `GET /aweme/v1/web/aweme/post/?sec_user_id=<sec_uid>&max_cursor=0&count=20&aid=6383`（带 `referer: https://www.douyin.com/`）。
- **评论列表**：在视频页同源请求：
    - `GET /aweme/v1/web/comment/list/?aweme_id=<aweme_id>&count=20&cursor=0&aid=6383`。

### 2.3 创作者后台数据查询（`creator.douyin.com`）

- **自己作品列表**：`GET /janus/douyin/creator/pc/work_list?page_size=20&status=0&max_cursor=0`
    - **坑点**：服务端忽略 `page_num`，分页必须走 `max_cursor`；`status=16`（定时发布）存在后端缺陷，须拉 `status=0` 后本地按 `public_time > now` 过滤。
- **单作品深层指标（26 项）**：`GET /web/api/creator/item/list?count=50&order_by=1&fields=metrics,review,visibility&need_cooperation=true&need_long_article=true&max_cursor=0`
    - **大整数精度坑**：`item.id` 为 JSON Number，浏览器 `JSON.parse` 易产生 IEEE-754 末位截断，先以正则将 16+ 位数字 ID 转为字符串或使用 `Number(a) === Number(b)` 对齐。
- **草稿列表**：`GET /web/api/media/aweme/draft/?aid=1128`。
- **话题/热点/合集/POI**：
    - 话题联想：`GET /aweme/v1/search/challengesug/?keyword=<kw>&source=challenge_create&aid=2906`（旧 `challenge/search` 已废，返回 200 空体）。
    - 热点词：`GET /aweme/v1/hotspot/recommend/?keyword=<kw>&aid=1128`。
    - 合集与 POI：`/web/api/mix/list/?status=0,1,2,3,6`、`/aweme/v1/life/video_api/search/poi/?keyword=<q>&count=10&aid=1128`。

## 3. 互动操作（点赞 / 回复评论 / 回复私信）

互动操作严禁拼写伪造 POST 签名，统一在已登录页面通过 `snapshot` -> `ref` -> 真实 CDP `click` / `input` / `press_key` 执行，且控制单分钟操作频次：

- **点赞视频**：
    - 在 `https://www.douyin.com/video/<aweme_id>` 或推荐流激活视频上，通过 `snapshot` 定位点赞按钮（或直接对播放区派发快捷键 `press_key: "z"`），操作后复查点赞数/激活态确认生效。
- **回复评论**：
    - 途径 A（单视频评论区）：在 `https://www.douyin.com/video/<aweme_id>` 展开评论区，点击目标评论下方的「回复」按钮 -> `snapshot` 定位回复输入框 -> CDP `input` 填入文案 -> 点击发送（或 `press_key: "Enter"`）。
    - 途径 B（创作者后台统一管理）：访问 `https://creator.douyin.com/creator-micro/interactive/comment`，按作品筛选未回复评论并直接在后台卡片回复。
- **查看与回复私信**：
    - 消费端：点击 `www.douyin.com` 顶栏「私信」图标打开右侧私信抽屉；或访问创作者后台 `https://creator.douyin.com/creator-micro/data/following/chat`。
    - 用 `snapshot` 选中左侧会话条目 -> `extract` 读取右侧消息气泡文本 -> `input` 写入回复内容 -> `press_key: "Enter"` 或点击「发送」，发送后复检消息列表末尾是否新增对应内容。

## 4. 上传、存草稿与发布作品（推荐 UI/CDP 流程）

使用 `cbrowser-agent` 时，优先走创作者中心官方上传页面，天然复用前端安全组件，避免手写 STS2/AWS4 分片签名：

1. **宿主机文件送入沙箱**：
    ```bash
    cbrowser-agent artifacts push <profile> ./video.mp4
    # 取得 sandbox_path: "/exchange/uploads/video.mp4"
    # 若需自定义封面，同样 push 封面图片
    ```
2. **打开发布页并清引导弹窗**：
    - 导航至 `https://creator.douyin.com/creator-micro/content/upload`（图文作品选「发布图文」Tab）。
    - 若存在文本精确为 `我知道了` / `知道了` / `关闭` 的引导按钮，先点击关闭。
3. **注入视频文件**：
    - `snapshot` 定位 `input[type="file"]`，调用 `set_input_files` 传入 `["/exchange/uploads/video.mp4"]`。
    - 用 `wait_for` 轮询等待标题输入框 `input[placeholder*="填写作品标题"]` 与「暂存离开 / 发布」按钮同时出现（表示上传与转码就绪）。
4. **填写标题、正文与话题（防 React 受控值丢失）**：
    - 标题（\<=30 字）：优先通过 CDP `click` 聚焦 + `input` 输入，避免直接改 `.value`。
    - 正文与 `#话题`（\<=1000 字）：定位 `[contenteditable="true"]`，使用 CDP `click` + `input` 写入；输入 `#关键词` 后可等待话题联想浮层出现并点选。
    - 可见性：按需点选包含 `公开` / `好友可见` / `仅自己可见` 的 `label`；定时发布窗口限制为当前时间后 **2 小时 ~ 14 天**。
5. **自定义封面（可选）**：
    - 点击「上传新封面」后定位新出现的 `input[type="file"]` 调用 `set_input_files`；等待封面检测面板由「检测中」变为就绪状态。
6. **存草稿或最终发布**：
    - **安全草稿态（推荐默认）**：点击「暂存离开」，等待页面回到 `/creator-micro/content/upload` 且出现「继续编辑」提示确认落盘成功。
    - **正式发布**：仅在用户明确授权时点击「发布」按钮，并在 `/creator-micro/content/manage` 复检作品列表确认入库，超时严禁盲目重复点击以防重发。
