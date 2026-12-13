# Task spec

## 背景

`assets/skills/cbrowser-agent/sites/` 中已沉淀推特/X（`twitter.md`）、YouTube（`youtube.md`）、Linux.do（`linux_do.md`）、V2EX（`v2ex.md`）与 Reddit（`reddit.md`）五个海外社交与社区站点的实战经验，涵盖动态提取 GraphQL `queryId`、最高码率视频与原图提取下载、`SAPISIDHASH` 与带 `pot=` 字幕截获、Cloudflare 等待与熔断、Discourse/V2EX 发帖回帖、以及 Reddit Shadow DOM 与严格草稿态验收。本 task 将这五个海外站点的全部文档能力固化为 `cbrowser-agent site` 下的确定性站点适配器与 CLI 命令，并彻底清除原文档中的个人环境硬编码。

## 契约区

### 范围

- 固化 `twitter` 适配器（`overseas_proxy`）：
    - 只读与媒体：`status`（`ct0`/`twid` + `UserByRestId`）、`search-users`（DOM `[data-testid="UserCell"]`）、`user`（动态抠 `queryId` 调 `UserByScreenName`，兼容 `core`/`legacy` 双 Schema）、`search`（DOM + GraphQL `SearchTimeline` 支持热门/最新/图片/视频及高级运算符）、`user-tweets`（过滤置顶与游标防循环）、`tweet`（`TweetDetail` + `TweetWithVisibilityResults` 与 `note_tweet` 解包）、`media`（解析 `video_info.variants` 取最大 bitrate MP4 与 `?name=orig` 原图 URL，并支持 `--download-dir` 经直链通道或沙箱下载 + `artifacts pull` 落盘宿主机）。
    - 写操作：`post` / `reply`（强制先通过 `/exchange` 推送并上传媒体附件再填正文防止 Draft.js 清空，未传 `--publish --confirm` 时拒绝提交，提交后比对新增 toast 校验结果且超时绝不自动重试）。
- 固化 `youtube` 适配器（`overseas_proxy`，严格保持与 `yt-dlp` 分工边界，不提供音视频下载，不提供自动发评论/点赞）：
    - `status`（`ytcfg.get('LOGGED_IN')`）、`home`（`ytInitialData` 兼容 `lockupViewModel`/`videoRenderer` 及 `browse` 翻页）、`subscriptions`、 `history`（自动计算 `SAPISIDHASH` 调 `FEhistory`）、`playlist`（含 `WL`）、`search`（支持时间/时长/排序/Shorts 等 `sp` 参数与续页）、`channel`（`@handle` `resolve_url` + `browse`）、`video`（轻量同源 HTML `fetch` + 括号平衡解析 `ytInitialPlayerResponse`，不触发自动播放并标注会员专属）、`comments`（`next` continuation 抓取只读评论）、`subtitle`（触发 `#movie_player` 字幕模块并从 `performance.getEntriesByType('resource')` 截获带 `pot=` 且校验 `v=videoId` 的 `timedtext` 字幕 JSON）。
- 固化 `linux_do` 适配器（`overseas_proxy`）：
    - 全链路内置 Cloudflare `wait_for` 脱离等待与 `content-type` JSON 检查、429 立即熔断。
    - 只读：`status`（`/session/current.json`）、`search`、`topics`（`latest`/`hot`/`top` 与 `period`）、`categories`、`tags`、`topic`（支持 `--raw` 获取原始 Markdown）、`user-topics`、`user-replies`。
    - 认证与写入：`login`（通过可配置 Bitwarden/kkmail 凭据参数自动填写，遇 Turnstile 熔断交人）、`create-topic`、`reply`（支持 UI/CDP 或同源 CSRF `POST /posts.json`，默认草稿/预览态，仅显式 `--publish --confirm` 提交）。
- 固化 `v2ex` 适配器（`overseas_proxy`）：
    - 全链路内置 Cloudflare Turnstile 检测与超时熔断（绝不反复刷新硬撞）。
    - 只读：`status`、`hot`、`latest`、`nodes`、`topics`（按节点/主题 ID/用户名）、`replies`、`member`、`me`（首页铜币余额/未读提醒/签到状态）、`notifications`。
    - 认证与写入：`login`（动态随机表单字段定位 + 可配置 Bitwarden 凭据，遇图形验证码/2FA 必停交人）、`daily-checkin`（带 `--confirm` 防误触并复核按钮消失）、`create-topic` / `reply`（页面 UI/CDP 自动携带最新一次性 `once` Token，未传 `--publish --confirm` 停在草稿态）。
- 固化 `reddit` 适配器（`overseas_proxy`，彻底移除 `173` 等个人环境硬编码）：
    - 只读：`status`、`search`（支持 `all`/`posts`/`communities`/`media`/`comments`/`people` 及排序/时间筛选）、`feed`（`shreddit-post` 提取）、`post`（正文与 `shreddit-comment-tree` 评论树，精确提取 `thingid`/`depth`/`permalink` 且隔离父子评论正文）。
    - 草稿操作（严格遵循原文档红线——只存草稿，严禁提供或触发最终 `Post`/`Comment`/`Send` 提交）：`draft-post`（Web Components / 开放 Shadow DOM 定位社区/标题/正文并仅点击 `Save Draft`/`Update Draft`，校验 `draft` 参数与重载复核）、`draft-comment`、`draft-reply`（核对父评论 `thingid` 与作者，通过 `Cancel` -> `Save Draft?` -> `Save` 落盘并重开编辑器复核）。

### 非范围

- 不实现 YouTube 音视频下载及自动发评论/点赞。
- 不为 Reddit 提供公开提交 `Post` / `Comment` / `Send` 动作（严格停在草稿态）。
- 不在生产代码中硬编码任何测试环境名（如 `173`）、Bitwarden 条目名或代理节点 ID。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：`cbrowser-agent site list` 注册包含 `twitter`、`youtube`、`linux_do`、`v2ex`、`reddit` 且网络策略均为 `overseas_proxy`；五站全部子命令可通过 `site schema` 自省并强制要求显式 `--profile`。
- [x] AC-0002：推特适配器能从主 bundle 文本动态提取对应操作的 `queryId`（无硬编码 `queryId`），解析视频变体时准确选取最高码率 `video/mp4` 并将图片 URL 规范化为 `?name=orig`，支持下载到本地目录；`post` / `reply` 严格按「先附件上传就绪、再填正文」顺序执行，未传 `--publish --confirm` 不点击提交且提交超时绝不自动重试。
- [x] AC-0003：YouTube 适配器能正确计算 `SAPISIDHASH` 鉴权头、用括号平衡法解析轻量 HTML 中的 `ytInitialPlayerResponse` 而不触发播放、截获带 `pot=` 字幕时严格校验 `v === videoId` 防串台，且不暴露下载音视频或自动评论/点赞命令。
- [x] AC-0004：Linux.do 与 V2EX 适配器在访问与请求链路中强制等待脱离 Cloudflare 挑战并在超时/Turnstile/429/图形验证码时立即熔断交人；所有自动登录凭据条目与参数均通过配置/CLI 传入且零明文输出；发帖与回帖未传 `--publish --confirm` 时不提交。
- [x] AC-0005：Reddit 适配器能解析开放 Shadow DOM 与 `shreddit-comment` 评论树并隔离父子正文；`draft-post`、`draft-comment` 与 `draft-reply` 严格止步于草稿保存与复核，不暴露任何触发 `Post` / `Comment` / `Send` 的写动作；代码与配置中不存在任何硬编码的 `173` 环境名。
- [x] [deploy] AC-0006：在指定测试环境（`173`，测试前核对并按需切换海外代理、测试后完整还原原代理配置）中执行五站只读核心命令及 Reddit 草稿校验，均返回合法结构化 JSON 或在遇到实时 CF Turnstile/登录墙时准确触发标准化熔断回执，且测试完成后原代理配置已恢复且 `config_pending` 为 `false`。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- AC-0006：依赖真实海外站点公网响应、代理出口与测试环境 `173` 的实时登录态，无法纳入离线确定性单测；替代验证方式为实施期在 `173` 环境按代理规范逐站实测只读命令及无公开提交的 Reddit 草稿，并留存脱敏验证记录，其余 AC-0001 至 AC-0005 全部通过自动化单元测试覆盖。

## 上下文区

- 关联 spec：docs/specs/agent_executor.md
- 来源：无

### 有意不测

- 在真实公网账号执行公开推特发布、Linux.do/V2EX 正式发帖回帖：自动测试通过 Mock 会话覆盖完整步骤序与确认门禁，实机仅做只读与安全草稿验证。

### 测试策略

- 为五站核心算法与解析器编写充分单元测试（Twitter `queryId` 正则/双 Schema/最高码率筛选/发推步骤序、YouTube `SAPISIDHASH` 向量/括号平衡提取/`pot=` `v` 校验、Linux.do CF 与 CSRF POST 门禁、V2EX `once` 与 Turnstile 熔断、Reddit 评论树隔离与零公开提交保证）。
- 在 `173` 环境完成海外代理切换、只读/草稿实机验证与代理还原，并运行 `scripts/run_gates.sh`。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无

### 风险与回退

- 风险：测试环境 `173` 临时切换海外代理后若未按规还原，可能影响后续国内站访问。
- 回退：测试前记录原 `proxy_id`，测试后立刻恢复并 `restart` 核对 `config_pending == false`；代码按单提交隔离可完整回退。

### 依赖与约束

- 依赖 `t0380` 提供的站点框架、CF 等待、风控熔断器、凭据提供者与确认门禁。
- 绝不在代码中硬编码个人环境名 `173`、Bitwarden 条目名或代理 ID。

### Finalization 时更新的 blueprint

- `docs/specs/agent_executor.md`：登记本 task 至 front matter `tasks` 清单。
