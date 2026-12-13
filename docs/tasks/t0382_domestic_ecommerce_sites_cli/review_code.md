# Task review t0382（reviewer_focus: 代码）

- task：`t0382_domestic_ecommerce_sites_cli`
- spec：`docs/tasks/t0382_domestic_ecommerce_sites_cli/task.md`
- diff_anchor：`4ca548133fa3eb6b0ca918b46420a0ae092dfa6c`
- target：`git diff 4ca548133fa3eb6b0ca918b46420a0ae092dfa6c`
- round：1
- reviewed_at：2026-12-13T20:39:49+08:00

reviewed_scope: 1dbd744ed6bce8dc

## Findings

### t0382_code_f0001 - jd/taobao cs-send 忽略 sku/item_id 首匹配领养客服窗口，领养失败回退当前页发送

- 严重度：critical
- 锚点：行为缺陷；spec 范围 jd/taobao `cs-send`（目标为指定商品/店铺客服会话）
- 位置：`src/backend/cbrowser/agent_executor/sites/jd.py:310-319`、`src/backend/cbrowser/agent_executor/sites/taobao.py:381-389`、`src/backend/cbrowser/agent_executor/sites/runtime.py:803-811`
- 问题：两处均以 `adopt_by_url_contains("jdcs.jd.com"/"wangwang")` 取 targets 序首个匹配页，传入的 `sku`（jd）/`item_id`（taobao）只在无窗口时用于开窗，已有窗口时完全不参与匹配；领养未命中时又以 `or ctx.target_id` 回退当前页（`if not adopted: raise` 因 target_id 恒真成死代码），在详情页上继续找输入框发送。独立探针：jd 窗口 pid=111 在前、pid=222 在后时以 sku=222 发送，领养调用为首窗 t-csA 并返回 `sent:true, verified:true`；taobao 以 item_id=222 发送同样领养 seller=111 窗口并报成功；jd 无 jdcs 窗口（开窗目标 URL 不含 jdcs.jd.com）时回退详情页 t-1 完成发送并报成功。消息不可撤回地外发到错误客服窗口、或落到非客服页面输入面，消费端无法区分。
- 建议：按 sku/pid（jd URL 的 `pid=`）与店铺标识构造领养谓词并要求唯一锚定，不匹配或多窗无法唯一锚定时抛 `target_not_found`；删除 `or ctx.target_id` 通用回退（仅 in-page panel 已验证可见时才允许留当前页）。

### t0382_code_f0002 - cs-open 仅以窗口计数报成功：jd 在错误目标上查 passport、taobao 未核验新目标

- 严重度：important
- 锚点：AC-0004（jd `cs-open` 遇 `passport.jd.com` 立即熔断）；taobao 行为缺陷（spec 范围 `cs-open` 以 `wait_for_target_count` 捕获窗口）
- 位置：`src/backend/cbrowser/agent_executor/sites/jd.py:298-307`、`src/backend/cbrowser/agent_executor/sites/taobao.py:362-378`
- 问题：两处在点击「联系客服」后只等目标计数达标即报 `opened:true`，均未领养新目标核验其 URL/状态。jd 的 `_assert_not_passport(ctx)` 在 `ctx.target_id` 仍为详情页时执行 `location.href`，查不到新窗口对象：探针中新目标为 `passport.jd.com` 时仍返回 `opened:true, via:new_target`，AC-0004 的二次登录熔断在点击路径恒失效（直达路径 `_open_cs` 的 passport 检查在 `open_page` 后立即执行，导航未提交时读到的仍是旧页 URL，同样存在竞态）。taobao 探针中新目标为登录页时返回 `opened:true, via:new_target` 且当前目标仍是详情页。
- 建议：计数达标后按新 target_id 领养并核验 URL（jd 须非 passport 且 host 为 jdcs，taobao 须 wangwang/客服 host）与风控状态，通过才报 opened；passport/risk 命中抛 `risk_error`。jd passport 检查改为在等待窗口内轮询 location（或领养后检查），不得以单次瞬时读数判定。

### t0382_code_f0003 - taobao cart-add toast 复检无点击前基线，页面既有短语即可误报成功

- 严重度：important
- 锚点：spec 范围 taobao `cart-add`「toast 前后对比确认」
- 位置：`src/backend/cbrowser/agent_executor/sites/taobao.py:309-330`
- 问题：点击后有界轮询只判断加购成功短语是否出现于整页正文，无点击前出现次数基线、不要求增长（与共享 `verify_text_submitted` 的次数增长口径不一致）。探针：点击不产生任何 toast（click 空操作）、正文预置买家评价「已加入购物车，…」时首轮轮询即返回 `added:true, verified:true`；详情页评价/推荐区出现该短语时同理假阳性。另「请选择规格」在首轮即抛 `verification_failed`，toast 迟到与该提示共存时还会假阴性。
- 建议：点击前以 `full_body_text` 统计成功短语出现次数，轮询要求次数增长才算验证通过；规格未选判定放在等待窗口结束仍无 toast 增长时；回执删除 `via_ref`（当次快照位置引用对外无意义）。

### t0382_code_f0004 - taobao 风控复检只在预热落地瞬间，等待期内出现的滑块被吞为空结果成功

- 严重度：important
- 锚点：AC-0003（命中 `punish`/`baxia`/可见滑块 DOM 立即熔断不重试）
- 位置：`src/backend/cbrowser/agent_executor/sites/taobao.py:48-51`、`src/backend/cbrowser/agent_executor/sites/taobao.py:75-86`、`src/backend/cbrowser/agent_executor/sites/taobao.py:172-185`、`src/backend/cbrowser/agent_executor/sites/taobao.py:227-238`
- 问题：`_assert_no_risk`（URL 标记＋可见 `#nocaptcha`/`#nc_1_wrapper`/`#baxia-dialog-content`）只在 `warmup_then_navigate` 落地后执行一次；`search` 随后等待商品链接（超时被吞）、滚动、提取，`detail` 等待 readyState（超时被吞）后直接提取，两处等待/提取后均无复检。探针：可见性 JS 落地首查为 false、等待期后为 true 时，`search` 返回 `items:[]` 的成功回执而非熔断——延迟渲染的 baxia 滑块（淘宝风控常态）恰在该窗口内出现。
- 建议：`search`/`detail` 在等待与滚动之后、提取与返回之前复检 `_assert_no_risk`；等待超时路径先复检再决定返回空结果还是熔断。

### t0382_code_f0005 - taobao rates 将 item_id/seller_id 未转义拼入页面 fetch JS 字符串

- 严重度：important
- 锚点：行为缺陷（注入）；AC-0003 JSONP 评价解析的实现方式
- 位置：`src/backend/cbrowser/agent_executor/sites/taobao.py:263-270`
- 问题：`item_id`、`seller_id` 未经 `quote`/编码直接拼接进单引号 JS 字符串字面量后交 `evaluate` 在已登录淘宝页执行。探针：seller_id=`2');globalThis.__pwned=1;//` 时实际执行表达式为 `fetch('...sellerId=2');globalThis.__pwned=1;//&order=3...', ...)`,注入语句脱离字符串成为页面上下文代码；seller_id 取自商品页抓取数据再喂入 CLI 时构成页面数据到登录态会话的注入链。其他位置（xianyu/jd 参数、runtime `same_origin_fetch` 用 `json.dumps` 构造 init）均有转义，此处手写拼接独树。
- 建议：先以 `urlencode` 构造完整 URL，再以 `json.dumps(url)` 生成 JS 字符串字面量（或改走 `same_origin_fetch` 的 init 构造），禁止手写 `fetch('...'+param+'...')` 拼接。

### t0382_code_f0006 - xianyu status 无正证据：空白未渲染页即报 logged_in

- 严重度：important
- 锚点：行为缺陷（验活假阳性）；spec 范围 xianyu `status`（Cookie 与 `/personal` 验活）、AC-0005 登录态检查
- 位置：`src/backend/cbrowser/agent_executor/sites/xianyu.py:39-45`、`src/backend/cbrowser/agent_executor/sites/xianyu.py:125-130`
- 问题：`_status` 以「URL 不含 passport. 且正文前 2000 字不含登录提示词」判登录，无任何正证据，全程不读 Cookie（与范围「Cookie 与 /personal 验活」不符），且 `_open` 只等 host 到达与 Cloudflare 清除、不等 SPA 渲染完成。探针：页面正文为空（未渲染外壳）时返回 `logged_in:true`。同类假阳性在 t0381 曾判 important（以访客 cookie 判登录）；本处登录态误报会误导后续写操作前置判断与 AC-0005 实测结论。
- 建议：要求正证据组合（登录态 Cookie 名存在，或 `/personal` 渲染后正向元素：退出登录/昵称/我的闲鱼）并等待渲染稳定（如正文非空或等关键元素）再判定，缺正证据返回 `logged_in:false`。

### t0382_code_f0007 - xianyu im-send 无 peer/item_id 时向默认会话发送且回执不含收件人

- 严重度：important
- 锚点：行为缺陷（误投）；spec 范围 xianyu `im-send`（向指定会话发送）
- 位置：`src/backend/cbrowser/agent_executor/sites/xianyu.py:352-368`
- 问题：`peer` 与 `item_id` 均缺失时直接打开通用 `/im`（默认/最近会话）并输入点击发送，成功回执只有条数没有收件人身份，调用方无从核对目标。探针：仅传 text 调用返回 `sent:true, verified:true`，页面 URL 为通用 `/im`。`peer` 已给但未定位时现有代码会抛错拒发（正确），但完全不给身份锚点时与 t0381 dm-send 残余同类：确认门禁通过后任意默认会话即成外发对象。
- 建议：`peer` 与 `item_id` 均缺失时抛 `invalid_params`（要求显式锚定其一）；回执带上已核验的当前会话对端身份。

### t0382_code_f0008 - 三站发送输入框裸 role=textbox 首匹配，jd/xianyu 发送按钮无唯一性校验

- 严重度：minor
- 锚点：行为缺陷（定位精确性）；spec 范围三站真实 CDP 发送
- 位置：`src/backend/cbrowser/agent_executor/sites/jd.py:283-290`、`src/backend/cbrowser/agent_executor/sites/jd.py:322-328`、`src/backend/cbrowser/agent_executor/sites/taobao.py:391-397`、`src/backend/cbrowser/agent_executor/sites/xianyu.py:370-381`
- 问题：输入框均以 `locate_ref(role="textbox", exclude_text="搜索")` 取快照序首个匹配，仅排除名称含「搜索」的框，其余任何 textbox（筛选/其他编辑面）都可中选；jd `_click_exact` 与 xianyu 发送按钮定位为 exact 优先后子串回退的首匹配，无唯一性校验（taobao 发送按钮已有 `_snapshot_click_exact` 唯一校验，此口径未统一）。探针：jd 会话页快照含筛选 textbox 在前、两个同名「发送」按钮时，jd cs-send 把正文输入筛选框并点击首个发送按钮仍返回成功回执（真实环境复检可能失败兜底，但输入已落入错误控件）。
- 建议：发送按钮统一唯一精确校验（多命中抛 `target_not_found`，复用 taobao `_snapshot_click_exact` 口径）；输入框增加 composer 区分 criteria（placeholder/testid/contenteditable 或唯一 textbox 校验），禁止裸 role 首匹配。

### t0382_code_f0009 - 范围承诺字段未提取：taobao/jd detail、taobao cs-read frame、xianyu im-read 商品卡

- 严重度：minor
- 锚点：spec 范围对应条目（AC 字面未含，不作废打勾）
- 位置：`src/backend/cbrowser/agent_executor/sites/taobao.py:188-224`、`src/backend/cbrowser/agent_executor/sites/taobao.py:333-356`、`src/backend/cbrowser/agent_executor/sites/jd.py:150-198`、`src/backend/cbrowser/agent_executor/sites/xianyu.py:278-328`
- 问题：taobao `detail` 只回标题/价格/销量/SKU，JS 无店铺/发货地选择器且 `parse_detail_dom` 丢弃正文，范围承诺的店铺、发货地未提取；jd `detail` 只回 `param_labels`（参数名无值），无 `pc_item_getWareGraphic` 图文兜底；taobao `cs-read` 仅在顶层 document 上 `querySelectorAll`，无子 iframe 帧遍历，与「支持子 iframe 帧隔离」不符（消息在 iframe 时读不到）；xianyu `im-read` 只回 peer 与清洗后消息，无关联商品卡。
- 建议：补齐字段，或在 finalization 同步 spec 范围删去未实现项（二选一并留痕）。

### t0382_code_f0010 - taobao cs-read 回退领养任意 taobao.com 页面，未验证客服面板存在

- 严重度：minor
- 锚点：行为缺陷；spec 范围 taobao `cs-read`（网页版旺旺会话消息）
- 位置：`src/backend/cbrowser/agent_executor/sites/taobao.py:345-356`
- 问题：无 wangwang 窗口时回退 `adopt_by_url_contains("taobao.com")` 领养 targets 序首个淘宝页（可为详情/搜索页）并以 `[class*="message"]` 类通用选择器读「消息」直接返回。探针：无客服窗口时从搜索页读出其页内文本并以 cs-read 回执返回，而非「先 cs-open」的 `target_not_found`。in-page panel 场景确需当前页读取，但实现未验证面板存在，非客服页同样穿透。
- 建议：回退领养前验证客服面板/旺旺帧存在（如可见面板选择器），不存在抛 `target_not_found`；wangwang 精确领养路径保持。

### t0382_code_f0011 - jd detail 实时价 fetch 传输失败无 DOM 回退，整命令失败

- 严重度：minor
- 锚点：行为缺陷；spec 范围 jd `detail`「优先 p.3.cn 实时价 + DOM 回退」
- 位置：`src/backend/cbrowser/agent_executor/sites/jd.py:171-189`
- 问题：`_detail` 对 `p.3.cn` 的 `_fetch_json` 调用无异常隔离：fetch 被拒（CORS/网络/登录失效）时 `same_origin_fetch` 抛出，详情整条失败，已在手边的 DOM 价格/标题/图片不再使用（-1.00 过滤后的 DOM 回退仅覆盖「取到无效价」不覆盖「取不到价」）。探针：fetch 抛错时 jd detail 直接上抛异常，DOM 数据未被使用。对照 xianyu MTOP 调用均有捕获后回退 DOM。
- 建议：价格 API 调用包 try/except，失败按无实时价处理走 DOM 价格回退（`_cart_list` 路径保持失败上抛语义）。

### t0382_code_f0012 - xianyu im-send editor_node 死变量

- 严重度：minor
- 锚点：行为缺陷（死代码/意图误导）
- 位置：`src/backend/cbrowser/agent_executor/sites/xianyu.py:373`
- 问题：`editor_node = next((n for n in ctx._cached_nodes if str(n.get("ref")) == ref), None)` 赋值后全函数未使用（验证走条数增长＋末条一致），保留会误导后续维护者以为编辑器清空参与了复检口径。
- 建议：删除该行，或改为与 taobao/jd 一致的编辑器清空复核并写入验证条件。

## 结论

- 本轮新发现：12 条（critical 1、important 6、minor 5）
- 未进表的提示：文件行数 xianyu 477、taobao 425 超 400 行拆分建议阈值（未达 800），runtime 1060 行为基线已超 800、本 task 净增仅 13 行，仅列路径与行数不进 finding 表；jd 356、测试 451 未超阈值。圈复杂度按控制分支手算（不含 `or` 默认值链）：xianyu `_publish` 约 13、`_im_send` 约 11，超 10 提示阈值、未达 15，不进 finding 表。xianyu im-send 复检窗口实现为 15s 上限（AC 字面 3 秒），但条数增长＋末条一致更严，不影响 AC-0002 打勾。范围无越界：builtins 仅新增三站，无硬编码核查通过（生产文件 grep 无 `173`/`#96`/`Demo`）。审查者独立重跑 `tests/unit/test_t0382_domestic_ecommerce_sites.py` 14 passed，并以 FakeSession 探针复现 f0001–f0011（f0012 为静态死代码）。
- 总体判断：存在未解决 critical/important，且 AC-0003/AC-0004/AC-0005 打勾不成立，FAIL。
- 系统性 follow-up：无（已只读核对任务清单，无等价 tid；均为本 task 适配器内缺陷）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。三站 schema 动作集与 adapter 一致、三站 `profile_required` 且 session_factory 零调用（探针），套件 registry `domestic_direct` 断言通过。
- AC-0002：TICK-VALID，re_verified。MTOP 优先/DOM 回退、im-send 确认门禁（套件零建会话）＋条数增长尾行有界轮询、publish 超 9 张在 push 前拒绝（套件）与 `--publish` 无 `--confirm` 在 push/open 前抛错（探针 pushed/calls 均空）均有代码与证据。
- AC-0003：TICK-VOID，re_verified。首页预热序、data-spm 兜底、JSONP 解析、确认门禁成立，但等待期出现的可见滑块无二次熔断（探针返回空结果成功），熔断条款不完整，见 f0004。
- AC-0004：TICK-VOID，re_verified。冷启动单次重试、-1.00 过滤、高清图与确认门禁成立，但 cs-open 点击路径在详情页目标上查 passport、新窗口为 passport 时仍报 opened（探针），熔断条款不成立，见 f0002。
- AC-0005：TICK-VOID，trust_prior。仅能依赖 progress 记录（三站 status＋search ok，生产无 `173` 硬编码已复核），但记录未含 detail 提取，且 `#96`＋`--allow-network-policy-mismatch` 无法独立证实指定国内直连环境，证据不足支撑全称打勾。

coverage = 4/5

verdict: FAIL

## Round 2 (2026-12-13T20:51:16+08:00)

reviewed_scope: d5278fec63f7983e

## Findings

### t0382_code_f0013 - taobao cs-send in-page panel 路径未核验锚定身份，锚点商品与当前页不一致时仍向当前页面板发送（f0001 残余）

- 严重度：important
- 锚点：行为缺陷（误投）；spec 范围 taobao `cs-send`（向指定商品/店铺客服会话发送）
- 位置：`src/backend/cbrowser/agent_executor/sites/taobao.py:459-480`
- 问题：窗口领养按 `item_id`/`seller_id` 唯一匹配已修复，但领养未命中（含多窗匹配歧义时 `adopt_by_url_matching` 按设计返回 None）时，只要当前页存在客服面板（`_CS_PANEL_JS` 仅验存在性，不验面板归属商品/店铺）即跳过开窗直接在当前页输入发送。独立探针：当前页为 item111 详情页且面板存在、无 wangwang 窗口时以 `item_id=222` 调用，仍在该页文本框输入并点击发送，返回 `sent:true, verified:true`。JD 路径无此回退、锚定严格；淘宝面板路径使 `--item-id` 锚定在该分支失效，消息可落入另一商品店铺的客服面板。另回退分支中 `_cs_open` 已领养新窗后靠 `ctx.target_id` + URL 含 `wangwang` 兜底，属开窗即锚定，可接受。
- 建议：面板路径发送前核验当前页身份与 `item_id`/`seller_id` 锚定一致（如 `location.href` 的 `id` 参数或面板 DOM 的店铺标识），不一致时先 `_cs_open` 锚定商品页开窗再复检；领养歧义（多窗匹配）时拒绝发送而非落入面板回退。

### t0382_code_f0014 - xianyu status 以 \_m_h5_tk（未登录 MTOP token cookie）作登录正证据（f0006 残余）

- 严重度：important
- 锚点：行为缺陷（验活假阳性）；spec 范围 xianyu `status`（Cookie 与 `/personal` 验活）
- 位置：`src/backend/cbrowser/agent_executor/sites/xianyu.py:137-147`
- 问题：空白页假阳性已修复，但 `_m_h5_tk=` 仍列入 `has_login_cookie` 三标记之一。`_m_h5_tk` 为 MTOP H5 接口未登录亦下发的 token cookie，非登录态证据。独立探针（隔离正证据）：cookie 仅 `_m_h5_tk=visitor-token`、正文无「退出登录/我的闲鱼」且无登录提示词、非空外壳文本时返回 `logged_in:true`。对比淘宝 `status` 仅认 `tracknick=` 登录 cookie。访客态误报登录会误导写操作前置判断与 AC-0005 登录态结论。
- 建议：从登录 cookie 标记删除 `_m_h5_tk`，仅保留登录态 cookie（如 `unb=`/`tracknick=`）或已登录正向 DOM 证据（退出登录/昵称）组合判定。

### t0382_code_f0015 - taobao cs-open 新窗仅验 taobao/tmall 域名，任意淘宝弹窗即报 opened（f0002 残余，minor）

- 严重度：minor
- 锚点：行为缺陷（开窗误报）；spec 范围 taobao `cs-open`（捕获客服窗口）
- 位置：`src/backend/cbrowser/agent_executor/sites/taobao.py:427-437`
- 问题：登录墙新窗已熔断，但非登录的任意 `taobao.com`/`tmall.com` 新窗（只要 URL 含域名即通过）也报 `opened:true, via:new_target`，未要求 `wangwang` 客服窗。独立探针：新窗为 `https://www.taobao.com/activity/promo` 时返回 `opened:true`。后续 `cs-send` 有锚定复检兜底拒绝误投，故仅为开窗回执误报。另领养（`session.adopt`）发生在 host 校验之前，校验失败时当前 target 已被切换（命令抛错后该上下文即弃，影响有限）。
- 建议：新窗 URL 须含 `wangwang`（或客服 host 白名单）才报 opened，域名级放行收紧。

### t0382_code_f0016 - taobao cs-read 子 iframe 回退把控件标签当消息返回（f0009 残余，minor）

- 严重度：minor
- 锚点：行为缺陷（错答案）；spec 范围 taobao `cs-read`（支持子 iframe 帧隔离）
- 位置：`src/backend/cbrowser/agent_executor/sites/taobao.py:389-397`
- 问题：顶层消息为空时回退遍历非主帧 snapshot 节点，把全部非空 `name` 原样作 `messages` 返回，不区分消息气泡与控件。独立探针：子帧含「发送按钮」「请输入消息」「买家消息你好」三节点时回执 `messages` 三条全列，前两条为控件标签而非消息。只读命令输出污染，调用方无法区分真消息与界面控件文本。
- 建议：iframe 回退仅收消息类节点（如排除 button/textbox 等控件 role，或按消息容器选择器/role 过滤 `[class*=message]` 同口径节点名）。

## 结论

- 前轮 finding 复核（以 diff 与本轮独立探针为准，不采信处置表自称）：
    - f0001：修不彻底。JD 按 `pid=` 唯一领养（探针 pid111/pid222 窗以 sku=222 发送、领养 t-csB；重复 pid 窗拒发且无 input 调用）与淘宝 wangwang 窗口按 item 唯一领养（探针领养正确窗）均已消除；淘宝 in-page panel 路径未核验锚定身份残余见 f0013。
    - f0002：修不彻底（minor 残余）。JD 新窗领养后验 passport/jdcs（探针 passport 新窗 `RiskBlockedError/login_wall`）、直达路径轮询 location（套件 passport_redirect 通过）、淘宝 login 新窗熔断（探针 `login_wall`）均已修复；淘宝任意淘宝域名新窗仍误报 opened 见 f0015。
    - f0003：已消除。点击前正文短语计数基线（`taobao.py:331-343`），预置评价短语+点击无 toast 探针返回 `verification_failed`；「请选择规格」判定移至等待窗口结束；回执已无 `via_ref`。
    - f0004：已消除。`search` 等待/滚动后与提取后双复检、提取前复检（`taobao.py:184-189`），延迟滑块探针两处均 `RiskBlockedError`；`detail` 等待后复检（`taobao.py:244`）探针返回 `taobao_risk`。
    - f0005：已消除。`urlencode` 构造 URL 后 `json.dumps` 生成 JS 字面量（`taobao.py:272-287`）；恶意 seller_id 探针执行表达式为 `fetch("...sellerId=2%27%29%3BglobalThis...")`，原始注入串不存在、已编码。
    - f0006：修不彻底。空白未渲染页已返回 `logged_in:false`（探针+套件），但 `_m_h5_tk` 访客 cookie 残余见 f0014。
    - f0007：已消除。无 peer/item_id 时抛 `invalid_params` 且零会话调用（探针 `calls=[]`）；回执带已核验 peer（套件断言 `peer==卖家`）。
    - f0008：已消除。三站均唯一 textbox（`runtime.py:828-844`，探针双 textbox 时 `target_not_found` 且无 input）+ 唯一精确发送按钮（jd `_click_exact`、taobao `_snapshot_click_exact`、xianyu 计数）。
    - f0009：基本消除，minor 残余见 f0016。淘宝 detail 已提取 shop/location；JD detail 已回 key+value 参数、DOM 图为空时 `pc_item_getWareGraphic` 兜底（探针取到高清图文图并转 `/jfs/`）；闲鱼 im-read 已回 `item_card`（`xianyu.py:306-308`）；淘宝 cs-read iframe 回退机制已在但含控件噪声见 f0016。
    - f0010：已消除。无 wangwang 窗且当前页无客服面板时抛 `target_not_found`（探针不再领养任意 taobao 页）；面板存在性经 `_CS_PANEL_JS` 验证（`taobao.py:374-385`）。
    - f0011：已消除。实时价 fetch 异常捕获后 DOM 回退（探针/套件 `price=44.00, price_source=dom`），图文兜底同样隔离。
    - f0012：已消除。闲鱼 `editor_node` 死变量已删除（grep 无命中）；JD/淘宝 `editor_node` 均传入 `verify_text_submitted` 参与清空复检。
    - 附带修复复核：`registry.py` 数值→字符串参数coercion（`registry.py:293-297`）探针验证纯数字 item_id/seller_id 以十进制字符串通过 schema（大整数 int 精确转回）；边缘观察：「00123」前导零、「1e6」形输入仍被 CLI `_coerce_value` 先转数值而改变语义，属既有 CLI 行为，非本轮 finding。
- 本轮新发现：4 条（important 2、minor 2；f0013/f0014 为 f0001/f0006 残余，f0015/f0016 为 f0002/f0009 残余）。
- 未进表的提示：文件行数 jd 445、taobao 514、xianyu 521 超 400 拆分建议阈值（未达 800），runtime 1093 为基线已超 800、本 task 净增有限，仅列路径与行数不进 finding 表；圈复杂度手算 xianyu `_publish` 约 13、`_im_send` 约 11、taobao `_cs_send` 约 10，超 10 提示阈值未达 15，不进 finding 表。淘宝 `detail` 仅在提取前复检风控（`search` 有提取后再复检），提取后瞬间渲染的风控窗口未覆盖，属非阻断观察。审查者独立重跑 `tests/unit/test_t0382_domestic_ecommerce_sites.py` 26 passed，并以 FakeSession 探针复现/证伪 f0001–f0012 全部路径（结论如上）。
- 总体判断：存在未解决 important（f0013、f0014），FAIL；AC-0001 至 AC-0005 打勾本轮均成立（AC-0005 依赖更新后的 deploy 记录，见下），但不抵充两条残余 important。
- 系统性 follow-up：无（已只读核对任务清单；本轮问题均为本 task 三适配器内缺陷，无等价 tid）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。三站注册 `domestic_direct` 与动作集、schema 自省与 profile 门禁由套件断言通过（26 passed），数值参数 coercion 修复经探针验证。
- AC-0002：TICK-VALID，re_verified。闲鱼 MTOP 优先/无 SDK DOM 回退（search+detail 套件）、im-send 确认门禁零建会话与条数增长尾行复检、publish 9 张上限与 `--publish --confirm` 双路径（套件）均有代码与探针证据。
- AC-0003：TICK-VALID，re_verified。首页预热页内跳转序（search/detail 套件调用序断言）、`data-spm-act-id` 兜底与 JSONP 解析、等待后风控复检探针熔断、cart-add/cs-send 确认门禁（套件零副作用）成立；cs-send 面板锚定残余为范围级行为缺陷另见 f0013，不否定本条 AC 字面。
- AC-0004：TICK-VALID，re_verified。冷启动最多重试 1 次边界（套件 attempts 上限）、`-1.00` 过滤与高清图、cs-open 新窗 passport 探针熔断、cart-add/cs-send 确认门禁均成立。
- AC-0005：TICK-VALID，trust_prior。`progress.md:34` 脱敏记录已补全三站 status/search/detail 只读 `ok:true`（R1 缺失的 detail 提取已覆盖），生产代码 grep 无 `173` 硬编码（reviewer 复核）；173 环境实跑本身无法独立重验，依赖该记录。

coverage = 4/5

verdict: FAIL

## Round 3 (2026-12-13T20:57:50+08:00)

reviewed_scope: 3b96b08062dcc8e3

## Findings

### t0382_code_f0017 - cs-send 经 cs-open 重锚到页内面板子case被 wangwang URL 检查误拒（f0013 残余子case）

- 严重度：important
- 锚点：行为缺陷；spec 范围 taobao `cs-send`，且代码自身将 in-page panel 定为 `cs-open` 接受结果（`src/backend/cbrowser/agent_executor/sites/taobao.py:414-417`）
- 位置：`src/backend/cbrowser/agent_executor/sites/taobao.py:504-518`
- 问题：面板锚定主路径已修复（探针 A/B/C 见结论），但重锚子case仍坏：当前页为 item111 且面板存在、「联系客服」点击只开页内面板不产生新窗口时，`_cs_open` 已页内导航到 item222 并以 `via:in_page_panel` 返回成功，随后 `_cs_send` 的兜底分支对当前页 URL 做 `wangwang` 检查（当前页是 item222 详情页，必然不含 wangwang）抛 `target_not_found`，零 input（探针 D）。同一终态下「本就在 item222 面板页」发送成功（探针 B）、「重锚开新 wangwang 窗」发送成功（探针 A），唯「重锚到页内面板」失败，且报错称客服窗未找到、与刚成功的 `cs-open` 自相矛盾。失败方向是拒绝发送（无误投），但页内面板配置下 `cs-send` 功能不可达。
- 建议：捕获 `_cs_open` 回执；`via==in_page_panel` 时复验当前页锚定（URL `id` 等于 `item_id` 或面板文本含 `seller_id`）后在当前 target 继续发送，仅 `via==new_target` 才走 wangwang URL 兜底认领；补探针：错商品面板页 + 点击不开新窗 → 重锚后发送且重锚前零 input。

### t0382_code_f0018 - cs-open wangwang 校验为整 URL 子串且领养先于校验（f0015 残余，minor）

- 严重度：minor
- 锚点：行为缺陷（开窗误报残余）；spec 范围 taobao `cs-open`（捕获客服窗口）
- 位置：`src/backend/cbrowser/agent_executor/sites/taobao.py:433-443`
- 问题：普通 promo 新窗已正确拒绝（探针 G：`verification_failed`），但校验是整 URL 子串 `"wangwang" not in new_url` 而非 host 校验：新窗为 `https://www.taobao.com/activity/promo?to=wangwang` 时仍返回 `opened:true, via:new_target`。另 `session.adopt` 与 `ctx.target_id` 赋值（436-437）发生在 wangwang 校验（438）之前，普通 promo 被拒时当前 target 已切到 promo 窗（探针 G：`ctx.target_id=t-cs`），与同函数内 login 校验前置于领养（434-435）的口径不一致。后续 `cs-send` 有锚定复检兜底，故仅为开窗回执与状态残余。
- 建议：先以 `urlsplit(new_url).hostname` 含 `wangwang` 校验（login 与 host 两项均校验通过后才 `adopt`），子串校验收紧到 host。

### t0382_code_f0019 - cs-read iframe 回退控件排除表不全：combobox 与非消息静态文本仍作消息（f0016 残余，minor）

- 严重度：minor
- 锚点：行为缺陷（错答案残余）；spec 范围 taobao `cs-read`（支持子 iframe 帧隔离）
- 位置：`src/backend/cbrowser/agent_executor/sites/taobao.py:389-403`
- 问题：R2 原探针已修好（探针 H：button「发送按钮」与 textbox「请输入消息」被滤除，仅回「买家消息你好」），但排除表仅含 role `{button,textbox,searchbox,link}` 与 4 个精确名称。扩展探针（同子帧加 combobox「发送给商家」、static「客服中心标题」）回执为 `['客服中心标题', '买家消息你好', '发送给商家']`：可编辑控件 role 未覆盖，非消息静态标签同样穿透。只读命令输出噪声，调用方无法区分真消息与界面文本。
- 建议：扩充控件 role 排除（`combobox`/`slider`/`spinbutton`/`menuitem` 等），或改为仅收消息承载类 role 的白名单，并保留 R2 三节点回归探针。

## 结论

- 前轮 finding 复核（以 diff 与本轮独立探针为准，不采信处置表自称）：
    - f0013：修不彻底。主路径已消除：探针 A（item111 面板页以 item_id=222 发送）先页内重锚 `id=222`、后 input 并 `sent:true`，不再向 111 面板发送；探针 B（item222 面板页）原地发送且无导航赋值；探针 C（双 wangwang 窗同匹配 222）抛 `target_not_found` 且零 input；探针 E1（仅 seller_id 且面板文本含 seller）原地发送。残余：重锚开页内面板子case见 f0017。
    - f0014：已消除。`xianyu.py:138` 登录 cookie 标记仅剩 `unb=`/`tracknick=`；探针 F：仅 `_m_h5_tk=visitor-token` 且正文为非空外壳文本、无正向 DOM 时 `logged_in:false`，`unb=` 与正向 DOM 对照组仍 `true`。
    - f0015：修不彻底（minor 残余）。普通 promo 新窗已拒（探针 G 抛 `verification_failed`）；整 URL 子串校验与领养先于校验残余见 f0018。
    - f0016：R2 原探针已消除，minor 残余见 f0019。探针 H 原三节点仅回真消息；扩展节点下 combobox 与非消息静态文本仍穿透。
    - f0001–f0012：维持 Round 2 复核结论，本轮无回归证据变化。审查者独立重跑 `tests/unit/test_t0382_domestic_ecommerce_sites.py` 31 passed，连同 `tests/unit/test_t0380_site_framework.py` 共 58 passed；R2 四探针（面板错商品/访客 token/promo 新窗/iframe 控件标签）已按上逐一重跑，结论如上。
- 本轮新发现：3 条（important 1、minor 2；f0017 为 f0013 残余子case，f0018 为 f0015 残余，f0019 为 f0016 残余）。
- 未进表的提示：文件行数 taobao 552、xianyu 520、jd 445 超 400 拆分建议阈值（未达 800），runtime 1093 为基线已超 800、本 task 净增有限，仅列路径与行数不进 finding 表；圈复杂度手算 taobao `_cs_send` 约 11，超 10 提示阈值未达 15，不进 finding 表。`cs-send` 仅 seller_id 的面板分支（`taobao.py:494-503`）在处理器层可用，但 CLI schema 要求 `item_id` 必填（`taobao.py:550`），该分支经 CLI 不可达，属既有契约不一致观察，非本轮 finding。
- 总体判断：存在未解决 important（f0017），FAIL；AC-0001 至 AC-0005 打勾在本 code 轴均成立，但不抵充该残余 important。
- 系统性 follow-up：无（已只读核对任务清单，taobao/wangwang/电商/客服关键词仅命中 t0382 本身；本轮问题均为本 task 适配器内缺陷，无等价 tid）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。三站注册 `domestic_direct` 与动作集、schema 自省与 profile 门禁由套件断言通过（t0382 31 passed，连同 t0380 共 58 passed）。
- AC-0002：TICK-VALID，re_verified。闲鱼 MTOP 优先/DOM 回退、im-send 确认门禁与尾行复检、publish 9 张上限与双确认门禁均有套件证据；status 访客 token 已由探针 F 复验排除。
- AC-0003：TICK-VALID，re_verified。首页预热页内跳转序、`data-spm-act-id` 兜底与 JSONP 解析、等待后风控复检、cart-add/cs-send 确认门禁均成立；f0017 为范围级页内面板重锚子case缺陷另见上，不否定本条 AC 字面（与 Round 2 对 f0013 的口径一致）。
- AC-0004：TICK-VALID，re_verified。冷启动最多重试 1 次、`-1.00` 过滤与高清图、cs-open 新窗 passport 探针熔断、cart-add/cs-send 确认门禁均由套件覆盖。
- AC-0005：TICK-VALID，trust_prior。`progress.md:34` 脱敏记录含三站 status/search/detail 只读 `ok:true`，生产代码 grep 无 `173` 硬编码（reviewer 本轮复核）；173 环境实跑本身无法独立重验，依赖该记录。

coverage = 4/5

verdict: FAIL

## Round 4 (2026-12-13T21:04:02+08:00)

reviewed_scope: cee8d0431d68e03d

## Findings

### t0382_code_f0020 - cs-read iframe 回退靠硬编码名称表过滤静态 chrome，未见过的界面文本仍作消息（f0019 残余，minor）

- 严重度：minor
- 锚点：行为缺陷（错答案残余）；spec 范围 taobao `cs-read`（支持子 iframe 帧隔离）
- 位置：`src/backend/cbrowser/agent_executor/sites/taobao.py:389-407`
- 问题：R3 原探针已修好（探针 H：combobox「发送给商家」、static「客服中心标题」被滤除，仅回「买家消息你好」，主帧 f0 节点亦排除），但过滤靠 message-role 白名单（`static/generic/paragraph/listitem/log` 本身即覆盖几乎全部文本节点）加精确名称表 `{发送, 发送按钮, 请输入消息, 请输入内容, 客服中心标题, 发送给商家}`，其中后两项正是 R3 探针用过的字符串。扩展探针（同子帧加未见过的 static「在线客服咨询」、generic「消息设置与通知」、paragraph 真消息「商家回复你好」）回执为 `['买家消息你好', '在线客服咨询', '消息设置与通知', '商家回复你好']`：不在名表内的静态界面文本仍穿透为消息。只读命令输出噪声，调用方无法区分真消息与界面文本；名表对真实客服 iframe 的其他标题/设置文案必然漏过。
- 建议：优先在子帧内按消息容器作用域读取（帧内 evaluate 按消息气泡选择器取文本）；snapshot 回退仅在无法按容器读取时使用，并对回退来源在回执中标注，不得以硬编码探针名称充当通用过滤。

### t0382_code_f0021 - wangwang 校验仍为子串口径：cs-open 放行后缀伪造 hostname，cs-send 整 URL 子串领养 promo 窗（f0018 残余，minor）

- 严重度：minor
- 锚点：行为缺陷（开窗/领养误认残余）；spec 范围 taobao `cs-open`/`cs-send`（捕获/锚定客服窗口）
- 位置：`src/backend/cbrowser/agent_executor/sites/taobao.py:443`、`src/backend/cbrowser/agent_executor/sites/taobao.py:453-460`
- 问题：R3 G-variant 主体已修（`?to=wangwang` promo 新窗拒绝且领养后置于校验后，见结论探针 G），但两处子串口径仍在：cs-open 以 `"wangwang" not in hostname` 校验，探针新窗 `https://wangwang.taobao.com.evil.example/chat` 仍返回 `opened:true, via:new_target` 并领养；cs-send 的 `_wangwang_matches` 对整 URL 做子串匹配，探针已有 promo 窗 `https://www.taobao.com/activity/promo?to=wangwang&itemId=222` 时以 `item_id=222` 发送直接领养该 promo 窗、输入并返回 `sent:true, verified:true`（与 cs-open 已收紧到 host 的口径不一致）。触发需构造型 URL 且目标页恰有唯一 textbox+发送控件才实际误投，故 minor；但口径不统一使「cs-open 已收紧」不能外推到 cs-send 领养路径。
- 建议：两处统一 hostname 精确/后缀白名单（如 `wangwang.taobao.com`、天猫对应 host 或以 `wangwang.` 为首个 label 且后缀为 taobao/tmall 域名）；`_wangwang_matches` 改以 hostname 双条件加 query 参数解析（`itemId`/`sellerId`）匹配，删除整 URL 子串判断。

## 结论

- 前轮 finding 复核（以 diff 与本轮独立探针为准，不采信处置表自称）：
    - f0017：已消除。探针 D（当前页 item111 且面板存在、`cs_no_new_target=True`、以 item_id=222 发送）：页内重锚 `location.href` 到 `id=222` 后在当前页输入发送，`sent:true`、targets 仍 1 个无新窗、input 严格在重锚之后；变体 D2（点击后面板消失）抛 `verification_failed` 且零 input。回归探针 A（重锚开 wangwang 新窗→新目标路径发送成功）、B（本就在 item222 面板页→原地发送且零导航赋值）、C（双 wangwang 窗同匹配 222→`target_not_found` 且零 input）均维持通过。
    - f0018：主体已消除。探针 G：新窗 `promo?to=wangwang` 抛 `verification_failed`、`ctx.target_id` 仍 `t-1`、无 adopt 调用；普通 promo 同拒；login 新窗 `RiskBlockedError/login_wall` 且未领养；合法 `wangwang.taobao.com/chat?itemId=...` 正常 `opened:true` 并领养。子串口径残余（后缀伪造 host、cs-send 匹配）见 f0021。
    - f0019：R3 原探针已消除，minor 残余见 f0020。探针 H 扩展（含 combobox「发送给商家」、static「客服中心标题」、主帧 f0 节点）仅回 `['买家消息你好']`；未见过的 chrome 名称残余见 f0020。
    - f0014、f0015：维持 Round 3 已消除结论（f0015 主体由本轮 cs-open host 校验覆盖，残余后缀口径并入 f0021）。
    - f0001–f0013：维持既有复核结论，本轮无回归证据变化。审查者独立重跑 `tests/unit/test_t0382_domestic_ecommerce_sites.py`（32 passed）连同 `tests/unit/test_t0380_site_framework.py` 共 59 passed；本轮以独立 FakeSession 探针重跑 D/G/H 及变体（D2/G-login/G-legit/H-unseen）与回归 A/B/C，并新增探针 P（cs-send promo 子串领养），结论如上。
- 本轮新发现：2 条（minor 2；f0020 为 f0019 残余，f0021 为 f0018 残余）。
- 未进表的提示：文件行数 taobao 569、xianyu 520、jd 445 超 400 拆分建议阈值（未达 800），runtime 1093 为基线已超 800、本 task 净增有限，测试文件 855 超 600 建议阈值，仅列路径与行数不进 finding 表；圈复杂度手算 taobao `_cs_send` 约 12（≥10 提示阈值、未达 15），不进 finding 表。生产代码三适配器 grep 无 `173` 硬编码（本轮复核）。
- 总体判断：R3 唯一 important（f0017）已消除，本轮仅剩 2 条 minor，无未解决 critical/important，AC 打勾本轮均成立，PASS。
- 系统性 follow-up：无（已只读核对任务清单，taobao/wangwang/电商/客服关键词仅命中 t0382 本身；本轮问题均为本 task 适配器内缺陷，无等价 tid）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。三站注册 `domestic_direct` 与动作集、schema 自省与 profile 门禁由套件断言通过（t0382 32 passed，连同 t0380 共 59 passed），数值参数 coercion 修复在套件内。
- AC-0002：TICK-VALID，re_verified。闲鱼 MTOP 优先/DOM 回退、im-send 确认门禁与尾行复检、publish 9 张上限与双确认门禁、status 访客 token 排除均有套件证据（本轮重跑通过）。
- AC-0003：TICK-VALID，re_verified。首页预热页内跳转序、`data-spm-act-id` 兜底与 JSONP 解析、等待后风控复检、cart-add/cs-send 确认门禁均成立；本轮探针 D 证实 cs-send 页内面板重锚路径已可达（重锚后复验锚定再发送），f0020/f0021 为范围级残余 minor，不否定本条 AC 字面。
- AC-0004：TICK-VALID，re_verified。冷启动最多重试 1 次、`-1.00` 过滤与高清图、cs-open 新窗 passport 与确认门禁均由套件覆盖（本轮重跑通过）。
- AC-0005：TICK-VALID，trust_prior。`progress.md:34` 脱敏记录含三站 status/search/detail 只读 `ok:true`，生产代码 grep 无 `173` 硬编码（reviewer 本轮复核）；173 环境实跑本身无法独立重验，依赖该记录。

coverage = 4/5

verdict: PASS

## Round 5 (2026-12-13T21:11:18+08:00)

reviewed_scope: aa0d21227ee6d6e8

## Findings

### t0382_code_f0022 - wangwang 子串口径残余：cs-send 以 item/seller 子串匹配、cs-read 整 URL 子串领养（f0021 残余，minor）

- 严重度：minor
- 锚点：行为缺陷（锚定/领养残余）；spec 范围 taobao `cs-send`/`cs-read`（指定商品/店铺客服会话）
- 位置：`src/backend/cbrowser/agent_executor/sites/taobao.py:459-466`、`src/backend/cbrowser/agent_executor/sites/taobao.py:375`
- 问题：host 精确门禁已落地（`_wangwang_matches` 先过 `_is_wangwang_host`，cs-open adopt 前校验），但匹配仍含两处子串：其一 `_wangwang_matches` 以 `item_id in url`/`seller_id in url` 做整 URL 子串锚定，独立探针：仅有合法 host 窗 `wangwang.taobao.com/chat?itemId=1222` 时以 `item_id=222` 发送，直接领养该窗（adopts=`t-wrong`）输入并返回 `sent:true`；其二 `cs-read` 仍以 `adopt_by_url_contains("wangwang")` 取 targets 序首个整 URL 子串匹配窗，探针：promo 窗 `www.taobao.com/activity/promo?to=wangwang` 在合法 wangwang 窗之前时被领养为读取源（adopts=`t-promo`）。触发均需构造型 URL/子串碰撞且（cs-send）正确窗缺席，故 minor；但与 JD `_jdcs_pid_matches` 的 `parse_qs` 等值口径（`jd.py:389-395`）不一致，R4 对 `_wangwang_matches` 的 query 解析建议未落地。
- 建议：`_wangwang_matches` 改 query 参数等值匹配（`parse_qs` 取 `itemId`/`item_id`/`id`/`sellerId` 等值比对，参照 JD pid 口径）；`cs-read` 改以 `_is_wangwang_host` 谓词领养（host 精确窗首个或唯一），删除整 URL 子串领养。

## 结论

- 前轮 finding 复核（以 diff 与本轮独立探针为准，不采信处置表自称）：
    - f0021：主体已消除。cs-open 三探针：新窗 `promo?to=wangwang`、`wangwang.taobao.com.evil.example/chat`、`wangwang.taobao.com@evil.example/chat` 均抛 `verification_failed`、`ctx.target_id` 仍 `t-1`、零 adopt（校验在 adopt 前，`taobao.py:440-450`）；合法 `wangwang.taobao.com` 与 `wangwang.tmall.com` 新窗正常 `opened:true` 并领养；cs-send 两探针：已有 promo 窗（`promo?to=wangwang&itemId=222`）/ evil 子域窗在前时均未领养（adopts 无 `t-promo`/`t-evil`），改经开窗领养合法新 wangwang 窗后发送成功。残余 item/seller 子串与 cs-read 子串领养见 f0022。
    - f0020：仍存在，维持 minor（认同原级，不升 important）。本轮探针重现：子帧未见过的 static「在线客服咨询」、generic「消息设置与通知」仍穿透为消息（回执含两条 chrome 与两条真消息），R3 探针字符串（「客服中心标题」「发送给商家」）在黑名单内。理由：仅 cs-read snapshot 回退路径的只读输出噪声，主路径容器作用域读取（`taobao.py:387-388`）不受影响，无写入/误投面；回退信号本身无法区分静态 chrome 与真消息，属 snapshot 信号局限。但黑名单含探针原样字符串一事维护性上仍属硬编码补丁，保留 minor 记录待处置表处置（已修/遗留/撤回由实施方填写）。
    - f0017：维持 Round 4 已消除结论；本轮套件 `test_taobao_cs_send_panel_reanchor_in_page` 与 `test_taobao_cs_send_panel_wrong_item_reanchors` 通过（回归 A/B/D），无回归证据变化。
    - f0001–f0019：维持既有复核结论。审查者独立重跑 `tests/unit/test_t0382_domestic_ecommerce_sites.py` 36 passed，连同 `tests/unit/test_t0380_site_framework.py` 共 63 passed；本轮以独立 FakeSession 探针重跑 R4 G/P 变体（promo query、evil 子域、userinfo、promo/evil 窗领养）与 legit 双域开窗、f0020 未见 chrome、cs-read promo 领养、item 子串领养，结论如上。
- 本轮新发现：1 条（minor 1；f0022 为 f0021 残余子口径，含 cs-read 同类领养）。
- 未进表的提示：文件行数 taobao 575、xianyu 520、jd 445 超 400 拆分建议阈值（未达 800），runtime 1093 为基线已超 800、本 task 净增有限，测试文件 948 超 600 建议阈值，仅列路径与行数不进 finding 表；圈复杂度手算 taobao `_cs_send` 约 12（≥10 提示阈值、未达 15），不进 finding 表。`cs-open` 登录墙子串检查（`taobao.py:438`）为 fail-closed 方向（误命中即熔断），不另立 finding。生产代码三适配器 grep 无 `173` 硬编码（本轮复核）。evil-host 无套件用例一事属 test 轴，本轮 code 轴以独立探针覆盖，不重复出 finding。
- 总体判断：f0021 主体已消除，R4 的 PASS 状态维持；仅剩 minor（f0020 设计局限保留、f0022 子串残余），无未解决 critical/important，AC 打勾本轮均成立，PASS。
- 系统性 follow-up：无（已只读核对任务清单，taobao/wangwang/电商/客服关键词仅命中 t0382 本身；本轮问题均为本 task 适配器内缺陷，无等价 tid）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。三站注册 `domestic_direct` 与动作集、schema 自省与 profile 门禁由套件断言通过（t0382 36 passed，连同 t0380 共 63 passed）。
- AC-0002：TICK-VALID，re_verified。闲鱼 MTOP 优先/DOM 回退、im-send 确认门禁与尾行复检、publish 9 张上限与双确认门禁、status 访客 token 排除均有套件证据（本轮重跑通过）。
- AC-0003：TICK-VALID，re_verified。首页预热页内跳转序、`data-spm-act-id` 兜底与 JSONP 解析、等待后风控复检、cart-add/cs-send 确认门禁均成立；本轮 G/P 探针证实 cs-open host 精确校验与 cs-send promo/evil 窗拒领养，f0022 为范围级残余 minor，不否定本条 AC 字面。
- AC-0004：TICK-VALID，re_verified。冷启动最多重试 1 次、`-1.00` 过滤与高清图、cs-open 新窗 passport 与确认门禁均由套件覆盖（本轮重跑通过）。
- AC-0005：TICK-VALID，trust_prior。`progress.md:34` 脱敏记录含三站 status/search/detail 只读 `ok:true`，生产代码 grep 无 `173` 硬编码（reviewer 本轮复核）；173 环境实跑本身无法独立重验，依赖该记录。

coverage = 4/5

verdict: PASS

## Round 6 (2026-12-13T21:19:24+08:00)

reviewed_scope: 89df5068081b1c81

## Findings

### t0382_code_f0023 - wangwang 锚定按任意查询参数值等值（不限参数名），跨参数碰撞仍可误锚（f0022 残余，minor）

- 严重度：minor
- 锚点：行为缺陷（锚定残余）；spec 范围 taobao `cs-send`（指定商品/店铺客服会话）
- 位置：`src/backend/cbrowser/agent_executor/sites/taobao.py:459-479`
- 问题：R5 的 itemId=1222 子串窗已拒（见结论探针），但 `_wangwang_matches` 把全部查询参数值（及路径段）混成一个值集合后比对，不限参数名：独立探针单元层 `chat?sellerId=222` 对 item_id=222、以及 `chat?itemId=111&note=222` 对 item_id=222 均返回 True；端到端 cs-send 探针中仅有 `wangwang.taobao.com/chat?itemId=111&note=222` 窗时以 item_id=222 发送，直接领养该窗（adopts=`t-cross`）输入并返回 `sent:true`。与 JD `_jdcs_pid_matches` 按参数名取 `pid` 值（`jd.py:394-395`）口径仍不一致。触发需合法 wangwang host 窗口的 URL 在非锚定参数上携带锚定值（构造型 URL 或数值碰撞），且锚定值本身已精确等值而非子串，故 minor。
- 建议：按参数名分组等值比对（item 锚定取 `itemId`/`item_id`/`id` 等值，seller 锚定取 `sellerId`/`seller_id` 等值，路径段保留为补充），参照 JD pid 口径；补探针：`note=222`/`sellerId=222` 窗以 item_id=222 发送不领养。

### t0382_code_f0024 - jd cs-open/cs-send 客服窗校验仍为整 URL 子串 host 口径，后缀伪造/查询串伪造 host 可冒充 jdcs 窗（minor）

- 严重度：minor
- 锚点：行为缺陷（开窗/领养误认残余）；spec 范围 jd `cs-open`/`cs-send`（捕获/锚定客服窗口）
- 位置：`src/backend/cbrowser/agent_executor/sites/jd.py:379`、`src/backend/cbrowser/agent_executor/sites/jd.py:389-395`
- 问题：淘宝侧已收紧为 hostname 精确白名单（`wangwang.taobao.com`/`.tmall.com`，`taobao.py:454-456`），京东侧两处仍为子串：`_jdcs_pid_matches` 以 `"jdcs.jd.com" not in url` 判 host，`_cs_open` 新窗以同款子串校验。独立探针单元层：`jdcs.jd.com.evil.example/index.action?pid=222`、`evil.example/?x=jdcs.jd.com&pid=222`、`jdcs.jd.com@evil.example/index.action?pid=222` 三者对 sku=222 均返回 True；端到端 cs-send 探针仅有 evil 后缀 host 窗（pid=222）时直接领养该窗（adopts=`t-evil`）、输入并返回 `sent:true, verified:true`，未走详情页重锚。触发需预置构造型标签页且页面恰有唯一 textbox+发送控件才实际误投，与 taobao f0021 原判级一致，故 minor；但与淘宝 host 精确口径不一致，「host 已收紧」不能外推到 JD。
- 建议：两处统一 hostname 精确校验（`urlsplit(url).hostname == "jdcs.jd.com"`），cs-open 同口径在领养前校验；补探针：evil 后缀/userinfo/query 伪造 host 新窗与既有窗均不领养。

## 结论

- 前轮 finding 复核（以 diff 与本轮独立探针为准，不采信处置表自称）：
    - f0022：已消除（主体）。`_wangwang_matches` 改 host 精确门禁加查询值/路径段等值（`taobao.py:454-479`），`cs-read` 改 `adopt_by_url_matching(_is_wangwang_host)` 唯一 host 领养（`taobao.py:375`）。本轮独立探针：单元层 itemId=2220 对 222 为 False、路径段 `/1222` 为 False、fragment `#222` 为 False、tmall host 为 True；cs-send 仅 1222 窗 / promo 窗在前加 1222 窗 / evil 后缀 host 窗在场时均未领养错误窗（adopts 无 `t-1222`/`t-promo`/`t-evil`），改经详情页重锚领养合法新 wangwang 窗后发送；cs-read promo 窗在前时领养合法 wangwang 窗读取真消息，promo-only（无面板）抛 `target_not_found`，双 wangwang 窗歧义时 fail-closed 抛 `target_not_found`。跨参数值碰撞残余见 f0023。
    - f0020：仍存在，维持 minor，认同可作 follow-up 遗留而不阻塞本轮（reviewer 判级见下）。本轮探针重现：子帧未见过的 static「在线客服咨询」、generic「消息设置与通知」仍穿透为消息（回执含两条 chrome 与两条真消息）。维持 minor 理由：仅 cs-read snapshot 回退路径（顶层容器读取为空时）的只读输出噪声，主路径容器作用域读取（`taobao.py:387-388`，`[class*="message"]` 类选择器）不受影响，无写入/误投面；snapshot 节点本身不带消息容器归属信号，彻底修需子帧内按消息容器 evaluate 取文本，属能力增强而非本轮回归。但黑名单含 R3 探针原样字符串（「客服中心标题」「发送给商家」，`taobao.py:397`）一事维护性上仍属硬编码补丁，须在 follow-up 中一并去除，建议标题「taobao cs-read 子帧消息按容器作用域读取」（slug 建议 `taobao_cs_read_frame_messages`），由实施方建 tid 后在处置表登记遗留。
    - f0021：维持 Round 5 已消除结论。本轮 cs-open 三探针（promo query `to=wangwang`、evil 后缀 host、userinfo host）均抛 `verification_failed`、零 adopt、`ctx.target_id` 仍 `t-1`；合法 taobao/tmall 双域新窗正常 `opened:true` 并领养（`taobao.py:438-451`）。
    - f0017 及 f0001–f0019：维持既有已消除结论，本轮无回归。审查者独立重跑 `tests/unit/test_t0382_domestic_ecommerce_sites.py` 连同 `tests/unit/test_t0380_site_framework.py` 共 67 passed（含本轮新增 `test_wangwang_anchor_exact_values`、`test_taobao_cs_send_similar_item_window_not_adopted`、panel 重锚/复检失败、promo 窗不领养、cs-open 非 wangwang 新窗拒绝等用例）；R5 四探针（promo query、evil 子域、itemId=1222 vs 222、cs-read promo-first）已按上逐一重跑，结论如上。
- 本轮新发现：2 条（minor 2；f0023 为 f0022 的跨参数名残余，f0024 为 JD 侧同类 host 子串口径，与 taobao f0021 同型）。
- 未进表的提示：文件行数 taobao 588、xianyu 520、jd 445 超 400 拆分建议阈值（未达 800），runtime 1093 为基线已超 800、本 task 净增有限，测试文件 1021 超 600 建议阈值，仅列路径与行数不进 finding 表；圈复杂度手算 taobao `_cs_send` 约 12（≥10 提示阈值、未达 15），不进 finding 表。`runtime.py:803` `adopt_by_url_contains` 经五轮收紧后在 `src/` 内已零调用（保留与否由基线维护决定），仅作死代码观察。login/passport 子串检测（`taobao.py:438`、`jd.py:288,374`）为 fail-closed 方向（误命中即熔断），不另立 finding。生产代码三适配器 grep 无 `173` 硬编码（本轮复核）。
- 总体判断：f0022 已消除，无未解决 critical/important；仅剩 minor（f0020 建议 follow-up 遗留、f0023、f0024），AC 打勾本轮均成立，PASS。
- 系统性 follow-up：建议 1 个 tid 承接 f0020（标题/slug 见上）；f0023、f0024 可同批小修或随该 tid 处理，由实施方处置表登记。已只读核对任务清单（taobao/wangwang/电商/客服关键词仅命中 t0382 本身），无等价现成 tid。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。三站注册 `domestic_direct` 与动作集、schema 自省与 profile 门禁由套件断言通过（t0382+t0380 共 67 passed，本轮重跑）。
- AC-0002：TICK-VALID，re_verified。闲鱼 MTOP 优先/DOM 回退、im-send 确认门禁与尾行复检、publish 9 张上限与双确认门禁、status 访客 token 排除均有套件证据（本轮重跑通过）。
- AC-0003：TICK-VALID，re_verified。首页预热页内跳转序、`data-spm-act-id` 兜底与 JSONP 解析、等待后风控复检、cart-add/cs-send 确认门禁均成立；本轮探针证实 cs-send 对 1222/promo/evil 窗均不误领养、cs-open host 精确校验、cs-read promo-first 领养合法窗，f0020/f0023/f0024 为范围级残余 minor，不否定本条 AC 字面。
- AC-0004：TICK-VALID，re_verified。冷启动最多重试 1 次、`-1.00` 过滤与高清图、cs-open 新窗 passport 与确认门禁均由套件覆盖（本轮重跑通过）；f0024 为 JD host 子串残余 minor，不否定本条 AC 字面（与 Round 2 对 f0013 的口径一致）。
- AC-0005：TICK-VALID，trust_prior。`progress.md:34` 脱敏记录含三站 status/search/detail 只读 `ok:true`，生产代码 grep 无 `173` 硬编码（reviewer 本轮复核）；173 环境实跑本身无法独立重验，依赖该记录。

coverage = 4/5

verdict: PASS

## Round 7 (2026-12-13T21:31:00+08:00)

reviewed_scope: ad9c0ff63d298736

## Findings

本轮无新 finding。

## 结论

- 前轮 finding 复核（以 diff 与本轮独立探针为准，不采信处置表自称）：
    - f0023：已消除。`_wangwang_matches` 改按参数名分组等值（item 锚取 `itemId`/`item_id`/`item`/`id`，seller 锚取 `sellerId`/`seller_id`/`seller`/`sellerNick`，`src/backend/cbrowser/agent_executor/sites/taobao.py:459-489`），host 仍为精确白名单。本轮独立探针单元层：`chat?itemId=111&note=222` 对 item_id=222、`sellerId=222` 对 item_id=222、`itemId=222` 对 seller_id=222、fragment `#itemId=222`、userinfo 伪造 host（`wangwang.taobao.com@evil.example`）均为 False；`itemId=222`、`id=222`、`sellerId` 对 seller 锚、tmall host 均为 True。端到端探针：仅有 `itemId=111&note=222` 窗时以 item_id=222 发送，未领养该窗（adopts 无 `t-note`），经详情页重锚领养合法新 wangwang 窗后 `sent:true`。路径段精确等值补充按 R6 建议保留（`taobao.py:472`，`/222/chat` 为 True、`1222` 子串为 False），不另立 finding。
    - f0024：已消除。`_host_of` 以 `urlsplit(url).hostname` 精确比对（`src/backend/cbrowser/agent_executor/sites/jd.py:286-287`），passport 检查（`jd.py:290-312`、`jd.py:378-387`）与 `_jdcs_pid_matches`（`jd.py:393-399`）均改 host 精确相等加 `pid` 参数等值。本轮独立探针单元层：`jdcs.jd.com.evil.example?pid=222`、query 伪造（`evil.example/?x=jdcs.jd.com&pid=222`）、userinfo 伪造（`jdcs.jd.com@evil.example`）对 sku=222 均为 False，合法 jdcs（含大写 host）为 True，`pid=2220` 与 `pid=111&note=222` 均为 False。端到端探针：仅有 evil 后缀/query/userinfo 窗时 cs-send 均未领养错误窗（adopts 无 `t-evil`），经点击重锚领养合法 jdcs 窗后发送成功；cs-open 新窗变体——passport 精确 host 抛 `RiskBlockedError/login_wall` 且零 adopt、`ctx.target_id` 仍详情页，promo query/userinfo/后缀伪造 passport 均抛 `verification_failed`（非 jdcs 窗，正确区分于真 passport 熔断）且零 adopt，jdcs 后缀伪造窗同拒，合法 jdcs 新窗正常 `opened:true` 并领养。
    - f0020：仍存在，维持 minor，按既定决策作 follow-up 遗留不阻塞本轮。本轮探针重现：子帧未见过的 static「在线客服咨询」、generic「消息设置与通知」仍与两条真消息一并返回（button「发送按钮」被滤除）。仅 cs-read snapshot 回退路径的只读输出噪声，主路径容器作用域读取不受影响；彻底修需子帧内按消息容器 evaluate 取文本并去除黑名单硬编码探针名称，沿 R6 建议建 tid（标题「taobao cs-read 子帧消息按容器作用域读取」，slug `taobao_cs_read_frame_messages`）承接，实施方在处置表登记遗留。
    - f0001–f0022：维持 Round 6 已消除结论，本轮无回归。审查者独立重跑 `tests/unit/test_t0382_domestic_ecommerce_sites.py` 连同 `tests/unit/test_t0380_site_framework.py` 共 69 passed；本轮以独立 FakeSession 探针重跑 R6 全部探针（note=222 窗、evil jdcs 后缀窗 cs-send 领养、promo/userinfo passport 变体）并扩展 seller 交叉锚与 jdcs query/userinfo 变体，结论如上。
- 本轮新发现：0 条
- 未进表的提示：文件行数 taobao 598、xianyu 520、jd 449 超 400 拆分建议阈值（未达 800），runtime 1093 为基线已超 800、本 task 净增有限，测试文件 1072 超 600 建议阈值，仅列路径与行数不进 finding 表；圈复杂度手算 taobao `_cs_send` 约 12（≥10 提示阈值、未达 15），不进 finding 表。生产代码三适配器 grep 无 `173` 硬编码（本轮复核）。
- 总体判断：f0023、f0024 已消除，无未解决 critical/important；仅剩 f0020 minor 按既定决策 follow-up 遗留，AC 打勾本轮均成立，PASS。
- 系统性 follow-up：建议 1 个 tid 承接 f0020（标题/slug 见上）；f0023、f0024 本轮已修闭环，无需 follow-up。已只读核对任务清单（客服/cs-read 关键词无等价现成 tid）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。三站注册 `domestic_direct` 与动作集、schema 自省与 profile 门禁由套件断言通过（t0382+t0380 共 69 passed，本轮重跑）。
- AC-0002：TICK-VALID，re_verified。闲鱼 MTOP 优先/DOM 回退、im-send 确认门禁与尾行复检、publish 9 张上限与双确认门禁、status 访客 token 排除均有套件证据（本轮重跑通过）。
- AC-0003：TICK-VALID，re_verified。首页预热页内跳转序、`data-spm-act-id` 兜底与 JSONP 解析、等待后风控复检、cart-add/cs-send 确认门禁均成立；本轮探针证实 wangwang 锚定已按参数名分组等值（`note=222`/`sellerId=222` 窗均不误领养、合法窗正常发送），f0020 为 cs-read 回退范围级残余 minor，不否定本条 AC 字面。
- AC-0004：TICK-VALID，re_verified。冷启动最多重试 1 次、`-1.00` 过滤与高清图、cs-open 新窗 passport 精确 host 熔断与 promo/userinfo 伪造变体拒绝、cart-add/cs-send 确认门禁均由套件与本轮探针覆盖（本轮重跑通过）。
- AC-0005：TICK-VALID，trust_prior。`progress.md:34` 脱敏记录含三站 status/search/detail 只读 `ok:true`，生产代码 grep 无 `173` 硬编码（reviewer 本轮复核）；173 环境实跑本身无法独立重验，依赖该记录。

coverage = 4/5

verdict: PASS
