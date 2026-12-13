# Task review t0382（reviewer_focus: 测试）

- task：`t0382_domestic_ecommerce_sites_cli`
- spec：`docs/tasks/t0382_domestic_ecommerce_sites_cli/task.md`
- diff_anchor：`4ca548133fa3eb6b0ca918b46420a0ae092dfa6c`
- target：`git diff 4ca548133fa3eb6b0ca918b46420a0ae092dfa6c`
- round：1
- reviewed_at：2026-12-13T20:36:42+08:00

reviewed_scope: 1dbd744ed6bce8dc

## Findings

### t0382_test_f0001 - AC-0001 schema 断言与 adapter 自指相等，三站子命令清单完整性无独立证据

- 严重度：important
- 锚点：AC-0001（三站所有子命令均支持 `site schema` 自省并强制 `--profile`）
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:236-247`；生产 `src/backend/cbrowser/agent_executor/sites/cli.py:369-382`
- 问题：schema 测试只跑 taobao，且断言 payload 动作集等于 `TAOBAO_ADAPTER.actions` 本身（自指相等）。删除 taobao 任一动作（如 `rates`）或 jd/xianyu 任一动作，全部测试仍绿——jd/xianyu 的 schema 从未被调用，profile 门禁只测 xianyu `status` 一个动作。注册表测试（230-233 行）只核网络策略，不核动作清单。独立探针：jd/taobao 的 `cs-send`、`cs-open`、`rates` 等动作名在测试文件中零引用。
- 建议：按站钉死期望动作集（等值断言，仿 t0381 round-1 回归做法）并对三站各跑 schema；profile 门禁至少每站一个动作（或参数化覆盖三站写动作，见 f0006）。

### t0382_test_f0002 - AC-0002 闲鱼 detail 的 MTOP 优先与 DOM 回退在 handler 层完全无测

- 严重度：important
- 锚点：AC-0002（`search` 与 `detail` 均优先 MTOP、SDK 缺失回退 DOM）
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:272-275`（仅 `parse_mtop_detail` 纯函数）；生产 `src/backend/cbrowser/agent_executor/sites/xianyu.py:227-262`
- 问题：`_detail` handler 从未被调用。search 有 handler 级 MTOP+DOM 双路测试（279-301 行），detail 只有解析器单测。变异场景：`_detail` 删除 MTOP 调用直走 DOM、或 `__no_sdk` 分支写坏（248-252 行），套件全绿。独立探针确认现有 FakeSession 可直接驱动 detail 两条路径（MTOP 返回 `source=mtop`、无 SDK 返回 `source=dom`），缺测非 harness 受限。
- 建议：补 detail handler 两路测试，断言 `source` 与关键字段（镜像 search 测试 279-301 行结构）。

### t0382_test_f0003 - AC-0002 im-send 发送后复检只有成功路径，失败路径无区分力

- 严重度：important
- 锚点：AC-0002（确认发送后末条消息一致性复检）
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:315-322`、`121-123`；生产 `src/backend/cbrowser/agent_executor/sites/xianyu.py:382-396`
- 问题：Fake 的 `click(发送)` 恒把文本追加进 `im_data.messages`，生产轮询首轮即命中。变异场景：删除轮询循环直接 `return {"verified": True}`、或只判条数不判末条文本，现有测试仍过。反例探针（click 不追加的 Fake 子类）证明生产会抛 `verification_failed`，负例用现有 harness 即可表达。
- 建议：补发送后消息不上屏（或末条不等于发送文本）时抛 `verification_failed` 的负例；可把 poll 上限调小避免 200 次轮询耗时。

### t0382_test_f0004 - AC-0002 publish 的草稿默认、`--publish --confirm` 门禁与正向推送均无测

- 严重度：important
- 锚点：AC-0002（未传 `--publish --confirm` 不触发正式发布；图片经 `/exchange` 上传）
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:325-332`（仅 10 图上限）；生产 `src/backend/cbrowser/agent_executor/sites/xianyu.py:400-405,417,436-454`
- 问题：唯一 publish 测试断言超限时 `control.pushed == []`，这部分真实有效。但默认草稿分支（不点发布按钮、返回 `awaiting_confirmation`）、`publish=True` 且无 confirm 的 handler 门禁（400-405 行）、\<=9 图正向 `push_exchange_file` 推送均未测。变异场景：删 436 行 `if ctx.publish` 守卫使默认也点发布、或跳过推送直接打开 publish 页，套件全绿。探针确认现有 harness 可驱动草稿路径（标题输入后返回 `awaiting_confirmation` 且无发布 click）与无 confirm 门禁（抛 `confirmation_required`）。
- 建议：补草稿默认（断言状态、已推送文件、未点发布）、`--publish` 无 confirm 拒绝（断言零推送零 click）两测，仿 t0381 douyin upload 对应测试。

### t0382_test_f0005 - AC-0003 淘宝 detail 首页预热顺序无测（预热测试只覆盖 search）

- 严重度：important
- 锚点：AC-0003（`search` 与 `detail` 严格先首页预热再同标签页跳转）
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:361-377`（仅 search）；生产 `src/backend/cbrowser/agent_executor/sites/taobao.py:48-51,227-238`
- 问题：预热顺序断言本身有区分力（新会话下深链 `new_page` 会被 377 行检出，见结论正面确认），但只对 search handler 执行。detail 经同一 `_warmup_open` helper（共用降低风险，但 helper 是代码结构不是测试证据）：detail 改直开深链的变异不触发任何断言。探针确认 detail handler 在现有 Fake 下可观测同样的 `new_page(首页)` → `location.href=` 调用序。
- 建议：detail 补同款调用序断言（首页 `new_page` 在 `location.href` 指派之前、无深链 `new_page`）。

### t0382_test_f0006 - AC-0003/AC-0004 三个写动作的 confirm 门禁零副作用无测（taobao cs-send、jd cart-add、jd cs-send）

- 严重度：important
- 锚点：AC-0003（`cart-add` 与 `cs-send` 未传 `--confirm` 拒绝）、AC-0004（`cart-add` 与 `cs-send` 未传 `--confirm` 拒绝）
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:304-313,389-398`（只测 xianyu im-send、taobao cart-add）；生产 `src/backend/cbrowser/agent_executor/sites/taobao.py:423`、`src/backend/cbrowser/agent_executor/sites/jd.py:352,354`、`src/backend/cbrowser/agent_executor/sites/cli.py:380-383`
- 问题：已测两例的零副作用断言（`session_factory` 未被调用）真实有效。但门禁靠 CLI 按动作 `level=write` 拦截，handler 直调测试（`_ctx` 207-221 行）绕过该门禁且 handler 本身不查 confirm。变异场景：任一未测写动作的 `level` 被改成 `read`（真实发送消息/加购），套件全绿——无任何测试钉住这三处元数据。探针确认生产当前三例均返回 `confirmation_required` 且会话工厂零调用，补测可行。
- 建议：参数化补三例 CLI 门禁测试（断言错误码 + 会话工厂零调用），与已测两例同构。

### t0382_test_f0007 - AC-0004 京东搜索「最多重试 1 次」的上限无区分断言

- 严重度：important
- 锚点：AC-0004（冷启动空页最多自动重试 1 次）；策略区「冷启动单次重试边界」
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:413-428`；生产 `src/backend/cbrowser/agent_executor/sites/jd.py:132-147`（上限在 144 行 `attempts >= 2`）
- 问题：两例只证明「冷启动重试发生过」（`[[],[row]]` → attempts=2）与「真实无结果不重试」（attempts=1）。上限变异（`attempts>=2` 改为 `>=3`，多重试一次真实搜索页）对两例均不可见：成功例第 2 次即返回，无结果例被 `should_retry_search` 假值短路。探针 `[[],[],[row]]` 序列下生产返回 attempts=2 且空列表，该场景可直接钉住上限。
- 建议：补持续冷启动空页序列断言 attempts==2 且不取第三次结果。

### t0382_test_f0008 - AC-0004 京东 cs-open 的真实 click 与 passport 熔断无测（现有 passport 测试实为 cs-read）

- 严重度：important
- 锚点：AC-0004（`cs-open` 真实 CDP click 且 `passport.jd.com` 门禁立即熔断）
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:445-451`（调用的是 `cs-read` handler）；生产 `src/backend/cbrowser/agent_executor/sites/jd.py:293-307,283-290,257-272`
- 问题：cs-read 经 `_open_cs` 的 passport 检查真实有效，但 AC 子句点名的是 cs-open：`_click_exact(联系客服)`、`wait_for_target_count` 成功后（300 行）与直达 URL 兜底（306 行）两条 passport 检查均无测试。变异场景：删除 300 行检查、或 cs-open 改 JS click，cs-read 测试仍过、套件全绿。另 Fake `click(联系客服)` 硬编码追加 wangwang 新目标（119-120 行），cs-open 落 passport 的场景需扩 Fake 才能表达，现 harness 未覆盖该路径。探针确认 cs-open 成功路径（真实 click + 等待新目标）可用现有节点结构驱动。
- 建议：补 cs-open 成功路径（断言 click 调用与新目标等待）与 passport 落地熔断路径（扩 Fake 使新目标 URL 可置为 passport）。

### t0382_test_f0009 - AC-0005 deploy 记录未覆盖 detail 提取，证据范围小于 AC 文本

- 严重度：important
- 锚点：AC-0005（只读核心命令含登录态检查与商品搜索/详情提取）
- 位置：`docs/tasks/t0382_domestic_ecommerce_sites_cli/progress.md:34`
- 问题：脱敏记录逐站只列 `status` 与 `search` 三组 `ok:true`，无任何 detail 命令结果。该环境选择器与 `--allow-network-policy-mismatch` 口径与 t0381 先例一致，不计问题；生产新文件 grep 无 `173` 硬编码（reviewer 已复核）。但记录范围不支撑「含详情提取」的勾选文本，按无证据处理打勾待撤回口径记 TICK-VOID。
- 建议：补跑三站只读 detail 并记录脱敏结果（或经 spec 变更收窄 AC 文本），再重新打勾。

### t0382_test_f0010 - AC-0003 风控熔断只测 #nocaptcha 一个信号且不核不重试

- 严重度：minor
- 锚点：AC-0003（`punish` / `baxia` / 可见滑块 DOM 立即熔断不重试）
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:380-386`；生产 `src/backend/cbrowser/agent_executor/sites/taobao.py:54-86`
- 问题：Fake 按标记串返回 True 驱动 `_RISK_DOM_JS`，熔断分支真实触达（通用文本信号并不命中该用例的正文）。但只有 `#nocaptcha` 一例：删 `#nc_1_wrapper`/`#baxia-dialog-content` 选择器（69-70 行）或 punish URL 检查（77-80 行）不被检出；「不重试」也无调用计数断言。探针确认其余两个选择器标记在现有 Fake 下同样可驱动。
- 建议：参数化补另外两选择器与 punish URL 用例，并断言熔断前无第二次搜索取数（调用序/计数）。

### t0382_test_f0011 - 其余 handler/JS 层覆盖扩展（非 AC 子句阻断项汇总）

- 严重度：minor
- 锚点：范围区子命令清单（非 AC 逐字子句）
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:338-358,357,431-442`；生产 `src/backend/cbrowser/agent_executor/sites/taobao.py:100-135,259-284`、`src/backend/cbrowser/agent_executor/sites/jd.py:186-189`
- 问题：`data-spm-act-id` 三层祖先 JS（taobao.py:111-117）从未执行——Fake 以预置行替代整段 DOM JS，Python 层测到的是 href 回退（另一层兜底）；taobao `rates` handler、`status`/`cs-read`/`cs-open`/`cart-add`（toast 复检）handler、jd `detail` 的 DOM 价格回退（186-189 行，价格全 -1.00 时）、xianyu `status`/`im-list`/`im-read`/`open-chat`、jd `status`/`cart-list`/`cs-send` 成功路径均无 handler 级测试；357 行 `'mylib("x");' if False else ...` 为死分支残留。以上属「可再加 case」层级，不单独阻断。
- 建议：随修复轮择要补 rates/detail 回退等可表达场景；删 357 行死分支。

## 结论

- 改测方向复核：无（diff 仅新增 `tests/unit/test_t0382_domestic_ecommerce_sites.py`，无既有测试修改或删除；无红灯归因问题）
- 本轮新发现：11 条（important 9 条：f0001-f0009；minor 2 条：f0010、f0011）
- 未进表的提示：正面确认三项——(1) taobao search 预热断言（361-377 行）有真实区分力：经真实 `SiteContext.warmup_then_navigate`（runtime.py:777-795）以 FakeSession 仅作会话边界替换，新会话下搜索深链 `new_page` 变异会被检出；(2) MTOP 测试载荷（253-271、279-289 行）与真实结构 `item.main.clickParam.args` / `item.main.exContent` 对齐（生产解析 xianyu.py:56-79 读取同层级），非自造形状；(3) 已测 confirm 门禁（xianyu im-send、taobao cart-add）断言会话工厂零调用，零副作用证据真实。危险模式扫描：无 skip/only/恒真断言/注释断言/阈值掩盖/条件跳过弱化断言；实现侧 `jd` 价格优先与 HD 图（431-442 行）对 DOM 44.00 的压过断言有区分力。独立重跑套件 14 passed，基线真实——问题在覆盖缺口而非现行断言造假。
- 总体判断：FAIL——AC-0001 至 AC-0004 均有逐字子句完全无可信测试（f0001-f0008），AC-0005 证据范围小于勾选文本（f0009）。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VOID，re_verified。注册表国内直连与 xianyu profile 门禁真实（套件独立重跑 14 passed），但 schema 仅测 taobao 且与 adapter 自指相等、jd/xianyu schema 与三站动作清单完整性无独立断言（f0001）。
- AC-0002：TICK-VOID，re_verified。search 的 MTOP（真实 `item.main.clickParam.args`/`exContent` 形状）优先与 DOM 回退、im-send 未 confirm 零会话拒绝、publish 10 图上限零推送均为真实证据；但 detail handler 两路、im-send 复检失败路径、publish 草稿/门禁/正向推送缺失（f0002-f0004）。
- AC-0003：TICK-VOID，re_verified。search 首页预热调用序、JSONP 纯解析、#nocaptcha 熔断、cart-add 门禁零副作用真实；但 detail 预热、cs-send 门禁无测，risk 选择器广度与 spm JS 未触达（f0005、f0006、f0010、f0011）。
- AC-0004：TICK-VOID，re_verified。搜索重试发生、实时价过滤 -1.00 且优先于 DOM、HD 图转换、cs-read passport 熔断真实；但重试上限、cs-open click/passport、jd 两写门禁缺失（f0006-f0008）。
- AC-0005：TICK-VOID，trust_prior。progress.md:34 脱敏记录仅三站 status/search 的 ok:true（选择器口径与 t0381 先例一致，生产新文件无 173 硬编码经 reviewer grep 复核），但无 detail 提取结果，证据不支持含详情的勾选文本（f0009）。

coverage = 4/5

verdict: FAIL

## Round 2 (2026-12-13T20:48:23+08:00)

reviewed_scope: d5278fec63f7983e

独立重跑：gate venv `pytest tests/unit/test_t0382_domestic_ecommerce_sites.py -q` → 26 passed。危险模式扫描本轮新增段：无 `.skip`/`.only`、恒真断言、注释断言、删/反转 expect、`type: ignore` 类静默抑制；Fake 内 `assert`（189、227、244 行）为 harness 前置检查，不作 AC 证据断言。

### 前轮 finding 复核

- t0382_test_f0001：已消除。注册表测试改为三站字面期望动作集等值断言（`tests/unit/test_t0382_domestic_ecommerce_sites.py:250-258`），任一站删动作即红；schema 载荷核对与 xianyu profile 门禁保留（261-272 行），schema 渲染是通用单分支（`src/backend/cbrowser/agent_executor/sites/cli.py:331-334`），taobao 臂覆盖该路径，与字面集组合后 R1 两个变异场景（删动作、schema 丢动作）均可检出。
- t0382_test_f0002：已消除。新增 `test_xianyu_detail_mtop_priority_and_dom_fallback`（484-508 行）handler 级双路：MTOP 断言 `source=mtop` 与标题、无 SDK 断言 `source=dom` 与 DOM 标题；删 MTOP 调用直走 DOM 时 Fake 无预置 DOM 值，标题断言必红。
- t0382_test_f0003：核心已消除，残留见 f0014。新增不上屏负例（511-522 行，`no_append_on_send` 时断言 `verification_failed`）：删轮询循环直接返回 `verified` 的变异必红；另补无 peer/item 锚点负例（524-529 行）断言零调用。
- t0382_test_f0004：已消除。新增三路径（532-573 行）：草稿默认断言 `awaiting_confirmation`、已推送文件且未 click 发布按钮；`publish=True` 无 confirm 断言 `confirmation_required` 且推送与会话调用双零；正向断言 `published` 且落地 `item?id=`。删 `if ctx.publish` 守卫或跳过推送均必红。
- t0382_test_f0005：已消除。新增 `test_taobao_detail_warmup_order`（576-587 行）与 search 同款调用序：首页 `new_page` 先于 `location.href` 指派、无深链 `new_page`；detail 改直开深链必红。
- t0382_test_f0006：已消除。`test_cs_gates_zero_side_effects`（641-657 行）参数化 taobao cs-send、jd cart-add、jd cs-send 三例经真实 CLI 入口，断言错误码 `confirmation_required` 且会话工厂零调用；任一例 `level` 改 `read` 必红。
- t0382_test_f0007：已消除。`test_jd_search_retry_cap_two_attempts`（660-667 行）以 `[[], [], [row]]` 序列断言 `attempts==2` 且 `items==[]`；上限变异 `>=3` 时取到第三次 row 必红。
- t0382_test_f0008：已消除。`test_jd_cs_open_new_target_and_passport`（670-688 行）：成功路径断言 `via==new_target` 且 URL 含 jdcs（JS click 变异无新目标、走 direct_url 必红）；passport 新目标断言 `login_wall`（删新目标 passport 检查时退化为 `verification_failed` 必红）。
- t0382_test_f0009：已消除。`progress.md:34` 脱敏记录现逐站含 `status`/`search`/`detail` 只读结果，证据范围与 AC-0005 文本对齐；环境未复跑，按 trust_prior 复验（见 AC 复验方式）。
- t0382_test_f0010：修不彻底，转 f0012（minor）。已补等待后复检序列熔断与 punish URL 用例（590-608 行），但其余两选择器与「不重试」计数仍无断言。
- t0382_test_f0011：部分消除，转 f0013（minor）。已补 taobao rates handler 与参数编码注入负例（611-624 行）、cart-add toast 基线负例（627-638 行）、jd detail 价格 fetch 失败 DOM 回退（691-701 行）、xianyu status 空页负例（704-710 行），旧死分支已删；spm 三层 JS 与若干 handler 仍未触达。

### t0382_test_f0012 - risk 选择器广度残留：删单个选择器行套件仍绿

- 严重度：minor
- 锚点：AC-0003（`punish`/`baxia`/可见滑块 DOM 立即熔断不重试）；R1 f0010 续
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:197-198,407-413,590-608`；生产 `src/backend/cbrowser/agent_executor/sites/taobao.py:68-70`
- 问题：Fake 以 `#nocaptcha` 标记命中整段 `_RISK_DOM_JS` 返回真值，`#nc_1_wrapper`、`#baxia-dialog-content` 两选择器行（生产 69-70 行）单独删除时，含 `#nocaptcha` 的表达式不变，套件仍绿；「不重试」无调用计数断言，复检测试仅以抛错时序间接覆盖部分。本轮已补复检后熔断与 punish URL 两路，主路径真实。
- 建议：参数化三标记各驱动一例，并断言熔断后搜索取数零次。

### t0382_test_f0013 - handler/JS 覆盖残留汇总：spm 三层祖先 JS 与多个 handler 未触达

- 严重度：minor
- 锚点：范围区子命令清单（非 AC 逐字子句）；R1 f0011 续
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:390,593`（Fake 预置行替代 DOM JS）；生产 `src/backend/cbrowser/agent_executor/sites/taobao.py:111-117`
- 问题：`data-spm-act-id` 三层祖先兜底 JS 仍从未执行——Fake 返回预置行，Python 层测到的是 href 回退（另一层兜底）。另 xianyu `im-list`/`im-read`/`open-chat`、taobao `status`/`cs-read`/`cs-open`/`cs-send` 正向路径、jd `status`/`cart-list`/`cs-send` 正向路径无 handler 级测试（`_handler` 调用清单不含上述动作）。属覆盖广度层级，不阻断。
- 建议：随后续轮择要补 spm JS 可驱动场景与上述 handler 的成功路径。

### t0382_test_f0014 - im-send 末条文本 conjunct 无区分力：仅计数变异可逃逸

- 严重度：minor
- 锚点：AC-0002（确认发送后执行末条消息一致性复检）
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:511-522`；生产 `src/backend/cbrowser/agent_executor/sites/xianyu.py:426`
- 问题：生产复检为双条件「条数增加 ∧ 末条等于发送文本」。新负例仅覆盖「不上屏」（条数不增），成功例 Fake 恒追加发送原文，故删末条 conjunct 只判条数的变异在两例下均仍通过。复检存在性已被钉住（R1 f0003 核心消除），仅 conjunct 级区分缺失。
- 建议：Fake 支持「追加异文本」场景，补断言 `verification_failed` 一例。

## 结论

- 改测方向复核：无。本轮为新增测试与 Fake 旗标扩展，既有断言（schema、预热序、jd 实时价等）未删改或反转；Fake 旗标默认关时行为与 R1 一致；无迁就实现的改测。
- 本轮新发现：3 条（均为 minor：f0012、f0013、f0014；含 R1 minor 两条的残留续报）
- 未进表的提示：(1) schema 测试仍仅跑 taobao 且 265 行与 adapter 自指比较，但注册表字面集 + 通用渲染路径组合后 R1 变异场景均可检出，不另立 finding，可选收紧为三站字面集断言；(2) detail DOM 测试 501-505 行 `dom_values` 重复赋值，前一赋值被覆盖，属无害死代码可清理；(3) 变异思维正面确认：jd cs-open 经 `via==new_target` 间接钉住真实 click、`_open_cs` 直达兜底的 passport 检查由既有 cs-read 用例间接覆盖，不重复出 finding。
- 总体判断：PASS——R1 九条 important（f0001-f0009）经 diff 与独立重跑（26 passed）核实均已消除，AC 打勾全部成立；仅剩 minor 残留三条。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。三站字面动作集等值断言、schema 载荷核对、xianyu profile 门禁均真实（tests:248-272），schema 通用分支由 taobao 臂覆盖。
- AC-0002：TICK-VALID，re_verified。search/detail MTOP 与 DOM 双路、im-send 门禁/成功复检/失败负例、publish 上限/草稿/门禁/正向发布均触达真实 handler（tests:304-358,484-573）；末条异文本残留见 f0014（minor）。
- AC-0003：TICK-VALID，re_verified。search/detail 首页预热调用序、JSONP 解析与 rates 编码、risk 复检熔断与 punish URL、cart-add/cs-send 门禁零工厂、toast 基线负例均真实（tests:365-425,576-657）；选择器广度与 spm JS 残留见 f0012/f0013（minor）。
- AC-0004：TICK-VALID，re_verified。重试发生/不重试/cap 三场景、实时价 -1.00 过滤与 DOM 回退、HD 图、cs-open 新目标与 passport 熔断、两写动作门禁零工厂均真实（tests:431-478,641-701）。
- AC-0005：TICK-VALID，trust_prior。progress.md:34 脱敏记录现含三站 status/search/detail 只读结果，与 AC 文本对齐；173 环境未经 reviewer 复跑，依赖实施侧记录（生产无 173 硬编码 R1 已 grep 复核）。

coverage = 4/5

verdict: PASS

## Round 3 (2026-12-13T20:57:34+08:00)

reviewed_scope: 3b96b08062dcc8e3

独立重跑：gate venv `pytest tests/unit/test_t0382_domestic_ecommerce_sites.py -q` → 31 passed（R2 的 26 例 + 本轮 5 例，visitor-token 段并入既有 status 测试）。变异复核方法：在 `.scratch` 副本内逐项施加生产变异、单跑对应测试后删除副本（被审 worktree 未改动），结果逐条写入下方复核。危险模式扫描本轮新增段：无 `.skip`/`.only`、恒真断言、注释断言、删/反转 expect、阈值掩盖；811 行 `type: ignore` 见结论段调查说明。

### 前轮 finding 复核

- t0382_test_f0012：仍存在，转 f0015（minor）。本轮未新增 risk 选择器用例（全文件 `#nocaptcha` 标记仅 205、417 行）；变异探针：删除生产 `src/backend/cbrowser/agent_executor/sites/taobao.py:69` 的 `#nc_1_wrapper` 选择器行，`test_taobao_risk_dom_blocks` 仍 GREEN。
- t0382_test_f0013：大部分消除，残留转 f0016（minor），其中 cs-read 过滤 conjunct 细节另立 f0017（minor）。已补且经变异验证有区分力：xianyu `im-list`/`im-read`/`open-chat` 三 handler（`tests/unit/test_t0382_domestic_ecommerce_sites.py:743-768`；删 `itemId` 解析、删 `filter_im_texts` 过滤、删 `click_ref` 三变异均 RED）；taobao `cs-send` 正向路径与 wrong-item 重锚（771-791 行；把 panel 锚定改恒真使消息落入 111 号商品面板的变异 RED，实现被迫走 `_cs_open` 对 222 号商品 `location.href` 指派后才断言通过）；taobao `cs-open` 非 wangwang 新窗口拒绝（794-815 行；删 438-442 行 wangwang 校验变异 RED）；taobao `cs-read` iframe 控制文本过滤（818-830 行；双过滤全删变异 RED，单删残留见 f0017）。仍未触达：spm 三层祖先 JS 与 taobao `status`、jd `status`/`cart-list` 及 jd `cart-add`/`cs-send` 正向路径（`_handler` 直调清单不含，见 f0016）。
- t0382_test_f0014：已消除。新增 `test_xianyu_im_send_wrong_tail_rejected`（729-740 行）配合 Fake `append_wrong_on_send` 旗标（137-139 行）：条数增加、末条异文本时断言 `verification_failed`；变异探针把生产 `src/backend/cbrowser/agent_executor/sites/xianyu.py:425` 改为仅判条数，该测试 RED，与 R2 的不上屏负例（521-529 行）合起来双 conjunct 均被钉住。附带核查：visitor-token 负例（720-726 行）把 `_m_h5_tk=` 加入登录 Cookie 标记的变异 RED，status 假阳性路径有区分力。

### t0382_test_f0015 - risk 选择器广度残留：删 `#nc_1_wrapper`/`#baxia-dialog-content` 行套件仍绿（f0012 续）

- 严重度：minor
- 锚点：AC-0003（`punish`/`baxia`/可见滑块 DOM 立即熔断不重试）；R2 f0012 续
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:415-421,598-619`；生产 `src/backend/cbrowser/agent_executor/sites/taobao.py:68-70`
- 问题：本轮实测变异确认：单独删除 69 行 `#nc_1_wrapper` 或 70 行 `#baxia-dialog-content`，风险相关测试全绿——Fake 以含 `#nocaptcha` 的标记命中整段 `_RISK_DOM_JS`（测试 205-206、417 行），且无测试核对「不重试」调用计数。主路径（`#nocaptcha` 可见滑块 415-421 行、等待后复检 598-604 行、punish URL 606-612 行）真实有效，故维持 minor、不阻断 AC-0003 打勾。
- 建议：参数化三标记各驱动一例，并断言熔断后搜索取数零次。

### t0382_test_f0016 - handler/JS 覆盖残留：spm 三层 JS 与 taobao status、jd status/cart-list/两写正向未触达（f0013 续）

- 严重度：minor
- 锚点：范围区子命令清单（非 AC 逐字子句）；R2 f0013 续
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:373-393,398`（Fake 预置行替代 `_SEARCH_DOM_JS`）；生产 `src/backend/cbrowser/agent_executor/sites/taobao.py:100-135,543`、`src/backend/cbrowser/agent_executor/sites/jd.py:436-443`
- 问题：`data-spm-act-id` 三层祖先兜底 JS（taobao.py:111-117）仍从未执行——search 测试以 `dom_values` 预置行喂入，Python 层测到的是 href 回退（另一层兜底，373-393 行）。handler 直调清单复核：`TAOBAO_ADAPTER` 缺 `status`；`JD_ADAPTER` 缺 `status`、`cart-list`、`cart-add` 正向、`cs-send` 正向（后两者仅有 CLI confirm 门禁测试 649-665 行，门禁 ≠ 正向发送/加购路径）。附带可选收紧：本轮 im-list 测试仅断言 `item_id`、im-read 未断言 `peer` 透传（743-759 行）。均属覆盖广度层级，AC 逐字子句已有 handler 级证据，不阻断。
- 建议：择要补 taobao/jd `status` 与 jd `cart-list` 成功路径、spm JS 可驱动场景（或在真实 JS 引擎下执行 `_SEARCH_DOM_JS` 片段）。

### t0382_test_f0017 - cs-read iframe 过滤单 conjunct 无区分力：role/name/frame 任删一判据套件仍绿

- 严重度：minor
- 锚点：范围区 taobao `cs-read`（支持子 iframe 帧隔离）；本轮新增测试自身主张
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:818-830`；生产 `src/backend/cbrowser/agent_executor/sites/taobao.py:393-402`
- 问题：新增用例的两个控制节点（`发送按钮`、`请输入消息`）同时命中 role 判据与 name 判据，三个节点全带 `frame_id=f1`。变异实测：仅删 role 判据（400 行）、仅删 name 判据（401 行）、或仅删 frame 判据（398 行），该测试均仍 GREEN；双判据全删才 RED。即真实 DOM 中 role 为 button 但名称不在名单的控件、以及主帧静态文本节点泄漏进 `messages` 的变异不可见。与 f0014 同型（conjunct 级缺口）、影响面限于只读消息列卫生，维持 minor。
- 建议：补一个主帧（`frame_id` 为 `f0`/空）静态文本节点与一个 frame 内、名称不在名单的 button 节点，使三判据各被独立钉住。

## 结论

- 改测方向复核：无。本轮为纯新增测试与 Fake 旗标扩展（`append_wrong_on_send`，137-147 行，默认关时行为不变；visitor-token 段为追加断言，720-726 行，旧空页断言保留）；未见删/反转既有 expect 或把预期改成实现输出。
- 本轮新发现：3 条（均为 minor：f0015、f0016、f0017；f0015/f0016 为 R2 f0012/f0013 残留续报，f0014 已消除）
- 未进表的提示：(1) 危险模式调查——811 行 `# type: ignore[method-assign]` 为对 FakeSession 实例方法的刻意 monkeypatch（wrapper 替换新目标 URL），仅压制类型检查的单点归因错误码、作用域到行级；运行时该 wrapper 确被生产路径调用（删 wangwang 校验变异 RED 已证），不断言、不弱化覆盖，按「无降覆盖/无掩盖失败」结案不立 finding，后续可改继承子类消除该注；(2) 变异正面确认汇总：本轮 7 项目标变异（im-send 仅计数、visitor-token 冒充登录、im-read 删过滤、open-chat 删 click、im-list 坏解析、cs-send panel 恒真、cs-open 删 wangwang 校验）全部 RED，新增测试的标题主张均被钉住，逃逸仅剩 f0015/f0017 的单行/单 conjunct 级。
- 总体判断：PASS——R2 三条 minor 中 f0014 已消除，f0012/f0013 残留经变异实测维持 minor、不构成 AC 子句级假绿；本轮新增测试区分力总体成立，AC 打勾全部成立。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。三站字面动作集等值断言（tests:256-266）、schema 载荷核对与 profile 门禁（269-285），独立重跑 31 passed。
- AC-0002：TICK-VALID，re_verified。search/detail MTOP 与 DOM 双路、im-send 门禁/成功/条数失败/末条异文本（f0014 已消除，计数-only 变异常 RED）、publish 三路径、im-list/im-read/open-chat handler 变异均 RED（tests:304-358,511-573,729-768）。
- AC-0003：TICK-VALID，re_verified。search/detail 首页预热调用序、JSONP 与 rates 编码、risk `#nocaptcha` 与复检与 punish URL、cart-add/cs-send 门禁零工厂、cs-send wrong-item 重锚与 cs-open 拒 promo 与 cs-read iframe 过滤（组合变异 RED）均真实（tests:373-425,576-665,771-830）；选择器广度/spm JS/cs-read 单判据残留见 f0015-f0017（minor）。
- AC-0004：TICK-VALID，re_verified。搜索重试发生/不重试/cap、实时价 `-1.00` 过滤与 DOM 回退、HD 图、cs-open 新目标与 passport 熔断、两写门禁零工厂均真实（tests:439-478,649-709）；status/cart-list/写动作正向残留见 f0016（minor）。
- AC-0005：TICK-VALID，trust_prior。progress.md:34 脱敏记录含三站 status/search/detail 只读结果且未执行写操作，与 AC 文本对齐；生产三适配器 grep 无 `173` 硬编码（reviewer 复核）；173 环境未经 reviewer 复跑，依赖实施侧记录。

coverage = 4/5

verdict: PASS

## Round 4 (2026-12-13T21:04:04+08:00)

reviewed_scope: cee8d0431d68e03d

独立重跑：gate venv `pytest tests/unit/test_t0382_domestic_ecommerce_sites.py -q` → 32 passed（R3 的 31 例 + 面板重锚新例；promo 与 iframe 两例为扩展既有用例）。变异方法：`.scratch` 副本内逐项施加生产变异、单跑对应测试后删除副本（被审 worktree 未改动），共 10 项变异，结果逐条写入下方复核与 finding。危险模式扫描本轮新增段：无 `.skip`/`.only`、恒真断言、注释断言、删/反转 expect；831 行 `type: ignore` 沿 R3 结案（见结论段）。

### 前轮 finding 复核

- t0382_test_f0015：仍存在，转 f0019（minor）。本轮无 risk 选择器用例新增（全文件 `#nocaptcha` 标记仅测试 207、419 行）；变异探针：删除生产 `src/backend/cbrowser/agent_executor/sites/taobao.py:69` 的 `#nc_1_wrapper` 选择器行，`test_taobao_risk_dom_blocks` 仍 GREEN。
- t0382_test_f0016：仍存在，转 f0020（minor）。本轮新增测试仅覆盖面板重锚、promo host 与 iframe 过滤三处（测试 796-855 行）；`_handler` 直调清单复核：taobao `status`、jd `status`/`cart-list`/`cart-add` 正向/`cs-send` 正向仍无 handler 级测试，spm 三层祖先 JS（生产 `taobao.py:111-117`）仍由 Fake 预置行替代（测试 400、419 行 `dom_values`）。
- t0382_test_f0017：部分消除，转 f0018（minor）。name conjunct 已钉住：删 name 判据（生产 `taobao.py:405`）时静态节点「客服中心标题」（判别节点 n5）泄漏，测试 RED；frame conjunct 已钉住：删 frame 判据（`taobao.py:402`）时主帧重复节点 n6 泄漏使 `messages` 变两条，测试 RED。role conjunct 未钉住：删 role 判据（`taobao.py:404`）时测试仍 GREEN，详见 f0018。
- code f0017（面板重锚）测试面：已钉住主行为。变异探针把生产 `taobao.py:516` 的 `via==in_page_panel` 分支改为 `False`（即 R3 的 wangwang URL 需求），`test_taobao_cs_send_panel_reanchor_in_page` RED。重锚后复检守卫删除变异 GREEN，见 f0021。
- code f0018（promo host 校验）测试面：两判据均已钉住。整 URL 子串变异（`taobao.py:443` 改回 `"wangwang" not in new_url`）时 `?to=wangwang` promo 被放行、测试 RED；adopt+ctx 先行变异时 `ctx.target_id` 变为 `t-cs`、837 行断言 RED。仅 `session.adopt` 先行变异 GREEN，见 f0021。
- code f0019（iframe 控件扩充）测试面：combobox 与静态标题两节点已入测（测试 849-850 行）；name/frame 判据 RED（见 f0017 复核），role 白名单判据残留见 f0018。

### t0382_test_f0018 - cs-read iframe role conjunct 无区分力：全部被排除节点同时命中 name 判据（f0017 残余）

- 严重度：minor
- 锚点：范围区 taobao `cs-read`（支持子 iframe 帧隔离）；R3 f0017 续
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:846-855`；生产 `src/backend/cbrowser/agent_executor/sites/taobao.py:394-405`
- 问题：本轮实测变异确认：单独删除 role 白名单判据（404 行），`test_taobao_cs_read_iframe_filters_controls` 仍 GREEN——三个被排除节点（button「发送按钮」846 行、textbox「请输入消息」847 行、combobox「发送给商家」849 行）的名称全部同时在 `_control_names` 名单内（生产 395-398 行），role 与 name 双重命中，与 R3 f0017 同型。结果：白名单与「旧 denylist + 名单」两种实现不可区分，名称不在名单的控件 role 节点（如「商家消息入口」button）泄漏进 `messages` 的变异不可见。name（删 405 行 RED）与 frame（删 402 行 RED）两判据已各有唯一判别节点（n5 静态标题、n6 主帧重复），故仅 role 残留、维持 minor。
- 建议：补一个 frame 内、role 为 button/combobox 且名称不在 `_control_names` 的节点（消息样新名称），断言其被排除，使 role 判据独立钉住。

### t0382_test_f0019 - risk 选择器广度残留：删 `#nc_1_wrapper` 行套件仍绿（f0015 续）

- 严重度：minor
- 锚点：AC-0003（`punish`/`baxia`/可见滑块 DOM 立即熔断不重试）；R3 f0015 续
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:417-423`；生产 `src/backend/cbrowser/agent_executor/sites/taobao.py:68-70`
- 问题：本轮实测变异确认：单独删除 69 行 `#nc_1_wrapper` 选择器，`test_taobao_risk_dom_blocks` 仍 GREEN；全文件仍只有 `#nocaptcha` 一例（207、419 行 Fake 标记命中整段 `_RISK_DOM_JS`），且无「不重试」调用计数断言。主路径（`#nocaptcha` 可见滑块、等待后复检、punish URL）真实有效，维持 minor、不阻断 AC-0003 打勾。
- 建议：参数化三标记各驱动一例，并断言熔断后搜索取数零次。

### t0382_test_f0020 - handler/JS 覆盖残留：spm 三层 JS 与 taobao status、jd status/cart-list/两写正向未触达（f0016 续）

- 严重度：minor
- 锚点：范围区子命令清单（非 AC 逐字子句）；R3 f0016 续
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:398-414,419`（Fake 预置行替代 `_SEARCH_DOM_JS`）；生产 `src/backend/cbrowser/agent_executor/sites/taobao.py:111-117`
- 问题：`data-spm-act-id` 三层祖先兜底 JS（taobao.py:111-117）仍从未执行——search 测试以 `dom_values` 预置行喂入，Python 层测到的是 href 回退（另一层兜底）。handler 直调清单复核：`TAOBAO_ADAPTER` 缺 `status`；`JD_ADAPTER` 缺 `status`、`cart-list`、`cart-add` 正向、`cs-send` 正向（后两者仅 CLI confirm 门禁）。均属覆盖广度层级，AC 逐字子句已有 handler 级证据，不阻断。
- 建议：择要补 taobao/jd `status` 与 jd `cart-list` 成功路径、spm JS 可驱动场景（或在真实 JS 引擎下执行 `_SEARCH_DOM_JS` 片段）。

### t0382_test_f0021 - 两道安全守卫删除变异 GREEN：面板重锚后复检、promo 的 session.adopt 先行

- 严重度：minor
- 锚点：范围区 taobao `cs-send`/`cs-open` 锚定与开窗核验；本轮新增测试自身主张
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:796-811,814-837`；生产 `src/backend/cbrowser/agent_executor/sites/taobao.py:448,520-524`
- 问题：本轮实测两项变异均 GREEN。(1) 删除重锚后 `_panel_anchor_ok` 复检块（生产 520-524 行）：新例仍过——`_cs_open` 预热导航恒落到锚定商品页，复检在现有 Fake 下恒真，无「开窗返回 in_page_panel 但当前页未锚定」场景钉住该拒绝分支。(2) 仅把 `session.adopt`（生产 448 行）移到 host 校验之前（`ctx.target_id` 赋值保持校验后）：promo 测试仍过——837 行只断言 `ctx.target_id`，未断言 `session.calls` 无 `("adopt","t-cs")`、`active_target_id` 未切换。两守卫均为防误投/防状态污染的第二道闸，与主断言（P1/C1/C2 变异 RED）分开时无区分力，维持 minor。
- 建议：面板例补 Fake 旗标使预热导航不落锚定页且面板存在，断言拒绝发送且零 input；promo 例补断言 `("adopt", "t-cs") not in session.calls` 与 `session.active_target_id != "t-cs"`。

## 结论

- 前轮 finding 复核：f0014 已于 R3 消除不重报；f0015/f0016 本轮无新增覆盖、经变异/清单复核维持 minor（转 f0019/f0020）；f0017 部分消除（name/frame 两判据 RED），role 判据残留转 f0018。code f0017-f0019 对应三处新测试的主断言经变异确认有区分力：面板 `via` 分支改恒假 RED、promo 子串校验 RED、promo 先行 adopt+ctx RED、iframe 删 name 判据 RED、删 frame 判据 RED（共 5 项主变异 RED）。
- 改测方向复核：无。本轮 promo 例由普通 promo URL 收紧为 `?to=wangwang` 并新增 `ctx.target_id` 断言、iframe 例新增三节点且期望输出不变、面板例为纯新增测试；既有 expect 无删改或反转，无把预期改成实现输出的改测。
- 本轮新发现：4 条（均为 minor：f0018、f0019、f0020 为前轮 minor 残留续报，f0021 为本轮两守卫 conjunct 级缺口）。
- 未进表的提示：(1) 危险模式调查——831 行 `# type: ignore[method-assign]` 与 R3 同一 monkeypatch，C1/C2 两变异 RED 已证该 wrapper 确经生产路径调用，不断言、不弱化覆盖，沿 R3 结案不立 finding；(2) 面板初始锚定门（生产 513 行）删除变异使新例单独 GREEN，但既有 `test_taobao_cs_send_panel_wrong_item_reanchors` RED，套件层已钉住，不重复立 finding；(3) 面板新例未断言 input 发生在重锚之后（调用序），现有三判据组合下无可观测逃逸路径，收紧建议并入 f0021。
- 总体判断：PASS——code f0017-f0019 三处修复的标题主张均被新测试钉住（主变异全 RED），前轮 minor 残留与两守卫 conjunct 缺口维持 minor、不构成 AC 子句级假绿，AC 打勾全部成立。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。三站字面动作集等值断言（tests:261-263）、schema 载荷核对与 profile 门禁保留，独立重跑 32 passed。
- AC-0002：TICK-VALID，re_verified。search/detail MTOP 与 DOM 双路（tests:323-334,506-517）、im-send 门禁/成功/条数失败/末条异文本、publish 三路径、status 访客 token 负例（tests:719-727）均触达真实 handler。
- AC-0003：TICK-VALID，re_verified。search/detail 首页预热调用序（tests:398-414,590）、JSONP 与 rates 编码、risk `#nocaptcha` 熔断（tests:417-423）、cart-add/cs-send 门禁零工厂、面板重锚新例（tests:796-811，via 分支变异 RED）、promo host 拒绝（tests:814-837，子串与先行 adopt 变异 RED）、cs-read iframe 过滤（tests:840-855，name/frame 变异 RED）均真实；role 判据、选择器广度、spm JS 残留见 f0018-f0020（minor）。
- AC-0004：TICK-VALID，re_verified。搜索重试发生/不重试/cap、实时价 `-1.00` 过滤与 DOM 回退、高清图、cs-open 新目标与 passport 熔断、两写门禁零工厂均真实；status/cart-list/写动作正向残留见 f0020（minor）。
- AC-0005：TICK-VALID，trust_prior。progress.md 脱敏记录现行文本含三站 status/search/detail 只读 `ok:true` 且未执行写操作，与 AC 文本对齐；生产三适配器 grep `173` 零命中（reviewer 复核）；173 环境未经 reviewer 复跑，依赖实施侧记录。

coverage = 4/5

verdict: PASS

## Round 5 (2026-12-13T21:11:40+08:00)

reviewed_scope: aa0d21227ee6d6e8

独立重跑：主仓 venv `pytest tests/unit/test_t0382_domestic_ecommerce_sites.py -q` → 36 passed（R4 的 32 例 + 本轮 4 例新测）。变异方法：scratch 副本内逐项施加生产变异、单跑对应测试后还原（被审 worktree 未改动），共 14 项变异，结果逐条写入下方复核。危险模式扫描本轮新增段：无 `.skip`/`.only`、恒真断言、注释断言、删/反转 expect、阈值掩盖；833 行 `type: ignore` 沿 R3 结案（见结论段）。

### 前轮 finding 复核

- t0382_test_f0018：已消除。iframe 用例新增 n7 节点（`tests/unit/test_t0382_domestic_ecommerce_sites.py:855`，role=button、名称「买家消息你好」不在 `_control_names` 名单内、frame=f1），期望输出不变。本轮实测三判据删除变异全部 RED：删 role 判据（`src/backend/cbrowser/agent_executor/sites/taobao.py:404`）时 n7 泄漏、删 name 判据（405 行）时 n5「客服中心标题」泄漏、frame 判据改恒真（402 行）时 n6 主帧节点泄漏，三判据各有唯一判别节点。
- t0382_test_f0019：选择器广度已消除，残留转 f0022（minor）。新增 `test_taobao_risk_each_selector_blocks`（`tests/unit/test_t0382_domestic_ecommerce_sites.py:862-869`）三标记参数化驱动；实测单独删除 `#nc_1_wrapper` 行（生产 `taobao.py:69`）或 `#baxia-dialog-content` 行（70 行）该测试均 RED——Fake 按标记串命中 `_RISK_DOM_JS` 文本，删行后标记不在表达式内、熔断不触发。「不重试」计数仍无断言，见 f0022。
- t0382_test_f0020：大部分消除，残留转 f0023（minor）。新增 `test_jd_status_cart_and_cs_send_handlers`（`tests/unit/test_t0382_domestic_ecommerce_sites.py:872-910`）覆盖 jd `status`/`cart-list`/`cart-add` 正向/`cs-send` 正向，`_handler` 直调清单现含 JD 全部 8 动作；cart-list 的 `Id`→`sku` 解析由 887 行断言钉住。残留三项：jd 四例均为正向单路（四项删除变异 GREEN，见 f0023）、taobao `status` 仍无 handler 级测试、spm 三层祖先 JS 仍从未执行（全文件无 `data-spm-act-id` 引用，search 用例以 `dom_values` 预置行替代整段 `_SEARCH_DOM_JS`）。
- t0382_test_f0021：已消除（两部分）。(1) 面板重锚后复检：新增 `test_taobao_cs_send_panel_recheck_failure_refuses`（`tests/unit/test_t0382_domestic_ecommerce_sites.py:933-948`），`panel_sequence=[True, True, False]` 依次对应初始锚定求值、cs-open 面板求值、重锚后复检求值，断言 `target_not_found` 且零 input 调用（948 行）；实测删除复检块（生产 `taobao.py:526-530`）该测试 RED（变异下走发送路径，抛错与零 input 双断言均不满足）。(2) promo adopt 先行：既有 promo 用例新增 `("adopt", "t-cs") not in session.calls` 断言（840 行）；实测把 `session.adopt` 移到 host 校验之前（`ctx.target_id` 赋值保持校验后，生产 `taobao.py:444-450`）该测试 RED。新增 `test_taobao_cs_send_promo_window_not_adopted`（913-930 行，预置 `?to=wangwang&itemId=222` promo 窗口）钉住 cs-send 侧匹配：实测把 `_wangwang_matches` 的 host 校验（生产 `taobao.py:459-466`）改回子串匹配时 promo 被 adopt、930 行断言 RED。

### t0382_test_f0022 - risk「不重试」计数残留：warmup 重试一次变异套件仍绿（f0019 续）

- 严重度：minor
- 锚点：AC-0003（`punish`/`baxia`/可见滑块 DOM 立即熔断不重试）；R4 f0019 续
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:862-869`（三标记例直调 `_assert_no_risk`，不经 search handler）；生产 `src/backend/cbrowser/agent_executor/sites/taobao.py:48-51`
- 问题：选择器广度本轮已钉住（删任一选择器行 RED）。但「不重试」仍无调用计数：实测把 `_warmup_open` 改为风险时重试一次预热导航再抛错，`test_taobao_risk_dom_blocks`、`test_taobao_risk_each_selector_blocks`、`test_taobao_risk_recheck_after_wait_and_url_wall` 三例仍 GREEN。主熔断传播本身有区分力（吞错继续取数的变异会被 search 路径用例检出），缺失的仅是重试计数这一 conjunct，维持 minor。
- 建议：在 search 路径风险用例断言熔断前首页 `new_page` 次数为 1（或 search DOM extract 零次），钉住不重试。

### t0382_test_f0023 - handler/JS 覆盖残留：jd 正向单路验证 conjunct、taobao status 与 spm JS 未触达（f0020 续）

- 严重度：minor
- 锚点：范围区子命令清单（非 AC 逐字子句）；R4 f0020 续
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:872-910`；生产 `src/backend/cbrowser/agent_executor/sites/taobao.py:89-97,111-117`、`src/backend/cbrowser/agent_executor/sites/jd.py:77-86,252-271,398-422`
- 问题：本轮实测四项 jd 变异在新增用例下均 GREEN：`status` 的 `logged_in` 改恒 True（876 行只有 pin 存在正向断言）、`cart-add` 删除 gate fetch（899 行只断言 `added`，未断言 gate URL 进入 `fetched_urls`）、`cart-add` 删除购物车复检直接返回 added、cs-send 删除上屏复检直接返回 sent（910 行只有成功断言）。taobao `status` 仍无 handler 级测试：把其 `logged_in` 改恒 True，全文件 36 例仍全绿（实测）。spm 三层祖先 JS（生产 `taobao.py:111-117`）仍从未执行——search 用例以预置行喂入 Python 层 href 回退，JS 本体只在真实浏览器执行。cart-list 仅断言 `sku`（887 行），`name`/`price`/`count` 字段未断言，属同层级可选项。以上均属覆盖广度：jd 两写动作 AC 字面仅含 confirm 门禁（已有 CLI 零工厂测试），spm 分支生产代码存在且实机 search 已返回真实结果（deploy 证据 trust_prior），不阻断打勾。
- 建议：jd `status` 补无 pin/passport 负例，`cart-add` 补 gate 非 2xx 与复检无 sku 负例并断言 gate URL，`cs-send` 补不上屏负例；补 taobao `status` 正负两例；spm 片段在真实 JS 引擎（node 子进程）下执行祖先回退场景。

## 结论

- 前轮 finding 复核：f0018 已消除（三判据删除变异全 RED）；f0021 已消除（面板复检删除、adopt 先行、cs-send 子串匹配三变异全 RED）；f0019 选择器广度已消除、计数残留转 f0022；f0020 大部分消除（jd 四 handler 入测）、残留转 f0023。共 8 项主张变异 RED、6 项残留变异 GREEN（jd 四项、taobao status 恒真、risk 重试一次）。
- 改测方向复核：无。本轮新测 4 例为纯新增；既有两例为强化（iframe 加 n7 节点且期望输出不变、promo 例新增 adopt 零调用断言）；既有 expect 无删改或反转。生产侧 host 校验前置（`taobao.py:444-449`）与 promo-window 测试对应，属实现先行、测试钉住，非把预期改成实现输出。
- 本轮新发现：2 条（均为 minor：f0022、f0023，均为前轮 minor 残留续报）。
- 未进表的提示：(1) 危险模式调查——833 行 `# type: ignore[method-assign]` 与 R3 同一 monkeypatch，promo 两变异（adopt 先行、子串匹配）RED 已证该 wrapper 确经生产路径调用，不断言、不弱化覆盖，沿 R3 结案不立 finding；(2) risk 三标记例经 `_ctx_risk` 直调 `_assert_no_risk`，测的是生产 `_RISK_DOM_JS` 字符串与 Fake 标记的对应（删行 RED），JS 可见性判定本体仍只在真实浏览器执行，与 spm 同类，归入 f0023 建议一并处理，不另立 finding；(3) `panel_sequence` 与生产内部求值次数顺序耦合（初始锚定→cs-open 面板→重锚后复检），生产增减一次 panel 求值即红，属 Fake 序列设计的固有脆性，当前映射经删除变异验证无误，不立 finding。
- 总体判断：PASS——前轮保留的四条 minor 中 f0018、f0021 经变异实测已消除，f0019/f0020 残留收窄为计数与正向单路两个 conjunct 级缺口，维持 minor 不阻断，AC 打勾全部成立。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。三站字面动作集等值断言、schema 载荷核对与 profile 门禁真实，独立重跑 36 passed。
- AC-0002：TICK-VALID，re_verified。search/detail MTOP 与 DOM 双路、im-send 门禁/成功/条数失败/末条异文本、publish 上限/草稿/门禁/正向发布、status 访客 token 负例均触达真实 handler。
- AC-0003：TICK-VALID，re_verified。search/detail 首页预热调用序、JSONP 与 rates 编码、risk 三选择器逐项熔断（删行变异 RED）、等待后复检与 punish URL、cart-add toast 基线负例与 cs-send/cs-open 门禁零工厂、面板重锚与重锚后复检拒绝（删除变异 RED）、promo host 拒绝与 adopt 零调用、cs-read iframe 三判据过滤（全 RED）均真实；不重试计数与 spm JS 残留见 f0022/f0023（minor）。
- AC-0004：TICK-VALID，re_verified。搜索重试发生/不重试/cap、实时价 `-1.00` 过滤与 DOM 回退、高清图、cs-open 新目标与 passport 熔断、两写门禁零工厂真实；本轮新增 jd status/cart-list/cart-add 正向/cs-send 正向四 handler 入测（`tests/unit/test_t0382_domestic_ecommerce_sites.py:872-910`），验证 conjunct 残留见 f0023（minor）。
- AC-0005：TICK-VALID，trust_prior。progress 脱敏记录含三站 status/search/detail 只读 `ok:true` 且未执行写操作，与 AC 文本对齐；本轮复核生产三适配器 grep `173` 零命中；173 环境未经 reviewer 复跑，依赖实施侧记录。

coverage = 4/5

verdict: PASS

## Round 6 (2026-12-13T21:22:47+08:00)

reviewed_scope: 89df5068081b1c81

独立重跑：gate venv `pytest tests/unit/test_t0382_domestic_ecommerce_sites.py -q` → 40 passed（R5 的 36 例 + 本轮 4 例净增，jd cart 门禁断言并入既有 handler 用例）。变异方法：scratch 副本内逐项施加生产变异、单跑对应测试后还原（被审 worktree 未改动），共 30 项变异，结果 18 RED / 12 GREEN，分散写入下方复核与 finding；另以 node stub DOM 直跑运行时 `_SEARCH_DOM_JS` 字面量验证 spm JS 本体（见 f0027）。危险模式扫描本轮新增段：无 `.skip`/`.only`、恒真断言、注释断言、删/反转 expect、阈值掩盖；904 行 `type: ignore` 沿 R3 结案（见结论段）。

### 前轮 finding 复核

- t0382_test_f0018：已消除（本轮重验）。iframe 用例 n7 节点（role=button、名称「买家消息你好」不在名单、frame=f1，`tests/unit/test_t0382_domestic_ecommerce_sites.py:926`）仍在；本轮重跑三判据删除变异全 RED——删 role 判据（`src/backend/cbrowser/agent_executor/sites/taobao.py:404`）、删 name 判据（405 行）、frame 判据改恒真（402 行），`test_taobao_cs_read_iframe_filters_controls` 均失败。
- t0382_test_f0019：选择器广度已消除（本轮重验），不重试计数残留转 f0024。`test_taobao_risk_each_selector_blocks`（933-940 行）三标记参数化仍在；本轮单独删除 `#nocaptcha`/`#nc_1_wrapper`/`#baxia-dialog-content` 任一行（生产 `taobao.py:68-70`），该测试均 RED。
- t0382_test_f0020 / t0382_test_f0023：主干已消除，守卫/分支残留转 f0025-f0027。本轮新增负例与断言经变异确认有区分力：jd `status` 的 `logged_in` 改恒 True 时负例（725-730 行）RED；jd `cs-send` 删除上屏复检块（生产 `src/backend/cbrowser/agent_executor/sites/jd.py:418-421`）时负例（732-743 行）RED；jd `cart-add` 把 gate fetch 换成桩对象、或把购物车复检 fetch 换成桩对象时，971-972 行 `fetched_urls` 双断言分别 RED；taobao `status` 的 `logged_in` 改恒 True 时负例（752-757 行）RED。剩余逃逸均为失败分支或替代判据分支（f0025），wangwang 未测分支（f0026）与 spm JS 未执行（f0027）。
- t0382_test_f0021：已消除（本轮重验）。面板重锚后复检拒绝（1006-1021 行，`panel_sequence=[True,True,False]`）删除复检块（生产 `taobao.py:539-543`）后 RED；promo 的 `session.adopt` 移到 host 校验前（449 行）时既有 promo 用例 911 行 adopt 零调用断言 RED；cs-send 侧 promo 窗口（986-1003 行）在 host 子串匹配变异下被 adopt、1003 行断言 RED。
- t0382_test_f0022：部分消除，转 f0024（minor）。search 复检层重试已被计数断言钉住：变异在搜索预取数复检（生产 `taobao.py:186`）捕获风控后重试一次 `_warmup_open` 再重抛，该用例在 610 行计数断言以 `assert 2 == 1` RED（计数错误路径经单跑回溯确认）；但同一计数未覆盖 `_warmup_open` 入口层重试，见 f0024。
- 本轮新增项另行确认：exact wangwang 锚定主干有区分力——锚定改子串包含（`str(item_id) in url`）时单元用例（760-764 行：1222 拒绝、222 exact 接受）与 similar-item 集成用例（767-784 行）双 RED；删除 `_wangwang_matches` 的 host 校验时单元用例的非 wangwang host 用例与 promo 用例 RED。未测分支见 f0026。

### t0382_test_f0024 - risk 不重试计数覆盖范围残留：`_warmup_open` 层重试变异仍 GREEN（f0022 续）

- 严重度：minor
- 锚点：AC-0003（命中可见滑块 DOM 时立即熔断不重试）；R5 f0022 续
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:419-425,602-617,933-940`；生产 `src/backend/cbrowser/agent_executor/sites/taobao.py:48-51`
- 问题：本轮计数断言只挂在等待后复检场景（604 行 `risk_sequence=[False, True]`：预热复检先假、搜索预取数复检后真），钉住的是 search 层捕获后重试预热导航的变异（RED，610 行 `2 == 1`）。但把 `_warmup_open` 本身改成「复检风控时重试一次预热导航再抛错」时三例全绿（实测 3 passed）：`test_taobao_risk_dom_blocks` 在预热入口即命中风控但只断言抛错、无计数；复检场景预热复检为假、变异不触发；三选择器用例直调 `_assert_no_risk` 绕过 `_warmup_open`。`detail`/`rates`/`cart-add`/`cs-open` 共用该 helper，入口层重试一次仍可逃逸。生产当前无重试代码，主熔断与 search 层计数真实，维持 minor。
- 建议：在 `test_taobao_risk_dom_blocks` 的 search 路径补同款计数（首页 `new_page` 或 search `location.href` extract 恰 1 次），使预热入口风控场景同样钉住不重试。

### t0382_test_f0025 - handler 守卫/替代判据分支残留：失败分支与单 conjunct 删除变异 GREEN（f0023 续）

- 严重度：minor
- 锚点：范围区 jd `status`/`cart-add`、taobao `status`（AC 字面仅含两写 confirm 门禁，已有 CLI 零工厂测试）；R5 f0023 续
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:725-730,746-757,943-972`；生产 `src/backend/cbrowser/agent_executor/sites/taobao.py:96`、`src/backend/cbrowser/agent_executor/sites/jd.py:85,244-246,257,265-270`
- 问题：本轮主干变异全 RED（见复核），但以下单点变异实测 GREEN。(1) jd `cart-add`：gate HTTP 状态守卫改恒假（257 行）、购物车复检的「无 sku 抛错」块删除（265-270 行）后正例仍过——971-972 行只钉住两次 fetch 发生过，未钉住失败分支。(2) jd `status`：登录证据由 pin cookie 或 user 元素二选一（85 行），改成仅 pin 时仍绿（正例 cookie 含 pin 且 user 为空；反之改仅 user 时正例 RED，pin 路已钉、user 路未钉），且删 passport URL conjunct 仍绿（两例 URL 均为 home）。(3) taobao `status`：负例同时置空 cookie 且正文含「亲，请登录」（752-757 行），单独删除 `tracknick=` conjunct 或单独删除正文 conjunct（96 行）均 GREEN。(4) jd `cart-list` 删除 `name`/`price`/`count` 字段后仍绿（958 行只断言 `sku`）。均为守卫 conjunct 级缺口，与主干分立，维持 minor。
- 建议：jd `cart-add` 补 gate 非 2xx 与复检无 sku 两负例；jd `status` 补仅 user 元素与 passport 落地两例；taobao `status` 负例拆成两例各破坏一个 conjunct；`cart-list` 补三字段断言。

### t0382_test_f0026 - wangwang 锚定未测分支：seller 锚、path segment 锚与 tmall host 删除变异 GREEN

- 严重度：minor
- 锚点：范围区 taobao `cs-send`/`cs-open` 锚定（`item_id`/`seller_id` 双锚，范围区 schema 与生产 `taobao.py:484-496`）；本轮新增锚定测试自身覆盖面
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:760-784`；生产 `src/backend/cbrowser/agent_executor/sites/taobao.py:454-479`
- 问题：新增 exact 锚定已钉住主干（子串锚定、host 校验删除、host 子串匹配三变异 RED，见复核），但三条并列分支实测 GREEN：删除 query/segment 双锚中的 segment 子句（475、477 行）后单元与 similar-item 用例仍过（全部用例走 query 值）；删除 seller_id 分支（477-478 行）后仍过（无一例传 seller 锚）；`_is_wangwang_host` 删除 tmall host 替代项（456 行）后仍过（全部用例为 taobao host）。即 seller-only 发送锚、path segment 形态 URL 与天猫旺旺窗口的接管路径无测试证据，属覆盖广度层级，维持 minor。
- 建议：单元用例补 seller 锚命中/path segment 命中/`wangwang.tmall.com` host 三例各一（正负各一即可）。

### t0382_test_f0027 - spm 三层祖先 JS 仍未在单测 harness 执行：JS 本体经 node 探针验证无误，残留为 harness 缺口（f0023 续）

- 严重度：minor
- 锚点：AC-0003（具备 `data-spm-act-id` 兜底提取）；R5 f0023 续
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:400-402`（`dom_values` 预置行替代整段 `_SEARCH_DOM_JS`）；生产 `src/backend/cbrowser/agent_executor/sites/taobao.py:111-117,187`
- 问题：Python 单测从未执行 spm 走行 JS——Fake 以 `doubleCard--` 标记直接返回预置行，实测删除生产 111-117 行走行块后 search 相关测试仍 GREEN（2 passed）。但该残留是 harness 执行缺口而非已证逻辑缺陷：reviewer 以 node stub DOM 直跑运行时 `_SEARCH_DOM_JS` 字面量，6 场景全过——href 带 id、spm 在卡片/父层/祖父层（depth\<3 内）命中、曾祖父层不达、短 spm 被跳过后父层命中，与生产注释「3 层」语义一致。deploy 侧 search 返回真实结果（trust_prior）亦不能证明 spm 分支在实机被触发（href 路径可能已足够）。综合代码在场 + node 探针 + 主路径已测，维持 minor、不阻断 AC-0003 打勾。
- 建议：将 node 探针固化为单测（子进程执行 `_SEARCH_DOM_JS` 字面量 + stub DOM 场景断言），或在真实浏览器 fixture 中覆盖无 href-id 卡片。

## 结论

- 前轮 finding 复核：f0018 已消除（iframe 三判据删除全 RED）；f0021 已消除（面板复检删除、adopt 先行、host 子串三变异 RED）；f0019 选择器广度已消除（三标记删行全 RED）；f0020/f0023 主干已消除（jd/taobao status 恒 True、jd cs-send 复检删除、jd cart gate/recheck fetch 删除四类 RED），残留收窄转 f0025-f0027；f0022 部分消除（search 层重试计数 RED），残留转 f0024。共 18 项主张变异 RED、12 项残留变异 GREEN。
- 改测方向复核：无。本轮为纯新增测试（725、746、760、767 行四例）与断言强化（609-617 行计数、971-972 行双 fetch 断言）；既有 expect 无删改或反转，R5 断言（iframe 输出、promo adopt 零调用等）在新行号下原样保留；新增断言钉住的是范围区既有契约（gate+复检、锚定 exact），非把预期迁就实现输出。
- 本轮新发现：4 条（均为 minor：f0024 为 f0022 续、f0025-f0027 为 f0023 续；spm JS 本体经 node 探针确认无误，仅 harness 缺口）。
- 未进表的提示：(1) 危险模式调查——904 行 `# type: ignore[method-assign]` 与 R3 同一 monkeypatch，promo 三变异（adopt 先行、host 子串、锚定子串）RED 已证 wrapper 确经生产路径调用，不断言、不弱化覆盖，沿 R3 结案不立 finding；(2) Fake 中 120 行 `pass` 为 `cs_no_new_target` 旗标下的刻意空转（面板场景），属 harness 场景开关非断言跳过，不立 finding。
- 总体判断：PASS——前轮保留的 minor 中 f0018、f0019（选择器广度）、f0021 经变异实测已消除，f0022/f0023 残留收窄为入口层重试计数、守卫分支、锚定替代分支与 spm harness 四个 conjunct 级缺口，维持 minor 不阻断，AC 打勾全部成立。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。三站字面动作集等值断言、schema 载荷核对与 profile 门禁真实，独立重跑 40 passed。
- AC-0002：TICK-VALID，re_verified。search/detail MTOP 与 DOM 双路、im-send 门禁/成功/条数失败/末条异文本、publish 上限/草稿/门禁/正向发布、status 访客 token 负例均触达真实 handler（本轮未改动该段）。
- AC-0003：TICK-VALID，re_verified。search/detail 首页预热调用序、JSONP 与 rates 编码、risk 三选择器逐项熔断（删行变异 RED）、search 层不重试计数（重试变异 2==1 RED）、等待后复检与 punish URL、cart-add/cs-send 门禁零工厂、面板重锚与重锚后复检拒绝、promo host 拒绝与 adopt 零调用、cs-read iframe 三判据过滤、taobao status 正负（恒 True 变异 RED）、wangwang exact 锚定与 similar-item 拒绝均真实；入口层重试计数、status conjunct、锚定替代分支与 spm JS 残留见 f0024-f0027（minor）。
- AC-0004：TICK-VALID，re_verified。搜索重试发生/不重试/cap、实时价 `-1.00` 过滤与 DOM 回退、高清图、cs-open 新目标与 passport 熔断、两写门禁零工厂、jd status 负例（恒 True RED）、jd cs-send 不上屏负例（删除复检 RED）、jd cart gate 与复检双 fetch 断言（删除各 RED）均真实；守卫失败分支残留见 f0025（minor）。
- AC-0005：TICK-VALID，trust_prior。progress 脱敏记录含三站 status/search/detail 只读 `ok:true` 且未执行写操作，与 AC 文本对齐；本轮复核生产三适配器 grep `173` 零命中；173 环境未经 reviewer 复跑，依赖实施侧记录。

coverage = 4/5

verdict: PASS

## Round 7 (2026-12-13T21:30:11+08:00)

reviewed_scope: ad9c0ff63d298736

独立重跑：主仓 venv `pytest tests/unit/test_t0382_domestic_ecommerce_sites.py -q` → 42 passed。变异方法：临时副本内逐项施加生产变异、单跑对应测试后还原（被审 worktree 未改动），共 16 项变异，9 RED / 7 GREEN，结果逐条写入下方复核与 finding；另以 node stub DOM 直跑运行时 `_SEARCH_DOM_JS` 字面量验证 spm JS 本体（见 f0030）。危险模式扫描本轮新增段：无 `.skip`/`.only`、恒真断言、注释断言、删/反转 expect、阈值掩盖；952 行 `type: ignore` 沿 R3 结案（见结论段）。

### 前轮 finding 复核

- t0382_test_f0024（f0022 续，`_warmup_open` 层不重试计数）：已消除。新增 `test_taobao_warmup_layer_risk_no_retry`（`tests/unit/test_t0382_domestic_ecommerce_sites.py:750-765`）在 `risk_sequence=[True]` 下直调 `_warmup_open`，断言指向搜索 URL 的 `location.href =` 指派恰 1 次；实测把 `_warmup_open` 改为捕获风控后重试一次 `warmup_then_navigate(HOME, url)` 再抛错（生产 `src/backend/cbrowser/agent_executor/sites/taobao.py:48-51`），该测试 RED。search 层计数（R6，602-617 行）仍在，两层均被钉住。
- t0382_test_f0025（jd/taobao status conjunct、jd cart 失败分支、cart-list 字段）：主干已消除，残留转 f0028（minor）。本轮实测 RED：jd cart gate 状态守卫改恒假时 gate-failure 用例（725-731 行）RED；jd cs-send 删除上屏复检块（`src/backend/cbrowser/agent_executor/sites/jd.py:422-425`）时负例（775-786 行）RED；jd cart-list 的 `price` 字段置空时字段断言（1006-1009 行）RED（`name`/`count` 同为等值断言，`sku` 断言 R6 已在）。jd `status` 负例（768-773 行）与 taobao `status` 负例（795-800 行）对 overall 恒 True 变异构成直接反例。剩余 GREEN 均为单 conjunct 删除（f0028）。
- t0382_test_f0026（wangwang seller/path/tmall 分支）：主干已消除，残留转 f0029（minor）。新增单元用例 `test_wangwang_anchor_exact_values`（803-812 行）本轮实测四变异 RED：删除 tmall host 替代项（生产 `taobao.py:456`）、host 精确匹配改子串包含（evil host `wangwang.taobao.com.evil.example` 用例）、删除 seller 分支（487-488 行，`sellerId=s9` 用例）、锚定改整 URL 子串包含（`note=222` 键作用域用例与 `itemId=1222` 用例）。jd 侧 evil 窗口变异亦 RED：`_jdcs_pid_matches` 的 host 精确判据（`jd.py:393-399`）改子串匹配时 `jdcs.jd.com.evil.example` 窗口被 adopt，`test_jd_cart_gate_failure_and_evil_window_not_adopted` 的 adopt 零调用断言（747 行）RED。剩余 GREEN 仅 path segment 分支（f0029）。
- t0382_test_f0027（spm JS harness）：仍存在，转 f0030（minor）。Python 套件删除 spm 走行深度（生产 `taobao.py:112` 的 `depth < 3` 改 `depth < 0`）后 search 两例仍 GREEN（JS 从未在 harness 执行）；但 node 探针以运行时 `_SEARCH_DOM_JS` 字面量 6 场景全过（见 f0030），JS 本体无误，残留为 harness 执行缺口。
- t0382_test_f0023（R5 jd 正向单路 + taobao status 无测）：主干已消除。taobao `status` 正负两路（789-800 行）、jd `status` 负例、jd `cs-send` 负例、jd cart gate 负例均已入测（见上两条复核的 RED 清单）；单 conjunct 级逃逸并入 f0028，不再单列。

### t0382_test_f0028 - status/cart-add 单 conjunct 删除变异仍 GREEN：jd user 路与 passport conjunct、taobao 双 conjunct、jd cart 复检无-sku 分支（f0025 续）

- 严重度：minor
- 锚点：AC-0003/AC-0004 范围区 `status` 验活语义与 jd `cart-add` 复检（AC 字面仅含两写 confirm 门禁，已有 CLI 零工厂测试）；R6 f0025 续
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:725-731,768-773,789-800,991-1023`；生产 `src/backend/cbrowser/agent_executor/sites/jd.py:85,263-270`、`src/backend/cbrowser/agent_executor/sites/taobao.py:96`
- 问题：本轮实测四项单点变异 GREEN。(1) jd `cart-add` 删除「复检无 sku 抛错」块（`jd.py:265-270`）：gate 负例在复检前已抛错、正例购物车含 sku，两例仍过——gate 失败分支已钉（守卫改恒假 RED），复检失败分支未钉。(2) jd `status` 删除 user 元素 disjunct（仅剩 pin 时，`jd.py:85`）：正例 cookie 含 pin 且 user 为空、负例两者皆空，仍过——删 passport URL conjunct 同样 GREEN（两例 URL 均为 home）。(3) taobao `status` 单独删除 `tracknick=` conjunct 或单独删除「亲，请登录」正文 conjunct（`taobao.py:96`）：正例双 conjunct 皆真、负例（795-800 行）双双被破坏，两单删变异各仍 GREEN。均为 conjunct 级缺口，与已消除的主干分立，维持 minor。
- 建议：各补单 conjunct 破坏例——jd cart gate-ok 且复检无 sku；jd status 仅 user 元素（无 pin）、passport 落地；taobao status 两例各破坏一个 conjunct（cookie 空但正文干净 / cookie 有 tracknick 但正文含「亲，请登录」）。

### t0382_test_f0029 - wangwang path segment 锚分支未测：删 segments 判据套件仍绿（f0026 续）

- 严重度：minor
- 锚点：范围区 taobao `cs-send`/`cs-open` 锚定（生产 `src/backend/cbrowser/agent_executor/sites/taobao.py:472,485,487` 的 query 值或 path segment 精确锚）；R6 f0026 续
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:803-812`；生产 `src/backend/cbrowser/agent_executor/sites/taobao.py:485,487`
- 问题：`note=222` 键作用域、`sellerId` 分支、tmall host、evil host 本轮四变异均 RED（见复核），但全部用例走 query 参数；实测删除 item 与 seller 两条 `in segments` 子句（485、487 行）后 `test_wangwang_anchor_exact_values` 仍 GREEN。即 path segment 形态 URL（如 `/chat/222`）的接管路径无测试证据，属覆盖广度层级，维持 minor。
- 建议：单元用例补一例 path segment 命中（如 `https://wangwang.taobao.com/chat/222` 对 item 222 断言 True），seller segment 同理一例即可钉住双子句。

### t0382_test_f0030 - spm 三层祖先 JS 仍未在 Python 单测 harness 执行：node 探针 6/6 验证本体，残留仅 harness 缺口（f0027 续）

- 严重度：minor
- 锚点：AC-0003（具备 `data-spm-act-id` 兜底提取）；R6 f0027 续
- 位置：`tests/unit/test_t0382_domestic_ecommerce_sites.py:400-418`（`dom_values` 预置行替代整段 `_SEARCH_DOM_JS`）；生产 `src/backend/cbrowser/agent_executor/sites/taobao.py:100-135,187`
- 问题：本轮实测把走行深度改 0（`depth < 3` → `depth < 0`），search 相关两例仍 GREEN——Fake 以预置行喂入 Python 层，从未执行 spm JS。但本体无缺陷证据：reviewer 以 node stub DOM 直跑运行时取出的 `_SEARCH_DOM_JS` 字面量（注意须用模块运行时字符串，文件文本的 `\\d` 为 Python 转义层伪影），6 场景全过——href 带 id、spm 在卡片/父层/祖父层命中、曾祖父层不达（深度上限）、短 spm 被跳过后父层命中，与生产注释「3 层」语义一致。deploy 侧 search 真实结果（trust_prior）同样不能证明 spm 分支在实机被触发。综合代码在场 + node 探针 + 主路径已测，维持 minor、不阻断 AC-0003 打勾。
- 建议：将 node 探针固化为单测（子进程执行运行时 `_SEARCH_DOM_JS` 字面量 + stub DOM 场景断言），或在真实浏览器 fixture 中覆盖无 href-id 的卡片。

## 结论

- 前轮 finding 复核：f0024（warmup 层计数）已消除（重试变异 RED）；f0025 主干已消除（gate 守卫、cs-send 复检删除、cart price 置空三变异 RED；jd/taobao status 负例入测），单 conjunct 残留转 f0028；f0026 主干已消除（tmall/host 子串/seller 删除/整 URL 子串锚定四变异 RED，jd evil 窗口子串变异 RED），path segment 残留转 f0029；f0027 残留转 f0030（depth 变异 GREEN，node 探针本体 6/6 OK）；f0023 主干已消除。共 16 项本轮变异 9 RED / 7 GREEN，GREEN 七项即 f0028 四项、f0029 一项与 f0030 一项（按文件计）。
- 改测方向复核：无。本轮为新增测试（725、750、768、789、803 行五例）与断言强化（cart-list 三字段等值断言并入既有 handler 用例，1007-1009 行）；既有 expect 无删改或反转；新增断言均为等值/错误码钉住范围区既有契约，非把预期改成实现输出。
- 本轮新发现：3 条（均为 minor：f0028 为 f0025 续、f0029 为 f0026 续、f0030 为 f0027 续）。
- 未进表的提示：(1) 危险模式调查——952 行 `# type: ignore[method-assign]` 与 R3 同一 monkeypatch，promo/evil 相关变异 RED 已证该 wrapper 确经生产路径调用，不断言、不弱化覆盖，沿 R3 结案不立 finding；(2) wangwang 替代锚键（`item_id`/`item`/`id` 与 `seller_id`/`seller`/`sellerNick`，生产 `taobao.py:477,482`）未逐一入测，全部用例走 `itemId`/`sellerId` 主键，属内部参数别名灵活性（非 AC 字面），可选并入 f0029 补测；(3) jd `status` 的 `user`/`has_pin_cookie` 透传字段（生产 `jd.py:86`）未断言，属同层级可选项，不另立 finding。
- 总体判断：PASS——前轮保留的四条 minor 中 warmup 层计数经变异实测已消除，f0025/f0026 残留收窄为单 conjunct 与 path segment 两个缺口，spm JS 本体经 node 探针确认无误、仅 harness 缺口，维持 minor 不阻断，AC 打勾全部成立。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。三站字面动作集等值断言、schema 载荷核对与 profile 门禁真实，独立重跑 42 passed。
- AC-0002：TICK-VALID，re_verified。search/detail MTOP 与 DOM 双路、im-send 门禁/成功/条数失败/末条异文本、publish 上限/草稿/门禁/正向发布、status 访客 token 负例均触达真实 handler（本轮未改动该段，套件全绿）。
- AC-0003：TICK-VALID，re_verified。search/detail 首页预热调用序、JSONP 与 rates 编码、risk 三选择器逐项熔断、search 层与 `_warmup_open` 层双层不重试计数（重试变异均 RED）、等待后复检与 punish URL、cart-add/cs-send 门禁零工厂、面板重锚与重锚后复检拒绝、promo host 拒绝与 adopt 零调用、cs-read iframe 三判据过滤、taobao status 正负、wangwang exact 键作用域锚定（note/seller/tmall/evil 变异均 RED）均真实；status 单 conjunct、path segment 与 spm JS 残留见 f0028-f0030（minor）。
- AC-0004：TICK-VALID，re_verified。搜索重试发生/不重试/cap、实时价 `-1.00` 过滤与 DOM 回退、高清图、cs-open 新目标与 passport 熔断、两写门禁零工厂、jd status 负例、jd cs-send 不上屏负例（删除复检 RED）、jd cart gate 非 2xx 负例（守卫改恒假 RED）、cart gate 与复检双 fetch 断言、cart-list sku/name/price/count 等值断言、evil jdcs 窗口不 adopt（host 子串变异 RED）均真实；单 conjunct 残留见 f0028（minor）。
- AC-0005：TICK-VALID，trust_prior。progress 脱敏记录含三站 status/search/detail 只读 `ok:true` 且未执行写操作，与 AC 文本对齐；本轮复核生产三适配器 grep `173` 零命中；173 环境未经 reviewer 复跑，依赖实施侧记录。

coverage = 4/5

verdict: PASS
