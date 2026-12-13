# Task review t0380（reviewer_focus: 测试）

- task：`t0380_site_cli_framework_and_runtime`
- spec：`docs/tasks/t0380_site_cli_framework_and_runtime/task.md`
- diff_anchor：`563591870544eee124c688c8170236caff858688`
- target：`git diff 563591870544eee124c688c8170236caff858688`
- round：1
- reviewed_at：2026-12-13T18:13:08+08:00

reviewed_scope: e411008248a1bce4

## Findings

### t0380_test_f0001 - 同源 fetch 空体/非 JSON 与端到端大整数证据为预制 dict 标记，未触达真实解析路径

- 严重度：important
- 锚点：AC-0005（空 body 或非 JSON HTML 响应返回结构化结果、16 位及以上整数 ID 转字符串）
- 位置：`tests/unit/test_t0380_site_framework.py:381-387`、`tests/unit/test_t0380_site_framework.py:390-395`
- 问题：381-387 行把已预制为预期输出形状的 dict（`{"empty": True}`、`{"non_json": True, "body_preview": "<html>"}`）喂给 `parse_fetch_payload`，只断言标记原样保留；生产字符串分支（`src/backend/cbrowser/agent_executor/sites/runtime.py:491-505`：空串、HTML 文本解析失败）与页面侧 JS 空体/非 JSON 分支（`runtime.py:472-481`，371-373 行子串断言亦未覆盖）从未被执行，字符串分支回归（如重新抛出解码异常）测试仍全绿。390-395 行 `fetch_raw` 为含 int 的 dict、绕过字符串化路径，且只断言 `status == 200`，未断言大整数 ID 被保留为字符串。系以预制输出冒充真实解析的假绿证据；reviewer 探针确认生产对 `""` 与 `"<html>..."` 字符串当前返回结构化结果，但实施测试未覆盖该路径。
- 建议：改为喂原始空串/HTML 文本并断言 `empty`/`non_json` 结构化结果；`same_origin_fetch` 端到端用例返回原始 JSON 文本（含 19 位整数）并断言 `data.id` 为字符串。

### t0380_test_f0002 - 预热用例以存在性断言代替首页优先顺序断言

- 严重度：important
- 锚点：AC-0005（先首页停留再页内导航预热）
- 位置：`tests/unit/test_t0380_site_framework.py:356-366`
- 问题：用例只断言最终 URL 与存在任意 `location.href =` 调用。复核 `FakeSession`（54-89 行）与 `ensure_target`（`runtime.py:603-621`）后确认：若实现跳过首页打开/等待、直接页内赋值为目标 URL，最终 URL 与存在性断言仍成立，用例照常通过；363 行注释所称「首页先打开」无对应断言（`calls` 中新页记录未被检查），停留顺序未验证。属存在即通过模式。
- 建议：断言调用序列顺序（首页 `new_page`/导航在页内赋值之前），并覆盖停留参数路径。

### t0380_test_f0003 - Profile 配置夹具与注释不符，未实际检验「不读配置文件 Profile」条款

- 严重度：minor
- 锚点：AC-0002（不从本地配置文件读取默认 Profile）
- 位置：`tests/unit/test_t0380_site_framework.py:201-213`
- 问题：203 行注释称配置「错误地携带了 profile」，205 行夹具实际仅含 `default_project`，不含 profile 键。若 CLI 回归为读取配置文件中的 profile 兜底，本用例仍因夹具无该键而通过；核心「缺 `--profile` 拒绝」断言本身真实有效，故仅为条款覆盖缺口。
- 建议：夹具写入带 profile 键的手工配置并传入 `--config`，仍断言 `profile_required` 与非零退出码。

### t0380_test_f0004 - 风控 Signal 中 Turnstile 无测试输入，CLI 信封与不重试未直接断言

- 严重度：minor
- 锚点：AC-0006（Turnstile 信号、立即中止不重试、标准错误信封）
- 位置：`tests/unit/test_t0380_site_framework.py:401-416`
- 问题：401-406 行覆盖 captcha/punish/429/login_wall，未含 AC 明列的 Turnstile 文本（`runtime.py:107`）；409-416 行仅在单元层断言 `assert_no_risk` 抛出与协同 URL，未经 CLI 断言信封中的信号摘要与处理函数不被重试。此二者为已有真实覆盖之外的扩展缺口（captcha 中止逻辑已真实触达生产代码）。
- 建议：补 Turnstile/baxia/risk_handler 输入用例；补一条 handler 触发风控的 CLI 用例，断言信封字段与 handler 调用次数不增加。

## 结论

- 前轮 finding 复核：不适用（Round 1）
- 改测方向复核：无（diff 仅新增 `tests/unit/test_t0380_site_framework.py`，未修改或删除既有测试，无迁就实现的改测）
- 本轮新发现：4 条
- 未进表的提示：可选覆盖扩展——未见经顶层入口/subprocess 执行 `cbrowser-agent site ...` 的测试（现均为进程内调用），schema 无参数全量分支亦未覆盖；确认门禁与凭据脱敏在 CLI 层未直接断言（现为单元函数级）；191-194 行全等断言由实际 error 自证，仅验证顶层键集，已由其后错误码断言补足。危险模式扫描未见 skip/only、恒真断言、注释断言、删测试或阈值掩盖；`FakeSession`/`FakeControl` 位于会话与控制面系统边界，符合已批准的 Mock 会话策略。独立重跑 `tests/unit/test_t0380_site_framework.py` 17 项全部通过。
- 总体判断：AC-0005 空体/非 JSON 与预热顺序两处测试为假绿，important 未解决且该 AC 打勾作废，FAIL。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_site_list_info_schema_envelopes` 经 stdout 捕获断言 list/info/schema 信封字段与未知站点 `site_not_found` 非零退出，独立重跑通过。
- AC-0002：TICK-VALID，re_verified。`test_site_action_requires_explicit_profile` 以真实 CLI 调用断言缺 `--profile` 时 `profile_required` 与非零退出码（配置文件 profile 条款缺口见 f0003，为 minor）。
- AC-0003：TICK-VALID，re_verified。`test_adapter_dir_overrides_and_missing_dir_errors` 以临时目录真实适配器文件执行并断言标记返回、环境变量发现与缺失目录 `adapter_load_failed`。
- AC-0004：TICK-VALID，re_verified。单元用例加 CLI 用例断言策略不匹配阻断与显式覆盖开关放行，触达生产预检逻辑。
- AC-0005：TICK-VOID，re_verified。空体/非 JSON 以预制 dict 冒充解析结果、预热仅存在性断言（f0001、f0002），该 AC 两项条款无可信测试支撑。
- AC-0006：TICK-VALID，re_verified。`test_detect_risk_signal` 与 `test_risk_breaker_aborts_without_retry` 真实断言信号识别、中止与协同 URL（Turnstile 与信封扩展见 f0004，为 minor）。
- AC-0007：TICK-VALID，re_verified。`test_confirmation_gate` 断言写/发布确认门禁，`test_profile_lock_conflict` 以真实 flock 断言同 Profile 冲突与释放后重获。
- AC-0008：TICK-VALID，re_verified。`test_site_config_atomic_0600_and_profile_rejection` 断言 0600 原子写与 profile 键拒绝，`test_scrub_secrets_never_leaks` 与凭据用例断言无明文泄漏。

coverage = 8/8

verdict: FAIL

## Round 2 (2026-12-13T18:26:30+08:00)

reviewed_scope: 884cd269252bc9cb

### 前轮 finding 复核

- t0380_test_f0001：已消除。`tests/unit/test_t0380_site_framework.py:432-437` 改喂原始空串 `""` 与 HTML 文本并断言 `empty`/`non_json`+`body_preview` 结构化结果，触达生产字符串分支（`src/backend/cbrowser/agent_executor/sites/runtime.py:536-550`）；`:428-430` 原始 JSON 文本断言大整数 `data.id` 为 `str`；`:440-478` 新增 Node 真实执行生成 JS（桩 `fetch` 依次返回大整数/字符串内数字、HTML、空体），断言 JS 侧空体/非 JSON 分支（`runtime.py:517-526`）与字符串字面量不被改写，reviewer 独立重跑该用例为 PASSED（非 skip）；`:481-492` `same_origin_fetch` 端到端断言 `status==200` 且 `data.id` 为字符串，不再仅查状态。
- t0380_test_f0002：已消除。`test_warmup_then_in_page_navigate`（`:376-404`）断言首页 `new_page(home)` 索引小于页内 `location.href =` 索引（`:390-399`）、两者之间存在 `location.href` 轮询、且 `dwell_seconds=0.05` 时总耗时 `>=0.045`（`:404`）；跳过首页、跳过等待或忽略 dwell 的回归均会使对应断言失败，停留参数路径已覆盖（对应 `runtime.py:744-751`）。
- t0380_test_f0003：已消除。夹具（`:214-218`）写入 `{"demo": {"profile": "prf_from_config", ...}}` 并经 `--config` 传入（`:225-226`），断言 `profile_required` 与非零退出码、且 `session_factory_calls == []`（`:231-233`）；实现侧 profile 检查先于 config 载入（`src/backend/cbrowser/agent_executor/sites/cli.py:362-369`，config 载入在 `:378`），回归为从配置兜底读取 profile 将改变错误码并触达 session 工厂。
- t0380_test_f0004：已消除。信号识别补 Turnstile、`baxia-dialog-content`、`risk_handler` 精确期望（`:503-505`，对应 `runtime.py:106-108`）；新增 CLI 用例 `test_cli_risk_envelope_and_no_retry`（`:751-776`）经真实 `run_site_command` 断言 `risk_blocked` 信封、协同 URL、信号字段与 handler 调用次数 `len(calls) == 1`（不重试）。

### 本轮 Findings

无新发现（0 条）。轮间新增回归段（`:606-776` 及 `:565-568` 等）逐条核对均触达生产逻辑：direct-endpoint 不绕过网络预检并断言 session 工厂未调用（`:609-633`）、adapter 回调抛错结构化（`:636-657`）、错误信封脱敏已注册 secret（`:660-679`）、锁按解析后 `profile_id` 命中（`:682-704`）、环境凭据提供者接线（`:707-729`）、不可序列化结果结构化（`:732-748`）；`FakeSession`/`_FakeControl` 仍位于会话与控制面系统边界，符合已批准的 Mock 会话策略。危险模式复扫：无删测、无恒真断言、无注释断言、无 `.only`、无阈值扩大；Node 可用性 skip 已调查（见未进表提示）。

## 结论

- 前轮 finding 复核：f0001、f0002、f0003、f0004 均已消除，依据为当前 diff 与独立重跑，不采信处置表自述。
- 改测方向复核：无。相对 diff_anchor，`tests/` 仅新增该测试文件，未修改或删除既有测试；轮间改动均为强化方向（原始输入替代预制 dict、Node 真实执行、顺序/dwell 断言、带 profile 键夹具、精确信号输入、CLI 信封断言），未见把断言迁就当前实现输出。
- 本轮新发现：0 条
- 未进表的提示：Node skip 已调查不计缺陷——`tests/unit/test_t0380_site_framework.py:446-447` 仅当 `shutil.which("node")` 为空时 skip，规范门禁 `scripts/run_gates.sh` 含依赖 npm/node 的 frontend suites，reviewer 在当前环境独立重跑该用例为 PASSED 而非跳过；node 缺失环境下页面侧 JS 分支证据将回落为子串断言（`:409-414`），属可选硬化。另：`schema` 无参数全量分支（`cli.py:328-339`）仍无直接用例（同一 `to_dict` 路径已由 list 与 schema-demo 覆盖，Round 1 提示保留）；CLI 风控用例信号以二选一断言（`:775`，输入同含两触发词），可用 Turnstile 单一文本精确钉住（单元层 `:503` 已精确）。独立重跑：本测试文件 25 项全部通过，邻近 `test_agent_executor_cli.py` 与 `test_cbrowser_agent_unified_cli.py` 共 16 项通过。
- 总体判断：四项前轮 finding 均以真实触达生产路径的断言消除，无新 blocking，PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_site_list_info_schema_envelopes`（`:170-204`）经 stdout 断言 list/info/schema 信封字段与未知站点 `site_not_found` 非零退出，独立重跑通过（无参数 schema 分支见未进表提示）。
- AC-0002：TICK-VALID，re_verified。带 profile 键的 `--config` 夹具下仍断言 `profile_required`、非零退出且 session 工厂未调用（`:210-233`）。
- AC-0003：TICK-VALID，re_verified。临时目录适配器经 `--adapter-dir` 返回外部标记、环境变量经 `load_registry` 覆写、缺失目录与回调抛错均返回 `adapter_load_failed`（`:251-286`、`:636-657`）。
- AC-0004：TICK-VALID，re_verified。单元预检加 CLI 不匹配阻断、显式覆盖放行与 direct-endpoint 不绕过三路断言（`:300-336`、`:609-633`）。
- AC-0005：TICK-VALID，re_verified。`wait_for_host` 跳过 `about:blank`（`:342-353`）、Cloudflare 等待与超时（`:356-373`）、预热顺序与 dwell（`:376-404`）、原始字符串解析与 Node 真实执行 JS 大整数/空体/非 JSON、端到端 `data.id` 为字符串（`:427-492`）均真实触达生产路径并独立重跑通过。
- AC-0006：TICK-VALID，re_verified。精确识别 captcha/punish/429/login_wall/Turnstile/baxia/risk_handler（`:498-506`），单元与 CLI 两层断言中止不重试、错误码与协同 URL（`:509-516`、`:751-776`）。
- AC-0007：TICK-VALID，re_verified。写/发布确认门禁（`:522-536`）、真实 flock 同 Profile 冲突与释放后重获（`:539-550`）、CLI 按解析后 profile_id 命中锁（`:682-704`）。
- AC-0008：TICK-VALID，re_verified。0600 原子写、顶层与嵌套 `profile`/`profile_id` 拒绝且既有文件不变（`:556-568`）、脱敏零泄漏（`:571-586`）、凭据 repr/缺失（`:589-603`）及 CLI 错误信封与环境凭据不泄漏（`:660-679`、`:707-729`）。

coverage = 8/8

verdict: PASS

## Round 3 (2026-12-13T18:35:19+08:00)

reviewed_scope: 988a38a60ed021be

### 前轮 finding 复核

- t0380_test_f0001-f0004：Round 2 已判消除，本轮复跑全文件确认无回归（见下），不重复立项。
- t0380_code_f0010（测试轴复核，三路逃逸）：已消除，依据为新用例真实触达生产路径的断言（`tests/unit/test_t0380_site_framework.py:779-830`），不采信处置表自述：
    - 循环引用：handler 返回自引用 dict（`:782-785`），经 `run_site_command` 分发与 `scrub_secrets`（`src/backend/cbrowser/agent_executor/sites/runtime.py:212-227` seen 守卫）后断言退出码 0 且 `data.self == "[circular]"`（`:796-797`）。reviewer 变异探针：将 `scrub_secrets` 换成无环守卫的朴素递归后同路径返回退出码 1、`internal_error`、无 `data.self`（`maximum recursion depth exceeded`），证明该断言可区分新旧行为，非恒真。
    - 锁失败：`--lock-dir` 指向普通文件子路径（`:800-806`），经生产 `ProfileLock.acquire` 的 OSError 包裹（`runtime.py:414-423`）断言退出码非零且 `error.code == "profile_lock_failed"`（`:812-813`）；若包裹缺失则顶层兜底只会给出 `internal_error`，精确码断言可区分。
    - 缺 token：未注入 `session_factory`（`:823-828`），故走生产 `_build_session` 的 `load_token` 分支（`src/backend/cbrowser/agent_executor/sites/cli.py:561-567` 捕获 `SystemExit`）；删除 `CBROWSER_AGENT_TOKEN` 并以 `CBROWSER_TOKEN_FILE` 指向不存在文件（`:819-820`）使夹具与本机默认 token 文件隔离，断言 `error.code == "missing_token"`（`:829-830`）。探针确认底层 `load_token`（`src/backend/cbrowser/agent_executor/cli.py:294-309`）在该环境直接抛 `SystemExit` 明文、集成路径返回 `missing_token` 信封，证明包裹分支承重；若包裹被删，`SystemExit`（BaseException）将穿透顶层 `except Exception`（`cli.py:280-286`）使测试报错。
- 危险模式复扫（仅新增段）：无恒真/存在性断言（均为退出码 + 精确错误码/标记等值断言）、无条件执行的 expect、无注释断言、无 `.only`、无阈值扩大；唯一 `.skip`（node 不可用）为 Round 1 已调查项，本轮重跑该用例实际执行通过。

### 本轮 Findings

无新发现（0 条）。`FakeSession`/`_FakeControl` 仍仅位于 CDP 会话与控制面系统边界，符合已批准的 Mock 会话策略；新用例中途未 mock 被测的脱敏/锁/token 生产逻辑本身。

## 结论

- 前轮 finding 复核：test f0001-f0004 已于 Round 2 消除且本轮无回归；code f0010 三路逃逸均有真实触达生产路径的新用例钉住（见上变异探针），消除成立。
- 改测方向复核：无。相对 Round 2 交付（轮间仅 f0010 修复 + 2 个新用例），`tests/unit/test_t0380_site_framework.py:779-830` 为纯新增函数，未修改或删除既有测试的预期，未见把断言迁就当前实现输出；相对 diff_anchor，`tests/` 仅新增该文件（830 insertions、0 deletions）。
- 本轮新发现：0 条
- 未进表的提示：可选覆盖扩展——循环引用仅测 dict 自引用一路，list/tuple 自引用与共享（非循环）子引用未直接钉住（探针确认生产对共享子 dict 正确重复展开、不误标 `[circular]`，因 seen 在 finally 中 discard，`runtime.py:226-227`）；缺 token 用例断言错误码但未断言 stderr 无明文（`_run_capture` 仅解析 stdout，`:161-164`）。均为可加可不加的硬化项，不阻断。
- 独立重跑：两条新用例 2 passed；本文件 27 项 + 邻近 `test_agent_executor_cli.py`、`test_cbrowser_agent_unified_cli.py` 共 16 项，合计 43 passed，零回归。
- 总体判断：f0010 三路逃逸修复由非空断言钉住、既有覆盖零回归，AC 打勾全部成立，PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_site_list_info_schema_envelopes` 经 stdout 断言 list/info/schema 信封字段与未知站点 `site_not_found` 非零退出，本轮全文件重跑通过（27 项）。
- AC-0002：TICK-VALID，re_verified。带 profile 键的 `--config` 夹具下仍断言 `profile_required`、非零退出且 session 工厂未调用（`:210-233`），本轮重跑通过。
- AC-0003：TICK-VALID，re_verified。临时目录适配器覆写、环境变量发现、缺失目录与回调抛错均返回结构化 `adapter_load_failed`（`:251-286`、`:636-657`），本轮重跑通过。
- AC-0004：TICK-VALID，re_verified。单元预检加 CLI 不匹配阻断、显式覆盖放行与 direct-endpoint 不绕过三路断言（`:300-336`、`:609-633`），本轮重跑通过。
- AC-0005：TICK-VALID，re_verified。about:blank 跳过、Cloudflare 等待、预热顺序与 dwell、原始字符串解析、Node 真实执行 JS 大整数/空体/非 JSON 与端到端 `data.id` 字符串（`:342-492`），本轮重跑通过。
- AC-0006：TICK-VALID，re_verified。精确识别 captcha/punish/429/login_wall/Turnstile/baxia/risk_handler，单元与 CLI 两层断言中止不重试、错误码与协同 URL（`:498-516`、`:751-776`），本轮重跑通过。
- AC-0007：TICK-VALID，re_verified。确认门禁（`:522-536`）、真实 flock 同 Profile 冲突与释放后重获（`:539-550`）、按解析后 profile_id 命中锁（`:682-704`），新增锁目录不可建时 `profile_lock_failed` 信封（`:799-813`），本轮重跑通过。
- AC-0008：TICK-VALID，re_verified。0600 原子写拒 profile 键（`:556-568`）、脱敏零泄漏与凭据用例（`:571-603`、`:660-679`），新增循环引用经脱敏后成功信封 `[circular]`（`:782-797`）与缺 token 结构化 `missing_token`（`:816-830`）不泄漏明文、不抛 traceback，本轮重跑通过。

coverage = 8/8

verdict: PASS

## Round 4 (2026-12-13T18:43:18+08:00)

reviewed_scope: f990eaa863e7ff0f

### 前轮 finding 复核

- t0380_test_f0001-f0004：Round 2 已判消除、Round 3 复跑确认，本轮全文件加邻近回归（43 passed，见下）无回归，不重复立项。
- t0380_code_f0011（测试轴复核）：已消除，依据为扩展断言真实触达生产路径且可区分新旧分类，不采信实施侧自述：
    - 生产链：`--token-file` 为 reserved 值标志（`src/backend/cbrowser/agent_executor/sites/cli.py:48`，`:125-141` 消费入 `reserved["token_file"]`），经 `_build_session` 的 `reserved`（`:445`、`:559`）进入 `load_token` 显式文件分支（`src/backend/cbrowser/agent_executor/cli.py:295-296`，优先于 env 与默认文件，不回落 SystemExit 分支），`_read_token_file` 的 `stat`（`:286`）对不存在路径抛 `FileNotFoundError`；修复后由 `except OSError` 转 `SiteError("missing_token", ...)`（`sites/cli.py:568-573`），旧行为则穿透至顶层 `except Exception` 的 `internal_error`（`sites/cli.py:280-286`）。
    - 测试链：`test_missing_token_is_structured_not_systemexit` 新增第二场景（`tests/unit/test_t0380_site_framework.py:832-844`），未注入 `session_factory`（`:839-841` 仅 registry/control 工厂，control fake 位于控制面边界），故真实走上述 `_build_session`/`load_token` 路径，断言退出码非零且 `error.code == "missing_token"`（`:843-844`，等值断言）。
    - 变异判别探针（内存执行、不改仓库文件）：独立脚本按测试原环境（删 `CBROWSER_AGENT_TOKEN`、默认 token 文件指向不存在路径）复跑两场景——当前生产两场景均为退出 1、`missing_token`；将 `sites/cli.py` 源码在内存删去 OSError 分支（即 pre-f0011 行为）后，场景一仍为 `missing_token`（SystemExit 分支未受影响）、场景二变为 `internal_error`。证明 `:844` 断言在旧分类下必失败，且场景二不可能靠 SystemExit 回落假绿，判别力成立、非恒真。
    - 危险模式复扫（仅新增段）：退出码加精确错误码等值断言，无恒真/存在性/条件执行断言、无注释断言、无 `.only`、无阈值扩大；未 mock 被测的 `load_token` 本身。

### 本轮 Findings

无新发现（0 条）。

## 结论

- 前轮 finding 复核：test f0001-f0004 维持消除且无回归；code f0011 的 OSError→`missing_token` 修复由新增第二场景钉住，变异探针证明新旧可区分，测试轴确认消除。
- 改测方向复核：无迁就实现。扩展为纯新增场景（`:832-844`）加精确错误码断言，场景一原断言（`:829-830`）原样保留，未把旧预期改成当前实现输出；归因明确（code f0011 修复补覆盖）。
- 本轮新发现：0 条
- 未进表的提示：可选硬化——扩展断言仅钉退出码与错误码，未钉 `message` 不含本机绝对路径（探针见修复后 message 含该路径，仅路径非凭据）与 stderr 无明文，与 Round 3 提示同类，不阻断。
- 独立重跑：目标两用例 2 passed；本文件加 `test_agent_executor_cli.py`、`test_cbrowser_agent_unified_cli.py` 合计 43 passed，零回归。探针与重跑均未修改仓库文件（`git status` 与派审前一致），`reviewed_scope` 指纹经 monitoring 重算与本轮值一致。
- 总体判断：f0011 扩展断言真实判别、既有覆盖零回归，AC 打勾全部成立，PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_site_list_info_schema_envelopes` 经 stdout 断言 list/info/schema 信封字段与未知站点 `site_not_found` 非零退出，本轮全文件重跑通过（43 项合计）。
- AC-0002：TICK-VALID，re_verified。带 profile 键的 `--config` 夹具下仍断言 `profile_required`、非零退出且 session 工厂未调用（`:210-233`），本轮重跑通过。
- AC-0003：TICK-VALID，re_verified。临时目录适配器覆写、环境变量发现、缺失目录与回调抛错均返回结构化 `adapter_load_failed`（`:251-286`、`:636-657`），本轮重跑通过。
- AC-0004：TICK-VALID，re_verified。单元预检加 CLI 不匹配阻断、显式覆盖放行与 direct-endpoint 不绕过三路断言（`:300-336`、`:609-633`），本轮重跑通过。
- AC-0005：TICK-VALID，re_verified。about:blank 跳过、Cloudflare 等待、预热顺序与 dwell、原始字符串解析、Node 真实执行 JS 大整数/空体/非 JSON 与端到端 `data.id` 字符串（`:342-492`），本轮重跑通过。
- AC-0006：TICK-VALID，re_verified。精确识别 captcha/punish/429/login_wall/Turnstile/baxia/risk_handler，单元与 CLI 两层断言中止不重试、错误码与协同 URL（`:498-516`、`:751-776`），本轮重跑通过。
- AC-0007：TICK-VALID，re_verified。确认门禁（`:522-536`）、真实 flock 同 Profile 冲突与释放后重获（`:539-550`）、按解析后 profile_id 命中锁（`:682-704`），锁目录不可建时 `profile_lock_failed` 信封（`:799-813`），本轮重跑通过。
- AC-0008：TICK-VALID，re_verified。0600 原子写拒 profile 键（`:556-568`）、脱敏零泄漏与凭据用例（`:571-603`、`:660-679`）、循环引用 `[circular]`（`:782-797`），缺 token 两路（默认缺失 `:816-830` 与显式 `--token-file` 不存在 `:832-844`）均结构化 `missing_token`，变异探针证明后者可区分旧 `internal_error`，本轮重跑通过。

coverage = 8/8

verdict: PASS
