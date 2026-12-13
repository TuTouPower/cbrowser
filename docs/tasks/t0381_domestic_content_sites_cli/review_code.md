# Task review t0381（reviewer_focus: 代码）

- task：`t0381_domestic_content_sites_cli`
- spec：`docs/tasks/t0381_domestic_content_sites_cli/task.md`
- diff_anchor：`9da351b1f64b352d061455f18628bae58a03d9e7`
- target：`git diff 9da351b1f64b352d061455f18628bae58a03d9e7`
- round：1
- reviewed_at：2026-12-13T18:56:55+08:00

reviewed_scope: ba353af06c30f9e9

## Findings

### t0381_code_f0001 - 抖音 dm-send 指定 peer 未定位时仍向当前打开会话发送

- 严重度：critical
- 锚点：行为缺陷；spec 范围 `dm-send`（发送后复检消息列表末尾）以指定会话为前提
- 位置：`src/backend/cbrowser/agent_executor/sites/douyin.py:513-518`
- 问题：`peer/conversation_id/name` 给定但 `locate_ref(text=peer)` 未命中时不中止，继续 `_input_by(role="textbox")` 输入并点击发送。FakeSession 探针：peer=`nonexistent-peer`、快照无匹配会话节点时，仍依次 click 输入框、input 私信正文、click 发送，返回 `sent: True, verified: False`。实机聊天页该 textbox 属当前打开的会话，构成私信误投错人（不可撤回的隐私外发）。
- 建议：给定 peer 且未定位到会话时在任何 input/发送前抛 `target_not_found`；无 peer 时仅当当前会话唯一确定才允许继续。

### t0381_code_f0002 - 知乎 write-answer/pin 入口未命中时穿透到首个可编辑区提交

- 严重度：important
- 锚点：行为缺陷；AC-0004 写操作语义（目标为回答编辑器/想法编辑器）
- 位置：`src/backend/cbrowser/agent_executor/sites/zhihu.py:302-307`、`src/backend/cbrowser/agent_executor/sites/zhihu.py:324-336`
- 问题：`写回答`/`发想法` 节点未命中时仅跳过点击，继续 `_input_by(contenteditable)` + 点击发布。探针：快照只有评论用 contenteditable 与发布按钮时，answer 正文/想法正文被输入该评论框并点击发布，返回 `state: submitted`。入口缺失应为失败，现为错面提交。
- 建议：入口 ref 未命中抛 `target_not_found`；点击入口后复检编辑器出现再输入。

### t0381_code_f0003 - 互动/发布动作无后置复检仍报成功（虚假成功回执）

- 严重度：important
- 锚点：spec 范围抖音 `dm-send` 发送后复检、`upload` 正式发布并复检；AC-0005 结构化回执准确性
- 位置：`src/backend/cbrowser/agent_executor/sites/douyin.py:477-484`、`src/backend/cbrowser/agent_executor/sites/douyin.py:505-506`、`src/backend/cbrowser/agent_executor/sites/douyin.py:521-522`、`src/backend/cbrowser/agent_executor/sites/douyin.py:562-574`、`src/backend/cbrowser/agent_executor/sites/zhihu.py:294-295`、`src/backend/cbrowser/agent_executor/sites/zhihu.py:331-337`
- 问题：`like` 无点赞节点时 press_key `z` 后直接返回 `liked: True`（探针证实），命中节点点击后亦无状态复检；`reply-comment` 发送后直接 `replied: True`；`dm-send` 复检尾消息不含正文（`verified: False`）仍返回 `sent: True`；`upload --publish --confirm` 点击发布后直接返回 `published` 无复检（与 spec「并复检」不符）；知乎 pin 配图 file 输入未命中时静默跳过却返回 `images` 沙箱路径、抖音 upload 封面入口未命中时跳过却返回 `sandbox_cover`；知乎 write-article 未点保存即宣称 `state: draft`，仅依赖编辑器自动保存注释。消费端无法区分真成功与假成功，会诱发重复重试/误判完成。
- 建议：后置状态复检失败返回 verified:false 或错误码而非成功；附件定位失败抛 `target_not_found`；发布后等待结果页/状态变化再回执。

### t0381_code_f0004 - snapshot 文本/角色定位首匹配子串命中，误点非目标节点

- 严重度：important
- 锚点：行为缺陷（定位精确性）；spec 范围真实 CDP 原语互动/发布
- 位置：`src/backend/cbrowser/agent_executor/sites/runtime.py:903-919`、`src/backend/cbrowser/agent_executor/sites/douyin.py:119-123`、`src/backend/cbrowser/agent_executor/sites/douyin.py:477`、`src/backend/cbrowser/agent_executor/sites/douyin.py:504`、`src/backend/cbrowser/agent_executor/sites/zhihu.py:271-276`、`src/backend/cbrowser/agent_executor/sites/zhihu.py:316`
- 问题：`find_ref_in` 文本 criteria 为子串包含且返回快照序首个命中，不校验 role/tag 优先级。探针：节点 `[link「发布作品」, button「发布」]` 以 text=`发布` 定位返回 link；`[static「1234 点赞」, button「点赞」]` 以 text=`点赞` 点击 static 计数节点；`[搜索 textbox, 评论 textbox]` 以 role=`textbox` 输入进搜索框。抖音 `_click_button_text`（发布/发送）、`_like`、知乎 `_click_text` 与各 `_input_by(role="textbox")` 均暴露于此。
- 建议：文本点击限定 role=button 或 tag=button 并优先精确 name 匹配；评论/私信输入要求 placeholder/testid/contenteditable 等区分性 criteria，禁止裸 role=textbox 首匹配。

### t0381_code_f0005 - 抖音 status 以 s_v_web_id 存在判定 www_logged_in 假阳性

- 严重度：important
- 锚点：spec 范围抖音 `status`（消费端登录验活）；AC-0005 未登录态准确回执
- 位置：`src/backend/cbrowser/agent_executor/sites/douyin.py:160-161`
- 问题：`s_v_web_id` 为未登录访客同样持有的设备标识 cookie，以其（或 `passport_csrf_token`）存在判登录不成立。探针：cookie 仅含 `s_v_web_id=xyz` 时返回 `www_logged_in: True` 而 `creator_logged_in: False`。消费端验活结论错误会误导后续写操作前置判断。
- 建议：消费端登录态改用鉴权 API 结果判定（与 creator 侧 user/info 同类），删除 s_v_web_id 判据。

### t0381_code_f0006 - publish+confirm 门禁置于推送/输入副作用之后

- 严重度：important
- 锚点：AC-0002（upload 仅 `--publish --confirm` 才发布）、AC-0004（正式发布未经 `--confirm` 拒绝提交）
- 位置：`src/backend/cbrowser/agent_executor/sites/douyin.py:537-568`、`src/backend/cbrowser/agent_executor/sites/zhihu.py:283-291`
- 问题：两处 handler 在 `--publish` 无 `--confirm` 时，先 `/exchange` 推送并 `set_input_files`/填入标题正文，事后才抛 `confirmation_required`（发布点击本身未达，探针证实推送与 set_input_files 已发生）。拒绝确认的请求已在平台侧发起上传/录入并可能生成草稿，门禁时机与「拒绝提交」不符。
- 建议：handler 入口先行校验 `ctx.publish and not ctx.confirm`，在任何 push/open/input 前抛 `confirmation_required`。

### t0381_code_f0007 - B 站 encode_query 清洗与 None 字面量污染未签名请求

- 严重度：minor
- 锚点：行为缺陷（边角输入）
- 位置：`src/backend/cbrowser/agent_executor/sites/bilibili.py:43-50`、`src/backend/cbrowser/agent_executor/sites/bilibili.py:102`、`src/backend/cbrowser/agent_executor/sites/bilibili.py:317`、`src/backend/cbrowser/agent_executor/sites/bilibili.py:359-360`
- 问题：剔除 `[!'()*]` 本属 WBI 签名规则，现由 `encode_query` 对全部 `_api` 请求（含未签名 search/view/nav）生效，无标点关键词被静默改写（探针 `hello (world)!` → `hello world`）；`cid=None` 等缺省值编码为字面量 `cid=None` 并参与签名（探针证实），上游 view 缺 cid 时以错误参数请求而非参数错误。典型输入下签名路径正确，故 minor。
- 建议：清洗仅作用于签名 query；None 参数跳过或在入口抛 `invalid_params`。

### t0381_code_f0008 - creator-works 默认查询不做定时过滤，定时模式靠隐含参数触发

- 严重度：minor
- 锚点：spec 范围 `creator-works`（`status=0` 本地 `public_time > now` 定时过滤）
- 位置：`src/backend/cbrowser/agent_executor/sites/douyin.py:338-349`
- 问题：探针：默认 `{}` 返回 past+future 全部条目（`scheduled_only: False`）；仅 `scheduled=True` 或 `status="16"` 时才以 `status=0` 拉取并过滤未来作品。AC 字面定时查询路径真实存在，但默认语义与范围描述易误读，schema 亦未说明 status=16 含义。
- 建议：在 action description/schema 记录 scheduled 参数与 status=16 映射，或让默认查询同时返回 scheduled 子集字段。

### t0381_code_f0009 - B 站评论 child_count 死表达式

- 严重度：minor
- 锚点：行为缺陷（可读性/意图误导，输出值暂无差）
- 位置：`src/backend/cbrowser/agent_executor/sites/bilibili.py:304`
- 问题：`((content.pictures) and 0) or rcount` 两分支恒等于 `rcount`，pictures 项为死逻辑，误导维护者以为与图片数相关。
- 建议：简化为 `r.get("rcount", 0)`。

## 结论

- 本轮新发现：9 条（critical 1、important 5、minor 3）
- 未进表的提示：文件行数 douyin 614、Bilibili 432 超 400 建议拆分阈值，runtime 920（基线 808、本 task 净增 112）超 800，仅提示不进 finding 表；测试文件 484 未超 600。手算圈复杂度最高 douyin `_upload` 约 9，未达 10。`runtime.click_by`（`src/backend/cbrowser/agent_executor/sites/runtime.py:860-870`）在 diff 内零调用且 `expect_dialog` 参数被忽略，属死代码提示。范围无越界：builtins 仅三站、B 站无下载/写命令、未触无关模块。审查者独立重跑 `tests/unit/test_t0381_domestic_content_sites.py` 21 passed。
- 总体判断：存在未解决 critical/important，FAIL。
- 系统性 follow-up：无独立 tid；定位首匹配位于共享 `find_ref_in`，t0382-t0385 将复用该底座，应在本 task 内修复 runtime 避免继承，不另立项（已只读核对任务清单，无等价 tid）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。registry/schema 探针三站同为 `domestic_direct` 且动作数 18/13/13，CLI `profile_required` 与 suite 21 passed 证实显式 profile 门禁。
- AC-0002：TICK-VALID，re_verified。sec_uid 正则拒绝、status=16/scheduled 以 status=0 过滤未来作品（探针）、大整数 ID 字符串化与 upload 默认「暂存离开」草稿路径均有代码与测试证据。
- AC-0003：TICK-VALID，re_verified。WBI 重排表、`%20` 编码、`w_rid`、view 权益字段与 -352/-403/412 熔断有代码与 suite 证据，registry 确认无下载/发评论/点赞命令。
- AC-0004：TICK-VALID，re_verified。`/feeds`、`paging.next` 同源改写、搜索卡过滤、40362 熔断、大整数保真与 CLI 写操作 confirm 门禁均有代码与 suite 证据。
- AC-0005：TICK-VALID，trust_prior。依赖实施侧 profile #96 实机只读回执（reviewer 未重跑真实平台）；生产文件 grep 无 `173`/`#96`/`Demo` 硬编码，profile 仅经显式选择器。

coverage = 4/5

verdict: FAIL

## Round 2 (2026-12-13T19:03:18+08:00)

reviewed_scope: e301ffbf8eb5bdfe

## Findings

### t0381_code_f0010 - 真实快照 attrs 仅 id/class，多处 attr_contains/aria-pressed 定位在真实 CDP 下恒失效

- 严重度：important
- 锚点：行为缺陷；AC-0002 upload 定位、AC-0004 写文章/写回答/想法定位（真实 CDP 原语）
- 位置：`src/backend/cbrowser/agent_executor/sites/douyin.py:589`、`src/backend/cbrowser/agent_executor/sites/douyin.py:598-600`、`src/backend/cbrowser/agent_executor/sites/douyin.py:608`、`src/backend/cbrowser/agent_executor/sites/zhihu.py:295-296`、`src/backend/cbrowser/agent_executor/sites/zhihu.py:328`、`src/backend/cbrowser/agent_executor/sites/zhihu.py:361-367`、`src/backend/cbrowser/agent_executor/sites/runtime.py:923-926`；真实快照产出方 `src/backend/cbrowser/agent_executor/refs.py:80-82`、`src/backend/cbrowser/agent_executor/refs.py:189`
- 问题：真实 `build_snapshot` 只保留 `id`/`class` 两项 attrs（探针：含 `type=file/placeholder/contenteditable/aria-pressed/data-testid` 的 DOM 节点输出 attrs 仅 `{'id','class'}`）。本 diff 的文件输入（`type=file`）、标题（`placeholder`）、正文（`contenteditable`）定位与点赞复检（`aria-pressed`，`douyin.py:501-503`）全部依赖被剥离字段，真实浏览器中恒 `target_not_found` 或验证恒假；测试 `FakeSession` 手工快照却提供这些字段，mock 与真实快照契约分叉掩盖失效。
- 建议：二选一并统一真/假契约——扩展 `_display_attrs` 白名单含 `type/placeholder/contenteditable/data-testid/aria-pressed`，或改用真实快照可得的 `name/role/tag/class` 定位；新增以 `build_snapshot` 真实输出喂 `find_ref_in` 的契约测试。

### t0381_code_f0011 - 知乎写回答/发想法入口点击后不复检编辑器，提交与发布无后置验证

- 严重度：important
- 锚点：行为缺陷；AC-0004 写操作语义（目标为回答/想法编辑器后提交）
- 位置：`src/backend/cbrowser/agent_executor/sites/zhihu.py:327-330`、`src/backend/cbrowser/agent_executor/sites/zhihu.py:338-341`、`src/backend/cbrowser/agent_executor/sites/zhihu.py:355-369`、`src/backend/cbrowser/agent_executor/sites/zhihu.py:297-299`
- 问题：f0002 只修了「入口未命中」分支，入口命中并点击后不复检编辑器出现：探针快照含「写回答」按钮但点击后无编辑器（仅评论 contenteditable + 发布按钮）时，正文被输入评论框并返回 `state: submitted`。同类无复检回执残余：`comment/pin` 直接返回 `submitted`，`write-article --publish --confirm` 点击发布直接返回 `published`，与已修复的抖音 upload/dm-send 复检口径不一致，消费端无法区分真假成功。
- 建议：点击入口后等待目标编辑器（区分性 criteria）出现再输入，未出现抛 `target_not_found`；提交/发布后等待编辑器关闭或成功标记，失败抛 `verification_failed` 而非成功回执。

### t0381_code_f0012 - 抖音 like/reply-comment 后置验证仍可误判（假阳性与假阴性）

- 严重度：important
- 锚点：行为缺陷；spec 范围 `like`/`reply-comment` 互动回执准确性
- 位置：`src/backend/cbrowser/agent_executor/sites/douyin.py:528-533`、`src/backend/cbrowser/agent_executor/sites/douyin.py:498-506`
- 问题：f0003 修复后仍有两处可复现误判。① `reply-comment` 以 `body.innerText.includes(text)` 验证：探针正文在发送前已存在于页面（原评论引用）时返回 `replied/verified: True`，发送实际未达。② `like` 验证循环命中首个含「点赞」节点即 `break`：探针静态计数节点「1234 点赞」在前、已点赞按钮（`aria-pressed=true`）在后时返回 `liked: False`，假阴性会诱发重试再次点击而取消点赞；无按钮时仍以 `press_key('z')` 盲发按键（`douyin.py:493-495`）。
- 建议：reply 改以发送前后评论区/输入框状态差异验证（如输入框清空且新评论节点出现）；like 遍历全部候选并优先 `role=button` 精确节点判定状态，不在静态节点处中断；按钮缺失时不再盲发按键，直接返回未验证。

### t0381_code_f0013 - find_ref 精确遍不查交互性且 dm peer 子串回退可点错会话

- 严重度：important
- 锚点：行为缺陷（定位精确性/私信误投）；spec 范围 `dm-send` 指定会话前提
- 位置：`src/backend/cbrowser/agent_executor/sites/runtime.py:929-945`、`src/backend/cbrowser/agent_executor/sites/douyin.py:541`、`src/backend/cbrowser/agent_executor/sites/douyin.py:477-483`
- 问题：f0004 的两遍匹配中交互性限制只作用于子串遍（`runtime.py:934-942`），精确遍裸文本可命中静态节点：探针 `[static「发布」, button「发布作品」]` 以 `text=发布` 返回 static 节点。f0001 的 dm-send 修复同样只挡「完全未命中」：`peer` 以裸文本子串定位时，探针 peer=「张三」无对应会话、但另一会话节点名含「张三推荐」时，代码仍 click 该会话并 input 发送（探针已记录 click/input/click 发送序列，仅因假会话无消息尾行才在事后抛 `verification_failed`，真实尾行会误判成功）。同理 `dm-read` peer 未命中时静默读取当前打开会话消息且回执不带 peer，归属可误读。
- 建议：裸文本精确遍同样施加交互性限制（或强制 role/tag）；`dm-send` peer 仅接受精确名称（首行/标题精确相等）命中，子串命中视为未找到；`dm-read` peer 未命中抛 `target_not_found` 并在回执回显实际会话。

## 结论

- 前轮 finding 复核（以当前 diff/探针为准，不采信处置表自称）：
    - `t0381_code_f0001`（dm-send peer）：核心场景已消除（`douyin.py:540-549` 未命中先抛错，回归测试断言无 input/click），但子串回退仍可点错会话，修不彻底 → 本轮 `t0381_code_f0013`。
    - `t0381_code_f0002`（知乎入口穿透）：入口未命中分支已消除（`zhihu.py:317-330`、`zhihu.py:347-355`），但点击后编辑器未复检的穿透残余仍在，修不彻底 → 本轮 `t0381_code_f0011`。
    - `t0381_code_f0003`（虚假成功回执）：dm-send 尾行复检、抖音 upload 发布落点/草稿标记、知乎草稿已保存标记、pin 配图与封面定位失败抛错均已落地（`douyin.py:554-561`、`douyin.py:612-639`、`zhihu.py:301-310`、`zhihu.py:361-366`）；知乎 submitted/published 与抖音 like/reply 验证残余见 `t0381_code_f0011`、`t0381_code_f0012`，修不彻底。
    - `t0381_code_f0004`（子串首匹配）：精确名优先 + 子串遍交互限制 + role/tag 优先调用已落地（`runtime.py:929-945`，回归测试通过），裸文本精确遍与 dm peer 子串残余见 `t0381_code_f0013`，修不彻底。
    - `t0381_code_f0005`（s_v_web_id 假阳性）：已消除。探针：cookie 仅 `s_v_web_id` → `www_logged_in: False`，仅 `passport_csrf_token` → `False`，两者俱备 → `True`（`douyin.py:158-161`，与来源技能文档登录标记口径一致）。
    - `t0381_code_f0006`（门禁时机）：已消除。抖音 upload 门禁前置于推送前（回归测试断言 `pushed == []` 且无 input/click），知乎 write-article 门禁探针零副作用调用（`douyin.py:573-579`、`zhihu.py:286-291`）。
    - `t0381_code_f0007`（清洗/None 污染）：已消除。探针：未签名请求保留 `(world)!` 原值、签名 query 才清洗、`cid=None` 跳过编码，字幕/AI 总结缺 cid 入口抛 `invalid_params`（`bilibili.py:43-50`、`bilibili.py:102`、`bilibili.py:317` 附近守卫）。
    - `t0381_code_f0008`（creator-works 定时语义）：已消除。默认查询回执恒含当场过滤的 `scheduled_items`（探针默认参数即返回定时子集），action 描述与 schema 已记录 `scheduled/status=16` 映射（`douyin.py:345-375`、`douyin.py:664`）。
    - `t0381_code_f0009`（child_count 死表达式）：已消除，现为 `r.get("rcount", 0)`（`bilibili.py` 评论归一化处）。
- 本轮新发现：4 条（important 4：`t0381_code_f0010`、`t0381_code_f0011`、`t0381_code_f0012`、`t0381_code_f0013`；无 critical）
- 未进表的提示：文件行数 `douyin.py` 678、`bilibili.py` 453、`runtime.py` 946（基线 808、本 task 净增，超 800 阈值）与测试 711 超对应建议阈值，仅提示不进 finding 表；手算圈复杂度 `douyin._upload` 约 14（≥10 提示段，建议拆分发布/草稿验证支）。reviewer 独立重跑 `tests/unit/test_t0381_domestic_content_sites.py` 31 passed；范围无越界（builtins 仅三站、bilibili 无下载/写命令、生产代码 grep 无 `173`/`#96` 硬编码）。
- 总体判断：f0005–f0009 已消除，f0001–f0004 修不彻底且本轮新增真实快照契约缺陷，存在未解决 important，FAIL。
- 系统性 follow-up：`t0381_code_f0010` 的快照 attrs 白名单位于 t0380 框架（`refs.py` `_display_attrs`），后续 t0382–t0385 复用同一底座将继承该契约问题，建议在修复时同步收紧真实/假快照契约测试；无独立等价 tid（已只读核对任务清单），不另立项。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。三站注册均为 `domestic_direct`、schema 自省与 `profile_required` 门禁由回归测试覆盖，suite 31 passed。
- AC-0002：TICK-VOID，re_verified。sec_uid/定时过滤/大整数 ID 有代码与探针证据，但 upload 的文件/标题/正文定位依赖真实快照不提供的 attrs（`t0381_code_f0010`），mock 快照与真实契约分叉使该 AC 的真实路径证据不足。
- AC-0003：TICK-VALID，re_verified。WBI 固定向量、`%20` 且未签名不清洗、None 跳过、view 权益字段与 -352/-403/412 熔断由代码、探针与 suite 证据支撑，registry 确认无下载/写命令。
- AC-0004：TICK-VOID，re_verified。知乎 `/feeds`、`paging.next` 改写、搜索卡过滤、40362 熔断与 CLI `--confirm` 门禁由代码与测试证据支撑，但写文章/写回答的真实定位依赖真实快照不提供的 attrs 且入口点击后不复检编辑器（`t0381_code_f0010`、`t0381_code_f0011`），mock 与真实契约分叉使该 AC 写路径证据不足。
- AC-0005：TICK-VALID，trust_prior。依赖 `progress.md` 实施笔记脱敏记录（选择器 `#96` 实测三站 status/search/hot 均 `ok:true`），reviewer 未重跑真实平台；生产文件 grep 无 `173` 硬编码。

coverage = 4/5

verdict: FAIL

## Round 3 (2026-12-13T19:11:42+08:00)

reviewed_scope: 3fba4cb74b519ddb

## Findings

### t0381_code_f0014 - 知乎编辑器以快照 ref 字符串作跨快照身份，真实 positional refs 下定位与关闭复检失效

- 严重度：important
- 锚点：AC-0004 写回答/发想法真实 CDP 写路径；行为缺陷（修复回归）
- 位置：`src/backend/cbrowser/agent_executor/sites/zhihu.py:322-362`、`src/backend/cbrowser/agent_executor/sites/zhihu.py:365-371`；真实 ref 产出方 `src/backend/cbrowser/agent_executor/refs.py:182-185`
- 问题：`build_snapshot` 每快照按 AX 序从 `f<frame>e0` 重新编号，ref 非稳定节点身份；修复代码以 ref 集合差定位新编辑器（`zhihu.py:329,350`）、以 ref 是否仍在集合判编辑器关闭（`zhihu.py:365-371`），且等待条件「任一 textarea/contenteditable 出现」（`zhihu.py:344-347`）被既有评论框满足。FakeSession 稳定字符串 ref 掩盖此契约差。探针按真实规则每快照枚举 ref、入口点击后 inline 插入编辑器：`write-answer` 抛 `target_not_found: editor did not appear`（编辑器实际已插入，只是其 ref 已被既有节点占用、移位后的尾节点才成「新」ref）；编辑器不存在时 `_verify_editor_closed(editor_ref='f0e1')` 亦因重编号后 `f0e1` 绑定他节点而误抛 `verification_failed`。插入位置不同则表现为找不到、错认移位后的既有 textbox，或提交成功后误报失败诱发重复提交。
- 建议：改用稳定节点身份（backendNodeId/signature）或编辑器容器 DOM 锚点定位与复检，禁止跨快照比较 ref 字符串；等待条件须等待新编辑器而非任一既有 contenteditable；新增以两次真实 `build_snapshot` 输出喂入同一路径的回归测试。

### t0381_code_f0015 - 抖音 like 后置复检类名子串误判与任意候选锚定造成假阳性

- 严重度：important
- 锚点：行为缺陷；spec 范围 `like` 互动回执准确性（`t0381_code_f0012` 残余）
- 位置：`src/backend/cbrowser/agent_executor/sites/douyin.py:491-518`
- 问题：复检扫描全部含「点赞」button，任一满足 `aria-pressed=true` 或 `"active" in class` 或 `"liked" in class` 即判成功（`douyin.py:508-517`），不锚定被点击按钮。探针：被点按钮 `aria-pressed=false, class='btn inactive'` 返回 `liked/verified: True`（`inactive` 含 `active`）；`class='unliked'` 同样误判 True（`unliked` 含 `liked`）；被点按钮无激活态、页面另一「点赞」button 带 `class='active'` 时亦返回 True。消费端收到已点赞回执即不会重试，实际未点赞。
- 建议：复检只认被点击按钮对应节点（记录节点签名或以作品区 DOM 选择器经 JS 锚定），class 按空白分词判 token 并排除 `inactive/unliked`，`aria-pressed=false` 时不得被 class 子串覆盖；点击前已 pressed 则跳过点击保证幂等。

### t0381_code_f0016 - 抖音 reply 与知乎 comment 新文本分支不要求编辑器清空，未发送文本可误判已提交

- 严重度：important
- 锚点：行为缺陷；spec 范围 `reply-comment` 与 AC-0004 知乎 `comment` 写回执准确性（`t0381_code_f0011`/`f0012` 残余）
- 位置：`src/backend/cbrowser/agent_executor/sites/douyin.py:530-552`、`src/backend/cbrowser/agent_executor/sites/zhihu.py:386-407`
- 问题：两处同式 `verified = text in post_body and (text not in pre_body or editors_cleared)`：正文发送前不存在时完全不看 `editors_cleared`。真实页面 `body.innerText` 包含 contenteditable 编辑器自身文本，发送失败而编辑器仍保留正文时 `post_body` 含文本即误判成功。探针：`editors_cleared=False`、新文本时抖音 `reply-comment` 返回 `replied/verified: True`，知乎 `comment` 返回 `state: submitted`。附带：清空谓词 JS 仅查 `textarea,[contenteditable=true]`（`douyin.py:545-550`、`zhihu.py:396-401`），`<input>` 形态编辑器不在检测面。
- 建议：无条件要求目标编辑器已清空（选择器含 `input` 并锚定本次编辑器）且正文出现新评论节点后再判成功；两站共用同一验证 helper 避免公式分叉。

### t0381_code_f0017 - 抖音 reply-comment 忽略 cid 值、恒点首个回复按钮，缺按钮时穿透为顶层评论

- 严重度：important
- 锚点：行为缺陷；spec 范围 `reply-comment` 指定评论回复语义
- 位置：`src/backend/cbrowser/agent_executor/sites/douyin.py:535-540`
- 问题：`cid` 仅作真假判断从不参与定位，代码点击快照首个「回复」button；`cid` 给定但无回复按钮时不中止，继续向首个评论 textbox 输入并发送。探针：两个「回复」button、`cid` 指向第二条评论时点击序为 `r-reply-1`（第一条）；无回复 button 时仍执行 input+发送并返回 `verified: True`。公开回复挂错评论线程或误发顶层评论。
- 建议：按 `cid` 定位目标评论容器并点击其回复按钮；`cid` 给定且无法定位该评论或其回复按钮时抛 `target_not_found`，不得以首个回复按钮或顶层输入框代偿。

## 结论

- 前轮 finding 复核（以当前 diff 与探针为准，不采信处置表自称）：
    - `t0381_code_f0001`（dm-send peer 未定位误投）：已消除。子串 peer 探针返回 `target_not_found` 且无 input/click；`dm-send`/`dm-read` 均已改精确名定位（`douyin.py:474-488`、`douyin.py:555-581`）。
    - `t0381_code_f0002`（知乎入口未命中穿透）：入口未命中分支已消除；点击后编辑器识别的新机制失效见本轮 `t0381_code_f0014`，属修复回归。
    - `t0381_code_f0003`（虚假成功回执）：dm-send 尾行复检、upload 发布落点/草稿标记、知乎草稿标记与配图定位失败抛错已落地；残余误判见 `t0381_code_f0015`、`t0381_code_f0016`、`t0381_code_f0014`，修不彻底。
    - `t0381_code_f0004`（子串首匹配）：`find_ref_in` 精确遍已施加交互性限制，探针 `[static「发布」, button「发布作品」]` 以 `text=发布` 返回 button、仅静态节点返回 None，已消除。
    - `t0381_code_f0005`（s_v_web_id 假阳性）：已消除，R2 后未回退（`douyin.py:158-161` 口径不变）。
    - `t0381_code_f0006`（confirm 门禁时机）：已消除，R2 后未回退（`douyin.py:594-599`、`zhihu.py:286-291`）。
    - `t0381_code_f0007`（encode_query 清洗/None 污染）：已消除，R2 后未回退，suite 重跑通过。
    - `t0381_code_f0008`（creator-works 定时语义）：已消除，R2 后未回退。
    - `t0381_code_f0009`（child_count 死表达式）：已消除，R2 后未回退。
    - `t0381_code_f0010`（真实快照 attrs 白名单）：已消除。探针以真实 `build_snapshot` 输出含 `type/placeholder/contenteditable/data-testid/aria-pressed`（`refs.py:80-104`），新增契约测试覆盖。
    - `t0381_code_f0011`（知乎编辑器/提交复检）：修不彻底。专栏文章发布已加 `/p/` 落点等待与失败抛错（`zhihu.py:297-308`，已消除），但写回答/发想法定位与关闭复检因 ref 身份问题失效（`t0381_code_f0014`），comment 提交验证残余见 `t0381_code_f0016`。
    - `t0381_code_f0012`（like/reply 验证误判）：修不彻底。无按钮盲发 `press_key` 已消除（探针零 press_key 调用）、静态计数节点假阴性已消除，但 like 类名子串与其他候选假阳性见 `t0381_code_f0015`，reply 新文本假阳性见 `t0381_code_f0016`。
    - `t0381_code_f0013`（find_ref 精确遍与 dm peer 子串）：已消除。精确遍交互限制探针通过；dm peer 子串探针拒绝且零副作用；`find_ref_exact_name` 无交互过滤的残余仅作未进表提示（见下）。
- 本轮新发现：4 条（important 4：`t0381_code_f0014`、`t0381_code_f0015`、`t0381_code_f0016`、`t0381_code_f0017`；无 critical、无 minor）。
- 未进表的提示：文件行数 `runtime.py` 969（超 800）、`douyin.py` 698、`bilibili.py` 453、`zhihu.py` 457（超 400）、测试 848（超 600），仅提示不进 finding 表；手算圈复杂度最高 `douyin._upload` 约 10，未达 15 阈值。观察：`find_ref_exact_name`（`runtime.py:955-969`）无交互性过滤，探针在静态节点排首时返回静态节点，当前靠 AX 父容器先序与行点击冒泡兜底，误投风险低于已修子串场景，建议收紧为行/button/link 优先；精确遍交互限制使纯 div/span 点击目标（封面入口、关闭引导类）可能漏检，需实机采样确认其 role/tag 后再定性。reviewer 独立重跑 `tests/unit/test_t0381_domestic_content_sites.py` 37 passed；registry 探针三站同为 `domestic_direct`（18/13/13 动作），生产代码 grep 无 `173`/`#96` 硬编码，范围无越界（bilibili 无下载/发评论/点赞命令）。
- 总体判断：f0010、f0013 已消除，f0011、f0012 修不彻底且修复回归出 positional ref 身份缺陷，存在未解决 important，FAIL。
- 系统性 follow-up：positional ref 身份是 t0380 snapshot 框架契约（`refs.py`/`session.py`），t0382–t0385 复用同一底座将继承跨快照 ref 比较误用风险，应在本 task 修复知乎两处用法并沉淀「ref 仅单快照内有效」契约测试；无独立等价 tid（已只读核对任务清单），不另立项。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。registry 探针三站同为 `domestic_direct`、动作 18/13/13，schema 自省与 `profile_required` 门禁由 suite 37 passed 覆盖。
- AC-0002：TICK-VALID，re_verified。sec_uid 正则、定时过滤、64 位 ID 字符串化与 upload 门禁前置/草稿及发布落点验证均有代码与探针证据；真实快照 attrs 缺口（上一轮作废点）已由白名单扩展与真实 `build_snapshot` 契约探针消除。
- AC-0003：TICK-VALID，re_verified。WBI 签名向量、`%20` 编码、None 跳过、view 权益字段与 -352/-403/412 熔断由代码与 suite 37 passed 支撑，registry 确认无下载/写命令，本轮该文件未回退。
- AC-0004：TICK-VOID，re_verified。`/feeds`、paging 改写、搜索卡过滤、40362 熔断与 confirm 门禁成立，但写回答/发想法在真实 positional refs 下定位与复检失效（`t0381_code_f0014`）、comment 可在未清空时误判 submitted（`t0381_code_f0016`），mock 快照与真实 ref 契约分叉使写路径打勾不成立。
- AC-0005：TICK-VALID，trust_prior。依赖实施侧 173 环境脱敏实机只读记录，reviewer 未重跑真实平台；生产代码 grep 无 `173`/`#96` 硬编码。

coverage = 4/5

verdict: FAIL

## Round 4 (2026-12-13T19:22:06+08:00)

reviewed_scope: 29d540822ddcf809

## Findings

### t0381_code_f0018 - 知乎写回答/发想法关闭复检单快照无等待，成功提交误报 verification_failed

- 严重度：important
- 锚点：AC-0004 写回答/发想法真实 CDP 写路径（`t0381_code_f0014` 残余；派审说明称 closed-check 已带 polling，与代码不符）
- 位置：`src/backend/cbrowser/agent_executor/sites/zhihu.py:375-392`（`_verify_editor_closed`），调用方 `zhihu.py:402-403`、`zhihu.py:441-442`
- 问题：编辑器定位 diff 已改稳定身份且带 10s 轮询（`zhihu.py:353-372`，探针 P1 positional inline-insert 通过并返回 `submitted`），但关闭复检只取一次快照便判定，无等待循环。发布为服务端提交，编辑器关闭通常在请求回执后异步发生；探针 P2（提交点击后第 2 次快照才移除编辑器）抛 `verification_failed: editor is still open after submit`，实际提交已发生。调用方收到失败后重试将重复发布回答/想法。与同文件专栏发布（`zhihu.py:297-310` 等待 `/p/` 落点 15s）及抖音 upload（等待管理页 20s）的轮询口径不一致。
- 建议：`_verify_editor_closed` 改有界轮询（等待身份消失，超时才抛 `verification_failed`），与定位 diff 共用同一等待模式；新增「关闭延迟一拍」回归探针。

### t0381_code_f0019 - 抖音 like 以 positional ref 跨快照比对锚定被点按钮，两快照间插入节点时点错节点并假阳性

- 严重度：important
- 锚点：行为缺陷；spec 范围 `like` 互动回执准确性（`t0381_code_f0015` 残余）
- 位置：`src/backend/cbrowser/agent_executor/sites/douyin.py:515-549`
- 问题：R3 探针已全过（`inactive`/`unliked` token 与他候选 `active` 均返回 `liked: False`，探针 P4a/P4b 复证），但锚定机制仍用 ref 字符串跨快照比较：`locate_ref` 取 ref（快照 1）后另取一次 `snapshot_nodes()`（快照 2），以 `str(n.ref) == ref` 认被点节点（`douyin.py:515-528`）。真实 refs 每快照按序重编号（`refs.py:182-185`，且文件头契约明示 ref 仅单快照内有效），两快照间页面异步插入节点时 ref 绑到他节点。探针 P4c（快照 2 前插入已 pressed 的点赞按钮）：点击序列为 `click f0e1`（已是他节点）、返回 `liked/verified: True via: click`，实际目标按钮未被点击；身份未命中时还回退到候选下标 0（`douyin.py:546-547`），同样可被插入的他候选顶替。附带：点击后复检同为单快照无等待（探针 Q1：按下态第 2 次快照才翻转时返回 `liked: False`），假阴性诱发重试再点取消点赞。
- 建议：被点节点直接取 `locate_ref` 当次快照的 `_cached_nodes` 并以 `node_identity` 锚定，禁止跨快照比 ref；身份未命中不得回退下标冒认；点击后轮询等待目标节点 pressed 状态翻转。

### t0381_code_f0020 - verify_text_submitted 忽略 pre_body，已有文本+编辑器清空可假阳性，且单次读取无等待可假阴性

- 严重度：important
- 锚点：行为缺陷；spec 范围抖音 `reply-comment` 与 AC-0004 知乎 `comment` 写回执准确性（`t0381_code_f0016` 残余）
- 位置：`src/backend/cbrowser/agent_executor/sites/runtime.py:821-832`，调用方 `src/backend/cbrowser/agent_executor/sites/douyin.py:606-607`、`src/backend/cbrowser/agent_executor/sites/zhihu.py:414-421`
- 问题：新文本未清空分支已修（编辑器未清返回未验证，套件覆盖），但 `verify_text_submitted(text, pre_body)` 完全不使用 `pre_body`，只判「文本在 post_body 且全部编辑器已清」。探针 P5/P5b：正文发送前已含目标文本（短文本如「完全同意观点」在评论页几乎必然预存）、发送被服务端静默拒绝但编辑器已被清（乐观清空）时，抖音返回 `replied/verified: True`、知乎返回 `state: submitted`，实际未发出。反向探针 Q2：服务端回执稍滞后、新评论第 2 次正文读取才出现时，知乎抛 `verification_failed` 假阴性，调用方重试即重复评论。`editors_cleared` 还检全页所有 input（`runtime.py:811-819`），与本次编辑器无关的已填输入亦会令复检恒假。
- 建议：以文本在发送前后的出现增量/新评论节点（而非 post_body 存在性）判定，真正使用 `pre_body`；复检改有界轮询等待新文本出现；清空检测锚定本次编辑器而非全页 input。

### t0381_code_f0021 - reply-comment cid 以 DOM序与AX序下标对齐冒认线程，计数错位时回复错线程；随后输入框亦未锚定

- 严重度：important
- 锚点：行为缺陷；spec 范围 `reply-comment` 指定评论回复语义（`t0381_code_f0017` 残余）
- 位置：`src/backend/cbrowser/agent_executor/sites/douyin.py:566-607`
- 问题：cid 未命中与按钮缺失的拒止已修（抛 `target_not_found`、零输入，探针与套件复证），基础对齐场景点击第 2 个回复按钮亦正确。但实现从不进入 cid 容器点击其回复按钮，而是把 JS 在 DOM 选择器下找到的下标与独立快照里「回复」按钮列表按序 zip（`douyin.py:571-603`）：两张列表来源不同（DOM 属性元素集 vs AX 按钮集），任一计数错位即整体平移。探针 P6：DOM 评论 [c1,c2,c3] 且 c1 无回复按钮、cid=c2（JS 下标 1）时，点击序为 `r-reply-c3`（第三条的回复按钮），正文发往错误线程并返回 `verified: True`。附带未锚定点：点击回复按钮后仍以裸首个 textbox 输入（`douyin.py:604`），探针 P6b 中页面同时存在顶层评论框与线程回复框时正文进顶层框而非所点线程的编辑器。
- 建议：在 cid 元素子树内定位其回复按钮并点击（DOM/AX 同一容器锚定），无法锚定到同一容器即抛 `target_not_found`，禁止跨列表下标 zip；点击后等待并输入该按钮打开的编辑器。

## 结论

- 前轮 finding 复核（以当前 diff 与探针为准，不采信处置表自称；reviewer 独立重跑套件 41 passed）：
    - `t0381_code_f0001`（dm-send peer 未定位误投）：已消除，R4 未回退（精确名定位与子串拒止在 `douyin.py:610-624`，套件覆盖）。
    - `t0381_code_f0002`（知乎入口未命中穿透）：入口未命中抛错维持；点击后编辑器识别与关闭复检残余见 `t0381_code_f0018`。
    - `t0381_code_f0003`（虚假成功回执）：主体已落地；残余误判见 `t0381_code_f0018`、`t0381_code_f0019`、`t0381_code_f0020`，修不彻底。
    - `t0381_code_f0004`（子串首匹配）：已消除，R4 未回退（`runtime.py:956-975` 两遍 + 交互限制，套件覆盖）。
    - `t0381_code_f0005`（s_v_web_id 假阳性）：已消除，R4 未回退（`douyin.py:168-170`）。
    - `t0381_code_f0006`（confirm 门禁时机）：已消除，R4 未回退（`douyin.py:651` 前置门禁、`zhihu.py:286-291`）。
    - `t0381_code_f0007`（encode_query 清洗/None 污染）：已消除，R4 未回退，bilibili 本轮无新增逻辑面，套件通过。
    - `t0381_code_f0008`（creator-works 定时语义）：已消除，R4 未回退。
    - `t0381_code_f0009`（child_count 死表达式）：已消除，R4 未回退。
    - `t0381_code_f0010`（真实快照 attrs 白名单）：已消除，R4 未回退（`refs.py:80-104` 白名单维持）。
    - `t0381_code_f0011`（知乎编辑器/提交无复检）：修不彻底。定位 diff 已带轮询且探针 P1 通过，但关闭复检单快照无等待，见 `t0381_code_f0018`；comment 复检残余见 `t0381_code_f0020`。
    - `t0381_code_f0012`（like/reply 验证误判）：修不彻底。盲发按键与静态计数假阴性已消除；like 跨快照 ref 锚定见 `t0381_code_f0019`，reply 验证见 `t0381_code_f0020`。
    - `t0381_code_f0013`（精确遍交互与 dm peer 子串）：已消除，R4 未回退。
    - `t0381_code_f0014`（positional ref 跨快照身份）：定位侧已消除——`session.snapshot` 暴露 `backend_node_id`/`signature`（`session.py:431-432`），知乎以 `node_identity` 差分定位编辑器，探针 P1（真实 positional 枚举 + inline 插入）返回 `submitted`；关闭复检侧修不彻底（无等待），见 `t0381_code_f0018`。
    - `t0381_code_f0015`（like 类名子串/他候选假阳性）：token 与身份主路径已消除（探针 P4a/P4b 复证）；跨快照 ref 比较与下标回退残余见 `t0381_code_f0019`，修不彻底。
    - `t0381_code_f0016`（reply/comment 新文本未清空假阳性）：未清空分支已消除；`pre_body` 未用致已有文本假阳性及无等待假阴性残余见 `t0381_code_f0020`，修不彻底。
    - `t0381_code_f0017`（reply cid 被忽略）：未命中拒止已消除；DOM/AX 下标 zip 与输入框未锚定残余见 `t0381_code_f0021`，修不彻底。
- 本轮新发现：4 条（important 4：`t0381_code_f0018`、`t0381_code_f0019`、`t0381_code_f0020`、`t0381_code_f0021`；无 critical、无 minor）。四条均为前轮 blocker 的修复残余，非范围外新问题。
- 未进表的提示：文件行数 `runtime.py` 1008（超 800）、`douyin.py` 753、`zhihu.py` 471、`bilibili.py` 453（超 400）、测试 942（超 600），仅提示不进 finding 表；手算圈复杂度最高 `_upload` 约 10，未达 15 阈值。观察：抖音 `verify_text_submitted` 与 like 复检均基于单次读取的 `page_snapshot_text`（正文仅截取前 2000 字符，`runtime.py:737-742`），长页面下新评论节点可能落在截取窗外，实机采样时建议一并核对。registry 与三站动作数由套件 41 passed 覆盖，生产代码 grep 无 `173`/`#96`/`Demo` 硬编码，范围无越界（bilibili 无下载/发评论/点赞命令）。
- 总体判断：f0014 定位侧与 f0015/f0016/f0017 的主场景已修，但四条前轮 blocker 均有可复现残余（关闭复检无等待、like 跨快照 ref、pre_body 未用、cid 下标 zip），存在未解决 important，FAIL。
- 系统性 follow-up：无独立 tid；positional ref 仅单快照有效的契约（`refs.py` 文件头）已在知乎定位侧落实，但 like 路径仍跨快照比较 ref，应在本 task 内一并收紧并沉淀回归探针（两快照间插入节点、异步关闭/延迟渲染），不另立项。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。三站注册 `domestic_direct`、schema 自省与 `profile_required` 门禁由套件 41 passed 覆盖，本轮未回退。
- AC-0002：TICK-VALID，re_verified。sec_uid 正则、定时过滤、64 位 ID 字符串化与 upload 门禁前置/草稿及发布落点验证维持成立（douyin like/reply 残余按行为缺陷出 finding，不作废本条字面 AC，同 R1-R3 口径）。
- AC-0003：TICK-VALID，re_verified。WBI 签名向量、`%20` 编码、None 跳过、view 权益与 -352/-403/412 熔断由代码与套件支撑，本轮 bilibili 未回退。
- AC-0004：TICK-VOID，re_verified。`/feeds`、paging 改写、搜索卡过滤、40362 熔断与 confirm 门禁维持成立，但写回答/发想法关闭复检单快照无等待可误报失败（`t0381_code_f0018`）、comment 可在已有文本+清空时误判 submitted 或延迟渲染时假阴性（`t0381_code_f0020`），写路径打勾不成立。
- AC-0005：TICK-VALID，trust_prior。依赖实施侧 173 环境脱敏实机只读记录，reviewer 未重跑真实平台；生产代码 grep 无 `173`/`#96` 硬编码。

coverage = 4/5

verdict: FAIL

## Round 5 (2026-12-13T19:43:06+08:00)

reviewed_scope: f23f1c057315afb4

## Findings

### t0381_code_f0022 - verify_text_submitted 在 2000 字截取窗外计数，长页面成功提交误报 verification_failed

- 严重度：important
- 锚点：AC-0004 知乎 `comment` 写回执准确性；行为缺陷（抖音 `reply-comment` 同 helper）；`t0381_code_f0020` 残余
- 位置：`src/backend/cbrowser/agent_executor/sites/runtime.py:737-742`（`page_snapshot_text` 对 `document.body.innerText.slice(0, 2000)`）、`src/backend/cbrowser/agent_executor/sites/runtime.py:839-860`（`verify_text_submitted` 以截取窗内计数增量判定）、调用方 `src/backend/cbrowser/agent_executor/sites/zhihu.py:429-433`、`src/backend/cbrowser/agent_executor/sites/douyin.py:673-674`
- 问题：本轮计数增量与轮询已落地（探针 P5/P5b/Q2 全过，见结论），但计数对象是被截断到前 2000 字符的正文。真实 JS 按 DOM 序截取，新评论渲染位置在其后时窗内计数永不增长。探针以忠实于真实 JS 的截断会话复跑（正文先行 >2000 字符、发送后正文确已追加目标文本）：知乎 `comment` 抛 `verification_failed`、抖音 `reply-comment` 返回 `verified: False`，实际均已发出。长回答页（回答正文自身常超 2000 字）评论区必然在窗外，属常见路径而非边角；FakeSession 的 `extract` 返回未截断全文，mock 与真实契约分叉掩盖此失效（与 f0010/f0014 同类）。假阴性诱发重试重复评论。
- 建议：验证用的正文读取去掉 2000 截断（或按评论区容器/新节点做定向 JS 文本查询），计数增量改在未截断文本上判定；新增以真实截断语义喂入的长页面回归探针。

### t0381_code_f0023 - editor_node_cleared 对已卸载编辑器返回 False，计数已增长仍判未验证

- 严重度：minor
- 锚点：行为缺陷；`t0381_code_f0020` 附带残余（锚定清空的实现细节）
- 位置：`src/backend/cbrowser/agent_executor/sites/runtime.py:833-837`
- 问题：锚定选择器命中不到元素（`querySelector` 为 null，编辑器已卸载/折叠）时返回 `False`。探针：正文确已追加新评论、编辑器随发送卸载时，`verify_text_submitted` 因 cleared 恒 False 而判未验证（知乎抛 `verification_failed`）。触发条件为编辑器带 id/placeholder 可锚定且发送后卸载（如抖音 cid 线程编辑器形态），其余路径走全页 fallback 不受影响，故 minor。
- 建议：选择器未命中但计数已增长时视为 cleared（节点消失即已清空），或未命中时回退全页 editors_cleared 判定。

## 结论

- 前轮 finding 复核（以当前 diff 与独立探针为准，不采信处置表自称；reviewer 独立重跑套件 49 passed，并复跑 R4 探针 P2/P4c/P5/P5b/Q1/Q2/P6/P6b）：
    - `t0381_code_f0001`（dm-send peer 未定位误投）：已消除，未回退。
    - `t0381_code_f0002`（知乎入口未命中穿透）：已消除，未回退；入口后编辑器识别见 f0014 项。
    - `t0381_code_f0003`（虚假成功回执）：主体已落地；残余误判收敛至 `t0381_code_f0022`（截取窗假阴性），修不彻底。
    - `t0381_code_f0004`（子串首匹配）：已消除，未回退。
    - `t0381_code_f0005`（s_v_web_id 假阳性）：已消除，未回退。
    - `t0381_code_f0006`（confirm 门禁时机）：已消除，未回退。
    - `t0381_code_f0007`（encode_query 清洗/None 污染）：已消除，未回退，bilibili 无新增逻辑面。
    - `t0381_code_f0008`（creator-works 定时语义）：已消除，未回退。
    - `t0381_code_f0009`（child_count 死表达式）：已消除，未回退。
    - `t0381_code_f0010`（真实快照 attrs 白名单）：已消除，未回退（`refs.py:80-95` 白名单含 `data-cid`/`data-comment-id`，真实 `build_snapshot` 契约测试覆盖）。
    - `t0381_code_f0011`（知乎编辑器/提交无复检）：定位与关闭复检已消除（`zhihu.py:377-402` 有界轮询，探针 P2/P2b delayed-close 均返回 `submitted`）；comment 验证残余见 `t0381_code_f0022`。
    - `t0381_code_f0012`（like/reply 验证误判）：修不彻底。盲发按键与静态计数假阴性已消除，Q1 delayed-pressed 探针通过；reply 验证残余见 `t0381_code_f0022`。
    - `t0381_code_f0013`（精确遍交互与 dm peer 子串）：已消除，未回退。
    - `t0381_code_f0014`（positional ref 跨快照身份）：已消除（稳定身份差分定位，探针 P2 positional inline-insert 通过）。
    - `t0381_code_f0015`（like 类名子串/他候选假阳性）：已消除（token 判定 + 身份锚定，探针 P4c 通过）。
    - `t0381_code_f0016`（reply/comment 未清空假阳性）：主场景已消除（未清空判未验证，套件覆盖）；截取窗与卸载残余见 `t0381_code_f0022`、`t0381_code_f0023`。
    - `t0381_code_f0017`（reply cid 被忽略）：已消除，未回退。
    - `t0381_code_f0018`（知乎关闭复检单快照无等待）：已消除。`_verify_editor_closed` 改 200 轮/15s 有界轮询（`zhihu.py:377-402`），探针 P2/P2b（提交点击后第 2 次快照才移除编辑器）均返回 `submitted`。
    - `t0381_code_f0019`（like 跨快照 ref 锚定 + 单次复检）：已消除。点击节点身份取自 `locate_ref` 当次快照（`douyin.py:530-534`），复检按身份锚定且身份消失不回退他候选（`douyin.py:550-555`），pressed 改轮询（`douyin.py:547-564`）；探针 P4c（点击后快照前插入已 pressed 候选）返回 `liked: False` 且仅点击目标节点，Q1（pressed 第 2 次快照翻转）返回 `liked: True`，already-pressed 幂等由套件覆盖。
    - `t0381_code_f0020`（verify_text_submitted 忽略 pre_body/无轮询/未锚定清空）：主场景已消除——真实使用 `pre_body` 计数增量并轮询（`runtime.py:850-860`）、cleared 经 `editor_node` 的 id/placeholder 锚定（`runtime.py:821-837`，无锚点回退全页）；探针 P5/P5b（已有文本+服务端拒绝+乐观清空）抖音 `verified: False`、知乎抛 `verification_failed`，Q2（延迟渲染）两站均验证通过。截取窗计数残余见 `t0381_code_f0022`，修不彻底。
    - `t0381_code_f0021`（cid DOM/AX 下标 zip + 输入未锚定）：已消除。在 cid 容器快照区间内锚定回复按钮（`douyin.py:604-633`，容器以 `data-cid`/`data-comment-id`/`id=comment-*` 识别）、输入只进身份差分的新编辑器（`douyin.py:634-666`）；探针 P6（c1 无回复按钮、cid=c2）仅点击 `r-reply-2`，P6b（顶层评论框并存）正文只进线程编辑器，cid 未命中零输入由套件覆盖。
- 本轮新发现：2 条（important 1：`t0381_code_f0022`；minor 1：`t0381_code_f0023`）。f0022 为 R4 结论段截取窗提示的实证化（本轮以忠实截断语义探针复现），非范围外新问题；f0023 为本轮锚定清空的实现残余。
- 未进表的提示：文件行数 `runtime.py` 1036（超 800）、`douyin.py` 820（超 800）、`zhihu.py` 484、`bilibili.py` 453（超 400）、测试 1092（超 600），仅提示不进 finding 表。观察：like 身份缺失时仍回退候选下标 0（`douyin.py:556-557`），探针在无 `backend_node_id`/`signature` 的假节点上可被插入的已 pressed 候选顶替假阳性；但真实快照恒携带稳定身份（`session.py:431-432`），该回退在生产路径不可达，建议改为身份缺失即拒绝验证以收紧契约。生产代码 grep 无 `173`/`#96`/`Demo` 硬编码，范围无越界（bilibili 无下载/发评论/点赞命令）。
- 总体判断：R4 四条 blocker 的点名场景（P2/P4c/P5/P5b/Q1/Q2/P6/P6b）全部复现通过，但 verify 计数依赖的 2000 字截取窗使长页面成功提交在真实契约下误报未验证（f0022），AC-0004 写路径打勾不成立，FAIL。
- 系统性 follow-up：`t0381_code_f0022` 的截取窗位于 t0380 框架 `page_snapshot_text`（`runtime.py:737-742`），后续 t0382–t0385 若复用该 helper 做提交验证将继承同类假阴性，应在本 task 修复验证读取语义并沉淀长页面回归探针；无独立等价 tid（已只读核对任务清单），不另立项。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。三站注册 `domestic_direct`、schema 自省与 `profile_required` 门禁由套件 49 passed 覆盖。
- AC-0002：TICK-VALID，re_verified。sec_uid 正则、定时过滤、64 位 ID 字符串化与 upload 门禁前置/草稿及发布落点验证维持成立（抖音 reply 长页面验证残余按行为缺陷出 finding，不作废本条字面 AC，同 R1–R4 口径）。
- AC-0003：TICK-VALID，re_verified。WBI 签名向量、`%20` 编码、None 跳过、view 权益与 -352/-403/412 熔断由代码与套件支撑，本轮 bilibili 未回退。
- AC-0004：TICK-VOID，re_verified。`/feeds`、paging 改写、搜索卡过滤、40362 熔断与 confirm 门禁维持成立，但知乎 comment 在长页面下因 2000 字截取窗计数失败误报 `verification_failed`（`t0381_code_f0022`，忠实截断探针复现），写路径打勾不成立。
- AC-0005：TICK-VALID，trust_prior。依赖实施侧 173 环境脱敏实机只读记录，reviewer 未重跑真实平台；生产代码 grep 无 `173`/`#96` 硬编码。

coverage = 4/5

verdict: FAIL

## Round 6 (2026-12-13T20:03:30+08:00)

reviewed_scope: e4978d09373eaf1f

## Findings

无新发现。

## 结论

- 前轮 finding 复核（以当前 diff 与独立探针为准，不采信处置表自称；reviewer 独立重跑套件 50 passed）：
    - `t0381_code_f0022`（2000 字截取窗计数）：已消除。验证读取改未截断全文 `full_body_text`（`src/backend/cbrowser/agent_executor/sites/runtime.py:744-749`），计数增量在全文上判定（`runtime.py:848-871`），两调用方均改捕获全文 `pre_body`（`zhihu.py:423`、`douyin.py:581`）。重跑 R5 截断探针（忠实 JS 语义：`slice(0,2000)` 真截断、全文不截断；正文先行 >2000 字、目标文本追加于窗外已断言不在窗内）：知乎 `comment` 返回 `submitted`、抖音 `reply-comment` 返回 `verified: True`，实际已发出不再误报。
    - `t0381_code_f0023`（已卸载锚定编辑器返回 False）：已消除。`editor_node_cleared` 选择器未命中返回 `true`（`runtime.py:840-846`，注释明示卸载即 cleared）。探针：知乎 comment 编辑器（placeholder 锚定）发送后卸载、正文确已追加时返回 `submitted`。回归探针：预存文本+编辑器已清+服务端拒绝（不追加）时知乎抛 `verification_failed`，不误判成功；延迟渲染两拍后出现仍验证通过。
    - `t0381_code_f0001`（dm-send peer 未定位误投）：已消除，维持（精确名定位，套件覆盖）。
    - `t0381_code_f0002`（知乎入口未命中穿透）：已消除，维持；本轮强化负向探针复证——入口存在但无编辑器、仅预存评论框时抛 `target_not_found` 且零 input。
    - `t0381_code_f0003`（虚假成功回执）：主体与残余（f0022/f0023）均已消除。
    - `t0381_code_f0004`（子串首匹配）：已消除，维持。
    - `t0381_code_f0005`（s_v_web_id 假阳性）：已消除，维持。
    - `t0381_code_f0006`（confirm 门禁时机）：已消除，维持。
    - `t0381_code_f0007`（encode_query 清洗/None 污染）：已消除，维持。
    - `t0381_code_f0008`（creator-works 定时语义）：已消除，维持。
    - `t0381_code_f0009`（child_count 死表达式）：已消除，维持。
    - `t0381_code_f0010`（真实快照 attrs 白名单）：已消除，维持。
    - `t0381_code_f0011`（知乎编辑器/提交无复检）：已消除，维持（定位轮询+关闭轮询，强化负向探针见 f0002 项）。
    - `t0381_code_f0012`（like/reply 验证误判）：已消除，维持；reply 侧截取窗残余由 f0022 修复覆盖。
    - `t0381_code_f0013`（精确遍交互与 dm peer 子串）：已消除，维持。
    - `t0381_code_f0014`（positional ref 跨快照身份）：已消除，维持。
    - `t0381_code_f0015`（like 类名子串/他候选假阳性）：已消除，维持。
    - `t0381_code_f0016`（reply/comment 未清空假阳性）：已消除，维持。
    - `t0381_code_f0017`（reply cid 被忽略）：已消除，维持。
    - `t0381_code_f0018`（关闭复检无等待）：已消除，维持。
    - `t0381_code_f0019`（like 跨快照 ref 锚定）：已消除，维持。
    - `t0381_code_f0020`（pre_body 未用/无轮询）：已消除，维持；计数对象截取窗残余由 f0022 修复覆盖。
    - `t0381_code_f0021`（cid 下标 zip+输入未锚定）：已消除，维持。
- 本轮新发现：0 条。
- 未进表的提示：文件行数 `runtime.py` 1047（超 800）、`douyin.py` 820（超 800）、`zhihu.py` 484、`bilibili.py` 453（超 400）、测试 1107（超 600），仅提示不进 finding 表。观察一：套件 `FakeSession.extract` 的 `slice(0, 2000)` 分支仍返回未截断正文（`tests/unit/test_t0381_domestic_content_sites.py:191-201`），长页单测单独不 pin 截断语义，本轮生产路径判定以忠实截断探针为准。观察二：`editor_node_cleared` 的 id 选择器会清洗非字母数字字符（`runtime.py:835`），含此类字符的 id 在编辑器仍在场时也会 miss 并返回 true，与「已卸载」不可区分；现无三站编辑器 id 含此类字符的证据，且清空判定仅在全文计数已增长后执行，建议实机采样时核对编辑器 id 形态。生产代码 grep 无 `173`/`#96`/`Demo` 硬编码，范围无越界（bilibili 无下载/发评论/点赞命令）。
- 总体判断：f0022、f0023 已消除，无未解决 critical / important，全部 AC 打勾成立，PASS。
- 系统性 follow-up：无。`page_snapshot_text` 的 2000 字截取仍供风控扫描使用（`runtime.py:737-752`），后续 task 若复用其做提交验证须改用 `full_body_text`；无独立等价 tid。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。三站注册 `domestic_direct`、schema 自省与 `profile_required` 门禁由套件 50 passed 覆盖。
- AC-0002：TICK-VALID，re_verified。sec_uid 正则、定时过滤、64 位 ID 字符串化与 upload 门禁/草稿维持成立；抖音 reply 长页面追加验证由本轮忠实截断探针复证通过。
- AC-0003：TICK-VALID，re_verified。WBI 签名向量、`%20` 编码、None 跳过、view 权益与 -352/-403/412 熔断由代码与套件支撑，本轮 bilibili 未回退。
- AC-0004：TICK-VALID，re_verified。`/feeds`、paging 改写、搜索卡过滤、40362 熔断与 confirm 门禁维持成立；知乎 comment 长页面不再误报（忠实截断探针返回 `submitted`），写回答无编辑器负向探针零输入拒止，写路径打勾成立。
- AC-0005：TICK-VALID，trust_prior。依赖实施侧 173 环境脱敏实机只读记录，reviewer 未重跑真实平台；生产代码 grep 无 `173`/`#96` 硬编码。

coverage = 4/5

verdict: PASS

## Round 7 (2026-12-13T20:12:25+08:00)

reviewed_scope: e4160b62cd4c792a

## Findings

无新发现。

## 结论

- 范围确认（生产代码自 R6 PASS 未变，仅测试侧增量）：
    - 全部生产文件 mtime 均不晚于 2026-12-13T19:45:16（`src/backend/cbrowser/agent_executor/sites/runtime.py`、`douyin.py`、`zhihu.py`；`refs.py` 19:24:42、`session.py` 19:13:45 更早），早于 R6 审查时刻 20:03:30；R6 后仅 `tests/unit/test_t0381_domestic_content_sites.py` 于 20:05:38 修改，`task.md` 20:08:07 为打勾更新。
    - 行数与 R6 结论逐字一致：`runtime.py` 1047、`douyin.py` 820、`zhihu.py` 484、`bilibili.py` 453；测试 1107 → 1180（+73）。
    - R6 修复点在现文件原位维持：f0022 全文读取 `runtime.py:744-749` 与计数判定 `runtime.py:865`，调用方捕获全文 `douyin.py:581`、`zhihu.py:423`（验证在 `douyin.py:673`、`zhihu.py:429`）；f0023 选择器未命中视为 cleared 在 `runtime.py:840-846`。
- 新测试触达生产逻辑抽查（均经真实 handler 入口 `_handler(...)(ctx, ...)` 且断言生产回执）：
    - `test_zhihu_comment_long_page_beyond_slice_window`（`tests/unit/test_t0381_domestic_content_sites.py:1047-1056`）与 `test_douyin_reply_long_page_beyond_slice_window`（`:1097-1108`）：正文先行 4000 字（`slice(0,2000)` 窗外）、发送后追加文本，断言 `submitted` / `verified: True`，路径为 `full_body_text` → `verify_text_submitted` 计数增量（`runtime.py:848-871`）。
    - `test_zhihu_comment_editor_unmount_selector_miss`（`:1059-1068`）：发送时卸载 placeholder 编辑器（FakeSession 建模 `:151-156`），走 `editor_node_cleared` 的 placeholder 选择器未命中分支（`runtime.py:836-846`）。
    - FakeSession 保真度同步：`slice(0,2000)` 分支真截断（`:211-222`，仅对 innerText 部分截断、全文分支不截断）；锚定清空分支按生产 JS 三目字面量模拟 hit/miss（`:191-204`）。
    - 敏感性探针（运行时 monkeypatch，不改文件）：将 `full_body_text` 模拟为截断窗语义时，长页两测均失败（知乎 `SiteError`、抖音断言失败）；将 `editor_node_cleared` 强制恒假时 selector-miss 测失败——三测均真实 pin 住 f0022/f0023 生产语义，非假绿。
- 前轮 finding 复核（以当前 diff 为准；生产代码未变，故 R1–R6 全部已消除项维持，重点复证 R6 两项）：`t0381_code_f0022` 已消除且现由套件长页测 pin 住；`t0381_code_f0023` 已消除且现由 selector-miss 测 pin 住；`t0381_code_f0001`–`f0021` 维持已消除，R6 covered 场景无回退面。
- 本轮新发现：0 条。
- 未进表的提示：文件行数 `runtime.py` 1047（超 800）、`douyin.py` 820（超 800）、`zhihu.py` 484、`bilibili.py` 453（超 400）、测试 1180（超 600），仅提示不进 finding 表，与 R6 同口径。观察：FakeSession `slice(0, 500)` 分支仍返回未截断正文（`tests/unit/test_t0381_domestic_content_sites.py:223-224`），但该表达式仅供 `wait_cloudflare_clear` 风险扫描（`runtime.py:762-766`），不在提交验证路径上，不影响本轮新测结论；R6 观察二（id 选择器清洗后 miss 与卸载不可区分，`runtime.py:835`）维持为实机采样提示，本轮无新证据。reviewer 独立重跑套件 53 passed（R6 50 + 本轮新增 3），3 条新测单独筛选均通过；`task.md` 五条 AC 均为 `- [x]`。
- 总体判断：生产代码与 R6 PASS 范围一致，新增测试真实覆盖 f0022/f0023 回归面，无未解决 critical / important，全部 AC 打勾成立，PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。三站注册 `domestic_direct`、schema 自省与 `profile_required` 门禁由套件 53 passed 覆盖，生产代码自 R6 未变。
- AC-0002：TICK-VALID，re_verified。sec_uid 正则、定时过滤、64 位 ID 字符串化与 upload 门禁/草稿维持成立；抖音 reply 长页面追加验证现由套件 `test_douyin_reply_long_page_beyond_slice_window` pin 住并经截断模拟探针证伪敏感。
- AC-0003：TICK-VALID，re_verified。WBI 签名向量、`%20` 编码、None 跳过、view 权益与 -352/-403/412 熔断由代码与套件支撑，bilibili 生产文件自 R6 未变。
- AC-0004：TICK-VALID，re_verified。`/feeds`、paging 改写、搜索卡过滤、40362 熔断与 confirm 门禁维持成立；知乎 comment 长页面与编辑器卸载两条路径现由套件新测 pin 住（`submitted`），写路径打勾成立。
- AC-0005：TICK-VALID，trust_prior。依赖实施侧 173 环境脱敏实机只读记录，reviewer 未重跑真实平台；生产代码无 `173`/`#96` 硬编码（R6 后生产未变）。

coverage = 4/5

verdict: PASS

## Round 8 (2026-12-13T20:21:40+08:00)

reviewed_scope: 925e2f14447e9b0f

## Findings

无新发现。

## 结论

- 范围确认（生产代码与 R7 PASS 内容一致，仅测试侧 FakeSession 解析修复）：
    - 行数与 R7 逐字一致：`runtime.py` 1047、`douyin.py` 820、`zhihu.py` 484、`bilibili.py` 453；其余生产文件 mtime 均不晚于 R6 审查（`refs.py` 19:24:42、`session.py` 19:13:45、`builtins.py`/`cli.py`/`bilibili.py` 18:49–18:58、`douyin.py`/`zhihu.py` 19:45:16）。`runtime.py` mtime 20:16:31 为临时变异探针回滚痕迹，内容锚点与 R7 原位一致：全文读取 `src/backend/cbrowser/agent_executor/sites/runtime.py:744-749`、selector 未命中返回 `: true` 在 `:840-846`（字面量 `:842`，该函数内无 `: false`）、计数增量判定 `:865-866`；调用方全文捕获 `douyin.py:581`/`zhihu.py:423`、验证在 `douyin.py:673`/`zhihu.py:429`。`runtime.py` 相对 anchor 的 diff 仅 3 个 hunk（`control_client` 字段、`full_body_text`、`editor_node_cleared`/`verify_text_submitted` 等新增块），无探针残留改动。
    - 测试侧净增量：套件 1180 → 1194 行（+14），仅 FakeSession 锚定清空分支（`tests/unit/test_t0381_domestic_content_sites.py:191-218`）：先以 JSON 解码 `querySelector(...)` 字符串字面量（`:198-205`，处理 `\"` 与 `\uXXXX` 转义）再解析 placeholder（`:206-210`），miss 分支改匹配表达式自身三元字面量 `\)\s*:\s*(true|false)\s*;`（`:196`）并按字面量返回值（`:211-217`）。
- 新 Fake 解析触达生产 JS 语义抽查（运行时探针，不改文件；表达式按生产构造 `runtime.py:837-842` 生成，选择器含 `\u5199\u8bc4\u8bba` 转义）：
    - 编辑器已卸载（selector miss）+ 生产字面量 `: true` → `True`；同表达式改 `: false`（变异形态）→ `False`，字面量敏感成立（对应 f0023 的 `:true` 回滚后状态）。
    - 编辑器在场命中 placeholder + `editors_cleared=False` → `False`；+ `True` → `True`，解码后 hit 分流正确，不再恒落回哨兵值掩盖 miss 语义。
- 前轮 finding 复核：`t0381_code_f0001`–`f0021` 维持已消除（生产文件自 R6/R7 未变）；`t0381_code_f0022`（截取窗计数）维持已消除，`full_body_text` 路径与长页用例未回退；`t0381_code_f0023`（selector miss 视为 cleared）维持已消除，生产字面量 `: true` 原位且现由新 Fake 解析按字面量值建模（变异探针区分）。
- 本轮新发现：0 条。
- 未进表的提示：文件行数 `runtime.py` 1047（超 800）、`douyin.py` 820（超 800）、`zhihu.py` 484、`bilibili.py` 453（超 400）、测试 1194（超 600），仅提示不进 finding 表，与 R6/R7 同口径。观察：Fake 的锚定分支仅建模 placeholder 选择器，id 锚定路径（生产 `runtime.py:834-835`）未建模、落回 `editors_cleared` 哨兵；现行用例编辑器均 placeholder 或无锚定形态且生产 id 逻辑自 R6 未变，不影响本轮结论，维持 R6 关于 id 选择器实机采样提示。
- 总体判断：生产代码经行数/锚点/mtime/diff 四方核对与 R7 PASS 内容一致（探针回滚 byte-identical），新 Fake 解析真实触达生产三元与选择器语义，套件 53 passed 无回归，全部 AC 打勾成立，PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。三站注册 `domestic_direct`、schema 自省与 `profile_required` 门禁由套件 53 passed 覆盖，生产代码与 R7 一致。
- AC-0002：TICK-VALID，re_verified。sec_uid 正则、定时过滤、64 位 ID 字符串化与 upload 门禁/草稿维持成立；抖音 reply 长页面验证路径生产未变。
- AC-0003：TICK-VALID，re_verified。WBI 签名向量、`%20` 编码、None 跳过、view 权益与 -352/-403/412 熔断由代码与套件支撑，bilibili 生产文件未变。
- AC-0004：TICK-VALID，re_verified。`/feeds`、paging 改写、搜索卡过滤、40362 熔断与 confirm 门禁维持成立；知乎 comment 编辑器卸载路径现由新 Fake 按生产字面量区分（探针 `:true→True`、`:false→False`），写路径打勾成立。
- AC-0005：TICK-VALID，trust_prior。依赖实施侧 173 环境脱敏实机只读记录，reviewer 未重跑真实平台；生产代码与 R7 一致，无 `173`/`#96` 硬编码新增。

coverage = 4/5

verdict: PASS
