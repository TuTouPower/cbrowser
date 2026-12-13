# Task review t0384（reviewer_focus: 测试）

- task：`t0384_overseas_utility_sites_cli`
- spec：`docs/tasks/t0384_overseas_utility_sites_cli/task.md`
- diff_anchor：`88efea4ad2af07116b80f73bc713e262ea6bdf8c`
- target：`git diff 88efea4ad2af07116b80f73bc713e262ea6bdf8c`
- round：1
- reviewed_at：2026-12-13T22:54:57+08:00

reviewed_scope: 7892df3cf063ef79

## Findings

### t0384_test_f0001 - traffic 订阅脱敏测试不判别脱敏机制本身，plan 字段行内订阅可泄漏

- 严重度：important
- 锚点：AC-0003「强制脱敏剔除全部客户端订阅 URL（原始页面含订阅链接时输出 JSON 绝不出现订阅明文）」
- 位置：`tests/unit/test_t0384_overseas_utility_sites.py:221`、`src/backend/cbrowser/agent_executor/sites/flower.py:55`
- 问题：样本把订阅放在独立一行（test:225），结构化提取天然丢弃该行。reviewer 探针：将 `flower.redact_sensitive_text` 换为恒等函数后 `parse_traffic(样本)` 输出不变，`ss://`/`token=` 仍不在 blob 中，本测试仍过——即删除 `parse_traffic` 的脱敏调用（flower.py:56）全部测试保持绿。唯一自由文本字段 `plan`（flower.py:66）捕获整行：探针样本 `套餐名称：PlanX ss://… https://…?token=sekret` 在恒等脱敏下 plan 原样含两条订阅明文，真实脱敏下为 `[redacted]`。AC 点名的「强制脱敏」机制无判别证据，现有断言只证明结构化提取丢弃独立行。
- 建议：样本改为订阅与套餐名同行（或对 plan 行内订阅加一例），断言 plan 及整体 JSON 无 `ss://` 与 `token` 且流量字段仍正确；使删脱敏调用探针被杀。

### t0384_test_f0002 - 登录凭据注入成功路径与零回显断言不完整：VCC 登录成功零覆盖，Flower 密码输入未断言

- 严重度：important
- 锚点：AC-0002「所有凭据来源均通过可配置参数注入且零明文回显」；范围 FlowerCloud `login`「零明文落盘与回显」
- 位置：`tests/unit/test_t0384_overseas_utility_sites.py:316`、`tests/unit/test_t0384_overseas_utility_sites.py:351`、`src/backend/cbrowser/agent_executor/sites/vcc.py:172`、`src/backend/cbrowser/agent_executor/sites/flower.py:122`
- 问题：①VCC `login` 仅测 Turnstile 拒绝（test:316-325）；成功路径（邮箱/密码 ref 定位与输入 vcc.py:196-211、TOTP/邮箱码二步 vcc.py:212-228）无任何测试调用，删成功路径输入或二步逻辑全绿。②Flower 登录成功例只断言邮箱输入与登录点击（test:363-364），未断言密码输入。reviewer 探针：令 `input_ref` 跳过密码 ref（`r-pass`）后登录仍返回 `logged_in: True`，且 test:363-364 两条断言仍成立——Fake 的 `click` 遇「登录」即置 `login_form=False`（test:98-99），与密码是否输入无关。③两例均为 handler 直调、无 capsys/结果断言，密码与用户名不出现在返回值/输出的「零明文回显」子句无证据（仅确认凭据被送入 Fake 会话）。
- 建议：补 VCC 登录成功例（Turnstile absent/passed 时断言邮箱、密码输入 ref 与值、二步码路径、最终 `logged_in`）；Flower 例补 `("input", ("r-pass", "p1-secret"))` 一条；两例的返回值/json 序列化均断言不含密码明文。

### t0384_test_f0003 - AC-0001 注册绑定缺失：flower 网络策略、双站 schema 与 profile 必填未断言

- 严重度：minor
- 锚点：AC-0001「两站网络策略均为 `overseas_proxy`；所有子命令可通过 `site schema` 自省、强制要求显式 `--profile`」
- 位置：`tests/unit/test_t0384_overseas_utility_sites.py:195`
- 问题：test:198 只断言 vcc 的 `network_policy`，flower（test:202-203）仅断言动作名；无 `schema vcc/flower` CLI 自省断言，无缺 `--profile` 时 `profile_required` 的本 task 用例（对照 t0383 同类套件有五站 schema 循环与 profile 例）。reviewer 探针复核行为本身成立：`schema vcc/flower` 均 code=0 且动作集与注册集一致，缺 `--profile` 两站均 `profile_required`，两站策略均为 `overseas_proxy`，`list` code=0。仅缺回归绑定，变异（flower 策略改错、schema 序列化回归）本套件无感。
- 建议：registry 例补 flower 策略断言；补双站 `schema` 动作名与注册集一致断言及至少一例双站 `profile_required`。

### t0384_test_f0004 - cards reveal 门禁未断言零副作用，默认掩码接线未被判别

- 严重度：minor
- 锚点：AC-0002「`--reveal-detail --confirm` 强制校验且脱敏日志不留痕」「默认仅输出掩码卡号/有效期/CVV」
- 位置：`tests/unit/test_t0384_overseas_utility_sites.py:246`、`src/backend/cbrowser/agent_executor/sites/vcc.py:305`、`src/backend/cbrowser/agent_executor/sites/vcc.py:55`
- 问题：门禁例仅断言 `code != 0` 与错误码 `confirmation_required`（test:269-270）。两例共用同一 FakeSession（test:260-261），首例后未断言 `session.calls == []`/`fetched_urls == []`，门禁后移（先开页/验活/甚至点 Detail 再拒绝）同错误码仍过。reviewer 直调探针确认当前实现门禁时 `calls=[]`，行为成立、测试未钉。另默认路径掩码未测：`parse_cards_table`（vcc.py:55-73）调用三个掩码函数无直接断言，默认（无 `--reveal-detail`）handler/CLI 输出从未断言掩码值（`**/**`、`***`、`***1111`）；reveal 例的不可见性由框架 scrubber（敏感键整键脱敏 test:283）与已登记 secret 保证，`parse_cards_table` 改为透传原值时 reveal 例仍可过（到期日/CVV 在 reveal 路径被 secret 与敏感键遮蔽），默认路径才暴露。
- 建议：首例后补零调用断言（导航、fetch、click、input 均无）；补默认路径一例，断言 `cards[0]` 的卡号/到期日/CVV 为掩码值逐字。

### t0384_test_f0005 - orders 路由仅测 1/5，「五类」其余四类映射无证据

- 严重度：minor
- 锚点：范围「`orders` 支持五类订单」；spec 测试策略「五类订单路由映射」
- 位置：`tests/unit/test_t0384_overseas_utility_sites.py:286`、`src/backend/cbrowser/agent_executor/sites/vcc.py:24`
- 问题：路由断言仅 `consumption-history` 一例（test:304-306 断言行数据与 `/consumption-history` 出现在调用中）；`open-card`/`card-recharge`/`account-recharge`/`financial-details` 四条 `ORDER_ROUTES`（vcc.py:25-29）写错路径全绿。已确认有效部分：无效 kind 断言 `invalid_params` 且 `session.calls == []`（test:310-313）判别有效，登录墙 401→`login_wall` 映射（test:288-294）有效。
- 建议：对五类 kind 参数化断言各自路由出现在导航调用中，复用同夹具数据。

### t0384_test_f0006 - AC-0003 分支样本缺失：已取消行、services 成功接线、域名配置来源均未测

- 严重度：minor
- 锚点：AC-0003「`services` 仅保留有效服务并过滤已删除/已取消项」「支持通过参数或配置覆盖域名」
- 位置：`tests/unit/test_t0384_overseas_utility_sites.py:236`、`tests/unit/test_t0384_overseas_utility_sites.py:342`、`src/backend/cbrowser/agent_executor/sites/flower.py:19`
- 问题：过滤样本仅含 `有效的`/`Active`/`已删除` 三行（test:237-243），AC 点名的 `已取消` 与英文 `Cancelled` 无行；黑名单式实现（只排 `已删除`）可存活（当前白名单实现经探针过滤 `已取消`/`Cancelled` 均为空，行为成立）。`services` handler 成功路径（同源 fetch + 过滤 flower.py:187-194）无测试，仅测登录墙分支（test:342-348）。域名覆盖仅测参数来源（test:332），配置来源 `ctx.config.get_value("flower", "domain")`（flower.py:22）无测试，删除该分支全绿。
- 建议：样本补 `已取消` 与 `Cancelled` 两行断言过滤；补 `services` 成功例（Fake 提供服务行数据后断言仅有效行与 `service_id`）；补配置来源域名一例并断言导航至该域名。

### t0384_test_f0007 - 只读 handler 成功路径与分页大面积零覆盖（范围级）

- 严重度：minor
- 锚点：范围各子命令；AC-0002 登录过期映射子句（业务码 10111）
- 位置：`src/backend/cbrowser/agent_executor/sites/vcc.py:135`、`src/backend/cbrowser/agent_executor/sites/vcc.py:155`、`src/backend/cbrowser/agent_executor/sites/vcc.py:235`、`src/backend/cbrowser/agent_executor/sites/flower.py:157`、`src/backend/cbrowser/agent_executor/sites/flower.py:197`
- 问题：以下生产路径无测试调用，删改行为全绿（仅注册名被精确集断言存在）：vcc `status`（重定向/验活投影）、`balance` 成功取数（仅 `parse_balance` 纯函数与登录墙分支被测）、`recharges`、`daily-consume`、`notifications` 分页参数（page/pageSize/read）、`cards`/`orders` 翻页（`page > 1` vcc.py:316、386）、flower `overview` 提取、`traffic` handler 的无 `service_id` 自动发现（flower.py:201-206）。另登录墙映射仅测业务码 401（test:289），vcc.py:143 的 10111 与「未登录」消息映射无例（部署记录依赖 10111 映射）。均属范围级覆盖扩展，不单独阻断 AC-0001~0003 的已测子句。
- 建议：为各只读 handler 补成功例一例（Fake fetch 队列断言请求路径与字段投影），`notifications` 断言分页参数拼装；登录墙映射参数化 401/10111/未登录三例。

## 结论

- 改测方向复核：无（diff 仅新增 `tests/unit/test_t0384_overseas_utility_sites.py` 一个文件，无既有测试修改；危险模式扫描无 `.skip`/`.only`、恒真断言、注释断言、静默错误命中）。reviewer 已独立重跑套件 10 passed；变异探针在进程内完成、原文件未改。
- 本轮新发现：7 条（important 2、minor 5）
- 未进表的提示：掩码函数对非常规格式透传原值（`mask_card_number` 有效数字 ≤4 时返回原文本、`mask_expiry` 非 `MM/YY` 时返回原文本，test:211 反而钉住短片段透传），默认卡片表格为标准格式时不可达，属代码审查轴；`resolve_base` 被导入但未直接调用（test:18），其逻辑经 status handler 间接执行，不单独立项
- 总体判断：掩码函数逐字断言、reveal 真实 CLI stdout 脱敏（全 PAN 不在输出且敏感键 `[redacted]`）、Turnstile 零输入、401 登录墙映射、无效订单 kind 零调用、flower 参数域名与无效域名、services 白名单过滤、流量字段提取均判别有效；但 traffic 脱敏机制与登录凭据注入/零回显两处 AC 点名机制变异存活或零覆盖，FAIL
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。注册精确集与无资金动作断言（`tests/unit/test_t0384_overseas_utility_sites.py:195`）有效，reviewer 探针复核双站 schema code=0 动作集一致、缺 `--profile` 均 `profile_required`、两站策略均为 `overseas_proxy`、套件 10 passed（绑定缺失见 minor f0003）
- AC-0002：TICK-VOID，trust_prior。卡掩码函数、reveal 门禁错误码与真实 CLI stdout 全 PAN 不可见（test:209-218、246-283）、Turnstile 熔断零输入（test:316-325）均有效，但 VCC 登录成功注入零覆盖、零回显未断言、密码输入未钉（f0002），门禁零副作用与默认掩码接线未钉（f0004）
- AC-0003：TICK-VOID，trust_prior。参数域名覆盖/无效域名（test:328-339）、过滤函数（test:236-243）、流量字段（test:221-233）有效，但脱敏机制删调用探针存活（f0001），已取消行/services 成功接线/配置域名未测（f0006）
- AC-0004：TICK-VALID，trust_prior。[deploy] 依赖实施侧在指定测试环境按代理切换与还原规程执行的只读实测记录（结构化回执/熔断信封/proxy 还原核对），reviewer 无法离线独立复跑；生产代码 grep 无环境选择器硬编码

coverage = 1/4
建议合并前人工抽查 trust_prior 项

verdict: FAIL

## Round 2 (2026-12-13T23:01:02+08:00)

reviewed_scope: 27cc5727368b63b1

## Findings

本轮无新增编号 finding；前轮残留以原编号在「结论」复核段计（残留均按 minor）。

## 结论

- 前轮 finding 复核：
    - t0384_test_f0001（important）：已消除。新增 plan 同行 path-token 例 `tests/unit/test_t0384_overseas_utility_sites.py:234-237` 断言 token 不在输出且 `plan` 以套餐名开头；reviewer 变异探针：`redact_sensitive_text` 换恒等函数后 `parse_traffic` 的 plan 原样含 `https://x.example/link/AbC123tokenXYZ`，真实脱敏下为 `PlanX [redacted]`——删脱敏调用变异被该断言杀死。
    - t0384_test_f0002（important）：主体已消除，残留 minor。VCC 登录成功例（test:356-373）以精确结果 `{"logged_in": True}` 与 `("input", ("r-email","u1"))`/`("input", ("r-pass","p1-secret"))` 元组断言钉住注入，跳过密码输入变异被杀，结果 JSON 无密码明文；Flower 例补密码 tuple 与无明文断言（test:502-503）。残留：二步分支（`src/backend/cbrowser/agent_executor/sites/vcc.py:231-245` 的 TOTP/email_code 路径）无测试进入，成功例 URL 非 two-step，删除该分支套件保持绿，按条件分支覆盖缺口计 minor。
    - t0384_test_f0003（minor）：仍存在，未修。全文件无 flower `network_policy` 断言（仅 test:198 断言 vcc）、无 `schema` CLI 自省断言、无 `profile_required` 用例（grep 零命中，派审摘要所称 schema 循环与 profile 门禁不在 diff 中）。行为本身经 reviewer 探针复核成立：双站 `schema` 均 code=0 且动作集齐全、缺 `--profile` 双站均 `profile_required`、flower 策略为 `overseas_proxy`；仅缺回归绑定。
    - t0384_test_f0004（minor）：部分修复，残留 minor。默认掩码已补 handler 级判别例（test:407-421 逐字断言 `***1111`/`**/**`/`***`，`parse_cards_table` 透传变异被杀）；但 reveal 门禁零副作用断言仍缺，首例后（test:268-275）无 `session.calls == []` 断言，门禁后移至开页/验活之后同错误码仍过。行为经 R1 探针确认门禁时 `calls == []`。
    - t0384_test_f0005（minor）：已消除。五类 kind 参数化断言各自路由出现在调用中（test:424-442），任一 `ORDER_ROUTES` 路径写错被杀。
    - t0384_test_f0006（minor）：基本消除，残留 minor。过滤样本补 `已取消` 行（test:245）且断言排除（test:248），`services` 成功接线补齐（test:445-456），配置来源域名经 `resolve_base` 断言判别（test:480-486，删除配置分支返回默认域名必失败）。残留：英文 `Cancelled` 无样本行（reviewer 探针确认白名单实现过滤结果为空，行为成立）；配置来源只直测 `resolve_base`，未补 handler 导航断言。
    - t0384_test_f0007（minor）：部分修复，残留 minor。`status`/`balance` 成功取数（含 `sessionSecret` 不泄漏投影断言 test:388）/`recharges`/`daily-consume`/`notifications` 成功路径（test:376-404）、flower `overview` 与 `traffic` 无 `service_id` 自动发现（test:458-478 断言 `service_id == "42"`）均已覆盖。残留：业务码 10111 登录墙映射无例（reviewer 探针确认现行为映射为 `login_wall`）、`notifications` 分页参数未断言且 `fetched_urls` 全文件无断言、`cards`/`orders` 的 `page > 1` 分支无例、`status` 重定向分支无例。
- 改测方向复核：无（本轮仅在新增测试文件中追加用例，无既有测试预期被改；危险模式扫描无 `.skip`/`.only`、恒真断言、注释断言、静默错误命中；新增断言为精确值/tuple/路由包含式，均具判别力）。reviewer 独立重跑套件 15 passed（gate venv python），变异与行为探针在进程内完成、文件未改。
- 本轮新发现：0 条新增编号 finding（残留沿用原编号，见上）。
- 未进表的提示：traffic handler 级 token 断言（test:478）单独不判别脱敏（结构化字段天然丢弃独立订阅行），判别由 unit 的 plan 同行例（test:235）承担，套件层成立，不单独立项；`parse_balance` 其余字段只有部分断言（test:392 与 test:217-218），属覆盖扩展提示。
- 总体判断：R1 两条 important 的主体（traffic 脱敏机制本身、登录成功注入/密码钉住/零回显）均已判别修复，五类订单、默认掩码与各只读成功路径补齐，AC-0001~0003 的点名机制均有变异可杀的断言；残留为 minor 级覆盖绑定缺口且行为经探针成立，无未解决的 critical / important，PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。注册精确集与无资金动作断言（`tests/unit/test_t0384_overseas_utility_sites.py:195-206`）有效，reviewer 探针复核双站 schema code=0、缺 `--profile` 均 `profile_required`、两站策略均为 `overseas_proxy`，套件 15 passed（回归绑定缺口见 minor f0003）
- AC-0002：TICK-VALID，re_verified。Turnstile 熔断零输入（test:321-330）、登录成功双凭据 tuple 注入与结果无明文（test:356-373、test:489-504）、默认掩码 handler 级逐字断言（test:407-421）、reveal 门禁错误码与真实 CLI stdout 全 PAN 不可见（test:251-288）均判别有效（残留二步分支与门禁零副作用断言为 minor）
- AC-0003：TICK-VALID，re_verified。plan 同行 path-token 脱敏经 reviewer 恒等变异探针确认判别（test:234-237）、`已取消` 过滤与 services 成功接线（test:240-248、test:445-456）、参数与配置双来源域名（test:333-344、test:480-486）、overview/traffic 自动发现（test:458-478）均有效（英文 Cancelled 样本为 minor 残留）
- AC-0004：TICK-VALID，trust_prior。[deploy] 依赖实施侧在指定测试环境按代理切换与还原规程执行的只读实测记录，reviewer 通读两站生产代码无环境选择器硬编码且 10111 映射行为探针复核为 `login_wall`，无法离线独立复跑实测

coverage = 3/4

verdict: PASS

## Round 3 (2026-12-13T23:09:12+08:00)

reviewed_scope: 79f45bea11152bf6

## Findings

本轮无新增编号 finding；前轮残留以原编号在「结论」复核段计（残留均按 minor，行为经探针成立）。

## 结论

- 前轮 finding 复核：
    - t0384_test_f0001（important，R2 已消除）：本轮复核仍成立。plan 同行脱敏（`tests/unit/test_t0384_overseas_utility_sites.py:237-239`）与 `/clash/` 整段剥离（test:241-244）断言 token 不在输出且字段正确，删脱敏调用依旧被杀。
    - t0384_test_f0002（important）：主体已消除，残留 minor。新增二步例（test:340-360）以 Fake 登录后 URL 切 two-step 进入二步分支，精确断言 `("input", ("r-code", "123456"))` 与结果 `{"logged_in": True}`；变异分析：删二步块、忽略 `email_code` 参数、错用验证码 ref 均被杀（reviewer 探针：不给码时同一路径抛 `verification_failed`）。残留：TOTP 分支（`src/backend/cbrowser/agent_executor/sites/vcc.py:272` 的 `totp_code`）无测试进入（全文件 grep `totp` 零命中，删该回退项套件仍绿），且验证按钮 `r-verify` 点击（vcc.py:294-296）未断言；两点行为经 reviewer 探针复核成立（Callable provider 携 `totp_code` 登录成功且验证码正确输入、提交被点击），按条件分支覆盖缺口计 minor。
    - t0384_test_f0003（minor）：已消除。新增双站循环（test:387-403）逐站断言 `network_policy == "overseas_proxy"`、`schema` code=0 且动作名集合与注册集精确相等、缺 `--profile` 时双站均 `profile_required`；flower 策略改错、schema 序列化回归、profile 门禁移除（码变 0 或错误码漂移）均被杀。
    - t0384_test_f0004（minor）：已消除。reveal 门禁零副作用直测（test:495-501）以 `session.calls == []` 精确断言钉住「拒绝发生在任何页面/取数动作之前」，门禁后移到开页或验活之后时 Fake 调用表非空必失败；默认掩码 handler 级例（test:504-518）逐字断言 `***1111`/`**/**`/`***`，`parse_cards_table` 透传变异被杀。
    - t0384_test_f0005（minor，R2 已消除）：本轮复核仍成立，五类路由参数化断言（test:521-539）各自精确路由命中。
    - t0384_test_f0006（minor）：基本消除，残留 minor。`services` 成功接线（test:542-553）与 `已取消` 过滤（test:247-255）成立，配置来源域名经 `resolve_base` 断言判别（test:577-583，删除 `ctx.config` 分支返回默认域名必失败）。残留：英文 `Cancelled` 仍无样本行（reviewer 探针确认白名单实现过滤结果为空，行为成立，黑名单式回退变异存活）；配置域名只直测 `resolve_base`，未补 handler 导航断言（参数来源已有 handler 级例 test:418-424）。
    - t0384_test_f0007（minor）：部分修复，残留 minor。10111 映射例已补（test:328-337）且 `notifications` 分页参数已断言（test:490-492 断言 `pageNumber=2`/`pageSize=5` 与返回 `page == 2`，硬编码第一页变异被杀）、`orders` page>1 已补点击断言（test:363-384，删除翻页块被杀）。残留：①10111 样本 msg 含「未登录」与 code 双触发（test:332），单独删除 10111 码元组项的变异存活（reviewer 探针以中性 msg 复核现行为仍映射 `login_wall`，仅缺隔离）；②`notifications` 的 `read` 筛选参数未断言（探针证 `read=true` 拼装成立）；③`cards` 的 `page > 1` 分支仍无例（探针证 page=2 点击与返回成立）；④`status` 重定向至登录页分支仍无例。
- 改测方向复核：无（本轮仅新增用例与断言，既有断言经通读保持精确值/tuple/集合相等，无就地改预期迁就实现；危险模式扫描 grep 零命中 `.skip`/`.only`/恒真断言/静默抑制）。reviewer 以 gate venv python 独立重跑套件 20 passed；变异与行为探针在进程内完成，所审文件未改。
- 本轮新发现：0 条新增编号 finding（残留沿用原编号，见上）。
- 未进表的提示：`_ctx` 夹具硬编码 `EnvCredentialProvider`（test:185，该 provider 不填充 `extra`，runtime.py:293-299），TOTP 路径在现有夹具下不可达，补例需直构 ctx 或放宽夹具；10111 样本改用中性 msg（不含「未登录」）即可隔离码分支，属残留项内的最小补强。
- 总体判断：R2 点名残留中 schema/profile 绑定与 reveal 门禁零副作用、默认掩码接线已判别消除，二步登录的 `email_code` 分支、notifications 分页参数、orders 翻页均以可杀变异的断言钉住；剩余仅 TOTP/提交点击、English Cancelled、10111 隔离、read 筛选、cards 翻页、status 重定向等 minor 级分支缺口且行为经探针成立，无未解决的 critical / important，PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。注册精确集与无资金动作断言（`tests/unit/test_t0384_overseas_utility_sites.py:197-208`）加双站 policy/schema/profile 循环（test:387-403）逐项判别有效，套件 20 passed
- AC-0002：TICK-VALID，re_verified。Turnstile 熔断零输入（test:406-415）、登录成功双凭据 tuple 与结果无明文（test:441-458）、二步 `email_code` 注入精确 tuple（test:340-360）、reveal 门禁错误码与零调用（test:495-501）、默认掩码 handler 级逐字断言（test:504-518）及真实 CLI stdout 全 PAN 不可见（test:258-295）均判别有效（TOTP 子分支与提交点击断言为 minor 残留）
- AC-0003：TICK-VALID，re_verified。traffic 脱敏机制经同行 token 与 `/clash/` 例判别（test:223-244）、`已取消` 过滤与 services/overview/traffic handler 成功接线（test:247-255、test:542-575）、参数域名 handler 级（test:418-429）与配置域名 `resolve_base` 级（test:577-583）双来源均有效（English Cancelled 样本与配置 handler 导航为 minor 残留）
- AC-0004：TICK-VALID，trust_prior。[deploy] 依赖实施侧在指定测试环境按代理切换与还原规程执行的只读实测记录（结构化回执/10111 登录墙信封/proxy 还原核对），reviewer 通读两站生产代码 grep 无环境选择器硬编码且 10111 中性 msg 探针复核映射为 `login_wall`，无法离线独立复跑实测

coverage = 3/4

verdict: PASS

## Round 4 (2026-12-13T23:14:19+08:00)

reviewed_scope: beb263059c6cc3a0

## Findings

本轮无新增编号 finding；前轮残留以原编号在「结论」复核段计（残留均按 minor）。

## 结论

- 前轮 finding 复核：
    - t0384_test_f0001（important，R2 已消除）：本轮仍成立且加固。plan 同行脱敏（`tests/unit/test_t0384_overseas_utility_sites.py:237-244`）保留；新增大写 scheme 与协议相对形例（test:245-249）断言 token 不在输出。reviewer 恒等探针：`flower.strip_urls` 换恒等函数后两例 token 原样泄漏（`TOK3NABC999`/`TOK3NABC9999` 均在输出中），真实实现下消失——删 `parse_traffic` 脱敏调用（`src/backend/cbrowser/agent_executor/sites/flower.py:68`）仍被杀。
    - t0384_test_f0002（important）：主体已消除，TOTP 残留已消除、仅余 minor 收窄项。新增 TOTP 例（test:369-390）经 `CallableCredentialProvider` 注入 `totp_code=654321`（无 `email_code` 参数），精确断言 `("input", ("r-code", "654321"))` 与结果 `{"logged_in": True}`；变异分析：删除 `credential.extra.get("totp_code")` 回退项（`src/backend/cbrowser/agent_executor/sites/vcc.py:273`）时验证码为空抛 `verification_failed`，被杀。残留：二步验证按钮点击（vcc.py:295-297 的 `r-verify` 提交）两例均未断言，删该点击套件仍绿（Fake 点击「验证」不改变登录态，结果由 `_session_user` 取数决定），按条件分支断言缺口计 minor。
    - t0384_test_f0003（minor，R3 已消除）：本轮复核仍成立，双站 policy/schema/profile 循环（test:471-487）逐项判别有效。
    - t0384_test_f0004（minor，R3 已消除）：本轮复核仍成立，reveal 门禁零调用（test:579-585）与默认掩码 handler 级逐字断言（test:588-602）有效。
    - t0384_test_f0005（minor，R2 已消除）：本轮复核仍成立，五类路由参数化断言（test:605-623）各自精确路由命中。
    - t0384_test_f0006（minor）：已消除。过滤样本补英文 `Cancelled` 行（test:258）且断言结果仅 `["42", "44"]`（test:261）；黑名单式回退（只排中文已取消/已删除）会放行 id=46 被杀，白名单当前行为与探针一致。配置来源域名仍为 `resolve_base` 级判别（test:661-667）加参数来源 handler 导航（test:502-508）组合覆盖，删配置分支返回默认域名时 test:667 必失败。
    - t0384_test_f0007（minor）：已消除（R3 四项残留全修）。①10111 码隔离例（test:393-402）以 `msg="expired"` 中性文案单独断言 `login_wall`，删除 `code in (10111, ...)` 元组项（vcc.py:175）时改抛 `cdp_error` 被杀。②`notifications` read 筛选（test:405-414）断言同一 fetched URL 同含 `pageNumber=3` 与 `read=true`，删 read 参数或写死页码均被杀（pageSize 既有例 test:571-576 保留）。③`cards` page>1（test:416-427）断言 `page == 2` 且 `("click", "r-page2")`，删翻页块（vcc.py:385-389）被杀。④`status` 登录重定向（test:430-443）以 dashboard 打开后 URL 落 `/auth/login` 的 Fake 跳转断言 `logged_in is False`，删重定向分支（vcc.py:214-215）时走 `_session_user` 取数必失败，被杀。
    - 本轮新增断言抽查（非 R3 test 编号，属本轮补强）：orders 表头脱敏例（test:446-468）逐项成立——`卡号`/`安全码`/`有效期`/`过期时间` 四列整体掩码逐字断言（`***1111`/`***`/`**/**`/`**/**`），备注自由文本断言 PAN 首段、`Dec-29`、`2029年12月` 均不在输出（vcc.py:65-75 的 PAN/英文月份/年月三 regex 各删一均被杀，reviewer 探针输出 `***1111 **/** **/**` 逐段对应）；orders page=2 点击同例断言（test:468）。大写/协议相对订阅条目见 f0001 复核行。
- 改测方向复核：无「迁就实现」改测。本轮仅在新增测试文件内追加用例与样本行（既有断言通读保持精确值/tuple/集合相等，无删断言、反转预期、弱化匹配）；危险模式扫描 grep `.skip`/`.only`/恒真断言/注释断言零命中。test:440 的 `# type: ignore[method-assign]` 已调查：仅抑制 FakeSession.new_page 实例猴补丁的 mypy 报错（仓内 `tests/unit/test_t0382_domestic_ecommerce_sites.py:952` 同型先例），运行时仍执行补丁后方法且断言未弱化，不计静默错误命中。reviewer 以 gate venv python 独立重跑套件 24 passed；恒等 strip 探针在进程内完成，所审文件未改。
- 本轮新发现：0 条新增编号 finding（残留沿用原编号，仅 f0002 验证按钮点击断言收窄为 minor）。
- 未进表的提示：①大写例单独删 `(?i)` 时因 `strip_urls` 的 `//` alternative 仍剥离 `HTTPS://` 后半段而存活（reviewer 探针确认），属行为等价非覆盖缺口，token 不泄漏的可观察断言成立。②`过期时间` 表头分支单独删除时 cell 级 `12/29` 掩码兜底使该列输出不变，属行为等价；表头机制本身由 `安全码` 列判别（cell 不掩码中文安全码值，删表头分支则原文透出被杀）。③`email_code` 与 `totp_code` 同在时的优先级未测，属可选覆盖扩展。④TOTP 例未断言密码 tuple，该路径由登录成功例（test:537-542）与二步 email 例共同覆盖，不单独立项。
- 总体判断：R3 点名的 retained minors 中 TOTP 分支、English Cancelled、10111 码隔离、notifications read/page URL、cards page-2、status 登录重定向均以可杀变异的断言钉住，orders 表头/Dec/年月脱敏与大写/协议相对订阅剥离同步补强；仅余 f0002 验证按钮点击未断言的 minor 分支缺口，无未解决的 critical / important，PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。注册精确集与无资金动作断言（`tests/unit/test_t0384_overseas_utility_sites.py:197-208`）加双站 policy/schema/profile 循环（test:471-487）逐项判别有效，套件 24 passed
- AC-0002：TICK-VALID，re_verified。Turnstile 熔断零输入（test:490-499）、登录成功双凭据 tuple 与结果无明文（test:525-542）、二步 `email_code` 与 TOTP provider 双分支精确验证码 tuple（test:346-366、test:369-390）、reveal 门禁错误码与零调用（test:579-585）、默认掩码 handler 级逐字断言（test:588-602）及真实 CLI stdout 全 PAN 不可见（test:264-301）均判别有效（验证按钮点击断言为 minor 残留）
- AC-0003：TICK-VALID，re_verified。traffic 脱敏机制经同行 token、`/clash/`、大写 scheme 与协议相对形例判别（test:223-249，恒等探针确认）、含 `Cancelled` 的过滤样本（test:252-261）与 services/overview/traffic handler 成功接线（test:626-659）、参数域名 handler 级（test:502-513）与配置域名 `resolve_base` 级（test:661-667）双来源均有效
- AC-0004：TICK-VALID，trust_prior。[deploy] 依赖实施侧在指定测试环境按代理切换与还原规程执行的只读实测记录（结构化回执/10111 登录墙信封/proxy 还原核对），reviewer 通读两站生产代码无环境选择器硬编码且 10111 中性 msg 探针复核映射为 `login_wall`，无法离线独立复跑实测

coverage = 3/4
建议合并前人工抽查 trust_prior 项

verdict: PASS

## Round 5 (2026-12-13T23:18:08+08:00)

reviewed_scope: a6cd4509f40d22e7

## Findings

本轮无新增编号 finding；前轮残留以原编号在「结论」复核段计。

## 结论

- 前轮 finding 复核：
    - t0384_test_f0001（important，R2 已消除）：仍成立且加固。新增 bare-host 两例（`tests/unit/test_t0384_overseas_utility_sites.py:250-253`：`www.example.com/clash/TOK3NABC9999` 与 `example.com/clash/TOK3NABC9999` 置于 plan 同行，断言 token 不在输出 JSON）。reviewer 进程内变异探针：`strip_urls` 换恒等函数后两例 token 原样进入 `plan`（`PlanV www.example.com/clash/TOK3NABC9999`、`PlanU example.com/clash/TOK3NABC9999`）；仅保留首个 scheme 正则（即删除 `src/backend/cbrowser/agent_executor/sites/flower.py:69-73` 的 bare-host 第二次替换）结果相同泄漏；真实实现下均为 `PlanV/PlanU [redacted-url]`。另探针证共享 `redact_sensitive_text` 单独作用于两形均放行 token，故新断言唯一钉住该第二替换，删脱敏/删 bare-host 分支变异均被杀。
    - t0384_test_f0002（important）：R4 残留 minor 已消除。TOTP 例新增 `assert ("click", "r-verify") in session.calls`（test:395）。reviewer 变异探针：在 TOTP 场景中丢弃 `r-verify` 点击（模拟删除 `src/backend/cbrowser/agent_executor/sites/vcc.py:296-297` 的提交点击），结果仍为 `{"logged_in": True}`（Fake 点击「验证」不改变登录态），但 test:395 断言必失败——删验证点击变异被杀，且该断言为此路径所必需。`email_code` 与 TOTP 两分支共用同一提交块（vcc.py:295-297），套件层判别成立。
    - t0384_test_f0003（minor，R3 已消除）：仍成立，双站 policy/schema/profile 循环（test:476-492）逐项判别有效。
    - t0384_test_f0004（minor，R3 已消除）：仍成立，reveal 门禁零调用与默认掩码 handler 级逐字断言经全套件重跑保持有效。
    - t0384_test_f0005（minor，R2 已消除）：仍成立，五类路由参数化断言保持有效。
    - t0384_test_f0006（minor，R4 已消除）：仍成立，含 `Cancelled` 行的过滤样本（test:256-265）与 services 成功接线、双来源域名覆盖保持有效。
    - t0384_test_f0007（minor，R4 已消除）：仍成立，10111 码隔离、notifications 分页/read、cards page-2、status 登录重定向四项断言经全套件重跑保持有效。
- 改测方向复核：无「迁就实现」改测。本轮仅在新增测试文件内追加断言（test:250-253、test:395），既有断言通读保持精确值/tuple/集合相等，无删断言、反转预期、弱化匹配；危险模式扫描无 `.skip`/`.only`/恒真断言/注释断言命中。test:445 的 `# type: ignore[method-assign]` 为 R4 已调查的既有项（FakeSession.new_page 实例猴补丁的 mypy 抑制，仓内 t0382 同型先例），本轮未改动、不计静默错误命中。reviewer 独立重跑套件 24 passed；identity/first-only strip 与丢弃 verify 点击探针均在进程内完成，所审文件未改。
- 本轮新发现：0 条新增编号 finding（R4 唯一残留 f0002 验证按钮点击断言已消除）。
- 未进表的提示：①`email_code` 二步例（test:350-370）本身仍未断言 verify 点击，判别由共用提交块加 TOTP 例的 test:395 在套件层承担，不单独立项。②单独删除 `www\.` alternative 时，host/path alternative 仍可匹配 `www.…/path` 而存活，属行为等价，token 不泄漏的可观察断言成立。③parsed6/parsed7 未断言 `plan` 前缀，属可选补强，identity 删除变异已被 token 断言杀死。
- 总体判断：R4 残留的验证按钮点击未断言缺口已以可杀变异的精确 tuple 断言消除，bare-host 订阅形（www./裸主机）经 identity 与 first-only 双探针确认由新断言唯一钉住；无未解决的 critical / important，PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。注册精确集与无资金动作断言（`tests/unit/test_t0384_overseas_utility_sites.py:197-208`）加双站 policy/schema/profile 循环（test:476-492）逐项判别有效，套件 24 passed
- AC-0002：TICK-VALID，re_verified。TOTP 例新增 `("click", "r-verify")` 断言（test:395）经丢弃点击变异探针确认被杀（结果仍 `logged_in` 但断言失败）；Turnstile 熔断零输入、登录成功双凭据 tuple 与结果无明文、二步 `email_code`/TOTP 验证码 tuple、reveal 门禁错误码与零调用、默认掩码逐字断言及真实 CLI stdout 全 PAN 不可见等前轮锚点保持判别有效
- AC-0003：TICK-VALID，re_verified。traffic 脱敏在同行 token、`/clash/`、大写 scheme、协议相对形之外新增 bare-host 两例（test:250-253），identity 与 first-only 探针均泄漏 token 而真实实现剥离为 `[redacted-url]`，且共享 redactor 单独不覆盖 bare 形；含 `Cancelled` 的过滤样本（test:256-265）、services/overview/traffic 接线与双来源域名覆盖保持有效
- AC-0004：TICK-VALID，trust_prior。[deploy] 依赖实施侧在指定测试环境按代理切换与还原规程执行的只读实测记录（结构化回执/10111 登录墙信封/proxy 还原核对），reviewer 通读两站生产代码无环境选择器硬编码且 10111 中性 msg 探针复核映射为 `login_wall`，无法离线独立复跑实测

coverage = 3/4
建议合并前人工抽查 trust_prior 项

verdict: PASS

## Round 6 (2026-12-13T23:21:58+08:00)

reviewed_scope: 05b510b41d2ee0f4

## Findings

本轮无新增编号 finding；code R5 minor t0384_code_f0018 的修复以本轴复核计（见结论），test 前轮 finding 维持 R5 已消除结论。

## 结论

- 前轮 finding 复核：
    - t0384_code_f0018（code R5 minor，test 轴复核）：已消除。修复为裸主机分支末段字母 TLD 要求 `src/backend/cbrowser/agent_executor/sites/flower.py:70`（`\.[a-z]{2,}`），新增判别断言 `tests/unit/test_t0384_overseas_utility_sites.py:254-256` 对紧凑无空格比值 `120.50GB/1000GB` 精确断言 `used_gb == "120.50"` 且 `total_gb == "1000"`。reviewer 进程内精确变异探针（仅把该 TLD 项回退为 `\.[a-z0-9-]+`）得 `strip_urls("总用量 120.50GB/1000GB")` → `总用量 [redacted-url]`、`parse_traffic` 的 used/total 均为空，test:256 断言必失败——删/回退 TLD 条件变异被杀。当前实现下同一探针 used/total 为 `120.50`/`1000`，紧凑文本不被误剥。无回归：空格流量比与上传/下载断言（test:226、test:232-233）及探针复跑不变，bare-host 两例 token 仍被剥（test:250-253，探针 plan 为 `PlanV/PlanU [redacted-url]`），即 f0017 覆盖未因收紧而丢失。
    - t0384_test_f0001-f0007：R5 已判定全部消除且零残留；本轮仅新增 parsed8 三行（test:254-256），其余锚点随行号偏移保持，套件重跑 24 passed，后续锚点抽查仍成立（如 `r-verify` 点击断言 test:398、双站 schema/profile 循环 test:479-495、reveal 门禁零调用 test:587-593）。
- 改测方向复核：无「迁就实现」改测。本轮仅在既有 traffic 用例内追加 parsed8 紧凑比值例与精确值断言，无删断言、反转预期或弱化匹配；危险模式扫描无 `.skip`/`.only`/恒真断言/注释断言。test:448 的 `# type: ignore[method-assign]` 为 R4/R5 已调查的既有项（FakeSession.new_page 实例猴补丁抑制），仅因本轮插入行号偏移，本轮未改动、不计静默错误命中。reviewer 以 gate venv python 独立重跑套件 24 passed；精确回退 TLD 变异探针在进程内完成，所审文件未改。
- 本轮新发现：0 条新增编号 finding。
- 未进表的提示：parsed8 紧凑样本未含上传/下载子句，两者由同用例空格形态（test:226、test:233）在套件层覆盖，属可选补强，不单独立项。
- 总体判断：code f0018 的 TLD-letter 修复有可杀精确回退变异的精确断言支撑，紧凑与空格两种流量比、www./裸主机订阅剥离均无回归，test 前轮残留维持零，无未解决的 critical / important，PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。注册精确集断言（`tests/unit/test_t0384_overseas_utility_sites.py:197-208`）与双站 policy/schema/profile 循环（test:479-495）保持有效，套件 24 passed
- AC-0002：TICK-VALID，re_verified。Turnstile 熔断、登录成功与二步/TOTP 精确 tuple（含 `r-verify` 点击 test:398）、reveal 门禁零调用（test:587-593）与默认掩码等 R5 锚点经全套件重跑保持判别有效，本轮 diff 面仅 flower `strip_urls` 与 traffic 断言
- AC-0003：TICK-VALID，re_verified。新增紧凑比值断言（test:254-256）经精确回退 TLD 变异探针确认判别（变异下 used/total 为空必失败，当前为 `120.50`/`1000`）；空格流量比、www./裸主机剥离（test:226、test:232-233、test:250-253）、`Cancelled` 过滤与 services/overview/traffic 接线保持有效
- AC-0004：TICK-VALID，trust_prior。[deploy] 依赖实施侧在指定测试环境按代理切换与还原规程执行的只读实测记录（结构化回执/10111 登录墙信封/proxy 还原核对），reviewer 通读两站生产代码无环境选择器硬编码，无法离线独立复跑实测

coverage = 3/4
建议合并前人工抽查 trust_prior 项

verdict: PASS
