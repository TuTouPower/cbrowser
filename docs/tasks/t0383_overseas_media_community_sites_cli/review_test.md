# Task review t0383（reviewer_focus: 测试）

- task：`t0383_overseas_media_community_sites_cli`
- spec：`docs/tasks/t0383_overseas_media_community_sites_cli/task.md`
- diff_anchor：`af7bd06b5480691ef3253a353bc1a4b65d250256`
- target：相对 diff_anchor 的完整 diff
- round：1
- reviewed_at：2026-12-13T21:46:33+08:00

reviewed_scope: 0e1626d781d4aa77

## Findings

### t0383_test_f0001 - queryId 提取测试覆盖死代码平行实现，生产 JS 路径被 Fake 罐头返回掩盖

- 严重度：critical
- 锚点：AC-0002「动态提取对应操作的 queryId（无硬编码 queryId）」
- 位置：`tests/unit/test_t0383_overseas_sites.py:156`、`tests/unit/test_t0383_overseas_sites.py:271`、`src/backend/cbrowser/agent_executor/sites/twitter.py:41`、`src/backend/cbrowser/agent_executor/sites/twitter.py:173`
- 问题：`extract_query_id` 全仓仅测试引用，生产 `_csrf_and_qid` 用内联 JS 正则重复实现（twitter.py:173），该 JS 从未被测试执行；FakeSession.extract 对任何含 `operationName`+`queryId` 的表达式无条件返回 `QIDvalue123`（test:156-157）。reviewer 探针：以不存在的操作名 `BogusOpDoesNotExist` 调 `_csrf_and_qid` 同样得 `QIDvalue123`。JS 正则写错、匹配错操作、硬编码 qid 三类变异均保持 16 测试全绿。纯 Python helper 属平行实现冒充覆盖。
- 建议：删除死 helper 或令生产路径复用它；Fake 按表达式中目标 operation 从队列 bundle 文本真实提取，断言请求 URL 中 qid 与 operation 对应且错误 operation 报错。

### t0383_test_f0002 - Linux.do CF 等待翻转测试不判别等待接线

- 严重度：important
- 锚点：AC-0004「强制等待脱离 Cloudflare 挑战」
- 位置：`tests/unit/test_t0383_overseas_sites.py:363`、`src/backend/cbrowser/agent_executor/sites/linux_do.py:36`
- 问题：测试仅断言最终 status 结果，未断言等待发生（调用次序/翻转后才 fetch）。reviewer 变异探针：将 `SiteContext.wait_cloudflare_clear` 置为空操作后同场景仍得相同结果——因 `detect_risk_signal`（runtime.py:117）不匹配 `Just a moment`（仅 `is_cloudflare_challenge`:127 匹配，供等待函数用），跳过等待后 `assert_no_risk` 不拦截，Fake fetch 队列无条件成功。删除 linux_do.\_open 的等待调用测试仍绿。
- 建议：断言 fetch 发生在 title 翻转之后（如记录 Fake extract 的 title 轮询次数/时序），或令 Fake fetch 在 CF 未清时返回非 JSON。

### t0383_test_f0003 - Reddit draft-reply 作者拒绝不可判别且快乐路径零覆盖

- 严重度：important
- 锚点：AC-0005「draft-reply 核对父评论 thingid 与作者」「严格止步草稿」
- 位置：`tests/unit/test_t0383_overseas_sites.py:467`、`src/backend/cbrowser/agent_executor/sites/reddit.py:326`、`src/backend/cbrowser/agent_executor/sites/reddit.py:353`
- 问题：测试只断言错误码 `target_not_found` 且零输入，但作者不匹配（reddit.py:327-331）与 Reply 未锚定（reddit.py:354-358）产生同一错误码、同样零输入。探针实证：页面作者改为匹配值 `目标作者` 时同场景同断言全过（Reply 未锚定错误）。删除作者校验变异存活。且 draft-reply 快乐路径（Reply 锚定 reddit.py:337-365、Cancel→Save、Comment 诱饵不点）无任何测试。
- 建议：错误断言细化到消息/details 的 author mismatch；补快乐路径：作者匹配+锚定 Reply 存在时断言输入文本、点击次序与 Comment 诱饵未点击。

### t0383_test_f0004 - V2EX once 令牌、签到确认门禁与写门禁零覆盖

- 严重度：important
- 锚点：AC-0004（V2EX 发帖回帖未传 `--publish --confirm` 不提交）；spec 测试策略「V2EX once 与 Turnstile 熔断」
- 位置：`tests/unit/test_t0383_overseas_sites.py:59`、`src/backend/cbrowser/agent_executor/sites/v2ex.py:240`、`src/backend/cbrowser/agent_executor/sites/v2ex.py:253`、`src/backend/cbrowser/agent_executor/sites/v2ex.py:301`
- 问题：FakeSession 为签到预置的 `checkin_calls`/redeem 逻辑（test:59,164-168）无测试调用，dead machinery；无测试调用 v2ex `daily-checkin`/`create-topic`/`reply` handler。删除 `_once_token` 调用（v2ex.py:313,350）、删除签到 `--confirm` 门禁（v2ex.py:254）或按钮消失复核，全部测试仍绿。spec 测试策略点名的 once 覆盖缺失。
- 建议：补签到无 confirm 拒绝（零导航）、once 缺失拒绝提交、create/reply 默认不发布且 publish 无 confirm 拒绝三组测试并断言送达参数。

### t0383_test_f0005 - Reddit 评论树父子正文隔离零测试

- 严重度：important
- 锚点：AC-0005「解析 shreddit-comment 评论树并隔离父子正文」；spec 测试策略「Reddit 评论树隔离」
- 位置：`src/backend/cbrowser/agent_executor/sites/reddit.py:139`、`src/backend/cbrowser/agent_executor/sites/reddit.py:174`
- 问题：无测试调用 reddit `post` handler 或覆盖 `_POST_JS` 的 clone 后移除嵌套 `shreddit-comment`（reddit.py:147-148）及 thingid/depth/permalink 提取。删除嵌套移除逻辑、破坏父子文本隔离，全部测试仍绿（仅注册清单含 `post` 名）。
- 建议：补 handler 级测试：以含父子评论的页面数据断言每条 text 不含子评论正文且 thingid/depth/permalink/author 字段正确；JS 隔离逻辑需 Fake 支持 DOM 克隆或提取至 Python 侧可测。

### t0383_test_f0006 - 五站 schema 自省与 profile 门禁仅测 twitter 一站

- 严重度：minor
- 锚点：AC-0001「五站全部子命令可通过 site schema 自省并强制要求显式 --profile」
- 位置：`tests/unit/test_t0383_overseas_sites.py:241`、`tests/unit/test_t0383_overseas_sites.py:256`
- 问题：套件内仅注册集断言 + twitter status 的 profile_required，无五站 schema 循环（对照 t0382 同类测试有 schema 用例）。reviewer 探针复跑五站 `schema` 均 code=0（twitter 9 / youtube 10 / linux_do 11 / v2ex 13 / reddit 7 动作），行为本身成立，仅套件缺回归绑定。
- 建议：补五站 schema 动作名与注册集一致断言及至少一例 profile_required 循环。

### t0383_test_f0007 - 弱断言与重复写路径未测（信号精度、推送参数、重复 handler）

- 严重度：minor
- 锚点：AC-0002 / AC-0004 / AC-0005 子条款
- 位置：`tests/unit/test_t0383_overseas_sites.py:385`、`tests/unit/test_t0383_overseas_sites.py:338`、`tests/unit/test_t0383_overseas_sites.py:440`、`src/backend/cbrowser/agent_executor/sites/twitter.py:512`、`src/backend/cbrowser/agent_executor/sites/linux_do.py:247`
- 问题：四处精度缺口——429 测试只断言异常类型不断言 `rate_limited` signal（linux_do.py:54）；推特成功路径不断言 `control.pushed` 与 `set_input_files` 文件参数即 sandbox 路径（twitter.py:454,462），跳过 /exchange 推送变异存活（顺序本身 test:343 已判别）；draft-post 不断言标题逐字输入与正文输入（reddit.py:256,265），只点 Save Draft 的 Fake 仍置 draft 标记；twitter `reply` 与 linux_do `create-topic` 为 post/reply 的重复实现路径，门禁/顺序零直测。
- 建议：逐项补 signal 与参数断言；reply/create-topic 各补门禁+顺序一例。

## 结论

- 改测方向复核：无（diff 仅新增测试文件，无既有测试修改；危险模式扫描无 .skip/.only/恒真断言/注释断言/静默错误命中）
- 本轮新发现：7 条（critical 1、important 4、minor 2）
- 未进表的提示：twitter 双 Schema（parse_user_schema core/legacy）与 note_tweet 解包、media 下载落盘、youtube `_video` handler 不触发播放与 SAPISID 头组装接线、linux_do create-topic CSRF publish 路径、各站只读 handler 字段投影——可选覆盖扩展；AC-0006 记录未明示 `config_pending=false` 核对值及选择器与 AC 指定环境对应关系，合并前人工抽查
- 总体判断：queryId 与 CF 等待两条核心条款测试为假绿/不可判别，draft-reply 作者校验、V2EX once 门禁、Reddit 评论树隔离无有效测试，FAIL
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。注册集精确断言（test:241-253）+ reviewer 五站 schema 探针均 code=0
- AC-0002：TICK-VOID，trust_prior。queryId 生产 JS 路径被死 helper 与 Fake 罐头掩盖（f0001，BogusOp 探针同 qid），仅剩实施侧实测自述；最高码率/原图/发推门禁次序/超时单点测试本身有效
- AC-0003：TICK-VALID，re_verified。SAPISIDHASH 独立 sha1 向量（test:308）、括号平衡含字符串内 `}`（test:310）、pot 的 v 校验 OTHER 在前（test:313）均判别，注册精确集排除下载/点赞动作
- AC-0004：TICK-VOID，trust_prior。CF 等待空操作变异存活（f0002）、V2EX once/签到/写门禁零覆盖（f0004）；429/Turnstile/图形验证码零输入拒绝本身有效
- AC-0005：TICK-VOID，trust_prior。评论树隔离零测试（f0005）、draft-reply 作者拒绝不可判别（f0003，匹配作者探针同码同零输入）；draft-post/comment 诱饵不点与无写动作注册集有效，sites 目录 grep `173` 无命中
- AC-0006：TICK-VALID，trust_prior。[deploy] 仅可依赖实施记录（progress.md:34 五站结构化/熔断回执与 Reddit 真实草稿），reviewer 无法离线独立复跑

coverage = 2/6
建议合并前人工抽查 trust_prior 项

verdict: FAIL

## Round 2 (2026-12-13T22:05:00+08:00)

reviewed_scope: 35150eac3759268a

### t0383_test_f0008 - queryId 与 operation 对应关系未断言，硬编码/错配变异存活（前轮 f0001 修不彻底）

- 严重度：important
- 锚点：AC-0002「动态提取对应操作的 queryId（无硬编码 queryId）」
- 位置：`tests/unit/test_t0383_overseas_sites.py:325`、`tests/unit/test_t0383_overseas_sites.py:526`、`tests/unit/test_t0383_overseas_sites.py:556`、`src/backend/cbrowser/agent_executor/sites/twitter.py:213`
- 问题：死 helper / 罐头 Fake 已消除（生产单实现 `twitter.py:41`、`twitter.py:194`，Fake 按 operation 切窗 `test:160`，未知操作报错 `test:556`，首 qid 通配变异被纯函数用例杀死）。残余：无测试断言请求 URL 中 qid 与 operation 对应（纯函数仅断言 TweetDetail 与缺失为 None；TweetDetail 集成测试不断言 `fetched_urls`，Fake fetch 按 URL 中 operation 子串放行）。reviewer 变异探针：`_csrf_and_qid` 提取参数硬编码为 `TweetDetail`、GraphQL URL 硬编码 `QIDvalue123`，两变异均 25 测试全绿（存活）。
- 建议：补 status 快乐路径并断言 URL 含 `/QIDuser456/UserByRestId`，或在 TweetDetail 用例断言 `/QIDvalue123/TweetDetail`；纯函数补 `UserByRestId == "zzz"` 一例。

### t0383_test_f0009 - draft-reply 作者不匹配仍不可判别（前轮 f0003 修不彻底）

- 严重度：important
- 锚点：AC-0005「draft-reply 核对父评论 thingid 与作者」
- 位置：`tests/unit/test_t0383_overseas_sites.py:676`、`src/backend/cbrowser/agent_executor/sites/reddit.py:447`、`src/backend/cbrowser/agent_executor/sites/reddit.py:474`
- 问题：快乐路径已补（`test:650`，断言锚定 Reply 点击与输入）。错误作者用例未设任何 snapshot 节点、无 Reply 锚点，仅断言错误码 `target_not_found`（`test:692`）；作者不匹配（`reddit.py:447`）与 Reply 未锚定（`reddit.py:474`）同码同零输入。reviewer 变异探针：将作者校验置为 `if False:` 后错误作者与快乐路径两测试仍全绿（存活）。
- 建议：错误作者场景复用快乐路径的评论/Reply 节点，断言 message/details 为 author mismatch（如 `expected`/`author`）且 Reply 未点击、零输入。

### t0383_test_f0010 - V2EX reply 零覆盖、签到门禁弱断言、发帖默认门禁未测（前轮 f0004 修不彻底）

- 严重度：important
- 锚点：AC-0004「发帖与回帖未传 `--publish --confirm` 时不提交」；spec 测试策略「V2EX once 与 Turnstile 熔断」
- 位置：`tests/unit/test_t0383_overseas_sites.py:601`、`tests/unit/test_t0383_overseas_sites.py:609`、`src/backend/cbrowser/agent_executor/sites/v2ex.py:260`、`src/backend/cbrowser/agent_executor/sites/v2ex.py:316`、`src/backend/cbrowser/agent_executor/sites/v2ex.py:368`
- 问题：已修部分确认：create-topic 的 once 缺失（`test:625`，删 once 调用变异被杀）与 baseline 出现增长（`test:609`，`title in body` 变异被杀）判别有效；签到快乐路径结构在。残余三处：①签到仅测 `confirm=True` 且断言任意 call 参数含 `mission/daily/redeem`（`test:606`），该字符串亦出现在求值表达式中，删 `--confirm` 门禁、删 redeem 导航两变异均存活；②create-topic 两场景均为 publish+confirm，默认不发布与 publish 缺 confirm 分支（`v2ex.py:317`、`v2ex.py:337`）未测，删默认门禁变异存活；③`reply` handler（once、门禁、提交复核）无任何测试调用，删 `_once_token` 调用全量 25 测试仍绿。
- 建议：补签到无 confirm 拒绝（零导航）、断言导航至 `redeem?once=777`；create-topic/reply 各补默认态与 publish 缺 confirm 拒绝、reply 的 once 缺失拒绝并断言送达参数。

### t0383_test_f0011 - Reddit post 评论树与父子隔离仍零测试（前轮 f0005 未修）

- 严重度：important
- 锚点：AC-0005「解析 shreddit-comment 评论树并隔离父子正文」；spec 测试策略「Reddit 评论树隔离」
- 位置：`src/backend/cbrowser/agent_executor/sites/reddit.py:175`、`src/backend/cbrowser/agent_executor/sites/reddit.py:210`
- 问题：无测试调用 reddit `post` handler（套件内 reddit 仅 draft-\* 与注册集）。`_POST_JS` 克隆后移除嵌套 `shreddit-comment`（`reddit.py:183`）的 JS 隔离与 Python 侧字段归一化（`reddit.py:216`）均未执行。reviewer 变异探针：删除嵌套移除行、将 `depth` 归一化改为常数 999，两变异全量 25 测试仍绿（存活）。归一化层同样零覆盖，非仅 JS 层问题。
- 建议：补 handler 级测试（Fake 为 `_POST_JS` 表达式返回父子评论数据，断言 thingid/depth/permalink/author 与父正文不含子正文）；JS 克隆隔离需 Fake 模拟克隆移除或将隔离逻辑提取到 Python 侧可测。

### t0383_test_f0012 - 残余弱断言与重复写路径未测（前轮 f0007 修不彻底，minor）

- 严重度：minor
- 锚点：AC-0002 / AC-0004 / AC-0005 子条款
- 位置：`tests/unit/test_t0383_overseas_sites.py:398`、`tests/unit/test_t0383_overseas_sites.py:502`、`src/backend/cbrowser/agent_executor/sites/twitter.py:549`、`src/backend/cbrowser/agent_executor/sites/linux_do.py:259`
- 问题：已修部分确认：429 signal（`test:442`）、推特 `pushed` 列表（`test:396`）、draft-post 正文输入（`test:504`）、linux_do create-topic 发布路径（`test:636`）。残余四处：twitter `reply` handler 无测试（`twitter.py:549`，post 的门禁/顺序用例不能覆盖该重复实现）；linux_do create-topic 的 publish 缺 confirm 与默认态门禁（`linux_do.py:260`）未测，删默认门禁变异存活；推特 post 未断言 `set_input_files` 参数为沙箱路径，传本地路径变异存活；draft-post 标题断言为 `pressed == "cbrowser draft smoke test" or pressed == "标题"`（`test:503`），生产无该固定字符串，输入固定串变异存活。
- 建议：twitter reply 与 linux_do create-topic 各补门禁一例；断言 set_input_files 参数含 `/exchange/uploads/`；标题断言收紧为逐字等于入参标题。

## 结论

- 前轮 finding 复核：f0001 修不彻底（死 helper/罐头 Fake/未知操作已修，见 f0008）；f0002 已消除（Fake 在 CF 标题期对 current.json 返回 403，删 linux_do 等待调用变异被 `test_linux_do_cf_wait_then_status` 杀死）；f0003 修不彻底（快乐路径已补，作者分支仍不可判别，见 f0009）；f0004 修不彻底（create-topic once/baseline 已修，签到门禁断言与 reply/默认门禁仍缺，见 f0010）；f0005 仍存在（见 f0011）；f0006 已消除（五站 schema 循环 `test:293` 断言 code=0 且动作集与适配器一致，注册精确集防两侧同缩）；f0007 修不彻底（见 f0012，minor）
- 改测方向复核：无（相对 diff_anchor 仅新增一个测试文件，无既有测试修改；新增断言中 draft-post 标题析取弱化计入 f0012，非迁就实现的改测）。reviewer 变异探针在副本上执行，原文件未改；原套件复跑 25 passed
- 本轮新发现：5 条（important 4、minor 1），编号 f0008-f0012 均为前轮对应 finding 的残余续报
- 未进表的提示：`profile_required` 仍仅 twitter 一例（`test:310`），属 CLI 框架级门禁，schema 五站循环补齐后列为可选扩展；其余沿用前轮可选覆盖扩展（双 Schema/note_tweet 解包/media 落盘/youtube SAPISID 头组装接线/只读字段投影），不阻断
- 总体判断：CF 等待与 schema 两条已真修，queryId 核心假绿已消除；但 draft-reply 作者校验、V2EX 门禁/reply、Reddit 评论树、queryId URL 对应四处关键条款变异存活，FAIL
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。注册精确集（`test:278`）与五站 schema 循环（`test:293`）均有效，套件 25 passed
- AC-0002：TICK-VOID，trust_prior。queryId URL 对应与 twitter reply 路径变异存活（f0008、f0012）；码率筛选/原图/未知操作报错/post 门禁与超时本身有效
- AC-0003：TICK-VALID，re_verified。SAPISIDHASH 向量、括号平衡、pot 的 v 校验、视频不导航、字幕轮询、注册集排除下载/点赞均判别有效
- AC-0004：TICK-VOID，trust_prior。CF 等待与 429 已判别有效，但 V2EX 签到/reply/默认门禁变异存活（f0010），linux_do create-topic 门禁未测（f0012）
- AC-0005：TICK-VOID，trust_prior。评论树隔离零测试（f0011）、作者校验不可判别（f0009）；draft-post/comment 与无公开提交注册集有效，sites 目录 grep 环境名无命中
- AC-0006：TICK-VALID，trust_prior。[deploy] 依赖实施侧部署验证记录，reviewer 无法离线独立复跑

coverage = 2/6
建议合并前人工抽查 trust_prior 项

verdict: FAIL

## Round 3 (2026-12-13T22:12:16+08:00)

reviewed_scope: 2d2d6b234507c869

### t0383_test_f0013 - queryId URL 对应断言与夹具值同源，硬编码/错配变异存活（前轮 f0008 修不彻底）

- 严重度：important
- 锚点：AC-0002「动态提取对应操作的 queryId（无硬编码 queryId）」
- 位置：`tests/unit/test_t0383_overseas_sites.py:586`、`tests/unit/test_t0383_overseas_sites.py:171`、`src/backend/cbrowser/agent_executor/sites/twitter.py:195`、`src/backend/cbrowser/agent_executor/sites/twitter.py:222`
- 问题：实施方按 R2 建议补 fetched_urls 含 `/QIDvalue123/TweetDetail` 断言（test:586），但 Fake 默认 bundle 的 TweetDetail qid 同为 `QIDvalue123`（test:171），期望值与夹具同源。reviewer 变异探针（副本执行，套件 27 例）：M1 将 GraphQL URL 的 qid 硬编码为 `QIDvalue123` 存活；M2 将 `extract_query_id` 调用点操作硬编码为 `TweetDetail` 存活（Fake 按请求 OP 切窗、无 status 快乐路径，错配无从暴露）。纯函数例（test:356-358）只约束 helper 本身，不约束调用点与 URL 组装。
- 建议：tweet 用例改用唯一 qid 的 bundle（如 `QIDunique999`）并断言 URL 含该值；或补 status 快乐路径断言 URL 含 `/QIDuser456/UserByRestId`。

### t0383_test_f0014 - V2EX 签到与发帖门禁簇六探针存活（前轮 f0010 修不彻底）

- 严重度：important
- 锚点：AC-0004「发帖与回帖未传 `--publish --confirm` 时不提交」、spec「`daily-checkin`（带 `--confirm` 防误触并复核按钮消失）」「自动携带最新一次性 `once` Token」
- 位置：`tests/unit/test_t0383_overseas_sites.py:639`、`tests/unit/test_t0383_overseas_sites.py:642`、`tests/unit/test_t0383_overseas_sites.py:683`、`src/backend/cbrowser/agent_executor/sites/v2ex.py:267`、`src/backend/cbrowser/agent_executor/sites/v2ex.py:297`、`src/backend/cbrowser/agent_executor/sites/v2ex.py:324`、`src/backend/cbrowser/agent_executor/sites/v2ex.py:344`、`src/backend/cbrowser/agent_executor/sites/v2ex.py:376`、`src/backend/cbrowser/agent_executor/sites/v2ex.py:385`
- 问题：已修部分确认：reply 默认门禁（test:689-692，删默认门禁探针被杀）、create-topic once/baseline（test:652-666，删 once 调用探针被杀）。残余六探针在 27 例套件全部存活：删签到 `--confirm` 门禁；删 redeem 导航改为普通 daily 页（test:639 对全部 calls 做子串断言，求值 JS 表达式本身含 `mission/daily/redeem`，且无 confirm=False 拒绝用例，所谓导航断言未与求值表达式区分）；删 create-topic 默认门禁（两例均为 publish+confirm，test:651、661）；删 reply 的 `_once_token` 调用（reply 两例均未设 once 缺失场景）；删 reply 与 create-topic 的 publish 缺 confirm 门禁（无 publish=True、confirm=False 用例）。
- 建议：签到补 confirm=False 拒绝（零导航）并断言导航 URL 含 `redeem?once=777`；create-topic 与 reply 各补默认态、publish 缺 confirm 拒绝，reply 补 once 缺失拒绝并断言送达参数。

### t0383_test_f0015 - Reddit post 的 JS 父子隔离仍未执行、关键字段未断言（前轮 f0011 修不彻底）

- 严重度：important
- 锚点：AC-0005「解析 shreddit-comment 评论树并隔离父子正文」
- 位置：`tests/unit/test_t0383_overseas_sites.py:705`、`src/backend/cbrowser/agent_executor/sites/reddit.py:184`、`src/backend/cbrowser/agent_executor/sites/reddit.py:221`
- 问题：handler 已调用、depth 归一化已判别（depth 置常数探针被 test:722、724 杀死）。残余两探针存活：删 `_POST_JS` 克隆后移除嵌套 `shreddit-comment` 一行（reddit.py:184），Fake 经 dom_values 返回已隔离的罐头数据（test:707-715），生产 JS 从未执行，父正文不含子正文这一 AC 子句无测试证据；将 thingid/permalink/author 归一化清空（reddit.py:221-224），test:721-724 未断言三字段，全部存活。
- 建议：断言 thingid/permalink/author 逐字；JS 克隆隔离需 Fake 模拟克隆移除，或将隔离逻辑提取到 Python 侧可测（同 f0001 修法）。

### t0383_test_f0016 - twitter reply 与 linux_do create-topic 门禁、沙箱路径参数未测（前轮 f0012 修不彻底，minor）

- 严重度：minor
- 锚点：AC-0002 / AC-0004 子条款
- 位置：`src/backend/cbrowser/agent_executor/sites/twitter.py:549`、`src/backend/cbrowser/agent_executor/sites/linux_do.py:260`、`tests/unit/test_t0383_overseas_sites.py:430`、`tests/unit/test_t0383_overseas_sites.py:669`
- 问题：已修确认：429 signal（test:474）、推特 pushed（test:428）、draft-post 正文输入（test:536）与标题收紧为逐字等于入参（test:535，原析取断言已消除）。残余三处：twitter `reply` handler 无测试调用（套件内无 `_handler(TWITTER_ADAPTER, "reply")`，删其门禁/顺序无感）；linux_do `create-topic` 仅 publish+confirm 一例（test:669-680），删默认门禁探针存活；推特 post 未断言 `set_input_files` 参数（test:430 仅断言次序），改传本地路径探针存活。
- 建议：twitter reply 与 linux_do create-topic 各补门禁一例；断言 set_input_files 参数为 `/exchange/uploads/` 沙箱路径。

## 结论

- 前轮 finding 复核：f0008 修不彻底（URL 断言已补但与夹具值同源，见 f0013）；f0009 已消除（wrong-author 夹具已含锚定 Reply 且断言未点击 test:762、777，删作者校验探针被杀）；f0010 修不彻底（reply 默认门禁与 create-topic once 已判别，签到与剩余门禁见 f0014）；f0011 修不彻底（见 f0015）；f0012 修不彻底（见 f0016，minor）；f0001-f0007 维持前轮已消除结论
- 改测方向复核：无迁就实现的改测（本轮新增断言均为加严：URL 断言、锚定 Reply 未点击、标题逐字；既有弱断言 test:639 原样未改、未弱化，计入 f0014）。reviewer 变异探针在副本执行、原文件未改（git status 与派审时一致）；原套件复跑 27 passed；危险模式扫描无 `.skip`/`.only`/恒真断言/注释断言/静默错误命中
- 本轮新发现：4 条（important 3、minor 1），编号 f0013-f0016，均为前轮对应 finding 的残余续报
- 未进表的提示：无（前轮可选覆盖扩展不重复；`profile_required` 仍仅 twitter 一例，属框架级门禁，可选）
- 总体判断：draft-reply 作者校验已真修，但 queryId URL 对应、V2EX 签到/发帖门禁簇、Reddit JS 父子隔离三处关键条款变异存活，FAIL
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。注册精确集（`tests/unit/test_t0383_overseas_sites.py:310`）与五站 schema 循环（`tests/unit/test_t0383_overseas_sites.py:325`）均有效，套件 27 passed
- AC-0002：TICK-VOID，trust_prior。queryId URL 对应硬编码/错配两探针存活（f0013）；码率筛选/原图/post 门禁次序/超时判别有效，twitter reply 路径未测（f0016）
- AC-0003：TICK-VALID，re_verified。SAPISIDHASH 向量、括号平衡、pot 的 v 校验、视频不导航、字幕轮询、注册集排除下载/点赞均判别有效
- AC-0004：TICK-VOID，trust_prior。V2EX 签到门禁/redeem 导航、create-topic 默认与 publish-confirm 门禁、reply once 与 publish-confirm 门禁六探针存活（f0014）；reply 默认门禁与 create-topic once 已判别，linux_do create-topic 门禁未测（f0016）
- AC-0005：TICK-VOID，trust_prior。JS 父子隔离与 thingid/permalink/author 字段探针存活（f0015）；作者校验已真修（删校验探针被杀），draft-post/comment 与无公开提交注册集有效
- AC-0006：TICK-VALID，trust_prior。[deploy] 依赖实施侧部署验证记录，reviewer 无法离线独立复跑

coverage = 2/6
建议合并前人工抽查 trust_prior 项

verdict: FAIL

## Round 4 (2026-12-13T22:23:26+08:00)

reviewed_scope: 02a7af960597d3fb

### t0383_test_f0017 - queryId URL 对应仍与夹具/被测 helper 同源，两探针存活（前轮 f0013 修不彻底）

- 严重度：important
- 锚点：AC-0002「动态提取对应操作的 queryId（无硬编码 queryId）」
- 位置：`tests/unit/test_t0383_overseas_sites.py:567`、`tests/unit/test_t0383_overseas_sites.py:599`、`tests/unit/test_t0383_overseas_sites.py:603`、`src/backend/cbrowser/agent_executor/sites/twitter.py:195`、`src/backend/cbrowser/agent_executor/sites/twitter.py:222`
- 问题：本轮改动仅把字面期望值换成 `extract_query_id(session.bundle_text, "TweetDetail")`（test:599-600），期望值仍与夹具 bundle 同源、且由被测 helper 本身计算；夹具 TweetDetail qid 未换唯一值（test:568 仍为 `QIDvalue123`），status 快乐路径仍无（test:603 仅未知操作报错）。reviewer 副本变异探针（套件 31 例，原文件未改）：M1 GraphQL URL qid 硬编码为夹具值 `QIDvalue123` 存活；M2 `_csrf_and_qid` 提取操作硬编码为 `TweetDetail` 存活；仅硬编码其它值（`WRONGQID`）被 test:600 杀死。非 TweetDetail 操作的 qid 对应（status 的 `UserByRestId`、user 的 `UserByScreenName`）无 URL 级证据。
- 建议：补 status 快乐路径并断言 URL 含 `/QIDuser456/UserByRestId`（或第二组唯一 qid 的 TweetDetail 夹具），使硬编码夹具值与错操作提取两类变异均被杀。

### t0383_test_f0018 - V2EX create-topic 双门禁、reply publish-confirm 门禁与签到按钮消失复核未测（前轮 f0014 修不彻底）

- 严重度：important
- 锚点：AC-0004「发帖与回帖未传 `--publish --confirm` 时不提交」；范围「`daily-checkin`（带 `--confirm` 防误触并复核按钮消失）」
- 位置：`tests/unit/test_t0383_overseas_sites.py:648`、`tests/unit/test_t0383_overseas_sites.py:667`、`tests/unit/test_t0383_overseas_sites.py:727`、`tests/unit/test_t0383_overseas_sites.py:768`、`src/backend/cbrowser/agent_executor/sites/v2ex.py:297`、`src/backend/cbrowser/agent_executor/sites/v2ex.py:300`、`src/backend/cbrowser/agent_executor/sites/v2ex.py:324`、`src/backend/cbrowser/agent_executor/sites/v2ex.py:344`、`src/backend/cbrowser/agent_executor/sites/v2ex.py:376`
- 问题：已修部分确认（副本探针被杀）：签到删 `--confirm` 门禁、redeem 导航改为普通 daily 页（test:654-664 精确断言 `redeem?once=777` 与零调用拒绝）、reply 删 once 调用、reply 删默认门禁、create-topic 删 once 调用。残余四探针在 31 例套件全部存活：删 create-topic 默认门禁（v2ex.py:344，两例均为 publish+confirm，test:727-751）；删 create-topic 的 publish 缺 confirm 门禁（v2ex.py:324，无 publish=True、confirm=False 用例）；删 reply 的 publish 缺 confirm 门禁（v2ex.py:376，reply 三例分别为 publish+confirm 的 once 缺失、默认态与 publish+confirm 快乐路径，test:667、768）；签到按钮消失复核改为立即返回（v2ex.py:300-311，Fake 第二次求值恒返回 falsy，未建模按钮仍在场景）。另删 create-topic 提交点击（v2ex.py:349）亦存活（无 publish 成功用例）。
- 建议：create-topic 与 reply 各补 publish=True、confirm=False 拒绝（零调用）一例，create-topic 补默认态拒绝与 publish 成功（断言点击创建主题且标题越过基线）；签到补按钮仍在时 `verification_failed` 一例（Fake 求值序建模）。

### t0383_test_f0019 - Reddit 父子隔离的实际机制（JS 克隆移除嵌套评论）仍未执行（前轮 f0015 修不彻底）

- 严重度：important
- 锚点：AC-0005「解析 `shreddit-comment` 评论树并隔离父子正文」
- 位置：`tests/unit/test_t0383_overseas_sites.py:790`、`src/backend/cbrowser/agent_executor/sites/reddit.py:183`、`src/backend/cbrowser/agent_executor/sites/reddit.py:210`
- 问题：已修部分确认（副本探针被杀）：thingid/permalink/author 清空、depth 置常数均被 test:807-812 杀死，Python 侧字段归一化（reddit.py:219-226）判别有效。残余：隔离机制本体是 `_POST_JS` 的克隆后移除嵌套 `shreddit-comment`（reddit.py:183-184），Fake 经 `dom_values` 返回已隔离的罐头数据（test:792-801，父正文预置为「不含子评论」文本），生产 JS 从未被执行；删该行探针存活。test:808 断言的是罐头文本透传，非隔离行为。实施记录中 reddit 实测仅 status 与 draft-post，无 post 评论树实机读证据可替代。另 `community` 清空探针存活（test:790-812 未断言该字段）。
- 建议：将父子隔离逻辑提取到 Python 侧可测（同 queryId 修法），或 Fake 模拟克隆移除语义（对 JS 返回含嵌套的原始结构由测试侧真实移除后断言）；断言字段补 `community` 逐字。

### t0383_test_f0020 - twitter reply 的 publish-confirm 门禁与发布路径未测（前轮 f0016 修不彻底，minor）

- 严重度：minor
- 锚点：AC-0002「未传 `--publish --confirm` 不点击提交」
- 位置：`tests/unit/test_t0383_overseas_sites.py:697`、`src/backend/cbrowser/agent_executor/sites/twitter.py:550`、`src/backend/cbrowser/agent_executor/sites/twitter.py:577`
- 问题：已修部分确认（副本探针被杀）：twitter reply 删默认门禁（test:697-708）、post 传本地路径替代沙箱路径（test:435 断言 `/exchange/uploads/v.mp4`）、linux_do create-topic 删默认与 publish-confirm 门禁（test:680-694）均被杀。残余两探针存活：删 twitter reply 的 publish 缺 confirm 门禁（twitter.py:550，无 publish=True、confirm=False 用例）；删 reply 发布调用 `_publish_tweet`（twitter.py:579，无 publish+confirm 快乐路径用例）。
- 建议：补 twitter reply 的 publish 缺 confirm 拒绝（零点击）与 publish+confirm 成功（断言点击 tweetButton 且 toast 复核）各一例。

## 结论

- 前轮 finding 复核：f0013 修不彻底（期望值改由被测 helper 从夹具计算，M1/M2 仍存活，见 f0017）；f0014 修不彻底（签到 confirm/redeem 导航、reply once/默认、create-topic once 已判别；create-topic 双门禁、reply publish-confirm 门禁、签到按钮消失复核与 create 成功路径仍存活，见 f0018）；f0015 修不彻底（thingid/permalink/author/depth 归一化已判别；JS 克隆移除与 community 断言仍缺，见 f0019）；f0016 修不彻底（linux_do 双门禁、沙箱路径、twitter reply 默认态已判别；twitter reply publish-confirm 门禁与发布路径仍缺，见 f0020，minor）。其余前轮已消除结论维持：f0009 删作者校验探针仍被 test:841-865 杀死（锚定 Reply 夹具 + 未点击断言），f0002 CF 等待、f0006 五站 schema 循环仍有效
- 改测方向复核：无迁就实现的改测（本轮相对 R3 的测试改动均为新增用例/加严断言：签到精确导航与零调用拒绝、reply once 缺失、linux_do 双门禁、twitter reply 默认态、沙箱路径、post 字段逐字、wrong-author 未点击；无删除/反转既有 expect；qid 期望改为 helper 计算值属同源弱化而非迁就实现输出，计入 f0017）。reviewer 变异探针在副本执行、原文件未改（`git status` 与派审时一致）；原套件复跑 31 passed；危险模式扫描无 `.skip`/`.only`/恒真断言/注释断言/静默错误命中
- 本轮新发现：4 条（important 3、minor 1），编号 f0017-f0020，均为前轮对应 finding 的残余续报
- 未进表的提示：无（第二批探针中 create-topic 提交点击、签到按钮消失复核、community 清空、twitter reply 发布调用四项存活已折叠进 f0018-f0020，不另立项；前轮可选覆盖扩展不重复）
- 总体判断：签到/V2EX reply/linux_do 门禁与 Reddit 字段归一化已真修，但 queryId 对应同源、V2EX create-topic 门禁簇、Reddit JS 父子隔离三处关键条款变异仍存活，FAIL
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。注册精确集（`tests/unit/test_t0383_overseas_sites.py:316`）与五站 schema 循环（`tests/unit/test_t0383_overseas_sites.py:331`）均有效，套件 31 passed
- AC-0002：TICK-VOID，trust_prior。queryId URL 对应夹具值硬编码与错操作提取两探针存活（f0017），twitter reply 发布门禁未测（f0020）；码率筛选/原图/post 门禁次序/沙箱路径/超时判别有效
- AC-0003：TICK-VALID，re_verified。SAPISIDHASH 向量、括号平衡、pot 的 v 校验、视频不导航、字幕轮询、注册集排除下载/点赞均判别有效
- AC-0004：TICK-VOID，trust_prior。V2EX create-topic 默认/publish-confirm 门禁、reply publish-confirm 门禁、签到按钮消失复核探针存活（f0018）；linux_do 双门禁、签到 confirm/redeem 导航、reply once/默认、create-topic once 已判别
- AC-0005：TICK-VOID，trust_prior。JS 克隆移除嵌套评论探针存活、community 未断言（f0019）；作者校验、thingid/permalink/author/depth 归一化、draft-post/comment 与无公开提交注册集有效，sites 目录 grep 环境名无命中
- AC-0006：TICK-VALID，trust_prior。[deploy] 依赖实施侧部署验证记录（五站只读/熔断回执、Reddit 真实草稿、代理还原且 `config_pending=false`），reviewer 无法离线独立复跑

coverage = 2/6
建议合并前人工抽查 trust_prior 项

verdict: FAIL

## Round 5 (2026-12-13T22:36:48+08:00)

reviewed_scope: 94f4b516dbdbab70

### t0383_test_f0021 - V2EX create-topic 发布成功分支未测：删提交点击/反转增长比较存活（前轮 f0018 修不彻底，minor）

- 严重度：minor
- 锚点：AC-0004 子条款（发帖行为；负向门禁子句已全测，见下）
- 位置：`tests/unit/test_t0383_overseas_sites.py:757`、`src/backend/cbrowser/agent_executor/sites/v2ex.py:349`、`src/backend/cbrowser/agent_executor/sites/v2ex.py:364`
- 问题：本轮已修已确认（副本探针，35 例套件）：删签到确认门禁、redeem 改普通页、签到轮询提前返回、create 默认门禁、create/reply 的 publish 缺 confirm 门禁、reply/create 删 once 调用共 8 探针均被杀（`test:678-694`、`test:845-851`、`test:854-883`、`test:697-707`）。残余：create-topic 无 publish 成功用例——仅基线失败例（`test:760` 置 `created_title=""`，`test:771` 期望 `verification_failed`），删提交点击（`v2ex.py:349`）与增长比较 `>` 改 `<`（`v2ex.py:364`）两探针存活（35 passed）。Fake 已支持成功路径（点击「创建主题」追加 `created_title`，`test:141-142`），只差一例。按覆盖规则此为「再加一个 case」（AC-0004 明示的负向门禁子句已判别），标 minor 不阻断。
- 建议：补 publish+confirm 成功例：预置正文含标题一次、`created_title` 置标题，断言点击「创建主题」且返回 `published`（标题在基线之上增长）。

### t0383_test_f0022 - Reddit JS 克隆移除仍未执行，靠 Python 隔离层覆盖短文本（前轮 f0019 修不彻底，minor）

- 严重度：minor
- 锚点：AC-0005「隔离父子正文」；字段 `community` 非 AC 枚举项
- 位置：`tests/unit/test_t0383_overseas_sites.py:820`、`src/backend/cbrowser/agent_executor/sites/reddit.py:199`、`src/backend/cbrowser/agent_executor/sites/reddit.py:249`、`src/backend/cbrowser/agent_executor/sites/reddit.py:252`
- 问题：已修部分确认：夹具改未隔离输入（父正文含子串 `test:827`），Python `_isolate_comment_texts`（`reddit.py:252-270`，生产调用 `reddit.py:249`）真实剥离并被判别——删 Python 调用探针被杀（`test:838` 精确断言），thingid/permalink/author/depth 逐字断言在 `test:837-842`。残余：JS 克隆后移除嵌套 `shreddit-comment` 一行（`reddit.py:199`）删之存活（35 passed）——Fake 仍不执行 `_POST_JS`，短文本下 Python 子串剥离与 JS 等价，故 AC 的 handler 输出行为已由可直达的生产 Python 层判别测试，非假行为、非子句无测；仅长文本边缘（JS `slice(0,1000)` 于 `reddit.py:205`，reviewer 对 `_isolate_comment_texts` 探针：父文 900 字符+子文 500 字符截断后父文残留子文尾巴）JS 才不可替代，该场景无测试基础设施。另输出字段 `community`（`reddit.py:249`）未断言，清零探针存活。两项均属扩展级缺口，标 minor。
- 建议：Fake 模拟克隆移除语义或以长父文+子文构造 handler 级用例；断言 `community` 逐字等于夹具值。

### t0383_test_f0023 - twitter reply 的 publish 缺 confirm 门禁形式未测（前轮 f0020 修不彻底，minor）

- 严重度：minor
- 锚点：AC-0002「未传 `--publish --confirm` 不点击提交」（post 形式与 reply 默认形式已测）
- 位置：`tests/unit/test_t0383_overseas_sites.py:727`、`tests/unit/test_t0383_overseas_sites.py:886`、`src/backend/cbrowser/agent_executor/sites/twitter.py:553`
- 问题：已修部分确认（副本探针）：删 reply 默认门禁被杀（`test:727-738`）、删 reply 发布调用被杀（`test:886-897` 断言点击一次且 `published`），post 的 publish 缺 confirm 门禁仍被杀（`test:417-426`）。残余：删 reply 的 publish 缺 confirm 门禁（`twitter.py:553`）存活——reply 两例分别为纯默认态与 publish+confirm，无 publish=True、confirm=False 组合。因同一条 AC 子句在 post 上已判别、reply 的另两种形态已判别，属「再加一例」级，标 minor 不阻断（与 f0012/f0016/f0020 同一定级沿用）。
- 建议：补 reply publish=True、confirm=False 拒绝（零点击、零推送）一例。

## 结论

- 前轮 finding 复核：f0017 已消除（唯一 qid 字面夹具 `test:571-573` + URL 逐字断言 `test:603`、status 快乐路径 `test:606-630`；副本探针：URL 硬编码夹具值被 tweet+status 两例杀、硬编码 `ZXQUNIQUE42` 被 status 杀、提取操作硬编码 `TweetDetail` 被 status 杀）；f0018 修不彻底转 f0021（minor；签到确认/redeem 精确导航/按钮不消失失败、create 默认与双门禁、reply once 与双门禁均已判别）；f0019 修不彻底转 f0022（minor；Python 隔离与五字段已判别，JS 克隆移除与长文本边缘、`community` 断言仍缺）；f0020 修不彻底转 f0023（minor；linux_do 双门禁探针仍被杀 `test:710-724`、沙箱路径 `test:439`、twitter reply 默认与发布均已判别，仅 publish 缺 confirm 形式缺）。其余前轮已消除维持：作者校验判别（`test:926-950`）、CF 等待（`test:461-476`）、五站 schema 循环（`test:335-349`）本轮未回退
- 改测方向复核：无迁就实现的改测（相对上轮为新增用例与加严断言：唯一 qid 字面值、status 快乐路径、签到精确导航与零调用拒绝、长不消失失败、create/reply 双门禁、twitter reply 发布成功、reddit 未隔离夹具改 Python 剥离断言；无删除/反转既有 expect；reddit 夹具由预隔离改未隔离属加严）。reviewer 变异探针共 22 项在副本执行、原文件未改（`git status` 与派审时一致）；原套件复跑 35 passed；危险模式扫描无 `.skip`/`.only`/恒真断言/注释断言/静默错误命中
- 本轮新发现：3 条（minor 3），编号 f0021-f0023，均为前轮对应 finding 的残余续报收窄；存活探针 5 项（v2ex create 提交点击、增长比较反转、reddit JS 克隆移除、reddit community 清零、twitter reply publish-confirm 门禁）已全部分类入表，无隐藏
- 未进表的提示：无（前轮可选覆盖扩展不重复；JS 长文本模拟基础设施已折叠进 f0022）
- 总体判断：queryId 对应与 V2EX 签到/once/双门禁簇、Reddit 父子隔离的 Python 生产层、twitter reply 发布路径均已真修并被变异探针杀死；残余三处均为已判别子句之外的「再加一例」级缺口，AC 打勾成立，PASS（仅 minor）
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。注册精确集（`tests/unit/test_t0383_overseas_sites.py:320-332`）与五站 schema 循环（`tests/unit/test_t0383_overseas_sites.py:335-349`）均有效，套件 35 passed
- AC-0002：TICK-VALID，re_verified。qid 三类硬编码/错配探针全被杀（`tests/unit/test_t0383_overseas_sites.py:571-603`、`tests/unit/test_t0383_overseas_sites.py:606-630`），码率/原图（`tests/unit/test_t0383_overseas_sites.py:365-376`）、post 门禁次序与沙箱路径（`tests/unit/test_t0383_overseas_sites.py:417-441`）、reply 默认与发布（`tests/unit/test_t0383_overseas_sites.py:727-738`、`tests/unit/test_t0383_overseas_sites.py:886-897`）判别有效；reply publish-confirm 形式残缺见 minor f0023
- AC-0003：TICK-VALID，re_verified。SAPISIDHASH 向量、括号平衡、pot 的 v 校验（`tests/unit/test_t0383_overseas_sites.py:403-414`）、视频不导航（`tests/unit/test_t0383_overseas_sites.py:643-657`）、字幕轮询（`tests/unit/test_t0383_overseas_sites.py:660-675`）、注册集排除下载/点赞均判别有效
- AC-0004：TICK-VALID，re_verified。CF 等待与 429（`tests/unit/test_t0383_overseas_sites.py:461-485`）、linux_do 双门禁（`tests/unit/test_t0383_overseas_sites.py:710-724`）、V2EX 签到确认/redeem 导航/不消失失败（`tests/unit/test_t0383_overseas_sites.py:678-694`、`tests/unit/test_t0383_overseas_sites.py:845-851`）、create/reply once 与双门禁（`tests/unit/test_t0383_overseas_sites.py:697-707`、`tests/unit/test_t0383_overseas_sites.py:757-781`、`tests/unit/test_t0383_overseas_sites.py:854-883`）探针全被杀；create 发布成功分支缺测见 minor f0021
- AC-0005：TICK-VALID，re_verified。Python 父子隔离与 thingid/depth/permalink/author 逐字（`tests/unit/test_t0383_overseas_sites.py:820-842`）、作者不匹配拒绝（`tests/unit/test_t0383_overseas_sites.py:926-950`）、draft-post/comment 诱饵不点（`tests/unit/test_t0383_overseas_sites.py:530-566`）、无公开提交注册集（`tests/unit/test_t0383_overseas_sites.py:523-527`）、sites 五文件 grep 环境名无命中；JS 克隆移除未执行见 minor f0022
- AC-0006：TICK-VALID，trust_prior。[deploy] 依赖实施侧部署验证记录（五站只读/熔断回执、Reddit 真实草稿、代理还原且 `config_pending=false`），reviewer 无法离线独立复跑

coverage = 5/6

verdict: PASS

## Round 6 (2026-12-13T22:44:02+08:00)

reviewed_scope: dccb01c642de48b7

### t0383_test_f0024 - Reddit JS 克隆移除行仍未执行，Python 隔离层已覆盖短文本行为（前轮 f0022 残余收窄，minor）

- 严重度：minor
- 锚点：AC-0005「隔离父子正文」（handler 输出子句已由生产 Python 层判别；仅 JS 层与长文本边缘残留）
- 位置：`tests/unit/test_t0383_overseas_sites.py:820`、`src/backend/cbrowser/agent_executor/sites/reddit.py:199`、`src/backend/cbrowser/agent_executor/sites/reddit.py:205`、`src/backend/cbrowser/agent_executor/sites/reddit.py:249`、`src/backend/cbrowser/agent_executor/sites/reddit.py:252`
- 问题：已修部分确认（副本变异探针，37 例套件）：`community` 清空探针被新断言杀死（`test:843` 逐字等于夹具值）；删 Python `_isolate_comment_texts` 调用探针被杀（`test:827` 夹具父正文未隔离含子串，`test:838` 精确剥离，`test:840-842` thingid/permalink/author 逐字）。残余：JS 克隆后移除嵌套 `shreddit-comment` 一行（`reddit.py:199`）删之存活（37 passed）——Fake 仍不执行 `_POST_JS`（经 `dom_values` 返回罐头数据），该行属浏览器内行为。定级理由：隔离机制在生产侧有两层，Python 层为 defense-in-depth（`reddit.py:253-258` 明示 JS 漏检时兜底）且短文本下已真实判别，AC 的 handler 输出行为非假行为、非子句无测；仅当 JS 移除回归且父子合计超 `slice(0, 1000)`（`reddit.py:205`）时 Python 子串剥离失效的长文本边缘无测试基础设施。属「可再加 case」扩展缺口，维持 minor 不阻断（与 f0022 定级沿用；R1-R4 时 Python 层不存在故为 important，现已变化）。
- 建议：Fake 模拟 DOM 克隆移除语义执行 `_POST_JS`，或补父文超 1000 字符 + 子文的 handler 级用例断言无子文尾巴残留；若接受浏览器层 defense-in-depth 现状，可仅在实施记录注明该行靠代码审查覆盖。

## 结论

- 前轮 finding 复核：f0021 已消除（新成功例 `test:887-900` 断言 `published` 且 `("click", "r-create")` 在 calls；副本探针：删 create 提交点击 `v2ex.py:349` 被该例杀死、增长比较 `>` 改 `<`（`v2ex.py:364`）被该例杀死、`>` 改 `>=` 被基线失败例 `test:757-771` 杀死）；f0022 修不彻底转 f0024（minor；`community` 断言已补并杀死清零探针、Python 隔离探针仍被杀，仅 JS 克隆移除行与长文本边缘残留，见 f0024）；f0023 已消除（新门禁例 `test:903-909` 断言 `confirmation_required` 且零 session 调用；副本探针：删 twitter reply 的 publish-confirm 门禁 `twitter.py:553` 被该例杀死）。其余前轮已消除结论本轮未回退（套件 35→37 例，新增 2 例 + 1 断言行）
- 改测方向复核：无迁就实现的改测（本轮相对上轮为纯新增：v2ex create 发布成功例、twitter reply publish 缺 confirm 门禁例、`community` 逐字断言；三处均为加严，无删除/反转既有 expect）。reviewer 变异探针 7 项在副本执行、原文件未改（探针中首个 v2ex 点击模式误命中 login 路径已作废，改用 create 定位上下文重跑并杀死，不计入结论）；原套件复跑 37 passed；危险模式扫描无 `.skip`/`.only`/恒真断言/注释断言/静默错误命中；六条 AC 打勾与契约区一致（全 `[x]`）
- 本轮新发现：1 条（minor 1），编号 f0024，为前轮 f0022 的残余续报收窄；存活探针仅 JS 克隆移除一行，已入表，无隐藏
- 未进表的提示：无
- 总体判断：f0021 与 f0023 两处修复经变异探针确认真判别，`community` 字段已补断言；残余仅 Reddit JS 克隆移除行的浏览器层覆盖缺口，Python 生产隔离层已覆盖 AC 输出行为，判 minor 不阻断。AC 打勾成立，PASS（仅 minor）
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。注册精确集（`tests/unit/test_t0383_overseas_sites.py:320-332`）与五站 schema 循环（`tests/unit/test_t0383_overseas_sites.py:335-349`）均有效，套件 37 passed
- AC-0002：TICK-VALID，re_verified。qid 唯一夹具值 URL 逐字（`test:571-603`）与 status 快乐路径（`test:606-630`）、码率/原图（`test:365-376`）、post 门禁次序与沙箱路径（`test:417-441`）、reply 默认态（`test:727-738`）、reply 发布（`test:912-923`）、reply publish 缺 confirm 门禁（`test:903-909`，删门禁探针被杀）均判别有效
- AC-0003：TICK-VALID，re_verified。SAPISIDHASH 向量、括号平衡、pot 的 v 校验（`tests/unit/test_t0383_overseas_sites.py:403-414`）、注册集排除下载/点赞（`test:324`）均判别有效，套件 37 passed
- AC-0004：TICK-VALID，re_verified。签到确认/redeem 导航（`test:678-694`）、create/reply once 与双门禁（`test:855-884`）、create 发布成功（`test:887-900`，删提交点击与比较反转探针均被杀）、基线失败（`test:757-781`）、linux_do 双门禁（`test:710-724`）均判别有效
- AC-0005：TICK-VALID，re_verified。Python 父子隔离与 thingid/depth/permalink/author/community 逐字（`tests/unit/test_t0383_overseas_sites.py:820-843`，删 Python 隔离与 community 清零探针均被杀）、作者校验（`test:952-976`）、注册集仅草稿动作（`test:327`）、sites 目录 grep 环境名 `173` 无命中；JS 克隆移除未执行见 minor f0024
- AC-0006：TICK-VALID，trust_prior。[deploy] 依赖实施侧部署验证记录（五站只读/熔断回执、Reddit 真实草稿、代理还原且 `config_pending=false`），reviewer 无法离线独立复跑

coverage = 5/6

verdict: PASS
