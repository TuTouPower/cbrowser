# Task review t0383（reviewer_focus: 代码）

- task：`t0383_overseas_media_community_sites_cli`
- spec：`docs/tasks/t0383_overseas_media_community_sites_cli/task.md`
- diff_anchor：`af7bd06b5480691ef3253a353bc1a4b65d250256`
- target：`git diff af7bd06b5480691ef3253a353bc1a4b65d250256`
- round：1
- reviewed_at：2026-12-13T21:47:58+08:00

reviewed_scope: 0e1626d781d4aa77

## Findings

### t0383_code_f0001 - [deploy] AC-0006 打勾证据与条文不符：环境未锚定 173、无切换/还原记录、无 config_pending=false

- 严重度：important
- 锚点：AC-0006「指定测试环境（173，测试前核对并按需切换海外代理、测试后完整还原原代理配置）……测试完成后原代理配置已恢复且 config_pending 为 false」
- 位置：`docs/tasks/t0383_overseas_media_community_sites_cli/progress.md:34`
- 问题：实施记录自述环境为选择器 `#96`（另 `#90`）并显式传 `--allow-network-policy-mismatch`、且「未改其配置」；记录未说明 `#96`/`#90` 与条文指定环境 173 的对应关系，未记录测试前原 `proxy_id`、海外代理切换、测试后还原，也无任何 `config_pending == false` 核对值（全 task 目录 grep 仅 AC 条文与回退计划出现该词）。即条文三项可观察要素（指定环境、切换+还原、config_pending=false）均无证据，`--allow-network-policy-mismatch` 还绕过了框架网络策略门禁本身。五站回执与 Reddit 真实草稿本身可信，但不足以支撑全称打勾。
- 建议：补脱敏实测记录（核对指定环境、原 proxy_id、切换海外、五站只读+草稿回执、还原后重启且 config_pending=false 原样值）；若指定环境已变更，先改 spec 条文与回退口径再重验打勾。

### t0383_code_f0002 - reddit draft-comment/draft-reply 点 Save 后无任何复核直接报 draft

- 严重度：important
- 锚点：AC-0005「严格止步于草稿**保存与复核**」及范围「Cancel -> Save Draft? -> Save 落盘并**重开编辑器复核**」
- 位置：`src/backend/cbrowser/agent_executor/sites/reddit.py:301-303`、`src/backend/cbrowser/agent_executor/sites/reddit.py:363-365`
- 问题：两 handler 点击 Cancel、Save 后立即返回 `{"state": "draft"}`，无重开编辑器、无正文/草稿态核对、无有界轮询；独立探针（FakeSession 复跑）显示 Save 点击后调用序列为空仍返回 draft。UI 未出现 Save Draft? 对话框、Save 落点错误或保存失败时均误报成功，与 draft-post 的轮询复检（`reddit.py:274-289`）口径不一致。
- 建议：Save 后有界轮询重开同一编辑器并核对正文仍在（或草稿已落盘的确定性信号），失败抛 verification_failed；两 handler 共用一段复核逻辑。

### t0383_code_f0003 - reddit draft-reply 父评论作者核对在页面作者为空时放行

- 严重度：important
- 锚点：AC-0005 及范围「核对父评论 thingid 与**作者**」
- 位置：`src/backend/cbrowser/agent_executor/sites/reddit.py:326`
- 问题：条件为 `str(found.get("author", "")) not in ("", author)`，页面作者槽位提取失败（空串）时核对直接通过并继续找 Reply 按钮；探针以页面 author=""、入参 author=目标作者复跑，确认已越过作者门（最终仅因无 Reply 锚点在后段被拒）。真实页面有 Reply 按钮时即对未经作者核验的评论回复，锚定失效。
- 建议：作者必须精确等于入参（空值拒绝）：`found_author != author` 即拒绝（thingid 已唯一命中但作者槽缺失属契约漂移，应熔断交人）。

### t0383_code_f0004 - reddit draft-post 社区名 lstrip("r/") 误截字母：rust 落到 ust

- 严重度：important
- 锚点：AC-0005 draft-post 定位到指定社区存草稿（范围「定位社区/标题/正文」）
- 位置：`src/backend/cbrowser/agent_executor/sites/reddit.py:232`
- 问题：`lstrip("r/")` 按字符集剥离而非前缀，任何 r/ 开头字母组合的社区名被截短；探针复跑 community="rust" 实开 `/r/ust/submit/` 并向错误社区存草稿。`r/test` 常规写法可过，但裸社区名（合法入参形态）大面积错位。
- 建议：`removeprefix("r/")` 后再 `strip("/")`，并校验社区名合法字符集。

### t0383_code_f0005 - reddit draft-reply thingid 未转义拼入页面 evaluate JS，可逃逸选择器执行任意脚本

- 严重度：important
- 锚点：AC-0005 红线「严禁提供或触发最终 Post/Comment/Send 提交」；安全·输入拼接直达执行
- 位置：`src/backend/cbrowser/agent_executor/sites/reddit.py:312-317`
- 问题：入参 thingid 以字符串拼接进入 `document.querySelector('shreddit-comment[thingid="' + thingid + '"]')` 的 JS 字面量，无 json.dumps 转义、无 `t1_…` 格式校验；含 `"`/换行的 thingid 可闭合 JS 字符串并注入任意语句，在已登录 Reddit 页执行（可绕过本适配器无最终提交的红线）。框架同类拼接均用 json.dumps（runtime build_same_origin_fetch_js）。
- 建议：先校验 thingid 形态（如 `^t[13]_[A-Za-z0-9]+$`），再以 `json.dumps(thingid)` 嵌入 JS。

### t0383_code_f0006 - youtube \_video 先导航 watch 页再 fetch HTML，违「不触发播放」的轻量解析设计

- 严重度：important
- 锚点：AC-0003「用括号平衡法解析轻量 HTML 中的 ytInitialPlayerResponse **而不触发播放**」；原手册 youtube.md:47 明定在同源页 fetch、避免打开 watch
- 位置：`src/backend/cbrowser/agent_executor/sites/youtube.py:401-407`
- 问题：handler 先 `_open(ctx, BASE/watch?v=…)` 打开视频页（浏览器随即装配播放器模块并默认开始播放），再页内 fetch 同一 URL 取 HTML。轻量 fetch 的意义（不建播放器、不产生播放/历史副作用）被前置导航抵消；条文「不触发播放」在主路径上不成立。
- 建议：先 `_open(ctx, BASE)` 落在普通同源页，再 fetch watch HTML 解析；删除 watch 导航。

### t0383_code_f0007 - youtube \_video fetch JS 未转义拼接 video_id，字面量逃逸可执行任意脚本

- 严重度：important
- 锚点：AC-0003 只读边界（无评论/点赞/下载）；安全·输入拼接直达执行
- 位置：`src/backend/cbrowser/agent_executor/sites/youtube.py:404-407`
- 问题：video_id 原样插入单引号 JS 字符串（`fetch(location.origin + '/watch?v=" + video_id + …`），含单引号的 id 可闭合字符串执行任意语句，在已登录 YouTube 页绕过只读边界；且该处未做 quote，与 \_open URL 的 quote 不一致。
- 建议：`json.dumps(quote(video_id))` 嵌入，并校验 video_id 字符集后拒绝非法值。

### t0383_code_f0008 - youtube subtitle 无有界轮询等待：loadModule 与读 performance entries 同步同 evaluate，竞态漏检 pot 资源

- 严重度：important
- 锚点：AC-0003「截获带 pot= 字幕时严格校验 v === videoId」及范围 subtitle 触发模块后截获
- 位置：`src/backend/cbrowser/agent_executor/sites/youtube.py:449-456`
- 问题：同一 evaluate 内先 `loadModule('captions')` 后立即 `getEntriesByType('resource')`；模块加载与 timedtext 请求是异步的，此刻 entries 里尚无新资源，`pick_pot_url` 返回 None 后直接 available=False，无任何有界重试/等待。字幕截获在真实页大概率空跑，与「触发模块→等待资源→截获」应有步骤序不符（v 校验本身 `youtube.py:67-75` 精确，无问题）。
- 建议：触发后有界轮询 performance entries（deadline+polls 双界，仿 twitter \_publish_tweet 模式），命中 pot 且 v 匹配再 fetch，超时才报不可用。

### t0383_code_f0009 - linux_do/v2ex 登录风控检测只看 innerHTML 前 3000/4000 字符切片，真实页元件在切片外漏检

- 严重度：important
- 锚点：AC-0004「遇 Turnstile/图形验证码时立即熔断交人」
- 位置：`src/backend/cbrowser/agent_executor/sites/linux_do.py:201-205`、`src/backend/cbrowser/agent_executor/sites/v2ex.py:208-212`
- 问题：`document.documentElement.innerHTML.slice(0, 3000/4000)` 后才做子串检测；真实登录页 head（构建产物脚本/预加载）通常远超该长度，Turnstile 脚本/captcha 图在 body 后段时检测落空，随后继续填入凭据并点登录，与熔断条款相悖（测试以短 html_hint 喂 FakeSession 且 Fake 忽略 slice 语义，未能判别）。\_open 的 wait_cloudflare_clear 只覆盖整页挑战，覆盖不了登录表单内嵌小部件。
- 建议：改整文档定向查询选择器（如 `script[src*="challenges.cloudflare.com"]`、`.cf-turnstile`、`img[src*="_captcha"]`），命中即熔断；切片检测至多作辅助。

### t0383_code_f0010 - v2ex create-topic 发布验证仅「标题在正文出现」，无提交前基线/occurrence 增长

- 严重度：important
- 锚点：AC-0004 发帖路径（提交成功判定）；t0382 链教训「full-body counting + 增长验证」
- 位置：`src/backend/cbrowser/agent_executor/sites/v2ex.py:327-337`
- 问题：发布后仅以 full_body_text 中出现 title 判 published，提交前未取基线；/write 页侧栏既有同名主题、或提交实际失败但页面已含该标题时误报成功。本文件 \_reply 已正确使用 `verify_text_submitted(content, pre_body, editor_node)`（`v2ex.py:351,360`，框架做 full body 计数增长+编辑器清空双条件），create-topic 未沿用。
- 建议：点击前取 pre_body，点击后要求 title occurrence 数增长（并校验编辑器清空），失败抛 verification_failed 并禁止重试提交。

### t0383_code_f0011 - twitter \_tweet_detail 返回首个结果条目，未锚定 focalTweetId

- 严重度：important
- 锚点：AC-0002 tweet/media 须对应请求推文（「准确选取」视频/原图）
- 位置：`src/backend/cbrowser/agent_executor/sites/twitter.py:388-405`
- 问题：遍历 instructions 的 entries 遇首个 tweet result 即返回，不校验 rest_id/legacy.id_str 与入参 tweet_id 一致；探针构造首条目为父推文(111)、次条目为焦点推文(999)时，请求 999 返回 111 的文本与媒体。TweetDetail 会话含上下文推文时即串话，media 下载落盘错误对象。
- 建议：逐条 unwrap 后比对 id 精确等于 tweet_id，命中才返回；全不命中抛 cdp_error（现有 not found 分支）。

### t0383_code_f0012 - linux_do/v2ex 登录凭据别名硬编码默认值，与「均通过配置/CLI 传入」不符

- 严重度：minor
- 锚点：AC-0004「所有自动登录凭据条目与参数均通过配置/CLI 传入」；task 非范围「不在生产代码中硬编码 Bitwarden 条目名」
- 位置：`src/backend/cbrowser/agent_executor/sites/linux_do.py:198`、`src/backend/cbrowser/agent_executor/sites/v2ex.py:205`
- 问题：credential_alias 缺省硬编码 "linux.do"/"v2ex.com" 作为提供者条目键，未传参时静默用内置条目名而非要求显式配置传入（凭据值本身仍经 provider 注入、无明文落盘，故 minor）。
- 建议：credential_alias 列为必填（schema required），缺失时报错提示传入；或保留默认但在 spec 明确将站点域名定义为契约别名。

### t0383_code_f0013 - youtube comments 有 continuation 时丢弃第一批评论，只返回第二批

- 严重度：minor
- 锚点：AC-0003 comments 只读抓取（范围「next continuation 抓取只读评论」）
- 位置：`src/backend/cbrowser/agent_executor/sites/youtube.py:438-443`
- 问题：取到 comments-section token 后直接 `return parse_comments(second)`，首响应（无 token 分支证明其亦可含评论）整批丢失，评论列表缺首屏部分且无提示。
- 建议：合并 first+second 并按出现序去重返回。

### t0383_code_f0014 - youtube \_video 会员专属误标：任意 non-OK 状态即 members_only

- 严重度：minor
- 锚点：AC-0003 video 标注会员专属（范围「标注会员专属」；原手册定义 status!=="OK" 且含 BADGE_STYLE_TYPE_MEMBERS_ONLY）
- 位置：`src/backend/cbrowser/agent_executor/sites/youtube.py:412-418`
- 问题：`members_only = badge or status not in (None,"","OK")` 以 OR 连接，LOGIN_REQUIRED/地区限制等普通不可播状态一律误报会员专属。
- 建议：`members_only = badge_present and status != "OK"`（badge 子串本身保留），其余状态仅透传 playability_status。

### t0383_code_f0015 - reddit search 对 people/communities/comments/media 类型只提 post 标题锚点，非帖结果恒空

- 严重度：minor
- 锚点：范围「search 支持 all/posts/communities/media/comments/people 及排序/时间筛选」；AC-0005 搜索面
- 位置：`src/backend/cbrowser/agent_executor/sites/reddit.py:63-101`
- 问题：URL 正确传 type，但解析恒用 `a[id^="search-post-title-"]`；people/communities/comments/media 结果页无此锚点，返回 items=[] 与真实空结果不可区分。
- 建议：按 type 分别提取结果行（或对非 post 类型返回原始行结构并注明），至少令空结果可判别。

### t0383_code_f0016 - twitter reply 无附件数量上限（post 有 4 张门，行为分叉）

- 严重度：minor
- 锚点：AC-0002 reply 先附件后正文（与 post 同平台上限语义）
- 位置：`src/backend/cbrowser/agent_executor/sites/twitter.py:521-524`（对照 post 上限 `twitter.py:452-453`）
- 问题：\_post 在任何推送前拒绝 >4 附件，\_reply 无此门：超限时先逐个 push 再 set_input_files 被平台拒，报错语义含糊；两写路径门禁口径不一致。
- 建议：抽共用 media 规范化+上限门，两处在 push 前调用。

### t0383_code_f0017 - linux_do \_fetch 对 JSON 非 429 错误不熔断，上层静默空结果成功

- 严重度：minor
- 锚点：AC-0004 429/风控立即熔断（HTTP 错误须可判别）
- 位置：`src/backend/cbrowser/agent_executor/sites/linux_do.py:49-67`
- 问题：仅 status==429 与 non_json 走 risk；403/422 等 JSON 错误体直接返还 data，上层 \_topics/\_search 等以缺失字段拼空列表报成功，与真实故障不可区分（部署期该出口 403 恰为 non_json 而被熔断，JSON 错误形状即漏网）。
- 建议：status>=400 且 data 非正常成功形状时统一 risk_error（或至少 SiteError 携带 status/path），勿以空结果冒充。

### t0383_code_f0018 - v2ex daily-checkin「按钮缺席」即报已签到，无正证据（登录墙重定向同形）

- 严重度：minor
- 锚点：AC-0004 签到复核（范围「带 --confirm 防误触并复核按钮消失」）
- 位置：`src/backend/cbrowser/agent_executor/sites/v2ex.py:269-271`
- 问题：\_open mission 页后按钮未找到即返回 checked_in/already=True；未登录重定向 signin、页面结构变化时按钮同样缺席，误报已签到且 --confirm 形同无确认对象。签到后段的轮询复检（276-289）本身有界、口径正确。
- 建议：要求正证据（已签到文案/签到状态元素或登录态 member 链接）双条件齐备才报 already。

## 结论

- 本轮新发现：18 条（critical 0 条，important 11 条，minor 7 条）
- 未进表的提示：文件过大按阈值仅提示不进表：`src/backend/cbrowser/agent_executor/sites/twitter.py` 569 行、`src/backend/cbrowser/agent_executor/sites/youtube.py` 498 行，超 400 行建议拆分线、未达 800 行线；圈复杂度手算近似 ≥10 的 `parse_home_videos`（youtube.py:101-161）与 `_draft_reply`（reddit.py:306-365）建议拆分简化（未产出独立可观测缺陷，不另计 finding）。另：`extract_query_id`（twitter.py:41-48）仅被测试引用、生产走 `_csrf_and_qid` 内联 JS 双实现，存在口径漂移面（测试轴已另立项，本轴仅提示）；twitter `_download_file`（twitter.py:414-422）同步整文件读入内存，超大视频时建议流式落盘。
- 总体判断：五站注册、只读主路径、twitter 先附件后正文与无重试、youtube SAPISIDHASH/括号平衡/pot 的 v 校验、linux_do/v2ex 发布双门、reddit 无最终提交动作与无 173 硬编码均属实；但 AC-0006 部署证据不完整，reddit 草稿复核缺失、核对放行与 JS 拼接、youtube 播放副作用与字幕竞态、登录切片漏检、发帖验证无基线、推文未锚定等 important 缺陷使打勾不可信，FAIL。
- 系统性 follow-up：无（已只读查重 task 列表，无等价条目）

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。五站注册 overseas_proxy 与动作精确集、profile_required 门禁由套件 16 passed 复跑确认（tests/unit/test_t0383_overseas_sites.py:241-263）。
- AC-0002：TICK-VALID，re_verified。queryId 生产内联 JS（twitter.py:166-179）+纯 helper、最高码率 MP4/原图规范化、post 门禁前置零推送/先附件后正文/提交单次点击由套件复跑确认；\_tweet_detail 首条目锚定缺陷另见 t0383_code_f0011，不否定本条枚举子句。
- AC-0003：TICK-VOID，re_verified。SAPISIDHASH 向量、括号平衡、pot 的 v 精确校验与无下载/评论/点赞动作成立，但 \_video 先开 watch 页违不触发播放、字幕截获无有界轮询等待（t0383_code_f0006、t0383_code_f0008），打勾不成立。
- AC-0004：TICK-VOID，re_verified。CF 等待/429 熔断、发布双门与 once 机制成立，但登录 Turnstile/验证码检测被 3000/4000 切片限死可漏检、create-topic 验证无基线增长（t0383_code_f0009、t0383_code_f0010），熔断与验证条款证据不足。
- AC-0005：TICK-VOID，re_verified。无最终提交动作与无 173 硬编码成立，但 draft-comment/reply 无保存后复核、作者核对空值放行、社区名误截（t0383_code_f0002、t0383_code_f0003、t0383_code_f0004），字面「保存与复核」不成立。
- AC-0006：TICK-VOID，trust_prior。只能依赖 progress.md:34 记录，但该记录用 #96/#90 加 allow-mismatch 且未记录 173 对应关系、代理切换/还原与 config_pending=false（t0383_code_f0001）。

coverage = 5/6

verdict: FAIL

## Round 2 (2026-12-13T22:04:09+08:00)

reviewed_scope: 35150eac3759268a

### 前轮 finding 复核

- t0383_code_f0001：已消除。`progress.md:34` 重做记录逐字含条文要素：173=#96 对应关系、原 `proxy_id=prx_03679b42d5ae` 与 `config_pending=false`、切换海外（US）代理并 restart 后复核 `config_pending=false` 且全程未用 `--allow-network-policy-mismatch`、五站结构化回执（含 v2ex CF 熔断信封）、reddit draft-post 真实存草稿、还原原代理并 restart 复核 `config_pending=false` 与原值一致。live 值无法独立复跑（需切代理），按 trust_prior 采信该脱敏记录。
- t0383_code_f0002：**修不彻底**，见本轮 t0383_code_f0019。已加有界轮询（`reddit.py:380-401`），但无重开编辑器步骤、核对条件不锚定落盘。
- t0383_code_f0003：已消除。`reddit.py:447` 改精确不等（`!= author`）；独立探针页面 author="" 时以 `target_not_found` 拒绝且零 input。
- t0383_code_f0004：已消除。`reddit.py:286-294` 改 `removeprefix("r/")`+`strip("/")`+`[A-Za-z0-9_]+` 校验；探针 community="rust" 实开 `/r/rust/submit/`。
- t0383_code_f0005：已消除。`reddit.py:425-430` 先 `fullmatch(r"t[13]_[A-Za-z0-9]+")` 校验、433-436 再 `json.dumps(thingid)` 嵌入；探针含引号注入 thingid 以 `invalid_params` 拒绝。
- t0383_code_f0006：已消除。`youtube.py:409` 改 `_open(ctx, BASE)` 落首页、410-415 页内 fetch watch HTML，不再导航 watch 页；测试断言无 `/watch?v=` 导航调用。
- t0383_code_f0007：已消除。`youtube.py:403-406` video_id 字符集校验、410 `quote(..., safe='')`、413 `json.dumps(watch_path)` 嵌入。
- t0383_code_f0008：已消除。`youtube.py:466-481` trigger 后有界轮询 resource entries（30s/200 polls 双界），命中 `pot=` 且 `v` 校验（`pick_pot_url` 不变）才 fetch；测试以资源序列复跑通过。
- t0383_code_f0009：已消除。`linux_do.py:208-213` 改整文档选择器（`script[src*="challenges.cloudflare.com"]`、`.cf-turnstile`、iframe）轮询判定；`v2ex.py:210-213` 改 `img[src*="/_captcha"]`/`[class*="captcha"]`/`[id*="captcha"]` 整文档查询，不再切片。
- t0383_code_f0010：已消除。`v2ex.py:329` 提交前取 `pre_body`、353-365 以 title occurrence 增长有界轮询验证，失败抛 `verification_failed`；测试以侧栏同名标题基线复跑确认拒绝误报。
- t0383_code_f0011：已消除。`twitter.py:429-432` 逐条 unwrap 后比对 `tweet_id` 精确相等才返回、全不命中抛 `cdp_error`；测试以父推文(111)+焦点(999)复跑返回 999。
- t0383_code_f0012：已消除。`linux_do.py:203-205` 与 `v2ex.py:205-206` 改 `required=True`，schema 同步必填（`linux_do.py:346`、`v2ex.py:413`）。
- t0383_code_f0013：已消除。`youtube.py:449-455` 合并 first+second 并按 (author,text) 去重返回。
- t0383_code_f0014：已消除。`youtube.py:421` 改 `badge_present and status != "OK"`；测试 LOGIN_REQUIRED 无 badge 时 `members_only is False`。
- t0383_code_f0015：已消除。`reddit.py:63-121` 按 type 分表选择器（posts/people/communities/comments/media，all 别名 posts），非法 type 拒绝。
- t0383_code_f0016：已消除。`twitter.py:468-478` 抽共用 `_media_files`（>4 拒绝），`_post:490` 与 `_reply:558` 均在任何 push 前调用。
- t0383_code_f0017：已消除（linux_do）。`linux_do.py:57-61` 改 `status>=400` 统一 `risk_error`（429 分支保留）；探针 JSON 403 以 RiskBlockedError 拒绝而非空结果成功。
- t0383_code_f0018：已消除。`v2ex.py:267-286` 要求已签到文案正则与登录态 member 链接双正证据齐备才报 already，否则 `verification_failed`。

### t0383_code_f0019 - reddit draft-comment/draft-reply 保存复核未重开编辑器、核对不锚定落盘证据

- 严重度：important
- 锚点：AC-0005「严格止步于草稿**保存与复核**」；范围明定 draft-reply「Cancel -> Save Draft? -> Save 落盘并**重开编辑器复核**」
- 位置：`src/backend/cbrowser/agent_executor/sites/reddit.py:380-401`、`src/backend/cbrowser/agent_executor/sites/reddit.py:404-416`、`src/backend/cbrowser/agent_executor/sites/reddit.py:484-487`
- 问题：两 handler 点击 Cancel、Save 后直接调 `_verify_draft_saved`，无重开编辑器动作（独立探针调用序列为 Join→editor→Cancel→Save，Save 后无 Join/Reply 重开点击）；复核条件仅为「页面任一 `textarea,[contenteditable]` 含刚填入文本」（388-392），刚填入的原编辑器节点本身即满足该条件，与 Save 是否真落盘无关——Save 未持久化但编辑器仍含文本时误报 `state=draft`；反之 Save 成功且编辑器卸载时又恒 `verification_failed`。函数 docstring（381）称 "reopened editor"，与代码不符；`progress.md:34` 的 live 证据仅覆盖 draft-post，draft-comment/draft-reply 复核路径无实机证据。相对 Round 1 已消除「零复核」，但「复核」仍不锚定落盘信号，条文不成立。
- 建议：Save 后按 spec 重开同一编辑器（Join the conversation / 该评论 Reply）并核对正文回显，或核对确定性落盘信号（draft 恢复接口/存储键），失败抛 `verification_failed`；两 handler 共用一段重开+核对逻辑。

### t0383_code_f0020 - v2ex \_fetch 对 JSON 非 429 错误（403 等）不熔断，上层静默空结果成功

- 严重度：minor
- 锚点：行为缺陷（与已修 f0017 同类、另一文件残留）；AC-0004 风控/错误可判别口径
- 位置：`src/backend/cbrowser/agent_executor/sites/v2ex.py:51-59`
- 问题：`_fetch` 仅对 429/non_json 熔断、empty 抛错，HTTP 403 等 JSON 错误体直接返还 `data`；`_hot` 等上层对 dict 错误体迭代过滤后返回 `{"items": []}` 成功。独立探针以 hot 接口 JSON 403 复跑确认返回空 items 无异常。与真实空榜单不可区分；linux_do 已按 f0017 统一 >=400 熔断，v2ex 未同步。
- 建议：与 `linux_do.py:57-61` 同口径，`status>=400` 统一 `risk_error` 或携带 status 的 SiteError，勿以空结果冒充。

## 结论

- 前轮 finding 复核：f0001、f0003-f0018 已消除（16 条，以 diff/代码行号与独立探针为准）；f0002 修不彻底，转本轮 t0383_code_f0019。
- 本轮新发现：2 条（important 1 条，minor 1 条）
- 未进表的提示：文件过大仅提示：`twitter.py` 604 行、`youtube.py` 525 行、`reddit.py` 509 行、`v2ex.py` 418 行，超 400 行拆分线、未达 800 行线；圈复杂度手算近似 ≥10 的 `_draft_reply`（`reddit.py:419-487`）建议拆分简化（未产出独立缺陷，不另计）。另：`reddit.py:507` draft-reply schema required 未列 `author` 而 handler（422）必填，口径不一致仅提示；youtube comments 按 (author,text) 去重会折叠合法重复评论，属取舍提示。
- 总体判断：R1 十六项修复真实在位（探针复跑：rust 社区名、thingid 注入拒绝、空作者拒绝、linux_do JSON 403 熔断均符合预期；套件 25 passed 复跑确认），[deploy] AC-0006 记录已按条文字面重做完整；但 reddit 草稿复核仍未按 spec 重开编辑器锚定落盘（f0019），AC-0005 打勾不成立，FAIL。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。五站注册 overseas_proxy、动作精确集与 profile_required 门禁由套件复跑 25 passed 确认（tests/unit/test_t0383_overseas_sites.py）。
- AC-0002：TICK-VALID，re_verified。queryId 动态提取、最高码率/原图、post/reply 先附件后正文与无重试由套件确认；f0011 焦点锚定与 f0016 共用上限门已修（twitter.py:429-432、468-478）。
- AC-0003：TICK-VALID，re_verified。f0006 首页 fetch 不导航、f0007 转义+字符集、f0008 有界轮询截获、f0013 合并去重、f0014 会员判定已修并经套件新用例复跑确认。
- AC-0004：TICK-VALID，re_verified。f0009 整文档选择器、f0010 基线增长、f0012 别名必填、f0017 linux_do >=400 熔断、f0018 签到正证据已修；v2ex \_fetch 残留见 minor f0020，不否定本条熔断/双门主语义。
- AC-0005：TICK-VOID，re_verified。无最终提交动作、无 173 硬编码、f0003/f0004/f0005/f0015 已修成立，但 draft-comment/draft-reply 无重开复核、核对不锚定落盘（t0383_code_f0019），「保存与复核」打勾不成立。
- AC-0006：TICK-VALID，trust_prior。依赖 progress.md:34 脱敏记录：173=#96 对应、测试前原代理与 config_pending=false、切海外 restart 复核 false 且未用 mismatch override、五站回执与 reddit 草稿、还原原代理 restart 复核 false，条文要素齐备；live 值无法独立复跑。

coverage = 5/6

verdict: FAIL

## Round 3 (2026-12-13T22:12:38+08:00)

reviewed_scope: 2d2d6b234507c869

### 前轮 finding 复核

- t0383_code_f0001：已消除（维持 R2 判定）。`docs/tasks/t0383_overseas_media_community_sites_cli/progress.md:34` 记录含条文要素：173 对应选择器 `#96`、测试前原 `proxy_id` 与 `config_pending=false`、切换海外代理并 restart 后复核 `config_pending=false` 且未用 `--allow-network-policy-mismatch`、五站结构化回执（v2ex 为 CF `risk_blocked` 熔断信封）、reddit draft-post 真实存草稿、测试后还原原代理并 restart 复核 `config_pending=false` 与原值一致。live 值无法独立复跑，按 trust_prior 采信。
- t0383_code_f0002：**修不彻底**，转本轮 t0383_code_f0021（reply 路径残留；comment 路径与 reply 主线已修，见下）。
- t0383_code_f0003：已消除（维持）。`src/backend/cbrowser/agent_executor/sites/reddit.py:455` 作者精确不等拒绝。
- t0383_code_f0004：已消除（维持）。`reddit.py:286-294` `removeprefix("r/")`+`strip("/")`+字符集校验。
- t0383_code_f0005：已消除（维持）。`reddit.py:433` thingid 形态校验、`reddit.py:441-447` `json.dumps` 嵌入。
- t0383_code_f0006：已消除（维持）。`youtube.py` 首页 fetch 不导航 watch，套件复跑通过。
- t0383_code_f0007：已消除（维持）。video_id 字符集校验+`quote`+`json.dumps`，套件复跑通过。
- t0383_code_f0008：已消除（维持）。subtitle trigger 后有界轮询 resource entries，套件复跑通过。
- t0383_code_f0009：已消除（维持）。linux_do/v2ex 登录风控改整文档选择器，套件复跑通过。
- t0383_code_f0010：已消除（维持）。v2ex create-topic 基线 occurrence 增长验证，套件复跑通过。
- t0383_code_f0011：已消除（维持）。twitter `_tweet_detail` 焦点 id 精确锚定，套件复跑通过。
- t0383_code_f0012：已消除（维持）。两站 `credential_alias` 必填，套件复跑通过。
- t0383_code_f0013：已消除（维持）。youtube comments 合并去重，套件复跑通过。
- t0383_code_f0014：已消除（维持）。会员专属判定改 badge 与状态合取，套件复跑通过。
- t0383_code_f0015：已消除（维持）。reddit search 按 type 分表选择器，套件复跑通过。
- t0383_code_f0016：已消除（维持）。twitter 共用 `_media_files` 上限门，套件复跑通过。
- t0383_code_f0017：已消除（维持）。`linux_do.py:57-61` `status>=400` 统一熔断，本轮未回退。
- t0383_code_f0018：已消除（维持）。v2ex 签到双正证据，套件复跑通过。
- t0383_code_f0019：**修不彻底**，见本轮 t0383_code_f0021。已修部分（独立探针，FakeSession 子类按真实页面 JS 语义维护 DOM 编辑器文本）：draft-comment Save 未落盘（编辑器关闭、重开为空）以 `verification_failed` 拒绝且点击序列含 Save 后二次 `Join the conversation`（`reddit.py:421-423`）；draft-reply 同场景以 `verification_failed` 拒绝且含 Save 后二次父评论 `Reply` 点击（`reddit.py:476-486`）；落盘成功两路径均正常返回 `draft`。残留：reply 路径复核仍只查页面任意编辑器含原文，未确认原编辑器已关闭、未锚定重开编辑器（下）。
- t0383_code_f0020：已消除。`src/backend/cbrowser/agent_executor/sites/v2ex.py:55-59` 新增 `status>=400` 统一 `risk_error`（与 `linux_do.py:57-61` 同口径，429 分支保留）；独立探针 v2ex `hot` 接口 JSON 403 以 `RiskBlockedError`/`http_403_risk` 拒绝而非空 items 成功，200 正常返回回归通过。

### t0383_code_f0021 - reddit draft-reply 复核未锚定重开编辑器：原编辑器未关闭时仍误报 draft

- 严重度：important
- 锚点：AC-0005「严格止步于草稿**保存与复核**」；范围 draft-reply「Save 落盘并**重开编辑器复核**」
- 位置：`src/backend/cbrowser/agent_executor/sites/reddit.py:380-407`（复核轮询）、`src/backend/cbrowser/agent_executor/sites/reddit.py:476-486`（`_reopen_reply`）
- 问题：`_verify_draft_saved` 重开后轮询条件仍为页面任意 `textarea,[contenteditable="true"]` 含刚填文本（`reddit.py:393-397`），未确认原编辑器已关闭、未锚定重开后新编辑器。comment 路径靠 `Join the conversation` 在编辑器打开时缺席形成关闭门（探针：Save 未生效、原编辑器仍在时以 `target_not_found` 拒绝，无误报）；reply 的 `Reply` 按钮在编辑器打开时仍可由 `_find_parent_reply_ref`（`reddit.py:490-508`）找到，再点为聚焦既有编辑器而非重开。独立探针（DOM 编辑器文本按真实页面维护）构造 Save 未落盘且原编辑器仍含原文：点击序列 `Reply→Cancel→Save→Reply`、`saved_text=""`、DOM 原编辑器仍含「回复草稿XYZ」时，handler 返回 `{"state": "draft"}` 误报成功。主线「Save 关闭编辑器+未落盘」场景已正确拒绝（本轮探针1/2），但「Save 未生效、编辑器未关闭」失败模式下复核失效，f0019 核心误报机制在 reply 路径残留。
- 建议：Save 后先有界确认原编辑器已关闭（页面不再含原编辑器节点/刚填文本的位置消失），再重开并核对重开后新出现编辑器正文；或定位重开编辑器节点后只核对该节点正文。失败统一抛 `verification_failed`。

## 结论

- 前轮 finding 复核：f0001、f0003-f0018 已消除（维持，套件 `tests/unit/test_t0380_site_framework.py` + `tests/unit/test_t0383_overseas_sites.py` 共 54 passed 复跑确认，本轮改动面 reddit 复核/v2ex `_fetch` 无回归）；f0020 已消除；f0002/f0019 修不彻底，转本轮 t0383_code_f0021。
- 本轮新发现：1 条（important 1 条）
- 未进表的提示：文件过大仅提示：`twitter.py` 604 行、`youtube.py` 525 行、`reddit.py` 530 行、`v2ex.py` 425 行，均超 400 行拆分线、未达 800 行线；`_draft_reply`（`reddit.py:427-487`）分支偏多，建议拆分简化（未产出独立缺陷，不另计）。另维持 R2 提示：`reddit.py:528` draft-reply schema `required` 未列 `author` 而 handler（`reddit.py:430`）必填，口径不一致仅提示；`_verify_draft_saved` 内局部 `import json`（`reddit.py:388`）与 `_draft_reply`（`reddit.py:439`）重复，仅风格提示。
- 总体判断：f0020 修复真实在位（v2ex JSON 403 探针熔断、200 回归正常）；f0019 主线（重开后轮询、未落盘拒绝、落盘成功返回）已修，但 draft-reply 在原编辑器未关闭时仍误报 draft，AC-0005「保存与复核」打勾不成立，FAIL。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。五站注册 overseas_proxy、动作精确集与 profile_required 门禁由套件复跑确认（`tests/unit/test_t0383_overseas_sites.py:310-349`，与 t0380 共 54 passed）。
- AC-0002：TICK-VALID，re_verified。queryId 动态提取、最高码率/原图、先附件后正文与无重试由套件复跑确认，本轮改动未触及 twitter 路径。
- AC-0003：TICK-VALID，re_verified。首页 fetch 不导航、转义、字幕有界轮询、评论合并、会员判定由套件复跑确认，本轮改动未触及 youtube 路径。
- AC-0004：TICK-VALID，re_verified。整文档风控选择器、基线增长、别名必填、签到正证据维持；f0020 已修（`v2ex.py:55-59`），JSON 403 探针以 RiskBlockedError 熔断、200 回归正常。
- AC-0005：TICK-VOID，re_verified。无最终提交动作、无 173 硬编码，draft-comment/draft-reply 主线重开复核已修（探针未落盘拒绝、落盘成功返回），但 draft-reply 原编辑器未关闭时误报 draft（t0383_code_f0021），「保存与复核」打勾不成立。
- AC-0006：TICK-VALID，trust_prior。依赖 progress.md:34 脱敏记录：173=#96 对应、测试前原代理与 config_pending=false、切海外 restart 复核 false 且未用 mismatch override、五站回执（v2ex CF 熔断信封）与 reddit 草稿、还原原代理 restart 复核 false，条文要素齐备；live 值无法独立复跑。

coverage = 5/6

verdict: FAIL

## Round 4 (2026-12-13T22:30:45+08:00)

reviewed_scope: 94f4b516dbdbab70

### 前轮 finding 复核

- t0383_code_f0001：已消除（维持 R3）。`docs/tasks/t0383_overseas_media_community_sites_cli/progress.md:34` 含条文要素：173 对应选择器 `#96`、测试前原 `proxy_id=prx_03679b42d5ae` 与 `config_pending=false`、切换海外代理 restart 后复核 `config_pending=false` 且未用 `--allow-network-policy-mismatch`、五站结构化回执（v2ex 为 CF `risk_blocked` 熔断信封）、reddit draft-post 真实存草稿、还原原代理 restart 复核 `config_pending=false` 与原值一致。live 值无法独立复跑，按 trust_prior 采信。
- t0383_code_f0002：已消除。draft-comment/draft-reply 均经 `_verify_draft_saved` 关闭等待+重开复核（`src/backend/cbrowser/agent_executor/sites/reddit.py:422-470`，调用方 `reddit.py:484-489`、`reddit.py:552-554`），见 f0021 本轮探针。
- t0383_code_f0003：已消除（维持）。`reddit.py:521` 作者精确不等拒绝。
- t0383_code_f0004：已消除（维持）。`reddit.py:328-336` `removeprefix("r/")`+`strip("/")`+字符集校验。
- t0383_code_f0005：已消除（维持）。`reddit.py:499-504` thingid 形态校验、`reddit.py:507-513` 再 `json.dumps` 嵌入。
- t0383_code_f0006：已消除（维持）。youtube 首页 fetch 不导航 watch，套件复跑通过。
- t0383_code_f0007：已消除（维持）。video_id 字符集校验+`quote`+`json.dumps`，套件复跑通过。
- t0383_code_f0008：已消除（维持）。subtitle trigger 后有界轮询截获，套件复跑通过。
- t0383_code_f0009：已消除（维持）。linux_do/v2ex 登录风控改整文档选择器，套件复跑通过。
- t0383_code_f0010：已消除（维持）。v2ex create-topic 基线 occurrence 增长验证，套件复跑通过。
- t0383_code_f0011：已消除（维持）。twitter `_tweet_detail` 焦点 id 精确锚定，套件复跑通过。
- t0383_code_f0012：已消除（维持）。两站 `credential_alias` 必填，套件复跑通过。
- t0383_code_f0013：已消除（维持）。youtube comments 合并 first+second 去重，套件复跑通过。
- t0383_code_f0014：已消除（维持）。会员专属判定改 badge 与状态合取，套件复跑通过。
- t0383_code_f0015：已消除（维持）。reddit search 按 type 分表提取（`reddit.py:63-114`）；本轮另核 per-type 就绪等待（`reddit.py:128-142`：按 type 选择器 `wait_for_expression` 15s，超时吞掉后仍提取，空结果不误报失败）。
- t0383_code_f0016：已消除（维持）。twitter 共用 `_media_files` 上限门，套件复跑通过。
- t0383_code_f0017：已消除（维持）。`linux_do.py:57-61` `status>=400` 统一熔断，本轮未回退。
- t0383_code_f0018：已消除（维持）。v2ex 签到双正证据，套件复跑通过。
- t0383_code_f0019：已消除。随 f0021 关闭：`_verify_draft_saved` 先有界轮询直至原编辑器稳定 identity 消失（`reddit.py:432-449`，10s/200 轮双界），再重开并轮询正文回显（`reddit.py:450-470`）；两 handler 均传入 `node_identity(editor)`（`reddit.py:488`、`reddit.py:553`）。
- t0383_code_f0020：已消除（维持）。`src/backend/cbrowser/agent_executor/sites/v2ex.py:55-59` `status>=400` 统一 `risk_error`，套件复跑通过。
- t0383_code_f0021：已消除。本轮独立探针 D（FakeSession 子类按 DOM 编辑器节点维护文本：`els.some` 由当前快照中实际存在编辑器节点的文本应答，不以 saved 标志短路）六变体结果：reply「Save 未落盘+原编辑器仍含原文」以 `verification_failed`（editor did not close after Save）拒绝且 Reply 仅点击 1 次（无重开）；reply「关闭+未落盘重开为空」以 `verification_failed`（draft text could not be verified）拒绝且 Reply 点击 2 次；reply「落盘+关闭+重开含原文」返回 `draft`；comment 同两场景分别拒绝（Join 点击 1 次）/返回 `draft`（Join 点击 2 次）；延迟关闭（Save 后第 5 次快照才消失）+重开含原文正常返回 `draft`，有界轮询无单快照误判。R3 误报机制（原编辑器未关闭时靠页面任意编辑器含原文误报）在两路径均关闭。
- 回归：`tests/unit/test_t0383_overseas_sites.py` + `tests/unit/test_t0380_site_framework.py` 共 62 passed 复跑确认，本轮改动面（reddit 关闭等待/search 按 type 等待/post 水合等待）无回归；续核 R3 后新增等待：search per-type 等待 `reddit.py:128-142`、post 水合等待 `reddit.py:228-233`（`shreddit-comment` 15s，超时吞掉保持零评论空结果），均有界且失败不伪造结果。`_wangwang_matches` key-scoped 精确匹配位于 `src/backend/cbrowser/agent_executor/sites/taobao.py:459-489`（t0382 载体），不在本 task diff 内（`runtime.py` 本轮未改），reddit `_find_parent_reply_ref`（`reddit.py:558-576`）保持原样，无跨任务回归面。

## 结论

- 前轮 finding 复核：f0001–f0021 全部已消除（f0021 为本轮关闭项，探针 D 六变体均符合预期；f0015 维持并含 per-type 就绪等待续核）。
- 本轮新发现：0 条
- 未进表的提示：文件过大仅提示：`src/backend/cbrowser/agent_executor/sites/twitter.py` 607 行、`reddit.py` 598 行、`youtube.py` 525 行、`v2ex.py` 425 行，均超 400 行拆分线、未达 800 行线；`_draft_reply`（`reddit.py:493-555`）分支偏多建议拆分（未产出独立缺陷，不另计）。另维持前轮提示：`reddit.py:596` draft-reply schema `required` 未列 `author` 而 handler（`reddit.py:496`）必填，口径不一致仅提示；`_verify_draft_saved` 的 `editor_identity=None` 分支跳过关闭等待（fail-open），但两调用方恒经 `_locate_editor`（`reddit.py:282-284` 过滤 identity 为空的节点）传入非空 identity，该分支当前不可达，仅提示不计 finding；media 类 search 就绪等待选择器（`reddit.py:134`）与提取选择器（`reddit.py:106`）不完全一致，但超时被吞后仍执行提取，仅影响等待时长，不计 finding。
- 总体判断：f0021 残留误报已关闭，AC-0005「保存与复核」在 comment/reply 两路径均成立，无未解决 critical/important，PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。五站注册 overseas_proxy、动作精确集与 profile_required 由套件 62 passed 复跑确认（`tests/unit/test_t0383_overseas_sites.py:320-359`）。
- AC-0002：TICK-VALID，re_verified。queryId 动态提取、最高码率/原图、先附件后正文与无重试由套件确认，本轮未触及 twitter 路径。
- AC-0003：TICK-VALID，re_verified。首页 fetch 不导航、转义、有界轮询截获、评论合并、会员判定由套件确认，本轮未触及 youtube 路径。
- AC-0004：TICK-VALID，re_verified。整文档风控选择器、基线增长、别名必填、签到正证据与两站 `status>=400` 熔断由套件确认。
- AC-0005：TICK-VALID，re_verified。无最终提交动作（`reddit.py:590-596` 仅 draft-\* 写动作）、五适配器无 `173` 硬编码；关闭等待+重开复核经探针 D 六变体独立复验（`reddit.py:422-470`）。
- AC-0006：TICK-VALID，trust_prior。依赖 progress.md:34 脱敏记录：173=#96 对应、原代理与 config_pending=false、切换/还原复核 false、五站回执与 reddit 草稿，条文要素齐备；live 值无法独立复跑。

coverage = 5/6

verdict: PASS

## Round 5 (2026-12-13T22:41:12+08:00)

reviewed_scope: dccb01c642de48b7

### 范围确认（相对 R4）

- 生产代码相对 R4 PASS 无变化：六个生产文件修改时间全部早于 R4 报告写入时刻（22:30:59）——`builtins.py` 21:36、`linux_do.py` 21:50、`youtube.py` 21:50、`v2ex.py` 22:06、`twitter.py` 22:25、`reddit.py` 22:27；仅测试文件在 R4 后修改（`tests/unit/test_t0383_overseas_sites.py` 22:38）。行数与 R4 结论逐字一致：`twitter.py` 607、`reddit.py` 598、`youtube.py` 525、`v2ex.py` 425、`linux_do.py` 350。
- R4 已审范围内的 reddit 等待逻辑锚点不变：search 按 type 就绪等待 `src/backend/cbrowser/agent_executor/sites/reddit.py:128-142`、post 水合等待 `reddit.py:228-233`、`_verify_draft_saved` 关闭等待+重开复核 `reddit.py:422-470`、`_draft_reply` 定义 `reddit.py:493` 均与 R4 引用行号一致，无回归面。
- 套件复跑：`tests/unit/test_t0383_overseas_sites.py` + `tests/unit/test_t0380_site_framework.py` 共 64 passed（t0383 现 37 例 = R4 时 35 例 +2 新测试，恰好对应派审说明）。

### 前轮 finding 复核

- t0383_code_f0001：已消除（维持）。`docs/tasks/t0383_overseas_media_community_sites_cli/progress.md:34` 部署记录要素齐备（173 对应 `#96`、原代理与 `config_pending=false`、切换/还原复核、五站回执与 reddit 草稿），本轮未改；live 值按 trust_prior。
- t0383_code_f0002：已消除（维持）。draft-comment/draft-reply 关闭等待+重开复核 `reddit.py:422-470` 未变。
- t0383_code_f0003：已消除（维持）。`reddit.py:521` 作者精确不等拒绝，生产文件 R4 后未改。
- t0383_code_f0004：已消除（维持）。`reddit.py:328-336` 社区名规范化校验未变。
- t0383_code_f0005：已消除（维持）。`reddit.py:499-513` thingid 校验+`json.dumps` 嵌入未变。
- t0383_code_f0006：已消除（维持）。youtube 首页 fetch 不导航 watch，`youtube.py` 修改时间 21:50 早于 R4。
- t0383_code_f0007：已消除（维持）。youtube video_id 校验+转义未变。
- t0383_code_f0008：已消除（维持）。youtube subtitle 有界轮询截获未变。
- t0383_code_f0009：已消除（维持）。linux_do/v2ex 整文档风控选择器未变。
- t0383_code_f0010：已消除（维持）。v2ex create-topic 基线增长验证 `v2ex.py:357-372` 未变。
- t0383_code_f0011：已消除（维持）。twitter `_tweet_detail` 焦点锚定未变（`twitter.py` 22:25 早于 R4 报告）。
- t0383_code_f0012：已消除（维持）。两站 `credential_alias` 必填未变。
- t0383_code_f0013：已消除（维持）。youtube comments 合并去重未变。
- t0383_code_f0014：已消除（维持）。会员判定合取条件未变。
- t0383_code_f0015：已消除（维持）。reddit search 按 type 分表+就绪等待 `reddit.py:63-142` 未变。
- t0383_code_f0016：已消除（维持）。twitter 共用 `_media_files` 上限门未变。
- t0383_code_f0017：已消除（维持）。`linux_do.py:57-61` `status>=400` 熔断未变。
- t0383_code_f0018：已消除（维持）。v2ex 签到双正证据未变。
- t0383_code_f0019：已消除（维持）。随 f0021 关闭，`_verify_draft_saved` `reddit.py:422-470` 未变。
- t0383_code_f0020：已消除（维持）。`v2ex.py:55-59` `status>=400` 统一熔断未变。
- t0383_code_f0021：已消除（维持）。原编辑器关闭等待+重开锚定逻辑 `reddit.py:432-470` 未变，R4 探针六变体结论在本范围不变。

### 新测试抽查（code 轴，仅确认触达生产路径）

- `test_v2ex_create_topic_publish_success`（`tests/unit/test_t0383_overseas_sites.py:887-900`）：经真实 handler 触达 `src/backend/cbrowser/agent_executor/sites/v2ex.py:323` 的 `_create_topic`，publish+confirm 越过双门（`v2ex.py:324`、`v2ex.py:344`）后点击提交 `v2ex.py:349` 并以标题增长返回 `published`（`v2ex.py:364-365`）；Fake 点击「创建主题」追加 `created_title`（测试文件 `:141-142`）使增长条件真实成立，断言 `published` + 点击记录，非恒真。
- `test_twitter_reply_publish_gate`（`tests/unit/test_t0383_overseas_sites.py:903-909`）：触达 `src/backend/cbrowser/agent_executor/sites/twitter.py:552-558` 的 `_reply` 首行双门，publish 未 confirm 时在任何参数解析/打开/推送前抛 `confirmation_required`，断言零 session 调用，与生产门位置一致。
- `community` 断言（`tests/unit/test_t0383_overseas_sites.py:843`）：夹具值 `"test"`（`:825`）经生产 `reddit.py:249` 透传返回，逐字断言有效（JS 克隆移除的执行覆盖属 test 轴残余 minor，不属 code finding）。

## 结论

- 前轮 finding 复核：f0001–f0021 全部已消除（维持 R4），生产 diff 相对 R4 为零（修改时间、行数、锚点行号三重一致）。
- 本轮新发现：0 条
- 未进表的提示：文件过大提示维持 R4（`twitter.py` 607 行、`reddit.py` 598 行、`youtube.py` 525 行、`v2ex.py` 425 行，均超 400 行拆分线、未达 800 行线），不另计 finding；`reddit.py` draft-reply schema `required` 未列 `author` 的口径提示维持 R4。
- 总体判断：R4 后仅测试文件变更，生产代码零回归；2 个新测试各触达真实生产 handler/门禁路径，`community` 断言补齐字段逐字校验，AC 打勾全部成立，PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。五站注册 overseas_proxy、动作精确集与 profile_required 由套件 64 passed 复跑确认（`tests/unit/test_t0383_overseas_sites.py:320-359`）。
- AC-0002：TICK-VALID，re_verified。queryId 动态提取、最高码率/原图、先附件后正文与无重试由套件确认；新 reply publish 缺 confirm 门禁用例触达 `twitter.py:553-558`（测试 `:903-909`）。
- AC-0003：TICK-VALID，re_verified。首页 fetch 不导航、转义、有界轮询截获、评论合并、会员判定由套件确认，`youtube.py` 相对 R4 未改。
- AC-0004：TICK-VALID，re_verified。整文档风控选择器、基线增长、别名必填、签到正证据与两站 `status>=400` 熔断由套件确认；新 create-topic 发布成功用例触达 `v2ex.py:349` 点击与 `:364` 增长判定（测试 `:887-900`）。
- AC-0005：TICK-VALID，re_verified。无最终提交动作（`reddit.py:590-596` 仅 draft-\* 写动作）、五适配器无 `173` 硬编码（grep 无命中）；关闭等待+重开复核维持 R4 探针结论（`reddit.py:422-470`）；新增 `community` 逐字断言触达 `reddit.py:249`（测试 `:843`）。
- AC-0006：TICK-VALID，trust_prior。依赖 `docs/tasks/t0383_overseas_media_community_sites_cli/progress.md:34` 脱敏记录：173=#96 对应、原代理与 config_pending=false、切换/还原复核 false、五站回执与 reddit 草稿，条文要素齐备；live 值无法独立复跑。

coverage = 5/6

verdict: PASS
