# Task review t0384（reviewer_focus: 代码）

- task：`t0384_overseas_utility_sites_cli`
- spec：`docs/tasks/t0384_overseas_utility_sites_cli/task.md`
- diff_anchor：`88efea4ad2af07116b80f73bc713e262ea6bdf8c`
- target：`git diff 88efea4ad2af07116b80f73bc713e262ea6bdf8c`
- round：1
- reviewed_at：2026-12-13T22:56:05+08:00

reviewed_scope: 7892df3cf063ef79

## Findings

### t0384_code_f0001 - VCC 默认卡片有效期掩码 fail-open，非 MM/YY 格式明文进 stdout

- 严重度：important
- 锚点：AC-0002
- 位置：`src/backend/cbrowser/agent_executor/sites/vcc.py:41-45`、`src/backend/cbrowser/agent_executor/sites/vcc.py:65`
- 问题：`mask_expiry` 仅掩 `\d{2}/\d{2}`，其余格式原样返回（`12/2029`、`2029-12`、`Dec 29` 探针均明文）；框架敏感键正则不含 `expiry`（`src/backend/cbrowser/agent_executor/sites/runtime.py:183-187`），CLI 输出脱敏救不回，探针 `parse_cards_table` + `scrub_secrets` 后 `expiry=12/2029` 仍在 stdout 负载中。卡号/CVV 键被框架整键脱敏，唯有效期漏。
- 建议：`mask_expiry` 对非空且非已掩码值一律返回 `**/**`，补 `12/2029` 等格式用例。

### t0384_code_f0002 - VCC 登录墙映射不全且 `_require_logged_in` 空 content 绕过

- 严重度：important
- 锚点：AC-0004
- 位置：`src/backend/cbrowser/agent_executor/sites/vcc.py:125-145`、`src/backend/cbrowser/agent_executor/sites/vcc.py:148-152`
- 问题：`_session_user` 仅映射业务码 10111/401 或含「未登录」，探针码 10001（session expired）/403 抛 `cdp_error` 而非标准 `login_wall` 熔断，与来源文档「HTTP 401 或 `code !== 0` 判定已过期」（`assets/skills/cbrowser-agent/sites/vcc_agency.md:14`）不符；会话检查与余额取数间过期时 `_api` 同样把 10111 抛成 `cdp_error`。另 `_api` 把 null content 包成 `{"content": None}` 后 `_require_logged_in` 判定放行（探针确认），空会话被当已登录。
- 建议：`/um/user/current` 非 0 码统一映射未登录、余额等接口未登录码映射 `login_wall`、`_require_logged_in` 按真实用户键（id/userId/username）存在性判定。

### t0384_code_f0003 - 列表型 API content 被包装导致 recharges/daily/notifications 恒返空

- 严重度：important
- 锚点：行为缺陷（范围「`recharges`/`daily-consume`/`notifications`」）
- 位置：`src/backend/cbrowser/agent_executor/sites/vcc.py:131-132`、`src/backend/cbrowser/agent_executor/sites/vcc.py:244-267`
- 问题：`_api` 对非 dict content 返回 `{"content": content}`，三处「content 为 list 直接用」分支成死代码；探针 content 为列表时 `_recharges` 提取结果为 `[]`，真实记录被静默吞成空列表（错答案而非报错）。
- 建议：`_api` 直接返回 content 本体（或三处先解包 `content` 键），补列表型 content 用例。

### t0384_code_f0004 - Flower overview/traffic 未做登录墙检查，未登录返成功 JSON

- 严重度：important
- 锚点：AC-0004
- 位置：`src/backend/cbrowser/agent_executor/sites/flower.py:157-168`、`src/backend/cbrowser/agent_executor/sites/flower.py:197-209`（对比 `src/backend/cbrowser/agent_executor/sites/flower.py:191-192` 的 services 检查）
- 问题：`_overview` 无登录表单复检直接返 excerpt；`_traffic` 传显式 `service_id` 跳过 `_services` 的登录墙检查。部署记录自证未登录下 overview 返回成功结构化 JSON（登录页文案）而非 `risk_blocked/login_wall`，与 AC-0004「登录过期准确触发标准化熔断」不符（`docs/tasks/t0384_overseas_utility_sites_cli/progress.md:34`）。
- 建议：抽共用登录表单复检，`_overview` 与 `_traffic`（含显式 id 路径、打开 productdetails 后）同源抛 `login_wall`。

### t0384_code_f0005 - Flower 自由文本面订阅 URL 按路径 token 形态漏脱敏

- 严重度：important
- 锚点：AC-0003
- 位置：`src/backend/cbrowser/agent_executor/sites/flower.py:48`、`src/backend/cbrowser/agent_executor/sites/flower.py:56`、`src/backend/cbrowser/agent_executor/sites/flower.py:161-167`
- 问题：三处自由文本（services `text` 无 handler 层脱敏、overview `excerpt`、traffic `plan` 捕获）仅依赖框架按 `/sub|token=` 形态的 HTTP 模式（`src/backend/cbrowser/agent_executor/sites/runtime.py:175-178`）；探针 `https://example.com/link/<token>`、`/clash/<token>` 经 handler 脱敏与 CLI `scrub_secrets` 后均原样保留，且 `parse_traffic` 把 URL 带入 `plan` 字段。AC-0003 要求输出绝不现订阅明文，与「全部订阅链接脱敏移除」不符。
- 建议：flower 层先剥全部 URL 子串再解析/输出（或去掉自由文本字段）、`plan` 捕获限行内无 URL，补路径-token 形态用例。

### t0384_code_f0006 - VCC orders 表格行原样返回，未分组 PAN/中文有效期绕过脱敏

- 严重度：minor
- 锚点：行为缺陷（安全；范围风险「全部输出必经公共脱敏器清洗」）
- 位置：`src/backend/cbrowser/agent_executor/sites/vcc.py:397-399`
- 问题：`_orders` 行值逐字返回，仅靠框架分组 PAN 与英文敏感键模式；探针行 `{"卡号":"4111111111111111","有效期":"12/29"}` 经 `scrub_secrets` 后 PAN 与有效期均明文（仅英文 `CVV` 键被整键脱敏）。页面若含未分组完整卡号即进 stdout。
- 建议：orders 行输出前对 13-19 位连续数字与日期型有效期做掩码，或对卡号类列头（中英文）丢弃/掩码。

### t0384_code_f0007 - traffic 套餐名对「套餐名称：」标签多截「名称：」前缀

- 严重度：minor
- 锚点：AC-0003
- 位置：`src/backend/cbrowser/agent_executor/sites/flower.py:66`
- 问题：探针 `套餐名称：Global Acceleration Max` 解析得 `plan="名称：Global Acceleration Max"`；测试夹具本身即该标签形态（`tests/unit/test_t0384_overseas_utility_sites.py:223`）但未断言 plan。`下次重置日期：` 同理不匹配，返空（探针确认）。
- 建议：标签正则容忍 `名称/日期` 后缀（如 `(?:名称)?[：:]`），补 plan/next_reset 断言。

### t0384_code_f0008 - Turnstile 自动通过检测读容器 aria-checked，父文档测不到通过信号

- 严重度：minor
- 锚点：AC-0002（范围 login「检测 Turnstile 是否自动通过」）
- 位置：`src/backend/cbrowser/agent_executor/sites/vcc.py:181-195`
- 问题：检测在父文档查容器/iframe 元素的 `aria-checked` 属性；Turnstile 通过信号在父窗口是隐藏 `cf-turnstile-response` 输入值，`aria-checked` 位于跨源 challenges iframe 内父文档不可读。组件存在时即使自动/人工已通过也等满 8 秒熔断，登录永不放行（方向安全、零输入熔断本身成立，探针与测试均确认零 input）。
- 建议：改读隐藏 token 域非空判通过，token 为空才熔断。

### t0384_code_f0009 - Flower traffic 的 service_id 未校验直接拼 URL

- 严重度：minor
- 锚点：行为缺陷（输入校验）
- 位置：`src/backend/cbrowser/agent_executor/sites/flower.py:200-207`
- 问题：外部 `service_id` 字符串未经数字校验拼入 `/clientarea.php?action=productdetails&id={service_id}`，`1&action=services`、`../` 等可改查询/路径。操作者自有参数、同源风险有限，故 minor。
- 建议：强制 `^\d+$`（与 `filter_active_services` 提取口径一致），否则 `invalid_params`。

## 结论

- 本轮新发现：9 条（important 5、minor 4）
- 未进表的提示：`vcc.py` 423 行达实现文件 400 行提示阈值（仅提示）；`_login` 圈复杂度约 15（`src/backend/cbrowser/agent_executor/sites/vcc.py:172-232`，建议后续拆分）；点击后即时读状态无沉降等待两处（两步验证 URL 检查 `vcc.py:211-215`、卡详情弹窗即时 evaluate `vcc.py:339-340`）与 cards 仅等行数不等待 Balance 列填完（`vcc.py:321-327`）有时序 flake 风险；`alias` 兜底参数被 schema 必填 `credential_alias` 遮蔽不可达（`vcc.py:415`、`flower.py:225`）；域名正则放行 `-.com`/`a..com`/`-bad.com` 而拒尾点合法 FQDN（探针，主校验对 scheme/@/路径/空格有效）；已核无硬编码 `173`/条目名/资金写动作，reveal 门禁在任何页面副作用前（`vcc.py:306-312`）且原始 PAN/CVV/有效期经注册密钥+整键脱敏不进 stdout（重跑单测 10 passed 确认）
- 总体判断：核心门禁（reveal 前置、Turnstile 零输入熔断、默认掩码卡号/CVV、无资金动作、凭据别名必填）成立，但有效期漏脱敏、登录墙映射、列表吞空、flower 登录墙与订阅脱敏共 5 处 important 阻断，FAIL
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。注册表/网络策略/动作集合与重跑 10 passed 单测一致，框架强制显式 `--profile`（`src/backend/cbrowser/agent_executor/sites/cli.py:369-383`），两站动作表无资金/续费/重置命令。
- AC-0002：TICK-VOID，re_verified。reveal 门禁与框架脱敏成立，但默认卡片有效期对非 MM/YY 格式明文进 stdout（探针 12/2029），未满足「默认仅输出掩码有效期」。
- AC-0003：TICK-VOID，re_verified。域名主校验、CF 等待、services 过滤与流量数值提取成立（重跑单测确认），但探针路径-token 订阅 URL（`https://example.com/link/<token>`）经 handler 与 CLI 脱敏后原样进入 plan/services 文本，「绝不出现订阅明文」未全满足。
- AC-0004：TICK-VOID，trust_prior。部署记录完整（代理核对/切换/还原、结构化回执、无写操作，生产代码 grep 零 `173` 硬编码已复核），但记录本身与代码显示 flower overview 未登录返成功 JSON、VCC 登录墙仅覆盖 10111/401 码，不满足「登录过期准确熔断」一般性要求，且部署环境无法由 reviewer 重跑。

coverage = 3/4

verdict: FAIL

## Round 2 (2026-12-13T23:03:17+08:00)

- task：`t0384_overseas_utility_sites_cli`
- round：2
- reviewed_at：2026-12-13T23:03:17+08:00

reviewed_scope: 27cc5727368b63b1

## Findings

### t0384_code_f0010 - Flower 路径 token 订阅脱敏仍漏 /clash/ 等路径段，R1 探针未全消除

- 严重度：important
- 锚点：AC-0003
- 位置：`src/backend/cbrowser/agent_executor/sites/runtime.py:181-184`、`src/backend/cbrowser/agent_executor/sites/flower.py:48`、`src/backend/cbrowser/agent_executor/sites/flower.py:56`
- 问题：重跑 R1 探针：`https://example.com/link/<token>` 已变 `[redacted]`，但 `https://example.com/clash/AbC123tokenXYZ999` 经 `redact_sensitive_text`、`parse_traffic`（`plan="P https://example.com/clash/..."`）与 `filter_active_services` 的 `text` 均原样保留；裸路径 `/<token>`、`/api/<token>` 同样漏。`_SUBSCRIPTION_PATH_RE` 只枚举 `link|sub|subscribe|s` 路径段，`clash` 等客户端段不在内，与 AC-0003「输出 JSON 中绝不出现订阅明文 URL」不符（f0005 修不彻底）。
- 建议：flower 自由文本面（traffic `plan`、overview `excerpt`、services `text`）在解析/输出前剥全部 `https?://` URL 子串（这些字段本不需要 URL；services 内部 `productdetails` href 单独保留）；或 runtime 改任意长 opaque 路径段匹配并含 `clash/surge/shadowrocket/trojan` 等段。补 `/clash/` 与裸路径 token 用例。

### t0384_code_f0011 - VCC 余额等接口登录过期码仍抛 cdp_error，非 login_wall 熔断

- 严重度：minor
- 锚点：AC-0004
- 位置：`src/backend/cbrowser/agent_executor/sites/vcc.py:137-142`、`src/backend/cbrowser/agent_executor/sites/vcc.py:252-255`
- 问题：探针：session 检查返回 code 0 + `id` 后，balance 接口返回 10111/401/10001（msg 未登录）→ `SiteError cdp_error`，非 `RiskBlockedError/login_wall`。`_session_user` 的 any-code 映射（`vcc.py:149-160`）只覆盖前检，`_api` 本体非零码统一 `cdp_error`；检查后过期或接口级未登录不触发标准化熔断（f0002 残留子项）。窗口窄、重试后前检即熔断，故 minor。
- 建议：`_api` 对登录类码（10111/401 或 msg 含未登录/session expired）映射 `login_wall`，或 balance/recharges/daily-consume/notifications 入口捕获带业务码的 `SiteError` 转 `risk_error("login_wall")`。

### t0384_code_f0012 - \_api 直返 list 后 \_balance/parse_balance 未防非 dict 崩溃

- 严重度：minor
- 锚点：行为缺陷（f0003 修复回归）
- 位置：`src/backend/cbrowser/agent_executor/sites/vcc.py:126-146`、`src/backend/cbrowser/agent_executor/sites/vcc.py:88-96`、`src/backend/cbrowser/agent_executor/sites/vcc.py:255`
- 问题：探针：balance content 为 list（`[{"balance":1}]`，被 `_api` 直返）→ `parse_balance(list)` 抛 `AttributeError: 'list' object has no attribute 'get'`，handler 层无结构化错误。CLI 层（`src/backend/cbrowser/agent_executor/sites/cli.py:477-482`）兜为 `internal_error` 信封，无明文泄漏、无成功错数，但 `_api` 标注 `dict` 却返 `dict|list` 的类型面未贯穿 `_balance` 消费方（recharges 等三处已处理 list）。
- 建议：`parse_balance`/`_balance` 对非 dict content 返回空字段或抛结构化 `SiteError`；`_api` 签名标注 `dict | list`。

### t0384_code_f0013 - VCC orders 值级脱敏残留 YYYY-MM 有效期与中文 CVV 列头值

- 严重度：minor
- 锚点：行为缺陷（范围风险「全部输出必经公共脱敏器清洗」）
- 位置：`src/backend/cbrowser/agent_executor/sites/vcc.py:57-64`、`src/backend/cbrowser/agent_executor/sites/vcc.py:416-420`
- 问题：R1 探针（连续 PAN、`12/29`）已掩码；残留探针：cell `2029-12` 原样（`YYYY-MM` 有效期形态不在 MM/YY 正则内）、`Dec 29` 原样；行 `{"安全码":"987"}` handler 输出 `987`（值级 scrub 看不到中文 CVV 列头，CLI 敏感键正则不含「安全码」，`scrub_secrets` 后仍明文）。f0006 主体已修，形态/列头面未全覆盖。
- 建议：`_orders` 按列头敏感词（卡号/有效期/CVV/安全码/pan/expiry 等中英）对整值掩码，再叠加 cell 形态掩码；cell 正则补 `YYYY-MM` 与英文月名有效期形态。

### t0384_code_f0014 - traffic 到期日/下次重置日对「日期」标签形态仍返空

- 严重度：minor
- 锚点：AC-0003
- 位置：`src/backend/cbrowser/agent_executor/sites/flower.py:73`、`src/backend/cbrowser/agent_executor/sites/flower.py:75`
- 问题：探针：`套餐名称：Global...` 的 plan 前缀已修（值干净），但 `到期日期：2027/01/02` + `下次重置日期：2026/08/02` → `expiry=""`、`next_reset=""`（「日」版标签正常）。模式 `到期日[：:\s]*`、`下次重置日[：:\s]*` 容不下「期」后缀；落空时 handler 返空字段（无泄漏），与 AC-0003「准确提取到期日、重置日」对该标签形态不符（f0007 部分残留）。
- 建议：模式改 `到期日(?:期)?[：:\s]*`、`下次重置日(?:期)?[：:\s]*`，补日期标签断言。

## 结论

- 前轮 finding 复核（以当前 diff + 探针为准，重跑单测 15 passed）：t0384_code_f0001 已消除（`mask_expiry/mask_cvv` wholesale，`12/2029`、`2029-12`、`Dec 29` 探针全掩码，`vcc.py:41-54`）；f0002 主体已消除（session 任意业务码经 `_session_user` 映射未登录、任意码/空 content/`{}`/标量 content 经 `_require_logged_in` 正向 id 检查均抛 `login_wall`，探针 10111/401/403/10001/50000 全过，`vcc.py:149-167`），余额接口竞态残留另立 f0011；f0003 已消除（`_api` 直返 dict/list，recharges/daily-consume/notifications 列表探针均非空，`vcc.py:143-146`），list 崩溃回归另立 f0012；f0004 已消除（overview、traffic 显式/隐式 service_id 在 `login_form=true` 时均抛 `login_wall`，`flower.py:163-166,172,213,228`）；f0005 未消除（`/link/` 已脱敏、`/clash/` 仍漏，另立 f0010）；f0006 主体已消除（连续/分组 PAN 与 `12/29` 探针已掩码），残留形态另立 f0013；f0007 部分消除（plan 前缀已修，日期标签残留另立 f0014）；f0008 已消除（改读 `cf-turnstile-response` token 域非空判通过、容器 `aria-checked` 已删，`vcc.py:198-205`；present 且 token 空熔断零 input 单测重跑通过）；f0009 已消除（`service_id` 强制纯数字，`1&action=services`、`../42`、`42x`、空串探针全 `invalid_params` 且未导航，`flower.py:215-220`）
- 本轮新发现：5 条（important 1、minor 4；含 f0005/f0006/f0007 与 f0002 子项残留、f0003 回归）
- 未进表的提示：`src/backend/cbrowser/agent_executor/sites/vcc.py` 445 行达实现文件 400 行提示阈值（仅提示）；`src/backend/cbrowser/agent_executor/sites/runtime.py` 1100 行、本 task diff 仅 +7 行共享框架文件（仅提示，路径枚举面风险见 f0010）；`_login` 圈复杂度约 15（`vcc.py:187-249`，仅提示，无由复杂度新产出可观测缺陷）；flower `_require_logged_in` 为负向检测，`evaluate` 返回非 dict/None 时放行（`flower.py:163-166`，主路径 `login_form=true` 探针已熔断）、`_status` 同形态；Turnstile `passed=true` 放行路径仅代码核实（FakeSession 恒 `passed=False`）；R1 未进表时序风险未变（两步验证即时读 URL `vcc.py:230-231`、卡详情弹窗即时 evaluate `vcc.py:356-357`、cards 仅等行数不等待 Balance 列 `vcc.py:339-344`、`alias` 兜底被 schema 必填遮蔽）；已核注册表探针 vcc/flower 别名与 `overseas_proxy`、动作集合不变，生产代码 grep 零 `173` 硬编码，reveal 门禁仍在任何页面副作用前（`vcc.py:323-330`）
- 总体判断：f0001/f0003/f0004/f0008/f0009 与 f0002/f0006 主体、f0007 plan 前缀已修，但 f0005 的 `/clash/` 路径 token 订阅 URL 仍明文进 plan/services 文本（important）且 AC-0003/AC-0004 未全满足，FAIL
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。注册表探针：vcc/vcc_agency 与 flower/flower_yt 均为 `overseas_proxy`，动作集合无资金/续费/重置命令；重跑单测 15 passed，框架强制显式 `--profile`。
- AC-0002：TICK-VALID，re_verified。探针 `mask_expiry` 全部格式与 `mask_cvv` 均 wholesale 掩码、`parse_cards_table` + `scrub_secrets` 后无有效期/CVV 明文；reveal 前置门禁（`vcc.py:323-330`）与 Turnstile token 域信号（present 且空熔断、零 input）成立。
- AC-0003：TICK-VOID，re_verified。域名覆盖、CF 等待、services 过滤、流量数值与 `/link/` 脱敏已证，但 `/clash/<token>` 探针经 `parse_traffic` plan 与 services text 仍明文（f0010），「绝不出现订阅明文」未全满足。
- AC-0004：TICK-VOID，trust_prior。部署记录（`docs/tasks/t0384_overseas_utility_sites_cli/progress.md:34`）为 R1 修复前实测（flower overview 未登录返成功概览），修复后无 `173` 复测记录；离线探针证主登录墙路径，但 f0010 泄漏形态与 f0011 竞态使「无泄漏/准确熔断」一般性未全证，依赖修复后部署复测。

coverage = 3/4

verdict: FAIL

## Round 3 (2026-12-13T23:09:37+08:00)

- task：`t0384_overseas_utility_sites_cli`
- round：3
- reviewed_at：2026-12-13T23:09:37+08:00

reviewed_scope: 79f45bea11152bf6

## Findings

### t0384_code_f0015 - Flower strip_urls 大写 scheme 与 services status 字段残留订阅 URL

- 严重度：minor
- 锚点：行为缺陷（f0010 修复残留，AC-0003 订阅脱敏面）
- 位置：`src/backend/cbrowser/agent_executor/sites/flower.py:62`、`src/backend/cbrowser/agent_executor/sites/flower.py:47`
- 问题：`strip_urls` 正则 `https?://` 无 IGNORECASE 且不覆盖无 scheme 形态，`status` 字段不过 strip：handler 级探针 `HTTPS://example.com/clash/AbC123tokenXYZ999` 经 `_traffic` 原样进 `plan`（blob 含 token），`Http://`、`www.example.com/clash/<token>`、`//example.com/clash/<token>` 同漏，`filter_active_services` 的 `status="Active https://example.com/clash/AbC123tokenXYZ999"` 原样输出。小写 `https` 的 `/link/`、`/clash/`、`/s/`、裸路径、`/api/` 形态与 `ss://`/`clash://` 经 runtime+strip 已全剥（本轮探针确认）；实际页面生成链接为小写 https、`status` 列为状态短文，故 minor。
- 建议：`strip_urls` 加 `re.IGNORECASE` 并覆盖 `www.`/协议相对形态，`status` 字段同过 `strip_urls`。

### t0384_code_f0016 - orders「过期时间」列头分支漏掩码（12/29 明文）与 Dec-29/年月 cell 形态残留

- 严重度：minor
- 锚点：行为缺陷（f0013 修复残留；范围风险「全部输出必经公共脱敏器清洗」）
- 位置：`src/backend/cbrowser/agent_executor/sites/vcc.py:57-59`、`src/backend/cbrowser/agent_executor/sites/vcc.py:85-95`、`src/backend/cbrowser/agent_executor/sites/vcc.py:69-74`
- 问题：`_SENSITIVE_HEADER_RE` 含「过期」但列头分支只认 `有效期/expiry/valid`，`{"过期时间":"12/29"}` 落 digits 分支（4 位不掩码）且直返 text 绕过 cell 掩码，明文输出（`scrub_secrets` 后仍在）；cell `Dec-29`、`2029年12月` 同样原样。主体形态已掩：卡号/安全码/CVV/有效期列头、`2029-12`、`Dec 29`、连续/分组 PAN 探针全掩码（本轮重跑确认）。仅有效期明文且形态少见，故 minor。
- 建议：「过期时间/到期时间」等入 expiry 分支 wholesale 掩码（或 fallback 分支叠加 `scrub_order_cell`）；cell 英文月份模式容忍连字符。

## 结论

- 前轮 finding 复核（以当前 diff + 探针为准，重跑单测 20 passed）：t0384_code_f0010 主体已消除（小写 https 的 `/clash/`、`/link/`、裸路径 token、`ss://` 经 `strip_urls` 全剥，`tests/unit/test_t0384_overseas_utility_sites.py:240-244` 断言通过），残留形态另立 f0015；f0011 已消除（探针 int 码 10111/401/10001/403+未登录 msg 经 `_api` 全映射 `login_wall`，`src/backend/cbrowser/agent_executor/sites/vcc.py:171-177`，`test_vcc_balance_login_code_maps_to_wall` 通过）；f0012 已消除（`parse_balance` 对 list/None/str/int 全返空字段无 `AttributeError`，`src/backend/cbrowser/agent_executor/sites/vcc.py:120-122`）；f0013 主体已消除（R2 的 `2029-12`、`Dec 29`、`安全码:987` 探针全掩码），残留另立 f0016；f0014 已消除（`到期日期/下次重置日期` 斜杠与连字符形态探针均正确提取，`src/backend/cbrowser/agent_executor/sites/flower.py:83-85`）。测试期两步验证码修复无回归：`test_vcc_login_two_step_code` 通过，码值只进专用 code 字段（`src/backend/cbrowser/agent_executor/sites/vcc.py:278-296`），不再复用登录输入
- 本轮新发现：2 条（minor 2；f0010/f0013 残留形态）
- 未进表的提示：`src/backend/cbrowser/agent_executor/sites/vcc.py` 496 行达实现文件 400 行提示阈值（仅提示）；`tests/unit/test_t0384_overseas_utility_sites.py` 601 行达测试文件 600 行提示阈值（代码轴仅记录）；`src/backend/cbrowser/agent_executor/sites/runtime.py` 1100 行、本 task diff 仅 +7 行共享框架文件（仅提示）；`_api` 签名标注 `dict` 实际可返 list（`src/backend/cbrowser/agent_executor/sites/vcc.py:160`），消费方现全容忍 list、仅类型面陈旧；`_api` 未文档化变体（str 码 `"401"`、msg `session expired`/`not logged in`/`登录已过期`）仍 `cdp_error`（文档口径为数值业务码+「未登录」，构造形态未见来源依据）；traffic `到期时间/下次重置时间` 标签仍返空（`日期/日` 已覆盖）；`scrub_order_row` 子串过宽，构造英文列头 `card_balance`/`is_valid` 被误掩码（实际 thead 为中文表头，低现实性）；flower `_require_logged_in`/`_status` 负向检测在 `evaluate` 返回非 dict 时放行（`src/backend/cbrowser/agent_executor/sites/flower.py:134-135`、`src/backend/cbrowser/agent_executor/sites/flower.py:175-176`，R2 提示延续，主路径未登录 handler 探针已熔断 `login_wall`）；`_login` 圈复杂度约 15（仅提示）；两步验证码未找到字段文案 typo `v2 step`（`src/backend/cbrowser/agent_executor/sites/vcc.py:291`，仅文案）；已核生产代码 grep 零 `173` 硬编码、注册表与动作集合不变、reveal 门禁仍在页面副作用前（`src/backend/cbrowser/agent_executor/sites/vcc.py:374-380`）
- 总体判断：R2 五项残留主体全消除、两步验证码修复无回归，仅剩 2 条 minor 形态残留，无未解决 critical/important，AC 全 TICK-VALID，PASS
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。重跑单测 20 passed（含注册表/网络策略/动作集合互斥断言与 schema/profile 必填用例），两站动作表无资金/续费/重置命令。
- AC-0002：TICK-VALID，re_verified。重跑单测含 reveal 前置门禁零副作用、默认卡片全字段掩码与 Turnstile token 域熔断用例全过；`mask_expiry`/`mask_cvv` wholesale 掩码（`src/backend/cbrowser/agent_executor/sites/vcc.py:41-54`）。
- AC-0003：TICK-VALID，re_verified。本轮探针：小写 https 订阅链接全形态（`/clash/`、`/link/`、裸路径、`ss://`）经 traffic/services/overview 面全剥，`日期` 标签到期/重置正确提取；大写 scheme 等变体残留见 f0015（minor，非页面生成形态）。
- AC-0004：TICK-VALID，trust_prior。依赖实施侧 173 部署记录（`docs/tasks/t0384_overseas_utility_sites_cli/progress.md:34`，代理切换/还原与结构化回执、生产代码零 `173` 已复核 grep）及当前代码离线未登录 handler 探针（overview/traffic/balance 均 `login_wall`）；部署记录为修复前时点，reviewer 未重跑 173 真实会话。

coverage = 3/4

verdict: PASS

## Round 4 (2026-12-13T23:14:17+08:00)

- task：`t0384_overseas_utility_sites_cli`
- round：4
- reviewed_at：2026-12-13T23:14:17+08:00

reviewed_scope: beb263059c6cc3a0

## Findings

### t0384_code_f0017 - strip_urls 仍漏裸 www./裸主机订阅链接形态

- 严重度：minor
- 锚点：AC-0003（f0015 修复残留，订阅脱敏面）
- 位置：`src/backend/cbrowser/agent_executor/sites/flower.py:62-64`
- 问题：R3 探针复跑：信用大写 scheme（`HTTPS://`/`Http://`）、协议相对（`//example.com/clash/<token>`）已剥，services `status` 字段已过 `strip_urls`；但裸主机形态 `www.example.com/clash/AbC123tokenXYZ999` 与 `example.com/clash/<token>` 经 `strip_urls`、`parse_traffic`（plan 字段）、`filter_active_services`（status/text）与 CLI `scrub_secrets` 后仍原样保留 token。正则仅覆盖 `https?://` 与 `//` 前缀；页面生成链接恒带 scheme，裸主机形态仅在页面文本手写域名时出现，故 minor。
- 建议：`strip_urls` 增裸主机形态 `(?:www\.)?[\w-]+(?:\.[\w-]+)+/[^\s"'<>]*`（IGNORECASE），或 handler 输出前对含路径段的裸域名一并剥离；补 `www.` 形态用例。

## 结论

- 前轮 finding 复核（以当前 diff + 探针为准，重跑单测 24 passed）：t0384_code_f0015 主体已消除（`strip_urls` 改 `(?i)(?:https?://|//)...`，`src/backend/cbrowser/agent_executor/sites/flower.py:62-64`；大写 scheme 与协议相对探针经 traffic plan/services status/text/overview 面全剥，`src/backend/cbrowser/agent_executor/sites/flower.py:47`、`tests/unit/test_t0384_overseas_utility_sites.py:245-249` 断言通过），裸 `www.`/裸主机残留另立 f0017；t0384_code_f0016 已消除（过期列头分支新增「过期」命中 wholesale 掩码 `12/29`→`**/**`，`src/backend/cbrowser/agent_executor/sites/vcc.py:90`；cell 英文月份模式容忍连字符 `Dec-29`→`**/**`，`src/backend/cbrowser/agent_executor/sites/vcc.py:69-74`；`YYYY年MM月` 形态新增掩码，`src/backend/cbrowser/agent_executor/sites/vcc.py:75`；`tests/unit/test_t0384_overseas_utility_sites.py:466-467` 断言通过；R3 主体形态 卡号/安全码/CVV/有效期列头、`2029-12`、`Dec 29`、连续/分组 PAN 探针复跑全掩码，无回归）
- 本轮新发现：1 条（minor 1；f0015 裸主机形态残留）
- 未进表的提示：`src/backend/cbrowser/agent_executor/sites/vcc.py` 497 行达实现文件 400 行提示阈值（仅提示）；`tests/unit/test_t0384_overseas_utility_sites.py` 685 行达测试文件 600 行提示阈值（代码轴仅记录）；`src/backend/cbrowser/agent_executor/sites/runtime.py` 1100 行、本 task diff 仅 +7 行共享框架文件（仅提示）；`strip_urls` 的 `//` 分支对无空格 `a//b` 形态过剥为 `[redacted-url]`（日期斜杠形态与 `1 // 2` 不受影响，仅文本洁癖级）；cell 年月模式 `\b` 前缀使中文紧贴无分隔形态（`截至2029年12月`）仍原样，独立 cell 值与列头分支路径已全覆盖（仅提示）；`_login` 圈复杂度约 15（仅提示）；已核注册表与动作集合不变、reveal 门禁仍在页面副作用前、生产代码零 `173` 硬编码（沿用 R3 核查面，本轮 diff 仅两处脱敏修复）
- 总体判断：R3 两条 minor 中 f0016 全消除、f0015 主体消除仅剩裸主机形态 minor，无未解决 critical/important，AC 全 TICK-VALID，PASS
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。重跑单测 24 passed（含注册表/网络策略/动作集合互斥断言与 schema/profile 必填用例），两站动作表无资金/续费/重置命令。
- AC-0002：TICK-VALID，re_verified。重跑单测含 reveal 前置门禁与默认全字段掩码用例全过；本轮探针 `过期时间:12/29`、cell `Dec-29`、`2029年12月` 全掩码（`src/backend/cbrowser/agent_executor/sites/vcc.py:69-75,90`）。
- AC-0003：TICK-VALID，re_verified。本轮探针：大写 scheme 与协议相对订阅链接经 traffic/services/overview 面全剥、services `status` 已脱敏、日期标签提取无回归（`src/backend/cbrowser/agent_executor/sites/flower.py:47,62-64`）；裸 `www.`/裸主机变体残留见 f0017（minor，非页面生成形态）。
- AC-0004：TICK-VALID，trust_prior。依赖实施侧 173 部署记录（`docs/tasks/t0384_overseas_utility_sites_cli/progress.md:34`，代理切换/还原与结构化回执、生产代码零 `173` 已复核 grep）及当前代码离线探针（登录墙与脱敏面本轮复跑无回归）；部署记录为修复前时点，reviewer 未重跑 173 真实会话。

coverage = 3/4

verdict: PASS

## Round 5 (2026-12-13T23:18:34+08:00)

- task：`t0384_overseas_utility_sites_cli`
- round：5
- reviewed_at：2026-12-13T23:18:34+08:00

reviewed_scope: a6cd4509f40d22e7

## Findings

### t0384_code_f0018 - bare-host strip 误剥紧凑无空格流量比，used/total 返空

- 严重度：minor
- 锚点：AC-0003（f0017 修复回归，流量提取面）
- 位置：`src/backend/cbrowser/agent_executor/sites/flower.py:69-73`（与同文件 `parse_traffic` 模式 `src/backend/cbrowser/agent_executor/sites/flower.py:83` 交互）
- 问题：探针 `parse_traffic("总用量：120.50GB/1000GB 上传 30.25GB 下载 90.25GB")` → `used_gb=""`、`total_gb=""`（upload/download 正常）；`strip_urls` 第二分支允许纯数字点分段后接 `/`，且尾随 `[^\s"'<>]*` 整串吞掉比值后段。`120.50GB / 1000GB` 与 `120.50 GB/1000 GB` 带空格形态提取正常（fixture `tests/unit/test_t0384_overseas_utility_sites.py:226,232` 即空格形态，本轮重跑 24 passed 确认），而 parse 模式 `\s*GB\s*/\s*` 本身容忍无空格形态，故为新正则对既定文法的破坏；仅 used/total 一对落空、无泄漏、canonical 空格形态不受影响，定 minor。泛化探针 `30.25/90.25 GB`、`价格 10.50/月` 同被过剥（自由文本面仅洁癖级）。
- 建议：裸主机第二分支要求末段为字母开头标签（如纯字母 TLD），纯数字点分段不命中；补 `120.50GB/1000GB` 紧凑比值用例断言 used/total。

## 结论

- 前轮 finding 复核（以当前 diff + 探针为准，重跑单测 24 passed）：t0384_code_f0017 已消除（`www.example.com/clash/<token>`、`example.com/clash/<token>`、`WWW.EXAMPLE.COM/CLASH/<token>`、`sub.example.co.uk/link/<token>` 经 `strip_urls` 全剥；`parse_traffic` plan 面与 `filter_active_services` 的 status/text 面 token 均消失，CLI `scrub_secrets` 后仍无 token；overview 共用同一 `strip_urls`（`src/backend/cbrowser/agent_executor/sites/flower.py:195`），`tests/unit/test_t0384_overseas_utility_sites.py:250-253` 新增断言随 24 passed 通过）；t0384_code_f0015、t0384_code_f0016 R4 已判定消除，本轮 diff 面仅 `strip_urls` 裸主机分支与对应测试断言，vcc 掩码面无变更、24 passed 无回归
- 本轮新发现：1 条（minor 1；f0017 修复回归 f0018）
- 未进表的提示：`src/backend/cbrowser/agent_executor/sites/vcc.py` 497 行达实现文件 400 行提示阈值（仅提示）；`tests/unit/test_t0384_overseas_utility_sites.py` 690 行达测试文件 600 行提示阈值（代码轴仅记录）；`src/backend/cbrowser/agent_executor/sites/runtime.py` 1100 行、本 task diff 仅 +7 行共享框架文件（仅提示）；`strip_urls` 深尾形态残留仅提示：`example.com:8080/clash/<token>`（端口）、`example.com./clash/<token>`（尾点 FQDN）、`example.com?x=<token>` 与 `example.com#<token>`（无路径查询/片段，属 landed 设计 www./附路径取舍）经 strip 后 token 仍留，页面生成链接恒带 scheme、裸主机本身已非 canonical 形态；`www.` 分支对无路径 `www.example.com` 整串过剥属自由文本洁癖级；日期 `2027/01/02`、空格流量比与单独 dotted 数值 `120.50GB` 本轮探针均未误伤（`src/backend/cbrowser/agent_executor/sites/flower.py:69-73`）；已核注册表探针 vcc/flower 别名与 `overseas_proxy`、动作集合不变，生产代码 grep 零 `173` 硬编码
- 总体判断：f0017 两个命名形态全消除，canonical 空格流量形态与 24 单测无回归，仅新增紧凑比值过剥 1 条 minor，无未解决 critical/important，AC 全 TICK-VALID，PASS
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。注册表探针本轮复跑：vcc（别名 `vcc_agency`，actions balance/cards/daily-consume/login/notifications/orders/recharges/status）与 flower（别名 `flower_yt`，actions login/overview/services/status/traffic）均为 `overseas_proxy`，无资金/续费/重置命令；重跑单测 24 passed。
- AC-0002：TICK-VALID，re_verified。重跑单测 24 passed（含 reveal 前置门禁、默认全字段掩码、Turnstile token 域熔断用例），本轮 diff 面仅 flower `strip_urls` 与对应断言，vcc 掩码路径无变更。
- AC-0003：TICK-VALID，re_verified。本轮探针：f0017 的 `www.` 与裸主机附路径订阅链接经 traffic plan、services status/text 面全剥 token（`src/backend/cbrowser/agent_executor/sites/flower.py:47-48,69-73,77`，`tests/unit/test_t0384_overseas_utility_sites.py:250-253` 通过），空格流量比 `120.50GB / 1000GB` 提取 120.50/1000 无回归；紧凑无空格比值过剥见 f0018（minor）。
- AC-0004：TICK-VALID，trust_prior。依赖实施侧 173 部署记录（`docs/tasks/t0384_overseas_utility_sites_cli/progress.md:34`，代理切换/还原与结构化回执）及本轮离线证据（生产代码 grep 零 `173`、f0017 探针 plan/services 面 token 全剥、24 单测通过）；部署记录为修复前时点，reviewer 未重跑 173 真实会话。

coverage = 3/4

verdict: PASS

## Round 6 (2026-12-13T23:22:06+08:00)

- task：`t0384_overseas_utility_sites_cli`
- round：6
- reviewed_at：2026-12-13T23:22:06+08:00

reviewed_scope: 05b510b41d2ee0f4

## Findings

本轮无新 finding（0 条）。

## 结论

- 前轮 finding 复核（以当前 diff + 本轮探针为准，重跑单测 24 passed）：t0384_code_f0018 已消除（bare-host 第二分支要求末段纯字母 TLD ≥2 位 `\.[a-z]{2,}`，`src/backend/cbrowser/agent_executor/sites/flower.py:70`；R5 原探针 `parse_traffic("总用量：120.50GB/1000GB 上传 30.25GB 下载 90.25GB")` 现返 `used_gb="120.50"`、`total_gb="1000"`、upload/download 正常，`strip_urls` 对紧凑比值整串不命中；泛化探针 `30.25/90.25 GB`、`价格 10.50/月` 同样存活；新增断言 `tests/unit/test_t0384_overseas_utility_sites.py:254-256` 随 24 passed 通过）；t0384_code_f0017 无回归（`www.` 分支原样未动，同文件 `:70` 第一 alternative；本轮探针 `www.example.com/clash/<token>`、`WWW.EXAMPLE.COM/CLASH/<token>`、`example.com/clash/<token>`、`sub.example.co.uk/link/<token>` 经 `strip_urls`、`parse_traffic` plan 面与 `filter_active_services` 的 status/text 面 token 全消失；scheme 形态 `https://`/`HTTPS://`/`Http://`、协议相对 `//example.com/clash/<token>` 与 `ss://<token>` 本轮复跑同样全剥，`tests/unit/test_t0384_overseas_utility_sites.py:250-253` 通过）；canonical 空格流量比、日期 `2027/01/02`、单独 dotted 数值 `120.50GB` 本轮探针均未误伤，流量提取与日期字段无回归
- 本轮新发现：0 条
- 未进表的提示：`src/backend/cbrowser/agent_executor/sites/vcc.py` 497 行达实现文件 400 行提示阈值（仅提示）；`tests/unit/test_t0384_overseas_utility_sites.py` 693 行达测试文件 600 行提示阈值（代码轴仅记录）；`src/backend/cbrowser/agent_executor/sites/runtime.py` 1100 行、本 task diff 仅 +7 行共享框架文件（仅提示）；构造形态残留仅提示：带端口 `example.com:8080/clash/<token>`、尾点 FQDN `example.com./clash/<token>`、无路径查询/片段形态、数字/单字母 TLD（`example.com1/clash/<token>` 部分剥离后余 `1/clash/<token>`、`127.0.0.1/clash/<token>` 裸 IP 主机）经 strip 后 token 仍留，页面生成链接恒带 scheme 与合法字母 TLD；`www.` 分支对无路径与数字后缀构造形态（`www.example.com`、`www.120.50/1000`）仍整串过剥，属自由文本洁癖级且本轮修复明确不动该分支；已核注册表探针 vcc/flower 别名与 `overseas_proxy`、动作集合不变，生产代码 grep 零 `173` 硬编码
- 总体判断：f0018 紧凑比值过剥已消除、f0017 全形态脱敏无回归、24 单测全过，无未解决 critical/important/minor，AC 全 TICK-VALID，PASS
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。注册表探针本轮复跑：vcc（别名 `vcc_agency`，actions balance/cards/daily-consume/login/notifications/orders/recharges/status）与 flower（别名 `flower_yt`，actions login/overview/services/status/traffic）均为 `overseas_proxy`，无资金/续费/重置命令；重跑单测 24 passed。
- AC-0002：TICK-VALID，re_verified。重跑单测 24 passed（含 reveal 前置门禁、默认全字段掩码、Turnstile token 域熔断用例）；本轮修复面仅 flower `strip_urls` 第二分支与流量断言，vcc 掩码路径无变更。
- AC-0003：TICK-VALID，re_verified。本轮探针：紧凑无空格流量比 `120.50GB/1000GB` 现正确提取 used/total（`src/backend/cbrowser/agent_executor/sites/flower.py:70,83`，`tests/unit/test_t0384_overseas_utility_sites.py:254-256` 通过），f0017 的 www./裸主机/scheme/协议相对订阅链接经 traffic plan、services status/text 面全剥 token，canonical 空格流量形态与日期提取无回归。
- AC-0004：TICK-VALID，trust_prior。依赖实施侧 173 部署记录（`docs/tasks/t0384_overseas_utility_sites_cli/progress.md:34`，代理切换/还原与结构化回执）及本轮离线证据（生产代码 grep 零 `173`、f0018/f0017 探针全过、24 单测通过）；部署记录为修复前时点，reviewer 未重跑 173 真实会话。

coverage = 3/4

verdict: PASS
