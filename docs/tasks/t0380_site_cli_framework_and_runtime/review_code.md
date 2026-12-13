# Task review t0380（reviewer_focus: 代码）

- task：`t0380_site_cli_framework_and_runtime`
- spec：`docs/tasks/t0380_site_cli_framework_and_runtime/task.md`
- diff_anchor：`563591870544eee124c688c8170236caff858688`
- target：`git diff 563591870544eee124c688c8170236caff858688`
- round：1
- reviewed_at：2026-12-13T18:16:13+08:00

reviewed_scope: e411008248a1bce4

## Findings

### t0380_code_f0001 - 同源 fetch 的页面脚本从未被调用，真实会话恒返回空结果

- 严重度：important
- 锚点：AC-0005（同源 `fetch` 安全封装须真实发出请求并返回解析结果）
- 位置：`src/backend/cbrowser/agent_executor/sites/runtime.py:465-484`、`src/backend/cbrowser/agent_executor/sites/runtime.py:716-726`
- 问题：`build_same_origin_fetch_js` 返回未带调用括号的 `async () => {...}` 箭头函数字符串，`same_origin_fetch` 经 `_extract`（`runtime.py:595-601`）原样交给 `ExecutorSession.extract`；既有 `session.py:768-784` 以 `Runtime.evaluate` 原样求值该表达式，函数字面量求值结果为函数本身（`returnByValue` 下为 `undefined`），`awaitPromise` 不会调用它。真实会话调用 `ctx.same_origin_fetch(...)` 恒得 `parse_fetch_payload(None)` 结构化空结果，从不发出页面请求。单测 `FakeSession.extract` 按 `"fetch(init.url"` 子串返回预制值，掩盖该缺陷；复核探针确认生成脚本无 IIFE/调用包装。
- 建议：生成脚本改为调用形式如 `(async () => {...})()`，并补以真实表达式求值语义的 fake（或页面级执行）端到端断言，证明请求发出且大整数保留。

### t0380_code_f0002 - `--endpoint`/`--runtime-instance` 直连模式绕过网络策略预检

- 严重度：important
- 锚点：AC-0004（策略不匹配默认拒绝，仅显式覆盖开关放行）
- 位置：`src/backend/cbrowser/agent_executor/sites/cli.py:390-426`
- 问题：`direct_mode = bool(endpoint and runtime_instance)` 为真且未传 `--allow-network-policy-mismatch` 时，`cli.py:419-423` 分支直接获取串行锁并建会话，跳过 `get_profile` 与 `assert_network_policy`。复核探针：`domestic_direct` 站点对绑定了代理的 Profile 传入 `--endpoint`/`--runtime-instance`（控制面工厂零调用、无覆盖开关），handler 仍以 `ok:true` 执行。两个普通运行参数成为未声明的策略覆盖开关。
- 建议：直连模式同样先按 Profile 核对代理绑定（或把该旁路限定在注入式测试面，不得由生产 CLI 标志触发），放行只认显式覆盖开关。

### t0380_code_f0003 - 适配器 `create_adapter()`/`register()` 加载异常未结构化，冒泡为崩溃 traceback

- 严重度：important
- 锚点：AC-0003（加载失败返回结构化错误而非静默吞错）
- 位置：`src/backend/cbrowser/agent_executor/sites/registry.py:176-206`、`src/backend/cbrowser/agent_executor/sites/cli.py:270-278`
- 问题：模块执行失败在 `_load_module` 被包为 `adapter_load_failed`，但 `_collect_from_module` 内 `register_fn(registry)`（含用户注册回调任意异常）与 `create_adapter()`/`create_adapters()` 调用未做异常包装；`run_site_command` 只捕获 `SiteError`，其余异常直接冒泡为 traceback。复核探针：临时目录模块 `create_adapter` 抛 `RuntimeError`、`register` 抛 `ValueError` 时，`site list --adapter-dir <dir>` 均以裸异常退出、无 JSON 信封。文档声明的四种加载入口中仅模块级异常结构化。
- 建议：在收集阶段把任意加载异常包装为带模块名的 `adapter_load_failed`（保留链式原因并脱敏），顶层只输出结构化信封。

### t0380_code_f0004 - 错误路径未携带已知秘密脱敏，已注册凭据在错误信封原样泄漏

- 严重度：important
- 锚点：AC-0008（凭据值在 stdout/stderr/错误对象零明文泄漏）
- 位置：`src/backend/cbrowser/agent_executor/sites/cli.py:65-71`、`src/backend/cbrowser/agent_executor/sites/cli.py:457-483`
- 问题：成功路径经 `scrub_secrets(data, ctx.secrets)` 脱敏，但通用异常转换仅使用共享形状脱敏（`cli.py:461-466`），外层 `_error_exit` 调用 `scrub_secrets(exc.to_dict())` 未传入 `ctx.secrets` 与令牌秘密。复核探针：handler 注册秘密后抛 `RuntimeError("login failed for <secret>")`，错误信封 `internal_error` 的 message 原样包含该秘密（成功路径同值则被脱敏，对照探针确认非对称）。`ctx.register_secret` 与 `CBROWSER_AGENT_TOKEN` 种子秘密在整个错误路径失效。
- 建议：错误出口统一以当前上下文秘密集合脱敏（转换与 `_error_exit` 两处），并补 handler 抛错含已注册秘密的 CLI 用例断言全信封与 stderr 零明文。

### t0380_code_f0005 - 覆盖/直连路径串行锁以未解析 selector 为键，同 Profile 别名并发不互斥

- 严重度：important
- 锚点：AC-0007（单 Profile 串行执行锁阻止同 Profile 重入冲突）
- 位置：`src/backend/cbrowser/agent_executor/sites/cli.py:392`、`src/backend/cbrowser/agent_executor/sites/cli.py:417-439`、`src/backend/cbrowser/agent_executor/sites/runtime.py:382-390`
- 问题：正常路径先以 `get_profile` 解析出真实 `profile_id` 再加锁；但 `--allow-network-policy-mismatch` 与直连分支在 `_build_session` 解析真实 ID（`cli.py:550-559`）之前即以原始 selector 调用 `ProfileLock(profile_id=selector)`，锁文件按该字符串派生。同一 Profile 以名称与以 ID 两种 selector 并发（且任一带覆盖开关）时锁路径不同、双双取得锁，handler 可重入并发执行。复核探针确认 `Demo` 与 `prf_fake` 派生不同锁文件且可同时获取。
- 建议：三条路径统一先解析真实 `profile_id` 再加锁；覆盖开关只放行网络策略，不改变锁键语义。

### t0380_code_f0006 - CLI 从不为 SiteContext 配置凭据提供者，`ctx.credential()` 生产路径恒失败

- 严重度：minor
- 锚点：AC-0008 凭据提供者辅助（可配置接口须在执行底座可用）
- 位置：`src/backend/cbrowser/agent_executor/sites/cli.py:440-452`、`src/backend/cbrowser/agent_executor/sites/runtime.py:258-288`、`src/backend/cbrowser/agent_executor/sites/runtime.py:579-583`
- 问题：`EnvCredentialProvider` 已实现但生产代码零接线；CLI 构造 `SiteContext` 时未传 `credential_provider`（恒为 `None`），环境变量齐备时 handler 调 `ctx.credential(alias)` 仍报 `credential_unavailable`。复核探针确认该失败。单测仅直测 `resolve_credential` 与 `CallableCredentialProvider`，未触达 CLI 接线。后续 `auth` 等级站点任务若按框架 API 取凭据将整体不可用。
- 建议：CLI 默认接线 `EnvCredentialProvider`（外部提供者仍可经构造注入/处理器注入），或在框架文档中明确提供者由各站点 handler 自行构造并补接线示例。

### t0380_code_f0007 - 风控熔断器仅为可选手动调用，分发层与页面辅助不自动检测

- 严重度：minor
- 锚点：AC-0006（统一熔断器命中信号立即中止后续步骤）
- 位置：`src/backend/cbrowser/agent_executor/sites/cli.py:457-458`、`src/backend/cbrowser/agent_executor/sites/runtime.py:669-708`
- 问题：`detect_risk_signal`/`assert_no_risk` 真实有效，但分发层直接调用 handler，`open_page`/`warmup_then_navigate` 仅等待 Cloudflare 而不做风控断言；未调用 `assert_no_risk` 的 handler 导航到验证码页后可继续执行并返回 `ok:true`（复核探针以未断言 handler 跑通对照）。熔断是否为「统一」取决于每个后续站点作者记得手动调用，无框架级防漏。
- 建议：在页面导航类辅助（`warmup_then_navigate` 落点）统一断言，或在分发层提供可配置的前置风控检查，并注明手动调用为各 handler 强制契约。

### t0380_code_f0008 - 大整数正则盲替换 JSON 字符串字面量内容，可破坏合法 JSON

- 严重度：minor
- 锚点：AC-0005（16 位以上整数 ID 转字符串不破坏其余数据）
- 位置：`src/backend/cbrowser/agent_executor/sites/runtime.py:426-442`
- 问题：Python 与 JS 两份正则在整段 JSON 文本上盲替换，字符串值内部含 `:1234567890123456,` 之类序列时插入引号破坏 JSON。复核探针：`{"msg": "id:1234567890123456789,ok", ...}` 经 `stringify_big_int_ids` 后 `json.loads` 失败，整份响应降级为非 JSON 而丢失合法数据。
- 建议：解析感知地仅替换字符串字面量之外的整数（或在 JS/Python 两侧同步实现词法跳过字符串），并补字符串内数值文本用例。

### t0380_code_f0009 - handler 返回不可序列化值时 TypeError 冒泡，无结构化信封

- 严重度：minor
- 锚点：行为缺陷（站点命令统一 JSON 信封约定，见 `docs/specs/agent_executor.md` t0380 节）
- 位置：`src/backend/cbrowser/agent_executor/sites/cli.py:467-475`
- 问题：成功包装在分发成功后调用 `_write_json`，其 `json.dumps` 对 set 等不可序列化返回值抛 `TypeError`，该异常不属 `SiteError`，穿过 `cli.py:277-278` 顶层捕获形成 traceback 而非 `internal_error` 信封。复核探针确认 handler 返回 `{"bad": {1,2}}` 时裸 `TypeError` 冒泡。handler 契约未在文档声明返回值须 JSON 可序列化。
- 建议：序列化失败包为结构化 `internal_error`，或在分发契约中声明并前置校验返回值可序列化。

## 结论

- 前轮 finding 复核：不适用（Round 1）
- 本轮新发现：9 条（important 5 条：f0001-f0005；minor 4 条：f0006-f0009）
- 未进表的提示：文件过大——新建 `src/backend/cbrowser/agent_executor/sites/runtime.py` 729 行与 `src/backend/cbrowser/agent_executor/sites/cli.py` 614 行，均超 400 行提示阈值、未达 800 行阻断线且无不可拆硬约束说明，建议后续按职责拆分但不单独成 finding。圈复杂度手算估计 `_run_site_command` 与 `_parse_action_tokens` 均在 15 以上（无项目复杂度工具，按分支近似计数），仅作拆分提示。死代码观察：`cli.py:129-133` 的 `_FLOAT_FLAGS` 分支位于保留标志分支内永假，超时标志实际由后续分支处理。其他观察：`site list|info|schema` 输出未走脱敏（`cli.py:308-330`，内容为适配器声明面）；`--confirm`/`--publish` 同时写入业务参数（`cli.py:156-157`），与 spec 中保留字不入业务参数的表述不一致。独立重跑本 task 单测 17 项通过、既有 `test_agent_executor_cli.py` 14 项通过（无回归），但上述探针缺陷均在现行断言覆盖之外。
- 总体判断：同源 fetch 真实路径失效、网络策略可旁路、加载失败冒泡崩溃、错误路径泄漏已注册秘密、覆盖路径锁失效，五项 important 未解决且多条 AC 打勾不成立，FAIL。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。list/info/schema 信封字段与未知站点 `site_not_found` 非零退出经单测与代码复核成立。
- AC-0002：TICK-VALID，re_verified。缺 `--profile` 时 `profile_required` 拒绝且配置从不参与 Profile 解析，代码与单测一致。
- AC-0003：TICK-VOID，re_verified。`create_adapter()`/`register()` 异常冒泡为 traceback 而非结构化错误（f0003），加载失败条款不完整成立。
- AC-0004：TICK-VOID，re_verified。直连标志可绕过策略预检执行 handler（f0002），「仅覆盖开关放行」不成立。
- AC-0005：TICK-VOID，re_verified。同源 fetch 脚本从未被调用、真实会话恒空（f0001），核心封装失效。
- AC-0006：TICK-VALID，re_verified。信号识别、`assert_no_risk` 中止与协同链接真实成立；仅手动调用形态记 minor（f0007）。
- AC-0007：TICK-VOID，re_verified。确认门禁成立，但覆盖/直连路径锁键可别名绕过（f0005），串行条款不完整成立。
- AC-0008：TICK-VOID，re_verified。0600 原子配置与拒 profile 键成立，但错误路径泄漏已注册秘密（f0004），零明文条款不成立。

coverage = 8/8

verdict: FAIL

## Round 2 (2026-12-13T18:27:52+08:00)

reviewed_scope: 884cd269252bc9cb

### 前轮 finding 复核

- t0380_code_f0001：已消除。`src/backend/cbrowser/agent_executor/sites/runtime.py:510-528` 改为 `(async () => {...})()` IIFE 形式；真实 `ExecutorSession.extract`（`src/backend/cbrowser/agent_executor/session.py:768-784`，`awaitPromise`+`returnByValue`）可真实求值发出请求。新增 Node 执行用例（`tests/unit/test_t0380_site_framework.py:440-478`）以 stub fetch 实证大整数保留、非 JSON、空体三路，独立重跑通过；FakeSession 同步断言 IIFE 形态（同文件:90-97）。
- t0380_code_f0002：已消除。`src/backend/cbrowser/agent_executor/sites/cli.py:415-433` 三条路径统一无条件 `get_profile`+策略断言，仅显式覆盖开关放行。探针：直连标志（`--endpoint`/`--runtime-instance`）+绑定代理 Profile+无覆盖开关 → `network_policy_mismatch` 且 session 工厂零调用；策略匹配时直连正常执行。
- t0380_code_f0003：已消除。`src/backend/cbrowser/agent_executor/sites/registry.py:204-212` `_collect_from_module` 全包裹加载回调异常。探针：`create_adapter`/`register`/`create_adapters` 抛错、`ADAPTERS=123` 四路均 → `adapter_load_failed` 信封退出 1，无 traceback。
- t0380_code_f0004：已消除。`cli.py:76-79` `_error_exit` 合并种子+ctx 秘密，`cli.py:469-474` handler 异常转换用 `ctx.secrets`，`cli.py:489-496` 外层同样传入。探针：handler 抛 `SiteError`（message+details 含已注册秘密）→ 信封零明文；连接错误含种子 token → `connection_failed` 信封已脱敏。
- t0380_code_f0005：已消除。`cli.py:415-435` 统一先解析真实 `profile_id` 再加锁，覆盖/直连路径不再用原始 selector。探针：持有 `prf_fake` 锁时以名称 selector（普通路径与覆盖开关路径）调用均 → `profile_lock_conflict`。真实 profile detail 含 `profile_id`（`src/backend/cbrowser/next_core/serializers.py:223-224`），锁键成立。
- t0380_code_f0006：已消除。`cli.py:461` 默认接线 `EnvCredentialProvider()`；`runtime.py:624-628` `credential()` 将用户名/密码登记入 `ctx.secrets`，成功返回值同被脱敏。探针：环境变量凭据可取且 stdout 零明文。
- t0380_code_f0007：已消除（按 Round 1 建议的 `warmup_then_navigate` 落点）。`runtime.py:754-757` 落点统一 `assert_no_risk`；探针落点验证码页 → `RiskBlockedError`（`risk_blocked`/`captcha`）。残留观察见结论未进表提示。
- t0380_code_f0008：已消除。`runtime.py:429-460` Python 词法跳过字符串字面量，`runtime.py:465-485` JS 孪生同步。探针：字符串内数字文本、转义引号、尾随 escaped backslash、数字键、嵌套数组均正确解析；Node 用例实证 JS 侧字符串内数值不破坏。
- t0380_code_f0009：已消除（主路径）。`cli.py:479-486` 序列化失败 → `internal_error` 信封；探针 handler 返回 set → `internal_error` 无 traceback。循环引用残留归入本轮 t0380_code_f0010。

### 本轮新发现

#### t0380_code_f0010 - 分发外层仍有非 SiteError 逃逸路径，traceback/SystemExit 绕过 JSON 信封

- 严重度：minor
- 锚点：行为缺陷（`docs/specs/agent_executor.md` §5 站点命令统一 JSON 错误信封约定）
- 位置：`src/backend/cbrowser/agent_executor/sites/cli.py:278-279`、`src/backend/cbrowser/agent_executor/sites/cli.py:489-496`、`src/backend/cbrowser/agent_executor/sites/cli.py:434-435`、`src/backend/cbrowser/agent_executor/sites/cli.py:554`、`src/backend/cbrowser/agent_executor/sites/runtime.py:203-217`
- 问题：顶层 `run_site_command` 与动作 try 仅捕获 `SiteError`。探针三路生产可达：① handler 返回自引用 dict → `scrub_secrets` 递归 `RecursionError` 冒泡 traceback（dumps 守卫在脱敏之后，`cli.py:475-486`）；② `--lock-dir` 指向文件子路径 → `ProfileLock.acquire` 的 `mkdir`/`open` OSError 冒泡（`runtime.py:392-394` 未包裹）；③ `_build_session` 中 `load_token` 缺 token 时抛 `SystemExit` 明文至 stderr（`cli.py:554` → `src/backend/cbrowser/agent_executor/cli.py:306-309`），绕过信封。失败仍非零退出、无错误成功，故 minor。
- 建议：`run_site_command` 顶层兜底 `except Exception` → 种子脱敏 `internal_error` 信封；`_build_session` 将 `load_token` 失败转 `SiteError`；`ProfileLock.acquire` 的 OSError 转 `SiteError`；序列化守卫先于/替代递归脱敏处理循环引用。

## 结论

- 前轮 finding 复核：f0001-f0005（important）全部已消除；f0006、f0007、f0008（minor）已消除；f0009 主路径已消除，循环引用残留转本轮 f0010。
- 本轮新发现：1 条（t0380_code_f0010，minor）
- 未进表的提示：文件过大——`runtime.py` 779 行、`sites/cli.py` 627 行（超 400 行提示线、未达 800 行阻断线）、测试文件 776 行（超 600 行提示线、未达 1200 行），无不可拆硬约束说明，仅提示；`_run_site_command` 圈复杂度仍高，仅提示。残留观察：`open_page` 直达导航（`runtime.py:668-679`）仍依赖 handler 自调 `assert_no_risk`；顶层裸标量大整数在 JS 侧 `stringifyBigInts` 无前缀不转换（`runtime.py:465-485`，对象/数组字段不受影响）；`--confirm=true` 形式经 params 放行且进入业务参数（`cli.py:173-176`、`cli.py:373-374`，裸 `--confirm` 已不入参）；`get_profile` 的 `ControlApiError` 统一压为 `connection_failed`（`cli.py:419-425`）丢失 `not_found` 等原码；list/info/schema 脱敏未传种子秘密（`cli.py:309-339`，内容为适配器声明面）。独立重跑 `tests/unit/test_t0380_site_framework.py` + `tests/unit/test_agent_executor_cli.py` 共 39 passed；黑盒 `site list` 输出 ok 信封退出 0、`site info nope` → `site_not_found` 退出 1。
- 总体判断：Round 1 五项 important 与三项 minor 真实修复，f0009 主路径已修；本轮仅新增 1 项 minor 逃逸路径，无未解决 critical/important，AC 打勾全部独立成立。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。单测信封字段+未知站点非零退出，黑盒 `site list`/`site info nope` 实证。
- AC-0002：TICK-VALID，re_verified。缺 `--profile` → `profile_required`，`cli.py:362-371` 代码与单测确认配置从不参与 Profile 解析。
- AC-0003：TICK-VALID，re_verified。探针四种加载回调失败均 `adapter_load_failed` 信封；临时目录覆写单测通过。
- AC-0004：TICK-VALID，re_verified。直连标志双分支探针（匹配放行/不匹配拒绝）+覆盖开关单测。
- AC-0005：TICK-VALID，re_verified。IIFE 修复+Node 执行三路（大整数保留/非 JSON/空体）+wait/Cloudflare/warmup 单测。
- AC-0006：TICK-VALID，re_verified。信号识别+`assert_no_risk` 中止+协同链接单测，warmup 落点探针 `RiskBlockedError`，不重试。
- AC-0007：TICK-VALID，re_verified。确认门禁单测+别名锁键探针（名称 selector 命中真实 ID 锁）冲突。
- AC-0008：TICK-VALID，re_verified。0600 原子+拒 profile 键单测；错误信封种子/已注册秘密探针零明文。

coverage = 8/8

verdict: PASS

## Round 3 (2026-12-13T18:36:03+08:00)

reviewed_scope: 988a38a60ed021be

### 前轮 finding 复核

- t0380_code_f0010：已消除。逐路独立探针复验（不采信处置表自述）：① 顶层兜底 `src/backend/cbrowser/agent_executor/sites/cli.py:263-285`（`:280` `except Exception` → 种子脱敏 `internal_error`）——注册工厂抛含种子 token 的 `RuntimeError` 时退出 1、`internal_error` 信封且 token 已脱敏、无 traceback；② 循环引用脱敏 `src/backend/cbrowser/agent_executor/sites/runtime.py:203-240`（`seen` 集 + `[circular]`，`finally` 摘除标记）——自引用 list 结果 → `ok:true` 且元素为 `[circular]`，`SiteError` 循环 `details` → 信封内 `self:[circular]`，菱形共享引用不误标循环，深嵌套（3000 层）结果的 `RecursionError` 经顶层兜底成 `internal_error` 信封；③ 锁目录 OSError `runtime.py:414-425`（`mkdir`/`open` → `profile_lock_failed`）——`--lock-dir` 指向普通文件子路径探针确认结构化错误码，单测 `tests/unit/test_t0380_site_framework.py:799-813` 同断言；④ 缺 token 的 `SystemExit` 转换 `cli.py:561-569` → `missing_token`，单测 `:816-830` 覆盖。新增用例 `:779-830` 与全量复跑（本 task 单测 + `test_agent_executor_cli.py` 共 41 passed，Round 2 为 39）一致；黑盒 `site list` → `ok` 退出 0、`site info nope` → `site_not_found` 退出 1。残留 `load_token` 邻接面转本轮 f0011。

### 本轮新发现

#### t0380_code_f0011 - `--token-file` 不可读时 OSError 未在转换点处理，被误分类为 `internal_error`

- 严重度：minor
- 锚点：行为缺陷（f0010 修复残留；`docs/specs/agent_executor.md` §5 统一信封下错误码须与失败原因一致）
- 位置：`src/backend/cbrowser/agent_executor/sites/cli.py:561-569`（`load_token` 仅捕获 `SystemExit`）；`src/backend/cbrowser/agent_executor/cli.py:283-289`（`_read_token_file` 的 `stat`/`read_text` 抛 `OSError`）
- 问题：显式 `--token-file` 指向不存在文件时，`FileNotFoundError` 穿过转换点，最终由顶层兜底压为 `internal_error`，消息含绝对路径。独立探针确认退出 1 且信封成立、无 traceback、无秘密泄漏，故仅 minor。用户配置错误与内部故障同码，调用方无法据此区分「补 token 文件即可恢复」与真内部错误。
- 建议：`load_token` 转换扩至 `OSError` → `SiteError("missing_token", ...)`（脱敏后），并补 `--token-file` 不存在/不可读的 CLI 用例断言错误码。

## 结论

- 前轮 finding 复核：f0010 三路枚举缺陷（循环结果、`--lock-dir` OSError、缺 token `SystemExit`）全部消除，顶层 `Exception` 兜底另行覆盖深嵌套 `RecursionError` 与工厂异常；残留 `--token-file` OSError 误分类转 f0011。
- 本轮新发现：1 条（t0380_code_f0011，minor）
- 未进表的提示：文件过大——`src/backend/cbrowser/agent_executor/sites/runtime.py` 808 行（达 800 行线、超 400 行提示线）、`src/backend/cbrowser/agent_executor/sites/cli.py` 640 行、`tests/unit/test_t0380_site_framework.py` 830 行（超 600 行提示线），均无不可拆硬约束说明，按降级规则仅提示不进表；`_run_site_command` 圈复杂度手算仍 ≥15，仅提示。残留观察：handler 主动 `raise SystemExit` 仍穿透顶层兜底（`BaseException` 不捕获，探针确认；受信适配器代码主动退出形态，`finally` 仍释放锁并关会话），记观察不另出 finding；Round 2 结论段其余残留观察（`open_page` 手动风控断言等）本轮 diff 未触及，维持原观察。独立重跑两份单测文件 41 passed 无回归，黑盒 list/info 信封与退出码实证。
- 总体判断：f0010 已真实消除，无未解决 critical / important，AC 打勾全部独立成立；仅新增 1 项 minor。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。单测信封字段 + 黑盒 `site list` 退出 0、`site info nope` → `site_not_found` 退出 1。
- AC-0002：TICK-VALID，re_verified。缺 `--profile` → `profile_required` 且配置不参与解析，代码与单测一致（本轮 diff 未触及该路径）。
- AC-0003：TICK-VALID，re_verified。加载失败四路结构化信封（Round 2 已验）+ 本轮顶层兜底对注册工厂泛异常同样成信封，探针确认。
- AC-0004：TICK-VALID，re_verified。三路统一策略预检与显式覆盖开关，Round 2 探针结论在本轮 diff（仅信封兜底）下不变，41 项单测全绿。
- AC-0005：TICK-VALID，re_verified。IIFE 同源 fetch、等待/预热/大整数与非 JSON 容错单测全绿，本轮 scrub 循环安全改造未改变其语义（菱形共享不误标探针确认）。
- AC-0006：TICK-VALID，re_verified。风控信号识别、中止不重试与协同链接单测全绿。
- AC-0007：TICK-VALID，re_verified。确认门禁单测全绿；锁键解析与本轮 `profile_lock_failed` 结构化（锁目录不可用时）单测 `:799-813` 共同支撑。
- AC-0008：TICK-VALID，re_verified。0600 原子配置、拒 profile 键单测全绿；循环/深嵌套/含种子异常三路探针均零明文、信封成立。

coverage = 8/8

verdict: PASS

## Round 4 (2026-12-13T18:43:16+08:00)

reviewed_scope: f990eaa863e7ff0f

### 前轮 finding 复核

- t0380_code_f0011：已消除。`src/backend/cbrowser/agent_executor/sites/cli.py:568-573` 在 `_build_session` 的 `load_token` 转换点新增 `except OSError` → `SiteError("missing_token", ...)`，消息经种子秘密脱敏后输出，与相邻 `SystemExit` 分支（`:563-567`）同码。扩展用例 `tests/unit/test_t0380_site_framework.py:832-844` 断言不存在的 `--token-file` 返回 `missing_token` 而非 `internal_error`。独立探针复验三路（不采信处置自述）：不存在路径 `--token-file` → 退出 1、`missing_token`；目录型 `--token-file`（`IsADirectoryError`，`OSError` 子类）→ 退出 1、`missing_token`；缺 token（`SystemExit` 路径）→ 退出 1、`missing_token`；三路均无 traceback。`load_token` 的文件读取面（`src/backend/cbrowser/agent_executor/cli.py:285-296` 的 `stat`/`read_text`）触发的失败均为 `OSError` 家族，恰被新增分支覆盖。本轮 delta 与声明一致：`sites/cli.py` 640→646 行（+6，即新增分支）、测试 830→844 行（+14，即扩展断言），`runtime.py` 808 行未变；独立重跑 `tests/unit/test_t0380_site_framework.py` + `tests/unit/test_agent_executor_cli.py` 共 41 passed，与 Round 3 一致（扩展断言并入既有缺 token 用例，不新增用例数）。

### 本轮新发现

无新增 finding（0 条）。

## 结论

- 前轮 finding 复核：f0011 已消除，`--token-file` 不可读的 `OSError` 不再误分类为 `internal_error`。
- 本轮新发现：0 条；无未解决 critical / important / minor。
- 未进表的提示：文件过大维持 Round 3 结论——`src/backend/cbrowser/agent_executor/sites/runtime.py` 808 行（达 800 行线）、`src/backend/cbrowser/agent_executor/sites/cli.py` 646 行、`tests/unit/test_t0380_site_framework.py` 844 行，均超提示线，按降级规则仅提示不进表；本轮 `cli.py` 仅净增 6 行转换分支。残留观察（非本轮修复引入、不另出 finding）：`--token-file` 指向非法 UTF-8 文件时 `UnicodeDecodeError`（`ValueError` 家族，非 `OSError`）仍由顶层兜底压为 `internal_error`（探针确认退出 1、信封成立、无 traceback、无泄漏）；该路径在 Round 3 交付时即存在，非 f0011 修复引入，后续可顺带将转换扩至 `(OSError, UnicodeDecodeError)`。Round 3 其余残留观察本轮 diff 未触及，维持原观察。
- 总体判断：f0011 真实消除，无回归、无新增缺陷，AC 打勾全部独立成立。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。41 项单测重跑全绿，含 list/info/schema 信封与未知站点非零退出用例。
- AC-0002：TICK-VALID，re_verified。缺 `--profile` 用例全绿且本轮 diff 未触及该路径，配置不参与 Profile 解析的代码结论不变。
- AC-0003：TICK-VALID，re_verified。临时目录覆写与加载失败结构化用例全绿，本轮仅增 token 转换分支未触及注册表。
- AC-0004：TICK-VALID，re_verified。网络策略预检与显式覆盖开关用例全绿，本轮 diff 未触及策略路径。
- AC-0005：TICK-VALID，re_verified。IIFE 同源 fetch、等待/预热/大整数与非 JSON 容错用例全绿，`runtime.py` 本轮未改（808 行不变）。
- AC-0006：TICK-VALID，re_verified。风控信号识别、熔断中止不重试与协同链接用例全绿。
- AC-0007：TICK-VALID，re_verified。确认门禁与串行锁用例全绿，本轮 token 转换不改变锁键与确认路径。
- AC-0008：TICK-VALID，re_verified。0600 原子配置、拒 profile 键用例全绿；f0011 探针三路（不存在/目录/缺失 token）均为 `missing_token` 信封、无 traceback，新增分支同样种子脱敏。

coverage = 8/8

verdict: PASS
