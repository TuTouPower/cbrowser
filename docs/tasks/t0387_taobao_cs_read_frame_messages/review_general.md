# Task review t0387（reviewer_focus: 通用）

- task：`t0387_taobao_cs_read_frame_messages`
- spec：`docs/tasks/t0387_taobao_cs_read_frame_messages/task.md`
- diff_anchor：`f489e780f62fca72e2f2ed544cbe45a9fd6f57a4`
- target：`git diff f489e780f62fca72e2f2ed544cbe45a9fd6f57a4`
- round：1
- reviewed_at：2026-12-14T05:51:31+08:00

reviewed_scope: 6893e92af4d3a7e9

## Findings

### t0387_gen_f0001 - AC-0003 未经用户确认被改写，且 passport 直接落地抛 step_timeout 而非风控熔断

- 严重度：important
- 锚点：AC-0003（契约区 drift：`passport.jd.com` 由「返回 `logged_in=false`」改为「`RiskBlockedError`/`login_wall`」）；行为缺陷：未登录页面直接落到 `passport.jd.com` 时 `jd status` 抛 `step_timeout`
- 位置：`docs/tasks/t0387_taobao_cs_read_frame_messages/task.md:37`、`src/backend/cbrowser/agent_executor/sites/jd.py:66-86`、`src/backend/cbrowser/agent_executor/sites/runtime.py:719-736`、`tests/unit/test_t0382_domestic_ecommerce_sites.py:174-180`、`tests/unit/test_t0387_cs_read_frame_messages.py:234-245`
- 问题：两件事叠加。其一，相对规格基准的 AC 文本被实施侧就地改写：原 AC 要求「落在 `passport.jd.com` 时无论 cookie 与用户元素如何均返回 `logged_in=false`」，现改为「以 `RiskBlockedError`（`signal=login_wall`）终止」，并新增「`has_pin_cookie` / `user` 如实反映单一判据」子句。`progress.md:37` 只记录了实施侧自己的「按实测收敛」理由，工作树内没有用户确认该 AC 变更的记录；按 reviewer 提示的 drift 规则，未经确认的 AC 变更按 blocking 处理。其二，即使按新 AC 文本，行为也不稳健：`_status` 走 `_open("https://home.jd.com/")` → `wait_for_host("home.jd.com")` → `wait_cloudflare_clear` → `assert_no_risk`；若未登录页面直接（服务端）重定向到 passport，`wait_for_host` 会在 15s 后抛 `SiteError(step_timeout)`，而非 `RiskBlockedError(login_wall)`。新增用例通过把 FakeSession 的重定向触发点设为第 2 次 `location.href` 读取（`test_t0382_domestic_ecommerce_sites.py:176` 的 `location_reads >= 2`）刻意避开该路径；本机把条件改为 `>= 1` 复验，该用例以 `SiteError: page did not leave about:blank for host 'home.jd.com' within 15000ms (last url='https://passport.jd.com/new/login.aspx')` 失败（15.2s）。因此 AC-0003 的打勾在当前交付上不成立。
- 建议：由用户确认 AC-0003 改写并留痕（新方向与 `docs/specs/agent_executor.md` 的「passport 二次登录墙立即熔断」一致，属可接受的 spec 修正，但需显式确认）；若要满足「落在 passport 即熔断」，在 `_open`/`wait_for_host` 之前或超时后按最后 URL 归类为 `login_wall`（`RiskBlockedError`），并补「直接重定向」分支用例；确认前 AC-0003 撤回打勾。

### t0387_gen_f0002 - unit 门禁下限 416 远低于实测 672，fail-closed 守卫失效

- 严重度：important
- 锚点：范围「同步门禁用例数基线（`scripts/check_gate_count.py` 与 `docs/blueprint/testing.md`）」；可观测缺陷：删除至多 256 个 unit 用例门禁仍绿
- 位置：`scripts/check_gate_count.py:14`、`docs/blueprint/testing.md:66`
- 问题：本机 `PYTHONPATH=src/backend:tests/fixtures pytest tests/unit --collect-only -q` 收集 672 个用例，全量运行 `672 passed, 34 subtests passed`；交付自带的 `.scratch/gate_evidence/junit/unit.xml` 同为 672。下限却只从 403 加到 416（403+13，按本次净增用例数做 delta），比实测低 256。`docs/blueprint/testing.md:61` 明确该下限是「实际收集并执行的用例数低于审定下限时立即判门禁失败」的 fail-closed 守卫，且「测试集合增删时须同步更新」；当前值意味着 38% 的 unit 用例可被静默删除而门禁不报错。t0371 后 unit 从 403 增至 659、本次增至 672，历次未回填，本 task 范围正好覆盖该同步项，但只做了 delta 加法。
- 建议：把 `unit` 下限改为实测 672（`scripts/check_gate_count.py` 与 `docs/blueprint/testing.md` 同步）；若项目约定下限是「已评审子集」而非实际总数，须在 `docs/blueprint/testing.md` 写明并由用户确认，否则该守卫无法达成文档声明的目的。

### t0387_gen_f0003 - 消息容器 JS 对嵌套容器重复计数，扁平 stub DOM 无法发现

- 严重度：minor
- 锚点：AC-0001「返回各子帧消息容器内文本并按 DOM 顺序排列」
- 位置：`src/backend/cbrowser/agent_executor/sites/taobao.py:360`、`tests/unit/test_t0387_cs_read_frame_messages.py:334-356`
- 问题：`_CS_MESSAGES_JS` 用 `[class*="message"], [class*="msg-item"], [class*="bubble"]` 直接遍历 `querySelectorAll`。对常见嵌套结构（`message-list > message-item > bubble`）同一条消息会被推入 2~3 次；本机 node 复验扁平样例返回 `["你好","你好","你好"]`。`test_cs_messages_js_returns_only_message_containers` 的 stub DOM 节点是扁平列表，无法暴露该重复。真实客服 DOM 属「有意不测」，且容器选择器集合是上下文区批准沿用的，故不阻断。
- 建议：只取最内层命中（跳过包含其它命中后代的元素），或在 stub DOM 增加嵌套容器场景以钉住去重语义。

### t0387_gen_f0004 - 子帧求值跳过帧无日志，且每次调用重建 isolated world

- 严重度：minor
- 锚点：健壮性与可观测
- 位置：`src/backend/cbrowser/agent_executor/session.py:818-846`
- 问题：`except CdpError: continue`、`exceptionDetails` 跳过、`value is None` 跳过三条路径均无任何 `logger.debug` 记录，帧被销毁或上下文创建失败时 `cs-read` 静默返回空列表，现场无迹可查（与风险 1 的静默退化同向，但连最低可观测都没有）。另外每个子帧每次调用都 `Page.createIsolatedWorld` 新建同名 world，不保证复用，频繁轮询会累积执行上下文；当前只读路径调用频率低，故仅 minor。
- 建议：跳过帧时 `logger.debug` 记录 `frame_id` 与失败原因；如需长期高频读取，复用/释放 isolated world 或缓存 contextId。

### t0387_gen_f0005 - 可测试性声明把 AC-0002 归入 node stub DOM，实际只有 handler 级 fake

- 严重度：minor
- 锚点：文档一致性
- 位置：`docs/tasks/t0387_taobao_cs_read_frame_messages/task.md:51`
- 问题：声明写「AC-0001 / AC-0002 / AC-0007 以 node stub DOM 执行生产 JS 字面量」，但 AC-0002（主帧优先、主帧与子帧都无容器返回空列表）只由 `tests/unit/test_t0387_cs_read_frame_messages.py:200` / `:209` 的 FakeSession handler 用例覆盖，没有任何 node 用例；AC-0001 的 node 用例是 `_CS_MESSAGES_JS`，控制器子帧枚举另由 fake CDP 覆盖。声明与测试实际分层不一致。
- 建议：改为「AC-0001 / AC-0007 以 node stub DOM；AC-0002 由 handler 级 fake 覆盖；AC-0001 另由 fake CDP 覆盖子帧枚举」。

## 结论

- 本轮新发现：5 条（2 important / 3 minor）
- 未进表的提示：
    - `extract_in_child_frames` 在父 session 上对跨进程 iframe（OOPIF）调用 `Page.createIsolatedWorld` 是否可用未经核实；若不可用，真实客服窗会静默读空（与风险 1 同向）。建议在实机验收或 spike 中确认，不在本 task 阻断。
    - `frontend_test` 下限 837 对实测 844、`e2e` 下限 8 对实测 13 存在同类基线漂移（见 `.scratch/gate_evidence/logs/frontend_test.log` 与 `junit/e2e.xml`），不在本 task 范围。
    - 本机全量复验 `pytest tests/unit` 672 passed、34 subtests passed，无回归；`test_t0387` + `test_t0382` 55 passed。
- 总体判断：核心子帧容器读取与 JS 覆盖锁经变异复验真实有效，但 AC-0003 打勾建立在未确认的 AC 改写与刻意规避超时路径的测试上，且 unit 门禁基线未按范围同步，不可 PASS。
- 系统性 follow-up：建议新建 task「重定门禁最小用例数基线与实际收集数对齐」slug `gate_count_baseline_recalibration`（覆盖 unit/frontend_test/e2e 的基线回填与文档口径）；阻断性：否（unit 部分本 task 应直接修）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。node 执行 `_CS_MESSAGES_JS` 仅返回容器文本（`test_cs_messages_js_returns_only_message_containers`），handler 用例证明子帧容器文本按帧序返回且不调 snapshot（`test_cs_read_uses_child_frame_containers_not_snapshot_chrome`）；变异 M1（删子帧回退）与 M8（删 `message` 令牌）均 RED。
- AC-0002：TICK-VALID，re_verified。`test_cs_read_keeps_main_frame_priority` 返回仅主帧文本、`test_cs_read_without_any_message_container_returns_empty` 返回 `[]`；变异 M1 RED。
- AC-0003：TICK-VOID，re_verified。AC 文本未经用户确认被改写（`task.md:37` drift）；且直接落到 `passport.jd.com` 时抛 `SiteError(step_timeout)` 而非 `RiskBlockedError(login_wall)`（把 FakeSession 重定向提前到第 1 次 `location.href` 读取即复现），打勾不成立。
- AC-0004：TICK-VALID，re_verified。`test_jd_cart_list_skips_entries_without_sku` 断言输出 sku 为 `["2002","1001"]`、正常条目字段原值；变异 M4（删跳过）RED。
- AC-0005：TICK-VALID，re_verified。`test_taobao_status_requires_tracknick_cookie` / `test_taobao_status_requires_clean_body` 均返回 `logged_in=false`；变异 M6（删正文判据）RED。
- AC-0006：TICK-VALID，re_verified。`test_wangwang_path_segment_anchor` 覆盖 `/222/chat` 命中、`/1222/chat` 不命中、非 wangwang host 不命中；变异 M7（删 path-segment 判据）RED。
- AC-0007：TICK-VALID，re_verified。node 执行 `_SEARCH_DOM_JS` 六场景得到 `["111","2222222222","3333333333","","",""]`；变异 M9（depth 3→1）与 M10（删 10 位数字守卫）均 RED。

coverage = 7 / 7

verdict: FAIL

## Round 2 (2026-12-14T06:14:11+08:00)

reviewed_scope: f2df4aba6d445c74

### 前轮 finding 复核

- t0387_gen_f0001：修不彻底。`step_timeout` 退化路径已消除——`jd._wait_for_landing`（`src/backend/cbrowser/agent_executor/sites/jd.py:81-83`）在等待落地阶段识别 `passport.jd.com` 并立即进入风控门；在 `.scratch` 副本删掉该分支后 `test_jd_status_passport_landing_blocks_instead_of_logging_in` 以 15.28s `step_timeout` 失败（变异 M1，RED），说明用例确实钉住直接落地路径。AC 口径改写已按派审说明获用户确认（`progress.md:37` 留痕），drift 不再计 finding。但「熔断信号必须为 `login_wall`」这半条未达标：落地后走通用 `assert_no_risk()`，信号由页面文本按 `_RISK_PATTERNS` 顺序判定，见本轮 f0006。
- t0387_gen_f0002：已消除。`scripts/check_gate_count.py:14` 与 `docs/blueprint/testing.md:66` 的 `unit` 下限均为 672；本机 `pytest tests/unit --collect-only -q` 实测 672 tests collected，下限等于实测，fail-closed 守卫恢复有效。
- t0387_gen_f0003：已消除。`_CS_MESSAGES_JS` 现跳过内含匹配容器的外层容器（`src/backend/cbrowser/agent_executor/sites/taobao.py:364`），node stub DOM 改为树形并新增 `message-list > bubble-right` 嵌套样例（`tests/unit/test_t0387_cs_read_frame_messages.py:343-348`、`:370-374`）；删该跳过语句后 `test_cs_messages_js_returns_only_message_containers` RED（变异 M3）。
- t0387_gen_f0004：修不彻底（minor，不阻断）。`CdpError`（`src/backend/cbrowser/agent_executor/session.py:846`）与 `exceptionDetails`（`:849`）路径已补 `logger.debug`；`context_id is None`（`:832`）与 `value is None`（`:854`）两条跳过路径仍无日志。固定 `worldName`（`:827`）不构成 CDP 层面的 world 复用保证（协议无复用语义，`progress.md:41` 的「复用同一 world」未给证据），上下文累积风险维持原 minor 判定，不升级。
- t0387_gen_f0005：已消除。`docs/tasks/t0387_taobao_cs_read_frame_messages/task.md:51` 声明改为「AC-0001 控制器 fake CDP + node stub DOM；AC-0002 handler 级 fake session；AC-0003/0004/0005/0006 handler 与纯函数；AC-0007 node stub DOM」，与 `tests/unit/test_t0387_cs_read_frame_messages.py:104-147`（fake CDP）、`:164-215`（handler）、`:303-308`（纯函数）、`:370-448`（node）一致。

### t0387_gen_f0006 - passport 落地熔断信号被通用风控扫描改判为 captcha，不满足 AC-0003 的 signal=login_wall

- 严重度：important
- 锚点：AC-0003「落在 `passport.jd.com` 时以风控熔断（`RiskBlockedError`，`signal=login_wall`）终止，不返回已登录结果」
- 位置：`src/backend/cbrowser/agent_executor/sites/jd.py:81-83`；`src/backend/cbrowser/agent_executor/sites/runtime.py:106-112`、`:759-762`；测试 `tests/unit/test_t0387_cs_read_frame_messages.py:234-245`
- 问题：`_wait_for_landing` 识别到 passport host 后调用通用 `ctx.assert_no_risk()`，信号由 `detect_risk_signal(page_snapshot_text())` 按 `_RISK_PATTERNS` 顺序取首个命中，而 `captcha`（`验证码|滑块|captcha|...`）排在 `login_wall`（`passport\.|二次登录|...`）之前。真实 `https://passport.jd.com/new/login.aspx` 首屏正文含「获取验证码」（本机拉取该页正文：「京东-欢迎登录 … 获取验证码 …」），故 `page_snapshot_text` 命中 captcha，`jd status` 抛 `RiskBlockedError(signal="captcha")` 而非 AC 要求的 `login_wall`。用 `FakeSession` 复现：`body="京东登录 请输入验证码登录"` 时 `signal='captcha'`，`body=""` 时才是 `signal='login_wall'`。现有用例只给空 body（`:234-245`），恰好绕开真实登录页的 captcha 文案，断言 `signal == "login_wall"` 属假绿：不覆盖真实输入。
- 影响：下游按 signal 区分「二次登录墙」与「验证码」处置；真实落地会被归为 captcha，与 AC 及 spec「`passport.jd.com` 二次登录墙立即熔断」的分类不符。
- 建议：passport 分支不再走通用文本扫描，直接 `raise ctx.risk_error("login_wall", ...)`（同文件 `jd.py:325-331` 的 `_assert_not_passport` 既有写法）；并让 passport 落地用例的页面正文带上「获取验证码」等真实文案，断言信号仍为 `login_wall`。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。node 执行 `_CS_MESSAGES_JS` 只返回容器文本且嵌套容器只计一次（`test_cs_messages_js_returns_only_message_containers`，变异 M3 RED）；handler 用例证明主帧空时按帧序取子帧容器文本且不调 snapshot（`test_cs_read_uses_child_frame_containers_not_snapshot_chrome`，变异 M2 RED）。
- AC-0002：TICK-VALID，re_verified。`test_cs_read_keeps_main_frame_priority` 仅返回主帧文本（变异 M8 强制混入子帧 RED）、`test_cs_read_without_any_message_container_returns_empty` 返回 `[]` 不抛异常。
- AC-0003：TICK-VOID，re_verified。`passport.jd.com` 直接落地已能即时熔断（变异 M1 RED），但真实登录页正文含「获取验证码」，通用风控扫描先命中 `captcha`，`signal` 不是 AC 要求的 `login_wall`（f0006）。
- AC-0004：TICK-VALID，re_verified。`test_jd_cart_list_skips_entries_without_sku` 断言 sku 为 `["2002","1001"]` 且正常条目 name/price/count 保持原值（变异 M4 删跳过 RED）。
- AC-0005：TICK-VALID，re_verified。`test_taobao_status_requires_tracknick_cookie` / `test_taobao_status_requires_clean_body` 均返回 `logged_in=false`（变异 M5 删 tracknick 判据 RED）。
- AC-0006：TICK-VALID，re_verified。`test_wangwang_path_segment_anchor` 覆盖 `/222/chat` 命中、`/1222/chat` 不命中、非 wangwang host 不命中（变异 M6 删 path-segment 判据 RED）。
- AC-0007：TICK-VALID，re_verified。node 执行 `_SEARCH_DOM_JS` 六场景得 `["111","2222222222","3333333333","","",""]`（变异 M7 depth 3→1 RED）。

coverage = 7 / 7

### 本轮提示（不进 finding 表）

- 本轮重跑 `pytest tests/unit/test_t0387_cs_read_frame_messages.py tests/unit/test_t0382_domestic_ecommerce_sites.py -q`：55 passed；`tests/unit` 收集 672。
- `extract_in_child_frames` 对跨进程 iframe（OOPIF）在父 session 上 `Page.createIsolatedWorld` 是否可用仍未经核实；不可用时真实客服窗静默读空（与风险 1 同向），建议实机验收或 spike 确认。
- `frontend_test` 下限 837 对实测 844、`e2e` 下限 8 对实测 13 的基线漂移仍在，不属本 task 范围。

本轮新发现：1 条（1 important）

verdict: FAIL

## Round 3 (2026-12-14T06:27:59+08:00)

reviewed_scope: 35cdc437bf7c2148

### 前轮 finding 复核

- t0387_gen_f0001：已消除。`src/backend/cbrowser/agent_executor/sites/jd.py:66-99` 新增 `_wait_for_landing`，`_status`（`:114`，warmup=False）落地即判 host；`tests/unit/test_t0387_cs_read_frame_messages.py:234-248` 改为直接落地（`load_redirect_url` 在首次 `location.href` 读取即生效，`tests/unit/test_t0382_domestic_ecommerce_sites.py:174-180`）并断言 `signal == "login_wall"`。本机变异：删除 passport 分支（回退 `wait_for_host` 语义）→ 该用例 15.7s 以 `SiteError: step_timeout (last url='https://passport.jd.com/new/login.aspx')` RED；AC-0003 口径改写与用户确认留痕见 `progress.md:37`，drift 不计。
- t0387_gen_f0002：已消除。`scripts/check_gate_count.py:14` 与 `docs/blueprint/testing.md:66` 均为 672；本机 `pytest tests/unit --collect-only -q` 收集 672，`.scratch/gate_evidence/junit/unit.xml` 的 `<testcase>` 元素实测 672（`tests` 属性 706 含 34 条 subtest 记录，`check_gate_count.py:38` 只数 `testcase`，故不存在 subtest 膨胀余量），下限等于实测，fail-closed 生效。
- t0387_gen_f0003：已消除。`src/backend/cbrowser/agent_executor/sites/taobao.py:364` 跳过内含匹配容器的外层容器；node 树形 stub DOM 含 `message-list > bubble-right` 嵌套样例（`tests/unit/test_t0387_cs_read_frame_messages.py:346-351`）。本机变异删除该 `continue` → `test_cs_messages_js_returns_only_message_containers` RED（`['…','嵌套消息','嵌套消息']`）。
- t0387_gen_f0004：已消除。四条跳过路径均有 `logger.debug`：`session.py:832-836`（无 executionContextId）、`:846-847`（`CdpError`）、`:849-851`（页面异常）、`:854-856`（null 值），含 `frame_id`。world 复用主张的 CDP 语义不准确（见本轮提示），但不缓存的选择本身对现状可接受，不重开 finding。
- t0387_gen_f0005：已消除。`docs/tasks/t0387_taobao_cs_read_frame_messages/task.md:51` 声明与测试分层一致：fake CDP 子帧枚举（`test_t0387…:104-147`）、handler 级 cs-read（`:164-215`）、纯函数（`:306-311`）、node 执行（`:373-451`）。
- t0387_gen_f0006：已消除。`jd.py:81-89` 在 passport host 命中时直接 `raise ctx.risk_error("login_wall", …)`，不再经 `assert_no_risk()` 的 `_RISK_PATTERNS` 顺序；用例正文加入真实登录页文案「扫码安全登录 获取验证码 用户名登录」（`:241`）。本机把该分支回退为 `await ctx.assert_no_risk()` → 用例 RED，`assert 'captcha' == 'login_wall'`，证明「host 判定优先于 captcha 文本」已被测试钉住。

### t0387_gen_f0007 - jd 落地轮询出现第三份同形实现，超时语义与框架 helper 分叉

- 严重度：minor
- 锚点：架构与可维护性（同形逻辑散落、错误分类分叉）
- 位置：`src/backend/cbrowser/agent_executor/sites/jd.py:66-99`、`:340-369`、`src/backend/cbrowser/agent_executor/sites/runtime.py:719-743`
- 问题：`_wait_for_landing` 与既有 `SiteContext.wait_for_host` 逻辑几乎一致（同样的 `urlsplit` host 比较、同样的 `poll_interval` 轮询、同样的 15s 截止），仅多一个 passport 分支；同文件 `_open_cs` 已是第二份同类循环。三份实现已经分叉：`wait_for_host` 要求 scheme 为 http/https 且报错文案为「did not leave about:blank」，`_wait_for_landing` 不校验 scheme、报错为「did not reach … (last url=…)」、`_open_cs` 另有 `polls >= 200` 计数上限。后续若调整宿主判定（如新增风控 host 或改超时口径）必须三处同改，漏改即产生同类但文案/时限不同的失败路径。
- 建议：把「落地即判定」下沉为 `SiteContext.wait_for_host(..., abort_hosts={"passport.jd.com"})` 或共享的 `_poll_landing` helper，`jd` 三处调用点共用同一实现与错误文案。

### 本轮提示（不进 finding 表）

- `jd` 的 warmup 分支（`_open(..., warmup=True)`，供 search 首跳 / detail / cs-open 使用）仍走 `ctx.warmup_then_navigate` → `wait_for_host`，目标页直接落到 `passport.jd.com` 时依旧是 15s `step_timeout` 而非 `login_wall`。这些行本轮未改动、AC-0003 只约束 `status`，故不进表；若后续要把「passport 立即熔断」扩到全站，需连同 `warmup_then_navigate` 一起改。
- `progress.md:41` 记「同一帧重复调用复用同一 world」与 CDP 语义不符（`Page.createIsolatedWorld` 每次调用分配新的 executionContextId，`worldName` 仅是标签）。因 `cs-read` 每动作只枚举一次子帧，不做缓存的决定仍成立，仅叙述需更正。
- `extract_in_child_frames` 对跨进程 iframe（OOPIF）在父 session 上 `Page.createIsolatedWorld` 是否可用仍未核实；不可用时真实客服窗静默读空（与风险 1 同向），建议实机验收或 spike 确认，不在本 task 阻断。
- `frontend_test` 下限 837 对实测 844、`e2e` 下限 8 对实测 13 的基线漂移仍在，不属本 task 范围。
- 门禁证据复核：`.scratch/gate_evidence/manifest.json` `all_passed=true`，`contract` 417 / `unit` 672 / `integration` 23 / `e2e` 13 与 `frontend_test` 844 的计数均与 `logs/*.log` 的 `gate …` 行一致；本机重跑 `test_t0387` + `test_t0382` 55 passed。

本轮新发现：1 条（1 minor）

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_child_frame_evaluation_skips_main_and_broken_frames` 断言 `contextId` 序列 `[102,104,103]`（`session.py:820` 的 `frames[1:]` 排除主帧、`_walk_frame_tree` 前序 = DOM 顺序）且坏帧跳过；`test_cs_read_uses_child_frame_containers_not_snapshot_chrome` 返回 `["买家消息你好","卖家消息在的"]` 并断言未调用 `snapshot`；node 用例只返回容器文本、chrome 文案不入列。变异 M-D（删子帧读取）与该用例 RED，M-C（删嵌套跳过）与 node 用例 RED。
- AC-0002：TICK-VALID，re_verified。`test_cs_read_keeps_main_frame_priority` 只返回 `["主帧消息"]`（子帧有值也不混入），`test_cs_read_without_any_message_container_returns_empty` 返回 `[]` 不抛异常；两用例在本机重跑中通过。
- AC-0003：TICK-VALID，re_verified。`test_jd_status_user_conjunct_alone_marks_logged_in` 断言 `logged_in=True` / `has_pin_cookie=False` / `user="京东用户"`，pin-only 由 `test_jd_status_cart_and_cs_send_handlers` 覆盖；passport 落地变异两向均 RED：M-A 回退通用风控 → `signal='captcha'`，M-B 删分支 → `step_timeout`。
- AC-0004：TICK-VALID，re_verified。`test_jd_cart_list_skips_entries_without_sku` 断言 sku 为 `["2002","1001"]` 且正常条目 name/price/count 原值；变异 M-F 删跳过语句 → 用例 RED（空 sku 行出现）。
- AC-0005：TICK-VALID，re_verified。`test_taobao_status_requires_tracknick_cookie` 与 `test_taobao_status_requires_clean_body` 均返回 `logged_in=False`；变异 M-G 删正文判据 → 后者 RED。
- AC-0006：TICK-VALID，re_verified。`test_wangwang_path_segment_anchor` 覆盖 `/222/chat` 命中、`/1222/chat` 不命中、非 wangwang host 不命中、`seller` path-segment 命中、查询值不误配；变异 M-H 删 path-segment 判据 → 用例 RED。
- AC-0007：TICK-VALID，re_verified。node 执行 `_SEARCH_DOM_JS` 六场景得 `["111","2222222222","3333333333","","",""]`（href 优先、card 自身/grandparent 命中、超三层与 5 位数字不取）；变异 M-E 把 `depth < 3` 改 `depth < 2` → 索引 2 变 `''`，用例 RED。

coverage = 7 / 7

verdict: PASS

## Round 4 (2026-12-14T06:46:30+08:00)

reviewed_scope: 3adb276480027011

### 前轮 finding 复核

- t0387_gen_f0001：已消除。`jd._open` 非 warmup 分支改走 `ctx.wait_for_host(..., abort_hosts=_JD_ABORT_HOSTS)`（`src/backend/cbrowser/agent_executor/sites/jd.py:76-78`），passport 落地在轮询内直接 `risk_error("login_wall")`（`src/backend/cbrowser/agent_executor/sites/runtime.py:740-742`），不再依赖通用文本扫描；本机变异 M2（`_open` 去 abort_hosts）→ `test_jd_status_passport_landing_blocks_instead_of_logging_in` 以 15.3s `step_timeout` RED。AC-0003 口径改写的用户确认留痕（`progress.md:37`）仍在。
- t0387_gen_f0002：已消除。`scripts/check_gate_count.py:14` 与 `docs/blueprint/testing.md:66` 均为 672；`.scratch/gate_evidence/junit/unit.xml` 的 `<testcase` 以 `grep -o | wc -l` 实测 672，下限等于实测，fail-closed 有效。
- t0387_gen_f0003：已消除。`src/backend/cbrowser/agent_executor/sites/taobao.py:361-367` 跳过内含匹配容器的外层元素；node 树形 stub DOM 含 `message-list > bubble-right` 嵌套样例（`tests/unit/test_t0387_cs_read_frame_messages.py:345-351`）。本机变异 M6（删该 `continue`）→ `test_cs_messages_js_returns_only_message_containers` RED。
- t0387_gen_f0004：已消除。四条跳过路径均有含 `frame_id` 的 `logger.debug`：`src/backend/cbrowser/agent_executor/session.py:832-836`（无 executionContextId）、`:848-850`（`CdpError`）、`:851-855`（页面异常）、`:857-859`（null 值）。
- t0387_gen_f0005：已消除。`docs/tasks/t0387_taobao_cs_read_frame_messages/task.md:51` 的声明与测试分层一致：fake CDP 子帧枚举（`tests/unit/test_t0387_cs_read_frame_messages.py:104-147`）、handler 级 cs-read（`:164-215`）、纯函数（`:305-311`）、node 执行（`:372-450`）。
- t0387_gen_f0006：已消除。passport 熔断信号改由 `abort_hosts` 直接给出，不再经 `_RISK_PATTERNS` 顺序；本机变异 M5（abort 分支改为 `await self.assert_no_risk()`）→ 该用例 `signal` 由 `login_wall` 变 `captcha`，RED。用例正文仍含「获取验证码」（`:240`），host 判定优先于文本扫描已被钉住。
- t0387_gen_f0007：已消除。`jd.py` 内 `_wait_for_landing` 与 CS 专用轮询已删除（`grep` 无残留），`_open` 与 `_open_cs` 共用 `SiteContext.wait_for_host`（`runtime.py:719-753`），JD 落地等待只剩一份实现。本机变异 M1（`_open_cs` 去 abort_hosts）→ `test_jd_cs_passport_wall_blocks` 以 15.4s `step_timeout` RED；M3（删 runtime abort 分支）→ 两条 passport 用例同时 RED。CS 语义逐项核对：超时错误码仍为 `step_timeout`、passport 优先于目标 host 的判定顺序不变、`polls >= 200` 上限删除无实际影响（200 × 0.25s = 50s > 15s deadline）、首读即判与 `poll_interval` 节奏一致；仅超时文案由 CS 专用改为 `wait_for_host` 通用文案，见本轮提示，不构成行为回退。

### t0387_gen_f0008 - pin-only 分支未断言 `has_pin_cookie` / `user`，硬编码 False 变异存活

- 严重度：minor
- 锚点：AC-0003「`has_pin_cookie` / `user` 如实反映单一判据」（断言补强，非行为缺陷）
- 位置：`src/backend/cbrowser/agent_executor/sites/jd.py:93`；`tests/unit/test_t0382_domestic_ecommerce_sites.py:985-989`；`tests/unit/test_t0387_cs_read_frame_messages.py:220-230`
- 问题：user-only 分支有完整断言（`has_pin_cookie=False`、`user="京东用户"`），但 pin-only 分支只断言 `logged_in=True`——`test_jd_status_cart_and_cs_send_handlers` 用默认 cookie（含 `pin=`）且无用户元素，未断言 `has_pin_cookie=True` 与 `user=""`。本机把 `"has_pin_cookie": "pin=" in cookie` 变异为常量 `False`，上述两用例仍全绿，说明 AC 该子句在 pin-only 分支未被测试钉住。实现本身正确（`:93` 按 cookie 实时取值），属断言覆盖缺口。
- 建议：在 pin-only 用例补 `assert result["has_pin_cookie"] is True` 与 `assert result["user"] == ""`，使该字段变异可被捕获。

### 本轮提示（不进 finding 表）

- `_open_cs` 统一到 `wait_for_host` 后，超时文案为「page did not leave about:blank for host 'jdcs.jd.com' …（last url=…）」：页面已离开 about:blank 但落到非 jdcs host 时措辞不准确；错误码仍 `step_timeout` 且带 last url，诊断可用，仅文案瑕疵。
- `_open_cs` 现在接受 `*.jdcs.jd.com` 子域（`wait_for_host` 的 `endswith("." + expected_host)`），而 `_cs_open` 新窗口校验（`jd.py:377`）与 `_jdcs_pid_matches`（`:385-390`）仍要求精确 host；若 JD 真用子域承载客服窗，会出现 `cs-read` 可读、`cs-send` 无法 adopt 的口径不一致。无证据表明存在该子域，仅提示统一口径。
- warmup 分支（search 首跳 / detail / cs-open）仍走 `warmup_then_navigate` → `wait_for_host` 未传 abort_hosts，passport 落地仍为 15s `step_timeout`；AC-0003 只约束 `status`，与 Round 3 判断一致，不在本 task 扩范围。
- `extract_in_child_frames` 对跨进程 iframe（OOPIF）在父 session 上 `Page.createIsolatedWorld` 是否可用仍未核实；不可用时真实客服窗静默读空（与风险 1 同向），建议实机验收或 spike 确认，不在本 task 阻断。
- `progress.md:41` 关于「同一帧复用同一 world」的叙述仍与 CDP 语义不符（Round 3 已提示），不影响实现。
- 门禁证据复核：`.scratch/gate_evidence/manifest.json` `all_passed=true`，unit 672 / contract 417 / integration 23 / e2e 13 / frontend_test 844 与 `logs/*.log` 的 `gate …` 行一致；manifest mtime 06:39 晚于全部代码与测试改动（`jd.py` 06:33、`runtime.py` 06:32、测试 06:34），final 内容确已复跑。本机重跑 `test_t0387` + `test_t0382` 55 passed。

本轮新发现：1 条（1 minor）

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_cs_read_uses_child_frame_containers_not_snapshot_chrome` 返回 `["买家消息你好","卖家消息在的"]` 且断言未调 `snapshot`；node 用例 `test_cs_messages_js_returns_only_message_containers` 只返回容器文本（chrome 文案不入列），变异 M6（删嵌套跳过）RED。
- AC-0002：TICK-VALID，re_verified。`test_cs_read_keeps_main_frame_priority` 只返回 `["主帧消息"]`，`test_cs_read_without_any_message_container_returns_empty` 返回 `[]` 不抛异常；两用例本机重跑通过。
- AC-0003：TICK-VALID，re_verified。`test_jd_status_user_conjunct_alone_marks_logged_in` 断言 `logged_in=True` / `has_pin_cookie=False` / `user="京东用户"`；pin-only 的 `logged_in=True` 由 `test_jd_status_cart_and_cs_send_handlers` 覆盖（`has_pin_cookie` / `user` 断言缺口见 f0008，minor）；passport 落地两向变异 RED（M2 `step_timeout`、M5 `captcha`）。
- AC-0004：TICK-VALID，re_verified。`test_jd_cart_list_skips_entries_without_sku` 断言 sku 为 `["2002","1001"]` 且正常条目 name/price/count 原值（`jd.py:248-258` 的跳过分支）。
- AC-0005：TICK-VALID，re_verified。`taobao._status` 为 `"tracknick=" in cookie and "亲，请登录" not in body`（`taobao.py:96`）；`test_taobao_status_requires_tracknick_cookie` 与 `test_taobao_status_requires_clean_body` 均返回 `logged_in=False`。
- AC-0006：TICK-VALID，re_verified。`test_wangwang_path_segment_anchor` 覆盖 `/222/chat` 命中、`/1222/chat` 不命中、非 wangwang host 不命中、tmall `s9` path-segment 命中；`_wangwang_matches` 以 path segment 集合等值匹配（`taobao.py:466`、`:479-483`）。
- AC-0007：TICK-VALID，re_verified。node 执行 `_SEARCH_DOM_JS` 六场景得 `["111","2222222222","3333333333","","",""]`（href id 优先、card 自身/祖父命中、超三层不取、5 位数字不取、无匹配为空），`test_taobao_search_spm_ancestor_js_scenarios` 断言 item_id 序列与 href/title。

coverage = 7 / 7

verdict: PASS

## Round 5 (2026-12-14T07:05:37+08:00)

reviewed_scope: 10aa24bb40a784fc

### 前轮 finding 复核

- t0387_gen_f0001：已消除。`src/backend/cbrowser/agent_executor/sites/jd.py:76-78` 的非 warmup 分支经 `ctx.wait_for_host(..., abort_hosts=_JD_ABORT_HOSTS)`，`src/backend/cbrowser/agent_executor/sites/runtime.py:740-742` 在 passport host 命中时直接 `risk_error(signal)`；本机删 `abort_hosts`（探针 A6）→ `test_jd_status_passport_landing_blocks_instead_of_logging_in` 以 15.4s `step_timeout` RED。AC 口径改写的确认留痕仍在 `progress.md`。
- t0387_gen_f0002：已消除（基线不再有 256 例余量）。`scripts/check_gate_count.py:14` 与 `docs/blueprint/testing.md:66` 均为 672；本轮新增用例后实测 673，产生 1 例余量，按同类但幅度极小另立 f0009（minor）。
- t0387_gen_f0003：已消除。`src/backend/cbrowser/agent_executor/sites/taobao.py:361-367` 仍跳过内含匹配容器的外层元素；本机删除该 `continue`（探针 A1）→ `test_cs_messages_js_returns_only_message_containers` RED。
- t0387_gen_f0004：已消除。`src/backend/cbrowser/agent_executor/session.py:832-836` / `:848-850` / `:852-855` / `:857-859` 四条跳过路径均带 `frame_id` 的 `logger.debug`，本轮文件内容未变。
- t0387_gen_f0005：已消除。`docs/tasks/t0387_taobao_cs_read_frame_messages/task.md:51` 声明的分层与 `tests/unit/test_t0387_cs_read_frame_messages.py` 的 fake CDP（`:104-147`）、handler（`:164-215`）、纯函数（`:306-311`）、node（`:373-451`）一致。
- t0387_gen_f0006：已消除。passport 熔断信号由 `abort_hosts` 映射直接给出，不经 `_RISK_PATTERNS` 文本顺序；用例正文含「扫码安全登录 获取验证码 用户名登录」（`tests/unit/test_t0387_cs_read_frame_messages.py:252`）仍断言 `signal == "login_wall"`，本轮通过。
- t0387_gen_f0007：已消除。`grep` 确认 `jd.py` 内 `_wait_for_landing` 与 `polls >= 200` 无残留，`_open`（`:76-78`）与 `_open_cs`（`:311-313`）共用 `SiteContext.wait_for_host`。
- t0387_gen_f0008：已消除。新增 `test_jd_status_pin_cookie_alone_marks_logged_in`（`tests/unit/test_t0387_cs_read_frame_messages.py:233`）在 `session.cookie="pin=fakeuser"`、无用户元素的 pin-only 场景断言 `logged_in=True` / `has_pin_cookie=True` / `user=""`。本机三向变异均使该用例单独 RED：`has_pin_cookie` 改常量 `False`（`assert False is True`，`:241`）、`user` 改非空兜底（`assert 'fallback' == ''`，`:242`）、`logged_in` 改 `bool(user)`（`assert False is True`，`:240`）；同文件其余 14 例保持绿，证明断言真实钉住字段语义而非同义恒真。

### t0387_gen_f0009 - 新增用例后 unit 门禁下限未同步，新断言可被删除而不触发门禁

- 严重度：minor
- 锚点：范围「同步门禁用例数基线（`scripts/check_gate_count.py` 与 `docs/blueprint/testing.md`）」；`docs/blueprint/testing.md:61` 规定「测试集合增删时须同步更新」
- 位置：`scripts/check_gate_count.py:14`、`docs/blueprint/testing.md:66`、`tests/unit/test_t0387_cs_read_frame_messages.py:233`
- 问题：新增 pin-only 用例后 unit 实测 673（本机 `pytest tests/unit --collect-only -q` = 673；`.scratch/gate_evidence/junit/unit.xml` 的 `<testcase>` = 673；`logs/unit.log` 并行 672 passed + serial 1 passed），两处下限仍为 672。删除该新增用例后计数回到 672 即等于下限，`check_gate_count.py` 仍判通过，新增的 AC-0003 字段断言失去门禁兜底。幅度仅 1 例，不掩盖系统性漏跑，故非阻断。
- 建议：把 `unit` 下限同步为 673（`scripts/check_gate_count.py:14` 与 `docs/blueprint/testing.md:66`）；若项目改用「下限保持在实测之下的安全边界」口径，则在 `testing.md` 写明该口径，避免后续轮次反复。

### 本轮提示（不进 finding 表）

- 门禁证据复核：`.scratch/gate_evidence/manifest.json` `all_passed=true`（mtime 06:53:42 晚于 `jd.py` 06:48:45 与测试 06:48:38），unit 673 / contract 417 / integration 23 / e2e 13 / frontend_test 844 与 `logs/*.log` 的 `gate …` 行一致；本机复跑 `test_t0387_cs_read_frame_messages.py` 15 passed，`test_t0387` + `test_t0382` 56 passed。
- `src/backend/cbrowser/agent_executor/sites/jd.py` mtime 晚于 Round 4 报告时刻，但本轮变异点（abort_hosts、`has_pin_cookie`、`user`、cart 跳过）与 Round 4 报告的 `file:line` 内容逐处一致，未发现行为差异；指纹 `10aa24bb40a784fc` 与当前 worktree 相符（本机重算一致）。
- `extract_in_child_frames` 对跨进程 iframe（OOPIF）在父 session 上 `Page.createIsolatedWorld` 是否可用仍未核实；不可用时真实客服窗静默读空（与风险 1 同向），建议实机验收或 spike 确认，不在本 task 阻断。
- warmup 分支（search 首跳 / detail / cs-open）仍走 `warmup_then_navigate` → `wait_for_host` 未传 `abort_hosts`，passport 落地仍为 15s `step_timeout`；AC-0003 只约束 `status`，沿用 Round 3/4 判断，不扩范围。
- `progress.md` 关于「同一帧复用同一 world」的叙述与 CDP 语义不符（Round 3 已提示），不影响本轮结论。
- `frontend_test` 下限 837 对实测 844、`e2e` 下限 8 对实测 13 的基线漂移仍在，不属本 task 范围。

本轮新发现：1 条（1 minor）

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_cs_read_uses_child_frame_containers_not_snapshot_chrome` 返回 `["买家消息你好","卖家消息在的"]` 且断言未调 `snapshot`；`test_cs_messages_js_returns_only_message_containers` 只返回容器文本（探针 A1 删嵌套跳过 RED）；`test_child_frame_evaluation_skips_main_and_broken_frames` 断言 `contextId` 序列 `[102,104,103]` 并跳过坏帧。
- AC-0002：TICK-VALID，re_verified。`test_cs_read_keeps_main_frame_priority` 只返回 `["主帧消息"]`；`test_cs_read_without_any_message_container_returns_empty` 返回 `[]` 不抛异常；本机重跑通过。
- AC-0003：TICK-VALID，re_verified。新增 `test_jd_status_pin_cookie_alone_marks_logged_in`（`:233`）在 pin-only 场景断言 `logged_in=True` / `has_pin_cookie=True` / `user=""`，本机 `has_pin_cookie` 常量 False、`user` 非空兜底、`logged_in` 改 `bool(user)` 三向变异均使该用例单独 RED；passport 落地删 `abort_hosts`（探针 A6）→ 15.4s `step_timeout` RED，用例正文含「获取验证码」仍断言 `signal=login_wall`；user-only 用例断言 `has_pin_cookie=False` / 昵称原值。
- AC-0004：TICK-VALID，re_verified。`test_jd_cart_list_skips_entries_without_sku` 断言 sku `["2002","1001"]` 且正常条目 name/price/count 原值；本机删跳过分支（探针 A2）→ RED。
- AC-0005：TICK-VALID，re_verified。`test_taobao_status_requires_tracknick_cookie` 与 `test_taobao_status_requires_clean_body` 均返回 `logged_in=False`；本机删正文判据（探针 A3）→ `test_taobao_status_requires_clean_body` RED。
- AC-0006：TICK-VALID，re_verified。`test_wangwang_path_segment_anchor` 覆盖 `/222/chat` 命中、`/1222/chat` 不命中、非 wangwang host 不命中、tmall `s9` 命中、查询值不误配；本机删除 path-segment 集合匹配（探针 A4）→ RED。
- AC-0007：TICK-VALID，re_verified。node 执行 `_SEARCH_DOM_JS` 六场景得 `["111","2222222222","3333333333","","",""]`（href id 优先、card 自身/祖父命中、超三层不取、5 位数字不取、无匹配为空）；本机 `depth < 3` 改 `depth < 2`（探针 A5）→ 该用例 RED。

coverage = 7 / 7

verdict: PASS
